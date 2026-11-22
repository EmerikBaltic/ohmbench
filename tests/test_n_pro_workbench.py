"""Phase N regression suite: Palette dedup, PiP instruments, Net Labels & Notes, DSO FFT/THD, Monte Carlo & E12/E24, Hover Probe & Circuit Doctor."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_n0_phase_n_scaffolding(qapp: QApplication) -> None:
    assert qapp is not None


def test_n1_palette_has_zero_duplicate_component_types(qapp: QApplication) -> None:
    from collections import Counter

    from PySide6.QtCore import Qt

    from circuitsim.app.palette_dock import (
        CATEGORY_ORDER,
        COMPONENT_ORDER_IN_CATEGORY,
        ComponentPaletteWidget,
    )
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.dialogs.quick_place_dialog import QuickPlaceDialog

    # 1. Static category map has zero duplicate component IDs
    static_counts: Counter[str] = Counter()
    for cat in CATEGORY_ORDER:
        for cid in COMPONENT_ORDER_IN_CATEGORY.get(cat, ()):
            static_counts[cid] += 1
    dupes_static = {k: v for k, v in static_counts.items() if v > 1}
    assert not dupes_static, f"Duplicate IDs in COMPONENT_ORDER_IN_CATEGORY: {dupes_static}"

    # 2. Live ComponentPaletteWidget tree has zero duplicate component IDs across all categories
    lib = SymbolLibrary()
    palette = ComponentPaletteWidget(lib)
    try:
        cat_by_id: dict[str, list[str]] = {}
        for i in range(palette.tree.topLevelItemCount()):
            cat_item = palette.tree.topLevelItem(i)
            cat_name = cat_item.text(0)
            if cat_name == "My Custom Parts":
                continue
            for j in range(cat_item.childCount()):
                cid = str(cat_item.child(j).data(0, Qt.ItemDataRole.UserRole))
                cat_by_id.setdefault(cid, []).append(cat_name)

        dupes_tree = {cid: cats for cid, cats in cat_by_id.items() if len(cats) != 1}
        assert not dupes_tree, f"Duplicate IDs in live palette tree: {dupes_tree}"
        assert cat_by_id["function_generator"] == ["Instruments"]
        assert cat_by_id["logic_probe"] == ["Instruments"]
        assert cat_by_id["opamp"] == ["Active"]
        for semi_id in ("npn_bjt", "pnp_bjt", "nmos", "pmos"):
            assert cat_by_id[semi_id] == ["Semiconductors"]
    finally:
        palette.close()

    # 3. QuickPlaceDialog built-in catalog also has zero duplicates
    qp = QuickPlaceDialog(lib)
    try:
        qp_ids = [cid for cid, _disp, _cat, _blob in qp._entries if not cid.startswith("custom:")]
        assert len(qp_ids) == len(set(qp_ids))
        assert set(qp_ids) == set(cat_by_id.keys())
    finally:
        qp.close()


def test_n2_pip_minimize_controls_expand_and_cleanup(qapp: QApplication) -> None:
    from PySide6.QtCore import QPoint, QPointF, Qt

    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.pip_tray import MiniFunctionGeneratorCard, MiniOscilloscopeCard
    from circuitsim.components.sources import WaveformType

    win = MainWindow()
    win.resize(1200, 780)
    win.show()
    qapp.processEvents()
    try:
        scene = win.circuit_scene
        it_fg = scene.place_new_component("function_generator", QPointF(-160.0, 0.0))
        it_osc = scene.place_new_component("oscilloscope", QPointF(160.0, 0.0))
        it_r = scene.place_new_component("resistor", QPointF(0.0, 0.0))
        it_g = scene.place_new_component("ground", QPointF(0.0, 120.0))

        def _pin(it, pin_name: str) -> tuple[float, float]:
            return it.terminal_scene_positions()[pin_name]

        # Wire FG OUT -> R1 -> GND and OSC CH1 -> FG OUT
        scene.add_routed_wire(_pin(it_fg, "out"), _pin(it_r, "a"))
        scene.add_routed_wire(_pin(it_fg, "gnd"), _pin(it_g, "gnd"))
        scene.add_routed_wire(_pin(it_r, "b"), _pin(it_g, "gnd"))
        scene.add_routed_wire(_pin(it_osc, "CH1"), _pin(it_fg, "out"))
        scene.add_routed_wire(_pin(it_osc, "GND"), _pin(it_g, "gnd"))

        dso_dlg = win.open_dso_dialog_for_item(it_osc)
        fg_dlg = win.open_funcgen_dialog_for_item(it_fg)
        qapp.processEvents()
        assert dso_dlg.isVisible() and fg_dlg.isVisible()
        assert dso_dlg.btn_pip_minimize.isVisible()
        assert fg_dlg.btn_pip_minimize.isVisible()

        # Verify drag drop-zone detection on viewport
        vp = win.circuit_view.viewport()
        bottom_global = vp.mapToGlobal(QPoint(vp.width() // 2, vp.height() - 25))
        center_global = vp.mapToGlobal(QPoint(vp.width() // 2, vp.height() // 2))
        assert win.circuit_view.is_global_pos_in_pip_drop_zone(bottom_global) is True
        assert win.circuit_view.is_global_pos_in_pip_drop_zone(center_global) is False
        win._on_instrument_drag_move(dso_dlg, bottom_global)
        assert win.circuit_view._pip_drop_banner.isVisible() is True
        win._on_instrument_drag_release(dso_dlg, bottom_global)
        assert dso_dlg.is_pip_minimized is True
        assert not dso_dlg.isVisible()

        # Minimize Function Generator via header PiP button
        fg_dlg.btn_pip_minimize.click()
        qapp.processEvents()
        assert fg_dlg.is_pip_minimized is True
        assert not fg_dlg.isVisible()

        tray = win.circuit_view.pip_tray
        assert tray.isVisible() is True
        assert tray.card_count() == 2
        dso_card = tray.get_card(it_osc.component.name)
        fg_card = tray.get_card(it_fg.component.name)
        assert isinstance(dso_card, MiniOscilloscopeCard)
        assert isinstance(fg_card, MiniFunctionGeneratorCard)
        assert dso_card.width() == 350 and dso_card.height() == 175
        assert fg_card.width() == 290 and fg_card.height() == 128

        # Keep >=210 px clear on bottom-right even with minimap enabled
        win.circuit_view.set_minimap_visible(True)
        qapp.processEvents()
        tray_right = tray.x() + tray.width()
        assert vp.width() - tray_right >= 210
        assert not tray.geometry().intersects(win.circuit_view._minimap.geometry())

        # Drive Function Generator live from MiniCard without expanding
        f0 = float(fg_dlg.fg.frequency)
        fg_card.btn_freq_mul10.click()
        fg_card.wave_btns[WaveformType.SQUARE].click()
        fg_card.btn_zout.click()
        fg_card.btn_output.click()  # turn off
        qapp.processEvents()
        assert fg_dlg.fg.frequency == pytest.approx(f0 * 10.0)
        assert fg_dlg.fg.waveform == WaveformType.SQUARE
        assert fg_dlg.fg.output_impedance == pytest.approx(50.0)
        assert fg_dlg.fg.output_enabled is False
        assert fg_dlg.isVisible() is False

        # Drive DSO controls live from MiniCard without expanding
        sdiv0 = float(dso_dlg.state.horizontal.sec_per_div)
        dso_card.btn_sdiv_inc.click()
        dso_card.btn_run_stop.click()
        qapp.processEvents()
        assert dso_dlg.state.horizontal.sec_per_div > sdiv0
        assert dso_dlg.state.running is False
        dso_card.btn_run_stop.click()
        dso_card.btn_auto.click()
        qapp.processEvents()
        assert dso_dlg.isVisible() is False

        # Expand back cleanly by clicking display canvas / LCD
        dso_card.canvas.clicked.emit()
        qapp.processEvents()
        assert dso_dlg.isVisible() is True
        assert dso_dlg.is_pip_minimized is False
        assert tray.card_count() == 1

        fg_card.lcd_frame.clicked.emit()
        qapp.processEvents()
        assert fg_dlg.isVisible() is True
        assert fg_dlg.is_pip_minimized is False
        assert tray.card_count() == 0
        assert tray.isVisible() is False

        # Minimize both again, then verify cleanup on component deletion & File>New
        dso_dlg.btn_pip_minimize.click()
        fg_dlg.btn_pip_minimize.click()
        qapp.processEvents()
        assert tray.card_count() == 2

        it_fg.setSelected(True)
        scene.delete_selected()
        qapp.processEvents()
        assert tray.get_card("FG1") is None
        assert tray.card_count() == 1
        assert tray.get_card("OSC1") is not None

        scene.undo_stack.setClean()
        win._switch_modified = False
        win._on_new_circuit()
        qapp.processEvents()
        assert tray.card_count() == 0
        assert tray.isVisible() is False
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()
        qapp.processEvents()



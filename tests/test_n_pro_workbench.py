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


def test_n3_net_labels_connect_distant_nodes_and_roundtrip(
    qapp: QApplication, tmp_path
) -> None:
    from PySide6.QtCore import QPointF

    from circuitsim.canvas.note_item import SchematicNoteItem
    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components.net_label import NetLabel
    from circuitsim.components.resistor import Resistor
    from circuitsim.components.sources import DCVoltageSource
    from circuitsim.dialogs.quick_edit_dialog import QuickValueDialog
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.solver import MNASolver
    from circuitsim.io.circ_serializer import load_document, save_document
    from circuitsim.wiring.serializer import load_document_v2, save_document_v2

    # 1. Headless Circuit virtual net merging + GND NetLabel without a Ground symbol
    hc = Circuit()
    v1 = DCVoltageSource("V1", "n_src", "0", voltage=10.0)
    nl1 = NetLabel("NL1", "n_src", net_name="VCC")
    nl2 = NetLabel("NL2", "n_mid", net_name="VCC")
    r1 = Resistor("R1", "n_mid", "n_out", resistance=1000.0)
    r2 = Resistor("R2", "n_out", "n_ret", resistance=1000.0)
    nl_gnd = NetLabel("NL_GND", "n_ret", net_name="GND")
    for c in (v1, nl1, nl2, r1, r2, nl_gnd):
        hc.add(c)
    sol_h = MNASolver(hc).solve_dc()
    assert sol_h.node_voltages["VCC"] == pytest.approx(10.0, abs=1e-4)
    assert r2.voltage == pytest.approx(5.0, abs=1e-4)
    assert r1.current == pytest.approx(0.005, abs=1e-6)

    # 2. Scene / WireGraph separated islands joined purely via NetLabels
    lib = SymbolLibrary()
    scene = CircuitScene(lib)
    it_v = scene.place_new_component("dc_voltage", QPointF(-240.0, 0.0))
    it_g = scene.place_new_component("ground", QPointF(-240.0, 120.0))
    it_nl_src = scene.place_new_component("net_label", QPointF(-140.0, -40.0))

    # Distant divider island (zero physical wire connecting to source island!)
    it_nl_load = scene.place_new_component("net_label", QPointF(220.0, -60.0))
    it_r1 = scene.place_new_component("resistor", QPointF(300.0, 0.0))
    it_r2 = scene.place_new_component("resistor", QPointF(300.0, 100.0))
    it_nl_ret = scene.place_new_component("net_label", QPointF(300.0, 200.0))

    scene.edit_component_parameters(it_v, {"dc_voltage": 12.0})
    scene.edit_component_parameters(it_r1, {"resistance": 1000.0})
    scene.edit_component_parameters(it_r2, {"resistance": 2000.0})

    # Configure NetLabel names via QuickValueDialog presets
    qvd = QuickValueDialog(it_nl_ret.component)
    try:
        assert qvd.net_label_name_edit is not None
        qvd.net_label_preset_buttons["GND"].click()
        assert qvd._apply_current_inputs() is True
    finally:
        qvd.close()
    assert isinstance(it_nl_ret.component, NetLabel)
    assert it_nl_ret.component.net_name == "GND"
    assert isinstance(it_nl_src.component, NetLabel)
    assert isinstance(it_nl_load.component, NetLabel)
    assert it_nl_src.component.net_name == "VCC"
    assert it_nl_load.component.net_name == "VCC"

    def _p(it, pin_name: str) -> tuple[float, float]:
        return it.terminal_scene_positions()[pin_name]

    # Island A wires
    scene.add_routed_wire(_p(it_v, "pos"), _p(it_nl_src, "pin"))
    scene.add_routed_wire(_p(it_v, "neg"), _p(it_g, "gnd"))

    # Island B wires (separate island!)
    scene.add_routed_wire(_p(it_nl_load, "pin"), _p(it_r1, "a"))
    scene.add_routed_wire(_p(it_r1, "b"), _p(it_r2, "a"))
    scene.add_routed_wire(_p(it_r2, "b"), _p(it_nl_ret, "pin"))

    conn = scene.extract_connectivity_result()
    sol_s = MNASolver(conn.circuit).solve_dc()
    r2_solved = conn.circuit.get_component(it_r2.component.name)
    assert r2_solved.voltage == pytest.approx(8.0, abs=1e-4)
    assert sol_s.node_voltages["VCC"] == pytest.approx(12.0, abs=1e-4)

    # 3. Sticky notes creation, edit, undoable deletion, and .circ v1/v2 round-trip
    n1 = scene.add_note("Vin=12V\nR1=1k, R2=2k", pos_px=(40.0, -80.0), color="amber", font_size=12)
    n2 = scene.add_note("Initial", pos_px=(180.0, 120.0))
    n2.apply_edit("Check Vout = 8V", color_key="blue", font_size=14)
    assert len(scene.note_items) == 2

    # Undoable delete + restore check on note2
    scene.clearSelection()
    n2.setSelected(True)
    assert scene.delete_selected() is True
    assert len(scene.note_items) == 1
    scene.undo_stack.undo()
    assert len(scene.note_items) == 2

    p_v2 = tmp_path / "net_labels_notes_v2.circ"
    p_v1 = tmp_path / "net_labels_notes_v1.circ"
    save_document_v2(p_v2, scene.to_document_v2())
    save_document(p_v1, scene.to_document())

    scene2 = CircuitScene(lib)
    scene2.load_document(load_document_v2(p_v2))
    assert len(scene2.note_items) == 2
    reloaded_texts = {n.text: (n.color_key, n.font_size) for n in scene2.note_items}
    assert reloaded_texts["Check Vout = 8V"] == ("blue", 14)
    assert reloaded_texts["Vin=12V\nR1=1k, R2=2k"] == ("amber", 12)
    conn2 = scene2.extract_connectivity_result()
    MNASolver(conn2.circuit).solve_dc()
    assert conn2.circuit.get_component(it_r2.component.name).voltage == pytest.approx(8.0, abs=1e-4)

    scene3 = CircuitScene(lib)
    scene3.load_document(load_document(p_v1))
    assert len(scene3.note_items) == 2
    assert isinstance(n1, SchematicNoteItem)


def test_n4_dso_fft_sine_vs_square_thd_and_render(qapp: QApplication) -> None:
    import math

    import numpy as np
    from PySide6.QtGui import QImage

    from circuitsim.app.dso_panel import DSOOscilloscopeDialog
    from circuitsim.components.oscilloscope import Oscilloscope
    from circuitsim.scope.dso_engine import DSOFFTResult, compute_dso_fft

    # 1. Pure 1 kHz, 1.0 Vrms (sqrt(2) Vpk) sine wave -> f0=1 kHz, 0.0 dBV, THD < 0.5%
    dt = 1.0 / 50_000.0
    t = np.arange(0, 4096) * dt
    sine = math.sqrt(2.0) * np.sin(2.0 * math.pi * 1000.0 * t)
    res_sine = compute_dso_fft(t, sine, window="HANN")
    assert isinstance(res_sine, DSOFFTResult)
    assert res_sine.fundamental_hz == pytest.approx(1000.0, abs=5.0)
    assert res_sine.fundamental_dbv == pytest.approx(0.0, abs=0.5)
    assert res_sine.thd_percent < 0.5

    # 2. Pure 1 kHz square wave -> strong odd harmonics (3rd/5th), THD > 35%
    square = np.where(np.sin(2.0 * math.pi * 1000.0 * t) >= 0.0, 1.0, -1.0)
    res_sq = compute_dso_fft(t, square, window="HANN")
    assert res_sq.fundamental_hz == pytest.approx(1000.0, abs=5.0)
    assert 3 in res_sq.harmonics_dbv and 5 in res_sq.harmonics_dbv
    assert res_sq.thd_percent > 35.0

    # 3. DSO-1062D MATH MENU FFT mode + live rendering
    osc = Oscilloscope("OSC1")
    dlg = DSOOscilloscopeDialog(osc)
    try:
        dlg.load_ring_buffer(t, square, np.zeros_like(t))
        dlg.btn_math_menu.click()
        dlg.state.math.enabled = True
        dlg.state.math.operation = "FFT"
        dlg.state.math.fft_source = "CH1"
        dlg.state.horizontal.sec_per_div = 2e-3
        dlg._flush_dirty_frame()
        frame = dlg.latest_frame
        assert frame is not None and frame.fft is not None
        assert frame.fft.fundamental_hz == pytest.approx(1000.0, abs=25.0)
        assert frame.fft.thd_percent > 35.0

        # Render LCD screen to offscreen image to ensure FFT draw path & axis labels execute cleanly
        dlg.screen_widget.resize(640, 400)
        img = QImage(640, 400, QImage.Format.Format_ARGB32)
        dlg.screen_widget.render(img)
        assert dlg.screen_widget.last_rendered_point_counts["MATH"] >= 10
    finally:
        dlg.close()


def test_n5_e12_e24_snapping_and_monte_carlo_divider_statistics(qapp: QApplication) -> None:
    from PySide6.QtGui import QImage

    from circuitsim.components.capacitor import Capacitor
    from circuitsim.components.ground import Ground
    from circuitsim.components.resistor import Resistor
    from circuitsim.components.sources import DCVoltageSource
    from circuitsim.dialogs.monte_carlo_dialog import MonteCarloDialog
    from circuitsim.dialogs.quick_edit_dialog import QuickValueDialog
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.tolerance import (
        MonteCarloConfig,
        run_monte_carlo,
        snap_to_e_series,
    )

    # 1. Pure E12 / E24 snapping
    assert snap_to_e_series(4600.0, "E24") == pytest.approx(4700.0)
    assert snap_to_e_series(4600.0, "E12") == pytest.approx(4700.0)
    assert snap_to_e_series(1040.0, "E24") == pytest.approx(1000.0)
    assert snap_to_e_series(2900.0, "E24") == pytest.approx(3000.0)
    assert snap_to_e_series(98e-9, "E12") == pytest.approx(100e-9)

    # 2. Inline Snap E12 / E24 buttons inside QuickValueDialog for Resistor & Capacitor
    r_sample = Resistor("R1", "a", "b", resistance=4600.0)
    q_r = QuickValueDialog(r_sample)
    try:
        assert "E12_resistance" in q_r.snap_buttons
        assert "E24_resistance" in q_r.snap_buttons
        q_r.snap_buttons["E24_resistance"].click()
        assert q_r._apply_current_inputs() is True
        assert r_sample.resistance == pytest.approx(4700.0)
    finally:
        q_r.close()

    c_sample = Capacitor("C1", "a", "b", capacitance=46e-9)
    q_c = QuickValueDialog(c_sample)
    try:
        assert "E12_capacitance" in q_c.snap_buttons
        assert "E24_capacitance" in q_c.snap_buttons
        q_c.snap_buttons["E24_capacitance"].click()
        assert q_c._apply_current_inputs() is True
        assert c_sample.capacitance == pytest.approx(47e-9)
    finally:
        q_c.close()

    # 3. Monte Carlo statistical verification on 10V 1k/1k divider (Vout = 5.0V)
    circuit = Circuit()
    v1 = DCVoltageSource("V1", "vin", "0", voltage=10.0)
    r1 = Resistor("R1", "vin", "vout", resistance=1000.0)
    r2 = Resistor("R2", "vout", "0", resistance=1000.0)
    gnd = Ground("GND", "0")
    for c in (v1, r1, r2, gnd):
        circuit.add(c)

    res = run_monte_carlo(
        circuit,
        MonteCarloConfig(
            target_node="vout",
            n_runs=200,
            resistor_tol_pct=5.0,
            distribution="gaussian",
            seed=42,
        ),
    )
    assert len(res.samples) == 200
    assert res.nominal_value == pytest.approx(5.0, abs=1e-4)
    assert res.mean == pytest.approx(5.0, abs=0.05)
    assert res.std > 0.02
    assert res.min_val < 5.0 < res.max_val
    assert res.p5 < res.mean < res.p95
    assert 0.0 < res.within_5pct_yield <= 100.0
    # Nominal circuit values must be cleanly restored after sweep
    assert r1.resistance == pytest.approx(1000.0)
    assert r2.resistance == pytest.approx(1000.0)

    # 4. MonteCarloDialog GUI & histogram rendering
    mc_dlg = MonteCarloDialog(lambda: circuit)
    try:
        mc_dlg.target_node_combo.setCurrentText("vout")
        mc_dlg.runs_spin.setValue(60)
        ui_res = mc_dlg.run_analysis()
        assert ui_res is not None
        assert mc_dlg.last_result is ui_res
        assert "Nominal:" in mc_dlg.stats_summary_label.text()
        mc_dlg.histogram.resize(440, 220)
        hist_img = QImage(440, 220, QImage.Format.Format_ARGB32)
        mc_dlg.histogram.render(hist_img)
    finally:
        mc_dlg.close()






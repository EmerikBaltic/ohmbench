"""Phase O regression suite: NetLabel UX, Ohmbench app/HiDPI palette icons, jellybean presets, switches/xfmr, BOM/report export, Bode metrics & EE calculators."""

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


def test_o0_phase_o_scaffolding(qapp: QApplication) -> None:
    assert qapp is not None


def test_o1_net_label_double_click_rename_dialog_and_explanation(
    qapp: QApplication,
) -> None:
    from PySide6.QtCore import QPointF, QTimer

    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.canvas.view import CircuitView
    from circuitsim.dialogs.quick_edit_dialog import QuickValueDialog

    lib = SymbolLibrary()
    scene = CircuitScene(lib)
    view = CircuitView(scene)

    it1 = scene.place_new_component("net_label", QPointF(0.0, 0.0))
    it2 = scene.place_new_component("net_label", QPointF(160.0, 0.0))
    nl1 = it1.component
    nl2 = it2.component
    nl1.net_name = "VCC"
    nl2.net_name = "VCC"

    # 1. Dialog shows plain-English explanation, quick presets, and live peer count
    dlg = QuickValueDialog(nl1, scene=scene)
    try:
        assert dlg.windowTitle().startswith("Net Label Properties")
        assert dlg.net_label_explanation_label is not None
        expl = dlg.net_label_explanation_label.text().lower()
        assert "invisible wire" in expl
        assert "same name" in expl
        assert "VCC" in dlg.net_label_preset_buttons
        assert "VOUT" in dlg.net_label_preset_buttons
        assert "GND" in dlg.net_label_preset_buttons
        assert dlg.net_label_peer_count_label is not None
        assert "1 other 'VCC'" in dlg.net_label_peer_count_label.text()

        assert dlg.net_label_name_edit is not None
        dlg.net_label_name_edit.setText("VOUT")
        assert "Place another 'VOUT'" in dlg.net_label_peer_count_label.text()

        dlg.net_label_preset_buttons["GND"].click()
        assert dlg.net_label_name_edit.text() == "GND"
        assert "Ground" in dlg.net_label_peer_count_label.text()
    finally:
        dlg.close()

    # 2. Double-click / open_quick_edit_for_item renames NetLabel via UndoStack
    def _drive_modal() -> None:
        active = QApplication.activeModalWidget()
        if isinstance(active, QuickValueDialog):
            assert active.net_label_name_edit is not None
            active.net_label_name_edit.setText("VOUT")
            active._on_ok_clicked()

    QTimer.singleShot(0, _drive_modal)
    ok = view.open_quick_edit_for_item(it1)
    assert ok is True
    assert nl1.net_name == "VOUT"
    assert scene.undo_stack.canUndo()
    scene.undo_stack.undo()
    assert nl1.net_name == "VCC"
    scene.undo_stack.redo()
    assert nl1.net_name == "VOUT"

    # 3. Hover tooltip explains NetLabel purpose clearly
    tip = it1.get_live_tooltip().lower()
    assert "virtual wire" in tip or "invisible wire" in tip
    view.close()


def test_o2_app_icon_and_hidpi_sharp_palette_icons(
    qapp: QApplication, tmp_path
) -> None:
    from pathlib import Path

    import numpy as np
    from PySide6.QtCore import QSize

    from circuitsim.app.app_icon import get_app_icon_paths, load_app_icon
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.app.themes import ThemeMode
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components.factory import KNOWN_COMPONENT_TYPES

    paths = get_app_icon_paths()
    assert paths["svg"].is_file() and paths["svg"].stat().st_size > 100
    assert paths["png"].is_file() and paths["png"].stat().st_size > 500
    assert paths["ico"].is_file() and paths["ico"].stat().st_size > 500

    icon = load_app_icon()
    assert not icon.isNull()

    spec_text = (
        Path(__file__).resolve().parents[1] / "packaging" / "ohmbench.spec"
    ).read_text(encoding="utf-8")
    assert "ohmbench.ico" in spec_text

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "settings"))
    try:
        assert not win.windowIcon().isNull()
        assert win.palette_widget.tree.iconSize() == QSize(44, 28)
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()
        qapp.processEvents()

    lib = SymbolLibrary()
    for theme in (ThemeMode.DARK, ThemeMode.LIGHT):
        for cid in KNOWN_COMPONENT_TYPES:
            p_icon = lib.create_palette_icon(cid, theme=theme, size=(44, 28))
            assert not p_icon.isNull()
            pm = p_icon.pixmap(QSize(44, 28), 3.0)
            assert pm.width() == 132 and pm.height() == 84
            assert pm.devicePixelRatio() == pytest.approx(3.0)

            img = pm.toImage()
            buf = img.constBits()
            arr = np.frombuffer(
                buf, dtype=np.uint8, count=img.height() * img.bytesPerLine()
            ).reshape(img.height(), img.bytesPerLine())
            rgba = arr[:, : img.width() * 4].reshape(img.height(), img.width(), 4)
            alpha = rgba[:, :, 3]
            non_zero = int((alpha > 20).sum())
            assert non_zero > 40, f"{cid} palette icon looks empty ({non_zero} px)"
            # Verify no hard clipping on the outer 1-px border
            assert int((alpha[0, :] > 128).sum()) == 0, f"{cid} clipped top edge"
            assert int((alpha[-1, :] > 128).sum()) == 0, f"{cid} clipped bottom edge"
            assert int((alpha[:, 0] > 128).sum()) == 0, f"{cid} clipped left edge"
            assert int((alpha[:, -1] > 128).sum()) == 0, f"{cid} clipped right edge"


def test_o3_jellybean_presets_populate_and_affect_physics(
    qapp: QApplication,
) -> None:
    from circuitsim.canvas.component_item import format_component_value_summary
    from circuitsim.components.bjt import NPNBJT
    from circuitsim.components.diode import Diode, ZenerDiode
    from circuitsim.components.ground import Ground
    from circuitsim.components.led import LED
    from circuitsim.components.mosfet import PMOS
    from circuitsim.components.opamp import OpAmp
    from circuitsim.components.part_presets import apply_part_preset, get_presets_for_type
    from circuitsim.components.resistor import Resistor
    from circuitsim.components.sources import DCVoltageSource
    from circuitsim.dialogs.quick_edit_dialog import QuickValueDialog
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.solver import MNASolver

    # 1. All 8 semiconductor/active component families expose presets
    for ctype in (
        "diode",
        "zener_diode",
        "led",
        "npn_bjt",
        "pnp_bjt",
        "nmos",
        "pmos",
        "opamp",
    ):
        assert len(get_presets_for_type(ctype)) >= 2, f"Missing presets for {ctype}"

    # 2. QuickValueDialog combo populates fields and applies model_name + ratings cleanly
    d_fast = Diode("D1", "n_a", "0")
    dlg_d = QuickValueDialog(d_fast)
    try:
        assert dlg_d.part_preset_combo is not None
        idx_schottky = dlg_d.part_preset_combo.findData("1N5819")
        assert idx_schottky > 0
        dlg_d.part_preset_combo.setCurrentIndex(idx_schottky)
        dlg_d._on_ok_clicked()
    finally:
        dlg_d.close()
    assert d_fast.model_name == "1N5819"
    assert d_fast.bv == pytest.approx(40.0)
    assert format_component_value_summary(d_fast) == "1N5819"

    # Zener setter must preserve part number (1N4733A) and update canvas summary
    dz = ZenerDiode("DZ1", "0", "out")
    dlg_z = QuickValueDialog(dz)
    try:
        assert dlg_z.part_preset_combo is not None
        idx_z = dlg_z.part_preset_combo.findData("1N4733A (5.1V)")
        assert idx_z > 0
        dlg_z.part_preset_combo.setCurrentIndex(idx_z)
        dlg_z._on_ok_clicked()
    finally:
        dlg_z.close()
    assert dz.v_z == pytest.approx(5.1)
    assert dz.model_name == "1N4733A"
    assert "1N4733A" in format_component_value_summary(dz)

    # LED IR custom color & forward voltage 1.2 V
    led = LED("LED1", "a", "0")
    dlg_l = QuickValueDialog(led)
    try:
        assert dlg_l.part_preset_combo is not None
        idx_ir = dlg_l.part_preset_combo.findData("IR (1.2V)")
        assert idx_ir > 0
        dlg_l.part_preset_combo.setCurrentIndex(idx_ir)
        dlg_l._on_ok_clicked()
    finally:
        dlg_l.close()
    assert led.forward_voltage == pytest.approx(1.2)
    assert led.model_name == "IR (1.2V)"
    assert "IR (1.2V)" in format_component_value_summary(led)

    # NPN BJT, PMOS & OpAmp direct + dialog application
    q_npn = NPNBJT("Q1", "b", "c", "e")
    apply_part_preset(q_npn, "BC547B")
    assert q_npn.beta_f == pytest.approx(290.0)
    assert "BC547B" in format_component_value_summary(q_npn)

    m_pmos = PMOS("M1", "g", "d", "s")
    apply_part_preset(m_pmos, "BS250")
    assert m_pmos.v_th == pytest.approx(-2.2)
    assert "BS250" in format_component_value_summary(m_pmos)

    u_op = OpAmp("U1", "p", "n", "o")
    apply_part_preset(u_op, "LM358")
    assert u_op.v_rail_neg == pytest.approx(0.0)
    assert u_op.v_rail_pos == pytest.approx(5.0)
    assert "LM358" in format_component_value_summary(u_op)

    # 3. Physics check: 1N5819 Schottky has significantly lower Vf than 1N4148 Silicon at ~8-9 mA
    def _solve_diode_vf(part_num: str) -> float:
        c = Circuit()
        c.add(Ground("GND1", "0"))
        c.add(DCVoltageSource("V1", "in", "0", voltage=5.0))
        c.add(Resistor("R1", "in", "anode", resistance=470.0))
        d = Diode("D1", "anode", "0")
        apply_part_preset(d, part_num)
        c.add(d)
        res = MNASolver(c).solve_dc()
        return float(res.node_voltages["anode"])

    vf_4148 = _solve_diode_vf("1N4148")
    vf_5819 = _solve_diode_vf("1N5819")
    assert 0.55 < vf_4148 < 0.85
    assert 0.15 < vf_5819 < 0.45
    assert vf_5819 < vf_4148 - 0.15




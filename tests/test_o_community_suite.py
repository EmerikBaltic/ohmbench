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
        assert win.palette_widget.tree.iconSize() == QSize(40, 22)
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()
        qapp.processEvents()

    lib = SymbolLibrary()
    for theme in (ThemeMode.DARK, ThemeMode.LIGHT):
        for cid in KNOWN_COMPONENT_TYPES:
            p_icon = lib.create_palette_icon(cid, theme=theme, size=(40, 22))
            assert not p_icon.isNull()
            pm = p_icon.pixmap(QSize(40, 22), 3.0)
            assert pm.width() == 120 and pm.height() == 66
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


def test_o4_push_button_spdt_switch_and_center_tap_transformer(
    qapp: QApplication, tmp_path
) -> None:
    import cmath
    import math

    from PySide6.QtCore import QPointF, QSize

    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components.center_tap_transformer import CenterTapTransformer
    from circuitsim.components.diode import Diode
    from circuitsim.components.ground import Ground
    from circuitsim.components.push_button import PushButton
    from circuitsim.components.resistor import Resistor
    from circuitsim.components.sources import ACVoltageSource, DCVoltageSource
    from circuitsim.components.spdt_switch import SPDTSwitch
    from circuitsim.engine.ac_analysis import run_ac_sweep
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.solver import MNASolver
    from circuitsim.io.circ_serializer import load_document, save_document

    # 1. PushButton NO & NC physics + scene press/release
    c_pb = Circuit()
    c_pb.add(Ground("G1", "0"))
    c_pb.add(DCVoltageSource("V1", "in", "0", voltage=5.0))
    pb_no = PushButton("PB1", "in", "out_no", contact_type="NO")
    pb_nc = PushButton("PB2", "in", "out_nc", contact_type="NC")
    c_pb.add(pb_no)
    c_pb.add(pb_nc)
    c_pb.add(Resistor("Rno", "out_no", "0", resistance=1000.0))
    c_pb.add(Resistor("Rnc", "out_nc", "0", resistance=1000.0))

    sol0 = MNASolver(c_pb).solve_dc()
    assert sol0.node_voltages["out_no"] < 1e-4
    assert sol0.node_voltages["out_nc"] > 4.99

    pb_no.set_pressed(True)
    pb_nc.set_pressed(True)
    sol1 = MNASolver(c_pb).solve_dc()
    assert sol1.node_voltages["out_no"] > 4.99
    assert sol1.node_voltages["out_nc"] < 1e-4

    pb_no.set_pressed(False)
    pb_nc.set_pressed(False)
    sol2 = MNASolver(c_pb).solve_dc()
    assert sol2.node_voltages["out_no"] < 1e-4
    assert sol2.node_voltages["out_nc"] > 4.99

    # 2. SPDTSwitch 3-pin A/B routing
    c_spdt = Circuit()
    c_spdt.add(Ground("G1", "0"))
    c_spdt.add(DCVoltageSource("V1", "com", "0", voltage=12.0))
    sw = SPDTSwitch("SW1", "com", "load_a", "load_b", position="A")
    c_spdt.add(sw)
    c_spdt.add(Resistor("Ra", "load_a", "0", resistance=1000.0))
    c_spdt.add(Resistor("Rb", "load_b", "0", resistance=2000.0))

    r_a = MNASolver(c_spdt).solve_dc()
    assert r_a.node_voltages["load_a"] > 11.99
    assert r_a.node_voltages["load_b"] < 1e-4

    assert sw.toggle() == "B"
    r_b = MNASolver(c_spdt).solve_dc()
    assert r_b.node_voltages["load_a"] < 1e-4
    assert r_b.node_voltages["load_b"] > 11.99

    # 3. CenterTapTransformer anti-phase secondaries in AC + Full-Wave Rectifier in Transient
    c_ac = Circuit()
    c_ac.add(Ground("G1", "0"))
    c_ac.add(ACVoltageSource("V1", "p1", "0", amplitude=10.0, frequency=100.0))
    ct_xf = CenterTapTransformer(
        "T1",
        "p1",
        "0",
        "s1",
        "0",
        "s2",
        l_primary=10.0,
        l_secondary_total=2.5,
        r_winding=0.05,
        is_ideal=True,
    )
    c_ac.add(ct_xf)
    c_ac.add(Resistor("R1", "s1", "0", resistance=1000.0))
    c_ac.add(Resistor("R2", "s2", "0", resistance=1000.0))

    ac_res = run_ac_sweep(c_ac, frequencies_hz=[100.0], stimulus_amplitude=10.0)
    v_s1 = complex(ac_res.node_phasors["s1"][0])
    v_s2 = complex(ac_res.node_phasors["s2"][0])
    assert abs(v_s1) == pytest.approx(2.5, rel=0.02)
    assert abs(v_s2) == pytest.approx(2.5, rel=0.02)
    phase_diff = abs(cmath.phase(v_s1 / v_s2))
    assert phase_diff == pytest.approx(math.pi, abs=0.05)

    # Full-wave 2-diode rectifier: 10V peak 100Hz -> 1:1 (nh=0.5 -> 5V each half) -> 200Hz positive peaks
    c_rect = Circuit()
    c_rect.add(Ground("G1", "0"))
    c_rect.add(ACVoltageSource("V1", "p1", "0", amplitude=10.0, frequency=100.0))
    c_rect.add(
        CenterTapTransformer(
            "T1",
            "p1",
            "0",
            "s1",
            "0",
            "s2",
            l_primary=10.0,
            l_secondary_total=10.0,
            r_winding=0.05,
            is_ideal=True,
        )
    )
    c_rect.add(Diode("D1", "s1", "vout"))
    c_rect.add(Diode("D2", "s2", "vout"))
    c_rect.add(Resistor("Rload", "vout", "0", resistance=1000.0))

    tr = MNASolver(c_rect).solve_transient(0.01, dt=2.5e-4)
    # Peak at +half cycle (~2.5ms) and negative half cycle (~7.5ms) should both exceed +4.0V
    vout_arr = tr.node_voltages["vout"]
    v_pos_half = float(vout_arr[(tr.times >= 0.002) & (tr.times <= 0.003)].max())
    v_neg_half = float(vout_arr[(tr.times >= 0.007) & (tr.times <= 0.008)].max())
    assert v_pos_half > 4.0
    assert v_neg_half > 4.0

    # 4. Scene placement, palette icons, and .circ save/load round-trip
    lib = SymbolLibrary()
    scene = CircuitScene(lib)
    for cid in ("push_button", "spdt_switch", "center_tap_transformer"):
        pm = lib.create_palette_icon(cid, size=(44, 28)).pixmap(QSize(44, 28), 3.0)
        assert not pm.isNull()
    it_pb = scene.place_new_component("push_button", QPointF(-100.0, 0.0))
    it_sw = scene.place_new_component("spdt_switch", QPointF(0.0, 0.0))
    it_ct = scene.place_new_component("center_tap_transformer", QPointF(140.0, 0.0))
    assert scene.set_push_button_pressed(it_pb, True) is True
    assert it_pb.symbol_state == "closed"
    assert scene.toggle_spdt_switch_item(it_sw) == "B"
    assert it_sw.symbol_state == "B"
    assert it_ct.component.component_type == "center_tap_transformer"

    circ_path = tmp_path / "o4_new_parts.circ"
    save_document(circ_path, scene.to_document())
    doc = load_document(circ_path)
    loaded_by_type = {p.component.component_type: p.component for p in doc.placed}
    assert isinstance(loaded_by_type["push_button"], PushButton)
    assert loaded_by_type["push_button"].is_pressed is True
    assert isinstance(loaded_by_type["spdt_switch"], SPDTSwitch)
    assert loaded_by_type["spdt_switch"].position == "B"
    assert isinstance(loaded_by_type["center_tap_transformer"], CenterTapTransformer)


def test_o5_bom_grouping_and_clean_light_schematic_export(
    qapp: QApplication, tmp_path
) -> None:
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor

    from circuitsim.app.themes import ThemeMode
    from circuitsim.canvas.export import (
        ExportReportDialog,
        compute_schematic_bounds,
        copy_clean_schematic_to_clipboard,
        export_publication_png,
        export_publication_svg,
    )
    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components.diode import Diode
    from circuitsim.components.ground import Ground
    from circuitsim.components.meters import Voltmeter
    from circuitsim.components.net_label import NetLabel
    from circuitsim.components.resistor import Resistor
    from circuitsim.dialogs.bom_dialog import BOMDialog
    from circuitsim.io.bom import bom_to_csv, bom_to_markdown, generate_bom

    # 1. Qt-free BOM grouping, natural designator sort, and instrument filtering
    comps = [
        Resistor("R10", "a", "b", resistance=1000.0),
        Resistor("R2", "b", "c", resistance=1000.0),
        Resistor("R1", "c", "d", resistance=1000.0),
        Resistor("R3", "d", "0", resistance=4700.0),
        Diode("D1", "a", "0", model_name="1N5819"),
        Ground("GND1", "0"),
        NetLabel("NET1", "a", net_name="VCC"),
        Voltmeter("VM1", "a", "0"),
    ]
    rows_no_inst = generate_bom(comps, include_instruments=False)
    assert [r.component_type for r in rows_no_inst].count("ground") == 0
    assert [r.component_type for r in rows_no_inst].count("net_label") == 0
    assert [r.component_type for r in rows_no_inst].count("voltmeter") == 0
    assert len(rows_no_inst) == 3
    r_1k = next(r for r in rows_no_inst if r.designators[0] == "R1")
    assert r_1k.quantity == 3
    assert r_1k.designators == ("R1", "R2", "R10")

    rows_with_inst = generate_bom(comps, include_instruments=True)
    assert len(rows_with_inst) == 4
    assert any(r.component_type == "voltmeter" for r in rows_with_inst)

    csv_text = bom_to_csv(rows_no_inst)
    md_text = bom_to_markdown(rows_no_inst)
    assert "R1, R2, R10" in csv_text
    assert "1N5819" in csv_text
    assert "| 3 | R1, R2, R10 |" in md_text
    assert "1N5819" in md_text

    # 2. BOMDialog UI + Copy Markdown
    bom_dlg = BOMDialog(comps)
    try:
        assert bom_dlg.table.rowCount() == 3
        assert "5 parts" in bom_dlg.summary_label.text()
        bom_dlg.include_instruments_cb.setChecked(True)
        assert bom_dlg.table.rowCount() == 4
        bom_dlg.btn_copy_md.click()
        assert "R1, R2, R10" in QApplication.clipboard().text()
    finally:
        bom_dlg.close()

    # 3. Clean light-paper export from dark theme, note bounds, and clipboard copy
    lib = SymbolLibrary()
    scene = CircuitScene(lib, theme=ThemeMode.DARK)
    it_r = scene.place_new_component("resistor", QPointF(0.0, 0.0))
    it_r.setSelected(True)
    scene.add_note("Lab Note: Vin = 5V", pos_px=(340.0, 220.0))
    bounds = compute_schematic_bounds(scene)
    assert bounds is not None
    assert bounds.right() >= 340.0
    assert bounds.bottom() >= 220.0

    clip_img = copy_clean_schematic_to_clipboard(scene, dpi_scale=2)
    assert clip_img is not None
    assert clip_img.width() > 300
    corner = QColor(clip_img.pixel(2, 2))
    assert (corner.red(), corner.green(), corner.blue()) == (255, 255, 255)
    assert scene.theme == ThemeMode.DARK
    assert not QApplication.clipboard().image().isNull()

    png_out = tmp_path / "clean_report.png"
    svg_out = tmp_path / "clean_report.svg"
    assert export_publication_png(scene, png_out, scale=2.0) is True
    assert png_out.is_file() and png_out.stat().st_size > 200
    assert export_publication_svg(scene, svg_out) is True
    assert "<svg" in svg_out.read_text(encoding="utf-8")

    rep_dlg = ExportReportDialog(scene, default_stem="lab1")
    try:
        assert rep_dlg.light_paper_cb.isChecked() is True
        assert rep_dlg.selected_dpi_scale() == 2
        rep_dlg.btn_copy_clip.click()
        assert rep_dlg.copied_to_clipboard is True
    finally:
        rep_dlg.close()


def test_o6_bode_3db_metrics_and_ee_calculators(
    qapp: QApplication, tmp_path
) -> None:
    import math
    import numpy as np

    from circuitsim.app.instruments_panel import BenchtopInstrumentsDialog
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.components.capacitor import Capacitor
    from circuitsim.components.ground import Ground
    from circuitsim.components.inductor import Inductor
    from circuitsim.components.resistor import Resistor
    from circuitsim.components.sources import ACVoltageSource
    from circuitsim.dialogs.calculators_dialog import CalculatorsDialog
    from circuitsim.engine.ac_analysis import compute_bode_metrics, run_ac_sweep
    from circuitsim.engine.calculators import (
        design_led_resistor,
        design_ne555_timer,
        design_rc_rlc_filter,
        design_voltage_divider,
    )
    from circuitsim.engine.netlist import Circuit

    # 1. RC Low-Pass filter -3 dB cutoff accuracy (R=1k, C=159.155 nF -> fc = 1000 Hz)
    c_rc = Circuit()
    c_rc.add(Ground("G1", "0"))
    c_rc.add(ACVoltageSource("V1", "vin", "0", amplitude=1.0, frequency=1000.0))
    c_rc.add(Resistor("R1", "vin", "vout", resistance=1000.0))
    c_rc.add(Capacitor("C1", "vout", "0", capacitance=1.0 / (2.0 * math.pi * 1000.0 * 1000.0)))
    ac_rc = run_ac_sweep(c_rc, f_start=10.0, f_stop=1e5, points_per_decade=50)
    freqs, db_arr, deg_arr = ac_rc.bode("vout")
    m_rc = compute_bode_metrics(freqs, db_arr, deg_arr)
    assert m_rc.classification == "lowpass"
    assert m_rc.f_high_3db_hz is not None
    assert m_rc.f_high_3db_hz == pytest.approx(1000.0, rel=0.02)
    assert m_rc.peak_gain_db == pytest.approx(0.0, abs=0.05)

    # 2. Series RLC Bandpass filter: R=50, L=10mH, C=100nF -> BW = R / (2*pi*L) = 795.77 Hz
    c_rlc = Circuit()
    c_rlc.add(Ground("G1", "0"))
    c_rlc.add(ACVoltageSource("V1", "vin", "0", amplitude=1.0, frequency=1000.0))
    c_rlc.add(Inductor("L1", "vin", "n1", inductance=10e-3))
    c_rlc.add(Capacitor("C1", "n1", "vout", capacitance=100e-9))
    c_rlc.add(Resistor("R1", "vout", "0", resistance=50.0))
    ac_rlc = run_ac_sweep(c_rlc, f_start=500.0, f_stop=50_000.0, points_per_decade=80)
    m_rlc = compute_bode_metrics(*ac_rlc.bode("vout"))
    assert m_rlc.classification == "bandpass"
    assert m_rlc.f_low_3db_hz is not None and m_rlc.f_high_3db_hz is not None
    assert m_rlc.bandwidth_hz is not None
    expected_bw = 50.0 / (2.0 * math.pi * 10e-3)
    assert m_rlc.bandwidth_hz == pytest.approx(expected_bw, rel=0.05)

    # 3. Synthetic Gain/Phase margins check
    f_syn = np.logspace(1, 5, 400)
    db_syn = 20.0 - 20.0 * np.log10(f_syn / 100.0)  # crosses 0 dB at 1000 Hz
    ph_syn = -90.0 - 90.0 * (f_syn / 3000.0)  # at 1000Hz: -120 deg -> PM=60; at 3000Hz: -180 deg -> db=-9.54 -> GM=+9.54
    m_syn = compute_bode_metrics(f_syn, db_syn, ph_syn)
    assert m_syn.unity_gain_freq_hz == pytest.approx(1000.0, rel=0.02)
    assert m_syn.phase_margin_deg == pytest.approx(60.0, abs=1.5)
    assert m_syn.gain_margin_db == pytest.approx(20.0 * math.log10(3.0), abs=0.4)

    # 4. BenchtopInstrumentsDialog renders Bode metrics in readout label
    inst_dlg = BenchtopInstrumentsDialog()
    try:
        inst_dlg.run_ac_analysis(c_rc, probe_node="vout", f_start=10.0, f_stop=1e5, points_per_decade=40)
        assert inst_dlg.latest_bode_metrics is not None
        assert "fH(-3dB)" in inst_dlg.bode_readout_label.text()
    finally:
        inst_dlg.close()

    # 5. EE Pocket Calculators physics & Modeless CalculatorsDialog + MainWindow integration
    led_des = design_led_resistor(5.0, 2.0, 0.02, series="E24")
    assert led_des.r_exact_ohm == pytest.approx(150.0)
    assert led_des.r_standard_ohm == pytest.approx(150.0)
    assert led_des.recommended_rating_w >= 0.125

    div_opts = design_voltage_divider(12.0, 3.3, r_scale_ohm=10_000.0, series="E24", top_n=3)
    assert len(div_opts) == 3
    assert div_opts[0].error_pct < 1.0
    assert div_opts[0].v_out_actual == pytest.approx(3.3, abs=0.05)

    flt_res = design_rc_rlc_filter(r_ohm=1000.0, f_target_hz=1000.0, solve_for="c")
    assert flt_res.c_f == pytest.approx(1.0 / (2.0 * math.pi * 1e6), rel=1e-4)
    assert flt_res.f_c_hz == pytest.approx(1000.0, rel=1e-4)

    t_ast = design_ne555_timer(mode="astable", r_a_ohm=10_000.0, r_b_ohm=10_000.0, c_f=10e-6)
    expected_f = 1.0 / (math.log(2.0) * 30_000.0 * 10e-6)
    assert t_ast.freq_hz == pytest.approx(expected_f, rel=1e-4)
    assert t_ast.duty_pct == pytest.approx(200.0 / 3.0, rel=1e-3)

    t_mono = design_ne555_timer(mode="monostable", r_a_ohm=100_000.0, c_f=10e-6)
    assert t_mono.t_high_s == pytest.approx(math.log(3.0) * 1.0, rel=1e-4)

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "settings"))
    try:
        calc_dlg = win.show_calculators_dialog()
        assert isinstance(calc_dlg, CalculatorsDialog)
        assert calc_dlg.isModal() is False
        assert calc_dlg.tabs.count() == 4
        assert "150" in calc_dlg.led_result_label.text()
        calc_dlg.led_vs_edit.setText("9")
        assert "360" in calc_dlg.led_result_label.text()
        calc_dlg.t555_mode_combo.setCurrentIndex(1)
        assert "One-Shot" in calc_dlg.t555_result_label.text()
        calc_dlg.close()
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()
        qapp.processEvents()


def test_o2b_palette_icons_never_overflow_row_and_have_clean_margins(
    qapp: QApplication,
) -> None:
    import numpy as np
    from PySide6.QtCore import QSize, Qt

    from circuitsim.app.palette_dock import ComponentPaletteWidget
    from circuitsim.app.themes import DARK_PALETTE, LIGHT_PALETTE, ThemeMode, build_stylesheet
    from circuitsim.canvas.symbol_renderer import SymbolLibrary

    lib = SymbolLibrary()
    for theme, qss_palette in (
        (ThemeMode.DARK, DARK_PALETTE),
        (ThemeMode.LIGHT, LIGHT_PALETTE),
    ):
        palette = ComponentPaletteWidget(lib, theme=theme)
        palette.setStyleSheet(build_stylesheet(qss_palette))
        palette.resize(260, 720)
        palette.show()
        qapp.processEvents()
        try:
            tree = palette.tree
            assert tree.iconSize() == QSize(40, 22)
            tested_count = 0

            for i in range(tree.topLevelItemCount()):
                cat_item = tree.topLevelItem(i)
                assert cat_item is not None
                cat_item.setExpanded(True)
                qapp.processEvents()

                for j in range(cat_item.childCount()):
                    item = cat_item.child(j)
                    assert item is not None
                    cid = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
                    row_rect = tree.visualItemRect(item)
                    assert row_rect.height() >= tree.iconSize().height() + 6, (
                        f"{cid} row height {row_rect.height()} too small for icon {tree.iconSize().height()}"
                    )

                    pm = item.icon(0).pixmap(QSize(40, 22), 3.0)
                    assert not pm.isNull()
                    assert pm.width() == 120 and pm.height() == 66
                    img = pm.toImage()
                    buf = img.constBits()
                    arr = np.frombuffer(
                        buf, dtype=np.uint8, count=img.height() * img.bytesPerLine()
                    ).reshape(img.height(), img.bytesPerLine())
                    rgba = arr[:, : img.width() * 4].reshape(img.height(), img.width(), 4)
                    alpha = rgba[:, :, 3]

                    assert int(alpha[:3, :].max()) == 0, f"{cid} overflows top 3 px rows"
                    assert int(alpha[-3:, :].max()) == 0, f"{cid} overflows bottom 3 px rows"

                    ys, _xs = np.where(alpha > 16)
                    assert len(ys) > 25, f"{cid} has too few opaque pixels"
                    weights = alpha[alpha > 16].astype(np.float64)
                    y_com = float(np.dot(ys, weights) / weights.sum())
                    center_y = (img.height() - 1) / 2.0
                    assert abs(y_com - center_y) <= 0.25 * (img.height() / 2.0), (
                        f"{cid} vertically off-center (y_com={y_com:.1f} vs {center_y:.1f})"
                    )
                    tested_count += 1

            assert tested_count >= 30
        finally:
            palette.close()
            qapp.processEvents()


def test_o7c_counter4bit_float_count_and_open_circuit_no_crash(
    qapp: QApplication, tmp_path
) -> None:
    """O7c: Coerce float initial_count/count to int and open .circ files with Counter4Bit safely."""
    import ast
    import json
    from pathlib import Path

    from PySide6.QtCore import QPointF

    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.canvas.connectivity import PlacedComponentSpec
    from circuitsim.components.mcu import MCUBlock
    from circuitsim.components.sequential import (
        Counter4Bit,
        DFlipFlop,
        JKFlipFlop,
        SevenSegDisplay,
    )
    from circuitsim.io.circ_serializer import (
        CircuitDocument,
        dumps_document,
        loads_document,
    )

    # 0. Verify Qt-free guarantee on sequential.py, base.py, and circ_serializer.py
    repo_root = Path(__file__).resolve().parent.parent
    for rel_path in (
        "src/circuitsim/components/sequential.py",
        "src/circuitsim/components/base.py",
        "src/circuitsim/io/circ_serializer.py",
    ):
        tree = ast.parse((repo_root / rel_path).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("PySide6", "PyQt")), alias.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("PySide6", "PyQt")), node.module

    # 1. Direct Counter4Bit / sequential / MCU float resilience
    cnt = Counter4Bit("CNT4", initial_count=3.0)
    assert isinstance(cnt.initial_count, int) and cnt.initial_count == 3
    assert isinstance(cnt.count, int) and cnt.count == 3

    cnt.initial_count = 7.0  # type: ignore[assignment]
    cnt.count = 7.0  # type: ignore[assignment]
    cnt.reset_state()
    cnt._sync_outputs()
    assert isinstance(cnt.count, int) and cnt.count == 7
    assert cnt.display_value == "0x7 (0111)"

    dff = DFlipFlop("DFF1", initial_q=1.0)  # type: ignore[arg-type]
    assert dff.initial_q is True and dff.state_q is True
    jk = JKFlipFlop("JK1", initial_q=1.0)  # type: ignore[arg-type]
    assert jk.initial_q is True and jk.state_q is True
    seg = SevenSegDisplay("SEG1")
    seg.value_nibble = 10.0  # type: ignore[assignment]
    assert isinstance(seg.value_nibble, int) and seg.decoded_hex_char == "A"
    mcu = MCUBlock("U1", adc_bits=10.0)  # type: ignore[arg-type]
    mcu.adc_bits = 12.0  # type: ignore[assignment]
    assert isinstance(mcu.adc_bits, int) and mcu.adc_bits == 12
    assert mcu.read_adc("A0") == 0

    # 2. .circ serializer preserves int AND accepts legacy float initial_count JSON
    raw_doc = CircuitDocument(
        placed=[PlacedComponentSpec(component=cnt, center_px=(100.0, 100.0))]
    )
    saved_json = dumps_document(raw_doc)
    payload = json.loads(saved_json)
    assert isinstance(payload["components"][0]["settings"]["initial_count"], int)
    assert payload["components"][0]["settings"]["initial_count"] == 7

    payload["components"][0]["settings"]["initial_count"] = 9.0
    loaded_legacy = loads_document(json.dumps(payload))
    loaded_cnt = loaded_legacy.placed[0].component
    assert isinstance(loaded_cnt, Counter4Bit)
    assert isinstance(loaded_cnt.initial_count, int) and loaded_cnt.initial_count == 9
    assert isinstance(loaded_cnt.count, int) and loaded_cnt.count == 9

    # 3. MainWindow place, edit_component_parameters(float), save, open_path() -> stop_simulation()
    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "settings"))
    try:
        scene = win.circuit_scene
        c_item = scene.place_new_component("counter_4bit", QPointF(0, 0))
        scene.place_new_component("seven_seg_display", QPointF(160, 0))
        scene.place_new_component("d_flipflop", QPointF(0, 120))
        scene.place_new_component("jk_flipflop", QPointF(160, 120))
        assert isinstance(c_item.component, Counter4Bit)

        scene.edit_component_parameters(c_item, {"initial_count": 5.0, "count": 5.0})
        assert isinstance(c_item.component.initial_count, int)
        assert isinstance(c_item.component.count, int)
        assert c_item.component.initial_count == 5

        circ_path = tmp_path / "cnt4_test.circ"
        assert win.save_to_path(circ_path) is True

        # Inject legacy float value into v2 saved file to exercise open_path() under both integer and float files
        raw_v2 = json.loads(circ_path.read_text(encoding="utf-8"))
        for comp_entry in raw_v2["components"]:
            if comp_entry["type"] == "counter_4bit":
                comp_entry["settings"]["initial_count"] = 6.0
        legacy_path = tmp_path / "cnt4_legacy_float.circ"
        legacy_path.write_text(json.dumps(raw_v2, indent=2), encoding="utf-8")

        assert win.open_path(circ_path) is True
        assert win.open_path(legacy_path) is True

        opened_cnt = next(
            it.component
            for it in win.circuit_scene.placed_items
            if isinstance(it.component, Counter4Bit)
        )
        assert isinstance(opened_cnt.initial_count, int)
        assert isinstance(opened_cnt.count, int)
        assert opened_cnt.count == 6
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()
        qapp.processEvents()


def test_o8_rlc_meter_exact_r_l_c_rlc_and_ext_source_warning(
    qapp: QApplication, tmp_path
) -> None:
    """O8: Active RLC/LCR meter engine, resonance, ext-source warning, UI, palette & .circ."""
    import ast
    import math
    from pathlib import Path

    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtWidgets import QSlider

    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.rlc_panel import RLCMeterDialog
    from circuitsim.app.settings import AppSettings
    from circuitsim.canvas.connectivity import PlacedComponentSpec
    from circuitsim.components.capacitor import Capacitor
    from circuitsim.components.factory import KNOWN_COMPONENT_TYPES
    from circuitsim.components.function_generator import FunctionGenerator
    from circuitsim.components.ground import Ground
    from circuitsim.components.inductor import Inductor
    from circuitsim.components.resistor import Resistor
    from circuitsim.components.rlc_meter import RLCMeter
    from circuitsim.dialogs.quick_place_dialog import QuickPlaceDialog
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.rlc_meter import (
        measure_rlc_impedance,
        sweep_rlc_standard_frequencies,
    )
    from circuitsim.io.circ_serializer import (
        CircuitDocument,
        dumps_document,
        loads_document,
    )

    # 0. Verify Qt-free guarantee on rlc_meter component & engine modules
    repo_root = Path(__file__).resolve().parent.parent
    for rel_path in (
        "src/circuitsim/components/rlc_meter.py",
        "src/circuitsim/engine/rlc_meter.py",
    ):
        tree = ast.parse((repo_root / rel_path).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("PySide6", "PyQt")), alias.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("PySide6", "PyQt")), node.module

    assert "rlc_meter" in KNOWN_COMPONENT_TYPES

    # 1. Standalone Capacitor C1 = 10 uF with NO Ground at 1 kHz
    c_only = Circuit()
    lcr_c = RLCMeter("LCR1", "n_hi", "n_lo", test_frequency_hz=1000.0)
    c_only.add(lcr_c)
    c_only.add(Capacitor("C1", "n_hi", "n_lo", capacitance=10e-6, esr=0.0))
    res_c = measure_rlc_impedance(c_only, lcr_c)
    assert res_c.valid is True
    assert res_c.status == "OK"
    assert res_c.detected_type == "C"
    assert res_c.c_series_f == pytest.approx(10e-6, rel=0.02)
    assert res_c.z_mag_ohm == pytest.approx(15.9155, rel=0.02)
    assert res_c.phase_deg == pytest.approx(-90.0, abs=2.0)
    assert "e+" not in res_c.primary_value_text.lower()
    assert "e-" not in res_c.primary_value_text.lower()
    assert "e+" not in lcr_c.display_value.lower()

    # 2. Frequency dependence on L1 = 10 mH (100 Hz vs 10 kHz -> 100x |Z|, constant L)
    c_ind = Circuit()
    lcr_l = RLCMeter("LCR1", "n1", "n2", test_frequency_hz=100.0)
    c_ind.add(lcr_l)
    c_ind.add(Inductor("L1", "n1", "n2", inductance=10e-3, dcr=0.0))
    res_l_100 = measure_rlc_impedance(c_ind, lcr_l)
    assert res_l_100.status == "OK"
    assert res_l_100.detected_type == "L"
    assert res_l_100.l_series_h == pytest.approx(10e-3, rel=0.02)
    assert res_l_100.z_mag_ohm == pytest.approx(2.0 * math.pi * 100.0 * 10e-3, rel=0.02)
    assert res_l_100.phase_deg == pytest.approx(90.0, abs=2.0)

    lcr_l.test_frequency_hz = 10_000.0
    res_l_10k = measure_rlc_impedance(c_ind, lcr_l)
    assert res_l_10k.l_series_h == pytest.approx(10e-3, rel=0.02)
    assert res_l_10k.z_mag_ohm / res_l_100.z_mag_ohm == pytest.approx(100.0, rel=0.02)

    # 3. Series RLC Resonance: R=100 Ohm, L=10 mH, C=10 uF -> f0 ~ 503.29 Hz
    f0 = 1.0 / (2.0 * math.pi * math.sqrt(10e-3 * 10e-6))
    c_rlc = Circuit()
    lcr_rlc = RLCMeter("LCR1", "n_hi", "n_lo", test_frequency_hz=f0)
    c_rlc.add(lcr_rlc)
    c_rlc.add(Resistor("R1", "n_hi", "n_1", resistance=100.0))
    c_rlc.add(Inductor("L1", "n_1", "n_2", inductance=10e-3, dcr=0.0))
    c_rlc.add(Capacitor("C1", "n_2", "n_lo", capacitance=10e-6, esr=0.0))

    res_res = measure_rlc_impedance(c_rlc, lcr_rlc)
    assert res_res.status == "OK"
    assert res_res.z_mag_ohm == pytest.approx(100.0, rel=0.03)
    assert abs(res_res.phase_deg) < 2.0
    assert res_res.detected_type == "R"

    lcr_rlc.test_frequency_hz = 100.0
    res_below = measure_rlc_impedance(c_rlc, lcr_rlc)
    assert res_below.phase_deg < -45.0
    assert res_below.detected_type == "C"

    lcr_rlc.test_frequency_hz = 2000.0
    res_above = measure_rlc_impedance(c_rlc, lcr_rlc)
    assert res_above.phase_deg > 45.0
    assert res_above.detected_type == "L"

    # Parallel equivalent model accuracy on R || C
    c_par = Circuit()
    lcr_par = RLCMeter("LCR1", "a", "b", test_frequency_hz=1000.0, equivalent_model="PAR")
    c_par.add(lcr_par)
    c_par.add(Resistor("R1", "a", "b", resistance=100.0))
    c_par.add(Capacitor("C1", "a", "b", capacitance=1e-6, esr=0.0))
    res_par = measure_rlc_impedance(c_par, lcr_par)
    assert res_par.r_parallel_ohm == pytest.approx(100.0, rel=0.01)
    assert res_par.c_parallel_f == pytest.approx(1e-6, rel=0.01)

    # 4. External Source Detection + Amber Banner visibility toggle
    c_ext = Circuit()
    lcr_ext = RLCMeter("LCR1", "n_out", "0", test_frequency_hz=1000.0)
    fg1 = FunctionGenerator("FG1", "n_out", "0", amplitude=5.0, frequency=100.0, output_enabled=True)
    c_ext.add(lcr_ext)
    c_ext.add(Ground("GND1", "0"))
    c_ext.add(Capacitor("C1", "n_out", "0", capacitance=10e-6, esr=0.0))
    c_ext.add(fg1)
    res_ext = measure_rlc_impedance(c_ext, lcr_ext)
    assert "FG1" in res_ext.external_sources_detected
    assert res_ext.status == "OK"

    # 5. OPEN & SHORT terminal conditions
    c_open = Circuit()
    lcr_open = RLCMeter("LCR1", "unwired_hi", "unwired_lo")
    c_open.add(lcr_open)
    res_open = measure_rlc_impedance(c_open, lcr_open)
    assert res_open.status == "OPEN"
    assert res_open.valid is False

    c_short = Circuit()
    lcr_short = RLCMeter("LCR1", "same", "same")
    c_short.add(lcr_short)
    res_short = measure_rlc_impedance(c_short, lcr_short)
    assert res_short.status == "SHORT"
    assert res_short.z_mag_ohm == 0.0

    # 6. Standard 5-frequency sweep helper
    sweep = sweep_rlc_standard_frequencies(c_ind, "LCR1")
    assert [m.test_frequency_hz for m in sweep] == [100.0, 120.0, 1000.0, 10000.0, 100000.0]

    # 7. Benchtop RLCMeterDialog GUI controls, ext warning banner, freq table & no QSlider (G2)
    dlg = RLCMeterDialog(lcr_ext, circuit_provider=lambda: c_ext)
    dlg.show()
    qapp.processEvents()
    try:
        assert not dlg.findChildren(QSlider), "G2 violation: QSlider in RLCMeterDialog"
        assert dlg.ext_warning_banner.isVisible() is True
        assert "FG1" in dlg.ext_warning_banner.text()

        fg1.output_enabled = False
        res_off = dlg.measure_now()
        assert res_off.external_sources_detected == []
        assert dlg.ext_warning_banner.isVisible() is False

        dlg.btn_freq_table.setChecked(True)
        qapp.processEvents()
        assert dlg.freq_table.isVisible() is True
        assert dlg.freq_table.rowCount() == 5
        assert "100 Hz" in dlg.freq_table.item(0, 0).text()

        dlg.set_measurement_mode("Z")
        dlg.set_test_frequency(10_000.0)
        assert lcr_ext.measurement_mode == "Z"
        assert lcr_ext.test_frequency_hz == pytest.approx(10_000.0)
        assert "|Z|" in dlg.lcd_primary_label.text()
    finally:
        dlg.close()
        qapp.processEvents()

    # 8. .circ serialization round-trip preserves RLCMeter settings
    lcr_ser = RLCMeter(
        "LCR9",
        "n1",
        "n2",
        test_frequency_hz=10_000.0,
        test_voltage_vrms=0.5,
        measurement_mode="L",
        equivalent_model="PAR",
        r_in=5e6,
    )
    doc = CircuitDocument(
        placed=[PlacedComponentSpec(component=lcr_ser, center_px=(120.0, 80.0))]
    )
    loaded = loads_document(dumps_document(doc))
    restored = loaded.placed[0].component
    assert isinstance(restored, RLCMeter)
    assert restored.test_frequency_hz == pytest.approx(10_000.0)
    assert restored.test_voltage_vrms == pytest.approx(0.5)
    assert restored.measurement_mode == "L"
    assert restored.equivalent_model == "PAR"
    assert restored.r_in == pytest.approx(5e6)

    # 9. Palette single-home under Instruments + QuickPlace alias + canvas double-click open
    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "settings"))
    try:
        tree = win.palette_widget.tree
        cats_with_rlc: list[str] = []
        for i in range(tree.topLevelItemCount()):
            cat_item = tree.topLevelItem(i)
            for j in range(cat_item.childCount()):
                if cat_item.child(j).data(0, Qt.ItemDataRole.UserRole) == "rlc_meter":
                    cats_with_rlc.append(cat_item.text(0))
        assert cats_with_rlc == ["Instruments"]

        qp = QuickPlaceDialog(win.circuit_scene.symbol_library)
        try:
            qp.search_input.setText("lcr")
            matches = [
                qp.results_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(qp.results_list.count())
            ]
            assert "rlc_meter" in matches
        finally:
            qp.close()

        item = win.circuit_scene.place_new_component("rlc_meter", QPointF(0.0, 0.0))
        assert item is not None
        assert item.component.name == "LCR1"
        assert "Double-click to open RLC Meter" in item.get_live_tooltip()
        opened_ok = win.circuit_view.open_quick_edit_for_item(item)
        assert opened_ok is True
        assert "LCR1" in win._rlc_dialogs
        qapp.processEvents()
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._switch_modified = False
        win.close()
        qapp.processEvents()









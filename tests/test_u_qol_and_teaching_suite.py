"""Phase U tests: Toolbar bugfix + 20 QoL, visual intuition & teaching features."""

from __future__ import annotations

import math
import os
from pathlib import Path
import time
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication, QPushButton, QToolButton

from circuitsim.app.main_window import MainWindow
from circuitsim.app.themes import ThemeMode
from circuitsim.canvas.scene import CircuitScene
from circuitsim.canvas.symbol_renderer import SymbolLibrary
from circuitsim.engine.simulation_session import (
    ProblemDiagnostic,
    SimulationState,
    compute_transport_controls_state,
)
from circuitsim.engine.solver import MNASolver
from circuitsim.wiring.model import FreeEnd, TerminalRef


@pytest.fixture(autouse=True)
def _isolate_user_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "ohmbench_user"))


def _pump(qapp: QApplication, ticks: int = 4) -> None:
    for _ in range(ticks):
        qapp.processEvents()


def test_u0_transport_bar_no_double_icon_no_emoji_and_unclipped_speed(qapp: QApplication) -> None:
    """U0: Run/Pause/Stop have monochrome vector icons without emoji glyphs; Speed >= 128 px fits 1024x768; Quick add uses keycap pills."""
    for state in (SimulationState.STOPPED, SimulationState.RUNNING, SimulationState.PAUSED, SimulationState.ERROR):
        ui = compute_transport_controls_state(state)
        for text in (
            ui.run_label,
            ui.run_icon_text,
            ui.pause_label,
            ui.pause_icon_text,
            ui.stop_label,
            ui.stop_icon_text,
        ):
            assert "▶" not in text
            assert "⏸" not in text
            assert "⏹" not in text

    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        win.resize(1024, 768)
        win.show()
        _pump(qapp, 6)

        assert win.speed_combo.isVisible()
        assert win.speed_combo.width() >= 128
        assert win.btn_run.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        assert win.btn_pause.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        assert win.btn_stop.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        assert not win.act_run.icon().isNull()
        assert not win.act_pause.icon().isNull()
        assert not win.act_stop.icon().isNull()
        assert "▶" not in win.act_run.iconText()
        assert "⏸" not in win.act_pause.iconText()
        assert "⏹" not in win.act_stop.iconText()

        strip = win.circuit_view.quick_strip
        res_btn = strip.buttons["resistor"]
        assert "[" not in res_btn.text()
        assert "]" not in res_btn.text()
        assert getattr(res_btn, "key_hint", "") == "R"
        # At 1024x768, viewport < 660 px switches quick-add strip cleanly to compact mode ("R").
        # Widen window so viewport >= 660 px and verify full name + separate keycap hint (no brackets).
        win.resize(1360, 840)
        _pump(qapp, 6)
        assert res_btn.text() == "Resistor"
        assert "[" not in res_btn.text()
        assert "]" not in res_btn.text()
        assert getattr(res_btn, "key_hint", "") == "R"
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_u1_auto_split_wire_on_drop_and_undo_redo(qapp: QApplication) -> None:
    """U1: Placing a 2-pin resistor squarely onto an existing wire splits it cleanly with single-step Undo/Redo + Live Net Highlight."""
    scene = CircuitScene(SymbolLibrary())
    try:
        v1 = scene.place_new_component("dc_voltage", QPointF(0.0, 100.0))
        gnd = scene.place_new_component("ground", QPointF(0.0, 200.0))
        assert v1 is not None and gnd is not None
        # Add an explicit long horizontal wire along y=40 from x=0 to x=240
        w_free = scene.add_wire([(0.0, 40.0), (240.0, 40.0)])
        assert w_free is not None
        n_wires_before = len(scene.wire_graph.wires)

        # Place resistor horizontally at (120, 40): terminals at (80, 40) and (160, 40) both lie inline on the wire
        r1 = scene.place_new_component("resistor", QPointF(120.0, 40.0), rotation_deg=0)
        assert r1 is not None
        assert len(scene.wire_graph.wires) == n_wires_before + 1
        assert scene.wire_graph.attached_wires(TerminalRef(r1.component.name, "a"))
        assert scene.wire_graph.attached_wires(TerminalRef(r1.component.name, "b"))

        # Live Net Highlighting highlights all connected wire segments cleanly
        r1_a_pt = r1.terminal_scene_positions_px()["a"]
        net_id = scene.update_net_highlight_at(QPointF(float(r1_a_pt[0]), float(r1_a_pt[1])))
        assert net_id is not None
        assert any(w.net_highlighted for w in scene.placed_wires)
        scene.update_net_highlight_at(None)
        assert not any(w.net_highlighted for w in scene.placed_wires)

        # Undo restores single unbroken wire and removes R1 cleanly
        scene.undo_stack.undo()
        assert len(scene.wire_graph.wires) == n_wires_before
        assert r1 not in scene.placed_items

        # Redo re-applies component + split cleanly
        scene.undo_stack.redo()
        assert len(scene.wire_graph.wires) == n_wires_before + 1
        assert r1 in scene.placed_items
    finally:
        scene.shutdown_scene()


def test_u1_duplicate_align_and_autofix_ground(qapp: QApplication) -> None:
    """U1: Smart Duplicate, Align/Distribute, and ProblemsPanel Auto-Fix resolve NO_GROUND cleanly."""
    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        win.show()
        _pump(qapp, 4)
        scene = win.circuit_scene

        # Build simple V1 + R1 loop WITHOUT Ground
        v1 = scene.place_new_component("dc_voltage", QPointF(0.0, 100.0))
        r1 = scene.place_new_component("resistor", QPointF(160.0, 140.0), rotation_deg=90)
        r2 = scene.place_new_component("resistor", QPointF(260.0, 200.0), rotation_deg=90)
        assert v1 is not None and r1 is not None and r2 is not None

        # Test Align & Distribute
        v1.setSelected(False)
        r1.setSelected(True)
        r2.setSelected(True)
        assert scene.align_selected("top") is True
        assert r1.pos().y() == pytest.approx(r2.pos().y())

        # Smart Duplicate clones selection with incremented refdes
        r2.setSelected(False)
        n_before = len(scene.placed_items)
        assert scene.duplicate_selected() is True
        assert len(scene.placed_items) == n_before + 1
        names = {it.component.name for it in scene.placed_items}
        assert "R3" in names

        # Wire V1 <-> R1 loop without ground, then populate ProblemsPanel and trigger Auto-Fix
        scene.undo_stack.undo()  # remove R3
        scene.clearSelection()
        r2.setSelected(True)
        scene.delete_selected(detach_unselected_wires=True)
        t_vp = v1.terminal_scene_positions_px()["pos"]
        t_vn = v1.terminal_scene_positions_px()["neg"]
        t_ra = r1.terminal_scene_positions_px()["a"]
        t_rb = r1.terminal_scene_positions_px()["b"]
        scene.add_wire([t_vp, t_ra])
        scene.add_wire([t_rb, t_vn])

        diag = ProblemDiagnostic(
            code="no_ground",
            severity="error",
            message="No ground connected: circuit requires a reference potential (0 V).",
            component_names=("V1", "R1"),
        )
        win.problems_dock.panel.update_diagnostics([diag])
        win.problems_dock.show()
        _pump(qapp, 3)

        top_item = win.problems_dock.panel.tree.topLevelItem(0)
        assert top_item is not None
        fix_btn = win.problems_dock.panel.tree.itemWidget(top_item, 3)
        assert isinstance(fix_btn, QPushButton)
        assert "Auto-Fix" in fix_btn.text()

        # Click Auto-Fix -> places Ground wired to V1.neg and circuit now solves cleanly!
        fix_btn.click()
        _pump(qapp, 4)

        assert any(it.component.component_type == "ground" for it in scene.placed_items)
        conn = scene.extract_connectivity_result()
        dc_res = MNASolver(conn.circuit).solve_dc()
        vpos_node = conn.component_nodes["V1"]["pos"]
        assert dc_res.node_voltages[vpos_node] == pytest.approx(v1.component.dc_voltage, abs=1e-4)
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_u2_e24_color_bands_thermal_stress_and_probe_badges(qapp: QApplication) -> None:
    """U2: Resistor 4-band colors + E24 snap, thermal stress warnings, Electron flow & ProbePinItem badges."""
    from PySide6.QtWidgets import QSlider
    from circuitsim.components.resistor import Resistor
    from circuitsim.engine.simulation_session import ComponentTelemetry, SimulationFrame
    from circuitsim.engine.teaching_helpers import (
        compute_differential_probe,
        evaluate_thermal_stress,
        resistance_to_color_bands,
        snap_to_e_series,
    )

    bands_4k7 = [name for name, _ in resistance_to_color_bands(4700.0)]
    assert bands_4k7 == ["Yellow", "Violet", "Red", "Gold"]
    bands_1k = [name for name, _ in resistance_to_color_bands(1000.0)]
    assert bands_1k == ["Brown", "Black", "Red", "Gold"]

    assert snap_to_e_series(4820.0, "E24") == pytest.approx(4700.0)
    assert snap_to_e_series(505.0, "E24") == pytest.approx(510.0)

    r_hot = Resistor("R1", "n1", "0", resistance=100.0)
    stress = evaluate_thermal_stress(r_hot, power=1.15)
    assert stress is not None
    assert stress.severity == "overload"
    assert "1.15 W exceeds" in stress.message

    diff = compute_differential_probe("N1", 9.0, "N2", 4.0)
    assert diff["delta_v"] == pytest.approx(5.0)

    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        win.show()
        _pump(qapp, 4)
        scene = win.circuit_scene

        v1 = scene.place_new_component("dc_voltage", QPointF(0.0, 100.0))
        r1 = scene.place_new_component("resistor", QPointF(160.0, 100.0), rotation_deg=90)
        gnd = scene.place_new_component("ground", QPointF(0.0, 200.0))
        assert v1 is not None and r1 is not None and gnd is not None
        scene.add_wire([v1.terminal_scene_positions_px()["pos"], r1.terminal_scene_positions_px()["a"]])
        scene.add_wire([r1.terminal_scene_positions_px()["b"], v1.terminal_scene_positions_px()["neg"]])
        scene.add_wire([v1.terminal_scene_positions_px()["neg"], gnd.terminal_scene_positions_px()["gnd"]])

        scene.edit_component_parameters(r1, {"resistance": 4820.0})
        scene.clearSelection()
        r1.setSelected(True)
        _pump(qapp, 3)

        assert not win.info_dock.findChildren(QSlider)
        assert win.inspector_widget.resistor_tools_widget.isVisible()
        win.inspector_widget.btn_snap_e24.click()
        _pump(qapp, 3)
        assert r1.component.resistance == pytest.approx(4700.0)

        # Pin a live node ProbePinItem & test Conventional vs Electron dot flow reversal
        conn = scene.extract_connectivity_result()
        n_pos = conn.component_nodes["V1"]["pos"]
        pin = scene.pin_probe_badge("node", n_pos, QPointF(40.0, 40.0), title=n_pos)
        assert pin in scene.pinned_probe_items

        scene.set_current_dots_enabled(True)
        frame = SimulationFrame(
            state=SimulationState.RUNNING,
            sim_time=0.01,
            dt=1e-3,
            speed_ratio=1.0,
            node_voltages={n_pos: 12.0, "0": 0.0},
            components={
                "V1": ComponentTelemetry(
                    name="V1",
                    component_type="dc_voltage",
                    display_value="12 V",
                    voltage=12.0,
                    current=-0.1,
                    power=-1.2,
                ),
                "R1": ComponentTelemetry(
                    name="R1",
                    component_type="resistor",
                    display_value="4.7 kΩ",
                    voltage=12.0,
                    current=0.1,
                    power=1.2,
                ),
            },
            diagnostics=(),
        )
        scene.apply_simulation_frame(frame)
        assert "12" in pin.value_text

        vel_conv = [w.dot_velocity for w in scene.placed_wires if abs(w.dot_velocity) > 0.0]
        assert vel_conv
        scene.set_current_flow_direction("electron")
        vel_elec = [w.dot_velocity for w in scene.placed_wires if abs(w.dot_velocity) > 0.0]
        assert all(pytest.approx(-vc) == ve for vc, ve in zip(vel_conv, vel_elec))

        scene.clear_pinned_probes()
        assert len(scene.pinned_probe_items) == 0
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_u3_all_12_example_circuits_load_and_simulate_cleanly(qapp: QApplication) -> None:
    """U3: All 12 curated examples load into CircuitScene, pass Circuit Doctor with 0 errors, and simulate cleanly."""
    from circuitsim.components import CustomChip
    from circuitsim.engine.circuit_doctor import run_circuit_doctor
    from circuitsim.engine.examples_catalog import EXAMPLES_CATALOG, build_example_document
    from circuitsim.engine.ngspice_driver import is_ngspice_available
    from circuitsim.engine.ngspice_netlist import run_ngspice_op, run_ngspice_transient
    from circuitsim.ui.examples_dialog import ExamplesGalleryDialog

    assert len(EXAMPLES_CATALOG) >= 12
    scene = CircuitScene(SymbolLibrary())
    try:
        for entry in EXAMPLES_CATALOG:
            doc = build_example_document(entry.id)
            scene.load_document(doc)
            assert len(scene.placed_items) >= 3, f"{entry.id} too few components"
            conn = scene.extract_connectivity_result()
            assert not conn.open_wire_ids, f"{entry.id} has open wires: {conn.open_wire_ids}"

            has_spice = any(
                isinstance(c, CustomChip)
                and getattr(c.definition, "backend", "") == "spice_subckt"
                for c in conn.circuit.flat_components()
            )
            nv = {}
            if has_spice:
                if is_ngspice_available():
                    if entry.id == "lm7805_regulator":
                        op = run_ngspice_op(conn.circuit)
                        nv = dict(op.node_voltages)
                        vout_n = conn.component_nodes["U1"]["3"]
                        assert nv[vout_n] == pytest.approx(5.0, abs=0.25)
                    else:
                        tr = run_ngspice_transient(conn.circuit, 2e-3, 1e-5)
                        vout_n = conn.component_nodes["U1"]["5"]
                        v_arr = tr.node_voltages[vout_n]
                        assert float(max(v_arr) - min(v_arr)) > 15.0
            else:
                solver = MNASolver(conn.circuit)
                dc = solver.solve_dc()
                nv = dict(dc.node_voltages)
                tr = solver.step_transient(1e-4)
                assert tr.node_voltages

            findings = run_circuit_doctor(conn.circuit, node_voltages=nv)
            errs = [f for f in findings if f.severity == "error"]
            assert not errs, f"{entry.id} Circuit Doctor errors: {errs}"
    finally:
        scene.shutdown_scene()

    from circuitsim.engine.examples_catalog import EXAMPLES_CATALOG

    dlg = ExamplesGalleryDialog(theme=ThemeMode.LIGHT)
    try:
        dlg.show()
        _pump(qapp, 2)
        assert dlg.list_widget.count() == len(EXAMPLES_CATALOG) and dlg.list_widget.count() >= 12
        dlg.search_edit.setText("LM7805")
        _pump(qapp, 2)
        assert dlg.list_widget.count() == 1
    finally:
        dlg.close()


def test_u3_guided_labs_verifier_and_circuit_explainer(qapp: QApplication) -> None:
    """U3: Guided Labs starters & verifiers work end-to-end, and Circuit Explainer detects functional stages."""
    from circuitsim.engine.circuit_explainer import explain_circuit
    from circuitsim.engine.examples_catalog import build_example_document
    from circuitsim.engine.guided_labs import (
        GUIDED_LABS,
        build_lab_starter,
        verify_lab_circuit,
    )
    from circuitsim.ui.explain_dialog import CircuitExplainerDialog
    from circuitsim.ui.guided_labs_dock import GuidedLabsDock

    assert len(GUIDED_LABS) == 6
    scene = CircuitScene(SymbolLibrary())
    try:
        # Lab 1: Starter fails -> change R2 to 1k -> passes
        scene.load_document(build_lab_starter("lab_voltage_divider"))
        res_fail = verify_lab_circuit("lab_voltage_divider", scene.extract_connectivity_result().circuit)
        assert res_fail.passed is False
        r2_item = next(it for it in scene.placed_items if it.component.name == "R2")
        scene.edit_component_parameters(r2_item, {"resistance": 1000.0})
        res_pass = verify_lab_circuit("lab_voltage_divider", scene.extract_connectivity_result().circuit)
        assert res_pass.passed is True and res_pass.score_pct == 100

        # Lab 2: Starter fails -> set R1 to 220 Ohm -> passes (10-20 mA)
        scene.load_document(build_lab_starter("lab_safe_led"))
        assert verify_lab_circuit("lab_safe_led", scene.extract_connectivity_result().circuit).passed is False
        r1_led = next(it for it in scene.placed_items if it.component.name == "R1")
        scene.edit_component_parameters(r1_led, {"resistance": 220.0})
        assert verify_lab_circuit("lab_safe_led", scene.extract_connectivity_result().circuit).passed is True

        # Lab 4: Starter fails -> set RF to 2k -> Gain = -2 passes
        scene.load_document(build_lab_starter("lab_inverting_amp"))
        assert verify_lab_circuit("lab_inverting_amp", scene.extract_connectivity_result().circuit).passed is False
        rf_item = next(it for it in scene.placed_items if it.component.name == "RF")
        scene.edit_component_parameters(rf_item, {"resistance": 2000.0})
        assert verify_lab_circuit("lab_inverting_amp", scene.extract_connectivity_result().circuit).passed is True

        # Lab 5: Half-wave rectifier starter verifies transient diode rectification
        scene.load_document(build_lab_starter("lab_half_wave_rectifier"))
        assert verify_lab_circuit("lab_half_wave_rectifier", scene.extract_connectivity_result().circuit).passed is True

        # Explainer tests across Divider, RC Low-Pass, Op-Amp Inverting, and LM7805_SPICE
        scene.load_document(build_example_document("rc_lowpass_filter"))
        exp_rc = explain_circuit(scene.extract_connectivity_result().circuit)
        assert any("Low-Pass" in b.title for b in exp_rc.blocks)
        assert any("1 kHz" in f or "1.00 kHz" in f or "fc" in f for f in exp_rc.formulas)

        scene.load_document(build_example_document("opamp_inverting_amp"))
        exp_oa = explain_circuit(scene.extract_connectivity_result().circuit)
        assert any("Inverting" in b.title for b in exp_oa.blocks)

        scene.load_document(build_example_document("lm7805_regulator"))
        exp_reg = explain_circuit(scene.extract_connectivity_result().circuit)
        assert any("LM7805" in b.title for b in exp_reg.blocks)
    finally:
        scene.shutdown_scene()

    dock = GuidedLabsDock(theme=ThemeMode.LIGHT)
    dlg = CircuitExplainerDialog(exp_reg, theme=ThemeMode.LIGHT)
    try:
        dock.show()
        dlg.show()
        _pump(qapp, 2)
        dock.set_check_result(res_pass)
        assert "PASSED (100%)" in dock.result_lbl.text()
    finally:
        dock.close()
        dlg.close()


def test_u3_annotations_roundtrip_ohm_json(tmp_path: Path, qapp: QApplication) -> None:
    """U3: AnnotationItem / SchematicNoteItem persists across .ohm / .circ JSON save and reload."""
    from circuitsim.canvas.note_item import AnnotationItem, SchematicNoteItem
    from circuitsim.wiring.serializer import load_document_v2, save_document_v2

    assert AnnotationItem is SchematicNoteItem
    scene = CircuitScene(SymbolLibrary())
    try:
        r1 = scene.place_new_component("resistor", QPointF(0.0, 0.0))
        note = scene.add_note(
            text="Divider midpoint = 2.5V",
            color="blue",
            font_size=13,
            pos_px=(120.0, 80.0),
        )
        assert r1 is not None and note is not None

        ohm_path = tmp_path / "annotated_circuit.ohm"
        save_document_v2(ohm_path, scene.to_document_v2())
        doc = load_document_v2(ohm_path)
        scene.load_document(doc)

        assert len(scene.note_items) == 1
        loaded_note = scene.note_items[0]
        assert loaded_note.text == "Divider midpoint = 2.5V"
        assert loaded_note.color_key == "blue"
        assert loaded_note.font_size == 13
        assert (loaded_note.pos().x(), loaded_note.pos().y()) == pytest.approx((120.0, 80.0))
    finally:
        scene.shutdown_scene()


def test_u4_command_palette_bom_svg_export_and_autosave(tmp_path: Path, qapp: QApplication) -> None:
    """U4: Command Palette fuzzy execution, BOM CSV + SVG + PDF export, Shortcut Cheat Sheet, and Autosave recovery."""
    from circuitsim.canvas.export import export_publication_svg, export_schematic_pdf
    from circuitsim.engine.examples_catalog import build_example_document
    from circuitsim.io.autosave import (
        clear_autosave_snapshot,
        has_autosave_snapshot,
        load_autosave_snapshot,
        write_autosave_snapshot,
    )
    from circuitsim.io.bom_export import export_bom_csv_simple
    from circuitsim.wiring.serializer import document_to_dict_v2

    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        win.resize(1200, 800)
        win.show()
        _pump(qapp, 4)

        # 1. Command Palette fuzzy search & execution
        cmd_dlg = win.open_command_palette_dialog()
        try:
            cmd_dlg.search_input.setText("lm7805")
            _pump(qapp, 2)
            assert cmd_dlg.results_list.count() >= 1
            assert "LM7805" in cmd_dlg.results_list.item(0).text()
            assert cmd_dlg.execute_selected() is True
            _pump(qapp, 3)
            assert len(win.circuit_scene.placed_items) >= 4
        finally:
            cmd_dlg.close()

        # 2. Shortcut Cheat Sheet opens cleanly
        sc_dlg = win.open_shortcuts_cheatsheet_dialog()
        try:
            _pump(qapp, 2)
            assert sc_dlg.isVisible()
        finally:
            sc_dlg.close()

        # 3. BOM CSV, Vector SVG, and Print PDF Lab Report exports
        bom_path = tmp_path / "out_bom.csv"
        csv_txt = export_bom_csv_simple(
            [it.component for it in win.circuit_scene.placed_items], bom_path
        )
        assert bom_path.is_file()
        assert csv_txt.splitlines()[0] == "Qty,RefDes,Component,Value,Rating/Model"
        assert "RLOAD" in csv_txt

        svg_path = tmp_path / "out_schematic.svg"
        assert export_publication_svg(win.circuit_scene, svg_path) is True
        assert "<svg" in svg_path.read_text(encoding="utf-8")

        pdf_path = tmp_path / "out_report.pdf"
        assert (
            export_schematic_pdf(
                win.circuit_scene,
                pdf_path,
                title="LM7805 Lab Verification",
                print_friendly=True,
            )
            is True
        )
        assert pdf_path.is_file()
        assert pdf_path.read_bytes()[:4] == b"%PDF"

        # 4. Silent Auto-Save & Startup Recovery Banner
        autosave_dir = tmp_path / "autosave_test_root"
        doc_v2 = build_example_document("ohms_law_divider")
        write_autosave_snapshot(document_to_dict_v2(doc_v2), user_dir=autosave_dir)
        assert has_autosave_snapshot(user_dir=autosave_dir) is True
        rec = load_autosave_snapshot(user_dir=autosave_dir)
        assert rec is not None and "components" in rec.document

        win.circuit_scene.clear_schematic()
        assert len(win.circuit_scene.placed_items) == 0
        assert win.check_and_show_autosave_recovery(user_dir=autosave_dir, force=True) is True
        assert win.recovery_banner.isVisible()

        win.btn_recovery_restore.click()
        _pump(qapp, 3)
        assert not win.recovery_banner.isVisible()
        assert len(win.circuit_scene.placed_items) == 4
        assert has_autosave_snapshot(user_dir=autosave_dir) is False
        clear_autosave_snapshot(user_dir=autosave_dir)
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_u6_series_current_source_inductor_open_switch_no_freeze(qapp: QApplication) -> None:
    """U6: Stiff I1(1mA)+GND+L1(50mH)+SW1+C1(470uF) must never recurse infinitely or freeze GUI on edit/toggle/flip/stop."""
    from circuitsim.components.capacitor import Capacitor
    from circuitsim.components.ground import Ground
    from circuitsim.components.inductor import Inductor
    from circuitsim.components.sources import DCCurrentSource
    from circuitsim.components.switch import Switch
    from circuitsim.engine.netlist import Circuit

    t_start = time.perf_counter()

    # 1. Direct Qt-free solver stress check (previously caused RecursionError via LU arc chatter)
    circ = Circuit()
    circ.add(DCCurrentSource("I1", "n1", "0", 1e-3))
    circ.add(Inductor("L1", "n1", "n2", inductance=50e-3))
    circ.add(Switch("SW1", "n2", "n3", closed=False))
    circ.add(Capacitor("C1", "n3", "0", capacitance=470e-6))
    circ.add(Ground("GND", "0"))
    solver = MNASolver(circ)
    solver.solve_dc()
    for _ in range(50):
        res = solver.step_transient(1e-4)
        for v in res.node_voltages.values():
            assert math.isfinite(v)
    assert time.perf_counter() - t_start < 1.0

    # 2. Full MainWindow + background QThread worker live edit / toggle / flip / stop check
    win = MainWindow(initial_theme=ThemeMode.DARK)
    received_frames = []
    win.sim_controller.frame_ready.connect(received_frames.append)
    try:
        win.resize(1280, 800)
        win.show()
        _pump(qapp, 4)

        scene = win.circuit_scene
        i1_item = scene.place_new_component("dc_current", QPointF(0.0, 120.0))
        gnd_item = scene.place_new_component("ground", QPointF(0.0, 240.0))
        l1_item = scene.place_new_component("inductor", QPointF(160.0, 40.0))
        sw1_item = scene.place_new_component("switch", QPointF(320.0, 40.0))
        c1_item = scene.place_new_component("capacitor", QPointF(440.0, 120.0), rotation_deg=90)
        assert all(x is not None for x in (i1_item, gnd_item, l1_item, sw1_item, c1_item))

        i1_item.component.set_parameter_value("dc_current", 1e-3)
        l1_item.component.set_parameter_value("inductance", 50e-3)
        c1_item.component.set_parameter_value("capacitance", 470e-6)

        i1_pts = list(i1_item.terminal_scene_positions_px().values())
        gnd_pt = list(gnd_item.terminal_scene_positions_px().values())[0]
        l1_pts = list(l1_item.terminal_scene_positions_px().values())
        sw1_pts = list(sw1_item.terminal_scene_positions_px().values())
        c1_pts = list(c1_item.terminal_scene_positions_px().values())

        scene.add_wire([(float(i1_pts[0][0]), float(i1_pts[0][1])), (float(l1_pts[0][0]), float(l1_pts[0][1]))])
        scene.add_wire([(float(l1_pts[1][0]), float(l1_pts[1][1])), (float(sw1_pts[0][0]), float(sw1_pts[0][1]))])
        scene.add_wire([(float(sw1_pts[1][0]), float(sw1_pts[1][1])), (float(c1_pts[0][0]), float(c1_pts[0][1]))])
        scene.add_wire([(float(c1_pts[1][0]), float(c1_pts[1][1])), (float(gnd_pt[0]), float(gnd_pt[1]))])
        scene.add_wire([(float(i1_pts[1][0]), float(i1_pts[1][1])), (float(gnd_pt[0]), float(gnd_pt[1]))])
        _pump(qapp, 4)

        win.start_simulation()
        for _ in range(6):
            time.sleep(0.02)
            qapp.processEvents()
            assert time.perf_counter() - t_start < 10.0

        # Live parameter change while running
        win.sim_controller.update_component_parameter(i1_item.component.name, "dc_current", 1e-3)
        for _ in range(4):
            time.sleep(0.015)
            qapp.processEvents()

        # Live switch toggles while running
        win.sim_controller.toggle_switch(sw1_item.component.name)
        for _ in range(4):
            time.sleep(0.015)
            qapp.processEvents()
        win.sim_controller.toggle_switch(sw1_item.component.name)
        for _ in range(4):
            time.sleep(0.015)
            qapp.processEvents()

        # Live Flip while running
        scene.clearSelection()
        i1_item.setSelected(True)
        win._flip_selected()
        for _ in range(4):
            time.sleep(0.015)
            qapp.processEvents()

        assert received_frames
        for frame in received_frames:
            for v in frame.node_voltages.values():
                assert math.isfinite(v)

        t_stop0 = time.perf_counter()
        win.sim_controller.stop(wait=True)
        stop_elapsed = time.perf_counter() - t_stop0
        assert stop_elapsed < 1.0
        assert time.perf_counter() - t_start < 10.0
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_u6_speed_label_does_not_overlap_speed_combo(qapp: QApplication) -> None:
    """U6: Toolbar 'Speed' label must render unclipped and strictly to the left of speed_combo."""
    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        for w, h in ((1024, 768), (1280, 800)):
            win.resize(w, h)
            win.show()
            _pump(qapp, 6)

            assert win._speed_lbl.isVisible()
            assert win.speed_combo.isVisible()
            assert win.speed_combo.width() >= 128
            text_w = win._speed_lbl.fontMetrics().horizontalAdvance("Speed")
            assert win._speed_lbl.width() >= text_w
            assert win._speed_lbl.geometry().right() < win.speed_combo.geometry().left()
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)

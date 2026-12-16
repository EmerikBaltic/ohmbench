"""Phase U tests: Toolbar bugfix + 20 QoL, visual intuition & teaching features."""

from __future__ import annotations

import os
from pathlib import Path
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

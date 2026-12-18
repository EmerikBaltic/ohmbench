"""Phase V regression tests: Living Workbench Polish (Hotfix U6 check, Wire Colors, Parts, Animations & Examples)."""

from __future__ import annotations

import math
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, qInstallMessageHandler
from PySide6.QtWidgets import QApplication
import pytest

from circuitsim.app.main_window import MainWindow
from circuitsim.app.themes import ThemeMode


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _pump(qapp: QApplication, steps: int = 4) -> None:
    for _ in range(steps):
        qapp.processEvents()


def test_v0_live_edit_1m_and_flip_closed_loop_no_recursion_or_timer_warnings(
    qapp: QApplication,
) -> None:
    """V0: Stiff closed loop with parallel voltmeters, live '1m' edit, flip/rotate, zero QBasicTimer::stop."""
    captured_qt_msgs: list[str] = []

    def _msg_handler(_msg_type, _ctx, msg: str) -> None:
        captured_qt_msgs.append(str(msg))

    prev_handler = qInstallMessageHandler(_msg_handler)
    win = MainWindow(initial_theme=ThemeMode.DARK)
    t_start = time.perf_counter()
    try:
        win.resize(1024, 768)
        win.show()
        _pump(qapp, 6)

        assert win._speed_lbl.isVisible()
        assert win.speed_combo.isVisible()
        assert win._speed_lbl.geometry().right() < win.speed_combo.geometry().left()

        scene = win.circuit_scene
        i1 = scene.place_new_component("dc_current", QPointF(0.0, 120.0))
        gnd = scene.place_new_component("ground", QPointF(0.0, 240.0))
        l1 = scene.place_new_component("inductor", QPointF(160.0, 40.0))
        sw1 = scene.place_new_component("switch", QPointF(320.0, 40.0))
        c1 = scene.place_new_component("capacitor", QPointF(440.0, 120.0), rotation_deg=90)
        vm1 = scene.place_new_component("voltmeter", QPointF(440.0, 240.0), rotation_deg=90)
        assert all(x is not None for x in (i1, gnd, l1, sw1, c1, vm1))

        l1.component.set_parameter_value("inductance", 50e-3)
        c1.component.set_parameter_value("capacitance", 470e-6)

        i1_pts = list(i1.terminal_scene_positions_px().values())
        gnd_pt = list(gnd.terminal_scene_positions_px().values())[0]
        l1_pts = list(l1.terminal_scene_positions_px().values())
        sw1_pts = list(sw1.terminal_scene_positions_px().values())
        c1_pts = list(c1.terminal_scene_positions_px().values())
        vm_pts = list(vm1.terminal_scene_positions_px().values())

        scene.add_wire([(float(i1_pts[0][0]), float(i1_pts[0][1])), (float(l1_pts[0][0]), float(l1_pts[0][1]))])
        scene.add_wire([(float(l1_pts[1][0]), float(l1_pts[1][1])), (float(sw1_pts[0][0]), float(sw1_pts[0][1]))])
        scene.add_wire([(float(sw1_pts[1][0]), float(sw1_pts[1][1])), (float(c1_pts[0][0]), float(c1_pts[0][1]))])
        scene.add_wire([(float(c1_pts[1][0]), float(c1_pts[1][1])), (float(gnd_pt[0]), float(gnd_pt[1]))])
        scene.add_wire([(float(i1_pts[1][0]), float(i1_pts[1][1])), (float(gnd_pt[0]), float(gnd_pt[1]))])
        scene.add_wire([(float(vm_pts[0][0]), float(vm_pts[0][1])), (float(c1_pts[0][0]), float(c1_pts[0][1]))])
        scene.add_wire([(float(vm_pts[1][0]), float(vm_pts[1][1])), (float(gnd_pt[0]), float(gnd_pt[1]))])
        _pump(qapp, 4)

        win.start_simulation()
        for _ in range(5):
            time.sleep(0.015)
            qapp.processEvents()

        # Live edit I1 to "1m" via Inspector inline parameter commit
        scene.clearSelection()
        i1.setSelected(True)
        _pump(qapp, 3)
        assert win.inspector_widget.commit_inline_parameter_edit("dc_current", "1m") is True
        assert math.isclose(i1.component.dc_current, 1e-3, rel_tol=1e-6)

        # Toggle SW1, Flip, and Rotate while running
        win.sim_controller.toggle_switch(sw1.component.name)
        win._flip_selected()
        win._rotate_selected()
        for _ in range(5):
            time.sleep(0.015)
            qapp.processEvents()
            assert time.perf_counter() - t_start < 10.0

        t_stop0 = time.perf_counter()
        win.stop_simulation(wait=True)
        assert time.perf_counter() - t_stop0 < 1.0
        _pump(qapp, 4)
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)
        qInstallMessageHandler(prev_handler)

    timer_stop_warnings = [m for m in captured_qt_msgs if "QBasicTimer::stop" in m]
    assert not timer_stop_warnings, f"Unexpected QBasicTimer::stop warnings: {timer_stop_warnings}"


def test_v1_wire_color_palette_green_yellow_undo_and_ohm_roundtrip(
    qapp: QApplication,
) -> None:
    """V1: Toolbar Wire Color picker next to Wire, Undo/Redo, green_yellow Midnight/Light paint & .ohm roundtrip."""
    from PySide6.QtGui import QImage, QPainter
    from circuitsim.wiring.model import WIRE_COLOR_ORDER, WIRE_COLOR_PALETTE
    from circuitsim.wiring.serializer import dumps_document_v2, loads_document_v2

    assert set(WIRE_COLOR_ORDER) == {
        "default",
        "red",
        "black",
        "blue",
        "yellow",
        "green",
        "purple",
        "orange",
        "white",
        "green_yellow",
    }

    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        win.resize(1024, 768)
        win.show()
        _pump(qapp, 6)

        assert hasattr(win, "btn_wire_color")
        assert win.btn_wire_color.isVisible()
        wire_btn = win.main_tb.widgetForAction(win.act_wire_mode)
        assert wire_btn is not None
        assert win.btn_wire_color.geometry().left() >= wire_btn.geometry().right() - 2
        assert win._speed_lbl.geometry().right() < win.speed_combo.geometry().left()

        scene = win.circuit_scene
        v1 = scene.place_new_component("dc_voltage", QPointF(0.0, 120.0), rotation_deg=90)
        r1 = scene.place_new_component("resistor", QPointF(200.0, 120.0), rotation_deg=90)
        gnd = scene.place_new_component("ground", QPointF(0.0, 260.0))
        assert v1 is not None and r1 is not None and gnd is not None

        v_pts = list(v1.terminal_scene_positions_px().values())
        r_pts = list(r1.terminal_scene_positions_px().values())
        g_pt = list(gnd.terminal_scene_positions_px().values())[0]

        w_pe = scene.add_wire([(float(v_pts[0][0]), float(v_pts[0][1])), (float(r_pts[0][0]), float(r_pts[0][1]))])
        w_red = scene.add_wire([(float(r_pts[1][0]), float(r_pts[1][1])), (float(g_pt[0]), float(g_pt[1]))])
        assert w_pe is not None and w_red is not None

        # Select w_pe and recolor via toolbar action handler -> Undo/Redo -> Inspector update
        scene.clearSelection()
        w_pe.setSelected(True)
        _pump(qapp, 2)
        assert win.inspector_widget.sec_wire.isVisible()

        win._on_wire_color_selected("green_yellow")
        assert scene.active_wire_color == "green_yellow"
        assert scene.wire_graph.wire(w_pe.wire_id).color == "green_yellow"
        assert scene._wire_items_by_id[w_pe.wire_id].wire_color == "green_yellow"

        scene.undo_stack.undo()
        assert scene.wire_graph.wire(w_pe.wire_id).color == "default"
        assert scene._wire_items_by_id[w_pe.wire_id].wire_color == "default"

        scene.undo_stack.redo()
        assert scene.wire_graph.wire(w_pe.wire_id).color == "green_yellow"
        assert scene._wire_items_by_id[w_pe.wire_id].wire_color == "green_yellow"

        # Recolor remaining wires to black / white / yellow / red & paint on both Midnight and Classic light
        scene.set_wires_color([w_red.wire_id], "black")
        doc = scene.to_document_v2()
        for col in ("white", "yellow", "red", "black", "green_yellow"):
            g_col = doc.graph.set_wires_color([w_red.wire_id], col)
            scene.load_document(
                type(doc)(placed=doc.placed, graph=g_col, view=doc.view, notes=doc.notes)
            )
            for theme_mode in (ThemeMode.DARK, ThemeMode.LIGHT):
                win.apply_theme(theme_mode, persist=False)
                img = QImage(320, 240, QImage.Format.Format_ARGB32)
                p = QPainter(img)
                scene.render(p)
                p.end()
                for wi in scene.placed_wires:
                    assert getattr(wi, "_paint_error_logged", False) is False

        # Round-trip .ohm v2 JSON (and verify backward compatibility when "color" is omitted)
        scene.set_wires_color([w_pe.wire_id], "green_yellow")
        scene.set_wires_color([w_red.wire_id], "red")
        saved_json = dumps_document_v2(scene.to_document_v2())
        reloaded = loads_document_v2(saved_json)
        assert reloaded.graph.wire(w_pe.wire_id).color == "green_yellow"
        assert reloaded.graph.wire(w_red.wire_id).color == "red"
        assert WIRE_COLOR_PALETTE["green_yellow"].striped is True

        import json
        raw_legacy = json.loads(saved_json)
        for wd in raw_legacy["wires"]:
            wd.pop("color", None)
        reloaded_legacy = loads_document_v2(json.dumps(raw_legacy))
        for w_leg in reloaded_legacy.graph.wires:
            assert w_leg.color == "default"
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_v2_popular_transistors_and_spice_chips_searchable_and_simulatable(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V2: Popular BJTs/MOSFETs/Diodes/Zeners + 6 SPICE ICs exist, pass spice_security, search cleanly & simulate."""
    from circuitsim.components import Capacitor, CustomChip, DCVoltageSource, Ground, Resistor
    from circuitsim.components.part_database import get_default_part_database
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_driver import is_ngspice_available
    from circuitsim.engine.ngspice_netlist import run_ngspice_op, run_ngspice_transient
    from circuitsim.engine.spice_security import validate_spice_subckt_text
    from circuitsim.io.chip_library import CustomChipLibrary
    from circuitsim.ui.command_palette import filter_command_entries

    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))

    # 1. Parametric catalog completeness
    db = get_default_part_database()
    expected_parts = (
        "2N2222A", "2N3904", "BC547B", "BC337", "TIP120", "2N3055",
        "2N3906", "BC557B", "2N2907A", "TIP125",
        "2N7000", "BS170", "IRLZ44N", "IRF540N", "AO3400",
        "IRF9540N", "BS250", "AO3401",
        "1N4148", "1N4007", "1N5819", "SS34",
        "1N4733A", "BZX55C3V3", "1N4742A",
    )
    for pn in expected_parts:
        rec = db.get_part(pn)
        assert rec is not None, f"Missing PartDatabase entry: {pn}"
    irlz = db.get_part("IRLZ44N")
    assert irlz is not None and 1.0 <= irlz.parameters["v_th"] <= 2.2
    sch = db.get_part("1N5819")
    assert sch is not None and sch.parameters["is_sat"] >= 1e-6

    # 2. All 6 new SPICE .SUBCKT chips exist & pass spice_security
    chip_lib = CustomChipLibrary(user_dir=tmp_path / "chips")
    new_chip_ids = (
        "tl072_spice_5pin",
        "lm741_spice_5pin",
        "lm7812_spice_3pin",
        "ams1117_3v3_spice_3pin",
        "lm317_spice_3pin",
        "ne555_spice_8pin",
    )
    defs = {}
    for cid in new_chip_ids:
        d = chip_lib.get_chip(cid)
        assert d is not None, f"Missing built-in SPICE chip: {cid}"
        assert d.backend == "spice_subckt"
        validate_spice_subckt_text(d.spice_subckt_text, context=cid)
        defs[cid] = d

    # 3. Fast Palette & Ctrl+K Command Palette search
    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        entries = win.build_command_palette_entries()
        for q_term, expect_substr in (
            ("2N2222", "2N2222A"),
            ("BC547", "BC547B"),
            ("IRLZ44N", "IRLZ44N"),
            ("2N7000", "2N7000"),
            ("555", "NE555"),
            ("TL072", "TL072_SPICE"),
            ("Schottky", "1N5819"),
            ("Zener", "Zener"),
            ("Darlington", "TIP120"),
        ):
            win.palette_widget.search_input.setText(q_term)
            _pump(qapp, 1)
            visible_labels = []
            tree = win.palette_widget.tree
            for i in range(tree.topLevelItemCount()):
                top = tree.topLevelItem(i)
                if top is None or top.isHidden():
                    continue
                for j in range(top.childCount()):
                    ch = top.child(j)
                    if ch is not None and not ch.isHidden():
                        visible_labels.append(ch.text(0))
            assert any(expect_substr.lower() in lbl.lower() for lbl in visible_labels), (
                f"Palette search {q_term!r} missed {expect_substr!r}; got {visible_labels}"
            )

            cmd_hits = filter_command_entries(entries, q_term)
            assert any(expect_substr.lower() in e.title.lower() for e in cmd_hits), (
                f"Command palette {q_term!r} missed {expect_substr!r}"
            )
        win.palette_widget.search_input.clear()
        _pump(qapp, 1)
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)

    # 4. Real ngspice-47 physics verification across LM7812, AMS1117-3.3, LM317, TL072, LM741 & NE555 astable
    if is_ngspice_available():
        # LM7812_SPICE: 18V -> 12V +/- 0.25V
        c7812 = Circuit()
        c7812.add(Ground("GND", "0"))
        c7812.add(DCVoltageSource("Vin", "n_in", "0", voltage=18.0))
        c7812.add(CustomChip("U1", definition=defs["lm7812_spice_3pin"], nodes=("n_in", "0", "n_out")))
        c7812.add(Resistor("Rload", "n_out", "0", resistance=1000.0))
        assert run_ngspice_op(c7812).node_voltages["n_out"] == pytest.approx(12.0, abs=0.25)

        # AMS1117_3V3_SPICE: 5V -> 3.3V +/- 0.2V
        c1117 = Circuit()
        c1117.add(Ground("GND", "0"))
        c1117.add(DCVoltageSource("Vin", "n_in", "0", voltage=5.0))
        c1117.add(CustomChip("U1", definition=defs["ams1117_3v3_spice_3pin"], nodes=("n_in", "0", "n_out")))
        c1117.add(Resistor("Rload", "n_out", "0", resistance=330.0))
        assert run_ngspice_op(c1117).node_voltages["n_out"] == pytest.approx(3.3, abs=0.2)

        # LM317_SPICE: R1=240 (OUT->ADJ), R2=720 (ADJ->0) -> Vout ~ 5.04V
        c317 = Circuit()
        c317.add(Ground("GND", "0"))
        c317.add(DCVoltageSource("Vin", "n_in", "0", voltage=12.0))
        c317.add(CustomChip("U1", definition=defs["lm317_spice_3pin"], nodes=("n_in", "n_adj", "n_out")))
        c317.add(Resistor("R1", "n_out", "n_adj", resistance=240.0))
        c317.add(Resistor("R2", "n_adj", "0", resistance=720.0))
        assert run_ngspice_op(c317).node_voltages["n_out"] == pytest.approx(5.036, abs=0.25)

        # TL072_SPICE & LM741_SPICE inverting G=-2: +1.0V -> -2.0V
        for cid in ("tl072_spice_5pin", "lm741_spice_5pin"):
            cop = Circuit()
            cop.add(Ground("GND", "0"))
            cop.add(DCVoltageSource("Vp", "vp", "0", voltage=15.0))
            cop.add(DCVoltageSource("Vn", "vn", "0", voltage=-15.0))
            cop.add(DCVoltageSource("Vin", "vin", "0", voltage=1.0))
            cop.add(Resistor("Rin", "vin", "vm", resistance=10_000.0))
            cop.add(Resistor("Rf", "vm", "vout", resistance=20_000.0))
            cop.add(Resistor("Rload", "vout", "0", resistance=10_000.0))
            cop.add(CustomChip("U1", definition=defs[cid], nodes=("0", "vm", "vp", "vn", "vout")))
            assert run_ngspice_op(cop).node_voltages["vout"] == pytest.approx(-2.0, abs=0.1)

        # NE555_SPICE astable (~1 kHz): RA=1k, RB=68k, C=10n -> T ≈ 0.693*(1k+136k)*10n ≈ 0.95 ms
        c555 = Circuit()
        c555.add(Ground("GND", "0"))
        c555.add(DCVoltageSource("VCC", "vcc", "0", voltage=5.0))
        c555.add(Resistor("RA", "vcc", "disch", resistance=1000.0))
        c555.add(Resistor("RB", "disch", "cap", resistance=68_000.0))
        c555.add(Capacitor("CT", "cap", "0", capacitance=10e-9, esr=0.0, initial_voltage=0.0))
        c555.add(Capacitor("Cctrl", "ctrl", "0", capacitance=10e-9, esr=0.0))
        c555.add(Resistor("Rload", "out", "0", resistance=1000.0))
        c555.add(
            CustomChip(
                "U1",
                definition=defs["ne555_spice_8pin"],
                nodes=("0", "cap", "out", "vcc", "ctrl", "cap", "disch", "vcc"),
            )
        )
        tr555 = run_ngspice_transient(c555, 3.0e-3, 5.0e-6)
        v_out = tr555.node_voltages["out"]
        assert float(max(v_out) - min(v_out)) > 3.0


def test_v3_living_components_paint_and_animate_safely(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V3: Living components (LED colors, Lamp glow, DCMotor CW/CCW, Buzzer waves, Relay tint, Reset Fuse, Wire beads)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage, QPainter

    from circuitsim.canvas.component_item import ComponentItem
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.canvas.wire_item import WireItem
    from circuitsim.wiring.model import TerminalRef
    from circuitsim.components import Buzzer, DCMotor, Fuse, LED, Lightbulb, SPDTRelay
    from circuitsim.engine.simulation_session import ComponentTelemetry
    from circuitsim.engine.solver import MNASolver
    from circuitsim.engine.netlist import Circuit
    from circuitsim.components import DCVoltageSource, Ground, Resistor

    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))

    # 1. DCMotor physics CW vs CCW + Buzzer activation
    c_motor = Circuit()
    c_motor.add(Ground("GND", "0"))
    c_motor.add(DCVoltageSource("V1", "vp", "0", voltage=12.0))
    m_cw = DCMotor("M1", "vp", "0", rated_voltage=12.0, rated_rpm=3000.0)
    m_ccw = DCMotor("M2", "0", "vp", rated_voltage=12.0, rated_rpm=3000.0)
    bz_on = Buzzer("BZ1", "vp", "0", threshold_voltage=3.0, rated_voltage=5.0)
    c_motor.add(m_cw)
    c_motor.add(m_ccw)
    c_motor.add(bz_on)
    res_dc = MNASolver(c_motor).solve_dc()
    assert res_dc.node_voltages["vp"] == pytest.approx(12.0)
    assert m_cw.rpm > 2000.0
    assert m_ccw.rpm < -2000.0
    assert bz_on.is_active and bz_on.sound_intensity > 0.9

    # 2. Living Canvas Item animation & multi-theme painting (Midnight + Classic light)
    lib = SymbolLibrary()
    led = LED("D1", "a", "b", color_name="Amber")
    assert led.color == "#FFBF00"
    bulb = Lightbulb("B1", "a", "b")
    relay = SPDTRelay("K1", "c1", "c2", "no", "com", "nc")
    fuse = Fuse("F1", "a", "b", rating_amps=1.0)
    fuse.is_blown = True

    samples = [
        (led, ComponentTelemetry(name="D1", component_type="led", voltage=2.0, current=0.020, power=0.04, brightness=1.0, is_over_current=False, display_value="ON")),
        (bulb, ComponentTelemetry(name="B1", component_type="lightbulb", voltage=12.0, current=0.4, power=4.8, brightness=0.8, display_value="4.8 W")),
        (m_cw, ComponentTelemetry(name="M1", component_type="dc_motor", voltage=12.0, current=0.5, power=6.0, motor_rpm=3000.0, display_value="3000 RPM")),
        (m_ccw, ComponentTelemetry(name="M2", component_type="dc_motor", voltage=-12.0, current=-0.5, power=6.0, motor_rpm=-3000.0, display_value="-3000 RPM")),
        (bz_on, ComponentTelemetry(name="BZ1", component_type="buzzer", voltage=12.0, current=0.12, power=1.44, buzzer_active=True, buzzer_intensity=1.0, display_value="ON")),
        (relay, ComponentTelemetry(name="K1", component_type="spdt_relay", voltage=5.0, current=0.05, power=0.25, energized=True, display_value="NO")),
    ]

    for comp, tel in samples:
        it = ComponentItem(comp, lib)
        it.apply_telemetry(tel)
        if isinstance(comp, DCMotor):
            a0 = it._motor_visual_angle_deg
            assert it.advance_living_animation(0.05)
            delta = it._motor_visual_angle_deg - a0
            # Handle wraparound around 360/0
            if comp.rpm > 0:
                assert (delta % 360.0) > 1.0
            else:
                assert ((-delta) % 360.0) > 1.0
        elif isinstance(comp, Buzzer):
            p0 = it._buzzer_wave_phase
            assert it.advance_living_animation(0.05)
            assert it._buzzer_wave_phase != p0
        elif isinstance(comp, SPDTRelay):
            assert it.symbol_state == "closed"

        for th in (ThemeMode.DARK, ThemeMode.LIGHT):
            it.set_theme(th)
            img = QImage(160, 120, QImage.Format.Format_ARGB32)
            img.fill(0)
            p = QPainter(img)
            p.translate(80.0, 60.0)
            it.paint(p, None, None)  # type: ignore[arg-type]
            p.end()

    # Paint WireItem with anti-aliased glowing beads across both themes
    wire = WireItem(
        "w_bead",
        [(0, 0), (80, 0), (80, 60)],
        end_a=TerminalRef("R1", "a"),
        end_b=TerminalRef("R2", "a"),
        color="yellow",
    )
    wire.set_overlay_state(current_dots_enabled=True, dot_velocity=2.0, dot_phase=0.25)
    for th in (ThemeMode.DARK, ThemeMode.LIGHT):
        wire.set_theme(th)
        img = QImage(120, 100, QImage.Format.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        p.translate(10.0, 10.0)
        wire.paint(p, None, None)  # type: ignore[arg-type]
        p.end()

    # 3. Inspector LED Color dropdown + Reset Fuse button + ZERO QSlider
    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        from PySide6.QtWidgets import QSlider

        assert win.inspector_widget.findChildren(QSlider) == []

        it_led = win.circuit_scene.place_new_component("led", QPointF(0.0, 0.0))
        assert it_led is not None
        win.circuit_scene.clearSelection()
        it_led.setSelected(True)
        _pump(qapp, 2)
        assert not win.inspector_widget.led_tools_widget.isHidden()
        amber_idx = win.inspector_widget.led_color_combo.findData("Amber")
        assert amber_idx >= 0
        win.inspector_widget.led_color_combo.setCurrentIndex(amber_idx)
        _pump(qapp, 2)
        assert it_led.component.color_name == "Amber"
        assert it_led.component.color == "#FFBF00"
        win.circuit_scene.undo_stack.undo()
        assert it_led.component.color_name == "Red"

        it_fuse = win.circuit_scene.place_new_component("fuse", QPointF(120.0, 0.0))
        assert it_fuse is not None
        it_fuse.component.is_blown = True
        win.circuit_scene.clearSelection()
        it_fuse.setSelected(True)
        _pump(qapp, 2)
        assert not win.inspector_widget.fuse_tools_widget.isHidden()
        assert win.inspector_widget.btn_reset_fuse.isEnabled()
        win.inspector_widget.btn_reset_fuse.click()
        _pump(qapp, 2)
        assert not it_fuse.component.is_blown
        assert not win.inspector_widget.btn_reset_fuse.isEnabled()
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_v4_all_examples_pass_circuit_doctor(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V4: Every catalog example (incl. 2 new living demos) passes Circuit Doctor with 0 errors and 0 QSlider in inspector."""
    from PySide6.QtWidgets import QSlider

    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components import DCMotor
    from circuitsim.engine.circuit_doctor import run_circuit_doctor
    from circuitsim.engine.examples_catalog import EXAMPLES_CATALOG, build_example_document
    from circuitsim.engine.solver import MNASolver

    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))
    ids = {e.id for e in EXAMPLES_CATALOG}
    assert {"traffic_light_relay_demo", "dc_motor_speed_controller"} <= ids
    assert len(EXAMPLES_CATALOG) >= 14

    scene = CircuitScene(SymbolLibrary(), theme=ThemeMode.DARK)
    try:
        for entry in EXAMPLES_CATALOG:
            doc = build_example_document(entry.id)
            if entry.id in ("traffic_light_relay_demo", "dc_motor_speed_controller"):
                wire_colors = {w.color for w in doc.graph.wires}
                assert len(wire_colors - {"default"}) >= 4, (
                    f"{entry.id} should showcase custom wire colors, got {wire_colors}"
                )
            scene.load_document(doc)
            conn = scene.extract_connectivity_result()
            nv: dict[str, float] | None = None
            if entry.id not in ("lm7805_regulator", "lm358_zero_crossing"):
                solver = MNASolver(conn.circuit)
                dc = solver.solve_dc()
                nv = dict(dc.node_voltages)
                if entry.id == "dc_motor_speed_controller":
                    motor = next(c for c in conn.circuit.components if isinstance(c, DCMotor))
                    assert motor.rpm > 1000.0
            findings = run_circuit_doctor(conn.circuit, node_voltages=nv)
            errs = [f for f in findings if f.severity == "error"]
            assert not errs, f"{entry.id} Circuit Doctor errors: {errs}"
    finally:
        scene.shutdown_scene()

    win = MainWindow(initial_theme=ThemeMode.LIGHT)
    try:
        assert win.inspector_widget.findChildren(QSlider) == []
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_v6_traffic_light_live_responsiveness_and_fast_paint(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V6: Live simulation on traffic_light_relay_demo uses SmartViewportUpdate, DC steady fast-path, throttled Inspector, and <16 ms canvas paint."""
    from PySide6.QtCore import QRectF, QTimer
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QGraphicsView

    from circuitsim.engine.examples_catalog import build_example_document
    from circuitsim.engine.simulation_session import SimulationSession

    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))

    # 1. Verify Qt-free DC steady-state solver fast-path
    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        win.resize(1280, 800)
        win.show()
        _pump(qapp, 4)
        assert win.circuit_view.viewportUpdateMode() == QGraphicsView.ViewportUpdateMode.SmartViewportUpdate

        doc = build_example_document("traffic_light_relay_demo")
        win.circuit_scene.load_document(doc)
        _pump(qapp, 3)

        conn = win.circuit_scene.extract_connectivity_result()
        sess = SimulationSession(circuit=conn.circuit, connectivity=conn)
        sess.start()
        dt = sess.dt
        steps_per_tick = max(1, int(round(0.016 / max(dt, 1e-9))))
        step_ms: list[float] = []
        for _ in range(30):
            ts = time.perf_counter()
            sess.step_chunk(steps=steps_per_tick, dt=dt, max_wall_budget_s=0.006)
            step_ms.append((time.perf_counter() - ts) * 1000.0)
        sess.stop()
        assert (sum(step_ms) / len(step_ms)) < 3.0, f"Slow steady-state step_chunk: {step_ms}"

        # 2. Select D1 and run live for 1.2s, verifying throttled inspector & snappy GUI heartbeat
        d1_item = next(it for it in win.circuit_scene.placed_items if it.component.name == "D1")
        win.circuit_scene.clearSelection()
        d1_item.setSelected(True)
        _pump(qapp, 3)

        insp_live_calls = [0]
        orig_live = win.inspector_widget.update_component_live_telemetry

        def _count_live(*a, **kw):
            insp_live_calls[0] += 1
            return orig_live(*a, **kw)

        win.inspector_widget.update_component_live_telemetry = _count_live  # type: ignore[method-assign]

        heartbeats: list[float] = []
        expected = [time.perf_counter() + 0.016]
        hb_timer = QTimer()
        hb_timer.setInterval(16)

        def _on_hb() -> None:
            now = time.perf_counter()
            heartbeats.append(max(0.0, (now - expected[0]) * 1000.0))
            expected[0] = now + 0.016

        hb_timer.timeout.connect(_on_hb)
        win.start_simulation()
        hb_timer.start()
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < 1.2:
            qapp.processEvents()
            time.sleep(0.002)
        hb_timer.stop()

        assert 1 <= insp_live_calls[0] <= 15, f"Expected throttled inspector (~6Hz), got {insp_live_calls[0]} calls in 1.2s"
        assert len(heartbeats) >= 20, f"GUI heartbeat starved: only {len(heartbeats)} beats in 1.2s"
        avg_hb_overrun = sum(heartbeats) / len(heartbeats)
        assert avg_hb_overrun < 15.0, f"GUI event loop sluggish: avg heartbeat overrun {avg_hb_overrun:.2f} ms"

        # 3. Verify steady-state viewport paint stays under 18 ms avg
        vp = win.circuit_view.viewport()
        vw, vh = max(400, vp.width()), max(300, vp.height())
        img = QImage(vw, vh, QImage.Format.Format_ARGB32)
        paint_ms: list[float] = []
        for idx in range(11):
            tp0 = time.perf_counter()
            img.fill(0)
            p = QPainter(img)
            win.circuit_view.render(p, QRectF(0, 0, vw, vh))
            p.end()
            if idx > 0:
                paint_ms.append((time.perf_counter() - tp0) * 1000.0)
        avg_paint = sum(paint_ms) / len(paint_ms)
        assert avg_paint < 18.0, f"Canvas repaint too slow: avg={avg_paint:.2f} ms"

        t_stop0 = time.perf_counter()
        win.stop_simulation(wait=True)
        assert time.perf_counter() - t_stop0 < 1.0
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_v6_toolbar_buttons_never_elide_text(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V6: Junction, Calculator, Probe, Graph, Rotate, Delete never elide text at 1024x768 or 1280x800."""
    from PySide6.QtWidgets import QToolButton

    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))

    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        for w, h in ((1024, 768), (1280, 800)):
            win.resize(w, h)
            win.show()
            _pump(qapp, 5)

            ext_btn = win.main_tb.findChild(QToolButton, "qt_toolbar_ext_button")
            assert not (ext_btn is not None and ext_btn.isVisible()), (
                f"Toolbar overflowed into >> at {w}x{h}"
            )

            targets = [
                ("Junction", win.main_tb.widgetForAction(win.act_junction)),
                ("Rotate", win.main_tb.widgetForAction(win.act_rotate)),
                ("Delete", win.main_tb.widgetForAction(win.act_delete)),
                ("Probe", win._util_buttons[0]),
                ("Calculator", win._util_buttons[1]),
                ("Graph", win._util_buttons[2]),
            ]
            for label, widget in targets:
                assert widget is not None and widget.isVisible(), f"{label} hidden at {w}x{h}"
                text_w = widget.fontMetrics().horizontalAdvance(label)
                assert widget.width() >= text_w + 4, (
                    f"{label} elided at {w}x{h}: width={widget.width()}px < text={text_w}px+4"
                )

            assert win.speed_combo.width() >= 128
            assert win._speed_lbl.geometry().right() < win.speed_combo.geometry().left()
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_v7_quick_add_bar_is_layout_pinned_and_never_drifts(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V7: Quick add bar is pinned in MainWindow's central QVBoxLayout above CircuitView and never drifts."""
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))

    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        win.resize(1024, 768)
        win.show()
        _pump(qapp, 6)

        assert win.quick_add_bar.parent() is win.central_host
        assert win.circuit_view.quick_strip is win.quick_add_bar
        assert win.circuit_view.quick_place_strip is win.quick_add_bar

        def _check_pinned(tag: str) -> None:
            _pump(qapp, 4)
            bar_geo = win.quick_add_bar.geometry()
            view_geo = win.circuit_view.geometry()
            assert bar_geo.x() == 0, f"{tag}: x drifted to {bar_geo.x()}"
            assert bar_geo.y() == 0, f"{tag}: y drifted to {bar_geo.y()}"
            assert bar_geo.width() == win.central_host.width(), (
                f"{tag}: width {bar_geo.width()} != central_host {win.central_host.width()}"
            )
            assert bar_geo.bottom() + 1 == view_geo.top(), (
                f"{tag}: gap/overlap bar.bottom={bar_geo.bottom()} view.top={view_geo.top()}"
            )

        _check_pinned("initial_1024x768")

        for w, h in ((1600, 900), (1280, 800), (1024, 768)):
            win.resize(w, h)
            _check_pinned(f"resize_{w}x{h}")

        win.circuit_view.scale(1.5, 1.5)
        win.circuit_view.centerOn(240.0, -180.0)
        _check_pinned("after_zoom_pan")

        win.palette_dock.setVisible(False)
        _check_pinned("palette_hidden")
        win.info_dock.setVisible(False)
        _check_pinned("both_docks_hidden")
        win.palette_dock.setVisible(True)
        win.info_dock.setVisible(True)
        _check_pinned("docks_restored")

        win.apply_theme(ThemeMode.LIGHT)
        _check_pinned("classic_light_theme")
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_v7_dso_all_themes_readable_contrast(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V7: DSO-1062D tokens & live dialog sync meet WCAG AA >= 4.5:1 contrast across ALL registered themes."""
    from circuitsim.app.dso_panel import get_dso_theme_tokens, wcag_contrast_ratio
    from circuitsim.app.themes import THEME_ORDER

    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))

    pairs = [
        ("label_fg", "card_bg"),
        ("card_title", "card_bg"),
        ("readout_fg", "card_bg"),
        ("btn_fg", "btn_bg"),
        ("bnc_chip_fg", "bnc_chip_bg"),
        ("status_fg", "status_bg"),
        ("header_fg", "header_bg"),
        ("ch1_fg", "ch1_bg"),
        ("ch2_fg", "ch2_bg"),
        ("math_fg", "math_bg"),
        ("auto_fg", "auto_bg"),
        ("run_fg", "run_bg"),
        ("stop_fg", "stop_bg"),
    ]

    win = MainWindow(initial_theme=ThemeMode.DARK)
    dlg = None
    try:
        win.resize(1280, 800)
        win.show()
        _pump(qapp, 4)
        osc = win.circuit_scene.place_new_component("oscilloscope", QPointF(160.0, 120.0))
        assert osc is not None
        win.open_dso_dialog_for_item(osc)
        _pump(qapp, 4)
        dlg = win._dso_dialogs.get(osc.component.name)
        assert dlg is not None and dlg.isVisible()

        for mode in THEME_ORDER:
            tok = get_dso_theme_tokens(mode)
            for fg_k, bg_k in pairs:
                ratio = wcag_contrast_ratio(tok[fg_k], tok[bg_k])
                assert ratio >= 4.5, (
                    f"{mode.value} pair {fg_k}({tok[fg_k]})/{bg_k}({tok[bg_k]}) "
                    f"contrast={ratio:.2f} < 4.5"
                )
            win.apply_theme(mode)
            _pump(qapp, 4)
            img = dlg.grab().toImage()
            assert not img.isNull() and img.width() > 200 and img.height() > 200
    finally:
        if dlg is not None:
            dlg.close()
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)


def test_v7_toolbar_pause_speed_junction_calculator_no_elision_and_collapsed_shortcuts_compact(
    qapp: QApplication, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V7: Transport/utility/action labels never elide and collapsed Shortcuts card stays compact."""
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QToolButton

    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))

    win = MainWindow(initial_theme=ThemeMode.DARK)
    try:
        for w, h in ((1024, 768), (1280, 800)):
            win.resize(w, h)
            win.show()
            _pump(qapp, 6)

            ext_btn = win.main_tb.findChild(QToolButton, "qt_toolbar_ext_button")
            assert not (ext_btn is not None and ext_btn.isVisible()), (
                f"Toolbar overflowed into >> at {w}x{h}"
            )

            transport_targets = [
                ("Run", win.btn_run),
                ("Pause", win.btn_pause),
                ("Stop", win.btn_stop),
            ]
            for label, widget in transport_targets:
                assert widget is not None and widget.isVisible(), f"{label} hidden at {w}x{h}"
                bold_font = QFont(widget.font())
                bold_font.setBold(True)
                from PySide6.QtGui import QFontMetrics

                text_w = QFontMetrics(bold_font).horizontalAdvance(label)
                assert widget.width() >= text_w + 16, (
                    f"{label} elided at {w}x{h}: width={widget.width()}px < bold_text={text_w}px+16"
                )

            other_targets = [
                ("Speed", win._speed_lbl),
                ("Junction", win.main_tb.widgetForAction(win.act_junction)),
                ("Rotate", win.main_tb.widgetForAction(win.act_rotate)),
                ("Delete", win.main_tb.widgetForAction(win.act_delete)),
                ("Probe", win._util_buttons[0]),
                ("Calculator", win._util_buttons[1]),
                ("Graph", win._util_buttons[2]),
            ]
            for label, widget in other_targets:
                assert widget is not None and widget.isVisible(), f"{label} hidden at {w}x{h}"
                text_w = widget.fontMetrics().horizontalAdvance(label)
                assert widget.width() >= text_w + 4, (
                    f"{label} elided at {w}x{h}: width={widget.width()}px < text={text_w}px+4"
                )

            assert win.speed_combo.width() >= 128
            assert win._speed_lbl.geometry().right() < win.speed_combo.geometry().left()

        insp = win.inspector_widget
        insp.show_overview()
        if insp.btn_shortcuts_toggle.isChecked():
            insp.btn_shortcuts_toggle.setChecked(False)
        _pump(qapp, 6)
        assert insp.shortcuts_frame.height() <= 60, (
            f"Collapsed Shortcuts card too tall: {insp.shortcuts_frame.height()}px"
        )
        assert insp.sec_view.y() < 520, (
            f"View card pushed down too far: y={insp.sec_view.y()}px"
        )
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win.close()
        _pump(qapp, 4)

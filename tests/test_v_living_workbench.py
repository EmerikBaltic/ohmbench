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

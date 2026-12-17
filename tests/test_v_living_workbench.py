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

"""Phase P regression suite: LU-cached linear solver, 60 FPS timers & DSO phosphor, 6-theme engine (incl. Classic LTspice), icon command bar, smart inspector & two-tier grid."""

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


def test_p0_phase_p_scaffolding(qapp: QApplication) -> None:
    """P0: Verify offscreen Qt scaffolding is active on the Phase P suite."""
    assert qapp is not None


def test_p1_lu_cache_exact_match_invalidation_and_speed() -> None:
    """P1: Cached LU linear transient matches uncached to <1e-10 V, invalidates on switch/dt, bypasses NL."""
    import time

    from circuitsim.components import (
        ACVoltageSource,
        Capacitor,
        Diode,
        Ground,
        Inductor,
        Resistor,
        Switch,
    )
    from circuitsim.engine import Circuit, MNASolver

    def _build_linear_rlc() -> tuple[Circuit, Switch]:
        circ = Circuit()
        circ.add(ACVoltageSource("V1", "in", "0", amplitude=5.0, frequency=10000.0))
        sw = Switch("SW1", "in", "sw_out", closed=True)
        circ.add(sw)
        circ.add(Resistor("R1", "sw_out", "mid", resistance=220.0))
        circ.add(Inductor("L1", "mid", "out", inductance=1e-3, dcr=5.0))
        circ.add(Capacitor("C1", "out", "0", capacitance=100e-9, esr=0.5))
        circ.add(Resistor("R2", "out", "0", resistance=1000.0))
        circ.add(Ground("G1", "0"))
        return circ, sw

    c_cached, sw_cached = _build_linear_rlc()
    c_ref, sw_ref = _build_linear_rlc()
    s_cached = MNASolver(c_cached)
    s_ref = MNASolver(c_ref)
    s_ref.use_lu_cache = False

    dt = 2e-6
    max_diff = 0.0
    for _ in range(500):
        r_c = s_cached.step_transient(dt)
        r_u = s_ref.step_transient(dt)
        for node, v_u in r_u.node_voltages.items():
            max_diff = max(max_diff, abs(r_c.node_voltages[node] - v_u))

    assert max_diff < 1e-10, f"Cached LU drifted by {max_diff} V"
    assert s_cached.lu_cache_hits >= 490
    assert s_ref.lu_cache_hits == 0

    # Invalidation on switch toggle
    misses_before_sw = s_cached.lu_cache_misses
    sw_cached.toggle()
    sw_ref.toggle()
    for _ in range(10):
        r_c = s_cached.step_transient(dt)
        r_u = s_ref.step_transient(dt)
        for node, v_u in r_u.node_voltages.items():
            assert abs(r_c.node_voltages[node] - v_u) < 1e-10
    assert s_cached.lu_cache_misses > misses_before_sw

    # Invalidation on dt change
    misses_before_dt = s_cached.lu_cache_misses
    dt2 = 4e-6
    for _ in range(10):
        r_c = s_cached.step_transient(dt2)
        r_u = s_ref.step_transient(dt2)
        for node, v_u in r_u.node_voltages.items():
            assert abs(r_c.node_voltages[node] - v_u) < 1e-10
    assert s_cached.lu_cache_misses > misses_before_dt

    # Explicit invalidate_lu_cache()
    misses_before_inv = s_cached.lu_cache_misses
    s_cached.invalidate_lu_cache()
    r_c = s_cached.step_transient(dt2)
    r_u = s_ref.step_transient(dt2)
    assert abs(r_c.node_voltages["out"] - r_u.node_voltages["out"]) < 1e-10
    assert s_cached.lu_cache_misses == misses_before_inv + 1

    # Speed benchmark on 2000 linear transient steps
    c_bench_c, _ = _build_linear_rlc()
    c_bench_u, _ = _build_linear_rlc()
    sb_c = MNASolver(c_bench_c)
    sb_u = MNASolver(c_bench_u)
    sb_u.use_lu_cache = False
    t0 = time.perf_counter()
    for _ in range(2000):
        sb_c.step_transient(dt)
    t_cached = max(1e-9, time.perf_counter() - t0)
    t1 = time.perf_counter()
    for _ in range(2000):
        sb_u.step_transient(dt)
    t_uncached = time.perf_counter() - t1
    speedup = t_uncached / t_cached
    print(f"[P1 benchmark] 2000 steps: cached={t_cached:.4f}s, uncached={t_uncached:.4f}s, speedup={speedup:.2f}x")
    assert speedup > 1.5, f"Expected substantial LU cache speedup, got {speedup:.2f}x"

    # Nonlinear diode rectifier bypasses static linear LU cache safely
    def _build_rectifier() -> Circuit:
        circ = Circuit()
        circ.add(ACVoltageSource("V1", "in", "0", amplitude=10.0, frequency=1000.0))
        circ.add(Diode("D1", "in", "out"))
        circ.add(Resistor("RL", "out", "0", resistance=1000.0))
        circ.add(Capacitor("CF", "out", "0", capacitance=10e-6))
        circ.add(Ground("G1", "0"))
        return circ

    s_nl_c = MNASolver(_build_rectifier())
    s_nl_u = MNASolver(_build_rectifier())
    s_nl_u.use_lu_cache = False
    for _ in range(80):
        rn_c = s_nl_c.step_transient(2e-5)
        rn_u = s_nl_u.step_transient(2e-5)
        assert abs(rn_c.node_voltages["out"] - rn_u.node_voltages["out"]) < 1e-10
    assert s_nl_c.lu_cache_hits == 0


def test_p1_precise_timers_and_dso_phosphor_persistence(qapp: QApplication) -> None:
    """P1: PreciseTimer on DSO & sim_worker + DPO phosphor persistence painting and menu toggle."""
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage

    from circuitsim.app.dso_panel import DSOOscilloscopeDialog
    from circuitsim.app.sim_worker import SimulationWorkerController
    from circuitsim.components.oscilloscope import Oscilloscope

    ctrl = SimulationWorkerController()
    try:
        worker_timer = ctrl._worker._ensure_timer()
        assert worker_timer.timerType() == Qt.TimerType.PreciseTimer
        assert worker_timer.interval() == 16
    finally:
        ctrl.shutdown()

    osc = Oscilloscope("OSC1")
    dlg = DSOOscilloscopeDialog(osc)
    try:
        assert dlg._refresh_timer.timerType() == Qt.TimerType.PreciseTimer
        assert dlg._refresh_timer.interval() == 16
        assert dlg.state.display.persistence is False

        dlg.resize(980, 620)
        dlg.show()
        qapp.processEvents()

        dlg.btn_display.click()
        menu_dict = dict(dlg.screen_widget.menu_rows)
        assert menu_dict.get("Persistence") == "OFF"
        dlg.softkey_buttons[1].click()
        assert dlg.state.display.persistence is True
        assert dict(dlg.screen_widget.menu_rows).get("Persistence") == "ON"

        t = np.linspace(0.0, 0.06, 600, endpoint=False)
        for frame_idx in range(5):
            phase = frame_idx * 0.4
            c1 = 3.0 * np.sin(2.0 * np.pi * 100.0 * t + phase)
            c2 = 1.5 * np.cos(2.0 * np.pi * 100.0 * t + phase)
            dlg.load_ring_buffer(t, c1, c2)
            _ = dlg.latest_frame
            dlg.screen_widget.resize(620, 400)
            img = QImage(dlg.screen_widget.size(), QImage.Format.Format_ARGB32)
            img.fill(QColor("#0F172A"))
            dlg.screen_widget.render(img)
            qapp.processEvents()

        assert len(dlg.screen_widget._phosphor_history) >= 2

        dlg.softkey_buttons[1].click()
        assert dlg.state.display.persistence is False
        assert dict(dlg.screen_widget.menu_rows).get("Persistence") == "OFF"
        assert len(dlg.screen_widget._phosphor_history) == 0
    finally:
        dlg.close()
        qapp.processEvents()


def test_p2_all_six_themes_switch_cleanly_ltspice_colors_and_persistence(
    qapp: QApplication, tmp_path
) -> None:
    """P2: All 6 themes switch cleanly, LTspice colors/fills match, O2b icon margins hold, .circ & QSettings persist."""
    import json
    import numpy as np
    from PySide6.QtCore import QPointF, QRectF, QSettings, QSize, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.app.themes import (
        THEME_ORDER,
        THEME_REGISTRY,
        ThemeMode,
        get_theme_palette,
    )
    from circuitsim.wiring.serializer import load_document_v2

    expected_ids = ("dark", "ltspice", "light", "catppuccin", "gruvbox", "retro_crt")
    assert set(expected_ids).issubset(set(THEME_REGISTRY.keys()))

    ini_path = tmp_path / "ui_prefs.ini"
    qs = QSettings(str(ini_path), QSettings.Format.IniFormat)
    app_settings = AppSettings(data_dir=tmp_path / "app_data")

    win = MainWindow(settings=app_settings, qsettings=qs)
    try:
        win.resize(1280, 800)
        win.show()
        qapp.processEvents()

        scene = win.circuit_scene
        r1 = scene.place_new_component("resistor", QPointF(0.0, 0.0))
        g1 = scene.place_new_component("ground", QPointF(80.0, 20.0))
        scene.add_wire([(40, 0), (80, 0)])
        qapp.processEvents()

        # Cycle cleanly through all 6 themes and verify palette tokens, canvas pixels & O2b palette icons
        for mode in THEME_ORDER:
            win.apply_theme(mode)
            qapp.processEvents()
            assert win.theme == mode
            assert scene.theme == mode
            pal = get_theme_palette(mode)
            assert win.theme_combo.currentData() == mode.value

            # Verify O2b row height & >= 3px top/bottom margin on square/wide icons
            tree = win.palette_widget.tree
            assert tree.iconSize().width() == 40
            assert tree.iconSize().height() == 22
            for cid in ("resistor", "opamp", "npn_bjt", "ic_555", "oscilloscope"):
                actual_cid = "ne555" if cid == "ic_555" else cid
                pm = win.symbol_library.create_palette_icon(
                    actual_cid, theme=mode, size=(40, 22)
                ).pixmap(QSize(40, 22), 3.0)
                assert pm.width() == 120 and pm.height() == 66
                img_icon = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
                buf_ic = img_icon.constBits()
                arr_ic = np.frombuffer(
                    buf_ic, dtype=np.uint8, count=img_icon.height() * img_icon.bytesPerLine()
                ).reshape(img_icon.height(), img_icon.bytesPerLine() // 4, 4)
                alpha_ic = arr_ic[:, : img_icon.width(), 3]
                # Top & bottom rows (3x DPR -> >= 3 px logical / 9 px physical vertical margin; >= 6 px clear)
                assert int(alpha_ic[:6, :].max()) <= 16, f"{actual_cid} clipped top in {mode.value}"
                assert int(alpha_ic[-6:, :].max()) <= 16, f"{actual_cid} clipped bottom in {mode.value}"

        # Explicit Classic LTspice (Old Mode) pixel verification
        win.apply_theme(ThemeMode.LTSPICE)
        qapp.processEvents()
        lt_pal = get_theme_palette("ltspice")
        assert lt_pal.canvas_bg.upper() == "#C8C8C8"
        assert lt_pal.wire_color.upper() == "#000080"
        assert lt_pal.symbol_fill.upper() == "#FFFFC8"

        prev_grid = scene.show_grid
        scene.set_show_grid(False)
        img_lt = QImage(240, 120, QImage.Format.Format_ARGB32_Premultiplied)
        img_lt.fill(QColor(lt_pal.canvas_bg))
        p_lt = QPainter(img_lt)
        scene.render(p_lt, QRectF(0, 0, 240, 120), QRectF(-60, -40, 160, 80))
        p_lt.end()
        scene.set_show_grid(prev_grid)

        buf_lt = img_lt.constBits()
        arr_lt = np.frombuffer(
            buf_lt, dtype=np.uint8, count=img_lt.height() * img_lt.bytesPerLine()
        ).reshape(img_lt.height(), img_lt.bytesPerLine() // 4, 4)
        b_ch, g_ch, r_ch = arr_lt[:, :240, 0], arr_lt[:, :240, 1], arr_lt[:, :240, 2]
        # Background #C8C8C8 (200, 200, 200)
        assert int(np.count_nonzero((r_ch == 200) & (g_ch == 200) & (b_ch == 200))) > 5000
        # LTspice pale yellow body fill #FFFFC8 (255, 255, 200)
        assert int(np.count_nonzero((r_ch >= 245) & (g_ch >= 245) & (b_ch <= 215) & (b_ch >= 185))) > 50
        # LTspice navy wires & strokes #000080 (0, 0, 128)
        assert int(np.count_nonzero((r_ch <= 15) & (g_ch <= 15) & (b_ch >= 110) & (b_ch <= 145))) > 50

        # .circ persistence for new ltspice theme + legacy dark/light compatibility
        circ_path = tmp_path / "ltspice_test.circ"
        assert win.save_to_path(circ_path) is True
        raw_json = json.loads(circ_path.read_text(encoding="utf-8"))
        assert raw_json["view"]["theme"] == "ltspice"
        doc_reloaded = load_document_v2(circ_path)
        assert doc_reloaded.view.theme == "ltspice"

        for legacy_theme in ("dark", "light"):
            raw_copy = dict(raw_json)
            raw_copy["view"] = dict(raw_json["view"], theme=legacy_theme)
            leg_path = tmp_path / f"legacy_{legacy_theme}.circ"
            leg_path.write_text(json.dumps(raw_copy), encoding="utf-8")
            assert load_document_v2(leg_path).view.theme == legacy_theme
    finally:
        win.circuit_view.pip_tray.clear_all()
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()

    # Reopening with QSettings restores Classic LTspice automatically
    qs2 = QSettings(str(ini_path), QSettings.Format.IniFormat)
    win2 = MainWindow(
        settings=AppSettings(data_dir=tmp_path / "app_data"),
        restore_saved_theme=True,
        qsettings=qs2,
    )
    try:
        assert win2.theme == ThemeMode.LTSPICE
        assert win2.circuit_scene.theme == ThemeMode.LTSPICE
    finally:
        win2.circuit_scene.undo_stack.setClean()
        win2._is_closing = True
        win2.close()
        qapp.processEvents()


def test_p3_command_bar_icons_and_floating_quick_strip(
    qapp: QApplication, tmp_path
) -> None:
    """P3: Single-row grouped Command Bar, Hero Transport Pill, vector icons, and Floating Quick-Place Strip."""
    from PySide6.QtWidgets import QToolBar

    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.app.themes import ThemeMode

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "app_data"))
    try:
        win.resize(1280, 800)
        win.show()
        qapp.processEvents()

        # Single grouped toolbar; redundant 3rd-row place_tb removed
        toolbars = win.findChildren(QToolBar)
        assert len(toolbars) == 1
        assert not hasattr(win, "place_tb")
        assert hasattr(win, "sim_transport_pill")
        assert win.sim_transport_pill.objectName() == "SimTransportPill"

        # Every primary toolbar action has a non-null vector QIcon
        primary_actions = (
            win.act_new,
            win.act_open,
            win.act_save,
            win.act_undo,
            win.act_redo,
            win.act_rotate,
            win.act_flip,
            win.act_wire_mode,
            win.act_junction,
            win.act_delete,
            win.act_run,
            win.act_pause,
            win.act_stop,
            win.act_live_probe_hud,
            win.act_calculators,
        )
        for act in primary_actions:
            assert not act.icon().isNull(), f"Missing icon on {act.text()}"

        # Quick-Place / Quick-Add Strip visible at top of workspace
        strip = win.circuit_view.quick_strip
        assert strip.isVisible()
        assert strip.parent() in (win.central_host, win.circuit_view.viewport())
        assert win.circuit_view.quick_place_strip is strip
        assert len(strip.buttons) == 7

        # Clicking "R" starts resistor placement & esc/toggle hides strip
        strip.buttons["resistor"].click()
        qapp.processEvents()
        assert win.circuit_view.placing_component_type == "resistor"
        assert strip.buttons["resistor"].isChecked()
        win.circuit_view.cancel_component_placement()
        qapp.processEvents()
        assert win.circuit_view.placing_component_type is None

        # Non-overlapping with minimap & PiP tray at 1280x800
        from PySide6.QtCore import QPoint, QPointF, QRect

        osc = win.circuit_scene.place_new_component("oscilloscope", QPointF(0.0, 0.0))
        dso_dlg = win.open_dso_dialog_for_item(osc)
        win.minimize_instrument_to_pip(dso_dlg)
        win.act_show_minimap.setChecked(True)
        win.circuit_view._reposition_minimap()
        qapp.processEvents()
        assert win.circuit_view._minimap.isVisible()
        assert win.circuit_view.pip_tray.isVisible()

        def _rect_in_win(w):
            return QRect(w.mapTo(win, QPoint(0, 0)), w.size())

        assert not _rect_in_win(strip).intersects(_rect_in_win(win.circuit_view._minimap))
        assert not _rect_in_win(strip).intersects(_rect_in_win(win.circuit_view.pip_tray))

        # Quick-place toggle action in View menu works
        win.act_show_quick_strip.setChecked(False)
        qapp.processEvents()
        assert not strip.isVisible()
        win.act_show_quick_strip.setChecked(True)
        qapp.processEvents()
        assert strip.isVisible()

        # Recolors cleanly across themes and stays unclipped at 1024x768
        win.apply_theme(ThemeMode.RETRO_CRT)
        win.resize(1024, 768)
        qapp.processEvents()
        assert win.speed_combo.isVisible()
        assert win.theme_combo.isVisible()
    finally:
        win.circuit_view.pip_tray.clear_all()
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()


def test_p4_workbench_overview_no_sliders_and_unified_status_bar(
    qapp: QApplication, tmp_path
) -> None:
    """P4: Empty overview inspector, component inspector (zero QSlider), and unified 3-zone HUD."""
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QPushButton, QSlider

    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "app_data"))
    try:
        win.resize(1280, 800)
        win.show()
        qapp.processEvents()

        # Invariants G2 & test_view_stability width/height contracts
        assert win.info_dock.width() == 280
        assert win.info_dock.findChildren(QSlider) == []
        assert win.statusBar().height() == 26
        assert win.status_sim.parent() is None
        assert isinstance(win.status_zoom, QPushButton)

        insp = win.inspector_widget
        assert insp.stack.currentWidget() is insp.overview_page
        assert not insp.shortcuts_label.isVisible()

        # Accordion toggles shortcuts cleanly
        insp.btn_shortcuts_toggle.click()
        qapp.processEvents()
        assert insp.shortcuts_label.isVisible()
        assert "Shortcuts" in insp.shortcuts_label.text() or "Ctrl+" in insp.shortcuts_label.text()
        insp.btn_shortcuts_toggle.click()
        qapp.processEvents()
        assert not insp.shortcuts_label.isVisible()

        # Health button opens Problems dock
        assert not win.problems_dock.isVisible()
        insp.health_btn.click()
        qapp.processEvents()
        assert win.problems_dock.isVisible()
        win.problems_dock.hide()
        qapp.processEvents()

        # Build simple circuit and check overview summary counts
        r1 = win.circuit_scene.place_new_component("resistor", QPointF(-80.0, 0.0))
        pot = win.circuit_scene.place_new_component("potentiometer", QPointF(80.0, 0.0))
        win.circuit_scene.add_wire([(-40, 0), (40, 0)])
        win.circuit_scene.clearSelection()
        qapp.processEvents()

        assert insp.stack.currentWidget() is insp.overview_page
        assert insp.tile_components_val.text() == "2"
        assert insp.tile_wires_val.text() == "1"
        assert int(insp.tile_nets_val.text()) >= 1

        # Select potentiometer -> component card page, zero QSliders, info_label synced
        pot.setSelected(True)
        qapp.processEvents()
        assert insp.stack.currentWidget() is insp.component_page
        assert insp.comp_designator_lbl.text() == pot.component.name
        assert pot.component.name in win.info_label.text()
        assert win.info_dock.findChildren(QSlider) == []
        assert win.info_dock.width() == 280

        r1.setSelected(True)
        qapp.processEvents()
        assert win.info_dock.findChildren(QSlider) == []

        # Clicking Zoom button triggers zoom_to_fit cleanly
        win.circuit_view.zoom_out()
        qapp.processEvents()
        zoom_before = win.circuit_view.zoom_factor
        win.status_zoom.click()
        qapp.processEvents()
        assert win.circuit_view.zoom_factor != zoom_before
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()


def test_p5_two_tier_grid_renders_across_all_themes_and_clean_export_restores_theme(
    qapp: QApplication,
) -> None:
    """P5: Zoom-aware two-tier grid, LTspice dot matrix, origin reticle, and export restoration."""
    import numpy as np
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    from circuitsim.app.themes import THEME_ORDER, ThemeMode, get_theme_palette
    from circuitsim.canvas.export import export_schematic_to_image
    from circuitsim.canvas.scene import CircuitScene
    from circuitsim.canvas.symbol_renderer import SymbolLibrary

    lib = SymbolLibrary()
    scene = CircuitScene(lib, theme=ThemeMode.DARK)
    scene.place_new_component("resistor", QPointF(0.0, 0.0))
    scene.place_new_component("ground", QPointF(80.0, 20.0))
    scene.add_wire([(40, 0), (80, 0)])
    qapp.processEvents()

    # Render across all 6 themes at normal zoom (~1.0x) and zoomed-out (~0.35x)
    for mode in THEME_ORDER:
        scene.set_theme(mode)
        for src_rect in (
            QRectF(-120.0, -120.0, 240.0, 240.0),
            QRectF(-340.0, -340.0, 680.0, 680.0),
        ):
            img = QImage(240, 240, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(QColor(get_theme_palette(mode).canvas_bg))
            p = QPainter(img)
            scene.render(p, QRectF(0, 0, 240, 240), src_rect)
            p.end()
            assert not img.isNull()

    # LTspice mode uses discrete dot matrix (not continuous lines) away from origin
    scene.set_theme(ThemeMode.LTSPICE)
    lt_bg = QColor(get_theme_palette(ThemeMode.LTSPICE).canvas_bg)
    img_dots = QImage(200, 200, QImage.Format.Format_ARGB32_Premultiplied)
    img_dots.fill(lt_bg)
    p2 = QPainter(img_dots)
    scene.drawBackground(p2, QRectF(10.0, 10.0, 200.0, 200.0))
    p2.end()
    buf = img_dots.constBits()
    arr = np.frombuffer(
        buf, dtype=np.uint8, count=img_dots.height() * img_dots.bytesPerLine()
    ).reshape(img_dots.height(), img_dots.bytesPerLine() // 4, 4)
    rgb = arr[:, :200, :3]
    # Note drawBackground used origin translation at (0,0) in QPainter -> coordinate 100 in img maps to 100 in scene
    is_bg = (rgb[:, :, 0] == lt_bg.blue()) & (rgb[:, :, 1] == lt_bg.green()) & (rgb[:, :, 2] == lt_bg.red())
    non_bg_count = int(np.count_nonzero(~is_bg))
    assert non_bg_count > 10  # Dots rendered
    assert int(np.count_nonzero(is_bg[100, :])) > 160  # Major grid line y=100 is mostly canvas bg (dots only)

    # Clean light-paper export renders #FFFFFF paper & strictly restores active theme + grid flag
    for active_theme in (ThemeMode.RETRO_CRT, ThemeMode.LTSPICE):
        scene.set_theme(active_theme)
        scene.set_show_grid(True)
        img_pub = export_schematic_to_image(scene, publication=True, scale=2.0)
        assert img_pub is not None
        corner = img_pub.pixelColor(0, 0)
        assert (corner.red(), corner.green(), corner.blue()) == (255, 255, 255)
        assert scene.theme == active_theme
        assert scene.show_grid is True

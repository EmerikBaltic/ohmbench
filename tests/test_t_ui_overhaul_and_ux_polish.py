"""Phase T verification: Modern UI Overhaul (Midnight & Classic light) + UX & Stability Polish."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def isolated_user_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    user_root = tmp_path / "ohmbench_user"
    (user_root / "parts").mkdir(parents=True, exist_ok=True)
    (user_root / "chips").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(user_root))
    monkeypatch.setenv("OHMBENCH_DATA_DIR", str(user_root))
    return user_root


def test_t0_phase_t_scaffolding(qapp: QApplication, isolated_user_data_dir: Path) -> None:
    """T0: Offscreen Qt fixture and isolated user dir are ready."""
    assert qapp is not None
    assert isolated_user_data_dir.is_dir()


def test_t4_all_components_editable_params_and_reset_state_safety() -> None:
    """T4: Every registered component exposes valid parameters and survives reset_state/edge cases."""
    from circuitsim.components.chip_pin import ChipPin
    from circuitsim.components.custom_chip import CustomChip, ChipPinSpec, CustomChipDefinition
    from circuitsim.components.factory import KNOWN_COMPONENT_TYPES, create_default_component_model
    from circuitsim.components.sequential import Counter4Bit

    for idx, ctype in enumerate(KNOWN_COMPONENT_TYPES, start=1):
        comp = create_default_component_model(ctype, f"U_AUDIT_{idx}")
        params = comp.get_editable_parameters()
        for p in params:
            val = comp.get_parameter_value(p.key)
            assert val is not None, f"{ctype}.{p.key} returned None"
        comp.reset_state()

    # CustomChip + ChipPin sanity
    cp = ChipPin("CP1", "n1", pin_number=1, pin_name="IN", side="left")
    for p in cp.get_editable_parameters():
        assert cp.get_parameter_value(p.key) is not None
    cp.reset_state()

    defn = CustomChipDefinition(
        chip_id="audit_chip",
        name="AUDIT_CHIP",
        pins=[
            ChipPinSpec(pin_number=1, name="A", side="left"),
            ChipPinSpec(pin_number=2, name="Y", side="right"),
        ],
    )
    cc = CustomChip("IC1", defn, nodes=("n1", "n2"))
    for p in cc.get_editable_parameters():
        assert cc.get_parameter_value(p.key) is not None
    cc.reset_state()

    # Counter4Bit float-count edge case resilience
    cnt = Counter4Bit("CTR1", "clk", "rst", "q0", "q1", "q2", "q3")
    cnt.count = 3.7  # type: ignore[assignment]
    cnt.initial_count = 2.4  # type: ignore[assignment]
    _ = cnt._sync_outputs()
    _ = cnt.display_value
    cnt.step_sequential({"clk": 5.0, "rst": 0.0})
    cnt.reset_state()
    assert cnt.count == 2


def test_t4_bulk_delete_undo_redo_no_wire_graph_error(
    qapp: QApplication, tmp_path: Path
) -> None:
    """T4: Selecting/deleting multiple wired parts and running undo/redo repeatedly never raises WireGraphError."""
    from PySide6.QtCore import QPointF
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "app_data"))
    try:
        win.show()
        qapp.processEvents()
        sc = win.circuit_scene

        v1 = sc.place_new_component("dc_voltage", QPointF(-120.0, 0.0))
        r1 = sc.place_new_component("resistor", QPointF(0.0, -40.0))
        r2 = sc.place_new_component("resistor", QPointF(0.0, 40.0))
        g1 = sc.place_new_component("ground", QPointF(-120.0, 80.0))

        t_vp = v1.terminal_scene_positions_px()["pos"]
        t_vn = v1.terminal_scene_positions_px()["neg"]
        t_r1a = r1.terminal_scene_positions_px()["a"]
        t_r1b = r1.terminal_scene_positions_px()["b"]
        t_r2a = r2.terminal_scene_positions_px()["a"]
        t_g = g1.terminal_scene_positions_px()["gnd"]

        sc.add_wire([t_vp, t_r1a])
        sc.add_wire([t_r1b, t_r2a])
        sc.add_wire([t_vn, t_g])
        qapp.processEvents()

        # Delete R1 & R2, inspect, undo/redo 3x rapidly
        sc.clearSelection()
        r1.setSelected(True)
        r2.setSelected(True)
        assert sc.delete_selected(detach_unselected_wires=True)
        qapp.processEvents()
        win._update_info_panel(v1)

        for _ in range(3):
            sc.undo_stack.undo()
            qapp.processEvents()
            win._update_info_panel(r1)
            sc.undo_stack.redo()
            qapp.processEvents()
            win._update_info_panel(v1)

        conn = sc.extract_connectivity_result()
        assert conn is not None
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()


def test_t1_all_themes_palette_completeness_and_live_switch(
    qapp: QApplication, tmp_path: Path
) -> None:
    """T1: All 6 themes share full ThemePalette tokens and switch cleanly across MainWindow + Grapher + Canvas."""
    from PySide6.QtCore import QPointF
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.app.themes import (
        THEME_ORDER,
        ThemeMode,
        ThemePalette,
        get_theme_palette,
        resolve_theme_mode,
    )
    from circuitsim.engine.ngspice_analyses import AnalysisResult, TraceSeries
    import numpy as np

    assert get_theme_palette("dark").display_name == "Midnight"
    assert get_theme_palette("light").display_name == "Classic light"
    assert resolve_theme_mode("Midnight") == ThemeMode.DARK
    assert resolve_theme_mode("Classic light") == ThemeMode.LIGHT

    required_fields = tuple(ThemePalette.__dataclass_fields__.keys())
    for mode in THEME_ORDER:
        pal = get_theme_palette(mode)
        for field_name in required_fields:
            assert hasattr(pal, field_name), f"{mode.value} missing ThemePalette field {field_name}"

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "app_data"))
    try:
        win.resize(1280, 800)
        win.show()
        qapp.processEvents()

        win.circuit_scene.place_new_component("resistor", QPointF(0.0, 0.0))
        res = AnalysisResult(
            analysis_type="dc_sweep",
            title="Test",
            x_label="Vin",
            x_unit="V",
            y_label="Vout",
            y_unit="V",
            traces=[TraceSeries("V(out)", np.array([0.0, 5.0]), np.array([0.0, 2.5]), "V", "V")],
        )
        grapher = win.show_analysis_in_grapher(res)
        setup = win.open_analysis_setup_dialog()

        for mode in THEME_ORDER:
            win.apply_theme(mode)
            qapp.processEvents()
            assert win.theme == mode
            assert grapher._theme_mode == mode
            assert setup._theme_mode == mode
            assert not grapher.current_page().plot_widget.grab().isNull()
            assert not win.circuit_view.viewport().grab().isNull()
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()


def test_t2_toolbar_quick_add_and_onboarding_card_lifecycle(
    qapp: QApplication, tmp_path: Path
) -> None:
    """T2: Onboarding card lifecycle, Quick add bar buttons, and clean 1024x768 toolbar fit."""
    from PySide6.QtCore import QPointF, Qt
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "app_data"))
    try:
        win.resize(1024, 768)
        win.show()
        qapp.processEvents()

        # Onboarding card visible & mouse-transparent when empty
        card = win.circuit_view.onboarding_card
        assert card.isVisible()
        assert bool(card.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        assert "Start your circuit" in card.title_lbl.text()

        # Toolbar & Quick add visible at 1024x768 without clipping
        assert win.main_tb.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextUnderIcon
        assert win.speed_combo.isVisible()
        assert win.engine_combo.isVisible()
        assert win.theme_combo.isVisible()
        strip = win.circuit_view.quick_strip
        assert strip.isVisible()
        assert len(strip.buttons) == 7

        # Placing a part hides onboarding card; deleting restores it
        r1 = win.circuit_scene.place_new_component("resistor", QPointF(0.0, 0.0))
        qapp.processEvents()
        assert not card.isVisible()

        win.circuit_scene.clearSelection()
        r1.setSelected(True)
        win.circuit_scene.delete_selected()
        qapp.processEvents()
        assert card.isVisible()
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()


def test_t3_properties_cards_and_solver_selector(
    qapp: QApplication, tmp_path: Path
) -> None:
    """T3: Properties dock renders structured cards with zero QSlider, Solver/View selectors, and QSettings persistence."""
    from PySide6.QtCore import QPointF, QSettings
    from PySide6.QtWidgets import QSlider
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.app.themes import ThemeMode
    from circuitsim.engine.simulation_session import SolverEngineMode

    ini_path = tmp_path / "t3_prefs.ini"
    qs = QSettings(str(ini_path), QSettings.Format.IniFormat)
    app_settings = AppSettings(data_dir=tmp_path / "app_data")

    win = MainWindow(settings=app_settings, qsettings=qs)
    try:
        win.resize(1280, 800)
        win.show()
        qapp.processEvents()

        assert win.palette_dock.windowTitle() == "Components"
        assert win.info_dock.windowTitle() == "Properties"
        assert win.info_dock.findChildren(QSlider) == []

        insp = win.inspector_widget
        assert insp.stack.currentWidget() is insp.overview_page
        assert insp.tile_components_val.text() == "0"

        # Place & select a resistor -> switches to component card, still zero QSlider
        r1 = win.circuit_scene.place_new_component("resistor", QPointF(0.0, 0.0))
        qapp.processEvents()
        assert insp.tile_components_val.text() == "1"
        win.circuit_scene.clearSelection()
        r1.setSelected(True)
        qapp.processEvents()
        assert insp.stack.currentWidget() is insp.component_page
        assert win.info_dock.findChildren(QSlider) == []

        # Solver, Grid, Symbols, Theme controls in Properties cards work live
        idx_ng = insp.solver_combo.findData(SolverEngineMode.NGSPICE.value)
        insp.solver_combo.setCurrentIndex(idx_ng)
        assert win.engine_mode == SolverEngineMode.NGSPICE

        insp.grid_visible_cb.setChecked(False)
        assert win.circuit_scene.show_grid is False

        idx_ieee = insp.symbols_combo.findData("IEEE")
        insp.symbols_combo.setCurrentIndex(idx_ieee)
        assert win._symbol_standard == "IEEE"

        idx_light = insp.theme_combo.findData(ThemeMode.LIGHT.value)
        insp.theme_combo.setCurrentIndex(idx_light)
        assert win.theme == ThemeMode.LIGHT
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()

    # Re-open with QSettings restores Theme, Show grid, and Symbols
    qs2 = QSettings(str(ini_path), QSettings.Format.IniFormat)
    win2 = MainWindow(settings=app_settings, restore_saved_theme=True, qsettings=qs2)
    try:
        assert win2.theme == ThemeMode.LIGHT
        assert win2.circuit_scene.show_grid is False
        assert win2._symbol_standard == "IEEE"
    finally:
        win2.circuit_scene.undo_stack.setClean()
        win2._is_closing = True
        win2.close()
        qapp.processEvents()


def test_t5_esc_cancels_modes_and_eng_unit_parser(
    qapp: QApplication, tmp_path: Path
) -> None:
    """T5: Esc resets active tools to Select, empty Run gives gentle message, eng units & SPICE list parse cleanly."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.dialogs.value_parser import parse_engineering_value
    from circuitsim.ui.analysis_setup_dialog import _parse_float_list

    # Engineering unit parsing verification
    assert parse_engineering_value("4.7k") == pytest.approx(4700.0)
    assert parse_engineering_value("100n") == pytest.approx(1e-7)
    assert parse_engineering_value("22u") == pytest.approx(2.2e-5)
    assert parse_engineering_value("10µ") == pytest.approx(1e-5)
    assert parse_engineering_value("1M") == pytest.approx(1e6)
    assert parse_engineering_value("1meg") == pytest.approx(1e6)
    assert parse_engineering_value("50m") == pytest.approx(0.05)
    assert parse_engineering_value("2.2p") == pytest.approx(2.2e-12)
    assert _parse_float_list("1k, 4.7k, 10k") == pytest.approx((1000.0, 4700.0, 10000.0))

    win = MainWindow(settings=AppSettings(data_dir=tmp_path / "app_data"))
    try:
        win.show()
        qapp.processEvents()

        # Gentle empty-circuit Run guard (no error state / no dialog crash)
        win.start_simulation()
        qapp.processEvents()
        assert "Place components to simulate" in win.statusBar().currentMessage()

        # Esc cancels placement mode cleanly
        win.circuit_view.start_component_placement("resistor")
        assert win.circuit_view.placing_component_type == "resistor"
        esc_ev = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(win.circuit_view, esc_ev)
        qapp.processEvents()
        assert win.circuit_view.placing_component_type is None

        # Esc cancels wire mode cleanly
        win.circuit_view.set_wire_mode(True)
        assert win.circuit_view.wire_mode_enabled is True
        QApplication.sendEvent(
            win.circuit_view,
            QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
        )
        qapp.processEvents()
        assert win.circuit_view.wire_mode_enabled is False

        # Esc cancels live probe HUD cleanly
        win.act_live_probe_hud.setChecked(True)
        assert win.circuit_view.live_probe_hud_enabled is True
        QApplication.sendEvent(
            win.circuit_view,
            QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
        )
        qapp.processEvents()
        assert win.circuit_view.live_probe_hud_enabled is False
        assert win.act_live_probe_hud.isChecked() is False

        # Single-line window title check
        assert "\n" not in win.windowTitle()
        assert "Untitled" in win.windowTitle()
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()

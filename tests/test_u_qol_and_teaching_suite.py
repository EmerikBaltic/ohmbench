"""Phase U tests: Toolbar bugfix + 20 QoL, visual intuition & teaching features."""

from __future__ import annotations

import os
from pathlib import Path
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QToolButton

from circuitsim.app.main_window import MainWindow
from circuitsim.app.themes import ThemeMode
from circuitsim.engine.simulation_session import (
    SimulationState,
    compute_transport_controls_state,
)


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
        win.close()
        _pump(qapp, 4)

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


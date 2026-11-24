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

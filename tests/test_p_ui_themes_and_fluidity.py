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

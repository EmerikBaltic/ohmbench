"""Phase N regression suite: Palette dedup, PiP instruments, Net Labels & Notes, DSO FFT/THD, Monte Carlo & E12/E24, Hover Probe & Circuit Doctor."""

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


def test_n0_phase_n_scaffolding(qapp: QApplication) -> None:
    assert qapp is not None

"""Phase S verification: The Simulation Grapher & Pro SPICE Analyses."""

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

from circuitsim.engine.ngspice_driver import NgspiceUnavailableError, get_ngspice_driver


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def isolated_user_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "ohmbench_user_data"))


def _require_ngspice():
    try:
        return get_ngspice_driver()
    except NgspiceUnavailableError as exc:
        pytest.fail(f"ngspice-47 runtime unavailable for Phase S verification: {exc}")


def test_s0_phase_s_scaffolding():
    import circuitsim.ui as ui_pkg

    assert hasattr(ui_pkg, "__all__")
    drv = _require_ngspice()
    assert drv is not None

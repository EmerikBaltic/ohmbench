"""Phase R regression suite: ctypes libngspice driver, netlist compiler & result mapper, dual-engine session, vendor .SUBCKT importer & macromodel chips, and SPICE error diagnostics."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture()
def isolated_user_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate `OHMBENCH_USER_DATA_DIR` and `OHMBENCH_DATA_DIR` inside `tmp_path`."""
    user_root = tmp_path / "ohmbench_user"
    (user_root / "parts").mkdir(parents=True, exist_ok=True)
    (user_root / "chips").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(user_root))
    monkeypatch.setenv("OHMBENCH_DATA_DIR", str(user_root))
    return user_root


def test_r0_phase_r_scaffolding(qapp: QApplication, isolated_user_data_dir: Path) -> None:
    """R0: Verify offscreen Qt scaffolding and isolated user directories work cleanly."""
    assert qapp is not None
    assert isolated_user_data_dir.is_dir()
    assert (isolated_user_data_dir / "chips").is_dir()
    assert (isolated_user_data_dir / "parts").is_dir()
    assert os.environ.get("OHMBENCH_USER_DATA_DIR") == str(isolated_user_data_dir)

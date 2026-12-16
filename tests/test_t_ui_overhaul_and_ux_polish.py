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

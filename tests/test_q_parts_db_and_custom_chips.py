"""Phase Q regression suite: extensible JSON Part Database + SOA, SPICE .model importer & Part Picker, CustomChip core/flattening/SPICE .SUBCKT, canvas rendering & .circ embedding, Chip Designer edit mode & Package Selection."""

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
    """Isolate `OHMBENCH_USER_DATA_DIR` cleanly inside `tmp_path` so real %APPDATA% is untouched."""
    user_root = tmp_path / "ohmbench_user"
    (user_root / "parts").mkdir(parents=True, exist_ok=True)
    (user_root / "chips").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(user_root))
    return user_root


def test_q0_phase_q_scaffolding(qapp: QApplication, isolated_user_data_dir: Path) -> None:
    """Q0: Verify offscreen Qt scaffolding and user-dir isolation work cleanly."""
    assert qapp is not None
    assert isolated_user_data_dir.is_dir()
    assert os.environ.get("OHMBENCH_USER_DATA_DIR") == str(isolated_user_data_dir)

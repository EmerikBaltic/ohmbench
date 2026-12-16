"""Qt-free atomic silent Auto-Save & Crash Recovery snapshot storage."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from typing import Any


_AUTOSAVE_FILENAME = "autosave_recovery.json"


@dataclass(frozen=True)
class AutosaveRecord:
    """Recovered autosave payload with timestamp and optional original file path."""

    saved_at: str
    source_path: str
    document: dict[str, Any]


def get_autosave_dir(user_dir: Path | str | None = None) -> Path:
    """Resolve user-isolated autosave directory honoring `OHMBENCH_USER_DATA_DIR`."""
    if user_dir is not None:
        base = Path(user_dir)
    else:
        env_dir = os.environ.get("OHMBENCH_USER_DATA_DIR", "").strip()
        if env_dir:
            base = Path(env_dir)
        else:
            appdata = os.environ.get("APPDATA", "").strip()
            if appdata:
                base = Path(appdata) / "Ohmbench"
            else:
                base = Path.home() / ".ohmbench"
    return base / "autosave"


def get_autosave_path(user_dir: Path | str | None = None) -> Path:
    return get_autosave_dir(user_dir=user_dir) / _AUTOSAVE_FILENAME


def has_autosave_snapshot(user_dir: Path | str | None = None) -> bool:
    """Return True if a readable recovery snapshot currently exists on disk."""
    p = get_autosave_path(user_dir=user_dir)
    return p.is_file() and p.stat().st_size > 2


def write_autosave_snapshot(
    document_dict: dict[str, Any],
    *,
    source_path: str = "",
    user_dir: Path | str | None = None,
) -> Path:
    """Atomically write an autosave snapshot to disk via temp file + `os.replace`."""
    target = get_autosave_path(user_dir=user_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_path": str(source_path or ""),
        "document": dict(document_dict),
    }
    text = json.dumps(payload, indent=2)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".autosave_", suffix=".tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return target


def load_autosave_snapshot(user_dir: Path | str | None = None) -> AutosaveRecord | None:
    """Load recovery snapshot if valid; return None if missing or corrupt."""
    target = get_autosave_path(user_dir=user_dir)
    if not target.is_file():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    doc = raw.get("document")
    if not isinstance(doc, dict):
        return None
    return AutosaveRecord(
        saved_at=str(raw.get("saved_at", "")),
        source_path=str(raw.get("source_path", "")),
        document=doc,
    )


def clear_autosave_snapshot(user_dir: Path | str | None = None) -> None:
    """Remove any existing recovery snapshot file after clean Save or exit."""
    target = get_autosave_path(user_dir=user_dir)
    try:
        if target.exists():
            target.unlink()
    except OSError:
        pass

"""Qt-free Custom Chip library storage (`.ohmchip.json`) for built-in and user chips."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any

from circuitsim.components.custom_chip import (
    CustomChipDefinition,
    WINDOWS_RESERVED_DEVICE_NAMES,
    slugify_chip_id,
)

CHIP_FILE_SUFFIX: str = ".ohmchip.json"


def _resolve_resource_dir(*parts: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(str(getattr(sys, "_MEIPASS")))
        pkg_candidate = base / "circuitsim"
        if (pkg_candidate.joinpath(*parts)).exists() or pkg_candidate.exists():
            return pkg_candidate.joinpath(*parts)
        return base.joinpath(*parts)
    pkg_root = Path(__file__).resolve().parent.parent
    return pkg_root.joinpath(*parts)


def get_builtin_chips_dir() -> Path:
    """Return built-in `.ohmchip.json` showcase chips directory (`resources/chips`)."""
    return _resolve_resource_dir("resources", "chips")


def get_user_chips_dir(user_dir: Path | str | None = None) -> Path:
    """Return user Custom Chips directory, isolated cleanly inside temp dir during pytest."""
    if user_dir is not None:
        return Path(user_dir)
    env_override = os.environ.get("OHMBENCH_USER_DATA_DIR", "").strip()
    if env_override:
        return Path(env_override) / "chips"
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return Path(tempfile.gettempdir()) / "ohmbench_pytest_isolated" / "chips"
    appdata = os.environ.get("APPDATA", "").strip()
    base = Path(appdata) if appdata else (Path.home() / ".config")
    return base / "Ohmbench" / "chips"


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, allow_nan=False)
    tmp_name: str | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=target.name + ".", suffix=".tmp", dir=str(target.parent)
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
        tmp_name = None
    finally:
        if tmp_name is not None and os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass


def _validate_raw_chip_id(chip_id: str) -> None:
    raw = str(chip_id or "").strip()
    if not raw:
        raise ValueError("Chip ID cannot be empty.")
    if "\x00" in raw or "/" in raw or "\\" in raw or ".." in raw or ":" in raw:
        raise ValueError(f"Unsafe chip ID {chip_id!r}: path traversal or separator characters are forbidden.")
    stem = raw.lower().split(".", 1)[0]
    if stem in WINDOWS_RESERVED_DEVICE_NAMES:
        raise ValueError(f"Unsafe chip ID {chip_id!r}: reserved device name is forbidden.")


def _safe_chip_path(user_dir: Path, chip_id: str) -> Path:
    _validate_raw_chip_id(chip_id)
    base_resolved = user_dir.resolve()
    target = (base_resolved / f"{chip_id}{CHIP_FILE_SUFFIX}").resolve()
    if not target.is_relative_to(base_resolved):
        raise ValueError(f"Chip path escapes user library directory: {chip_id!r}")
    return target


class CustomChipLibrary:
    """Manages built-in and user-created `.ohmchip.json` custom IC definitions."""

    def __init__(
        self,
        *,
        builtin_dir: Path | str | None = None,
        user_dir: Path | str | None = None,
    ) -> None:
        self.builtin_dir: Path = (
            Path(builtin_dir) if builtin_dir is not None else get_builtin_chips_dir()
        )
        self.user_dir: Path = get_user_chips_dir(user_dir)
        self._chips: dict[str, CustomChipDefinition] = {}
        self._user_paths: dict[str, Path] = {}
        self.reload()

    def reload(self) -> None:
        """Reload all built-in and user `.ohmchip.json` definitions."""
        self._chips.clear()
        self._user_paths.clear()

        if self.builtin_dir.is_dir():
            for path in sorted(self.builtin_dir.glob("*.json")):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        defn = CustomChipDefinition.from_dict(raw, is_builtin=True)
                        self._chips[defn.chip_id] = defn
                except Exception:
                    continue

        if self.user_dir.is_dir():
            for path in sorted(self.user_dir.glob("*.json")):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        defn = CustomChipDefinition.from_dict(raw, is_builtin=False)
                        self._chips[defn.chip_id] = defn
                        self._user_paths[defn.chip_id] = path
                except Exception:
                    continue

    def list_chips(self, *, user_only: bool = False) -> list[CustomChipDefinition]:
        """Return copies of all chips (or user chips only) sorted by display name."""
        items = [
            copy.deepcopy(c)
            for c in self._chips.values()
            if (not user_only or not c.is_builtin)
        ]
        items.sort(key=lambda c: (0 if not c.is_builtin else 1, c.name.lower(), c.chip_id))
        return items

    def get_chip(self, chip_id: str) -> CustomChipDefinition | None:
        key = slugify_chip_id(chip_id)
        found = self._chips.get(key) or self._chips.get(str(chip_id).strip())
        return copy.deepcopy(found) if found is not None else None

    def has_user_chip(self, chip_id: str) -> bool:
        key = slugify_chip_id(chip_id)
        found = self._chips.get(key)
        return found is not None and not found.is_builtin

    def save_user_chip(self, definition: CustomChipDefinition) -> Path:
        """Persist `definition` into `user_dir/<chip_id>.ohmchip.json`."""
        stored = copy.deepcopy(definition)
        stored.is_builtin = False
        if stored.chip_id and str(stored.chip_id).strip():
            _validate_raw_chip_id(stored.chip_id)
        safe_id = slugify_chip_id(stored.chip_id or stored.name)
        stored.chip_id = safe_id
        target = _safe_chip_path(self.user_dir, safe_id)
        _atomic_write_json(target, stored.to_dict(include_builtin_flag=False))
        self.reload()
        return target

    def delete_user_chip(self, chip_id: str) -> bool:
        """Remove a user chip JSON file; never deletes built-in showcase chips."""
        _validate_raw_chip_id(chip_id)
        key = slugify_chip_id(chip_id)
        expected_target = _safe_chip_path(self.user_dir, key)
        path = self._user_paths.get(key)
        if path is None or not path.exists():
            return False
        resolved_path = path.resolve()
        if not resolved_path.is_relative_to(self.user_dir.resolve()) or resolved_path != expected_target:
            raise ValueError(f"Refusing to delete chip path outside user directory: {path}")
        resolved_path.unlink()
        self.reload()
        return True

    def import_chip_file(self, src_path: Path | str) -> CustomChipDefinition:
        """Validate and import a `.ohmchip.json` file into the user library."""
        raw = json.loads(Path(src_path).read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("Custom chip file must contain a JSON object.")
        defn = CustomChipDefinition.from_dict(raw, is_builtin=False)
        self.save_user_chip(defn)
        return copy.deepcopy(defn)

    def export_chip_file(self, chip_id: str, dest_path: Path | str) -> Path:
        """Export any built-in or user chip to an explicit `.ohmchip.json` path."""
        defn = self.get_chip(chip_id)
        if defn is None:
            raise KeyError(f"Unknown custom chip {chip_id!r}.")
        dest = Path(dest_path)
        _atomic_write_json(dest, defn.to_dict(include_builtin_flag=False))
        return dest


def get_default_chip_library() -> CustomChipLibrary:
    """Return a freshly loaded `CustomChipLibrary` for the active runtime environment."""
    return CustomChipLibrary()

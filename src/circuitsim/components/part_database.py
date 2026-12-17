"""Qt-free extensible JSON parametric Component Database & SOA ratings service."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Sequence

from circuitsim.dialogs.value_parser import format_engineering_value

SCHEMA_VERSION: int = 1


def _resolve_resource_dir(*parts: str) -> Path:
    """Resolve a bundled resource directory cleanly from source or PyInstaller `_MEIPASS`."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(str(getattr(sys, "_MEIPASS")))
        pkg_candidate = base / "circuitsim"
        if (pkg_candidate.joinpath(*parts)).exists() or pkg_candidate.exists():
            return pkg_candidate.joinpath(*parts)
        return base.joinpath(*parts)
    pkg_root = Path(__file__).resolve().parent.parent
    return pkg_root.joinpath(*parts)


def get_builtin_parts_dir() -> Path:
    """Return the built-in JSON part catalog directory (`resources/parts`)."""
    return _resolve_resource_dir("resources", "parts")


def get_user_parts_dir(user_dir: Path | str | None = None) -> Path:
    """Return the user-extensible JSON parts directory, isolated safely during pytest."""
    if user_dir is not None:
        return Path(user_dir)
    env_override = os.environ.get("OHMBENCH_USER_DATA_DIR", "").strip()
    if env_override:
        return Path(env_override) / "parts"
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return Path(tempfile.gettempdir()) / "ohmbench_pytest_isolated" / "parts"
    appdata = os.environ.get("APPDATA", "").strip()
    base = Path(appdata) if appdata else (Path.home() / ".config")
    return base / "Ohmbench" / "parts"


_TYPE_DISPLAY_NAMES: dict[str, str] = {
    "npn_bjt": "NPN BJT",
    "pnp_bjt": "PNP BJT",
    "nmos": "N-MOSFET",
    "pmos": "P-MOSFET",
    "diode": "Diode",
    "zener_diode": "Zener Diode",
    "led": "LED",
    "opamp": "Op-Amp",
    "comparator": "Comparator",
}


@dataclass(frozen=True)
class PartRecord:
    """Parametric datasheet record loaded from built-in or user JSON packs."""

    part_number: str
    component_type: str
    category: str = "Semiconductors"
    manufacturer: str = ""
    package: str = ""
    polarity_or_subtype: str = ""
    summary: str = ""
    tags: tuple[str, ...] = ()
    parameters: dict[str, float] = field(default_factory=dict)
    ratings: dict[str, float] = field(default_factory=dict)
    extra_attrs: dict[str, Any] = field(default_factory=dict)
    source: str = "builtin"  # "builtin" | "user"
    source_ref: str = ""

    @property
    def type_display_name(self) -> str:
        return _TYPE_DISPLAY_NAMES.get(self.component_type, self.component_type)

    def vmax_value(self) -> float | None:
        for key in ("v_max", "v_ceo", "v_ds_max", "v_rrm", "v_z"):
            if key in self.ratings:
                return float(self.ratings[key])
        if "bv" in self.parameters:
            return float(self.parameters["bv"])
        if "v_z" in self.parameters:
            return float(self.parameters["v_z"])
        return None

    def imax_value(self) -> float | None:
        for key in ("i_max", "i_c_max", "i_d_max", "i_f_max", "i_z_max"):
            if key in self.ratings:
                return float(self.ratings[key])
        if "max_current" in self.parameters:
            return float(self.parameters["max_current"])
        return None

    def pmax_value(self) -> float | None:
        if "p_max" in self.ratings:
            return float(self.ratings["p_max"])
        for key in ("max_power_w", "max_power"):
            if key in self.parameters:
                return float(self.parameters[key])
        return None

    def key_spec_text(self) -> str:
        ct = self.component_type
        p = self.parameters
        if ct in ("npn_bjt", "pnp_bjt"):
            return f"β={p.get('beta_f', 100):g}"
        if ct in ("nmos", "pmos"):
            rds = self.ratings.get("r_ds_on")
            rds_s = f", Rds={format_engineering_value(rds, 'Ω')}" if rds else ""
            return f"Vth={p.get('v_th', 1.5):g}V{rds_s}"
        if ct == "diode":
            return f"Vbr={p.get('bv', 100):g}V"
        if ct == "zener_diode":
            return f"Vz={p.get('v_z', 5.1):g}V"
        if ct == "led":
            return f"Vf={p.get('forward_voltage', 2.0):g}V"
        if ct == "opamp":
            gbw = self.ratings.get("gbw_hz")
            gbw_s = f", {format_engineering_value(gbw, 'Hz')}" if gbw else ""
            return f"Aol={p.get('a_ol', 1e5):.0e}{gbw_s}"
        if ct == "comparator":
            return f"{p.get('v_low', 0.0):g}..{p.get('v_high', 5.0):g}V"
        return self.polarity_or_subtype or "—"

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "part_number": self.part_number,
            "component_type": self.component_type,
            "category": self.category,
            "manufacturer": self.manufacturer,
            "package": self.package,
            "polarity_or_subtype": self.polarity_or_subtype,
            "summary": self.summary,
            "tags": list(self.tags),
            "parameters": {k: float(v) for k, v in self.parameters.items()},
            "ratings": {k: float(v) for k, v in self.ratings.items()},
        }
        if self.extra_attrs:
            out["extra_attrs"] = dict(self.extra_attrs)
        if self.source_ref:
            out["source_ref"] = self.source_ref
        return out

    @classmethod
    def from_dict(
        cls, raw: dict[str, Any], *, default_source: str = "user"
    ) -> PartRecord:
        part_num = str(raw.get("part_number", "")).strip()
        comp_type = str(raw.get("component_type", "")).strip()
        if not part_num or not comp_type:
            raise ValueError("PartRecord requires non-empty 'part_number' and 'component_type'.")
        params_raw = raw.get("parameters", {})
        if not isinstance(params_raw, dict):
            raise ValueError(f"Part {part_num!r}: 'parameters' must be a JSON object.")
        ratings_raw = raw.get("ratings", {})
        if not isinstance(ratings_raw, dict):
            ratings_raw = {}
        tags_raw = raw.get("tags", ())
        tags = tuple(str(t).strip() for t in tags_raw if str(t).strip())
        extra_raw = raw.get("extra_attrs", {})
        if not isinstance(extra_raw, dict):
            extra_raw = {}
        src = str(raw.get("source") or default_source).strip().lower()
        if src not in ("builtin", "user"):
            src = default_source
        mfg_str = str(raw.get("manufacturer") or "").strip()
        src_ref = str(raw.get("source_ref") or "").strip()
        if not src_ref and src == "builtin":
            src_ref = f"{mfg_str} {part_num} Datasheet".strip()

        return cls(
            part_number=part_num,
            component_type=comp_type,
            category=str(raw.get("category") or "Semiconductors").strip(),
            manufacturer=mfg_str,
            package=str(raw.get("package") or "").strip(),
            polarity_or_subtype=str(raw.get("polarity_or_subtype") or "").strip(),
            summary=str(raw.get("summary") or "").strip(),
            tags=tags,
            parameters={str(k): float(v) for k, v in params_raw.items()},
            ratings={str(k): float(v) for k, v in ratings_raw.items()},
            extra_attrs=dict(extra_raw),
            source=src,
            source_ref=src_ref,
        )


def _read_parts_pack(json_path: Path, *, default_source: str) -> list[PartRecord]:
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        items = payload.get("parts", [])
    elif isinstance(payload, list):
        items = payload
    else:
        raise ValueError(f"Invalid parts JSON format in {json_path.name}.")
    records: list[PartRecord] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        records.append(PartRecord.from_dict(entry, default_source=default_source))
    return records


class PartDatabase:
    """Extensible Qt-free parametric component database loading built-in + user JSON packs."""

    def __init__(
        self,
        *,
        builtin_dir: Path | str | None = None,
        user_dir: Path | str | None = None,
    ) -> None:
        self._builtin_dir: Path = (
            Path(builtin_dir) if builtin_dir is not None else get_builtin_parts_dir()
        )
        self._explicit_user_dir: Path | None = (
            Path(user_dir) if user_dir is not None else None
        )
        self._records: dict[tuple[str, str], PartRecord] = {}
        self._ordered_keys: list[tuple[str, str]] = []
        self.reload()

    @property
    def builtin_dir(self) -> Path:
        return self._builtin_dir

    @property
    def user_dir(self) -> Path:
        return get_user_parts_dir(self._explicit_user_dir)

    def reload(self) -> None:
        """Reload all built-in and user JSON part packs."""
        self._records.clear()
        self._ordered_keys.clear()

        def _ingest(record: PartRecord) -> None:
            key = (record.component_type, record.part_number)
            if key not in self._records:
                self._ordered_keys.append(key)
            self._records[key] = record

        if self._builtin_dir.is_dir():
            for jf in sorted(self._builtin_dir.glob("*.json")):
                try:
                    for rec in _read_parts_pack(jf, default_source="builtin"):
                        _ingest(rec)
                except Exception:
                    continue

        udir = self.user_dir
        if udir.is_dir():
            for jf in sorted(udir.glob("*.json")):
                try:
                    for rec in _read_parts_pack(jf, default_source="user"):
                        _ingest(rec)
                except Exception:
                    continue

    def list_parts(
        self,
        component_type: str | None = None,
        query: str = "",
        *,
        include_user: bool = True,
        user_only: bool = False,
    ) -> list[PartRecord]:
        """Return matching `PartRecord` items sorted cleanly after filtering."""
        ctype_filter = str(component_type).strip() if component_type else None
        tokens = [tok for tok in str(query or "").strip().lower().split() if tok]
        out: list[PartRecord] = []
        for key in self._ordered_keys:
            rec = self._records[key]
            if user_only and rec.source != "user":
                continue
            if not include_user and rec.source == "user":
                continue
            if ctype_filter and rec.component_type != ctype_filter:
                continue
            if tokens:
                blob = " ".join(
                    (
                        rec.part_number,
                        rec.component_type,
                        rec.type_display_name,
                        rec.category,
                        rec.manufacturer,
                        rec.package,
                        rec.polarity_or_subtype,
                        rec.summary,
                        " ".join(rec.tags),
                    )
                ).lower()
                if not all(tok in blob for tok in tokens):
                    continue
            out.append(rec)
        return out

    def get_part(
        self, part_number: str, component_type: str | None = None
    ) -> PartRecord | None:
        """Lookup a part by `part_number` (exact case-insensitive or model_name alias)."""
        needle = str(part_number or "").strip()
        if not needle:
            return None
        needle_lower = needle.lower()

        candidates = (
            [r for r in self._records.values() if r.component_type == component_type]
            if component_type
            else list(self._records.values())
        )
        # Prefer user overrides on exact case match first
        for src in ("user", "builtin"):
            for rec in candidates:
                if rec.source != src:
                    continue
                if rec.part_number == needle or rec.extra_attrs.get("model_name") == needle:
                    return rec
        for src in ("user", "builtin"):
            for rec in candidates:
                if rec.source != src:
                    continue
                alias = str(rec.extra_attrs.get("model_name", ""))
                if rec.part_number.lower() == needle_lower or alias.lower() == needle_lower:
                    return rec
        return None

    def save_user_part(
        self, record: PartRecord, pack_name: str = "user_parts.json"
    ) -> Path:
        """Persist `record` into a user JSON pack under `self.user_dir` and reload."""
        return self.save_user_parts_batch([record], pack_name=pack_name)

    def save_user_parts_batch(
        self, records: Sequence[PartRecord], pack_name: str = "user_parts.json"
    ) -> Path:
        """Persist multiple `PartRecord` items cleanly in one JSON write and reload once."""
        raw_pack = str(pack_name or "").strip()
        if (
            not raw_pack
            or "\x00" in raw_pack
            or "/" in raw_pack
            or "\\" in raw_pack
            or ".." in raw_pack
            or ":" in raw_pack
        ):
            raise ValueError(f"Invalid part pack filename {pack_name!r}.")
        stem = raw_pack[:-5] if raw_pack.lower().endswith(".json") else raw_pack
        if not stem or stem in (".", ".."):
            raise ValueError(f"Invalid part pack filename {pack_name!r}.")
        reserved = {
            "con", "prn", "aux", "nul",
            *(f"com{i}" for i in range(1, 10)),
            *(f"lpt{i}" for i in range(1, 10)),
        }
        if stem.lower().split(".", 1)[0] in reserved:
            raise ValueError(f"Reserved Windows device name not allowed for part pack: {pack_name!r}.")

        udir = self.user_dir.resolve()
        udir.mkdir(parents=True, exist_ok=True)
        fname = raw_pack if raw_pack.lower().endswith(".json") else f"{raw_pack}.json"
        target = (udir / fname).resolve()
        if not target.is_relative_to(udir):
            raise ValueError(f"Part pack path escapes user parts directory: {pack_name!r}.")

        existing: list[PartRecord] = []
        if target.is_file():
            try:
                existing = _read_parts_pack(target, default_source="user")
            except Exception:
                existing = []

        merged: dict[tuple[str, str], PartRecord] = {
            (r.component_type, r.part_number): r for r in existing
        }
        order: list[tuple[str, str]] = [
            (r.component_type, r.part_number) for r in existing
        ]
        for rec in records:
            user_rec = PartRecord(
                part_number=rec.part_number,
                component_type=rec.component_type,
                category=rec.category or "Semiconductors",
                manufacturer=rec.manufacturer,
                package=rec.package,
                polarity_or_subtype=rec.polarity_or_subtype,
                summary=rec.summary,
                tags=rec.tags,
                parameters=dict(rec.parameters),
                ratings=dict(rec.ratings),
                extra_attrs=dict(rec.extra_attrs),
                source="user",
                source_ref=rec.source_ref,
            )
            key = (user_rec.component_type, user_rec.part_number)
            if key not in merged:
                order.append(key)
            merged[key] = user_rec

        self.export_parts_json([merged[k] for k in order], target)
        self.reload()
        return target

    def delete_user_part(
        self, part_number: str, component_type: str | None = None
    ) -> bool:
        """Delete a user-defined part from `self.user_dir` packs. Returns True if removed."""
        udir = self.user_dir
        if not udir.is_dir():
            return False
        removed = False
        needle = str(part_number).strip()
        for jf in sorted(udir.glob("*.json")):
            try:
                recs = _read_parts_pack(jf, default_source="user")
            except Exception:
                continue
            kept = [
                r
                for r in recs
                if not (
                    r.part_number == needle
                    and (component_type is None or r.component_type == component_type)
                )
            ]
            if len(kept) != len(recs):
                removed = True
                if kept:
                    self.export_parts_json(kept, jf)
                else:
                    jf.unlink(missing_ok=True)
        if removed:
            self.reload()
        return removed

    def import_parts_json(
        self, json_path: Path | str, pack_name: str = "user_parts.json"
    ) -> list[PartRecord]:
        """Import a parts JSON file into the user parts library and return imported records."""
        src = Path(json_path)
        imported = _read_parts_pack(src, default_source="user")
        for rec in imported:
            self.save_user_part(rec, pack_name=pack_name)
        return imported

    def export_parts_json(
        self, records: Sequence[PartRecord], dest: Path | str
    ) -> Path:
        """Write `records` cleanly as a schema-versioned JSON parts pack."""
        out_path = Path(dest)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "family": "custom",
            "parts": [r.to_dict() for r in records],
        }
        tmp_path = out_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp_path, out_path)
        return out_path

    @staticmethod
    def apply_part_to_component(component: Any, record: PartRecord) -> dict[str, Any]:
        """Apply all parameters, extra attributes, `model_name`, and SOA `ratings` to `component`."""
        param_keys = {p.key for p in component.get_editable_parameters()}
        applied: dict[str, Any] = {}
        for k, v in record.parameters.items():
            fval = float(v)
            if k in param_keys:
                component.set_parameter_value(k, fval)
                applied[k] = fval
            elif hasattr(component, k):
                setattr(component, k, fval)
                applied[k] = fval

        for attr_k, attr_v in record.extra_attrs.items():
            if attr_k != "model_name":
                setattr(component, attr_k, attr_v)

        # Attach full SOA ratings and update Component max ratings
        ratings_map = {str(k): float(v) for k, v in record.ratings.items() if v is not None}
        if hasattr(component, "ratings"):
            component.ratings = ratings_map

        vmax = record.vmax_value()
        imax = record.imax_value()
        pmax = record.pmax_value()
        if hasattr(component, "set_max_ratings"):
            kwargs: dict[str, float] = {}
            if pmax is not None and pmax > 0.0:
                kwargs["max_power"] = float(pmax)
            if vmax is not None and vmax > 0.0:
                kwargs["max_voltage"] = float(vmax)
            if imax is not None and imax > 0.0:
                kwargs["max_current"] = float(imax)
            if kwargs:
                component.set_max_ratings(**kwargs)

        model_label = str(record.extra_attrs.get("model_name", record.part_number))
        if hasattr(component, "model_name"):
            component.model_name = model_label
        return applied


def get_default_part_database() -> PartDatabase:
    """Return a freshly loaded `PartDatabase` honoring `OHMBENCH_USER_DATA_DIR`."""
    return PartDatabase()

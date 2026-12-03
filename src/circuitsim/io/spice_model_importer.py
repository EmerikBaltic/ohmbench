"""Qt-free parser for single and bulk SPICE `.model` libraries into `PartRecord` items."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from circuitsim.components.part_database import PartRecord

_SPICE_SUFFIX_MULTIPLIERS: tuple[tuple[str, float], ...] = (
    ("meg", 1e6),
    ("mil", 25.4e-6),
    ("t", 1e12),
    ("g", 1e9),
    ("k", 1e3),
    ("m", 1e-3),
    ("u", 1e-6),
    ("µ", 1e-6),
    ("n", 1e-9),
    ("p", 1e-12),
    ("f", 1e-15),
)

_NUM_PREFIX_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(.*)$"
)
_MODEL_HEAD_RE = re.compile(
    r"^\s*\.model\s+([A-Za-z0-9_.\-]+)\s+([A-Za-z0-9_]+)\s*(?:\((.*)\)|(.*))?$",
    re.IGNORECASE,
)
_KV_RE = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s,()]+))'
)


@dataclass(frozen=True)
class BulkSpiceImportResult:
    """Result returned by `parse_spice_library_text` / `import_spice_library_file`."""

    records: tuple[PartRecord, ...]
    skipped_count: int = 0
    errors: tuple[str, ...] = ()
    source_path: str = ""


def parse_spice_number(raw: str) -> float:
    """Parse a SPICE numeric token supporting case-insensitive `f/p/n/u/m/k/meg/g/t`."""
    token = str(raw or "").strip()
    if not token:
        raise ValueError("Empty numeric value.")
    m = _NUM_PREFIX_RE.match(token)
    if not m:
        raise ValueError(f"Invalid SPICE number: {raw!r}")
    base = float(m.group(1))
    rest = m.group(2).strip().lower()
    if not rest:
        return base
    for suffix, mult in _SPICE_SUFFIX_MULTIPLIERS:
        if rest.startswith(suffix):
            return base * mult
    raise ValueError(f"Unsupported SPICE unit suffix in {raw!r}")


def _join_spice_continuation_lines(text: str) -> list[str]:
    """Strip full/inline comments cleanly and join SPICE `+` continuation lines."""
    logical: list[str] = []
    for raw_line in str(text or "").splitlines():
        # Strip inline ';' comments
        if ";" in raw_line:
            raw_line = raw_line.split(";", 1)[0]
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("*"):
            continue
        if stripped.startswith("+"):
            cont = stripped[1:].strip()
            if cont and logical:
                logical[-1] = f"{logical[-1]} {cont}"
            continue
        logical.append(stripped)
    return logical


def _extract_model_record(
    name: str,
    kind_raw: str,
    body: str,
    *,
    source_ref: str = "SPICE .model",
) -> PartRecord:
    kind = kind_raw.strip().upper()
    params_raw: dict[str, float] = {}
    meta_str: dict[str, str] = {}
    flags: set[str] = set()

    for m in _KV_RE.finditer(body or ""):
        k = m.group(1).strip().upper()
        raw_val = next((g for g in (m.group(2), m.group(3), m.group(4)) if g is not None), "").strip()
        meta_str[k] = raw_val
        try:
            params_raw[k] = parse_spice_number(raw_val)
        except ValueError:
            continue

    cleaned_for_flags = _KV_RE.sub(" ", body or "")
    for tok in cleaned_for_flags.replace(",", " ").replace("(", " ").replace(")", " ").split():
        flags.add(tok.strip().upper())

    mfg_str = meta_str.get("MFG", "").strip() or "Imported SPICE"
    pkg_str = meta_str.get("PKG", "").strip() or "SPICE"
    dtype_str = meta_str.get("TYPE", "").strip()
    dtype_lower = dtype_str.lower()

    if kind == "D":
        bv_raw = params_raw.get("BV", params_raw.get("VPK"))
        bv_val = abs(bv_raw) if bv_raw is not None and bv_raw != 0 else None
        i_sat_probe = float(params_raw.get("IS", 2.52e-9))
        n_probe = float(params_raw.get("N", 1.752))
        is_schottky = (
            "schottky" in dtype_lower
            or "SCHOTTKY" in flags
            or (i_sat_probe >= 1e-6 and n_probe <= 1.35 and "IBV" not in params_raw and "zener" not in dtype_lower)
        )
        is_zener = (
            "zener" in dtype_lower
            or (
                bv_val is not None
                and 0.0 < bv_val < 100.0
                and not is_schottky
                and ("IBV" in params_raw or "VPK" not in params_raw)
            )
        )
        if is_zener:
            vz = max(0.5, float(bv_val or 5.1))
            i_s = max(1e-18, float(params_raw.get("IS", 1e-12)))
            n_val = max(0.5, float(params_raw.get("N", 1.2)))
            rs_val = max(0.0, float(params_raw.get("RS", 5.0)))
            pmax = max(0.1, float(params_raw.get("PD", params_raw.get("PDMAX", 1.0))))
            imax = max(0.01, float(params_raw.get("IAVE", params_raw.get("IMAX", pmax / vz))))
            return PartRecord(
                part_number=name,
                component_type="zener_diode",
                category="Semiconductors",
                manufacturer=mfg_str,
                package=pkg_str,
                polarity_or_subtype=f"Zener ({vz:g} V)",
                summary=f"Imported SPICE .model Zener diode (Vz={vz:g} V)",
                tags=("spice", "imported", "zener"),
                parameters={
                    "v_z": vz,
                    "i_s": i_s,
                    "n": n_val,
                    "r_s": rs_val,
                    "max_power_w": pmax,
                },
                ratings={
                    "v_z": vz,
                    "v_max": vz,
                    "i_z_max": imax,
                    "i_max": imax,
                    "p_max": pmax,
                },
                source="user",
                source_ref=source_ref,
            )

        bv = max(1.0, float(bv_val or params_raw.get("VPK", 100.0)))
        is_sat = max(1e-18, float(params_raw.get("IS", 2.52e-9)))
        n_val = max(0.5, float(params_raw.get("N", 1.752)))
        rs_val = max(0.0, float(params_raw.get("RS", 0.5)))
        imax = max(0.01, float(params_raw.get("IAVE", params_raw.get("IKF", 1.0))))
        pmax = max(0.1, float(params_raw.get("PD", params_raw.get("PDMAX", 1.0))))
        d_tags = ("spice", "imported", "diode", "schottky") if is_schottky else ("spice", "imported", "diode")
        return PartRecord(
            part_number=name,
            component_type="diode",
            category="Semiconductors",
            manufacturer=mfg_str,
            package=pkg_str,
            polarity_or_subtype="Schottky Diode" if is_schottky else "SPICE Diode",
            summary=f"Imported SPICE .model diode (BV={bv:g} V, Is={is_sat:.3g} A)",
            tags=d_tags,
            parameters={
                "is_sat": is_sat,
                "n": n_val,
                "rs": rs_val,
                "bv": bv,
                "max_current": imax,
                "max_power": pmax,
            },
            ratings={
                "v_rrm": bv,
                "v_max": bv,
                "i_f_max": imax,
                "i_max": imax,
                "p_max": pmax,
            },
            source="user",
            source_ref=source_ref,
        )

    if kind in ("NPN", "PNP"):
        ctype = "npn_bjt" if kind == "NPN" else "pnp_bjt"
        bf = max(1.0, float(params_raw.get("BF", 100.0)))
        br = max(0.1, float(params_raw.get("BR", 1.0)))
        i_s = max(1e-18, float(params_raw.get("IS", 1e-14)))
        v_af = max(1.0, float(params_raw.get("VAF", 100.0)))
        pmax = max(0.05, float(params_raw.get("PD", params_raw.get("PDMAX", 0.5))))
        vceo = max(5.0, float(params_raw.get("VCEO", 45.0)))
        ic_max = max(0.05, float(params_raw.get("ICRATING", params_raw.get("IC", 0.5))))
        return PartRecord(
            part_number=name,
            component_type=ctype,
            category="Semiconductors",
            manufacturer=mfg_str,
            package=pkg_str,
            polarity_or_subtype=f"{kind} SPICE BJT",
            summary=f"Imported SPICE .model {kind} (BF={bf:g}, VAF={v_af:g} V)",
            tags=("spice", "imported", kind.lower(), "bjt"),
            parameters={
                "beta_f": bf,
                "beta_r": br,
                "i_s": i_s,
                "v_af": v_af,
                "max_power_w": pmax,
            },
            ratings={
                "v_ceo": vceo,
                "v_max": vceo,
                "i_c_max": ic_max,
                "i_max": ic_max,
                "p_max": pmax,
            },
            source="user",
            source_ref=source_ref,
        )

    if kind in ("NMOS", "PMOS", "VDMOS"):
        is_pmos = kind == "PMOS" or (kind == "VDMOS" and "PCHAN" in flags)
        ctype = "pmos" if is_pmos else "nmos"
        raw_vto = float(params_raw.get("VTO", -2.0 if is_pmos else 2.0))
        v_th = -abs(raw_vto) if is_pmos else abs(raw_vto)
        r_ds_on = max(0.0, float(params_raw.get("RON", float(params_raw.get("RD", 0.0)) + float(params_raw.get("RS", 0.0)))))
        if "KP" in params_raw:
            kp = max(1e-6, float(params_raw["KP"]))
        elif r_ds_on > 0.0:
            kp = max(0.05, min(120.0, 0.25 / max(r_ds_on, 2e-3)))
        else:
            kp = 0.1
        lam = max(0.0, float(params_raw.get("LAMBDA", 0.01)))
        pmax = max(0.05, float(params_raw.get("PD", params_raw.get("PDMAX", 1.0))))
        vds_max = max(5.0, float(params_raw.get("VDS", 60.0)))
        id_max = max(0.05, float(params_raw.get("ID", 1.0)))
        ratings: dict[str, Any] = {
            "v_ds_max": vds_max,
            "v_max": vds_max,
            "i_d_max": id_max,
            "i_max": id_max,
            "p_max": pmax,
        }
        if r_ds_on > 0.0:
            ratings["r_ds_on"] = r_ds_on
        if "QG" in params_raw and params_raw["QG"] > 0.0:
            ratings["q_g"] = float(params_raw["QG"])
        tags = ["spice", "imported", ctype, "mosfet"]
        if abs(v_th) <= 2.3:
            tags.append("logic-level")
        return PartRecord(
            part_number=name,
            component_type=ctype,
            category="Semiconductors",
            manufacturer=mfg_str,
            package=pkg_str,
            polarity_or_subtype=f"{'P-MOS' if is_pmos else 'N-MOS'} SPICE",
            summary=f"Imported SPICE .model {kind} (VTO={v_th:g} V, KP={kp:g})",
            tags=tuple(tags),
            parameters={
                "v_th": v_th,
                "k_p": kp,
                "lambda_": lam,
                "max_power_w": pmax,
            },
            ratings=ratings,
            source="user",
            source_ref=source_ref,
        )

    raise ValueError(f"Unsupported SPICE .model type {kind_raw!r} on {name!r}.")


def parse_spice_library_text(
    text: str,
    *,
    source_name: str = "",
) -> BulkSpiceImportResult:
    """Parse a multi-entry SPICE `.bjt`/`.mos`/`.dio`/`.lib` library, skipping unsupported models cleanly."""
    lines = _join_spice_continuation_lines(text)
    records: list[PartRecord] = []
    errors: list[str] = []
    skipped = 0
    src_ref = f"SPICE library ({source_name})" if source_name else "SPICE .model"

    for line in lines:
        if not line.lower().startswith(".model"):
            continue
        m = _MODEL_HEAD_RE.match(line)
        if not m:
            skipped += 1
            errors.append(f"Could not parse .model line: {line}")
            continue
        name = m.group(1).strip()
        kind = m.group(2).strip()
        body = (m.group(3) if m.group(3) is not None else m.group(4)) or ""
        try:
            records.append(_extract_model_record(name, kind, body, source_ref=src_ref))
        except ValueError as exc:
            skipped += 1
            errors.append(str(exc))

    return BulkSpiceImportResult(
        records=tuple(records),
        skipped_count=skipped,
        errors=tuple(errors),
        source_path=source_name,
    )


def import_spice_library_file(path: Path | str) -> BulkSpiceImportResult:
    """Read and parse any real-world vendor/LTspice `.bjt`/`.mos`/`.dio`/`.lib`/`.mod` file."""
    src_path = Path(path)
    text = src_path.read_text(encoding="utf-8", errors="replace")
    res = parse_spice_library_text(text, source_name=src_path.name)
    return BulkSpiceImportResult(
        records=res.records,
        skipped_count=res.skipped_count,
        errors=res.errors,
        source_path=str(src_path),
    )


def parse_spice_model_text(text: str) -> list[PartRecord]:
    """Parse one or more SPICE `.model` declarations into `PartRecord` entries."""
    res = parse_spice_library_text(text)
    if not res.records:
        detail = (
            res.errors[0]
            if res.errors
            else "No valid SPICE `.model <Name> <NPN|PNP|D|NMOS|PMOS|VDMOS>(...)` directive found."
        )
        raise ValueError(detail)
    return list(res.records)

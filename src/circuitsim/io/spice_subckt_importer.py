"""Qt-free vendor SPICE ``.SUBCKT`` parser and CustomChip definition builder."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Dict, List, Optional, Sequence, Set, Tuple

from circuitsim.components.custom_chip import ChipPinSpec, CustomChipDefinition
from circuitsim.engine.spice_security import (
    sanitize_spice_identifier,
    validate_spice_subckt_text,
)
from circuitsim.io.spice_import import SpiceImportError, detect_encrypted_spice

_SUBCKT_START_RE = re.compile(
    r"^\s*\.subckt\s+([A-Za-z0-9_.$:\-]+)(.*)$",
    re.IGNORECASE,
)
_ENDS_RE = re.compile(r"^\s*\.ends(?:\s+([A-Za-z0-9_.$:\-]+))?(?:\s*;.*)?$", re.IGNORECASE)
_MODEL_RE = re.compile(r"^\s*\.model\s+([A-Za-z0-9_.$:\-]+)\b", re.IGNORECASE)
_PARAM_RE = re.compile(r"^\s*\.param\b", re.IGNORECASE)
_ENCRYPTION_KEYWORDS = (
    "*encrypted",
    ".prot",
    "$cdnencstart",
    "ltspice encrypted",
    "pspice encrypted",
    "hspice encrypted",
    "begin encrypted",
    "** encrypted",
)

_PIN_HINT_EQ_RE = re.compile(r"(?:^|[\s,;(/])([A-Za-z0-9_]+)\s*[:=]\s*([A-Za-z0-9_+\-/]+)")


class EncryptedSpiceSubcktError(SpiceImportError):
    """Raised when an encrypted proprietary SPICE subcircuit cannot be imported."""


@dataclass
class ParsedSpiceSubckt:
    """Parsed `.SUBCKT` definition extracted from vendor SPICE library text."""

    name: str
    pins: List[str]
    pin_descriptions: Dict[str, str] = field(default_factory=dict)
    body_text: str = ""
    raw_header: str = ""
    source_comments: List[str] = field(default_factory=list)
    params: Dict[str, str] = field(default_factory=dict)
    recommended_package: str = "dip"

    @property
    def pin_count(self) -> int:
        return len(self.pins)


def _strip_inline_comment(line: str) -> str:
    """Strip SPICE `;` or `$` inline comments while preserving quotes."""
    for idx, ch in enumerate(line):
        if ch == ";":
            return line[:idx].rstrip()
        if ch == "$" and (idx == 0 or line[idx - 1].isspace()):
            return line[:idx].rstrip()
    return line.rstrip()


def _detect_encryption(text: str) -> Optional[str]:
    """Return a friendly encryption error message if ``text`` appears encrypted."""
    if detect_encrypted_spice(text):
        return (
            "Encrypted proprietary SPICE models (.PROT / LTspice / PSpice / HSPICE encryption) "
            "cannot be imported or simulated in open-source ngspice. "
            "Please download an unencrypted PSpice/TINA/ngspice .lib or .sub model from the vendor."
        )
    lowered = text.lower()
    for marker in _ENCRYPTION_KEYWORDS:
        if marker in lowered:
            return (
                "Encrypted proprietary SPICE models cannot be imported or simulated in open-source "
                "ngspice. Please obtain an unencrypted .lib or .sub macromodel from the manufacturer."
            )
    return None


def _unfold_preserving_structure(text: str) -> List[str]:
    """Combine `+` continuation lines onto their logical SPICE card lines."""
    raw_lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    logical: List[str] = []
    for raw in raw_lines:
        stripped = raw.strip()
        if stripped.startswith("+") and logical:
            # Find the last non-comment logical line to append continuations.
            target_idx = len(logical) - 1
            while target_idx >= 0 and logical[target_idx].lstrip().startswith("*"):
                target_idx -= 1
            if target_idx >= 0:
                logical[target_idx] = f"{logical[target_idx]} {stripped[1:].strip()}".rstrip()
                continue
        logical.append(raw.rstrip())
    return logical


def _parse_subckt_header(rest: str) -> Tuple[List[str], Dict[str, str]]:
    """Split a `.SUBCKT` argument tail into pin tokens and optional `PARAMS:` mapping."""
    clean = _strip_inline_comment(rest).strip()
    if not clean:
        return [], {}

    tokens = clean.split()
    pins: List[str] = []
    params: Dict[str, str] = {}
    in_params = False

    for tok in tokens:
        upper = tok.upper()
        if upper == "PARAMS:" or upper == "OPTIONAL:":
            in_params = True
            continue
        if upper.startswith("PARAMS:"):
            in_params = True
            tok = tok[7:]
            if not tok:
                continue
        if "=" in tok:
            in_params = True
            k, v = tok.split("=", 1)
            if k.strip():
                params[k.strip()] = v.strip()
            continue
        if in_params:
            continue
        pins.append(tok)

    return pins, params


def _infer_pin_descriptions(pins: Sequence[str], comments: Sequence[str]) -> Dict[str, str]:
    """Infer human-readable pin names from nearby header comments when pins are numeric."""
    descriptions: Dict[str, str] = {p: p for p in pins}
    if not pins or not comments:
        return descriptions

    joined_comments = "\n".join(comments)
    for match in _PIN_HINT_EQ_RE.finditer(joined_comments):
        key, label = match.group(1).strip(), match.group(2).strip()
        if key in descriptions and label:
            descriptions[key] = _sanitize_pin_label(label)

    # Also inspect classic TI / National comment order lines: "* connections: non-inv / inv / V+ / V- / out"
    for line in comments:
        clean = line.lstrip("*").strip()
        if ":" in clean and "connections" in clean.lower():
            tail = clean.split(":", 1)[1]
            parts = [p.strip() for p in re.split(r"[,;/]+", tail) if p.strip()]
            if len(parts) == len(pins):
                for p, label in zip(pins, parts):
                    descriptions[p] = _sanitize_pin_label(label)
                break
    return descriptions


def _sanitize_pin_label(raw: str) -> str:
    label = re.sub(r"\s+", "_", raw.strip())
    if not label:
        return "PIN"
    return label[:12].upper() if len(label) <= 12 else label[:12]


def _extract_referenced_subckts_and_models(
    block_lines: Sequence[str],
    all_subckts: Dict[str, List[str]],
    top_models: Dict[str, List[str]],
    top_params: List[str],
) -> str:
    """Bundle helper `.SUBCKT`, `.MODEL`, and `.PARAM` cards required by a subcircuit."""
    needed_subckts: List[str] = []
    visited: Set[str] = set()
    needed_models: Set[str] = set()

    def scan_lines(lines: Sequence[str]) -> None:
        for line in lines:
            s = line.strip()
            if not s or s.startswith("*"):
                continue
            code = _strip_inline_comment(s)
            toks = code.split()
            if not toks:
                continue
            head = toks[0].lower()
            if head.startswith("x") and len(toks) >= 2:
                # Last token before optional PARAMS: is the subckt name
                sub_tok = toks[-1]
                for idx, t in enumerate(toks):
                    if t.upper() == "PARAMS:" or "=" in t:
                        sub_tok = toks[idx - 1] if idx > 1 else toks[-1]
                        break
                key = sub_tok.lower()
                if key in all_subckts and key not in visited:
                    visited.add(key)
                    needed_subckts.append(key)
                    scan_lines(all_subckts[key])
            for tok in toks[1:]:
                t_key = tok.lower()
                if t_key in top_models:
                    needed_models.add(t_key)

    scan_lines(block_lines)

    out_sections: List[str] = []
    if top_params:
        out_sections.extend(top_params)
    out_sections.extend(block_lines)
    for sub_key in needed_subckts:
        if all_subckts[sub_key] is not block_lines:
            out_sections.extend(all_subckts[sub_key])
    for model_key in sorted(needed_models):
        out_sections.extend(top_models[model_key])

    return "\n".join(out_sections).strip()


def parse_spice_subcircuits(text: str) -> List[ParsedSpiceSubckt]:
    """Parse one or more vendor ``.SUBCKT`` blocks from SPICE library text.

    Raises:
        EncryptedSpiceSubcktError: if the input uses proprietary encryption.
        SpiceImportError: if no valid ``.SUBCKT`` block is found.
    """
    if not text or not text.strip():
        raise SpiceImportError("SPICE subcircuit text is empty.")

    enc_msg = _detect_encryption(text)
    if enc_msg is not None:
        raise EncryptedSpiceSubcktError(enc_msg)

    lines = _unfold_preserving_structure(text)

    raw_blocks: List[Tuple[str, str, List[str], List[str], List[str], Dict[str, str]]] = []
    all_subckts: Dict[str, List[str]] = {}
    top_models: Dict[str, List[str]] = {}
    top_params: List[str] = []

    depth = 0
    current_name = ""
    current_header = ""
    current_pins: List[str] = []
    current_params: Dict[str, str] = {}
    current_lines: List[str] = []
    current_comments: List[str] = []
    recent_comments: List[str] = []

    for line in lines:
        stripped = line.strip()
        if depth == 0:
            if not stripped:
                continue
            if stripped.startswith("*"):
                recent_comments.append(stripped)
                if len(recent_comments) > 12:
                    recent_comments.pop(0)
                continue

            sub_match = _SUBCKT_START_RE.match(stripped)
            if sub_match:
                current_name = sub_match.group(1).strip()
                current_header = stripped
                current_pins, current_params = _parse_subckt_header(sub_match.group(2))
                current_comments = list(recent_comments)
                recent_comments.clear()
                current_lines = [stripped]
                depth = 1
                continue

            model_match = _MODEL_RE.match(stripped)
            if model_match:
                top_models[model_match.group(1).strip().lower()] = [stripped]
                recent_comments.clear()
                continue

            if _PARAM_RE.match(stripped):
                top_params.append(stripped)
                recent_comments.clear()
                continue

            recent_comments.clear()
        else:
            current_lines.append(line.rstrip())
            if _SUBCKT_START_RE.match(stripped):
                depth += 1
            elif _ENDS_RE.match(stripped):
                depth -= 1
                if depth == 0:
                    key = current_name.lower()
                    all_subckts[key] = list(current_lines)
                    raw_blocks.append(
                        (
                            current_name,
                            current_header,
                            current_pins,
                            current_comments,
                            list(current_lines),
                            dict(current_params),
                        )
                    )
                    current_lines = []

    if depth > 0 and current_name:
        # Recover gracefully when a vendor file omits `.ENDS` at EOF.
        current_lines.append(f".ENDS {current_name}")
        key = current_name.lower()
        all_subckts[key] = list(current_lines)
        raw_blocks.append(
            (
                current_name,
                current_header,
                current_pins,
                current_comments,
                list(current_lines),
                dict(current_params),
            )
        )

    if not raw_blocks:
        raise SpiceImportError("No `.SUBCKT <NAME> <pins...>` block was found in the provided SPICE text.")

    parsed: List[ParsedSpiceSubckt] = []
    for name, header, pins, comments, block_lines, params in raw_blocks:
        if not pins:
            continue
        pin_descs = _infer_pin_descriptions(pins, comments)
        bundled_text = _extract_referenced_subckts_and_models(
            block_lines,
            all_subckts=all_subckts,
            top_models=top_models,
            top_params=top_params,
        )
        safe_name = sanitize_spice_identifier(name, fallback="SUBCKT")
        bundled_text = validate_spice_subckt_text(
            bundled_text,
            context=f".SUBCKT {safe_name}",
        )
        pkg = "custom" if len(pins) <= 3 or len(pins) % 2 == 1 else "dip"
        parsed.append(
            ParsedSpiceSubckt(
                name=safe_name,
                pins=list(pins),
                pin_descriptions=pin_descs,
                body_text=bundled_text,
                raw_header=header,
                source_comments=list(comments),
                params=params,
                recommended_package=pkg,
            )
        )

    if not parsed:
        raise SpiceImportError("Found `.SUBCKT` header(s) without any external pins.")
    return parsed


def _default_pin_side_and_order(index: int, total: int, package_style: str) -> Tuple[str, int]:
    """Compute a clean schematic pin side and order index for ``total`` pins."""
    if package_style == "dip":
        left_count = (total + 1) // 2
        if index < left_count:
            return "left", index
        # Right column goes bottom-to-top like standard DIP pin numbering.
        right_idx = total - 1 - index
        return "right", right_idx

    # "custom" / functional layout: put inputs on left, output(s) on right, power/common intelligently
    if total == 3:
        return ("left", 0) if index == 0 else (("top", 0) if index == 1 else ("right", 0))
    left_count = (total + 1) // 2
    if index < left_count:
        return "left", index
    return "right", index - left_count


def subckt_to_custom_chip_definition(
    subckt: ParsedSpiceSubckt,
    *,
    chip_id: Optional[str] = None,
    display_name: Optional[str] = None,
    package_style: Optional[str] = None,
    description: str = "",
    pin_overrides: Optional[Sequence[Tuple[str, str]]] = None,
) -> CustomChipDefinition:
    """Convert a ``ParsedSpiceSubckt`` into a persisted ``CustomChipDefinition``.

    Args:
        subckt: Parsed SPICE subcircuit metadata + body text.
        chip_id: Optional explicit chip identifier; defaults to sanitized ``<name>_spice_<N>pin``.
        display_name: Optional display label shown in palette and schematic.
        package_style: ``"dip"`` or ``"custom"``; defaults to ``subckt.recommended_package``.
        description: Optional summary text for Part Picker / Quick Place search.
        pin_overrides: Optional sequence aligned with ``subckt.pins`` of ``(pin_label, side)``.
    """
    pkg = (package_style or subckt.recommended_package or "dip").strip().lower()
    if pkg not in {"dip", "custom"}:
        pkg = "dip"

    slug = re.sub(r"[^a-z0-9_]+", "_", subckt.name.lower()).strip("_") or "spice_ic"
    resolved_id = (chip_id or f"{slug}_{len(subckt.pins)}pin").strip()
    resolved_name = (display_name or subckt.name).strip()

    pin_specs: List[ChipPinSpec] = []
    side_counters: Dict[str, int] = {"left": 0, "right": 0, "top": 0, "bottom": 0}
    total = len(subckt.pins)
    for idx, spice_pin in enumerate(subckt.pins):
        if pin_overrides is not None and idx < len(pin_overrides):
            raw_label, raw_side = pin_overrides[idx]
            label = raw_label.strip() or spice_pin
            side = raw_side.strip().lower()
            if side not in side_counters:
                side = "left"
            order = side_counters[side]
            side_counters[side] += 1
        else:
            label = subckt.pin_descriptions.get(spice_pin, spice_pin) or spice_pin
            side, order = _default_pin_side_and_order(idx, total, pkg)

        pin_specs.append(
            ChipPinSpec(
                pin_number=idx + 1,
                name=str(label),
                side=side,
                order=int(order),
            )
        )

    summary = description.strip() or (
        f"SPICE .SUBCKT macromodel {subckt.name} ({total} pins: {', '.join(subckt.pins)})"
    )
    return CustomChipDefinition(
        chip_id=resolved_id,
        name=resolved_name,
        description=summary,
        package_style=pkg,
        pins=pin_specs,
        internal_circuit_data={},
        backend="spice_subckt",
        spice_subckt_name=subckt.name,
        spice_subckt_text=subckt.body_text,
        spice_pin_order=list(subckt.pins),
    )


__all__ = [
    "EncryptedSpiceSubcktError",
    "ParsedSpiceSubckt",
    "parse_spice_subcircuits",
    "subckt_to_custom_chip_definition",
]

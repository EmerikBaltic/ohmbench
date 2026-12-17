"""Qt-free Bill of Materials (BOM) generator, CSV, and Markdown formatters."""

from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import math
import re
from typing import Iterable, Sequence

from circuitsim.components.base import Component
from circuitsim.dialogs.value_parser import format_engineering_value

_EXCLUDED_NON_BOM_TYPES: frozenset[str] = frozenset({"ground", "net_label"})
_INSTRUMENT_TYPES: frozenset[str] = frozenset(
    {
        "voltmeter",
        "ammeter",
        "oscilloscope",
        "function_generator",
        "rlc_meter",
        "logic_probe",
    }
)

_DISPLAY_TYPE_NAMES: dict[str, str] = {
    "resistor": "Resistor",
    "capacitor": "Capacitor",
    "inductor": "Inductor",
    "potentiometer": "Potentiometer",
    "dc_voltage": "DC Voltage Source",
    "ac_voltage": "AC Voltage Source",
    "wav_voltage": "WAV Source",
    "dc_current": "DC Current Source",
    "diode": "Diode",
    "zener_diode": "Zener Diode",
    "led": "LED",
    "npn_bjt": "NPN BJT",
    "pnp_bjt": "PNP BJT",
    "nmos": "N-MOSFET",
    "pmos": "P-MOSFET",
    "opamp": "Op-Amp",
    "comparator": "Comparator",
    "ne555": "555 Timer IC",
    "switch": "SPST Switch",
    "push_button": "Push-Button",
    "spdt_switch": "SPDT Switch",
    "spdt_relay": "SPDT Relay",
    "fuse": "Fuse",
    "transformer": "Transformer",
    "center_tap_transformer": "Center-Tap Transformer",
    "lightbulb": "Lightbulb",
    "dc_motor": "DC Motor",
    "buzzer": "Piezo Buzzer",
    "d_flipflop": "D Flip-Flop",
    "jk_flipflop": "JK Flip-Flop",
    "counter_4bit": "4-Bit Counter",
    "seven_seg_display": "7-Segment Display",
    "mcu": "Programmable MCU",
    "voltmeter": "Voltmeter",
    "ammeter": "Ammeter",
    "oscilloscope": "Oscilloscope (DSO)",
    "function_generator": "Function Generator",
    "rlc_meter": "RLC / LCR Meter",
    "logic_probe": "Logic Probe",
}

_NAT_RE = re.compile(r"(\d+)")


def _natural_sort_key(text: str) -> tuple[tuple[int, int | str], ...]:
    parts: list[tuple[int, int | str]] = []
    for tok in _NAT_RE.split(str(text)):
        if not tok:
            continue
        if tok.isdigit():
            parts.append((1, int(tok)))
        else:
            parts.append((0, tok.lower()))
    return tuple(parts)


@dataclass(frozen=True)
class BOMRow:
    """One grouped Bill of Materials line item."""

    quantity: int
    designators: tuple[str, ...]
    component_type: str
    display_type: str
    value_summary: str
    part_number: str


def _format_bom_value(comp: Component) -> str:
    ctype = comp.component_type
    if ctype == "resistor":
        return format_engineering_value(float(getattr(comp, "resistance", 0.0)), "Ω")
    if ctype == "capacitor":
        return format_engineering_value(float(getattr(comp, "capacitance", 0.0)), "F")
    if ctype == "inductor":
        return format_engineering_value(float(getattr(comp, "inductance", 0.0)), "H")
    if ctype == "potentiometer":
        return format_engineering_value(float(getattr(comp, "resistance", 0.0)), "Ω")
    if ctype == "dc_voltage":
        return format_engineering_value(float(getattr(comp, "dc_voltage", 0.0)), "V")
    if ctype == "ac_voltage":
        v = format_engineering_value(float(getattr(comp, "amplitude", 0.0)), "V")
        f = format_engineering_value(float(getattr(comp, "frequency", 0.0)), "Hz")
        return f"{v} @ {f}"
    if ctype == "dc_current":
        return format_engineering_value(float(getattr(comp, "dc_current", 0.0)), "A")
    if ctype == "zener_diode":
        return f"{float(getattr(comp, 'v_z', 5.1)):g} V"
    if ctype == "led":
        cname = str(getattr(comp, "color_name", "") or "").strip()
        vf = float(getattr(comp, "forward_voltage", 2.0))
        return f"{cname} ({vf:g}V)" if cname and cname != "Custom" else f"{vf:g} V"
    if ctype in ("npn_bjt", "pnp_bjt"):
        return f"β={float(getattr(comp, 'beta_f', 100.0)):g}"
    if ctype in ("nmos", "pmos"):
        return f"Vth={float(getattr(comp, 'v_th', 2.0)):g}V"
    if ctype == "opamp":
        return f"A={float(getattr(comp, 'a_ol', 1e5)):.0e}"
    if ctype == "lightbulb":
        return (
            f"{float(getattr(comp, 'rated_power', 0.0)):g}W / "
            f"{float(getattr(comp, 'rated_voltage', 0.0)):g}V"
        )
    if ctype == "push_button":
        return str(getattr(comp, "contact_type", "NO"))
    if hasattr(comp, "display_value"):
        return str(getattr(comp, "display_value"))
    return ""


def _extract_part_number(comp: Component) -> str:
    model = str(getattr(comp, "model_name", "") or "").strip()
    if model:
        return model
    ctype = comp.component_type
    if ctype.startswith("gate_"):
        fam = str(getattr(comp, "family", "5V_CMOS"))
        return f"{ctype.removeprefix('gate_').upper()} ({fam})"
    if ctype == "ne555":
        return "NE555"
    if ctype == "d_flipflop":
        return "74HC74"
    if ctype == "jk_flipflop":
        return "74LS73"
    if ctype == "counter_4bit":
        return "74HC161"
    return "Generic"


def _format_display_type(comp: Component) -> str:
    ctype = comp.component_type
    if ctype.startswith("gate_"):
        return f"{ctype.removeprefix('gate_').upper()} Gate"
    return _DISPLAY_TYPE_NAMES.get(ctype, ctype.replace("_", " ").title())


def generate_bom(
    components: Iterable[Component],
    *,
    include_instruments: bool = False,
) -> list[BOMRow]:
    """Group matching physical components into sorted `BOMRow` entries."""
    grouped: dict[tuple[str, str, str], dict[str, object]] = {}
    for comp in components:
        ctype = comp.component_type
        if ctype in _EXCLUDED_NON_BOM_TYPES:
            continue
        if not include_instruments and ctype in _INSTRUMENT_TYPES:
            continue
        val_sum = _format_bom_value(comp)
        part_num = _extract_part_number(comp)
        key = (ctype, val_sum, part_num)
        bucket = grouped.get(key)
        if bucket is None:
            grouped[key] = {
                "display_type": _format_display_type(comp),
                "designators": [comp.name],
            }
        else:
            designators = bucket["designators"]
            assert isinstance(designators, list)
            designators.append(comp.name)

    rows: list[BOMRow] = []
    for (ctype, val_sum, part_num), bucket in grouped.items():
        designators = tuple(
            sorted(bucket["designators"], key=_natural_sort_key)  # type: ignore[arg-type]
        )
        rows.append(
            BOMRow(
                quantity=len(designators),
                designators=designators,
                component_type=ctype,
                display_type=str(bucket["display_type"]),
                value_summary=val_sum,
                part_number=part_num,
            )
        )
    rows.sort(key=lambda r: _natural_sort_key(r.designators[0]))
    return rows


_CSV_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: object) -> str:
    """Neutralize spreadsheet formula injection while preserving finite numeric values."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    s = str(value)
    if not s:
        return s
    stripped = s.lstrip(" ")
    if stripped and stripped[0] in _CSV_FORMULA_PREFIXES:
        if stripped[0] in ("+", "-") and "_" not in stripped:
            try:
                num = float(stripped)
                if math.isfinite(num):
                    return s
            except ValueError:
                pass
        return f"'{s}"
    return s


def bom_to_csv(rows: Sequence[BOMRow]) -> str:
    """Serialize `BOMRow` items into an RFC 4180 CSV string."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["Qty", "Designators", "Type", "Value / Rating", "Part / Model"])
    for row in rows:
        writer.writerow(
            [
                row.quantity,
                sanitize_csv_cell(", ".join(row.designators)),
                sanitize_csv_cell(row.display_type),
                sanitize_csv_cell(row.value_summary),
                sanitize_csv_cell(row.part_number),
            ]
        )
    return buf.getvalue()


def bom_to_markdown(rows: Sequence[BOMRow]) -> str:
    """Format `BOMRow` items as a clean GitHub-Flavored Markdown table."""
    lines = [
        "| Qty | Designators | Type | Value / Rating | Part / Model |",
        "| ---: | :--- | :--- | :--- | :--- |",
    ]
    for row in rows:
        desig = ", ".join(row.designators).replace("|", "\\|")
        dtype = row.display_type.replace("|", "\\|")
        val = (row.value_summary or "—").replace("|", "\\|")
        part = (row.part_number or "Generic").replace("|", "\\|")
        lines.append(f"| {row.quantity} | {desig} | {dtype} | {val} | {part} |")
    total_qty = sum(r.quantity for r in rows)
    lines.append("")
    lines.append(f"Total: {total_qty} parts across {len(rows)} unique line(s).")
    return "\n".join(lines)

"""Hierarchical Custom Chip definition and placeable component model (no Qt imports)."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
import re
from typing import Any, Sequence

from circuitsim.components.base import Component, ComponentParameter
from circuitsim.components.chip_pin import VALID_CHIP_PIN_SIDES

_CHIP_SLUG_RE = re.compile(r"[^a-z0-9_]+")
VALID_PACKAGE_STYLES: tuple[str, ...] = ("dip", "custom")
WINDOWS_RESERVED_DEVICE_NAMES: frozenset[str] = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)


def slugify_chip_id(text: str) -> str:
    """Convert any human chip name into a safe lowercase identifier."""
    slug = _CHIP_SLUG_RE.sub("_", str(text or "").strip().lower()).strip("_")
    if not slug:
        return "custom_chip"
    stem = slug.split(".", 1)[0]
    if stem in WINDOWS_RESERVED_DEVICE_NAMES:
        return f"chip_{slug}"
    return slug


@dataclass(frozen=True)
class ChipPinSpec:
    """Metadata describing one pin on a `CustomChipDefinition`."""

    pin_number: int
    name: str
    side: str = "left"
    order: int = 0

    def __post_init__(self) -> None:
        pnum = max(1, int(self.pin_number))
        object.__setattr__(self, "pin_number", pnum)
        pname = str(self.name or f"P{pnum}").strip() or f"P{pnum}"
        object.__setattr__(self, "name", pname)
        side_norm = str(self.side or "left").strip().lower()
        if side_norm not in VALID_CHIP_PIN_SIDES:
            side_norm = "left"
        object.__setattr__(self, "side", side_norm)
        object.__setattr__(self, "order", int(self.order))

    def to_dict(self) -> dict[str, Any]:
        return {
            "pin_number": int(self.pin_number),
            "name": self.name,
            "side": self.side,
            "order": int(self.order),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, default_pin: int = 1) -> ChipPinSpec:
        return cls(
            pin_number=int(data.get("pin_number", default_pin)),
            name=str(data.get("name", f"P{default_pin}")),
            side=str(data.get("side", "left")),
            order=int(data.get("order", 0)),
        )


def make_default_dip_pins(pin_count: int) -> tuple[ChipPinSpec, ...]:
    """Generate counter-clockwise standard DIP pin layout for `pin_count` pins."""
    count = max(2, int(pin_count))
    n_left = (count + 1) // 2
    specs: list[ChipPinSpec] = []
    for idx in range(1, n_left + 1):
        specs.append(ChipPinSpec(pin_number=idx, name=f"P{idx}", side="left", order=idx - 1))
    right_count = count - n_left
    for j in range(right_count):
        # DIP pin numbering goes bottom-to-top on the right side; order=0 is top.
        pin_num = count - j
        specs.append(
            ChipPinSpec(pin_number=pin_num, name=f"P{pin_num}", side="right", order=j)
        )
    return tuple(sorted(specs, key=lambda p: p.pin_number))


def _snap_grid_20(val: float) -> float:
    return round(float(val) / 20.0) * 20.0


def compute_chip_edit_pin_positions(
    pins: Sequence[ChipPinSpec],
    package_style: str = "dip",
    x_left: float = -220.0,
    x_right: float = 220.0,
    y_top: float = 0.0,
    y_step: float = 40.0,
) -> dict[int, tuple[float, float, int]]:
    """Compute exact `20 px` grid-snapped `(x, y, rotation_deg)` slots for Chip Edit pins.

    - Left pins: top-to-bottom starting at `(x_left, y_top)`, rotation `180` (dot faces right).
    - Right pins: aligned directly opposite left starting at SAME `y_top`, rotation `0`
      (dot faces left). In `"dip"` mode, right pins are ordered bottom-to-top
      (descending `pin_number` top-to-bottom) matching physical DIP packages.
    - Top & bottom pins (`"custom"`): spaced horizontally (`80 px`) above/below body.
    """
    style = str(package_style or "dip").strip().lower()
    xl = _snap_grid_20(x_left)
    xr = _snap_grid_20(x_right)
    yt = _snap_grid_20(y_top)
    step = max(20.0, _snap_grid_20(y_step))

    by_side: dict[str, list[ChipPinSpec]] = {
        "left": [],
        "right": [],
        "top": [],
        "bottom": [],
    }
    for p in pins:
        s = str(getattr(p, "side", "left") or "left").strip().lower()
        by_side[s if s in by_side else "left"].append(p)

    if style == "dip":
        by_side["left"].sort(key=lambda p: int(p.pin_number))
        by_side["right"].sort(key=lambda p: int(p.pin_number), reverse=True)
    else:
        by_side["left"].sort(key=lambda p: (int(p.order), int(p.pin_number)))
        by_side["right"].sort(key=lambda p: (int(p.order), int(p.pin_number)))
    by_side["top"].sort(key=lambda p: (int(p.order), int(p.pin_number)))
    by_side["bottom"].sort(key=lambda p: (int(p.order), int(p.pin_number)))

    out: dict[int, tuple[float, float, int]] = {}
    for row_idx, p in enumerate(by_side["left"]):
        out[int(p.pin_number)] = (xl, _snap_grid_20(yt + row_idx * step), 180)
    for row_idx, p in enumerate(by_side["right"]):
        out[int(p.pin_number)] = (xr, _snap_grid_20(yt + row_idx * step), 0)

    n_rows = max(len(by_side["left"]), len(by_side["right"]), 1)
    y_bot_pin = yt + (n_rows - 1) * step
    center_x = _snap_grid_20((xl + xr) * 0.5)

    n_top = len(by_side["top"])
    if n_top > 0:
        y_top_row = _snap_grid_20(yt - 60.0)
        for idx, p in enumerate(by_side["top"]):
            gx = _snap_grid_20(center_x + (idx - (n_top - 1) / 2.0) * 80.0)
            out[int(p.pin_number)] = (gx, y_top_row, 270)

    n_bot = len(by_side["bottom"])
    if n_bot > 0:
        y_bot_row = _snap_grid_20(y_bot_pin + 60.0)
        for idx, p in enumerate(by_side["bottom"]):
            gx = _snap_grid_20(center_x + (idx - (n_bot - 1) / 2.0) * 80.0)
            out[int(p.pin_number)] = (gx, y_bot_row, 90)

    return out


@dataclass
class CustomChipDefinition:
    """Reusable schematic subcircuit or SPICE `.SUBCKT` packaged as an N-pin IC."""

    chip_id: str
    name: str
    description: str = ""
    package_style: str = "dip"
    pins: tuple[ChipPinSpec, ...] = ()
    internal_circuit_data: dict[str, Any] = field(default_factory=dict)
    schema_version: int = 1
    is_builtin: bool = False
    backend: str = "ohmbench"  # "ohmbench" | "spice_subckt"
    spice_subckt_name: str = ""
    spice_subckt_text: str = ""
    spice_pin_order: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.chip_id = slugify_chip_id(self.chip_id or self.name)
        self.name = str(self.name or self.chip_id).strip() or self.chip_id
        self.description = str(self.description or "").strip()
        style = str(self.package_style or "dip").strip().lower()
        self.package_style = style if style in VALID_PACKAGE_STYLES else "dip"
        if not self.pins:
            self.pins = make_default_dip_pins(4)
        else:
            self.pins = tuple(self.pins)
        self.internal_circuit_data = copy.deepcopy(dict(self.internal_circuit_data or {}))
        self.schema_version = int(self.schema_version or 1)
        self.is_builtin = bool(self.is_builtin)
        bk = str(self.backend or "ohmbench").strip().lower()
        self.backend = bk if bk in ("ohmbench", "spice_subckt") else "ohmbench"
        self.spice_subckt_name = str(self.spice_subckt_name or "").strip()
        self.spice_subckt_text = str(self.spice_subckt_text or "")
        self.spice_pin_order = [str(p).strip() for p in (self.spice_pin_order or []) if str(p).strip()]

    def sorted_pins(self) -> tuple[ChipPinSpec, ...]:
        """Return pins strictly sorted by ascending integer `pin_number`."""
        return tuple(sorted(self.pins, key=lambda p: int(p.pin_number)))

    @property
    def terminal_names(self) -> tuple[str, ...]:
        """Unique schematic `WireGraph` terminal keys (`str(pin_number)`)."""
        return tuple(str(p.pin_number) for p in self.sorted_pins())

    def pin_by_number(self, pin_number: int | str) -> ChipPinSpec | None:
        target = int(pin_number)
        for p in self.pins:
            if p.pin_number == target:
                return p
        return None

    def to_dict(self, *, include_builtin_flag: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "format": "ohmbench_custom_chip",
            "schema_version": int(self.schema_version),
            "chip_id": self.chip_id,
            "name": self.name,
            "description": self.description,
            "package_style": self.package_style,
            "pins": [p.to_dict() for p in self.sorted_pins()],
            "internal_circuit_data": copy.deepcopy(self.internal_circuit_data),
        }
        if self.backend == "spice_subckt":
            out["backend"] = "spice_subckt"
            out["spice_subckt_name"] = self.spice_subckt_name
            out["spice_subckt_text"] = self.spice_subckt_text
            out["spice_pin_order"] = list(self.spice_pin_order)
        if include_builtin_flag and self.is_builtin:
            out["is_builtin"] = True
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, is_builtin: bool = False) -> CustomChipDefinition:
        raw_pins = data.get("pins") or []
        pins = tuple(
            ChipPinSpec.from_dict(p, default_pin=idx + 1)
            for idx, p in enumerate(raw_pins)
            if isinstance(p, dict)
        )
        name = str(data.get("name", data.get("chip_id", "Custom Chip"))).strip()
        chip_id = str(data.get("chip_id", "")).strip() or slugify_chip_id(name)
        internal_data = data.get("internal_circuit_data")
        if not isinstance(internal_data, dict):
            internal_data = {}
        raw_order = data.get("spice_pin_order") or []
        spice_pin_order = (
            [str(p).strip() for p in raw_order if str(p).strip()]
            if isinstance(raw_order, (list, tuple))
            else []
        )
        return cls(
            chip_id=chip_id,
            name=name,
            description=str(data.get("description", "")),
            package_style=str(data.get("package_style", "dip")),
            pins=pins,
            internal_circuit_data=internal_data,
            schema_version=int(data.get("schema_version", 1) or 1),
            is_builtin=bool(is_builtin or data.get("is_builtin", False)),
            backend=str(data.get("backend", "ohmbench") or "ohmbench"),
            spice_subckt_name=str(data.get("spice_subckt_name", "") or ""),
            spice_subckt_text=str(data.get("spice_subckt_text", "") or ""),
            spice_pin_order=spice_pin_order,
        )


def make_empty_chip_definition(
    name: str = "Custom IC",
    *,
    pin_count: int = 4,
    package_style: str = "dip",
    description: str = "",
) -> CustomChipDefinition:
    """Create a starter `CustomChipDefinition` with default pins and an empty v2 body."""
    pins = make_default_dip_pins(pin_count)
    return CustomChipDefinition(
        chip_id=slugify_chip_id(name),
        name=name,
        description=description,
        package_style=package_style,
        pins=pins,
        internal_circuit_data={
            "format": "circuitsim",
            "schema_version": 2,
            "components": [],
            "junctions": [],
            "wires": [],
        },
    )


class CustomChip(Component):
    """Placeable hierarchical IC backed by a `CustomChipDefinition`."""

    component_type: str = "custom_chip"

    def __init__(
        self,
        name: str,
        definition: CustomChipDefinition | None = None,
        *,
        nodes: tuple[str, ...] | None = None,
    ) -> None:
        defn = (
            copy.deepcopy(definition)
            if definition is not None
            else make_empty_chip_definition("CustomIC", pin_count=4)
        )
        sorted_pins = defn.sorted_pins()
        resolved_nodes = (
            tuple(nodes)
            if nodes is not None and len(nodes) == len(sorted_pins)
            else tuple(f"{name}_pin{p.pin_number}" for p in sorted_pins)
        )
        super().__init__(name=name, nodes=resolved_nodes)
        self.definition: CustomChipDefinition = defn
        self.chip_id: str = defn.chip_id
        self.pin_voltages: dict[str, float] = {}

    @property
    def terminal_names(self) -> tuple[str, ...]:
        """Ordered terminal keys (`str(pin_number)`) aligned 1:1 with `self.nodes`."""
        return self.definition.terminal_names

    @property
    def display_value(self) -> str:
        return self.definition.name

    def apply_definition(self, definition: CustomChipDefinition) -> None:
        """Replace embedded definition while keeping existing nodes sized properly."""
        self.definition = copy.deepcopy(definition)
        self.chip_id = self.definition.chip_id
        pins = self.definition.sorted_pins()
        if len(self.nodes) != len(pins):
            old_nodes = list(self.nodes)
            self.nodes = tuple(
                old_nodes[idx] if idx < len(old_nodes) else f"{self.name}_pin{p.pin_number}"
                for idx, p in enumerate(pins)
            )

    def reset_state(self) -> None:
        """Clear cached live pin voltages on simulation reset."""
        self.pin_voltages.clear()

    def pin_voltage_rows(self) -> list[tuple[int, str, float | None]]:
        """Return `(pin_number, pin_name, voltage_or_none)` rows for inspector display."""
        rows: list[tuple[int, str, float | None]] = []
        for pin in self.definition.sorted_pins():
            key = str(pin.pin_number)
            rows.append((pin.pin_number, pin.name, self.pin_voltages.get(key)))
        return rows

    def get_editable_parameters(self) -> tuple[ComponentParameter, ...]:
        return ()

    def get_parameter_value(self, key: str) -> float:
        raise KeyError(f"Unknown parameter {key!r} on CustomChip.")

    def set_parameter_value(self, key: str, value: float) -> float:
        raise KeyError(f"Unknown parameter {key!r} on CustomChip.")

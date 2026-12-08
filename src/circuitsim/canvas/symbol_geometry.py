"""Pure-Python symbol metadata, grid snapping, and tolerant SVG preparation (no Qt imports).

This module is intentionally free of any PySide6 / Qt dependencies so that
symbol JSON parsing, terminal coordinate transformations, grid snapping, and
SVG validation / theme recolouring can be tested directly with pytest.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

GRID_PITCH_PX: int = 20


def get_resource_path(*parts: str) -> Path:
    """Resolve a bundled resource path cleanly both from source and PyInstaller `sys._MEIPASS`."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(str(getattr(sys, "_MEIPASS")))
        pkg_candidate = base / "circuitsim"
        if (pkg_candidate.joinpath(*parts)).exists() or pkg_candidate.exists():
            return pkg_candidate.joinpath(*parts)
        return base.joinpath(*parts)
    pkg_root = Path(__file__).resolve().parent.parent
    return pkg_root.joinpath(*parts)


# Default path to the built-in IEC symbols directory
DEFAULT_IEC_SYMBOLS_DIR: Path = get_resource_path("resources", "symbols", "iec")


@dataclass(frozen=True)
class TerminalSpec:
    """Specification of a single component terminal in grid units relative to center."""

    name: str
    grid_pos: tuple[float, float]

    @property
    def local_px(self) -> tuple[float, float]:
        """Terminal coordinates in pixels relative to component center `(0, 0)`."""
        return (
            self.grid_pos[0] * GRID_PITCH_PX,
            self.grid_pos[1] * GRID_PITCH_PX,
        )


@dataclass(frozen=True)
class SymbolMetadata:
    """Parsed metadata for a schematic component symbol."""

    component_id: str
    display_name: str
    category: str
    style: str
    grid_size: tuple[int, int]
    terminals: tuple[TerminalSpec, ...]
    label_offset: tuple[float, float] = (0.0, -1.1)
    value_offset: tuple[float, float] = (0.0, 1.1)
    default_svg: str = ""
    states: dict[str, str] = field(default_factory=dict)
    symbol_dir: Path = DEFAULT_IEC_SYMBOLS_DIR

    @property
    def pixel_size(self) -> tuple[int, int]:
        """Expected symbol bounding box `(width_px, height_px)` at 100% scale."""
        return (
            self.grid_size[0] * GRID_PITCH_PX,
            self.grid_size[1] * GRID_PITCH_PX,
        )

    def svg_filename_for_state(self, state: str | None = None) -> str:
        """Return the SVG filename for a given state (e.g. 'open'/'closed'), or default."""
        if state and state in self.states:
            return self.states[state]
        return self.default_svg or f"{self.component_id}.svg"

    def svg_path_for_state(self, state: str | None = None) -> Path:
        """Return the full filesystem path to the SVG file for `state`."""
        return self.symbol_dir / self.svg_filename_for_state(state)

    def terminal_in_svg_viewbox(
        self,
        terminal: TerminalSpec,
        *,
        centered_viewbox: bool = False,
    ) -> tuple[float, float]:
        """Return terminal `(x, y)` in SVG coordinates.

        For `viewBox="0 0 80 40"` (`centered_viewbox=False`), the component center
        is at `(width_px / 2, height_px / 2) = (40, 20)`, so `[-2, 0]` maps to `(0, 20)`
        and `[+2, 0]` maps to `(80, 20)`.
        For `viewBox="-40 -20 80 40"` (`centered_viewbox=True`), the center is `(0, 0)`.
        """
        lx, ly = terminal.local_px
        if centered_viewbox:
            return (lx, ly)
        w_px, h_px = self.pixel_size
        return (w_px / 2.0 + lx, h_px / 2.0 + ly)


def build_custom_macro_metadata(
    macro_name: str,
    pins: tuple[str, ...] | list[str],
    *,
    component_id: str = "custom_macro",
) -> SymbolMetadata:
    """Build dynamic grid metadata & terminal coordinates for a `CustomMacroBlock`."""
    clean_pins = [str(p).strip() for p in pins if str(p).strip()] or ["IN", "OUT"]
    n_pins = len(clean_pins)
    n_left = (n_pins + 1) // 2 if n_pins > 1 else 1
    n_right = n_pins - n_left

    def _side_ys(count: int) -> list[int]:
        if count <= 0:
            return []
        if count == 1:
            return [0]
        if count == 2:
            return [-1, 1]
        start = -(count // 2)
        ys: list[int] = []
        val = start
        while len(ys) < count:
            if count % 2 == 0 and val == 0:
                val += 1
                continue
            ys.append(val)
            val += 1
        return ys

    left_ys = _side_ys(n_left)
    right_ys = _side_ys(n_right)
    specs: list[TerminalSpec] = []
    for idx, pname in enumerate(clean_pins[:n_left]):
        specs.append(TerminalSpec(name=pname, grid_pos=(-3.0, float(left_ys[idx]))))
    for idx, pname in enumerate(clean_pins[n_left:]):
        specs.append(TerminalSpec(name=pname, grid_pos=(3.0, float(right_ys[idx]))))

    max_rows = max(len(left_ys), len(right_ys), 1)
    grid_h = max(4, max_rows * 2)
    if any(abs(t.grid_pos[1]) >= grid_h / 2.0 for t in specs):
        grid_h += 2
    half_h = grid_h / 2.0
    return SymbolMetadata(
        component_id=component_id,
        display_name=macro_name or "Custom Macro",
        category="My Custom Parts",
        style="iec",
        grid_size=(6, grid_h),
        terminals=tuple(specs),
        label_offset=(0.0, -(half_h + 0.5)),
        value_offset=(0.0, half_h + 0.5),
    )


def _chip_side_int_coords(count: int) -> list[int]:
    """Return `count` symmetric, strictly increasing integer grid offsets around 0."""
    if count <= 0:
        return []
    if count == 1:
        return [0]
    if count % 2 == 0:
        half = count // 2
        return [i for i in range(-half, half + 1) if i != 0]
    half = count // 2
    return list(range(-half, half + 1))


def build_custom_chip_metadata(
    defn: object,
    *,
    component_id: str = "custom_chip",
) -> SymbolMetadata:
    """Build grid-snapped `SymbolMetadata` from a `CustomChipDefinition`.

    Guarantees exact integer grid positions (`pos % 20 == 0`) for every pin under
    both `"dip"` (counter-clockwise DIP pin numbering) and `"custom"` 4-sided layouts.
    """
    if hasattr(defn, "sorted_pins"):
        pins = list(defn.sorted_pins())  # type: ignore[attr-defined]
    else:
        pins = list(getattr(defn, "pins", ()))
    if not pins:
        from circuitsim.components.custom_chip import make_default_dip_pins

        pins = list(make_default_dip_pins(4))

    style = str(getattr(defn, "package_style", "dip") or "dip").strip().lower()
    chip_name = str(getattr(defn, "name", "Custom IC") or "Custom IC")

    pos_by_pnum: dict[int, tuple[int, int]] = {}
    max_name_len = max((len(str(getattr(p, "name", ""))) for p in pins), default=2)
    is_spice_chip = str(getattr(defn, "backend", "ohmbench") or "ohmbench").lower() == "spice_subckt"

    def _compute_min_half_w(l_pins: list[object], r_pins: list[object], n_tb_cols: int) -> int:
        l_chars = max(
            (len(f"{int(getattr(p, 'pin_number', 1))}:{str(getattr(p, 'name', ''))[:5]}") for p in l_pins),
            default=0,
        )
        r_chars = max(
            (len(f"{int(getattr(p, 'pin_number', 1))}:{str(getattr(p, 'name', ''))[:5]}") for p in r_pins),
            default=0,
        )
        l_px = (l_chars * 5.8 + 10.0) if l_chars > 0 else 0.0
        r_px = (r_chars * 5.8 + 10.0) if r_chars > 0 else 0.0
        title_px = max(28.0, min(len(chip_name), 16) * 6.8 + 14.0)
        req_w_px = l_px + title_px + r_px + 28.0 + 14.0
        base_half_w = 4 if (max_name_len >= 5 or n_tb_cols >= 2) else 3
        return max(base_half_w, int(math.ceil(req_w_px / 40.0)))

    if style == "dip":
        explicit_left = [p for p in pins if str(getattr(p, "side", "")).lower() == "left"]
        explicit_right = [p for p in pins if str(getattr(p, "side", "")).lower() == "right"]
        if explicit_left and explicit_right and (len(explicit_left) + len(explicit_right) == len(pins)):
            left_pins = sorted(explicit_left, key=lambda p: int(p.pin_number))
            right_pins = sorted(explicit_right, key=lambda p: int(p.pin_number), reverse=True)
        else:
            n_total = len(pins)
            n_left = (n_total + 1) // 2 if n_total > 1 else 1
            left_pins = pins[:n_left]
            right_pins = list(reversed(pins[n_left:]))  # Bottom-to-top for DIP numbering
        left_ys = _chip_side_int_coords(len(left_pins))
        right_ys = _chip_side_int_coords(len(right_pins))
        max_abs_y = max(
            [abs(y) for y in (*left_ys, *right_ys)] or [1]
        )
        half_w = _compute_min_half_w(left_pins, right_pins, 0)
        half_h = max(3 if is_spice_chip else 2, max_abs_y + 1)
        for p, gy in zip(left_pins, left_ys):
            pos_by_pnum[int(p.pin_number)] = (-half_w, gy)
        for p, gy in zip(right_pins, right_ys):
            pos_by_pnum[int(p.pin_number)] = (half_w, gy)
    else:
        by_side: dict[str, list[object]] = {"left": [], "right": [], "top": [], "bottom": []}
        for p in pins:
            side = str(getattr(p, "side", "left") or "left").lower()
            by_side.setdefault(side if side in by_side else "left", []).append(p)
        for side_list in by_side.values():
            side_list.sort(key=lambda p: (int(getattr(p, "order", 0)), int(getattr(p, "pin_number", 1))))

        max_lr = max(len(by_side["left"]), len(by_side["right"]), 1)
        max_tb = max(len(by_side["top"]), len(by_side["bottom"]), 0)
        left_ys = _chip_side_int_coords(len(by_side["left"]))
        right_ys = _chip_side_int_coords(len(by_side["right"]))
        top_xs = _chip_side_int_coords(len(by_side["top"]))
        bot_xs = _chip_side_int_coords(len(by_side["bottom"]))

        min_half_w = _compute_min_half_w(by_side["left"], by_side["right"], max_tb)
        half_w = max(min_half_w, *(abs(x) + 1 for x in (*top_xs, *bot_xs))) if (top_xs or bot_xs) else min_half_w
        min_half_h = 3 if (is_spice_chip and (top_xs or bot_xs)) or (top_xs and bot_xs) else 2
        half_h = max(min_half_h, *(abs(y) + 1 for y in (*left_ys, *right_ys))) if (left_ys or right_ys) else max(min_half_h, max_lr)

        for p, gy in zip(by_side["left"], left_ys):
            pos_by_pnum[int(p.pin_number)] = (-half_w, gy)  # type: ignore[attr-defined]
        for p, gy in zip(by_side["right"], right_ys):
            pos_by_pnum[int(p.pin_number)] = (half_w, gy)  # type: ignore[attr-defined]
        for p, gx in zip(by_side["top"], top_xs):
            pos_by_pnum[int(p.pin_number)] = (gx, -half_h)  # type: ignore[attr-defined]
        for p, gx in zip(by_side["bottom"], bot_xs):
            pos_by_pnum[int(p.pin_number)] = (gx, half_h)  # type: ignore[attr-defined]

    specs = tuple(
        TerminalSpec(
            name=str(p.pin_number),
            grid_pos=(
                float(pos_by_pnum[int(p.pin_number)][0]),
                float(pos_by_pnum[int(p.pin_number)][1]),
            ),
        )
        for p in pins
    )
    return SymbolMetadata(
        component_id=component_id,
        display_name=chip_name,
        category="Custom Chips",
        style="iec",
        grid_size=(half_w * 2, half_h * 2),
        terminals=specs,
        label_offset=(0.0, -(float(half_h) + 0.65)),
        value_offset=(0.0, float(half_h) + 0.65),
    )


@dataclass(frozen=True)
class PreparedSvg:
    """Result of validating, cleaning, and recolouring an SVG file for a theme."""

    svg_bytes: bytes | None
    viewbox: tuple[float, float, float, float] | None = None
    warning: str | None = None

    @property
    def is_valid(self) -> bool:
        return self.svg_bytes is not None and self.warning is None


def snap_to_grid(
    x_px: float,
    y_px: float,
    grid_px: int = GRID_PITCH_PX,
) -> tuple[float, float]:
    """Snap a pixel coordinate `(x_px, y_px)` to the nearest grid intersection."""
    if grid_px <= 0:
        raise ValueError("grid_px must be > 0.")
    sx = round(x_px / grid_px) * float(grid_px)
    sy = round(y_px / grid_px) * float(grid_px)
    # Normalize -0.0 to +0.0
    return (0.0 if sx == 0.0 else sx, 0.0 if sy == 0.0 else sy)


def px_to_grid(
    x_px: float,
    y_px: float,
    grid_px: int = GRID_PITCH_PX,
) -> tuple[float, float]:
    """Convert pixel coordinates to grid units."""
    if grid_px <= 0:
        raise ValueError("grid_px must be > 0.")
    return (x_px / float(grid_px), y_px / float(grid_px))


def grid_to_px(
    gx: float,
    gy: float,
    grid_px: int = GRID_PITCH_PX,
) -> tuple[float, float]:
    """Convert grid units to pixel coordinates."""
    if grid_px <= 0:
        raise ValueError("grid_px must be > 0.")
    return (gx * float(grid_px), gy * float(grid_px))


def transform_terminal_position(
    local_grid_pos: tuple[float, float],
    center_px: tuple[float, float],
    *,
    rotation_deg: int = 0,
    flipped_h: bool = False,
    grid_px: int = GRID_PITCH_PX,
) -> tuple[float, float]:
    """Compute scene pixel coordinates of a terminal after rotation and horizontal flip.

    Order of local transforms (matching `ComponentItem` transform order):
        1. Clockwise rotation in screen coordinates (`+90°` maps `(x, y) -> (-y, x)`).
        2. Horizontal mirror (`rx = -rx` if `flipped_h` is True).
        3. Translation by `center_px`.
    """
    lx = local_grid_pos[0] * float(grid_px)
    ly = local_grid_pos[1] * float(grid_px)

    angle_rad = math.radians(rotation_deg % 360)
    cos_a = round(math.cos(angle_rad), 12)
    sin_a = round(math.sin(angle_rad), 12)

    rx = lx * cos_a - ly * sin_a
    ry = lx * sin_a + ly * cos_a

    if flipped_h:
        rx = -rx

    tx = center_px[0] + rx
    ty = center_px[1] + ry
    return snap_to_grid(tx, ty, grid_px=grid_px)


def polarity_mark_positions(
    part_type: str,
    rotation_deg: int = 0,
    flipped_h: bool = False,
    center_px: tuple[float, float] = (0.0, 0.0),
) -> dict[str, tuple[float, float]]:
    """Compute exact pixel positions of symbol polarity marks (+, -, arrows) in upright coordinates.

    Uses the exact same transformed terminal positions as the netlist extraction engine
    (`transform_terminal_position`), ensuring visual drawing and electrical connectivity
    share a single unified source of geometric truth without Qt imports.
    """
    if part_type not in ("dc_voltage", "dc_current", "voltmeter", "ammeter"):
        return {}

    # Terminal coordinates from the unified transform function
    pos_t = transform_terminal_position(
        (-2.0, 0.0), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h
    )
    neg_t = transform_terminal_position(
        (2.0, 0.0), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h
    )

    # Direction vector from center towards positive terminal
    dx = pos_t[0] - center_px[0]
    dy = pos_t[1] - center_px[1]
    ux = dx / 40.0
    uy = dy / 40.0
    # Perpendicular unit vector (rotated 90 deg CCW)
    perp_x = -uy
    perp_y = ux

    marks: dict[str, tuple[float, float]] = {
        "pos_terminal": pos_t,
        "neg_terminal": neg_t,
    }

    if part_type == "dc_voltage":
        marks["plus"] = (
            round(center_px[0] + 7.0 * ux, 3),
            round(center_px[1] + 7.0 * uy, 3),
        )
        marks["minus"] = (
            round(center_px[0] - 7.0 * ux, 3),
            round(center_px[1] - 7.0 * uy, 3),
        )
    elif part_type == "dc_current":
        marks["arrow_tip"] = (
            round(center_px[0] + 9.0 * ux, 3),
            round(center_px[1] + 9.0 * uy, 3),
        )
        marks["arrow_tail"] = (
            round(center_px[0] - 9.0 * ux, 3),
            round(center_px[1] - 9.0 * uy, 3),
        )
        marks["plus"] = marks["arrow_tip"]
    elif part_type in ("voltmeter", "ammeter"):
        marks["plus"] = (
            round(center_px[0] + 22.0 * ux + 7.0 * perp_x, 3),
            round(center_px[1] + 22.0 * uy + 7.0 * perp_y, 3),
        )

    return marks


def led_marks(
    rotation_deg: int = 0,
    flipped_h: bool = False,
    center_px: tuple[float, float] = (0.0, 0.0),
) -> dict[str, tuple[float, float]]:
    """Compute exact pixel positions of LED features (flat, cathode bar, A and K tags).

    Uses the exact same transformed terminal positions as the netlist extraction engine
    (`transform_terminal_position`), ensuring visual drawing and electrical connectivity
    share a single unified source of geometric truth without Qt imports.

    Returns:
        dict with:
            - 'anode_terminal': (x, y)
            - 'cathode_terminal': (x, y)
            - 'bar': (x, y) - midpoint of cathode bar
            - 'flat': (x, y) - centroid / midpoint of cathode flat edge
            - 'anode_tag': (x, y) - position for upright 'A' tag
            - 'cathode_tag': (x, y) - position for upright 'K' tag
    """
    anode_t = transform_terminal_position(
        (-2.0, 0.0), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h
    )
    cathode_t = transform_terminal_position(
        (2.0, 0.0), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h
    )

    dx = cathode_t[0] - center_px[0]
    dy = cathode_t[1] - center_px[1]
    ux = dx / 40.0
    uy = dy / 40.0

    # Perpendicular unit vector (rotated 90 deg CCW in screen coordinates: px = uy, py = -ux)
    px = uy
    py = -ux

    bar_pos = (
        round(center_px[0] + 8.0 * ux, 3),
        round(center_px[1] + 8.0 * uy, 3),
    )

    flat_pos = (
        round(center_px[0] + 14.0 * ux, 3),
        round(center_px[1] + 14.0 * uy, 3),
    )

    cathode_tag_pos = (
        round(center_px[0] + 28.0 * ux + 8.0 * px, 3),
        round(center_px[1] + 28.0 * uy + 8.0 * py, 3),
    )

    anode_tag_pos = (
        round(center_px[0] - 28.0 * ux + 8.0 * px, 3),
        round(center_px[1] - 28.0 * uy + 8.0 * py, 3),
    )

    return {
        "anode_terminal": anode_t,
        "cathode_terminal": cathode_t,
        "anode": anode_t,
        "cathode": cathode_t,
        "bar": bar_pos,
        "flat": flat_pos,
        "anode_tag": anode_tag_pos,
        "cathode_tag": cathode_tag_pos,
        "tag_a": anode_tag_pos,
        "tag_k": cathode_tag_pos,
    }


def logic_gate_marks(
    component_id: str,
    center_px: tuple[float, float],
    *,
    rotation_deg: int = 0,
    flipped_h: bool = False,
    grid_px: int = GRID_PITCH_PX,
) -> dict[str, object]:
    """Compute scene pixel coordinates for logic gate terminals, body center, and pin tags.

    Uses the same local transform order as `ComponentItem` (CW rotation by
    `rotation_deg`, horizontal mirror when `flipped_h` is True, then translation
    by `center_px`).
    """
    scale = float(grid_px) / float(GRID_PITCH_PX)
    angle_rad = math.radians(rotation_deg % 360)
    cos_a = round(math.cos(angle_rad), 12)
    sin_a = round(math.sin(angle_rad), 12)

    def _transform_px(lx: float, ly: float) -> tuple[float, float]:
        rx = lx * cos_a - ly * sin_a
        ry = lx * sin_a + ly * cos_a
        if flipped_h:
            rx = -rx
        return (round(center_px[0] + rx, 3), round(center_px[1] + ry, 3))

    inverting = component_id in {"gate_not", "gate_nand", "gate_nor", "gate_xnor"}
    body_cx_local = (-2.0 if inverting else 0.0) * scale

    if component_id == "gate_not":
        terminal_specs: tuple[tuple[str, tuple[float, float], tuple[float, float]], ...] = (
            ("in", (-2.0, 0.0), (-29.0 * scale, -9.0 * scale)),
            ("out", (2.0, 0.0), (30.0 * scale, -9.0 * scale)),
        )
    else:
        terminal_specs = (
            ("a", (-2.0, -1.0), (-29.0 * scale, -29.0 * scale)),
            ("b", (-2.0, 1.0), (-29.0 * scale, 11.0 * scale)),
            ("out", (2.0, 0.0), (30.0 * scale, -9.0 * scale)),
        )

    terminals: list[tuple[str, tuple[float, float]]] = []
    pin_tags: list[tuple[str, tuple[float, float]]] = []
    for name, grid_pos, tag_local_px in terminal_specs:
        terminals.append(
            (
                name,
                transform_terminal_position(
                    grid_pos,
                    center_px,
                    rotation_deg=rotation_deg,
                    flipped_h=flipped_h,
                    grid_px=grid_px,
                ),
            )
        )
        pin_tags.append((name, _transform_px(tag_local_px[0], tag_local_px[1])))

    return {
        "terminals": terminals,
        "body_center": _transform_px(body_cx_local, 0.0),
        "pin_tags": pin_tags,
    }


def parse_symbol_metadata_dict(
    data: dict[str, object],
    *,
    symbol_dir: Path = DEFAULT_IEC_SYMBOLS_DIR,
) -> SymbolMetadata:
    """Validate and convert a JSON dictionary into a `SymbolMetadata` instance."""
    comp_id = str(data.get("id", "")).strip()
    if not comp_id:
        raise ValueError("Symbol metadata JSON is missing non-empty 'id'.")

    raw_size = data.get("grid_size")
    if (
        not isinstance(raw_size, list)
        or len(raw_size) != 2
        or int(raw_size[0]) <= 0
        or int(raw_size[1]) <= 0
    ):
        raise ValueError(
            f"Symbol {comp_id!r}: 'grid_size' must be [width, height] with positive integers."
        )
    grid_size = (int(raw_size[0]), int(raw_size[1]))

    raw_terminals = data.get("terminals")
    if not isinstance(raw_terminals, list) or not raw_terminals:
        raise ValueError(f"Symbol {comp_id!r}: 'terminals' must be a non-empty list.")

    terminals: list[TerminalSpec] = []
    for t_entry in raw_terminals:
        if not isinstance(t_entry, dict):
            raise ValueError(f"Symbol {comp_id!r}: terminal entry must be an object.")
        t_name = str(t_entry.get("name", "")).strip()
        t_pos = t_entry.get("grid_pos")
        if (
            not t_name
            or not isinstance(t_pos, list)
            or len(t_pos) != 2
        ):
            raise ValueError(
                f"Symbol {comp_id!r}: each terminal needs 'name' and 'grid_pos': [gx, gy]."
            )
        terminals.append(
            TerminalSpec(name=t_name, grid_pos=(float(t_pos[0]), float(t_pos[1])))
        )

    raw_lbl = data.get("label_offset", [0.0, -1.1])
    raw_val = data.get("value_offset", [0.0, 1.1])
    label_offset = (
        (float(raw_lbl[0]), float(raw_lbl[1]))
        if isinstance(raw_lbl, list) and len(raw_lbl) == 2
        else (0.0, -1.1)
    )
    value_offset = (
        (float(raw_val[0]), float(raw_val[1]))
        if isinstance(raw_val, list) and len(raw_val) == 2
        else (0.0, 1.1)
    )

    display_name = str(data.get("display_name", comp_id.replace("_", " ").title()))
    category = str(data.get("category", "Misc"))
    style = str(data.get("style", "iec"))
    default_svg = str(data.get("default_svg", f"{comp_id}.svg"))

    raw_states = data.get("states", {})
    states: dict[str, str] = {}
    if isinstance(raw_states, dict):
        for k, v in raw_states.items():
            states[str(k)] = str(v)

    return SymbolMetadata(
        component_id=comp_id,
        display_name=display_name,
        category=category,
        style=style,
        grid_size=grid_size,
        terminals=tuple(terminals),
        label_offset=label_offset,
        value_offset=value_offset,
        default_svg=default_svg,
        states=states,
        symbol_dir=symbol_dir,
    )


def load_symbol_metadata(json_path: Path) -> SymbolMetadata:
    """Load and validate a single `.json` symbol metadata file."""
    raw_text = json_path.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    if not isinstance(data, dict):
        raise ValueError(f"Symbol metadata file {json_path} must contain a JSON object.")
    return parse_symbol_metadata_dict(data, symbol_dir=json_path.parent)


CORE_MILESTONE2_IEC_SYMBOLS: frozenset[str] = frozenset({
    "resistor",
    "capacitor",
    "inductor",
    "dc_voltage",
    "ac_voltage",
    "dc_current",
    "ground",
    "switch",
    "lightbulb",
    "voltmeter",
    "ammeter",
})


def load_all_iec_metadata(
    symbols_dir: Path = DEFAULT_IEC_SYMBOLS_DIR,
    *,
    include_extensions: bool = False,
) -> dict[str, SymbolMetadata]:
    """Load all `.json` symbol metadata files from `symbols_dir` keyed by component id."""
    catalog: dict[str, SymbolMetadata] = {}
    if not symbols_dir.exists():
        return catalog
    for json_path in sorted(symbols_dir.glob("*.json")):
        meta = load_symbol_metadata(json_path)
        if not include_extensions and meta.component_id not in CORE_MILESTONE2_IEC_SYMBOLS:
            continue
        catalog[meta.component_id] = meta
    return catalog


def _local_tag_name(tag: str) -> str:
    """Strip XML namespace URI `{http://...}tag` down to `tag`."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _parse_numeric_length(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = raw.strip().removesuffix("px").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _is_background_rect(
    elem: ET.Element,
    min_x: float,
    min_y: float,
    exp_w: float,
    exp_h: float,
) -> bool:
    """Return True if `elem` is a full-canvas background rectangle exported by an editor."""
    if _local_tag_name(elem.tag).lower() != "rect":
        return False

    elem_id = (elem.attrib.get("id") or "").lower()
    if any(
        elem_id.startswith(prefix)
        for prefix in ("bg", "background", "artboard", "canvas", "frame")
    ):
        return True

    w = _parse_numeric_length(elem.attrib.get("width"))
    h = _parse_numeric_length(elem.attrib.get("height"))
    if w is None or h is None:
        return False

    if not (math.isclose(w, exp_w, abs_tol=0.5) and math.isclose(h, exp_h, abs_tol=0.5)):
        return False

    x = _parse_numeric_length(elem.attrib.get("x")) or 0.0
    y = _parse_numeric_length(elem.attrib.get("y")) or 0.0
    if not (
        math.isclose(x, min_x, abs_tol=0.5) and math.isclose(y, min_y, abs_tol=0.5)
    ):
        return False

    # A full-artboard rect covering the entire viewBox (80x40 or 40x40) is a background
    # rectangle (IEC component bodies are much smaller than the full terminal-to-terminal span).
    return True


_BLACK_COLOR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"#000000\b", re.IGNORECASE),
    re.compile(r"#000\b(?![0-9a-fA-F])", re.IGNORECASE),
    re.compile(r"\bcurrentColor\b", re.IGNORECASE),
    re.compile(r"\brgb\(\s*0\s*,\s*0\s*,\s*0\s*\)", re.IGNORECASE),
    re.compile(r'(?<=[":\s])black(?=["\s;]|$)', re.IGNORECASE),
)


def prepare_svg_for_theme(
    svg_source: str | Path,
    metadata: SymbolMetadata,
    *,
    stroke_color: str = "#E6EDF3",
    flat_color: str | None = None,
) -> PreparedSvg:
    """Validate, sanitize, and recolour an SVG for the active theme.

    Rules enforced:
        1. Tolerant XML parsing: ignores Inkscape/Sodipodi/Figma `<metadata>` and
           `<namedview>` elements and removes any full-canvas background `<rect>`.
        2. Validates `viewBox` (or `width`/`height` if `viewBox` is omitted) against
           `metadata.pixel_size` (`80x40` for 4x2 components, `40x40` for 2x2 ground).
           Supports both `viewBox="0 0 W H"` and centered `viewBox="-W/2 -H/2 W H"`.
        3. Recolours `#000000`, `#000`, `black`, `rgb(0,0,0)`, and `currentColor`
           to `stroke_color`.
        4. Never raises on malformed XML or mismatched dimensions; returns a
           `PreparedSvg` with `svg_bytes=None` and a descriptive `warning` string.
    """
    source_label = str(svg_source)
    if isinstance(svg_source, Path):
        if not svg_source.exists():
            return PreparedSvg(
                svg_bytes=None,
                warning=f"SVG file does not exist: {svg_source.name}",
            )
        try:
            raw_xml = svg_source.read_text(encoding="utf-8")
        except OSError as exc:
            return PreparedSvg(
                svg_bytes=None,
                warning=f"Could not read SVG file {svg_source.name}: {exc}",
            )
    else:
        raw_xml = str(svg_source)

    if not raw_xml.strip():
        return PreparedSvg(
            svg_bytes=None,
            warning=f"SVG source for {metadata.component_id!r} is empty.",
        )

    try:
        root = ET.fromstring(raw_xml)
    except ET.ParseError as exc:
        return PreparedSvg(
            svg_bytes=None,
            warning=f"Invalid XML in SVG for {metadata.component_id!r} ({source_label}): {exc}",
        )

    if _local_tag_name(root.tag).lower() != "svg":
        return PreparedSvg(
            svg_bytes=None,
            warning=f"Root element in {source_label} is <{_local_tag_name(root.tag)}>, expected <svg>.",
        )

    exp_w, exp_h = metadata.pixel_size
    vb_raw = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    if vb_raw:
        parts = [p for p in re.split(r"[\s,]+", vb_raw.strip()) if p]
        if len(parts) != 4:
            return PreparedSvg(
                svg_bytes=None,
                warning=f"Invalid viewBox={vb_raw!r} in {source_label}; expected 4 numbers.",
            )
        try:
            min_x, min_y, vb_w, vb_h = (float(p) for p in parts)
        except ValueError:
            return PreparedSvg(
                svg_bytes=None,
                warning=f"Non-numeric viewBox={vb_raw!r} in {source_label}.",
            )
    else:
        w_val = _parse_numeric_length(root.attrib.get("width"))
        h_val = _parse_numeric_length(root.attrib.get("height"))
        if w_val is None or h_val is None:
            return PreparedSvg(
                svg_bytes=None,
                warning=(
                    f"SVG for {metadata.component_id!r} is missing both viewBox and "
                    "width/height attributes."
                ),
            )
        min_x, min_y, vb_w, vb_h = 0.0, 0.0, w_val, h_val
        root.attrib["viewBox"] = f"0 0 {int(exp_w)} {int(exp_h)}"

    # Verify dimensions match metadata.pixel_size
    if not (
        math.isclose(vb_w, exp_w, abs_tol=0.5)
        and math.isclose(vb_h, exp_h, abs_tol=0.5)
    ):
        return PreparedSvg(
            svg_bytes=None,
            warning=(
                f"SVG viewBox size ({vb_w:g}x{vb_h:g}) for {metadata.component_id!r} "
                f"does not match JSON grid_size {metadata.grid_size} "
                f"({exp_w}x{exp_h} px)."
            ),
        )

    # Verify origin is either top-left (0, 0) or centered (-W/2, -H/2)
    is_top_left = math.isclose(min_x, 0.0, abs_tol=0.5) and math.isclose(
        min_y, 0.0, abs_tol=0.5
    )
    is_centered = math.isclose(min_x, -exp_w / 2.0, abs_tol=0.5) and math.isclose(
        min_y, -exp_h / 2.0, abs_tol=0.5
    )
    if not (is_top_left or is_centered):
        return PreparedSvg(
            svg_bytes=None,
            warning=(
                f"SVG viewBox origin ({min_x:g}, {min_y:g}) for {metadata.component_id!r} "
                f"must be (0, 0) or ({-exp_w / 2:g}, {-exp_h / 2:g})."
            ),
        )

    # Strip editor metadata tags and full-canvas background rectangles recursively
    def clean_children(parent: ET.Element) -> None:
        to_remove: list[ET.Element] = []
        for child in list(parent):
            local = _local_tag_name(child.tag).lower()
            if local in ("metadata", "namedview", "title", "desc"):
                to_remove.append(child)
            elif _is_background_rect(child, min_x, min_y, exp_w, exp_h):
                to_remove.append(child)
            else:
                clean_children(child)
        for child in to_remove:
            parent.remove(child)

    clean_children(root)

    serialized = ET.tostring(root, encoding="unicode")
    recoloured = serialized
    for pattern in _BLACK_COLOR_PATTERNS:
        recoloured = pattern.sub(stroke_color, recoloured)

    if flat_color:
        recoloured = re.sub(
            r'(<[^>]*id=["\']cathode_flat["\'][^>]*stroke=["\'])[^"\']*(["\'])',
            r'\g<1>' + flat_color + r'\2',
            recoloured,
        )
        recoloured = re.sub(
            r'(<[^>]*stroke=["\'])[^"\']*(["\'][^>]*id=["\']cathode_flat["\'])',
            r'\g<1>' + flat_color + r'\2',
            recoloured,
        )

    return PreparedSvg(
        svg_bytes=recoloured.encode("utf-8"),
        viewbox=(min_x, min_y, vb_w, vb_h),
        warning=None,
    )


def passive_pin_markers(
    center_px: tuple[float, float] = (0.0, 0.0),
    *,
    rotation_deg: int = 0,
    flipped_h: bool = False,
    grid_px: int = GRID_PITCH_PX,
) -> dict[str, tuple[float, float]]:
    """Return Pin 0 / Pin 1 and positive-current arrow endpoints via the shared transform.

    Positive passive-sign branch current `I(X)` enters Pin 0 (`node_a`) and exits Pin 1 (`node_b`).
    """
    return {
        "pin0_pos": transform_terminal_position(
            (-2.0, 0.0), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h, grid_px=grid_px
        ),
        "pin1_pos": transform_terminal_position(
            (2.0, 0.0), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h, grid_px=grid_px
        ),
        "pin0_tick": transform_terminal_position(
            (-1.3, -0.35), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h, grid_px=grid_px
        ),
        "pin1_tick": transform_terminal_position(
            (1.3, -0.35), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h, grid_px=grid_px
        ),
        "cur_tail": transform_terminal_position(
            (-0.6, -0.65), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h, grid_px=grid_px
        ),
        "cur_tip": transform_terminal_position(
            (0.6, -0.65), center_px, rotation_deg=rotation_deg, flipped_h=flipped_h, grid_px=grid_px
        ),
    }

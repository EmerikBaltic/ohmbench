"""Qt-free recursive subcircuit flattening for hierarchical `CustomChip` simulation."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from circuitsim.components.base import Component
from circuitsim.components.chip_pin import ChipPin
from circuitsim.components.custom_chip import CustomChip, CustomChipDefinition
from circuitsim.components.custom_macro import CustomMacroBlock
from circuitsim.components.ground import Ground
from circuitsim.components.resistor import Resistor
from circuitsim.engine.errors import SubcircuitCycleError

DEFAULT_MAX_SUBCIRCUIT_DEPTH: int = 8


@dataclass(frozen=True)
class FlattenedCircuitResult:
    """Flattened flat list of leaf physics components ready for MNA stamping."""

    components: tuple[Component, ...] = ()
    subcircuit_count: int = 0
    max_depth_reached: int = 0


def _resolve_chip_definition(
    chip: CustomChip,
    *,
    chip_library: Any = None,
    embedded_chips: Mapping[str, CustomChipDefinition] | None = None,
) -> CustomChipDefinition:
    defn = chip.definition
    if getattr(defn, "backend", "ohmbench") == "spice_subckt" and getattr(defn, "spice_subckt_text", "").strip():
        return defn
    comps_raw = defn.internal_circuit_data.get("components")
    if isinstance(comps_raw, list) and len(comps_raw) > 0:
        return defn
    if embedded_chips and chip.chip_id in embedded_chips:
        return embedded_chips[chip.chip_id]
    if chip_library is not None and hasattr(chip_library, "get_chip"):
        found = chip_library.get_chip(chip.chip_id)
        if isinstance(found, CustomChipDefinition):
            return found
    return defn


def _build_internal_netlist_components(
    defn: CustomChipDefinition,
    *,
    chip_library: Any = None,
) -> list[Component]:
    """Build concrete electrical components & assigned internal nets from `defn`."""
    data = defn.internal_circuit_data
    if not isinstance(data, dict) or not data.get("components"):
        return []
    from circuitsim.wiring.serializer import dict_to_document_v2

    doc = dict_to_document_v2(data, chip_library=chip_library)
    # Build WireGraph netlist on inner document without mutating `defn`.
    nl = doc.build_circuit()
    return list(nl.circuit.components)


def _expand_custom_chip(
    chip: CustomChip,
    *,
    parent_prefix: str,
    expansion_stack: tuple[str, ...],
    max_depth: int,
    chip_library: Any = None,
    embedded_chips: Mapping[str, CustomChipDefinition] | None = None,
    preserve_spice_subckts: bool = True,
) -> tuple[list[Component], int, int]:
    """Recursively flatten one `CustomChip` into leaf `Component`s."""
    if chip.chip_id in expansion_stack:
        raise SubcircuitCycleError(expansion_stack + (chip.chip_id,))
    if len(expansion_stack) >= max_depth:
        raise SubcircuitCycleError(
            expansion_stack + (chip.chip_id,),
            f"Custom chip nesting depth exceeded limit ({max_depth}) at '{chip.name}' ({chip.chip_id}).",
        )

    defn = _resolve_chip_definition(
        chip, chip_library=chip_library, embedded_chips=embedded_chips
    )
    prefix = f"{parent_prefix}::{chip.name}" if parent_prefix else chip.name
    next_stack = expansion_stack + (chip.chip_id,)
    depth_here = len(next_stack)

    if preserve_spice_subckts and getattr(defn, "backend", "ohmbench") == "spice_subckt":
        cloned_chip = copy.deepcopy(chip)
        cloned_chip.definition = copy.deepcopy(defn)
        return ([cloned_chip], 1, depth_here)

    inner_components = _build_internal_netlist_components(
        defn, chip_library=chip_library
    )
    if not inner_components:
        return ([], 1, depth_here)

    pin_to_outer: dict[int, str] = {}
    for term_name, outer_node in zip(chip.terminal_names, chip.nodes):
        try:
            pin_to_outer[int(term_name)] = outer_node
        except ValueError:
            continue

    # Map each internal net attached to ChipPin(s) -> connected outer node(s).
    internal_net_outers: dict[str, list[str]] = {}
    for comp in inner_components:
        if isinstance(comp, ChipPin):
            outer_n = pin_to_outer.get(int(comp.pin_number))
            if outer_n:
                bucket = internal_net_outers.setdefault(comp.node, [])
                if outer_n not in bucket:
                    bucket.append(outer_n)

    node_map: dict[str, str] = {"0": "0"}
    pass_through_jumpers: list[Component] = []
    jumper_idx = 0

    for internal_node, outers in sorted(internal_net_outers.items()):
        if internal_node == "0":
            primary = "0"
            for onode in outers:
                if onode != "0":
                    jumper_idx += 1
                    pass_through_jumpers.append(
                        Resistor(
                            f"{prefix}::__thru_{jumper_idx}",
                            "0",
                            onode,
                            resistance=1e-4,
                        )
                    )
            node_map["0"] = primary
            continue

        primary = "0" if "0" in outers else outers[0]
        node_map[internal_node] = primary
        for onode in outers:
            if onode != primary:
                jumper_idx += 1
                pass_through_jumpers.append(
                    Resistor(
                        f"{prefix}::__thru_{jumper_idx}",
                        primary,
                        onode,
                        resistance=1e-4,
                    )
                )

    def _map_node(raw_node: str) -> str:
        if raw_node in node_map:
            return node_map[raw_node]
        if raw_node == "0":
            return "0"
        return f"{prefix}::{raw_node}"

    flattened: list[Component] = list(pass_through_jumpers)
    sub_count = 1
    max_d = depth_here

    for inner in inner_components:
        if isinstance(inner, ChipPin):
            continue
        cloned = copy.deepcopy(inner)
        cloned.nodes = tuple(_map_node(n) for n in cloned.nodes)
        if isinstance(cloned, Ground):
            cloned.name = f"{prefix}::{cloned.name}"
            cloned.nodes = ("0",)
            flattened.append(cloned)
            continue
        if isinstance(cloned, CustomMacroBlock):
            cloned.name = f"{prefix}::{cloned.name}"
            for mc in cloned.expand_internal_components():
                flattened.append(mc)
            continue
        if isinstance(cloned, CustomChip):
            child_flat, child_cnt, child_depth = _expand_custom_chip(
                cloned,
                parent_prefix=prefix,
                expansion_stack=next_stack,
                max_depth=max_depth,
                chip_library=chip_library,
                embedded_chips=embedded_chips,
                preserve_spice_subckts=preserve_spice_subckts,
            )
            flattened.extend(child_flat)
            sub_count += child_cnt
            max_d = max(max_d, child_depth)
            continue

        cloned.name = f"{prefix}::{cloned.name}"
        flattened.append(cloned)

    return (flattened, sub_count, max_d)


def flatten_circuit_for_simulation(
    components: Sequence[Component],
    *,
    chip_library: Any = None,
    embedded_chips: Mapping[str, CustomChipDefinition] | None = None,
    max_depth: int = DEFAULT_MAX_SUBCIRCUIT_DEPTH,
    preserve_spice_subckts: bool = True,
) -> FlattenedCircuitResult:
    """Flatten top-level components recursively, returning leaf physics components."""
    raw = list(components)
    has_macro_or_chip = any(
        isinstance(c, (CustomChip, CustomMacroBlock)) for c in raw
    )
    if not has_macro_or_chip:
        return FlattenedCircuitResult(
            components=tuple(c for c in raw if not isinstance(c, ChipPin)),
            subcircuit_count=0,
            max_depth_reached=0,
        )

    flat: list[Component] = []
    total_chips = 0
    deepest = 0
    for comp in raw:
        if isinstance(comp, ChipPin):
            continue
        if isinstance(comp, CustomMacroBlock):
            flat.extend(comp.expand_internal_components())
            continue
        if isinstance(comp, CustomChip):
            expanded, cnt, d = _expand_custom_chip(
                comp,
                parent_prefix="",
                expansion_stack=(),
                max_depth=max_depth,
                chip_library=chip_library,
                embedded_chips=embedded_chips,
                preserve_spice_subckts=preserve_spice_subckts,
            )
            if (
                preserve_spice_subckts
                and len(expanded) == 1
                and expanded[0] is not comp
                and isinstance(expanded[0], CustomChip)
                and getattr(expanded[0].definition, "backend", "ohmbench") == "spice_subckt"
            ):
                expanded[0].name = comp.name
                expanded[0].nodes = tuple(comp.nodes)
            flat.extend(expanded)
            total_chips += cnt
            deepest = max(deepest, d)
            continue
        flat.append(comp)

    return FlattenedCircuitResult(
        components=tuple(flat),
        subcircuit_count=total_chips,
        max_depth_reached=deepest,
    )


def sync_custom_chip_telemetry(
    components: Sequence[Component],
    node_voltages: Mapping[str, float],
) -> None:
    """Update live `CustomChip.pin_voltages` from solved MNA `node_voltages`."""
    for comp in components:
        if isinstance(comp, CustomChip):
            comp.pin_voltages = {
                tname: float(node_voltages.get(node, 0.0))
                for tname, node in zip(comp.terminal_names, comp.nodes)
            }

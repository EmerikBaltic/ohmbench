"""Qt-free subcircuit extraction from selected schematic components into a `CustomChipDefinition`."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
import copy
from dataclasses import dataclass
from typing import Any

from circuitsim.canvas.symbol_geometry import (
    DEFAULT_IEC_SYMBOLS_DIR,
    GRID_PITCH_PX,
    load_all_iec_metadata,
    transform_terminal_position,
)
from circuitsim.components.chip_pin import ChipPin
from circuitsim.components.custom_chip import (
    ChipPinSpec,
    CustomChipDefinition,
    slugify_chip_id,
)
from circuitsim.components.net_label import NetLabel
from circuitsim.io.circ_serializer import (
    PlacedComponentSpec,
    ViewState,
    _component_to_dict,
)
from circuitsim.wiring.model import (
    Attachment,
    FreeEnd,
    Junction,
    JunctionRef,
    PointPx,
    TerminalRef,
    Wire,
    WireGraph,
    snap_px,
)
from circuitsim.wiring.serializer import CircuitDocumentV2, document_to_dict_v2


@dataclass(frozen=True)
class ExtractedBoundaryPin:
    """Mapping between a generated `CustomChip` pin and the outer attachments it replaces."""

    pin_number: int
    pin_name: str
    side: str
    net_name: str
    external_attachments: tuple[Attachment, ...]


@dataclass
class ExtractedChipPlan:
    """Complete subcircuit extraction and outer-graph reattachment plan."""

    definition: CustomChipDefinition
    center_px: PointPx
    removed_designators: tuple[str, ...]
    boundary_pins: tuple[ExtractedBoundaryPin, ...]
    external_junction_ids: frozenset[str]
    internal_junction_ids: frozenset[str]


def _attachment_position(
    att: Attachment,
    *,
    spec_by_name: Mapping[str, PlacedComponentSpec],
    junc_by_id: Mapping[str, Junction],
    catalog: Mapping[str, Any],
) -> tuple[float, float] | None:
    if isinstance(att, JunctionRef):
        j = junc_by_id.get(att.id)
        return (float(j.pos[0]), float(j.pos[1])) if j is not None else None
    if isinstance(att, FreeEnd):
        return (float(att.x), float(att.y))
    if isinstance(att, TerminalRef):
        sp = spec_by_name.get(att.component)
        if sp is None:
            return None
        meta = catalog.get(sp.component.component_type)
        if meta is None and hasattr(sp.component, "definition"):
            from circuitsim.canvas.symbol_geometry import build_custom_chip_metadata

            meta = build_custom_chip_metadata(sp.component.definition)
        if meta is None:
            return (float(sp.center_px[0]), float(sp.center_px[1]))
        for term in meta.terminals:
            if term.name == att.terminal:
                return transform_terminal_position(
                    term.grid_pos,
                    sp.center_px,
                    rotation_deg=sp.rotation_deg,
                    flipped_h=sp.flipped_h,
                    grid_px=GRID_PITCH_PX,
                )
        return (float(sp.center_px[0]), float(sp.center_px[1]))
    return None


def extract_subcircuit_from_selection(
    doc: CircuitDocumentV2,
    selected_designators: Sequence[str],
    chip_name: str,
    *,
    package_style: str = "dip",
    pin_name_overrides: Mapping[int, str] | None = None,
    description: str = "",
) -> ExtractedChipPlan:
    """Package `selected_designators` + internal wires into a `CustomChipDefinition`."""
    spec_by_name = {sp.component.name: sp for sp in doc.placed}
    sel_names = [n for n in dict.fromkeys(selected_designators) if n in spec_by_name]
    if not sel_names:
        raise ValueError("Select at least one component to package as a custom chip.")
    sel_set = set(sel_names)
    clean_name = str(chip_name or "").strip()
    if not clean_name:
        raise ValueError("Custom chip name cannot be empty.")

    nl = doc.build_circuit()
    graph = doc.graph
    junc_by_id = {j.id: j for j in graph.junctions}
    catalog = load_all_iec_metadata(DEFAULT_IEC_SYMBOLS_DIR, include_extensions=True)

    # 1. Determine which junctions belong externally vs purely internally via BFS
    #    starting from all non-selected component terminals without stepping through
    #    selected components or selected terminals.
    wire_adj: dict[Attachment, list[Attachment]] = defaultdict(list)
    for w in graph.wires:
        if not isinstance(w.end_a, FreeEnd) and not isinstance(w.end_b, FreeEnd):
            wire_adj[w.end_a].append(w.end_b)
            wire_adj[w.end_b].append(w.end_a)

    ext_reachable_juncs: set[str] = set()
    q: deque[Attachment] = deque()
    visited_atts: set[Attachment] = set()
    for sp in doc.placed:
        if sp.component.name in sel_set:
            continue
        tmap = nl.component_nodes.get(sp.component.name, {})
        for tname in tmap:
            ref = TerminalRef(sp.component.name, tname)
            q.append(ref)
            visited_atts.add(ref)

    while q:
        cur = q.popleft()
        if isinstance(cur, JunctionRef):
            ext_reachable_juncs.add(cur.id)
        for nb in wire_adj.get(cur, ()):
            if nb in visited_atts:
                continue
            if isinstance(nb, TerminalRef) and nb.component in sel_set:
                continue
            if isinstance(nb, JunctionRef) or (
                isinstance(nb, TerminalRef) and nb.component not in sel_set
            ):
                visited_atts.add(nb)
                q.append(nb)

    def _is_internal_att(att: Attachment) -> bool:
        if isinstance(att, TerminalRef):
            return att.component in sel_set
        if isinstance(att, JunctionRef):
            return att.id not in ext_reachable_juncs
        return False

    # 2. Identify boundary nets touching BOTH selected components and external components
    internal_juncs: set[str] = set()
    boundary_specs_raw: list[tuple[str, str, float, float, tuple[Attachment, ...], tuple[TerminalRef, ...]]] = []

    cx_avg = sum(float(spec_by_name[n].center_px[0]) for n in sel_names) / len(sel_names)
    cy_avg = sum(float(spec_by_name[n].center_px[1]) for n in sel_names) / len(sel_names)
    center_px = snap_px((cx_avg, cy_avg))

    used_pin_names: set[str] = set()
    auto_idx = 1

    # Map every attachment -> its resolved net name
    att_net: dict[Attachment, str] = {}
    for cname, tmap in nl.component_nodes.items():
        for tname, net in tmap.items():
            att_net[TerminalRef(cname, tname)] = net
    for jid, net in nl.junction_to_node.items():
        att_net[JunctionRef(jid)] = net

    for w in graph.wires:
        if _is_internal_att(w.end_a) and _is_internal_att(w.end_b):
            for end in (w.end_a, w.end_b):
                if isinstance(end, JunctionRef):
                    internal_juncs.add(end.id)

    for net_name in sorted(nl.nets):
        terms = nl.nets[net_name]
        sel_terms = tuple(t for t in terms if t.component in sel_set)
        ext_terms = tuple(t for t in terms if t.component not in sel_set)
        if not sel_terms or not ext_terms:
            continue

        # Derive clean human pin name from NetLabel, wire/junction label, or GND
        candidate_name = ""
        for et in ext_terms:
            comp_ext = spec_by_name[et.component].component
            if isinstance(comp_ext, NetLabel) and comp_ext.net_name:
                candidate_name = comp_ext.net_name.strip()
                break
        if not candidate_name:
            for w in graph.wires:
                if nl.wire_to_node.get(w.id) == net_name and w.net_label:
                    candidate_name = w.net_label.strip()
                    break
        if not candidate_name:
            for j in graph.junctions:
                if nl.junction_to_node.get(j.id) == net_name and j.net_label:
                    candidate_name = j.net_label.strip()
                    break
        if not candidate_name:
            if net_name == "0":
                candidate_name = "GND"
            else:
                candidate_name = f"P{auto_idx}"
                auto_idx += 1

        base_cand = candidate_name
        suffix = 2
        while candidate_name in used_pin_names:
            candidate_name = f"{base_cand}_{suffix}"
            suffix += 1
        used_pin_names.add(candidate_name)

        # Find direct external wire attachment(s) crossing from selected/internal into outer
        ext_atts: list[Attachment] = []
        for w in graph.wires:
            a_int = _is_internal_att(w.end_a)
            b_int = _is_internal_att(w.end_b)
            if a_int == b_int:
                continue
            ext_end = w.end_b if a_int else w.end_a
            if isinstance(ext_end, FreeEnd):
                continue
            if att_net.get(ext_end) == net_name and ext_end not in ext_atts:
                ext_atts.append(ext_end)

        if not ext_atts:
            # Fallback if net was coupled via NetLabel rather than wire
            ext_atts.append(ext_terms[0])

        pts = [
            p
            for a in ext_atts
            if (p := _attachment_position(a, spec_by_name=spec_by_name, junc_by_id=junc_by_id, catalog=catalog)) is not None
        ]
        mean_x = sum(p[0] for p in pts) / len(pts) if pts else float(center_px[0])
        mean_y = sum(p[1] for p in pts) / len(pts) if pts else float(center_px[1])
        side = "left" if mean_x <= float(center_px[0]) else "right"
        boundary_specs_raw.append(
            (net_name, candidate_name, mean_x, mean_y, tuple(ext_atts), sel_terms)
        )

    if len(boundary_specs_raw) < 2:
        raise ValueError(
            "Selection needs at least 2 external connections to package as a custom chip."
        )

    # Order left pins top-to-bottom (1..n_left), right pins bottom-to-top (n_left+1..N)
    left_group = [
        item for item in boundary_specs_raw if item[2] <= float(center_px[0])
    ]
    right_group = [
        item for item in boundary_specs_raw if item[2] > float(center_px[0])
    ]
    if not left_group and right_group:
        right_group.sort(key=lambda r: (r[2], r[3]))
        left_group = [right_group.pop(0)]
    if not right_group and len(left_group) >= 2:
        left_group.sort(key=lambda r: (r[2], r[3]))
        right_group = [left_group.pop()]

    left_group.sort(key=lambda r: (r[3], r[2]))
    right_group.sort(key=lambda r: (-r[3], r[2]))

    ordered_pins_meta: list[tuple[int, str, str, int, tuple[str, tuple[Attachment, ...], tuple[TerminalRef, ...]]]] = []
    pin_idx = 1
    for ord_i, (net_name, pname, _mx, _my, ext_atts, sel_terms) in enumerate(left_group):
        final_name = (
            str(pin_name_overrides[pin_idx]).strip()
            if pin_name_overrides and pin_idx in pin_name_overrides
            else pname
        ) or pname
        ordered_pins_meta.append(
            (pin_idx, final_name, "left", ord_i, (net_name, ext_atts, sel_terms))
        )
        pin_idx += 1
    n_right = len(right_group)
    for idx_r, (net_name, pname, _mx, _my, ext_atts, sel_terms) in enumerate(right_group):
        final_name = (
            str(pin_name_overrides[pin_idx]).strip()
            if pin_name_overrides and pin_idx in pin_name_overrides
            else pname
        ) or pname
        # Right side sorted bottom-to-top -> top-down order index is (n_right - 1 - idx_r)
        ordered_pins_meta.append(
            (pin_idx, final_name, "right", max(0, n_right - 1 - idx_r), (net_name, ext_atts, sel_terms))
        )
        pin_idx += 1

    # 3. Build recentered Schema v2 internal schematic with ChipPins wired to each internal net
    sx, sy = center_px
    shifted_specs: list[PlacedComponentSpec] = []
    min_local_x = -80
    max_local_x = 80
    for name in sel_names:
        sp = spec_by_name[name]
        new_cx = float(int(round((sp.center_px[0] - sx) / GRID_PITCH_PX)) * GRID_PITCH_PX)
        new_cy = float(int(round((sp.center_px[1] - sy) / GRID_PITCH_PX)) * GRID_PITCH_PX)
        min_local_x = min(min_local_x, int(new_cx))
        max_local_x = max(max_local_x, int(new_cx))
        shifted_specs.append(
            PlacedComponentSpec(
                component=copy.deepcopy(sp.component),
                center_px=(new_cx, new_cy),
                rotation_deg=sp.rotation_deg,
                flipped_h=sp.flipped_h,
            )
        )

    int_juncs: list[Junction] = []
    for jid in sorted(internal_juncs):
        orig_j = junc_by_id[jid]
        int_juncs.append(
            Junction(
                id=orig_j.id,
                pos=snap_px((orig_j.pos[0] - sx, orig_j.pos[1] - sy)),
                net_label=orig_j.net_label,
            )
        )

    int_wires: list[Wire] = []
    used_wids: set[str] = set()
    used_jids: set[str] = {j.id for j in int_juncs}
    for w in graph.wires:
        if _is_internal_att(w.end_a) and _is_internal_att(w.end_b):
            shifted_hints = tuple(
                snap_px((hx - sx, hy - sy)) for hx, hy in w.hints
            )
            int_wires.append(
                Wire(
                    id=w.id,
                    end_a=w.end_a,
                    end_b=w.end_b,
                    hints=shifted_hints,
                    net_label=w.net_label,
                )
            )
            used_wids.add(w.id)

    # Track internal wire connectivity among internal attachments so each separate
    # cluster on a boundary net gets connected to the ChipPin.
    int_cluster_adj: dict[Attachment, list[Attachment]] = defaultdict(list)
    for w in int_wires:
        int_cluster_adj[w.end_a].append(w.end_b)
        int_cluster_adj[w.end_b].append(w.end_a)

    def _find_internal_clusters(terms: Sequence[TerminalRef]) -> list[Attachment]:
        visited: set[Attachment] = set()
        reps: list[Attachment] = []
        for t in terms:
            if t in visited:
                continue
            reps.append(t)
            dq: deque[Attachment] = deque([t])
            visited.add(t)
            while dq:
                cur = dq.popleft()
                for nb in int_cluster_adj.get(cur, ()):
                    if nb not in visited:
                        visited.add(nb)
                        dq.append(nb)
        return reps

    next_w_num = 1
    next_j_num = 1

    def _alloc_wid() -> str:
        nonlocal next_w_num
        while f"W{next_w_num}" in used_wids:
            next_w_num += 1
        wid = f"W{next_w_num}"
        used_wids.add(wid)
        return wid

    def _alloc_jid() -> str:
        nonlocal next_j_num
        while f"J{next_j_num}" in used_jids:
            next_j_num += 1
        jid = f"J{next_j_num}"
        used_jids.add(jid)
        return jid

    left_pin_x = float(((min_local_x - 140) // GRID_PITCH_PX) * GRID_PITCH_PX)
    right_pin_x = float(((max_local_x + 140) // GRID_PITCH_PX) * GRID_PITCH_PX)

    chip_pins: list[ChipPinSpec] = []
    boundary_pins: list[ExtractedBoundaryPin] = []
    left_row = 0
    right_row = 0
    n_left_total = sum(1 for row in ordered_pins_meta if row[2] == "left")
    n_right_total = sum(1 for row in ordered_pins_meta if row[2] == "right")

    for pnum, pname, side, order_idx, (net_name, ext_atts, sel_terms) in ordered_pins_meta:
        chip_pins.append(ChipPinSpec(pin_number=pnum, name=pname, side=side, order=order_idx))
        boundary_pins.append(
            ExtractedBoundaryPin(
                pin_number=pnum,
                pin_name=pname,
                side=side,
                net_name=net_name,
                external_attachments=ext_atts,
            )
        )
        cp_name = f"PIN{pnum}"
        cp = ChipPin(cp_name, f"{cp_name}_p", pin_number=pnum, pin_name=pname, side=side, pin_order=order_idx)
        cp.label = pname
        if side == "left":
            py = float(
                int(round(((left_row - (n_left_total - 1) / 2.0) * 60.0) / GRID_PITCH_PX))
                * GRID_PITCH_PX
            )
            px = left_pin_x
            rot = 180
            left_row += 1
        else:
            py = float(
                int(round((((n_right_total - 1 - right_row) - (n_right_total - 1) / 2.0) * 60.0) / GRID_PITCH_PX))
                * GRID_PITCH_PX
            )
            px = right_pin_x
            rot = 0
            right_row += 1
        shifted_specs.append(
            PlacedComponentSpec(
                component=cp,
                center_px=(px, py),
                rotation_deg=rot,
                flipped_h=False,
            )
        )
        pin_att = TerminalRef(cp_name, "p")
        clusters = _find_internal_clusters(sel_terms)
        if len(clusters) == 1:
            int_wires.append(Wire(id=_alloc_wid(), end_a=pin_att, end_b=clusters[0]))
        elif len(clusters) > 1:
            jid = _alloc_jid()
            j_pt = snap_px((px + (40.0 if side == "left" else -40.0), py))
            int_juncs.append(Junction(id=jid, pos=j_pt))
            j_att = JunctionRef(jid)
            int_wires.append(Wire(id=_alloc_wid(), end_a=pin_att, end_b=j_att))
            for rep in clusters:
                int_wires.append(Wire(id=_alloc_wid(), end_a=j_att, end_b=rep))

    internal_doc = CircuitDocumentV2(
        placed=shifted_specs,
        graph=WireGraph(wires=tuple(int_wires), junctions=tuple(int_juncs)),
        view=ViewState(),
    )
    internal_dict = document_to_dict_v2(internal_doc)
    defn = CustomChipDefinition(
        chip_id=slugify_chip_id(clean_name),
        name=clean_name,
        description=str(description or "").strip(),
        package_style=package_style,
        pins=tuple(sorted(chip_pins, key=lambda p: p.pin_number)),
        internal_circuit_data=internal_dict,
    )
    return ExtractedChipPlan(
        definition=defn,
        center_px=center_px,
        removed_designators=tuple(sel_names),
        boundary_pins=tuple(boundary_pins),
        external_junction_ids=frozenset(ext_reachable_juncs),
        internal_junction_ids=frozenset(internal_juncs),
    )


def build_replacement_wire_graph(
    old_graph: WireGraph,
    plan: ExtractedChipPlan,
    chip_designator: str,
) -> WireGraph:
    """Return a clean outer `WireGraph` replacing removed selection with `chip_designator`."""
    sel_set = set(plan.removed_designators)

    def _att_removed(att: Attachment) -> bool:
        if isinstance(att, TerminalRef):
            return att.component in sel_set
        if isinstance(att, JunctionRef):
            return att.id in plan.internal_junction_ids
        return False

    kept_wires = [
        w
        for w in old_graph.wires
        if not _att_removed(w.end_a) and not _att_removed(w.end_b)
    ]
    kept_juncs = [
        j for j in old_graph.junctions if j.id not in plan.internal_junction_ids
    ]
    out_graph = WireGraph(wires=tuple(kept_wires), junctions=tuple(kept_juncs))
    for bp in plan.boundary_pins:
        chip_term = TerminalRef(chip_designator, str(bp.pin_number))
        for ext_att in bp.external_attachments:
            if not _att_removed(ext_att):
                out_graph = out_graph.add_wire(ext_att, chip_term)
    return out_graph

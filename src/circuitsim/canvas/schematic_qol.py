"""Schematic QoL helpers for wiring, net highlighting, and Circuit Doctor Auto-Fix."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPointF

from circuitsim.canvas.connectivity import PointPx, point_strictly_inside_wire
from circuitsim.engine.simulation_session import ProblemDiagnostic
from circuitsim.wiring.model import FreeEnd, JunctionRef, TerminalRef, WireGraph

if TYPE_CHECKING:
    from circuitsim.canvas.component_item import ComponentItem
    from circuitsim.canvas.scene import CircuitScene


_AUTOFIXABLE_CODES: frozenset[str] = frozenset(
    {
        "no_ground",
        "missing_ground",
        "NO_GROUND",
        "floating_node",
        "ngspice_floating_node",
        "FLOATING_NODE",
        "floating_gate_input",
    }
)


def is_diagnostic_autofixable(diag: ProblemDiagnostic | None) -> bool:
    """Return True when `diag` has a supported one-click schematic Auto-Fix."""
    if diag is None:
        return False
    return str(getattr(diag, "code", "") or "") in _AUTOFIXABLE_CODES


def find_wire_split_candidate(
    scene: CircuitScene, item: ComponentItem
) -> tuple[str, str, str] | None:
    """Return `(wire_id, first_term, second_term)` if 2-pin `item` lies inline on one wire."""
    terms = item.terminal_scene_positions_px()
    if len(terms) != 2:
        return None
    cname = item.component.name
    graph: WireGraph = scene.wire_graph
    if any(graph.attached_wires(TerminalRef(cname, t)) for t in terms):
        return None
    (t1, p1), (t2, p2) = list(terms.items())
    term_map = scene._terminal_pos_map()
    obstacles = scene._component_obstacles_px(exclude_names={cname})
    for w in graph.wires:
        pts = scene._compute_wire_points_from_graph(
            w, graph, term_map=term_map, obstacles=obstacles
        )
        if len(pts) < 2:
            continue
        if point_strictly_inside_wire(p1, pts) and point_strictly_inside_wire(p2, pts):
            d1 = scene._arc_distance_along_polyline(p1, pts)
            d2 = scene._arc_distance_along_polyline(p2, pts)
            if d1 is not None and d2 is not None and d1 != d2:
                if d1 < d2:
                    return (w.id, t1, t2)
                return (w.id, t2, t1)
    return None


def auto_split_wire_for_component(
    scene: CircuitScene, item: ComponentItem
) -> bool:
    """Split an underlying wire onto `item`'s terminals in one Undo/Redo step."""
    old_graph = scene.wire_graph
    new_graph = scene._apply_component_split_on_drop(item, old_graph)
    if new_graph == old_graph:
        return False
    scene.set_wire_graph(new_graph)
    return True


def collect_net_highlight_items(
    scene: CircuitScene, target_net_id: str | None
) -> tuple[set[str], set[PointPx]]:
    """Return `(wire_ids, point_coords)` belonging to `target_net_id` in `scene`."""
    net_key = str(target_net_id or "").strip()
    if not net_key:
        return set(), set()

    conn = scene.extract_connectivity_result()
    wire_ids: set[str] = {
        wid for wid, nid in conn.wire_to_node.items() if str(nid) == net_key
    }
    term_pts: set[PointPx] = set()
    for item in scene.placed_items:
        node_map = conn.component_nodes.get(item.component.name, {})
        terms_px = item.terminal_scene_positions_px()
        for tname, nid in node_map.items():
            if str(nid) == net_key and tname in terms_px:
                term_pts.add(terms_px[tname])
    for j in scene.wire_graph.junctions:
        j_net = None
        for w in scene.wire_graph.wires:
            if (
                (isinstance(w.end_a, JunctionRef) and w.end_a.id == j.id)
                or (isinstance(w.end_b, JunctionRef) and w.end_b.id == j.id)
            ) and w.id in conn.wire_to_node:
                j_net = conn.wire_to_node[w.id]
                break
        if str(j_net or "") == net_key:
            term_pts.add(j.pos)
    return wire_ids, term_pts


def _pick_ground_anchor_point(
    scene: CircuitScene, preferred_names: tuple[str, ...] = ()
) -> tuple[PointPx | None, str | None, str | None]:
    """Find `(anchor_px, comp_name, term_name)` best suited for placing an Auto-Fix Ground."""
    by_name = {it.component.name: it for it in scene.placed_items}
    priority_types = (
        "dc_voltage",
        "ac_voltage",
        "function_generator",
        "dc_current",
        "resistor",
    )
    candidates: list[ComponentItem] = []
    for cname in preferred_names:
        if cname in by_name:
            candidates.append(by_name[cname])
    for ctype in priority_types:
        for it in scene.placed_items:
            if it.component.component_type == ctype and it not in candidates:
                candidates.append(it)
    for it in scene.placed_items:
        if it.component.component_type != "ground" and it not in candidates:
            candidates.append(it)

    for it in candidates:
        terms = it.terminal_scene_positions_px()
        for pref_t in ("neg", "lo", "b", "cathode", "gnd"):
            if pref_t in terms:
                return terms[pref_t], it.component.name, pref_t
        if terms:
            first_t = next(iter(terms))
            return terms[first_t], it.component.name, first_t
    return None, None, None


def _connect_point_to_ground(
    scene: CircuitScene, anchor_pt: PointPx
) -> bool:
    """Place a Ground component near `anchor_pt` and wire it cleanly."""
    gx, gy = scene._find_nearest_free_grid_pos(
        "ground", float(anchor_pt[0]), float(anchor_pt[1]) + 40.0, 0
    )
    g_item = scene.place_new_component(
        "ground", QPointF(gx, gy), rotation_deg=0
    )
    if g_item is None:
        return False
    g_terms = g_item.terminal_scene_positions_px()
    if not g_terms:
        return True
    g_pt = next(iter(g_terms.values()))
    if g_pt != anchor_pt:
        scene.start_wire_preview(QPointF(float(anchor_pt[0]), float(anchor_pt[1])))
        scene.finish_wire_preview(QPointF(float(g_pt[0]), float(g_pt[1])))
    return True


def autofix_diagnostic(
    scene: CircuitScene, diag: ProblemDiagnostic
) -> tuple[bool, str]:
    """Apply a safe undoable Auto-Fix for ground or floating-node diagnostics."""
    code = str(getattr(diag, "code", "") or "")
    if not is_diagnostic_autofixable(diag):
        return False, "No automatic fix available for this diagnostic."

    if code in ("no_ground", "missing_ground", "NO_GROUND"):
        has_ground = any(
            it.component.component_type == "ground" for it in scene.placed_items
        )
        anchor_pt, cname, tname = _pick_ground_anchor_point(
            scene, tuple(getattr(diag, "component_names", ()) or ())
        )
        if anchor_pt is None:
            return False, "Place a component on the schematic before adding Ground."
        if has_ground:
            # Ground exists, wire it directly to the anchor terminal.
            g_item = next(
                it for it in scene.placed_items if it.component.component_type == "ground"
            )
            g_pt = next(iter(g_item.terminal_scene_positions_px().values()))
            scene.undo_stack.beginMacro("Auto-Fix: Connect Ground")
            try:
                scene.start_wire_preview(QPointF(float(anchor_pt[0]), float(anchor_pt[1])))
                scene.finish_wire_preview(QPointF(float(g_pt[0]), float(g_pt[1])))
            finally:
                scene.undo_stack.endMacro()
            return True, f"Connected {cname}.{tname} to Ground."

        scene.undo_stack.beginMacro("Auto-Fix: Add Ground Reference")
        try:
            ok = _connect_point_to_ground(scene, anchor_pt)
        finally:
            scene.undo_stack.endMacro()
        if ok:
            return True, f"Added Ground (0 V) attached to {cname}.{tname}."
        return False, "Could not place Ground near free space."

    # Floating node / floating gate input: locate node/component, add 100k reference to Ground
    comp_names = tuple(getattr(diag, "component_names", ()) or ())
    nodes = tuple(getattr(diag, "nodes", ()) or ())
    anchor_pt: PointPx | None = None
    target_desc = "floating node"

    if nodes:
        target_node = str(nodes[0])
        conn = scene.extract_connectivity_result()
        for it in scene.placed_items:
            node_map = conn.component_nodes.get(it.component.name, {})
            terms = it.terminal_scene_positions_px()
            for tname, nid in node_map.items():
                if str(nid) == target_node and tname in terms:
                    anchor_pt = terms[tname]
                    target_desc = f"{it.component.name}.{tname}"
                    scene.clearSelection()
                    it.setSelected(True)
                    break
            if anchor_pt is not None:
                break

    if anchor_pt is None and comp_names:
        by_name = {it.component.name: it for it in scene.placed_items}
        it = by_name.get(comp_names[0])
        if it is not None:
            scene.clearSelection()
            it.setSelected(True)
            terms = it.terminal_scene_positions_px()
            if terms:
                first_t = next(iter(terms))
                anchor_pt = terms[first_t]
                target_desc = f"{it.component.name}.{first_t}"

    if anchor_pt is None:
        return False, "Could not locate floating terminal to fix."

    scene.undo_stack.beginMacro("Auto-Fix: 100k Reference to Ground")
    try:
        rx, ry = scene._find_nearest_free_grid_pos(
            "resistor", float(anchor_pt[0]), float(anchor_pt[1]) + 80.0, 90
        )
        r_item = scene.place_new_component("resistor", QPointF(rx, ry), rotation_deg=90)
        if r_item is None:
            return False, "No space to place 100 kΩ pull-down resistor."
        scene.edit_component_parameters(r_item, {"resistance": 100_000.0})
        r_terms = r_item.terminal_scene_positions_px()
        p_top = r_terms.get("a")
        p_bot = r_terms.get("b")
        if p_top is not None and p_top != anchor_pt:
            scene.start_wire_preview(QPointF(float(anchor_pt[0]), float(anchor_pt[1])))
            scene.finish_wire_preview(QPointF(float(p_top[0]), float(p_top[1])))
        if p_bot is not None:
            _connect_point_to_ground(scene, p_bot)
    finally:
        scene.undo_stack.endMacro()

    return True, f"Added 100 kΩ reference to Ground on {target_desc}."

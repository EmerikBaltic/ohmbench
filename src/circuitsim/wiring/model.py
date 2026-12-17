"""Explicit wiring model: wires attach to terminals and junctions, never to coordinates.

This module has NO Qt imports. It is the replacement for the geometric rule
"two wire ends that happen to sit on the same point are connected".

Concepts
--------
* A **wire** has two ends. Each end is an *attachment*:
  - `TerminalRef(component, terminal)`: glued to a part's terminal,
  - `JunctionRef(id)`: glued to a junction object,
  - `FreeEnd(x, y)`: connected to NOTHING (drawn later with a hollow marker).
* A **junction** is an object with an id and a grid position. Junctions are only
  ever created explicitly (placed by the user, or by splitting a wire).
* Electrical connectivity is decided only by which attachments a wire joins
  (see `circuitsim.wiring.netlist`). Positions play no part: crossing or
  overlapping wires never connect, and moving things never changes connectivity.

Immutability
------------
`WireGraph` is a frozen dataclass. Every operation returns a NEW graph and leaves
the old one untouched, so undo/redo can simply keep a list of graphs and swap them.
Graphs are tiny (tens of wires), so copying the tuples is cheap and much easier to
reason about than in-place editing.

Ids
---
New ids are the lowest unused number (`W1`, `W2`, ... / `J1`, `J2`, ...), just like
component names. They are a pure function of the current graph (no hidden counter),
so the same sequence of operations always produces the same ids.

Merge rules (run automatically after an operation REMOVES a wire from a junction)
-------------------------------------------------------------------------------
* junction left with 2 wires -> the 2 wires become ONE wire; the junction position
  is kept as a waypoint hint so the drawing does not jump,
* junction left with 1 wire  -> junction removed, that wire end becomes a `FreeEnd`
  at the junction position,
* junction left with 0 wires -> junction deleted,
* wires with the same two attachments are deduplicated, and a wire whose two
  ends would be identical is dropped; either can lower a junction's wire count,
  so the rules repeat until nothing changes.

A junction that was just placed or created by a split is NOT merged at that moment
(otherwise "place a junction, then attach the third wire" could never work). The
rules only look at junctions that lost a wire.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import NamedTuple, Union

GRID_PX: int = 20
PointPx = tuple[int, int]


@dataclass(frozen=True)
class WireColorSpec:
    """Qt-free canonical wire color specification with dark/light readability hints."""

    key: str
    label: str
    hex: str
    secondary_hex: str = ""
    striped: bool = False
    dark_halo: str = ""
    light_outline: str = ""


WIRE_COLOR_PALETTE: dict[str, WireColorSpec] = {
    "default": WireColorSpec("default", "Default", ""),
    "red": WireColorSpec("red", "Red (+V)", "#EF4444"),
    "black": WireColorSpec("black", "Black (GND)", "#111827", dark_halo="#475569"),
    "blue": WireColorSpec("blue", "Blue", "#3B82F6"),
    "yellow": WireColorSpec("yellow", "Yellow", "#FACC15", light_outline="#64748B"),
    "green": WireColorSpec("green", "Green", "#22C55E"),
    "purple": WireColorSpec("purple", "Purple", "#A855F7"),
    "orange": WireColorSpec("orange", "Orange", "#F97316"),
    "white": WireColorSpec("white", "White", "#F8FAFC", light_outline="#64748B"),
    "green_yellow": WireColorSpec(
        "green_yellow",
        "Green/Yellow (PE)",
        "#16A34A",
        secondary_hex="#FACC15",
        striped=True,
        light_outline="#64748B",
    ),
}

WIRE_COLOR_ORDER: tuple[str, ...] = (
    "default",
    "red",
    "black",
    "blue",
    "yellow",
    "green",
    "purple",
    "orange",
    "white",
    "green_yellow",
)


def normalize_wire_color(color: str | None) -> str:
    """Normalize any wire color key (preserving canonical entries, defaulting cleanly)."""
    key = str(color or "default").strip().lower()
    return key if key in WIRE_COLOR_PALETTE else "default"


def snap_px(pt: tuple[float, float]) -> PointPx:
    """Round a point to the nearest 20 px grid intersection (integer result)."""
    return (int(round(pt[0] / GRID_PX)) * GRID_PX, int(round(pt[1] / GRID_PX)) * GRID_PX)


class WireGraphError(ValueError):
    """Raised when an operation or a graph is not valid (message is plain language)."""


@dataclass(frozen=True)
class TerminalRef:
    """Wire end glued to one terminal of one component."""

    component: str
    terminal: str


@dataclass(frozen=True)
class JunctionRef:
    """Wire end glued to a junction object."""

    id: str


@dataclass(frozen=True)
class FreeEnd:
    """Wire end that is connected to nothing. Position is snapped to the grid."""

    x: int
    y: int

    def __post_init__(self) -> None:
        sx, sy = snap_px((self.x, self.y))
        object.__setattr__(self, "x", sx)
        object.__setattr__(self, "y", sy)

    @property
    def pos(self) -> PointPx:
        return (self.x, self.y)


Attachment = Union[TerminalRef, JunctionRef, FreeEnd]


@dataclass(frozen=True)
class Wire:
    """A wire between two attachments.

    `hints` are optional waypoints (ordered from `end_a` to `end_b`). They only
    suggest a route to the drawing code; connectivity never uses them.
    """

    id: str
    end_a: Attachment
    end_b: Attachment
    hints: tuple[PointPx, ...] = ()
    net_label: str = ""
    color: str = "default"

    def __post_init__(self) -> None:
        object.__setattr__(self, "color", normalize_wire_color(self.color))

    def reversed(self) -> Wire:
        """Same wire with its ends (and hints) swapped."""
        return Wire(
            self.id,
            self.end_b,
            self.end_a,
            tuple(reversed(self.hints)),
            net_label=self.net_label,
            color=self.color,
        )

    def touches(self, att: Attachment) -> bool:
        return self.end_a == att or self.end_b == att


@dataclass(frozen=True)
class Junction:
    """A junction object. `pos` is snapped to the 20 px grid on creation."""

    id: str
    pos: PointPx
    net_label: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "pos", snap_px(self.pos))


class SplitResult(NamedTuple):
    """Result of `WireGraph.split_wire_at`."""

    graph: WireGraph
    junction_id: str
    first_wire_id: str  # a -> junction (keeps the id of the wire that was split)
    second_wire_id: str  # junction -> b


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _lowest_free_id(prefix: str, used: Iterable[str]) -> str:
    taken = set(used)
    n = 1
    while f"{prefix}{n}" in taken:
        n += 1
    return f"{prefix}{n}"


def _snap_hints(hints: Iterable[tuple[float, float]]) -> tuple[PointPx, ...]:
    out: list[PointPx] = []
    for h in hints:
        p = snap_px(h)
        if not out or out[-1] != p:
            out.append(p)
    return tuple(out)


def _junction_id_of(att: Attachment) -> str | None:
    return att.id if isinstance(att, JunctionRef) else None


def _find_duplicate(
    wires: list[Wire], a: Attachment, b: Attachment, ignore_index: int | None = None
) -> int | None:
    """Index of a wire joining the same two attachments (either direction), if any."""
    for i, w in enumerate(wires):
        if i == ignore_index:
            continue
        if (w.end_a == a and w.end_b == b) or (w.end_a == b and w.end_b == a):
            return i
    return None


def _queue_ends(queue: list[str], *atts: Attachment) -> None:
    for att in atts:
        jid = _junction_id_of(att)
        if jid is not None:
            queue.append(jid)


def _normalize(wires: list[Wire], junctions: list[Junction], affected: Iterable[str]) -> None:
    """Apply the merge rules (in place) to the junctions in `affected` and cascade."""
    queue = sorted(set(affected))
    while queue:
        jid = queue.pop(0)
        jidx = next((i for i, j in enumerate(junctions) if j.id == jid), None)
        if jidx is None:
            continue
        junc = junctions[jidx]
        ref = JunctionRef(jid)
        attached = [i for i, w in enumerate(wires) if w.touches(ref)]
        if len(attached) >= 3:
            continue
        del junctions[jidx]
        if not attached:
            continue
        if len(attached) == 1:
            i = attached[0]
            w = wires[i]
            free = FreeEnd(*junc.pos)
            new_a = free if w.end_a == ref else w.end_a
            new_b = free if w.end_b == ref else w.end_b
            old = wires.pop(i)
            if new_a == new_b or _find_duplicate(wires, new_a, new_b) is not None:
                # The wire became pointless: its other end lost a wire.
                _queue_ends(queue, old.end_a, old.end_b)
                continue
            wires.insert(
                i,
                Wire(old.id, new_a, new_b, old.hints, net_label=old.net_label, color=old.color),
            )
            continue
        # Exactly two wires meet here: they become one wire.
        i1, i2 = attached
        w1, w2 = wires[i1], wires[i2]
        w1o = w1 if w1.end_b == ref else w1.reversed()  # ... -> J
        w2o = w2 if w2.end_a == ref else w2.reversed()  # J -> ...
        hints = _snap_hints(w1o.hints + (junc.pos,) + w2o.hints)
        x, y = w1o.end_a, w2o.end_b
        wires.pop(i2)
        wires.pop(i1)
        if x == y or _find_duplicate(wires, x, y) is not None:
            _queue_ends(queue, x, y)
            continue
        merged_lbl = w1o.net_label or w2o.net_label or junc.net_label
        merged_col = w1o.color if w1o.color != "default" else w2o.color
        wires.insert(i1, Wire(w1.id, x, y, hints, net_label=merged_lbl, color=merged_col))


# ---------------------------------------------------------------------------
# the graph
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WireGraph:
    """Immutable set of wires and junctions. Every operation returns a new graph."""

    wires: tuple[Wire, ...] = ()
    junctions: tuple[Junction, ...] = ()

    # --- lookups -----------------------------------------------------------

    def wire(self, wire_id: str) -> Wire:
        for w in self.wires:
            if w.id == wire_id:
                return w
        raise WireGraphError(f"There is no wire {wire_id}.")

    def junction(self, junction_id: str) -> Junction:
        for j in self.junctions:
            if j.id == junction_id:
                return j
        raise WireGraphError(f"There is no junction {junction_id}.")

    def has_wire(self, wire_id: str) -> bool:
        return any(w.id == wire_id for w in self.wires)

    def has_junction(self, junction_id: str) -> bool:
        return any(j.id == junction_id for j in self.junctions)

    def attached_wires(self, att: Attachment) -> tuple[Wire, ...]:
        """All wires with at least one end on `att`."""
        return tuple(w for w in self.wires if w.touches(att))

    def junction_degree(self, junction_id: str) -> int:
        """Number of wires attached to a junction."""
        return len(self.attached_wires(JunctionRef(junction_id)))

    def junction_dot_visible(self, junction_id: str) -> bool:
        """A junction is drawn as a dot only with 3 or more wires (2 is just a bend)."""
        return self.junction_degree(junction_id) >= 3

    def new_wire_id(self) -> str:
        return _lowest_free_id("W", (w.id for w in self.wires))

    def new_junction_id(self) -> str:
        return _lowest_free_id("J", (j.id for j in self.junctions))

    # --- operations (each returns a NEW graph) ------------------------------

    def add_wire(
        self,
        end_a: Attachment,
        end_b: Attachment,
        hints: Iterable[tuple[float, float]] = (),
        wire_id: str | None = None,
        net_label: str = "",
        color: str = "default",
    ) -> WireGraph:
        """Add a wire. If a wire between the same two attachments exists, nothing changes."""
        if end_a == end_b:
            raise WireGraphError("A wire needs two different ends.")
        for att in (end_a, end_b):
            if isinstance(att, JunctionRef) and not self.has_junction(att.id):
                raise WireGraphError(f"There is no junction {att.id}.")
        wires = list(self.wires)
        if _find_duplicate(wires, end_a, end_b) is not None:
            return self
        if wire_id is None:
            wire_id = self.new_wire_id()
        elif self.has_wire(wire_id):
            raise WireGraphError(f"Wire {wire_id} already exists.")
        wires.append(
            Wire(
                wire_id,
                end_a,
                end_b,
                _snap_hints(hints),
                net_label=str(net_label or "").strip(),
                color=normalize_wire_color(color),
            )
        )
        return WireGraph(tuple(wires), self.junctions)

    def remove_wire(self, wire_id: str) -> WireGraph:
        """Remove a wire and apply the merge rules to the junctions it was attached to."""
        victim = self.wire(wire_id)
        wires = [w for w in self.wires if w.id != wire_id]
        junctions = list(self.junctions)
        affected: list[str] = []
        _queue_ends(affected, victim.end_a, victim.end_b)
        _normalize(wires, junctions, affected)
        return WireGraph(tuple(wires), tuple(junctions))

    def set_wire_hints(
        self, wire_id: str, hints: Iterable[tuple[float, float]]
    ) -> WireGraph:
        """Return a new graph with `wire_id`'s waypoint hints replaced (snapped to grid)."""
        old = self.wire(wire_id)
        updated = Wire(
            old.id, old.end_a, old.end_b, _snap_hints(hints), net_label=old.net_label, color=old.color
        )
        wires = tuple(updated if w.id == wire_id else w for w in self.wires)
        return WireGraph(wires, self.junctions)

    def set_wire_net_label(self, wire_id: str, net_label: str) -> WireGraph:
        """Return a new graph with `wire_id`'s `net_label` updated."""
        old = self.wire(wire_id)
        cleaned = str(net_label or "").strip()
        if old.net_label == cleaned:
            return self
        updated = Wire(old.id, old.end_a, old.end_b, old.hints, net_label=cleaned, color=old.color)
        wires = tuple(updated if w.id == wire_id else w for w in self.wires)
        return WireGraph(wires, self.junctions)

    def set_wire_color(self, wire_id: str, color: str) -> WireGraph:
        """Return a new graph with `wire_id`'s custom `color` updated."""
        return self.set_wires_color((wire_id,), color)

    def set_wires_color(self, wire_ids: Iterable[str], color: str) -> WireGraph:
        """Return a new graph with the given `wire_ids`' custom `color` updated."""
        norm = normalize_wire_color(color)
        target_ids = set(wire_ids)
        if not target_ids:
            return self
        changed = False
        new_wires: list[Wire] = []
        for w in self.wires:
            if w.id in target_ids and w.color != norm:
                new_wires.append(
                    Wire(w.id, w.end_a, w.end_b, w.hints, net_label=w.net_label, color=norm)
                )
                changed = True
            else:
                new_wires.append(w)
        if not changed:
            return self
        return WireGraph(tuple(new_wires), self.junctions)

    def set_junction_net_label(self, junction_id: str, net_label: str) -> WireGraph:
        """Return a new graph with `junction_id`'s `net_label` updated."""
        old_j = self.junction(junction_id)
        cleaned = str(net_label or "").strip()
        if old_j.net_label == cleaned:
            return self
        juncs = tuple(
            Junction(old_j.id, old_j.pos, net_label=cleaned) if j.id == junction_id else j
            for j in self.junctions
        )
        return WireGraph(self.wires, juncs)

    def reconnect_wire_end(
        self,
        wire_id: str,
        which_end: str,
        new_att: Attachment,
        *,
        hints: Iterable[tuple[float, float]] = (),
    ) -> WireGraph:
        """Return a new graph with `which_end` (`'end_a'` or `'end_b'`) attached to `new_att`.

        Validates distinct endpoints, existing junction targets, and duplicate wires,
        replaces the wire's hints with `hints`, and normalizes any junction that lost
        this wire.
        """
        if which_end not in ("end_a", "end_b"):
            raise WireGraphError(
                f"Invalid wire end {which_end!r}; expected 'end_a' or 'end_b'."
            )
        old = self.wire(wire_id)
        old_att = old.end_a if which_end == "end_a" else old.end_b
        other_att = old.end_b if which_end == "end_a" else old.end_a
        if new_att == other_att:
            raise WireGraphError("A wire needs two different ends.")
        if isinstance(new_att, JunctionRef) and not self.has_junction(new_att.id):
            raise WireGraphError(f"There is no junction {new_att.id}.")

        other_wires = [w for w in self.wires if w.id != wire_id]
        new_a = new_att if which_end == "end_a" else old.end_a
        new_b = new_att if which_end == "end_b" else old.end_b
        if _find_duplicate(other_wires, new_a, new_b) is not None:
            raise WireGraphError(
                f"Wire already exists between {new_a} and {new_b}."
            )

        updated = Wire(
            old.id, new_a, new_b, _snap_hints(hints), net_label=old.net_label, color=old.color
        )
        wires = [updated if w.id == wire_id else w for w in self.wires]
        junctions = list(self.junctions)
        affected: list[str] = []
        if old_att != new_att:
            _queue_ends(affected, old_att)
        _normalize(wires, junctions, affected)
        return WireGraph(tuple(wires), tuple(junctions))

    def add_junction(
        self,
        pos: tuple[float, float],
        junction_id: str | None = None,
        net_label: str = "",
    ) -> WireGraph:
        """Add a junction object (position snapped to the grid). It starts with no wires."""
        if junction_id is None:
            junction_id = self.new_junction_id()
        elif self.has_junction(junction_id):
            raise WireGraphError(f"Junction {junction_id} already exists.")
        return WireGraph(
            self.wires,
            self.junctions
            + (Junction(junction_id, snap_px(pos), net_label=str(net_label or "").strip()),),
        )

    def split_wire_at(
        self,
        wire_id: str,
        pos: tuple[float, float],
        *,
        junction_id: str | None = None,
        hints_before: int = 0,
    ) -> SplitResult:
        """Split a wire in two at a junction.

        The wire `a -> b` becomes `a -> J` (keeps the old wire id) and `J -> b`
        (gets the lowest free wire id). The first `hints_before` waypoints stay
        with the first half, the rest go to the second half. If `junction_id` names
        an existing junction it is reused (e.g. a junction shared by two crossing
        wires); otherwise a new junction is created at `pos`.
        """
        old = self.wire(wire_id)
        junctions = list(self.junctions)
        if junction_id is None or not self.has_junction(junction_id):
            junction_id = junction_id or self.new_junction_id()
            junctions.append(Junction(junction_id, snap_px(pos)))
        ref = JunctionRef(junction_id)
        if old.touches(ref):
            raise WireGraphError("A wire cannot be split at a junction it already ends on.")
        if not 0 <= hints_before <= len(old.hints):
            raise WireGraphError("hints_before is outside the wire's waypoint list.")
        wires = list(self.wires)
        idx = wires.index(old)
        first = Wire(
            old.id,
            old.end_a,
            ref,
            old.hints[:hints_before],
            net_label=old.net_label,
            color=old.color,
        )
        second_id = _lowest_free_id("W", (w.id for w in wires))
        second = Wire(second_id, ref, old.end_b, old.hints[hints_before:], color=old.color)
        wires[idx] = first
        dup = _find_duplicate(wires, second.end_a, second.end_b)
        if dup is not None:
            second_id = wires[dup].id  # an identical wire already exists: keep that one
        else:
            wires.insert(idx + 1, second)
        return SplitResult(WireGraph(tuple(wires), tuple(junctions)), junction_id, old.id, second_id)

    def remove_junction(self, junction_id: str) -> WireGraph:
        """Remove a junction object. Its wires stay, with FreeEnds where it was."""
        junc = self.junction(junction_id)
        ref = JunctionRef(junction_id)
        free = FreeEnd(*junc.pos)
        converted: list[Wire] = []
        for w in self.wires:
            if w.touches(ref):
                new_a = free if w.end_a == ref else w.end_a
                new_b = free if w.end_b == ref else w.end_b
                converted.append(Wire(w.id, new_a, new_b, w.hints, net_label=w.net_label, color=w.color))
            else:
                converted.append(w)
        # Moving the ends to a FreeEnd can make a wire pointless or identical to
        # another one; drop those (first one wins) and let neighbours re-check.
        wires: list[Wire] = []
        affected: list[str] = []
        for w in converted:
            if w.end_a == w.end_b or _find_duplicate(wires, w.end_a, w.end_b) is not None:
                _queue_ends(affected, w.end_a, w.end_b)
            else:
                wires.append(w)
        junctions = [j for j in self.junctions if j.id != junction_id]
        _normalize(wires, junctions, affected)
        return WireGraph(tuple(wires), tuple(junctions))

    def insert_component_inline(
        self,
        wire_id: str,
        term_a: TerminalRef,
        term_b: TerminalRef,
        *,
        hints_a: Iterable[tuple[float, float]] = (),
        hints_b: Iterable[tuple[float, float]] = (),
        second_wire_id: str | None = None,
    ) -> WireGraph:
        """Split `wire_id` (`end_a -> end_b`) around a 2-terminal component (`term_a`, `term_b`)."""
        if term_a == term_b:
            raise WireGraphError("Inline component insertion requires two distinct terminals.")
        old = self.wire(wire_id)
        remaining = [w for w in self.wires if w.id != old.id]
        idx = self.wires.index(old)
        inserted: list[Wire] = []
        if old.end_a != term_a and _find_duplicate(remaining, old.end_a, term_a) is None:
            inserted.append(Wire(old.id, old.end_a, term_a, _snap_hints(hints_a), net_label=old.net_label, color=old.color))
        with_first = remaining + inserted
        if term_b != old.end_b and _find_duplicate(with_first, term_b, old.end_b) is None:
            if second_wire_id is None:
                second_id = _lowest_free_id("W", (w.id for w in with_first))
            else:
                if any(w.id == second_wire_id for w in with_first):
                    raise WireGraphError(f"Wire id {second_wire_id!r} already exists.")
                second_id = second_wire_id
            inserted.append(Wire(second_id, term_b, old.end_b, _snap_hints(hints_b), color=old.color))
        new_wires = list(self.wires)
        new_wires[idx : idx + 1] = inserted
        junctions = list(self.junctions)
        affected = [att.id for att in (old.end_a, old.end_b) if isinstance(att, JunctionRef)]
        if affected:
            _normalize(new_wires, junctions, affected)
        return WireGraph(tuple(new_wires), tuple(junctions))

    def collapse_junction(self, junction_id: str) -> WireGraph:
        """Merge a degree<=2 junction back into one wire, or remove a degree>=3 junction."""
        self.junction(junction_id)
        if self.junction_degree(junction_id) >= 3:
            return self.remove_junction(junction_id)
        wires = list(self.wires)
        junctions = list(self.junctions)
        _normalize(wires, junctions, [junction_id])
        return WireGraph(tuple(wires), tuple(junctions))

    def move_junction(
        self, junction_id: str, new_pos: tuple[float, float]
    ) -> WireGraph:
        """Move `junction_id` to snapped `new_pos` and clear stale hints on incident wires."""
        old_j = self.junction(junction_id)
        pt = snap_px(new_pos)
        if pt == old_j.pos:
            return self
        ref = JunctionRef(junction_id)
        junctions = tuple(
            Junction(junction_id, pt, net_label=old_j.net_label)
            if j.id == junction_id
            else j
            for j in self.junctions
        )
        wires = tuple(
            Wire(w.id, w.end_a, w.end_b, (), net_label=w.net_label, color=w.color)
            if (w.hints and w.touches(ref))
            else w
            for w in self.wires
        )
        return WireGraph(wires=wires, junctions=junctions)

    def remove_component(self, component: str) -> WireGraph:
        """Delete every wire attached to `component`, then clean up the junctions."""
        wires: list[Wire] = []
        affected: list[str] = []
        for w in self.wires:
            on_part = any(
                isinstance(e, TerminalRef) and e.component == component
                for e in (w.end_a, w.end_b)
            )
            if on_part:
                _queue_ends(affected, w.end_a, w.end_b)
            else:
                wires.append(w)
        junctions = list(self.junctions)
        _normalize(wires, junctions, affected)
        return WireGraph(tuple(wires), tuple(junctions))

    def detach_component(
        self,
        component: str,
        terminal_positions: Mapping[tuple[str, str], tuple[int, int]],
    ) -> WireGraph:
        """Detach any wire ends on `component`, converting them to `FreeEnd` at terminal coords."""

        def _detach_end(end: Attachment) -> Attachment:
            if isinstance(end, TerminalRef) and end.component == component:
                pos = terminal_positions[(component, end.terminal)]
                return FreeEnd(*snap_px(pos))
            return end

        wires: list[Wire] = []
        affected: list[str] = []
        for w in self.wires:
            new_a = _detach_end(w.end_a)
            new_b = _detach_end(w.end_b)
            if new_a == new_b:
                _queue_ends(affected, w.end_a, w.end_b)
                continue
            if new_a != w.end_a or new_b != w.end_b:
                wires.append(Wire(w.id, new_a, new_b, w.hints, net_label=w.net_label, color=w.color))
            else:
                wires.append(w)
        junctions = list(self.junctions)
        _normalize(wires, junctions, affected)
        return WireGraph(tuple(wires), tuple(junctions))

    # --- validation ---------------------------------------------------------

    def problems(self, terminals: Mapping[str, Collection[str]] | None = None) -> list[str]:
        """List everything wrong with this graph (empty list = valid).

        `terminals` maps each existing component name to its terminal names; when
        given, attachments to missing components or terminals are reported.
        """
        found: list[str] = []
        wire_ids = [w.id for w in self.wires]
        junction_ids = [j.id for j in self.junctions]
        for wid in sorted({i for i in wire_ids if wire_ids.count(i) > 1}):
            found.append(f"Wire id {wid} is used more than once.")
        for jid in sorted({i for i in junction_ids if junction_ids.count(i) > 1}):
            found.append(f"Junction id {jid} is used more than once.")
        known_junctions = set(junction_ids)
        pairs: dict[frozenset[Attachment], str] = {}
        for w in self.wires:
            if w.end_a == w.end_b:
                found.append(f"Wire {w.id} has the same attachment on both ends.")
            key = frozenset((w.end_a, w.end_b))
            if key in pairs:
                found.append(f"Wires {pairs[key]} and {w.id} join the same two attachments.")
            else:
                pairs[key] = w.id
            for att in (w.end_a, w.end_b):
                if isinstance(att, JunctionRef) and att.id not in known_junctions:
                    found.append(f"Wire {w.id} is attached to missing junction {att.id}.")
                if isinstance(att, TerminalRef) and terminals is not None:
                    if att.component not in terminals:
                        found.append(
                            f"Wire {w.id} is attached to missing component {att.component}."
                        )
                    elif att.terminal not in terminals[att.component]:
                        found.append(
                            f"Wire {w.id} is attached to missing terminal "
                            f"{att.component}.{att.terminal}."
                        )
        return found

    def validate(self, terminals: Mapping[str, Collection[str]] | None = None) -> None:
        """Raise `WireGraphError` listing all problems, or return quietly if valid."""
        found = self.problems(terminals)
        if found:
            raise WireGraphError(" ".join(found))


@dataclass(frozen=True)
class CopiedSubgraph:
    """Immutable snapshot of copied wires and junctions for clipboard paste."""

    wires: tuple[Wire, ...]
    junctions: tuple[Junction, ...]


def extract_subgraph(
    graph: WireGraph,
    component_names: Collection[str],
    wire_ids: Collection[str],
    junction_ids: Collection[str],
    terminal_positions: Mapping[tuple[str, str], tuple[int, int]],
) -> CopiedSubgraph:
    """Extract selected/bridging wires and junctions from `graph` into a portable subgraph."""
    comp_set = set(component_names)
    seed_wires = set(wire_ids)
    junc_set = set(junction_ids)
    wire_map = {w.id: w for w in graph.wires}
    junc_map = {j.id: j for j in graph.junctions}

    def _endpoint_in_seed(att: Attachment) -> bool:
        if isinstance(att, TerminalRef):
            return att.component in comp_set
        if isinstance(att, JunctionRef):
            return att.id in junc_set
        return False

    included_wids: set[str] = {wid for wid in seed_wires if wid in wire_map}
    changed = True
    while changed:
        changed = False
        for w in graph.wires:
            if (
                w.id not in included_wids
                and _endpoint_in_seed(w.end_a)
                and _endpoint_in_seed(w.end_b)
            ):
                included_wids.add(w.id)
                changed = True
        j_incident: dict[str, set[str]] = {}
        for w in graph.wires:
            in_wires = w.id in included_wids
            for att, other in ((w.end_a, w.end_b), (w.end_b, w.end_a)):
                if isinstance(att, JunctionRef) and (
                    in_wires or _endpoint_in_seed(other)
                ):
                    j_incident.setdefault(att.id, set()).add(w.id)
        for jid, wids in j_incident.items():
            if len(wids) >= 2 and jid not in junc_set and jid in junc_map:
                junc_set.add(jid)
                changed = True

    def _project_end(att: Attachment) -> Attachment:
        if isinstance(att, TerminalRef):
            if att.component in comp_set:
                return att
            pos = terminal_positions.get((att.component, att.terminal), (0, 0))
            return FreeEnd(*pos)
        if isinstance(att, JunctionRef):
            if att.id in junc_set and att.id in junc_map:
                return att
            j = junc_map.get(att.id)
            return FreeEnd(*j.pos) if j is not None else FreeEnd(0, 0)
        return att

    copied_wires = tuple(
        Wire(
            w.id,
            _project_end(w.end_a),
            _project_end(w.end_b),
            w.hints,
            net_label=w.net_label,
            color=w.color,
        )
        for w in graph.wires
        if w.id in included_wids
    )
    copied_juncs = tuple(j for j in graph.junctions if j.id in junc_set)
    return CopiedSubgraph(wires=copied_wires, junctions=copied_juncs)


def paste_subgraph(
    graph: WireGraph,
    subgraph: CopiedSubgraph,
    component_name_map: Mapping[str, str],
    offset_px: tuple[int, int],
) -> tuple[WireGraph, list[str], list[str]]:
    """Paste `subgraph` into `graph` shifted by `offset_px`, returning `(graph, wire_ids, junction_ids)`."""
    dx, dy = int(offset_px[0]), int(offset_px[1])
    working = graph
    junc_id_map: dict[str, str] = {}
    new_junction_ids: list[str] = []
    for j in subgraph.junctions:
        new_jid = working.new_junction_id()
        junc_id_map[j.id] = new_jid
        new_junction_ids.append(new_jid)
        working = working.add_junction(
            (j.pos[0] + dx, j.pos[1] + dy),
            junction_id=new_jid,
            net_label=j.net_label,
        )

    def _remap_end(att: Attachment) -> Attachment:
        if isinstance(att, TerminalRef):
            mapped_comp = component_name_map.get(att.component)
            if mapped_comp is not None:
                return TerminalRef(mapped_comp, att.terminal)
            return FreeEnd(0, 0)
        if isinstance(att, JunctionRef):
            mapped_j = junc_id_map.get(att.id)
            if mapped_j is not None:
                return JunctionRef(mapped_j)
            return FreeEnd(0, 0)
        return FreeEnd(att.x + dx, att.y + dy)

    new_wire_ids: list[str] = []
    for w in subgraph.wires:
        att_a = _remap_end(w.end_a)
        att_b = _remap_end(w.end_b)
        if att_a == att_b:
            continue
        new_hints = tuple((hx + dx, hy + dy) for hx, hy in w.hints)
        new_wid = working.new_wire_id()
        new_wire_ids.append(new_wid)
        working = working.add_wire(
            att_a,
            att_b,
            hints=new_hints,
            wire_id=new_wid,
            net_label=w.net_label,
            color=w.color,
        )

    return working, new_wire_ids, new_junction_ids

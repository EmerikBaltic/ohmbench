"""Qt-free plain-English diagnostic translator for ngspice solver logs."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import TYPE_CHECKING, Iterable, Mapping, Optional, Sequence

if TYPE_CHECKING:
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.simulation_session import ProblemDiagnostic

_SINGULAR_RE = re.compile(
    r"singular\s+matrix:\s*check\s+nodes?\s+([^\s,]+)(?:\s+and\s+([^\s,]+))?",
    re.IGNORECASE,
)
_UNKNOWN_SUBCKT_RE = re.compile(r"unknown\s+subckt:\s*(.+)", re.IGNORECASE)
_MISSING_MODEL_RE = re.compile(
    r"(?:unable\s+to\s+find\s+definition\s+of\s+model|could\s+not\s+find\s+a\s+valid\s+modelname)\s*[:\s\"']*([A-Za-z0-9_.$:\-]+)",
    re.IGNORECASE,
)
_TROUBLE_INST_RE = re.compile(
    r"trouble\s+with\s+(?:([A-Za-z0-9_.$:\-]+)-instance\s*([^\s:;]+)?|node\s+[\"']?([^\s\"',]+)[\"']?)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class DiagnosticItem:
    """Plain-English ngspice error or warning with mapped Ohmbench identifiers."""

    code: str
    severity: str  # "error" or "warning"
    title: str
    message: str
    suggestion: str = ""
    raw_spice_error: str = ""
    component_names: tuple[str, ...] = ()
    nodes: tuple[str, ...] = ()
    wire_ids: tuple[str, ...] = ()

    def to_problem_diagnostic(self) -> "ProblemDiagnostic":
        from circuitsim.engine.simulation_session import ProblemDiagnostic

        full_msg = f"{self.title}: {self.message}" if self.title and not self.message.startswith(self.title) else self.message
        if self.suggestion and self.suggestion not in full_msg:
            full_msg = f"{full_msg} {self.suggestion}"
        return ProblemDiagnostic(
            code=self.code,
            severity=self.severity,
            message=full_msg.strip(),
            component_names=self.component_names,
            wire_ids=self.wire_ids,
            nodes=self.nodes,
        )


def _normalize_token(token: str) -> str:
    return token.strip().strip("\"'.,;()").lower()


def _build_node_lookup(
    spice_to_ohm_node: Optional[Mapping[str, str]],
    circuit: Optional["Circuit"],
) -> dict[str, str]:
    lookup: dict[str, str] = {}
    if spice_to_ohm_node:
        for sp, ohm in spice_to_ohm_node.items():
            lookup[_normalize_token(sp)] = str(ohm)
    if circuit is not None:
        try:
            comps = list(circuit.flat_components())
        except Exception:
            comps = list(circuit.components)
        for comp in comps:
            for node in getattr(comp, "nodes", ()):
                n_str = str(node)
                lookup.setdefault(n_str.lower(), n_str)
                san = re.sub(r"[^a-z0-9_]", "_", n_str.lower())
                lookup.setdefault(san, n_str)
                if san and san[0].isdigit():
                    lookup.setdefault(f"n_{san}", n_str)
    return lookup


def _build_component_lookup(
    spice_to_ohm_component: Optional[Mapping[str, str]],
    circuit: Optional["Circuit"],
) -> dict[str, str]:
    lookup: dict[str, str] = {}
    if spice_to_ohm_component:
        for sp, ohm in spice_to_ohm_component.items():
            lookup[_normalize_token(sp)] = str(ohm)
    if circuit is not None:
        try:
            comps = list(circuit.flat_components())
        except Exception:
            comps = list(circuit.components)
        for comp in comps:
            name = str(comp.name)
            san = re.sub(r"[^a-z0-9_]", "_", name.lower())
            lookup.setdefault(name.lower(), name)
            lookup.setdefault(san, name)
            for prefix in ("x_", "v_", "r_", "c_", "l_", "d_", "q_", "m_", "b_", "e_", "g_", "x", "v"):
                lookup.setdefault(f"{prefix}{san}", name)
    return lookup


def _resolve_component(
    raw_token: str,
    comp_lookup: Mapping[str, str],
) -> Optional[str]:
    tok = _normalize_token(raw_token)
    if not tok:
        return None
    if "#" in tok:
        tok = tok.split("#", 1)[0]
    for sep in (":", "."):
        head = tok.split(sep, 1)[0]
        if head in comp_lookup:
            return comp_lookup[head]
    if tok in comp_lookup:
        return comp_lookup[tok]
    # Try stripping trailing "-instance"
    if tok.endswith("-instance"):
        base = tok[:-9]
        if base in comp_lookup:
            return comp_lookup[base]
    # Try matching common ngspice card shapes (e.g. v_am_am1, x_u1, q1)
    for key, ohm_name in comp_lookup.items():
        if tok == key or tok.startswith(f"{key}:") or tok.startswith(f"{key}."):
            return ohm_name
    return None


def _resolve_node(
    raw_token: str,
    node_lookup: Mapping[str, str],
    comp_lookup: Mapping[str, str],
) -> tuple[Optional[str], Optional[str]]:
    """Return `(ohm_node_or_none, ohm_component_or_none)` from an ngspice token."""
    tok = _normalize_token(raw_token)
    if not tok:
        return None, None
    if tok.endswith("#branch"):
        return None, _resolve_component(tok, comp_lookup)
    if tok in node_lookup:
        return node_lookup[tok], None
    if ":" in tok or "." in tok:
        comp = _resolve_component(tok, comp_lookup)
        tail = re.split(r"[:.]", tok)[-1]
        if tail in node_lookup:
            return node_lookup[tail], comp
        return None, comp
    return tok if tok not in {"0", "gnd"} else "0", None


def _components_touching_nodes(
    circuit: Optional["Circuit"],
    nodes: Iterable[str],
) -> tuple[str, ...]:
    if circuit is None:
        return ()
    target = {str(n) for n in nodes if str(n) != "0"}
    if not target:
        return ()
    found: list[str] = []
    try:
        comps = list(circuit.flat_components())
    except Exception:
        comps = list(circuit.components)
    for comp in comps:
        comp_nodes = {str(n) for n in getattr(comp, "nodes", ())}
        if comp_nodes & target and comp.name not in found:
            found.append(comp.name)
    return tuple(found)


def _extract_components_in_text(text: str, comp_lookup: Mapping[str, str]) -> tuple[str, ...]:
    found: list[str] = []
    for raw in re.findall(r"[A-Za-z0-9_.$:#\-]+", text):
        resolved = _resolve_component(raw, comp_lookup)
        if resolved and resolved not in found:
            found.append(resolved)
    return tuple(found)


def translate_ngspice_errors(
    log_lines: Sequence[str] | str,
    *,
    spice_to_ohm_node: Optional[Mapping[str, str]] = None,
    spice_to_ohm_component: Optional[Mapping[str, str]] = None,
    circuit: Optional["Circuit"] = None,
) -> list[DiagnosticItem]:
    """Translate raw ngspice stdout/stderr messages into structured plain-English diagnostics."""
    if isinstance(log_lines, str):
        lines = [ln.strip() for ln in log_lines.splitlines() if ln.strip()]
    else:
        lines = [str(ln).strip() for ln in log_lines if str(ln).strip()]

    if not lines:
        return []

    node_lookup = _build_node_lookup(spice_to_ohm_node, circuit)
    comp_lookup = _build_component_lookup(spice_to_ohm_component, circuit)
    joined = "\n".join(lines)
    items: list[DiagnosticItem] = []
    seen_keys: set[tuple[str, tuple[str, ...], tuple[str, ...]]] = set()

    def add_item(item: DiagnosticItem) -> None:
        key = (item.code, item.nodes, item.component_names)
        if key not in seen_keys:
            seen_keys.add(key)
            items.append(item)

    # 1. Inspect line-by-line specific diagnostics in priority order.
    for ln in lines:
        low = ln.lower()

        # 1a. Voltage source / inductor loop via #branch singular check or explicit loop error
        sing = _SINGULAR_RE.search(ln)
        if sing:
            raw_tokens = [tok for tok in (sing.group(1), sing.group(2)) if tok]
            if any("#branch" in t.lower() for t in raw_tokens):
                comps = tuple(
                    dict.fromkeys(
                        c for t in raw_tokens if (c := _resolve_component(t, comp_lookup))
                    )
                )
                comp_desc = ", ".join(comps) if comps else "ideal voltage sources / inductors"
                add_item(
                    DiagnosticItem(
                        code="ngspice_voltage_loop",
                        severity="error",
                        title="Conflicting Voltage Source or Inductor Loop",
                        message=(
                            f"Ideal voltage loop detected involving {comp_desc} "
                            f"(zero-ohm sources or inductors in parallel create an over-defined matrix)."
                        ),
                        suggestion="Insert a small series resistor (10 mΩ–1 Ω) in series with one branch.",
                        raw_spice_error=ln,
                        component_names=comps,
                    )
                )
                continue

            # 1b. Floating node / singular matrix check node
            mapped_nodes: list[str] = []
            mapped_comps: list[str] = []
            for t in raw_tokens:
                nd, cp = _resolve_node(t, node_lookup, comp_lookup)
                if nd and nd != "0" and nd not in mapped_nodes:
                    mapped_nodes.append(nd)
                if cp and cp not in mapped_comps:
                    mapped_comps.append(cp)
            for c_touch in _components_touching_nodes(circuit, mapped_nodes):
                if c_touch not in mapped_comps:
                    mapped_comps.append(c_touch)
            node_desc = ", ".join(mapped_nodes) if mapped_nodes else ", ".join(raw_tokens)
            add_item(
                DiagnosticItem(
                    code="ngspice_floating_node",
                    severity="error",
                    title="Floating Node / No DC Path to Ground",
                    message=(
                        f"Node {node_desc} is floating with no DC conductive path to Ground (0 V), "
                        f"making the circuit matrix singular."
                    ),
                    suggestion="Connect a Ground symbol or add a high-value bleed resistor (e.g. 10 MΩ) to Ground.",
                    raw_spice_error=ln,
                    nodes=tuple(mapped_nodes),
                    component_names=tuple(mapped_comps),
                )
            )
            continue

        if "voltage source" in low and "loop" in low or "inductor" in low and "loop" in low or "over-defined" in low:
            comps = _extract_components_in_text(ln, comp_lookup)
            add_item(
                DiagnosticItem(
                    code="ngspice_voltage_loop",
                    severity="error",
                    title="Conflicting Voltage Source or Inductor Loop",
                    message="Two or more zero-impedance voltage sources or inductors form a short/loop.",
                    suggestion="Insert a small series resistor (e.g. 10 mΩ–1 Ω) to break the ideal loop.",
                    raw_spice_error=ln,
                    component_names=comps,
                )
            )
            continue

        if "no dc path to ground" in low or "floating" in low:
            comps = _extract_components_in_text(ln, comp_lookup)
            add_item(
                DiagnosticItem(
                    code="ngspice_floating_node",
                    severity="error",
                    title="Floating Node / No DC Path to Ground",
                    message="One or more circuit nodes lack a DC path to Ground (0 V).",
                    suggestion="Ensure Ground is connected or add a 10 MΩ DC bleed resistor across series capacitors.",
                    raw_spice_error=ln,
                    component_names=comps,
                )
            )
            continue

        # 2. Undefined subcircuit or missing .MODEL
        sub_m = _UNKNOWN_SUBCKT_RE.search(ln)
        mod_m = _MISSING_MODEL_RE.search(ln)
        if sub_m or mod_m:
            comps = _extract_components_in_text(ln, comp_lookup)
            target_sym = (
                sub_m.group(1).strip().split()[-1]
                if sub_m
                else (mod_m.group(1).strip() if mod_m else "unknown")
            )
            where = f" on {', '.join(comps)}" if comps else ""
            add_item(
                DiagnosticItem(
                    code="ngspice_missing_model",
                    severity="error",
                    title="Missing SPICE Subcircuit or Device Model",
                    message=(
                        f"Undefined SPICE model/subcircuit '{target_sym}'{where}. "
                        f"A helper `.SUBCKT` or `.MODEL` referenced by the chip netlist is missing."
                    ),
                    suggestion="Re-import the complete vendor `.lib` file or append the missing `.SUBCKT`/`.MODEL` definition.",
                    raw_spice_error=ln,
                    component_names=comps,
                )
            )
            continue

        # 3. Timestep too small / transient non-convergence
        if "timestep too small" in low or ("trouble with" in low and ("instance" in low or "node" in low)):
            tr_m = _TROUBLE_INST_RE.search(ln)
            comps = list(_extract_components_in_text(ln, comp_lookup))
            nodes: list[str] = []
            if tr_m:
                inst_tok = tr_m.group(1) or tr_m.group(2)
                node_tok = tr_m.group(3)
                if inst_tok:
                    cp = _resolve_component(inst_tok, comp_lookup)
                    if cp and cp not in comps:
                        comps.append(cp)
                if node_tok:
                    nd, cp = _resolve_node(node_tok, node_lookup, comp_lookup)
                    if nd and nd not in nodes:
                        nodes.append(nd)
                    if cp and cp not in comps:
                        comps.append(cp)
            where = (
                f" near {', '.join(comps)}"
                if comps
                else (f" at node {', '.join(nodes)}" if nodes else "")
            )
            add_item(
                DiagnosticItem(
                    code="ngspice_timestep_too_small",
                    severity="error",
                    title="Transient Timestep Too Small (Convergence Failure)",
                    message=(
                        f"ngspice could not converge across a steep switching edge or nonlinear model{where}."
                    ),
                    suggestion="Add a small parasitic series resistor (1 Ω) / snubber capacitor (10 pF), or soften zero-ns pulse edges.",
                    raw_spice_error=ln,
                    component_names=tuple(comps),
                    nodes=tuple(nodes),
                )
            )
            continue

        # 4. DC operating point / gmin stepping / source stepping failures
        if any(
            kw in low
            for kw in (
                "no convergence in dc operating point",
                "too many iterations without convergence",
                "gmin stepping failed",
                "source stepping failed",
                "optran failed",
                "dcop failed",
            )
        ):
            comps = _extract_components_in_text(joined, comp_lookup)
            add_item(
                DiagnosticItem(
                    code="ngspice_dc_convergence",
                    severity="error",
                    title="DC Operating Point Did Not Converge",
                    message=(
                        "ngspice failed to find a steady-state DC operating point "
                        "(common with unpowered IC rails, ideal positive feedback, or bistable latches)."
                    ),
                    suggestion="Verify VCC/GND power pins on custom chips and add realistic series/pull-down resistors.",
                    raw_spice_error=ln,
                    component_names=comps,
                )
            )
            continue

        # 5. Pin-count mismatch or SPICE syntax / parameter error
        if any(
            kw in low
            for kw in (
                "too few nodes",
                "too many nodes",
                "numparam",
                "syntax error",
                "unknown parameter",
                "mismatch",
            )
        ):
            comps = _extract_components_in_text(ln, comp_lookup)
            add_item(
                DiagnosticItem(
                    code="ngspice_syntax_or_pins",
                    severity="error",
                    title="SPICE Subcircuit Pin Count or Syntax Error",
                    message=(
                        "The SPICE `.SUBCKT` pin count, `.MODEL` parameter, or netlist syntax could not be parsed."
                    ),
                    suggestion="Open `View / Edit SPICE .SUBCKT...` and verify pin count and unencrypted SPICE syntax.",
                    raw_spice_error=ln,
                    component_names=comps,
                )
            )
            continue

    # If trouble line appeared AFTER timestep line, merge into one item cleanly if already present;
    # otherwise fall back if any explicit error text was emitted.
    if not items:
        error_lines = [
            ln
            for ln in lines
            if any(k in ln.lower() for k in ("error", "fatal", "abort", "failed", "cannot", "invalid"))
        ]
        summary_ln = error_lines[0] if error_lines else lines[0]
        comps = _extract_components_in_text("\n".join(error_lines or lines), comp_lookup)
        items.append(
            DiagnosticItem(
                code="ngspice_execution_error",
                severity="error",
                title="SPICE Simulation Error",
                message=f"ngspice reported an error while simulating the circuit: {summary_ln}",
                suggestion="Inspect the referenced component connections, supplies, and `.SUBCKT` model parameters.",
                raw_spice_error=summary_ln,
                component_names=comps,
            )
        )

    return items


__all__ = [
    "DiagnosticItem",
    "translate_ngspice_errors",
]

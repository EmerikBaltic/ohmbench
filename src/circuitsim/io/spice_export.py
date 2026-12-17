"""Qt-free standard SPICE netlist (.cir / .sp) exporter for Ohmbench schematics."""

from __future__ import annotations

import math
import os
from pathlib import Path
import re
from typing import Any

from circuitsim.components import (
    ACVoltageSource,
    Ammeter,
    BJTBase,
    Buzzer,
    Capacitor,
    CenterTapTransformer,
    ChipPin,
    Comparator,
    CustomChip,
    CustomChipDefinition,
    DCCurrentSource,
    DCMotor,
    DCVoltageSource,
    DigitalSequentialBlock,
    Diode,
    FunctionGenerator,
    Fuse,
    Ground,
    Inductor,
    LED,
    Lightbulb,
    LogicGate,
    LogicProbe,
    MCUBlock,
    MOSFETBase,
    NE555,
    OpAmp,
    Oscilloscope,
    Potentiometer,
    PushButton,
    Resistor,
    RLCMeter,
    SPDTRelay,
    SPDTSwitch,
    Switch,
    Transformer,
    Voltmeter,
    ZenerDiode,
)
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.spice_security import (
    sanitize_spice_comment,
    sanitize_spice_identifier,
    validate_spice_deck_lines,
    validate_spice_subckt_text,
)

_SPICE_SCALE_TABLE: tuple[tuple[float, str], ...] = (
    (1e12, "T"),
    (1e9, "G"),
    (1e6, "MEG"),
    (1e3, "k"),
    (1.0, ""),
    (1e-3, "m"),
    (1e-6, "u"),
    (1e-9, "n"),
    (1e-12, "p"),
    (1e-15, "f"),
)

_AUTO_NODE_RE = re.compile(r"^N\d+$", re.IGNORECASE)


def format_spice_value(value: float) -> str:
    """Format a scalar number using standard SPICE suffixes (`MEG` for mega, `m` for milli)."""
    val = float(value)
    if not math.isfinite(val):
        return "0"
    if abs(val) < 1e-18:
        return "0"
    sign = "-" if val < 0.0 else ""
    mag = abs(val)
    for threshold, suffix in _SPICE_SCALE_TABLE:
        if mag >= threshold * (1.0 - 1e-12):
            scaled = mag / threshold
            txt = f"{scaled:.6g}"
            return f"{sign}{txt}{suffix}"
    return f"{val:.6g}"


def _resolve_circuit_and_labels(scene_or_graph: Any) -> tuple[Circuit, set[str]]:
    """Duck-type accept `Circuit`, `CircuitScene`, `CircuitDocumentV2`, or `(WireGraph, placed)`."""
    explicit_labels: set[str] = set()

    if isinstance(scene_or_graph, Circuit):
        for comp in scene_or_graph.flat_components():
            for n in comp.nodes:
                if n != "0" and not _AUTO_NODE_RE.match(n):
                    explicit_labels.add(n)
        return scene_or_graph, explicit_labels

    # CircuitScene (duck-typed cleanly without importing PySide6)
    if hasattr(scene_or_graph, "extract_connectivity_result"):
        conn = scene_or_graph.extract_connectivity_result()
        wg = getattr(scene_or_graph, "wire_graph", None)
        if wg is not None:
            for w in getattr(wg, "wires", ()):
                lbl = str(getattr(w, "net_label", "") or "").strip()
                if lbl:
                    explicit_labels.add(lbl)
            for j in getattr(wg, "junctions", ()):
                lbl = str(getattr(j, "net_label", "") or "").strip()
                if lbl:
                    explicit_labels.add(lbl)
        return conn.circuit, explicit_labels

    # CircuitDocumentV2 or (WireGraph, placed)
    from circuitsim.wiring.netlist import build_netlist_from_wire_graph

    if hasattr(scene_or_graph, "graph") and hasattr(scene_or_graph, "placed"):
        graph = scene_or_graph.graph
        placed = scene_or_graph.placed
    elif isinstance(scene_or_graph, (tuple, list)) and len(scene_or_graph) == 2:
        graph, placed = scene_or_graph
    else:
        raise TypeError(
            f"Expected Circuit, CircuitScene, CircuitDocumentV2, or (WireGraph, placed), got {type(scene_or_graph)!r}"
        )

    for w in getattr(graph, "wires", ()):
        lbl = str(getattr(w, "net_label", "") or "").strip()
        if lbl:
            explicit_labels.add(lbl)
    for j in getattr(graph, "junctions", ()):
        lbl = str(getattr(j, "net_label", "") or "").strip()
        if lbl:
            explicit_labels.add(lbl)
    specs = [getattr(p, "component", p) for p in placed]
    nl = build_netlist_from_wire_graph(graph, specs)
    return nl.circuit, explicit_labels


def _spice_card_name(prefix: str, comp_name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_]", "_", comp_name)
    if clean.upper().startswith(prefix.upper()):
        return clean
    return f"{prefix}{clean}"


def export_to_spice_netlist(
    scene_or_graph: Any,
    title: str = "Ohmbench Circuit",
    *,
    output_path: str | os.PathLike[str] | None = None,
) -> str:
    """Export an Ohmbench circuit/schematic into a standard SPICE `.cir` netlist string."""
    circuit, explicit_labels = _resolve_circuit_and_labels(scene_or_graph)

    # Map nodes: Ground -> "0", preserve named labels, unnamed -> N001, N002, ...
    top_comps = [c for c in circuit.components if not isinstance(c, ChipPin)]
    has_custom_chips = any(isinstance(c, CustomChip) for c in top_comps)
    # Use top-level components when CustomChips are present so hierarchy stays .SUBCKT/XU...
    export_comps = top_comps if has_custom_chips else circuit.flat_components()

    grounded = circuit.grounded_nodes()
    node_map: dict[str, str] = {g: "0" for g in grounded}
    used_names: set[str] = {"0"}
    unnamed_order: list[str] = []

    for comp in export_comps:
        if isinstance(comp, ChipPin):
            continue
        for raw_n in comp.nodes:
            if raw_n in node_map:
                continue
            if raw_n in explicit_labels or (not _AUTO_NODE_RE.match(raw_n) and raw_n != "0"):
                if raw_n.upper() == "GND":
                    node_map[raw_n] = "0"
                else:
                    node_map[raw_n] = raw_n
                    used_names.add(raw_n)
            elif raw_n not in unnamed_order:
                unnamed_order.append(raw_n)

    next_num = 1
    for raw_n in unnamed_order:
        while f"N{next_num:03d}" in used_names:
            next_num += 1
        mapped = f"N{next_num:03d}"
        next_num += 1
        used_names.add(mapped)
        node_map[raw_n] = mapped

    def n_str(raw_n: str) -> str:
        mapped = node_map.get(raw_n, "0" if raw_n in grounded else raw_n)
        return "0" if mapped == "0" else sanitize_spice_identifier(mapped, fallback="N0")

    lines: list[str] = [
        f"* {sanitize_spice_comment(title, fallback='Ohmbench Circuit')}",
        "* Exported from Ohmbench",
    ]
    model_cards: list[str] = []
    seen_models: set[str] = set()
    subckt_defs: dict[str, CustomChipDefinition] = {}

    def _emit_comps(comps: Any, resolve_node: Any) -> list[str]:
        out_lines: list[str] = []
        for comp in comps:
            if isinstance(comp, (Ground, ChipPin)):
                continue
            if isinstance(comp, CustomChip):
                if getattr(comp.definition, "backend", "ohmbench") == "spice_subckt":
                    raw_sub = (
                        comp.definition.spice_subckt_name
                        or re.sub(r"[^A-Za-z0-9_]", "_", comp.chip_id or comp.definition.chip_id).upper()
                    )
                else:
                    raw_sub = re.sub(r"[^A-Za-z0-9_]", "_", comp.chip_id or comp.definition.chip_id).upper()
                sub_name = sanitize_spice_identifier(raw_sub, fallback="CHIP")
                subckt_defs.setdefault(sub_name, comp.definition)
                xname = _spice_card_name("X", comp.name)
                pin_nodes = " ".join(resolve_node(n) for n in comp.nodes)
                out_lines.append(f"{xname} {pin_nodes} {sub_name}")
            elif isinstance(comp, Resistor):
                cname = _spice_card_name("R", comp.name)
                out_lines.append(f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(comp.resistance)}")
            elif isinstance(comp, Potentiometer):
                r_tot = comp.resistance
                r_aw = max(1e-3, r_tot * comp.alpha)
                r_wb = max(1e-3, r_tot * (1.0 - comp.alpha))
                base = re.sub(r"[^A-Za-z0-9_]", "_", comp.name)
                out_lines.append(f"R{base}_AW {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(r_aw)}")
                out_lines.append(f"R{base}_WB {resolve_node(comp.nodes[1])} {resolve_node(comp.nodes[2])} {format_spice_value(r_wb)}")
            elif isinstance(comp, Capacitor):
                cname = _spice_card_name("C", comp.name)
                ic_txt = f" IC={format_spice_value(comp.initial_voltage)}" if abs(comp.initial_voltage) > 0.0 else ""
                out_lines.append(f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(comp.capacitance)}{ic_txt}")
            elif isinstance(comp, Inductor):
                cname = _spice_card_name("L", comp.name)
                ic_txt = f" IC={format_spice_value(comp.initial_current)}" if abs(comp.initial_current) > 0.0 else ""
                out_lines.append(f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(comp.inductance)}{ic_txt}")
            elif isinstance(comp, DCVoltageSource):
                cname = _spice_card_name("V", comp.name)
                out_lines.append(f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} DC {format_spice_value(comp.dc_voltage)}")
            elif isinstance(comp, FunctionGenerator):
                cname = _spice_card_name("V", comp.name)
                safe_name = sanitize_spice_comment(comp.name, fallback="FG")
                if not comp.output_enabled:
                    out_lines.append(f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} DC 0 ; {safe_name} OUTPUT OFF")
                else:
                    out_lines.append(
                        f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} "
                        f"SIN({format_spice_value(comp.dc_offset)} {format_spice_value(comp.amplitude)} {format_spice_value(comp.frequency)}) "
                        f"; {safe_name} {sanitize_spice_comment(comp.waveform.value)} Zout={format_spice_value(comp.output_impedance)}Ohm"
                    )
            elif isinstance(comp, ACVoltageSource):
                cname = _spice_card_name("V", comp.name)
                out_lines.append(
                    f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} "
                    f"SIN({format_spice_value(comp.dc_offset)} {format_spice_value(comp.amplitude)} {format_spice_value(comp.frequency)})"
                )
            elif isinstance(comp, DCCurrentSource):
                cname = _spice_card_name("I", comp.name)
                out_lines.append(f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} DC {format_spice_value(comp.dc_current)}")
            elif isinstance(comp, Switch):
                r_eq = comp.r_on if comp.closed else comp.r_off
                cname = _spice_card_name("R", f"SW_{comp.name}")
                safe_name = sanitize_spice_comment(comp.name, fallback="SW")
                out_lines.append(
                    f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(r_eq)} ; Switch {safe_name} ({'ON' if comp.closed else 'OFF'})"
                )
            elif isinstance(comp, PushButton):
                cname = _spice_card_name("R", f"PB_{comp.name}")
                safe_name = sanitize_spice_comment(comp.name, fallback="PB")
                out_lines.append(
                    f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(comp.effective_resistance)} ; PushButton {safe_name} {sanitize_spice_comment(comp.contact_type)} ({'CLOSED' if comp.is_closed else 'OPEN'})"
                )
            elif isinstance(comp, SPDTSwitch):
                c_a = _spice_card_name("R", f"SWA_{comp.name}")
                c_b = _spice_card_name("R", f"SWB_{comp.name}")
                safe_name = sanitize_spice_comment(comp.name, fallback="SPDT")
                out_lines.append(
                    f"{c_a} {resolve_node(comp.node_com)} {resolve_node(comp.node_a)} {format_spice_value(comp.r_ab)} ; SPDT {safe_name} COM->A"
                )
                out_lines.append(
                    f"{c_b} {resolve_node(comp.node_com)} {resolve_node(comp.node_b)} {format_spice_value(comp.r_ac)} ; SPDT {safe_name} COM->B"
                )
            elif isinstance(comp, Fuse):
                r_eq = comp.r_blown_ohm if comp.is_blown else comp.r_on_ohm
                cname = _spice_card_name("R", f"F_{comp.name}")
                safe_name = sanitize_spice_comment(comp.name, fallback="F")
                out_lines.append(
                    f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(r_eq)} ; Fuse {safe_name} rating={format_spice_value(comp.rating_amps)}A"
                )
            elif isinstance(comp, Lightbulb):
                cname = _spice_card_name("R", f"LAMP_{comp.name}")
                safe_name = sanitize_spice_comment(comp.name, fallback="LAMP")
                out_lines.append(
                    f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(comp.r_hot)} ; Lightbulb {safe_name} ({comp.rated_power:g}W/{comp.rated_voltage:g}V)"
                )
            elif isinstance(comp, Buzzer):
                cname = _spice_card_name("R", f"BZ_{comp.name}")
                safe_name = sanitize_spice_comment(comp.name, fallback="BZ")
                out_lines.append(
                    f"{cname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(comp.r_load)} ; Buzzer {safe_name} ({comp.resonance_hz:g}Hz)"
                )
            elif isinstance(comp, DCMotor):
                rname = _spice_card_name("R", f"M_{comp.name}")
                safe_name = sanitize_spice_comment(comp.name, fallback="M")
                out_lines.append(
                    f"{rname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(comp.r_armature)} ; DCMotor {safe_name} ({comp.rated_voltage:g}V {comp.rated_rpm:g}RPM)"
                )
            elif isinstance(comp, ZenerDiode):
                dname = _spice_card_name("D", comp.name)
                mname = f"DZ_{re.sub(r'[^A-Za-z0-9_]', '_', comp.name)}"
                out_lines.append(f"{dname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {mname}")
                if mname not in seen_models:
                    seen_models.add(mname)
                    model_cards.append(f".MODEL {mname} D(IS={comp.is_sat:.4g} N={comp.n:.4g} RS={comp.rs:.4g} BV={comp.v_z:.4g})")
            elif isinstance(comp, LED):
                dname = _spice_card_name("D", comp.name)
                mname = f"DLED_{re.sub(r'[^A-Za-z0-9_]', '_', comp.name)}"
                out_lines.append(f"{dname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {mname} ; LED {sanitize_spice_comment(comp.color_name)}")
                if mname not in seen_models:
                    seen_models.add(mname)
                    model_cards.append(f".MODEL {mname} D(IS=1e-12 N=2.0)")
            elif isinstance(comp, Diode):
                dname = _spice_card_name("D", comp.name)
                raw_m = comp.model_name.strip() or f"D_{comp.name}"
                mname = f"DMOD_{re.sub(r'[^A-Za-z0-9_]', '_', raw_m)}"
                out_lines.append(f"{dname} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {mname}")
                if mname not in seen_models:
                    seen_models.add(mname)
                    model_cards.append(f".MODEL {mname} D(IS={comp.is_sat:.4g} N={comp.n:.4g} RS={comp.rs:.4g} BV={comp.bv:.4g})")
            elif isinstance(comp, BJTBase):
                qname = _spice_card_name("Q", comp.name)
                kind = "NPN" if comp.component_type == "npn_bjt" else "PNP"
                mname = f"{kind}_{re.sub(r'[^A-Za-z0-9_]', '_', comp.name)}"
                out_lines.append(f"{qname} {resolve_node(comp.nodes[1])} {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[2])} {mname}")
                if mname not in seen_models:
                    seen_models.add(mname)
                    model_cards.append(f".MODEL {mname} {kind}(BF={comp.beta_f:.4g} BR={comp.beta_r:.4g} IS={comp.i_s:.4g} VAF={comp.v_af:.4g})")
            elif isinstance(comp, MOSFETBase):
                mcard = _spice_card_name("M", comp.name)
                kind = "NMOS" if comp.component_type == "nmos" else "PMOS"
                mname = f"{kind}_{re.sub(r'[^A-Za-z0-9_]', '_', comp.name)}"
                ns = resolve_node(comp.nodes[2])
                out_lines.append(f"{mcard} {resolve_node(comp.nodes[1])} {resolve_node(comp.nodes[0])} {ns} {ns} {mname}")
                if mname not in seen_models:
                    seen_models.add(mname)
                    model_cards.append(f".MODEL {mname} {kind}(VTO={comp.v_th:.4g} KP={comp.k_p:.4g} LAMBDA={comp.lambda_:.4g})")
            elif isinstance(comp, Transformer):
                base = re.sub(r"[^A-Za-z0-9_]", "_", comp.name)
                lp = comp.l_primary_h
                ls = lp * ((comp.secondary_turns / max(comp.primary_turns, 1.0)) ** 2)
                out_lines.append(f"L{base}_P {resolve_node(comp.nodes[0])} {resolve_node(comp.nodes[1])} {format_spice_value(lp)}")
                out_lines.append(f"L{base}_S {resolve_node(comp.nodes[2])} {resolve_node(comp.nodes[3])} {format_spice_value(ls)}")
                out_lines.append(f"K{base} L{base}_P L{base}_S {comp.coupling_k:.6g}")
            elif isinstance(comp, CenterTapTransformer):
                base = re.sub(r"[^A-Za-z0-9_]", "_", comp.name)
                l_half = 0.25 * comp.l_secondary_total
                out_lines.append(f"L{base}_P {resolve_node(comp.node_p1)} {resolve_node(comp.node_p2)} {format_spice_value(comp.l_primary)}")
                out_lines.append(f"L{base}_S1 {resolve_node(comp.node_s1)} {resolve_node(comp.node_ct)} {format_spice_value(l_half)}")
                out_lines.append(f"L{base}_S2 {resolve_node(comp.node_ct)} {resolve_node(comp.node_s2)} {format_spice_value(l_half)}")
                out_lines.append(f"K{base} L{base}_P L{base}_S1 L{base}_S2 {comp.coupling_k:.6g}")
            elif isinstance(comp, Oscilloscope):
                out_lines.append(
                    f"* Oscilloscope {sanitize_spice_comment(comp.name)} CH1={resolve_node(comp.nodes[0])} CH2={resolve_node(comp.nodes[1])} "
                    f"EXT_TRIG={resolve_node(comp.nodes[2])} GND={resolve_node(comp.nodes[3])} RIN={format_spice_value(comp.r_in)}"
                )
            elif isinstance(comp, LogicProbe):
                out_lines.append(
                    f"* LogicProbe {sanitize_spice_comment(comp.name)} IN={resolve_node(comp.nodes[0])} family={sanitize_spice_comment(comp.family)} RIN={format_spice_value(comp.r_in)}"
                )
            elif isinstance(comp, (Voltmeter, Ammeter, RLCMeter)):
                r_val = comp.r_in if isinstance(comp, RLCMeter) else comp.r_internal
                out_lines.append(
                    f"* {comp.__class__.__name__} {sanitize_spice_comment(comp.name)} ({resolve_node(comp.nodes[0])}, {resolve_node(comp.nodes[1])}) R={format_spice_value(r_val)}"
                )
            elif isinstance(comp, (OpAmp, Comparator, NE555, MCUBlock, DigitalSequentialBlock, LogicGate, SPDTRelay)):
                pin_list = " ".join(resolve_node(n) for n in comp.nodes)
                out_lines.append(f"* {comp.__class__.__name__} {sanitize_spice_comment(comp.name)} nodes=[{pin_list}]")
            else:
                pin_list = " ".join(resolve_node(n) for n in comp.nodes)
                out_lines.append(f"* {sanitize_spice_comment(comp.component_type)} {sanitize_spice_comment(comp.name)} nodes=[{pin_list}]")
        return out_lines

    lines.extend(_emit_comps(export_comps, n_str))

    emitted_subckts: set[str] = set()
    while True:
        pending = [k for k in subckt_defs if k not in emitted_subckts]
        if not pending:
            break
        for sub_name in pending:
            emitted_subckts.add(sub_name)
            defn = subckt_defs[sub_name]
            if getattr(defn, "backend", "ohmbench") == "spice_subckt" and str(
                getattr(defn, "spice_subckt_text", "")
            ).strip():
                validated_sub = validate_spice_subckt_text(
                    str(defn.spice_subckt_text).strip(),
                    context=f"Export .SUBCKT {sub_name}",
                )
                lines.append("*")
                lines.extend(validated_sub.splitlines())
                continue
            sorted_pins = defn.sorted_pins()
            pin_formal = [
                f"PIN{p.pin_number}_{re.sub(r'[^A-Za-z0-9_]', '_', p.name) or p.pin_number}"
                for p in sorted_pins
            ]
            lines.append("*")
            lines.append(f".SUBCKT {sub_name} {' '.join(pin_formal)}")
            internal_data = defn.internal_circuit_data
            if isinstance(internal_data, dict) and internal_data.get("components"):
                from circuitsim.wiring.serializer import dict_to_document_v2

                sub_doc = dict_to_document_v2(internal_data)
                sub_comps = list(sub_doc.build_circuit().circuit.components)
                pin_node_to_formal: dict[str, str] = {"0": "0"}
                for cp in sub_comps:
                    if isinstance(cp, ChipPin):
                        for pspec, formal in zip(sorted_pins, pin_formal):
                            if pspec.pin_number == cp.pin_number and cp.node != "0":
                                pin_node_to_formal.setdefault(cp.node, formal)
                lines.extend(
                    _emit_comps(
                        sub_comps,
                        lambda raw_n, _pm=pin_node_to_formal: _pm.get(raw_n, "0" if raw_n == "0" else f"S_{raw_n}"),
                    )
                )
            lines.append(f".ENDS {sub_name}")

    if model_cards:
        lines.append("*")
        lines.extend(model_cards)
    lines.append(".end")
    lines = validate_spice_deck_lines(lines, context="Exported SPICE netlist")
    netlist_text = "\n".join(lines) + "\n"

    if output_path is not None:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(netlist_text, encoding="utf-8")

    return netlist_text

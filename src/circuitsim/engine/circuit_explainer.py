"""Qt-free offline circuit topology analyzer & 'Explain This Circuit' engine."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping

from circuitsim.components import (
    ACVoltageSource,
    Capacitor,
    Comparator,
    Counter4Bit,
    CustomChip,
    DCVoltageSource,
    Diode,
    FunctionGenerator,
    Inductor,
    LED,
    NPNBJT,
    OpAmp,
    PNPBJT,
    Resistor,
    ZenerDiode,
)
from circuitsim.engine.netlist import Circuit


@dataclass(frozen=True)
class ExplainedBlock:
    """Identified functional circuit topology block with parameters and formula."""

    title: str
    category: str
    components: tuple[str, ...]
    explanation: str
    formula: str = ""


@dataclass(frozen=True)
class CircuitExplanation:
    """Structured offline explanation of a complete schematic."""

    summary: str
    blocks: tuple[ExplainedBlock, ...]
    formulas: tuple[str, ...]
    operating_notes: tuple[str, ...]


def _other_node(comp: Any, node: str) -> str | None:
    nodes = tuple(getattr(comp, "nodes", ()))
    if len(nodes) < 2:
        return None
    if nodes[0] == node:
        return nodes[1]
    if nodes[1] == node:
        return nodes[0]
    return None


def _fmt_hz(freq: float) -> str:
    if freq >= 1e6:
        return f"{freq / 1e6:.3g} MHz"
    if freq >= 1e3:
        return f"{freq / 1e3:.3g} kHz"
    return f"{freq:.3g} Hz"


def _fmt_ohm(r: float) -> str:
    if r >= 1e6:
        return f"{r / 1e6:.3g} MΩ"
    if r >= 1e3:
        return f"{r / 1e3:.3g} kΩ"
    return f"{r:.3g} Ω"


def explain_circuit(
    circuit: Circuit,
    dc_solution: Any | None = None,
) -> CircuitExplanation:
    """Analyze graph/topology of `circuit` and produce plain-English functional explanations."""
    comps = circuit.flat_components()
    if not comps:
        return CircuitExplanation(
            summary="Empty schematic — add sources, passives, or active components to analyze topology.",
            blocks=(),
            formulas=(),
            operating_notes=(),
        )

    resistors = [c for c in comps if isinstance(c, Resistor)]
    caps = [c for c in comps if isinstance(c, Capacitor)]
    inductors = [c for c in comps if isinstance(c, Inductor)]
    leds = [c for c in comps if isinstance(c, LED)]
    diodes = [c for c in comps if isinstance(c, Diode)]
    zeners = [c for c in comps if isinstance(c, ZenerDiode)]
    opamps = [c for c in comps if isinstance(c, (OpAmp, Comparator))]
    bjts = [c for c in comps if isinstance(c, (NPNBJT, PNPBJT))]
    dc_srcs = [c for c in comps if isinstance(c, DCVoltageSource)]
    ac_srcs = [c for c in comps if isinstance(c, (ACVoltageSource, FunctionGenerator))]
    spice_chips = [
        c for c in comps
        if isinstance(c, CustomChip) and getattr(c.definition, "backend", "") == "spice_subckt"
    ]
    counters = [c for c in comps if isinstance(c, Counter4Bit)]

    nv: Mapping[str, float] = getattr(dc_solution, "node_voltages", {}) or {}
    blocks: list[ExplainedBlock] = []
    formulas: list[str] = []
    notes: list[str] = []

    # 1. Voltage dividers: R1 from driven/non-0 node to mid, R2 from mid to GND ("0")
    res_pairs_seen: set[frozenset[str]] = set()
    for r_bot in resistors:
        if "0" not in r_bot.nodes[:2]:
            continue
        mid = _other_node(r_bot, "0")
        if not mid or mid == "0":
            continue
        for r_top in resistors:
            if r_top is r_bot:
                continue
            if mid not in r_top.nodes[:2] or "0" in r_top.nodes[:2]:
                continue
            # Ensure no cap or inductor shunting mid (handled as RC filter if so)
            if any(mid in c.nodes[:2] and "0" in c.nodes[:2] for c in caps):
                continue
            key = frozenset((r_top.name, r_bot.name))
            if key in res_pairs_seen:
                continue
            res_pairs_seen.add(key)
            r1 = float(r_top.resistance)
            r2 = float(r_bot.resistance)
            ratio = r2 / (r1 + r2) if (r1 + r2) > 0 else 0.0
            in_node = _other_node(r_top, mid) or ""
            vin_est = nv.get(in_node, float(dc_srcs[0].dc_voltage) if dc_srcs else None)
            extra = f" (expected Vout ≈ {vin_est * ratio:.2f} V from {vin_est:.2f} V input)" if vin_est is not None else ""
            f_str = f"Vout = Vin · R2 / (R1 + R2) = Vin · {ratio:.3f}"
            blocks.append(
                ExplainedBlock(
                    title="Resistive Voltage Divider",
                    category="Passive Network",
                    components=(r_top.name, r_bot.name),
                    explanation=f"{r_top.name} ({_fmt_ohm(r1)}) and {r_bot.name} ({_fmt_ohm(r2)}) scale node '{in_node}' down to node '{mid}' at ratio {ratio:.3f}{extra}.",
                    formula=f_str,
                )
            )
            formulas.append(f_str)

    # 2. RC / RL Filters & RLC Resonant Stages
    for r in resistors:
        r_val = float(r.resistance)
        r_nodes = set(r.nodes[:2])
        for c in caps:
            c_val = float(c.capacitance)
            c_nodes = set(c.nodes[:2])
            shared = (r_nodes & c_nodes) - {"0"}
            if shared and r_val > 0 and c_val > 0:
                fc = 1.0 / (2.0 * math.pi * r_val * c_val)
                if "0" in c_nodes:
                    f_str = f"fc = 1 / (2π · {r.name} · {c.name}) = {_fmt_hz(fc)}"
                    blocks.append(
                        ExplainedBlock(
                            title="RC Low-Pass Filter",
                            category="Filter",
                            components=(r.name, c.name),
                            explanation=f"Series resistor {r.name} with shunt capacitor {c.name} passes low frequencies below fc ≈ {_fmt_hz(fc)} and attenuates high frequencies (-20 dB/dec).",
                            formula=f_str,
                        )
                    )
                    formulas.append(f_str)
                elif "0" in r_nodes:
                    f_str = f"fc = 1 / (2π · {r.name} · {c.name}) = {_fmt_hz(fc)}"
                    blocks.append(
                        ExplainedBlock(
                            title="RC High-Pass Filter",
                            category="Filter",
                            components=(r.name, c.name),
                            explanation=f"Series coupling capacitor {c.name} with shunt resistor {r.name} blocks DC and passes frequencies above fc ≈ {_fmt_hz(fc)}.",
                            formula=f_str,
                        )
                    )
                    formulas.append(f_str)

    for l_comp in inductors:
        l_val = float(l_comp.inductance)
        for c in caps:
            c_val = float(c.capacitance)
            if l_val > 0 and c_val > 0 and (set(l_comp.nodes[:2]) & set(c.nodes[:2])):
                f0 = 1.0 / (2.0 * math.pi * math.sqrt(l_val * c_val))
                f_str = f"f0 = 1 / (2π · √({l_comp.name} · {c.name})) = {_fmt_hz(f0)}"
                blocks.append(
                    ExplainedBlock(
                        title="RLC / LC Resonant Network",
                        category="Filter / Resonance",
                        components=tuple([l_comp.name, c.name] + [r.name for r in resistors[:1]]),
                        explanation=f"Inductor {l_comp.name} and capacitor {c.name} exchange reactive energy with natural resonance near f0 ≈ {_fmt_hz(f0)}.",
                        formula=f_str,
                    )
                )
                formulas.append(f_str)

    # 3. LED Current Limiter
    for led in leds:
        led_nodes = set(led.nodes[:2]) - {"0"}
        partner_r = next((r for r in resistors if set(r.nodes[:2]) & led_nodes), None)
        if partner_r is not None:
            r_val = float(partner_r.resistance)
            vf = float(led.forward_voltage)
            vs = float(dc_srcs[0].dc_voltage) if dc_srcs else None
            i_est_ma = ((vs - vf) / r_val * 1000.0) if (vs is not None and r_val > 0) else None
            desc = (
                f"{partner_r.name} ({_fmt_ohm(r_val)}) limits forward current through {led.name} (Vf ≈ {vf:.1f} V"
                + (f", I ≈ {i_est_ma:.1f} mA)." if i_est_ma is not None else ").")
            )
            f_str = f"I_LED = (Vs - Vf) / {partner_r.name}"
            blocks.append(
                ExplainedBlock(
                    title="LED Current-Limiting Stage",
                    category="Optoelectronics",
                    components=(partner_r.name, led.name),
                    explanation=desc,
                    formula=f_str,
                )
            )
            formulas.append(f_str)

    # 4. Rectifier / Clipper Diodes & Zeners
    if len(diodes) >= 2 and ac_srcs:
        has_anti_parallel = False
        for i, d1 in enumerate(diodes):
            for d2 in diodes[i + 1:]:
                if d1.nodes[0] == d2.nodes[1] and d1.nodes[1] == d2.nodes[0]:
                    has_anti_parallel = True
        title = "Symmetric Diode Clipper" if has_anti_parallel else "Diode Rectifier Stage"
        blocks.append(
            ExplainedBlock(
                title=title,
                category="Nonlinear / Power",
                components=tuple(d.name for d in diodes),
                explanation=(
                    "Anti-parallel diodes symmetrically clamp AC peaks around ±0.7 V."
                    if has_anti_parallel
                    else "Diodes steer positive/negative AC half-cycles into unidirectional DC output."
                ),
                formula="Vf_typ ≈ 0.65–0.75 V",
            )
        )
    elif len(diodes) == 1 and ac_srcs:
        blocks.append(
            ExplainedBlock(
                title="Half-Wave Diode Rectifier",
                category="Nonlinear / Power",
                components=(diodes[0].name,),
                explanation=f"{diodes[0].name} conducts positive half-cycles above ~0.7 V and blocks reverse half-cycles.",
                formula="Vpeak_out ≈ Vpeak_in - 0.7 V",
            )
        )

    if zeners:
        z_names = tuple(z.name for z in zeners)
        vz = float(getattr(zeners[0], "zener_voltage", 5.1))
        blocks.append(
            ExplainedBlock(
                title="Zener Voltage Clamp / Reference",
                category="Voltage Regulation",
                components=z_names,
                explanation=f"Reverse-biased Zener clamps node voltage near Vz ≈ {vz:.2f} V.",
                formula=f"V_clamp ≈ {vz:.2f} V",
            )
        )

    # 5. Op-Amp / Comparator topologies
    for oa in opamps:
        if isinstance(oa, Comparator):
            blocks.append(
                ExplainedBlock(
                    title="Voltage Comparator",
                    category="Active Analog",
                    components=(oa.name,),
                    explanation=f"{oa.name} drives output High when V(+) > V(-) and Low when V(+) < V(-).",
                    formula="Vout = Vhigh if V+ > V- else Vlow",
                )
            )
            continue
        out_n = oa.node_out
        neg_n = oa.node_in_neg
        pos_n = oa.node_in_pos
        rf = next((r for r in resistors if set(r.nodes[:2]) == {neg_n, out_n}), None)
        rf_pos = next((r for r in resistors if set(r.nodes[:2]) == {pos_n, out_n}), None)
        rin = next((r for r in resistors if neg_n in r.nodes[:2] and out_n not in r.nodes[:2] and "0" not in r.nodes[:2]), None)
        rg = next((r for r in resistors if set(r.nodes[:2]) == {neg_n, "0"}), None)
        if rf is not None and rin is not None:
            av = -float(rf.resistance) / float(rin.resistance)
            f_str = f"Av = -{rf.name} / {rin.name} = {av:.2f}"
            blocks.append(
                ExplainedBlock(
                    title="Inverting Op-Amp Amplifier",
                    category="Op-Amp Gain Stage",
                    components=(oa.name, rin.name, rf.name),
                    explanation=f"Negative feedback through {rf.name} holds inverting node at virtual ground (V+ = {pos_n}), giving closed-loop inverting gain Av = {av:.2f}.",
                    formula=f_str,
                )
            )
            formulas.append(f_str)
        elif rf is not None and rg is not None:
            av = 1.0 + float(rf.resistance) / float(rg.resistance)
            f_str = f"Av = 1 + {rf.name} / {rg.name} = {av:.2f}"
            blocks.append(
                ExplainedBlock(
                    title="Non-Inverting Op-Amp Amplifier",
                    category="Op-Amp Gain Stage",
                    components=(oa.name, rg.name, rf.name),
                    explanation=f"Non-inverting feedback network sets closed-loop gain Av = {av:.2f}.",
                    formula=f_str,
                )
            )
            formulas.append(f_str)
        elif rf_pos is not None:
            blocks.append(
                ExplainedBlock(
                    title="Schmitt Trigger (Hysteresis Comparator)",
                    category="Op-Amp Switching",
                    components=(oa.name, rf_pos.name),
                    explanation=f"Positive feedback through {rf_pos.name} creates dual switching thresholds that turn noisy or sinusoidal inputs into crisp square waves.",
                    formula="VH / VL set by Vout divider",
                )
            )

    # 6. BJT stage
    for q in bjts:
        blocks.append(
            ExplainedBlock(
                title=f"{'NPN' if isinstance(q, NPNBJT) else 'PNP'} Transistor Stage",
                category="Transistor Amplifier/Switch",
                components=(q.name,),
                explanation=f"{q.name} amplifies base-emitter signal current to collector current (β = {getattr(q, 'beta', 100.0):g}).",
                formula="Ic = β · Ib",
            )
        )

    # 7. SPICE macromodels & Digital Counters
    for sc in spice_chips:
        cname = getattr(sc.definition, "name", sc.name)
        blocks.append(
            ExplainedBlock(
                title=f"SPICE Subcircuit Macromodel ({cname})",
                category="SPICE .SUBCKT",
                components=(sc.name,),
                explanation=f"{sc.name} simulates full vendor behavioral SPICE macromodel equations inside ngspice-47.",
                formula=f"XU {sc.name} {cname}",
            )
        )
    for cnt in counters:
        blocks.append(
            ExplainedBlock(
                title="4-Bit Synchronous Binary Counter",
                category="Sequential Digital",
                components=(cnt.name,),
                explanation=f"{cnt.name} advances a 4-bit binary state (Q0–Q3) on rising clock edges.",
                formula="f_Q3 = f_CLK / 16",
            )
        )

    if nv:
        peak_v = max((abs(v) for v in nv.values()), default=0.0)
        notes.append(f"DC solve available: {len(nv)} nodes solved, max |V| = {peak_v:.3f} V.")
    else:
        notes.append("Press Run (F5) or run DC OP to overlay live node voltages onto this analysis.")

    if not blocks:
        blocks.append(
            ExplainedBlock(
                title="General Electrical Network",
                category="Circuit Graph",
                components=tuple(c.name for c in comps[:6]),
                explanation=f"Network containing {len(comps)} component(s) governed by Kirchhoff's Voltage and Current Laws.",
                formula="Σ I_node = 0, Σ V_loop = 0",
            )
        )

    block_titles = ", ".join(b.title for b in blocks)
    summary = f"Detected {len(blocks)} functional stage(s): {block_titles}."
    return CircuitExplanation(
        summary=summary,
        blocks=tuple(blocks),
        formulas=tuple(dict.fromkeys(formulas)),
        operating_notes=tuple(notes),
    )

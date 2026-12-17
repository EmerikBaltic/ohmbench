"""Qt-free simulation-ready Ohmbench -> ngspice netlist compiler & native result mappers."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import re
from typing import Any

import numpy as np

from circuitsim.components.base import Component
from circuitsim.components.bjt import BJTBase
from circuitsim.components.buzzer import Buzzer
from circuitsim.components.capacitor import Capacitor
from circuitsim.components.center_tap_transformer import CenterTapTransformer
from circuitsim.components.chip_pin import ChipPin
from circuitsim.components.comparator import Comparator
from circuitsim.components.custom_chip import CustomChip
from circuitsim.components.dc_motor import DCMotor
from circuitsim.components.diode import Diode, ZenerDiode
from circuitsim.components.function_generator import FunctionGenerator
from circuitsim.components.ground import Ground
from circuitsim.components.inductor import Inductor
from circuitsim.components.led import LED
from circuitsim.components.lightbulb import Lightbulb
from circuitsim.components.logic_probe import LogicProbe
from circuitsim.components.meters import Ammeter, Voltmeter
from circuitsim.components.mosfet import MOSFETBase
from circuitsim.components.net_label import NetLabel
from circuitsim.components.opamp import OpAmp
from circuitsim.components.oscilloscope import Oscilloscope
from circuitsim.components.potentiometer import Potentiometer
from circuitsim.components.power import Fuse, Transformer
from circuitsim.components.push_button import PushButton
from circuitsim.components.resistor import Resistor
from circuitsim.components.rlc_meter import RLCMeter
from circuitsim.components.sources import (
    ACVoltageSource,
    DCCurrentSource,
    DCVoltageSource,
    WaveformType,
)
from circuitsim.components.spdt_switch import SPDTSwitch
from circuitsim.components.switch import Switch
from circuitsim.engine.ac_analysis import ACAnalysisResult, _select_ac_source
from circuitsim.engine.errors import CircuitError
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.ngspice_driver import get_ngspice_driver
from circuitsim.engine.spice_security import (
    sanitize_spice_comment,
    sanitize_spice_identifier,
    validate_spice_deck_lines,
    validate_spice_subckt_text,
)
from circuitsim.engine.solver import SolveResult, TransientResult
from circuitsim.engine.subcircuit_flattener import (
    flatten_circuit_for_simulation,
    sync_custom_chip_telemetry,
)

_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9_]")


@dataclass(frozen=True)
class DCSweepResult:
    """Result container from a DC transfer sweep (`run_ngspice_dc_sweep`)."""

    source_name: str
    sweep_values: np.ndarray
    node_voltages: dict[str, np.ndarray]
    branch_currents: dict[str, np.ndarray] = field(default_factory=dict)


@dataclass(frozen=True)
class CompiledNgspiceNetlist:
    """Compiled simulation-ready SPICE deck plus bidirectional Ohmbench symbol maps."""

    lines: tuple[str, ...]
    ohm_to_spice_node: dict[str, str]
    spice_to_ohm_nodes: dict[str, tuple[str, ...]]
    spice_to_ohm_node: dict[str, str]
    spice_to_ohm_component: dict[str, str]
    voltage_source_probes: dict[str, str]
    resistor_like_branches: dict[str, tuple[str, str, float]]
    ac_source_card: str | None
    ac_stimulus_amplitude: float
    has_explicit_ic: bool
    flat_components: tuple[Component, ...]

    @property
    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


# Backwards-compatible aliases matching spec terminology
SimulationResult = SolveResult
ACResult = ACAnalysisResult


def _sanitize_ident(raw: str, *, fallback: str = "x") -> str:
    clean = _NON_ALNUM_RE.sub("_", str(raw or "").strip()).strip("_")
    return (clean or fallback).lower()


def _spice_elem_name(prefix: str, comp_name: str, used: set[str]) -> str:
    base_clean = _sanitize_ident(comp_name, fallback="dev")
    p = prefix.lower()
    cand = base_clean if base_clean.startswith(p) else f"{p}_{base_clean}"
    if cand not in used:
        used.add(cand)
        return cand
    idx = 2
    while f"{cand}_{idx}" in used:
        idx += 1
    unique = f"{cand}_{idx}"
    used.add(unique)
    return unique


def _fmt_num(val: float) -> str:
    v = float(val)
    if not math.isfinite(v):
        return "0"
    if abs(v) < 1e-30:
        return "0"
    return f"{v:.12g}"


def _prepare_flat_components(circuit: Circuit) -> list[Component]:
    raw = list(circuit.components)
    flat_res = flatten_circuit_for_simulation(
        raw,
        chip_library=getattr(circuit, "chip_library", None),
        preserve_spice_subckts=True,
    )
    flat = list(flat_res.components)
    if any(isinstance(c, NetLabel) for c in flat):
        Circuit._merge_virtual_net_labels(flat)
    return flat


def _waveform_spice_spec(
    comp: ACVoltageSource,
    *,
    ac_mag: float | None = None,
) -> str:
    if isinstance(comp, FunctionGenerator) and not comp.output_enabled:
        return "DC 0 AC 0"

    amp = float(comp.amplitude)
    freq = max(1e-6, float(comp.frequency))
    off = float(comp.dc_offset)
    phase = float(comp.phase_deg)
    duty = max(0.01, min(0.99, float(comp.duty_cycle)))
    wf = comp.waveform
    period = 1.0 / freq

    ac_suffix = ""
    if ac_mag is not None:
        ac_suffix = f" AC {_fmt_num(ac_mag)} {_fmt_num(phase)}"

    if wf is WaveformType.SINE:
        return (
            f"SIN({_fmt_num(off)} {_fmt_num(amp)} {_fmt_num(freq)} 0 0 {_fmt_num(phase)})"
            f"{ac_suffix}"
        )

    phase_delay = (-(phase / 360.0) % 1.0) * period
    if wf is WaveformType.SQUARE:
        tr = min(1e-9, 1e-4 * period)
        pw = max(1e-12, duty * period - tr)
        v1 = off - amp
        v2 = off + amp
        return (
            f"PULSE({_fmt_num(v1)} {_fmt_num(v2)} {_fmt_num(phase_delay)} "
            f"{_fmt_num(tr)} {_fmt_num(tr)} {_fmt_num(pw)} {_fmt_num(period)})"
            f"{ac_suffix}"
        )
    if wf is WaveformType.PULSE:
        tr = min(1e-9, 1e-4 * period)
        pw = max(1e-12, duty * period - tr)
        v1 = off
        v2 = off + amp
        return (
            f"PULSE({_fmt_num(v1)} {_fmt_num(v2)} {_fmt_num(phase_delay)} "
            f"{_fmt_num(tr)} {_fmt_num(tr)} {_fmt_num(pw)} {_fmt_num(period)})"
            f"{ac_suffix}"
        )
    if wf is WaveformType.TRIANGLE:
        half_p = 0.5 * period
        v1 = off - amp
        v2 = off + amp
        # Ohmbench triangle starts at off (rising) at phi=0; -0.25*T shifts peak-symmetric PULSE.
        tri_delay = ((-0.25 - phase / 360.0) % 1.0) * period
        return (
            f"PULSE({_fmt_num(v1)} {_fmt_num(v2)} {_fmt_num(tri_delay)} "
            f"{_fmt_num(half_p)} {_fmt_num(half_p)} 1e-12 {_fmt_num(period)})"
            f"{ac_suffix}"
        )
    if wf is WaveformType.SAWTOOTH:
        tr = 0.998 * period
        tf = 0.002 * period
        v1 = off - amp
        v2 = off + amp
        return (
            f"PULSE({_fmt_num(v1)} {_fmt_num(v2)} {_fmt_num(phase_delay)} "
            f"{_fmt_num(tr)} {_fmt_num(tf)} 1e-12 {_fmt_num(period)})"
            f"{ac_suffix}"
        )
    return (
        f"SIN({_fmt_num(off)} {_fmt_num(amp)} {_fmt_num(freq)} 0 0 {_fmt_num(phase)})"
        f"{ac_suffix}"
    )


def compile_circuit_to_ngspice(
    circuit: Circuit,
    *,
    title: str = "Ohmbench Simulation Deck",
    ac_source_name: str | None = None,
) -> CompiledNgspiceNetlist:
    """Compile an Ohmbench `Circuit` into a simulation-ready ngspice deck & symbol maps."""
    flat = _prepare_flat_components(circuit)

    gnd_nodes: set[str] = {
        c.node
        for c in flat
        if isinstance(c, Ground) or (isinstance(c, NetLabel) and c.is_ground_label)
    }
    gnd_nodes.add("0")

    ohm_to_spice: dict[str, str] = {}
    spice_to_ohm_lists: dict[str, list[str]] = {"0": ["0"]}
    used_spice_nodes: set[str] = {"0"}

    def map_node(raw_node: str) -> str:
        if raw_node in ohm_to_spice:
            return ohm_to_spice[raw_node]
        if raw_node in gnd_nodes:
            ohm_to_spice[raw_node] = "0"
            if raw_node not in spice_to_ohm_lists["0"]:
                spice_to_ohm_lists["0"].append(raw_node)
            return "0"
        base = f"n_{_sanitize_ident(raw_node, fallback='node')}"
        cand = base
        idx = 2
        while cand in used_spice_nodes:
            cand = f"{base}_{idx}"
            idx += 1
        used_spice_nodes.add(cand)
        ohm_to_spice[raw_node] = cand
        spice_to_ohm_lists[cand] = [raw_node]
        return cand

    for comp in flat:
        for n in comp.nodes:
            map_node(n)

    def make_internal_node(tag: str) -> str:
        base = f"n_int_{_sanitize_ident(tag, fallback='int')}"
        cand = base
        idx = 2
        while cand in used_spice_nodes:
            cand = f"{base}_{idx}"
            idx += 1
        used_spice_nodes.add(cand)
        return cand

    used_elems: set[str] = set()
    spice_to_ohm_comp: dict[str, str] = {}
    vsrc_probes: dict[str, str] = {}
    r_like_branches: dict[str, tuple[str, str, float]] = {}

    model_defs: dict[str, str] = {}
    subckt_blocks: dict[str, str] = {}
    body_lines: list[str] = []
    has_explicit_ic = False
    osc_count = 0

    ac_stim_name: str | None = None
    ac_stim_amp: float = 1.0
    try:
        sel_ac = _select_ac_source(circuit, ac_source_name)
        ac_stim_name = sel_ac.name
        if isinstance(sel_ac, ACVoltageSource):
            ac_stim_amp = float(sel_ac.amplitude) if float(sel_ac.amplitude) > 0.0 else 1.0
        else:
            ac_stim_amp = 1.0
    except CircuitError:
        ac_stim_name = None

    ac_source_card: str | None = None

    for comp in flat:
        if isinstance(comp, (Ground, ChipPin, NetLabel)):
            continue

        if isinstance(comp, CustomChip):
            defn = comp.definition
            if getattr(defn, "backend", "ohmbench") != "spice_subckt":
                raise CircuitError(
                    f"Custom chip '{comp.name}' was not flattened cleanly before netlist compilation."
                )
            raw_sub_name = str(defn.spice_subckt_name or defn.name or defn.chip_id).strip()
            sub_name = sanitize_spice_identifier(raw_sub_name, fallback="")
            raw_sub_text = str(defn.spice_subckt_text or "").strip()
            if not sub_name or not raw_sub_text:
                raise CircuitError(
                    f"SPICE custom chip '{comp.name}' is missing its .SUBCKT definition text."
                )
            sub_text = validate_spice_subckt_text(
                raw_sub_text,
                context=f"Custom chip '{sanitize_spice_comment(comp.name)}' ({sub_name})",
            )
            sub_key = sub_name.lower()
            if sub_key not in subckt_blocks:
                subckt_blocks[sub_key] = sub_text

            sorted_pins = defn.sorted_pins()
            pin_to_node = {str(p.pin_number): nd for p, nd in zip(sorted_pins, comp.nodes)}
            if defn.spice_pin_order and len(defn.spice_pin_order) == len(sorted_pins):
                ordered_nodes = [
                    map_node(pin_to_node[str(sorted_pins[idx].pin_number)])
                    for idx in range(len(defn.spice_pin_order))
                ]
            else:
                ordered_nodes = [map_node(nd) for nd in comp.nodes]
            x_name = _spice_elem_name("x", comp.name, used_elems)
            spice_to_ohm_comp[x_name] = comp.name
            body_lines.append(f"{x_name} {' '.join(ordered_nodes)} {sub_name}")
            continue

        if isinstance(comp, Buzzer):
            r_val = max(1e-3, float(comp.r_load))
            r_name = _spice_elem_name("r", f"bz_{comp.name}", used_elems)
            spice_to_ohm_comp[r_name] = comp.name
            r_like_branches[comp.name] = (comp.nodes[0], comp.nodes[1], r_val)
            body_lines.append(f"{r_name} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(r_val)}")
            continue

        if isinstance(comp, DCMotor):
            r_val = max(1e-3, float(comp.r_armature))
            l_val = max(0.0, float(comp.l_armature))
            na, nb = map_node(comp.nodes[0]), map_node(comp.nodes[1])
            if l_val > 0.0:
                n_mid = make_internal_node(f"{comp.name}_mot")
                r_name = _spice_elem_name("r", f"m_{comp.name}", used_elems)
                l_name = _spice_elem_name("l", f"m_{comp.name}", used_elems)
                spice_to_ohm_comp[r_name] = comp.name
                spice_to_ohm_comp[l_name] = comp.name
                body_lines.append(f"{r_name} {na} {n_mid} {_fmt_num(r_val)}")
                body_lines.append(f"{l_name} {n_mid} {nb} {_fmt_num(l_val)}")
            else:
                r_name = _spice_elem_name("r", f"m_{comp.name}", used_elems)
                spice_to_ohm_comp[r_name] = comp.name
                r_like_branches[comp.name] = (comp.nodes[0], comp.nodes[1], r_val)
                body_lines.append(f"{r_name} {na} {nb} {_fmt_num(r_val)}")
            continue

        if isinstance(comp, Resistor):
            r_val = max(1e-6, float(comp.resistance))
            r_name = _spice_elem_name("r", comp.name, used_elems)
            spice_to_ohm_comp[r_name] = comp.name
            r_like_branches[comp.name] = (comp.nodes[0], comp.nodes[1], r_val)
            body_lines.append(f"{r_name} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(r_val)}")
            continue

        if isinstance(comp, Potentiometer):
            r_aw = max(1e-3, float(comp.resistance) * float(comp.alpha))
            r_wb = max(1e-3, float(comp.resistance) * (1.0 - float(comp.alpha)))
            r1 = _spice_elem_name("r", f"{comp.name}_aw", used_elems)
            r2 = _spice_elem_name("r", f"{comp.name}_wb", used_elems)
            spice_to_ohm_comp[r1] = comp.name
            spice_to_ohm_comp[r2] = comp.name
            body_lines.append(f"{r1} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(r_aw)}")
            body_lines.append(f"{r2} {map_node(comp.nodes[1])} {map_node(comp.nodes[2])} {_fmt_num(r_wb)}")
            continue

        if isinstance(comp, Capacitor):
            c_name = _spice_elem_name("c", comp.name, used_elems)
            spice_to_ohm_comp[c_name] = comp.name
            ic_part = ""
            if abs(float(comp.initial_voltage)) > 0.0:
                ic_part = f" IC={_fmt_num(comp.initial_voltage)}"
                has_explicit_ic = True
            body_lines.append(
                f"{c_name} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(comp.capacitance)}{ic_part}"
            )
            continue

        if isinstance(comp, Inductor):
            l_name = _spice_elem_name("l", comp.name, used_elems)
            spice_to_ohm_comp[l_name] = comp.name
            na = map_node(comp.nodes[0])
            nb = map_node(comp.nodes[1])
            dcr = max(0.0, float(comp.dcr))
            if dcr > 0.0:
                n_mid = make_internal_node(f"{comp.name}_dcr")
                r_dcr = _spice_elem_name("r", f"{comp.name}_dcr", used_elems)
                spice_to_ohm_comp[r_dcr] = comp.name
                body_lines.append(f"{r_dcr} {na} {n_mid} {_fmt_num(dcr)}")
                l_na = n_mid
            else:
                l_na = na
            ic_part = ""
            if abs(float(comp.initial_current)) > 0.0:
                ic_part = f" IC={_fmt_num(comp.initial_current)}"
                has_explicit_ic = True
            body_lines.append(f"{l_name} {l_na} {nb} {_fmt_num(comp.inductance)}{ic_part}")
            continue

        if isinstance(comp, Transformer):
            lp = max(1e-9, float(comp.l_primary_h))
            ratio = float(comp.secondary_turns) / max(float(comp.primary_turns), 1e-9)
            ls = max(1e-9, lp * ratio * ratio)
            np1, np2 = map_node(comp.nodes[0]), map_node(comp.nodes[1])
            ns1, ns2 = map_node(comp.nodes[2]), map_node(comp.nodes[3])
            rp_val = max(1e-4, float(comp.r_primary_ohm))
            rs_val = max(1e-4, float(comp.r_secondary_ohm))
            np_int = make_internal_node(f"{comp.name}_p")
            ns_int = make_internal_node(f"{comp.name}_s")
            rp_name = _spice_elem_name("r", f"{comp.name}_rp", used_elems)
            rs_name = _spice_elem_name("r", f"{comp.name}_rs", used_elems)
            lp_name = _spice_elem_name("l", f"{comp.name}_p", used_elems)
            ls_name = _spice_elem_name("l", f"{comp.name}_s", used_elems)
            k_name = _spice_elem_name("k", comp.name, used_elems)
            for sn in (rp_name, rs_name, lp_name, ls_name, k_name):
                spice_to_ohm_comp[sn] = comp.name
            body_lines.append(f"{rp_name} {np1} {np_int} {_fmt_num(rp_val)}")
            body_lines.append(f"{lp_name} {np_int} {np2} {_fmt_num(lp)}")
            body_lines.append(f"{rs_name} {ns1} {ns_int} {_fmt_num(rs_val)}")
            body_lines.append(f"{ls_name} {ns_int} {ns2} {_fmt_num(ls)}")
            k_clamped = min(0.99999, max(1e-4, float(comp.coupling_k)))
            body_lines.append(f"{k_name} {lp_name} {ls_name} {_fmt_num(k_clamped)}")
            continue

        if isinstance(comp, CenterTapTransformer):
            lp = max(1e-9, float(comp.l_primary))
            l_half = max(1e-9, 0.25 * float(comp.l_secondary_total))
            rw = max(1e-4, float(comp.r_winding))
            k_clamped = min(0.9999, max(1e-4, float(comp.coupling_k)))
            np1, np2 = map_node(comp.node_p1), map_node(comp.node_p2)
            ns1, nct, ns2 = map_node(comp.node_s1), map_node(comp.node_ct), map_node(comp.node_s2)
            np_i = make_internal_node(f"{comp.name}_p")
            ns1_i = make_internal_node(f"{comp.name}_s1")
            ns2_i = make_internal_node(f"{comp.name}_s2")
            rp_n = _spice_elem_name("r", f"{comp.name}_rp", used_elems)
            rs1_n = _spice_elem_name("r", f"{comp.name}_rs1", used_elems)
            rs2_n = _spice_elem_name("r", f"{comp.name}_rs2", used_elems)
            lp_n = _spice_elem_name("l", f"{comp.name}_p", used_elems)
            ls1_n = _spice_elem_name("l", f"{comp.name}_s1", used_elems)
            ls2_n = _spice_elem_name("l", f"{comp.name}_s2", used_elems)
            k1 = _spice_elem_name("k", f"{comp.name}_ps1", used_elems)
            k2 = _spice_elem_name("k", f"{comp.name}_ps2", used_elems)
            k3 = _spice_elem_name("k", f"{comp.name}_s12", used_elems)
            for sn in (rp_n, rs1_n, rs2_n, lp_n, ls1_n, ls2_n, k1, k2, k3):
                spice_to_ohm_comp[sn] = comp.name
            body_lines.append(f"{rp_n} {np1} {np_i} {_fmt_num(rw)}")
            body_lines.append(f"{lp_n} {np_i} {np2} {_fmt_num(lp)}")
            body_lines.append(f"{rs1_n} {ns1} {ns1_i} {_fmt_num(rw)}")
            body_lines.append(f"{ls1_n} {ns1_i} {nct} {_fmt_num(l_half)}")
            body_lines.append(f"{rs2_n} {nct} {ns2_i} {_fmt_num(rw)}")
            body_lines.append(f"{ls2_n} {ns2_i} {ns2} {_fmt_num(l_half)}")
            body_lines.append(f"{k1} {lp_n} {ls1_n} {_fmt_num(k_clamped)}")
            body_lines.append(f"{k2} {lp_n} {ls2_n} {_fmt_num(k_clamped)}")
            body_lines.append(f"{k3} {ls1_n} {ls2_n} 0.9999")
            continue

        if isinstance(comp, DCVoltageSource):
            v_name = _spice_elem_name("v", comp.name, used_elems)
            spice_to_ohm_comp[v_name] = comp.name
            vsrc_probes[comp.name] = v_name
            na = map_node(comp.nodes[0])
            nb = map_node(comp.nodes[1])
            ac_tag = ""
            if comp.name == ac_stim_name:
                ac_tag = f" AC {_fmt_num(ac_stim_amp)} 0"
                ac_source_card = v_name
            r_int = max(0.0, float(comp.r_internal))
            if r_int > 0.0:
                n_int = make_internal_node(f"{comp.name}_rint")
                r_name = _spice_elem_name("r", f"{comp.name}_rint", used_elems)
                spice_to_ohm_comp[r_name] = comp.name
                body_lines.append(f"{v_name} {n_int} {nb} DC {_fmt_num(comp.dc_voltage)}{ac_tag}")
                body_lines.append(f"{r_name} {n_int} {na} {_fmt_num(r_int)}")
            else:
                body_lines.append(f"{v_name} {na} {nb} DC {_fmt_num(comp.dc_voltage)}{ac_tag}")
            continue

        if isinstance(comp, ACVoltageSource):
            v_name = _spice_elem_name("v", comp.name, used_elems)
            spice_to_ohm_comp[v_name] = comp.name
            vsrc_probes[comp.name] = v_name
            na = map_node(comp.nodes[0])
            nb = map_node(comp.nodes[1])
            use_ac = ac_stim_amp if comp.name == ac_stim_name else None
            if comp.name == ac_stim_name:
                ac_source_card = v_name
            spec = _waveform_spice_spec(comp, ac_mag=use_ac)
            r_int = max(0.0, float(comp.r_internal))
            if r_int > 0.0:
                n_int = make_internal_node(f"{comp.name}_rint")
                r_name = _spice_elem_name("r", f"{comp.name}_rint", used_elems)
                spice_to_ohm_comp[r_name] = comp.name
                body_lines.append(f"{v_name} {n_int} {nb} {spec}")
                body_lines.append(f"{r_name} {n_int} {na} {_fmt_num(r_int)}")
            else:
                body_lines.append(f"{v_name} {na} {nb} {spec}")
            continue

        if isinstance(comp, DCCurrentSource):
            i_name = _spice_elem_name("i", comp.name, used_elems)
            spice_to_ohm_comp[i_name] = comp.name
            # Ohmbench current leaves nodes[0] (pos) and enters nodes[1] (neg);
            # SPICE I <n+> <n-> injects into n-.
            body_lines.append(
                f"{i_name} {map_node(comp.nodes[1])} {map_node(comp.nodes[0])} DC {_fmt_num(comp.dc_current)}"
            )
            continue

        if isinstance(comp, Voltmeter):
            r_eq = 1e9 if getattr(comp, "is_ideal", False) else max(1.0, float(comp.r_internal))
            r_name = _spice_elem_name("r", f"vm_{comp.name}", used_elems)
            spice_to_ohm_comp[r_name] = comp.name
            r_like_branches[comp.name] = (comp.nodes[0], comp.nodes[1], r_eq)
            body_lines.append(f"{r_name} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(r_eq)}")
            continue

        if isinstance(comp, Ammeter):
            v_name = _spice_elem_name("v", f"am_{comp.name}", used_elems)
            spice_to_ohm_comp[v_name] = comp.name
            vsrc_probes[comp.name] = v_name
            na = map_node(comp.nodes[0])
            nb = map_node(comp.nodes[1])
            r_am = 0.0 if getattr(comp, "is_ideal", False) else max(0.0, float(comp.r_internal))
            if r_am > 0.0:
                n_mid = make_internal_node(f"{comp.name}_am")
                r_name = _spice_elem_name("r", f"am_{comp.name}", used_elems)
                spice_to_ohm_comp[r_name] = comp.name
                body_lines.append(f"{v_name} {na} {n_mid} DC 0")
                body_lines.append(f"{r_name} {n_mid} {nb} {_fmt_num(r_am)}")
            else:
                body_lines.append(f"{v_name} {na} {nb} DC 0")
            continue

        if isinstance(comp, Oscilloscope):
            osc_count += 1
            r_in = max(1000.0, float(comp.r_in))
            g_ref = map_node(comp.node_gnd) if circuit.is_oscilloscope_gnd_wired(comp) else "0"
            for pin_tag, p_node in (("ch1", comp.node_ch1), ("ch2", comp.node_ch2), ("ext", comp.node_ext_trig)):
                sn = map_node(p_node)
                if sn != g_ref:
                    rn = _spice_elem_name("r", f"osc{osc_count}_{pin_tag}", used_elems)
                    spice_to_ohm_comp[rn] = comp.name
                    body_lines.append(f"{rn} {sn} {g_ref} {_fmt_num(r_in)}")
            continue

        if isinstance(comp, Switch):
            r_eq = float(comp.r_on if comp.closed else comp.r_off)
            rn = _spice_elem_name("r", f"sw_{comp.name}", used_elems)
            spice_to_ohm_comp[rn] = comp.name
            r_like_branches[comp.name] = (comp.nodes[0], comp.nodes[1], r_eq)
            body_lines.append(f"{rn} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(r_eq)}")
            continue

        if isinstance(comp, PushButton):
            r_eq = float(comp.effective_resistance)
            rn = _spice_elem_name("r", f"pb_{comp.name}", used_elems)
            spice_to_ohm_comp[rn] = comp.name
            r_like_branches[comp.name] = (comp.nodes[0], comp.nodes[1], r_eq)
            body_lines.append(f"{rn} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(r_eq)}")
            continue

        if isinstance(comp, SPDTSwitch):
            r_a = _spice_elem_name("r", f"sw_{comp.name}_a", used_elems)
            r_b = _spice_elem_name("r", f"sw_{comp.name}_b", used_elems)
            spice_to_ohm_comp[r_a] = comp.name
            spice_to_ohm_comp[r_b] = comp.name
            body_lines.append(f"{r_a} {map_node(comp.node_com)} {map_node(comp.node_a)} {_fmt_num(comp.r_ab)}")
            body_lines.append(f"{r_b} {map_node(comp.node_com)} {map_node(comp.node_b)} {_fmt_num(comp.r_ac)}")
            continue

        if isinstance(comp, Fuse):
            r_eq = float(comp.r_blown_ohm if comp.is_blown else comp.r_on_ohm)
            rn = _spice_elem_name("r", f"f_{comp.name}", used_elems)
            spice_to_ohm_comp[rn] = comp.name
            r_like_branches[comp.name] = (comp.nodes[0], comp.nodes[1], r_eq)
            body_lines.append(f"{rn} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(r_eq)}")
            continue

        if isinstance(comp, Lightbulb):
            r_eq = max(1e-3, float(comp.resistance_from_power(abs(comp.power)) if hasattr(comp, "resistance_from_power") else comp.r_hot))
            rn = _spice_elem_name("r", f"lamp_{comp.name}", used_elems)
            spice_to_ohm_comp[rn] = comp.name
            r_like_branches[comp.name] = (comp.nodes[0], comp.nodes[1], r_eq)
            body_lines.append(f"{rn} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(r_eq)}")
            continue

        if isinstance(comp, RLCMeter):
            rn = _spice_elem_name("r", f"rlc_{comp.name}", used_elems)
            spice_to_ohm_comp[rn] = comp.name
            body_lines.append(f"{rn} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {_fmt_num(comp.r_in)}")
            continue

        if isinstance(comp, LogicProbe):
            rn = _spice_elem_name("r", f"lp_{comp.name}", used_elems)
            spice_to_ohm_comp[rn] = comp.name
            body_lines.append(f"{rn} {map_node(comp.nodes[0])} 0 {_fmt_num(comp.r_in)}")
            continue

        if isinstance(comp, LED):
            d_name = _spice_elem_name("d", comp.name, used_elems)
            spice_to_ohm_comp[d_name] = comp.name
            n_mod = 2.0
            vt = 0.0258563
            rs_led = 1.0
            v_j = max(0.2, float(comp.forward_voltage) - float(comp.rated_current) * rs_led)
            is_led = max(1e-22, float(comp.rated_current) / math.exp(min(45.0, v_j / (n_mod * vt))))
            m_name = f"m_led_{_sanitize_ident(comp.color_name)}_{int(round(comp.forward_voltage * 1000))}"
            if m_name not in model_defs:
                model_defs[m_name] = (
                    f".MODEL {m_name} D(IS={is_led:.6g} N={n_mod:.4g} RS={rs_led:.4g} "
                    f"BV={max(1.0, float(comp.max_reverse_v)):.4g} IBV=1e-4)"
                )
            body_lines.append(f"{d_name} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {m_name}")
            continue

        if isinstance(comp, Diode):
            d_name = _spice_elem_name("d", comp.name, used_elems)
            spice_to_ohm_comp[d_name] = comp.name
            if isinstance(comp, ZenerDiode):
                m_key = f"dz_{_fmt_num(comp.is_sat)}_{_fmt_num(comp.n)}_{_fmt_num(comp.rs)}_{_fmt_num(comp.v_z)}"
            else:
                raw_m = comp.model_name.strip() or comp.name
                m_key = f"d_{_sanitize_ident(raw_m)}_{_fmt_num(comp.is_sat)}_{_fmt_num(comp.n)}_{_fmt_num(comp.rs)}_{_fmt_num(comp.bv)}"
            m_name = f"m_{_sanitize_ident(m_key)}"
            if m_name not in model_defs:
                extra_d = ""
                ratings = getattr(comp, "ratings", {}) or {}
                if "cjo" in ratings and float(ratings["cjo"]) > 0.0:
                    extra_d += f" CJO={float(ratings['cjo']):.6g}"
                model_defs[m_name] = (
                    f".MODEL {m_name} D(IS={comp.is_sat:.6g} N={comp.n:.6g} RS={comp.rs:.6g} "
                    f"BV={comp.bv:.6g} IBV={comp.ibv:.6g}{extra_d})"
                )
            body_lines.append(f"{d_name} {map_node(comp.nodes[0])} {map_node(comp.nodes[1])} {m_name}")
            continue

        if isinstance(comp, BJTBase):
            q_name = _spice_elem_name("q", comp.name, used_elems)
            spice_to_ohm_comp[q_name] = comp.name
            kind = "NPN" if comp.component_type == "npn_bjt" else "PNP"
            m_sig = f"{kind}_{_sanitize_ident(comp.model_name)}_{_fmt_num(comp.beta_f)}_{_fmt_num(comp.i_s)}_{_fmt_num(comp.v_af)}_{_fmt_num(comp.beta_r)}"
            m_name = f"m_{_sanitize_ident(m_sig)}"
            if m_name not in model_defs:
                model_defs[m_name] = (
                    f".MODEL {m_name} {kind}(BF={comp.beta_f:.6g} BR={comp.beta_r:.6g} "
                    f"IS={comp.i_s:.6g} VAF={comp.v_af:.6g})"
                )
            # Ohmbench BJT nodes = (B, C, E) -> SPICE Q card = C B E
            nb = map_node(comp.nodes[0])
            nc = map_node(comp.nodes[1])
            ne = map_node(comp.nodes[2])
            body_lines.append(f"{q_name} {nc} {nb} {ne} {m_name}")
            continue

        if isinstance(comp, MOSFETBase):
            m_card = _spice_elem_name("m", comp.name, used_elems)
            spice_to_ohm_comp[m_card] = comp.name
            is_n = comp.component_type == "nmos"
            kind = "NMOS" if is_n else "PMOS"
            vto_val = abs(float(comp.v_th)) if is_n else -abs(float(comp.v_th))
            m_sig = f"{kind}_{_sanitize_ident(comp.model_name)}_{_fmt_num(vto_val)}_{_fmt_num(comp.k_p)}_{_fmt_num(comp.lambda_)}"
            m_name = f"m_{_sanitize_ident(m_sig)}"
            if m_name not in model_defs:
                model_defs[m_name] = (
                    f".MODEL {m_name} {kind}(LEVEL=1 VTO={vto_val:.6g} "
                    f"KP={comp.k_p:.6g} LAMBDA={comp.lambda_:.6g})"
                )
            # Ohmbench MOSFET nodes = (G, D, S) -> SPICE M card = D G S S
            ng = map_node(comp.nodes[0])
            nd = map_node(comp.nodes[1])
            ns = map_node(comp.nodes[2])
            body_lines.append(f"{m_card} {nd} {ng} {ns} {ns} {m_name}")
            continue

        if isinstance(comp, (OpAmp, Comparator)):
            np_node = map_node(comp.nodes[0])
            nn_node = map_node(comp.nodes[1])
            nout = map_node(comp.nodes[2])
            v_pos = float(comp.v_rail_pos)
            v_neg = float(comp.v_rail_neg)
            v_mid = 0.5 * (v_pos + v_neg)
            v_half = max(1e-6, 0.5 * (v_pos - v_neg))
            v_off = float(getattr(comp, "v_offset", 0.0))
            a_ol = float(comp.a_ol)

            rin_n = _spice_elem_name("r", f"{comp.name}_in", used_elems)
            rout_n = _spice_elem_name("r", f"{comp.name}_out", used_elems)
            b_n = _spice_elem_name("b", f"{comp.name}_op", used_elems)
            n_int = make_internal_node(f"{comp.name}_opint")
            for sn in (rin_n, rout_n, b_n):
                spice_to_ohm_comp[sn] = comp.name

            body_lines.append(f"{rin_n} {np_node} {nn_node} {_fmt_num(comp.r_in)}")
            v_diff_expr = (
                f"(V({np_node},{nn_node})-({_fmt_num(v_off)}))"
                if abs(v_off) > 0.0
                else f"V({np_node},{nn_node})"
            )
            body_lines.append(
                f"{b_n} {n_int} 0 V = {_fmt_num(v_mid)} + {_fmt_num(v_half)} * "
                f"tanh(({_fmt_num(a_ol)} * {v_diff_expr} - ({_fmt_num(v_mid)})) / {_fmt_num(v_half)})"
            )
            body_lines.append(f"{rout_n} {n_int} {nout} {_fmt_num(comp.r_out)}")
            continue

    lines: list[str] = [f"* {sanitize_spice_comment(title, fallback='Ohmbench Simulation Deck')}"]
    lines.append(".OPTIONS RELTOL=1e-3 ABSTOL=1e-12 VNTOL=1e-6 GMIN=1e-12 ITL1=300 ITL4=100")
    lines.extend(body_lines)
    if model_defs:
        lines.extend(model_defs.values())
    if subckt_blocks:
        for sub_txt in subckt_blocks.values():
            lines.extend(sub_txt.replace("\r\n", "\n").replace("\r", "\n").splitlines())
    lines.append(".end")
    lines = validate_spice_deck_lines(lines, context="Compiled SPICE netlist")

    spice_to_ohm_nodes = {k: tuple(v) for k, v in spice_to_ohm_lists.items()}
    spice_to_ohm_node = {k: v[0] for k, v in spice_to_ohm_nodes.items() if v}

    return CompiledNgspiceNetlist(
        lines=tuple(lines),
        ohm_to_spice_node=ohm_to_spice,
        spice_to_ohm_nodes=spice_to_ohm_nodes,
        spice_to_ohm_node=spice_to_ohm_node,
        spice_to_ohm_component=spice_to_ohm_comp,
        voltage_source_probes=vsrc_probes,
        resistor_like_branches=r_like_branches,
        ac_source_card=ac_source_card,
        ac_stimulus_amplitude=ac_stim_amp,
        has_explicit_ic=has_explicit_ic,
        flat_components=tuple(flat),
    )


def _lookup_node_vec(
    vectors: dict[str, np.ndarray],
    spice_node: str,
    n_samples: int,
    *,
    dtype: Any = np.float64,
) -> np.ndarray:
    if spice_node == "0":
        return np.zeros(n_samples, dtype=dtype)
    for key in (f"v({spice_node})", spice_node):
        arr = vectors.get(key.lower())
        if arr is not None:
            return arr
    return np.zeros(n_samples, dtype=dtype)


def _extract_scalar_node_voltages(
    compiled: CompiledNgspiceNetlist,
    vectors: dict[str, np.ndarray],
    index: int = 0,
) -> dict[str, float]:
    out: dict[str, float] = {}
    for ohm_node, sp_node in compiled.ohm_to_spice_node.items():
        if sp_node == "0":
            out[ohm_node] = 0.0
            continue
        vec = vectors.get(f"v({sp_node})")
        if vec is None:
            vec = vectors.get(sp_node)
        if vec is not None and len(vec) > 0:
            idx = index if index < len(vec) else -1
            out[ohm_node] = float(np.real(vec[idx]))
        else:
            out[ohm_node] = 0.0
    out.setdefault("0", 0.0)
    return out


def _extract_scalar_branch_currents(
    compiled: CompiledNgspiceNetlist,
    vectors: dict[str, np.ndarray],
    node_voltages: dict[str, float],
    index: int = 0,
) -> dict[str, float]:
    currents: dict[str, float] = {}
    for comp in compiled.flat_components:
        if comp.name in compiled.voltage_source_probes:
            v_card = compiled.voltage_source_probes[comp.name]
            ivec = vectors.get(f"i({v_card})")
            if ivec is None:
                ivec = vectors.get(f"{v_card}#branch")
            if ivec is not None and len(ivec) > 0:
                idx = index if index < len(ivec) else -1
                currents[comp.name] = float(np.real(ivec[idx]))
                continue
        if comp.name in compiled.resistor_like_branches:
            na, nb, r_val = compiled.resistor_like_branches[comp.name]
            va = node_voltages.get(na, 0.0)
            vb = node_voltages.get(nb, 0.0)
            currents[comp.name] = (va - vb) / max(r_val, 1e-12)
            continue
        if isinstance(comp, DCCurrentSource):
            currents[comp.name] = -float(comp.dc_current)
            continue
        if isinstance(comp, Potentiometer):
            va = node_voltages.get(comp.nodes[0], 0.0)
            vw = node_voltages.get(comp.nodes[1], 0.0)
            r_aw = max(1e-3, float(comp.resistance) * float(comp.alpha))
            currents[comp.name] = (va - vw) / r_aw
            continue
        currents[comp.name] = 0.0
    return currents


def _apply_telemetry_to_components(
    circuit: Circuit,
    compiled: CompiledNgspiceNetlist,
    node_voltages: dict[str, float],
    branch_currents: dict[str, float],
    *,
    dt: float = 0.0,
    transient_vectors: dict[str, np.ndarray] | None = None,
) -> None:
    def _v(node: str) -> float:
        return float(node_voltages.get(node, 0.0))

    rms_node_v: dict[str, float] | None = None
    if transient_vectors:
        rms_node_v = {}

    for comp in compiled.flat_components:
        if len(comp.nodes) >= 2:
            v_ab = _v(comp.nodes[0]) - _v(comp.nodes[1])
        else:
            v_ab = 0.0
        i_val = float(branch_currents.get(comp.name, 0.0))

        if isinstance(comp, Voltmeter):
            val = v_ab
            if (
                comp.measurement_mode == "AC_RMS"
                and transient_vectors is not None
                and len(comp.nodes) >= 2
            ):
                sp_a = compiled.ohm_to_spice_node.get(comp.nodes[0], "0")
                sp_b = compiled.ohm_to_spice_node.get(comp.nodes[1], "0")
                n_pts = len(transient_vectors.get("time", ()))
                if n_pts > 0:
                    va_arr = _lookup_node_vec(transient_vectors, sp_a, n_pts)
                    vb_arr = _lookup_node_vec(transient_vectors, sp_b, n_pts)
                    diff = va_arr - vb_arr
                    val = float(math.sqrt(float(np.mean(diff * diff))))
            comp.voltage = v_ab
            comp.current = i_val
            comp.power = v_ab * i_val
            comp.update_reading(val, dt=dt, is_rms=(comp.measurement_mode == "AC_RMS"))
            continue

        if isinstance(comp, Ammeter):
            val = i_val
            if comp.measurement_mode == "AC_RMS" and transient_vectors is not None:
                v_card = compiled.voltage_source_probes.get(comp.name, "")
                ivec = transient_vectors.get(f"i({v_card})") or transient_vectors.get(f"{v_card}#branch")
                if ivec is not None and len(ivec) > 0:
                    val = float(math.sqrt(float(np.mean(ivec * ivec))))
            comp.voltage = v_ab
            comp.current = i_val
            comp.power = v_ab * i_val
            comp.update_reading(val, dt=dt, is_rms=(comp.measurement_mode == "AC_RMS"))
            continue

        if isinstance(comp, Diode):
            try:
                i_d = float(comp.current_at_vd(v_ab))
            except Exception:
                i_d = i_val
            comp.operating_vak = v_ab
            comp.voltage = v_ab
            comp.current = i_d
            comp.power = v_ab * i_d
            continue

        if isinstance(comp, LED):
            if v_ab >= comp.forward_voltage - 0.15:
                i_led = max(0.0, (v_ab - comp.forward_voltage) / 1.0)
            else:
                i_led = v_ab / comp.r_off
            comp.voltage = v_ab
            comp.current = i_led
            comp.power = max(0.0, v_ab * i_led)
            continue

        if isinstance(comp, BJTBase):
            vb, vc, ve = _v(comp.nodes[0]), _v(comp.nodes[1]), _v(comp.nodes[2])
            comp.operating_vbe = vb - ve
            comp.operating_vbc = vb - vc
            try:
                comp.update_operating_point(vb, vc, ve)
            except Exception:
                comp.voltage = vc - ve
            continue

        if isinstance(comp, MOSFETBase):
            vg, vd, vs = _v(comp.nodes[0]), _v(comp.nodes[1]), _v(comp.nodes[2])
            comp.operating_vg = vg
            comp.operating_vd = vd
            comp.operating_vs = vs
            try:
                i_d = float(comp.drain_current_at(vg, vd, vs))
                comp.i_d = i_d
                comp.voltage = vd - vs
                comp.current = i_d
                comp.power = abs((vd - vs) * i_d)
            except Exception:
                comp.voltage = vd - vs
            continue

        if isinstance(comp, LogicProbe):
            vp = _v(comp.nodes[0])
            comp.update_from_voltage(vp)
            continue

        comp.voltage = v_ab
        comp.current = i_val
        comp.power = v_ab * i_val

    sync_custom_chip_telemetry(list(circuit.components), node_voltages)


def run_ngspice_op(circuit: Circuit) -> SolveResult:
    """Compile `circuit`, execute ngspice DC operating point (`op`), and return `SolveResult`."""
    warnings = circuit.validate_topology(regularize_ideal_loops=True)
    compiled = compile_circuit_to_ngspice(circuit, title="Ohmbench OP")
    drv = get_ngspice_driver()
    out = drv.run_deck(compiled.lines, "op")

    node_v = _extract_scalar_node_voltages(compiled, out.vectors, index=0)
    branch_i = _extract_scalar_branch_currents(compiled, out.vectors, node_v, index=0)
    _apply_telemetry_to_components(circuit, compiled, node_v, branch_i)

    return SolveResult(
        node_voltages=node_v,
        branch_currents=branch_i,
        sim_time=0.0,
        dt=0.0,
        integration_method="ngspice_op",
        warnings=list(warnings),
        rebuilt_matrix=True,
    )


def run_ngspice_transient(
    circuit: Circuit,
    duration_s: float,
    dt_s: float,
    max_step_s: float | None = None,
    *,
    resample_uniform: bool = False,
) -> TransientResult:
    """Compile `circuit`, run ngspice transient (`tran`), and return `TransientResult`."""
    if duration_s <= 0.0 or dt_s <= 0.0:
        raise ValueError(f"duration_s and dt_s must be > 0 (got {duration_s}, {dt_s}).")

    warnings = circuit.validate_topology(regularize_ideal_loops=True)
    compiled = compile_circuit_to_ngspice(circuit, title="Ohmbench Transient")
    drv = get_ngspice_driver()

    t_max = max_step_s if (max_step_s is not None and max_step_s > 0.0) else dt_s
    uic_suffix = " uic" if compiled.has_explicit_ic else ""
    cmd = f"tran {_fmt_num(dt_s)} {_fmt_num(duration_s)} 0 {_fmt_num(t_max)}{uic_suffix}"
    out = drv.run_deck(compiled.lines, cmd)

    raw_t = np.asarray(out.vectors.get("time", np.zeros(0, dtype=np.float64)), dtype=np.float64)
    if len(raw_t) == 0:
        raise CircuitError("ngspice transient run returned an empty time vector.")

    # Deduplicate any identical breakpoint timestamps so interpolation & monotonicity hold
    if len(raw_t) > 1:
        keep_mask = np.concatenate(([True], np.diff(raw_t) > 1e-18))
        raw_t_clean = raw_t[keep_mask]
    else:
        keep_mask = None
        raw_t_clean = raw_t

    if resample_uniform:
        n_uni = max(2, int(round(float(duration_s) / float(dt_s))) + 1)
        t_out = np.linspace(0.0, float(duration_s), n_uni, dtype=np.float64)
    else:
        t_out = raw_t_clean

    def _interp_series(arr: np.ndarray) -> np.ndarray:
        real_arr = np.asarray(np.real(arr), dtype=np.float64)
        if keep_mask is not None and len(real_arr) == len(keep_mask):
            real_arr = real_arr[keep_mask]
        if resample_uniform and len(raw_t_clean) >= 2:
            return np.interp(t_out, raw_t_clean, real_arr)
        return real_arr.astype(np.float64, copy=True)

    node_series: dict[str, np.ndarray] = {}
    n_raw = len(raw_t)
    for ohm_node, sp_node in compiled.ohm_to_spice_node.items():
        if sp_node == "0":
            node_series[ohm_node] = np.zeros(len(t_out), dtype=np.float64)
        else:
            raw_v = _lookup_node_vec(out.vectors, sp_node, n_raw)
            node_series[ohm_node] = _interp_series(raw_v)
    node_series.setdefault("0", np.zeros(len(t_out), dtype=np.float64))

    branch_series: dict[str, np.ndarray] = {}
    comp_voltages: dict[str, np.ndarray] = {}
    for comp in compiled.flat_components:
        if len(comp.nodes) >= 2:
            va_s = node_series.get(comp.nodes[0], np.zeros(len(t_out), dtype=np.float64))
            vb_s = node_series.get(comp.nodes[1], np.zeros(len(t_out), dtype=np.float64))
            comp_voltages[comp.name] = va_s - vb_s
        else:
            comp_voltages[comp.name] = np.zeros(len(t_out), dtype=np.float64)

        if comp.name in compiled.voltage_source_probes:
            vc = compiled.voltage_source_probes[comp.name]
            ivec = out.vectors.get(f"i({vc})")
            if ivec is None:
                ivec = out.vectors.get(f"{vc}#branch")
            if ivec is not None and len(ivec) == n_raw:
                branch_series[comp.name] = _interp_series(ivec)
                continue
        if comp.name in compiled.resistor_like_branches:
            na, nb, r_val = compiled.resistor_like_branches[comp.name]
            va_s = node_series.get(na, np.zeros(len(t_out), dtype=np.float64))
            vb_s = node_series.get(nb, np.zeros(len(t_out), dtype=np.float64))
            branch_series[comp.name] = (va_s - vb_s) / max(r_val, 1e-12)
        elif isinstance(comp, DCCurrentSource):
            branch_series[comp.name] = np.full(len(t_out), -float(comp.dc_current), dtype=np.float64)
        else:
            branch_series[comp.name] = np.zeros(len(t_out), dtype=np.float64)

    last_nv = {k: float(v[-1]) for k, v in node_series.items()}
    last_bi = {k: float(v[-1]) for k, v in branch_series.items()}
    _apply_telemetry_to_components(
        circuit,
        compiled,
        last_nv,
        last_bi,
        dt=dt_s,
        transient_vectors=out.vectors,
    )

    return TransientResult(
        times=t_out,
        node_voltages=node_series,
        branch_currents=branch_series,
        component_voltages=comp_voltages,
        warnings=list(warnings),
        matrix_rebuild_count=1,
        step_count=len(t_out),
    )


def run_ngspice_ac(
    circuit: Circuit,
    f_start_hz: float,
    f_stop_hz: float,
    points_per_decade: int = 25,
    source_designator: str | None = None,
    *,
    z0_ohm: float = 50.0,
) -> ACAnalysisResult:
    """Compile `circuit`, execute small-signal `ac dec` in ngspice, and return `ACAnalysisResult`."""
    if f_start_hz <= 0.0 or f_stop_hz < f_start_hz:
        raise ValueError(f"AC sweep bounds must satisfy 0 < f_start <= f_stop (got {f_start_hz}, {f_stop_hz}).")
    if z0_ohm <= 0.0:
        raise ValueError(f"Reference impedance z0_ohm must be > 0, got {z0_ohm}.")

    dc_op = run_ngspice_op(circuit)
    stim_src = _select_ac_source(circuit, source_designator)
    compiled = compile_circuit_to_ngspice(
        circuit,
        title="Ohmbench AC Analysis",
        ac_source_name=stim_src.name,
    )
    drv = get_ngspice_driver()
    ppd = max(1, int(points_per_decade))
    out = drv.run_deck(
        compiled.lines,
        f"ac dec {ppd} {_fmt_num(f_start_hz)} {_fmt_num(f_stop_hz)}",
    )

    freq_raw = out.vectors.get("frequency")
    if freq_raw is None or len(freq_raw) == 0:
        raise CircuitError("ngspice AC sweep returned no frequency vector.")
    freqs = np.asarray(np.real(freq_raw), dtype=np.float64)
    omegas = 2.0 * np.pi * freqs
    n_freqs = len(freqs)

    stim_amp = compiled.ac_stimulus_amplitude or 1.0
    node_phasors: dict[str, np.ndarray] = {}
    node_mag_v: dict[str, np.ndarray] = {}
    node_db: dict[str, np.ndarray] = {}
    node_phase_deg: dict[str, np.ndarray] = {}

    for ohm_node, sp_node in compiled.ohm_to_spice_node.items():
        if sp_node == "0":
            ph = np.zeros(n_freqs, dtype=np.complex128)
        else:
            ph = np.asarray(
                _lookup_node_vec(out.vectors, sp_node, n_freqs, dtype=np.complex128),
                dtype=np.complex128,
            )
        mags = np.abs(ph)
        ref = np.maximum(mags / stim_amp, 1e-15)
        node_phasors[ohm_node] = ph
        node_mag_v[ohm_node] = mags
        node_db[ohm_node] = 20.0 * np.log10(ref)
        node_phase_deg[ohm_node] = np.angle(ph, deg=True)

    if "0" not in node_phasors:
        z_arr = np.zeros(n_freqs, dtype=np.complex128)
        node_phasors["0"] = z_arr
        node_mag_v["0"] = np.zeros(n_freqs, dtype=np.float64)
        node_db["0"] = np.full(n_freqs, -300.0, dtype=np.float64)
        node_phase_deg["0"] = np.zeros(n_freqs, dtype=np.float64)

    z_in_arr = np.full(n_freqs, complex(float("inf"), 0.0), dtype=np.complex128)
    gamma_arr = np.ones(n_freqs, dtype=np.complex128)
    if compiled.ac_source_card:
        i_vec = out.vectors.get(f"i({compiled.ac_source_card})")
        if i_vec is None:
            i_vec = out.vectors.get(f"{compiled.ac_source_card}#branch")
        if i_vec is not None and len(i_vec) == n_freqs:
            i_deliv = -np.asarray(i_vec, dtype=np.complex128)
            for k in range(n_freqs):
                ik = complex(i_deliv[k])
                if abs(ik) > 1e-18:
                    zk = complex(stim_amp, 0.0) / ik
                    z_in_arr[k] = zk
                    gamma_arr[k] = (zk - z0_ohm) / (zk + z0_ohm)

    return ACAnalysisResult(
        frequencies_hz=freqs,
        omega_rad_s=omegas,
        source_name=stim_src.name,
        stimulus_amplitude=float(stim_amp),
        z0_ohm=float(z0_ohm),
        node_phasors=node_phasors,
        node_mag_v=node_mag_v,
        node_db=node_db,
        node_phase_deg=node_phase_deg,
        z_in=z_in_arr,
        gamma=gamma_arr,
        dc_operating_point=dc_op,
    )


def run_ngspice_dc_sweep(
    circuit: Circuit,
    source_designator: str,
    start_v: float,
    stop_v: float,
    step_v: float,
) -> DCSweepResult:
    """Compile `circuit` and run an ngspice DC transfer sweep across `source_designator`."""
    if step_v == 0.0:
        raise ValueError("step_v must be non-zero for DC sweep.")
    compiled = compile_circuit_to_ngspice(circuit, title="Ohmbench DC Sweep")
    sp_src = compiled.voltage_source_probes.get(source_designator)
    if not sp_src:
        raise KeyError(f"Voltage source {source_designator!r} not found in compiled circuit.")

    drv = get_ngspice_driver()
    cmd = f"dc {sp_src} {_fmt_num(start_v)} {_fmt_num(stop_v)} {_fmt_num(step_v)}"
    out = drv.run_deck(compiled.lines, cmd)

    sweep_vec = out.vectors.get("v-sweep")
    if sweep_vec is None:
        sweep_vec = out.vectors.get("sweep")
    if sweep_vec is None or len(sweep_vec) == 0:
        raise CircuitError("ngspice DC sweep returned no sweep axis vector.")
    sw_arr = np.asarray(np.real(sweep_vec), dtype=np.float64)
    n_pts = len(sw_arr)

    node_series: dict[str, np.ndarray] = {}
    for ohm_node, sp_node in compiled.ohm_to_spice_node.items():
        node_series[ohm_node] = np.asarray(
            np.real(_lookup_node_vec(out.vectors, sp_node, n_pts)),
            dtype=np.float64,
        )

    branch_series: dict[str, np.ndarray] = {}
    for comp_name, v_card in compiled.voltage_source_probes.items():
        ivec = out.vectors.get(f"i({v_card})") or out.vectors.get(f"{v_card}#branch")
        if ivec is not None and len(ivec) == n_pts:
            branch_series[comp_name] = np.asarray(np.real(ivec), dtype=np.float64)

    return DCSweepResult(
        source_name=source_designator,
        sweep_values=sw_arr,
        node_voltages=node_series,
        branch_currents=branch_series,
    )

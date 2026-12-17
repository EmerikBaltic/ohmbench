"""Qt-free active small-signal AC impedance analyzer for Benchtop RLC / LCR Meter."""

from __future__ import annotations

from collections import defaultdict, deque
import cmath
from dataclasses import dataclass, field
import math

import numpy as np

from circuitsim.components.base import Component
from circuitsim.components.bjt import BJTBase
from circuitsim.components.buzzer import Buzzer
from circuitsim.components.capacitor import Capacitor
from circuitsim.components.center_tap_transformer import CenterTapTransformer
from circuitsim.components.chip_pin import ChipPin
from circuitsim.components.comparator import Comparator
from circuitsim.components.dc_motor import DCMotor
from circuitsim.components.diode import Diode
from circuitsim.components.function_generator import FunctionGenerator
from circuitsim.components.ground import Ground
from circuitsim.components.inductor import Inductor
from circuitsim.components.led import LED
from circuitsim.components.lightbulb import Lightbulb
from circuitsim.components.logic_gate import LogicGate
from circuitsim.components.logic_probe import LogicProbe
from circuitsim.components.mcu import MCUBlock
from circuitsim.components.meters import Ammeter, Voltmeter
from circuitsim.components.mosfet import MOSFETBase
from circuitsim.components.ne555 import NE555
from circuitsim.components.net_label import NetLabel
from circuitsim.components.opamp import OpAmp
from circuitsim.components.oscilloscope import Oscilloscope
from circuitsim.components.potentiometer import Potentiometer
from circuitsim.components.power import Fuse, SPDTRelay, Transformer
from circuitsim.components.push_button import PushButton
from circuitsim.components.resistor import Resistor
from circuitsim.components.rlc_meter import RLCMeter, _format_clean_freq
from circuitsim.components.sequential import DigitalSequentialBlock
from circuitsim.components.sources import (
    ACVoltageSource,
    DCCurrentSource,
    DCVoltageSource,
    WavVoltageSource,
)
from circuitsim.components.spdt_switch import SPDTSwitch
from circuitsim.components.switch import Switch
from circuitsim.engine.netlist import Circuit

_SI_PREFIXES: tuple[tuple[float, str], ...] = (
    (1e9, "G"),
    (1e6, "M"),
    (1e3, "k"),
    (1.0, ""),
    (1e-3, "m"),
    (1e-6, "µ"),
    (1e-9, "n"),
    (1e-12, "p"),
    (1e-15, "f"),
)


def format_rlc_engineering(value: float | None, unit: str, *, sig_figs: int = 4) -> str:
    """Format a finite value using SI prefixes with zero scientific notation (`1e+03`)."""
    if value is None:
        return "---"
    val = float(value)
    if not math.isfinite(val):
        return "∞" if val > 0 else "-∞"
    if abs(val) == 0.0:
        return f"0 {unit}" if unit else "0"

    sign = "-" if val < 0.0 else ""
    abs_val = abs(val)

    chosen_scale = 1e-15
    chosen_prefix = "f"
    for scale, prefix in _SI_PREFIXES:
        if abs_val >= scale * 0.999999:
            chosen_scale = scale
            chosen_prefix = prefix
            break

    scaled = abs_val / chosen_scale
    if scaled >= 999.95 and chosen_scale < 1e9:
        idx = next(i for i, (s, _) in enumerate(_SI_PREFIXES) if s == chosen_scale)
        if idx > 0:
            chosen_scale, chosen_prefix = _SI_PREFIXES[idx - 1]
            scaled = abs_val / chosen_scale

    if scaled >= 100.0:
        decimals = max(0, sig_figs - 3)
    elif scaled >= 10.0:
        decimals = max(1, sig_figs - 2)
    else:
        decimals = max(1, sig_figs - 1)

    num_str = f"{scaled:.{decimals}f}"
    if "." in num_str:
        whole, frac = num_str.split(".", 1)
        frac = frac.rstrip("0")
        if frac:
            num_str = f"{whole}.{frac}"
        elif len(whole) <= 2 and unit in ("F", "H", "Ω"):
            num_str = f"{whole}.0"
        else:
            num_str = whole

    unit_part = f"{chosen_prefix}{unit}" if unit else chosen_prefix
    return f"{sign}{num_str} {unit_part}".strip()


@dataclass(frozen=True)
class RLCMeasurement:
    """Complete small-signal complex impedance measurement result for an `RLCMeter`."""

    valid: bool
    status: str  # "OK", "OPEN", "SHORT", "DISCONNECTED", "ERROR"
    test_frequency_hz: float
    test_voltage_vrms: float
    equivalent_model: str  # "SER" or "PAR"
    detected_type: str  # "R", "L", "C"
    z_complex: complex
    z_mag_ohm: float
    phase_deg: float
    r_series_ohm: float
    x_series_ohm: float
    r_parallel_ohm: float | None
    l_series_h: float | None
    c_series_f: float | None
    l_parallel_h: float | None
    c_parallel_f: float | None
    q_factor: float | None
    d_factor: float | None
    esr_ohm: float
    external_sources_detected: list[str] = field(default_factory=list)
    primary_label: str = ""
    primary_value_text: str = ""
    secondary_text: str = ""


def _resolve_meter(circuit: Circuit, meter: RLCMeter | str) -> RLCMeter:
    if isinstance(meter, RLCMeter):
        return meter
    comp = circuit.get_component(str(meter))
    if not isinstance(comp, RLCMeter):
        raise TypeError(f"Component {meter!r} is not an RLCMeter.")
    return comp


def _is_enabled_external_source(comp: Component) -> bool:
    if isinstance(comp, FunctionGenerator):
        return bool(comp.output_enabled)
    return isinstance(
        comp,
        (DCVoltageSource, ACVoltageSource, DCCurrentSource, WavVoltageSource),
    )


def _component_coupled_groups(comp: Component) -> list[tuple[str, ...]]:
    """Return node groups coupled inside `comp` for connected-subgraph discovery."""
    if isinstance(comp, (Ground, NetLabel, ChipPin)):
        return []
    if isinstance(comp, SPDTRelay):
        return [(comp.node_coil_pos, comp.node_coil_neg), (comp.node_com, comp.node_no, comp.node_nc)]
    if isinstance(comp, SPDTSwitch):
        active = comp.node_a if comp.position == "A" else comp.node_b
        return [(comp.node_com, active)]
    if isinstance(comp, Transformer):
        return [(comp.nodes[0], comp.nodes[1], comp.nodes[2], comp.nodes[3])]
    if isinstance(comp, CenterTapTransformer):
        return [(comp.node_p1, comp.node_p2, comp.node_s1, comp.node_ct, comp.node_s2)]
    if isinstance(comp, Potentiometer):
        return [(comp.node_a, comp.node_w, comp.node_b)]
    if isinstance(comp, Oscilloscope):
        return [comp.nodes]
    if len(comp.nodes) >= 2:
        return [tuple(comp.nodes)]
    return []


def _passive_coupled_groups(comp: Component) -> list[tuple[str, ...]]:
    """Return conductive/reactive passive node groups (excluding open active sources)."""
    if isinstance(
        comp,
        (DCVoltageSource, ACVoltageSource, FunctionGenerator, DCCurrentSource, WavVoltageSource),
    ):
        return []
    return _component_coupled_groups(comp)


def _stamp_complex_admittance(
    mat: np.ndarray,
    node_to_idx: dict[str, int],
    node_a: str,
    node_b: str,
    y: complex,
) -> None:
    ia = node_to_idx.get(node_a)
    ib = node_to_idx.get(node_b)
    if ia is not None:
        mat[ia, ia] += y
    if ib is not None:
        mat[ib, ib] += y
    if ia is not None and ib is not None:
        mat[ia, ib] -= y
        mat[ib, ia] -= y


def _make_non_ok_measurement(
    *,
    status: str,
    freq_hz: float,
    vrms: float,
    eq_model: str,
    ext_sources: list[str],
    z_complex: complex,
    z_mag_ohm: float,
) -> RLCMeasurement:
    is_short = status == "SHORT"
    return RLCMeasurement(
        valid=is_short,
        status=status,
        test_frequency_hz=freq_hz,
        test_voltage_vrms=vrms,
        equivalent_model=eq_model,
        detected_type="R",
        z_complex=z_complex,
        z_mag_ohm=z_mag_ohm,
        phase_deg=0.0,
        r_series_ohm=0.0 if is_short else math.inf,
        x_series_ohm=0.0,
        r_parallel_ohm=0.0 if is_short else None,
        l_series_h=None,
        c_series_f=None,
        l_parallel_h=None,
        c_parallel_f=None,
        q_factor=0.0 if is_short else None,
        d_factor=None,
        esr_ohm=0.0 if is_short else math.inf,
        external_sources_detected=ext_sources,
        primary_label=status,
        primary_value_text=status,
        secondary_text=(
            "0.0 Ω | Terminals shorted together"
            if is_short
            else "Open circuit — connect component across HI & LO"
        ),
    )


def _format_measurement_texts(
    *,
    mode: str,
    eq_model: str,
    detected_type: str,
    z_mag_ohm: float,
    phase_deg: float,
    r_series_ohm: float,
    x_series_ohm: float,
    r_parallel_ohm: float | None,
    l_series_h: float | None,
    c_series_f: float | None,
    l_parallel_h: float | None,
    c_parallel_f: float | None,
    q_factor: float | None,
    d_factor: float | None,
    esr_ohm: float,
) -> tuple[str, str, str]:
    eff = detected_type if mode == "AUTO" else mode
    z_str = format_rlc_engineering(z_mag_ohm, "Ω")
    esr_str = format_rlc_engineering(esr_ohm, "Ω")
    q_str = f"{q_factor:.2f}" if (q_factor is not None and math.isfinite(q_factor) and q_factor < 1e6) else ("∞" if q_factor is None and detected_type in ("L", "C") else "---")
    d_str = f"{d_factor:.4f}" if (d_factor is not None and math.isfinite(d_factor)) else "---"

    if eff == "C":
        if eq_model == "PAR":
            p_lbl = "Cp"
            p_val = format_rlc_engineering(c_parallel_f, "F") if c_parallel_f is not None else "--- (Ind)"
        else:
            p_lbl = "Cs"
            p_val = format_rlc_engineering(c_series_f, "F") if c_series_f is not None else "--- (Ind)"
        sec = f"D: {d_str} | ESR: {esr_str} | |Z|: {z_str} ∠ {phase_deg:+.1f}°"
    elif eff == "L":
        if eq_model == "PAR":
            p_lbl = "Lp"
            p_val = format_rlc_engineering(l_parallel_h, "H") if l_parallel_h is not None else "--- (Cap)"
        else:
            p_lbl = "Ls"
            p_val = format_rlc_engineering(l_series_h, "H") if l_series_h is not None else "--- (Cap)"
        sec = f"Q: {q_str} | ESR: {esr_str} | |Z|: {z_str} ∠ {phase_deg:+.1f}°"
    elif eff == "Z":
        p_lbl = "|Z|"
        p_val = z_str
        rs_str = format_rlc_engineering(r_series_ohm, "Ω")
        xs_str = format_rlc_engineering(x_series_ohm, "Ω")
        sec = f"θ: {phase_deg:+.1f}° | Rs: {rs_str} | Xs: {xs_str}"
    else:  # "R"
        if eq_model == "PAR" and r_parallel_ohm is not None:
            p_lbl = "Rp"
            p_val = format_rlc_engineering(r_parallel_ohm, "Ω")
        else:
            p_lbl = "Rs"
            p_val = format_rlc_engineering(r_series_ohm, "Ω")
        xs_str = format_rlc_engineering(x_series_ohm, "Ω")
        sec = f"X: {xs_str} | |Z|: {z_str} ∠ {phase_deg:+.1f}°"

    return p_lbl, p_val, sec


def measure_rlc_impedance(
    circuit: Circuit,
    meter: RLCMeter | str,
    *,
    frequency_override_hz: float | None = None,
) -> RLCMeasurement:
    """Measure the small-signal complex impedance across `meter`'s `hi` and `lo` terminals.

    Operates directly on any connected passive/active subgraph without requiring a
    dedicated schematic `Ground` component (referencing `lo` temporarily if needed).
    """
    m_comp = _resolve_meter(circuit, meter)
    freq_hz = (
        max(1.0, min(1e7, float(frequency_override_hz)))
        if frequency_override_hz is not None
        else float(m_comp.test_frequency_hz)
    )
    vrms = float(m_comp.test_voltage_vrms)
    eq_model = m_comp.equivalent_model
    meas_mode = m_comp.measurement_mode

    flat = circuit.flat_components()
    flat_meter = next((c for c in flat if c is m_comp or c.name == m_comp.name), m_comp)
    node_hi = flat_meter.nodes[0]
    node_lo = flat_meter.nodes[1]

    other_comps = [
        c
        for c in flat
        if c is not flat_meter
        and c.name != flat_meter.name
        and not isinstance(c, (Ground, NetLabel, ChipPin, RLCMeter))
    ]

    # Full graph adjacency (including active sources) to detect attached external sources
    full_adj: dict[str, set[str]] = defaultdict(set)
    passive_adj: dict[str, set[str]] = defaultdict(set)
    for comp in other_comps:
        for grp in _component_coupled_groups(comp):
            for u in grp:
                for v in grp:
                    if u != v:
                        full_adj[u].add(v)
        for grp in _passive_coupled_groups(comp):
            for u in grp:
                for v in grp:
                    if u != v:
                        passive_adj[u].add(v)

    reachable_full: set[str] = {node_hi, node_lo}
    q_full: deque[str] = deque((node_hi, node_lo))
    while q_full:
        cur = q_full.popleft()
        for nb in full_adj.get(cur, ()):
            if nb not in reachable_full:
                reachable_full.add(nb)
                q_full.append(nb)

    ext_sources = sorted(
        comp.name
        for comp in other_comps
        if _is_enabled_external_source(comp)
        and any(n in reachable_full for n in comp.nodes)
    )

    def _finish(result: RLCMeasurement) -> RLCMeasurement:
        if frequency_override_hz is None:
            m_comp.last_measurement = result
        return result

    if node_hi == node_lo:
        return _finish(
            _make_non_ok_measurement(
                status="SHORT",
                freq_hz=freq_hz,
                vrms=vrms,
                eq_model=eq_model,
                ext_sources=ext_sources,
                z_complex=complex(0.0, 0.0),
                z_mag_ohm=0.0,
            )
        )

    # Check if there is at least one passive path between HI and LO
    visited_hi: set[str] = {node_hi}
    q_hi: deque[str] = deque((node_hi,))
    while q_hi:
        cur = q_hi.popleft()
        for nb in passive_adj.get(cur, ()):
            if nb not in visited_hi:
                visited_hi.add(nb)
                q_hi.append(nb)

    if node_lo not in visited_hi:
        return _finish(
            _make_non_ok_measurement(
                status="OPEN",
                freq_hz=freq_hz,
                vrms=vrms,
                eq_model=eq_model,
                ext_sources=ext_sources,
                z_complex=complex(math.inf, 0.0),
                z_mag_ohm=math.inf,
            )
        )

    passive_sub_comps = [
        comp
        for comp in other_comps
        if not isinstance(
            comp,
            (
                DCVoltageSource,
                ACVoltageSource,
                FunctionGenerator,
                DCCurrentSource,
                WavVoltageSource,
            ),
        )
        and any(n in visited_hi for n in comp.nodes)
    ]
    sub_nodes: set[str] = {node_hi, node_lo}
    for comp in passive_sub_comps:
        sub_nodes.update(comp.nodes)

    grounded = circuit.grounded_nodes() & sub_nodes
    ref_node = "0" if "0" in grounded else (sorted(grounded)[0] if grounded else node_lo)
    non_ref_nodes = sorted(n for n in sub_nodes if n != ref_node and n not in grounded)
    node_to_idx = {n: idx for idx, n in enumerate(non_ref_nodes)}

    ideal_ammeters = [
        c for c in passive_sub_comps if isinstance(c, Ammeter) and getattr(c, "is_ideal", False)
    ]

    n_nodes = len(non_ref_nodes)
    n_vs = len(ideal_ammeters) + 1  # +1 for the LCR test phasor source
    dim = n_nodes + n_vs
    test_row = n_nodes + len(ideal_ammeters)

    omega = 2.0 * math.pi * freq_hz
    mat_y = np.zeros((dim, dim), dtype=np.complex128)
    rhs_c = np.zeros(dim, dtype=np.complex128)

    gmin = 1e-15
    for idx in range(n_nodes):
        mat_y[idx, idx] += gmin

    for comp in passive_sub_comps:
        if isinstance(comp, (Resistor, DCMotor, Buzzer, Fuse, Lightbulb, Voltmeter, Ammeter)):
            if isinstance(comp, (Voltmeter, Ammeter)) and comp.is_ideal:
                continue
            _stamp_complex_admittance(
                mat_y, node_to_idx, comp.nodes[0], comp.nodes[1], complex(comp.conductance)
            )
        elif isinstance(comp, (LED, Diode)):
            g_lin = comp.companion_model(0.0, "dc")[0]
            _stamp_complex_admittance(
                mat_y, node_to_idx, comp.nodes[0], comp.nodes[1], complex(g_lin)
            )
        elif isinstance(comp, (Transformer, CenterTapTransformer)):
            y_mat = comp.ac_admittance_matrix(omega)
            idxs = [node_to_idx.get(n) for n in comp.nodes]
            for r_i, ri in enumerate(idxs):
                if ri is None:
                    continue
                for c_j, cj in enumerate(idxs):
                    if cj is not None:
                        mat_y[ri, cj] += y_mat[r_i][c_j]
        elif isinstance(comp, (BJTBase, MOSFETBase, OpAmp, Comparator, NE555, SPDTRelay, SPDTSwitch)):
            g_mat, _ = comp.companion_stamp()
            idxs = [node_to_idx.get(n) for n in comp.nodes]
            for r_i, ri in enumerate(idxs):
                if ri is None:
                    continue
                for c_j, cj in enumerate(idxs):
                    if cj is not None:
                        mat_y[ri, cj] += complex(g_mat[r_i][c_j])
        elif isinstance(comp, (Switch, PushButton)):
            y_sw = complex(comp.conductance)
            if getattr(comp, "c_parasitic", 0.0) > 0.0:
                y_sw += 1j * omega * float(comp.c_parasitic)
            _stamp_complex_admittance(mat_y, node_to_idx, comp.nodes[0], comp.nodes[1], y_sw)
        elif isinstance(comp, Capacitor):
            esr = getattr(comp, "esr", 0.0)
            if esr > 0.0:
                denom = 1.0 + 1j * omega * comp.capacitance * esr
                y_c = (1j * omega * comp.capacitance) / denom
            else:
                y_c = 1j * omega * comp.capacitance
            _stamp_complex_admittance(mat_y, node_to_idx, comp.nodes[0], comp.nodes[1], y_c)
        elif isinstance(comp, Inductor):
            r_dc = getattr(comp, "dcr", 0.0)
            z_l = complex(r_dc, omega * comp.inductance)
            y_l = 1.0 / z_l
            _stamp_complex_admittance(mat_y, node_to_idx, comp.nodes[0], comp.nodes[1], y_l)
        elif isinstance(comp, Potentiometer):
            _stamp_complex_admittance(mat_y, node_to_idx, comp.node_a, comp.node_w, complex(comp.g_aw))
            _stamp_complex_admittance(mat_y, node_to_idx, comp.node_w, comp.node_b, complex(comp.g_wb))
        elif isinstance(comp, LogicGate):
            for in_node in comp.input_nodes:
                ii = node_to_idx.get(in_node)
                if ii is not None:
                    mat_y[ii, ii] += comp.g_in
            io = node_to_idx.get(comp.output_node)
            if io is not None:
                mat_y[io, io] += comp.g_out
        elif isinstance(comp, (MCUBlock, DigitalSequentialBlock)):
            for pin, p_node in zip(comp.pin_names, comp.nodes):
                ip = node_to_idx.get(p_node)
                if ip is not None:
                    mat_y[ip, ip] += comp.pin_conductance(pin)
        elif isinstance(comp, Oscilloscope):
            g_mat, _ = comp.companion_stamp(gnd_wired=circuit.is_oscilloscope_gnd_wired(comp))
            idxs = [node_to_idx.get(n) for n in comp.nodes]
            for r_i, ri in enumerate(idxs):
                if ri is None:
                    continue
                for c_j, cj in enumerate(idxs):
                    if cj is not None and g_mat[r_i][c_j] != 0.0:
                        mat_y[ri, cj] += complex(g_mat[r_i][c_j])
        elif isinstance(comp, LogicProbe):
            ip = node_to_idx.get(comp.nodes[0])
            if ip is not None:
                mat_y[ip, ip] += comp.conductance

    for k, amm in enumerate(ideal_ammeters):
        row_k = n_nodes + k
        ia = node_to_idx.get(amm.nodes[0])
        ib = node_to_idx.get(amm.nodes[1])
        if ia is not None:
            mat_y[ia, row_k] += 1.0
            mat_y[row_k, ia] += 1.0
        if ib is not None:
            mat_y[ib, row_k] -= 1.0
            mat_y[row_k, ib] -= 1.0
        mat_y[row_k, row_k] -= 1e-12

    # Inject LCR test voltage source between node_hi and node_lo
    reg_r = 1e-12
    i_hi = node_to_idx.get(node_hi)
    i_lo = node_to_idx.get(node_lo)
    if i_hi is not None:
        mat_y[i_hi, test_row] += 1.0
        mat_y[test_row, i_hi] += 1.0
    if i_lo is not None:
        mat_y[i_lo, test_row] -= 1.0
        mat_y[test_row, i_lo] -= 1.0
    mat_y[test_row, test_row] -= reg_r
    rhs_c[test_row] = complex(vrms, 0.0)

    try:
        sol_c = np.linalg.solve(mat_y, rhs_c)
    except np.linalg.LinAlgError:
        return _finish(
            _make_non_ok_measurement(
                status="ERROR",
                freq_hz=freq_hz,
                vrms=vrms,
                eq_model=eq_model,
                ext_sources=ext_sources,
                z_complex=complex(math.nan, math.nan),
                z_mag_ohm=math.nan,
            )
        )

    i_test = -complex(sol_c[test_row])
    i_mag = abs(i_test)
    if not math.isfinite(i_mag) or i_mag < 1e-12:
        return _finish(
            _make_non_ok_measurement(
                status="OPEN",
                freq_hz=freq_hz,
                vrms=vrms,
                eq_model=eq_model,
                ext_sources=ext_sources,
                z_complex=complex(math.inf, 0.0),
                z_mag_ohm=math.inf,
            )
        )

    z_raw = complex(vrms, 0.0) / i_test - reg_r
    z_mag = abs(z_raw)
    if not math.isfinite(z_mag):
        return _finish(
            _make_non_ok_measurement(
                status="OPEN",
                freq_hz=freq_hz,
                vrms=vrms,
                eq_model=eq_model,
                ext_sources=ext_sources,
                z_complex=complex(math.inf, 0.0),
                z_mag_ohm=math.inf,
            )
        )

    if z_mag < 1e-6:
        return _finish(
            _make_non_ok_measurement(
                status="SHORT",
                freq_hz=freq_hz,
                vrms=vrms,
                eq_model=eq_model,
                ext_sources=ext_sources,
                z_complex=complex(max(0.0, z_raw.real), z_raw.imag),
                z_mag_ohm=float(z_mag),
            )
        )

    r_s = float(z_raw.real)
    x_s = float(z_raw.imag)
    if abs(r_s) < 1e-12 * max(1.0, z_mag):
        r_s = 0.0
    elif r_s < 0.0:
        r_s = 0.0
    if abs(x_s) < 1e-12 * max(1.0, z_mag):
        x_s = 0.0

    z_clean = complex(r_s, x_s)
    z_mag = abs(z_clean)
    phase_deg = math.degrees(cmath.phase(z_clean))

    if abs(phase_deg) < 5.0:
        detected_type = "R"
    elif phase_deg >= 5.0:
        detected_type = "L"
    else:
        detected_type = "C"

    esr_ohm = max(0.0, r_s)
    l_series_h = (x_s / omega) if x_s > 1e-12 * max(1.0, z_mag) else None
    c_series_f = (-1.0 / (omega * x_s)) if x_s < -1e-12 * max(1.0, z_mag) else None

    y_clean = 1.0 / z_clean
    g_p = float(y_clean.real)
    b_p = float(y_clean.imag)
    y_mag = abs(y_clean)
    r_parallel_ohm = (1.0 / g_p) if g_p > 1e-12 * y_mag else None
    c_parallel_f = (b_p / omega) if b_p > 1e-12 * y_mag else None
    l_parallel_h = (-1.0 / (omega * b_p)) if b_p < -1e-12 * y_mag else None

    abs_x = abs(x_s)
    if abs_x <= 1e-12 * max(1.0, z_mag):
        q_factor: float | None = 0.0
        d_factor: float | None = None
    elif r_s <= 1e-12 * max(1.0, z_mag):
        q_factor = None
        d_factor = 0.0
    else:
        q_factor = abs_x / r_s
        d_factor = r_s / abs_x

    p_lbl, p_val, sec = _format_measurement_texts(
        mode=meas_mode,
        eq_model=eq_model,
        detected_type=detected_type,
        z_mag_ohm=z_mag,
        phase_deg=phase_deg,
        r_series_ohm=r_s,
        x_series_ohm=x_s,
        r_parallel_ohm=r_parallel_ohm,
        l_series_h=l_series_h,
        c_series_f=c_series_f,
        l_parallel_h=l_parallel_h,
        c_parallel_f=c_parallel_f,
        q_factor=q_factor,
        d_factor=d_factor,
        esr_ohm=esr_ohm,
    )

    return _finish(
        RLCMeasurement(
            valid=True,
            status="OK",
            test_frequency_hz=freq_hz,
            test_voltage_vrms=vrms,
            equivalent_model=eq_model,
            detected_type=detected_type,
            z_complex=z_clean,
            z_mag_ohm=float(z_mag),
            phase_deg=float(phase_deg),
            r_series_ohm=float(r_s),
            x_series_ohm=float(x_s),
            r_parallel_ohm=r_parallel_ohm,
            l_series_h=l_series_h,
            c_series_f=c_series_f,
            l_parallel_h=l_parallel_h,
            c_parallel_f=c_parallel_f,
            q_factor=q_factor,
            d_factor=d_factor,
            esr_ohm=float(esr_ohm),
            external_sources_detected=ext_sources,
            primary_label=p_lbl,
            primary_value_text=p_val,
            secondary_text=sec,
        )
    )


def sweep_rlc_standard_frequencies(
    circuit: Circuit,
    meter: RLCMeter | str,
) -> list[RLCMeasurement]:
    """Measure impedance across `(100, 120, 1000, 10000, 100000)` Hz without mutating `meter`."""
    m_comp = _resolve_meter(circuit, meter)
    return [
        measure_rlc_impedance(circuit, m_comp, frequency_override_hz=freq)
        for freq in RLCMeter.STANDARD_FREQUENCIES_HZ
    ]


__all__ = [
    "RLCMeasurement",
    "format_rlc_engineering",
    "measure_rlc_impedance",
    "sweep_rlc_standard_frequencies",
]

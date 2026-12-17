"""Qt-free Pro SPICE analysis engine powered by libngspice (Phase S1).

Implements DC Transfer Sweep (with optional secondary nested sweep), Parameter
Sweep (linear/log/list over OP/AC/Transient/DC), Temperature Sweep (`.OPTIONS TEMP`),
Fourier / THD spectrum analysis, Seeded Monte Carlo Tolerance Sweep, and Small-Signal
Noise Spectral Density + Integrated RMS Noise.
"""

from __future__ import annotations

import copy
import csv
from dataclasses import dataclass, field
import math
from pathlib import Path
import re
import threading
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np

from circuitsim.components.capacitor import Capacitor
from circuitsim.components.diode import Diode
from circuitsim.components.inductor import Inductor
from circuitsim.components.resistor import Resistor
from circuitsim.components.sources import ACVoltageSource, DCCurrentSource, DCVoltageSource
from circuitsim.engine.ac_analysis import ACAnalysisResult, _select_ac_source
from circuitsim.engine.errors import CircuitError
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.ngspice_driver import (
    NgspiceDriver,
    NgspiceExecutionError,
    NgspiceRunOutput,
    get_ngspice_driver,
)
from circuitsim.engine.ngspice_netlist import (
    CompiledNgspiceNetlist,
    _fmt_num,
    _lookup_node_vec,
    _prepare_flat_components,
    compile_circuit_to_ngspice,
    run_ngspice_ac,
    run_ngspice_op,
    run_ngspice_transient,
)
from circuitsim.engine.sweep import _set_component_param


ProgressCallback = Callable[[int, int, str], None]


class AnalysisCancelledError(CircuitError):
    """Raised cleanly when a user cancels an in-progress SPICE analysis."""


@dataclass(frozen=True)
class TraceSeries:
    """Single plotted X-Y trace produced by a Pro SPICE analysis."""

    label: str
    x: np.ndarray
    y: np.ndarray
    unit_x: str = ""
    unit_y: str = ""
    color_hint: str | None = None
    visible: bool = True
    group: str = ""

    def __post_init__(self) -> None:
        x_arr = np.asarray(self.x, dtype=np.float64).ravel()
        y_arr = np.asarray(self.y, dtype=np.float64).ravel()
        if len(x_arr) != len(y_arr):
            n = min(len(x_arr), len(y_arr))
            x_arr = x_arr[:n]
            y_arr = y_arr[:n]
        object.__setattr__(self, "x", x_arr)
        object.__setattr__(self, "y", y_arr)


@dataclass
class AnalysisResult:
    """Unified container rendered by SimulationGrapherDialog and exported to CSV/PNG."""

    analysis_type: str
    title: str
    x_label: str
    x_unit: str
    y_label: str
    y_unit: str
    x_log: bool = False
    y_log: bool = False
    traces: list[TraceSeries] = field(default_factory=list)
    measurements: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


def _check_cancelled(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise AnalysisCancelledError("Analysis cancelled by user.")


def _emit_progress(
    cb: ProgressCallback | None,
    step: int,
    total: int,
    message: str,
) -> None:
    if cb is not None:
        cb(step, total, message)


def _trapezoid(y: np.ndarray, x: np.ndarray) -> float:
    fn = getattr(np, "trapezoid", None)
    if fn is not None:
        return float(fn(y, x))
    return float(np.trapz(y, x))  # type: ignore[attr-defined]


def format_eng(value: float, unit: str = "", sig_figs: int = 4) -> str:
    """Format a scalar using SI engineering prefixes cleanly."""
    if not math.isfinite(value):
        return f"nan {unit}".strip()
    if abs(value) < 1e-30:
        return f"0 {unit}".strip()
    prefixes = (
        (-15, "f"),
        (-12, "p"),
        (-9, "n"),
        (-6, "u"),
        (-3, "m"),
        (0, ""),
        (3, "k"),
        (6, "M"),
        (9, "G"),
        (12, "T"),
    )
    exp = int(math.floor(math.log10(abs(value)) / 3.0) * 3)
    exp = max(-15, min(12, exp))
    scaled = value / (10.0**exp)
    if abs(scaled) >= 999.95 and exp < 12:
        exp += 3
        scaled /= 1000.0
    prefix = dict(prefixes).get(exp, "")
    return f"{scaled:.{sig_figs}g} {prefix}{unit}".strip()


def _strip_probe_wrapper(expr: str) -> str:
    raw = expr.strip()
    if raw.lower().startswith("v(") and raw.endswith(")"):
        return raw[2:-1].strip()
    return raw


def _guess_probe_unit(expr: str) -> str:
    s = expr.strip().lstrip("+-").strip()
    low = s.lower()
    if low.startswith("i("):
        return "A"
    if low.startswith("p("):
        return "W"
    return "V"


def _find_spice_source_card(
    compiled: CompiledNgspiceNetlist,
    source_designator: str,
) -> tuple[str, str]:
    """Return `(spice_card_name, kind)` where kind is `'v'` or `'i'`."""
    v_card = compiled.voltage_source_probes.get(source_designator)
    if v_card:
        return v_card, "v"
    for sp_elem, ohm_comp in compiled.spice_to_ohm_component.items():
        if ohm_comp == source_designator and sp_elem.startswith("i"):
            return sp_elem, "i"
    for sp_elem, ohm_comp in compiled.spice_to_ohm_component.items():
        if ohm_comp == source_designator and sp_elem.startswith("v"):
            return sp_elem, "v"
    raise KeyError(
        f"Source {source_designator!r} not found in compiled SPICE circuit."
    )


def _find_diode_spice_cards(compiled: CompiledNgspiceNetlist) -> dict[str, str]:
    """Map Ohmbench diode/LED designator -> ngspice `d_...` element name."""
    out: dict[str, str] = {}
    for sp_elem, ohm_comp in compiled.spice_to_ohm_component.items():
        if sp_elem.startswith("d"):
            out[ohm_comp] = sp_elem
    return out


def _probe_save_extras(
    compiled: CompiledNgspiceNetlist,
    probes: Sequence[str],
) -> list[str]:
    """Collect explicit `@dev[param]` tokens needed for diode/component current probes."""
    diode_cards = _find_diode_spice_cards(compiled)
    extras: list[str] = []
    for p in probes:
        m = re.match(r"^[+-]?\s*i\(\s*([^)]+?)\s*\)$", p.strip(), re.IGNORECASE)
        if not m:
            continue
        cname = m.group(1).strip()
        if cname in diode_cards:
            tok = f"@{diode_cards[cname]}[id]"
            if tok not in extras:
                extras.append(tok)
    return extras


def _inject_before_end(lines: Sequence[str], extra_lines: Sequence[str]) -> list[str]:
    out = [str(ln) for ln in lines]
    if out and out[-1].strip().lower() == ".end":
        return out[:-1] + list(extra_lines) + [out[-1]]
    return out + list(extra_lines)


def _inject_temperature(lines: Sequence[str], temp_c: float) -> list[str]:
    return _inject_before_end(lines, [f".OPTIONS TEMP={float(temp_c):.6g} TNOM=27"])


def _set_source_dc_value(circuit: Circuit, source_name: str, value: float) -> None:
    comp = circuit.get_component(source_name)
    if isinstance(comp, DCVoltageSource):
        comp.dc_voltage = float(value)
    elif isinstance(comp, DCCurrentSource):
        comp.dc_current = float(value)
    elif isinstance(comp, ACVoltageSource):
        comp.dc_offset = float(value)
    else:
        _set_component_param(circuit, source_name, "dc_voltage", float(value))


def _resolve_probe_vector(
    circuit: Circuit,
    compiled: CompiledNgspiceNetlist,
    vectors: Mapping[str, np.ndarray],
    expr: str,
    n_pts: int,
) -> tuple[np.ndarray, str]:
    """Evaluate a probe expression like `V(out)`, `V(a,b)`, `I(R1)`, `-I(V1)`, `I(D1)`."""
    raw = expr.strip()
    sign = 1.0
    if raw.startswith("-"):
        sign = -1.0
        raw = raw[1:].strip()
    elif raw.startswith("+"):
        raw = raw[1:].strip()

    low = raw.lower()
    if low.startswith("i(") and raw.endswith(")"):
        comp_name = raw[2:-1].strip()
        # 1. Resistor-like branch via node voltage difference
        if comp_name in compiled.resistor_like_branches:
            na, nb, r_val = compiled.resistor_like_branches[comp_name]
            sp_a = compiled.ohm_to_spice_node.get(na, "0")
            sp_b = compiled.ohm_to_spice_node.get(nb, "0")
            va = np.real(_lookup_node_vec(dict(vectors), sp_a, n_pts))
            vb = np.real(_lookup_node_vec(dict(vectors), sp_b, n_pts))
            return sign * ((va - vb) / max(r_val, 1e-12)), "A"

        # 2. Voltage source / Ammeter branch current directly from ngspice
        v_card = compiled.voltage_source_probes.get(comp_name)
        if v_card:
            ivec = vectors.get(f"i({v_card})")
            if ivec is None:
                ivec = vectors.get(f"{v_card}#branch")
            if ivec is not None and len(ivec) == n_pts:
                return sign * np.asarray(np.real(ivec), dtype=np.float64), "A"

        # 3. Diode explicit @d_xxx[id] saved current or Shockley fallback
        diode_cards = _find_diode_spice_cards(compiled)
        if comp_name in diode_cards:
            d_card = diode_cards[comp_name]
            for key in (f"@{d_card}[id]", f"i(@{d_card}[id])", f"{d_card}[id]"):
                dvec = vectors.get(key.lower())
                if dvec is not None and len(dvec) == n_pts:
                    return sign * np.asarray(np.real(dvec), dtype=np.float64), "A"
            # Analytical fallback across swept/transient node voltages
            for comp in compiled.flat_components:
                if comp.name == comp_name and isinstance(comp, Diode) and len(comp.nodes) >= 2:
                    sp_a = compiled.ohm_to_spice_node.get(comp.nodes[0], "0")
                    sp_k = compiled.ohm_to_spice_node.get(comp.nodes[1], "0")
                    va = np.real(_lookup_node_vec(dict(vectors), sp_a, n_pts))
                    vk = np.real(_lookup_node_vec(dict(vectors), sp_k, n_pts))
                    vd = va - vk
                    arr = np.array([float(comp.current_at_vd(float(x))) for x in vd], dtype=np.float64)
                    return sign * arr, "A"

        # 4. DC current source fixed value
        for comp in compiled.flat_components:
            if comp.name == comp_name and isinstance(comp, DCCurrentSource):
                return sign * np.full(n_pts, float(comp.dc_current), dtype=np.float64), "A"

        raise KeyError(f"Cannot resolve current probe {expr!r} in circuit.")

    # Differential voltage V(a, b) or single V(node) or bare node name
    if low.startswith("v(") and raw.endswith(")"):
        inner = raw[2:-1].strip()
    else:
        inner = raw

    if "," in inner:
        parts = [p.strip() for p in inner.split(",", 1)]
        sp_a = compiled.ohm_to_spice_node.get(parts[0])
        sp_b = compiled.ohm_to_spice_node.get(parts[1])
        if sp_a is None or sp_b is None:
            raise KeyError(f"Voltage probe node(s) in {expr!r} not found in circuit.")
        va = np.real(_lookup_node_vec(dict(vectors), sp_a, n_pts))
        vb = np.real(_lookup_node_vec(dict(vectors), sp_b, n_pts))
        return sign * (va - vb), "V"

    sp_node = compiled.ohm_to_spice_node.get(inner)
    if sp_node is None:
        if inner == "0":
            sp_node = "0"
        else:
            raise KeyError(f"Node {inner!r} in probe {expr!r} not found in circuit.")
    return sign * np.real(_lookup_node_vec(dict(vectors), sp_node, n_pts)), "V"


def _resolve_scalar_probe(
    circuit: Circuit,
    compiled: CompiledNgspiceNetlist,
    vectors: Mapping[str, np.ndarray],
    expr: str,
) -> tuple[float, str]:
    arr, unit = _resolve_probe_vector(circuit, compiled, vectors, expr, n_pts=1)
    return float(arr[0]), unit


# ---------------------------------------------------------------------------
# 1. DC Transfer Sweep (single or nested secondary source)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DCSweepConfig:
    source_name: str
    start: float
    stop: float
    step: float
    probes: tuple[str, ...] = ("V(out)",)
    secondary_source: str | None = None
    secondary_start: float | None = None
    secondary_stop: float | None = None
    secondary_step: float | None = None


def _build_step_axis(start: float, stop: float, step: float, max_points: int = 5000) -> list[float]:
    s_val = float(start)
    e_val = float(stop)
    d_val = abs(float(step))
    if d_val <= 0.0:
        raise ValueError("Sweep step must be non-zero.")
    direction = 1.0 if e_val >= s_val else -1.0
    d_signed = direction * d_val
    n_approx = int(math.floor(abs(e_val - s_val) / d_val + 1e-9)) + 1
    n_pts = min(max_points, max(1, n_approx))
    vals: list[float] = []
    for k in range(n_pts):
        v = s_val + k * d_signed
        if (direction > 0 and v > e_val + 1e-12) or (direction < 0 and v < e_val - 1e-12):
            break
        vals.append(float(v))
    if not vals:
        vals.append(s_val)
    elif abs(vals[-1] - e_val) > 1e-9 * max(1.0, abs(e_val - s_val)) and abs(vals[-1] - e_val) <= 1.01 * d_val and len(vals) < max_points:
        if (direction > 0 and e_val > vals[-1]) or (direction < 0 and e_val < vals[-1]):
            vals.append(e_val)
    return vals


def run_dc_sweep_analysis(
    circuit: Circuit,
    config: DCSweepConfig,
    *,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> AnalysisResult:
    """Execute a 1D or nested 2D ngspice DC transfer sweep."""
    if config.step == 0.0:
        raise ValueError("DC sweep step must be non-zero.")
    if not config.probes:
        raise ValueError("At least one output probe must be specified.")

    drv = get_ngspice_driver()
    has_secondary = bool(config.secondary_source and config.secondary_source.strip())
    if has_secondary:
        if (
            config.secondary_start is None
            or config.secondary_stop is None
            or config.secondary_step is None
            or config.secondary_step == 0.0
        ):
            raise ValueError("Secondary DC sweep requires start, stop, and non-zero step.")
        sec_vals = _build_step_axis(
            config.secondary_start,
            config.secondary_stop,
            config.secondary_step,
            max_points=100,
        )
    else:
        sec_vals = [0.0]

    traces: list[TraceSeries] = []
    primary_unit = "V"
    y_unit_first = _guess_probe_unit(config.probes[0])
    total = len(sec_vals)

    for idx, sec_v in enumerate(sec_vals):
        _check_cancelled(cancel_event)
        circ_run = copy.deepcopy(circuit) if has_secondary else circuit
        if has_secondary and config.secondary_source:
            _set_source_dc_value(circ_run, config.secondary_source, sec_v)

        compiled = compile_circuit_to_ngspice(circ_run, title="Ohmbench DC Transfer Sweep")
        sp_src, src_kind = _find_spice_source_card(compiled, config.source_name)
        primary_unit = "A" if src_kind == "i" else "V"

        extras = _probe_save_extras(compiled, config.probes)
        deck_lines = _inject_before_end(compiled.lines, [f".SAVE all {' '.join(extras)}"]) if extras else compiled.lines
        cmds = [
            f"dc {sp_src} {_fmt_num(config.start)} {_fmt_num(config.stop)} {_fmt_num(config.step)}"
        ]
        out = drv.run_deck(deck_lines, cmds)

        sw_vec = out.vectors.get("v-sweep")
        if sw_vec is None:
            sw_vec = out.vectors.get("i-sweep")
        if sw_vec is None:
            sw_vec = out.vectors.get("sweep")
        if sw_vec is None or len(sw_vec) == 0:
            raise CircuitError("ngspice DC sweep returned no sweep axis vector.")

        x_arr = np.asarray(np.real(sw_vec), dtype=np.float64)
        n_pts = len(x_arr)
        for p_idx, probe in enumerate(config.probes):
            y_arr, unit_y = _resolve_probe_vector(circ_run, compiled, out.vectors, probe, n_pts)
            if p_idx == 0 and idx == 0:
                y_unit_first = unit_y
            if has_secondary and config.secondary_source:
                sec_lbl = format_eng(sec_v, "V")
                label = f"{probe} [{config.secondary_source}={sec_lbl}]"
                group = probe
            else:
                label = probe
                group = ""
            traces.append(
                TraceSeries(
                    label=label,
                    x=x_arr,
                    y=y_arr,
                    unit_x=primary_unit,
                    unit_y=unit_y,
                    group=group,
                )
            )
        _emit_progress(
            progress_cb,
            idx + 1,
            total,
            f"DC Sweep step {idx + 1}/{total}",
        )

    meas: dict[str, str] = {}
    if traces:
        t0 = traces[0]
        meas["Points"] = str(len(t0.x))
        meas["X Span"] = f"{format_eng(float(t0.x[0]), primary_unit)} .. {format_eng(float(t0.x[-1]), primary_unit)}"
        meas[f"{t0.label} Min"] = format_eng(float(np.min(t0.y)), t0.unit_y)
        meas[f"{t0.label} Max"] = format_eng(float(np.max(t0.y)), t0.unit_y)

    sec_desc = f" (nested {config.secondary_source})" if has_secondary else ""
    return AnalysisResult(
        analysis_type="dc_sweep",
        title=f"DC Sweep: {config.source_name}{sec_desc}",
        x_label=config.source_name,
        x_unit=primary_unit,
        y_label=config.probes[0],
        y_unit=y_unit_first,
        x_log=False,
        y_log=False,
        traces=traces,
        measurements=meas,
        metadata={
            "source_name": config.source_name,
            "secondary_source": config.secondary_source if has_secondary else None,
            "secondary_values": sec_vals if has_secondary else [],
        },
    )


# ---------------------------------------------------------------------------
# 2. Parameter Sweep (linear / log / list over OP, AC, Tran, or DC)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ParameterSweepConfig:
    component_name: str
    parameter: str
    scale: str = "linear"  # "linear" | "log" | "list"
    start: float = 100.0
    stop: float = 10000.0
    num_points: int = 5
    values: tuple[float, ...] = ()
    base_analysis: str = "op"  # "op" | "ac" | "tran" | "dc"
    probes: tuple[str, ...] = ("V(out)",)
    ac_f_start: float = 10.0
    ac_f_stop: float = 1e6
    ac_points_per_decade: int = 20
    ac_source_name: str | None = None
    ac_y_mode: str = "db"  # "db" | "mag" | "phase"
    tran_duration: float = 2e-3
    tran_dt: float = 1e-5
    dc_source_name: str = ""
    dc_start: float = 0.0
    dc_stop: float = 5.0
    dc_step: float = 0.1


def _build_parameter_values(cfg: ParameterSweepConfig) -> list[float]:
    scale = cfg.scale.strip().lower()
    if scale == "list":
        vals = [float(v) for v in cfg.values]
        if not vals:
            raise ValueError("List parameter sweep requires at least one numeric value.")
        return vals
    n = max(2, int(cfg.num_points))
    if scale == "log":
        if cfg.start <= 0.0 or cfg.stop <= 0.0:
            raise ValueError("Logarithmic parameter sweep requires positive start and stop.")
        return [float(v) for v in np.geomspace(cfg.start, cfg.stop, n)]
    if scale == "linear":
        return [float(v) for v in np.linspace(cfg.start, cfg.stop, n)]
    raise ValueError(f"Unsupported sweep scale {cfg.scale!r}; expected linear, log, or list.")


def _unit_for_parameter(param: str) -> str:
    p = param.strip().lower()
    if "res" in p:
        return "Ohm"
    if "cap" in p:
        return "F"
    if "ind" in p:
        return "H"
    if "volt" in p:
        return "V"
    if "curr" in p:
        return "A"
    if "freq" in p:
        return "Hz"
    return ""


def run_parameter_sweep_analysis(
    circuit: Circuit,
    config: ParameterSweepConfig,
    *,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> AnalysisResult:
    """Sweep any component parameter across OP, AC, Transient, or DC using ngspice."""
    drv = get_ngspice_driver()
    param_vals = _build_parameter_values(config)
    mode = config.base_analysis.strip().lower()
    if mode not in ("op", "ac", "tran", "dc"):
        raise ValueError(f"Unsupported base_analysis {config.base_analysis!r}.")
    if not config.probes:
        raise ValueError("At least one output probe must be specified.")

    p_unit = _unit_for_parameter(config.parameter)
    total = len(param_vals)
    traces: list[TraceSeries] = []
    meas: dict[str, str] = {
        "Component": config.component_name,
        "Parameter": config.parameter,
        "Runs": str(total),
    }

    if mode == "op":
        per_probe: dict[str, list[float]] = {p: [] for p in config.probes}
        unit_y_first = _guess_probe_unit(config.probes[0])
        for idx, pval in enumerate(param_vals):
            _check_cancelled(cancel_event)
            circ_copy = copy.deepcopy(circuit)
            _set_component_param(circ_copy, config.component_name, config.parameter, pval)
            compiled = compile_circuit_to_ngspice(circ_copy, title="Ohmbench Parameter Sweep OP")
            extras = _probe_save_extras(compiled, config.probes)
            deck_lines = _inject_before_end(compiled.lines, [f".SAVE all {' '.join(extras)}"]) if extras else compiled.lines
            out = drv.run_deck(deck_lines, "op")
            for p_idx, probe in enumerate(config.probes):
                val, unit_y = _resolve_scalar_probe(circ_copy, compiled, out.vectors, probe)
                if p_idx == 0 and idx == 0:
                    unit_y_first = unit_y
                per_probe[probe].append(val)
            _emit_progress(progress_cb, idx + 1, total, f"{config.component_name}={format_eng(pval, p_unit)}")

        x_arr = np.asarray(param_vals, dtype=np.float64)
        for probe in config.probes:
            y_arr = np.asarray(per_probe[probe], dtype=np.float64)
            unit_y = _guess_probe_unit(probe)
            traces.append(
                TraceSeries(
                    label=probe,
                    x=x_arr,
                    y=y_arr,
                    unit_x=p_unit,
                    unit_y=unit_y,
                )
            )
            meas[f"{probe} Range"] = f"{format_eng(float(np.min(y_arr)), unit_y)} .. {format_eng(float(np.max(y_arr)), unit_y)}"
        return AnalysisResult(
            analysis_type="param_sweep",
            title=f"Parameter Sweep (OP): {config.component_name}.{config.parameter}",
            x_label=f"{config.component_name}.{config.parameter}",
            x_unit=p_unit,
            y_label=config.probes[0],
            y_unit=unit_y_first,
            x_log=(config.scale.strip().lower() == "log"),
            y_log=False,
            traces=traces,
            measurements=meas,
            metadata={"values": param_vals, "mode": mode},
        )

    if mode == "ac":
        y_mode = config.ac_y_mode.strip().lower()
        y_unit = "dB" if y_mode == "db" else ("deg" if y_mode == "phase" else "V")
        y_label = "Magnitude" if y_mode in ("db", "mag") else "Phase"
        for idx, pval in enumerate(param_vals):
            _check_cancelled(cancel_event)
            circ_copy = copy.deepcopy(circuit)
            _set_component_param(circ_copy, config.component_name, config.parameter, pval)
            ac_res = run_ngspice_ac(
                circ_copy,
                f_start_hz=config.ac_f_start,
                f_stop_hz=config.ac_f_stop,
                points_per_decade=config.ac_points_per_decade,
                source_designator=config.ac_source_name,
            )
            pval_str = format_eng(pval, p_unit)
            for probe in config.probes:
                node = _strip_probe_wrapper(probe)
                if y_mode == "phase":
                    y_arr = np.asarray(ac_res.node_phase_deg.get(node, np.zeros_like(ac_res.frequencies_hz)), dtype=np.float64)
                elif y_mode == "mag":
                    y_arr = np.asarray(ac_res.node_mag_v.get(node, np.zeros_like(ac_res.frequencies_hz)), dtype=np.float64)
                else:
                    y_arr = np.asarray(ac_res.node_db.get(node, np.zeros_like(ac_res.frequencies_hz)), dtype=np.float64)
                traces.append(
                    TraceSeries(
                        label=f"{probe} [{config.component_name}={pval_str}]",
                        x=ac_res.frequencies_hz,
                        y=y_arr,
                        unit_x="Hz",
                        unit_y=y_unit,
                        group=probe,
                    )
                )
            _emit_progress(progress_cb, idx + 1, total, f"AC sweep {config.component_name}={pval_str}")

        return AnalysisResult(
            analysis_type="param_sweep",
            title=f"Parameter Sweep (AC): {config.component_name}.{config.parameter}",
            x_label="Frequency",
            x_unit="Hz",
            y_label=y_label,
            y_unit=y_unit,
            x_log=True,
            y_log=False,
            traces=traces,
            measurements=meas,
            metadata={"values": param_vals, "mode": mode},
        )

    if mode == "tran":
        unit_y_first = _guess_probe_unit(config.probes[0])
        for idx, pval in enumerate(param_vals):
            _check_cancelled(cancel_event)
            circ_copy = copy.deepcopy(circuit)
            _set_component_param(circ_copy, config.component_name, config.parameter, pval)
            compiled = compile_circuit_to_ngspice(circ_copy, title="Ohmbench Param Sweep Tran")
            tr = run_ngspice_transient(
                circ_copy,
                duration_s=config.tran_duration,
                dt_s=config.tran_dt,
                max_step_s=config.tran_dt,
                resample_uniform=False,
            )
            pval_str = format_eng(pval, p_unit)
            for p_idx, probe in enumerate(config.probes):
                node = _strip_probe_wrapper(probe)
                y_arr = np.asarray(tr.node_voltages.get(node, np.zeros_like(tr.times)), dtype=np.float64)
                traces.append(
                    TraceSeries(
                        label=f"{probe} [{config.component_name}={pval_str}]",
                        x=tr.times,
                        y=y_arr,
                        unit_x="s",
                        unit_y="V",
                        group=probe,
                    )
                )
            _emit_progress(progress_cb, idx + 1, total, f"Transient {config.component_name}={pval_str}")

        return AnalysisResult(
            analysis_type="param_sweep",
            title=f"Parameter Sweep (Transient): {config.component_name}.{config.parameter}",
            x_label="Time",
            x_unit="s",
            y_label=config.probes[0],
            y_unit=unit_y_first,
            x_log=False,
            y_log=False,
            traces=traces,
            measurements=meas,
            metadata={"values": param_vals, "mode": mode},
        )

    # mode == "dc"
    src_name = config.dc_source_name
    if not src_name:
        for comp in _prepare_flat_components(circuit):
            if isinstance(comp, (DCVoltageSource, DCCurrentSource, ACVoltageSource)):
                src_name = comp.name
                break
    unit_y_first = _guess_probe_unit(config.probes[0])
    for idx, pval in enumerate(param_vals):
        _check_cancelled(cancel_event)
        circ_copy = copy.deepcopy(circuit)
        _set_component_param(circ_copy, config.component_name, config.parameter, pval)
        sub_res = run_dc_sweep_analysis(
            circ_copy,
            DCSweepConfig(
                source_name=src_name,
                start=config.dc_start,
                stop=config.dc_stop,
                step=config.dc_step,
                probes=config.probes,
            ),
            cancel_event=cancel_event,
        )
        pval_str = format_eng(pval, p_unit)
        for tr in sub_res.traces:
            traces.append(
                TraceSeries(
                    label=f"{tr.label} [{config.component_name}={pval_str}]",
                    x=tr.x,
                    y=tr.y,
                    unit_x=tr.unit_x,
                    unit_y=tr.unit_y,
                    group=tr.label,
                )
            )
        _emit_progress(progress_cb, idx + 1, total, f"DC sweep {config.component_name}={pval_str}")

    return AnalysisResult(
        analysis_type="param_sweep",
        title=f"Parameter Sweep (DC): {config.component_name}.{config.parameter}",
        x_label=src_name or "Source",
        x_unit="V",
        y_label=config.probes[0],
        y_unit=unit_y_first,
        x_log=False,
        y_log=False,
        traces=traces,
        measurements=meas,
        metadata={"values": param_vals, "mode": mode},
    )


# ---------------------------------------------------------------------------
# 3. Temperature Sweep (.OPTIONS TEMP=...)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TemperatureSweepConfig:
    temp_start_c: float = -40.0
    temp_stop_c: float = 125.0
    temp_step_c: float = 15.0
    base_analysis: str = "op"  # "op" | "tran" | "ac"
    probes: tuple[str, ...] = ("V(out)",)
    tran_duration: float = 1e-3
    tran_dt: float = 1e-5
    ac_f_start: float = 10.0
    ac_f_stop: float = 1e6
    ac_points_per_decade: int = 20
    ac_source_name: str | None = None


def run_temperature_sweep_analysis(
    circuit: Circuit,
    config: TemperatureSweepConfig,
    *,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> AnalysisResult:
    """Sweep ambient simulation temperature across `.OPTIONS TEMP=...` in ngspice."""
    drv = get_ngspice_driver()
    temps = _build_step_axis(config.temp_start_c, config.temp_stop_c, config.temp_step_c, max_points=500)
    mode = config.base_analysis.strip().lower()
    if mode not in ("op", "tran", "ac"):
        raise ValueError(f"Unsupported base_analysis {config.base_analysis!r} for temperature sweep.")
    if not config.probes:
        raise ValueError("At least one output probe must be specified.")

    total = len(temps)
    traces: list[TraceSeries] = []
    meas: dict[str, str] = {
        "Temp Range": f"{config.temp_start_c:g} .. {config.temp_stop_c:g} C",
        "Points": str(total),
    }

    if mode == "op":
        compiled = compile_circuit_to_ngspice(circuit, title="Ohmbench Temperature Sweep OP")
        extras = _probe_save_extras(compiled, config.probes)
        per_probe: dict[str, list[float]] = {p: [] for p in config.probes}
        unit_y_first = _guess_probe_unit(config.probes[0])

        for idx, tc in enumerate(temps):
            _check_cancelled(cancel_event)
            lines = _inject_temperature(compiled.lines, tc)
            if extras:
                lines = _inject_before_end(lines, [f".SAVE all {' '.join(extras)}"])
            out = drv.run_deck(lines, "op")
            for p_idx, probe in enumerate(config.probes):
                val, unit_y = _resolve_scalar_probe(circuit, compiled, out.vectors, probe)
                if p_idx == 0 and idx == 0:
                    unit_y_first = unit_y
                per_probe[probe].append(val)
            _emit_progress(progress_cb, idx + 1, total, f"TEMP = {tc:g} C")

        x_arr = np.asarray(temps, dtype=np.float64)
        for probe in config.probes:
            y_arr = np.asarray(per_probe[probe], dtype=np.float64)
            unit_y = _guess_probe_unit(probe)
            traces.append(
                TraceSeries(
                    label=probe,
                    x=x_arr,
                    y=y_arr,
                    unit_x="C",
                    unit_y=unit_y,
                )
            )
            if len(x_arr) >= 2 and abs(float(x_arr[-1] - x_arr[0])) > 1e-12:
                slope = float((y_arr[-1] - y_arr[0]) / (x_arr[-1] - x_arr[0]))
                meas[f"{probe} Tempco"] = f"{slope * 1e3:+.3f} m{unit_y}/C" if unit_y == "V" else f"{slope:+.4g} {unit_y}/C"
                meas[f"{probe} @ {x_arr[0]:g}C"] = format_eng(float(y_arr[0]), unit_y)
                meas[f"{probe} @ {x_arr[-1]:g}C"] = format_eng(float(y_arr[-1]), unit_y)

        return AnalysisResult(
            analysis_type="temp_sweep",
            title="Temperature Sweep (OP)",
            x_label="Temperature",
            x_unit="C",
            y_label=config.probes[0],
            y_unit=unit_y_first,
            x_log=False,
            y_log=False,
            traces=traces,
            measurements=meas,
            metadata={"temperatures_c": temps, "mode": mode},
        )

    if mode == "tran":
        compiled = compile_circuit_to_ngspice(circuit, title="Ohmbench Temperature Sweep Tran")
        extras = _probe_save_extras(compiled, config.probes)
        unit_y_first = _guess_probe_unit(config.probes[0])
        for idx, tc in enumerate(temps):
            _check_cancelled(cancel_event)
            lines = _inject_temperature(compiled.lines, tc)
            if extras:
                lines = _inject_before_end(lines, [f".SAVE all {' '.join(extras)}"])
            cmd = f"tran {_fmt_num(config.tran_dt)} {_fmt_num(config.tran_duration)} 0 {_fmt_num(config.tran_dt)}"
            out = drv.run_deck(lines, cmd)
            t_vec = out.vectors.get("time")
            if t_vec is None or len(t_vec) == 0:
                continue
            t_arr = np.asarray(np.real(t_vec), dtype=np.float64)
            n_pts = len(t_arr)
            for probe in config.probes:
                y_arr, unit_y = _resolve_probe_vector(circuit, compiled, out.vectors, probe, n_pts)
                traces.append(
                    TraceSeries(
                        label=f"{probe} [{tc:g} C]",
                        x=t_arr,
                        y=y_arr,
                        unit_x="s",
                        unit_y=unit_y,
                        group=probe,
                    )
                )
            _emit_progress(progress_cb, idx + 1, total, f"TEMP = {tc:g} C")

        return AnalysisResult(
            analysis_type="temp_sweep",
            title="Temperature Sweep (Transient)",
            x_label="Time",
            x_unit="s",
            y_label=config.probes[0],
            y_unit=unit_y_first,
            x_log=False,
            y_log=False,
            traces=traces,
            measurements=meas,
            metadata={"temperatures_c": temps, "mode": mode},
        )

    # mode == "ac"
    compiled = compile_circuit_to_ngspice(
        circuit,
        title="Ohmbench Temperature Sweep AC",
        ac_source_name=config.ac_source_name,
    )
    stim_amp = max(compiled.ac_stimulus_amplitude, 1e-12)
    if compiled.ac_source_card is None:
        _select_ac_source(circuit, config.ac_source_name)
    for idx, tc in enumerate(temps):
        _check_cancelled(cancel_event)
        lines = _inject_temperature(compiled.lines, tc)
        cmd = (
            f"ac dec {max(1, int(config.ac_points_per_decade))} "
            f"{_fmt_num(config.ac_f_start)} {_fmt_num(config.ac_f_stop)}"
        )
        out = drv.run_deck(lines, cmd)
        f_vec = out.vectors.get("frequency")
        if f_vec is None or len(f_vec) == 0:
            continue
        freqs = np.asarray(np.real(f_vec), dtype=np.float64)
        n_f = len(freqs)
        for probe in config.probes:
            node = _strip_probe_wrapper(probe)
            sp = compiled.ohm_to_spice_node.get(node, "0")
            ph = np.asarray(_lookup_node_vec(out.vectors, sp, n_f, dtype=np.complex128), dtype=np.complex128)
            db = 20.0 * np.log10(np.maximum(np.abs(ph) / stim_amp, 1e-15))
            traces.append(
                TraceSeries(
                    label=f"{probe} [{tc:g} C]",
                    x=freqs,
                    y=db,
                    unit_x="Hz",
                    unit_y="dB",
                    group=probe,
                )
            )
        _emit_progress(progress_cb, idx + 1, total, f"TEMP = {tc:g} C")

    return AnalysisResult(
        analysis_type="temp_sweep",
        title="Temperature Sweep (AC)",
        x_label="Frequency",
        x_unit="Hz",
        y_label="Magnitude",
        y_unit="dB",
        x_log=True,
        y_log=False,
        traces=traces,
        measurements=meas,
        metadata={"temperatures_c": temps, "mode": mode},
    )


# ---------------------------------------------------------------------------
# 4. Fourier / THD Analysis (Hann window + NumPy rfft)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FourierConfig:
    probe: str = "V(out)"
    fundamental_hz: float = 1000.0
    num_harmonics: int = 10
    cycles_to_simulate: int = 8
    settle_cycles: int = 2
    steps_per_cycle: int = 256
    y_db: bool = False


def run_fourier_analysis(
    circuit: Circuit,
    config: FourierConfig,
    *,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> AnalysisResult:
    """Run high-resolution ngspice transient and compute Hann-windowed FFT + THD."""
    _check_cancelled(cancel_event)
    f0 = max(1e-3, float(config.fundamental_hz))
    n_harm = max(2, int(config.num_harmonics))
    total_cycles = max(4, int(config.cycles_to_simulate))
    settle = max(0, min(total_cycles - 2, int(config.settle_cycles)))
    spc = max(64, int(config.steps_per_cycle))
    # Guarantee Nyquist captures well above max harmonic
    spc = max(spc, 4 * (n_harm + 2))

    period = 1.0 / f0
    dt = period / spc
    duration = total_cycles * period

    _emit_progress(progress_cb, 0, 2, "Simulating high-res transient...")
    tr = run_ngspice_transient(
        circuit,
        duration_s=duration,
        dt_s=dt,
        max_step_s=dt,
        resample_uniform=False,
    )
    _check_cancelled(cancel_event)
    _emit_progress(progress_cb, 1, 2, "Computing Hann FFT & THD...")

    node = _strip_probe_wrapper(config.probe)
    if node not in tr.node_voltages:
        raise KeyError(f"Probe node {node!r} not found in transient result.")

    raw_t = np.asarray(tr.times, dtype=np.float64)
    raw_v = np.asarray(tr.node_voltages[node], dtype=np.float64)

    analyze_cycles = max(2, total_cycles - settle)
    t_start = settle * period
    t_end = (settle + analyze_cycles) * period
    n_pts = analyze_cycles * spc
    t_u = np.linspace(t_start, t_end, n_pts, endpoint=False)
    v_u = np.interp(t_u, raw_t, raw_v)

    dc_offset = float(np.mean(v_u))
    v_ac = v_u - dc_offset

    window = np.hanning(n_pts)
    w_sum = float(np.sum(window))
    scale = (2.0 / w_sum) if w_sum > 0.0 else (2.0 / max(1, n_pts))
    fft_mag = np.abs(np.fft.rfft(v_ac * window)) * scale
    freqs = np.fft.rfftfreq(n_pts, d=(t_end - t_start) / n_pts)

    # Trim plotted spectrum smoothly right past requested harmonics
    f_limit = min(float(freqs[-1]), (n_harm + 1.5) * f0)
    mask = freqs <= f_limit
    spec_freqs = freqs[mask]
    spec_mag = fft_mag[mask]

    # Sample exact harmonic amplitudes (peak within +-1.5 bins of k*f0)
    df = float(freqs[1] - freqs[0]) if len(freqs) > 1 else f0
    harm_freqs = np.array([(k + 1) * f0 for k in range(n_harm)], dtype=np.float64)
    harm_amps = np.zeros(n_harm, dtype=np.float64)
    for k in range(n_harm):
        fk = harm_freqs[k]
        if fk > float(freqs[-1]):
            continue
        bin_mask = np.abs(freqs - fk) <= max(1.5 * df, 0.05 * f0)
        if np.any(bin_mask):
            harm_amps[k] = float(np.max(fft_mag[bin_mask]))
        else:
            idx = int(np.argmin(np.abs(freqs - fk)))
            harm_amps[k] = float(fft_mag[idx])

    v1 = float(harm_amps[0]) if len(harm_amps) > 0 else 0.0
    harm_sq = float(np.sum(harm_amps[1:] ** 2)) if len(harm_amps) > 1 else 0.0
    thd_ratio = math.sqrt(harm_sq) / max(v1, 1e-18)
    thd_pct = thd_ratio * 100.0
    thd_db = 20.0 * math.log10(max(thd_ratio, 1e-12))

    if config.y_db:
        y_spec = 20.0 * np.log10(np.maximum(spec_mag, 1e-12))
        y_harm = 20.0 * np.log10(np.maximum(harm_amps, 1e-12))
        y_unit = "dBV"
        y_label = "Magnitude (dBV)"
    else:
        y_spec = spec_mag
        y_harm = harm_amps
        y_unit = "V"
        y_label = "Amplitude (Vpk)"

    traces = [
        TraceSeries(
            label=f"FFT Spectrum ({config.probe})",
            x=spec_freqs,
            y=y_spec,
            unit_x="Hz",
            unit_y=y_unit,
        ),
        TraceSeries(
            label="Harmonic Peaks",
            x=harm_freqs,
            y=y_harm,
            unit_x="Hz",
            unit_y=y_unit,
        ),
    ]

    meas: dict[str, str] = {
        "Fundamental (f0)": format_eng(f0, "Hz"),
        "V1 (Peak)": format_eng(v1, "V"),
        "DC Offset": format_eng(dc_offset, "V"),
        "THD (%)": f"{thd_pct:.4f} %",
        "THD (dB)": f"{thd_db:.2f} dB",
    }
    if n_harm >= 2:
        h2_dbc = 20.0 * math.log10(max(float(harm_amps[1]) / max(v1, 1e-18), 1e-12))
        meas["2nd Harmonic (H2)"] = f"{h2_dbc:.2f} dBc ({format_eng(float(harm_amps[1]), 'V')})"
    if n_harm >= 3:
        h3_dbc = 20.0 * math.log10(max(float(harm_amps[2]) / max(v1, 1e-18), 1e-12))
        meas["3rd Harmonic (H3)"] = f"{h3_dbc:.2f} dBc ({format_eng(float(harm_amps[2]), 'V')})"

    _emit_progress(progress_cb, 2, 2, "Fourier / THD complete")
    return AnalysisResult(
        analysis_type="fourier",
        title=f"Fourier / THD Spectrum: {config.probe} (f0={format_eng(f0, 'Hz')})",
        x_label="Frequency",
        x_unit="Hz",
        y_label=y_label,
        y_unit=y_unit,
        x_log=False,
        y_log=False,
        traces=traces,
        measurements=meas,
        metadata={
            "fundamental_hz": f0,
            "dc_offset_v": dc_offset,
            "harmonics_hz": harm_freqs,
            "harmonics_v": harm_amps,
            "thd_percent": thd_pct,
            "thd_db": thd_db,
        },
    )


# ---------------------------------------------------------------------------
# 5. Monte Carlo Tolerance Sweep
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MonteCarloConfig:
    num_runs: int = 30
    resistor_tol_pct: float = 5.0
    capacitor_tol_pct: float = 10.0
    inductor_tol_pct: float = 10.0
    distribution: str = "gaussian"  # "gaussian" | "uniform"
    base_analysis: str = "ac"  # "op" | "ac" | "tran"
    probes: tuple[str, ...] = ("V(out)",)
    seed: int | None = 42
    ac_f_start: float = 10.0
    ac_f_stop: float = 1e6
    ac_points_per_decade: int = 15
    ac_source_name: str | None = None
    ac_y_mode: str = "db"
    tran_duration: float = 1e-3
    tran_dt: float = 1e-5


def _sample_factor(rng: np.random.Generator, tol_pct: float, dist: str) -> float:
    frac = max(0.0, float(tol_pct)) / 100.0
    if frac == 0.0:
        return 1.0
    if dist == "uniform":
        return float(1.0 + rng.uniform(-frac, frac))
    # 3-sigma Gaussian clipped inside +-tol
    sigma = frac / 3.0
    delta = float(np.clip(rng.normal(0.0, sigma), -frac, frac))
    return float(1.0 + delta)


def _perturb_passive_tolerances(
    circuit: Circuit,
    rng: np.random.Generator,
    cfg: MonteCarloConfig,
) -> None:
    dist = cfg.distribution.strip().lower()
    for comp in circuit.components:
        if isinstance(comp, Resistor):
            comp.resistance = max(1e-6, float(comp.resistance) * _sample_factor(rng, cfg.resistor_tol_pct, dist))
        elif isinstance(comp, Capacitor):
            comp.capacitance = max(1e-18, float(comp.capacitance) * _sample_factor(rng, cfg.capacitor_tol_pct, dist))
        elif isinstance(comp, Inductor):
            comp.inductance = max(1e-15, float(comp.inductance) * _sample_factor(rng, cfg.inductor_tol_pct, dist))


def run_monte_carlo_analysis(
    circuit: Circuit,
    config: MonteCarloConfig,
    *,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> AnalysisResult:
    """Run seeded Monte Carlo tolerance trials on ngspice across OP, AC, or Transient."""
    get_ngspice_driver()
    n_runs = max(2, int(config.num_runs))
    mode = config.base_analysis.strip().lower()
    if mode not in ("op", "ac", "tran"):
        raise ValueError(f"Unsupported Monte Carlo base_analysis {config.base_analysis!r}.")
    if not config.probes:
        raise ValueError("At least one output probe must be specified.")

    rng = np.random.default_rng(config.seed)
    primary_probe = config.probes[0]
    node = _strip_probe_wrapper(primary_probe)
    traces: list[TraceSeries] = []
    meas: dict[str, str] = {
        "Runs": str(n_runs),
        "Seed": str(config.seed),
        "Distribution": config.distribution,
        "R / C / L Tol": f"{config.resistor_tol_pct:g}% / {config.capacitor_tol_pct:g}% / {config.inductor_tol_pct:g}%",
    }

    if mode == "op":
        samples: list[float] = []
        for k in range(n_runs):
            _check_cancelled(cancel_event)
            circ_copy = copy.deepcopy(circuit)
            _perturb_passive_tolerances(circ_copy, rng, config)
            op_res = run_ngspice_op(circ_copy)
            samples.append(float(op_res.node_voltages.get(node, 0.0)))
            _emit_progress(progress_cb, k + 1, n_runs, f"Monte Carlo run {k + 1}/{n_runs}")

        arr = np.asarray(samples, dtype=np.float64)
        mean_v = float(np.mean(arr))
        std_v = float(np.std(arr))
        min_v = float(np.min(arr))
        max_v = float(np.max(arr))
        run_idx = np.arange(1, n_runs + 1, dtype=np.float64)
        traces.append(
            TraceSeries(
                label=f"{primary_probe} Samples",
                x=run_idx,
                y=arr,
                unit_x="",
                unit_y="V",
            )
        )
        traces.append(
            TraceSeries(
                label="Mean",
                x=run_idx,
                y=np.full(n_runs, mean_v, dtype=np.float64),
                unit_x="",
                unit_y="V",
            )
        )
        meas["Mean"] = format_eng(mean_v, "V")
        meas["Std Dev"] = format_eng(std_v, "V")
        meas["Min"] = format_eng(min_v, "V")
        meas["Max"] = format_eng(max_v, "V")
        return AnalysisResult(
            analysis_type="monte_carlo",
            title=f"Monte Carlo (OP): {primary_probe} ({n_runs} runs)",
            x_label="Run #",
            x_unit="",
            y_label=primary_probe,
            y_unit="V",
            x_log=False,
            y_log=False,
            traces=traces,
            measurements=meas,
            metadata={"samples": arr, "mean": mean_v, "std": std_v, "min": min_v, "max": max_v},
        )

    if mode == "ac":
        y_mode = config.ac_y_mode.strip().lower()
        y_unit = "dB" if y_mode == "db" else ("deg" if y_mode == "phase" else "V")
        y_label = "Magnitude" if y_mode in ("db", "mag") else "Phase"
        freqs_ref: np.ndarray | None = None
        y_matrix: list[np.ndarray] = []
        cutoffs_hz: list[float] = []

        for k in range(n_runs):
            _check_cancelled(cancel_event)
            circ_copy = copy.deepcopy(circuit)
            _perturb_passive_tolerances(circ_copy, rng, config)
            ac_res = run_ngspice_ac(
                circ_copy,
                f_start_hz=config.ac_f_start,
                f_stop_hz=config.ac_f_stop,
                points_per_decade=config.ac_points_per_decade,
                source_designator=config.ac_source_name,
            )
            if freqs_ref is None:
                freqs_ref = np.asarray(ac_res.frequencies_hz, dtype=np.float64)
            db_arr = np.asarray(ac_res.node_db.get(node, np.zeros_like(ac_res.frequencies_hz)), dtype=np.float64)
            # Estimate -3 dB cutoff below passband max if trace crosses below peak - 3 dB
            peak_db = float(np.max(db_arr)) if len(db_arr) > 0 else 0.0
            target = peak_db - 3.0
            for j in range(1, len(db_arr)):
                if db_arr[j - 1] >= target > db_arr[j]:
                    frac = (target - db_arr[j - 1]) / (db_arr[j] - db_arr[j - 1])
                    f_cut = ac_res.frequencies_hz[j - 1] * (
                        (ac_res.frequencies_hz[j] / ac_res.frequencies_hz[j - 1]) ** frac
                    )
                    cutoffs_hz.append(float(f_cut))
                    break

            if y_mode == "phase":
                y_arr = np.asarray(ac_res.node_phase_deg.get(node, np.zeros_like(ac_res.frequencies_hz)), dtype=np.float64)
            elif y_mode == "mag":
                y_arr = np.asarray(ac_res.node_mag_v.get(node, np.zeros_like(ac_res.frequencies_hz)), dtype=np.float64)
            else:
                y_arr = db_arr

            y_matrix.append(y_arr)
            traces.append(
                TraceSeries(
                    label=f"Run #{k + 1}",
                    x=ac_res.frequencies_hz,
                    y=y_arr,
                    unit_x="Hz",
                    unit_y=y_unit,
                    group="mc_runs",
                )
            )
            _emit_progress(progress_cb, k + 1, n_runs, f"Monte Carlo AC {k + 1}/{n_runs}")

        if freqs_ref is not None and y_matrix:
            mat = np.vstack(y_matrix)
            y_mean = np.mean(mat, axis=0)
            y_min = np.min(mat, axis=0)
            y_max = np.max(mat, axis=0)
            traces.extend([
                TraceSeries(label="Mean", x=freqs_ref, y=y_mean, unit_x="Hz", unit_y=y_unit, group="mc_stats"),
                TraceSeries(label="Min Envelope", x=freqs_ref, y=y_min, unit_x="Hz", unit_y=y_unit, group="mc_stats"),
                TraceSeries(label="Max Envelope", x=freqs_ref, y=y_max, unit_x="Hz", unit_y=y_unit, group="mc_stats"),
            ])
            max_spread = float(np.max(y_max - y_min))
            meas["Max Spread"] = f"{max_spread:.3f} {y_unit}"
        if cutoffs_hz:
            c_arr = np.asarray(cutoffs_hz, dtype=np.float64)
            meas["-3 dB Mean"] = format_eng(float(np.mean(c_arr)), "Hz")
            meas["-3 dB Std Dev"] = format_eng(float(np.std(c_arr)), "Hz")
            meas["-3 dB Min / Max"] = f"{format_eng(float(np.min(c_arr)), 'Hz')} / {format_eng(float(np.max(c_arr)), 'Hz')}"

        return AnalysisResult(
            analysis_type="monte_carlo",
            title=f"Monte Carlo (AC): {primary_probe} ({n_runs} runs)",
            x_label="Frequency",
            x_unit="Hz",
            y_label=y_label,
            y_unit=y_unit,
            x_log=True,
            y_log=False,
            traces=traces,
            measurements=meas,
            metadata={"n_runs": n_runs, "cutoffs_hz": cutoffs_hz},
        )

    # mode == "tran"
    t_ref: np.ndarray | None = None
    y_tran_matrix: list[np.ndarray] = []
    for k in range(n_runs):
        _check_cancelled(cancel_event)
        circ_copy = copy.deepcopy(circuit)
        _perturb_passive_tolerances(circ_copy, rng, config)
        tr = run_ngspice_transient(
            circ_copy,
            duration_s=config.tran_duration,
            dt_s=config.tran_dt,
            max_step_s=config.tran_dt,
            resample_uniform=True,
        )
        t_arr = np.asarray(tr.times, dtype=np.float64)
        y_arr = np.asarray(tr.node_voltages.get(node, np.zeros_like(t_arr)), dtype=np.float64)
        if t_ref is None:
            t_ref = t_arr
        elif len(t_arr) != len(t_ref) or not np.allclose(t_arr, t_ref):
            y_arr = np.interp(t_ref, t_arr, y_arr)
        y_tran_matrix.append(y_arr)
        traces.append(
            TraceSeries(
                label=f"Run #{k + 1}",
                x=t_ref,
                y=y_arr,
                unit_x="s",
                unit_y="V",
                group="mc_runs",
            )
        )
        _emit_progress(progress_cb, k + 1, n_runs, f"Monte Carlo Transient {k + 1}/{n_runs}")

    if t_ref is not None and y_tran_matrix:
        mat = np.vstack(y_tran_matrix)
        y_mean = np.mean(mat, axis=0)
        y_min = np.min(mat, axis=0)
        y_max = np.max(mat, axis=0)
        traces.extend([
            TraceSeries(label="Mean", x=t_ref, y=y_mean, unit_x="s", unit_y="V", group="mc_stats"),
            TraceSeries(label="Min Envelope", x=t_ref, y=y_min, unit_x="s", unit_y="V", group="mc_stats"),
            TraceSeries(label="Max Envelope", x=t_ref, y=y_max, unit_x="s", unit_y="V", group="mc_stats"),
        ])
        meas["Max Envelope Spread"] = format_eng(float(np.max(y_max - y_min)), "V")

    return AnalysisResult(
        analysis_type="monte_carlo",
        title=f"Monte Carlo (Transient): {primary_probe} ({n_runs} runs)",
        x_label="Time",
        x_unit="s",
        y_label=primary_probe,
        y_unit="V",
        x_log=False,
        y_log=False,
        traces=traces,
        measurements=meas,
        metadata={"n_runs": n_runs},
    )


# ---------------------------------------------------------------------------
# 6. Small-Signal Noise Spectral Density & Integrated RMS Noise
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class NoiseConfig:
    output_node: str = "out"
    ref_node: str = "0"
    source_name: str = ""
    f_start_hz: float = 1.0
    f_stop_hz: float = 100e3
    points_per_decade: int = 25


def run_noise_analysis(
    circuit: Circuit,
    config: NoiseConfig,
    *,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> AnalysisResult:
    """Compute output & input-referred noise spectral density + integrated RMS via ngspice `.noise`."""
    _check_cancelled(cancel_event)
    drv = get_ngspice_driver()
    src_name = config.source_name.strip()
    if not src_name:
        stim = _select_ac_source(circuit, None)
        src_name = stim.name

    compiled = compile_circuit_to_ngspice(
        circuit,
        title="Ohmbench Small-Signal Noise Analysis",
        ac_source_name=src_name,
    )
    out_node = _strip_probe_wrapper(config.output_node)
    sp_out = compiled.ohm_to_spice_node.get(out_node)
    if sp_out is None:
        raise KeyError(f"Noise output node {config.output_node!r} not found in circuit.")
    ref_node = _strip_probe_wrapper(config.ref_node or "0")
    sp_ref = compiled.ohm_to_spice_node.get(ref_node, "0")
    sp_src, _ = _find_spice_source_card(compiled, src_name)

    v_out_expr = f"v({sp_out})" if sp_ref == "0" else f"v({sp_out},{sp_ref})"
    f_start = max(1e-3, float(config.f_start_hz))
    f_stop = max(f_start * 1.1, float(config.f_stop_hz))
    ppd = max(5, int(config.points_per_decade))

    _emit_progress(progress_cb, 0, 2, "Running ngspice .noise analysis...")
    cmds = [
        f"noise {v_out_expr} {sp_src} dec {ppd} {_fmt_num(f_start)} {_fmt_num(f_stop)}",
        "setplot noise1",
    ]
    out = drv.run_deck(compiled.lines, cmds)
    _check_cancelled(cancel_event)

    freq_vec = out.vectors.get("frequency")
    onoise_vec = out.vectors.get("onoise_spectrum")
    inoise_vec = out.vectors.get("inoise_spectrum")
    if freq_vec is None or onoise_vec is None or len(freq_vec) == 0:
        raise CircuitError("ngspice .noise analysis returned no spectral density vectors.")

    freqs = np.asarray(np.real(freq_vec), dtype=np.float64)
    onoise = np.maximum(0.0, np.asarray(np.real(onoise_vec), dtype=np.float64))
    traces: list[TraceSeries] = [
        TraceSeries(
            label=f"Output Noise Spectral Density (V({out_node}))",
            x=freqs,
            y=onoise,
            unit_x="Hz",
            unit_y="V/sqrt(Hz)",
        )
    ]
    if inoise_vec is not None and len(inoise_vec) == len(freqs):
        inoise = np.maximum(0.0, np.asarray(np.real(inoise_vec), dtype=np.float64))
        traces.append(
            TraceSeries(
                label=f"Input-Referred Noise ({src_name})",
                x=freqs,
                y=inoise,
                unit_x="Hz",
                unit_y="V/sqrt(Hz)",
            )
        )
    else:
        inoise = None

    onoise_rms = math.sqrt(max(0.0, _trapezoid(onoise**2, freqs)))
    inoise_rms = math.sqrt(max(0.0, _trapezoid(inoise**2, freqs))) if inoise is not None else 0.0

    # Report midband / spot density cleanly
    mid_idx = len(freqs) // 2
    spot_mid = float(onoise[mid_idx])
    spot_max = float(np.max(onoise))

    meas: dict[str, str] = {
        "Bandwidth": f"{format_eng(float(freqs[0]), 'Hz')} .. {format_eng(float(freqs[-1]), 'Hz')}",
        "Integrated Output RMS": format_eng(onoise_rms, "Vrms"),
        f"Spot Output @ {format_eng(float(freqs[mid_idx]), 'Hz')}": format_eng(spot_mid, "V/rtHz"),
        "Peak Output Density": format_eng(spot_max, "V/rtHz"),
    }
    if inoise is not None:
        meas["Integrated Input RMS"] = format_eng(inoise_rms, "Vrms")

    _emit_progress(progress_cb, 2, 2, "Noise analysis complete")
    return AnalysisResult(
        analysis_type="noise",
        title=f"Noise Spectral Density: V({out_node}) wrt {src_name}",
        x_label="Frequency",
        x_unit="Hz",
        y_label="Noise Density",
        y_unit="V/sqrt(Hz)",
        x_log=True,
        y_log=True,
        traces=traces,
        measurements=meas,
        metadata={
            "output_node": out_node,
            "source_name": src_name,
            "integrated_onoise_vrms": onoise_rms,
            "integrated_inoise_vrms": inoise_rms,
            "spot_mid_v_rthz": spot_mid,
        },
    )


# ---------------------------------------------------------------------------
# 7. AC Bode Bridge & Clean CSV Exporter
# ---------------------------------------------------------------------------

def ac_result_to_analysis_result(
    ac_res: ACAnalysisResult,
    *,
    nodes: Sequence[str] | None = None,
    include_phase: bool = False,
    title: str | None = None,
) -> AnalysisResult:
    """Convert an `ACAnalysisResult` from the Bode plotter into an `AnalysisResult`."""
    chosen: list[str] = []
    if nodes:
        chosen = [n for n in nodes if n in ac_res.node_db]
    if not chosen:
        chosen = [n for n in sorted(ac_res.node_db.keys()) if n != "0"][:6]
    if not chosen and ac_res.node_db:
        chosen = list(ac_res.node_db.keys())[:1]

    freqs = np.asarray(ac_res.frequencies_hz, dtype=np.float64)
    traces: list[TraceSeries] = []
    meas: dict[str, str] = {}
    for n in chosen:
        db = np.asarray(ac_res.node_db[n], dtype=np.float64)
        traces.append(
            TraceSeries(
                label=f"|V({n})| (dB)",
                x=freqs,
                y=db,
                unit_x="Hz",
                unit_y="dB",
            )
        )
        if include_phase and n in ac_res.node_phase_deg:
            ph = np.asarray(ac_res.node_phase_deg[n], dtype=np.float64)
            traces.append(
                TraceSeries(
                    label=f"Phase V({n}) (deg)",
                    x=freqs,
                    y=ph,
                    unit_x="Hz",
                    unit_y="deg",
                )
            )
        if len(db) > 0:
            meas[f"|V({n})| Max"] = f"{float(np.max(db)):.2f} dB"

    return AnalysisResult(
        analysis_type="ac_sweep",
        title=title or f"AC Frequency Sweep ({ac_res.source_name})",
        x_label="Frequency",
        x_unit="Hz",
        y_label="Magnitude",
        y_unit="dB",
        x_log=True,
        y_log=False,
        traces=traces,
        measurements=meas,
        metadata={"source_name": ac_res.source_name},
    )


def export_analysis_result_csv(result: AnalysisResult, path: str | Path) -> Path:
    """Write `AnalysisResult` traces + measurements to a well-structured UTF-8 CSV."""
    from circuitsim.io.bom import sanitize_csv_cell

    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    traces = [t for t in result.traces if t.visible] or list(result.traces)

    shared_x = False
    if traces:
        x0 = traces[0].x
        shared_x = all(len(t.x) == len(x0) and np.allclose(t.x, x0, rtol=1e-7, atol=1e-15) for t in traces)

    with dest.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["# Title", sanitize_csv_cell(result.title)])
        writer.writerow(["# Analysis", sanitize_csv_cell(result.analysis_type)])
        for k, v in result.measurements.items():
            writer.writerow([sanitize_csv_cell(f"# {k}"), sanitize_csv_cell(v)])

        if not traces:
            writer.writerow([sanitize_csv_cell(result.x_label), sanitize_csv_cell(result.y_label)])
            return dest

        if shared_x:
            x_hdr = f"{result.x_label} ({result.x_unit})".strip() if result.x_unit else result.x_label
            headers = [sanitize_csv_cell(x_hdr)] + [
                sanitize_csv_cell(f"{t.label} ({t.unit_y})".strip() if t.unit_y else t.label)
                for t in traces
            ]
            writer.writerow(headers)
            x0 = traces[0].x
            for i in range(len(x0)):
                row = [f"{float(x0[i]):.10g}"] + [f"{float(t.y[i]):.10g}" for t in traces]
                writer.writerow(row)
        else:
            headers = []
            for t in traces:
                xu = f" ({t.unit_x or result.x_unit})" if (t.unit_x or result.x_unit) else ""
                yu = f" ({t.unit_y or result.y_unit})" if (t.unit_y or result.y_unit) else ""
                headers.extend(
                    [
                        sanitize_csv_cell(f"{t.label} X{xu}"),
                        sanitize_csv_cell(f"{t.label} Y{yu}"),
                    ]
                )
            writer.writerow(headers)
            max_len = max((len(t.x) for t in traces), default=0)
            for i in range(max_len):
                row = []
                for t in traces:
                    if i < len(t.x):
                        row.extend([f"{float(t.x[i]):.10g}", f"{float(t.y[i]):.10g}"])
                    else:
                        row.extend(["", ""])
                writer.writerow(row)
    return dest

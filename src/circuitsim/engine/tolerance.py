"""Qt-free E12/E24 standard component snapping & Monte Carlo tolerance analyzer."""

from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from circuitsim.components.capacitor import Capacitor
from circuitsim.components.inductor import Inductor
from circuitsim.components.potentiometer import Potentiometer
from circuitsim.components.resistor import Resistor
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.solver import MNASolver

E12_MANTISSAS: tuple[float, ...] = (
    1.0,
    1.2,
    1.5,
    1.8,
    2.2,
    2.7,
    3.3,
    3.9,
    4.7,
    5.6,
    6.8,
    8.2,
)

E24_MANTISSAS: tuple[float, ...] = (
    1.0,
    1.1,
    1.2,
    1.3,
    1.5,
    1.6,
    1.8,
    2.0,
    2.2,
    2.4,
    2.7,
    3.0,
    3.3,
    3.6,
    3.9,
    4.3,
    4.7,
    5.1,
    5.6,
    6.2,
    6.8,
    7.5,
    8.2,
    9.1,
)


def snap_to_e_series(value: float, series: str = "E24") -> float:
    """Round a positive component value to the nearest standard IEC E12 or E24 decade value."""
    val = float(value)
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"Component value must be positive and finite (got {value!r}).")

    s_key = str(series or "E24").strip().upper()
    if s_key == "E12":
        mantissas = E12_MANTISSAS
    elif s_key == "E24":
        mantissas = E24_MANTISSAS
    else:
        raise ValueError(f"Unsupported E-series {series!r}; expected 'E12' or 'E24'.")

    exp = int(math.floor(math.log10(val)))
    log_val = math.log10(val)
    best_cand = val
    best_dist = math.inf
    for dec in (exp - 1, exp, exp + 1):
        scale = 10.0 ** dec
        for m in mantissas:
            cand = m * scale
            dist = abs(math.log10(cand) - log_val)
            if dist < best_dist - 1e-12:
                best_dist = dist
                best_cand = cand
    # Round floating representation to 6 significant digits to strip binary 10**dec noise
    if best_cand == 0.0:
        return 0.0
    digits = 5 - int(math.floor(math.log10(abs(best_cand))))
    return float(round(best_cand, digits))


@dataclass(frozen=True)
class MonteCarloConfig:
    """Configuration for a tolerance-dispersion Monte Carlo DC operating sweep."""

    target_node: str
    n_runs: int = 100
    resistor_tol_pct: float = 5.0
    capacitor_tol_pct: float = 10.0
    inductor_tol_pct: float = 10.0
    distribution: str = "gaussian"  # "gaussian" (3-sigma = tol) or "uniform"
    seed: int | None = 42


@dataclass(frozen=True)
class MonteCarloResult:
    """Statistical summary and sample vector from `run_monte_carlo`."""

    config: MonteCarloConfig
    samples: np.ndarray
    nominal_value: float
    mean: float
    std: float
    min_val: float
    max_val: float
    p5: float
    p95: float
    within_5pct_yield: float  # percentage [0..100] within +/-5% of nominal_value


def run_monte_carlo(circuit: Circuit, config: MonteCarloConfig) -> MonteCarloResult:
    """Run N randomized tolerance trials on passives in `circuit` and compute DC node voltage stats."""
    n_runs = max(1, int(config.n_runs))
    dist = str(config.distribution or "gaussian").strip().lower()
    if dist not in ("gaussian", "uniform"):
        raise ValueError(f"Unsupported distribution {config.distribution!r}.")

    # 1. Solve nominal DC operating point first
    nom_sol = MNASolver(circuit).solve_dc()
    if config.target_node not in nom_sol.node_voltages:
        raise ValueError(
            f"Target node {config.target_node!r} not found in solved circuit nodes: {sorted(nom_sol.node_voltages)}"
        )
    nominal_value = float(nom_sol.node_voltages[config.target_node])

    # 2. Record nominal values of every toleranced component and restore in finally
    randomized_specs: list[tuple[object, str, float, float]] = []
    for comp in circuit.flat_components():
        if isinstance(comp, Resistor):
            if config.resistor_tol_pct > 0.0:
                randomized_specs.append((comp, "resistance", float(comp.resistance), float(config.resistor_tol_pct) / 100.0))
        elif isinstance(comp, Potentiometer):
            if config.resistor_tol_pct > 0.0:
                randomized_specs.append((comp, "resistance", float(comp.resistance), float(config.resistor_tol_pct) / 100.0))
        elif isinstance(comp, Capacitor):
            if config.capacitor_tol_pct > 0.0:
                randomized_specs.append((comp, "capacitance", float(comp.capacitance), float(config.capacitor_tol_pct) / 100.0))
        elif isinstance(comp, Inductor):
            if config.inductor_tol_pct > 0.0:
                randomized_specs.append((comp, "inductance", float(comp.inductance), float(config.inductor_tol_pct) / 100.0))

    rng = np.random.default_rng(config.seed)
    samples = np.empty(n_runs, dtype=np.float64)

    try:
        for run_idx in range(n_runs):
            for comp, attr, nom_val, tol_frac in randomized_specs:
                if dist == "uniform":
                    delta = float(rng.uniform(-tol_frac, tol_frac))
                else:
                    # Standard 3-sigma = nominal tolerance envelope
                    sigma = tol_frac / 3.0
                    delta = max(-0.95, float(rng.normal(0.0, sigma)))
                trial_val = max(1e-12, nom_val * (1.0 + delta))
                if hasattr(comp, "set_parameter_value"):
                    comp.set_parameter_value(attr, trial_val)  # type: ignore[attr-defined]
                else:
                    setattr(comp, attr, trial_val)
            circuit.mark_modified()
            sol = MNASolver(circuit).solve_dc()
            samples[run_idx] = float(sol.node_voltages.get(config.target_node, 0.0))
    finally:
        for comp, attr, nom_val, _tol in randomized_specs:
            if hasattr(comp, "set_parameter_value"):
                comp.set_parameter_value(attr, nom_val)  # type: ignore[attr-defined]
            else:
                setattr(comp, attr, nom_val)
        circuit.mark_modified()

    tol_band = max(0.05 * abs(nominal_value), 1e-6)
    within_mask = np.abs(samples - nominal_value) <= tol_band
    yield_pct = 100.0 * float(np.mean(within_mask))

    return MonteCarloResult(
        config=config,
        samples=samples,
        nominal_value=nominal_value,
        mean=float(np.mean(samples)),
        std=float(np.std(samples)),
        min_val=float(np.min(samples)),
        max_val=float(np.max(samples)),
        p5=float(np.percentile(samples, 5.0)),
        p95=float(np.percentile(samples, 95.0)),
        within_5pct_yield=yield_pct,
    )

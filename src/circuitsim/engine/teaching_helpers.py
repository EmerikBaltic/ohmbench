"""Qt-free engineering teaching helpers: safe ratings, thermal stress, E-series, resistor color bands, differential probes, and component learning info."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any


DEFAULT_SAFE_RATINGS: dict[str, dict[str, float]] = {
    "resistor": {"max_power_w": 0.25},
    "potentiometer": {"max_power_w": 0.25},
    "led": {"max_current_a": 0.020},
    "diode": {"max_current_a": 1.0},
    "zener_diode": {"max_power_w": 0.50},
    "capacitor": {"max_voltage_v": 50.0},
    "dc_motor": {"max_voltage_v": 24.0},
    "buzzer": {"max_voltage_v": 15.0},
}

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

_DIGIT_COLORS: tuple[tuple[str, str], ...] = (
    ("Black", "#18181B"),
    ("Brown", "#78350F"),
    ("Red", "#DC2626"),
    ("Orange", "#EA580C"),
    ("Yellow", "#EAB308"),
    ("Green", "#16A34A"),
    ("Blue", "#2563EB"),
    ("Violet", "#7C3AED"),
    ("Grey", "#6B7280"),
    ("White", "#F8FAFC"),
)

_MULTIPLIER_COLORS: dict[int, tuple[str, str]] = {
    -2: ("Silver", "#94A3B8"),
    -1: ("Gold", "#D97706"),
    0: _DIGIT_COLORS[0],
    1: _DIGIT_COLORS[1],
    2: _DIGIT_COLORS[2],
    3: _DIGIT_COLORS[3],
    4: _DIGIT_COLORS[4],
    5: _DIGIT_COLORS[5],
    6: _DIGIT_COLORS[6],
    7: _DIGIT_COLORS[7],
    8: _DIGIT_COLORS[8],
    9: _DIGIT_COLORS[9],
}


@dataclass(frozen=True)
class ThermalStressInfo:
    """Normalized electrical/thermal stress status for a circuit component."""

    component_name: str
    stress_ratio: float
    actual_value: float
    rated_value: float
    unit: str
    severity: str  # "ok", "warning", "overload"
    message: str


@dataclass(frozen=True)
class ComponentLearningInfo:
    """Context-sensitive educational reference and formulas for a component."""

    title: str
    summary: str
    formulas: tuple[str, ...]
    live_facts: tuple[str, ...]
    tip: str


def _format_qty(val: float, unit: str) -> str:
    mag = abs(float(val))
    if mag == 0.0:
        return f"0 {unit}"
    for exp, prefix in (
        (1e6, "M"),
        (1e3, "k"),
        (1.0, ""),
        (1e-3, "m"),
        (1e-6, "µ"),
        (1e-9, "n"),
        (1e-12, "p"),
    ):
        if mag >= exp * 0.999:
            scaled = val / exp
            return f"{scaled:.3g} {prefix}{unit}"
    return f"{val:.3g} {unit}"


def evaluate_thermal_stress(
    component: Any,
    *,
    voltage: float | None = None,
    current: float | None = None,
    power: float | None = None,
) -> ThermalStressInfo | None:
    """Evaluate component stress against component ratings or `DEFAULT_SAFE_RATINGS`."""
    cname = str(getattr(component, "name", "Part"))
    ctype = str(getattr(component, "component_type", "")).lower()
    ratings = dict(getattr(component, "ratings", {}) or {})
    defaults = DEFAULT_SAFE_RATINGS.get(ctype, {})

    v_val = abs(float(getattr(component, "voltage", 0.0) if voltage is None else voltage))
    i_val = abs(float(getattr(component, "current", 0.0) if current is None else current))
    p_val = abs(
        float(
            getattr(component, "power", v_val * i_val) if power is None else power
        )
    )

    checks: list[tuple[float, float, float, str, str]] = []
    max_p = ratings.get("max_power_w", getattr(component, "max_power_w", defaults.get("max_power_w")))
    if max_p is not None and float(max_p) > 0.0:
        checks.append((p_val / float(max_p), p_val, float(max_p), "W", "power"))

    max_i = ratings.get("max_current_a", getattr(component, "max_current_a", defaults.get("max_current_a")))
    if max_i is not None and float(max_i) > 0.0:
        checks.append((i_val / float(max_i), i_val, float(max_i), "A", "current"))

    max_v = ratings.get("max_voltage_v", getattr(component, "max_voltage_v", defaults.get("max_voltage_v")))
    if max_v is not None and float(max_v) > 0.0:
        checks.append((v_val / float(max_v), v_val, float(max_v), "V", "voltage"))

    if not checks:
        return None

    ratio, actual, rated, unit, metric = max(checks, key=lambda c: c[0])
    if ratio > 1.0 + 1e-6:
        sev = "overload"
        msg = f"{cname}: {_format_qty(actual, unit)} exceeds {_format_qty(rated, unit)} rating"
    elif ratio >= 0.85 - 1e-6:
        sev = "warning"
        msg = f"{cname}: {_format_qty(actual, unit)} near {_format_qty(rated, unit)} limit ({ratio * 100.0:.0f}%)"
    else:
        sev = "ok"
        msg = f"{cname}: {_format_qty(actual, unit)} / {_format_qty(rated, unit)} {metric} ({ratio * 100.0:.0f}%)"

    return ThermalStressInfo(
        component_name=cname,
        stress_ratio=float(ratio),
        actual_value=float(actual),
        rated_value=float(rated),
        unit=unit,
        severity=sev,
        message=msg,
    )


def snap_to_e_series(value: float, series: str = "E24") -> float:
    """Snap a positive scalar value to the nearest standard IEC `E12` or `E24` decade step."""
    val = float(value)
    if not math.isfinite(val) or val <= 0.0:
        return val
    table = E12_MANTISSAS if str(series).strip().upper() == "E12" else E24_MANTISSAS
    exp = int(math.floor(math.log10(val)))
    best = val
    best_dist = float("inf")
    for dec in (exp - 1, exp, exp + 1):
        scale = 10.0 ** dec
        for m in table:
            cand = m * scale
            if cand <= 0.0:
                continue
            dist = abs(math.log10(val) - math.log10(cand))
            if dist < best_dist - 1e-12:
                best_dist = dist
                best = cand
    # Avoid ugly IEEE754 tails like 4700.000000000001
    return float(f"{best:.6g}")


def resistance_to_color_bands(
    ohms: float,
    *,
    bands: int = 4,
    tolerance_pct: float = 5.0,
) -> list[tuple[str, str]]:
    """Convert resistance in Ohms to IEC 60062 4-band or 5-band `(color_name, hex)` tuples."""
    tol_map = {
        1.0: ("Brown", "#78350F"),
        2.0: ("Red", "#DC2626"),
        0.5: ("Green", "#16A34A"),
        0.25: ("Blue", "#2563EB"),
        0.1: ("Violet", "#7C3AED"),
        5.0: ("Gold", "#D97706"),
        10.0: ("Silver", "#94A3B8"),
    }
    tol_band = min(tol_map.items(), key=lambda kv: abs(kv[0] - float(tolerance_pct)))[1]

    r = float(ohms)
    if not math.isfinite(r) or r <= 0.0:
        return [_DIGIT_COLORS[0], _DIGIT_COLORS[0], _DIGIT_COLORS[0], tol_band]

    sig_digits = 3 if int(bands) >= 5 else 2
    exp = int(math.floor(math.log10(r)))
    mult_exp = exp - (sig_digits - 1)
    mant = int(round(r / (10.0 ** mult_exp)))
    upper = 10 ** sig_digits
    if mant >= upper:
        mant //= 10
        mult_exp += 1
    elif mant < (upper // 10):
        mant *= 10
        mult_exp -= 1

    mult_exp = max(-2, min(9, mult_exp))
    digits_str = f"{mant:0{sig_digits}d}"
    result = [_DIGIT_COLORS[max(0, min(9, int(ch)))] for ch in digits_str]
    result.append(_MULTIPLIER_COLORS.get(mult_exp, _DIGIT_COLORS[0]))
    result.append(tol_band)
    return result


def compute_differential_probe(
    node_a: str,
    v_a: float,
    node_b: str,
    v_b: float,
) -> dict[str, Any]:
    """Compute signed differential voltage `ΔV = V(node_a) - V(node_b)` and formatted display text."""
    dv = float(v_a) - float(v_b)
    return {
        "node_a": str(node_a),
        "node_b": str(node_b),
        "v_a": float(v_a),
        "v_b": float(v_b),
        "delta_v": dv,
        "text": f"ΔV({node_a} - {node_b}) = {_format_qty(dv, 'V')}",
    }


def get_component_learning_info(
    component: Any,
    live_telemetry: Any | None = None,
) -> ComponentLearningInfo:
    """Return contextual formulas, summary, and live measurements for `component`."""
    ctype = str(getattr(component, "component_type", "")).lower()
    cname = str(getattr(component, "name", "Part"))

    live_facts: list[str] = []
    v_live = getattr(live_telemetry, "voltage", getattr(component, "voltage", 0.0))
    i_live = getattr(live_telemetry, "current", getattr(component, "current", 0.0))
    p_live = getattr(live_telemetry, "power", float(v_live) * float(i_live))
    if live_telemetry is not None or abs(float(v_live)) > 1e-12 or abs(float(i_live)) > 1e-12:
        live_facts.append(f"Voltage drop V = {_format_qty(float(v_live), 'V')}")
        live_facts.append(f"Branch current I = {_format_qty(float(i_live), 'A')}")
        live_facts.append(f"Power P = {_format_qty(float(p_live), 'W')}")

    if ctype == "resistor":
        r_val = float(getattr(component, "resistance", 1000.0))
        live_facts.insert(0, f"Value R = {_format_qty(r_val, 'Ω')}")
        return ComponentLearningInfo(
            title=f"Resistor ({cname})",
            summary="Limits current and divides voltage proportionally between nodes.",
            formulas=("V = I · R", "P = V · I = I² · R = V² / R", "Vout = Vin · R2 / (R1 + R2)"),
            live_facts=tuple(live_facts),
            tip="Standard quarter-watt resistors stay safe below 0.25 W (try E24 snap for lab values).",
        )
    if ctype == "capacitor":
        c_val = float(getattr(component, "capacitance", 1e-6))
        live_facts.insert(0, f"Capacitance C = {_format_qty(c_val, 'F')}")
        return ComponentLearningInfo(
            title=f"Capacitor ({cname})",
            summary="Stores energy in an electric field, blocks DC steady-state, and passes AC.",
            formulas=("I = C · dV/dt", "Xc = 1 / (2π · f · C)", "τ = R · C"),
            live_facts=tuple(live_facts),
            tip="Watch polarity on electrolytic capacitors and keep DC voltage under rated max V.",
        )
    if ctype == "inductor":
        l_val = float(getattr(component, "inductance", 1e-3))
        live_facts.insert(0, f"Inductance L = {_format_qty(l_val, 'H')}")
        return ComponentLearningInfo(
            title=f"Inductor ({cname})",
            summary="Stores energy in a magnetic field, opposes fast current changes, and conducts DC.",
            formulas=("V = L · dI/dt", "XL = 2π · f · L", "E = ½ · L · I²"),
            live_facts=tuple(live_facts),
            tip="Interrupting inductive current suddenly causes high V = L·dI/dt flyback spikes.",
        )
    if ctype == "led":
        return ComponentLearningInfo(
            title=f"Light-Emitting Diode ({cname})",
            summary="Conducts forward current above Vf (~1.8–3.3 V) to emit light.",
            formulas=("I_LED = (Vs - Vf) / R_limit", "Vf_typ ≈ 1.8 V (Red) .. 3.2 V (Blue/White)"),
            live_facts=tuple(live_facts),
            tip="Always pair an LED with a series current-limiting resistor targeting 5–20 mA.",
        )
    if ctype in ("diode", "zener_diode"):
        return ComponentLearningInfo(
            title=f"{'Zener ' if ctype == 'zener_diode' else ''}Diode ({cname})",
            summary=(
                "Clamps reverse voltage at Vz when reverse-biased via a series resistor."
                if ctype == "zener_diode"
                else "Conducts primarily from Anode to Cathode above forward drop (~0.7 V)."
            ),
            formulas=("I = Is · (exp(Vd / (n·Vt)) - 1)", "Vt ≈ 25.85 mV @ 300 K"),
            live_facts=tuple(live_facts),
            tip="Use reverse breakdown (Zener) or rectification to shape and protect voltage rails.",
        )
    if ctype in ("npn_bjt", "pnp_bjt"):
        return ComponentLearningInfo(
            title=f"{'NPN' if ctype == 'npn_bjt' else 'PNP'} BJT ({cname})",
            summary="Current-controlled transistor where small base current controls collector current.",
            formulas=("Ic = β · Ib", "Ie = Ib + Ic", "Vbe_on ≈ 0.65–0.75 V"),
            live_facts=tuple(live_facts),
            tip="For switching, drive Ib > Ic / 10 to push the transistor cleanly into saturation.",
        )
    if ctype in ("nmos", "pmos"):
        return ComponentLearningInfo(
            title=f"{'N-MOSFET' if ctype == 'nmos' else 'P-MOSFET'} ({cname})",
            summary="Voltage-controlled field-effect transistor with nearly zero DC gate current.",
            formulas=("Id = ½ · kp · (Vgs - Vth)² (Sat)", "Rds_on low when |Vgs| >> |Vth|"),
            live_facts=tuple(live_facts),
            tip="Ensure gate drive exceeds Vth comfortably (or choose logic-level MOSFETs for 5 V/3.3 V).",
        )
    if ctype in ("opamp", "comparator"):
        return ComponentLearningInfo(
            title=f"{'Comparator' if ctype == 'comparator' else 'Op-Amp'} ({cname})",
            summary="High-gain differential amplifier driving Vout according to (V+ - V-).",
            formulas=("Inv Gain = -Rf / Rin", "Non-Inv Gain = 1 + Rf / Rg", "V+ ≈ V- (negative feedback)"),
            live_facts=tuple(live_facts),
            tip="Negative feedback creates linear gain; positive feedback forms a Schmitt trigger.",
        )
    if ctype == "lightbulb":
        return ComponentLearningInfo(
            title=f"Incandescent Lamp ({cname})",
            summary="Heats a resistive filament toward rated brightness when P = V² / R approaches rated wattage.",
            formulas=("R_hot = V_rated² / P_rated", "P = V · I = V² / R_eff", "Brightness = P / P_rated"),
            live_facts=tuple(live_facts),
            tip="Running far above rated power dims safety margin and can trigger filament burnout.",
        )
    if ctype == "dc_motor":
        rpm = float(getattr(component, "rpm", 0.0))
        live_facts.insert(0, f"Speed ≈ {abs(rpm):.0f} RPM ({'CW' if rpm >= 0 else 'CCW'})")
        return ComponentLearningInfo(
            title=f"DC Motor ({cname})",
            summary="Converts DC electrical power into shaft rotation whose speed & direction follow voltage polarity.",
            formulas=("I_arm = V / R_armature", "ω ≈ (V / V_rated) · ω_rated", "P_elec = V · I"),
            live_facts=tuple(live_facts),
            tip="Reverse polarity to reverse rotation, and place a flyback diode across the motor when switching with transistors.",
        )
    if ctype == "buzzer":
        active = bool(getattr(component, "is_active", False))
        live_facts.insert(0, f"State: {'Active Tone' if active else 'Silent (below V_th)'}")
        return ComponentLearningInfo(
            title=f"Piezo Buzzer ({cname})",
            summary="Emits acoustic sound waves when terminal voltage meets or exceeds its threshold voltage.",
            formulas=("Active when |V| ≥ V_th", "I = V / R_load"),
            live_facts=tuple(live_facts),
            tip="Drive buzzers directly from logic outputs, 555 timers, or NPN low-side transistor switches.",
        )
    if ctype == "spdt_relay":
        return ComponentLearningInfo(
            title=f"SPDT Electromechanical Relay ({cname})",
            summary="Electromagnet coil switches COM from NC to NO once coil voltage crosses pull-in threshold.",
            formulas=("V_coil ≥ V_pull_in → COM connects NO", "I_coil = V_coil / R_coil"),
            live_facts=tuple(live_facts),
            tip="Always add an antiparallel flyback diode (1N4007 / 1N4148) across relay coils.",
        )
    if ctype == "fuse":
        return ComponentLearningInfo(
            title=f"Overcurrent Fuse ({cname})",
            summary="Protective low-resistance link that melts open if current exceeds its ampere rating.",
            formulas=("I²·t trip curve", "R_open ≈ 1 GΩ when blown"),
            live_facts=tuple(live_facts),
            tip="Fix the short circuit or overload, then click Reset Fuse to restore continuity.",
        )
    if ctype in ("dc_voltage", "ac_voltage", "function_generator", "dc_current"):
        return ComponentLearningInfo(
            title=f"Source ({cname})",
            summary="Supplies fixed or time-varying potential or current to drive the network.",
            formulas=("P_supplied = V · I", "Ohm's Law: I = V / R_eq"),
            live_facts=tuple(live_facts),
            tip="Never parallel two ideal voltage sources of different values — add series resistance.",
        )
    return ComponentLearningInfo(
        title=f"{cname}",
        summary=f"Circuit element ({ctype}).",
        formulas=("KCL: Σ I_node = 0", "KVL: Σ V_loop = 0"),
        live_facts=tuple(live_facts),
        tip="Hover pins or press Space/Ctrl+K for quick component lookup and tools.",
    )

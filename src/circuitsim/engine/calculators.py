"""Qt-free interactive Electrical Engineering design calculators."""

from __future__ import annotations

from dataclasses import dataclass
import math

from circuitsim.engine.tolerance import E12_MANTISSAS, E24_MANTISSAS, snap_to_e_series

_STANDARD_POWER_RATINGS_W: tuple[float, ...] = (0.125, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0)


@dataclass(frozen=True)
class LEDResistorResult:
    """Result from current-limiting LED series resistor sizing."""

    r_exact_ohm: float
    r_standard_ohm: float
    series: str
    i_actual_a: float
    power_w: float
    recommended_rating_w: float


@dataclass(frozen=True)
class VoltageDividerOption:
    """Ranked standard-series resistor divider pair `(R_top, R_bottom)`."""

    r_top_ohm: float
    r_bottom_ohm: float
    v_out_actual: float
    error_pct: float
    quiescent_current_a: float


@dataclass(frozen=True)
class FilterDesignResult:
    """1st-order RC or 2nd-order RLC filter calculation result."""

    kind: str  # "RC" or "RLC"
    r_ohm: float
    c_f: float
    c_standard_f: float
    l_h: float | None
    f_c_hz: float
    tau_s: float
    q_factor: float
    z0_ohm: float | None


@dataclass(frozen=True)
class Timer555DesignResult:
    """NE555 astable or monostable timing prediction."""

    mode: str  # "astable" or "monostable"
    freq_hz: float
    period_s: float
    duty_pct: float
    t_high_s: float
    t_low_s: float


def _standard_series_grid(
    min_val: float, max_val: float, *, series: str = "E24"
) -> list[float]:
    mantissas = E12_MANTISSAS if str(series).strip().upper() == "E12" else E24_MANTISSAS
    exp_lo = int(math.floor(math.log10(max(min_val, 1e-6)))) - 1
    exp_hi = int(math.ceil(math.log10(max(max_val, 1e-6)))) + 1
    out: list[float] = []
    for exp in range(exp_lo, exp_hi + 1):
        scale = 10.0**exp
        for m in mantissas:
            val = m * scale
            if min_val <= val <= max_val:
                out.append(val)
    return out


def design_led_resistor(
    v_supply: float,
    v_forward: float,
    i_target_a: float,
    *,
    series: str = "E24",
) -> LEDResistorResult:
    """Calculate exact and standard series resistor value, power, and safe wattage rating."""
    vs = float(v_supply)
    vf = float(v_forward)
    i_t = float(i_target_a)
    if vs <= vf:
        raise ValueError(
            f"Supply voltage ({vs:g} V) must exceed LED forward voltage ({vf:g} V)."
        )
    if vf < 0.0 or i_t <= 0.0:
        raise ValueError("Forward voltage must be >= 0 V and target current > 0 A.")

    v_drop = vs - vf
    r_exact = v_drop / i_t
    s_key = "E12" if str(series).strip().upper() == "E12" else "E24"
    r_std = snap_to_e_series(r_exact, series=s_key)
    i_act = v_drop / r_std
    p_w = (v_drop * v_drop) / r_std
    rating = next((w for w in _STANDARD_POWER_RATINGS_W if w >= 2.0 * p_w), 10.0)
    return LEDResistorResult(
        r_exact_ohm=r_exact,
        r_standard_ohm=r_std,
        series=s_key,
        i_actual_a=i_act,
        power_w=p_w,
        recommended_rating_w=rating,
    )


def design_voltage_divider(
    v_in: float,
    v_target: float,
    *,
    r_scale_ohm: float = 10_000.0,
    series: str = "E24",
    top_n: int = 3,
) -> list[VoltageDividerOption]:
    """Find top ranked standard `(R_top, R_bottom)` divider pairs near `r_scale_ohm`."""
    vin = float(v_in)
    vt = float(v_target)
    rs = float(r_scale_ohm)
    if vin <= 0.0 or rs <= 0.0:
        raise ValueError("v_in and r_scale_ohm must be positive.")
    if not (0.0 < vt < vin):
        raise ValueError(f"v_target ({vt:g} V) must lie strictly between 0 and {vin:g} V.")

    s_key = "E12" if str(series).strip().upper() == "E12" else "E24"
    grid = _standard_series_grid(rs * 0.05, rs * 20.0, series=s_key)
    if not grid:
        grid = [snap_to_e_series(rs, series=s_key)]
    ratio = vt / (vin - vt)

    seen: set[tuple[float, float]] = set()
    options: list[VoltageDividerOption] = []
    for r_top in grid:
        r_bot_ideal = r_top * ratio
        # Include snapped E-series value and immediate grid neighbors if present
        r_bot_snap = snap_to_e_series(r_bot_ideal, series=s_key)
        candidates = [r_bot_snap]
        for cand_b in grid:
            if 0.85 * r_bot_snap <= cand_b <= 1.18 * r_bot_snap:
                candidates.append(cand_b)
        for r_bot in candidates:
            pair = (round(r_top, 9), round(r_bot, 9))
            if pair in seen:
                continue
            seen.add(pair)
            v_out = vin * (r_bot / (r_top + r_bot))
            err_pct = 100.0 * abs(v_out - vt) / vt
            i_q = vin / (r_top + r_bot)
            options.append(
                VoltageDividerOption(
                    r_top_ohm=r_top,
                    r_bottom_ohm=r_bot,
                    v_out_actual=v_out,
                    error_pct=err_pct,
                    quiescent_current_a=i_q,
                )
            )

    options.sort(
        key=lambda o: (
            round(o.error_pct, 8),
            abs(math.log10(max(o.r_top_ohm + o.r_bottom_ohm, 1e-9) / rs)),
        )
    )
    return options[: max(1, int(top_n))]


def design_rc_rlc_filter(
    *,
    r_ohm: float = 1000.0,
    c_f: float = 100e-9,
    l_h: float | None = None,
    f_target_hz: float | None = None,
    solve_for: str = "fc",
) -> FilterDesignResult:
    """Compute cutoff/resonant frequency, tau, Q, Z0, or reverse-solve C/L/R for target `f_c`."""
    r = float(r_ohm)
    c = float(c_f)
    l_val = None if (l_h is None or l_h <= 0.0) else float(l_h)
    mode = str(solve_for or "fc").strip().lower()
    if r <= 0.0:
        raise ValueError("Resistance R must be > 0 ohm.")

    if l_val is None:
        if mode == "c" and f_target_hz is not None:
            if f_target_hz <= 0.0:
                raise ValueError("Target frequency must be > 0 Hz.")
            c = 1.0 / (2.0 * math.pi * r * float(f_target_hz))
        elif mode == "r" and f_target_hz is not None:
            if f_target_hz <= 0.0 or c <= 0.0:
                raise ValueError("Target frequency and C must be > 0.")
            r = 1.0 / (2.0 * math.pi * c * float(f_target_hz))
        elif c <= 0.0:
            raise ValueError("Capacitance C must be > 0 F.")
        tau = r * c
        fc = 1.0 / (2.0 * math.pi * tau)
        return FilterDesignResult(
            kind="RC",
            r_ohm=r,
            c_f=c,
            c_standard_f=snap_to_e_series(c, "E24"),
            l_h=None,
            f_c_hz=fc,
            tau_s=tau,
            q_factor=0.5,
            z0_ohm=None,
        )

    if mode == "c" and f_target_hz is not None:
        if f_target_hz <= 0.0:
            raise ValueError("Target frequency must be > 0 Hz.")
        c = 1.0 / (((2.0 * math.pi * float(f_target_hz)) ** 2) * l_val)
    elif mode == "l" and f_target_hz is not None:
        if f_target_hz <= 0.0 or c <= 0.0:
            raise ValueError("Target frequency and C must be > 0.")
        l_val = 1.0 / (((2.0 * math.pi * float(f_target_hz)) ** 2) * c)
    elif c <= 0.0:
        raise ValueError("Capacitance C must be > 0 F.")

    fc = 1.0 / (2.0 * math.pi * math.sqrt(l_val * c))
    z0 = math.sqrt(l_val / c)
    q_val = z0 / r
    tau = 2.0 * l_val / r
    return FilterDesignResult(
        kind="RLC",
        r_ohm=r,
        c_f=c,
        c_standard_f=snap_to_e_series(c, "E24"),
        l_h=l_val,
        f_c_hz=fc,
        tau_s=tau,
        q_factor=q_val,
        z0_ohm=z0,
    )


def design_ne555_timer(
    *,
    mode: str = "astable",
    r_a_ohm: float = 10_000.0,
    r_b_ohm: float = 10_000.0,
    c_f: float = 10e-6,
) -> Timer555DesignResult:
    """Calculate NE555 astable frequency/duty or monostable one-shot pulse width."""
    m_key = str(mode or "astable").strip().lower()
    ra = float(r_a_ohm)
    rb = float(r_b_ohm)
    c = float(c_f)
    if ra <= 0.0 or c <= 0.0:
        raise ValueError("R_A and C must be > 0.")
    if m_key == "monostable":
        t_pulse = math.log(3.0) * ra * c
        return Timer555DesignResult(
            mode="monostable",
            freq_hz=1.0 / t_pulse,
            period_s=t_pulse,
            duty_pct=100.0,
            t_high_s=t_pulse,
            t_low_s=0.0,
        )
    if m_key != "astable":
        raise ValueError(f"Unknown 555 mode {mode!r}; expected 'astable' or 'monostable'.")
    if rb <= 0.0:
        raise ValueError("R_B must be > 0 ohm in astable mode.")
    ln2 = math.log(2.0)
    t_high = ln2 * (ra + rb) * c
    t_low = ln2 * rb * c
    period = t_high + t_low
    return Timer555DesignResult(
        mode="astable",
        freq_hz=1.0 / period,
        period_s=period,
        duty_pct=100.0 * t_high / period,
        t_high_s=t_high,
        t_low_s=t_low,
    )

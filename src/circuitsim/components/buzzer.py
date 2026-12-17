"""Qt-free Piezo Buzzer acoustic load component model."""

from __future__ import annotations

from circuitsim.components.base import Component
from circuitsim.dialogs.value_parser import parse_engineering_value


class Buzzer(Component):
    """Piezo buzzer / acoustic indicator load activated above `threshold_voltage`.

    Physics model:
        - Terminals: Positive (`pos`) and Negative (`neg`).
        - Presents resistive load `r_load` (conductance `1 / r_load`).
        - Considered energized (`is_active`) whenever `|V_term| >= threshold_voltage`.
        - `sound_intensity` scales smoothly from `0.35` at threshold to `1.0` at
          `rated_voltage` (clamped at `1.2` under overdrive).
    """

    def __init__(
        self,
        name: str,
        node_pos: str,
        node_neg: str,
        *,
        r_load: float | str = 100.0,
        threshold_voltage: float | str = 3.0,
        rated_voltage: float | str = 5.0,
        resonance_hz: float | str = 2400.0,
        label: str | None = None,
        show_value: bool = True,
        color: str = "#F59E0B",
    ) -> None:
        super().__init__(
            name=name,
            nodes=(node_pos, node_neg),
            label=label,
            show_value=show_value,
            color=color,
        )
        r_val = parse_engineering_value(r_load)
        v_th = parse_engineering_value(threshold_voltage)
        v_rat = parse_engineering_value(rated_voltage)
        f_res = parse_engineering_value(resonance_hz)
        if r_val <= 0.0:
            raise ValueError(f"Buzzer {name!r}: r_load must be > 0 Ω.")
        if v_th <= 0.0:
            raise ValueError(f"Buzzer {name!r}: threshold_voltage must be > 0 V.")
        if v_rat < v_th:
            v_rat = v_th
        if f_res <= 0.0:
            raise ValueError(f"Buzzer {name!r}: resonance_hz must be > 0 Hz.")

        self.r_load: float = r_val
        self.threshold_voltage: float = v_th
        self.rated_voltage: float = v_rat
        self.resonance_hz: float = f_res

    @property
    def component_type(self) -> str:
        return "buzzer"

    @property
    def conductance(self) -> float:
        return 1.0 / max(1e-6, self.r_load)

    @property
    def is_active(self) -> bool:
        return abs(float(self.voltage)) >= self.threshold_voltage

    @property
    def sound_intensity(self) -> float:
        """Normalized acoustic visual intensity (`0.0` off, `0.35..1.2` active)."""
        v_abs = abs(float(self.voltage))
        if v_abs < self.threshold_voltage:
            return 0.0
        span = max(0.5, self.rated_voltage - self.threshold_voltage)
        frac = (v_abs - self.threshold_voltage) / span
        return max(0.35, min(1.2, 0.35 + 0.65 * frac))

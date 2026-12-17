"""Qt-free DC Motor component model with armature resistance, inertia state & signed RPM."""

from __future__ import annotations

from circuitsim.components.base import Component
from circuitsim.dialogs.value_parser import parse_engineering_value


class DCMotor(Component):
    """DC brushed motor model with armature resistance, polarity-sensitive RPM & rotor state.

    Physics model:
        - Terminals: Positive (`pos`) and Negative (`neg`).
        - Linear armature conductance `G = 1 / r_armature` (plus optional `l_armature`
          metadata used in SPICE export / ngspice netlist compilation).
        - Instantaneous speed `rpm` scales linearly with terminal voltage relative to
          `rated_voltage` and reverses cleanly when voltage reverses (`CW` vs `CCW`).
    """

    def __init__(
        self,
        name: str,
        node_pos: str,
        node_neg: str,
        *,
        r_armature: float | str = 24.0,
        l_armature: float | str = 0.002,
        rated_voltage: float | str = 12.0,
        rated_rpm: float | str = 3000.0,
        max_voltage: float | str = 24.0,
        label: str | None = None,
        show_value: bool = True,
        color: str = "#60A5FA",
    ) -> None:
        super().__init__(
            name=name,
            nodes=(node_pos, node_neg),
            label=label,
            show_value=show_value,
            color=color,
        )
        r_arm = parse_engineering_value(r_armature)
        l_arm = parse_engineering_value(l_armature)
        v_rat = parse_engineering_value(rated_voltage)
        rpm_rat = parse_engineering_value(rated_rpm)
        v_max = parse_engineering_value(max_voltage)
        if r_arm <= 0.0:
            raise ValueError(f"DCMotor {name!r}: r_armature must be > 0 Ω.")
        if l_arm < 0.0:
            raise ValueError(f"DCMotor {name!r}: l_armature must be >= 0 H.")
        if v_rat <= 0.0:
            raise ValueError(f"DCMotor {name!r}: rated_voltage must be > 0 V.")
        if rpm_rat <= 0.0:
            raise ValueError(f"DCMotor {name!r}: rated_rpm must be > 0 RPM.")

        self.r_armature: float = r_arm
        self.l_armature: float = l_arm
        self.rated_voltage: float = v_rat
        self.rated_rpm: float = rpm_rat
        self.max_voltage: float = max(v_rat, v_max)
        self.rotor_angle_deg: float = 0.0

    @property
    def component_type(self) -> str:
        return "dc_motor"

    @property
    def conductance(self) -> float:
        """Armature conductance G = 1 / R_armature in Siemens."""
        return 1.0 / max(1e-6, self.r_armature)

    @property
    def rpm(self) -> float:
        """Signed shaft rotational speed (RPM) proportional to terminal voltage."""
        raw = (float(self.voltage) / self.rated_voltage) * self.rated_rpm
        cap = 2.5 * self.rated_rpm
        return max(-cap, min(cap, raw))

    @property
    def is_spinning(self) -> bool:
        return abs(self.rpm) >= 15.0

    @property
    def is_over_voltage(self) -> bool:
        return abs(float(self.voltage)) > self.max_voltage + 1e-6

    def advance_mechanical_state(self, dt: float) -> None:
        """Advance shaft angle (`deg`, wrapped in `[0, 360)`) by `dt` seconds."""
        if dt <= 0.0:
            return
        deg_per_sec = self.rpm * 6.0  # 1 RPM = 6 deg/s
        self.rotor_angle_deg = (self.rotor_angle_deg + deg_per_sec * dt) % 360.0

    def reset_state(self) -> None:
        super().reset_state()
        self.rotor_angle_deg = 0.0

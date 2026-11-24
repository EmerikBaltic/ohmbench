"""Momentary Push-Button switch component (`NO` / `NC`) without Qt dependencies."""

from __future__ import annotations

from circuitsim.components.base import Component
from circuitsim.dialogs.value_parser import parse_engineering_value


class PushButton(Component):
    """2-terminal momentary push-button switch supporting NO (Normally Open) and NC (Normally Closed).

    Conducts (`r_on`) while pressed for ``NO``, or while released for ``NC``.
    """

    DEFAULT_R_ON: float = 0.01
    DEFAULT_R_OFF: float = 1e9

    def __init__(
        self,
        name: str,
        node_a: str,
        node_b: str,
        *,
        contact_type: str = "NO",
        is_pressed: bool = False,
        r_on: float | str = DEFAULT_R_ON,
        r_off: float | str = DEFAULT_R_OFF,
        c_parasitic: float | str = 0.0,
        label: str | None = None,
        show_value: bool = True,
    ) -> None:
        ctype_norm = str(contact_type or "NO").strip().upper()
        if ctype_norm not in ("NO", "NC"):
            raise ValueError(
                f"PushButton {name!r}: contact_type must be 'NO' or 'NC' (got {contact_type!r})."
            )
        ron_val = parse_engineering_value(r_on)
        roff_val = parse_engineering_value(r_off)
        c_val = parse_engineering_value(c_parasitic)
        if ron_val <= 0.0:
            raise ValueError(f"PushButton {name!r}: r_on must be > 0 ohm (got {ron_val}).")
        if roff_val <= 0.0:
            raise ValueError(f"PushButton {name!r}: r_off must be > 0 ohm (got {roff_val}).")
        if c_val < 0.0:
            raise ValueError(f"PushButton {name!r}: c_parasitic cannot be negative (got {c_val}).")

        super().__init__(name, (node_a, node_b), label=label, show_value=show_value)
        self.contact_type: str = ctype_norm
        self.is_pressed: bool = bool(is_pressed)
        self.r_on: float = ron_val
        self.r_off: float = roff_val
        self.c_parasitic: float = c_val
        self.momentary: bool = True
        self.arcing: bool = False
        self.v_prev: float = 0.0

    @property
    def component_type(self) -> str:
        return "push_button"

    @property
    def node_a(self) -> str:
        return self.nodes[0]

    @property
    def node_b(self) -> str:
        return self.nodes[1]

    @property
    def is_closed(self) -> bool:
        """True when electrical contact currently conducts (`NO` pressed or `NC` released)."""
        if self.contact_type == "NC":
            return not self.is_pressed
        return self.is_pressed

    @property
    def closed(self) -> bool:
        """Switch-compatible alias for `is_closed`."""
        return self.is_closed

    @closed.setter
    def closed(self, value: bool) -> None:
        self.set_closed(value)

    @property
    def effective_resistance(self) -> float:
        return self.r_on if self.is_closed else self.r_off

    @property
    def resistance(self) -> float:
        return self.effective_resistance

    @property
    def conductance(self) -> float:
        return 1.0 / self.effective_resistance

    @property
    def display_value(self) -> str:
        state_lbl = "CLOSED" if self.is_closed else "OPEN"
        return f"{self.contact_type} ({state_lbl})"

    def set_contact_type(self, contact_type: str) -> str:
        norm = str(contact_type or "NO").strip().upper()
        if norm not in ("NO", "NC"):
            raise ValueError(f"contact_type must be 'NO' or 'NC' (got {contact_type!r}).")
        self.contact_type = norm
        return self.contact_type

    def set_pressed(self, pressed: bool) -> bool:
        self.is_pressed = bool(pressed)
        return self.is_closed

    def set_closed(self, closed: bool) -> None:
        target = bool(closed)
        self.is_pressed = target if self.contact_type == "NO" else (not target)

    def toggle(self) -> bool:
        self.is_pressed = not self.is_pressed
        return self.is_closed

    def reset_state(self) -> None:
        super().reset_state()
        self.is_pressed = False
        self.v_prev = 0.0

    def companion_model(
        self, dt: float = 0.0, method: str = "trapezoidal"
    ) -> tuple[float, float]:
        _ = method
        g_sw = self.conductance
        if dt > 0.0 and self.c_parasitic > 0.0:
            g_c = 2.0 * self.c_parasitic / dt
            i_hist = -g_c * self.v_prev
            return g_sw + g_c, i_hist
        return g_sw, 0.0

    def update_companion_state(
        self, v_ab: float, dt: float = 0.0, method: str = "trapezoidal"
    ) -> float:
        _ = dt, method
        self.v_prev = float(v_ab)
        self.voltage = float(v_ab)
        self.current = float(v_ab) / self.effective_resistance
        self.power = abs(self.voltage * self.current)
        return self.current

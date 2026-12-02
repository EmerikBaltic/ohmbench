"""3-terminal Single-Pole Double-Throw (SPDT) manual toggle switch (no Qt)."""

from __future__ import annotations

from circuitsim.components.base import Component
from circuitsim.dialogs.value_parser import parse_engineering_value


class SPDTSwitch(Component):
    """Manual 3-pin SPDT switch with pins ``com``, ``a``, and ``b``.

    - Position ``"A"`` closes ``com <-> a`` (`r_on`) and opens ``com <-> b`` (`r_off`).
    - Position ``"B"`` closes ``com <-> b`` (`r_on`) and opens ``com <-> a`` (`r_off`).
    """

    DEFAULT_R_ON: float = 0.01
    DEFAULT_R_OFF: float = 1e9

    def __init__(
        self,
        name: str,
        node_com: str,
        node_a: str,
        node_b: str,
        *,
        position: str = "A",
        r_on: float | str = DEFAULT_R_ON,
        r_off: float | str = DEFAULT_R_OFF,
        label: str | None = None,
        show_value: bool = True,
    ) -> None:
        pos_norm = str(position or "A").strip().upper()
        if pos_norm not in ("A", "B"):
            raise ValueError(
                f"SPDTSwitch {name!r}: position must be 'A' or 'B' (got {position!r})."
            )
        ron_val = parse_engineering_value(r_on)
        roff_val = parse_engineering_value(r_off)
        if ron_val <= 0.0:
            raise ValueError(f"SPDTSwitch {name!r}: r_on must be > 0 ohm (got {ron_val}).")
        if roff_val <= 0.0:
            raise ValueError(f"SPDTSwitch {name!r}: r_off must be > 0 ohm (got {roff_val}).")

        super().__init__(
            name, (node_com, node_a, node_b), label=label, show_value=show_value
        )
        self.position: str = pos_norm
        self.r_on: float = ron_val
        self.r_off: float = roff_val

    @property
    def component_type(self) -> str:
        return "spdt_switch"

    @property
    def node_com(self) -> str:
        return self.nodes[0]

    @property
    def node_a(self) -> str:
        return self.nodes[1]

    @property
    def node_b(self) -> str:
        return self.nodes[2]

    @property
    def r_ab(self) -> float:
        """Contact resistance between `com` and throw `a`."""
        return self.r_on if self.position == "A" else self.r_off

    @property
    def r_ac(self) -> float:
        """Contact resistance between `com` and throw `b`."""
        return self.r_on if self.position == "B" else self.r_off

    @property
    def display_value(self) -> str:
        return f"Pos {self.position}"

    def set_position(self, position: str) -> str:
        pos_norm = str(position or "A").strip().upper()
        if pos_norm not in ("A", "B"):
            raise ValueError(
                f"SPDTSwitch {self.name!r}: position must be 'A' or 'B' (got {position!r})."
            )
        self.position = pos_norm
        return self.position

    def toggle(self) -> str:
        """Flip switch throw between `'A'` and `'B'` and return the new position."""
        self.position = "B" if self.position == "A" else "A"
        return self.position

    def companion_stamp(
        self,
    ) -> tuple[
        tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]],
        tuple[float, float, float],
    ]:
        """Return 3x3 MNA conductance matrix and RHS for `(com, a, b)`."""
        ga = 1.0 / self.r_ab
        gb = 1.0 / self.r_ac
        g_mat = (
            (ga + gb, -ga, -gb),
            (-ga, ga, 0.0),
            (-gb, 0.0, gb),
        )
        return g_mat, (0.0, 0.0, 0.0)

    def update_telemetry(self, node_voltages: dict[str, float]) -> float:
        """Update voltage, active throw current, and power from solved `node_voltages`."""
        v_com = float(node_voltages.get(self.node_com, 0.0))
        v_a = float(node_voltages.get(self.node_a, 0.0))
        v_b = float(node_voltages.get(self.node_b, 0.0))
        i_a = (v_com - v_a) / self.r_ab
        i_b = (v_com - v_b) / self.r_ac
        if self.position == "A":
            self.voltage = v_com - v_a
            self.current = i_a
        else:
            self.voltage = v_com - v_b
            self.current = i_b
        self.power = abs((v_com - v_a) * i_a) + abs((v_com - v_b) * i_b)
        return self.current

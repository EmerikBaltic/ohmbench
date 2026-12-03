"""External interface port marker (`ChipPin`) for hierarchical Custom Chips (no Qt imports)."""

from __future__ import annotations

from circuitsim.components.base import Component, ComponentParameter

VALID_CHIP_PIN_SIDES: tuple[str, ...] = ("left", "right", "top", "bottom")


class ChipPin(Component):
    """Named external interface pin marker placed inside a Custom Chip schematic.

    Maps a numbered external pin (`1..N`) on a parent `CustomChip` symbol to
    the internal circuit net attached to terminal `"p"`.
    """

    component_type: str = "chip_pin"

    def __init__(
        self,
        name: str,
        node: str,
        *,
        pin_number: int = 1,
        pin_name: str = "P1",
        side: str = "left",
        pin_order: int = 0,
    ) -> None:
        super().__init__(name=name, nodes=(node,))
        self.pin_number: int = max(1, int(round(float(pin_number))))
        clean_pname = str(pin_name or f"P{self.pin_number}").strip()
        self.pin_name: str = clean_pname or f"P{self.pin_number}"
        clean_side = str(side or "left").strip().lower()
        self.side: str = clean_side if clean_side in VALID_CHIP_PIN_SIDES else "left"
        self.pin_order: int = max(0, int(round(float(pin_order))))

    @property
    def node(self) -> str:
        """Connected schematic node name."""
        return self.nodes[0]

    @property
    def display_value(self) -> str:
        return f"{self.pin_number}: {self.pin_name}"

    def get_editable_parameters(self) -> tuple[ComponentParameter, ...]:
        return (
            ComponentParameter(
                "pin_number",
                "Pin Number",
                "",
                allow_zero=False,
                allow_negative=False,
                min_value=1.0,
                max_value=99.0,
                description="External package pin number (1..N)",
            ),
            ComponentParameter(
                "pin_order",
                "Pin Order",
                "",
                allow_zero=True,
                allow_negative=False,
                min_value=0.0,
                max_value=99.0,
                description="Ordering position along the selected package edge",
            ),
        )

    def get_parameter_value(self, key: str) -> float:
        if key == "pin_number":
            return float(self.pin_number)
        if key == "pin_order":
            return float(self.pin_order)
        raise KeyError(f"Unknown parameter {key!r} on ChipPin.")

    def set_parameter_value(self, key: str, value: float) -> float:
        if key == "pin_number":
            self.pin_number = max(1, min(99, int(round(float(value)))))
            return float(self.pin_number)
        if key == "pin_order":
            self.pin_order = max(0, min(99, int(round(float(value)))))
            return float(self.pin_order)
        raise KeyError(f"Unknown parameter {key!r} on ChipPin.")

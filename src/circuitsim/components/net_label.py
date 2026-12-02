"""Named Net Label / Virtual Port component (pure Python, no Qt imports)."""

from __future__ import annotations

from circuitsim.components.base import Component

NET_LABEL_PRESETS: tuple[str, ...] = (
    "VCC",
    "VDD",
    "VOUT",
    "VIN",
    "CLK",
    "DATA",
    "GND",
)


def normalize_net_label_name(value: object) -> str:
    """Return a cleaned non-empty display net name (defaults to 'VCC')."""
    text = str(value or "").strip()
    return text if text else "VCC"


class NetLabel(Component):
    """Single-pin virtual net port that wirelessly connects matching net names."""

    def __init__(
        self,
        name: str = "NET1",
        node: str = "n1",
        *,
        net_name: str = "VCC",
    ) -> None:
        super().__init__(name=name, nodes=(node,))
        self.net_name: str = normalize_net_label_name(net_name)

    @property
    def component_type(self) -> str:
        return "net_label"

    @property
    def node(self) -> str:
        return self.nodes[0]

    @property
    def normalized_net_name(self) -> str:
        return self.net_name.strip().upper()

    @property
    def is_ground_label(self) -> bool:
        return self.normalized_net_name in ("GND", "0")

    @property
    def display_value(self) -> str:
        return self.net_name

    def set_net_name(self, net_name: object) -> str:
        self.net_name = normalize_net_label_name(net_name)
        return self.net_name

    def reset_state(self) -> None:
        self.voltage = 0.0
        self.current = 0.0
        self.power = 0.0

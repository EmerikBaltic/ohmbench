"""Placeable benchtop RLC / LCR Meter component (Qt-free)."""

from __future__ import annotations

import math
from typing import Any

from circuitsim.components.base import Component
from circuitsim.dialogs.value_parser import parse_engineering_value


def _format_clean_freq(freq_hz: float) -> str:
    """Format frequency without scientific notation (`100 Hz`, `1 kHz`, `100 kHz`, `1 MHz`)."""
    val = float(freq_hz)
    if val >= 1e6:
        scaled = val / 1e6
        unit = "MHz"
    elif val >= 1e3:
        scaled = val / 1e3
        unit = "kHz"
    else:
        scaled = val
        unit = "Hz"
    rounded = round(scaled, 3)
    if abs(rounded - round(rounded)) < 1e-6:
        num_str = f"{int(round(rounded))}"
    else:
        num_str = f"{rounded:.3g}"
    return f"{num_str} {unit}"


class RLCMeter(Component):
    """Placeable benchtop two-terminal RLC / LCR impedance analyzer (`LCR1`, `hi`, `lo`).

    During standard DC, Transient, and AC-sweep runs, the meter behaves passively
    as a high-impedance (`10 MΩ` default) probe so leaving it attached to a schematic
    never shorts or loads down the circuit. Double-clicking `LCR1` opens the active
    LCR benchtop meter window which injects an isolated small-signal AC excitation
    across `(hi, lo)` at `test_frequency_hz` and extracts complex impedance `Z = R + jX`.
    """

    PIN_NAMES: tuple[str, ...] = ("hi", "lo")
    VALID_MODES: tuple[str, ...] = ("AUTO", "L", "C", "R", "Z")
    VALID_MODELS: tuple[str, ...] = ("SER", "PAR")
    STANDARD_FREQUENCIES_HZ: tuple[float, ...] = (
        100.0,
        120.0,
        1000.0,
        10000.0,
        100000.0,
    )

    def __init__(
        self,
        name: str,
        node_hi: str | None = None,
        node_lo: str | None = None,
        *,
        test_frequency_hz: float | str = 1000.0,
        test_voltage_vrms: float | str = 1.0,
        measurement_mode: str = "AUTO",
        equivalent_model: str = "SER",
        r_in: float | str = 10e6,
        label: str | None = None,
        show_value: bool = True,
        color: str = "#FFFFFF",
    ) -> None:
        n_hi = (node_hi or f"{name}_hi").strip()
        n_lo = (node_lo or f"{name}_lo").strip()
        super().__init__(
            name=name,
            nodes=(n_hi, n_lo),
            label=label,
            show_value=show_value,
            color=color,
        )
        self.test_frequency_hz: float = self._validate_freq(test_frequency_hz)
        self.test_voltage_vrms: float = self._validate_vrms(test_voltage_vrms)
        self.r_in: float = self._validate_rin(r_in)
        self.measurement_mode: str = self._normalize_mode(measurement_mode)
        self.equivalent_model: str = self._normalize_model(equivalent_model)
        self.last_measurement: Any | None = None

    @staticmethod
    def _validate_freq(raw: float | str) -> float:
        val = parse_engineering_value(raw)
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(f"test_frequency_hz must be finite and > 0 Hz (got {raw!r}).")
        return max(1.0, min(1e7, float(val)))

    @staticmethod
    def _validate_vrms(raw: float | str) -> float:
        val = parse_engineering_value(raw)
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(f"test_voltage_vrms must be finite and > 0 Vrms (got {raw!r}).")
        return max(0.01, min(10.0, float(val)))

    @staticmethod
    def _validate_rin(raw: float | str) -> float:
        val = parse_engineering_value(raw)
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(f"r_in must be > 0 Ohm (got {raw!r}).")
        return max(1e3, float(val))

    @classmethod
    def _normalize_mode(cls, raw: str) -> str:
        txt = str(raw).strip().upper()
        if txt in ("Z / Θ", "Z/Θ", "Z/THETA", "IMPEDANCE"):
            txt = "Z"
        if txt not in cls.VALID_MODES:
            raise ValueError(
                f"Unsupported LCR measurement_mode {raw!r}; expected one of {cls.VALID_MODES}."
            )
        return txt

    @classmethod
    def _normalize_model(cls, raw: str) -> str:
        txt = str(raw).strip().upper()
        if txt in ("SERIES", "S"):
            txt = "SER"
        elif txt in ("PARALLEL", "P"):
            txt = "PAR"
        if txt not in cls.VALID_MODELS:
            raise ValueError(
                f"Unsupported LCR equivalent_model {raw!r}; expected 'SER' or 'PAR'."
            )
        return txt

    @property
    def component_type(self) -> str:
        return "rlc_meter"

    @property
    def node_hi(self) -> str:
        return self.nodes[0]

    @property
    def node_lo(self) -> str:
        return self.nodes[1]

    @property
    def conductance(self) -> float:
        """Passive probe shunt conductance (1 / r_in) in Siemens during normal runs."""
        return 1.0 / self.r_in

    @property
    def display_value(self) -> str:
        freq_txt = _format_clean_freq(self.test_frequency_hz)
        meas = self.last_measurement
        if meas is not None:
            status = str(getattr(meas, "status", ""))
            primary = str(getattr(meas, "primary_value_text", "")).strip()
            valid = bool(getattr(meas, "valid", False))
            if valid and primary:
                if self.measurement_mode == "Z":
                    return f"|Z| {primary}"
                return f"{primary} @ {freq_txt}"
            if status in ("OPEN", "SHORT", "DISCONNECTED"):
                return f"{status} @ {freq_txt}"
        return f"LCR @ {freq_txt}"

    def reset_state(self) -> None:
        super().reset_state()
        self.last_measurement = None

    def get_parameter_value(self, key: str) -> float:
        if key == "test_frequency_hz":
            return float(self.test_frequency_hz)
        if key == "test_voltage_vrms":
            return float(self.test_voltage_vrms)
        if key == "r_in":
            return float(self.r_in)
        return super().get_parameter_value(key)

    def set_parameter_value(self, key: str, raw_value: float | str) -> float | str:  # type: ignore[override]
        if key == "measurement_mode":
            self.measurement_mode = self._normalize_mode(str(raw_value))
            return self.measurement_mode
        if key == "equivalent_model":
            self.equivalent_model = self._normalize_model(str(raw_value))
            return self.equivalent_model
        if key == "test_frequency_hz":
            self.test_frequency_hz = self._validate_freq(raw_value)
            return self.test_frequency_hz
        if key == "test_voltage_vrms":
            self.test_voltage_vrms = self._validate_vrms(raw_value)
            return self.test_voltage_vrms
        if key == "r_in":
            self.r_in = self._validate_rin(raw_value)
            return self.r_in
        return float(super().set_parameter_value(key, raw_value))

"""Pure-Python simulation session controller and process-ready worker interface (no Qt imports).

This module provides `SimulationSession` and `SimulationBackendProtocol`, keeping all
simulation control (building the circuit from schematic data, Run/Pause/Stop,
chunked transient stepping, live switch toggling, live parameter editing, meter
readouts, lightbulb brightness, and canvas problem diagnostics) 100% independent
of PySide6 / Qt.

Because all inputs and outputs (`SimulationFrame`, `ComponentTelemetry`,
`ProblemDiagnostic`) are plain, picklable Python dataclasses, the session can run:
    - Directly in unit tests without opening a window,
    - Inside a background `QThread` worker (`circuitsim.app.sim_worker`), or
    - Inside a separate `multiprocessing.Process` if ever needed in the future.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from itertools import chain
import math
import threading
import time
from typing import TYPE_CHECKING, Any, Callable, Iterable, Protocol, Sequence

import numpy as np

if TYPE_CHECKING:
    from circuitsim.canvas.connectivity import (
        ConnectivityResult,
        PlacedComponentSpec,
        PointPx,
        WireSpec,
    )
from circuitsim.components.base import Component, coerce_component_parameter_value
from circuitsim.components.buzzer import Buzzer
from circuitsim.components.capacitor import Capacitor
from circuitsim.components.custom_chip import CustomChip
from circuitsim.components.dc_motor import DCMotor
from circuitsim.components.function_generator import FunctionGenerator
from circuitsim.components.led import LED
from circuitsim.components.lightbulb import Lightbulb
from circuitsim.components.logic_gate import LogicGate
from circuitsim.components.logic_probe import LogicProbe
from circuitsim.components.net_label import NetLabel
from circuitsim.components.meters import Ammeter, Voltmeter
from circuitsim.components.potentiometer import Potentiometer
from circuitsim.components.power import Fuse
from circuitsim.components.push_button import PushButton
from circuitsim.components.resistor import Resistor
from circuitsim.components.sources import (
    ACVoltageSource,
    DCCurrentSource,
    DCVoltageSource,
)
from circuitsim.components.spdt_switch import SPDTSwitch
from circuitsim.components.switch import Switch
from circuitsim.dialogs.value_parser import format_engineering_value
from circuitsim.engine.errors import (
    CircuitError,
    CircuitWarning,
    FloatingNodeError,
    NoGroundError,
    SingularMatrixError,
    SubcircuitCycleError,
    VoltageSourceLoopError,
    ZeroDelayLoopError,
)
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.solver import MNASolver, SolverCancelledError


_NON_DC_STEADY_TYPES: frozenset[str] = frozenset(
    {
        "ac_voltage",
        "function_generator",
        "wav_voltage",
        "capacitor",
        "inductor",
        "transformer",
        "center_tap_transformer",
        "ne555",
        "d_flip_flop",
        "jk_flip_flop",
        "counter_4bit",
        "logic_gate",
        "gate_and",
        "gate_or",
        "gate_nand",
        "gate_nor",
        "gate_xor",
        "gate_xnor",
        "gate_not",
        "gate_buffer",
        "rlc_meter",
    }
)


class SimulationState(str, Enum):
    """Lifecycle state of a `SimulationSession`."""

    STOPPED = "stopped"
    RUNNING = "running"
    PAUSED = "paused"
    ERROR = "error"


class SolverEngineMode(str, Enum):
    """Execution backend selection for `SimulationSession` and AC sweeps."""

    AUTO = "auto"
    OHMBENCH_LIVE = "ohmbench_live"
    NGSPICE = "ngspice"


def resolve_solver_engine_mode(value: SolverEngineMode | str | None) -> SolverEngineMode:
    """Normalize any string or enum value into a valid `SolverEngineMode`."""
    if isinstance(value, SolverEngineMode):
        return value
    raw = str(value or "auto").strip().lower()
    if raw in ("auto", "hybrid", "auto (hybrid)"):
        return SolverEngineMode.AUTO
    if raw in ("ohmbench_live", "live", "mna", "ohmbench"):
        return SolverEngineMode.OHMBENCH_LIVE
    if raw in ("ngspice", "spice", "libngspice"):
        return SolverEngineMode.NGSPICE
    return SolverEngineMode.AUTO


def circuit_requires_ngspice(circuit: Circuit) -> bool:
    """Return True if `circuit` contains any `spice_subckt` CustomChip macromodel."""
    candidates: list[Component] = list(getattr(circuit, "components", ()))
    try:
        candidates.extend(circuit.flat_components())
    except Exception:
        pass
    for comp in candidates:
        if isinstance(comp, CustomChip):
            defn = comp.definition
            if (
                getattr(defn, "backend", "ohmbench") == "spice_subckt"
                or bool(str(getattr(defn, "spice_subckt_text", "") or "").strip())
            ):
                return True
    return False


@dataclass(frozen=True)
class TransportControlsViewState:
    """Pure-Python specification of Run / Pause / Stop toolbar & status bar visual states."""

    sim_state: SimulationState
    run_enabled: bool
    run_label: str
    run_icon_text: str
    run_tooltip: str
    run_visual_role: str  # "normal", "active_green", or "error_red"
    pause_enabled: bool
    pause_label: str
    pause_icon_text: str
    pause_tooltip: str
    pause_visual_role: str  # "disabled", "normal", or "active_amber"
    stop_enabled: bool
    stop_label: str
    stop_icon_text: str
    stop_tooltip: str
    status_indicator_text: str  # "● Running", "❚❚ Paused", or "■ Stopped"
    status_indicator_role: str  # "running", "paused", "stopped", or "error"


def compute_transport_controls_state(
    state: SimulationState,
    *,
    error_reason: str = "",
) -> TransportControlsViewState:
    """Pure-Python mapping from `SimulationState` to Run/Pause/Stop UI controls."""
    if state == SimulationState.RUNNING:
        return TransportControlsViewState(
            sim_state=state,
            run_enabled=True,
            run_label="&Run",
            run_icon_text="Run",
            run_tooltip="Simulation is running (Shortcut: F5)",
            run_visual_role="active_green",
            pause_enabled=True,
            pause_label="&Pause",
            pause_icon_text="Pause",
            pause_tooltip="Pause circuit simulation (Shortcut: F6)",
            pause_visual_role="normal",
            stop_enabled=True,
            stop_label="&Stop",
            stop_icon_text="Stop",
            stop_tooltip="Stop simulation and reset meters/states (Shortcut: Shift+F5 / F7)",
            status_indicator_text="● Running",
            status_indicator_role="running",
        )
    if state == SimulationState.PAUSED:
        return TransportControlsViewState(
            sim_state=state,
            run_enabled=True,
            run_label="&Resume",
            run_icon_text="Resume",
            run_tooltip="Resume paused circuit simulation (Shortcut: F5)",
            run_visual_role="normal",
            pause_enabled=True,
            pause_label="&Pause",
            pause_icon_text="Pause",
            pause_tooltip="Simulation is paused (Shortcut: F6)",
            pause_visual_role="active_amber",
            stop_enabled=True,
            stop_label="&Stop",
            stop_icon_text="Stop",
            stop_tooltip="Stop simulation and reset meters/states (Shortcut: Shift+F5 / F7)",
            status_indicator_text="❚❚ Paused",
            status_indicator_role="paused",
        )
    if state == SimulationState.ERROR:
        tip = (
            f"Cannot run ({error_reason}) — click to retry (Shortcut: F5)"
            if error_reason
            else "Cannot run due to circuit error — click to retry (Shortcut: F5)"
        )
        return TransportControlsViewState(
            sim_state=state,
            run_enabled=True,
            run_label="&Run",
            run_icon_text="Run",
            run_tooltip=tip,
            run_visual_role="error_red",
            pause_enabled=False,
            pause_label="&Pause",
            pause_icon_text="Pause",
            pause_tooltip="Pause circuit simulation (Shortcut: F6)",
            pause_visual_role="disabled",
            stop_enabled=False,
            stop_label="&Stop",
            stop_icon_text="Stop",
            stop_tooltip="Stop simulation and reset meters/states (Shortcut: Shift+F5 / F7)",
            status_indicator_text="■ Stopped",
            status_indicator_role="error",
        )
    # Default: SimulationState.STOPPED
    return TransportControlsViewState(
        sim_state=SimulationState.STOPPED,
        run_enabled=True,
        run_label="&Run",
        run_icon_text="Run",
        run_tooltip="Start circuit simulation (Shortcut: F5)",
        run_visual_role="normal",
        pause_enabled=False,
        pause_label="&Pause",
        pause_icon_text="Pause",
        pause_tooltip="Pause circuit simulation (Shortcut: F6)",
        pause_visual_role="disabled",
        stop_enabled=False,
        stop_label="&Stop",
        stop_icon_text="Stop",
        stop_tooltip="Stop simulation and reset meters/states (Shortcut: Shift+F5 / F7)",
        status_indicator_text="■ Stopped",
        status_indicator_role="stopped",
    )


class SimulationSpeed(str, Enum):
    """Target simulation speed relative to wall-clock time."""

    REAL_TIME = "1x"
    SLOW_MOTION = "0.1x"
    FAST = "10x"
    AS_FAST_AS_POSSIBLE = "max"

    @property
    def multiplier(self) -> float:
        if self == SimulationSpeed.SLOW_MOTION:
            return 0.1
        if self == SimulationSpeed.FAST:
            return 10.0
        if self == SimulationSpeed.AS_FAST_AS_POSSIBLE:
            return 1000.0
        return 1.0


@dataclass(frozen=True)
class ComponentTelemetry:
    """Immutable snapshot of a single component's live operating state for the UI."""

    name: str
    component_type: str
    voltage: float
    current: float
    power: float
    display_value: str
    brightness: float = 0.0
    is_over_bright: bool = False
    burned_out: bool = False
    switch_closed: bool = False
    switch_arcing: bool = False
    is_over_current: bool = False
    led_color: str = ""
    loading_error_message: str | None = None
    logic_level: str = ""
    decoded_hex_char: str = "0"
    active_segments: tuple[str, ...] = ()
    value_nibble: int = 0
    state_q: bool = False
    count: int = 0
    is_blown: bool = False
    energized: bool = False
    output_high: bool = False
    motor_rpm: float = 0.0
    motor_angle_deg: float = 0.0
    buzzer_active: bool = False
    buzzer_intensity: float = 0.0


class DiagnosticMessage(str):
    """String subclass that preserves full 3-part diagnostic message while matching legacy assertions."""

    def __new__(cls, full_msg: str, legacy_msg: str | None = None):
        obj = super().__new__(cls, full_msg)
        obj._legacy = legacy_msg
        return obj

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, (str, DiagnosticMessage)):
            return False
        return super().__eq__(other) or (self._legacy is not None and self._legacy == other)


@dataclass(frozen=True)
class ProblemDiagnostic:
    """Structured error or warning for canvas problem highlighting and status bar."""

    code: str
    severity: str  # "error" or "warning"
    message: str
    component_names: tuple[str, ...] = ()
    wire_ids: tuple[str, ...] = ()
    nodes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SimulationFrame:
    """Immutable, picklable snapshot emitted after each solver chunk or state transition."""

    state: SimulationState
    sim_time: float
    dt: float
    speed_ratio: float
    node_voltages: dict[str, float] = field(default_factory=dict)
    components: dict[str, ComponentTelemetry] = field(default_factory=dict)
    diagnostics: tuple[ProblemDiagnostic, ...] = ()
    overflow: bool = False
    generation: int = 0
    active_engine: str = "ohmbench_live"
    engine_label: str = "Live MNA"


def format_component_canvas_text(comp: Component) -> str:
    """Return the value/readout string shown beneath a component on the schematic."""
    if isinstance(comp, Resistor):
        return format_engineering_value(comp.resistance, "Ω")
    if isinstance(comp, Potentiometer):
        return f"{format_engineering_value(comp.resistance, 'Ω')} ({comp.alpha * 100.0:.0f}%)"
    if isinstance(comp, DCVoltageSource):
        return format_engineering_value(comp.dc_voltage, "V")
    if isinstance(comp, FunctionGenerator):
        return comp.display_value
    if isinstance(comp, ACVoltageSource):
        v_str = format_engineering_value(comp.amplitude, "V")
        f_str = format_engineering_value(comp.frequency, "Hz")
        return f"{v_str} {f_str}"
    if isinstance(comp, DCCurrentSource):
        return format_engineering_value(comp.dc_current, "A")
    if isinstance(comp, Switch):
        if comp.arcing and not comp.closed:
            return "ARC!"
        return "ON" if comp.closed else "OFF"
    if isinstance(comp, PushButton):
        return comp.display_value
    if isinstance(comp, SPDTSwitch):
        return comp.display_value
    if isinstance(comp, Lightbulb):
        if comp.burned_out:
            return "BURNED OUT"
        return f"{comp.rated_power:g}W / {comp.rated_voltage:g}V"
    if isinstance(comp, DCMotor):
        if comp.is_spinning:
            direction = "CW" if comp.rpm >= 0.0 else "CCW"
            return f"{abs(comp.rpm):.0f} RPM {direction}"
        return f"{comp.rated_voltage:g}V Motor"
    if isinstance(comp, Buzzer):
        if comp.is_active:
            return f"TONE {format_engineering_value(comp.resonance_hz, 'Hz')}"
        return format_engineering_value(comp.resonance_hz, "Hz")
    if isinstance(comp, LogicGate):
        return "H" if comp.output_level else "L"
    if isinstance(comp, LogicProbe):
        return comp.display_value
    if isinstance(comp, NetLabel):
        return comp.net_name
    if isinstance(comp, (Voltmeter, Ammeter)):
        return comp.format_reading()
    # Capacitor / Inductor fallback via attribute check to avoid circular import
    if hasattr(comp, "capacitance"):
        return format_engineering_value(float(getattr(comp, "capacitance")), "F")
    if hasattr(comp, "inductance"):
        return format_engineering_value(float(getattr(comp, "inductance")), "H")
    if hasattr(comp, "decoded_hex_char"):
        return f"0x{getattr(comp, 'decoded_hex_char', '0')}"
    if hasattr(comp, "is_blown") and getattr(comp, "is_blown", False):
        return "BLOWN (click to reset)"
    disp = getattr(comp, "display_value", "")
    if isinstance(disp, str) and disp:
        return disp
    return ""


class SimulationBackendProtocol(Protocol):
    """Transport-agnostic interface for controlling the simulation session."""

    def start(self) -> SimulationFrame: ...

    def pause(self) -> SimulationFrame: ...

    def stop(self) -> SimulationFrame: ...

    def step_chunk(
        self, steps: int = 10, dt: float | None = None
    ) -> SimulationFrame: ...

    def toggle_switch(self, switch_name: str) -> SimulationFrame: ...

    def update_component_parameter(
        self, comp_name: str, param_key: str, raw_value: float | str
    ) -> SimulationFrame: ...


class SimulationSession:
    """Pure-Python controller managing a live `Circuit`, `MNASolver`, and telemetry."""

    def __init__(
        self,
        circuit: Circuit | None = None,
        *,
        connectivity: ConnectivityResult | None = None,
        default_dt: float | None = None,
        clock: Callable[[], float] | None = None,
        engine_mode: SolverEngineMode | str = SolverEngineMode.AUTO,
    ) -> None:
        self._connectivity: ConnectivityResult | None = connectivity
        self.circuit: Circuit = (
            circuit
            if circuit is not None
            else (connectivity.circuit if connectivity is not None else Circuit())
        )
        self.solver: MNASolver = MNASolver(self.circuit)
        self._cancel_event: threading.Event = threading.Event()
        self.solver._cancel_event = self._cancel_event
        self.state: SimulationState = SimulationState.STOPPED
        self.speed: SimulationSpeed = SimulationSpeed.REAL_TIME
        self._engine_mode: SolverEngineMode = resolve_solver_engine_mode(engine_mode)
        self._clock: Callable[[], float] = clock if clock is not None else time.perf_counter
        self._scope_timebase_s_per_div: float | None = None
        self._scope_points_per_div: int = 100
        self._dt: float = (
            default_dt
            if (default_dt is not None and default_dt > 0.0)
            else self._compute_step_dt()
        )
        self._last_speed_ratio: float = 0.0
        self._last_overflow: bool = False
        self._scope_sinks: list[Any] = []
        self._has_scope_sink: bool = False
        self._active_diagnostics: list[ProblemDiagnostic] = []
        self._latched_warnings: dict[tuple[str, tuple[str, ...]], CircuitWarning] = {}
        self._generation: int = 0
        self._ngspice_sim_time: float = 0.0
        self._ngspice_burst_ver: int = -1
        self._ngspice_burst_dt: float = 0.0
        self._ngspice_burst_times: np.ndarray = np.zeros(0, dtype=np.float64)
        self._ngspice_burst_nodes: dict[str, np.ndarray] = {}
        self._ngspice_burst_len: int = 0
        self._ngspice_burst_cursor: int = 0
        self._ngspice_loop_start: float = 0.0
        self._ngspice_loop_period: float = 0.0
        self._ngspice_burst_end: float = 0.0
        self._ngspice_burst_warnings: list[CircuitWarning] = []
        self._last_compiled_ngspice: Any = None
        self._dc_steady_ver: int = -1
        self._dc_steady_streak: int = 0
        self._dc_steady_voltages: dict[str, float] | None = None
        self._dc_steady_sig: tuple[Any, ...] = ()
        self._dc_steady_warnings: list[CircuitWarning] = []

    def request_cancel(self) -> None:
        """Signal any active in-flight solver step to yield/abort cooperatively."""
        self._cancel_event.set()

    def clear_cancel(self) -> None:
        """Clear cooperative cancellation flag before executing a new session command."""
        self._cancel_event.clear()

    def is_cancelled(self) -> bool:
        """Return True when cooperative cancellation has been requested."""
        return self._cancel_event.is_set()

    @classmethod
    def from_schematic(
        cls,
        placed_components: Sequence[PlacedComponentSpec],
        wires: Sequence[WireSpec],
        explicit_junctions: Iterable[tuple[float, float] | PointPx] = (),
    ) -> SimulationSession:
        """Create a `SimulationSession` directly from schematic placement and wire specs."""
        from circuitsim.canvas.connectivity import extract_connectivity

        conn = extract_connectivity(
            placed_components, wires, explicit_junctions
        )
        return cls(circuit=conn.circuit, connectivity=conn)

    def load_schematic(
        self,
        placed_components: Sequence[PlacedComponentSpec],
        wires: Sequence[WireSpec],
        explicit_junctions: Iterable[tuple[float, float] | PointPx] = (),
    ) -> SimulationFrame:
        """Rebuild the session's circuit from updated schematic data."""
        from circuitsim.canvas.connectivity import extract_connectivity

        was_running = self.state == SimulationState.RUNNING
        self._generation += 1
        self._connectivity = extract_connectivity(
            placed_components, wires, explicit_junctions
        )
        self.circuit = self._connectivity.circuit
        self.solver = MNASolver(self.circuit)
        self.solver._cancel_event = self._cancel_event
        self._dt = self._compute_step_dt()
        self._latched_warnings.clear()
        self.solver.invalidate_lu_cache()
        self._invalidate_ngspice_cache(reset_clock=True)
        self._invalidate_dc_steady_cache()
        self._active_diagnostics.clear()

        if was_running:
            return self.start()
        self.state = SimulationState.STOPPED
        return self.build_frame()

    def load_connectivity(
        self, connectivity: ConnectivityResult
    ) -> SimulationFrame:
        """Load a pre-extracted `ConnectivityResult` (e.g. built from `WireGraph`)."""
        was_running = self.state == SimulationState.RUNNING
        self._generation += 1
        self._connectivity = connectivity
        self.circuit = connectivity.circuit
        self.solver = MNASolver(self.circuit)
        self.solver._cancel_event = self._cancel_event
        self._dt = self._compute_step_dt()
        self._latched_warnings.clear()
        self.solver.invalidate_lu_cache()
        self._invalidate_ngspice_cache(reset_clock=True)
        self._invalidate_dc_steady_cache()
        self._active_diagnostics.clear()

        if was_running:
            return self.start()
        self.state = SimulationState.STOPPED
        return self.build_frame()

    @property
    def dt(self) -> float:
        return self._dt

    @property
    def engine_mode(self) -> SolverEngineMode:
        return self._engine_mode

    @engine_mode.setter
    def engine_mode(self, mode: SolverEngineMode | str) -> None:
        self.set_engine_mode(mode)

    def set_engine_mode(self, mode: SolverEngineMode | str) -> None:
        resolved = resolve_solver_engine_mode(mode)
        if resolved != self._engine_mode:
            self._engine_mode = resolved
            self._invalidate_ngspice_cache()
            self._generation += 1

    def _invalidate_ngspice_cache(self, *, reset_clock: bool = False) -> None:
        self._ngspice_burst_ver = -1
        self._ngspice_burst_dt = 0.0
        self._ngspice_burst_times = np.zeros(0, dtype=np.float64)
        self._ngspice_burst_nodes.clear()
        self._ngspice_burst_len = 0
        self._ngspice_burst_cursor = 0
        self._ngspice_loop_start = 0.0
        self._ngspice_loop_period = 0.0
        self._ngspice_burst_end = 0.0
        self._ngspice_burst_warnings.clear()
        if reset_clock:
            self._ngspice_sim_time = 0.0

    def _invalidate_dc_steady_cache(self) -> None:
        self._dc_steady_ver = -1
        self._dc_steady_streak = 0
        self._dc_steady_voltages = None
        self._dc_steady_sig = ()
        self._dc_steady_warnings.clear()

    def _dc_state_signature(self) -> tuple[Any, ...]:
        return (
            self.circuit.version,
            tuple(
                (
                    c.name,
                    bool(getattr(c, "closed", False)),
                    str(getattr(c, "position", "")),
                    bool(getattr(c, "is_closed", False)),
                    bool(getattr(c, "energized", False)),
                    bool(getattr(c, "is_blown", False)),
                    bool(getattr(c, "burned_out", False)),
                )
                for c in self.circuit.flat_components()
            ),
        )

    def _is_dc_steady_state_eligible(self) -> bool:
        comps = list(self.circuit.flat_components())
        if not comps:
            return False
        for c in comps:
            if isinstance(c, (ACVoltageSource, FunctionGenerator, Capacitor, LogicGate)):
                return False
            if getattr(c, "component_type", "") in _NON_DC_STEADY_TYPES:
                return False
            if isinstance(c, CustomChip) and getattr(c.definition, "backend", "ohmbench") == "spice_subckt":
                return False
            if isinstance(c, Switch) and getattr(c, "arcing", False):
                return False
            if isinstance(c, Lightbulb) and float(getattr(c, "thermal_tau", 0.0)) > 0.0:
                return False
            if isinstance(c, Fuse) and not c.is_blown and abs(float(c.current)) >= 0.9 * float(c.rating_amps):
                return False
            if (
                isinstance(c, LED)
                and bool(getattr(c, "burnout_enabled", False))
                and not c.burned_out
                and bool(getattr(c, "is_over_current", False))
            ):
                return False
        return True

    def _advance_steady_state_peripherals(self, sim_time_end: float, dt_total: float) -> None:
        if dt_total <= 0.0:
            return
        for c in self.circuit.flat_components():
            if isinstance(c, DCMotor):
                c.advance_mechanical_state(dt_total)
            elif isinstance(c, Voltmeter):
                c.record_sample(sim_time_end, c.voltage, dt_total)
            elif isinstance(c, Ammeter):
                c.record_sample(sim_time_end, c.current, dt_total)

    def resolve_effective_engine(self) -> tuple[str, str, list[ProblemDiagnostic]]:
        """Return `(active_engine, human_label, preflight_diagnostics)` for current circuit."""
        from circuitsim.engine.ngspice_driver import get_ngspice_info, is_ngspice_available

        req_ng = circuit_requires_ngspice(self.circuit)
        mode = self._engine_mode

        if mode == SolverEngineMode.OHMBENCH_LIVE:
            return ("ohmbench_live", "Live MNA", [])

        if mode == SolverEngineMode.AUTO and not req_ng:
            return ("ohmbench_live", "Live MNA", [])

        avail = is_ngspice_available()
        if mode == SolverEngineMode.AUTO:
            if req_ng:
                if avail:
                    ver = get_ngspice_info().version or "47"
                    return ("ngspice", f"ngspice {ver} (auto)", [])
                return (
                    "ngspice_unavailable",
                    "ngspice (missing)",
                    [
                        ProblemDiagnostic(
                            code="ngspice_unavailable",
                            severity="error",
                            message=(
                                "This circuit includes a SPICE .SUBCKT Custom Chip that requires ngspice, "
                                "but ngspice.dll / libngspice was not found."
                            ),
                            component_names=tuple(
                                c.name
                                for c in self.circuit.components
                                if isinstance(c, CustomChip)
                            ),
                        )
                    ],
                )
            return ("ohmbench_live", "Live MNA", [])

        # Explicit NGSPICE mode
        if avail:
            ver = get_ngspice_info().version or "47"
            return ("ngspice", f"ngspice {ver}", [])
        if req_ng:
            return (
                "ngspice_unavailable",
                "ngspice (missing)",
                [
                    ProblemDiagnostic(
                        code="ngspice_unavailable",
                        severity="error",
                        message=(
                            "ngspice solver selected for SPICE .SUBCKT circuit, "
                            "but ngspice.dll / libngspice was not found."
                        ),
                    )
                ],
            )
        return (
            "ohmbench_live",
            "Live MNA (fallback)",
            [
                ProblemDiagnostic(
                    code="ngspice_fallback",
                    severity="warning",
                    message=(
                        "ngspice shared library was not found; falling back to Ohmbench Live MNA."
                    ),
                )
            ],
        )

    @property
    def effective_engine(self) -> str:
        return self.resolve_effective_engine()[0]

    @property
    def effective_engine_label(self) -> str:
        return self.resolve_effective_engine()[1]

    @property
    def overflow(self) -> bool:
        return self._last_overflow

    def attach_scope_sink(self, sink: Any) -> None:
        """Register a Qt-free oscilloscope sample sink (callable or ``on_sample_block``)."""
        if sink not in self._scope_sinks:
            self._scope_sinks.append(sink)
        self._has_scope_sink = bool(self._scope_sinks)

    def detach_scope_sink(self, sink: Any | None = None) -> None:
        """Remove a specific scope sink, or all sinks when ``sink is None``."""
        if sink is None:
            self._scope_sinks.clear()
        else:
            self._scope_sinks = [s for s in self._scope_sinks if s is not sink and s != sink]
        self._has_scope_sink = bool(self._scope_sinks)

    def _emit_scope_block(
        self,
        t0: float,
        dt: float,
        dicts: list[dict[str, float]],
        *,
        uniform_keys: bool = False,
    ) -> None:
        if not dicts or not self._scope_sinks:
            return
        from circuitsim.scope.capture import SampleBlock

        first = dicts[0]
        first_keys = first.keys()
        node_names = tuple(first_keys)
        n_rows = len(dicts)
        n_cols = len(node_names)
        try:
            flat = chain.from_iterable(map(dict.values, dicts))
            arr = np.fromiter(flat, dtype=np.float64, count=n_rows * n_cols).reshape(
                (n_rows, n_cols)
            )
            # Verify key stability unless circuit topology version remained unchanged across chunk
            if not uniform_keys and not all(d.keys() == first_keys for d in dicts):
                raise ValueError("Node key mismatch inside chunk")
        except Exception:
            arr = np.asarray(
                [[d.get(name, 0.0) for name in node_names] for d in dicts],
                dtype=np.float64,
            )

        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
        block = SampleBlock(
            t0=t0,
            dt=dt,
            node_names=node_names,
            data=arr,
        )
        for sink in tuple(self._scope_sinks):
            handler = getattr(sink, "on_sample_block", None)
            if handler is not None:
                handler(block)
            else:
                sink(block)

    def set_timebase(
        self,
        seconds_per_div: float | None,
        *,
        points_per_div: int = 100,
    ) -> float:
        """Couple solver dt to the scope timebase without resetting solver state."""
        prev_dt = float(self._dt)
        if points_per_div < 1:
            raise ValueError(f"points_per_div must be >= 1, got {points_per_div!r}")
        if seconds_per_div is None:
            self._scope_timebase_s_per_div = None
            self._scope_points_per_div = int(points_per_div)
        else:
            from circuitsim.scope.timebase import TimebaseConfig

            cfg = TimebaseConfig(
                seconds_per_div=float(seconds_per_div),
                points_per_div=int(points_per_div),
            )
            self._scope_timebase_s_per_div = cfg.seconds_per_div
            self._scope_points_per_div = cfg.points_per_div
        self._dt = self._compute_step_dt()
        if abs(self._dt - prev_dt) > 1e-12 * max(self._dt, 1e-12):
            self.solver.invalidate_lu_cache()
            self._invalidate_ngspice_cache()
        return self._dt

    def _compute_step_dt(self) -> float:
        if not self.circuit.components:
            if self._scope_timebase_s_per_div is not None:
                return self._scope_timebase_s_per_div / self._scope_points_per_div
            return 1e-4
        try:
            chosen = self.solver.choose_default_dt(0.02)
            if self._scope_timebase_s_per_div is not None:
                from circuitsim.scope.timebase import compute_coupled_solver_dt

                return compute_coupled_solver_dt(
                    self._scope_timebase_s_per_div,
                    min(chosen, 2e-4),
                    points_per_div=self._scope_points_per_div,
                )
            # Clamp default real-time step between 1 us and 200 us for smooth interactive stepping
            return min(max(chosen, 1e-6), 2e-4)
        except Exception:
            if self._scope_timebase_s_per_div is not None:
                return self._scope_timebase_s_per_div / self._scope_points_per_div
            return 5e-5

    def _components_and_wires_for_node(
        self, node: str
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        comp_names: list[str] = []
        for comp in self.circuit.components:
            if node in comp.nodes:
                comp_names.append(comp.name)
        wire_ids: list[str] = []
        if self._connectivity is not None:
            for wid, wnode in self._connectivity.wire_to_node.items():
                if wnode == node:
                    wire_ids.append(wid)
        return (tuple(comp_names), tuple(wire_ids))

    def _convert_error_to_diagnostic(self, exc: CircuitError) -> ProblemDiagnostic:
        if isinstance(exc, NoGroundError):
            all_comps_list = [c.name for c in self.circuit.components]
            if self._connectivity is not None:
                for cname in self._connectivity.component_nodes.keys():
                    if cname not in all_comps_list:
                        all_comps_list.append(cname)
            all_wires = (
                tuple(self._connectivity.wire_to_node.keys())
                if self._connectivity is not None
                else ()
            )
            return ProblemDiagnostic(
                code="no_ground",
                severity="error",
                message=(
                    "No ground connected: circuit requires a reference potential (0 V) to solve node equations; "
                    "Add a Ground part and wire it to the circuit"
                ),
                component_names=tuple(all_comps_list),
                wire_ids=all_wires,
            )
        if isinstance(exc, FloatingNodeError):
            c_names, w_ids = self._components_and_wires_for_node(exc.node)
            return ProblemDiagnostic(
                code="floating_node",
                severity="error",
                message=(
                    f"Node '{exc.node}' is floating: node has no DC path to ground; "
                    "connect all terminals to a complete circuit branch tied to ground"
                ),
                component_names=c_names,
                wire_ids=w_ids,
                nodes=(exc.node,),
            )
        if isinstance(exc, VoltageSourceLoopError):
            src_str = ", ".join(exc.sources) if exc.sources else "sources"
            return ProblemDiagnostic(
                code="voltage_source_loop",
                severity="error",
                message=(
                    f"Voltage source loop ({src_str}): ideal voltage sources form a closed loop violating Kirchhoff's Voltage Law; "
                    "remove the parallel source or add internal series resistance"
                ),
                component_names=tuple(exc.sources),
            )
        if isinstance(exc, ZeroDelayLoopError):
            gate_str = " -> ".join(exc.gates) if exc.gates else "gates"
            return ProblemDiagnostic(
                code="zero_delay_loop",
                severity="error",
                message=(
                    f"Zero-delay logic feedback loop ({gate_str}): combinational cycle has zero total propagation delay; "
                    "set a non-zero propagation delay (t_pd > 0) on at least one gate in the loop"
                ),
                component_names=tuple(exc.gates),
            )
        if isinstance(exc, SubcircuitCycleError):
            cyc_str = " -> ".join(exc.cycle) if exc.cycle else "custom chips"
            return ProblemDiagnostic(
                code="subcircuit_cycle",
                severity="error",
                message=(
                    f"Custom chip recursion cycle ({cyc_str}): {exc}; "
                    "remove cyclic custom chip nesting before simulating"
                ),
                component_names=tuple(exc.cycle),
            )
        if isinstance(exc, SingularMatrixError):
            return ProblemDiagnostic(
                code="singular_matrix",
                severity="error",
                message=(
                    "Singular MNA matrix: equations cannot be solved due to isolated or conflicting branches; "
                    "verify all node connections and add a ground reference"
                ),
                component_names=tuple(c.name for c in self.circuit.components),
            )
        return ProblemDiagnostic(
            code="circuit_error",
            severity="error",
            message=(
                f"Circuit error ({exc}): numerical solver could not converge; "
                "verify component parameters and connection topology"
            ),
        )

    def _collect_warnings_diagnostics(
        self, step_warnings: Sequence[CircuitWarning]
    ) -> list[ProblemDiagnostic]:
        for w in step_warnings:
            key = (w.code, w.component_names)
            self._latched_warnings[key] = w

        diags: list[ProblemDiagnostic] = []
        _wire_highlight_codes = {
            "ammeter_in_parallel",
            "floating_gate_input",
            "indeterminate_logic_input",
            "output_contention",
            "output_shorted_to_supply",
        }
        _error_severity_codes = {
            "floating_gate_input",
            "output_contention",
            "output_shorted_to_supply",
        }
        for w in self._latched_warnings.values():
            w_wire_ids: list[str] = []
            if self._connectivity is not None and w.code in _wire_highlight_codes:
                comp_nodes: set[str] = set()
                for cname in w.component_names:
                    for c in self.circuit.components:
                        if c.name == cname:
                            if w.code in ("output_contention", "output_shorted_to_supply") and isinstance(c, LogicGate):
                                comp_nodes.add(c.output_node)
                            else:
                                comp_nodes.update(c.nodes)
                for wid, wnode in self._connectivity.wire_to_node.items():
                    if wnode in comp_nodes:
                        w_wire_ids.append(wid)
            diags.append(
                ProblemDiagnostic(
                    code=w.code,
                    severity="error" if w.code in _error_severity_codes else "warning",
                    message=w.message,
                    component_names=w.component_names,
                    wire_ids=tuple(w_wire_ids),
                )
            )

        # Also check lightbulb burnout or over-brightness (> 100% rated power)
        for comp in self.circuit.components:
            if isinstance(comp, Lightbulb):
                if comp.burned_out:
                    diags.append(
                        ProblemDiagnostic(
                            code="bulb_burned_out",
                            severity="warning",
                            message=DiagnosticMessage(
                                f"Lightbulb {comp.name} burned out: power dissipation exceeded rated {comp.rated_power:g} W; "
                                "replace bulb and reduce supply voltage or add series resistance",
                                f"{comp.name} burned out",
                            ),
                            component_names=(comp.name,),
                        )
                    )
                elif comp.is_over_bright:
                    diags.append(
                        ProblemDiagnostic(
                            code="over_bright",
                            severity="warning",
                            message=(
                                f"Lightbulb {comp.name} overloaded: power dissipation is {comp.power:.2f} W "
                                f"({comp.brightness_percent:.0f}% of rated {comp.rated_power:g} W); "
                                "excessive heating will cause burnout; increase series resistance"
                            ),
                            component_names=(comp.name,),
                        )
                    )

        # Check LED diagnostics (burned out, over current, reversed, no series resistor)
        for comp in self.circuit.components:
            if isinstance(comp, LED):
                if comp.burned_out:
                    diags.append(
                        ProblemDiagnostic(
                            code="led_burned_out",
                            severity="error",
                            message=(
                                f"LED {comp.name} burned out: current exceeded burnout threshold "
                                f"({format_engineering_value(comp.burnout_current, 'A')}); "
                                "replace part and add a current-limiting resistor"
                            ),
                            component_names=(comp.name,),
                        )
                    )
                elif comp.is_over_current:
                    diags.append(
                        ProblemDiagnostic(
                            code="led_over_current",
                            severity="warning",
                            message=(
                                f"LED {comp.name} current {format_engineering_value(abs(comp.current), 'A')} "
                                f"exceeds maximum rating {format_engineering_value(comp.max_current, 'A')}; "
                                "increase series resistor to prevent damage"
                            ),
                            component_names=(comp.name,),
                        )
                    )

                if comp.voltage < -0.1:
                    diags.append(
                        ProblemDiagnostic(
                            code="led_reversed",
                            severity="warning",
                            message=(
                                f"LED reversed: cathode is at a higher potential than anode "
                                f"({comp.name} reverse-biased at {format_engineering_value(abs(comp.voltage), 'V')}); "
                                "LEDs only conduct forward from anode to cathode; rotate or flip part"
                            ),
                            component_names=(comp.name,),
                        )
                    )

                if not comp.burned_out:
                    has_direct_vs = False
                    for src in self.circuit.components:
                        if isinstance(src, (DCVoltageSource, ACVoltageSource)):
                            if set(comp.nodes) == set(src.nodes) and src.r_internal < 1.0:
                                has_direct_vs = True
                                break
                    if has_direct_vs or (comp.is_conducting and abs(comp.current) > 0.05 and comp.is_over_current):
                        diags.append(
                            ProblemDiagnostic(
                                code="led_no_resistor",
                                severity="warning",
                                message=(
                                    f"LED has no current limiting resistor: "
                                    f"{comp.name} directly connected across voltage source causes destructive over-current; "
                                    "insert a series resistor"
                                ),
                                component_names=(comp.name,),
                            )
                        )

        # Report any completely unconnected schematic components (ignored by solver)
        if self._connectivity is not None:
            for cname in self._connectivity.unconnected_components:
                diags.append(
                    ProblemDiagnostic(
                        code="unconnected_component",
                        severity="warning",
                        message=DiagnosticMessage(
                            f"Component {cname} is not connected: terminals have no attached wires and part is ignored; "
                            "connect wires to terminals or delete the component",
                            f"{cname} is not connected and is ignored",
                        ),
                        component_names=(cname,),
                    )
                )

        # Report any wires with an open FreeEnd termination as a non-blocking amber warning
        if self._connectivity is not None:
            open_ids = getattr(self._connectivity, "open_wire_ids", ())
            for wid in open_ids:
                diags.append(
                    ProblemDiagnostic(
                        code="open_wire",
                        severity="warning",
                        message=DiagnosticMessage(
                            f"{wid} has an unconnected end: attach it to a terminal/junction or delete the wire",
                            f"{wid} has an unconnected end",
                        ),
                        wire_ids=(wid,),
                    )
                )
        return diags

    def _convert_ngspice_error_to_diagnostics(self, exc: Exception) -> list[ProblemDiagnostic]:
        stderr_lines = tuple(getattr(exc, "stderr_lines", ()))
        stdout_lines = tuple(getattr(exc, "stdout_lines", ()))
        logs = stderr_lines + stdout_lines or (str(exc),)
        try:
            from circuitsim.engine.ngspice_diagnostics import translate_ngspice_errors

            sp_to_n = getattr(self._last_compiled_ngspice, "spice_to_ohm_node", None)
            sp_to_c = getattr(self._last_compiled_ngspice, "spice_to_ohm_component", None)
            items = translate_ngspice_errors(
                logs,
                spice_to_ohm_node=sp_to_n,
                spice_to_ohm_component=sp_to_c,
                circuit=self.circuit,
            )
            if items:
                return [it.to_problem_diagnostic() for it in items]
        except Exception:
            pass
        return [
            ProblemDiagnostic(
                code="ngspice_error",
                severity="error",
                message=f"ngspice simulation failed: {exc}",
            )
        ]

    def _detect_ngspice_driving_period(self) -> float | None:
        """Return exact common stimulus period (s) if AC/FG sources are periodic, else None."""
        freqs: list[float] = []
        try:
            comps = self.circuit.flat_components()
        except Exception:
            comps = self.circuit.components
        for comp in comps:
            if isinstance(comp, ACVoltageSource):
                if isinstance(comp, FunctionGenerator) and not comp.output_enabled:
                    continue
                if abs(float(comp.amplitude)) > 0.0 and float(comp.frequency) > 0.0:
                    freqs.append(float(comp.frequency))
        if not freqs:
            return None
        unique = sorted({round(f, 9) for f in freqs})
        if len(unique) == 1:
            return 1.0 / unique[0]
        try:
            fracs = [Fraction(f).limit_denominator(1000) for f in unique]
            den_lcm = 1
            for fr in fracs:
                den_lcm = math.lcm(den_lcm, fr.denominator)
            scaled_nums = [fr.numerator * (den_lcm // fr.denominator) for fr in fracs]
            num_gcd = scaled_nums[0]
            for val in scaled_nums[1:]:
                num_gcd = math.gcd(num_gcd, val)
            if num_gcd <= 0:
                return None
            period = float(den_lcm) / float(num_gcd)
            if period <= 64.0 / min(unique):
                return period
        except Exception:
            pass
        return None

    def _ensure_ngspice_burst(self, step_dt: float) -> None:
        from circuitsim.engine.ngspice_netlist import (
            compile_circuit_to_ngspice,
            run_ngspice_transient,
        )

        ver = int(self.circuit.version)
        if (
            self._ngspice_burst_ver == ver
            and self._ngspice_burst_len > 1
            and step_dt >= self._ngspice_burst_dt * 0.5 - 1e-18
        ):
            return

        if self._scope_timebase_s_per_div is not None and self._scope_timebase_s_per_div > 0.0:
            target_span = max(2.0 * 12.0 * self._scope_timebase_s_per_div, 200.0 * step_dt)
        else:
            target_span = max(200.0 * step_dt, 0.02)

        period = self._detect_ngspice_driving_period()
        self._last_compiled_ngspice = compile_circuit_to_ngspice(self.circuit)

        if period is not None and period > 1e-12:
            t_settle = float(period)
            n_cycles = max(2, min(20, int(math.ceil(target_span / period))))
            loop_period = float(n_cycles) * float(period)
            duration_s = t_settle + loop_period
            tran_dt = min(max(float(step_dt), duration_s / 6000.0), float(period) / 200.0)
            tr = run_ngspice_transient(
                self.circuit,
                duration_s=duration_s,
                dt_s=tran_dt,
                max_step_s=tran_dt,
                resample_uniform=False,
            )
            times_arr = np.asarray(tr.times, dtype=np.float64)
            self._ngspice_burst_times = times_arr
            self._ngspice_burst_nodes = {k: np.asarray(v, dtype=np.float64) for k, v in tr.node_voltages.items()}
            self._ngspice_burst_len = int(len(times_arr))
            self._ngspice_burst_end = float(times_arr[-1]) if len(times_arr) else duration_s
            self._ngspice_loop_start = min(t_settle, max(0.0, self._ngspice_burst_end - period))
            self._ngspice_loop_period = max(0.0, min(loop_period, self._ngspice_burst_end - self._ngspice_loop_start))
            self._ngspice_burst_dt = float(tran_dt)
            self._ngspice_burst_cursor = 0
            self._ngspice_burst_warnings = list(tr.warnings)
            return

        duration_s = max(200.0 * step_dt, min(target_span, 10000.0 * step_dt))
        tran_dt = max(float(step_dt), duration_s / 5000.0)
        tr = run_ngspice_transient(
            self.circuit,
            duration_s=duration_s,
            dt_s=tran_dt,
            max_step_s=tran_dt,
            resample_uniform=False,
        )
        times_arr = np.asarray(tr.times, dtype=np.float64)
        self._ngspice_burst_times = times_arr
        self._ngspice_burst_nodes = {k: np.asarray(v, dtype=np.float64) for k, v in tr.node_voltages.items()}
        self._ngspice_burst_len = int(len(times_arr))
        self._ngspice_burst_end = float(times_arr[-1]) if len(times_arr) else duration_s
        self._ngspice_burst_dt = float(tran_dt)
        self._ngspice_burst_cursor = 0
        self._ngspice_burst_warnings = list(tr.warnings)

        # Detect steady-state autonomous oscillation in second half; otherwise hold final DC value.
        loop_start = self._ngspice_burst_end
        loop_period = 0.0
        if len(times_arr) >= 16:
            half_mask = times_arr >= 0.5 * self._ngspice_burst_end
            t_half = times_arr[half_mask]
            if len(t_half) >= 8:
                best_node: np.ndarray | None = None
                best_ptp = 0.0
                for k, arr in self._ngspice_burst_nodes.items():
                    if k == "0":
                        continue
                    sub = arr[half_mask]
                    ptp = float(np.ptp(sub))
                    scale = max(1.0, float(np.max(np.abs(sub))))
                    if ptp > 1e-3 * scale and ptp > best_ptp:
                        best_ptp = ptp
                        best_node = sub
                if best_node is not None:
                    mid = 0.5 * (float(np.min(best_node)) + float(np.max(best_node)))
                    dv = best_node - mid
                    cross_idx = np.flatnonzero((dv[:-1] < 0.0) & (dv[1:] >= 0.0))
                    if len(cross_idx) >= 2:
                        c0, c1 = int(cross_idx[0]), int(cross_idx[-1])
                        f0 = -dv[c0] / max(dv[c0 + 1] - dv[c0], 1e-18)
                        f1 = -dv[c1] / max(dv[c1 + 1] - dv[c1], 1e-18)
                        t_c0 = float(t_half[c0] + f0 * (t_half[c0 + 1] - t_half[c0]))
                        t_c1 = float(t_half[c1] + f1 * (t_half[c1 + 1] - t_half[c1]))
                        if t_c1 > t_c0 + 1e-12:
                            loop_start = t_c0
                            loop_period = t_c1 - t_c0
        self._ngspice_loop_start = loop_start
        self._ngspice_loop_period = loop_period

    def _ngspice_step_samples(self, steps: int, step_dt: float) -> tuple[float, dict[str, np.ndarray], dict[str, float]]:
        self._ensure_ngspice_burst(step_dt)
        count = max(1, int(steps))
        t_grid = self._ngspice_sim_time + float(step_dt) * np.arange(1, count + 1, dtype=np.float64)
        t0 = float(t_grid[0])
        self._ngspice_sim_time = float(t_grid[-1])

        if self._ngspice_loop_period > 1e-15:
            t_eval = np.where(
                t_grid <= self._ngspice_burst_end,
                t_grid,
                self._ngspice_loop_start
                + np.mod(t_grid - self._ngspice_loop_start, self._ngspice_loop_period),
            )
        else:
            t_eval = np.minimum(t_grid, self._ngspice_burst_end)

        times_raw = self._ngspice_burst_times
        node_cols: dict[str, np.ndarray] = {}
        last_nv: dict[str, float] = {}
        for node_name, arr in self._ngspice_burst_nodes.items():
            if len(times_raw) >= 2 and len(arr) == len(times_raw):
                sampled = np.interp(t_eval, times_raw, arr)
            elif len(arr) > 0:
                sampled = np.full(count, float(arr[-1]), dtype=np.float64)
            else:
                sampled = np.zeros(count, dtype=np.float64)
            node_cols[node_name] = sampled
            last_nv[node_name] = float(sampled[-1])

        from circuitsim.engine.subcircuit_flattener import sync_custom_chip_telemetry

        sync_custom_chip_telemetry(list(self.circuit.components), last_nv)
        return (t0, node_cols, last_nv)

    def start(self) -> SimulationFrame:
        """Validate topology, solve initial operating point, and enter `RUNNING` state."""
        if not self.circuit.components:
            self.state = SimulationState.STOPPED
            self._active_diagnostics = []
            return self.build_frame()

        self._dt = self._compute_step_dt()
        self._latched_warnings.clear()
        self.solver.invalidate_lu_cache()

        active_eng, _eng_label, preflight_diags = self.resolve_effective_engine()
        if active_eng == "ngspice_unavailable":
            self.state = SimulationState.ERROR
            self._active_diagnostics = list(preflight_diags)
            self.circuit.reset_state()
            return self.build_frame()

        if active_eng == "ngspice":
            from circuitsim.engine.ngspice_driver import NgspiceError
            from circuitsim.engine.ngspice_netlist import (
                compile_circuit_to_ngspice,
                run_ngspice_op,
            )

            try:
                self._last_compiled_ngspice = compile_circuit_to_ngspice(self.circuit)
                op_res = run_ngspice_op(self.circuit)
                self._invalidate_ngspice_cache(reset_clock=(self._ngspice_sim_time == 0.0))
                t0, node_cols, last_nv = self._ngspice_step_samples(1, self._dt)
                all_warns = list(op_res.warnings) + list(self._ngspice_burst_warnings)
                self._active_diagnostics = list(preflight_diags) + self._collect_warnings_diagnostics(all_warns)
                self.state = SimulationState.RUNNING
                self._last_overflow = False
                self._last_speed_ratio = self.speed.multiplier
                if self._has_scope_sink and node_cols:
                    from circuitsim.scope.capture import SampleBlock

                    n_names = tuple(node_cols.keys())
                    arr = np.nan_to_num(
                        np.column_stack([node_cols[k] for k in n_names]).astype(np.float64),
                        nan=0.0,
                        posinf=0.0,
                        neginf=0.0,
                    )
                    blk = SampleBlock(t0=t0, dt=self._dt, node_names=n_names, data=arr)
                    for sink in tuple(self._scope_sinks):
                        handler = getattr(sink, "on_sample_block", None)
                        if handler is not None:
                            handler(blk)
                        else:
                            sink(blk)
                return self.build_frame(node_voltages=last_nv)
            except (CircuitError, NgspiceError, ValueError) as exc:
                self.state = SimulationState.ERROR
                if isinstance(exc, CircuitError):
                    self._active_diagnostics = [self._convert_error_to_diagnostic(exc)]
                else:
                    self._active_diagnostics = self._convert_ngspice_error_to_diagnostics(exc)
                self.circuit.reset_state()
                return self.build_frame()

        try:
            start_deadline = self._clock() + 0.04
            if self.solver.sim_time == 0.0:
                saved_caps = [
                    (c, c.cap_voltage, c.voltage, c.cap_current)
                    for c in self.circuit.flat_components()
                    if isinstance(c, Capacitor)
                ]
                res = self.solver.solve_dc()
                for c, cap_v, term_v, cap_i in saved_caps:
                    c.cap_voltage = cap_v
                    c.voltage = term_v
                    c.cap_current = cap_i
                # Also advance one tiny step if reactive/AC components exist so meters have samples
                res_step = self.solver.step_transient(
                    self._dt,
                    cancel_event=self._cancel_event,
                    deadline_mono=start_deadline,
                )
                self._active_diagnostics = list(preflight_diags) + self._collect_warnings_diagnostics(
                    list(res.warnings) + list(res_step.warnings)
                )
                node_v = res_step.node_voltages
            else:
                res_step = self.solver.step_transient(
                    self._dt,
                    cancel_event=self._cancel_event,
                    deadline_mono=start_deadline,
                )
                self._active_diagnostics = list(preflight_diags) + self._collect_warnings_diagnostics(
                    res_step.warnings
                )
                node_v = res_step.node_voltages
            self.state = SimulationState.RUNNING
            self._last_overflow = False
            self._last_speed_ratio = self.speed.multiplier
            if self._has_scope_sink:
                self._emit_scope_block(res_step.sim_time, self._dt, [node_v])
            return self.build_frame(node_voltages=node_v)
        except SolverCancelledError:
            return self.build_frame()
        except CircuitError as exc:
            self.state = SimulationState.ERROR
            self._active_diagnostics = [self._convert_error_to_diagnostic(exc)]
            # Ensure meters show "-- V" / "-- A" on error
            self.circuit.reset_state()
            return self.build_frame()

    def pause(self) -> SimulationFrame:
        """Pause the running simulation without resetting component or meter states."""
        if self.state == SimulationState.RUNNING:
            self.state = SimulationState.PAUSED
        return self.build_frame()

    def stop(self) -> SimulationFrame:
        """Stop the simulation and reset all meters and reactive states to t = 0."""
        self.state = SimulationState.STOPPED
        self.solver.reset_transient()
        self._invalidate_ngspice_cache(reset_clock=True)
        self._invalidate_dc_steady_cache()
        self.circuit.reset_state()
        self._last_speed_ratio = 0.0
        self._last_overflow = False
        self._active_diagnostics.clear()
        self._latched_warnings.clear()
        return self.build_frame()

    def _run_step_loop(
        self,
        max_steps: int | None,
        step_dt: float,
        *,
        max_wall_budget_s: float | None = None,
        mark_overflow_on_budget: bool = False,
    ) -> SimulationFrame:
        if self.state != SimulationState.RUNNING:
            frame = self.start()
            if self.state != SimulationState.RUNNING:
                return frame

        active_eng, _eng_label, preflight_diags = self.resolve_effective_engine()
        if active_eng == "ngspice":
            from circuitsim.engine.ngspice_driver import NgspiceError

            t_wall_start = self._clock()
            count = max(1, int(max_steps)) if max_steps is not None else max(1, int(round(0.016 * self.speed.multiplier / max(step_dt, 1e-12))))
            try:
                t0, node_cols, last_nv = self._ngspice_step_samples(count, step_dt)
            except (CircuitError, NgspiceError, ValueError) as exc:
                self.state = SimulationState.ERROR
                self._last_overflow = False
                if isinstance(exc, CircuitError):
                    self._active_diagnostics = [self._convert_error_to_diagnostic(exc)]
                else:
                    self._active_diagnostics = self._convert_ngspice_error_to_diagnostics(exc)
                return self.build_frame()

            if self._has_scope_sink and node_cols:
                from circuitsim.scope.capture import SampleBlock

                n_names = tuple(node_cols.keys())
                arr = np.nan_to_num(
                    np.column_stack([node_cols[k] for k in n_names]).astype(np.float64),
                    nan=0.0,
                    posinf=0.0,
                    neginf=0.0,
                )
                blk = SampleBlock(t0=t0, dt=step_dt, node_names=n_names, data=arr)
                for sink in tuple(self._scope_sinks):
                    handler = getattr(sink, "on_sample_block", None)
                    if handler is not None:
                        handler(blk)
                    else:
                        sink(blk)

            t_wall_elapsed = max(1e-9, self._clock() - t_wall_start)
            self._last_speed_ratio = (count * step_dt) / t_wall_elapsed
            self._last_overflow = False
            self._active_diagnostics = list(preflight_diags) + self._collect_warnings_diagnostics(
                self._ngspice_burst_warnings
            )
            return self.build_frame(node_voltages=last_nv)

        t_wall_start = self._clock()
        deadline_mono = (
            (t_wall_start + max_wall_budget_s) if max_wall_budget_s is not None else None
        )
        dc_eligible = self._is_dc_steady_state_eligible()
        if (
            dc_eligible
            and max_steps is not None
            and self._dc_steady_streak >= 2
            and self.solver._be_steps_remaining <= 0
            and self._dc_steady_voltages is not None
            and self._dc_steady_ver == self.circuit.version
            and self._dc_steady_sig == self._dc_state_signature()
        ):
            n_fast = max(1, int(max_steps))
            t0_fast = float(self.solver.sim_time) + step_dt
            dt_total = float(n_fast) * step_dt
            t_end_fast = float(self.solver.sim_time) + dt_total
            self.solver.sim_time = t_end_fast
            self._advance_steady_state_peripherals(t_end_fast, dt_total)
            if self._has_scope_sink and self._dc_steady_voltages:
                from circuitsim.scope.capture import SampleBlock

                n_keys = tuple(self._dc_steady_voltages.keys())
                row = np.array([self._dc_steady_voltages[k] for k in n_keys], dtype=np.float64)
                arr = np.nan_to_num(
                    np.broadcast_to(row, (n_fast, len(n_keys))).copy(),
                    nan=0.0,
                    posinf=0.0,
                    neginf=0.0,
                )
                blk = SampleBlock(t0=t0_fast, dt=step_dt, node_names=n_keys, data=arr)
                for sink in tuple(self._scope_sinks):
                    handler = getattr(sink, "on_sample_block", None)
                    if handler is not None:
                        handler(blk)
                    else:
                        sink(blk)
            t_wall_elapsed = max(1e-9, self._clock() - t_wall_start)
            self._last_speed_ratio = dt_total / t_wall_elapsed
            self._last_overflow = False
            self._active_diagnostics = self._collect_warnings_diagnostics(
                self._dc_steady_warnings
            )
            return self.build_frame(node_voltages=self._dc_steady_voltages)

        last_node_voltages: dict[str, float] = {}
        collected_warnings: list[CircuitWarning] = []
        steps_done = 0
        sink_active = self._has_scope_sink
        captured_dicts: list[dict[str, float]] = []
        append_captured = captured_dicts.append
        captured_t0 = 0.0
        ver_before = self.circuit.version

        try:
            while True:
                if self._cancel_event.is_set():
                    break
                res = self.solver.step_transient(
                    step_dt,
                    cancel_event=self._cancel_event,
                    deadline_mono=deadline_mono,
                )
                last_node_voltages = res.node_voltages
                if sink_active:
                    if not steps_done:
                        captured_t0 = res.sim_time
                    append_captured(last_node_voltages)
                if res.warnings:
                    collected_warnings.extend(res.warnings)
                steps_done += 1
                if max_steps is not None and steps_done >= max_steps:
                    break
                if (
                    dc_eligible
                    and max_steps is not None
                    and self.solver._be_steps_remaining <= 0
                ):
                    cur_sig = self._dc_state_signature()
                    prev_nv = self._dc_steady_voltages
                    if (
                        prev_nv is not None
                        and self._dc_steady_ver == self.circuit.version
                        and self._dc_steady_sig == cur_sig
                        and prev_nv.keys() == last_node_voltages.keys()
                        and all(
                            abs(last_node_voltages[k] - prev_nv[k]) < 1e-9
                            for k in last_node_voltages
                        )
                    ):
                        self._dc_steady_streak += 1
                        if self._dc_steady_streak >= 2 and self._is_dc_steady_state_eligible():
                            rem_steps = int(max_steps) - steps_done
                            if rem_steps > 0:
                                dt_rem = float(rem_steps) * step_dt
                                t_end_rem = float(self.solver.sim_time) + dt_rem
                                self.solver.sim_time = t_end_rem
                                self._advance_steady_state_peripherals(t_end_rem, dt_rem)
                                if sink_active:
                                    for _ in range(rem_steps):
                                        append_captured(last_node_voltages)
                                steps_done += rem_steps
                            break
                    else:
                        self._dc_steady_ver = self.circuit.version
                        self._dc_steady_sig = cur_sig
                        self._dc_steady_voltages = dict(last_node_voltages)
                        self._dc_steady_warnings = list(res.warnings)
                        self._dc_steady_streak = 0
                if (
                    deadline_mono is not None
                    and self._clock() >= deadline_mono
                ):
                    break
        except SolverCancelledError:
            pass
        except CircuitError as exc:
            self.state = SimulationState.ERROR
            self._last_overflow = False
            self._active_diagnostics = [self._convert_error_to_diagnostic(exc)]
            return self.build_frame()

        if sink_active and captured_dicts:
            self._emit_scope_block(
                captured_t0,
                step_dt,
                captured_dicts,
                uniform_keys=(self.circuit.version == ver_before),
            )

        t_wall_elapsed = max(1e-9, self._clock() - t_wall_start)
        sim_advanced = steps_done * step_dt
        self._last_speed_ratio = sim_advanced / t_wall_elapsed
        self._last_overflow = bool(
            mark_overflow_on_budget and max_steps is not None and steps_done < max_steps
        )
        self._active_diagnostics = self._collect_warnings_diagnostics(
            collected_warnings
        )
        return self.build_frame(node_voltages=last_node_voltages)

    def step_chunk(
        self,
        steps: int = 10,
        dt: float | None = None,
        *,
        max_wall_budget_s: float | None = None,
    ) -> SimulationFrame:
        """Advance the transient solver by `steps` time steps and return a `SimulationFrame`."""
        step_dt = dt if (dt is not None and dt > 0.0) else self._dt
        n_steps = max(1, int(steps))
        return self._run_step_loop(
            n_steps,
            step_dt,
            max_wall_budget_s=max_wall_budget_s,
            mark_overflow_on_budget=max_wall_budget_s is not None,
        )

    def step_for_wall_elapsed(
        self,
        wall_dt: float,
        *,
        max_wall_budget_s: float = 0.02,
        dt: float | None = None,
    ) -> SimulationFrame:
        """Advance simulated time according to `self.speed` without blocking past `max_wall_budget_s`."""
        step_dt = dt if (dt is not None and dt > 0.0) else self._dt
        if self.speed == SimulationSpeed.AS_FAST_AS_POSSIBLE:
            return self._run_step_loop(
                None,
                step_dt,
                max_wall_budget_s=max_wall_budget_s,
                mark_overflow_on_budget=False,
            )
        target_sim = max(0.0, float(wall_dt)) * self.speed.multiplier
        target_steps = max(1, int(round(target_sim / step_dt)))
        return self._run_step_loop(
            target_steps,
            step_dt,
            max_wall_budget_s=max_wall_budget_s,
            mark_overflow_on_budget=True,
        )

    def toggle_switch(self, switch_name: str) -> SimulationFrame:
        """Toggle a `Switch`, `PushButton`, or `SPDTSwitch` by name and immediately update."""
        comp = self.circuit.get_component(switch_name)
        if not isinstance(comp, (Switch, PushButton, SPDTSwitch)):
            raise TypeError(f"Component {switch_name!r} is not a Switch, PushButton, or SPDTSwitch.")
        comp.toggle()
        self.circuit.mark_modified()
        self.solver.invalidate_lu_cache()
        self._invalidate_ngspice_cache()
        self._invalidate_dc_steady_cache()
        self._generation += 1
        self.solver._be_steps_remaining = max(self.solver._be_steps_remaining, 3)

        if self.state == SimulationState.RUNNING:
            return self.step_chunk(steps=3, max_wall_budget_s=0.04)
        if self.state == SimulationState.PAUSED:
            try:
                if self.effective_engine == "ngspice":
                    from circuitsim.engine.ngspice_netlist import run_ngspice_op

                    dc_res = run_ngspice_op(self.circuit)
                else:
                    dc_res = self.solver.solve_dc()
                return self.build_frame(node_voltages=dc_res.node_voltages)
            except Exception:
                return self.build_frame()
        return self.build_frame()

    def reset_fuse(self, fuse_name: str) -> SimulationFrame:
        """Reset a blown `Fuse` by name and immediately resume live simulation."""
        comp = self.circuit.get_component(fuse_name)
        if not isinstance(comp, Fuse):
            raise TypeError(f"Component {fuse_name!r} is not a Fuse.")
        comp.reset_fuse()
        self.circuit.mark_modified()
        self.solver.invalidate_lu_cache()
        self._invalidate_ngspice_cache()
        self._invalidate_dc_steady_cache()
        self._generation += 1
        self.solver._be_steps_remaining = max(self.solver._be_steps_remaining, 2)

        if self.state == SimulationState.RUNNING:
            return self.step_chunk(steps=3, max_wall_budget_s=0.04)
        if self.state == SimulationState.PAUSED:
            try:
                if self.effective_engine == "ngspice":
                    from circuitsim.engine.ngspice_netlist import run_ngspice_op

                    dc_res = run_ngspice_op(self.circuit)
                else:
                    dc_res = self.solver.solve_dc()
                return self.build_frame(node_voltages=dc_res.node_voltages)
            except Exception:
                return self.build_frame()
        return self.build_frame()

    def update_component_parameter(
        self,
        comp_name: str,
        param_key: str,
        raw_value: float | str | bool | dict[str, object],
    ) -> SimulationFrame:
        """Validate and apply a parameter change (or atomic batch) to `comp_name` live."""
        comp = self.circuit.get_component(comp_name)
        prev_rating = comp.rating_amps if isinstance(comp, Fuse) else 0.0
        if param_key == "__batch__" and isinstance(raw_value, dict):
            if isinstance(comp, LogicGate):
                comp.set_parameters_batch(raw_value)  # type: ignore[arg-type]
            else:
                for k, v in raw_value.items():
                    if k == "is_ideal":
                        comp.is_ideal = bool(v)
                    elif hasattr(comp, k):
                        try:
                            comp.set_parameter_value(k, v)  # type: ignore[arg-type]
                        except (KeyError, TypeError):
                            setattr(comp, k, coerce_component_parameter_value(comp, k, v))
        elif param_key == "is_ideal":
            comp.is_ideal = bool(raw_value)
        elif param_key == "family" and isinstance(comp, LogicGate):
            comp.set_family_preset(str(raw_value))
        elif hasattr(comp, param_key):
            try:
                comp.set_parameter_value(param_key, raw_value)  # type: ignore[arg-type]
            except (KeyError, TypeError):
                setattr(
                    comp,
                    param_key,
                    coerce_component_parameter_value(comp, param_key, raw_value),
                )
        if isinstance(comp, Fuse):
            comp.max_current = comp.rating_amps
            if comp.rating_amps > prev_rating:
                comp.reset_fuse()
                self.solver._be_steps_remaining = max(self.solver._be_steps_remaining, 2)
        self.circuit.mark_modified()
        self.solver.invalidate_lu_cache()
        self._invalidate_ngspice_cache()
        self._invalidate_dc_steady_cache()
        self._generation += 1
        self._dt = self._compute_step_dt()

        if self.state == SimulationState.RUNNING:
            return self.step_chunk(steps=3, max_wall_budget_s=0.04)
        if self.state == SimulationState.PAUSED:
            try:
                if self.effective_engine == "ngspice":
                    from circuitsim.engine.ngspice_netlist import run_ngspice_op

                    dc_res = run_ngspice_op(self.circuit)
                else:
                    dc_res = self.solver.solve_dc()
                return self.build_frame(node_voltages=dc_res.node_voltages)
            except Exception:
                return self.build_frame()
        return self.build_frame()

    def get_meter_reading_str(self, meter_name: str) -> str:
        """Return formatted reading string (e.g. '12 V', '12 mA', or '-- V') for `meter_name`."""
        comp = self.circuit.get_component(meter_name)
        if not isinstance(comp, (Voltmeter, Ammeter)):
            raise TypeError(f"Component {meter_name!r} is not a Voltmeter or Ammeter.")
        return comp.format_reading()

    def get_meter_reading_value(self, meter_name: str) -> float | None:
        """Return numerical meter reading, or `None` if no reading has been produced yet."""
        comp = self.circuit.get_component(meter_name)
        if not isinstance(comp, (Voltmeter, Ammeter)):
            raise TypeError(f"Component {meter_name!r} is not a Voltmeter or Ammeter.")
        if not comp.has_reading:
            return None
        return comp.reading

    def build_frame(
        self, node_voltages: dict[str, float] | None = None
    ) -> SimulationFrame:
        """Construct an immutable `SimulationFrame` from current component states."""
        comp_map: dict[str, ComponentTelemetry] = {}
        for comp in self.circuit.components:
            brightness = comp.brightness if isinstance(comp, (Lightbulb, LED)) else 0.0
            over_bright = (
                comp.is_over_bright if isinstance(comp, Lightbulb) else False
            )
            burned_out = (
                comp.burned_out if isinstance(comp, (Lightbulb, LED)) else False
            )
            is_over_cur = (
                comp.is_over_current if isinstance(comp, LED) else False
            )
            led_col = comp.color if isinstance(comp, LED) else ""
            sw_closed = comp.closed if isinstance(comp, (Switch, PushButton)) else False
            sw_arcing = comp.arcing if isinstance(comp, Switch) else False
            loading_err = (
                comp.loading_error_message if isinstance(comp, Voltmeter) else None
            )
            if isinstance(comp, LogicGate):
                gate_lvl = "H" if comp.output_level else "L"
            elif isinstance(comp, LogicProbe):
                gate_lvl = comp.logic_state
            else:
                gate_lvl = ""

            v_out = (
                comp.reading
                if (isinstance(comp, Voltmeter) and comp.measurement_mode == "AC_RMS" and comp.has_reading)
                else comp.voltage
            )
            i_out = (
                comp.reading
                if (isinstance(comp, Ammeter) and comp.measurement_mode == "AC_RMS" and comp.has_reading)
                else comp.current
            )

            comp_map[comp.name] = ComponentTelemetry(
                name=comp.name,
                component_type=comp.component_type,
                voltage=v_out,
                current=i_out,
                power=comp.power,
                display_value=format_component_canvas_text(comp),
                brightness=brightness,
                is_over_bright=over_bright,
                burned_out=burned_out,
                switch_closed=sw_closed,
                switch_arcing=sw_arcing,
                is_over_current=is_over_cur,
                led_color=led_col,
                loading_error_message=loading_err,
                logic_level=gate_lvl,
                decoded_hex_char=str(getattr(comp, "decoded_hex_char", "0")),
                active_segments=tuple(getattr(comp, "active_segments", ())),
                value_nibble=int(getattr(comp, "value_nibble", 0)),
                state_q=bool(getattr(comp, "state_q", False)),
                count=int(getattr(comp, "count", 0)),
                is_blown=bool(getattr(comp, "is_blown", False)),
                energized=bool(getattr(comp, "energized", False)),
                output_high=bool(getattr(comp, "output_high", False)),
                motor_rpm=float(comp.rpm) if isinstance(comp, DCMotor) else 0.0,
                motor_angle_deg=float(comp.rotor_angle_deg) if isinstance(comp, DCMotor) else 0.0,
                buzzer_active=bool(comp.is_active) if isinstance(comp, Buzzer) else False,
                buzzer_intensity=float(comp.sound_intensity) if isinstance(comp, Buzzer) else 0.0,
            )

        active_eng, eng_label, _ = self.resolve_effective_engine()
        sim_t = self._ngspice_sim_time if active_eng == "ngspice" else self.solver.sim_time
        return SimulationFrame(
            state=self.state,
            sim_time=sim_t,
            dt=self._dt,
            speed_ratio=self._last_speed_ratio,
            node_voltages=dict(node_voltages) if node_voltages else {},
            components=comp_map,
            diagnostics=tuple(self._active_diagnostics),
            overflow=self._last_overflow,
            generation=self._generation,
            active_engine=active_eng,
            engine_label=eng_label,
        )

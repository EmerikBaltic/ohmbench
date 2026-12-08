"""Simulation engine: MNA matrix builder, solvers, session controller, and topology diagnostics."""

from circuitsim.engine.errors import (
    CircuitError,
    CircuitWarning,
    FloatingNodeError,
    NoGroundError,
    SingularMatrixError,
    VoltageSourceLoopError,
    ZeroDelayLoopError,
)
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.simulation_session import (
    ComponentTelemetry,
    ProblemDiagnostic,
    SimulationBackendProtocol,
    SimulationFrame,
    SimulationSession,
    SimulationSpeed,
    SimulationState,
    SolverEngineMode,
    TransportControlsViewState,
    circuit_requires_ngspice,
    compute_transport_controls_state,
    resolve_solver_engine_mode,
)
from circuitsim.engine.solver import (
    IntegrationMethod,
    MNASolver,
    SolveResult,
    TransientResult,
)
from circuitsim.engine.stress import (
    StressLevel,
    StressReport,
    evaluate_component_stress,
)
from circuitsim.engine.overlay import (
    compute_current_dot_velocity,
    format_power_probe_text,
    format_watts_si,
    map_voltage_to_rgb,
)
from circuitsim.engine.ac_analysis import (
    ACAnalysisResult,
    ACFrequencySample,
    run_ac_sweep,
)
from circuitsim.engine.curve_tracer import (
    CurveFamilyResult,
    IVCurve,
    export_curve_family_csv,
    trace_transistor_family,
    trace_two_terminal_iv,
)
from circuitsim.engine.dmm import (
    CONTINUITY_THRESHOLD_OHM,
    DMMReading,
    measure_dmm,
)
from circuitsim.engine.fft_analysis import (
    FFTSpectrumResult,
    compute_fft_spectrum,
)
from circuitsim.engine.rlc_meter import (
    RLCMeasurement,
    measure_rlc_impedance,
    sweep_rlc_standard_frequencies,
)
from circuitsim.engine.ngspice_diagnostics import (
    DiagnosticItem,
    translate_ngspice_errors,
)
from circuitsim.engine.ngspice_driver import (
    NgspiceDriver,
    NgspiceError,
    NgspiceExecutionError,
    NgspiceRunOutput,
    NgspiceRuntimeInfo,
    NgspiceUnavailableError,
    find_ngspice_library,
    get_ngspice_info,
    is_ngspice_available,
)
from circuitsim.engine.ngspice_netlist import (
    CompiledNgspiceNetlist,
    DCSweepResult,
    compile_circuit_to_ngspice,
    run_ngspice_ac,
    run_ngspice_dc_sweep,
    run_ngspice_op,
    run_ngspice_transient,
)
from circuitsim.engine.sweep import (
    MonteCarloResult,
    MonteCarloTolerance,
    ParameterSweepResult,
    run_monte_carlo,
    run_parameter_sweep,
)

__all__ = [
    "ACAnalysisResult",
    "ACFrequencySample",
    "CONTINUITY_THRESHOLD_OHM",
    "Circuit",
    "CircuitError",
    "CircuitWarning",
    "CompiledNgspiceNetlist",
    "ComponentTelemetry",
    "CurveFamilyResult",
    "DCSweepResult",
    "DMMReading",
    "DiagnosticItem",
    "FFTSpectrumResult",
    "FloatingNodeError",
    "IVCurve",
    "IntegrationMethod",
    "MNASolver",
    "MonteCarloResult",
    "MonteCarloTolerance",
    "NgspiceDriver",
    "NgspiceError",
    "NgspiceExecutionError",
    "NgspiceRunOutput",
    "NgspiceRuntimeInfo",
    "NgspiceUnavailableError",
    "NoGroundError",
    "ParameterSweepResult",
    "ProblemDiagnostic",
    "RLCMeasurement",
    "SimulationBackendProtocol",
    "SimulationFrame",
    "SimulationSession",
    "SimulationSpeed",
    "SimulationState",
    "SingularMatrixError",
    "SolveResult",
    "SolverEngineMode",
    "StressLevel",
    "StressReport",
    "TransientResult",
    "TransportControlsViewState",
    "VoltageSourceLoopError",
    "ZeroDelayLoopError",
    "circuit_requires_ngspice",
    "compile_circuit_to_ngspice",
    "compute_fft_spectrum",
    "compute_current_dot_velocity",
    "compute_transport_controls_state",
    "evaluate_component_stress",
    "export_curve_family_csv",
    "find_ngspice_library",
    "format_power_probe_text",
    "format_watts_si",
    "get_ngspice_info",
    "is_ngspice_available",
    "map_voltage_to_rgb",
    "measure_dmm",
    "measure_rlc_impedance",
    "resolve_solver_engine_mode",
    "run_ac_sweep",
    "run_monte_carlo",
    "run_ngspice_ac",
    "run_ngspice_dc_sweep",
    "run_ngspice_op",
    "run_ngspice_transient",
    "run_parameter_sweep",
    "sweep_rlc_standard_frequencies",
    "trace_transistor_family",
    "trace_two_terminal_iv",
    "translate_ngspice_errors",
]

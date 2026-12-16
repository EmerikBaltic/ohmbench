"""Qt-free interactive Guided Mini-Labs with starter builders and live simulation verifiers."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable

from circuitsim.components import (
    ACVoltageSource,
    Capacitor,
    CustomChip,
    DCVoltageSource,
    Diode,
    Ground,
    LED,
    OpAmp,
    Resistor,
    ZenerDiode,
)
from circuitsim.engine.ac_analysis import run_ac_sweep
from circuitsim.engine.examples_catalog import build_example_document
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.ngspice_driver import is_ngspice_available
from circuitsim.engine.ngspice_netlist import run_ngspice_op
from circuitsim.engine.solver import MNASolver
from circuitsim.io.circ_serializer import PlacedComponentSpec
from circuitsim.wiring.model import JunctionRef, TerminalRef, WireGraph
from circuitsim.wiring.serializer import CircuitDocumentV2


@dataclass(frozen=True)
class GuidedLab:
    """Step-by-step interactive lab challenge verified against actual simulation output."""

    id: str
    title: str
    difficulty: str
    objective: str
    steps: tuple[str, ...]
    hints: tuple[str, ...]
    starter_builder: Callable[[], CircuitDocumentV2]
    verifier: Callable[[Circuit], "LabCheckResult"]


@dataclass(frozen=True)
class LabCheckResult:
    """Verification verdict for a student's lab circuit."""

    lab_id: str
    passed: bool
    score_pct: int
    summary: str
    checks: tuple[tuple[bool, str], ...]


def _starter_voltage_divider() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("V1", "vin", "0", voltage=5.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vin", "vout", resistance=1000.0), (260.0, 140.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R2", "vout", "0", resistance=330.0), (260.0, 260.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (180.0, 360.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V1", "pos"), TerminalRef("R1", "a"))
    g = g.add_wire(TerminalRef("R1", "b"), TerminalRef("R2", "a"))
    g = g.add_junction((180.0, 320.0), "J_gnd")
    g = g.add_wire(TerminalRef("V1", "neg"), JunctionRef("J_gnd"))
    g = g.add_wire(TerminalRef("R2", "b"), JunctionRef("J_gnd"))
    g = g.add_wire(TerminalRef("GND1", "gnd"), JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _starter_safe_led() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("V1", "vcc", "0", voltage=5.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vcc", "va", resistance=2200.0), (240.0, 140.0)),
        PlacedComponentSpec(LED("D1", "va", "0", forward_voltage=2.0), (360.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (240.0, 320.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V1", "pos"), TerminalRef("R1", "a"))
    g = g.add_wire(TerminalRef("R1", "b"), TerminalRef("D1", "anode"))
    g = g.add_junction((240.0, 280.0), "J_gnd")
    g = g.add_wire(TerminalRef("V1", "neg"), JunctionRef("J_gnd"))
    g = g.add_wire(TerminalRef("D1", "cathode"), JunctionRef("J_gnd"))
    g = g.add_wire(TerminalRef("GND1", "gnd"), JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _starter_rc_filter() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(ACVoltageSource("V1", "vin", "0", amplitude=5.0, frequency=1000.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vin", "vout", resistance=1000.0), (240.0, 140.0)),
        PlacedComponentSpec(Capacitor("C1", "vout", "0", capacitance=10e-9, esr=0.0), (360.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (240.0, 320.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V1", "pos"), TerminalRef("R1", "a"))
    g = g.add_wire(TerminalRef("R1", "b"), TerminalRef("C1", "a"))
    g = g.add_junction((240.0, 280.0), "J_gnd")
    g = g.add_wire(TerminalRef("V1", "neg"), JunctionRef("J_gnd"))
    g = g.add_wire(TerminalRef("C1", "b"), JunctionRef("J_gnd"))
    g = g.add_wire(TerminalRef("GND1", "gnd"), JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _starter_inverting_amp() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("V_IN", "vin", "0", voltage=1.0), (80.0, 240.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("RIN", "vin", "vsum", resistance=1000.0), (200.0, 200.0)),
        PlacedComponentSpec(Resistor("RF", "vsum", "vout", resistance=1000.0), (340.0, 120.0)),
        PlacedComponentSpec(OpAmp("U1", "0", "vsum", "vout"), (340.0, 220.0)),
        PlacedComponentSpec(Resistor("RL", "vout", "0", resistance=10_000.0), (480.0, 280.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (260.0, 360.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V_IN", "pos"), TerminalRef("RIN", "a"))
    g = g.add_junction((280.0, 240.0), "J_sum")
    g = g.add_wire(TerminalRef("RIN", "b"), JunctionRef("J_sum"))
    g = g.add_wire(JunctionRef("J_sum"), TerminalRef("U1", "in_neg"))
    g = g.add_wire(JunctionRef("J_sum"), TerminalRef("RF", "a"))
    g = g.add_junction((420.0, 220.0), "J_out")
    g = g.add_wire(TerminalRef("U1", "out"), JunctionRef("J_out"))
    g = g.add_wire(TerminalRef("RF", "b"), JunctionRef("J_out"))
    g = g.add_wire(JunctionRef("J_out"), TerminalRef("RL", "a"))
    g = g.add_junction((260.0, 320.0), "J_gnd")
    for ref in (
        TerminalRef("V_IN", "neg"),
        TerminalRef("U1", "in_pos"),
        TerminalRef("RL", "b"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _starter_half_wave_rectifier() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(ACVoltageSource("V1", "vin", "0", amplitude=6.0, frequency=60.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Diode("D1", "vin", "vout"), (240.0, 140.0)),
        PlacedComponentSpec(Resistor("RL", "vout", "0", resistance=1000.0), (380.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (240.0, 320.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V1", "pos"), TerminalRef("D1", "anode"))
    g = g.add_wire(TerminalRef("D1", "cathode"), TerminalRef("RL", "a"))
    g = g.add_junction((240.0, 280.0), "J_gnd")
    for ref in (TerminalRef("V1", "neg"), TerminalRef("RL", "b"), TerminalRef("GND1", "gnd")):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _starter_5v_regulator() -> CircuitDocumentV2:
    return build_example_document("lm7805_regulator")


def _score(checks: list[tuple[bool, str]]) -> int:
    if not checks:
        return 0
    return int(round(100.0 * sum(1 for ok, _ in checks if ok) / len(checks)))


def _verify_voltage_divider(circuit: Circuit) -> LabCheckResult:
    checks: list[tuple[bool, str]] = []
    resistors = [c for c in circuit.flat_components() if isinstance(c, Resistor)]
    v_srcs = [c for c in circuit.flat_components() if isinstance(c, DCVoltageSource)]
    checks.append((len(resistors) >= 2, f"At least 2 resistors placed ({len(resistors)})"))
    checks.append((len(v_srcs) >= 1, "DC voltage source connected"))
    try:
        dc = MNASolver(circuit).solve_dc()
        # Look for midpoint divider node (~2.5 V when driven near 5 V)
        non_gnd = [abs(v) for n, v in dc.node_voltages.items() if n != "0"]
        has_2v5 = any(2.4 <= v <= 2.6 for v in non_gnd)
        checks.append((has_2v5, f"Divider output node near 2.50 V ± 0.1 V (found {[round(v, 3) for v in non_gnd]})"))
    except Exception as exc:
        checks.append((False, f"DC solve failed: {exc}"))
    passed = all(ok for ok, _ in checks)
    return LabCheckResult("lab_voltage_divider", passed, _score(checks), "Pass" if passed else "Adjust resistor ratio to divide 5 V to 2.5 V.", tuple(checks))


def _verify_safe_led(circuit: Circuit) -> LabCheckResult:
    checks: list[tuple[bool, str]] = []
    leds = [c for c in circuit.flat_components() if isinstance(c, LED)]
    resistors = [c for c in circuit.flat_components() if isinstance(c, Resistor)]
    checks.append((len(leds) >= 1, "LED present"))
    checks.append((len(resistors) >= 1, "Series current-limiting resistor present"))
    try:
        MNASolver(circuit).solve_dc()
        if leds:
            i_ma = float(leds[0].current) * 1000.0
            in_band = 10.0 <= i_ma <= 20.0
            checks.append((in_band, f"LED forward current I_LED = {i_ma:.2f} mA (target 10–20 mA)"))
    except Exception as exc:
        checks.append((False, f"DC solve failed: {exc}"))
    passed = all(ok for ok, _ in checks)
    return LabCheckResult("lab_safe_led", passed, _score(checks), "Pass" if passed else "Adjust resistor to bring LED current within 10–20 mA.", tuple(checks))


def _verify_rc_filter(circuit: Circuit) -> LabCheckResult:
    checks: list[tuple[bool, str]] = []
    resistors = [c for c in circuit.flat_components() if isinstance(c, Resistor)]
    caps = [c for c in circuit.flat_components() if isinstance(c, Capacitor)]
    checks.append((bool(resistors and caps), "Resistor and Capacitor present"))
    if resistors and caps:
        r_val = float(resistors[0].resistance)
        c_val = float(caps[0].capacitance)
        fc = 1.0 / (2.0 * math.pi * r_val * c_val) if r_val > 0 and c_val > 0 else 0.0
        checks.append((850.0 <= fc <= 1150.0, f"Cutoff frequency fc = {fc:.1f} Hz (target 850–1150 Hz)"))
        try:
            ac = run_ac_sweep(circuit, f_start=500.0, f_stop=2000.0, points_per_decade=10)
            vout_node = caps[0].nodes[0] if caps[0].nodes[0] != "0" else caps[0].nodes[1]
            mag_db = ac.node_db.get(vout_node)
            checks.append((mag_db is not None and len(mag_db) > 0 and float(mag_db[0]) > float(mag_db[-1]), "AC roll-off verified across frequency"))
        except Exception as exc:
            checks.append((False, f"AC verification failed: {exc}"))
    passed = all(ok for ok, _ in checks)
    return LabCheckResult("lab_rc_filter", passed, _score(checks), "Pass" if passed else "Tune R and C so 1/(2πRC) ≈ 1 kHz.", tuple(checks))


def _verify_inverting_amp(circuit: Circuit) -> LabCheckResult:
    checks: list[tuple[bool, str]] = []
    opamps = [c for c in circuit.flat_components() if isinstance(c, OpAmp)]
    v_srcs = [c for c in circuit.flat_components() if isinstance(c, DCVoltageSource)]
    checks.append((bool(opamps), "Op-Amp present"))
    try:
        dc = MNASolver(circuit).solve_dc()
        if opamps and v_srcs:
            vin = float(v_srcs[0].dc_voltage)
            vout = float(dc.node_voltages.get(opamps[0].node_out, 0.0))
            gain = vout / vin if abs(vin) > 1e-9 else 0.0
            checks.append((-2.15 <= gain <= -1.85, f"Closed-loop gain Vout/Vin = {gain:.3f} (target -2.0 ± 0.15)"))
    except Exception as exc:
        checks.append((False, f"DC solve failed: {exc}"))
    passed = all(ok for ok, _ in checks)
    return LabCheckResult("lab_inverting_amp", passed, _score(checks), "Pass" if passed else "Set Rf = 2·Rin for Gain = -2.", tuple(checks))


def _verify_half_wave_rectifier(circuit: Circuit) -> LabCheckResult:
    checks: list[tuple[bool, str]] = []
    diodes = [c for c in circuit.flat_components() if isinstance(c, Diode)]
    resistors = [c for c in circuit.flat_components() if isinstance(c, Resistor)]
    ac_srcs = [c for c in circuit.flat_components() if isinstance(c, ACVoltageSource)]
    checks.append((bool(diodes and resistors and ac_srcs), "AC Source, Diode, and Load Resistor present"))
    try:
        solver = MNASolver(circuit)
        load_node = next((n for n in resistors[0].nodes if n != "0"), "0") if resistors else "0"
        t_step = 1.0 / (60.0 * 40.0)
        v_samples: list[float] = []
        for k in range(40):
            res = solver.step_transient(t_step)
            v_samples.append(float(res.node_voltages.get(load_node, 0.0)))
        v_max = max(v_samples)
        v_min = min(v_samples)
        checks.append((v_max > 2.0 and v_min >= -0.2, f"Half-wave rectified load swing [{v_min:.2f}, {v_max:.2f}] V"))
    except Exception as exc:
        checks.append((False, f"Transient solve failed: {exc}"))
    passed = all(ok for ok, _ in checks)
    return LabCheckResult("lab_half_wave_rectifier", passed, _score(checks), "Pass" if passed else "Ensure Diode conducts positive half-cycles into the load.", tuple(checks))


def _verify_5v_regulator(circuit: Circuit) -> LabCheckResult:
    checks: list[tuple[bool, str]] = []
    spice_chips = [
        c for c in circuit.flat_components()
        if isinstance(c, CustomChip) and getattr(c.definition, "backend", "") == "spice_subckt"
    ]
    zeners = [c for c in circuit.flat_components() if isinstance(c, ZenerDiode)]
    checks.append((bool(spice_chips or zeners), "Regulator stage (LM7805_SPICE or Zener diode) present"))
    try:
        if spice_chips and is_ngspice_available():
            op = run_ngspice_op(circuit)
            out_node = spice_chips[0].nodes[2] if len(spice_chips[0].nodes) >= 3 else "vout"
            vout = float(op.node_voltages.get(out_node, 0.0))
            checks.append((4.75 <= vout <= 5.25, f"Regulated output Vout = {vout:.3f} V (target 4.75–5.25 V)"))
        else:
            dc = MNASolver(circuit).solve_dc()
            non_gnd = [v for n, v in dc.node_voltages.items() if n != "0"]
            has_5v = any(4.75 <= v <= 5.25 for v in non_gnd)
            checks.append((has_5v, f"Regulated rail near 5 V found in {[round(v, 3) for v in non_gnd]}"))
    except Exception as exc:
        checks.append((False, f"Regulator solve failed: {exc}"))
    passed = all(ok for ok, _ in checks)
    return LabCheckResult("lab_5v_regulator", passed, _score(checks), "Pass" if passed else "Verify regulator output sits cleanly between 4.75 V and 5.25 V.", tuple(checks))


GUIDED_LABS: tuple[GuidedLab, ...] = (
    GuidedLab(
        id="lab_voltage_divider",
        title="Lab 1: Voltage Divider (5V → 2.5V)",
        difficulty="Beginner",
        objective="Set R1 and R2 so a 5 V source divides evenly to 2.50 V ± 0.1 V.",
        steps=(
            "1. Inspect the starter 5 V source wired across R1 and R2.",
            "2. Change R2 (or R1) so both resistors have matching resistance.",
            "3. Click Check My Circuit to verify 2.50 V across R2.",
        ),
        hints=(
            "The divider ratio is Vout = Vin · R2 / (R1 + R2).",
            "Since Vin = 5 V and R1 = 1 kΩ, setting R2 = 1 kΩ yields 2.50 V.",
        ),
        starter_builder=_starter_voltage_divider,
        verifier=_verify_voltage_divider,
    ),
    GuidedLab(
        id="lab_safe_led",
        title="Lab 2: Safe LED Driver (10–20 mA)",
        difficulty="Beginner",
        objective="Size the series current-limiting resistor so the 2 V LED draws between 10 mA and 20 mA from 5 V.",
        steps=(
            "1. Compute remaining voltage across the resistor: Vs - Vf = 5 V - 2 V = 3 V.",
            "2. Use R = 3 V / 0.015 A = 200 Ω (or standard E24 220 Ω).",
            "3. Update R1 and click Check My Circuit.",
        ),
        hints=(
            "With R1 = 2.2 kΩ initially, current is only ~1.4 mA.",
            "Setting R1 between 150 Ω and 300 Ω hits the 10–20 mA safe band.",
        ),
        starter_builder=_starter_safe_led,
        verifier=_verify_safe_led,
    ),
    GuidedLab(
        id="lab_rc_filter",
        title="Lab 3: 1 kHz RC Low-Pass Filter",
        difficulty="Intermediate",
        objective="Choose C1 (with R1 = 1 kΩ) so cutoff frequency fc = 1/(2πRC) lands near 1 kHz (850–1150 Hz).",
        steps=(
            "1. Rearrange fc = 1 / (2π R C) to C = 1 / (2π · 1000 · 1000).",
            "2. Set C1 close to 159 nF (or E24 160 nF / 150 nF).",
            "3. Verify AC roll-off and cutoff frequency with Check My Circuit.",
        ),
        hints=(
            "10 nF puts cutoff way up at 15.9 kHz.",
            "Try C1 = 159n or 150n.",
        ),
        starter_builder=_starter_rc_filter,
        verifier=_verify_rc_filter,
    ),
    GuidedLab(
        id="lab_inverting_amp",
        title="Lab 4: Inverting Op-Amp (Gain = -2)",
        difficulty="Intermediate",
        objective="Set feedback resistor RF so closed-loop gain Vout/Vin equals -2.0 ± 0.15.",
        steps=(
            "1. Inspect RIN = 1 kΩ and V_IN = +1 V on the inverting terminal.",
            "2. Set RF so -RF / RIN = -2.0.",
            "3. Check My Circuit to verify Vout ≈ -2.0 V.",
        ),
        hints=(
            "Inverting gain formula is Av = -RF / RIN.",
            "Set RF = 2k (or 2000 Ω) when RIN = 1 kΩ.",
        ),
        starter_builder=_starter_inverting_amp,
        verifier=_verify_inverting_amp,
    ),
    GuidedLab(
        id="lab_half_wave_rectifier",
        title="Lab 5: Half-Wave Rectifier",
        difficulty="Beginner",
        objective="Verify half-wave AC rectification delivers only positive half-cycles (minus ~0.7 V drop) across the load.",
        steps=(
            "1. Check anode-to-cathode diode direction from AC source into load RL.",
            "2. Click Check My Circuit to run a full 60 Hz cycle transient verification.",
        ),
        hints=(
            "A forward diode passes positive swings (> +0.7 V) and blocks negative swings (0 V).",
        ),
        starter_builder=_starter_half_wave_rectifier,
        verifier=_verify_half_wave_rectifier,
    ),
    GuidedLab(
        id="lab_5v_regulator",
        title="Lab 6: 5V Regulated Output",
        difficulty="Intermediate",
        objective="Deliver a steady 4.75 V – 5.25 V rail from a 12 V input using LM7805_SPICE (or a 5.1 V Zener stage).",
        steps=(
            "1. Inspect VIN (12 V) feeding LM7805_SPICE pin IN, GND wired to 0 V, and RLOAD on OUT.",
            "2. Click Check My Circuit to verify regulated output voltage.",
        ),
        hints=(
            "LM7805 requires at least ~7 V input (2 V dropout headroom) to hold 5.0 V output.",
        ),
        starter_builder=_starter_5v_regulator,
        verifier=_verify_5v_regulator,
    ),
)

_LABS_BY_ID: dict[str, GuidedLab] = {lab.id: lab for lab in GUIDED_LABS}


def list_guided_labs() -> tuple[GuidedLab, ...]:
    """Return all 6 interactive guided labs."""
    return GUIDED_LABS


def get_guided_lab(lab_id: str) -> GuidedLab:
    if lab_id not in _LABS_BY_ID:
        raise KeyError(f"Unknown guided lab {lab_id!r}")
    return _LABS_BY_ID[lab_id]


def build_lab_starter(lab_id: str) -> CircuitDocumentV2:
    """Build the starter schematic for `lab_id`."""
    return get_guided_lab(lab_id).starter_builder()


def verify_lab_circuit(lab_id: str, circuit: Circuit) -> LabCheckResult:
    """Run the simulation-backed verifier for `lab_id` on `circuit`."""
    return get_guided_lab(lab_id).verifier(circuit)

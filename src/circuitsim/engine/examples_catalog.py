"""Qt-free catalog of 14 verified interactive example circuits for students and benchtop exploration."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable

from circuitsim.components import (
    ACVoltageSource,
    Buzzer,
    Capacitor,
    Counter4Bit,
    CustomChip,
    DCMotor,
    DCVoltageSource,
    Diode,
    Fuse,
    Ground,
    Inductor,
    LED,
    Lightbulb,
    NMOS,
    NPNBJT,
    OpAmp,
    Oscilloscope,
    Potentiometer,
    Resistor,
    SPDTRelay,
    SevenSegDisplay,
    Switch,
    WaveformType,
)
from circuitsim.io.chip_library import get_default_chip_library
from circuitsim.io.circ_serializer import PlacedComponentSpec
from circuitsim.wiring.model import JunctionRef, TerminalRef, WireGraph
from circuitsim.wiring.serializer import CircuitDocumentV2


@dataclass(frozen=True)
class ExampleCircuitEntry:
    """Descriptor and builder for one curated schematic example."""

    id: str
    title: str
    category: str
    difficulty: str
    description: str
    learning_goals: tuple[str, ...]
    builder: Callable[[], CircuitDocumentV2]


def _build_ohms_law_divider() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("V1", "vin", "0", voltage=10.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vin", "vout", resistance=1000.0), (260.0, 140.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R2", "vout", "0", resistance=1000.0), (260.0, 260.0), rotation_deg=90),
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


def _build_rc_lowpass_filter() -> CircuitDocumentV2:
    c_val = round(1.0 / (2.0 * math.pi * 1000.0 * 1000.0), 12)  # ~159.15 nF -> fc = 1 kHz
    placed = [
        PlacedComponentSpec(ACVoltageSource("V1", "vin", "0", amplitude=5.0, frequency=1000.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vin", "vout", resistance=1000.0), (240.0, 140.0)),
        PlacedComponentSpec(Capacitor("C1", "vout", "0", capacitance=c_val, esr=0.0), (360.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Oscilloscope("OSC1", "vin", "vout", None, "0"), (520.0, 200.0)),
        PlacedComponentSpec(Ground("GND1", "0"), (240.0, 340.0)),
    ]
    g = WireGraph()
    g = g.add_junction((180.0, 140.0), "J_vin")
    g = g.add_wire(TerminalRef("V1", "pos"), JunctionRef("J_vin"))
    g = g.add_wire(JunctionRef("J_vin"), TerminalRef("R1", "a"))
    g = g.add_wire(JunctionRef("J_vin"), TerminalRef("OSC1", "CH1"))
    g = g.add_junction((360.0, 140.0), "J_vout")
    g = g.add_wire(TerminalRef("R1", "b"), JunctionRef("J_vout"))
    g = g.add_wire(JunctionRef("J_vout"), TerminalRef("C1", "a"))
    g = g.add_wire(JunctionRef("J_vout"), TerminalRef("OSC1", "CH2"))
    g = g.add_junction((240.0, 300.0), "J_gnd")
    for ref in (
        TerminalRef("V1", "neg"),
        TerminalRef("C1", "b"),
        TerminalRef("OSC1", "GND"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_led_current_limiter() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("V1", "vcc", "0", voltage=5.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vcc", "va", resistance=220.0), (240.0, 140.0)),
        PlacedComponentSpec(LED("D1", "va", "0", forward_voltage=2.0, color_name="Red"), (360.0, 220.0), rotation_deg=90),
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


def _build_bridge_rectifier() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(ACVoltageSource("V1", "ac_p", "0", amplitude=12.0, frequency=60.0), (80.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Diode("D1", "ac_p", "dc_p"), (220.0, 140.0)),
        PlacedComponentSpec(Diode("D2", "0", "dc_p"), (220.0, 240.0)),
        PlacedComponentSpec(Resistor("R1", "dc_p", "0", resistance=1000.0), (380.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Capacitor("C1", "dc_p", "0", capacitance=100e-6, esr=0.0), (480.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (260.0, 340.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V1", "pos"), TerminalRef("D1", "anode"))
    g = g.add_junction((320.0, 140.0), "J_dc")
    g = g.add_wire(TerminalRef("D1", "cathode"), JunctionRef("J_dc"))
    g = g.add_wire(TerminalRef("D2", "cathode"), JunctionRef("J_dc"))
    g = g.add_wire(JunctionRef("J_dc"), TerminalRef("R1", "a"))
    g = g.add_wire(JunctionRef("J_dc"), TerminalRef("C1", "a"))
    g = g.add_junction((260.0, 300.0), "J_gnd")
    for ref in (
        TerminalRef("V1", "neg"),
        TerminalRef("D2", "anode"),
        TerminalRef("R1", "b"),
        TerminalRef("C1", "b"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_diode_clipper() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(ACVoltageSource("V1", "vin", "0", amplitude=5.0, frequency=1000.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vin", "vclip", resistance=1000.0), (240.0, 140.0)),
        PlacedComponentSpec(Diode("D1", "vclip", "0"), (360.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Diode("D2", "0", "vclip"), (460.0, 220.0), rotation_deg=270),
        PlacedComponentSpec(Ground("GND1", "0"), (260.0, 320.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V1", "pos"), TerminalRef("R1", "a"))
    g = g.add_junction((360.0, 140.0), "J_clip")
    g = g.add_wire(TerminalRef("R1", "b"), JunctionRef("J_clip"))
    g = g.add_wire(JunctionRef("J_clip"), TerminalRef("D1", "anode"))
    g = g.add_wire(JunctionRef("J_clip"), TerminalRef("D2", "cathode"))
    g = g.add_junction((260.0, 280.0), "J_gnd")
    for ref in (
        TerminalRef("V1", "neg"),
        TerminalRef("D1", "cathode"),
        TerminalRef("D2", "anode"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_npn_ce_amplifier() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("VCC", "vcc", "0", voltage=12.0), (80.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(ACVoltageSource("VIN", "vin", "0", amplitude=0.05, frequency=1000.0), (80.0, 360.0), rotation_deg=90),
        PlacedComponentSpec(Capacitor("C1", "vin", "vb", capacitance=10e-6, esr=0.0), (180.0, 260.0)),
        PlacedComponentSpec(Resistor("R1", "vcc", "vb", resistance=47_000.0), (260.0, 160.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R2", "vb", "0", resistance=10_000.0), (260.0, 340.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("RC", "vcc", "vc", resistance=3300.0), (420.0, 140.0), rotation_deg=90),
        PlacedComponentSpec(NPNBJT("Q1", "vb", "vc", "ve", beta_f=150.0), (380.0, 260.0)),
        PlacedComponentSpec(Resistor("RE", "ve", "0", resistance=1000.0), (420.0, 360.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (260.0, 440.0)),
    ]
    g = WireGraph()
    g = g.add_junction((260.0, 100.0), "J_vcc")
    g = g.add_wire(TerminalRef("VCC", "pos"), JunctionRef("J_vcc"))
    g = g.add_wire(JunctionRef("J_vcc"), TerminalRef("R1", "a"))
    g = g.add_wire(JunctionRef("J_vcc"), TerminalRef("RC", "a"))

    g = g.add_wire(TerminalRef("VIN", "pos"), TerminalRef("C1", "a"))
    g = g.add_junction((260.0, 260.0), "J_base")
    g = g.add_wire(TerminalRef("C1", "b"), JunctionRef("J_base"))
    g = g.add_wire(TerminalRef("R1", "b"), JunctionRef("J_base"))
    g = g.add_wire(TerminalRef("R2", "a"), JunctionRef("J_base"))
    g = g.add_wire(JunctionRef("J_base"), TerminalRef("Q1", "B"))

    g = g.add_wire(TerminalRef("RC", "b"), TerminalRef("Q1", "C"))
    g = g.add_wire(TerminalRef("Q1", "E"), TerminalRef("RE", "a"))

    g = g.add_junction((260.0, 420.0), "J_gnd")
    for ref in (
        TerminalRef("VCC", "neg"),
        TerminalRef("VIN", "neg"),
        TerminalRef("R2", "b"),
        TerminalRef("RE", "b"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_opamp_inverting_amp() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("V_IN", "vin", "0", voltage=2.0), (80.0, 240.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("RIN", "vin", "vsum", resistance=1000.0), (200.0, 200.0)),
        PlacedComponentSpec(Resistor("RF", "vsum", "vout", resistance=2000.0), (340.0, 120.0)),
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


def _build_opamp_schmitt_trigger() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(ACVoltageSource("V_IN", "vin", "0", amplitude=5.0, frequency=100.0), (80.0, 240.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vp", "0", resistance=10_000.0), (220.0, 300.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("RF", "vp", "vout", resistance=22_000.0), (340.0, 120.0)),
        PlacedComponentSpec(OpAmp("U1", "vp", "vin", "vout", v_rail_pos=12.0, v_rail_neg=-12.0), (340.0, 220.0)),
        PlacedComponentSpec(Resistor("RL", "vout", "0", resistance=10_000.0), (480.0, 280.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (260.0, 380.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V_IN", "pos"), TerminalRef("U1", "in_neg"))
    g = g.add_junction((260.0, 200.0), "J_vp")
    g = g.add_wire(TerminalRef("U1", "in_pos"), JunctionRef("J_vp"))
    g = g.add_wire(TerminalRef("R1", "a"), JunctionRef("J_vp"))
    g = g.add_wire(TerminalRef("RF", "a"), JunctionRef("J_vp"))

    g = g.add_junction((420.0, 220.0), "J_out")
    g = g.add_wire(TerminalRef("U1", "out"), JunctionRef("J_out"))
    g = g.add_wire(TerminalRef("RF", "b"), JunctionRef("J_out"))
    g = g.add_wire(JunctionRef("J_out"), TerminalRef("RL", "a"))

    g = g.add_junction((260.0, 360.0), "J_gnd")
    for ref in (
        TerminalRef("V_IN", "neg"),
        TerminalRef("R1", "b"),
        TerminalRef("RL", "b"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_rlc_series_resonant() -> CircuitDocumentV2:
    # f0 ~ 1 / (2*pi*sqrt(10mH * 2.533uF)) ~= 1.00 kHz
    placed = [
        PlacedComponentSpec(ACVoltageSource("V1", "vin", "0", amplitude=5.0, frequency=1000.0), (100.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("R1", "vin", "n1", resistance=10.0), (220.0, 140.0)),
        PlacedComponentSpec(Inductor("L1", "n1", "n2", inductance=10e-3, dcr=0.0), (360.0, 140.0)),
        PlacedComponentSpec(Capacitor("C1", "n2", "0", capacitance=2.533e-6, esr=0.0), (460.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (280.0, 320.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V1", "pos"), TerminalRef("R1", "a"))
    g = g.add_wire(TerminalRef("R1", "b"), TerminalRef("L1", "a"))
    g = g.add_wire(TerminalRef("L1", "b"), TerminalRef("C1", "a"))
    g = g.add_junction((280.0, 280.0), "J_gnd")
    for ref in (
        TerminalRef("V1", "neg"),
        TerminalRef("C1", "b"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_lm7805_regulator() -> CircuitDocumentV2:
    lib = get_default_chip_library()
    defn = lib.get_chip("lm7805_spice_3pin")
    if defn is None:
        raise ValueError("Bundled chip lm7805_spice_3pin not found")
    placed = [
        PlacedComponentSpec(DCVoltageSource("VIN", "vin", "0", voltage=12.0), (80.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(Capacitor("CIN", "vin", "0", capacitance=10e-6, esr=0.0), (180.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(CustomChip("U1", defn, nodes=("vin", "0", "vout")), (320.0, 160.0)),
        PlacedComponentSpec(Capacitor("COUT", "vout", "0", capacitance=1e-6, esr=0.0), (460.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Resistor("RLOAD", "vout", "0", resistance=100.0), (560.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (320.0, 340.0)),
    ]
    g = WireGraph()
    g = g.add_junction((180.0, 140.0), "J_vin")
    g = g.add_wire(TerminalRef("VIN", "pos"), JunctionRef("J_vin"))
    g = g.add_wire(TerminalRef("CIN", "a"), JunctionRef("J_vin"))
    g = g.add_wire(JunctionRef("J_vin"), TerminalRef("U1", "1"))

    g = g.add_junction((460.0, 160.0), "J_vout")
    g = g.add_wire(TerminalRef("U1", "3"), JunctionRef("J_vout"))
    g = g.add_wire(TerminalRef("COUT", "a"), JunctionRef("J_vout"))
    g = g.add_wire(TerminalRef("RLOAD", "a"), JunctionRef("J_vout"))

    g = g.add_junction((320.0, 300.0), "J_gnd")
    for ref in (
        TerminalRef("VIN", "neg"),
        TerminalRef("CIN", "b"),
        TerminalRef("U1", "2"),
        TerminalRef("COUT", "b"),
        TerminalRef("RLOAD", "b"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_lm358_zero_crossing() -> CircuitDocumentV2:
    lib = get_default_chip_library()
    defn = lib.get_chip("lm358_spice_5pin")
    if defn is None:
        raise ValueError("Bundled chip lm358_spice_5pin not found")
    placed = [
        PlacedComponentSpec(ACVoltageSource("VAC1", "vin", "0", amplitude=10.0, frequency=1000.0), (80.0, 200.0), rotation_deg=90),
        PlacedComponentSpec(DCVoltageSource("VCC", "vcc", "0", voltage=12.0), (200.0, 100.0), rotation_deg=90),
        PlacedComponentSpec(DCVoltageSource("VEE", "0", "vee", voltage=12.0), (200.0, 340.0), rotation_deg=90),
        PlacedComponentSpec(CustomChip("U1", defn, nodes=("vin", "0", "vcc", "vee", "vout")), (360.0, 220.0)),
        PlacedComponentSpec(Resistor("RL", "vout", "0", resistance=1000.0), (540.0, 240.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (280.0, 420.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("VAC1", "pos"), TerminalRef("U1", "1"))
    g = g.add_wire(TerminalRef("VCC", "pos"), TerminalRef("U1", "3"))
    g = g.add_wire(TerminalRef("VEE", "neg"), TerminalRef("U1", "4"))
    g = g.add_wire(TerminalRef("U1", "5"), TerminalRef("RL", "a"))

    g = g.add_junction((280.0, 380.0), "J_gnd")
    for ref in (
        TerminalRef("VAC1", "neg"),
        TerminalRef("VCC", "neg"),
        TerminalRef("VEE", "pos"),
        TerminalRef("U1", "2"),
        TerminalRef("RL", "b"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_binary_counter_4bit() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(
            ACVoltageSource(
                "V_CLK",
                "clk",
                "0",
                amplitude=2.5,
                frequency=1000.0,
                dc_offset=2.5,
                waveform=WaveformType.SQUARE,
            ),
            (80.0, 180.0),
            rotation_deg=90,
        ),
        PlacedComponentSpec(DCVoltageSource("V_RST", "rst", "0", voltage=0.0), (80.0, 300.0), rotation_deg=90),
        PlacedComponentSpec(Counter4Bit("U1", "clk", "rst", "q0", "q1", "q2", "q3"), (260.0, 220.0)),
        PlacedComponentSpec(SevenSegDisplay("DS1", "q0", "q1", "q2", "q3"), (460.0, 220.0)),
        PlacedComponentSpec(Ground("GND1", "0"), (140.0, 380.0)),
    ]
    g = WireGraph()
    g = g.add_wire(TerminalRef("V_CLK", "pos"), TerminalRef("U1", "CLK"))
    g = g.add_wire(TerminalRef("V_RST", "pos"), TerminalRef("U1", "RST"))
    g = g.add_wire(TerminalRef("U1", "Q0"), TerminalRef("DS1", "D0"))
    g = g.add_wire(TerminalRef("U1", "Q1"), TerminalRef("DS1", "D1"))
    g = g.add_wire(TerminalRef("U1", "Q2"), TerminalRef("DS1", "D2"))
    g = g.add_wire(TerminalRef("U1", "Q3"), TerminalRef("DS1", "D3"))
    g = g.add_junction((140.0, 340.0), "J_gnd")
    for ref in (
        TerminalRef("V_CLK", "neg"),
        TerminalRef("V_RST", "neg"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"))
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_traffic_light_relay_demo() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("V1", "vcc", "0", voltage=12.0), (80.0, 220.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (80.0, 360.0)),
        PlacedComponentSpec(Switch("SW1", "vcc", "coil_hi", closed=True), (180.0, 100.0)),
        PlacedComponentSpec(
            SPDTRelay("K1", "coil_hi", "0", "vcc", "no_bus", "nc_bus", pull_in_voltage_v=5.0, drop_out_voltage_v=2.5),
            (320.0, 180.0),
        ),
        PlacedComponentSpec(Resistor("R1", "no_bus", "g_a", resistance=820.0), (500.0, 100.0)),
        PlacedComponentSpec(LED("D1", "g_a", "0", color_name="Green"), (620.0, 100.0)),
        PlacedComponentSpec(Resistor("R2", "no_bus", "y_a", resistance=820.0), (500.0, 160.0)),
        PlacedComponentSpec(LED("D2", "y_a", "0", color_name="Amber"), (620.0, 160.0)),
        PlacedComponentSpec(Buzzer("BZ1", "no_bus", "0", threshold_voltage=3.0, rated_voltage=12.0, r_load=200.0), (560.0, 220.0)),
        PlacedComponentSpec(Resistor("R3", "nc_bus", "r_a", resistance=820.0), (500.0, 280.0)),
        PlacedComponentSpec(LED("D3", "r_a", "0", color_name="Red"), (620.0, 280.0)),
    ]
    g = WireGraph()
    g = g.add_junction((80.0, 120.0), "J_vcc")
    g = g.add_junction((80.0, 320.0), "J_gnd")
    g = g.add_junction((440.0, 140.0), "J_no")
    g = g.add_junction((700.0, 320.0), "J_gnd_r")
    g = g.add_wire(TerminalRef("V1", "pos"), JunctionRef("J_vcc"), color="red")
    g = g.add_wire(JunctionRef("J_vcc"), TerminalRef("SW1", "a"), color="red")
    g = g.add_wire(JunctionRef("J_vcc"), TerminalRef("K1", "com"), color="red")
    g = g.add_wire(TerminalRef("SW1", "b"), TerminalRef("K1", "coil_pos"), color="orange")
    g = g.add_wire(TerminalRef("K1", "no"), JunctionRef("J_no"), color="green")
    g = g.add_wire(JunctionRef("J_no"), TerminalRef("R1", "a"), color="green")
    g = g.add_wire(TerminalRef("R1", "b"), TerminalRef("D1", "anode"), color="green")
    g = g.add_wire(JunctionRef("J_no"), TerminalRef("R2", "a"), color="yellow")
    g = g.add_wire(TerminalRef("R2", "b"), TerminalRef("D2", "anode"), color="yellow")
    g = g.add_wire(JunctionRef("J_no"), TerminalRef("BZ1", "pos"), color="blue")
    g = g.add_wire(TerminalRef("K1", "nc"), TerminalRef("R3", "a"), color="purple")
    g = g.add_wire(TerminalRef("R3", "b"), TerminalRef("D3", "anode"), color="red")
    for ref in (
        TerminalRef("D1", "cathode"),
        TerminalRef("D2", "cathode"),
        TerminalRef("BZ1", "neg"),
        TerminalRef("D3", "cathode"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd_r"), color="black")
    g = g.add_wire(JunctionRef("J_gnd_r"), JunctionRef("J_gnd"), color="black")
    for ref in (
        TerminalRef("V1", "neg"),
        TerminalRef("K1", "coil_neg"),
        TerminalRef("GND1", "gnd"),
    ):
        g = g.add_wire(ref, JunctionRef("J_gnd"), color="black")
    return CircuitDocumentV2(placed=placed, graph=g)


def _build_dc_motor_speed_controller() -> CircuitDocumentV2:
    placed = [
        PlacedComponentSpec(DCVoltageSource("V1", "vcc", "0", voltage=12.0), (80.0, 240.0), rotation_deg=90),
        PlacedComponentSpec(Ground("GND1", "0"), (80.0, 380.0)),
        PlacedComponentSpec(Fuse("F1", "vcc", "bus", rating_amps=2.0), (160.0, 100.0)),
        PlacedComponentSpec(Potentiometer("POT1", "bus", "gate", "0", resistance=10_000.0, alpha=0.65), (240.0, 220.0)),
        PlacedComponentSpec(DCMotor("M1", "bus", "drain", r_armature=24.0, l_armature=2e-3, rated_voltage=12.0, rated_rpm=3000.0), (420.0, 100.0)),
        PlacedComponentSpec(Lightbulb("B1", "bus", "drain", rated_voltage=12.0, rated_power=2.4), (420.0, 160.0)),
        PlacedComponentSpec(Diode("D1", "drain", "bus", model_name="1N4007"), (420.0, 220.0)),
        PlacedComponentSpec(NMOS("Q1", "gate", "drain", "0", model_name="IRLZ44N", v_th=1.6, k_p=20.0, max_power_w=10.0), (420.0, 300.0)),
    ]
    g = WireGraph()
    g = g.add_junction((240.0, 100.0), "J_bus")
    g = g.add_junction((340.0, 100.0), "J_hi")
    g = g.add_junction((500.0, 160.0), "J_drain")
    g = g.add_junction((300.0, 340.0), "J_gnd_r")
    g = g.add_junction((80.0, 340.0), "J_gnd")
    g = g.add_wire(TerminalRef("V1", "pos"), TerminalRef("F1", "a"), color="red")
    g = g.add_wire(TerminalRef("F1", "b"), JunctionRef("J_bus"), color="red")
    g = g.add_wire(JunctionRef("J_bus"), TerminalRef("POT1", "a"), color="red")
    g = g.add_wire(JunctionRef("J_bus"), JunctionRef("J_hi"), color="red")
    g = g.add_wire(JunctionRef("J_hi"), TerminalRef("M1", "pos"), color="red")
    g = g.add_wire(JunctionRef("J_hi"), TerminalRef("B1", "a"), color="orange")
    g = g.add_wire(JunctionRef("J_hi"), TerminalRef("D1", "cathode"), color="red")
    g = g.add_wire(TerminalRef("POT1", "w"), TerminalRef("Q1", "G"), color="yellow")
    g = g.add_wire(TerminalRef("M1", "neg"), JunctionRef("J_drain"), color="blue")
    g = g.add_wire(TerminalRef("B1", "b"), JunctionRef("J_drain"), color="blue")
    g = g.add_wire(TerminalRef("D1", "anode"), JunctionRef("J_drain"), color="purple")
    g = g.add_wire(JunctionRef("J_drain"), TerminalRef("Q1", "D"), color="blue")
    g = g.add_wire(TerminalRef("POT1", "b"), JunctionRef("J_gnd_r"), color="black")
    g = g.add_wire(TerminalRef("Q1", "S"), JunctionRef("J_gnd_r"), color="black")
    g = g.add_wire(JunctionRef("J_gnd_r"), JunctionRef("J_gnd"), color="black")
    g = g.add_wire(TerminalRef("V1", "neg"), JunctionRef("J_gnd"), color="black")
    g = g.add_wire(TerminalRef("GND1", "gnd"), JunctionRef("J_gnd"), color="black")
    return CircuitDocumentV2(placed=placed, graph=g)


EXAMPLES_CATALOG: tuple[ExampleCircuitEntry, ...] = (
    ExampleCircuitEntry(
        id="ohms_law_divider",
        title="Ohm's Law & Voltage Divider",
        category="DC Basics",
        difficulty="Beginner",
        description="Two equal 1 kΩ resistors divide a 10 V source cleanly in half to 5.0 V.",
        learning_goals=("Apply V = I·R and Vout = Vin·R2/(R1+R2)", "Inspect live node voltages"),
        builder=_build_ohms_law_divider,
    ),
    ExampleCircuitEntry(
        id="rc_lowpass_filter",
        title="RC Low-Pass Filter (with DSO)",
        category="Filters & AC",
        difficulty="Beginner",
        description="1 kΩ + 159.15 nF RC network with fc = 1 kHz monitored on CH1 & CH2 of the DSO-1062D.",
        learning_goals=("Understand fc = 1 / (2πRC)", "Compare input vs attenuated phase-shifted output"),
        builder=_build_rc_lowpass_filter,
    ),
    ExampleCircuitEntry(
        id="led_current_limiter",
        title="LED Current-Limiting Circuit",
        category="DC Basics",
        difficulty="Beginner",
        description="5 V supply driving a Red LED safely at ~13.6 mA through a 220 Ω resistor.",
        learning_goals=("Size R = (Vs - Vf) / I_LED", "Avoid exceeding LED max current rating"),
        builder=_build_led_current_limiter,
    ),
    ExampleCircuitEntry(
        id="bridge_rectifier",
        title="Full-Wave Bridge Rectifier & Filter",
        category="Diodes & Power",
        difficulty="Intermediate",
        description="AC-to-DC rectifier charging a 100 µF reservoir capacitor across a 1 kΩ load.",
        learning_goals=("Observe AC rectification and capacitor ripple smoothing"),
        builder=_build_bridge_rectifier,
    ),
    ExampleCircuitEntry(
        id="diode_clipper",
        title="Symmetric Diode Clipper",
        category="Diodes & Power",
        difficulty="Beginner",
        description="Anti-parallel 1N4148 diodes clip a ±5 V sine wave symmetrically at ±0.7 V.",
        learning_goals=("Understand Shockley forward conduction clamping"),
        builder=_build_diode_clipper,
    ),
    ExampleCircuitEntry(
        id="npn_ce_amplifier",
        title="NPN Common-Emitter Amplifier",
        category="Transistors",
        difficulty="Intermediate",
        description="Voltage-divider biased NPN amplifier with AC coupling and emitter degeneration.",
        learning_goals=("Verify V_BE ≈ 0.7 V active bias", "Observe inverted voltage gain"),
        builder=_build_npn_ce_amplifier,
    ),
    ExampleCircuitEntry(
        id="opamp_inverting_amp",
        title="Op-Amp Inverting Amplifier",
        category="Op-Amps",
        difficulty="Beginner",
        description="Closed-loop inverting op-amp stage (Rf=2 kΩ, Rin=1 kΩ) delivering Av = -2.",
        learning_goals=("Apply virtual-ground concept V- ≈ V+", "Compute Av = -Rf / Rin"),
        builder=_build_opamp_inverting_amp,
    ),
    ExampleCircuitEntry(
        id="opamp_schmitt_trigger",
        title="Op-Amp Schmitt Trigger (Sine-to-Square)",
        category="Op-Amps",
        difficulty="Intermediate",
        description="Positive-feedback op-amp hysteresis comparator converting a sine wave into crisp ±12 V square pulses.",
        learning_goals=("Calculate upper and lower hysteresis thresholds"),
        builder=_build_opamp_schmitt_trigger,
    ),
    ExampleCircuitEntry(
        id="rlc_series_resonant",
        title="RLC Series Resonant Circuit",
        category="Filters & AC",
        difficulty="Intermediate",
        description="10 mH + 2.533 µF tank resonating near f0 = 1 kHz where reactances cancel cleanly.",
        learning_goals=("Find f0 = 1 / (2π√LC)", "Check AC sweep & impedance resonance peak"),
        builder=_build_rlc_series_resonant,
    ),
    ExampleCircuitEntry(
        id="lm7805_regulator",
        title="LM7805_SPICE 5V Linear Regulator",
        category="SPICE Macromodels",
        difficulty="Intermediate",
        description="Real SPICE .SUBCKT macromodel regulating 12 V DC down to a rock-solid 5.0 V output.",
        learning_goals=("Explore hierarchical SPICE subcircuit simulation with ngspice"),
        builder=_build_lm7805_regulator,
    ),
    ExampleCircuitEntry(
        id="lm358_zero_crossing",
        title="LM358_SPICE Zero-Crossing Comparator",
        category="SPICE Macromodels",
        difficulty="Intermediate",
        description="Dual-supply (±12 V) LM358_SPICE macromodel converting a 10 V sine wave into rail-to-rail square waves.",
        learning_goals=("Observe real op-amp output swing limits and slew behavior"),
        builder=_build_lm358_zero_crossing,
    ),
    ExampleCircuitEntry(
        id="binary_counter_4bit",
        title="4-Bit Binary Counter & Hex Display",
        category="Digital Logic",
        difficulty="Beginner",
        description="1 kHz square clock incrementing a 4-bit binary counter directly driving a 7-segment display.",
        learning_goals=("Observe synchronous binary counting 0..F in hex"),
        builder=_build_binary_counter_4bit,
    ),
    ExampleCircuitEntry(
        id="traffic_light_relay_demo",
        title="Traffic Light & Relay Control",
        category="Living Loads & Control",
        difficulty="Beginner",
        description="Click the switch during live simulation to toggle an SPDT relay between Green/Amber + pedestrian Buzzer chime and Red stop lamp with color-coded wiring.",
        learning_goals=("Observe energized SPDT relay switching and multi-color LED loading", "Trace positive, signal, and ground paths by wire color"),
        builder=_build_traffic_light_relay_demo,
    ),
    ExampleCircuitEntry(
        id="dc_motor_speed_controller",
        title="DC Motor Speed Controller (IRLZ44N)",
        category="Living Loads & Control",
        difficulty="Intermediate",
        description="12 V fuse-protected low-side IRLZ44N MOSFET driver with potentiometer gate bias, flyback diode, status lamp, and live spinning DC motor.",
        learning_goals=("Vary motor RPM and lamp brightness smoothly via potentiometer wiper bias", "See inductive flyback protection and fuse ratings in action"),
        builder=_build_dc_motor_speed_controller,
    ),
)


_EXAMPLES_BY_ID: dict[str, ExampleCircuitEntry] = {e.id: e for e in EXAMPLES_CATALOG}


def list_examples(category: str | None = None) -> tuple[ExampleCircuitEntry, ...]:
    """Return curated example entries, optionally filtered by category."""
    if not category or category.strip().lower() == "all":
        return EXAMPLES_CATALOG
    cat_low = category.strip().lower()
    return tuple(e for e in EXAMPLES_CATALOG if e.category.lower() == cat_low)


def get_example_entry(example_id: str) -> ExampleCircuitEntry:
    """Return `ExampleCircuitEntry` matching `example_id`."""
    if example_id not in _EXAMPLES_BY_ID:
        raise KeyError(f"Unknown example circuit {example_id!r}")
    return _EXAMPLES_BY_ID[example_id]


def build_example_document(example_id: str) -> CircuitDocumentV2:
    """Construct a fresh `CircuitDocumentV2` for `example_id`."""
    return get_example_entry(example_id).builder()

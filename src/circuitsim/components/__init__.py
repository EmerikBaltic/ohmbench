"""Component physics models for CircuitSim (no Qt dependencies)."""

from circuitsim.components.base import Component, ComponentParameter
from circuitsim.components.bjt import BJTBase, NPNBJT, PNPBJT
from circuitsim.components.buzzer import Buzzer
from circuitsim.components.capacitor import Capacitor
from circuitsim.components.center_tap_transformer import CenterTapTransformer
from circuitsim.components.chip_pin import ChipPin
from circuitsim.components.comparator import Comparator
from circuitsim.components.custom_chip import (
    ChipPinSpec,
    CustomChip,
    CustomChipDefinition,
    compute_chip_edit_pin_positions,
)
from circuitsim.components.custom_macro import (
    CustomMacroBlock,
    SubcircuitMacroDef,
    package_subcircuit_macro,
)
from circuitsim.components.dc_motor import DCMotor
from circuitsim.components.diode import Diode, ZenerDiode
from circuitsim.components.factory import (
    KNOWN_COMPONENT_TYPES,
    create_default_component_model,
)
from circuitsim.components.function_generator import FunctionGenerator
from circuitsim.components.ground import Ground
from circuitsim.components.inductor import Inductor
from circuitsim.components.led import LED, LED_COLOUR_PRESETS
from circuitsim.components.lightbulb import Lightbulb

Lamp = Lightbulb
from circuitsim.components.logic_gate import (
    GATE_COMPONENT_TYPES,
    GATE_OPERATIONS,
    LOGIC_FAMILY_PRESETS,
    LogicGate,
    evaluate_gate_boolean,
    normalize_logic_family,
)
from circuitsim.components.logic_probe import LOGIC_PROBE_FAMILIES, LogicProbe
from circuitsim.components.mcu import MCUBlock
from circuitsim.components.meters import Ammeter, MeterMode, Voltmeter
from circuitsim.components.mosfet import MOSFETBase, NMOS, PMOS
from circuitsim.components.ne555 import NE555
from circuitsim.components.net_label import NET_LABEL_PRESETS, NetLabel
from circuitsim.components.opamp import OpAmp
from circuitsim.components.oscilloscope import Oscilloscope
from circuitsim.components.potentiometer import Potentiometer
from circuitsim.components.power import Fuse, SPDTRelay, Transformer
from circuitsim.components.push_button import PushButton
from circuitsim.components.resistor import Resistor
from circuitsim.components.rlc_meter import RLCMeter
from circuitsim.components.sequential import (
    Counter4Bit,
    DFlipFlop,
    DigitalSequentialBlock,
    JKFlipFlop,
    SevenSegDisplay,
)
from circuitsim.components.sources import (
    ACVoltageSource,
    DCCurrentSource,
    DCVoltageSource,
    WavVoltageSource,
    WaveformType,
)
from circuitsim.components.spdt_switch import SPDTSwitch
from circuitsim.components.switch import Switch

__all__ = [
    "ACVoltageSource",
    "Ammeter",
    "BJTBase",
    "Buzzer",
    "Capacitor",
    "CenterTapTransformer",
    "ChipPin",
    "ChipPinSpec",
    "Comparator",
    "Component",
    "ComponentParameter",
    "Counter4Bit",
    "CustomChip",
    "CustomChipDefinition",
    "CustomMacroBlock",
    "compute_chip_edit_pin_positions",
    "DCCurrentSource",
    "DCMotor",
    "DCVoltageSource",
    "DFlipFlop",
    "DigitalSequentialBlock",
    "Diode",
    "FunctionGenerator",
    "Fuse",
    "GATE_COMPONENT_TYPES",
    "GATE_OPERATIONS",
    "Ground",
    "Inductor",
    "JKFlipFlop",
    "KNOWN_COMPONENT_TYPES",
    "LED",
    "LED_COLOUR_PRESETS",
    "LOGIC_FAMILY_PRESETS",
    "LOGIC_PROBE_FAMILIES",
    "Lamp",
    "Lightbulb",
    "LogicGate",
    "LogicProbe",
    "MCUBlock",
    "MOSFETBase",
    "MeterMode",
    "NE555",
    "NET_LABEL_PRESETS",
    "NMOS",
    "NPNBJT",
    "NetLabel",
    "OpAmp",
    "Oscilloscope",
    "PMOS",
    "PNPBJT",
    "Potentiometer",
    "PushButton",
    "RLCMeter",
    "Resistor",
    "SPDTRelay",
    "SPDTSwitch",
    "SevenSegDisplay",
    "SubcircuitMacroDef",
    "Switch",
    "Transformer",
    "Voltmeter",
    "WavVoltageSource",
    "WaveformType",
    "ZenerDiode",
    "create_default_component_model",
    "evaluate_gate_boolean",
    "normalize_logic_family",
    "package_subcircuit_macro",
]

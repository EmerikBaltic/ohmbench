"""Built-in real-world 'Jellybean' electronic component preset library (no Qt)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from circuitsim.components.led import LED_COLOUR_PRESETS


@dataclass(frozen=True)
class PartPreset:
    """Real-world datasheet preset for a built-in semiconductor or active component."""

    component_type: str
    part_number: str
    description: str
    parameters: dict[str, float]
    extra_attrs: dict[str, Any] = field(default_factory=dict)


JELLYBEAN_PRESETS: tuple[PartPreset, ...] = (
    # Diodes
    PartPreset(
        component_type="diode",
        part_number="1N4148",
        description="Fast small-signal switching diode (100 V, 200 mA)",
        parameters={
            "is_sat": 2.52e-9,
            "n": 1.752,
            "rs": 0.568,
            "bv": 100.0,
            "max_current": 0.2,
            "max_power": 0.5,
        },
    ),
    PartPreset(
        component_type="diode",
        part_number="1N4007",
        description="General-purpose silicon rectifier (1000 V, 1 A)",
        parameters={
            "is_sat": 7.02e-9,
            "n": 1.77,
            "rs": 0.042,
            "bv": 1000.0,
            "max_current": 1.0,
            "max_power": 3.0,
        },
    ),
    PartPreset(
        component_type="diode",
        part_number="1N5819",
        description="Low-Vf Schottky barrier rectifier (40 V, 1 A)",
        parameters={
            "is_sat": 3.17e-5,
            "n": 1.22,
            "rs": 0.036,
            "bv": 40.0,
            "max_current": 1.0,
            "max_power": 1.25,
        },
    ),
    # Zener Diodes
    PartPreset(
        component_type="zener_diode",
        part_number="1N4728A (3.3V)",
        description="3.3 V / 1 W Zener voltage reference diode",
        parameters={
            "v_z": 3.3,
            "i_s": 1e-12,
            "n": 1.2,
            "r_s": 10.0,
            "max_power_w": 1.0,
        },
        extra_attrs={"model_name": "1N4728A"},
    ),
    PartPreset(
        component_type="zener_diode",
        part_number="1N4733A (5.1V)",
        description="5.1 V / 1 W Zener voltage reference diode",
        parameters={
            "v_z": 5.1,
            "i_s": 1e-12,
            "n": 1.2,
            "r_s": 7.0,
            "max_power_w": 1.0,
        },
        extra_attrs={"model_name": "1N4733A"},
    ),
    PartPreset(
        component_type="zener_diode",
        part_number="1N4739A (9.1V)",
        description="9.1 V / 1 W Zener voltage reference diode",
        parameters={
            "v_z": 9.1,
            "i_s": 1e-12,
            "n": 1.2,
            "r_s": 5.0,
            "max_power_w": 1.0,
        },
        extra_attrs={"model_name": "1N4739A"},
    ),
    PartPreset(
        component_type="zener_diode",
        part_number="1N4742A (12V)",
        description="12 V / 1 W Zener voltage reference diode",
        parameters={
            "v_z": 12.0,
            "i_s": 1e-12,
            "n": 1.2,
            "r_s": 9.0,
            "max_power_w": 1.0,
        },
        extra_attrs={"model_name": "1N4742A"},
    ),
    # LEDs
    PartPreset(
        component_type="led",
        part_number="Red (1.8V)",
        description="Standard 5 mm Red indicator LED (Vf ≈ 1.8 V @ 20 mA)",
        parameters={
            "forward_voltage": 1.8,
            "rated_current": 0.02,
            "max_current": 0.03,
        },
        extra_attrs={
            "color_name": "Red",
            "color": str(LED_COLOUR_PRESETS["Red"]["hex"]),
            "model_name": "Red (1.8V)",
        },
    ),
    PartPreset(
        component_type="led",
        part_number="Green (2.1V)",
        description="Standard 5 mm Green indicator LED (Vf ≈ 2.1 V @ 20 mA)",
        parameters={
            "forward_voltage": 2.1,
            "rated_current": 0.02,
            "max_current": 0.03,
        },
        extra_attrs={
            "color_name": "Green",
            "color": str(LED_COLOUR_PRESETS["Green"]["hex"]),
            "model_name": "Green (2.1V)",
        },
    ),
    PartPreset(
        component_type="led",
        part_number="Blue (3.2V)",
        description="High-brightness InGaN Blue LED (Vf ≈ 3.2 V @ 20 mA)",
        parameters={
            "forward_voltage": 3.2,
            "rated_current": 0.02,
            "max_current": 0.03,
        },
        extra_attrs={
            "color_name": "Blue",
            "color": str(LED_COLOUR_PRESETS["Blue"]["hex"]),
            "model_name": "Blue (3.2V)",
        },
    ),
    PartPreset(
        component_type="led",
        part_number="White (3.2V)",
        description="Phosphor-converted White LED (Vf ≈ 3.2 V @ 20 mA)",
        parameters={
            "forward_voltage": 3.2,
            "rated_current": 0.02,
            "max_current": 0.03,
        },
        extra_attrs={
            "color_name": "White",
            "color": str(LED_COLOUR_PRESETS["White"]["hex"]),
            "model_name": "White (3.2V)",
        },
    ),
    PartPreset(
        component_type="led",
        part_number="IR (1.2V)",
        description="940 nm Infrared emitter LED (Vf ≈ 1.2 V @ 50 mA)",
        parameters={
            "forward_voltage": 1.2,
            "rated_current": 0.05,
            "max_current": 0.1,
        },
        extra_attrs={
            "color_name": "Custom",
            "color": "#9F1239",
            "model_name": "IR (1.2V)",
        },
    ),
    # NPN BJTs
    PartPreset(
        component_type="npn_bjt",
        part_number="2N3904",
        description="General-purpose small-signal NPN (40 V, 200 mA, β≈150)",
        parameters={
            "beta_f": 150.0,
            "beta_r": 4.0,
            "i_s": 6.734e-15,
            "v_af": 74.03,
            "max_power_w": 0.625,
        },
    ),
    PartPreset(
        component_type="npn_bjt",
        part_number="2N2222A",
        description="Medium-current NPN switching transistor (40 V, 600 mA, β≈200)",
        parameters={
            "beta_f": 200.0,
            "beta_r": 3.0,
            "i_s": 1.434e-14,
            "v_af": 74.0,
            "max_power_w": 0.5,
        },
    ),
    PartPreset(
        component_type="npn_bjt",
        part_number="BC547B",
        description="High-gain general-purpose NPN (45 V, 100 mA, β≈290)",
        parameters={
            "beta_f": 290.0,
            "beta_r": 5.0,
            "i_s": 7.049e-15,
            "v_af": 100.0,
            "max_power_w": 0.5,
        },
    ),
    # PNP BJTs
    PartPreset(
        component_type="pnp_bjt",
        part_number="2N3906",
        description="General-purpose small-signal PNP (40 V, 200 mA, β≈150)",
        parameters={
            "beta_f": 150.0,
            "beta_r": 4.0,
            "i_s": 1.0e-14,
            "v_af": 50.0,
            "max_power_w": 0.625,
        },
    ),
    PartPreset(
        component_type="pnp_bjt",
        part_number="2N2907A",
        description="Medium-current PNP switching transistor (60 V, 600 mA, β≈200)",
        parameters={
            "beta_f": 200.0,
            "beta_r": 3.0,
            "i_s": 1.43e-14,
            "v_af": 65.0,
            "max_power_w": 0.4,
        },
    ),
    PartPreset(
        component_type="pnp_bjt",
        part_number="BC557B",
        description="High-gain general-purpose PNP (45 V, 100 mA, β≈280)",
        parameters={
            "beta_f": 280.0,
            "beta_r": 5.0,
            "i_s": 7.0e-15,
            "v_af": 80.0,
            "max_power_w": 0.5,
        },
    ),
    # NMOS MOSFETs
    PartPreset(
        component_type="nmos",
        part_number="2N7000",
        description="Small-signal N-channel enhancement MOSFET (60 V, Vth≈2.1 V)",
        parameters={
            "v_th": 2.1,
            "k_p": 0.12,
            "lambda_": 0.02,
            "max_power_w": 0.4,
        },
    ),
    PartPreset(
        component_type="nmos",
        part_number="BS170",
        description="Small-signal N-channel logic MOSFET (60 V, 500 mA, Vth≈2.0 V)",
        parameters={
            "v_th": 2.0,
            "k_p": 0.18,
            "lambda_": 0.02,
            "max_power_w": 0.83,
        },
    ),
    PartPreset(
        component_type="nmos",
        part_number="IRFZ44N",
        description="High-current power N-channel MOSFET (55 V, 49 A, Kp=25)",
        parameters={
            "v_th": 3.2,
            "k_p": 25.0,
            "lambda_": 0.01,
            "max_power_w": 94.0,
        },
    ),
    # PMOS MOSFETs
    PartPreset(
        component_type="pmos",
        part_number="BS250",
        description="Small-signal P-channel enhancement MOSFET (-45 V, Vth≈-2.2 V)",
        parameters={
            "v_th": -2.2,
            "k_p": 0.09,
            "lambda_": 0.02,
            "max_power_w": 0.83,
        },
    ),
    PartPreset(
        component_type="pmos",
        part_number="IRF9540N",
        description="High-current power P-channel MOSFET (-100 V, -23 A, Kp=12)",
        parameters={
            "v_th": -3.5,
            "k_p": 12.0,
            "lambda_": 0.01,
            "max_power_w": 140.0,
        },
    ),
    # Op-Amps
    PartPreset(
        component_type="opamp",
        part_number="LM741",
        description="Classic general-purpose bipolar op-amp (±15 V, Rout=75 Ω)",
        parameters={
            "a_ol": 2.0e5,
            "r_in": 2.0e6,
            "r_out": 75.0,
            "v_rail_pos": 15.0,
            "v_rail_neg": -15.0,
        },
    ),
    PartPreset(
        component_type="opamp",
        part_number="TL072",
        description="Low-noise JFET-input op-amp (Rin=1 TΩ, ±15 V)",
        parameters={
            "a_ol": 2.0e5,
            "r_in": 1.0e12,
            "r_out": 50.0,
            "v_rail_pos": 15.0,
            "v_rail_neg": -15.0,
        },
    ),
    PartPreset(
        component_type="opamp",
        part_number="LM358",
        description="Single-supply dual operational amplifier (+5 V / 0 V)",
        parameters={
            "a_ol": 1.0e5,
            "r_in": 2.0e6,
            "r_out": 50.0,
            "v_rail_pos": 5.0,
            "v_rail_neg": 0.0,
        },
    ),
    PartPreset(
        component_type="opamp",
        part_number="Ideal Op-Amp",
        description="High-gain textbook op-amp model (A=1e6, Rin=1 TΩ, Rout=1 Ω)",
        parameters={
            "a_ol": 1.0e6,
            "r_in": 1.0e12,
            "r_out": 1.0,
            "v_rail_pos": 15.0,
            "v_rail_neg": -15.0,
        },
        extra_attrs={"model_name": "IdealOpAmp"},
    ),
)

_tmp_map: dict[str, list[PartPreset]] = {}
for _preset in JELLYBEAN_PRESETS:
    _tmp_map.setdefault(_preset.component_type, []).append(_preset)
_PRESETS_BY_TYPE: dict[str, tuple[PartPreset, ...]] = {
    k: tuple(v) for k, v in _tmp_map.items()
}


def get_presets_for_type(component_type: str) -> tuple[PartPreset, ...]:
    """Return all built-in jellybean presets matching `component_type`."""
    return _PRESETS_BY_TYPE.get(str(component_type), ())


def find_part_preset(component_type: str, part_number: str) -> PartPreset | None:
    """Lookup a jellybean preset by component type and `part_number` (or model alias)."""
    needle = str(part_number or "").strip()
    if not needle:
        return None
    for preset in get_presets_for_type(component_type):
        if preset.part_number == needle or preset.extra_attrs.get("model_name") == needle:
            return preset
    from circuitsim.components.part_database import get_default_part_database

    db = get_default_part_database()
    rec = db.get_part(needle, component_type=component_type or None)
    if rec is not None:
        return PartPreset(
            component_type=rec.component_type,
            part_number=rec.part_number,
            description=rec.summary or rec.polarity_or_subtype,
            parameters=dict(rec.parameters),
            extra_attrs=dict(rec.extra_attrs),
        )
    return None


def apply_part_preset(component: Any, part_number: str) -> PartPreset:
    """Apply a built-in jellybean preset (or PartDatabase entry) to `component` and return it."""
    ctype = getattr(component, "component_type", "")
    preset = find_part_preset(ctype, part_number)
    if preset is None:
        raise ValueError(
            f"Unknown preset {part_number!r} for component type {ctype!r}."
        )

    param_keys = {p.key for p in component.get_editable_parameters()}
    for k, v in preset.parameters.items():
        if k in param_keys:
            component.set_parameter_value(k, float(v))
        elif hasattr(component, k):
            setattr(component, k, float(v))

    for attr_k, attr_v in preset.extra_attrs.items():
        if attr_k != "model_name":
            setattr(component, attr_k, attr_v)

    from circuitsim.components.part_database import get_default_part_database

    db = get_default_part_database()
    db_rec = db.get_part(str(preset.extra_attrs.get("model_name", preset.part_number)), component_type=ctype)
    if db_rec is None:
        db_rec = db.get_part(preset.part_number, component_type=ctype)
    if db_rec is not None:
        if hasattr(component, "ratings"):
            component.ratings = dict(db_rec.ratings)
        if hasattr(component, "set_max_ratings"):
            vmax = db_rec.vmax_value()
            imax = db_rec.imax_value()
            pmax = db_rec.pmax_value()
            kw: dict[str, float] = {}
            if pmax and pmax > 0:
                kw["max_power"] = float(pmax)
            if vmax and vmax > 0:
                kw["max_voltage"] = float(vmax)
            if imax and imax > 0:
                kw["max_current"] = float(imax)
            if kw:
                component.set_max_ratings(**kw)

    model_label = str(preset.extra_attrs.get("model_name", preset.part_number))
    if hasattr(component, "model_name"):
        component.model_name = model_label
    return preset

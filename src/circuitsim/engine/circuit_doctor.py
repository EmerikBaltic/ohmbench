"""Qt-free Smart 'Circuit Doctor' actionable diagnostic analyzer."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from circuitsim.components.bjt import BJTBase, NPNBJT
from circuitsim.components.function_generator import FunctionGenerator
from circuitsim.components.led import LED
from circuitsim.components.meters import Ammeter, Voltmeter
from circuitsim.components.opamp import OpAmp
from circuitsim.components.sources import ACVoltageSource
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.simulation_session import ProblemDiagnostic


@dataclass(frozen=True)
class DoctorFinding:
    """Actionable design/wiring coaching finding emitted by Circuit Doctor."""

    code: str
    severity: str  # "warning" or "info"
    title: str
    message: str
    component_names: tuple[str, ...] = ()

    def to_problem_diagnostic(self) -> ProblemDiagnostic:
        return ProblemDiagnostic(
            code=self.code,
            severity=self.severity,
            message=f"{self.title} — {self.message}",
            component_names=self.component_names,
        )


def run_circuit_doctor(
    circuit: Circuit,
    *,
    node_voltages: Mapping[str, float] | None = None,
    unattached_pin_distances: Sequence[tuple[str, str, float]] = (),
) -> list[DoctorFinding]:
    """Inspect solved/unsolved `circuit` and geometry hints for common beginner/design pitfalls."""
    findings: list[DoctorFinding] = []
    comps = circuit.flat_components()
    nv = node_voltages or {}

    def _nv(node: str) -> float:
        if node == "0":
            return 0.0
        return float(nv.get(node, 0.0))

    # Track AC sources + DC meters for cross-component Rule 5
    zero_offset_ac_sources: list[str] = []
    dc_meters: list[str] = []

    for comp in comps:
        # Rule 1 & 2: Unprotected LED (over-current) & Reversed-biased LED
        if isinstance(comp, LED):
            i_led = float(comp.current)
            v_ak = (_nv(comp.nodes[0]) - _nv(comp.nodes[1])) if nv else float(comp.voltage)
            if abs(i_led) > 0.030:
                vs_est = max(_nv(comp.nodes[0]), comp.forward_voltage + 1.0)
                r_rec = max(100.0, (vs_est - comp.forward_voltage) / 0.015)
                findings.append(
                    DoctorFinding(
                        code="doctor_unprotected_led",
                        severity="warning",
                        title="Unprotected LED (Over-current)",
                        message=(
                            f"{comp.name} is drawing {abs(i_led) * 1e3:.1f} mA (>30 mA max). "
                            f"Add a ~{r_rec:.0f} Ω series current-limiting resistor (~15 mA)."
                        ),
                        component_names=(comp.name,),
                    )
                )
            elif v_ak < -0.5 and abs(i_led) < 1e-6:
                findings.append(
                    DoctorFinding(
                        code="doctor_reversed_led",
                        severity="info",
                        title="Reversed LED Polarity",
                        message=(
                            f"{comp.name} is reverse-biased (V_AK = {v_ak:.2f} V). "
                            "Flip/rotate so Anode (+) connects to higher potential."
                        ),
                        component_names=(comp.name,),
                    )
                )

        # Rule 3: Op-Amp rail saturation
        elif isinstance(comp, OpAmp):
            if nv:
                vp = _nv(comp.node_in_pos)
                vn = _nv(comp.node_in_neg)
                vo = _nv(comp.node_out)
                vd = vp - vn
                v_target, _ = comp.eval_transfer(vd)
                if abs(vd) > 0.010 and (
                    abs(v_target - comp.v_rail_pos) < 0.05
                    or abs(v_target - comp.v_rail_neg) < 0.05
                    or abs(vo - comp.v_rail_pos) < 0.25
                    or abs(vo - comp.v_rail_neg) < 0.25
                ):
                    findings.append(
                        DoctorFinding(
                            code="doctor_opamp_rail_saturation",
                            severity="warning",
                            title="Op-Amp Rail Saturation",
                            message=(
                                f"{comp.name} output ({vo:.2f} V) is slammed against rail "
                                f"[{comp.v_rail_neg:g}, {comp.v_rail_pos:g}] V with ΔVin = {vd * 1e3:+.1f} mV. "
                                "Check negative feedback / input bias."
                            ),
                            component_names=(comp.name,),
                        )
                    )

        # Rule 4: BJT in cutoff / never biased
        elif isinstance(comp, BJTBase):
            if nv:
                vb = _nv(comp.nodes[0])
                ve = _nv(comp.nodes[2])
                vbe = (vb - ve) if isinstance(comp, NPNBJT) else (ve - vb)
                if vbe < 0.45 and abs(float(comp.current)) < 1e-6:
                    findings.append(
                        DoctorFinding(
                            code="doctor_bjt_cutoff",
                            severity="info",
                            title="BJT Never Biased (Cutoff)",
                            message=(
                                f"{comp.name} has V_BE = {vbe:.2f} V (<0.45 V) and I_C ≈ 0 A. "
                                "Raise Base-Emitter bias past ~0.7 V to enter active region."
                            ),
                            component_names=(comp.name,),
                        )
                    )

        # Rule 5 tracking: zero-offset AC sources vs DC meters
        elif isinstance(comp, ACVoltageSource):
            if abs(float(comp.dc_offset)) < 1e-9 and float(comp.amplitude) > 0.0:
                zero_offset_ac_sources.append(comp.name)
        elif isinstance(comp, FunctionGenerator):
            if comp.output_enabled and abs(float(comp.dc_offset)) < 1e-9 and float(comp.amplitude) > 0.0:
                zero_offset_ac_sources.append(comp.name)
        elif isinstance(comp, (Voltmeter, Ammeter)):
            if getattr(comp, "measurement_mode", "DC") == "DC":
                dc_meters.append(comp.name)

    if zero_offset_ac_sources and dc_meters:
        src_name = zero_offset_ac_sources[0]
        for m_name in dc_meters:
            findings.append(
                DoctorFinding(
                    code="doctor_ac_source_dc_meter",
                    severity="info",
                    title="AC Source Measured by DC Meter",
                    message=(
                        f"{m_name} is in DC mode while {src_name} drives a 0 V-offset AC waveform "
                        f"(average reads ~0). Double-click {m_name} and switch to AC RMS mode."
                    ),
                    component_names=(m_name, src_name),
                )
            )

    # Rule 6: Near-miss unconnected pins (0 < dist <= 40 px)
    seen_pins: set[tuple[str, str]] = set()
    for comp_name, pin_name, dist_px in unattached_pin_distances:
        d_val = float(dist_px)
        if 0.0 < d_val <= 40.0 and (comp_name, pin_name) not in seen_pins:
            seen_pins.add((comp_name, pin_name))
            findings.append(
                DoctorFinding(
                    code="doctor_near_miss_pin",
                    severity="warning",
                    title="Near-Miss Unconnected Pin",
                    message=(
                        f"{comp_name}.{pin_name} is unconnected and stops {d_val:.0f} px from "
                        "the nearest wire/pin. Extend the wire to snap onto the terminal."
                    ),
                    component_names=(comp_name,),
                )
            )

    return findings

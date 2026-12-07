"""Qt-free automated MNA solver physics auditor for every `PartRecord` in the database."""

from __future__ import annotations

from dataclasses import dataclass, field
import math

from circuitsim.components import (
    Comparator,
    DCVoltageSource,
    Diode,
    Ground,
    LED,
    NMOS,
    NPNBJT,
    OpAmp,
    PMOS,
    PNPBJT,
    Resistor,
    ZenerDiode,
)
from circuitsim.components.part_database import PartDatabase, PartRecord
from circuitsim.engine import Circuit, MNASolver


@dataclass(frozen=True)
class PartVerificationResult:
    """Outcome of automated solver-level physics verification for one `PartRecord`."""

    part_number: str
    component_type: str
    passed: bool
    measurements: dict[str, float] = field(default_factory=dict)
    failure_reason: str = ""


def _fail(record: PartRecord, meas: dict[str, float], reason: str) -> PartVerificationResult:
    return PartVerificationResult(
        part_number=record.part_number,
        component_type=record.component_type,
        passed=False,
        measurements=meas,
        failure_reason=reason,
    )


def _ok(record: PartRecord, meas: dict[str, float]) -> PartVerificationResult:
    return PartVerificationResult(
        part_number=record.part_number,
        component_type=record.component_type,
        passed=True,
        measurements=meas,
    )


def verify_part_record_physics(record: PartRecord) -> PartVerificationResult:
    """Build dedicated MNA test circuits and verify `record` physics & convergence."""
    ct = record.component_type
    meas: dict[str, float] = {}
    blob = " ".join(
        (
            record.part_number,
            record.polarity_or_subtype,
            record.summary,
            " ".join(record.tags),
        )
    ).lower()

    try:
        if ct == "diode":
            # Forward bias: 5 V -> 430 Ohm -> D1 -> GND (~10 mA)
            c_fwd = Circuit()
            c_fwd.add(DCVoltageSource("V1", "n_src", "0", voltage=5.0))
            c_fwd.add(Resistor("R1", "n_src", "n_a", resistance=430.0))
            d_fwd = Diode("D1", "n_a", "0")
            PartDatabase.apply_part_to_component(d_fwd, record)
            c_fwd.add(d_fwd)
            c_fwd.add(Ground("G1", "0"))
            c_fwd.validate_topology()
            dc_fwd = MNASolver(c_fwd).solve_dc()
            vf = float(dc_fwd.node_voltages["n_a"])
            meas["vf_v"] = vf

            is_low_vf = any(k in blob for k in ("schottky", "germanium"))
            lo, hi = (0.15, 0.50) if is_low_vf else (0.50, 0.95)
            if not (math.isfinite(vf) and lo <= vf <= hi):
                return _fail(
                    record,
                    meas,
                    f"Forward Vf={vf:.4f} V outside expected [{lo:.2f}, {hi:.2f}] V.",
                )

            # Reverse bias: -5 V -> 430 Ohm -> D1 -> GND (blocks < 50 uA)
            c_rev = Circuit()
            c_rev.add(DCVoltageSource("V1", "n_src", "0", voltage=-5.0))
            c_rev.add(Resistor("R1", "n_src", "n_a", resistance=430.0))
            d_rev = Diode("D1", "n_a", "0")
            PartDatabase.apply_part_to_component(d_rev, record)
            c_rev.add(d_rev)
            c_rev.add(Ground("G1", "0"))
            c_rev.validate_topology()
            dc_rev = MNASolver(c_rev).solve_dc()
            ir_a = abs(float(dc_rev.node_voltages["n_src"] - dc_rev.node_voltages["n_a"])) / 430.0
            meas["ir_rev_a"] = ir_a
            if not (math.isfinite(ir_a) and ir_a < 50e-6):
                return _fail(
                    record,
                    meas,
                    f"Reverse leakage |Ir|={ir_a * 1e6:.2f} uA >= 50 uA at -5 V.",
                )
            return _ok(record, meas)

        if ct == "zener_diode":
            vz_nom = float(record.parameters.get("v_z", 5.1))
            # Reverse breakdown: (Vz + 5 V) -> 500 Ohm -> K(Z1) -> A(GND) (~10 mA)
            c_rev = Circuit()
            c_rev.add(DCVoltageSource("V1", "n_src", "0", voltage=vz_nom + 5.0))
            c_rev.add(Resistor("R1", "n_src", "n_k", resistance=500.0))
            z_rev = ZenerDiode("Z1", "0", "n_k", v_z=vz_nom)
            PartDatabase.apply_part_to_component(z_rev, record)
            c_rev.add(z_rev)
            c_rev.add(Ground("G1", "0"))
            c_rev.validate_topology()
            dc_rev = MNASolver(c_rev).solve_dc()
            vz_meas = float(dc_rev.node_voltages["n_k"])
            meas["vz_meas_v"] = vz_meas
            if not (math.isfinite(vz_meas) and abs(vz_meas - vz_nom) <= 0.08 * vz_nom):
                return _fail(
                    record,
                    meas,
                    f"Measured Zener Vz={vz_meas:.4f} V deviates >8% from nominal {vz_nom:.4f} V.",
                )

            # Forward bias: 5 V -> 430 Ohm -> A(Z1) -> K(GND)
            c_fwd = Circuit()
            c_fwd.add(DCVoltageSource("V1", "n_src", "0", voltage=5.0))
            c_fwd.add(Resistor("R1", "n_src", "n_a", resistance=430.0))
            z_fwd = ZenerDiode("Z1", "n_a", "0", v_z=vz_nom)
            PartDatabase.apply_part_to_component(z_fwd, record)
            c_fwd.add(z_fwd)
            c_fwd.add(Ground("G1", "0"))
            c_fwd.validate_topology()
            dc_fwd = MNASolver(c_fwd).solve_dc()
            vf = float(dc_fwd.node_voltages["n_a"])
            meas["vf_v"] = vf
            if not (math.isfinite(vf) and 0.55 <= vf <= 0.95):
                return _fail(
                    record,
                    meas,
                    f"Forward Zener Vf={vf:.4f} V outside [0.55, 0.95] V.",
                )
            return _ok(record, meas)

        if ct == "led":
            vf_nom = float(record.parameters.get("forward_voltage", 2.0))
            c_led = Circuit()
            c_led.add(DCVoltageSource("V1", "n_src", "0", voltage=6.0))
            c_led.add(Resistor("R1", "n_src", "n_a", resistance=200.0))
            led = LED("LED1", "n_a", "0", forward_voltage=vf_nom)
            PartDatabase.apply_part_to_component(led, record)
            c_led.add(led)
            c_led.add(Ground("G1", "0"))
            c_led.validate_topology()
            dc_led = MNASolver(c_led).solve_dc()
            vf = float(dc_led.node_voltages["n_a"])
            meas["vf_v"] = vf
            if not (math.isfinite(vf) and abs(vf - vf_nom) <= 0.25):
                return _fail(
                    record,
                    meas,
                    f"LED Vf={vf:.4f} V deviates >0.25 V from rated {vf_nom:.4f} V.",
                )
            if "ir" in record.tags or "infrared" in blob:
                lo, hi = 1.0, 1.7
            elif any(k in blob for k in ("pure emerald", "emerald", "cyan", "blue", "white", "uv")):
                lo, hi = 2.6, 3.9
            else:
                lo, hi = 1.6, 2.4
            if not (lo <= vf <= hi):
                return _fail(
                    record,
                    meas,
                    f"LED Vf={vf:.4f} V outside expected color band [{lo:.1f}, {hi:.1f}] V.",
                )
            return _ok(record, meas)

        if ct in ("npn_bjt", "pnp_bjt"):
            beta_nom = float(record.parameters.get("beta_f", 100.0))
            is_npn = ct == "npn_bjt"
            s = 1.0 if is_npn else -1.0
            is_darlington = "darlington" in blob
            vbe_est = 1.3 if is_darlington else 0.7
            ib_target = 3.0e-3 / max(1.0, beta_nom)
            r_b = max(1000.0, (5.0 - vbe_est) / ib_target)

            c_bjt = Circuit()
            c_bjt.add(DCVoltageSource("VCC", "n_vcc", "0", voltage=s * 10.0))
            c_bjt.add(Resistor("RC", "n_vcc", "n_c", resistance=1000.0))
            c_bjt.add(DCVoltageSource("VBB", "n_vbb", "0", voltage=s * 5.0))
            c_bjt.add(Resistor("RB", "n_vbb", "n_b", resistance=r_b))
            q = (
                NPNBJT("Q1", "n_b", "n_c", "0")
                if is_npn
                else PNPBJT("Q1", "n_b", "n_c", "0")
            )
            PartDatabase.apply_part_to_component(q, record)
            c_bjt.add(q)
            c_bjt.add(Ground("G1", "0"))
            c_bjt.validate_topology()
            dc_bjt = MNASolver(c_bjt).solve_dc()

            v_b = float(dc_bjt.node_voltages["n_b"])
            v_e = 0.0
            vbe = v_b - v_e
            ic = float(q.i_c)
            ib = float(q.i_b)
            meas["vbe_v"] = vbe
            meas["ib_a"] = ib
            meas["ic_a"] = ic

            if is_npn and (ic <= 0.0 or ib <= 0.0 or vbe <= 0.0):
                return _fail(record, meas, f"NPN sign invalid (Vbe={vbe:.3f}, Ib={ib:.3e}, Ic={ic:.3e}).")
            if (not is_npn) and (ic >= 0.0 or ib >= 0.0 or vbe >= 0.0):
                return _fail(record, meas, f"PNP sign invalid (Vbe={vbe:.3f}, Ib={ib:.3e}, Ic={ic:.3e}).")

            lo_v, hi_v = (1.0, 1.6) if is_darlington else (0.45, 0.90)
            if not (math.isfinite(vbe) and lo_v <= abs(vbe) <= hi_v):
                return _fail(
                    record,
                    meas,
                    f"|Vbe|={abs(vbe):.4f} V outside [{lo_v:.2f}, {hi_v:.2f}] V.",
                )
            beta_meas = ic / ib
            meas["beta_meas"] = beta_meas
            if not (math.isfinite(beta_meas) and abs(beta_meas - beta_nom) <= 0.25 * beta_nom):
                return _fail(
                    record,
                    meas,
                    f"Measured gain Ic/Ib={beta_meas:.2f} deviates >25% from beta_f={beta_nom:.2f}.",
                )
            return _ok(record, meas)

        if ct in ("nmos", "pmos"):
            is_nmos = ct == "nmos"
            s = 1.0 if is_nmos else -1.0

            def _run_mos(v_gs_mag: float, v_dd_mag: float) -> float:
                c_m = Circuit()
                c_m.add(DCVoltageSource("VDD", "n_vdd", "0", voltage=s * v_dd_mag))
                c_m.add(Resistor("RD", "n_vdd", "n_d", resistance=1000.0))
                c_m.add(DCVoltageSource("VG", "n_g", "0", voltage=s * v_gs_mag))
                m_dev = (
                    NMOS("M1", "n_g", "n_d", "0")
                    if is_nmos
                    else PMOS("M1", "n_g", "n_d", "0")
                )
                PartDatabase.apply_part_to_component(m_dev, record)
                c_m.add(m_dev)
                c_m.add(Ground("G1", "0"))
                c_m.validate_topology()
                MNASolver(c_m).solve_dc()
                return float(m_dev.i_d)

            id_off = _run_mos(0.0, 5.0)
            meas["id_off_a"] = id_off
            if not (math.isfinite(id_off) and abs(id_off) < 10e-6):
                return _fail(
                    record,
                    meas,
                    f"Off-state |Id|={abs(id_off) * 1e6:.3f} uA >= 10 uA at Vgs=0.",
                )

            id_on10 = _run_mos(10.0, 10.0)
            meas["id_on10_a"] = id_on10
            if not (math.isfinite(id_on10) and abs(id_on10) > 1e-3 and ((id_on10 > 0) == is_nmos)):
                return _fail(
                    record,
                    meas,
                    f"On-state Id(10V)={id_on10:.4e} A did not turn on cleanly.",
                )

            if "logic-level" in record.tags:
                id_on45 = _run_mos(4.5, 10.0)
                meas["id_on45_a"] = id_on45
                if not (math.isfinite(id_on45) and abs(id_on45) > 1e-3 and ((id_on45 > 0) == is_nmos)):
                    return _fail(
                        record,
                        meas,
                        f"Logic-level Id(4.5V)={id_on45:.4e} A did not turn on cleanly.",
                    )
            return _ok(record, meas)

        if ct == "opamp":
            c_op = Circuit()
            c_op.add(DCVoltageSource("VIN", "n_in", "0", voltage=2.0))
            oa = OpAmp("U1", "n_in", "n_out", "n_out")
            PartDatabase.apply_part_to_component(oa, record)
            c_op.add(oa)
            c_op.add(Resistor("RL", "n_out", "0", resistance=10_000.0))
            c_op.add(Ground("G1", "0"))
            c_op.validate_topology()
            dc_op = MNASolver(c_op).solve_dc()
            vout = float(dc_op.node_voltages["n_out"])
            meas["vout_follower_v"] = vout
            if not (math.isfinite(vout) and abs(vout - 2.0) <= 0.05):
                return _fail(
                    record,
                    meas,
                    f"Unity-gain follower Vout={vout:.4f} V != 2.00 V (±0.05 V).",
                )
            return _ok(record, meas)

        if ct == "comparator":
            def _run_cmp(vp: float, vn: float) -> float:
                c_cmp = Circuit()
                c_cmp.add(DCVoltageSource("VP", "n_vp", "0", voltage=vp))
                c_cmp.add(DCVoltageSource("VN", "n_vn", "0", voltage=vn))
                cmp_dev = Comparator("U1", "n_vp", "n_vn", "n_out")
                PartDatabase.apply_part_to_component(cmp_dev, record)
                c_cmp.add(cmp_dev)
                c_cmp.add(Resistor("RL", "n_out", "0", resistance=10_000.0))
                c_cmp.add(Ground("G1", "0"))
                c_cmp.validate_topology()
                dc_cmp = MNASolver(c_cmp).solve_dc()
                return float(dc_cmp.node_voltages["n_out"])

            v_high = _run_cmp(3.0, 1.0)
            v_low = _run_cmp(1.0, 3.0)
            meas["v_high_v"] = v_high
            meas["v_low_v"] = v_low
            if not (math.isfinite(v_high) and math.isfinite(v_low) and v_high > v_low + 1.0):
                return _fail(
                    record,
                    meas,
                    f"Comparator rails invalid (V_high={v_high:.3f} V, V_low={v_low:.3f} V).",
                )
            return _ok(record, meas)

        return _fail(record, meas, f"Unsupported part type {ct!r} in verifier.")
    except Exception as exc:
        return _fail(record, meas, f"{type(exc).__name__}: {exc}")


def verify_all_parts(db: PartDatabase) -> list[PartVerificationResult]:
    """Run `verify_part_record_physics` across every part in `db`."""
    return [verify_part_record_physics(rec) for rec in db.list_parts()]

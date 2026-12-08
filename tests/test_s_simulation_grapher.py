"""Phase S verification: The Simulation Grapher & Pro SPICE Analyses."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from circuitsim.engine.ngspice_driver import NgspiceUnavailableError, get_ngspice_driver


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def isolated_user_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "ohmbench_user_data"))


def _require_ngspice():
    try:
        return get_ngspice_driver()
    except NgspiceUnavailableError as exc:
        pytest.fail(f"ngspice-47 runtime unavailable for Phase S verification: {exc}")


def test_s0_phase_s_scaffolding():
    import circuitsim.ui as ui_pkg

    assert hasattr(ui_pkg, "__all__")
    drv = _require_ngspice()
    assert drv is not None


def test_s1_dc_sweep_diode_iv():
    """S1: Diode I-V DC sweep (-0.5V..+1.0V) + nested secondary sweep verification."""
    import numpy as np
    from circuitsim.components import DCVoltageSource, Diode, Ground, Resistor
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_analyses import DCSweepConfig, run_dc_sweep_analysis

    _require_ngspice()
    c = Circuit()
    c.add(Ground("GND1", "0"))
    c.add(DCVoltageSource("V1", "vin", "0", voltage=0.0))
    c.add(Resistor("R1", "vin", "anode", resistance=10.0))
    c.add(Diode("D1", "anode", "0", model_name="1N4148"))

    res = run_dc_sweep_analysis(
        c,
        DCSweepConfig(
            source_name="V1",
            start=-0.5,
            stop=1.0,
            step=0.025,
            probes=("-I(V1)", "I(D1)", "V(anode)"),
        ),
    )
    assert res.analysis_type == "dc_sweep"
    assert len(res.traces) == 3
    v_sweep = res.traces[0].x
    i_src = res.traces[0].y
    i_diode = res.traces[1].y
    assert len(v_sweep) >= 55
    assert np.allclose(i_src, i_diode, rtol=1e-2, atol=1e-8)
    # Reverse region near 0 A; forward conduction past 0.7 V is tens of mA
    idx_rev = int(np.argmin(np.abs(v_sweep - (-0.4))))
    idx_fwd = int(np.argmin(np.abs(v_sweep - 1.0)))
    assert abs(float(i_diode[idx_rev])) < 1e-6
    assert float(i_diode[idx_fwd]) > 0.01

    # Nested secondary sweep verification
    c2 = Circuit()
    c2.add(Ground("GND1", "0"))
    c2.add(DCVoltageSource("V1", "in1", "0", voltage=1.0))
    c2.add(DCVoltageSource("V2", "in2", "0", voltage=0.0))
    c2.add(Resistor("R1", "in1", "out", resistance=1000.0))
    c2.add(Resistor("R2", "in2", "out", resistance=1000.0))

    nested = run_dc_sweep_analysis(
        c2,
        DCSweepConfig(
            source_name="V1",
            start=0.0,
            stop=4.0,
            step=1.0,
            probes=("V(out)",),
            secondary_source="V2",
            secondary_start=0.0,
            secondary_stop=2.0,
            secondary_step=1.0,
        ),
    )
    # 3 nested steps of V2 (0, 1, 2V) => 3 traces; at V1=4, V2=2 => V(out)=3.0V
    assert len(nested.traces) == 3
    assert float(nested.traces[-1].y[-1]) == pytest.approx(3.0, abs=1e-4)


def test_s1_parameter_sweep_rc_filter():
    """S1: Parameter sweep (list & log, AC & OP) shifts RC -3 dB cutoff cleanly."""
    import numpy as np
    from circuitsim.components import ACVoltageSource, Capacitor, DCVoltageSource, Ground, Resistor
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_analyses import ParameterSweepConfig, run_parameter_sweep_analysis

    _require_ngspice()
    c = Circuit()
    c.add(Ground("GND1", "0"))
    c.add(ACVoltageSource("V1", "in", "0", amplitude=1.0, frequency=1000.0))
    c.add(Resistor("R1", "in", "out", resistance=1000.0))
    c.add(Capacitor("C1", "out", "0", capacitance=100e-9))

    ac_res = run_parameter_sweep_analysis(
        c,
        ParameterSweepConfig(
            component_name="R1",
            parameter="resistance",
            scale="list",
            values=(1000.0, 10000.0),
            base_analysis="ac",
            probes=("V(out)",),
            ac_f_start=10.0,
            ac_f_stop=100e3,
            ac_points_per_decade=30,
        ),
    )
    assert len(ac_res.traces) == 2
    assert ac_res.x_log is True

    def _f3db(trace):
        idx = int(np.argmin(np.abs(trace.y - (-3.0103))))
        return float(trace.x[idx])

    fc1 = _f3db(ac_res.traces[0])  # ~1591 Hz
    fc2 = _f3db(ac_res.traces[1])  # ~159.1 Hz
    assert 1300.0 < fc1 < 1900.0
    assert 130.0 < fc2 < 195.0
    assert fc1 / fc2 == pytest.approx(10.0, rel=0.15)

    # Logarithmic OP sweep on voltage divider
    c_div = Circuit()
    c_div.add(Ground("GND1", "0"))
    c_div.add(DCVoltageSource("V1", "in", "0", voltage=10.0))
    c_div.add(Resistor("R1", "in", "out", resistance=1000.0))
    c_div.add(Resistor("R2", "out", "0", resistance=1000.0))

    op_res = run_parameter_sweep_analysis(
        c_div,
        ParameterSweepConfig(
            component_name="R2",
            parameter="resistance",
            scale="log",
            start=100.0,
            stop=10000.0,
            num_points=5,
            base_analysis="op",
            probes=("V(out)",),
        ),
    )
    assert op_res.x_log is True
    assert len(op_res.traces) == 1
    assert len(op_res.traces[0].x) == 5
    # At R2=100 -> 10 * 100/1100 = 0.909V; at R2=10k -> 10 * 10k/11k = 9.091V
    assert float(op_res.traces[0].y[0]) == pytest.approx(10.0 * 100.0 / 1100.0, abs=1e-3)
    assert float(op_res.traces[0].y[-1]) == pytest.approx(10.0 * 10000.0 / 11000.0, abs=1e-3)


def test_s1_temperature_sweep_diode_vf():
    """S1: Temperature sweep (-40..+125 C) reproduces negative silicon diode Vf tempco."""
    from circuitsim.components import DCCurrentSource, Diode, Ground
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_analyses import TemperatureSweepConfig, run_temperature_sweep_analysis

    _require_ngspice()
    c = Circuit()
    c.add(Ground("GND1", "0"))
    # DCCurrentSource forces 1 mA forward into Diode anode
    c.add(DCCurrentSource("I1", "0", "anode", current=1e-3))
    c.add(Diode("D1", "anode", "0", model_name="1N4148"))

    res = run_temperature_sweep_analysis(
        c,
        TemperatureSweepConfig(
            temp_start_c=-40.0,
            temp_stop_c=125.0,
            temp_step_c=15.0,
            base_analysis="op",
            probes=("V(anode)",),
        ),
    )
    assert len(res.traces) == 1
    temps = res.traces[0].x
    vfs = res.traces[0].y
    assert len(temps) == 12
    # Monotonically decreasing Vf with increasing T (~ -1.5 to -5.0 mV/C depending on N)
    assert vfs[0] > vfs[-1]
    slope_v_per_c = float((vfs[-1] - vfs[0]) / (temps[-1] - temps[0]))
    assert -6.0e-3 < slope_v_per_c < -1.0e-3
    assert any("Tempco" in k for k in res.measurements)


def test_s1_fourier_thd_sine_vs_clipped_diode():
    """S1: Fourier / THD analysis measures near-zero THD for pure sine vs high THD for diode clipper."""
    from circuitsim.components import ACVoltageSource, Diode, Ground, Resistor
    from circuitsim.components.sources import WaveformType
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_analyses import FourierConfig, run_fourier_analysis

    _require_ngspice()
    # 1. Pure 1 kHz sine wave
    c_pure = Circuit()
    c_pure.add(Ground("GND1", "0"))
    c_pure.add(
        ACVoltageSource(
            "V1",
            "in",
            "0",
            waveform=WaveformType.SINE,
            amplitude=2.0,
            frequency=1000.0,
        )
    )
    c_pure.add(Resistor("R1", "in", "out", resistance=1000.0))
    c_pure.add(Resistor("R2", "out", "0", resistance=1000.0))

    pure_res = run_fourier_analysis(
        c_pure,
        FourierConfig(probe="V(out)", fundamental_hz=1000.0, num_harmonics=8, cycles_to_simulate=6),
    )
    assert pure_res.metadata["thd_percent"] < 0.5
    assert pure_res.metadata["harmonics_v"][0] == pytest.approx(1.0, rel=0.05)

    # 2. Asymmetric diode clipper -> substantial harmonic distortion (> 10%)
    c_clip = Circuit()
    c_clip.add(Ground("GND1", "0"))
    c_clip.add(
        ACVoltageSource(
            "V1",
            "in",
            "0",
            waveform=WaveformType.SINE,
            amplitude=2.0,
            frequency=1000.0,
        )
    )
    c_clip.add(Resistor("R1", "in", "out", resistance=1000.0))
    c_clip.add(Diode("D1", "out", "0", model_name="1N4148"))

    clip_res = run_fourier_analysis(
        c_clip,
        FourierConfig(probe="V(out)", fundamental_hz=1000.0, num_harmonics=8, cycles_to_simulate=6),
    )
    assert clip_res.metadata["thd_percent"] > 10.0


def test_s1_monte_carlo_seeded_rc_spread():
    """S1: Seeded Monte Carlo (20 runs) produces reproducible RC cutoff spread and stats."""
    from circuitsim.components import ACVoltageSource, Capacitor, Ground, Resistor
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_analyses import MonteCarloConfig, run_monte_carlo_analysis

    _require_ngspice()
    c = Circuit()
    c.add(Ground("GND1", "0"))
    c.add(ACVoltageSource("V1", "in", "0", amplitude=1.0, frequency=1000.0))
    c.add(Resistor("R1", "in", "out", resistance=1000.0))
    c.add(Capacitor("C1", "out", "0", capacitance=100e-9))

    cfg = MonteCarloConfig(
        num_runs=20,
        resistor_tol_pct=5.0,
        capacitor_tol_pct=10.0,
        distribution="gaussian",
        base_analysis="ac",
        probes=("V(out)",),
        seed=1234,
        ac_f_start=100.0,
        ac_f_stop=20e3,
        ac_points_per_decade=20,
    )
    res1 = run_monte_carlo_analysis(c, cfg)
    res2 = run_monte_carlo_analysis(c, cfg)
    # 20 individual runs + Mean, Min Envelope, Max Envelope = 23 traces
    assert len(res1.traces) == 23
    cutoffs = res1.metadata["cutoffs_hz"]
    assert len(cutoffs) == 20
    assert min(cutoffs) < max(cutoffs)
    assert res1.metadata["cutoffs_hz"] == pytest.approx(res2.metadata["cutoffs_hz"], rel=1e-9)
    assert "-3 dB Mean" in res1.measurements


def test_s1_noise_analysis_resistor_thermal_noise():
    """S1: .noise matches theoretical sqrt(4*k*T*R) for a 1 kOhm resistor (~4.07 nV/rtHz)."""
    import math
    from circuitsim.components import ACVoltageSource, Ground, Resistor
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_analyses import NoiseConfig, run_noise_analysis

    _require_ngspice()
    c = Circuit()
    c.add(Ground("GND1", "0"))
    c.add(ACVoltageSource("V1", "in", "0", amplitude=1.0, frequency=1000.0))
    c.add(Resistor("R1", "in", "out", resistance=1000.0))
    c.add(Resistor("R_gnd", "out", "0", resistance=1e9))

    res = run_noise_analysis(
        c,
        NoiseConfig(
            output_node="out",
            source_name="V1",
            f_start_hz=1.0,
            f_stop_hz=100e3,
            points_per_decade=20,
        ),
    )
    assert res.x_log is True and res.y_log is True
    assert len(res.traces) >= 1
    spot = float(res.metadata["spot_mid_v_rthz"])
    # sqrt(4 * 1.380649e-23 * 300.15 * 1000) ~= 4.071e-9 V/rtHz
    expected_spot = math.sqrt(4.0 * 1.380649e-23 * 300.15 * 1000.0)
    assert spot == pytest.approx(expected_spot, rel=0.05)
    # Integrated RMS over 100 kHz ~= 4.071e-9 * sqrt(99999) ~= 1.287e-6 Vrms
    expected_rms = expected_spot * math.sqrt(100e3 - 1.0)
    assert float(res.metadata["integrated_onoise_vrms"]) == pytest.approx(expected_rms, rel=0.05)


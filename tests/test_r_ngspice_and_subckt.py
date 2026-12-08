"""Phase R regression suite: ctypes libngspice driver, netlist compiler & result mapper, dual-engine session, vendor .SUBCKT importer & macromodel chips, and SPICE error diagnostics."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture()
def isolated_user_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate `OHMBENCH_USER_DATA_DIR` and `OHMBENCH_DATA_DIR` inside `tmp_path`."""
    user_root = tmp_path / "ohmbench_user"
    (user_root / "parts").mkdir(parents=True, exist_ok=True)
    (user_root / "chips").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(user_root))
    monkeypatch.setenv("OHMBENCH_DATA_DIR", str(user_root))
    return user_root


def test_r0_phase_r_scaffolding(qapp: QApplication, isolated_user_data_dir: Path) -> None:
    """R0: Verify offscreen Qt scaffolding and isolated user directories work cleanly."""
    assert qapp is not None
    assert isolated_user_data_dir.is_dir()
    assert (isolated_user_data_dir / "chips").is_dir()
    assert (isolated_user_data_dir / "parts").is_dir()
    assert os.environ.get("OHMBENCH_USER_DATA_DIR") == str(isolated_user_data_dir)


def test_r1_ngspice_driver_discovery_abi_and_live_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1: Verify ctypes ABI layout, discovery, unavailable DLL guard, and live OP/Tran/AC circuits."""
    import ctypes
    import math
    import numpy as np
    from circuitsim.engine.ngspice_driver import (
        NgComplex,
        NgspiceExecutionError,
        NgspiceUnavailableError,
        VectorInfo,
        _encode_netlist_lines,
        find_ngspice_library,
        get_ngspice_driver,
        get_ngspice_info,
        is_ngspice_available,
    )

    # 1. Verify C-ABI struct layout & netlist encoding
    assert ctypes.sizeof(NgComplex) == 16
    assert ctypes.sizeof(VectorInfo) >= 36
    field_names = [f[0] for f in VectorInfo._fields_]
    assert field_names == ["v_name", "v_type", "v_flags", "v_realdata", "v_compdata", "v_length"]
    enc, c_arr = _encode_netlist_lines(["R1 n1 0 1k", "V1 n1 0 DC 5"])
    assert enc[0].startswith(b"*")
    assert enc[-1] == b".end"
    assert c_arr[len(enc)] is None

    # 2. Override env var to missing path -> deterministic unavailable behavior
    missing_dll = tmp_path / "does_not_exist" / "ngspice.dll"
    monkeypatch.setenv("OHMBENCH_NGSPICE_DLL", str(missing_dll))
    assert find_ngspice_library() is None
    assert is_ngspice_available() is False
    info_missing = get_ngspice_info()
    assert info_missing.available is False
    assert info_missing.library_path is None
    with pytest.raises(NgspiceUnavailableError):
        get_ngspice_driver()

    # 3. Restore real discovery and run live ngspice OP / Tran / AC smoke circuits
    monkeypatch.delenv("OHMBENCH_NGSPICE_DLL", raising=False)
    if find_ngspice_library() is None:
        pytest.skip("ngspice shared library not installed in test environment")
    info_probe = get_ngspice_info()
    assert info_probe.available, f"ngspice discovery/load failed: {info_probe}"

    info = get_ngspice_info()
    assert info.available is True
    assert info.library_path is not None and info.library_path.is_file()
    assert info.version
    assert info.codemodels_loaded is True
    assert "spice2poly.cm" in info.loaded_codemodels

    drv = get_ngspice_driver()

    # 3a. DC OP divider (10V, 10k/10k -> 5.0V) + POLY(1) check
    op_res = drv.run_deck(
        [
            "* R1 OP divider + POLY test",
            "V1 in 0 DC 10",
            "R1 in mid 10k",
            "R2 mid 0 10k",
            "E_poly poly_out 0 POLY(1) (mid, 0) 0 2",
            "R3 poly_out 0 100k",
            ".end",
        ],
        "op",
    )
    assert float(op_res.vectors["mid"][0]) == pytest.approx(5.0, abs=1e-6)
    assert float(op_res.vectors["poly_out"][0]) == pytest.approx(10.0, abs=1e-4)

    # 3b. Transient RC step (10V step, R=1k, C=1uF => tau=1ms)
    tran_res = drv.run_deck(
        [
            "* R1 RC Step",
            "V1 in 0 PULSE(0 10 0 1n 1n 10m 20m)",
            "R1 in out 1k",
            "C1 out 0 1u",
            ".end",
        ],
        "tran 10u 2m",
    )
    t_arr = tran_res.vectors["time"]
    v_out = tran_res.vectors["out"]
    v_at_tau = float(np.interp(1e-3, t_arr, v_out))
    assert v_at_tau == pytest.approx(10.0 * (1.0 - math.exp(-1.0)), abs=5e-2)

    # 3c. AC low-pass (-3 dB at fc = 1591.549 Hz)
    ac_res = drv.run_deck(
        [
            "* R1 RC AC",
            "V1 in 0 AC 1",
            "R1 in out 1k",
            "C1 out 0 100n",
            ".end",
        ],
        "ac dec 40 10 100k",
    )
    freqs = np.real(ac_res.vectors["frequency"])
    v_ac = ac_res.vectors["out"]
    fc = 1.0 / (2.0 * math.pi * 1000.0 * 100e-9)
    idx_fc = int(np.argmin(np.abs(freqs - fc)))
    mag_fc = abs(complex(v_ac[idx_fc]))
    phase_fc = math.degrees(math.atan2(v_ac[idx_fc].imag, v_ac[idx_fc].real))
    assert mag_fc == pytest.approx(1.0 / math.sqrt(2.0), abs=0.03)
    assert phase_fc == pytest.approx(-45.0, abs=1.5)

    # 3d. Bad netlist / unknown subckt must raise NgspiceExecutionError cleanly without killing Python
    with pytest.raises(NgspiceExecutionError):
        drv.run_deck(
            [
                "* R1 Missing Subckt",
                "X1 a b NONEXISTENT_IC_999",
                "R1 a 0 1k",
                "V1 b 0 DC 5",
                ".end",
            ],
            "op",
        )

    # Subsequent valid run succeeds immediately after error recovery
    recovery = drv.run_deck(
        [
            "* R1 Recovery OP",
            "V1 n1 0 DC 12",
            "R1 n1 0 1k",
            ".end",
        ],
        "op",
    )
    assert float(recovery.vectors["n1"][0]) == pytest.approx(12.0, abs=1e-6)


def test_r2_netlist_compiler_covers_all_core_components_and_subckts() -> None:
    """R2: Verify netlist compilation across core passives, sources, semiconductors, meters, and spice_subckt chips."""
    from circuitsim.components import (
        Ammeter,
        Capacitor,
        ChipPinSpec,
        Comparator,
        CustomChip,
        CustomChipDefinition,
        DCVoltageSource,
        Diode,
        FunctionGenerator,
        Ground,
        Inductor,
        LED,
        NPNBJT,
        NMOS,
        OpAmp,
        Potentiometer,
        Resistor,
        Transformer,
        ZenerDiode,
    )
    from circuitsim.components.sources import WaveformType
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_netlist import compile_circuit_to_ngspice

    c = Circuit()
    c.add(Ground("GND1", "0"))
    c.add(DCVoltageSource("V1", "vcc", "0", voltage=12.0))
    c.add(
        FunctionGenerator(
            "FG1",
            "sig",
            "0",
            waveform=WaveformType.SQUARE,
            frequency=1000.0,
            amplitude=2.5,
            dc_offset=2.5,
            duty_cycle=0.4,
            output_impedance=50.0,
        )
    )
    c.add(Resistor("R1", "vcc", "mid", resistance=1000.0))
    c.add(Potentiometer("POT1", "mid", "wiper", "0", resistance=10000.0, alpha=0.25))
    c.add(Capacitor("C1", "sig", "filt", capacitance=100e-9, initial_voltage=0.5))
    c.add(Inductor("L1", "filt", "0", inductance=10e-3, dcr=2.0))
    c.add(Transformer("TX1", "sig", "0", "sec_a", "sec_b", primary_turns=10, secondary_turns=20))
    c.add(Ammeter("AM1", "sec_a", "load_n", is_ideal=True))
    c.add(Diode("D1", "load_n", "sec_b", model_name="1N4148"))
    c.add(ZenerDiode("DZ1", "0", "mid", v_z=5.1))
    c.add(LED("LED1", "vcc", "led_k"))
    c.add(Resistor("RL1", "led_k", "0", resistance=470.0))
    c.add(NPNBJT("Q1", "wiper", "q_c", "0"))
    c.add(Resistor("RC1", "vcc", "q_c", resistance=2200.0))
    c.add(NMOS("M1", "wiper", "m_d", "0"))
    c.add(Resistor("RD1", "vcc", "m_d", resistance=1000.0))
    c.add(OpAmp("OP1", "wiper", "op_out", "op_out"))
    c.add(Comparator("CMP1", "wiper", "mid", "cmp_out"))

    subckt_text = (
        ".SUBCKT TEST_BUF IN OUT\n"
        "E1 OUT 0 IN 0 1.0\n"
        ".ENDS TEST_BUF"
    )
    sub_def = CustomChipDefinition(
        chip_id="test_buf",
        name="TestBuf",
        package_style="dip",
        pins=(
            ChipPinSpec(1, "IN", "left", 0),
            ChipPinSpec(2, "OUT", "right", 0),
        ),
        backend="spice_subckt",
        spice_subckt_name="TEST_BUF",
        spice_subckt_text=subckt_text,
        spice_pin_order=["IN", "OUT"],
    )
    c.add(CustomChip("U1", sub_def, nodes=("wiper", "buf_out")))
    c.add(CustomChip("U2", sub_def, nodes=("buf_out", "buf2_out")))

    compiled = compile_circuit_to_ngspice(c)
    text = compiled.text
    assert compiled.has_explicit_ic is True
    assert "AM1" in compiled.voltage_source_probes
    assert "POT1" not in text.split("\n")[0]
    assert "PULSE(" in text
    assert ".MODEL" in text
    assert text.count(".SUBCKT TEST_BUF") == 1
    assert "x_u1" in text.lower()
    assert "x_u2" in text.lower()
    # BJT card: Q C B E; MOSFET card: M D G S S
    q_lines = [ln for ln in compiled.lines if ln.lower().startswith("q1 ")]
    assert len(q_lines) == 1
    parts_q = q_lines[0].split()
    assert parts_q[1] == compiled.ohm_to_spice_node["q_c"]
    assert parts_q[2] == compiled.ohm_to_spice_node["wiper"]
    assert parts_q[3] == "0"


def test_r2_ngspice_vs_ohmbench_mna_accuracy_cross_check(tmp_path: Path) -> None:
    """R2: Cross-check ngspice OP/Tran/AC vs Ohmbench MNASolver on BJT bias, RC filter, and 1N4148 rectifier."""
    import math
    from circuitsim.components import (
        ACVoltageSource,
        Capacitor,
        DCVoltageSource,
        Diode,
        Ground,
        NPNBJT,
        Resistor,
    )
    from circuitsim.components.part_database import PartDatabase
    from circuitsim.engine.ac_analysis import compute_bode_metrics, run_ac_sweep
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_driver import is_ngspice_available
    from circuitsim.engine.ngspice_netlist import (
        run_ngspice_ac,
        run_ngspice_op,
        run_ngspice_transient,
    )
    from circuitsim.engine.solver import MNASolver

    if not is_ngspice_available():
        pytest.skip("ngspice shared library not installed in test environment")

    db = PartDatabase(user_dir=tmp_path / "parts")
    bc547 = db.get_part("BC547B", "npn_bjt")
    assert bc547 is not None

    # 1. Voltage-divider + BC547B common-emitter bias stage
    c_bjt = Circuit()
    c_bjt.add(Ground("GND", "0"))
    c_bjt.add(DCVoltageSource("VCC", "vcc", "0", voltage=12.0))
    c_bjt.add(Resistor("R1", "vcc", "vb", resistance=47_000.0))
    c_bjt.add(Resistor("R2", "vb", "0", resistance=10_000.0))
    c_bjt.add(Resistor("RC", "vcc", "vc", resistance=2_200.0))
    c_bjt.add(Resistor("RE", "ve", "0", resistance=470.0))
    q1 = NPNBJT("Q1", "vb", "vc", "ve")
    db.apply_part_to_component(q1, bc547)
    c_bjt.add(q1)

    mna_op = MNASolver(c_bjt).solve_dc()
    ng_op = run_ngspice_op(c_bjt)
    for node in ("vb", "vc", "ve"):
        v_mna = mna_op.node_voltages[node]
        v_ng = ng_op.node_voltages[node]
        assert abs(v_ng - v_mna) <= max(0.05 * abs(v_mna), 0.05), (
            f"Node {node}: ng={v_ng} vs mna={v_mna}"
        )

    # 2. RC Low-Pass Filter (1k, 100nF => fc = 1591.549 Hz) transient + AC
    c_rc = Circuit()
    c_rc.add(Ground("GND", "0"))
    c_rc.add(DCVoltageSource("V1", "in", "0", voltage=5.0))
    c_rc.add(Resistor("R1", "in", "out", resistance=1000.0))
    c_rc.add(Capacitor("C1", "out", "0", capacitance=100e-9))

    ac_mna = run_ac_sweep(c_rc, f_start=10.0, f_stop=100_000.0, points_per_decade=30)
    ac_ng = run_ngspice_ac(c_rc, f_start_hz=10.0, f_stop_hz=100_000.0, points_per_decade=30)
    m_mna = compute_bode_metrics(ac_mna.frequencies_hz, ac_mna.node_db["out"], ac_mna.node_phase_deg["out"])
    m_ng = compute_bode_metrics(ac_ng.frequencies_hz, ac_ng.node_db["out"], ac_ng.node_phase_deg["out"])
    fc_expected = 1.0 / (2.0 * math.pi * 1000.0 * 100e-9)
    assert m_ng.f_high_3db_hz is not None
    assert abs(m_ng.f_high_3db_hz - fc_expected) / fc_expected < 0.02
    assert abs(m_ng.f_high_3db_hz - (m_mna.f_high_3db_hz or fc_expected)) / fc_expected < 0.02

    # Transient RC step check with AC source / square step
    c_step = Circuit()
    c_step.add(Ground("GND", "0"))
    c_step.add(ACVoltageSource("V1", "in", "0", waveform="square", amplitude=5.0, dc_offset=5.0, frequency=500.0))
    c_step.add(Resistor("R1", "in", "out", resistance=1000.0))
    c_step.add(Capacitor("C1", "out", "0", capacitance=100e-9))
    tr_ng = run_ngspice_transient(c_step, duration_s=5e-4, dt_s=5e-6, resample_uniform=True)
    assert tr_ng.step_count > 10
    v_at_tau = float(tr_ng.node_voltages["out"][20])  # t = 100us = tau
    assert v_at_tau > 5.0

    # 3. 1N4148 half-wave rectifier (1kHz, 5Vpk, 10k load)
    c_rect = Circuit()
    c_rect.add(Ground("GND", "0"))
    c_rect.add(ACVoltageSource("V1", "vin", "0", waveform="sine", amplitude=5.0, frequency=1000.0))
    c_rect.add(Diode("D1", "vin", "vout", model_name="1N4148"))
    c_rect.add(Resistor("RL", "vout", "0", resistance=10_000.0))

    solver_r = MNASolver(c_rect)
    peaks_mna: list[float] = []
    for _ in range(100):
        step = solver_r.step_transient(1e-5)
        peaks_mna.append(step.node_voltages["vout"])
    tr_rect = run_ngspice_transient(c_rect, duration_s=1e-3, dt_s=1e-5, resample_uniform=True)
    assert abs(max(tr_rect.node_voltages["vout"]) - max(peaks_mna)) < 0.1


def test_r3_dual_engine_routing_auto_elevation_and_ui_selector(
    qapp: QApplication,
    isolated_user_data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R3: Verify auto-elevation on spice_subckt, live DSO SampleBlock streaming, and 1024x768 UI engine selector."""
    from circuitsim.app.main_window import MainWindow
    from circuitsim.app.settings import AppSettings
    from circuitsim.components import (
        ACVoltageSource,
        Capacitor,
        ChipPinSpec,
        CustomChip,
        CustomChipDefinition,
        DCVoltageSource,
        Ground,
        Resistor,
    )
    from circuitsim.engine.errors import CircuitError
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_driver import is_ngspice_available
    from circuitsim.engine.simulation_session import (
        SimulationSession,
        SimulationState,
        SolverEngineMode,
        circuit_requires_ngspice,
    )
    from circuitsim.scope.dso_engine import DSORingBuffer, DSOState, process_dso_capture

    _ = isolated_user_data_dir

    # 1. Standard RC circuit stays in ohmbench_live under "auto"
    c_rc = Circuit()
    c_rc.add(Ground("GND", "0"))
    c_rc.add(DCVoltageSource("V1", "vin", "0", voltage=5.0))
    c_rc.add(Resistor("R1", "vin", "vout", resistance=1000.0))
    c_rc.add(Capacitor("C1", "vout", "0", capacitance=100e-9))

    assert circuit_requires_ngspice(c_rc) is False
    sess_auto = SimulationSession(c_rc, engine_mode=SolverEngineMode.AUTO)
    assert sess_auto.effective_engine == "ohmbench_live"
    f_auto = sess_auto.start()
    assert f_auto.state == SimulationState.RUNNING
    assert f_auto.active_engine == "ohmbench_live"

    # 2. Circuit with spice_subckt CustomChip auto-elevates to ngspice (and fails cleanly when DLL absent)
    sub_def = CustomChipDefinition(
        chip_id="sub_inv",
        name="SubInv",
        package_style="dip",
        pins=(ChipPinSpec(1, "IN", "left", 0), ChipPinSpec(2, "OUT", "right", 0)),
        backend="spice_subckt",
        spice_subckt_name="SUB_INV",
        spice_subckt_text=".SUBCKT SUB_INV IN OUT\nE1 OUT 0 IN 0 -2.0\nR1 IN 0 1Meg\nR2 OUT 0 100k\n.ENDS SUB_INV",
        spice_pin_order=["IN", "OUT"],
    )
    c_sub = Circuit()
    c_sub.add(Ground("GND", "0"))
    c_sub.add(DCVoltageSource("V1", "vin", "0", voltage=1.5))
    c_sub.add(CustomChip("U1", sub_def, nodes=("vin", "vout")))
    c_sub.add(Resistor("RL", "vout", "0", resistance=10_000.0))

    assert circuit_requires_ngspice(c_sub) is True

    # Missing DLL guard raises actionable diagnostic in ERROR state
    monkeypatch.setenv("OHMBENCH_NGSPICE_DLL", str(tmp_path / "missing_ngspice.dll"))
    sess_missing = SimulationSession(c_sub, engine_mode="auto")
    assert sess_missing.effective_engine == "ngspice_unavailable"
    f_err = sess_missing.start()
    assert f_err.state == SimulationState.ERROR
    assert any(d.code == "ngspice_unavailable" for d in f_err.diagnostics)

    # Restore DLL discovery
    monkeypatch.delenv("OHMBENCH_NGSPICE_DLL", raising=False)
    if is_ngspice_available():
        sess_sub = SimulationSession(c_sub, engine_mode="auto")
        assert sess_sub.effective_engine == "ngspice"
        f_sub = sess_sub.start()
        assert f_sub.state == SimulationState.RUNNING
        assert f_sub.active_engine == "ngspice"
        assert f_sub.node_voltages["vout"] == pytest.approx(-3.0, abs=0.05)

        # Explicit ohmbench_live rejects spice_subckt cleanly
        sess_live = SimulationSession(c_sub, engine_mode="ohmbench_live")
        f_live_err = sess_live.start()
        assert f_live_err.state == SimulationState.ERROR

        # Live streaming into DSORingBuffer + process_dso_capture
        c_sine = Circuit()
        c_sine.add(Ground("GND", "0"))
        c_sine.add(ACVoltageSource("V1", "sig", "0", waveform="sine", amplitude=2.5, frequency=1000.0))
        c_sine.add(Resistor("R1", "sig", "out", resistance=1000.0))
        c_sine.add(Resistor("R2", "out", "0", resistance=1000.0))

        ring = DSORingBuffer(sec_per_div=5e-4)
        def _sink(blk) -> None:
            idx = blk.node_names.index("out")
            t_arr = blk.timestamps()
            v_arr = blk.data[:, idx]
            ring.append_block(t_arr, v_arr, np.zeros_like(v_arr), np.zeros_like(v_arr))

        import numpy as np

        sess_ng = SimulationSession(c_sine, engine_mode="ngspice")
        sess_ng.attach_scope_sink(_sink)
        sess_ng.set_timebase(5e-4, points_per_div=100)
        f_s = sess_ng.start()
        assert f_s.state == SimulationState.RUNNING
        for _ in range(15):
            sess_ng.step_chunk(steps=40, dt=sess_ng.dt)
        t_snap, c1_snap, c2_snap, ext_snap = ring.snapshot()
        assert len(t_snap) >= 300
        dso_state = DSOState()
        dso_state.running = True
        dso_state.horizontal.sec_per_div = 5e-4
        dso_state.trigger.level_v = 0.0
        dso_frame = process_dso_capture(t_snap, c1_snap, c2_snap, ext_snap, dso_state)
        assert dso_frame.ch1_measurements.v_pp == pytest.approx(2.5, abs=0.15)

    # 3. MainWindow 1024x768 command-bar engine selector + Solver Engine menu + Settings persistence
    app_dir = tmp_path / "ui_settings"
    win = MainWindow(settings=AppSettings(data_dir=app_dir))
    try:
        win.resize(1024, 768)
        win.show()
        qapp.processEvents()

        assert win.engine_combo.isVisible()
        assert win.speed_combo.isVisible()
        assert win.theme_combo.isVisible()
        assert "Engine:" in win.status_engine.text()
        assert len(win._engine_actions) == 3

        win.set_solver_engine_mode(SolverEngineMode.NGSPICE)
        qapp.processEvents()
        assert win.engine_combo.currentData() == "ngspice"
        assert win._engine_actions[SolverEngineMode.NGSPICE].isChecked()
        assert win.settings.get_solver_engine_mode() == "ngspice"

        win.set_solver_engine_mode(SolverEngineMode.AUTO)
        qapp.processEvents()
        assert win.engine_combo.currentData() == "auto"
        assert win._engine_actions[SolverEngineMode.AUTO].isChecked()
        assert win.settings.get_solver_engine_mode() == "auto"
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()


def test_r4_spice_subckt_parser_encryption_guard_and_importer_dialog(
    qapp: QApplication,
    isolated_user_data_dir: Path,
) -> None:
    """R4: Verify vendor .SUBCKT parser, PARAMS/helper bundling, encryption guard, dialog save, and SPICE export."""
    from circuitsim.components import CustomChip, DCVoltageSource, Ground, Resistor
    from circuitsim.dialogs.spice_subckt_dialog import ImportSpiceSubcktDialog
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_netlist import run_ngspice_op
    from circuitsim.io.chip_library import CustomChipLibrary
    from circuitsim.io.spice_export import export_to_spice_netlist
    from circuitsim.io.spice_subckt_importer import (
        EncryptedSpiceSubcktError,
        parse_spice_subcircuits,
        subckt_to_custom_chip_definition,
    )

    _ = (qapp, isolated_user_data_dir)

    vendor_lib = """
* Vendor dual-stage attenuator macromodel library
* connections: input, ground, output
.MODEL DCLAMP D (IS=1e-12 RS=1)
.SUBCKT VDIV_HELPER a b
Rhlp a b 10k
.ENDS VDIV_HELPER

* connections: IN, GND, OUT
.SUBCKT VATTEN2 1 2 3 PARAMS: SCALE=0.5
+ ; inline comment on continuation
Rtop 1 n_mid 10k
Xbot n_mid 2 VDIV_HELPER
Ebuf 3 2 VALUE = { V(n_mid, 2) * (1.0 / (SCALE + 0.5)) }
Dlim n_mid 3 DCLAMP
.ENDS VATTEN2
"""
    parsed = parse_spice_subcircuits(vendor_lib)
    names = [p.name for p in parsed]
    assert "VATTEN2" in names
    vatten = [p for p in parsed if p.name == "VATTEN2"][0]
    assert vatten.pins == ["1", "2", "3"]
    assert vatten.pin_descriptions["1"] == "IN"
    assert vatten.pin_descriptions["2"] == "GND"
    assert vatten.pin_descriptions["3"] == "OUT"
    assert "VDIV_HELPER" in vatten.body_text
    assert ".MODEL DCLAMP" in vatten.body_text
    assert "SCALE" in vatten.params

    # Encryption guard on vendor encrypted models
    for enc_payload in (
        "*ENCRYPTED\n.SUBCKT SECRET_IC 1 2 3\n* binary\n.ENDS",
        ".PROT FREELIB\n* proprietary block\n.UNPROT",
        "* $CDNENCSTART\n.SUBCKT ENC_OPA 1 2 3 4 5\n.ENDS",
    ):
        with pytest.raises(EncryptedSpiceSubcktError, match="Encrypted proprietary SPICE models"):
            parse_spice_subcircuits(enc_payload)

    # Programmatic ImportSpiceSubcktDialog test + persistence + SPICE export
    lib = CustomChipLibrary()
    dlg = ImportSpiceSubcktDialog(chip_library=lib)
    try:
        assert dlg.set_spice_text("*ENCRYPTED\n.SUBCKT LOCKED 1 2\n.ENDS") is False
        assert "Encrypted proprietary" in dlg.last_error
        assert not dlg.btn_save.isEnabled()

        simple_sub = """
* Dual-resistor precision gain divider (IN, GND, OUT)
.SUBCKT PRECDIV IN GND OUT
R1 IN OUT 10k
R2 OUT GND 10k
.ENDS PRECDIV
"""
        assert dlg.set_spice_text(simple_sub) is True
        assert dlg.btn_save.isEnabled()
        saved = dlg.save_to_library()
        assert saved is not None
        assert saved.backend == "spice_subckt"
        assert saved.spice_subckt_name == "PRECDIV"
        reloaded = CustomChipLibrary().get_chip(saved.chip_id)
        assert reloaded is not None
        assert reloaded.backend == "spice_subckt"
        assert reloaded.spice_pin_order == ["IN", "GND", "OUT"]

        c = Circuit()
        c.add(Ground("GND", "0"))
        c.add(DCVoltageSource("V1", "vin", "0", voltage=8.0))
        c.add(CustomChip("U1", reloaded, nodes=("vin", "0", "vout")))
        c.add(Resistor("RL", "vout", "0", resistance=100_000.0))

        exported = export_to_spice_netlist(c)
        assert ".SUBCKT PRECDIV IN GND OUT" in exported
        assert "XU1 vin 0 vout PRECDIV" in exported

        op = run_ngspice_op(c)
        assert abs(op.node_voltages["vout"] - (8.0 * (10_000.0 / 1.1) / (10_000.0 + 10_000.0 / 1.1))) < 0.05
    finally:
        dlg.close()

    # Check direct helper defaults too
    defn_direct = subckt_to_custom_chip_definition(vatten)
    assert defn_direct.backend == "spice_subckt"
    assert len(defn_direct.pins) == 3


def test_r4_builtin_spice_macromodel_chips_simulate_real_physics(
    isolated_user_data_dir: Path,
) -> None:
    """R4: Verify LM358_SPICE, LM7805_SPICE, and IRFZ44N_SPICE grid-snap geometry & live ngspice physics."""
    from circuitsim.canvas.symbol_geometry import build_custom_chip_metadata
    from circuitsim.components import CustomChip, DCVoltageSource, Ground, Resistor
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_netlist import run_ngspice_op
    from circuitsim.io.chip_library import CustomChipLibrary

    _ = isolated_user_data_dir
    lib = CustomChipLibrary()

    for cid in ("lm358_spice_5pin", "lm7805_spice_3pin", "irfz44n_spice_3pin"):
        defn = lib.get_chip(cid)
        assert defn is not None, f"Missing built-in SPICE chip {cid}"
        assert defn.backend == "spice_subckt"
        meta = build_custom_chip_metadata(defn)
        for term in meta.terminals:
            assert term.local_px[0] % 20 == 0
            assert term.local_px[1] % 20 == 0

    # 1. LM358_SPICE in non-inverting gain-of-2 (Vin = 2.0 V => Vout ≈ 4.0 V)
    lm358 = lib.get_chip("lm358_spice_5pin")
    assert lm358 is not None
    c_opamp = Circuit()
    c_opamp.add(Ground("GND", "0"))
    c_opamp.add(DCVoltageSource("VCC", "vcc", "0", voltage=12.0))
    c_opamp.add(DCVoltageSource("VIN", "vin", "0", voltage=2.0))
    # Pins: [IN+, IN-, V+, V-, OUT]
    c_opamp.add(CustomChip("U1", lm358, nodes=("vin", "vfb", "vcc", "0", "vout")))
    c_opamp.add(Resistor("RF", "vout", "vfb", resistance=10_000.0))
    c_opamp.add(Resistor("RG", "vfb", "0", resistance=10_000.0))
    c_opamp.add(Resistor("RL", "vout", "0", resistance=10_000.0))
    op_lm358 = run_ngspice_op(c_opamp)
    assert abs(op_lm358.node_voltages["vout"] - 4.0) < 0.05

    # 2. LM7805_SPICE +5V regulator: Vin=12V -> ~5.0V; Vin=6V (dropout) -> <4.5V
    lm7805 = lib.get_chip("lm7805_spice_3pin")
    assert lm7805 is not None
    for vin_val, check_fn in (
        (12.0, lambda vout: abs(vout - 5.0) < 0.05),
        (6.0, lambda vout: 3.5 < vout < 4.5),
    ):
        c_reg = Circuit()
        c_reg.add(Ground("GND", "0"))
        c_reg.add(DCVoltageSource("VIN", "vin", "0", voltage=vin_val))
        # Pins: [IN, GND, OUT]
        c_reg.add(CustomChip("U1", lm7805, nodes=("vin", "0", "vout")))
        c_reg.add(Resistor("RL", "vout", "0", resistance=100.0))
        op_reg = run_ngspice_op(c_reg)
        assert check_fn(op_reg.node_voltages["vout"]), f"Vin={vin_val} -> Vout={op_reg.node_voltages['vout']}"

    # 3. IRFZ44N_SPICE low-side NMOS switch (12V drain supply, 100 ohm load)
    irfz = lib.get_chip("irfz44n_spice_3pin")
    assert irfz is not None
    for vgs_val, expected_on in ((0.0, False), (10.0, True)):
        c_fet = Circuit()
        c_fet.add(Ground("GND", "0"))
        c_fet.add(DCVoltageSource("VDD", "vdd", "0", voltage=12.0))
        c_fet.add(DCVoltageSource("VGS", "vgate", "0", voltage=vgs_val))
        c_fet.add(Resistor("RD", "vdd", "vdrain", resistance=100.0))
        # Pins: [D, G, S]
        c_fet.add(CustomChip("Q1", irfz, nodes=("vdrain", "vgate", "0")))
        op_fet = run_ngspice_op(c_fet)
        vd = op_fet.node_voltages["vdrain"]
        if expected_on:
            assert vd < 0.2, f"Expected IRFZ44N ON at Vgs={vgs_val}V, got Vd={vd}"
        else:
            assert vd > 11.9, f"Expected IRFZ44N OFF at Vgs={vgs_val}V, got Vd={vd}"


def test_r5_spice_error_translator_maps_cryptic_errors_to_plain_english_diagnostics(
    qapp: QApplication,
    isolated_user_data_dir: Path,
) -> None:
    """R5: Verify plain-English ngspice error translator, live Problems panel wiring, and PyInstaller spec."""
    from circuitsim.app.main_window import MainWindow
    from circuitsim.components import (
        Capacitor,
        ChipPinSpec,
        CustomChip,
        CustomChipDefinition,
        DCVoltageSource,
        Ground,
        Resistor,
    )
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.ngspice_diagnostics import translate_ngspice_errors
    from circuitsim.engine.simulation_session import SimulationSession, SimulationState

    _ = isolated_user_data_dir

    # Synthetic circuit for node & component mapping context
    c_ctx = Circuit()
    c_ctx.add(Ground("GND", "0"))
    c_ctx.add(DCVoltageSource("V1", "vin", "0", voltage=5.0))
    c_ctx.add(DCVoltageSource("V2", "vin", "0", voltage=3.3))
    c_ctx.add(Capacitor("C1", "vin", "n_float", capacitance=100e-9))
    c_ctx.add(Resistor("R1", "n_float", "vout", resistance=1000.0))

    sp_nodes = {"vin": "vin", "n_float": "n_float", "vout": "vout"}
    sp_comps = {"v1": "V1", "v2": "V2", "c1": "C1", "r1": "R1", "x_u1": "U1"}

    # 1. Floating node / singular matrix
    d_float = translate_ngspice_errors(
        ["Warning: singular matrix:  check nodes n_float and n_float"],
        spice_to_ohm_node=sp_nodes,
        spice_to_ohm_component=sp_comps,
        circuit=c_ctx,
    )
    assert d_float and d_float[0].code == "ngspice_floating_node"
    assert "n_float" in d_float[0].nodes
    assert "C1" in d_float[0].component_names
    assert "Ground" in d_float[0].to_problem_diagnostic().message

    # 2. Voltage source loop
    d_loop = translate_ngspice_errors(
        ["Warning: singular matrix:  check nodes v1#branch and v2#branch"],
        spice_to_ohm_node=sp_nodes,
        spice_to_ohm_component=sp_comps,
        circuit=c_ctx,
    )
    assert d_loop and d_loop[0].code == "ngspice_voltage_loop"
    assert set(d_loop[0].component_names) >= {"V1", "V2"}

    # 3. Timestep too small
    d_ts = translate_ngspice_errors(
        ["doAnalyses: TRAN:  Timestep too small; time = 1.2e-05, timestep = 1.25e-18: trouble with x_u1:d1-instance"],
        spice_to_ohm_node=sp_nodes,
        spice_to_ohm_component=sp_comps,
        circuit=c_ctx,
    )
    assert d_ts and d_ts[0].code == "ngspice_timestep_too_small"
    assert "U1" in d_ts[0].component_names

    # 4. DC operating point convergence failure
    d_dc = translate_ngspice_errors(
        ["doAnalyses: Too many iterations without convergence"],
        spice_to_ohm_node=sp_nodes,
        spice_to_ohm_component=sp_comps,
        circuit=c_ctx,
    )
    assert d_dc and d_dc[0].code == "ngspice_dc_convergence"

    # 5. Missing subckt / model
    d_sub = translate_ngspice_errors(
        ["Error: unknown subckt: x_u1 vin 0 tl072_missing"],
        spice_to_ohm_node=sp_nodes,
        spice_to_ohm_component=sp_comps,
        circuit=c_ctx,
    )
    assert d_sub and d_sub[0].code == "ngspice_missing_model"
    assert "U1" in d_sub[0].component_names

    # 6. End-to-end live ngspice error -> SimulationSession ERROR frame -> ProblemsPanel
    broken_def = CustomChipDefinition(
        chip_id="broken_sub_2pin",
        name="BrokenSub",
        package_style="dip",
        pins=(ChipPinSpec(1, "IN", "left", 0), ChipPinSpec(2, "OUT", "right", 0)),
        backend="spice_subckt",
        spice_subckt_name="BROKEN_SUB",
        spice_subckt_text=".SUBCKT BROKEN_SUB IN OUT\nX1 IN OUT MISSING_HELPER\n.ENDS BROKEN_SUB",
        spice_pin_order=["IN", "OUT"],
    )
    c_bad = Circuit()
    c_bad.add(Ground("GND", "0"))
    c_bad.add(DCVoltageSource("V1", "vin", "0", voltage=5.0))
    c_bad.add(CustomChip("U1", broken_def, nodes=("vin", "vout")))
    c_bad.add(Resistor("RL", "vout", "0", resistance=10_000.0))

    sess = SimulationSession(c_bad, engine_mode="ngspice")
    err_frame = sess.start()
    assert err_frame.state == SimulationState.ERROR
    assert err_frame.diagnostics
    assert err_frame.diagnostics[0].code in ("ngspice_missing_model", "ngspice_execution_error")

    win = MainWindow()
    try:
        win.resize(1024, 768)
        win.show()
        win.refresh_diagnostics_display(err_frame.diagnostics)
        qapp.processEvents()
        assert win.problems_dock.panel.tree.topLevelItemCount() >= 1
        top_it = win.problems_dock.panel.tree.topLevelItem(0)
        assert top_it is not None
        assert "MISSING_HELPER" in top_it.text(1) or "Subcircuit" in top_it.text(1) or "SPICE" in top_it.text(1)
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()

    # 7. PyInstaller spec includes Phase R modules & compiles cleanly
    spec_path = Path("packaging/ohmbench.spec")
    spec_text = spec_path.read_text(encoding="utf-8")
    compile(spec_text, str(spec_path), "exec")
    for mod_name in (
        "circuitsim.engine.ngspice_driver",
        "circuitsim.engine.ngspice_netlist",
        "circuitsim.engine.ngspice_diagnostics",
        "circuitsim.io.spice_subckt_importer",
        "circuitsim.dialogs.spice_subckt_dialog",
    ):
        assert mod_name in spec_text


def test_r5b_1_ngspice_dso_streaming_is_phase_continuous_no_seam_jump(
    isolated_user_data_dir: Path,
) -> None:
    """R5b-1: Stream a 1 kHz sine wave via ngspice into DSORingBuffer with zero wrap seam cliffs."""
    import math
    import numpy as np

    from circuitsim.components import ACVoltageSource, Ground, Oscilloscope, Resistor
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.simulation_session import SimulationSession, SimulationState
    from circuitsim.scope.dso_engine import DSORingBuffer, DSOState, process_dso_capture

    _ = isolated_user_data_dir
    c = Circuit()
    c.add(Ground("GND", "0"))
    c.add(ACVoltageSource("V1", "vin", "0", waveform="sine", amplitude=10.0, frequency=1000.0))
    c.add(Resistor("R1", "vin", "0", resistance=1000.0))
    c.add(Oscilloscope("OSC1", "vin", "0", "0", "0"))

    sess = SimulationSession(c, engine_mode="ngspice")
    sec_per_div = 200e-6  # 2.4 ms span; 2x span = 4.8 ms (non-integer cycles previously tore seams)
    step_dt = sess.set_timebase(sec_per_div, points_per_div=100)

    ring = DSORingBuffer(capacity=65536, sec_per_div=sec_per_div)

    def _on_block(blk) -> None:
        t_arr = blk.timestamps()
        v1 = blk.column("vin")
        z = np.zeros_like(t_arr)
        ring.append_chunk(t_arr, v1, z, z)

    sess.attach_scope_sink(_on_block)
    frame0 = sess.start()
    assert frame0.state == SimulationState.RUNNING

    # Stream > 30 ms of consecutive bursts across many wrap boundaries
    n_chunks = 60
    steps_per_chunk = int(round(0.0005 / step_dt))
    for _ in range(n_chunks):
        sess.step_chunk(steps=steps_per_chunk, dt=step_dt)

    t_all, c1_all, c2_all, ext_all = ring.snapshot()
    assert len(t_all) >= 2000
    assert np.all(np.diff(t_all) > 0.0)

    max_step_dv = float(np.max(np.abs(np.diff(c1_all))))
    theoretical_max_dv = 2.0 * math.pi * 1000.0 * 10.0 * step_dt
    assert max_step_dv < 1.5 * theoretical_max_dv, (
        f"Phase seam jump detected in ngspice DSO stream: max_dv={max_step_dv:.4f} V vs {theoretical_max_dv:.4f} V/step"
    )

    dso_state = DSOState()
    dso_state.horizontal.sec_per_div = sec_per_div
    dso_state.ch1.volts_per_div = 5.0
    dso_frame = process_dso_capture(t_all, c1_all, c2_all, ext_all, dso_state, live_streaming=True)
    assert dso_frame.ch1_meas.v_pp > 18.0


def test_r5b_2_lm358_spice_zero_crossing_detector_auto_elevates_and_outputs_square_wave(
    qapp: QApplication,
    isolated_user_data_dir: Path,
) -> None:
    """R5b-2: LM358_SPICE auto-elevates to ngspice and turns 1 kHz 10 Vpk sine into >15 Vpp square wave."""
    import numpy as np
    from PySide6.QtCore import QPointF

    from circuitsim.app.main_window import MainWindow
    from circuitsim.components import ACVoltageSource, CustomChip, DCVoltageSource, Ground, Oscilloscope, Resistor
    from circuitsim.engine.netlist import Circuit
    from circuitsim.engine.simulation_session import (
        SimulationSession,
        SimulationState,
        SolverEngineMode,
        circuit_requires_ngspice,
    )
    from circuitsim.io.chip_library import CustomChipLibrary
    from circuitsim.scope.dso_engine import DSORingBuffer

    _ = isolated_user_data_dir
    lib = CustomChipLibrary()
    lm358 = lib.get_chip("lm358_spice_5pin")
    assert lm358 is not None

    # Exact zero-crossing detector: V+=+12V, V-=-12V, IN+=10V 1kHz AC, IN-=GND, OUT -> 1k to GND
    c = Circuit()
    c.add(Ground("GND", "0"))
    c.add(DCVoltageSource("VP", "vcc", "0", voltage=12.0))
    c.add(DCVoltageSource("VN", "vee", "0", voltage=-12.0))
    c.add(ACVoltageSource("VAC1", "vin", "0", waveform="sine", amplitude=10.0, frequency=1000.0))
    c.add(CustomChip("U1", lm358, nodes=("vin", "0", "vcc", "vee", "vout")))
    c.add(Resistor("RL", "vout", "0", resistance=1000.0))
    c.add(Oscilloscope("OSC1", "vin", "vout", "0", "0"))

    assert circuit_requires_ngspice(c) is True
    sess = SimulationSession(c, engine_mode=SolverEngineMode.AUTO)
    assert sess.effective_engine == "ngspice"

    ring = DSORingBuffer(capacity=65536, sec_per_div=500e-6)
    step_dt = sess.set_timebase(500e-6, points_per_div=100)

    def _on_block(blk) -> None:
        t_arr = blk.timestamps()
        z = np.zeros_like(t_arr)
        ring.append_chunk(t_arr, blk.column("vin"), blk.column("vout"), z)

    sess.attach_scope_sink(_on_block)
    frame = sess.start()
    assert frame.state == SimulationState.RUNNING
    assert frame.active_engine == "ngspice"

    for _ in range(12):
        sess.step_chunk(steps=100, dt=step_dt)

    _t, _c1, c2_out, _ext = ring.snapshot()
    # Skip initial settling half-cycle if needed and verify rail-to-rail square wave swing
    steady_out = c2_out[len(c2_out) // 3 :]
    v_pp = float(np.ptp(steady_out))
    assert v_pp > 15.0, f"Expected LM358_SPICE Vpp > 15 V, got {v_pp:.3f} V"
    assert float(np.max(steady_out)) > 8.0
    assert float(np.min(steady_out)) < -8.0

    # Also verify MainWindow status badge reads placed LM358_SPICE cleanly in AUTO mode
    win = MainWindow()
    try:
        win.set_solver_engine_mode(SolverEngineMode.AUTO, persist=False)
        win.circuit_scene.place_new_component("chip:lm358_spice_5pin", QPointF(0, 0))
        win._update_status_engine_label()
        qapp.processEvents()
        assert "ngspice" in win.status_engine.text().lower(), win.status_engine.text()
    finally:
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()


def test_r5b_3_circuit_doctor_zero_floating_errors_on_spice_subckt_chips(
    isolated_user_data_dir: Path,
) -> None:
    """R5b-3: Circuit Doctor & validate_topology emit zero floating errors on LM358/LM7805/IRFZ44N."""
    from circuitsim.components import ACVoltageSource, CustomChip, DCVoltageSource, Ground, Resistor
    from circuitsim.engine.circuit_doctor import run_circuit_doctor
    from circuitsim.engine.netlist import Circuit
    from circuitsim.io.chip_library import CustomChipLibrary

    _ = isolated_user_data_dir
    lib = CustomChipLibrary()

    lm358 = lib.get_chip("lm358_spice_5pin")
    lm7805 = lib.get_chip("lm7805_spice_3pin")
    irfz = lib.get_chip("irfz44n_spice_3pin")
    assert lm358 is not None and lm7805 is not None and irfz is not None

    # 1. LM358_SPICE zero-crossing detector with NO extra bleeder resistors
    c1 = Circuit()
    c1.add(Ground("GND", "0"))
    c1.add(DCVoltageSource("VP", "vcc", "0", voltage=12.0))
    c1.add(DCVoltageSource("VN", "vee", "0", voltage=-12.0))
    c1.add(ACVoltageSource("VAC1", "vin", "0", waveform="sine", amplitude=10.0, frequency=1000.0))
    c1.add(CustomChip("U1", lm358, nodes=("vin", "0", "vcc", "vee", "vout")))
    c1.add(Resistor("RL", "vout", "0", resistance=1000.0))
    assert [w for w in c1.validate_topology() if "float" in w.code.lower()] == []
    assert [f for f in run_circuit_doctor(c1) if "float" in f.code.lower()] == []

    # 2. LM7805_SPICE regulator without extra bleeders
    c2 = Circuit()
    c2.add(Ground("GND", "0"))
    c2.add(DCVoltageSource("V1", "vin", "0", voltage=12.0))
    c2.add(CustomChip("U1", lm7805, nodes=("vin", "0", "vout")))
    c2.add(Resistor("RL", "vout", "0", resistance=100.0))
    assert c2.validate_topology() == []
    assert run_circuit_doctor(c2) == []

    # 3. IRFZ44N_SPICE low-side switch
    c3 = Circuit()
    c3.add(Ground("GND", "0"))
    c3.add(DCVoltageSource("VDD", "vdd", "0", voltage=12.0))
    c3.add(DCVoltageSource("VGS", "vgate", "0", voltage=10.0))
    c3.add(Resistor("RD", "vdd", "vdrain", resistance=100.0))
    c3.add(CustomChip("Q1", irfz, nodes=("vdrain", "vgate", "0")))
    assert c3.validate_topology() == []
    assert run_circuit_doctor(c3) == []


def test_r5b_4_editing_spice_chip_while_running_stops_sim_cleanly_without_crash(
    qapp: QApplication,
    isolated_user_data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R5b-4: Double-clicking or editing a SPICE chip while running stops simulation cleanly & opens SPICE editor."""
    import time
    from PySide6.QtCore import QEventLoop, QPointF, QTimer
    from PySide6.QtWidgets import QDialog

    from circuitsim.app.main_window import MainWindow
    from circuitsim.dialogs.spice_subckt_dialog import ImportSpiceSubcktDialog
    from circuitsim.engine.simulation_session import SimulationState, SolverEngineMode

    _ = isolated_user_data_dir
    win = MainWindow()
    try:
        win.resize(1024, 768)
        win.show()
        win.set_solver_engine_mode(SolverEngineMode.AUTO, persist=False)

        scene = win.circuit_scene
        v1 = scene.place_new_component("dc_voltage", QPointF(-200, 0), rotation_deg=90)
        v1.component.dc_voltage = 12.0
        gnd = scene.place_new_component("ground", QPointF(-200, 80))
        u1 = scene.place_new_component("chip:lm7805_spice_3pin", QPointF(0, 0))
        r1 = scene.place_new_component("resistor", QPointF(200, 0), rotation_deg=90)
        assert v1 is not None and gnd is not None and u1 is not None and r1 is not None

        vt = v1.terminal_scene_positions_px()
        gt = gnd.terminal_scene_positions_px()
        ut = u1.terminal_scene_positions_px()
        rt = r1.terminal_scene_positions_px()

        # LM7805 pins: "1"=IN, "2"=GND, "3"=OUT — route strictly orthogonal wires
        def _ortho(p1, p2):
            return [p1, p2] if (p1[0] == p2[0] or p1[1] == p2[1]) else [p1, (p2[0], p1[1]), p2]

        scene.add_wire(_ortho(vt["pos"], ut["1"]))
        scene.add_wire(_ortho(vt["neg"], gt["gnd"]))
        scene.add_wire(_ortho(ut["2"], gt["gnd"]))
        scene.add_wire(_ortho(ut["3"], rt["a"]))
        scene.add_wire(_ortho(rt["b"], gt["gnd"]))
        assert len(scene.extract_connectivity_result().circuit.components) >= 4

        win.start_simulation()
        deadline = time.monotonic() + 2.5
        while win._sim_state == SimulationState.STOPPED and time.monotonic() < deadline:
            loop = QEventLoop()
            QTimer.singleShot(25, loop.quit)
            loop.exec()
            qapp.processEvents()
        assert win._sim_state == SimulationState.RUNNING, f"state={win._sim_state}, err={win._last_error_reason!r}"

        opened_defs: list[object] = []

        def _fake_exec(self_dlg) -> int:
            opened_defs.append(self_dlg._initial_definition)
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr(ImportSpiceSubcktDialog, "exec", _fake_exec)

        # Trigger chip edit while simulation is actively running (both view double-click & MainWindow API)
        assert win.circuit_view._open_chip_editor_for_item(u1) is True
        qapp.processEvents()

        assert win._sim_state == SimulationState.STOPPED
        assert "Simulation stopped for chip editing" in win.statusBar().currentMessage()
        assert win._chip_edit_stack == []
        assert len(opened_defs) == 1
        assert getattr(opened_defs[0], "chip_id", "") == "lm7805_spice_3pin"

        # Restart and call enter_chip_edit_mode directly while running — must also stop + open SPICE editor
        win.start_simulation()
        deadline2 = time.monotonic() + 2.5
        while win._sim_state == SimulationState.STOPPED and time.monotonic() < deadline2:
            loop2 = QEventLoop()
            QTimer.singleShot(25, loop2.quit)
            loop2.exec()
            qapp.processEvents()
        assert win._sim_state == SimulationState.RUNNING, f"state={win._sim_state}, err={win._last_error_reason!r}"

        win.enter_chip_edit_mode(u1.component.definition)
        qapp.processEvents()
        assert win._sim_state == SimulationState.STOPPED
        assert win._chip_edit_stack == []
        assert len(opened_defs) == 2
    finally:
        win.stop_simulation(wait=True)
        win.circuit_scene.undo_stack.setClean()
        win._is_closing = True
        win.close()
        qapp.processEvents()


def test_r5b_5_narrow_custom_chips_have_non_overlapping_pin_and_title_rects(
    qapp: QApplication,
    isolated_user_data_dir: Path,
) -> None:
    """R5b-5: LM7805_SPICE and LM358_SPICE paint cleanly with zero intersection between title, SPICE badge, and pins."""
    from PySide6.QtGui import QFontMetrics, QImage, QPainter
    from PySide6.QtWidgets import QStyleOptionGraphicsItem

    from circuitsim.app.themes import ThemeMode
    from circuitsim.canvas.component_item import ComponentItem
    from circuitsim.canvas.symbol_renderer import SymbolLibrary
    from circuitsim.components import CustomChip
    from circuitsim.io.chip_library import CustomChipLibrary

    _ = (qapp, isolated_user_data_dir)
    lib = CustomChipLibrary()
    sym = SymbolLibrary()

    for cid in ("lm7805_spice_3pin", "lm358_spice_5pin"):
        defn = lib.get_chip(cid)
        assert defn is not None
        chip = CustomChip("U1", defn)
        for theme in (ThemeMode.DARK, ThemeMode.LIGHT):
            item = ComponentItem(chip, sym, theme=theme)
            for term in item.metadata.terminals:
                assert term.local_px[0] % 20 == 0
                assert term.local_px[1] % 20 == 0

            pin_entries, title_rect, badge_rect = item._compute_custom_chip_label_rects(chip)
            assert badge_rect is not None
            assert not title_rect.intersects(badge_rect)
            for pin_rect, _align, _lbl in pin_entries:
                assert not pin_rect.intersects(title_rect), (
                    f"{cid} title_rect {title_rect} overlaps pin_rect {pin_rect}"
                )
                assert not pin_rect.intersects(badge_rect), (
                    f"{cid} badge_rect {badge_rect} overlaps pin_rect {pin_rect}"
                )

            img = QImage(320, 220, QImage.Format.Format_ARGB32)
            img.fill(0)
            painter = QPainter(img)
            try:
                painter.translate(160.0, 110.0)
                item.paint(painter, QStyleOptionGraphicsItem(), None)
                fm = QFontMetrics(painter.font())
                _ = fm
            finally:
                painter.end()

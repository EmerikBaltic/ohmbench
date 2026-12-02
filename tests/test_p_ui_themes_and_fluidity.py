"""Phase P regression suite: LU-cached linear solver, 60 FPS timers & DSO phosphor, 6-theme engine (incl. Classic LTspice), icon command bar, smart inspector & two-tier grid."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_p0_phase_p_scaffolding(qapp: QApplication) -> None:
    """P0: Verify offscreen Qt scaffolding is active on the Phase P suite."""
    assert qapp is not None


def test_p1_lu_cache_exact_match_invalidation_and_speed() -> None:
    """P1: Cached LU linear transient matches uncached to <1e-10 V, invalidates on switch/dt, bypasses NL."""
    import time

    from circuitsim.components import (
        ACVoltageSource,
        Capacitor,
        Diode,
        Ground,
        Inductor,
        Resistor,
        Switch,
    )
    from circuitsim.engine import Circuit, MNASolver

    def _build_linear_rlc() -> tuple[Circuit, Switch]:
        circ = Circuit()
        circ.add(ACVoltageSource("V1", "in", "0", amplitude=5.0, frequency=10000.0))
        sw = Switch("SW1", "in", "sw_out", closed=True)
        circ.add(sw)
        circ.add(Resistor("R1", "sw_out", "mid", resistance=220.0))
        circ.add(Inductor("L1", "mid", "out", inductance=1e-3, dcr=5.0))
        circ.add(Capacitor("C1", "out", "0", capacitance=100e-9, esr=0.5))
        circ.add(Resistor("R2", "out", "0", resistance=1000.0))
        circ.add(Ground("G1", "0"))
        return circ, sw

    c_cached, sw_cached = _build_linear_rlc()
    c_ref, sw_ref = _build_linear_rlc()
    s_cached = MNASolver(c_cached)
    s_ref = MNASolver(c_ref)
    s_ref.use_lu_cache = False

    dt = 2e-6
    max_diff = 0.0
    for _ in range(500):
        r_c = s_cached.step_transient(dt)
        r_u = s_ref.step_transient(dt)
        for node, v_u in r_u.node_voltages.items():
            max_diff = max(max_diff, abs(r_c.node_voltages[node] - v_u))

    assert max_diff < 1e-10, f"Cached LU drifted by {max_diff} V"
    assert s_cached.lu_cache_hits >= 490
    assert s_ref.lu_cache_hits == 0

    # Invalidation on switch toggle
    misses_before_sw = s_cached.lu_cache_misses
    sw_cached.toggle()
    sw_ref.toggle()
    for _ in range(10):
        r_c = s_cached.step_transient(dt)
        r_u = s_ref.step_transient(dt)
        for node, v_u in r_u.node_voltages.items():
            assert abs(r_c.node_voltages[node] - v_u) < 1e-10
    assert s_cached.lu_cache_misses > misses_before_sw

    # Invalidation on dt change
    misses_before_dt = s_cached.lu_cache_misses
    dt2 = 4e-6
    for _ in range(10):
        r_c = s_cached.step_transient(dt2)
        r_u = s_ref.step_transient(dt2)
        for node, v_u in r_u.node_voltages.items():
            assert abs(r_c.node_voltages[node] - v_u) < 1e-10
    assert s_cached.lu_cache_misses > misses_before_dt

    # Explicit invalidate_lu_cache()
    misses_before_inv = s_cached.lu_cache_misses
    s_cached.invalidate_lu_cache()
    r_c = s_cached.step_transient(dt2)
    r_u = s_ref.step_transient(dt2)
    assert abs(r_c.node_voltages["out"] - r_u.node_voltages["out"]) < 1e-10
    assert s_cached.lu_cache_misses == misses_before_inv + 1

    # Speed benchmark on 2000 linear transient steps
    c_bench_c, _ = _build_linear_rlc()
    c_bench_u, _ = _build_linear_rlc()
    sb_c = MNASolver(c_bench_c)
    sb_u = MNASolver(c_bench_u)
    sb_u.use_lu_cache = False
    t0 = time.perf_counter()
    for _ in range(2000):
        sb_c.step_transient(dt)
    t_cached = max(1e-9, time.perf_counter() - t0)
    t1 = time.perf_counter()
    for _ in range(2000):
        sb_u.step_transient(dt)
    t_uncached = time.perf_counter() - t1
    speedup = t_uncached / t_cached
    print(f"[P1 benchmark] 2000 steps: cached={t_cached:.4f}s, uncached={t_uncached:.4f}s, speedup={speedup:.2f}x")
    assert speedup > 1.5, f"Expected substantial LU cache speedup, got {speedup:.2f}x"

    # Nonlinear diode rectifier bypasses static linear LU cache safely
    def _build_rectifier() -> Circuit:
        circ = Circuit()
        circ.add(ACVoltageSource("V1", "in", "0", amplitude=10.0, frequency=1000.0))
        circ.add(Diode("D1", "in", "out"))
        circ.add(Resistor("RL", "out", "0", resistance=1000.0))
        circ.add(Capacitor("CF", "out", "0", capacitance=10e-6))
        circ.add(Ground("G1", "0"))
        return circ

    s_nl_c = MNASolver(_build_rectifier())
    s_nl_u = MNASolver(_build_rectifier())
    s_nl_u.use_lu_cache = False
    for _ in range(80):
        rn_c = s_nl_c.step_transient(2e-5)
        rn_u = s_nl_u.step_transient(2e-5)
        assert abs(rn_c.node_voltages["out"] - rn_u.node_voltages["out"]) < 1e-10
    assert s_nl_c.lu_cache_hits == 0


def test_p1_precise_timers_and_dso_phosphor_persistence(qapp: QApplication) -> None:
    """P1: PreciseTimer on DSO & sim_worker + DPO phosphor persistence painting and menu toggle."""
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage

    from circuitsim.app.dso_panel import DSOOscilloscopeDialog
    from circuitsim.app.sim_worker import SimulationWorkerController
    from circuitsim.components.oscilloscope import Oscilloscope

    ctrl = SimulationWorkerController()
    try:
        worker_timer = ctrl._worker._ensure_timer()
        assert worker_timer.timerType() == Qt.TimerType.PreciseTimer
        assert worker_timer.interval() == 16
    finally:
        ctrl.shutdown()

    osc = Oscilloscope("OSC1")
    dlg = DSOOscilloscopeDialog(osc)
    try:
        assert dlg._refresh_timer.timerType() == Qt.TimerType.PreciseTimer
        assert dlg._refresh_timer.interval() == 16
        assert dlg.state.display.persistence is True

        dlg.resize(980, 620)
        dlg.show()
        qapp.processEvents()

        t = np.linspace(0.0, 0.06, 600, endpoint=False)
        for frame_idx in range(5):
            phase = frame_idx * 0.4
            c1 = 3.0 * np.sin(2.0 * np.pi * 100.0 * t + phase)
            c2 = 1.5 * np.cos(2.0 * np.pi * 100.0 * t + phase)
            dlg.load_ring_buffer(t, c1, c2)
            _ = dlg.latest_frame
            dlg.screen_widget.resize(620, 400)
            img = QImage(dlg.screen_widget.size(), QImage.Format.Format_ARGB32)
            img.fill(QColor("#0F172A"))
            dlg.screen_widget.render(img)
            qapp.processEvents()

        assert len(dlg.screen_widget._phosphor_history) >= 2

        dlg.btn_display.click()
        menu_dict = dict(dlg.screen_widget.menu_rows)
        assert menu_dict.get("Persistence") == "ON"
        dlg.softkey_buttons[1].click()
        assert dlg.state.display.persistence is False
        assert dict(dlg.screen_widget.menu_rows).get("Persistence") == "OFF"
        assert len(dlg.screen_widget._phosphor_history) == 0
        dlg.softkey_buttons[1].click()
        assert dlg.state.display.persistence is True
    finally:
        dlg.close()
        qapp.processEvents()

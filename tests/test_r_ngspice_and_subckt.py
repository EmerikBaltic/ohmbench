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

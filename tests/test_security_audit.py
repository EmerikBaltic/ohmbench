"""Security regression tests for Pre-v0.2.0 hardening across SPICE, MCU, paths, DLLs, parser & CSV."""

from __future__ import annotations

import os
from pathlib import Path
import struct
import sys
import numpy as np
import pytest

from circuitsim.app.crash_handler import format_crash_report
from circuitsim.components import (
    ChipPinSpec,
    CustomChip,
    CustomChipDefinition,
    Ground,
    MCUBlock,
    Resistor,
)
from circuitsim.components.custom_chip import slugify_chip_id
from circuitsim.components.mcu import (
    DEFAULT_STARTER_CODE,
    MCUCodeSecurityError,
    compile_firmware_code,
)
from circuitsim.components.part_database import PartDatabase, PartRecord
from circuitsim.dialogs.value_parser import parse_engineering_expression
from circuitsim.engine import ngspice_driver
from circuitsim.engine.netlist import Circuit
from circuitsim.engine.ngspice_analyses import (
    AnalysisResult,
    TraceSeries,
    export_analysis_result_csv,
)
from circuitsim.engine.ngspice_driver import NgspiceDriver
from circuitsim.engine.ngspice_netlist import compile_circuit_to_ngspice
from circuitsim.engine.spice_security import (
    SpiceSecurityError,
    validate_spice_subckt_text,
)
from circuitsim.io.bom import BOMRow, bom_to_csv
from circuitsim.io.bom_export import BOMLineItem, BOMReport, export_bom_csv, export_bom_csv_simple
from circuitsim.io.chip_library import CustomChipLibrary
from circuitsim.io.spice_export import export_to_spice_netlist
from circuitsim.io.spice_subckt_importer import parse_spice_subcircuits
from circuitsim.io.wav_signal import MAX_WAV_FRAMES, load_wav_samples


# ---------------------------------------------------------------------------
# 1. SPICE & .SUBCKT Injection Hardening (CRITICAL C-2)
# ---------------------------------------------------------------------------

_MALICIOUS_SUBCKTS: tuple[str, ...] = (
    ".SUBCKT BAD a b\nR1 a b 1k\n.control\nshell calc.exe\n.endc\n.ENDS BAD",
    ".SUBCKT BAD a b\n.include C:\\Windows\\win.ini\nR1 a b 1k\n.ENDS BAD",
    ".SUBCKT BAD a b\n.lib /etc/passwd\nR1 a b 1k\n.ENDS BAD",
    ".SUBCKT BAD a b\nR1 a b 1k\nwrdata C:\\temp\\leak.txt v(a)\n.ENDS BAD",
    ".SUBCKT BAD a b\nR1 a b 1k\nshell whoami\n.ENDS BAD",
    ".SUBCKT BAD a b\nR1 a b `whoami`\n.ENDS BAD",
)


@pytest.mark.parametrize("payload", _MALICIOUS_SUBCKTS)
def test_spice_subckt_importer_rejects_injection(payload: str) -> None:
    with pytest.raises(SpiceSecurityError):
        parse_spice_subcircuits(payload)


@pytest.mark.parametrize("payload", _MALICIOUS_SUBCKTS)
def test_compile_and_export_reject_malicious_spice_subckt(payload: str) -> None:
    defn = CustomChipDefinition(
        chip_id="bad_spice",
        name="BAD_SPICE",
        backend="spice_subckt",
        spice_subckt_name="BAD",
        spice_subckt_text=payload,
        pins=(ChipPinSpec(1, "A", "left", 0), ChipPinSpec(2, "B", "right", 0)),
    )
    chip = CustomChip("U1", definition=defn, nodes=("n1", "0"))
    circ = Circuit()
    circ.add(Ground("GND1", "0"))
    circ.add(chip)

    with pytest.raises(SpiceSecurityError):
        compile_circuit_to_ngspice(circ)
    with pytest.raises(SpiceSecurityError):
        export_to_spice_netlist(circ)


@pytest.mark.parametrize(
    "bad_cmd",
    (
        "shell calc",
        "op; shell echo pwn",
        "wrdata leak.txt v(1)",
        "op\nshell calc",
        "save out.raw",
        "write out.raw",
        "source C:\\Windows\\win.ini",
        "codemodel evil.cm",
        "cd C:\\",
    ),
)
def test_ngspice_driver_run_deck_rejects_unsafe_commands(bad_cmd: str) -> None:
    drv = NgspiceDriver(library_path=Path(__file__))  # Never reaches DLL load if rejected first
    with pytest.raises(SpiceSecurityError):
        drv.run_deck(["* benign", "V1 1 0 DC 5", "R1 1 0 1k", ".end"], bad_cmd)


def test_ngspice_driver_run_deck_rejects_unsafe_deck_lines() -> None:
    drv = NgspiceDriver(library_path=Path(__file__))
    with pytest.raises(SpiceSecurityError):
        drv.run_deck(
            ["* evil", "V1 1 0 DC 5", ".control", "shell calc", ".endc", ".end"],
            "op",
        )


def test_newline_injection_in_title_and_names_collapsed_safely() -> None:
    circ = Circuit()
    circ.add(Ground("GND1", "0"))
    circ.add(Resistor("R1\n.control\nshell calc\n.endc", "n1", "0", resistance=1000.0))

    evil_title = "My Circuit\n.control\nshell calc\n.endc"
    compiled = compile_circuit_to_ngspice(circ, title=evil_title)
    exported = export_to_spice_netlist(circ, title=evil_title)

    for deck_text in (compiled.text, exported):
        lines_lower = [ln.strip().lower() for ln in deck_text.splitlines()]
        assert ".control" not in lines_lower
        assert not any(ln.startswith("shell") for ln in lines_lower)


def test_valid_builtin_spice_chips_and_cd_capacitor_pass_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))
    lib = CustomChipLibrary(user_dir=tmp_path / "chips")
    for chip_id in ("lm358_spice_5pin", "lm7805_spice_3pin", "irfz44n_spice_3pin"):
        defn = lib.get_chip(chip_id)
        assert defn is not None
        validate_spice_subckt_text(defn.spice_subckt_text, context=chip_id)

    # Vendor MOSFET subcircuits commonly use `CD` for drain capacitance — must stay valid.
    mos_subckt = ".SUBCKT FET_DEV d g s\nCD d s 10p\nRGS g s 1G\n.ENDS FET_DEV"
    parsed = parse_spice_subcircuits(mos_subckt)
    assert len(parsed) == 1
    assert parsed[0].name == "FET_DEV"


# ---------------------------------------------------------------------------
# 2. MCUBlock AST & Execution Sandbox (CRITICAL C-1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "evil_code",
    (
        "import os\nos.system('echo pwn')",
        "from subprocess import Popen\nPopen(['calc'])",
        "__import__('os').system('echo pwn')",
        "open('pwned.txt', 'w').write('x')",
        "().__class__.__mro__[1].__subclasses__()",
        "x = '{0.__class__}'.format(mcu)",
        "x = mcu._source_mcu",
        "eval('1+1')",
        "exec('x=1')",
        "class Hack:\n    pass",
        "with mcu.user_state as s:\n    pass",
        "globals()['__builtins__']",
    ),
)
def test_mcu_firmware_blocks_dangerous_code(evil_code: str) -> None:
    with pytest.raises(MCUCodeSecurityError):
        compile_firmware_code(evil_code)

    # Loading an untrusted circuit must not crash or execute malicious code.
    mcu = MCUBlock("U1", code=evil_code)
    assert mcu._compiled_code is None
    assert mcu._code_error is not None and "SecurityError" in mcu._code_error
    assert mcu.evaluate_firmware({"U1_A0": 2.5}, 0.01, 1e-3) is False


def test_mcu_sandbox_allows_starter_and_legitimate_firmware() -> None:
    assert compile_firmware_code(DEFAULT_STARTER_CODE) is not None

    mcu = MCUBlock("U1", code=DEFAULT_STARTER_CODE)
    assert mcu._code_error is None
    changed = mcu.evaluate_firmware({"U1_A0": 4.0}, 0.001, 1e-4)
    assert changed is True
    assert mcu.drive_voltage("D0") > 4.5
    assert any("A0=" in entry for entry in mcu.serial_log)

    math_script = (
        "val = math.sin(2.0 * math.pi * 100.0 * t)\n"
        "mcu.digital_write('D0', val >= 0.0)\n"
    )
    assert compile_firmware_code(math_script) is not None
    mcu2 = MCUBlock("U2", code=math_script)
    mcu2.evaluate_firmware({}, 0.001, 1e-4)
    assert mcu2._code_error is None
    assert mcu2.drive_voltage("D0") > 4.5


# ---------------------------------------------------------------------------
# 3. Path Traversal, Windows Reserved Names & WAV Bounds (HIGH H-2)
# ---------------------------------------------------------------------------


def test_slugify_guards_windows_reserved_names() -> None:
    assert slugify_chip_id("CON") == "chip_con"
    assert slugify_chip_id("NUL") == "chip_nul"
    assert slugify_chip_id("com1") == "chip_com1"
    assert slugify_chip_id("LPT9") == "chip_lpt9"


@pytest.mark.parametrize(
    "bad_id",
    ("../evil", "..\\evil", "C:\\evil", "sub/evil", "con", "NUL", "com1", "lpt3"),
)
def test_chip_library_rejects_traversal_and_reserved_ids(
    bad_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))
    lib = CustomChipLibrary(user_dir=tmp_path / "chips")

    bad_def = CustomChipDefinition(
        chip_id=bad_id,
        name="TestChip",
        pins=(ChipPinSpec(1, "A", "left", 0), ChipPinSpec(2, "B", "right", 0)),
    )
    # Construction-time slugification already neutralizes traversal & reserved device names
    assert "/" not in bad_def.chip_id and "\\" not in bad_def.chip_id and ".." not in bad_def.chip_id
    assert bad_def.chip_id.lower() not in {"con", "nul", "com1", "lpt3"}

    # Even if chip_id is mutated post-construction, save_user_chip and delete_user_chip must reject it
    bad_def.chip_id = bad_id
    with pytest.raises(ValueError):
        lib.save_user_chip(bad_def)
    with pytest.raises(ValueError):
        lib.delete_user_chip(bad_id)


@pytest.mark.parametrize("bad_pack", ("../../evil", "..\\evil", "C:\\evil.json", "CON", "NUL.json", "com2"))
def test_part_database_rejects_traversal_and_reserved_packs(
    bad_pack: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OHMBENCH_USER_DATA_DIR", str(tmp_path / "user_data"))
    db = PartDatabase(user_dir=tmp_path / "parts")
    rec = PartRecord(part_number="R_TEST", component_type="resistor", parameters={"resistance": 1000.0})
    with pytest.raises(ValueError):
        db.save_user_parts_batch([rec], pack_name=bad_pack)


def test_wav_loader_rejects_excessive_frame_header(tmp_path: Path) -> None:
    wav_path = tmp_path / "huge.wav"
    # Craft valid 44-byte RIFF/WAVE PCM header claiming 200M frames (> MAX_WAV_FRAMES) without allocating RAM.
    n_channels = 1
    sampwidth = 2
    framerate = 44100
    claimed_frames = MAX_WAV_FRAMES + 1_000_000
    data_bytes = claimed_frames * n_channels * sampwidth
    riff_size = 36 + min(data_bytes, 0x7FFF_FFFF - 36)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        riff_size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        n_channels,
        framerate,
        framerate * n_channels * sampwidth,
        n_channels * sampwidth,
        sampwidth * 8,
        b"data",
        data_bytes,
    )
    wav_path.write_bytes(header)
    with pytest.raises(ValueError, match="maximum supported"):
        load_wav_samples(wav_path)


# ---------------------------------------------------------------------------
# 4. DLL Search-Order / Hijacking Guard (HIGH H-1)
# ---------------------------------------------------------------------------


def test_ngspice_library_discovery_ignores_relative_override_and_cwd_decoy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    decoy = tmp_path / "ngspice.dll"
    decoy.write_bytes(b"MZ_FAKE_DECOY")
    monkeypatch.chdir(tmp_path)

    # Relative OHMBENCH_NGSPICE_DLL must never resolve against CWD
    monkeypatch.setenv("OHMBENCH_NGSPICE_DLL", "ngspice.dll")
    assert ngspice_driver.find_ngspice_library() is None

    # Even without resource roots, CWD decoy on Windows must never be picked up
    monkeypatch.delenv("OHMBENCH_NGSPICE_DLL", raising=False)
    monkeypatch.setattr(ngspice_driver, "_resource_roots", lambda: ())
    if sys.platform == "win32":
        found = ngspice_driver.find_ngspice_library()
        if found is not None:
            assert found.resolve() != decoy.resolve()


# ---------------------------------------------------------------------------
# 5. Engineering Expression Parser Safety (LOW)
# ---------------------------------------------------------------------------


def test_value_parser_rejects_code_length_and_deep_nesting() -> None:
    assert parse_engineering_expression("(10k + 2.2k) / 2") == pytest.approx(6100.0)

    with pytest.raises(ValueError):
        parse_engineering_expression("__import__('os').system('calc')")
    with pytest.raises(ValueError):
        parse_engineering_expression("1+" * 300 + "1")
    with pytest.raises(ValueError):
        parse_engineering_expression("(" * 60 + "1" + ")" * 60)


# ---------------------------------------------------------------------------
# 6. CSV Formula Injection & Crash Handler Hygiene (MEDIUM M-1 / INFO)
# ---------------------------------------------------------------------------


def test_csv_exporters_neutralize_formula_injection_and_preserve_numbers(tmp_path: Path) -> None:
    rows = [
        BOMRow(
            quantity=1,
            designators=("=CMD|' /C calc'!A0",),
            component_type="resistor",
            display_type="+HYPERLINK(\"http://evil\",\"click\")",
            value_summary="-cmd|' /C calc'!A0",
            part_number="@SUM(1,2)",
        )
    ]
    bom_csv = bom_to_csv(rows)
    assert "'=CMD" in bom_csv
    assert "'+HYPERLINK" in bom_csv
    assert "'-cmd" in bom_csv
    assert "'@SUM" in bom_csv

    report = BOMReport(
        items=(
            BOMLineItem(
                component_type="=1+1",
                value="+2+2",
                package="@PKG",
                quantity=1,
                designators=("=R1",),
                unit_power_mw=1.0,
                total_power_mw=1.0,
                max_power_mw=250.0,
                max_stress_percent=0.4,
            ),
        ),
        total_components=1,
        total_power_mw=1.0,
        peak_stress_designator="=R1",
        peak_stress_percent=0.4,
    )
    rep_csv = export_bom_csv(report, tmp_path / "bom_full.csv")
    assert "'=1+1" in rep_csv
    assert "'+2+2" in rep_csv
    assert "'@PKG" in rep_csv
    assert "'=R1" in rep_csv

    simple_csv = export_bom_csv_simple(
        [Resistor("=CMD|calc", "1", "0", resistance=1000.0)],
        tmp_path / "bom_simple.csv",
    )
    assert "'=CMD|calc" in simple_csv

    ar = AnalysisResult(
        analysis_type="=EVIL",
        title="+TITLE_FORMULA",
        x_label="Freq",
        x_unit="Hz",
        y_label="V",
        y_unit="dB",
        traces=[
            TraceSeries(
                label="@EVIL_TRACE",
                x=np.array([-1.0, 2.0]),
                y=np.array([-3.01, 5.0]),
                unit_x="Hz",
                unit_y="dB",
            )
        ],
        measurements={"-cmd|calc": "=SUM(A1:A2)"},
    )
    out_csv = export_analysis_result_csv(ar, tmp_path / "grapher.csv").read_text(encoding="utf-8")
    assert "'=EVIL" in out_csv
    assert "'+TITLE_FORMULA" in out_csv
    assert "'@EVIL_TRACE (dB)" in out_csv
    assert "'=SUM(A1:A2)" in out_csv
    # Valid signed finite numeric cells must NOT be mangled with leading apostrophes
    assert "\n-1,-3.01\n" in out_csv or "\r\n-1,-3.01\r\n" in out_csv


def test_crash_report_never_dumps_environment_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = "OHMBENCH_SECRET_TOKEN_DO_NOT_LEAK_987654"
    monkeypatch.setenv("API_SECRET_KEY", sentinel)
    try:
        raise RuntimeError("synthetic test failure")
    except RuntimeError as exc:
        report = format_crash_report(type(exc), exc, exc.__traceback__, count=1)
    assert sentinel not in report
    assert "API_SECRET_KEY" not in report

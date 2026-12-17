"""Qt-free thread-safe ctypes driver for `ngspice.dll` / `libngspice.so` (`sharedspice.h`)."""

from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass
import os
from pathlib import Path
import re
import sys
import threading
from typing import Any, Sequence

import numpy as np

from circuitsim.engine.spice_security import (
    validate_ngspice_command,
    validate_spice_deck_lines,
)


class NgspiceError(RuntimeError):
    """Base error raised by the Ohmbench libngspice ctypes driver."""


class NgspiceUnavailableError(NgspiceError):
    """Raised when `ngspice.dll` / `libngspice` cannot be located or loaded."""


class NgspiceExecutionError(NgspiceError):
    """Raised when ngspice rejects a netlist or fails during an analysis run."""

    def __init__(
        self,
        message: str,
        *,
        stdout_lines: Sequence[str] = (),
        stderr_lines: Sequence[str] = (),
        exit_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.stdout_lines: tuple[str, ...] = tuple(stdout_lines)
        self.stderr_lines: tuple[str, ...] = tuple(stderr_lines)
        self.exit_status: int | None = exit_status


@dataclass(frozen=True)
class NgspiceRuntimeInfo:
    """Discovery and runtime capabilities snapshot for `libngspice`."""

    available: bool
    library_path: Path | None
    version: str = ""
    codemodels_loaded: bool = False
    loaded_codemodels: tuple[str, ...] = ()
    error: str = ""


@dataclass(frozen=True)
class NgspiceRunOutput:
    """Vectors and console output captured from one ngspice simulation run."""

    vectors: dict[str, np.ndarray]
    stdout_lines: tuple[str, ...] = ()
    stderr_lines: tuple[str, ...] = ()
    plot_name: str = ""


class NgComplex(ctypes.Structure):
    """`ngcomplex_t` from `sharedspice.h`."""

    _fields_ = [
        ("cx_real", ctypes.c_double),
        ("cx_imag", ctypes.c_double),
    ]


class VectorInfo(ctypes.Structure):
    """`vector_info` struct layout from `sharedspice.h`."""

    _fields_ = [
        ("v_name", ctypes.c_char_p),
        ("v_type", ctypes.c_int),
        ("v_flags", ctypes.c_short),
        ("v_realdata", ctypes.POINTER(ctypes.c_double)),
        ("v_compdata", ctypes.POINTER(NgComplex)),
        ("v_length", ctypes.c_int),
    ]


_VF_COMPLEX = 0x2

_SEND_CHAR_CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
_SEND_STAT_CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
_CONTROLLED_EXIT_CB = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_bool,
    ctypes.c_bool,
    ctypes.c_int,
    ctypes.c_void_p,
)
_SEND_DATA_CB = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p
)
_SEND_INIT_DATA_CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
_BG_THREAD_RUNNING_CB = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_bool, ctypes.c_int, ctypes.c_void_p
)

_NGSPICE_LOCK = threading.RLock()
_SINGLETON_DRIVER: NgspiceDriver | None = None

_CODEMODEL_NAMES: tuple[str, ...] = (
    "spice2poly.cm",
    "analog.cm",
    "digital.cm",
    "xtradev.cm",
    "xtraevt.cm",
    "table.cm",
    "tlines.cm",
)

_VERSION_RE = re.compile(r"ngspice[- ]+(?:release[- ]+)?(\d+(?:\.\d+)?)", re.IGNORECASE)


def _resource_roots() -> list[Path]:
    roots: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = Path(str(getattr(sys, "_MEIPASS")))
        roots.append(meipass / "circuitsim")
        roots.append(meipass)
    roots.append(Path(__file__).resolve().parent.parent)
    return roots


def _is_valid_library_file(p: Path) -> bool:
    name_low = p.name.lower()
    return p.is_file() and (
        p.suffix.lower() in {".dll", ".so", ".dylib"} or ".so." in name_low
    )


def find_ngspice_library() -> Path | None:
    """Auto-discover `ngspice.dll` / `libngspice.so` / `libngspice.dylib` in priority order."""
    env_override = os.environ.get("OHMBENCH_NGSPICE_DLL", "").strip()
    if env_override:
        p = Path(env_override)
        # Reject relative paths so CWD/Downloads cannot hijack DLL loading.
        if not p.is_absolute():
            return None
        resolved = p.resolve()
        return resolved if _is_valid_library_file(resolved) else None

    rel_candidates: tuple[tuple[str, ...], ...] = (
        ("resources", "ngspice", "win64", "bin-dll", "ngspice.dll"),
        ("resources", "ngspice", "win64", "ngspice.dll"),
        ("resources", "ngspice", "ngspice.dll"),
        ("resources", "ngspice", "linux", "libngspice.so"),
        ("resources", "ngspice", "libngspice.so"),
        ("resources", "ngspice", "macos", "libngspice.dylib"),
        ("resources", "ngspice", "libngspice.dylib"),
    )
    for root in _resource_roots():
        for parts in rel_candidates:
            cand = root.joinpath(*parts)
            if cand.is_file():
                return cand.resolve()

    if sys.platform == "win32":
        static_wins = (
            Path(r"C:\Spice64\bin_dll\ngspice.dll"),
            Path(r"C:\Spice64\bin-dll\ngspice.dll"),
            Path(r"C:\Spice64\bin\ngspice.dll"),
        )
        for cand in static_wins:
            if cand.is_file():
                return cand.resolve()

        glob_patterns = (
            (Path(r"C:\Program Files\KiCad"), "*/bin/ngspice.dll"),
            (Path(r"C:\Program Files\ngspice"), "*/bin-dll/ngspice.dll"),
            (Path(r"C:\Program Files\ngspice"), "*/bin_dll/ngspice.dll"),
            (Path(r"C:\Program Files\ngspice"), "*/bin/ngspice.dll"),
        )
        for base_dir, pattern in glob_patterns:
            if base_dir.is_dir():
                matches = sorted(base_dir.glob(pattern), reverse=True)
                for m in matches:
                    if m.is_file():
                        return m.resolve()
        # Do NOT call ctypes.util.find_library on Windows (it searches CWD & PATH).
        return None

    found_lib = ctypes.util.find_library("ngspice")
    if found_lib:
        cand_p = Path(found_lib)
        if cand_p.is_file():
            return cand_p.resolve()

    return None


def _encode_netlist_lines(lines: Sequence[str]) -> tuple[list[bytes], Any]:
    """Normalize and encode a SPICE deck into a null-terminated `char*[]` array."""
    cleaned: list[str] = []
    for raw in lines:
        for part in str(raw).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            cleaned.append(part.rstrip())
    if not cleaned:
        cleaned = ["* Ohmbench Netlist", ".end"]
    elif not cleaned[0].lstrip().startswith("*"):
        cleaned.insert(0, "* Ohmbench Netlist")
    last_non_empty = next((ln.strip().lower() for ln in reversed(cleaned) if ln.strip()), "")
    if last_non_empty != ".end":
        cleaned.append(".end")

    encoded = [ln.encode("utf-8", errors="replace") for ln in cleaned]
    c_arr_type = ctypes.c_char_p * (len(encoded) + 1)
    c_arr = c_arr_type(*encoded, None)
    return encoded, c_arr


class NgspiceDriver:
    """Thread-safe singleton wrapper around `libngspice` C-ABI callbacks and vectors."""

    def __init__(self, library_path: Path | None = None) -> None:
        self._library_path: Path | None = library_path
        self._lib: ctypes.CDLL | None = None
        self._initialized: bool = False
        self._dll_dir_handles: list[Any] = []
        self._callback_refs: tuple[Any, ...] = ()
        self._stdout_lines: list[str] = []
        self._stderr_lines: list[str] = []
        self._last_status: str = ""
        self._controlled_exit: bool = False
        self._exit_status: int | None = None
        self._version: str = ""
        self._loaded_codemodels: tuple[str, ...] = ()
        self._init_error: str = ""

    @property
    def library_path(self) -> Path | None:
        return self._library_path

    @property
    def version(self) -> str:
        return self._version

    @property
    def loaded_codemodels(self) -> tuple[str, ...]:
        return self._loaded_codemodels

    def _cb_send_char(self, msg: bytes | None, ident: int, user_data: int | None) -> int:
        _ = (ident, user_data)
        if not msg:
            return 0
        text = msg.decode("utf-8", errors="replace").rstrip("\r\n")
        if text.startswith("stdout "):
            self._stdout_lines.append(text[7:])
        elif text.startswith("stderr "):
            self._stderr_lines.append(text[7:])
        else:
            self._stdout_lines.append(text)
        return 0

    def _cb_send_stat(self, msg: bytes | None, ident: int, user_data: int | None) -> int:
        _ = (ident, user_data)
        if msg:
            self._last_status = msg.decode("utf-8", errors="replace").strip()
        return 0

    def _cb_controlled_exit(
        self,
        exit_status: int,
        immediate_unload: bool,
        quit_exit: bool,
        ident: int,
        user_data: int | None,
    ) -> int:
        _ = (immediate_unload, quit_exit, ident, user_data)
        self._controlled_exit = True
        self._exit_status = int(exit_status)
        return 0

    def _cb_send_data(
        self, data_ptr: int | None, count: int, ident: int, user_data: int | None
    ) -> int:
        _ = (data_ptr, count, ident, user_data)
        return 0

    def _cb_send_init_data(
        self, data_ptr: int | None, ident: int, user_data: int | None
    ) -> int:
        _ = (data_ptr, ident, user_data)
        return 0

    def _cb_bg_running(
        self, running: bool, ident: int, user_data: int | None
    ) -> int:
        _ = (running, ident, user_data)
        return 0

    def ensure_initialized(self) -> None:
        with _NGSPICE_LOCK:
            if self._initialized and self._lib is not None:
                return
            if self._library_path is None:
                self._library_path = find_ngspice_library()
            if self._library_path is None or not self._library_path.is_file():
                raise NgspiceUnavailableError(
                    "ngspice shared library (ngspice.dll / libngspice) could not be found."
                )

            self._library_path = self._library_path.resolve()
            dll_dir = self._library_path.parent
            if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
                self._dll_dir_handles.append(os.add_dll_directory(str(dll_dir)))
                base_win = dll_dir.parent
                candidate_dirs: list[Path] = [
                    base_win / "bin",
                    base_win / "lib" / "ngspice",
                    dll_dir / "lib" / "ngspice",
                ]
                spice64_root = Path(r"C:\Spice64")
                if self._library_path.is_relative_to(spice64_root):
                    candidate_dirs.append(spice64_root / "bin")
                for extra_dir in candidate_dirs:
                    if extra_dir.is_dir():
                        self._dll_dir_handles.append(os.add_dll_directory(str(extra_dir)))

            for scripts_cand in (
                dll_dir.parent / "share" / "ngspice" / "scripts",
                dll_dir / "share" / "ngspice" / "scripts",
            ):
                if (scripts_cand / "spinit").is_file():
                    os.environ.setdefault("SPICE_SCRIPTS", str(scripts_cand))
                    break

            try:
                if sys.platform == "win32":
                    # LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR (0x100) | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS (0x1000)
                    # excludes CWD from DLL dependency search while allowing os.add_dll_directory & dll_dir.
                    lib = ctypes.CDLL(str(self._library_path), winmode=0x00001100)
                else:
                    lib = ctypes.CDLL(str(self._library_path))
            except OSError as exc:
                missing_deps = [
                    dep
                    for dep in ("libomp140.x86_64.dll", "sndfile.dll", "samplerate.dll")
                    if not (dll_dir / dep).is_file()
                    and not (dll_dir.parent / "bin" / dep).is_file()
                ]
                hint = (
                    f" Missing companion DLL(s) next to {self._library_path.name}: {', '.join(missing_deps)}."
                    if missing_deps
                    else ""
                )
                self._init_error = f"Failed to load {self._library_path}: {exc}{hint}"
                raise NgspiceUnavailableError(self._init_error) from exc

            self._bind_symbols(lib)
            self._lib = lib

            cb_char = _SEND_CHAR_CB(self._cb_send_char)
            cb_stat = _SEND_STAT_CB(self._cb_send_stat)
            cb_exit = _CONTROLLED_EXIT_CB(self._cb_controlled_exit)
            cb_data = _SEND_DATA_CB(self._cb_send_data)
            cb_init = _SEND_INIT_DATA_CB(self._cb_send_init_data)
            cb_bg = _BG_THREAD_RUNNING_CB(self._cb_bg_running)
            self._callback_refs = (cb_char, cb_stat, cb_exit, cb_data, cb_init, cb_bg)

            self._stdout_lines.clear()
            self._stderr_lines.clear()
            self._controlled_exit = False
            self._exit_status = None

            rc = lib.ngSpice_Init(cb_char, cb_stat, cb_exit, cb_data, cb_init, cb_bg, None)
            if rc != 0:
                self._init_error = f"ngSpice_Init returned status {rc}"
                raise NgspiceUnavailableError(self._init_error)

            # Extract version from init banner or `version -s`
            self._version = self._detect_version()

            # Explicitly load bundled XSPICE codemodels relative to DLL location
            # (spinit often hardcodes C:/Spice64/lib/ngspice which may not exist).
            self._loaded_codemodels = self._load_codemodels(dll_dir)

            # Enable LTspice + PSpice compatibility mode & disable interactive prompts.
            self._command("set ngbehavior=ltpsa")
            self._command("set noaskquit")
            self._command("set nomoremode")

            self._stdout_lines.clear()
            self._stderr_lines.clear()
            self._initialized = True

    def _bind_symbols(self, lib: ctypes.CDLL) -> None:
        lib.ngSpice_Init.argtypes = [
            _SEND_CHAR_CB,
            _SEND_STAT_CB,
            _CONTROLLED_EXIT_CB,
            _SEND_DATA_CB,
            _SEND_INIT_DATA_CB,
            _BG_THREAD_RUNNING_CB,
            ctypes.c_void_p,
        ]
        lib.ngSpice_Init.restype = ctypes.c_int

        lib.ngSpice_Command.argtypes = [ctypes.c_char_p]
        lib.ngSpice_Command.restype = ctypes.c_int

        lib.ngSpice_Circ.argtypes = [ctypes.POINTER(ctypes.c_char_p)]
        lib.ngSpice_Circ.restype = ctypes.c_int

        lib.ngGet_Vec_Info.argtypes = [ctypes.c_char_p]
        lib.ngGet_Vec_Info.restype = ctypes.POINTER(VectorInfo)

        lib.ngSpice_CurPlot.argtypes = []
        lib.ngSpice_CurPlot.restype = ctypes.c_char_p

        lib.ngSpice_AllPlots.argtypes = []
        lib.ngSpice_AllPlots.restype = ctypes.POINTER(ctypes.c_char_p)

        lib.ngSpice_AllVecs.argtypes = [ctypes.c_char_p]
        lib.ngSpice_AllVecs.restype = ctypes.POINTER(ctypes.c_char_p)

        lib.ngSpice_running.argtypes = []
        lib.ngSpice_running.restype = ctypes.c_bool

        if hasattr(lib, "ngSpice_Reset"):
            lib.ngSpice_Reset.argtypes = []
            lib.ngSpice_Reset.restype = ctypes.c_int

    def _command(self, cmd: str) -> int:
        assert self._lib is not None
        return int(self._lib.ngSpice_Command(cmd.encode("utf-8")))

    def _detect_version(self) -> str:
        for line in self._stdout_lines + self._stderr_lines:
            m = _VERSION_RE.search(line)
            if m:
                return m.group(1)
        prev_out = len(self._stdout_lines)
        self._command("version -s")
        for line in self._stdout_lines[prev_out:]:
            m = _VERSION_RE.search(line)
            if m:
                return m.group(1)
        return "47"

    def _load_codemodels(self, dll_dir: Path) -> tuple[str, ...]:
        cm_dirs = (
            dll_dir.parent / "lib" / "ngspice",
            dll_dir / "lib" / "ngspice",
            dll_dir,
        )
        loaded: list[str] = []
        for cm_dir in cm_dirs:
            if not cm_dir.is_dir():
                continue
            for cm_name in _CODEMODEL_NAMES:
                cm_path = cm_dir / cm_name
                if cm_path.is_file():
                    posix_path = cm_path.resolve().as_posix()
                    quoted = f'"{posix_path}"' if " " in posix_path else posix_path
                    err_before = len(self._stderr_lines)
                    rc = self._command(f"codemodel {quoted}")
                    new_errs = " ".join(self._stderr_lines[err_before:]).lower()
                    if rc == 0 and "couldn't" not in new_errs and "failed" not in new_errs:
                        loaded.append(cm_name)
            if loaded:
                break
        return tuple(loaded)

    def _safe_reset_on_error(self) -> None:
        if self._lib is None:
            return
        try:
            self._command("destroy all")
        except Exception:
            pass
        try:
            self._command("remcirc")
        except Exception:
            pass
        if self._controlled_exit and hasattr(self._lib, "ngSpice_Reset"):
            try:
                self._lib.ngSpice_Reset()
                self._command("set ngbehavior=ltpsa")
                self._command("set noaskquit")
                self._command("set nomoremode")
            except Exception:
                pass
        self._controlled_exit = False

    def _extract_current_plot(self) -> tuple[str, dict[str, np.ndarray]]:
        assert self._lib is not None
        raw_plot = self._lib.ngSpice_CurPlot()
        plot_name = raw_plot.decode("utf-8", errors="replace") if raw_plot else ""
        if not plot_name:
            return "", {}

        vec_ptr = self._lib.ngSpice_AllVecs(plot_name.encode("utf-8"))
        vectors: dict[str, np.ndarray] = {}
        if not vec_ptr:
            return plot_name, vectors

        idx = 0
        while True:
            raw_vname = vec_ptr[idx]
            if not raw_vname:
                break
            vname = raw_vname.decode("utf-8", errors="replace")
            idx += 1
            full_name = f"{plot_name}.{vname}".encode("utf-8")
            vi_ptr = self._lib.ngGet_Vec_Info(full_name)
            if not vi_ptr:
                continue
            vi = vi_ptr.contents
            length = int(vi.v_length)
            if length <= 0:
                continue
            is_complex = bool(vi.v_flags & _VF_COMPLEX) or (
                not bool(vi.v_realdata) and bool(vi.v_compdata)
            )
            if is_complex and bool(vi.v_compdata):
                dbl_ptr = ctypes.cast(vi.v_compdata, ctypes.POINTER(ctypes.c_double))
                flat = np.ctypeslib.as_array(dbl_ptr, shape=(length, 2))
                arr = (flat[:, 0] + 1j * flat[:, 1]).astype(np.complex128, copy=True)
                vectors[vname.lower()] = arr
            elif bool(vi.v_realdata):
                arr = np.ctypeslib.as_array(vi.v_realdata, shape=(length,)).astype(
                    np.float64, copy=True
                )
                vectors[vname.lower()] = arr
        return plot_name, vectors

    def run_deck(
        self,
        netlist_lines: Sequence[str],
        analyses: str | Sequence[str],
    ) -> NgspiceRunOutput:
        """Load a SPICE deck into ngspice, execute analysis command(s), and return vector arrays."""
        validated_lines = validate_spice_deck_lines(netlist_lines, context="ngspice run_deck")
        raw_cmds = [analyses] if isinstance(analyses, str) else list(analyses)
        if not raw_cmds:
            raw_cmds = ["op"]
        cmds = [validate_ngspice_command(str(c)) for c in raw_cmds]

        with _NGSPICE_LOCK:
            self.ensure_initialized()
            assert self._lib is not None

            # Clean any previous simulation state cleanly
            self._controlled_exit = False
            self._exit_status = None
            self._command("destroy all")
            self._command("remcirc")
            self._stdout_lines.clear()
            self._stderr_lines.clear()

            # Load netlist
            _encoded_keepalive, c_arr = _encode_netlist_lines(validated_lines)
            rc_circ = int(self._lib.ngSpice_Circ(c_arr))

            combined_circ_err = "\n".join(self._stderr_lines)
            lowered_circ_err = combined_circ_err.lower()
            has_circ_error = (
                rc_circ != 0
                or self._controlled_exit
                or "circuit not parsed" in lowered_circ_err
                or "error on line" in lowered_circ_err
                or "fatal" in lowered_circ_err
                or "unknown subckt" in lowered_circ_err
                or "unable to find definition of model" in lowered_circ_err
                or "could not find a valid modelname" in lowered_circ_err
                or "too few parameters" in lowered_circ_err
            )
            if has_circ_error:
                out_copy = tuple(self._stdout_lines)
                err_copy = tuple(self._stderr_lines)
                exit_code = self._exit_status
                self._safe_reset_on_error()
                raise NgspiceExecutionError(
                    err_copy[-1] if err_copy else f"ngSpice_Circ failed (code {rc_circ}).",
                    stdout_lines=out_copy,
                    stderr_lines=err_copy,
                    exit_status=exit_code,
                )

            for cmd in cmds:
                rc_cmd = self._command(str(cmd))
                combined_err = "\n".join(self._stderr_lines + self._stdout_lines)
                lowered = combined_err.lower()
                cur_plot_raw = self._lib.ngSpice_CurPlot()
                cur_plot = cur_plot_raw.decode("utf-8", errors="replace") if cur_plot_raw else ""

                aborted = (
                    rc_cmd != 0
                    or self._controlled_exit
                    or "run simulation(s) aborted" in lowered
                    or "simulation aborted" in lowered
                    or "no such command" in lowered
                    or "timestep too small" in lowered
                    or "unknown subckt" in lowered
                    or "no dc path to ground" in lowered
                    or (
                        "doanalyses:" in lowered
                        and (
                            "singular" in lowered
                            or "failed" in lowered
                            or "too small" in lowered
                            or "no convergence" in lowered
                        )
                    )
                    or (cur_plot in ("", "const") and "singular matrix" in lowered)
                )
                if aborted:
                    out_copy = tuple(self._stdout_lines)
                    err_copy = tuple(self._stderr_lines)
                    exit_code = self._exit_status
                    self._safe_reset_on_error()
                    msg = (
                        err_copy[-1]
                        if err_copy
                        else (out_copy[-1] if out_copy else f"ngspice command {cmd!r} failed.")
                    )
                    raise NgspiceExecutionError(
                        msg,
                        stdout_lines=out_copy,
                        stderr_lines=err_copy,
                        exit_status=exit_code,
                    )

            plot_name, vectors = self._extract_current_plot()
            return NgspiceRunOutput(
                vectors=vectors,
                stdout_lines=tuple(self._stdout_lines),
                stderr_lines=tuple(self._stderr_lines),
                plot_name=plot_name,
            )


def get_ngspice_driver() -> NgspiceDriver:
    """Return the process-wide `NgspiceDriver` matching the active library path."""
    global _SINGLETON_DRIVER
    with _NGSPICE_LOCK:
        lib_path = find_ngspice_library()
        if lib_path is None:
            raise NgspiceUnavailableError(
                "ngspice shared library (ngspice.dll / libngspice) was not found."
            )
        if _SINGLETON_DRIVER is None:
            _SINGLETON_DRIVER = NgspiceDriver(lib_path)
        elif _SINGLETON_DRIVER.library_path is not None and _SINGLETON_DRIVER.library_path != lib_path:
            # An already-initialized singleton stays loaded cleanly for the same process
            if not _SINGLETON_DRIVER._initialized:
                _SINGLETON_DRIVER = NgspiceDriver(lib_path)
        _SINGLETON_DRIVER.ensure_initialized()
        return _SINGLETON_DRIVER


_CACHED_INFO_ENV: str | None = None
_CACHED_INFO: NgspiceRuntimeInfo | None = None


def is_ngspice_available() -> bool:
    """Return True if `libngspice` can be located and loaded cleanly."""
    return get_ngspice_info().available


def get_ngspice_info() -> NgspiceRuntimeInfo:
    """Return discovery and runtime metadata for `libngspice` (cached by env override)."""
    global _CACHED_INFO_ENV, _CACHED_INFO
    env_key = os.environ.get("OHMBENCH_NGSPICE_DLL", "").strip()
    if _CACHED_INFO is not None and _CACHED_INFO_ENV == env_key:
        return _CACHED_INFO

    lib_path = find_ngspice_library()
    if lib_path is None:
        info = NgspiceRuntimeInfo(
            available=False,
            library_path=None,
            error="ngspice shared library was not found.",
        )
        _CACHED_INFO_ENV = env_key
        _CACHED_INFO = info
        return info
    try:
        drv = get_ngspice_driver()
        info = NgspiceRuntimeInfo(
            available=True,
            library_path=drv.library_path,
            version=drv.version,
            codemodels_loaded=bool(drv.loaded_codemodels),
            loaded_codemodels=drv.loaded_codemodels,
        )
    except NgspiceUnavailableError as exc:
        info = NgspiceRuntimeInfo(
            available=False,
            library_path=lib_path,
            error=str(exc),
        )
    _CACHED_INFO_ENV = env_key
    _CACHED_INFO = info
    return info

"""Mixed-signal MCU block with 10 MOhm ADC inputs, 25 Ohm digital outputs, and Python scripting."""

from __future__ import annotations

import ast
import copy
import math
from types import CodeType, MappingProxyType
from typing import Any, Callable, Mapping

from circuitsim.components.base import Component
from circuitsim.dialogs.value_parser import parse_engineering_value

MCU_PIN_NAMES: tuple[str, ...] = ("A0", "A1", "D0", "D1", "TX", "RX")
MCU_ANALOG_PINS: tuple[str, ...] = ("A0", "A1")
MCU_DIGITAL_PINS: tuple[str, ...] = ("D0", "D1", "TX", "RX")

DEFAULT_STARTER_CODE: str = (
    "# Ohmbench MCU Firmware (runs each simulation step)\n"
    "val = mcu.adc_read('A0')\n"
    "d0_high = val >= 512\n"
    "mcu.digital_write('D0', d0_high)\n"
    "mcu.digital_write('D1', int(t * 2.0) % 2 == 0)\n"
    "if mcu.user_state.get('_last_d0') != d0_high:\n"
    "    mcu.user_state['_last_d0'] = d0_high\n"
    "    mcu.log(f'A0={val} -> D0={\"HIGH\" if d0_high else \"LOW\"}')\n"
)


class MCUCodeSecurityError(ValueError):
    """Raised when MCU Python firmware violates sandbox security rules."""


_MAX_MCU_CODE_CHARS: int = 65_536
_MAX_RANGE_LEN: int = 10_000
_MAX_POW_EXP: float = 1_000.0

_FORBIDDEN_MCU_NAMES: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "dir",
        "type",
        "object",
        "super",
        "input",
        "breakpoint",
        "help",
        "memoryview",
    }
)

_ALLOWED_MCU_AST_NODES: tuple[type[ast.AST], ...] = (
    ast.Module,
    ast.Expr,
    ast.Assign,
    ast.AugAssign,
    ast.AnnAssign,
    ast.If,
    ast.For,
    ast.While,
    ast.Break,
    ast.Continue,
    ast.Pass,
    ast.FunctionDef,
    ast.Return,
    ast.Lambda,
    ast.arguments,
    ast.arg,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
    ast.comprehension,
    ast.IfExp,
    ast.BinOp,
    ast.UnaryOp,
    ast.BoolOp,
    ast.Compare,
    ast.Call,
    ast.Attribute,
    ast.Subscript,
    ast.Slice,
    ast.Name,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Set,
    ast.Dict,
    ast.JoinedStr,
    ast.FormattedValue,
    ast.NamedExpr,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.Pow,
    ast.LShift,
    ast.RShift,
    ast.BitOr,
    ast.BitXor,
    ast.BitAnd,
    ast.UAdd,
    ast.USub,
    ast.Not,
    ast.Invert,
    ast.And,
    ast.Or,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.Is,
    ast.IsNot,
    ast.In,
    ast.NotIn,
    ast.Load,
    ast.Store,
    ast.keyword,
)


def _safe_pow(base: Any, exp: Any, mod: Any = None) -> Any:
    if isinstance(exp, (int, float)) and abs(float(exp)) > _MAX_POW_EXP:
        raise ValueError(f"Exponent {exp!r} exceeds MCU sandbox limit.")
    if isinstance(base, (int, float)) and abs(float(base)) > 1e12 and isinstance(exp, (int, float)) and abs(float(exp)) > 4:
        raise ValueError("Power operand exceeds MCU sandbox limit.")
    if mod is None:
        return pow(base, exp)
    return pow(base, exp, mod)


def _safe_range(*args: int) -> range:
    r = range(*args)
    if len(r) > _MAX_RANGE_LEN:
        raise ValueError(f"range() length {len(r)} exceeds MCU sandbox limit ({_MAX_RANGE_LEN}).")
    return r


_SAFE_MCU_BUILTINS: MappingProxyType[str, Any] = MappingProxyType(
    {
        "abs": abs,
        "all": all,
        "any": any,
        "bool": bool,
        "dict": dict,
        "enumerate": enumerate,
        "float": float,
        "int": int,
        "len": len,
        "list": list,
        "max": max,
        "min": min,
        "pow": _safe_pow,
        "range": _safe_range,
        "round": round,
        "set": set,
        "sorted": sorted,
        "str": str,
        "sum": sum,
        "tuple": tuple,
        "zip": zip,
    }
)


class _SafeMathProxy:
    """Read-only proxy exposing only public numeric/math symbols without module metadata."""

    __slots__ = ()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        val = getattr(math, name)
        if not (isinstance(val, (int, float)) or callable(val)):
            raise AttributeError(name)
        return val

    def __repr__(self) -> str:
        return "<mcu.math>"


_SAFE_MATH_PROXY = _SafeMathProxy()


class _SafeMCUProxy:
    """Restricted public API facade passed as `mcu` inside firmware scripts."""

    __slots__ = ("_mcu",)

    def __init__(self, mcu: MCUBlock) -> None:
        object.__setattr__(self, "_mcu", mcu)

    @property
    def v_cc(self) -> float:
        return float(self._mcu.v_cc)

    @property
    def v_low(self) -> float:
        return float(self._mcu.v_low)

    @property
    def user_state(self) -> dict[str, Any]:
        return self._mcu.user_state

    def adc_read(
        self, pin: str = "A0", *, v_ref: float | None = None, bits: int | None = None
    ) -> int:
        return self._mcu.adc_read(pin, v_ref=v_ref, bits=bits)

    def read_adc(
        self, pin: str = "A0", *, v_ref: float | None = None, bits: int | None = None
    ) -> int:
        return self._mcu.read_adc(pin, v_ref=v_ref, bits=bits)

    def read_voltage(self, pin: str = "A0") -> float:
        return self._mcu.read_voltage(pin)

    def digital_read(self, pin: str) -> bool:
        return self._mcu.digital_read(pin)

    def digital_write(self, pin: str, level: bool | float) -> None:
        self._mcu.digital_write(pin, level)

    def set_pin_mode(self, pin: str, mode: str) -> None:
        self._mcu.set_pin_mode(pin, mode)

    def get_pin_mode(self, pin: str) -> str:
        return str(self._mcu._pin_modes.get(pin, "INPUT"))

    def get_pin_states(self) -> list[tuple[str, str, float, str]]:
        return self._mcu.get_pin_states()

    def log(self, message: Any) -> str:
        return self._mcu.log(message)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError(f"Cannot set attribute {name!r} on sandboxed mcu proxy.")

    def __repr__(self) -> str:
        return f"<MCU {self._mcu.name}>"


def _validate_mcu_firmware_ast(tree: ast.AST) -> None:
    """Enforce a strict Python AST subset safe for untrusted MCU firmware."""
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_MCU_AST_NODES):
            raise MCUCodeSecurityError(
                f"Disallowed Python syntax in MCU firmware: {type(node).__name__}"
            )
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in {"format", "format_map"}:
                raise MCUCodeSecurityError(
                    f"Disallowed attribute access in MCU firmware: {node.attr!r}"
                )
        elif isinstance(node, ast.Name):
            if node.id.startswith("__") or node.id in _FORBIDDEN_MCU_NAMES:
                raise MCUCodeSecurityError(
                    f"Disallowed identifier in MCU firmware: {node.id!r}"
                )
        elif isinstance(node, ast.FunctionDef) and node.name.startswith("_"):
            raise MCUCodeSecurityError(
                f"Disallowed private function name in MCU firmware: {node.name!r}"
            )


def compile_firmware_code(code: str) -> CodeType | None:
    """Validate and compile sandboxed MCU firmware script; raise SyntaxError or MCUCodeSecurityError."""
    src = str(code or "")
    if "\x00" in src:
        raise MCUCodeSecurityError("NUL byte is not allowed in MCU firmware.")
    if len(src) > _MAX_MCU_CODE_CHARS:
        raise MCUCodeSecurityError(
            f"MCU firmware exceeds maximum length ({_MAX_MCU_CODE_CHARS} chars)."
        )
    if not src.strip():
        return None
    tree = ast.parse(src, filename="<mcu_firmware>", mode="exec")
    _validate_mcu_firmware_ast(tree)
    return compile(tree, "<mcu_firmware>", "exec")


class MCUBlock(Component):
    """Programmable mixed-signal microcontroller block for MNA co-simulation.

    Pin order matches `mcu.json` (`nodes = (A0, A1, D0, D1, TX, RX)`):
        - ``A0``, ``A1``: 10 MOhm high-impedance analog ADC inputs to ground.
        - ``D0``, ``D1``, ``TX``: 25 Ohm Thevenin digital outputs (default OUTPUT,
          drive voltage switches smoothly between ``v_low`` and ``v_cc``).
        - ``RX``: 10 MOhm high-impedance digital/UART input to ground (default INPUT).

    Every digital pin may dynamically switch between ``"OUTPUT"`` and ``"INPUT"`` via
    `set_pin_mode(pin, mode)`. Firmware runs purely offline via a local Python
    ``callback(mcu, sim_time, dt)`` on each causal transient sample interval.
    """

    DEFAULT_R_ADC_IN: float = 1e7   # 10 MOhm analog ADC input impedance
    DEFAULT_R_DIG_OUT: float = 25.0  # 25 Ohm CMOS GPIO Thevenin output impedance
    DEFAULT_R_DIG_IN: float = 1e7   # 10 MOhm digital input impedance

    def __init__(
        self,
        name: str,
        node_a0: str | None = None,
        node_a1: str | None = None,
        node_d0: str | None = None,
        node_d1: str | None = None,
        node_tx: str | None = None,
        node_rx: str | None = None,
        *,
        v_cc: float | str = 5.0,
        v_low: float | str = 0.0,
        v_ih_frac: float = 0.6,
        v_il_frac: float = 0.3,
        r_adc_in: float | str = DEFAULT_R_ADC_IN,
        r_dig_out: float | str = DEFAULT_R_DIG_OUT,
        r_dig_in: float | str = DEFAULT_R_DIG_IN,
        adc_bits: int = 10,
        update_period: float | str = 0.0,
        callback: Callable[[MCUBlock, float, float], Mapping[str, bool | float] | None] | None = None,
        code: str | None = None,
        initial_outputs: Mapping[str, bool | float] | None = None,
        label: str | None = None,
        show_value: bool = True,
        color: str = "#FFFFFF",
    ) -> None:
        resolved = (
            node_a0 or f"{name}_A0",
            node_a1 or f"{name}_A1",
            node_d0 or f"{name}_D0",
            node_d1 or f"{name}_D1",
            node_tx or f"{name}_TX",
            node_rx or f"{name}_RX",
        )
        super().__init__(
            name=name,
            nodes=resolved,
            label=label,
            show_value=show_value,
            color=color,
        )
        self.v_cc: float = parse_engineering_value(v_cc)
        self.v_low: float = parse_engineering_value(v_low)
        self.r_adc_in: float = parse_engineering_value(r_adc_in)
        self.r_dig_out: float = parse_engineering_value(r_dig_out)
        self.r_dig_in: float = parse_engineering_value(r_dig_in)
        self._adc_bits: int = max(4, min(24, int(round(float(adc_bits)))))
        self.update_period: float = max(0.0, parse_engineering_value(update_period))
        self.v_ih_frac: float = float(v_ih_frac)
        self.v_il_frac: float = float(v_il_frac)

        if self.r_adc_in <= 0.0 or self.r_dig_out <= 0.0 or self.r_dig_in <= 0.0:
            raise ValueError(f"MCUBlock {name!r}: pin resistances must be > 0.")

        self.callback = callback
        self._pin_modes: dict[str, str] = {
            "A0": "ANALOG",
            "A1": "ANALOG",
            "D0": "OUTPUT",
            "D1": "OUTPUT",
            "TX": "OUTPUT",
            "RX": "INPUT",
        }
        self._initial_outputs: dict[str, float] = {}
        if initial_outputs:
            for p, val in initial_outputs.items():
                self._initial_outputs[p] = self._coerce_drive_voltage(val)

        self._pin_voltages: dict[str, float] = {p: 0.0 for p in MCU_PIN_NAMES}
        self._output_drives: dict[str, float] = {
            p: self._initial_outputs.get(p, self.v_low) for p in MCU_DIGITAL_PINS
        }
        self._digital_latched: dict[str, bool] = {p: False for p in MCU_PIN_NAMES}
        self._next_eval_time: float = 0.0
        self._current_sim_time: float = 0.0
        self.user_state: dict[str, Any] = {}
        self.serial_log: list[str] = []
        self._code: str = DEFAULT_STARTER_CODE if code is None else str(code)
        self._compiled_code: CodeType | None = None
        self._code_error: str | None = None
        self._source_mcu: MCUBlock | None = None
        self._compile_stored_code()

    @property
    def code(self) -> str:
        """Python firmware script run each causal simulation step when `callback` is None."""
        return self._code

    @code.setter
    def code(self, value: str) -> None:
        self._code = str(value or "")
        self._compile_stored_code()

    def _compile_stored_code(self) -> None:
        self._compiled_code = None
        self._code_error = None
        if self._code.strip():
            try:
                self._compiled_code = compile_firmware_code(self._code)
            except SyntaxError as exc:
                self._code_error = f"SyntaxError: line {exc.lineno}: {exc.msg}"
            except MCUCodeSecurityError as exc:
                self._code_error = f"SecurityError: {exc}"

    def __deepcopy__(self, memo: dict[int, Any]) -> MCUBlock:
        cls = self.__class__
        result = cls.__new__(cls)
        memo[id(self)] = result
        for k, v in self.__dict__.items():
            if k in ("_compiled_code", "_source_mcu"):
                continue
            setattr(result, k, copy.deepcopy(v, memo))
        result._source_mcu = None
        result._compile_stored_code()
        return result

    @property
    def adc_bits(self) -> int:
        return self._adc_bits

    @adc_bits.setter
    def adc_bits(self, value: object) -> None:
        self._adc_bits = max(1, min(24, int(round(float(value)))))  # type: ignore[arg-type]

    @property
    def component_type(self) -> str:
        return "mcu"

    @property
    def display_value(self) -> str:
        return f"MCU {self.v_cc:g}V"

    @property
    def pin_names(self) -> tuple[str, ...]:
        return MCU_PIN_NAMES

    def pin_node_map(self) -> dict[str, str]:
        return {pin: node for pin, node in zip(MCU_PIN_NAMES, self.nodes)}

    def _coerce_drive_voltage(self, val: bool | int | float) -> float:
        if isinstance(val, bool):
            return self.v_cc if val else self.v_low
        return float(val)

    def set_pin_mode(self, pin: str, mode: str) -> None:
        if pin not in MCU_DIGITAL_PINS:
            raise KeyError(f"MCUBlock {self.name!r}: digital pin mode invalid for {pin!r}.")
        m = mode.strip().upper()
        if m not in ("INPUT", "OUTPUT"):
            raise ValueError(f"Mode must be 'INPUT' or 'OUTPUT', got {mode!r}.")
        self._pin_modes[pin] = m

    def pin_conductance(self, pin: str) -> float:
        mode = self._pin_modes[pin]
        if mode == "ANALOG":
            return 1.0 / self.r_adc_in
        if mode == "OUTPUT":
            return 1.0 / self.r_dig_out
        return 1.0 / self.r_dig_in

    def is_output_pin(self, pin: str) -> bool:
        return self._pin_modes.get(pin) == "OUTPUT"

    def drive_voltage(self, pin: str) -> float:
        return self._output_drives.get(pin, self.v_low)

    def read_voltage(self, pin: str = "A0") -> float:
        """Return latest measured external node voltage on `pin` (Volts)."""
        if pin not in MCU_PIN_NAMES:
            raise KeyError(f"MCUBlock {self.name!r}: unknown pin {pin!r}.")
        return float(self._pin_voltages.get(pin, 0.0))

    def read_adc(
        self, pin: str = "A0", *, v_ref: float | None = None, bits: int | None = None
    ) -> int:
        """Sample analog voltage on `pin` (`A0` or `A1`) and return quantized ADC code."""
        v = self.read_voltage(pin)
        ref = float(v_ref) if v_ref is not None else self.v_cc
        n_bits = max(1, int(round(float(bits if bits is not None else self._adc_bits))))
        if ref <= 0.0:
            return 0
        max_code = (1 << n_bits) - 1
        norm = min(1.0, max(0.0, v / ref))
        return int(round(norm * max_code))

    def adc_read(
        self, pin: str = "A0", *, v_ref: float | None = None, bits: int | None = None
    ) -> int:
        """Alias for `read_adc(pin)` matching Arduino/Python MCU firmware syntax."""
        return self.read_adc(pin, v_ref=v_ref, bits=bits)

    def log(self, message: Any) -> str:
        """Append a formatted line to `serial_log` (bounded to 200 lines) and mirror."""
        line = f"[t={self._current_sim_time:.4f}s] {message}"
        if not self.serial_log or self.serial_log[-1] != line:
            self.serial_log.append(line)
            if len(self.serial_log) > 200:
                del self.serial_log[:-200]
            if self._source_mcu is not None:
                self._source_mcu.serial_log[:] = self.serial_log
        return line

    def set_firmware_code(self, code: str) -> None:
        """Compile and install Python firmware script `code`; raises `SyntaxError` if invalid."""
        compiled = compile_firmware_code(code)
        self._code = str(code or "")
        self._compiled_code = compiled
        self._code_error = None

    def get_pin_states(self) -> list[tuple[str, str, float, str]]:
        """Return `(pin, mode, voltage, decoded_state)` rows for all 6 MCU pins."""
        rows: list[tuple[str, str, float, str]] = []
        v_mid = 0.5 * (self.v_cc + self.v_low)
        for pin in MCU_PIN_NAMES:
            mode = self._pin_modes.get(pin, "INPUT")
            v = float(self._pin_voltages.get(pin, 0.0))
            if mode == "ANALOG":
                adc_code = self.read_adc(pin)
                state_str = f"ADC {adc_code}"
            elif mode == "OUTPUT":
                drv = float(self._output_drives.get(pin, self.v_low))
                state_str = f"HIGH ({drv:.2f}V)" if drv >= v_mid else f"LOW ({drv:.2f}V)"
            else:
                state_str = "HIGH" if self.digital_read(pin) else "LOW"
            rows.append((pin, mode, v, state_str))
        return rows

    def digital_read(self, pin: str) -> bool:
        """Read Schmitt-filtered boolean logic state from any pin."""
        v = self.read_voltage(pin)
        v_il = self.v_low + self.v_il_frac * (self.v_cc - self.v_low)
        v_ih = self.v_low + self.v_ih_frac * (self.v_cc - self.v_low)
        if v >= v_ih:
            self._digital_latched[pin] = True
        elif v <= v_il:
            self._digital_latched[pin] = False
        return self._digital_latched[pin]

    def digital_write(self, pin: str, level: bool | float) -> None:
        """Set digital output drive on `D0`, `D1`, or `TX`/`RX` (when configured OUTPUT)."""
        if pin not in MCU_DIGITAL_PINS:
            raise KeyError(f"MCUBlock {self.name!r}: cannot write to analog pin {pin!r}.")
        self._output_drives[pin] = self._coerce_drive_voltage(level)

    def _sync_mirror(self) -> None:
        src = self._source_mcu
        if src is not None:
            src._pin_voltages.update(self._pin_voltages)
            src._output_drives.update(self._output_drives)
            src._pin_modes.update(self._pin_modes)
            src._current_sim_time = self._current_sim_time
            src.serial_log[:] = self.serial_log

    def sense_nodes(self, node_voltages: Mapping[str, float]) -> None:
        """Latch external MNA node voltages onto local pin registers."""
        for pin, node in zip(MCU_PIN_NAMES, self.nodes):
            self._pin_voltages[pin] = float(node_voltages.get(node, 0.0))
        if self._source_mcu is not None:
            self._source_mcu._pin_voltages.update(self._pin_voltages)

    def evaluate_firmware(
        self,
        node_voltages: Mapping[str, float],
        sim_time: float,
        dt: float,
    ) -> bool:
        """Execute offline Python firmware callback or user code; return True if any drive changed."""
        self.sense_nodes(node_voltages)
        self._current_sim_time = float(sim_time)
        if self.callback is None and self._compiled_code is None:
            return False
        if dt > 0.0 and self.update_period > 0.0 and sim_time + 1e-15 < self._next_eval_time:
            return False

        prev_drives = dict(self._output_drives)
        if self.callback is not None:
            out_map = self.callback(self, sim_time, dt)
            if isinstance(out_map, Mapping):
                for pin, val in out_map.items():
                    if pin in MCU_DIGITAL_PINS:
                        self._output_drives[pin] = self._coerce_drive_voltage(val)
        elif self._compiled_code is not None:
            ns: dict[str, Any] = {
                "__builtins__": dict(_SAFE_MCU_BUILTINS),
                "mcu": _SafeMCUProxy(self),
                "t": float(sim_time),
                "dt": float(dt),
                "math": _SAFE_MATH_PROXY,
            }
            try:
                exec(self._compiled_code, ns, ns)
            except Exception as exc:
                err_msg = f"RuntimeError: {type(exc).__name__}: {exc}"
                if err_msg != self._code_error:
                    self._code_error = err_msg
                    self.log(err_msg)

        if dt > 0.0 and self.update_period > 0.0:
            while self._next_eval_time <= sim_time + 1e-15:
                self._next_eval_time += self.update_period

        self._sync_mirror()
        return any(
            abs(self._output_drives[p] - prev_drives[p]) > 1e-12
            for p in MCU_DIGITAL_PINS
        )

    def reset_state(self) -> None:
        super().reset_state()
        self._pin_voltages = {p: 0.0 for p in MCU_PIN_NAMES}
        self._output_drives = {
            p: self._initial_outputs.get(p, self.v_low) for p in MCU_DIGITAL_PINS
        }
        self._digital_latched = {p: False for p in MCU_PIN_NAMES}
        self._next_eval_time = 0.0
        self._current_sim_time = 0.0
        self.user_state.clear()
        self.serial_log.clear()
        self._code_error = None
        self._sync_mirror()

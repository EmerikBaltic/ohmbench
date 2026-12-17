"""Qt-free SPICE deck, subcircuit, and ngspice command security validation helpers."""

from __future__ import annotations

import re
from typing import Sequence

from circuitsim.engine.errors import CircuitError


class SpiceSecurityError(CircuitError):
    """Raised when a SPICE netlist, `.SUBCKT`, or command contains unsafe directives."""


# Dot-directives that allow shell/command execution, arbitrary local file reads/writes,
# dynamic library/codemodel loading, or interactive control-block escaping.
FORBIDDEN_SPICE_DOT_DIRECTIVES: frozenset[str] = frozenset(
    {
        ".control",
        ".endc",
        ".include",
        ".inc",
        ".lib",
        ".csparam",
        ".verilog",
        ".hdl",
        ".adms",
        ".codemodel",
        ".osdi",
        ".pre_osdi",
        ".system",
        ".shell",
        ".write",
        ".wrdata",
        ".source",
        ".cd",
        ".echo",
        ".aspice",
        ".rspice",
        ".gnuplot",
        ".hardcopy",
    }
)

# Standalone interactive/OS commands that must never appear as deck cards.
# Deliberately excludes valid SPICE element prefixes like `cd` (capacitor C_d).
FORBIDDEN_SPICE_DECK_WORDS: frozenset[str] = frozenset(
    {
        "shell",
        "sys",
        "system",
        "wrdata",
        "write",
        "source",
        "echo",
        "codemodel",
        "osdi",
        "pre_osdi",
        "unset",
        "alias",
        "unalias",
        "aspice",
        "rspice",
        "gnuplot",
        "hardcopy",
        "quit",
        "exit",
        "rusage",
        "mdump",
        "rdump",
        "remcirc",
        "destroy",
    }
)

# Analysis cards must not appear inside reusable `.SUBCKT` definitions.
FORBIDDEN_SUBCKT_DOT_DIRECTIVES: frozenset[str] = frozenset(
    {
        ".end",
        ".op",
        ".dc",
        ".ac",
        ".tran",
        ".noise",
        ".pz",
        ".tf",
        ".sens",
        ".disto",
        ".fourier",
        ".save",
    }
)

# Strict allowlist of ngspice interactive commands accepted by `NgspiceDriver.run_deck`.
ALLOWED_NGSPICE_COMMANDS: frozenset[str] = frozenset(
    {
        "op",
        "dc",
        "ac",
        "tran",
        "noise",
        "setplot",
        "option",
        "options",
    }
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_SAFE_IDENT_RE = re.compile(r"[^A-Za-z0-9_.\-$]")
_UNSAFE_CMD_METACHARS: tuple[str, ...] = ("\x00", "\n", "\r", ";", "`", "|", ">", "<")


def sanitize_spice_comment(text: str, *, fallback: str = "Ohmbench") -> str:
    """Collapse newlines and strip ASCII control characters from SPICE comments/titles."""
    raw = str(text or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    cleaned = _CONTROL_CHAR_RE.sub("", raw).strip()
    return cleaned or fallback


def sanitize_spice_identifier(text: str, *, fallback: str = "X") -> str:
    """Strip unsafe characters so a SPICE identifier stays a single valid token."""
    raw = sanitize_spice_comment(text, fallback=fallback)
    cleaned = _SAFE_IDENT_RE.sub("_", raw).strip("_")
    return cleaned or fallback


def _split_normalized_lines(lines: Sequence[str] | str) -> list[str]:
    if isinstance(lines, str):
        raw_items: Sequence[str] = (lines,)
    else:
        raw_items = lines
    out: list[str] = []
    for item in raw_items:
        text = str(item or "")
        if "\x00" in text:
            raise SpiceSecurityError("SPICE netlist contains an invalid NUL byte.")
        for part in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            out.append(part.rstrip())
    return out


def validate_spice_deck_lines(
    lines: Sequence[str] | str,
    *,
    context: str = "SPICE deck",
    allow_end: bool = True,
    forbid_subckt_analyses: bool = False,
) -> list[str]:
    """Validate SPICE netlist/subcircuit lines and reject injection or file/shell directives."""
    normalized = _split_normalized_lines(lines)
    for lineno, line in enumerate(normalized, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("*"):
            continue
        if "`" in line:
            raise SpiceSecurityError(
                f"{context} line {lineno}: backtick command substitution is not permitted."
            )

        # Strip optional inline `;` comment before checking leading card token
        code_part = stripped.split(";", 1)[0].strip()
        if not code_part:
            continue
        tokens = code_part.split()
        first = tokens[0].lower()

        if first in FORBIDDEN_SPICE_DOT_DIRECTIVES:
            raise SpiceSecurityError(
                f"{context} line {lineno}: unsafe SPICE directive '{tokens[0]}' is not permitted."
            )
        if forbid_subckt_analyses and first in FORBIDDEN_SUBCKT_DOT_DIRECTIVES:
            raise SpiceSecurityError(
                f"{context} line {lineno}: '{tokens[0]}' directive is not permitted inside a .SUBCKT."
            )
        if not allow_end and first == ".end":
            raise SpiceSecurityError(
                f"{context} line {lineno}: '.end' is not permitted inside a .SUBCKT."
            )
        if first in FORBIDDEN_SPICE_DECK_WORDS:
            raise SpiceSecurityError(
                f"{context} line {lineno}: unsafe SPICE command '{tokens[0]}' is not permitted."
            )
        if first == "set" and not any("=" in tok for tok in tokens[1:]):
            # SPICE netlist cards never begin with bare `set <var>`
            raise SpiceSecurityError(
                f"{context} line {lineno}: unsafe SPICE command 'set' is not permitted."
            )
    return normalized


def validate_spice_subckt_text(text: str, *, context: str = ".SUBCKT") -> str:
    """Validate `.SUBCKT` definition text and return normalized line-joined string."""
    validated = validate_spice_deck_lines(
        text,
        context=context,
        allow_end=False,
        forbid_subckt_analyses=True,
    )
    return "\n".join(validated).strip()


def validate_ngspice_command(cmd: str) -> str:
    """Validate an ngspice command string against the strict analysis allowlist."""
    raw = str(cmd or "")
    for bad in _UNSAFE_CMD_METACHARS:
        if bad in raw:
            raise SpiceSecurityError(
                "Unsafe character or multi-command separator in ngspice command."
            )
    cleaned = raw.strip()
    if not cleaned:
        raise SpiceSecurityError("Empty ngspice command is not permitted.")
    if _CONTROL_CHAR_RE.search(cleaned):
        raise SpiceSecurityError("Control character is not permitted in ngspice command.")
    tokens = cleaned.split()
    verb = tokens[0].lower()
    if verb not in ALLOWED_NGSPICE_COMMANDS:
        raise SpiceSecurityError(
            f"ngspice command '{tokens[0]}' is not permitted (allowed: {', '.join(sorted(ALLOWED_NGSPICE_COMMANDS))})."
        )
    return cleaned

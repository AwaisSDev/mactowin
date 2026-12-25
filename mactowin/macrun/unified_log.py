"""The unified log (os_log, Swift's Logger). A Mac keeps it for Console; here MACTOWIN_LOG=1 writes it to the standard error output, and
MACTOWIN_LOG=ghostty,error only the lines with one of these words. Without that nothing is made of it, and the program is told that no
messages are wanted, which saves it the work."""

from __future__ import annotations

import os
import re
import struct
import sys

from .errnos import strerror
from .libsystem import libc

WANTED = [w for w in os.environ.get("MACTOWIN_LOG", "").lower().split(",") if w]
_KINDS = {0: "default", 1: "info", 2: "debug", 16: "error", 17: "fault"}
_SPEC = re.compile(rb"%(?:\{([^}]*)\})?([-+ #0']*)(\*|\d+)?(?:\.(\*|\d+))?(hh|h|ll|l|j|z|t|L|q)?([diouxXeEfFgGaAcCsSpPnm@%])")


def message(L, fmt: bytes, buf: bytes) -> str:
    """The text of a message from its format and the arguments the compiler packed: two bytes in front, then each with its kind and size."""
    from .exceptions import describe

    args, at = [], 2
    while at + 2 <= len(buf) and len(args) < (buf[1] if len(buf) > 1 else 0):
        kind, size = buf[at] >> 4, buf[at + 1]
        args.append((kind, buf[at + 2:at + 2 + size]))
        at += 2 + size
    left, out, pos = iter(args), [], 0

    def number(raw: bytes, signed: bool) -> int:
        return int.from_bytes(raw, "little", signed=signed)

    for m in _SPEC.finditer(fmt):
        out.append(fmt[pos:m.start()].decode("utf-8", "replace"))
        pos = m.end()
        _what, flags, width, digits, _long, conv = (g.decode() if g else "" for g in m.groups())
        if conv == "%":
            out.append("%")
            continue
        if width == "*":
            width = str(number(next(left, (0, b""))[1], True))
        kind, raw = next(left, (0, b""))
        limit = None
        if kind == 1:                                     # how much of what follows
            limit = number(raw, True)
            kind, raw = next(left, (0, b""))
        elif digits.isdigit():
            limit = int(digits)
        if conv in "sS":
            p = number(raw, False)
            text = "(null)" if not p else (L.m.read(p, limit) if limit is not None and limit >= 0 else L.m.cstr(p)).split(b"\0")[0].decode("utf-8", "replace")
        elif conv == "@":
            p = number(raw, False)
            text = describe(L.m.objc, p) if p else "(null)"
        elif conv == "m":
            text = strerror(struct.unpack("<i", L.m.read(L.errno_addr, 4))[0])
        elif conv in "fFeEgGaA":
            v = struct.unpack("<d", raw)[0] if len(raw) == 8 else 0.0
            text = f"%{flags}{width}.{limit if limit is not None else 6}{conv.replace('a', 'e').replace('A', 'E')}" % v
        elif conv in "pP":
            text = hex(number(raw, False))
        elif conv in "cC":
            text = chr(number(raw, False) & 0x1FFFFF)
        else:
            text = f"%{flags.replace(chr(39), '')}{width}{'d' if conv in 'diu' else conv}" % number(raw, conv in "di")
        out.append(text)
    out.append(fmt[pos:].decode("utf-8", "replace"))
    return "".join(out)


def write(kind: int, where: str, text: str) -> None:
    line = f"[log] {_KINDS.get(kind, kind)} {where}: {text}"
    if WANTED and ("1" in WANTED or any(w in line.lower() for w in WANTED)):
        sys.stderr.write(line + "\n")
        sys.stderr.flush()


def name_of(R, log: int) -> str:
    """subsystem/category"""
    cells = R.data_cells
    names = cells.get("os_log_names", {}).get(log) or next((k for k, v in cells.get("os_logs", {}).items() if v == log), ())
    return "/".join(p.decode("utf-8", "replace") for p in names) or "?"


@libc("mactowin_os_log_named")
def _named(L):
    L.m.objc.data_cells.setdefault("os_log_names", {})[L.arg(0)] = (L.s(1), L.s(2))


@libc("os_log_type_enabled", "os_log_is_enabled", "os_log_is_debug_enabled")
def _enabled(L):
    L.ret(int(bool(WANTED)))


@libc("_os_log_impl", "_os_log_error_impl", "_os_log_debug_impl", "_os_log_fault_impl")
def _log(L):
    """(dso, log, type, format, buf, size)"""
    if not WANTED:
        return
    where = name_of(L.m.objc, L.arg(1))
    try:
        text = message(L, L.s(3), bytes(L.m.read(L.arg(4), L.arg(5) & 0xFFFFFFFF)))
    except Exception as e:  # noqa: BLE001 - a log line is not worth stopping for
        text = f"{L.s(3).decode('utf-8', 'replace')} ({type(e).__name__}: {e})"
    write(L.arg(2) & 0xFF, where, text)


@libc("mactowin_os_logv")
def _logv(L):
    """(log, type, format, arguments): os_log as Swift's library has it, whose arguments are not packed."""
    from .foundation import ns_format

    fmt = re.sub(r"%\{[^}]*\}", "%", L.s(2).decode("utf-8", "replace"))
    write(L.arg(1) & 0xFF, name_of(L.m.objc, L.arg(0)), ns_format(L.m.objc, fmt, L.arg(3)))

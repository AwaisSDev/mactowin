"""terminfo's low-level interface (setupterm, tigetstr...) for programs that use the system's curses library for what a
terminal's keys and commands are. The descriptions of common terminals are ncurses' own, as infocmp prints them."""

from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Dict, Optional, Union

from .libsystem import libc

Description = Dict[str, Union[bool, int, bytes]]
_known: Dict[str, Description] = {}
_ESCAPES = {"E": b"\x1b", "e": b"\x1b", "n": b"\n", "l": b"\n", "r": b"\r", "t": b"\t", "b": b"\b", "f": b"\f", "s": b" ", "a": b"\a"}


def unescaped(text: str) -> bytes:
    """A string of terminfo's source format."""
    out, i = b"", 0
    while i < len(text):
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            octal = re.match(r"[0-7]{1,3}", text[i + 1:])
            if octal:
                out += bytes([int(octal[0], 8) & 0xFF or 0x80])        # (\0 is written \200: a string ends at a zero)
                i += 1 + len(octal[0])
                continue
            out += _ESCAPES.get(text[i + 1], text[i + 1].encode("latin-1"))
            i += 2
        elif c == "^" and i + 1 < len(text):
            out += b"\x7f" if text[i + 1] == "?" else bytes([ord(text[i + 1]) & 0x1F])
            i += 2
        else:
            out += c.encode("latin-1")
            i += 1
    return out


def description(term: str) -> Optional[Description]:
    if not _known:
        text = (Path(__file__).with_name("terminfo.txt")).read_text(encoding="latin-1")
        for block in re.split(r"\n(?=\S)", text.strip()):
            names, *lines = block.split("\n")
            found: Description = {}
            for line in lines:
                cap = line.strip()[:-1]
                m = re.match(r"(\w+)(?:#(\w+)|=(.*))?$", cap, re.S)
                if m:
                    found[m[1]] = int(m[2], 0) if m[2] else unescaped(m[3]) if m[3] is not None else True
            for name in names.rstrip(",").split("|")[:-1]:
                _known[name] = found
    return _known.get(term)


def _now(L) -> Description:
    return L.data.get("terminfo") or {}


@libc("setupterm")
def _setupterm(L):
    """(char *term, int fd, int *result): OK is 0, ERR -1; the result 1, or 0 for a terminal nobody knows."""
    term = L.s(0).decode("latin-1") if L.arg(0) else L.m.env.get("TERM", "dumb")
    found = description(term)
    if found is None and not L.arg(2):
        L.err.write(f"'{term}': unknown terminal type.\n".encode())
        from .runtime import GuestExit

        raise GuestExit(1)
    if L.arg(2):
        L.m.write(L.arg(2), struct.pack("<i", 1 if found is not None else 0))
    if found is not None:
        L.data["terminfo"] = found
        if L.data.get("cur_term"):
            L.m.put_u64(L.data["cur_term"], L.malloc_(16))
    L.ret(0 if found is not None else -1)


@libc("tigetstr")
def _tigetstr(L):
    """The string; NULL when this terminal lacks it, (char *)-1 when it is not a string at all."""
    value = _now(L).get(L.s(0).decode("latin-1"))
    if value is None:
        return L.ret(0)
    if not isinstance(value, bytes):
        return L.ret(-1)
    kept = L.data.setdefault("terminfo_strings", {})
    if value not in kept:
        kept[value] = L.new_cstr(value)
    L.ret(kept[value])


@libc("tigetnum")
def _tigetnum(L):
    value = _now(L).get(L.s(0).decode("latin-1"))
    L.ret(-1 if value is None else -2 if isinstance(value, (bytes, bool)) else value)


@libc("tigetflag")
def _tigetflag(L):
    value = _now(L).get(L.s(0).decode("latin-1"))
    L.ret(0 if value is None else 1 if value is True else -1)


@libc("restartterm")
def _restartterm(L):
    _setupterm(L)


@libc("set_curterm", "del_curterm")
def _curterm(L):
    L.ret(0)

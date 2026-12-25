"""The part of ICU (libicucore) that programs use directly: regular expressions on UTF-16 text.

The text is kept as one character for each UTF-16 unit, so that every position is the one ICU would give."""

from __future__ import annotations

import re
import struct
from typing import Dict, Optional

from .libsystem import libc

OK, ILLEGAL_ARGUMENT, NO_MEMORY, OVERFLOW = 0, 1, 7, 15
SYNTAX, INVALID_STATE, STOPPED = 0x10301, 0x10302, 0x10312
NAMES = {0: "U_ZERO_ERROR", 1: "U_ILLEGAL_ARGUMENT_ERROR", 7: "U_MEMORY_ALLOCATION_ERROR", 8: "U_INDEX_OUTOFBOUNDS_ERROR",
         15: "U_BUFFER_OVERFLOW_ERROR", 0x10300: "U_REGEX_INTERNAL_ERROR", SYNTAX: "U_REGEX_RULE_SYNTAX",
         INVALID_STATE: "U_REGEX_INVALID_STATE", 0x10303: "U_REGEX_BAD_ESCAPE_SEQUENCE"}


class Pattern:
    def __init__(self, source: str, flags: int):
        from .foundation_misc import icu_to_python

        self.source, self.flags = source, flags
        ours = (re.I if flags & 2 else 0) | (re.X if flags & 4 else 0) | (re.M if flags & 8 else 0) | (re.S if flags & 32 else 0)
        self.compiled = re.compile(re.escape(source) if flags & 16 else icu_to_python(source), ours)
        self.text, self.at, self.length = "", 0, 0
        self.start, self.limit, self.appended = 0, 0, 0
        self.match: Optional[re.Match] = None


def units(L, at: int, n: int) -> str:
    """n UTF-16 units (-1: up to a zero)."""
    if n < 0:
        n = 0
        while True:
            chunk = L.m.read(at + 2 * n, 64)
            found = next((i for i in range(32) if chunk[2 * i:2 * i + 2] == b"\0\0"), None)
            if found is not None:
                n += found
                break
            n += 32
    return "".join(map(chr, struct.unpack(f"<{n}H", L.m.read(at, 2 * n))))


def raw(text: str) -> bytes:
    return text.encode("utf-16-le", "surrogatepass")


def _pattern(L) -> Optional[Pattern]:
    return L.m.objc.data_cells.setdefault("uregex", {}).get(L.arg(0))


def _status(L, i: int, code: int = OK) -> bool:
    """Sets a UErrorCode; False when it already said that something went wrong."""
    at = L.arg(i)
    if at and struct.unpack("<i", L.m.read(at, 4))[0] > 0:
        return False
    if at and code:
        L.m.write(at, struct.pack("<i", code))
    return True


def _keep(L, p: Pattern) -> int:
    known: Dict[int, Pattern] = L.m.objc.data_cells.setdefault("uregex", {})
    at = L.malloc_(16)
    known[at] = p
    return at


@libc("uregex_open")
def _open(L):
    if not _status(L, 4):
        return L.ret(0)
    try:
        p = Pattern(units(L, L.arg(0), L.iarg(1)), L.arg(2) & 0xFFFFFFFF)
    except re.error as e:
        if L.arg(3):                                      # UParseError: line, offset, what was before and after
            L.m.write(L.arg(3), struct.pack("<ii", 0, e.pos or 0) + bytes(64))
        _status(L, 4, SYNTAX)
        return L.ret(0)
    L.ret(_keep(L, p))


@libc("uregex_close")
def _close(L):
    if L.m.objc.data_cells.get("uregex", {}).pop(L.arg(0), None) is not None:
        L.free_(L.arg(0))


@libc("uregex_clone")
def _clone(L):
    old = _pattern(L)
    if old is None or not _status(L, 1):
        return L.ret(0)
    new = Pattern.__new__(Pattern)
    new.__dict__.update(old.__dict__, text="", at=0, length=0, start=0, limit=0, appended=0, match=None)
    L.ret(_keep(L, new))


@libc("uregex_pattern")
def _source(L):
    p = _pattern(L)
    data = raw(p.source)
    at = L.malloc_(len(data) + 2)
    L.m.write(at, data + b"\0\0")
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<i", len(data) // 2))
    L.ret(at)


@libc("uregex_flags")
def _flags(L):
    L.ret(_pattern(L).flags)


@libc("uregex_setText")
def _set_text(L):
    p = _pattern(L)
    if p is None or not _status(L, 3):
        return
    p.text, p.at = units(L, L.arg(1), L.iarg(2)), L.arg(1)
    p.start, p.limit, p.appended, p.match = 0, len(p.text), 0, None


@libc("uregex_getText")
def _get_text(L):
    p = _pattern(L)
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<i", len(p.text)))
    L.ret(p.at)


@libc("uregex_reset")
def _reset(L):
    p = _pattern(L)
    if p is not None and _status(L, 2):
        p.start, p.limit, p.appended, p.match = L.iarg(1), len(p.text), 0, None


@libc("uregex_setRegion")
def _region(L):
    p = _pattern(L)
    if p is not None and _status(L, 3):
        p.start, p.limit, p.appended, p.match = L.iarg(1), L.iarg(2), 0, None


@libc("uregex_find", "uregex_matches", "uregex_lookingAt")
def _find(L):
    p, at = _pattern(L), L.iarg(1)
    if p is None or not _status(L, 2):
        return L.ret(0)
    if at >= 0:
        p.start, p.limit = at, len(p.text)
    how = {"uregex_matches": p.compiled.fullmatch, "uregex_lookingAt": p.compiled.match}.get(L.stub_kind, p.compiled.search)
    p.match = how(p.text, p.start, p.limit)
    L.ret(int(p.match is not None))


@libc("uregex_findNext")
def _find_next(L):
    p = _pattern(L)
    if p is None or not _status(L, 1):
        return L.ret(0)
    at = p.start
    if p.match is not None:                               # behind the last one; one further if that was empty
        at = p.match.end() + (p.match.end() == p.match.start())
    p.match = p.compiled.search(p.text, at, p.limit) if at <= p.limit else None
    L.ret(int(p.match is not None))


@libc("uregex_groupCount")
def _count(L):
    L.ret(_pattern(L).compiled.groups)


@libc("uregex_start", "uregex_end", "uregex_start64", "uregex_end64")
def _bounds(L):
    p, group = _pattern(L), L.iarg(1)
    if p is None or not _status(L, 2):
        return L.ret(-1)
    if p.match is None or not 0 <= group <= p.compiled.groups:
        _status(L, 2, INVALID_STATE if p.match is None else 8)
        return L.ret(-1)
    L.ret(p.match.start(group) if "start" in L.stub_kind else p.match.end(group))


@libc("uregex_group")
def _group(L):
    p, group = _pattern(L), L.iarg(1)
    if not _status(L, 4):
        return L.ret(0)
    if p.match is None:
        _status(L, 4, INVALID_STATE)
        return L.ret(0)
    _give(L, L.arg(2), L.iarg(3), p.match.group(group) or "", 4)


def _give(L, at: int, room: int, text: str, status: int) -> int:
    data = raw(text)
    n = len(data) // 2
    if at and room > 0:
        L.m.write(at, data[:2 * room] + (b"\0\0" if n < room else b""))
    if n > room:
        _status(L, status, OVERFLOW)
    L.ret(n)
    return n


def replacement(p: Pattern, form: str) -> str:
    """$1, ${name} and backslashes in a replacement."""
    def one(m):
        if m.group(1):
            return m.group(1)
        number = m.group(2)
        while len(number) > 1 and int(number) > p.compiled.groups:       # ($12 is group 1 and a "2" if there is no 12th)
            number = number[:-1]
        return (p.match.group(int(number)) or "") + m.group(2)[len(number):]
    return re.sub(r"\\(.)|\$(\d+)", one, form, flags=re.S)


def _append(L, p: Pattern, text: str, dest: int, cap: int, status: int) -> None:
    """Writes at *dest, which moves on, as *cap goes down."""
    at, room = L.m.u64(dest), struct.unpack("<i", L.m.read(cap, 4))[0]
    n = _give(L, at, room, text, status)
    L.m.put_u64(dest, at + 2 * min(n, room))
    L.m.write(cap, struct.pack("<i", max(0, room - n)))


@libc("uregex_appendReplacement")
def _append_replacement(L):
    p = _pattern(L)
    if p.match is None:
        _status(L, 5, INVALID_STATE)
        return L.ret(0)
    text = p.text[p.appended:p.match.start()] + replacement(p, units(L, L.arg(1), L.iarg(2)))
    p.appended = p.match.end()
    _append(L, p, text, L.arg(3), L.arg(4), 5)


@libc("uregex_appendTail")
def _append_tail(L):
    p = _pattern(L)
    _append(L, p, p.text[p.appended:], L.arg(1), L.arg(2), 3)


@libc("uregex_replaceAll", "uregex_replaceFirst")
def _replace(L):
    p, form = _pattern(L), units(L, L.arg(1), L.iarg(2))

    def one(m):
        p.match = m
        return replacement(p, form)
    text = p.compiled.sub(one, p.text, count=0 if L.stub_kind.endswith("All") else 1)
    _give(L, L.arg(3), L.iarg(4), text, 5)


@libc("u_strlen")
def _strlen(L):
    L.ret(len(units(L, L.arg(0), -1)))


@libc("u_errorName")
def _error_name(L):
    code = L.iarg(0)
    known = L.m.objc.data_cells.setdefault("u_errorName", {})
    if code not in known:
        known[code] = L.new_cstr(NAMES.get(code, f"U_ERROR_{code}").encode())
    L.ret(known[code])

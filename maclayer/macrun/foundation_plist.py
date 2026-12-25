"""Property lists: NSDictionary/NSArray to and from files and URLs, and NSPropertyListSerialization.
XML, binary and old-style (OpenStep) property lists are read; XML and binary are written."""

from __future__ import annotations

import datetime as dt
import os
import plistlib
import re
from typing import Optional

from .foundation import bool_number, new_array, new_number, new_string, py_str, py_value
from .foundation_extras import _host, _set_error, data_bytes, new_data, url_path
from .foundation_time import date_value, new_date
from .objc import Runtime, classmethod_, host_class, method

host_class("NSPropertyListSerialization", "NSObject")


# ---------------------------------------------------------------------- conversion

def to_plist(R: Runtime, obj: int):
    """Python property-list data for an object graph (strings, numbers, data, dates, arrays, dictionaries)."""
    if not obj:
        return None
    if R.is_kind(obj, "NSString"):
        return py_str(R, obj)
    if R.is_kind(obj, "NSNumber"):
        v = R.state[obj]
        return bool(v[0]) if v[1] in ("c", "B") and v[0] in (0, 1) else v[0]
    if R.is_kind(obj, "NSData"):
        return data_bytes(R, obj)
    if R.is_kind(obj, "NSDate"):
        from .foundation_time import local_datetime

        return local_datetime(date_value(R, obj), dt.timezone.utc).replace(tzinfo=None)
    if R.is_kind(obj, "NSArray") or R.is_kind(obj, "NSSet"):
        items = R.state.get(obj, [])
        return [to_plist(R, o) for o in (items.values() if isinstance(items, dict) else items)]
    if R.is_kind(obj, "NSDictionary"):
        return {str(to_plist(R, k)): to_plist(R, v) for k, v in R.state.get(obj, {}).values()}
    if R.is_kind(obj, "NSURL"):
        return R.send(obj, "absoluteString") and py_str(R, R.send(obj, "absoluteString"))
    return py_str(R, obj)


def from_plist(R: Runtime, value, mutable: bool = False) -> int:
    """Objects for Python property-list data; containers are mutable when asked (or leaves too, as
    NSPropertyListMutableContainersAndLeaves would make them, for strings and data)."""
    if value is None:
        return 0
    if isinstance(value, bool):
        return bool_number(R, value)
    if isinstance(value, int):
        return new_number(R, value, "q")
    if isinstance(value, float):
        return new_number(R, value, "d")
    if isinstance(value, str):
        return new_string(R, value)
    if isinstance(value, (bytes, bytearray)):
        return new_data(R, bytes(value))
    if isinstance(value, dt.datetime):
        when = value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
        return new_date(R, when.timestamp())
    if isinstance(value, plistlib.UID):
        return new_number(R, value.data, "q")
    if isinstance(value, (list, tuple)):
        return new_array(R, [from_plist(R, v, mutable) for v in value], mutable)
    if isinstance(value, dict):
        d = R.alloc(R.host("NSMutableDictionary" if mutable else "NSDictionary"))
        entries = {}
        for k, v in value.items():
            key = new_string(R, str(k))
            entries[py_value(R, key)] = (key, from_plist(R, v, mutable))
        R.state[d] = entries
        return d
    return 0


# ---------------------------------------------------------------------- reading and writing

def parse_openstep(text: str):
    """An old-style (OpenStep/NeXT) property list: { key = value; }, ( a, b ), <hex data>, "strings"."""
    pos = [0]

    def ws():
        while True:
            m = re.compile(r"\s+|//[^\n]*|/\*.*?\*/", re.S).match(text, pos[0])
            if not m or not m.group(0):
                return
            pos[0] = m.end()

    def value():
        ws()
        ch = text[pos[0]:pos[0] + 1]
        if ch == "{":
            pos[0] += 1
            out = {}
            while True:
                ws()
                if text[pos[0]:pos[0] + 1] == "}":
                    pos[0] += 1
                    return out
                k = value()
                ws()
                if text[pos[0]:pos[0] + 1] == "=":
                    pos[0] += 1
                    out[k] = value()
                else:
                    out[k] = k
                ws()
                if text[pos[0]:pos[0] + 1] == ";":
                    pos[0] += 1
        if ch == "(":
            pos[0] += 1
            items = []
            while True:
                ws()
                if text[pos[0]:pos[0] + 1] == ")":
                    pos[0] += 1
                    return items
                items.append(value())
                ws()
                if text[pos[0]:pos[0] + 1] == ",":
                    pos[0] += 1
        if ch == "<":
            end = text.index(">", pos[0])
            raw = re.sub(r"\s+", "", text[pos[0] + 1:end])
            pos[0] = end + 1
            return bytes.fromhex(raw)
        if ch in ('"', "'"):
            out = []
            i = pos[0] + 1
            while text[i] != ch:
                if text[i] == "\\":
                    i += 1
                    esc = text[i]
                    code = re.compile(r"U([0-9A-Fa-f]{1,4})|([0-7]{1,3})").match(text, i)
                    if code:
                        out.append(chr(int(code[1], 16)) if code[1] else bytes([int(code[2], 8) & 0xFF]).decode("mac-roman"))
                        i = code.end() - 1
                    else:
                        out.append({"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}.get(esc, esc))
                else:
                    out.append(text[i])
                i += 1
            pos[0] = i + 1
            return "".join(out)
        m = re.compile(r"[A-Za-z0-9_$+/:.\-]+").match(text, pos[0])
        if not m:
            raise ValueError(f"unexpected {ch!r} at {pos[0]}")
        pos[0] = m.end()
        return m.group(0)

    v = value()
    ws()
    return v


def load_plist(data: bytes):
    """(value, format): format 1 OpenStep, 100 XML, 200 binary (NSPropertyListFormat)."""
    try:
        fmt = 200 if data.startswith(b"bplist") else 100
        return plistlib.loads(data), fmt
    except Exception:  # noqa: BLE001 - maybe old-style
        pass
    for enc in ("utf-8", "utf-16"):
        try:
            return parse_openstep(data.decode(enc)), 1
        except (UnicodeDecodeError, ValueError, IndexError):
            continue
    return None, 0


def _read_file(R: Runtime, obj: int) -> Optional[bytes]:
    if not obj:
        return None
    path = url_path(R, obj) if R.is_kind(obj, "NSURL") else py_str(R, obj)
    try:
        with open(_host(R, path), "rb") as f:
            return f.read()
    except OSError:
        return None


def _write_file(R: Runtime, target: int, value, binary: bool = False) -> bool:
    path = url_path(R, target) if R.is_kind(target, "NSURL") else py_str(R, target)
    host = _host(R, path)
    try:
        data = plistlib.dumps(_clean(value), fmt=plistlib.FMT_BINARY if binary else plistlib.FMT_XML)
        tmp = host + ".maclayer-tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, host)
        return True
    except (OSError, TypeError, OverflowError):
        return False


def _clean(value):
    """plistlib refuses None; property lists cannot hold it."""
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_clean(v) for v in value if v is not None]
    return value


def _container(R: Runtime, data: Optional[bytes], kind: type, mutable: bool) -> int:
    if data is None:
        return 0
    value, _fmt = load_plist(data)
    if not isinstance(value, kind):
        return 0
    return from_plist(R, value, mutable)


# ---------------------------------------------------------------------- NSDictionary / NSArray

def _is_mutable_cls(R: Runtime, cls_addr: int, base: str) -> bool:
    c = R.by_addr.get(cls_addr)
    k = c
    while k is not None:
        if k.name == "NSMutable" + base[2:]:
            return True
        k = k.superclass
    return False


@classmethod_("NSDictionary", "dictionaryWithContentsOfFile:", "dictionaryWithContentsOfURL:",
              "dictionaryWithContentsOfURL:error:")
def _dict_contents(R, cls, sel):
    d = _container(R, _read_file(R, R.x(2)), dict, _is_mutable_cls(R, cls, "NSDictionary"))
    if not d and sel.endswith("error:"):
        _set_error(R, R.x(3), "The file couldn't be opened.", 260)
    R.ret(d)


@method("NSDictionary", "initWithContentsOfFile:", "initWithContentsOfURL:", "initWithContentsOfURL:error:")
def _dict_init_contents(R, obj, sel):
    data = _read_file(R, R.x(2))
    value, _ = load_plist(data) if data is not None else (None, 0)
    if not isinstance(value, dict):
        if sel.endswith("error:"):
            _set_error(R, R.x(3), "The file couldn't be opened.", 260)
        return R.ret(0)
    src = from_plist(R, value, R.is_kind(obj, "NSMutableDictionary"))
    R.state[obj] = R.state[src]
    R.ret(obj)


@classmethod_("NSArray", "arrayWithContentsOfFile:", "arrayWithContentsOfURL:", "arrayWithContentsOfURL:error:")
def _array_contents(R, cls, sel):
    a = _container(R, _read_file(R, R.x(2)), list, _is_mutable_cls(R, cls, "NSArray"))
    if not a and sel.endswith("error:"):
        _set_error(R, R.x(3), "The file couldn't be opened.", 260)
    R.ret(a)


@method("NSArray", "initWithContentsOfFile:", "initWithContentsOfURL:", "initWithContentsOfURL:error:")
def _array_init_contents(R, obj, sel):
    data = _read_file(R, R.x(2))
    value, _ = load_plist(data) if data is not None else (None, 0)
    if not isinstance(value, list):
        return R.ret(0)
    src = from_plist(R, value, R.is_kind(obj, "NSMutableArray"))
    R.state[obj] = R.state[src]
    R.ret(obj)


@method("NSDictionary", "writeToFile:atomically:", "writeToURL:atomically:")
def _dict_write(R, obj, sel):
    R.ret(1 if _write_file(R, R.x(2), to_plist(R, obj)) else 0)


@method("NSDictionary", "writeToURL:error:")
def _dict_write_error(R, obj, sel):
    ok = _write_file(R, R.x(2), to_plist(R, obj))
    if not ok:
        _set_error(R, R.x(3), "The file couldn't be saved.", 512)
    R.ret(1 if ok else 0)


@method("NSArray", "writeToFile:atomically:", "writeToURL:atomically:")
def _array_write(R, obj, sel):
    R.ret(1 if _write_file(R, R.x(2), to_plist(R, obj)) else 0)


@method("NSArray", "writeToURL:error:")
def _array_write_error(R, obj, sel):
    ok = _write_file(R, R.x(2), to_plist(R, obj))
    if not ok:
        _set_error(R, R.x(3), "The file couldn't be saved.", 512)
    R.ret(1 if ok else 0)


@method("NSString", "propertyList", "propertyListFromStringsFileFormat")
def _string_plist(R, obj, sel):
    text = py_str(R, obj)
    if sel == "propertyListFromStringsFileFormat":
        value = parse_openstep("{" + text + "}")
    else:
        value, _ = load_plist(text.encode("utf-8"))
    R.ret(from_plist(R, value))


# ---------------------------------------------------------------------- NSPropertyListSerialization

@classmethod_("NSPropertyListSerialization", "propertyListWithData:options:format:error:",
              "propertyListFromData:mutabilityOption:format:errorDescription:")
def _pls_read(R, cls, sel):
    data = data_bytes(R, R.x(2)) if R.x(2) else b""
    value, fmt = load_plist(data)
    if fmt == 0:
        if sel.startswith("propertyListWith"):
            _set_error(R, R.x(5), "The data couldn't be read because it isn't in the correct format.", 3840)
        elif R.x(5):
            R.m.put_u64(R.x(5), new_string(R, "Unexpected character in property list"))
        return R.ret(0)
    if R.x(4):
        R.m.put_u64(R.x(4), fmt)
    R.ret(from_plist(R, value, bool(R.x(3) & 3)))


@classmethod_("NSPropertyListSerialization", "propertyListWithStream:options:format:error:")
def _pls_stream(R, cls, sel):
    R.ret(0)


@classmethod_("NSPropertyListSerialization", "dataWithPropertyList:format:options:error:",
              "dataFromPropertyList:format:errorDescription:")
def _pls_write(R, cls, sel):
    value = _clean(to_plist(R, R.x(2)))
    binary = R.x(3) == 200
    try:
        data = plistlib.dumps(value, fmt=plistlib.FMT_BINARY if binary else plistlib.FMT_XML)
    except (TypeError, OverflowError) as e:
        if sel.startswith("dataWith"):
            _set_error(R, R.x(5), f"Property list invalid for format: {e}", 3851)
        elif R.x(4):
            R.m.put_u64(R.x(4), new_string(R, str(e)))
        return R.ret(0)
    R.ret(new_data(R, data))


@classmethod_("NSPropertyListSerialization", "propertyList:isValidForFormat:")
def _pls_valid(R, cls, sel):
    try:
        plistlib.dumps(to_plist(R, R.x(2)))
        R.ret(1)
    except (TypeError, OverflowError):
        R.ret(0)

"""Foundation for emulated macOS programs: NSObject, NSString, collections, notifications,
timers, bundles, user defaults... implemented in Python on top of objc.Runtime.

Host objects keep their contents in Python (Runtime.state, keyed by the object's address);
compiled code only ever sees pointers to them, as it would with Apple's (opaque) classes.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import struct
import time
from typing import Callable, List, Optional

from . import containers, encodings as _encodings
from .libsystem import libc
from .objc import Runtime, classmethod_, data_provider, host_class, method

# ======================================================================= helpers used everywhere

host_class("__NSStackBlock", "NSObject")
host_class("__NSMallocBlock", "NSObject")
host_class("__NSGlobalBlock", "NSObject")
for _n in ("NSString", "NSNumber", "NSArray", "NSDictionary", "NSSet", "NSProcessInfo", "NSNotification",
           "NSNotificationCenter", "NSTimer", "NSRunLoop", "NSAutoreleasePool", "NSBundle", "NSUserDefaults",
           "NSDate", "NSThread", "NSException", "NSValue", "NSNull", "NSData", "NSFileManager",
           "NSURL", "NSUUID", "NSOperationQueue", "NSLocale", "NSDateFormatter"):
    host_class(_n, "NSObject")
host_class("NSCharacterSet", "NSObject", 8)
host_class("NSMutableString", "NSString")
host_class("__NSCFConstantString", "NSString")
host_class("NSMutableArray", "NSArray")
host_class("NSMutableDictionary", "NSDictionary")
host_class("NSMutableSet", "NSSet")
host_class("NSMutableData", "NSData")


def py_str(R: Runtime, obj: int) -> str:
    """The Python text of an NSString (constant, created by Foundation, or anything with -description)."""
    if not obj:
        return ""
    v = R.state.get(obj)
    if type(v) is str:
        return v
    c = R.class_of(obj)
    if c.name == "__NSCFConstantString":
        m = R.m
        flags = struct.unpack("<I", m.read(obj + 8, 4))[0]
        ptr, length = m.u64(obj + 16), m.u64(obj + 24)
        if flags & 0x10 and not flags & 0x8:   # UTF-16 constant (non-ASCII literal)
            text = m.read(ptr, 2 * length).decode("utf-16-le", "replace")
        else:
            text = m.read(ptr, length).decode("utf-8", "replace")
        R.state[obj] = text
        return text
    if R.is_kind(obj, "NSString") and obj in R.state:
        return str(R.state[obj])
    if c.guest and R.is_kind(obj, "NSString"):
        # a string object of the program's own (e.g. Swift's native strings): ask it for its characters
        n = R.send(obj, "length")
        if n == 0:
            return ""
        buf = R.m.libc.malloc_(2 * n)
        try:
            R.send(obj, "getCharacters:range:", buf, 0, n)
            return R.m.read(buf, 2 * n).decode("utf-16-le", "replace")
        finally:
            R.m.libc.free_(buf)
    if R.responds(obj, "description"):
        d = R.send(obj, "description")
        if d and d != obj:
            return py_str(R, d)
    return f"<{c.name}: {obj:#x}>"


def new_string(R: Runtime, text: str, cls: str = "NSString") -> int:
    obj = R.alloc(R.host(cls))
    R.state[obj] = text
    return obj


def cstring(R: Runtime, text: str) -> int:
    """A C string kept alive for the program's lifetime (cached per text)."""
    key = "cstr:" + text
    addr = R.data_cells.get(key)
    if addr is None:
        b = text.encode("utf-8", "surrogateescape") + b"\0"
        addr = R.m.libc.malloc_(len(b))
        R.m.write(addr, b)
        R.data_cells[key] = addr
    return addr


def new_number(R: Runtime, value, kind: str = "q") -> int:
    obj = R.alloc(R.host("NSNumber"))
    R.state[obj] = (value, kind)
    return obj


def bool_number(R: Runtime, value) -> int:
    """@YES / @NO: like macOS's kCFBooleanTrue and kCFBooleanFalse, one shared object each."""
    cells = R.data_cells.setdefault("booleans", {})
    v = 1 if value else 0
    if v not in cells:
        cells[v] = new_number(R, v, "c")
    return cells[v]


def new_array(R: Runtime, items: List[int], mutable: bool = False) -> int:
    obj = R.alloc(R.host("NSMutableArray" if mutable else "NSArray"))
    R.state[obj] = list(items)
    return obj


class GuestKey:
    """An object of the program's own class with its own -hash and -isEqual:, as a dictionary key."""

    __slots__ = ("R", "obj", "_hash")

    def __init__(self, R: Runtime, obj: int, known: Optional[int] = None):
        self.R, self.obj, self._hash = R, obj, R.send(obj, "hash") if known is None else known

    def __hash__(self) -> int:
        return self._hash

    def __eq__(self, other) -> bool:
        return isinstance(other, GuestKey) and (self.obj == other.obj or self._hash == other._hash and
                                                bool(self.R.send(self.obj, "isEqual:", other.obj) & 0xFF))


def _value_key(R: Runtime, obj: int):
    """The value of an immutable value object (a URL, a date, data...), or None for other objects."""
    c = R.class_of(obj)
    found = R.lookup(c, "hash")
    if found is not None and found[0] == "guest" and R.lookup(c, "isEqual:")[0] == "guest":
        return ("g", GuestKey(R, obj))
    v = R.state.get(obj)
    if v is None:
        return None
    while c is not None and c.guest:
        c = c.superclass
    name = c.name if c is not None else ""
    if name == "NSURL" and isinstance(v, tuple):
        return v
    if name in ("NSUUID", "NSIndexPath"):
        return (name, v)
    if name in ("NSDate", "__NSTaggedDate") and isinstance(v, (int, float)):
        return ("d", v)
    if name in ("NSData", "NSMutableData"):
        from .foundation_extras import data_bytes
        return ("b", data_bytes(R, obj))
    if name in ("NSArray", "NSMutableArray") and isinstance(v, list):
        return ("a", tuple(py_value(R, o) for o in v))
    if name in ("NSSet", "NSMutableSet") and isinstance(v, dict):
        return ("S", frozenset(v))
    if name in ("NSDictionary", "NSMutableDictionary") and isinstance(v, dict):
        return ("D", frozenset((k, py_value(R, e[1])) for k, e in v.items()))
    return None


def py_value(R: Runtime, obj: int):
    """A Python value for an object, for comparisons and dictionary keys."""
    if not obj:
        return None
    if R.is_kind(obj, "NSString"):
        return ("s", py_str(R, obj))
    v = R.state.get(obj)
    if R.is_kind(obj, "NSNumber"):
        return ("n", v[0])
    return _value_key(R, obj) or ("o", obj)


def to_python(R: Runtime, obj: int):
    """Plain Python data for property lists (NSUserDefaults, descriptions)."""
    if not obj:
        return None
    if R.is_kind(obj, "NSString"):
        return py_str(R, obj)
    if R.is_kind(obj, "NSNumber"):
        return R.state[obj][0]
    if R.is_kind(obj, "NSArray"):
        return [to_python(R, o) for o in R.state.get(obj, [])]
    if R.is_kind(obj, "NSDictionary"):
        return {str(to_python(R, k)): to_python(R, v) for k, v in R.state.get(obj, {}).values()}
    return py_str(R, obj)


def from_python(R: Runtime, value) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        return new_number(R, int(value), "c")
    if isinstance(value, int):
        return new_number(R, value, "q")
    if isinstance(value, float):
        return new_number(R, value, "d")
    if isinstance(value, str):
        return new_string(R, value)
    if isinstance(value, list):
        return new_array(R, [from_python(R, v) for v in value])
    if isinstance(value, dict):
        d = R.alloc(R.host("NSDictionary"))
        R.state[d] = {("s", k): (new_string(R, k), from_python(R, v)) for k, v in value.items()}
        return d
    return 0


_SPEC = re.compile(r"%(\d+\$)?([-+ #0']*)(\*(?:\d+\$)?|\d+)?(?:\.(\*(?:\d+\$)?|\d+)?)?(hh|h|ll|l|j|z|t|L|q)?"
                   r"([@diouxXDUOeEfFgGaAcCsSp%])")


_VARIABLE = re.compile(r"%(?:(\d+)\$)?#@(\w+)@")
_FEW = {"ru", "uk", "be", "sr", "hr", "bs", "pl", "cs", "sk"}


def plural(n: float, language: str) -> str:
    """The plural form of a number: one, few, many or other."""
    if language in ("ja", "zh", "ko", "th", "vi", "id", "ms"):
        return "other"
    if language in ("fr", "pt", "hi"):
        return "one" if 0 <= n < 2 else "other"
    if language in _FEW and n == int(n):
        ten, hundred = n % 10, n % 100
        if language in ("cs", "sk"):
            return "one" if n == 1 else "few" if 2 <= n <= 4 else "other"
        if n == 1 if language == "pl" else ten == 1 and hundred != 11:
            return "one"
        return "few" if 2 <= ten <= 4 and not 12 <= hundred <= 14 else "other" if language in ("sr", "hr", "bs") else "many"
    return "one" if n == 1 else "other"


class Plural(str):
    """A text of a .stringsdict file: which of its forms is meant depends on the numbers put into it."""
    entry: dict = {}
    language = "en"

    @staticmethod
    def of(entry: dict, language: str) -> "Plural":
        p = Plural(entry.get("NSStringLocalizedFormatKey", ""))
        p.entry, p.language = entry, language
        return p

    def expand(self, value: Callable[[int, str], float]) -> str:
        """The format to use. value(position, the kind of number) is an argument."""
        def numbered(text: str, first: int, own: bool) -> str:
            """Every conversion with its argument's position; own: all of them mean the variable's number."""
            at = [first]

            def one(mt) -> str:
                if mt[0] == "%%":
                    return mt[0]
                if mt[0].startswith("%arg"):
                    return "%arg"
                if re.match(r"%\d+\$", mt[0]):
                    return mt[0]
                at[0] += 1
                return f"%{first if own else at[0] - 1}$" + mt[0][1:]
            return re.sub(r"%%|%arg|%(?:\d+\$)?#@\w+@|" + _SPEC.pattern, one, text)

        def form(mt) -> str:
            place, variable = int(mt[1] or 1), self.entry.get(mt[2]) or {}
            kind = variable.get("NSStringFormatValueTypeKey", "d")
            n = value(place, kind)
            text = variable.get("zero") if n == 0 else None
            text = text if text is not None else variable.get(plural(abs(n), self.language), variable.get("other", ""))
            return put(numbered(text, place, True).replace("%arg", f"%{place}${kind}"))

        def put(text: str) -> str:
            return _VARIABLE.sub(form, text)
        return put(numbered(str(self), 1, False))


def ns_format(R: Runtime, fmt: str, va: int, show: Optional[Callable[[int], str]] = None) -> str:
    """Format like +[NSString stringWithFormat:] (adds %@) with Apple-ABI variadic arguments at va. show: the text of an object."""
    m = R.m
    if isinstance(fmt, Plural):
        def number_at(place: int, kind: str) -> float:
            at = va
            if m.ARCH == "x86_64":
                from .x86_64 import format_kinds

                at = m.variadic(va, format_kinds("%d" * (place - 1) + "%" + kind))
            v = m.u64(at + 8 * (place - 1))
            if kind[-1:] in "eEfFgGaA":
                return struct.unpack("<d", struct.pack("<Q", v))[0]
            wide = "l" in kind or "q" in kind or "j" in kind or "z" in kind
            return struct.unpack("<q" if wide else "<i", struct.pack("<Q" if wide else "<I", v if wide else v & 0xFFFFFFFF))[0]
        fmt = fmt.expand(number_at)
    if m.ARCH == "x86_64":
        from .x86_64 import format_kinds

        va = m.variadic(va, format_kinds(fmt))
    pos = [0]                                    # every argument takes one 8-byte slot

    def nxt() -> int:
        pos[0] += 1
        return m.u64(va + 8 * (pos[0] - 1))

    def given(text: Optional[str]) -> Optional[str]:
        """A width or precision that is itself an argument: "*" or "*2$"."""
        if text and text[0] == "*":
            v = m.u64(va + 8 * (int(text[1:-1]) - 1)) if len(text) > 1 else nxt()
            return str(struct.unpack("<i", struct.pack("<I", v & 0xFFFFFFFF))[0])
        return text

    out: List[str] = []
    last = 0
    for mt in _SPEC.finditer(fmt):
        out.append(fmt[last:mt.start()])
        last = mt.end()
        number, flags, width, prec, length, conv = mt.groups()
        if conv == "%":
            out.append("%")
            continue
        width, prec = given(width), given(prec)
        if width and width[0] == "-":
            flags, width = (flags or "") + "-", width[1:]
        if prec and prec[0] == "-":
            prec = None                          # (a negative precision is none)
        flags = (flags or "").replace("'", "")
        spec = "%" + flags + (width or "") + (("." + prec) if prec is not None else "")
        v = m.u64(va + 8 * (int(number[:-1]) - 1)) if number else nxt()
        if conv == "@":
            out.append((("%" + flags.replace("0", "") + (width or "") + "s") % (show or (lambda o: py_str(R, o)))(v)))
        elif conv in "diouxXDUO":
            bits = 64 if length in ("l", "ll", "q", "j", "z", "t") or conv in "DUO" else 16 if length == "h" else \
                8 if length == "hh" else 32
            v &= (1 << bits) - 1
            if conv in "diD" and v >> (bits - 1):
                v -= 1 << bits
            text = (spec + ("d" if conv in "diuDU" else conv.lower() if conv == "O" else conv)) % v
            out.append(text.replace("0o", "0", 1) if conv in "oO" else text)
        elif conv in "eEfFgGaA":
            f = struct.unpack("<d", struct.pack("<Q", v))[0]
            out.append(float.hex(f) if conv in "aA" else (spec + conv) % f)
        elif conv in "cC":
            out.append(chr(v & 0x1FFFFF))
        elif conv == "s":
            s = m.cstr(v).decode("utf-8", "replace") if v else "(null)"
            out.append((spec + "s") % s)
        elif conv == "S":
            units = []
            while v and m.u16(v + 2 * len(units)):
                units.append(m.u16(v + 2 * len(units)))
            out.append(struct.pack(f"<{len(units)}H", *units).decode("utf-16-le", "replace") if v else "(null)")
        elif conv == "p":
            out.append("0x%x" % v)
    out.append(fmt[last:])
    return "".join(out)


# ======================================================================= NSObject

@classmethod_("NSObject", "alloc", "allocWithZone:")
def _alloc(R, cls, sel):
    c = R.by_addr[cls]
    if sel == "alloc":
        # +alloc goes through +allocWithZone:, which class clusters override to pick a concrete class
        found = R.lookup(c.meta, "allocWithZone:") if c.meta is not None else None
        if found is not None and found[0] == "guest":
            return R.ret(R.send(cls, "allocWithZone:", 0))
    R.ret(R.alloc(c))
    if R.sending is not None:
        R.sending.remember_size(c)


@classmethod_("NSObject", "new")
def _new(R, cls, sel):
    obj = R.send(cls, "alloc")
    R.ret(R.send(obj, "init"))


@classmethod_("NSObject", "class", "self")
def _class_self(R, cls, sel):
    R.ret(cls)


@classmethod_("NSObject", "superclass")
def _class_superclass(R, cls, sel):
    c = R.by_addr[cls]
    R.ret(c.superclass.addr if c.superclass else 0)


@classmethod_("NSObject", "initialize", "load")
def _initialize(R, cls, sel):
    pass


@classmethod_("NSObject", "instancesRespondToSelector:")
def _instances_respond(R, cls, sel):
    R.ret(1 if R.lookup(R.by_addr[cls], R.sel_name(R.x(2))) else 0)


@classmethod_("NSObject", "description", "className")
def _class_description(R, cls, sel):
    R.ret(new_string(R, R.by_addr[cls].public))


@classmethod_("NSObject", "isSubclassOfClass:")
def _is_subclass(R, cls, sel):
    k = R.by_addr[cls]
    while k is not None:
        if k.addr == R.x(2):
            return R.ret(1)
        k = k.superclass
    R.ret(0)


@method("NSObject", "init", "self", "retain", "autorelease", "copyWithZone:", "mutableCopyWithZone:")
def _init(R, obj, sel):
    R.ret(obj)


@method("NSObject", "copy", "mutableCopy")
def _copy(R, obj, sel):
    """The copy is what the class's own -copyWithZone: makes."""
    zoned = sel + "WithZone:"
    found = R.lookup(R.class_of(obj), zoned)
    R.ret(R.send(obj, zoned, 0) if found is not None and found[1] is not _init else obj)


@method("NSObject", "release", "dealloc")
def _release(R, obj, sel):
    pass


@method("NSObject", "class")
def _class(R, obj, sel):
    R.ret(R.class_of(obj).addr)


@method("NSObject", "superclass")
def _superclass(R, obj, sel):
    c = R.class_of(obj).superclass
    R.ret(c.addr if c else 0)


@method("NSObject", "isKindOfClass:")
def _is_kind(R, obj, sel):
    target = R.x(2)
    k = R.class_of(obj)
    while k is not None:
        if k.addr == target:
            return R.ret(1)
        k = k.superclass
    R.ret(0)


@method("NSObject", "isMemberOfClass:")
def _is_member(R, obj, sel):
    R.ret(1 if R.class_of(obj).addr == R.x(2) else 0)


@method("NSObject", "respondsToSelector:")
def _responds(R, obj, sel):
    R.ret(1 if R.implements(obj, R.sel_name(R.x(2))) else 0)


@method("NSObject", "conformsToProtocol:")
@classmethod_("NSObject", "conformsToProtocol:")
def _conforms(R, obj, sel):
    from .objc import _protocol_name, class_conforms

    if not R.x(2):
        return R.ret(0)
    c, name = R.by_addr.get(obj) or R.class_of(obj), _protocol_name(R, R.x(2))
    # what the framework classes adopt is only partly listed: these two go by what they can do
    can = {"NSCoding": "encodeWithCoder:", "NSSecureCoding": "encodeWithCoder:", "NSCopying": "copyWithZone:",
           "NSMutableCopying": "mutableCopyWithZone:", "NSTextInputClient": "insertText:replacementRange:"}.get(name)
    found = R.lookup(c, can) if can else None
    R.ret(int(class_conforms(R, c, name) or bool(found) and found[1] is not _init))


@method("NSObject", "isEqual:")
def _is_equal(R, obj, sel):
    R.ret(1 if obj == R.x(2) else 0)


@method("NSObject", "hash")
def _hash(R, obj, sel):
    R.ret(obj >> 4)


@method("NSObject", "description", "debugDescription")
def _description(R, obj, sel):
    R.ret(new_string(R, f"<{R.class_of(obj).public}: {obj:#x}>"))


@method("NSObject", "performSelector:", "performSelector:withObject:", "performSelector:withObject:withObject:")
def _perform(R, obj, sel):
    name = R.sel_name(R.x(2))
    args = [R.x(3), R.x(4)][: sel.count(":") - 1]
    R.ret(R.send(obj, name, *args))


@method("NSObject", "performSelectorOnMainThread:withObject:waitUntilDone:", "performSelector:withObject:afterDelay:")
def _perform_later(R, obj, sel):
    name, arg = R.sel_name(R.x(2)), R.x(3)
    delay = R.d(0) if "afterDelay" in sel else 0.0
    from .appkit import gui

    if "waitUntilDone" in sel and R.x(4) & 0xFF:
        R.send(obj, name, *([arg] if name.endswith(":") else []))
        return
    gui(R).after(delay, lambda: R.send(obj, name, *([arg] if name.endswith(":") else [])))


# ======================================================================= blocks as objects

@method("__NSStackBlock", "copy")
@method("__NSMallocBlock", "copy")
def _block_copy_msg(R, obj, sel):
    R.ret(R.m.call(R.m.stub_for("__Block_copy"), obj))


@method("__NSGlobalBlock", "copy")
def _block_copy_self(R, obj, sel):
    R.ret(obj)


# ======================================================================= NSString

@classmethod_("NSString", "string")
def _string_empty(R, cls, sel):
    R.ret(new_string(R, "", R.by_addr[cls].name))


@classmethod_("NSString", "stringWithUTF8String:", "stringWithCString:", "stringWithCString:encoding:")
def _string_utf8(R, cls, sel):
    p = R.x(2)
    R.ret(new_string(R, R.m.cstr(p).decode("utf-8", "replace"), R.by_addr[cls].name) if p else 0)


@classmethod_("NSString", "stringWithString:")
def _string_with_string(R, cls, sel):
    R.ret(new_string(R, py_str(R, R.x(2)), R.by_addr[cls].name))


@classmethod_("NSString", "stringWithFormat:", "localizedStringWithFormat:")
def _string_format(R, cls, sel):
    R.ret(new_string(R, ns_format(R, py_str(R, R.x(2)), R.m.sp), R.by_addr[cls].name))


@classmethod_("NSString", "stringWithFormat:arguments:")
def _string_format_va(R, cls, sel):
    R.ret(new_string(R, ns_format(R, py_str(R, R.x(2)), R.x(3)), R.by_addr[cls].name))


@method("NSString", "init")
def _string_init(R, obj, sel):
    R.state.setdefault(obj, "")
    R.ret(obj)


@method("NSString", "initWithUTF8String:", "initWithCString:encoding:")
def _string_init_utf8(R, obj, sel):
    raw = R.m.cstr(R.x(2))
    if sel == "initWithCString:encoding:":
        text = decode_bytes(raw, R.x(3))
        if text is None:
            return R.ret(0)
        R.state[obj] = text
    else:
        R.state[obj] = raw.decode("utf-8", "replace")
    R.ret(obj)


def _utf16_units(R: Runtime, ptr: int, n: int) -> str:
    return R.m.read(ptr, 2 * n).decode("utf-16-le", "surrogatepass") if n and ptr else ""


@method("NSString", "initWithCharacters:length:", "initWithCharactersNoCopy:length:freeWhenDone:")
def _string_init_chars(R, obj, sel):
    R.state[obj] = _utf16_units(R, R.x(2), R.x(3))
    R.ret(obj)


@classmethod_("NSString", "stringWithCharacters:length:")
def _string_with_chars(R, cls, sel):
    R.ret(new_string(R, _utf16_units(R, R.x(2), R.x(3)), R.by_addr[cls].name if R.by_addr[cls].name in
                     ("NSString", "NSMutableString") else "NSString"))


@method("NSString", "initWithString:")
def _string_init_string(R, obj, sel):
    R.state[obj] = py_str(R, R.x(2))
    R.ret(obj)


@method("NSString", "initWithFormat:")
def _string_init_format(R, obj, sel):
    R.state[obj] = ns_format(R, py_str(R, R.x(2)), R.m.sp)
    R.ret(obj)


@method("NSString", "initWithFormat:arguments:")
def _string_init_format_va(R, obj, sel):
    R.state[obj] = ns_format(R, py_str(R, R.x(2)), R.x(3))
    R.ret(obj)


@method("NSString", "initWithBytes:length:encoding:", "initWithBytesNoCopy:length:encoding:freeWhenDone:")
def _string_init_bytes(R, obj, sel):
    data = R.m.read(R.x(2), R.x(3)) if R.x(3) else b""
    text = decode_bytes(data, R.x(4))
    if text is None:
        return R.ret(0)
    R.state[obj] = text
    if sel.endswith("freeWhenDone:") and R.x(5) & 0xFF and R.x(2):
        R.m.libc.free_(R.x(2))
    R.ret(obj)


@method("NSString", "description", "copy", "copyWithZone:", "self")
def _string_self(R, obj, sel):
    if R.is_kind(obj, "NSMutableString") and sel != "description":
        return R.ret(new_string(R, py_str(R, obj)))
    R.ret(obj)


@method("NSString", "mutableCopy")
def _string_mutable_copy(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj), "NSMutableString"))


@method("NSString", "UTF8String", "cString", "fileSystemRepresentation")
def _string_utf8string(R, obj, sel):
    R.ret(cstring(R, py_str(R, obj)))


@method("NSString", "cStringUsingEncoding:")
def _string_cstring_enc(R, obj, sel):
    R.ret(cstring(R, py_str(R, obj)))


@method("NSString", "getCString:maxLength:encoding:")
def _string_get_cstring(R, obj, sel):
    b = py_str(R, obj).encode()
    if len(b) + 1 > R.x(3):
        return R.ret(0)
    R.m.write(R.x(2), b + b"\0")
    R.ret(1)


@method("NSString", "length")
def _string_length(R, obj, sel):
    s = py_str(R, obj)
    if len(s) > 4096:                                      # (nothing is laid out for the sake of its length alone)
        return R.ret(len(utf16(R, s)) // 2)
    u = s.encode("utf-16-le", "surrogatepass")
    R.ret(len(u) // 2)
    lay_out(R, obj, u)


@method("NSString", "lengthOfBytesUsingEncoding:")
def _string_bytes_len(R, obj, sel):
    R.ret(len(py_str(R, obj).encode()))


@method("NSString", "getCharacters:range:")
def _string_get_chars(R, obj, sel):
    # NSRange arrives in two registers (location, length)
    u = py_str(R, obj).encode("utf-16-le")
    loc, n = R.x(3), R.x(4)
    R.m.write(R.x(2), u[2 * loc: 2 * (loc + n)])


@method("NSString", "getCharacters:")
def _string_get_all_chars(R, obj, sel):
    R.m.write(R.x(2), py_str(R, obj).encode("utf-16-le"))


@method("NSString", "_fastCStringContents:", "_fastCharacterContents", "_fastUTF8StringContents:")
def _string_no_fast_path(R, obj, sel):
    """The characters where they are, if they are ASCII; otherwise callers (Swift's standard library) copy them."""
    if sel != "_fastCharacterContents" and R.class_of(obj).name == "__NSCFConstantString" and R.m.u32(obj + 8) & 8:
        return R.ret(R.m.u64(obj + 16))
    if sel != "_fastCharacterContents" and R.class_of(obj).name == "NSString" and R.sending is not None:
        s = py_str(R, obj)
        if len(s) < 1 << 21:
            lay_out(R, obj, s.encode("utf-16-le", "surrogatepass"))
            if R.m.u32(obj + 8) & 8:
                return R.ret(R.m.u64(obj + 16))
    R.ret(0)


@method("NSString", "fastestEncoding", "_fastestEncodingInSwift", "smallestEncoding")
def _string_fastest_encoding(R, obj, sel):
    R.ret(1 if py_str(R, obj).isascii() else 10)   # NSASCIIStringEncoding / NSUnicodeStringEncoding


@method("NSString", "characterAtIndex:")
def _string_char_at(R, obj, sel):
    i, u = R.x(2), utf16(R, py_str(R, obj))
    R.ret(u[2 * i] | u[2 * i + 1] << 8 if 2 * i + 1 < len(u) else 0)
    lay_out(R, obj, u)


def utf16(R: Runtime, s: str) -> bytes:
    """A string's characters as the program counts them; the last one's are kept, for loops over it."""
    known = R.data_cells.get("utf16")
    if known is None or known[0] is not s:
        known = R.data_cells["utf16"] = (s, s.encode("utf-16-le", "surrogatepass"))
    return known[1]


def lay_out(R: Runtime, obj: int, u: bytes) -> None:
    """Puts the characters of a string that cannot change where the program's machine code finds them (tools/macrun-arc/send.s)."""
    m = R.m
    if R.sending is None or len(u) > 1 << 22 or R.class_of(obj).name != "NSString" or m.u32(obj + 8):
        return
    text = u[::2] + b"\0" if not any(u[1::2]) and (u[::2].isascii()) and 0 not in u[::2] else None
    at = m.libc.malloc_(max(16, len(text or u)))
    m.write(at, text or u)
    m.write(obj + 8, struct.pack("<QQQ", 0x7C8 if text else 0x7D0, at, len(u) // 2))


@method("NSString", "isEqualToString:", "isEqual:")
def _string_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSString") and py_str(R, obj) == py_str(R, other) else 0)


@method("NSString", "hash")
def _string_hash(R, obj, sel):
    s = py_str(R, obj)
    lay_out(R, obj, utf16(R, s))
    R.ret(containers.key_hash(("s", s), obj))              # (the same in every run, unlike Python's)


@method("NSString", "compare:", "caseInsensitiveCompare:", "localizedCompare:", "localizedCaseInsensitiveCompare:")
def _string_compare(R, obj, sel):
    a, b = py_str(R, obj), py_str(R, R.x(2))
    if "aseInsensitive" in sel:
        a, b = a.lower(), b.lower()
    R.ret((-1 if a < b else 1 if a > b else 0) & 0xFFFFFFFFFFFFFFFF)


@method("NSString", "stringByAppendingString:")
def _string_append(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj) + py_str(R, R.x(2))))


@method("NSString", "stringByAppendingFormat:")
def _string_append_format(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj) + ns_format(R, py_str(R, R.x(2)), R.m.sp)))


@method("NSString", "stringByAppendingPathComponent:")
def _string_append_path(R, obj, sel):
    base, comp = py_str(R, obj), py_str(R, R.x(2))
    R.ret(new_string(R, (base.rstrip("/") + "/" + comp.lstrip("/")) if base else comp))


@method("NSString", "lastPathComponent")
def _string_last_path(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj).rstrip("/").rsplit("/", 1)[-1]))


@method("NSString", "stringByDeletingLastPathComponent")
def _string_del_last(R, obj, sel):
    s = py_str(R, obj).rstrip("/")
    R.ret(new_string(R, s.rsplit("/", 1)[0] if "/" in s else ""))


@method("NSString", "pathExtension")
def _string_ext(R, obj, sel):
    last = py_str(R, obj).rsplit("/", 1)[-1]
    R.ret(new_string(R, last.rsplit(".", 1)[1] if "." in last else ""))


@method("NSString", "stringByExpandingTildeInPath")
def _string_tilde(R, obj, sel):
    s = py_str(R, obj)
    home = R.m.env.get("HOME", "/Users/user")
    R.ret(new_string(R, home + s[1:] if s == "~" or s.startswith("~/") else s))


@method("NSString", "uppercaseString", "lowercaseString", "capitalizedString")
def _string_case(R, obj, sel):
    s = py_str(R, obj)
    R.ret(new_string(R, s.upper() if sel.startswith("upper") else s.lower() if sel.startswith("lower") else s.title()))


@method("NSString", "hasPrefix:")
def _string_prefix(R, obj, sel):
    R.ret(1 if py_str(R, obj).startswith(py_str(R, R.x(2))) else 0)


@method("NSString", "hasSuffix:")
def _string_suffix(R, obj, sel):
    R.ret(1 if py_str(R, obj).endswith(py_str(R, R.x(2))) else 0)


@method("NSString", "containsString:")
def _string_contains(R, obj, sel):
    R.ret(1 if py_str(R, R.x(2)) in py_str(R, obj) else 0)


@method("NSString", "substringFromIndex:")
def _string_sub_from(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj)[R.x(2):]))


@method("NSString", "substringToIndex:")
def _string_sub_to(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj)[:R.x(2)]))


@method("NSString", "substringWithRange:")
def _string_sub_range(R, obj, sel):
    loc, n = R.x(2), R.x(3)
    R.ret(new_string(R, py_str(R, obj)[loc:loc + n]))


@method("NSString", "stringByReplacingOccurrencesOfString:withString:")
def _string_replace(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj).replace(py_str(R, R.x(2)), py_str(R, R.x(3)))))


@method("NSString", "stringByTrimmingCharactersInSet:")
def _string_trim(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj).strip()))


@method("NSString", "componentsSeparatedByString:")
def _string_split(R, obj, sel):
    R.ret(new_array(R, [new_string(R, p) for p in py_str(R, obj).split(py_str(R, R.x(2)))]))


@method("NSString", "intValue", "integerValue", "longLongValue")
def _string_int(R, obj, sel):
    m = re.match(r"\s*[-+]?\d+", py_str(R, obj))
    R.ret(int(m.group()) & 0xFFFFFFFFFFFFFFFF if m else 0)


@method("NSString", "doubleValue", "floatValue")
def _string_double(R, obj, sel):
    m = re.match(r"\s*[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", py_str(R, obj))
    v = float(m.group()) if m else 0.0
    if sel == "floatValue":
        R.m.set_s(0, v)
    else:
        R.ret_d(v)


@method("NSString", "boolValue")
def _string_bool(R, obj, sel):
    R.ret(1 if py_str(R, obj).strip()[:1] in ("Y", "y", "T", "t", "1", "2", "3", "4", "5", "6", "7", "8", "9") else 0)


@method("NSMutableString", "appendString:")
def _mstring_append(R, obj, sel):
    R.state[obj] = py_str(R, obj) + py_str(R, R.x(2))


@method("NSMutableString", "appendFormat:")
def _mstring_append_format(R, obj, sel):
    R.state[obj] = py_str(R, obj) + ns_format(R, py_str(R, R.x(2)), R.m.sp)


@method("NSMutableString", "setString:")
def _mstring_set(R, obj, sel):
    R.state[obj] = py_str(R, R.x(2))


# ======================================================================= NSNumber

def _signed(v: int, bits: int) -> int:
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def _float_arg(R) -> float:
    return R.m.s(0)


# (type in the selector, objCType, how to read the argument)
_NUMBER_TYPES = (
    ("Char", "c", lambda R: _signed(R.x(2), 8)), ("UnsignedChar", "C", lambda R: R.x(2) & 0xFF),
    ("Short", "s", lambda R: _signed(R.x(2), 16)), ("UnsignedShort", "S", lambda R: R.x(2) & 0xFFFF),
    ("Int", "i", lambda R: _signed(R.x(2), 32)), ("UnsignedInt", "I", lambda R: R.x(2) & 0xFFFFFFFF),
    ("Long", "q", lambda R: _signed(R.x(2), 64)), ("UnsignedLong", "Q", lambda R: R.x(2)),
    ("LongLong", "q", lambda R: _signed(R.x(2), 64)), ("UnsignedLongLong", "Q", lambda R: R.x(2)),
    ("Integer", "q", lambda R: _signed(R.x(2), 64)), ("UnsignedInteger", "Q", lambda R: R.x(2)),
    ("Float", "f", _float_arg), ("Double", "d", lambda R: R.d(0)),
    ("Bool", "c", lambda R: 1 if R.x(2) & 0xFF else 0),
)


def _num_ctor(kind: str, getter):
    def ctor(R, cls, sel):
        R.ret(new_number(R, getter(R), kind))
    return ctor


def _num_init(kind: str, getter):
    def init(R, obj, sel):
        R.state[obj] = (getter(R), kind)
        R.ret(obj)
    return init


for _t, _kind, _get in _NUMBER_TYPES:
    classmethod_("NSNumber", f"numberWith{_t}:")(_num_ctor(_kind, _get))
    method("NSNumber", f"initWith{_t}:")(_num_init(_kind, _get))


@classmethod_("NSNumber", "numberWithBool:")
def _num_with_bool(R, cls, sel):
    R.ret(bool_number(R, R.x(2) & 0xFF))


@method("NSNumber", "initWithBool:")
def _num_init_bool(R, obj, sel):
    R.ret(bool_number(R, R.x(2) & 0xFF))


def _num_value(R, obj):
    return R.state.get(obj, (0, "q"))[0]


# getters: the value converted (and truncated) to the getter's C type
for _sel, _bits, _signed_result in (("charValue", 8, True), ("unsignedCharValue", 8, False), ("shortValue", 16, True),
                                   ("unsignedShortValue", 16, False), ("intValue", 32, True),
                                   ("unsignedIntValue", 32, False), ("longValue", 64, True),
                                   ("unsignedLongValue", 64, False), ("longLongValue", 64, True),
                                   ("unsignedLongLongValue", 64, False), ("integerValue", 64, True),
                                   ("unsignedIntegerValue", 64, False)):
    def _getter(R, obj, sel, bits=_bits, signed=_signed_result):
        v = int(_num_value(R, obj))
        v &= (1 << bits) - 1
        if signed and v >> (bits - 1):
            v -= 1 << bits
        R.ret(v & 0xFFFFFFFFFFFFFFFF)
    method("NSNumber", _sel)(_getter)


@method("NSNumber", "boolValue")
def _num_bool(R, obj, sel):
    R.ret(1 if _num_value(R, obj) else 0)


@method("NSNumber", "objCType")
def _num_objctype(R, obj, sel):
    kind = R.state.get(obj, (0, "q"))[1]
    cells = R.data_cells.setdefault("objctypes", {})
    if kind not in cells:
        cells[kind] = R._cstr(kind)
    R.ret(cells[kind])


@method("NSNumber", "doubleValue")
def _num_double(R, obj, sel):
    R.ret_d(float(R.state.get(obj, (0, "q"))[0]))


@method("NSNumber", "floatValue")
def _num_float(R, obj, sel):
    R.m.set_s(0, float(R.state.get(obj, (0, "q"))[0]))


@method("NSNumber", "description", "stringValue")
def _num_description(R, obj, sel):
    v, kind = R.state.get(obj, (0, "q"))
    R.ret(new_string(R, repr(v) if kind in "df" else str(int(v))))


@method("NSNumber", "isEqual:", "isEqualToNumber:")
def _num_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSNumber") and R.state[obj][0] == R.state[other][0] else 0)


@method("NSNumber", "hash")
def _num_hash(R, obj, sel):
    R.ret(hash(R.state[obj][0]) & 0xFFFFFFFFFFFFFFFF)


@method("NSNumber", "compare:")
def _num_compare(R, obj, sel):
    a, b = R.state[obj][0], R.state[R.x(2)][0]
    R.ret((-1 if a < b else 1 if a > b else 0) & 0xFFFFFFFFFFFFFFFF)


# ======================================================================= collections

@classmethod_("NSArray", "array")
def _array_empty(R, cls, sel):
    if R.by_addr[cls].guest:
        return _new(R, cls, sel)                           # (a class of the program's own)
    R.ret(new_array(R, [], R.by_addr[cls].name == "NSMutableArray"))


@classmethod_("NSArray", "arrayWithObjects:count:")
def _array_objects_count(R, cls, sel):
    items = [R.m.u64(R.x(2) + 8 * i) for i in range(R.x(3))]
    R.ret(new_array(R, items, R.by_addr[cls].name == "NSMutableArray"))


@classmethod_("NSArray", "arrayWithObject:")
def _array_one(R, cls, sel):
    R.ret(new_array(R, [R.x(2)], R.by_addr[cls].name == "NSMutableArray"))


@classmethod_("NSArray", "arrayWithObjects:")
def _array_objects_nil(R, cls, sel):
    items, p = [R.x(2)], R.m.sp
    while True:
        o = R.m.u64(p)
        if not o:
            break
        items.append(o)
        p += 8
    R.ret(new_array(R, items, R.by_addr[cls].name == "NSMutableArray"))


@classmethod_("NSArray", "arrayWithArray:")
def _array_with_array(R, cls, sel):
    R.ret(new_array(R, list(R.state.get(R.x(2), [])), R.by_addr[cls].name == "NSMutableArray"))


def hold_items(R: Runtime, obj: int, items=()) -> None:
    """Gives an array its elements."""
    R.state[obj] = list(items)


@method("NSArray", "init")
def _array_init(R, obj, sel):
    if not isinstance(R.state.get(obj), list):
        hold_items(R, obj)
    R.ret(obj)


@method("NSMutableArray", "initWithCapacity:")
def _array_init_cap(R, obj, sel):
    _array_init(R, obj, sel)


@method("NSArray", "count")
def _array_count(R, obj, sel):
    items = R.state.get(obj, [])
    R.ret(len(items))


@method("NSArray", "objectAtIndex:", "objectAtIndexedSubscript:")
def _array_at(R, obj, sel):
    items = R.state.get(obj, [])
    i = R.x(2)
    if i >= len(items):
        from .exceptions import throw

        throw(R, "NSRangeException", f"*** -[__NSArrayM {sel}]: index {i} beyond bounds "
              + (f"[0 .. {len(items) - 1}]" if items else "for empty array"))
    R.ret(items[i])


@method("NSArray", "firstObject")
def _array_first(R, obj, sel):
    items = R.state.get(obj, [])
    R.ret(items[0] if items else 0)


@method("NSArray", "lastObject")
def _array_last(R, obj, sel):
    items = R.state.get(obj, [])
    R.ret(items[-1] if items else 0)


def _same_items(R: Runtime, mine: list, other: int) -> bool:
    theirs = R.state.known(other)
    if theirs is None and other and R.is_kind(other, "NSArray"):
        theirs = R.state.get(other, [])                    # (an array class of the program's own)
    if not isinstance(theirs, list) or len(theirs) != len(mine) or not R.is_kind(other, "NSArray"):
        return False
    return all(a == b or equals(R, a)(b) for a, b in zip(mine, list(theirs)))


def _same_entries(R: Runtime, mine: dict, other: int, kind: str) -> bool:
    """Sets and dictionaries, whose entries are kept by their elements' or keys' values."""
    theirs = R.state.known(other)
    if theirs is None and other and R.is_kind(other, kind):
        theirs = R.state.get(other, {})
    if kind == "NSSet" and isinstance(theirs, dict):
        signature(R, other)                                # (known from now on)
    if not isinstance(theirs, dict) or len(theirs) != len(mine) or not R.is_kind(other, kind):
        return False
    if theirs.keys() != mine.keys():
        return False
    return kind == "NSSet" or all(v[1] == theirs[k][1] or equals(R, v[1])(theirs[k][1]) for k, v in mine.items())


def equals(R: Runtime, target: int):
    """What tells whether an object equals this one, as isEqual: of the class it is of does."""
    if not target:
        return lambda o: not o
    if R.is_kind(target, "NSString"):
        text = py_str(R, target)

        def same_text(o: int) -> bool:
            v = dict.get(R.state, o)                       # (a string is never one of those the program shares)
            return v == text if type(v) is str else o == target or R.is_kind(o, "NSString") and py_str(R, o) == text
        return same_text
    own = R.lookup(R.class_of(target), "isEqual:")
    if own is not None and own[0] == "guest":
        return lambda o: o == target or bool(R.send(target, "isEqual:", o) & 0xFF)
    mine = R.state.known(target)
    if isinstance(mine, list) and R.is_kind(target, "NSArray"):
        return lambda o: o == target or _same_items(R, mine, o)
    if isinstance(mine, dict) and (R.is_kind(target, "NSSet") or R.is_kind(target, "NSDictionary")):
        kind = "NSSet" if R.is_kind(target, "NSSet") else "NSDictionary"
        return lambda o: o == target or _same_entries(R, mine, o, kind)
    value = py_value(R, target)
    if value[0] == "o":
        return lambda o: o == target
    return lambda o: o == target or py_value(R, o) == value


def signature(R: Runtime, obj: int):
    """For a set that cannot change: a number that is the same for equal sets, kept once it is known. None for others."""
    known = R.data_cells.setdefault("set_signatures", {})
    if obj not in known:
        st = R.state.known(obj)
        fixed = isinstance(st, dict) and R.class_of(obj).name == "NSSet"
        if not fixed:
            return None
        known[obj] = hash(frozenset(_canonical(R, k) for k in st))
    return known[obj]


def _canonical(R: Runtime, key):
    """A key of a set as something quick to compare: for an object of the program's own class a number that equal objects share.
    (An object may not change its equality while it is in a set; a changed hash is noticed all the same.)"""
    if type(key) is not tuple or key[0] != "g" or type(key[1]) is not GuestKey:
        return key
    k = key[1]
    known = R.data_cells.setdefault("canonical_objects", ({}, {}))
    number = known[0].get((k.obj, k._hash))
    if number is None:
        number = known[1].setdefault(k, len(known[1]))
        if not R.is_swift_object(k.obj):                   # (whose memory may be another object's later)
            known[0][(k.obj, k._hash)] = number
    return number


def place_of(R: Runtime, items: list, target: int) -> int:
    """The index of the first element equal to an object, or -1."""
    mine = signature(R, target) if target else None
    if mine is None:
        same = equals(R, target)
        return next((i for i, o in enumerate(list(items)) if same(o)), -1)
    known, same = R.data_cells["set_signatures"].get, equals(R, target)
    return next((i for i, o in [(i, o) for i, o in enumerate(items) if known(o, mine) == mine] if same(o)), -1)


@method("NSArray", "containsObject:")
def _array_contains(R, obj, sel):
    items = R.state.get(obj, [])
    R.ret(1 if R.x(2) in items or place_of(R, items, R.x(2)) >= 0 else 0)


@method("NSArray", "indexOfObject:")
def _array_index(R, obj, sel):
    at = place_of(R, R.state.get(obj, []), R.x(2))
    R.ret(at if at >= 0 else 0x7FFFFFFFFFFFFFFF)   # NSNotFound


@method("NSArray", "copy", "copyWithZone:")
def _array_copy(R, obj, sel):
    if R.class_of(obj).name == "NSArray":
        return R.ret(obj)       # one that cannot change is its own copy
    R.ret(new_array(R, R.state.get(obj, [])))


@method("NSArray", "mutableCopy")
def _array_mutable_copy(R, obj, sel):
    R.ret(new_array(R, list(R.state.get(obj, [])), True))


@method("NSArray", "componentsJoinedByString:")
def _array_join(R, obj, sel):
    R.ret(new_string(R, py_str(R, R.x(2)).join(py_str(R, o) for o in R.state.get(obj, []))))


@method("NSArray", "description")
def _array_description(R, obj, sel):
    inner = ",\n".join("    " + py_str(R, o) for o in R.state.get(obj, []))
    R.ret(new_string(R, "(\n" + inner + "\n)" if inner else "()"))


@method("NSArray", "enumerateObjectsUsingBlock:")
def _array_enumerate(R, obj, sel):
    from .objc import call_block

    block = R.x(2)
    stop = R.m.libc.malloc_(8)
    R.m.put_u64(stop, 0)
    for i, o in enumerate(list(R.state.get(obj, []))):
        call_block(R, block, o, i, stop)
        if R.m.read(stop, 1) != b"\0":
            break


@method("NSArray", "countByEnumeratingWithState:objects:count:")
def _array_fast_enum(R, obj, sel):
    fast_enumerate(R, R.state.get(obj, []), R.x(2), R.x(3), R.x(4))


def fast_enumerate(R: Runtime, items: List[int], state: int, buf: int, cap: int) -> None:
    """NSFastEnumeration (for ... in): hand out items in batches through the caller's buffer. The loop checks
    *mutationsPtr before each item and complains if it changed; here it does when the collection's size has."""
    m = R.m
    start = m.u64(state)   # state->state: how many were handed out
    lent = R.data_cells.setdefault("enumeration_buffers", {})
    if not buf or not cap or len(items) > cap:       # Swift's loops bring no buffer: they read from the collection's storage
        if state in lent:
            m.libc.free_(lent.pop(state))
        cap = len(items) - start if start < len(items) else 0
        if not cap:
            return R.ret(0)
        buf = lent[state] = m.libc.malloc_(8 * cap)
    batch = items[start:start + cap]
    if not batch:
        return R.ret(0)
    m.write(buf, struct.pack(f"<{len(batch)}Q", *batch))
    m.put_u64(state, start + len(batch))
    m.put_u64(state + 8, buf)          # itemsPtr
    m.put_u64(state + 16, state + 32)  # mutationsPtr: into the state's own spare words
    if start == 0:
        m.put_u64(state + 24, len(items))
        m.put_u64(state + 32, 0)
    elif m.u64(state + 24) != len(items):
        m.put_u64(state + 32, 1)
    R.ret(len(batch))


@method("NSMutableArray", "addObject:")
def _marray_add(R, obj, sel):
    R.state.setdefault(obj, []).append(R.x(2))


@method("NSMutableArray", "insertObject:atIndex:")
def _marray_insert(R, obj, sel):
    R.state.setdefault(obj, []).insert(R.x(3), R.x(2))


@method("NSMutableArray", "removeObjectAtIndex:")
def _marray_remove_at(R, obj, sel):
    del R.state.setdefault(obj, [])[R.x(2)]


@method("NSMutableArray", "removeLastObject")
def _marray_remove_last(R, obj, sel):
    items = R.state.setdefault(obj, [])
    if items:
        items.pop()


@method("NSMutableArray", "removeObject:")
def _marray_remove(R, obj, sel):
    items, same = R.state.setdefault(obj, []), equals(R, R.x(2))
    kept = [o for o in list(items) if not same(o)]
    if len(kept) < len(items):
        items[:] = kept


@method("NSMutableArray", "removeAllObjects")
def _marray_clear(R, obj, sel):
    R.state.setdefault(obj, []).clear()


@method("NSMutableArray", "addObjectsFromArray:")
def _marray_extend(R, obj, sel):
    R.state.setdefault(obj, []).extend(R.state.get(R.x(2), []))


@method("NSMutableArray", "replaceObjectAtIndex:withObject:", "setObject:atIndexedSubscript:")
def _marray_replace(R, obj, sel):
    items = R.state.setdefault(obj, [])
    i, o = (R.x(2), R.x(3)) if sel.startswith("replace") else (R.x(3), R.x(2))
    if i == len(items):
        items.append(o)
    else:
        items[i] = o


def _dict(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(obj, {})


@classmethod_("NSDictionary", "dictionary")
def _dict_empty(R, cls, sel):
    if R.by_addr[cls].guest:
        return _new(R, cls, sel)
    d = R.alloc(R.by_addr[cls])
    R.state[d] = {}
    R.ret(d)


@classmethod_("NSDictionary", "dictionaryWithObjects:forKeys:count:")
def _dict_literal(R, cls, sel):
    d = R.alloc(R.by_addr[cls])
    R.state[d] = {}
    for i in range(R.x(4)):
        k, v = R.m.u64(R.x(3) + 8 * i), R.m.u64(R.x(2) + 8 * i)
        R.state[d][py_value(R, k)] = (k, v)
    R.ret(d)


@classmethod_("NSDictionary", "dictionaryWithObject:forKey:")
def _dict_one(R, cls, sel):
    d = R.alloc(R.by_addr[cls])
    R.state[d] = {py_value(R, R.x(3)): (R.x(3), R.x(2))}
    R.ret(d)


@method("NSDictionary", "init")
def _dict_init(R, obj, sel):
    _dict(R, obj)
    R.ret(obj)


@method("NSDictionary", "count")
def _dict_count(R, obj, sel):
    R.ret(len(_dict(R, obj)))


@method("NSDictionary", "objectForKey:", "objectForKeyedSubscript:", "valueForKey:")
def _dict_get(R, obj, sel):
    if sel != "objectForKey:" and obj not in R.state:      # a program's own kind of dictionary (Swift's are such)
        return R.ret(R.send(obj, "objectForKey:", R.x(2)))
    hit = _dict(R, obj).get(py_value(R, R.x(2)))
    R.ret(hit[1] if hit else 0)


@method("NSDictionary", "allKeys")
def _dict_keys(R, obj, sel):
    R.ret(new_array(R, [k for k, _v in _dict(R, obj).values()]))


@method("NSDictionary", "allValues")
def _dict_values(R, obj, sel):
    R.ret(new_array(R, [v for _k, v in _dict(R, obj).values()]))


@method("NSDictionary", "countByEnumeratingWithState:objects:count:")
def _dict_fast_enum(R, obj, sel):
    fast_enumerate(R, [k for k, _v in _dict(R, obj).values()], R.x(2), R.x(3), R.x(4))


@method("NSDictionary", "copy", "mutableCopy")
def _dict_copy(R, obj, sel):
    d = R.alloc(R.host("NSMutableDictionary" if sel == "mutableCopy" else "NSDictionary"))
    R.state[d] = dict(_dict(R, obj))
    R.ret(d)


@method("NSMutableDictionary", "setObject:forKey:", "setObject:forKeyedSubscript:", "setValue:forKey:")
def _mdict_set(R, obj, sel):
    key = R.x(3)
    if R.x(2):
        _dict(R, obj)[py_value(R, key)] = (key, R.x(2))
    else:
        _dict(R, obj).pop(py_value(R, key), None)


@method("NSMutableDictionary", "removeObjectForKey:")
def _mdict_remove(R, obj, sel):
    _dict(R, obj).pop(py_value(R, R.x(2)), None)


@method("NSMutableDictionary", "removeAllObjects")
def _mdict_clear(R, obj, sel):
    R.state[obj] = {}


@classmethod_("NSNull", "null")
def _null(R, cls, sel):
    R.ret(R.data_cells.get("null") or R.data_cells.setdefault("null", R.alloc(R.by_addr[cls])))


# ======================================================================= process, bundle, defaults

@classmethod_("NSProcessInfo", "processInfo")
def _process_info(R, cls, sel):
    R.ret(R.data_cells.get("procinfo") or R.data_cells.setdefault("procinfo", R.alloc(R.by_addr[cls])))


@method("NSProcessInfo", "arguments")
def _process_arguments(R, obj, sel):
    R.ret(new_array(R, [new_string(R, a) for a in R.m.argv]))


@method("NSProcessInfo", "environment")
def _process_environment(R, obj, sel):
    R.ret(from_python(R, dict(R.m.env)))


@method("NSProcessInfo", "processIdentifier")
def _process_pid(R, obj, sel):
    R.ret(os.getpid())


@method("NSProcessInfo", "operatingSystemVersionString")
def _process_os(R, obj, sel):
    R.ret(new_string(R, "Version 15.0 (Build 24A335)"))


@method("NSProcessInfo", "operatingSystemVersion")
def _process_os_version(R, obj, sel):
    # struct NSOperatingSystemVersion {NSInteger major, minor, patch} returned in x0..x2? (24 bytes: via x8)
    R.m.write(R.m.x(8), struct.pack("<qqq", 15, 0, 0))


@method("NSProcessInfo", "isOperatingSystemAtLeastVersion:")
def _process_at_least(R, obj, sel):
    R.ret(1)


@method("NSProcessInfo", "processorCount", "activeProcessorCount")
def _process_cpus(R, obj, sel):
    R.ret(os.cpu_count() or 1)


@method("NSProcessInfo", "physicalMemory")
def _process_mem(R, obj, sel):
    R.ret(8 << 30)


@method("NSProcessInfo", "systemUptime")
def _process_uptime(R, obj, sel):
    R.ret_d(time.monotonic())


@method("NSProcessInfo", "hostName")
def _process_host(R, obj, sel):
    import platform

    R.ret(new_string(R, platform.node() or "localhost"))


@method("NSProcessInfo", "beginActivityWithOptions:reason:", "disableSuddenTermination",
        "enableSuddenTermination", "disableAutomaticTermination:", "enableAutomaticTermination:")
def _process_activity(R, obj, sel):
    R.ret(obj)


def bundle_dir(R: Runtime) -> Optional[str]:
    """The .app bundle the program runs from (…/X.app/Contents/MacOS/X), if any."""
    exe = str(R.m.exe_path).replace("\\", "/")
    parts = exe.split("/")
    if len(parts) >= 4 and parts[-2] == "MacOS" and parts[-3] == "Contents":
        return "/".join(parts[:-3])
    return None


def info_plist(R: Runtime) -> dict:
    if "info" in R.data_cells:
        return R.data_cells["info"]
    info = {}
    b = bundle_dir(R)
    if b:
        import plistlib

        try:
            with open(os.path.join(b, "Contents", "Info.plist"), "rb") as fh:
                info = plistlib.load(fh)
        except (OSError, ValueError):
            info = {}
    R.data_cells["info"] = info
    return info


@classmethod_("NSBundle", "mainBundle")
def _main_bundle(R, cls, sel):
    R.ret(R.data_cells.get("bundle") or R.data_cells.setdefault("bundle", R.alloc(R.by_addr[cls])))


def _guest(path: str) -> str:
    from .libsystem import guest_path_str

    return guest_path_str(path)


@method("NSBundle", "bundlePath")
def _bundle_path(R, obj, sel):
    R.ret(new_string(R, _guest(bundle_dir(R) or os.path.dirname(str(R.m.exe_path)))))


@method("NSBundle", "resourcePath")
def _bundle_resources(R, obj, sel):
    b = bundle_dir(R)
    R.ret(new_string(R, _guest(os.path.join(b, "Contents", "Resources") if b else os.path.dirname(str(R.m.exe_path)))))


@method("NSBundle", "executablePath")
def _bundle_exe(R, obj, sel):
    R.ret(new_string(R, _guest(str(R.m.exe_path))))


@method("NSBundle", "bundleIdentifier")
def _bundle_id(R, obj, sel):
    v = info_plist(R).get("CFBundleIdentifier")
    R.ret(new_string(R, v) if v else 0)


@method("NSBundle", "infoDictionary")
def _bundle_info(R, obj, sel):
    R.ret(from_python(R, {k: v for k, v in info_plist(R).items() if isinstance(v, (str, int, float, bool, list, dict))}))


@method("NSBundle", "objectForInfoDictionaryKey:")
def _bundle_info_key(R, obj, sel):
    v = info_plist(R).get(py_str(R, R.x(2)))
    R.ret(from_python(R, v) if isinstance(v, (str, int, float, bool, list, dict)) else 0)


@method("NSBundle", "pathForResource:ofType:")
def _bundle_resource(R, obj, sel):
    b = bundle_dir(R)
    name = py_str(R, R.x(2))
    ext = py_str(R, R.x(3)) if R.x(3) else ""
    if ext and not name.endswith("." + ext):
        name += "." + ext
    path = os.path.join(b, "Contents", "Resources", name) if b else name
    R.ret(new_string(R, _guest(path)) if os.path.exists(path) else 0)


@method("NSBundle", "localizedStringForKey:value:table:")
def _bundle_localized(R, obj, sel):
    R.ret(R.x(3) or R.x(2))


def _defaults_file(R: Runtime) -> str:
    ident = info_plist(R).get("CFBundleIdentifier") or os.path.basename(str(R.m.exe_path))
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    d = os.path.join(base, "maclayer", "defaults")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, re.sub(r"[^\w.-]", "_", ident) + ".json")


def _defaults(R: Runtime) -> dict:
    if "defaults" not in R.data_cells:
        try:
            with open(_defaults_file(R), encoding="utf-8") as fh:
                R.data_cells["defaults"] = json.load(fh)
        except (OSError, ValueError):
            R.data_cells["defaults"] = {}
        R.data_cells["registered"] = {}
    return R.data_cells["defaults"]


def _save_defaults(R: Runtime) -> None:
    try:
        with open(_defaults_file(R), "w", encoding="utf-8") as fh:
            json.dump(_defaults(R), fh, indent=1)
    except OSError:
        pass


def _default(R: Runtime, key: str):
    d = _defaults(R)
    return d[key] if key in d else R.data_cells["registered"].get(key)


@classmethod_("NSUserDefaults", "standardUserDefaults")
def _std_defaults(R, cls, sel):
    R.ret(R.data_cells.get("ud") or R.data_cells.setdefault("ud", R.alloc(R.by_addr[cls])))


@method("NSUserDefaults", "objectForKey:", "stringForKey:", "arrayForKey:", "dictionaryForKey:")
def _ud_object(R, obj, sel):
    R.ret(from_python(R, _default(R, py_str(R, R.x(2)))))


@method("NSUserDefaults", "integerForKey:", "boolForKey:")
def _ud_int(R, obj, sel):
    v = _default(R, py_str(R, R.x(2)))
    R.ret(int(v) & 0xFFFFFFFFFFFFFFFF if isinstance(v, (int, float, bool)) else 0)


@method("NSUserDefaults", "doubleForKey:", "floatForKey:")
def _ud_double(R, obj, sel):
    v = _default(R, py_str(R, R.x(2)))
    R.result(sel, float(v) if isinstance(v, (int, float)) else 0.0)


@method("NSUserDefaults", "setObject:forKey:", "setValue:forKey:")
def _ud_set_object(R, obj, sel):
    _defaults(R)[py_str(R, R.x(3))] = to_python(R, R.x(2))
    _save_defaults(R)


@method("NSUserDefaults", "setInteger:forKey:", "setBool:forKey:")
def _ud_set_int(R, obj, sel):
    v = struct.unpack("<q", struct.pack("<Q", R.x(2)))[0]
    _defaults(R)[py_str(R, R.x(3))] = bool(v & 0xFF) if sel.startswith("setBool") else v
    _save_defaults(R)


@method("NSUserDefaults", "setDouble:forKey:")
def _ud_set_double(R, obj, sel):
    _defaults(R)[py_str(R, R.x(2))] = R.d(0)
    _save_defaults(R)


@method("NSUserDefaults", "removeObjectForKey:")
def _ud_remove(R, obj, sel):
    _defaults(R).pop(py_str(R, R.x(2)), None)
    _save_defaults(R)


@method("NSUserDefaults", "registerDefaults:")
def _ud_register(R, obj, sel):
    _defaults(R)
    R.data_cells["registered"].update(to_python(R, R.x(2)) or {})


@method("NSUserDefaults", "synchronize")
def _ud_sync(R, obj, sel):
    _save_defaults(R)
    R.ret(1)


# ======================================================================= notifications, timers, run loop

@classmethod_("NSNotificationCenter", "defaultCenter")
def _default_center(R, cls, sel):
    R.ret(R.data_cells.get("nc") or R.data_cells.setdefault("nc", R.alloc(R.by_addr[cls])))


def _observers(R: Runtime, center: int = 0) -> list:
    """Who listens: to the default center (and the system's others, whose news come by it), or to one the program made for itself."""
    own = center and center not in (R.data_cells.get("nc"), R.data_cells.get("workspace_nc")) and \
        not R.is_kind(center, "NSDistributedNotificationCenter")
    return R.data_cells.setdefault(("observers", center) if own else "observers", [])


@method("NSNotificationCenter", "addObserver:selector:name:object:")
def _nc_add(R, obj, sel):
    _observers(R, obj).append((R.x(2), R.sel_name(R.x(3)), py_str(R, R.x(4)) if R.x(4) else None, R.x(5), 0))


@method("NSNotificationCenter", "addObserverForName:object:queue:usingBlock:")
def _nc_add_block(R, obj, sel):
    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(5))
    token = R.alloc(R.host("NSObject"))
    _observers(R, obj).append((token, None, py_str(R, R.x(2)) if R.x(2) else None, R.x(3), block))
    R.ret(token)


@method("NSNotificationCenter", "removeObserver:", "removeObserver:name:object:")
def _nc_remove(R, obj, sel):
    who, name, about = R.x(2), 0, 0
    if "name" in sel:
        name, about = R.x(3), R.x(4)
    text = py_str(R, name) if name else None
    held = _observers(R, obj)
    held[:] = [o for o in held if o[0] != who or name and o[2] != text or about and o[3] != about]


# fn(R, name, sender, user_info): other observers of NSNotificationCenter's posts (CFNotificationCenter's)
NOTIFICATION_HOOKS: List = []


def new_notification(R: Runtime, name: str, sender: int = 0, user_info: int = 0) -> int:
    note = R.alloc(R.host("NSNotification"))
    R.state[note] = (new_string(R, name), sender, user_info)
    return note


def post_notification(R: Runtime, name: str, sender: int = 0, user_info: int = 0, center: int = 0) -> None:
    from .objc import call_block

    note = new_notification(R, name, sender, user_info)
    for observer, selector, want, want_obj, block in list(_observers(R, center)):
        if (want is None or want == name) and (not want_obj or want_obj == sender):
            if block:
                call_block(R, block, note)
            else:
                R.send(observer, selector, note)
    for hook in NOTIFICATION_HOOKS if _observers(R, center) is _observers(R) else ():
        hook(R, name, sender, user_info)


@method("NSNotificationCenter", "postNotificationName:object:", "postNotificationName:object:userInfo:")
def _nc_post(R, obj, sel):
    post_notification(R, py_str(R, R.x(2)), R.x(3), R.x(4) if "userInfo" in sel else 0, obj)


@method("NSNotificationCenter", "postNotification:")
def _nc_post_note(R, obj, sel):
    name, sender, info = R.state.get(R.x(2), (0, 0, 0))
    post_notification(R, py_str(R, name), sender, info, obj)


@method("NSNotification", "initWithName:object:userInfo:")
def _note_init(R, obj, sel):
    R.state[obj] = (R.x(2), R.x(3), R.x(4))
    R.ret(obj)


@classmethod_("NSNotification", "notificationWithName:object:", "notificationWithName:object:userInfo:")
def _note_make(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = (R.x(2), R.x(3), R.x(4) if sel.endswith("userInfo:") else 0)
    R.ret(obj)


@method("NSNotification", "name")
def _note_name(R, obj, sel):
    R.ret(R.state.get(obj, (0, 0, 0))[0])


@method("NSNotification", "object")
def _note_object(R, obj, sel):
    R.ret(R.state.get(obj, (0, 0, 0))[1])


@method("NSNotification", "userInfo")
def _note_info(R, obj, sel):
    R.ret(R.state.get(obj, (0, 0, 0))[2])


class Timer:
    def __init__(self, interval, repeats, target=0, selector=None, user_info=0, block=0):
        self.interval, self.repeats = interval, repeats
        self.target, self.selector, self.user_info, self.block = target, selector, user_info, block
        self.valid = True
        self.handle = None


def _schedule(R: Runtime, timer_obj: int) -> None:
    from .appkit import gui

    t: Timer = R.state[timer_obj]

    def fire():
        if not t.valid:
            return
        _fire(R, timer_obj)
        if t.repeats and t.valid:
            t.handle = gui(R).after(t.interval, fire)
        else:
            t.valid = False
    first = getattr(t, "first", None)
    t.handle = gui(R).after(t.interval if first is None else max(0.0, first), fire)


def _fire(R: Runtime, timer_obj: int) -> None:
    from .objc import call_block

    t: Timer = R.state[timer_obj]
    if t.block:
        call_block(R, t.block, timer_obj)
    else:
        R.send(t.target, t.selector, timer_obj)


@classmethod_("NSTimer", "scheduledTimerWithTimeInterval:target:selector:userInfo:repeats:",
              "timerWithTimeInterval:target:selector:userInfo:repeats:")
def _timer_target(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = Timer(max(R.d(0), 0.0001), bool(R.x(5) & 0xFF), R.x(2), R.sel_name(R.x(3)), R.x(4))
    if sel.startswith("scheduled"):
        _schedule(R, obj)
    R.ret(obj)


@classmethod_("NSTimer", "scheduledTimerWithTimeInterval:repeats:block:", "timerWithTimeInterval:repeats:block:")
def _timer_block(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(3))
    R.state[obj] = Timer(max(R.d(0), 0.0001), bool(R.x(2) & 0xFF), block=block)
    if sel.startswith("scheduled"):
        _schedule(R, obj)
    R.ret(obj)


@method("NSTimer", "invalidate")
def _timer_invalidate(R, obj, sel):
    t = R.state.get(obj)
    if t:
        t.valid = False


@method("NSTimer", "fire")
def _timer_fire(R, obj, sel):
    _fire(R, obj)


@method("NSTimer", "isValid")
def _timer_valid(R, obj, sel):
    t = R.state.get(obj)
    R.ret(1 if t and t.valid else 0)


@method("NSTimer", "userInfo")
def _timer_info(R, obj, sel):
    R.ret(R.state[obj].user_info)


@classmethod_("NSRunLoop", "mainRunLoop", "currentRunLoop")
def _runloop(R, cls, sel):
    R.ret(R.data_cells.get("runloop") or R.data_cells.setdefault("runloop", R.alloc(R.by_addr[cls])))


@method("NSRunLoop", "addTimer:forMode:")
def _runloop_add(R, obj, sel):
    t = R.state.get(R.x(2))
    if t and t.handle is None:
        _schedule(R, R.x(2))


@method("NSRunLoop", "run")
def _runloop_run(R, obj, sel):
    from .appkit import gui

    if R.m.sched.wait_off_main(None):
        return
    gui(R).run()


@method("NSRunLoop", "runUntilDate:", "runMode:beforeDate:")
def _runloop_until(R, obj, sel):
    from .appkit import gui

    date = R.x(2) if sel == "runUntilDate:" else R.x(3)
    until = R.state.get(date, time.time())
    until = until if isinstance(until, (int, float)) else time.time()
    if R.m.sched.wait_off_main(until):
        return R.ret(1)
    gui(R).run(until=until)
    R.ret(1)


@classmethod_("NSDate", "date", "now")
def _date_now(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = time.time()
    R.ret(obj)


@classmethod_("NSDate", "dateWithTimeIntervalSinceNow:")
def _date_since_now(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = time.time() + R.d(0)
    R.ret(obj)


@classmethod_("NSDate", "distantFuture")
def _date_future(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = time.time() + 10 ** 9
    R.ret(obj)


@classmethod_("NSDate", "timeIntervalSinceReferenceDate")
def _date_ref_class(R, cls, sel):
    R.ret_d(time.time() - 978307200.0)


@method("NSDate", "timeIntervalSince1970")
def _date_1970(R, obj, sel):
    R.ret_d(R.state.get(obj, 0.0))


@method("NSDate", "timeIntervalSinceNow")
def _date_since(R, obj, sel):
    R.ret_d(R.state.get(obj, 0.0) - time.time())


@method("NSDate", "timeIntervalSinceReferenceDate")
def _date_ref(R, obj, sel):
    R.ret_d(R.state.get(obj, 0.0) - 978307200.0)


@method("NSDate", "description")
def _date_description(R, obj, sel):
    from .foundation_time import local_datetime

    d = local_datetime(R.state.get(obj, 0.0), None).astimezone(datetime.timezone.utc)
    R.ret(new_string(R, f"{d.year:04}-{d:%m-%d %H:%M:%S} +0000"))


@classmethod_("NSThread", "isMainThread")
def _thread_is_main(R, cls, sel):
    R.ret(1 if R.m.sched.current is R.m.sched.main else 0)


@method("NSThread", "isMainThread")
def _thread_obj_is_main(R, obj, sel):
    R.ret(1 if obj == thread_object(R, R.m.sched.main) else 0)


def thread_object(R: Runtime, t) -> int:
    """The NSThread of one of the program's threads."""
    known = R.data_cells.setdefault("threads", {})
    if t.handle not in known:
        known[t.handle] = R.alloc(R.host("NSThread"))
    return known[t.handle]


@classmethod_("NSThread", "mainThread", "currentThread")
def _thread_main(R, cls, sel):
    R.ret(thread_object(R, R.m.sched.main if sel == "mainThread" else R.m.sched.current))


@classmethod_("NSThread", "sleepForTimeInterval:")
def _thread_sleep(R, cls, sel):
    from .threads import _sleep_until

    _sleep_until(R.m.libc, time.time() + max(0.0, R.d(0)))     # (only this thread; the call is made again when it wakes)


@method("NSAutoreleasePool", "drain")
def _pool_drain(R, obj, sel):
    pass


# ======================================================================= exceptions and errors

host_class("NSError", "NSObject", size=32)       # reserved, code, domain, userInfo


def fill_error(R: Runtime, obj: int, domain: int, code: int, info: int) -> int:
    """Give an NSError its parts, in its memory too: Swift's runtime tells an NSError from a Swift error it
    still has to convert by the domain it reads there."""
    R.state[obj] = (domain, code, info)
    for off, v in ((16, code), (24, domain), (32, info)):
        R.m.put_u64(obj + off, v & 0xFFFFFFFFFFFFFFFF)
    return obj


def set_error(R: Runtime, cell: int, domain: str, code: int, text: str) -> None:
    """Answer an NSError ** (or a CFErrorRef *) with an error that says `text`; nothing if there is none."""
    if not cell:
        return
    from .foundation_collections import new_dictionary

    info = new_dictionary(R, [(new_string(R, "NSLocalizedDescription"), new_string(R, text))])
    R.m.put_u64(cell, fill_error(R, R.alloc(R.host("NSError")), new_string(R, domain), code, info))


def error_fields(R: Runtime, obj: int) -> tuple:
    """An NSError's (domain, code, userInfo). The Swift runtime's own subclass (__SwiftNativeNSError, a
    Swift error seen as an NSError) keeps them in the object, laid out as in a CFError."""
    st = R.state.get(obj)
    if isinstance(st, tuple) and len(st) == 3:
        return st
    if obj and R.class_of(obj).guest and R.class_of(obj).name.startswith("__SwiftNative"):
        code, domain, info = (R.m.u64(obj + off) for off in (16, 24, 32))
        return domain, code, info
    return 0, 0, 0


@classmethod_("NSError", "errorWithDomain:code:userInfo:")
def _error_make(R, cls, sel):
    R.ret(fill_error(R, R.alloc(R.by_addr[cls]), R.x(2), R.x(3), R.x(4)))


@method("NSError", "initWithDomain:code:userInfo:")
def _error_init(R, obj, sel):
    R.ret(fill_error(R, obj, R.x(2), R.x(3), R.x(4)))


@method("NSError", "domain")
def _error_domain(R, obj, sel):
    R.ret(error_fields(R, obj)[0])


@method("NSError", "userInfo")
def _error_user_info(R, obj, sel):
    info = error_fields(R, obj)[2]
    if not info:
        info = R.alloc(R.host("NSDictionary"))
        R.state[info] = {}
    R.ret(info)


# What Foundation says for a Cocoa error that carries no text of its own.
_COCOA_ERRORS = {
    4: "The file doesn’t exist.", 255: "The file couldn’t be locked.", 256: "The file couldn’t be opened.",
    257: "The file couldn’t be opened because you don’t have permission to view it.",
    258: "The file couldn’t be opened because the filename is invalid.",
    259: "The file couldn’t be opened because it isn’t in the correct format.",
    260: "The file couldn’t be opened because there is no such file.",
    261: "The file couldn’t be opened using the specified text encoding.",
    263: "The file couldn’t be opened because it is too large.", 512: "The file couldn’t be saved.",
    513: "You don’t have permission.", 514: "The file couldn’t be saved because the filename is invalid.",
    516: "The file couldn’t be saved because a file with the same name already exists.",
    517: "The file couldn’t be saved using the specified text encoding.",
    640: "The file couldn’t be saved because there isn’t enough space.",
    642: "The file couldn’t be saved because the volume is read only.",
    3072: "The operation couldn’t be completed. The user canceled the operation."}


def error_text(R: Runtime, obj: int) -> str:
    domain, code, info = error_fields(R, obj)
    name, code = py_str(R, domain) if domain else "", code - (1 << 64) if code >> 63 == 1 else code
    entries = R.state.get(info) if info else None
    entries = entries if isinstance(entries, dict) else {}
    hit = entries.get(("s", "NSLocalizedDescription"))
    if hit:
        return py_str(R, hit[1])
    reason = entries.get(("s", "NSLocalizedFailureReason"))
    if reason:
        return f"The operation couldn’t be completed. {py_str(R, reason[1])}"
    if name == "NSCocoaErrorDomain" and code in _COCOA_ERRORS:
        return _COCOA_ERRORS[code]
    if name == "NSPOSIXErrorDomain" and code > 0:
        from .errnos import strerror

        return f"The operation couldn’t be completed. {strerror(code)}"
    label = {"NSCocoaErrorDomain": "Cocoa", "NSOSStatusErrorDomain": "OSStatus"}.get(name, name)
    return f"The operation couldn’t be completed. ({label} error {code}.)"


@method("NSError", "localizedDescription")
def _error_localized(R, obj, sel):
    R.ret(new_string(R, error_text(R, obj)))


@method("NSError", "description", "debugDescription")
def _error_description(R, obj, sel):
    domain, code, _info = error_fields(R, obj)
    code -= (1 << 64) if code >> 63 == 1 else 0
    name = py_str(R, domain) if domain else ""
    info = {str(k): v for k, v in (to_python(R, R.send(obj, "userInfo")) or {}).items()}
    text = f'Error Domain={name} Code={code} "{info.pop("NSLocalizedDescription", None) or error_text(R, obj)}"'
    if info:
        text += " UserInfo={" + ", ".join(f"{k}={v}" for k, v in info.items()) + "}"
    R.ret(new_string(R, text))


@method("NSError", "code")
def _error_code(R, obj, sel):
    R.ret(error_fields(R, obj)[1])


# ======================================================================= functions

@libc("NSLog")
def _nslog(L):
    R = L.m.objc
    text = ns_format(R, py_str(R, L.arg(0)), L.m.sp)
    _log(L, text)


@libc("NSLogv")
def _nslogv(L):
    R = L.m.objc
    _log(L, ns_format(R, py_str(R, L.arg(0)), L.arg(1)))


def _log(L, text: str) -> None:
    prog = L.m.argv[0].replace("\\", "/").rsplit("/", 1)[-1]
    stamp = time.strftime("%Y-%m-%d %H:%M:%S") + ".%03d" % (int(time.time() * 1000) % 1000)
    L.flush_all()
    L.err.write(f"{stamp} {prog}[{os.getpid()}:{L.m.sched.current.tid:x}] {text}\n".encode("utf-8", "replace"))
    L.err.flush()


@libc("NSStringFromClass")
def _ns_string_from_class(L):
    R = L.m.objc
    c = R.by_addr.get(L.arg(0))
    L.ret(new_string(R, c.public) if c else 0)


@libc("NSStringFromSelector")
def _ns_string_from_selector(L):
    R = L.m.objc
    L.ret(new_string(R, R.sel_name(L.arg(0))) if L.arg(0) else 0)


@libc("NSSelectorFromString")
def _ns_selector_from_string(L):
    R = L.m.objc
    L.ret(R.sel(py_str(R, L.arg(0))))


@libc("NSClassFromString")
def _ns_class_from_string(L):
    R = L.m.objc
    name = py_str(R, L.arg(0)) if L.arg(0) else ""
    c = R.by_name.get(name)
    from .objc import _HOST_CLASSES

    if c is None and name in _HOST_CLASSES and not _HOST_CLASSES[name].get("missing") and not name.startswith("_"):
        c = R.host(name)
    L.ret(c.addr if c else 0)


@libc("NSHomeDirectory")
def _ns_home(L):
    R = L.m.objc
    L.ret(new_string(R, L.m.env.get("HOME", "/Users/user")))


@libc("NSTemporaryDirectory")
def _ns_tmp(L):
    R = L.m.objc
    L.ret(new_string(R, L.m.env.get("TMPDIR", "/tmp").rstrip("/") + "/"))


@libc("NSUserName", "NSFullUserName")
def _ns_user(L):
    R = L.m.objc
    L.ret(new_string(R, L.m.env.get("USER", "user")))


# NSSearchPathDirectory -> (path within a domain, domains it exists in: user, local, network, system)
_SEARCH_DIRS = {
    1: ("Applications", "ulns"), 2: ("Applications/Demos", "ulns"), 3: ("Developer/Applications", "ulns"),
    4: ("Applications/Utilities", "ulns"), 5: ("Library", "ulns"), 6: ("Developer", "ulns"), 7: ("Users", "l"),
    8: ("Library/Documentation", "ulns"), 9: ("Documents", "u"), 10: ("Library/CoreServices", "s"),
    11: ("Library/Autosave Information", "u"), 12: ("Desktop", "u"), 13: ("Library/Caches", "uls"),
    14: ("Library/Application Support", "uln"), 15: ("Downloads", "u"), 16: ("Library/Input Methods", "ulns"),
    17: ("Movies", "u"), 18: ("Music", "u"), 19: ("Pictures", "u"), 20: ("Library/Printers/PPDs", "ulns"),
    21: ("Public", "u"), 22: ("Library/PreferencePanes", "ulns"), 23: ("Library/Application Scripts", "u"),
    102: (".Trash", "u")}


def search_paths(R: Runtime, directory: int, domains: int, expand: bool = True) -> List[str]:
    home = R.m.env.get("HOME", "/Users/user")
    if directory in (100, 101):                        # NSAllApplicationsDirectory, NSAllLibrariesDirectory
        subs = [_SEARCH_DIRS[d][0] for d in ((1, 4, 3, 2) if directory == 100 else (5, 6))]
        kinds = "ulns"
    elif directory in _SEARCH_DIRS:
        sub, kinds = _SEARCH_DIRS[directory]
        subs = [sub]
    else:
        return []
    roots = {"u": (1, home if expand else "~"), "l": (2, ""), "n": (4, "/Network"), "s": (8, "/System")}
    out = []
    for k in "ulns":
        bit, root = roots[k]
        if domains & bit and k in kinds:
            for sub in subs:
                if directory == 23 and k == "u":
                    sub += "/" + (info_plist(R).get("CFBundleIdentifier") or "")
                out.append(f"{root}/{sub}".rstrip("/"))
    return out


@libc("NSSearchPathForDirectoriesInDomains")
def _ns_search_path(L):
    R = L.m.objc
    paths = search_paths(R, L.iarg(0), L.arg(1) & 0xFFFF, bool(L.arg(2) & 0xFF))
    L.ret(new_array(R, [new_string(R, p) for p in paths]))


# ---------------------------------------------------------------- constant NSString globals (extern NSString *X)

def _string_constant(text: str):
    def provider(R: Runtime) -> int:
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, new_string(R, text))
        return cell
    return provider


for _sym, _text in {
        "_NSKeyedArchiveRootObjectKey": "root",
        "_NSDefaultRunLoopMode": "kCFRunLoopDefaultMode", "_NSRunLoopCommonModes": "kCFRunLoopCommonModes",
        "_NSInvalidArgumentException": "NSInvalidArgumentException",
        "_NSGenericException": "NSGenericException", "_NSRangeException": "NSRangeException",
        "_NSInternalInconsistencyException": "NSInternalInconsistencyException",
        "_NSLocalizedDescriptionKey": "NSLocalizedDescription", "_NSCocoaErrorDomain": "NSCocoaErrorDomain"}.items():
    data_provider(_sym)(_string_constant(_text))

__all__ = ["py_str", "new_string", "new_number", "new_array", "ns_format", "cstring", "from_python",
           "to_python", "post_notification"]


# ======================================================================= NSSet, NSEnumerator

host_class("NSEnumerator", "NSObject")


def new_enumerator(R: Runtime, items: List[int]) -> int:
    e = R.alloc(R.host("NSEnumerator"))
    R.state[e] = {"items": list(items), "next": 0}
    return e


@method("NSEnumerator", "nextObject")
def _enum_next(R, obj, sel):
    st = R.state.get(obj) or {"items": [], "next": 0}
    if st["next"] >= len(st["items"]):
        return R.ret(0)
    st["next"] += 1
    R.ret(st["items"][st["next"] - 1])


@method("NSEnumerator", "allObjects")
def _enum_all(R, obj, sel):
    st = R.state.get(obj) or {"items": [], "next": 0}
    rest, st["next"] = st["items"][st["next"]:], len(st["items"])
    R.ret(new_array(R, rest))


@method("NSEnumerator", "countByEnumeratingWithState:objects:count:")
def _enum_fast(R, obj, sel):
    st = R.state.get(obj) or {"items": [], "next": 0}
    fast_enumerate(R, st["items"][st["next"]:], R.x(2), R.x(3), R.x(4))


@method("NSArray", "objectEnumerator")
def _array_enum(R, obj, sel):
    R.ret(new_enumerator(R, R.state.get(obj, [])))


@method("NSArray", "reverseObjectEnumerator")
def _array_reverse_enum(R, obj, sel):
    R.ret(new_enumerator(R, list(reversed(R.state.get(obj, [])))))


@method("NSDictionary", "keyEnumerator")
def _dict_key_enum(R, obj, sel):
    R.ret(new_enumerator(R, [k for k, _v in _dict(R, obj).values()]))


@method("NSDictionary", "objectEnumerator")
def _dict_obj_enum(R, obj, sel):
    R.ret(new_enumerator(R, [v for _k, v in _dict(R, obj).values()]))


def _set(R: Runtime, obj: int) -> dict:
    s = R.state.get(obj)
    if not isinstance(s, dict):
        R.state[obj] = {}
        s = R.state[obj]
    return s   # py_value(key) -> object


def new_set(R: Runtime, items: List[int], mutable: bool = False) -> int:
    obj = R.alloc(R.host("NSMutableSet" if mutable else "NSSet"))
    s = _set(R, obj)
    for o in items:
        s.setdefault(py_value(R, o), o)
    return obj


@method("NSSet", "init")
def _set_init(R, obj, sel):
    _set(R, obj)
    R.ret(obj)


@method("NSSet", "initWithObjects:count:")
def _set_init_objects(R, obj, sel):
    s = _set(R, obj)
    for i in range(R.x(3)):
        o = R.m.u64(R.x(2) + 8 * i)
        s.setdefault(py_value(R, o), o)
    R.ret(obj)


@method("NSSet", "initWithArray:")
def _set_init_array(R, obj, sel):
    s = _set(R, obj)
    for o in R.state.get(R.x(2), []):
        s.setdefault(py_value(R, o), o)
    R.ret(obj)


@classmethod_("NSSet", "set")
def _set_empty(R, cls, sel):
    R.ret(new_set(R, [], R.by_addr[cls].name == "NSMutableSet"))


@classmethod_("NSSet", "setWithArray:")
def _set_with_array(R, cls, sel):
    R.ret(new_set(R, list(R.state.get(R.x(2), [])), R.by_addr[cls].name == "NSMutableSet"))


@classmethod_("NSSet", "setWithObjects:count:")
def _set_with_objects(R, cls, sel):
    R.ret(new_set(R, [R.m.u64(R.x(2) + 8 * i) for i in range(R.x(3))], R.by_addr[cls].name == "NSMutableSet"))


@method("NSSet", "count")
def _set_count(R, obj, sel):
    R.ret(len(_set(R, obj)))


@method("NSSet", "member:")
def _set_member(R, obj, sel):
    R.ret(_set(R, obj).get(py_value(R, R.x(2)), 0))


@method("NSSet", "containsObject:")
def _set_contains(R, obj, sel):
    R.ret(1 if py_value(R, R.x(2)) in _set(R, obj) else 0)


@method("NSSet", "allObjects")
def _set_all(R, obj, sel):
    R.ret(new_array(R, list(_set(R, obj).values())))


@method("NSSet", "anyObject")
def _set_any(R, obj, sel):
    R.ret(next(iter(_set(R, obj).values()), 0))


@method("NSSet", "objectEnumerator")
def _set_enum(R, obj, sel):
    R.ret(new_enumerator(R, list(_set(R, obj).values())))


@method("NSSet", "countByEnumeratingWithState:objects:count:")
def _set_fast_enum(R, obj, sel):
    fast_enumerate(R, list(_set(R, obj).values()), R.x(2), R.x(3), R.x(4))


@method("NSSet", "copy", "copyWithZone:")
def _set_copy(R, obj, sel):
    R.ret(new_set(R, list(_set(R, obj).values())))


@method("NSSet", "mutableCopy")
def _set_mutable_copy(R, obj, sel):
    R.ret(new_set(R, list(_set(R, obj).values()), True))


@method("NSMutableSet", "addObject:")
def _set_add(R, obj, sel):
    _set(R, obj).setdefault(py_value(R, R.x(2)), R.x(2))


@method("NSMutableSet", "removeObject:")
def _set_remove(R, obj, sel):
    _set(R, obj).pop(py_value(R, R.x(2)), None)


@method("NSMutableSet", "removeAllObjects")
def _set_clear(R, obj, sel):
    _set(R, obj).clear()


@method("NSMutableSet", "copy", "copyWithZone:")
def _mset_copy(R, obj, sel):
    R.ret(new_set(R, list(_set(R, obj).values())))


# NSStringEncoding -> Python codec, for every encoding maclayer can convert (see encodings.py)
_PY_ENCODINGS = {**{(e.ns or 0x80000000 | e.cf): e.codec for e in _encodings.TABLE if e.codec}, 6: "mac_roman"}


def decode_bytes(data: bytes, encoding: int):
    """bytes in an NSStringEncoding to str; None where Apple's initializers return nil (invalid bytes)."""
    name = _PY_ENCODINGS.get(encoding & 0xFFFFFFFF)
    if name is None:
        return None
    if name == "utf-16" and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        name = "utf-16-le"
    try:
        text = data.decode(name)
    except (UnicodeDecodeError, LookupError):
        return None
    if name.startswith("utf-8") and text.startswith("\ufeff"):
        text = text[1:]
    return text


@method("NSString", "getBytes:maxLength:usedLength:encoding:options:range:remainingRange:")
def _string_get_bytes(R, obj, sel):
    # buffer x2, maxLength x3, usedLength* x4, encoding x5, options x6; the NSRange (16 bytes) does not fit
    # in x7, so it and remainingRange* are on the stack
    m = R.m
    buf, cap, used_p, enc = R.x(2), R.x(3), R.x(4), R.x(5)
    sp = m.sp
    loc, length, rest_p = m.u64(sp), m.u64(sp + 8), m.u64(sp + 16)
    units = py_str(R, obj).encode("utf-16-le")[2 * loc: 2 * (loc + length)].decode("utf-16-le", "surrogatepass")
    codec = _PY_ENCODINGS.get(enc)
    if codec is None:
        return R.ret(0)
    if codec == "utf-16":
        codec = "utf-16-le"                        # getBytes writes no byte-order mark
    out = bytearray()
    consumed = 0                                   # UTF-16 units converted
    for ch in units:
        try:
            b = ch.encode(codec, "surrogatepass")
        except UnicodeEncodeError:
            break
        if buf and len(out) + len(b) > cap:
            break
        out += b
        consumed += 2 if ord(ch) > 0xFFFF else 1
    if buf:
        m.write(buf, bytes(out))
    if used_p:
        m.put_u64(used_p, len(out))
    if rest_p:
        m.put_u64(rest_p, loc + consumed)
        m.put_u64(rest_p + 8, length - consumed)
    R.ret(1 if consumed or not length else 0)


# ======================================================================= what the compiled half of the collections asks (containers.py)

@libc("maclayer_lay")
def _lay(L):
    """(collection) -> whether its elements are in the program's memory now"""
    R, obj = L.m.objc, L.arg(0)
    st = R.state.known(obj)
    if not isinstance(st, (containers.Items, containers.Table)):
        return L.ret(0)
    if not st.laid and st.wanted():
        st.lay_out()
    L.ret(1 if st.laid else 0)


@libc("maclayer_kind")
def _kind(L):
    L.ret(L.m.objc.kind_of(L.arg(0)))


@libc("maclayer_hash")
def _shared_hash(L):
    R, obj = L.m.objc, L.arg(0)
    value = py_value(R, obj)
    if value[0] == "s":
        lay_out(R, obj, utf16(R, value[1]))
    L.ret(containers.key_hash(value, obj))


@libc("maclayer_equal")
def _shared_equal(L):
    L.ret(1 if equals(L.m.objc, L.arg(0))(L.arg(1)) else 0)


@libc("maclayer_hold")
def _shared_hold(L):
    L.m.objc.hold(L.arg(0))

"""Archives of the kind NSArchiver wrote before keyed ones (their files begin with "streamtyped" or, from the
PowerPC, "typedstream"). Reading them, in two steps: `read` takes a stream apart into plain Python values,
`unarchive` makes the objects."""

from __future__ import annotations

import struct
from typing import Dict, List, Optional, Tuple

from .objc import method

NEW, NIL, END, INT2, INT4, FLOATING, FIRST_REFERENCE = 0x84, 0x85, 0x86, 0x81, 0x82, 0x83, 0x92
INTEGERS = "sSiIlLqQ"


class Archived:
    """An object: its class, the class's ancestors with their versions, and its values in the order written."""

    def __init__(self):
        self.classes: List[Tuple[str, int]] = []
        self.groups: List[Tuple[str, list]] = []          # (type encoding, values)

    @property
    def name(self) -> str:
        return self.classes[0][0] if self.classes else ""

    def values(self) -> list:
        return [v for _t, values in self.groups for v in values]


def split_types(encoding: str) -> List[str]:
    """ "ffff" -> f f f f; "i[4c]{p=ff}@" -> i [4c] {p=ff} @ """
    out, i = [], 0
    while i < len(encoding):
        j, depth = i, 0
        while True:
            ch = encoding[j]
            depth += (ch in "[{(") - (ch in "]})")
            j += 1
            if depth <= 0 and ch != "^":
                break
        out.append(encoding[i:j])
        i = j
    return out


class Reader:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0
        self.strings: List[bytes] = []
        self.objects: list = []
        if self.byte() != 4:
            raise ValueError("not a typed stream")
        mark = self.take(self.byte())
        if mark not in (b"streamtyped", b"typedstream"):
            raise ValueError("not a typed stream")
        self.order = "<" if mark == b"streamtyped" else ">"
        self.system = self.integer(True)

    def take(self, n: int) -> bytes:
        if n < 0 or self.at + n > len(self.data):
            raise ValueError("the typed stream ends too early")
        self.at += n
        return self.data[self.at - n:self.at]

    def byte(self) -> int:
        return self.take(1)[0]

    def integer(self, signed: bool, head: Optional[int] = None) -> int:
        head = self.byte() if head is None else head
        if head == INT2:
            return struct.unpack(self.order + ("h" if signed else "H"), self.take(2))[0]
        if head == INT4:
            return struct.unpack(self.order + ("i" if signed else "I"), self.take(4))[0]
        return head - 256 if head > 127 and signed else head

    def reference(self, head: int) -> int:
        return self.integer(True, head) - (FIRST_REFERENCE - 256)

    def shared_string(self) -> Optional[bytes]:
        head = self.byte()
        if head == NIL:
            return None
        if head == NEW:
            text = self.take(self.integer(False))
            self.strings.append(text)
            return text
        return self.strings[self.reference(head)]

    def class_(self) -> List[Tuple[str, int]]:
        head = self.byte()
        if head == NIL:
            return []
        if head != NEW:
            return self.objects[self.reference(head)]
        name, version = (self.shared_string() or b"").decode("latin-1"), self.integer(True)
        chain: List[Tuple[str, int]] = [(name, version)]
        self.objects.append(chain)
        chain += self.class_()
        return chain

    def object(self) -> Optional[Archived]:
        head = self.byte()
        if head == NIL:
            return None
        if head != NEW:
            return self.objects[self.reference(head)]
        o = Archived()
        self.objects.append(o)
        o.classes = self.class_()
        while self.data[self.at:self.at + 1] != bytes([END]):
            o.groups.append(self.group())
        self.at += 1
        return o

    def group(self) -> Tuple[str, list]:
        encoding = (self.shared_string() or b"").decode("latin-1")
        return encoding, [self.value(t) for t in split_types(encoding)]

    def value(self, t: str):
        kind = t[0]
        if kind in "cC":
            n = self.byte()
            return n - 256 if kind == "c" and n > 127 else n
        if kind in INTEGERS:
            return self.integer(kind.islower())
        if kind in "fd":
            head = self.byte()
            if head == FLOATING:
                return struct.unpack(self.order + kind, self.take(4 if kind == "f" else 8))[0]
            return float(self.integer(True, head))
        if kind == "@":
            return self.object()
        if kind == "#":
            return self.class_()
        if kind == "*":                                   # shared like an object: by its number among them
            head = self.byte()
            if head == NIL:
                return None
            if head != NEW:
                return self.objects[self.reference(head)]
            text = self.shared_string()
            self.objects.append(text)
            return text
        if kind in "%:":
            return self.shared_string()
        if kind == "+":
            return self.take(self.integer(False))
        if kind == "[":
            digits = "".join(ch for ch in t[1:-1] if ch.isdigit())[:9]
            inner, n = t[1 + len(digits):-1], int(digits or 0)
            return self.take(n) if inner in "cC" else [self.value(inner) for _ in range(n)]
        if kind == "{":
            return [self.value(x) for x in split_types(t[1:-1].partition("=")[2])]
        if kind == "!":
            return None
        raise ValueError(f"a typed stream with a value of type {t}")


def is_typedstream(data: bytes) -> bool:
    return data[:2] == b"\x04\x0b" and data[2:13] in (b"streamtyped", b"typedstream")


def read(data: bytes) -> list:
    """The values at the top of a stream (mostly one object)."""
    r, out = Reader(data), []
    try:
        while r.at < len(data):
            out += r.group()[1]
    except (IndexError, RecursionError):
        raise ValueError("a damaged typed stream") from None
    return out


# ======================================================================= as objects

class Maker:
    """The objects of a stream, each made once."""

    def __init__(self, R):
        self.R, self.made = R, {}

    def make(self, v) -> int:
        from .foundation import new_string

        if v is None:
            return 0
        if isinstance(v, bytes):
            return new_string(self.R, v.decode("utf-8", "replace"))
        if not isinstance(v, Archived):
            return 0
        if id(v) not in self.made:
            self.made[id(v)] = self.build(v) or 0
        return self.made[id(v)]

    def build(self, o: Archived) -> int:
        R, name = self.R, o.name
        cls = R.by_name.get(name)
        guest = R.lookup(cls, "initWithCoder:") if cls is not None else None
        if guest is not None and guest[0] == "guest":
            return self.with_coder(o, cls)
        for known, _version in o.classes:
            fn = getattr(self, "make_" + known, None)
            if fn is not None:
                return fn(o)
        return self.with_coder(o, cls) if cls is not None and guest is not None else 0

    def with_coder(self, o: Archived, cls) -> int:
        """An object of the program's own class: it reads its values itself."""
        R = self.R
        obj = R.send(cls.addr, "alloc")
        self.made[id(o)] = obj                            # (what is in it may refer to it)
        coder = R.alloc(R.host("NSUnarchiver"))
        R.state[("stream", coder)] = (self, o, [0])
        return R.send(obj, "initWithCoder:", coder)

    # ---------------------------------------------------------------- the classes everybody has
    def make_NSString(self, o):
        from .foundation import new_string

        text = (o.values() or [b""])[0]
        new = new_string(self.R, text.decode("utf-8", "replace") if isinstance(text, bytes) else "")
        return self.R.send(new, "mutableCopy") if "Mutable" in o.name else new

    def make_NSValue(self, o):
        from .foundation import new_number

        values = o.values()                               # its type, then the value
        kind = (values[0] or b"").decode("latin-1") if values else ""
        if len(values) < 2 or kind[:1] not in tuple("cCfd" + INTEGERS):
            if kind.startswith("{") and len(values) > 1:
                numbers = [float(x) for x in _flat(values[1])]
                sel = {2: "valueWithSize:" if "ize" in kind else "valueWithPoint:", 4: "valueWithRect:"}.get(len(numbers))
                return self.R.send(self.R.host("NSValue").addr, sel, fargs=tuple(numbers)) if sel else 0
            return 0
        return new_number(self.R, float(values[1]) if kind in "fd" else int(values[1]))

    make_NSNumber = make_NSValue

    def make_NSArray(self, o):
        from .foundation import new_array

        items = [self.make(v) for v in o.values()[1:]]    # (how many, then they)
        new = new_array(self.R, [i for i in items if i])
        return self.R.send(new, "mutableCopy") if "Mutable" in o.name else new

    def make_NSSet(self, o):
        return self.R.send(self.R.host(o.name if "Mutable" in o.name else "NSSet").addr, "setWithArray:", self.make_NSArray(o))

    def make_NSDictionary(self, o):
        from .foundation_collections import new_dictionary

        items = [self.make(v) for v in o.values()[1:]]
        return new_dictionary(self.R, list(zip(items[::2], items[1::2])), "Mutable" in o.name)

    def make_NSData(self, o):
        from .foundation_extras import new_data

        return new_data(self.R, next((v for v in o.values() if isinstance(v, bytes)), b""), "Mutable" in o.name)

    def make_NSDate(self, o):
        from .foundation_time import new_date

        return new_date(self.R, float((o.values() or [0.0])[0]) + 978307200.0)

    def make_NSNull(self, _o):
        return self.R.send(self.R.host("NSNull").addr, "null")

    def make_NSURL(self, o):
        text = next((self.make(v) for v in reversed(o.values()) if isinstance(v, Archived)), 0)
        return self.R.send(self.R.host("NSURL").addr, "URLWithString:", text) if text else 0

    def make_NSColor(self, o):
        """Its kind, then its numbers; or for one with a name: the list it is in, the name, the colour itself."""
        send, v = self.R.send, o.values()
        kind, n = v[0] if v else 0, v[1:]
        color = self.R.host("NSColor").addr
        if kind in (1, 2) and len(n) >= 4:
            return send(color, "colorWithCalibratedRed:green:blue:alpha:" if kind == 1 else "colorWithDeviceRed:green:blue:alpha:",
                        fargs=tuple(map(float, n[:4])))
        if kind in (3, 4) and len(n) >= 2:
            return send(color, "colorWithCalibratedWhite:alpha:" if kind == 3 else "colorWithDeviceWhite:alpha:",
                        fargs=tuple(map(float, n[:2])))
        if kind == 5 and len(n) >= 5:
            return send(color, "colorWithDeviceCyan:magenta:yellow:black:alpha:", fargs=tuple(map(float, n[:5])))
        if kind == 6 and len(n) >= 3:
            named = send(color, "colorWithCatalogName:colorName:", self.make(n[0]), self.make(n[1]))
            return named or self.make(n[2])
        return 0

    def make_NSFont(self, o):
        from .foundation import new_string

        v = o.values()                                    # its name (often as UTF-16), its size, ...
        raw = next((x for x in v if isinstance(x, bytes)), b"")
        size = next((x for x in v if isinstance(x, float)), 12.0)
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            name = raw.decode("utf-16", "replace")
        else:
            name = raw.decode("utf-16-le" if b"\0" in raw[1:2] else "latin-1", "replace")
        font = self.R.host("NSFont").addr
        name = name.strip("\0")
        return self.R.send(font, "fontWithName:size:", new_string(self.R, name), fargs=(size,)) or \
            self.R.send(font, "systemFontOfSize:", fargs=(size,))

    def make_NSAttributedString(self, o):
        """The text, then for each run its attributes' number and length, with the attributes where they are new."""
        R = self.R
        text = self.make(o.groups[0][1][0]) if o.groups else 0
        new = R.send(R.send(R.host("NSMutableAttributedString").addr, "alloc"), "initWithString:", text)
        known: List[int] = []
        at, i = 0, 1
        while i < len(o.groups):
            encoding, values = o.groups[i]
            i += 1
            if encoding != "iI":
                continue
            number, length = values
            if number > len(known) and i < len(o.groups):
                known.append(self.make(o.groups[i][1][0]))
                i += 1
            if 0 < number <= len(known) and known[number - 1]:
                R.send(new, "setAttributes:range:", known[number - 1], at, length)
            at += length
        return new if "Mutable" in o.name else R.send(new, "copy")


def _flat(v) -> list:
    return [y for x in v for y in _flat(x)] if isinstance(v, list) else [v]


def unarchive(R, data: bytes) -> int:
    """The object a stream holds; 0: there is none, or it cannot be read."""
    try:
        values = read(data)
    except ValueError:
        return 0
    maker = Maker(R)
    return maker.make(values[0]) if values else 0


# ======================================================================= the coder a program's own classes read from

def next_group(R, coder: int) -> Optional[Tuple[str, list]]:
    maker_and_object = R.state.get(("stream", coder))
    if maker_and_object is None:
        return None
    _maker, o, at = maker_and_object
    if at[0] >= len(o.groups):
        return None
    at[0] += 1
    return o.groups[at[0] - 1]


def store(R, maker: Maker, t: str, value, where: int) -> int:
    """Write a value as C has it; how many bytes that took."""
    kind = t[0]
    if kind == "@":
        R.m.put_u64(where, maker.make(value))
        return 8
    if kind in "*%:":
        R.m.put_u64(where, R.m.libc.new_cstr(value) if value is not None else 0)
        return 8
    if kind == "[":
        if isinstance(value, bytes):
            R.m.write(where, value)
            return len(value)
        inner = t[1:-1].lstrip("0123456789")
        n = 0
        for v in value:
            n += store(R, maker, inner, v, where + n)
        return n
    if kind == "{":
        n = 0
        for x, v in zip(split_types(t[1:-1].partition("=")[2]), value):
            size = {"c": 1, "C": 1, "s": 2, "S": 2, "i": 4, "I": 4, "f": 4}.get(x[0], 8)
            n = -(-n // size) * size
            n += store(R, maker, x, v, where + n)
        return n
    form: Dict[str, str] = {"c": "b", "C": "B", "s": "h", "S": "H", "i": "i", "I": "I", "l": "q", "L": "Q", "q": "q", "Q": "Q",
                            "f": "f", "d": "d"}
    raw = struct.pack("<" + form[kind], value)
    R.m.write(where, raw)
    return len(raw)


@method("NSUnarchiver", "initForReadingWithData:")
def _for_reading(R, obj, sel):
    from .foundation_extras import data_bytes

    try:
        values = read(data_bytes(R, R.x(2))) if R.x(2) else []
    except ValueError:
        return R.ret(0)
    top = Archived()
    top.groups = [("@" if v is None or isinstance(v, Archived) else "+", [v]) for v in values]
    R.state[("stream", obj)] = (Maker(R), top, [0])
    R.ret(obj)


@method("NSUnarchiver", "decodeObject", "decodeDataObject", "decodePropertyList")
def _decode_object(R, obj, sel):
    g = next_group(R, obj)
    R.ret(R.state[("stream", obj)][0].make(g[1][0]) if g and g[1] else 0)


@method("NSUnarchiver", "decodeValueOfObjCType:at:", "decodeValueOfObjCType:at:size:")
def _decode_value(R, obj, sel):
    where, g = R.x(3), next_group(R, obj)
    if g:
        store(R, R.state[("stream", obj)][0], split_types(g[0])[0], g[1][0], where)


@method("NSUnarchiver", "decodeValuesOfObjCTypes:")
def _decode_values(R, obj, sel):
    """The places follow on the stack."""
    at, g = R.m.sp, next_group(R, obj)
    for i, (t, v) in enumerate(zip(split_types(g[0]), g[1]) if g else ()):
        store(R, R.state[("stream", obj)][0], t, v, R.m.u64(at + 8 * i))


@method("NSUnarchiver", "decodeArrayOfObjCType:count:at:")
def _decode_array(R, obj, sel):
    where, g = R.x(4), next_group(R, obj)
    if g:
        store(R, R.state[("stream", obj)][0], split_types(g[0])[0], g[1][0], where)


@method("NSUnarchiver", "decodePoint", "decodeSize", "decodeRect")
def _decode_geometry(R, obj, sel):
    g = next_group(R, obj)
    numbers = [float(x) for x in _flat(g[1])] if g else []
    R.ret_d(*(numbers + [0.0] * 4)[:4 if sel == "decodeRect" else 2])


@method("NSUnarchiver", "versionForClassName:")
def _version_for(R, obj, sel):
    from .foundation import py_str

    held, name = R.state.get(("stream", obj)), py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(next((v for n, v in held[1].classes if n == name), 0x7FFFFFFFFFFFFFFF) if held else 0x7FFFFFFFFFFFFFFF)


@method("NSUnarchiver", "isAtEnd", "allowsKeyedCoding", "systemVersion")
def _coder_facts(R, obj, sel):
    held = R.state.get(("stream", obj))
    R.ret(int(held is None or held[2][0] >= len(held[1].groups)) if sel == "isAtEnd" else 1000 if sel == "systemVersion" else 0)

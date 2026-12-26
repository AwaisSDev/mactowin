"""Keyed archiving: NSKeyedArchiver and NSKeyedUnarchiver for data, in Apple's own format (a binary
property list with $archiver, $version, $top and $objects, references as CF$UID). Foundation's
classes encode the way Apple's do (NS.objects, NS.keys, NS.string, NS.time...), so archives made on a
Mac read here and the other way round; the program's own classes go through their -encodeWithCoder:
and -initWithCoder:. NSArchiver/NSUnarchiver (the old sequential archivers) use the same format.

The nib loader keeps its own NSKeyedUnarchiver state (nib.CoderState); the methods here pass any
decoder that is not a data decoder on to the nib loader's."""

from __future__ import annotations

import plistlib
import struct
from typing import Dict, List, Optional

from .foundation import new_array, new_number, new_string, py_str, py_value
from .foundation_collections import _items, new_dictionary
from .foundation_extras import _set_error, data_bytes, new_data
from .objc import _HOST_CLASSES, _HOST_METHODS, Runtime, classmethod_, host_class, method

for _n, _s in (("NSCoder", "NSObject"), ("NSKeyedArchiver", "NSCoder"), ("NSArchiver", "NSCoder"),
               ("NSUnarchiver", "NSCoder")):
    if _n not in _HOST_CLASSES or _HOST_CLASSES[_n].get("missing"):
        host_class(_n, _s)

UID = plistlib.UID
REFERENCE = 978307200.0


def _classes_of(R: Runtime, obj: int) -> List[str]:
    out = []
    k = R.class_of(obj)
    while k is not None:
        name = k.name
        if name.startswith("__NSCF") or name.startswith("__NS"):
            k = k.superclass
            continue
        out.append(k.public)
        k = k.superclass
    return out


def _codes_itself(R: Runtime, obj: int) -> bool:
    """Whether the program's own code writes this object. (Swift's strings and collections are the program's
    classes too, but are archived as the Foundation classes they stand for.)"""
    c = R.class_of(obj)
    found = R.lookup(c, "encodeWithCoder:") if c.guest else None
    return found is not None and found[0] == "guest"


def _public_class(R: Runtime, obj: int) -> List[str]:
    """The class names Foundation archives its own objects under."""
    for base, mutable in (("NSArray", "NSMutableArray"), ("NSDictionary", "NSMutableDictionary"),
                          ("NSSet", "NSMutableSet"), ("NSOrderedSet", "NSMutableOrderedSet"),
                          ("NSIndexSet", "NSMutableIndexSet"), ("NSData", "NSMutableData"),
                          ("NSAttributedString", "NSMutableAttributedString")):
        if R.is_kind(obj, base) and not _codes_itself(R, obj):
            if R.is_kind(obj, mutable):
                return [mutable, base, "NSObject"]
            return [base, "NSObject"]
    for name in ("NSDate", "NSURL", "NSUUID", "NSNull", "NSColor", "NSFont", "NSValue", "NSError", "NSLocale",
                 "NSTimeZone", "NSCharacterSet"):
        if R.is_kind(obj, name) and not _codes_itself(R, obj):
            return [name, "NSObject"]
    return _classes_of(R, obj)


# ======================================================================= encoding

class Encoder:
    def __init__(self):
        self.objects: list = ["$null"]
        self.uids: Dict[int, int] = {}            # object -> index in $objects
        self.class_uids: Dict[tuple, int] = {}
        self.current: Optional[dict] = None       # the dictionary the encoding object writes into
        self.top: dict = {}
        self.finished = False
        self.data_obj = 0                         # initForWritingWithMutableData:
        self.unkeyed = 0
        self.names: Dict[int, str] = {}           # what the program wants its classes to be called in the archive


def _enc(R: Runtime, coder: int) -> Optional[Encoder]:
    st = R.state.get(coder)
    return st if isinstance(st, Encoder) else None


def _class_uid(enc: Encoder, classes: List[str]) -> UID:
    key = tuple(classes)
    if key not in enc.class_uids:
        enc.class_uids[key] = len(enc.objects)
        enc.objects.append({"$classname": classes[0], "$classes": list(classes)})
    return UID(enc.class_uids[key])


def encode_object(R: Runtime, enc: Encoder, obj: int) -> UID:
    if not obj:
        return UID(0)
    if obj in enc.uids:
        return UID(enc.uids[obj])
    pv = py_value(R, obj)
    if pv[0] == "s" and not _codes_itself(R, obj):
        idx = len(enc.objects)
        enc.uids[obj] = idx
        if R.is_kind(obj, "NSMutableString"):
            enc.objects.append({"NS.string": pv[1], "$class": None})
            enc.objects[idx]["$class"] = _class_uid(enc, ["NSMutableString", "NSString", "NSObject"])
        else:
            enc.objects.append(pv[1])
        return UID(idx)
    if pv[0] == "n" and not _codes_itself(R, obj):
        st = R.state.get(obj)
        kind = st[1] if isinstance(st, tuple) and len(st) > 1 else "q"
        idx = len(enc.objects)
        enc.uids[obj] = idx
        v = pv[1]
        enc.objects.append(bool(v) if kind in ("c", "B") and v in (0, 1) else (float(v) if kind in ("f", "d") else v))
        return UID(idx)
    idx = len(enc.objects)
    enc.uids[obj] = idx
    d: dict = {}
    enc.objects.append(d)
    classes = _public_class(R, obj)
    name = classes[0]
    if name in ("NSData", "NSMutableData"):
        if name == "NSData":
            enc.objects[idx] = data_bytes(R, obj)
            return UID(idx)
        d["NS.data"] = data_bytes(R, obj)
    elif name in ("NSArray", "NSMutableArray", "NSSet", "NSMutableSet", "NSOrderedSet", "NSMutableOrderedSet"):
        items = _items(R, obj) if "Array" in name else list((R.state.get(obj) or {}).values()) \
            if isinstance(R.state.get(obj), dict) else _items(R, obj)
        d["NS.objects"] = [encode_object(R, enc, o) for o in items]
    elif name in ("NSDictionary", "NSMutableDictionary"):
        pairs = list((R.state.get(obj) or {}).values())
        d["NS.keys"] = [encode_object(R, enc, k) for k, _ in pairs]
        d["NS.objects"] = [encode_object(R, enc, v) for _, v in pairs]
    elif name == "NSDate":
        from .foundation_time import date_value

        d["NS.time"] = date_value(R, obj) - REFERENCE
    elif name == "NSURL":
        from .foundation_extras import url_text

        d["NS.base"] = UID(0)
        d["NS.relative"] = encode_object(R, enc, new_string(R, url_text(R, obj)))
    elif name == "NSUUID":
        import uuid as pyuuid

        d["NS.uuidbytes"] = pyuuid.UUID(py_str(R, R.send(obj, "UUIDString"))).bytes
    elif name == "NSNull":
        pass
    elif name == "NSColor":
        rgba = R.state.get(obj)
        if isinstance(rgba, tuple) and len(rgba) == 4:
            d["NSColorSpace"] = 1
            d["NSRGB"] = (" ".join(f"{c:g}" for c in rgba[:3]) + (f" {rgba[3]:g}" if rgba[3] != 1 else "")).encode() \
                + b"\0"
    elif name == "NSFont":
        from .fonts import font_name

        st = R.state.get(obj)
        d["NSName"] = encode_object(R, enc, new_string(R, font_name(R, obj)))
        d["NSSize"] = float(st[0]) if isinstance(st, tuple) else 12.0
        d["NSfFlags"] = 16
    else:
        saved = enc.current, enc.unkeyed
        enc.current, enc.unkeyed = d, 0                   # (values without keys are numbered in each object)
        try:
            if R.responds(obj, "encodeWithCoder:"):
                coder = R.data_cells["active_encoder"]
                R.send(obj, "encodeWithCoder:", coder)
        finally:
            enc.current, enc.unkeyed = saved
    called = enc.names.get(R.class_of(obj).addr) or R.data_cells.get("archive-names", {}).get(R.class_of(obj).addr)
    d["$class"] = _class_uid(enc, [called] + classes[1:] if called else classes)
    return UID(idx)


def _new_encoder(R: Runtime, cls_name: str = "NSKeyedArchiver") -> int:
    coder = R.alloc(R.host(cls_name))
    R.state[coder] = Encoder()
    return coder


def finish(R: Runtime, coder: int) -> bytes:
    enc = _enc(R, coder)
    archive = {"$archiver": "NSKeyedArchiver", "$version": 100000, "$top": enc.top, "$objects": enc.objects}
    data = plistlib.dumps(_strip_none(archive), fmt=plistlib.FMT_BINARY, sort_keys=False)
    enc.finished = True
    if enc.data_obj:
        R.send(enc.data_obj, "setData:", new_data(R, data))
    return data


def _strip_none(v):
    if isinstance(v, dict):
        return {k: _strip_none(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [_strip_none(x) for x in v]
    return v


def archive_root(R: Runtime, obj: int, cls_name: str = "NSKeyedArchiver") -> bytes:
    coder = _new_encoder(R, cls_name)
    enc = _enc(R, coder)
    previous = R.data_cells.get("active_encoder")
    R.data_cells["active_encoder"] = coder
    try:
        enc.top["root"] = encode_object(R, enc, obj)
    finally:
        R.data_cells["active_encoder"] = previous
    return finish(R, coder)


@classmethod_("NSKeyedArchiver", "archivedDataWithRootObject:", "archivedDataWithRootObject:requiringSecureCoding:error:")
def _ka_archive(R, cls, sel):
    R.ret(new_data(R, archive_root(R, R.x(2))))


@classmethod_("NSArchiver", "archivedDataWithRootObject:")
def _a_archive(R, cls, sel):
    R.ret(new_data(R, archive_root(R, R.x(2))))


@classmethod_("NSKeyedArchiver", "archiveRootObject:toFile:")
@classmethod_("NSArchiver", "archiveRootObject:toFile:")
def _ka_to_file(R, cls, sel):
    data = archive_root(R, R.x(2))
    try:
        with open(R.m.map_path(py_str(R, R.x(3))), "wb") as f:
            f.write(data)
        R.ret(1)
    except OSError:
        R.ret(0)


@method("NSKeyedArchiver", "init", "initRequiringSecureCoding:")
def _ka_init(R, obj, sel):
    R.state[obj] = Encoder()
    R.data_cells["active_encoder"] = obj
    R.ret(obj)


@method("NSKeyedArchiver", "initForWritingWithMutableData:")
def _ka_init_data(R, obj, sel):
    R.state[obj] = Encoder()
    R.state[obj].data_obj = R.x(2)
    R.data_cells["active_encoder"] = obj
    R.ret(obj)


def _target(R: Runtime, coder: int) -> dict:
    """Where an -encode...:forKey: goes: the object being encoded, or the archive's top level."""
    enc = _enc(R, coder)
    return enc.current if enc.current is not None else enc.top


def _encode_value(R: Runtime, coder: int, key_reg: int, value) -> None:
    _target(R, coder)[py_str(R, R.x(key_reg))] = value


@method("NSKeyedArchiver", "encodeObject:forKey:", "encodeConditionalObject:forKey:")
def _ka_encode_object(R, obj, sel):
    enc = _enc(R, obj)
    previous = R.data_cells.get("active_encoder")
    R.data_cells["active_encoder"] = obj
    try:
        uid = encode_object(R, enc, R.x(2))
    finally:
        R.data_cells["active_encoder"] = previous
    _encode_value(R, obj, 3, uid)


@method("NSKeyedArchiver", "encodeObject:", "encodeRootObject:")
def _ka_encode_unkeyed(R, obj, sel):
    _append_unkeyed(R, obj, _encoded(R, obj, R.x(2)))


def _encoded(R: Runtime, coder: int, obj: int) -> UID:
    previous = R.data_cells.get("active_encoder")
    R.data_cells["active_encoder"] = coder
    try:
        return encode_object(R, _enc(R, coder), obj)
    finally:
        R.data_cells["active_encoder"] = previous


def _append_unkeyed(R: Runtime, coder: int, value) -> None:
    enc = _enc(R, coder)
    _target(R, coder)["$" + str(enc.unkeyed)] = value
    enc.unkeyed += 1


_GEOMETRY = {"CGPoint": 2, "CGSize": 2, "CGRect": 4, "NSPoint": 2, "NSSize": 2, "NSRect": 4}
_FORMATS = {"c": "b", "C": "B", "B": "?", "s": "h", "S": "H", "i": "i", "I": "I", "l": "q", "L": "Q", "q": "q",
            "Q": "Q", "f": "f", "d": "d"}


def _struct_name(kind: str) -> str:
    return kind[1:].partition("=")[0].rstrip("}").lstrip("_") if kind.startswith("{") else ""


@method("NSKeyedArchiver", "encodeValueOfObjCType:at:")
def _ka_encode_value_of_type(R, obj, sel):
    """The old way to archive, without keys: a C value of a type, numbered like the objects."""
    kind, at = R.m.cstr(R.x(2)).decode("latin-1"), R.x(3)
    if kind in _FORMATS:
        size = struct.calcsize(_FORMATS[kind])
        value = struct.unpack("<" + _FORMATS[kind], R.m.read(at, size))[0]
    elif kind.startswith("@"):
        value = _encoded(R, obj, R.m.u64(at))
    elif kind in ("*", ":", "#"):
        p = R.m.u64(at)
        text = "" if not p else R.m.cstr(p).decode("utf-8", "replace") if kind == "*" else R.sel_name(p) if kind == ":" \
            else R.by_addr[p].name
        value = _encoded(R, obj, new_string(R, text) if p else 0)
    elif _struct_name(kind) in _GEOMETRY:
        n = _GEOMETRY[_struct_name(kind)]
        nums = [f"{x:.17g}" for x in struct.unpack(f"<{n}d", R.m.read(at, 8 * n))]
        text = "{" + ", ".join(nums) + "}" if n == 2 else "{{%s, %s}, {%s, %s}}" % tuple(nums)
        value = _encoded(R, obj, new_string(R, text))
    else:
        from .exceptions import throw

        throw(R, "NSInvalidArgumentException", f"-[NSKeyedArchiver {sel}]: this archiver cannot encode type {kind}")
        return
    _append_unkeyed(R, obj, value)


@method("NSKeyedArchiver", "encodeInteger:forKey:", "encodeInt:forKey:", "encodeInt32:forKey:", "encodeInt64:forKey:")
def _ka_encode_int(R, obj, sel):
    v = R.x(2)
    if sel in ("encodeInt:forKey:", "encodeInt32:forKey:"):
        v &= 0xFFFFFFFF
        v = v - (1 << 32) if v >> 31 else v
    else:
        v = v - (1 << 64) if v >> 63 else v
    _encode_value(R, obj, 3, v)


@method("NSKeyedArchiver", "encodeBool:forKey:")
def _ka_encode_bool(R, obj, sel):
    _encode_value(R, obj, 3, bool(R.x(2) & 0xFF))


@method("NSKeyedArchiver", "encodeDouble:forKey:", "encodeFloat:forKey:")
def _ka_encode_double(R, obj, sel):
    v = R.d(0)
    if sel == "encodeFloat:forKey:":
        v = struct.unpack("<f", struct.pack("<d", v)[:4])[0]
    _encode_value(R, obj, 2, v)


@method("NSKeyedArchiver", "encodeBytes:length:forKey:")
def _ka_encode_bytes(R, obj, sel):
    _encode_value(R, obj, 4, R.m.read(R.x(2), R.x(3)) if R.x(3) else b"")


@method("NSKeyedArchiver", "encodePoint:forKey:", "encodeSize:forKey:")
def _ka_encode_pair(R, obj, sel):
    _encode_value(R, obj, 2, f"{{{R.d(0):g}, {R.d(1):g}}}")


@method("NSKeyedArchiver", "encodeRect:forKey:")
def _ka_encode_rect(R, obj, sel):
    _encode_value(R, obj, 2, f"{{{{{R.d(0):g}, {R.d(1):g}}}, {{{R.d(2):g}, {R.d(3):g}}}}}")


@method("NSKeyedArchiver", "finishEncoding")
def _ka_finish(R, obj, sel):
    if not _enc(R, obj).finished:
        finish(R, obj)


@method("NSKeyedArchiver", "encodedData")
def _ka_encoded(R, obj, sel):
    enc = _enc(R, obj)
    data = finish(R, obj) if not enc.finished else getattr(enc, "data", None)
    if data is None:
        data = finish(R, obj)
    enc.data = data
    R.ret(new_data(R, data))


@method("NSKeyedArchiver", "allowsKeyedCoding", "requiresSecureCoding")
def _ka_flags(R, obj, sel):
    R.ret(1)


@method("NSKeyedArchiver", "setOutputFormat:", "setRequiresSecureCoding:", "setDelegate:")
def _ka_noop(R, obj, sel):
    pass


@classmethod_("NSKeyedArchiver", "setClassName:forClass:")
@method("NSKeyedArchiver", "setClassName:forClass:")
def _ka_set_class_name(R, obj, sel):
    """The archive calls a class something else: every archiver's, or this one's."""
    enc = _enc(R, obj)
    table = enc.names if enc is not None else R.data_cells.setdefault("archive-names", {})
    table[R.x(3)] = py_str(R, R.x(2)) if R.x(2) else ""


@classmethod_("NSKeyedArchiver", "classNameForClass:")
@method("NSKeyedArchiver", "classNameForClass:")
def _ka_class_name(R, obj, sel):
    enc = _enc(R, obj)
    name = (enc.names if enc is not None else R.data_cells.get("archive-names", {})).get(R.x(2), "")
    R.ret(new_string(R, name) if name else 0)


# ======================================================================= decoding

class Decoder:
    def __init__(self, archive: dict):
        self.objects: list = archive.get("$objects", ["$null"])
        self.top: dict = archive.get("$top", {})
        self.memo: Dict[int, int] = {}
        self.current: Optional[dict] = None
        self.unkeyed = 0
        self.failed = False
        self.classes: Dict[str, int] = {}         # what the program wants to be made for a class name of the archive


def _dec(R: Runtime, coder: int) -> Optional[Decoder]:
    st = R.state.get(coder)
    return st if isinstance(st, Decoder) else None


def load_archive(data: bytes) -> Optional[dict]:
    try:
        archive = plistlib.loads(data)
    except Exception:  # noqa: BLE001 - not an archive
        return None
    if not isinstance(archive, dict) or "$objects" not in archive:
        return None
    return archive


def _ref(v) -> Optional[int]:
    if isinstance(v, UID):
        return v.data
    if isinstance(v, dict) and set(v) == {"CF$UID"}:
        return v["CF$UID"]
    return None


def decode_ref(R: Runtime, coder: int, dec: Decoder, idx: int) -> int:
    if idx == 0 or idx >= len(dec.objects):
        return 0
    if idx in dec.memo:
        return dec.memo[idx]
    v = dec.objects[idx]
    if isinstance(v, str):
        obj = new_string(R, v)
    elif isinstance(v, bool):
        obj = new_number(R, 1 if v else 0, "c")
    elif isinstance(v, int):
        obj = new_number(R, v, "q")
    elif isinstance(v, float):
        obj = new_number(R, v, "d")
    elif isinstance(v, (bytes, bytearray)):
        obj = new_data(R, bytes(v))
    elif isinstance(v, dict):
        return _decode_dict(R, coder, dec, idx, v)
    else:
        obj = 0
    dec.memo[idx] = obj
    return obj


def _class_names(dec: Decoder, d: dict) -> List[str]:
    ci = _ref(d.get("$class"))
    c = dec.objects[ci] if ci is not None and ci < len(dec.objects) else {}
    return list(c.get("$classes") or [c.get("$classname", "NSObject")]) if isinstance(c, dict) else ["NSObject"]


def _decode_dict(R: Runtime, coder: int, dec: Decoder, idx: int, d: dict) -> int:
    names = _class_names(dec, d)
    name = names[0]

    def refs(key):
        return [decode_ref(R, coder, dec, _ref(u) or 0) for u in d.get(key, [])]
    if name in ("NSArray", "NSMutableArray"):
        dec.memo[idx] = obj = new_array(R, [], name == "NSMutableArray")
        R.state[obj] = refs("NS.objects")
        return obj
    if name in ("NSDictionary", "NSMutableDictionary"):
        keys, values = refs("NS.keys"), refs("NS.objects")
        obj = new_dictionary(R, list(zip(keys, values)), name == "NSMutableDictionary")
        dec.memo[idx] = obj
        return obj
    if name in ("NSSet", "NSMutableSet", "NSOrderedSet", "NSMutableOrderedSet", "NSCountedSet"):
        from .foundation import new_set
        from .foundation_collections import new_ordered_set

        items = refs("NS.objects")
        obj = new_ordered_set(R, items, "Mutable" in name) if "Ordered" in name else new_set(R, items, "Mutable" in name)
        dec.memo[idx] = obj
        return obj
    if name in ("NSMutableString", "NSString"):
        s = d.get("NS.string", "")
        obj = new_string(R, s if isinstance(s, str) else "", name)
        dec.memo[idx] = obj
        return obj
    if name in ("NSMutableData", "NSData"):
        obj = new_data(R, bytes(d.get("NS.data") or b""), name == "NSMutableData")
        dec.memo[idx] = obj
        return obj
    if name == "NSDate":
        from .foundation_time import new_date

        obj = new_date(R, float(d.get("NS.time", 0.0)) + REFERENCE)
        dec.memo[idx] = obj
        return obj
    if name == "NSURL":
        from .foundation_extras import new_url

        rel = decode_ref(R, coder, dec, _ref(d.get("NS.relative")) or 0)
        obj = new_url(R, py_str(R, rel) if rel else "")
        dec.memo[idx] = obj
        return obj
    if name == "NSUUID":
        import uuid as pyuuid

        u = pyuuid.UUID(bytes=bytes(d.get("NS.uuidbytes") or bytes(16)))
        obj = R.send(R.send(R.host("NSUUID").addr, "alloc"), "initWithUUIDString:", new_string(R, str(u).upper()))
        dec.memo[idx] = obj
        return obj
    if name == "NSNull":
        obj = R.send(R.host("NSNull").addr, "null")
        dec.memo[idx] = obj
        return obj
    if name == "NSColor" and "NSRGB" in d:
        from . import appkit

        parts = [float(p) for p in bytes(d["NSRGB"]).rstrip(b"\0").split()] + [1.0]
        obj = appkit._color(R, tuple((parts + [0.0, 0.0, 0.0])[:3]) + (parts[3] if len(parts) > 4 else 1.0,))
        dec.memo[idx] = obj
        return obj
    if name == "NSColor" and d.get("NSColorSpace") == 6:              # a system colour, by its name
        named = _ref(d.get("NSColorName"))
        text = py_str(R, decode_ref(R, coder, dec, named)) if named is not None else ""
        cls = R.host("NSColor").addr
        kept = _ref(d.get("NSColor"))
        dec.memo[idx] = R.send(cls, text) if text and R.responds(cls, text) else \
            decode_ref(R, coder, dec, kept) if kept is not None else 0
        return dec.memo[idx]
    if name == "NSColor" and "NSWhite" in d:
        from . import appkit

        parts = [float(p) for p in bytes(d["NSWhite"]).rstrip(b"\0").split()] + [1.0]
        obj = appkit._color(R, (parts[0], parts[0], parts[0], parts[1]))
        dec.memo[idx] = obj
        return obj
    if name == "NSFont":
        from .fonts import named_font

        n = decode_ref(R, coder, dec, _ref(d.get("NSName")) or 0)
        obj = named_font(R, py_str(R, n) if n else "", float(d.get("NSSize", 12.0)))
        dec.memo[idx] = obj
        return obj
    # the program's own class (or a framework class it knows how to decode itself)
    cls = 0
    for n in names:
        cls = dec.classes.get(n) or R.data_cells.get("archive-classes", {}).get(n, 0)
        if cls or n == "NSObject" != names[0]:            # (a bare NSObject in place of a class nobody knows helps no one)
            break
        c = R.by_name.get(n)
        if c is not None and not getattr(c, "missing", False):
            cls = c.addr
            break
        if n in _HOST_CLASSES and not _HOST_CLASSES[n].get("missing"):
            cls = R.host(n).addr
            break
    if not cls:
        return 0
    obj = R.send(cls, "alloc")
    dec.memo[idx] = obj
    saved = dec.current, dec.unkeyed
    dec.current, dec.unkeyed = d, 0
    try:
        result = R.send(obj, "initWithCoder:", coder) if R.responds(obj, "initWithCoder:") else R.send(obj, "init")
    finally:
        dec.current, dec.unkeyed = saved
    if result and result != obj:
        dec.memo[idx] = result
    if result and R.responds(result, "awakeAfterUsingCoder:") and R.lookup(R.class_of(result),
                                                                             "awakeAfterUsingCoder:")[0] == "guest":
        result = R.send(result, "awakeAfterUsingCoder:", coder) or result
        dec.memo[idx] = result
    return result


def _new_decoder(R: Runtime, data: bytes) -> int:
    archive = load_archive(data)
    if archive is None:
        return 0
    coder = R.alloc(R.host("NSKeyedUnarchiver"))
    R.state[coder] = Decoder(archive)
    return coder


def unarchive(R: Runtime, data: bytes) -> int:
    from .typedstream import is_typedstream
    from .typedstream import unarchive as from_stream

    if is_typedstream(data):                              # what NSArchiver wrote, before there were keyed archives
        return from_stream(R, data)
    coder = _new_decoder(R, data)
    if not coder:
        return 0
    dec = _dec(R, coder)
    root = _ref(dec.top.get("root"))
    if root is None and dec.top:
        root = _ref(next(iter(dec.top.values())))
    return decode_ref(R, coder, dec, root or 0)


@classmethod_("NSKeyedUnarchiver", "unarchiveObjectWithData:", "unarchiveTopLevelObjectWithData:error:",
              "unarchivedObjectOfClass:fromData:error:", "unarchivedObjectOfClasses:fromData:error:",
              "unarchivedArrayOfObjectsOfClass:fromData:error:", "unarchivedDictionaryWithKeysOfClass:"
              "objectsOfClass:fromData:error:")
def _ku_unarchive(R, cls, sel):
    reg = {"unarchiveObjectWithData:": 2, "unarchiveTopLevelObjectWithData:error:": 2}.get(sel, 3)
    if sel.startswith("unarchivedDictionaryWithKeysOfClass"):
        reg = 4
    data = R.x(reg)
    obj = unarchive(R, data_bytes(R, data)) if data else 0
    if not obj and sel.endswith("error:"):
        _set_error(R, R.x(reg + 1), "The data couldn't be read because it isn't in the correct format.", 4864)
    R.ret(obj)


@classmethod_("NSUnarchiver", "unarchiveObjectWithData:")
def _u_unarchive(R, cls, sel):
    R.ret(unarchive(R, data_bytes(R, R.x(2))) if R.x(2) else 0)


@classmethod_("NSKeyedUnarchiver", "unarchiveObjectWithFile:")
@classmethod_("NSUnarchiver", "unarchiveObjectWithFile:")
def _ku_from_file(R, cls, sel):
    try:
        with open(R.m.map_path(py_str(R, R.x(2))), "rb") as f:
            R.ret(unarchive(R, f.read()))
    except OSError:
        R.ret(0)


@classmethod_("NSKeyedUnarchiver", "setClass:forClassName:")
@method("NSKeyedUnarchiver", "setClass:forClassName:")
def _ku_set_class(R, obj, sel):
    """An archive's class has another name in this program: for every unarchiver, or for this one."""
    dec, name = _dec(R, obj), py_str(R, R.x(3))
    table = dec.classes if dec is not None else R.data_cells.setdefault("archive-classes", {})
    table[name] = R.x(2)


@classmethod_("NSKeyedUnarchiver", "classForClassName:")
@method("NSKeyedUnarchiver", "classForClassName:")
def _ku_class_for(R, obj, sel):
    dec, name = _dec(R, obj), py_str(R, R.x(2))
    R.ret((dec.classes if dec is not None else R.data_cells.get("archive-classes", {})).get(name, 0))


# instance side: a data decoder, or else the nib loader's coder
_NIB = dict(_HOST_METHODS.get(("NSKeyedUnarchiver", False), {}))


def _data_or_nib(sel: str):
    def deco(fn):
        nib_fn = _NIB.get(sel)

        def dispatch(R, obj, s):
            if _dec(R, obj) is not None:
                return fn(R, obj, s)
            if nib_fn is not None:
                return nib_fn(R, obj, s)
            R.ret(0)
        _HOST_METHODS.setdefault(("NSKeyedUnarchiver", False), {})[sel] = dispatch
        return fn
    return deco


@method("NSKeyedUnarchiver", "initForReadingWithData:", "initForReadingFromData:error:")
def _ku_init(R, obj, sel):
    archive = load_archive(data_bytes(R, R.x(2))) if R.x(2) else None
    if archive is None:
        if sel.endswith("error:"):
            _set_error(R, R.x(3), "The data couldn't be read because it isn't in the correct format.", 4864)
        return R.ret(0)
    R.state[obj] = Decoder(archive)
    R.ret(obj)


def _source(R: Runtime, coder: int) -> dict:
    dec = _dec(R, coder)
    return dec.current if dec.current is not None else dec.top


def _value(R: Runtime, coder: int, key_reg: int):
    return _source(R, coder).get(py_str(R, R.x(key_reg)) if R.x(key_reg) else "")


for _sel in ("decodeObjectForKey:", "decodeObjectOfClass:forKey:", "decodeObjectOfClasses:forKey:",
             "decodeTopLevelObjectForKey:error:", "decodeTopLevelObjectOfClass:forKey:error:",
             "decodeArrayOfObjectsOfClass:forKey:", "decodeDictionaryWithKeysOfClass:objectsOfClass:forKey:"):
    def _decode_object(R, obj, sel, _s=_sel):
        key_reg = {"decodeObjectForKey:": 2, "decodeTopLevelObjectForKey:error:": 2,
                   "decodeDictionaryWithKeysOfClass:objectsOfClass:forKey:": 4}.get(_s, 3)
        v = _value(R, obj, key_reg)
        idx = _ref(v)
        R.ret(decode_ref(R, obj, _dec(R, obj), idx) if idx is not None else 0)
    _data_or_nib(_sel)(_decode_object)


@_data_or_nib("decodeObject")
def _ku_decode_unkeyed(R, obj, sel):
    dec = _dec(R, obj)
    idx = _ref(_next_unkeyed(R, obj))
    R.ret(decode_ref(R, obj, dec, idx) if idx is not None else 0)


def _next_unkeyed(R: Runtime, coder: int):
    dec = _dec(R, coder)
    v = _source(R, coder).get("$" + str(dec.unkeyed))
    dec.unkeyed += 1
    return v


@_data_or_nib("decodeValueOfObjCType:at:size:")
@_data_or_nib("decodeValueOfObjCType:at:")
def _ku_decode_value_of_type(R, obj, sel):
    from .nib import parse_rect

    kind, at, dec = R.m.cstr(R.x(2)).decode("latin-1"), R.x(3), _dec(R, obj)
    v = _next_unkeyed(R, obj)
    if kind in _FORMATS:
        code = _FORMATS[kind]
        if code in "fd?":
            R.m.write(at, struct.pack("<" + code, v or 0))
        else:
            size = struct.calcsize(code)
            R.m.write(at, (int(v or 0) & (1 << 8 * size) - 1).to_bytes(size, "little"))
        return
    idx = _ref(v)
    found = decode_ref(R, obj, dec, idx) if idx is not None else 0
    if kind.startswith("@"):
        R.m.put_u64(at, found)
    elif _struct_name(kind) in _GEOMETRY:
        n = _GEOMETRY[_struct_name(kind)]
        R.m.write(at, struct.pack(f"<{n}d", *parse_rect(py_str(R, found) if found else "")[4 - n:]))
    elif found and kind in ("*", ":", "#"):
        text = py_str(R, found)
        if kind == "*":
            raw = text.encode("utf-8") + b"\0"
            p = R.m.libc.malloc_(len(raw))
            R.m.write(p, raw)
        else:
            p = R.sel(text) if kind == ":" else R.by_name[text].addr if text in R.by_name else 0
        R.m.put_u64(at, p)
    else:
        R.m.put_u64(at, 0)


@_data_or_nib("containsValueForKey:")
def _ku_contains(R, obj, sel):
    R.ret(1 if (py_str(R, R.x(2)) if R.x(2) else "") in _source(R, obj) else 0)


for _sel in ("decodeIntegerForKey:", "decodeIntForKey:", "decodeInt32ForKey:", "decodeInt64ForKey:",
             "decodeBoolForKey:"):
    def _decode_int(R, obj, sel):
        v = _value(R, obj, 2)
        if isinstance(v, (bool, int)):
            n = int(v)
        elif isinstance(v, float):
            n = int(v)
        else:
            n = 0
        R.ret((1 if n else 0) if sel == "decodeBoolForKey:" else n & 0xFFFFFFFFFFFFFFFF)
    _data_or_nib(_sel)(_decode_int)


for _sel in ("decodeDoubleForKey:", "decodeFloatForKey:"):
    def _decode_double(R, obj, sel):
        v = _value(R, obj, 2)
        R.result(sel, float(v) if isinstance(v, (int, float)) else 0.0)
    _data_or_nib(_sel)(_decode_double)


@_data_or_nib("decodeBytesForKey:returnedLength:")
def _ku_decode_bytes(R, obj, sel):
    v = _value(R, obj, 2)
    b = bytes(v) if isinstance(v, (bytes, bytearray)) else b""
    if R.x(3):
        R.m.put_u64(R.x(3), len(b))
    if not b:
        return R.ret(0)
    buf = R.m.libc.malloc_(len(b))
    R.m.write(buf, b)
    R.ret(buf)


for _sel in ("decodePointForKey:", "decodeSizeForKey:", "decodeRectForKey:"):
    def _decode_geometry(R, obj, sel):
        import re

        v = _value(R, obj, 2)
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", v)] if isinstance(v, str) else []
        nums += [0.0] * 4
        R.ret_d(*nums[:4 if sel == "decodeRectForKey:" else 2])
    _data_or_nib(_sel)(_decode_geometry)


@_data_or_nib("allowsKeyedCoding")
def _ku_keyed(R, obj, sel):
    R.ret(1)


@_data_or_nib("requiresSecureCoding")
def _ku_secure(R, obj, sel):
    R.ret(0)


@_data_or_nib("decodingFailurePolicy")
def _ku_policy(R, obj, sel):
    R.ret(1)


@_data_or_nib("finishDecoding")
def _ku_finish(R, obj, sel):
    pass


@_data_or_nib("setRequiresSecureCoding:")
def _ku_set_secure(R, obj, sel):
    pass


@_data_or_nib("setDecodingFailurePolicy:")
def _ku_set_policy(R, obj, sel):
    pass


@_data_or_nib("setDelegate:")
def _ku_set_delegate(R, obj, sel):
    pass


@_data_or_nib("error")
def _ku_error(R, obj, sel):
    R.ret(0)


@_data_or_nib("failWithError:")
def _ku_fail(R, obj, sel):
    _dec(R, obj).failed = True

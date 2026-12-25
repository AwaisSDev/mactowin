"""Reading compiled Interface Builder files: NIBArchive (what Xcode's ibtool writes for macOS and
iOS today) and the older NSKeyedArchiver property-list nibs.

Both decode to the same in-memory form: a list of ArchivedObject (class name and an ordered list of
(key, value) pairs), where a value is an int, float, bool, bytes, None, or ObjectRef(index).
"""

from __future__ import annotations

import plistlib
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ObjectRef:
    index: int


@dataclass
class ArchivedObject:
    class_name: str
    fallback_classes: List[str] = field(default_factory=list)
    values: List[Tuple[str, Any]] = field(default_factory=list)

    def get(self, key: str, default=None):
        for k, v in self.values:
            if k == key:
                return v
        return default

    def all(self, key: str) -> List[Any]:
        return [v for k, v in self.values if k == key]

    def keys(self) -> List[str]:
        return [k for k, _v in self.values]


class NibArchive:
    def __init__(self, objects: List[ArchivedObject], root: int = 0):
        self.objects = objects
        self.root = root

    def obj(self, ref) -> Optional[ArchivedObject]:
        if isinstance(ref, ObjectRef):
            return self.objects[ref.index]
        return None


def _varint(data: bytes, pos: int) -> Tuple[int, int]:
    """NIBArchive integers: 7 bits per byte, little-endian; the high bit marks the LAST byte."""
    result, shift = 0, 0
    while True:
        b = data[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if b & 0x80:
            return result, pos
        shift += 7


def parse_nibarchive(data: bytes) -> NibArchive:
    if not data.startswith(b"NIBArchive"):
        raise ValueError("not a NIBArchive")
    (_fmt, _coder, n_obj, off_obj, n_keys, off_keys, n_vals, off_vals, n_cls, off_cls) = \
        struct.unpack_from("<10I", data, 10)
    keys: List[str] = []
    pos = off_keys
    for _ in range(n_keys):
        ln, pos = _varint(data, pos)
        keys.append(data[pos:pos + ln].decode("utf-8", "replace"))
        pos += ln
    classes: List[Tuple[str, List[int]]] = []
    pos = off_cls
    for _ in range(n_cls):
        ln, pos = _varint(data, pos)
        extra, pos = _varint(data, pos)
        fallbacks = list(struct.unpack_from(f"<{extra}i", data, pos)) if extra else []
        pos += 4 * extra
        classes.append((data[pos:pos + ln].rstrip(b"\0").decode("utf-8", "replace"), fallbacks))
        pos += ln
    values: List[Tuple[str, Any]] = []
    pos = off_vals
    for _ in range(n_vals):
        k, pos = _varint(data, pos)
        t = data[pos]
        pos += 1
        if t == 0:
            v = struct.unpack_from("<b", data, pos)[0]
            pos += 1
        elif t == 1:
            v = struct.unpack_from("<h", data, pos)[0]
            pos += 2
        elif t == 2:
            v = struct.unpack_from("<i", data, pos)[0]
            pos += 4
        elif t == 3:
            v = struct.unpack_from("<q", data, pos)[0]
            pos += 8
        elif t == 4:      # (checked on real nibs: separators carry NSIsSeparator, collections
            v = False     #  NSInlinedValue, both type 5)
        elif t == 5:
            v = True
        elif t == 6:
            v = struct.unpack_from("<f", data, pos)[0]
            pos += 4
        elif t == 7:
            v = struct.unpack_from("<d", data, pos)[0]
            pos += 8
        elif t == 8:
            ln, pos = _varint(data, pos)
            v = bytes(data[pos:pos + ln])
            pos += ln
        elif t == 9:
            v = None
        elif t == 10:
            v = ObjectRef(struct.unpack_from("<I", data, pos)[0])
            pos += 4
        else:
            raise ValueError(f"unknown NIBArchive value type {t}")
        values.append((keys[k], v))
    objects: List[ArchivedObject] = []
    pos = off_obj
    for _ in range(n_obj):
        ci, pos = _varint(data, pos)
        vi, pos = _varint(data, pos)
        vc, pos = _varint(data, pos)
        name, fallbacks = classes[ci]
        objects.append(ArchivedObject(name, [classes[f][0] for f in fallbacks if 0 <= f < len(classes)],
                                      values[vi:vi + vc]))
    return NibArchive(objects, 0)


# ======================================================================= writing

def _put_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n == 0:
            out.append(b | 0x80)
            return bytes(out)
        out.append(b)


def write_nibarchive(objects: List[ArchivedObject]) -> bytes:
    """Encode objects (object 0 is the root) as a NIBArchive, the format ibtool writes."""
    keys: Dict[str, int] = {}
    classes: Dict[str, int] = {}
    obj_blob, val_blob = bytearray(), bytearray()
    n_vals = 0
    for o in objects:
        ci = classes.setdefault(o.class_name, len(classes))
        obj_blob += _put_varint(ci) + _put_varint(n_vals) + _put_varint(len(o.values))
        for k, v in o.values:
            val_blob += _put_varint(keys.setdefault(k, len(keys)))
            if isinstance(v, ObjectRef):
                val_blob += b"\x0a" + struct.pack("<I", v.index)
            elif v is None:
                val_blob += b"\x09"
            elif isinstance(v, bool):
                val_blob += b"\x05" if v else b"\x04"
            elif isinstance(v, int):
                if -128 <= v < 128:
                    val_blob += b"\x00" + struct.pack("<b", v)
                elif -32768 <= v < 32768:
                    val_blob += b"\x01" + struct.pack("<h", v)
                elif -2 ** 31 <= v < 2 ** 31:
                    val_blob += b"\x02" + struct.pack("<i", v)
                else:
                    val_blob += b"\x03" + struct.pack("<q", v)
            elif isinstance(v, float):
                val_blob += b"\x07" + struct.pack("<d", v)
            elif isinstance(v, (bytes, bytearray)):
                val_blob += b"\x08" + _put_varint(len(v)) + bytes(v)
            else:
                raise TypeError(f"cannot archive {type(v).__name__} under {k!r}")
            n_vals += 1
    key_blob = b"".join(_put_varint(len(k.encode())) + k.encode() for k in keys)
    cls_blob = b"".join(_put_varint(len(c) + 1) + _put_varint(0) + c.encode() + b"\0" for c in classes)
    header = 10 + 40
    off_obj = header
    off_keys = off_obj + len(obj_blob)
    off_vals = off_keys + len(key_blob)
    off_cls = off_vals + len(val_blob)
    return (b"NIBArchive" + struct.pack("<10I", 1, 9, len(objects), off_obj, len(keys), off_keys, n_vals, off_vals,
                                         len(classes), off_cls) + bytes(obj_blob) + key_blob + bytes(val_blob) + cls_blob)


class NibBuilder:
    """Builds a nib's object graph in Python (for tests and tools: no Interface Builder needed).

    Values: ObjectRef, int, float, bool, None and bytes are archived as they are; a str becomes an
    NSString object (as ibtool writes them); a list becomes an NSArray object.
    """

    def __init__(self):
        self.objects: List[ArchivedObject] = [ArchivedObject("NSObject")]   # the root, filled by finish()

    def add(self, class_name: str, **values) -> ObjectRef:
        ref = ObjectRef(len(self.objects))
        self.objects.append(ArchivedObject(class_name))
        self.set(ref, **values)
        return ref

    def set(self, ref: ObjectRef, **values) -> None:
        o = self.objects[ref.index]
        for k, v in values.items():
            o.values.append((k.replace("__", "."), self.value(v)))

    def value(self, v):
        if isinstance(v, str):
            return self.add("NSString", NS__bytes=v.encode())
        if isinstance(v, (list, tuple)):
            arr = self.add("NSArray", NSInlinedValue=True)
            for item in v:
                self.objects[arr.index].values.append(("UINibEncoderEmptyKey", self.value(item)))
            return arr
        if isinstance(v, dict):
            d = self.add("NSDictionary", NSInlinedValue=True)
            for k2, item in v.items():
                self.objects[d.index].values.append(("UINibEncoderEmptyKey", self.value(k2)))
                self.objects[d.index].values.append(("UINibEncoderEmptyKey", self.value(item)))
            return d
        return v

    def finish(self, owner: ObjectRef, top_level: List[ObjectRef], connections: List[ObjectRef] = (),
               visible_windows: List[ObjectRef] = ()) -> bytes:
        """NSIBObjectData: owner is the File's Owner placeholder; top_level its children."""
        everything = [ObjectRef(i) for i in range(1, len(self.objects))]
        parents = {r: owner for r in top_level}
        keys = [r for r in everything if r in parents]
        od = self.add("NSIBObjectData", NSRoot=owner, NSVisibleWindows=list(visible_windows),
                      NSConnections=list(connections), NSObjectsKeys=keys, NSObjectsValues=[parents[k] for k in keys])
        self.objects[0].values = [("IB.objectdata", od), ("IB.systemFontUpdateVersion", 1)]
        return write_nibarchive(self.objects)


def parse_keyed_archive(data: bytes) -> NibArchive:
    """An NSKeyedArchiver property list (older nibs) in the same form as NIBArchive."""
    plist = plistlib.loads(data)
    raw = plist["$objects"]
    objects: List[ArchivedObject] = []
    index_of: Dict[int, int] = {}

    def convert(v):
        if isinstance(v, plistlib.UID):
            return ObjectRef(v.data) if v.data else None        # object 0 is "$null": nil
        if isinstance(v, str):
            return v.encode("utf-8")
        return v

    for i, o in enumerate(raw):
        if isinstance(o, dict) and "$class" in o:
            cls = raw[o["$class"].data]
            name = cls.get("$classname", "NSObject")
            vals: List[Tuple[str, Any]] = []
            for k, v in o.items():
                if k == "$class":
                    continue
                if k in ("NS.objects", "NS.keys") and isinstance(v, list):
                    for item in v:
                        vals.append(("UINibEncoderEmptyKey" if k == "NS.objects" else "NS.key", convert(item)))
                else:
                    vals.append((k, convert(v)))
            objects.append(ArchivedObject(name, list(cls.get("$classes", [])[1:]), vals))
        elif isinstance(o, str):
            objects.append(ArchivedObject("NSString", [], [("NS.bytes", o.encode("utf-8"))]))
        else:
            objects.append(ArchivedObject("$value", [], [("value", convert(o))]))
        index_of[i] = i
    top = plist.get("$top", {})
    root = top.get("IB.objectdata") or top.get("root")
    holder = ArchivedObject("NSObject", [], [("IB.objectdata", ObjectRef(root.data))] if root is not None else [])
    objects.append(holder)
    return NibArchive(objects, len(objects) - 1)


def load_nib_file(path: Path) -> NibArchive:
    """A .nib file, or a .nib directory (keyedobjects-<macOS version>.nib / keyedobjects.nib)."""
    path = Path(path)
    if path.is_dir():
        candidates = sorted(path.glob("keyedobjects*.nib"), key=lambda p: p.name)
        newest = [p for p in candidates if p.name != "keyedobjects.nib"]
        path = (newest[-1] if newest else candidates[0]) if candidates else path / "keyedobjects.nib"
    return parse_nib(path.read_bytes())


def parse_nib(data: bytes) -> NibArchive:
    """The contents of a nib file."""
    if data.startswith(b"NIBArchive"):
        return parse_nibarchive(data)
    return parse_keyed_archive(data)

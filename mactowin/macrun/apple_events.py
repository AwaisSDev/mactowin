"""Apple event descriptors: typed values, lists and records, and events made of them, both as
NSAppleEventDescriptor and as Carbon's AEDesc (four letters of type and a pointer). Events can be made and
taken apart; there is no Mac program to send them to."""

from __future__ import annotations

import struct
from typing import Dict, List, Optional, Tuple

from .foundation import new_string, py_str
from .libsystem import libc
from .objc import Runtime, classmethod_, host_class, method

host_class("NSAppleEventDescriptor", "NSObject")
NO_ERR, COERCION, NOT_FOUND, NO_TARGET, ILLEGAL = 0, -1700, -1701, -600, -1706
EPOCH = 2082844800


def code(text: str) -> int:
    return int.from_bytes(text.encode("mac_roman"), "big")


NULL, LIST, RECORD, EVENT = code("null"), code("list"), code("reco"), code("aevt")
UTF8, UTF16, UNICODE, TEXT = code("utf8"), code("utf6"), code("utxt"), code("TEXT")
SINT32, SINT16, SINT64, UINT32, DOUBLE, FLOAT = (code(c) for c in ("long", "shor", "comp", "magn", "doub", "sing"))
BOOL, TRUE, FALSE, TYPE, ENUM, DATE, URL, BUNDLE, PID = (code(c) for c in (
    "bool", "true", "fals", "type", "enum", "ldt ", "furl", "bund", "kpid"))
WILD = code("****")


class Desc:
    def __init__(self, kind: int = NULL, data: bytes = b""):
        self.kind, self.data = kind, data
        self.items: List["Desc"] = []                     # of a list
        self.keys: Dict[int, "Desc"] = {}                 # of a record: its fields; of an event: its parameters
        self.attributes: Dict[int, "Desc"] = {}
        self.event: Tuple[int, int] = (0, 0)              # class, number

    def copy(self) -> "Desc":
        d = Desc(self.kind, self.data)
        d.items, d.event = [i.copy() for i in self.items], self.event
        d.keys = {k: v.copy() for k, v in self.keys.items()}
        d.attributes = {k: v.copy() for k, v in self.attributes.items()}
        return d

    # ---------------------------------------------------------------- as values
    def text(self) -> Optional[str]:
        if self.kind in (UTF8, URL):
            return self.data.decode("utf-8", "replace")
        if self.kind in (UNICODE, UTF16):
            big = self.data[:2] == b"\xfe\xff"
            return self.data.decode("utf-16-be" if big else "utf-16-le", "replace").lstrip("\ufeff")
        if self.kind == TEXT:
            return self.data.decode("mac_roman")
        if self.kind in (TYPE, ENUM) and len(self.data) == 4:
            return self.data[::-1].decode("mac_roman")
        n = self.number()
        if n is None:
            return None
        return f"{n:g}" if isinstance(n, float) else str(n)

    def number(self):
        formats = {SINT32: "<i", SINT16: "<h", SINT64: "<q", UINT32: "<I", DOUBLE: "<d", FLOAT: "<f", PID: "<i"}
        if self.kind in formats and len(self.data) >= struct.calcsize(formats[self.kind]):
            return struct.unpack(formats[self.kind], self.data[:struct.calcsize(formats[self.kind])])[0]
        if self.kind in (BOOL, TRUE, FALSE):
            return int(self.kind == TRUE or self.kind == BOOL and self.data[:1] not in (b"", b"\0"))
        if self.kind in (UTF8, UNICODE, UTF16, TEXT):
            try:
                t = self.text().strip()
                return float(t) if "." in t else int(t)
            except ValueError:
                return None
        return None

    def coerced(self, kind: int) -> Optional["Desc"]:
        if kind in (self.kind, WILD):
            return self.copy()
        if kind == LIST:
            d = Desc(LIST)
            d.items = [self.copy()]
            return d
        if self.kind == LIST and len(self.items) == 1:
            return self.items[0].coerced(kind)
        if kind in (UTF8, UNICODE, UTF16, TEXT):
            t = self.text()
            return None if t is None else text_desc(t, kind)
        n = self.number()
        if n is None:
            return None
        formats = {SINT32: "<i", SINT16: "<h", SINT64: "<q", UINT32: "<I", DOUBLE: "<d", FLOAT: "<f"}
        if kind in formats:
            try:
                return Desc(kind, struct.pack(formats[kind], float(n) if kind in (DOUBLE, FLOAT) else int(n)))
            except struct.error:
                return None
        return Desc(BOOL, bytes([int(bool(n))])) if kind == BOOL else None


def text_desc(t: str, kind: int = UNICODE) -> Desc:
    return Desc(kind, t.encode({UTF8: "utf-8", TEXT: "mac_roman"}.get(kind, "utf-16-le"), "replace"))


def desc(R: Runtime, obj: int) -> Desc:
    d = R.state.get(("desc", obj)) if obj else None
    if d is None:
        d = Desc()
        if obj:
            R.state[("desc", obj)] = d
    return d


def new_desc(R: Runtime, d: Optional[Desc]) -> int:
    if d is None:
        return 0
    obj = R.alloc(R.host("NSAppleEventDescriptor"))
    R.state[("desc", obj)] = d
    return obj


# ======================================================================= NSAppleEventDescriptor

@classmethod_("NSAppleEventDescriptor", "nullDescriptor", "listDescriptor", "recordDescriptor", "currentProcessDescriptor")
def _plain(R, cls, sel):
    R.ret(new_desc(R, Desc({"listDescriptor": LIST, "recordDescriptor": RECORD}.get(sel, NULL)) if sel[0] != "c" else
                   Desc(PID, struct.pack("<i", 0))))


@method("NSAppleEventDescriptor", "init", "initListDescriptor", "initRecordDescriptor")
def _init(R, obj, sel):
    desc(R, obj).kind = {"initListDescriptor": LIST, "initRecordDescriptor": RECORD}.get(sel, NULL)
    R.ret(obj)


@classmethod_("NSAppleEventDescriptor", "descriptorWithString:", "descriptorWithInt32:", "descriptorWithBoolean:",
              "descriptorWithEnumCode:", "descriptorWithTypeCode:", "descriptorWithProcessIdentifier:",
              "descriptorWithBundleIdentifier:")
def _with_value(R, cls, sel):
    x = R.x(2)
    if sel in ("descriptorWithString:", "descriptorWithBundleIdentifier:"):
        d = text_desc(py_str(R, x), UTF8 if "Bundle" in sel else UNICODE) if x else None
        if d is not None and "Bundle" in sel:
            d.kind = BUNDLE
    elif sel == "descriptorWithBoolean:":
        d = Desc(TRUE if x & 0xFF else FALSE, bytes([int(bool(x & 0xFF))]))
    else:
        d = Desc({"descriptorWithEnumCode:": ENUM, "descriptorWithTypeCode:": TYPE,
                  "descriptorWithProcessIdentifier:": PID}.get(sel, SINT32), struct.pack("<I", x & 0xFFFFFFFF))
    R.ret(new_desc(R, d))


@classmethod_("NSAppleEventDescriptor", "descriptorWithDouble:")
def _with_double(R, cls, sel):
    R.ret(new_desc(R, Desc(DOUBLE, struct.pack("<d", R.d(0)))))


@classmethod_("NSAppleEventDescriptor", "descriptorWithDate:", "descriptorWithFileURL:", "descriptorWithApplicationURL:")
def _with_object(R, cls, sel):
    from .foundation_extras import url_text

    if sel == "descriptorWithDate:":
        t = R.send(R.x(2), "timeIntervalSince1970", float_result=True)
        return R.ret(new_desc(R, Desc(DATE, struct.pack("<q", int(t) + EPOCH))))
    R.ret(new_desc(R, Desc(URL, url_text(R, R.x(2)).encode()) if R.x(2) else None))


@classmethod_("NSAppleEventDescriptor", "descriptorWithDescriptorType:bytes:length:", "descriptorWithDescriptorType:data:")
def _with_type(R, cls, sel):
    R.ret(new_desc(R, _typed(R, sel)))


@method("NSAppleEventDescriptor", "initWithDescriptorType:bytes:length:", "initWithDescriptorType:data:")
def _init_type(R, obj, sel):
    R.state[("desc", obj)] = _typed(R, sel)
    R.ret(obj)


def _typed(R: Runtime, sel: str) -> Desc:
    from .foundation_extras import data_bytes

    raw = data_bytes(R, R.x(3)) if sel.endswith("data:") and R.x(3) else bytes(R.m.read(R.x(3), R.x(4))) if \
        not sel.endswith("data:") and R.x(3) and R.x(4) else b""
    return Desc(R.x(2) & 0xFFFFFFFF, raw)


@classmethod_("NSAppleEventDescriptor", "appleEventWithEventClass:eventID:targetDescriptor:returnID:transactionID:")
def _event(R, cls, sel):
    d = Desc(EVENT)
    d.event = (R.x(2) & 0xFFFFFFFF, R.x(3) & 0xFFFFFFFF)
    if R.x(4):
        d.attributes[code("addr")] = desc(R, R.x(4)).copy()
    R.ret(new_desc(R, d))


@method("NSAppleEventDescriptor", "initWithEventClass:eventID:targetDescriptor:returnID:transactionID:")
def _init_event(R, obj, sel):
    d = R.state[("desc", obj)] = Desc(EVENT)
    d.event = (R.x(2) & 0xFFFFFFFF, R.x(3) & 0xFFFFFFFF)
    if R.x(4):
        d.attributes[code("addr")] = desc(R, R.x(4)).copy()
    R.ret(obj)


@method("NSAppleEventDescriptor", "copy", "copyWithZone:")
def _copy(R, obj, sel):
    R.ret(new_desc(R, desc(R, obj).copy()))


@method("NSAppleEventDescriptor", "descriptorType", "eventClass", "eventID", "numberOfItems", "returnID", "transactionID",
        "isRecordDescriptor")
def _facts(R, obj, sel):
    d = desc(R, obj)
    R.ret(int({"descriptorType": d.kind, "eventClass": d.event[0], "eventID": d.event[1],
               "numberOfItems": len(d.items) if d.kind == LIST else len(d.keys),
               "isRecordDescriptor": d.kind == RECORD}.get(sel, 0)))


@method("NSAppleEventDescriptor", "stringValue", "data")
def _text(R, obj, sel):
    from .foundation_extras import new_data

    d = desc(R, obj)
    if sel == "data":
        return R.ret(new_data(R, d.data))
    t = d.text()
    R.ret(new_string(R, t) if t is not None else 0)


@method("NSAppleEventDescriptor", "int32Value", "booleanValue", "enumCodeValue", "typeCodeValue")
def _int(R, obj, sel):
    d = desc(R, obj)
    if sel in ("enumCodeValue", "typeCodeValue"):
        return R.ret(struct.unpack("<I", d.data[:4])[0] if len(d.data) >= 4 else 0)
    n = d.number()
    R.ret(int(bool(n)) if sel == "booleanValue" else int(n or 0) & 0xFFFFFFFF)


@method("NSAppleEventDescriptor", "doubleValue")
def _double(R, obj, sel):
    R.ret_d(float(desc(R, obj).number() or 0.0))


@method("NSAppleEventDescriptor", "dateValue", "fileURLValue")
def _objects(R, obj, sel):
    from .foundation_extras import new_url
    from .foundation_time import new_date

    d = desc(R, obj)
    if sel == "dateValue":
        return R.ret(new_date(R, float(struct.unpack("<q", d.data[:8])[0] - EPOCH)) if d.kind == DATE and len(d.data) >= 8 else 0)
    R.ret(new_url(R, d.data.decode("utf-8", "replace")) if d.kind == URL else 0)


@method("NSAppleEventDescriptor", "descriptorForKeyword:", "paramDescriptorForKeyword:", "attributeDescriptorForKeyword:")
def _for_key(R, obj, sel):
    d, key = desc(R, obj), R.x(2) & 0xFFFFFFFF
    held = d.attributes if sel.startswith("attribute") else d.keys
    R.ret(new_desc(R, held.get(key)))


@method("NSAppleEventDescriptor", "setDescriptor:forKeyword:", "setParamDescriptor:forKeyword:",
        "setAttributeDescriptor:forKeyword:")
def _set_key(R, obj, sel):
    d, key = desc(R, obj), R.x(3) & 0xFFFFFFFF
    held = d.attributes if sel.startswith("setAttribute") else d.keys
    held[key] = desc(R, R.x(2))


@method("NSAppleEventDescriptor", "removeDescriptorWithKeyword:", "removeParamDescriptorWithKeyword:")
def _remove_key(R, obj, sel):
    desc(R, obj).keys.pop(R.x(2) & 0xFFFFFFFF, None)


@method("NSAppleEventDescriptor", "descriptorAtIndex:", "keywordForDescriptorAtIndex:")
def _at(R, obj, sel):
    d, i = desc(R, obj), R.x(2) - 1                       # (they count from 1)
    keys = list(d.keys)
    if sel.startswith("keyword"):
        return R.ret(keys[i] if 0 <= i < len(keys) else 0)
    held = d.items if d.kind == LIST else [d.keys[k] for k in keys]
    R.ret(new_desc(R, held[i]) if 0 <= i < len(held) else 0)


@method("NSAppleEventDescriptor", "insertDescriptor:atIndex:", "removeDescriptorAtIndex:")
def _edit(R, obj, sel):
    items = desc(R, obj).items
    if sel.startswith("remove"):
        if 0 < R.x(2) <= len(items):
            del items[R.x(2) - 1]
        return
    new, i = desc(R, R.x(2)), R.x(3)
    if 0 < i <= len(items):
        items[i - 1] = new
    else:
        items.append(new)


@method("NSAppleEventDescriptor", "coerceToDescriptorType:")
def _coerce(R, obj, sel):
    R.ret(new_desc(R, desc(R, obj).coerced(R.x(2) & 0xFFFFFFFF)))


@method("NSAppleEventDescriptor", "sendEventWithOptions:timeout:error:")
def _send(R, obj, sel):
    from .foundation import fill_error

    if R.x(3):
        fill_error(R, R.x(3), "NSOSStatusErrorDomain", NO_TARGET, "Application isn’t running.")
    R.ret(0)


# ======================================================================= AEDesc: {type, data}

def _known(R: Runtime) -> Dict[int, Desc]:
    return R.data_cells.setdefault("ae-descs", {})


def _write(L, at: int, d: Optional[Desc]) -> None:
    """Fill the program's AEDesc: the pointer in it only names ours."""
    if not at:
        return
    if d is None or d.kind == NULL:
        return L.m.write(at, struct.pack("<IIQ", NULL, 0, 0))
    cell = L.m.libc.malloc_(16)
    _known(L.m.objc)[cell] = d
    L.m.write(at, struct.pack("<IIQ", d.kind, 0, cell))


def _read(L, at: int) -> Desc:
    if not at:
        return Desc()
    kind, _pad, cell = struct.unpack("<IIQ", L.m.read(at, 16))
    return _known(L.m.objc).get(cell) or Desc(kind)


def _err(L, value: int) -> None:
    L.ret(value & 0xFFFFFFFF)


@method("NSAppleEventDescriptor", "aeDesc")
def _ae_desc(R, obj, sel):
    key = ("ae-desc", obj)
    if key not in R.state:
        R.state[key] = R.m.alloc_data(16)
    _write(R.m.libc, R.state[key], desc(R, obj))
    R.ret(R.state[key])


@method("NSAppleEventDescriptor", "initWithAEDescNoCopy:")
def _init_ae(R, obj, sel):
    R.state[("desc", obj)] = _read(R.m.libc, R.x(2))
    R.ret(obj)


@libc("AEInitializeDesc", "AEDisposeDesc")
def _dispose(L):
    at = L.arg(0)
    if L.stub_kind == "AEDisposeDesc" and at:
        cell = L.m.u64(at + 8)
        if _known(L.m.objc).pop(cell, None) is not None:
            L.m.libc.free_(cell)
    _write(L, at, None)
    _err(L, NO_ERR)


def _bytes(L, p: int, n: int) -> bytes:
    return bytes(L.m.read(p, n)) if p and n else b""


@libc("AECreateDesc")
def _create(L):
    _write(L, L.arg(3), Desc(L.arg(0) & 0xFFFFFFFF, _bytes(L, L.arg(1), L.arg(2))))
    _err(L, NO_ERR)


@libc("AEDuplicateDesc")
def _duplicate(L):
    _write(L, L.arg(1), _read(L, L.arg(0)).copy())
    _err(L, NO_ERR)


@libc("AEGetDescDataSize")
def _data_size(L):
    L.ret(len(_read(L, L.arg(0)).data))


@libc("AEGetDescData")
def _data(L):
    raw = _read(L, L.arg(0)).data[:L.arg(2)]
    if raw:
        L.m.write(L.arg(1), raw)
    _err(L, NO_ERR)


@libc("AECoerceDesc")
def _coerce_c(L):
    d = _read(L, L.arg(0)).coerced(L.arg(1) & 0xFFFFFFFF)
    _write(L, L.arg(2), d)
    _err(L, NO_ERR if d is not None else COERCION)


@libc("AECreateList")
def _create_list(L):
    # (factoring, its size, isRecord, *list)
    _write(L, L.arg(3), Desc(RECORD if L.arg(2) & 0xFF else LIST))
    _err(L, NO_ERR)


@libc("AECreateAppleEvent")
def _create_event(L):
    # (class, id, *target, returnID, transactionID, *event)
    d = Desc(EVENT)
    d.event = (L.arg(0) & 0xFFFFFFFF, L.arg(1) & 0xFFFFFFFF)
    d.attributes = {code("addr"): _read(L, L.arg(2)).copy(), code("evcl"): Desc(TYPE, struct.pack("<I", d.event[0])),
                    code("evid"): Desc(TYPE, struct.pack("<I", d.event[1]))}
    _write(L, L.arg(5), d)
    _err(L, NO_ERR)


@libc("AECountItems")
def _count(L):
    d = _read(L, L.arg(0))
    L.m.write(L.arg(1), struct.pack("<q", len(d.items) if d.kind == LIST else len(d.keys)))
    _err(L, NO_ERR)


@libc("AEPutDesc", "AEPutPtr")
def _put(L):
    # (list, index, *desc) or (list, index, type, data, size)
    d, i = _read(L, L.arg(0)), L.iarg(1)
    new = _read(L, L.arg(2)).copy() if L.stub_kind == "AEPutDesc" else Desc(L.arg(2) & 0xFFFFFFFF, _bytes(L, L.arg(3), L.arg(4)))
    if 0 < i <= len(d.items):
        d.items[i - 1] = new
    else:
        d.items.append(new)
    _err(L, NO_ERR)


@libc("AEPutParamDesc", "AEPutParamPtr", "AEPutAttributeDesc", "AEPutAttributePtr", "AEPutKeyDesc", "AEPutKeyPtr")
def _put_key(L):
    # (event, keyword, *desc) or (event, keyword, type, data, size)
    d, key = _read(L, L.arg(0)), L.arg(1) & 0xFFFFFFFF
    new = _read(L, L.arg(2)).copy() if L.stub_kind.endswith("Desc") else Desc(L.arg(2) & 0xFFFFFFFF, _bytes(L, L.arg(3), L.arg(4)))
    (d.attributes if "Attribute" in L.stub_kind else d.keys)[key] = new
    _err(L, NO_ERR)


def _give(L, d: Optional[Desc], wanted: int, out: int) -> None:
    got = d.coerced(wanted) if d is not None else None
    if got is not None:
        _write(L, out, got)
    _err(L, NO_ERR if got is not None else NOT_FOUND if d is None else COERCION)


def _give_bytes(L, d: Optional[Desc], wanted: int, kind_at: int, p: int, room: int, size_at: int) -> None:
    got = d.coerced(wanted) if d is not None else None
    if got is None:
        return _err(L, NOT_FOUND if d is None else COERCION)
    if kind_at:
        L.m.write(kind_at, struct.pack("<I", got.kind))
    if p and room and got.data:
        L.m.write(p, got.data[:room])
    if size_at:
        L.m.write(size_at, struct.pack("<q", len(got.data)))
    _err(L, NO_ERR)


@libc("AEGetParamDesc", "AEGetAttributeDesc", "AEGetKeyDesc")
def _get_key(L):
    # (event, keyword, wanted type, *desc)
    d = _read(L, L.arg(0))
    held = d.attributes if "Attribute" in L.stub_kind else d.keys
    _give(L, held.get(L.arg(1) & 0xFFFFFFFF), L.arg(2) & 0xFFFFFFFF, L.arg(3))


@libc("AEGetParamPtr", "AEGetAttributePtr", "AEGetKeyPtr")
def _get_key_ptr(L):
    # (event, keyword, wanted type, *type, data, room, *size)
    d = _read(L, L.arg(0))
    held = d.attributes if "Attribute" in L.stub_kind else d.keys
    _give_bytes(L, held.get(L.arg(1) & 0xFFFFFFFF), L.arg(2) & 0xFFFFFFFF, L.arg(3), L.arg(4), L.arg(5), L.arg(6))


@libc("AEGetNthDesc")
def _nth(L):
    # (list, index, wanted type, *keyword, *desc)
    d, i = _read(L, L.arg(0)), L.iarg(1) - 1
    keys = list(d.keys)
    held = d.items if d.kind == LIST else [d.keys[k] for k in keys]
    if L.arg(3) and d.kind != LIST and 0 <= i < len(keys):
        L.m.write(L.arg(3), struct.pack("<I", keys[i]))
    _give(L, held[i] if 0 <= i < len(held) else None, L.arg(2) & 0xFFFFFFFF, L.arg(4))


@libc("AEGetNthPtr")
def _nth_ptr(L):
    # (list, index, wanted type, *keyword, *type, data, room, *size)
    d, i = _read(L, L.arg(0)), L.iarg(1) - 1
    held = d.items if d.kind == LIST else list(d.keys.values())
    _give_bytes(L, held[i] if 0 <= i < len(held) else None, L.arg(2) & 0xFFFFFFFF, L.arg(4), L.arg(5), L.arg(6), L.arg(7))


# ======================================================================= Wi-Fi (CoreWLAN): no interface

for _name in ("CWInterface", "CWWiFiClient", "CWNetwork", "CWConfiguration"):
    host_class(_name, "NSObject")


@classmethod_("CWInterface", "interface", "interfaceWithName:", "interfaceNames")
def _no_wifi(R, cls, sel):
    from .foundation import new_array

    R.ret(new_array(R, []) if sel == "interfaceNames" else 0)


@classmethod_("CWWiFiClient", "sharedWiFiClient", "interfaceNames")
def _wifi_client(R, cls, sel):
    from .foundation import new_array

    R.ret(new_array(R, []) if sel == "interfaceNames" else
          R.data_cells.get("wifi") or R.data_cells.setdefault("wifi", R.alloc(R.by_addr[cls])))


@method("CWWiFiClient", "interface", "interfaceWithName:", "interfaces", "setDelegate:", "delegate",
        "startMonitoringEventWithType:error:", "stopMonitoringEventWithType:error:", "stopMonitoringAllEventsAndReturnError:")
def _client(R, obj, sel):
    R.ret(0)

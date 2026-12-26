"""Smaller Foundation classes real apps use: NSUUID, NSURLComponents, NSIndexPath, NSProgress,
NSPointerArray, NSNotificationQueue, NSURLProtocol's registry, distributed objects and XPC (nobody is at
the other end), Apple events' descriptors, and what NSObject, NSThread, NSMutableString, NSValue, NSBundle
and NSFileManager lacked."""

from __future__ import annotations

import os
import re
import shutil
import struct
import time
import urllib.parse
import uuid

from .foundation import fill_error, from_python, new_array, new_enumerator, new_number, new_string, py_str
from .foundation_collections import _cls_new, _items, _new, _raise, new_dictionary, signed
from .foundation_extras import _guest, _set_error, bundle_root, data_bytes, file_url, new_data, new_url, url_path, url_text
from .libsystem import libc
from .objc import Runtime, call_block, host_class, implementation

for _n, _s in (("NSUUID", "NSObject"), ("NSURLComponents", "NSObject"), ("NSURLQueryItem", "NSObject"),
               ("NSIndexPath", "NSObject"), ("NSProgress", "NSObject"), ("NSPointerArray", "NSObject"),
               ("NSNotificationQueue", "NSObject"), ("NSURLProtocol", "NSObject"), ("NSConnection", "NSObject"),
               ("NSDataDetector", "NSRegularExpression"), ("NSXPCConnection", "NSObject"), ("NSXPCInterface", "NSObject"),
               ("_NSNobody", None), ("NSAppleEventDescriptor", "NSObject"), ("NSAppleScript", "NSObject"),
               ("NSScriptExecutionContext", "NSObject"), ("NSScriptSuiteRegistry", "NSObject"),
               ("NSScriptCommand", "NSObject"), ("NSNetService", "NSObject"), ("NSNetServiceBrowser", "NSObject"),
               ("NSURLCredential", "NSObject"), ("NSURLProtectionSpace", "NSObject"),
               ("NSDateIntervalFormatter", "NSFormatter")):
    host_class(_n, _s)


def _str(R: Runtime, obj: int) -> str:
    return py_str(R, obj) if obj else ""


def _ostr(R: Runtime, v) -> int:
    return new_string(R, v) if v is not None else 0


# ======================================================================= NSObject

@_new("NSObject", "className")
@_cls_new("NSObject", "className")
def _class_name(R, obj, sel):
    c = R.by_addr.get(obj) or R.class_of(obj)
    R.ret(new_string(R, c.public))


@_new("NSObject", "methodForSelector:")
def _method_for(R, obj, sel):
    R.ret(implementation(R, R.class_of(obj), R.sel_name(R.x(2))))


@_cls_new("NSObject", "methodForSelector:")
def _cls_method_for(R, cls, sel):
    R.ret(implementation(R, R.class_of(cls), R.sel_name(R.x(2))))


@_cls_new("NSObject", "instanceMethodForSelector:")
def _instance_method_for(R, cls, sel):
    R.ret(implementation(R, R.by_addr[cls], R.sel_name(R.x(2))))


@_cls_new("NSObject", "setVersion:")
def _set_version(R, cls, sel):
    R.state[("class-version", cls)] = signed(R.x(2))


@_cls_new("NSObject", "version")
def _version(R, cls, sel):
    R.ret(R.state.get(("class-version", cls), 0) & 0xFFFFFFFFFFFFFFFF)


@_new("NSObject", "retainCount")
def _retain_count(R, obj, sel):
    R.ret(1)                                         # objects are not counted here


@_new("NSObject", "classForCoder", "classForArchiver", "classForKeyedArchiver")
def _class_for_coder(R, obj, sel):
    R.ret(R.class_of(obj).addr)


@_new("NSObject", "zone")
def _zone(R, obj, sel):
    R.ret(0)


@_new("NSObject", "willChangeValueForKey:withSetMutation:usingObjects:")
def _will_change_set(R, obj, sel):
    R.send(obj, "willChangeValueForKey:", R.x(2))


@_new("NSObject", "didChangeValueForKey:withSetMutation:usingObjects:")
def _did_change_set(R, obj, sel):
    R.send(obj, "didChangeValueForKey:", R.x(2))


# ======================================================================= NSUUID

def new_uuid(R: Runtime, u: uuid.UUID, obj: int = 0) -> int:
    obj = obj or R.alloc(R.host("NSUUID"))
    R.state[obj] = u
    return obj


def _uuid(R: Runtime, obj: int) -> uuid.UUID:
    st = R.state.get(obj)
    return st if isinstance(st, uuid.UUID) else uuid.UUID(int=0)


@_cls_new("NSUUID", "UUID")
def _uuid_new(R, cls, sel):
    R.ret(new_uuid(R, uuid.uuid4()))


@_new("NSUUID", "init")
def _uuid_init(R, obj, sel):
    R.ret(new_uuid(R, uuid.uuid4(), obj))


@_new("NSUUID", "initWithUUIDString:")
def _uuid_from_string(R, obj, sel):
    text = _str(R, R.x(2))
    if not re.fullmatch(r"[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}", text):
        return R.ret(0)
    R.ret(new_uuid(R, uuid.UUID(text), obj))


@_new("NSUUID", "initWithUUIDBytes:")
def _uuid_from_bytes(R, obj, sel):
    R.ret(new_uuid(R, uuid.UUID(bytes=R.m.read(R.x(2), 16)), obj))


@_new("NSUUID", "getUUIDBytes:")
def _uuid_bytes(R, obj, sel):
    R.m.write(R.x(2), _uuid(R, obj).bytes)


@_new("NSUUID", "UUIDString", "description")
def _uuid_string(R, obj, sel):
    R.ret(new_string(R, str(_uuid(R, obj)).upper()))


@_new("NSUUID", "isEqual:")
def _uuid_equal(R, obj, sel):
    R.ret(1 if R.x(2) and R.is_kind(R.x(2), "NSUUID") and _uuid(R, obj) == _uuid(R, R.x(2)) else 0)


@_new("NSUUID", "hash")
def _uuid_hash(R, obj, sel):
    R.ret(_uuid(R, obj).int >> 64)


@_new("NSUUID", "compare:")
def _uuid_compare(R, obj, sel):
    a, b = _uuid(R, obj).bytes, _uuid(R, R.x(2)).bytes
    R.ret(((a > b) - (a < b)) & 0xFFFFFFFFFFFFFFFF)


# ======================================================================= NSURLComponents

_SAFE = {"path": "/:@!$&'()*+,;=~-._", "query": "/?:@!$&'()*+,;=~-._", "fragment": "/?:@!$&'()*+,;=~-._",
         "user": "!$&'()*+,;=~-._", "password": "!$&'()*+,;=~-._", "host": "!$&'()*+,;=~-._[]:"}


class Components:
    """A URL's parts, percent-encoded as they stand in the text (None: not there)."""

    def __init__(self, text: str = ""):
        self.scheme = self.user = self.password = self.host = self.query = self.fragment = None
        self.port, self.path = None, ""
        m = re.fullmatch(r"(?:([A-Za-z][A-Za-z0-9+.-]*):)?(?://([^/?#]*))?([^?#]*)(?:\?([^#]*))?(?:#(.*))?", text, re.S)
        if not m or re.search(r"[\s<>\"{}|\\^`]", text):
            raise ValueError(text)
        self.scheme, authority, self.path, self.query, self.fragment = m.groups()
        if authority is not None:
            who, at, place = authority.rpartition("@")
            if at:
                self.user, colon, pw = who.partition(":")
                self.password = pw if colon else None
            h = re.fullmatch(r"(\[[^\]]*\]|[^:]*)(?::(\d*))?", place)
            if not h:
                raise ValueError(text)
            self.host = h.group(1)
            self.port = int(h.group(2)) if h.group(2) else None

    def text(self) -> str:
        out = f"{self.scheme}:" if self.scheme is not None else ""
        if self.host is not None or self.user is not None or self.port is not None:
            out += "//"
            if self.user is not None:
                out += self.user + (f":{self.password}" if self.password is not None else "") + "@"
            out += (self.host or "") + (f":{self.port}" if self.port is not None else "")
        out += self.path or ""
        if self.query is not None:
            out += "?" + self.query
        return out + ("#" + self.fragment if self.fragment is not None else "")


def _comps(R: Runtime, obj: int) -> Components:
    st = R.state.get(obj)
    if not isinstance(st, Components):
        st = R.state[obj] = Components()
    return st


@_new("NSURLComponents", "init")
def _uc_init(R, obj, sel):
    _comps(R, obj)
    R.ret(obj)


@_new("NSURLComponents", "initWithString:", "initWithURL:resolvingAgainstBaseURL:", "initWithString:encodingInvalidCharacters:")
def _uc_init_string(R, obj, sel):
    text = url_text(R, R.x(2)) if "URL" in sel else _str(R, R.x(2))
    if sel.endswith("Characters:") and R.x(3) & 0xFF:
        text = urllib.parse.quote(text, safe="%/?#:@!$&'()*+,;=~-._[]")
    try:
        R.state[obj] = Components(text)
    except ValueError:
        return R.ret(0)
    R.ret(obj)


@_cls_new("NSURLComponents", "componentsWithString:", "componentsWithURL:resolvingAgainstBaseURL:",
          "componentsWithString:encodingInvalidCharacters:")
def _uc_new(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWith" + sel[len("componentsWith"):], R.x(2), R.x(3)))


@_new("NSURLComponents", "URL", "string")
def _uc_text(R, obj, sel):
    text = _comps(R, obj).text()
    R.ret(new_url(R, text) if sel == "URL" else new_string(R, text))


@_new("NSURLComponents", "URLRelativeToURL:")
def _uc_relative(R, obj, sel):
    R.ret(new_url(R, urllib.parse.urljoin(url_text(R, R.x(2)) if R.x(2) else "", _comps(R, obj).text())))


for _part in ("scheme", "user", "password", "host", "path", "query", "fragment"):
    def _uc_get(R, obj, sel, _p=_part):
        v = getattr(_comps(R, obj), _p)
        R.ret(_ostr(R, v if v is None or sel.startswith("percent") else urllib.parse.unquote(v)))

    def _uc_set(R, obj, sel, _p=_part):
        v = py_str(R, R.x(2)) if R.x(2) else ("" if _p == "path" else None)
        if v is not None and _p != "scheme" and not sel.startswith("setPercent"):
            v = urllib.parse.quote(v, safe=_SAFE[_p])
        setattr(_comps(R, obj), _p, v)
    _cap = _part[0].upper() + _part[1:]
    _new("NSURLComponents", _part, "percentEncoded" + _cap)(_uc_get)
    _new("NSURLComponents", f"set{_cap}:", f"setPercentEncoded{_cap}:")(_uc_set)


@_new("NSURLComponents", "port")
def _uc_port(R, obj, sel):
    p = _comps(R, obj).port
    R.ret(new_number(R, p, "q") if p is not None else 0)


@_new("NSURLComponents", "setPort:")
def _uc_set_port(R, obj, sel):
    _comps(R, obj).port = R.send(R.x(2), "integerValue") if R.x(2) else None


def new_query_item(R: Runtime, name: str, value) -> int:
    obj = R.alloc(R.host("NSURLQueryItem"))
    R.state[obj] = (name, value)
    return obj


@_new("NSURLComponents", "queryItems", "percentEncodedQueryItems")
def _uc_items(R, obj, sel):
    q = _comps(R, obj).query
    if q is None:
        return R.ret(0)
    dec = (lambda s: s) if sel.startswith("percent") else urllib.parse.unquote
    pairs = [p.partition("=") for p in q.split("&")] if q else []
    R.ret(new_array(R, [new_query_item(R, dec(n), dec(v) if eq else None) for n, eq, v in pairs]))


@_new("NSURLComponents", "setQueryItems:", "setPercentEncodedQueryItems:")
def _uc_set_items(R, obj, sel):
    if not R.x(2):
        _comps(R, obj).query = None
        return
    enc = (lambda s: s) if "Percent" in sel else (lambda s: urllib.parse.quote(s, safe="/?:@!$'()*+,;~-._"))
    _comps(R, obj).query = "&".join(enc(n) + ("=" + enc(v) if v is not None else "")
                                    for n, v in (R.state[i] for i in _items(R, R.x(2))))


@_new("NSURLComponents", "copy", "copyWithZone:")
def _uc_copy(R, obj, sel):
    new = R.alloc(R.class_of(obj))
    R.state[new] = Components(_comps(R, obj).text())
    R.ret(new)


@_new("NSURLComponents", "isEqual:")
def _uc_equal(R, obj, sel):
    other = R.state.get(R.x(2))
    R.ret(1 if isinstance(other, Components) and other.text() == _comps(R, obj).text() else 0)


@_new("NSURLQueryItem", "initWithName:value:")
def _qi_init(R, obj, sel):
    R.state[obj] = (_str(R, R.x(2)), py_str(R, R.x(3)) if R.x(3) else None)
    R.ret(obj)


@_cls_new("NSURLQueryItem", "queryItemWithName:value:")
def _qi_new(R, cls, sel):
    R.ret(new_query_item(R, _str(R, R.x(2)), py_str(R, R.x(3)) if R.x(3) else None))


@_new("NSURLQueryItem", "name", "value")
def _qi_get(R, obj, sel):
    R.ret(_ostr(R, R.state.get(obj, ("", None))[sel == "value"]))


# ======================================================================= NSIndexPath

def new_index_path(R: Runtime, *indexes: int) -> int:
    obj = R.alloc(R.host("NSIndexPath"))
    R.state[obj] = tuple(indexes)
    return obj


def _ip(R: Runtime, obj: int) -> tuple:
    st = R.state.get(obj)
    return st if isinstance(st, tuple) else ()


@_cls_new("NSIndexPath", "indexPathWithIndex:", "indexPathForItem:inSection:", "indexPathForRow:inSection:",
          "indexPathWithIndexes:length:")
def _ip_new(R, cls, sel):
    if sel.endswith("inSection:"):
        return R.ret(new_index_path(R, R.x(3), R.x(2)))
    if sel == "indexPathWithIndex:":
        return R.ret(new_index_path(R, R.x(2)))
    R.ret(new_index_path(R, *(R.m.u64(R.x(2) + 8 * i) for i in range(R.x(3)))))


@_new("NSIndexPath", "initWithIndex:", "initWithIndexes:length:")
def _ip_init(R, obj, sel):
    R.state[obj] = (R.x(2),) if sel == "initWithIndex:" else tuple(R.m.u64(R.x(2) + 8 * i) for i in range(R.x(3)))
    R.ret(obj)


@_new("NSIndexPath", "length")
def _ip_length(R, obj, sel):
    R.ret(len(_ip(R, obj)))


@_new("NSIndexPath", "section", "item", "row")
def _ip_part(R, obj, sel):
    p = _ip(R, obj)
    i = 0 if sel == "section" else 1
    R.ret(p[i] if i < len(p) else 0x7FFFFFFFFFFFFFFF)


@_new("NSIndexPath", "indexAtPosition:")
def _ip_at(R, obj, sel):
    p = _ip(R, obj)
    R.ret(p[R.x(2)] if R.x(2) < len(p) else 0x7FFFFFFFFFFFFFFF)


@_new("NSIndexPath", "getIndexes:", "getIndexes:range:")
def _ip_get(R, obj, sel):
    p = _ip(R, obj) if sel == "getIndexes:" else _ip(R, obj)[R.x(3):R.x(3) + R.x(4)]
    for i, v in enumerate(p):
        R.m.put_u64(R.x(2) + 8 * i, v)


@_new("NSIndexPath", "indexPathByAddingIndex:")
def _ip_add(R, obj, sel):
    R.ret(new_index_path(R, *_ip(R, obj), R.x(2)))


@_new("NSIndexPath", "indexPathByRemovingLastIndex")
def _ip_drop(R, obj, sel):
    R.ret(new_index_path(R, *_ip(R, obj)[:-1]))


@_new("NSIndexPath", "isEqual:")
def _ip_equal(R, obj, sel):
    R.ret(1 if R.x(2) and R.is_kind(R.x(2), "NSIndexPath") and _ip(R, obj) == _ip(R, R.x(2)) else 0)


@_new("NSIndexPath", "hash")
def _ip_hash(R, obj, sel):
    R.ret(hash(_ip(R, obj)) & 0x7FFFFFFFFFFFFFFF)


@_new("NSIndexPath", "compare:")
def _ip_compare(R, obj, sel):
    a, b = _ip(R, obj), _ip(R, R.x(2))
    R.ret(((a > b) - (a < b)) & 0xFFFFFFFFFFFFFFFF)


@_new("NSIndexPath", "description")
def _ip_description(R, obj, sel):
    R.ret(new_string(R, f"<NSIndexPath: {obj:#x}> {{length = {len(_ip(R, obj))}, path = {' - '.join(map(str, _ip(R, obj)))}}}"))


# ======================================================================= NSProgress

class Progress:
    def __init__(self, total: int = 0):
        self.total, self.done = total, 0
        self.children = []                           # (NSProgress, its share of this one's units)
        self.cancelled = self.paused = False
        self.props = {"cancellable": 1, "pausable": 0}


def _progress(R: Runtime, obj: int) -> Progress:
    st = R.state.get(obj)
    if not isinstance(st, Progress):
        st = R.state[obj] = Progress()
    return st


def _fraction(R: Runtime, obj: int) -> float:
    p = _progress(R, obj)
    if p.total <= 0:
        return 1.0 if p.done > 0 else 0.0
    return (p.done + sum(units * _fraction(R, c) for c, units in p.children)) / p.total


@_cls_new("NSProgress", "progressWithTotalUnitCount:", "discreteProgressWithTotalUnitCount:",
          "progressWithTotalUnitCount:parent:pendingUnitCount:")
def _pg_new(R, cls, sel):
    parent, units = (R.x(3), signed(R.x(4))) if "parent" in sel else (0, 0)
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = Progress(signed(R.x(2)))
    current = R.data_cells.get("current_progress")
    if parent:
        _progress(R, parent).children.append((obj, units))
    elif current and not sel.startswith("discrete"):
        _progress(R, current[0]).children.append((obj, current[1]))
    R.ret(obj)


@_cls_new("NSProgress", "currentProgress")
def _pg_current(R, cls, sel):
    cur = R.data_cells.get("current_progress")
    R.ret(cur[0] if cur else 0)


@_new("NSProgress", "init", "initWithParent:userInfo:")
def _pg_init(R, obj, sel):
    _progress(R, obj)
    R.ret(obj)


@_new("NSProgress", "becomeCurrentWithPendingUnitCount:")
def _pg_become(R, obj, sel):
    R.data_cells["current_progress"] = (obj, signed(R.x(2)))


@_new("NSProgress", "resignCurrent")
def _pg_resign(R, obj, sel):
    R.data_cells["current_progress"] = None


@_new("NSProgress", "addChild:withPendingUnitCount:")
def _pg_add(R, obj, sel):
    _progress(R, obj).children.append((R.x(2), signed(R.x(3))))


@_new("NSProgress", "totalUnitCount", "completedUnitCount")
def _pg_count(R, obj, sel):
    p = _progress(R, obj)
    done = p.done + sum(units for c, units in p.children if _fraction(R, c) >= 1.0)
    R.ret((p.total if sel[0] == "t" else done) & 0xFFFFFFFFFFFFFFFF)


@_new("NSProgress", "setTotalUnitCount:", "setCompletedUnitCount:")
def _pg_set_count(R, obj, sel):
    keys = [new_string(R, k) for k in (sel[3].lower() + sel[4:-1], "fractionCompleted")]
    v = signed(R.x(2))
    for k in keys:
        R.send(obj, "willChangeValueForKey:", k)
    setattr(_progress(R, obj), "total" if "Total" in sel else "done", v)
    for k in keys:
        R.send(obj, "didChangeValueForKey:", k)


@_new("NSProgress", "fractionCompleted")
def _pg_fraction(R, obj, sel):
    R.ret_d(_fraction(R, obj))


@_new("NSProgress", "isIndeterminate", "isFinished", "isCancelled", "isPaused")
def _pg_flags(R, obj, sel):
    p = _progress(R, obj)
    R.ret(1 if {"isIndeterminate": p.total < 0 or p.done < 0 or (not p.total and not p.done),
                "isFinished": p.total > 0 and _fraction(R, obj) >= 1.0,
                "isCancelled": p.cancelled, "isPaused": p.paused}[sel] else 0)


@_new("NSProgress", "cancel", "pause", "resume")
def _pg_cancel(R, obj, sel):
    p = _progress(R, obj)
    if sel == "cancel":
        p.cancelled = True
        for c, _u in p.children:
            R.send(c, "cancel")
    else:
        p.paused = sel == "pause"
    block = p.props.get({"cancel": "cancellationHandler", "pause": "pausingHandler", "resume": "resumingHandler"}[sel])
    if block:
        call_block(R, block)


for _p in ("cancellable", "pausable", "kind", "localizedDescription", "localizedAdditionalDescription",
           "cancellationHandler", "pausingHandler", "resumingHandler", "estimatedTimeRemaining", "throughput",
           "fileURL", "fileOperationKind"):
    def _pg_get(R, obj, sel, _p=_p):
        v = _progress(R, obj).props.get(_p, 0)
        if not v and _p == "localizedDescription":
            v = new_string(R, f"{int(_fraction(R, obj) * 100)}% completed")
        R.ret(v)

    def _pg_set(R, obj, sel, _p=_p):
        v = R.x(2)
        _progress(R, obj).props[_p] = (R.send(v, "copy") if v and _p.endswith("Handler") else v)
    _new("NSProgress", _p, "is" + _p[0].upper() + _p[1:])(_pg_get)
    _new("NSProgress", f"set{_p[0].upper()}{_p[1:]}:")(_pg_set)


@_new("NSProgress", "userInfo")
def _pg_info(R, obj, sel):
    R.ret(new_dictionary(R, list(_progress(R, obj).props.get("info", {}).values())))


@_new("NSProgress", "setUserInfoObject:forKey:")
def _pg_set_info(R, obj, sel):
    info = _progress(R, obj).props.setdefault("info", {})
    if R.x(2):
        info[py_str(R, R.x(3))] = (R.x(3), R.x(2))
    else:
        info.pop(py_str(R, R.x(3)), None)


@_new("NSProgress", "publish", "unpublish")
def _pg_publish(R, obj, sel):
    pass


# ======================================================================= NSNotificationQueue

@_cls_new("NSNotificationQueue", "defaultQueue")
def _nq_default(R, cls, sel):
    R.ret(R.data_cells.get("notification_queue") or
          R.data_cells.setdefault("notification_queue", R.alloc(R.by_addr[cls])))


@_new("NSNotificationQueue", "initWithNotificationCenter:")
def _nq_init(R, obj, sel):
    R.state[obj] = R.x(2)
    R.ret(obj)


def _nq_key(R: Runtime, n: int, mask: int) -> tuple:
    return (py_str(R, R.send(n, "name")) if mask & 1 or not mask else None, R.send(n, "object") if mask & 2 or not mask else None)


@_new("NSNotificationQueue", "enqueueNotification:postingStyle:", "enqueueNotification:postingStyle:coalesceMask:forModes:")
def _nq_add(R, obj, sel):
    from .dispatch import later

    note, style = R.x(2), R.x(3)
    mask = R.x(4) if "coalesce" in sel else 3        # by default, equal name and sender become one
    waiting = R.data_cells.setdefault("queued_notifications", [])
    center = R.state.get(obj) or R.send(R.host("NSNotificationCenter").addr, "defaultCenter")
    if mask and any(m == mask and _nq_key(R, n, mask) == _nq_key(R, note, mask) for n, m in waiting):
        return
    if style == 3:                                   # NSPostNow
        R.send(center, "postNotification:", note)
        return
    entry = (note, mask)
    waiting.append(entry)

    def post():
        if entry in waiting:
            waiting.remove(entry)
            R.send(center, "postNotification:", note)
    later(R, 0.0, post)


@_new("NSNotificationQueue", "dequeueNotificationsMatching:coalesceMask:")
def _nq_remove(R, obj, sel):
    waiting = R.data_cells.setdefault("queued_notifications", [])
    waiting[:] = [e for e in waiting if _nq_key(R, e[0], R.x(3)) != _nq_key(R, R.x(2), R.x(3))]


# ======================================================================= NSURLProtocol

@_cls_new("NSURLProtocol", "registerClass:")
def _up_register(R, cls, sel):
    classes = R.data_cells.setdefault("url_protocols", [])
    if R.x(2) not in classes:
        classes.append(R.x(2))
    R.ret(1)


@_cls_new("NSURLProtocol", "unregisterClass:")
def _up_unregister(R, cls, sel):
    classes = R.data_cells.setdefault("url_protocols", [])
    if R.x(2) in classes:
        classes.remove(R.x(2))


@_cls_new("NSURLProtocol", "canInitWithRequest:", "canInitWithTask:")
def _up_can(R, cls, sel):
    R.ret(0)


@_cls_new("NSURLProtocol", "canonicalRequestForRequest:")
def _up_canonical(R, cls, sel):
    R.ret(R.x(2))


@_cls_new("NSURLProtocol", "requestIsCacheEquivalent:toRequest:")
def _up_equivalent(R, cls, sel):
    R.ret(1 if url_text(R, R.send(R.x(2), "URL")) == url_text(R, R.send(R.x(3), "URL")) else 0)


@_cls_new("NSURLProtocol", "propertyForKey:inRequest:")
def _up_property(R, cls, sel):
    R.ret(R.state.get(("request-props", R.x(3)), {}).get(py_str(R, R.x(2)), 0))


@_cls_new("NSURLProtocol", "setProperty:forKey:inRequest:")
def _up_set_property(R, cls, sel):
    R.state.setdefault(("request-props", R.x(4)), {})[py_str(R, R.x(3))] = R.x(2)


@_cls_new("NSURLProtocol", "removePropertyForKey:inRequest:")
def _up_remove_property(R, cls, sel):
    R.state.get(("request-props", R.x(3)), {}).pop(py_str(R, R.x(2)), None)


@_new("NSURLProtocol", "initWithRequest:cachedResponse:client:")
def _up_init(R, obj, sel):
    R.state[("url-protocol", obj)] = (R.x(2), R.x(3), R.x(4))
    R.ret(obj)


@_new("NSURLProtocol", "request", "cachedResponse", "client")
def _up_get(R, obj, sel):
    R.ret(R.state.get(("url-protocol", obj), (0, 0, 0))[("request", "cachedResponse", "client").index(sel)])


# ======================================================================= distributed objects and XPC

@_cls_new("NSConnection", "serviceConnectionWithName:rootObject:", "connectionWithRegisteredName:host:", "defaultConnection",
          "rootProxyForConnectionWithRegisteredName:host:", "connectionWithReceivePort:sendPort:")
def _nc_new(R, cls, sel):
    if sel.startswith(("rootProxy", "connectionWithRegistered")):
        return R.ret(0)                              # no other program registered anything
    R.ret(R.alloc(R.by_addr[cls]))


@_new("NSConnection", "registerName:", "registerName:withNameServer:")
def _nc_register(R, obj, sel):
    R.ret(1)


@_new("NSConnection", "setRootObject:", "setDelegate:", "invalidate", "runInNewThread", "setRequestTimeout:",
      "setReplyTimeout:", "addRunLoop:", "enableMultipleThreads", "setIndependentConversationQueueing:")
def _nc_ignored(R, obj, sel):
    R.ret(0)


@_new("NSConnection", "rootProxy")
def _nc_root(R, obj, sel):
    R.ret(0)


@_cls_new("NSXPCInterface", "interfaceWithProtocol:")
def _xi_new(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = R.x(2)
    R.ret(obj)


@_new("NSXPCInterface", "protocol")
def _xi_protocol(R, obj, sel):
    R.ret(R.state.get(obj, 0))


@_new("NSXPCInterface", "setClasses:forSelector:argumentIndex:ofReply:", "setInterface:forSelector:argumentIndex:ofReply:")
def _xi_ignored(R, obj, sel):
    pass


@_new("NSXPCConnection", "initWithServiceName:", "initWithMachServiceName:options:", "initWithListenerEndpoint:")
def _xc_init(R, obj, sel):
    R.state[obj] = {"service": R.x(2)}
    R.ret(obj)


_XC = ("remoteObjectInterface", "exportedInterface", "exportedObject", "invalidationHandler", "interruptionHandler")


@_new("NSXPCConnection", *_XC, "serviceName", "endpoint")
def _xc_get(R, obj, sel):
    R.ret(R.state.setdefault(obj, {}).get("service" if sel == "serviceName" else sel, 0))


@_new("NSXPCConnection", *["set" + k[0].upper() + k[1:] + ":" for k in _XC])
def _xc_set(R, obj, sel):
    v = R.x(2)
    R.state.setdefault(obj, {})[sel[3].lower() + sel[4:-1]] = R.send(v, "copy") if v and sel.endswith("Handler:") else v


@_new("NSXPCConnection", "resume", "activate", "invalidate")
def _xc_resume(R, obj, sel):
    """The service cannot be started: macOS invalidates the connection then too."""
    from .dispatch import later

    st = R.state.setdefault(obj, {})
    if st.get("over"):
        return
    st["over"] = True
    if st.get("invalidationHandler"):
        later(R, 0.0, lambda: call_block(R, st["invalidationHandler"]))


@_new("NSXPCConnection", "suspend")
def _xc_suspend(R, obj, sel):
    pass


@_new("NSXPCConnection", "remoteObjectProxy", "remoteObjectProxyWithErrorHandler:", "synchronousRemoteObjectProxyWithErrorHandler:")
def _xc_proxy(R, obj, sel):
    proxy = R.alloc(R.host("_NSNobody"))
    R.state[proxy] = R.send(R.x(2), "copy") if ":" in sel and R.x(2) else 0
    R.ret(proxy)


def _nobody(R: Runtime, obj: int, c, sel: str) -> bool:
    """A message to a service that is not there: the error handler says so, nothing is answered."""
    if c.name != "_NSNobody" or c.is_meta:
        return False
    handler = R.state.get(obj)
    if handler:
        err = R.alloc(R.host("NSError"))
        fill_error(R, err, new_string(R, "NSCocoaErrorDomain"), 4099,
                   from_python(R, {"NSLocalizedDescription": "Couldn’t communicate with a helper application."}))
        call_block(R, handler, err)
    R.ret(0)
    return True


from .objc import message_fallback  # noqa: E402

message_fallback(_nobody)


# ======================================================================= Apple events and scripts

def _fourcc(v: int) -> str:
    return struct.pack(">I", v & 0xFFFFFFFF).decode("mac_roman")


def new_descriptor(R: Runtime, kind: str, data: bytes = b"") -> int:
    obj = R.alloc(R.host("NSAppleEventDescriptor"))
    R.state[obj] = {"type": kind, "data": data, "list": [], "params": {}, "attrs": {}}
    return obj


def _desc(R: Runtime, obj: int) -> dict:
    st = R.state.get(obj)
    if not isinstance(st, dict):
        st = R.state[obj] = {"type": "null", "data": b"", "list": [], "params": {}, "attrs": {}}
    return st


@_cls_new("NSAppleEventDescriptor", "nullDescriptor", "listDescriptor", "recordDescriptor", "currentProcessDescriptor")
def _ad_empty(R, cls, sel):
    R.ret(new_descriptor(R, {"n": "null", "l": "list", "r": "reco", "c": "psn "}[sel[0]]))


@_cls_new("NSAppleEventDescriptor", "descriptorWithString:", "descriptorWithInt32:", "descriptorWithBoolean:",
          "descriptorWithTypeCode:", "descriptorWithEnumCode:", "descriptorWithDescriptorType:data:",
          "descriptorWithDescriptorType:bytes:length:", "descriptorWithFileURL:", "descriptorWithBundleIdentifier:")
def _ad_new(R, cls, sel):
    a = R.x(2)
    if sel == "descriptorWithString:":
        made = "utxt", _str(R, a).encode("utf-16-le")
    elif sel == "descriptorWithInt32:":
        made = "long", struct.pack("<I", a & 0xFFFFFFFF)
    elif sel == "descriptorWithBoolean:":
        made = "true" if a & 0xFF else "fals", b""
    elif sel in ("descriptorWithTypeCode:", "descriptorWithEnumCode:"):
        made = "type" if "Type" in sel else "enum", struct.pack("<I", a & 0xFFFFFFFF)
    elif sel == "descriptorWithFileURL:":
        made = "furl", url_text(R, a).encode()
    elif sel == "descriptorWithBundleIdentifier:":
        made = "bund", _str(R, a).encode()
    else:
        made = _fourcc(a), data_bytes(R, R.x(3)) if sel.endswith("data:") else R.m.read(R.x(3), R.x(4)) if R.x(4) else b""
    R.ret(new_descriptor(R, *made))


@_new("NSAppleEventDescriptor", "initWithDescriptorType:bytes:length:", "initWithDescriptorType:data:", "initListDescriptor",
      "initRecordDescriptor", "initWithAEDescNoCopy:")
def _ad_init(R, obj, sel):
    st = _desc(R, obj)
    if sel.startswith("initWithDescriptorType"):
        st["type"] = _fourcc(R.x(2))
        st["data"] = data_bytes(R, R.x(3)) if sel.endswith("data:") else R.m.read(R.x(3), R.x(4)) if R.x(4) else b""
    elif sel != "initWithAEDescNoCopy:":
        st["type"] = "list" if "List" in sel else "reco"
    R.ret(obj)


@_new("NSAppleEventDescriptor", "initWithEventClass:eventID:targetDescriptor:returnID:transactionID:")
def _ad_init_event(R, obj, sel):
    st = _desc(R, obj)
    st.update(type="aevt", event=(R.x(2) & 0xFFFFFFFF, R.x(3) & 0xFFFFFFFF))
    st["attrs"]["addr"] = R.x(4)
    R.ret(obj)


@_cls_new("NSAppleEventDescriptor", "appleEventWithEventClass:eventID:targetDescriptor:returnID:transactionID:")
def _ad_event(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithEventClass:eventID:targetDescriptor:returnID:transactionID:",
                 *(R.x(i) for i in range(2, 7))))


@_new("NSAppleEventDescriptor", "descriptorType", "eventClass", "eventID")
def _ad_type(R, obj, sel):
    st = _desc(R, obj)
    R.ret(struct.unpack(">I", st["type"].encode("mac_roman").ljust(4)[:4])[0] if sel == "descriptorType" else
          st.get("event", (0, 0))[sel == "eventID"])


@_new("NSAppleEventDescriptor", "data")
def _ad_data(R, obj, sel):
    R.ret(new_data(R, _desc(R, obj)["data"]))


@_new("NSAppleEventDescriptor", "stringValue")
def _ad_string(R, obj, sel):
    st = _desc(R, obj)
    d = st["data"]
    if st["type"] == "utxt":
        return R.ret(new_string(R, d.decode("utf-16-le", "replace")))
    if st["type"] in ("utf8", "TEXT", "furl", "bund"):
        return R.ret(new_string(R, d.decode("utf-8", "replace")))
    if st["type"] == "long":
        return R.ret(new_string(R, str(struct.unpack("<i", d[:4])[0])))
    R.ret(new_string(R, st["type"]) if st["type"] in ("true", "fals") else 0)


@_new("NSAppleEventDescriptor", "int32Value", "booleanValue", "typeCodeValue", "enumCodeValue")
def _ad_int(R, obj, sel):
    st = _desc(R, obj)
    if st["type"] in ("true", "fals"):
        return R.ret(1 if st["type"] == "true" else 0)
    if st["type"] == "utxt":
        m = re.match(r"\s*-?\d+", st["data"].decode("utf-16-le", "replace"))
        return R.ret(int(m.group()) & 0xFFFFFFFF if m else 0)
    R.ret(int.from_bytes(st["data"][:4], "little"))


@_new("NSAppleEventDescriptor", "numberOfItems")
def _ad_count(R, obj, sel):
    R.ret(len(_desc(R, obj)["list"]))


@_new("NSAppleEventDescriptor", "descriptorAtIndex:")
def _ad_at(R, obj, sel):
    lst = _desc(R, obj)["list"]
    R.ret(lst[R.x(2) - 1] if 1 <= R.x(2) <= len(lst) else 0)       # (counted from 1)


@_new("NSAppleEventDescriptor", "insertDescriptor:atIndex:")
def _ad_insert(R, obj, sel):
    lst, i = _desc(R, obj)["list"], R.x(3)
    if 1 <= i <= len(lst):
        lst[i - 1] = R.x(2)
    else:
        lst.append(R.x(2))


@_new("NSAppleEventDescriptor", "setParamDescriptor:forKeyword:", "setDescriptor:forKeyword:", "setAttributeDescriptor:forKeyword:")
def _ad_set(R, obj, sel):
    _desc(R, obj)["attrs" if "Attribute" in sel else "params"][R.x(3) & 0xFFFFFFFF] = R.x(2)


@_new("NSAppleEventDescriptor", "paramDescriptorForKeyword:", "descriptorForKeyword:", "attributeDescriptorForKeyword:")
def _ad_get(R, obj, sel):
    R.ret(_desc(R, obj)["attrs" if sel.startswith("attr") else "params"].get(R.x(2) & 0xFFFFFFFF, 0))


@_new("NSAppleEventDescriptor", "coerceToDescriptorType:")
def _ad_coerce(R, obj, sel):
    R.ret(obj)


@_new("NSAppleEventDescriptor", "aeDesc")
def _ad_desc(R, obj, sel):
    st = _desc(R, obj)
    if "aedesc" not in st:
        st["aedesc"] = R.m.alloc_data(16)
    R.ret(st["aedesc"])


@_new("NSAppleEventDescriptor", "sendEventWithOptions:timeout:error:")
def _ad_send(R, obj, sel):
    _set_error(R, R.x(3), "The application isn’t running.", -600)
    R.ret(0)


@_new("NSAppleScript", "initWithSource:", "initWithContentsOfURL:error:")
def _as_init(R, obj, sel):
    if sel == "initWithSource:":
        R.state[obj] = _str(R, R.x(2))
    else:
        try:
            with open(R.m.map_path(url_path(R, R.x(2))), encoding="utf-8", errors="replace") as f:
                R.state[obj] = f.read()
        except OSError:
            return R.ret(0)
    R.ret(obj)


@_new("NSAppleScript", "source")
def _as_source(R, obj, sel):
    R.ret(new_string(R, str(R.state.get(obj, ""))))


@_new("NSAppleScript", "isCompiled", "compileAndReturnError:")
def _as_compiled(R, obj, sel):
    R.ret(1)


@_new("NSAppleScript", "executeAndReturnError:", "executeAppleEvent:error:")
def _as_execute(R, obj, sel):
    out = R.x(3) if sel.startswith("executeApple") else R.x(2)
    if out:                                          # there is no AppleScript, and no other Mac app to talk to
        R.m.put_u64(out, from_python(R, {"NSAppleScriptErrorNumber": -1750, "NSAppleScriptErrorBriefMessage":
                                         "AppleScript is not available", "NSAppleScriptErrorMessage":
                                         "AppleScript is not available in maclayer"}))
    R.ret(0)


@_cls_new("NSScriptExecutionContext", "sharedScriptExecutionContext")
@_cls_new("NSScriptSuiteRegistry", "sharedScriptSuiteRegistry")
def _script_shared(R, cls, sel):
    R.ret(R.data_cells.get(sel) or R.data_cells.setdefault(sel, R.alloc(R.by_addr[cls])))


@_new("NSScriptExecutionContext", "setTopLevelObject:", "setObjectBeingTested:", "setRangeContainerObject:")
@_new("NSScriptSuiteRegistry", "loadSuitesFromBundle:", "loadSuiteWithDictionary:fromBundle:", "registerClassDescription:",
      "registerCommandDescription:")
def _script_ignored(R, obj, sel):
    pass


@_new("NSScriptCommand", "directParameter", "evaluatedArguments", "arguments", "evaluatedReceivers")
def _script_command(R, obj, sel):
    R.ret(0)


# ======================================================================= NSThread, NSRunLoop, NSProcessInfo

@_new("NSThread", "threadDictionary")
def _th_dictionary(R, obj, sel):
    key = ("thread-dictionary", obj)
    if key not in R.state:
        R.state[key] = new_dictionary(R, [], mutable=True)
    R.ret(R.state[key])


@_new("NSThread", "name")
def _th_name(R, obj, sel):
    R.ret(new_string(R, R.state.get(("thread-name", obj), "")))


@_cls_new("NSThread", "callStackSymbols", "callStackReturnAddresses")
def _th_stack(R, cls, sel):
    frames = R.m.backtrace() if hasattr(R.m, "backtrace") else []
    R.ret(new_array(R, [new_string(R, f"{i:<4}{f}") for i, f in enumerate(frames)] if sel.endswith("Symbols") else
                    [new_number(R, 0, "Q") for _ in frames]))


@_cls_new("NSThread", "sleepUntilDate:")
def _th_sleep(R, cls, sel):
    from .foundation_time import date_value

    until = date_value(R, R.x(2))
    if time.time() < until:
        R.m.sched.block(until)                       # (retries this call, which then returns)


@_cls_new("NSThread", "setThreadPriority:", "threadPriority", "exit", "isMultiThreaded")
def _th_priority(R, cls, sel):
    if sel == "threadPriority":
        return R.ret_d(0.5)
    R.ret(1)


@_new("NSRunLoop", "performBlock:", "performInModes:block:")
def _loop_perform(R, obj, sel):
    from .corefoundation import _gui

    block = R.send(R.x(2 if sel == "performBlock:" else 3), "copy")

    def run():
        call_block(R, block)
        R.send(block, "release")
    _gui(R).after(0.0, run)


@_new("NSRunLoop", "currentMode")
def _rl_mode(R, obj, sel):
    R.ret(new_string(R, "kCFRunLoopDefaultMode"))


@_new("NSRunLoop", "getCFRunLoop")
def _rl_cf(R, obj, sel):
    fn = R.m.stub_for("_CFRunLoopGetMain")
    R.ret(R.m.call(fn) if fn else 0)


@_new("NSProcessInfo", "globallyUniqueString")
def _pi_unique(R, obj, sel):
    R.ret(new_string(R, f"{str(uuid.uuid4()).upper()}-{os.getpid()}-{time.time_ns():016X}"))


# ======================================================================= NSMutableString

@_cls_new("NSMutableString", "stringWithCapacity:")
def _ms_new(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = ""
    R.ret(obj)


@_new("NSMutableString", "initWithCapacity:")
def _ms_init(R, obj, sel):
    R.state[obj] = ""
    R.ret(obj)


def _units(s: str) -> bytes:
    return s.encode("utf-16-le", "surrogatepass")


def _splice(R: Runtime, obj: int, loc: int, length: int, new: str, sel: str) -> None:
    b = _units(py_str(R, obj))
    if loc + length > len(b) // 2:
        return _raise(R, "NSRangeException", f"*** -[__NSCFString {sel}]: Range or index out of bounds")
    R.state[obj] = (b[:2 * loc] + _units(new) + b[2 * (loc + length):]).decode("utf-16-le", "surrogatepass")


@_new("NSMutableString", "replaceCharactersInRange:withString:")
def _ms_replace(R, obj, sel):
    _splice(R, obj, R.x(2), R.x(3), _str(R, R.x(4)), sel)


@_new("NSMutableString", "deleteCharactersInRange:")
def _ms_delete(R, obj, sel):
    _splice(R, obj, R.x(2), R.x(3), "", sel)


@_new("NSMutableString", "insertString:atIndex:")
def _ms_insert(R, obj, sel):
    _splice(R, obj, R.x(3), 0, _str(R, R.x(2)), sel)


@_new("NSMutableString", "replaceOccurrencesOfString:withString:options:range:")
def _ms_replace_all(R, obj, sel):
    text = py_str(R, obj)
    find, loc, length = _str(R, R.x(2)), R.x(5), R.x(6)
    part = _units(text)[2 * loc:2 * (loc + length)].decode("utf-16-le", "surrogatepass")
    out = R.send(new_string(R, part), "stringByReplacingOccurrencesOfString:withString:options:range:", R.x(2), R.x(3),
                 R.x(4), 0, len(_units(part)) // 2)
    n = 0
    if find:                                         # how many: by what is left when they are removed
        marked = py_str(R, R.send(new_string(R, part), "stringByReplacingOccurrencesOfString:withString:options:range:",
                                  R.x(2), new_string(R, "\uFFFF"), R.x(4), 0, len(_units(part)) // 2))
        n = marked.count("\uFFFF") - part.count("\uFFFF")
    if n:
        _splice(R, obj, loc, length, py_str(R, out), sel)
    R.ret(n)


@_cls_new("NSString", "stringWithContentsOfURL:usedEncoding:error:", "stringWithContentsOfFile:usedEncoding:error:")
def _s_contents(R, cls, sel):
    path = url_path(R, R.x(2)) if "URL" in sel else _str(R, R.x(2))
    try:
        with open(R.m.map_path(path), "rb") as f:
            data = f.read()
    except OSError:
        _set_error(R, R.x(4), f"The file “{os.path.basename(path)}” couldn’t be opened.", 260)
        return R.ret(0)
    for enc, code in (("utf-8-sig", 4), ("utf-16", 10), ("latin-1", 5)):
        if enc == "utf-16" and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            continue
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if R.x(3):
        R.m.put_u64(R.x(3), code)
    R.ret(new_string(R, text))


# ======================================================================= NSValue

@_cls_new("NSValue", "valueWithBytes:objCType:", "value:withObjCType:")
def _nv_new(R, cls, sel):
    from .foundation_invocation import type_size

    t = R.m.cstr(R.x(3)).decode("latin-1")
    raw = R.m.read(R.x(2), type_size(t))
    named = {"{CGRect": "valueWithRect:", "{CGPoint": "valueWithPoint:", "{CGSize": "valueWithSize:"}
    make = next((s for k, s in named.items() if t.startswith(k)), None)
    if make and R.responds(cls, make):
        return R.ret(R.send(cls, make, fargs=struct.unpack(f"<{len(raw) // 8}d", raw)))
    if t.startswith("{_NSRange"):
        return R.ret(R.send(cls, "valueWithRange:", *struct.unpack("<QQ", raw)))
    obj = R.alloc(R.host("NSValue"))
    R.state[obj] = ("bytes", raw, t)
    R.ret(obj)


def value_bytes(R: Runtime, obj: int) -> bytes:
    """What an NSValue or NSNumber holds, as it lies in memory."""
    held = R.state.get(obj)
    if R.is_kind(obj, "NSNumber"):
        t = R.m.cstr(R.send(obj, "objCType")).decode("latin-1")
        if t in ("d", "f"):
            return struct.pack("<" + t, R.send(obj, "doubleValue", float_result=True))
        n = R.send(obj, "longLongValue")
        return struct.pack("<Q", n)[:{"c": 1, "C": 1, "B": 1, "s": 2, "S": 2, "i": 4, "I": 4}.get(t, 8)]
    if not isinstance(held, tuple) or not held:
        return b""
    if held[0] == "bytes":
        return bytes(held[1])
    if held[0] == "ptr":
        return struct.pack("<Q", held[1])
    if held[0] == "Range":
        return struct.pack("<2Q", *held[1])
    return struct.pack(f"<{len(held[1])}d", *held[1]) if isinstance(held[1], (tuple, list)) else b""


_ENCODED = {"Rect": "{CGRect={CGPoint=dd}{CGSize=dd}}", "Point": "{CGPoint=dd}", "Size": "{CGSize=dd}", "Range": "{_NSRange=QQ}",
            "EdgeInsets": "{NSEdgeInsets=dddd}", "ptr": "^v"}


@_new("NSValue", "objCType")
def _nv_type(R, obj, sel):
    held = R.state.get(obj)
    kind = held[0] if isinstance(held, tuple) and held else ""
    told, cells = held[2] if kind == "bytes" else _ENCODED.get(str(kind).removeprefix("CG"), ""), R.data_cells.setdefault("objctypes", {})
    if told not in cells:
        cells[told] = R._cstr(told)
    R.ret(cells[told])


@_new("NSValue", "getValue:", "getValue:size:")
def _nv_get(R, obj, sel):
    data, to = value_bytes(R, obj), R.x(2)
    if sel == "getValue:size:" and data and len(data) != R.x(3):
        from .exceptions import throw

        throw(R, "NSInvalidArgumentException", f"Cannot get value with size {R.x(3)}. The type encoded as "
              f"{R.m.cstr(R.send(obj, 'objCType')).decode('latin-1')} is expected to be {len(data)} bytes")
        return
    R.m.write(to, data)


@_new("NSValue", "initWithBytes:objCType:")
def _nv_init(R, obj, sel):
    R.ret(R.send(R.host("NSValue").addr, "valueWithBytes:objCType:", R.x(2), R.x(3)))


# ======================================================================= NSBundle, NSFileManager

@_new("NSBundle", "sharedSupportPath", "sharedFrameworksPath", "sharedSupportURL", "sharedFrameworksURL")
def _nb_shared(R, obj, sel):
    root = bundle_root(R, obj)
    base = os.path.join(root, "Contents") if os.path.isdir(os.path.join(root, "Contents")) else root
    path = _guest(os.path.join(base, "SharedSupport" if "Support" in sel else "SharedFrameworks"))
    R.ret(new_url(R, file_url(path, True)) if sel.endswith("URL") else new_string(R, path))


@_new("NSBundle", "pathForAuxiliaryExecutable:", "URLForAuxiliaryExecutable:")
def _nb_auxiliary(R, obj, sel):
    root, name = bundle_root(R, obj), _str(R, R.x(2))
    for d in ("Contents/MacOS", "Contents/Helpers", "Contents/SharedSupport", "Helpers", ""):
        path = os.path.join(root, d, name)
        if os.path.isfile(path):
            guest = _guest(path)
            return R.ret(new_url(R, file_url(guest)) if sel[0] == "U" else new_string(R, guest))
    R.ret(0)


@_cls_new("NSBundle", "preferredLocalizationsFromArray:", "preferredLocalizationsFromArray:forPreferences:")
def _nb_preferred(R, cls, sel):
    have = [py_str(R, o) for o in _items(R, R.x(2))]
    if "forPreferences" in sel and R.x(3):
        want = [py_str(R, o) for o in _items(R, R.x(3))]
    else:
        want = [py_str(R, o) for o in _items(R, R.send(R.host("NSLocale").addr, "preferredLanguages"))]
    for w in want:
        for h in (w, w.replace("-", "_"), re.split("[-_]", w)[0], "Base", "English" if w.startswith("en") else ""):
            if h and h in have:
                return R.ret(new_array(R, [new_string(R, h)]))
    R.ret(new_array(R, [new_string(R, h) for h in have[:1]]))


@_cls_new("NSBundle", "pathForResource:ofType:inDirectory:")
def _nb_path_in(R, cls, sel):
    name, ext = _str(R, R.x(2)), _str(R, R.x(3))
    top, name = _str(R, R.x(4)).rstrip("/"), name + ("." + ext.lstrip(".") if ext else "")
    for inside in ("/Contents/Resources/", "/Contents/Resources/en.lproj/", "/Contents/Resources/Base.lproj/", "/Resources/", "/"):
        if os.path.exists(R.m.map_path(top + inside + name)):          # (the directory of a bundle, or any)
            return R.ret(new_string(R, top + inside + name))
    R.ret(0)


@_new("NSFileManager", "stringWithFileSystemRepresentation:length:")
def _fm_string(R, obj, sel):
    R.ret(new_string(R, R.m.read(R.x(2), R.x(3)).decode("utf-8", "replace")) if R.x(3) else new_string(R, ""))


@_new("NSFileManager", "componentsToDisplayForPath:")
def _fm_components(R, obj, sel):
    R.ret(new_array(R, [new_string(R, p) for p in _str(R, R.x(2)).split("/") if p]))


@_new("NSFileManager", "attributesOfFileSystemForPath:error:")
def _fm_fs(R, obj, sel):
    try:
        u = shutil.disk_usage(R.m.map_path(_str(R, R.x(2))))
    except OSError as e:
        _set_error(R, R.x(3), str(e), 260)
        return R.ret(0)
    R.ret(from_python(R, {"NSFileSystemSize": u.total, "NSFileSystemFreeSize": u.free, "NSFileSystemNumber": 1,
                          "NSFileSystemNodes": 1 << 32, "NSFileSystemFreeNodes": 1 << 31}))


@_new("NSFileManager", "destinationOfSymbolicLinkAtPath:error:")
def _fm_link(R, obj, sel):
    try:
        R.ret(new_string(R, os.readlink(R.m.map_path(_str(R, R.x(2)))).replace("\\", "/")))
    except OSError as e:
        _set_error(R, R.x(3), str(e), 256)
        R.ret(0)


@_new("NSFileManager", "createSymbolicLinkAtURL:withDestinationURL:error:")
def _fm_make_link(R, obj, sel):
    try:
        os.symlink(R.m.map_path(url_path(R, R.x(3))), R.m.map_path(url_path(R, R.x(2))))
        R.ret(1)
    except OSError as e:
        _set_error(R, R.x(4), str(e), 516 if os.path.lexists(R.m.map_path(url_path(R, R.x(2)))) else 512)
        R.ret(0)


@_new("NSFileManager", "replaceItemAtURL:withItemAtURL:backupItemName:options:resultingItemURL:error:")
def _fm_replace(R, obj, sel):
    old, new = R.m.map_path(url_path(R, R.x(2))), R.m.map_path(url_path(R, R.x(3)))
    try:
        if R.x(4) and os.path.exists(old):
            os.replace(old, os.path.join(os.path.dirname(old), _str(R, R.x(4))))
        elif os.path.isdir(old) and not os.path.islink(old):
            shutil.rmtree(old)                       # (this call replaces the item, a folder too)
        os.replace(new, old)
    except OSError as e:
        _set_error(R, R.x(7), str(e), 512)
        return R.ret(0)
    if R.x(6):
        R.m.put_u64(R.x(6), R.x(2))
    R.ret(1)


@_new("NSFileManager", "mountedVolumeURLsIncludingResourceValuesForKeys:options:")
def _fm_volumes(R, obj, sel):
    R.ret(new_array(R, [new_url(R, "file:///")]))


@_new("NSFileManager", "getRelationship:ofDirectory:inDomain:toItemAtURL:error:",
      "getRelationship:ofDirectoryAtURL:toItemAtURL:error:")
def _fm_relationship(R, obj, sel):
    if "inDomain" in sel:
        dirs = [url_path(R, u) for u in _items(R, R.send(obj, "URLsForDirectory:inDomains:", R.x(3), R.x(4)))]
        item = R.x(5)
    else:
        dirs, item = [url_path(R, R.x(3))], R.x(4)
    path = url_path(R, item).rstrip("/")
    same = any(d.rstrip("/") == path for d in dirs)
    inside = any(path.startswith(d.rstrip("/") + "/") for d in dirs)
    R.m.put_u64(R.x(2), 1 if same else 0 if inside else 2)     # same, contains, other
    R.ret(1)


@_cls_new("NSURL", "fileURLWithFileSystemRepresentation:isDirectory:relativeToURL:")
def _url_from_rep(R, cls, sel):
    path = R.m.cstr(R.x(2)).decode("utf-8", "replace")
    if not path.startswith("/") and R.x(4):
        path = url_path(R, R.x(4)).rstrip("/") + "/" + path
    R.ret(new_url(R, file_url(path, bool(R.x(3) & 0xFF))))


# --- bookmarks: a bookmark here is the file's URL

_BOOKMARK = b"maclayer-bookmark:"


@_new("NSURL", "bookmarkDataWithOptions:includingResourceValuesForKeys:relativeToURL:error:")
def _url_bookmark(R, obj, sel):
    if not os.path.exists(R.m.map_path(url_path(R, obj))):
        _set_error(R, R.x(5), "The file doesn’t exist.", 260)
        return R.ret(0)
    R.ret(new_data(R, _BOOKMARK + url_text(R, obj).encode()))


@_cls_new("NSURL", "URLByResolvingBookmarkData:options:relativeToURL:bookmarkDataIsStale:error:")
def _url_resolve(R, cls, sel):
    data = data_bytes(R, R.x(2)) if R.x(2) else b""
    if R.x(5):
        R.m.write(R.x(5), b"\0")
    if not data.startswith(_BOOKMARK):
        _set_error(R, R.x(6), "The bookmark could not be resolved.", 259)
        return R.ret(0)
    R.ret(new_url(R, data[len(_BOOKMARK):].decode()))


@_new("NSURL", "startAccessingSecurityScopedResource")
def _url_access(R, obj, sel):
    R.ret(1)


@_new("NSURL", "stopAccessingSecurityScopedResource")
def _url_unaccess(R, obj, sel):
    pass


# ======================================================================= NSDataDetector

_LINK = r"(?:https?|ftp)://[^\s<>\"]+[^\s<>\".,;:!?)\]']|(?<![\w@])www\.[^\s<>\"]+[^\s<>\".,;:!?)\]']|" \
        r"(?<![\w.])[\w.+-]+@[\w-]+(?:\.[\w-]+)+"


@_new("NSDataDetector", "initWithTypes:error:")
def _dd_init(R, obj, sel):
    from .foundation_misc import Regex

    R.state[obj] = rx = Regex(r"(?!)", 0)
    if R.x(2) & 32:                                  # NSTextCheckingTypeLink (the only one found here)
        rx.compiled = re.compile(_LINK)
    R.state[("detector-types", obj)] = R.x(2)
    R.ret(obj)


@_cls_new("NSDataDetector", "dataDetectorWithTypes:error:")
def _dd_new(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithTypes:error:", R.x(2), R.x(3)))


@_new("NSDataDetector", "checkingTypes")
def _dd_types(R, obj, sel):
    R.ret(R.state.get(("detector-types", obj), 0))


# ======================================================================= network services, credentials

@_new("NSNetService", "initWithDomain:type:name:port:", "initWithDomain:type:name:")
def _ns_init(R, obj, sel):
    R.state[obj] = {"domain": R.x(2), "type": R.x(3), "name": R.x(4), "port": R.x(5) if "port" in sel else 0}
    R.ret(obj)


@_new("NSNetService", "domain", "type", "name", "port")
def _ns_get(R, obj, sel):
    R.ret(R.state.get(obj, {}).get(sel, 0))


@_new("NSNetService", "publish", "publishWithOptions:", "stop", "setDelegate:", "setTXTRecordData:", "resolveWithTimeout:",
      "scheduleInRunLoop:forMode:", "removeFromRunLoop:forMode:")
@_new("NSNetServiceBrowser", "setDelegate:", "searchForServicesOfType:inDomain:", "stop", "setIncludesPeerToPeer:")
def _ns_ignored(R, obj, sel):
    R.ret(1)                                         # (nothing is announced on the network)


@_cls_new("NSNetService", "dataFromTXTRecordDictionary:")
def _ns_txt(R, cls, sel):
    out = b""
    for k, v in R.state.get(R.x(2), {}).values():
        item = py_str(R, k).encode() + b"=" + data_bytes(R, v)
        out += bytes([min(len(item), 255)]) + item[:255]
    R.ret(new_data(R, out))


@_new("NSURLCredential", "initWithUser:password:persistence:", "initWithTrust:")
def _cr_init(R, obj, sel):
    R.state[obj] = (R.x(2), R.x(3), R.x(4)) if "User" in sel else (0, 0, 0)
    R.ret(obj)


@_cls_new("NSURLCredential", "credentialWithUser:password:persistence:", "credentialForTrust:")
def _cr_new(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithUser:password:persistence:" if "User" in sel else "initWithTrust:",
                 R.x(2), R.x(3), R.x(4)))


@_new("NSURLCredential", "user", "password", "persistence", "hasPassword")
def _cr_get(R, obj, sel):
    v = R.state.get(obj, (0, 0, 0))
    R.ret((1 if v[1] else 0) if sel == "hasPassword" else v[("user", "password", "persistence").index(sel)])


@_new("NSURLProtectionSpace", "initWithHost:port:protocol:realm:authenticationMethod:")
def _ps_init(R, obj, sel):
    R.state[obj] = dict(zip(("host", "port", "protocol", "realm", "authenticationMethod"), (R.x(i) for i in range(2, 7))))
    R.ret(obj)


@_new("NSURLProtectionSpace", "host", "port", "protocol", "realm", "authenticationMethod", "serverTrust")
def _ps_get(R, obj, sel):
    R.ret(R.state.get(obj, {}).get(sel, 0))


# ======================================================================= responses made by the program

@_new("NSURLResponse", "initWithURL:MIMEType:expectedContentLength:textEncodingName:")
def _rs_init(R, obj, sel):
    from .foundation_net import Response

    ct = _str(R, R.x(3)) or "application/octet-stream"
    if R.x(5):
        ct += "; charset=" + _str(R, R.x(5))
    headers = {"Content-Type": ct}
    if signed(R.x(4)) >= 0:
        headers["Content-Length"] = str(signed(R.x(4)))
    R.state[obj] = Response(url_text(R, R.x(2)) if R.x(2) else "", 200, headers)
    R.ret(obj)


@_new("NSHTTPURLResponse", "initWithURL:statusCode:HTTPVersion:headerFields:")
def _rs_http(R, obj, sel):
    from .foundation_net import Response

    headers = {py_str(R, k): py_str(R, v) for k, v in R.state.get(R.x(5), {}).values()} if R.x(5) else {}
    R.state[obj] = Response(url_text(R, R.x(2)) if R.x(2) else "", signed(R.x(3)), headers)
    R.ret(obj)


# ======================================================================= NSDateIntervalFormatter

@_new("NSDateIntervalFormatter", "setDateStyle:", "setTimeStyle:", "setLocale:", "setTimeZone:", "setCalendar:",
      "setDateTemplate:")
def _di_set(R, obj, sel):
    st = R.state.setdefault(obj, {})
    st[sel] = R.x(2)


@_new("NSDateIntervalFormatter", "stringFromDate:toDate:")
def _di_string(R, obj, sel):
    a, b = R.x(2), R.x(3)
    f = R.send(R.send(R.host("NSDateFormatter").addr, "alloc"), "init")
    for s, v in R.state.get(obj, {"setDateStyle:": 1, "setTimeStyle:": 1}).items():
        if R.responds(f, s):
            R.send(f, s, v)
    x, y = (py_str(R, R.send(f, "stringFromDate:", d)) for d in (a, b))
    R.ret(new_string(R, x if x == y else f"{x} – {y}"))


# ======================================================================= functions

@libc("NSStringFromProtocol")
def _string_from_protocol(L):
    from .objc import _protocol_name

    R = L.m.objc
    L.ret(new_string(R, _protocol_name(R, L.arg(0))) if L.arg(0) else 0)


@libc("NSProtocolFromString")
def _protocol_from_string(L):
    R = L.m.objc
    L.ret(L.m.call(L.m.stub_for("_objc_getProtocol"), R._cstr(py_str(R, L.arg(0)))))


@libc("CFPreferencesAddSuitePreferencesToApp", "CFPreferencesRemoveSuitePreferencesFromApp")
def _prefs_suites(L):
    pass


# confstr's names, and what they are here
_CONFSTR = {1: "/usr/bin:/bin:/usr/sbin:/sbin", 65536: "/var/folders/mw/", 65537: "/var/folders/mw/T/",
            65538: "/var/folders/mw/C/"}


@libc("confstr")
def _confstr(L):
    name, buf, size = L.iarg(0), L.arg(1), L.arg(2)
    value = _CONFSTR.get(name)
    if value is None:
        L.set_errno(22)
        return L.ret(0)
    if name != 1:
        import tempfile
        from .libsystem import guest_path_str
        value = guest_path_str(tempfile.gettempdir()).rstrip("/") + "/"
    raw = value.encode() + b"\0"
    if buf and size:
        L.m.write(buf, raw[:size - 1] + b"\0" if len(raw) > size else raw)
    L.ret(len(raw))


__all__ = ["new_uuid", "new_index_path", "new_descriptor", "Components", "new_enumerator"]

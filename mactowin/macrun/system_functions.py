"""Functions of many system libraries that no program needs much of, but some programs need a little of."""

from __future__ import annotations

import glob as host_glob
import math
import os
import re
import socket
import struct
import sys

from .corefoundation import _ret_range, _utf16
from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import new_dictionary
from .foundation_extras import charset, new_data
from .filelocks import replace_file
from .libsystem import libc
from .objc import _R, host_class

NOT_FOUND = 0x7FFFFFFFFFFFFFFF


# ======================================================================= Core Foundation

def cluster(units: bytes, at: int) -> tuple:
    """Where the character as people see it around a UTF-16 position begins and how long it is."""
    import unicodedata

    def unit(i):
        return units[2 * i] | units[2 * i + 1] << 8

    n = len(units) // 2
    if not 0 <= at < n:
        return at, 0
    starts, i = [], 0
    while i < n:
        c, size = unit(i), 1
        if 0xD800 <= c < 0xDC00 and i + 1 < n and 0xDC00 <= unit(i + 1) < 0xE000:
            c, size = 0x10000 + (c - 0xD800 << 10) + unit(i + 1) - 0xDC00, 2
        before = starts[-1] if starts else None
        joined = before is not None and (
            unicodedata.category(chr(c)) in ("Mn", "Me", "Mc") or c in (0x200D, 0x200C) or 0xFE00 <= c <= 0xFE0F or 0x1F3FB <= c <= 0x1F3FF
            or 0xE0020 <= c <= 0xE007F or before[1] == 0x200D or c == 10 and before[1] == 13
            or 0x1160 <= c <= 0x11FF and 0x1100 <= before[1] <= 0x11FF or 0x1F1E6 <= c <= 0x1F1FF and before[2] == 1)
        flag = 0x1F1E6 <= c <= 0x1F1FF
        if joined:
            starts[-1] = (before[0], c, 0)
        else:
            starts.append((i, c, 1 if flag else 0))
        i += size
    begin = max(s[0] for s in starts if s[0] <= at)
    end = min((s[0] for s in starts if s[0] > at), default=n)
    return begin, end - begin


@libc("CFStringGetRangeOfComposedCharactersAtIndex")
def _composed(L):
    units, at = _utf16(py_str(_R(L), L.arg(0))), L.arg(1)
    first = max(0, at - 64)                                    # (clusters are short: no need to look at a whole book)
    while first > 0 and (units[2 * first] | units[2 * first + 1] << 8) not in range(0x20, 0x7F):
        first -= 1
    begin, size = cluster(units[2 * first: 2 * (at + 128)], at - first)
    _ret_range(L, first + begin, size)


@libc("CFStringFindCharacterFromSet")
def _find_from_set(L):
    """(string, set, range, options, CFRange *result) -> Boolean"""
    R = _R(L)
    units, member = _utf16(py_str(R, L.arg(0))), charset(R, L.arg(1))
    begin, size, options, out = L.arg(2), L.arg(3), L.arg(4), L.arg(5)
    text = units[2 * begin: 2 * (begin + size)].decode("utf-16-le", "surrogatepass")
    at, hits = begin, []
    for c in text:
        width = 2 if ord(c) > 0xFFFF else 1
        if member(ord(c)):
            hits.append((at, width))
            if not options & 4:                                # kCFCompareBackwards: the last one
                break
        at += width
    if options & 8 and hits and hits[-1][0] != (begin if not options & 4 else begin + size - hits[-1][1]):
        hits = []                                              # kCFCompareAnchored
    if hits and out:
        L.m.write(out, struct.pack("<QQ", *hits[-1]))
    L.ret(1 if hits else 0)


@libc("CFXMLCreateStringByUnescapingEntities")
def _unescape(L):
    R = _R(L)
    own = {k: py_str(R, v) for k, v in ((py_str(R, k), v) for k, v in R.state.get(L.arg(2), {}).values())} if L.arg(2) else {}
    known = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'", **own}

    def one(m):
        name = m[1]
        try:
            if name[0] == "#":
                return chr(int(name[2:], 16) if name[1] in "xX" else int(name[1:]))
        except (ValueError, OverflowError):
            return m[0]
        return known.get(name, m[0])

    L.ret(new_string(R, re.sub(r"&(#?\w+);", one, py_str(R, L.arg(1)))))


@libc("CFRunLoopTimerDoesRepeat")
def _repeats(L):
    st = _R(L).state.get(L.arg(0))
    L.ret(1 if getattr(st, "interval", 0) > 0 else 0)


host_class("__CFHost", "NSObject")


@libc("CFHostCreateWithName")
def _host_named(L):
    R = _R(L)
    obj = R.alloc(R.host("__CFHost"))
    R.state[obj] = {"name": py_str(R, L.arg(1)), "found": None, "client": 0}
    L.ret(obj)


@libc("CFHostStartInfoResolution")
def _host_resolve(L):
    """(host, kind, CFStreamError *) -> Boolean: here at once; with a client its function is told soon."""
    R = _R(L)
    st = R.state[L.arg(0)]
    try:
        st["found"] = [(i[0], i[4]) for i in socket.getaddrinfo(st["name"], None, type=socket.SOCK_STREAM)]
    except OSError as e:
        if L.arg(2):
            L.m.write(L.arg(2), struct.pack("<qi", 12, e.errno or 8))
        return L.ret(0)
    if st["client"]:
        from .dispatch import later

        host, (fn, info) = L.arg(0), st["client"]
        later(R, 0.0, lambda: R.m.call(fn, host, 0, 0, info))
    L.ret(1)


@libc("CFHostSetClient")
def _host_client(L):
    _R(L).state[L.arg(0)]["client"] = (L.arg(1), L.m.u64(L.arg(2) + 8) if L.arg(2) else 0) if L.arg(1) else 0
    L.ret(1)


@libc("CFHostScheduleWithRunLoop", "CFHostUnscheduleFromRunLoop", "CFHostCancelInfoResolution")
def _host_nothing(L):
    pass


@libc("CFHostGetAddressing")
def _host_addresses(L):
    from .net import sockaddr_bytes

    R = _R(L)
    found = R.state[L.arg(0)]["found"]
    if L.arg(1):
        L.m.write(L.arg(1), b"\1" if found is not None else b"\0")
    L.ret(new_array(R, [new_data(R, sockaddr_bytes(f, a)) for f, a in found]) if found is not None else 0)


# ======================================================================= the C library

@libc("glob", "glob$INODE64", "glob$DARWIN_EXTSN")
def _glob(L):
    """glob_t: how many (a size_t), matches (int), offset (size_t), flags (int), the paths."""
    pattern, flags, out = L.s(0).decode("utf-8", "surrogateescape"), L.iarg(1), L.arg(3)
    from .libsystem import guest_path_str, host_path_str

    patterns = [pattern]
    if flags & 0x80:                                           # GLOB_BRACE
        done = []
        while patterns:
            p = patterns.pop(0)
            m = re.search(r"\{([^{}]*)\}", p)
            patterns[:0] = [p[:m.start()] + part + p[m.end():] for part in m[1].split(",")] if m else []
            done += [] if m else [p]
        patterns = done
    found = []
    for p in patterns:
        if flags & 0x800 and p.startswith("~"):                # GLOB_TILDE
            p = L.m.env.get("HOME", "/") + p[1:]
        absolute = p.startswith("/")
        hits = [guest_path_str(h) if absolute else h.replace("\\", "/") for h in host_glob.glob(host_path_str(L.m.map_path(p)) if absolute else p)]
        if flags & 8:                                          # GLOB_MARK
            hits = [h + "/" if os.path.isdir(L.m.map_path(h)) else h for h in hits]
        found += hits if flags & 0x20 else sorted(hits)        # GLOB_NOSORT
    matches = len(found)
    if not found and (flags & 0x10 or flags & 0x200 and not re.search(r"[*?\[]", pattern)):     # GLOB_NOCHECK, GLOB_NOMAGIC
        found = [pattern]
    offset = L.m.u64(out + 16) if flags & 2 else 0             # GLOB_DOOFFS
    old = []
    if flags & 1 and L.m.u64(out + 32):                        # GLOB_APPEND
        old = [L.m.u64(L.m.u64(out + 32) + 8 * (offset + i)) for i in range(L.m.u64(out))]
    words = [0] * offset + old + [L.new_cstr(f.encode("utf-8", "surrogateescape")) for f in found] + [0]
    table = L.malloc_(8 * len(words))
    L.m.write(table, struct.pack(f"<{len(words)}Q", *words))
    L.m.write(out, struct.pack("<Qi4xQi4xQ", len(old) + len(found), matches, offset, flags & ~1 | (0x100 if matches else 0), table))
    L.ret(0 if found else -3)                                  # GLOB_NOMATCH


@libc("globfree")
def _globfree(L):
    table = L.m.u64(L.arg(0) + 32)
    if table:
        for i in range(L.m.u64(L.arg(0))):
            L.free_(L.m.u64(table + 8 * (L.m.u64(L.arg(0) + 16) + i)))
        L.free_(table)
        L.m.put_u64(L.arg(0) + 32, 0)


@libc("inet_aton")
def _inet_aton(L):
    try:
        L.m.write(L.arg(1), socket.inet_aton(L.s(0).decode("latin-1")))
        L.ret(1)
    except OSError:
        L.ret(0)


@libc("qsort_b", "mergesort_b", "heapsort_b")
def _qsort_b(L):
    import functools

    base, n, size, block = (L.arg(i) for i in range(4))
    items = [L.m.read(base + i * size, size) for i in range(n)]
    a, b, code = L.malloc_(size), L.malloc_(size), L.m.u64(block + 16)

    def compare(x, y):
        L.m.write(a, x)
        L.m.write(b, y)
        r = L.m.call(code, block, a, b) & 0xFFFFFFFF
        return r - (1 << 32) if r >> 31 else r

    items.sort(key=functools.cmp_to_key(compare))
    L.m.write(base, b"".join(items))
    L.free_(a)
    L.free_(b)
    L.ret(0)


@libc("renamex_np", "renameatx_np")
def _renamex(L):
    """RENAME_SWAP 2, RENAME_EXCL 4"""
    from .posix import _at_path, _oserr

    at = L.stub_kind == "renameatx_np"
    old, new, flags = (_at_path(L, 0, 1), _at_path(L, 2, 3), L.iarg(4)) if at else (L.path(0), L.path(1), L.iarg(2))
    try:
        if flags & 4 and os.path.lexists(new):
            raise FileExistsError(17, "File exists")
        if flags & 2:
            between = f"{new}.swap{os.getpid()}"
            os.rename(new, between)
            os.rename(old, new)
            os.rename(between, old)
        else:
            replace_file(old, new)
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("syslog", "vsyslog", "openlog", "closelog", "setlogmask")
def _syslog(L):
    """The system's log: shown with MACTOWIN_LOG, otherwise nobody would look."""
    if L.stub_kind.endswith("syslog") and os.environ.get("MACTOWIN_LOG"):
        text = L.vformat(1, L.arg(2)) if L.stub_kind == "vsyslog" else L.vformat(1)
        said = f"[syslog] {text.decode('utf-8', 'replace').rstrip()}"
        if os.environ.get("MACTOWIN_CHILD"):              # (whoever started this program may read what it writes there)
            from .cli import _log

            _log(L.m.argv, said)
        else:
            sys.stderr.write(said + "\n")
    L.ret(0xFF if L.stub_kind == "setlogmask" else 0)


@libc("getpeereid")
def _getpeereid(L):
    L.m.write(L.arg(1), struct.pack("<I", 501))
    L.m.write(L.arg(2), struct.pack("<I", 20))
    L.ret(0)


@libc("bootstrap_parent", "task_set_special_port", "bootstrap_look_up2")
def _bootstrap(L):
    L.ret(0 if L.stub_kind == "task_set_special_port" else 1100)            # BOOTSTRAP_NOT_PRIVILEGED


@libc("_objc_autoreleasePoolPush", "_objc_autoreleasePoolPop")
def _pools(L):
    L.ret(1)


@libc("apr_base64_encode_len")
def _apr_encode_len(L):
    L.ret((L.iarg(0) + 2) // 3 * 4 + 1)


@libc("apr_base64_encode", "apr_base64_encode_binary")
def _apr_encode(L):
    import base64

    data = base64.b64encode(L.m.read(L.arg(1), L.iarg(2))) + b"\0"
    L.m.write(L.arg(0), data)
    L.ret(len(data))


@libc("apr_base64_decode_len")
def _apr_decode_len(L):
    L.ret((len(re.match(rb"[A-Za-z0-9+/]*", L.s(0))[0]) + 3) // 4 * 3 + 1)


@libc("apr_base64_decode", "apr_base64_decode_binary")
def _apr_decode(L):
    import base64

    text = re.match(rb"[A-Za-z0-9+/]*", L.s(1))[0]
    data = base64.b64decode(text + b"=" * (-len(text) % 4)) if len(text) % 4 != 1 else b""
    L.m.write(L.arg(0), data + (b"\0" if L.stub_kind == "apr_base64_decode" else b""))
    L.ret(len(data))


# ======================================================================= displays, colours, input

@libc("CGColorSpaceCreateExtended", "CGColorSpaceCreateExtendedLinearized", "CGColorSpaceCreateLinearized", "CGColorSpaceCreateLab")
def _space_like(L):
    R = _R(L)
    obj = R.alloc(R.host("__CGColorSpace"))
    R.state[obj] = 3 if L.stub_kind.endswith("Lab") else R.state.get(L.arg(0), 3)
    L.ret(obj)


@libc("CGColorSpaceGetModel")
def _space_model(L):
    L.ret({1: 0, 3: 1, 4: 2}.get(_R(L).state.get(L.arg(0)), 1))             # monochrome, RGB, CMYK


host_class("CGDisplayMode", "NSObject")


@libc("CGDisplayCopyDisplayMode")
def _display_mode(L):
    from .displays import _screen

    R = _R(L)
    obj = R.alloc(R.host("CGDisplayMode"))
    R.state[obj] = _screen(L).frame[2:]
    L.ret(obj)


@libc("CGDisplayModeRelease", "CGDisplayModeRetain")
def _mode_kept(L):
    pass


@libc("CGDisplayModeGetWidth", "CGDisplayModeGetHeight", "CGDisplayModeGetPixelWidth", "CGDisplayModeGetPixelHeight")
def _mode_size(L):
    size = _R(L).state.get(L.arg(0), (0, 0))
    L.ret(int(size[1 if L.stub_kind.endswith("Height") else 0]))


@libc("CGDisplayModeGetRefreshRate")
def _mode_rate(L):
    L.m.set_d(0, 60.0)


@libc("CGDisplayCreateUUIDFromDisplayID")
def _display_uuid(L):
    import uuid

    from .corefoundation import _uuid_obj

    L.ret(_uuid_obj(_R(L), uuid.uuid5(uuid.NAMESPACE_OID, f"display {L.arg(0) & 0xFFFFFFFF}")))


@libc("CGSessionCopyCurrentDictionary")
def _session(L):
    R = _R(L)
    one = new_number(R, 1)
    L.ret(new_dictionary(R, [(new_string(R, k), v) for k, v in (
        ("kCGSSessionOnConsoleKey", one), ("kCGSessionLoginDoneKey", one), ("kCGSSessionUserIDKey", new_number(R, 501)),
        ("kCGSSessionUserNameKey", new_string(R, L.m.env.get("USER", "user"))))]))


@libc("CGSDefaultConnectionForThread")
def _connection(L):
    L.ret(1)


@libc("EnableSecureEventInput", "DisableSecureEventInput")
def _secure(L):
    """Windows gives other programs' key presses to no one who does not ask; the program is told what it set."""
    cells = _R(L).data_cells
    cells["secure_input"] = max(0, cells.get("secure_input", 0) + (1 if L.stub_kind.startswith("E") else -1))
    L.ret(0)


@libc("IsSecureEventInputEnabled")
def _is_secure(L):
    L.ret(1 if _R(L).data_cells.get("secure_input") else 0)


@libc("LSCanURLAcceptURL")
def _can_accept(L):
    if L.arg(4):
        L.m.write(L.arg(4), b"\1")
    L.ret(0)


@libc("SCDynamicStoreCopyLocalHostName")
def _local_name(L):
    L.ret(new_string(_R(L), re.sub(r"[^A-Za-z0-9-]", "-", socket.gethostname().split(".")[0]) or "localhost"))


@libc("SecTaskCreateFromSelf")
def _sec_task(L):
    R = _R(L)
    L.ret(R.send(R.host("NSObject").addr, "new"))


@libc("SecTaskCopyValueForEntitlement")
def _entitlement(L):
    if L.arg(2):
        L.m.put_u64(L.arg(2), 0)
    L.ret(0)


# ======================================================================= the Text Encoding Converter

@libc("CreateTextEncoding")
def _text_encoding(L):
    L.ret(L.arg(0) & 0xFFFF | (L.arg(1) & 0xF) << 16 | (L.arg(2) & 0xF) << 20)


@libc("TECCreateConverter")
def _tec_create(L):
    """(TECObjectRef *, input, output) -> OSStatus"""
    from .corefoundation import _codec

    key = L.malloc_(16)
    L.data.setdefault("tec", {})[key] = (_codec(L.arg(1) & 0xFFFFFFFF), _codec(L.arg(2) & 0xFFFFFFFF))
    L.m.put_u64(L.arg(0), key)
    L.ret(0)


@libc("TECDisposeConverter", "TECClearConverterContextInfo")
def _tec_dispose(L):
    L.ret(0)


@libc("TECConvertText")
def _tec_convert(L):
    """(converter, input, length, *used, output, room, *written)"""
    source, target = L.data["tec"][L.arg(0)]
    text = L.m.read(L.arg(1), L.arg(2))
    out = text.decode(source, "replace").encode(target, "replace")
    fits = out[:L.arg(5)]
    L.m.write(L.arg(4), fits)
    if L.arg(3):
        L.m.put_u64(L.arg(3), len(text))
    if L.arg(6):
        L.m.put_u64(L.arg(6), len(fits))
    L.ret(0 if len(fits) == len(out) else -8785)                            # kTECOutputBufferFullStatus


# ======================================================================= odds and ends

@libc("NSAllocateObject")
def _allocate(L):
    R = _R(L)
    L.ret(R.alloc(R.class_at(L.arg(0)), L.arg(1)))


@libc("NSZoneFromPointer")
def _zone(L):
    L.ret(0)


@libc("CAFrameRateRangeMake")
def _frame_rates(L):
    R = _R(L)
    values = [R.f(i) for i in range(3)]
    for i, v in enumerate(values):
        L.m.set_s(i, v)


@libc("CGColorSpaceGetBaseColorSpace", "CGColorSpaceCopyBaseColorSpace")
def _space_base(L):
    L.ret(0)                                               # (indexed and pattern spaces have one)


@libc("CGColorSpaceGetColorTableCount")
def _space_table_count(L):
    L.ret(0)


@libc("CGColorSpaceGetColorTable")
def _space_table(L):
    pass


@libc("CGGetLastMouseDelta")
def _mouse_delta(L):
    L.m.write(L.arg(0), struct.pack("<i", 0))
    L.m.write(L.arg(1), struct.pack("<i", 0))


_PARTS = {"CGPoint": ("X", "Y"), "CGSize": ("Width", "Height"), "CGRect": ("X", "Y", "Width", "Height")}


@libc("CGPointCreateDictionaryRepresentation", "CGSizeCreateDictionaryRepresentation", "CGRectCreateDictionaryRepresentation")
def _geometry_dictionary(L):
    from .foundation import new_number, new_string
    from .foundation_collections import new_dictionary

    R = _R(L)
    keys = _PARTS[L.stub_kind[:7] if L.stub_kind[2] == "P" else L.stub_kind[:6]]
    L.ret(new_dictionary(R, [(new_string(R, k), new_number(R, R.d(i), "d")) for i, k in enumerate(keys)]))


@libc("CGPointMakeWithDictionaryRepresentation", "CGSizeMakeWithDictionaryRepresentation", "CGRectMakeWithDictionaryRepresentation")
def _geometry_from_dictionary(L):
    from .foundation import new_string

    R = _R(L)
    keys = _PARTS[L.stub_kind[:7] if L.stub_kind[2] == "P" else L.stub_kind[:6]]
    found = [R.send(L.arg(0), "objectForKey:", new_string(R, k)) for k in keys] if L.arg(0) else [0]
    if not all(found) or not L.arg(1):
        return L.ret(0)
    L.m.write(L.arg(1), struct.pack(f"<{len(keys)}d", *(R.send(n, "doubleValue", float_result=True) for n in found)))
    L.ret(1)


@libc("lgamma_r", "lgammaf_r")
def _lgamma_r(L):
    single = L.stub_kind == "lgammaf_r"
    x = struct.unpack("<f", struct.pack("<d", L.m.d(0))[:4])[0] if single else L.m.d(0)
    sign = -1 if x < 0 and x != math.floor(x) and math.floor(x) % 2 else 1
    try:
        value = math.lgamma(x)
    except ValueError:
        value = math.inf
    L.m.write(L.arg(0), struct.pack("<i", sign))
    L.m.set_d(0, struct.unpack("<d", struct.pack("<f", value) + b"\0" * 4)[0] if single else value)

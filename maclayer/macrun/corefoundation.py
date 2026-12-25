"""CoreFoundation for emulated programs, on top of maclayer's Foundation classes.

Apple bridges most CF types to Foundation ("toll-free"): a CFStringRef is an NSString *, a CFArrayRef
an NSArray *, a CFNumberRef an NSNumber *, and so on. So the CF calls here are messages to those
objects. Arrays, dictionaries and sets made with NULL callbacks hold raw values (pointers, integers)
rather than objects; they are marked so equality and hashing never treat a value as an object.
CFRunLoop runs on the GUI backend's timers, as NSRunLoop does; CFNotificationCenter's local center
is NSNotificationCenter's."""

from __future__ import annotations

import os
import struct
import time
import uuid as pyuuid
from typing import Optional, Tuple

from . import encodings as _encodings
from .foundation import (NOTIFICATION_HOOKS, bool_number, fill_error, from_python, new_array, new_number,
                         new_string, ns_format, py_str, py_value)
from .libsystem import libc
from .objc import Runtime, call_block, data_provider, host_class

for _n in ("__CFRunLoop", "__CFRunLoopTimer", "__CFRunLoopSource", "__CFRunLoopObserver", "__CFUUID",
           "__CFNotificationCenter", "__CFBundle", "__CFAllocator", "__CFMachPort", "__CFSocket", "__CFFileDescriptor"):
    host_class(_n, "NSObject")

REFERENCE = 978307200.0
# CFStringEncoding -> Python codec
_CF_ENCODINGS = {e.cf: e.codec for e in _encodings.TABLE if e.codec}


def _codec(encoding: int, default: str = "utf-8") -> str:
    return _CF_ENCODINGS.get(encoding & 0xFFFFFFFF, default)


MASK = 0xFFFFFFFFFFFFFFFF
NOT_FOUND = 0xFFFFFFFFFFFFFFFF          # kCFNotFound (-1)


def _R(L) -> Runtime:
    return L.m.objc


def _signed(v: int) -> int:
    v &= MASK
    return v - (1 << 64) if v >> 63 else v


def _ret_range(L, loc: int, length: int) -> None:
    L.ret(loc & MASK)
    L.m.set_x(1, length & MASK)


def _str(R: Runtime, obj: int) -> str:
    return py_str(R, obj) if obj else ""


def _utf16(s: str) -> bytes:
    return s.encode("utf-16-le", "surrogatepass")


def _from_utf16(b: bytes) -> str:
    return b.decode("utf-16-le", "surrogatepass")


def _sub16(s: str, loc: int, length: int) -> str:
    if s.isascii():                                       # a unit of UTF-16 is a character
        return s[loc:loc + length]
    return _from_utf16(_utf16(s)[2 * loc:2 * (loc + length)])


# ======================================================================= constant data

def _cell(R: Runtime, value: int) -> int:
    c = R.m.alloc_data(8)
    R.m.put_u64(c, value)
    return c


@data_provider("_kCFBooleanTrue")
def _k_true(R):
    return _cell(R, _boolean(R, True))


@data_provider("_kCFBooleanFalse")
def _k_false(R):
    return _cell(R, _boolean(R, False))


@data_provider("___kCFBooleanTrue")
def _bool_true_object(R):
    return _boolean(R, True)            # the object itself: @YES compiles to its address


@data_provider("___kCFBooleanFalse")
def _bool_false_object(R):
    return _boolean(R, False)


def _boolean(R: Runtime, v: bool) -> int:
    return bool_number(R, v)


@data_provider("_kCFNull")
def _k_null(R):
    return _cell(R, R.send(R.host("NSNull").addr, "null"))


@data_provider("_kCFAllocatorDefault", "_kCFAllocatorSystemDefault", "_kCFAllocatorMalloc", "_kCFAllocatorNull",
               "_kCFAllocatorMallocZone", "_kCFAllocatorUseContext")
def _k_allocator(R):
    return _cell(R, 0)


# callback tables: their addresses only tell "objects" (these) from NULL ("raw values")
@data_provider("_kCFTypeArrayCallBacks", "_kCFTypeDictionaryKeyCallBacks", "_kCFTypeDictionaryValueCallBacks",
               "_kCFCopyStringDictionaryKeyCallBacks", "_kCFTypeSetCallBacks", "_kCFCopyStringSetCallBacks",
               "_kCFTypeBagCallBacks")
def _k_callbacks(R):
    return R.m.alloc_data(48)


@data_provider("_kCFRunLoopDefaultMode", "_kCFRunLoopCommonModes")
def _k_modes(R):
    return _cell(R, new_string(R, "kCFRunLoopDefaultMode"))


@data_provider("_kCFPreferencesCurrentApplication", "_kCFPreferencesAnyApplication", "_kCFPreferencesCurrentUser",
               "_kCFPreferencesAnyUser", "_kCFPreferencesCurrentHost", "_kCFPreferencesAnyHost")
def _k_prefs(R):
    return _cell(R, new_string(R, "kCFPreferencesCurrentApplication"))


@data_provider("_kCFAbsoluteTimeIntervalSince1970")
def _k_1970(R):
    c = R.m.alloc_data(8)
    R.m.write(c, struct.pack("<d", REFERENCE))
    return c


# constants that are numbers: (format, value)
_NUMBERS = {"_NSBlack": ("d", 0.0), "_NSDarkGray": ("d", 1 / 3), "_NSLightGray": ("d", 2 / 3), "_NSWhite": ("d", 1.0),
            "_NSURLSessionTaskPriorityDefault": ("f", 0.5), "_NSURLSessionTaskPriorityLow": ("f", 0.25),
            "_NSURLSessionTaskPriorityHigh": ("f", 0.75), "_NSURLSessionTransferSizeUnknown": ("q", -1),
            "_NSUnderlineByWordMask": ("Q", 0x8000), "_NSSplitViewItemUnspecifiedDimension": ("d", -1.0),
            "_NSSplitViewControllerAutomaticDimension": ("d", -1.0)}


for _name, (_format, _value) in _NUMBERS.items():
    def _provide(R, _f=_format, _v=_value):
        c = R.m.alloc_data(8)
        R.m.write(c, struct.pack("<" + _f, _v))
        return c
    data_provider(_name)(_provide)


@data_provider("_kCFAbsoluteTimeIntervalSince1904")
def _k_1904(R):
    c = R.m.alloc_data(8)
    R.m.write(c, struct.pack("<d", 3061152000.0))
    return c


@data_provider("_kCFNumberPositiveInfinity", "_kCFNumberNegativeInfinity", "_kCFNumberNaN")
def _k_special_numbers(R):
    return _cell(R, new_number(R, float("inf"), "d"))


for _sym, _text in {"_kCFBundleIdentifierKey": "CFBundleIdentifier", "_kCFBundleNameKey": "CFBundleName",
                    "_kCFBundleVersionKey": "CFBundleVersion", "_kCFBundleExecutableKey": "CFBundleExecutable",
                    "_kCFBundleInfoDictionaryVersionKey": "CFBundleInfoDictionaryVersion",
                    "_kCFBundleLocalizationsKey": "CFBundleLocalizations",
                    "_kCFBundleDevelopmentRegionKey": "CFBundleDevelopmentRegion",
                    "_kCFErrorDomainPOSIX": "NSPOSIXErrorDomain", "_kCFErrorDomainOSStatus": "NSOSStatusErrorDomain",
                    "_kCFErrorDomainCocoa": "NSCocoaErrorDomain",
                    "_kCFErrorLocalizedDescriptionKey": "NSLocalizedDescription",
                    "_kCFErrorUnderlyingErrorKey": "NSUnderlyingError",
                    "_kCFLocaleIdentifier": "kCFLocaleIdentifierKey",
                    "_kCFURLIsDirectoryKey": "NSURLIsDirectoryKey", "_kCFURLNameKey": "NSURLNameKey",
                    "_kCFURLFileSizeKey": "NSURLFileSizeKey"}.items():
    data_provider(_sym)(lambda R, t=_text: _cell(R, new_string(R, t)))


# ======================================================================= types, retain/release

TYPE_IDS = [("NSString", 7), ("NSArray", 19), ("NSDictionary", 18), ("NSSet", 17), ("NSData", 20),
            ("NSDate", 42), ("NSURL", 29), ("NSNull", 16), ("NSTimeZone", 44), ("NSLocale", 40),
            ("NSError", 41), ("NSAttributedString", 62), ("NSCharacterSet", 25), ("NSTimer", 46),
            ("NSBundle", 31), ("__CFUUID", 33), ("__CFRunLoop", 43), ("__CFRunLoopTimer", 46),
            ("__CFRunLoopSource", 45), ("__CFRunLoopObserver", 47), ("__CFNotificationCenter", 49),
            ("__CFBundle", 31), ("__CFAllocator", 2)]
BOOLEAN_ID, NUMBER_ID = 21, 22


def type_id(R: Runtime, obj: int) -> int:
    if not obj:
        return 0
    if R.is_kind(obj, "NSNumber"):
        return BOOLEAN_ID if obj in R.data_cells.get("booleans", {}).values() else NUMBER_ID
    for name, tid in TYPE_IDS:
        if R.is_kind(obj, name):
            return tid
    return 1


@libc("CFGetTypeID")
def _cf_get_type(L):
    L.ret(type_id(_R(L), L.arg(0)))


for _fn, _tid in {"CFStringGetTypeID": 7, "CFArrayGetTypeID": 19, "CFDictionaryGetTypeID": 18, "CFSetGetTypeID": 17,
                  "CFDataGetTypeID": 20, "CFDateGetTypeID": 42, "CFURLGetTypeID": 29, "CFNullGetTypeID": 16,
                  "CFTimeZoneGetTypeID": 44, "CFLocaleGetTypeID": 40, "CFErrorGetTypeID": 41,
                  "CFAttributedStringGetTypeID": 62, "CFCharacterSetGetTypeID": 25, "CFBundleGetTypeID": 31,
                  "CFUUIDGetTypeID": 33, "CFRunLoopGetTypeID": 43, "CFRunLoopTimerGetTypeID": 46,
                  "CFRunLoopSourceGetTypeID": 45, "CFRunLoopObserverGetTypeID": 47, "CFBooleanGetTypeID": BOOLEAN_ID,
                  "CFNumberGetTypeID": NUMBER_ID, "CFNotificationCenterGetTypeID": 49,
                  "CFAllocatorGetTypeID": 2}.items():
    libc(_fn)(lambda L, t=_tid: L.ret(t))


@libc("CFRetain", "CFMakeCollectable", "CFAutorelease")
def _cf_retain(L):
    L.ret(L.arg(0))


@libc("CFRelease")
def _cf_release(L):
    pass


@libc("CFGetRetainCount")
def _cf_retain_count(L):
    L.ret(1)


@libc("CFEqual")
def _cf_equal(L):
    R = _R(L)
    a, b = L.arg(0), L.arg(1)
    if a == b:
        return L.ret(1)
    if not a or not b:
        return L.ret(0)
    L.ret(1 if R.send(a, "isEqual:", b) & 0xFF else 0)


@libc("CFHash")
def _cf_hash(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "hash") if L.arg(0) else 0)


@libc("CFCopyDescription", "CFCopyDebugDescription")
def _cf_description(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "description") if L.arg(0) else 0)


@libc("CFCopyTypeIDDescription")
def _cf_type_description(L):
    R = _R(L)
    names = {7: "CFString", 19: "CFArray", 18: "CFDictionary", 22: "CFNumber", 21: "CFBoolean", 20: "CFData"}
    L.ret(new_string(R, names.get(L.arg(0), "CFType")))


@libc("CFShow")
def _cf_show(L):
    R = _R(L)
    obj = L.arg(0)
    text = py_str(R, R.send(obj, "description")) if obj else "(null)"
    L.flush_all()
    L.err.write((text + "\n").encode("utf-8"))


@libc("CFAllocatorGetDefault")
def _cf_allocator_default(L):
    L.ret(0)


@libc("CFAllocatorAllocate")
def _cf_allocate(L):
    L.ret(L.malloc_(L.arg(1)))


@libc("CFAllocatorDeallocate")
def _cf_deallocate(L):
    if L.arg(1):
        L.free_(L.arg(1))


@libc("CFAllocatorReallocate")
def _cf_reallocate(L):
    old, size = L.arg(1), L.arg(2)
    new = L.malloc_(size)
    if old:
        n = min(size, L.alloc_sizes.get(old, size))
        L.m.write(new, L.m.read(old, n))
        L.free_(old)
    L.ret(new)


# ======================================================================= CFString

@libc("CFStringCreateWithCString", "CFStringCreateWithCStringNoCopy")
def _str_create_c(L):
    R = _R(L)
    if not L.arg(1):
        return L.ret(0)
    enc = _codec(L.arg(2))
    try:
        L.ret(new_string(R, L.s(1).decode(enc)))
    except (UnicodeDecodeError, LookupError):
        L.ret(0)


@libc("CFStringCreateWithBytes", "CFStringCreateWithBytesNoCopy")
def _str_create_bytes(L):
    R = _R(L)
    data = L.m.read(L.arg(1), L.arg(2)) if L.arg(2) else b""
    enc = _codec(L.arg(3))
    try:
        if enc.startswith("utf-16") and not enc.endswith(("le", "be")) and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            enc = "utf-16-le"
        L.ret(new_string(R, data.decode(enc)))
    except (UnicodeDecodeError, LookupError):
        L.ret(0)


@libc("CFStringCreateWithCharacters", "CFStringCreateWithCharactersNoCopy")
def _str_create_chars(L):
    R = _R(L)
    L.ret(new_string(R, _from_utf16(L.m.read(L.arg(1), 2 * L.arg(2))) if L.arg(2) else ""))


@libc("CFStringCreateWithFormat", "CFStringCreateWithFormatAndArguments")
def _str_create_format(L):
    R = _R(L)
    fmt = _str(R, L.arg(2))
    va = L.arg(3) if L.stub_kind == "CFStringCreateWithFormatAndArguments" else L.m.sp
    L.ret(new_string(R, ns_format(R, fmt, va)))


@libc("CFStringCreateCopy", "CFStringCreateMutableCopy")
def _str_copy(L):
    R = _R(L)
    src = L.arg(2) if L.stub_kind == "CFStringCreateMutableCopy" else L.arg(1)
    L.ret(new_string(R, _str(R, src), "NSMutableString" if L.stub_kind == "CFStringCreateMutableCopy" else "NSString"))


@libc("CFStringCreateMutable")
def _str_mutable(L):
    L.ret(new_string(_R(L), "", "NSMutableString"))


@libc("CFStringCreateWithSubstring")
def _str_substring(L):
    R = _R(L)
    L.ret(new_string(R, _sub16(_str(R, L.arg(1)), L.arg(2), L.arg(3))))


@libc("CFStringGetLength")
def _str_length(L):
    R = _R(L)
    L.ret(len(_utf16(_str(R, L.arg(0)))) // 2 if L.arg(0) else 0)


@libc("CFStringGetCharacterAtIndex")
def _str_char_at(L):
    R = _R(L)
    b = _utf16(_str(R, L.arg(0)))
    i = L.arg(1)
    L.ret(struct.unpack("<H", b[2 * i:2 * i + 2])[0] if 2 * i + 2 <= len(b) else 0)


@libc("CFStringGetCharacters")
def _str_get_chars(L):
    R = _R(L)
    b = _utf16(_str(R, L.arg(0)))[2 * L.arg(1):2 * (L.arg(1) + L.arg(2))]
    L.m.write(L.arg(3), b)


@libc("CFStringGetCString")
def _str_get_cstring(L):
    R = _R(L)
    if not L.arg(0) or not L.arg(1) or not L.arg(2):
        return L.ret(0)
    enc = _codec(L.arg(3))
    try:
        b = _str(R, L.arg(0)).encode(enc)
    except (UnicodeEncodeError, LookupError):
        return L.ret(0)
    if len(b) + 1 > L.arg(2):
        return L.ret(0)
    L.m.write(L.arg(1), b + b"\0")
    L.ret(1)


@libc("CFStringGetCStringPtr", "CFStringGetCharactersPtr")
def _str_get_ptr(L):
    L.ret(0)                       # allowed by the API: callers fall back to the copying calls


@libc("CFStringGetMaximumSizeForEncoding")
def _str_max_size(L):
    L.ret(L.arg(0) * 4)


@libc("CFStringGetMaximumSizeOfFileSystemRepresentation")
def _str_max_fs(L):
    R = _R(L)
    L.ret(len(_str(R, L.arg(0)).encode("utf-8")) * 3 + 1)


@libc("CFStringGetFileSystemRepresentation")
def _str_fs_rep(L):
    R = _R(L)
    b = _str(R, L.arg(0)).encode("utf-8")
    if len(b) + 1 > L.arg(2):
        return L.ret(0)
    L.m.write(L.arg(1), b + b"\0")
    L.ret(1)


@libc("CFStringCreateWithFileSystemRepresentation")
def _str_from_fs(L):
    R = _R(L)
    L.ret(new_string(R, L.s(1).decode("utf-8", "replace")) if L.arg(1) else 0)


def encoded(s: str, codec: str, loss: int, room: Optional[int]) -> Tuple[bytes, int]:
    """As much of a string as can be encoded and fits: (the bytes, how many UTF-16 units of the string they are).
    loss: the byte that stands for what the encoding does not have; 0: stop there. room None: no limit."""
    try:
        whole = s.encode(codec)
        if room is None or len(whole) <= room:
            return whole, len(s) if s.isascii() else len(_utf16(s)) // 2
    except (UnicodeEncodeError, LookupError):
        pass
    out, units = bytearray(), 0
    for ch in s:
        try:
            piece = ch.encode(codec)
        except (UnicodeEncodeError, LookupError):
            if not loss:
                break
            piece = bytes([loss])
        if room is not None and len(out) + len(piece) > room:
            break
        out += piece
        units += 1 if ch < "\U00010000" else 2
    return bytes(out), units


@libc("CFStringGetBytes")
def _str_get_bytes(L):
    # (string, range loc, range len, encoding, lossByte, isExternal, buffer, maxBufLen, usedBufLen*)
    R = _R(L)
    s = _sub16(_str(R, L.arg(0)), L.arg(1), L.arg(2))
    enc = _codec(L.arg(3))
    loss = L.arg(4) & 0xFF
    buf, cap, used_ptr = L.arg(6), L.arg(7), L.m.u64(L.m.sp)
    out, used_chars = encoded(s, enc, loss, cap if buf else None)
    if buf:
        L.m.write(buf, out)
    if used_ptr:
        L.m.put_u64(used_ptr, len(out))
    L.ret(used_chars)


@libc("CFStringCompare", "CFStringCompareWithOptions", "CFStringCompareWithOptionsAndLocale")
def _str_compare(L):
    R = _R(L)
    a, b = _str(R, L.arg(0)), _str(R, L.arg(1))
    opts = L.arg(2) if L.stub_kind == "CFStringCompare" else L.arg(4)
    if L.stub_kind != "CFStringCompare":
        a = _sub16(a, L.arg(2), L.arg(3))
        opts = L.arg(4)
    if opts & 1:                                  # kCFCompareCaseInsensitive
        a, b = a.casefold(), b.casefold()
    if opts & 64:                                 # kCFCompareNumerically
        import re

        def key(s):
            return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", s) if p]
        ka, kb = key(a), key(b)
        L.ret(((ka > kb) - (ka < kb)) & MASK)
        return
    L.ret(((a > b) - (a < b)) & MASK)


def _find(L, s: str, needle: str, opts: int, start: int = 0, length: Optional[int] = None) -> None:
    hay = _sub16(s, start, length if length is not None else len(_utf16(s)) // 2 - start)
    h, n = (hay.casefold(), needle.casefold()) if opts & 1 else (hay, needle)
    if opts & 8:                                  # kCFCompareAnchored
        hit = 0 if (not opts & 4 and h.startswith(n)) else (len(h) - len(n) if opts & 4 and h.endswith(n) else -1)
    else:
        hit = h.rfind(n) if opts & 4 else h.find(n)   # kCFCompareBackwards
    if hit < 0 or not needle:
        return _ret_range(L, NOT_FOUND, 0)
    loc = start + len(_utf16(hay[:hit])) // 2
    _ret_range(L, loc, len(_utf16(needle)) // 2)


@libc("CFStringFind")
def _str_find(L):
    R = _R(L)
    _find(L, _str(R, L.arg(0)), _str(R, L.arg(1)), L.arg(2))


@libc("CFStringFindWithOptions", "CFStringFindWithOptionsAndLocale")
def _str_find_options(L):
    # (string, find, range loc, range len, options, [locale,] CFRange *result) -> Boolean
    R = _R(L)
    s, needle = _str(R, L.arg(0)), _str(R, L.arg(1))
    result_ptr = L.arg(6) if L.stub_kind.endswith("Locale") else L.arg(5)
    _find(L, s, needle, L.arg(4), L.arg(2), L.arg(3))
    loc, length = L.m.x(0), L.m.x(1)
    found = loc != NOT_FOUND
    if found and result_ptr:
        L.m.put_u64(result_ptr, loc)
        L.m.put_u64(result_ptr + 8, length)
    L.ret(1 if found else 0)


@libc("CFStringHasPrefix", "CFStringHasSuffix")
def _str_affix(L):
    R = _R(L)
    s, a = _str(R, L.arg(0)), _str(R, L.arg(1))
    L.ret(1 if (s.startswith(a) if L.stub_kind == "CFStringHasPrefix" else s.endswith(a)) else 0)


@libc("CFStringCreateArrayBySeparatingStrings")
def _str_split(L):
    R = _R(L)
    sep = _str(R, L.arg(2))
    parts = _str(R, L.arg(1)).split(sep) if sep else [_str(R, L.arg(1))]
    L.ret(new_array(R, [new_string(R, p) for p in parts]))


@libc("CFStringCreateByCombiningStrings")
def _str_join(L):
    R = _R(L)
    from .foundation_collections import _items

    L.ret(new_string(R, _str(R, L.arg(2)).join(_str(R, o) for o in _items(R, L.arg(1)))))


def _mutate(R: Runtime, obj: int, text: str) -> None:
    R.send(obj, "setString:", new_string(R, text))


@libc("CFStringAppend")
def _str_append(L):
    R = _R(L)
    _mutate(R, L.arg(0), _str(R, L.arg(0)) + _str(R, L.arg(1)))


@libc("CFStringAppendCString")
def _str_append_c(L):
    R = _R(L)
    enc = _codec(L.arg(2))
    _mutate(R, L.arg(0), _str(R, L.arg(0)) + L.s(1).decode(enc, "replace"))


@libc("CFStringAppendCharacters")
def _str_append_chars(L):
    R = _R(L)
    _mutate(R, L.arg(0), _str(R, L.arg(0)) + _from_utf16(L.m.read(L.arg(1), 2 * L.arg(2))))


@libc("CFStringAppendFormat", "CFStringAppendFormatAndArguments")
def _str_append_format(L):
    R = _R(L)
    va = L.arg(3) if L.stub_kind.endswith("Arguments") else L.m.sp
    _mutate(R, L.arg(0), _str(R, L.arg(0)) + ns_format(R, _str(R, L.arg(2)), va))


@libc("CFStringReplace")
def _str_replace(L):
    R = _R(L)
    b = _utf16(_str(R, L.arg(0)))
    loc, length = L.arg(1), L.arg(2)
    _mutate(R, L.arg(0), _from_utf16(b[:2 * loc] + _utf16(_str(R, L.arg(3))) + b[2 * (loc + length):]))


@libc("CFStringReplaceAll", "CFStringSetValue")
def _str_replace_all(L):
    R = _R(L)
    _mutate(R, L.arg(0), _str(R, L.arg(1)))


@libc("CFStringInsert")
def _str_insert(L):
    R = _R(L)
    b = _utf16(_str(R, L.arg(0)))
    _mutate(R, L.arg(0), _from_utf16(b[:2 * L.arg(1)] + _utf16(_str(R, L.arg(2))) + b[2 * L.arg(1):]))


@libc("CFStringDelete")
def _str_delete(L):
    R = _R(L)
    b = _utf16(_str(R, L.arg(0)))
    _mutate(R, L.arg(0), _from_utf16(b[:2 * L.arg(1)] + b[2 * (L.arg(1) + L.arg(2)):]))


@libc("CFStringFindAndReplace")
def _str_find_replace(L):
    # (string, find, replace, range loc, range len, options) -> count
    R = _R(L)
    s, find, repl = _str(R, L.arg(0)), _str(R, L.arg(1)), _str(R, L.arg(2))
    if not find:
        return L.ret(0)
    n = s.count(find)
    _mutate(R, L.arg(0), s.replace(find, repl))
    L.ret(n)


@libc("CFStringTrim")
def _str_trim(L):
    R = _R(L)
    s, t = _str(R, L.arg(0)), _str(R, L.arg(1))
    while t and s.startswith(t):
        s = s[len(t):]
    while t and s.endswith(t):
        s = s[:-len(t)]
    _mutate(R, L.arg(0), s)


@libc("CFStringTrimWhitespace")
def _str_trim_ws(L):
    R = _R(L)
    _mutate(R, L.arg(0), _str(R, L.arg(0)).strip())


@libc("CFStringLowercase", "CFStringUppercase", "CFStringCapitalize")
def _str_case(L):
    R = _R(L)
    s = _str(R, L.arg(0))
    _mutate(R, L.arg(0), {"CFStringLowercase": s.lower(), "CFStringUppercase": s.upper(),
                          "CFStringCapitalize": s.title()}[L.stub_kind])


@libc("CFStringGetIntValue")
def _str_int(L):
    R = _R(L)
    import re

    m = re.match(r"\s*([+-]?\d+)", _str(R, L.arg(0)))
    L.ret((int(m.group(1)) if m else 0) & 0xFFFFFFFF)


@libc("CFStringGetDoubleValue")
def _str_double(L):
    R = _R(L)
    import re

    m = re.match(r"\s*([+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?)", _str(R, L.arg(0)))
    L.m.set_d(0, float(m.group(1)) if m else 0.0)


@libc("CFStringGetSystemEncoding", "CFStringGetFastestEncoding", "CFStringGetSmallestEncoding")
def _str_system_encoding(L):
    L.ret(0x08000100)                              # kCFStringEncodingUTF8


@libc("CFStringGetMostCompatibleMacStringEncoding")
def _mac_encoding(L):
    """The Mac encoding for the letters of another one."""
    known = {0x0201: 0, 0x0500: 0, 0x0600: 0, 0x0100: 0x7E, 0x08000100: 0x7E, 0x0501: 29, 0x0202: 29, 0x0502: 7, 0x0205: 7, 0x0503: 6,
             0x0207: 6, 0x0504: 35, 0x0209: 35, 0x0505: 5, 0x0208: 5, 0x0506: 4, 0x0206: 4, 0x0420: 1, 0x0A01: 1, 0x0920: 1, 0x0820: 1,
             0x0421: 25, 0x0631: 25, 0x0930: 25, 0x0632: 25, 0x0422: 3, 0x0940: 3, 0x0423: 2, 0x0A03: 2, 0x0A02: 7}
    e = L.arg(0) & 0xFFFFFFFF
    L.ret(e if e < 0x100 else known.get(e, 0))


@libc("CFXMLCreateStringByEscapingEntities", "CFXMLCreateStringByUnescapingEntities")
def _xml_entities(L):
    import re

    R = _R(L)
    text = py_str(R, L.arg(1))
    names = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
    if L.stub_kind.endswith("UnescapingEntities"):
        def plain(m):
            if m[1].startswith("#"):
                return chr(int(m[1][2:], 16) if m[1][1] in "xX" else int(m[1][1:]))
            return names.get(m[1], m[0])
        return L.ret(new_string(R, re.sub(r"&(#[0-9]+|#[xX][0-9a-fA-F]+|\w+);", plain, text)))
    L.ret(new_string(R, re.sub("[&<>\"']", lambda m: "&" + next(k for k, v in names.items() if v == m[0]) + ";", text)))


@libc("CFStringConvertEncodingToNSStringEncoding")
def _str_enc_to_ns(L):
    L.ret(_encodings.ns_from_cf(L.arg(0)))


@libc("CFStringConvertNSStringEncodingToEncoding")
def _str_ns_to_enc(L):
    L.ret(_encodings.cf_from_ns(L.arg(0)))


@libc("CFStringConvertEncodingToIANACharSetName")
def _str_iana(L):
    R = _R(L)
    e = _encodings.BY_CF.get(L.arg(0) & 0xFFFFFFFF)
    L.ret(new_string(R, e.iana) if e and e.iana else 0)


@libc("CFStringConvertIANACharSetNameToEncoding")
def _str_from_iana(L):
    R = _R(L)
    n = _str(R, L.arg(0)).lower()
    e = _encodings.BY_IANA.get({"utf8": "utf-8", "latin1": "iso-8859-1", "ascii": "us-ascii",
                                "sjis": "shift_jis", "x-sjis": "shift_jis"}.get(n, n))
    L.ret(e.cf if e else _encodings.INVALID)


@libc("CFStringConvertEncodingToWindowsCodepage")
def _str_to_codepage(L):
    e = _encodings.BY_CF.get(L.arg(0) & 0xFFFFFFFF)
    cp = {"utf-8": 65001, "utf-16-le": 1200, "utf-16-be": 1201, "ascii": 20127, "latin-1": 28591,
          "mac_roman": 10000, "shift_jis": 932, "euc_jp": 20932}.get(e.codec if e else "", 0)
    if not cp and e and e.codec and e.codec.startswith("cp") and e.codec[2:].isdigit():
        cp = int(e.codec[2:])
    L.ret(cp or _encodings.INVALID)


@libc("CFStringGetListOfAvailableEncodings")
def _str_available_encodings(L):
    R = _R(L)
    cells = R.data_cells.setdefault("cf-encodings", {})
    if "list" not in cells:
        import struct
        vals = _encodings.available_cf() + [_encodings.INVALID]
        p = L.m.libc.malloc_(4 * len(vals))
        L.m.write(p, struct.pack(f"<{len(vals)}I", *vals))
        cells["list"] = p
    L.ret(cells["list"])


@libc("CFStringIsEncodingAvailable")
def _str_enc_available(L):
    L.ret(1 if (L.arg(0) & 0xFFFFFFFF) in _encodings.BY_CF else 0)


# ======================================================================= arrays, dictionaries, sets

def _is_raw(R: Runtime, obj: int) -> bool:
    return bool(R.state.get(("cf-raw", obj)))


def _key(R: Runtime, coll: int, k: int):
    return ("raw", k) if _is_raw(R, coll) else py_value(R, k)


@libc("CFArrayCreate")
def _arr_create(L):
    R = _R(L)
    items = [L.m.u64(L.arg(1) + 8 * i) for i in range(L.arg(2))]
    arr = new_array(R, items)
    if not L.arg(3):
        R.state[("cf-raw", arr)] = True
    L.ret(arr)


@libc("CFArrayCreateMutable")
def _arr_create_mutable(L):
    R = _R(L)
    arr = new_array(R, [], True)
    if not L.arg(2):
        R.state[("cf-raw", arr)] = True
    L.ret(arr)


@libc("CFArrayCreateCopy", "CFArrayCreateMutableCopy")
def _arr_copy(L):
    R = _R(L)
    from .foundation_collections import _items

    src = L.arg(2) if L.stub_kind == "CFArrayCreateMutableCopy" else L.arg(1)
    arr = new_array(R, _items(R, src), L.stub_kind == "CFArrayCreateMutableCopy")
    if _is_raw(R, src):
        R.state[("cf-raw", arr)] = True
    L.ret(arr)


def _list(R: Runtime, obj: int) -> list:
    v = R.state.get(obj)
    if not isinstance(v, list):
        from .foundation_collections import _items

        R.state[obj] = list(_items(R, obj))
        v = R.state[obj]
    return v


@libc("CFArrayGetCount")
def _arr_count(L):
    R = _R(L)
    L.ret(len(_list(R, L.arg(0))) if L.arg(0) else 0)


@libc("CFArrayGetValueAtIndex")
def _arr_at(L):
    R = _R(L)
    lst = _list(R, L.arg(0)) if L.arg(0) else []
    L.ret(lst[L.arg(1)] if L.arg(1) < len(lst) else 0)


@libc("CFArrayGetValues")
def _arr_values(L):
    R = _R(L)
    for i, v in enumerate(_list(R, L.arg(0))[L.arg(1):L.arg(1) + L.arg(2)]):
        L.m.put_u64(L.arg(3) + 8 * i, v)


def _same(R: Runtime, coll: int, a: int, b: int) -> bool:
    if a == b:
        return True
    if _is_raw(R, coll) or not a or not b:
        return False
    return bool(R.send(a, "isEqual:", b) & 0xFF)


@libc("CFArrayContainsValue", "CFArrayGetFirstIndexOfValue", "CFArrayGetLastIndexOfValue",
      "CFArrayGetCountOfValue")
def _arr_search(L):
    R = _R(L)
    lst = _list(R, L.arg(0))
    lo, n, v = L.arg(1), L.arg(2), L.arg(3)
    idx = [i for i in range(lo, min(len(lst), lo + n)) if _same(R, L.arg(0), lst[i], v)]
    if L.stub_kind == "CFArrayContainsValue":
        L.ret(1 if idx else 0)
    elif L.stub_kind == "CFArrayGetCountOfValue":
        L.ret(len(idx))
    else:
        L.ret((idx[0] if L.stub_kind == "CFArrayGetFirstIndexOfValue" else idx[-1]) if idx else NOT_FOUND)


@libc("CFArrayAppendValue")
def _arr_append(L):
    _list(_R(L), L.arg(0)).append(L.arg(1))


@libc("CFArrayInsertValueAtIndex")
def _arr_insert(L):
    _list(_R(L), L.arg(0)).insert(L.arg(1), L.arg(2))


@libc("CFArraySetValueAtIndex")
def _arr_set(L):
    lst = _list(_R(L), L.arg(0))
    if L.arg(1) < len(lst):
        lst[L.arg(1)] = L.arg(2)
    elif L.arg(1) == len(lst):
        lst.append(L.arg(2))


@libc("CFArrayRemoveValueAtIndex")
def _arr_remove(L):
    lst = _list(_R(L), L.arg(0))
    if L.arg(1) < len(lst):
        del lst[L.arg(1)]


@libc("CFArrayRemoveAllValues")
def _arr_clear(L):
    _list(_R(L), L.arg(0)).clear()


@libc("CFArrayAppendArray")
def _arr_append_array(L):
    R = _R(L)
    _list(R, L.arg(0)).extend(_list(R, L.arg(1))[L.arg(2):L.arg(2) + L.arg(3)])


@libc("CFArrayExchangeValuesAtIndices")
def _arr_exchange(L):
    lst = _list(_R(L), L.arg(0))
    a, b = L.arg(1), L.arg(2)
    lst[a], lst[b] = lst[b], lst[a]


@libc("CFArrayReplaceValues")
def _arr_replace(L):
    lst = _list(_R(L), L.arg(0))
    new = [L.m.u64(L.arg(3) + 8 * i) for i in range(L.arg(4))]
    lst[L.arg(1):L.arg(1) + L.arg(2)] = new


@libc("CFArraySortValues")
def _arr_sort(L):
    import functools

    lst = _list(_R(L), L.arg(0))
    lo, n, fn, ctx = L.arg(1), L.arg(2), L.arg(3), L.arg(4)
    part = sorted(lst[lo:lo + n], key=functools.cmp_to_key(lambda a, b: _signed(L.m.call(fn, a, b, ctx))))
    lst[lo:lo + n] = part


@libc("CFArrayApplyFunction")
def _arr_apply(L):
    lst = list(_list(_R(L), L.arg(0)))
    for v in lst[L.arg(1):L.arg(1) + L.arg(2)]:
        L.m.call(L.arg(3), v, L.arg(4))


@libc("CFArrayBSearchValues")
def _arr_bsearch(L):
    lst = _list(_R(L), L.arg(0))
    lo, hi = L.arg(1), L.arg(1) + L.arg(2)
    v, fn, ctx = L.arg(3), L.arg(4), L.arg(5)
    while lo < hi:
        mid = (lo + hi) // 2
        if _signed(L.m.call(fn, lst[mid], v, ctx)) < 0:
            lo = mid + 1
        else:
            hi = mid
    L.ret(lo)


def _entries(R: Runtime, obj: int) -> dict:
    v = R.state.get(obj)
    if not isinstance(v, dict):
        R.state[obj] = {}
        v = R.state[obj]
    return v


def _new_dict(R: Runtime, mutable: bool, raw: bool) -> int:
    d = R.alloc(R.host("NSMutableDictionary" if mutable else "NSDictionary"))
    R.state[d] = {}
    if raw:
        R.state[("cf-raw", d)] = True
    return d


@libc("CFDictionaryCreate")
def _dict_create(L):
    # (allocator, keys, values, count, keyCallBacks, valueCallBacks)
    R = _R(L)
    d = _new_dict(R, False, not L.arg(4))
    e = _entries(R, d)
    for i in range(L.arg(3)):
        k, v = L.m.u64(L.arg(1) + 8 * i), L.m.u64(L.arg(2) + 8 * i)
        e[_key(R, d, k)] = (k, v)
    L.ret(d)


@libc("CFDictionaryCreateMutable")
def _dict_create_mutable(L):
    R = _R(L)
    L.ret(_new_dict(R, True, not L.arg(2)))


@libc("CFDictionaryCreateCopy", "CFDictionaryCreateMutableCopy")
def _dict_copy(L):
    R = _R(L)
    src = L.arg(2) if L.stub_kind == "CFDictionaryCreateMutableCopy" else L.arg(1)
    d = _new_dict(R, L.stub_kind == "CFDictionaryCreateMutableCopy", _is_raw(R, src))
    _entries(R, d).update(_entries(R, src) if src else {})
    L.ret(d)


@libc("CFDictionaryGetCount")
def _dict_count(L):
    R = _R(L)
    L.ret(len(_entries(R, L.arg(0))) if L.arg(0) else 0)


@libc("CFDictionaryGetValue")
def _dict_get(L):
    R = _R(L)
    if not L.arg(0) or (not L.arg(1) and not _is_raw(R, L.arg(0))):
        return L.ret(0)
    hit = _entries(R, L.arg(0)).get(_key(R, L.arg(0), L.arg(1)))
    L.ret(hit[1] if hit else 0)


@libc("CFDictionaryGetValueIfPresent")
def _dict_get_if(L):
    R = _R(L)
    if not L.arg(0):
        return L.ret(0)
    hit = _entries(R, L.arg(0)).get(_key(R, L.arg(0), L.arg(1)))
    if hit and L.arg(2):
        L.m.put_u64(L.arg(2), hit[1])
    L.ret(1 if hit else 0)


@libc("CFDictionaryContainsKey")
def _dict_contains_key(L):
    R = _R(L)
    L.ret(1 if L.arg(0) and _key(R, L.arg(0), L.arg(1)) in _entries(R, L.arg(0)) else 0)


@libc("CFDictionaryContainsValue")
def _dict_contains_value(L):
    R = _R(L)
    d = L.arg(0)
    L.ret(1 if d and any(_same(R, d, v, L.arg(1)) for _k, v in _entries(R, d).values()) else 0)


@libc("CFDictionarySetValue", "CFDictionaryAddValue", "CFDictionaryReplaceValue")
def _dict_set(L):
    R = _R(L)
    d, k, v = L.arg(0), L.arg(1), L.arg(2)
    e = _entries(R, d)
    key = _key(R, d, k)
    if (L.stub_kind == "CFDictionaryAddValue" and key in e) or (L.stub_kind == "CFDictionaryReplaceValue"
                                                                  and key not in e):
        return
    if not _is_raw(R, d) and py_value(R, k)[0] == "s" and key not in e:
        k = R.send(k, "copy") or k
    e[key] = (k, v)


@libc("CFDictionaryRemoveValue")
def _dict_remove(L):
    R = _R(L)
    _entries(R, L.arg(0)).pop(_key(R, L.arg(0), L.arg(1)), None)


@libc("CFDictionaryRemoveAllValues")
def _dict_clear(L):
    _entries(_R(L), L.arg(0)).clear()


@libc("CFDictionaryGetKeysAndValues")
def _dict_keys_values(L):
    R = _R(L)
    for i, (k, v) in enumerate(list(_entries(R, L.arg(0)).values())):
        if L.arg(1):
            L.m.put_u64(L.arg(1) + 8 * i, k)
        if L.arg(2):
            L.m.put_u64(L.arg(2) + 8 * i, v)


@libc("CFDictionaryApplyFunction")
def _dict_apply(L):
    R = _R(L)
    for k, v in list(_entries(R, L.arg(0)).values()):
        L.m.call(L.arg(1), k, v, L.arg(2))


def _set_dict(R: Runtime, obj: int) -> dict:
    v = R.state.get(obj)
    if not isinstance(v, dict):
        R.state[obj] = {}
        v = R.state[obj]
    return v


@libc("CFSetCreate", "CFSetCreateMutable")
def _set_create(L):
    R = _R(L)
    mutable = L.stub_kind == "CFSetCreateMutable"
    s = R.alloc(R.host("NSMutableSet" if mutable else "NSSet"))
    R.state[s] = {}
    if not (L.arg(2) if mutable else L.arg(3)):
        R.state[("cf-raw", s)] = True
    if not mutable:
        for i in range(L.arg(2)):
            v = L.m.u64(L.arg(1) + 8 * i)
            _set_dict(R, s).setdefault(_key(R, s, v), v)
    L.ret(s)


@libc("CFSetCreateCopy", "CFSetCreateMutableCopy")
def _set_copy(L):
    R = _R(L)
    mutable = L.stub_kind == "CFSetCreateMutableCopy"
    src = L.arg(2) if mutable else L.arg(1)
    s = R.alloc(R.host("NSMutableSet" if mutable else "NSSet"))
    R.state[s] = dict(_set_dict(R, src))
    if _is_raw(R, src):
        R.state[("cf-raw", s)] = True
    L.ret(s)


@libc("CFSetGetCount")
def _set_count(L):
    L.ret(len(_set_dict(_R(L), L.arg(0))) if L.arg(0) else 0)


@libc("CFSetContainsValue")
def _set_contains(L):
    R = _R(L)
    L.ret(1 if _key(R, L.arg(0), L.arg(1)) in _set_dict(R, L.arg(0)) else 0)


@libc("CFSetGetValue")
def _set_get(L):
    R = _R(L)
    L.ret(_set_dict(R, L.arg(0)).get(_key(R, L.arg(0), L.arg(1)), 0))


@libc("CFSetAddValue", "CFSetSetValue")
def _set_add(L):
    R = _R(L)
    _set_dict(R, L.arg(0)).setdefault(_key(R, L.arg(0), L.arg(1)), L.arg(1))


@libc("CFSetRemoveValue")
def _set_remove(L):
    R = _R(L)
    _set_dict(R, L.arg(0)).pop(_key(R, L.arg(0), L.arg(1)), None)


@libc("CFSetRemoveAllValues")
def _set_clear(L):
    _set_dict(_R(L), L.arg(0)).clear()


@libc("CFSetGetValues")
def _set_values(L):
    R = _R(L)
    for i, v in enumerate(_set_dict(R, L.arg(0)).values()):
        L.m.put_u64(L.arg(1) + 8 * i, v)


@libc("CFSetApplyFunction")
def _set_apply(L):
    R = _R(L)
    for v in list(_set_dict(R, L.arg(0)).values()):
        L.m.call(L.arg(1), v, L.arg(2))


# ======================================================================= numbers, booleans

_NUMBER_TYPES = {1: ("<b", "c"), 2: ("<h", "s"), 3: ("<i", "i"), 4: ("<q", "q"), 5: ("<f", "f"), 6: ("<d", "d"),
                 7: ("<b", "c"), 8: ("<h", "s"), 9: ("<i", "i"), 10: ("<q", "q"), 11: ("<q", "q"),
                 12: ("<f", "f"), 13: ("<d", "d"), 14: ("<q", "q"), 15: ("<q", "q"), 16: ("<d", "d")}
_KIND_TYPE = {"c": 7, "C": 7, "B": 7, "s": 8, "S": 8, "i": 9, "I": 9, "l": 10, "L": 10, "q": 11, "Q": 11,
              "f": 12, "d": 13}


@libc("CFNumberCreate")
def _num_create(L):
    R = _R(L)
    fmt, kind = _NUMBER_TYPES.get(L.arg(1) & 0xFFFF, ("<q", "q"))
    if not L.arg(2):
        return L.ret(0)
    v = struct.unpack(fmt, L.m.read(L.arg(2), struct.calcsize(fmt)))[0]
    L.ret(new_number(R, v, kind))


def _num_value(R: Runtime, obj: int):
    st = R.state.get(obj)
    if isinstance(st, tuple) and st:
        return st[0]
    return R.send(obj, "doubleValue", float_result=True)


@libc("CFNumberGetValue")
def _num_get(L):
    R = _R(L)
    fmt, _kind = _NUMBER_TYPES.get(L.arg(1) & 0xFFFF, ("<q", "q"))
    v = _num_value(R, L.arg(0)) if L.arg(0) else 0
    exact = True
    if fmt in ("<f", "<d"):
        out = float(v)
    else:
        out = int(v)
        exact = out == v
        bits = 8 * struct.calcsize(fmt)
        lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
        if not lo <= out <= hi:
            out, exact = max(lo, min(hi, out)), False
    if L.arg(2):
        L.m.write(L.arg(2), struct.pack(fmt, out))
    L.ret(1 if exact else 0)


@libc("CFNumberGetType")
def _num_type(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    kind = st[1] if isinstance(st, tuple) and len(st) > 1 else "q"
    L.ret({"c": 1, "s": 2, "i": 3, "q": 4, "l": 4, "f": 5, "d": 6}.get(kind, 4))


@libc("CFNumberGetByteSize")
def _num_size(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    kind = st[1] if isinstance(st, tuple) and len(st) > 1 else "q"
    L.ret({"c": 1, "C": 1, "B": 1, "s": 2, "S": 2, "i": 4, "I": 4, "f": 4}.get(kind, 8))


@libc("CFNumberIsFloatType")
def _num_is_float(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    L.ret(1 if isinstance(st, tuple) and len(st) > 1 and st[1] in ("f", "d") else 0)


@libc("CFNumberCompare")
def _num_compare(L):
    R = _R(L)
    a, b = _num_value(R, L.arg(0)), _num_value(R, L.arg(1))
    L.ret(((a > b) - (a < b)) & MASK)


@libc("CFBooleanGetValue")
def _bool_get(L):
    R = _R(L)
    L.ret(1 if L.arg(0) and _num_value(R, L.arg(0)) else 0)


# ======================================================================= data

@libc("CFDataCreate", "CFDataCreateWithBytesNoCopy")
def _data_create(L):
    from .foundation_extras import new_data

    R = _R(L)
    L.ret(new_data(R, L.m.read(L.arg(1), L.arg(2)) if L.arg(2) else b""))


@libc("CFDataCreateMutable")
def _data_create_mutable(L):
    from .foundation_extras import new_data

    L.ret(new_data(_R(L), b"", True))


@libc("CFDataCreateCopy", "CFDataCreateMutableCopy")
def _data_copy(L):
    from .foundation_extras import data_bytes, new_data

    R = _R(L)
    mutable = L.stub_kind == "CFDataCreateMutableCopy"
    src = L.arg(2) if mutable else L.arg(1)
    L.ret(new_data(R, data_bytes(R, src) if src else b"", mutable))


@libc("CFDataGetLength")
def _data_length(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "length") if L.arg(0) else 0)


@libc("CFDataGetBytePtr", "CFDataGetMutableBytePtr")
def _data_ptr(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "mutableBytes" if L.stub_kind == "CFDataGetMutableBytePtr" else "bytes")
          if L.arg(0) else 0)


@libc("CFDataGetBytes")
def _data_get_bytes(L):
    from .foundation_extras import data_bytes

    R = _R(L)
    L.m.write(L.arg(3), data_bytes(R, L.arg(0))[L.arg(1):L.arg(1) + L.arg(2)])


@libc("CFDataAppendBytes")
def _data_append(L):
    R = _R(L)
    R.send(L.arg(0), "appendBytes:length:", L.arg(1), L.arg(2))


@libc("CFDataSetLength")
def _data_set_length(L):
    R = _R(L)
    R.send(L.arg(0), "setLength:", L.arg(1))


@libc("CFDataIncreaseLength")
def _data_increase(L):
    R = _R(L)
    R.send(L.arg(0), "increaseLengthBy:", L.arg(1))


@libc("CFDataReplaceBytes")
def _data_replace(L):
    R = _R(L)
    R.send(L.arg(0), "replaceBytesInRange:withBytes:length:", L.arg(1), L.arg(2), L.arg(3), L.arg(4))


@libc("CFDataDeleteBytes")
def _data_delete(L):
    R = _R(L)
    R.send(L.arg(0), "replaceBytesInRange:withBytes:length:", L.arg(1), L.arg(2), 0, 0)


# ======================================================================= dates and time

@libc("CFAbsoluteTimeGetCurrent")
def _abs_now(L):
    L.m.set_d(0, time.time() - REFERENCE)


@libc("CFDateCreate")
def _date_create(L):
    from .foundation_time import new_date

    L.ret(new_date(_R(L), L.m.d(0) + REFERENCE))


@libc("CFDateGetAbsoluteTime")
def _date_abs(L):
    from .foundation_time import date_value

    L.m.set_d(0, date_value(_R(L), L.arg(0)) - REFERENCE)


@libc("CFDateCompare")
def _date_compare(L):
    from .foundation_time import date_value

    R = _R(L)
    a, b = date_value(R, L.arg(0)), date_value(R, L.arg(1))
    L.ret(((a > b) - (a < b)) & MASK)


@libc("CFDateGetTimeIntervalSinceDate")
def _date_since(L):
    from .foundation_time import date_value

    R = _R(L)
    L.m.set_d(0, date_value(R, L.arg(0)) - date_value(R, L.arg(1)))


@libc("CFTimeZoneCopySystem", "CFTimeZoneCopyDefault")
def _tz_system(L):
    R = _R(L)
    L.ret(R.send(R.host("NSTimeZone").addr, "localTimeZone"))


@libc("CFTimeZoneCreateWithName")
def _tz_named(L):
    R = _R(L)
    L.ret(R.send(R.host("NSTimeZone").addr, "timeZoneWithName:", L.arg(1)))


@libc("CFTimeZoneCreateWithTimeIntervalFromGMT")
def _tz_offset(L):
    R = _R(L)
    L.ret(R.send(R.host("NSTimeZone").addr, "timeZoneForSecondsFromGMT:", int(L.m.d(0)) & MASK))


@libc("CFTimeZoneGetName")
def _tz_name(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "name"))


@libc("CFTimeZoneGetSecondsFromGMT")
def _tz_seconds(L):
    from .foundation_time import new_date

    R = _R(L)
    secs = _signed(R.send(L.arg(0), "secondsFromGMTForDate:", new_date(R, L.m.d(0) + REFERENCE)))
    L.m.set_d(0, float(secs))


@libc("CFLocaleCopyCurrent")
def _locale_current(L):
    R = _R(L)
    L.ret(R.send(R.host("NSLocale").addr, "currentLocale"))


@libc("CFLocaleCreate")
def _locale_create(L):
    R = _R(L)
    L.ret(R.send(R.host("NSLocale").addr, "localeWithLocaleIdentifier:", L.arg(1)))


@libc("CFLocaleGetIdentifier")
def _locale_id(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "localeIdentifier") if L.arg(0) else 0)


@libc("CFLocaleGetValue")
def _locale_value(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "objectForKey:", L.arg(1)) if L.arg(0) else 0)


@libc("CFLocaleGetSystem")
def _locale_system(L):
    R = _R(L)
    L.ret(R.send(R.host("NSLocale").addr, "systemLocale"))


# ======================================================================= URLs

def _url(R: Runtime, text: str) -> int:
    from .foundation_extras import new_url

    return new_url(R, text)


def _file_url(R: Runtime, path: str, is_dir: bool) -> int:
    from .foundation_extras import file_url

    return _url(R, file_url(path, is_dir))


@libc("CFURLCreateWithString")
def _url_create(L):
    R = _R(L)
    if not L.arg(1):
        return L.ret(0)
    base = L.arg(2)
    if base:
        L.ret(R.send(R.host("NSURL").addr, "URLWithString:relativeToURL:", L.arg(1), base))
    else:
        L.ret(R.send(R.host("NSURL").addr, "URLWithString:", L.arg(1)))


@libc("CFURLCreateWithFileSystemPath")
def _url_from_path(L):
    # (allocator, path, pathStyle, isDirectory)
    R = _R(L)
    path = _str(R, L.arg(1))
    if L.arg(2) == 2:                              # kCFURLWindowsPathStyle
        path = path.replace("\\", "/")
    L.ret(_file_url(R, path, bool(L.arg(3) & 0xFF)) if L.arg(1) else 0)


@libc("CFURLCreateFromFileSystemRepresentation")
def _url_from_fs(L):
    R = _R(L)
    L.ret(_file_url(R, L.m.read(L.arg(1), L.arg(2)).decode("utf-8", "replace"), bool(L.arg(3) & 0xFF)))


@libc("CFURLGetFileSystemRepresentation")
def _url_fs(L):
    # (url, resolveAgainstBase, buffer, maxBufLen)
    from .foundation_extras import url_path

    R = _R(L)
    b = url_path(R, L.arg(0)).encode("utf-8") if L.arg(0) else b""
    if not b or len(b) + 1 > L.arg(3):
        return L.ret(0)
    L.m.write(L.arg(2), b + b"\0")
    L.ret(1)


@libc("CFURLCopyFileSystemPath", "CFURLCopyPath", "CFURLCopyStrictPath")
def _url_path(L):
    from .foundation_extras import url_path

    R = _R(L)
    p = url_path(R, L.arg(0)) if L.arg(0) else ""
    if L.stub_kind == "CFURLCopyFileSystemPath" and len(p) > 1:
        p = p.rstrip("/")
    L.ret(new_string(R, p))


@libc("CFURLGetString")
def _url_string(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "absoluteString") if L.arg(0) else 0)


@libc("CFURLCopyAbsoluteURL")
def _url_absolute(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "absoluteURL") if L.arg(0) else 0)


@libc("CFURLGetBaseURL")
def _url_base(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "baseURL") if L.arg(0) and R.responds(L.arg(0), "baseURL") else 0)


@libc("CFURLCopyScheme", "CFURLCopyHostName", "CFURLCopyQueryString", "CFURLCopyFragment",
      "CFURLCopyUserName", "CFURLCopyPassword", "CFURLCopyLastPathComponent", "CFURLCopyPathExtension",
      "CFURLCopyResourceSpecifier", "CFURLCopyNetLocation")
def _url_part(L):
    import urllib.parse

    from .foundation_extras import url_text

    R = _R(L)
    if not L.arg(0):
        return L.ret(0)
    text = url_text(R, L.arg(0))
    u = urllib.parse.urlsplit(text)
    path = urllib.parse.unquote(u.path)
    last = path.rstrip("/").rsplit("/", 1)[-1] if path not in ("", "/") else path
    value = {"CFURLCopyScheme": u.scheme or None, "CFURLCopyHostName": u.hostname,
             "CFURLCopyQueryString": u.query or None, "CFURLCopyFragment": u.fragment or None,
             "CFURLCopyUserName": u.username, "CFURLCopyPassword": u.password,
             "CFURLCopyLastPathComponent": last,
             "CFURLCopyPathExtension": (last.rsplit(".", 1)[1] if "." in last.lstrip(".") else None),
             "CFURLCopyResourceSpecifier": text.split(":", 1)[1] if ":" in text else None,
             "CFURLCopyNetLocation": u.netloc or None}[L.stub_kind]
    L.ret(new_string(R, value) if value is not None else 0)


@libc("CFURLGetPortNumber")
def _url_port(L):
    import urllib.parse

    from .foundation_extras import url_text

    R = _R(L)
    try:
        port = urllib.parse.urlsplit(url_text(R, L.arg(0))).port
    except ValueError:
        port = None
    L.ret((port if port is not None else -1) & MASK)


@libc("CFURLHasDirectoryPath")
def _url_has_dir(L):
    from .foundation_extras import url_text

    R = _R(L)
    L.ret(1 if L.arg(0) and url_text(R, L.arg(0)).split("?")[0].endswith("/") else 0)


@libc("CFURLCreateCopyAppendingPathComponent")
def _url_append(L):
    # (allocator, url, component, isDirectory)
    import urllib.parse

    from .foundation_extras import url_text

    R = _R(L)
    text = url_text(R, L.arg(1))
    comp = urllib.parse.quote(_str(R, L.arg(2)), safe="/:@!$&'()*+,;=~")
    joined = text + ("" if text.endswith("/") else "/") + comp + ("/" if L.arg(3) & 0xFF else "")
    L.ret(_url(R, joined))


@libc("CFURLCreateCopyDeletingLastPathComponent")
def _url_delete_last(L):
    from .foundation_extras import url_text

    R = _R(L)
    text = url_text(R, L.arg(1)).rstrip("/")
    L.ret(_url(R, text.rsplit("/", 1)[0] + "/" if "/" in text else text))


@libc("CFURLCreateCopyAppendingPathExtension")
def _url_append_ext(L):
    from .foundation_extras import url_text

    R = _R(L)
    L.ret(_url(R, url_text(R, L.arg(1)).rstrip("/") + "." + _str(R, L.arg(2))))


@libc("CFURLCreateCopyDeletingPathExtension")
def _url_delete_ext(L):
    from .foundation_extras import url_text

    R = _R(L)
    text = url_text(R, L.arg(1)).rstrip("/")
    head, _, last = text.rpartition("/")
    if "." in last.lstrip("."):
        last = last.rsplit(".", 1)[0]
    L.ret(_url(R, (head + "/" if head else "") + last))


@libc("CFURLCreateStringByAddingPercentEscapes")
def _url_escape(L):
    # (allocator, string, charactersToLeaveUnescaped, legalURLCharactersToBeEscaped, encoding)
    import urllib.parse

    R = _R(L)
    keep = _str(R, L.arg(2))
    force = set(_str(R, L.arg(3)))
    safe = "".join(c for c in ("!$&'()*+,-./:;=?@_~#[]" + keep) if c not in force)
    L.ret(new_string(R, urllib.parse.quote(_str(R, L.arg(1)), safe=safe)))


@libc("CFURLCreateStringByReplacingPercentEscapes", "CFURLCreateStringByReplacingPercentEscapesUsingEncoding")
def _url_unescape(L):
    import urllib.parse

    R = _R(L)
    L.ret(new_string(R, urllib.parse.unquote(_str(R, L.arg(1)))))


@libc("CFURLResourceIsReachable")
def _url_reachable(L):
    from .foundation_extras import url_path

    R = _R(L)
    L.ret(1 if L.arg(0) and os.path.exists(R.m.map_path(url_path(R, L.arg(0)))) else 0)


@libc("CFURLCopyResourcePropertyForKey")
def _url_property(L):
    # (url, key, void *propertyValueTypeRefPtr, CFErrorRef *error)
    from .foundation_extras import url_path

    R = _R(L)
    key = _str(R, L.arg(1))
    host = R.m.map_path(url_path(R, L.arg(0))) if L.arg(0) else ""
    v = 0
    if key == "NSURLIsDirectoryKey":
        v = _boolean(R, os.path.isdir(host))
    elif key == "NSURLNameKey":
        v = new_string(R, os.path.basename(host.rstrip("/\\")))
    elif key == "NSURLFileSizeKey" and os.path.isfile(host):
        v = new_number(R, os.path.getsize(host), "q")
    if L.arg(2):
        L.m.put_u64(L.arg(2), v)
    L.ret(1)


@libc("CFCopyHomeDirectoryURL", "CFCopyHomeDirectoryURLForUser")
def _home_url(L):
    from .foundation_extras import home

    R = _R(L)
    L.ret(_file_url(R, home(R), True))


# ======================================================================= UUIDs

def _uuid_obj(R: Runtime, u: pyuuid.UUID) -> int:
    obj = R.alloc(R.host("__CFUUID"))
    R.state[obj] = u
    return obj


def _uuid_of(R: Runtime, obj: int) -> pyuuid.UUID:
    v = R.state.get(obj)
    return v if isinstance(v, pyuuid.UUID) else pyuuid.UUID(int=0)


@libc("CFUUIDCreate")
def _uuid_create(L):
    L.ret(_uuid_obj(_R(L), pyuuid.uuid4()))


@libc("CFUUIDCreateString")
def _uuid_string(L):
    R = _R(L)
    L.ret(new_string(R, str(_uuid_of(R, L.arg(1))).upper()))


@libc("CFUUIDCreateFromString")
def _uuid_from_string(L):
    R = _R(L)
    try:
        L.ret(_uuid_obj(R, pyuuid.UUID(_str(R, L.arg(1)))))
    except ValueError:
        L.ret(0)


@libc("CFUUIDGetUUIDBytes")
def _uuid_bytes(L):
    R = _R(L)
    b = _uuid_of(R, L.arg(0)).bytes
    # CFUUIDBytes (16 bytes) is returned in x0/x1
    L.ret(int.from_bytes(b[:8], "little"))
    L.m.set_x(1, int.from_bytes(b[8:], "little"))


@libc("CFUUIDCreateFromUUIDBytes")
def _uuid_from_bytes(L):
    R = _R(L)
    b = L.arg(1).to_bytes(8, "little") + L.arg(2).to_bytes(8, "little")
    L.ret(_uuid_obj(R, pyuuid.UUID(bytes=b)))


@libc("CFUUIDCreateWithBytes", "CFUUIDGetConstantUUIDWithBytes")
def _uuid_with_bytes(L):
    R = _R(L)
    vals = [L.arg(i) & 0xFF for i in range(1, 8)] + [L.m.u64(L.m.sp + 8 * i) & 0xFF for i in range(9)]
    L.ret(_uuid_obj(R, pyuuid.UUID(bytes=bytes(vals))))


# ======================================================================= bundles

def _bundle(R: Runtime, obj: int) -> int:
    """CFBundleRef and NSBundle are distinct types on macOS; here a CFBundle is its NSBundle."""
    return obj


@libc("CFBundleGetMainBundle")
def _bundle_main(L):
    R = _R(L)
    L.ret(R.send(R.host("NSBundle").addr, "mainBundle"))


@libc("CFBundleGetBundleWithIdentifier")
def _bundle_with_id(L):
    R = _R(L)
    L.ret(R.send(R.host("NSBundle").addr, "bundleWithIdentifier:", L.arg(0)) if L.arg(0) else 0)


@libc("CFBundleCreate")
def _bundle_create(L):
    from .foundation_extras import url_path

    R = _R(L)
    if not L.arg(1):
        return L.ret(0)
    L.ret(R.send(R.host("NSBundle").addr, "bundleWithPath:", new_string(R, url_path(R, L.arg(1)))))


@libc("CFBundleGetIdentifier")
def _bundle_id(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "bundleIdentifier") if L.arg(0) else 0)


@libc("CFBundleGetValueForInfoDictionaryKey")
def _bundle_value(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "objectForInfoDictionaryKey:", L.arg(1)) if L.arg(0) else 0)


@libc("CFBundleGetInfoDictionary", "CFBundleGetLocalInfoDictionary")
def _bundle_info(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "infoDictionary") if L.arg(0) else 0)


@libc("CFBundleCopyBundleURL", "CFBundleCopyResourcesDirectoryURL", "CFBundleCopyExecutableURL",
      "CFBundleCopyPrivateFrameworksURL", "CFBundleCopySharedSupportURL", "CFBundleCopyBuiltInPlugInsURL",
      "CFBundleCopySupportFilesDirectoryURL")
def _bundle_url(L):
    R = _R(L)
    sel = {"CFBundleCopyBundleURL": "bundleURL", "CFBundleCopyResourcesDirectoryURL": "resourceURL",
           "CFBundleCopyExecutableURL": "executableURL", "CFBundleCopyPrivateFrameworksURL": "privateFrameworksURL",
           "CFBundleCopySharedSupportURL": "sharedSupportURL", "CFBundleCopyBuiltInPlugInsURL": "builtInPlugInsURL",
           "CFBundleCopySupportFilesDirectoryURL": "bundleURL"}[L.stub_kind]
    L.ret(R.send(L.arg(0), sel) if L.arg(0) and R.responds(L.arg(0), sel) else 0)


@libc("CFBundleCopyResourceURL")
def _bundle_resource(L):
    # (bundle, name, type, subDir)
    R = _R(L)
    L.ret(R.send(L.arg(0), "URLForResource:withExtension:subdirectory:", L.arg(1), L.arg(2), L.arg(3))
          if L.arg(0) else 0)


@libc("CFBundleCopyLocalizedString")
def _bundle_localized(L):
    # (bundle, key, value, table)
    R = _R(L)
    if not L.arg(0):
        return L.ret(L.arg(2) or L.arg(1))
    L.ret(R.send(L.arg(0), "localizedStringForKey:value:table:", L.arg(1), L.arg(2), L.arg(3)))


@libc("CFBundleCopyPreferredLocalizationsFromArray", "CFBundleCopyBundleLocalizations")
def _bundle_localizations(L):
    R = _R(L)
    if L.stub_kind == "CFBundleCopyBundleLocalizations":
        return L.ret(R.send(L.arg(0), "localizations") if L.arg(0) else new_array(R, []))
    from .foundation_collections import _items

    items = _items(R, L.arg(0))
    L.ret(new_array(R, items[:1]))


@libc("CFBundleGetDevelopmentRegion")
def _bundle_region(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "developmentLocalization") if L.arg(0) else new_string(R, "en"))


@libc("CFBundleGetVersionNumber")
def _bundle_version(L):
    R = _R(L)
    import re

    v = R.send(L.arg(0), "objectForInfoDictionaryKey:", new_string(R, "CFBundleVersion")) if L.arg(0) else 0
    m = re.match(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", _str(R, v) if v else "")
    if not m:
        return L.ret(0)
    major, minor, bug = (int(g or 0) for g in m.groups())
    L.ret(((major & 0xFF) << 24) | ((minor & 0xF) << 20) | ((bug & 0xF) << 16) | 0x8000)


@libc("CFBundleCopyInfoDictionaryInDirectory", "CFBundleCopyInfoDictionaryForURL")
def _bundle_info_in_dir(L):
    import plistlib

    from .foundation_extras import url_path
    from .foundation_plist import from_plist

    R = _R(L)
    if not L.arg(0):
        return L.ret(0)
    host = R.m.map_path(url_path(R, L.arg(0)))
    for cand in (os.path.join(host, "Contents", "Info.plist"), os.path.join(host, "Resources", "Info.plist"),
                 os.path.join(host, "Info.plist"), host):
        if os.path.isfile(cand):
            try:
                with open(cand, "rb") as f:
                    return L.ret(from_plist(R, plistlib.load(f)))
            except (OSError, ValueError):
                break
    L.ret(0)


@libc("CFBundleGetFunctionPointerForName", "CFBundleGetDataPointerForName")
def _bundle_symbol(L):
    L.ret(0)


@libc("CFBundleLoadExecutable", "CFBundleIsExecutableLoaded")
def _bundle_load(L):
    L.ret(1)


@libc("CFBundleGetPackageInfo")
def _bundle_package_info(L):
    from .foundation import info_plist

    R = _R(L)
    info = info_plist(R)
    for ptr, key in ((L.arg(1), "CFBundlePackageType"), (L.arg(2), "CFBundleSignature")):
        if ptr:
            code = (info.get(key) or "????")[:4].ljust(4, "?").encode("latin-1", "replace")
            L.m.write(ptr, struct.pack(">I", int.from_bytes(code, "big"))[::-1])


# ======================================================================= preferences

def _app_id(R: Runtime, obj: int) -> str:
    s = _str(R, obj)
    return "" if s in ("", "kCFPreferencesCurrentApplication") else s


def _defaults_for(R: Runtime, app: str) -> int:
    ud = R.host("NSUserDefaults").addr
    std = R.send(ud, "standardUserDefaults")
    from .foundation import info_plist

    if not app or app == info_plist(R).get("CFBundleIdentifier"):
        return std
    suites = R.data_cells.setdefault("cf_suites", {})
    if app not in suites:
        suites[app] = R.send(R.send(ud, "alloc"), "initWithSuiteName:", new_string(R, app)) if \
            R.responds(R.send(ud, "alloc"), "initWithSuiteName:") else std
    return suites[app]


@libc("CFPreferencesCopyAppValue", "CFPreferencesCopyValue")
def _prefs_copy(L):
    R = _R(L)
    if not L.arg(0):
        return L.ret(0)
    L.ret(R.send(_defaults_for(R, _app_id(R, L.arg(1))), "objectForKey:", L.arg(0)))


@libc("CFPreferencesGetAppBooleanValue", "CFPreferencesGetAppIntegerValue")
def _prefs_get_scalar(L):
    R = _R(L)
    v = R.send(_defaults_for(R, _app_id(R, L.arg(1))), "objectForKey:", L.arg(0)) if L.arg(0) else 0
    if L.arg(2):
        L.m.write(L.arg(2), b"\x01" if v else b"\x00")
    if not v:
        return L.ret(0)
    L.ret(R.send(v, "boolValue" if L.stub_kind.endswith("BooleanValue") else "integerValue"))


@libc("CFPreferencesSetAppValue", "CFPreferencesSetValue")
def _prefs_set(L):
    R = _R(L)
    d = _defaults_for(R, _app_id(R, L.arg(2)))
    if L.arg(1):
        R.send(d, "setObject:forKey:", L.arg(1), L.arg(0))
    else:
        R.send(d, "removeObjectForKey:", L.arg(0))


@libc("CFPreferencesSetMultiple")
def _prefs_set_many(L):
    R = _R(L)
    d = _defaults_for(R, _app_id(R, L.arg(2)))
    if L.arg(0):
        keys = R.send(L.arg(0), "allKeys")
        for i in range(R.send(keys, "count")):
            k = R.send(keys, "objectAtIndex:", i)
            R.send(d, "setObject:forKey:", R.send(L.arg(0), "objectForKey:", k), k)
    if L.arg(1):
        for i in range(R.send(L.arg(1), "count")):
            R.send(d, "removeObjectForKey:", R.send(L.arg(1), "objectAtIndex:", i))


@libc("CFPreferencesAppSynchronize", "CFPreferencesSynchronize")
def _prefs_sync(L):
    R = _R(L)
    R.send(_defaults_for(R, _app_id(R, L.arg(0))), "synchronize")
    L.ret(1)


@libc("CFPreferencesCopyKeyList", "CFPreferencesCopyMultiple")
def _prefs_keys(L):
    from .foundation import _defaults

    R = _R(L)
    keys = list(_defaults(R).keys())
    if L.stub_kind == "CFPreferencesCopyKeyList":
        return L.ret(new_array(R, [new_string(R, k) for k in keys]))
    L.ret(from_python(R, {k: v for k, v in _defaults(R).items()}))


@libc("CFPreferencesAppValueIsForced")
def _prefs_forced(L):
    L.ret(0)


# ======================================================================= notification centers

class Observer:
    def __init__(self, observer: int, callback: int, name: Optional[str], obj: int):
        self.observer, self.callback, self.name, self.obj = observer, callback, name, obj


def _center(R: Runtime, kind: str) -> int:
    key = "cf_center_" + kind
    if key not in R.data_cells:
        c = R.alloc(R.host("__CFNotificationCenter"))
        R.state[c] = []
        R.data_cells[key] = c
        R.data_cells.setdefault("cf_center_kinds", {})[c] = kind
    return R.data_cells[key]


@libc("CFNotificationCenterGetLocalCenter")
def _nc_local(L):
    L.ret(_center(_R(L), "local"))


@libc("CFNotificationCenterGetDistributedCenter")
def _nc_distributed(L):
    L.ret(_center(_R(L), "distributed"))


@libc("CFNotificationCenterGetDarwinNotifyCenter")
def _nc_darwin(L):
    L.ret(_center(_R(L), "darwin"))


@libc("CFNotificationCenterAddObserver")
def _nc_add(L):
    # (center, observer, callBack, name, object, suspensionBehavior)
    R = _R(L)
    observers = R.state.setdefault(L.arg(0), [])
    observers.append(Observer(L.arg(1), L.arg(2), _str(R, L.arg(3)) if L.arg(3) else None, L.arg(4)))


@libc("CFNotificationCenterRemoveObserver")
def _nc_remove(L):
    R = _R(L)
    name = _str(R, L.arg(2)) if L.arg(2) else None
    lst = R.state.setdefault(L.arg(0), [])
    lst[:] = [o for o in lst if not (o.observer == L.arg(1) and (name is None or o.name == name)
                                     and (not L.arg(3) or o.obj == L.arg(3)))]


@libc("CFNotificationCenterRemoveEveryObserver")
def _nc_remove_all(L):
    R = _R(L)
    lst = R.state.setdefault(L.arg(0), [])
    lst[:] = [o for o in lst if o.observer != L.arg(1)]


def _deliver(R: Runtime, center: int, name: str, sender: int, user_info: int) -> None:
    for o in list(R.state.get(center, [])):
        if (o.name is None or o.name == name) and (not o.obj or o.obj == sender):
            R.m.call(o.callback, center, o.observer, new_string(R, name), sender, user_info)


@libc("CFNotificationCenterPostNotification", "CFNotificationCenterPostNotificationWithOptions")
def _nc_post(L):
    # (center, name, object, userInfo, deliverImmediately/options)
    R = _R(L)
    center, name = L.arg(0), _str(R, L.arg(1))
    kind = R.data_cells.get("cf_center_kinds", {}).get(center)
    if kind == "local":
        from .foundation import post_notification

        post_notification(R, name, L.arg(2), L.arg(3))      # reaches CF observers through the hook
    else:
        _deliver(R, center, name, L.arg(2), L.arg(3) if kind != "darwin" else 0)


def _ns_posted(R: Runtime, name: str, sender: int, user_info: int) -> None:
    center = R.data_cells.get("cf_center_local")
    if center is not None and R.state.get(center):
        _deliver(R, center, name, sender, user_info)


NOTIFICATION_HOOKS.append(_ns_posted)


@libc("notify_post")
def _notify_post(L):
    R = _R(L)
    center = R.data_cells.get("cf_center_darwin")
    if center is not None:
        _deliver(R, center, L.s(0).decode("utf-8", "replace"), 0, 0)
    L.ret(0)


@libc("notify_register_dispatch", "notify_register_check", "notify_register_signal", "notify_register_mach_port")
def _notify_register(L):
    tokens = _R(L).data_cells.setdefault("notify_tokens", [0])
    tokens[0] += 1
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<i", tokens[0]))
    L.ret(0)


@libc("notify_cancel", "notify_set_state", "notify_suspend", "notify_resume")
def _notify_noop(L):
    L.ret(0)


@libc("notify_check")
def _notify_check(L):
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<i", 0))
    L.ret(0)


@libc("notify_get_state")
def _notify_get_state(L):
    if L.arg(1):
        L.m.put_u64(L.arg(1), 0)
    L.ret(0)


# ======================================================================= run loops

class Timer:
    def __init__(self, fire: float, interval: float, callout: int, info: int, block: int):
        self.fire, self.interval, self.callout, self.info, self.block = fire, interval, callout, info, block
        self.valid = True
        self.handle = None
        self.scheduled = False


def _gui(R: Runtime):
    from .appkit import gui

    return gui(R)


def _main_loop(R: Runtime) -> int:
    if "cf_runloop" not in R.data_cells:
        rl = R.alloc(R.host("__CFRunLoop"))
        R.state[rl] = {"stopped": False, "depth": 0}
        R.data_cells["cf_runloop"] = rl
    return R.data_cells["cf_runloop"]


@libc("CFRunLoopGetCurrent", "CFRunLoopGetMain")
def _rl_get(L):
    L.ret(_main_loop(_R(L)))


def _context_info(L, ctx: int) -> int:
    from .watchers import _context_info as held

    return held(L, ctx)


@libc("CFRunLoopTimerCreate")
def _timer_create(L):
    # (allocator, fireDate (d0), interval (d1), flags, order, callout, context)
    R = _R(L)
    t = R.alloc(R.host("__CFRunLoopTimer"))
    R.state[t] = Timer(L.m.d(0) + REFERENCE, L.m.d(1), L.arg(3), _context_info(L, L.arg(4)), 0)
    L.ret(t)


@libc("CFRunLoopTimerCreateWithHandler")
def _timer_create_block(L):
    # (allocator, fireDate (d0), interval (d1), flags, order, block)
    R = _R(L)
    t = R.alloc(R.host("__CFRunLoopTimer"))
    R.state[t] = Timer(L.m.d(0) + REFERENCE, L.m.d(1), 0, 0, L.arg(3))
    L.ret(t)


def _schedule_timer(R: Runtime, t: int) -> None:
    st = R.state.get(t)
    if not isinstance(st, Timer) or not st.valid:
        return
    if st.handle is not None:
        _gui(R).cancel(st.handle)

    def fire():
        st.handle = None
        if not st.valid:
            return
        if st.block:
            call_block(R, st.block, t)
        elif st.callout:
            R.m.call(st.callout, t, st.info)
        if st.valid and st.interval > 0:
            st.fire = time.time() + st.interval
            st.handle = _gui(R).after(st.interval, fire)
        elif st.interval <= 0:
            st.valid = False
    st.scheduled = True
    st.handle = _gui(R).after(max(0.0, st.fire - time.time()), fire)


@libc("CFRunLoopAddTimer")
def _rl_add_timer(L):
    R = _R(L)
    if R.is_kind(L.arg(1), "NSTimer"):
        R.send(R.send(R.host("NSRunLoop").addr, "currentRunLoop"), "addTimer:forMode:", L.arg(1), 0)
    else:
        _schedule_timer(R, L.arg(1))


@libc("CFRunLoopRemoveTimer", "CFRunLoopTimerInvalidate")
def _timer_invalidate(L):
    R = _R(L)
    t = L.arg(1) if L.stub_kind == "CFRunLoopRemoveTimer" else L.arg(0)
    st = R.state.get(t)
    if isinstance(st, Timer):
        st.valid = False
        if st.handle is not None:
            _gui(R).cancel(st.handle)
            st.handle = None
    elif t and R.is_kind(t, "NSTimer"):
        R.send(t, "invalidate")


@libc("CFRunLoopTimerIsValid")
def _timer_valid(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    L.ret(1 if isinstance(st, Timer) and st.valid else 0)


@libc("CFRunLoopTimerSetNextFireDate")
def _timer_set_next(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    if isinstance(st, Timer):
        st.fire = L.m.d(0) + REFERENCE
        if st.scheduled:
            _schedule_timer(R, L.arg(0))


@libc("CFRunLoopTimerGetNextFireDate")
def _timer_next(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    L.m.set_d(0, (st.fire - REFERENCE) if isinstance(st, Timer) else 0.0)


@libc("CFRunLoopTimerGetInterval")
def _timer_interval(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    L.m.set_d(0, st.interval if isinstance(st, Timer) else 0.0)


@libc("CFRunLoopContainsTimer")
def _rl_contains_timer(L):
    R = _R(L)
    st = R.state.get(L.arg(1))
    L.ret(1 if isinstance(st, Timer) and st.valid and st.scheduled else 0)


def _idle(backend) -> bool:
    """Nothing will ever happen in an image-backend run (no timers queued): don't spin."""
    q = getattr(backend, "queue", None)
    return q is not None and not any(entry[3] for entry in q)


def run_loop(R: Runtime, seconds: Optional[float]) -> int:
    """Run the main run loop; 1: finished (nothing left), 2: stopped, 3: timed out."""
    if R.m.sched.wait_off_main(None if seconds is None else time.time() + max(0.0, seconds)):
        return 3                       # a secondary thread's run loop: nothing to run, it timed out
    rl = _main_loop(R)
    st = R.state[rl]
    st["stopped"] = False
    st["depth"] += 1
    backend = _gui(R)
    deadline = None if seconds is None else time.time() + max(0.0, seconds)
    virtual_end = None
    if deadline is not None and hasattr(backend, "now"):
        virtual_end = backend.now + max(0.0, seconds)
    try:
        while not st["stopped"]:
            if _idle(backend):
                return 1
            if virtual_end is not None:
                backend.run(until=time.time() + max(0.0, virtual_end - backend.now))
                return 2 if st["stopped"] else 3
            step_end = time.time() + 0.25
            if deadline is not None:
                step_end = min(step_end, deadline)
            backend.run(until=step_end)
            if deadline is not None and time.time() >= deadline:
                return 2 if st["stopped"] else 3
        return 2
    finally:
        st["depth"] -= 1


@libc("CFRunLoopRun")
def _rl_run(L):
    run_loop(_R(L), None)


@libc("CFRunLoopRunInMode")
def _rl_run_in_mode(L):
    L.ret(run_loop(_R(L), L.m.d(0)))


@libc("CFRunLoopStop")
def _rl_stop(L):
    R = _R(L)
    st = R.state.get(_main_loop(R))
    st["stopped"] = True
    backend = _gui(R)
    if hasattr(backend, "stop") and not hasattr(backend, "tray"):
        backend.stop = True                          # the image backend: end this nested run now


@libc("CFRunLoopWakeUp")
def _rl_wake(L):
    pass


@libc("CFRunLoopIsWaiting")
def _rl_waiting(L):
    L.ret(0)


@libc("CFRunLoopCopyCurrentMode")
def _rl_mode(L):
    R = _R(L)
    L.ret(new_string(R, "kCFRunLoopDefaultMode"))


@libc("CFRunLoopPerformBlock")
def _rl_perform(L):
    R = _R(L)
    block = L.arg(2)
    copied = R.m.call(L.m.stub_for("__Block_copy"), block) if L.m.stub_for("__Block_copy") else block
    _gui(R).after(0.0, lambda: call_block(R, copied))


class Source:
    def __init__(self, info: int, schedule: int, cancel: int, perform: int):
        self.info, self.schedule, self.cancel, self.perform = info, schedule, cancel, perform
        self.signaled = False
        self.valid = True
        self.added = False


@libc("CFRunLoopSourceCreate")
def _source_create(L):
    # (allocator, order, CFRunLoopSourceContext *): {version, info, retain, release, copyDescription,
    # equal, hash, schedule, cancel, perform}
    R = _R(L)
    ctx = L.arg(2)
    s = R.alloc(R.host("__CFRunLoopSource"))
    version = L.m.u64(ctx) if ctx else 0
    if ctx and version == 0:
        R.state[s] = Source(L.m.u64(ctx + 8), L.m.u64(ctx + 56), L.m.u64(ctx + 64), L.m.u64(ctx + 72))
    else:
        R.state[s] = Source(L.m.u64(ctx + 8) if ctx else 0, 0, 0, 0)
    L.ret(s)


@libc("CFRunLoopAddSource")
def _rl_add_source(L):
    R = _R(L)
    st = R.state.get(L.arg(1))
    if isinstance(st, Source) and not st.added:
        from .watchers import source_added

        st.added = True
        source_added(R, L.arg(1))
        if st.schedule:
            R.m.call(st.schedule, st.info, L.arg(0), L.arg(2))
        if st.signaled:
            _fire_source(R, L.arg(1))


@libc("CFRunLoopRemoveSource", "CFRunLoopSourceInvalidate")
def _rl_remove_source(L):
    R = _R(L)
    s = L.arg(1) if L.stub_kind == "CFRunLoopRemoveSource" else L.arg(0)
    st = R.state.get(s)
    if isinstance(st, Source) and st.added:
        from .watchers import source_removed

        st.added = False
        source_removed(R, s)
        if st.cancel:
            R.m.call(st.cancel, st.info, _main_loop(R), 0)
        if L.stub_kind == "CFRunLoopSourceInvalidate":
            st.valid = False


def _fire_source(R: Runtime, s: int) -> None:
    st = R.state.get(s)

    def run():
        if isinstance(st, Source) and st.signaled and st.added and st.valid:
            st.signaled = False
            if st.perform:
                R.m.call(st.perform, st.info)
    _gui(R).after(0.0, run)


@libc("CFRunLoopSourceSignal")
def _source_signal(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    if isinstance(st, Source):
        st.signaled = True
        if st.added:
            _fire_source(R, L.arg(0))


@libc("CFRunLoopSourceIsValid")
def _source_valid(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    L.ret(1 if isinstance(st, Source) and st.valid else 0)


@libc("CFRunLoopContainsSource")
def _rl_contains_source(L):
    R = _R(L)
    st = R.state.get(L.arg(1))
    L.ret(1 if isinstance(st, Source) and st.added else 0)


@libc("CFRunLoopAddCommonMode")
def _observer_noop(L):
    pass


@libc("CFMachPortCreate", "CFMachPortCreateWithPort", "CFMachPortCreateRunLoopSource",
      "CFMessagePortCreateLocal", "CFMessagePortCreateRemote",
      "CFMessagePortCreateRunLoopSource")
def _ports(L):
    R = _R(L)
    s = R.alloc(R.host("__CFRunLoopSource"))
    R.state[s] = Source(0, 0, 0, 0)
    L.ret(s)


@libc("CFMachPortInvalidate", "CFMessagePortInvalidate", "CFMessagePortSetDispatchQueue")
def _ports_noop(L):
    L.ret(0)


# ======================================================================= errors and property lists

@libc("CFErrorCreate")
def _error_create(L):
    R = _R(L)
    err = R.alloc(R.host("NSError"))
    fill_error(R, err, L.arg(1), _signed(L.arg(2)), L.arg(3))
    L.ret(err)


@libc("CFErrorGetCode")
def _error_code(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "code") if L.arg(0) else 0)


@libc("CFErrorGetDomain")
def _error_domain(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "domain") if L.arg(0) else 0)


@libc("CFErrorCopyDescription", "CFErrorCopyFailureReason")
def _error_description(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "localizedDescription") if L.arg(0) else 0)


@libc("CFErrorCopyUserInfo")
def _error_info(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "userInfo") if L.arg(0) else 0)


@libc("CFPropertyListCreateWithData", "CFPropertyListCreateFromXMLData")
def _plist_from_data(L):
    from .foundation_extras import data_bytes
    from .foundation_plist import from_plist, load_plist

    R = _R(L)
    value, fmt = load_plist(data_bytes(R, L.arg(1)) if L.arg(1) else b"")
    if L.stub_kind == "CFPropertyListCreateWithData":
        if L.arg(3):
            L.m.put_u64(L.arg(3), fmt)
    L.ret(from_plist(R, value, bool(L.arg(2) & 3)) if fmt else 0)


@libc("CFPropertyListCreateData", "CFPropertyListCreateXMLData")
def _plist_to_data(L):
    import plistlib

    from .foundation_extras import new_data
    from .foundation_plist import _clean, to_plist

    R = _R(L)
    binary = L.stub_kind == "CFPropertyListCreateData" and L.arg(2) == 200
    try:
        data = plistlib.dumps(_clean(to_plist(R, L.arg(1))), fmt=plistlib.FMT_BINARY if binary else plistlib.FMT_XML)
    except (TypeError, OverflowError):
        return L.ret(0)
    L.ret(new_data(R, data))


@libc("CFPropertyListCreateDeepCopy")
def _plist_copy(L):
    from .foundation_plist import from_plist, to_plist

    R = _R(L)
    L.ret(from_plist(R, to_plist(R, L.arg(1)), bool(L.arg(2) & 3)))


@libc("CFPropertyListIsValid")
def _plist_valid(L):
    import plistlib

    from .foundation_plist import to_plist

    R = _R(L)
    try:
        plistlib.dumps(to_plist(R, L.arg(0)))
        L.ret(1)
    except (TypeError, OverflowError):
        L.ret(0)


__all__ = ["type_id", "run_loop"]


_LOCALE_KEYS = {"kCFLocaleLanguageCodeKey": "language", "kCFLocaleCountryCodeKey": "region",
                "kCFLocaleIdentifierKey": "identifier", "kCFLocaleIdentifier": "identifier"}


@libc("CFLocaleCopyDisplayNameForPropertyValue")
def _locale_display_name(L):
    """(displayLocale, key, value): "en" as a language reads "English"."""
    R = _R(L)
    locale, key, value = L.arg(0), L.arg(1), L.arg(2)
    kind = _LOCALE_KEYS.get(py_str(R, key), "") if key else ""
    if not kind or not value:
        return L.ret(0)
    if not locale:
        locale = R.send(R.host("NSLocale").addr, "currentLocale")
    L.ret(R.send(locale, {"language": "localizedStringForLanguageCode:", "region": "localizedStringForCountryCode:",
                          "identifier": "localizedStringForLocaleIdentifier:"}[kind], value))

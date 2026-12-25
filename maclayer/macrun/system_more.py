"""More of macOS's system interfaces: file-system events, network reachability, keyboard layouts and key state,
processor names, and what crash reporters read about dyld."""

from __future__ import annotations

import os
import socket
import struct
import time
from typing import Dict, List, Optional, Tuple

from .dispatch import later
from .foundation import new_array, new_string, py_str
from .libsystem import guest_path_str, host_path_str, libc
from .objc import Runtime, _R, data_provider, host_class
from .watchers import _context_info

host_class("OS_os_log", "NSObject")


# ======================================================================= FSEvents

NOW = (1 << 64) - 1                                         # kFSEventStreamEventIdSinceNow
USE_CF, NO_DEFER, WATCH_ROOT, IGNORE_SELF, FILE_EVENTS = 1, 2, 4, 8, 0x10
HISTORY_DONE, CREATED, REMOVED, MODIFIED, IS_FILE, IS_DIR = 0x10, 0x100, 0x200, 0x1000, 0x10000, 0x20000
MOST_ENTRIES = 50_000                                       # of a tree that are looked at


class Stream:
    """Changes are found by looking: every so often the watched directories are compared with last time."""

    def __init__(self, callback: int, info: int, paths: List[str], since: int, latency: float, flags: int):
        self.callback, self.info, self.paths, self.since = callback, info, paths, since
        self.latency, self.flags = latency, flags
        self.seen: Dict[str, Tuple[int, int, bool]] = {}
        self.running = False
        self.turn = 0                                        # a restart makes the old timer stop
        self.last = 0

    def look(self) -> Dict[str, Tuple[int, int, bool]]:
        found: Dict[str, Tuple[int, int, bool]] = {}
        todo = [host_path_str(p) for p in self.paths]
        for p in todo:
            try:
                s = os.stat(p)
                found[p] = (s.st_mtime_ns, s.st_size, os.path.isdir(p))
            except OSError:
                pass
        while todo and len(found) < MOST_ENTRIES:
            try:
                with os.scandir(todo.pop()) as entries:
                    for e in entries:
                        try:
                            s = e.stat(follow_symlinks=False)
                            is_dir = e.is_dir(follow_symlinks=False)
                        except OSError:
                            continue
                        found[e.path] = (0 if is_dir else s.st_mtime_ns, 0 if is_dir else s.st_size, is_dir)
                        if is_dir:
                            todo.append(e.path)
            except OSError:
                continue
        return found

    def changes(self) -> List[Tuple[str, int]]:
        before, self.seen = self.seen, self.look()
        out: Dict[str, int] = {}
        for p in before.keys() | self.seen.keys():
            old, new = before.get(p), self.seen.get(p)
            if old == new or (old and new and old[2] and new[2]):
                continue
            what = (CREATED if old is None else REMOVED if new is None else MODIFIED) | (
                IS_DIR if (new or old)[2] else IS_FILE)
            if self.flags & FILE_EVENTS:
                out[p] = what
            else:
                out[os.path.dirname(p) if p not in map(host_path_str, self.paths) else p] = 0
        return sorted(out.items())


def _stream(L, i: int = 0) -> Optional[Stream]:
    st = _R(L).state.get(L.arg(i))
    return st if isinstance(st, Stream) else None


def _event_id(R: Runtime) -> int:
    n = max(R.data_cells.get("fsevent", 0) + 1, int(time.time() * 1000))
    R.data_cells["fsevent"] = n
    return n


def _strings(R: Runtime, arr: int) -> List[str]:
    return [py_str(R, s) for s in R.state.get(arr, [])]


def _new_stream(L, paths: List[str], since: int, flags: int) -> None:
    R = _R(L)
    context = L.arg(2)
    obj = R.alloc(R.host("NSObject"))
    R.state[obj] = Stream(L.arg(1), _context_info(L, context), paths, since, L.m.d(0), flags)
    L.ret(obj)


@libc("FSEventStreamCreate")
def _fs_create(L):
    _new_stream(L, _strings(_R(L), L.arg(3)), L.arg(4), L.arg(5) & 0xFFFFFFFF)


@libc("FSEventStreamCreateRelativeToDevice")
def _fs_create_device(L):
    _new_stream(L, ["/" + p.lstrip("/") for p in _strings(_R(L), L.arg(4))], L.arg(5), L.arg(6) & 0xFFFFFFFF)


@libc("FSEventStreamStart")
def _fs_start(L):
    st, R, ref = _stream(L), _R(L), L.arg(0)
    L.ret(1)
    if st is None or st.running:
        return
    st.running, st.seen = True, st.look()
    st.turn += 1
    turn = st.turn
    if st.since != NOW:
        later(R, 0.0, lambda: _deliver(R, ref, st, [(host_path_str(st.paths[0] if st.paths else "/"), HISTORY_DONE)]))

    def poll():
        if not st.running or st.turn != turn:
            return
        began = time.time()
        found = st.changes()
        cost = time.time() - began
        later(R, max(st.latency, 1.0, 20 * cost), poll)
        if found:
            _deliver(R, ref, st, found)
    later(R, max(st.latency, 1.0), poll)


def _deliver(R: Runtime, ref: int, st: Stream, found: List[Tuple[str, int]]) -> None:
    if not st.running:
        return
    m, n = R.m, len(found)
    buf = m.libc.malloc_(24 * n)                             # paths, ids, flags
    names = [guest_path_str(p) + ("/" if not st.flags & FILE_EVENTS and p != "/" else "") for p, _f in found]
    cstrings = []
    if st.flags & USE_CF:
        paths = new_array(R, [new_string(R, s) for s in names])
    else:
        paths = buf
        for i, s in enumerate(names):
            data = s.encode("utf-8", "surrogateescape") + b"\0"
            p = m.libc.malloc_(len(data))
            m.write(p, data)
            cstrings.append(p)
            m.put_u64(buf + 8 * i, p)
    for i, (_p, flags) in enumerate(found):
        st.last = _event_id(R)
        m.put_u64(buf + 8 * n + 8 * i, st.last)
        m.write(buf + 16 * n + 4 * i, struct.pack("<I", flags))
    m.call(st.callback, ref, st.info, n, paths, buf + 16 * n, buf + 8 * n)
    for p in cstrings + [buf]:
        m.libc.free_(p)


@libc("FSEventStreamStop", "FSEventStreamInvalidate", "FSEventStreamRelease")
def _fs_stop(L):
    st = _stream(L)
    if st is not None:
        st.running = False


@libc("FSEventStreamFlushSync", "FSEventStreamFlushAsync")
def _fs_flush(L):
    st, ref = _stream(L), L.arg(0)
    if st is not None and st.running:
        found = st.changes()
        if found:
            _deliver(_R(L), ref, st, found)
        L.ret(st.last)


@libc("FSEventStreamScheduleWithRunLoop", "FSEventStreamUnscheduleFromRunLoop", "FSEventStreamSetDispatchQueue",
      "FSEventStreamRetain", "FSEventStreamSetExclusionPaths")
def _fs_schedule(L):
    if L.stub_kind == "FSEventStreamSetExclusionPaths":
        L.ret(1)


@libc("FSEventsGetCurrentEventId")
def _fs_now(L):
    L.ret(_event_id(_R(L)))


@libc("FSEventStreamGetLatestEventId")
def _fs_latest(L):
    st = _stream(L)
    L.ret((st.last or (st.since if st.since != NOW else _event_id(_R(L)))) if st else 0)


@libc("FSEventStreamCopyPathsBeingWatched")
def _fs_paths(L):
    R, st = _R(L), _stream(L)
    L.ret(new_array(R, [new_string(R, p) for p in st.paths]) if st else 0)


@libc("FSEventsCopyUUIDForDevice", "FSEventsGetLastEventIdForDeviceBeforeTime", "FSEventStreamGetDeviceBeingWatched")
def _fs_device(L):
    L.ret(0)                                                 # no history to look into


# ======================================================================= reachability

REACHABLE = 2


def _online() -> bool:
    """Is there a way to the network? (Choosing a route sends nothing.)"""
    for family, address in ((socket.AF_INET, "192.0.2.1"), (socket.AF_INET6, "2001:db8::1")):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as s:
                s.connect((address, 9))
                return True
        except OSError:
            continue
    return False


@libc("SCNetworkReachabilityCreateWithName", "SCNetworkReachabilityCreateWithAddress",
      "SCNetworkReachabilityCreateWithAddressPair")
def _sc_create(L):
    R = _R(L)
    obj = R.alloc(R.host("NSObject"))
    R.state[obj] = {"callback": 0, "info": 0}
    L.ret(obj)


@libc("SCNetworkReachabilityGetFlags")
def _sc_flags(L):
    L.m.write(L.arg(1), struct.pack("<I", REACHABLE if _online() else 0))
    L.ret(1)


@libc("SCNetworkReachabilitySetCallback")
def _sc_callback(L):
    R = _R(L)
    st = R.state.get(L.arg(0))
    if isinstance(st, dict):

        callback, context = L.arg(1), L.arg(2)
        if st["info"] and st.get("release"):
            L.m.call(st["release"], st["info"])
        st["callback"], st["release"] = callback, L.m.u64(context + 24) if context else 0
        st["info"] = _context_info(L, context) if context else 0
    L.ret(1)


@libc("SCNetworkReachabilityScheduleWithRunLoop", "SCNetworkReachabilitySetDispatchQueue")
def _sc_schedule(L):
    """macOS reports the state once, soon after the target is scheduled, and then changes."""
    R, ref = _R(L), L.arg(0)
    st, on = R.state.get(ref), L.arg(1)
    L.ret(1)
    if isinstance(st, dict) and on and not st.get("told"):
        st["told"] = True
        later(R, 0.0, lambda: st["callback"] and L.m.call(st["callback"], ref, REACHABLE if _online() else 0, st["info"]))


@libc("SCNetworkReachabilityUnscheduleFromRunLoop")
def _sc_unschedule(L):
    L.ret(1)


# ======================================================================= keyboard

# the US layout by virtual key code: plain, shifted
KEYS = {0: "aA", 1: "sS", 2: "dD", 3: "fF", 4: "hH", 5: "gG", 6: "zZ", 7: "xX", 8: "cC", 9: "vV", 10: "§±", 11: "bB",
        12: "qQ", 13: "wW", 14: "eE", 15: "rR", 16: "yY", 17: "tT", 18: "1!", 19: "2@", 20: "3#", 21: "4$", 22: "6^",
        23: "5%", 24: "=+", 25: "9(", 26: "7&", 27: "-_", 28: "8*", 29: "0)", 30: "]}", 31: "oO", 32: "uU", 33: "[{",
        34: "iI", 35: "pP", 36: "\r\r", 37: "lL", 38: "jJ", 39: "'\"", 40: "kK", 41: ";:", 42: "\\|", 43: ",<", 44: "/?",
        45: "nN", 46: "mM", 47: ".>", 48: "\t\t", 49: "  ", 50: "`~", 51: "\b\b", 53: "\x1b\x1b", 65: "..", 67: "**",
        69: "++", 71: "\x1b\x1b", 75: "//", 76: "\x03\x03", 78: "--", 81: "==", 82: "00", 83: "11", 84: "22", 85: "33",
        86: "44", 87: "55", 88: "66", 89: "77", 91: "88", 92: "99", 96: "\x10\x10", 97: "\x10\x10", 98: "\x10\x10",
        99: "\x10\x10", 100: "\x10\x10", 101: "\x10\x10", 103: "\x10\x10", 109: "\x10\x10", 111: "\x10\x10",
        114: "\x05\x05", 115: "\x01\x01", 116: "\x0b\x0b", 117: "\x7f\x7f", 118: "\x10\x10", 119: "\x04\x04",
        120: "\x10\x10", 121: "\x0c\x0c", 122: "\x10\x10", 123: "\x1c\x1c", 124: "\x1d\x1d", 125: "\x1f\x1f",
        126: "\x1e\x1e"}
MODIFIER_KEYS = {54: 1 << 20, 55: 1 << 20, 56: 1 << 17, 60: 1 << 17, 57: 1 << 16, 58: 1 << 19, 61: 1 << 19,
                 59: 1 << 18, 62: 1 << 18, 63: 1 << 23}


def _flags(R: Runtime) -> int:
    from .appkit_events import events

    return events(R).flags


@libc("CGEventSourceKeyState")
def _key_state(L):
    L.ret(1 if _flags(_R(L)) & MODIFIER_KEYS.get(L.arg(1) & 0xFFFF, 0) else 0)


@libc("CGEventSourceFlagsState")
def _flags_state(L):
    L.ret(_flags(_R(L)))


@libc("CGEventSourceButtonState")
def _button_state(L):
    R = _R(L)
    L.ret(R.send(R.host("NSEvent").addr, "pressedMouseButtons") >> L.arg(1) & 1)


@libc("UCKeyTranslate")
def _key_translate(L):
    """(layout, key code, action, modifiers >> 8, keyboard, options, dead keys*, room, length*, string)"""
    m = L.m
    key = KEYS.get(L.arg(1) & 0xFFFF, "")
    mods = L.arg(3)
    c = key[1 if mods & 2 else 0] if key else ""
    if mods & 4 and c.isalpha():                             # caps lock
        c = c.upper()
    if mods & 0x10 and c and c.isalpha():                    # control
        c = chr(ord(c.upper()) & 0x1F)
    length, text = m.u64(m.sp), m.u64(m.sp + 8)
    data = c.encode("utf-16-le")
    if L.arg(7) >= 1 and data:
        m.write(text, data)
    m.put_u64(length, len(data) // 2)
    L.ret(0)


@libc("LMGetKbdType")
def _kbd_type(L):
    L.ret(40)


@libc("TISCopyCurrentKeyboardInputSource", "TISCopyCurrentKeyboardLayoutInputSource", "TISCopyInputSourceForLanguage",
      "TISCopyCurrentASCIICapableKeyboardLayoutInputSource", "TISCopyCurrentASCIICapableKeyboardInputSource")
def _tis_current(L):
    L.ret(_input_source(_R(L)))


def _input_source(R: Runtime) -> int:
    if not R.data_cells.get("input_source"):
        R.data_cells["input_source"] = R.alloc(R.host("NSObject"))
    return R.data_cells["input_source"]


@libc("TISCopyInputMethodKeyboardLayoutOverride")
def _tis_override(L):
    L.ret(0)


@libc("TISCreateInputSourceList")
def _tis_list(L):
    R = _R(L)
    L.ret(new_array(R, [_input_source(R)]))


@libc("TISSelectInputSource", "TISEnableInputSource", "TISDisableInputSource")
def _tis_select(L):
    L.ret(0)


@libc("TISGetInputSourceProperty")
def _tis_property(L):
    from .foundation_extras import new_data

    R = _R(L)
    name = py_str(R, L.arg(1)).replace("kTISProperty", "").replace("TISProperty", "")
    cells = R.data_cells.setdefault("tis", {})
    if name not in cells:
        cells[name] = {
            "UnicodeKeyLayoutData": lambda: new_data(R, bytes(16)),       # (UCKeyTranslate has its own table)
            "InputSourceID": lambda: new_string(R, "com.apple.keylayout.US"),
            "LocalizedName": lambda: new_string(R, "U.S."),
            "InputSourceType": lambda: new_string(R, "TISTypeKeyboardLayout"),
            "InputSourceCategory": lambda: new_string(R, "TISCategoryKeyboardInputSource"),
            "InputSourceLanguages": lambda: new_array(R, [new_string(R, "en")]),
        }.get(name, lambda: R.send(R.host("NSNumber").addr, "numberWithBool:", 1) if "Is" in name else 0)()
    L.ret(cells[name])


# ======================================================================= processors

ARM64 = 0x0100000C
_ARCHS = {(ARM64, 0): ("arm64", "ARM64"), (ARM64, 2): ("arm64e", "ARM64E"), (0x01000007, 3): ("x86_64", "Intel x86-64"),
          (7, 3): ("i386", "Intel 80x86"), (12, 9): ("armv7", "ARM v7")}


def _arch(L, cpu: int, sub: int) -> int:
    known = _ARCHS.get((cpu, sub)) or next((v for (c, _s), v in _ARCHS.items() if c == cpu), None)
    if known is None:
        return 0
    cells = _R(L).data_cells.setdefault("archs", {})
    if (cpu, sub) not in cells:
        m = L.m
        at = cells[(cpu, sub)] = m.alloc_data(32)
        m.write(at, struct.pack("<QiiQQ", m._push_string(known[0]), cpu, sub, 1, m._push_string(known[1])))
    return cells[(cpu, sub)]


@libc("NXGetLocalArchInfo")
def _arch_local(L):
    L.ret(_arch(L, ARM64, 0) if L.m.ARCH == "arm64" else _arch(L, 0x01000007, 3))


@libc("NXGetArchInfoFromCpuType")
def _arch_cpu(L):
    L.ret(_arch(L, L.iarg(0), max(L.iarg(1), 0) & 0xFFFFFF))


@libc("NXGetArchInfoFromName")
def _arch_name(L):
    name = L.s(0).decode("ascii", "replace")
    L.ret(next((_arch(L, *k) for k, v in _ARCHS.items() if v[0] == name), 0))


# ======================================================================= dyld, as crash reporters see it

TASK_DYLD_INFO, TASK_BASIC_INFO, TASK_VM_INFO = 17, 20, 22


def dyld_infos(m) -> int:
    """struct dyld_all_image_infos, with a header for dyld itself."""
    cells = m.objc.data_cells
    at = cells.get("dyld_infos")
    if not at:
        at = cells["dyld_infos"] = m.alloc_data(400)
        cells["dyld_images"] = 0
        head = cells["dyld_header"] = m.alloc_data(0x100)
        segment = struct.pack("<II16sQQQQiiII", 0x19, 72, b"__TEXT", head, 0x1000, 0, 0x1000, 5, 5, 0, 0)
        name = b"/usr/lib/dyld\0\0\0\0\0\0\0"
        ident = struct.pack("<III", 0xF, 12 + len(name), 12) + name          # LC_ID_DYLINKER
        uuid = struct.pack("<II", 0x1B, 24) + bytes(range(16))
        commands = segment + ident + uuid
        m.write(head, struct.pack("<IiiIIIII", 0xFEEDFACF, ARM64, 0, 7, 3, len(commands), 0x85, 0) + commands)
        m.put_u64(at + 32, head)
        m.put_u64(at + 48, m._push_string("1.0"))
        m.put_u64(at + 104, at)
        m.put_u64(at + 192, m._push_string("/usr/lib/dyld"))
    if cells["dyld_images"] != len(m.images):
        cells["dyld_images"] = len(m.images)
        table = m.alloc_data(24 * len(m.images))
        for i, img in enumerate(m.images):
            m.write(table + 24 * i, struct.pack("<QQQ", m.image_handle(img), m._push_string(guest_path_str(img.path)), 0))
        m.write(at, struct.pack("<IIQQ", 17, len(m.images), table, m.stub_for("_maclayer_dyld_notify")))
        m.put_u64(at + 112, len(m.images))
    return at


@libc("maclayer_dyld_notify")
def _dyld_notify(L):
    pass


@libc("task_info")
def _task_info(L):
    m, flavor, out = L.m, L.arg(1) & 0xFFFFFFFF, L.arg(2)
    if flavor == TASK_DYLD_INFO:
        m.write(out, struct.pack("<QQi", dyld_infos(m), 368, 1))
        m.write(L.arg(3), struct.pack("<I", 5))
        return L.ret(0)
    if flavor in (TASK_BASIC_INFO, TASK_VM_INFO):
        used = m.libc.heap_next - 0x2_0000_0000
        if flavor == TASK_BASIC_INFO:                        # mach_task_basic_info
            m.write(out, struct.pack("<QQQiiiiii", used, used, used, int(time.process_time()), 0, 0, 0, 1, 0))
        else:                                                # the first fields of task_vm_info
            words = (L.m.u64(L.arg(3)) & 0xFFFFFFFF) * 4
            m.write(out, bytes(min(words, 400)))
            m.write(out, struct.pack("<QiiQQ", used, 1, 0x4000, used, used))
            if words >= 152:
                m.put_u64(out + 144, used)                   # phys_footprint
        return L.ret(0)
    L.ret(5)                                                 # KERN_FAILURE


@data_provider("_kSecRandomDefault")
def _random_default(R):
    return R.m.alloc_data(8)                                 # a NULL SecRandomRef


# ======================================================================= unified logging objects

@libc("os_log_create")
def _log_create(L):
    from .swift_os import log_object

    L.ret(log_object(_R(L), L.s(0) if L.arg(0) else b"", L.s(1) if L.arg(1) else b""))


# ======================================================================= permissions macOS asks the user for

@libc("AXIsProcessTrustedWithOptions", "AXIsProcessTrusted", "AXAPIEnabled", "CGPreflightScreenCaptureAccess",
      "CGRequestScreenCaptureAccess", "CGPreflightListenEventAccess", "CGRequestListenEventAccess",
      "CGPreflightPostEventAccess", "CGRequestPostEventAccess")
def _trusted(L):
    """Controlling other programs' windows: they are not macOS programs here, so there is nothing to control,
    but a program that is refused does nothing except ask again."""
    L.ret(1)


@libc("NSDisableScreenUpdates", "NSEnableScreenUpdates")
def _screen_updates(L):
    pass


# ======================================================================= Carbon and accessibility leftovers

GESTALT = {b"sysv": 0x10F0, b"sys1": 15, b"sys2": 0, b"sys3": 0, b"proc": 1, b"cput": 0x0100000C, b"ram ": 0x7FFFFFFF,
           b"pgsz": 16384}


@libc("Gestalt")
def _gestalt(L):
    value = GESTALT.get((L.arg(0) & 0xFFFFFFFF).to_bytes(4, "big"))
    if L.arg(1):
        L.m.write(L.arg(1), (value or 0).to_bytes(4, "little"))
    L.ret(0 if value is not None else -5551)                # gestaltUndefSelectorErr


@libc("UAZoomEnabled")
def _zoom_enabled(L):
    L.ret(0)


@libc("UAZoomChangeFocus", "NSAccessibilityPostNotification", "NSAccessibilityPostNotificationWithUserInfo")
def _for_assistive_apps(L):
    L.ret(0)


# ======================================================================= Contacts: a store the user keeps closed

from .foundation_collections import _cls_new, _new  # noqa: E402

for _n in ("CNContactStore", "CNContact", "CNMutableContact", "CNContactFetchRequest", "CNContactFormatter",
           "CNLabeledValue", "CNPhoneNumber", "CNPostalAddress", "CNPostalAddressFormatter", "CNContactVCardSerialization"):
    host_class(_n, "NSObject")

DENIED = 2                                                  # CNAuthorizationStatusDenied


@_cls_new("CNContactStore", "authorizationStatusForEntityType:")
def _contacts_status(R, cls, sel):
    R.ret(DENIED)


@_new("CNContactStore", "requestAccessForEntityType:completionHandler:")
def _contacts_access(R, obj, sel):
    from .foundation import fill_error
    from .objc import call_block

    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(3))
    error = R.alloc(R.host("NSError"))
    fill_error(R, error, new_string(R, "CNErrorDomain"), 100, 0)              # CNErrorCodeAuthorizationDenied
    later(R, 0.0, lambda: call_block(R, block, 0, error))


@libc("NSAccessibilityUnignoredDescendant", "NSAccessibilityUnignoredAncestor", "NSAccessibilityUnignoredChildrenForOnlyChild",
      "NSAccessibilityUnignoredChildren")
def _accessibility_unignored(L):
    if L.stub_kind.endswith("OnlyChild"):
        from .foundation import new_array

        return L.ret(new_array(L.m.objc, [L.arg(0)]))
    L.ret(L.arg(0))


@libc("AEDeterminePermissionToAutomateTarget")
def _may_automate(L):
    L.ret(-600 & 0xFFFFFFFF)                               # procNotFound: no Mac program to steer runs here


@libc("NSAccessibilityRoleDescription", "NSAccessibilityRoleDescriptionForUIElement", "NSAccessibilityActionDescription")
def _accessibility_description(L):
    """AXButton -> "button", AXShowMenu -> "show menu"."""
    import re

    from .foundation import new_string, py_str

    R = L.m.objc
    name = L.arg(0) if L.arg(0) and R.is_kind(L.arg(0), "NSString") else 0
    text = py_str(R, name) if name else ""
    L.ret(new_string(R, " ".join(w.lower() for w in re.findall(r"[A-Z][a-z]*", text.removeprefix("AX"))) or text))


@libc("NSHomeDirectoryForUser")
def _home_for(L):
    from .foundation import new_string, py_str

    R, me = L.m.objc, L.m.env.get("USER", "user")
    L.ret(new_string(R, L.m.env.get("HOME", "/Users/user")) if not L.arg(0) or py_str(R, L.arg(0)) == me else 0)


@libc("SCDynamicStoreCopyConsoleUser")
def _console_user(L):
    import struct

    from .foundation import new_string

    for at, v in ((L.arg(1), 501), (L.arg(2), 20)):
        if at:
            L.m.write(at, struct.pack("<I", v))
    L.ret(new_string(L.m.objc, L.m.env.get("USER", "user")))


@libc("IOPMCopyAssertionsByProcess", "IOPMCopyAssertionsStatus")
def _power_assertions(L):
    from .foundation_collections import new_dictionary

    if L.arg(0):
        L.m.put_u64(L.arg(0), new_dictionary(L.m.objc, []))
    L.ret(0)


@libc("CGPSConverterCreate", "CGPSConverterConvert", "CGPSConverterAbort", "DADissenterGetStatus")
def _no_postscript(L):
    L.ret(0)                                              # (macOS itself no longer converts PostScript)

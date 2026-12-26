"""CGEvent: the window server's events, made from NSEvents or by the program, and event taps.

A CGEvent carries the same information as the NSEvent it belongs to (appkit_events), with its location measured from
the top left of the screen. Posting one puts it in this program's own queue: other programs' windows are Windows'
business. A tap is created and can be switched on, and never sees events of other programs.
"""

from __future__ import annotations

import struct
import time

from .appkit_events import KEY_DOWN, KEY_UP, _info, events, new_event, post
from .foundation_collections import _cls_new
from .libsystem import libc
from .objc import Runtime, host_class, method
from .system_more import KEYS, MODIFIER_KEYS

for _n in ("__CGEvent", "__CGEventSource", "__CGEventTap"):
    host_class(_n, "NSObject")

FLAGS_CHANGED = 12
SHIFT, CONTROL, CAPS = 1 << 17, 1 << 18, 1 << 16

# CGEventField -> what the event dictionaries call it
INTEGER_FIELDS = {0: "number", 1: "clicks", 3: "button", 8: "repeat", 9: "keycode", 11: "dy", 12: "dx", 39: "target process",
                  40: "target process", 41: "source process", 42: "user data", 88: "precise", 91: "window number",
                  92: "window number", 93: "dy", 94: "dx", 96: "dy", 97: "dx", 99: "phase", 123: "momentumPhase"}


def _screen_height(R: Runtime) -> float:
    from .screens import first

    return first().frame[3]


def _event(L, i: int = 0) -> dict:
    return _info(L.m.objc, L.arg(i))


def _make(R: Runtime, info: dict) -> int:
    ev = R.alloc(R.host("__CGEvent"))
    R.state[ev] = info
    return ev


@method("NSEvent", "CGEvent")
def _ev_cg(R, obj, sel):
    from .appkit import window

    e = _info(R, obj)
    x, y = e.get("location", (0.0, 0.0))
    if e.get("window"):
        f = window(R, e["window"]).frame
        x, y = x + f[0], y + f[1]
    R.ret(_make(R, {**e, "at": (x, _screen_height(R) - y)}))


@_cls_new("NSEvent", "eventWithCGEvent:")
def _ev_from_cg(R, cls, sel):
    info = _info(R, R.x(2))
    if "type" not in info:
        return R.ret(0)
    x, y = info.get("at", (0.0, 0.0))
    rest = {k: v for k, v in info.items() if isinstance(k, str) and k not in ("type", "at", "window", "location")}
    R.ret(new_event(R, info["type"], 0, location=(x, _screen_height(R) - y), **rest))


def _key_info(code: int, flags: int, down: bool) -> dict:
    pair = KEYS.get(code, "")
    plain = pair[1 if flags & SHIFT else 0] if len(pair) > 1 else pair[:1]
    text = plain.upper() if flags & CAPS else plain
    if flags & CONTROL and "@" <= text.upper() <= "_":
        text = chr(ord(text.upper()) & 31)
    return {"type": KEY_DOWN if down else KEY_UP, "keycode": code, "chars": text, "plain": plain}


@libc("CGEventCreate")
def _create(L):
    R = L.m.objc
    x, y = events(R).pointer
    L.ret(_make(R, {"type": 0, "flags": events(R).flags, "time": time.monotonic(), "at": (x, _screen_height(R) - y)}))


@libc("CGEventCreateKeyboardEvent")
def _create_key(L):
    R, code, down = L.m.objc, L.arg(1) & 0xFFFF, bool(L.arg(2) & 0xFF)
    flags = events(R).flags
    info = {"flags": flags, "time": time.monotonic(), **_key_info(code, flags, down)}
    if code in MODIFIER_KEYS:
        info["type"] = FLAGS_CHANGED
        info["flags"] = flags | MODIFIER_KEYS[code] if down else flags & ~MODIFIER_KEYS[code]
    L.ret(_make(R, info))


@libc("CGEventCreateMouseEvent")
def _create_mouse(L):
    R = L.m.objc
    L.ret(_make(R, {"type": L.arg(1) & 0xFFFFFFFF, "flags": events(R).flags, "time": time.monotonic(),
                    "at": (R.d(0), R.d(1)), "button": L.arg(2) & 0xFFFFFFFF, "clicks": 1}))


@libc("CGEventCreateScrollWheelEvent2", "CGEventCreateScrollWheelEvent")
def _create_wheel(L):
    """The first form's wheel amounts are variadic: on the stack."""
    R = L.m.objc

    def i32(v):
        v &= 0xFFFFFFFF
        return v - (1 << 32) if v >> 31 else v
    n = L.arg(2) & 0xFFFFFFFF
    amounts = [L.m.u64(L.m.sp + 8 * i) for i in range(n)] if L.stub_kind == "CGEventCreateScrollWheelEvent" else \
        [L.arg(3 + i) for i in range(n)]
    dy, dx = ([i32(a) for a in amounts] + [0, 0])[:2]
    L.ret(_make(R, {"type": 22, "flags": events(R).flags, "time": time.monotonic(), "dx": float(dx), "dy": float(dy)}))


@libc("CGEventCreateCopy")
def _copy(L):
    L.ret(_make(L.m.objc, dict(_event(L))))


@libc("CGEventGetType")
def _type(L):
    L.ret(_event(L).get("type", 0))


@libc("CGEventSetType")
def _set_type(L):
    _event(L)["type"] = L.arg(1) & 0xFFFFFFFF


@libc("CGEventGetFlags")
def _get_flags(L):
    L.ret(_event(L).get("flags", 0))


@libc("CGEventSetFlags")
def _set_flags(L):
    e = _event(L)
    e["flags"] = L.arg(1)
    if e.get("type") in (KEY_DOWN, KEY_UP) and not e.get("own text"):
        e.update(_key_info(e.get("keycode", 0), L.arg(1), e["type"] == KEY_DOWN))


@libc("CGEventGetTimestamp")
def _timestamp(L):
    L.ret(int(_event(L).get("time", 0.0) * 1e9))


@libc("CGEventSetTimestamp")
def _set_timestamp(L):
    _event(L)["time"] = L.arg(1) / 1e9


@libc("CGEventGetLocation", "CGEventGetUnflippedLocation")
def _location(L):
    R = L.m.objc
    x, y = _event(L).get("at", (0.0, 0.0))
    R.ret_d(x, _screen_height(R) - y if L.stub_kind == "CGEventGetUnflippedLocation" else y)


@libc("CGEventSetLocation")
def _set_location(L):
    _event(L)["at"] = (L.m.objc.d(0), L.m.objc.d(1))


@libc("CGEventGetIntegerValueField")
def _get_integer(L):
    L.ret(int(_event(L).get(INTEGER_FIELDS.get(L.arg(1) & 0xFFFFFFFF, L.arg(1) & 0xFFFFFFFF), 0)) & 0xFFFFFFFFFFFFFFFF)


@libc("CGEventSetIntegerValueField")
def _set_integer(L):
    v = L.arg(2)
    field = L.arg(1) & 0xFFFFFFFF
    _event(L)[INTEGER_FIELDS.get(field, field)] = v - (1 << 64) if v >> 63 else v


@libc("CGEventGetDoubleValueField")
def _get_double(L):
    field = L.arg(1) & 0xFFFFFFFF
    L.m.objc.ret_d(float(_event(L).get(INTEGER_FIELDS.get(field, field), 0)))


@libc("CGEventSetDoubleValueField")
def _set_double(L):
    field = L.arg(1) & 0xFFFFFFFF
    _event(L)[INTEGER_FIELDS.get(field, field)] = L.m.objc.d(0)


@libc("CGEventKeyboardGetUnicodeString")
def _get_text(L):
    data = _event(L).get("chars", "").encode("utf-16-le")[:2 * L.arg(1)]
    if L.arg(2):
        L.m.write(L.arg(2), struct.pack("<Q", len(data) // 2))
    if L.arg(3):
        L.m.write(L.arg(3), data)


@libc("CGEventKeyboardSetUnicodeString")
def _set_text(L):
    text = L.m.read(L.arg(2), 2 * L.arg(1)).decode("utf-16-le", "replace")
    _event(L).update({"chars": text, "plain": text, "own text": True})


@libc("CGEventPost", "CGEventPostToPid", "CGEventPostToPSN", "CGEventTapPostEvent")
def _post(L):
    from .appkit import app_state, window

    R = L.m.objc
    info = _event(L, 1)
    if "type" not in info:
        return
    st = app_state(R)
    x, y = info.get("at", (0.0, 0.0))
    y = _screen_height(R) - y
    win = next((w for w in reversed(st.windows) if window(R, w).visible), 0)
    if win and info["type"] not in (KEY_DOWN, KEY_UP, FLAGS_CHANGED):
        f = window(R, win).frame
        x, y = x - f[0], y - f[1]
    rest = {k: v for k, v in info.items() if k not in ("type", "at", "window", "location")}
    post(R, new_event(R, info["type"], win, location=(x, y), **rest))


# ======================================================================= sources and taps

@libc("CGEventSourceCreate", "CGEventCreateSourceFromEvent")
def _source(L):
    L.ret(L.m.objc.alloc(L.m.objc.host("__CGEventSource")))


@libc("CGEventSourceSetLocalEventsFilterDuringSuppressionState", "CGEventSourceSetLocalEventsSuppressionInterval",
      "CGEventSourceSetUserData", "CGEventSourceSetKeyboardType", "CGEventSetSource", "CGEventSourceSetPixelsPerLine")
def _source_setting(L):
    pass


@libc("CGEventTapCreate", "CGEventTapCreateForPid", "CGEventTapCreateForPSN")
def _tap(L):
    R = L.m.objc
    tap = R.alloc(R.host("__CGEventTap"))
    R.state[tap] = {"on": True}
    L.ret(tap)


@libc("CGEventTapEnable")
def _tap_enable(L):
    st = L.m.objc.state.get(L.arg(0))
    if isinstance(st, dict):
        st["on"] = bool(L.arg(1) & 0xFF)


@libc("CGEventTapIsEnabled")
def _tap_enabled(L):
    st = L.m.objc.state.get(L.arg(0))
    L.ret(1 if isinstance(st, dict) and st.get("on") else 0)


# ======================================================================= input contexts

host_class("NSTextInputContext", "NSObject")


@method("NSView", "inputContext")
def _input_context(R, obj, sel):
    """Views that take text input (NSTextInputClient) have one; there are no input methods behind it."""
    if not R.responds(obj, "insertText:replacementRange:"):
        return R.ret(0)
    key = ("input context", obj)
    if key not in R.data_cells:
        ctx = R.data_cells[key] = R.alloc(R.host("NSTextInputContext"))
        R.state[ctx] = {"client": obj}
    R.ret(R.data_cells[key])


@method("NSTextInputContext", "initWithClient:")
def _context_init(R, obj, sel):
    R.state[obj] = {"client": R.x(2)}
    R.ret(obj)


@method("NSTextInputContext", "client")
def _context_client(R, obj, sel):
    R.ret(R.state.get(obj, {}).get("client", 0))


@method("NSTextInputContext", "handleEvent:")
def _context_handle(R, obj, sel):
    client, ev = R.state.get(obj, {}).get("client", 0), R.x(2)
    if not client or _info(R, ev).get("type") != KEY_DOWN:
        return R.ret(0)
    from .appkit_events import interpret

    R.ret(1 if interpret(R, client, ev) else 0)


@method("NSTextInputContext", "activate", "deactivate", "discardMarkedText", "invalidateCharacterCoordinates",
        "textInputClientDidUpdateSelection", "textInputClientDidScroll", "setAcceptsGlyphInfo:",
        "setAllowedInputSourceLocales:", "setSelectedKeyboardInputSource:")
def _context_nothing(R, obj, sel):
    pass


@method("NSTextInputContext", "selectedKeyboardInputSource")
def _context_source(R, obj, sel):
    from .foundation import new_string

    R.ret(new_string(R, "com.apple.keylayout.US"))


@_cls_new("NSTextInputContext", "currentInputContext")
def _context_current(R, cls, sel):
    win = R.send(R.host("NSApplication").addr, "sharedApplication")
    win = R.send(win, "keyWindow")
    first = R.send(win, "firstResponder") if win else 0
    R.ret(R.send(first, "inputContext") if first and R.is_kind(first, "NSView") else 0)

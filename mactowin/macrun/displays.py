"""The displays, as CoreGraphics' display services see them; how long the user has been idle; the list of
windows on screen (the program's own)."""

from __future__ import annotations

import os
import struct

from . import appkit, screens
from .foundation import new_array, new_number, new_string
from .foundation_collections import new_dictionary
from .libsystem import libc
from .objc import Runtime

MAIN = 1                                                  # the display's number (also in NSScreen's description)


def _R(L) -> Runtime:
    return L.m.objc


def _screen(L, i: int = 0) -> screens.Screen:
    number = L.arg(i) & 0xFFFFFFFF
    return next((s for s in screens.screens() if s.number == number), screens.first())


def downwards(s: screens.Screen):
    """A screen's frame as CoreGraphics tells it: from the top left corner of the first one, downwards."""
    x, y, w, h = s.frame
    return x, screens.first().frame[3] - y - h, w, h


@libc("CGMainDisplayID", "CGDisplayPrimaryDisplay")
def _main(L):
    L.ret(MAIN)


@libc("CGDisplayUnitNumber")
def _unit(L):
    L.ret(_screen(L).number)


def _give(L, found, most_at: int) -> None:
    most, ids, count = L.arg(most_at) & 0xFFFFFFFF, L.arg(most_at + 1), L.arg(most_at + 2)
    if ids:
        found = found[:most]
        L.m.write(ids, struct.pack(f"<{len(found)}I", *(s.number for s in found)))
    if count:
        L.m.write(count, struct.pack("<I", len(found)))
    L.ret(0)


@libc("CGGetActiveDisplayList", "CGGetOnlineDisplayList")
def _list(L):
    _give(L, screens.screens(), 0)


@libc("CGGetDisplaysWithPoint", "CGGetDisplaysWithRect")
def _with_point(L):
    x, y = L.m.d(0), L.m.d(1)
    w, h = (L.m.d(2), L.m.d(3)) if L.stub_kind.endswith("Rect") else (0.0, 0.0)
    found = []
    for s in screens.screens():
        sx, sy, sw, sh = downwards(s)
        if x < sx + sw and x + w >= sx and y < sy + sh and y + h >= sy:
            found.append(s)
    _give(L, found, 0)


@libc("CGDisplayIsMain")
def _is_main(L):
    L.ret(int(L.arg(0) & 0xFFFFFFFF == MAIN))


@libc("CGDisplayIsActive", "CGDisplayIsOnline", "CGDisplayIsBuiltin", "CGDisplayUsesOpenGLAcceleration")
def _yes(L):
    L.ret(1)


@libc("CGDisplayMirrorsDisplay", "CGDisplayIsAsleep", "CGDisplayIsStereo", "CGDisplayIsInMirrorSet", "CGDisplayVendorNumber",
      "CGDisplayModelNumber", "CGDisplaySerialNumber", "CGDisplayIOServicePort", "CGDisplayIsAlwaysInMirrorSet")
def _no(L):
    L.ret(0)


@libc("CGDisplayRotation")
def _rotation(L):
    _R(L).ret_d(0.0)


@libc("CGDisplayBounds")
def _bounds(L):
    _R(L).ret_d(*downwards(_screen(L)))


@libc("CGDisplayPixelsWide", "CGDisplayPixelsHigh")
def _pixels(L):
    L.ret(int(_screen(L).frame[2 if L.stub_kind.endswith("Wide") else 3]))


@libc("CGDisplayScreenSize")
def _millimetres(L):
    _x, _y, w, h = _screen(L).frame
    _R(L).ret_d(w / 72.0 * 25.4, h / 72.0 * 25.4)         # as points are measured: 72 an inch


@libc("CGCaptureAllDisplays", "CGReleaseAllDisplays", "CGDisplayCapture", "CGDisplayRelease", "CGDisplayHideCursor",
      "CGDisplayShowCursor", "CGDisplayRegisterReconfigurationCallback", "CGDisplayRemoveReconfigurationCallback")
def _done(L):
    L.ret(0)


# ======================================================================= the user

def idle_seconds() -> float:
    """Since the last key or movement of the mouse."""
    if os.name != "nt":
        return 0.0
    import ctypes

    class Last(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("time", ctypes.c_uint)]
    last = Last(ctypes.sizeof(Last), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last)):
        return 0.0
    return (ctypes.windll.kernel32.GetTickCount() - last.time & 0xFFFFFFFF) / 1000.0


@libc("CGEventSourceSecondsSinceLastEventType")
def _idle(L):
    _R(L).ret_d(idle_seconds())


@libc("CGEventSourceCounterForEventType")
def _counter(L):
    L.ret(0)


# ======================================================================= windows

@libc("CGWindowListCopyWindowInfo", "CGWindowListCreateDescriptionFromArray")
def _window_info(L):
    """The program's own windows, in front first: others are Windows programs."""
    R = _R(L)
    out = []
    for w in reversed(appkit.app_state(R).windows):
        ws = appkit.window(R, w)
        if not ws.visible or ws.closed:
            continue
        x, y, width, height = ws.frame
        bounds = {"X": x, "Y": screens.first().frame[3] - y - height, "Width": width, "Height": height}
        facts = {"kCGWindowNumber": new_number(R, R.send(w, "windowNumber") & 0xFFFFFFFF),
                 "kCGWindowOwnerPID": new_number(R, os.getpid()), "kCGWindowLayer": new_number(R, 0),
                 "kCGWindowAlpha": new_number(R, 1.0, "d"), "kCGWindowIsOnscreen": new_number(R, True),
                 "kCGWindowName": R.send(w, "title") or new_string(R, ""),
                 "kCGWindowOwnerName": R.send(R.send(R.host("NSProcessInfo").addr, "processInfo"), "processName"),
                 "kCGWindowBounds": new_dictionary(R, [(new_string(R, k), new_number(R, v, "d")) for k, v in bounds.items()])}
        out.append(new_dictionary(R, [(new_string(R, k), v) for k, v in facts.items()]))
    L.ret(new_array(R, out))


@libc("CGWindowListCreate")
def _window_list(L):
    R = _R(L)
    L.ret(new_array(R, []))


@libc("CGWindowListCreateImage", "CGWindowListCreateImageFromArray", "CGDisplayCreateImage", "CGDisplayCreateImageForRect")
def _window_image(L):
    L.ret(0)                                              # (as when the user does not allow recording the screen)


# CGWindowLevelKey, in order: base, minimum, desktop, backstop, normal, floating, torn off menu, dock, main menu,
# status, modal panel, pop-up menu, dragging, screen saver, maximum, overlay, help, utility, desktop icon, cursor, assistive
_LEVELS = [-0x80000000, -0x7FFFFFFF, -0x7FFFFFEC, -20, 0, 3, 3, 20, 24, 25, 8, 101, 500, 1000, 0x7FFFFFFF, 102, 200, 19,
           -0x7FFFFFD8, 0x7FFFFFEE, 1500]


@libc("CGWindowLevelForKey")
def _level(L):
    key = L.arg(0) & 0xFFFFFFFF
    L.ret(_LEVELS[key] & 0xFFFFFFFF if key < len(_LEVELS) else 0)


@libc("CGDisplayGammaTableCapacity")
def _gamma_capacity(L):
    L.ret(256)


@libc("CGGetDisplayTransferByTable")
def _gamma_get(L):
    # (display, capacity, float *red, *green, *blue, uint32_t *count)
    n = min(L.arg(1) & 0xFFFFFFFF, 256)
    straight = struct.pack(f"<{n}f", *(i / max(1, n - 1) for i in range(n)))
    for at in (L.arg(2), L.arg(3), L.arg(4)):
        if at and n:
            L.m.write(at, straight)
    if L.arg(5):
        L.m.write(L.arg(5), struct.pack("<I", n))
    L.ret(0)


@libc("CGSetDisplayTransferByTable", "CGSetDisplayTransferByFormula", "CGDisplayRestoreColorSyncSettings")
def _gamma_set(L):
    L.ret(0)                                              # (the colours of the screen stay as Windows has them)

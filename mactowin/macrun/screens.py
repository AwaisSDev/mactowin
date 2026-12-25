"""The screens of the computer: where they are (as a Mac tells it: from the bottom left corner of the first one,
upwards), and what of each the taskbar leaves free."""

from __future__ import annotations

import os
from typing import List, Optional, Tuple

from . import appkit
from .foundation import new_array, new_number, new_string, post_notification
from .foundation_collections import new_dictionary
from .objc import KNOWN_STRING_CONSTANTS, Runtime, classmethod_, method

Rect = Tuple[float, float, float, float]
KNOWN_STRING_CONSTANTS["_NSApplicationDidChangeScreenParametersNotification"] = \
    "NSApplicationDidChangeScreenParametersNotification"


class Screen:
    def __init__(self, number: int, frame: Rect, free: Optional[Rect] = None, name: str = "Display"):
        self.number, self.frame, self.free, self.name = number, frame, free or frame, name

    def __repr__(self) -> str:
        return f"Screen({self.number}, {self.frame}, {self.free})"


def from_corner(monitors) -> List[Screen]:
    """Screens from Windows' own numbers: (first?, (left, top, right, bottom), the same of the work area, name),
    downwards from the first one's top left corner."""
    monitors = sorted(monitors, key=lambda m: not m[0])
    height = monitors[0][1][3] - monitors[0][1][1]

    def turned(r) -> Rect:
        return float(r[0]), float(height - r[3]), float(r[2] - r[0]), float(r[3] - r[1])
    return [Screen(i, turned(whole), turned(free), name) for i, (_first, whole, free, name) in enumerate(monitors, 1)]


def _wanted() -> List[Screen]:
    """MACTOWIN_SCREEN=1920x1080 or 1920x1080/40,1280x1024+1920+0 (a taskbar of 40; where another one is), for
    trying things out without a display."""
    out = []
    for part in os.environ.get("MACTOWIN_SCREEN", "1440x900").split(","):
        size, *at = part.split("+")
        size, _, bar = size.partition("/")
        w, h = (float(n) for n in size.split("x"))
        x, y = (float(at[0]), float(at[1])) if len(at) > 1 else (0.0, 0.0)
        below = float(bar or 0)
        out.append(Screen(len(out) + 1, (x, y, w, h), (x, y + below, w, h - below)))
    return out


def _monitors():
    import ctypes
    from ctypes import wintypes as W

    class Info(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("whole", W.RECT), ("free", W.RECT), ("flags", W.DWORD), ("name", W.WCHAR * 32)]
    user32 = ctypes.WinDLL("user32")                       # type: ignore[attr-defined]
    found, kind = [], ctypes.WINFUNCTYPE(W.BOOL, W.HANDLE, W.HDC, ctypes.POINTER(W.RECT), W.LPARAM)  # type: ignore[attr-defined]

    def each(monitor, _dc, _rect, _data):
        info = Info(ctypes.sizeof(Info))
        if user32.GetMonitorInfoW(W.HANDLE(monitor), ctypes.byref(info)):
            a, b = info.whole, info.free
            found.append((bool(info.flags & 1), (a.left, a.top, a.right, a.bottom), (b.left, b.top, b.right, b.bottom),
                          info.name.replace("\\\\.\\", "")))
        return True
    user32.EnumDisplayMonitors(None, None, kind(each), 0)
    return found


_known: List[Screen] = []


def screens() -> List[Screen]:
    """All of them, the one with the origin first."""
    if not _known:
        if os.name == "nt" and os.environ.get("MACTOWIN_GUI") != "image" and not os.environ.get("MACTOWIN_SCREEN"):
            monitors = _monitors()
            _known[:] = from_corner(monitors) if monitors else _wanted()
        else:
            _known[:] = _wanted()
    return _known


def first() -> Screen:
    return screens()[0]


def _shared(a: Rect, b: Rect) -> float:
    return max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])) * max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))


def _away(s: Screen, x: float, y: float) -> float:
    fx, fy, fw, fh = s.frame
    return max(fx - x, 0.0, x - fx - fw) ** 2 + max(fy - y, 0.0, y - fy - fh) ** 2


def of_rect(r: Rect) -> Screen:
    """The screen that shows most of a rectangle, or else the nearest one."""
    best = max(screens(), key=lambda s: _shared(s.frame, r))
    return best if _shared(best.frame, r) else min(screens(), key=lambda s: _away(s, r[0] + r[2] / 2, r[1] + r[3] / 2))


def kept_on(r: Rect, s: Screen) -> Rect:
    """Where AppKit puts a window with a title bar that would stick out at the top, or be out of reach."""
    x, y, w, h = r
    fx, fy, fw, fh = s.free
    y = min(y, fy + fh - h)
    if h > fh:
        y, h = fy, fh
    return x, max(y, fy - h + 40.0), w, h


def changed(R: Runtime) -> None:
    """The user plugged in, took away or resized a screen, or moved the taskbar."""
    before = [(s.frame, s.free) for s in _known]
    _known.clear()
    if [(s.frame, s.free) for s in screens()] != before:
        app = appkit.app_state(R).app
        post_notification(R, "NSApplicationDidChangeScreenParametersNotification", app)


# ======================================================================= NSScreen

def _object(R: Runtime, s: Screen) -> int:
    known = R.data_cells.setdefault("screen-objects", {})
    if s.number not in known:
        known[s.number] = R.alloc(R.host("NSScreen"))
        R.state[("screen", known[s.number])] = s.number
    return known[s.number]


def _screen(R: Runtime, obj: int) -> Screen:
    number = R.state.get(("screen", obj), 1)
    return next((s for s in screens() if s.number == number), first())


@classmethod_("NSScreen", "mainScreen")
def _main(R, cls, sel):
    """The one with the window the user types in."""
    key = appkit.key_window(R)
    R.ret(_object(R, of_rect(appkit.window(R, key).frame) if key else first()))


@classmethod_("NSScreen", "screens")
def _all(R, cls, sel):
    R.ret(new_array(R, [_object(R, s) for s in screens()]))


@classmethod_("NSScreen", "deepestScreen")
def _deepest(R, cls, sel):
    R.ret(_object(R, first()))


@method("NSScreen", "frame", "visibleFrame")
def _frame(R, obj, sel):
    s = _screen(R, obj)
    R.ret_d(*(s.frame if sel == "frame" else s.free))


@method("NSScreen", "localizedName")
def _name(R, obj, sel):
    R.ret(new_string(R, _screen(R, obj).name))


@method("NSScreen", "maximumFramesPerSecond")
def _rate(R, obj, sel):
    R.ret(60)


@method("NSScreen", "colorSpace")
def _color_space(R, obj, sel):
    R.ret(R.send(R.host("NSColorSpace").addr, "sRGBColorSpace"))


@method("NSScreen", "maximumExtendedDynamicRangeColorComponentValue", "maximumPotentialExtendedDynamicRangeColorComponentValue",
        "maximumReferenceExtendedDynamicRangeColorComponentValue")
def _brightest(R, obj, sel):
    R.ret_d(0.0 if "Reference" in sel else 1.0)           # (white is as bright as it gets)


@method("NSScreen", "minimumRefreshInterval", "maximumRefreshInterval", "displayUpdateGranularity")
def _interval(R, obj, sel):
    R.ret_d(0.0 if sel.startswith("display") else 1 / 60)


@method("NSScreen", "canRepresentDisplayGamut:")
def _gamut(R, obj, sel):
    R.ret(int(R.x(2) == 2))                               # NSDisplayGamutSRGB


@method("NSScreen", "deviceDescription")
def _device(R, obj, sel):
    s = _screen(R, obj)
    value = R.host("NSValue").addr
    R.ret(new_dictionary(R, [
        (new_string(R, "NSScreenNumber"), new_number(R, s.number)),
        (new_string(R, "NSDeviceSize"), R.send(value, "valueWithSize:", fargs=s.frame[2:])),
        (new_string(R, "NSDeviceResolution"), R.send(value, "valueWithSize:", fargs=(72.0, 72.0))),
        (new_string(R, "NSDeviceBitsPerSample"), new_number(R, 8)),
        (new_string(R, "NSDeviceColorSpaceName"), new_string(R, "NSCalibratedRGBColorSpace")),
        (new_string(R, "NSDeviceIsScreen"), new_string(R, "YES"))]))


@method("NSWindow", "screen", "deepestScreen")
def _of_window(R, obj, sel):
    R.ret(_object(R, of_rect(appkit.window(R, obj).frame)))


@method("NSWindow", "constrainFrameRect:toScreen:")
def _constrain(R, obj, sel):
    r = tuple(R.d(i) for i in range(4))
    s = _screen(R, R.x(2)) if R.x(2) else of_rect(r)
    R.ret_d(*(kept_on(r, s) if appkit.window(R, obj).style & 1 else r))

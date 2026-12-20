"""AppKit drawing into bitmaps and PDF contexts: NSGraphicsContext over a CGContext and
+[NSGraphicsContext setCurrentContext:], NSColorSpace, a few more NSColor and NSBezierPath methods,
and CGPDFContext/CGDataConsumer (a PDF context draws nowhere yet: its pages come out empty).

While a bitmap context is current, AppKit's drawing (NSBezierPath, NSString, NSImage, NSRectFill...)
goes to that bitmap: the painter AppKit draws with is switched to the bitmap's, and device coordinates
follow the context (flipped or not) instead of the view being drawn.
"""

from __future__ import annotations

import math
import struct
from typing import Optional

from . import appkit
from . import coregraphics as cg
from .appkit import app_state
from .appkit_extras import APPKIT_MODULES
from .foundation_collections import _cls_new, _new
from .libsystem import libc
from .objc import Runtime, host_class

APPKIT_MODULES.add("appkit_drawing")

for _n, _s in (("NSColorSpace", "NSObject"), ("__CGDataConsumer", "NSObject")):
    host_class(_n, _s)


class _Surface:
    """Stands in for the view being drawn while a bitmap context is current: its size and flippedness."""

    def __init__(self, width: float, height: float, flipped: bool):
        self.frame = (0.0, 0.0, width, height)
        self.flipped = flipped
        self.obj = 0


class _TouchingPainter:
    """A bitmap's painter that notes each drawing operation, so the pixels reach the program's buffer."""

    def __init__(self, bitmap):
        self._b = bitmap

    def __getattr__(self, name):
        target = getattr(self._b.painter, name)
        if not callable(target):
            return target

        def call(*a, **k):
            r = target(*a, **k)
            self._b.touched()
            return r
        return call


def _gc_state(R: Runtime, obj: int) -> Optional[dict]:
    st = R.state.get(("gc", obj))
    return st if isinstance(st, dict) else None


@_cls_new("NSGraphicsContext", "graphicsContextWithCGContext:flipped:", "graphicsContextWithGraphicsPort:flipped:")
def _gc_with_cg(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[("gc", obj)] = {"cg": R.x(2), "flipped": bool(R.x(3) & 0xFF)}
    R.ret(obj)


@_cls_new("NSGraphicsContext", "setCurrentContext:")
def _gc_set_current(R, cls, sel):
    st = app_state(R)
    stack = R.data_cells.setdefault("gc-saved", [])
    gc = R.x(2)
    info = _gc_state(R, gc) if gc else None
    if info is None:
        # back to the drawing in progress (or none)
        if stack:
            st.painter, st.paint_view, R.data_cells["gc-current"] = stack.pop()
        else:
            R.data_cells["gc-current"] = 0
        return
    stack.append((st.painter, st.paint_view, R.data_cells.get("gc-current", 0)))
    R.data_cells["gc-current"] = gc
    c = cg._ctx(R, info["cg"])
    b = getattr(c, "bitmap", None) if c else None
    if b is not None:
        st.painter = _TouchingPainter(b)
        st.paint_view = _Surface(b.fmt.width, b.fmt.height, info["flipped"])
    else:
        st.painter, st.paint_view = None, _Surface(0, 0, info["flipped"])   # a PDF context: nowhere yet


@_new("NSGraphicsContext", "isFlipped")
def _gc_flipped(R, obj, sel):
    info = _gc_state(R, obj)
    if info is not None:
        return R.ret(1 if info["flipped"] else 0)
    v = app_state(R).paint_view
    R.ret(1 if v is not None and v.flipped else 0)


@_new("NSGraphicsContext", "isDrawingToScreen")
def _gc_to_screen(R, obj, sel):
    R.ret(0 if _gc_state(R, obj) else 1)


@_new("NSGraphicsContext", "flushGraphics", "setPatternPhase:", "setColorRenderingIntent:")
def _gc_noop(R, obj, sel):
    pass


def current_cg_override(R: Runtime) -> int:
    """The CGContext of the NSGraphicsContext made current with setCurrentContext:, if any."""
    gc = R.data_cells.get("gc-current", 0)
    info = _gc_state(R, gc) if gc else None
    return info["cg"] if info else 0


def _install_overrides() -> None:
    from .objc import _HOST_METHODS

    meta = _HOST_METHODS[("NSGraphicsContext", True)]
    inner_current = meta["currentContext"]

    def current(R, cls, sel):
        gc = R.data_cells.get("gc-current", 0)
        if gc:
            return R.ret(gc)
        inner_current(R, cls, sel)
    meta["currentContext"] = current

    inst = _HOST_METHODS[("NSGraphicsContext", False)]
    inner_cg = inst["CGContext"]

    def cg_context(R, obj, sel):
        info = _gc_state(R, obj)
        if info is not None:
            return R.ret(info["cg"])
        inner_cg(R, obj, sel)
    inst["CGContext"] = cg_context
    inst["graphicsPort"] = cg_context

    original = cg.current_context

    def current_context(R):
        override = current_cg_override(R)
        return override or original(R)
    cg.current_context = current_context


_install_overrides()


# ======================================================================= NSColorSpace

_SPACES = {"sRGBColorSpace": 3, "genericRGBColorSpace": 3, "deviceRGBColorSpace": 3, "displayP3ColorSpace": 3,
           "extendedSRGBColorSpace": 3, "adobeRGB1998ColorSpace": 3, "genericGrayColorSpace": 1,
           "deviceGrayColorSpace": 1, "genericGamma22GrayColorSpace": 1, "extendedGenericGamma22GrayColorSpace": 1,
           "genericCMYKColorSpace": 4, "deviceCMYKColorSpace": 4}

for _name, _n in _SPACES.items():
    def _space(R, cls, sel, _k=_name, _c=_n):
        cells = R.data_cells.setdefault("ns-color-spaces", {})
        if _k not in cells:
            obj = R.alloc(R.by_addr[cls])
            R.state[obj] = {"name": _k, "components": _c}
            cells[_k] = obj
        R.ret(cells[_k])
    _cls_new("NSColorSpace", _name)(_space)


@_new("NSColorSpace", "numberOfColorComponents")
def _space_components(R, obj, sel):
    st = R.state.get(obj)
    R.ret(st["components"] if isinstance(st, dict) else 3)


@_new("NSColorSpace", "colorSpaceModel")
def _space_model(R, obj, sel):
    st = R.state.get(obj)
    n = st["components"] if isinstance(st, dict) else 3
    R.ret({1: 0, 3: 1, 4: 2}.get(n, 1))       # NSColorSpaceModelGray / RGB / CMYK


@_new("NSColorSpace", "CGColorSpace")
def _space_cg(R, obj, sel):
    st = R.state.get(obj)
    sp = R.alloc(R.host("__CGColorSpace"))
    R.state[sp] = st["components"] if isinstance(st, dict) else 3
    R.ret(sp)


@_new("NSColorSpace", "localizedName")
def _space_name(R, obj, sel):
    from .foundation import new_string
    st = R.state.get(obj)
    R.ret(new_string(R, st["name"] if isinstance(st, dict) else "sRGB"))


@_new("NSColor", "colorSpace")
def _color_space(R, obj, sel):
    R.ret(R.send(R.host("NSColorSpace").addr, "sRGBColorSpace"))


# ======================================================================= more NSColor

@_cls_new("NSColor", "colorWithGenericGamma22White:alpha:", "colorWithCalibratedWhite:alpha:",
          "colorWithDeviceWhite:alpha:", "colorWithWhite:alpha:")
def _color_white(R, cls, sel):
    R.ret(appkit._color(R, (R.d(0), R.d(0), R.d(0), R.d(1))))


@_cls_new("NSColor", "colorWithColorSpace:components:count:")
def _color_components(R, cls, sel):
    n = R.x(4)
    vals = struct.unpack(f"<{n}d", R.m.read(R.x(3), 8 * n)) if n and R.x(3) else ()
    if n == 2:
        rgba = (vals[0], vals[0], vals[0], vals[1])
    elif n >= 4:
        rgba = tuple(vals[:4])
    elif n == 3:
        rgba = (*vals, 1.0)
    else:
        rgba = (0.0, 0.0, 0.0, 1.0)
    R.ret(appkit._color(R, rgba))


def _rgba(R: Runtime, obj: int):
    st = R.state.get(obj)
    return st if isinstance(st, tuple) and len(st) == 4 else (0.0, 0.0, 0.0, 1.0)


@_new("NSColor", "highlightWithLevel:", "shadowWithLevel:")
def _color_level(R, obj, sel):
    level = max(0.0, min(1.0, R.d(0)))
    target = 1.0 if sel.startswith("highlight") else 0.0
    r, g, b, a = _rgba(R, obj)
    R.ret(appkit._color(R, (r + (target - r) * level, g + (target - g) * level, b + (target - b) * level, a)))


# ======================================================================= NSBezierPath arcs

@_new("NSBezierPath", "appendBezierPathWithArcFromPoint:toPoint:radius:")
def _bp_arc_from(R, obj, sel):
    p = appkit._path(R, obj)
    x1, y1, x2, y2, r = R.d(0), R.d(1), R.d(2), R.d(3), R.d(4)
    x0, y0 = p.current[-1] if p.current else (x1, y1)
    pts = _tangent_arc((x0, y0), (x1, y1), (x2, y2), r)
    if not p.current:
        p.current.append(pts[0] if pts else (x1, y1))
    p.current.extend(pts)


def _tangent_arc(p0, p1, p2, r):
    """The arc of radius r tangent to p0-p1 and p1-p2 (PostScript arct): points from tangent to tangent."""
    v1 = (p0[0] - p1[0], p0[1] - p1[1])
    v2 = (p2[0] - p1[0], p2[1] - p1[1])
    l1, l2 = math.hypot(*v1), math.hypot(*v2)
    if l1 < 1e-9 or l2 < 1e-9 or r <= 0:
        return [p1]
    u1, u2 = (v1[0] / l1, v1[1] / l1), (v2[0] / l2, v2[1] / l2)
    cos_t = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))
    theta = math.acos(cos_t)
    if theta < 1e-6 or abs(theta - math.pi) < 1e-6:
        return [p1]
    d = r / math.tan(theta / 2)
    t1 = (p1[0] + u1[0] * d, p1[1] + u1[1] * d)
    t2 = (p1[0] + u2[0] * d, p1[1] + u2[1] * d)
    bis = (u1[0] + u2[0], u1[1] + u2[1])
    bl = math.hypot(*bis)
    dist = r / math.sin(theta / 2)
    c = (p1[0] + bis[0] / bl * dist, p1[1] + bis[1] / bl * dist)
    a1 = math.atan2(t1[1] - c[1], t1[0] - c[0])
    a2 = math.atan2(t2[1] - c[1], t2[0] - c[0])
    sweep = a2 - a1
    while sweep > math.pi:
        sweep -= 2 * math.pi
    while sweep < -math.pi:
        sweep += 2 * math.pi
    n = max(2, int(abs(sweep) / (math.pi / 24)) + 1)
    return [(c[0] + r * math.cos(a1 + sweep * i / n), c[1] + r * math.sin(a1 + sweep * i / n)) for i in range(n + 1)]


# ======================================================================= CGDataConsumer, CGPDFContext

@libc("CGDataConsumerCreateWithCFData", "CGDataConsumerCreateWithURL", "CGDataConsumerCreate")
def _consumer_create(L):
    R = L.m.objc
    obj = R.alloc(R.host("__CGDataConsumer"))
    R.state[obj] = {"target": L.arg(0), "kind": L.stub_kind}
    L.ret(obj)


@libc("CGDataConsumerRelease", "CGDataConsumerRetain")
def _consumer_retain(L):
    L.ret(L.arg(0))


@libc("CGPDFContextCreate", "CGPDFContextCreateWithURL")
def _pdf_context(L):
    R = L.m.objc
    obj = R.alloc(R.host("__CGContext"))
    box = struct.unpack("<4d", L.m.read(L.arg(1), 32)) if L.arg(1) else (0.0, 0.0, 612.0, 792.0)
    c = cg.ContextData(("pdf", obj))
    c.pdf_box = box
    R.state[obj] = c
    L.ret(obj)


@libc("CGPDFContextBeginPage", "CGPDFContextEndPage", "CGPDFContextClose", "CGContextBeginPage",
      "CGContextEndPage", "CGPDFContextSetURLForRect", "CGPDFContextAddDestinationAtPoint",
      "CGPDFContextSetDestinationForRect", "CGPDFContextAddDocumentMetadata")
def _pdf_noop(L):
    pass

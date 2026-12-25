"""Gradients: NSGradient, CGGradient, and CGShading with its CGFunction.

All are drawn as pictures inside the clip: a table of colours, and for every sample of the picture a position in it.
A gradient that runs straight across or down needs one row or column of samples; the others a coarse grid, which the
painter smooths when it enlarges it.
"""

from __future__ import annotations

import math
import struct
from typing import Callable, List, Optional, Sequence, Tuple

from . import coregraphics as cg
from .appkit import _color, app_state, rect_args
from .appkit_extras import APPKIT_MODULES, _color_rgba
from .foundation_collections import _items, _new
from .graphics import ContextData, PathData, apply, bounds_of, intersection, invert, transformed_rect
from .libsystem import libc
from .objc import Runtime, host_class

APPKIT_MODULES.add("gradients")
for _n in ("NSGradient", "__CGGradient", "__CGFunction", "__CGShading"):
    host_class(_n, "NSObject")

Stops = List[Tuple[float, tuple]]                          # (position from 0 to 1, RGBA), in order
STEPS = 256                                                # colours in a table
GRID = 128                                                 # samples each way, for gradients at an angle
BEFORE, AFTER = 1, 2                                       # kCGGradientDrawsBeforeStartLocation, ...AfterEndLocation


def color_at(stops: Stops, t: float) -> tuple:
    if t <= stops[0][0]:
        return stops[0][1]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if t <= b:
            k = (t - a) / (b - a) if b > a else 1.0
            return tuple(x + (y - x) * k for x, y in zip(ca, cb))
    return stops[-1][1]


def table_of(color: Callable[[float], tuple]) -> List[bytes]:
    return [bytes(int(max(0.0, min(1.0, v)) * 255 + 0.5) for v in color(i / (STEPS - 1))) for i in range(STEPS)]


def paint(c: ContextData, table: Sequence[bytes], where: Callable[[float, float], Optional[float]], extend: int,
          straight: str = "", within=None) -> None:
    """Fill the clip. where(x, y): the position of a point in user space, None for no colour there.
    straight: "x" or "y" when it depends on that coordinate of base space alone.
    within: a rectangle of user space outside which there is no colour."""
    if c.painter is None or c.gs.clip is None:
        return
    x, y, w, h = c.gs.clip if within is None else intersection(c.gs.clip, transformed_rect(c.gs.ctm, within))
    if w <= 0 or h <= 0:
        return
    back = invert(c.gs.ctm)
    fine = 2048 if straight else max(w, h) if w * h <= GRID * GRID * 2 else GRID
    nx = 1 if straight == "y" else math.ceil(min(w, fine))
    ny = 1 if straight == "x" else math.ceil(min(h, fine))
    clear, last, out = bytes(4), STEPS - 1, bytearray()
    for j in range(ny):
        py = y + h * (1 - (j + 0.5) / ny)                  # the top row first
        for i in range(nx):
            t = where(*apply(back, x + w * (i + 0.5) / nx, py))
            if t is None or t < 0 and not extend & BEFORE or t > 1 and not extend & AFTER:
                out += clear
            else:
                out += table[int(max(0.0, min(1.0, t)) * last + 0.5)]
    m, c.gs.ctm = c.gs.ctm, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    try:
        c.image((x, y, w, h), nx, ny, bytes(out))
    finally:
        c.gs.ctm = m


def linear(c: ContextData, table, p0, p1, extend: int) -> None:
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = dx * dx + dy * dy
    if length < 1e-12:
        return
    a, b, cc, d, _tx, _ty = invert(c.gs.ctm)
    along_x, along_y = abs(a * dx + b * dy), abs(cc * dx + d * dy)     # how it changes along base space's axes
    straight = "y" if along_x < 1e-6 * along_y else "x" if along_y < 1e-6 * along_x else ""
    paint(c, table, lambda x, y: ((x - p0[0]) * dx + (y - p0[1]) * dy) / length, extend, straight)


def radial(c: ContextData, table, c0, r0: float, c1, r1: float, extend: int) -> None:
    """The circles from (c0, r0) to (c1, r1); where several cover a point, the last one shows."""
    dx, dy, dr = c1[0] - c0[0], c1[1] - c0[1], r1 - r0
    a = dx * dx + dy * dy - dr * dr

    def where(x: float, y: float) -> Optional[float]:
        px, py = x - c0[0], y - c0[1]
        b, k = px * dx + py * dy + r0 * dr, px * px + py * py - r0 * r0
        if abs(a) < 1e-9:
            found = [k / (2 * b)] if abs(b) > 1e-12 else []
        else:
            root = b * b - a * k
            if root < 0:
                return None
            root = math.sqrt(root)
            found = sorted(((b + root) / a, (b - root) / a), reverse=True)
        for t in found:
            if r0 + t * dr >= 0 and (t >= 0 or extend & BEFORE) and (t <= 1 or extend & AFTER):
                return t
        return None
    corners = [(x + s * r, y + s * r) for (x, y), r in ((c0, r0), (c1, r1)) for s in (-1, 1)]
    outwards = extend and (abs(dr) < 1e-9 or extend & (AFTER if dr > 0 else BEFORE) or abs(dx) + abs(dy) > 1e-9)
    paint(c, table, where, extend, within=None if outwards else bounds_of(corners))


# ======================================================================= NSGradient

class Gradient:
    def __init__(self, stops: Stops, table: Optional[List[bytes]] = None):
        self.stops = sorted(stops, key=lambda s: s[0]) or [(0.0, (0.0, 0.0, 0.0, 1.0))]
        self._table = table

    @property
    def table(self) -> List[bytes]:
        if self._table is None:
            self._table = table_of(lambda t: color_at(self.stops, t))
        return self._table


def _gradient(R: Runtime, obj: int) -> Gradient:
    g = R.state.get(obj)
    return g if isinstance(g, Gradient) else Gradient([])


def _spread(colors) -> Stops:
    n = max(1, len(colors) - 1)
    return [(i / n, c) for i, c in enumerate(colors)]


@_new("NSGradient", "initWithStartingColor:endingColor:")
def _ng_two(R, obj, sel):
    R.state[obj] = Gradient([(0.0, _color_rgba(R, R.x(2))), (1.0, _color_rgba(R, R.x(3)))])
    R.ret(obj)


@_new("NSGradient", "initWithColors:")
def _ng_colors(R, obj, sel):
    R.state[obj] = Gradient(_spread([_color_rgba(R, c) for c in _items(R, R.x(2))]))
    R.ret(obj)


@_new("NSGradient", "initWithColors:atLocations:colorSpace:")
def _ng_locations(R, obj, sel):
    colors = [_color_rgba(R, c) for c in _items(R, R.x(2))]
    at = struct.unpack(f"<{len(colors)}d", R.m.read(R.x(3), 8 * len(colors)))
    R.state[obj] = Gradient(list(zip(at, colors)))
    R.ret(obj)


@_new("NSGradient", "initWithColorsAndLocations:")
def _ng_variadic(R, obj, sel):
    """color, location, color, location, ..., nil: all but the first color on the stack."""
    stops, color, at = [], R.x(2), R.m.variadic(R.m.sp, "dq" * 32)
    while color:
        stops.append((struct.unpack("<d", R.m.read(at, 8))[0], _color_rgba(R, color)))
        color, at = R.m.u64(at + 8), at + 16
    R.state[obj] = Gradient(stops)
    R.ret(obj)


@_new("NSGradient", "copy", "copyWithZone:")
def _ng_copy(R, obj, sel):
    R.ret(obj)


@_new("NSGradient", "numberOfColorStops")
def _ng_count(R, obj, sel):
    R.ret(len(_gradient(R, obj).stops))


@_new("NSGradient", "getColor:location:atIndex:")
def _ng_stop(R, obj, sel):
    at, rgba = _gradient(R, obj).stops[R.x(4)]
    if R.x(2):
        R.m.put_u64(R.x(2), _color(R, rgba))
    if R.x(3):
        R.m.write(R.x(3), struct.pack("<d", at))


@_new("NSGradient", "interpolatedColorAtLocation:")
def _ng_color_at(R, obj, sel):
    R.ret(_color(R, color_at(_gradient(R, obj).stops, R.d(0))))


def _inside(R: Runtime, path: PathData, even_odd: bool, draw: Callable[[ContextData], None]) -> None:
    c = app_state(R).drawing.ctx
    if c.painter is None:
        return
    c.save()
    c.clip_path(path.transformed(c.gs.ctm), even_odd)
    draw(c)
    c.restore()


def _ends(rect, angle: float):
    """Where a gradient at an angle starts and ends, so that it goes from corner to corner of a rectangle."""
    x, y, w, h = rect
    a = math.radians(angle % 360)
    dx, dy = math.cos(a), math.sin(a)
    half = (abs(w * dx) + abs(h * dy)) / 2
    cx, cy = x + w / 2, y + h / 2
    return (cx - dx * half, cy - dy * half), (cx + dx * half, cy + dy * half)


def _target(R: Runtime, sel: str):
    """(path, even-odd, rectangle, index of the next number) of drawInRect:... or drawInBezierPath:..."""
    if "BezierPath" in sel:
        from .bezier import _setting, path_of

        p = path_of(R, R.x(2))
        return p.data, _setting(R, p, "WindingRule") == 1, p.data.bounds() or (0.0, 0.0, 0.0, 0.0), 0
    path = PathData()
    path.rect(*rect_args(R))
    return path, False, rect_args(R), 4


@_new("NSGradient", "drawInRect:angle:", "drawInBezierPath:angle:")
def _ng_draw(R, obj, sel):
    path, even_odd, box, n = _target(R, sel)
    p0, p1 = _ends(box, R.d(n))
    table = _gradient(R, obj).table
    _inside(R, path, even_odd, lambda c: linear(c, table, p0, p1, BEFORE | AFTER))


@_new("NSGradient", "drawInRect:relativeCenterPosition:", "drawInBezierPath:relativeCenterPosition:")
def _ng_draw_radial(R, obj, sel):
    path, even_odd, (x, y, w, h), n = _target(R, sel)
    cx, cy = x + w / 2 * (1 + R.d(n)), y + h / 2 * (1 + R.d(n + 1))
    r = max(math.hypot(cx - px, cy - py) for px in (x, x + w) for py in (y, y + h))
    table = _gradient(R, obj).table
    _inside(R, path, even_odd, lambda c: radial(c, table, (cx, cy), 0.0, (cx, cy), r, BEFORE | AFTER))


@_new("NSGradient", "drawFromPoint:toPoint:options:")
def _ng_draw_line(R, obj, sel):
    linear(app_state(R).drawing.ctx, _gradient(R, obj).table, (R.d(0), R.d(1)), (R.d(2), R.d(3)), R.x(2))


@_new("NSGradient", "drawFromCenter:radius:toCenter:radius:options:")
def _ng_draw_circles(R, obj, sel):
    radial(app_state(R).drawing.ctx, _gradient(R, obj).table, (R.d(0), R.d(1)), R.d(2), (R.d(3), R.d(4)), R.d(5), R.x(2))


# ======================================================================= CGGradient

def _new_gradient(L, stops: Stops) -> None:
    R = L.m.objc
    obj = R.alloc(R.host("__CGGradient"))
    R.state[obj] = Gradient(stops)
    L.ret(obj)


def _locations(L, ptr: int, n: int) -> List[float]:
    return list(struct.unpack(f"<{n}d", L.m.read(ptr, 8 * n))) if ptr else [i / max(1, n - 1) for i in range(n)]


@libc("CGGradientCreateWithColors")
def _cg_gradient_colors(L):
    # (space, CFArrayRef colors, const CGFloat *locations)
    R = L.m.objc
    colors = [_color_rgba(R, c) for c in _items(R, L.arg(1))]
    _new_gradient(L, list(zip(_locations(L, L.arg(2), len(colors)), colors)))


@libc("CGGradientCreateWithColorComponents")
def _cg_gradient_components(L):
    # (space, const CGFloat *components, const CGFloat *locations, size_t count)
    n, count = L.m.objc.state.get(L.arg(0)) or 3, L.arg(3)
    v = struct.unpack(f"<{(n + 1) * count}d", L.m.read(L.arg(1), 8 * (n + 1) * count))
    colors = [cg.from_components(v[i * (n + 1):(i + 1) * (n + 1)], n) for i in range(count)]
    _new_gradient(L, list(zip(_locations(L, L.arg(2), count), colors)))


@libc("CGGradientRetain", "CGGradientRelease", "CGFunctionRetain", "CGFunctionRelease", "CGShadingRetain",
      "CGShadingRelease")
def _cg_retain(L):
    L.ret(L.arg(0))


@cg.on_context("CGContextDrawLinearGradient")
def _cg_draw_linear(R, L, c):
    linear(c, _gradient(R, L.arg(1)).table, (R.d(0), R.d(1)), (R.d(2), R.d(3)), L.arg(2) & 0xFFFFFFFF)


@cg.on_context("CGContextDrawRadialGradient")
def _cg_draw_radial(R, L, c):
    radial(c, _gradient(R, L.arg(1)).table, (R.d(0), R.d(1)), R.d(2), (R.d(3), R.d(4)), R.d(5), L.arg(2) & 0xFFFFFFFF)


# ======================================================================= CGFunction, CGShading

@libc("CGFunctionCreate")
def _cg_function(L):
    # (void *info, size_t inputs, const CGFloat *domain, size_t outputs, const CGFloat *range, callbacks *)
    R = L.m.objc
    obj = R.alloc(R.host("__CGFunction"))
    domain = struct.unpack("<2d", L.m.read(L.arg(2), 16)) if L.arg(2) else (0.0, 1.0)
    R.state[obj] = {"info": L.arg(0), "domain": domain, "outputs": L.arg(3), "evaluate": L.m.u64(L.arg(5) + 8)}
    L.ret(obj)


def _sampled(L, function: int, domain, components: int) -> List[bytes]:
    """The colours a CGFunction gives over a domain, asked for at 65 places."""
    f = L.m.objc.state.get(function)
    if not isinstance(f, dict) or not f["evaluate"]:
        return table_of(lambda t: (0.0, 0.0, 0.0, 1.0))
    n, stops, cell = f["outputs"], [], L.malloc_(8 + 8 * f["outputs"])
    for i in range(65):
        t = i / 64
        L.m.write(cell, struct.pack("<d", domain[0] + (domain[1] - domain[0]) * t))
        L.m.call(f["evaluate"], f["info"], cell, cell + 8)
        v = struct.unpack(f"<{n}d", L.m.read(cell + 8, 8 * n))
        stops.append((t, cg.from_components(v if n > components else v + (1.0,), components)))
    L.free_(cell)
    return table_of(lambda t: color_at(stops, t))


@libc("CGShadingCreateAxial", "CGShadingCreateRadial")
def _cg_shading(L):
    # Axial(space, start, end, function, extendStart, extendEnd)
    # Radial(space, start, startRadius, end, endRadius, function, extendStart, extendEnd)
    R = L.m.objc
    obj = R.alloc(R.host("__CGShading"))
    f, axial = R.state.get(L.arg(1)), L.stub_kind.endswith("Axial")
    where = tuple(R.d(i) for i in range(4 if axial else 6))
    extend = (BEFORE if L.arg(2) & 0xFF else 0) | (AFTER if L.arg(3) & 0xFF else 0)
    table = _sampled(L, L.arg(1), f["domain"] if isinstance(f, dict) else (0.0, 1.0), R.state.get(L.arg(0)) or 3)
    R.state[obj] = (table, extend, where)
    L.ret(obj)


@cg.on_context("CGContextDrawShading")
def _cg_draw_shading(R, L, c):
    s = R.state.get(L.arg(1))
    if not isinstance(s, tuple):
        return
    table, extend, v = s
    if len(v) == 4:
        linear(c, table, v[:2], v[2:], extend)
    else:
        radial(c, table, v[:2], v[2], v[3:5], v[5], extend)

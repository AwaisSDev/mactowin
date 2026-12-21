"""CoreGraphics and CoreText: Quartz drawing and text layout, painted by the GUI backend.

A program draws through a CGContext (from [[NSGraphicsContext currentContext] CGContext] in -drawRect:).
mactowin's CGContext keeps Quartz's graphics state (current transformation matrix, colors, line
width, alpha, text position, a save/restore stack) and the current path; filling and stroking
transform the path to the view's coordinates and paint it with the backend's painter (GDI on
Windows, Pillow offscreen), the way NSBezierPath does.

CoreText lays out attributed strings: CTFont is NSFont (toll-free bridged on macOS too), CTLine draws a
run of styled text at the text position, CTFramesetter wraps text into a frame.

Calling convention notes (arm64): CGPoint/CGSize/CGRect are homogeneous float aggregates, passed and
returned in d0-d7; a CGAffineTransform (six CGFloats, 48 bytes) is passed by reference and returned
through the indirect-result register x8.
"""

from __future__ import annotations

import math
import struct
from typing import List, Optional, Tuple

from .appkit import app_state, painter, to_device
from .foundation import new_string, py_str
from .libsystem import libc
from .objc import Runtime, classmethod_, data_provider, host_class, method

Point = Tuple[float, float]
Matrix = Tuple[float, float, float, float, float, float]   # a, b, c, d, tx, ty
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

for _n in ("__CGContext", "__CGColor", "__CGColorSpace", "__CGPath", "__CTLine", "__CTFramesetter", "__CTFrame",
           "NSAttributedString"):
    host_class(_n, "NSObject")
host_class("__CGMutablePath", "__CGPath")
host_class("NSMutableAttributedString", "NSAttributedString")


def _R(L) -> Runtime:
    return L.m.objc


# ======================================================================= affine transforms

def concat(m1: Matrix, m2: Matrix) -> Matrix:
    """m1 then m2 (Quartz's CGAffineTransformConcat)."""
    a1, b1, c1, d1, x1, y1 = m1
    a2, b2, c2, d2, x2, y2 = m2
    return (a1 * a2 + b1 * c2, a1 * b2 + b1 * d2, c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            x1 * a2 + y1 * c2 + x2, x1 * b2 + y1 * d2 + y2)


def apply(m: Matrix, x: float, y: float) -> Point:
    a, b, c, d, tx, ty = m
    return a * x + c * y + tx, b * x + d * y + ty


def invert(m: Matrix) -> Matrix:
    a, b, c, d, tx, ty = m
    det = a * d - b * c
    if abs(det) < 1e-12:
        return m
    ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
    return ia, ib, ic, id_, -(tx * ia + ty * ic), -(tx * ib + ty * id_)


def _read_matrix(R: Runtime, addr: int) -> Matrix:
    return struct.unpack("<6d", R.m.read(addr, 48)) if addr else IDENTITY


def _ret_matrix(R: Runtime, m: Matrix) -> None:
    R.m.write(R.x(8), struct.pack("<6d", *m))


# ======================================================================= paths

class PathData:
    """Subpaths as point lists (curves and arcs flattened); each with a closed flag."""

    def __init__(self):
        self.subpaths: List[Tuple[List[Point], bool]] = []
        self.current: List[Point] = []

    def move(self, p: Point) -> None:
        self.flush()
        self.current = [p]

    def line(self, p: Point) -> None:
        if not self.current:
            self.current = [p]
        else:
            self.current.append(p)

    def close(self) -> None:
        if self.current:
            self.subpaths.append((self.current, True))
            start = self.current[0]
            self.current = [start]

    def flush(self) -> None:
        if len(self.current) > 1:
            self.subpaths.append((self.current, False))
        self.current = []

    def all(self) -> List[Tuple[List[Point], bool]]:
        self.flush()
        return list(self.subpaths)

    def last(self) -> Point:
        return self.current[-1] if self.current else (0.0, 0.0)

    def bounds(self):
        pts = [p for sp, _c in self.subpaths for p in sp] + self.current
        if not pts:
            return (math.inf, math.inf, 0.0, 0.0)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    def copy(self) -> "PathData":
        p = PathData()
        p.subpaths = [(list(sp), c) for sp, c in self.subpaths]
        p.current = list(self.current)
        return p


def _rect_points(x, y, w, h) -> List[Point]:
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def _ellipse_points(x, y, w, h, n: int = 48) -> List[Point]:
    cx, cy, rx, ry = x + w / 2, y + h / 2, w / 2, h / 2
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _arc_points(cx, cy, r, start, end, clockwise: bool) -> List[Point]:
    # Quartz: with y up, "clockwise" runs from start to end with decreasing angles
    if clockwise:
        while end > start:
            end -= 2 * math.pi
    else:
        while end < start:
            end += 2 * math.pi
    sweep = end - start
    n = max(2, int(abs(sweep) / (math.pi / 24)) + 1)
    return [(cx + r * math.cos(start + sweep * i / n), cy + r * math.sin(start + sweep * i / n)) for i in range(n + 1)]


def _cubic(p0, p1, p2, p3, n: int = 16) -> List[Point]:
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


def _quad(p0, p1, p2, n: int = 12) -> List[Point]:
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return out


# ======================================================================= the context

class GState:
    def __init__(self):
        self.ctm: Matrix = IDENTITY
        self.fill = (0.0, 0.0, 0.0, 1.0)
        self.stroke = (0.0, 0.0, 0.0, 1.0)
        self.line_width = 1.0
        self.alpha = 1.0
        self.text_pos: Point = (0.0, 0.0)
        self.font = (12.0, False)

    def copy(self) -> "GState":
        g = GState()
        g.__dict__.update(self.__dict__)
        return g


class ContextData:
    def __init__(self, pass_id):
        self.pass_id = pass_id
        self.gs = GState()
        self.stack: List[GState] = []
        self.path = PathData()           # in the context's user space at the time each point was added


def _ctx(R: Runtime, obj: int) -> Optional[ContextData]:
    c = R.state.get(obj)
    return c if isinstance(c, ContextData) else None


def current_context(R: Runtime) -> int:
    """The CGContext of the drawing in progress (fresh graphics state for each drawRect:)."""
    st = app_state(R)
    pass_id = (id(st.painter), id(st.paint_view))
    obj = R.data_cells.get("cg_context")
    if obj is None:
        obj = R.data_cells["cg_context"] = R.alloc(R.host("__CGContext"))
    c = _ctx(R, obj)
    if c is None or c.pass_id != pass_id:
        R.state[obj] = ContextData(pass_id)
    return obj


@method("NSGraphicsContext", "CGContext", "graphicsPort")
def _gc_cgcontext(R, obj, sel):
    R.ret(current_context(R))


@libc("NSGraphicsGetCurrentContext", "UIGraphicsGetCurrentContext")
def _graphics_current(L):
    L.ret(current_context(_R(L)))


def target(R: Runtime, c: Optional[ContextData]):
    """(painter, user-space-after-CTM -> device point) for a context: the view being drawn, or a
    bitmap context's own pixels (coregraphics_image)."""
    b = getattr(c, "bitmap", None) if c is not None else None
    if b is not None:
        return b.painter, b.device
    return painter(R), (lambda x, y: to_device(R, x, y))


def touched(c: Optional[ContextData]) -> None:
    b = getattr(c, "bitmap", None) if c is not None else None
    if b is not None:
        b.touched()


def _device(R: Runtime, c: ContextData, pts: List[Point]) -> List[Point]:
    dev = target(R, c)[1]
    return [dev(x, y) for x, y in pts]


def _color(c: ContextData, rgba) -> tuple:
    r, g, b, a = (list(rgba) + [1.0] * 4)[:4]
    return (r, g, b, a * c.gs.alpha)


def _scale(m: Matrix) -> float:
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0


def _paint(R: Runtime, c: ContextData, subpaths, fill: bool, stroke: bool) -> None:
    p = target(R, c)[0]
    if p is None:
        return
    touched(c)
    for pts, closed in subpaths:
        dev = _device(R, c, pts)
        if fill and len(dev) >= 3:
            p.polygon(dev, _color(c, c.gs.fill))
        if stroke and len(dev) >= 2:
            p.polyline(dev, _color(c, c.gs.stroke), max(1.0, c.gs.line_width * _scale(c.gs.ctm)), closed)


def _user_pts(c: ContextData, pts: List[Point]) -> List[Point]:
    return [apply(c.gs.ctm, x, y) for x, y in pts]


def _rect_arg(R: Runtime, first: int = 0):
    return tuple(R.d(first + i) for i in range(4))


@libc("CGContextSaveGState")
def _cg_save(L):
    c = _ctx(_R(L), L.arg(0))
    if c:
        c.stack.append(c.gs.copy())


@libc("CGContextRestoreGState")
def _cg_restore(L):
    c = _ctx(_R(L), L.arg(0))
    if c and c.stack:
        c.gs = c.stack.pop()


@libc("CGContextSetRGBFillColor", "CGContextSetRGBStrokeColor")
def _cg_set_rgb(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        rgba = (R.d(0), R.d(1), R.d(2), R.d(3))
        if "Fill" in L.stub_kind:
            c.gs.fill = rgba
        else:
            c.gs.stroke = rgba


@libc("CGContextSetGrayFillColor", "CGContextSetGrayStrokeColor")
def _cg_set_gray(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        rgba = (R.d(0), R.d(0), R.d(0), R.d(1))
        if "Fill" in L.stub_kind:
            c.gs.fill = rgba
        else:
            c.gs.stroke = rgba


@libc("CGContextSetFillColorWithColor", "CGContextSetStrokeColorWithColor")
def _cg_set_color(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    rgba = R.state.get(L.arg(1)) if L.arg(1) else None
    if c and isinstance(rgba, tuple):
        if "Fill" in L.stub_kind:
            c.gs.fill = rgba
        else:
            c.gs.stroke = rgba


@libc("CGContextSetFillColor", "CGContextSetStrokeColor")
def _cg_set_components(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c and L.arg(1):
        rgba = struct.unpack("<4d", L.m.read(L.arg(1), 32))
        if "Fill" in L.stub_kind:
            c.gs.fill = rgba
        else:
            c.gs.stroke = rgba


@libc("CGContextSetLineWidth")
def _cg_line_width(L):
    c = _ctx(_R(L), L.arg(0))
    if c:
        c.gs.line_width = _R(L).d(0)


@libc("CGContextSetAlpha")
def _cg_alpha(L):
    c = _ctx(_R(L), L.arg(0))
    if c:
        c.gs.alpha = max(0.0, min(1.0, _R(L).d(0)))


@libc("CGContextSetLineCap", "CGContextSetLineJoin", "CGContextSetMiterLimit", "CGContextSetLineDash",
      "CGContextSetShouldAntialias", "CGContextSetAllowsAntialiasing", "CGContextSetInterpolationQuality",
      "CGContextSetBlendMode", "CGContextSetShadow", "CGContextSetShadowWithColor", "CGContextSetFlatness",
      "CGContextSetTextMatrix", "CGContextSetTextDrawingMode", "CGContextSetFillColorSpace",
      "CGContextSetStrokeColorSpace", "CGContextSetShouldSmoothFonts", "CGContextFlush", "CGContextSynchronize",
      "CGContextClip", "CGContextEOClip", "CGContextClipToRect", "CGContextClipToRects", "CGContextSetCharacterSpacing")
def _cg_ignored(L):
    pass   # state mactowin's painters do not model (antialiasing, caps, clipping...)


# --- the CTM
@libc("CGContextTranslateCTM")
def _cg_translate(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        c.gs.ctm = concat((1.0, 0.0, 0.0, 1.0, R.d(0), R.d(1)), c.gs.ctm)


@libc("CGContextScaleCTM")
def _cg_scale(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        c.gs.ctm = concat((R.d(0), 0.0, 0.0, R.d(1), 0.0, 0.0), c.gs.ctm)


@libc("CGContextRotateCTM")
def _cg_rotate(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        a = R.d(0)
        c.gs.ctm = concat((math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0.0, 0.0), c.gs.ctm)


@libc("CGContextConcatCTM")
def _cg_concat(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        c.gs.ctm = concat(_read_matrix(R, L.arg(1)), c.gs.ctm)


@libc("CGContextGetCTM", "CGContextGetUserSpaceToDeviceSpaceTransform")
def _cg_get_ctm(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    _ret_matrix(R, c.gs.ctm if c else IDENTITY)


@libc("CGContextGetClipBoundingBox")
def _cg_clip_box(L):
    R = _R(L)
    v = app_state(R).paint_view
    R.ret_d(0.0, 0.0, *(v.frame[2:4] if v else (0.0, 0.0)))


# --- immediate drawing
@libc("CGContextFillRect", "CGContextStrokeRect", "CGContextClearRect", "CGContextFillEllipseInRect",
      "CGContextStrokeEllipseInRect", "CGContextStrokeRectWithWidth")
def _cg_draw_rect(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if not c:
        return
    x, y, w, h = _rect_arg(R)
    pts = _ellipse_points(x, y, w, h) if "Ellipse" in L.stub_kind else _rect_points(x, y, w, h)
    kind = L.stub_kind
    if kind == "CGContextClearRect":
        clear = (0.0, 0.0, 0.0, 0.0) if getattr(c, "bitmap", None) is not None else (1.0, 1.0, 1.0, 1.0)
        saved, c.gs.fill = c.gs.fill, clear
        _paint(R, c, [(_user_pts(c, pts), True)], True, False)
        c.gs.fill = saved
    elif kind == "CGContextStrokeRectWithWidth":
        saved, c.gs.line_width = c.gs.line_width, R.d(4)
        _paint(R, c, [(_user_pts(c, pts), True)], False, True)
        c.gs.line_width = saved
    else:
        _paint(R, c, [(_user_pts(c, pts), True)], "Fill" in kind, "Stroke" in kind)


@libc("CGContextFillRects")
def _cg_fill_rects(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        for i in range(L.arg(2)):
            x, y, w, h = struct.unpack("<4d", L.m.read(L.arg(1) + 32 * i, 32))
            _paint(R, c, [(_user_pts(c, _rect_points(x, y, w, h)), True)], True, False)


@libc("CGContextStrokeLineSegments")
def _cg_segments(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        pts = [struct.unpack("<2d", L.m.read(L.arg(1) + 16 * i, 16)) for i in range(L.arg(2))]
        for i in range(0, len(pts) - 1, 2):
            _paint(R, c, [(_user_pts(c, [pts[i], pts[i + 1]]), False)], False, True)


# --- the current path (kept in transformed coordinates, as Quartz does)
@libc("CGContextBeginPath")
def _cg_begin(L):
    c = _ctx(_R(L), L.arg(0))
    if c:
        c.path = PathData()


@libc("CGContextMoveToPoint")
def _cg_move(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        c.path.move(apply(c.gs.ctm, R.d(0), R.d(1)))


@libc("CGContextAddLineToPoint")
def _cg_line(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        c.path.line(apply(c.gs.ctm, R.d(0), R.d(1)))


@libc("CGContextAddCurveToPoint")
def _cg_curve(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        m = c.gs.ctm
        pts = _cubic(c.path.last(), apply(m, R.d(0), R.d(1)), apply(m, R.d(2), R.d(3)), apply(m, R.d(4), R.d(5)))
        for p in pts:
            c.path.line(p)


@libc("CGContextAddQuadCurveToPoint")
def _cg_quad(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        m = c.gs.ctm
        for p in _quad(c.path.last(), apply(m, R.d(0), R.d(1)), apply(m, R.d(2), R.d(3))):
            c.path.line(p)


@libc("CGContextAddArc")
def _cg_arc(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        pts = _arc_points(R.d(0), R.d(1), R.d(2), R.d(3), R.d(4), bool(L.arg(1) & 0xFFFFFFFF))
        for i, p in enumerate(_user_pts(c, pts)):
            (c.path.line if c.path.current or i else c.path.move)(p)


@libc("CGContextAddRect", "CGContextAddEllipseInRect")
def _cg_add_rect(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        x, y, w, h = _rect_arg(R)
        pts = _ellipse_points(x, y, w, h) if "Ellipse" in L.stub_kind else _rect_points(x, y, w, h)
        c.path.flush()
        c.path.subpaths.append((_user_pts(c, pts), True))


@libc("CGContextAddRects")
def _cg_add_rects(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        c.path.flush()
        for i in range(L.arg(2)):
            x, y, w, h = struct.unpack("<4d", L.m.read(L.arg(1) + 32 * i, 32))
            c.path.subpaths.append((_user_pts(c, _rect_points(x, y, w, h)), True))


@libc("CGContextAddLines")
def _cg_add_lines(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        pts = [struct.unpack("<2d", L.m.read(L.arg(1) + 16 * i, 16)) for i in range(L.arg(2))]
        for i, p in enumerate(_user_pts(c, pts)):
            (c.path.line if i else c.path.move)(p)


@libc("CGContextClosePath")
def _cg_close(L):
    c = _ctx(_R(L), L.arg(0))
    if c:
        c.path.close()


@libc("CGContextAddPath")
def _cg_add_path(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    src = R.state.get(L.arg(1))
    if c and isinstance(src, PathData):
        c.path.flush()
        for pts, closed in src.all():
            c.path.subpaths.append((_user_pts(c, pts), closed))
        if src.current:
            c.path.current = _user_pts(c, src.current)


def _device_paths(R: Runtime, c: ContextData):
    # the current path's points were transformed by the CTM as they were added
    paths = c.path.all()
    c.path = PathData()
    return paths


@libc("CGContextFillPath", "CGContextEOFillPath", "CGContextStrokePath")
def _cg_fill_path(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        _paint(R, c, _device_paths(R, c), "Fill" in L.stub_kind, "Stroke" in L.stub_kind)


@libc("CGContextDrawPath")
def _cg_draw_path(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        mode = L.arg(1) & 0xFFFFFFFF   # kCGPathFill, EOFill, Stroke, FillStroke, EOFillStroke
        _paint(R, c, _device_paths(R, c), mode in (0, 1, 3, 4), mode in (2, 3, 4))


@libc("CGContextIsPathEmpty")
def _cg_path_empty(L):
    c = _ctx(_R(L), L.arg(0))
    L.ret(1 if not c or not (c.path.subpaths or c.path.current) else 0)


@libc("CGContextGetPathBoundingBox")
def _cg_path_box(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    R.ret_d(*(c.path.bounds() if c else (math.inf, math.inf, 0.0, 0.0)))


@libc("CGContextGetTypeID")
def _cg_context_type(L):
    L.ret(1001)


# ======================================================================= CGPath objects

def _pathdata(R: Runtime, obj: int) -> Optional[PathData]:
    p = R.state.get(obj)
    return p if isinstance(p, PathData) else None


def _new_path(R: Runtime, data: Optional[PathData] = None, mutable: bool = True) -> int:
    obj = R.alloc(R.host("__CGMutablePath" if mutable else "__CGPath"))
    R.state[obj] = data or PathData()
    return obj


@libc("CGPathCreateMutable")
def _path_create(L):
    L.ret(_new_path(_R(L)))


@libc("CGPathCreateCopy", "CGPathCreateMutableCopy")
def _path_copy(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    L.ret(_new_path(R, p.copy() if p else None, "Mutable" in L.stub_kind) if p else 0)


@libc("CGPathCreateWithRect", "CGPathCreateWithEllipseInRect")
def _path_with_rect(L):
    R = _R(L)
    x, y, w, h = _rect_arg(R)
    m = _read_matrix(R, L.arg(0))
    pts = _ellipse_points(x, y, w, h) if "Ellipse" in L.stub_kind else _rect_points(x, y, w, h)
    d = PathData()
    d.subpaths.append(([apply(m, *p) for p in pts], True))
    L.ret(_new_path(R, d, False))


@libc("CGPathCreateWithRoundedRect")
def _path_round(L):
    R = _R(L)
    x, y, w, h = _rect_arg(R)
    rx, ry = min(R.d(4), w / 2), min(R.d(5), h / 2)
    m = _read_matrix(R, L.arg(0))
    pts: List[Point] = []
    for cx, cy, a0 in ((x + w - rx, y + ry, -math.pi / 2), (x + w - rx, y + h - ry, 0.0),
                       (x + rx, y + h - ry, math.pi / 2), (x + rx, y + ry, math.pi)):
        pts += [(cx + rx * math.cos(a0 + math.pi / 2 * i / 8), cy + ry * math.sin(a0 + math.pi / 2 * i / 8))
                for i in range(9)]
    d = PathData()
    d.subpaths.append(([apply(m, *p) for p in pts], True))
    L.ret(_new_path(R, d, False))


@libc("CGPathMoveToPoint", "CGPathAddLineToPoint")
def _path_move_line(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    if p:
        pt = apply(_read_matrix(R, L.arg(1)), R.d(0), R.d(1))
        (p.move if "Move" in L.stub_kind else p.line)(pt)


@libc("CGPathAddCurveToPoint")
def _path_curve(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    if p:
        m = _read_matrix(R, L.arg(1))
        for q in _cubic(p.last(), apply(m, R.d(0), R.d(1)), apply(m, R.d(2), R.d(3)), apply(m, R.d(4), R.d(5))):
            p.line(q)


@libc("CGPathAddQuadCurveToPoint")
def _path_quad(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    if p:
        m = _read_matrix(R, L.arg(1))
        for q in _quad(p.last(), apply(m, R.d(0), R.d(1)), apply(m, R.d(2), R.d(3))):
            p.line(q)


@libc("CGPathAddArc")
def _path_arc(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    if p:
        m = _read_matrix(R, L.arg(1))
        pts = _arc_points(R.d(0), R.d(1), R.d(2), R.d(3), R.d(4), bool(L.arg(2) & 0xFF))
        for i, q in enumerate(pts):
            (p.line if p.current or i else p.move)(apply(m, *q))


@libc("CGPathAddRect", "CGPathAddEllipseInRect")
def _path_add_rect(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    if p:
        x, y, w, h = _rect_arg(R)
        m = _read_matrix(R, L.arg(1))
        pts = _ellipse_points(x, y, w, h) if "Ellipse" in L.stub_kind else _rect_points(x, y, w, h)
        p.flush()
        p.subpaths.append(([apply(m, *q) for q in pts], True))


@libc("CGPathAddPath")
def _path_add_path(L):
    R = _R(L)
    p, q = _pathdata(R, L.arg(0)), _pathdata(R, L.arg(2))
    if p and q:
        m = _read_matrix(R, L.arg(1))
        p.flush()
        p.subpaths += [([apply(m, *pt) for pt in pts], closed) for pts, closed in q.all()]


@libc("CGPathCloseSubpath")
def _path_close(L):
    p = _pathdata(_R(L), L.arg(0))
    if p:
        p.close()


@libc("CGPathGetBoundingBox", "CGPathGetPathBoundingBox")
def _path_bounds(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    R.ret_d(*(p.bounds() if p else (math.inf, math.inf, 0.0, 0.0)))


@libc("CGPathIsEmpty")
def _path_is_empty(L):
    p = _pathdata(_R(L), L.arg(0))
    L.ret(1 if not p or not (p.subpaths or p.current) else 0)


@libc("CGPathContainsPoint")
def _path_contains(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    x, y = R.d(0), R.d(1)
    inside = False
    for pts, _c in (p.all() if p else []):
        for i in range(len(pts)):
            (x1, y1), (x2, y2) = pts[i - 1], pts[i]
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1:
                inside = not inside
    L.ret(1 if inside else 0)


@libc("CGPathRelease", "CGPathRetain", "CGColorRelease", "CGColorRetain", "CGColorSpaceRelease",
      "CGColorSpaceRetain", "CGContextRelease", "CGContextRetain")
def _cg_retain_release(L):
    L.ret(L.arg(0))


# ======================================================================= colors

def new_cgcolor(R: Runtime, rgba) -> int:
    obj = R.alloc(R.host("__CGColor"))
    R.state[obj] = tuple(float(v) for v in rgba)
    return obj


@libc("CGColorCreateGenericRGB", "CGColorCreateSRGB")
def _color_rgb(L):
    R = _R(L)
    L.ret(new_cgcolor(R, (R.d(0), R.d(1), R.d(2), R.d(3))))


@libc("CGColorCreateGenericGray", "CGColorCreateGenericGrayGamma2_2")
def _color_gray(L):
    R = _R(L)
    L.ret(new_cgcolor(R, (R.d(0), R.d(0), R.d(0), R.d(1))))


@libc("CGColorCreate")
def _color_create(L):
    R = _R(L)
    n = (R.state.get(L.arg(0)) or 3) if L.arg(0) else 3
    comps = struct.unpack(f"<{n + 1}d", L.m.read(L.arg(1), 8 * (n + 1)))
    L.ret(new_cgcolor(R, (comps[0], comps[0], comps[0], comps[1]) if n == 1 else comps[:4]))


@libc("CGColorCreateCopyWithAlpha")
def _color_alpha(L):
    R = _R(L)
    r, g, b, _a = R.state.get(L.arg(0), (0, 0, 0, 1))
    L.ret(new_cgcolor(R, (r, g, b, R.d(0))))


@libc("CGColorGetAlpha")
def _color_get_alpha(L):
    R = _R(L)
    R.ret_d(R.state.get(L.arg(0), (0, 0, 0, 1))[3])


@libc("CGColorGetNumberOfComponents")
def _color_ncomp(L):
    L.ret(4)


@libc("CGColorGetComponents")
def _color_components(L):
    R = _R(L)
    cells = R.data_cells.setdefault("cgcolor_components", {})
    if L.arg(0) not in cells:
        cells[L.arg(0)] = L.m.alloc_data(32)
        L.m.write(cells[L.arg(0)], struct.pack("<4d", *R.state.get(L.arg(0), (0, 0, 0, 1))))
    L.ret(cells[L.arg(0)])


@libc("CGColorEqualToColor")
def _color_equal(L):
    R = _R(L)
    L.ret(1 if R.state.get(L.arg(0)) == R.state.get(L.arg(1)) else 0)


_CONSTANT_COLORS = {"kCGColorBlack": (0, 0, 0, 1), "kCGColorWhite": (1, 1, 1, 1), "kCGColorClear": (0, 0, 0, 0)}


@libc("CGColorGetConstantColor")
def _color_constant(L):
    R = _R(L)
    L.ret(new_cgcolor(R, _CONSTANT_COLORS.get(py_str(R, L.arg(0)), (0, 0, 0, 1))))


for _sym in _CONSTANT_COLORS:
    data_provider("_" + _sym)(lambda R, s=_sym: _string_cell(R, s))


@libc("CGColorSpaceCreateDeviceRGB", "CGColorSpaceCreateWithName", "CGColorSpaceCreateDeviceGray",
      "CGColorGetColorSpace")
def _colorspace(L):
    R = _R(L)
    obj = R.alloc(R.host("__CGColorSpace"))
    gray = "Gray" in L.stub_kind
    if L.stub_kind == "CGColorSpaceCreateWithName" and L.arg(0):
        gray = R.is_kind(L.arg(0), "NSString") and "Gray" in py_str(R, L.arg(0))
    R.state[obj] = 1 if gray else 3   # number of color components
    L.ret(obj)


@libc("CGColorSpaceGetNumberOfComponents")
def _colorspace_n(L):
    L.ret(_R(L).state.get(L.arg(0)) or 3)


def _string_cell(R: Runtime, text: str) -> int:
    cell = R.m.alloc_data(8)
    R.m.put_u64(cell, new_string(R, text))
    return cell


for _sym, _text in (("_kCGColorSpaceSRGB", "kCGColorSpaceSRGB"), ("_kCGColorSpaceGenericRGB", "kCGColorSpaceGenericRGB"),
                    ("_kCGColorSpaceDisplayP3", "kCGColorSpaceDisplayP3"),
                    ("_kCGColorSpaceGenericGray", "kCGColorSpaceGenericGray")):
    data_provider(_sym)(lambda R, t=_text: _string_cell(R, t))


# ======================================================================= geometry

def _rect(R: Runtime, i: int = 0):
    return tuple(R.d(i + k) for k in range(4))


def _std(r):
    x, y, w, h = r
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    return x, y, w, h


def _is_null(r) -> bool:
    return math.isinf(r[0]) or math.isinf(r[1])


for _name, _fn in (("CGRectGetMinX", lambda r: _std(r)[0]), ("CGRectGetMinY", lambda r: _std(r)[1]),
                   ("CGRectGetMaxX", lambda r: _std(r)[0] + _std(r)[2]), ("CGRectGetMaxY", lambda r: _std(r)[1] + _std(r)[3]),
                   ("CGRectGetMidX", lambda r: _std(r)[0] + _std(r)[2] / 2),
                   ("CGRectGetMidY", lambda r: _std(r)[1] + _std(r)[3] / 2),
                   ("CGRectGetWidth", lambda r: abs(r[2])), ("CGRectGetHeight", lambda r: abs(r[3]))):
    def _getter(L, fn=_fn):
        R = _R(L)
        R.ret_d(fn(_rect(R)))
    libc(_name)(_getter)


@libc("CGRectIsEmpty")
def _rect_empty(L):
    r = _rect(_R(L))
    L.ret(1 if _is_null(r) or r[2] == 0 or r[3] == 0 else 0)


@libc("CGRectIsNull")
def _rect_null(L):
    L.ret(1 if _is_null(_rect(_R(L))) else 0)


@libc("CGRectIsInfinite")
def _rect_infinite(L):
    r = _rect(_R(L))
    L.ret(1 if r[2] >= 1.7e308 or r[3] >= 1.7e308 else 0)


@libc("CGRectStandardize")
def _rect_standardize(L):
    R = _R(L)
    R.ret_d(*_std(_rect(R)))


@libc("CGRectIntegral")
def _rect_integral(L):
    R = _R(L)
    x, y, w, h = _std(_rect(R))
    x0, y0 = math.floor(x), math.floor(y)
    R.ret_d(x0, y0, math.ceil(x + w) - x0, math.ceil(y + h) - y0)


@libc("CGRectInset")
def _rect_inset(L):
    R = _R(L)
    x, y, w, h = _std(_rect(R))
    dx, dy = R.d(4), R.d(5)
    if w - 2 * dx < 0 or h - 2 * dy < 0:
        return R.ret_d(math.inf, math.inf, 0.0, 0.0)
    R.ret_d(x + dx, y + dy, w - 2 * dx, h - 2 * dy)


@libc("CGRectOffset")
def _rect_offset(L):
    R = _R(L)
    x, y, w, h = _rect(R)
    R.ret_d(x + R.d(4), y + R.d(5), w, h)


@libc("CGRectIntersection", "CGRectUnion")
def _rect_combine(L):
    R = _R(L)
    a, b = _std(_rect(R, 0)), _std(_rect(R, 4))
    if L.stub_kind == "CGRectUnion":
        if _is_null(a):
            return R.ret_d(*b)
        if _is_null(b):
            return R.ret_d(*a)
        x0, y0 = min(a[0], b[0]), min(a[1], b[1])
        return R.ret_d(x0, y0, max(a[0] + a[2], b[0] + b[2]) - x0, max(a[1] + a[3], b[1] + b[3]) - y0)
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    if x1 < x0 or y1 < y0 or _is_null(a) or _is_null(b):
        return R.ret_d(math.inf, math.inf, 0.0, 0.0)
    R.ret_d(x0, y0, x1 - x0, y1 - y0)


@libc("CGRectIntersectsRect")
def _rect_intersects(L):
    R = _R(L)
    a, b = _std(_rect(R, 0)), _std(_rect(R, 4))
    L.ret(1 if a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3] else 0)


@libc("CGRectContainsPoint")
def _rect_contains_point(L):
    R = _R(L)
    x, y, w, h = _std(_rect(R))
    px, py = R.d(4), R.d(5)
    L.ret(1 if x <= px < x + w and y <= py < y + h else 0)


@libc("CGRectContainsRect")
def _rect_contains_rect(L):
    R = _R(L)
    a, b = _std(_rect(R, 0)), _std(_rect(R, 4))
    L.ret(1 if a[0] <= b[0] and a[1] <= b[1] and b[0] + b[2] <= a[0] + a[2] and b[1] + b[3] <= a[1] + a[3] else 0)


@libc("CGRectEqualToRect")
def _rect_equal(L):
    R = _R(L)
    L.ret(1 if _std(_rect(R, 0)) == _std(_rect(R, 4)) else 0)


@libc("CGPointEqualToPoint", "CGSizeEqualToSize")
def _pair_equal(L):
    R = _R(L)
    L.ret(1 if (R.d(0), R.d(1)) == (R.d(2), R.d(3)) else 0)


@libc("CGRectDivide")
def _rect_divide(L):
    R = _R(L)
    x, y, w, h = _std(_rect(R))
    amount, edge = max(0.0, R.d(4)), L.arg(2) & 0xFFFFFFFF   # MinX, MinY, MaxX, MaxY
    if edge in (0, 2):
        amount = min(amount, w)
        s = (x, y, amount, h) if edge == 0 else (x + w - amount, y, amount, h)
        r = (x + amount, y, w - amount, h) if edge == 0 else (x, y, w - amount, h)
    else:
        amount = min(amount, h)
        s = (x, y, w, amount) if edge == 1 else (x, y + h - amount, w, amount)
        r = (x, y + amount, w, h - amount) if edge == 1 else (x, y, w, h - amount)
    for ptr, val in ((L.arg(0), s), (L.arg(1), r)):
        if ptr:
            L.m.write(ptr, struct.pack("<4d", *val))


for _sym, _val in (("_CGRectZero", (0.0, 0.0, 0.0, 0.0)), ("_CGRectNull", (math.inf, math.inf, 0.0, 0.0)),
                   ("_CGRectInfinite", (-8.98846567431158e307, -8.98846567431158e307, 1.79769313486231e308,
                                        1.79769313486231e308)),
                   ("_CGPointZero", (0.0, 0.0)), ("_CGSizeZero", (0.0, 0.0)),
                   ("_CGAffineTransformIdentity", IDENTITY)):
    def _const(R, v=_val):
        cell = R.m.alloc_data(8 * len(v))
        R.m.write(cell, struct.pack(f"<{len(v)}d", *v))
        return cell
    data_provider(_sym)(_const)


# --- affine transforms (returned through x8)
@libc("CGAffineTransformMake")
def _at_make(L):
    R = _R(L)
    _ret_matrix(R, tuple(R.d(i) for i in range(6)))


@libc("CGAffineTransformMakeTranslation")
def _at_translation(L):
    R = _R(L)
    _ret_matrix(R, (1.0, 0.0, 0.0, 1.0, R.d(0), R.d(1)))


@libc("CGAffineTransformMakeScale")
def _at_scale(L):
    R = _R(L)
    _ret_matrix(R, (R.d(0), 0.0, 0.0, R.d(1), 0.0, 0.0))


@libc("CGAffineTransformMakeRotation")
def _at_rotation(L):
    R = _R(L)
    a = R.d(0)
    _ret_matrix(R, (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0.0, 0.0))


@libc("CGAffineTransformTranslate")
def _at_translate(L):
    R = _R(L)
    _ret_matrix(R, concat((1.0, 0.0, 0.0, 1.0, R.d(0), R.d(1)), _read_matrix(R, L.arg(0))))


@libc("CGAffineTransformScale")
def _at_scale_by(L):
    R = _R(L)
    _ret_matrix(R, concat((R.d(0), 0.0, 0.0, R.d(1), 0.0, 0.0), _read_matrix(R, L.arg(0))))


@libc("CGAffineTransformRotate")
def _at_rotate(L):
    R = _R(L)
    a = R.d(0)
    _ret_matrix(R, concat((math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0.0, 0.0), _read_matrix(R, L.arg(0))))


@libc("CGAffineTransformConcat")
def _at_concat(L):
    R = _R(L)
    _ret_matrix(R, concat(_read_matrix(R, L.arg(0)), _read_matrix(R, L.arg(1))))


@libc("CGAffineTransformInvert")
def _at_invert(L):
    R = _R(L)
    _ret_matrix(R, invert(_read_matrix(R, L.arg(0))))


@libc("CGAffineTransformIsIdentity")
def _at_is_identity(L):
    L.ret(1 if _read_matrix(_R(L), L.arg(0)) == IDENTITY else 0)


@libc("CGAffineTransformEqualToTransform")
def _at_equal(L):
    R = _R(L)
    L.ret(1 if _read_matrix(R, L.arg(0)) == _read_matrix(R, L.arg(1)) else 0)


@libc("CGPointApplyAffineTransform")
def _point_apply(L):
    R = _R(L)
    R.ret_d(*apply(_read_matrix(R, L.arg(0)), R.d(0), R.d(1)))


@libc("CGSizeApplyAffineTransform")
def _size_apply(L):
    R = _R(L)
    a, b, c, d, _tx, _ty = _read_matrix(R, L.arg(0))
    w, h = R.d(0), R.d(1)
    R.ret_d(a * w + c * h, b * w + d * h)


@libc("CGRectApplyAffineTransform")
def _rect_apply(L):
    R = _R(L)
    m = _read_matrix(R, L.arg(0))
    pts = [apply(m, *p) for p in _rect_points(*_std(_rect(R)))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    R.ret_d(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


# ======================================================================= attributed strings

class AttributedText:
    """Text with attribute runs: [(start, end, NSDictionary of attributes or 0)]."""

    def __init__(self, text: str = "", attrs: int = 0):
        self.text = text
        self.runs: List[Tuple[int, int, int]] = [(0, len(text), attrs)] if text else []

    def pieces(self):
        for start, end, attrs in self.runs:
            if end > start:
                yield self.text[start:end], attrs


def _atext(R: Runtime, obj: int) -> AttributedText:
    a = R.state.get(obj)
    if not isinstance(a, AttributedText):
        a = R.state[obj] = AttributedText()
    return a


def new_attributed(R: Runtime, text: str, attrs: int = 0, mutable: bool = False) -> int:
    obj = R.alloc(R.host("NSMutableAttributedString" if mutable else "NSAttributedString"))
    R.state[obj] = AttributedText(text, attrs)
    return obj


@method("NSAttributedString", "initWithString:", "initWithString:attributes:")
def _as_init(R, obj, sel):
    R.state[obj] = AttributedText(py_str(R, R.x(2)), R.x(3) if sel.endswith("attributes:") else 0)
    R.ret(obj)


@method("NSAttributedString", "initWithAttributedString:")
def _as_init_copy(R, obj, sel):
    src = _atext(R, R.x(2))
    a = AttributedText(src.text)
    a.runs = list(src.runs)
    R.state[obj] = a
    R.ret(obj)


@method("NSAttributedString", "string")
def _as_string(R, obj, sel):
    R.ret(new_string(R, _atext(R, obj).text))


@method("NSAttributedString", "length")
def _as_length(R, obj, sel):
    R.ret(len(_atext(R, obj).text.encode("utf-16-le")) // 2)


@method("NSAttributedString", "attributesAtIndex:effectiveRange:")
def _as_attrs_at(R, obj, sel):
    a = _atext(R, obj)
    for start, end, attrs in a.runs:
        if start <= R.x(2) < end:
            if R.x(3):
                R.m.write(R.x(3), struct.pack("<QQ", start, end - start))
            return R.ret(attrs or _empty_dict(R))
    R.ret(_empty_dict(R))


def _empty_dict(R: Runtime) -> int:
    d = R.alloc(R.host("NSDictionary"))
    R.state[d] = {}
    return d


@method("NSAttributedString", "copy", "copyWithZone:", "mutableCopy")
def _as_copy(R, obj, sel):
    src = _atext(R, obj)
    new = new_attributed(R, src.text, 0, sel == "mutableCopy")
    _atext(R, new).runs = list(src.runs)
    R.ret(new)


@method("NSMutableAttributedString", "addAttributes:range:", "setAttributes:range:", "addAttribute:value:range:")
def _mas_set_attrs(R, obj, sel):
    a = _atext(R, obj)
    if sel == "addAttribute:value:range:":
        attrs = R.alloc(R.host("NSMutableDictionary"))
        from .foundation import py_value

        R.state[attrs] = {py_value(R, R.x(2)): (R.x(2), R.x(3))}
        loc, n = R.x(4), R.x(5)
    else:
        attrs, loc, n = R.x(2), R.x(3), R.x(4)
    new_runs = []
    for start, end, old in a.runs:
        for s, e, val in ((start, min(end, loc), old), (max(start, loc), min(end, loc + n), None),
                          (max(start, loc + n), end, old)):
            if e > s:
                if val is None:
                    val = _merge(R, old, attrs) if sel != "setAttributes:range:" else attrs
                new_runs.append((s, e, val))
    a.runs = new_runs


def _merge(R: Runtime, old: int, new: int) -> int:
    d = R.alloc(R.host("NSMutableDictionary"))
    merged = dict(R.state.get(old) or {}) if old else {}
    merged.update(R.state.get(new) or {})
    R.state[d] = merged
    return d


@method("NSMutableAttributedString", "appendAttributedString:")
def _mas_append(R, obj, sel):
    a, b = _atext(R, obj), _atext(R, R.x(2))
    base = len(a.text)
    a.text += b.text
    a.runs += [(s + base, e + base, attrs) for s, e, attrs in b.runs]


@method("NSMutableAttributedString", "replaceCharactersInRange:withString:")
def _mas_replace(R, obj, sel):
    a = _atext(R, obj)
    loc, n, s = R.x(2), R.x(3), py_str(R, R.x(4))
    attrs = next((r[2] for r in a.runs if r[0] <= loc < r[1]), a.runs[-1][2] if a.runs else 0)
    a.text = a.text[:loc] + s + a.text[loc + n:]
    a.runs = [(0, len(a.text), attrs)] if a.text else []


@libc("CFAttributedStringCreate")
def _cf_as_create(L):
    R = _R(L)
    L.ret(new_attributed(R, py_str(R, L.arg(1)), L.arg(2)))


@libc("CFAttributedStringCreateMutable")
def _cf_as_create_mutable(L):
    L.ret(new_attributed(_R(L), "", 0, True))


@libc("CFAttributedStringGetLength")
def _cf_as_length(L):
    L.ret(len(_atext(_R(L), L.arg(0)).text.encode("utf-16-le")) // 2)


@libc("CFAttributedStringGetString")
def _cf_as_string(L):
    R = _R(L)
    L.ret(new_string(R, _atext(R, L.arg(0)).text))


# ======================================================================= CoreText

def _font_of(R: Runtime, attrs: int, default=(12.0, False)):
    d = R.state.get(attrs) if attrs else None
    if isinstance(d, dict):
        hit = d.get(("s", "NSFont"))
        if hit and isinstance(R.state.get(hit[1]), tuple):
            return R.state[hit[1]]
    return default


def _color_of(R: Runtime, attrs: int, default):
    d = R.state.get(attrs) if attrs else None
    if isinstance(d, dict):
        for key in ("NSColor", "CTForegroundColor"):
            hit = d.get(("s", key))
            if hit and isinstance(R.state.get(hit[1]), tuple):
                return R.state[hit[1]]
        if d.get(("s", "CTForegroundColorFromContext")):
            return default
    return default


@libc("CTFontCreateWithName", "CTFontCreateWithNameAndOptions")
def _ct_font(L):
    R = _R(L)
    from .fonts import named_font

    L.ret(named_font(R, py_str(R, L.arg(0)) if L.arg(0) else "", R.d(0) or 12.0))


@libc("CTFontCreateUIFontForLanguage")
def _ct_ui_font(L):
    R = _R(L)
    kind = L.arg(0) & 0xFFFFFFFF
    from .fonts import Face, make_font

    # 1 is the user's fixed pitch font; the others are the system font, emphasized ones bold
    L.ret(make_font(R, R.d(0) or 13.0, Face("Menlo") if kind == 1 else kind in (3, 9, 101)))


@libc("CTFontCreateCopyWithAttributes", "CTFontCreateCopyWithSymbolicTraits")
def _ct_font_copy(L):
    R = _R(L)
    from .fonts import Face, font, font_face, make_font

    size, face = font(R, L.arg(0))
    if L.stub_kind == "CTFontCreateCopyWithSymbolicTraits":    # (font, size, matrix, value, mask)
        f, value, mask = font_face(R, L.arg(0)), L.arg(2), L.arg(3)
        face = Face(f.family, bool(value & 2) if mask & 2 else f.bold, bool(value & 1) if mask & 1 else f.italic)
    L.ret(make_font(R, R.d(0) or size, face))


@libc("CTFontGetSize")
def _ct_font_size(L):
    R = _R(L)
    R.ret_d(R.state.get(L.arg(0), (12.0, False))[0])


@libc("CTFontGetAscent", "CTFontGetDescent", "CTFontGetLeading", "CTFontGetCapHeight", "CTFontGetXHeight")
def _ct_font_metric(L):
    R = _R(L)
    size = R.state.get(L.arg(0), (12.0, False))[0]
    R.ret_d(size * {"CTFontGetAscent": 0.95, "CTFontGetDescent": 0.25, "CTFontGetLeading": 0.0,
                    "CTFontGetCapHeight": 0.7, "CTFontGetXHeight": 0.52}[L.stub_kind])


def _measure(R: Runtime, text: str, font) -> float:
    backend = app_state(R).backend
    if backend is not None:
        got = backend.measure_text(text, font)
        if got is not None:
            return got[0]
    return len(text) * font[0] * 0.56


class LineData:
    def __init__(self, runs):
        self.runs = runs        # [(text, (size, bold), color or None)]

    def width(self, R: Runtime) -> float:
        return sum(_measure(R, t, f) for t, f, _c in self.runs)

    def size(self) -> float:
        return max((f[0] for _t, f, _c in self.runs), default=12.0)


def _runs(R: Runtime, obj: int):
    a = _atext(R, obj)
    return [(t, _font_of(R, attrs), _color_of(R, attrs, None)) for t, attrs in a.pieces()]


@libc("CTLineCreateWithAttributedString")
def _ct_line(L):
    R = _R(L)
    line = R.alloc(R.host("__CTLine"))
    R.state[line] = LineData(_runs(R, L.arg(0)))
    L.ret(line)


def _draw_runs(R: Runtime, c: ContextData, runs, x: float, y: float) -> None:
    """Draw runs with their baseline starting at (x, y) in the context's user space."""
    p, dev = target(R, c)
    if p is None:
        return
    touched(c)
    for text, font, color in runs:
        bx, by = apply(c.gs.ctm, x, y)
        dx, dy = dev(bx, by)
        size = font[0] * _scale(c.gs.ctm)
        p.text(dx, dy - size * 0.95, text, size, font[1], _color(c, color or c.gs.fill))   # top of the glyphs
        x += _measure(R, text, font)


@libc("CTLineDraw")
def _ct_line_draw(L):
    R = _R(L)
    line, c = R.state.get(L.arg(0)), _ctx(R, L.arg(1))
    if isinstance(line, LineData) and c:
        _draw_runs(R, c, line.runs, *c.gs.text_pos)
        c.gs.text_pos = (c.gs.text_pos[0] + line.width(R), c.gs.text_pos[1])


@libc("CTLineGetTypographicBounds")
def _ct_line_bounds(L):
    R = _R(L)
    line = R.state.get(L.arg(0))
    size = line.size() if isinstance(line, LineData) else 12.0
    for ptr, v in ((L.arg(1), size * 0.95), (L.arg(2), size * 0.25), (L.arg(3), 0.0)):
        if ptr:
            L.m.write(ptr, struct.pack("<d", v))
    R.ret_d(line.width(R) if isinstance(line, LineData) else 0.0)


@libc("CTLineGetImageBounds")
def _ct_line_image_bounds(L):
    R = _R(L)
    line = R.state.get(L.arg(0))
    if not isinstance(line, LineData):
        return R.ret_d(0.0, 0.0, 0.0, 0.0)
    size = line.size()
    R.ret_d(0.0, -size * 0.25, line.width(R), size * 1.2)


@libc("CTLineGetGlyphCount")
def _ct_line_glyphs(L):
    line = _R(L).state.get(L.arg(0))
    L.ret(sum(len(t) for t, _f, _c in line.runs) if isinstance(line, LineData) else 0)


@libc("CGContextSetTextPosition")
def _cg_text_pos(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    if c:
        c.gs.text_pos = (R.d(0), R.d(1))


@libc("CGContextGetTextPosition")
def _cg_get_text_pos(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    R.ret_d(*(c.gs.text_pos if c else (0.0, 0.0)))


# --- frames: text wrapped into a path's bounding box, first line at the top
class FrameData:
    def __init__(self, runs, rect):
        self.runs, self.rect = runs, rect


def _wrap(R: Runtime, runs, width: float):
    """Break runs into lines of at most width (words kept whole), honoring newlines."""
    lines, cur, cur_w = [], [], 0.0
    for text, font, color in runs:
        for k, para in enumerate(text.split("\n")):
            if k:
                lines.append(cur)
                cur, cur_w = [], 0.0
            for word in para.split(" "):
                piece = (word if not cur or cur_w == 0 else " " + word)
                w = _measure(R, piece, font)
                if cur and cur_w + w > width and cur_w > 0:
                    lines.append(cur)
                    cur, cur_w = [], 0.0
                    piece, w = word, _measure(R, word, font)
                cur.append((piece, font, color))
                cur_w += w
    if cur:
        lines.append(cur)
    return lines


@libc("CTFramesetterCreateWithAttributedString")
def _ct_framesetter(L):
    R = _R(L)
    fs = R.alloc(R.host("__CTFramesetter"))
    R.state[fs] = _runs(R, L.arg(0))
    L.ret(fs)


@libc("CTFramesetterCreateFrame")
def _ct_frame(L):
    R = _R(L)
    runs, path = R.state.get(L.arg(0)) or [], _pathdata(R, L.arg(3))
    frame = R.alloc(R.host("__CTFrame"))
    R.state[frame] = FrameData(runs, path.bounds() if path else (0.0, 0.0, 0.0, 0.0))
    L.ret(frame)


@libc("CTFrameDraw")
def _ct_frame_draw(L):
    R = _R(L)
    f, c = R.state.get(L.arg(0)), _ctx(R, L.arg(1))
    if not isinstance(f, FrameData) or not c:
        return
    x, y, w, h = f.rect
    top = y + h
    for line in _wrap(R, f.runs, w):
        size = max((fnt[0] for _t, fnt, _c in line), default=12.0)
        top -= size * 1.2
        if top < y - 0.5:
            break
        _draw_runs(R, c, line, x, top + size * 0.25)


@libc("CTFramesetterSuggestFrameSizeWithConstraints")
def _ct_suggest(L):
    R = _R(L)
    runs = R.state.get(L.arg(0)) or []
    width = R.d(0) if R.d(0) < 1e300 else 1e9
    lines = _wrap(R, runs, width)
    w = max((sum(_measure(R, t, f) for t, f, _c in ln) for ln in lines), default=0.0)
    h = sum(max((f[0] for _t, f, _c in ln), default=12.0) * 1.2 for ln in lines)
    if L.arg(4):
        n = sum(len(t) for t, _f, _c in runs)
        L.m.write(L.arg(4), struct.pack("<qq", 0, n))
    R.ret_d(w, h)


@libc("CTLineGetTypeID", "CTFontGetTypeID", "CTFrameGetTypeID", "CTFramesetterGetTypeID", "CGColorGetTypeID",
      "CGPathGetTypeID")
def _ct_type_ids(L):
    L.ret({"CTLineGetTypeID": 1100, "CTFontGetTypeID": 1101, "CTFrameGetTypeID": 1102,
           "CTFramesetterGetTypeID": 1103, "CGColorGetTypeID": 1104, "CGPathGetTypeID": 1105}[L.stub_kind])


for _sym, _text in (("_kCTFontAttributeName", "NSFont"), ("_kCTForegroundColorAttributeName", "CTForegroundColor"),
                    ("_kCTForegroundColorFromContextAttributeName", "CTForegroundColorFromContext"),
                    ("_kCTParagraphStyleAttributeName", "NSParagraphStyle"),
                    ("_kCTKernAttributeName", "NSKern"), ("_kCTUnderlineStyleAttributeName", "NSUnderline")):
    data_provider(_sym)(lambda R, t=_text: _string_cell(R, t))


# ======================================================================= CoreFoundation pieces drawing code uses

@libc("CFStringCreateWithCString", "CFStringCreateWithCStringNoCopy")
def _cf_string_create(L):
    R = _R(L)
    L.ret(new_string(R, L.s(1).decode("utf-8", "replace")) if L.arg(1) else 0)


@libc("CFStringCreateWithBytes")
def _cf_string_bytes(L):
    R = _R(L)
    from .foundation import _PY_ENCODINGS

    data = L.m.read(L.arg(1), L.arg(2))
    L.ret(new_string(R, data.decode(_PY_ENCODINGS.get(L.arg(3) & 0xFFFFFFFF, "utf-8"), "replace")))


@libc("CFDictionaryCreate")
def _cf_dict_create(L):
    R = _R(L)
    from .foundation import py_value

    d = R.alloc(R.host("NSDictionary"))
    entries = {}
    for i in range(L.arg(3)):
        k, v = L.m.u64(L.arg(1) + 8 * i), L.m.u64(L.arg(2) + 8 * i)
        entries[py_value(R, k)] = (k, v)
    R.state[d] = entries
    L.ret(d)


@classmethod_("NSGraphicsContext", "currentContextDrawingToScreen")
def _gc_to_screen(R, cls, sel):
    R.ret(1)

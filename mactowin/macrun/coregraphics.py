"""CoreGraphics: Quartz contexts, paths, colours, geometry and affine transforms.

A program draws through a CGContext (from [[NSGraphicsContext currentContext] CGContext] in -drawRect:, or a bitmap
context). Its graphics state, clip and current path are a graphics.ContextData, which paints through the painter of
the GUI backend. AppKit's own drawing (bezier.py) uses the same one. Images are in coregraphics_image.py, gradients
in gradients.py, CoreText in coretext.py.

Calling convention notes (arm64): CGPoint/CGSize/CGRect are homogeneous float aggregates, passed and
returned in d0-d7; a CGAffineTransform (six CGFloats, 48 bytes) is passed by reference and returned
through the indirect-result register x8.
"""

from __future__ import annotations

import math
import struct
from typing import List, Optional

from .foundation import new_string, py_str
from .graphics import (IDENTITY, ContextData, Matrix, PathData, Point, apply, concat, dashed, invert, outline,
                       rect_points, scale_of, transformed_rect)
from .libsystem import libc
from .objc import Runtime, data_provider, host_class

for _n in ("__CGContext", "__CGColor", "__CGColorSpace", "__CGPath"):
    host_class(_n, "NSObject")
host_class("__CGMutablePath", "__CGPath")


def _R(L) -> Runtime:
    return L.m.objc


def _read_matrix(R: Runtime, addr: int) -> Matrix:
    return struct.unpack("<6d", R.m.read(addr, 48)) if addr else IDENTITY


def _ret_matrix(R: Runtime, m: Matrix) -> None:
    R.m.write(R.x(8), struct.pack("<6d", *m))


def _points(L, addr: int, count: int) -> List[Point]:
    return [struct.unpack("<2d", L.m.read(addr + 16 * i, 16)) for i in range(count)]


# ======================================================================= the context

def _ctx(R: Runtime, obj: int) -> Optional[ContextData]:
    c = R.state.get(obj)
    return c if isinstance(c, ContextData) else None


@libc("NSGraphicsGetCurrentContext", "UIGraphicsGetCurrentContext")
def _graphics_current(L):
    from .appkit_drawing import cg_context, current

    R = _R(L)
    d = current(R)
    L.ret(cg_context(R, d) if d else 0)


def on_context(*names: str):
    """A function whose first argument is a context: called as fn(R, L, c), not at all without one."""
    def add(fn):
        @libc(*names)
        def stub(L):
            R = _R(L)
            c = _ctx(R, L.arg(0))
            if c is not None:
                fn(R, L, c)
        return fn
    return add


def _rect_arg(R: Runtime, first: int = 0):
    return tuple(R.d(first + i) for i in range(4))


# --- the graphics state

@on_context("CGContextSaveGState")
def _cg_save(R, L, c):
    c.save()


@on_context("CGContextRestoreGState")
def _cg_restore(R, L, c):
    c.restore()


def _set_ink(L, c: ContextData, rgba) -> None:
    if "Fill" in L.stub_kind:
        c.gs.fill = rgba
    else:
        c.gs.stroke = rgba


@on_context("CGContextSetRGBFillColor", "CGContextSetRGBStrokeColor")
def _cg_set_rgb(R, L, c):
    _set_ink(L, c, (R.d(0), R.d(1), R.d(2), R.d(3)))


@on_context("CGContextSetGrayFillColor", "CGContextSetGrayStrokeColor")
def _cg_set_gray(R, L, c):
    _set_ink(L, c, (R.d(0), R.d(0), R.d(0), R.d(1)))


@on_context("CGContextSetCMYKFillColor", "CGContextSetCMYKStrokeColor")
def _cg_set_cmyk(R, L, c):
    _set_ink(L, c, from_components((R.d(0), R.d(1), R.d(2), R.d(3), R.d(4)), 4))


@on_context("CGContextSetFillColorWithColor", "CGContextSetStrokeColorWithColor")
def _cg_set_color(R, L, c):
    rgba = R.state.get(L.arg(1)) if L.arg(1) else None
    if isinstance(rgba, tuple):
        _set_ink(L, c, rgba)


@on_context("CGContextSetFillColorSpace", "CGContextSetStrokeColorSpace")
def _cg_set_space(R, L, c):
    n = R.state.get(L.arg(1))
    n = n if isinstance(n, int) else 3
    if "Fill" in L.stub_kind:
        c.gs.fill_space, c.gs.fill = n, (0.0, 0.0, 0.0, 1.0)
    else:
        c.gs.stroke_space, c.gs.stroke = n, (0.0, 0.0, 0.0, 1.0)


@on_context("CGContextSetFillColor", "CGContextSetStrokeColor")
def _cg_set_components(R, L, c):
    if L.arg(1):
        n = c.gs.fill_space if "Fill" in L.stub_kind else c.gs.stroke_space
        _set_ink(L, c, from_components(struct.unpack(f"<{n + 1}d", L.m.read(L.arg(1), 8 * (n + 1))), n))


def from_components(v, n: int) -> tuple:
    """A colour's components (alpha last) in a gray (1), RGB (3) or CMYK (4) space as RGBA."""
    if n == 1:
        return v[0], v[0], v[0], v[1]
    if n == 4:
        return tuple((1 - x) * (1 - v[3]) for x in v[:3]) + (v[4],)
    return tuple(v[:4])


@on_context("CGContextSetLineWidth")
def _cg_line_width(R, L, c):
    c.gs.line_width = R.d(0)


@on_context("CGContextSetLineCap")
def _cg_cap(R, L, c):
    c.gs.cap = min(L.arg(1) & 0xFFFFFFFF, 2)


@on_context("CGContextSetLineJoin")
def _cg_join(R, L, c):
    c.gs.join = min(L.arg(1) & 0xFFFFFFFF, 2)


@on_context("CGContextSetMiterLimit")
def _cg_miter(R, L, c):
    c.gs.miter = R.d(0)


@on_context("CGContextSetLineDash")
def _cg_dash(R, L, c):
    n = L.arg(2) if L.arg(1) else 0
    c.gs.dash = (R.d(0), struct.unpack(f"<{n}d", L.m.read(L.arg(1), 8 * n)) if n else ())


@on_context("CGContextSetAlpha")
def _cg_alpha(R, L, c):
    c.gs.alpha = max(0.0, min(1.0, R.d(0)))


@on_context("CGContextSetShadow", "CGContextSetShadowWithColor")
def _cg_shadow(R, L, c):
    color = R.state.get(L.arg(1)) if "Color" in L.stub_kind else (0.0, 0.0, 0.0, 1 / 3)
    c.gs.shadow = (R.d(0), R.d(1), R.d(2), color) if isinstance(color, tuple) else None


@libc("CGContextSetShouldAntialias", "CGContextSetAllowsAntialiasing", "CGContextSetInterpolationQuality",
      "CGContextSetBlendMode", "CGContextSetFlatness", "CGContextSetTextDrawingMode", "CGContextSetShouldSmoothFonts",
      "CGContextSetAllowsFontSmoothing", "CGContextSetFontSmoothingStyle", "CGContextSetAllowsFontSubpixelPositioning",
      "CGContextSetShouldSubpixelPositionFonts", "CGContextSetAllowsFontSubpixelQuantization",
      "CGContextSetShouldSubpixelQuantizeFonts", "CGContextSetRenderingIntent", "CGContextSetPatternPhase",
      "CGContextFlush", "CGContextSynchronize", "CGContextSetCharacterSpacing", "CGContextSetFillPattern",
      "CGContextSetStrokePattern")
def _cg_ignored(L):
    pass   # state mactowin's painters do not model


@libc("CGContextGetInterpolationQuality", "CGContextGetFontSmoothingStyle")
def _cg_zero(L):
    L.ret(0)


# --- the CTM

def prepend(c: ContextData, m: Matrix) -> None:
    c.gs.ctm = concat(m, c.gs.ctm)


@on_context("CGContextTranslateCTM")
def _cg_translate(R, L, c):
    prepend(c, (1.0, 0.0, 0.0, 1.0, R.d(0), R.d(1)))


@on_context("CGContextScaleCTM")
def _cg_scale(R, L, c):
    prepend(c, (R.d(0), 0.0, 0.0, R.d(1), 0.0, 0.0))


@on_context("CGContextRotateCTM")
def _cg_rotate(R, L, c):
    a = R.d(0)
    prepend(c, (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0.0, 0.0))


@on_context("CGContextConcatCTM")
def _cg_concat(R, L, c):
    prepend(c, _read_matrix(R, L.arg(1)))


@libc("CGContextGetCTM", "CGContextGetUserSpaceToDeviceSpaceTransform")
def _cg_get_ctm(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    _ret_matrix(R, c.gs.ctm if c else IDENTITY)


@libc("CGContextGetClipBoundingBox")
def _cg_clip_box(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    R.ret_d(*(c.user_clip() if c else (0.0, 0.0, 0.0, 0.0)))


@on_context("CGContextConvertRectToDeviceSpace", "CGContextConvertRectToUserSpace")
def _cg_convert_rect(R, L, c):
    m = c.gs.ctm if "Device" in L.stub_kind else invert(c.gs.ctm)
    R.ret_d(*transformed_rect(m, _rect_arg(R)))


@on_context("CGContextConvertPointToDeviceSpace", "CGContextConvertPointToUserSpace")
def _cg_convert_point(R, L, c):
    R.ret_d(*apply(c.gs.ctm if "Device" in L.stub_kind else invert(c.gs.ctm), R.d(0), R.d(1)))


@on_context("CGContextConvertSizeToDeviceSpace", "CGContextConvertSizeToUserSpace")
def _cg_convert_size(R, L, c):
    a, b, cc, d, _x, _y = c.gs.ctm if "Device" in L.stub_kind else invert(c.gs.ctm)
    w, h = R.d(0), R.d(1)
    R.ret_d(a * w + cc * h, b * w + d * h)


# --- immediate drawing

@on_context("CGContextFillRect", "CGContextStrokeRect", "CGContextClearRect", "CGContextFillEllipseInRect",
            "CGContextStrokeEllipseInRect", "CGContextStrokeRectWithWidth")
def _cg_draw_rect(R, L, c):
    r, kind = _rect_arg(R), L.stub_kind
    path = PathData()
    (path.ellipse if "Ellipse" in kind else path.rect)(*r)
    path = path.transformed(c.gs.ctm)
    if kind == "CGContextClearRect":
        if c.painter is not None:
            c.painter.clear_rect(transformed_rect(c.full(), r))
            c.touched()
    elif "Fill" in kind:
        c.fill_path(path)
    else:
        c.stroke_path(path, width=R.d(4) if kind.endswith("WithWidth") else None)


@on_context("CGContextFillRects")
def _cg_fill_rects(R, L, c):
    for i in range(L.arg(2)):
        c.fill_path(c.user_rect(*struct.unpack("<4d", L.m.read(L.arg(1) + 32 * i, 32))))


@on_context("CGContextStrokeLineSegments")
def _cg_segments(R, L, c):
    pts, path = _points(L, L.arg(1), L.arg(2)), PathData()
    for a, b in zip(pts[::2], pts[1::2]):
        path.move(a)
        path.line(b)
    c.stroke_path(path.transformed(c.gs.ctm))


# --- the current path (kept in transformed coordinates, as Quartz does)

@on_context("CGContextBeginPath")
def _cg_begin(R, L, c):
    c.path = PathData()


@on_context("CGContextMoveToPoint")
def _cg_move(R, L, c):
    c.path.move(apply(c.gs.ctm, R.d(0), R.d(1)))


@on_context("CGContextAddLineToPoint")
def _cg_line(R, L, c):
    c.path.line(apply(c.gs.ctm, R.d(0), R.d(1)))


@on_context("CGContextAddCurveToPoint")
def _cg_curve(R, L, c):
    c.path.curve(*(apply(c.gs.ctm, R.d(i), R.d(i + 1)) for i in (0, 2, 4)))


@on_context("CGContextAddQuadCurveToPoint")
def _cg_quad(R, L, c):
    c.path.quad(*(apply(c.gs.ctm, R.d(i), R.d(i + 1)) for i in (0, 2)))


@on_context("CGContextAddArc")
def _cg_arc(R, L, c):
    c.path.arc(R.d(0), R.d(1), R.d(2), R.d(3), R.d(4), bool(L.arg(1) & 0xFFFFFFFF), c.gs.ctm)


@on_context("CGContextAddArcToPoint")
def _cg_arc_to(R, L, c):
    # (in user space, where the arc is a circle's)
    back, part = invert(c.gs.ctm), PathData()
    part.move(apply(back, *c.path.last()))
    part.arc_to((R.d(0), R.d(1)), (R.d(2), R.d(3)), R.d(4))
    c.path.elements += part.transformed(c.gs.ctm).elements[1:]


@on_context("CGContextAddRect", "CGContextAddEllipseInRect")
def _cg_add_rect(R, L, c):
    path = PathData()
    (path.ellipse if "Ellipse" in L.stub_kind else path.rect)(*_rect_arg(R))
    c.path.add(path, c.gs.ctm)


@on_context("CGContextAddRects")
def _cg_add_rects(R, L, c):
    for i in range(L.arg(2)):
        c.path.add(c.user_rect(*struct.unpack("<4d", L.m.read(L.arg(1) + 32 * i, 32))))


@on_context("CGContextAddLines")
def _cg_add_lines(R, L, c):
    for i, p in enumerate(_points(L, L.arg(1), L.arg(2))):
        (c.path.line if i else c.path.move)(apply(c.gs.ctm, *p))


@on_context("CGContextClosePath")
def _cg_close(R, L, c):
    c.path.close()


@on_context("CGContextAddPath")
def _cg_add_path(R, L, c):
    src = _pathdata(R, L.arg(1))
    if src:
        c.path.add(src, c.gs.ctm)


@on_context("CGContextReplacePathWithStrokedPath")
def _cg_stroked_path(R, L, c):
    c.path = _stroked(c.path, c.gs.line_width * scale_of(c.gs.ctm), c.gs.cap, c.gs.join, c.gs.miter)


def _stroked(path: PathData, width: float, cap: int, join: int, miter: float) -> PathData:
    out = PathData()
    for pts in outline(path.contours(), width, cap, join, miter):
        out.polygon(pts)
    return out


def _take_path(c: ContextData) -> PathData:
    path, c.path = c.path, PathData()
    return path


@on_context("CGContextFillPath", "CGContextEOFillPath")
def _cg_fill_path(R, L, c):
    c.fill_path(_take_path(c), "EO" in L.stub_kind)


@on_context("CGContextStrokePath")
def _cg_stroke_path(R, L, c):
    c.stroke_path(_take_path(c))


@on_context("CGContextDrawPath")
def _cg_draw_path(R, L, c):
    mode, path = L.arg(1) & 0xFFFFFFFF, _take_path(c)       # kCGPathFill, EOFill, Stroke, FillStroke, EOFillStroke
    if mode in (0, 1, 3, 4):
        c.fill_path(path, mode in (1, 4))
    if mode in (2, 3, 4):
        c.stroke_path(path)


@on_context("CGContextClip", "CGContextEOClip")
def _cg_clip(R, L, c):
    c.clip_path(_take_path(c), "EO" in L.stub_kind)


@on_context("CGContextClipToRect")
def _cg_clip_rect(R, L, c):
    c.clip_path(c.user_rect(*_rect_arg(R)))


@on_context("CGContextClipToRects")
def _cg_clip_rects(R, L, c):
    path = PathData()
    for i in range(L.arg(2)):
        path.add(c.user_rect(*struct.unpack("<4d", L.m.read(L.arg(1) + 32 * i, 32))))
    c.clip_path(path)


@on_context("CGContextClipToMask")
def _cg_clip_mask(R, L, c):
    """An image mask paints where it is black, another image used as one where it is opaque (or, gray, light)."""
    from .coregraphics_image import mask_alpha

    r = _rect_arg(R)
    c.clip_path(c.user_rect(*r))
    got = mask_alpha(R, L.arg(1))
    if got is not None:
        c.gs.mask = (transformed_rect(c.gs.ctm, r),) + got


@on_context("CGContextResetClip")
def _cg_reset_clip(R, L, c):
    if c.painter is not None:
        c._drop_clips()
    c.gs.mask = None


@libc("CGContextIsPathEmpty")
def _cg_path_empty(L):
    c = _ctx(_R(L), L.arg(0))
    L.ret(1 if not c or c.path.empty() else 0)


@libc("CGContextGetPathBoundingBox")
def _cg_path_box(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    box = c.path.control_bounds() if c else None
    R.ret_d(*(transformed_rect(invert(c.gs.ctm), box) if box else NULL_RECT))


@libc("CGContextGetPathCurrentPoint")
def _cg_path_point(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    R.ret_d(*(apply(invert(c.gs.ctm), *c.path.last()) if c and not c.path.empty() else (0.0, 0.0)))


@libc("CGContextCopyPath")
def _cg_copy_path(L):
    R = _R(L)
    c = _ctx(R, L.arg(0))
    L.ret(new_path(R, c.path.transformed(invert(c.gs.ctm)), False) if c and not c.path.empty() else 0)


@libc("CGContextPathContainsPoint")
def _cg_path_contains(L):
    c, R = _ctx(_R(L), L.arg(0)), _R(L)
    L.ret(1 if c and c.path.contains(*apply(c.gs.ctm, R.d(0), R.d(1)), L.arg(1) & 0xFFFFFFFF in (1, 4)) else 0)


@libc("CGContextGetTypeID")
def _cg_context_type(L):
    L.ret(1001)


@libc("CGColorGetTypeID", "CGPathGetTypeID")
def _type_ids(L):
    L.ret(1104 if L.stub_kind == "CGColorGetTypeID" else 1105)


# ======================================================================= CGPath objects

NULL_RECT = (math.inf, math.inf, 0.0, 0.0)


def _pathdata(R: Runtime, obj: int) -> Optional[PathData]:
    p = R.state.get(obj)
    return p if isinstance(p, PathData) else None


def new_path(R: Runtime, data: Optional[PathData] = None, mutable: bool = True) -> int:
    obj = R.alloc(R.host("__CGMutablePath" if mutable else "__CGPath"))
    R.state[obj] = data if data is not None else PathData()
    return obj


@libc("CGPathCreateMutable")
def _path_create(L):
    L.ret(new_path(_R(L)))


@libc("CGPathCreateCopy", "CGPathCreateMutableCopy")
def _path_copy(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    L.ret(new_path(R, p.copy(), "Mutable" in L.stub_kind) if p else 0)


@libc("CGPathCreateCopyByTransformingPath", "CGPathCreateMutableCopyByTransformingPath")
def _path_transform(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    L.ret(new_path(R, p.transformed(_read_matrix(R, L.arg(1))), "Mutable" in L.stub_kind) if p else 0)


@libc("CGPathCreateCopyByStrokingPath")
def _path_stroke_copy(L):
    # (path, transform, width, cap, join, miter limit)
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    if not p:
        return L.ret(0)
    out = _stroked(p, R.d(0), min(L.arg(2) & 0xFFFFFFFF, 2), min(L.arg(3) & 0xFFFFFFFF, 2), R.d(1))
    L.ret(new_path(R, out.transformed(_read_matrix(R, L.arg(1))), False))


@libc("CGPathCreateCopyByDashingPath")
def _path_dash_copy(L):
    # (path, transform, phase, lengths, count)
    R = _R(L)
    p, n = _pathdata(R, L.arg(0)), L.arg(3)
    if not p:
        return L.ret(0)
    out = PathData()
    for pts, _c in dashed(p.contours(), struct.unpack(f"<{n}d", L.m.read(L.arg(2), 8 * n)), R.d(0)):
        out.polygon(pts, False)
    L.ret(new_path(R, out.transformed(_read_matrix(R, L.arg(1))), False))


@libc("CGPathCreateWithRect", "CGPathCreateWithEllipseInRect")
def _path_with_rect(L):
    R, d = _R(L), PathData()
    (d.ellipse if "Ellipse" in L.stub_kind else d.rect)(*_rect_arg(R))
    L.ret(new_path(R, d.transformed(_read_matrix(R, L.arg(0))), False))


@libc("CGPathCreateWithRoundedRect")
def _path_round(L):
    R, d = _R(L), PathData()
    d.rounded(*_rect_arg(R), R.d(4), R.d(5))
    L.ret(new_path(R, d.transformed(_read_matrix(R, L.arg(0))), False))


def on_path(*names: str):
    """A function that adds to a path: (path, transform or something else, ...), called as fn(R, L, path)."""
    def add(fn):
        @libc(*names)
        def stub(L):
            R = _R(L)
            p = _pathdata(R, L.arg(0))
            if p is not None:
                fn(R, L, p)
        return fn
    return add


@on_path("CGPathMoveToPoint", "CGPathAddLineToPoint")
def _path_move_line(R, L, p):
    (p.move if "Move" in L.stub_kind else p.line)(apply(_read_matrix(R, L.arg(1)), R.d(0), R.d(1)))


@on_path("CGPathAddCurveToPoint")
def _path_curve(R, L, p):
    m = _read_matrix(R, L.arg(1))
    p.curve(*(apply(m, R.d(i), R.d(i + 1)) for i in (0, 2, 4)))


@on_path("CGPathAddQuadCurveToPoint")
def _path_quad(R, L, p):
    m = _read_matrix(R, L.arg(1))
    p.quad(*(apply(m, R.d(i), R.d(i + 1)) for i in (0, 2)))


@on_path("CGPathAddArc")
def _path_arc(R, L, p):
    p.arc(R.d(0), R.d(1), R.d(2), R.d(3), R.d(4), bool(L.arg(2) & 0xFF), _read_matrix(R, L.arg(1)))


@on_path("CGPathAddRelativeArc")
def _path_relative_arc(R, L, p):
    p.arc(R.d(0), R.d(1), R.d(2), R.d(3), R.d(3) + R.d(4), R.d(4) < 0, _read_matrix(R, L.arg(1)))


@on_path("CGPathAddArcToPoint")
def _path_arc_to(R, L, p):
    p.arc_to((R.d(0), R.d(1)), (R.d(2), R.d(3)), R.d(4))


@on_path("CGPathAddRect", "CGPathAddEllipseInRect")
def _path_add_rect(R, L, p):
    d = PathData()
    (d.ellipse if "Ellipse" in L.stub_kind else d.rect)(*_rect_arg(R))
    p.add(d, _read_matrix(R, L.arg(1)))


@on_path("CGPathAddRoundedRect")
def _path_add_rounded(R, L, p):
    d = PathData()
    d.rounded(*_rect_arg(R), R.d(4), R.d(5))
    p.add(d, _read_matrix(R, L.arg(1)))


@on_path("CGPathAddRects")
def _path_add_rects(R, L, p):
    d = PathData()
    for i in range(L.arg(3)):
        d.rect(*struct.unpack("<4d", L.m.read(L.arg(2) + 32 * i, 32)))
    p.add(d, _read_matrix(R, L.arg(1)))


@on_path("CGPathAddLines")
def _path_add_lines(R, L, p):
    m = _read_matrix(R, L.arg(1))
    for i, pt in enumerate(_points(L, L.arg(2), L.arg(3))):
        (p.line if i else p.move)(apply(m, *pt))


@on_path("CGPathAddPath")
def _path_add_path(R, L, p):
    q = _pathdata(R, L.arg(2))
    if q:
        p.add(q, _read_matrix(R, L.arg(1)))


@on_path("CGPathCloseSubpath")
def _path_close(R, L, p):
    p.close()


@libc("CGPathGetBoundingBox", "CGPathGetPathBoundingBox")
def _path_bounds(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    box = (p.bounds() if "PathBounding" in L.stub_kind else p.control_bounds()) if p else None
    R.ret_d(*(box or NULL_RECT))


@libc("CGPathGetCurrentPoint")
def _path_current(L):
    p = _pathdata(_R(L), L.arg(0))
    _R(L).ret_d(*(p.last() if p else (0.0, 0.0)))


@libc("CGPathIsEmpty")
def _path_is_empty(L):
    p = _pathdata(_R(L), L.arg(0))
    L.ret(1 if not p or p.empty() else 0)


@libc("CGPathIsRect")
def _path_is_rect(L):
    p = _pathdata(_R(L), L.arg(0))
    r = p.as_rect() if p else None
    if r and L.arg(1):
        L.m.write(L.arg(1), struct.pack("<4d", *r))
    L.ret(1 if r else 0)


@libc("CGPathEqualToPath")
def _path_equal(L):
    a, b = _pathdata(_R(L), L.arg(0)), _pathdata(_R(L), L.arg(1))
    L.ret(1 if a is b or a and b and a.elements == b.elements else 0)


@libc("CGPathContainsPoint")
def _path_contains(L):
    # (path, transform, point, even-odd)
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    at = apply(invert(_read_matrix(R, L.arg(1))), R.d(0), R.d(1))
    L.ret(1 if p and p.contains(*at, bool(L.arg(2) & 0xFF)) else 0)


@libc("CGPathApply", "CGPathApplyWithBlock")
def _path_apply(L):
    """Hands each element over as struct { CGPathElementType type; CGPoint *points; }."""
    from .objc import call_block

    R = _R(L)
    p = _pathdata(R, L.arg(0))
    info, fn = (L.arg(1), L.arg(2)) if L.stub_kind == "CGPathApply" else (0, L.arg(1))
    if not p or not fn:
        return
    cell = L.malloc_(16 + 48)
    for e in list(p.elements):
        L.m.write(cell, struct.pack("<QQ", "MLQCZ".index(e[0]), cell + 16) +
                  b"".join(struct.pack("<2d", *pt) for pt in e[1:]))
        if info or L.stub_kind == "CGPathApply":
            L.m.call(fn, info, cell)
        else:
            call_block(R, fn, cell)
    L.free_(cell)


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
    L.ret(new_cgcolor(R, from_components(struct.unpack(f"<{n + 1}d", L.m.read(L.arg(1), 8 * (n + 1))), n)))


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
    pts = [apply(m, *p) for p in rect_points(*_std(_rect(R)))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    R.ret_d(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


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

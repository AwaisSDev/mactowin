"""NSBezierPath, and AppKit's functions that fill, frame and clip rectangles. All draw through the current context."""

from __future__ import annotations

import math
import struct
from typing import List, Optional

from . import appkit
from .appkit import app_state, rect_args
from .appkit_extras import APPKIT_MODULES, _color_rgba
from .foundation import new_string
from .foundation_collections import _cls_new, _new, _raise
from .graphics import ContextData, PathData
from .libsystem import libc
from .objc import Runtime

APPKIT_MODULES.add("bezier")
EVEN_ODD = 1


def context(R: Runtime) -> ContextData:
    """The context AppKit draws in; one without a painter while nothing is being drawn."""
    return app_state(R).drawing.ctx


class Path:
    """What an NSBezierPath holds. A None setting follows the class's default."""

    def __init__(self, data: Optional[PathData] = None):
        self.data = data if data is not None else PathData()
        self.width: Optional[float] = None
        self.cap: Optional[int] = None
        self.join: Optional[int] = None
        self.miter: Optional[float] = None
        self.winding: Optional[int] = None
        self.flatness = 0.6
        self.dash = (0.0, ())

    def copy(self) -> "Path":
        new = Path()
        new.__dict__.update(self.__dict__)
        new.data = self.data.copy()
        return new


_DEFAULTS = {"LineWidth": 1.0, "LineCapStyle": 0, "LineJoinStyle": 0, "MiterLimit": 10.0, "WindingRule": 0,
             "Flatness": 0.6}
_FIELDS = {"LineWidth": "width", "LineCapStyle": "cap", "LineJoinStyle": "join", "MiterLimit": "miter",
           "WindingRule": "winding", "Flatness": "flatness"}


def _default(R: Runtime, name: str):
    return R.data_cells.get("bezier-defaults", _DEFAULTS)[name]


def path_of(R: Runtime, obj: int) -> Path:
    p = R.state.get(obj)
    if not isinstance(p, Path):
        p = R.state[obj] = Path()
    return p


def new_bezier(R: Runtime, data: Optional[PathData] = None, cls: int = 0) -> int:
    obj = R.alloc(R.by_addr[cls] if cls else R.host("NSBezierPath"))
    R.state[obj] = Path(data)
    return obj


def _setting(R: Runtime, p: Path, name: str):
    v = getattr(p, _FIELDS[name])
    return _default(R, name) if v is None else v


# ======================================================================= making paths

@_cls_new("NSBezierPath", "bezierPath")
def _bp_new(R, cls, sel):
    R.ret(new_bezier(R, None, cls))


@_cls_new("NSBezierPath", "bezierPathWithRect:", "bezierPathWithOvalInRect:",
          "bezierPathWithRoundedRect:xRadius:yRadius:")
def _bp_with(R, cls, sel):
    data = PathData()
    if "Rounded" in sel:
        data.rounded(*rect_args(R), R.d(4), R.d(5))
    else:
        (data.ellipse if "Oval" in sel else data.rect)(*rect_args(R))
    R.ret(new_bezier(R, data, cls))


@_cls_new("NSBezierPath", "bezierPathWithCGPath:")
def _bp_with_cg(R, cls, sel):
    from .coregraphics import _pathdata

    data = _pathdata(R, R.x(2))
    R.ret(new_bezier(R, data.copy() if data else None, cls))


@_new("NSBezierPath", "init")
def _bp_init(R, obj, sel):
    path_of(R, obj)
    R.ret(obj)


@_new("NSBezierPath", "copy", "copyWithZone:")
def _bp_copy(R, obj, sel):
    new = R.alloc(R.class_of(obj))
    R.state[new] = path_of(R, obj).copy()
    R.ret(new)


@_new("NSBezierPath", "bezierPathByReversingPath", "bezierPathByFlatteningPath")
def _bp_derived(R, obj, sel):
    p = path_of(R, obj).copy()
    if "Reversing" in sel:
        p.data = p.data.reversed()
    else:
        flat = PathData()
        for pts, closed in p.data.contours():
            flat.polygon(pts, closed)
        p.data = flat
    new = R.alloc(R.host("NSBezierPath"))
    R.state[new] = p
    R.ret(new)


# ======================================================================= building

@_new("NSBezierPath", "moveToPoint:", "lineToPoint:", "relativeMoveToPoint:", "relativeLineToPoint:")
def _bp_move_line(R, obj, sel):
    data, (x, y) = path_of(R, obj).data, (R.d(0), R.d(1))
    if sel.startswith("relative"):
        if data.empty():
            return _raise(R, "NSGenericException", f"-[NSBezierPath {sel}]: No current point for relative operation")
        px, py = data.last()
        x, y = x + px, y + py
    (data.line if "ineTo" in sel else data.move)((x, y))


@_new("NSBezierPath", "curveToPoint:controlPoint1:controlPoint2:", "relativeCurveToPoint:controlPoint1:controlPoint2:")
def _bp_curve(R, obj, sel):
    data = path_of(R, obj).data
    if data.empty():
        return _raise(R, "NSGenericException", f"-[NSBezierPath {sel}]: No current point for curve")
    dx, dy = data.last() if sel.startswith("relative") else (0.0, 0.0)
    end, c1, c2 = ((R.d(i) + dx, R.d(i + 1) + dy) for i in (0, 2, 4))
    data.curve(c1, c2, end)


@_new("NSBezierPath", "curveToPoint:controlPoint:")
def _bp_quad(R, obj, sel):
    path_of(R, obj).data.quad((R.d(2), R.d(3)), (R.d(0), R.d(1)))


@_new("NSBezierPath", "closePath")
def _bp_close(R, obj, sel):
    path_of(R, obj).data.close()


@_new("NSBezierPath", "removeAllPoints")
def _bp_clear(R, obj, sel):
    path_of(R, obj).data = PathData()


@_new("NSBezierPath", "appendBezierPath:")
def _bp_append(R, obj, sel):
    if R.x(2):
        path_of(R, obj).data.add(path_of(R, R.x(2)).data)


@_new("NSBezierPath", "appendBezierPathWithRect:", "appendBezierPathWithOvalInRect:",
      "appendBezierPathWithRoundedRect:xRadius:yRadius:")
def _bp_append_shape(R, obj, sel):
    data = path_of(R, obj).data
    if "Rounded" in sel:
        data.rounded(*rect_args(R), R.d(4), R.d(5))
    else:
        (data.ellipse if "Oval" in sel else data.rect)(*rect_args(R))


@_new("NSBezierPath", "appendBezierPathWithPoints:count:")
def _bp_append_points(R, obj, sel):
    data = path_of(R, obj).data
    for i in range(R.x(3)):
        p = struct.unpack("<2d", R.m.read(R.x(2) + 16 * i, 16))
        (data.move if data.empty() else data.line)(p)


@_new("NSBezierPath", "appendBezierPathWithArcWithCenter:radius:startAngle:endAngle:",
      "appendBezierPathWithArcWithCenter:radius:startAngle:endAngle:clockwise:")
def _bp_arc(R, obj, sel):
    clockwise = sel.endswith("clockwise:") and bool(R.x(2) & 0xFF)
    path_of(R, obj).data.arc(R.d(0), R.d(1), R.d(2), math.radians(R.d(3)), math.radians(R.d(4)), clockwise)


@_new("NSBezierPath", "appendBezierPathWithArcFromPoint:toPoint:radius:")
def _bp_arc_from(R, obj, sel):
    data = path_of(R, obj).data
    if data.empty():
        data.move((R.d(0), R.d(1)))
    data.arc_to((R.d(0), R.d(1)), (R.d(2), R.d(3)), R.d(4))


@_new("NSBezierPath", "appendBezierPathWithCGGlyph:inFont:", "appendBezierPathWithCGGlyphs:count:inFont:",
      "appendBezierPathWithGlyph:inFont:", "appendBezierPathWithGlyphs:count:inFont:")
def _bp_glyphs(R, obj, sel):
    pass                                                   # the outlines of characters are the host's


@_new("NSBezierPath", "transformUsingAffineTransform:")
def _bp_transform(R, obj, sel):
    from .foundation_values import matrix

    p = path_of(R, obj)
    p.data = p.data.transformed(matrix(R, R.x(2)))


# ======================================================================= settings

for _name, _field in _FIELDS.items():
    _is_int = _name in ("LineCapStyle", "LineJoinStyle", "WindingRule")

    def _get(R, obj, sel, name=_name, whole=_is_int):
        v = _setting(R, path_of(R, obj), name)
        (R.ret if whole else R.ret_d)(v)

    def _set(R, obj, sel, field=_field, whole=_is_int):
        setattr(path_of(R, obj), field, R.x(2) if whole else R.d(0))

    def _get_default(R, cls, sel, name=_name, whole=_is_int):
        (R.ret if whole else R.ret_d)(_default(R, name))

    def _set_default(R, cls, sel, name=_name, whole=_is_int):
        R.data_cells.setdefault("bezier-defaults", dict(_DEFAULTS))[name] = R.x(2) if whole else R.d(0)
    _new("NSBezierPath", _name[0].lower() + _name[1:])(_get)
    _new("NSBezierPath", f"set{_name}:")(_set)
    _cls_new("NSBezierPath", f"default{_name}")(_get_default)
    _cls_new("NSBezierPath", f"setDefault{_name}:")(_set_default)


@_new("NSBezierPath", "setLineDash:count:phase:")
def _bp_set_dash(R, obj, sel):
    n = R.x(3) if R.x(2) else 0
    path_of(R, obj).dash = (R.d(0), struct.unpack(f"<{n}d", R.m.read(R.x(2), 8 * n)) if n else ())


@_new("NSBezierPath", "getLineDash:count:phase:")
def _bp_get_dash(R, obj, sel):
    phase, lengths = path_of(R, obj).dash
    if R.x(2):
        R.m.write(R.x(2), struct.pack(f"<{len(lengths)}d", *lengths))
    if R.x(3):
        R.m.put_u64(R.x(3), len(lengths))
    if R.x(4):
        R.m.write(R.x(4), struct.pack("<d", phase))


# ======================================================================= asking

@_new("NSBezierPath", "isEmpty")
def _bp_empty(R, obj, sel):
    R.ret(1 if path_of(R, obj).data.empty() else 0)


@_new("NSBezierPath", "bounds", "controlPointBounds")
def _bp_bounds(R, obj, sel):
    data = path_of(R, obj).data
    R.ret_d(*((data.bounds() if sel == "bounds" else data.control_bounds()) or (0.0, 0.0, 0.0, 0.0)))


@_new("NSBezierPath", "currentPoint")
def _bp_current(R, obj, sel):
    data = path_of(R, obj).data
    if data.empty():
        return _raise(R, "NSGenericException", "-[NSBezierPath currentPoint]: No current point")
    R.ret_d(*data.last())


@_new("NSBezierPath", "containsPoint:")
def _bp_contains(R, obj, sel):
    p = path_of(R, obj)
    R.ret(1 if p.data.contains(R.d(0), R.d(1), _setting(R, p, "WindingRule") == EVEN_ODD) else 0)


@_new("NSBezierPath", "elementCount")
def _bp_count(R, obj, sel):
    R.ret(len(path_of(R, obj).data.elements))


@_new("NSBezierPath", "elementAtIndex:", "elementAtIndex:associatedPoints:")
def _bp_element(R, obj, sel):
    elements, i = path_of(R, obj).data.elements, R.x(2)
    if i >= len(elements):
        return _raise(R, "NSRangeException", f"-[NSBezierPath {sel}]: index ({i}) beyond bounds ({len(elements)})")
    e = elements[i]
    if sel.endswith("Points:") and R.x(3):
        pts = e[1:] or (path_of(R, obj).data.start,)
        R.m.write(R.x(3), b"".join(struct.pack("<2d", *p) for p in pts))
    R.ret({"M": 0, "L": 1, "C": 2, "Z": 3, "Q": 4}[e[0]])


@_new("NSBezierPath", "setAssociatedPoints:atIndex:")
def _bp_set_element(R, obj, sel):
    elements, i = path_of(R, obj).data.elements, R.x(3)
    if i < len(elements):
        n = len(elements[i]) - 1
        elements[i] = (elements[i][0],) + tuple(struct.unpack("<2d", R.m.read(R.x(2) + 16 * k, 16)) for k in range(n))


@_new("NSBezierPath", "CGPath")
def _bp_cgpath(R, obj, sel):
    from .coregraphics import new_path

    R.ret(new_path(R, path_of(R, obj).data.copy(), False))


@_new("NSBezierPath", "setCGPath:")
def _bp_set_cgpath(R, obj, sel):
    from .coregraphics import _pathdata

    data = _pathdata(R, R.x(2)) if R.x(2) else None
    path_of(R, obj).data = data.copy() if data else PathData()


@_new("NSBezierPath", "description", "debugDescription")
def _bp_description(R, obj, sel):
    data = path_of(R, obj).data
    words = {"M": "moveto", "L": "lineto", "C": "curveto", "Q": "quadraticto", "Z": "closepath"}
    lines = ["".join(f"{x:f} {y:f} " for x, y in e[1:]) + words[e[0]] for e in data.elements]
    b = data.bounds()
    head = "Path <%#x>" % obj + ("\n  Bounds: {{%g, %g}, {%g, %g}}" % b if b else "")
    R.ret(new_string(R, "\n  ".join([head] + lines)))


# ======================================================================= drawing

def _stroke(R: Runtime, p: Path) -> None:
    c = context(R)
    gs = c.gs
    kept = gs.line_width, gs.cap, gs.join, gs.miter, gs.dash
    gs.line_width, gs.cap, gs.join, gs.miter = (_setting(R, p, n) for n in ("LineWidth", "LineCapStyle",
                                                                           "LineJoinStyle", "MiterLimit"))
    gs.dash = p.dash
    try:
        c.stroke_path(p.data.transformed(gs.ctm))
    finally:
        gs.line_width, gs.cap, gs.join, gs.miter, gs.dash = kept


@_new("NSBezierPath", "fill")
def _bp_fill(R, obj, sel):
    p, c = path_of(R, obj), context(R)
    c.fill_path(p.data.transformed(c.gs.ctm), _setting(R, p, "WindingRule") == EVEN_ODD)


@_new("NSBezierPath", "stroke")
def _bp_stroke(R, obj, sel):
    _stroke(R, path_of(R, obj))


@_new("NSBezierPath", "addClip", "setClip")
def _bp_clip(R, obj, sel):
    p, c = path_of(R, obj), context(R)
    if sel == "setClip" and c.painter is not None:
        c._drop_clips()
    c.clip_path(p.data.transformed(c.gs.ctm), _setting(R, p, "WindingRule") == EVEN_ODD)


@_cls_new("NSBezierPath", "fillRect:")
def _bp_fill_rect(R, cls, sel):
    fill_rect(R, rect_args(R))


@_cls_new("NSBezierPath", "strokeRect:", "strokeLineFromPoint:toPoint:")
def _bp_stroke_rect(R, cls, sel):
    data = PathData()
    if sel == "strokeRect:":
        data.rect(*rect_args(R))
    else:
        data.move((R.d(0), R.d(1)))
        data.line((R.d(2), R.d(3)))
    _stroke(R, Path(data))


@_cls_new("NSBezierPath", "clipRect:")
def _bp_clip_rect(R, cls, sel):
    c = context(R)
    c.clip_path(c.user_rect(*rect_args(R)))


@_cls_new("NSBezierPath", "drawPackedGlyphs:atPoint:")
def _bp_packed(R, cls, sel):
    pass


# ======================================================================= rectangle functions

def fill_rect(R: Runtime, r, rgba=None) -> None:
    c = context(R)
    if c.painter is not None and r[2] > 0 and r[3] > 0:
        c.fill_path(c.user_rect(*r), rgba=rgba)


def _frame(R: Runtime, r, t: float) -> None:
    x, y, w, h = r
    if w <= 2 * t or h <= 2 * t:
        return fill_rect(R, r)
    for bar in ((x, y, w, t), (x, y + h - t, w, t), (x, y + t, t, h - 2 * t), (x + w - t, y + t, t, h - 2 * t)):
        fill_rect(R, bar)


def _rects(L, ptr: int, count: int) -> List[tuple]:
    return [struct.unpack("<4d", L.m.read(ptr + 32 * i, 32)) for i in range(count)]


def _fill(R: Runtime, op: int, r, rgba=None) -> None:
    """Fill a rect with an NSCompositingOperation."""
    from .gui.mixing import COPY, operation

    c = context(R)
    mode = operation(op) or c.gs.blend
    if mode == COPY and c.color(rgba or c.gs.fill)[3] >= 0.999:
        mode = 0
    with c.blending(mode):
        fill_rect(R, r, rgba) if rgba else fill_rect(R, r)


COPIED = 1                                                 # NSCompositingOperationCopy


@libc("NSRectFill")
def _ns_rect_fill(L):
    _fill(L.m.objc, COPIED, rect_args(L.m.objc))


@libc("NSRectFillUsingOperation")
def _ns_rect_fill_op(L):
    _fill(L.m.objc, L.arg(0), rect_args(L.m.objc))


@libc("NSRectFillList", "NSRectFillListUsingOperation")
def _rect_fill_list(L):
    for r in _rects(L, L.arg(0), L.arg(1)):
        _fill(L.m.objc, L.arg(2) if L.stub_kind.endswith("Operation") else COPIED, r)


@libc("NSRectFillListWithColors", "NSRectFillListWithColorsUsingOperation")
def _rect_fill_list_colors(L):
    # (const NSRect *rects, NSColor *const *colors, NSInteger count[, op])
    for i, r in enumerate(_rects(L, L.arg(0), L.arg(2))):
        _fill(L.m.objc, L.arg(3) if L.stub_kind.endswith("Operation") else COPIED, r, _color_rgba(L.m.objc, L.m.u64(L.arg(1) + 8 * i)))


@libc("NSRectFillListWithGrays")
def _rect_fill_list_grays(L):
    for i, r in enumerate(_rects(L, L.arg(0), L.arg(2))):
        g = struct.unpack("<d", L.m.read(L.arg(1) + 8 * i, 8))[0]
        fill_rect(L.m.objc, r, (g, g, g, 1.0))


@libc("NSFrameRect", "NSFrameRectWithWidth", "NSFrameRectWithWidthUsingOperation")
def _ns_frame_rect(L):
    _frame(L.m.objc, rect_args(L.m.objc), 1.0 if L.stub_kind == "NSFrameRect" else L.m.d(4))


@libc("NSEraseRect")
def _ns_erase_rect(L):
    fill_rect(L.m.objc, rect_args(L.m.objc), (1.0, 1.0, 1.0, 1.0))


@libc("NSDrawWindowBackground")
def _draw_window_background(L):
    fill_rect(L.m.objc, rect_args(L.m.objc), (236 / 255, 236 / 255, 236 / 255, 1.0))


@libc("NSRectClip", "NSRectClipList")
def _ns_rect_clip(L):
    R = L.m.objc
    c, path = context(R), PathData()
    for r in [rect_args(R)] if L.stub_kind == "NSRectClip" else _rects(L, L.arg(0), L.arg(1)):
        path.add(c.user_rect(*r))
    c.clip_path(path)


@libc("NSDottedFrameRect")
def _ns_dotted(L):
    R = L.m.objc
    x, y, w, h = rect_args(R)
    p = Path()
    p.data.rect(x + 0.5, y + 0.5, max(0.0, w - 1), max(0.0, h - 1))
    p.dash = (0.0, (1.0, 1.0))
    kept, context(R).gs.stroke = context(R).gs.stroke, context(R).gs.fill
    _stroke(R, p)
    context(R).gs.stroke = kept


@libc("NSDrawThreePartImage", "NSDrawNinePartImage")
def _ns_draw_parts(L):
    """(frame, images..., [vertical,] operation, alpha, flipped): the corners as they are, the rest stretched."""
    from .appkit_extras import _img, draw_image

    R = L.m.objc
    x, y, w, h = rect_args(R)
    alpha = R.d(4)
    if L.stub_kind == "NSDrawNinePartImage":
        parts = [L.arg(i) if i < 8 else L.m.u64(R.m.sp) for i in range(9)]       # top left ... bottom right
        size = [_img(R, p).size if p else (0.0, 0.0) for p in parts]
        lw, rw, th, bh = size[0][0], size[2][0], size[0][1], size[6][1]
        cols = ((x, lw), (x + lw, max(0.0, w - lw - rw)), (x + w - rw, rw))
        rows = ((th, 0.0), (max(0.0, h - th - bh), th), (bh, h - bh))            # (height, from the top)
        if app_state(R).drawing.flipped:
            cells = [(cx, y + t, cw, rh) for rh, t in rows for cx, cw in cols]
        else:
            cells = [(cx, y + h - t - rh, cw, rh) for rh, t in rows for cx, cw in cols]
    else:
        parts, vertical = [L.arg(i) for i in range(3)], bool(L.arg(3) & 0xFF)
        size = [_img(R, p).size if p else (0.0, 0.0) for p in parts]
        if vertical:
            a, b = size[0][1], size[2][1]
            cells = [(x, y, w, a), (x, y + a, w, max(0.0, h - a - b)), (x, y + h - b, w, b)]
        else:
            a, b = size[0][0], size[2][0]
            cells = [(x, y, a, h), (x + a, y, max(0.0, w - a - b), h), (x + w - b, y, b, h)]
    for part, cell in zip(parts, cells):
        if part and cell[2] > 0 and cell[3] > 0:
            draw_image(R, part, appkit.device_rect(R, cell), appkit.painter(R), alpha)


@libc("NSHighlightRect", "NSDrawGrayBezel", "NSDrawGroove", "NSDrawLightBezel", "NSDrawWhiteBezel", "NSDrawButton",
      "NSDrawDarkBezel")
def _ns_draw_bezel(L):
    R = L.m.objc
    r = rect_args(R)
    if L.stub_kind == "NSHighlightRect":
        return fill_rect(R, r, (0.0, 0.0, 0.0, 0.2))
    if L.stub_kind != "NSDrawGroove":
        fill_rect(R, r, (1.0,) * 4 if "White" in L.stub_kind else (0.93, 0.93, 0.93, 1.0))
    c = context(R)
    kept, c.gs.fill = c.gs.fill, (0.7, 0.7, 0.7, 1.0)
    _frame(R, r, 1.0)
    c.gs.fill = kept


@libc("NSDrawBitmap", "NSShowAnimationEffect", "NSCopyBits")
def _draw_noop(L):
    pass

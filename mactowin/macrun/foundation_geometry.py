"""Foundation's geometry and range functions (NSInsetRect, NSPointInRect, NSStringFromRect,
NSUnionRange...) and the singletons empty literals compile to (@[] is ___NSArray0__struct, @{}
___NSDictionary0__struct).

Apple arm64 passes NSRect, NSPoint and NSSize as homogeneous float aggregates in d registers, and
returns them the same way; NSRange travels in two integer registers."""

from __future__ import annotations

import math
import re

from .foundation import new_array, new_string, py_str
from .libsystem import libc
from .objc import Runtime, data_provider


def _R(L) -> Runtime:
    return L.m.objc


def _d(L, i: int) -> float:
    return L.m.d(i)


def _rect(L, i: int = 0):
    return tuple(L.m.d(i + k) for k in range(4))


def _ret_d(L, *vals: float) -> None:
    for i, v in enumerate(vals):
        L.m.set_d(i, float(v))


def _norm(r):
    x, y, w, h = r
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    return x, y, w, h


def _empty(r) -> bool:
    return r[2] <= 0 or r[3] <= 0


def _fmt(v: float) -> str:
    """%g, as NSStringFromRect prints numbers."""
    return "%g" % v


# ======================================================================= rectangles

@libc("NSInsetRect")
def _inset(L):
    x, y, w, h = _rect(L)
    dx, dy = _d(L, 4), _d(L, 5)
    _ret_d(L, x + dx, y + dy, w - 2 * dx, h - 2 * dy)


@libc("NSOffsetRect")
def _offset(L):
    x, y, w, h = _rect(L)
    _ret_d(L, x + _d(L, 4), y + _d(L, 5), w, h)


@libc("NSIntegralRect", "NSIntegralRectWithOptions")
def _integral(L):
    x, y, w, h = _rect(L)
    if w <= 0 or h <= 0:
        return _ret_d(L, 0, 0, 0, 0)
    x0, y0, x1, y1 = math.floor(x), math.floor(y), math.ceil(x + w), math.ceil(y + h)
    _ret_d(L, x0, y0, x1 - x0, y1 - y0)


@libc("NSUnionRect")
def _union(L):
    a, b = _rect(L), _rect(L, 4)
    if _empty(a):
        return _ret_d(L, *b)
    if _empty(b):
        return _ret_d(L, *a)
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    _ret_d(L, x0, y0, x1 - x0, y1 - y0)


@libc("NSIntersectionRect")
def _intersection(L):
    a, b = _rect(L), _rect(L, 4)
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    if x1 <= x0 or y1 <= y0:
        return _ret_d(L, 0, 0, 0, 0)
    _ret_d(L, x0, y0, x1 - x0, y1 - y0)


@libc("NSIntersectsRect")
def _intersects(L):
    a, b = _rect(L), _rect(L, 4)
    ok = not _empty(a) and not _empty(b) and a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and \
        a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
    L.ret(1 if ok else 0)


@libc("NSContainsRect")
def _contains(L):
    a, b = _rect(L), _rect(L, 4)
    ok = not _empty(b) and a[0] <= b[0] and a[1] <= b[1] and b[0] + b[2] <= a[0] + a[2] and \
        b[1] + b[3] <= a[1] + a[3]
    L.ret(1 if ok else 0)


@libc("NSPointInRect")
def _point_in(L):
    px, py = _d(L, 0), _d(L, 1)
    x, y, w, h = _rect(L, 2)
    L.ret(1 if x <= px < x + w and y <= py < y + h else 0)


@libc("NSMouseInRect")
def _mouse_in(L):
    px, py = _d(L, 0), _d(L, 1)
    x, y, w, h = _rect(L, 2)
    flipped = L.arg(0) & 0xFF
    inside_y = (y < py <= y + h) if not flipped else (y <= py < y + h)
    L.ret(1 if x <= px < x + w and inside_y else 0)


@libc("NSIsEmptyRect")
def _is_empty(L):
    L.ret(1 if _empty(_rect(L)) else 0)


@libc("NSEqualRects")
def _equal_rects(L):
    L.ret(1 if _rect(L) == _rect(L, 4) else 0)


@libc("NSEqualPoints", "NSEqualSizes")
def _equal_pairs(L):
    L.ret(1 if (_d(L, 0), _d(L, 1)) == (_d(L, 2), _d(L, 3)) else 0)


@libc("NSDivideRect")
def _divide(L):
    # (inRect d0-d3, NSRect *slice, NSRect *remainder, amount d4, edge)
    import struct

    x, y, w, h = _rect(L)
    amount, edge = _d(L, 4), L.arg(2) & 0xFFFFFFFF
    if edge in (0, 2):                     # NSMinXEdge, NSMaxXEdge
        amount = min(amount, w)            # (a negative amount makes the remainder larger: programs count on it)
        if edge == 0:
            sl, rem = (x, y, amount, h), (x + amount, y, w - amount, h)
        else:
            sl, rem = (x + w - amount, y, amount, h), (x, y, w - amount, h)
    else:                                   # NSMinYEdge, NSMaxYEdge
        amount = min(amount, h)
        if edge == 1:
            sl, rem = (x, y, w, amount), (x, y + amount, w, h - amount)
        else:
            sl, rem = (x, y + h - amount, w, amount), (x, y, w, h - amount)
    for ptr, r in ((L.arg(0), sl), (L.arg(1), rem)):
        if ptr:
            L.m.write(ptr, struct.pack("<4d", *r))


@libc("NSStringFromRect")
def _str_rect(L):
    x, y, w, h = _rect(L)
    L.ret(new_string(_R(L), f"{{{{{_fmt(x)}, {_fmt(y)}}}, {{{_fmt(w)}, {_fmt(h)}}}}}"))


@libc("NSStringFromPoint", "NSStringFromSize")
def _str_pair(L):
    L.ret(new_string(_R(L), f"{{{_fmt(_d(L, 0))}, {_fmt(_d(L, 1))}}}"))


def _numbers(text: str):
    return [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", text)]


@libc("NSRectFromString")
def _rect_from(L):
    v = (_numbers(py_str(_R(L), L.arg(0))) if L.arg(0) else []) + [0.0] * 4
    _ret_d(L, *v[:4])


@libc("NSPointFromString", "NSSizeFromString")
def _pair_from(L):
    v = (_numbers(py_str(_R(L), L.arg(0))) if L.arg(0) else []) + [0.0] * 2
    _ret_d(L, *v[:2])


# ======================================================================= ranges

def _ret_range(L, loc: int, length: int) -> None:
    L.ret(loc & 0xFFFFFFFFFFFFFFFF)
    L.m.set_x(1, length & 0xFFFFFFFFFFFFFFFF)


@libc("NSUnionRange")
def _range_union(L):
    a0, a1, b0, b1 = L.arg(0), L.arg(0) + L.arg(1), L.arg(2), L.arg(2) + L.arg(3)
    lo, hi = min(a0, b0), max(a1, b1)
    _ret_range(L, lo, hi - lo)


@libc("NSIntersectionRange")
def _range_intersection(L):
    a0, a1, b0, b1 = L.arg(0), L.arg(0) + L.arg(1), L.arg(2), L.arg(2) + L.arg(3)
    lo, hi = max(a0, b0), min(a1, b1)
    _ret_range(L, lo if hi > lo else 0, max(0, hi - lo))


@libc("NSStringFromRange")
def _str_range(L):
    L.ret(new_string(_R(L), f"{{{L.arg(0)}, {L.arg(1)}}}"))


@libc("NSRangeFromString")
def _range_from(L):
    v = [int(x) for x in re.findall(r"\d+", py_str(_R(L), L.arg(0)) if L.arg(0) else "")] + [0, 0]
    _ret_range(L, v[0], v[1])


# ======================================================================= empty literals
# ___NSArray0__struct is the empty array itself (older SDKs: @[] is its address); ___NSArray0__ is a
# pointer variable holding it (newer SDKs load @[] through it). The same for dictionaries and sets.

def _empty_collection(R: Runtime, kind: str) -> int:
    key = "empty_" + kind
    if key not in R.data_cells:
        if kind == "array":
            obj = new_array(R, [])
        elif kind == "dictionary":
            obj = R.alloc(R.host("NSDictionary"))
            R.state[obj] = {}
        else:
            from .foundation import new_set

            obj = new_set(R, [])
        R.data_cells[key] = obj
    return R.data_cells[key]


def _cell_of(R: Runtime, obj: int) -> int:
    cell = R.m.alloc_data(8)
    R.m.put_u64(cell, obj)
    return cell


data_provider("___NSArray0__struct")(lambda R: _empty_collection(R, "array"))
data_provider("___NSDictionary0__struct")(lambda R: _empty_collection(R, "dictionary"))
data_provider("___NSSet0__struct", "___NSOrderedSet0__struct")(lambda R: _empty_collection(R, "set"))
data_provider("___NSArray0__")(lambda R: _cell_of(R, _empty_collection(R, "array")))
data_provider("___NSDictionary0__")(lambda R: _cell_of(R, _empty_collection(R, "dictionary")))
data_provider("___NSSet0__", "___NSOrderedSet0__")(lambda R: _cell_of(R, _empty_collection(R, "set")))


# zero geometry constants (extern const NSRect NSZeroRect...) and CoreGraphics' own

@data_provider("_NSZeroPoint", "_NSZeroSize", "_NSZeroRect", "_NSEdgeInsetsZero", "_NSDirectionalEdgeInsetsZero")
def _zero_geometry(R):
    return R.m.alloc_data(48)


# the frameworks' version numbers (doubles): those of macOS 15, which mactowin presents
@data_provider("_NSAppKitVersionNumber", "_NSFoundationVersionNumber", "_kCFCoreFoundationVersionNumber")
def _version_numbers(R):
    import struct

    cell = R.m.alloc_data(8)
    R.m.write(cell, struct.pack("<d", 2575.0))
    return cell


@data_provider("_NSViewNoIntrinsicMetric", "_NSViewNoInstrinsicMetric")
def _no_intrinsic_metric(R):
    import struct

    cell = R.m.alloc_data(8)
    R.m.write(cell, struct.pack("<d", -1.0))
    return cell


@data_provider("_CATransform3DIdentity")
def _transform3d_identity(R):
    import struct

    cell = R.m.alloc_data(128)
    R.m.write(cell, struct.pack("<16d", 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))
    return cell


# NSFontWeight values (CGFloat constants)
_FONT_WEIGHTS = {"UltraLight": -0.8, "Thin": -0.6, "Light": -0.4, "Regular": 0.0, "Medium": 0.23,
                 "Semibold": 0.3, "Bold": 0.4, "Heavy": 0.56, "Black": 0.62}
for _w, _v in _FONT_WEIGHTS.items():
    def _font_weight(R, v=_v):
        import struct

        cell = R.m.alloc_data(8)
        R.m.write(cell, struct.pack("<d", v))
        return cell
    data_provider(f"_NSFontWeight{_w}")(_font_weight)
for _w, _v in (("Condensed", -0.2), ("Standard", 0.0), ("Expanded", 0.2), ("Compressed", -0.4)):
    def _font_width(R, v=_v):
        import struct

        cell = R.m.alloc_data(8)
        R.m.write(cell, struct.pack("<d", v))
        return cell
    data_provider(f"_NSFontWidth{_w}")(_font_width)


# ---------------------------------------------------------------- memory pages (NSZone.h)

PAGE_SIZE = 16384


@libc("NSPageSize")
def _ns_page_size(L):
    L.ret(PAGE_SIZE)


@libc("NSLogPageSize")
def _ns_log_page_size(L):
    L.ret(14)


@libc("NSRoundUpToMultipleOfPageSize")
def _ns_round_up_page(L):
    L.ret((L.arg(0) + PAGE_SIZE - 1) & ~(PAGE_SIZE - 1))


@libc("NSRoundDownToMultipleOfPageSize")
def _ns_round_down_page(L):
    L.ret(L.arg(0) & ~(PAGE_SIZE - 1))


@libc("NSCopyMemoryPages")
def _ns_copy_memory_pages(L):
    n = L.arg(2)
    if n:
        L.m.write(L.arg(1), L.m.read(L.arg(0), n))
    L.ret(0)


@libc("NSRealMemoryAvailable")
def _ns_real_memory(L):
    L.ret(8 << 30)

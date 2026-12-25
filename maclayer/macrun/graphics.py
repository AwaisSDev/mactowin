"""The geometry and state behind all drawing: affine transforms, paths, graphics states and contexts.

NSBezierPath, CGPath and a CGContext's current path are all a PathData, and AppKit and Quartz draw through the same
ContextData, so a colour, clip or transform set through one holds for the other. Nothing here knows about views or
the emulator.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from typing import Callable, List, Optional, Sequence, Tuple

Point = Tuple[float, float]
Rect = Tuple[float, float, float, float]
Matrix = Tuple[float, float, float, float, float, float]   # a, b, c, d, tx, ty
Contour = Tuple[List[Point], bool]                         # points, closed
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
KAPPA = 4 / 3 * (math.sqrt(2) - 1)                         # control points of a quarter circle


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


def scale_of(m: Matrix) -> float:
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0


def matrix_of(fn: Callable[[float, float], Point]) -> Matrix:
    """The matrix of an affine function."""
    x0, y0 = fn(0.0, 0.0)
    x1, y1 = fn(1.0, 0.0)
    x2, y2 = fn(0.0, 1.0)
    return x1 - x0, y1 - y0, x2 - x0, y2 - y0, x0, y0


def rect_points(x, y, w, h) -> List[Point]:
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def bounds_of(pts: Sequence[Point]) -> Optional[Rect]:
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)


def transformed_rect(m: Matrix, r: Rect) -> Rect:
    """The bounding box of a rect after a transform."""
    return bounds_of([apply(m, *p) for p in rect_points(*r)])


def intersection(a: Rect, b: Rect) -> Rect:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0)


# ======================================================================= paths

def _steps(pts: Sequence[Point]) -> int:
    """How many straight pieces make a curve look round."""
    length = sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
    return max(4, min(64, int(math.sqrt(length) * 1.5) + 2))


def cubic(p0, p1, p2, p3, n: Optional[int] = None) -> List[Point]:
    n = n or _steps((p0, p1, p2, p3))
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def arc_curves(cx, cy, rx, ry, start: float, sweep: float) -> Tuple[Point, List[Tuple[Point, Point, Point]]]:
    """An arc as cubic curves of at most 90 degrees: (first point, [(control, control, end)])."""
    n = max(1, int(math.ceil(abs(sweep) / (math.pi / 2) - 1e-9)))
    step = sweep / n
    k = 4 / 3 * math.tan(step / 4)
    curves, a = [], start
    for _ in range(n):
        b = a + step
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        curves.append(((cx + rx * (ca - k * sa), cy + ry * (sa + k * ca)),
                       (cx + rx * (cb + k * sb), cy + ry * (sb - k * cb)), (cx + rx * cb, cy + ry * sb)))
        a = b
    return (cx + rx * math.cos(start), cy + ry * math.sin(start)), curves


def arc_sweep(start: float, end: float, clockwise: bool) -> float:
    """Quartz: with y up, a clockwise arc runs with decreasing angles; a full circle stays one."""
    sweep = end - start
    if clockwise:
        if sweep > 0:
            sweep = sweep % (2 * math.pi) - 2 * math.pi
        return max(sweep, -2 * math.pi)
    if sweep < 0:
        sweep = sweep % (2 * math.pi)
    return min(sweep, 2 * math.pi)


class PathData:
    """Path elements: ("M", p) ("L", p) ("Q", c, p) ("C", c1, c2, p) ("Z",)."""
    __slots__ = ("elements", "start")

    def __init__(self, elements=None):
        self.elements: List[tuple] = list(elements or [])
        self.start: Point = next((e[1] for e in reversed(self.elements) if e[0] == "M"), (0.0, 0.0))

    # ---------------------------------------------------------------- building
    def move(self, p: Point) -> None:
        if self.elements and self.elements[-1][0] == "M":
            self.elements.pop()                       # a move right after a move replaces it
        self.elements.append(("M", p))
        self.start = p

    def _open(self, p: Point) -> None:
        """An element that draws needs a current point."""
        if not self.elements:
            self.move(p)
        elif self.elements[-1][0] == "Z":
            self.move(self.start)

    def line(self, p: Point) -> None:
        self._open(p)
        self.elements.append(("L", p))

    def quad(self, c: Point, p: Point) -> None:
        self._open(c)
        self.elements.append(("Q", c, p))

    def curve(self, c1: Point, c2: Point, p: Point) -> None:
        self._open(c1)
        self.elements.append(("C", c1, c2, p))

    def close(self) -> None:
        if self.elements and self.elements[-1][0] != "Z":
            self.elements.append(("Z",))

    def rect(self, x, y, w, h) -> None:
        self.polygon(rect_points(x, y, w, h))

    def polygon(self, pts: Sequence[Point], closed: bool = True) -> None:
        for i, p in enumerate(pts):
            (self.line if i else self.move)(p)
        if closed and pts:
            self.close()

    def ellipse(self, x, y, w, h) -> None:
        first, curves = arc_curves(x + w / 2, y + h / 2, w / 2, h / 2, 0.0, 2 * math.pi)
        self.move(first)
        for c in curves:
            self.curve(*c)
        self.close()

    def rounded(self, x, y, w, h, rx, ry) -> None:
        rx, ry = min(abs(rx), abs(w) / 2), min(abs(ry), abs(h) / 2)
        if rx <= 0 or ry <= 0:
            return self.rect(x, y, w, h)
        self.move((x + rx, y))
        for cx, cy, a in ((x + w - rx, y + ry, -math.pi / 2), (x + w - rx, y + h - ry, 0.0),
                          (x + rx, y + h - ry, math.pi / 2), (x + rx, y + ry, math.pi)):
            first, curves = arc_curves(cx, cy, rx, ry, a, math.pi / 2)
            self.line(first)
            self.curve(*curves[0])
        self.close()

    def arc(self, cx, cy, r, start: float, end: float, clockwise: bool, m: Matrix = IDENTITY) -> None:
        """From the current point (if any) a line to the arc's beginning, then the arc."""
        first, curves = arc_curves(cx, cy, r, r, start, arc_sweep(start, end, clockwise))
        (self.line if self.elements else self.move)(apply(m, *first))
        for c in curves:
            self.curve(*(apply(m, *p) for p in c))

    def arc_to(self, p1: Point, p2: Point, r: float) -> None:
        """The arc of radius r tangent to current-p1 and p1-p2 (PostScript's arct)."""
        p0 = self.last()
        v1, v2 = (p0[0] - p1[0], p0[1] - p1[1]), (p2[0] - p1[0], p2[1] - p1[1])
        l1, l2 = math.hypot(*v1), math.hypot(*v2)
        if l1 < 1e-9 or l2 < 1e-9 or r <= 0:
            return self.line(p1)
        u1, u2 = (v1[0] / l1, v1[1] / l1), (v2[0] / l2, v2[1] / l2)
        theta = math.acos(max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1])))
        if theta < 1e-6 or abs(theta - math.pi) < 1e-6:
            return self.line(p1)
        d = r / math.tan(theta / 2)
        bis = (u1[0] + u2[0], u1[1] + u2[1])
        far = r / math.sin(theta / 2) / math.hypot(*bis)
        cx, cy = p1[0] + bis[0] * far, p1[1] + bis[1] * far
        a1 = math.atan2(p1[1] + u1[1] * d - cy, p1[0] + u1[0] * d - cx)
        a2 = math.atan2(p1[1] + u2[1] * d - cy, p1[0] + u2[0] * d - cx)
        sweep = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi
        first, curves = arc_curves(cx, cy, r, r, a1, sweep)
        self.line(first)
        for c in curves:
            self.curve(*c)

    def add(self, other: "PathData", m: Matrix = IDENTITY) -> None:
        for e in list(other.elements):
            self.elements.append((e[0],) + tuple(apply(m, *p) for p in e[1:]))
            if e[0] == "M":
                self.start = self.elements[-1][1]

    # ---------------------------------------------------------------- asking
    def copy(self) -> "PathData":
        return PathData(self.elements)

    def transformed(self, m: Matrix) -> "PathData":
        out = PathData()
        out.add(self, m)
        return out

    def empty(self) -> bool:
        return not self.elements

    def last(self) -> Point:
        if not self.elements:
            return 0.0, 0.0
        e = self.elements[-1]
        return self.start if e[0] == "Z" else e[-1]

    def control_bounds(self) -> Optional[Rect]:
        return bounds_of([p for e in self.elements for p in e[1:]])

    def bounds(self) -> Optional[Rect]:
        """What the path itself covers, not its control points."""
        if not any(e[0] in "QC" for e in self.elements):
            return self.control_bounds()
        return bounds_of([p for pts, _c in self.contours(fine=True) for p in pts])

    def contours(self, m: Matrix = IDENTITY, fine: bool = False) -> List[Contour]:
        """The path as straight lines, after a transform."""
        out: List[Contour] = []
        cur: List[Point] = []
        n = 64 if fine else None
        for e in self.elements:
            op, pts = e[0], [apply(m, *p) for p in e[1:]]
            if op == "Z":
                if cur:
                    out.append((cur, True))
                cur = []
                continue
            if op == "M":
                if len(cur) > 1:
                    out.append((cur, False))
                cur = [pts[0]]
            elif op == "L":
                cur.append(pts[0])
            elif op == "Q":
                a, c, b = cur[-1], pts[0], pts[1]
                cur += cubic(a, (a[0] + 2 / 3 * (c[0] - a[0]), a[1] + 2 / 3 * (c[1] - a[1])),
                             (b[0] + 2 / 3 * (c[0] - b[0]), b[1] + 2 / 3 * (c[1] - b[1])), b, n)
            else:
                cur += cubic(cur[-1], *pts, n)
        if len(cur) > 1:
            out.append((cur, False))
        return out

    def as_rect(self, m: Matrix = IDENTITY) -> Optional[Rect]:
        """The rect this path is, if it is one with sides along the axes (after the transform)."""
        ops = "".join(e[0] for e in self.elements)
        if ops not in ("MLLLZ", "MLLLLZ", "MLLLL"):
            return None
        p = [apply(m, *e[1]) for e in self.elements if len(e) > 1]
        if len(p) == 5:
            if math.dist(p[0], p[4]) > 1e-6:
                return None
            p.pop()

        def same(a, b):
            return abs(a - b) < 1e-6
        if same(p[0][1], p[1][1]) and same(p[1][0], p[2][0]) and same(p[2][1], p[3][1]) and same(p[3][0], p[0][0]) or \
                same(p[0][0], p[1][0]) and same(p[1][1], p[2][1]) and same(p[2][0], p[3][0]) and same(p[3][1], p[0][1]):
            return bounds_of(p)
        return None

    def contains(self, x: float, y: float, even_odd: bool = False) -> bool:
        winding = crossings = 0
        for pts, _c in self.contours():
            for i in range(len(pts)):
                (x1, y1), (x2, y2) = pts[i - 1], pts[i]
                if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                    crossings += 1
                    winding += 1 if y2 > y1 else -1
        return bool(crossings & 1) if even_odd else winding != 0

    def reversed(self) -> "PathData":
        """The same path drawn the other way round, its parts in reverse order."""
        parts: List[List[tuple]] = []
        for e in self.elements:
            if e[0] == "M" or not parts:
                parts.append([])
            parts[-1].append(e)
        out = PathData()
        for part in reversed(parts):
            closed = part[-1][0] == "Z"
            part = [e for e in part if e[0] != "Z"]
            if not part:
                continue
            out.move(part[-1][-1])
            for before, e in zip(reversed(part[:-1]), reversed(part[1:])):
                end = before[-1]
                if e[0] == "L":
                    out.line(end)
                elif e[0] == "Q":
                    out.quad(e[1], end)
                else:
                    out.curve(e[2], e[1], end)
            if closed:
                out.close()
        return out


def dashed(contours: Sequence[Contour], lengths: Sequence[float], phase: float) -> List[Contour]:
    """The pieces of lines a dash pattern leaves."""
    lengths = [max(0.0, v) for v in lengths]
    if len(lengths) % 2:
        lengths = lengths * 2
    total = sum(lengths)
    if total <= 0.01:
        return list(contours)
    out: List[Contour] = []
    for pts, closed in contours:
        pts = list(pts) + ([pts[0]] if closed else [])
        at, k = phase % total, 0
        while at >= lengths[k]:
            at -= lengths[k]
            k = (k + 1) % len(lengths)
        left = lengths[k] - at
        cur = [pts[0]] if k % 2 == 0 else []
        for a, b in zip(pts, pts[1:]):
            length = math.dist(a, b)
            done = 0.0
            while length - done > left:
                done += left
                p = (a[0] + (b[0] - a[0]) * done / length, a[1] + (b[1] - a[1]) * done / length)
                if k % 2 == 0:
                    out.append((cur + [p], False))
                    cur = []
                else:
                    cur = [p]
                k = (k + 1) % len(lengths)
                left = lengths[k]
                if len(out) > 20000:
                    return out
            left -= length - done
            if k % 2 == 0:
                cur.append(b)
        if len(cur) > 1:
            out.append((cur, False))
    return out


def outline(contours: Sequence[Contour], width: float, cap: int = 0, join: int = 0, miter: float = 10.0) -> List[List[Point]]:
    """The polygons whose union is a stroked line: a box for each piece, and its joins and caps. All go the same way
    round, so that the nonzero rule fills their union."""
    half = width / 2
    out: List[List[Point]] = []

    def disc(p):
        n = max(8, min(48, int(half * 3)))
        out.append([(p[0] + half * math.cos(2 * math.pi * i / n), p[1] + half * math.sin(2 * math.pi * i / n))
                    for i in range(n)])
    for pts, closed in contours:
        line = [pts[0]]
        for p in pts[1:]:
            if math.dist(p, line[-1]) > 1e-6:
                line.append(p)
        if closed and len(line) > 1 and math.dist(line[0], line[-1]) < 1e-6:
            line.pop()
        if len(line) < 2:
            if cap == ROUND:
                disc(line[0])
            elif cap == SQUARE:
                x, y = line[0]
                out.append(rect_points(x - half, y - half, width, width))
            continue
        ends = line + [line[0]] if closed else line
        dirs = []
        for a, b in zip(ends, ends[1:]):
            length = math.dist(a, b)
            dirs.append(((b[0] - a[0]) / length, (b[1] - a[1]) / length))
        for i, (a, b) in enumerate(zip(ends, ends[1:])):
            ux, uy = dirs[i]
            nx, ny = -uy * half, ux * half
            if cap == SQUARE and not closed:
                if i == 0:
                    a = (a[0] - ux * half, a[1] - uy * half)
                if i == len(dirs) - 1:
                    b = (b[0] + ux * half, b[1] + uy * half)
            out.append([(a[0] + nx, a[1] + ny), (b[0] + nx, b[1] + ny), (b[0] - nx, b[1] - ny), (a[0] - nx, a[1] - ny)])
        if cap == ROUND and not closed:
            disc(line[0])
            disc(line[-1])
        if width < 1.5 and join != ROUND:
            corners = []                                    # too thin for its corners to show
        else:
            corners = [(ends[i + 1], dirs[i], dirs[(i + 1) % len(dirs)])
                       for i in range(len(dirs) if closed else len(dirs) - 1)]
        for p, (ux, uy), (vx, vy) in corners:
            turn = ux * vy - uy * vx
            cos = ux * vx + uy * vy
            if abs(turn) < 1e-6 and cos > 0:
                continue
            if join == ROUND:
                disc(p)
                continue
            side = -1.0 if turn > 0 else 1.0                # the outer side of the corner
            a = (p[0] - uy * half * side, p[1] + ux * half * side)
            b = (p[0] - vy * half * side, p[1] + vx * half * side)
            part = [p, a, b]
            if join == MITER and 1 + cos > 1e-6 and math.sqrt(2 / (1 + cos)) <= miter:
                k = half * math.tan(math.acos(max(-1.0, min(1.0, cos))) / 2)
                part = [p, a, (a[0] + ux * k, a[1] + uy * k), b]
            out.append(part)
    return [c if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(c, c[1:] + c[:1])) > 0 else c[::-1] for c in out]


# ======================================================================= graphics state

BUTT, ROUND, SQUARE = 0, 1, 2                              # line caps
MITER, BEVEL = 0, 2                                        # line joins (ROUND is 1 there too)


class GState:
    def __init__(self):
        self.ctm: Matrix = IDENTITY
        self.fill = (0.0, 0.0, 0.0, 1.0)
        self.stroke = (0.0, 0.0, 0.0, 1.0)
        self.line_width = 1.0
        self.cap, self.join, self.miter = BUTT, MITER, 10.0
        self.dash: Tuple[float, Tuple[float, ...]] = (0.0, ())
        self.alpha = 1.0
        self.text_matrix: Matrix = IDENTITY                # its translation is the text position
        self.font = (12.0, False)
        self.clip: Optional[Rect] = None                   # bounding box of the clip, before the device's transform
        self.clips = 0                                     # painter.save() calls made in this state
        self.mask: Optional[tuple] = None                  # CGContextClipToMask: (rect, width, height, alpha bytes)
        self.shadow: Optional[tuple] = None                # (dx, dy, blur, rgba)
        self.fill_space = self.stroke_space = 3            # components of the current colour spaces
        self.anti_alias = True
        self.blend = 0                                     # CGBlendMode (gui/mixing.py)

    @property
    def text_pos(self) -> Point:
        return self.text_matrix[4:]

    @text_pos.setter
    def text_pos(self, p: Point) -> None:
        self.text_matrix = self.text_matrix[:4] + (float(p[0]), float(p[1]))

    def copy(self) -> "GState":
        g = GState()
        g.__dict__.update(self.__dict__)
        g.clips = 0
        return g


def _mirrored(rgba: bytes, w: int, h: int) -> bytes:
    from PIL import Image

    return Image.frombytes("RGBA", (w, h), bytes(rgba)).transpose(Image.FLIP_LEFT_RIGHT).tobytes()


def _warped(rgba: bytes, w: int, h: int, axes, box: Rect) -> Tuple[int, int, bytes]:
    """A picture turned or slanted, as the pixels of its bounding box."""
    from PIL import Image

    x0, y0, ax, ay, bx, by = axes
    n, k = max(1, int(round(box[2]))), max(1, int(round(box[3])))
    a, b, c, d, tx, ty = invert((ax / w, ay / w, bx / h, by / h, x0 - box[0], y0 - box[1]))
    img = Image.frombytes("RGBA", (w, h), bytes(rgba))
    padded = Image.new("RGBA", (w + 2, h + 2), (0, 0, 0, 0))    # clear all round, for smooth edges
    padded.paste(img, (1, 1))
    out = padded.transform((n, k), Image.AFFINE, (a, c, tx + 1, b, d, ty + 1), Image.BILINEAR)
    return n, k, out.tobytes()


class ScaledPainter:
    """Draws text laid out at its own size into a context that enlarges or shrinks it."""

    def __init__(self, painter, scale: float, x: float, y: float):
        self.p, self.k, self.x, self.y = painter, scale, x, y

    def _rect(self, r: Rect) -> Rect:
        return self.x + r[0] * self.k, self.y + r[1] * self.k, r[2] * self.k, r[3] * self.k

    def fill_rect(self, r, color):
        self.p.fill_rect(self._rect(r), color)

    def image(self, r, w, h, rgba, alpha=1.0):
        self.p.image(self._rect(r), w, h, rgba, alpha)

    def text(self, x, y, s, size, bold, color):
        self.p.text(self.x + x * self.k, self.y + y * self.k, s, size * self.k, bold, color)

    def text_on(self, x, baseline, s, size, bold, color):
        self.p.text_on(self.x + x * self.k, self.y + baseline * self.k, s, size * self.k, bold, color)


class ContextData:
    """A drawing destination: a view being drawn, a bitmap, or nothing (painter None)."""

    def __init__(self, painter=None, device: Optional[Callable[[float, float], Point]] = None, bounds: Optional[Rect] = None):
        self._painter = painter
        self._mixing = None                                # the painter in front of it for a blend mode
        self.mixes = False                                 # it was asked to mix with what is there, and its painter cannot
        self.layers: List[Optional[tuple]] = []            # transparency layers begun
        self.device = device or (lambda x, y: (x, y))      # what the CTM gives -> the painter's points
        self.gs = GState()
        self.gs.clip = bounds
        self.stack: List[GState] = []
        self.path = PathData()                             # points as the CTM of their time put them
        self.bitmap = None                                 # coregraphics_image.Bitmap, for a bitmap context

    @property
    def painter(self):
        blend = self.gs.blend
        if not blend or self._painter is None:
            return self._painter
        from .gui.mixing import Mixing, Nothing

        now = self._mixing
        if now is None or now.p is not self._painter:
            if getattr(self._painter, "can_mix", None) is None:                    # (paper)
                return self._painter
            now = self._mixing = Mixing(self._painter, blend) if self._painter.can_mix else Nothing(self._painter)
        now.mode = blend
        self.mixes = self.mixes or isinstance(now, Nothing)
        return now

    @painter.setter
    def painter(self, painter) -> None:
        self._painter = painter

    @contextmanager
    def blending(self, mode: int):
        """While one thing is painted with this blend mode."""
        before, self.gs.blend = self.gs.blend, mode
        try:
            yield
        finally:
            self.gs.blend = before

    def begin_layer(self) -> None:
        """What is drawn from here on is kept aside, until end_layer() puts all of it down as one: with the alpha, the shadow and
        the blend mode of now."""
        from .gui.mixing import beside

        self.save()
        p = self._painter
        box = None
        if p is not None and getattr(p, "can_mix", None) is not None and self.gs.clip is not None:
            x, y, w, h = transformed_rect(matrix_of(self.device), self.gs.clip)
            x0, y0 = math.floor(p.ox + x), math.floor(p.oy + y)
            box = (x0, y0, math.ceil(p.ox + x + w) - x0, math.ceil(p.oy + y + h) - y0)
        if box is None or not (0 < box[2] <= 8000 and 0 < box[3] <= 8000):
            self.layers.append(None)
            return
        self.layers.append((p, box, len(self.stack)))
        self._painter = beside(p, box)
        self.gs.alpha, self.gs.shadow, self.gs.blend = 1.0, None, 0

    def end_layer(self) -> None:
        if not self.layers:
            return
        begun = self.layers.pop()
        if begun is None:
            return self.restore()
        p, box, depth = begun
        while len(self.stack) > depth:
            self.restore()
        layer = self._painter
        self._drop_clips()
        self._painter, self.gs = p, self.stack.pop()
        img, (x, y, w, h) = layer.img, box
        if self.gs.shadow is not None:
            from .gui.mixing import shaded

            dx, dy, blur, color = self.gs.shadow
            (ax, ay), (zx, zy) = self.device(dx, dy), self.device(0.0, 0.0)
            img = shaded(img, (ax - zx, ay - zy), blur, color)
        self.painter.image((float(x - p.ox), float(y - p.oy), float(w), float(h)), w, h, img.tobytes(), self.gs.alpha)
        if hasattr(p, "found"):
            p.found.extend([text, tx + x, ty + y, tw, th] for text, tx, ty, tw, th in getattr(layer, "found", ()))

    # ---------------------------------------------------------------- state
    def save(self) -> None:
        self.stack.append(self.gs)
        self.gs = self.gs.copy()

    def restore(self) -> None:
        if not self.stack:
            return
        self._drop_clips()
        self.gs = self.stack.pop()

    def _drop_clips(self) -> None:
        for _ in range(self.gs.clips):
            self.painter.restore()
        self.gs.clips = 0

    def finish(self) -> None:
        """Drawing is over: leave the painter as it was."""
        while self.layers:
            self.end_layer()
        while self.stack:
            self.restore()
        if self.painter is not None:
            self._drop_clips()
        self.painter = None

    def color(self, rgba) -> tuple:
        r, g, b, a = (list(rgba) + [1.0] * 4)[:4]
        return r, g, b, a * self.gs.alpha

    def to_device(self, x: float, y: float) -> Point:
        return self.device(*apply(self.gs.ctm, x, y))

    def full(self) -> Matrix:
        """From user space all the way to the painter."""
        return concat(self.gs.ctm, matrix_of(self.device))

    # ---------------------------------------------------------------- drawing paths already transformed by the CTM
    def fill_path(self, path: PathData, even_odd: bool = False, rgba=None) -> None:
        p = self.painter
        if p is None:
            return
        color, m = self.color(rgba or self.gs.fill), matrix_of(self.device)
        r = path.as_rect(m)
        if self.gs.shadow is not None and color[3] > 0:
            self._shadow([pts for pts, _c in path.contours(m) if len(pts) > 2], even_odd, color[3])
        if self.gs.mask is not None:
            self._fill_mask(color)
        elif r is not None:
            if r[2] > 0 and r[3] > 0:
                p.fill_rect(r, color)
        else:
            contours = [pts for pts, _c in path.contours(m, getattr(p, "fine", False)) if len(pts) > 2]
            if contours:
                p.fill_path(contours, color, even_odd)

    def _fill_mask(self, color) -> None:
        """Painting through an image mask: the mask in this colour."""
        rect, w, h, alpha = self.gs.mask
        r, g, b, a = (int(max(0.0, min(1.0, v)) * 255 + 0.5) for v in color)
        rgba = bytearray(bytes((r, g, b, 0)) * (w * h))
        rgba[3::4] = alpha if a == 255 else bytes(v * a // 255 for v in alpha)
        self.painter.image(transformed_rect(matrix_of(self.device), rect), w, h, bytes(rgba), 1.0)

    def _shadow(self, contours: List[List[Point]], even_odd: bool, opacity: float) -> None:
        """The blurred shadow of a filled shape. (Shadows of thin lines, text and images are left out.)"""
        box = bounds_of([p for c in contours for p in c])
        if box is None or box[2] * box[3] > 4e6 or not hasattr(self.painter, "shadow"):
            return
        dx, dy, blur, (r, g, b, a) = self.gs.shadow
        x, y = self.device(dx, dy)
        zx, zy = self.device(0.0, 0.0)                      # an offset is in base space, whatever the CTM
        self.painter.shadow(contours, even_odd, (x - zx, y - zy), blur, (r, g, b, a * opacity))

    # ---------------------------------------------------------------- images
    def image(self, rect: Rect, w: int, h: int, rgba: bytes, alpha: float = 1.0, upside_down: bool = False) -> None:
        """Pixels (straight alpha, top row first) into a rect of user space, their top at its larger y.
        upside_down: at its smaller y."""
        p = self.painter
        if p is None or not w or not h:
            return
        x, y, rw, rh = rect
        if upside_down:
            y, rh = y + rh, -rh
        m = self.full()
        # the picture's own axes in the painter: across along the top, and down
        (x0, y0), (x1, y1), (x2, y2) = apply(m, x, y + rh), apply(m, x + rw, y + rh), apply(m, x, y)
        ax, ay, bx, by = x1 - x0, y1 - y0, x2 - x0, y2 - y0
        alpha *= self.gs.alpha
        if abs(ay) < 1e-6 and abs(bx) < 1e-6:
            if by < 0:                                      # its last row on top
                rgba = b"".join(rgba[r * w * 4:(r + 1) * w * 4] for r in range(h - 1, -1, -1))
            if ax < 0:
                rgba = _mirrored(rgba, w, h)
            p.image((min(x0, x1), min(y0, y2), abs(ax), abs(by)), w, h, rgba, alpha)
            return
        box = bounds_of([(x0, y0), (x1, y1), (x2, y2), (x1 + bx, y1 + by)])
        if box[2] >= 1 and box[3] >= 1:
            p.image(box, *_warped(rgba, w, h, (x0, y0, ax, ay, bx, by), box), alpha)

    def stroke_path(self, path: PathData, rgba=None, width: Optional[float] = None) -> None:
        p, gs = self.painter, self.gs
        if p is None:
            return
        color, m = self.color(rgba or gs.stroke), matrix_of(self.device)
        scale = scale_of(gs.ctm) * scale_of(m)
        w = max((gs.line_width if width is None else width) * scale, 0.5)
        r = path.as_rect(m) if not gs.dash[1] and gs.join == MITER else None
        if r is not None and r[2] > w and r[3] > w:
            x, y, rw, rh = r[0] - w / 2, r[1] - w / 2, r[2] + w, r[3] + w
            for bar in ((x, y, rw, w), (x, y + rh - w, rw, w), (x, y + w, w, rh - 2 * w), (x + rw - w, y + w, w, rh - 2 * w)):
                p.fill_rect(bar, color)
        else:
            contours = path.contours(m, getattr(p, "fine", False))
            if gs.dash[1]:
                contours = dashed(contours, [v * scale for v in gs.dash[1]], gs.dash[0] * scale)
            if contours:
                p.stroke_path(contours, color, w, gs.cap, gs.join, gs.miter)

    def clip_path(self, path: PathData, even_odd: bool = False) -> None:
        gs, box = self.gs, path.bounds() or (0.0, 0.0, 0.0, 0.0)
        gs.clip = intersection(gs.clip, box) if gs.clip is not None else box
        if self.painter is None:
            return
        self.painter.save()
        gs.clips += 1
        m = matrix_of(self.device)
        r = path.as_rect(m)
        if r is not None or path.empty():
            self.painter.clip_rect(r or (0.0, 0.0, 0.0, 0.0))
        else:
            self.painter.clip_path([pts for pts, _c in path.contours(m) if len(pts) > 2], even_odd)

    def user_clip(self) -> Rect:
        """The clip's bounding box in user space."""
        if self.gs.clip is None:
            return -1e6, -1e6, 2e6, 2e6
        return transformed_rect(invert(self.gs.ctm), self.gs.clip)

    # ---------------------------------------------------------------- shapes in user space
    def user_rect(self, x, y, w, h) -> PathData:
        path = PathData()
        path.polygon([apply(self.gs.ctm, *p) for p in rect_points(x, y, w, h)])
        return path

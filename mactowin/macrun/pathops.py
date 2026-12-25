"""Shapes put together: what two paths have in common, all of both, one without the other. Curves become short lines first.

Every line is cut where another crosses it. A piece belongs to the outline of the result when the result lies on just one side of it;
the pieces kept, each with the inside on its left, join up to the new outline."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Callable, Dict, List, Sequence, Tuple

from .coregraphics import _R, _pathdata, new_path
from .graphics import PathData
from .libsystem import libc

GRID = 4096.0                                              # points are whole numbers of these
Whole = Tuple[int, int]
Edge = Tuple[Whole, Whole]


def _edges(contours, closed: bool = True) -> List[Edge]:
    out = []
    for pts, shut in contours:
        whole = [(round(x * GRID), round(y * GRID)) for x, y in pts]
        ends = whole[1:] + (whole[:1] if closed or shut else [])
        out += [(a, b) for a, b in zip(whole, ends) if a != b]
    return out


def _cut(edges: Sequence[Edge], others: Sequence[Edge]) -> List[Edge]:
    """The edges in pieces, cut wherever one of the others meets them."""
    boxed = sorted((min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]), a, b) for a, b in others)
    lefts = [o[0] for o in boxed]
    from bisect import bisect_right

    out: List[Edge] = []
    for a, b in edges:
        x0, x1, y0, y1 = min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])
        dx, dy = b[0] - a[0], b[1] - a[1]
        size = dx * dx + dy * dy
        at = {0.0: a, 1.0: b}
        for _l, right, low, high, c, d in boxed[:bisect_right(lefts, x1)]:
            if right < x0 or low > y1 or high < y0:
                continue
            ex, ey = d[0] - c[0], d[1] - c[1]
            across = dx * ey - dy * ex
            for p in (c, d):                               # a corner that lies on this one
                off = dx * (p[1] - a[1]) - dy * (p[0] - a[0])
                if off * off <= size:                      # (no further away than one step of the grid)
                    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / size
                    if 0 < t < 1:
                        at[t] = p
            if across:
                t = ((c[0] - a[0]) * ey - (c[1] - a[1]) * ex) / across
                u = ((c[0] - a[0]) * dy - (c[1] - a[1]) * dx) / across
                if 0 < t < 1 and 0 <= u <= 1:
                    at[t] = (round(a[0] + t * dx), round(a[1] + t * dy))
        points = [at[t] for t in sorted(at)]
        out += [(p, q) for p, q in zip(points, points[1:]) if p != q]
    return out


class _Shape:
    """Whether points lie inside, asked for many."""

    def __init__(self, edges: Sequence[Edge], even_odd: bool):
        self.even_odd = even_odd
        self.rows: Dict[int, List[Edge]] = defaultdict(list)
        ys = [p[1] for e in edges for p in e]
        self.low, high = (min(ys), max(ys)) if ys else (0, 0)
        self.step = max(1, (high - self.low) // 64 + 1)
        for a, b in edges:
            for row in range((min(a[1], b[1]) - self.low) // self.step, (max(a[1], b[1]) - self.low) // self.step + 1):
                self.rows[row].append((a, b))

    def holds(self, x: float, y: float) -> bool:
        turns = 0
        for (ax, ay), (bx, by) in self.rows.get(int((y - self.low) // self.step), ()):
            if (ay <= y) != (by <= y) and ax + (y - ay) * (bx - ax) / (by - ay) > x:
                turns += 1 if by > ay else -1
        return bool(turns & 1 if self.even_odd else turns)


def _sides(edge: Edge) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """Points just left and just right of the middle of an edge (left as with y up)."""
    (ax, ay), (bx, by) = edge
    dx, dy = bx - ax, by - ay
    k = 0.05 / math.hypot(dx, dy)
    mx, my = (ax + bx) / 2, (ay + by) / 2
    return (mx - dy * k, my + dx * k), (mx + dy * k, my - dx * k)


def combined(a, b, keep: Callable[[bool, bool], bool], even_odd: bool = False) -> List[List[Tuple[float, float]]]:
    """Outlines of the points for which keep(in a, in b) holds; a and b are contours."""
    ea, eb = _edges(a), _edges(b)
    every = ea + eb
    ea, eb = _cut(ea, every), _cut(eb, every)
    one, two = _Shape(ea, even_odd), _Shape(eb, even_odd)
    onward: Dict[Whole, List[Whole]] = defaultdict(list)
    for p, q in {(min(e), max(e)) for e in ea + eb}:
        left, right = (keep(one.holds(*at), two.holds(*at)) for at in _sides((p, q)))
        if left != right:
            onward[p if left else q].append(q if left else p)
    out = []
    while onward:
        start = now = min(onward)
        came = (0, -1)
        loop = []
        while True:
            ways = onward.get(now)
            if not ways:
                break
            if len(ways) > 1:                              # where outlines touch: stay with this one, the sharpest turn to the left
                back = math.atan2(-came[1], -came[0])
                ways.sort(key=lambda q: (back - math.atan2(q[1] - now[1], q[0] - now[0])) % math.tau or math.tau)
            to = ways.pop(0)
            if not ways:
                del onward[now]
            loop.append(now)
            came, now = (to[0] - now[0], to[1] - now[1]), to
            if now == start:
                break
        loop = _straight(loop)
        if len(loop) > 2:
            out.append([(x / GRID, y / GRID) for x, y in loop])
    return out


def _straight(loop: List[Whole]) -> List[Whole]:
    """Without the points in the middle of straight lines."""
    n = len(loop)
    return [p for i, p in enumerate(loop) if (p[0] - loop[i - 1][0]) * (loop[(i + 1) % n][1] - p[1]) !=
            (p[1] - loop[i - 1][1]) * (loop[(i + 1) % n][0] - p[0])]


def of_line(line, shape, inside: bool, even_odd: bool = False) -> List[List[Tuple[float, float]]]:
    """The pieces of lines that lie in a shape, or outside it."""
    around = _edges(shape)
    holds = _Shape(around, even_odd).holds
    out: List[List[Whole]] = []
    for contour in line:
        going = False
        for p, q in _cut(_edges([contour], closed=False), around):
            keep = holds((p[0] + q[0]) / 2, (p[1] + q[1]) / 2) == inside
            if keep and going and out[-1][-1] == p:
                out[-1].append(q)
            elif keep:
                out.append([p, q])
            going = keep
    return [[(x / GRID, y / GRID) for x, y in pts] for pts in out]


KEEP = {"Unioning": lambda a, b: a or b, "Intersecting": lambda a, b: a and b, "Subtracting": lambda a, b: a and not b,
        "SymmetricDifferenceOf": lambda a, b: a != b}


@libc(*(f"CGPathCreateCopyBy{k}Path" for k in KEEP), "CGPathCreateCopyByNormalizing")
def _boolean(L):
    """(path, mask path, even-odd rule), or (path, even-odd rule)."""
    R, alone = _R(L), L.stub_kind.endswith("Normalizing")
    a, b = _pathdata(R, L.arg(0)), None if alone else _pathdata(R, L.arg(1))
    if a is None and b is None:
        return L.ret(0)
    keep = KEEP["Unioning"] if alone else KEEP[L.stub_kind[len("CGPathCreateCopyBy"):-len("Path")]]
    a, b = ([(pts, True) for pts, _c in p.contours() if len(pts) > 2] if p else [] for p in (a, b))
    out = PathData()
    for pts in combined(a, b, keep, bool(L.arg(1 if alone else 2) & 0xFF)):
        out.polygon(pts)
    L.ret(new_path(R, out, False))


@libc("CGPathCreateCopyOfLineByIntersectingPath", "CGPathCreateCopyOfLineBySubtractingPath")
def _boolean_line(L):
    R = _R(L)
    a, b = _pathdata(R, L.arg(0)), _pathdata(R, L.arg(1))
    if a is None:
        return L.ret(0)
    out = PathData()
    shape = [(pts, True) for pts, _c in b.contours() if len(pts) > 2] if b else []
    for pts in of_line(a.contours(), shape, "Intersecting" in L.stub_kind, bool(L.arg(2) & 0xFF)):
        out.polygon(pts, False)
    L.ret(new_path(R, out, False))


@libc("CGPathCreateCopyByFlattening")
def _flattened(L):
    R = _R(L)
    p = _pathdata(R, L.arg(0))
    if p is None:
        return L.ret(0)
    out = PathData()
    for pts, closed in p.contours():
        out.polygon(pts, closed)
    L.ret(new_path(R, out, False))


@libc("CGPathIntersectsPath")
def _meets(L):
    R = _R(L)
    a, b = ([(pts, True) for pts, _c in p.contours() if len(pts) > 2] if p else [] for p in (_pathdata(R, L.arg(0)), _pathdata(R, L.arg(1))))
    L.ret(int(bool(combined(a, b, KEEP["Intersecting"], bool(L.arg(2) & 0xFF)))))


def components(loops) -> List[list]:
    """Outlines sorted into the shapes they make: each outer one with its holes."""
    def area(pts) -> float:
        return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2

    outer = sorted((pts for pts in loops if area(pts) > 0), key=area)
    out = [[pts] for pts in outer]
    inside = [_Shape(_edges([(pts, True)]), False) for pts in outer]
    for hole in (pts for pts in loops if area(pts) < 0):
        (px, py), (qx, qy) = _sides(((round(hole[0][0] * GRID), round(hole[0][1] * GRID)), (round(hole[1][0] * GRID), round(hole[1][1] * GRID))))
        for shape, around in zip(out, inside):             # (the smallest there is around it)
            if around.holds(px, py) and around.holds(qx, qy):
                shape.append(hole)
                break
    return out


@libc("CGPathCreateSeparateComponents")
def _separate(L):
    from .foundation import new_array

    R = _R(L)
    p = _pathdata(R, L.arg(0))
    if p is None:
        return L.ret(0)
    paths = []
    for shape in components(combined([(pts, True) for pts, _c in p.contours() if len(pts) > 2], [], KEEP["Unioning"], bool(L.arg(1) & 0xFF))):
        out = PathData()
        for pts in shape:
            out.polygon(pts)
        paths.append(new_path(R, out, False))
    L.ret(new_array(R, paths))

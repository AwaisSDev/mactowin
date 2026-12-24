"""PDFView: a document's pages in a scroll view, one at a time or all of them, single or in pairs; zooming,
going to places and back, selecting text with the mouse, following links. PDFThumbnailView: small pages."""

from __future__ import annotations

from typing import List, Optional, Tuple

from . import appkit
from .appkit import view
from .appkit_extras import APPKIT_MODULES, from_window, to_window
from .foundation import new_array, new_string, post_notification
from .foundation_collections import _items
from .graphics import Matrix, PathData, apply, concat
from .objc import Runtime, host_class, method
from .pdfkit import CROP, UNSPECIFIED, action_state, between, doc, draw_page, draw_selection, make_pages, \
    new_destination, new_selection, page, place, selected_text, selection

APPKIT_MODULES.add("pdfview")
SINGLE, CONTINUOUS, TWO_UP, TWO_UP_CONTINUOUS = range(4)  # PDFDisplayMode
PAGE_AREA, TEXT_AREA, ANNOTATION_AREA, LINK_AREA, CONTROL_AREA, FIELD_AREA, ICON_AREA = 1, 2, 4, 8, 16, 32, 64
STEP = 1.2                                                # how much -zoomIn: enlarges

for _name, _super in (("PDFView", "NSView"), ("PDFThumbnailView", "NSView"), ("PDFDocumentView", "NSView")):
    host_class(_name, _super)


class Viewer:
    def __init__(self):
        self.document = self.delegate = 0
        self.scroll = self.pages_view = 0
        self.scale, self.auto = 1.0, False
        self.limits = (0.1, 20.0)
        self.mode, self.direction = CONTINUOUS, 0
        self.breaks, self.margins = True, (4.75, 4.75, 4.75, 4.75)       # top, left, bottom, right
        self.box = CROP
        self.book = self.rtl = False
        self.background = 0
        self.selection = 0
        self.highlights: List[int] = []
        self.current = 0                                  # the page last told about
        self.shown = 0                                    # the page shown when only one is
        self.back: List[int] = []
        self.forward: List[int] = []
        self.placed: List[Tuple[int, tuple]] = []         # (page, its rectangle in the view of the pages)
        self.settings = {"shouldAntiAlias": 1, "interpolationQuality": 1, "pageShadowsEnabled": 1, "allowsDragging": 1}


def viewer(R: Runtime, obj: int) -> Viewer:
    s = R.state.get(("pdf-view", obj))
    if s is None:
        s = R.state[("pdf-view", obj)] = Viewer()
        size = view(R, obj).frame[2:]
        s.scroll = R.send(R.send(R.host("NSScrollView").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, *size))
        for flag in ("setHasVerticalScroller:", "setHasHorizontalScroller:", "setAutohidesScrollers:"):
            R.send(s.scroll, flag, 1)
        R.send(s.scroll, "setAutoresizingMask:", 18)
        s.pages_view = R.send(R.send(R.host("PDFDocumentView").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, *size))
        view(R, s.pages_view).kind = "pdf-pages"
        R.state[("pdf-view-of", s.pages_view)] = obj
        R.send(s.scroll, "setDocumentView:", s.pages_view)
        R.send(obj, "addSubview:", s.scroll)
    return s


@method("PDFView", "initWithFrame:", "initWithCoder:")
def _init(R, obj, sel):
    if sel == "initWithCoder:":
        obj = R.send(obj, sel, R.x(2), cls=R.host("NSView")) or obj
    else:
        obj = R.send(obj, sel, cls=R.host("NSView"), fargs=tuple(R.d(i) for i in range(4))) or obj
    viewer(R, obj)
    R.ret(obj)


# ======================================================================= layout

def _pages(R: Runtime, s: Viewer) -> List[int]:
    if not s.document or doc(R, s.document) is None:
        return []
    make_pages(R, s.document)
    return doc(R, s.document).pages


def _rows(R: Runtime, s: Viewer) -> List[List[int]]:
    pages = _pages(R, s)
    if not pages:
        return []
    if s.mode in (SINGLE, CONTINUOUS):
        rows = [[p] for p in pages]
    else:
        first = [[0, pages[0]]] if s.book else []         # a book's first page is on the right
        rest = pages[1:] if s.book else pages
        rows = first + [rest[i:i + 2] for i in range(0, len(rest), 2)]
        if s.rtl:
            rows = [r[::-1] for r in rows]
    if s.mode in (SINGLE, TWO_UP):
        now = s.shown if s.shown in pages else pages[0]
        rows = [r for r in rows if now in r]
    return rows


def _row_size(R: Runtime, s: Viewer, row: List[int]) -> Tuple[float, float]:
    """In the pages' points."""
    sizes = [page(R, p).turned_size(s.box) for p in row if p]
    top, left, bottom, right = s.margins if s.breaks else (0.0,) * 4
    wide = max(w for w, _h in sizes)
    return (sum(w for w, _h in sizes) if len(row) == len(sizes) else wide * len(row)) + left + right, \
        max(h for _w, h in sizes) + top + bottom


def _room(R: Runtime, s: Viewer) -> Tuple[float, float]:
    clip = R.send(s.scroll, "contentView")
    return view(R, clip).frame[2:]


def fit_scale(R: Runtime, s: Viewer) -> float:
    rows = _rows(R, s)
    if not rows:
        return 1.0
    sizes = [_row_size(R, s, r) for r in rows]
    w, h = view(R, s.scroll).frame[2:]
    wide = max(n for n, _h in sizes)
    if s.mode in (SINGLE, TWO_UP):
        return max(0.05, min(w / wide, h / max(n for _w, n in sizes)))
    bar = 0.0 if len(rows) * sizes[0][1] * w / wide <= h else 15.0
    return max(0.05, (w - bar) / wide)


def arrange(R: Runtime, obj: int) -> None:
    """Give every shown page its place, and the view of the pages its size."""
    s = viewer(R, obj)
    if s.auto:
        s.scale = fit_scale(R, s)
    rows, k = _rows(R, s), s.scale
    sizes = [_row_size(R, s, r) for r in rows]
    room = _room(R, s)
    wide = max([w * k for w, _h in sizes] + [room[0]])
    tall = max(sum(h for _w, h in sizes) * k, room[1])
    top, left, _bottom, _right = (m * k for m in s.margins) if s.breaks else (0.0,) * 4
    y = tall - max(0.0, (room[1] - sum(h for _w, h in sizes) * k) / 2)
    s.placed = []
    for row, (rw, rh) in zip(rows, sizes):
        x = (wide - rw * k) / 2 + left
        gap = max(page(R, p).turned_size(s.box)[0] for p in row if p) * k
        for p in row:
            if not p:
                x += gap
                continue
            w, h = (n * k for n in page(R, p).turned_size(s.box))
            s.placed.append((p, (x, y - top - h, w, h)))
            x += w
        y -= rh * k
    if view(R, s.pages_view).frame[2:] != (wide, tall):
        R.send(s.pages_view, "setFrame:", fargs=(0.0, 0.0, wide, tall))
    appkit._changed(R, view(R, s.pages_view))


@method("PDFView", "layoutDocumentView")
def _layout(R, obj, sel):
    arrange(R, obj)


@method("PDFView", "setFrameSize:")
def _set_size(R, obj, sel):
    R.send(obj, sel, cls=R.host("NSView"), fargs=(R.d(0), R.d(1)))
    if ("pdf-view", obj) in R.state:
        top = _top_left(R, obj)
        arrange(R, obj)
        _go(R, obj, top)


@method("PDFView", "resizeSubviewsWithOldSize:")
def _resize_subviews(R, obj, sel):
    s = viewer(R, obj)
    top = _top_left(R, obj)
    R.send(s.scroll, "setFrame:", fargs=(0.0, 0.0, *view(R, obj).frame[2:]))
    arrange(R, obj)
    _go(R, obj, top)


def _rect_of(s: Viewer, page_obj: int) -> Optional[tuple]:
    return next((r for p, r in s.placed if p == page_obj), None)


def _visible(R: Runtime, s: Viewer):
    clip = view(R, R.send(s.scroll, "contentView"))
    return (*clip.origin, *clip.frame[2:])


def _to_page(R: Runtime, s: Viewer, page_obj: int) -> Matrix:
    """From the view of the pages to a page's space."""
    x, y, _w, _h = _rect_of(s, page_obj) or (0.0, 0.0, 0.0, 0.0)
    return concat((1 / s.scale, 0.0, 0.0, 1 / s.scale, -x / s.scale, -y / s.scale), _inverse(page(R, page_obj).matrix(s.box)))


def _from_page(R: Runtime, s: Viewer, page_obj: int) -> Matrix:
    x, y, _w, _h = _rect_of(s, page_obj) or (0.0, 0.0, 0.0, 0.0)
    return concat(page(R, page_obj).matrix(s.box), (s.scale, 0.0, 0.0, s.scale, x, y))


def _inverse(m: Matrix) -> Matrix:
    a, b, c, d, tx, ty = m
    n = a * d - b * c
    return d / n, -b / n, -c / n, a / n, (c * ty - d * tx) / n, (b * tx - a * ty) / n


def _rect_through(m: Matrix, rect):
    x, y, w, h = rect
    pts = [apply(m, px, py) for px, py in ((x, y), (x + w, y), (x, y + h), (x + w, y + h))]
    x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)
    return x0, y0, max(p[0] for p in pts) - x0, max(p[1] for p in pts) - y0


def _inner(R: Runtime, obj: int, x: float, y: float):
    """A point of the PDFView in the view of the pages."""
    return from_window(R, viewer(R, obj).pages_view, *to_window(R, obj, x, y))


def _outer(R: Runtime, obj: int, x: float, y: float):
    return from_window(R, obj, *to_window(R, viewer(R, obj).pages_view, x, y))


# ======================================================================= where one is

def _page_near(s: Viewer, x: float, y: float, nearest: bool) -> int:
    best, found = 1e18, 0
    for p, (px, py, w, h) in s.placed:
        dx, dy = max(px - x, 0.0, x - px - w), max(py - y, 0.0, y - py - h)
        if dx == 0 and dy == 0:
            return p
        if nearest and dx * dx + dy * dy < best:
            best, found = dx * dx + dy * dy, p
    return found


def current_page(R: Runtime, obj: int) -> int:
    s = viewer(R, obj)
    if s.mode in (SINGLE, TWO_UP):
        pages = _pages(R, s)
        return s.shown if s.shown in pages else pages[0] if pages else 0
    if not s.placed:
        return 0
    x, y, w, h = _visible(R, s)
    return _page_near(s, x + w / 2, y + h * 0.6, True)


def _tell_page(R: Runtime, obj: int) -> None:
    s = viewer(R, obj)
    now = current_page(R, obj)
    if now != s.current:
        s.current = now
        post_notification(R, "PDFViewPageChangedNotification", obj)


def _top_left(R: Runtime, obj: int):
    """(page, x, y) of what is in the upper left corner."""
    s = viewer(R, obj)
    if not s.placed:
        return None
    x, y, w, h = _visible(R, s)
    p = _page_near(s, x + 1, y + h - 1, True) if s.mode in (CONTINUOUS, TWO_UP_CONTINUOUS) else current_page(R, obj)
    if not p:
        return None
    px, py = apply(_to_page(R, s, p), x, y + h)
    return p, px, py


def _scroll_to(R: Runtime, s: Viewer, x: Optional[float], top: Optional[float]) -> None:
    from .appkit_scroll import scroll_to

    vx, vy, vw, vh = _visible(R, s)
    wide, tall = view(R, s.pages_view).frame[2:]
    nx = vx if x is None else max(0.0, min(x, wide - vw))
    ny = vy if top is None else max(0.0, min(top - vh, tall - vh))
    scroll_to(R, R.send(s.scroll, "contentView"), nx, ny)


def _go(R: Runtime, obj: int, where, side: bool = True) -> None:
    """Bring a place of a page to the upper left corner."""
    s = viewer(R, obj)
    if not where or where[0] not in _pages(R, s):
        return
    p, x, y = where
    if s.mode in (SINGLE, TWO_UP) and _rect_of(s, p) is None:
        s.shown = p
        arrange(R, obj)
    s.shown = p
    rect = _rect_of(s, p)
    if rect is None:
        return
    margin = s.margins[0] * s.scale if s.breaks else 0.0
    if y == UNSPECIFIED:
        top = rect[1] + rect[3] + margin
        left = rect[0] - (s.margins[1] * s.scale if s.breaks else 0.0)
    else:
        box = page(R, p).box(s.box)
        left, top = apply(_from_page(R, s, p), box[0] if x == UNSPECIFIED else x, y)
    _scroll_to(R, s, left if side else None, top)
    _tell_page(R, obj)


def go(R: Runtime, obj: int, where, keep: bool = True) -> None:
    """Go somewhere, which one can come back from."""
    s = viewer(R, obj)
    if keep and s.placed:
        s.back.append(_destination(R, obj))
        s.forward = []
        post_notification(R, "PDFViewChangedHistoryNotification", obj)
    _go(R, obj, where)
    appkit._changed(R, view(R, s.pages_view))


def _destination(R: Runtime, obj: int) -> int:
    where = _top_left(R, obj)
    return new_destination(R, *where) if where else 0


@method("PDFView", "currentPage")
def _current_page(R, obj, sel):
    R.ret(current_page(R, obj))


@method("PDFView", "currentDestination")
def _current_destination(R, obj, sel):
    R.ret(_destination(R, obj))


@method("PDFView", "goToPage:")
def _go_page(R, obj, sel):
    if R.x(2):
        go(R, obj, (R.x(2), UNSPECIFIED, UNSPECIFIED))


@method("PDFView", "goToDestination:")
def _go_destination(R, obj, sel):
    if R.x(2) and place(R, R.x(2)).page:
        p = place(R, R.x(2))
        go(R, obj, (p.page, p.x, p.y))


@method("PDFView", "goToRect:onPage:")
def _go_rect(R, obj, sel):
    rect, p = tuple(R.d(i) for i in range(4)), R.x(2)
    reveal(R, obj, p, rect)


@method("PDFView", "goToSelection:")
def _go_selection(R, obj, sel):
    parts = selection(R, R.x(2)).parts if R.x(2) else []
    if parts:
        p, a, z = parts[0]
        reveal(R, obj, p, page(R, p).text.bounds(a, z) or (0.0, 0.0, 0.0, 0.0))


def reveal(R: Runtime, obj: int, p: int, rect) -> None:
    """Scroll no more than needed for a part of a page to show."""
    s = viewer(R, obj)
    if p not in _pages(R, s):
        return
    if _rect_of(s, p) is None:
        _go(R, obj, (p, UNSPECIFIED, UNSPECIFIED))
    x, y, w, h = _rect_through(_from_page(R, s, p), rect)
    vx, vy, vw, vh = _visible(R, s)
    if x < vx or y < vy or x + w > vx + vw or y + h > vy + vh:
        s.back.append(_destination(R, obj))
        s.forward = []
        _scroll_to(R, s, None if vx <= x and x + w <= vx + vw else x + w / 2 - vw / 2, y + h / 2 + vh / 2)
        post_notification(R, "PDFViewChangedHistoryNotification", obj)
        _tell_page(R, obj)


def _neighbour(R: Runtime, obj: int, step: int) -> int:
    s = viewer(R, obj)
    pages, now = _pages(R, s), current_page(R, obj)
    if now not in pages:
        return 0
    i = pages.index(now)
    if s.mode in (TWO_UP, TWO_UP_CONTINUOUS):
        mode, s.mode = s.mode, TWO_UP_CONTINUOUS
        rows = _rows(R, s)
        s.mode = mode
        r = next(n for n, row in enumerate(rows) if now in row) + step
        return next(p for p in rows[r] if p) if 0 <= r < len(rows) else 0
    return pages[i + step] if 0 <= i + step < len(pages) else 0


@method("PDFView", "goToNextPage:", "goToPreviousPage:", "goToFirstPage:", "goToLastPage:")
def _go_step(R, obj, sel):
    pages = _pages(R, viewer(R, obj))
    to = {"goToNextPage:": lambda: _neighbour(R, obj, 1), "goToPreviousPage:": lambda: _neighbour(R, obj, -1),
          "goToFirstPage:": lambda: pages[0] if pages else 0}.get(sel, lambda: pages[-1] if pages else 0)()
    if to:
        R.send(obj, "goToPage:", to)


@method("PDFView", "canGoToNextPage", "canGoToPreviousPage", "canGoToFirstPage", "canGoToLastPage", "canGoBack",
        "canGoForward", "canZoomIn", "canZoomOut")
def _can(R, obj, sel):
    s = viewer(R, obj)
    if sel in ("canGoBack", "canGoForward"):
        return R.ret(int(bool(s.back if sel == "canGoBack" else s.forward)))
    if sel.startswith("canZoom"):
        return R.ret(int(bool(s.document) and (s.scale < s.limits[1] if sel == "canZoomIn" else s.scale > s.limits[0])))
    R.ret(int(bool(_neighbour(R, obj, 1 if sel in ("canGoToNextPage", "canGoToLastPage") else -1))))


@method("PDFView", "goBack:", "goForward:")
def _go_back(R, obj, sel):
    s = viewer(R, obj)
    here, there = (s.back, s.forward) if sel == "goBack:" else (s.forward, s.back)
    if here:
        there.append(_destination(R, obj))
        p = place(R, here.pop())
        _go(R, obj, (p.page, p.x, p.y))
        post_notification(R, "PDFViewChangedHistoryNotification", obj)


@method("PDFView", "visiblePages")
def _visible_pages(R, obj, sel):
    s = viewer(R, obj)
    R.ret(new_array(R, [p for p, r in s.placed if all(n > 0 for n in appkit.overlap(r, _visible(R, s))[2:])]))


# ======================================================================= what it shows, and how

@method("PDFView", "document")
def _document(R, obj, sel):
    R.ret(viewer(R, obj).document)


@method("PDFView", "setDocument:")
def _set_document(R, obj, sel):
    s = viewer(R, obj)
    s.document, s.selection, s.highlights, s.back, s.forward, s.shown, s.current = R.x(2), 0, [], [], [], 0, 0
    arrange(R, obj)
    pages = _pages(R, s)
    if pages:
        _go(R, obj, (pages[0], UNSPECIFIED, UNSPECIFIED))
    post_notification(R, "PDFViewDocumentChangedNotification", obj)


@method("PDFView", "documentView")
def _document_view(R, obj, sel):
    R.ret(viewer(R, obj).pages_view)


@method("PDFView", "delegate", "displayMode", "displayDirection", "displaysPageBreaks", "displayBox", "displaysAsBook",
        "displaysRTL", "autoScales", "backgroundColor", "currentSelection", "highlightedSelections")
def _get(R, obj, sel):
    s = viewer(R, obj)
    if sel == "highlightedSelections":
        return R.ret(new_array(R, list(s.highlights)) if s.highlights else 0)
    if sel == "backgroundColor" and not s.background:
        s.background = appkit._color(R, (0.55, 0.55, 0.57, 1.0))
    R.ret(int({"delegate": s.delegate, "displayMode": s.mode, "displayDirection": s.direction,
               "displaysPageBreaks": s.breaks, "displayBox": s.box, "displaysAsBook": s.book, "displaysRTL": s.rtl,
               "autoScales": s.auto, "backgroundColor": s.background, "currentSelection": s.selection}[sel]))


_SETTERS = {"setDisplayMode:": "mode", "setDisplayBox:": "box", "setDisplaysPageBreaks:": "breaks",
            "setDisplaysAsBook:": "book", "setDisplaysRTL:": "rtl", "setDisplayDirection:": "direction"}


@method("PDFView", *_SETTERS)
def _set(R, obj, sel):
    s, name = viewer(R, obj), _SETTERS[sel]
    value = bool(R.x(2) & 0xFF) if name in ("breaks", "book", "rtl") else R.x(2)
    if getattr(s, name) == value:
        return
    where = _top_left(R, obj)
    s.shown = current_page(R, obj)
    setattr(s, name, value)
    arrange(R, obj)
    _go(R, obj, where)
    told = {"mode": "PDFViewDisplayModeChangedNotification", "box": "PDFViewDisplayBoxChangedNotification"}.get(name)
    if told:
        post_notification(R, told, obj)


@method("PDFView", "setDelegate:", "setBackgroundColor:")
def _set_plain(R, obj, sel):
    setattr(viewer(R, obj), "delegate" if sel == "setDelegate:" else "background", R.x(2))
    appkit._changed(R, view(R, obj))


@method("PDFView", "takeBackgroundColorFrom:")
def _take_color(R, obj, sel):
    R.send(obj, "setBackgroundColor:", R.send(R.x(2), "color"))


@method("PDFView", "pageBreakMargins")
def _margins(R, obj, sel):
    R.ret_d(*viewer(R, obj).margins)


@method("PDFView", "setPageBreakMargins:")
def _set_margins(R, obj, sel):
    viewer(R, obj).margins = tuple(R.d(i) for i in range(4))
    arrange(R, obj)


@method("PDFView", "shouldAntiAlias", "interpolationQuality", "pageShadowsEnabled", "allowsDragging", "acceptsDraggedFiles",
        "enableDataDetectors", "isUsingPageViewController")
def _settings(R, obj, sel):
    R.ret(viewer(R, obj).settings.get(sel, 0))


@method("PDFView", "setShouldAntiAlias:", "setInterpolationQuality:", "enablePageShadows:", "setAllowsDragging:",
        "setAcceptsDraggedFiles:", "setEnableDataDetectors:", "setGreekingThreshold:")
def _set_settings(R, obj, sel):
    key = "pageShadowsEnabled" if sel.startswith("enable") else sel[3].lower() + sel[4:-1]
    viewer(R, obj).settings[key] = R.x(2) & 0xFF


# ----------------------------------------------------------------------- scale

@method("PDFView", "scaleFactor", "minScaleFactor", "maxScaleFactor", "scaleFactorForSizeToFit", "greekingThreshold")
def _scale(R, obj, sel):
    s = viewer(R, obj)
    R.ret_d(fit_scale(R, s) if sel.endswith("Fit") else {"scaleFactor": s.scale, "minScaleFactor": s.limits[0],
                                                         "maxScaleFactor": s.limits[1]}.get(sel, 3.0))


def set_scale(R: Runtime, obj: int, k: float, auto: bool = False) -> None:
    s = viewer(R, obj)
    if s.delegate and not auto and R.responds(s.delegate, "PDFViewWillChangeScaleFactor:toScale:"):
        k = R.send(s.delegate, "PDFViewWillChangeScaleFactor:toScale:", obj, fargs=(k,), float_result=True)
    k = max(s.limits[0], min(s.limits[1], k))
    where = _top_left(R, obj)
    before, s.scale, s.auto = s.scale, k, auto
    arrange(R, obj)
    _go(R, obj, where)
    if s.scale != before:
        post_notification(R, "PDFViewScaleChangedNotification", obj)


@method("PDFView", "setScaleFactor:")
def _set_scale(R, obj, sel):
    set_scale(R, obj, R.d(0))


@method("PDFView", "setMinScaleFactor:", "setMaxScaleFactor:")
def _set_limits(R, obj, sel):
    s = viewer(R, obj)
    s.limits = (R.d(0), s.limits[1]) if "Min" in sel else (s.limits[0], R.d(0))


@method("PDFView", "setAutoScales:")
def _set_auto(R, obj, sel):
    s = viewer(R, obj)
    if R.x(2) & 0xFF:
        set_scale(R, obj, fit_scale(R, s), auto=True)
    else:
        s.auto = False


@method("PDFView", "zoomIn:", "zoomOut:")
def _zoom(R, obj, sel):
    k = viewer(R, obj).scale
    R.send(obj, "setScaleFactor:", fargs=(k * STEP if sel == "zoomIn:" else k / STEP,))


# ======================================================================= between the view and the pages

@method("PDFView", "pageForPoint:nearest:")
def _page_for(R, obj, sel):
    R.ret(_page_near(viewer(R, obj), *_inner(R, obj, R.d(0), R.d(1)), bool(R.x(2) & 0xFF)))


@method("PDFView", "convertPoint:toPage:")
def _point_to(R, obj, sel):
    p = R.x(2)
    R.ret_d(*apply(_to_page(R, viewer(R, obj), p), *_inner(R, obj, R.d(0), R.d(1))))


@method("PDFView", "convertPoint:fromPage:")
def _point_from(R, obj, sel):
    p = R.x(2)
    R.ret_d(*_outer(R, obj, *apply(_from_page(R, viewer(R, obj), p), R.d(0), R.d(1))))


def _convert_rect(R, obj, rect, p, to_page: bool):
    s = viewer(R, obj)
    x, y, w, h = rect
    if to_page:
        (x0, y0), (x1, y1) = _inner(R, obj, x, y), _inner(R, obj, x + w, y + h)
        return _rect_through(_to_page(R, s, p), (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)))
    x, y, w, h = _rect_through(_from_page(R, s, p), rect)
    (x0, y0), (x1, y1) = _outer(R, obj, x, y), _outer(R, obj, x + w, y + h)
    return min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)


@method("PDFView", "convertRect:toPage:", "convertRect:fromPage:")
def _rect_convert(R, obj, sel):
    R.ret_d(*_convert_rect(R, obj, tuple(R.d(i) for i in range(4)), R.x(2), sel.endswith("toPage:")))


@method("PDFView", "rowSizeForPage:")
def _row_size_for(R, obj, sel):
    s = viewer(R, obj)
    row = next((r for r in _rows(R, s) if R.x(2) in r), None)
    w, h = _row_size(R, s, row) if row else (0.0, 0.0)
    R.ret_d(w * s.scale, h * s.scale)


# ======================================================================= drawing

def _draw_pages(R: Runtime, v, painter) -> None:
    from .appkit_drawing import cg_context

    obj = R.state[("pdf-view-of", v.obj)]
    s, d = viewer(R, obj), appkit.app_state(R).drawing
    ctx, seen = d.ctx, appkit.visible_rect(R, v)
    back = R.state.get(s.background) if s.background else None
    painter.fill_rect((0.0, 0.0, v.frame[2], v.frame[3]), back if isinstance(back, tuple) else (0.55, 0.55, 0.57, 1.0))
    cls = R.class_of(obj)
    modern = R.lookup(cls, "drawPage:toContext:")
    older = R.lookup(cls, "drawPage:")
    shadows = s.settings.get("pageShadowsEnabled", 1)
    for p, (x, y, w, h) in list(s.placed):
        if not all(n > 0 for n in appkit.overlap((x, y, w, h), seen)[2:]):
            continue
        if shadows and s.breaks:
            painter.fill_rect(appkit.device_rect(R, (x - 1, y - 2, w + 2, h + 3)), (0.0, 0.0, 0.0, 0.25))
        ctx.save()
        edge = PathData()
        edge.rect(x, y, w, h)
        ctx.clip_path(edge.transformed(ctx.gs.ctm))
        ctx.gs.ctm = concat((s.scale, 0.0, 0.0, s.scale, x, y), ctx.gs.ctm)
        R.data_cells["pdf-on-white"] = True
        try:
            if older and older[0] == "guest" and modern[0] != "guest":
                R.send(obj, "drawPage:", p)
            else:
                R.send(obj, "drawPage:toContext:", p, cg_context(R, d))
            R.send(obj, "drawPagePost:toContext:", p, cg_context(R, d))
        finally:
            R.data_cells["pdf-on-white"] = False
            ctx.restore()
    if s.current != current_page(R, obj):                 # it was scrolled
        from .dispatch import later

        later(R, 0.0, lambda: _tell_page(R, obj))


appkit.HOST_DRAW["pdf-pages"] = _draw_pages


@method("PDFView", "drawPage:toContext:", "drawPage:")
def _draw_page(R, obj, sel):
    from . import coregraphics as cg

    s, p = viewer(R, obj), R.x(2)
    c = cg._ctx(R, R.x(3)) if sel.endswith("Context:") else appkit.app_state(R).drawing.ctx
    draw_page(R, p, s.box, c, white=True)
    for held in s.highlights:
        draw_selection(R, held, p, s.box, c)
    if s.selection:
        draw_selection(R, s.selection, p, s.box, c)


@method("PDFView", "drawPagePost:toContext:", "drawPagePost:")
def _draw_post(R, obj, sel):
    pass


@method("PDFView", "annotationsChangedOnPage:")
def _annotations_changed(R, obj, sel):
    if R.x(2):
        page(R, R.x(2)).pictures.clear()
    appkit._changed(R, view(R, viewer(R, obj).pages_view))


@method("PDFView", "setNeedsDisplay:", "setNeedsDisplayInRect:")
def _needs_display(R, obj, sel):
    if ("pdf-view", obj) in R.state:
        appkit._changed(R, view(R, viewer(R, obj).pages_view))


# ======================================================================= selecting

def select(R: Runtime, obj: int, what: int) -> None:
    s = viewer(R, obj)
    if what != s.selection:
        s.selection = what
        appkit._changed(R, view(R, s.pages_view))
        post_notification(R, "PDFViewSelectionChangedNotification", obj)


@method("PDFView", "setCurrentSelection:", "setCurrentSelection:animate:")
def _set_selection(R, obj, sel):
    select(R, obj, R.x(2))


@method("PDFView", "clearSelection")
def _clear_selection(R, obj, sel):
    select(R, obj, 0)


@method("PDFView", "setHighlightedSelections:")
def _set_highlights(R, obj, sel):
    viewer(R, obj).highlights = _items(R, R.x(2)) if R.x(2) else []
    appkit._changed(R, view(R, viewer(R, obj).pages_view))


@method("PDFView", "selectAll:")
def _select_all(R, obj, sel):
    s = viewer(R, obj)
    if s.document:
        R.send(obj, "setCurrentSelection:", R.send(s.document, "selectionForEntireDocument"))


@method("PDFView", "scrollSelectionToVisible:")
def _scroll_selection(R, obj, sel):
    if viewer(R, obj).selection:
        R.send(obj, "goToSelection:", viewer(R, obj).selection)


@method("PDFView", "copy:")
def _copy(R, obj, sel):
    s = viewer(R, obj)
    parts = selection(R, s.selection).parts if s.selection else []
    if parts:
        board = R.send(R.host("NSPasteboard").addr, "generalPasteboard")
        R.send(board, "clearContents")
        R.send(board, "setString:forType:", new_string(R, selected_text(R, parts)), new_string(R, "public.utf8-plain-text"))


@method("PDFView", "validateMenuItem:", "validateUserInterfaceItem:")
def _validate(R, obj, sel):
    action = R.send(R.x(2), "action")
    s = viewer(R, obj)
    name = R.sel_name(action) if action else ""
    known = {"copy:": lambda: bool(s.selection), "selectAll:": lambda: bool(s.document)}
    for go_, can in (("goToNextPage:", "canGoToNextPage"), ("goToPreviousPage:", "canGoToPreviousPage"),
                     ("goToFirstPage:", "canGoToFirstPage"), ("goToLastPage:", "canGoToLastPage"), ("goBack:", "canGoBack"),
                     ("goForward:", "canGoForward"), ("zoomIn:", "canZoomIn"), ("zoomOut:", "canZoomOut")):
        known[go_] = lambda c=can: R.send(obj, c) & 0xFF
    R.ret(int(bool(known.get(name, lambda: 1)())))


# ======================================================================= the mouse and the keyboard

def area_at(R: Runtime, obj: int, x: float, y: float) -> Tuple[int, int, float, float]:
    """(what is there, the page, the point in its space) for a point of the view."""
    from .pdfannotation import annotation, at_point

    s = viewer(R, obj)
    p = _page_near(s, *_inner(R, obj, x, y), False)
    if not p:
        return 0, 0, 0.0, 0.0
    px, py = apply(_to_page(R, s, p), *_inner(R, obj, x, y))
    area = PAGE_AREA
    if page(R, p).text.index(px, py, 2.0) >= 0:
        area |= TEXT_AREA
    a = at_point(R, p, px, py) if page(R, p).shows_annotations else 0
    if a:
        kind = annotation(R, a).kind
        area |= ANNOTATION_AREA | {"Link": LINK_AREA, "Widget": CONTROL_AREA, "Text": ICON_AREA}.get(kind, 0)
    return area, p, px, py


@method("PDFView", "areaOfInterestForMouse:")
def _area_mouse(R, obj, sel):
    from .appkit_events import _info

    R.ret(area_at(R, obj, *from_window(R, obj, *_info(R, R.x(2)).get("location", (0.0, 0.0))))[0])


@method("PDFView", "areaOfInterestForPoint:")
def _area_point(R, obj, sel):
    R.ret(area_at(R, obj, R.d(0), R.d(1))[0])


@method("PDFView", "setCursorForAreaOfInterest:")
def _cursor(R, obj, sel):
    area = R.x(2)
    name = "pointingHandCursor" if area & (LINK_AREA | CONTROL_AREA) else "IBeamCursor" if area & TEXT_AREA else "arrowCursor"
    R.send(R.send(R.host("NSCursor").addr, name), "set")


@method("PDFView", "mouseMoved:")
def _mouse_moved(R, obj, sel):
    R.send(obj, "setCursorForAreaOfInterest:", R.send(obj, "areaOfInterestForMouse:", R.x(2)))


@method("PDFView", "acceptsFirstResponder", "isOpaque")
def _yes(R, obj, sel):
    R.ret(1)


@method("PDFView", "performAction:")
def _perform(R, obj, sel):
    a = R.x(2)
    if not a:
        return
    st, kind = action_state(R, a), R.class_of(a).name
    if st["destination"]:
        return R.send(obj, "goToDestination:", st["destination"])
    if st["url"]:
        s = viewer(R, obj)
        if s.delegate and R.responds(s.delegate, "PDFViewWillClickOnLink:withURL:"):
            return R.send(s.delegate, "PDFViewWillClickOnLink:withURL:", obj, st["url"])
        return R.send(R.send(R.host("NSWorkspace").addr, "sharedWorkspace"), "openURL:", st["url"])
    if kind == "PDFActionNamed":
        call = {1: "goToNextPage:", 2: "goToPreviousPage:", 3: "goToFirstPage:", 4: "goToLastPage:", 5: "goBack:",
                6: "goForward:", 10: "zoomIn:", 11: "zoomOut:"}.get(st["name"])
        if call:
            return R.send(obj, call, 0)
        s = viewer(R, obj)
        ask = {7: "PDFViewPerformGoToPage:", 8: "PDFViewPerformFind:", 9: "PDFViewPerformPrint:"}.get(st["name"])
        if ask and s.delegate and R.responds(s.delegate, ask):
            R.send(s.delegate, ask, obj)


@method("PDFView", "mouseDown:")
def _mouse_down(R, obj, sel):
    from .appkit_events import DRAGGED, UP, _info, next_event
    from .pdfannotation import annotation, at_point

    s, e = viewer(R, obj), _info(R, R.x(2))
    clicks = e.get("clicks", 1)

    def spot(info):
        x, y = _inner(R, obj, *from_window(R, obj, *info["location"]))
        p = _page_near(s, x, y, True)
        return (p, *apply(_to_page(R, s, p), x, y)) if p else None
    start = spot(e)
    if start is None:
        return
    p, x, y = start
    link = at_point(R, p, x, y)
    if link and annotation(R, link).kind == "Link" and annotation(R, link).action:
        while True:
            ev = next_event(R, 1 << UP | 1 << DRAGGED, None, True)
            if not ev:
                return
            if _info(R, ev)["type"] == UP:
                there = spot(_info(R, ev))
                if there and at_point(R, *there) == link:
                    R.send(obj, "performAction:", annotation(R, link).action)
                return
    text = page(R, p).text
    if clicks >= 2:
        i = text.index(x, y, 4.0)
        a, z = (0, 0) if i < 0 else text.word(i) if clicks == 2 else next(((a, z) for a, z in text.lines() if a <= i < z), (0, 0))
        return select(R, obj, new_selection(R, s.document, [(p, a, z)]) if z > a else 0)
    select(R, obj, 0)
    anchor = text.nearest(x, y)
    while True:
        ev = next_event(R, 1 << UP | 1 << DRAGGED, None, True)
        if not ev or _info(R, ev)["type"] == UP:
            return
        there = spot(_info(R, ev))
        if there:
            q, qx, qy = there
            parts = between(R, s.document, p, anchor, q, page(R, q).text.nearest(qx, qy))
            parts = [part for part in parts if part[2] > part[1]]
            select(R, obj, new_selection(R, s.document, parts) if parts else 0)


_KEYS = {"\uf700": ("line", 1), "\uf701": ("line", -1), "\uf72c": ("page", 1), "\uf72d": ("page", -1), " ": ("page", -1),
         "\uf729": ("end", 1), "\uf72b": ("end", -1)}


@method("PDFView", "keyDown:")
def _key_down(R, obj, sel):
    from .appkit_events import _info

    ch = _info(R, R.x(2)).get("chars", "")[:1]
    s = viewer(R, obj)
    if ch in ("\uf702", "\uf703"):
        return R.send(obj, "goToPreviousPage:" if ch == "\uf702" else "goToNextPage:", 0)
    if ch not in _KEYS:
        return R.send(obj, "keyDown:", R.x(2), cls=R.host("NSView"))
    kind, way = _KEYS[ch]
    _x, y, _w, h = _visible(R, s)
    tall = view(R, s.pages_view).frame[3]
    at_edge = y <= 0.5 if way < 0 else y + h >= tall - 0.5
    if kind == "page" and at_edge and s.mode in (SINGLE, TWO_UP):
        return R.send(obj, "goToNextPage:" if way < 0 else "goToPreviousPage:", 0)
    top = {"line": y + h + way * 20, "page": y + h + way * (h - 20)}.get(kind, tall if way > 0 else h)
    _scroll_to(R, s, None, top)
    _tell_page(R, obj)


# ======================================================================= PDFThumbnailView

class Thumbnails:
    def __init__(self):
        self.view = 0
        self.size = (80.0, 100.0)


def _thumbs(R: Runtime, obj: int) -> Thumbnails:
    t = R.state.get(("pdf-thumbs", obj))
    if t is None:
        t = R.state[("pdf-thumbs", obj)] = Thumbnails()
        v = view(R, obj)
        v.kind, v.flipped = "pdf-thumbs", True
    return t


@method("PDFThumbnailView", "initWithFrame:", "initWithCoder:")
def _t_init(R, obj, sel):
    args = (R.x(2),) if sel == "initWithCoder:" else ()
    obj = R.send(obj, sel, *args, cls=R.host("NSView"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
    _thumbs(R, obj)
    R.ret(obj)


@method("PDFThumbnailView", "PDFView")
def _t_view(R, obj, sel):
    R.ret(_thumbs(R, obj).view)


@method("PDFThumbnailView", "setPDFView:")
def _t_set_view(R, obj, sel):
    _thumbs(R, obj).view = R.x(2)
    appkit._changed(R, view(R, obj))


@method("PDFThumbnailView", "thumbnailSize")
def _t_size(R, obj, sel):
    R.ret_d(*_thumbs(R, obj).size)


@method("PDFThumbnailView", "setThumbnailSize:")
def _t_set_size(R, obj, sel):
    _thumbs(R, obj).size = (R.d(0), R.d(1))
    appkit._changed(R, view(R, obj))


def _thumb_places(R: Runtime, obj: int):
    t = _thumbs(R, obj)
    if not t.view:
        return []
    y, out = 10.0, []
    for p in _pages(R, viewer(R, t.view)):
        w, h = page(R, p).turned_size(CROP)
        k = min(t.size[0] / w, t.size[1] / h)
        out.append((p, ((view(R, obj).frame[2] - w * k) / 2, y, w * k, h * k)))
        y += h * k + 12
    return out


def _draw_thumbs(R: Runtime, v, painter) -> None:
    t = _thumbs(R, v.obj)
    now = current_page(R, t.view) if t.view else 0
    for p, (x, y, w, h) in _thumb_places(R, v.obj):
        if y > v.frame[3]:
            break
        if p == now:
            painter.fill_rect((x - 4, y - 4, w + 8, h + 8), (0.2, 0.5, 1.0, 0.6))
        size = max(1, round(w)), max(1, round(h))
        painter.image((x, y, w, h), *size, page(R, p).picture(CROP, *size, True, True), 1.0)


appkit.HOST_DRAW["pdf-thumbs"] = _draw_thumbs


@method("PDFThumbnailView", "mouseDown:")
def _t_mouse(R, obj, sel):
    from .appkit_events import _info

    x, y = from_window(R, obj, *_info(R, R.x(2))["location"])
    for p, (px, py, w, h) in _thumb_places(R, obj):
        if px <= x <= px + w and py <= y <= py + h:
            R.send(_thumbs(R, obj).view, "goToPage:", p)
            appkit._changed(R, view(R, obj))

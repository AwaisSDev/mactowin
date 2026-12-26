"""The pointer's shape, and tool tips: what shows when the mouse rests somewhere.

A shape belongs to a rectangle of a view (addCursorRect:cursor:), to a kind of view (text, the dividers of a split view), or is what the
program set itself: that stays until the pointer comes to a place that has one of its own, or leaves one."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from . import appkit
from .appkit import view
from .appkit_extras import from_window
from .foundation import py_str
from .foundation_collections import _cls_new, _raise
from .objc import Runtime, method

NAMED = {"arrowCursor": "arrow", "IBeamCursor": "text", "pointingHandCursor": "hand", "closedHandCursor": "grab", "openHandCursor": "hand",
         "resizeLeftRightCursor": "sides", "resizeUpDownCursor": "updown", "crosshairCursor": "cross", "operationNotAllowedCursor": "no",
         "dragCopyCursor": "arrow", "contextualMenuCursor": "arrow", "disappearingItemCursor": "arrow", "resizeLeftCursor": "sides",
         "resizeRightCursor": "sides", "resizeUpCursor": "updown", "resizeDownCursor": "updown", "dragLinkCursor": "arrow",
         "IBeamCursorForVerticalLayout": "text", "columnResizeCursor": "sides", "rowResizeCursor": "updown", "zoomInCursor": "cross",
         "zoomOutCursor": "cross"}
REST = 0.8                                                # seconds before a tool tip shows


class Pointer:
    def __init__(self) -> None:
        self.now = 0                                      # the NSCursor that shows
        self.pushed: List[int] = []
        self.hidden, self.till_moved = 0, False
        self.zone: Optional[tuple] = None                 # what the pointer is over that has a shape of its own
        self.rects: Dict[int, list] = {}                  # view: [(x, y, width, height, cursor)]
        self.asked: Dict[int, tuple] = {}                 # views that have named their rectangles, and how large they were
        self.tip: Tuple[object, str] = (None, "")         # where, what
        self.timer = None
        self.tip_shows = False


def pointer(R: Runtime) -> Pointer:
    p = R.data_cells.get("pointer")
    if p is None:
        p = R.data_cells["pointer"] = Pointer()
    return p


def named(R: Runtime, name: str) -> int:
    cache = R.data_cells.setdefault("cursors", {})
    if name not in cache:
        cache[name] = R.alloc(R.host("NSCursor"))
        R.state[cache[name]] = NAMED[name]
    return cache[name]


def show(R: Runtime) -> None:
    p, backend = pointer(R), appkit.app_state(R).backend
    if backend is not None:
        backend.show_cursor(None if p.hidden > 0 or p.till_moved else R.state.get(p.now, "arrow"))


# ======================================================================= where the pointer is
def moved(R: Runtime, w, hit: int, loc: tuple) -> None:
    """The pointer is over the view `hit`, at this point of the window (y up)."""
    p = pointer(R)
    if p.till_moved:
        p.till_moved = False
        show(R)
    zone, cur = None, hit
    while cur and zone is None:
        zone = _zone(R, p, cur, loc)
        cur = view(R, cur).superview
    if zone != p.zone:
        p.zone = zone
        p.now = zone[-1] if zone else named(R, "arrowCursor")
        show(R)
    rest(R, w, hit, loc)


def _zone(R: Runtime, p: Pointer, obj: int, loc: tuple) -> Optional[tuple]:
    v = view(R, obj)
    size = v.frame[2:]
    if p.asked.get(obj) != size:
        p.asked[obj] = size
        p.rects.pop(obj, None)
        R.send(obj, "resetCursorRects")
    x, y = from_window(R, obj, *loc)
    for i, (rx, ry, rw, rh, cursor) in enumerate(reversed(p.rects.get(obj, ()))):
        if rx <= x < rx + rw and ry <= y < ry + rh:
            return obj, i, cursor
    if R.is_kind(obj, "NSTextView") or R.is_kind(obj, "NSTextField"):
        return (obj, "text", named(R, "IBeamCursor")) if R.send(obj, "isSelectable") & 0xFF and v.enabled else None
    if R.is_kind(obj, "NSSplitView"):
        from .appkit_containers import _dividers, split

        for i, r in enumerate(_dividers(R, obj)):
            if r is not None and r[0] - 2 <= x < r[0] + r[2] + 2 and r[1] - 2 <= y < r[1] + r[3] + 2:
                return obj, i, named(R, "resizeLeftRightCursor" if split(R, obj).vertical else "resizeUpDownCursor")
    return None


@method("NSView", "addCursorRect:cursor:")
def _add_rect(R, obj, sel):
    pointer(R).rects.setdefault(obj, []).append((*(R.d(i) for i in range(4)), R.x(2)))


@method("NSView", "discardCursorRects")
def _discard_rects(R, obj, sel):
    pointer(R).rects.pop(obj, None)


@method("NSView", "removeCursorRect:cursor:")
def _remove_rect(R, obj, sel):
    rects, r = pointer(R).rects.get(obj, []), (*(R.d(i) for i in range(4)), R.x(2))
    if r in rects:
        rects.remove(r)


@method("NSView", "resetCursorRects")
def _reset_rects(R, obj, sel):
    pass


@method("NSWindow", "invalidateCursorRectsForView:")
def _invalidate_rects(R, obj, sel):
    pointer(R).asked.pop(R.x(2), None)


@method("NSWindow", "resetCursorRects", "discardCursorRects")
def _reset_all(R, obj, sel):
    pointer(R).asked.clear()


# ======================================================================= NSCursor
@_cls_new("NSCursor", *NAMED)
def _named(R, cls, sel):
    R.ret(named(R, sel))


@_cls_new("NSCursor", "columnResizeCursorInDirections:", "rowResizeCursorInDirections:", "frameResizeCursorFromPosition:inDirections:")
def _resizing(R, cls, sel):
    across = sel[0] == "c" or sel[0] == "f" and R.x(2) in (2, 8)          # (from the left or the right edge)
    R.ret(named(R, "resizeLeftRightCursor" if across else "resizeUpDownCursor"))


@_cls_new("NSCursor", "currentCursor", "currentSystemCursor")
def _current(R, cls, sel):
    R.ret(pointer(R).now or named(R, "arrowCursor"))


@_cls_new("NSCursor", "hide", "unhide", "setHiddenUntilMouseMoves:")
def _hide(R, cls, sel):
    p = pointer(R)
    if sel == "hide":
        p.hidden += 1
    elif sel == "unhide":
        p.hidden = max(0, p.hidden - 1)
    else:
        p.till_moved = bool(R.x(2) & 0xFF)
    show(R)


def _set(R: Runtime, cursor: int) -> None:
    p = pointer(R)
    if p.now != cursor:
        p.now = cursor
        show(R)


@_cls_new("NSCursor", "pop")
def _pop_current(R, cls, sel):
    p = pointer(R)
    if p.pushed:
        _set(R, p.pushed.pop())


@method("NSCursor", "set", "push", "pop", "mouseEntered:", "mouseExited:", "setOnMouseEntered:", "setOnMouseExited:")
def _use(R, obj, sel):
    p = pointer(R)
    if sel == "pop":
        return _pop_current(R, obj, sel)
    if sel.startswith("setOn"):
        R.state[(sel[3:-1], obj)] = bool(R.x(2) & 0xFF)
        return
    if sel == "push":
        p.pushed.append(p.now or named(R, "arrowCursor"))
    if sel in ("set", "push") or R.state.get(("On" + sel[0].upper() + sel[1:-1], obj)):
        _set(R, obj)


@method("NSCursor", "initWithImage:hotSpot:", "initWithImage:foregroundColorHint:backgroundColorHint:hotSpot:")
def _init(R, obj, sel):
    if not R.x(2):
        _raise(R, "NSInvalidArgumentException", "-[NSCursor initWithImage:hotSpot:]: the image is nil")
    R.state[obj] = ("image", R.send(R.x(2), "retain"), R.d(0), R.d(1))
    R.ret(obj)


@method("NSCursor", "image")
def _image(R, obj, sel):
    st = R.state.get(obj)
    R.ret(st[1] if isinstance(st, tuple) else 0)


@method("NSCursor", "hotSpot")
def _hot_spot(R, obj, sel):
    st = R.state.get(obj)
    R.ret_d(*(st[2:] if isinstance(st, tuple) else (0.0, 0.0)))


def picture(R: Runtime, cursor: tuple) -> Optional[tuple]:
    """A program's own pointer: (width, height, RGBA, and the point in it that points)."""
    from .appkit_extras import image_rgba

    found = image_rgba(R, cursor[1])
    if found is None:
        return None
    w, h, rgba = found
    pw = R.send(cursor[1], "size", float_result=True)
    scale = w / pw if pw else 1.0                          # (its pixels may be finer than its points)
    return w, h, bytes(rgba), min(w - 1, max(0, int(cursor[2] * scale))), min(h - 1, max(0, int(cursor[3] * scale)))


# ======================================================================= tool tips
def _tip_of(R: Runtime, hit: int, loc: tuple) -> Tuple[object, str]:
    cur = hit
    while cur:
        for i, (rect, owner, data) in enumerate(R.state.get(("tool-tip-rects", cur), ())):
            x, y = from_window(R, cur, *loc)
            if rect[0] <= x < rect[0] + rect[2] and rect[1] <= y < rect[1] + rect[3]:
                sel = "view:stringForToolTip:point:userData:"
                text = R.send(owner, sel, cur, i + 1, data, fargs=(x, y)) if R.responds(owner, sel) else R.send(owner, "description")
                return (cur, i), py_str(R, text) if text else ""
        text = R.send(cur, "toolTip")
        if text:
            return cur, py_str(R, text)
        cur = view(R, cur).superview
    return None, ""


def rest(R: Runtime, w, hit: int, loc: tuple) -> None:
    """The pointer is there now: what it says of itself shows when it stays."""
    p, backend = pointer(R), appkit.app_state(R).backend
    tip = _tip_of(R, hit, loc)
    if tip == p.tip or backend is None:
        return
    away(R)
    p.tip = tip
    if tip[1]:
        def appear() -> None:
            p.timer, p.tip_shows = None, True
            backend.show_tip(w, tip[1])
        p.timer = backend.after(REST, appear)


def left(R: Runtime) -> None:
    """The pointer is over none of the program's windows any more."""
    away(R)
    pointer(R).tip = (None, "")


def away(R: Runtime) -> None:
    """A click, a key, or the pointer went elsewhere."""
    p, backend = R.data_cells.get("pointer"), appkit.app_state(R).backend
    if p is None or backend is None:
        return
    if p.timer is not None:
        backend.cancel(p.timer)
        p.timer = None
    if p.tip_shows:
        p.tip_shows = False
        backend.hide_tip()


@method("NSView", "addToolTipRect:owner:userData:")
def _add_tip(R, obj, sel):
    tips = R.state.setdefault(("tool-tip-rects", obj), [])
    tips.append((tuple(R.d(i) for i in range(4)), R.x(2), R.x(3)))
    R.ret(len(tips))


@method("NSView", "removeToolTip:")
def _remove_tip(R, obj, sel):
    tips = R.state.get(("tool-tip-rects", obj), [])
    if 0 < R.x(2) <= len(tips):
        tips[R.x(2) - 1] = ((0.0,) * 4, 0, 0)              # (the others keep their numbers)


@method("NSView", "removeAllToolTips")
def _remove_tips(R, obj, sel):
    R.state.pop(("tool-tip-rects", obj), None)


def described(R: Runtime) -> str:
    """For scripts: what the pointer looks like now, and the tip that belongs to where it is."""
    p = pointer(R)
    st = "hidden" if p.hidden or p.till_moved else R.state.get(p.now, "arrow")
    return f"{st if isinstance(st, str) else 'image'} {p.tip[1]!r}"


__all__ = ["away", "described", "moved", "picture", "pointer"]

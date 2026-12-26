"""Scrolling: NSScrollView, NSClipView, NSScroller, ruler views, and what NSView offers for it.

A clip view shows part of its document view: its bounds origin (ViewState.origin) is how far it has scrolled.
The scroll view places the clip view, the scrollers and a table's header inside its frame (-tile), and scrollers
and wheel move the clip view through -scrollToPoint:, so classes that override that hear about it.
"""

from __future__ import annotations

from typing import Optional

from . import appkit
from .appkit import gui, view, window
from .appkit_extras import APPKIT_MODULES, FRAME_HOOKS, _color_rgba, bag_value, from_window, to_window
from .foundation import method, post_notification
from .foundation_collections import _cls_new
from .objc import Runtime, host_class

APPKIT_MODULES.add("appkit_scroll")
for _n, _s in (("NSRulerView", "NSView"), ("NSRulerMarker", "NSObject")):
    host_class(_n, _s)

BAR = 15.0
WHITE = (1.0, 1.0, 1.0, 1.0)


class ScrollState:
    def __init__(self):
        self.clip = self.vertical = self.horizontal = 0
        self.has_vertical = self.has_horizontal = False
        self.autohides = False
        self.border = 0
        self.header_clip = self.corner = 0
        self.rulers = {"h": 0, "v": 0}
        self.has_ruler = {"h": False, "v": False}
        self.rulers_visible = False
        self.insets = (0.0, 0.0, 0.0, 0.0)      # top left bottom right
        self.tiling = False


def scroll_state(R: Runtime, obj: int) -> ScrollState:
    st = R.state.get(("scroll", obj))
    if st is None:
        st = R.state[("scroll", obj)] = ScrollState()
        v = view(R, obj)
        v.kind, v.flipped, v.clips = "scroll", True, True
    return st


def _bar(R: Runtime, obj: int, st: ScrollState, which: str) -> int:
    bar = getattr(st, which)
    if not bar:
        size = (BAR, 100.0) if which == "vertical" else (100.0, BAR)
        bar = R.send(R.send(R.host("NSScroller").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, *size))
        _adopt_bar(R, obj, st, which, bar)
    return bar


def _adopt_bar(R: Runtime, obj: int, st: ScrollState, which: str, bar: int) -> None:
    old = getattr(st, which)
    setattr(st, which, bar)
    if old and old != bar:
        R.send(old, "removeFromSuperview")
    if not bar:
        return
    v = view(R, bar)
    v.kind = "scroller"
    if v.superview != obj:
        R.send(obj, "addSubview:", bar, cls=R.host("NSView"))
    if not v.action:
        v.target, v.action = obj, "_doScroller:"


def document(R: Runtime, clip: int) -> int:
    return R.state.get(("document", clip), 0)


def scroll_view_of(R: Runtime, obj: int) -> int:
    cur = view(R, obj).superview
    while cur and not R.is_kind(cur, "NSScrollView"):
        cur = view(R, cur).superview
    return cur


# ======================================================================= NSScrollView

@method("NSScrollView", "initWithFrame:")
def _scroll_init(R, obj, sel):
    R.ret(R.send(obj, "initWithFrame:", fargs=tuple(R.d(i) for i in range(4)), cls=R.host("NSView")))
    st = scroll_state(R, obj)
    if not st.clip:
        clip = R.send(R.send(R.host("NSClipView").addr, "alloc"), "initWithFrame:", fargs=view(R, obj).frame)
        R.send(obj, "setContentView:", clip)


@method("NSScrollView", "initWithCoder:")
def _scroll_init_coder(R, obj, sel):
    from .nib import _arch
    from .nibarchive import ObjectRef

    coder = R.x(2)
    R.ret(R.send(obj, "initWithCoder:", coder, cls=R.host("NSView")))
    arch = _arch(R, coder)
    a, st = arch.arch, scroll_state(R, obj)
    flags = int(a.get("NSsFlags") or 0)
    st.border = flags & 3
    st.has_vertical, st.has_horizontal = bool(flags & 0x10), bool(flags & 0x20)
    st.autohides = bool(flags & 0x200)

    def part(key):
        ref = a.get(key)
        return arch.loader.decode(ref.index) if isinstance(ref, ObjectRef) else 0
    clip = part("NSContentView")
    if clip:
        _set_clip(R, obj, st, clip)
    for which, key in (("vertical", "NSVScroller"), ("horizontal", "NSHScroller")):
        bar = part(key)
        if bar:
            _adopt_bar(R, obj, st, which, bar)
    st.header_clip = part("NSHeaderClipView")
    st.corner = part("NSCornerView")
    tile(R, obj)


def _set_clip(R: Runtime, obj: int, st: ScrollState, clip: int) -> None:
    old = st.clip
    if old == clip:
        return
    st.clip = clip
    if old:
        R.send(old, "removeFromSuperview")
    if clip:
        clip_state(R, clip)
        if view(R, clip).superview != obj:
            R.send(obj, "addSubview:", clip, cls=R.host("NSView"))


@method("NSScrollView", "setContentView:")
def _scroll_set_clip(R, obj, sel):
    _set_clip(R, obj, scroll_state(R, obj), R.x(2))
    R.send(obj, "tile")


@method("NSScrollView", "contentView")
def _scroll_clip(R, obj, sel):
    R.ret(scroll_state(R, obj).clip)


@method("NSScrollView", "setDocumentView:")
def _scroll_set_document(R, obj, sel):
    st = scroll_state(R, obj)
    if st.clip:
        R.send(st.clip, "setDocumentView:", R.x(2))
    R.send(obj, "tile")


@method("NSScrollView", "documentView")
def _scroll_document(R, obj, sel):
    R.ret(document(R, scroll_state(R, obj).clip))


@method("NSScrollView", "documentVisibleRect")
def _scroll_visible(R, obj, sel):
    st = scroll_state(R, obj)
    R.ret_d(*_visible(R, st.clip) if st.clip else (0.0,) * 4)


@method("NSScrollView", "contentSize")
def _scroll_content_size(R, obj, sel):
    st = scroll_state(R, obj)
    R.ret_d(*view(R, st.clip).frame[2:] if st.clip else (0.0, 0.0))


@method("NSScrollView", "setHasVerticalScroller:", "setHasHorizontalScroller:", "setAutohidesScrollers:",
        "setBorderType:", "setHasVerticalRuler:", "setHasHorizontalRuler:", "setRulersVisible:")
def _scroll_configure(R, obj, sel):
    st, x = scroll_state(R, obj), R.x(2)
    on = bool(x & 0xFF)
    if sel == "setBorderType:":
        st.border = x & 3
    elif sel == "setHasVerticalScroller:":
        st.has_vertical = on
    elif sel == "setHasHorizontalScroller:":
        st.has_horizontal = on
    elif sel == "setAutohidesScrollers:":
        st.autohides = on
    elif sel == "setRulersVisible:":
        st.rulers_visible = on
    else:
        which = "v" if "Vertical" in sel else "h"
        st.has_ruler[which] = on
        if on and not st.rulers[which]:
            st.rulers[which] = _new_ruler(R, obj, which)
    R.send(obj, "tile")


@method("NSScrollView", "hasVerticalScroller", "hasHorizontalScroller", "autohidesScrollers", "borderType",
        "hasVerticalRuler", "hasHorizontalRuler", "rulersVisible", "scrollerStyle", "findBarPosition",
        "usesPredominantAxisScrolling", "scrollerKnobStyle", "automaticallyAdjustsContentInsets",
        "allowsMagnification", "isFindBarVisible")
def _scroll_answers(R, obj, sel):
    st = scroll_state(R, obj)
    R.ret(int({"hasVerticalScroller": st.has_vertical, "hasHorizontalScroller": st.has_horizontal,
               "autohidesScrollers": st.autohides, "borderType": st.border, "hasVerticalRuler": st.has_ruler["v"],
               "hasHorizontalRuler": st.has_ruler["h"], "rulersVisible": st.rulers_visible,
               "usesPredominantAxisScrolling": 1, "automaticallyAdjustsContentInsets": 1}.get(
                   sel, bag_value(R, obj, sel[2:3].lower() + sel[3:] if sel.startswith("is") else sel))))


@method("NSScrollView", "verticalScroller", "horizontalScroller")
def _scroll_scroller(R, obj, sel):
    st = scroll_state(R, obj)
    which = sel[:-len("Scroller")]
    R.ret(_bar(R, obj, st, which) if getattr(st, "has_" + which) else getattr(st, which))


@method("NSScrollView", "setVerticalScroller:", "setHorizontalScroller:")
def _scroll_set_scroller(R, obj, sel):
    _adopt_bar(R, obj, scroll_state(R, obj), "vertical" if "Vertical" in sel else "horizontal", R.x(2))
    R.send(obj, "tile")


@method("NSScrollView", "setContentInsets:")
def _scroll_set_insets(R, obj, sel):
    scroll_state(R, obj).insets = tuple(R.d(i) for i in range(4))


@method("NSScrollView", "contentInsets")
def _scroll_insets(R, obj, sel):
    R.ret_d(*scroll_state(R, obj).insets)


@method("NSScrollView", "backgroundColor", "drawsBackground", "setBackgroundColor:", "setDrawsBackground:",
        "documentCursor", "setDocumentCursor:")
def _scroll_background(R, obj, sel):
    clip = scroll_state(R, obj).clip
    R.ret(R.send(clip, sel, R.x(2)) if clip else 0)


@method("NSScrollView", "verticalLineScroll", "horizontalLineScroll", "lineScroll", "verticalPageScroll",
        "horizontalPageScroll", "pageScroll", "magnification", "minMagnification", "maxMagnification")
def _scroll_steps(R, obj, sel):
    bag = R.state.get(("props", obj), {})
    for key in (sel, "lineScroll" if "Line" in sel else "pageScroll" if "Page" in sel else sel):
        if key in bag:
            return R.ret_d(bag[key][1])
    R.ret_d(1.0 if sel.endswith("agnification") else 10.0)


@method("NSScrollView", "flashScrollers", "setScrollerStyle:", "setFindBarPosition:", "setFindBarView:",
        "setScrollerInsets:", "setMagnification:centeredAtPoint:", "magnifyToFitRect:")
def _scroll_nothing(R, obj, sel):
    pass


def _header_height(R: Runtime, doc: int) -> float:
    header = R.send(doc, "headerView") if doc and R.is_kind(doc, "NSTableView") else 0
    return view(R, header).frame[3] if header and not view(R, header).hidden else 0.0


def tile(R: Runtime, obj: int) -> None:
    """Place the clip view, scrollers, rulers and table header inside the scroll view."""
    st, v = scroll_state(R, obj), view(R, obj)
    if st.tiling or not st.clip:
        return
    st.tiling = True
    try:
        b = 1.0 if st.border else 0.0
        doc = document(R, st.clip)
        x, y, w, h = b, b, max(0.0, v.frame[2] - 2 * b), max(0.0, v.frame[3] - 2 * b)
        top = _header_height(R, doc)
        for which in ("h", "v"):
            r = st.rulers[which]
            if not r:
                continue
            shown = st.rulers_visible and st.has_ruler[which]
            R.send(r, "setHidden:", 0 if shown else 1)
            if not shown:
                continue
            thick = R.send(r, "requiredThickness", float_result=True)
            if which == "h":
                R.send(r, "setFrame:", fargs=(x, y, w, thick))
                y, h = y + thick, h - thick
            else:
                R.send(r, "setFrame:", fargs=(x, y, thick, h))
                x, w = x + thick, w - thick
        dw, dh = view(R, doc).frame[2:] if doc else (0.0, 0.0)
        show_v, show_h = st.has_vertical, st.has_horizontal
        if st.autohides:
            tables = doc and R.is_kind(doc, "NSTableView")
            if tables:                                  # a table fills its clip view: ask for its real size
                from .appkit_table import natural_size

                dw, dh = natural_size(R, doc)
            elif doc and R.is_kind(doc, "NSCollectionView"):
                from .appkit_collection import natural_size as natural

                dw, dh = natural(R, doc)
            show_v = st.has_vertical and dh > h - top + 0.5
            show_h = st.has_horizontal and dw > w - (BAR if show_v else 0) + 0.5
            show_v = st.has_vertical and dh > h - top - (BAR if show_h else 0) + 0.5
        cw, ch = w - (BAR if show_v else 0), h - top - (BAR if show_h else 0)
        if top:
            _place_header(R, obj, st, doc, (x, y, cw, top))
        R.send(st.clip, "setFrame:", fargs=(x, y + top, max(0.0, cw), max(0.0, ch)))
        for which, shown, frame in (("vertical", show_v, (x + cw, y + top, BAR, ch)),
                                    ("horizontal", show_h, (x, y + top + ch, cw, BAR))):
            if not shown and not getattr(st, which):
                continue
            bar = _bar(R, obj, st, which)
            view(R, bar).hidden = not shown
            if shown:
                R.send(bar, "setFrame:", fargs=frame)
        R.send(obj, "reflectScrolledClipView:", st.clip)
    finally:
        st.tiling = False
    appkit._changed(R, v, layout=True)


def _place_header(R: Runtime, obj: int, st: ScrollState, doc: int, frame) -> None:
    header = R.send(doc, "headerView")
    if not st.header_clip or view(R, header).superview != st.header_clip:
        clip = st.header_clip
        if not clip:
            clip = st.header_clip = R.send(R.send(R.host("NSClipView").addr, "alloc"), "initWithFrame:", fargs=frame)
            clip_state(R, clip)
        R.send(clip, "setDocumentView:", header)
    if view(R, st.header_clip).superview != obj:
        R.send(obj, "addSubview:", st.header_clip, cls=R.host("NSView"))
    R.send(st.header_clip, "setFrame:", fargs=frame)
    width = max(frame[2], view(R, doc).frame[2])
    if view(R, header).frame != (0.0, 0.0, width, frame[3]):
        R.send(header, "setFrame:", fargs=(0.0, 0.0, width, frame[3]))
    view(R, st.header_clip).origin = (view(R, st.clip).origin[0], 0.0)


@method("NSScrollView", "tile")
def _scroll_tile(R, obj, sel):
    tile(R, obj)


@method("NSScrollView", "reflectScrolledClipView:")
def _scroll_reflect(R, obj, sel):
    st = scroll_state(R, obj)
    clip = st.clip
    if not clip or R.x(2) not in (0, clip):
        return
    cv = view(R, clip)
    x, y, dw, dh = _document_rect(R, clip)
    for which, at, total, shown, low in (("vertical", cv.origin[1], dh, cv.frame[3], y),
                                         ("horizontal", cv.origin[0], dw, cv.frame[2], x)):
        bar = getattr(st, which)
        if not bar:
            continue
        bv = view(R, bar)
        room = total - shown
        value = max(0.0, min(1.0, (at - low) / room)) if room > 0.5 else 0.0
        if which == "vertical" and not cv.flipped and room > 0.5:
            value = 1.0 - value
        bv.value = value
        R.state[("knob", bar)] = min(1.0, shown / total) if total > 0 else 1.0
        bv.enabled = room > 0.5
        appkit._changed(R, bv)
    if st.header_clip and view(R, st.header_clip).origin[0] != cv.origin[0]:
        view(R, st.header_clip).origin = (cv.origin[0], 0.0)
        appkit._changed(R, view(R, st.header_clip), layout=True)
    for r in st.rulers.values():
        if r:
            appkit._changed(R, view(R, r))


@method("NSScrollView", "scrollWheel:")
def _scroll_wheel(R, obj, sel):
    from .appkit_events import _info

    st, e = scroll_state(R, obj), _info(R, R.x(2))
    if not st.clip:
        return
    cv = view(R, st.clip)
    line = max(16.0, R.state.get(("props", obj), {}).get("lineScroll", (0, 0.0))[1])
    dx, dy = -e.get("dx", 0.0) * line, -e.get("dy", 0.0) * line * (1 if cv.flipped else -1)
    before = cv.origin
    scroll_to(R, st.clip, cv.origin[0] + dx, cv.origin[1] + dy)
    if cv.origin == before:                         # nothing left to scroll here: an outer scroll view may
        up = R.send(obj, "nextResponder")
        if up and R.responds(up, "scrollWheel:"):
            R.send(up, "scrollWheel:", R.x(2))


def _page(R: Runtime, st: ScrollState, pages: float = 0.0, lines: float = 0.0, across: bool = False) -> None:
    cv = view(R, st.clip)
    size = cv.frame[2] if across else cv.frame[3]
    by = pages * max(size * 0.5, size - 10.0) + lines * 16.0
    if across:
        return scroll_to(R, st.clip, cv.origin[0] + by, cv.origin[1])
    scroll_to(R, st.clip, cv.origin[0], cv.origin[1] + (by if cv.flipped else -by))


@method("NSScrollView", "scrollPageUp:", "scrollPageDown:", "scrollLineUp:", "scrollLineDown:", "pageUp:", "pageDown:")
def _scroll_command(R, obj, sel):
    amount = -1.0 if "Up" in sel else 1.0
    st = scroll_state(R, obj)
    if st.clip:
        _page(R, st, lines=amount) if "Line" in sel else _page(R, st, pages=amount)


@method("NSScrollView", "scrollToBeginningOfDocument:", "scrollToEndOfDocument:")
def _scroll_ends(R, obj, sel):
    clip = scroll_state(R, obj).clip
    if clip:
        cv, (_x, y, _w, h) = view(R, clip), _document_rect(R, clip)
        scroll_to(R, clip, cv.origin[0], y if ("Beginning" in sel) == cv.flipped else y + h - cv.frame[3])


@method("NSScrollView", "keyDown:")
def _scroll_key(R, obj, sel):
    from .appkit_events import _info

    key = _info(R, R.x(2)).get("plain", "")
    command = {"\uf72c": "scrollPageUp:", "\uf72d": "scrollPageDown:", "\uf729": "scrollToBeginningOfDocument:",
               "\uf72b": "scrollToEndOfDocument:", "\uf700": "scrollLineUp:", "\uf701": "scrollLineDown:"}.get(key)
    if command:
        return R.send(obj, command, 0)
    R.send(obj, "keyDown:", R.x(2), cls=R.host("NSView"))


@method("NSScrollView", "_doScroller:")
def _scroll_do_scroller(R, obj, sel):
    """A scroller was moved by the user."""
    st, bar = scroll_state(R, obj), R.x(2)
    if not st.clip:
        return
    part = R.send(bar, "hitPart")
    across = bar == st.horizontal
    if part in (1, 3):
        return _page(R, st, pages=-1.0 if part == 1 else 1.0, across=across)
    cv, (x, y, w, h) = view(R, st.clip), _document_rect(R, st.clip)
    t = view(R, bar).value
    if across:
        return scroll_to(R, st.clip, x + t * (w - cv.frame[2]), cv.origin[1])
    scroll_to(R, st.clip, cv.origin[0], y + (t if cv.flipped else 1 - t) * (h - cv.frame[3]))


def _sizes(R: Runtime, sel: str, w: float, h: float, has_h: bool, has_v: bool, border: int, sign: int):
    b = 2.0 if border else 0.0
    return w + sign * (b + (BAR if has_v else 0)), h + sign * (b + (BAR if has_h else 0))


@_cls_new("NSScrollView", "frameSizeForContentSize:horizontalScrollerClass:verticalScrollerClass:borderType:"
          "controlSize:scrollerStyle:",
          "contentSizeForFrameSize:horizontalScrollerClass:verticalScrollerClass:borderType:controlSize:scrollerStyle:",
          "frameSizeForContentSize:hasHorizontalScroller:hasVerticalScroller:borderType:",
          "contentSizeForFrameSize:hasHorizontalScroller:hasVerticalScroller:borderType:")
def _scroll_sizes(R, cls, sel):
    has_h, has_v = (bool(R.x(2)), bool(R.x(3))) if "Class" in sel else (bool(R.x(2) & 0xFF), bool(R.x(3) & 0xFF))
    if "Style" in sel and R.x(6) == 1:                  # overlay scrollers take no room
        has_h = has_v = False
    w, h = _sizes(R, sel, R.d(0), R.d(1), has_h, has_v, R.x(4), 1 if sel.startswith("frame") else -1)
    R.ret_d(max(0.0, w), max(0.0, h))


# ======================================================================= NSClipView

def clip_state(R: Runtime, obj: int) -> None:
    v = view(R, obj)
    v.clips = True
    if v.kind == "view":
        v.kind = "clip"


def _document_rect(R: Runtime, clip: int):
    """The document's rectangle, at least as large as what shows."""
    doc, cv = document(R, clip), view(R, clip)
    x, y, w, h = view(R, doc).frame if doc else (0.0, 0.0, 0.0, 0.0)
    return x, y, max(w, cv.frame[2]), max(h, cv.frame[3])


def _visible(R: Runtime, clip: int):
    cv, doc = view(R, clip), document(R, clip)
    fx, fy = view(R, doc).frame[:2] if doc else (0.0, 0.0)
    return cv.origin[0] - fx, cv.origin[1] - fy, cv.frame[2], cv.frame[3]


def _constrain(R: Runtime, clip: int, x: float, y: float):
    dx, dy, dw, dh = _document_rect(R, clip)
    cw, ch = view(R, clip).frame[2:]
    return max(dx, min(x, dx + dw - cw)), max(dy, min(y, dy + dh - ch))


def scroll_to(R: Runtime, clip: int, x: float, y: float) -> None:
    """Scroll a clip view as the user does: constrained, through -scrollToPoint:."""
    cv = view(R, clip)
    found = R.lookup(R.class_of(clip), "constrainBoundsRect:")
    if found and found[0] == "guest":
        x, y = R.send(clip, "constrainBoundsRect:", fargs=(x, y, cv.frame[2], cv.frame[3]), full=True)[2][:2]
    else:
        x, y = _constrain(R, clip, x, y)
    x, y = float(round(x)), float(round(y))
    if (x, y) != cv.origin:
        R.send(clip, "scrollToPoint:", fargs=(x, y))


@method("NSClipView", "initWithFrame:")
def _clip_init(R, obj, sel):
    R.ret(R.send(obj, "initWithFrame:", fargs=tuple(R.d(i) for i in range(4)), cls=R.host("NSView")))
    clip_state(R, obj)


@method("NSClipView", "initWithCoder:")
def _clip_init_coder(R, obj, sel):
    from .nib import _arch, parse_rect
    from .nibarchive import ObjectRef

    coder = R.x(2)
    R.ret(R.send(obj, "initWithCoder:", coder, cls=R.host("NSView")))
    clip_state(R, obj)
    arch = _arch(R, coder)
    a = arch.arch
    doc = a.get("NSDocView")
    if isinstance(doc, ObjectRef):
        R.send(obj, "setDocumentView:", arch.loader.decode(doc.index))
    bag = R.state.setdefault(("props", obj), {})
    if isinstance(a.get("NSBGColor"), ObjectRef):
        bag["backgroundColor"] = (arch.loader.decode(a.get("NSBGColor").index), 0.0)
    bag["drawsBackground"] = (1 if int(a.get("NScvFlags") or 0) & 4 else 0, 0.0)
    if a.get("NSBounds") is not None and view(R, obj).flipped:
        bx, by, _w, _h = parse_rect(arch.loader.text(a.get("NSBounds")))
        view(R, obj).origin = (max(0.0, bx), max(0.0, by))


@method("NSClipView", "setDocumentView:")
def _clip_set_document(R, obj, sel):
    old, doc = document(R, obj), R.x(2)
    if old == doc:
        return
    R.state[("document", obj)] = doc
    if old:
        R.send(old, "removeFromSuperview")
    v = view(R, obj)
    if doc:
        v.flipped = bool(R.send(doc, "isFlipped") & 0xFF)
        if view(R, doc).superview != obj:
            R.send(obj, "addSubview:", doc, cls=R.host("NSView"))
    v.origin = view(R, doc).frame[:2] if doc else (0.0, 0.0)
    if doc and not v.flipped:                            # an unflipped document starts out at its end on a Mac too
        v.origin = _constrain(R, obj, *v.origin)
    _content_changed(R, obj)


@method("NSClipView", "documentView")
def _clip_document(R, obj, sel):
    R.ret(document(R, obj))


@method("NSClipView", "documentRect")
def _clip_document_rect(R, obj, sel):
    R.ret_d(*_document_rect(R, obj))


@method("NSClipView", "documentVisibleRect")
def _clip_visible(R, obj, sel):
    R.ret_d(*_visible(R, obj))


@method("NSClipView", "constrainScrollPoint:")
def _clip_constrain(R, obj, sel):
    R.ret_d(*_constrain(R, obj, R.d(0), R.d(1)))


@method("NSClipView", "constrainBoundsRect:")
def _clip_constrain_rect(R, obj, sel):
    w, h = R.d(2), R.d(3)
    R.ret_d(*_constrain(R, obj, R.d(0), R.d(1)), w, h)


@method("NSClipView", "scrollToPoint:")
def _clip_scroll_to(R, obj, sel):
    R.send(obj, "setBoundsOrigin:", fargs=(R.d(0), R.d(1)))


@method("NSClipView", "setBackgroundColor:", "setDrawsBackground:")
def _clip_set_background(R, obj, sel):
    key = "backgroundColor" if "Color" in sel else "drawsBackground"
    R.state.setdefault(("props", obj), {})[key] = (R.x(2), 0.0)
    appkit._changed(R, view(R, obj))


@method("NSClipView", "backgroundColor")
def _clip_background(R, obj, sel):
    R.ret(bag_value(R, obj, "backgroundColor") or appkit._color(R, WHITE))


@method("NSClipView", "drawsBackground")
def _clip_draws(R, obj, sel):
    R.ret(bag_value(R, obj, "drawsBackground", 1) & 0xFF)


@method("NSClipView", "copiesOnScroll", "automaticallyAdjustsContentInsets")
def _clip_yes(R, obj, sel):
    R.ret(1)


def _content_changed(R: Runtime, clip: int) -> None:
    """The document (or its size) changed: scroll bars and scroll position follow."""
    parent = view(R, clip).superview
    if parent and R.is_kind(parent, "NSScrollView") and scroll_state(R, parent).clip == clip:
        if scroll_state(R, parent).tiling:
            return
        R.send(parent, "tile")
    cv = view(R, clip)
    at = _constrain(R, clip, *cv.origin)
    if at != cv.origin:
        scroll_to(R, clip, *at)


def _frame_changed(R: Runtime, v, old) -> None:
    """Called for every view whose frame changed (see FRAME_HOOKS)."""
    if v.kind == "scroll" or ("scroll", v.obj) in R.state:
        if v.frame[2:] != tuple(old[2:]):
            R.send(v.obj, "tile")
    elif v.superview and document(R, v.superview) == v.obj:
        _content_changed(R, v.superview)
    elif v.clips and v.frame[2:] != tuple(old[2:]) and document(R, v.obj):
        _content_changed(R, v.obj)


FRAME_HOOKS.append(_frame_changed)


# ======================================================================= what every view can do

def _set_origin(R: Runtime, obj: int, x: float, y: float) -> None:
    v = view(R, obj)
    if (x, y) == v.origin:
        return
    v.origin = (x, y)
    w = window(R, v.window) if v.window else None
    if w is not None and w.native is not None:
        gui(R).update_view(w, v, layout=True)
    if document(R, obj):
        from .appkit_table import scrolled

        if ("table", document(R, obj)) in R.state:
            scrolled(R, document(R, obj))
        elif ("collection", document(R, obj)) in R.state:
            from .appkit_collection import scrolled as moved

            moved(R, document(R, obj))
        if v.superview and R.is_kind(v.superview, "NSScrollView"):
            R.send(v.superview, "reflectScrolledClipView:", obj)
    if bag_value(R, obj, "postsBoundsChangedNotifications", 1) & 0xFF:
        post_notification(R, "NSViewBoundsDidChangeNotification", obj)


@method("NSView", "setBoundsOrigin:", "setBounds:")
def _view_set_bounds_origin(R, obj, sel):
    _set_origin(R, obj, R.d(0), R.d(1))


@method("NSView", "translateOriginToPoint:")
def _view_translate(R, obj, sel):
    ox, oy = view(R, obj).origin
    _set_origin(R, obj, ox - R.d(0), oy - R.d(1))


@method("NSView", "setPostsBoundsChangedNotifications:", "setPostsFrameChangedNotifications:")
def _view_posts(R, obj, sel):
    R.state.setdefault(("props", obj), {})[sel[3].lower() + sel[4:-1]] = (R.x(2) & 0xFF, 0.0)


def _clip_above(R: Runtime, obj: int) -> int:
    cur = view(R, obj).superview
    while cur and not document(R, cur):
        cur = view(R, cur).superview
    return cur


def _convert(R: Runtime, src: int, dst: int, rect):
    x0, y0 = from_window(R, dst, *to_window(R, src, rect[0], rect[1]))
    x1, y1 = from_window(R, dst, *to_window(R, src, rect[0] + rect[2], rect[1] + rect[3]))
    return min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)


def scroll_rect(R: Runtime, obj: int, rect) -> bool:
    """Scroll as little as needed to bring rect (in obj's coordinates) into view."""
    clip = _clip_above(R, obj)
    if not clip:
        return False
    cv = view(R, clip)
    x, y, w, h = _convert(R, obj, clip, rect)

    def nearest(at, size, start, length):
        if start < at:
            return start
        if start + length > at + size:
            return start if length > size else start + length - size
        return at
    before = cv.origin
    scroll_to(R, clip, nearest(cv.origin[0], cv.frame[2], x, w), nearest(cv.origin[1], cv.frame[3], y, h))
    return cv.origin != before


@method("NSView", "scrollRectToVisible:")
def _view_scroll_rect(R, obj, sel):
    R.ret(1 if scroll_rect(R, obj, tuple(R.d(i) for i in range(4))) else 0)


@method("NSView", "scrollPoint:")
def _view_scroll_point(R, obj, sel):
    clip = _clip_above(R, obj)
    if clip:
        x, y, _w, _h = _convert(R, obj, clip, (R.d(0), R.d(1), 0.0, 0.0))
        scroll_to(R, clip, x, y)


@method("NSView", "autoscroll:")
def _view_autoscroll(R, obj, sel):
    from .appkit_events import _info

    clip = _clip_above(R, obj)
    if not clip:
        return R.ret(0)
    cv = view(R, clip)
    x, y = from_window(R, clip, *_info(R, R.x(2)).get("location", (0.0, 0.0)))
    before = cv.origin
    dx = min(0.0, x - cv.origin[0]) + max(0.0, x - cv.origin[0] - cv.frame[2])
    dy = min(0.0, y - cv.origin[1]) + max(0.0, y - cv.origin[1] - cv.frame[3])
    if dx or dy:
        scroll_to(R, clip, cv.origin[0] + dx, cv.origin[1] + dy)
    R.ret(1 if cv.origin != before else 0)


# ======================================================================= NSScroller

@method("NSScroller", "initWithFrame:", "initWithCoder:")
def _scroller_init(R, obj, sel):
    args = (R.x(2),) if sel == "initWithCoder:" else ()
    fargs = () if args else tuple(R.d(i) for i in range(4))
    R.ret(R.send(obj, sel, *args, fargs=fargs, cls=R.host("NSControl")))
    v = view(R, obj)
    v.kind = "scroller"
    if sel == "initWithCoder:":
        v.enabled = True


@method("NSScroller", "knobProportion")
def _scroller_knob(R, obj, sel):
    R.ret_d(R.state.get(("knob", obj), 1.0))


@method("NSScroller", "setKnobProportion:")
def _scroller_set_knob(R, obj, sel):
    R.state[("knob", obj)] = max(0.0, min(1.0, R.d(0)))
    appkit._changed(R, view(R, obj))


@method("NSScroller", "setFloatValue:knobProportion:")
def _scroller_set_both(R, obj, sel):
    view(R, obj).value = R.f(0)
    R.state[("knob", obj)] = max(0.0, min(1.0, R.d(1)))
    appkit._changed(R, view(R, obj))


@method("NSScroller", "doubleValue", "floatValue")
def _scroller_value(R, obj, sel):
    R.result(sel, view(R, obj).value)


@method("NSScroller", "setDoubleValue:", "setFloatValue:")
def _scroller_set_value(R, obj, sel):
    v = view(R, obj)
    v.value = max(0.0, min(1.0, R.f(0) if "Float" in sel else R.d(0)))
    appkit._changed(R, v)


@method("NSScroller", "hitPart")
def _scroller_hit(R, obj, sel):
    R.ret(R.state.get(("hit-part", obj), 0))


def _knob(R: Runtime, v):
    """(start, length) of the knob along the scroller, in points."""
    size = max(v.frame[2], v.frame[3])
    length = max(18.0, size * R.state.get(("knob", v.obj), 1.0))
    return (size - length) * v.value, length


@method("NSScroller", "rectForPart:")
def _scroller_part(R, obj, sel):
    v, part = view(R, obj), R.x(2)
    across = v.frame[2] > v.frame[3]
    a, n = _knob(R, v)
    if part == 2:
        return R.ret_d(*((a, 0.0, n, v.frame[3]) if across else (0.0, a, v.frame[2], n)))
    R.ret_d(*((0.0, 0.0, v.frame[2], v.frame[3]) if part == 6 else (0.0,) * 4))


@method("NSScroller", "testPart:")
def _scroller_test_part(R, obj, sel):
    v = view(R, obj)
    x, y = from_window(R, obj, R.d(0), R.d(1))
    at = x if v.frame[2] > v.frame[3] else y if v.flipped else v.frame[3] - y
    a, n = _knob(R, v)
    R.ret(1 if at < a else 3 if at > a + n else 2)


@method("NSScroller", "scrollerStyle", "controlSize", "knobStyle", "usableParts", "arrowsPosition")
def _scroller_style(R, obj, sel):
    R.ret(2 if sel == "usableParts" else bag_value(R, obj, sel))


@method("NSScroller", "drawKnob", "drawKnobSlotInRect:highlight:", "highlight:", "checkSpaceForParts",
        "drawParts", "drawArrow:highlight:")
def _scroller_draw_part(R, obj, sel):
    pass


@method("NSScroller", "mouseDown:")
def _scroller_mouse(R, obj, sel):
    from .appkit_events import DRAGGED, UP, _info, next_event

    v = view(R, obj)
    if R.state.get(("knob", obj), 1.0) >= 1.0:
        return
    across = v.frame[2] > v.frame[3]

    def at(ev):
        x, y = from_window(R, obj, *_info(R, ev)["location"])
        return x if across else y if v.flipped else v.frame[3] - y

    def tell(part):
        R.state[("hit-part", obj)] = part
        if v.action:
            appkit.perform_action(R, v.action, v.target, obj)
    pos, (start, length) = at(R.x(2)), _knob(R, v)
    if not start <= pos <= start + length:
        return tell(1 if pos < start else 3)
    grab = pos - start
    while True:
        ev = next_event(R, 1 << DRAGGED | 1 << UP, None, True)
        if not ev or _info(R, ev)["type"] == UP:
            return
        room = max(v.frame[2], v.frame[3]) - length
        v.value = max(0.0, min(1.0, (at(ev) - grab) / room)) if room > 0 else 0.0
        appkit._changed(R, v)
        tell(2)


# ======================================================================= rulers

def _new_ruler(R: Runtime, scroll: int, which: str) -> int:
    r = R.send(R.send(R.host("NSRulerView").addr, "alloc"), "initWithScrollView:orientation:", scroll,
               0 if which == "h" else 1)
    R.send(scroll, "addSubview:", r, cls=R.host("NSView"))
    return r


@method("NSScrollView", "verticalRulerView", "horizontalRulerView")
def _scroll_ruler(R, obj, sel):
    st = scroll_state(R, obj)
    which = sel[0]
    if st.has_ruler[which] and not st.rulers[which]:
        st.rulers[which] = _new_ruler(R, obj, which)
    R.ret(st.rulers[which])


@method("NSScrollView", "setVerticalRulerView:", "setHorizontalRulerView:")
def _scroll_set_ruler(R, obj, sel):
    st, which, r = scroll_state(R, obj), sel[3].lower(), R.x(2)
    old, st.rulers[which] = st.rulers[which], r
    if old and old != r:
        R.send(old, "removeFromSuperview")
    if r and view(R, r).superview != obj:
        R.send(obj, "addSubview:", r, cls=R.host("NSView"))
    R.send(obj, "tile")


@method("NSRulerView", "initWithScrollView:orientation:")
def _ruler_init(R, obj, sel):
    scroll, orientation = R.x(2), R.x(3)
    R.ret(R.send(obj, "initWithFrame:", fargs=(0.0, 0.0, 16.0, 16.0)))
    R.state[("ruler", obj)] = {"scroll": scroll, "orientation": orientation, "client": 0}
    view(R, obj).flipped = view(R, obj).flipped or bool(orientation)


def _ruler(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("ruler", obj), {"scroll": view(R, obj).superview, "orientation": 1, "client": 0})


@method("NSRulerView", "scrollView", "clientView", "orientation", "accessoryView", "markers")
def _ruler_get(R, obj, sel):
    from .foundation import new_array

    st = _ruler(R, obj)
    if sel == "clientView":
        return R.ret(st["client"] or (document(R, scroll_state(R, st["scroll"]).clip) if st["scroll"] else 0))
    R.ret(st["scroll"] if sel == "scrollView" else st["orientation"] if sel == "orientation" else
          new_array(R, []) if sel == "markers" else 0)


@method("NSRulerView", "setClientView:", "setScrollView:", "setOrientation:")
def _ruler_set(R, obj, sel):
    _ruler(R, obj)[{"setClientView:": "client", "setScrollView:": "scroll"}.get(sel, "orientation")] = R.x(2)


@method("NSRulerView", "ruleThickness", "requiredThickness", "baselineLocation", "reservedThicknessForMarkers",
        "reservedThicknessForAccessoryView", "originOffset")
def _ruler_thickness(R, obj, sel):
    rule = R.state.get(("props", obj), {}).get("ruleThickness", (0, 16.0))[1]
    if sel == "requiredThickness":
        rule = R.send(obj, "ruleThickness", float_result=True)
    R.ret_d(rule if sel in ("ruleThickness", "requiredThickness") else 0.0)


@method("NSRulerView", "setRuleThickness:")
def _ruler_set_thickness(R, obj, sel):
    R.state.setdefault(("props", obj), {})["ruleThickness"] = (0, R.d(0))
    scroll = _ruler(R, obj)["scroll"]
    if scroll:
        R.send(scroll, "tile")


@method("NSRulerView", "invalidateHashMarks", "drawHashMarksAndLabelsInRect:", "drawMarkersInRect:",
        "moveRulerlineFromLocation:toLocation:")
def _ruler_nothing(R, obj, sel):
    if sel == "invalidateHashMarks":
        appkit._changed(R, view(R, obj))


@method("NSRulerView", "drawRect:")
def _ruler_draw(R, obj, sel):
    rect = tuple(R.d(i) for i in range(4))
    R.send(obj, "drawHashMarksAndLabelsInRect:", fargs=rect)


# ======================================================================= drawing

def _draw_scroll(R, v, p) -> None:
    from .gui.draw import BORDER

    if scroll_state(R, v.obj).border:
        p.stroke_rect((0.0, 0.0, v.frame[2], v.frame[3]), BORDER, 1)


def _draw_clip(R, v, p) -> None:
    if bag_value(R, v.obj, "drawsBackground", 1) & 0xFF:
        color = bag_value(R, v.obj, "backgroundColor")
        p.fill_rect((0.0, 0.0, v.frame[2], v.frame[3]), _color_rgba(R, color) if color else WHITE)


def _draw_scroller(R, v, p) -> None:
    from .gui.draw import scroller

    knob = R.state.get(("knob", v.obj), 1.0)
    scroller(gui(R), p, (0.0, 0.0, v.frame[2], v.frame[3]), v.value * (1 - knob), knob)


appkit.HOST_DRAW.update({"scroll": _draw_scroll, "clip": _draw_clip, "scroller": _draw_scroller})


def scroll_origin(R: Runtime, obj: int) -> Optional[tuple]:
    return view(R, obj).origin if document(R, obj) else None

"""NSTextView: editing, selecting, typing attributes, undo, delegates, scrolling and drawing of laid out text.

A TextEditor is the Editor (textedit.py) of one text view; the text itself is in the NSTextStorage, the lines come
from the NSLayoutManager (appkit_textkit.py). Every change a user makes asks shouldChangeTextInRange:
replacementString: first and ends with didChangeText, so subclasses and delegates see what they see on a Mac.
"""

from __future__ import annotations

import struct
from typing import List, Optional, Tuple

from . import appkit
from .appkit import gui, view, window
from .appkit_extras import APPKIT_MODULES, FRAME_HOOKS, _color_rgba, bag_value, from_window
from .appkit_text import _pasteboard
from .appkit_textkit import FAR, _own, _set_bag, container, manager, set_container_size, used_size
from .attributed import (NOT_FOUND, AttributedText, _atext, _or_empty, attribute, attributes, entries, intern, merge,
                         new_attributed, replace_text, without)
from .foundation import method, new_array, new_number, new_string, post_notification, py_str
from .foundation_collections import _items, _new, new_dictionary
from .autolayout import settled
from .objc import _HOST_CLASSES, Runtime, host_class
from .textedit import Editor, paragraph, word_at

APPKIT_MODULES.add("appkit_textview")
for _n, _s in (("__NSTextUndo", "NSObject"), ("NSTextFinder", "NSObject")):
    if _n not in _HOST_CLASSES:
        host_class(_n, _s)

SELECTED, INACTIVE = (0.70, 0.84, 1.0, 1.0), (0.86, 0.86, 0.86, 1.0)
BLACK, WHITE = (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0)
CHARACTER, WORD, PARAGRAPH = range(3)                    # NSSelectionGranularity


class TextEditor(Editor):
    def __init__(self, R: Runtime, obj: int):
        super().__init__()
        self.R, self.obj = R, obj
        self.container = 0
        self.kept_storage = 0
        self.editable = self.selectable = self.rich = True
        self.undoes = self.field_editor = False
        self.inset = (0.0, 0.0)
        self.least, self.most = (0.0, 0.0), (FAR, FAR)
        self.grows_down, self.grows_across = True, False
        self.draws_background = True
        self.typing: Optional[int] = None        # attributes for what is typed next; None: from the text
        self.default = 0                         # attributes of an empty text view
        self.marked: Optional[Tuple[int, int]] = None
        self.changed = False                     # whether textDidBeginEditing: was sent
        self.more: List[Tuple[int, int]] = []    # further selected ranges
        self.granularity = CHARACTER
        self.backwards = False
        self.record = 0                          # the undo record typing still adds to
        self.fitting = self.stale = False
        self.adjusting = False

    # ---- the pieces
    @property
    def manager(self):
        return manager(self.R, container(self.R, self.container).manager)

    @property
    def storage(self) -> int:
        return self.manager.storage or self.kept_storage

    @property
    def content(self) -> AttributedText:
        return self.manager.text

    @property
    def text(self) -> str:
        return self.manager.text.text

    @property
    def focused(self) -> bool:
        v = view(self.R, self.obj)
        return bool(v.window) and self.R.state.get(("first-responder", v.window), 0) == self.obj

    # ---- typing attributes
    def attributes_here(self) -> int:
        if self.typing is not None:
            return self.typing
        a = self.content
        if not a.runs:
            return self.default
        at = self.start if self.start != self.end else max(0, self.start - 1)
        if self.start == self.end and at < len(a.text) and a.text[at] == "\n" and self.start < len(a.text):
            at = self.start                                  # the start of a line looks as the line does
        got = a.run_at(min(at, len(a.text) - 1))[2]
        for key in ("NSAttachment", "NSLink"):
            got = without(self.R, got, ("s", key))
        return got

    def set_typing(self, attrs: int) -> None:
        self.typing = attrs
        if not self.text:
            self.default = attrs
        self.manager.typing = attrs or self.default

    # ---- changing the text
    def replace(self, start: int, end: int, new: str) -> bool:
        return self.put(start, end, AttributedText(new, self.attributes_here()))

    def put(self, start: int, end: int, new: AttributedText) -> bool:
        """A change the user makes."""
        if not self.editable:
            self.beep()
            return False
        R, a = self.R, self.content
        loc = a.units(start)
        n = a.units(end) - loc
        if not self.allowed(loc, n, new.text):
            return False
        typing = self.attributes_here()
        self.adjusting = True
        try:
            replace_text(R, self.storage, loc, n, new)
        finally:
            self.adjusting = False
        if self.storage and not self.text:
            self.default = typing
        self.typing = None
        self._select(start + len(new.text), start + len(new.text), by_typing=True)
        self.typing = typing
        self.manager.typing = typing
        R.send(self.obj, "didChangeText")
        self.show(self.head)
        return True

    def allowed(self, loc: int, n: int, new: Optional[str]) -> bool:
        return bool(self.R.send(self.obj, "shouldChangeTextInRange:replacementString:", loc, n,
                                new_string(self.R, new) if new is not None else 0) & 0xFF)

    # ---- selection
    def select(self, start: int, end: Optional[int] = None) -> None:
        end = start if end is None else end
        n = len(self.text)
        start, end = max(0, min(start, n)), max(0, min(end, n))
        self.backwards = end < start
        self.record = 0
        lo, hi = min(start, end), max(start, end)
        a = self.content
        loc = a.units(lo)
        self.column = None
        R = self.R
        if _own(R, self.obj, "setSelectedRange:"):
            R.send(self.obj, "setSelectedRange:", loc, a.units(hi) - loc)
        else:
            R.send(self.obj, "setSelectedRange:affinity:stillSelecting:", loc, a.units(hi) - loc, 0, 0)
        self.show(self.head)

    def _select(self, start: int, end: int, more=(), by_typing: bool = False) -> None:
        """start <= end; the caret is at start when the selection was made backwards."""
        n = len(self.text)
        start, end = max(0, min(start, n)), max(0, min(end, n))
        old, before = (self.start, self.end), list(self.more)
        self.anchor, self.head = (end, start) if self.backwards and start != end else (start, end)
        self.more = list(more)
        self.column = None
        if by_typing:
            self.marked = None
        if (start, end) == old and self.more == before:
            return
        self.typing = None
        self.manager.typing = self.attributes_here()
        self.redraw()
        R, a = self.R, self.content
        loc = a.units(old[0])
        self.R.state[("old-selection", self.obj)] = (loc, a.units(old[1]) - loc)
        from .foundation_extras import new_range_value

        info = new_dictionary(R, [(new_string(R, "NSOldSelectedCharacterRange"),
                                   new_range_value(R, loc, a.units(old[1]) - loc))])
        self.tell("textViewDidChangeSelection:", "NSTextViewDidChangeSelectionNotification", info)

    def tell(self, selector: str, name: str, info: int = 0) -> None:
        """The delegate's method and the notification."""
        R, d = self.R, bag_value(self.R, self.obj, "delegate")
        if d and R.responds(d, selector):
            note = R.alloc(R.host("NSNotification"))
            R.state[note] = (new_string(R, name), self.obj, info)
            R.send(d, selector, note)
        post_notification(R, name, self.obj, info)

    # ---- lines, for the editing commands
    @property
    def lines(self):
        return self.manager.layout()

    def line_range(self, pos: int) -> Tuple[int, int]:
        p, ln = self.lines.line_at(pos)
        a, b = p.start + ln.start, p.start + ln.end
        if b > a and (self.text[b - 1] in "\n\r\u2029\u2028" or ln is not p.lines[-1]):
            b -= 2 if self.text[b - 2:b] == "\r\n" else 1
        return a, b

    def vertical(self, pos: int, lines: int) -> int:
        lay = self.lines
        x, y, h = lay.caret(pos)
        if self.column is None:
            self.column = x
        for _ in range(abs(lines)):
            p, ln = lay.line_near(y + 0.5)
            y = p.y + ln.y - 1.0 if lines < 0 else p.y + ln.y + ln.height
            if y < 0:
                return 0
            if y >= lay.height:
                return len(self.text)
        return lay.insertion_at(self.column, y + (0.5 if lines > 0 else -0.5))

    def page_lines(self) -> int:
        _x, _y, _w, h = appkit.visible_rect(self.R, view(self.R, self.obj))
        return max(1, int(h / max(8.0, self.lines.caret(self.head)[2])) - 1)

    def beep(self) -> None:
        R = self.R
        R.m.call(R.m.stub_for("_NSBeep"))

    # ---- where things are, in the view
    @property
    def corner(self) -> Tuple[float, float]:
        """Where the text container starts."""
        return self.inset

    def caret_rect(self, pos: int):
        x, y, h = self.lines.caret(pos)
        ox, oy = self.corner
        return ox + x - 0.5, oy + y, 1.0, h

    def show(self, pos: int) -> None:
        v = view(self.R, self.obj)
        if v.superview:
            a = self.content
            self.R.send(self.obj, "scrollRangeToVisible:", a.units(pos), 0)

    def redraw(self) -> None:
        self.R.send(self.obj, "setNeedsDisplay:", 1)

    # ---- the view's size
    def fit(self) -> None:
        """Make the view as large as its text needs."""
        self.stale = False
        if self.fitting or not self.container:
            return
        self.fitting = True
        try:
            R, v = self.R, view(self.R, self.obj)
            x, y, w, h = v.frame
            up = v.superview
            clip = view(R, up).frame[2:] if up and R.is_kind(up, "NSClipView") else (0.0, 0.0)
            if not self.grows_down and not self.grows_across:
                return
            across, down = settled(R, self.obj)
            used = used_size(R, self.manager, self.container)
            nw, nh = w, h
            if self.grows_across and not across:
                nw = max(self.least[0], clip[0], min(self.most[0], used[0] + 2 * self.inset[0]))
            if self.grows_down and not down:
                nh = max(self.least[1], clip[1], min(self.most[1], used[1] + 2 * self.inset[1]))
            if (nw, nh) != (w, h):
                R.send(self.obj, "setFrameSize:", fargs=(float(nw), float(nh)))
        finally:
            self.fitting = False


def text_view(R: Runtime, obj: int) -> TextEditor:
    e = R.state.get(("text-view", obj))
    if e is None:
        e = R.state[("text-view", obj)] = TextEditor(R, obj)
        v = view(R, obj)
        v.kind, v.flipped = "textview", True
        flipped = R.lookup(R.class_of(obj), "isFlipped")
        if flipped and flipped[0] == "guest":
            v.flipped = bool(R.send(obj, "isFlipped") & 0xFF)
    return e


def current(R: Runtime, obj: int) -> TextEditor:
    """The text view's editor, complete with its container and storage."""
    e = text_view(R, obj)
    if not e.container:
        w = view(R, obj).frame[2]
        _build(R, obj, e, w)
    return e


def _build(R: Runtime, obj: int, e: TextEditor, width: float) -> None:
    ts, lm, tc = (R.send(R.send(R.host(n).addr, "alloc"), "init") for n in ("NSTextStorage", "NSLayoutManager",
                                                                           "NSTextContainer"))
    R.send(ts, "addLayoutManager:", lm)
    R.send(lm, "addTextContainer:", tc)
    e.default = _default_attributes(R)
    c = container(R, tc)
    c.width, c.follows_width = width or FAR, True
    e.container, c.view = tc, obj
    manager(R, lm).typing = e.default


def _default_attributes(R: Runtime) -> int:
    from .fonts import Face, make_font

    return intern(R, {("s", "NSFont"): (0, make_font(R, 12.0, Face("Helvetica")))})


def adopt_container(R: Runtime, obj: int, tc: int) -> None:
    """[container setTextView:] or initWithFrame:textContainer:."""
    e, c = text_view(R, obj), container(R, tc)
    if e.container == tc:
        return
    if e.container:
        container(R, e.container).view = 0
    e.container, c.view = tc, obj
    if not e.default:
        e.default = _default_attributes(R)
    if c.manager:
        manager(R, c.manager).typing = e.default
    fit_container(R, obj)
    later(R, e)


def fit_container(R: Runtime, obj: int) -> None:
    """Containers that track their text view get its size."""
    e = text_view(R, obj)
    if not e.container:
        return
    c, (_x, _y, w, h) = container(R, e.container), view(R, obj).frame
    set_container_size(R, e.container, w - 2 * e.inset[0] if c.follows_width else c.width,
                       h - 2 * e.inset[1] if c.follows_height else c.height)


# ---- keeping up

def later(R: Runtime, e: TextEditor) -> None:
    """The view may need another size: found out before it is drawn next."""
    if not e.stale:
        e.stale = True
        R.state.setdefault("stale-text", []).append(e)
        backend = appkit.app_state(R).backend
        if backend is not None:
            backend.rows_soon()


def fit_all(R: Runtime) -> bool:
    todo = R.state.get("stale-text")
    if not todo:
        return False
    R.state["stale-text"] = []
    for e in todo:
        if e.stale:
            e.fit()
    return True


def text_changed(R: Runtime, obj: int, start: Optional[int] = None, end: Optional[int] = None,
                 gone: int = 0) -> None:
    """The layout manager heard about a change: [start, end) replaced gone characters."""
    e = text_view(R, obj)
    if start is not None and end - start != gone and not e.adjusting:
        def moved(pos):
            return pos + end - start - gone if pos >= start + gone else min(pos, end) if pos > start else pos
        a, b = moved(e.start), moved(e.end)
        e.record = 0
        e._select(a, b)
    n = len(e.text)
    if e.anchor > n or e.head > n:
        e.anchor, e.head = min(e.anchor, n), min(e.head, n)
    later(R, e)
    e.redraw()


def _frame_changed(R: Runtime, v, old) -> None:
    if v.kind != "textview":
        return
    e = R.state.get(("text-view", v.obj))
    if e is None or not e.container or v.frame[2:] == old[2:]:
        return
    c = container(R, e.container)
    if v.frame[2] != old[2] and c.follows_width or v.frame[3] != old[3] and c.follows_height:
        fit_container(R, v.obj)
    if not e.fitting:
        later(R, e)


FRAME_HOOKS.append(_frame_changed)


# ======================================================================= making text views

@method("NSText", "initWithFrame:")
def _text_init(R, obj, sel):
    frame = tuple(R.d(i) for i in range(4))
    if R.is_kind(obj, "NSTextView") and _own(R, obj, "initWithFrame:textContainer:"):
        ts, lm, tc = (R.send(R.send(R.host(n).addr, "alloc"), "init") for n in (
            "NSTextStorage", "NSLayoutManager", "NSTextContainer"))
        R.send(ts, "addLayoutManager:", lm)
        R.send(lm, "addTextContainer:", tc)
        container(R, tc).follows_width = True
        text_view(R, obj).kept_storage = ts
        return R.ret(R.send(obj, "initWithFrame:textContainer:", tc, fargs=frame))
    obj = R.send(obj, "initWithFrame:", fargs=frame, cls=R.host("NSView")) or obj
    e = text_view(R, obj)
    if not e.container:
        _build(R, obj, e, frame[2])
    e.least = frame[2:]
    R.ret(obj)


@method("NSTextView", "initWithFrame:textContainer:")
def _tv_init_container(R, obj, sel):
    frame, tc = tuple(R.d(i) for i in range(4)), R.x(2)
    obj = R.send(obj, "initWithFrame:", fargs=frame, cls=R.host("NSView")) or obj
    e = text_view(R, obj)
    e.least = frame[2:]
    if tc:
        R.send(tc, "setTextView:", obj)
        adopt_container(R, obj, tc)
    R.ret(obj)


def _dec(R: Runtime, coder: int, key: str) -> int:
    return R.send(coder, "decodeObjectForKey:", new_string(R, key))


def _dec_int(R: Runtime, coder: int, key: str, default: int = 0) -> int:
    k = new_string(R, key)
    return R.send(coder, "decodeIntegerForKey:", k) if R.send(coder, "containsValueForKey:", k) & 0xFF else default


def _dec_float(R: Runtime, coder: int, key: str, default: float = 0.0) -> float:
    k = new_string(R, key)
    if not R.send(coder, "containsValueForKey:", k) & 0xFF:
        return default
    return R.send(coder, "decodeDoubleForKey:", k, float_result=True)


def _dec_size(R: Runtime, coder: int, key: str, default):
    import re

    k = new_string(R, key)
    if not R.send(coder, "containsValueForKey:", k) & 0xFF:
        return default
    got = R.send(coder, "decodeObjectForKey:", k)
    if got and R.is_kind(got, "NSString"):
        n = [float(x) for x in re.findall(r"-?[\d.]+(?:e[+-]?\d+)?", py_str(R, got))]
        return (n[0], n[1]) if len(n) == 2 else default
    return R.send(coder, "decodeSizeForKey:", k, full=True)[2][:2]


@method("NSTextView", "initWithCoder:")
def _tv_init_coder(R, obj, sel):
    coder = R.x(2)
    obj = R.send(obj, "initWithCoder:", coder, cls=R.host("NSView")) or obj
    e = text_view(R, obj)
    tc = _dec(R, coder, "NSTextContainer")
    if tc:
        adopt_container(R, obj, tc)
    elif not e.container:
        _build(R, obj, e, view(R, obj).frame[2])
    flags = _dec_int(R, coder, "NSTVFlags", 6)
    e.grows_across, e.grows_down = bool(flags & 1), bool(flags & 2)
    e.most = _dec_size(R, coder, "NSMaxSize", (FAR, FAR))
    e.least = _dec_size(R, coder, "NSMinize", (0.0, 0.0))
    shared = _dec(R, coder, "NSSharedData")
    look = R.state.get(("shared-text-data", shared), {})
    flags = look.get("flags", 0xC07)
    e.editable, e.selectable, e.rich = bool(flags & 1), bool(flags & 2), bool(flags & 4)
    e.field_editor, e.undoes, e.draws_background = bool(flags & 0x10), bool(flags & 0x400), bool(flags & 0x800)
    for key, kept in (("backgroundColor", "background"), ("insertionPointColor", "insertion"),
                      ("selectedTextAttributes", "selected"), ("linkTextAttributes", "links")):
        if look.get(kept):
            _set_bag(R, obj, key, look[kept])
    a = e.content
    color = _dec(R, coder, "NSTextViewTextColor")
    if a.runs:
        e.default = a.run_at(0)[2]
    elif color:
        e.default = merge(R, e.default, {("s", "NSColor"): (0, color)})
    e.manager.typing = e.default
    d = _dec(R, coder, "NSDelegate")
    if d:
        _set_bag(R, obj, "delegate", d)
    later(R, e)
    R.ret(obj)


if "NSTextViewSharedData" not in _HOST_CLASSES:
    host_class("NSTextViewSharedData", "NSObject")


@method("NSTextViewSharedData", "initWithCoder:")
def _shared_init(R, obj, sel):
    coder = R.x(2)
    R.state[("shared-text-data", obj)] = {
        "flags": _dec_int(R, coder, "NSFlags"), "background": _dec(R, coder, "NSBackgroundColor"),
        "insertion": _dec(R, coder, "NSInsertionColor"), "selected": _dec(R, coder, "NSSelectedAttributes"),
        "links": _dec(R, coder, "NSLinkAttributes")}
    R.ret(obj)


@method("NSTextContainer", "initWithCoder:")
def _container_init_coder(R, obj, sel):
    coder, c = R.x(2), container(R, obj)
    c.width = _dec_float(R, coder, "NSWidth", FAR) or FAR
    c.height = _dec_float(R, coder, "NSHeight", FAR) or FAR
    flags = _dec_int(R, coder, "NSTCFlags")
    c.follows_width, c.follows_height = bool(flags & 1), bool(flags & 2)
    c.padding = _dec_float(R, coder, "NSLineFragmentPadding", 5.0)
    lm = _dec(R, coder, "NSLayoutManager")
    if lm and obj not in manager(R, lm).containers:
        manager(R, lm).containers.append(obj)
        c.manager = lm
    tv = _dec(R, coder, "NSTextView")
    if tv:
        adopt_container(R, tv, obj)
    R.ret(obj)


@method("NSLayoutManager", "initWithCoder:")
def _lm_init_coder(R, obj, sel):
    coder, m = R.x(2), manager(R, obj)
    ts = _dec(R, coder, "NSTextStorage")
    if ts and m.storage != ts:
        R.send(ts, "addLayoutManager:", obj)
    boxes = _dec(R, coder, "NSTextContainers")
    for tc in _items(R, boxes) if boxes else []:
        if tc not in m.containers:
            m.containers.append(tc)
            container(R, tc).manager = obj
    R.ret(obj)


# ======================================================================= the view

def draw(R: Runtime, v, p) -> None:
    e = text_view(R, v.obj)
    if not e.container:
        return
    obj, (w, h) = v.obj, v.frame[2:]
    seen = appkit.visible_rect(R, v)
    if e.draws_background:
        if _own(R, obj, "drawViewBackgroundInRect:"):
            R.send(obj, "drawViewBackgroundInRect:", fargs=seen)
        else:
            p.fill_rect((0.0, 0.0, w, h), background(R, obj))
    m = e.manager
    lay, (ox, oy) = m.layout(), e.corner
    top = m.page(e.container)[0]
    _x, y, _w, high = seen
    lines = list(lay.lines_between(top + y - oy, top + y - oy + (high or h)))
    selected = R.send(obj, "selectedTextAttributes") if bag_value(R, obj, "selectedTextAttributes") else 0
    ink_of = attribute(R, attributes(R, selected), "NSColor") if selected else 0
    printed = appkit.app_state(R).page is not None        # (without what is selected, and the caret)
    if e.selectable and (e.start != e.end or e.more) and not printed:
        paint = attribute(R, attributes(R, selected), "NSBackgroundColor") if selected else 0
        active = e.focused and _key(R, v)
        color = INACTIVE if not active else _color_rgba(R, paint) if paint else SELECTED
        for a, b in [(e.start, e.end)] + e.more:
            for x, yy, ww, hh in lay.rects(a, b, True) if lines else ():
                if yy + hh > top + y - oy and yy < top + y - oy + (high or h):
                    p.fill_rect((ox + x, oy + yy - top, ww, hh), color)
    if lines:
        a, b = lines[0][0].start + lines[0][1].start, lines[-1][0].start + lines[-1][1].end
        t = m.text
        loc = t.units(a)
        n = t.units(b) - loc
        for sel, own in (("drawBackgroundForGlyphRange:atPoint:", m.draw_background),
                         ("drawGlyphsForGlyphRange:atPoint:", None)):
            if _own(R, m.obj, sel):
                R.send(m.obj, sel, loc, n, fargs=(ox, oy))
            elif own:
                own(p, ox, oy - top, a, b)
            else:
                m.draw(p, ox, oy - top, a, b, BLACK)
        if ink_of and e.start != e.end and e.focused and not printed:
            ink = _color_rgba(R, ink_of)
            if ink != BLACK:
                for x, yy, ww, hh in lay.rects(max(a, e.start), min(b, e.end)):
                    p.push(ox + x, oy + yy - top, (ox + x, oy + yy - top, ww, hh))
                    m.layout().draw(p, -x, -yy + top, max(a, e.start), min(b, e.end), ink,
                                    lambda s, t: [(s, t, {"NSColor": ink})])
                    p.pop()
    if e.marked:
        for x, yy, ww, hh in lay.rects(*e.marked):
            p.fill_rect((ox + x, oy + yy - top + hh - 2, ww, 1.0), BLACK)
    if e.focused and e.editable and e.start == e.end and _key(R, v) and not printed:
        x, yy, ww, hh = e.caret_rect(e.head)
        color = bag_value(R, obj, "insertionPointColor")
        if _own(R, obj, "drawInsertionPointInRect:color:turnedOn:"):
            R.send(obj, "drawInsertionPointInRect:color:turnedOn:", color or appkit._color(R, BLACK), 1,
                   fargs=(x, yy - top, ww, hh))
        else:
            p.fill_rect((x, yy - top, ww, hh), _color_rgba(R, color) if color else BLACK)


appkit.HOST_DRAW["textview"] = draw


def printed_lines(R: Runtime, obj: int) -> List[Tuple[float, float]]:
    """From where to where each line goes, in the view."""
    e = text_view(R, obj)
    if not e.container:
        return []
    top, high = e.manager.page(e.container)[0], view(R, obj).frame[3]
    shift = e.corner[1] - top
    return [(p.y + ln.y + shift, p.y + ln.y + ln.height + shift)
            for p, ln in e.manager.layout().lines_between(top, top + high)]


def _key(R: Runtime, v) -> bool:
    return bool(v.window) and bool(R.send(v.window, "isKeyWindow") & 0xFF)


def background(R: Runtime, obj: int):
    c = bag_value(R, obj, "backgroundColor")
    return _color_rgba(R, c) if c else WHITE


@method("NSTextView", "drawInsertionPointInRect:color:turnedOn:")
def _tv_draw_caret(R, obj, sel):
    p = appkit.painter(R)
    if p is not None and R.x(3) & 0xFF:
        p.fill_rect(appkit.device_rect(R, appkit.rect_args(R)), _color_rgba(R, R.x(2)) if R.x(2) else BLACK)


@method("NSTextView", "drawViewBackgroundInRect:")
def _tv_draw_background(R, obj, sel):
    p = appkit.painter(R)
    if p is not None:
        p.fill_rect(appkit.device_rect(R, appkit.rect_args(R)), background(R, obj))


@method("NSTextView", "updateInsertionPointStateAndRestartTimer:", "setNeedsDisplayInRect:avoidAdditionalLayout:",
        "setConstrainedFrameSize:")
def _tv_refresh(R, obj, sel):
    if sel.startswith("setConstrained"):
        e, (_x, _y, w, h) = text_view(R, obj), view(R, obj).frame
        return R.send(obj, "setFrameSize:", fargs=(R.d(0) if e.grows_across else w, R.d(1) if e.grows_down else h))
    text_view(R, obj).redraw()


@method("NSText", "isFlipped")
def _text_flipped(R, obj, sel):
    R.ret(1)


@method("NSTextView", "isOpaque")
def _tv_opaque(R, obj, sel):
    R.ret(1 if text_view(R, obj).draws_background else 0)


@method("NSText", "intrinsicContentSize")
def _text_intrinsic(R, obj, sel):
    R.ret_d(-1.0, -1.0)


@method("NSText", "sizeToFit")
def _text_size_to_fit(R, obj, sel):
    current(R, obj).fit()


def register_sizes() -> None:
    for name, field in (("minSize", "least"), ("maxSize", "most"), ("textContainerInset", "inset")):
        cls = "NSTextView" if name == "textContainerInset" else "NSText"

        def get(R, obj, sel, field=field):
            R.ret_d(*getattr(text_view(R, obj), field))

        def put(R, obj, sel, field=field):
            e = text_view(R, obj)
            setattr(e, field, (R.d(0), R.d(1)))
            if field == "inset":
                fit_container(R, obj)
            later(R, e)
        method(cls, name)(get)
        method(cls, f"set{name[0].upper()}{name[1:]}:")(put)


register_sizes()

_FLAGS = {"isEditable": "editable", "isSelectable": "selectable", "isRichText": "rich", "allowsUndo": "undoes",
          "isFieldEditor": "field_editor", "drawsBackground": "draws_background",
          "isVerticallyResizable": "grows_down", "isHorizontallyResizable": "grows_across"}


@method("NSText", *_FLAGS)
def _text_flag(R, obj, sel):
    from .appkit_text import editor

    e = text_view(R, obj)
    R.ret(1 if getattr(e, _FLAGS[sel]) or sel == "isFieldEditor" and editor(R, obj) is not e else 0)


def _setter(getter: str) -> str:
    name = getter[2:] if getter.startswith("is") else getter
    return f"set{name[0].upper()}{name[1:]}:"


@method("NSText", *(_setter(k) for k in _FLAGS))
def _text_set_flag(R, obj, sel):
    e, on = text_view(R, obj), bool(R.x(2) & 0xFF)
    name = next(f for k, f in _FLAGS.items() if _setter(k) == sel)
    setattr(e, name, on)
    if name == "editable" and on:
        e.selectable = True
    if name == "selectable" and not on:
        e.editable = False
    if name.startswith("grows"):
        later(R, e)
    e.redraw()


@method("NSText", "backgroundColor")
def _text_background(R, obj, sel):
    R.ret(bag_value(R, obj, sel) or R.send(R.host("NSColor").addr, "textBackgroundColor"))


@method("NSText", "setBackgroundColor:")
def _text_set_background(R, obj, sel):
    _set_bag(R, obj, "backgroundColor", R.x(2))
    text_view(R, obj).redraw()


@method("NSTextView", "insertionPointColor")
def _tv_caret_color(R, obj, sel):
    R.ret(bag_value(R, obj, sel) or R.send(R.host("NSColor").addr, "blackColor"))


# ---- the pieces

@method("NSTextView", "textStorage", "textContentStorage", "textLayoutManager")
def _tv_storage(R, obj, sel):
    from .appkit_text import editor

    if sel != "textStorage":
        return R.ret(0)
    e = current(R, obj)
    other = editor(R, obj)
    if other is not e and other is not None and other.text != e.text:      # the field editor shows a field's text
        e.adjusting = True
        replace_text(R, e.storage, 0, e.content.length, other.text)
        e.adjusting = False
    R.ret(e.storage)


@method("NSTextView", "layoutManager")
def _tv_layout_manager(R, obj, sel):
    R.ret(container(R, current(R, obj).container).manager)


@method("NSTextView", "textContainer")
def _tv_container(R, obj, sel):
    R.ret(current(R, obj).container)


@method("NSTextView", "setTextContainer:", "replaceTextContainer:")
def _tv_set_container(R, obj, sel):
    e, new = text_view(R, obj), R.x(2)
    old = e.container
    if old and new and old != new and not container(R, new).manager:
        m = container(R, old).manager
        boxes = manager(R, m).containers
        boxes[boxes.index(old)] = new
        container(R, new).manager, container(R, old).manager = m, 0
    if new:
        adopt_container(R, obj, new)


@method("NSTextView", "textContainerOrigin")
def _tv_origin(R, obj, sel):
    R.ret_d(*text_view(R, obj).corner)


@method("NSTextView", "invalidateTextContainerOrigin")
def _tv_invalidate_origin(R, obj, sel):
    text_view(R, obj).redraw()


# ======================================================================= the text as a whole

def _whole(R: Runtime, obj: int) -> Tuple[int, int]:
    return 0, current(R, obj).content.length


@method("NSText", "replaceCharactersInRange:withString:")
def _text_replace(R, obj, sel):
    e = current(R, obj)
    text = py_str(R, R.x(4))
    a = e.content
    attrs = a.inherited(a.index(R.x(2)), a.index(R.x(2) + R.x(3))) if a.runs else e.attributes_here()
    replace_text(R, e.storage, R.x(2), R.x(3), AttributedText(text, attrs))


def set_string(R: Runtime, e: TextEditor, text: str) -> None:
    attrs = e.content.run_at(0)[2] if e.content.runs else e.default
    replace_text(R, e.storage, 0, e.content.length, AttributedText(text, attrs))
    e.backwards, e.record = False, 0
    n = len(e.text)
    e._select(n, n)
    e.typing = attrs


@method("NSText", "font", "textColor", "alignment")
def _text_look(R, obj, sel):
    e = current(R, obj)
    a = e.content
    attrs = a.run_at(min(e.start, len(a.text) - 1))[2] if a.runs else e.attributes_here()
    if sel == "alignment":
        style = attribute(R, attrs, "NSParagraphStyle")
        return R.ret(R.send(style, "alignment") if style else 4)
    R.ret(attribute(R, attrs, "NSFont" if sel == "font" else "NSColor"))


def _give(R: Runtime, obj: int, name: str, value: int, loc: int, n: int) -> None:
    """Set an attribute on a range and on what is typed next."""
    e = current(R, obj)
    key = ("s", name)

    def change(attrs):
        return merge(R, attrs, {key: (0, value)}) if value else without(R, attrs, key)
    if n:
        if value:
            R.send(e.storage, "addAttribute:value:range:", new_string(R, name), value, loc, n)
        else:
            R.send(e.storage, "removeAttribute:range:", new_string(R, name), loc, n)
    e.default = change(e.default)
    if not e.text or n >= e.content.length or e.typing is not None:
        e.set_typing(change(e.typing if e.typing is not None else e.attributes_here()))


@method("NSText", "setFont:", "setTextColor:", "setFont:range:", "setTextColor:range:")
def _text_set_look(R, obj, sel):
    value = R.x(2)
    loc, n = (R.x(3), R.x(4)) if sel.endswith("range:") else _whole(R, obj)
    if sel.startswith("setFont") and not value:
        return
    _give(R, obj, "NSFont" if sel.startswith("setFont") else "NSColor", value, loc, n)


def _paragraphs(R: Runtime, obj: int, loc: int, n: int) -> Tuple[int, int]:
    a = current(R, obj).content
    lo, hi = paragraph(a.text, a.index(loc), a.index(loc + n))
    return a.units(lo), a.units(hi) - a.units(lo)


def align(R: Runtime, obj: int, value: int, loc: int, n: int) -> None:
    e = current(R, obj)
    loc, n = _paragraphs(R, obj, loc, n)
    if n:
        R.send(e.storage, "setAlignment:range:", value, loc, n)
    style = attribute(R, e.attributes_here(), "NSParagraphStyle") or R.send(R.host("NSParagraphStyle").addr,
                                                                            "defaultParagraphStyle")
    style = R.send(style, "mutableCopy")
    R.send(style, "setAlignment:", value)
    e.set_typing(merge(R, e.attributes_here(), {("s", "NSParagraphStyle"): (0, style)}))


@method("NSText", "setAlignment:")
def _text_set_alignment(R, obj, sel):
    align(R, obj, R.x(2), *_whole(R, obj))


@method("NSTextView", "setAlignment:range:")
def _tv_set_alignment(R, obj, sel):
    align(R, obj, R.x(2), R.x(3), R.x(4))


@method("NSText", "alignLeft:", "alignCenter:", "alignRight:")
def _text_align(R, obj, sel):
    e = current(R, obj)
    a = e.content
    loc = a.units(e.start)
    if e.allowed(loc, a.units(e.end) - loc, None):
        align(R, obj, {"alignLeft:": 0, "alignCenter:": 1, "alignRight:": 2}[sel], loc, a.units(e.end) - loc)
        R.send(obj, "didChangeText")


@method("NSTextView", "alignJustified:")
def _tv_justify(R, obj, sel):
    e = current(R, obj)
    a = e.content
    align(R, obj, 3, a.units(e.start), a.units(e.end) - a.units(e.start))


@method("NSTextView", "defaultParagraphStyle")
def _tv_default_style(R, obj, sel):
    R.ret(bag_value(R, obj, sel))


@method("NSTextView", "typingAttributes")
def _tv_typing(R, obj, sel):
    R.ret(_or_empty(R, current(R, obj).attributes_here()))


@method("NSTextView", "setTypingAttributes:")
def _tv_set_typing(R, obj, sel):
    e = current(R, obj)
    e.set_typing(attributes(R, R.x(2)))
    e.tell("textViewDidChangeTypingAttributes:", "NSTextViewDidChangeTypingAttributesNotification")


@method("NSTextView", "selectedTextAttributes", "linkTextAttributes", "markedTextAttributes")
def _tv_attributes(R, obj, sel):
    kept = bag_value(R, obj, sel)
    if kept:
        return R.ret(kept)
    color = R.host("NSColor").addr
    pairs = {"selectedTextAttributes": (("NSBackgroundColor", "selectedTextBackgroundColor"),),
             "linkTextAttributes": (("NSColor", "linkColor"),), "markedTextAttributes": ()}[sel]
    R.ret(new_dictionary(R, [(new_string(R, k), R.send(color, c)) for k, c in pairs]))


# ======================================================================= selection

def _apply(R: Runtime, obj: int, ranges: List[Tuple[int, int]], still: bool) -> None:
    e = current(R, obj)
    a = e.content
    if not ranges:
        return
    if len(ranges) == 1:
        d = bag_value(R, obj, "delegate")
        ask = "textView:willChangeSelectionFromCharacterRange:toCharacterRange:"
        if d and R.responds(d, ask):
            loc = a.units(e.start)
            x0, x1, _d = R.send(d, ask, obj, loc, a.units(e.end) - loc, *ranges[0], full=True)
            ranges = [(x0, x1)]
    ranges = [(a.index(loc), a.index(loc + n)) for loc, n in ranges]
    e._select(*ranges[0], more=ranges[1:])


@method("NSText", "setSelectedRange:")
def _text_set_selected(R, obj, sel):
    from .appkit_text import editor
    from .textedit import char_index

    e = editor(R, obj)
    if e is not None and not isinstance(e, TextEditor):
        return e.select(char_index(e.text, R.x(2)), char_index(e.text, R.x(2) + R.x(3)))
    if not isinstance(e, TextEditor):
        return
    R.send(obj, "setSelectedRange:affinity:stillSelecting:", R.x(2), R.x(3), 0, 0)


@method("NSTextView", "setSelectedRange:affinity:stillSelecting:")
def _tv_select_affinity(R, obj, sel):
    if _own(R, obj, "setSelectedRanges:affinity:stillSelecting:"):
        from .foundation_extras import new_range_value

        one = new_array(R, [new_range_value(R, R.x(2), R.x(3))])
        return R.send(obj, "setSelectedRanges:affinity:stillSelecting:", one, R.x(4), R.x(5))
    _apply(R, obj, [(R.x(2), R.x(3))], bool(R.x(5) & 0xFF))


@method("NSTextView", "setSelectedRanges:", "setSelectedRanges:affinity:stillSelecting:")
def _tv_select_ranges(R, obj, sel):
    ranges = [R.send(o, "rangeValue", full=True)[:2] for o in _items(R, R.x(2))]
    if sel == "setSelectedRanges:" and _own(R, obj, "setSelectedRanges:affinity:stillSelecting:"):
        return R.send(obj, "setSelectedRanges:affinity:stillSelecting:", R.x(2), 0, 0)
    _apply(R, obj, ranges, len(sel) > 20 and bool(R.x(4) & 0xFF))


@method("NSTextView", "selectedRanges")
def _tv_selected_ranges(R, obj, sel):
    from .foundation_extras import new_range_value

    e = current(R, obj)
    a = e.content
    out = [R.send(obj, "selectedRange", full=True)[:2]]
    out += [(a.units(s), a.units(t) - a.units(s)) for s, t in e.more]
    R.ret(new_array(R, [new_range_value(R, *r) for r in out]))


@method("NSTextView", "selectionAffinity", "selectionGranularity")
def _tv_affinity(R, obj, sel):
    R.ret(text_view(R, obj).granularity if sel.endswith("Granularity") else 0)


@method("NSTextView", "setSelectionGranularity:")
def _tv_set_granularity(R, obj, sel):
    text_view(R, obj).granularity = R.x(2)


def _spread(text: str, a: int, b: int, granularity: int) -> Tuple[int, int]:
    if granularity == WORD:
        lo, hi = word_at(text, a), word_at(text, max(a, b - 1)) if b > a else word_at(text, a)
        return min(a, lo[0]), max(b, hi[1])
    if granularity == PARAGRAPH:
        return paragraph(text, a, b)
    return a, b


@method("NSTextView", "selectionRangeForProposedRange:granularity:")
def _tv_selection_range(R, obj, sel):
    e = current(R, obj)
    a = e.content
    lo, hi = _spread(a.text, a.index(R.x(2)), a.index(R.x(2) + R.x(3)), R.x(4))
    R.ret(a.units(lo))
    R.m.set_x(1, a.units(hi) - a.units(lo))


def _ret_range(R: Runtime, loc: int, n: int) -> None:
    R.ret(loc)
    R.m.set_x(1, n)


@method("NSTextView", "rangeForUserTextChange", "rangeForUserCharacterAttributeChange",
        "rangeForUserParagraphAttributeChange", "rangeForUserCompletion")
def _tv_user_range(R, obj, sel):
    e = current(R, obj)
    if not e.editable:
        return _ret_range(R, NOT_FOUND, 0)
    a = e.content
    lo, hi = e.start, e.end
    if "Paragraph" in sel:
        lo, hi = paragraph(a.text, lo, hi)
    elif sel.endswith("Completion"):
        lo = hi
        while lo and (a.text[lo - 1].isalnum() or a.text[lo - 1] == "_"):
            lo -= 1
    _ret_range(R, a.units(lo), a.units(hi) - a.units(lo))


@method("NSTextView", "rangesForUserTextChange", "rangesForUserCharacterAttributeChange",
        "rangesForUserParagraphAttributeChange")
def _tv_user_ranges(R, obj, sel):
    from .foundation_extras import new_range_value

    r = R.send(obj, sel.replace("rangesFor", "rangeFor"), full=True)[:2]
    R.ret(new_array(R, [new_range_value(R, *r)]) if r[0] != NOT_FOUND else 0)


# ======================================================================= changing text

@method("NSTextView", "shouldChangeTextInRange:replacementString:")
def _tv_should_change(R, obj, sel):
    e, loc, n, new = current(R, obj), R.x(2), R.x(3), R.x(4)
    if not e.editable:
        return R.ret(0)
    d = bag_value(R, obj, "delegate")
    if not e.changed:
        if d and R.responds(d, "textShouldBeginEditing:") and not R.send(d, "textShouldBeginEditing:", obj) & 0xFF:
            return R.ret(0)
        e.changed = True
        e.tell("textDidBeginEditing:", "NSTextDidBeginEditingNotification")
    if d and loc != NOT_FOUND:
        one, many = "textView:shouldChangeTextInRange:replacementString:", \
            "textView:shouldChangeTextInRanges:replacementStrings:"
        if R.responds(d, one):
            if not R.send(d, one, obj, loc, n, new) & 0xFF:
                return R.ret(0)
        elif R.responds(d, many):
            from .foundation_extras import new_range_value

            if not R.send(d, many, obj, new_array(R, [new_range_value(R, loc, n)]),
                          new_array(R, [new]) if new else 0) & 0xFF:
                return R.ret(0)
    if e.undoes and loc != NOT_FOUND:
        _keep_undo(R, e, loc, n, py_str(R, new) if new else None)
    R.ret(1)


@method("NSTextView", "shouldChangeTextInRanges:replacementStrings:")
def _tv_should_change_many(R, obj, sel):
    ranges, strings = _items(R, R.x(2)), _items(R, R.x(3)) if R.x(3) else []
    for i, r in enumerate(ranges):
        loc, n, _d = R.send(r, "rangeValue", full=True)
        if not R.send(obj, "shouldChangeTextInRange:replacementString:", loc, n,
                      strings[i] if i < len(strings) else 0) & 0xFF:
            return R.ret(0)
    R.ret(1)


@method("NSTextView", "didChangeText")
def _tv_did_change(R, obj, sel):
    e = current(R, obj)
    e.tell("textDidChange:", "NSTextDidChangeNotification")
    from .bindings import binding_value_changed, bindings

    if any(target == obj for target, _name in bindings(R)):
        binding_value_changed(R, obj, "value", new_string(R, e.text))
        binding_value_changed(R, obj, "attributedString", new_attributed(R, e.content.copy()))
        if (obj, "data") in bindings(R):
            binding_value_changed(R, obj, "data", R.send(obj, "RTFFromRange:", 0, e.content.length))


@method("NSTextView", "setValue:", "setAttributedString:", "setData:")
def _tv_bound_value(R, obj, sel):
    """What bindings give a text view."""
    e, value = current(R, obj), R.x(2)
    if sel == "setData:":
        if value:
            R.send(obj, "replaceCharactersInRange:withRTF:", 0, e.content.length, value)
    elif sel == "setAttributedString:":
        replace_text(R, e.storage, 0, e.content.length, _atext(R, value).copy() if value else "")
    else:
        text = py_str(R, value if R.is_kind(value, "NSString") else R.send(value, "description")) if value else ""
        if text != e.text:
            set_string(R, e, text)


# ---- undo

class Undo:
    """What was in [loc, loc + length) before."""
    __slots__ = ("loc", "length", "before", "attributes_only")

    def __init__(self, loc: int, length: int, before: AttributedText, attributes_only: bool):
        self.loc, self.length, self.before, self.attributes_only = loc, length, before, attributes_only


def undo_manager(R: Runtime, e: TextEditor) -> int:
    d = bag_value(R, e.obj, "delegate")
    if d and R.responds(d, "undoManagerForTextView:"):
        got = R.send(d, "undoManagerForTextView:", e.obj)
        if got:
            return got
    return R.send(e.obj, "undoManager")


def _keep_undo(R: Runtime, e: TextEditor, loc: int, n: int, new: Optional[str]) -> None:
    a = e.content
    units = n if new is None else len(new) if new.isascii() else len(new.encode("utf-16-le", "surrogatepass")) // 2
    open_ = R.state.get(e.record) if e.record else None
    if isinstance(open_, Undo) and new and "\n" not in new and not n and loc == open_.loc + open_.length:
        open_.length += units                                # typing on: one step for undo
        return
    um = undo_manager(R, e)
    if not um:
        return
    before = a.slice(a.index(loc), a.index(loc + n))
    rec = R.alloc(R.host("__NSTextUndo"))
    R.state[rec] = Undo(loc, units, before, new is None)
    R.send(um, "registerUndoWithTarget:selector:object:", e.obj, R.sel("_undoTextChange:"), rec)
    if not R.send(um, "isUndoing") & 0xFF and not R.send(um, "isRedoing") & 0xFF:
        R.send(um, "setActionName:", new_string(R, "Typing" if new and not n else ""))
        e.record = rec if new and not n and "\n" not in new else 0


@method("NSTextView", "_undoTextChange:")
def _tv_undo_change(R, obj, sel):
    e, u = current(R, obj), R.state.get(R.x(2))
    if not isinstance(u, Undo):
        return
    e.record = 0
    a = e.content
    n = min(u.length, a.length - u.loc) if u.loc <= a.length else 0
    if not e.allowed(u.loc, n, None if u.attributes_only else u.before.text):
        return
    e.adjusting = True
    replace_text(R, e.storage, u.loc, n, u.before.copy())
    e.adjusting = False
    e.record = 0
    at = e.content.index(u.loc)
    e.backwards = False
    e._select(at, at + len(u.before.text))
    R.send(obj, "didChangeText")
    e.show(e.head)


@method("NSTextView", "breakUndoCoalescing")
def _tv_break_undo(R, obj, sel):
    text_view(R, obj).record = 0


@method("NSTextView", "isCoalescingUndo")
def _tv_coalescing(R, obj, sel):
    R.ret(1 if text_view(R, obj).record else 0)


# ---- typing

def _given_text(R: Runtime, e: TextEditor, obj: int) -> AttributedText:
    if R.is_kind(obj, "NSAttributedString"):
        return _atext(R, obj).copy()
    return AttributedText(py_str(R, obj), e.attributes_here())


def insert_text(R: Runtime, e: TextEditor, given: int, loc: int = NOT_FOUND, n: int = 0) -> None:
    a = e.content
    if loc != NOT_FOUND:
        start, end = a.index(loc), a.index(loc + n)
    elif e.marked:
        start, end = e.marked
    else:
        start, end = e.start, e.end
    e.marked = None
    e.put(start, end, _given_text(R, e, given))


@method("NSTextView", "insertCompletion:forPartialWordRange:movement:isFinal:")
def _tv_insert_completion(R, obj, sel):
    e = current(R, obj)
    if R.x(6) & 0xFF and R.x(5) != 23:                       # not NSCancelTextMovement
        insert_text(R, e, R.x(2), R.x(3), R.x(4))


@method("NSTextView", "completionsForPartialWordRange:indexOfSelectedItem:")
def _tv_completions(R, obj, sel):
    e = current(R, obj)
    a, d = e.content, bag_value(R, obj, "delegate")
    part = a.text[a.index(R.x(2)):a.index(R.x(2) + R.x(3))]
    import re

    words = sorted({w for w in re.findall(r"\w{3,}", a.text) if w.lower().startswith(part.lower()) and w != part}) \
        if part else []
    out = new_array(R, [new_string(R, w) for w in words])
    ask = "textView:completions:forPartialWordRange:indexOfSelectedItem:"
    if d and R.responds(d, ask):
        out = R.send(d, ask, obj, out, R.x(2), R.x(3), R.x(4))
    R.ret(out)


@method("NSTextView", "complete:")
def _tv_complete(R, obj, sel):
    loc, n, _d = R.send(obj, "rangeForUserCompletion", full=True)
    if loc == NOT_FOUND:
        return
    cell = R.m.libc.malloc_(8)
    R.m.put_u64(cell, 0)
    got = R.send(obj, "completionsForPartialWordRange:indexOfSelectedItem:", loc, n, cell)
    words = _items(R, got) if got else []
    if words:
        i = min(R.m.u64(cell), len(words) - 1)
        R.send(obj, "insertCompletion:forPartialWordRange:movement:isFinal:", words[i], loc, n, 16, 1)


# ---- text an input method is still composing

@method("NSTextView", "setMarkedText:selectedRange:replacementRange:")
def _tv_set_marked(R, obj, sel):
    e = current(R, obj)
    given, sel_loc, loc, n = R.x(2), R.x(3), R.x(5), R.x(6)
    a = e.content
    if loc != NOT_FOUND:
        start, end = a.index(loc), a.index(loc + n)
    else:
        start, end = e.marked or (e.start, e.end)
    text = _given_text(R, e, given)
    if e.put(start, end, text):
        e.marked = (start, start + len(text.text)) if text.text else None
        e._select(start + sel_loc, start + sel_loc)


@method("NSTextView", "unmarkText")
def _tv_unmark(R, obj, sel):
    current(R, obj).marked = None
    current(R, obj).redraw()


@method("NSTextView", "hasMarkedText")
def _tv_has_marked(R, obj, sel):
    R.ret(1 if text_view(R, obj).marked else 0)


@method("NSTextView", "markedRange")
def _tv_marked_range(R, obj, sel):
    e = current(R, obj)
    if not e.marked:
        return _ret_range(R, NOT_FOUND, 0)
    a = e.content
    _ret_range(R, a.units(e.marked[0]), a.units(e.marked[1]) - a.units(e.marked[0]))


@method("NSTextView", "validAttributesForMarkedText")
def _tv_marked_attributes(R, obj, sel):
    R.ret(new_array(R, []))


@method("NSTextView", "attributedSubstringForProposedRange:actualRange:")
def _tv_substring(R, obj, sel):
    a = current(R, obj).content
    lo, hi = a.index(R.x(2)), a.index(R.x(2) + R.x(3))
    if R.x(4):
        R.m.write(R.x(4), struct.pack("<QQ", a.units(lo), a.units(hi) - a.units(lo)))
    R.ret(new_attributed(R, a.slice(lo, hi)) if hi > lo else 0)


@method("NSTextView", "inputContext")
def _tv_input_context(R, obj, sel):
    R.ret(0)


# ======================================================================= places

def _at_point(R: Runtime, e: TextEditor, x: float, y: float) -> int:
    ox, oy = e.corner
    m = e.manager
    lo, hi = m.page_range(e.container)
    return max(lo, min(hi, m.layout().insertion_at(x - ox, y - oy + m.page(e.container)[0])))


@method("NSTextView", "characterIndexForInsertionAtPoint:")
def _tv_index_at(R, obj, sel):
    e = current(R, obj)
    R.ret(e.content.units(_at_point(R, e, R.d(0), R.d(1))))


@method("NSTextView", "characterIndexForPoint:")
def _tv_index_for_screen(R, obj, sel):
    e, v = current(R, obj), view(R, obj)
    fx, fy = window(R, v.window).frame[:2] if v.window else (0.0, 0.0)
    x, y = from_window(R, obj, R.d(0) - fx, R.d(1) - fy)
    ox, oy = e.corner
    R.ret(e.content.units(e.lines.index_at(x - ox, y - oy)[0]))


@method("NSTextView", "firstRectForCharacterRange:actualRange:")
def _tv_first_rect(R, obj, sel):
    e, v = current(R, obj), view(R, obj)
    a = e.content
    lo, hi = a.index(R.x(2)), a.index(R.x(2) + R.x(3))
    rects = e.lines.rects(lo, hi) if hi > lo else []
    ox, oy = e.corner
    x, y, w, h = rects[0] if rects else (e.lines.caret(lo)[0], e.lines.caret(lo)[1], 0.0, e.lines.caret(lo)[2])
    if R.x(4):
        R.m.write(R.x(4), struct.pack("<QQ", R.x(2), R.x(3)))
    _a, _b, d = R.send(obj, "convertRect:toView:", 0, fargs=(ox + x, oy + y, w, h), full=True)
    fx, fy = window(R, v.window).frame[:2] if v.window else (0.0, 0.0)
    R.ret_d(d[0] + fx, d[1] + fy, w, h)


@method("NSText", "scrollRangeToVisible:")
def _text_scroll_to(R, obj, sel):
    e = current(R, obj)
    if e.stale:
        e.fit()
    a = e.content
    lo, hi = a.index(R.x(2)), a.index(R.x(2) + R.x(3))
    ox, oy = e.corner
    rects = e.lines.rects(lo, hi) if hi > lo else []
    if rects:
        x, y = min(r[0] for r in rects), rects[0][1]
        w, h = max(r[0] + r[2] for r in rects) - x, rects[-1][1] + rects[-1][3] - y
        rect = (ox + x, oy + y, w, h)
    else:
        rect = e.caret_rect(lo)
        if rect[0] + 1 > view(R, obj).frame[2]:
            rect = (rect[0] - 2,) + rect[1:]
    if rect[1] <= oy + 0.5:
        rect = (rect[0], 0.0, rect[2], rect[3] + rect[1])    # the first line: with the space above it
    R.send(obj, "scrollRectToVisible:", fargs=rect)


@method("NSResponder", "centerSelectionInVisibleArea:")
def _tv_center(R, obj, sel):
    if not R.is_kind(obj, "NSTextView"):
        return
    e = current(R, obj)
    _x, y, _w, h = e.caret_rect(e.head)
    seen = appkit.visible_rect(R, view(R, obj))
    R.send(obj, "scrollRectToVisible:", fargs=(0.0, max(0.0, y - (seen[3] - h) / 2), 1.0, seen[3]))


# ======================================================================= focus, keyboard and mouse

@method("NSText", "acceptsFirstResponder")
def _text_accepts(R, obj, sel):
    R.ret(1 if text_view(R, obj).selectable else 0)


@method("NSText", "becomeFirstResponder")
def _text_become(R, obj, sel):
    e = text_view(R, obj)
    e.changed = False
    e.redraw()
    R.ret(1)


@method("NSText", "resignFirstResponder")
def _text_resign(R, obj, sel):
    e = text_view(R, obj)
    if e.changed:
        d = bag_value(R, obj, "delegate")
        if d and R.responds(d, "textShouldEndEditing:") and not R.send(d, "textShouldEndEditing:", obj) & 0xFF:
            return R.ret(0)
        e.changed = False
        e.marked, e.record = None, 0
        e.tell("textDidEndEditing:", "NSTextDidEndEditingNotification",
               new_dictionary(R, [(new_string(R, "NSTextMovement"), new_number(R, 0, "q"))]))
    e.redraw()
    R.ret(1)


@method("NSTextView", "acceptsFirstMouse:")
def _tv_first_mouse(R, obj, sel):
    R.ret(0)


def link_at(R: Runtime, e: TextEditor, x: float, y: float) -> Tuple[int, int]:
    """(link, character) under a point, or (0, 0)."""
    ox, oy = e.corner
    lay = e.lines
    if not e.text or y - oy >= lay.height:
        return 0, 0
    i, across = lay.index_at(x - ox, y - oy)
    if across >= 1.0 or i >= len(e.text):
        return 0, 0
    return attribute(R, e.content.run_at(i)[2], "NSLink"), i


@method("NSTextView", "clickedOnLink:atIndex:")
def _tv_clicked_link(R, obj, sel):
    link, at, d = R.x(2), R.x(3), bag_value(R, obj, "delegate")
    if d and R.responds(d, "textView:clickedOnLink:atIndex:"):
        if R.send(d, "textView:clickedOnLink:atIndex:", obj, link, at) & 0xFF:
            return
    url = link if R.is_kind(link, "NSURL") else R.send(R.host("NSURL").addr, "URLWithString:", link)
    if url:
        R.send(R.send(R.host("NSWorkspace").addr, "sharedWorkspace"), "openURL:", url)


@method("NSTextView", "mouseDown:")
def _tv_mouse_down(R, obj, sel):
    from .appkit_events import DRAGGED, SHIFT, UP, _info, next_event

    e, ev = current(R, obj), R.x(2)
    if not e.selectable:
        return R.send(obj, "mouseDown:", ev, cls=R.host("NSView"))
    if e.stale:
        e.fit()
    info = _info(R, ev)
    x, y = from_window(R, obj, *info["location"])
    clicks = info.get("clicks", 1)
    link, at = link_at(R, e, x, y)
    pos = _at_point(R, e, x, y)
    if link and clicks == 1 and not info.get("flags", 0) & SHIFT:
        ev = next_event(R, 1 << DRAGGED | 1 << UP, None, True)
        if not ev or _info(R, ev)["type"] == UP:
            return R.send(obj, "clickedOnLink:atIndex:", link, e.content.units(at))
    e.granularity = CHARACTER if clicks < 2 else WORD if clicks == 2 else PARAGRAPH
    a = e.content
    if e.granularity == WORD and pos and pos >= len(a.text):
        pos = len(a.text) - 1
    first = (e.start, e.end) if info.get("flags", 0) & SHIFT and clicks < 2 else None

    def choose(to: int, still: bool) -> None:
        lo, hi = (min(origin[0], to), max(origin[1], to))
        e.backwards = to < origin[0]
        loc = a.units(lo)
        if e.granularity:
            loc, n, _d = R.send(obj, "selectionRangeForProposedRange:granularity:", loc, a.units(hi) - loc,
                                e.granularity, full=True)
        else:
            n = a.units(hi) - loc
        if _own(R, obj, "setSelectedRange:"):
            R.send(obj, "setSelectedRange:", loc, n)
        else:
            R.send(obj, "setSelectedRange:affinity:stillSelecting:", loc, n, 0, int(still))
    origin = (pos, pos)
    if first:                                               # Shift: from the far end of what is selected
        fixed = e.anchor
        origin = (fixed, fixed)
    e.record = 0
    choose(pos, True)
    while True:
        ev = next_event(R, 1 << DRAGGED | 1 << UP, None, True)
        if not ev or _info(R, ev)["type"] == UP:
            break
        R.send(obj, "autoscroll:", ev)
        to = _at_point(R, e, *from_window(R, obj, *_info(R, ev)["location"]))
        if to != pos:
            pos = to
            choose(pos, True)
    a = e.content
    choose(pos, False)
    if e.granularity and ev:
        e.granularity = CHARACTER


@method("NSTextView", "menuForEvent:")
def _tv_menu(R, obj, sel):
    from .appkit_events import _info

    ev = R.x(2)
    kept = R.send(obj, "menu")
    e = current(R, obj)
    x, y = from_window(R, obj, *_info(R, ev)["location"]) if ev else (0.0, 0.0)
    pos = _at_point(R, e, x, y)
    if ev and not e.start <= pos <= e.end and e.selectable:
        e.select(*word_at(e.text, pos)) if e.text else None
    menu = kept
    if not menu:
        menu = R.send(R.send(R.host("NSMenu").addr, "alloc"), "initWithTitle:", new_string(R, ""))
        for title, action in (("Cut", "cut:"), ("Copy", "copy:"), ("Paste", "paste:")):
            R.send(menu, "addItemWithTitle:action:keyEquivalent:", new_string(R, title), R.sel(action),
                   new_string(R, ""))
    d = bag_value(R, obj, "delegate")
    if d and ev and R.responds(d, "textView:menu:forEvent:atIndex:"):
        menu = R.send(d, "textView:menu:forEvent:atIndex:", obj, menu, ev, e.content.units(pos))
    R.ret(menu)


@method("NSText", "validateMenuItem:", "validateUserInterfaceItem:")
def _text_validate(R, obj, sel):
    from .appkit_text import editor

    e = editor(R, obj)
    item = R.x(2)
    action = R.sel_name(R.send(item, "action")) if item else ""
    if e is None:
        return R.ret(1)
    editable = getattr(e, "editable", True)
    picked = e.start != e.end
    if action in ("copy:", "delete:", "copyFont:", "copyRuler:"):
        return R.ret(1 if picked and (editable or action != "delete:") else 0)
    if action == "cut:":
        return R.ret(1 if picked and editable else 0)
    if action.startswith("paste"):
        pb = _pasteboard(R)
        return R.ret(1 if editable and R.send(pb, "stringForType:", new_string(R, "public.utf8-plain-text")) else 0)
    if action in ("selectAll:", "performFindPanelAction:", "performTextFinderAction:"):
        return R.ret(1)
    R.ret(1 if editable or action not in ("uppercaseWord:", "lowercaseWord:", "capitalizeWord:", "alignLeft:",
                                          "alignRight:", "alignCenter:", "underline:", "changeFont:") else 0)


# ======================================================================= the pasteboard

STRING, RTF = "public.utf8-plain-text", "public.rtf"


@method("NSTextView", "writablePasteboardTypes", "readablePasteboardTypes", "acceptableDragTypes")
def _tv_pasteboard_types(R, obj, sel):
    R.ret(new_array(R, [new_string(R, t) for t in ([RTF] if text_view(R, obj).rich else []) + [STRING]]))


@method("NSTextView", "writeSelectionToPasteboard:types:", "writeSelectionToPasteboard:type:")
def _tv_write(R, obj, sel):
    from .richtext import rtf_from

    e, pb = current(R, obj), R.x(2)
    if e.start == e.end:
        return R.ret(0)
    types = _items(R, R.x(3)) if sel.endswith("types:") else [R.x(3)]
    part = e.content.slice(e.start, e.end)
    done = 0
    for t in types:
        name = py_str(R, t)
        if name in (STRING, "NSStringPboardType"):
            done = R.send(pb, "setString:forType:", new_string(R, part.text), t) & 0xFF
        elif name in (RTF, "NeXT Rich Text Format v1.0 pasteboard type") and e.rich:
            from .foundation_extras import new_data

            done = R.send(pb, "setData:forType:", new_data(R, rtf_from(R, part)), t) & 0xFF
    R.ret(done)


@method("NSTextView", "readSelectionFromPasteboard:", "readSelectionFromPasteboard:type:")
def _tv_read(R, obj, sel):
    e, pb = current(R, obj), R.x(2)
    if sel.endswith("type:"):
        kinds = [py_str(R, R.x(3))]
    else:
        kinds = [py_str(R, t) for t in _items(R, R.send(obj, "readablePasteboardTypes"))]
    for kind in kinds:
        if kind == RTF and e.rich:
            data = R.send(pb, "dataForType:", new_string(R, kind))
            if data:
                from .foundation_extras import data_bytes
                from .richtext import parse_rtf

                return R.ret(1 if e.put(e.start, e.end, parse_rtf(R, data_bytes(R, data))) else 0)
        elif kind in (STRING, "NSStringPboardType"):
            s = R.send(pb, "stringForType:", new_string(R, STRING))
            if s:
                R.send(obj, "insertText:replacementRange:", s, NOT_FOUND, 0)
                return R.ret(1)
    R.ret(0)


@method("NSTextView", "copy:", "cut:")
def _tv_copy(R, obj, sel):
    from .appkit_text import editor

    e = editor(R, obj)
    if not isinstance(e, TextEditor):
        return R.send(obj, sel, R.x(2), cls=R.host("NSText"))
    if e.start == e.end:
        return
    pb = _pasteboard(R)
    R.send(pb, "clearContents")
    R.send(obj, "writeSelectionToPasteboard:types:", pb, R.send(obj, "writablePasteboardTypes"))
    if sel == "cut:":
        e.record = 0
        e.insert("")


@method("NSTextView", "paste:", "pasteAsPlainText:", "pasteAsRichText:")
def _tv_paste(R, obj, sel):
    from .appkit_text import editor

    e = editor(R, obj)
    if not isinstance(e, TextEditor):
        return R.send(obj, "paste:", R.x(2), cls=R.host("NSText"))
    if not e.editable:
        return
    e.record = 0
    pb = _pasteboard(R)
    if sel == "pasteAsPlainText:":
        R.send(obj, "readSelectionFromPasteboard:type:", pb, new_string(R, STRING))
    else:
        R.send(obj, "readSelectionFromPasteboard:", pb)
    e.record = 0


@method("NSTextView", "copyFont:", "pasteFont:", "copyRuler:", "pasteRuler:")
def _tv_copy_style(R, obj, sel):
    e = current(R, obj)
    kind = "font" if "Font" in sel else "ruler"
    if sel.startswith("copy"):
        R.state[("copied-style", kind)] = e.attributes_here()
        return
    have = entries(R, R.state.get(("copied-style", kind), 0))
    pairs = {k: v for k, v in have.items() if (k[1] == "NSParagraphStyle") == (kind == "ruler")}
    if pairs:
        _restyle(R, e, lambda attrs: merge(R, attrs, pairs), kind == "ruler")


# ======================================================================= styles from menus

def _restyle(R: Runtime, e: TextEditor, change, paragraphs: bool = False) -> None:
    """Change the attributes of the selection, or of what is typed next."""
    from .attributed import change_attributes

    a = e.content
    lo, hi = paragraph(a.text, e.start, e.end) if paragraphs else (e.start, e.end)
    loc = a.units(lo)
    n = a.units(hi) - loc
    if n:
        if not e.allowed(loc, n, None):
            return
        change_attributes(R, e.storage, loc, n, change)
        R.send(e.obj, "didChangeText")
    e.set_typing(change(e.attributes_here()))


@method("NSText", "underline:")
def _text_underline(R, obj, sel):
    e = current(R, obj)
    on = attribute(R, e.attributes_here(), "NSUnderline")
    on = bool(on and R.state[on][0])
    key = ("s", "NSUnderline")
    _restyle(R, e, lambda k: without(R, k, key) if on else merge(R, k, {key: (0, new_number(R, 1, "q"))}))


@method("NSText", "superscript:", "subscript:", "unscript:")
def _text_script(R, obj, sel):
    e, key = current(R, obj), ("s", "NSSuperScript")
    step = {"superscript:": 1, "subscript:": -1, "unscript:": 0}[sel]
    _restyle(R, e, lambda k: merge(R, k, {key: (0, new_number(R, step, "q"))}) if step else without(R, k, key))


@method("NSText", "changeFont:")
def _text_change_font(R, obj, sel):
    e, fm = current(R, obj), R.x(2) or R.send(R.host("NSFontManager").addr, "sharedFontManager")
    if not e.editable:
        return

    def change(attrs):
        old = attribute(R, attrs, "NSFont") or attribute(R, _default_attributes(R), "NSFont")
        return merge(R, attrs, {("s", "NSFont"): (0, R.send(fm, "convertFont:", old))})
    if e.rich:
        _restyle(R, e, change)
    else:
        _give(R, obj, "NSFont", attribute(R, change(e.attributes_here()), "NSFont"), *_whole(R, obj))


@method("NSTextView", "changeColor:")
def _tv_change_color(R, obj, sel):
    e, color = current(R, obj), R.send(R.x(2), "color") if R.x(2) else 0
    if color and e.editable and e.rich:
        _restyle(R, e, lambda k: merge(R, k, {("s", "NSColor"): (0, color)}))


@method("NSTextView", "changeAttributes:")
def _tv_change_attributes(R, obj, sel):
    e, sender = current(R, obj), R.x(2)
    if e.editable:
        _restyle(R, e, lambda k: attributes(R, R.send(sender, "convertAttributes:", _or_empty(R, k))))


# ---- rich text in and out

@method("NSText", "RTFFromRange:", "RTFDFromRange:")
def _text_rtf(R, obj, sel):
    from .foundation_extras import new_data
    from .richtext import rtf_from

    a = current(R, obj).content
    R.ret(new_data(R, rtf_from(R, a.slice(a.index(R.x(2)), a.index(R.x(2) + R.x(3))))))


@method("NSText", "replaceCharactersInRange:withRTF:", "replaceCharactersInRange:withRTFD:")
def _text_replace_rtf(R, obj, sel):
    from .foundation_extras import data_bytes
    from .richtext import parse_rtf

    replace_text(R, current(R, obj).storage, R.x(2), R.x(3), parse_rtf(R, data_bytes(R, R.x(4))))


@method("NSText", "readRTFDFromFile:", "writeRTFDToFile:atomically:")
def _text_rtfd(R, obj, sel):
    import os

    from .libsystem import host_path_str
    from .richtext import parse_rtf, rtf_from

    path = host_path_str(py_str(R, R.x(2)))
    e = current(R, obj)
    if sel.startswith("read"):
        path = os.path.join(path, "TXT.rtf") if os.path.isdir(path) else path
        try:
            data = open(path, "rb").read()
        except OSError:
            return R.ret(0)
        new = parse_rtf(R, data) if data.startswith(b"{\\rtf") else AttributedText(data.decode("utf-8", "replace"),
                                                                                  e.default)
        replace_text(R, e.storage, 0, e.content.length, new)
        return R.ret(1)
    try:
        with open(path, "wb") as f:
            f.write(rtf_from(R, e.content))
    except OSError:
        return R.ret(0)
    R.ret(1)


# ======================================================================= finding text

FIND_TEXT = "find-text"


def find(R: Runtime, e: TextEditor, forward: bool = True) -> bool:
    what = R.state.get(FIND_TEXT, "")
    text = e.text.lower()
    if not what:
        return False
    what = what.lower()
    if forward:
        at = text.find(what, e.end)
        at = text.find(what) if at < 0 else at
    else:
        at = text.rfind(what, 0, e.start)
        at = text.rfind(what) if at < 0 else at
    if at < 0:
        e.beep()
        return False
    e.select(at, at + len(what))
    return True


@method("NSTextView", "performFindPanelAction:", "performTextFinderAction:")
def _tv_find(R, obj, sel):
    e, sender = current(R, obj), R.x(2)
    action = R.send(sender, "tag") if sender else 1
    if action == 7:                                          # use the selection
        R.state[FIND_TEXT] = e.text[e.start:e.end]
    elif action in (2, 3):
        find(R, e, action == 2)
    elif action == 1:
        got = gui(R).ask_text("Find", "Find:", R.state.get(FIND_TEXT, "")) if hasattr(gui(R), "ask_text") else None
        if got:
            R.state[FIND_TEXT] = got
            find(R, e)


# ======================================================================= settings that are only kept

_KEPT = {"isRulerVisible": 0, "usesRuler": 0, "usesInspectorBar": 0, "usesFontPanel": 1, "importsGraphics": 0,
         "allowsImageEditing": 0, "allowsDocumentBackgroundColorChange": 0, "smartInsertDeleteEnabled": 0,
         "isAutomaticQuoteSubstitutionEnabled": 0, "isAutomaticLinkDetectionEnabled": 0,
         "isAutomaticDataDetectionEnabled": 0, "isAutomaticDashSubstitutionEnabled": 0,
         "isAutomaticTextReplacementEnabled": 0, "isAutomaticSpellingCorrectionEnabled": 0,
         "isAutomaticTextCompletionEnabled": 0, "isContinuousSpellCheckingEnabled": 0, "isGrammarCheckingEnabled": 0,
         "acceptsGlyphInfo": 0, "displaysLinkToolTips": 1, "usesFindBar": 0, "usesFindPanel": 1,
         "isIncrementalSearchingEnabled": 0, "usesAdaptiveColorMappingForDarkAppearance": 0,
         "usesRolloverButtonForSelection": 0, "enabledTextCheckingTypes": 0, "layoutOrientation": 0,
         "baseWritingDirection": (1 << 64) - 1}


@method("NSText", *_KEPT)
def _text_kept(R, obj, sel):
    key = sel[2].lower() + sel[3:] if sel.startswith("is") else sel
    R.ret(bag_value(R, obj, key, _KEPT[sel]))


@method("NSTextView", "orderFrontLinkPanel:", "orderFrontListPanel:", "orderFrontSpacingPanel:",
        "orderFrontTablePanel:", "orderFrontSubstitutionsPanel:", "checkTextInDocument:", "checkTextInSelection:",
        "checkSpelling:", "showGuessPanel:", "startSpeaking:", "stopSpeaking:", "toggleRuler:", "outline:",
        "updateRuler", "updateFontPanel", "updateDragTypeRegistration", "updateTouchBarItemIdentifiers",
        "updateTextTouchBarItems", "updateCandidates", "toggleQuickLookPreviewPanel:", "showFindIndicatorForRange:",
        "setSpellingState:range:", "handleTextCheckingResults:forRange:types:options:orthography:wordCount:",
        "checkTextInRange:types:options:", "cleanUpAfterDragOperation", "raiseBaseline:", "lowerBaseline:")
def _tv_nothing(R, obj, sel):
    pass


_TOGGLES = {f"toggle{n}:": n[0].lower() + n[1:] for n in (
    "ContinuousSpellChecking", "GrammarChecking", "SmartInsertDelete", "AutomaticQuoteSubstitution",
    "AutomaticLinkDetection", "AutomaticDataDetection", "AutomaticDashSubstitution", "AutomaticTextReplacement",
    "AutomaticSpellingCorrection", "AutomaticTextCompletion")}


@method("NSTextView", *_TOGGLES)
def _tv_toggle(R, obj, sel):
    key = _TOGGLES[sel] + "Enabled"
    _set_bag(R, obj, key, 0 if bag_value(R, obj, key) & 0xFF else 1)


@method("NSTextView", "characterRangeForGlyphRange:", "spellCheckerDocumentTag")
def _tv_tag(R, obj, sel):
    if sel.startswith("character"):
        return _ret_range(R, R.x(2), R.x(3))
    R.ret(obj & 0x7FFFFFFF)


@method("NSTextView", "delegate")
def _tv_delegate(R, obj, sel):
    R.ret(bag_value(R, obj, "delegate"))


@method("NSTextView", "setDelegate:")
def _tv_set_delegate(R, obj, sel):
    _set_bag(R, obj, "delegate", R.x(2))


@_new("NSTextView", "quickLookPreviewableItemsInRanges:", "candidateListTouchBarItem", "allowedInputSourceLocales")
def _tv_none(R, obj, sel):
    R.ret(0)



@method("NSTextView", "attributedString")
def _tv_attributed(R, obj, sel):
    R.ret(text_view(R, obj).storage or new_attributed(R, AttributedText()))

"""The text system under NSTextView: NSTextStorage, NSLayoutManager, NSTextContainer, paragraph styles, tab stops
and attachments, and what NSString and NSAttributedString do with it (drawing and measuring).

A glyph is a character here, so glyph indexes and character indexes are the same UTF-16 indexes.
"""

from __future__ import annotations

import struct
from typing import List, Optional, Tuple

from . import appkit
from .appkit import painter, rect_args
from .appkit_extras import APPKIT_MODULES, _color_rgba, _img, bag_value, draw_image
from .attributed import (NOT_FOUND, AttributedText, _atext, _or_empty, _own, _write_range, attribute, attributes, entries,
                         merge, without)
from .foundation import classmethod_, method, new_array, post_notification, py_str, py_value
from .foundation_collections import _items, _stop_cell, _stopped
from .graphics import ScaledPainter, scale_of
from .objc import _HOST_CLASSES, Runtime, call_block, host_class
from .textlayout import ASCENT, FAR, Layout, default_line_height

APPKIT_MODULES.add("appkit_textkit")
for _n, _s in (("NSParagraphStyle", "NSObject"), ("NSMutableParagraphStyle", "NSParagraphStyle"),
               ("NSTextTab", "NSObject"), ("NSTextAttachment", "NSObject"), ("NSTextAttachmentCell", "NSCell"),
               ("NSTextBlock", "NSObject"), ("NSTextTableBlock", "NSTextBlock"), ("NSTextTable", "NSTextBlock"),
               ("NSTextList", "NSObject"), ("NSGlyphGenerator", "NSObject"), ("NSTypesetter", "NSObject"),
               ("NSATSTypesetter", "NSTypesetter"), ("NSStringDrawingContext", "NSObject")):
    if _n not in _HOST_CLASSES:
        host_class(_n, _s)


def signed(v: int) -> int:
    return v - (1 << 64) if v >> 63 else v


# ======================================================================= paragraph styles and tab stops

_NUMBERS = ("lineSpacing", "paragraphSpacing", "paragraphSpacingBefore", "headIndent", "tailIndent",
            "firstLineHeadIndent", "minimumLineHeight", "maximumLineHeight", "lineHeightMultiple", "defaultTabInterval",
            "tighteningFactorForTruncation")
_INTEGERS = {"alignment": 4, "lineBreakMode": 0, "baseWritingDirection": (1 << 64) - 1, "headerLevel": 0,
             "allowsDefaultTighteningForTruncation": 0, "usesDefaultHyphenation": 0}


@classmethod_("NSParagraphStyle", "defaultParagraphStyle")
def _para_default(R, cls, sel):
    obj = R.data_cells.get("default_paragraph")
    if obj is None:
        obj = R.data_cells["default_paragraph"] = R.alloc(R.host("NSParagraphStyle"))
    R.ret(obj)


@classmethod_("NSParagraphStyle", "defaultWritingDirectionForLanguage:")
def _para_direction(R, cls, sel):
    lang = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(1 if lang[:2] in ("ar", "he", "fa", "ur") else 0)


@method("NSParagraphStyle", "copy", "copyWithZone:", "mutableCopy", "mutableCopyWithZone:")
def _para_copy(R, obj, sel):
    mutable = sel.startswith("mutable")
    if not mutable and not R.is_kind(obj, "NSMutableParagraphStyle"):
        return R.ret(obj)
    new = R.alloc(R.host("NSMutableParagraphStyle" if mutable else "NSParagraphStyle"))
    R.state[("props", new)] = dict(R.state.get(("props", obj), {}))
    R.ret(new)


@method("NSMutableParagraphStyle", "setParagraphStyle:")
def _para_set(R, obj, sel):
    R.state[("props", obj)] = dict(R.state.get(("props", R.x(2)), {}))


@method("NSParagraphStyle", *_INTEGERS)
def _para_ints(R, obj, sel):
    R.ret(bag_value(R, obj, sel, _INTEGERS[sel]))


@method("NSParagraphStyle", *_NUMBERS)
def _para_floats(R, obj, sel):
    v = R.state.get(("props", obj), {}).get(sel)
    R.ret_d(v[1] if v else 0.0)


@method("NSParagraphStyle", "hyphenationFactor")
def _para_hyphenation(R, obj, sel):
    R.ret_f(R.state.get(("props", obj), {}).get(sel, (0, 0.0))[1])


@method("NSParagraphStyle", "textBlocks", "textLists")
def _para_lists(R, obj, sel):
    R.ret(bag_value(R, obj, sel) or new_array(R, []))


def _new_tab(R: Runtime, location: float, align: int = 0) -> int:
    t = R.alloc(R.host("NSTextTab"))
    R.state[("tab", t)] = (location, align, 0)
    return t


@method("NSParagraphStyle", "tabStops")
def _para_tabs(R, obj, sel):
    kept = bag_value(R, obj, "tabStops")
    if not kept:                                          # a Mac's default: twelve stops, 28 points apart
        kept = R.data_cells.get("default-tabs")
        if kept is None:
            kept = R.data_cells["default-tabs"] = new_array(R, [_new_tab(R, 28.0 * i) for i in range(1, 13)])
    R.ret(kept)


def _set_bag(R: Runtime, obj: int, key: str, x: int = 0, d: float = 0.0) -> None:
    R.state.setdefault(("props", obj), {})[key] = (x, d)


@method("NSMutableParagraphStyle", "setTabStops:")
def _para_set_tabs(R, obj, sel):
    _set_bag(R, obj, "tabStops", R.send(R.x(2), "copy") if R.x(2) else 0)


@method("NSMutableParagraphStyle", "addTabStop:", "removeTabStop:")
def _para_change_tab(R, obj, sel):
    tab, items = R.x(2), list(_items(R, R.send(obj, "tabStops")))
    if sel == "addTabStop:":
        items = sorted(items + [tab], key=lambda t: R.state.get(("tab", t), (0.0,))[0])
    else:
        at = R.state.get(("tab", tab), (0.0,))[0]
        items = [t for t in items if t != tab and R.state.get(("tab", t), (0.0,))[0] != at]
    _set_bag(R, obj, "tabStops", new_array(R, items))


@method("NSParagraphStyle", "isEqual:")
def _para_equal(R, obj, sel):
    other = R.x(2)
    if not other or not R.is_kind(other, "NSParagraphStyle"):
        return R.ret(0)

    def look(o):
        bag = dict(R.state.get(("props", o), {}))
        tabs = bag.pop("tabStops", None)
        tabs = tuple(R.state.get(("tab", t), (0.0, 0))[:2] for t in _items(R, tabs[0])) if tabs and tabs[0] else None
        return {k: v[1] if k in _NUMBERS else v[0] for k, v in bag.items()
                if (v[1] if k in _NUMBERS else v[0] != _INTEGERS.get(k, 0))}, tabs
    R.ret(1 if look(obj) == look(other) else 0)


@method("NSParagraphStyle", "hash")
def _para_hash(R, obj, sel):
    R.ret(7)


@method("NSTextTab", "initWithTextAlignment:location:options:", "initWithType:location:")
def _tab_init(R, obj, sel):
    kind = R.x(2)
    if sel.startswith("initWithType"):
        kind = {0: 0, 1: 2, 2: 1, 3: 3}.get(kind, 0)
    R.state[("tab", obj)] = (R.d(0), kind, R.x(3) if "options" in sel else 0)
    R.ret(obj)


@method("NSTextTab", "location", "alignment", "tabStopType", "options")
def _tab_get(R, obj, sel):
    location, align, options = R.state.get(("tab", obj), (0.0, 0, 0))
    if sel == "location":
        return R.ret_d(location)
    R.ret(align if sel == "alignment" else {0: 0, 2: 1, 1: 2, 3: 3}.get(align, 0) if sel == "tabStopType" else
          _or_empty(R, options))


@method("NSTextTab", "copy", "copyWithZone:")
def _tab_copy(R, obj, sel):
    R.ret(obj)


@method("NSTextTab", "isEqual:")
def _tab_equal(R, obj, sel):
    R.ret(1 if R.state.get(("tab", obj), 0)[:2] == R.state.get(("tab", R.x(2)), (None,))[:2] else 0)


# ======================================================================= attachments

@method("NSTextAttachment", "init", "initWithFileWrapper:", "initWithData:ofType:")
def _attachment_init(R, obj, sel):
    if sel == "initWithFileWrapper:" and R.x(2):
        _set_bag(R, obj, "fileWrapper", R.x(2))
    elif sel == "initWithData:ofType:":
        _set_bag(R, obj, "contents", R.x(2))
        _set_bag(R, obj, "fileType", R.x(3))
    R.ret(obj)


@method("NSTextAttachment", "setBounds:")
def _attachment_set_bounds(R, obj, sel):
    R.state[("attachment-bounds", obj)] = rect_args(R)


@method("NSTextAttachment", "bounds")
def _attachment_bounds(R, obj, sel):
    R.ret_d(*R.state.get(("attachment-bounds", obj), (0.0,) * 4))


def _attachment_image(R: Runtime, obj: int) -> int:
    img = bag_value(R, obj, "image")
    data = bag_value(R, obj, "contents")
    wrapper = bag_value(R, obj, "fileWrapper")
    if not img and not data and wrapper and R.responds(wrapper, "regularFileContents"):
        data = R.send(wrapper, "regularFileContents")
    if not img and data:
        img = R.send(R.send(R.host("NSImage").addr, "alloc"), "initWithData:", data)
        if img:
            _set_bag(R, obj, "image", img)
    return img


@method("NSTextAttachment", "image", "contents", "fileType", "fileWrapper")
def _attachment_get(R, obj, sel):
    R.ret(_attachment_image(R, obj) if sel == "image" else bag_value(R, obj, sel))


@method("NSTextAttachment", "attachmentCell")
def _attachment_cell(R, obj, sel):
    cell = bag_value(R, obj, "attachmentCell")
    if not cell:
        cell = R.send(R.send(R.host("NSTextAttachmentCell").addr, "alloc"), "init")
        img = _attachment_image(R, obj)
        if img:
            _set_bag(R, cell, "image", img)
        _set_bag(R, cell, "attachment", obj)
        _set_bag(R, obj, "attachmentCell", cell)
    R.ret(cell)


@method("NSTextAttachment", "setAttachmentCell:")
def _attachment_set_cell(R, obj, sel):
    _set_bag(R, obj, "attachmentCell", R.x(2))
    if R.x(2) and R.responds(R.x(2), "setAttachment:"):
        R.send(R.x(2), "setAttachment:", obj)


def attachment_size(R: Runtime, obj: int) -> Tuple[float, float, float]:
    """(width, height, how far its bottom is above the baseline)."""
    bounds = R.state.get(("attachment-bounds", obj))
    if bounds and bounds[2] and bounds[3]:
        return bounds[2], bounds[3], bounds[1]
    cell = bag_value(R, obj, "attachmentCell")
    if cell and R.lookup(R.class_of(cell), "cellSize")[0] == "guest" or cell and not _attachment_image(R, obj):
        _x, _y, d = R.send(cell, "cellSize", full=True)
        drop = R.send(cell, "cellBaselineOffset", full=True)[2][1]
        return d[0], d[1], drop
    img = _attachment_image(R, obj)
    if img:
        w, h = _img(R, img).size
        return w, h, 0.0
    return (32.0, 32.0, 0.0) if bag_value(R, obj, "fileWrapper") else (0.0, 0.0, 0.0)


def draw_attachment(R: Runtime, p, obj: int, rect, index: int) -> None:
    """rect is in the painter's coordinates."""
    cell, img = bag_value(R, obj, "attachmentCell"), _attachment_image(R, obj)
    v = appkit.app_state(R).paint_view
    if cell and v is not None and (R.class_of(cell).guest or not img):
        x, y, w, h = rect
        ox, oy = v.origin
        frame = (x + ox, y + oy if v.flipped else v.frame[3] - y - h + oy, w, h)
        with appkit.painting(R, v, p):
            if _own(R, cell, "drawWithFrame:inView:characterIndex:layoutManager:"):
                R.send(cell, "drawWithFrame:inView:characterIndex:layoutManager:", v.obj, index, 0, fargs=frame)
            elif _own(R, cell, "drawWithFrame:inView:characterIndex:"):
                R.send(cell, "drawWithFrame:inView:characterIndex:", v.obj, index, fargs=frame)
            else:
                R.send(cell, "drawWithFrame:inView:", v.obj, fargs=frame)
        return
    if img:
        draw_image(R, img, rect, p)
    elif bag_value(R, obj, "fileWrapper"):
        p.round_rect(rect, 4, 4, (0.8, 0.8, 0.8, 1.0), True, 1)


@method("NSTextAttachmentCell", "cellSize")
def _acell_size(R, obj, sel):
    img = bag_value(R, obj, "image")
    R.ret_d(*(_img(R, img).size if img else (0.0, 0.0)))


@method("NSTextAttachmentCell", "cellBaselineOffset")
def _acell_baseline(R, obj, sel):
    R.ret_d(0.0, 0.0)


@method("NSTextAttachmentCell", "attachment")
def _acell_attachment(R, obj, sel):
    R.ret(bag_value(R, obj, "attachment"))


@method("NSTextAttachmentCell", "cellFrameForTextContainer:proposedLineFragment:glyphPosition:characterIndex:")
def _acell_frame(R, obj, sel):
    w, h = R.send(obj, "cellSize", full=True)[2][:2]
    x, y = R.send(obj, "cellBaselineOffset", full=True)[2][:2]
    R.ret_d(x, y, w, h)


@method("NSTextAttachmentCell", "wantsToTrackMouse", "wantsToTrackMouseForEvent:inRect:ofView:atCharacterIndex:")
def _acell_tracks(R, obj, sel):
    R.ret(1)


@method("NSTextAttachmentCell", "trackMouse:inRect:ofView:atCharacterIndex:untilMouseUp:")
def _acell_track(R, obj, sel):
    R.ret(0)


@method("NSTextAttachmentCell", "drawWithFrame:inView:characterIndex:",
        "drawWithFrame:inView:characterIndex:layoutManager:")
def _acell_draw(R, obj, sel):
    R.send(obj, "drawWithFrame:inView:", R.x(2), fargs=rect_args(R))


# ======================================================================= NSTextStorage

class Storage:
    def __init__(self):
        self.managers: List[int] = []
        self.depth = 0
        self.mask = 0
        self.start = self.end = self.delta = 0          # what changed, in the new text (UTF-16)
        self.processing = False


def storage(R: Runtime, obj: int) -> Storage:
    st = R.state.get(("storage", obj))
    if st is None:
        st = R.state[("storage", obj)] = Storage()
    return st


@method("NSTextStorage", "beginEditing", "endEditing")
def _storage_editing(R, obj, sel):
    st = storage(R, obj)
    st.depth += 1 if sel == "beginEditing" else -1
    if st.depth <= 0:
        st.depth = 0
        if st.mask and not st.processing:
            R.send(obj, "processEditing")


@method("NSTextStorage", "edited:range:changeInLength:")
def _storage_edited(R, obj, sel):
    st = storage(R, obj)
    mask, loc, n, delta = R.x(2), R.x(3), R.x(4), signed(R.x(5))
    if st.mask:
        st.start, st.end = min(st.start, loc), max(st.end, loc + n) + delta
        st.delta += delta
    else:
        st.start, st.end, st.delta = loc, loc + n + delta, delta
    st.mask |= mask
    if not st.depth and not st.processing:
        R.send(obj, "processEditing")


@method("NSTextStorage", "processEditing")
def _storage_process(R, obj, sel):
    st = storage(R, obj)
    if st.processing or not st.mask:
        return
    st.processing = True
    try:
        for when in ("Will", "Did"):
            d = bag_value(R, obj, "delegate")
            ask = f"textStorage:{when.lower()}ProcessEditing:range:changeInLength:"
            if d and R.responds(d, ask):
                R.send(d, ask, obj, st.mask, st.start, st.end - st.start, st.delta & 0xFFFFFFFFFFFFFFFF)
            old = f"textStorage{when}ProcessEditing:"
            name = f"NSTextStorage{when}ProcessEditingNotification"
            if d and R.responds(d, old):
                note = R.alloc(R.host("NSNotification"))
                from .foundation import new_string

                R.state[note] = (new_string(R, name), obj, 0)
                R.send(d, old, note)
            post_notification(R, name, obj)
            if when == "Will":
                R.send(obj, "fixAttributesInRange:", st.start, st.end - st.start)
        for lm in list(st.managers):
            told = "processEditingForTextStorage:edited:range:changeInLength:invalidatedRange:"
            if _own(R, lm, told):
                sp = R.m.sp                                    # the invalidated range goes on the stack
                R.m.write(sp - 32, struct.pack("<QQ", st.start, st.end - st.start))
                R.m.sp = sp - 32
                try:
                    R.send(lm, told, obj, st.mask, st.start, st.end - st.start, st.delta & 0xFFFFFFFFFFFFFFFF, st.start,
                           st.end - st.start)
                finally:
                    R.m.sp = sp
            else:
                manager(R, lm).edited(st.mask, st.start, st.end, st.delta)
    finally:
        st.mask, st.processing = 0, False
        st.start = st.end = st.delta = 0


@method("NSTextStorage", "editedMask", "changeInLength")
def _storage_mask(R, obj, sel):
    st = storage(R, obj)
    R.ret(st.mask if sel == "editedMask" else st.delta & 0xFFFFFFFFFFFFFFFF)


@method("NSTextStorage", "editedRange")
def _storage_range(R, obj, sel):
    st = storage(R, obj)
    R.ret(st.start if st.mask else NOT_FOUND)
    R.m.set_x(1, st.end - st.start)


@method("NSTextStorage", "layoutManagers")
def _storage_managers(R, obj, sel):
    R.ret(new_array(R, storage(R, obj).managers))


@method("NSTextStorage", "addLayoutManager:", "removeLayoutManager:")
def _storage_add_manager(R, obj, sel):
    st, lm = storage(R, obj), R.x(2)
    if sel.startswith("remove"):
        if lm in st.managers:
            st.managers.remove(lm)
            if manager(R, lm).storage == obj:
                manager(R, lm).set_storage(0)
    elif lm and lm not in st.managers:
        st.managers.append(lm)
        manager(R, lm).set_storage(obj)


@method("NSTextStorage", "ensureAttributesAreFixedInRange:", "invalidateAttributesInRange:")
def _storage_fixed(R, obj, sel):
    pass


@method("NSTextStorage", "fixesAttributesLazily")
def _storage_lazily(R, obj, sel):
    R.ret(1)


@method("NSTextStorage", "copy", "copyWithZone:")
def _storage_copy(R, obj, sel):
    from .attributed import new_attributed

    R.ret(new_attributed(R, _atext(R, obj).copy()))


@method("NSTextStorage", "font", "foregroundColor")
def _storage_font(R, obj, sel):
    a = _atext(R, obj)
    R.ret(attribute(R, a.run_at(0)[2], "NSFont" if sel == "font" else "NSColor") if a.runs else 0)


@method("NSTextStorage", "setFont:", "setForegroundColor:")
def _storage_set_font(R, obj, sel):
    value, name = R.x(2), "NSFont" if sel == "setFont:" else "NSColor"
    whole = R.send(obj, "length")
    if value and whole:
        from .foundation import new_string

        R.send(obj, "addAttribute:value:range:", new_string(R, name), value, 0, whole)


@method("NSTextStorage", "words", "paragraphs", "characters", "attributeRuns")
def _storage_parts(R, obj, sel):
    import re

    a = _atext(R, obj)
    if sel == "attributeRuns":
        spans = [(s, e) for s, e, _k in a.runs]
    elif sel == "characters":
        spans = [(i, i + 1) for i in range(len(a.text))]
    else:
        spans = [m.span() for m in re.finditer(r"\w+" if sel == "words" else r"[^\n]*\n|[^\n]+", a.text)]
    R.ret(new_array(R, [_piece(R, a.slice(*s)) for s in spans]))


def _piece(R: Runtime, a: AttributedText) -> int:
    obj = R.alloc(R.host("NSTextStorage"))
    R.state[obj] = a
    return obj


# ======================================================================= NSTextContainer

class Container:
    def __init__(self, obj: int, width: float = FAR, height: float = FAR):
        self.obj, self.width, self.height = obj, width, height
        self.padding = 5.0
        self.follows_width = self.follows_height = False
        self.manager = 0
        self.view = 0
        self.max_lines = 0
        self.mode: Optional[int] = None


def container(R: Runtime, obj: int) -> Container:
    c = R.state.get(("container", obj))
    if c is None:
        c = R.state[("container", obj)] = Container(obj)
    return c


@method("NSTextContainer", "init", "initWithSize:", "initWithContainerSize:")
def _container_init(R, obj, sel):
    c = container(R, obj)
    if sel != "init":
        c.width, c.height = R.d(0) or FAR, R.d(1) or FAR
    R.ret(obj)


def _container_changed(R: Runtime, c: Container) -> None:
    if c.manager:
        manager(R, c.manager).reshaped()


def set_container_size(R: Runtime, obj: int, width: float, height: float) -> None:
    c = container(R, obj)
    size = (width if width > 0 else FAR, height if height > 0 else FAR)
    if size != (c.width, c.height):
        c.width, c.height = size
        _container_changed(R, c)


@method("NSTextContainer", "setSize:", "setContainerSize:")
def _container_set_size(R, obj, sel):
    set_container_size(R, obj, R.d(0), R.d(1))


@method("NSTextContainer", "size", "containerSize")
def _container_size(R, obj, sel):
    c = container(R, obj)
    R.ret_d(c.width, c.height)


@method("NSTextContainer", "lineFragmentPadding")
def _container_padding(R, obj, sel):
    R.ret_d(container(R, obj).padding)


@method("NSTextContainer", "setLineFragmentPadding:")
def _container_set_padding(R, obj, sel):
    c = container(R, obj)
    c.padding = R.d(0)
    _container_changed(R, c)


@method("NSTextContainer", "widthTracksTextView", "heightTracksTextView", "isSimpleRectangularTextContainer",
        "layoutManager", "textLayoutManager", "textView", "maximumNumberOfLines", "lineBreakMode")
def _container_get(R, obj, sel):
    c = container(R, obj)
    R.ret({"widthTracksTextView": int(c.follows_width), "heightTracksTextView": int(c.follows_height),
           "isSimpleRectangularTextContainer": 1, "layoutManager": c.manager, "textLayoutManager": 0,
           "textView": c.view, "maximumNumberOfLines": c.max_lines, "lineBreakMode": c.mode or 0}[sel])


@method("NSTextContainer", "setWidthTracksTextView:", "setHeightTracksTextView:")
def _container_set_tracks(R, obj, sel):
    c, on = container(R, obj), bool(R.x(2) & 0xFF)
    if "Width" in sel:
        c.follows_width = on
    else:
        c.follows_height = on
    if on and c.view:
        from .appkit_textview import fit_container

        fit_container(R, c.view)


@method("NSTextContainer", "setMaximumNumberOfLines:", "setLineBreakMode:")
def _container_set_lines(R, obj, sel):
    c = container(R, obj)
    if "Lines" in sel:
        c.max_lines = R.x(2)
    else:
        c.mode = R.x(2)
    _container_changed(R, c)


@method("NSTextContainer", "setTextView:")
def _container_set_view(R, obj, sel):
    c = container(R, obj)
    if c.view != R.x(2):
        c.view = R.x(2)
        if c.view:
            from .appkit_textview import adopt_container

            adopt_container(R, c.view, obj)


@method("NSTextContainer", "setLayoutManager:")
def _container_set_manager(R, obj, sel):
    container(R, obj).manager = R.x(2)


@method("NSTextContainer", "replaceLayoutManager:")
def _container_replace_manager(R, obj, sel):
    new, old = R.x(2), container(R, obj).manager
    if new == old:
        return
    text = manager(R, old).storage if old else 0
    containers = list(manager(R, old).containers) if old else [obj]
    for c in containers:
        if old:
            manager(R, old).containers.remove(c)
        manager(R, new).containers.append(c)
        container(R, c).manager = new
    if text:
        R.send(text, "removeLayoutManager:", old)
        R.send(text, "addLayoutManager:", new)
    manager(R, new).reshaped(True)


@method("NSTextContainer", "containsPoint:")
def _container_contains(R, obj, sel):
    c = container(R, obj)
    R.ret(1 if 0 <= R.d(0) < c.width and 0 <= R.d(1) < c.height else 0)


@method("NSTextContainer", "exclusionPaths")
def _container_paths(R, obj, sel):
    R.ret(bag_value(R, obj, "exclusionPaths") or new_array(R, []))


@method("NSTextContainer", "lineFragmentRectForProposedRect:atIndex:writingDirection:remainingRect:")
def _container_line_rect(R, obj, sel):
    c, (x, y, w, h) = container(R, obj), rect_args(R)
    if R.x(4):
        R.m.write(R.x(4), bytes(32))
    R.ret_d(max(0.0, x), y, min(w, c.width - max(0.0, x)), h)


# ======================================================================= NSLayoutManager

class Manager:
    """A layout manager's state. Text in several containers is laid out as one column and cut into pages."""

    def __init__(self, R: Runtime, obj: int):
        self.R, self.obj = R, obj
        self.storage = 0
        self.containers: List[int] = []
        self._layout: Optional[Layout] = None
        self._text: Optional[AttributedText] = None
        self.temporary = AttributedText()        # only its runs are used
        self.has_temporary = False
        self.typing = 0
        self.font = (12.0, False)
        self._waiting: Optional[Tuple[int, int, int]] = None      # characters to lay out again

    # ---- text
    @property
    def text(self) -> AttributedText:
        if self._text is None:
            self._text = _atext(self.R, self.storage) if self.storage else AttributedText()
        return self._text

    def set_storage(self, obj: int) -> None:
        self.storage = obj
        self._text = self._layout = None
        self._reset_temporary()
        self.tell_views()

    def _reset_temporary(self) -> None:
        n = len(self.text.text)
        self.temporary.runs = [(0, n, 0)] if n else []
        self.has_temporary = False

    def edited(self, mask: int, start: int, end: int, delta: int) -> None:
        """The text changed: [start, end) is new, delta longer than what was there (UTF-16)."""
        old = self._text
        if old is not None and _own(self.R, self.storage, "string"):
            self._text = None                                  # a copy of a subclass's text: take a new one
            if self._layout is not None:
                self._layout.text = self.text
        t = self.text
        a, b = t.index(start), t.index(end)
        gone = (b - a) - delta if not t.wide else None         # characters that were there
        if mask & 2 or delta:
            if gone is None or gone < 0:
                self._layout = None
                self._reset_temporary()
            else:
                self.temporary._put(a, a + gone, [(a, b, 0)] if b > a else [], b - a - gone)
                if not self.temporary.runs and t.text:
                    self._reset_temporary()
                self._later(a, b, b - a - gone)
        else:
            self._later(a, b, 0)
        self.tell_views(a, b, gone if gone is not None else b - a - delta)

    def _later(self, start: int, end: int, delta: int) -> None:
        """Lay [start, end) out again when lines are needed next: programs change attributes piece by piece."""
        if self._layout is None:
            return
        if self._waiting:
            s, e, d = self._waiting
            self._waiting = (min(s, start), max(e, end - delta) + delta, d + delta)
        else:
            self._waiting = (start, end, delta)

    def reshaped(self, forget: bool = False) -> None:
        if forget:
            self._layout = None
        elif self._layout is not None:
            self.layout()
            self._configure(self._layout)
        self.tell_views()

    def _configure(self, lay: Layout) -> None:
        c = container(self.R, self.containers[0]) if self.containers else None
        if c is None:
            return
        if lay.padding != c.padding:
            lay.padding = c.padding
            lay.invalidate()
        lay.set_width(min(c.width, FAR))
        lay.max_lines, lay.mode = c.max_lines, c.mode

    def layout(self) -> Layout:
        lay = self._layout
        waiting, self._waiting = self._waiting, None
        if lay is None:
            lay = self._layout = Layout(self.R, self.text, FAR, self.font, 0.0)
            self._configure(lay)
        elif waiting:
            a, b, delta = waiting
            lay.changed(a, b - a - delta, b - a)
        if lay.font != self.font:
            lay.font = self.font
            lay.invalidate()
        if lay.typing != self.typing:
            lay.typing = self.typing
            if lay.paragraphs and lay.paragraphs[-1].extra:
                lay.invalidate() if len(lay.paragraphs) < 50 else lay.changed(len(self.text.text), 0, 0)
        lay.ensure()
        return lay

    def tell_views(self, start: Optional[int] = None, end: Optional[int] = None, gone: Optional[int] = None) -> None:
        for c in self.containers:
            tv = container(self.R, c).view
            if tv:
                from .appkit_textview import text_changed

                text_changed(self.R, tv, start, end, end - start if gone is None and end is not None else gone or 0)

    # ---- pages: [(top, bottom)] of each container in the column
    def pages(self) -> List[Tuple[float, float]]:
        if len(self.containers) <= 1:
            return [(0.0, float("inf"))] * len(self.containers)
        lay, out, top = self.layout(), [], 0.0
        for obj in self.containers:
            high, bottom = container(self.R, obj).height, top
            for p, ln in lay.lines_between(top, float("inf")):
                y = p.y + ln.y
                if y + ln.height - top > high and y > top:
                    break
                bottom = y + ln.height
            out.append((top, bottom))
            top = bottom
        return out

    def page(self, obj: int) -> Tuple[float, float]:
        return self.pages()[self.containers.index(obj)] if obj in self.containers else (0.0, float("inf"))

    def page_range(self, obj: int) -> Tuple[int, int]:
        n = len(self.text.text)
        if obj not in self.containers:
            return 0, 0
        if len(self.containers) == 1:
            return 0, n
        lines = list(self.layout().lines_between(*self.page(obj)))
        if not lines:
            return n, n
        return lines[0][0].start + lines[0][1].start, lines[-1][0].start + lines[-1][1].end

    def container_at(self, pos: int) -> Tuple[int, float]:
        """The container a character is in, and where the container starts in the column."""
        if len(self.containers) <= 1:
            return (self.containers[0] if self.containers else 0), 0.0
        p, ln = self.layout().line_at(pos)
        for obj, (top, bottom) in zip(self.containers, self.pages()):
            if top <= p.y + ln.y < bottom:
                return obj, top
        return 0, 0.0

    # ---- colors laid over the text
    def overlays(self, start: int, end: int):
        out = []
        for s, e, attrs in self.temporary.runs_in(start, end):
            out.append((s, e, self._overlay(attrs) if attrs else None))
        return out or [(start, end, None)]

    def _overlay(self, attrs: int) -> dict:
        R, over = self.R, {}
        for (_kind, name), (_k, value) in entries(R, attrs).items():
            if R.is_kind(value, "NSColor"):
                over[name] = _color_rgba(R, value)
            elif R.is_kind(value, "NSNumber"):
                over[name] = int(R.state[value][0])
        return over

    def draw_background(self, p, ox: float, oy: float, start: int, end: int) -> None:
        lay = self.layout()
        lay.draw_background(p, ox, oy, start, end)
        if self.has_temporary:
            for s, e, over in self.overlays(start, end):
                if over and over.get("NSBackgroundColor"):
                    for x, y, w, h in lay.rects(s, e):
                        p.fill_rect((ox + x, oy + y, w, h), over["NSBackgroundColor"])

    def draw(self, p, ox: float, oy: float, start: int, end: int, ink) -> None:
        self.layout().draw(p, ox, oy, start, end, ink, self.overlays if self.has_temporary else None)


def manager(R: Runtime, obj: int) -> Manager:
    m = R.state.get(("layout-manager", obj))
    if m is None:
        m = R.state[("layout-manager", obj)] = Manager(R, obj)
    return m


@method("NSLayoutManager", "init")
def _lm_init(R, obj, sel):
    manager(R, obj)
    R.ret(obj)


@method("NSLayoutManager", "defaultLineHeightForFont:", "defaultBaselineOffsetForFont:")
def _lm_font_metrics(R, obj, sel):
    from .fonts import font_size

    size = font_size(R, R.x(2)) if R.x(2) else 12.0
    R.ret_d(default_line_height(size) if "Height" in sel else size * ASCENT)


@method("NSLayoutManager", "textStorage", "attributedString")
def _lm_storage(R, obj, sel):
    R.ret(manager(R, obj).storage)


@method("NSLayoutManager", "setTextStorage:")
def _lm_set_storage(R, obj, sel):
    if manager(R, obj).storage != R.x(2):
        manager(R, obj).set_storage(R.x(2))


@method("NSLayoutManager", "replaceTextStorage:")
def _lm_replace_storage(R, obj, sel):
    new, old = R.x(2), manager(R, obj).storage
    if new == old:
        return
    for lm in list(storage(R, old).managers) if old else [obj]:
        if old:
            R.send(old, "removeLayoutManager:", lm)
        R.send(new, "addLayoutManager:", lm)


@method("NSLayoutManager", "textContainers")
def _lm_containers(R, obj, sel):
    R.ret(new_array(R, manager(R, obj).containers))


@method("NSLayoutManager", "addTextContainer:", "insertTextContainer:atIndex:")
def _lm_add_container(R, obj, sel):
    m, c = manager(R, obj), R.x(2)
    m.containers.insert(R.x(3) if sel.startswith("insert") else len(m.containers), c)
    R.send(c, "setLayoutManager:", obj)
    container(R, c).manager = obj
    m.reshaped()


@method("NSLayoutManager", "removeTextContainerAtIndex:")
def _lm_remove_container(R, obj, sel):
    m = manager(R, obj)
    if R.x(2) < len(m.containers):
        container(R, m.containers.pop(R.x(2))).manager = 0
        m.reshaped()


@method("NSLayoutManager", "textContainerChangedGeometry:", "textContainerChangedTextView:")
def _lm_container_changed(R, obj, sel):
    manager(R, obj).reshaped()


@method("NSLayoutManager", "ensureGlyphsForCharacterRange:", "ensureGlyphsForGlyphRange:",
        "ensureLayoutForCharacterRange:", "ensureLayoutForGlyphRange:", "ensureLayoutForTextContainer:",
        "ensureLayoutForBoundingRect:inTextContainer:")
def _lm_ensure(R, obj, sel):
    manager(R, obj).layout()


@method("NSLayoutManager", "invalidateGlyphsForCharacterRange:changeInLength:actualCharacterRange:",
        "invalidateLayoutForCharacterRange:actualCharacterRange:",
        "invalidateLayoutForCharacterRange:isSoft:actualCharacterRange:", "textStorage:edited:range:changeInLength:"
        "invalidatedRange:")
def _lm_invalidate(R, obj, sel):
    m = manager(R, obj)
    if sel.startswith("textStorage:"):
        st = storage(R, R.x(2))
        return m.edited(st.mask, st.start, st.end, st.delta)
    if m._layout is not None:
        t = m.text
        a, b = t.index(R.x(2)), t.index(R.x(2) + R.x(3))
        m._later(a, b, 0)
        m.tell_views(a, b)


@method("NSLayoutManager", "processEditingForTextStorage:edited:range:changeInLength:invalidatedRange:")
def _lm_process(R, obj, sel):
    st = storage(R, R.x(2))
    manager(R, obj).edited(st.mask, st.start, st.end, st.delta)


@method("NSLayoutManager", "invalidateDisplayForCharacterRange:", "invalidateDisplayForGlyphRange:")
def _lm_invalidate_display(R, obj, sel):
    for c in manager(R, obj).containers:
        if container(R, c).view:
            R.send(container(R, c).view, "setNeedsDisplay:", 1)


# ---- glyphs are characters

@method("NSLayoutManager", "numberOfGlyphs", "firstUnlaidCharacterIndex", "firstUnlaidGlyphIndex")
def _lm_glyph_count(R, obj, sel):
    R.ret(manager(R, obj).text.length)


@method("NSLayoutManager", "characterIndexForGlyphAtIndex:", "glyphIndexForCharacterAtIndex:")
def _lm_same_index(R, obj, sel):
    R.ret(R.x(2))


@method("NSLayoutManager", "isValidGlyphIndex:")
def _lm_valid(R, obj, sel):
    R.ret(1 if R.x(2) < manager(R, obj).text.length else 0)


@method("NSLayoutManager", "glyphAtIndex:", "glyphAtIndex:isValidIndex:", "CGGlyphAtIndex:",
        "CGGlyphAtIndex:isValidIndex:")
def _lm_glyph(R, obj, sel):
    t = manager(R, obj).text
    ok = R.x(2) < t.length
    if "Valid" in sel and R.x(3):
        R.m.write(R.x(3), b"\1" if ok else b"\0")
    R.ret(ord(t.text[t.index(R.x(2))]) & 0xFFFF if ok else 0)


@method("NSLayoutManager", "propertyForGlyphAtIndex:")
def _lm_property(R, obj, sel):
    t = manager(R, obj).text
    c = t.text[t.index(R.x(2))] if R.x(2) < t.length else ""
    R.ret(2 if c in ("\t", "\n", "\r") and c else 4 if c == " " else 0)


@method("NSLayoutManager", "glyphRangeForCharacterRange:actualCharacterRange:",
        "characterRangeForGlyphRange:actualGlyphRange:")
def _lm_same_range(R, obj, sel):
    loc, n = R.x(2), R.x(3)
    if R.x(4):
        R.m.write(R.x(4), struct.pack("<QQ", loc, n))
    R.ret(loc)
    R.m.set_x(1, n)


def _ret_range(R: Runtime, t: AttributedText, a: int, b: int) -> None:
    loc = t.units(a)
    R.ret(loc)
    R.m.set_x(1, t.units(b) - loc)


@method("NSLayoutManager", "glyphRangeForTextContainer:")
def _lm_range_of_container(R, obj, sel):
    m = manager(R, obj)
    _ret_range(R, m.text, *m.page_range(R.x(2)))


@method("NSLayoutManager", "glyphRangeForBoundingRect:inTextContainer:",
        "glyphRangeForBoundingRectWithoutAdditionalLayout:inTextContainer:")
def _lm_range_in_rect(R, obj, sel):
    m, (_x, y, _w, h) = manager(R, obj), rect_args(R)
    top, bottom = m.page(R.x(2))
    lines = list(m.layout().lines_between(top + y, min(bottom, top + y + h)))
    if not lines:
        return _ret_range(R, m.text, 0, 0)
    _ret_range(R, m.text, lines[0][0].start + lines[0][1].start, lines[-1][0].start + lines[-1][1].end)


# ---- lines

def _at(R: Runtime, m: Manager, units: int):
    """(paragraph, line, start of its container in the column) of a glyph."""
    pos = m.text.index(units)
    p, ln = m.layout().line_at(pos)
    return p, ln, m.container_at(pos)[1] if len(m.containers) > 1 else 0.0


@method("NSLayoutManager", "lineFragmentRectForGlyphAtIndex:effectiveRange:",
        "lineFragmentRectForGlyphAtIndex:effectiveRange:withoutAdditionalLayout:",
        "lineFragmentUsedRectForGlyphAtIndex:effectiveRange:",
        "lineFragmentUsedRectForGlyphAtIndex:effectiveRange:withoutAdditionalLayout:")
def _lm_line_rect(R, obj, sel):
    m = manager(R, obj)
    p, ln, top = _at(R, m, R.x(2))
    _write_range(R, R.x(3), m.text, p.start + ln.start, p.start + ln.end)
    x, y, w, h = (m.layout().used_rect if "Used" in sel else m.layout().line_rect)(p, ln)
    R.ret_d(x, y - top, w, h)


@method("NSLayoutManager", "textContainerForGlyphAtIndex:effectiveRange:",
        "textContainerForGlyphAtIndex:effectiveRange:withoutAdditionalLayout:")
def _lm_container_at(R, obj, sel):
    m = manager(R, obj)
    c = m.container_at(m.text.index(R.x(2)))[0]
    if c:
        _write_range(R, R.x(3), m.text, *m.page_range(c))
    R.ret(c)


def _extra(m: Manager):
    lay = m.layout()
    p = lay.paragraphs[-1]
    return (lay, p, p.lines[0]) if p.extra else (lay, None, None)


@method("NSLayoutManager", "extraLineFragmentRect", "extraLineFragmentUsedRect")
def _lm_extra(R, obj, sel):
    lay, p, ln = _extra(manager(R, obj))
    R.ret_d(*((0.0,) * 4 if p is None else (lay.used_rect if "Used" in sel else lay.line_rect)(p, ln)))


@method("NSLayoutManager", "extraLineFragmentTextContainer")
def _lm_extra_container(R, obj, sel):
    m = manager(R, obj)
    R.ret(m.containers[-1] if m.containers and _extra(m)[1] is not None else 0)


@method("NSLayoutManager", "locationForGlyphAtIndex:")
def _lm_location(R, obj, sel):
    m = manager(R, obj)
    p, ln, _top = _at(R, m, R.x(2))
    R.ret_d(m.layout().x_of(p, ln, m.text.index(R.x(2))), ln.baseline)


def used_size(R: Runtime, m: Manager, c: int) -> Tuple[float, float]:
    """The size text takes in a container, with padding and an empty last line."""
    lay = m.layout()
    if len(m.containers) > 1:
        top, bottom = m.page(c)
        return max((p.width for p in lay.paragraphs), default=0.0) + 2 * lay.padding, bottom - top
    w, h = lay.size()
    return w + 2 * lay.padding, h if lay.max_lines else lay.height


@method("NSLayoutManager", "usedRectForTextContainer:")
def _lm_used_rect(R, obj, sel):
    m = manager(R, obj)
    if R.x(2) not in m.containers:
        return R.ret_d(0.0, 0.0, 0.0, 0.0)
    R.ret_d(0.0, 0.0, *used_size(R, m, R.x(2)))


def _union(rects) -> Tuple[float, float, float, float]:
    if not rects:
        return 0.0, 0.0, 0.0, 0.0
    x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
    return x0, y0, max(r[0] + r[2] for r in rects) - x0, max(r[1] + r[3] for r in rects) - y0


def _rects(R: Runtime, m: Manager, loc: int, n: int, c: int, whole: bool = False):
    t = m.text
    a, b = t.index(loc), t.index(loc + n)
    top, bottom = m.page(c) if c else (0.0, float("inf"))
    if a == b:
        x, y, h = m.layout().caret(a)
        rects = [(x, y, 0.0, h)]
    else:
        rects = m.layout().rects(a, b, whole)
    return [(x, y - top, w, h) for x, y, w, h in rects if top <= y < bottom]


@method("NSLayoutManager", "boundingRectForGlyphRange:inTextContainer:")
def _lm_bounding(R, obj, sel):
    R.ret_d(*_union(_rects(R, manager(R, obj), R.x(2), R.x(3), R.x(4))))


@method("NSLayoutManager", "rectArrayForCharacterRange:withinSelectedCharacterRange:inTextContainer:rectCount:",
        "rectArrayForGlyphRange:withinSelectedGlyphRange:inTextContainer:rectCount:")
def _lm_rect_array(R, obj, sel):
    selected = R.x(4) != NOT_FOUND
    rects = _rects(R, manager(R, obj), R.x(2), R.x(3), R.x(6), selected)
    p = R.m.libc.malloc_(32 * len(rects) + 8)
    R.m.write(p, b"".join(struct.pack("<4d", *r) for r in rects))
    R.m.put_u64(R.x(7), len(rects))
    R.ret(p)


@method("NSLayoutManager", "enumerateLineFragmentsForGlyphRange:usingBlock:")
def _lm_enumerate_lines(R, obj, sel):
    m, block, stop = manager(R, obj), R.x(4), _stop_cell(R)
    t = m.text
    lay = m.layout()
    for p, ln in list(lay.lines(t.index(R.x(2)), t.index(R.x(2) + R.x(3)))):
        a, b = p.start + ln.start, p.start + ln.end
        c, top = m.container_at(a)
        r, u = lay.line_rect(p, ln), lay.used_rect(p, ln)
        call_block(R, block, c, t.units(a), t.units(b) - t.units(a), stop,
                   fargs=(r[0], r[1] - top, r[2], r[3], u[0], u[1] - top, u[2], u[3]))
        if _stopped(R, stop):
            break


@method("NSLayoutManager", "enumerateEnclosingRectsForGlyphRange:withinSelectedGlyphRange:inTextContainer:usingBlock:")
def _lm_enumerate_rects(R, obj, sel):
    block, stop = R.x(7), _stop_cell(R)
    for r in _rects(R, manager(R, obj), R.x(2), R.x(3), R.x(6), R.x(4) != NOT_FOUND):
        call_block(R, block, stop, fargs=r)
        if _stopped(R, stop):
            break


# ---- points

@method("NSLayoutManager", "glyphIndexForPoint:inTextContainer:",
        "glyphIndexForPoint:inTextContainer:fractionOfDistanceThroughGlyph:",
        "characterIndexForPoint:inTextContainer:fractionOfDistanceBetweenInsertionPoints:",
        "fractionOfDistanceThroughGlyphForPoint:inTextContainer:")
def _lm_index_at(R, obj, sel):
    m = manager(R, obj)
    i, across = m.layout().index_at(R.d(0), R.d(1) + m.page(R.x(2))[0])
    if sel.startswith("fraction"):
        return R.ret_d(across)
    if ":fractionOf" in sel and R.x(3):
        R.m.write(R.x(3), struct.pack("<d", across))
    R.ret(m.text.units(min(i, max(0, len(m.text.text) - (0 if sel.startswith("character") else 1)))))


# ---- colors laid over the text

@method("NSLayoutManager", "addTemporaryAttribute:value:forCharacterRange:",
        "addTemporaryAttributes:forCharacterRange:", "setTemporaryAttributes:forCharacterRange:",
        "removeTemporaryAttribute:forCharacterRange:")
def _lm_set_temporary(R, obj, sel):
    m = manager(R, obj)
    if sel.startswith("addTemporaryAttribute:"):
        pairs, loc, n = {py_value(R, R.x(2)): (R.x(2), R.x(3))}, R.x(4), R.x(5)

        def change(old):
            return merge(R, old, pairs)
    elif sel.startswith("remove"):
        key, loc, n = py_value(R, R.x(2)), R.x(3), R.x(4)

        def change(old):
            return without(R, old, key)
    else:
        new, loc, n = attributes(R, R.x(2)), R.x(3), R.x(4)

        def change(old):
            return new if sel.startswith("set") else merge(R, old, entries(R, new))
    t = m.text
    if not m.temporary.runs and t.text:
        m._reset_temporary()
    a, b = t.index(loc), t.index(loc + n)
    if a < b:
        m.temporary.change_attributes(a, b, change)
        m.has_temporary = any(r[2] for r in m.temporary.runs)
        _lm_invalidate_display(R, obj, sel)


@method("NSLayoutManager", "temporaryAttributesAtCharacterIndex:effectiveRange:",
        "temporaryAttributesAtCharacterIndex:longestEffectiveRange:inRange:",
        "temporaryAttribute:atCharacterIndex:effectiveRange:",
        "temporaryAttribute:atCharacterIndex:longestEffectiveRange:inRange:")
def _lm_temporary_at(R, obj, sel):
    m, one = manager(R, obj), sel.startswith("temporaryAttribute:")
    at, ptr = (R.x(3), R.x(4)) if one else (R.x(2), R.x(3))
    a, b, attrs = m.temporary.run_at(m.text.index(at))
    _write_range(R, ptr, m.text, a, b)
    R.ret(attribute(R, attrs, py_str(R, R.x(2))) if one else _or_empty(R, attrs))


# ---- drawing

def _draw_args(R: Runtime, m: Manager, obj_range):
    """Where the painter has the container's column for a point in view coordinates, and the characters."""
    loc, n = obj_range
    x, y = appkit.to_device(R, R.d(0), R.d(1))
    a, b = m.text.index(loc), m.text.index(loc + n)
    return x, y - m.container_at(a)[1], a, b


@method("NSLayoutManager", "drawBackgroundForGlyphRange:atPoint:")
def _lm_draw_background(R, obj, sel):
    p, m = painter(R), manager(R, obj)
    if p is not None:
        m.draw_background(p, *_draw_args(R, m, (R.x(2), R.x(3))))


@method("NSLayoutManager", "drawGlyphsForGlyphRange:atPoint:")
def _lm_draw_glyphs(R, obj, sel):
    p, m = painter(R), manager(R, obj)
    if p is not None:
        x, y, a, b = _draw_args(R, m, (R.x(2), R.x(3)))
        m.draw(p, x, y, a, b, (0.0, 0.0, 0.0, 1.0))


# ---- views

@method("NSLayoutManager", "firstTextView", "textViewForBeginningOfSelection")
def _lm_first_view(R, obj, sel):
    R.ret(next((container(R, c).view for c in manager(R, obj).containers if container(R, c).view), 0))


@method("NSLayoutManager", "layoutManagerOwnsFirstResponderInWindow:")
def _lm_owns(R, obj, sel):
    first = R.state.get(("first-responder", R.x(2)), 0)
    R.ret(1 if any(container(R, c).view == first for c in manager(R, obj).containers) and first else 0)


_FLAGS = {"allowsNonContiguousLayout": 0, "hasNonContiguousLayout": 0, "backgroundLayoutEnabled": 1,
          "usesFontLeading": 1, "showsInvisibleCharacters": 0, "showsControlCharacters": 0, "usesScreenFonts": 0,
          "typesetterBehavior": 7, "layoutOptions": 0, "limitsLayoutForSuspiciousContents": 0,
          "usesDefaultHyphenation": 0, "defaultAttachmentScaling": 0}


@method("NSLayoutManager", *_FLAGS)
def _lm_flag(R, obj, sel):
    R.ret(bag_value(R, obj, sel, _FLAGS[sel]))


@method("NSLayoutManager", "typesetter", "glyphGenerator")
def _lm_typesetter(R, obj, sel):
    kept = bag_value(R, obj, sel)
    if not kept:
        kept = R.alloc(R.host("NSATSTypesetter" if sel == "typesetter" else "NSGlyphGenerator"))
        _set_bag(R, obj, sel, kept)
    R.ret(kept)


@method("NSLayoutManager", "rulerMarkersForTextView:paragraphStyle:ruler:")
def _lm_ruler_markers(R, obj, sel):
    R.ret(new_array(R, []))


@classmethod_("NSTypesetter", "sharedSystemTypesetter", "sharedSystemTypesetterForBehavior:")
def _typesetter_shared(R, cls, sel):
    R.ret(R.alloc(R.by_addr[cls]))


# ======================================================================= drawing and measuring strings

_LINES, _LEADING, _TRUNCATES = 1, 2, 32                 # NSStringDrawingOptions


def string_layout(R: Runtime, a: AttributedText, width: float = 0.0, height: float = 0.0, options: int = _LINES,
                  font=(12.0, False)) -> Layout:
    lay = Layout(R, a, width if width > 0 and options & _LINES else FAR, font)
    if height > 0 and options & _LINES and options & _TRUNCATES:
        lay.max_height = height
    lay.ensure()
    return lay


def _with_attributes(R: Runtime, obj: int, attrs: int) -> AttributedText:
    text = py_str(R, obj)
    return AttributedText(text, attributes(R, attrs) if attrs else 0)


def attributed_size(R: Runtime, obj: int, width: float = 0.0) -> Tuple[float, float]:
    """(width, height) of an attributed string drawn with its fonts, wrapped at width when it is > 0."""
    w, h = string_layout(R, _atext(R, obj), width).size()
    return w, h


def draw_text(R: Runtime, p, a: AttributedText, rect, options: int = _LINES, ink=(0.0, 0.0, 0.0, 1.0),
              font=(12.0, False)) -> None:
    """Draw attributed text in a rectangle of the painter, cut off at its bottom."""
    x, y, w, h = rect
    lay = string_layout(R, a, w, h, options, font)
    if h > 0 and options & _LINES:
        lay.max_height = h
    lay.draw_background(p, x, y, 0, len(a.text))
    lay.draw(p, x, y, ink=ink)


@method("NSString", "sizeWithAttributes:")
def _str_size(R, obj, sel):
    R.ret_d(*string_layout(R, _with_attributes(R, obj, R.x(2))).size())


@method("NSAttributedString", "size")
def _attr_size(R, obj, sel):
    R.ret_d(*attributed_size(R, obj))


class DrawingContext:
    """NSStringDrawingContext: what measuring and drawing are to keep to, and what came of it."""

    def __init__(self):
        self.d = {"minimumScaleFactor": 0.0, "actualScaleFactor": 1.0, "baselineOffset": 0.0, "firstBaselineOffset": 0.0, "scaledLineHeight": 0.0,
                  "scaledBaselineOffset": 0.0, "minimumTrackingAdjustment": 0.0, "actualTrackingAdjustment": 0.0}
        self.i = {"maximumNumberOfLines": 0, "numberOfLineFragments": 0, "hasTruncatedRanges": 0, "wrapsForTruncationMode": 0, "cachesLayout": 0,
                  "wantsNumberOfLineFragments": 0, "wantsBaselineOffset": 0, "wantsScaledLineHeight": 0, "wantsScaledBaselineOffset": 0,
                  "activeRenderers": 0, "layout": 0, "linkTextAttributesProvider": 0}
        self.box = (0.0, 0.0, 0.0, 0.0)


def drawing_context(R: Runtime, obj: int) -> DrawingContext:
    c = R.state.get(obj)
    if not isinstance(c, DrawingContext):
        c = R.state[obj] = DrawingContext()
    return c


@method("NSStringDrawingContext", *DrawingContext().d)
def _context_double(R, obj, sel):
    R.ret_d(drawing_context(R, obj).d[sel])


@method("NSStringDrawingContext", *DrawingContext().i)
def _context_int(R, obj, sel):
    R.ret(drawing_context(R, obj).i[sel])


@method("NSStringDrawingContext", *(f"set{k[0].upper()}{k[1:]}:" for k in (*DrawingContext().d, *DrawingContext().i)))
def _context_set(R, obj, sel):
    c, key = drawing_context(R, obj), sel[3].lower() + sel[4:-1]
    if key in c.d:
        c.d[key] = R.d(0)
    elif key == "linkTextAttributesProvider":
        c.i[key] = R.send(R.x(2), "copy") if R.x(2) else 0
    else:
        c.i[key] = R.x(2) if key in ("maximumNumberOfLines", "activeRenderers", "layout") else R.x(2) & 0xFF


@method("NSStringDrawingContext", "totalBounds")
def _context_bounds(R, obj, sel):
    R.ret_d(*drawing_context(R, obj).box)


def fitted(R: Runtime, a: AttributedText, width: float, height: float, options: int, c: DrawingContext) -> Layout:
    """The text as a drawing context wants it: so many lines, smaller if it may be, cut off with an ellipsis."""
    from .textlayout import ScaledStyles, styles

    width = width if 0 < width < FAR else FAR
    height = height if 0 < height < FAR else 0.0

    def attempt(scale: float) -> Tuple[Layout, bool]:
        lay = Layout(R, a, width)
        lay.wraps = bool(c.i["wrapsForTruncationMode"])
        if scale != 1:
            lay.styles = ScaledStyles(styles(R), scale)
        cuts = options & _TRUNCATES or lay.wraps
        cut = lay.limit(c.i["maximumNumberOfLines"], height if cuts else 0.0) if options & _LINES else False
        lay.ensure()
        return lay, cut
    lay, cut = attempt(1.0)
    scale, least = 1.0, c.d["minimumScaleFactor"]
    if cut and 0 < least < 1:
        lo, hi = max(least, 0.05), 1.0
        smallest = attempt(lo)
        lay, cut, scale = *smallest, lo
        while not smallest[1] and hi - lo > 0.01:                    # the largest size at which it fits
            middle = (lo + hi) / 2
            got = attempt(middle)
            if got[1]:
                hi = middle
            else:
                lo, (lay, cut), scale = middle, got, middle
    ps = [p for p in lay.paragraphs if not p.extra] or lay.paragraphs
    lines = [(p, ln) for p in ps for ln in p.lines]
    c.d["actualScaleFactor"] = scale
    c.d["firstBaselineOffset"] = lines[0][0].y + lines[0][1].y + lines[0][1].baseline
    c.d["baselineOffset"] = lines[-1][0].y + lines[-1][1].y + lines[-1][1].baseline
    c.i["numberOfLineFragments"], c.i["hasTruncatedRanges"] = len(lines) if a.text else 0, int(cut)
    c.box = (0.0, 0.0, *lay.size())
    return lay


def _bounding(R: Runtime, a: AttributedText, within: Tuple[float, float], options: int, context: int = 0) -> None:
    if context:
        lay = fitted(R, a, *within, options, drawing_context(R, context))
    else:
        lay = string_layout(R, a, *within, options)
    w, h = lay.size()
    if options & _LINES:
        limit = within[1]
        return R.ret_d(0.0, 0.0, w, min(h, limit) if options & _TRUNCATES and limit > 0 else h)
    ln = lay.paragraphs[0].lines[0]
    R.ret_d(0.0, -(ln.height - ln.gap - ln.baseline), w, h)


@method("NSAttributedString", "boundingRectWithSize:options:", "boundingRectWithSize:options:context:")
def _attr_bounding(R, obj, sel):
    _bounding(R, _atext(R, obj), (R.d(0), R.d(1)), R.x(2), R.x(3) if sel.endswith("context:") else 0)


@method("NSString", "boundingRectWithSize:options:attributes:", "boundingRectWithSize:options:attributes:context:")
def _str_bounding(R, obj, sel):
    within, options, context = (R.d(0), R.d(1)), R.x(2), R.x(4) if sel.endswith("context:") else 0       # (before the attributes: they may
    _bounding(R, _with_attributes(R, obj, R.x(3)), within, options, context)                                # run code of the program's)


@method("NSString", "drawAtPoint:withAttributes:", "drawInRect:withAttributes:",
        "drawWithRect:options:attributes:", "drawWithRect:options:attributes:context:")
def _str_draw(R, obj, sel):
    with_rect, rect = sel.startswith("drawWithRect"), rect_args(R)
    options, context = R.x(2) if with_rect else _LINES, R.x(4) if sel.endswith("context:") else 0
    _draw(R, _with_attributes(R, obj, R.x(3) if with_rect else R.x(2)), rect, sel, options, context)


@method("NSAttributedString", "drawAtPoint:", "drawInRect:", "drawWithRect:options:", "drawWithRect:options:context:")
def _attr_draw(R, obj, sel):
    _draw(R, _atext(R, obj), rect_args(R), sel, R.x(2) if sel.startswith("drawWithRect") else _LINES, R.x(3) if sel.endswith("context:") else 0)


def _draw(R: Runtime, a: AttributedText, rect: Tuple[float, ...], sel: str, options: int, context: int = 0) -> None:
    d = appkit.app_state(R).drawing
    if d.ctx.painter is None or not a.text:
        return
    x, y, w, h = rect
    on_baseline = not options & _LINES and sel.startswith("drawWithRect")     # the rectangle's origin is there
    lay = string_layout(R, a) if sel.startswith("drawAtPoint") else string_layout(R, a, options=0) if on_baseline \
        else None
    limits = lay is None and context and drawing_context(R, context)
    if lay is not None:
        h = 0.0 if on_baseline else lay.size()[1]
    left, top = appkit.to_device(R, x, y if d.flipped else y + h)
    p, scale = d.ctx.painter, scale_of(d.ctx.full())
    if abs(scale - 1) > 0.01:                                         # laid out at its own size, drawn at another
        p, left, top = ScaledPainter(p, scale, left, top), 0.0, 0.0
    if lay is not None:
        if on_baseline:
            top -= lay.paragraphs[0].lines[0].baseline
        lay.draw_background(p, left, top, 0, len(a.text))
        return lay.draw(p, left, top)
    if limits:
        lay = fitted(R, a, w, h, options, limits)
        lay.draw_background(p, left, top, 0, len(a.text))
        return lay.draw(p, left, top)
    draw_text(R, p, a, (left, top, w, h), options)


# ======================================================================= text blocks, tables and lists

def _bag_get(cls: str, sel: str, default: int = 0) -> None:
    @method(cls, sel)
    def get(R, obj, _sel):
        R.ret(bag_value(R, obj, sel, default))


def _bag_get_d(cls: str, sel: str, default: float = 0.0) -> None:
    @method(cls, sel)
    def get(R, obj, _sel):
        R.ret_d(R.state.get(("props", obj), {}).get(sel, (0, default))[1])


for _c, _s in (("NSTextTableBlock", "table"), ("NSTextTableBlock", "startingRow"), ("NSTextTableBlock", "rowSpan"),
               ("NSTextTableBlock", "startingColumn"), ("NSTextTableBlock", "columnSpan"),
               ("NSTextTable", "numberOfColumns"), ("NSTextTable", "layoutAlgorithm"),
               ("NSTextTable", "collapsesBorders"), ("NSTextTable", "hidesEmptyCells"),
               ("NSTextBlock", "contentWidthValueType"), ("NSTextBlock", "verticalAlignment"),
               ("NSTextBlock", "backgroundColor"), ("NSTextList", "markerFormat"), ("NSTextList", "listOptions")):
    _bag_get(_c, _s)
_bag_get("NSTextList", "startingItemNumber", 1)
_bag_get_d("NSTextBlock", "contentWidth")


@method("NSTextTableBlock", "initWithTable:startingRow:rowSpan:startingColumn:columnSpan:")
def _table_block_init(R, obj, sel):
    for i, key in enumerate(("table", "startingRow", "rowSpan", "startingColumn", "columnSpan")):
        _set_bag(R, obj, key, R.x(2 + i))
    R.ret(obj)


@method("NSTextBlock", "setContentWidth:type:")
def _block_content_width(R, obj, sel):
    _set_bag(R, obj, "contentWidth", 0, R.d(0))
    _set_bag(R, obj, "contentWidthValueType", R.x(2))


@method("NSTextBlock", "setValue:type:forDimension:")
def _block_dimension(R, obj, sel):
    _set_bag(R, obj, f"dimension {R.x(3)}", R.x(2), R.d(0))


@method("NSTextBlock", "valueForDimension:", "valueTypeForDimension:")
def _block_get_dimension(R, obj, sel):
    x, d = R.state.get(("props", obj), {}).get(f"dimension {R.x(2)}", (0, 0.0))
    if sel == "valueForDimension:":
        R.ret_d(d)
    else:
        R.ret(x)


@method("NSTextBlock", "setWidth:type:forLayer:", "setWidth:type:forLayer:edge:")
def _block_width(R, obj, sel):
    for edge in (range(4) if sel.count(":") == 3 else [R.x(4)]):
        _set_bag(R, obj, f"width {signed(R.x(3))} {edge}", R.x(2), R.d(0))


@method("NSTextBlock", "widthForLayer:edge:", "widthValueTypeForLayer:edge:")
def _block_get_width(R, obj, sel):
    x, d = R.state.get(("props", obj), {}).get(f"width {signed(R.x(2))} {R.x(3)}", (0, 0.0))
    if sel == "widthForLayer:edge:":
        R.ret_d(d)
    else:
        R.ret(x)


@method("NSTextBlock", "setBorderColor:", "setBorderColor:forEdge:")
def _block_border_color(R, obj, sel):
    for edge in (range(4) if sel == "setBorderColor:" else [R.x(3)]):
        _set_bag(R, obj, f"border {edge}", R.x(2))


@method("NSTextBlock", "borderColorForEdge:")
def _block_get_border_color(R, obj, sel):
    R.ret(bag_value(R, obj, f"border {R.x(2)}"))


@method("NSTextList", "initWithMarkerFormat:options:", "initWithMarkerFormat:options:startingItemNumber:")
def _list_init(R, obj, sel):
    _set_bag(R, obj, "markerFormat", R.x(2))
    _set_bag(R, obj, "listOptions", R.x(3))
    _set_bag(R, obj, "startingItemNumber", R.x(4) if "starting" in sel else 1)
    R.ret(obj)


def _roman(n: int) -> str:
    out = ""
    for value, mark in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"),
                        (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= value:
            out, n = out + mark, n - value
    return out


def _alphabetic(n: int) -> str:
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(97 + r) + out
    return out


@method("NSTextList", "markerForItemNumber:")
def _list_marker(R, obj, sel):
    from .foundation import new_string

    n, text = signed(R.x(2)), py_str(R, bag_value(R, obj, "markerFormat"))
    for name, mark in (("box", "\u25ab"), ("check", "\u2713"), ("circle", "\u25e6"), ("diamond", "\u25c6"),
                       ("disc", "\u2022"), ("hyphen", "\u2043"), ("square", "\u25aa"), ("decimal", str(n)),
                       ("lower-roman", _roman(n)), ("upper-roman", _roman(n).upper()),
                       ("lower-alpha", _alphabetic(n)), ("upper-alpha", _alphabetic(n).upper()),
                       ("lower-latin", _alphabetic(n)), ("upper-latin", _alphabetic(n).upper()),
                       ("octal", format(n, "o")), ("lower-hexadecimal", format(n, "x")),
                       ("upper-hexadecimal", format(n, "X"))):
        text = text.replace("{" + name + "}", mark)
    R.ret(new_string(R, text))


@method("NSTypesetter", "baselineOffsetInLayoutManager:glyphIndex:")
def _typesetter_baseline(R, obj, sel):
    """How far above the bottom of its line a glyph's baseline is."""
    lm, glyph = R.x(2), R.x(3)
    line = R.send(lm, "lineFragmentRectForGlyphAtIndex:effectiveRange:", glyph, 0, full=True)[2]
    place = R.send(lm, "locationForGlyphAtIndex:", glyph, full=True)[2]
    R.ret_d(line[3] - place[1])

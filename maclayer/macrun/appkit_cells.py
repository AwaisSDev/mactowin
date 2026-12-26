"""NSCell and its subclasses: what cells hold, how big they are, and how they draw.

A control's own cell answers for its control (appkit_controls routes those messages); a cell on its own, such as
a table column's, keeps its values itself: in the property bag, on top of what its nib said (R.state[cell]).
"""

from __future__ import annotations

from typing import Optional

from . import appkit
from .appkit import gui, view
from .appkit_extras import APPKIT_MODULES, _color_rgba, _img, bag_value, draw_image
from .foundation import method, new_number, new_string, py_str
from .foundation_collections import _new, new_dictionary
from .objc import Runtime, host_class

APPKIT_MODULES.add("appkit_cells")
for _n, _s in (("NSLevelIndicatorCell", "NSActionCell"), ("NSTokenFieldCell", "NSTextFieldCell"),
               ("NSComboBoxCell", "NSTextFieldCell"), ("NSStepperCell", "NSActionCell"),
               ("NSDatePickerCell", "NSActionCell"), ("NSPathCell", "NSActionCell"), ("NSMenuItemCell", "NSButtonCell"),
               ("NSBrowserCell", "NSCell")):
    host_class(_n, _s)

_KINDS = (("NSPopUpButtonCell", "popup"), ("NSButtonCell", "button"), ("NSImageCell", "image"),
          ("NSSliderCell", "slider"), ("NSLevelIndicatorCell", "level"), ("NSSegmentedCell", "segmented"),
          ("NSStepperCell", "stepper"), ("NSTextFieldCell", "label"))


def _nib(R: Runtime, cell: int) -> dict:
    cs = R.state.get(cell)
    return cs if isinstance(cs, dict) else {}


def owner(R: Runtime, cell: int) -> int:
    """The control this cell belongs to (not the table that merely draws with it)."""
    control = R.state.get(("cell-control", cell), 0)
    return control if control and R.state.get(("cell", control)) == cell else 0


def cell_kind(R: Runtime, cell: int) -> str:
    control = owner(R, cell)
    if control:
        return view(R, control).kind
    kind = bag_value(R, cell, "buttonType", -1)
    if kind >= 0:
        return {3: "checkbox", 4: "radio"}.get(kind, "button")
    if _nib(R, cell).get("kind"):
        return _nib(R, cell)["kind"]
    return next((k for name, k in _KINDS if R.is_kind(cell, name)),
                "image" if bag_value(R, cell, "image") and not R.state.get(("props", cell), {}).get("objectValue")
                else "label")


def _get(R: Runtime, cell: int, key: str, nib_key: str, default=None):
    """(a value set by the program, or the nib's): the program's pointer or number, else (None, nib value)."""
    bag = R.state.get(("props", cell), {})
    if key in bag:
        return bag[key][0], None
    return None, _nib(R, cell).get(nib_key, default)


def cell_font(R: Runtime, cell: int):
    obj, nib = _get(R, cell, "font", "font")
    got = R.state.get(obj) if obj else nib
    return got if isinstance(got, tuple) and len(got) == 2 else (13.0, False)


def cell_color(R: Runtime, cell: int):
    obj, nib = _get(R, cell, "textColor", "color")
    return _color_rgba(R, obj) if obj else nib


def cell_text(R: Runtime, cell: int) -> str:
    bag = R.state.get(("props", cell), {})
    value = bag["objectValue"][0] if "objectValue" in bag else None
    if value is None:
        return _nib(R, cell).get("text", "")
    if not value:
        return ""
    if R.is_kind(value, "NSAttributedString"):
        return py_str(R, R.send(value, "string"))
    f = R.send(cell, "formatter")
    text = R.send(f, "stringForObjectValue:", value) if f and not R.is_kind(value, "NSString") else 0
    if not text:
        text = value if R.is_kind(value, "NSString") else R.send(value, "description")
    return py_str(R, text) if text else ""


def _set(R: Runtime, cell: int, key: str, x: int = 0, d: float = 0.0) -> None:
    R.state.setdefault(("props", cell), {})[key] = (x, d)


# ======================================================================= values
#
# appkit_controls registers the plain getters and setters; these are the ones where cells do more than keep.

def _override(*selectors):
    """Replace a cell method for cells without a control; with one, the control answers as before."""
    def deco(fn):
        from .objc import _HOST_METHODS

        table = _HOST_METHODS.setdefault(("NSCell", False), {})
        for s in selectors:
            before = table.get(s)

            def run(R, obj, sel, _before=before):
                if _before is not None and owner(R, obj):
                    return _before(R, obj, sel)
                return fn(R, obj, sel)
            table[s] = run
        return fn
    return deco


@_override("setObjectValue:")
def _cell_set_object(R, obj, sel):
    value, kind = R.x(2), cell_kind(R, obj)
    if kind in ("checkbox", "radio", "button"):
        return _set(R, obj, "state", R.send(value, "integerValue") if value and R.responds(value, "integerValue") else 0)
    if kind == "popup":
        return _set(R, obj, "selected", R.send(value, "integerValue") if value and R.responds(value, "integerValue")
                    else 0)
    if kind == "image" and (not value or R.is_kind(value, "NSImage")):
        return _set(R, obj, "image", value)
    if kind in ("slider", "level", "stepper"):
        return _set(R, obj, "doubleValue", 0, R.send(value, "doubleValue", float_result=True) if value else 0.0)
    _set(R, obj, "objectValue", R.send(value, "copy") if value and (
        R.is_kind(value, "NSString") or R.is_kind(value, "NSAttributedString")) else value)


@_override("objectValue")
def _cell_object(R, obj, sel):
    kind = cell_kind(R, obj)
    bag = R.state.get(("props", obj), {})
    if kind in ("checkbox", "radio", "button"):
        return R.ret(new_number(R, _state(R, obj), "q"))
    if kind == "popup":
        return R.ret(new_number(R, bag_value(R, obj, "selected"), "q"))
    if kind == "image":
        return R.ret(R.send(obj, "image"))
    if kind in ("slider", "level", "stepper"):
        return R.ret(new_number(R, bag.get("doubleValue", (0, 0.0))[1], "d"))
    if "objectValue" in bag:
        return R.ret(bag["objectValue"][0])
    R.ret(new_string(R, _nib(R, obj)["text"]) if _nib(R, obj).get("text") else 0)


@_override("setStringValue:", "setAttributedStringValue:")
def _cell_set_string(R, obj, sel):
    value = R.x(2)
    _set(R, obj, "objectValue", R.send(value, "copy") if value else 0)


@_override("stringValue")
def _cell_string(R, obj, sel):
    R.ret(new_string(R, cell_text(R, obj)))


@_override("attributedStringValue")
def _cell_attributed(R, obj, sel):
    value = R.state.get(("props", obj), {}).get("objectValue", (0,))[0]
    if value and R.is_kind(value, "NSAttributedString"):
        return R.ret(value)
    pairs = [(new_string(R, "NSFont"), R.send(obj, "font"))]
    if cell_color(R, obj):
        pairs.append((new_string(R, "NSColor"), appkit._color(R, cell_color(R, obj))))
    R.ret(R.send(R.send(R.host("NSAttributedString").addr, "alloc"), "initWithString:attributes:",
                 new_string(R, cell_text(R, obj)), new_dictionary(R, pairs)))


@_override("title")
def _cell_title(R, obj, sel):
    if cell_kind(R, obj) in ("label", "field"):
        return R.ret(new_string(R, cell_text(R, obj)))
    got = bag_value(R, obj, "title")
    R.ret(got or new_string(R, _nib(R, obj).get("text", "")))


@_override("setTitle:")
def _cell_set_title(R, obj, sel):
    _set(R, obj, "objectValue" if cell_kind(R, obj) in ("label", "field") else "title", R.x(2))


@_override("integerValue", "intValue")
def _cell_integer(R, obj, sel):
    value = R.send(obj, "objectValue")
    R.ret(R.send(value, "integerValue") if value and R.responds(value, "integerValue") else 0)


@_override("doubleValue", "floatValue")
def _cell_double(R, obj, sel):
    value = R.send(obj, "objectValue")
    R.result(sel, R.send(value, "doubleValue", float_result=True) if value and R.responds(value, "doubleValue") else 0.0)


@_override("setIntegerValue:", "setIntValue:")
def _cell_set_integer(R, obj, sel):
    n = R.x(2) if sel == "setIntegerValue:" else R.x(2) & 0xFFFFFFFF
    n -= (1 << (64 if sel == "setIntegerValue:" else 32)) if n >> (63 if sel == "setIntegerValue:" else 31) else 0
    R.send(obj, "setObjectValue:", new_number(R, n, "q"))


def _state(R: Runtime, obj: int) -> int:
    got, nib = _get(R, obj, "state", "state", 0)
    return nib if got is None else got


@_override("state")
def _cell_state(R, obj, sel):
    R.ret(_state(R, obj))


@_override("font")
def _cell_font(R, obj, sel):
    got = bag_value(R, obj, "font")
    R.ret(got or appkit._font(R, *cell_font(R, obj)))


@_override("textColor")
def _cell_color(R, obj, sel):
    got = bag_value(R, obj, "textColor")
    R.ret(got or appkit._color(R, cell_color(R, obj) or (0.0, 0.0, 0.0, 0.85)))


@_override("image")
def _cell_image(R, obj, sel):
    got, nib = _get(R, obj, "image", "image", 0)
    R.ret(nib if got is None else got)


@_override("alignment")
def _cell_alignment(R, obj, sel):
    got, nib = _get(R, obj, "alignment", "alignment", 0)
    R.ret(nib if got is None else got)


@_override("isEnabled")
def _cell_enabled(R, obj, sel):
    R.ret(bag_value(R, obj, "enabled", 1) & 0xFF)


@_override("isEditable", "isBordered", "tag")
def _cell_nib_flags(R, obj, sel):
    key = sel[2].lower() + sel[3:] if sel.startswith("is") else sel
    got, nib = _get(R, obj, key, key, 0)
    R.ret(int(nib or 0) if got is None else got)


@_override("action")
def _cell_action(R, obj, sel):
    got = bag_value(R, obj, "action")
    R.ret(got or (R.sel(_nib(R, obj)["action"]) if _nib(R, obj).get("action") else 0))


@_new("NSCell", "formatter")
def _cell_formatter(R, obj, sel):
    R.ret(bag_value(R, obj, "formatter") or _nib(R, obj).get("formatter", 0))


@_new("NSCell", "setFormatter:")
def _cell_set_formatter(R, obj, sel):
    _set(R, obj, "formatter", R.x(2))


@_new("NSCell", "type")
def _cell_type(R, obj, sel):
    R.ret(2 if cell_kind(R, obj) == "image" else 1)


@_new("NSCell", "setType:", "setShowsFirstResponder:", "setRefusesFirstResponder:", "setRepresentedObject:",
      "setBaseWritingDirection:", "setAllowsEditingTextAttributes:", "setImportsGraphics:", "setMenu:",
      "setSendsActionOnEndEditing:")
def _cell_keep(R, obj, sel):
    _set(R, obj, sel[3].lower() + sel[4:-1], R.x(2))


@_new("NSCell", "showsFirstResponder", "refusesFirstResponder", "representedObject", "menu",
      "sendsActionOnEndEditing", "baseWritingDirection", "allowsEditingTextAttributes", "importsGraphics")
def _cell_kept(R, obj, sel):
    R.ret(bag_value(R, obj, sel))


@_new("NSCell", "interiorBackgroundStyle")
def _cell_inner_style(R, obj, sel):
    R.ret(R.send(obj, "backgroundStyle"))


@_new("NSCell", "acceptsFirstResponder", "hasValidObjectValue", "isOpaque")
def _cell_yes(R, obj, sel):
    R.ret(0 if sel == "isOpaque" else 1)


@_new("NSCell", "nextState")
def _cell_next_state(R, obj, sel):
    R.ret(0 if R.send(obj, "state") else 1)


@_new("NSCell", "setNextState")
def _cell_set_next_state(R, obj, sel):
    R.send(obj, "setState:", R.send(obj, "nextState"))


@_new("NSCell", "takeObjectValueFrom:", "takeStringValueFrom:")
def _cell_take(R, obj, sel):
    what = "objectValue" if "Object" in sel else "stringValue"
    R.send(obj, "set" + what[0].upper() + what[1:] + ":", R.send(R.x(2), what))


@_new("NSCell", "highlightColorWithFrame:inView:")
def _cell_highlight_color(R, obj, sel):
    from .gui.draw import ACCENT

    R.ret(appkit._color(R, ACCENT))


@_new("NSButtonCell", "setButtonType:")
def _button_cell_type(R, obj, sel):
    kind = R.x(2)
    _set(R, obj, "buttonType", kind)
    if owner(R, obj):
        R.send(owner(R, obj), "setButtonType:", kind)
    elif kind in (3, 4):
        _set(R, obj, "bordered", 0)


@_new("NSTextFieldCell", "setBackgroundColor:", "setDrawsBackground:", "setPlaceholderAttributedString:",
      "setBezelStyle:")
def _text_cell_set(R, obj, sel):
    _set(R, obj, sel[3].lower() + sel[4:-1], R.x(2))
    control = owner(R, obj)
    if control and sel != "setPlaceholderAttributedString:":
        R.send(control, sel, R.x(2))


@_new("NSTextFieldCell", "drawsBackground")
def _text_cell_draws(R, obj, sel):
    R.ret(bag_value(R, obj, "drawsBackground", 1 if _nib(R, obj).get("background") else 0) & 0xFF)


@_new("NSTextFieldCell", "backgroundColor")
def _text_cell_background(R, obj, sel):
    R.ret(bag_value(R, obj, "backgroundColor") or
          appkit._color(R, _nib(R, obj).get("background") or (1.0, 1.0, 1.0, 1.0)))


@method("NSCell", "copyWithZone:", "copy")
def _cell_copy(R, obj, sel):
    if sel == "copy":                                    # a subclass's -copyWithZone: runs
        return R.ret(R.send(obj, "copyWithZone:", 0))
    c = R.class_of(obj)
    new = R.alloc(c)
    size = max(c.instance_size, 8)
    if size > 8:                                         # the program's own ivars, bit for bit as AppKit does
        R.m.write(new + 8, bytes(R.m.read(obj + 8, size - 8)))
    if isinstance(R.state.get(obj), dict):
        R.state[new] = dict(R.state[obj])
    if ("props", obj) in R.state:
        R.state[("props", new)] = dict(R.state[("props", obj)])
    if R.state.get(("cell-control", obj)):
        R.state[("cell-control", new)] = R.state[("cell-control", obj)]
    R.ret(new)


# ======================================================================= geometry

def _inset(kind: str) -> float:
    return 4.0 if kind == "field" else 2.0


def _natural(R: Runtime, obj: int):
    from .gui.draw import line_height

    kind, font = cell_kind(R, obj), cell_font(R, obj)
    b = gui(R)
    if kind == "image":
        img = R.send(obj, "image")
        return _img(R, img).size if img else (0.0, 0.0)
    if kind in ("button", "checkbox", "radio", "popup"):
        title = R.send(obj, "title")
        w = b.text_width(py_str(R, title) if title else "", font)
        return (w + (20.0 if kind in ("checkbox", "radio") else 28.0), max(18.0, line_height(font)))
    text = cell_text(R, obj)
    lines = text.split("\n")
    return max(b.text_width(line, font) for line in lines) + 2 * _inset(kind), round(line_height(font)) * len(lines)


@_override("cellSize", "cellSizeForBounds:")
def _cell_size(R, obj, sel):
    from .gui.draw import line_height, wrap

    limit = R.d(2) if sel.endswith("Bounds:") else 0.0
    w, h = _natural(R, obj)
    if limit and w > limit and cell_kind(R, obj) in ("label", "field") and _wraps(R, obj):
        font = cell_font(R, obj)
        w, h = limit, round(line_height(font)) * len(wrap(gui(R), cell_text(R, obj), font, limit - 4.0))
    R.ret_d(w, h)


def _wraps(R: Runtime, obj: int) -> bool:
    if bag_value(R, obj, "usesSingleLineMode") & 0xFF:
        return False
    mode = bag_value(R, obj, "lineBreakMode", -1)
    return mode in (-1, 0, 1)                            # by words or characters; else clipped or truncated


@_new("NSCell", "drawingRectForBounds:", "titleRectForBounds:", "imageRectForBounds:")
def _cell_rects(R, obj, sel):
    R.ret_d(*(R.d(i) for i in range(4)))


@_new("NSCell", "calcDrawInfo:", "resetCursorRect:inView:")
def _cell_nothing(R, obj, sel):
    pass


@_new("NSCell", "hitTestForEvent:inRect:ofView:")
def _cell_hit(R, obj, sel):
    R.ret(1 if cell_kind(R, obj) in ("label", "image") else 4)          # content / trackable


@_new("NSCell", "trackMouse:inRect:ofView:untilMouseUp:")
def _cell_track(R, obj, sel):
    R.ret(1)


# ======================================================================= drawing

def draws_itself(R: Runtime, cell: int) -> bool:
    """Whether a cell class of the program's has drawing of its own."""
    c = R.class_of(cell)
    if not c.guest:
        return False
    key = (c.addr, "cell draws")
    if key not in R.cache:
        R.cache[key] = any(f and f[0] == "guest" for f in (
            R.lookup(c, s) for s in ("drawWithFrame:inView:", "drawInteriorWithFrame:inView:",
                                     "drawBezelWithFrame:inView:", "drawTitle:withFrame:inView:")))
    return R.cache[key]


@method("NSCell", "drawWithFrame:inView:")
def _cell_draw(R, obj, sel):
    frame, where = tuple(R.d(i) for i in range(4)), R.x(2)
    p = appkit.painter(R)
    if p is None:
        return
    if cell_kind(R, obj) in ("label", "field") and R.send(obj, "drawsBackground") & 0xFF if \
            R.is_kind(obj, "NSTextFieldCell") else False:
        p.fill_rect(appkit.device_rect(R, frame), _color_rgba(R, R.send(obj, "backgroundColor")))
    R.send(obj, "drawInteriorWithFrame:inView:", where, fargs=frame)


@method("NSCell", "drawInteriorWithFrame:inView:")
def _cell_draw_inside(R, obj, sel):
    p = appkit.painter(R)
    if p is not None:
        draw_cell(R, obj, p, appkit.device_rect(R, tuple(R.d(i) for i in range(4))))


def draw_cell(R: Runtime, obj: int, p, rect) -> None:
    """Draw what a cell shows into a rectangle of the painter."""
    from .gui import draw

    b, control = gui(R), owner(R, obj)
    if control:                                          # a control's cell looks as its control does
        v = view(R, control)
        p.push(rect[0], rect[1])
        kept, v.frame = v.frame, (v.frame[0], v.frame[1], rect[2], rect[3])
        try:
            draw.draw_control(b, R, v, p)
        finally:
            v.frame = kept
            p.pop()
        return
    kind, font = cell_kind(R, obj), cell_font(R, obj)
    lit = bag_value(R, obj, "highlighted") & 0xFF or bag_value(R, obj, "backgroundStyle") == 1
    enabled = bool(R.send(obj, "isEnabled") & 0xFF)
    ink = draw.WHITE if lit else cell_color(R, obj) or draw.TEXT
    x, y, w, h = rect
    if kind == "image":
        img = R.send(obj, "image")
        if img:
            iw, ih = _img(R, img).size
            s = min(1.0, w / iw, h / ih) if iw and ih else 0.0
            draw_image(R, img, (x + (w - iw * s) / 2, y + (h - ih * s) / 2, iw * s, ih * s), p)
        return
    title = R.send(obj, "title") if kind in ("button", "checkbox", "radio", "popup") else 0
    if kind in ("checkbox", "radio"):
        size = 16.0
        text = py_str(R, title) if title else ""
        left = x + (w - size) / 2 - 1 if not text and R.send(obj, "alignment") == 1 else x - 1
        return draw.checkbox(b, p, (left, y, w - 1, h), text, font, _state(R, obj), ink, enabled, kind == "radio")
    if kind == "button":
        img = R.send(obj, "image")
        return draw.button(b, p, rect, py_str(R, title) if title else "", font, ink, draw._image(R, img), enabled,
                           _state(R, obj), bool(R.send(obj, "isBordered") & 0xFF), align=bag_value(R, obj, "alignment", 1) or 1)
    if kind == "popup":
        menu = _nib(R, obj).get("menu") or bag_value(R, obj, "menu")
        items = appkit._menu(R, menu).items if menu else []
        n = bag_value(R, obj, "selected")
        text = appkit._item(R, items[n]).title if n < len(items) else ""
        return draw.popup(b, p, rect, text, font, enabled, draw.TEXT)
    if kind in ("slider", "level", "stepper"):
        value = R.state.get(("props", obj), {}).get("doubleValue", (0, 0.0))[1]
        lo, hi = (R.state.get(("props", obj), {}).get(k, (0, d))[1] for k, d in (("minValue", 0.0), ("maxValue", 1.0)))
        if kind == "stepper":
            return draw.stepper(b, p, rect)
        return (draw.slider if kind == "slider" else draw.progress)(b, p, rect, value, lo, hi)
    value = R.state.get(("props", obj), {}).get("objectValue", (0,))[0]
    draw_text(R, obj, p, rect, value, font, ink if enabled else draw.DIMMED, lit)


def draw_text(R: Runtime, obj: int, p, rect, value: int, font, ink, lit) -> None:
    from .gui import draw

    b = gui(R)
    x, y, w, h = rect
    if value and R.is_kind(value, "NSAttributedString"):
        from .attributed import looks

        runs = [(t, f or font, c) for t, f, c in looks(R, value)]
        if len(runs) > 1 and not any("\n" in t for t, _f, _c in runs):
            at, high = x + 2, max((draw.line_height(f) for _t, f, _c in runs), default=0.0)
            for text, f, color in runs:                      # one line, each piece in its own look
                left = x + w - 2 - at
                if left <= 0:
                    break
                shown = draw.truncated(b, text, f, left)
                p.text(at, y + high - draw.line_height(f), shown, f[0], f[1], draw.WHITE if lit else color or ink)
                at += b.text_width(shown, f)
            return
        if runs:
            font = runs[0][1]
            ink = ink if lit else runs[0][2] or ink
    text = cell_text(R, obj)
    if not text:
        text, ink = _nib(R, obj).get("placeholder", ""), draw.DIMMED
    align = R.send(obj, "alignment")
    many = h > 2.2 * draw.line_height(font) and _wraps(R, obj)
    draw.text_in(b, p, (x + 2, y, max(0.0, w - 4), h), text, font, ink, align if align in (1, 2) else 0, middle=False,
                 ellipsis=not many, wraps=many)


@_new("NSButtonCell", "drawBezelWithFrame:inView:", "drawImage:withFrame:inView:")
def _button_cell_part(R, obj, sel):
    p = appkit.painter(R)
    if p is None:
        return
    rect = appkit.device_rect(R, tuple(R.d(i) for i in range(4)))
    if sel.startswith("drawImage"):
        return draw_image(R, R.x(2), rect, p)
    from .gui.draw import button

    button(gui(R), p, rect, "", (13.0, False))


@_new("NSButtonCell", "drawTitle:withFrame:inView:")
def _button_cell_title(R, obj, sel):
    from .gui import draw

    p, rect = appkit.painter(R), tuple(R.d(i) for i in range(4))
    if p is not None and R.x(2):
        draw.text_in(gui(R), p, appkit.device_rect(R, rect), py_str(R, R.x(2) if R.is_kind(R.x(2), "NSString") else R.send(R.x(2), "string")), cell_font(R, obj),
                     align=1)
    R.ret_d(*rect)


def paint_custom_cell(R: Runtime, v, p) -> bool:
    """A control whose cell class draws itself: let it. False: the control looks the usual way."""
    cell: Optional[int] = R.state.get(("cell", v.obj))
    if not cell or v.custom_draw or not draws_itself(R, cell):
        return False
    R.state[("cell-control", cell)] = v.obj
    with appkit.painting(R, v, p):
        R.send(cell, "drawWithFrame:inView:", v.obj, fargs=(0.0, 0.0, v.frame[2], v.frame[3]))
    return True

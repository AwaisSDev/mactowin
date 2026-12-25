"""NSAlert. One of text and buttons alone is the host's own dialog; one with more in it (a view of the program's, "do not show
this again", help) or whose buttons the program has changed is a panel of ours, laid out as macOS does."""

from __future__ import annotations

from typing import Dict, List, Optional

from .appkit import app_state, gui, view
from .appkit_extras import _app_icon, named_image
from .appkit_labels import label_size
from .appkit_windows import STOP, begin_sheet, run_modal
from .foundation import new_array, new_string, py_str
from .objc import Runtime, call_block, classmethod_, host_class, method

FIRST = 1000                                       # NSAlertFirstButtonReturn
WIDTH, EDGE, ICON, GAP = 420.0, 20.0, 64.0, 16.0

host_class("_MTWAlertButtons", "NSObject")


class Alert:
    def __init__(self):
        self.message, self.info, self.style, self.icon = "Alert", "", 0, 0
        self.titles: List[str] = []
        self.buttons: List[int] = []
        self.accessory = self.suppression = self.panel = self.delegate = self.anchor = 0
        self.suppresses = self.helps = self.custom = self.legacy = False
        self.code: Optional[int] = None
        self.parent = 0
        self.fields: Dict[str, int] = {}


def alert(R: Runtime, obj: int) -> Alert:
    a = R.state.get(obj)
    if not isinstance(a, Alert):
        a = R.state[obj] = Alert()
    return a


@method("NSAlert", "init")
def _init(R, obj, sel):
    alert(R, obj)
    R.ret(obj)


for _sel, _name in (("messageText", "message"), ("informativeText", "info")):
    @method("NSAlert", f"set{_sel[0].upper()}{_sel[1:]}:")
    def _set_text(R, obj, sel, name=_name):
        setattr(alert(R, obj), name, py_str(R, R.x(2)) if R.x(2) else "")

    @method("NSAlert", _sel)
    def _get_text(R, obj, sel, name=_name):
        R.ret(new_string(R, getattr(alert(R, obj), name)))

for _sel, _name in (("alertStyle", "style"), ("delegate", "delegate"), ("helpAnchor", "anchor"), ("accessoryView", "accessory"),
                    ("showsHelp", "helps"), ("showsSuppressionButton", "suppresses"), ("icon", "icon")):
    @method("NSAlert", f"set{_sel[0].upper()}{_sel[1:]}:")
    def _set(R, obj, sel, name=_name, flag=_name in ("helps", "suppresses")):
        setattr(alert(R, obj), name, bool(R.x(2) & 0xFF) if flag else R.x(2))

    if _name != "icon":
        @method("NSAlert", _sel)
        def _get(R, obj, sel, name=_name):
            R.ret(int(getattr(alert(R, obj), name)))


@method("NSAlert", "icon")
def _icon(R, obj, sel):
    R.ret(alert(R, obj).icon or named_image(R, "NSApplicationIcon"))


def _target(R: Runtime, obj: int) -> int:
    """What a button's press goes to, unless the program says otherwise."""
    known = R.data_cells.setdefault("alert_targets", {})
    if obj not in known:
        known[obj] = R.alloc(R.host("_MTWAlertButtons"))
        R.state[known[obj]] = obj
    return known[obj]


@method("NSAlert", "addButtonWithTitle:")
def _add_button(R, obj, sel):
    a, title = alert(R, obj), py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(_button(R, obj, a, title))


def _button(R: Runtime, obj: int, a: Alert, title: str) -> int:
    b = R.send(R.host("NSButton").addr, "buttonWithTitle:target:action:", new_string(R, title), _target(R, obj), R.sel("_pressed:"))
    n = len(a.buttons)
    R.send(b, "setTag:", {0: 1, 1: 0, 2: 0xFFFFFFFFFFFFFFFF}[n] if a.legacy and n < 3 else FIRST + n)
    key = "\r" if n == 0 else "\x1b" if title == "Cancel" else "d" if title == "Don't Save" else ""
    if key:
        R.send(b, "setKeyEquivalent:", new_string(R, key))
    if key == "d":
        R.send(b, "setKeyEquivalentModifierMask:", 1 << 20)
    a.buttons.append(b)
    a.titles.append(title)
    return b


@method("NSAlert", "buttons")
def _buttons(R, obj, sel):
    a = alert(R, obj)
    a.custom = True                                # (it may change them: then they are the ones shown)
    R.ret(new_array(R, list(a.buttons)))


@method("NSAlert", "suppressionButton")
def _suppression(R, obj, sel):
    a = alert(R, obj)
    if not a.suppression:
        a.suppression = R.send(R.host("NSButton").addr, "checkboxWithTitle:target:action:",
                               new_string(R, "Do not show this message again"), 0, 0)
    R.ret(a.suppression)


@classmethod_("NSAlert", "alertWithMessageText:defaultButton:alternateButton:otherButton:informativeTextWithFormat:")
def _legacy(R, cls, sel):
    from .foundation import ns_format

    message, titles = py_str(R, R.x(2)) if R.x(2) else "", [py_str(R, b) if b else "" for b in (R.x(3), R.x(4), R.x(5))]
    info = ns_format(R, py_str(R, R.x(6)), R.m.sp) if R.x(6) else ""
    obj = R.send(R.send(cls, "alloc"), "init")
    a = alert(R, obj)
    a.message, a.info, a.legacy = message, info, True
    for i, title in enumerate(titles):
        if title or i == 0:
            R.send(_button(R, obj, a, title or "OK"), "setTag:", (1, 0, 0xFFFFFFFFFFFFFFFF)[i])
    R.ret(obj)


@classmethod_("NSAlert", "alertWithError:")
def _with_error(R, cls, sel):
    err = R.x(2)
    texts = [R.send(err, s) if err else 0 for s in ("localizedDescription", "localizedRecoverySuggestion")]
    options = R.send(err, "localizedRecoveryOptions") if err and R.responds(err, "localizedRecoveryOptions") else 0
    obj = R.send(R.send(cls, "alloc"), "init")
    a = alert(R, obj)
    a.message = py_str(R, texts[0]) if texts[0] else "An error occurred."
    a.info = py_str(R, texts[1]) if texts[1] else ""
    for title in R.state.get(options, []) if options else []:
        _button(R, obj, a, py_str(R, title))
    R.ret(obj)


# ======================================================================= the panel

def _place(R: Runtime, view: int, x: float, y: float, w: float, h: float) -> None:
    R.send(view, "setFrame:", fargs=(x, y, w, h))


def _label(R: Runtime, text: str, bold: bool, width: float) -> tuple:
    label = R.send(R.host("NSTextField").addr, "wrappingLabelWithString:", new_string(R, text))
    fonts = R.host("NSFont").addr
    R.send(label, "setFont:", R.send(fonts, "boldSystemFontOfSize:" if bold else "systemFontOfSize:", fargs=(13.0 if bold else 11.0,)))
    return label, max(14.0, label_size(R, view(R, label), width)[1])


def _size(R: Runtime, view: int) -> tuple:
    return R.send(view, "frame", full=True)[2][2:]


def lay_out(R: Runtime, obj: int) -> int:
    """The panel, with everything the alert has now."""
    a = alert(R, obj)
    if not a.buttons:
        _button(R, obj, a, "OK")
    if not a.panel:
        a.panel = R.send(R.send(R.host("NSPanel").addr, "alloc"), "initWithContentRect:styleMask:backing:defer:", 1, 2, 0,
                         fargs=(0.0, 0.0, WIDTH, 160.0))
        R.send(a.panel, "setReleasedWhenClosed:", 0)
    icon = a.icon or named_image(R, "NSApplicationIcon")
    pictured = bool(a.icon) or any(getattr(_app_icon(R), k) for k in ("path", "data", "rgba"))      # (a program may have none)
    content, left = R.send(a.panel, "contentView"), EDGE + (ICON + GAP if pictured else 0.0)
    for old in list(R.state.get(R.send(content, "subviews"), [])):
        R.send(old, "removeFromSuperview")
    sizes = []
    for b in a.buttons:
        R.send(b, "sizeToFit")
        w, h = _size(R, b)
        sizes.append((max(80.0, w + 8), max(28.0, h)))
    row = sum(w for w, _h in sizes) + 8.0 * (len(sizes) - 1)
    aw, ah = _size(R, a.accessory) if a.accessory else (0.0, 0.0)
    width = max(WIDTH, left + aw + EDGE, 2 * EDGE + row + (36 if a.helps else 0))
    inner = width - left - EDGE

    y = EDGE                                       # from the bottom up
    x = width - EDGE
    for b, (w, h) in zip(a.buttons, sizes):
        x -= w
        _place(R, b, x, y, w, h)
        R.send(content, "addSubview:", b)
        x -= 8.0
    if a.helps:
        if "help" not in a.fields:
            a.fields["help"] = R.send(R.host("NSButton").addr, "buttonWithTitle:target:action:", new_string(R, "?"), _target(R, obj),
                                      R.sel("_help:"))
        _place(R, a.fields["help"], EDGE, y, 28.0, 28.0)
        R.send(content, "addSubview:", a.fields["help"])
    y += max(h for _w, h in sizes) + 16
    if a.suppresses:
        box = R.send(obj, "suppressionButton")
        R.send(box, "sizeToFit")
        w, h = _size(R, box)
        _place(R, box, left, y, min(max(w, 60.0), inner), h)
        R.send(content, "addSubview:", box)
        y += h + 12
    if a.accessory:
        _place(R, a.accessory, left, y, aw, ah)
        R.send(content, "addSubview:", a.accessory)
        y += ah + 12
    for text, bold in ((a.info, False), (a.message, True)):
        if text:
            label, h = _label(R, text, bold, inner)
            _place(R, label, left, y, inner, h)
            R.send(content, "addSubview:", label)
            y += h + 8
    height = max(y - 8 + EDGE, 2 * EDGE + ICON + 44 if pictured else 0.0)
    if height > y - 8 + EDGE:                      # little text: it starts at the top all the same
        shift = height - (y - 8 + EDGE)
        for v in list(R.state.get(R.send(content, "subviews"), [])):
            fx, fy, fw, fh = R.send(v, "frame", full=True)[2]
            if fx >= left and v not in a.buttons:
                _place(R, v, fx, fy + shift, fw, fh)
    if pictured:
        picture = R.send(R.send(R.host("NSImageView").addr, "alloc"), "initWithFrame:", fargs=(EDGE, height - EDGE - ICON, ICON, ICON))
        R.send(picture, "setImage:", icon)
        R.send(content, "addSubview:", picture)
    R.send(a.panel, "setContentSize:", fargs=(width, height))
    return a.panel


@method("NSAlert", "layout")
def _layout(R, obj, sel):
    lay_out(R, obj)


@method("NSAlert", "window")
def _window(R, obj, sel):
    a = alert(R, obj)
    a.custom = True
    R.ret(a.panel or lay_out(R, obj))


def _simple(R: Runtime, a: Alert) -> bool:
    return not (a.accessory or a.suppresses or a.helps or a.custom)


def _ask(R: Runtime, a: Alert) -> int:
    """The host's dialog. The answer is the button's tag."""
    index = gui(R).message_box(a.message, a.info, a.titles or ["OK"])
    return _answer(R, a, index)


def _answer(R: Runtime, a: Alert, index: int) -> int:
    if a.legacy and index < len(a.buttons):
        return R.send(a.buttons[index], "tag")
    return FIRST + index


def _answered(R: Runtime, a: Alert) -> Optional[int]:
    """What a script says beforehand (answer:<button>)."""
    answers = getattr(gui(R), "answers", None)
    if answers and len(answers[0]) == 1 and answers[0][0] in (a.titles or ["OK"]):
        return _ask(R, a)
    return None


@method("NSAlert", "runModal")
def _run(R, obj, sel):
    a = alert(R, obj)
    given = _ask(R, a) if _simple(R, a) else _answered(R, a)
    if given is None:
        a.parent, panel = 0, lay_out(R, obj)
        R.send(panel, "center")
        if a.accessory and R.responds(panel, "makeFirstResponder:") and R.send(a.accessory, "acceptsFirstResponder") & 0xFF:
            R.send(panel, "makeFirstResponder:", a.accessory)
        given = run_modal(R, panel) & 0xFFFFFFFFFFFFFFFF
        R.send(panel, "orderOut:", 0)
    R.ret(given)


@method("_MTWAlertButtons", "_pressed:")
def _pressed(R, obj, sel):
    a, code = alert(R, R.state[obj]), R.send(R.x(2), "tag")
    if a.parent:
        R.send(a.parent, "endSheet:returnCode:", a.panel, code)
    else:
        R.send(app_state(R).app, "stopModalWithCode:", code)


@method("_MTWAlertButtons", "_help:")
def _help(R, obj, sel):
    a = alert(R, R.state[obj])
    if a.delegate and R.responds(a.delegate, "alertShowHelp:"):
        R.send(a.delegate, "alertShowHelp:", R.state[obj])


def _sheet(R: Runtime, obj: int, parent: int, done) -> None:
    a = alert(R, obj)
    given = _ask(R, a) if _simple(R, a) or not parent else _answered(R, a)
    if given is not None:
        return done(given)
    a.parent = parent
    begin_sheet(R, parent, lay_out(R, obj), done)


@method("NSAlert", "beginSheetModalForWindow:completionHandler:")
def _begin_sheet(R, obj, sel):
    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(3)) if R.x(3) else 0
    _sheet(R, obj, R.x(2), lambda code: block and call_block(R, block, code & 0xFFFFFFFFFFFFFFFF))


@method("NSAlert", "beginSheetModalForWindow:modalDelegate:didEndSelector:contextInfo:")
def _begin_sheet_legacy(R, obj, sel):
    target, name, context = R.x(3), R.sel_name(R.x(4)) if R.x(4) else "", R.x(5)
    _sheet(R, obj, R.x(2), lambda code: target and name and R.send(target, name, obj, code & 0xFFFFFFFFFFFFFFFF, context))


__all__ = ["Alert", "alert", "lay_out", "STOP"]

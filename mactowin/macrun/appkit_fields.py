"""Editing in text fields: the field editor, the delegate methods and notifications of NSControl, what
Return, Tab and Escape do, and the values controls hold (objectValue, formatters, bindings).

A field being edited has a session (a FieldEditor) from becomeFirstResponder to resignFirstResponder. The
window's field editor object (an NSTextView, or what windowWillReturnFieldEditor:toObject: gives) works on
that session, so delegates that get it in control:textView:doCommandBySelector: can use it as on a Mac.
On Windows the EDIT control does the typing and the session follows it.
"""

from __future__ import annotations

from typing import Optional

from . import appkit
from .appkit import gui, view, window
from .appkit_extras import APPKIT_MODULES, _color_rgba, bag_value, binding_value_changed
from .foundation import method, new_number, new_string, post_notification, py_str
from .foundation_collections import _new, new_dictionary
from .objc import Runtime
from .textedit import Editor

APPKIT_MODULES.add("appkit_fields")

RETURN, TAB, BACKTAB, CANCEL = 16, 17, 18, 23          # NSTextMovement


class FieldEditor(Editor):
    def __init__(self, R: Runtime, v, obj: int):
        super().__init__()
        self.R, self.v, self.obj = R, v, obj
        self.changed = False                 # whether controlTextDidBeginEditing: was sent
        self.busy = False

    @property
    def text(self) -> str:
        return self.v.text

    def line_range(self, pos: int):
        return 0, len(self.v.text)

    def vertical(self, pos: int, lines: int) -> int:
        return 0 if lines < 0 else len(self.v.text)

    def replace(self, start: int, end: int, new: str) -> bool:
        text = self.v.text
        self.v.text = text[:start] + new + text[end:]
        self.anchor = self.head = start + len(new)
        self.column = None
        appkit._changed(self.R, self.v)
        self.selection_changed()
        edited(self.R, self)
        return True

    def selection_changed(self) -> None:
        gui(self.R).select_text(self.v, self.anchor, self.head)

    def sync(self) -> None:
        """Take over what a native control did on its own."""
        b = gui(self.R)
        if self.v.native is not None:
            self.v.text = b.read_text(self.v)
            got = b.text_selection(self.v)
            if got:
                self.anchor, self.head = got


def session(R: Runtime, win: int) -> Optional[FieldEditor]:
    return R.state.get(("editing", win)) if win else None


def field_session(R: Runtime, obj: int) -> Optional[FieldEditor]:
    s = session(R, view(R, obj).window)
    return s if s is not None and s.v.obj == obj else None


def first_responder(R: Runtime, win: int) -> int:
    """What the program sees as first responder: the field editor while a field is being edited."""
    s = session(R, win)
    return s.obj if s is not None else R.state.get(("first-responder", win), 0)


# ======================================================================= sessions

def begin(R: Runtime, v, select: bool = True) -> FieldEditor:
    obj = R.send(v.window, "fieldEditor:forObject:", 1, v.obj)
    s = FieldEditor(R, v, obj)
    R.state[("editing", v.window)] = s
    R.state[("text-editor", obj)] = s
    R.state[("next-responder", obj)] = v.obj
    s.anchor, s.head = (0, len(v.text)) if select else (len(v.text),) * 2
    s.selection_changed()
    return s


def _note(R: Runtime, s: FieldEditor, name: str, movement: Optional[int] = None) -> int:
    info = [(new_string(R, "NSFieldEditor"), s.obj)]
    if movement is not None:
        info.append((new_string(R, "NSTextMovement"), new_number(R, movement, "q")))
    note = R.alloc(R.host("NSNotification"))
    R.state[note] = (new_string(R, name), s.obj, new_dictionary(R, info))
    return note


def edited(R: Runtime, s: FieldEditor) -> None:
    """The user changed the text of the field being edited."""
    if s.busy:
        return
    s.busy = True
    try:
        if not s.changed:
            s.changed = True
            R.send(s.v.obj, "textShouldBeginEditing:", s.obj)
            R.send(s.v.obj, "textDidBeginEditing:", _note(R, s, "NSTextDidBeginEditingNotification"))
        _forget_value(R, s.v.obj)
        R.send(s.v.obj, "textDidChange:", _note(R, s, "NSTextDidChangeNotification"))
        if _continuous(R, s.v.obj):
            _write_binding(R, s.v)
        if R.is_kind(s.v.obj, "NSSearchField") and s.v.action and not bag_value(R, s.v.obj,
                                                                                "sendsWholeSearchString"):
            appkit.perform_action(R, s.v.action, s.v.target, s.v.obj)
    finally:
        s.busy = False


def end(R: Runtime, s: FieldEditor, movement: int = 0) -> None:
    v = s.v
    s.sync()
    R.state.pop(("editing", v.window), None)
    R.state.pop(("text-editor", s.obj), None)
    if s.changed:
        _reformat(R, v)
        _write_binding(R, v)
    R.send(v.obj, "textDidEndEditing:", _note(R, s, "NSTextDidEndEditingNotification", movement))
    if s.changed and movement != RETURN and bag_value(R, v.obj, "sendsActionOnEndEditing") and v.action:
        appkit.perform_action(R, v.action, v.target, v.obj)
    appkit._changed(R, v)
    if ("cell-edit", v.obj) in R.state:
        from .appkit_table import finish_edit

        finish_edit(R, v.obj, s.changed)


def end_editing(R: Runtime, win: int) -> bool:
    """End what is being edited in a window. False: the field's delegate refuses."""
    s = session(R, win)
    if s is None:
        return True
    s.sync()
    if not R.send(s.v.obj, "textShouldEndEditing:", s.obj) & 0xFF:
        return False
    end(R, s)
    return True


# ---- what the Windows backend reports about its EDIT controls

def editing_began(R: Runtime, v) -> None:
    if v.window and R.state.get(("first-responder", v.window), 0) != v.obj:
        R.send(v.window, "makeFirstResponder:", v.obj)


def text_changed(R: Runtime, v) -> None:
    s = field_session(R, v.obj)
    if s is None:
        return
    before = v.text
    s.sync()
    if v.text != before:
        edited(R, s)


def field_key(R: Runtime, v, name: str, flags: int) -> bool:
    """A key an EDIT control leaves to the program."""
    from . import appkit_events as ev

    if field_session(R, v.obj) is None:
        return False
    ev.key(R, window(R, v.window), name, flags)
    return True


def typed(R: Runtime, v, text: str) -> None:
    """A script fills a field in, as if the user had typed it."""
    if v.window and R.state.get(("first-responder", v.window), 0) != v.obj:
        R.send(v.window, "makeFirstResponder:", v.obj)
    s = field_session(R, v.obj)
    if s is None:
        v.text = text
        return appkit._changed(R, v)
    s.replace(0, len(v.text), text)


# ======================================================================= commands

def command(R: Runtime, s: FieldEditor, name: str) -> bool:
    """A command the field editor got from the keyboard. True: done."""
    v = s.v
    s.sync()
    if R.is_kind(v.obj, "NSTextField"):
        d = R.send(v.obj, "delegate")
        ask = "control:textView:doCommandBySelector:"
        if d and R.responds(d, ask) and R.send(d, ask, v.obj, s.obj, R.sel(name)) & 0xFF:
            return True
    if session(R, v.window) is not s:
        return True
    if name == "insertNewline:":
        if R.send(v.obj, "textShouldEndEditing:", s.obj) & 0xFF:
            end(R, s, RETURN)
            sent = bool(v.action) and appkit.perform_action(R, v.action, v.target, v.obj)
            if R.state.get(("first-responder", v.window)) == v.obj and session(R, v.window) is None:
                begin(R, v).selection_changed()
            if not sent and v.window:
                from . import appkit_events as ev

                now = ev.events(R).current
                if now:
                    R.send(v.window, "performKeyEquivalent:", now)
        return True
    if name in ("insertTab:", "insertBacktab:"):
        back = name == "insertBacktab:"
        if R.send(v.obj, "textShouldEndEditing:", s.obj) & 0xFF:
            end(R, s, BACKTAB if back else TAB)
            R.send(v.window, "selectPreviousKeyView:" if back else "selectNextKeyView:", v.obj)
        return True
    if name == "cancelOperation:":
        if R.is_kind(v.obj, "NSSearchField") and v.text:
            s.replace(0, len(v.text), "")
            return True
        from . import appkit_events as ev

        now = ev.events(R).current
        if now and R.send(v.window, "performKeyEquivalent:", now) & 0xFF:
            return True
        up = v.superview
        while up:
            if R.responds(up, name):
                R.send(up, name, s.obj)
                return True
            up = R.send(up, "nextResponder")
        return True
    if name == "insertNewlineIgnoringFieldEditor:":
        return s.insert("\n")
    if name == "insertTabIgnoringFieldEditor:":
        return s.insert("\t")
    return s.perform(name)


# ======================================================================= NSTextField

def _editable(v) -> bool:
    return v.kind == "field" and v.editable and v.enabled


@method("NSTextField", "acceptsFirstResponder")
def _field_accepts(R, obj, sel):
    R.ret(1 if _editable(view(R, obj)) else 0)


@method("NSTextField", "becomeFirstResponder")
def _field_become(R, obj, sel):
    v = view(R, obj)
    if _editable(v) and v.window and field_session(R, obj) is None:
        begin(R, v)
    R.ret(1)


@method("NSTextField", "resignFirstResponder")
def _field_resign(R, obj, sel):
    s = field_session(R, obj)
    R.ret(1 if s is None or end_editing(R, s.v.window) else 0)


@method("NSTextField", "keyDown:")
def _field_key_down(R, obj, sel):
    s = field_session(R, obj)
    if s is not None:
        return R.send(s.obj, "keyDown:", R.x(2))
    R.send(obj, "keyDown:", R.x(2), cls=R.host("NSControl"))


@method("NSTextField", "mouseDown:")
def _field_mouse_down(R, obj, sel):
    s = field_session(R, obj)
    if s is None:
        return R.send(obj, "mouseDown:", R.x(2), cls=R.host("NSControl"))
    from .appkit_events import _info, from_window

    e = _info(R, R.x(2))
    if e.get("clicks", 1) > 1:
        return s.perform("selectWord:" if e["clicks"] == 2 else "selectAll:") and None
    x = from_window(R, obj, *e["location"])[0] - 4
    b, best = gui(R), len(s.text)
    for i in range(len(s.text)):
        if b.text_width(s.text[:i + 1], s.v.font) > x + b.text_width(s.text[i], s.v.font) / 2:
            best = i
            break
    s.select(best)


@method("NSTextField", "currentEditor")
def _field_current_editor(R, obj, sel):
    s = field_session(R, obj)
    R.ret(s.obj if s else 0)


@_new("NSControl", "currentEditor")
def _control_current_editor(R, obj, sel):
    R.ret(0)


@_new("NSControl", "validateEditing", "updateCell:", "updateCellInside:", "takeObjectValueFrom:")
def _control_validate(R, obj, sel):
    s = field_session(R, obj)
    if s is not None:
        s.sync()
    if sel == "takeObjectValueFrom:":
        R.send(obj, "setObjectValue:", R.send(R.x(2), "objectValue"))


@_new("NSControl", "abortEditing")
def _control_abort(R, obj, sel):
    s = field_session(R, obj)
    if s is not None:
        R.state.pop(("editing", s.v.window), None)
        R.state.pop(("text-editor", s.obj), None)
    R.ret(1 if s else 0)


@_new("NSControl", "selectText:")
def _control_select_text(R, obj, sel):
    v = view(R, obj)
    if not v.window:
        return
    if R.state.get(("first-responder", v.window), 0) != obj:
        R.send(v.window, "makeFirstResponder:", obj)
    s = field_session(R, obj)
    if s is not None:
        s.sync()
        s.select(0, len(v.text))
        s.selection_changed()


@_new("NSWindow", "endEditingFor:")
def _win_end_editing(R, obj, sel):
    s = session(R, obj)
    if s is not None:
        end(R, s)


@method("NSTextField", "setDelegate:")
def _field_set_delegate(R, obj, sel):
    R.state[("delegate", obj)] = R.x(2)


@method("NSTextField", "delegate")
def _field_delegate(R, obj, sel):
    R.ret(R.state.get(("delegate", obj), 0))


def _tell(R: Runtime, obj: int, note: int, name: str, delegate_sel: str) -> None:
    info = R.state[note][2]
    d = R.send(obj, "delegate") if R.responds(obj, "delegate") else 0
    if d and R.responds(d, delegate_sel):
        mine = R.alloc(R.host("NSNotification"))
        R.state[mine] = (new_string(R, name), obj, info)
        R.send(d, delegate_sel, mine)
    post_notification(R, name, obj, info)


@method("NSTextField", "textDidBeginEditing:")
def _field_did_begin(R, obj, sel):
    _tell(R, obj, R.x(2), "NSControlTextDidBeginEditingNotification", "controlTextDidBeginEditing:")


@method("NSTextField", "textDidChange:")
def _field_did_change(R, obj, sel):
    _tell(R, obj, R.x(2), "NSControlTextDidChangeNotification", "controlTextDidChange:")


@method("NSTextField", "textDidEndEditing:")
def _field_did_end(R, obj, sel):
    _tell(R, obj, R.x(2), "NSControlTextDidEndEditingNotification", "controlTextDidEndEditing:")


@method("NSTextField", "textShouldBeginEditing:", "textShouldEndEditing:")
def _field_should(R, obj, sel):
    d = R.send(obj, "delegate")
    ask = "control:" + sel
    R.ret(R.send(d, ask, obj, R.x(2)) & 0xFF if d and R.responds(d, ask) else 1)


@method("NSTextField", "isEditable")
def _field_is_editable(R, obj, sel):
    R.ret(1 if view(R, obj).editable else 0)


@method("NSTextField", "isSelectable")
def _field_is_selectable(R, obj, sel):
    R.ret(1 if view(R, obj).editable or bag_value(R, obj, "selectable") else 0)


@method("NSTextField", "setDrawsBackground:", "setBackgroundColor:")
def _field_background(R, obj, sel):
    v = view(R, obj)
    bag = R.state.setdefault(("props", obj), {})
    bag["drawsBackground" if sel == "setDrawsBackground:" else "backgroundColor"] = (R.x(2), 0.0)
    if sel == "setBackgroundColor:" and "drawsBackground" not in bag and v.kind == "label":
        bag["drawsBackground"] = (1, 0.0)
    color = bag.get("backgroundColor", (0,))[0]
    v.background = _color_rgba(R, color) if color and bag.get("drawsBackground", (0,))[0] & 0xFF else None
    appkit._changed(R, v)


@_new("NSTextField", "drawsBackground", "isBezeled", "isBordered")
def _field_look(R, obj, sel):
    key = sel[2].lower() + sel[3:] if sel.startswith("is") else sel
    R.ret(bag_value(R, obj, key, 1 if view(R, obj).kind == "field" and sel != "isBordered" else 0) & 0xFF)


@_new("NSTextField", "placeholderString")
def _field_placeholder(R, obj, sel):
    text = view(R, obj).placeholder
    R.ret(new_string(R, text) if text else 0)


@_new("NSTextField", "setPlaceholderAttributedString:")
def _field_placeholder_attributed(R, obj, sel):
    v = view(R, obj)
    v.placeholder = py_str(R, R.send(R.x(2), "string")) if R.x(2) else ""
    appkit._changed(R, v)


@_new("NSTextField", "textColor")
def _field_color(R, obj, sel):
    R.ret(appkit._color(R, view(R, obj).text_color or (0.0, 0.0, 0.0, 0.85)))


# ======================================================================= the values of controls

def _forget_value(R: Runtime, obj: int) -> None:
    R.state.pop(("object-value", obj), None)
    R.state.pop(("attributed-value", obj), None)


def _formatter(R: Runtime, obj: int) -> int:
    f = bag_value(R, obj, "formatter")
    if not f:
        cell = R.state.get(("cell", obj))
        f = bag_value(R, cell, "formatter") if cell else 0
    return f


def _reformat(R: Runtime, v) -> None:
    """The typed text goes through the field's formatter."""
    f = _formatter(R, v.obj)
    if not f:
        return
    out = R.m.libc.malloc_(8)
    R.m.put_u64(out, 0)
    if R.send(f, "getObjectValue:forString:errorDescription:", out, new_string(R, v.text), 0) & 0xFF:
        value = R.m.u64(out)
        R.state[("object-value", v.obj)] = value
        text = R.send(f, "stringForObjectValue:", value) if value else 0
        if text:
            v.text = py_str(R, text)


def _continuous(R: Runtime, obj: int) -> bool:
    from .appkit_extras import _bindings, _option

    b = _bindings(R).get((obj, "value"))
    got = _option(R, b.options, "NSContinuouslyUpdatesValue") if b is not None else 0
    return bool(got and R.send(got, "boolValue") & 0xFF)


def _write_binding(R: Runtime, v) -> None:
    binding_value_changed(R, v.obj, "value", R.send(v.obj, "objectValue"))


def control_value_changed(R: Runtime, v) -> None:
    """The user changed a control: write it back to what the control is bound to."""
    from .appkit_extras import _bindings

    bound = _bindings(R)
    if not bound:
        return
    if (v.obj, "value") in bound:
        if v.kind in ("checkbox", "radio"):
            value = new_number(R, 1 if v.state == 1 else 0, "c")
        elif v.kind in ("slider", "stepper"):
            value = new_number(R, v.value, "d")
        else:
            value = R.send(v.obj, "objectValue")
        binding_value_changed(R, v.obj, "value", value)
    if v.kind == "popup":
        item = R.send(v.obj, "selectedItem")
        for name, get in (("selectedIndex", lambda: new_number(R, v.selected, "q")),
                          ("selectedTag", lambda: new_number(R, R.send(item, "tag") if item else 0, "q")),
                          ("selectedValue", lambda: R.send(item, "title") if item else 0),
                          ("selectedObject", lambda: R.send(item, "representedObject") if item else 0)):
            if (v.obj, name) in bound:
                binding_value_changed(R, v.obj, name, get())


@_new("NSControl", "setObjectValue:")
def _control_set_object(R, obj, sel):
    v, value = view(R, obj), R.x(2)
    if v.kind in ("checkbox", "radio", "button"):
        return R.send(obj, "setState:", R.send(value, "integerValue") if value else 0)
    if v.kind in ("slider", "stepper"):
        return R.send(obj, "setDoubleValue:", fargs=(R.send(value, "doubleValue", float_result=True)
                                                     if value else 0.0,))
    if value and R.is_kind(value, "NSAttributedString"):
        return R.send(obj, "setAttributedStringValue:", value)
    f = _formatter(R, obj)
    text = 0
    if f and value:
        text = R.send(f, "stringForObjectValue:", value)
    if not text and value:
        text = value if R.is_kind(value, "NSString") else R.send(value, "description")
    R.send(obj, "setStringValue:", text or new_string(R, ""))
    R.state[("object-value", obj)] = value


@_new("NSControl", "objectValue")
def _control_object(R, obj, sel):
    v = view(R, obj)
    if v.kind in ("checkbox", "radio", "button"):
        return R.ret(new_number(R, v.state, "q"))
    if v.kind in ("slider", "stepper"):
        return R.ret(new_number(R, v.value, "d"))
    kept = R.state.get(("object-value", obj))
    if kept is None and _formatter(R, obj):
        R.send(obj, "stringValue")                     # brings v.text up to date
        _reformat(R, v)
        kept = R.state.get(("object-value", obj))
    R.ret(kept if kept is not None else R.send(obj, "stringValue"))


@_new("NSControl", "setFormatter:")
def _control_set_formatter(R, obj, sel):
    R.state.setdefault(("props", obj), {})["formatter"] = (R.x(2), 0.0)


@_new("NSControl", "formatter")
def _control_formatter(R, obj, sel):
    R.ret(_formatter(R, obj))


@_new("NSControl", "setAttributedStringValue:")
def _control_set_attributed(R, obj, sel):
    value = R.x(2)
    R.send(obj, "setStringValue:", R.send(value, "string") if value else new_string(R, ""))
    if value:
        R.state[("attributed-value", obj)] = R.send(value, "copy")
        appkit._changed(R, view(R, obj))


@_new("NSControl", "attributedStringValue")
def _control_attributed(R, obj, sel):
    kept = R.state.get(("attributed-value", obj))
    if kept:
        return R.ret(kept)
    v = view(R, obj)
    attrs = new_dictionary(R, [(new_string(R, "NSFont"), R.send(obj, "font"))] + (
        [(new_string(R, "NSColor"), appkit._color(R, v.text_color))] if v.text_color else []))
    R.ret(R.send(R.send(R.host("NSAttributedString").addr, "alloc"), "initWithString:attributes:",
                 R.send(obj, "stringValue"), attrs))

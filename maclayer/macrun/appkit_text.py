"""NSText and NSTextView."""

from __future__ import annotations

from typing import Optional

from .appkit_extras import APPKIT_MODULES
from .foundation import method, new_string, py_str
from .objc import Runtime
from .textedit import COMMANDS, Editor, char_index, u16_index

APPKIT_MODULES.add("appkit_text")


def editor(R: Runtime, obj: int) -> Optional[Editor]:
    """The Editor behind an NSText: the field being edited, or the text view's own text."""
    e = R.state.get(("text-editor", obj))
    if e is not None:
        e.sync()
        return e
    from .appkit_textview import current

    return current(R, obj)


@method("NSText", *COMMANDS)
def _text_command(R, obj, sel):
    e = editor(R, obj)
    if e is not None:
        e.perform(sel)


@method("NSText", "doCommandBySelector:")
def _text_do_command(R, obj, sel):
    from .appkit_fields import FieldEditor, command

    e, name = editor(R, obj), R.sel_name(R.x(2))
    if isinstance(e, FieldEditor):
        if not command(R, e, name) and R.responds(obj, name):
            R.send(obj, name, 0)
        return
    d = R.state.get(("props", obj), {}).get("delegate", (0,))[0]
    if d and R.responds(d, "textView:doCommandBySelector:") and \
            R.send(d, "textView:doCommandBySelector:", obj, R.x(2)) & 0xFF:
        return
    if name in COMMANDS and e.field_editor and name in ("insertNewline:", "insertTab:"):
        return
    R.send(obj, "doCommandBySelector:", R.x(2), cls=R.host("NSResponder"))


@method("NSText", "keyDown:")
def _text_key_down(R, obj, sel):
    from .foundation import new_array

    R.send(obj, "interpretKeyEvents:", new_array(R, [R.x(2)]))


@method("NSText", "insertText:", "insertText:replacementRange:")
def _text_insert(R, obj, sel):
    e = editor(R, obj)
    if e is None or not R.x(2):
        return
    from .appkit_fields import FieldEditor

    if not isinstance(e, FieldEditor):
        from .appkit_textview import insert_text

        return insert_text(R, e, R.x(2), *((R.x(3), R.x(4)) if sel.endswith("Range:") else ()))
    text = py_str(R, R.send(R.x(2), "string") if R.is_kind(R.x(2), "NSAttributedString") else R.x(2))
    if sel.endswith("replacementRange:") and R.x(3) != 0x7FFFFFFFFFFFFFFF:
        a = char_index(e.text, R.x(3))
        e.replace(a, char_index(e.text, R.x(3) + R.x(4)), text)
    else:
        e.insert(text)


@method("NSText", "string")
def _text_string(R, obj, sel):
    e = editor(R, obj)
    R.ret(new_string(R, e.text if e is not None else ""))


@method("NSText", "setString:")
def _text_set_string(R, obj, sel):
    e = editor(R, obj)
    from .appkit_fields import FieldEditor

    text = py_str(R, R.x(2)) if R.x(2) else ""
    if isinstance(e, FieldEditor):
        e.replace(0, len(e.text), text)
    else:
        from .appkit_textview import set_string

        set_string(R, e, text)


@method("NSText", "selectedRange")
def _text_selected(R, obj, sel):
    e = editor(R, obj)
    a, b = (u16_index(e.text, e.start), u16_index(e.text, e.end)) if e is not None else (0, 0)
    R.ret(a)
    R.m.set_x(1, b - a)


def _pasteboard(R: Runtime) -> int:
    return R.send(R.host("NSPasteboard").addr, "generalPasteboard")


@method("NSText", "copy:", "cut:")
def _text_copy(R, obj, sel):
    e = editor(R, obj)
    if e is None or e.start == e.end:
        return
    pb = _pasteboard(R)
    R.send(pb, "clearContents")
    R.send(pb, "setString:forType:", new_string(R, e.text[e.start:e.end]), new_string(R, "public.utf8-plain-text"))
    if sel == "cut:":
        e.insert("")


@method("NSText", "paste:", "pasteAsPlainText:")
def _text_paste(R, obj, sel):
    e = editor(R, obj)
    s = R.send(_pasteboard(R), "stringForType:", new_string(R, "public.utf8-plain-text"))
    if e is not None and s:
        e.insert(py_str(R, s))


@method("NSText", "delete:")
def _text_delete(R, obj, sel):
    e = editor(R, obj)
    if e is not None and e.start != e.end:
        e.insert("")

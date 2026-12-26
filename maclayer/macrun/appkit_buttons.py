"""A button's title with attributes: its colour and font, in the button and in its cell."""

from __future__ import annotations

from . import appkit
from .appkit import view
from .appkit_cells import _color_rgba, owner
from .attributed import AttributedText
from .foundation import new_string, py_str
from .foundation_collections import new_dictionary
from .objc import _HOST_METHODS, Runtime, method

TITLES = {"attributedTitle": "attributed-title", "attributedAlternateTitle": "attributed-alternate-title"}


def _value(R: Runtime, attrs: int, name: str) -> int:
    return R.send(attrs, "objectForKey:", new_string(R, name)) if attrs else 0


def _take(R: Runtime, obj: int, title: int) -> None:
    """The button looks as the title's first letter says."""
    v = view(R, obj)
    st = R.state.get(title) if title else None
    v.text = py_str(R, R.send(title, "string")) if title else ""
    attrs = st.runs[0][2] if isinstance(st, AttributedText) and st.runs else 0
    color, font = _value(R, attrs, "NSColor"), _value(R, attrs, "NSFont")
    if color:
        v.text_color = _color_rgba(R, color)
    got = R.state.get(font) if font else None
    if isinstance(got, tuple) and len(got) == 2:
        v.font = got
    appkit._changed(R, v)


def _button(R: Runtime, obj: int) -> int:
    return obj if R.is_kind(obj, "NSControl") else owner(R, obj)


@method("NSButton", "setAttributedTitle:", "setAttributedAlternateTitle:")
@method("NSButtonCell", "setAttributedTitle:", "setAttributedAlternateTitle:")
def _set_title(R, obj, sel):
    key = TITLES["attributedTitle" if sel == "setAttributedTitle:" else "attributedAlternateTitle"]
    title = R.send(R.x(2), "copy") if R.x(2) else 0
    button = _button(R, obj)
    for o in {obj, button} - {0}:
        R.state[(key, o)] = title
    if button and key == "attributed-title":
        _take(R, button, title)


@method("NSButton", "attributedTitle", "attributedAlternateTitle")
@method("NSButtonCell", "attributedTitle", "attributedAlternateTitle")
def _title(R, obj, sel):
    known = R.state.get((TITLES[sel], obj)) or R.state.get((TITLES[sel], _button(R, obj)))
    if known:
        return R.ret(known)
    style = R.send(R.host("NSMutableParagraphStyle").addr, "new")
    R.send(style, "setAlignment:", 1)
    pairs = [(new_string(R, "NSParagraphStyle"), style)]
    font = R.send(obj, "font")
    if font:
        pairs.append((new_string(R, "NSFont"), font))
    button = _button(R, obj)
    if button and view(R, button).text_color:
        pairs.append((new_string(R, "NSColor"), appkit._color(R, view(R, button).text_color)))
    text = R.send(obj, "title" if sel == "attributedTitle" else "alternateTitle")
    R.ret(R.send(R.send(R.host("NSAttributedString").addr, "alloc"), "initWithString:attributes:", text or new_string(R, ""), new_dictionary(R, pairs)))


def _forgets(cls: str) -> None:
    """A plain title takes the place of the other."""
    before = _there(cls, "setTitle:")

    @method(cls, "setTitle:")
    def set_plain(R, obj, sel):
        for o in {obj, _button(R, obj)} - {0}:
            R.state.pop(("attributed-title", o), None)
        before(R, obj, sel)


def _there(cls: str, sel: str):
    for c in (cls, "NSCell" if cls.endswith("Cell") else "NSControl"):
        fn = _HOST_METHODS.get((c, False), {}).get(sel)
        if fn is not None:
            return fn
    raise KeyError(sel)


_forgets("NSButton")
_forgets("NSButtonCell")

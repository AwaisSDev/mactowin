"""Cocoa bindings: views, menus, tables and controllers that follow keys of a program's objects.

-bind:toObject:withKeyPath:options: (called by the program or by a nib's binding connectors) makes a
Binding: an observation of the key path (kvo.py) that gives the value to the bound object, through the
value transformer, and with the placeholders for no value, no selection and several values. What a
binding does to its target is in _APPLY, by class and binding name; names numbered on ("enabled2")
join the first ("enabled" is the AND of all, "hidden" the OR). When the user changes a control,
`control_changed` writes the value back.
"""

from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Tuple

from . import kvo
from .controllers import controller, marker_name, node_children, tree_root, _node, _node_path
from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import _equal, _indexes, _items, new_dictionary, new_index_set
from .objc import Runtime, classmethod_, method

DEFAULT_PLACEHOLDERS = {"NSMultipleValuesMarker": "Multiple Values", "NSNoSelectionMarker": "No Selection",
                        "NSNotApplicableMarker": "Not Applicable"}


class Binding:
    def __init__(self, target: int, binding: str, observed: int, key_path: str, options: int):
        self.target, self.binding, self.observed, self.key_path, self.options = (target, binding, observed,
                                                                                key_path, options)
        self.base = re.sub(r"(?<=[a-zA-Z])\d+$", "", binding)
        self.watch: Optional[kvo.Observation] = None
        self.automatic = False                            # a table's, made because its columns are bound

    def option(self, R: Runtime, name: str) -> int:
        return R.send(self.options, "objectForKey:", new_string(R, name)) if self.options else 0

    def flag(self, R: Runtime, name: str, default: bool = False) -> bool:
        got = self.option(R, name)
        return bool(R.send(got, "boolValue") & 0xFF) if got else default

    def transformer(self, R: Runtime) -> int:
        """The value transformer, by object or by name (the built-in ones work without a class)."""
        t = self.option(R, "NSValueTransformer")
        if not t:
            name = self.option(R, "NSValueTransformerName")
            t = R.send(R.host("NSValueTransformer").addr, "valueTransformerForName:", name) if name else 0
        return t

    def raw(self, R: Runtime) -> int:
        return R.send(self.observed, "valueForKeyPath:", new_string(R, self.key_path)) if self.observed else 0

    def transformed(self, R: Runtime, value: int) -> int:
        t = self.transformer(R)
        return R.send(t, "transformedValue:", value) if t else value

    def resolve(self, R: Runtime) -> Tuple[int, str, int]:
        """(value, marker's name or "", placeholder): what the target is to show."""
        return self.show(R, self.raw(R))

    def show(self, R: Runtime, raw: int) -> Tuple[int, str, int]:
        name = marker_name(R, raw)
        if name:
            return 0, name, self.option(R, {"NSMultipleValuesMarker": "NSMultipleValuesPlaceholder",
                                            "NSNoSelectionMarker": "NSNoSelectionPlaceholder"}.get(
                                                name, "NSNotApplicablePlaceholder"))
        value = self.transformed(R, raw)
        if value and R.is_kind(value, "NSNull"):
            value = 0
        return value, "", self.option(R, "NSNullPlaceholder") if not value else 0

    def write(self, R: Runtime, value: int) -> None:
        """Give a value back to the observed object."""
        if not self.observed:
            return
        t = self.transformer(R)
        if t:
            if not R.send(R.class_of(t).addr, "allowsReverseTransformation") & 0xFF:
                return
            value = R.send(t, "reverseTransformedValue:", value)
        path = new_string(R, self.key_path)
        if self.flag(R, "NSValidatesImmediately"):
            cell = R.m.libc.malloc_(16)
            R.m.put_u64(cell, value)
            R.m.put_u64(cell + 8, 0)
            if not R.send(self.observed, "validateValue:forKeyPath:error:", cell, path, cell + 8) & 0xFF:
                push(R, self)                             # what was there comes back
                return
            value = R.m.u64(cell)
        R.send(self.observed, "setValue:forKeyPath:", value, path)
        _write_compound(R, self)


def _write_compound(R: Runtime, b: Binding) -> None:
    """A controller whose content is one value (say, in the user defaults) hands it back whole."""
    if not b.observed or not R.is_kind(b.observed, "NSObjectController"):
        return
    for name in ("contentArray", "content", "contentObject"):
        c = bindings(R).get((b.observed, name))
        if c is not None and c.observed and c.flag(R, "NSHandlesContentAsCompoundValue"):
            content = controller(R, b.observed).content
            R.send(c.observed, "setValue:forKeyPath:", c_reverse(R, c, content), new_string(R, c.key_path))


def c_reverse(R: Runtime, b: Binding, value: int) -> int:
    t = b.transformer(R)
    return R.send(t, "reverseTransformedValue:", value) if t else value


def bindings(R: Runtime) -> Dict[Tuple[int, str], Binding]:
    return R.data_cells.setdefault("bindings", {})        # (target, binding) -> Binding


def group(R: Runtime, target: int, base: str) -> List[Binding]:
    """A target's bindings of one kind, "enabled", "enabled2" and so on."""
    all_of = bindings(R)
    names = R.data_cells.setdefault("binding_names", {}).get(target, ())
    return [all_of[(target, n)] for n in names if (target, n) in all_of and all_of[(target, n)].base == base]


def bound(R: Runtime, target: int, name: str) -> Optional[Binding]:
    return bindings(R).get((target, name))


# ======================================================================= what bindings do

_APPLY: Dict[Tuple[str, str], Callable] = {}


def _applies(classes: str, names: str):
    """fn(R, target, binding, value, marker's name, placeholder)"""
    def deco(fn):
        for c in classes.split():
            for n in names.split():
                _APPLY[(c, n)] = fn
        return fn
    return deco


def push(R: Runtime, b: Binding) -> None:
    """The observed value changed (or the binding was just made): give it to the bound object."""
    if not b.observed:
        return
    if b.base in ("enabled", "editable"):
        return _push_all(R, b.target, b.base)
    if b.base == "hidden":
        values = [g.resolve(R) for g in group(R, b.target, "hidden")]
        return R.send(b.target, "setHidden:", int(any(_true(R, v, p) for v, _m, p in values)))
    if b.base.startswith("displayPattern"):
        return _push_pattern(R, b)
    if b.base in ("target", "argument", "doubleClickTarget", "doubleClickArgument"):
        if b.base in ("target", "doubleClickTarget"):
            _push_all(R, b.target, "enabled")
        return
    value, marker, placeholder = b.resolve(R)
    c = R.class_of(b.target)
    own = c is not None and b.base[:1].isalpha() and _own_accessor(R, c, b.base)
    while c is not None and not own:
        fn = _APPLY.get((c.name, b.base))
        if fn is not None:
            return fn(R, b.target, b, value, marker, placeholder)
        c = c.superclass
    R.send(b.target, "setValue:forKey:", value or (0 if not placeholder else placeholder), new_string(R, b.base))


def _own_accessor(R: Runtime, c, name: str) -> bool:
    """Whether the program's class takes this binding itself (its own -setValue: for "value")."""
    found = R.lookup(c, f"set{name[:1].upper()}{name[1:]}:")
    return bool(found) and found[0] == "guest"


def _true(R: Runtime, value: int, placeholder: int = 0) -> bool:
    value = value or placeholder
    if not value:
        return False
    return bool(R.send(value, "boolValue") & 0xFF) if R.responds(value, "boolValue") else True


def _push_all(R: Runtime, target: int, base: str) -> None:
    """Enabled (or editable) when every binding says so and the value bound has somewhere to go."""
    state = R.state.setdefault(("binding-conditions", target), set())
    mine = group(R, target, base)
    ok = base not in state
    for b in mine:
        value, _marker, placeholder = b.resolve(R)
        ok = ok and _true(R, value, placeholder)
    if base == "enabled":
        for b in group(R, target, "target"):
            ok = ok and bool(b.raw(R)) and not marker_name(R, b.raw(R))
    if mine or ok != R.state.get(("binding-allowed", target, base), True) or group(R, target, "target"):
        R.state[("binding-allowed", target, base)] = ok
        setter = "setEnabled:" if base == "enabled" else "setEditable:"
        if R.responds(target, setter):
            R.send(target, setter, int(ok))


def _condition(R: Runtime, b: Binding, base: str, ok: bool) -> None:
    """NSConditionallySetsEnabled/Editable: nothing selected means nothing to change."""
    option = "NSConditionallySetsEnabled" if base == "enabled" else "NSConditionallySetsEditable"
    state = R.state.setdefault(("binding-conditions", b.target), set())
    was = base in state
    if ok or not b.flag(R, option, True):
        state.discard(base)
    else:
        state.add(base)
    if was != (base in state):
        _push_all(R, b.target, base)


def _number(R: Runtime, value: int) -> float:
    return R.send(value, "doubleValue", float_result=True) if value and R.responds(value, "doubleValue") else 0.0


def _integer(R: Runtime, value: int, default: int = 0) -> int:
    n = R.send(value, "integerValue") if value and R.responds(value, "integerValue") else default
    return n - (1 << 64) if n >> 63 else n


def _text(R: Runtime, value: int) -> str:
    return py_str(R, value if R.is_kind(value, "NSString") else R.send(value, "description")) if value else ""


# ----------------------------------------------------------------------- controls

@_applies("NSTextField NSSecureTextField NSSearchField NSTokenField NSComboBox", "value")
def _text_value(R, target, b, value, marker, placeholder):
    from .appkit import view

    v = view(R, target)
    if marker or placeholder:
        text = _text(R, placeholder) if placeholder else DEFAULT_PLACEHOLDERS.get(marker, "")
        R.send(target, "setObjectValue:", 0)
        if v.editable or v.kind == "field":
            kept = R.state.setdefault(("own-placeholder", target), R.send(target, "placeholderString") or 0)
            R.send(target, "setPlaceholderString:", new_string(R, text) if text else kept)
        else:
            R.send(target, "setStringValue:", new_string(R, text))
    else:
        kept = R.state.pop(("own-placeholder", target), None)
        if kept is not None:
            R.send(target, "setPlaceholderString:", kept)
        R.send(target, "setObjectValue:", value)
    if v.editable or "editable" in R.state.get(("binding-conditions", target), ()):
        _condition(R, b, "editable", marker in ("", "NSMultipleValuesMarker"))


@_applies("NSButton NSButtonCell", "value")
def _button_value(R, target, b, value, marker, placeholder):
    if marker == "NSMultipleValuesMarker" and not placeholder:
        R.send(target, "setAllowsMixedState:", 1)
        R.send(target, "setState:", 0xFFFFFFFFFFFFFFFF)
    else:
        n = _integer(R, value or placeholder)
        R.send(target, "setState:", (n if n < 0 else int(bool(n))) & 0xFFFFFFFFFFFFFFFF)
    _condition(R, b, "enabled", marker in ("", "NSMultipleValuesMarker"))


@_applies("NSButton NSMenuItem NSWindow NSBox NSButtonCell NSTabViewItem", "title")
def _title(R, target, b, value, marker, placeholder):
    text = _text(R, value or placeholder)
    if text or not marker:
        R.send(target, "setTitle:", new_string(R, text))


@_applies("NSButton", "alternateTitle")
def _alternate_title(R, target, b, value, marker, placeholder):
    R.send(target, "setAlternateTitle:", new_string(R, _text(R, value or placeholder)))


@_applies("NSMenuItem", "value")
def _item_value(R, target, b, value, marker, placeholder):
    n = _integer(R, value or placeholder)
    R.send(target, "setState:", (-1 if marker == "NSMultipleValuesMarker" else int(bool(n))) & 0xFFFFFFFFFFFFFFFF)


@_applies("NSSlider NSStepper NSLevelIndicator NSProgressIndicator NSSliderCell NSStepperCell",
          "value minValue maxValue")
def _amount(R, target, b, value, marker, placeholder):
    x = _number(R, value or placeholder)
    if b.base == "value":
        if R.is_kind(target, "NSProgressIndicator") and marker:
            return
        R.send(target, "setDoubleValue:", fargs=(x,))
        if R.is_kind(target, "NSControl"):
            _condition(R, b, "enabled", marker in ("", "NSMultipleValuesMarker"))
        return
    if marker:
        return
    R.send(target, f"set{b.base[0].upper()}{b.base[1:]}:", fargs=(x,))
    again = bound(R, target, "value")                     # the value may fit now
    if again is not None:
        push(R, again)


@_applies("NSProgressIndicator", "isIndeterminate animate")
def _progress(R, target, b, value, marker, placeholder):
    on = _true(R, value, placeholder)
    if b.base == "animate":
        R.send(target, "startAnimation:" if on else "stopAnimation:", 0)
    else:
        R.send(target, "setIndeterminate:", int(on))


@_applies("NSImageView NSImageCell", "value data valueURL valuePath")
def _image_value(R, target, b, value, marker, placeholder):
    R.send(target, "setImage:", _image(R, value or placeholder))
    if R.is_kind(target, "NSImageView"):
        _condition(R, b, "editable", marker in ("", "NSMultipleValuesMarker"))


@_applies("NSButton NSMenuItem NSTabViewItem", "image alternateImage")
def _button_image(R, target, b, value, marker, placeholder):
    R.send(target, "setImage:" if b.base == "image" else "setAlternateImage:", _image(R, value or placeholder))


def _image(R: Runtime, value: int) -> int:
    if not value or R.is_kind(value, "NSImage"):
        return value
    new = R.send(R.host("NSImage").addr, "alloc")
    if R.is_kind(value, "NSData"):
        return R.send(new, "initWithData:", value)
    if R.is_kind(value, "NSURL"):
        return R.send(new, "initWithContentsOfURL:", value)
    if R.is_kind(value, "NSString"):
        return R.send(new, "initWithContentsOfFile:", R.send(value, "stringByExpandingTildeInPath")) or \
            R.send(R.host("NSImage").addr, "imageNamed:", value)
    return 0


@_applies("NSColorWell", "value")
def _well_value(R, target, b, value, marker, placeholder):
    if value or placeholder:
        R.send(target, "setColor:", value or placeholder)
    _condition(R, b, "enabled", marker in ("", "NSMultipleValuesMarker"))


@_applies("NSDatePicker", "value minDate maxDate")
def _date_value(R, target, b, value, marker, placeholder):
    if b.base == "value":
        if value or placeholder:
            R.send(target, "setDateValue:", value or placeholder)
        _condition(R, b, "enabled", marker in ("", "NSMultipleValuesMarker"))
    else:
        R.send(target, f"set{b.base[0].upper()}{b.base[1:]}:", value)


@_applies("NSPathControl", "value")
def _path_value(R, target, b, value, marker, placeholder):
    if value and R.is_kind(value, "NSString"):
        value = R.send(R.host("NSURL").addr, "fileURLWithPath:", R.send(value, "stringByExpandingTildeInPath"))
    R.send(target, "setURL:", value)


@_applies("NSControl NSTextView NSButton", "fontBold fontItalic fontSize fontName fontFamilyName font")
def _font_part(R, target, b, value, marker, placeholder):
    value = value or placeholder
    font = R.send(target, "font") or R.send(R.host("NSFont").addr, "systemFontOfSize:", fargs=(13.0,))
    manager = R.send(R.host("NSFontManager").addr, "sharedFontManager")
    if b.base == "font":
        font = value or font
    elif b.base in ("fontBold", "fontItalic"):
        trait = 2 if b.base == "fontBold" else 1
        on = _true(R, value)
        font = R.send(manager, "convertFont:toHaveTrait:" if on else "convertFont:toNotHaveTrait:", font, trait) or font
    elif b.base == "fontSize":
        size = _number(R, value)
        font = R.send(manager, "convertFont:toSize:", font, fargs=(size,)) or font if size > 0 else font
    elif value:
        size = R.send(font, "pointSize", float_result=True)
        font = R.send(R.host("NSFont").addr, "fontWithName:size:", value, fargs=(size,)) or font
    R.send(target, "setFont:", font)


@_applies("NSView NSMenuItem NSToolbarItem", "toolTip")
def _tool_tip(R, target, b, value, marker, placeholder):
    text = _text(R, value or placeholder)
    R.send(target, "setToolTip:", new_string(R, text) if text else 0)


@_applies("NSControl NSTextView", "textColor")
def _text_color(R, target, b, value, marker, placeholder):
    if (value or placeholder) and R.responds(target, "setTextColor:"):
        R.send(target, "setTextColor:", value or placeholder)


@_applies("NSWindow", "visible documentEdited representedURL representedFilename miniwindowTitle miniwindowImage")
def _window_part(R, target, b, value, marker, placeholder):
    if b.base == "visible":
        R.send(target, "orderFront:" if _true(R, value, placeholder) else "orderOut:", 0)
    elif b.base == "documentEdited":
        R.send(target, "setDocumentEdited:", int(_true(R, value, placeholder)))
    else:
        R.send(target, "setValue:forKey:", value, new_string(R, b.base))


@_applies("NSTextView", "value attributedString data valueURL valuePath")
def _text_view_value(R, target, b, value, marker, placeholder):
    value = value or placeholder
    if b.base in ("valueURL", "valuePath"):
        url = value
        if value and R.is_kind(value, "NSString"):
            url = R.send(R.host("NSURL").addr, "fileURLWithPath:", R.send(value, "stringByExpandingTildeInPath"))
        if url:
            R.send(R.send(target, "textStorage"), "readFromURL:options:documentAttributes:error:", url, 0, 0, 0)
    else:
        R.send(target, f"set{b.base[0].upper()}{b.base[1:]}:", value)
    _condition(R, b, "editable", marker in ("", "NSMultipleValuesMarker"))


def _push_pattern(R: Runtime, b: Binding) -> None:
    """displayPatternValue1, 2...: "%{value1}@ of %{value2}@"."""
    parts = group(R, b.target, b.base)
    pattern = next((py_str(R, p) for p in (g.option(R, "NSDisplayPattern") for g in parts) if p), "%{value1}@")
    values = {}
    for i, g in enumerate(parts):
        value, marker, placeholder = g.resolve(R)
        number = re.search(r"\d+$", g.binding)
        name = f"{'title' if b.base.endswith('Title') else 'value'}{number.group() if number else i + 1}"
        if marker and not placeholder:
            return _show_pattern(R, b, DEFAULT_PLACEHOLDERS.get(marker, ""))
        values[name] = _text(R, value or placeholder)
    text = re.sub(r"%\{(\w+)\}@", lambda m: values.get(m.group(1).replace("title", "value"),
                                                       values.get(m.group(1), "")), pattern)
    _show_pattern(R, b, text)


def _show_pattern(R: Runtime, b: Binding, text: str) -> None:
    title = b.base == "displayPatternTitle"
    if title and R.responds(b.target, "setTitle:"):
        R.send(b.target, "setTitle:", new_string(R, text))
    else:
        R.send(b.target, "setStringValue:", new_string(R, text))


# ----------------------------------------------------------------------- choices

@_applies("NSPopUpButton NSPopUpButtonCell", "content contentValues contentObjects")
def _popup_content(R, target, b, value, marker, placeholder):
    from .appkit import view

    content = bound(R, target, "contentObjects") or bound(R, target, "content")
    titles = bound(R, target, "contentValues")
    objects = _list(R, content.resolve(R)[0]) if content else []
    names = _list(R, titles.resolve(R)[0]) if titles else objects
    if not objects and titles:
        objects = names
    keep = R.send(target, "indexOfSelectedItem")
    R.send(target, "removeAllItems")
    menu = R.send(target, "menu")
    first = titles or content
    items = []
    if first is not None and first.flag(R, "NSInsertsNullPlaceholder"):
        empty = first.option(R, "NSNullPlaceholder")
        items.append((_text(R, empty), 0))
    items += [(_text(R, names[i]) if i < len(names) else "", o) for i, o in enumerate(objects)]
    for text, o in items:
        item = R.send(menu, "addItemWithTitle:action:keyEquivalent:", new_string(R, text), 0, new_string(R, ""))
        if o:
            R.send(item, "setRepresentedObject:", o)
    chosen = [g for n in ("selectedObject", "selectedValue", "selectedTag", "selectedIndex")
              for g in [bound(R, target, n)] if g is not None]
    if chosen:
        push(R, chosen[0])
    elif items:
        R.send(target, "selectItemAtIndex:", keep if 0 <= keep < len(items) else 0)
    v = view(R, target)
    v.enabled = v.enabled


def _list(R: Runtime, value: int) -> List[int]:
    if not value:
        return []
    return _items(R, value) if R.is_kind(value, "NSArray") or R.is_kind(value, "NSSet") else [value]


@_applies("NSPopUpButton NSPopUpButtonCell", "selectedObject selectedValue selectedTag selectedIndex")
def _popup_selection(R, target, b, value, marker, placeholder):
    items = _items(R, R.send(target, "itemArray"))
    if b.base == "selectedTag":
        found = bool(value or placeholder) and \
            R.send(target, "selectItemWithTag:", _integer(R, value or placeholder) & 0xFFFFFFFFFFFFFFFF) & 0xFF
        if not found and not marker and not value and items:
            R.send(target, "selectItemWithTag:", 0)
        index = None
    elif b.base == "selectedIndex":
        index = _integer(R, value or placeholder, -1 if marker else 0)
    else:
        value = value or placeholder
        index = -1
        for i, item in enumerate(items):
            o = R.send(item, "representedObject") if b.base == "selectedObject" else R.send(item, "title")
            if o == value or o and value and (_equal(R, o, value) or b.base == "selectedValue" and
                                              _text(R, value) == _text(R, o)):
                index = i
                break
        if index < 0 and value and b.base == "selectedValue" and not marker:
            R.send(target, "addItemWithTitle:", new_string(R, _text(R, value)))
            index = len(items)
    if index is not None:
        R.send(target, "selectItemAtIndex:", index & 0xFFFFFFFFFFFFFFFF)
    _condition(R, b, "enabled", marker in ("", "NSMultipleValuesMarker"))


@_applies("NSComboBox", "content contentValues")
def _combo_content(R, target, b, value, marker, placeholder):
    if b.base == "content" and bound(R, target, "contentValues") is not None:
        return
    R.send(target, "removeAllItems")
    R.send(target, "addItemsWithObjectValues:", new_array(R, _list(R, value)))


@_applies("NSSegmentedControl NSSegmentedCell", "selectedIndex selectedTag selectedLabel")
def _segment_selection(R, target, b, value, marker, placeholder):
    value = value or placeholder
    if b.base == "selectedIndex":
        R.send(target, "setSelectedSegment:", _integer(R, value, -1) & 0xFFFFFFFFFFFFFFFF)
    elif b.base == "selectedTag":
        R.send(target, "selectSegmentWithTag:", _integer(R, value) & 0xFFFFFFFFFFFFFFFF)
    else:
        for i in range(R.send(target, "segmentCount")):
            if _text(R, R.send(target, "labelForSegment:", i)) == _text(R, value):
                R.send(target, "setSelectedSegment:", i)
    if R.is_kind(target, "NSSegmentedControl"):
        _condition(R, b, "enabled", marker in ("", "NSMultipleValuesMarker"))


@_applies("NSTabView", "selectedIndex selectedIdentifier selectedLabel")
def _tab_selection(R, target, b, value, marker, placeholder):
    value = value or placeholder
    if marker:
        return
    if b.base == "selectedIndex":
        i = _integer(R, value)
        if 0 <= i < R.send(target, "numberOfTabViewItems"):
            R.send(target, "selectTabViewItemAtIndex:", i)
    elif value:
        for i, item in enumerate(_items(R, R.send(target, "tabViewItems"))):
            got = R.send(item, "identifier" if b.base == "selectedIdentifier" else "label")
            if got and _equal(R, got, value):
                R.send(target, "selectTabViewItemAtIndex:", i)


@_applies("NSSearchField", "predicate")
def _search_predicate(R, target, b, value, marker, placeholder):
    pass                                                  # goes the other way: `search_changed`


# ----------------------------------------------------------------------- controllers

@_applies("NSObjectController NSArrayController NSTreeController",
          "content contentObject contentArray contentSet contentArrayForMultipleSelection")
def _controller_content(R, target, b, value, marker, placeholder):
    if b.base == "contentArrayForMultipleSelection":
        return
    c = controller(R, target)
    if value and value == c.content and R.is_kind(value, "NSArray") and not c.busy and \
            R.is_kind(target, "NSArrayController"):
        from .controllers import rearrange

        return rearrange(R, target, keys=("content",))
    R.send(target, "setContent:", value)


@_applies("NSArrayController", "selectionIndexes sortDescriptors filterPredicate")
def _array_controller_part(R, target, b, value, marker, placeholder):
    if b.base == "filterPredicate" or value:
        R.send(target, f"set{b.base[0].upper()}{b.base[1:]}:", value)


@_applies("NSTreeController", "selectionIndexPaths sortDescriptors")
def _tree_controller_part(R, target, b, value, marker, placeholder):
    if value:
        R.send(target, f"set{b.base[0].upper()}{b.base[1:]}:", value)


@_applies("NSArrayController NSTreeController NSObjectController", "managedObjectContext")
def _no_core_data(R, target, b, value, marker, placeholder):
    pass


# ======================================================================= tables

def _split_arranged(path: str) -> Tuple[str, str]:
    """"arrangedObjects.name" -> what the rows are, and the key of each."""
    for head in ("arrangedObjects", "content"):
        if path == head or path.startswith(head + "."):
            return head, path[len(head) + 1:]
    head, _, rest = path.rpartition(".")
    return head, rest


@_applies("NSTableColumn", "value attributedString image objectValue")
def _column_value(R, target, b, value, marker, placeholder):
    from .appkit_table import reload

    t = _table_of(R, target)
    if t:
        _follow_columns(R, t, b)
        reload(R, t)


@_applies("NSTableColumn", "content contentValues contentObjects selectedObject selectedValue selectedTag "
          "selectedIndex font fontBold fontItalic fontSize fontName textColor alignment toolTip minValue maxValue")
def _column_other(R, target, b, value, marker, placeholder):
    from .appkit_table import changed

    t = _table_of(R, target)
    if t:
        changed(R, t)


@_applies("NSTableColumn", "title headerTitle")
def _column_title(R, target, b, value, marker, placeholder):
    R.send(R.send(target, "headerCell"), "setStringValue:", new_string(R, _text(R, value or placeholder)))


def _table_of(R: Runtime, column: int) -> int:
    return R.send(column, "tableView")


def _follow_columns(R: Runtime, table: int, column: Binding) -> None:
    """A table with a column bound to a controller follows that controller: rows, selection, order."""
    if bound(R, table, "content") is not None or not column.observed:
        return
    source, tree = column.observed, R.is_kind(column.observed, "NSTreeController")
    if not (tree or R.is_kind(source, "NSArrayController")):
        head, _rest = _split_arranged(column.key_path)
        if head:
            make(R, table, "content", source, head, 0, automatic=True)
        return
    make(R, table, "content", source, "arrangedObjects", 0, automatic=True)
    if tree:
        if bound(R, table, "selectionIndexPaths") is None:
            make(R, table, "selectionIndexPaths", source, "selectionIndexPaths", 0, automatic=True)
    elif bound(R, table, "selectionIndexes") is None:
        make(R, table, "selectionIndexes", source, "selectionIndexes", 0, automatic=True)
    if bound(R, table, "sortDescriptors") is None:
        make(R, table, "sortDescriptors", source, "sortDescriptors", 0, automatic=True)


@_applies("NSTableView NSOutlineView", "content")
def _table_content(R, target, b, value, marker, placeholder):
    from .appkit_table import reload

    reload(R, target)
    for name in ("selectionIndexes", "selectionIndexPaths"):
        again = bound(R, target, name)
        if again is not None:
            push(R, again)


@_applies("NSTableView NSOutlineView", "selectionIndexes")
def _table_selection(R, target, b, value, marker, placeholder):
    from .appkit_table import select

    select(R, target, set(_indexes(R, value)) if value else set())


@_applies("NSOutlineView", "selectionIndexPaths")
def _outline_selection(R, target, b, value, marker, placeholder):
    from .appkit_table import count, select, table
    from .foundation_objects import _ip

    t = table(R, target)
    count(R, target)
    paths = {_ip(R, p) for p in _items(R, value)} if value else set()
    select(R, target, {i for i, it in enumerate(t.items) if _node_path(R, it[0]) in paths} if paths else set())


@_applies("NSTableView NSOutlineView", "sortDescriptors rowHeight")
def _table_part(R, target, b, value, marker, placeholder):
    if b.base == "rowHeight":
        if value:
            R.send(target, "setRowHeight:", fargs=(_number(R, value),))
    elif value:
        R.send(target, "setSortDescriptors:", value)


def table_rows(R: Runtime, table: int) -> Optional[List[int]]:
    """The objects of a bound table's rows; None when it has a data source of the old kind."""
    b = bound(R, table, "content")
    if b is None:
        return None
    value = b.raw(R)
    return [] if marker_name(R, value) else _list(R, b.transformed(R, value))


def outline_root(R: Runtime, table: int) -> Optional[int]:
    """The node whose children an outline view bound to a tree controller shows."""
    b = bound(R, table, "content")
    if b is None:
        return None
    if R.is_kind(b.observed, "NSTreeController"):
        return tree_root(R, b.observed)
    value = b.raw(R)
    return value if value and R.is_kind(value, "NSTreeNode") else None


def _row_object(R: Runtime, table: int, row: int) -> int:
    from .appkit_table import count, table as state

    count(R, table)
    t = state(R, table)
    if t.outline:
        return _node(R, t.items[row][0]).object if row < len(t.items) else 0
    return t.objects[row] if row < len(t.objects) else 0


def column_binding(R: Runtime, column: int) -> Optional[Binding]:
    if not column or not bindings(R):
        return None
    return next((b for n in ("value", "attributedString", "image", "objectValue", "selectedObject", "selectedValue",
                             "selectedTag", "selectedIndex")
                 for b in [bound(R, column, n)] if b is not None), None)


def cell_value(R: Runtime, table: int, column: int, row: int) -> Tuple[bool, int]:
    """(whether bindings say what is in this cell, the value)."""
    b = column_binding(R, column)
    if b is None:
        if bound(R, table, "content") is None:
            return False, 0
        return True, _row_object(R, table, row)
    o = _row_object(R, table, row)
    _head, key = _split_arranged(b.key_path)
    raw = R.send(o, "valueForKeyPath:", new_string(R, key)) if o and key else o
    value, _marker, placeholder = b.show(R, raw)
    return True, value or placeholder


def cell_state(R: Runtime, table: int, column: int, row: int, name: str, default: bool = True) -> bool:
    """A cell's "enabled" or "editable" binding."""
    ok = default
    for b in group(R, column, name) if column else ():
        path = b.key_path
        if R.is_kind(b.observed, "NSArrayController") and path.startswith("arrangedObjects."):
            o = _row_object(R, table, row)
            value = b.transformed(R, R.send(o, "valueForKeyPath:", new_string(R, path[16:])) if o else 0)
        else:
            value = b.resolve(R)[0]
        ok = ok and _true(R, value)
    return ok


def set_cell_value(R: Runtime, table: int, column: int, row: int, value: int) -> bool:
    """The user edited a cell of a bound column."""
    b = column_binding(R, column)
    if b is None:
        return False
    o = _row_object(R, table, row)
    _head, key = _split_arranged(b.key_path)
    if o and key:
        t = b.transformer(R)
        if t:
            value = R.send(t, "reverseTransformedValue:", value)
        R.send(o, "setValue:forKeyPath:", value, new_string(R, key))
        _write_compound(R, b)
    return True


def table_selection_changed(R: Runtime, table: int) -> None:
    from .appkit_table import table as state

    t = state(R, table)
    b = bound(R, table, "selectionIndexes")
    if b is not None:
        now = b.raw(R)
        if set(_indexes(R, now) if now and not marker_name(R, now) else ()) != t.selection:
            b.write(R, new_index_set(R, sorted(t.selection)))
    b = bound(R, table, "selectionIndexPaths")
    if b is not None:
        from .foundation_objects import new_index_path

        b.write(R, new_array(R, [new_index_path(R, *_node_path(R, t.items[r][0])) for r in sorted(t.selection)
                                 if r < len(t.items)]))


def table_order_changed(R: Runtime, table: int, order: int) -> None:
    b = bound(R, table, "sortDescriptors")
    if b is not None:
        b.write(R, order)


def column_order(R: Runtime, column: int) -> int:
    """The sort descriptor a bound column's header stands for (NSCreatesSortDescriptor, on by default)."""
    b = column_binding(R, column)
    if b is None or not b.flag(R, "NSCreatesSortDescriptor", True) or \
            not (b.observed and R.is_kind(b.observed, "NSController")):
        return 0
    _head, key = _split_arranged(b.key_path)
    return R.send(R.host("NSSortDescriptor").addr, "sortDescriptorWithKey:ascending:", new_string(R, key), 1) \
        if key else 0


# ======================================================================= making and breaking

def make(R: Runtime, target: int, name: str, observed: int, key_path: str, options: int,
         automatic: bool = False) -> None:
    if bound(R, target, name) is not None:
        drop(R, target, name)
    b = bindings(R)[(target, name)] = Binding(target, name, observed, key_path, options)
    b.automatic = automatic
    R.data_cells.setdefault("binding_names", {}).setdefault(target, []).append(name)
    if observed and key_path:
        b.watch = kvo.observe(R, observed, key_path, lambda: push(R, b))
    push(R, b)


def drop(R: Runtime, target: int, name: str) -> None:
    b = bindings(R).pop((target, name), None)
    if b is None:
        return
    R.data_cells["binding_names"][target].remove(name)
    if b.watch is not None:
        b.watch.stop()


@method("NSObject", "bind:toObject:withKeyPath:options:")
def _bind(R, obj, sel):
    name, observed, path, options = R.x(2), R.x(3), R.x(4), R.x(5)
    if not name:
        return
    make(R, obj, py_str(R, name), observed, py_str(R, path) if path else "", options)


@method("NSObject", "unbind:")
def _unbind(R, obj, sel):
    drop(R, obj, py_str(R, R.x(2)))


@method("NSObject", "infoForBinding:")
def _binding_info(R, obj, sel):
    b = bound(R, obj, py_str(R, R.x(2)))
    if b is None or b.automatic:
        return R.ret(0)
    R.ret(new_dictionary(R, [(new_string(R, "NSObservedObject"), b.observed),
                             (new_string(R, "NSObservedKeyPath"), new_string(R, b.key_path)),
                             (new_string(R, "NSOptions"), b.options or new_dictionary(R, []))]))


@method("NSObject", "exposedBindings")
def _exposed_bindings(R, obj, sel):
    names, c = [], R.class_of(obj)
    while c is not None:
        names += [n for (k, n) in _APPLY if k == c.name] + R.data_cells.get("exposed", {}).get(c.addr, [])
        c = c.superclass
    if R.is_kind(obj, "NSView"):
        names += ["hidden"] + (["enabled"] if R.is_kind(obj, "NSControl") else [])
    R.ret(new_array(R, [new_string(R, k) for k in dict.fromkeys(names)]))


@method("NSObject", "valueClassForBinding:", "optionDescriptionsForBinding:")
def _binding_class(R, obj, sel):
    R.ret(0)


@classmethod_("NSObject", "exposeBinding:")
def _expose(R, cls, sel):
    R.data_cells.setdefault("exposed", {}).setdefault(cls, []).append(py_str(R, R.x(2)))


# ======================================================================= the user changed something

def option(R: Runtime, options: int, name: str) -> int:
    return R.send(options, "objectForKey:", new_string(R, name)) if options else 0


def binding_value_changed(R: Runtime, target: int, name: str, value: int) -> None:
    """The user changed a bound object: write the value back to the observed one."""
    b = bound(R, target, name)
    if b is not None:
        b.write(R, value)


def control_changed(R: Runtime, v) -> None:
    """The user changed a control, or clicked it: write it back to what it is bound to."""
    if not bindings(R):
        return
    obj, cell = v.obj, R.state.get(("cell", v.obj), 0)
    for target in (obj, cell) if cell else (obj,):
        if bound(R, target, "value") is None:
            continue
        if v.kind in ("checkbox", "radio") or v.kind == "button":
            value = new_number(R, 1 if v.state == 1 else 0, "c") if v.kind != "button" or v.toggles else None
        elif v.kind in ("slider", "stepper"):
            value = new_number(R, v.value, "d")
        elif R.is_kind(obj, "NSColorWell"):
            value = R.send(obj, "color")
        elif R.is_kind(obj, "NSDatePicker"):
            value = R.send(obj, "dateValue")
        elif R.is_kind(obj, "NSImageView"):
            value = R.send(obj, "image")
        else:
            value = R.send(obj, "objectValue")
            if value and R.is_kind(value, "NSString") and not py_str(R, value):
                value = 0                                 # an emptied field is no value
        if value is not None:
            binding_value_changed(R, target, "value", value)
    if v.kind == "popup" or R.is_kind(obj, "NSSegmentedControl"):
        _choice_changed(R, obj, v)
    if R.is_kind(obj, "NSSearchField") or v.kind == "field":
        search_changed(R, obj, v.text)
    if group(R, obj, "target"):
        perform_bound(R, obj, "target", "argument")


def _choice_changed(R: Runtime, obj: int, v) -> None:
    if v.kind == "popup":
        item = R.send(obj, "selectedItem")
        for name, get in (("selectedIndex", lambda: new_number(R, R.send(obj, "indexOfSelectedItem"), "q")),
                          ("selectedTag", lambda: new_number(R, _signed(R.send(item, "tag")) if item else 0, "q")),
                          ("selectedValue", lambda: _chosen_value(R, obj, item)),
                          ("selectedObject", lambda: R.send(item, "representedObject") if item else 0)):
            if bound(R, obj, name) is not None:
                binding_value_changed(R, obj, name, get())
        return
    i = _signed(R.send(obj, "selectedSegment"))
    for name, get in (("selectedIndex", lambda: new_number(R, i, "q")),
                      ("selectedTag", lambda: new_number(R, _signed(R.send(obj, "tagForSegment:", i)), "q")),
                      ("selectedLabel", lambda: R.send(obj, "labelForSegment:", i))):
        if i >= 0 and bound(R, obj, name) is not None:
            binding_value_changed(R, obj, name, get())


def _signed(n: int) -> int:
    return n - (1 << 64) if n >> 63 else n


def _chosen_value(R: Runtime, obj: int, item: int) -> int:
    """The content value behind the chosen title (a number stays a number)."""
    if not item:
        return 0
    title, values = R.send(item, "title"), bound(R, obj, "contentValues") or bound(R, obj, "content")
    for o in _list(R, values.resolve(R)[0]) if values is not None else ():
        if _text(R, o) == _text(R, title):
            return o
    b = values
    if b is not None and b.flag(R, "NSInsertsNullPlaceholder") and not R.send(item, "representedObject"):
        return 0
    return title


def tab_changed(R: Runtime, obj: int) -> None:
    """The user (or the program) chose another tab."""
    item = R.send(obj, "selectedTabViewItem")
    if not item or not bindings(R):
        return
    for name, get in (("selectedIndex", lambda: new_number(R, R.send(obj, "indexOfTabViewItem:", item), "q")),
                      ("selectedIdentifier", lambda: R.send(item, "identifier")),
                      ("selectedLabel", lambda: R.send(item, "label"))):
        b = bound(R, obj, name)
        if b is not None:
            value, now = get(), b.resolve(R)[0]
            if not (value and now and _equal(R, value, now)):
                b.write(R, value)


def search_changed(R: Runtime, obj: int, text: str) -> None:
    """A search field's predicate binding: the filter of what it searches."""
    b = bound(R, obj, "predicate")
    if b is None or not b.observed:
        return
    pattern = b.option(R, "NSPredicateFormat")
    if not text or not pattern:
        b.write(R, 0)
        return
    template = R.send(R.host("NSPredicate").addr, "predicateWithFormat:argumentArray:", pattern, 0)
    values = new_dictionary(R, [(new_string(R, "value"), new_string(R, text))])
    b.write(R, R.send(template, "predicateWithSubstitutionVariables:", values) if template else 0)


def perform_bound(R: Runtime, obj: int, target: str, argument: str) -> bool:
    """"target" and "argument" bindings: send the selector they name to the object they lead to."""
    b = next(iter(group(R, obj, target)), None)
    if b is None:
        return False
    to = b.raw(R)
    name = b.option(R, "NSSelectorName")
    if not to or marker_name(R, to) or not name:
        return False
    arguments = [g.resolve(R)[0] for g in group(R, obj, argument)]
    sel = py_str(R, name)
    if R.responds(to, sel):
        R.send(to, sel, *(arguments + [obj])[:max(sel.count(":"), 0)])
    return True


def item_chosen(R: Runtime, item: int) -> bool:
    """A bound menu item was chosen: turn its value over, or perform its target binding."""
    done = False
    b = bound(R, item, "value")
    if b is not None:
        b.write(R, new_number(R, 0 if _true(R, b.resolve(R)[0]) else 1, "c"))
        done = True
    return perform_bound(R, item, "target", "argument") or done

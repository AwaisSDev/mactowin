"""NSComboBox (a field with a list of suggestions), NSColorWell and the colour panel, whose job Windows'
own colour dialog does."""

from __future__ import annotations

from typing import List, Optional

from . import appkit
from .appkit import gui, perform_action, view
from .appkit_extras import APPKIT_MODULES, bag_value, from_window
from .foundation import new_array, new_string, post_notification, py_str
from .foundation_collections import _equal, _items
from .nibarchive import ObjectRef
from .objc import Runtime, classmethod_, host_class, method

APPKIT_MODULES.add("appkit_combo")
NOT_FOUND = 0x7FFFFFFFFFFFFFFF
NONE = 0xFFFFFFFFFFFFFFFF
ARROW = 20.0                                              # the width of the button at the end

host_class("NSComboBox", "NSTextField")


class Combo:
    def __init__(self):
        self.items: List[int] = []
        self.source = 0
        self.uses_source = self.completes = False
        self.visible, self.item_height = 5, 16.0
        self.selected = -1


def combo(R: Runtime, obj: int) -> Combo:
    c = R.state.get(("combo", obj))
    if c is None:
        c = R.state[("combo", obj)] = Combo()
    return c


def count(R: Runtime, obj: int) -> int:
    c = combo(R, obj)
    if c.uses_source and c.source and R.responds(c.source, "numberOfItemsInComboBox:"):
        return R.send(c.source, "numberOfItemsInComboBox:", obj)
    return len(c.items)


def value_at(R: Runtime, obj: int, i: int) -> int:
    c = combo(R, obj)
    if c.uses_source and c.source:
        return R.send(c.source, "comboBox:objectValueForItemAtIndex:", obj, i) if \
            R.responds(c.source, "comboBox:objectValueForItemAtIndex:") else 0
    return c.items[i] if 0 <= i < len(c.items) else 0


def _text(R: Runtime, value: int) -> str:
    if not value:
        return ""
    return py_str(R, value if R.is_kind(value, "NSString") else R.send(value, "description"))


def _tell(R: Runtime, obj: int, name: str) -> None:
    from .foundation import new_notification

    delegate = R.send(obj, "delegate")
    sel = f"comboBox{name}:"
    if delegate and R.responds(delegate, sel):
        R.send(delegate, sel, new_notification(R, f"NSComboBox{name}Notification", obj))
    post_notification(R, f"NSComboBox{name}Notification", obj)


def show_list(R: Runtime, obj: int) -> None:
    """The arrow was clicked: the items come up as a menu under the field."""
    v = view(R, obj)
    menu = R.send(R.send(R.host("NSMenu").addr, "alloc"), "initWithTitle:", new_string(R, ""))
    target = R.state.setdefault(("combo-target", obj), R.alloc(R.host("NSComboChooser")))
    R.state[("combo-of", target)] = obj
    _tell(R, obj, "WillPopUp")
    for i in range(min(count(R, obj), 500)):
        item = R.send(menu, "addItemWithTitle:action:keyEquivalent:", new_string(R, _text(R, value_at(R, obj, i))),
                      R.sel("chooseItem:"), new_string(R, ""))
        R.send(item, "setTarget:", target)
        R.send(item, "setTag:", i)
    gui(R).show_context_menu(menu, v)
    _tell(R, obj, "WillDismiss")


host_class("NSComboChooser", "NSObject")


@method("NSComboChooser", "chooseItem:")
def _choose(R, obj, sel):
    from .appkit_fields import control_value_changed

    field, i = R.state[("combo-of", obj)], R.send(R.x(2), "tag")
    combo(R, field).selected = i
    R.send(field, "setObjectValue:", value_at(R, field, i))
    _tell(R, field, "SelectionDidChange")
    v = view(R, field)
    control_value_changed(R, v)
    if v.action:
        perform_action(R, v.action, v.target, field)


@method("NSComboBox", "initWithFrame:", "initWithCoder:")
def _init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    args = (coder,) if coder else ()
    obj = R.send(obj, sel, *args, cls=R.host("NSTextField"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
    view(R, obj).trailing = ARROW
    if coder:
        a, load = R.state[coder].arch, R.state[coder].loader
        ref = a.get("NSCell")
        cell = load.a.obj(ref) if isinstance(ref, ObjectRef) else None
        if cell is not None:
            c = combo(R, obj)
            c.items = [i for i in load.items(cell.get("NSPopUpListData")) if i]
            c.uses_source, c.completes = bool(cell.get("NSUsesDataSource")), bool(cell.get("NSCompletes"))
            c.visible = int(cell.get("NSVisibleItemCount") or 5)
            if isinstance(cell.get("NSDataSource"), ObjectRef):
                c.source = load.value(cell.get("NSDataSource"))
    R.ret(obj)


@method("NSComboBox", "mouseDown:")
def _mouse(R, obj, sel):
    from .appkit_events import _info

    v, event = view(R, obj), R.x(2)
    x, _y = from_window(R, obj, *_info(R, event)["location"])
    if v.enabled and x >= v.frame[2] - ARROW:
        return show_list(R, obj)
    R.send(obj, "mouseDown:", event, cls=R.host("NSTextField"))


@method("NSComboBox", "addItemWithObjectValue:", "addItemsWithObjectValues:", "insertItemWithObjectValue:atIndex:",
        "removeItemWithObjectValue:", "removeItemAtIndex:", "removeAllItems")
def _change(R, obj, sel):
    c, x = combo(R, obj), R.x(2)
    if sel == "addItemWithObjectValue:":
        c.items.append(x)
    elif sel == "addItemsWithObjectValues:":
        c.items += _items(R, x)
    elif sel.startswith("insert"):
        c.items.insert(min(R.x(3), len(c.items)), x)
    elif sel == "removeAllItems":
        c.items, c.selected = [], -1
    else:
        i = x if sel == "removeItemAtIndex:" else _index(R, c, x)
        if 0 <= i < len(c.items):
            del c.items[i]


def _index(R: Runtime, c: Combo, value: int) -> int:
    return next((i for i, o in enumerate(c.items) if o == value or _equal(R, o, value)), -1)


@method("NSComboBox", "numberOfItems", "numberOfVisibleItems", "usesDataSource", "completes", "dataSource",
        "hasVerticalScroller", "isButtonBordered")
def _get(R, obj, sel):
    c = combo(R, obj)
    R.ret(int({"numberOfItems": count(R, obj), "numberOfVisibleItems": c.visible, "usesDataSource": c.uses_source,
               "completes": c.completes, "dataSource": c.source}.get(sel, 1)))


@method("NSComboBox", "setUsesDataSource:", "setCompletes:", "setDataSource:", "setNumberOfVisibleItems:")
def _set(R, obj, sel):
    c, x = combo(R, obj), R.x(2)
    if sel in ("setUsesDataSource:", "setCompletes:"):
        setattr(c, "completes" if sel == "setCompletes:" else "uses_source", bool(x & 0xFF))
    else:
        setattr(c, "source" if sel == "setDataSource:" else "visible", x)


@method("NSComboBox", "objectValues")
def _values(R, obj, sel):
    R.ret(new_array(R, list(combo(R, obj).items)))


@method("NSComboBox", "itemObjectValueAtIndex:", "indexOfItemWithObjectValue:")
def _lookup(R, obj, sel):
    c = combo(R, obj)
    if sel.startswith("item"):
        return R.ret(value_at(R, obj, R.x(2)))
    i = _index(R, c, R.x(2))
    R.ret(i if i >= 0 else NOT_FOUND)


@method("NSComboBox", "indexOfSelectedItem", "objectValueOfSelectedItem")
def _selected(R, obj, sel):
    i = combo(R, obj).selected
    R.ret(i & NONE if sel == "indexOfSelectedItem" else value_at(R, obj, i) if i >= 0 else 0)


@method("NSComboBox", "selectItemAtIndex:", "selectItemWithObjectValue:", "deselectItemAtIndex:")
def _select(R, obj, sel):
    c, x = combo(R, obj), R.x(2)
    before = c.selected
    c.selected = -1 if sel == "deselectItemAtIndex:" else x if sel == "selectItemAtIndex:" else _index(R, c, x) if x else -1
    if c.selected >= count(R, obj):
        c.selected = -1
    if c.selected != before:
        _tell(R, obj, "SelectionDidChange")


@method("NSComboBox", "reloadData", "noteNumberOfItemsChanged", "scrollItemAtIndexToTop:", "scrollItemAtIndexToVisible:")
def _reload(R, obj, sel):
    pass


# ======================================================================= NSColorWell

def well_color(R: Runtime, obj: int) -> int:
    return bag_value(R, obj, "color") or appkit._color(R, (0.0, 0.0, 0.0, 1.0))


@method("NSColorWell", "initWithFrame:", "initWithCoder:")
def _well_init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    args = (coder,) if coder else ()
    obj = R.send(obj, sel, *args, cls=R.host("NSControl"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
    view(R, obj).kind = "colorwell"
    if coder:
        a, load = R.state[coder].arch, R.state[coder].loader
        if isinstance(a.get("NSColor"), ObjectRef):
            R.state.setdefault(("props", obj), {})["color"] = (load.value(a.get("NSColor")), 0.0)
    R.ret(obj)


@method("NSColorWell", "color")
def _well_get(R, obj, sel):
    R.ret(well_color(R, obj))


@method("NSColorWell", "setColor:")
def _well_set(R, obj, sel):
    R.state.setdefault(("props", obj), {})["color"] = (R.x(2), 0.0)
    appkit._changed(R, view(R, obj))


@method("NSColorWell", "takeColorFrom:")
def _well_take(R, obj, sel):
    R.send(obj, "setColor:", R.send(R.x(2), "color"))


@method("NSColorWell", "isActive", "isBordered")
def _well_flags(R, obj, sel):
    R.ret(int(sel == "isBordered"))


@method("NSColorWell", "deactivate")
def _well_deactivate(R, obj, sel):
    pass


def pick(R: Runtime, now: int) -> Optional[int]:
    """Let the user choose a colour; None when they cancel."""
    rgba = R.state.get(now)
    rgba = rgba if isinstance(rgba, tuple) and len(rgba) == 4 else (0.0, 0.0, 0.0, 1.0)
    chosen = gui(R).choose_color(rgba)
    return appkit._color(R, (*chosen, rgba[3])) if chosen else None


@method("NSColorWell", "mouseDown:", "performClick:", "activate:")
def _well_click(R, obj, sel):
    from .appkit_fields import control_value_changed

    v = view(R, obj)
    if not v.enabled:
        return
    new = pick(R, well_color(R, obj))
    if new:
        R.send(obj, "setColor:", new)
        control_value_changed(R, v)
        if v.action:
            perform_action(R, v.action, v.target, obj)


def _draw_well(R: Runtime, v, p) -> None:
    w, h = v.frame[2:]
    rgba = R.state.get(well_color(R, v.obj))
    rgba = rgba if isinstance(rgba, tuple) and len(rgba) == 4 else (0.0, 0.0, 0.0, 1.0)
    p.round_rect((0.5, 0.5, w - 1, h - 1), 4, 4, (1.0, 1.0, 1.0, 1.0), True, 1)
    if rgba[3] < 1:                                       # black under one half, white under the other
        p.polygon([(3.0, 3.0), (w - 3, 3.0), (3.0, h - 3)], (0.0, 0.0, 0.0, 1.0))
    p.fill_rect((3.0, 3.0, max(0.0, w - 6), max(0.0, h - 6)), rgba)
    p.round_rect((0.5, 0.5, w - 1, h - 1), 4, 4, (0.72, 0.72, 0.72, 1.0), False, 1)


appkit.HOST_DRAW["colorwell"] = _draw_well


@method("NSColorPanel", "orderFront:", "makeKeyAndOrderFront:")
def _panel_shows(R, obj, sel):
    """The panel comes up as a dialog; what is chosen goes to its target, or to the responders as -changeColor:."""
    new = pick(R, R.send(obj, "color"))
    if not new:
        return
    R.state.setdefault(("props", obj), {})["color"] = (new, 0.0)
    action = bag_value(R, obj, "action")
    perform_action(R, R.sel_name(action) if action else "changeColor:", bag_value(R, obj, "target"), obj)
    post_notification(R, "NSColorPanelColorDidChangeNotification", obj)


@method("NSApplication", "orderFrontColorPanel:")
def _app_color_panel(R, obj, sel):
    R.send(R.send(R.host("NSColorPanel").addr, "sharedColorPanel"), "orderFront:", obj)


@classmethod_("NSColor", "readableTypesForPasteboard:", "writableTypesForPasteboard:")
def _color_types(R, cls, sel):
    R.ret(new_array(R, [new_string(R, "com.apple.cocoa.pasteboard.color")]))

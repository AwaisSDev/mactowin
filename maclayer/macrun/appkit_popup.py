"""NSPopUpButton and NSPopUpButtonCell: a button that shows one of its menu's items (a pop-up), or a title
over a menu of commands (a pull-down, whose first item is that title)."""

from __future__ import annotations



from . import appkit
from .appkit import _item, _menu, _popup_items, gui, perform_action, view
from .appkit_extras import APPKIT_MODULES, bag_value
from .foundation import new_array, new_string, py_str
from .foundation_collections import _equal, _items
from .objc import _HOST_METHODS, Runtime, method

APPKIT_MODULES.add("appkit_popup")
NONE = 0xFFFFFFFFFFFFFFFF


def pulls_down(R: Runtime, obj: int) -> bool:
    return bool(bag_value(R, obj, "pullsDown") & 0xFF)


def show_title(R: Runtime, v) -> None:
    items = _popup_items(R, v)
    shown = 0 if pulls_down(R, v.obj) else v.selected
    own = bag_value(R, v.obj, "popupTitle")
    v.text = py_str(R, own) if own else _item(R, items[shown]).title if 0 <= shown < len(items) else ""
    R.state[("image", v.obj)] = _item(R, items[shown]).image if 0 <= shown < len(items) else 0
    if v.window:
        appkit._changed(R, v)


def select(R: Runtime, v, index: int, send_action: bool = False) -> None:
    """Choose an item; the user's choice (send_action) sends the item's action, or else the button's."""
    items = _popup_items(R, v)
    index = index if 0 <= index < len(items) and not _item(R, items[index]).separator else -1
    if send_action and index < 0:
        return
    if bag_value(R, v.obj, "altersStateOfSelectedItem", 1) & 0xFF and not pulls_down(R, v.obj):
        for i, item in enumerate(items):
            it = _item(R, item)
            if it.state == 1 and i != index:
                it.state = 0
        if index >= 0:
            _item(R, items[index]).state = 1
    v.selected = index
    show_title(R, v)
    if send_action:
        from .appkit_fields import control_value_changed
        from .foundation import post_notification

        control_value_changed(R, v)
        it = _item(R, items[index])
        post_notification(R, "NSMenuDidSendActionNotification", v.menu)
        if it.action:
            perform_action(R, it.action, it.target, items[index])
        elif v.action:
            perform_action(R, v.action, v.target, v.obj)


def button_menu(R: Runtime, v) -> int:
    if not v.menu:
        v.menu = R.send(R.send(R.host("NSMenu").addr, "alloc"), "initWithTitle:", new_string(R, ""))
    R.state[("popup-of-menu", v.menu)] = v.obj
    return v.menu


def menu_to_show(R: Runtime, v) -> int:
    """What a click brings up: the menu, without the title of a pull-down."""
    menu = button_menu(R, v)
    if not pulls_down(R, v.obj) or not _menu(R, menu).items:
        return menu
    shown = R.state.get(("pulled-menu", v.obj)) or R.send(R.send(R.host("NSMenu").addr, "alloc"), "initWithTitle:",
                                                          new_string(R, ""))
    R.state[("pulled-menu", v.obj)] = shown
    _menu(R, shown).items = _menu(R, menu).items[1:]
    for item in _menu(R, menu).items:
        _item(R, item).menu = menu
    _menu(R, shown).autoenables = _menu(R, menu).autoenables
    return shown


def press(R: Runtime, v) -> None:
    """The button was clicked: its menu's delegate may fill it in, then it comes up."""
    from .appkit_events import menu_opens
    from .foundation import post_notification

    post_notification(R, "NSPopUpButtonWillPopUpNotification", v.obj)
    menu_opens(R, button_menu(R, v))
    gui(R).show_context_menu(menu_to_show(R, v), v)


# ======================================================================= the button

@method("NSPopUpButton", "initWithFrame:pullsDown:")
def _init(R, obj, sel):
    down = R.x(2) & 0xFF
    obj = R.send(obj, "initWithFrame:", cls=R.host("NSPopUpButton"), fargs=tuple(R.d(i) for i in range(4))) or obj
    v = view(R, obj)
    v.kind = "popup"
    R.state.setdefault(("props", obj), {})["pullsDown"] = (down, 0.0)
    button_menu(R, v)
    R.ret(obj)


@method("NSPopUpButton", "initWithFrame:")
def _init_frame(R, obj, sel):
    R.ret(R.send(obj, sel, cls=R.host("NSButton"), fargs=tuple(R.d(i) for i in range(4))) or obj)
    view(R, obj).kind = "popup"
    button_menu(R, view(R, obj))


@method("NSPopUpButton", "initWithCoder:")
def _init_coder(R, obj, sel):
    obj = R.send(obj, sel, R.x(2), cls=R.host("NSButton")) or obj
    v, bag = view(R, obj), R.state.setdefault(("props", obj), {})
    cell = R.state.get(("props", R.state.get(("cell", obj))), {})
    for name in ("pullsDown", "altersStateOfSelectedItem"):
        if name in cell:
            bag[name] = cell[name]
    v.kind = "popup"
    if v.menu:
        R.state[("popup-of-menu", v.menu)] = obj
    show_title(R, v)
    R.ret(obj)


def _new_item(R: Runtime, title: str) -> int:
    return R.send(R.send(R.host("NSMenuItem").addr, "alloc"), "initWithTitle:action:keyEquivalent:",
                  new_string(R, title), 0, new_string(R, ""))


@method("NSPopUpButton", "addItemWithTitle:", "addItemsWithTitles:", "insertItemWithTitle:atIndex:")
def _add(R, obj, sel):
    v = view(R, obj)
    menu, at = button_menu(R, v), R.x(3)
    titles = [py_str(R, t) for t in _items(R, R.x(2))] if sel == "addItemsWithTitles:" else [py_str(R, R.x(2))]
    for title in titles:
        items = _menu(R, menu).items
        old = next((i for i in items if _item(R, i).title == title and not _item(R, i).separator), 0)
        if old:                                           # a title is there once: the older one goes
            items.remove(old)
        item = _new_item(R, title)
        items.insert(min(at, len(items)) if sel.startswith("insert") else len(items), item)
        _item(R, item).menu = menu
    select(R, v, v.selected if v.selected >= 0 else 0)


@method("NSPopUpButton", "removeAllItems", "removeItemAtIndex:", "removeItemWithTitle:")
def _remove(R, obj, sel):
    v = view(R, obj)
    items = _menu(R, button_menu(R, v)).items
    chosen = items[v.selected] if 0 <= v.selected < len(items) else 0
    if sel == "removeAllItems":
        items.clear()
    else:
        i = R.x(2) if sel == "removeItemAtIndex:" else _by(R, v, lambda it, _o: it.title == py_str(R, R.x(2)))
        if 0 <= i < len(items):
            del items[i]
    select(R, v, items.index(chosen) if chosen in items else 0 if items else -1)


def _by(R: Runtime, v, test) -> int:
    return next((i for i, o in enumerate(_popup_items(R, v)) if test(_item(R, o), o)), -1)


def _find(R: Runtime, v, sel: str) -> int:
    """The index an -indexOfItem...: or -selectItem...: means."""
    x = R.x(2)
    if "Title:" in sel:
        title = py_str(R, x) if x else ""
        return _by(R, v, lambda it, _o: it.title == title)
    if "Tag:" in sel:
        tag = x - (1 << 64) if x >> 63 else x
        return _by(R, v, lambda it, _o: it.tag == tag or it.tag == x)
    if "RepresentedObject:" in sel:
        return _by(R, v, lambda _it, o: _equal(R, R.send(o, "representedObject"), x) if x and R.send(
            o, "representedObject") else not x and not R.send(o, "representedObject"))
    if "Target:" in sel:
        action = R.sel_name(R.x(3)) if R.x(3) else None
        return _by(R, v, lambda it, _o: it.target == x and (action is None or it.action == action))
    if "AtIndex:" in sel:
        return x if x >> 63 == 0 else -1
    return _by(R, v, lambda _it, o: o == x)


@method("NSPopUpButton", "selectItemAtIndex:", "selectItemWithTitle:", "selectItemWithTag:", "selectItem:")
def _select(R, obj, sel):
    v = view(R, obj)
    i = _find(R, v, sel)
    if i < 0 and sel == "selectItemWithTag:":
        return R.ret(0)
    select(R, v, i)
    R.ret(1)


@method("NSPopUpButton", "indexOfItem:", "indexOfItemWithTitle:", "indexOfItemWithTag:",
        "indexOfItemWithRepresentedObject:", "indexOfItemWithTarget:andAction:")
def _index_of(R, obj, sel):
    R.ret(_find(R, view(R, obj), sel) & NONE)


@method("NSPopUpButton", "itemAtIndex:", "itemWithTitle:")
def _item_at(R, obj, sel):
    items, i = _popup_items(R, view(R, obj)), _find(R, view(R, obj), sel)
    R.ret(items[i] if 0 <= i < len(items) else 0)


@method("NSPopUpButton", "itemTitleAtIndex:")
def _title_at(R, obj, sel):
    titles = appkit.popup_titles(R, view(R, obj))
    R.ret(new_string(R, titles[R.x(2)] if R.x(2) < len(titles) else ""))


@method("NSPopUpButton", "indexOfSelectedItem", "selectedItem", "titleOfSelectedItem", "selectedTag", "lastItem",
        "numberOfItems")
def _selected(R, obj, sel):
    v = view(R, obj)
    items = _popup_items(R, v)
    i = v.selected if 0 <= v.selected < len(items) else -1
    if sel == "numberOfItems":
        return R.ret(len(items))
    if sel == "indexOfSelectedItem":
        return R.ret(i & NONE)
    if sel == "lastItem":
        return R.ret(items[-1] if items else 0)
    if i < 0:
        return R.ret(NONE if sel == "selectedTag" else 0)
    R.ret({"selectedItem": lambda: items[i], "titleOfSelectedItem": lambda: new_string(R, _item(R, items[i]).title),
           "selectedTag": lambda: _item(R, items[i]).tag & NONE}[sel]())


@method("NSPopUpButton", "itemArray", "itemTitles")
def _lists(R, obj, sel):
    v = view(R, obj)
    R.ret(new_array(R, _popup_items(R, v) if sel == "itemArray" else
                    [new_string(R, t) for t in appkit.popup_titles(R, v)]))


@method("NSPopUpButton", "menu")
def _get_menu(R, obj, sel):
    R.ret(button_menu(R, view(R, obj)))


@method("NSPopUpButton", "setMenu:")
def _set_menu(R, obj, sel):
    v = view(R, obj)
    v.menu = R.x(2)
    button_menu(R, v)
    on = _by(R, v, lambda it, _o: it.state == 1)
    select(R, v, on if on >= 0 else 0 if _popup_items(R, v) else -1)


@method("NSPopUpButton", "pullsDown", "autoenablesItems", "preferredEdge", "altersStateOfSelectedItem",
        "usesItemFromMenu")
def _get_flags(R, obj, sel):
    R.ret(bag_value(R, obj, sel, 1 if sel in ("autoenablesItems", "altersStateOfSelectedItem", "usesItemFromMenu") else 1
                    if sel == "preferredEdge" else 0))


@method("NSPopUpButton", "setPullsDown:")
def _set_pulls(R, obj, sel):
    R.state.setdefault(("props", obj), {})["pullsDown"] = (R.x(2) & 0xFF, 0.0)
    show_title(R, view(R, obj))


@method("NSPopUpButton", "setAutoenablesItems:")
def _set_autoenables(R, obj, sel):
    on = R.x(2) & 0xFF
    R.state.setdefault(("props", obj), {})["autoenablesItems"] = (on, 0.0)
    _menu(R, button_menu(R, view(R, obj))).autoenables = bool(on)


@method("NSPopUpButton", "setTitle:")
def _set_title(R, obj, sel):
    """A pull-down's title; a pop-up button selects the item of that title, making one if there is none."""
    v, title = view(R, obj), py_str(R, R.x(2)) if R.x(2) else ""
    items = _popup_items(R, v)
    if pulls_down(R, obj):
        if items:
            _item(R, items[0]).title = title
        else:
            _menu(R, button_menu(R, v)).items.append(_new_item(R, title))
        return show_title(R, v)
    i = _by(R, v, lambda it, _o: it.title == title)
    if i < 0:
        _menu(R, button_menu(R, v)).items.append(_new_item(R, title))
        i = len(items)
    select(R, v, i)


@method("NSPopUpButton", "synchronizeTitleAndSelectedItem")
def _synchronize(R, obj, sel):
    v = view(R, obj)
    if v.selected >= len(_popup_items(R, v)):
        v.selected = 0 if _popup_items(R, v) else -1
    show_title(R, v)


@method("NSPopUpButton", "performClick:")
def _click(R, obj, sel):
    if view(R, obj).enabled:
        press(R, view(R, obj))


# ======================================================================= the cell, with or without a button

def _cell_menu(R: Runtime, cell: int) -> int:
    held = R.state.get(cell)
    menu = bag_value(R, cell, "menu") or (held.get("menu") if isinstance(held, dict) else 0)
    if not menu:
        menu = R.send(R.send(R.host("NSMenu").addr, "alloc"), "initWithTitle:", new_string(R, ""))
        R.state.setdefault(("props", cell), {})["menu"] = (menu, 0.0)
    return menu


def _control(R: Runtime, cell: int) -> int:
    control = R.state.get(("cell-control", cell), 0)
    return control if control and R.is_kind(control, "NSPopUpButton") else 0


@method("NSPopUpButtonCell", "initTextCell:pullsDown:")
def _pop_init(R, obj, sel):
    title, down = R.x(2), R.x(3) & 0xFF
    R.state.setdefault(obj, {"text": ""})
    R.state.setdefault(("props", obj), {})["pullsDown"] = (down, 0.0)
    if title and py_str(R, title):
        R.send(_cell_menu(R, obj), "addItemWithTitle:action:keyEquivalent:", title, 0, new_string(R, ""))
    R.ret(obj)


_FORWARDED = ("addItemWithTitle:", "addItemsWithTitles:", "insertItemWithTitle:atIndex:", "removeItemWithTitle:",
              "removeItemAtIndex:", "removeAllItems", "itemArray", "numberOfItems", "indexOfItem:", "indexOfItemWithTitle:",
              "indexOfItemWithTag:", "indexOfItemWithRepresentedObject:", "itemAtIndex:", "itemWithTitle:", "lastItem",
              "selectItem:", "selectItemAtIndex:", "selectItemWithTitle:", "selectItemWithTag:", "selectedItem",
              "indexOfSelectedItem", "itemTitleAtIndex:", "itemTitles", "titleOfSelectedItem", "setTitle:")


@method("NSPopUpButtonCell", *_FORWARDED)
def _pop_forward(R, obj, sel):
    """A cell of a button acts on the button; one on its own keeps a button of its own, never shown."""
    control = _control(R, obj)
    if not control:
        control = R.state.get(("stand-in", obj))
        if not control:
            control = R.state[("stand-in", obj)] = R.send(R.send(R.host("NSPopUpButton").addr, "alloc"),
                                                          "initWithFrame:pullsDown:", bag_value(R, obj, "pullsDown"),
                                                          fargs=(0.0, 0.0, 100.0, 26.0))
            R.send(control, "setMenu:", _cell_menu(R, obj))
    R.ret(R.send(control, sel, *(R.x(2 + i) for i in range(sel.count(":")))))


@method("NSPopUpButtonCell", "menu")
def _pop_menu(R, obj, sel):
    control = _control(R, obj)
    R.ret(R.send(control, "menu") if control else _cell_menu(R, obj))


@method("NSPopUpButtonCell", "setMenu:")
def _pop_set_menu(R, obj, sel):
    menu, control = R.x(2), _control(R, obj)
    R.state.setdefault(("props", obj), {})["menu"] = (menu, 0.0)
    if control or R.state.get(("stand-in", obj)):
        R.send(control or R.state[("stand-in", obj)], "setMenu:", menu)


@method("NSPopUpButtonCell", "pullsDown", "usesItemFromMenu", "arrowPosition", "preferredEdge", "autoenablesItems",
        "altersStateOfSelectedItem")
def _pop_flags(R, obj, sel):
    R.ret(bag_value(R, obj, sel, {"usesItemFromMenu": 1, "arrowPosition": 2, "autoenablesItems": 1,
                                  "altersStateOfSelectedItem": 1}.get(sel, 0)))


@method("NSPopUpButtonCell", "performClickWithFrame:inView:", "attachPopUpWithFrame:inView:")
def _pop_click(R, obj, sel):
    where = R.x(2)
    gui(R).show_context_menu(_cell_menu(R, obj), view(R, where) if where else None)


@method("NSPopUpButtonCell", "dismissPopUp", "synchronizeTitleAndSelectedItem")
def _pop_nothing(R, obj, sel):
    pass


# ======================================================================= menus that belong to a button

def menu_changed(R: Runtime, menu: int, chosen: int = 0) -> None:
    """Items came or went in a menu: the button it belongs to shows one that is there."""
    button = R.state.get(("popup-of-menu", menu))
    v = view(R, button) if button else None
    if v is None or v.menu != menu:
        return
    items = _menu(R, menu).items
    if chosen in items:
        i = items.index(chosen)
    else:
        i = next((n for n, o in enumerate(items) if not _item(R, o).separator), -1)
    if i != v.selected or not v.text:
        select(R, v, i)


def _watch(sel: str) -> None:
    table = _HOST_METHODS[("NSMenu", False)]
    inner = table[sel]

    def changing(R, obj, s):
        button = R.state.get(("popup-of-menu", obj))
        if not button:
            return inner(R, obj, s)
        items, n = _menu(R, obj).items, view(R, button).selected
        chosen = items[n] if 0 <= n < len(items) else 0
        inner(R, obj, s)
        answer = R.x(0)
        menu_changed(R, obj, chosen)
        R.ret(answer)
    table[sel] = changing


for _sel in ("addItem:", "addItemWithTitle:action:keyEquivalent:", "insertItem:atIndex:",
             "insertItemWithTitle:action:keyEquivalent:atIndex:", "removeItem:", "removeItemAtIndex:", "removeAllItems",
             "setItemArray:"):
    if _sel in _HOST_METHODS[("NSMenu", False)]:
        _watch(_sel)

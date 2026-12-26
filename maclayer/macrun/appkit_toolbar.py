"""NSToolbar: a strip of items between a window's title bar and its content, and the accessory views
that go under it (NSTitlebarAccessoryViewController at the bottom).

The items come from the toolbar's delegate or a nib. An item with a view shows it; one with an image or a
title gets a button; spaces stretch. The strip is a root view of its own (WindowState.bar_view, of
the height WindowState.bar), so the content keeps its size and coordinates.
"""

from __future__ import annotations

from typing import List, Optional

from . import appkit
from .appkit import gui, view, window
from .appkit_extras import APPKIT_MODULES, bag_value
from .autolayout import fitting_size, layout_alone
from .foundation import new_array, new_string, post_notification, py_str
from .foundation_collections import _items, new_dictionary
from .nibarchive import ObjectRef
from .objc import Runtime, classmethod_, data_provider, host_class, method

APPKIT_MODULES.add("appkit_toolbar")
HEIGHT, HEIGHT_WITH_LABELS = 38.0, 54.0
SPACE, FLEXIBLE, SEPARATOR = "NSToolbarSpaceItem", "NSToolbarFlexibleSpaceItem", "NSToolbarSeparatorItem"
SPACES = {SPACE, FLEXIBLE, SEPARATOR, "NSToolbarSidebarTrackingSeparatorItemIdentifier"}

for _name, _super in (("NSToolbar", "NSObject"), ("NSToolbarItem", "NSObject"), ("NSToolbarItemGroup", "NSToolbarItem"),
                      ("NSSearchToolbarItem", "NSToolbarItem"), ("NSTrackingSeparatorToolbarItem", "NSToolbarItem"),
                      ("NSMenuToolbarItem", "NSToolbarItem"), ("NSSharingServicePickerToolbarItem", "NSToolbarItem"),
                      ("NSToolbarFlexibleSpaceItem", "NSToolbarItem"), ("NSToolbarSpaceItem", "NSToolbarItem"),
                      ("NSToolbarSeparatorItem", "NSToolbarItem"),
                      ("NSToolbarView", "NSView"), ("NSToolbarButtons", "NSObject")):
    host_class(_name, _super)

for _symbol, _value in (("_NSToolbarSidebarTrackingSeparatorItemIdentifier",
                         "NSToolbarSidebarTrackingSeparatorItemIdentifier"),
                        ("_NSToolbarToggleSidebarItemIdentifier", "NSToolbarToggleSidebarItem"),
                        *((f"_NSToolbar{n}ItemIdentifier", f"NSToolbar{n}Item") for n in (
                            "Space", "FlexibleSpace", "Separator", "ShowColors", "ShowFonts", "CustomizeToolbar", "Print")),
                        ("_NSToolbarCloudSharingItemIdentifier", "NSToolbarCloudSharingItem"),
                        ("_NSToolbarToggleInspectorItemIdentifier", "NSToolbarToggleInspectorItem"),
                        ("_NSToolbarInspectorTrackingSeparatorItemIdentifier", "NSToolbarInspectorTrackingSeparatorItem")):
    def _constant(R, _v=_value):
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, new_string(R, _v))
        return cell
    data_provider(_symbol)(_constant)


class Toolbar:
    def __init__(self, ident: str = ""):
        self.ident = ident
        self.delegate = 0
        self.items: List[int] = []
        self.visible = True
        self.loaded = False
        self.display = 0                                  # 0 as the system likes, 1 icons and labels, 2 icons, 3 labels
        self.selected = ""
        self.window = 0
        self.known: dict = {}                             # items a nib gives by identifier
        self.defaults: List[int] = []                     # and those it starts with
        self.shown: List[int] = []                        # the items there was room for
        self.checked = -1.0


class Item:
    def __init__(self, ident: str = ""):
        self.ident = ident
        self.label = self.palette_label = self.title = self.tool_tip = 0
        self.image = self.view = self.target = self.menu_form = 0
        self.action = 0
        self.enabled, self.autovalidates, self.bordered = True, True, False
        self.tag = self.priority = 0
        self.least = self.most = None                     # sizes set by -setMinSize: and -setMaxSize:
        self.subitems: List[int] = []
        self.button = 0                                   # what shows it when it has no view
        self.toolbar = 0
        self.preferred = 0.0


def toolbar(R: Runtime, obj: int) -> Toolbar:
    st = R.state.get(("toolbar", obj))
    if st is None:
        st = R.state[("toolbar", obj)] = Toolbar()
    return st


def toolbar_item(R: Runtime, obj: int) -> Item:
    st = R.state.get(("toolbar-item", obj))
    if st is None:
        st = R.state[("toolbar-item", obj)] = Item()
    return st


# ======================================================================= the items

def _make(R: Runtime, obj: int, ident: str, inserting: bool = True) -> int:
    t = toolbar(R, obj)
    item = t.known.get(ident, 0)
    ask = "toolbar:itemForItemIdentifier:willBeInsertedIntoToolbar:"
    if not item and ident not in SPACES and t.delegate and R.responds(t.delegate, ask):
        item = R.send(t.delegate, ask, obj, new_string(R, ident), int(inserting))
    if not item and (ident in SPACES or ident.startswith("NSToolbar")):
        item = R.send(R.send(R.host("NSToolbarItem").addr, "alloc"), "initWithItemIdentifier:", new_string(R, ident))
        if ident == "NSToolbarToggleSidebarItem":
            R.send(item, "setImage:", R.send(R.host("NSImage").addr, "imageWithSystemSymbolName:accessibilityDescription:",
                                             new_string(R, "sidebar.left"), 0))
            R.send(item, "setAction:", R.sel("toggleSidebar:"))
    return item


def _insert(R: Runtime, obj: int, item: int, index: int) -> None:
    t = toolbar(R, obj)
    note = new_dictionary(R, [(new_string(R, "item"), item)])
    if t.delegate and R.responds(t.delegate, "toolbarWillAddItem:"):
        from .foundation import new_notification

        R.send(t.delegate, "toolbarWillAddItem:", new_notification(R, "NSToolbarWillAddItemNotification", obj, note))
    post_notification(R, "NSToolbarWillAddItemNotification", obj, note)
    toolbar_item(R, item).toolbar = obj
    t.items.insert(max(0, min(index, len(t.items))), item)


def load_items(R: Runtime, obj: int) -> None:
    """Fill a toolbar with its default items, once, as it is first needed."""
    t = toolbar(R, obj)
    if t.loaded or not (t.delegate or t.defaults):
        return
    t.loaded = True
    if t.delegate and R.responds(t.delegate, "toolbarDefaultItemIdentifiers:"):
        for ident in _items(R, R.send(t.delegate, "toolbarDefaultItemIdentifiers:", obj)):
            item = _make(R, obj, py_str(R, ident))
            if item:
                _insert(R, obj, item, len(t.items))
    else:
        for item in t.defaults:
            _insert(R, obj, item, len(t.items))


def changed(R: Runtime, obj: int) -> None:
    """Items came, went or changed size: lay the window's strip out again."""
    win = toolbar(R, obj).window
    if win:
        layout_bar(R, window(R, win))
        w = window(R, win)
        if w.bar_view:
            appkit._changed(R, view(R, w.bar_view))


# ======================================================================= laying the strip out

def _size(R: Runtime, item: Item) -> tuple:
    """(natural width, height, how wide at most) of what shows an item."""
    if item.view:
        v = view(R, item.view)
        w, h = v.frame[2:]
        if item.least:
            w, h = max(item.least[0], 0.0), item.least[1] or h
        elif not v.translates or w < 1 or h < 1:
            fw, fh = fitting_size(R, item.view)
            w, h = fw or w, fh or h
        most = item.most[0] if item.most else w
        return max(w, item.preferred), min(h, 32.0) or 24.0, max(w, most)
    return max(28.0, gui(R).text_width(_words(R, item.title), (13.0, False)) + 16.0 if item.title and not item.image
               else 36.0), 28.0, 0.0


def _words(R: Runtime, obj: int) -> str:
    return py_str(R, obj) if obj else ""


def _shower(R: Runtime, obj: int) -> int:
    """The view that shows an item: its own, or a button that sends its action."""
    item = toolbar_item(R, obj)
    if item.view:
        return item.view
    if not item.button:
        item.button = R.send(R.send(R.host("NSButton").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 36.0, 28.0))
        target = R.alloc(R.host("NSToolbarButtons"))
        R.state[("toolbar-item-of", target)] = obj
        R.send(item.button, "setTarget:", target)
        R.send(item.button, "setAction:", R.sel("press:"))
        R.send(item.button, "setBordered:", 0)
    R.send(item.button, "setTitle:", item.title if item.title and not item.image else new_string(R, ""))
    R.send(item.button, "setImage:", item.image)
    R.send(item.button, "setImagePosition:", 1 if item.image else 0)
    R.send(item.button, "setEnabled:", int(item.enabled))
    return item.button


def with_labels(t: Toolbar, style: int) -> bool:
    return t.display in (1, 3) or t.display == 0 and style in (1, 2)       # expanded and preference windows


def _accessories(R: Runtime, win: int) -> List[int]:
    """The views of the title bar's accessories that lie under it, in a row of their own."""
    out = []
    for vc in R.state.get(("titlebar-accessories", win), []):
        if bag_value(R, vc, "layoutAttribute", 4) == 4 and not bag_value(R, vc, "hidden") & 0xFF:
            v = R.send(vc, "view")
            if v:
                out.append(v)
    return out


def layout_bar(R: Runtime, w) -> None:
    """Give a window's toolbar and title bar accessories their places above the content."""
    if not w.obj or ("bar-busy", w.obj) in R.data_cells:
        return
    R.data_cells[("bar-busy", w.obj)] = True              # (a delegate asked for items may lay the window out)
    before, held = w.bar, list(view(R, w.bar_view).subviews) if w.bar_view else []
    try:
        _layout_bar(R, w)
    finally:
        del R.data_cells[("bar-busy", w.obj)]
    if w.native is not None and (w.bar != before or w.bar_view and view(R, w.bar_view).subviews != held):
        gui(R).update_window(w)
        gui(R).rebuild(w)


def _layout_bar(R: Runtime, w) -> None:
    obj = bag_value(R, w.obj, "toolbar")
    extra = _accessories(R, w.obj)
    t = toolbar(R, obj) if obj else None
    if t is not None and t.visible:
        load_items(R, obj)
    shows = t is not None and t.visible and bool(t.items)
    if not shows and not extra:
        w.bar = 0.0
        return
    if not w.bar_view:
        w.bar_view = R.send(R.send(R.host("NSToolbarView").addr, "alloc"), "initWithFrame:", fargs=(0.0,) * 4)
        view(R, w.bar_view).kind = "toolbar"
        from .appkit_tree import enter

        enter(R, view(R, w.bar_view), w.obj)
    bar = view(R, w.bar_view)
    width = w.frame[2]
    labels = shows and with_labels(t, bag_value(R, w.obj, "toolbarStyle"))
    top = (HEIGHT_WITH_LABELS if labels else HEIGHT) if shows else 0.0
    below = sum(view(R, v).frame[3] for v in extra)
    w.bar = bar.above = top + below
    bar.frame = (0.0, w.frame[3], width, w.bar)
    R.state[("bar-toolbar", w.bar_view)] = obj if shows else 0
    wanted = []

    def put(v: int, frame) -> None:
        wanted.append(v)
        if view(R, v).superview != w.bar_view:
            R.send(w.bar_view, "addSubview:", v)
        view(R, v).placed = view(R, v).translates = True
        if view(R, v).frame != frame:
            R.send(v, "setFrame:", fargs=frame)
        if view(R, v).subviews:
            layout_alone(R, v)
    y = below
    for v in extra:
        h = view(R, v).frame[3]
        y -= h
        put(v, (0.0, y, width, h))
    captions = R.state[("bar-labels", w.bar_view)] = []
    if shows:
        t.shown = _place_items(R, t, width, below, top, labels, put, captions)
    for v in list(bar.subviews):
        if v not in wanted:
            R.send(v, "removeFromSuperview")


def _flat(R: Runtime, items: List[int]) -> List[int]:
    """The items as they show: a group without a view of its own is its items."""
    out = []
    for i in items:
        it = toolbar_item(R, i)
        if it.subitems and not it.view and not it.image:
            for s in it.subitems:
                toolbar_item(R, s).toolbar = it.toolbar
            out += _flat(R, it.subitems)
        else:
            out.append(i)
    return out


def _place_items(R: Runtime, t: Toolbar, width: float, below: float, top: float, labels: bool, put, captions) -> List[int]:
    margin, gap = 8.0, 6.0
    entries = []                                          # [object, item, width, height, most]
    font = (11.0, False)
    for i in _flat(R, t.items):
        it = toolbar_item(R, i)
        if it.ident in SPACES:
            entries.append([i, it, {FLEXIBLE: 0.0, SPACE: 24.0}.get(it.ident, 8.0), 0.0, 0.0])
            continue
        w, h, most = _size(R, it)
        if labels and it.label:
            w = max(w, gui(R).text_width(_words(R, it.label), font) + 6.0) if not it.view else w
        entries.append([i, it, w, h, most])

    def used():
        return sum(e[2] for e in entries) + gap * max(0, len(entries) - 1) + 2 * margin
    while entries and used() > width:                     # no room: elastic items first, then the least important
        flexible = [e for e in entries if e[1].least and e[1].view and e[2] > e[1].least[0] > 0]
        if flexible:
            flexible[0][2] = flexible[0][1].least[0]
            continue
        entries.remove(min(reversed(entries), key=lambda e: e[1].priority))
    left = width - used()
    spaces = [e for e in entries if e[1].ident == FLEXIBLE]
    elastic = [e for e in entries if e[4] > e[2]]
    while left > 0.5 and elastic:                         # fields that may grow take the room before spaces do
        share, stuck = left / len(elastic), []
        for e in elastic:
            more = min(share, e[4] - e[2])
            e[2] += more
            left -= more
            if e[4] - e[2] < 0.5:
                stuck.append(e)
        elastic = [e for e in elastic if e not in stuck]
        if not stuck:
            break
    for e in spaces:
        e[2] += max(0.0, left) / len(spaces)
    x, room = margin, top - (16.0 if labels else 0.0)
    shown = []
    for obj, it, w, h, _most in entries:
        if it.ident not in SPACES:
            shown.append(obj)
            up = below + (top - room) + (room - h) / 2
            put(_shower(R, obj), (round(x), round(up), w, h))
            if labels and it.label:
                captions.append((_words(R, it.label), round(x), w, it.enabled))
            it_rect = (round(x) - 2, w + 4)
            R.state[("toolbar-item-at", obj)] = it_rect
        elif it.ident not in (FLEXIBLE, SPACE):
            captions.append((None, round(x + w / 2), 1.0, True))
        x += w + gap
    return shown


@method("NSToolbarView", "mouseDown:")
def _bar_pressed(R, obj, sel):
    """A click on an item's label is one on the item."""
    from .appkit_events import _info

    e, bar = _info(R, R.x(2)), R.state.get(("bar-toolbar", obj), 0)
    for i in toolbar(R, bar).shown if bar else ():
        x, w = R.state.get(("toolbar-item-at", i), (0.0, 0.0))
        if x <= e["location"][0] < x + w and toolbar_item(R, i).label:
            return R.send(_shower(R, i), "performClick:", obj)


def _draw_bar(R: Runtime, v, p) -> None:
    from .gui.draw import text_in

    w, h = v.frame[2:]
    p.fill_rect((0.0, 0.0, w, h), (0.88, 0.88, 0.88, 1.0))
    p.fill_rect((0.0, h - 1, w, 1.0), (0.78, 0.78, 0.78, 1.0))
    obj = R.state.get(("bar-toolbar", v.obj), 0)
    if not obj:
        return
    t = toolbar(R, obj)
    validate(R, obj)
    captions = R.state.get(("bar-labels", v.obj), [])
    labels = any(text is not None for text, *_rest in captions)
    top = HEIGHT_WITH_LABELS if labels else HEIGHT
    for i in t.shown:
        if t.selected and toolbar_item(R, i).ident == t.selected:
            x, iw = R.state.get(("toolbar-item-at", i), (0.0, 0.0))
            p.round_rect((x - 2, 3.0, iw + 4, top - 6), 5, 5, (0.8, 0.8, 0.8, 1.0), True, 1)
    for text, x, iw, enabled in captions:
        if text is None:
            p.fill_rect((x, 8.0, 1.0, top - 16), (0.75, 0.75, 0.75, 1.0))
        else:
            text_in(gui(R), p, (x - 20.0, top - 18.0, iw + 40.0, 14.0), text, (11.0, False),
                    (0.0, 0.0, 0.0, 0.75 if enabled else 0.35), align=1)


appkit.HOST_DRAW["toolbar"] = _draw_bar


# ======================================================================= validation and clicks

def _receiver(R: Runtime, it: Item) -> int:
    return appkit.find_target(R, R.sel_name(it.action), it.target) if it.action else 0


def validate(R: Runtime, obj: int, force: bool = False) -> None:
    """Ask who gets an item's action whether it can be used now, as AppKit does after events."""
    import time

    t = toolbar(R, obj)
    now = time.monotonic()
    if not force and now - t.checked < 0.25:
        return
    t.checked = now
    for i in _flat(R, t.items):
        if toolbar_item(R, i).autovalidates and toolbar_item(R, i).ident not in SPACES:
            R.send(i, "validate")


@method("NSToolbarItem", "validate")
def _item_validate(R, obj, sel):
    it = toolbar_item(R, obj)
    if it.view or not it.action:
        return
    to = _receiver(R, it)
    ok = bool(to)
    for ask in ("validateToolbarItem:", "validateUserInterfaceItem:"):
        if to and R.responds(to, ask):
            ok = bool(R.send(to, ask, obj) & 0xFF)
            break
    if ok != it.enabled:
        R.send(obj, "setEnabled:", int(ok))


@method("NSToolbarButtons", "press:")
def _press(R, obj, sel):
    item = R.state[("toolbar-item-of", obj)]
    it = toolbar_item(R, item)
    if it.autovalidates:                                  # things may have changed since it was last drawn
        R.send(item, "validate")
        if not it.enabled:
            return
    if it.toolbar:
        t = toolbar(R, it.toolbar)
        if t.delegate and R.responds(t.delegate, "toolbarSelectableItemIdentifiers:"):
            able = [py_str(R, i) for i in _items(R, R.send(t.delegate, "toolbarSelectableItemIdentifiers:", it.toolbar))]
            if it.ident in able:
                t.selected = it.ident
    if it.action:
        appkit.perform_action(R, R.sel_name(it.action), it.target, item)
    if it.toolbar:
        validate(R, it.toolbar, force=True)
    if it.toolbar and toolbar(R, it.toolbar).window:
        w = window(R, toolbar(R, it.toolbar).window)
        if w.bar_view:
            appkit._changed(R, view(R, w.bar_view))


# ======================================================================= NSToolbar

@method("NSToolbar", "init", "initWithIdentifier:")
def _init(R, obj, sel):
    toolbar(R, obj).ident = py_str(R, R.x(2)) if sel != "init" and R.x(2) else ""
    R.ret(obj)


@method("NSToolbar", "initWithCoder:")
def _init_coder(R, obj, sel):
    st = R.state[R.x(2)]
    a, load = st.arch, st.loader
    t = toolbar(R, obj)
    t.ident = load.text(a.get("NSToolbarIdentifier"))
    t.display = int(a.get("NSToolbarDisplayMode") or 0)
    t.visible = bool(a.get("NSToolbarPrefersToBeShown", True))
    known = load.value(a.get("NSToolbarIBIdentifiedItems")) if a.get("NSToolbarIBIdentifiedItems") is not None else 0
    t.known = {py_str(R, k): v for k, v in (R.state.get(known) or {}).values()} if known else {}
    t.defaults = [i for i in load.items(a.get("NSToolbarIBDefaultItems")) if i]
    if isinstance(a.get("NSToolbarDelegate"), ObjectRef):
        t.delegate = load.value(a.get("NSToolbarDelegate"))
    R.ret(obj)


@method("NSToolbar", "identifier", "delegate", "isVisible", "displayMode", "selectedItemIdentifier",
        "customizationPaletteIsRunning", "sizeMode")
def _get(R, obj, sel):
    t = toolbar(R, obj)
    if sel == "identifier":
        return R.ret(new_string(R, t.ident))
    if sel == "selectedItemIdentifier":
        return R.ret(new_string(R, t.selected) if t.selected else 0)
    R.ret(int({"delegate": t.delegate, "isVisible": t.visible, "displayMode": t.display}.get(sel, bag_value(R, obj, sel))))


@method("NSToolbar", "setDelegate:", "setVisible:", "setDisplayMode:", "setSelectedItemIdentifier:")
def _set(R, obj, sel):
    t, x = toolbar(R, obj), R.x(2)
    if sel == "setDelegate:":
        t.delegate = x
        if not t.items:
            t.loaded = False
    elif sel == "setVisible:":
        t.visible = bool(x & 0xFF)
    elif sel == "setDisplayMode:":
        t.display = x
    else:
        t.selected = py_str(R, x) if x else ""
    changed(R, obj)


@method("NSToolbar", "items", "visibleItems")
def _get_items(R, obj, sel):
    load_items(R, obj)
    t = toolbar(R, obj)
    R.ret(new_array(R, list(t.items if sel == "items" else [i for i in t.items if i in t.shown or not t.shown])))


@method("NSToolbar", "insertItemWithItemIdentifier:atIndex:")
def _insert_ident(R, obj, sel):
    ident, index = py_str(R, R.x(2)), R.x(3)
    load_items(R, obj)
    item = _make(R, obj, ident)
    if item:
        _insert(R, obj, item, index)
        changed(R, obj)


@method("NSToolbar", "removeItemAtIndex:")
def _remove(R, obj, sel):
    t, i = toolbar(R, obj), R.x(2)
    if i >= len(t.items):
        return
    item = t.items.pop(i)
    note = new_dictionary(R, [(new_string(R, "item"), item)])
    if t.delegate and R.responds(t.delegate, "toolbarDidRemoveItem:"):
        from .foundation import new_notification

        R.send(t.delegate, "toolbarDidRemoveItem:", new_notification(R, "NSToolbarDidRemoveItemNotification", obj, note))
    post_notification(R, "NSToolbarDidRemoveItemNotification", obj, note)
    changed(R, obj)


@method("NSToolbar", "validateVisibleItems")
def _validate_all(R, obj, sel):
    validate(R, obj, force=True)


@method("NSToolbar", "runCustomizationPalette:", "setConfigurationFromDictionary:")
def _customize(R, obj, sel):
    pass


@method("NSToolbar", "configurationDictionary")
def _configuration(R, obj, sel):
    R.ret(new_dictionary(R, []))


# ======================================================================= NSToolbarItem

@method("NSToolbarItem", "initWithItemIdentifier:", "init")
def _item_init(R, obj, sel):
    toolbar_item(R, obj).ident = py_str(R, R.x(2)) if sel != "init" and R.x(2) else ""
    R.ret(obj)


@method("NSToolbarItem", "initWithCoder:")
def _item_coder(R, obj, sel):
    from .nib import parse_rect

    st = R.state[R.x(2)]
    a, load = st.arch, st.loader
    it = toolbar_item(R, obj)
    it.ident = load.text(a.get("NSToolbarItemIdentifier"))
    for key, attr in (("Label", "label"), ("PaletteLabel", "palette_label"), ("ToolTip", "tool_tip"), ("View", "view"),
                      ("Image", "image"), ("Title", "title")):
        if isinstance(a.get("NSToolbarItem" + key), ObjectRef):
            setattr(it, attr, load.value(a.get("NSToolbarItem" + key)))
    if it.view and not a.get("NSToolbarItemIgnoreMinMaxSizes"):
        least, most = (parse_rect(load.text(a.get(f"NSToolbarItem{k}Size")))[2:] for k in ("Min", "Max"))
        it.least, it.most = (least if least[0] > 0 else None), (most if most[0] > 0 else None)
    it.enabled = bool(a.get("NSToolbarItemEnabled", True))
    it.autovalidates = bool(a.get("NSToolbarItemAutovalidates", True))
    it.bordered = bool(a.get("NSToolbarItemBordered"))
    it.tag = int(a.get("NSToolbarItemTag") or 0)
    it.priority = int(a.get("NSToolbarItemVisibilityPriority") or 0)
    if it.title and not py_str(R, it.title):
        it.title = 0
    R.ret(obj)


@method("NSToolbarItem", "itemIdentifier")
def _item_ident(R, obj, sel):
    R.ret(new_string(R, toolbar_item(R, obj).ident))


_OBJECTS = {"label": "label", "paletteLabel": "palette_label", "title": "title", "toolTip": "tool_tip",
            "image": "image", "view": "view", "target": "target", "action": "action",
            "menuFormRepresentation": "menu_form", "tag": "tag", "visibilityPriority": "priority",
            "toolbar": "toolbar"}
_FLAGS = {"isEnabled": "enabled", "autovalidates": "autovalidates", "isBordered": "bordered"}


@method("NSToolbarItem", *_OBJECTS, *_FLAGS)
def _item_get(R, obj, sel):
    it = toolbar_item(R, obj)
    value = getattr(it, _OBJECTS.get(sel) or _FLAGS[sel])
    if not value and sel in ("image", "target", "action") and it.view and R.responds(it.view, sel):
        value = R.send(it.view, sel)
    if sel in ("label", "paletteLabel", "title") and not value:
        value = new_string(R, "")
    R.ret(int(value) & 0xFFFFFFFFFFFFFFFF)


@method("NSToolbarItem", *(f"set{k[0].upper()}{k[1:]}:" for k in _OBJECTS if k != "toolbar"), "setEnabled:",
        "setAutovalidates:", "setBordered:")
def _item_set(R, obj, sel):
    it, x, key = toolbar_item(R, obj), R.x(2), sel[3].lower() + sel[4:-1]
    if key in ("enabled", "autovalidates", "bordered"):
        x = bool(x & 0xFF)
        if getattr(it, key) == x:
            return
        setattr(it, key, x)
        shows = it.view or it.button
        if key == "bordered" and it.view:
            return
        if key == "enabled" and shows:
            if R.responds(shows, "setEnabled:"):
                R.send(shows, "setEnabled:", int(x))
            appkit._changed(R, view(R, shows))
        return
    if key in ("label", "paletteLabel", "title", "toolTip") and x:
        x = R.send(x, "copy")
    if key in ("tag", "visibilityPriority") and x >> 63:
        x -= 1 << 64
    old, attr = getattr(it, _OBJECTS[key]), _OBJECTS[key]
    setattr(it, attr, x)
    if key == "view" and x:                               # a control in an item does what the item is told to do
        for name in ("image", "target", "action"):
            if getattr(it, name) and R.responds(x, f"set{name.capitalize()}:"):
                R.send(x, f"set{name.capitalize()}:", getattr(it, name))
    elif key in ("image", "target", "action") and it.view and R.responds(it.view, sel):
        R.send(it.view, sel, x)
    if key == "toolTip" and (it.view or it.button):
        R.send(it.view or it.button, "setToolTip:", x)
    if key in ("label", "title", "image", "view", "visibilityPriority") and old != x and it.toolbar:
        changed(R, it.toolbar)


@method("NSToolbarItem", "minSize", "maxSize")
def _item_size(R, obj, sel):
    it = toolbar_item(R, obj)
    R.ret_d(*((it.least if sel == "minSize" else it.most) or (view(R, it.view).frame[2:] if it.view else (0.0, 0.0))))


@method("NSToolbarItem", "setMinSize:", "setMaxSize:")
def _item_set_size(R, obj, sel):
    it, size = toolbar_item(R, obj), (R.d(0), R.d(1))
    setattr(it, "least" if sel == "setMinSize:" else "most", size)
    if it.toolbar:
        changed(R, it.toolbar)


@method("NSToolbarItem", "allowsDuplicatesInToolbar", "isVisible", "isNavigational")
def _item_flags(R, obj, sel):
    it = toolbar_item(R, obj)
    R.ret(int(it.ident in SPACES) if sel.startswith("allows") else
          int(bool(it.toolbar) and obj in toolbar(R, it.toolbar).shown) if sel == "isVisible" else
          bag_value(R, obj, "navigational") & 0xFF)


@method("NSToolbarItem", "copy", "copyWithZone:")
def _item_copy(R, obj, sel):
    import copy

    new = R.alloc(R.class_of(obj))
    it = R.state[("toolbar-item", new)] = copy.copy(toolbar_item(R, obj))
    it.button = it.toolbar = 0
    R.ret(new)


# ----------------------------------------------------------------------- groups, search fields

@method("NSToolbarItemGroup", "subitems")
def _group_items(R, obj, sel):
    R.ret(new_array(R, list(toolbar_item(R, obj).subitems)))


@method("NSToolbarItemGroup", "setSubitems:")
def _group_set_items(R, obj, sel):
    it = toolbar_item(R, obj)
    it.subitems = _items(R, R.x(2))
    if it.toolbar:
        changed(R, it.toolbar)


@classmethod_("NSToolbarItemGroup", "groupWithItemIdentifier:images:selectionMode:labels:target:action:",
              "groupWithItemIdentifier:titles:selectionMode:labels:target:action:")
def _group_with(R, cls, sel):
    ident, shown, mode, labels, target, action = (R.x(i) for i in range(2, 8))
    obj = R.send(R.send(cls, "alloc"), "initWithItemIdentifier:", ident)
    given, names = _items(R, shown), _items(R, labels)
    seg = R.send(R.send(R.host("NSSegmentedControl").addr, "alloc"), "initWithFrame:",
                 fargs=(0.0, 0.0, 38.0 * len(given), 24.0))
    R.send(seg, "setSegmentCount:", len(given))
    for i, x in enumerate(given):
        R.send(seg, "setImage:forSegment:" if ":images:" in sel else "setLabel:forSegment:", x, i)
        sub = R.send(R.send(R.host("NSToolbarItem").addr, "alloc"), "initWithItemIdentifier:", ident)
        if i < len(names):
            R.send(sub, "setLabel:", names[i])
        toolbar_item(R, obj).subitems.append(sub)
    R.state.setdefault(("props", seg), {})["trackingMode"] = (mode, 0.0)
    R.send(seg, "setTarget:", target)
    R.send(seg, "setAction:", action)
    toolbar_item(R, obj).view = seg
    toolbar_item(R, obj).action = action
    R.ret(obj)


@method("NSToolbarItemGroup", "selectedIndex")
def _group_selected(R, obj, sel):
    v = toolbar_item(R, obj).view
    R.ret(R.send(v, "selectedSegment") if v and R.responds(v, "selectedSegment") else 0xFFFFFFFFFFFFFFFF)


@method("NSToolbarItemGroup", "setSelectedIndex:")
def _group_select(R, obj, sel):
    v, i = toolbar_item(R, obj).view, R.x(2)
    if v and R.responds(v, "setSelectedSegment:"):
        R.send(v, "setSelectedSegment:", i)


@method("NSSearchToolbarItem", "searchField")
def _search_field(R, obj, sel):
    it = toolbar_item(R, obj)
    if not it.view:
        it.view = R.send(R.send(R.host("NSSearchField").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 160.0, 24.0))
        it.least, it.most = (120.0, 24.0), (200.0, 24.0)
    R.ret(it.view)


@method("NSSearchToolbarItem", "setSearchField:")
def _set_search_field(R, obj, sel):
    it = toolbar_item(R, obj)
    it.view = R.x(2)
    it.least, it.most = (120.0, 24.0), (200.0, 24.0)


@method("NSSearchToolbarItem", "initWithItemIdentifier:")
def _search_init(R, obj, sel):
    toolbar_item(R, obj).ident = py_str(R, R.x(2)) if R.x(2) else ""
    R.send(obj, "searchField")
    R.ret(obj)


@method("NSSearchToolbarItem", "setPreferredWidthForSearchField:")
def _search_width(R, obj, sel):
    toolbar_item(R, obj).most = (R.d(0), 24.0)


@method("NSSearchToolbarItem", "beginSearchInteraction", "endSearchInteraction")
def _search_focus(R, obj, sel):
    v = toolbar_item(R, obj).view
    if v and view(R, v).window:
        R.send(view(R, v).window, "makeFirstResponder:", v if sel.startswith("begin") else 0)


@classmethod_("NSTrackingSeparatorToolbarItem", "trackingSeparatorToolbarItemWithIdentifier:splitView:dividerIndex:")
def _tracking(R, cls, sel):
    ident = R.x(2)
    obj = R.send(R.send(cls, "alloc"), "initWithItemIdentifier:", ident)
    toolbar_item(R, obj).ident = SEPARATOR
    R.ret(obj)


# ======================================================================= the window's side

@method("NSWindow", "toolbar")
def _window_toolbar(R, obj, sel):
    R.ret(bag_value(R, obj, "toolbar"))


@method("NSWindow", "setToolbar:")
def _window_set_toolbar(R, obj, sel):
    new, w = R.x(2), window(R, obj)
    old = bag_value(R, obj, "toolbar")
    if old and old != new:
        toolbar(R, old).window = 0
    R.state.setdefault(("props", obj), {})["toolbar"] = (new, 0.0)
    if new:
        toolbar(R, new).window = obj
        if w.native is not None or w.visible:
            changed(R, new)
    elif w.bar:
        layout_bar(R, w)


@method("NSWindow", "setToolbarStyle:")
def _window_set_style(R, obj, sel):
    R.state.setdefault(("props", obj), {})["toolbarStyle"] = (R.x(2), 0.0)
    if bag_value(R, obj, "toolbar"):
        changed(R, bag_value(R, obj, "toolbar"))


@method("NSWindow", "toolbarStyle")
def _window_style(R, obj, sel):
    R.ret(bag_value(R, obj, "toolbarStyle"))


@method("NSWindow", "toggleToolbarShown:")
def _window_toggle(R, obj, sel):
    t = bag_value(R, obj, "toolbar")
    if t:
        R.send(t, "setVisible:", int(not toolbar(R, t).visible))


@method("NSWindow", "runToolbarCustomizationPalette:")
def _window_customize(R, obj, sel):
    t: Optional[int] = bag_value(R, obj, "toolbar")
    if t:
        R.send(t, "runCustomizationPalette:", R.x(2))

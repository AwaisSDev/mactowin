"""NSTouchBar and its items. No computer maclayer runs on has the strip of glass above the keyboard, but apps build what
they would show there all the same: the bars and items exist, with what they contain, and are not seen."""

from __future__ import annotations

from . import appkit
from .appkit_extras import APPKIT_MODULES, _new, bag_value
from .foundation import new_array, new_string, py_str
from .foundation_collections import _cls_new, _items
from .objc import Runtime, call_block, host_class

for _n, _s in (("NSTouchBarItem", "NSObject"), ("NSCustomTouchBarItem", "NSTouchBarItem"), ("NSGroupTouchBarItem", "NSTouchBarItem"),
               ("NSPopoverTouchBarItem", "NSTouchBarItem"), ("NSSliderTouchBarItem", "NSTouchBarItem"),
               ("NSColorPickerTouchBarItem", "NSTouchBarItem"), ("NSCandidateListTouchBarItem", "NSTouchBarItem"),
               ("NSSharingServicePickerTouchBarItem", "NSTouchBarItem"), ("NSButtonTouchBarItem", "NSTouchBarItem"),
               ("NSPickerTouchBarItem", "NSTouchBarItem"), ("NSStepperTouchBarItem", "NSTouchBarItem"),
               ("NSScrubber", "NSView"), ("NSScrubberItemView", "NSView"), ("NSScrubberLayout", "NSObject"),
               ("NSScrubberFlowLayout", "NSScrubberLayout"), ("NSScrubberProportionalLayout", "NSScrubberLayout")):
    host_class(_n, _s)
APPKIT_MODULES.add("touchbar")


def _set(R: Runtime, obj: int, key: str, value: int) -> None:
    R.send(obj, "set" + key[0].upper() + key[1:] + ":", value)


@_new("NSTouchBar", "defaultItemIdentifiers", "itemIdentifiers", "customizationAllowedItemIdentifiers",
      "customizationRequiredItemIdentifiers")
def _identifiers(R, obj, sel):
    known = bag_value(R, obj, sel) or sel == "itemIdentifiers" and bag_value(R, obj, "defaultItemIdentifiers")
    R.ret(known or new_array(R, []))


@_new("NSTouchBar", "templateItems")
def _templates(R, obj, sel):
    R.ret(bag_value(R, obj, sel) or R.send(R.host("NSSet").addr, "set"))


@_new("NSTouchBar", "itemForIdentifier:")
def _item(R, obj, sel):
    """One of the ready ones, else one its delegate makes; it is asked once for each."""
    wanted = R.x(2)
    name = py_str(R, wanted) if wanted else ""
    made = R.state.setdefault(("touch-items", obj), {})
    if name not in made:
        templates = bag_value(R, obj, "templateItems")
        item = 0
        for t in _items(R, R.send(templates, "allObjects")) if templates else ():
            if py_str(R, R.send(t, "identifier")) == name:
                item = t
        delegate = R.send(obj, "delegate")
        if not item and delegate and R.responds(delegate, "touchBar:makeItemForIdentifier:"):
            item = R.send(delegate, "touchBar:makeItemForIdentifier:", obj, wanted)
            if item:
                R.send(item, "retain")
        if not item:
            return R.ret(0)
        made[name] = item
    R.ret(made[name])


@_new("NSTouchBar", "isVisible")
def _visible(R, obj, sel):
    R.ret(0)


@_new("NSResponder", "touchBar")
def _touch_bar(R, obj, sel):
    """Made the first time somebody asks."""
    known = bag_value(R, obj, "touchBar")
    if not known:
        known = R.send(obj, "makeTouchBar")
        if known:
            _set(R, obj, "touchBar", known)
    R.ret(known)


@_new("NSResponder", "makeTouchBar")
def _make(R, obj, sel):
    R.ret(0)


@_new("NSTouchBarItem", "initWithIdentifier:")
def _init(R, obj, sel):
    R.state[("touch-identifier", obj)] = R.send(R.x(2), "copy") if R.x(2) else 0
    R.ret(obj)


@_new("NSTouchBarItem", "identifier")
def _identifier(R, obj, sel):
    R.ret(R.state.get(("touch-identifier", obj), 0) or new_string(R, ""))


@_new("NSTouchBarItem", "visibilityPriority")
def _priority(R, obj, sel):
    R.ret_f(0.0)


@_new("NSTouchBarItem", "customizationLabel")
def _label(R, obj, sel):
    R.ret(bag_value(R, obj, sel) or new_string(R, ""))


@_new("NSPopoverTouchBarItem", "showPopover:", "dismissPopover:")
def _popover(R, obj, sel):
    pass


@_new("NSPopoverTouchBarItem", "popoverTouchBar")
def _popover_bar(R, obj, sel):
    known = bag_value(R, obj, sel)
    if not known:
        known = R.send(R.send(R.host("NSTouchBar").addr, "alloc"), "init")
        _set(R, obj, "popoverTouchBar", known)
    R.ret(known)


# ======================================================================= the button cells of a search field

def _button_cell(R: Runtime, obj: int, sel: str) -> int:
    known = bag_value(R, obj, sel)
    if not known:
        known = R.send(R.send(R.host("NSButtonCell").addr, "alloc"), "init")
        name = "NSStopProgressFreestandingTemplate" if sel.startswith("cancel") else "NSTouchBarSearchTemplate"
        R.send(known, "setImage:", R.send(R.host("NSImage").addr, "imageNamed:", new_string(R, name)))
        R.send(known, "setBordered:", 0)
        _set(R, obj, sel, known)
    return known


@_new("NSSearchFieldCell", "searchButtonCell", "cancelButtonCell")
def _button(R, obj, sel):
    R.ret(_button_cell(R, obj, sel))


@_new("NSSearchFieldCell", "resetSearchButtonCell", "resetCancelButtonCell")
def _reset_button(R, obj, sel):
    _set(R, obj, "searchButtonCell" if "Search" in sel else "cancelButtonCell", 0)


@_new("NSSearchFieldCell", "searchTextRectForBounds:", "searchButtonRectForBounds:", "cancelButtonRectForBounds:")
def _parts(R, obj, sel):
    x, y, w, h = (R.d(i) for i in range(4))
    side = min(22.0, h)
    R.ret_d(*((x + side, y, max(0.0, w - 2 * side), h) if "Text" in sel else (x, y, side, h) if "search" in sel else
              (x + max(0.0, w - side), y, side, h)))


for _name in ("searchTextBounds", "searchButtonBounds", "cancelButtonBounds"):
    @_new("NSSearchField", _name)
    def _field_part(R, obj, sel):
        cell = R.send(obj, "cell")
        bounds = appkit.view(R, obj).frame
        R.ret_d(*R.send(cell, sel.replace("Bounds", "RectForBounds:"), fargs=(0.0, 0.0, bounds[2], bounds[3]), full=True)[2])


@_new("NSScrubber", "registerClass:forItemIdentifier:", "registerNib:forItemIdentifier:", "reloadData", "insertItemsAtIndexes:", "removeItemsAtIndexes:",
      "reloadItemsAtIndexes:", "moveItemAtIndex:toIndex:", "scrollItemAtIndex:toAlignment:")
def _scrubber_nothing(R, obj, sel):
    pass


@_new("NSScrubber", "numberOfItems")
def _scrubber_count(R, obj, sel):
    source = R.send(obj, "dataSource")
    R.ret(R.send(source, "numberOfItemsForScrubber:", obj) if source else 0)


@_new("NSScrubber", "performSequentialBatchUpdates:")
def _scrubber_updates(R, obj, sel):
    if R.x(2):
        call_block(R, R.x(2))


@_new("NSScrubber", "makeItemWithIdentifier:owner:", "itemViewForItemAtIndex:")
def _scrubber_item(R, obj, sel):
    R.ret(0)                                               # (there is no Touch Bar on which one would show)


host_class("NSScrubberSelectionStyle", "NSObject")


@_cls_new("NSScrubberSelectionStyle", "outlineOverlayStyle", "roundedBackgroundStyle")
def _selection_style(R, cls, sel):
    known = R.data_cells.setdefault("scrubber-styles", {})
    R.ret(known.get(sel) or known.setdefault(sel, R.alloc(R.by_addr[cls])))

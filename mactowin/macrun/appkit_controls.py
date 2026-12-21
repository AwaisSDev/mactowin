"""More of AppKit: controls' cells, NSShadow, titlebar accessories, NSAppleEventManager, NSTableView spacing,
NSSegmentedControl images, Quick Look's panel and NSBackgroundActivityScheduler.

A control's cell (-[NSControl cell]) is the cell its nib archived, or one made on first request; the cell
answers what most code asks of it from its control (title, font, alignment, enabled state, the control
itself), and keeps the rest of its configuration (line break mode, background style...) in the property
bag every AppKit object has here.
"""

from __future__ import annotations

import math
import struct

from . import appkit
from .appkit_extras import APPKIT_MODULES, bag_value
from .foundation import new_string, py_str
from .foundation_collections import _cls_new, _new
from .libsystem import libc
from .objc import Runtime, call_block, host_class

APPKIT_MODULES.add("appkit_controls")

for _n, _s in (("NSShadow", "NSObject"), ("NSAppleEventManager", "NSObject"),
               ("NSAppleEventDescriptor", "NSObject"), ("NSTitlebarAccessoryViewController", "NSViewController"),
               ("NSSegmentedCell", "NSActionCell"), ("NSSliderCell", "NSActionCell"),
               ("NSBackgroundActivityScheduler", "NSObject"), ("QLPreviewPanel", "NSPanel"),
               ("NSSearchFieldCell", "NSTextFieldCell"), ("NSSecureTextFieldCell", "NSTextFieldCell")):
    host_class(_n, _s)


# ======================================================================= cells

_CELL_CLASS = {"NSButton": "NSButtonCell", "NSPopUpButton": "NSPopUpButtonCell", "NSTextField": "NSTextFieldCell",
               "NSSearchField": "NSSearchFieldCell", "NSSecureTextField": "NSSecureTextFieldCell",
               "NSSegmentedControl": "NSSegmentedCell", "NSSlider": "NSSliderCell", "NSImageView": "NSImageCell"}


def _cell_class(R: Runtime, control: int) -> str:
    k = R.class_of(control)
    while k is not None:
        if k.name in _CELL_CLASS:
            return _CELL_CLASS[k.name]
        k = k.superclass
    return "NSActionCell"


def cell_of(R: Runtime, control: int) -> int:
    cell = R.state.get(("cell", control))
    if not cell:
        cell = R.alloc(R.host(_cell_class(R, control)))
        R.state[("cell", control)] = cell
    R.state[("cell-control", cell)] = control
    return cell


@_new("NSControl", "cell")
def _control_cell(R, obj, sel):
    R.ret(cell_of(R, obj))


@_new("NSControl", "setCell:")
def _control_set_cell(R, obj, sel):
    R.state[("cell", obj)] = R.x(2)
    if R.x(2):
        R.state[("cell-control", R.x(2))] = obj


@_cls_new("NSControl", "cellClass")
def _control_cell_class(R, cls, sel):
    R.ret(R.host("NSActionCell").addr)


def _control(R: Runtime, cell: int) -> int:
    return R.state.get(("cell-control", cell), 0)


@_new("NSCell", "controlView")
def _cell_control_view(R, obj, sel):
    R.ret(_control(R, obj))


@_new("NSCell", "setControlView:")
def _cell_set_control_view(R, obj, sel):
    R.state[("cell-control", obj)] = R.x(2)


# what a cell answers through its control (when it has one)
for _sel in ("stringValue", "title", "font", "alignment", "isEnabled", "integerValue", "doubleValue",
             "objectValue", "attributedStringValue", "textColor", "image", "state", "tag", "target", "action",
             "isEditable", "isSelectable", "isBordered", "isBezeled", "placeholderString", "intValue",
             "floatValue", "allowsMixedState", "isContinuous"):
    def _cell_get(R, obj, sel, _s=_sel):
        control = _control(R, obj)
        if control and R.responds(control, _s):
            if _s in ("doubleValue", "floatValue"):
                return R.result(_s, R.send(control, "doubleValue", float_result=True))
            return R.ret(R.send(control, _s))
        bag = R.state.get(("props", obj), {})
        key = _s[2].lower() + _s[3:] if _s.startswith("is") else _s
        if _s == "floatValue":
            return R.ret_f(bag.get("doubleValue", (0, 0.0))[1])
        if key in bag:
            x, d = bag[key]
            R.ret(x)
            return R.ret_d(d)
        R.ret(0)
        R.ret_d(0.0)
    _new("NSCell", _sel)(_cell_get)

for _sel in ("setStringValue:", "setTitle:", "setFont:", "setAlignment:", "setEnabled:", "setIntegerValue:",
             "setObjectValue:", "setAttributedStringValue:", "setTextColor:", "setImage:", "setState:", "setTag:",
             "setTarget:", "setAction:", "setEditable:", "setSelectable:", "setBordered:", "setBezeled:",
             "setPlaceholderString:", "setIntValue:", "setAllowsMixedState:", "setContinuous:"):
    def _cell_set(R, obj, sel, _s=_sel):
        control = _control(R, obj)
        bag = R.state.setdefault(("props", obj), {})
        bag[_s[3].lower() + _s[4:-1]] = (R.x(2), R.d(0))
        if control and R.responds(control, _s):
            R.send(control, _s, R.x(2))
    _new("NSCell", _sel)(_cell_set)


@_new("NSCell", "setDoubleValue:", "setFloatValue:")
def _cell_set_double(R, obj, sel):
    control = _control(R, obj)
    v = R.f(0) if sel == "setFloatValue:" else R.d(0)
    R.state.setdefault(("props", obj), {})["doubleValue"] = (0, v)
    if control and R.responds(control, "setDoubleValue:"):
        R.send(control, "setDoubleValue:", fargs=(v,))


@_new("NSCell", "initTextCell:", "initImageCell:")
def _cell_init_text(R, obj, sel):
    key = "stringValue" if sel == "initTextCell:" else "image"
    R.state.setdefault(("props", obj), {})[key] = (R.x(2), 0.0)
    R.ret(obj)


@_new("NSCell", "cellSize", "cellSizeForBounds:")
def _cell_size(R, obj, sel):
    control = _control(R, obj)
    if control:
        from .appkit import view
        from .autolayout import intrinsic_size
        w, h = intrinsic_size(R, view(R, control))
        if w >= 0 and h >= 0:
            return R.ret_d(w, h)
    R.ret_d(40.0, 17.0)


@_new("NSCell", "drawWithFrame:inView:", "drawInteriorWithFrame:inView:", "highlight:withFrame:inView:",
      "setHighlighted:", "setBackgroundStyle:", "setLineBreakMode:", "setTruncatesLastVisibleLine:",
      "setWraps:", "setScrollable:", "setUsesSingleLineMode:", "setControlSize:", "setFocusRingType:")
def _cell_noop(R, obj, sel):
    if sel.startswith("set") and sel.count(":") == 1:
        R.state.setdefault(("props", obj), {})[sel[3].lower() + sel[4:-1]] = (R.x(2), R.d(0))


@_new("NSCell", "lineBreakMode", "backgroundStyle", "controlSize", "isHighlighted", "wraps", "isScrollable",
      "usesSingleLineMode", "truncatesLastVisibleLine", "focusRingType")
def _cell_flags(R, obj, sel):
    key = sel[2].lower() + sel[3:] if sel.startswith("is") else sel
    R.ret(bag_value(R, obj, key))


# ======================================================================= NSShadow

@_new("NSShadow", "init")
def _shadow_init(R, obj, sel):
    R.state[obj] = {"offset": (0.0, 0.0), "blur": 0.0, "color": 0}
    R.ret(obj)


def _shadow(R: Runtime, obj: int) -> dict:
    st = R.state.get(obj)
    if not isinstance(st, dict):
        st = R.state[obj] = {"offset": (0.0, 0.0), "blur": 0.0, "color": 0}
    return st


@_new("NSShadow", "setShadowOffset:")
def _shadow_set_offset(R, obj, sel):
    _shadow(R, obj)["offset"] = (R.d(0), R.d(1))


@_new("NSShadow", "shadowOffset")
def _shadow_offset(R, obj, sel):
    R.ret_d(*_shadow(R, obj)["offset"])


@_new("NSShadow", "setShadowBlurRadius:")
def _shadow_set_blur(R, obj, sel):
    _shadow(R, obj)["blur"] = R.d(0)


@_new("NSShadow", "shadowBlurRadius")
def _shadow_blur(R, obj, sel):
    R.ret_d(_shadow(R, obj)["blur"])


@_new("NSShadow", "setShadowColor:")
def _shadow_set_color(R, obj, sel):
    _shadow(R, obj)["color"] = R.x(2)


@_new("NSShadow", "shadowColor")
def _shadow_color(R, obj, sel):
    st = _shadow(R, obj)
    if not st["color"]:
        st["color"] = appkit._color(R, (0.0, 0.0, 0.0, 1 / 3))
    R.ret(st["color"])


@_new("NSShadow", "set")
def _shadow_set(R, obj, sel):
    pass                                   # shadows are not painted (yet)


# ======================================================================= titlebar accessories

@_new("NSWindow", "addTitlebarAccessoryViewController:", "insertTitlebarAccessoryViewController:atIndex:")
def _window_add_accessory(R, obj, sel):
    lst = R.state.setdefault(("titlebar-accessories", obj), [])
    vc = R.x(2)
    if sel.startswith("insert"):
        lst.insert(min(R.x(3), len(lst)), vc)
    else:
        lst.append(vc)


@_new("NSWindow", "removeTitlebarAccessoryViewControllerAtIndex:")
def _window_remove_accessory(R, obj, sel):
    lst = R.state.setdefault(("titlebar-accessories", obj), [])
    if R.x(2) < len(lst):
        lst.pop(R.x(2))


@_new("NSWindow", "titlebarAccessoryViewControllers")
def _window_accessories(R, obj, sel):
    from .foundation import new_array
    R.ret(new_array(R, list(R.state.get(("titlebar-accessories", obj), []))))


@_new("NSTitlebarAccessoryViewController", "layoutAttribute", "fullScreenMinHeight", "isHidden")
def _accessory_attr(R, obj, sel):
    R.ret(bag_value(R, obj, sel[2].lower() + sel[3:] if sel.startswith("is") else sel))


# ======================================================================= NSTableView spacing

@_new("NSTableView", "intercellSpacing")
def _table_spacing(R, obj, sel):
    v = R.state.get(("intercell", obj), (3.0, 2.0))
    R.ret_d(*v)


@_new("NSTableView", "setIntercellSpacing:")
def _table_set_spacing(R, obj, sel):
    R.state[("intercell", obj)] = (R.d(0), R.d(1))


# ======================================================================= NSSegmentedControl

def _segments(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("segments", obj), {})


for _what in ("Image", "Label", "Menu", "ToolTip", "Width", "Enabled", "Selected", "Tag", "ImageScaling",
              "ShowsMenuIndicator", "Alignment"):
    def _seg_set(R, obj, sel, _w=_what):
        seg = R.x(3) if _w != "Width" else R.x(2)
        val = R.d(0) if _w == "Width" else R.x(2)
        _segments(R, obj).setdefault(seg, {})[_w] = val
        if _w == "Label":
            _segments(R, obj)[seg]["LabelText"] = py_str(R, val) if val else ""
    def _seg_get(R, obj, sel, _w=_what):
        v = _segments(R, obj).get(R.x(2), {}).get(_w)
        if _w == "Width":
            return R.ret_d(v or 0.0)
        if v is None and _w == "Enabled":
            v = 1
        R.ret(v or 0)
    getter = {"Image": "imageForSegment:", "Label": "labelForSegment:", "Menu": "menuForSegment:",
              "ToolTip": "toolTipForSegment:", "Width": "widthForSegment:", "Enabled": "isEnabledForSegment:",
              "Selected": "isSelectedForSegment:", "Tag": "tagForSegment:",
              "ImageScaling": "imageScalingForSegment:", "ShowsMenuIndicator": "showsMenuIndicatorForSegment:",
              "Alignment": "alignmentForSegment:"}[_what]
    _new("NSSegmentedControl", f"set{_what}:forSegment:")(_seg_set)
    _new("NSSegmentedCell", f"set{_what}:forSegment:")(_seg_set)
    _new("NSSegmentedControl", getter)(_seg_get)
    _new("NSSegmentedCell", getter)(_seg_get)


@_new("NSSegmentedControl", "segmentCount")
def _seg_count(R, obj, sel):
    R.ret(R.state.get(("segment-count", obj), max([0] + [k + 1 for k in _segments(R, obj)])))


@_new("NSSegmentedControl", "setSegmentCount:")
def _seg_set_count(R, obj, sel):
    R.state[("segment-count", obj)] = R.x(2)


@_new("NSSegmentedControl", "selectedSegment")
def _seg_selected(R, obj, sel):
    for k, v in sorted(_segments(R, obj).items()):
        if v.get("Selected"):
            return R.ret(k)
    R.ret(0xFFFFFFFFFFFFFFFF)


@_new("NSSegmentedControl", "setSelectedSegment:")
def _seg_set_selected(R, obj, sel):
    for v in _segments(R, obj).values():
        v["Selected"] = 0
    _segments(R, obj).setdefault(R.x(2), {})["Selected"] = 1


# ======================================================================= NSAppleEventManager

@_cls_new("NSAppleEventManager", "sharedAppleEventManager")
def _ae_manager(R, cls, sel):
    if "ae-manager" not in R.data_cells:
        R.data_cells["ae-manager"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["ae-manager"])


@_new("NSAppleEventManager", "setEventHandler:andSelector:forEventClass:andEventID:")
def _ae_set_handler(R, obj, sel):
    R.state.setdefault(("ae-handlers", obj), {})[(R.x(4) & 0xFFFFFFFF, R.x(5) & 0xFFFFFFFF)] = (R.x(2), R.x(3))


@_new("NSAppleEventManager", "removeEventHandlerForEventClass:andEventID:")
def _ae_remove_handler(R, obj, sel):
    R.state.setdefault(("ae-handlers", obj), {}).pop((R.x(2) & 0xFFFFFFFF, R.x(3) & 0xFFFFFFFF), None)


@_new("NSAppleEventManager", "currentAppleEvent", "currentReplyAppleEvent")
def _ae_current(R, obj, sel):
    R.ret(0)


def open_url(R: Runtime, url: str) -> bool:
    """Deliver a GetURL Apple event ('GURL') to the handler the program registered, if any."""
    mgr = R.data_cells.get("ae-manager")
    if not mgr:
        return False
    handler = R.state.get(("ae-handlers", mgr), {}).get((0x4755524C, 0x4755524C))
    if not handler:
        return False
    event = R.alloc(R.host("NSAppleEventDescriptor"))
    R.state[event] = {"direct": url}
    target, selector = handler
    R.send(target, R.sel_name(selector), event, 0)
    return True


@_new("NSAppleEventDescriptor", "paramDescriptorForKeyword:", "descriptorForKeyword:", "attributeDescriptorForKeyword:")
def _ae_param(R, obj, sel):
    st = R.state.get(obj)
    if isinstance(st, dict) and "direct" in st and (R.x(2) & 0xFFFFFFFF) == 0x2D2D2D2D:   # keyDirectObject '----'
        d = R.alloc(R.host("NSAppleEventDescriptor"))
        R.state[d] = {"string": st["direct"]}
        return R.ret(d)
    R.ret(0)


@_new("NSAppleEventDescriptor", "stringValue")
def _ae_string(R, obj, sel):
    st = R.state.get(obj)
    R.ret(new_string(R, st["string"]) if isinstance(st, dict) and "string" in st else 0)


@_new("NSAppleEventDescriptor", "eventClass", "eventID", "descriptorType", "numberOfItems", "int32Value")
def _ae_zero(R, obj, sel):
    R.ret(0)


# ======================================================================= NSBackgroundActivityScheduler

@_new("NSBackgroundActivityScheduler", "initWithIdentifier:")
def _bas_init(R, obj, sel):
    R.state[obj] = {"id": py_str(R, R.x(2)) if R.x(2) else "", "interval": 0.0, "repeats": False}
    R.ret(obj)


@libc("mactowin_noop_block_invoke")
def _noop_block_invoke(L):
    pass


def noop_block(R: Runtime) -> int:
    """A global block that does nothing (a completion handler mactowin passes and ignores)."""
    if "noop-block" not in R.data_cells:
        blk = R.m.alloc_data(32)
        R.m.write(blk, struct.pack("<QiiQQ", R.host("__NSGlobalBlock").addr, 1 << 28, 0,
                                   R.m.stub_for("_mactowin_noop_block_invoke"), 0)[:32])
        R.data_cells["noop-block"] = blk
    return R.data_cells["noop-block"]


@_new("NSBackgroundActivityScheduler", "scheduleWithBlock:")
def _bas_schedule(R, obj, sel):
    # run the activity once, a little later, on the main thread; its completion handler does nothing
    block = R.send(R.x(2), "copy") or R.x(2)
    backend = appkit.app_state(R).backend
    if backend is not None:
        backend.after(1.0, lambda: call_block(R, block, noop_block(R)))


@_new("NSBackgroundActivityScheduler", "invalidate", "setInterval:", "setRepeats:", "setTolerance:",
      "setQualityOfService:")
def _bas_noop(R, obj, sel):
    pass


@_new("NSBackgroundActivityScheduler", "shouldDefer")
def _bas_defer(R, obj, sel):
    R.ret(0)


# ======================================================================= Quick Look's panel

@_cls_new("QLPreviewPanel", "sharedPreviewPanelExists")
def _ql_exists(R, cls, sel):
    R.ret(0)


@_cls_new("QLPreviewPanel", "sharedPreviewPanel")
def _ql_panel(R, cls, sel):
    if "ql-panel" not in R.data_cells:
        R.data_cells["ql-panel"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["ql-panel"])



# ======================================================================= NSSegmentedControl from nibs

host_class("NSSegmentedControl", "NSControl")


def _register_nib_classes() -> None:
    from . import nib
    for name in ("NSSegmentedControl", "NSSegmentedCell", "NSShadow", "NSSliderCell", "NSSearchFieldCell",
                 "NSSecureTextFieldCell"):
        nib._KNOWN_HOST.add(name)


_register_nib_classes()


@_new("NSSegmentedCell", "initWithCoder:")
def _segmented_cell_init_coder(R, obj, sel):
    from .nib import ObjectRef, _arch

    st = _arch(R, R.x(2))
    R.ret(R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSActionCell")) or obj)
    loader, a = st.loader, st.arch
    segs = {}
    items = a.get("NSSegmentImages")
    refs = []
    if isinstance(items, ObjectRef):
        arr = loader.a.objects[items.index]
        refs = arr.get("NS.objects") or []
    for i, ref in enumerate(refs):
        if not isinstance(ref, ObjectRef):
            continue
        item = loader.a.objects[ref.index]
        seg = {}
        label = item.get("NSSegmentItemLabel")
        if isinstance(label, ObjectRef):
            seg["LabelText"] = loader.text(label)
        if isinstance(item.get("NSSegmentItemImage"), ObjectRef):
            seg["Image"] = loader.decode(item["NSSegmentItemImage"].index)
        if isinstance(item.get("NSSegmentItemWidth"), (int, float)):
            seg["Width"] = float(item["NSSegmentItemWidth"])
        if item.get("NSSegmentItemSelected"):
            seg["Selected"] = 1
        if isinstance(item.get("NSSegmentItemTag"), int):
            seg["Tag"] = item["NSSegmentItemTag"]
        if item.get("NSSegmentItemDisabled"):
            seg["Enabled"] = 0
        segs[i] = seg
    R.state[("segments", obj)] = segs
    R.state[("segment-count", obj)] = len(refs)


@_new("NSSegmentedControl", "initWithCoder:")
def _segmented_init_coder(R, obj, sel):
    from .appkit import view

    R.ret(R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSControl")) or obj)
    cell = R.state.get(("cell", obj))
    if cell:
        R.state[("segments", obj)] = R.state.get(("segments", cell), {})
        R.state[("segment-count", obj)] = R.state.get(("segment-count", cell), 0)
        R.state[("cell-control", cell)] = obj
    view(R, obj).kind = "segmented"


@_new("NSSegmentedControl", "initWithFrame:")
def _segmented_init_frame(R, obj, sel):
    from .appkit import view

    R.ret(R.send(obj, "initWithFrame:", fargs=tuple(R.d(i) for i in range(4)), cls=R.host("NSControl")) or obj)
    view(R, obj).kind = "segmented"


def segment_titles(R: Runtime, obj: int):
    """[(label, image or None, width or 0, selected)] for gui/draw.py."""
    from .gui.draw import _image

    segs = _segments(R, obj)
    n = R.state.get(("segment-count", obj), max([0] + [k + 1 for k in segs]))
    return [(segs.get(i, {}).get("LabelText", ""), _image(R, segs.get(i, {}).get("Image", 0)),
             segs.get(i, {}).get("Width", 0.0), bool(segs.get(i, {}).get("Selected"))) for i in range(n)]


def segment_clicked(R: Runtime, v, x: float) -> None:
    """A click at x in a segmented control: select that segment and send the action."""
    from .appkit import perform_action

    segs = segment_titles(R, v.obj)
    free = [s for s in segs if not s[2]]
    each = (v.frame[2] - sum(s[2] for s in segs)) / len(free) if free else 0.0
    left = 0.0
    for i, seg in enumerate(segs):
        width = seg[2] or each
        if left <= x < left + width:
            mode = bag_value(R, v.obj, "trackingMode", 0)       # 0 select one, 1 select any, 2 momentary
            all_segs = _segments(R, v.obj)
            if all_segs.get(i, {}).get("Enabled", 1) == 0:
                return
            if mode == 0:
                for j in range(len(segs)):
                    all_segs.setdefault(j, {})["Selected"] = 1 if j == i else 0
            elif mode == 1:
                all_segs.setdefault(i, {})["Selected"] = 0 if seg[3] else 1
            R.state[("segment-clicked", v.obj)] = i
            if v.action:
                perform_action(R, v.action, v.target, v.obj)
            return
        left += width


# ======================================================================= NSToolbar

class Toolbar:
    def __init__(self, ident: str):
        self.ident = ident
        self.delegate = 0
        self.items: list = []
        self.visible = True
        self.loaded = False


def _toolbar(R: Runtime, obj: int) -> Toolbar:
    st = R.state.get(obj)
    if not isinstance(st, Toolbar):
        st = R.state[obj] = Toolbar("")
    return st


@_new("NSToolbar", "initWithIdentifier:")
def _toolbar_init(R, obj, sel):
    R.state[obj] = Toolbar(py_str(R, R.x(2)) if R.x(2) else "")
    R.ret(obj)


@_new("NSToolbar", "init")
def _toolbar_init_plain(R, obj, sel):
    _toolbar(R, obj)
    R.ret(obj)


@_new("NSToolbar", "identifier")
def _toolbar_ident(R, obj, sel):
    R.ret(new_string(R, _toolbar(R, obj).ident))


@_new("NSToolbar", "setDelegate:")
def _toolbar_set_delegate(R, obj, sel):
    _toolbar(R, obj).delegate = R.x(2)


@_new("NSToolbar", "delegate")
def _toolbar_delegate(R, obj, sel):
    R.ret(_toolbar(R, obj).delegate)


def _load_items(R: Runtime, obj: int) -> None:
    """Ask the delegate for the default items, once, as NSToolbar does when it is first shown."""
    from .foundation import to_python

    t = _toolbar(R, obj)
    if t.loaded or not t.delegate:
        return
    t.loaded = True
    if not R.responds(t.delegate, "toolbarDefaultItemIdentifiers:"):
        return
    idents = to_python(R, R.send(t.delegate, "toolbarDefaultItemIdentifiers:", obj)) or []
    for ident in idents:
        item = 0
        if R.responds(t.delegate, "toolbar:itemForItemIdentifier:willBeInsertedIntoToolbar:"):
            item = R.send(t.delegate, "toolbar:itemForItemIdentifier:willBeInsertedIntoToolbar:", obj,
                          new_string(R, str(ident)), 1)
        if not item:
            item = R.send(R.alloc(R.host("NSToolbarItem")), "initWithItemIdentifier:", new_string(R, str(ident)))
        t.items.append(item)


@_new("NSToolbar", "items", "visibleItems")
def _toolbar_items(R, obj, sel):
    from .foundation import new_array
    _load_items(R, obj)
    R.ret(new_array(R, list(_toolbar(R, obj).items)))


@_new("NSToolbar", "insertItemWithItemIdentifier:atIndex:")
def _toolbar_insert(R, obj, sel):
    t = _toolbar(R, obj)
    item = 0
    if t.delegate and R.responds(t.delegate, "toolbar:itemForItemIdentifier:willBeInsertedIntoToolbar:"):
        item = R.send(t.delegate, "toolbar:itemForItemIdentifier:willBeInsertedIntoToolbar:", obj, R.x(2), 1)
    if item:
        t.items.insert(min(R.x(3), len(t.items)), item)


@_new("NSToolbar", "removeItemAtIndex:")
def _toolbar_remove(R, obj, sel):
    t = _toolbar(R, obj)
    if R.x(2) < len(t.items):
        t.items.pop(R.x(2))


@_new("NSToolbar", "isVisible")
def _toolbar_visible(R, obj, sel):
    R.ret(1 if _toolbar(R, obj).visible else 0)


@_new("NSToolbar", "setVisible:")
def _toolbar_set_visible(R, obj, sel):
    _toolbar(R, obj).visible = bool(R.x(2) & 0xFF)


@_new("NSToolbar", "validateVisibleItems", "runCustomizationPalette:")
def _toolbar_noop(R, obj, sel):
    pass


@_new("NSToolbarItem", "initWithItemIdentifier:")
def _toolbar_item_init(R, obj, sel):
    R.state[("item-ident", obj)] = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(obj)


@_new("NSToolbarItem", "itemIdentifier")
def _toolbar_item_ident(R, obj, sel):
    R.ret(new_string(R, R.state.get(("item-ident", obj), "")))


# ======================================================================= NSTableView geometry

NOT_FOUND = 0xFFFFFFFFFFFFFFFF


def _row_height(R: Runtime, table: int) -> float:
    v = R.state.get(("props", table), {}).get("rowHeight")
    return v[1] if v and v[1] > 0 else 17.0


def _spacing(R: Runtime, table: int):
    return R.state.get(("intercell", table), (3.0, 2.0))


def _row_heights(R: Runtime, table: int, rows: int):
    """Each row's height: the delegate's tableView:heightOfRow:, else the table's rowHeight (+ spacing)."""
    d = R.send(table, "delegate") if R.responds(table, "delegate") else bag_value(R, table, "delegate")
    base = _row_height(R, table) + _spacing(R, table)[1]
    if d and R.responds(d, "tableView:heightOfRow:") and rows <= 2000:
        return [R.send(d, "tableView:heightOfRow:", table, i, float_result=True) + _spacing(R, table)[1]
                for i in range(rows)]
    return [base] * rows


def _rows(R: Runtime, table: int) -> int:
    n = R.send(table, "numberOfRows")
    return n if n < 1 << 31 else 0


def _row_rect(R: Runtime, table: int, row: int):
    heights = _row_heights(R, table, _rows(R, table))
    if not 0 <= row < len(heights):
        return (0.0, 0.0, 0.0, 0.0)
    width = view_width(R, table)
    return (0.0, sum(heights[:row]), width, heights[row])


def view_width(R: Runtime, obj: int) -> float:
    from .appkit import view
    return view(R, obj).frame[2]


def _columns(R: Runtime, table: int):
    out, x = [], 0.0
    for c in R.state.get(("table-columns", table), []):
        w = R.state.get(("props", c), {}).get("width")
        cw = (w[1] if w else 100.0) + _spacing(R, table)[0]
        out.append((x, cw))
        x += cw
    return out


@_new("NSTableView", "rowHeight")
def _table_row_height(R, obj, sel):
    R.ret_d(_row_height(R, obj))


@_new("NSTableView", "rowsInRect:")
def _table_rows_in_rect(R, obj, sel):
    top, height = R.d(1), R.d(3)
    heights = _row_heights(R, obj, _rows(R, obj))
    first, y, count = None, 0.0, 0
    for i, h in enumerate(heights):
        if y + h > top and y < top + height:
            if first is None:
                first = i
            count += 1
        y += h
    R.ret(first or 0)
    R.m.set_x(1, count)


@_new("NSTableView", "rectOfRow:")
def _table_rect_of_row(R, obj, sel):
    R.ret_d(*_row_rect(R, obj, R.x(2)))


@_new("NSTableView", "rectOfColumn:")
def _table_rect_of_column(R, obj, sel):
    cols = _columns(R, obj)
    i = R.x(2)
    if not 0 <= i < len(cols):
        return R.ret_d(0.0, 0.0, 0.0, 0.0)
    total = sum(_row_heights(R, obj, _rows(R, obj)))
    R.ret_d(cols[i][0], 0.0, cols[i][1], total)


@_new("NSTableView", "frameOfCellAtColumn:row:")
def _table_cell_frame(R, obj, sel):
    cols = _columns(R, obj)
    _x, ry, _w, rh = _row_rect(R, obj, R.x(3))
    c = R.x(2)
    if not 0 <= c < len(cols) or not rh:
        return R.ret_d(0.0, 0.0, 0.0, 0.0)
    sx, sy = _spacing(R, obj)
    R.ret_d(cols[c][0] + sx / 2, ry + sy / 2, cols[c][1] - sx, rh - sy)


@_new("NSTableView", "rowAtPoint:")
def _table_row_at(R, obj, sel):
    y, acc = R.d(1), 0.0
    for i, h in enumerate(_row_heights(R, obj, _rows(R, obj))):
        if acc <= y < acc + h:
            return R.ret(i)
        acc += h
    R.ret(NOT_FOUND)


@_new("NSTableView", "columnAtPoint:")
def _table_column_at(R, obj, sel):
    x = R.d(0)
    for i, (cx, cw) in enumerate(_columns(R, obj)):
        if cx <= x < cx + cw:
            return R.ret(i)
    R.ret(NOT_FOUND)


@_new("NSTableView", "columnIndexesInRect:")
def _table_columns_in_rect(R, obj, sel):
    from .foundation_collections import new_index_set
    x, w = R.d(0), R.d(2)
    R.ret(new_index_set(R, [i for i, (cx, cw) in enumerate(_columns(R, obj)) if cx + cw > x and cx < x + w]))


@_new("NSTableView", "columnWithIdentifier:")
def _table_column_index(R, obj, sel):
    want = py_str(R, R.x(2)) if R.x(2) else ""
    for i, c in enumerate(R.state.get(("table-columns", obj), [])):
        ident = R.state.get(("props", c), {}).get("identifier")
        if ident and ident[0] and py_str(R, ident[0]) == want:
            return R.ret(i)
    R.ret(NOT_FOUND)


@_new("NSTableView", "numberOfSelectedRows", "numberOfSelectedColumns")
def _table_selected_count(R, obj, sel):
    from .foundation_collections import _indexes
    key = "selectedRowIndexes" if "Rows" in sel else "selectedColumnIndexes"
    R.ret(len(_indexes(R, R.send(obj, key))))


@_new("NSTableView", "isRowSelected:", "isColumnSelected:")
def _table_is_selected(R, obj, sel):
    from .foundation_collections import _indexes
    key = "selectedRowIndexes" if "Row" in sel else "selectedColumnIndexes"
    R.ret(1 if R.x(2) in _indexes(R, R.send(obj, key)) else 0)


# ======================================================================= animator proxies, sizing

@_new("NSView", "animator")
def _view_animator(R, obj, sel):
    R.ret(obj)                             # changes apply at once (no animation)


@_new("NSWindow", "animator")
def _window_animator(R, obj, sel):
    R.ret(obj)


@_new("NSLayoutConstraint", "animator")
def _constraint_animator(R, obj, sel):
    R.ret(obj)


@_new("NSView", "invalidateIntrinsicContentSize")
def _view_invalidate_intrinsic(R, obj, sel):
    from .appkit import view
    v = view(R, obj)
    w = v.window
    if w:
        R.state[("needs-layout", w)] = True


@_new("NSButton", "keyEquivalent")
def _button_key_equivalent(R, obj, sel):
    v = R.state.get(("props", obj), {}).get("keyEquivalent")
    R.ret(v[0] if v else new_string(R, ""))


@_new("NSButton", "keyEquivalentModifierMask")
def _button_key_mask(R, obj, sel):
    k = R.state.get(("props", obj), {}).get("keyEquivalent")
    plain = not k or not k[0] or py_str(R, k[0]) in ("\r", "\x1b")
    R.ret(bag_value(R, obj, "keyEquivalentModifierMask", 0 if plain else 1 << 20))


@_new("NSControl", "sendActionOn:")
def _control_send_action_on(R, obj, sel):
    old = bag_value(R, obj, "sendActionMask", 1 << 1)
    R.state.setdefault(("props", obj), {})["sendActionMask"] = (R.x(2), 0.0)
    R.ret(old)


def attributed_size(R: Runtime, obj: int, width: float = 0.0):
    """(width, height) of an attributed string drawn with its fonts, wrapped at width when it is > 0."""
    from .coregraphics import _measure, _runs
    lines, cur_w, cur_h, total_h, max_w = [], 0.0, 0.0, 0.0, 0.0
    for text, font, _color in _runs(R, obj):
        size = font[0] if font else 13.0
        parts = text.split("\n")
        for i, part in enumerate(parts):
            if i:
                total_h += cur_h or size * 1.25
                max_w = max(max_w, cur_w)
                cur_w, cur_h = 0.0, 0.0
            w = _measure(R, part, font)
            if width > 0 and cur_w + w > width and w > 0:
                n = int((cur_w + w) // width)
                total_h += (cur_h or size * 1.25) * n
                cur_w = (cur_w + w) % width
                max_w = width
            else:
                cur_w += w
            cur_h = max(cur_h, size * 1.25)
    lines.append(cur_w)
    max_w = max(max_w, cur_w)
    return max_w, total_h + cur_h


@_new("NSAttributedString", "size")
def _attr_size(R, obj, sel):
    R.ret_d(*attributed_size(R, obj))


@_new("NSAttributedString", "boundingRectWithSize:options:", "boundingRectWithSize:options:context:")
def _attr_bounding(R, obj, sel):
    wrap = bool(R.x(2) & 1)               # NSStringDrawingUsesLineFragmentOrigin: multi-line layout
    w, h = attributed_size(R, obj, R.d(0) if wrap else 0.0)
    R.ret_d(0.0, 0.0, w, h)


@_new("NSString", "boundingRectWithSize:options:attributes:", "boundingRectWithSize:options:attributes:context:")
def _str_bounding(R, obj, sel):
    attr = R.send(R.alloc(R.host("NSAttributedString")), "initWithString:attributes:", obj, R.x(3))
    wrap = bool(R.x(2) & 1)
    w, h = attributed_size(R, attr, R.d(0) if wrap else 0.0)
    R.ret_d(0.0, 0.0, w, h)


# ======================================================================= windows on screen, color panel and lists

host_class("NSColorList", "NSObject")


@_new("NSWindow", "occlusionState")
def _window_occlusion(R, obj, sel):
    R.ret(2 if R.send(obj, "isVisible") & 0xFF else 0)      # NSWindowOcclusionStateVisible


@_new("NSWindow", "convertRectToScreen:", "convertRectFromScreen:")
def _window_convert_rect(R, obj, sel):
    x, y, w, h = (R.d(i) for i in range(4))
    fx, fy = appkit.window(R, obj).frame[:2]
    s = 1 if "To" in sel else -1
    R.ret_d(x + s * fx, y + s * fy, w, h)


@_new("NSWindow", "convertPointToScreen:", "convertPointFromScreen:", "convertBaseToScreen:", "convertScreenToBase:")
def _window_convert_point(R, obj, sel):
    fx, fy = appkit.window(R, obj).frame[:2]
    s = 1 if sel in ("convertPointToScreen:", "convertBaseToScreen:") else -1
    R.ret_d(R.d(0) + s * fx, R.d(1) + s * fy)


@_new("NSBezierPath", "CGPath")
def _bezier_cgpath(R, obj, sel):
    from . import coregraphics as cg

    path, data = appkit._path(R, obj), cg.PathData()
    for part in path.parts:
        if part[0] == "poly":
            data.subpaths.append((list(part[1]), bool(part[2])))
        elif part[0] == "oval":
            data.subpaths.append((cg._ellipse_points(*part[1]), True))
        elif part[0] == "round":
            (x, y, w, h), rx, ry = part[1], min(part[2], part[1][2] / 2), min(part[3], part[1][3] / 2)
            pts = []
            for cx, cy, a in ((x + w - rx, y + ry, -90), (x + w - rx, y + h - ry, 0),
                              (x + rx, y + h - ry, 90), (x + rx, y + ry, 180)):
                pts += [(cx + rx * math.cos(math.radians(a + 11.25 * i)),
                         cy + ry * math.sin(math.radians(a + 11.25 * i))) for i in range(9)]
            data.subpaths.append((pts, True))
        else:
            data.subpaths.append((cg._rect_points(*part[1]), True))
    data.current = list(path.current)
    R.ret(cg._new_path(R, data))


@_cls_new("NSColorPanel", "sharedColorPanel")
def _color_panel(R, cls, sel):
    if "color-panel" not in R.data_cells:
        R.data_cells["color-panel"] = R.send(R.alloc(R.by_addr[cls]), "init")
    R.ret(R.data_cells["color-panel"])


@_cls_new("NSColorPanel", "sharedColorPanelExists")
def _color_panel_exists(R, cls, sel):
    R.ret(1 if "color-panel" in R.data_cells else 0)


@_new("NSColorPanel", "color")
def _color_panel_color(R, obj, sel):
    R.ret(bag_value(R, obj, "color") or R.send(R.host("NSColor").addr, "whiteColor"))


@_new("NSColorPanel", "attachColorList:", "detachColorList:")
def _color_panel_list(R, obj, sel):
    pass


def _color_list(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("color-list", obj), {"name": "", "colors": {}})


@_new("NSColorList", "initWithName:", "initWithName:fromFile:")
def _color_list_init(R, obj, sel):
    _color_list(R, obj)["name"] = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(obj)


@_new("NSColorList", "name")
def _color_list_name(R, obj, sel):
    R.ret(new_string(R, _color_list(R, obj)["name"]))


@_new("NSColorList", "allKeys")
def _color_list_keys(R, obj, sel):
    from .foundation import new_array
    R.ret(new_array(R, [new_string(R, k) for k in _color_list(R, obj)["colors"]]))


@_new("NSColorList", "colorWithKey:")
def _color_list_get(R, obj, sel):
    R.ret(_color_list(R, obj)["colors"].get(py_str(R, R.x(2)), 0))


@_new("NSColorList", "setColor:forKey:", "insertColor:key:atIndex:")
def _color_list_set(R, obj, sel):
    colors, key = _color_list(R, obj)["colors"], py_str(R, R.x(3))
    if sel.startswith("insert"):
        items = [(k, v) for k, v in colors.items() if k != key]
        items.insert(min(R.x(4), len(items)), (key, R.x(2)))
        colors.clear()
        colors.update(items)
    else:
        colors[key] = R.x(2)


@_new("NSColorList", "removeColorWithKey:")
def _color_list_remove(R, obj, sel):
    _color_list(R, obj)["colors"].pop(py_str(R, R.x(2)), None)

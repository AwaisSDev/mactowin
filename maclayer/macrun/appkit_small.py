"""Single methods of AppKit classes: convenience constructors, simple questions, and calls that pass on."""

from __future__ import annotations

from typing import Tuple

from . import appkit
from .appkit import _item, _menu, gui, view
from .appkit_extras import APPKIT_MODULES, _new, bag_value
from .foundation import new_array, new_string, py_str
from .foundation_collections import _items
from .objc import _HOST_METHODS, Runtime, classmethod_, host_class, method

APPKIT_MODULES.add("appkit_small")
host_class("NSAccessibilityElement", "NSObject")


def _bag(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("props", obj), {})


def _make(R: Runtime, cls: int, w: float = 100.0, h: float = 24.0) -> int:
    return R.send(R.send(cls, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, w, h))


def _fit(R: Runtime, obj: int) -> None:
    from .autolayout import intrinsic_size

    w, h = intrinsic_size(R, view(R, obj))
    x, y, ow, oh = view(R, obj).frame
    view(R, obj).frame = (x, y, w if w > 0 else ow, h if h > 0 else oh)


# ======================================================================= constructors

@classmethod_("NSButton", "buttonWithImage:target:action:", "buttonWithTitle:image:target:action:")
def _button_with(R, cls, sel):
    titled = sel.startswith("buttonWithTitle")
    title, image, target, action = (R.x(2), R.x(3), R.x(4), R.x(5)) if titled else (0, R.x(2), R.x(3), R.x(4))
    obj = _make(R, cls)
    R.send(obj, "setTitle:", title or new_string(R, ""))
    R.send(obj, "setImage:", image)
    R.send(obj, "setImagePosition:", 2 if titled else 1)      # image left of the text, or alone
    R.send(obj, "setTarget:", target)
    R.send(obj, "setAction:", action)
    _fit(R, obj)
    R.ret(obj)


@classmethod_("NSSegmentedControl", "segmentedControlWithImages:trackingMode:target:action:",
              "segmentedControlWithLabels:trackingMode:target:action:")
def _segmented_with(R, cls, sel):
    given, mode, target, action = _items(R, R.x(2)), R.x(3), R.x(4), R.x(5)
    obj = _make(R, cls, 40.0 * max(1, len(given)))
    R.send(obj, "setSegmentCount:", len(given))
    for i, what in enumerate(given):
        R.send(obj, "setImage:forSegment:" if "Images" in sel else "setLabel:forSegment:", what, i)
    R.send(obj, "setTrackingMode:", mode)
    R.send(obj, "setTarget:", target)
    R.send(obj, "setAction:", action)
    R.ret(obj)


@classmethod_("NSSlider", "sliderWithValue:minValue:maxValue:target:action:", "sliderWithTarget:action:")
def _slider_with(R, cls, sel):
    values, (target, action) = (R.d(0), R.d(1), R.d(2)), (R.x(2), R.x(3))
    obj = _make(R, cls, 100.0, 21.0)
    if sel.startswith("sliderWithValue"):
        R.send(obj, "setMinValue:", fargs=(values[1],))
        R.send(obj, "setMaxValue:", fargs=(values[2],))
        R.send(obj, "setDoubleValue:", fargs=(values[0],))
    R.send(obj, "setTarget:", target)
    R.send(obj, "setAction:", action)
    R.ret(obj)


@classmethod_("NSImageView", "imageViewWithImage:")
def _image_view_with(R, cls, sel):
    image = R.x(2)
    size = R.send(image, "size", full=True)[2][:2] if image else (0.0, 0.0)
    obj = _make(R, cls, *size)
    R.send(obj, "setImage:", image)
    R.ret(obj)


@classmethod_("NSTextView", "scrollableTextView", "scrollableDocumentContentTextView", "scrollablePlainDocumentContentTextView")
def _scrollable_text(R, cls, sel):
    scroll = _make(R, R.host("NSScrollView").addr, 300.0, 200.0)
    R.send(scroll, "setHasVerticalScroller:", 1)
    text = _make(R, cls, 285.0, 200.0)
    R.send(text, "setAutoresizingMask:", 2)
    R.send(text, "setVerticallyResizable:", 1)
    R.send(text, "setMaxSize:", fargs=(1e7, 1e7))
    if "Plain" in sel:
        R.send(text, "setRichText:", 0)
    R.send(scroll, "setDocumentView:", text)
    R.ret(scroll)


# ======================================================================= views

@method("NSView", "replaceSubview:with:")
def _replace(R, obj, sel):
    old, new = R.x(2), R.x(3)
    subviews = view(R, obj).subviews
    if old not in subviews:
        return
    at = subviews.index(old)
    R.send(old, "removeFromSuperview")
    if not new:
        return
    R.send(obj, "addSubview:", new)
    subviews = view(R, obj).subviews
    if new in subviews:
        subviews.remove(new)
        subviews.insert(at, new)


@method("NSView", "setSubviews:")
def _set_subviews(R, obj, sel):
    """Exactly these, in this order: what is not among them leaves, what is new comes in, the others only change places."""
    wanted = list(dict.fromkeys(_items(R, R.x(2))))
    for old in list(view(R, obj).subviews):
        if old not in wanted:
            R.send(old, "removeFromSuperview")
    for new in wanted:
        if new not in view(R, obj).subviews:
            R.send(obj, "addSubview:", new)
    order = {v: i for i, v in enumerate(wanted)}
    view(R, obj).subviews.sort(key=lambda v: order.get(v, len(order)))
    R.send(obj, "setNeedsDisplay:", 1)


@method("NSView", "isHiddenOrHasHiddenAncestor")
def _hidden_above(R, obj, sel):
    v = view(R, obj)
    while not v.hidden and v.superview:
        v = view(R, v.superview)
    R.ret(int(v.hidden))


@method("NSView", "removeFromSuperviewWithoutNeedingDisplay")
def _remove_quietly(R, obj, sel):
    R.send(obj, "removeFromSuperview")


@method("NSView", "isInFullScreenMode", "enclosingMenuItem")
def _full_screen(R, obj, sel):
    R.ret(0)


@method("NSView", "safeAreaInsets")
def _safe_area(R, obj, sel):
    R.ret_d(*safe_insets(R, view(R, obj)))


def safe_insets(R: Runtime, v) -> Tuple[float, float, float, float]:
    """(top, left, bottom, right): what the program added to this view, and as much of what it added to those around it as reaches here."""
    top, left, bottom, right = R.state.get(("safe-area", v.obj), (0.0,) * 4)
    if v.superview and R.data_cells.get("safe-areas"):
        s = view(R, v.superview)
        t, l, b, r = safe_insets(R, s)
        if t or l or b or r:
            x, y, w, h = v.frame
            under, over = y, s.frame[3] - y - h
            if s.flipped:
                under, over = over, under
            top, left = top + max(0.0, t - over), left + max(0.0, l - x)
            bottom, right = bottom + max(0.0, b - under), right + max(0.0, r - (s.frame[2] - x - w))
    return top, left, bottom, right


@method("NSView", "additionalSafeAreaInsets")
def _added_safe_area(R, obj, sel):
    R.ret_d(*R.state.get(("safe-area", obj), (0.0,) * 4))


@method("NSView", "setAdditionalSafeAreaInsets:")
def _add_safe_area(R, obj, sel):
    from .autolayout import request_layout

    R.state[("safe-area", obj)] = tuple(R.d(i) for i in range(4))
    R.data_cells.setdefault("safe-areas", set()).add(("safe-area", obj))
    request_layout(R)


@method("NSView", "safeAreaRect")
def _safe_rect(R, obj, sel):
    v = view(R, obj)
    top, left, bottom, right = safe_insets(R, v)
    x, y = v.origin
    R.ret_d(x + left, y + (top if v.flipped else bottom), max(0.0, v.frame[2] - left - right), max(0.0, v.frame[3] - top - bottom))


@method("NSView", "gestureRecognizers")
def _gestures(R, obj, sel):
    R.ret(new_array(R, list(R.state.get(("gestures", obj), []))))


# ======================================================================= segments

@method("NSSegmentedControl", "selectSegmentWithTag:")
def _segment_with_tag(R, obj, sel):
    tag = R.x(2)
    for i in range(R.send(obj, "segmentCount")):
        if R.send(obj, "tagForSegment:", i) == tag:
            R.send(obj, "setSelectedSegment:", i)
            return R.ret(1)
    R.ret(0)


# ======================================================================= windows and their controllers

@method("NSWindow", "animationResizeTime:")
def _resize_time(R, obj, sel):
    R.ret_d(0.0)                                          # windows change size at once here


@method("NSWindow", "hasShadow", "isOpaque")
def _window_yes(R, obj, sel):
    R.ret(bag_value(R, obj, "hasShadow" if sel == "hasShadow" else "opaque", 1) & 0xFF)


@method("NSWindow", "initialKeyView")
def _initial_key(R, obj, sel):
    R.ret(R.send(obj, "initialFirstResponder"))


@method("NSWindow", "defaultButtonCell")
def _default_button(R, obj, sel):
    R.ret(R.state.get(("default-button-cell", obj), 0))


@method("NSWindow", "setDefaultButtonCell:")
def _set_default_button(R, obj, sel):
    """The button that Return presses."""
    old, new = R.state.get(("default-button-cell", obj), 0), R.x(2)
    R.state[("default-button-cell", obj)] = new
    for cell, key in ((old, ""), (new, "\r")):
        button = R.send(cell, "controlView") if cell else 0
        if button and old != new:
            R.send(button, "setKeyEquivalent:", new_string(R, key))


@method("NSWindowController", "isWindowLoaded")
def _window_loaded(R, obj, sel):
    st = R.state.get(("wc", obj), {})
    R.ret(int(bool(st.get("window"))))


@classmethod_("NSScreen", "screensHaveSeparateSpaces")
def _spaces(R, cls, sel):
    R.ret(0)


# ======================================================================= editing that waits to be written back

@method("NSViewController", "commitEditing", "commitEditingAndReturnError:")
@method("NSView", "commitEditing", "commitEditingAndReturnError:")
def _commit(R, obj, sel):
    from .appkit_fields import session

    v = R.send(obj, "view") if R.is_kind(obj, "NSViewController") else obj
    win = view(R, v).window if v else 0
    if win and session(R, win) is not None:
        R.send(win, "makeFirstResponder:", 0)
    R.ret(1)


@method("NSViewController", "discardEditing", "objectDidBeginEditing:", "objectDidEndEditing:")
@method("NSView", "discardEditing")
def _discard(R, obj, sel):
    pass


@method("NSViewController", "commitEditingWithDelegate:didCommitSelector:contextInfo:")
def _commit_told(R, obj, sel):
    delegate, action, context = R.x(2), R.x(3), R.x(4)
    ok = R.send(obj, "commitEditing") & 0xFF
    if delegate and action:
        R.send(delegate, R.sel_name(action), obj, ok, context)


# ======================================================================= errors shown to the user

def show_error(R: Runtime, error: int) -> int:
    """The index of the recovery option that was chosen."""
    def text(sel):
        v = R.send(error, sel) if error and R.responds(error, sel) else 0
        return py_str(R, v) if v else ""
    options = R.send(error, "localizedRecoveryOptions") if error else 0
    return gui(R).message_box(text("localizedDescription"), text("localizedRecoverySuggestion"),
                              [py_str(R, o) for o in _items(R, options)] if options else ["OK"])


@method("NSResponder", "presentError:")
def _present_error(R, obj, sel):
    error = R.x(2)
    if R.responds(obj, "willPresentError:"):
        error = R.send(obj, "willPresentError:", error) or error
    app = appkit.app_state(R)
    if app.delegate and R.responds(app.delegate, "application:willPresentError:"):
        error = R.send(app.delegate, "application:willPresentError:", app.app, error) or error
    chosen = show_error(R, error)
    recovery = R.send(error, "recoveryAttempter") if error and R.responds(error, "recoveryAttempter") else 0
    R.ret(R.send(recovery, "attemptRecoveryFromError:optionIndex:", error, chosen) & 0xFF if recovery else 0)


@method("NSResponder", "presentError:modalForWindow:delegate:didPresentSelector:contextInfo:")
def _present_error_told(R, obj, sel):
    error, delegate, action, context = R.x(2), R.x(4), R.x(5), R.x(6)
    ok = R.send(obj, "presentError:", error) & 0xFF
    if delegate and action:
        R.send(delegate, R.sel_name(action), ok, context)


@method("NSResponder", "willPresentError:")
def _will_present(R, obj, sel):
    R.ret(R.x(2))


# ======================================================================= menu items

@method("NSMenuItem", "enclosingMenuItem", "parentItem")
def _parent_item(R, obj, sel):
    menu = appkit.menu_of(R, obj)
    R.ret(next((i for m in R.data_cells.get("menus", []) for i in _menu(R, m).items if menu and _item(R, i).submenu == menu),
               0))


@method("NSMenuItem", "indentationLevel", "isAlternate", "onStateImage", "offStateImage", "mixedStateImage")
def _item_look(R, obj, sel):
    R.ret(bag_value(R, obj, "alternate" if sel == "isAlternate" else sel))


@method("NSMenuItem", "setIndentationLevel:")
def _item_indent(R, obj, sel):
    _bag(R, obj)["indentationLevel"] = (min(15, R.x(2)), 0.0)


@classmethod_("NSMenuItem", "sectionHeaderWithTitle:")
def _section_header(R, cls, sel):
    item = R.send(R.send(cls, "alloc"), "initWithTitle:action:keyEquivalent:", R.x(2), 0, new_string(R, ""))
    R.send(item, "setEnabled:", 0)
    R.ret(item)


@method("NSMenu", "isAttached", "minimumWidth", "highlightedItem")
def _menu_zero(R, obj, sel):
    R.ret(0)
    R.ret_d(0.0)


# ======================================================================= colours

@method("NSColor", "getWhite:alpha:")
def _get_white(R, obj, sel):
    import struct

    r, g, b, a = R.state.get(obj, (0.0, 0.0, 0.0, 1.0))
    for at, value in ((R.x(2), 0.299 * r + 0.587 * g + 0.114 * b if (r, g) != (g, b) else r), (R.x(3), a)):
        if at:
            R.m.write(at, struct.pack("<d", value))


@classmethod_("NSColor", "colorWithDeviceCyan:magenta:yellow:black:alpha:", "colorWithGenericGamma22White:alpha:")
def _device_cmyk(R, cls, sel):
    if sel.startswith("colorWithGeneric"):
        w, a = R.d(0), R.d(1)
        return R.ret(appkit._color(R, (w, w, w, a)))
    c, m, y, k, a = (R.d(i) for i in range(5))
    R.ret(appkit._color(R, tuple((1 - x) * (1 - k) for x in (c, m, y)) + (a,)))


# ======================================================================= NSFileManager, NSString paths

@method("NSString", "getFileSystemRepresentation:maxLength:")
def _file_representation(R, obj, sel):
    out, room = R.x(2), R.x(3)
    raw = py_str(R, obj).encode("utf-8", "surrogatepass") + b"\0"
    if len(raw) > room or not out:
        return R.ret(0)
    R.m.write(out, raw)
    R.ret(1)


@classmethod_("NSJSONSerialization", "JSONObjectWithStream:options:error:")
def _json_stream(R, cls, sel):
    stream, options, error = R.x(2), R.x(3), R.x(4)
    from .foundation_extras import new_data

    buffer, chunks = R.m.libc.malloc_(65536), []
    while True:
        n = R.send(stream, "read:maxLength:", buffer, 65536)
        if not 0 < n <= 65536:
            break
        chunks.append(bytes(R.m.read(buffer, n)))
    R.m.libc.free_(buffer)
    R.ret(R.send(cls, "JSONObjectWithData:options:error:", new_data(R, b"".join(chunks)), options, error))


def _opens(R: Runtime, scheme: str) -> bool:
    from .foundation import info_plist

    return any(scheme.lower() in [str(s).lower() for s in t.get("CFBundleURLSchemes") or []]
               for t in info_plist(R).get("CFBundleURLTypes") or [] if isinstance(t, dict))


@method("NSWorkspace", "URLsForApplicationsToOpenURL:")
def _apps_for_url(R, obj, sel):
    """Of the Mac programs that open a link, this one is all there is."""
    scheme = R.send(R.x(2), "scheme") if R.x(2) else 0
    mine = scheme and _opens(R, py_str(R, scheme))
    R.ret(new_array(R, [R.send(R.send(R.host("NSBundle").addr, "mainBundle"), "bundleURL")] if mine else []))


@method("NSWorkspace", "type:conformsToType:")
def _conforms(R, obj, sel):
    from .uniform_types import conforms

    R.ret(int(bool(R.x(2) and R.x(3) and conforms(py_str(R, R.x(2)), py_str(R, R.x(3))))))


@method("NSBundle", "executableURL")
def _executable_url(R, obj, sel):
    from .foundation_extras import file_url, new_url

    path = R.send(obj, "executablePath")
    R.ret(new_url(R, file_url(py_str(R, path))) if path else 0)


@method("NSWorkspace", "URLForApplicationToOpenContentType:", "URLsForApplicationsToOpenContentType:")
def _app_for_type(R, obj, sel):
    R.ret(new_array(R, []) if sel.startswith("URLs") else 0)


@method("NSWorkspace", "setDefaultApplicationAtURL:toOpenURLsWithScheme:completionHandler:",
        "setDefaultApplicationAtURL:toOpenContentType:completionHandler:")
def _set_default_app(R, obj, sel):
    from .dispatch import later
    from .objc import call_block

    if R.x(4):                                            # Windows keeps that choice to the user
        block = R.m.call(R.m.stub_for("__Block_copy"), R.x(4))
        later(R, 0.0, lambda: call_block(R, block, 0))


@method("NSBundle", "pathForResource:ofType:inDirectory:forLocalization:")
def _localized_path(R, obj, sel):
    name, kind, where, language = R.x(2), R.x(3), R.x(4), R.x(5)
    base = f"{py_str(R, where)}/" if where else ""
    lproj = new_string(R, f"{base}{py_str(R, language)}.lproj") if language else where
    R.ret(R.send(obj, "pathForResource:ofType:inDirectory:", name, kind, lproj))


# ======================================================================= getters of what programs only set

@method("NSTableView", "selectionHighlightStyle")
def _highlight_style(R, obj, sel):
    R.ret(bag_value(R, obj, "selectionHighlightStyle"))


@method("NSColorPanel", "accessoryView")
def _color_accessory(R, obj, sel):
    R.ret(bag_value(R, obj, "accessoryView"))


@method("NSView", "accessibilityChildren", "accessibilityParent", "accessibilityLabel", "accessibilityValue")
def _accessibility(R, obj, sel):
    v = view(R, obj)
    if sel == "accessibilityChildren":
        if R.is_kind(obj, "NSSegmentedControl"):          # one element for each segment
            made = R.state.setdefault(("segment-elements", obj), [])
            while len(made) < R.send(obj, "segmentCount"):
                made.append(R.send(R.send(R.host("NSAccessibilityElement").addr, "alloc"), "init"))
            return R.ret(new_array(R, list(made)))
        return R.ret(new_array(R, list(v.subviews)))
    if sel == "accessibilityParent":
        return R.ret(v.superview or v.window)
    R.ret(bag_value(R, obj, sel) or (new_string(R, v.text) if v.text else 0))


_ELEMENT = ("accessibilityLabel", "accessibilityRole", "accessibilityParent", "accessibilityChildren", "accessibilityValue",
            "accessibilityTitle", "accessibilityHelp", "accessibilityIdentifier", "accessibilityRoleDescription",
            "accessibilityWindow", "accessibilityTopLevelUIElement", "isAccessibilityElement", "isAccessibilityEnabled",
            "isAccessibilityFocused", "accessibilitySubrole")


@method("NSAccessibilityElement", *_ELEMENT)
def _element_get(R, obj, sel):
    R.ret(bag_value(R, obj, sel[2].lower() + sel[3:] if sel.startswith("is") else sel, int(sel.startswith("is"))))


_MORE = ("accessibilityLabel", "accessibilityRole", "accessibilitySubrole", "accessibilityTitle", "accessibilityHelp",
         "accessibilityIdentifier", "accessibilityRoleDescription", "accessibilityValue", "accessibilityValueDescription",
         "accessibilityPlaceholderValue", "accessibilityURL", "accessibilityWindow", "accessibilityTopLevelUIElement", "accessibilityParent",
         "accessibilityChildren", "accessibilitySelectedChildren", "accessibilityVisibleChildren", "accessibilityRows", "accessibilityColumns",
         "accessibilitySelectedRows", "accessibilityTitleUIElement", "accessibilityLinkedUIElements", "accessibilityCustomActions",
         "accessibilitySortDirection", "accessibilityOrientation", "accessibilityIndex", "accessibilityNumberOfCharacters",
         "accessibilitySelectedText", "accessibilityFocusedUIElement", "accessibilityWarningValue", "accessibilityCriticalValue",
         "accessibilityMinValue", "accessibilityMaxValue", "accessibilityApplicationFocusedUIElement", "accessibilityFocusedWindow",
         "accessibilityMainWindow", "accessibilityDocument", "accessibilityCustomRotors", "accessibilityAttributedUserInputLabels",
         "accessibilityUserInputLabels", "isAccessibilityElement", "isAccessibilityEnabled", "isAccessibilityFocused",
         "isAccessibilitySelected", "isAccessibilityExpanded", "isAccessibilityHidden", "isAccessibilityModal", "isAccessibilityMinimized",
         "isAccessibilityMain", "isAccessibilityDisclosed", "isAccessibilityEdited", "isAccessibilityRequired",
         "isAccessibilityAlternateUIVisible", "isAccessibilityProtectedContent", "isAccessibilityFrontmost", "isAccessibilityOrderedByRow")
_ROLES = {"button": "AXButton", "checkbox": "AXCheckBox", "radio": "AXRadioButton", "label": "AXStaticText", "field": "AXTextField",
          "textview": "AXTextArea", "popup": "AXPopUpButton", "slider": "AXSlider", "image": "AXImage", "table": "AXTable",
          "scroll": "AXScrollArea", "scroller": "AXScrollBar", "segmented": "AXRadioGroup", "progress": "AXProgressIndicator",
          "collection": "AXGrid"}


def _accessible(R, obj, sel):
    """What a program set, or what follows from the thing itself."""
    name = sel[2].lower() + sel[3:] if sel.startswith("is") else sel
    if name in R.state.get(("props", obj), {}):
        return R.ret(bag_value(R, obj, name))
    kinds = {"NSWindow": "AXWindow", "NSMenuItem": "AXMenuItem", "NSMenu": "AXMenu", "NSApplication": "AXApplication"}
    if sel == "accessibilityRole":
        role = next((r for k, r in kinds.items() if R.is_kind(obj, k)), "")
        return R.ret(new_string(R, role or (_ROLES.get(view(R, obj).kind, "AXGroup") if R.is_kind(obj, "NSView") else "AXUnknown")))
    if sel == "accessibilityTitle" and R.responds(obj, "title"):
        return R.ret(R.send(obj, "title"))
    if sel in ("accessibilityHelp", "accessibilityIdentifier") and R.responds(obj, "toolTip" if sel.endswith("Help") else "identifier"):
        return R.ret(R.send(obj, "toolTip" if sel.endswith("Help") else "identifier"))
    if sel in ("accessibilityWindow", "accessibilityTopLevelUIElement") and R.is_kind(obj, "NSView"):
        return R.ret(view(R, obj).window)
    if sel == "isAccessibilityEnabled":
        return R.ret(R.send(obj, "isEnabled") if R.responds(obj, "isEnabled") else 1)
    if sel == "isAccessibilityElement":
        return R.ret(int(not R.is_kind(obj, "NSView") or view(R, obj).kind in _ROLES))
    R.ret(0)


for _c in ("NSView", "NSWindow", "NSMenuItem", "NSMenu", "NSCell", "NSApplication", "NSPopover", "NSToolbarItem", "NSDrawer"):
    _there = _HOST_METHODS.get((_c, False), {})
    method(_c, *(s for s in _MORE if s not in _there))(_accessible)


@method("NSAccessibilityElement", "accessibilityFrame", "accessibilityFrameInParentSpace")
def _element_frame(R, obj, sel):
    R.ret_d(*R.state.get(("accessibility-frame", obj), (0.0,) * 4))


@method("NSAccessibilityElement", "setAccessibilityFrame:", "setAccessibilityFrameInParentSpace:")
def _element_set_frame(R, obj, sel):
    R.state[("accessibility-frame", obj)] = tuple(R.d(i) for i in range(4))


@classmethod_("NSAccessibilityElement", "accessibilityElementWithRole:frame:label:parent:")
def _element_with(R, cls, sel):
    obj, frame = R.alloc(R.by_addr[cls]), tuple(R.d(i) for i in range(4))
    R.state[("accessibility-frame", obj)] = frame
    _bag(R, obj).update(accessibilityRole=(R.x(2), 0.0), accessibilityLabel=(R.x(3), 0.0), accessibilityParent=(R.x(4), 0.0))
    R.ret(obj)


# ======================================================================= the dock tile

@method("NSDockTile", "contentView", "badgeLabel", "owner", "showsApplicationBadge")
def _tile_get(R, obj, sel):
    if sel == "owner":
        return R.ret(appkit.app_state(R).app)
    R.ret(R.state.get(("tile", obj), {}).get(sel, int(sel == "showsApplicationBadge")))


@method("NSDockTile", "setBadgeLabel:", "setContentView:", "setShowsApplicationBadge:")
def _tile_set(R, obj, sel):
    key = sel[3].lower() + sel[4:-1]
    R.state.setdefault(("tile", obj), {})[key] = R.x(2) & 0xFF if key.startswith("shows") else R.x(2)


@method("NSDockTile", "display")
def _tile_display(R, obj, sel):
    pass                                                  # (Windows' taskbar shows the program's icon)


@method("NSDockTile", "size")
def _tile_size(R, obj, sel):
    R.ret_d(128.0, 128.0)


@method("NSViewController", "representedObject")
def _represented(R, obj, sel):
    R.ret(R.state.get(("represented", obj), 0))


@method("NSViewController", "setRepresentedObject:")
def _set_represented(R, obj, sel):
    value, key = R.x(2), new_string(R, "representedObject")
    R.send(obj, "willChangeValueForKey:", key)
    R.state[("represented", obj)] = value
    R.send(obj, "didChangeValueForKey:", key)


@classmethod_("NSColor", "colorWithCatalogName:colorName:")
def _catalog_color(R, cls, sel):
    """The system's colours by name: each is also a method of NSColor."""
    name = py_str(R, R.x(3)) if R.x(3) else ""
    known = name.isidentifier() and name.endswith("Color") and R.responds(cls, name)
    R.ret(R.send(cls, name) if known and py_str(R, R.x(2)) == "System" else 0)


# ======================================================================= what bigger apps ask for as they start

@method("NSApplication", "shouldRestoreStateOnNextLaunch")
def _app_no(R, obj, sel):
    R.ret(0)


@classmethod_("NSFontManager", "setFontPanelFactory:", "setFontManagerFactory:")
def _font_factory(R, cls, sel):
    pass


@classmethod_("NSValue", "valueWithCATransform3D:")
def _value_transform3d(R, cls, sel):
    import struct

    values = struct.unpack("<16d", R.m.read(R.x(2), 128))
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = ("CATransform3D", values)
    R.ret(obj)


@method("NSValue", "CATransform3DValue")
def _value_get_transform3d(R, obj, sel):
    import struct

    R.m.write(R.x(8), struct.pack("<16d", *R.state[obj][1]))


@_new("NSResponder", "invalidateRestorableState", "encodeRestorableStateWithCoder:", "restoreStateWithCoder:", "encodeRestorableStateWithCoder:backgroundQueue:")
def _no_restoring(R, obj, sel):
    pass


def _by_default(cls: str, value: int, *selectors: str) -> None:
    """Properties a program may ask for before it has set them (setting is what the property bag of appkit_extras does)."""
    for name in selectors:
        @_new(cls, name)
        def get(R, obj, sel, value=value):
            R.ret(bag_value(R, obj, sel[2].lower() + sel[3:] if sel.startswith("is") else sel, value))


_by_default("NSWindow", 0, "titlebarSeparatorStyle", "toolbarStyle", "tabbingMode", "colorSpace", "sharingType", "occlusionStatus")


@method("NSView", "sortSubviewsUsingFunction:context:")
def _sort_subviews(R, obj, sel):
    """In the order a C function (view, view, context) wants: -1, 0 or 1."""
    from functools import cmp_to_key

    compare, context = R.x(2), R.x(3)
    v = view(R, obj)

    def order(a: int, b: int) -> int:
        r = R.m.call(compare, a, b, context) & 0xFFFFFFFFFFFFFFFF
        return r - (1 << 64) if r >> 63 else r
    v.subviews[:] = sorted(v.subviews, key=cmp_to_key(order))
    appkit._changed(R, v)

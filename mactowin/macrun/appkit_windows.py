"""Windows beyond their frame: which one is key and main, sheets, modal sessions, ordering and child
windows, style, and the notifications their delegates get."""

from __future__ import annotations

from typing import List, Optional

from . import appkit
from .appkit import app_state, gui, view, window
from .appkit_extras import bag_value
from .foundation import new_array, new_string, post_notification
from .foundation_collections import _cls_new, _new
from .objc import Runtime, call_block, method

STOP, ABORT, CONTINUE = -1000, -1001, -1002       # NSModalResponse


def notify(R: Runtime, win: int, name: str, delegate_sel: str) -> None:
    """Tell a window's delegate and everyone observing."""
    if delegate_sel:
        d = window(R, win).delegate
        if d and R.responds(d, delegate_sel):
            note = R.alloc(R.host("NSNotification"))
            R.state[note] = (new_string(R, name), win, 0)
            R.send(d, delegate_sel, note)
    post_notification(R, name, win)


def _can_be(R: Runtime, win: int, what: str) -> bool:
    return bool(R.send(win, what) & 0xFF)


def make_key(R: Runtime, win: int) -> None:
    """win becomes the key window (and the main one, if it can be): it goes last in the window list."""
    st = app_state(R)
    old, old_main = R.data_cells.get("key-window", 0), R.data_cells.get("main-window", 0)
    if win in st.windows:
        st.windows.remove(win)
        st.windows.append(win)
    if win != old and _can_be(R, win, "canBecomeKeyWindow"):
        R.data_cells["key-window"] = win
        if old and not window(R, old).closed:
            R.send(old, "resignKeyWindow")
        R.send(win, "becomeKeyWindow")
    if win != old_main and _can_be(R, win, "canBecomeMainWindow"):
        R.data_cells["main-window"] = win
        if old_main and not window(R, old_main).closed:
            R.send(old_main, "resignMainWindow")
        R.send(win, "becomeMainWindow")


@method("NSWindow", "becomeKeyWindow")
def _win_become_key(R, obj, sel):
    notify(R, obj, "NSWindowDidBecomeKeyNotification", "windowDidBecomeKey:")


@method("NSWindow", "resignKeyWindow")
def _win_resign_key(R, obj, sel):
    notify(R, obj, "NSWindowDidResignKeyNotification", "windowDidResignKey:")


@method("NSWindow", "becomeMainWindow")
def _win_become_main(R, obj, sel):
    notify(R, obj, "NSWindowDidBecomeMainNotification", "windowDidBecomeMain:")


@method("NSWindow", "resignMainWindow")
def _win_resign_main(R, obj, sel):
    notify(R, obj, "NSWindowDidResignMainNotification", "windowDidResignMain:")


@method("NSWindow", "canBecomeKeyWindow")
def _win_can_key(R, obj, sel):
    R.ret(1 if R.send(obj, "styleMask") & 9 or R.is_kind(obj, "NSPanel") else 0)     # titled or resizable


@method("NSWindow", "canBecomeMainWindow")
def _win_can_main(R, obj, sel):
    R.ret(1 if window(R, obj).style & 9 and not R.is_kind(obj, "NSPanel") else 0)


@method("NSWindow", "isKeyWindow")
def _win_is_key(R, obj, sel):
    R.ret(1 if appkit.key_window(R) == obj else 0)


@method("NSWindow", "isMainWindow")
def _win_is_main(R, obj, sel):
    R.ret(1 if R.data_cells.get("main-window", 0) == obj and window(R, obj).visible else 0)


def show(R: Runtime, win: int, key: bool, front: bool = True) -> None:
    from .autolayout import layout_window

    w = window(R, win)
    first = not w.visible
    w.visible, w.closed = True, False
    st = app_state(R)
    if win not in st.windows:
        st.windows.append(win)
    elif not key and front and st.windows[-1] != win:
        # in front, but the key window keeps the keyboard: just below it
        st.windows.remove(win)
        st.windows.insert(max(0, len(st.windows) - 1) if window(R, st.windows[-1]).visible else len(st.windows), win)
    from .appkit_tree import appeared, appearing, window_controllers

    new = appearing(R, window_controllers(R, win)) if first else []
    layout_window(R, w)
    if key:
        make_key(R, win)
    gui(R).show_window(w)
    if first:
        initial = R.state.get(("initial-first-responder", win), 0)
        if initial and not R.state.get(("first-responder", win)):
            R.send(win, "makeFirstResponder:", initial)
        appeared(R, new)
    for child in R.state.get(("child-windows", win), []):
        if not window(R, child).visible:
            show(R, child, False)


@method("NSWindow", "makeKeyAndOrderFront:", "makeKeyWindow", "makeMainWindow")
def _win_make_key(R, obj, sel):
    if sel == "makeKeyAndOrderFront:" or window(R, obj).visible:
        show(R, obj, True)


@method("NSWindow", "orderFront:", "orderFrontRegardless")
def _win_order_front(R, obj, sel):
    show(R, obj, False)


@method("NSWindow", "orderBack:")
def _win_order_back(R, obj, sel):
    st = app_state(R)
    show(R, obj, False)
    st.windows.remove(obj)
    st.windows.insert(0, obj)


@method("NSWindow", "orderWindow:relativeTo:")
def _win_order(R, obj, sel):
    where = R.x(2)
    if where == 0:
        return R.send(obj, "orderOut:", 0)
    R.send(obj, "orderFront:" if where == 1 else "orderBack:", 0)


@method("NSWindow", "orderOut:")
def _win_order_out(R, obj, sel):
    w = window(R, obj)
    was = w.visible
    from .appkit_tree import disappeared, disappearing, window_controllers

    gone = disappearing(R, window_controllers(R, obj)) if was else []
    w.visible = False
    gui(R).hide_window(w)
    disappeared(R, gone)
    if R.data_cells.get("key-window") == obj:
        R.data_cells["key-window"] = 0
        R.send(obj, "resignKeyWindow")
        left = appkit.key_window(R)
        if left and not app_state(R).terminating:
            make_key(R, left)


@method("NSWindow", "miniaturize:", "performMiniaturize:")
def _win_miniaturize(R, obj, sel):
    R.state[("miniaturized", obj)] = True
    gui(R).minimize_window(window(R, obj))
    notify(R, obj, "NSWindowDidMiniaturizeNotification", "windowDidMiniaturize:")


@method("NSWindow", "deminiaturize:")
def _win_deminiaturize(R, obj, sel):
    if R.state.pop(("miniaturized", obj), False):
        show(R, obj, True)
        notify(R, obj, "NSWindowDidDeminiaturizeNotification", "windowDidDeminiaturize:")


@method("NSWindow", "isMiniaturized")
def _win_is_miniaturized(R, obj, sel):
    R.ret(1 if R.state.get(("miniaturized", obj)) else 0)


@method("NSApplication", "orderedWindows")
def _app_ordered(R, obj, sel):
    R.ret(new_array(R, [w for w in reversed(app_state(R).windows) if window(R, w).visible]))


@_new("NSApplication", "enumerateWindowsWithOptions:usingBlock:")
def _app_enumerate(R, obj, sel):
    block = R.x(3)
    stop = R.m.libc.malloc_(8)
    R.m.put_u64(stop, 0)
    for w in list(reversed(app_state(R).windows)):
        if window(R, w).visible and not R.m.read(stop, 1)[0]:
            call_block(R, block, w, stop)


@_new("NSApplication", "makeWindowsPerform:inOrder:")
def _app_windows_perform(R, obj, sel):
    name = R.sel_name(R.x(2))
    for w in list(app_state(R).windows):
        got = R.send(w, name) if R.responds(w, name) else 0
        if got:
            return R.ret(got)
    R.ret(0)


@method("NSApplication", "addWindowsItem:title:filename:", "changeWindowsItem:title:filename:", "removeWindowsItem:")
def _app_windows_item(R, obj, sel):
    pass


# ======================================================================= child windows

@method("NSWindow", "addChildWindow:ordered:")
def _win_add_child(R, obj, sel):
    child = R.x(2)
    kids = R.state.setdefault(("child-windows", obj), [])
    if child and child not in kids:
        kids.append(child)
        R.state[("parent-window", child)] = obj
        if window(R, obj).visible:
            show(R, child, False)


@method("NSWindow", "removeChildWindow:")
def _win_remove_child(R, obj, sel):
    kids = R.state.get(("child-windows", obj), [])
    if R.x(2) in kids:
        kids.remove(R.x(2))
        R.state.pop(("parent-window", R.x(2)), None)


@method("NSWindow", "childWindows")
def _win_children(R, obj, sel):
    kids = R.state.get(("child-windows", obj), [])
    R.ret(new_array(R, list(kids)) if kids else 0)


@method("NSWindow", "parentWindow")
def _win_parent(R, obj, sel):
    R.ret(R.state.get(("parent-window", obj), 0))


@method("NSWindow", "setInitialFirstResponder:")
def _win_set_initial(R, obj, sel):
    R.state[("initial-first-responder", obj)] = R.x(2)


@method("NSWindow", "initialFirstResponder")
def _win_initial(R, obj, sel):
    R.ret(R.state.get(("initial-first-responder", obj), 0))


# ======================================================================= modal windows

def _sessions(R: Runtime) -> List[dict]:
    return R.data_cells.setdefault("modal-sessions", [])


def run_modal(R: Runtime, win: int) -> int:
    """Run the event loop until the program calls -stopModal... (or the window goes away)."""
    session = {"window": win, "code": None}
    _sessions(R).append(session)
    show(R, win, True)
    try:
        gui(R).run_until(lambda: session["code"] is not None or not window(R, win).visible, None)
    finally:
        _sessions(R).remove(session)
    return STOP if session["code"] is None and not window(R, win).visible else \
        ABORT if session["code"] is None else session["code"]


@method("NSApplication", "runModalForWindow:")
def _app_run_modal(R, obj, sel):
    R.ret(run_modal(R, R.x(2)) & 0xFFFFFFFFFFFFFFFF)


@method("NSApplication", "stopModal", "abortModal", "stopModalWithCode:")
def _app_stop_modal(R, obj, sel):
    code = {"stopModal": STOP, "abortModal": ABORT}.get(sel)
    if code is None:
        code = R.x(2) - (1 << 64) if R.x(2) >> 63 else R.x(2)
    if _sessions(R):
        _sessions(R)[-1]["code"] = code


@method("NSApplication", "modalWindow")
def _app_modal_window(R, obj, sel):
    R.ret(_sessions(R)[-1]["window"] if _sessions(R) else 0)


@method("NSApplication", "beginModalSessionForWindow:")
def _app_begin_session(R, obj, sel):
    token = R.m.libc.malloc_(16)
    session = {"window": R.x(2), "code": None, "token": token}
    _sessions(R).append(session)
    show(R, R.x(2), True)
    R.ret(token)


@method("NSApplication", "runModalSession:")
def _app_run_session(R, obj, sel):
    import time

    session = next((s for s in _sessions(R) if s.get("token") == R.x(2)), None)
    if session is None:
        return R.ret(ABORT & 0xFFFFFFFFFFFFFFFF)
    gui(R).run_until(lambda: session["code"] is not None, time.time() + 0.01)
    R.ret((CONTINUE if session["code"] is None else session["code"]) & 0xFFFFFFFFFFFFFFFF)


@method("NSApplication", "endModalSession:")
def _app_end_session(R, obj, sel):
    for s in list(_sessions(R)):
        if s.get("token") == R.x(2):
            _sessions(R).remove(s)


# ======================================================================= sheets

def begin_sheet(R: Runtime, parent: int, sheet: int, done) -> None:
    """Show sheet over parent; done(code) runs when it ends."""
    R.state[("sheet", parent)] = sheet
    R.state[("sheet-parent", sheet)] = parent
    R.state[("sheet-done", sheet)] = done
    p, s = window(R, parent), window(R, sheet)
    s.frame = (p.frame[0] + (p.frame[2] - s.frame[2]) / 2, p.frame[1] + p.frame[3] - s.frame[3], *s.frame[2:])
    notify(R, parent, "NSWindowWillBeginSheetNotification", "windowWillBeginSheet:")
    show(R, sheet, True)


def end_sheet(R: Runtime, sheet: int, code: int) -> None:
    parent = R.state.pop(("sheet-parent", sheet), 0)
    done = R.state.pop(("sheet-done", sheet), None)
    if parent:
        R.state.pop(("sheet", parent), None)
    if done is not None:
        done(code)
    if window(R, sheet).visible and not R.state.get(("sheet-legacy", sheet)):
        R.send(sheet, "orderOut:", 0)
    if parent:
        notify(R, parent, "NSWindowDidEndSheetNotification", "windowDidEndSheet:")


def _signed(v: int) -> int:
    return v - (1 << 64) if v >> 63 else v


@method("NSWindow", "beginSheet:completionHandler:", "beginCriticalSheet:completionHandler:")
def _win_begin_sheet(R, obj, sel):
    sheet = R.x(2)
    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(3)) if R.x(3) else 0      # it runs after we return
    begin_sheet(R, obj, sheet, (lambda code: call_block(R, block, code & 0xFFFFFFFFFFFFFFFF)) if block else None)


@method("NSWindow", "endSheet:", "endSheet:returnCode:")
def _win_end_sheet(R, obj, sel):
    end_sheet(R, R.x(2), _signed(R.x(3)) if sel == "endSheet:returnCode:" else STOP)


@method("NSApplication", "beginSheet:modalForWindow:modalDelegate:didEndSelector:contextInfo:")
def _app_begin_sheet(R, obj, sel):
    sheet, parent, target, did_end, context = (R.x(i) for i in range(2, 7))
    name = R.sel_name(did_end) if did_end else ""
    R.state[("sheet-legacy", sheet)] = True          # its didEnd method orders it out itself

    def done(code):
        if target and name:
            R.send(target, name, sheet, code & 0xFFFFFFFFFFFFFFFF, context)
    if not parent:
        return show(R, sheet, True)
    begin_sheet(R, parent, sheet, done)


@method("NSApplication", "endSheet:", "endSheet:returnCode:")
def _app_end_sheet(R, obj, sel):
    end_sheet(R, R.x(2), _signed(R.x(3)) if sel == "endSheet:returnCode:" else 0)


@method("NSWindow", "attachedSheet")
def _win_attached(R, obj, sel):
    R.ret(R.state.get(("sheet", obj), 0))


@method("NSWindow", "sheetParent")
def _win_sheet_parent(R, obj, sel):
    R.ret(R.state.get(("sheet-parent", obj), 0))


@method("NSWindow", "isSheet")
def _win_is_sheet(R, obj, sel):
    R.ret(1 if R.state.get(("sheet-parent", obj)) else 0)


@method("NSWindow", "sheets")
def _win_sheets(R, obj, sel):
    s = R.state.get(("sheet", obj), 0)
    R.ret(new_array(R, [s] if s else []))


# ======================================================================= frames and style

@method("NSWindow", "setStyleMask:")
def _win_set_style(R, obj, sel):
    w = window(R, obj)
    if w.style != R.x(2):
        w.style = R.x(2)
        if w.native is not None:
            gui(R).update_window(w)


@_new("NSWindow", "frameRectForContentRect:", "contentRectForFrameRect:")
def _win_rects(R, obj, sel):
    R.ret_d(*(R.d(i) for i in range(4)))          # the model keeps windows by their content


@_cls_new("NSWindow", "contentRectForFrameRect:styleMask:", "frameRectForContentRect:styleMask:")
def _win_cls_rects(R, cls, sel):
    R.ret_d(*(R.d(i) for i in range(4)))


@_cls_new("NSWindow", "minFrameWidthWithTitle:styleMask:")
def _win_cls_min_width(R, cls, sel):
    R.ret_d(120.0)


@_new("NSWindow", "contentLayoutRect")
def _win_layout_rect(R, obj, sel):
    f = window(R, obj).frame
    R.ret_d(0.0, 0.0, f[2], f[3])


@method("NSWindow", "setFrameOrigin:", "setFrameTopLeftPoint:")
def _win_set_origin(R, obj, sel):
    _x, _y, ww, hh = window(R, obj).frame
    x, y = R.d(0), R.d(1)
    R.send(obj, "setFrame:display:", 1, fargs=(x, y - hh if "TopLeft" in sel else y, ww, hh))
    notify(R, obj, "NSWindowDidMoveNotification", "windowDidMove:")


@method("NSWindow", "cascadeTopLeftFromPoint:")
def _win_cascade(R, obj, sel):
    x, y = R.d(0), R.d(1)
    f = window(R, obj).frame
    if (x, y) != (0.0, 0.0):
        R.send(obj, "setFrameTopLeftPoint:", fargs=(x, y))
    else:
        x, y = f[0], f[1] + f[3]
    R.ret_d(x + 21.0, y - 21.0)


@method("NSWindow", "zoom:", "performZoom:", "toggleFullScreen:")
def _win_zoom(R, obj, sel):
    w = window(R, obj)
    saved = R.state.pop(("unzoomed", obj), None)
    if saved is None:
        R.state[("unzoomed", obj)] = w.frame
        from .screens import of_rect

        saved = of_rect(w.frame).free if sel != "toggleFullScreen:" else of_rect(w.frame).frame
    R.send(obj, "setFrame:display:", 1, fargs=saved)


@method("NSWindow", "isZoomed")
def _win_zoomed(R, obj, sel):
    R.ret(1 if ("unzoomed", obj) in R.state else 0)


def resized(R: Runtime, win: int) -> None:
    """The window's content changed size: its delegate hears about it."""
    notify(R, win, "NSWindowDidResizeNotification", "windowDidResize:")


# -[NSWindow setFrameAutosaveName:] and friends keep frames in the user defaults, as AppKit does

def _frame_text(R: Runtime, win: int) -> str:
    x, y, w, h = window(R, win).frame
    from .screens import of_rect

    s = of_rect((x, y, w, h)).free
    return f"{x:g} {y:g} {w:g} {h:g} {s[0]:g} {s[1]:g} {s[2]:g} {s[3]:g} "


@method("NSWindow", "stringWithSavedFrame")
def _win_saved_frame(R, obj, sel):
    R.ret(new_string(R, _frame_text(R, obj)))


@method("NSWindow", "setFrameFromString:")
def _win_frame_from_string(R, obj, sel):
    from .foundation import py_str

    _apply_frame(R, obj, py_str(R, R.x(2)) if R.x(2) else "")


def _apply_frame(R: Runtime, win: int, text: str) -> bool:
    try:
        x, y, w, h = (float(p) for p in text.split()[:4])
    except ValueError:
        return False
    if w < 10 or h < 10:
        return False
    R.send(win, "setFrame:display:", 1, fargs=(x, y, w, h))
    return True


def _defaults_key(name: str) -> str:
    return f"NSWindow Frame {name}"


@method("NSWindow", "setFrameUsingName:", "setFrameUsingName:force:")
def _win_frame_using(R, obj, sel):
    from .foundation import _defaults, py_str

    saved = _defaults(R).get(_defaults_key(py_str(R, R.x(2)))) if R.x(2) else None
    R.ret(1 if isinstance(saved, str) and _apply_frame(R, obj, saved) else 0)


@method("NSWindow", "saveFrameUsingName:")
def _win_save_frame(R, obj, sel):
    from .foundation import _defaults, _save_defaults, py_str

    _defaults(R)[_defaults_key(py_str(R, R.x(2)))] = _frame_text(R, obj)
    _save_defaults(R)


@method("NSWindow", "setFrameAutosaveName:")
def _win_set_autosave(R, obj, sel):
    R.state[("autosave-name", obj)] = R.x(2)
    if R.x(2):
        R.send(obj, "setFrameUsingName:", R.x(2))
    R.ret(1)


@method("NSWindow", "frameAutosaveName")
def _win_autosave(R, obj, sel):
    R.ret(R.state.get(("autosave-name", obj), 0) or new_string(R, ""))


@_cls_new("NSWindow", "removeFrameUsingName:")
def _win_remove_frame(R, cls, sel):
    from .foundation import _defaults, py_str

    _defaults(R).pop(_defaults_key(py_str(R, R.x(2))), None)


@_cls_new("NSWindow", "setAllowsAutomaticWindowTabbing:", "allowsAutomaticWindowTabbing")
def _win_auto_tabbing(R, cls, sel):
    if sel.startswith("set"):
        R.data_cells["automatic-tabbing"] = R.x(2) & 0xFF
    else:
        R.ret(R.data_cells.get("automatic-tabbing", 1))


@_cls_new("NSWindow", "windowNumberAtPoint:belowWindowWithWindowNumber:")
def _win_number_at(R, cls, sel):
    x, y = R.d(0), R.d(1)
    for w in reversed(app_state(R).windows):
        f = window(R, w).frame
        if window(R, w).visible and f[0] <= x < f[0] + f[2] and f[1] <= y < f[1] + f[3]:
            return R.ret(R.send(w, "windowNumber"))
    R.ret(0)


@_cls_new("NSWindow", "standardWindowButton:forStyleMask:")
def _win_cls_button(R, cls, sel):
    R.ret(R.send(R.send(R.host("NSButton").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 14.0, 16.0)))


@_cls_new("NSWindow", "contentViewController", "defaultDepthLimit", "userTabbingPreference")
def _win_cls_zero(R, cls, sel):
    R.ret(0)


@method("NSWindow", "worksWhenModal", "hasDynamicDepthLimit", "canHide", "isFloatingPanel",
        "becomesKeyOnlyIfNeeded", "preservesContentDuringLiveResize", "isFlushWindowDisabled")
def _win_flags(R, obj, sel):
    R.ret(bag_value(R, obj, sel[2].lower() + sel[3:] if sel.startswith("is") else sel, 1 if sel == "canHide" else 0))


@_new("NSWindow", "endEditingFor:", "flushWindow", "flushWindowIfNeeded", "enableFlushWindow", "disableFlushWindow",
      "displayIfNeeded", "update", "setViewsNeedDisplay:", "invalidateCursorRectsForView:", "resetCursorRects",
      "makeTabGroup", "mergeAllWindows:", "toggleTabBar:", "selectNextTab:", "selectPreviousTab:",
      "invalidateRestorableState", "performWindowDragWithEvent:", "toggleToolbarShown:", "runToolbarCustomizationPalette:",
      "disableSnapshotRestoration", "enableSnapshotRestoration", "disableScreenUpdatesUntilFlush", "cacheImageInRect:",
      "discardCachedImage", "restoreCachedImage", "setOneShot:", "setDepthLimit:", "setDynamicDepthLimit:")
def _win_noop(R, obj, sel):
    if sel == "endEditingFor:":
        first = R.state.get(("first-responder", obj), 0)
        if first and first == R.x(2):
            R.send(obj, "makeFirstResponder:", 0)


@_new("NSWindow", "dragTabbedWindow:ordered:", "addTabbedWindow:ordered:")
def _win_add_tab(R, obj, sel):
    show(R, R.x(2), False)


@_new("NSWindow", "tabGroup", "tab", "deepestScreen", "colorSpace", "graphicsContext", "windowTitlebarLayoutDirection")
def _win_nil(R, obj, sel):
    R.ret(R.send(obj, "screen") if sel == "deepestScreen" else 0)


@_new("NSWindow", "subtitle", "miniwindowTitle", "tabbingIdentifier")
def _win_text(R, obj, sel):
    v = bag_value(R, obj, sel)
    R.ret(v or (R.send(obj, "title") if sel == "miniwindowTitle" else new_string(R, "")))


@_new("NSWindow", "backgroundColor")
def _win_background(R, obj, sel):
    c = window(R, obj).background
    R.ret(appkit._color(R, c or (236 / 255, 236 / 255, 236 / 255, 1.0)))


@_new("NSWindow", "fieldEditor:forObject:")
def _win_field_editor(R, obj, sel):
    d = window(R, obj).delegate
    client = R.x(3)
    if d and R.responds(d, "windowWillReturnFieldEditor:toObject:"):
        got = R.send(d, "windowWillReturnFieldEditor:toObject:", obj, client)
        if got:
            return R.ret(got)
    k = ("field-editor", obj)
    if not R.state.get(k):
        R.state[k] = R.send(R.send(R.host("NSTextView").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 100.0, 20.0))
        R.send(R.state[k], "setFieldEditor:", 1)
    R.ret(R.state[k])


def modal_parent(R: Runtime) -> Optional[int]:
    return _sessions(R)[-1]["window"] if _sessions(R) else None


__all__ = ["begin_sheet", "end_sheet", "make_key", "notify", "resized", "run_modal", "show", "view"]

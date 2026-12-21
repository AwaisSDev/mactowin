"""AppKit for emulated macOS programs: applications, windows, views, controls, drawing, menus.

The program's windows and views are modelled here (frames in AppKit's coordinates: origin at the
bottom left, unless a view is flipped). A GUI backend (gui/) turns the model into real UI: native
Win32 windows and controls on Windows, or offscreen images for tests. Custom views draw through
-drawRect:, which runs the program's own code against a painter.
"""

from __future__ import annotations

import struct
from contextlib import contextmanager
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from .foundation import new_array, new_string, post_notification, py_str
from .libsystem import libc
from .objc import Runtime, classmethod_, data_provider, host_class, method

for _name, _super in (("NSResponder", "NSObject"), ("NSApplication", "NSResponder"), ("NSWindow", "NSResponder"),
                      ("NSPanel", "NSWindow"), ("NSView", "NSResponder"), ("NSControl", "NSView"),
                      ("NSTextField", "NSControl"), ("NSButton", "NSControl"), ("NSColor", "NSObject"),
                      ("NSFont", "NSObject"), ("NSBezierPath", "NSObject"), ("NSMenu", "NSObject"),
                      ("NSMenuItem", "NSObject"), ("NSEvent", "NSObject"), ("NSScreen", "NSObject"),
                      ("NSGraphicsContext", "NSObject"), ("NSAlert", "NSObject"), ("NSImage", "NSObject"),
                      ("NSRunningApplication", "NSObject"), ("NSWorkspace", "NSObject"),
                      ("NSViewController", "NSResponder"), ("NSStackView", "NSView"), ("NSBox", "NSView"),
                      ("NSSlider", "NSControl"), ("NSProgressIndicator", "NSView"), ("NSImageView", "NSControl"),
                      ("NSSecureTextField", "NSTextField"), ("NSPasteboard", "NSObject")):
    host_class(_name, _super)

Rect = Tuple[float, float, float, float]


class ViewState:
    def __init__(self, obj: int, frame: Rect = (0, 0, 0, 0), kind: str = "view"):
        self.obj = obj
        self.frame = frame
        self.kind = kind                    # view | label | field | button | checkbox | slider | progress
        self.subviews: List[int] = []
        self.superview = 0
        self.window = 0
        self.hidden = False
        self.text = ""
        self.placeholder = ""
        self.font: Tuple[float, bool] = (13.0, False)
        self.text_color: Optional[tuple] = None
        self.target = 0
        self.action: Optional[str] = None
        self.enabled = True
        self.state = 0                      # checkbox
        self.value = 0.0                    # slider / progress
        self.range = (0.0, 1.0)
        self.editable = False
        self.alignment = 0
        self.native = None                  # backend handle
        self.custom_draw = False            # the program overrides -drawRect:
        self.flipped = False
        self.tag = 0
        self.translates = True              # translatesAutoresizingMaskIntoConstraints
        self.autoresizing = 0
        self.stack = None                   # NSStackView layout state
        self.menu = 0                       # NSPopUpButton: its NSMenu
        self.selected = -1                  # NSPopUpButton: index of the selected item
        self.origin = (0.0, 0.0)            # the bounds' origin: how far a clip view has scrolled
        self.clips = False                  # subviews show only inside this view (clip views)
        self.background: Optional[tuple] = None
        self.pressed: Optional[bool] = None  # a button being held down
        self.toggles = False                # a push button that stays in (NSButtonTypeToggle...)
        self.on_dark = False                # in a selected table row: text shows white


class WindowState:
    def __init__(self, obj: int, frame: Rect, style: int):
        self.obj = obj
        self.frame = frame                  # content rect, screen coordinates (bottom-left origin)
        self.style = style
        self.title = ""
        self.content = 0
        self.visible = False
        self.delegate = 0
        self.native = None
        self.closed = False
        self.background: Optional[tuple] = None


class AppState:
    def __init__(self):
        self.app = 0
        self.delegate = 0
        self.windows: List[int] = []
        self.main_menu = 0
        self.fill = (0.0, 0.0, 0.0, 1.0)
        self.stroke = (0.0, 0.0, 0.0, 1.0)
        self.painter = None
        self.paint_view: Optional[ViewState] = None
        self.running = False
        self.terminating = False
        self.backend = None


SCREEN = (0.0, 0.0, 1440.0, 900.0)


def app_state(R: Runtime) -> AppState:
    st = R.data_cells.get("appkit")
    if st is None:
        st = R.data_cells["appkit"] = AppState()
    return st


def gui(R: Runtime):
    """The GUI backend (created on first use)."""
    st = app_state(R)
    if st.backend is None:
        from .gui import make_backend

        st.backend = make_backend(R)
        from .dispatch import on_backend_ready

        on_backend_ready(R)                # main-queue work queued before the run loop existed
    return st.backend


def view(R: Runtime, obj: int) -> ViewState:
    v = R.state.get(obj)
    if not isinstance(v, ViewState):
        v = ViewState(obj)
        R.state[obj] = v
        _detect_custom(R, v)
    return v


def window(R: Runtime, obj: int) -> WindowState:
    w = R.state.get(obj)
    if not isinstance(w, WindowState):
        w = WindowState(obj, (100, 100, 480, 360), 15)
        R.state[obj] = w
    return w


# Views mactowin draws itself: kind -> fn(R, view state, painter with its origin at the view's top left)
HOST_DRAW: Dict[str, Callable] = {}


def _detect_custom(R: Runtime, v: ViewState) -> None:
    c = R.class_of(v.obj)
    found = R.lookup(c, "drawRect:")
    v.custom_draw = bool(found and found[0] == "guest")
    flipped = R.lookup(c, "isFlipped")
    if flipped and flipped[0] == "guest":
        v.flipped = bool(R.send(v.obj, "isFlipped") & 0xFF)


def rect_args(R: Runtime, first_d: int = 0) -> Rect:
    return tuple(R.d(first_d + i) for i in range(4))  # type: ignore[return-value]


def window_rect(R: Runtime, v: ViewState) -> Rect:
    """The view's rectangle in its window's content area, top-left origin (device coordinates)."""
    x = y = 0.0
    cur = v
    while cur.superview:
        parent = view(R, cur.superview)
        px, py = _place(parent, cur)
        x += px
        y += py
        cur = parent
    return (x, y, v.frame[2], v.frame[3])


def _place(parent: ViewState, v: ViewState) -> Tuple[float, float]:
    """The top left corner of v inside parent, as the screen shows it (scrolled, y down)."""
    fx, fy, _fw, fh = v.frame
    ox, oy = parent.origin
    return fx - ox, (fy - oy if parent.flipped else parent.frame[3] - (fy + fh - oy))


def overlap(a: Rect, b: Rect) -> Rect:
    x, y = max(a[0], b[0]), max(a[1], b[1])
    return (x, y, max(0.0, min(a[0] + a[2], b[0] + b[2]) - x), max(0.0, min(a[1] + a[3], b[1] + b[3]) - y))


def shown_views(R: Runtime, root: int) -> Iterator[Tuple[ViewState, Rect, Rect]]:
    """The views of a window that can be seen, back to front: (view, its rect, the part that shows), in
    the content area's coordinates with y down. Hidden views and what clip views cut off are left out."""
    def visit(v: ViewState, x: float, y: float, box: Rect):
        if v.hidden:
            return
        rect = (x, y, v.frame[2], v.frame[3])
        seen = overlap(rect, box)
        if v.clips:
            box = seen
        if box[2] <= 0 or box[3] <= 0:
            return
        if seen[2] > 0 and seen[3] > 0:
            yield v, rect, seen
        for s in list(v.subviews):
            sv = view(R, s)
            px, py = _place(v, sv)
            yield from visit(sv, x + px, y + py, box)
    top = view(R, root)
    yield from visit(top, 0.0, 0.0, (-1e6, -1e6, 2e6, 2e6))


def visible_rect(R: Runtime, v: ViewState) -> Rect:
    """The part of a view its clip views (and their windows) let through, in the view's coordinates."""
    rect = window_rect(R, v)
    seen, cur = rect, v
    while cur.superview:
        cur = view(R, cur.superview)
        if cur.clips or not cur.superview:
            seen = overlap(seen, window_rect(R, cur))
    x, top = seen[0] - rect[0] + v.origin[0], seen[1] - rect[1]
    y = top if v.flipped else v.frame[3] - top - seen[3]
    return (x, y + v.origin[1], seen[2], seen[3])


def is_hidden(R: Runtime, v: ViewState) -> bool:
    while not v.hidden:
        if not v.superview:
            return False
        v = view(R, v.superview)
    return True


# ======================================================================= NSApplication

@classmethod_("NSApplication", "sharedApplication")
def _shared_app(R, cls, sel):
    st = app_state(R)
    if not st.app:
        st.app = R.alloc(R.by_addr[cls])
        R.m.put_u64(R.data_symbol("_NSApp"), st.app)
        R.send(st.app, "init")
    R.ret(st.app)


@method("NSApplication", "delegate")
def _app_delegate(R, obj, sel):
    R.ret(app_state(R).delegate)


@method("NSApplication", "setDelegate:")
def _app_set_delegate(R, obj, sel):
    app_state(R).delegate = R.x(2)


@method("NSApplication", "setActivationPolicy:")
def _app_policy(R, obj, sel):
    R.ret(1)


@method("NSApplication", "activateIgnoringOtherApps:", "activate", "finishLaunching", "setApplicationIconImage:",
        "hide:", "unhide:", "requestUserAttention:", "setPresentationOptions:", "registerForRemoteNotifications",
        "arrangeInFront:", "setServicesMenu:", "setWindowsMenu:", "setHelpMenu:", "setAppearance:")
def _app_noop(R, obj, sel):
    R.ret(0)


@method("NSApplication", "mainMenu")
def _app_main_menu(R, obj, sel):
    R.ret(app_state(R).main_menu)


@method("NSApplication", "setMainMenu:")
def _app_set_main_menu(R, obj, sel):
    app_state(R).main_menu = R.x(2)
    st = app_state(R)
    if st.running:
        gui(R).set_menu(R.x(2))


@method("NSApplication", "windows")
def _app_windows(R, obj, sel):
    R.ret(new_array(R, [w for w in app_state(R).windows if not window(R, w).closed]))


@method("NSApplication", "keyWindow", "mainWindow")
def _app_key_window(R, obj, sel):
    main = R.data_cells.get("main-window", 0)
    if sel == "mainWindow" and main and window(R, main).visible:
        return R.ret(main)
    R.ret(key_window(R))


def _delegate_call(R: Runtime, sel: str, *args: int, default: int = 0) -> int:
    d = app_state(R).delegate
    if d and R.responds(d, sel):
        return R.send(d, sel, *args)
    return default


@method("NSApplication", "run")
def _app_run(R, obj, sel):
    st = app_state(R)
    if st.running:
        return
    st.running = True
    post_notification(R, "NSApplicationWillFinishLaunchingNotification", obj)
    note = R.alloc(R.host("NSNotification"))
    R.state[note] = (new_string(R, "NSApplicationDidFinishLaunchingNotification"), obj, 0)
    _delegate_call(R, "applicationWillFinishLaunching:", note)
    backend = gui(R)
    if st.main_menu:
        backend.set_menu(st.main_menu)
    _delegate_call(R, "applicationDidFinishLaunching:", note)
    post_notification(R, "NSApplicationDidFinishLaunchingNotification", obj)
    from .appkit_document import open_at_launch

    open_at_launch(R)
    backend.run()
    terminate(R)


def terminate(R: Runtime) -> None:
    from .runtime import GuestExit

    st = app_state(R)
    if st.terminating:
        raise GuestExit(0)
    st.terminating = True
    if st.delegate and R.responds(st.delegate, "applicationShouldTerminate:"):
        if R.send(st.delegate, "applicationShouldTerminate:", st.app) == 0:   # NSTerminateCancel
            st.terminating = False
            return
    note = R.alloc(R.host("NSNotification"))
    R.state[note] = (new_string(R, "NSApplicationWillTerminateNotification"), st.app, 0)
    _delegate_call(R, "applicationWillTerminate:", note)
    if st.backend is not None:
        st.backend.quit()
    R.m.libc.flush_all()
    raise GuestExit(0)


@method("NSApplication", "terminate:")
def _app_terminate(R, obj, sel):
    terminate(R)


@method("NSApplication", "stop:")
def _app_stop(R, obj, sel):
    gui(R).quit()


@method("NSApplication", "sendAction:to:from:")
def _app_send_action(R, obj, sel):
    R.ret(1 if perform_action(R, R.sel_name(R.x(2)), R.x(3), R.x(4)) else 0)


@method("NSApplication", "targetForAction:to:from:", "targetForAction:")
def _app_target_for(R, obj, sel):
    R.ret(find_target(R, R.sel_name(R.x(2)), R.x(3) if "to:" in sel else 0) if R.x(2) else 0)


@libc("NSApplicationMain")
def _ns_application_main(L):
    R = L.m.objc
    from .foundation import info_plist

    info = info_plist(R)
    cls = R.by_name.get(info.get("NSPrincipalClass", "NSApplication")) or R.host("NSApplication")
    app = R.send(cls.addr, "sharedApplication")
    if info.get("NSMainNibFile") or info.get("NSMainStoryboardFile"):
        from .nib import load_main_interface

        if not load_main_interface(R, app):
            L.err.write(b"mactowin: could not find the app's main nib or storyboard\n")
    R.send(app, "run")
    L.ret(0)


def _chain(R: Runtime, win: int) -> Iterator[int]:
    """A window's responder chain: its first responder and up, the window, its delegate and controller."""
    from .appkit_fields import first_responder

    cur, seen = first_responder(R, win) or R.state.get(("content-vc", win), 0) or win, set()
    while cur and cur not in seen:
        seen.add(cur)
        yield cur
        if cur == win:
            break
        cur = R.send(cur, "nextResponder") if R.responds(cur, "nextResponder") else 0
    for c in (R.state.get(("content-vc", win), 0), win, window(R, win).delegate,
              R.state.get(("window-controller", win), 0)):
        if c and c not in seen:
            seen.add(c)
            yield c
    controller = R.state.get(("window-controller", win), 0)
    doc = R.send(controller, "document") if controller and R.responds(controller, "document") else 0
    if doc and doc not in seen:
        yield doc


def key_window(R: Runtime) -> int:
    ws = [w for w in app_state(R).windows if window(R, w).visible and not window(R, w).closed]
    return ws[-1] if ws else 0


def find_target(R: Runtime, action: str, target: int = 0) -> int:
    """Who gets an action: its target, or the first in the responder chain that implements it."""
    if target:
        return target if R.responds(target, action) else 0
    st = app_state(R)
    key = key_window(R)
    main = R.data_cells.get("main-window", 0)
    for win in dict.fromkeys(w for w in (key, main) if w and window(R, w).visible):
        for c in _chain(R, win):
            if R.responds(c, action):
                return c
    controller = R.data_cells.get("document-controller", 0)
    for c in (st.app, st.delegate, controller):
        if c and R.responds(c, action):
            return c
    return 0


def perform_action(R: Runtime, action: str, target: int, sender: int) -> bool:
    """Deliver a control's action: to its target, or along the responder chain (nil target)."""
    c = find_target(R, action, target)
    if c:
        R.send(c, action, sender)
    return bool(c)


def item_enabled(R: Runtime, item: int) -> bool:
    """Whether a menu item can be chosen, asking its target as AppKit does before a menu shows."""
    it = _item(R, item)
    if it.submenu:
        return True
    if it.separator or not it.action:
        return False
    menu = menu_of(R, item)
    if menu and not _menu(R, menu).autoenables:
        return it.enabled
    target = find_target(R, it.action, it.target)
    if not target:
        return False
    for sel in ("validateMenuItem:", "validateUserInterfaceItem:"):
        if R.responds(target, sel):
            return bool(R.send(target, sel, item) & 0xFF)
    return it.enabled


# ======================================================================= NSWindow

@method("NSWindow", "initWithContentRect:styleMask:backing:defer:", "initWithContentRect:styleMask:backing:defer:screen:")
def _window_init(R, obj, sel):
    frame = rect_args(R)
    w = WindowState(obj, frame, R.x(2))
    R.state[obj] = w
    content = R.send(R.send(R.host("NSView").addr, "alloc"), "initWithFrame:",
                     fargs=(0.0, 0.0, frame[2], frame[3]))
    w.content = content
    view(R, content).window = obj
    app_state(R).windows.append(obj)
    R.ret(obj)


@method("NSWindow", "init")
def _window_plain_init(R, obj, sel):
    R.ret(R.send(obj, "initWithContentRect:styleMask:backing:defer:", 15, 2, 0, fargs=(100.0, 100.0, 480.0, 360.0)))


@method("NSWindow", "title")
def _window_title(R, obj, sel):
    R.ret(new_string(R, window(R, obj).title))


@method("NSWindow", "setTitle:")
def _window_set_title(R, obj, sel):
    w = window(R, obj)
    w.title = py_str(R, R.x(2))
    if w.native is not None:
        gui(R).update_window(w)


@method("NSWindow", "contentView")
def _window_content(R, obj, sel):
    R.ret(window(R, obj).content)


@method("NSWindow", "setContentView:")
def _window_set_content(R, obj, sel):
    w = window(R, obj)
    w.content = R.x(2)
    v = view(R, w.content)
    v.window = obj
    v.frame = (0.0, 0.0, w.frame[2], w.frame[3])
    _set_window_recursive(R, v, obj)
    if w.native is not None:
        gui(R).rebuild(w)


@method("NSWindow", "makeKeyAndOrderFront:", "orderFront:", "orderFrontRegardless", "makeKeyWindow",
        "makeMainWindow", "display")
def _window_show(R, obj, sel):
    from .autolayout import layout_window

    w = window(R, obj)
    w.visible = True
    layout_window(R, w)
    gui(R).show_window(w)
    gui(R).rows_soon()


@method("NSWindow", "orderOut:", "miniaturize:")
def _window_hide(R, obj, sel):
    w = window(R, obj)
    w.visible = False
    gui(R).hide_window(w)


@method("NSWindow", "close", "performClose:")
def _window_close(R, obj, sel):
    if sel == "performClose:" and not window_should_close(R, obj):
        return
    close_window(R, obj)


def window_should_close(R: Runtime, obj: int) -> bool:
    w = window(R, obj)
    if w.delegate and R.responds(w.delegate, "windowShouldClose:"):
        return bool(R.send(w.delegate, "windowShouldClose:", obj) & 0xFF)
    return True


def close_window(R: Runtime, obj: int) -> None:
    w = window(R, obj)
    if w.closed:
        return
    w.closed, w.visible = True, False
    note = R.alloc(R.host("NSNotification"))
    R.state[note] = (new_string(R, "NSWindowWillCloseNotification"), obj, 0)
    if w.delegate and R.responds(w.delegate, "windowWillClose:"):
        R.send(w.delegate, "windowWillClose:", note)
    post_notification(R, "NSWindowWillCloseNotification", obj)
    gui(R).close_window(w)
    st = app_state(R)
    if not any(not window(R, x).closed for x in st.windows):
        if _delegate_call(R, "applicationShouldTerminateAfterLastWindowClosed:", st.app) & 0xFF:
            terminate(R)


@method("NSWindow", "center")
def _window_center(R, obj, sel):
    w = window(R, obj)
    x, y, ww, hh = w.frame
    w.frame = ((SCREEN[2] - ww) / 2, (SCREEN[3] - hh) / 2 + 60, ww, hh)
    if w.native is not None:
        gui(R).update_window(w)


@method("NSWindow", "frame")
def _window_frame(R, obj, sel):
    R.ret_d(*window(R, obj).frame)


@method("NSWindow", "setFrame:display:", "setFrame:display:animate:")
def _window_set_frame(R, obj, sel):
    w = window(R, obj)
    w.frame = rect_args(R)
    if w.content:
        view(R, w.content).frame = (0.0, 0.0, w.frame[2], w.frame[3])
    if w.native is not None:
        gui(R).update_window(w)


@method("NSWindow", "setContentSize:")
def _window_set_size(R, obj, sel):
    w = window(R, obj)
    w.frame = (w.frame[0], w.frame[1], R.d(0), R.d(1))
    if w.content:
        view(R, w.content).frame = (0.0, 0.0, R.d(0), R.d(1))
    if w.native is not None:
        gui(R).update_window(w)


@method("NSWindow", "delegate")
def _window_delegate(R, obj, sel):
    R.ret(window(R, obj).delegate)


@method("NSWindow", "setDelegate:")
def _window_set_delegate(R, obj, sel):
    window(R, obj).delegate = R.x(2)


@method("NSWindow", "isVisible", "isKeyWindow", "isMainWindow")
def _window_visible(R, obj, sel):
    R.ret(1 if window(R, obj).visible else 0)


@method("NSWindow", "setBackgroundColor:")
def _window_bg(R, obj, sel):
    window(R, obj).background = R.state.get(R.x(2))


@method("NSWindow", "setReleasedWhenClosed:", "setMinSize:", "setMaxSize:", "setRestorable:", "setLevel:",
        "setCollectionBehavior:", "setTitlebarAppearsTransparent:", "setTitleVisibility:", "setMovableByWindowBackground:",
        "setOpaque:", "setHasShadow:", "setAlphaValue:", "setFrameAutosaveName:", "setToolbar:", "setTabbingMode:",
        "setStyleMask:", "setIsVisible:", "invalidateShadow", "setAnimationBehavior:", "setContentMinSize:",
        "setAppearance:", "setCanHide:", "setHidesOnDeactivate:")
def _window_noop(R, obj, sel):
    R.ret(1)


@method("NSWindow", "styleMask")
def _window_style(R, obj, sel):
    R.ret(window(R, obj).style)


def _set_window_recursive(R: Runtime, v: ViewState, win: int) -> None:
    v.window = win
    for s in v.subviews:
        _set_window_recursive(R, view(R, s), win)


# ======================================================================= NSView and controls

@method("NSView", "initWithFrame:")
def _view_init_frame(R, obj, sel):
    v = view(R, obj)
    v.frame = rect_args(R)
    R.ret(obj)


@method("NSView", "init")
def _view_init(R, obj, sel):
    R.ret(R.send(obj, "initWithFrame:", fargs=(0.0, 0.0, 0.0, 0.0)))


@method("NSView", "frame")
def _view_frame(R, obj, sel):
    R.ret_d(*view(R, obj).frame)


@method("NSView", "bounds")
def _view_bounds(R, obj, sel):
    v = view(R, obj)
    R.ret_d(*v.origin, v.frame[2], v.frame[3])


@method("NSView", "setFrame:")
def _view_set_frame(R, obj, sel):
    v = view(R, obj)
    v.frame = rect_args(R)
    _changed(R, v, layout=True)


@method("NSView", "setFrameOrigin:")
def _view_set_origin(R, obj, sel):
    v = view(R, obj)
    v.frame = (R.d(0), R.d(1), v.frame[2], v.frame[3])
    _changed(R, v, layout=True)


@method("NSView", "setFrameSize:")
def _view_set_size(R, obj, sel):
    v = view(R, obj)
    v.frame = (v.frame[0], v.frame[1], R.d(0), R.d(1))
    _changed(R, v, layout=True)


@method("NSView", "addSubview:")
def _view_add(R, obj, sel):
    parent, child = view(R, obj), view(R, R.x(2))
    if child.superview:
        old = view(R, child.superview)
        if child.obj in old.subviews:
            old.subviews.remove(child.obj)
    parent.subviews.append(child.obj)
    child.superview = obj
    _detect_custom(R, child)
    if parent.window:
        _set_window_recursive(R, child, parent.window)
        w = window(R, parent.window)
        if w.native is not None:
            gui(R).add_view(w, child)


@method("NSView", "removeFromSuperview")
def _view_remove(R, obj, sel):
    v = view(R, obj)
    if v.superview:
        p = view(R, v.superview)
        if obj in p.subviews:
            p.subviews.remove(obj)
        if v.window and window(R, v.window).native is not None:
            gui(R).remove_view(window(R, v.window), v)
    v.superview = 0


@method("NSView", "subviews")
def _view_subviews(R, obj, sel):
    R.ret(new_array(R, list(view(R, obj).subviews)))


@method("NSView", "superview")
def _view_superview(R, obj, sel):
    R.ret(view(R, obj).superview)


@method("NSView", "window")
def _view_window(R, obj, sel):
    R.ret(view(R, obj).window)


@method("NSView", "setNeedsDisplay:", "setNeedsDisplayInRect:", "display", "displayIfNeeded")
def _view_needs_display(R, obj, sel):
    v = view(R, obj)
    if sel == "setNeedsDisplay:" and not R.x(2) & 0xFF:
        return
    _changed(R, v)


@method("NSView", "viewDidMoveToWindow", "viewWillMoveToWindow:", "layout", "updateLayer",
        "setAutoresizingMask:", "setTranslatesAutoresizingMaskIntoConstraints:", "setNeedsLayout:",
        "layoutSubtreeIfNeeded", "addTrackingArea:", "updateTrackingAreas")
def _view_noop(R, obj, sel):
    R.ret(0)


@method("NSView", "isFlipped")
def _view_is_flipped(R, obj, sel):
    v = R.state.get(obj)                                 # asked while the view state is being made, too
    R.ret(1 if isinstance(v, ViewState) and v.flipped else 0)


@method("NSView", "isHidden")
def _view_hidden(R, obj, sel):
    R.ret(1 if view(R, obj).hidden else 0)


@method("NSView", "setHidden:")
def _view_set_hidden(R, obj, sel):
    v = view(R, obj)
    v.hidden = bool(R.x(2) & 0xFF)
    _changed(R, v, layout=True)


@method("NSView", "tag")
def _view_tag(R, obj, sel):
    R.ret(view(R, obj).tag)


@method("NSView", "setTag:")
def _view_set_tag(R, obj, sel):
    view(R, obj).tag = R.x(2)


@method("NSView", "viewWithTag:")
def _view_with_tag(R, obj, sel):
    want = R.x(2)

    def walk(o):
        v = view(R, o)
        if v.tag == want:
            return o
        for s in v.subviews:
            hit = walk(s)
            if hit:
                return hit
        return 0
    R.ret(walk(obj))


def _changed(R: Runtime, v: ViewState, layout: bool = False) -> None:
    if v.window:
        w = window(R, v.window)
        if w.native is not None:
            gui(R).update_view(w, v, layout)


@method("NSResponder", "becomeFirstResponder", "resignFirstResponder")
def _responder_yes(R, obj, sel):
    R.ret(1)


@method("NSControl", "initWithFrame:")
def _control_init(R, obj, sel):
    v = view(R, obj)
    v.frame = rect_args(R)
    c = R.class_of(obj)
    k = c
    while k is not None and k.name not in ("NSButton", "NSTextField", "NSSlider", "NSSecureTextField"):
        k = k.superclass
    v.kind = {"NSButton": "button", "NSTextField": "field", "NSSecureTextField": "field",
              "NSSlider": "slider"}.get(k.name if k else "", "view")
    v.editable = v.kind == "field"
    R.ret(obj)


@method("NSControl", "stringValue")
def _control_string(R, obj, sel):
    v = view(R, obj)
    if v.native is not None and v.kind == "field":
        v.text = gui(R).read_text(v)
    R.ret(new_string(R, v.text if v.kind != "slider" else repr(v.value)))


@method("NSControl", "setStringValue:", "setTitle:")
def _control_set_string(R, obj, sel):
    v = view(R, obj)
    v.text = py_str(R, R.x(2))
    _changed(R, v)


@method("NSButton", "title")
def _button_title(R, obj, sel):
    R.ret(new_string(R, view(R, obj).text))


@method("NSControl", "intValue", "integerValue")
def _control_int(R, obj, sel):
    v = view(R, obj)
    if v.kind == "slider":
        return R.ret(int(v.value) & 0xFFFFFFFFFFFFFFFF)
    try:
        R.ret(int(float((gui(R).read_text(v) if v.native is not None and v.kind == "field" else v.text) or 0))
              & 0xFFFFFFFFFFFFFFFF)
    except ValueError:
        R.ret(0)


@method("NSControl", "setIntValue:", "setIntegerValue:")
def _control_set_int(R, obj, sel):
    v = view(R, obj)
    n = struct.unpack("<q", struct.pack("<Q", R.x(2)))[0]
    if sel == "setIntValue:":
        n = struct.unpack("<i", struct.pack("<I", R.x(2) & 0xFFFFFFFF))[0]
    v.text, v.value = str(n), float(n)
    _changed(R, v)


@method("NSControl", "doubleValue", "floatValue")
def _control_double(R, obj, sel):
    v = view(R, obj)
    val = v.value
    if v.kind != "slider":
        try:
            val = float(v.text or 0)
        except ValueError:
            val = 0.0
    if sel == "floatValue":
        R.m.set_s(0, val)
    else:
        R.ret_d(val)


@method("NSControl", "setDoubleValue:", "setFloatValue:")
def _control_set_double(R, obj, sel):
    v = view(R, obj)
    v.value = R.f(0) if sel == "setFloatValue:" else R.d(0)
    v.text = ("%g" % v.value)
    _changed(R, v)


@method("NSControl", "target")
def _control_target(R, obj, sel):
    R.ret(view(R, obj).target)


@method("NSControl", "setTarget:")
def _control_set_target(R, obj, sel):
    view(R, obj).target = R.x(2)


@method("NSControl", "action")
def _control_action(R, obj, sel):
    a = view(R, obj).action
    R.ret(R.sel(a) if a else 0)


@method("NSControl", "setAction:")
def _control_set_action(R, obj, sel):
    view(R, obj).action = R.sel_name(R.x(2)) if R.x(2) else None


@method("NSControl", "font")
def _control_font(R, obj, sel):
    size, bold = view(R, obj).font
    R.ret(_font(R, size, bold))


@method("NSControl", "setFont:")
def _control_set_font(R, obj, sel):
    v = view(R, obj)
    v.font = R.state.get(R.x(2), (13.0, False))
    _changed(R, v, layout=True)


@method("NSControl", "isEnabled")
def _control_enabled(R, obj, sel):
    R.ret(1 if view(R, obj).enabled else 0)


@method("NSControl", "setEnabled:")
def _control_set_enabled(R, obj, sel):
    v = view(R, obj)
    v.enabled = bool(R.x(2) & 0xFF)
    _changed(R, v)


@method("NSControl", "setAlignment:")
def _control_align(R, obj, sel):
    v = view(R, obj)
    v.alignment = R.x(2)
    _changed(R, v)


@method("NSControl", "alignment")
def _control_alignment(R, obj, sel):
    R.ret(view(R, obj).alignment)


@method("NSControl", "sendAction:to:")
def _control_send_action(R, obj, sel):
    R.ret(1 if perform_action(R, R.sel_name(R.x(2)), R.x(3), obj) else 0)


@method("NSControl", "performClick:")
def _control_perform_click(R, obj, sel):
    activate_control(R, view(R, obj))


@method("NSControl", "sizeToFit")
def _control_size_to_fit(R, obj, sel):
    from .autolayout import intrinsic_size

    v = view(R, obj)
    w, h = intrinsic_size(R, v)
    R.send(obj, "setFrameSize:", fargs=(w if w >= 0 else v.frame[2], h if h >= 0 else v.frame[3]))


# ======================================================================= NSPopUpButton

def popup_titles(R: Runtime, v: ViewState) -> List[str]:
    if not v.menu:
        return []
    return [_item(R, i).title for i in _menu(R, v.menu).items if not _item(R, i).separator]


def _popup_items(R: Runtime, v: ViewState) -> List[int]:
    return [i for i in _menu(R, v.menu).items if not _item(R, i).separator] if v.menu else []


def popup_select(R: Runtime, v: ViewState, index: int, send_action: bool = False) -> None:
    items = _popup_items(R, v)
    v.selected = index if 0 <= index < len(items) else -1
    v.text = _item(R, items[v.selected]).title if v.selected >= 0 else ""
    if v.native is not None and v.window:
        gui(R).update_view(window(R, v.window), v)
    if send_action:
        it = _item(R, items[v.selected]) if v.selected >= 0 else None
        if it is not None and it.action:          # the item's own action, then the popup's
            perform_action(R, it.action, it.target, items[v.selected])
        if v.action:
            perform_action(R, v.action, v.target, v.obj)


def _popup_menu(R: Runtime, v: ViewState) -> int:
    if not v.menu:
        v.menu = R.send(R.send(R.host("NSMenu").addr, "alloc"), "initWithTitle:", new_string(R, ""))
    R.state[("popup-of-menu", v.menu)] = v.obj
    return v.menu


@method("NSPopUpButton", "initWithFrame:pullsDown:")
def _popup_init(R, obj, sel):
    v = view(R, obj)
    v.frame, v.kind = rect_args(R), "popup"
    _popup_menu(R, v)
    R.ret(obj)


@method("NSPopUpButton", "addItemWithTitle:", "addItemsWithTitles:", "insertItemWithTitle:atIndex:")
def _popup_add(R, obj, sel):
    v = view(R, obj)
    v.kind = "popup"
    menu = _popup_menu(R, v)
    titles = ([py_str(R, t) for t in R.state.get(R.x(2), [])] if sel == "addItemsWithTitles:"
              else [py_str(R, R.x(2))])
    for t in titles:
        it = R.send(R.send(R.host("NSMenuItem").addr, "alloc"), "initWithTitle:action:keyEquivalent:",
                    new_string(R, t), 0, new_string(R, ""))
        if sel.startswith("insert"):
            _menu(R, menu).items.insert(R.x(3), it)
        else:
            _menu(R, menu).items.append(it)
    if v.selected < 0:
        popup_select(R, v, 0)
    elif v.native is not None and v.window:
        gui(R).update_view(window(R, v.window), v)


@method("NSPopUpButton", "removeAllItems")
def _popup_clear(R, obj, sel):
    v = view(R, obj)
    _menu(R, _popup_menu(R, v)).items = []
    popup_select(R, v, -1)


@method("NSPopUpButton", "selectItemAtIndex:")
def _popup_select_index(R, obj, sel):
    popup_select(R, view(R, obj), R.x(2))


@method("NSPopUpButton", "selectItemWithTitle:")
def _popup_select_title(R, obj, sel):
    v = view(R, obj)
    titles = popup_titles(R, v)
    t = py_str(R, R.x(2))
    popup_select(R, v, titles.index(t) if t in titles else -1)


@method("NSPopUpButton", "selectItemWithTag:")
def _popup_select_tag(R, obj, sel):
    v = view(R, obj)
    tags = [_item(R, i).tag for i in _popup_items(R, v)]
    found = R.x(2) in tags
    popup_select(R, v, tags.index(R.x(2)) if found else -1)
    R.ret(1 if found else 0)


@method("NSPopUpButton", "selectItem:")
def _popup_select_item(R, obj, sel):
    v = view(R, obj)
    items = _popup_items(R, v)
    popup_select(R, v, items.index(R.x(2)) if R.x(2) in items else -1)


@method("NSPopUpButton", "indexOfSelectedItem")
def _popup_index(R, obj, sel):
    R.ret(view(R, obj).selected & 0xFFFFFFFFFFFFFFFF)


@method("NSPopUpButton", "selectedItem")
def _popup_selected_item(R, obj, sel):
    v = view(R, obj)
    items = _popup_items(R, v)
    R.ret(items[v.selected] if 0 <= v.selected < len(items) else 0)


@method("NSPopUpButton", "titleOfSelectedItem")
def _popup_selected_title(R, obj, sel):
    v = view(R, obj)
    R.ret(new_string(R, v.text) if v.selected >= 0 else 0)


@method("NSPopUpButton", "selectedTag")
def _popup_selected_tag(R, obj, sel):
    v = view(R, obj)
    items = _popup_items(R, v)
    R.ret(_item(R, items[v.selected]).tag & 0xFFFFFFFFFFFFFFFF if 0 <= v.selected < len(items) else -1 & 0xFFFFFFFFFFFFFFFF)


@method("NSPopUpButton", "numberOfItems")
def _popup_count(R, obj, sel):
    R.ret(len(_popup_items(R, view(R, obj))))


@method("NSPopUpButton", "itemTitles")
def _popup_titles(R, obj, sel):
    from .foundation import new_array

    R.ret(new_array(R, [new_string(R, t) for t in popup_titles(R, view(R, obj))]))


@method("NSPopUpButton", "itemAtIndex:")
def _popup_item_at(R, obj, sel):
    items = _popup_items(R, view(R, obj))
    R.ret(items[R.x(2)] if 0 <= R.x(2) < len(items) else 0)


@method("NSPopUpButton", "menu")
def _popup_get_menu(R, obj, sel):
    R.ret(_popup_menu(R, view(R, obj)))


@method("NSPopUpButton", "setMenu:")
def _popup_set_menu(R, obj, sel):
    v = view(R, obj)
    v.menu = R.x(2)
    popup_select(R, v, 0 if _popup_items(R, v) else -1)


@method("NSPopUpButton", "setPullsDown:", "setAutoenablesItems:", "synchronizeTitleAndSelectedItem")
def _popup_noop(R, obj, sel):
    pass


def select_radio(R: Runtime, v: ViewState) -> None:
    """Turn a radio button on, and off the others of its group (same superview, same action)."""
    for s in view(R, v.superview).subviews if v.superview else []:
        other = view(R, s)
        if other.kind == "radio" and other is not v and other.action == v.action and other.state:
            other.state = 0
            _changed(R, other)
    v.state = 1
    _changed(R, v)


def activate_control(R: Runtime, v: ViewState) -> None:
    """A click on a button (or Return in a field): update its state and send its action."""
    from .appkit_fields import control_value_changed

    if v.kind == "checkbox":
        v.state = 0 if v.state else 1
    elif v.kind == "radio":
        select_radio(R, v)
    elif v.kind == "button" and v.toggles:
        v.state = 0 if v.state else 1
        _changed(R, v)
    control_value_changed(R, v)
    if v.action:
        perform_action(R, v.action, v.target, v.obj)


def _make_control(R: Runtime, cls: int, kind: str, text: str, frame: Rect = (0, 0, 0, 0)) -> ViewState:
    obj = R.send(R.send(cls, "alloc"), "initWithFrame:", fargs=frame)
    v = view(R, obj)
    v.kind, v.text = kind, text
    v.editable = kind == "field"
    if kind == "button":
        v.frame = (0.0, 0.0, max(80.0, 14 + 8 * len(text)), 32.0)
    elif kind in ("label", "field"):
        v.frame = (0.0, 0.0, max(60.0, 9 + 8 * len(text)), 21.0)
    elif kind == "checkbox":
        v.frame = (0.0, 0.0, 30 + 8 * len(text), 18.0)
    return v


@classmethod_("NSTextField", "labelWithString:", "wrappingLabelWithString:")
def _label(R, cls, sel):
    R.ret(_make_control(R, cls, "label", py_str(R, R.x(2))).obj)


@classmethod_("NSTextField", "textFieldWithString:")
def _text_field(R, cls, sel):
    R.ret(_make_control(R, cls, "field", py_str(R, R.x(2))).obj)


@method("NSTextField", "setEditable:")
def _field_editable(R, obj, sel):
    v = view(R, obj)
    v.editable = bool(R.x(2) & 0xFF)
    if v.kind in ("field", "label"):
        v.kind = "field" if v.editable else "label"
    _changed(R, v, layout=True)


@method("NSTextField", "setTextColor:")
def _field_text_color(R, obj, sel):
    v = view(R, obj)
    v.text_color = R.state.get(R.x(2))
    _changed(R, v)


@method("NSTextField", "setPlaceholderString:")
def _field_placeholder(R, obj, sel):
    view(R, obj).placeholder = py_str(R, R.x(2))


@classmethod_("NSButton", "buttonWithTitle:target:action:")
def _button(R, cls, sel):
    v = _make_control(R, cls, "button", py_str(R, R.x(2)))
    v.target, v.action = R.x(3), R.sel_name(R.x(4)) if R.x(4) else None
    R.ret(v.obj)


@classmethod_("NSButton", "checkboxWithTitle:target:action:")
def _checkbox(R, cls, sel):
    v = _make_control(R, cls, "checkbox", py_str(R, R.x(2)))
    v.target, v.action = R.x(3), R.sel_name(R.x(4)) if R.x(4) else None
    R.ret(v.obj)


@method("NSButton", "state")
def _button_state(R, obj, sel):
    R.ret(view(R, obj).state)


@method("NSButton", "setState:")
def _button_set_state(R, obj, sel):
    v = view(R, obj)
    v.state = R.x(2)
    _changed(R, v)


# ======================================================================= colors, fonts, drawing

def _color(R: Runtime, rgba) -> int:
    obj = R.alloc(R.host("NSColor"))
    R.state[obj] = tuple(float(c) for c in rgba)
    return obj


@classmethod_("NSColor", "colorWithCalibratedRed:green:blue:alpha:", "colorWithRed:green:blue:alpha:",
              "colorWithSRGBRed:green:blue:alpha:", "colorWithDeviceRed:green:blue:alpha:",
              "colorWithDisplayP3Red:green:blue:alpha:")
def _color_rgba(R, cls, sel):
    R.ret(_color(R, (R.d(0), R.d(1), R.d(2), R.d(3))))


@classmethod_("NSColor", "colorWithWhite:alpha:", "colorWithCalibratedWhite:alpha:")
def _color_white(R, cls, sel):
    R.ret(_color(R, (R.d(0), R.d(0), R.d(0), R.d(1))))


_NAMED = {"blackColor": (0, 0, 0, 1), "whiteColor": (1, 1, 1, 1), "redColor": (1, 0, 0, 1),
          "greenColor": (0, 1, 0, 1), "blueColor": (0, 0, 1, 1), "grayColor": (.5, .5, .5, 1),
          "lightGrayColor": (2 / 3, 2 / 3, 2 / 3, 1), "darkGrayColor": (1 / 3, 1 / 3, 1 / 3, 1),
          "yellowColor": (1, 1, 0, 1), "orangeColor": (1, .5, 0, 1), "purpleColor": (.5, 0, .5, 1),
          "brownColor": (.6, .4, .2, 1), "cyanColor": (0, 1, 1, 1), "magentaColor": (1, 0, 1, 1),
          "clearColor": (0, 0, 0, 0), "systemRedColor": (1, .23, .19, 1), "systemOrangeColor": (1, .58, 0, 1),
          "systemYellowColor": (1, .8, 0, 1), "systemGreenColor": (.2, .78, .35, 1),
          "systemBlueColor": (0, .48, 1, 1), "systemPurpleColor": (.69, .32, .87, 1),
          "systemPinkColor": (1, .18, .33, 1), "systemTealColor": (.35, .78, .98, 1),
          "systemIndigoColor": (.35, .34, .84, 1), "systemGrayColor": (.56, .56, .58, 1),
          "labelColor": (0, 0, 0, .85), "secondaryLabelColor": (0, 0, 0, .5), "textColor": (0, 0, 0, 1),
          "controlTextColor": (0, 0, 0, .85), "windowBackgroundColor": (.925, .925, .925, 1),
          "controlBackgroundColor": (1, 1, 1, 1), "textBackgroundColor": (1, 1, 1, 1),
          "controlAccentColor": (0, .48, 1, 1), "separatorColor": (0, 0, 0, .1),
          "underPageBackgroundColor": (.59, .59, .59, 1), "selectedContentBackgroundColor": (0, .39, .88, 1),
          # the rest of the macOS 14 system colors (light appearance)
          "systemBrownColor": (.64, .52, .37, 1), "systemCyanColor": (.33, .75, .94, 1),
          "systemMintColor": (0, .78, .75, 1), "tertiaryLabelColor": (0, 0, 0, .26),
          "quaternaryLabelColor": (0, 0, 0, .1), "placeholderTextColor": (0, 0, 0, .25),
          "linkColor": (0, .41, .85, 1), "selectedTextColor": (0, 0, 0, 1),
          "selectedTextBackgroundColor": (.7, .84, 1, 1), "unemphasizedSelectedTextColor": (0, 0, 0, 1),
          "unemphasizedSelectedTextBackgroundColor": (.86, .86, .86, 1),
          "unemphasizedSelectedContentBackgroundColor": (.86, .86, .86, 1),
          "selectedControlColor": (.7, .84, 1, 1), "selectedControlTextColor": (0, 0, 0, .85),
          "alternateSelectedControlTextColor": (1, 1, 1, 1), "disabledControlTextColor": (0, 0, 0, .25),
          "controlColor": (1, 1, 1, 1), "gridColor": (.9, .9, .9, 1), "headerTextColor": (0, 0, 0, .85),
          "keyboardFocusIndicatorColor": (0, .4, 1, .5), "findHighlightColor": (1, 1, 0, 1),
          "highlightColor": (1, 1, 1, 1), "shadowColor": (0, 0, 0, 1), "scrubberTexturedBackgroundColor": (1, 1, 1, 1),
          "windowFrameTextColor": (0, 0, 0, .85), "selectedMenuItemTextColor": (1, 1, 1, 1),
          "systemFillColor": (0, 0, 0, .1), "secondarySystemFillColor": (0, 0, 0, .08),
          "tertiarySystemFillColor": (0, 0, 0, .05), "quaternarySystemFillColor": (0, 0, 0, .03),
          "quinarySystemFillColor": (0, 0, 0, .02), "textInsertionPointColor": (0, .48, 1, 1)}
for _sel, _rgba in _NAMED.items():
    classmethod_("NSColor", _sel)(lambda R, cls, sel, _c=_rgba: R.ret(_color(R, _c)))


@method("NSColor", "setFill")
def _color_set_fill(R, obj, sel):
    app_state(R).fill = R.state.get(obj, (0, 0, 0, 1))


@method("NSColor", "setStroke")
def _color_set_stroke(R, obj, sel):
    app_state(R).stroke = R.state.get(obj, (0, 0, 0, 1))


@method("NSColor", "set")
def _color_set(R, obj, sel):
    st = app_state(R)
    st.fill = st.stroke = R.state.get(obj, (0, 0, 0, 1))


@method("NSColor", "colorWithAlphaComponent:")
def _color_alpha(R, obj, sel):
    r, g, b, _a = R.state.get(obj, (0, 0, 0, 1))
    R.ret(_color(R, (r, g, b, R.d(0))))


@method("NSColor", "redComponent", "greenComponent", "blueComponent", "alphaComponent")
def _color_component(R, obj, sel):
    idx = {"redComponent": 0, "greenComponent": 1, "blueComponent": 2, "alphaComponent": 3}[sel]
    R.ret_d(R.state.get(obj, (0, 0, 0, 1))[idx])


@method("NSColor", "CGColor")
def _color_cg(R, obj, sel):
    R.ret(obj)


def _font(R: Runtime, size: float, bold: bool) -> int:
    obj = R.alloc(R.host("NSFont"))
    R.state[obj] = (size or 13.0, bold)
    return obj


@classmethod_("NSFont", "systemFontOfSize:", "userFontOfSize:", "messageFontOfSize:", "labelFontOfSize:",
              "controlContentFontOfSize:")
def _font_system(R, cls, sel):
    R.ret(_font(R, R.d(0), False))


@classmethod_("NSFont", "boldSystemFontOfSize:")
def _font_bold(R, cls, sel):
    R.ret(_font(R, R.d(0), True))


@classmethod_("NSFont", "systemFontOfSize:weight:", "monospacedSystemFontOfSize:weight:",
              "monospacedDigitSystemFontOfSize:weight:")
def _font_weight(R, cls, sel):
    R.ret(_font(R, R.d(0), R.d(1) >= 0.3))


@classmethod_("NSFont", "fontWithName:size:")
def _font_named(R, cls, sel):
    R.ret(_font(R, R.d(0), "bold" in py_str(R, R.x(2)).lower()))


@classmethod_("NSFont", "systemFontSize")
def _font_system_size(R, cls, sel):
    R.ret_d(13.0)


@method("NSFont", "pointSize")
def _font_size(R, obj, sel):
    R.ret_d(R.state.get(obj, (13.0, False))[0])


# ---------------------------------------------------------------- the painter (drawRect:)

def painter(R: Runtime):
    st = app_state(R)
    return st.painter


def to_device(R: Runtime, x: float, y: float) -> Tuple[float, float]:
    """A point in the view being drawn (AppKit coordinates) to device pixels (top-left origin)."""
    st = app_state(R)
    v = st.paint_view
    if v is None:
        return x, y
    ox, oy = getattr(v, "origin", (0.0, 0.0))
    return x - ox, (y - oy if v.flipped else v.frame[3] - (y - oy))


def device_rect(R: Runtime, r: Rect) -> Rect:
    x, y, w, h = r
    dx, dy = to_device(R, x, y + (0 if app_state(R).paint_view and app_state(R).paint_view.flipped else h))
    return (dx, dy, w, h)


@contextmanager
def painting(R: Runtime, v: ViewState, p):
    """While v is being drawn with painter p."""
    st = app_state(R)
    prev = (st.painter, st.paint_view, st.fill, st.stroke)
    st.painter, st.paint_view = p, v
    st.fill, st.stroke = (0, 0, 0, 1), (0, 0, 0, 1)
    try:
        yield
    finally:
        st.painter, st.paint_view, st.fill, st.stroke = prev


def paint_view(R: Runtime, v: ViewState, p) -> None:
    """Called by a backend: draw v against painter p, with the program's own -drawRect: if it has one."""
    with painting(R, v, p):
        if v.custom_draw:
            R.send(v.obj, "drawRect:", fargs=visible_rect(R, v))
        else:
            HOST_DRAW[v.kind](R, v, p)


@method("NSView", "drawRect:")
def _view_draw(R, obj, sel):
    """[super drawRect:] in a subclass of a view mactowin draws: draw it."""
    st = app_state(R)
    v = view(R, obj)
    if st.paint_view is v and st.painter is not None and v.kind in HOST_DRAW:
        HOST_DRAW[v.kind](R, v, st.painter)


@libc("NSRectFill", "NSRectFillUsingOperation")
def _ns_rect_fill(L):
    R = L.m.objc
    p = painter(R)
    if p is not None:
        p.fill_rect(device_rect(R, rect_args(R)), app_state(R).fill)


@libc("NSFrameRect")
def _ns_frame_rect(L):
    R = L.m.objc
    p = painter(R)
    if p is not None:
        p.stroke_rect(device_rect(R, rect_args(R)), app_state(R).fill, 1.0)


@libc("NSEraseRect")
def _ns_erase_rect(L):
    R = L.m.objc
    p = painter(R)
    if p is not None:
        p.fill_rect(device_rect(R, rect_args(R)), (1, 1, 1, 1))


class Path:
    def __init__(self):
        self.parts: List[tuple] = []      # ("rect", r) | ("oval", r) | ("round", r, rx, ry) | ("poly", pts, closed)
        self.current: List[Tuple[float, float]] = []
        self.line_width = 1.0

    def flush(self, closed: bool = False):
        if len(self.current) > 1:
            self.parts.append(("poly", list(self.current), closed))
        self.current = []


def _path(R: Runtime, obj: int) -> Path:
    p = R.state.get(obj)
    if not isinstance(p, Path):
        p = R.state[obj] = Path()
    return p


def _new_path(R: Runtime, part=None) -> int:
    obj = R.alloc(R.host("NSBezierPath"))
    p = _path(R, obj)
    if part:
        p.parts.append(part)
    return obj


@classmethod_("NSBezierPath", "bezierPath")
def _bp_new(R, cls, sel):
    R.ret(_new_path(R))


@classmethod_("NSBezierPath", "bezierPathWithRect:")
def _bp_rect(R, cls, sel):
    R.ret(_new_path(R, ("rect", rect_args(R))))


@classmethod_("NSBezierPath", "bezierPathWithOvalInRect:")
def _bp_oval(R, cls, sel):
    R.ret(_new_path(R, ("oval", rect_args(R))))


@classmethod_("NSBezierPath", "bezierPathWithRoundedRect:xRadius:yRadius:")
def _bp_round(R, cls, sel):
    R.ret(_new_path(R, ("round", rect_args(R), R.d(4), R.d(5))))


@classmethod_("NSBezierPath", "fillRect:")
def _bp_fill_rect(R, cls, sel):
    p = painter(R)
    if p is not None:
        p.fill_rect(device_rect(R, rect_args(R)), app_state(R).fill)


@classmethod_("NSBezierPath", "strokeRect:")
def _bp_stroke_rect(R, cls, sel):
    p = painter(R)
    if p is not None:
        p.stroke_rect(device_rect(R, rect_args(R)), app_state(R).stroke, 1.0)


@classmethod_("NSBezierPath", "strokeLineFromPoint:toPoint:")
def _bp_line(R, cls, sel):
    p = painter(R)
    if p is not None:
        p.polyline([to_device(R, R.d(0), R.d(1)), to_device(R, R.d(2), R.d(3))], app_state(R).stroke, 1.0, False)


@method("NSBezierPath", "moveToPoint:")
def _bp_move(R, obj, sel):
    p = _path(R, obj)
    p.flush()
    p.current = [(R.d(0), R.d(1))]


@method("NSBezierPath", "lineToPoint:", "curveToPoint:controlPoint1:controlPoint2:")
def _bp_lineto(R, obj, sel):
    _path(R, obj).current.append((R.d(0), R.d(1)))


@method("NSBezierPath", "closePath")
def _bp_close(R, obj, sel):
    _path(R, obj).flush(True)


@method("NSBezierPath", "appendBezierPathWithRect:")
def _bp_append_rect(R, obj, sel):
    _path(R, obj).parts.append(("rect", rect_args(R)))


@method("NSBezierPath", "appendBezierPathWithOvalInRect:")
def _bp_append_oval(R, obj, sel):
    _path(R, obj).parts.append(("oval", rect_args(R)))


@method("NSBezierPath", "lineWidth")
def _bp_line_width(R, obj, sel):
    R.ret_d(_path(R, obj).line_width)


@method("NSBezierPath", "setLineWidth:")
def _bp_set_line_width(R, obj, sel):
    _path(R, obj).line_width = R.d(0)


@method("NSBezierPath", "setLineCapStyle:", "setLineJoinStyle:", "setLineDash:count:phase:", "addClip",
        "setWindingRule:")
def _bp_noop(R, obj, sel):
    pass


def _draw_path(R: Runtime, obj: int, fill: bool) -> None:
    pnt = painter(R)
    if pnt is None:
        return
    path = _path(R, obj)
    path.flush()
    st = app_state(R)
    color = st.fill if fill else st.stroke
    for part in path.parts + ([("poly", path.current, False)] if len(path.current) > 1 else []):
        kind = part[0]
        if kind == "rect":
            (pnt.fill_rect if fill else lambda r, c: pnt.stroke_rect(r, c, path.line_width))(device_rect(R, part[1]), color)
        elif kind == "oval":
            pnt.oval(device_rect(R, part[1]), color, fill, path.line_width)
        elif kind == "round":
            pnt.round_rect(device_rect(R, part[1]), part[2], part[3], color, fill, path.line_width)
        elif kind == "poly":
            pts = [to_device(R, x, y) for x, y in part[1]]
            if fill:
                pnt.polygon(pts, color)
            else:
                pnt.polyline(pts, color, path.line_width, part[2])


@method("NSBezierPath", "fill")
def _bp_fill(R, obj, sel):
    _draw_path(R, obj, True)


@method("NSBezierPath", "stroke")
def _bp_stroke(R, obj, sel):
    _draw_path(R, obj, False)


@classmethod_("NSGraphicsContext", "currentContext")
def _gc_current(R, cls, sel):
    R.ret(R.data_cells.get("gctx") or R.data_cells.setdefault("gctx", R.alloc(R.by_addr[cls])))


@classmethod_("NSGraphicsContext", "saveGraphicsState", "restoreGraphicsState")
def _gc_state_class(R, cls, sel):
    pass


@method("NSGraphicsContext", "saveGraphicsState", "restoreGraphicsState", "setShouldAntialias:",
        "setImageInterpolation:", "setCompositingOperation:")
def _gc_state(R, obj, sel):
    pass


# ---------------------------------------------------------------- text drawing

def _text_attrs(R: Runtime, attrs: int):
    size, bold, color = 13.0, False, (0, 0, 0, 1)
    d = R.state.get(attrs) if attrs else None
    if isinstance(d, dict):
        for (_kind, key), (_k, val) in d.items():
            if key == "NSFont":
                size, bold = R.state.get(val, (13.0, False))
            elif key == "NSColor":
                color = R.state.get(val, color)
    return size, bold, color


@method("NSString", "drawAtPoint:withAttributes:")
def _str_draw_at(R, obj, sel):
    p = painter(R)
    if p is None:
        return
    size, bold, color = _text_attrs(R, R.x(2))
    x, y = R.d(0), R.d(1)
    v = app_state(R).paint_view
    dx, dy = to_device(R, x, y + (0 if v and v.flipped else size * 1.25))
    p.text(dx, dy, py_str(R, obj), size, bold, color)


@method("NSString", "drawInRect:withAttributes:")
def _str_draw_in(R, obj, sel):
    p = painter(R)
    if p is None:
        return
    size, bold, color = _text_attrs(R, R.x(2))
    dx, dy, _w, _h = device_rect(R, rect_args(R))
    p.text(dx, dy, py_str(R, obj), size, bold, color)


@method("NSString", "sizeWithAttributes:")
def _str_size(R, obj, sel):
    size, _bold, _c = _text_attrs(R, R.x(2))
    R.ret_d(len(py_str(R, obj)) * size * 0.55, size * 1.25)


def _attr_key(name: str):
    def provider(R: Runtime) -> int:
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, new_string(R, name))
        return cell
    return provider


for _sym, _key in {"_NSFontAttributeName": "NSFont", "_NSForegroundColorAttributeName": "NSColor",
                   "_NSBackgroundColorAttributeName": "NSBackgroundColor",
                   "_NSParagraphStyleAttributeName": "NSParagraphStyle",
                   "_NSApplicationDidFinishLaunchingNotification": "NSApplicationDidFinishLaunchingNotification",
                   "_NSWindowWillCloseNotification": "NSWindowWillCloseNotification",
                   "_NSApplicationWillTerminateNotification": "NSApplicationWillTerminateNotification"}.items():
    data_provider(_sym)(_attr_key(_key))


@data_provider("_NSApp")
def _nsapp_cell(R: Runtime) -> int:
    return R.m.alloc_data(8)


# ======================================================================= menus

class MenuState:
    def __init__(self, title=""):
        self.title = title
        self.items: List[int] = []
        self.autoenables = True


class MenuItemState:
    def __init__(self, title="", action=None, key=""):
        self.title, self.action, self.key = title, action, key
        self.target = 0
        self.submenu = 0
        self.separator = False
        self.tag = 0
        self.enabled = True


def _menu(R: Runtime, obj: int) -> MenuState:
    m = R.state.get(obj)
    if not isinstance(m, MenuState):
        m = R.state[obj] = MenuState()
        R.data_cells.setdefault("menus", []).append(obj)
    return m


def menu_of(R: Runtime, item: int) -> int:
    """The menu an item is in."""
    it = _item(R, item)
    known = getattr(it, "menu", 0)
    if known and item in _menu(R, known).items:
        return known
    it.menu = next((m for m in R.data_cells.get("menus", []) if item in _menu(R, m).items), 0)
    return it.menu


def _item(R: Runtime, obj: int) -> MenuItemState:
    it = R.state.get(obj)
    if not isinstance(it, MenuItemState):
        it = R.state[obj] = MenuItemState()
    return it


@method("NSMenu", "init", "initWithTitle:")
def _menu_init(R, obj, sel):
    _menu(R, obj).title = py_str(R, R.x(2)) if sel == "initWithTitle:" else ""
    R.ret(obj)


@method("NSMenu", "addItem:")
def _menu_add(R, obj, sel):
    _menu(R, obj).items.append(R.x(2))


@method("NSMenu", "addItemWithTitle:action:keyEquivalent:")
def _menu_add_titled(R, obj, sel):
    it = R.send(R.send(R.host("NSMenuItem").addr, "alloc"), "initWithTitle:action:keyEquivalent:",
                R.x(2), R.x(3), R.x(4))
    _menu(R, obj).items.append(it)
    R.ret(it)


@method("NSMenu", "itemArray")
def _menu_items(R, obj, sel):
    R.ret(new_array(R, list(_menu(R, obj).items)))


@method("NSMenu", "setAutoenablesItems:", "removeAllItems")
def _menu_noop(R, obj, sel):
    if sel == "removeAllItems":
        _menu(R, obj).items = []


@method("NSMenuItem", "initWithTitle:action:keyEquivalent:")
def _item_init(R, obj, sel):
    it = _item(R, obj)
    it.title = py_str(R, R.x(2))
    it.action = R.sel_name(R.x(3)) if R.x(3) else None
    it.key = py_str(R, R.x(4)) if R.x(4) else ""
    R.ret(obj)


@classmethod_("NSMenuItem", "separatorItem")
def _item_separator(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    _item(R, obj).separator = True
    R.ret(obj)


@method("NSMenuItem", "setSubmenu:")
def _item_set_submenu(R, obj, sel):
    _item(R, obj).submenu = R.x(2)


@method("NSMenuItem", "submenu")
def _item_submenu(R, obj, sel):
    R.ret(_item(R, obj).submenu)


@method("NSMenuItem", "setTarget:")
def _item_set_target(R, obj, sel):
    _item(R, obj).target = R.x(2)


@method("NSMenuItem", "setAction:")
def _item_set_action(R, obj, sel):
    _item(R, obj).action = R.sel_name(R.x(2)) if R.x(2) else ""


@method("NSMenuItem", "action")
def _item_action(R, obj, sel):
    a = _item(R, obj).action
    R.ret(R.sel(a) if a else 0)


@method("NSMenuItem", "target")
def _item_target(R, obj, sel):
    R.ret(_item(R, obj).target)


@method("NSMenuItem", "setTitle:")
def _item_set_title(R, obj, sel):
    _item(R, obj).title = py_str(R, R.x(2))


@method("NSMenuItem", "title")
def _item_title(R, obj, sel):
    R.ret(new_string(R, _item(R, obj).title))


@method("NSMenuItem", "setTag:")
def _item_set_tag(R, obj, sel):
    _item(R, obj).tag = R.x(2)


@method("NSMenuItem", "tag")
def _item_tag(R, obj, sel):
    R.ret(_item(R, obj).tag)


def menu_activated(R: Runtime, item_obj: int) -> None:
    it = _item(R, item_obj)
    popup = R.state.get(("popup-of-menu", menu_of(R, item_obj)))
    if popup:                                # chosen in a pop-up button's menu
        v = view(R, popup)
        items = _popup_items(R, v)
        return popup_select(R, v, items.index(item_obj) if item_obj in items else -1, send_action=True)
    if it.action:
        perform_action(R, it.action, it.target, item_obj)


# ======================================================================= alerts, screens, misc

@method("NSAlert", "init")
def _alert_init(R, obj, sel):
    R.state[obj] = {"message": "", "info": "", "buttons": []}
    R.ret(obj)


@method("NSAlert", "setMessageText:")
def _alert_message(R, obj, sel):
    R.state.setdefault(obj, {"message": "", "info": "", "buttons": []})["message"] = py_str(R, R.x(2))


@method("NSAlert", "setInformativeText:")
def _alert_info(R, obj, sel):
    R.state.setdefault(obj, {"message": "", "info": "", "buttons": []})["info"] = py_str(R, R.x(2))


@method("NSAlert", "addButtonWithTitle:")
def _alert_button(R, obj, sel):
    R.state.setdefault(obj, {"message": "", "info": "", "buttons": []})["buttons"].append(py_str(R, R.x(2)))
    R.ret(0)


@method("NSAlert", "setAlertStyle:", "setIcon:", "setShowsSuppressionButton:")
def _alert_noop(R, obj, sel):
    pass


@method("NSAlert", "runModal")
def _alert_run(R, obj, sel):
    a = R.state.get(obj, {"message": "", "info": "", "buttons": []})
    index = gui(R).message_box(a["message"], a["info"], a["buttons"] or ["OK"])
    R.ret(1000 + index)   # NSAlertFirstButtonReturn + n


@classmethod_("NSScreen", "mainScreen")
def _screen_main(R, cls, sel):
    R.ret(R.data_cells.get("screen") or R.data_cells.setdefault("screen", R.alloc(R.by_addr[cls])))


@classmethod_("NSScreen", "screens")
def _screens(R, cls, sel):
    R.ret(new_array(R, [R.send(cls, "mainScreen")]))


@method("NSScreen", "frame", "visibleFrame")
def _screen_frame(R, obj, sel):
    R.ret_d(*SCREEN)


@method("NSScreen", "backingScaleFactor")
def _screen_scale(R, obj, sel):
    R.ret_d(1.0)


@classmethod_("NSWorkspace", "sharedWorkspace")
def _workspace(R, cls, sel):
    R.ret(R.data_cells.get("ws") or R.data_cells.setdefault("ws", R.alloc(R.by_addr[cls])))


@method("NSWorkspace", "openURL:")
def _workspace_open(R, obj, sel):
    import webbrowser

    url = py_str(R, R.send(R.x(2), "absoluteString")) if R.x(2) else ""
    if url:
        webbrowser.open(url)
    R.ret(1)


@classmethod_("NSRunningApplication", "currentApplication")
def _running_app(R, cls, sel):
    R.ret(R.data_cells.get("runapp") or R.data_cells.setdefault("runapp", R.alloc(R.by_addr[cls])))


@method("NSRunningApplication", "activateWithOptions:")
def _running_activate(R, obj, sel):
    R.ret(1)


__all__ = ["app_state", "gui", "view", "window", "window_rect", "paint_view", "activate_control", "close_window",
           "window_should_close", "menu_activated", "terminate", "ViewState", "WindowState",
           "MenuState", "MenuItemState"]

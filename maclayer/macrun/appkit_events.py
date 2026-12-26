"""Events: NSEvent, hit testing, the responder chain, first responders, key equivalents, event monitors
and tracking loops (-nextEventMatchingMask:...).

A backend reports what the user did with mouse(), wheel() and key(). Each becomes an NSEvent that goes the
way AppKit sends it: monitors, -[NSApplication sendEvent:], -[NSWindow sendEvent:], then the view under the
pointer or the first responder. While the program itself waits for events (a tracking loop in -mouseDown:),
they are queued for it instead.
"""

from __future__ import annotations

import time
from typing import List, Optional

from . import appkit
from .appkit import app_state, gui, perform_action, view, window
from .appkit_extras import from_window, to_window
from .foundation import new_string, py_str
from .foundation_collections import _cls_new, _new
from .objc import Runtime, call_block, method

DOWN, UP, RIGHT_DOWN, RIGHT_UP, MOVED, DRAGGED, RIGHT_DRAGGED, ENTERED, EXITED, KEY_DOWN, KEY_UP, FLAGS = range(1, 13)
WHEEL = 22
SHIFT, CONTROL, OPTION, COMMAND = 1 << 17, 1 << 18, 1 << 19, 1 << 20
FUNCTION_KEY = 1 << 23

_MOUSE_SEL = {DOWN: "mouseDown:", UP: "mouseUp:", RIGHT_DOWN: "rightMouseDown:", RIGHT_UP: "rightMouseUp:",
              MOVED: "mouseMoved:", DRAGGED: "mouseDragged:", RIGHT_DRAGGED: "rightMouseDragged:",
              ENTERED: "mouseEntered:", EXITED: "mouseExited:", 25: "otherMouseDown:", 26: "otherMouseUp:",
              27: "otherMouseDragged:"}

# name -> (macOS virtual key code, the character AppKit reports)
KEYS = {"return": (36, "\r"), "tab": (48, "\t"), "delete": (51, "\x7f"), "escape": (53, "\x1b"),
        "space": (49, " "), "forwarddelete": (117, "\uf728"), "home": (115, "\uf729"), "end": (119, "\uf72b"),
        "pageup": (116, "\uf72c"), "pagedown": (121, "\uf72d"), "left": (123, "\uf702"), "right": (124, "\uf703"),
        "down": (125, "\uf701"), "up": (126, "\uf700"),
        **{f"f{i + 1}": (c, chr(0xF704 + i)) for i, c in enumerate(
            (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111))}}
_LETTERS = dict(zip("asdfhgzxcv", range(10)), b=11, q=12, w=13, e=14, r=15, y=16, t=17, o=31, u=32, i=34, p=35, l=37,
                j=38, k=40, n=45, m=46)
_LETTERS.update({"1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
                 "0": 29, "]": 30, "[": 33, "'": 39, ";": 41, "\\": 42, ",": 43, "/": 44, ".": 47, "`": 50})


class Events:
    """What the pointer and keyboard are doing."""

    def __init__(self):
        self.current = 0
        self.queue: List[int] = []
        self.waiting = 0                  # tracking loops in progress
        self.captured = 0                 # the view that got mouse down: drags and the release go there
        self.gestures: List[int] = []     # the recognizers that hear of the mouse until it is let go
        self.hover = 0
        self.pointer = (0.0, 0.0)         # on the screen
        self.buttons = 0
        self.flags = 0
        self.last_click = (0.0, 0.0, 0.0, 0)      # when, where, how many
        self.number = 0


def events(R: Runtime) -> Events:
    st = R.data_cells.get("events")
    if st is None:
        st = R.data_cells["events"] = Events()
    return st


def new_event(R: Runtime, kind: int, win: int = 0, **info) -> int:
    ev = R.alloc(R.host("NSEvent"))
    st = events(R)
    st.number += 1
    R.state[ev] = {"type": kind, "window": win, "location": (0.0, 0.0), "flags": st.flags, "clicks": 0, "chars": "",
                   "time": time.monotonic(), "number": st.number, **info}
    return ev


def _info(R: Runtime, ev: int) -> dict:
    e = R.state.get(ev)
    return e if isinstance(e, dict) else {}


# ======================================================================= what the backends report

def _click_count(R: Runtime, x: float, y: float) -> int:
    st = events(R)
    now = getattr(app_state(R).backend, "now", None) or time.monotonic()
    when, px, py, n = st.last_click
    n = n + 1 if now - when <= 0.5 and abs(px - x) < 5 and abs(py - y) < 5 else 1
    st.last_click = (now, x, y, n)
    return n


def mouse(R: Runtime, w, what: str, x: float, y: float, button: int = 0, clicks: int = 0,
          flags: Optional[int] = None) -> None:
    """The pointer did something at (x, y) in window w's content (y down). what: down, up, drag, move."""
    st = events(R)
    if flags is not None:
        st.flags = flags
    loc = (x, w.frame[3] - y)
    st.pointer = (w.frame[0] + loc[0], w.frame[1] + loc[1])
    if what == "down":
        st.buttons |= 1 << button
        clicks = clicks or _click_count(R, x, y)
    elif what == "up":
        st.buttons &= ~(1 << button)
        clicks = clicks or st.last_click[3]
    kind = {"down": (DOWN, RIGHT_DOWN, 25), "up": (UP, RIGHT_UP, 26), "drag": (DRAGGED, RIGHT_DRAGGED, 27),
            "move": (MOVED, MOVED, MOVED)}[what][min(button, 2)]
    if kind == MOVED:
        _hover(R, w, loc)
    post(R, new_event(R, kind, w.obj, location=loc, clicks=clicks, button=button))


def wheel(R: Runtime, w, x: float, y: float, dx: float, dy: float) -> None:
    """The wheel turned: dy > 0 scrolls toward the top, in lines."""
    post(R, new_event(R, WHEEL, w.obj, location=(x, w.frame[3] - y), dx=dx, dy=dy))


def key(R: Runtime, w, name: str, flags: int = 0, text: Optional[str] = None, up: bool = False,
        repeat: bool = False) -> None:
    """A key: one of KEYS, or a character. text: what it types, when that is not the character itself."""
    st = events(R)
    st.flags = flags
    if name in KEYS:
        code, chars = KEYS[name]
        if name not in ("return", "tab", "delete", "escape", "space"):
            flags |= FUNCTION_KEY
    else:
        code, chars = _LETTERS.get(name.lower(), 0), name
    if text is None:
        text = chr(ord(chars.lower()) - 96) if flags & CONTROL and len(chars) == 1 and "a" <= chars.lower() <= "z" \
            else chars
    post(R, new_event(R, KEY_UP if up else KEY_DOWN, w.obj if w else 0, chars=text, plain=chars, keycode=code,
                      flags=flags, repeat=repeat))


def post(R: Runtime, ev: int) -> None:
    from .appkit_cursor import away
    from .appkit_drag import feed

    if feed(R, ev):                        # (something is being dragged)
        return
    if _info(R, ev).get("type") not in (MOVED, KEY_UP, FLAGS):
        away(R)
    st = events(R)
    if st.waiting:
        st.queue.append(ev)
    else:
        dispatch(R, ev)


def dispatch(R: Runtime, ev: int) -> None:
    """Send an event through the monitors and the application."""
    st = events(R)
    e = _info(R, ev)
    for mask, block, is_global in list(R.data_cells.get("event_monitors", {}).values()):
        if not is_global and mask >> e.get("type", 0) & 1 and block:
            ev = call_block(R, block, ev)
            if not ev:
                return                             # the monitor swallowed it
    R.garbage.input = time.perf_counter()
    before, st.current = st.current, ev
    try:
        app = app_state(R).app or R.send(R.host("NSApplication").addr, "sharedApplication")
        R.send(app, "sendEvent:", ev)
    finally:
        st.current = before


def _hover(R: Runtime, w, loc) -> None:
    """Tracking areas: mouseEntered: and mouseExited: for their owners."""
    inside = R.data_cells.setdefault("tracking-inside", {})
    for obj, area in list(R.data_cells.get("tracking", {}).items()):
        v = view(R, area["view"])
        if v.window != w.obj:
            continue
        x, y = from_window(R, v.obj, *loc)
        r = area["rect"] if not area["options"] & 0x200 else (*v.origin, v.frame[2], v.frame[3])   # inVisibleRect
        now = not appkit.is_hidden(R, v) and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]
        if now == inside.get(obj, False):
            continue
        inside[obj] = now
        sel = "mouseEntered:" if now else "mouseExited:"
        if now and area["options"] & 4 and area["owner"] and R.responds(area["owner"], "cursorUpdate:"):
            R.send(area["owner"], "cursorUpdate:", new_event(R, 17, w.obj, location=loc, area=obj))
        if area["options"] & 1 and area["owner"] and R.responds(area["owner"], sel):
            R.send(area["owner"], sel, new_event(R, ENTERED if now else EXITED, w.obj, location=loc, area=obj))


# ======================================================================= NSApplication, NSWindow

@method("NSApplication", "sendEvent:")
def _app_send_event(R, obj, sel):
    ev = R.x(2)
    e = _info(R, ev)
    if e.get("type") == KEY_DOWN and e["flags"] & (COMMAND | CONTROL | FUNCTION_KEY) and key_equivalent(R, ev):
        return
    win = e.get("window", 0)
    if win:
        R.send(win, "sendEvent:", ev)


@method("NSApplication", "currentEvent")
def _app_current(R, obj, sel):
    R.ret(events(R).current)


@method("NSWindow", "currentEvent")
def _win_current(R, obj, sel):
    R.ret(events(R).current)


@method("NSApplication", "postEvent:atStart:")
def _app_post(R, obj, sel):
    st = events(R)
    if st.waiting:
        st.queue.insert(0 if R.x(3) & 0xFF else len(st.queue), R.x(2))
    elif R.x(2):
        ev = R.x(2)
        gui(R).after(0.0, lambda: dispatch(R, ev))


@method("NSWindow", "postEvent:atStart:")
def _win_post(R, obj, sel):
    R.send(R.send(R.host("NSApplication").addr, "sharedApplication"), "postEvent:atStart:", R.x(2), R.x(3))


def next_event(R: Runtime, mask: int, until: Optional[float], dequeue: bool) -> int:
    """The next event in mask, running the program's timers and work until it comes (until: a time, or
    None for as long as it takes)."""
    st = events(R)
    backend = gui(R)

    def ready():
        return any(mask >> _info(R, e).get("type", 0) & 1 for e in st.queue)
    st.waiting += 1
    try:
        if not ready() and (until is None or until > time.time()):
            backend.run_until(ready, until)
    finally:
        st.waiting -= 1
    for e in list(st.queue):
        if mask >> _info(R, e).get("type", 0) & 1:
            if dequeue:
                st.queue.remove(e)
                st.current = e
            return e
    if not st.waiting:
        for e in st.queue:                 # nobody asked for these: they go the usual way
            backend.after(0.0, lambda e=e: dispatch(R, e))
        st.queue.clear()
    return 0


@method("NSApplication", "nextEventMatchingMask:untilDate:inMode:dequeue:")
def _app_next(R, obj, sel):
    from .foundation_time import date_value

    until = date_value(R, R.x(3)) if R.x(3) else time.time()
    R.ret(next_event(R, R.x(2), None if until > time.time() + 1e6 else until, bool(R.x(5) & 0xFF)))


@method("NSWindow", "nextEventMatchingMask:untilDate:inMode:dequeue:", "nextEventMatchingMask:")
def _win_next(R, obj, sel):
    if sel == "nextEventMatchingMask:":
        return R.ret(next_event(R, R.x(2), None, True))
    _app_next(R, obj, sel)


@method("NSWindow", "trackEventsMatchingMask:timeout:mode:handler:")
def _win_track(R, obj, sel):
    mask, block, timeout = R.x(2), R.x(4), R.d(0)
    stop = R.m.libc.malloc_(8)
    R.m.put_u64(stop, 0)
    until = None if timeout > 1e6 else time.time() + max(0.0, timeout)
    while not R.m.read(stop, 1)[0]:
        ev = next_event(R, mask, until, True)
        call_block(R, block, ev, stop)
        if not ev:
            break


@method("NSApplication", "discardEventsMatchingMask:beforeEvent:")
def _app_discard(R, obj, sel):
    st = events(R)
    st.queue = [e for e in st.queue if not R.x(2) >> _info(R, e).get("type", 0) & 1]


@method("NSWindow", "discardEventsMatchingMask:beforeEvent:")
def _win_discard(R, obj, sel):
    _app_discard(R, obj, sel)


def hit_view(R: Runtime, w, loc) -> int:
    """The view under a point of the window (y up), asking the program's own -hitTest: where it has one."""
    for root in appkit.roots(w):
        hit = R.send(root, "hitTest:", fargs=loc)
        if hit:
            return hit
    return 0


@method("NSView", "hitTest:")
def _view_hit_test(R, obj, sel):
    v = view(R, obj)
    x, y = R.d(0), R.d(1)                              # in the superview's coordinates
    if v.hidden:
        return R.ret(0)
    fx, fy, fw, fh = v.frame
    inside = fx <= x < fx + fw and fy <= y < fy + fh
    if not inside:
        return R.ret(0)
    parent = view(R, v.superview) if v.superview else None
    lx, ly = x - fx, y - fy
    if v.flipped != (parent.flipped if parent is not None else False):
        ly = fh - ly
    lx, ly = lx + v.origin[0], ly + v.origin[1]
    for s in reversed(v.subviews):
        sv = view(R, s)
        if sv.hidden:
            continue
        found = R.lookup(R.class_of(s), "hitTest:")
        sx, sy, sw, sh = sv.frame
        if found and found[0] == "guest" or sx <= lx < sx + sw and sy <= ly < sy + sh:
            hit = R.send(s, "hitTest:", fargs=(lx, ly))
            if hit:
                return R.ret(hit)
    R.ret(obj)


@method("NSWindow", "sendEvent:")
def _win_send_event(R, obj, sel):
    st = events(R)
    ev = R.x(2)
    e = _info(R, ev)
    kind = e.get("type", 0)
    w = window(R, obj)
    if kind in (KEY_DOWN, KEY_UP, FLAGS):
        target = R.state.get(("first-responder", obj), 0) or obj
        name = {KEY_DOWN: "keyDown:", KEY_UP: "keyUp:", FLAGS: "flagsChanged:"}[kind]
        return R.send(target, name, ev)
    if kind == WHEEL:
        hit = hit_view(R, w, e["location"])
        if hit:
            R.send(hit, "scrollWheel:", ev)
        return
    name = _MOUSE_SEL.get(kind)
    if name is None:
        return
    from .appkit_cursor import moved
    from .gestures import begins, feed as feed_gestures

    if kind in (DOWN, RIGHT_DOWN, 25):
        from .appkit_popover import pressed

        pressed(R, obj)
        hit = hit_view(R, w, e["location"])
        if not hit:
            return
        if kind == DOWN:
            from .appkit_table import takes_click

            hit = takes_click(R, hit, e)
        if kind == DOWN and R.state.get(("first-responder", obj), 0) != hit and \
                R.send(hit, "acceptsFirstResponder") & 0xFF:
            R.send(obj, "makeFirstResponder:", hit)
        st.captured, st.gestures = hit, begins(R, hit, ev)
        if st.gestures and feed_gestures(R, st.gestures, name, ev, e, False):
            return
        if kind == RIGHT_DOWN and _context_menu(R, hit, ev):
            return
        return R.send(hit, name, ev)
    if kind == MOVED:
        hit = hit_view(R, w, e["location"])
        moved(R, w, hit, e["location"])
    else:
        hit = st.captured or hit_view(R, w, e["location"])
        if kind in (UP, RIGHT_UP, 26):
            st.captured = 0
        if st.gestures and feed_gestures(R, st.gestures, name, ev, e, kind in (UP, RIGHT_UP, 26)):
            return
    if hit:
        R.send(hit, name, ev)


def _context_menu(R: Runtime, hit: int, ev: int) -> bool:
    cur = hit
    while cur:
        menu = R.send(cur, "menuForEvent:", ev)
        if menu:
            pop_up(R, menu, ev, cur)
            return True
        cur = view(R, cur).superview
    return False


def menu_filled(R: Runtime, menu: int) -> int:
    """Lets a menu's delegate fill it in, before it shows or a key is looked for in it. Returns the delegate."""
    delegate = R.send(menu, "delegate") if R.responds(menu, "delegate") else 0
    if delegate and R.responds(delegate, "menuNeedsUpdate:"):
        R.send(delegate, "menuNeedsUpdate:", menu)
    elif delegate and R.responds(delegate, "numberOfItemsInMenu:") and \
            R.responds(delegate, "menu:updateItem:atIndex:shouldCancel:"):
        want = R.send(delegate, "numberOfItemsInMenu:", menu)
        items = appkit._menu(R, menu).items
        if want < 0x7FFFFFFF:
            del items[want:]
            while len(items) < want:
                items.append(R.send(R.send(R.host("NSMenuItem").addr, "alloc"), "init"))
            for i, item in enumerate(list(items)):
                if not R.send(delegate, "menu:updateItem:atIndex:shouldCancel:", menu, item, i, 0) & 0xFF:
                    break
    return delegate


def menu_opens(R: Runtime, menu: int) -> int:
    delegate = menu_filled(R, menu)
    if delegate and R.responds(delegate, "menuWillOpen:"):
        R.send(delegate, "menuWillOpen:", menu)
    return delegate


def pop_up(R: Runtime, menu: int, ev: int = 0, owner: int = 0) -> None:
    """Show a menu at the pointer; scripts pick from it with menu:<title>."""
    delegate = menu_opens(R, menu)
    gui(R).show_context_menu(menu)
    if delegate and R.responds(delegate, "menuDidClose:"):
        R.send(delegate, "menuDidClose:", menu)


@_new("NSView", "menuForEvent:")
def _view_menu_for_event(R, obj, sel):
    R.ret(R.state.get(("menu", obj), 0))


@_cls_new("NSMenu", "popUpContextMenu:withEvent:forView:", "popUpContextMenu:withEvent:forView:withFont:")
def _menu_pop_up(R, cls, sel):
    pop_up(R, R.x(2), R.x(3), R.x(4))


@_new("NSMenu", "popUpMenuPositioningItem:atLocation:inView:")
def _menu_pop_up_at(R, obj, sel):
    pop_up(R, obj)
    R.ret(1)


# ======================================================================= the responder chain

def _next(R: Runtime, obj: int) -> int:
    """-nextResponder: what was set, else the superview, the window, its controller, the application."""
    explicit = R.state.get(("next-responder", obj))
    if explicit is not None:
        return explicit
    if R.is_kind(obj, "NSView"):
        v = view(R, obj)
        vc = R.state.get(("view-controller", obj), 0)
        return vc or v.superview or v.window
    if R.is_kind(obj, "NSViewController"):
        mine = R.state.get(("vc", obj), {}).get("view", 0)
        v = view(R, mine) if mine else None
        return (v.superview or v.window) if v else 0
    if R.is_kind(obj, "NSWindow"):
        return R.send(obj, "windowController") if R.responds(obj, "windowController") else 0
    return 0


@method("NSResponder", "nextResponder")
def _resp_next(R, obj, sel):
    R.ret(_next(R, obj))


@method("NSResponder", "setNextResponder:")
def _resp_set_next(R, obj, sel):
    R.state[("next-responder", obj)] = R.x(2)


@method("NSResponder", "mouseDown:", "mouseUp:", "mouseDragged:", "keyDown:", "keyUp:", "rightMouseDown:",
        "rightMouseUp:", "rightMouseDragged:", "otherMouseDown:", "otherMouseUp:", "otherMouseDragged:", "scrollWheel:",
        "mouseMoved:", "mouseEntered:", "mouseExited:", "flagsChanged:", "cursorUpdate:", "magnifyWithEvent:",
        "rotateWithEvent:", "swipeWithEvent:", "pressureChangeWithEvent:", "beginGestureWithEvent:",
        "endGestureWithEvent:", "smartMagnifyWithEvent:", "tabletPoint:", "tabletProximity:", "helpRequested:",
        "touchesBeganWithEvent:", "touchesMovedWithEvent:", "touchesEndedWithEvent:", "touchesCancelledWithEvent:")
def _resp_forward(R, obj, sel):
    """An event nobody here handles goes to the next responder."""
    up = R.send(obj, "nextResponder")
    if up and R.responds(up, sel):
        R.send(up, sel, R.x(2))
    elif sel == "keyDown:":
        R.send(obj, "noResponderFor:", R.sel(sel))


@method("NSResponder", "acceptsFirstResponder", "acceptsFirstMouse:", "performMnemonic:", "shouldBeTreatedAsInkEvent:",
        "wantsPeriodicDraggingUpdates", "wantsScrollEventsForSwipeTrackingOnAxis:")
def _resp_no(R, obj, sel):
    R.ret(0)


@method("NSResponder", "noResponderFor:", "flushBufferedKeyEvents")
def _resp_nobody(R, obj, sel):
    pass


@method("NSResponder", "undoManager")
def _resp_undo(R, obj, sel):
    cur = R.send(obj, "nextResponder")
    if cur:
        return R.ret(R.send(cur, "undoManager"))
    R.ret(0)


@method("NSWindow", "undoManager")
def _win_undo(R, obj, sel):
    d = window(R, obj).delegate
    if d and R.responds(d, "windowWillReturnUndoManager:"):
        got = R.send(d, "windowWillReturnUndoManager:", obj)
        if got:
            return R.ret(got)
    key_ = ("undo-manager", obj)
    if key_ not in R.state:
        R.state[key_] = R.send(R.send(R.host("NSUndoManager").addr, "alloc"), "init")
    R.ret(R.state[key_])


@method("NSResponder", "tryToPerform:with:")
def _resp_try(R, obj, sel):
    name, arg = R.sel_name(R.x(2)), R.x(3)
    if R.responds(obj, name):
        R.send(obj, name, arg)
        return R.ret(1)
    up = R.send(obj, "nextResponder")
    R.ret(R.send(up, "tryToPerform:with:", R.x(2), arg) if up else 0)


@method("NSResponder", "doCommandBySelector:")
def _resp_command(R, obj, sel):
    name = R.sel_name(R.x(2))
    if R.responds(obj, name):
        return R.send(obj, name, 0)
    up = R.send(obj, "nextResponder")
    if up and R.is_kind(up, "NSResponder"):
        R.send(up, "doCommandBySelector:", R.x(2))
    else:
        R.send(obj, "noResponderFor:", R.x(2))


# the standard key bindings: (character without modifiers, modifiers that matter) -> command
_BINDINGS = {
    ("\r", 0): "insertNewline:", ("\n", 0): "insertNewline:", ("\x03", 0): "insertNewline:",
    ("\r", OPTION): "insertNewlineIgnoringFieldEditor:", ("\r", CONTROL): "insertLineBreak:",
    ("\t", 0): "insertTab:", ("\t", SHIFT): "insertBacktab:", ("\x19", SHIFT): "insertBacktab:",
    ("\t", OPTION): "insertTabIgnoringFieldEditor:",
    ("\x7f", 0): "deleteBackward:", ("\x7f", SHIFT): "deleteBackward:", ("\x7f", OPTION): "deleteWordBackward:",
    ("\x7f", COMMAND): "deleteToBeginningOfLine:", ("\uf728", 0): "deleteForward:",
    ("\uf728", OPTION): "deleteWordForward:", ("\x1b", 0): "cancelOperation:",
    ("\uf702", 0): "moveLeft:", ("\uf703", 0): "moveRight:", ("\uf700", 0): "moveUp:", ("\uf701", 0): "moveDown:",
    ("\uf702", SHIFT): "moveLeftAndModifySelection:", ("\uf703", SHIFT): "moveRightAndModifySelection:",
    ("\uf700", SHIFT): "moveUpAndModifySelection:", ("\uf701", SHIFT): "moveDownAndModifySelection:",
    ("\uf702", OPTION): "moveWordLeft:", ("\uf703", OPTION): "moveWordRight:",
    ("\uf702", OPTION | SHIFT): "moveWordLeftAndModifySelection:",
    ("\uf703", OPTION | SHIFT): "moveWordRightAndModifySelection:",
    ("\uf702", COMMAND): "moveToLeftEndOfLine:", ("\uf703", COMMAND): "moveToRightEndOfLine:",
    ("\uf702", COMMAND | SHIFT): "moveToLeftEndOfLineAndModifySelection:",
    ("\uf703", COMMAND | SHIFT): "moveToRightEndOfLineAndModifySelection:",
    ("\uf700", COMMAND): "moveToBeginningOfDocument:", ("\uf701", COMMAND): "moveToEndOfDocument:",
    ("\uf700", COMMAND | SHIFT): "moveToBeginningOfDocumentAndModifySelection:",
    ("\uf701", COMMAND | SHIFT): "moveToEndOfDocumentAndModifySelection:",
    ("\uf729", 0): "scrollToBeginningOfDocument:", ("\uf72b", 0): "scrollToEndOfDocument:",
    ("\uf72c", 0): "scrollPageUp:", ("\uf72d", 0): "scrollPageDown:",
    ("\uf72c", OPTION): "pageUp:", ("\uf72d", OPTION): "pageDown:",
    ("a", CONTROL): "moveToBeginningOfParagraph:", ("e", CONTROL): "moveToEndOfParagraph:",
    ("b", CONTROL): "moveBackward:", ("f", CONTROL): "moveForward:", ("p", CONTROL): "moveUp:",
    ("n", CONTROL): "moveDown:", ("d", CONTROL): "deleteForward:", ("h", CONTROL): "deleteBackward:",
    ("k", CONTROL): "deleteToEndOfParagraph:", ("o", CONTROL): "insertNewlineIgnoringFieldEditor:",
    ("t", CONTROL): "transpose:", ("y", CONTROL): "yank:", ("l", CONTROL): "centerSelectionInVisibleArea:",
}


@method("NSResponder", "interpretKeyEvents:")
def _resp_interpret(R, obj, sel):
    for ev in list(R.state.get(R.x(2)) or []):
        interpret(R, obj, ev)


def interpret(R: Runtime, obj: int, ev: int) -> bool:
    """What a key press means to the text system: a command, or text. False if neither."""
    e = _info(R, ev)
    flags = e.get("flags", 0) & (SHIFT | CONTROL | OPTION | COMMAND)
    plain = e.get("plain", e.get("chars", ""))
    command = _BINDINGS.get((plain, flags)) or _BINDINGS.get((plain.lower(), flags & ~SHIFT)) \
        if plain and (flags or not plain.isprintable() or "\uf700" <= plain <= "\uf8ff") else None
    if command:
        R.send(obj, "doCommandBySelector:", R.sel(command))
        return True
    if not e.get("chars") or flags & (COMMAND | CONTROL) or "\uf700" <= e["chars"][0] <= "\uf8ff":
        return False
    s = new_string(R, e["chars"])
    if R.responds(obj, "insertText:replacementRange:"):
        R.send(obj, "insertText:replacementRange:", s, 0x7FFFFFFFFFFFFFFF, 0)
    elif R.responds(obj, "insertText:"):
        R.send(obj, "insertText:", s)
    return True


# ======================================================================= key equivalents

def _matches(R: Runtime, key_: str, mask: int, ev: dict) -> bool:
    if not key_:
        return False
    flags = ev["flags"] & (SHIFT | CONTROL | OPTION | COMMAND)
    typed = ev.get("plain", "")
    if key_ != key_.lower():                 # "S" with Command means Shift-Command-S
        mask |= SHIFT
    if key_.isalpha() or typed.isalpha():
        return typed.lower() == key_.lower() and flags == mask & (SHIFT | CONTROL | OPTION | COMMAND)
    return typed == key_ and flags | SHIFT == mask & (SHIFT | CONTROL | OPTION | COMMAND) | SHIFT


def menu_key(R: Runtime, menu: int, ev: dict) -> bool:
    """Perform the item of a menu (or its submenus) whose key equivalent was pressed."""
    menu_filled(R, menu)
    for item in list(appkit._menu(R, menu).items):
        it = appkit._item(R, item)
        if it.submenu:
            if menu_key(R, it.submenu, ev):
                return True
            continue
        mask = R.send(item, "keyEquivalentModifierMask")
        if it.key and _matches(R, it.key, mask, ev):
            if appkit.item_enabled(R, item):
                appkit.menu_activated(R, item)
            return True
    return False


def key_equivalent(R: Runtime, ev: int) -> bool:
    e = _info(R, ev)
    win = e.get("window", 0)
    if win and R.send(win, "performKeyEquivalent:", ev) & 0xFF:
        return True
    menu = app_state(R).main_menu
    return bool(menu and R.send(menu, "performKeyEquivalent:", ev) & 0xFF)


@method("NSMenu", "performKeyEquivalent:")
def _menu_key(R, obj, sel):
    R.ret(1 if menu_key(R, obj, _info(R, R.x(2))) else 0)


@method("NSWindow", "performKeyEquivalent:")
def _win_key_equivalent(R, obj, sel):
    content = window(R, obj).top
    R.ret(R.send(content, "performKeyEquivalent:", R.x(2)) & 0xFF if content else 0)


@method("NSView", "performKeyEquivalent:")
def _view_key_equivalent(R, obj, sel):
    v = view(R, obj)
    if v.hidden:
        return R.ret(0)
    ev = R.x(2)
    if v.kind in ("button", "checkbox", "radio") and v.enabled:
        k = R.send(obj, "keyEquivalent")
        if k and _matches(R, py_str(R, k), R.send(obj, "keyEquivalentModifierMask"), _info(R, ev)):
            appkit.activate_control(R, v)
            return R.ret(1)
    for s in list(v.subviews):
        if R.send(s, "performKeyEquivalent:", ev) & 0xFF:
            return R.ret(1)
    R.ret(0)


@method("NSResponder", "performKeyEquivalent:")
def _resp_key_equivalent(R, obj, sel):
    R.ret(0)


@method("NSWindow", "keyDown:")
def _win_key_down(R, obj, sel):
    """Keys nobody took: Return presses the default button, Escape the one that cancels, Tab moves on."""
    e = _info(R, R.x(2))
    char = e.get("plain", "")
    if char == "\t":
        return R.send(obj, "selectPreviousKeyView:" if e["flags"] & SHIFT else "selectNextKeyView:", 0)
    content = window(R, obj).top
    if content and char in ("\r", "\x1b"):
        for v, _r, _s in appkit.shown_views(R, content):
            if v.kind == "button" and v.enabled and py_str(R, R.send(v.obj, "keyEquivalent") or 0) == char:
                return appkit.activate_control(R, v)
    if content and not e["flags"] & (COMMAND | CONTROL) and R.send(content, "performKeyEquivalent:", R.x(2)) & 0xFF:
        return
    if char == "\x1b" and R.responds(obj, "cancelOperation:"):
        R.send(obj, "cancelOperation:", 0)


def _key_views(R: Runtime, win: int) -> List[int]:
    content = window(R, win).top
    return [v.obj for v, _r, _s in appkit.shown_views(R, content)
            if v.enabled and R.send(v.obj, "acceptsFirstResponder") & 0xFF] if content else []


@method("NSWindow", "selectNextKeyView:", "selectPreviousKeyView:")
def _win_next_key(R, obj, sel):
    views = _key_views(R, obj)
    if not views:
        return
    cur = R.state.get(("first-responder", obj), 0)
    step = 1 if "Next" in sel else -1
    wired = R.state.get(("next-key-view" if step > 0 else "previous-key-view", cur), 0)
    new = wired if wired in views else views[(views.index(cur) + step) % len(views)] if cur in views else \
        views[0 if step > 0 else -1]
    R.send(obj, "makeFirstResponder:", new)


@method("NSWindow", "selectKeyViewFollowingView:", "selectKeyViewPrecedingView:")
def _win_key_after(R, obj, sel):
    views = _key_views(R, obj)
    if R.x(2) in views:
        step = 1 if "Following" in sel else -1
        R.send(obj, "makeFirstResponder:", views[(views.index(R.x(2)) + step) % len(views)])


@method("NSView", "setNextKeyView:")
def _view_set_next_key(R, obj, sel):
    R.state[("next-key-view", obj)] = R.x(2)
    if R.x(2):
        R.state[("previous-key-view", R.x(2))] = obj


@method("NSView", "nextKeyView", "nextValidKeyView", "previousKeyView", "previousValidKeyView")
def _view_next_key(R, obj, sel):
    R.ret(R.state.get(("next-key-view" if sel.startswith("next") else "previous-key-view", obj), 0))


@_new("NSWindow", "recalculateKeyViewLoop")
def _win_key_loop(R, obj, sel):
    pass


# ======================================================================= controls under the pointer

@method("NSControl", "mouseDown:")
def _control_mouse_down(R, obj, sel):
    v = view(R, obj)
    if not v.enabled:
        return
    if v.kind in ("button", "checkbox", "radio", "popup", "segmented"):
        v.pressed = True
        appkit._changed(R, v)
    elif v.kind == "slider":
        _drag_slider(R, v, R.x(2))
    elif v.kind in ("label", "image", "view"):
        if R.is_kind(obj, "NSTextField") or R.is_kind(obj, "NSImageView") or not v.action:
            _resp_forward(R, obj, sel)


@method("NSControl", "mouseDragged:")
def _control_mouse_drag(R, obj, sel):
    v = view(R, obj)
    if v.kind == "slider" and v.enabled:
        _drag_slider(R, v, R.x(2))
    elif v.pressed is None:
        _resp_forward(R, obj, sel)


@method("NSControl", "mouseUp:")
def _control_mouse_up(R, obj, sel):
    v = view(R, obj)
    if v.pressed is None:
        return _resp_forward(R, obj, sel) if v.kind != "slider" else None
    v.pressed = None
    x, y = from_window(R, obj, *_info(R, R.x(2)).get("location", (0.0, 0.0)))
    if 0 <= x < v.frame[2] and 0 <= y < v.frame[3]:
        if v.kind == "popup":
            from .appkit_popup import press

            press(R, v)
        elif v.kind == "segmented":
            from .appkit_controls import segment_clicked

            segment_clicked(R, v, x)
        else:
            appkit.activate_control(R, v)
    appkit._changed(R, v)


def _drag_slider(R: Runtime, v, ev: int) -> None:
    x, y = from_window(R, v.obj, *_info(R, ev).get("location", (0.0, 0.0)))
    lo, hi = v.range
    vertical = v.frame[3] > v.frame[2] * 1.5
    t = (y - 8) / max(1.0, v.frame[3] - 16) if vertical else (x - 8) / max(1.0, v.frame[2] - 16)
    from .appkit_fields import control_value_changed
    from .appkit_indicators import snapped

    v.value = snapped(R, v, lo + max(0.0, min(1.0, t)) * (hi - lo))
    v.text = "%g" % v.value
    control_value_changed(R, v)
    appkit._changed(R, v)
    if v.action:
        perform_action(R, v.action, v.target, v.obj)


# ======================================================================= NSEvent

@method("NSEvent", "type")
def _ev_type(R, obj, sel):
    R.ret(_info(R, obj).get("type", 0))


@method("NSEvent", "modifierFlags")
def _ev_flags(R, obj, sel):
    R.ret(_info(R, obj).get("flags", 0))


@method("NSEvent", "window")
def _ev_window(R, obj, sel):
    R.ret(_info(R, obj).get("window", 0))


@method("NSEvent", "windowNumber")
def _ev_window_number(R, obj, sel):
    win = _info(R, obj).get("window", 0)
    R.ret(R.send(win, "windowNumber") if win else _info(R, obj).get("window number", 0))


@method("NSEvent", "timestamp")
def _ev_time(R, obj, sel):
    R.ret_d(_info(R, obj).get("time", 0.0))


@method("NSEvent", "locationInWindow")
def _ev_location(R, obj, sel):
    R.ret_d(*_info(R, obj).get("location", (0.0, 0.0)))


@method("NSEvent", "clickCount", "buttonNumber", "eventNumber", "keyCode", "subtype", "data1", "data2", "isARepeat",
        "trackingNumber", "phase", "momentumPhase", "associatedEventsMask", "stage", "deviceID")
def _ev_number(R, obj, sel):
    name = {"clickCount": "clicks", "buttonNumber": "button", "eventNumber": "number", "keyCode": "keycode",
            "isARepeat": "repeat"}.get(sel, sel)
    R.ret(int(_info(R, obj).get(name, 0)) & 0xFFFFFFFFFFFFFFFF)


@method("NSEvent", "characters")
def _ev_chars(R, obj, sel):
    R.ret(new_string(R, _info(R, obj).get("chars", "")))


@method("NSEvent", "charactersIgnoringModifiers", "charactersByApplyingModifiers:")
def _ev_plain(R, obj, sel):
    e = _info(R, obj)
    R.ret(new_string(R, e.get("plain", e.get("chars", ""))))


@method("NSEvent", "deltaX", "deltaY", "deltaZ", "scrollingDeltaX", "scrollingDeltaY", "magnification", "stageTransition")
def _ev_delta(R, obj, sel):
    e = _info(R, obj)
    v = e.get("dx" if sel.endswith("X") else "dy", 0.0) if sel[-1] in "XY" else 0.0
    R.ret_d(-v if sel == "deltaY" and e.get("type") != WHEEL else v)


@method("NSEvent", "rotation", "pressure")
def _ev_float(R, obj, sel):
    R.ret_f(1.0 if sel == "pressure" and events(R).buttons else 0.0)


@method("NSEvent", "hasPreciseScrollingDeltas", "isDirectionInvertedFromDevice")
def _ev_imprecise(R, obj, sel):
    R.ret(0)


@method("NSEvent", "trackingArea")
def _ev_area(R, obj, sel):
    R.ret(_info(R, obj).get("area", 0))


@method("NSEvent", "eventRef", "context", "userData")
def _ev_cg(R, obj, sel):
    R.ret(0)


@method("NSEvent", "copy", "copyWithZone:")
def _ev_copy(R, obj, sel):
    new = R.alloc(R.class_of(obj))
    R.state[new] = dict(_info(R, obj))
    R.ret(new)


@method("NSEvent", "description")
def _ev_description(R, obj, sel):
    e = _info(R, obj)
    x, y = e.get("location", (0, 0))
    R.ret(new_string(R, f"NSEvent: type={e.get('type', 0)} loc=({x:g},{y:g}) flags={e.get('flags', 0):#x} "
                        f"chars={e.get('chars', '')!r} keyCode={e.get('keycode', 0)}"))


@_cls_new("NSEvent", "modifierFlags")
def _ev_cls_flags(R, cls, sel):
    R.ret(events(R).flags)


@_cls_new("NSEvent", "startPeriodicEventsAfterDelay:withPeriod:", "stopPeriodicEvents", "setMouseCoalescingEnabled:")
def _ev_cls_noop(R, cls, sel):
    pass


@_cls_new("NSEvent", "eventWithEventRef:")
def _ev_from_cg(R, cls, sel):
    info = R.state.get(R.x(2))
    R.ret(new_event(R, info["type"], **{k: v for k, v in info.items() if k != "type"})
          if isinstance(info, dict) and "type" in info else 0)


def stack_words(R: Runtime, n: int) -> List[int]:
    """The arguments that did not fit in registers, as 8-byte words."""
    return [R.m.u64(R.m.sp + 8 * i) for i in range(n)]


def _install_class_methods() -> None:
    """Class methods simpler modules registered first."""
    from .objc import _HOST_METHODS

    meta = _HOST_METHODS[("NSEvent", True)]

    def mouse_location(R, cls, sel):
        R.ret_d(*events(R).pointer)

    def buttons(R, cls, sel):
        R.ret(events(R).buttons)

    def flags(R, cls, sel):
        R.ret(events(R).flags)

    def other(R, cls, sel):
        extra = stack_words(R, 2)
        R.ret(new_event(R, R.x(2), location=(R.d(0), R.d(1)), flags=R.x(3), time=R.d(2), subtype=R.x(6) & 0xFFFF,
                        data1=R.x(7), data2=extra[0], **{"window number": R.x(4)}))

    def keyed(R, cls, sel):
        extra = stack_words(R, 1)
        ev = new_event(R, R.x(2), location=(R.d(0), R.d(1)), flags=R.x(3), time=R.d(2), chars=py_str(R, R.x(6)),
                       plain=py_str(R, R.x(7)), repeat=extra[0] & 1, keycode=extra[0] >> 16 & 0xFFFF)
        R.state[ev]["window"] = window_numbered(R, R.x(4))
        R.ret(ev)

    def moused(R, cls, sel):
        ev = new_event(R, R.x(2), location=(R.d(0), R.d(1)), flags=R.x(3), time=R.d(2), number=R.x(6), clicks=R.x(7))
        R.state[ev]["window"] = window_numbered(R, R.x(4))
        R.ret(ev)
    meta["mouseLocation"], meta["pressedMouseButtons"], meta["modifierFlags"] = mouse_location, buttons, flags
    for name in list(meta):
        if name.startswith("otherEventWithType:"):
            meta[name] = other
        elif name.startswith("keyEventWithType:"):
            meta[name] = keyed
        elif name.startswith("mouseEventWithType:"):
            meta[name] = moused


def window_numbered(R: Runtime, number: int) -> int:
    for w in app_state(R).windows:
        if R.send(w, "windowNumber") == number:
            return w
    return 0


@_new("NSApplication", "windowWithWindowNumber:")
def _app_window_numbered(R, obj, sel):
    R.ret(window_numbered(R, R.x(2)))


# ======================================================================= tracking areas

@method("NSTrackingArea", "initWithRect:options:owner:userInfo:")
def _area_init(R, obj, sel):
    R.state[obj] = {"rect": tuple(R.d(i) for i in range(4)), "options": R.x(2), "owner": R.x(3), "info": R.x(4),
                    "view": 0}
    R.ret(obj)


@method("NSTrackingArea", "rect", "options", "owner", "userInfo")
def _area_get(R, obj, sel):
    a = R.state.get(obj) or {"rect": (0.0,) * 4, "options": 0, "owner": 0, "info": 0}
    if sel == "rect":
        return R.ret_d(*a["rect"])
    R.ret(a["info" if sel == "userInfo" else sel])


@method("NSView", "addTrackingArea:")
def _view_add_area(R, obj, sel):
    a = R.state.get(R.x(2))
    if isinstance(a, dict) and "options" in a:
        a["view"] = obj
        R.data_cells.setdefault("tracking", {})[R.x(2)] = a


@method("NSView", "removeTrackingArea:")
def _view_remove_area(R, obj, sel):
    R.data_cells.setdefault("tracking", {}).pop(R.x(2), None)


@method("NSView", "trackingAreas")
def _view_areas(R, obj, sel):
    from .foundation import new_array

    R.ret(new_array(R, [k for k, a in R.data_cells.get("tracking", {}).items() if a["view"] == obj]))


@_new("NSView", "addTrackingRect:owner:userData:assumeInside:")
def _view_add_tracking_rect(R, obj, sel):
    area = R.alloc(R.host("NSTrackingArea"))
    R.state[area] = {"rect": tuple(R.d(i) for i in range(4)), "options": 0x81, "owner": R.x(2), "info": R.x(3),
                     "view": obj}
    R.data_cells.setdefault("tracking", {})[area] = R.state[area]
    R.ret(area)


@_new("NSView", "removeTrackingRect:")
def _view_remove_tracking_rect(R, obj, sel):
    R.data_cells.setdefault("tracking", {}).pop(R.x(2), None)


@_new("NSView", "mouse:inRect:")
def _view_mouse_in(R, obj, sel):
    px, py, x, y, w, h = (R.d(i) for i in range(6))
    R.ret(1 if x <= px < x + w and y <= py < y + h else 0)


@_new("NSWindow", "mouseLocationOutsideOfEventStream")
def _win_pointer(R, obj, sel):
    w = window(R, obj)
    x, y = events(R).pointer
    R.ret_d(x - w.frame[0], y - w.frame[1])


_install_class_methods()

__all__ = ["dispatch", "events", "hit_view", "key", "mouse", "new_event", "next_event", "pop_up", "to_window", "wheel"]

"""NSPopover (a small window that points at a view), view controllers presented as sheets or windows,
NSAnimation and NSViewAnimation."""

from __future__ import annotations

from typing import List

from . import appkit
from .appkit import view, window
from .appkit_extras import APPKIT_MODULES, bag_value
from .autolayout import fitting_size
from .foundation import new_array, new_string, post_notification, py_str
from .foundation_collections import _items
from .objc import _HOST_CLASSES, Runtime, host_class, method

APPKIT_MODULES.add("appkit_popover")
MIN_X, MIN_Y, MAX_X, MAX_Y = range(4)                     # NSRectEdge
TRANSIENT, SEMITRANSIENT = 1, 2                           # NSPopoverBehavior
MARGIN = 6.0

for _name, _super in (("NSPopover", "NSResponder"), ("NSAnimation", "NSObject"), ("NSViewAnimation", "NSAnimation"),
                      ("NSPopoverWindow", "NSPanel")):
    if _name not in _HOST_CLASSES or _HOST_CLASSES[_name].get("missing") or _name != "NSPopover":
        host_class(_name, _super)


# ======================================================================= NSPopover

class Popover:
    def __init__(self):
        self.controller = self.window = self.delegate = 0
        self.behavior, self.size = 0, (0.0, 0.0)
        self.shown = False
        self.anchor = (0, (0.0,) * 4, MAX_Y)              # view, rectangle in it, edge


def popover(R: Runtime, obj: int) -> Popover:
    p = R.state.get(("popover", obj))
    if p is None:
        p = R.state[("popover", obj)] = Popover()
    return p


def _tell(R: Runtime, obj: int, name: str) -> None:
    from .foundation import new_notification

    p = popover(R, obj)
    sel = f"popover{name}:"
    if p.delegate and R.responds(p.delegate, sel):
        R.send(p.delegate, sel, new_notification(R, f"NSPopover{name}Notification", obj))
    post_notification(R, f"NSPopover{name}Notification", obj)


def _content_size(R: Runtime, p: Popover):
    v = R.send(p.controller, "view")
    if p.size[0] > 0 and p.size[1] > 0:
        return p.size
    preferred = R.send(p.controller, "preferredContentSize", full=True)[2][:2] if \
        R.responds(p.controller, "preferredContentSize") else (0.0, 0.0)
    if preferred[0] > 0 and preferred[1] > 0:
        return preferred
    fw, fh = fitting_size(R, v) if view(R, v).subviews else (0.0, 0.0)
    w, h = view(R, v).frame[2:]
    return (max(fw, 1.0) if fw > 0 else w or 100.0, max(fh, 1.0) if fh > 0 else h or 100.0)


def place(R: Runtime, obj: int) -> None:
    """Put the window beside what it points at, on the wanted side or the opposite one, on the screen."""
    from .appkit_extras import to_window

    p = popover(R, obj)
    anchor, (x, y, w, h), edge = p.anchor
    corners = [to_window(R, anchor, x, y), to_window(R, anchor, x + w, y + h)]
    wx, wy = window(R, view(R, anchor).window).frame[:2]
    left, right = sorted(c[0] + wx for c in corners)
    low, high = sorted(c[1] + wy for c in corners)
    if view(R, anchor).flipped and edge in (MIN_Y, MAX_Y):
        edge = MIN_Y if edge == MAX_Y else MAX_Y          # (in a flipped view the edges are upside down)
    pw, ph = _content_size(R, p)
    from .screens import of_rect

    sx, sy, sw, sh = of_rect((left, low, right - left, high - low)).free
    if edge == MAX_Y and high + ph > sy + sh:
        edge = MIN_Y
    elif edge == MIN_Y and low - ph < sy:
        edge = MAX_Y
    elif edge == MAX_X and right + pw > sx + sw:
        edge = MIN_X
    elif edge == MIN_X and left - pw < sx:
        edge = MAX_X
    if edge in (MIN_Y, MAX_Y):
        px, py = (left + right - pw) / 2, high + MARGIN if edge == MAX_Y else low - ph - MARGIN
    else:
        px, py = right + MARGIN if edge == MAX_X else left - pw - MARGIN, (low + high - ph) / 2
    px, py = max(sx, min(sx + sw - pw, px)), max(sy, min(sy + sh - ph, py))
    R.send(p.window, "setFrame:display:", 1, fargs=(round(px), round(py), pw, ph))


@method("NSPopover", "init")
def _init(R, obj, sel):
    popover(R, obj)
    R.ret(obj)


@method("NSPopover", "initWithCoder:")
def _init_coder(R, obj, sel):
    st = R.state[R.x(2)]
    p = popover(R, obj)
    p.behavior = int(st.arch.get("NSPopoverBehavior") or 0)
    R.ret(obj)


@method("NSPopover", "showRelativeToRect:ofView:preferredEdge:")
def _show(R, obj, sel):
    p, rect, anchor, edge = popover(R, obj), tuple(R.d(i) for i in range(4)), R.x(2), R.x(3)
    if not p.controller or not anchor or not view(R, anchor).window:
        return
    p.anchor = (anchor, rect if rect[2] > 0 and rect[3] > 0 else (0.0, 0.0, *view(R, anchor).frame[2:]), edge)
    if p.shown:
        return place(R, obj)
    _tell(R, obj, "WillShow")
    if not p.window:
        p.window = R.send(R.send(R.host("NSPopoverWindow").addr, "alloc"), "initWithContentRect:styleMask:backing:defer:",
                          0, 2, 1, fargs=(0.0, 0.0, 100.0, 100.0))
        R.state[("popover-of", p.window)] = obj
    R.send(p.window, "setContentViewController:", p.controller)
    place(R, obj)
    p.shown = True
    R.data_cells.setdefault("popovers", []).append(obj)
    R.send(p.window, "makeKeyAndOrderFront:", 0)
    _tell(R, obj, "DidShow")


def close(R: Runtime, obj: int, ask: bool = False) -> None:
    p = popover(R, obj)
    if not p.shown:
        return
    if ask and p.delegate and R.responds(p.delegate, "popoverShouldClose:") and \
            not R.send(p.delegate, "popoverShouldClose:", obj) & 0xFF:
        return
    _tell(R, obj, "WillClose")
    p.shown = False
    shown = R.data_cells.get("popovers", [])
    if obj in shown:
        shown.remove(obj)
    R.send(p.window, "orderOut:", 0)
    _tell(R, obj, "DidClose")


@method("NSPopover", "close")
def _close(R, obj, sel):
    close(R, obj)


@method("NSPopover", "performClose:")
def _perform_close(R, obj, sel):
    close(R, obj, ask=True)


def pressed(R: Runtime, win: int) -> None:
    """The mouse went down in a window: popovers that leave when one clicks elsewhere do."""
    for obj in list(R.data_cells.get("popovers", [])):
        p = popover(R, obj)
        inside = win == p.window or any(win == popover(R, o).window for o in R.data_cells.get("popovers", [])[
            R.data_cells["popovers"].index(obj) + 1:])
        if not inside and (p.behavior == TRANSIENT or p.behavior == SEMITRANSIENT and win == view(R, p.anchor[0]).window):
            close(R, obj, ask=True)


@method("NSPopover", "contentViewController", "delegate", "behavior", "isShown", "animates", "isDetached", "appearance",
        "hasFullSizeContent")
def _get(R, obj, sel):
    p = popover(R, obj)
    R.ret(int({"contentViewController": p.controller, "delegate": p.delegate, "behavior": p.behavior,
               "isShown": p.shown}.get(sel, bag_value(R, obj, sel))))


@method("NSPopover", "setContentViewController:", "setDelegate:", "setBehavior:")
def _set(R, obj, sel):
    p = popover(R, obj)
    setattr(p, {"setContentViewController:": "controller", "setDelegate:": "delegate"}.get(sel, "behavior"), R.x(2))
    if sel == "setContentViewController:" and p.shown:
        R.send(p.window, "setContentViewController:", p.controller)
        place(R, obj)


@method("NSPopover", "contentSize")
def _get_size(R, obj, sel):
    p = popover(R, obj)
    R.ret_d(*(_content_size(R, p) if p.controller else p.size))


@method("NSPopover", "setContentSize:")
def _set_size(R, obj, sel):
    p = popover(R, obj)
    p.size = (R.d(0), R.d(1))
    if p.shown:
        place(R, obj)


@method("NSPopover", "positioningRect")
def _get_rect(R, obj, sel):
    R.ret_d(*popover(R, obj).anchor[1])


@method("NSPopover", "setPositioningRect:")
def _set_rect(R, obj, sel):
    p = popover(R, obj)
    p.anchor = (p.anchor[0], tuple(R.d(i) for i in range(4)), p.anchor[2])
    if p.shown:
        place(R, obj)


@method("NSPopoverWindow", "canBecomeKeyWindow")
def _window_key(R, obj, sel):
    R.ret(1)


@method("NSPopoverWindow", "cancelOperation:")
def _window_escape(R, obj, sel):
    close(R, R.state[("popover-of", obj)], ask=True)


# ======================================================================= presenting view controllers

@method("NSViewController", "preferredContentSize")
def _preferred(R, obj, sel):
    size = R.state.get(("preferred-size", obj))
    if size is None:
        held = R.state.get(("vc", obj), {}).get("view", 0)
        size = view(R, held).frame[2:] if held and not view(R, held).subviews else (0.0, 0.0)
    R.ret_d(*size)


@method("NSViewController", "setPreferredContentSize:")
def _set_preferred(R, obj, sel):
    R.state[("preferred-size", obj)] = (R.d(0), R.d(1))
    for o in R.data_cells.get("popovers", []):
        if popover(R, o).controller == obj:
            place(R, o)


@method("NSViewController", "presentViewControllerAsSheet:", "presentViewControllerAsModalWindow:")
def _present(R, obj, sel):
    child = R.x(2)
    win = R.send(R.host("NSWindow").addr, "windowWithContentViewController:", child)
    R.state[("presented-in", child)] = (win, sel.endswith("Sheet:"), obj)
    R.state.setdefault(("presented", obj), []).append(child)
    title = R.send(child, "title")
    if title and py_str(R, title):
        R.send(win, "setTitle:", title)
    parent = view(R, R.send(obj, "view")).window
    if sel.endswith("Sheet:") and parent:
        R.send(parent, "beginSheet:completionHandler:", win, 0)
    else:
        R.send(win, "makeKeyAndOrderFront:", 0)


@method("NSViewController", "presentViewController:asPopoverRelativeToRect:ofView:preferredEdge:behavior:")
def _present_popover(R, obj, sel):
    child, rect, of, edge, behavior = R.x(2), tuple(R.d(i) for i in range(4)), R.x(3), R.x(4), R.x(5)
    p = R.send(R.send(R.host("NSPopover").addr, "alloc"), "init")
    R.send(p, "setContentViewController:", child)
    R.send(p, "setBehavior:", behavior)
    R.state[("presented-in", child)] = (p, None, obj)
    R.state.setdefault(("presented", obj), []).append(child)
    R.send(p, "showRelativeToRect:ofView:preferredEdge:", of, edge, fargs=rect)


@method("NSViewController", "dismissViewController:")
def _dismiss(R, obj, sel):
    child = R.x(2)
    held = R.state.pop(("presented-in", child), None)
    if held is None:
        return
    shown, sheet, presenter = held
    if child in R.state.get(("presented", presenter), []):
        R.state[("presented", presenter)].remove(child)
    if sheet is None:
        return R.send(shown, "close")
    parent = R.send(shown, "sheetParent") if sheet else 0
    if parent:
        R.send(parent, "endSheet:", shown)
    R.send(shown, "orderOut:", 0)


@method("NSViewController", "dismissController:")
def _dismiss_self(R, obj, sel):
    held = R.state.get(("presented-in", obj))
    if held is not None:
        R.send(held[2], "dismissViewController:", obj)
    elif view(R, R.send(obj, "view")).window:
        R.send(view(R, R.send(obj, "view")).window, "close")


@method("NSViewController", "presentingViewController", "presentedViewControllers")
def _presenting(R, obj, sel):
    if sel == "presentingViewController":
        return R.ret(R.state.get(("presented-in", obj), (0, 0, 0))[2])
    children = R.state.get(("presented", obj), [])
    R.ret(new_array(R, list(children)) if children else 0)


@method("NSViewController", "loadViewIfNeeded", "viewIfLoaded")
def _load_if_needed(R, obj, sel):
    if sel == "viewIfLoaded":
        return R.ret(R.send(obj, "view") if R.send(obj, "isViewLoaded") & 0xFF else 0)
    R.send(obj, "view")


# ======================================================================= NSAnimation

class Animation:
    def __init__(self, duration: float = 0.5, curve: int = 0):
        self.duration, self.curve = duration, curve
        self.delegate = 0
        self.running = False
        self.progress = 0.0
        self.mode = 0                                     # 0 blocks until it is over
        self.rate = 30.0
        self.marks: List[float] = []
        self.views: List[int] = []                        # NSViewAnimation's dictionaries
        self.starts: List[tuple] = []
        self.began = 0.0


def animation(R: Runtime, obj: int) -> Animation:
    a = R.state.get(("animation", obj))
    if a is None:
        a = R.state[("animation", obj)] = Animation()
    return a


def _eased(curve: int, t: float) -> float:
    return {0: t * t * (3 - 2 * t), 1: t * t, 2: t * (2 - t)}.get(curve, t)


@method("NSAnimation", "initWithDuration:animationCurve:")
def _an_init(R, obj, sel):
    R.state[("animation", obj)] = Animation(R.d(0), R.x(2))
    R.ret(obj)


@method("NSViewAnimation", "initWithViewAnimations:")
def _van_init(R, obj, sel):
    animation(R, obj).views = _items(R, R.x(2))
    R.ret(obj)


def _clock(R: Runtime) -> float:
    """Seconds, as the timers of the backend count them."""
    import time

    now = getattr(appkit.gui(R), "now", None)
    return time.monotonic() if now is None else now


def _step(R: Runtime, obj: int) -> None:
    a = animation(R, obj)
    if not a.running:
        return
    t = min(1.0, (_clock(R) - a.began) / a.duration) if a.duration > 0 else 1.0
    before = a.progress
    _set_progress(R, obj, t)
    for mark in a.marks:
        if before < mark <= t and a.delegate and R.responds(a.delegate, "animation:didReachProgressMark:"):
            R.send(a.delegate, "animation:didReachProgressMark:", obj, fargs=(_single(mark),))
    if t < 1.0:
        from .dispatch import later

        return later(R, 1.0 / a.rate, lambda: _step(R, obj))
    a.running = False
    if a.delegate and R.responds(a.delegate, "animationDidEnd:"):
        R.send(a.delegate, "animationDidEnd:", obj)


def _single(x: float) -> float:
    """The double whose bits hold a C float in the lower half, as a d register that carries one."""
    import struct

    return struct.unpack("<d", struct.pack("<fI", x, 0))[0]


def _set_progress(R: Runtime, obj: int, t: float) -> None:
    """-setCurrentProgress:, which the program's subclass may override."""
    R.send(obj, "setCurrentProgress:", fargs=(_single(t),))


@method("NSAnimation", "startAnimation")
def _an_start(R, obj, sel):
    from .appkit import gui

    a = animation(R, obj)
    if a.running:
        return
    if a.delegate and R.responds(a.delegate, "animationShouldStart:") and \
            not R.send(a.delegate, "animationShouldStart:", obj) & 0xFF:
        return
    a.running, a.progress, a.began = True, 0.0, _clock(R)
    a.starts = [_start_of(R, d) for d in a.views]
    _step(R, obj)
    if a.mode == 0 and a.running:
        gui(R).run_until(lambda: not a.running, None)


@method("NSAnimation", "stopAnimation")
def _an_stop(R, obj, sel):
    a = animation(R, obj)
    if a.running:
        a.running = False
        if a.delegate and R.responds(a.delegate, "animationDidStop:"):
            R.send(a.delegate, "animationDidStop:", obj)


@method("NSAnimation", "isAnimating", "delegate", "animationBlockingMode", "animationCurve", "runLoopModesForAnimating")
def _an_get(R, obj, sel):
    a = animation(R, obj)
    R.ret(int({"isAnimating": a.running, "delegate": a.delegate, "animationBlockingMode": a.mode,
               "animationCurve": a.curve}.get(sel, 0)))


@method("NSAnimation", "setDelegate:", "setAnimationBlockingMode:", "setAnimationCurve:")
def _an_set(R, obj, sel):
    setattr(animation(R, obj), {"setDelegate:": "delegate", "setAnimationBlockingMode:": "mode"}.get(sel, "curve"), R.x(2))


@method("NSAnimation", "duration")
def _an_duration(R, obj, sel):
    R.ret_d(animation(R, obj).duration)


@method("NSAnimation", "setDuration:")
def _an_set_duration(R, obj, sel):
    animation(R, obj).duration = R.d(0)


@method("NSAnimation", "frameRate", "currentProgress", "currentValue")
def _an_floats(R, obj, sel):
    a = animation(R, obj)
    R.ret_f({"frameRate": a.rate, "currentProgress": a.progress}.get(sel, _eased(a.curve, a.progress)))


@method("NSAnimation", "setFrameRate:")
def _an_set_rate(R, obj, sel):
    animation(R, obj).rate = R.f(0) if 0 < R.f(0) <= 60 else 60.0


@method("NSAnimation", "setCurrentProgress:")
def _an_set_progress(R, obj, sel):
    a = animation(R, obj)
    a.progress = max(0.0, min(1.0, R.f(0)))
    for d, start in zip(a.views, a.starts):
        _show_step(R, d, start, _eased(a.curve, a.progress), a.progress >= 1.0)


@method("NSAnimation", "addProgressMark:", "setProgressMarks:")
def _an_marks(R, obj, sel):
    a = animation(R, obj)
    if sel == "addProgressMark:":
        a.marks.append(R.f(0))
    else:
        a.marks = [R.send(m, "doubleValue", float_result=True) for m in _items(R, R.x(2))]


# ----------------------------------------------------------------------- NSViewAnimation

def _entry(R: Runtime, d: int, key: str) -> int:
    return R.send(d, "objectForKey:", new_string(R, key))


def _rect(R: Runtime, value: int):
    return R.send(value, "rectValue", full=True)[2] if value else None


def _start_of(R: Runtime, d: int):
    target = _entry(R, d, "NSViewAnimationTargetKey")
    now = R.send(target, "frame", full=True)[2] if target else (0.0,) * 4
    return (_rect(R, _entry(R, d, "NSViewAnimationStartFrameKey")) or now,
            _rect(R, _entry(R, d, "NSViewAnimationEndFrameKey")) or now)


def _show_step(R: Runtime, d: int, start, t: float, last: bool) -> None:
    target = _entry(R, d, "NSViewAnimationTargetKey")
    if not target:
        return
    a, b = start
    if a != b:
        frame = tuple(x + (y - x) * t for x, y in zip(a, b))
        if R.is_kind(target, "NSWindow"):
            R.send(target, "setFrame:display:", 1, fargs=frame)
        else:
            R.send(target, "setFrame:", fargs=frame)
    effect = _entry(R, d, "NSViewAnimationEffectKey")
    kind = py_str(R, effect) if effect else ""
    if kind.endswith(("FadeInEffect", "FadeOutEffect")):
        fade_in = kind.endswith("FadeInEffect")
        if not R.is_kind(target, "NSWindow"):
            R.send(target, "setAlphaValue:", fargs=(t if fade_in else 1 - t,))
            if fade_in:
                R.send(target, "setHidden:", 0)
            elif last:
                R.send(target, "setHidden:", 1)
                R.send(target, "setAlphaValue:", fargs=(1.0,))
        elif last:
            R.send(target, "orderFront:" if fade_in else "orderOut:", 0)


@method("NSViewAnimation", "viewAnimations")
def _van_get(R, obj, sel):
    R.ret(new_array(R, list(animation(R, obj).views)))


@method("NSViewAnimation", "setViewAnimations:")
def _van_set(R, obj, sel):
    animation(R, obj).views = _items(R, R.x(2))


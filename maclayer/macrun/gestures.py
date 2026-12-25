"""Gesture recognizers: clicks, presses, drags, pinches and turns, and the base for a program's own (SwiftUI has one)."""

from __future__ import annotations

import math
import time
from typing import List

from .appkit_extras import APPKIT_MODULES, bag_value, from_window
from .objc import Runtime, host_class, method

APPKIT_MODULES.add("gestures")
for _name, _super in (("NSPressGestureRecognizer", "NSGestureRecognizer"), ("NSMagnificationGestureRecognizer", "NSGestureRecognizer"),
                      ("NSRotationGestureRecognizer", "NSGestureRecognizer")):
    host_class(_name, _super)

POSSIBLE, BEGAN, CHANGED, ENDED, CANCELLED, FAILED = range(6)
SLACK = 4.0                                                # how far the pointer may move in a click


class Gesture:
    def __init__(self):
        self.state, self.view, self.target, self.action = POSSIBLE, 0, 0, 0
        self.delegate, self.where, self.start, self.last, self.clicks = 0, (0.0, 0.0), None, None, 0
        self.moved, self.speed, self.when, self.amount, self.pressed = (0.0, 0.0), (0.0, 0.0), 0.0, 0.0, None


def gesture(R: Runtime, obj: int) -> Gesture:
    g = R.state.get(obj)
    if not isinstance(g, Gesture):
        g = R.state[obj] = Gesture()
    return g


def of_view(R: Runtime, view: int) -> List[int]:
    return R.state.setdefault(("gestures", view), [])


@method("NSGestureRecognizer", "init", "initWithCoder:")
def _init(R, obj, sel):
    gesture(R, obj)
    R.ret(obj)


@method("NSGestureRecognizer", "initWithTarget:action:")
def _init_target(R, obj, sel):
    g = gesture(R, obj)
    g.target, g.action = R.x(2), R.x(3)
    R.ret(obj)


@method("NSGestureRecognizer", "target", "action", "delegate", "view", "state")
def _get(R, obj, sel):
    R.ret(getattr(gesture(R, obj), sel))


@method("NSGestureRecognizer", "setTarget:", "setAction:", "setDelegate:")
def _set(R, obj, sel):
    setattr(gesture(R, obj), sel[3:-1].lower(), R.x(2))


@method("NSGestureRecognizer", "setState:")
def _set_state(R, obj, sel):
    move(R, obj, R.x(2) & 0xFFFFFFFF)


def move(R: Runtime, obj: int, state: int) -> None:
    """Goes to a state; the target hears of all but failures."""
    g = gesture(R, obj)
    if state in (BEGAN, ENDED) and g.state == POSSIBLE and g.delegate and R.responds(g.delegate, "gestureRecognizerShouldBegin:") and \
            not R.send(g.delegate, "gestureRecognizerShouldBegin:", obj) & 0xFF:
        state = FAILED
    g.state = state
    if state in (BEGAN, CHANGED, ENDED, CANCELLED) and g.action and g.target:
        R.send(g.target, R.sel_name(g.action), obj)


@method("NSGestureRecognizer", "isEnabled")
def _enabled(R, obj, sel):
    R.ret(1 if bag_value(R, obj, "enabled", 1) & 0xFF else 0)


@method("NSGestureRecognizer", "delaysPrimaryMouseButtonEvents")
def _delays(R, obj, sel):
    R.ret(1 if bag_value(R, obj, "delaysPrimaryMouseButtonEvents", 1) & 0xFF else 0)


@method("NSGestureRecognizer", "locationInView:")
def _location(R, obj, sel):
    where = gesture(R, obj).where
    R.ret_d(*(from_window(R, R.x(2), *where) if R.x(2) else where))


@method("NSGestureRecognizer", "modifierFlags")
def _flags(R, obj, sel):
    from .appkit_events import events

    R.ret(events(R).flags)


@method("NSGestureRecognizer", "canPreventGestureRecognizer:", "canBePreventedByGestureRecognizer:")
def _yes(R, obj, sel):
    R.ret(1)


@method("NSGestureRecognizer", "_hasUnmetFailureRequirements", "shouldRequireFailureOfGestureRecognizer:", "shouldBeRequiredToFailByGestureRecognizer:")
def _no(R, obj, sel):
    R.ret(0)


@method("NSGestureRecognizer", "reset", "_updateForActiveEvents", "mouseDown:", "mouseDragged:", "mouseUp:", "rightMouseDown:", "rightMouseDragged:",
        "rightMouseUp:", "otherMouseDown:", "otherMouseDragged:", "otherMouseUp:", "keyDown:", "keyUp:", "flagsChanged:", "magnifyWithEvent:",
        "rotateWithEvent:", "pressureChangeWithEvent:", "tabletPoint:", "touchesBeganWithEvent:", "touchesMovedWithEvent:", "touchesEndedWithEvent:",
        "touchesCancelledWithEvent:")
def _nothing(R, obj, sel):
    pass


@method("NSView", "addGestureRecognizer:")
def _add(R, obj, sel):
    if R.x(2) and R.x(2) not in of_view(R, obj):
        of_view(R, obj).append(R.x(2))
        gesture(R, R.x(2)).view = obj


@method("NSView", "removeGestureRecognizer:")
def _remove(R, obj, sel):
    if R.x(2) in of_view(R, obj):
        of_view(R, obj).remove(R.x(2))
        gesture(R, R.x(2)).view = 0


@method("NSView", "setGestureRecognizers:")
def _set_all(R, obj, sel):
    from .foundation_collections import _items

    for g in of_view(R, obj):
        gesture(R, g).view = 0
    R.state[("gestures", obj)] = list(_items(R, R.x(2))) if R.x(2) else []
    for g in of_view(R, obj):
        gesture(R, g).view = obj


@method("NSWindow", "_latchView:forEvent:")
def _latch(R, obj, sel):
    pass


# ======================================================================= events come here before the views get them

def begins(R: Runtime, hit: int, ev: int) -> List[int]:
    """The recognizers that will hear of the mouse from this press on: those of the view pressed and of all it lies in."""
    from .appkit_extras import view

    out, at = [], hit
    while at:
        for g in list(R.state.get(("gestures", at), ())):
            d = gesture(R, g).delegate
            if R.send(g, "isEnabled") & 0xFF and not (d and R.responds(d, "gestureRecognizer:shouldAttemptToRecognizeWithEvent:") and not
                                                      R.send(d, "gestureRecognizer:shouldAttemptToRecognizeWithEvent:", g, ev) & 0xFF):
                out.append(g)
        at = view(R, at).superview
    return out


def feed(R: Runtime, recognizers: List[int], name: str, ev: int, info: dict, last: bool) -> bool:
    """Tells them; whether one of them has recognized its gesture (then the view does not get the event)."""
    taken = False
    for obj in recognizers:
        g = gesture(R, obj)
        if g.state in (FAILED, CANCELLED):
            continue
        g.where = info["location"]
        R.send(obj, name, ev)
        taken = taken or g.state in (BEGAN, CHANGED, ENDED)
    if last:
        for obj in recognizers:
            g = gesture(R, obj)
            if g.clicks and g.state == POSSIBLE:           # (more clicks to come)
                continue
            if g.state in (BEGAN, CHANGED):
                continue
            g.state = POSSIBLE
            R.send(obj, "reset")
    return taken


def _event(R: Runtime, ev: int) -> dict:
    from .appkit_events import _info

    return _info(R, ev)


def _button(sel: str) -> int:
    return 1 if sel.startswith("mouse") else 2 if sel.startswith("right") else 4


_DOWNS, _DRAGS, _UPS = [tuple(p + k for p in ("mouse", "rightMouse", "otherMouse")) for k in ("Down:", "Dragged:", "Up:")]


@method("NSClickGestureRecognizer", *_DOWNS, *_DRAGS, *_UPS)
def _click(R, obj, sel):
    g, e = gesture(R, obj), _event(R, R.x(2))
    if not bag_value(R, obj, "buttonMask", 1) & _button(sel):
        return
    if sel.endswith("Down:"):
        g.start = e["location"]
    elif g.start is None:
        return
    elif sel.endswith("Dragged:"):
        if math.dist(g.start, e["location"]) > SLACK:
            g.start, g.clicks = None, 0
            move(R, obj, FAILED)
    else:
        g.start, g.clicks = None, g.clicks + 1 if e.get("clicks", 1) > 1 else 1
        if g.clicks >= (bag_value(R, obj, "numberOfClicksRequired", 1) or 1):
            g.clicks = 0
            move(R, obj, ENDED)


@method("NSClickGestureRecognizer", "numberOfClicksRequired", "buttonMask")
def _one(R, obj, sel):
    R.ret(bag_value(R, obj, sel, 1))


@method("NSPressGestureRecognizer", *_DOWNS, *_DRAGS, *_UPS)
def _press(R, obj, sel):
    from .dispatch import later

    g, e = gesture(R, obj), _event(R, R.x(2))
    if sel.endswith("Down:"):
        mark = g.pressed = object()
        g.start = e["location"]

        def held():
            if g.pressed is mark and g.state == POSSIBLE:
                move(R, obj, BEGAN)
        later(R, R.send(obj, "minimumPressDuration", float_result=True), held)
    elif sel.endswith("Dragged:"):
        if g.state in (BEGAN, CHANGED):
            move(R, obj, CHANGED)
        elif g.start and math.dist(g.start, e["location"]) > R.send(obj, "allowableMovement", float_result=True):
            g.pressed = None
            move(R, obj, FAILED)
    else:
        g.pressed = None
        move(R, obj, ENDED if g.state in (BEGAN, CHANGED) else FAILED)


@method("NSPressGestureRecognizer", "minimumPressDuration", "allowableMovement")
def _press_settings(R, obj, sel):
    R.ret_d(R.state.get(("props", obj), {}).get(sel, (0, 0.5 if sel[0] == "m" else 5.0))[1])


@method("NSPanGestureRecognizer", *_DOWNS, *_DRAGS, *_UPS)
def _pan(R, obj, sel):
    g, e = gesture(R, obj), _event(R, R.x(2))
    if not (bag_value(R, obj, "buttonMask", 1) or 1) & _button(sel):
        return
    x, y = e["location"]
    if sel.endswith("Down:"):
        g.start, g.last, g.moved, g.speed, g.when = (x, y), (x, y), (0.0, 0.0), (0.0, 0.0), time.monotonic()
        return
    if g.start is None:
        return
    now = time.monotonic()
    dx, dy, dt = x - g.last[0], y - g.last[1], max(now - g.when, 1e-3)
    g.moved, g.last = (g.moved[0] + dx, g.moved[1] + dy), (x, y)
    if sel.endswith("Dragged:"):
        g.speed, g.when = (dx / dt, dy / dt), now
        if g.state in (BEGAN, CHANGED):
            move(R, obj, CHANGED)
        elif math.dist(g.start, (x, y)) >= SLACK:
            move(R, obj, BEGAN)
    else:
        g.start = None
        move(R, obj, ENDED if g.state in (BEGAN, CHANGED) else FAILED)


@method("NSPanGestureRecognizer", "translationInView:", "velocityInView:")
def _moved(R, obj, sel):
    g = gesture(R, obj)
    x, y = g.moved if sel[0] == "t" else g.speed
    R.ret_d(x, -y if R.x(2) and R.send(R.x(2), "isFlipped") & 0xFF else y)


@method("NSPanGestureRecognizer", "setTranslation:inView:")
def _set_moved(R, obj, sel):
    x, y = R.d(0), R.d(1)
    gesture(R, obj).moved = (x, -y if R.x(2) and R.send(R.x(2), "isFlipped") & 0xFF else y)


@method("NSMagnificationGestureRecognizer", "magnification")
@method("NSRotationGestureRecognizer", "rotation")
def _amount(R, obj, sel):
    R.ret_d(gesture(R, obj).amount)


@method("NSRotationGestureRecognizer", "rotationInDegrees")
def _degrees(R, obj, sel):
    R.ret_d(math.degrees(gesture(R, obj).amount))


@method("NSMagnificationGestureRecognizer", "setMagnification:")
@method("NSRotationGestureRecognizer", "setRotation:")
def _set_amount(R, obj, sel):
    gesture(R, obj).amount = R.d(0)

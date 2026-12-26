"""Controls that show an amount: NSProgressIndicator, NSSlider, NSStepper, NSLevelIndicator, and what
their cells hold in nibs."""

from __future__ import annotations

from typing import Tuple

from . import appkit
from .appkit import gui, perform_action, view
from .appkit_extras import APPKIT_MODULES, bag_value, from_window
from .objc import Runtime, method

APPKIT_MODULES.add("appkit_indicators")


def _double(value, default: float = 0.0) -> float:
    return float(value) if isinstance(value, (int, float)) else default


# ======================================================================= NSProgressIndicator

class Progress:
    def __init__(self):
        self.indeterminate, self.spinning, self.running = True, False, False
        self.shows_stopped = True
        self.small = False


def progress(R: Runtime, obj: int) -> Progress:
    p = R.state.get(("progress", obj))
    if p is None:
        p = R.state[("progress", obj)] = Progress()
        v = view(R, obj)
        v.kind, v.range = "progress", (0.0, 100.0)
    return p


@method("NSProgressIndicator", "initWithFrame:", "initWithCoder:")
def _pi_init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    args = (coder,) if coder else ()
    obj = R.send(obj, sel, *args, cls=R.host("NSView"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
    p, v = progress(R, obj), view(R, obj)
    if coder:
        a = R.state[coder].arch
        flags = int(a.get("NSpiFlags") or 0)
        p.indeterminate, p.small = bool(flags & 2), bool(flags & 0x100)
        p.shows_stopped, p.spinning = not flags & 0x2000, bool(flags & 0x1000)
        v.range = (_double(a.get("NSMinValue")), _double(a.get("NSMaxValue"), 100.0))
        v.value = _double(a.get("NSProgressIndicatorDoubleValue"), v.range[0])
    R.ret(obj)


@method("NSProgressIndicator", "doubleValue", "minValue", "maxValue")
def _pi_values(R, obj, sel):
    progress(R, obj)
    v = view(R, obj)
    R.ret_d({"doubleValue": v.value, "minValue": v.range[0], "maxValue": v.range[1]}[sel])


@method("NSProgressIndicator", "setDoubleValue:", "setMinValue:", "setMaxValue:", "incrementBy:")
def _pi_set_values(R, obj, sel):
    progress(R, obj)
    v, x = view(R, obj), R.d(0)
    if sel == "setMinValue:":
        v.range = (x, v.range[1])
    elif sel == "setMaxValue:":
        v.range = (v.range[0], x)
    else:
        v.value = max(v.range[0], min(v.range[1], x + (v.value if sel == "incrementBy:" else 0.0)))
    appkit._changed(R, v)


@method("NSProgressIndicator", "isIndeterminate", "style", "isDisplayedWhenStopped", "usesThreadedAnimation",
        "controlSize", "isBezeled")
def _pi_get(R, obj, sel):
    p = progress(R, obj)
    R.ret(int({"isIndeterminate": p.indeterminate, "style": p.spinning, "isDisplayedWhenStopped": p.shows_stopped,
               "controlSize": p.small}.get(sel, bag_value(R, obj, sel, 1))))


@method("NSProgressIndicator", "setIndeterminate:", "setStyle:", "setDisplayedWhenStopped:", "setControlSize:")
def _pi_set(R, obj, sel):
    p, x = progress(R, obj), R.x(2)
    if sel == "setStyle:":
        p.spinning = x == 1
    elif sel == "setControlSize:":
        p.small = x in (1, 2)
        R.state.setdefault(("props", obj), {})["controlSize"] = (x, 0.0)
    else:
        setattr(p, "indeterminate" if sel == "setIndeterminate:" else "shows_stopped", bool(x & 0xFF))
    appkit._changed(R, view(R, obj))


@method("NSProgressIndicator", "startAnimation:", "stopAnimation:", "animate:")
def _pi_animate(R, obj, sel):
    if sel != "animate:":
        progress(R, obj).running = sel == "startAnimation:"
        appkit._changed(R, view(R, obj))


def progress_size(R: Runtime, obj: int) -> Tuple[float, float]:
    """How large a wheel is; a bar is only as high as it is, and as wide as one likes (-1)."""
    p, size = progress(R, obj), bag_value(R, obj, "controlSize")
    size = size or int(p.small)
    if p.spinning:
        side = {1: 16.0, 2: 10.0, 3: 64.0}.get(size, 32.0)
        return side, side
    return -1.0, 12.0 if size in (1, 2) else 20.0


@method("NSProgressIndicator", "intrinsicContentSize")
def _progress_size(R, obj, sel):
    R.ret_d(*progress_size(R, obj))


@method("NSProgressIndicator", "sizeToFit")
def _pi_fit(R, obj, sel):
    p, (x, y, w, _h) = progress(R, obj), view(R, obj).frame
    side = 16.0 if p.small else 32.0
    R.send(obj, "setFrame:", fargs=(x, y, side, side) if p.spinning else (x, y, w, 12.0 if p.small else 20.0))


def _draw_progress(R: Runtime, v, painter) -> None:
    from .gui import draw

    p = progress(R, v.obj)
    if not p.running and not p.shows_stopped and (p.indeterminate or p.spinning):
        return
    draw.progress(gui(R), painter, (0.0, 0.0, v.frame[2], v.frame[3]), v.value, *v.range,
                  indeterminate=p.indeterminate and p.running, spinning=p.spinning)


# ======================================================================= NSSlider

@method("NSSliderCell", "initWithCoder:")
@method("NSStepperCell", "initWithCoder:")
@method("NSLevelIndicatorCell", "initWithCoder:")
def _amount_cell(R, obj, sel):
    coder = R.x(2)
    obj = R.send(obj, "initWithCoder:", coder, cls=R.host("NSActionCell")) or obj
    a = R.state[coder].arch
    bag = R.state.setdefault(("props", obj), {})
    default_most = 1.0 if R.is_kind(obj, "NSSliderCell") else 59.0 if R.is_kind(obj, "NSStepperCell") else 5.0
    for key, name, default in (("NSMinValue", "minValue", 0.0), ("NSMaxValue", "maxValue", default_most),
                               ("NSValue", "doubleValue", 0.0), ("NSIncrement", "increment", 1.0)):
        bag[name] = (0, _double(a.get(key), default))
    for key, name in (("NSNumberOfTickMarks", "numberOfTickMarks"), ("NSTickMarkPosition", "tickMarkPosition"),
                      ("NSAllowsTickMarkValuesOnly", "allowsTickMarkValuesOnly"), ("NSVertical", "vertical"),
                      ("NSValueWraps", "valueWraps"), ("NSAutorepeat", "autorepeat"),
                      ("NSIndicatorStyle", "levelIndicatorStyle")):
        bag[name] = (int(a.get(key) or 0), 0.0)
    R.ret(obj)


def _take_cell(R: Runtime, obj: int) -> None:
    """The control starts with what its archived cell says."""
    v, cell = view(R, obj), R.state.get(("cell", obj))
    bag = R.state.get(("props", cell), {}) if cell else {}
    if "maxValue" not in bag:
        return
    v.range = (bag["minValue"][1], bag["maxValue"][1])
    v.value = bag["doubleValue"][1]
    v.text = "%g" % v.value
    mine = R.state.setdefault(("props", obj), {})
    for name in ("numberOfTickMarks", "tickMarkPosition", "allowsTickMarkValuesOnly", "vertical", "valueWraps",
                 "autorepeat", "increment", "levelIndicatorStyle"):
        mine.setdefault(name, bag[name])


def _init(cls: str, kind: str, most: float) -> None:
    @method(cls, "initWithFrame:", "initWithCoder:")
    def init(R, obj, sel):
        args = (R.x(2),) if sel == "initWithCoder:" else ()
        obj = R.send(obj, sel, *args, cls=R.host("NSControl"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
        v = view(R, obj)
        v.kind = kind
        if args:
            _take_cell(R, obj)
        else:
            v.range = (0.0, most)
        R.ret(obj)


_init("NSSlider", "slider", 1.0)
_init("NSStepper", "stepper", 59.0)
_init("NSLevelIndicator", "level", 5.0)


for _cls in ("NSSlider", "NSStepper", "NSLevelIndicator"):
    @method(_cls, "doubleValue", "minValue", "maxValue", "floatValue", "increment")
    def _get(R, obj, sel):
        v = view(R, obj)
        if sel == "increment":
            return R.ret_d(R.state.get(("props", obj), {}).get("increment", (0, 1.0))[1])
        R.result(sel, {"minValue": v.range[0], "maxValue": v.range[1]}.get(sel, v.value))

    @method(_cls, "integerValue", "intValue")
    def _get_int(R, obj, sel):
        R.ret(int(view(R, obj).value) & 0xFFFFFFFFFFFFFFFF)

    @method(_cls, "setMinValue:", "setMaxValue:", "setDoubleValue:", "setFloatValue:", "setIntegerValue:", "setIntValue:")
    def _set(R, obj, sel):
        v = view(R, obj)
        x = R.f(0) if sel == "setFloatValue:" else R.d(0)
        if sel in ("setIntegerValue:", "setIntValue:"):
            bits = 64 if sel == "setIntegerValue:" else 32
            x = R.x(2) & (1 << bits) - 1
            x = float(x - (1 << bits) if x >> (bits - 1) else x)
        if sel == "setMinValue:":
            v.range = (x, v.range[1])
        elif sel == "setMaxValue:":
            v.range = (v.range[0], x)
        else:
            v.value = max(v.range[0], min(v.range[1], x)) if v.range[1] > v.range[0] else x
            v.text = "%g" % v.value
        appkit._changed(R, v)

    @method(_cls, "numberOfTickMarks", "tickMarkPosition", "allowsTickMarkValuesOnly", "isVertical", "valueWraps",
            "autorepeat", "sliderType", "levelIndicatorStyle")
    def _get_flags(R, obj, sel):
        v = view(R, obj)
        if sel == "isVertical":
            return R.ret(int(v.frame[3] > v.frame[2]))
        R.ret(bag_value(R, obj, sel, 1 if sel == "autorepeat" else 0))


def snapped(R: Runtime, v, value: float) -> float:
    """A slider that stops only at its tick marks."""
    n = bag_value(R, v.obj, "numberOfTickMarks")
    lo, hi = v.range
    if n > 1 and bag_value(R, v.obj, "allowsTickMarkValuesOnly") & 0xFF and hi > lo:
        return lo + round((value - lo) / (hi - lo) * (n - 1)) * (hi - lo) / (n - 1)
    return value


@method("NSSlider", "tickMarkValueAtIndex:")
def _tick_value(R, obj, sel):
    n, (lo, hi) = bag_value(R, obj, "numberOfTickMarks"), view(R, obj).range
    R.ret_d(lo + (hi - lo) * R.x(2) / (n - 1) if n > 1 else (lo + hi) / 2)


@method("NSSlider", "closestTickMarkValueToValue:")
def _tick_closest(R, obj, sel):
    n, (lo, hi), x = bag_value(R, obj, "numberOfTickMarks"), view(R, obj).range, R.d(0)
    R.ret_d(lo + round((x - lo) / (hi - lo) * (n - 1)) * (hi - lo) / (n - 1) if n > 1 and hi > lo else x)


def _draw_slider(R: Runtime, v, p) -> None:
    from .gui import draw

    w, h = v.frame[2:]
    vertical = h > w * 1.5 or h > w
    n = bag_value(R, v.obj, "numberOfTickMarks")
    if n > 1:
        for i in range(n):
            if vertical:
                p.fill_rect((w - 5.0, 8 + (h - 16) * i / (n - 1) - 0.5, 4.0, 1.0), (0.6, 0.6, 0.6, 1))
            else:
                p.fill_rect((8 + (w - 16) * i / (n - 1) - 0.5, h - 5.0, 1.0, 4.0), (0.6, 0.6, 0.6, 1))
    draw.slider(gui(R), p, (0.0, 0.0, w - (6 if n > 1 and vertical else 0), h - (6 if n > 1 and not vertical else 0)),
                v.value, *v.range, vertical=vertical)


# ======================================================================= NSStepper, NSLevelIndicator

@method("NSStepper", "mouseDown:")
def _stepper_down(R, obj, sel):
    from .appkit_events import _info
    from .appkit_fields import control_value_changed

    v = view(R, obj)
    if not v.enabled:
        return
    y = from_window(R, obj, *_info(R, R.x(2))["location"])[1]
    up = (y > v.frame[3] / 2) != v.flipped
    step = R.state.get(("props", obj), {}).get("increment", (0, 1.0))[1] or 1.0
    (lo, hi), new = v.range, v.value + (step if up else -step)
    if bag_value(R, obj, "valueWraps") & 0xFF and hi > lo:
        new = lo if new > hi else hi if new < lo else new
    v.value = max(lo, min(hi, new)) if hi > lo else new
    v.text = "%g" % v.value
    control_value_changed(R, v)
    appkit._changed(R, v)
    if v.action:
        perform_action(R, v.action, v.target, obj)


@method("NSStepper", "mouseUp:", "mouseDragged:")
def _stepper_up(R, obj, sel):
    pass


def _draw_stepper(R: Runtime, v, p) -> None:
    from .gui import draw

    draw.stepper(gui(R), p, (0.0, 0.0, v.frame[2], v.frame[3]))


@method("NSLevelIndicator", "warningValue", "criticalValue")
def _level_limits(R, obj, sel):
    R.ret_d(R.state.get(("props", obj), {}).get(sel, (0, 0.0))[1])


def _draw_level(R: Runtime, v, p) -> None:
    style, (w, h), (lo, hi) = bag_value(R, v.obj, "levelIndicatorStyle", 1), v.frame[2:], v.range
    if style == 3:                                        # a rating: stars
        from .symbols import picture

        side = min(h, 14.0)
        for i in range(max(0, min(20, int(v.value)))):
            pixels = picture("star.fill", 42, (0.35, 0.35, 0.35))
            p.image((i * (side + 1), (h - side) / 2, side, side), 42, 42, pixels, 1.0)
        return
    props = R.state.get(("props", v.obj), {})
    warning, critical = (props.get(k, (0, 0.0))[1] for k in ("warningValue", "criticalValue"))
    color = (0.2, 0.75, 0.35, 1.0)
    if critical or warning:
        falling = critical < warning                      # low is bad
        bad = [name for name, x in (("critical", critical), ("warning", warning)) if x and
               (v.value <= x if falling else v.value >= x)]
        color = (0.93, 0.3, 0.25, 1.0) if "critical" in bad else (0.98, 0.75, 0.15, 1.0) if bad else color
    p.fill_rect((0.0, 0.0, w, h), (0.87, 0.87, 0.87, 1.0))
    if hi > lo:
        p.fill_rect((0.0, 0.0, w * max(0.0, min(1.0, (v.value - lo) / (hi - lo))), h), color)
    if style == 2 and hi - lo >= 1:                       # discrete capacity: cells
        for i in range(1, min(100, int(hi - lo))):
            p.fill_rect((w * i / (hi - lo) - 0.5, 0.0, 1.0, h), (0.96, 0.96, 0.96, 1.0))


appkit.HOST_DRAW.update({"progress": _draw_progress, "stepper": _draw_stepper, "level": _draw_level,
                         "slider": _draw_slider})


# ======================================================================= NSAnimationContext

@method("NSAnimationContext", "duration")
def _anim_duration(R, obj, sel):
    R.ret_d(R.state.get(("props", obj), {}).get("duration", (0, 0.25))[1])


@method("NSAnimationContext", "allowsImplicitAnimation", "timingFunction", "completionHandler")
def _anim_get(R, obj, sel):
    R.ret(bag_value(R, obj, sel))


@method("NSAnimationContext", "setCompletionHandler:")
def _anim_completion(R, obj, sel):
    from .dispatch import later
    from .objc import call_block

    if R.x(2):                                            # nothing takes time here: it is over at once
        block = R.m.call(R.m.stub_for("__Block_copy"), R.x(2))
        later(R, 0.0, lambda: call_block(R, block))


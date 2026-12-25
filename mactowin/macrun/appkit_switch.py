"""NSSwitch: the control that slides from off to on."""

from __future__ import annotations

from . import appkit
from .appkit import Runtime, perform_action, view
from .appkit_extras import APPKIT_MODULES, bag_value
from .objc import host_class, method

APPKIT_MODULES.add("appkit_switch")
host_class("NSSwitch", "NSControl")
_SIZES = {0: (38.0, 22.0), 1: (32.0, 18.0), 2: (26.0, 15.0), 3: (44.0, 26.0)}            # NSControlSize: regular, small, mini, large


@method("NSSwitch", "initWithFrame:", "initWithCoder:")
def _init(R, obj, sel):
    args = (R.x(2),) if sel == "initWithCoder:" else ()
    obj = R.send(obj, sel, *args, cls=R.host("NSControl"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
    view(R, obj).kind = "switch"
    R.ret(obj)


@method("NSSwitch", "state")
def _state(R, obj, sel):
    R.ret(view(R, obj).state)


@method("NSSwitch", "setState:")
def _set_state(R, obj, sel):
    v = view(R, obj)
    v.state = R.x(2)
    v.text = str(v.state)
    appkit._changed(R, v)


@method("NSSwitch", "intrinsicContentSize")
def _size(R, obj, sel):
    R.ret_d(*_SIZES.get(bag_value(R, obj, "controlSize"), _SIZES[0]))


@method("NSSwitch", "acceptsFirstResponder")
def _accepts(R, obj, sel):
    R.ret(int(view(R, obj).enabled))


def _flip(R: Runtime, obj: int) -> None:
    from .appkit_fields import control_value_changed

    v = view(R, obj)
    if not v.enabled:
        return
    R.send(obj, "setState:", 0 if v.state else 1)
    control_value_changed(R, v)
    if v.action:
        perform_action(R, v.action, v.target, obj)


@method("NSSwitch", "mouseDown:")
@method("NSSwitch", "performClick:")
def _down(R, obj, sel):
    _flip(R, obj)


@method("NSSwitch", "mouseUp:", "mouseDragged:")
def _up(R, obj, sel):
    pass


@method("NSSwitch", "keyDown:")
def _key(R, obj, sel):
    from .appkit_events import _info

    if _info(R, R.x(2)).get("chars") == " ":
        return _flip(R, obj)
    R.send(obj, sel, R.x(2), cls=R.host("NSControl"))


def _draw(R: Runtime, v, p) -> None:
    from .gui import draw

    bw, bh = _SIZES.get(bag_value(R, v.obj, "controlSize"), _SIZES[0])
    x, y = (v.frame[2] - bw) / 2, (v.frame[3] - bh) / 2
    r = bh / 2
    fade = 1.0 if v.enabled else 0.45
    face = (*draw.ACCENT[:3], fade) if v.state == 1 else (0.75, 0.75, 0.77, fade)
    p.round_rect((x, y, bw, bh), r, r, face, True, 1)
    knob = bh - 4
    at = x + (bw - knob - 2 if v.state == 1 else 2 if v.state == 0 else (bw - knob) / 2)
    p.oval((at, y + 2.5, knob, knob), (0.0, 0.0, 0.0, 0.18 * fade), True, 1)
    p.oval((at, y + 2, knob, knob), (1.0, 1.0, 1.0, 1.0), True, 1)


appkit.HOST_DRAW["switch"] = _draw

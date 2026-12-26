"""Auto Layout: NSLayoutConstraint, layout anchors, the visual format language and NSStackView.

Constraints are solved with the Cassowary algorithm (kiwisolver, BSD licence), as Apple's engine
does. Every view in a window gets four variables (left, top, width, height) in window coordinates
(top-left origin), so constraints between any two views of a window are direct linear expressions.
Views that keep translatesAutoresizingMaskIntoConstraints are pinned to their frames.
"""

from __future__ import annotations

import re
import struct
import sys
from typing import Dict, List, Optional, Tuple

from .foundation import new_array, new_string, py_str
from .objc import Runtime, classmethod_, host_class, method

host_class("NSLayoutAnchor", "NSObject")
host_class("NSLayoutXAxisAnchor", "NSLayoutAnchor")
host_class("NSLayoutYAxisAnchor", "NSLayoutAnchor")
host_class("NSLayoutDimension", "NSLayoutAnchor")
host_class("NSLayoutGuide", "NSObject")

LEFT, RIGHT, TOP, BOTTOM, LEADING, TRAILING, WIDTH, HEIGHT, CENTER_X, CENTER_Y, LAST_BASELINE, FIRST_BASELINE = \
    range(1, 13)
REQUIRED = 1000.0


class Constraint:
    def __init__(self, first, a1, relation, second, a2, multiplier, constant, priority=REQUIRED):
        self.first, self.a1, self.relation = first, a1, relation
        self.second, self.a2 = second, a2
        self.multiplier, self.constant, self.priority = multiplier, constant, priority
        self.active = False
        self.identifier = ""


def _s0(R: Runtime) -> float:
    return R.m.s(0)


def _c(R: Runtime, obj: int) -> Constraint:
    c = R.state.get(obj)
    if not isinstance(c, Constraint):
        c = R.state[obj] = Constraint(0, 0, 0, 0, 0, 1.0, 0.0)
    return c


def _all(R: Runtime) -> Dict[int, None]:
    return R.data_cells.setdefault("constraints", {})


def settled(R: Runtime, obj: int) -> Tuple[bool, bool]:
    """Do constraints say how wide a view is, and how high? (Then it does not make itself as large as it would like to be.)"""
    from .appkit import view

    if getattr(view(R, obj), "translates", True):
        return False, False
    sides = set()
    for o in _all(R):
        c = R.state.get(o)
        if c is not None and c.active and c.relation == 0 and obj in (c.first, c.second):
            sides.add(c.a1 if c.first == obj else c.a2)
    places = bool(sides & {1, 5}) + bool(sides & {2, 6}) + (9 in sides)         # left, right, the middle: two of them make a width
    return 7 in sides or places > 1, 8 in sides or len(sides & {3, 4, 10}) > 1


def new_constraint(R: Runtime, c: Constraint) -> int:
    obj = R.alloc(R.host("NSLayoutConstraint"))
    R.state[obj] = c
    return obj


def _activate(R: Runtime, obj: int, on: bool) -> None:
    c = _c(R, obj)
    c.active = on
    if on:
        _all(R)[obj] = None
    else:
        _all(R).pop(obj, None)
    request_layout(R)


def request_layout(R: Runtime) -> None:
    R.data_cells["layout_dirty"] = True
    from .appkit import app_state

    st = app_state(R)
    if st.backend is not None and st.running:
        st.backend.layout_soon()


# ======================================================================= NSLayoutConstraint

@classmethod_("NSLayoutConstraint", "constraintWithItem:attribute:relatedBy:toItem:attribute:multiplier:constant:")
def _constraint_items(R, cls, sel):
    def i32(v):
        return struct.unpack("<i", struct.pack("<I", v & 0xFFFFFFFF))[0]
    c = Constraint(R.x(2), i32(R.x(3)), i32(R.x(4)), R.x(5), i32(R.x(6)), R.d(0), R.d(1))
    R.ret(new_constraint(R, c))


@classmethod_("NSLayoutConstraint", "activateConstraints:", "deactivateConstraints:")
def _activate_list(R, cls, sel):
    for obj in list(R.state.get(R.x(2), [])):
        _activate(R, obj, sel.startswith("activate"))


@classmethod_("NSLayoutConstraint", "constraintsWithVisualFormat:options:metrics:views:")
def _visual_format(R, cls, sel):
    fmt = py_str(R, R.x(2))
    views = {str(k[1]): v for k, (_kk, v) in (R.state.get(R.x(5)) or {}).items()}
    metrics = {}
    for k, (_kk, v) in (R.state.get(R.x(4)) or {}).items():
        num = R.state.get(v)
        metrics[str(k[1])] = float(num[0]) if isinstance(num, tuple) else 0.0
    found = parse_visual_format(fmt, views, metrics, R)
    named = [views[n] for n in re.findall(r"\[(\w+)", fmt) if n in views]
    for attr in range(LEFT, FIRST_BASELINE + 1):             # NSLayoutFormatAlignAll...: 1 << the attribute
        if R.x(3) >> attr & 1 and attr not in (WIDTH, HEIGHT):
            found += [Constraint(a, attr, 0, b, attr, 1.0, 0.0) for a, b in zip(named, named[1:])]
    R.ret(new_array(R, [new_constraint(R, c) for c in found]))


@method("NSLayoutConstraint", "setActive:")
def _set_active(R, obj, sel):
    _activate(R, obj, bool(R.x(2) & 0xFF))


@method("NSLayoutConstraint", "isActive")
def _is_active(R, obj, sel):
    R.ret(1 if _c(R, obj).active else 0)


@method("NSLayoutConstraint", "constant")
def _constant(R, obj, sel):
    R.ret_d(_c(R, obj).constant)


@method("NSLayoutConstraint", "setConstant:")
def _set_constant(R, obj, sel):
    _c(R, obj).constant = R.d(0)
    request_layout(R)


@method("NSLayoutConstraint", "multiplier")
def _multiplier(R, obj, sel):
    R.ret_d(_c(R, obj).multiplier)


@method("NSLayoutConstraint", "priority")
def _priority(R, obj, sel):
    R.m.set_s(0, _c(R, obj).priority)


@method("NSLayoutConstraint", "setPriority:")
def _set_priority(R, obj, sel):
    _c(R, obj).priority = _s0(R)
    request_layout(R)


@method("NSLayoutConstraint", "firstItem")
def _first_item(R, obj, sel):
    R.ret(_c(R, obj).first)


@method("NSLayoutConstraint", "firstAttribute", "secondAttribute", "relation")
def _parts(R, obj, sel):
    c = _c(R, obj)
    R.ret({"firstAttribute": c.a1, "secondAttribute": c.a2}.get(sel, c.relation) & 0xFFFFFFFFFFFFFFFF)


@method("NSLayoutConstraint", "secondItem")
def _second_item(R, obj, sel):
    R.ret(_c(R, obj).second)


@method("NSLayoutConstraint", "setIdentifier:")
def _set_identifier(R, obj, sel):
    _c(R, obj).identifier = py_str(R, R.x(2))


def constraint_from_coder(R: Runtime, obj: int, st) -> None:
    """A constraint archived by Interface Builder (NSLayoutConstraint in a nib)."""
    from .appkit import view

    a = st.arch

    def item(key):
        v = a.get(key)
        return st.loader.value(v) if v is not None else 0

    def num(*keys, default=0.0):
        for k in keys:
            v = a.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                return float(v)
        return default
    first = item("NSFirstItem")
    second = item("NSSecondItem")
    constant = num("NSConstantV2", "NSConstant")
    if a.get("NSSymbolicConstant") is not None and second:      # "NSSpace": the standard distance
        inside = any(R.is_kind(x, "NSView") and view(R, x).superview == y for x, y in ((first, second), (second, first)))
        constant = 20.0 if inside else 8.0
    c = Constraint(first, int(num("NSFirstAttributeV2", "NSFirstAttribute")), int(num("NSRelation")),
                   second, int(num("NSSecondAttributeV2", "NSSecondAttribute")),
                   num("NSMultiplier", default=1.0) or 1.0, constant,
                   num("NSPriority", default=REQUIRED))
    R.state[obj] = c


# ======================================================================= anchors

def _anchor(R: Runtime, item: int, attr: int) -> int:
    kind = ("NSLayoutDimension" if attr in (WIDTH, HEIGHT) else
            "NSLayoutYAxisAnchor" if attr in (TOP, BOTTOM, CENTER_Y, FIRST_BASELINE, LAST_BASELINE) else
            "NSLayoutXAxisAnchor")
    key = ("anchor", item, attr)
    a = R.data_cells.get(key)
    if a is None:
        a = R.alloc(R.host(kind))
        R.state[a] = (item, attr)
        R.data_cells[key] = a
    return a


@method("NSLayoutConstraint", "firstAnchor", "secondAnchor")
def _constraint_anchor(R, obj, sel):
    c = _c(R, obj)
    item, attr = (c.first, c.a1) if sel[0] == "f" else (c.second, c.a2)
    R.ret(_anchor(R, item, attr) if item and attr else 0)


@method("NSLayoutAnchor", "item")
def _anchor_item(R, obj, sel):
    R.ret(R.state[obj][0])


@method("NSLayoutAnchor", "name")
def _anchor_name(R, obj, sel):
    R.ret(new_string(R, {LEFT: "left", RIGHT: "right", TOP: "top", BOTTOM: "bottom", LEADING: "leading", TRAILING: "trailing", WIDTH: "width",
                         HEIGHT: "height", CENTER_X: "centerX", CENTER_Y: "centerY", FIRST_BASELINE: "firstBaseline",
                         LAST_BASELINE: "lastBaseline"}.get(R.state[obj][1], "")))


for _name, _attr in (("leadingAnchor", LEADING), ("trailingAnchor", TRAILING), ("leftAnchor", LEFT),
                     ("rightAnchor", RIGHT), ("topAnchor", TOP), ("bottomAnchor", BOTTOM), ("widthAnchor", WIDTH),
                     ("heightAnchor", HEIGHT), ("centerXAnchor", CENTER_X), ("centerYAnchor", CENTER_Y),
                     ("firstBaselineAnchor", FIRST_BASELINE), ("lastBaselineAnchor", LAST_BASELINE)):
    method("NSView", _name)(lambda R, obj, sel, _a=_attr: R.ret(_anchor(R, obj, _a)))
    method("NSLayoutGuide", _name)(lambda R, obj, sel, _a=_attr: R.ret(_anchor(R, obj, _a)))


def _anchor_constraint(R: Runtime, obj: int, relation: int, other: int, constant: float, multiplier: float = 1.0):
    item, attr = R.state[obj]
    if other:
        o_item, o_attr = R.state[other]
    else:
        o_item, o_attr = 0, 0
    R.ret(new_constraint(R, Constraint(item, attr, relation, o_item, o_attr, multiplier, constant)))


for _sel, _rel in (("constraintEqualToAnchor:", 0), ("constraintGreaterThanOrEqualToAnchor:", 1),
                   ("constraintLessThanOrEqualToAnchor:", -1)):
    method("NSLayoutAnchor", _sel)(lambda R, obj, sel, _r=_rel: _anchor_constraint(R, obj, _r, R.x(2), 0.0))
    method("NSLayoutAnchor", _sel.replace(":", ":constant:"))(
        lambda R, obj, sel, _r=_rel: _anchor_constraint(R, obj, _r, R.x(2), R.d(0)))
    method("NSLayoutDimension", _sel.replace(":", ":multiplier:"))(
        lambda R, obj, sel, _r=_rel: _anchor_constraint(R, obj, _r, R.x(2), 0.0, R.d(0)))
    method("NSLayoutDimension", _sel.replace(":", ":multiplier:constant:"))(
        lambda R, obj, sel, _r=_rel: _anchor_constraint(R, obj, _r, R.x(2), R.d(1), R.d(0)))
for _sel, _rel in (("constraintEqualToConstant:", 0), ("constraintGreaterThanOrEqualToConstant:", 1),
                   ("constraintLessThanOrEqualToConstant:", -1)):
    method("NSLayoutDimension", _sel)(lambda R, obj, sel, _r=_rel: _anchor_constraint(R, obj, _r, 0, R.d(0)))
for _sel, _rel in (("constraintEqualToSystemSpacingAfterAnchor:multiplier:", 0),
                   ("constraintGreaterThanOrEqualToSystemSpacingAfterAnchor:multiplier:", 1)):
    method("NSLayoutAnchor", _sel)(lambda R, obj, sel, _r=_rel: _anchor_constraint(R, obj, _r, R.x(2), 8.0 * R.d(0)))


# ======================================================================= views

@method("NSView", "translatesAutoresizingMaskIntoConstraints")
def _tamic(R, obj, sel):
    from .appkit import view

    R.ret(1 if getattr(view(R, obj), "translates", True) else 0)


@method("NSView", "setTranslatesAutoresizingMaskIntoConstraints:")
def _set_tamic(R, obj, sel):
    from .appkit import view

    view(R, obj).translates = bool(R.x(2) & 0xFF)
    request_layout(R)


def priority_of(v, kind: str, axis: str) -> float:
    """How firmly a view keeps to the size it would like: kind "hug" (no larger) or "resist" (no smaller), axis "h" or "v"."""
    own = getattr(v, f"{kind}_{axis}", None)
    if own is not None:
        return own
    if kind == "resist":
        return 750.0
    return 750.0 if axis == "v" and v.kind != "view" or v.kind == "switch" else 251.0 if v.kind == "label" else 250.0      # (AppKit's defaults)


@method("NSView", "contentHuggingPriorityForOrientation:", "contentCompressionResistancePriorityForOrientation:")
def _hugging(R, obj, sel):
    from .appkit import view

    R.ret_f(priority_of(view(R, obj), "hug" if "Hugging" in sel else "resist", "v" if R.x(2) else "h"))


@method("NSView", "setContentHuggingPriority:forOrientation:", "setContentCompressionResistancePriority:forOrientation:")
def _set_hugging(R, obj, sel):
    from .appkit import view

    v = view(R, obj)
    kind = "hug" if "Hugging" in sel else "resist"
    setattr(v, f"{kind}_{'v' if R.x(2) else 'h'}", _s0(R))


@method("NSView", "addConstraint:", "addConstraints:")
def _add_constraint(R, obj, sel):
    items = R.state.get(R.x(2), []) if sel == "addConstraints:" else [R.x(2)]
    for c in items:
        _activate(R, c, True)


@method("NSView", "removeConstraint:", "removeConstraints:")
def _remove_constraint(R, obj, sel):
    items = R.state.get(R.x(2), []) if sel == "removeConstraints:" else [R.x(2)]
    for c in items:
        _activate(R, c, False)


@method("NSView", "constraints")
def _constraints(R, obj, sel):
    R.ret(new_array(R, [c for c in _all(R) if _c(R, c).first == obj or _c(R, c).second == obj]))


@method("NSView", "layoutSubtreeIfNeeded")
def _layout_now(R, obj, sel):
    from .appkit import view, window

    v = view(R, obj)
    if v.window:
        layout_window(R, window(R, v.window))
    else:
        request_layout(R)


@method("NSView", "setNeedsLayout:")
def _needs_layout(R, obj, sel):
    from .appkit import view

    if R.x(2) & 0xFF:
        view(R, obj).needs_layout = True
        request_layout(R)


@method("NSView", "needsLayout")
def _get_needs_layout(R, obj, sel):
    from .appkit import view

    R.ret(1 if view(R, obj).needs_layout else 0)


@method("NSView", "setNeedsUpdateConstraints:")
def _needs_constraints(R, obj, sel):
    from .appkit import view

    view(R, obj).needs_constraints = bool(R.x(2) & 0xFF)
    if R.x(2) & 0xFF:
        request_layout(R)


@method("NSView", "needsUpdateConstraints")
def _get_needs_constraints(R, obj, sel):
    from .appkit import view

    R.ret(1 if view(R, obj).needs_constraints else 0)


@method("NSView", "updateConstraints")
def _update_constraints(R, obj, sel):
    from .appkit import view

    view(R, obj).needs_constraints = False


@method("NSView", "updateConstraintsForSubtreeIfNeeded")
def _update_subtree(R, obj, sel):
    from .appkit import view

    update_constraints(R, view(R, obj))


@method("NSWindow", "updateConstraintsIfNeeded", "layoutIfNeeded")
def _window_update(R, obj, sel):
    from .appkit import view, window

    w = window(R, obj)
    if sel == "layoutIfNeeded":
        layout_window(R, w)
    elif w.top:
        update_constraints(R, view(R, w.top))


@classmethod_("NSView", "requiresConstraintBasedLayout")
def _requires(R, cls, sel):
    R.ret(0)


@method("NSViewController", "updateViewConstraints")
def _controller_constraints(R, obj, sel):
    from .appkit import view

    v = R.send(obj, "view")
    if v:
        view(R, v).needs_constraints = False


def _of_the_program(R: Runtime, obj: int, sel: str) -> bool:
    found = R.lookup(R.class_of(obj), sel)
    return bool(found) and found[0] == "guest"


def update_constraints(R: Runtime, v) -> None:
    """The first pass of a layout: views that need it bring their constraints up to date, subviews first."""
    from .appkit import view

    for s in list(v.subviews):
        update_constraints(R, view(R, s))
    if v.needs_constraints:
        v.needs_constraints = False
        controller = R.data_cells.get(("controller-of", v.obj), 0)
        if controller and _of_the_program(R, controller, "updateViewConstraints"):
            R.send(controller, "updateViewConstraints")
        elif _of_the_program(R, v.obj, "updateConstraints"):
            R.send(v.obj, "updateConstraints")
        v.needs_constraints = False


def _layout_pass(R: Runtime, v) -> None:
    """The last pass: -layout of the views that need it, superviews first, their controllers told."""
    from .appkit import view

    if v.needs_layout:
        v.needs_layout = False
        controller = R.data_cells.get(("controller-of", v.obj), 0)
        if controller:
            R.send(controller, "viewWillLayout")
        if _of_the_program(R, v.obj, "layout"):
            R.send(v.obj, "layout")
        if controller:
            R.send(controller, "viewDidLayout")
    for s in list(v.subviews):
        _layout_pass(R, view(R, s))


@method("NSView", "fittingSize")
def _fitting_size(R, obj, sel):
    R.ret_d(*fitting_size(R, obj))


def layout_alone(R: Runtime, obj: int) -> None:
    """Solve the constraints inside a view whose own frame is settled."""
    from .appkit import WindowState, view

    alone = WindowState(0, (0.0, 0.0) + tuple(view(R, obj).frame[2:]), 0)
    alone.content = obj
    frame = view(R, obj).frame
    _solve(R, alone)
    view(R, obj).frame = frame


def allowed_size(R: Runtime, obj: int, width: float, height: float) -> Tuple[float, float]:
    """A size for a view close to the given one, as its constraints allow: larger where its content needs it."""
    from .appkit import WindowState, view

    update_constraints(R, view(R, obj))
    alone = WindowState(0, (0.0, 0.0, width, height), 0)
    alone.content = obj
    return _solve(R, alone, fit=True, near=True) or (width, height)


def limits_of(R: Runtime, obj: int, axis: int) -> Tuple[float, float]:
    """How narrow and how wide (axis 1: low and high) the constraints inside a view let it be, whatever its frame says."""
    from .appkit import WindowState, view

    out = []
    for wish in (0.0, 1e5):
        size = list(view(R, obj).frame[2:])
        size[axis] = wish
        alone = WindowState(0, (0.0, 0.0) + tuple(size), 0)
        alone.content = obj
        found = _solve(R, alone, fit=True, near=True, hold=FRAME_PRIORITY)
        out.append(round(found[axis], 3) if found else wish)
    return out[0], out[1] if out[1] < 9e4 else 1e9


def fitting_size(R: Runtime, obj: int) -> Tuple[float, float]:
    """The smallest size a view's constraints allow it."""
    from .appkit import WindowState, view

    v = view(R, obj)
    w, h = intrinsic_size(R, v)
    if v.subviews or w < 0 or h < 0:
        update_constraints(R, v)
        alone = WindowState(0, (0.0, 0.0, 0.0, 0.0), 0)
        alone.content = obj
        found = _solve(R, alone, fit=True)
        if found:
            return max(w, found[0], 0.0), max(h, found[1], 0.0)
    return max(w, 0.0), max(h, 0.0)


@method("NSView", "intrinsicContentSize")
def _intrinsic(R, obj, sel):
    from .appkit import view

    v = view(R, obj)
    w, h = intrinsic_size(R, v, ask_program=False)
    left, top, right, bottom = alignment_insets(R, v)     # (it speaks of the alignment rectangle)
    R.ret_d(w - left - right if w >= 0 else w, h - top - bottom if h >= 0 else h)


@method("NSView", "safeAreaLayoutGuide", "layoutMarginsGuide")
def _guide(R, obj, sel):
    key = ("guide", obj, sel)
    g = R.data_cells.get(key)
    if g is None:
        g = R.alloc(R.host("NSLayoutGuide"))
        R.state[g] = {"owner": obj, "inset": 20.0 if sel == "layoutMarginsGuide" else 0.0}
        R.data_cells[key] = g
    R.ret(g)


@method("NSView", "addLayoutGuide:")
def _add_guide(R, obj, sel):
    """A rectangle of its own for constraints: like a view that is not seen."""
    g = R.x(2)
    st = R.state.get(g)
    if not isinstance(st, dict):
        st = R.state[g] = {"frame": (0.0, 0.0, 0.0, 0.0)}
    if st.get("owner") and st["owner"] != obj:
        R.send(st["owner"], "removeLayoutGuide:", g)
    st.update(owner=obj, inset=0.0, free=True)
    R.state.setdefault(("guides", obj), []).append(R.send(g, "retain"))


@method("NSView", "removeLayoutGuide:")
def _remove_guide(R, obj, sel):
    mine = R.state.get(("guides", obj), [])
    if R.x(2) in mine:
        mine.remove(R.x(2))
        R.state[R.x(2)]["owner"] = 0


@method("NSView", "layoutGuides")
def _guides(R, obj, sel):
    from .foundation import new_array

    R.ret(new_array(R, R.state.get(("guides", obj), [])))


@method("NSLayoutGuide", "owningView")
def _guide_owner(R, obj, sel):
    R.ret((R.state.get(obj) or {}).get("owner", 0))


@method("NSLayoutGuide", "frame")
def _guide_frame(R, obj, sel):
    from .appkit import view

    st = R.state.get(obj) or {}
    if st.get("free") or not st.get("owner"):
        return R.ret_d(*st.get("frame", (0.0,) * 4))
    v = view(R, st["owner"])
    _x, _y, w, h = v.frame
    top, left, bottom, right = _guide_insets(R, st)
    R.ret_d(left, top if v.flipped else bottom, max(0.0, w - left - right), max(0.0, h - top - bottom))


def _guide_insets(R: Runtime, g: dict) -> Tuple[float, float, float, float]:
    """(top, left, bottom, right) of a view's own guides: its margins, and what is not safe to put anything in."""
    from .appkit import view
    from .appkit_small import safe_insets

    if g.get("free") or not g.get("owner"):
        return (0.0,) * 4
    top, left, bottom, right = safe_insets(R, view(R, g["owner"]))
    return top + g["inset"], left + g["inset"], bottom + g["inset"], right + g["inset"]


NO_INTRINSIC = -1.0


def alignment_insets(R: Runtime, v) -> Tuple[float, float, float, float]:
    """(left, top, right, bottom): how far inside a view's frame what one sees of it lies. Constraints, stacks
    and grids place that, not the frame. The numbers are those the nibs of real programs agree on."""
    found = R.lookup(R.class_of(v.obj), "alignmentRectInsets")
    if found and found[0] == "guest":                        # (an NSEdgeInsets: top, left, bottom, right)
        top, left, bottom, right = R.send(v.obj, "alignmentRectInsets", full=True)[2][:4]
        return left, top, right, bottom
    small = v.font[0] < 12
    if v.kind == "label":
        return 2.0, 0.0, 2.0, 0.0
    if v.kind == "button":
        from .appkit_extras import bag_value

        if not bag_value(R, v.obj, "bordered", 1) & 0xFF or bag_value(R, v.obj, "bezelStyle", 1) not in (0, 1):
            return 0.0, 0.0, 0.0, 0.0
        return (5.0, 4.0, 5.0, 6.0) if small else (6.0, 5.0, 6.0, 7.0)
    if v.kind in ("checkbox", "radio"):
        return (1.0, 1.0, 2.0, 1.0) if small else (2.0, 2.0, 2.0, 2.0)
    if v.kind == "popup":
        return 3.0, 1.0, 4.0, 4.0
    if v.kind == "slider":
        return 2.0, 0.0, 2.0, 0.0
    if v.kind == "box":
        style = R.send(v.obj, "boxType")
        if style == 2:                                        # a separator: one line in a frame of 5
            return (0.0, 2.0, 0.0, 2.0) if v.frame[2] >= v.frame[3] else (2.0, 0.0, 2.0, 0.0)
        if style == 0:
            return 3.0, 0.0, 3.0, 4.0
    return 0.0, 0.0, 0.0, 0.0


@method("NSView", "alignmentRectInsets")
def _alignment_insets(R, obj, sel):
    from .appkit import view

    left, top, right, bottom = alignment_insets(R, view(R, obj))
    R.ret_d(top, left, bottom, right)


@method("NSView", "alignmentRectForFrame:", "frameForAlignmentRect:")
def _alignment_rect(R, obj, sel):
    from .appkit import view

    x, y, w, h = (R.d(i) for i in range(4))
    left, top, right, bottom = alignment_insets(R, view(R, obj))
    low = top if view(R, view(R, obj).superview).flipped else bottom
    way = 1 if sel.startswith("alignment") else -1
    R.ret_d(x + way * left, y + way * low, w - way * (left + right), h - way * (top + bottom))


def intrinsic_size(R: Runtime, v, ask_program: bool = True) -> Tuple[float, float]:
    """The frame size a control wants (text and font), or what the program's -intrinsicContentSize makes of it."""
    if ask_program:
        found = R.lookup(R.class_of(v.obj), "intrinsicContentSize")
        if found and found[0] == "guest":
            w, h = R.send(v.obj, "intrinsicContentSize", full=True)[2][:2]
            left, top, right, bottom = alignment_insets(R, v)
            return w + left + right if w >= 0 else w, h + top + bottom if h >= 0 else h
    size = v.font[0]
    measured = None
    if v.kind in ("button", "checkbox", "radio", "label", "field", "popup"):
        from .appkit import app_state, popup_titles

        backend = app_state(R).backend
        text = v.text
        if v.kind == "popup":   # wide enough for its longest item
            text = max(popup_titles(R, v) + [v.text], key=len)
        if backend is not None:
            measured = backend.measure_text(text, v.font)
    lines = v.text.count("\n") + 1
    if measured is not None:
        text_w, text_h = measured
    else:   # an estimate when no backend can measure
        text_w = max(len(line) for line in v.text.split("\n")) * size * 0.56
        text_h = lines * size * 1.25
    if v.kind == "button":
        from .appkit_extras import bag_value

        style = {9: (25.0, 25.0), 5: (13.0, 13.0), 14: (26.0, 25.0)}.get(bag_value(R, v.obj, "bezelStyle", 1))
        if style:                                             # help and disclosure buttons
            return style
        return max(text_w + 32, 60.0), max(32.0 if size >= 13 else 28.0, text_h + 14)
    if v.kind in ("checkbox", "radio"):
        return text_w + 22, max(18.0, text_h)
    if v.kind == "label":
        from .appkit_labels import label_size, preferred_width, text_mode

        limit = preferred_width(R, v)
        if limit and text_w + 4 > limit and text_mode(R, v)[0]:
            return label_size(R, v, limit)
        return text_w + 4, text_h + 2
    if v.kind == "field":
        # one that is edited has no width of its own; without any other hint it gets a usable one
        from .appkit_labels import frame_style

        return (NO_INTRINSIC if v.editable and v.frame[2] > 0 else max(text_w + 8, 96.0)), text_h + (8 if frame_style(R, v)[0] else 2)
    if v.kind == "popup":
        return text_w + 42, 25.0
    if v.kind == "slider":
        return NO_INTRINSIC, 21.0
    if v.kind == "image":
        from .appkit_extras import _img

        image = R.state.get(("image", v.obj), 0)
        return tuple(float(n) for n in _img(R, image).size) if image else (NO_INTRINSIC, NO_INTRINSIC)
    if v.kind == "progress":
        from .appkit_indicators import progress_size

        return progress_size(R, v.obj)
    if v.kind == "switch":
        from .appkit_extras import bag_value
        from .appkit_switch import _SIZES

        return _SIZES.get(bag_value(R, v.obj, "controlSize"), _SIZES[0])
    if v.kind == "segmented":
        from .appkit import gui
        from .appkit_controls import natural_widths, segment_titles

        wide = sum(natural_widths(gui(R), segment_titles(R, v.obj), v.font))
        return (wide + 4.0, 24.0) if wide else (NO_INTRINSIC, 24.0)
    if v.kind == "box" and R.send(v.obj, "boxType") == 2:            # a separator line
        return (NO_INTRINSIC, 5.0) if v.frame[2] >= v.frame[3] else (5.0, NO_INTRINSIC)
    return NO_INTRINSIC, NO_INTRINSIC


# ======================================================================= the solver

class _Vars:
    def __init__(self, kiwi, name: str):
        self.left = kiwi.Variable(name + ".l")
        self.top = kiwi.Variable(name + ".t")
        self.width = kiwi.Variable(name + ".w")
        self.height = kiwi.Variable(name + ".h")


class _Aligned:
    """The same for a view's alignment rectangle, and where its text stands."""

    def __init__(self, R: Runtime, v, vv: _Vars):
        left, top, right, bottom = alignment_insets(R, v)
        self.left, self.top = vv.left + left, vv.top + top
        self.width, self.height = vv.width - (left + right), vv.height - (top + bottom)
        size = v.font[0]
        if v.kind in ("label", "field", "button", "checkbox", "radio", "popup", "combo"):
            # a line of text is centred in its control; the baseline lies about a third of its size below
            self.first = self.last = self.top + self.height / 2 + 0.36 * size
            if v.kind == "label" and (v.frame[3] > 2.0 * size * 1.25 or "\n" in v.text):
                self.first, self.last = self.top + size, self.top + self.height - 0.3 * size
        else:
            self.first = self.last = self.top + self.height


WINDOW_STAY_PUT = 500.0


def _resize_window_to_content(R: Runtime, w, width: float, height: float) -> None:
    """Content constraints decided the window's content size: the window takes it (keeping its top edge)."""
    from .appkit import view

    x, y, ow, oh = w.frame
    w.frame = (x, y + oh - height, width, height)
    root = view(R, w.content)
    rx, ry, _rw, _rh = root.frame
    from .appkit_extras import content_frame

    content_frame(R, w.content, root.frame, (rx, ry, width, height))


def _strength(kiwi, priority: float):
    if priority >= REQUIRED:
        return "required"
    # A higher priority wins over any reasonable number of points at a lower one, as on macOS; kiwi only
    # weighs them, so the weights grow fast: 50 -> 24, 250 -> 750, 500 -> 56 000, 750 -> 4.2 million.
    return 10.0 ** (1.0 + 0.0075 * max(1.0, min(999.0, priority)))


STAY_NEAR = 0.01                                            # weaker than any priority
STAY_SMALL = 1.0                                            # too, but wins over all that would stay near
FRAME_PRIORITY = 990.0                                      # what holds a view that is placed by its frame


def layout_window(R: Runtime, w) -> bool:
    """A layout pass of a window: constraints, frames, -layout. False if there was nothing to do."""
    from .appkit import view
    from .appkit_toolbar import layout_bar

    layout_bar(R, w)
    if not w.content:
        return False
    busy = R.data_cells.setdefault("in_layout", set())
    if w.obj in busy:                                    # asked for by a -layout or -updateConstraints
        return _solve(R, w)
    busy.add(w.obj)
    done = False
    try:
        for _ in range(3):                               # -layout may change constraints
            root = view(R, w.top)
            update_constraints(R, root)
            R.data_cells["layout_dirty"] = False
            done |= _solve(R, w)
            R.data_cells["layout_dirty"] = False
            _layout_pass(R, root)
            if w.bar_view:                               # (what stands in the toolbar)
                _layout_pass(R, view(R, w.bar_view))
            if not R.data_cells["layout_dirty"]:
                break
    finally:
        busy.discard(w.obj)
    return done


def _wrapped_heights(R: Runtime, views, var, used: Dict[int, float]) -> Dict[int, float]:
    """How high the wrapping labels must be at the widths they got; what was assumed when all are right."""
    from .appkit_labels import label_size, preferred_width, text_mode

    out, off = dict(used), False
    for v in views:
        if v.kind != "label" or not v.text or preferred_width(R, v) or not text_mode(R, v)[0]:
            continue
        natural, high = intrinsic_size(R, v)
        width = var[v.obj].width.value()
        if width < 1:
            continue
        need = label_size(R, v, width + 0.5)[1] if natural > width + 0.5 else high
        if abs(need - used.get(v.obj, high)) > 0.5:
            out[v.obj], off = need, True
    return out if off else used


def _solve(R: Runtime, w, again: bool = False, fit: bool = False, near: bool = False,
           heights: Optional[Dict[int, float]] = None, passes: int = 3, hold: float = 500.0):
    """Solve the window's constraints and update view frames. False if there was nothing to do.
    With fit, only say how small the content could be: (width, height); with near too, the size closest to
    the window's (hold: the priority of its size)."""
    from .appkit_containers import split_least, split_settled, split_strained
    from .appkit import ViewState, view, window_rect

    from .appkit_grid import absent, grid_constraints, in_grid
    from .stackview import detached, in_stack, stack_constraints

    root = view(R, w.top)
    views: List[ViewState] = []

    def walk(v):
        views.append(v)
        gone = detached(R, v) if v.stack is not None else absent(R, v) if ("grid", v.obj) in R.state else ()
        for s in v.subviews:
            if s not in gone:
                walk(view(R, s))
    walk(root)
    members = {v.obj for v in views}
    guides: Dict[int, dict] = {}
    cons = []
    for obj in list(_all(R)):
        c = _c(R, obj)
        if not c.active:
            continue
        items = [i for i in (c.first, c.second) if i]
        resolved, theirs = [], {}
        for i in items:
            g = R.state.get(i)
            if isinstance(g, dict) and "owner" in g:
                theirs[i] = g
                resolved.append(g["owner"])
            else:
                resolved.append(i)
        if resolved and all(i in members for i in resolved):
            cons.append(c)
            guides.update(theirs)
    stacks = [v for v in views if getattr(v, "stack", None) is not None]
    grids = [v for v in views if ("grid", v.obj) in R.state]
    if not cons and not stacks and not grids:
        return False
    try:
        import kiwisolver as kiwi
    except ImportError:
        if not R.data_cells.get("kiwi_warned"):
            R.data_cells["kiwi_warned"] = True
            sys.stderr.write("[layout] Auto Layout needs the kiwisolver package; keeping the archived frames\n")
        return False

    solver = kiwi.Solver()
    var: Dict[int, _Vars] = {v.obj: _Vars(kiwi, f"v{v.obj:x}") for v in views}
    scrolled = [(v, v.origin) for v in views if v.origin != (0.0, 0.0)]
    for v, _at in scrolled:                              # constraints know nothing of how far things have scrolled
        v.origin = (0.0, 0.0)
    abs_frame = {v.obj: window_rect(R, v) for v in views}
    for v, at in scrolled:
        v.origin = at
    W, H = w.frame[2], w.frame[3]
    rv = var[root.obj]
    for e in (rv.left == 0, rv.top == 0):
        solver.addConstraint(e | "required")
    # the window's size holds at NSLayoutPriorityWindowSizeStayPut (500): content constraints of higher
    # priority resize the window, as they do on macOS
    stay = _strength(kiwi, 50.0 if fit and not near else hold)         # (NSLayoutPriorityFittingSizeCompression)
    for e in (rv.width == W, rv.height == H):
        solver.addConstraint(e | stay)
    solver.addConstraint((rv.width >= 0) | "required")
    solver.addConstraint((rv.height >= 0) | "required")
    constrained = set()
    for c in cons:
        constrained.update(i for i in (c.first, c.second) if i)
    for v in views:
        if v is root:
            continue
        vv = var[v.obj]
        if v.obj == w.content:                           # (beside other views in the window's frame view)
            for e in (vv.left == rv.left, vv.top == rv.top, vv.width == rv.width, vv.height == rv.height):
                solver.addConstraint(e | "required")
            continue
        x, y, fw, fh = abs_frame[v.obj]
        solver.addConstraint((vv.width >= 0) | "required")
        solver.addConstraint((vv.height >= 0) | "required")
        # a view whose autoresizing mask becomes constraints (translatesAutoresizingMaskIntoConstraints,
        # the default for views made in code) keeps its frame even when constraints mention it, e.g. those
        # placing its own subviews; views a nib laid out with constraints archive translates = NO
        if v.placed or R.state.get(("hosted", v.superview)) == v.obj and not _positioned_by_constraints(v, cons) or getattr(v, "translates", True) and not in_stack(R, v) and not in_grid(R, v) and \
                (v.obj not in constrained or not _positioned_by_constraints(v, cons)):
            # a frame-based view: where its frame says (relative to its superview)
            parent = var[v.superview]
            px, py, pw, ph = abs_frame[v.superview]
            wide, high = vv.width == fw, vv.height == fh
            if v.kind == "clip":                          # a scroll view's: it grows and shrinks with that
                wide, high = vv.width == parent.width - (pw - fw), vv.height == parent.height - (ph - fh)
            across = vv.top == parent.top + (y - py)
            if v.kind != "clip" and not view(R, v.superview).flipped:         # (counted from the bottom; its mask is seen to later)
                across = vv.top + vv.height == parent.top + parent.height - (py + ph - y - fh)
            for e in (vv.left == parent.left + (x - px), across, wide, high):
                solver.addConstraint(e | _strength(kiwi, FRAME_PRIORITY))
            continue
        iw, ih = intrinsic_size(R, v)
        if heights and v.obj in heights:
            ih = heights[v.obj]
        for dim, size, axis in ((vv.width, iw, "h"), (vv.height, ih, "v")):
            if size >= 0:
                # (a frame someone gave a view above wins over the wish of what is in it to stay small)
                hug, resist = min(priority_of(v, "hug", axis), FRAME_PRIORITY - 10), priority_of(v, "resist", axis)
                solver.addConstraint((dim <= size) | _strength(kiwi, hug))
                solver.addConstraint((dim >= size) | _strength(kiwi, resist))
        # stay near the current frame when underdetermined; what a stack holds is as small as the constraints in it allow
        around = view(R, v.superview).stack if v.subviews and v.obj in constrained and in_stack(R, v) else None
        for e in (vv.left == x, vv.top == y):
            solver.addConstraint(e | STAY_NEAR)
        for dim, size, own, along in ((vv.width, fw, iw, 0), (vv.height, fh, ih, 1)):
            small = around is not None and own < 0 and around.vertical == bool(along)
            solver.addConstraint((dim == (0 if small else size)) | (STAY_SMALL if small else STAY_NEAR))
    seen = {v.obj: _Aligned(R, v, var[v.obj]) for v in views}
    free = {i: _Vars(kiwi, f"g{i:x}") for i, g in guides.items() if g.get("free")}
    for i, gv in free.items():
        base = var[guides[i]["owner"]]
        solver.addConstraint((gv.width >= 0) | "required")
        solver.addConstraint((gv.height >= 0) | "required")
        for e in (gv.left == base.left, gv.top == base.top, gv.width == 0, gv.height == 0):
            solver.addConstraint(e | STAY_NEAR)
    for v in stacks:
        stack_constraints(R, kiwi, solver, seen, v)
    for v in grids:
        grid_constraints(R, kiwi, solver, seen, v)
    splits = [v for v in views if v.kind == "split"]
    for v in splits:                                     # its panes may need room
        least = split_least(R, v.obj)
        if least:
            solver.addConstraint(((var[v.obj].width if least[0] == 0 else var[v.obj].height) >= least[1]) | _strength(kiwi, FRAME_PRIORITY))

    def expr(item, attr):
        g = guides.get(item)
        above, left, below, right = _guide_insets(R, g) if g else (0.0,) * 4
        if item in free:
            vv = free[item]
            attr = {FIRST_BASELINE: TOP, LAST_BASELINE: BOTTOM}.get(attr, attr)
        else:
            vv = seen[g["owner"] if g else item]
        if attr in (LEFT, LEADING):
            return vv.left + left
        if attr in (RIGHT, TRAILING):
            return vv.left + vv.width - right
        if attr == TOP:
            return vv.top + above
        if attr == BOTTOM:
            return vv.top + vv.height - below
        if attr == WIDTH:
            return vv.width - left - right
        if attr == HEIGHT:
            return vv.height - above - below
        if attr == CENTER_X:
            return vv.left + vv.width / 2 + (left - right) / 2
        if attr == CENTER_Y:
            return vv.top + vv.height / 2 + (above - below) / 2
        if attr == FIRST_BASELINE:
            return vv.first
        if attr == LAST_BASELINE:
            return vv.last
        return None

    broken = 0
    for c in cons:
        lhs = expr(c.first, c.a1)
        if lhs is None:
            continue
        rhs = c.constant
        if c.second and c.a2:
            other = expr(c.second, c.a2)
            if other is None:
                continue
            # Apple's y axis grows downward for Top/Bottom in this formulation too: bottom constraints
            # with positive constants mean "above", which IB already encodes with signs
            rhs = other * c.multiplier + c.constant
            if c.multiplier != 1.0 and c.a1 not in (WIDTH, HEIGHT) and c.a2 not in (WIDTH, HEIGHT):
                # places are measured from the corner of the nearest view that holds both
                base = seen[_common_ancestor(R, *(guides[i]["owner"] if i in guides else i for i in (c.first, c.second)))]
                origin = base.left if c.a1 in (LEFT, RIGHT, LEADING, TRAILING, CENTER_X) else base.top
                rhs = (other - origin) * c.multiplier + c.constant + origin
        cons_expr = (lhs == rhs) if c.relation == 0 else (lhs >= rhs) if c.relation == 1 else (lhs <= rhs)
        try:
            solver.addConstraint(cons_expr | _strength(kiwi, c.priority))
        except (kiwi.UnsatisfiableConstraint, kiwi.DuplicateConstraint):
            broken += 1
    if broken and not R.data_cells.get("layout_warned"):
        R.data_cells["layout_warned"] = True
        sys.stderr.write(f"[layout] Unable to simultaneously satisfy constraints: broke {broken}\n")
    solver.updateVariables()
    nw, nh = rv.width.value(), rv.height.value()
    if passes:                                           # labels that wrap: their height follows their width
        needed = _wrapped_heights(R, views, var, heights or {})
        if needed != (heights or {}):
            return _solve(R, w, again, fit, near, needed, passes - 1, hold)
        if any([split_strained(R, v.obj, var) for v in splits if v is not root or not near]):
            return _solve(R, w, again, fit, near, heights, passes - 1, hold)
    if fit:
        return nw, nh
    for i, gv in free.items():
        owner = guides[i]["owner"]
        x, y, wd, ht = gv.left.value() - var[owner].left.value(), gv.top.value() - var[owner].top.value(), gv.width.value(), gv.height.value()
        y = y if view(R, owner).flipped else var[owner].height.value() - y - ht
        guides[i]["frame"] = tuple(round(n, 3) + 0.0 for n in (x, y, wd, ht))
    if abs(nw - W) > 0.5 or abs(nh - H) > 0.5:
        _resize_window_to_content(R, w, round(nw, 3), round(nh, 3))
    # back to frames relative to each superview (bottom-left origin unless the superview is flipped)
    changed = []
    for v in views:
        if v is root:
            continue
        vv, pv = var[v.obj], var[v.superview]
        parent = view(R, v.superview)
        lx = vv.left.value() - pv.left.value()
        ty = vv.top.value() - pv.top.value()
        wd, ht = vv.width.value(), vv.height.value()
        y = ty if parent.flipped else pv.height.value() - (ty + ht)
        # (what is off by a rounding only stays: the program may have set it so, and would again)
        new = tuple(was if abs(n - was) < 0.002 else round(n, 3) for n, was in zip((lx, y, wd, ht), v.frame))
        if new != v.frame:
            changed.append((v, v.frame))
        v.frame = new
    R.data_cells["layout_dirty"] = False
    before = {v.obj: v.frame for v in views} if changed and not again else {}
    _tell_resized_views(R, changed)
    if any([split_settled(R, v.obj) for v in splits]) and not again:
        return _solve(R, w, again=True)
    if any(v.frame != before[v.obj] for v in views if v.obj in before):     # scroll views and tables moved things
        _solve(R, w, again=True)
    return True


def _common_ancestor(R: Runtime, a: int, b: int) -> int:
    from .appkit import view

    above = [a]
    while view(R, above[-1]).superview:
        above.append(view(R, above[-1]).superview)
    while b not in above and view(R, b).superview:
        b = view(R, b).superview
    return b if b in above else above[-1]


def _tell_resized_views(R: Runtime, changed) -> None:
    """Views the engine moved or resized hear about it as in AppKit: their own -setFrameSize: /
    -setFrame: overrides run, then -layout, and NSViewFrameDidChangeNotification goes out."""
    if not changed or R.data_cells.get("in_layout_notify"):
        return
    from .foundation import post_notification

    R.data_cells["in_layout_notify"] = True
    try:
        for v, old in changed:
            c = R.class_of(v.obj)
            frame = v.frame
            for sel in ("setFrame:", "setFrameSize:"):
                found = R.lookup(c, sel)
                if found and found[0] == "guest":
                    dirty = R.data_cells.get("layout_dirty")
                    if sel == "setFrame:":
                        v.frame = old                     # (it may compare the new frame with the one it has)
                        R.send(v.obj, sel, fargs=frame)
                    elif old[2:] != frame[2:]:
                        v.frame = frame[:2] + old[2:]
                        R.send(v.obj, sel, fargs=frame[2:])
                    if v.frame == frame:
                        R.data_cells["layout_dirty"] = dirty
                    break
            from .appkit_extras import frame_changed, resize_subviews
            if old[2:] != frame[2:]:
                resize_subviews(R, v.obj, old[2:])        # frame-based subviews follow their masks
            if old != frame:
                frame_changed(R, v, old)
            v.needs_layout = True
            if old[2:] != frame[2:] and \
                    R.state.get(("props", v.obj), {}).get("postsFrameChangedNotifications", (1, 0.0))[0]:
                post_notification(R, "NSViewFrameDidChangeNotification", v.obj)
    finally:
        R.data_cells["in_layout_notify"] = False


def _positioned_by_constraints(v, cons) -> bool:
    """Does any constraint place v relative to something other than its own subviews?"""
    for c in cons:
        if c.first == v.obj and c.second not in v.subviews:
            return True
        if c.second == v.obj and c.first not in v.subviews:
            return True
    return False


# ======================================================================= visual format language

_VFL_GAP = re.compile(r"-(?:\(([^)]*)\)|([<>=]*[\w.@]+))-")     # -8-, ->=8-, -(>=8,<=20@500)-, -(-1)-
_VFL_VIEW = re.compile(r"\[(\w+)(?:\(([^)]*)\))?\]")


def _vfl_number(tok: str, metrics: Dict[str, float]) -> Tuple[int, float, float]:
    """'>=20@750' -> (relation, constant, priority)."""
    tok = tok.strip()
    rel = 0
    if tok.startswith(">="):
        rel, tok = 1, tok[2:]
    elif tok.startswith("<="):
        rel, tok = -1, tok[2:]
    elif tok.startswith("=="):
        tok = tok[2:]
    pri = REQUIRED
    if "@" in tok:
        tok, p = tok.split("@", 1)
        pri = float(metrics.get(p, p))
    val = metrics.get(tok)
    return rel, float(val if val is not None else (tok or 0)), pri


def parse_visual_format(fmt: str, views: Dict[str, int], metrics: Dict[str, float], R=None) -> List[Constraint]:
    """A practical subset of Apple's visual format language: H:/V:, |, -, -N-, [view(size)]."""
    vertical = fmt.startswith("V:")
    body = fmt[2:] if fmt[:2] in ("H:", "V:") else fmt
    lead, trail = (TOP, BOTTOM) if vertical else (LEADING, TRAILING)
    size_attr = HEIGHT if vertical else WIDTH
    out: List[Constraint] = []
    pos, prev, pending_gap = 0, None, None   # prev: view object, or "|" for the superview edge
    superview = None
    while pos < len(body):
        ch = body[pos]
        if ch == "|":
            if prev is not None and prev != "|":
                for gap in pending_gap or [(0, 0.0, REQUIRED)]:
                    out.append(Constraint(superview or 0, trail, gap[0], prev, trail, 1.0, gap[1], gap[2]))
                    out[-1]._superview_edge = True
            prev, pending_gap = "|", None
            pos += 1
        elif ch == "-":
            m = _VFL_GAP.match(body, pos)
            if m:
                pending_gap = [_vfl_number(part, metrics) for part in (m.group(1) or m.group(2)).split(",")]
                pos = m.end()
            else:
                edge = prev == "|" or body[pos + 1:pos + 2] == "|"
                pending_gap = [(0, 20.0 if edge else 8.0, REQUIRED)]
                pos += 1
        elif ch == "[":
            m = _VFL_VIEW.match(body, pos)
            if not m:
                break
            v = views.get(m.group(1), 0)
            if R is not None and superview is None and v:
                from .appkit import view

                superview = view(R, v).superview
            if m.group(2):
                for part in m.group(2).split(","):
                    name, at, priority = part.strip().lstrip("<>=").partition("@")
                    if name.strip() in views and name.strip() not in metrics:       # as wide as another view
                        rel, _zero, pri = _vfl_number(re.match(r"\s*[<>=]*", part).group() + "0" + at + priority, metrics)
                        out.append(Constraint(v, size_attr, rel, views[name.strip()], size_attr, 1.0, 0.0, pri))
                    else:
                        rel, const, pri = _vfl_number(part, metrics)
                        out.append(Constraint(v, size_attr, rel, 0, 0, 1.0, const, pri))
            for gap in pending_gap or [(0, 0.0, REQUIRED)]:
                if prev == "|":
                    out.append(Constraint(v, lead, gap[0], superview or 0, lead, 1.0, gap[1], gap[2]))
                elif prev is not None:
                    out.append(Constraint(v, lead, gap[0], prev, trail, 1.0, gap[1], gap[2]))
            prev, pending_gap = v, None
            pos = m.end()
        else:
            pos += 1
    for c in out:   # a leading superview edge recorded before the superview was known
        if c.second == 0 and c.a2 in (LEADING, TOP) and superview:
            c.second = superview
        if c.first == 0 and c.a1 in (TRAILING, BOTTOM) and superview:
            c.first = superview
    return out



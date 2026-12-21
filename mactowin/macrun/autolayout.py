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
from typing import Dict, List, Tuple

from .foundation import new_array, py_str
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
    import unicorn.arm64_const as A

    raw = R.m.uc.reg_read(A.UC_ARM64_REG_S0) & 0xFFFFFFFF
    return struct.unpack("<f", struct.pack("<I", raw))[0]


def _c(R: Runtime, obj: int) -> Constraint:
    c = R.state.get(obj)
    if not isinstance(c, Constraint):
        c = R.state[obj] = Constraint(0, 0, 0, 0, 0, 1.0, 0.0)
    return c


def _all(R: Runtime) -> Dict[int, None]:
    return R.data_cells.setdefault("constraints", {})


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


@method("NSLayoutConstraint", "secondItem")
def _second_item(R, obj, sel):
    R.ret(_c(R, obj).second)


@method("NSLayoutConstraint", "setIdentifier:")
def _set_identifier(R, obj, sel):
    _c(R, obj).identifier = py_str(R, R.x(2))


def constraint_from_coder(R: Runtime, obj: int, st) -> None:
    """A constraint archived by Interface Builder (NSLayoutConstraint in a nib)."""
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
    c = Constraint(first, int(num("NSFirstAttributeV2", "NSFirstAttribute")), int(num("NSRelation")),
                   second, int(num("NSSecondAttributeV2", "NSSecondAttribute")),
                   num("NSMultiplier", default=1.0) or 1.0, num("NSConstantV2", "NSConstant"),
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
    elif w.content:
        update_constraints(R, view(R, w.content))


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
    from .appkit import view

    w, h = intrinsic_size(R, view(R, obj))
    R.ret_d(max(w, 0.0), max(h, 0.0))


@method("NSView", "intrinsicContentSize")
def _intrinsic(R, obj, sel):
    from .appkit import view

    w, h = intrinsic_size(R, view(R, obj), ask_program=False)
    R.ret_d(w, h)


@method("NSView", "safeAreaLayoutGuide", "layoutMarginsGuide")
def _guide(R, obj, sel):
    key = ("guide", obj, sel)
    g = R.data_cells.get(key)
    if g is None:
        g = R.alloc(R.host("NSLayoutGuide"))
        R.state[g] = {"owner": obj, "inset": 20.0 if sel == "layoutMarginsGuide" else 0.0}
        R.data_cells[key] = g
    R.ret(g)


NO_INTRINSIC = -1.0


def intrinsic_size(R: Runtime, v, ask_program: bool = True) -> Tuple[float, float]:
    """A control's natural size (text and font), or the program's -intrinsicContentSize."""
    if ask_program:
        found = R.lookup(R.class_of(v.obj), "intrinsicContentSize")
        if found and found[0] == "guest":
            R.send(v.obj, "intrinsicContentSize", float_result=True)
            return R.d(0), R.d(1)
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
        return max(text_w + 28, 60.0), max(32.0 if size >= 13 else 28.0, text_h + 14)
    if v.kind in ("checkbox", "radio"):
        return text_w + 22, max(18.0, text_h)
    if v.kind == "label":
        return text_w + 4, text_h + 2
    if v.kind == "field":
        return max(text_w + 8, 96.0), text_h + 8
    if v.kind == "popup":
        return text_w + 36, 25.0
    if v.kind == "slider":
        return NO_INTRINSIC, 21.0
    return NO_INTRINSIC, NO_INTRINSIC


# ======================================================================= the solver

class _Vars:
    def __init__(self, kiwi, name: str):
        self.left = kiwi.Variable(name + ".l")
        self.top = kiwi.Variable(name + ".t")
        self.width = kiwi.Variable(name + ".w")
        self.height = kiwi.Variable(name + ".h")


WINDOW_STAY_PUT = 500.0


def _resize_window_to_content(R: Runtime, w, width: float, height: float) -> None:
    """Content constraints decided the window's content size: the window takes it (keeping its top edge)."""
    from .appkit import view

    x, y, ow, oh = w.frame
    w.frame = (x, y + oh - height, width, height)
    root = view(R, w.content)
    rx, ry, _rw, _rh = root.frame
    root.frame = (rx, ry, width, height)


def _strength(kiwi, priority: float):
    if priority >= REQUIRED:
        return "required"
    return kiwi.strength.create(0.0, max(1.0, min(999.0, priority)), 0.0)


def layout_window(R: Runtime, w) -> bool:
    """A layout pass of a window: constraints, frames, -layout. False if there was nothing to do."""
    from .appkit import view

    if not w.content:
        return False
    busy = R.data_cells.setdefault("in_layout", set())
    if w.obj in busy:                                    # asked for by a -layout or -updateConstraints
        return _solve(R, w)
    busy.add(w.obj)
    done = False
    try:
        for _ in range(3):                               # -layout may change constraints
            root = view(R, w.content)
            update_constraints(R, root)
            R.data_cells["layout_dirty"] = False
            done |= _solve(R, w)
            R.data_cells["layout_dirty"] = False
            _layout_pass(R, root)
            if not R.data_cells["layout_dirty"]:
                break
    finally:
        busy.discard(w.obj)
    return done


def _solve(R: Runtime, w, again: bool = False) -> bool:
    """Solve the window's constraints and update view frames. False if there was nothing to do."""
    from .appkit import ViewState, view, window_rect

    root = view(R, w.content)
    views: List[ViewState] = []

    def walk(v):
        views.append(v)
        for s in v.subviews:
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
        resolved = []
        for i in items:
            g = R.state.get(i)
            if isinstance(g, dict) and "owner" in g:
                guides[i] = g
                resolved.append(g["owner"])
            else:
                resolved.append(i)
        if resolved and all(i in members for i in resolved):
            cons.append(c)
    stacks = [v for v in views if getattr(v, "stack", None) is not None]
    if not cons and not stacks:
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
    stay = _strength(kiwi, WINDOW_STAY_PUT)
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
        x, y, fw, fh = abs_frame[v.obj]
        solver.addConstraint((vv.width >= 0) | "required")
        solver.addConstraint((vv.height >= 0) | "required")
        # a view whose autoresizing mask becomes constraints (translatesAutoresizingMaskIntoConstraints,
        # the default for views made in code) keeps its frame even when constraints mention it, e.g. those
        # placing its own subviews; views a nib laid out with constraints archive translates = NO
        if getattr(v, "translates", True) and not _in_stack(R, v) and \
                (v.obj not in constrained or not _positioned_by_constraints(v, cons)):
            # a frame-based view: where its frame says (relative to its superview)
            parent = var[v.superview]
            px, py, _pw, _ph = abs_frame[v.superview]
            for e in (vv.left == parent.left + (x - px), vv.top == parent.top + (y - py), vv.width == fw,
                      vv.height == fh):
                solver.addConstraint(e | "strong")
            continue
        iw, ih = intrinsic_size(R, v)
        for dim, size, axis in ((vv.width, iw, "h"), (vv.height, ih, "v")):
            if size >= 0:
                hug = getattr(v, f"hug_{axis}", None)
                if hug is None:   # AppKit's defaults (nibs only archive changed ones)
                    hug = 750.0 if axis == "v" and v.kind != "view" else 251.0 if v.kind == "label" else 250.0
                resist = getattr(v, f"resist_{axis}", 750.0)
                solver.addConstraint((dim <= size) | _strength(kiwi, hug))
                solver.addConstraint((dim >= size) | _strength(kiwi, resist))
        # stay near the current frame when underdetermined
        for e in (vv.left == x, vv.top == y, vv.width == fw, vv.height == fh):
            solver.addConstraint(e | "weak")
    for v in stacks:
        _stack_constraints(R, kiwi, solver, var, v)

    def expr(item, attr):
        g = guides.get(item)
        inset = g["inset"] if g else 0.0
        vv = var[g["owner"] if g else item]
        if attr in (LEFT, LEADING):
            return vv.left + inset
        if attr in (RIGHT, TRAILING):
            return vv.left + vv.width - inset
        if attr == TOP:
            return vv.top + inset
        if attr == BOTTOM:
            return vv.top + vv.height - inset
        if attr == WIDTH:
            return vv.width - 2 * inset
        if attr == HEIGHT:
            return vv.height - 2 * inset
        if attr == CENTER_X:
            return vv.left + vv.width / 2
        if attr == CENTER_Y:
            return vv.top + vv.height / 2
        if attr == FIRST_BASELINE:
            return vv.top + vv.height * 0.8
        if attr == LAST_BASELINE:
            return vv.top + vv.height * 0.8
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
        new = (round(lx, 3), round(y, 3), round(wd, 3), round(ht, 3))
        if new != v.frame:
            changed.append((v, v.frame))
        v.frame = new
    R.data_cells["layout_dirty"] = False
    before = {v.obj: v.frame for v in views} if changed and not again else {}
    _tell_resized_views(R, changed)
    if any(v.frame != before[v.obj] for v in views if v.obj in before):     # scroll views and tables moved things
        _solve(R, w, again=True)
    return True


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
                    if sel == "setFrame:":
                        R.send(v.obj, sel, fargs=frame)
                    else:
                        R.send(v.obj, sel, fargs=frame[2:])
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


def _in_stack(R: Runtime, v) -> bool:
    from .appkit import view

    return bool(v.superview) and getattr(view(R, v.superview), "stack", None) is not None


# ======================================================================= NSStackView

class StackState:
    def __init__(self):
        self.vertical = False
        self.spacing = 8.0
        self.alignment = None
        self.insets = (0.0, 0.0, 0.0, 0.0)   # top, left, bottom, right
        self.distribution = -1


def _stack(R: Runtime, obj: int) -> StackState:
    from .appkit import view

    v = view(R, obj)
    if getattr(v, "stack", None) is None:
        v.stack = StackState()
        v.translates = getattr(v, "translates", True)
    return v.stack


@classmethod_("NSStackView", "stackViewWithViews:")
def _stack_with_views(R, cls, sel):
    obj = R.send(R.send(cls, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 0.0, 0.0))
    _stack(R, obj)
    for v in list(R.state.get(R.x(2), [])):
        R.send(obj, "addArrangedSubview:", v)
    R.ret(obj)


@method("NSStackView", "initWithFrame:")
def _stack_init(R, obj, sel):
    from .appkit import view

    v = view(R, obj)
    v.frame = tuple(R.d(i) for i in range(4))
    _stack(R, obj)
    R.ret(obj)


@method("NSStackView", "addArrangedSubview:", "addView:inGravity:")
def _stack_add(R, obj, sel):
    from .appkit import view

    _stack(R, obj)
    R.send(obj, "addSubview:", R.x(2))
    view(R, R.x(2)).translates = False
    request_layout(R)


@method("NSStackView", "insertArrangedSubview:atIndex:", "insertView:atIndex:inGravity:")
def _stack_insert(R, obj, sel):
    from .appkit import view

    _stack(R, obj)
    child = R.x(2)
    R.send(obj, "addSubview:", child)
    subs = view(R, obj).subviews
    subs.remove(child)
    subs.insert(max(0, min(R.x(3), len(subs))), child)
    view(R, child).translates = False
    request_layout(R)


@method("NSStackView", "removeArrangedSubview:", "removeView:")
def _stack_remove(R, obj, sel):
    # arranged subviews are the stack's subviews here, so the view leaves the stack entirely
    R.send(R.x(2), "removeFromSuperview")
    request_layout(R)


@method("NSStackView", "arrangedSubviews", "views")
def _stack_arranged(R, obj, sel):
    from .appkit import view

    R.ret(new_array(R, list(view(R, obj).subviews)))


@method("NSStackView", "setOrientation:")
def _stack_orientation(R, obj, sel):
    _stack(R, obj).vertical = R.x(2) == 1
    request_layout(R)


@method("NSStackView", "setSpacing:")
def _stack_spacing(R, obj, sel):
    _stack(R, obj).spacing = R.d(0)
    request_layout(R)


@method("NSStackView", "setAlignment:")
def _stack_alignment(R, obj, sel):
    _stack(R, obj).alignment = R.x(2)
    request_layout(R)


@method("NSStackView", "setDistribution:")
def _stack_distribution(R, obj, sel):
    _stack(R, obj).distribution = struct.unpack("<q", struct.pack("<Q", R.x(2)))[0]


@method("NSStackView", "setEdgeInsets:")
def _stack_insets(R, obj, sel):
    _stack(R, obj).insets = (R.d(0), R.d(1), R.d(2), R.d(3))
    request_layout(R)


@method("NSStackView", "setHuggingPriority:forOrientation:", "setClippingResistancePriority:forOrientation:",
        "setDetachesHiddenViews:")
def _stack_noop(R, obj, sel):
    pass


def _stack_constraints(R: Runtime, kiwi, solver, var, sv) -> None:
    from .appkit import view

    st: StackState = sv.stack
    me = var[sv.obj]
    items = [view(R, s) for s in sv.subviews if not view(R, s).hidden]
    top, left, bottom, right = st.insets
    prev = None
    for v in items:
        vv = var[v.obj]
        if st.vertical:
            start = (me.top + top) if prev is None else (var[prev.obj].top + var[prev.obj].height + st.spacing)
            solver.addConstraint((vv.top == start) | "required")
            # cross axis: leading (default for vertical stacks is centerX; Apple's default: centerX)
            if st.alignment in (None, 9):
                solver.addConstraint((vv.left + vv.width / 2 == me.left + me.width / 2) | "required")
            elif st.alignment in (1, 5):
                solver.addConstraint((vv.left == me.left + left) | "required")
            else:
                solver.addConstraint((vv.left + vv.width == me.left + me.width - right) | "required")
            solver.addConstraint((vv.left >= me.left + left) | "strong")
            solver.addConstraint((vv.left + vv.width <= me.left + me.width - right) | "strong")
        else:
            start = (me.left + left) if prev is None else (var[prev.obj].left + var[prev.obj].width + st.spacing)
            solver.addConstraint((vv.left == start) | "required")
            if st.alignment in (None, 10):
                solver.addConstraint((vv.top + vv.height / 2 == me.top + me.height / 2) | "required")
            elif st.alignment == 3:
                solver.addConstraint((vv.top == me.top + top) | "required")
            else:
                solver.addConstraint((vv.top + vv.height == me.top + me.height - bottom) | "required")
            solver.addConstraint((vv.top >= me.top + top) | "strong")
            solver.addConstraint((vv.top + vv.height <= me.top + me.height - bottom) | "strong")
        prev = v
    if prev is not None:
        last = var[prev.obj]
        if st.vertical:
            solver.addConstraint((me.top + me.height >= last.top + last.height + bottom) | "strong")
        else:
            solver.addConstraint((me.left + me.width >= last.left + last.width + right) | "strong")


# ======================================================================= visual format language

_VFL_GAP = re.compile(r"-(?:\(([^)]*)\)|([\w.@]+))-")          # -8-, -(>=8,<=20@500)-, -(-1)-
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


@method("NSStackView", "initWithCoder:")
def _stack_init_coder(R, obj, sel):
    """A stack view from a nib: Interface Builder archives its orientation, alignment, spacing, insets
    and distribution; its subviews (decoded by NSView) are its arranged views, in order."""
    from .nib import _arch

    st_arch = _arch(R, R.x(2))
    R.ret(R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSView")) or obj)
    a = st_arch.arch
    st = _stack(R, obj)
    st.vertical = a.get("NSStackViewOrientation", 0) == 1
    if isinstance(a.get("NSStackViewSpacing"), (int, float)):
        st.spacing = float(a.get("NSStackViewSpacing"))
    if isinstance(a.get("NSStackViewAlignment"), int):
        st.alignment = a.get("NSStackViewAlignment")
    if isinstance(a.get("NSStackViewdistribution"), int):
        st.distribution = a.get("NSStackViewdistribution")
    st.insets = tuple(float(a.get(f"NSStackViewEdgeInsets.{k}", 0.0) or 0.0) for k in ("top", "left", "bottom", "right"))
    from .appkit import view
    for s in view(R, obj).subviews:
        view(R, s).translates = False
    request_layout(R)

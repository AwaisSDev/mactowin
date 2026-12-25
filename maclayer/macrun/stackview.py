"""NSStackView: views in a row or a column, laid out with constraints.

A stack lays out its arranged views only (it can have others). The distribution says how they fill
the stack: gravity areas (what a stack made in code has: a group at each end and one in the middle,
each view its own size), fill, equal sizes, equal spacing, equal centering. A hidden arranged view is
detached: it takes no room and its constraints do not count.
"""

from __future__ import annotations

import struct
from typing import Dict, List, Optional

from .autolayout import _strength, request_layout
from .foundation import new_array
from .nibarchive import ObjectRef
from .objc import Runtime, classmethod_, method

GRAVITY_AREAS, FILL, FILL_EQUALLY, FILL_PROPORTIONALLY, EQUAL_SPACING, EQUAL_CENTERING = -1, 0, 1, 2, 3, 4
LEADING, CENTER, TRAILING = 1, 2, 3                       # gravities (top and bottom are 1 and 3 too)
USE_DEFAULT = 3.4028234663852886e38                       # NSStackViewSpacingUseDefault: FLT_MAX


class StackState:
    def __init__(self):
        self.vertical = False
        self.spacing = 8.0
        self.alignment: Optional[int] = None              # None: centered
        self.insets = (0.0, 0.0, 0.0, 0.0)                # top, left, bottom, right
        self.distribution = GRAVITY_AREAS
        self.arranged: List[int] = []
        self.gravity: Dict[int, int] = {}
        self.after: Dict[int, float] = {}                 # custom spacing after a view
        self.visibility: Dict[int, float] = {}            # 0: not visible
        self.hugging = {"h": 250.0, "v": 250.0}
        self.clipping = {"h": 1000.0, "v": 1000.0}
        self.detaches = True


def stack(R: Runtime, obj: int) -> StackState:
    from .appkit import view

    v = view(R, obj)
    if v.stack is None:
        v.stack = StackState()
        v.translates = getattr(v, "translates", True)
    return v.stack


def arranged(R: Runtime, obj: int) -> List[int]:
    """The arranged views, in order (one that left the stack's subviews is not arranged any more)."""
    from .appkit import view

    st = stack(R, obj)
    st.arranged = [s for s in st.arranged if view(R, s).superview == obj]
    order = {LEADING: 0, CENTER: 1, TRAILING: 2}
    if st.distribution == GRAVITY_AREAS and st.gravity:
        return sorted(st.arranged, key=lambda s: order.get(st.gravity.get(s, LEADING), 0))
    return st.arranged


def detached(R: Runtime, sv) -> List[int]:
    """The arranged views that take no part in the layout."""
    from .appkit import view

    st = sv.stack
    return [s for s in arranged(R, sv.obj) if st.visibility.get(s, 1000.0) <= 0 or st.detaches and view(R, s).hidden]


def in_stack(R: Runtime, v) -> bool:
    from .appkit import view

    return bool(v.superview) and view(R, v.superview).stack is not None and v.obj in arranged(R, v.superview)


# ======================================================================= constraints

def stack_constraints(R: Runtime, kiwi, solver, var, sv) -> None:
    from .appkit import view

    st: StackState = sv.stack
    me = var[sv.obj]
    gone = detached(R, sv)
    items = [view(R, s) for s in arranged(R, sv.obj) if s not in gone]
    if not items:
        return
    top, left, bottom, right = st.insets

    def add(constraint, strength) -> None:
        if isinstance(strength, float):
            strength = _strength(kiwi, min(strength, 999.0))
        try:
            solver.addConstraint(constraint | strength)
        except (kiwi.UnsatisfiableConstraint, kiwi.DuplicateConstraint):
            pass

    axis, cross = ("v", "h") if st.vertical else ("h", "v")
    if st.vertical:
        def start(v): return v.top
        def size(v): return v.height
        def side(v): return v.left
        def breadth(v): return v.width
        lead, trail, near, far = top, bottom, left, right
    else:
        def start(v): return v.left
        def size(v): return v.width
        def side(v): return v.top
        def breadth(v): return v.height
        lead, trail, near, far = left, right, top, bottom
    first, last = start(me) + lead, start(me) + size(me) - trail

    def gap(v) -> float:
        custom = st.after.get(v.obj)
        return st.spacing if custom is None or custom > 1e30 else custom

    vars_ = [var[v.obj] for v in items]
    # ---- across: every view aligned, the stack no thinner than any, and as thin as its hugging says
    for v, vv in zip(items, vars_):
        if st.alignment in (None, 9, 10, 0):
            add(side(vv) + breadth(vv) / 2 == side(me) + near / 2 - far / 2 + breadth(me) / 2, "required")
        elif st.alignment in (7, 8):                      # as wide (high) as the stack
            add(side(vv) == side(me) + near, "required")
            add(breadth(vv) == breadth(me) - near - far, 999.0)
        elif st.alignment in (2, 4, 6):
            add(side(vv) + breadth(vv) == side(me) + breadth(me) - far, "required")
        elif st.alignment in (11, 12) and not st.vertical:                # baselines
            line = "last" if st.alignment == 11 else "first"
            if vv is vars_[0]:
                add(side(vv) >= side(me) + near, 999.0)
            else:
                add(getattr(vv, line) == getattr(vars_[0], line), "required")
        else:
            add(side(vv) == side(me) + near, "required")
        add(side(vv) >= side(me) + near, st.clipping[cross])
        add(side(vv) + breadth(vv) <= side(me) + breadth(me) - far, st.clipping[cross])
        add(side(vv) + breadth(vv) == side(me) + breadth(me) - far, st.hugging[cross])
        if st.alignment in (None, 9, 10, 0):
            add(side(vv) == side(me) + near, st.hugging[cross])

    # ---- along
    if st.distribution == GRAVITY_AREAS:
        groups = [[i for i, v in enumerate(items) if st.gravity.get(v.obj, LEADING) == g]
                  for g in (LEADING, CENTER, TRAILING)]
        for group in groups:
            for a, b in zip(group, group[1:]):
                add(start(vars_[b]) == start(vars_[a]) + size(vars_[a]) + gap(items[a]), "required")
        head, middle, tail = groups
        if head:
            add(start(vars_[head[0]]) == first, "required")
        if tail:
            add(start(vars_[tail[-1]]) + size(vars_[tail[-1]]) == last, "required")
        if middle:
            a, b = vars_[middle[0]], vars_[middle[-1]]
            add((start(a) + start(b) + size(b)) / 2 == (first + last) / 2, 740.0)
        filled = [g for g in groups if g]
        for one, other in zip(filled, filled[1:]):
            a, b = one[-1], other[0]
            add(start(vars_[b]) >= start(vars_[a]) + size(vars_[a]) + gap(items[a]), st.clipping[axis])
            add(start(vars_[b]) == start(vars_[a]) + size(vars_[a]) + gap(items[a]), st.hugging[axis])
        if not head:
            add(start(vars_[filled[0][0]]) >= first, st.clipping[axis])
        end = vars_[filled[-1][-1]]
        add(start(end) + size(end) <= last, st.clipping[axis])
        add(start(end) + size(end) == last, st.hugging[axis])
        return
    add(start(vars_[0]) == first, "required")
    add(start(vars_[-1]) + size(vars_[-1]) == last, 999.0)
    if st.distribution in (EQUAL_SPACING, EQUAL_CENTERING) and len(items) > 1:
        same = kiwi.Variable("gap")
        for a, b, v in zip(vars_, vars_[1:], items):
            add(start(b) >= start(a) + size(a) + gap(v), 999.0)
            if st.distribution == EQUAL_SPACING:
                add(start(b) - start(a) - size(a) == same, 998.0)
            else:
                add(start(b) + size(b) / 2 - start(a) - size(a) / 2 == same, 998.0)
        return
    for a, b, v in zip(vars_, vars_[1:], items):
        add(start(b) == start(a) + size(a) + gap(v), "required")
    if st.distribution == FILL_EQUALLY:
        for vv in vars_[1:]:
            add(size(vv) == size(vars_[0]), "required")
    elif st.distribution == FILL_PROPORTIONALLY:
        from .autolayout import intrinsic_size

        natural = [intrinsic_size(R, v)[1 if st.vertical else 0] for v in items]
        if natural[0] > 0:
            for vv, n in zip(vars_[1:], natural[1:]):
                if n > 0:
                    add(size(vv) * natural[0] == size(vars_[0]) * n, 998.0)


# ======================================================================= the class

def _arrange(R: Runtime, obj: int, child: int, index: Optional[int] = None, gravity: int = 0) -> None:
    from .appkit import view

    st = stack(R, obj)
    if view(R, child).superview != obj:
        R.send(obj, "addSubview:", child)
    now = arranged(R, obj)
    if child in now:
        now.remove(child)
    now.insert(len(now) if index is None else max(0, min(index, len(now))), child)
    st.arranged = now
    if gravity:
        st.gravity[child] = gravity
    view(R, child).translates = False
    request_layout(R)


@classmethod_("NSStackView", "stackViewWithViews:")
def _with_views(R, cls, sel):
    views = list(R.state.get(R.x(2), []))
    obj = R.send(R.send(cls, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 0.0, 0.0))
    stack(R, obj)
    for v in views:
        R.send(obj, "addArrangedSubview:", v)
    R.ret(obj)


@method("NSStackView", "initWithFrame:")
def _init(R, obj, sel):
    R.ret(R.send(obj, "initWithFrame:", cls=R.host("NSView"), fargs=tuple(R.d(i) for i in range(4))) or obj)
    stack(R, obj)


@method("NSStackView", "initWithCoder:")
def _init_coder(R, obj, sel):
    """Interface Builder archives the orientation, alignment, spacing, insets and distribution, and the
    arranged views in a container for each gravity area."""
    from .nib import _arch

    st_arch = _arch(R, R.x(2))
    a, load = st_arch.arch, st_arch.loader
    R.ret(R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSView")) or obj)
    st = stack(R, obj)
    st.vertical = a.get("NSStackViewOrientation", 0) == 1
    if isinstance(a.get("NSStackViewSpacing"), (int, float)):
        st.spacing = float(a.get("NSStackViewSpacing"))
    if isinstance(a.get("NSStackViewAlignment"), int):
        st.alignment = a.get("NSStackViewAlignment")
    if isinstance(a.get("NSStackViewdistribution"), int):
        st.distribution = a.get("NSStackViewdistribution")
    st.detaches = bool(a.get("NSStackViewDetachesHiddenViews", True))
    for key, table in (("Hugging", st.hugging), ("ClippingResistance", st.clipping)):
        for name, ax in (("Horizontal", "h"), ("Vertical", "v")):
            if isinstance(a.get(f"NSStackView{name}{key}"), (int, float)):
                table[ax] = float(a.get(f"NSStackView{name}{key}"))
    st.insets = tuple(float(a.get(f"NSStackViewEdgeInsets.{k}", 0.0) or 0.0) for k in ("top", "left", "bottom", "right"))
    from .appkit import view

    for name, gravity in (("Beginning", LEADING), ("Middle", CENTER), ("End", TRAILING)):
        ref = a.get(f"NSStackView{name}Container")
        held = load.a.obj(ref) if isinstance(ref, ObjectRef) else None
        for child in load.items(held.get("NSStackViewContainerNonDroppedViews")) if held is not None else ():
            if child:
                _arrange(R, obj, child, gravity=gravity)
    if not st.arranged:
        for s in list(view(R, obj).subviews):
            _arrange(R, obj, s)
    request_layout(R)


@method("NSStackView", "addArrangedSubview:", "addView:inGravity:")
def _add(R, obj, sel):
    _arrange(R, obj, R.x(2), gravity=R.x(3) if sel != "addArrangedSubview:" else 0)


@method("NSStackView", "insertArrangedSubview:atIndex:")
def _insert(R, obj, sel):
    _arrange(R, obj, R.x(2), R.x(3))


@method("NSStackView", "insertView:atIndex:inGravity:")
def _insert_gravity(R, obj, sel):
    child, index, gravity = R.x(2), R.x(3), R.x(4)
    st, now = stack(R, obj), arranged(R, obj)
    same = [i for i, s in enumerate(now) if st.gravity.get(s, LEADING) == gravity]
    _arrange(R, obj, child, same[index] if index < len(same) else (same[-1] + 1 if same else None), gravity)


@method("NSStackView", "removeArrangedSubview:")
def _remove(R, obj, sel):
    st = stack(R, obj)                                    # it stays a subview
    st.arranged = [s for s in arranged(R, obj) if s != R.x(2)]
    request_layout(R)


@method("NSStackView", "removeView:")
def _remove_view(R, obj, sel):
    R.send(R.x(2), "removeFromSuperview")
    request_layout(R)


@method("NSStackView", "arrangedSubviews", "views")
def _arranged_subviews(R, obj, sel):
    R.ret(new_array(R, list(arranged(R, obj))))


@method("NSStackView", "detachedViews")
def _detached_views(R, obj, sel):
    from .appkit import view

    stack(R, obj)
    R.ret(new_array(R, detached(R, view(R, obj))))


@method("NSStackView", "viewsInGravity:")
def _views_in(R, obj, sel):
    st, g = stack(R, obj), R.x(2)
    R.ret(new_array(R, [s for s in arranged(R, obj) if st.gravity.get(s, LEADING) == g]))


@method("NSStackView", "setViews:inGravity:")
def _set_views_in(R, obj, sel):
    new, gravity, st = list(R.state.get(R.x(2), [])), R.x(3), stack(R, obj)
    for s in arranged(R, obj)[:]:
        if st.gravity.get(s, LEADING) == gravity and s not in new:
            R.send(s, "removeFromSuperview")
    for s in new:
        _arrange(R, obj, s, gravity=gravity)


@method("NSStackView", "orientation")
def _orientation(R, obj, sel):
    R.ret(int(stack(R, obj).vertical))


@method("NSStackView", "setOrientation:")
def _set_orientation(R, obj, sel):
    stack(R, obj).vertical = R.x(2) == 1
    request_layout(R)


@method("NSStackView", "spacing")
def _spacing(R, obj, sel):
    R.ret_d(stack(R, obj).spacing)


@method("NSStackView", "setSpacing:")
def _set_spacing(R, obj, sel):
    stack(R, obj).spacing = R.d(0)
    request_layout(R)


@method("NSStackView", "setCustomSpacing:afterView:")
def _set_custom_spacing(R, obj, sel):
    stack(R, obj).after[R.x(2)] = R.d(0)
    request_layout(R)


@method("NSStackView", "customSpacingAfterView:")
def _custom_spacing(R, obj, sel):
    R.ret_d(stack(R, obj).after.get(R.x(2), USE_DEFAULT))


@method("NSStackView", "alignment")
def _alignment(R, obj, sel):
    st = stack(R, obj)
    R.ret(st.alignment if st.alignment is not None else 9 if st.vertical else 10)


@method("NSStackView", "setAlignment:")
def _set_alignment(R, obj, sel):
    stack(R, obj).alignment = R.x(2)
    request_layout(R)


@method("NSStackView", "distribution")
def _distribution(R, obj, sel):
    R.ret(stack(R, obj).distribution & 0xFFFFFFFFFFFFFFFF)


@method("NSStackView", "setDistribution:")
def _set_distribution(R, obj, sel):
    stack(R, obj).distribution = struct.unpack("<q", struct.pack("<Q", R.x(2)))[0]
    request_layout(R)


@method("NSStackView", "hasEqualSpacing")
def _equal_spacing(R, obj, sel):
    R.ret(int(stack(R, obj).distribution == EQUAL_SPACING))


@method("NSStackView", "setHasEqualSpacing:")
def _set_equal_spacing(R, obj, sel):
    stack(R, obj).distribution = EQUAL_SPACING if R.x(2) & 0xFF else GRAVITY_AREAS
    request_layout(R)


@method("NSStackView", "edgeInsets")
def _insets(R, obj, sel):
    R.ret_d(*stack(R, obj).insets)


@method("NSStackView", "setEdgeInsets:")
def _set_insets(R, obj, sel):
    stack(R, obj).insets = (R.d(0), R.d(1), R.d(2), R.d(3))
    request_layout(R)


@method("NSStackView", "huggingPriorityForOrientation:", "clippingResistancePriorityForOrientation:")
def _priority(R, obj, sel):
    st = stack(R, obj)
    R.ret_f((st.hugging if sel.startswith("hugging") else st.clipping)["v" if R.x(2) == 1 else "h"])


@method("NSStackView", "setHuggingPriority:forOrientation:", "setClippingResistancePriority:forOrientation:")
def _set_priority(R, obj, sel):
    st = stack(R, obj)
    p = struct.unpack("<f", struct.pack("<d", R.d(0))[:4])[0]
    (st.hugging if sel.startswith("setHugging") else st.clipping)["v" if R.x(2) == 1 else "h"] = p
    request_layout(R)


@method("NSStackView", "detachesHiddenViews")
def _detaches(R, obj, sel):
    R.ret(int(stack(R, obj).detaches))


@method("NSStackView", "setDetachesHiddenViews:")
def _set_detaches(R, obj, sel):
    stack(R, obj).detaches = bool(R.x(2) & 0xFF)
    request_layout(R)


@method("NSStackView", "visibilityPriorityForView:")
def _visibility(R, obj, sel):
    R.ret_f(stack(R, obj).visibility.get(R.x(2), 1000.0))


@method("NSStackView", "setVisibilityPriority:forView:")
def _set_visibility(R, obj, sel):
    p = struct.unpack("<f", struct.pack("<d", R.d(0))[:4])[0]
    stack(R, obj).visibility[R.x(2)] = p
    request_layout(R)

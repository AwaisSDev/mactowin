"""Views that arrange other views: NSSplitView (with its items and controller), NSTabView (with its items
and controller) and NSBox; and view controllers' children.

These place their subviews themselves: `ViewState.placed` tells the constraint solver to leave such a
view where its container put it, and to lay out what is inside it.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from . import appkit
from .appkit import Rect, gui, view
from .appkit_extras import APPKIT_MODULES, FRAME_HOOKS, bag_value, from_window
from .autolayout import request_layout
from .fonts import make_font
from .foundation import new_array, new_string, post_notification, py_str
from .foundation_collections import _items
from .nibarchive import ObjectRef
from .objc import Runtime, classmethod_, host_class, method

APPKIT_MODULES.add("appkit_containers")
NOT_FOUND = 0x7FFFFFFFFFFFFFFF
UNSPECIFIED = -1.0                                        # NSSplitViewItemUnspecifiedDimension

for _name, _super in (("NSSplitView", "NSView"), ("NSTabView", "NSView"), ("NSTabViewItem", "NSObject"),
                      ("NSBox", "NSView"), ("NSSplitViewItem", "NSObject"),
                      ("NSSplitViewController", "NSViewController"), ("NSTabViewController", "NSViewController")):
    host_class(_name, _super)


def _ask(R: Runtime, target: int, sel: str, *args, default=0, **kw):
    return R.send(target, sel, *args, **kw) if target and R.responds(target, sel) else default


def _place(R: Runtime, child: int, frame: Rect) -> None:
    v = view(R, child)
    v.placed = v.translates = True
    if v.frame != frame:
        R.send(child, "setFrame:", fargs=frame)


def _coder(R: Runtime, coder: int):
    st = R.state[coder]
    return st.arch, st.loader


def _init_view(R: Runtime, obj: int, sel: str) -> int:
    args = (R.x(2),) if sel == "initWithCoder:" else ()
    return R.send(obj, sel, *args, cls=R.host("NSView"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj


# ======================================================================= NSSplitView

class SplitState:
    def __init__(self):
        self.vertical = False                             # panes side by side
        self.style = 1                                    # 1 thick, 2 thin, 3 pane splitter
        self.arranged: List[int] = []
        self.holding: Dict[int, float] = {}
        self.collapsed: Dict[int, float] = {}             # pane -> its size when it was open
        self.delegate = 0
        self.autosave = ""
        self.items: Dict[int, int] = {}                   # pane -> NSSplitViewItem
        self.busy = False
        self.all = True                                   # arrangesAllSubviews
        self.strained: Dict[int, tuple] = {}              # pane -> what the constraints in it allow (once they disagreed with its size)


def split(R: Runtime, obj: int) -> SplitState:
    s = R.state.get(("split", obj))
    if s is None:
        s = R.state[("split", obj)] = SplitState()
        v = view(R, obj)
        v.kind, v.flipped = "split", True
    return s


def panes(R: Runtime, obj: int) -> List[int]:
    s, subviews = split(R, obj), view(R, obj).subviews
    if s.all:
        s.arranged = [p for p in s.arranged if p in subviews] + [p for p in subviews if p not in s.arranged]
        if len(s.arranged) == len(subviews):
            s.arranged = list(subviews)
    else:
        s.arranged = [p for p in s.arranged if p in subviews]
    return s.arranged


def _absent(R: Runtime, s: SplitState, pane: int) -> bool:
    """Hidden by the program: neither the pane nor its divider take room."""
    return view(R, pane).hidden and pane not in s.collapsed


def is_collapsed(R: Runtime, obj: int, pane: int) -> bool:
    return view(R, pane).hidden or pane in split(R, obj).collapsed


def thickness(R: Runtime, obj: int) -> float:
    return R.send(obj, "dividerThickness", float_result=True)


def _dividers(R: Runtime, obj: int) -> List[Optional[Rect]]:
    """Each divider's rectangle; None for one that does not show."""
    s, ps = split(R, obj), panes(R, obj)
    w, h = view(R, obj).frame[2:]
    thick, out = thickness(R, obj), []
    for i, p in enumerate(ps[:-1]):
        gone = _absent(R, s, p) or all(_absent(R, s, q) for q in ps[i + 1:])
        if gone or (p in s.collapsed or all(is_collapsed(R, obj, q) for q in ps[i + 1:])) and \
                _ask(R, s.delegate, "splitView:shouldHideDividerAtIndex:", obj, i) & 0xFF:
            out.append(None)
            continue
        x, y, pw, ph = view(R, p).frame
        out.append((x + (0.0 if p in s.collapsed else pw), 0.0, thick, h) if s.vertical else
                   (0.0, y + (0.0 if p in s.collapsed else ph), w, thick))
    return out


def _limits(R: Runtime, obj: int, pane: int):
    item = split(R, obj).items.get(pane)
    low, high = split(R, obj).strained.get(pane, (0.0, 1e9))
    if not item:
        return low, high
    least, most = (R.send(item, k, float_result=True) for k in ("minimumThickness", "maximumThickness"))
    return max(low, least), max(low, min(high, most if most > 0 else 1e9))


# (Auto Layout asks these three, see autolayout._solve. A pane has the size the split view gives it, unless constraints in it want
#  another: then the split view hears of it, takes at least the room its panes need, and shares it out anew.)
def split_strained(R: Runtime, obj: int, var) -> bool:
    """Are there panes whose constraints have just been found not to allow their size? (var: the sizes found)"""
    from .autolayout import limits_of

    s, new = split(R, obj), False
    axis = 0 if s.vertical else 1
    for p in panes(R, obj):
        if p in s.collapsed or _absent(R, s, p) or p not in var or not view(R, p).placed:
            continue
        found = (var[p].width if axis == 0 else var[p].height).value()
        if abs(found - view(R, p).frame[2 + axis]) > 0.5:
            limits = limits_of(R, p, axis)
            if s.strained.get(p) != limits:
                s.strained[p], new = limits, True
    return new


def split_least(R: Runtime, obj: int):
    """(0 or 1: width or height, the least its panes need), if constraints in them say so."""
    s = split(R, obj)
    if not s.strained:
        return None
    ps = [p for p in panes(R, obj) if not is_collapsed(R, obj, p)]
    gaps = sum(1 for d in _dividers(R, obj) if d is not None) * thickness(R, obj)
    return 0 if s.vertical else 1, gaps + sum(_limits(R, obj, p)[0] for p in ps)


def split_settled(R: Runtime, obj: int) -> bool:
    """After a layout: share the room out again if the panes no longer fill it. (Did that move anything?)"""
    s = split(R, obj)
    if not s.strained or s.busy:
        return False
    before = sizes_now(R, obj)
    adjust(R, obj)
    return sizes_now(R, obj) != before


def tile(R: Runtime, obj: int, sizes: Dict[int, float]) -> None:
    """Put the panes one after another, `sizes` along the split."""
    s = split(R, obj)
    w, h = view(R, obj).frame[2:]
    thick, at = thickness(R, obj), 0.0
    s.busy = True
    try:
        for i, p in enumerate(panes(R, obj)):
            if _absent(R, s, p):
                view(R, p).placed = True
                continue
            size = 0.0 if p in s.collapsed else max(0.0, sizes.get(p, 0.0))
            shown = size if p not in s.collapsed else s.collapsed[p]     # (a closed pane keeps its layout, unseen)
            hides = p in s.collapsed and _ask(R, s.delegate, "splitView:shouldHideDividerAtIndex:", obj, i) & 0xFF
            _place(R, p, (at, 0.0, shown, h) if s.vertical else (0.0, at, w, shown))
            at += size + (0.0 if hides else thick)
    finally:
        s.busy = False


def sizes_now(R: Runtime, obj: int) -> Dict[int, float]:
    i = 2 if split(R, obj).vertical else 3
    return {p: view(R, p).frame[i] for p in panes(R, obj)}


def adjust(R: Runtime, obj: int) -> None:
    """Share the split view's length out: what is missing or left over goes to the panes that hold on
    to their size least, in proportion."""
    s = split(R, obj)
    ps = [p for p in panes(R, obj) if not is_collapsed(R, obj, p)]
    if not ps:
        return tile(R, obj, {})
    length = view(R, obj).frame[2 if s.vertical else 3]
    gaps = sum(1 for d in _dividers(R, obj) if d is not None) * thickness(R, obj)
    sizes = sizes_now(R, obj)
    left = length - gaps - sum(sizes[p] for p in ps)
    if abs(left) > 0.01:
        ready = [p for p in ps if _ask(R, s.delegate, "splitView:shouldAdjustSizeOfSubview:", obj, p, default=1) & 0xFF]
        ready = ready or ps
        for priority in sorted({s.holding.get(p, 250.0) for p in ready}) + [None]:
            some = [p for p in ready if s.holding.get(p, 250.0) == priority] if priority is not None else ps
            while abs(left) > 0.01 and some:
                total = sum(sizes[p] for p in some)
                stuck, spent = [], 0.0
                for p in some:
                    least, most = _limits(R, obj, p) if priority is not None else (0.0, 1e9)
                    want = sizes[p] + left * (sizes[p] / total if total > 0 else 1 / len(some))
                    new = min(most, max(least, want))
                    if new != want:
                        stuck.append(p)
                    spent += new - sizes[p]
                    sizes[p] = new
                left -= spent
                some = [p for p in some if p not in stuck]
                if not stuck:
                    break
            if abs(left) <= 0.01:
                break
    whole, at = {}, 0.0                                   # on whole points, adding up
    for p in ps:
        start, at = round(at), at + sizes[p]
        whole[p] = float(round(at) - start)
    tile(R, obj, whole)


def _tell(R: Runtime, obj: int, when: str) -> None:
    s = split(R, obj)
    name = f"NSSplitView{when}ResizeSubviewsNotification"
    sel = f"splitView{when}ResizeSubviews:"
    if s.delegate and R.responds(s.delegate, sel):
        from .foundation import new_notification

        R.send(s.delegate, sel, new_notification(R, name, obj))
    post_notification(R, name, obj)


def resized(R: Runtime, obj: int, old) -> None:
    s = split(R, obj)
    if s.busy or not panes(R, obj):
        return
    _tell(R, obj, "Will")
    if s.delegate and R.responds(s.delegate, "splitView:resizeSubviewsWithOldSize:"):
        R.send(s.delegate, "splitView:resizeSubviewsWithOldSize:", obj, fargs=tuple(old))
        for p in panes(R, obj):
            view(R, p).placed = True
    else:
        R.send(obj, "adjustSubviews")
    _tell(R, obj, "Did")


def set_position(R: Runtime, obj: int, index: int, at: float, constrain: bool = False) -> None:
    """Move a divider: the panes on both sides give and take."""
    s, ps = split(R, obj), panes(R, obj)
    if index >= len(ps) - 1:
        return
    before, after = ps[index], next((p for p in ps[index + 1:] if not _absent(R, s, p)), 0)
    if not after:
        return
    i = 0 if s.vertical else 1
    start = view(R, before).frame[i]
    end = view(R, after).frame[i] + (view(R, after).frame[2 + i] if after not in s.collapsed else 0.0)
    thick = thickness(R, obj)
    least, most = start, end - thick
    d = s.delegate
    lo = _ask(R, d, "splitView:constrainMinCoordinate:ofSubviewAt:", obj, index, default=least, fargs=(least,),
              float_result=True)
    hi = _ask(R, d, "splitView:constrainMaxCoordinate:ofSubviewAt:", obj, index, default=most, fargs=(most,),
              float_result=True)
    lo = max(lo, start + _limits(R, obj, before)[0], end - thick - _limits(R, obj, after)[1])
    hi = min(hi, end - thick - _limits(R, obj, after)[0], start + _limits(R, obj, before)[1])
    if constrain:
        at = _ask(R, d, "splitView:constrainSplitPosition:ofSubviewAt:", obj, index, default=at, fargs=(at,),
                  float_result=True)
    for p, shut, limit in ((before, at < (start + lo) / 2 and lo > start, lo),
                           (after, at > (end - thick + hi) / 2 and hi < end - thick, hi)):
        may = _ask(R, d, "splitView:canCollapseSubview:", obj, p) & 0xFF or \
            s.items.get(p) and R.send(s.items[p], "canCollapse") & 0xFF
        if shut and may and constrain:
            s.collapsed.setdefault(p, view(R, p).frame[2 + i] or limit)
            R.send(p, "setHidden:", 1)
            at = start if p == before else end - thick
            break
    else:
        for p in (before, after):
            if s.collapsed.pop(p, None) is not None:
                R.send(p, "setHidden:", 0)
        at = max(least, min(most, max(lo, min(hi, at)) if constrain or lo <= hi else at))
    _tell(R, obj, "Will")
    sizes = sizes_now(R, obj)
    sizes[before], sizes[after] = at - start, end - at - thick
    tile(R, obj, sizes)
    _tell(R, obj, "Did")
    request_layout(R)
    appkit._changed(R, view(R, obj))


def set_collapsed(R: Runtime, obj: int, pane: int, shut: bool) -> None:
    s = split(R, obj)
    if shut == (pane in s.collapsed):
        return
    if shut:
        s.collapsed[pane] = view(R, pane).frame[2 if s.vertical else 3]
        R.send(pane, "setHidden:", 1)
    else:
        size = s.collapsed.pop(pane)
        R.send(pane, "setHidden:", 0)
        view(R, pane).frame = tuple(size if i == (2 if s.vertical else 3) else x for i, x in
                                    enumerate(view(R, pane).frame))
    _tell(R, obj, "Will")
    adjust(R, obj)
    _tell(R, obj, "Did")
    request_layout(R)
    appkit._changed(R, view(R, obj))


def _saved_key(s: SplitState) -> str:
    return f"NSSplitView Subview Frames {s.autosave}"


def _save(R: Runtime, obj: int) -> None:
    s = split(R, obj)
    if s.autosave:
        frames = ["%f, %f, %f, %f, %s, NO" % (*view(R, p).frame, "YES" if is_collapsed(R, obj, p) else "NO")
                  for p in panes(R, obj)]
        R.send(R.send(R.host("NSUserDefaults").addr, "standardUserDefaults"), "setObject:forKey:",
               new_array(R, [new_string(R, f) for f in frames]), new_string(R, _saved_key(s)))


def _restore(R: Runtime, obj: int) -> None:
    s, ps = split(R, obj), panes(R, obj)
    saved = R.send(R.send(R.host("NSUserDefaults").addr, "standardUserDefaults"), "arrayForKey:",
                   new_string(R, _saved_key(s)))
    rows = [py_str(R, f).split(", ") for f in _items(R, saved)] if saved else []
    if len(rows) != len(ps) or any(len(r) < 5 for r in rows):
        return
    i = 2 if s.vertical else 3
    try:
        sizes = {p: float(r[i]) for p, r in zip(ps, rows)}
    except ValueError:
        return
    for p, r in zip(ps, rows):
        if r[4] == "YES":
            s.collapsed[p] = sizes[p]
            view(R, p).hidden = True
    tile(R, obj, sizes)
    adjust(R, obj)


@method("NSSplitView", "initWithFrame:", "initWithCoder:")
def _split_init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    split(R, obj)
    obj = _init_view(R, obj, sel)
    s = split(R, obj)
    if coder:
        a, load = _coder(R, coder)
        s.vertical = bool(a.get("NSIsVertical"))
        s.style = int(a.get("NSDividerStyle") or 1)
        s.all = not a.get("NSDoesNotArrangeAllSubviews")
        s.arranged = [p for p in load.items(a.get("NSArrangedSubviews")) if p]
        for i, p in enumerate(load.items(a.get("NSHoldingPriorities"))):
            if i < len(panes(R, obj)):
                s.holding[panes(R, obj)[i]] = R.send(p, "doubleValue", float_result=True)
        for p in panes(R, obj):
            view(R, p).placed = True
        if isinstance(a.get("NSAutosaveName"), ObjectRef):
            s.autosave = load.text(a.get("NSAutosaveName"))
            _restore(R, obj)
    R.ret(obj)


@method("NSSplitView", "isFlipped", "isOpaque")
def _split_flipped(R, obj, sel):
    R.ret(int(sel == "isFlipped"))


@method("NSSplitView", "isVertical", "dividerStyle", "delegate", "arrangesAllSubviews")
def _split_get(R, obj, sel):
    s = split(R, obj)
    R.ret(int({"isVertical": s.vertical, "dividerStyle": s.style, "delegate": s.delegate}.get(sel, s.all)))


@method("NSSplitView", "setVertical:", "setDividerStyle:", "setArrangesAllSubviews:")
def _split_set(R, obj, sel):
    s = split(R, obj)
    if sel == "setVertical:":
        s.vertical = bool(R.x(2) & 0xFF)
    elif sel == "setDividerStyle:":
        s.style = R.x(2)
    else:
        s.all = bool(R.x(2) & 0xFF)
    request_layout(R)
    appkit._changed(R, view(R, obj))


@method("NSSplitView", "setDelegate:")
def _split_set_delegate(R, obj, sel):
    split(R, obj).delegate = R.x(2)


@method("NSSplitView", "dividerThickness")
def _split_thickness(R, obj, sel):
    R.ret_d({2: 1.0, 3: 10.0}.get(split(R, obj).style, 9.0))


@method("NSSplitView", "dividerColor")
def _split_color(R, obj, sel):
    R.ret(appkit._color(R, (0.82, 0.82, 0.82, 1.0) if split(R, obj).style == 2 else (0.0, 0.0, 0.0, 0.0)))


@method("NSSplitView", "arrangedSubviews")
def _split_arranged(R, obj, sel):
    R.ret(new_array(R, list(panes(R, obj))))


@method("NSSplitView", "addArrangedSubview:", "insertArrangedSubview:atIndex:")
def _split_add(R, obj, sel):
    child, index = R.x(2), R.x(3) if sel.startswith("insert") else None
    s = split(R, obj)
    now = [p for p in panes(R, obj) if p != child]
    R.send(obj, "addSubview:", child)
    now.insert(len(now) if index is None else min(index, len(now)), child)
    s.arranged = now
    if s.all:
        view(R, obj).subviews[:] = now
    view(R, child).placed = True
    resized(R, obj, view(R, obj).frame[2:])


@method("NSSplitView", "removeArrangedSubview:")
def _split_remove(R, obj, sel):
    split(R, obj).arranged = [p for p in panes(R, obj) if p != R.x(2)]


@method("NSSplitView", "didAddSubview:", "willRemoveSubview:")
def _split_subview(R, obj, sel):
    if sel == "didAddSubview:":
        view(R, R.x(2)).placed = True
        request_layout(R)


@method("NSSplitView", "adjustSubviews")
def _split_adjust(R, obj, sel):
    adjust(R, obj)


@method("NSSplitView", "resizeSubviewsWithOldSize:")
def _split_resize(R, obj, sel):
    resized(R, obj, (R.d(0), R.d(1)))


@method("NSSplitView", "layout")
def _split_layout(R, obj, sel):
    s, v = split(R, obj), view(R, obj)
    ps = [p for p in panes(R, obj) if not _absent(R, s, p)]
    if not ps or s.busy:
        return
    i = 2 if s.vertical else 3
    used = sum(view(R, p).frame[i] for p in ps if p not in s.collapsed) + \
        sum(1 for d in _dividers(R, obj) if d is not None) * thickness(R, obj)
    if abs(used - v.frame[i]) > 0.5 or any(abs(view(R, p).frame[5 - i] - v.frame[5 - i]) > 0.5 for p in ps):
        resized(R, obj, v.frame[2:])


@method("NSSplitView", "isSubviewCollapsed:")
def _split_collapsed(R, obj, sel):
    R.ret(int(is_collapsed(R, obj, R.x(2))))


@method("NSSplitView", "setPosition:ofDividerAtIndex:")
def _split_position(R, obj, sel):
    set_position(R, obj, R.x(2), R.d(0))


@method("NSSplitView", "minPossiblePositionOfDividerAtIndex:", "maxPossiblePositionOfDividerAtIndex:")
def _split_possible(R, obj, sel):
    ps, i = panes(R, obj), R.x(2)
    k = 0 if split(R, obj).vertical else 1
    if i >= len(ps) - 1:
        return R.ret_d(0.0)
    if sel.startswith("min"):
        return R.ret_d(view(R, ps[i]).frame[k])
    f = view(R, ps[i + 1]).frame
    R.ret_d(f[k] + f[2 + k] - thickness(R, obj))


@method("NSSplitView", "holdingPriorityForSubviewAtIndex:")
def _split_holding(R, obj, sel):
    ps = panes(R, obj)
    R.ret_f(split(R, obj).holding.get(ps[R.x(2)], 250.0) if R.x(2) < len(ps) else 0.0)


@method("NSSplitView", "setHoldingPriority:forSubviewAtIndex:")
def _split_set_holding(R, obj, sel):
    import struct

    ps = panes(R, obj)
    if R.x(2) < len(ps):
        split(R, obj).holding[ps[R.x(2)]] = struct.unpack("<f", struct.pack("<d", R.d(0))[:4])[0]


@method("NSSplitView", "autosaveName")
def _split_autosave(R, obj, sel):
    name = split(R, obj).autosave
    R.ret(new_string(R, name) if name else 0)


@method("NSSplitView", "setAutosaveName:")
def _split_set_autosave(R, obj, sel):
    split(R, obj).autosave = py_str(R, R.x(2)) if R.x(2) else ""
    if R.x(2):
        _restore(R, obj)


@method("NSSplitView", "drawDividerInRect:")
def _split_draw_divider(R, obj, sel):
    from .bezier import fill_rect

    s, r = split(R, obj), tuple(R.d(i) for i in range(4))
    color = R.state.get(R.send(obj, "dividerColor"))
    if isinstance(color, tuple) and len(color) == 4 and color[3]:
        fill_rect(R, r, color)
    if s.style == 1:                                      # the dimple that says it can be dragged
        x, y, w, h = r
        fill_rect(R, (x + w / 2 - 2, y + h / 2 - 2, 4.0, 4.0), (0.6, 0.6, 0.6, 1.0))
    elif s.style == 3:
        x, y, w, h = r
        for edge in ((x, y, 1.0, h), (x + w - 1, y, 1.0, h)) if s.vertical else ((x, y, w, 1.0), (x, y + h - 1, w, 1.0)):
            fill_rect(R, edge, (0.75, 0.75, 0.75, 1.0))


def _draw_split(R: Runtime, v, p) -> None:
    for r in _dividers(R, v.obj):
        if r is not None:
            R.send(v.obj, "drawDividerInRect:", fargs=r)


def _divider_at(R: Runtime, obj: int, x: float, y: float) -> int:
    s = split(R, obj)
    for i, r in enumerate(_dividers(R, obj)):
        if r is None:
            continue
        slop = max(0.0, (5.0 - r[2 if s.vertical else 3]) / 2)
        r = _ask(R, s.delegate, "splitView:additionalEffectiveRectOfDividerAtIndex:", obj, i, full=True,
                 default=(0, 0, (0.0,) * 4))[2], r, slop
        extra, (rx, ry, rw, rh), slop = r
        if rx - slop * s.vertical <= x < rx + rw + slop * s.vertical and \
                ry - slop * (not s.vertical) <= y < ry + rh + slop * (not s.vertical):
            return i
        if extra[2] and extra[0] <= x < extra[0] + extra[2] and extra[1] <= y < extra[1] + extra[3]:
            return i
    return -1


@method("NSSplitView", "mouseDown:")
def _split_mouse(R, obj, sel):
    from .appkit_events import DRAGGED, UP, _info, next_event

    s = split(R, obj)
    event = R.x(2)
    start = from_window(R, obj, *_info(R, event)["location"])
    i = _divider_at(R, obj, *start)
    if i < 0:
        return R.send(obj, "mouseDown:", event, cls=R.host("NSView"))
    k = 0 if s.vertical else 1
    if _info(R, event).get("clicks", 1) == 2:
        for p in panes(R, obj)[i:i + 2]:
            if _ask(R, s.delegate, "splitView:shouldCollapseSubview:forDoubleClickOnDividerAtIndex:", obj, p, i) & 0xFF:
                return set_collapsed(R, obj, p, p not in s.collapsed)
    grab = start[k] - _dividers(R, obj)[i][k]
    while True:
        ev = next_event(R, 1 << DRAGGED | 1 << UP, None, True)
        if not ev or _info(R, ev)["type"] == UP:
            break
        set_position(R, obj, i, from_window(R, obj, *_info(R, ev)["location"])[k] - grab, True)
    _save(R, obj)


# ======================================================================= NSSplitViewItem, NSSplitViewController

class SplitItem:
    def __init__(self, controller: int = 0, behavior: int = 0):
        self.controller, self.behavior = controller, behavior
        self.numbers = {"minimumThickness": UNSPECIFIED, "maximumThickness": UNSPECIFIED,
                        "preferredThicknessFraction": UNSPECIFIED, "holdingPriority": 250.0,
                        "automaticMaximumThickness": UNSPECIFIED}
        self.can_collapse = behavior == 1
        self.collapsed = False
        self.owner = 0                                    # the split view controller
        if behavior == 1:                                 # a sidebar
            self.numbers.update(minimumThickness=180.0, holdingPriority=260.0)
        elif behavior == 2:
            self.numbers.update(holdingPriority=255.0)


def split_item(R: Runtime, obj: int) -> SplitItem:
    it = R.state.get(("split-item", obj))
    if it is None:
        it = R.state[("split-item", obj)] = SplitItem()
    return it


@classmethod_("NSSplitViewItem", "splitViewItemWithViewController:", "sidebarWithViewController:",
              "contentListWithViewController:", "inspectorWithViewController:")
def _item_with(R, cls, sel):
    controller = R.x(2)
    obj = R.send(R.send(cls, "alloc"), "init")
    R.state[("split-item", obj)] = SplitItem(controller, {"s": 1, "c": 2, "i": 3}[sel[0]]
                                             if not sel.startswith("split") else 0)
    R.ret(obj)


@method("NSSplitViewItem", "initWithCoder:")
def _item_coder(R, obj, sel):
    a, load = _coder(R, R.x(2))
    ref = a.get("NSSplitViewItemViewController")
    R.state[("split-item", obj)] = it = SplitItem(load.value(ref) if ref is not None else 0,
                                                  int(a.get("NSSplitViewItemBehavior") or 0))
    it.can_collapse = bool(a.get("NSSplitViewItemCanCollapse", it.can_collapse))
    R.ret(obj)


@method("NSSplitViewItem", "viewController", "behavior", "canCollapse", "isCollapsed", "isSpringLoaded",
        "allowsFullHeightLayout", "titlebarSeparatorStyle", "collapseBehavior")
def _item_get(R, obj, sel):
    it = split_item(R, obj)
    R.ret(int({"viewController": it.controller, "behavior": it.behavior, "canCollapse": it.can_collapse,
               "isCollapsed": it.collapsed}.get(sel, bag_value(R, obj, sel[2].lower() + sel[3:] if sel.startswith("is") else sel))))


@method("NSSplitViewItem", "setViewController:", "setCanCollapse:")
def _item_set(R, obj, sel):
    if sel == "setCanCollapse:":
        split_item(R, obj).can_collapse = bool(R.x(2) & 0xFF)
    else:
        split_item(R, obj).controller = R.x(2)


@method("NSSplitViewItem", "setCollapsed:")
def _item_set_collapsed(R, obj, sel):
    it = split_item(R, obj)
    it.collapsed = bool(R.x(2) & 0xFF)
    if it.owner and it.controller:
        set_collapsed(R, R.send(it.owner, "splitView"), R.send(it.controller, "view"), it.collapsed)


@method("NSSplitViewItem", "animator")
def _item_animator(R, obj, sel):
    R.ret(obj)


for _key in ("minimumThickness", "maximumThickness", "preferredThicknessFraction", "holdingPriority",
             "automaticMaximumThickness"):
    def _item_number(R, obj, sel, _k=_key):
        n = split_item(R, obj).numbers[_k]
        R.ret_f(n) if _k == "holdingPriority" else R.ret_d(n)

    def _item_set_number(R, obj, sel, _k=_key):
        import struct

        n = R.d(0)
        if _k == "holdingPriority":
            n = struct.unpack("<f", struct.pack("<d", n)[:4])[0]
        it = split_item(R, obj)
        it.numbers[_k] = n
        if it.owner and it.controller and _k == "holdingPriority":
            split(R, R.send(it.owner, "splitView")).holding[R.send(it.controller, "view")] = n
    method("NSSplitViewItem", _key)(_item_number)
    method("NSSplitViewItem", f"set{_key[0].upper()}{_key[1:]}:")(_item_set_number)


def _split_items(R: Runtime, obj: int) -> List[int]:
    return R.state.setdefault(("split-items", obj), [])


@method("NSSplitViewController", "splitView")
def _svc_split(R, obj, sel):
    sv = R.state.get(("split-of", obj))
    if not sv:
        sv = R.send(R.send(R.host("NSSplitView").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 500.0, 300.0))
        R.send(sv, "setVertical:", 1)
        R.send(sv, "setDividerStyle:", 2)
        R.send(sv, "setDelegate:", obj)
        R.state[("split-of", obj)] = sv
    R.ret(sv)


@method("NSSplitViewController", "initWithCoder:")
def _svc_coder(R, obj, sel):
    a, load = _coder(R, R.x(2))
    obj = R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSViewController")) or obj
    if isinstance(a.get("NSSplitView"), ObjectRef):       # (its panes come later: the nib's connections set the items)
        R.state[("split-of", obj)] = load.value(a.get("NSSplitView"))
    R.ret(obj)


@method("NSSplitViewController", "setSplitView:")
def _svc_set_split(R, obj, sel):
    new, old = R.x(2), R.state.get(("split-of", obj))
    if new == old:
        return
    R.state[("split-of", obj)] = new
    if old and new and R.send(obj, "isViewLoaded") & 0xFF and R.send(obj, "view") == old:
        R.send(obj, "setView:", new)
        for item in list(_split_items(R, obj)):
            _add_pane(R, obj, item)


@method("NSSplitViewController", "loadView")
def _svc_load(R, obj, sel):
    sv = R.send(obj, "splitView")
    R.send(obj, "setView:", sv)
    for item in list(_split_items(R, obj)):
        _add_pane(R, obj, item)


def _add_pane(R: Runtime, obj: int, item: int) -> None:
    it, sv = split_item(R, item), R.send(obj, "splitView")
    if not it.controller:
        return
    pane = R.send(it.controller, "view")
    s = split(R, sv)
    s.items[pane] = item
    s.holding[pane] = it.numbers["holdingPriority"]
    v = view(R, pane)
    if v.frame[2] < 1 and s.vertical:
        v.frame = (0.0, 0.0, max(100.0, it.numbers["minimumThickness"]), view(R, sv).frame[3])
    index = [split_item(R, i).controller for i in _split_items(R, obj)].index(it.controller)
    R.send(sv, "insertArrangedSubview:atIndex:", pane, index)
    if it.collapsed:
        set_collapsed(R, sv, pane, True)


@method("NSSplitViewController", "splitViewItems")
def _svc_items(R, obj, sel):
    R.ret(new_array(R, list(_split_items(R, obj))))


@method("NSSplitViewController", "addSplitViewItem:", "insertSplitViewItem:atIndex:")
def _svc_add(R, obj, sel):
    item, items = R.x(2), _split_items(R, obj)
    items.insert(len(items) if sel.startswith("add") else min(R.x(3), len(items)), item)
    it = split_item(R, item)
    it.owner = obj
    if it.controller:
        R.send(obj, "addChildViewController:", it.controller)
    if R.send(obj, "isViewLoaded") & 0xFF:
        _add_pane(R, obj, item)


@method("NSSplitViewController", "setSplitViewItems:")
def _svc_set_items(R, obj, sel):
    new = _items(R, R.x(2))
    for item in list(_split_items(R, obj)):
        if item not in new:
            R.send(obj, "removeSplitViewItem:", item)
    for item in new:
        if item not in _split_items(R, obj):
            R.send(obj, "addSplitViewItem:", item)


@method("NSSplitViewController", "removeSplitViewItem:")
def _svc_remove(R, obj, sel):
    item, items = R.x(2), _split_items(R, obj)
    if item not in items:
        return
    items.remove(item)
    it = split_item(R, item)
    it.owner = 0
    if it.controller:
        if R.send(obj, "isViewLoaded") & 0xFF:
            R.send(R.send(it.controller, "view"), "removeFromSuperview")
        R.send(it.controller, "removeFromParentViewController")


@method("NSSplitViewController", "splitViewItemForViewController:")
def _svc_item_for(R, obj, sel):
    R.ret(next((i for i in _split_items(R, obj) if split_item(R, i).controller == R.x(2)), 0))


@method("NSSplitViewController", "toggleSidebar:")
def _svc_toggle(R, obj, sel):
    for i in _split_items(R, obj):
        if split_item(R, i).behavior == 1:
            return R.send(i, "setCollapsed:", int(not split_item(R, i).collapsed))


# ======================================================================= NSTabView

TOP, LEFT, BOTTOM, RIGHT, BEZEL, LINE, NOTHING = range(7)  # NSTabViewType


class TabState:
    def __init__(self):
        self.items: List[int] = []
        self.selected = 0
        self.type = TOP
        self.delegate = 0


class TabItem:
    def __init__(self):
        self.identifier = self.label = self.view = self.tab_view = self.controller = self.image = self.tool_tip = 0
        self.first_responder = self.color = 0


def tabs(R: Runtime, obj: int) -> TabState:
    t = R.state.get(("tabs", obj))
    if t is None:
        t = R.state[("tabs", obj)] = TabState()
        v = view(R, obj)
        v.kind, v.flipped = "tabs", True
    return t


def tab_item(R: Runtime, obj: int) -> TabItem:
    it = R.state.get(("tab-item", obj))
    if it is None:
        it = R.state[("tab-item", obj)] = TabItem()
    return it


def content_rect(R: Runtime, obj: int) -> Rect:
    w, h = view(R, obj).frame[2:]
    x, y, dw, dh = {TOP: (10, 33, 20, 46), BOTTOM: (10, 13, 20, 46), LEFT: (33, 10, 46, 20), RIGHT: (13, 10, 46, 20),
                    BEZEL: (10, 7, 20, 20), LINE: (1, 1, 2, 2)}.get(tabs(R, obj).type, (0, 0, 0, 0))
    return (float(x), float(y), max(0.0, w - dw), max(0.0, h - dh))


def _item_view(R: Runtime, item: int) -> int:
    it = tab_item(R, item)
    if not it.view and it.controller:
        it.view = R.send(it.controller, "view")
        if it.view:
            R.state[("tab-drawn", it.view)] = view(R, it.view).frame[2:]      # the size it was drawn at
    return it.view


def show_tab(R: Runtime, obj: int) -> None:
    """Have the chosen item's view, and no other's, in the tab view."""
    t = tabs(R, obj)
    wanted = _item_view(R, t.selected) if t.selected else 0
    for item in t.items:
        v = tab_item(R, item).view
        if v and v != wanted and view(R, v).superview == obj:
            R.send(v, "removeFromSuperview")
    if wanted:
        if view(R, wanted).superview != obj:
            R.send(obj, "addSubview:", wanted)
        _place(R, wanted, content_rect(R, obj))
        if not view(R, wanted).autoresizing:
            view(R, wanted).autoresizing = 18
    request_layout(R)
    appkit._changed(R, view(R, obj))


def select_tab(R: Runtime, obj: int, item: int) -> None:
    from .bindings import tab_changed

    t = tabs(R, obj)
    if item == t.selected or item not in t.items:
        return
    d = t.delegate
    if not _ask(R, d, "tabView:shouldSelectTabViewItem:", obj, item, default=1) & 0xFF:
        return
    _ask(R, d, "tabView:willSelectTabViewItem:", obj, item)
    t.selected = item
    show_tab(R, obj)
    first = tab_item(R, item).first_responder
    if first and view(R, obj).window:
        R.send(view(R, obj).window, "makeFirstResponder:", first)
    tab_changed(R, obj)
    _ask(R, d, "tabView:didSelectTabViewItem:", obj, item)


@method("NSTabView", "initWithFrame:", "initWithCoder:")
def _tabs_init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    tabs(R, obj)
    obj = _init_view(R, obj, sel)
    t = tabs(R, obj)
    if coder:
        a, load = _coder(R, coder)
        t.type = int(a.get("NSTvFlags") or 0) & 7
        t.items = [i for i in load.items(a.get("NSTabViewItems")) if i]
        for i in t.items:
            tab_item(R, i).tab_view = obj
        chosen = load.value(a.get("NSSelectedTabViewItem")) if a.get("NSSelectedTabViewItem") is not None else 0
        t.selected = chosen if chosen in t.items else t.items[0] if t.items else 0
        show_tab(R, obj)
    R.ret(obj)


@method("NSTabView", "isFlipped")
def _tabs_flipped(R, obj, sel):
    R.ret(1)


@method("NSTabView", "tabViewItems", "numberOfTabViewItems", "selectedTabViewItem", "delegate", "tabViewType",
        "tabPosition", "tabViewBorderType", "drawsBackground", "allowsTruncatedLabels", "controlSize", "controlTint")
def _tabs_get(R, obj, sel):
    t = tabs(R, obj)
    if sel == "tabViewItems":
        return R.ret(new_array(R, list(t.items)))
    R.ret({"numberOfTabViewItems": len(t.items), "selectedTabViewItem": t.selected, "delegate": t.delegate,
           "tabViewType": t.type, "tabPosition": t.type + 1 if t.type < 4 else 0,
           "tabViewBorderType": {LINE: 1, NOTHING: 0}.get(t.type, 2)}.get(sel, bag_value(R, obj, sel, 1)))


@method("NSTabView", "setDelegate:")
def _tabs_set_delegate(R, obj, sel):
    tabs(R, obj).delegate = R.x(2)


@method("NSTabView", "setTabViewType:", "setTabPosition:", "setTabViewBorderType:")
def _tabs_set_type(R, obj, sel):
    t, x = tabs(R, obj), R.x(2)
    if sel == "setTabViewType:":
        t.type = x
    elif sel == "setTabPosition:":
        t.type = x - 1 if x else NOTHING if t.type < 4 else t.type
    elif t.type >= 4:
        t.type = {0: NOTHING, 1: LINE}.get(x, BEZEL)
    show_tab(R, obj)


@method("NSTabView", "contentRect")
def _tabs_content(R, obj, sel):
    R.ret_d(*content_rect(R, obj))


@method("NSTabView", "minimumSize")
def _tabs_minimum(R, obj, sel):
    R.ret_d(100.0, 50.0)


@method("NSTabView", "addTabViewItem:", "insertTabViewItem:atIndex:")
def _tabs_add(R, obj, sel):
    t, item = tabs(R, obj), R.x(2)
    t.items.insert(len(t.items) if sel.startswith("add") else min(R.x(3), len(t.items)), item)
    tab_item(R, item).tab_view = obj
    if not t.selected:
        select_tab(R, obj, item)
    appkit._changed(R, view(R, obj))
    _ask(R, t.delegate, "tabViewDidChangeNumberOfTabViewItems:", obj)


@method("NSTabView", "removeTabViewItem:")
def _tabs_remove(R, obj, sel):
    t, item = tabs(R, obj), R.x(2)
    if item not in t.items:
        return
    i = t.items.index(item)
    old = tab_item(R, item).view
    if t.selected == item:
        others = t.items[i + 1:i + 2] or t.items[max(0, i - 1):i]
        if others:
            select_tab(R, obj, others[0])
        if t.selected == item:
            t.selected = 0
    t.items.remove(item)
    if old and view(R, old).superview == obj:
        R.send(old, "removeFromSuperview")
    tab_item(R, item).tab_view = 0
    show_tab(R, obj)
    _ask(R, t.delegate, "tabViewDidChangeNumberOfTabViewItems:", obj)


@method("NSTabView", "setTabViewItems:")
def _tabs_set_items(R, obj, sel):
    new = _items(R, R.x(2))
    for i in list(tabs(R, obj).items):
        R.send(obj, "removeTabViewItem:", i)
    for i in new:
        R.send(obj, "addTabViewItem:", i)


@method("NSTabView", "selectTabViewItem:", "selectTabViewItemAtIndex:", "selectTabViewItemWithIdentifier:",
        "takeSelectedTabViewItemFromSender:")
def _tabs_select(R, obj, sel):
    from .foundation_collections import _equal

    t, x = tabs(R, obj), R.x(2)
    if sel == "selectTabViewItemAtIndex:":
        x = t.items[x] if x < len(t.items) else 0
    elif sel == "selectTabViewItemWithIdentifier:":
        x = next((i for i in t.items if tab_item(R, i).identifier and x and _equal(R, tab_item(R, i).identifier, x)), 0)
    elif sel.startswith("take"):
        i = R.send(x, "indexOfSelectedItem" if R.responds(x, "indexOfSelectedItem") else
                   "selectedSegment" if R.responds(x, "selectedSegment") else "tag")
        x = t.items[i] if i < len(t.items) else 0
    if x:
        select_tab(R, obj, x)


@method("NSTabView", "selectFirstTabViewItem:", "selectLastTabViewItem:", "selectNextTabViewItem:",
        "selectPreviousTabViewItem:")
def _tabs_step(R, obj, sel):
    t = tabs(R, obj)
    if not t.items:
        return
    now = t.items.index(t.selected) if t.selected in t.items else 0
    i = {"F": 0, "L": len(t.items) - 1, "N": min(now + 1, len(t.items) - 1), "P": max(now - 1, 0)}[sel[6]]
    select_tab(R, obj, t.items[i])


@method("NSTabView", "indexOfTabViewItem:", "indexOfTabViewItemWithIdentifier:")
def _tabs_index(R, obj, sel):
    from .foundation_collections import _equal

    t, x = tabs(R, obj), R.x(2)
    if sel == "indexOfTabViewItem:":
        return R.ret(t.items.index(x) if x in t.items else NOT_FOUND)
    R.ret(next((n for n, i in enumerate(t.items) if tab_item(R, i).identifier and x and
                _equal(R, tab_item(R, i).identifier, x)), NOT_FOUND))


@method("NSTabView", "tabViewItemAtIndex:")
def _tabs_at(R, obj, sel):
    items = tabs(R, obj).items
    R.ret(items[R.x(2)] if R.x(2) < len(items) else 0)


@method("NSTabView", "tabViewItemAtPoint:")
def _tabs_at_point(R, obj, sel):
    R.ret(_tab_at(R, obj, R.d(0), R.d(1)))


@method("NSTabView", "resizeSubviewsWithOldSize:")
def _tabs_resize(R, obj, sel):
    t = tabs(R, obj)
    if t.selected and tab_item(R, t.selected).view:
        _place(R, tab_item(R, t.selected).view, content_rect(R, obj))


def tab_rects(R: Runtime, obj: int):
    """[(item, label, rectangle)] of the tabs, side by side in the middle of their edge."""
    t = tabs(R, obj)
    if t.type not in (TOP, BOTTOM) or not t.items:
        return []
    w, h = view(R, obj).frame[2:]
    labels = [py_str(R, tab_item(R, i).label) if tab_item(R, i).label else "" for i in t.items]
    widths = [gui(R).text_width(s, (13.0, False)) + 24.0 for s in labels]
    if sum(widths) > w - 20:
        widths = [x * (w - 20) / sum(widths) for x in widths]
    x, y = round((w - sum(widths)) / 2), 5.0 if t.type == TOP else h - 27.0
    out = []
    for item, label, width in zip(t.items, labels, widths):
        out.append((item, label, (x, y, width, 22.0)))
        x += width
    return out


def _tab_at(R: Runtime, obj: int, x: float, y: float) -> int:
    return next((i for i, _l, (a, b, w, h) in tab_rects(R, obj) if a <= x < a + w and b <= y < b + h), 0)


@method("NSTabView", "mouseDown:")
def _tabs_mouse(R, obj, sel):
    from .appkit_events import _info

    event = R.x(2)
    item = _tab_at(R, obj, *from_window(R, obj, *_info(R, event)["location"]))
    if item:
        select_tab(R, obj, item)
    else:
        R.send(obj, "mouseDown:", event, cls=R.host("NSView"))


def _draw_tabs(R: Runtime, v, p) -> None:
    from .gui.draw import BORDER, WHITE, text_in

    t = tabs(R, v.obj)
    w, h = v.frame[2:]
    if t.type != NOTHING:
        box = {TOP: (7, 16, w - 14, h - 23), BOTTOM: (7, 7, w - 14, h - 23), BEZEL: (7, 4, w - 14, h - 11),
               LINE: (0, 0, w, h)}.get(t.type, (7, 7, w - 14, h - 14))
        radius = 0 if t.type == LINE else 5
        if t.type != LINE:
            p.round_rect(box, radius, radius, (0.9, 0.9, 0.9, 1.0), True, 1)
        p.round_rect(box, radius, radius, (0.82, 0.82, 0.82, 1.0), False, 1)
    rects = tab_rects(R, v.obj)
    if not rects:
        return
    x0, y0 = rects[0][2][:2]
    whole = (x0, y0, sum(r[2] for _i, _l, r in rects), 22.0)
    p.round_rect(whole, 5, 5, WHITE, True, 1)
    p.round_rect(whole, 5, 5, BORDER, False, 1)
    b = gui(R)
    for n, (item, label, r) in enumerate(rects):
        chosen = item == t.selected
        if chosen:
            p.round_rect((r[0] + 1, r[1] + 1, r[2] - 2, r[3] - 2), 4, 4, (0.05, 0.48, 1.0, 1.0), True, 1)
        elif n and rects[n - 1][0] != t.selected:
            p.polyline([(r[0], r[1] + 4), (r[0], r[1] + 17)], (0.82, 0.82, 0.82, 1), 1, False)
        text_in(b, p, (r[0] + 4, r[1], r[2] - 8, r[3]), label, (13.0, False), WHITE if chosen else (0, 0, 0, .85),
                align=1, ellipsis=True)


@method("NSTabViewItem", "init", "initWithIdentifier:")
def _ti_init(R, obj, sel):
    tab_item(R, obj).identifier = R.x(2) if sel != "init" else 0
    R.ret(obj)


@method("NSTabViewItem", "initWithCoder:")
def _ti_coder(R, obj, sel):
    a, load = _coder(R, R.x(2))
    it = tab_item(R, obj)
    for key, attr in (("NSIdentifier", "identifier"), ("NSLabel", "label"), ("NSView", "view"), ("NSColor", "color"),
                      ("NSTabViewItemImage", "image"), ("NSImage", "image"), ("NSToolTip", "tool_tip")):
        if isinstance(a.get(key), ObjectRef):
            setattr(it, attr, load.value(a.get(key)))
    if it.view:
        view(R, it.view).placed = True
    R.ret(obj)


@classmethod_("NSTabViewItem", "tabViewItemWithViewController:")
def _ti_with(R, cls, sel):
    controller = R.x(2)
    obj = R.send(R.send(cls, "alloc"), "init")
    it = tab_item(R, obj)
    it.controller = controller
    it.label = R.send(controller, "title")
    R.ret(obj)


for _key, _attr in (("identifier", "identifier"), ("label", "label"), ("view", "view"), ("viewController", "controller"),
                    ("image", "image"), ("toolTip", "tool_tip"), ("initialFirstResponder", "first_responder"),
                    ("color", "color")):
    def _ti_get(R, obj, sel, _a=_attr):
        if _a == "label" and not tab_item(R, obj).label:      # a controller's title stands in
            controller = tab_item(R, obj).controller
            return R.ret((R.send(controller, "title") if controller else 0) or new_string(R, ""))
        R.ret(_item_view(R, obj) if _a == "view" else getattr(tab_item(R, obj), _a))

    def _ti_set(R, obj, sel, _a=_attr):
        it, new = tab_item(R, obj), R.x(2)
        old = it.view
        setattr(it, _a, R.send(new, "copy") if _a == "label" and new else new)
        if not it.tab_view:
            return
        if _a in ("view", "controller") and tabs(R, it.tab_view).selected == obj:
            if old and old != new and view(R, old).superview == it.tab_view:
                R.send(old, "removeFromSuperview")
            show_tab(R, it.tab_view)
        appkit._changed(R, view(R, it.tab_view))
    method("NSTabViewItem", _key)(_ti_get)
    method("NSTabViewItem", f"set{_key[0].upper()}{_key[1:]}:")(_ti_set)


@method("NSTabViewItem", "tabView")
def _ti_tabs(R, obj, sel):
    R.ret(tab_item(R, obj).tab_view)


@method("NSTabViewItem", "tabState")
def _ti_state(R, obj, sel):
    t = tab_item(R, obj).tab_view
    R.ret(0 if t and tabs(R, t).selected == obj else 1)


# ======================================================================= NSTabViewController

@method("NSTabViewController", "tabView")
def _tvc_tabs(R, obj, sel):
    tv = R.state.get(("tabs-of", obj))
    if not tv:
        tv = R.send(R.send(R.host("NSTabView").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 500.0, 300.0))
        R.state[("tabs-of", obj)] = tv
        R.send(tv, "setDelegate:", obj)
    R.ret(tv)


@method("NSTabViewController", "setTabView:")
def _tvc_set_tabs(R, obj, sel):
    R.state[("tabs-of", obj)] = R.x(2)


@method("NSTabViewController", "initWithCoder:")
def _tvc_coder(R, obj, sel):
    a, load = _coder(R, R.x(2))
    obj = R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSViewController")) or obj
    if isinstance(a.get("NSTabView"), ObjectRef):
        tv = load.value(a.get("NSTabView"))
        R.state[("tabs-of", obj)] = tv
        if not tabs(R, tv).delegate:
            tabs(R, tv).delegate = obj
    R.state.setdefault(("props", obj), {})["tabStyle"] = (int(a.get("NSViewControllerTabStyle") or 0), 0.0)
    # the tabs get their controllers when the nib's connections are made: they join the tab view later
    held = a.get("privateRelationshipSegueTrackingItems")
    R.state[("waiting-tabs", obj)] = [i for i in load.items(held) if i] if held is not None else []
    R.ret(obj)


def _tabs_ready(R: Runtime, obj: int) -> None:
    waiting = R.state.pop(("waiting-tabs", obj), None)
    if waiting:
        R.send(obj, "setTabStyle:", bag_value(R, obj, "tabStyle"))
        for item in waiting:                              # (a connection of the nib may have added them)
            if item not in tabs(R, R.send(obj, "tabView")).items:
                R.send(obj, "addTabViewItem:", item)


@method("NSTabViewController", "loadView")
def _tvc_load(R, obj, sel):
    _tabs_ready(R, obj)
    R.send(obj, "setView:", R.send(obj, "tabView"))
    chosen = tabs(R, R.send(obj, "tabView")).selected
    if chosen:                                            # its size is the controller's, for the window
        show_tab(R, R.send(obj, "tabView"))
        _tab_shown(R, obj, chosen)


def _tab_shown(R: Runtime, obj: int, item: int) -> None:
    """The window is named after the tab, and with the tabs in the toolbar takes the size of what it shows."""
    it = tab_item(R, item)
    if it.controller and bag_value(R, obj, "canPropagateSelectedChildViewControllerTitle", 1) & 0xFF:
        title = R.send(it.controller, "title")            # (the window's title is often bound to this)
        if title:
            R.send(obj, "setTitle:", title)
    if bag_value(R, obj, "tabStyle") != 2:
        return
    tv = R.send(obj, "tabView")
    label = R.send(item, "label")
    size = R.state.get(("preferred-size", it.controller)) if it.controller else None
    if size is None and it.view:
        from .autolayout import allowed_size

        size = allowed_size(R, it.view, *R.state.get(("tab-drawn", it.view), view(R, it.view).frame[2:]))
    win = view(R, tv).window
    if size and size[0] >= 1 and size[1] >= 1:
        if win:
            x, y, _w, h = appkit.window(R, win).frame
            R.send(win, "setFrame:display:", 1, fargs=(x, y + h - size[1], *size))
        else:
            R.state[("preferred-size", obj)] = size
    if win and label:
        R.send(win, "setTitle:", label)
        bar = R.send(win, "toolbar")
        if bar and it.identifier:
            R.send(bar, "setSelectedItemIdentifier:", _tab_ident(R, item))


def _tab_ident(R: Runtime, item: int) -> int:
    ident = tab_item(R, item).identifier
    return ident if ident and R.is_kind(ident, "NSString") and py_str(R, ident) else new_string(R, f"tab-{item:x}")


def tabs_in_toolbar(R: Runtime, obj: int, win: int) -> None:
    """The window of a tab view controller whose tabs are toolbar items."""
    if bag_value(R, obj, "tabStyle") != 2 or R.send(win, "toolbar"):
        return
    bar = R.send(R.send(R.host("NSToolbar").addr, "alloc"), "initWithIdentifier:", new_string(R, "tabs"))
    R.send(bar, "setDelegate:", obj)
    R.send(bar, "setDisplayMode:", 1)
    R.send(win, "setToolbar:", bar)
    chosen = tabs(R, R.send(obj, "tabView")).selected
    if chosen:
        R.send(bar, "setSelectedItemIdentifier:", _tab_ident(R, chosen))
        R.send(win, "setTitle:", R.send(chosen, "label"))


@method("NSTabViewController", "toolbarDefaultItemIdentifiers:", "toolbarAllowedItemIdentifiers:",
        "toolbarSelectableItemIdentifiers:")
def _tvc_idents(R, obj, sel):
    R.ret(new_array(R, [_tab_ident(R, i) for i in tabs(R, R.send(obj, "tabView")).items]))


@method("NSTabViewController", "toolbar:itemForItemIdentifier:willBeInsertedIntoToolbar:")
def _tvc_tool(R, obj, sel):
    wanted = py_str(R, R.x(3))
    for i in tabs(R, R.send(obj, "tabView")).items:
        if py_str(R, _tab_ident(R, i)) == wanted:
            item = R.send(R.send(R.host("NSToolbarItem").addr, "alloc"), "initWithItemIdentifier:", _tab_ident(R, i))
            R.send(item, "setLabel:", R.send(i, "label"))
            R.send(item, "setImage:", tab_item(R, i).image)
            R.send(item, "setTarget:", obj)
            R.send(item, "setAction:", R.sel("chooseTab:"))
            return R.ret(item)
    R.ret(0)


@method("NSTabViewController", "chooseTab:")
def _tvc_choose(R, obj, sel):
    wanted = py_str(R, R.send(R.x(2), "itemIdentifier"))
    tv = R.send(obj, "tabView")
    for i in tabs(R, tv).items:
        if py_str(R, _tab_ident(R, i)) == wanted:
            select_tab(R, tv, i)


@method("NSTabViewController", "tabViewItems", "selectedTabViewItemIndex", "tabStyle")
def _tvc_get(R, obj, sel):
    t = tabs(R, R.send(obj, "tabView"))
    if sel == "tabViewItems":
        return R.ret(new_array(R, list(t.items)))
    if sel == "tabStyle":
        return R.ret(bag_value(R, obj, "tabStyle"))
    R.ret(t.items.index(t.selected) if t.selected in t.items else 0xFFFFFFFFFFFFFFFF)


@method("NSTabViewController", "setTabStyle:")
def _tvc_set_style(R, obj, sel):
    style = R.x(2)
    R.state.setdefault(("props", obj), {})["tabStyle"] = (style, 0.0)
    # 0: segments on top, 1: at the bottom, 2: in the toolbar, -1: none
    R.send(R.send(obj, "tabView"), "setTabViewType:", {0: TOP, 1: BOTTOM}.get(style, NOTHING))


@method("NSTabViewController", "setSelectedTabViewItemIndex:")
def _tvc_select(R, obj, sel):
    R.send(R.send(obj, "tabView"), "selectTabViewItemAtIndex:", R.x(2))


@method("NSTabViewController", "addTabViewItem:", "insertTabViewItem:atIndex:", "removeTabViewItem:")
def _tvc_items(R, obj, sel):
    item, args = R.x(2), (R.x(2),) + ((R.x(3),) if "atIndex:" in sel else ())
    controller = tab_item(R, item).controller
    if controller:
        if sel.startswith("remove"):
            R.send(controller, "removeFromParentViewController")
        else:
            R.send(obj, "addChildViewController:", controller)
    R.send(R.send(obj, "tabView"), sel, *args)


@method("NSTabViewController", "setTabViewItems:")
def _tvc_set_items(R, obj, sel):
    for i in _items(R, R.x(2)):
        R.send(obj, "addTabViewItem:", i)


@method("NSTabViewController", "tabViewItemForViewController:")
def _tvc_item_for(R, obj, sel):
    items = tabs(R, R.send(obj, "tabView")).items
    R.ret(next((i for i in items if tab_item(R, i).controller == R.x(2)), 0))


@method("NSTabViewController", "tabView:willSelectTabViewItem:", "tabView:didSelectTabViewItem:")
def _tvc_told(R, obj, sel):
    if sel == "tabView:didSelectTabViewItem:" and R.x(3) and view(R, R.x(2)).window:
        _tab_shown(R, obj, R.x(3))


@method("NSTabViewController", "tabView:shouldSelectTabViewItem:")
def _tvc_may(R, obj, sel):
    R.ret(1)


# ======================================================================= view controllers inside others

def _children(R: Runtime, obj: int) -> List[int]:
    return R.state.setdefault(("child-controllers", obj), [])


@method("NSViewController", "childViewControllers", "parentViewController")
def _vc_children(R, obj, sel):
    R.ret(new_array(R, list(_children(R, obj))) if sel.startswith("child") else
          R.state.get(("parent-controller", obj), 0))


@method("NSViewController", "addChildViewController:")
def _vc_add_child(R, obj, sel):
    R.send(obj, "insertChildViewController:atIndex:", R.x(2), len(_children(R, obj)))


@method("NSViewController", "insertChildViewController:atIndex:")
def _vc_insert_child(R, obj, sel):
    child, index = R.x(2), R.x(3)
    old = R.state.get(("parent-controller", child))
    if old and child in _children(R, old):
        _children(R, old).remove(child)
    _children(R, obj).insert(min(index, len(_children(R, obj))), child)
    R.state[("parent-controller", child)] = obj


@method("NSViewController", "removeChildViewControllerAtIndex:")
def _vc_remove_child(R, obj, sel):
    children = _children(R, obj)
    if R.x(2) < len(children):
        R.state.pop(("parent-controller", children.pop(R.x(2))), None)


@method("NSViewController", "removeFromParentViewController")
def _vc_remove(R, obj, sel):
    parent = R.state.get(("parent-controller", obj))
    if parent and obj in _children(R, parent):
        R.send(parent, "removeChildViewControllerAtIndex:", _children(R, parent).index(obj))


@method("NSViewController", "setChildViewControllers:")
def _vc_set_children(R, obj, sel):
    new = _items(R, R.x(2))
    for c in list(_children(R, obj)):
        R.send(c, "removeFromParentViewController")
    for c in new:
        R.send(obj, "addChildViewController:", c)


# ======================================================================= NSBox

PRIMARY, SEPARATOR, CUSTOM = 0, 2, 4                      # NSBoxType (3: the old style)


class BoxState:
    def __init__(self):
        self.type, self.border, self.title_position = PRIMARY, 1, 2
        self.title, self.title_font = "Title", (11.0, False)
        self.content = 0
        self.transparent = False
        self.fill = self.border_color = 0
        self.radius, self.border_width = 0.0, 1.0
        self.margins = (5.0, 5.0)


def box(R: Runtime, obj: int) -> BoxState:
    b = R.state.get(("box", obj))
    if b is None:
        b = R.state[("box", obj)] = BoxState()
        view(R, obj).kind = "box"
    return b


def _title_height(b: BoxState) -> float:
    return round(b.title_font[0] * 1.2) + 2.0 if b.title and b.title_position and \
        b.type not in (SEPARATOR, CUSTOM) else 0.0


def _box_inside(R: Runtime, obj: int) -> Rect:
    b = box(R, obj)
    w, h = view(R, obj).frame[2:]
    edge = 0.0 if b.transparent or b.type == CUSTOM and not b.border else b.border_width
    mx, my = b.margins if b.type != CUSTOM else (b.margins[0], b.margins[1])
    top = _title_height(b)
    return (mx + edge, my + edge, max(0.0, w - 2 * (mx + edge)), max(0.0, h - top - 2 * (my + edge)))


@method("NSBox", "initWithFrame:", "initWithCoder:")
def _box_init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    box(R, obj)
    obj = _init_view(R, obj, sel)
    b = box(R, obj)
    if not coder:
        b.content = R.send(R.send(R.host("NSView").addr, "alloc"), "initWithFrame:", fargs=_box_inside(R, obj))
        view(R, b.content).autoresizing = 18
        view(R, b.content).placed = True
        R.send(obj, "addSubview:", b.content)
        return R.ret(obj)
    a, load = _coder(R, coder)
    b.type, b.border = int(a.get("NSBoxType") or 0), int(a.get("NSBorderType") or 0)
    b.title_position, b.transparent = int(a.get("NSTitlePosition") or 0), bool(a.get("NSTransparent"))
    b.title = ""
    if isinstance(a.get("NSTitleCell"), ObjectRef):
        cell = load.value(a.get("NSTitleCell"))
        st = R.state.get(cell) or {}
        b.title, b.title_font = st.get("text", ""), st.get("font", b.title_font)
        R.state.setdefault(("props", obj), {})["titleCell"] = (cell, 0.0)
    offsets = [float(x) for x in load.text(a.get("NSOffsets")).strip("{}").split(",")] if \
        isinstance(a.get("NSOffsets"), ObjectRef) else [5.0, 5.0]
    b.margins = (offsets[0], offsets[-1])
    if isinstance(a.get("NSContentView"), ObjectRef):
        b.content = load.value(a.get("NSContentView"))
        view(R, b.content).placed = view(R, b.content).translates
    for key, attr in (("NSFillColor2", "fill"), ("NSBorderColor2", "border_color")):
        if isinstance(a.get(key), ObjectRef):
            setattr(b, attr, load.value(a.get(key)))
    if isinstance(a.get("NSCornerRadius2"), (int, float)):
        b.radius = float(a.get("NSCornerRadius2"))
    width = a.get("NSBorderWidth2")
    b.border_width = R.send(load.value(width), "doubleValue", float_result=True) if isinstance(width, ObjectRef) else \
        float(width) if isinstance(width, (int, float)) else 1.0
    R.ret(obj)


@method("NSBox", "contentView", "title", "titleFont", "titleCell", "boxType", "borderType", "titlePosition",
        "isTransparent", "fillColor", "borderColor")
def _box_get(R, obj, sel):
    b = box(R, obj)
    if sel == "title":
        return R.ret(new_string(R, b.title))
    if sel == "titleFont":
        return R.ret(make_font(R, *b.title_font))
    if sel == "fillColor" and not b.fill:
        return R.ret(appkit._color(R, (0.0, 0.0, 0.0, 0.0)))
    if sel == "borderColor" and not b.border_color:
        return R.ret(appkit._color(R, (0.0, 0.0, 0.0, 0.42)))
    R.ret(int({"contentView": b.content, "boxType": b.type, "borderType": b.border, "titlePosition": b.title_position,
               "isTransparent": b.transparent, "fillColor": b.fill, "borderColor": b.border_color}.get(
                   sel, bag_value(R, obj, sel))))


@method("NSBox", "cornerRadius", "borderWidth")
def _box_numbers(R, obj, sel):
    b = box(R, obj)
    R.ret_d(b.radius if sel == "cornerRadius" else b.border_width)


@method("NSBox", "contentViewMargins")
def _box_margins(R, obj, sel):
    R.ret_d(*box(R, obj).margins)


@method("NSBox", "borderRect", "titleRect")
def _box_rects(R, obj, sel):
    b = box(R, obj)
    w, h = view(R, obj).frame[2:]
    top = _title_height(b)
    R.ret_d(*((0.0, 0.0, w, h - top) if sel == "borderRect" else (7.0, h - top, max(0.0, w - 14.0), top)))


@method("NSBox", "setCornerRadius:", "setBorderWidth:", "setContentViewMargins:")
def _box_set_numbers(R, obj, sel):
    b = box(R, obj)
    if sel == "setCornerRadius:":
        b.radius = R.d(0)
    elif sel == "setBorderWidth:":
        b.border_width = R.d(0)
    else:
        b.margins = (R.d(0), R.d(1))
        _box_fit(R, obj)
    appkit._changed(R, view(R, obj))


@method("NSBox", "setTitle:", "setTitleFont:", "setBoxType:", "setBorderType:", "setTitlePosition:", "setTransparent:",
        "setFillColor:", "setBorderColor:")
def _box_set(R, obj, sel):
    b, x = box(R, obj), R.x(2)
    if sel == "setTitle:":
        b.title = py_str(R, x) if x else ""
    elif sel == "setTitleFont:":
        b.title_font = R.state.get(x, b.title_font)
    elif sel == "setTransparent:":
        b.transparent = bool(x & 0xFF)
    else:
        setattr(b, {"setBoxType:": "type", "setBorderType:": "border", "setTitlePosition:": "title_position",
                    "setFillColor:": "fill", "setBorderColor:": "border_color"}[sel], x)
    appkit._changed(R, view(R, obj))


def _box_fit(R: Runtime, obj: int) -> None:
    b = box(R, obj)
    if b.content and view(R, b.content).translates and b.type != SEPARATOR:
        _place(R, b.content, _box_inside(R, obj))


@method("NSBox", "setContentView:")
def _box_set_content(R, obj, sel):
    b, new = box(R, obj), R.x(2)
    if b.content and b.content != new and view(R, b.content).superview == obj:
        R.send(b.content, "removeFromSuperview")
    b.content = new
    if new:
        R.send(obj, "addSubview:", new)
        view(R, new).autoresizing = 18
        _box_fit(R, obj)


@method("NSBox", "sizeToFit")
def _box_size_to_fit(R, obj, sel):
    b = box(R, obj)
    if not b.content:
        return
    held = [view(R, s).frame for s in view(R, b.content).subviews]
    x, y, w, h = view(R, b.content).frame
    if held:
        w, h = max(f[0] + f[2] for f in held), max(f[1] + f[3] for f in held)
    _x, _y, iw, ih = _box_inside(R, obj)
    fx, fy, fw, fh = view(R, obj).frame
    R.send(obj, "setFrame:", fargs=(fx, fy, fw - iw + w, fh - ih + h))


@method("NSBox", "setFrameFromContentFrame:")
def _box_frame_from(R, obj, sel):
    x, y, w, h = (R.d(i) for i in range(4))
    ix, iy, iw, ih = _box_inside(R, obj)
    fw, fh = view(R, obj).frame[2:]
    R.send(obj, "setFrame:", fargs=(x - ix, y - iy, w + fw - iw, h + fh - ih))


def _draw_box(R: Runtime, v, p) -> None:
    from .gui.draw import text_in

    b = box(R, v.obj)
    w, h = v.frame[2:]

    def rgba(obj, default):
        c = R.state.get(obj) if obj else None
        return c if isinstance(c, tuple) and len(c) == 4 else default
    if b.type == SEPARATOR:
        color = (0.8, 0.8, 0.8, 1.0)
        p.fill_rect((0.0, h / 2 - 0.5, w, 1.0) if w >= h else (w / 2 - 0.5, 0.0, 1.0, h), color)
        return
    top = _title_height(b)
    if not b.transparent:
        if b.type == CUSTOM:
            frame = (0.0, top, w, h - top)
            fill, line = rgba(b.fill, None), rgba(b.border_color, (0.0, 0.0, 0.0, 0.42))
            inset = b.border_width / 2 if b.border else 0.0
            frame = (inset, top + inset, max(0.0, w - 2 * inset), max(0.0, h - top - 2 * inset))
            if fill and fill[3]:
                if b.radius:
                    p.round_rect(frame, b.radius, b.radius, fill, True, 1)
                else:
                    p.fill_rect((0.0, top, w, h - top), fill)
            if b.border and b.border_width:
                p.round_rect(frame, b.radius, b.radius, line, False, b.border_width)
        elif b.border:
            frame = (0.5, top + 0.5, w - 1, h - top - 1)
            p.round_rect(frame, 5, 5, (0.9, 0.9, 0.9, 1.0), True, 1)
            p.round_rect(frame, 5, 5, (0.83, 0.83, 0.83, 1.0), False, 1)
    if top:
        text_in(gui(R), p, (7.0, 0.0, max(0.0, w - 14), top), b.title, b.title_font, (0.0, 0.0, 0.0, 0.85), ellipsis=True)


appkit.HOST_DRAW.update({"split": _draw_split, "tabs": _draw_tabs, "box": _draw_box})


def _hook_frames(R: Runtime, v, old) -> None:
    if v.kind == "box" and v.frame[2:] != tuple(old[2:]):
        b = R.state.get(("box", v.obj))
        if b is not None and b.content and getattr(view(R, b.content), "placed", False):
            x, y, w, h = view(R, b.content).frame
            _place(R, b.content, (x, y, max(0.0, w + v.frame[2] - old[2]), max(0.0, h + v.frame[3] - old[3])))


FRAME_HOOKS.append(_hook_frames)


@method("NSSplitView", "hitTest:")
def _split_hit(R, obj, sel):
    """A thin divider is easier to grab than to see: points beside it are the split view's."""
    v = view(R, obj)
    x, y = R.d(0), R.d(1)
    if not v.hidden and v.superview:
        fx, fy, fw, fh = v.frame
        lx, ly = x - fx, y - fy
        if not view(R, v.superview).flipped:
            ly = fh - ly
        if 0 <= lx < fw and 0 <= ly < fh and _divider_at(R, obj, lx, ly) >= 0:
            return R.ret(obj)
    R.ret(R.send(obj, "hitTest:", cls=R.host("NSView"), fargs=(x, y)))

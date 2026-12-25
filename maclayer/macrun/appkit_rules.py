"""NSRuleEditor: rows of choices ("Name" "contains" [text]) that a delegate describes as a tree of
criteria. Each row walks the tree from the top: at every level the user picks one of the children, and
what is shown for it is a pop-up menu, a text, or a view of the program's."""

from __future__ import annotations

from typing import List, Optional

from . import appkit
from .appkit import view
from .appkit_extras import APPKIT_MODULES, bag_value
from .foundation import new_array, new_string, post_notification, py_str
from .foundation_collections import _equal, _indexes, _items, new_index_set
from .nibarchive import ObjectRef
from .objc import Runtime, host_class, method

APPKIT_MODULES.add("appkit_rules")
SIMPLE, COMPOUND = 0, 1                                   # NSRuleEditorRowType
SINGLE, LIST, COMPOUND_MODE, SIMPLE_MODE = 0, 1, 2, 3     # NSRuleEditorNestingMode
NOT_FOUND = 0x7FFFFFFFFFFFFFFF
NONE = 0xFFFFFFFFFFFFFFFF

host_class("NSRuleEditor", "NSControl")
host_class("NSPredicateEditor", "NSRuleEditor")
host_class("NSRuleEditorButtons", "NSObject")             # the target of the rows' own controls


class Row:
    def __init__(self, kind: int = SIMPLE, parent: Optional["Row"] = None):
        self.kind, self.parent = kind, parent
        self.criteria: List[int] = []
        self.values: List[int] = []
        self.prototype = self.template = 0                # a predicate editor's: the template and this row's copy
        self.parts_of: List[int] = []                     # the copy's views

    def depth(self) -> int:
        return self.parent.depth() + 1 if self.parent else 0


class Rules:
    def __init__(self):
        self.rows: List[Row] = []
        self.delegate = 0
        self.height = 25.0
        self.editable = True
        self.nesting = COMPOUND_MODE
        self.may_empty = True
        self.selected: set = set()
        self.formatting = 0
        self.buttons = 0


def rules(R: Runtime, obj: int) -> Rules:
    r = R.state.get(("rules", obj))
    if r is None:
        r = R.state[("rules", obj)] = Rules()
        v = view(R, obj)
        v.kind, v.flipped = "rules", True
    return r


def _signed(n: int) -> int:
    return n - (1 << 64) if n >> 63 else n


# ======================================================================= the delegate's tree

def _children(R: Runtime, obj: int, criterion: int, kind: int) -> List[int]:
    d = rules(R, obj).delegate
    if not d:
        return []
    n = _signed(R.send(d, "ruleEditor:numberOfChildrenForCriterion:withRowType:", obj, criterion, kind))
    return [R.send(d, "ruleEditor:child:forCriterion:withRowType:", obj, i, criterion, kind) for i in range(n)]


def _value(R: Runtime, obj: int, criterion: int, index: int) -> int:
    return R.send(rules(R, obj).delegate, "ruleEditor:displayValueForCriterion:inRow:", obj, criterion, index)


def fill_row(R: Runtime, obj: int, row: Row, index: int, keep: int = 0, choice: int = 0) -> None:
    """Walk the tree for a row: the first `keep` levels stay, then `choice`, then what was chosen before
    where it still is among the children, else the first."""
    from .appkit_predicates import fill_template_row

    if fill_template_row(R, obj, row):
        return
    old, old_values = row.criteria, row.values
    row.criteria, row.values = old[:keep], old_values[:keep]
    at = row.criteria[-1] if row.criteria else 0
    while len(row.criteria) < 40:
        children = _children(R, obj, at, row.kind)
        if not children:
            break
        n = len(row.criteria)
        same = next((c for c in children if n < len(old) and _equal(R, c, old[n])), 0) if not choice else 0
        at = choice or same or children[0]
        choice = 0
        row.criteria.append(at)
        row.values.append(old_values[n] if same and n < len(old_values) else _value(R, obj, at, index))


# ======================================================================= showing the rows

def _title(R: Runtime, value: int) -> str:
    if R.is_kind(value, "NSMenuItem"):
        return py_str(R, R.send(value, "title"))
    return py_str(R, value) if R.is_kind(value, "NSString") else ""


def show(R: Runtime, obj: int) -> None:
    """Make the rows' controls again and lay them out from the top."""
    from .appkit_predicates import alternatives

    r = rules(R, obj)
    keep = {v for row in r.rows for v in row.values if R.is_kind(v, "NSView")}
    for sub in list(view(R, obj).subviews):
        if sub in R.state.get(("rule-parts", obj), ()):
            R.send(sub, "removeFromSuperview")
    parts: set = set()
    if not r.buttons:
        r.buttons = R.alloc(R.host("NSRuleEditorButtons"))
        R.state[("rules-of", r.buttons)] = obj
    width = view(R, obj).frame[2]

    def put(v: int, x: float, y: float, w: float, h: float) -> None:
        R.send(obj, "addSubview:", v)
        view(R, v).translates = True
        R.send(v, "setFrame:", fargs=(x, y + (r.height - h) / 2, w, h))
        parts.add(v)

    def control(cls: str, tag, action: str) -> int:
        c = R.send(R.send(R.host(cls).addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 20.0, 20.0))
        R.state[("rule-part", c)] = tag
        R.send(c, "setTarget:", r.buttons)
        R.send(c, "setAction:", R.sel(action))
        return c
    for i, row in enumerate(r.rows):
        x, y = 8.0 + 20.0 * row.depth(), i * r.height
        for level, v in enumerate(row.parts_of):          # a predicate editor's row: its template's views
            f, options = view(R, v).frame, []
            if R.is_kind(v, "NSPopUpButton"):
                options = alternatives(R, obj, row, level)
            if len(options) > 1:
                pop = control("NSPopUpButton", (i, level, options), "choose:")
                R.send(pop, "addItemsWithTitles:", new_array(R, [new_string(R, o[0]) for o in options]))
                titles, now = [o[0] for o in options], py_str(R, R.send(v, "titleOfSelectedItem") or new_string(R, ""))
                R.send(pop, "selectItemAtIndex:", titles.index(now) if now in titles else 0)
                R.send(pop, "setEnabled:", int(r.editable))
                w = appkit.gui(R).text_width(now, (13.0, False)) + 38.0
                put(pop, x, y, w, 21.0)
            elif R.is_kind(v, "NSPopUpButton") and R.send(v, "numberOfItems") == 1:
                title = py_str(R, R.send(v, "titleOfSelectedItem") or new_string(R, ""))
                label = R.send(R.host("NSTextField").addr, "labelWithString:", new_string(R, title))
                w = appkit.gui(R).text_width(title, (13.0, False)) + 6.0
                put(label, x, y, w, 17.0)
            else:
                w = f[2] or 100.0
                if view(R, v).kind == "field":            # a value to type takes what room there is
                    w = max(40.0, min(260.0, width - x - 60))
                R.state[("rule-part", v)] = (i, level, [])
                if not view(R, v).target:
                    R.send(v, "setTarget:", r.buttons)
                    R.send(v, "setAction:", R.sel("edited:"))
                put(v, x, y, w, min(f[3] or 21.0, r.height))
            x += w + 6
        for level, value in enumerate(row.values):
            if value in keep:
                f = view(R, value).frame
                put(value, x, y, f[2], min(f[3], r.height) or r.height - 6)
                x += f[2] + 6
                continue
            above = row.criteria[level - 1] if level else 0
            others = _children(R, obj, above, row.kind)
            titles = [_title(R, value if _equal(R, c, row.criteria[level]) else _value(R, obj, c, i)) for c in others] \
                if len(others) > 1 else []
            if any(titles):
                pop = control("NSPopUpButton", (i, level, others), "choose:")
                R.send(pop, "addItemsWithTitles:", new_array(R, [new_string(R, t) for t in titles]))
                now = next((n for n, c in enumerate(others) if _equal(R, c, row.criteria[level])), 0)
                R.send(pop, "selectItemAtIndex:", now)
                R.send(pop, "setEnabled:", int(r.editable))
                w = appkit.gui(R).text_width(titles[now], (13.0, False)) + 38.0
                put(pop, x, y, w, 21.0)
            else:
                label = R.send(R.host("NSTextField").addr, "labelWithString:", new_string(R, _title(R, value)))
                w = appkit.gui(R).text_width(_title(R, value), (13.0, False)) + 6.0
                put(label, x, y, w, 17.0)
            x += w + 6
        if r.editable:
            for title, action, at in (("−", "remove:", width - 52), ("+", "add:", width - 28)):
                b = control("NSButton", (i, 0, []), action)
                R.send(b, "setTitle:", new_string(R, title))
                R.send(b, "setBordered:", 0)
                if action == "remove:" and len(r.rows) == 1 and not r.may_empty:
                    R.send(b, "setEnabled:", 0)
                put(b, max(x, at), y, 20.0, 20.0)
    R.state[("rule-parts", obj)] = parts
    appkit._changed(R, view(R, obj))


def rows_changed(R: Runtime, obj: int, by_user: bool = False) -> None:
    show(R, obj)
    r = rules(R, obj)
    if r.delegate and R.responds(r.delegate, "ruleEditorRowsDidChange:"):
        from .foundation import new_notification

        R.send(r.delegate, "ruleEditorRowsDidChange:",
               new_notification(R, "NSRuleEditorRowsDidChangeNotification", obj))
    post_notification(R, "NSRuleEditorRowsDidChangeNotification", obj)
    if by_user:
        _act(R, obj)


def _act(R: Runtime, obj: int) -> None:
    v = view(R, obj)
    if v.action:
        appkit.perform_action(R, v.action, v.target, obj)


def _subrows(r: Rules, row: Optional[Row], deep: bool = False) -> List[int]:
    out = []
    for i, other in enumerate(r.rows):
        up = other.parent
        while deep and up is not None and up is not row:
            up = up.parent
        if up is row and (row is not None or other.parent is None):
            out.append(i)
    return out


def remove_rows(R: Runtime, obj: int, indexes, subrows: bool = True, by_user: bool = False) -> None:
    r = rules(R, obj)
    gone = {i for i in indexes if i < len(r.rows)}
    if subrows:
        for i in list(gone):
            gone |= set(_subrows(r, r.rows[i], deep=True))
    dead = [r.rows[i] for i in gone]
    for row in r.rows:
        while any(row.parent is d for d in dead):         # rows inside one that goes move up
            row.parent = row.parent.parent
    r.rows = [row for i, row in enumerate(r.rows) if i not in gone]
    r.selected = set()
    rows_changed(R, obj, by_user)


def insert_row(R: Runtime, obj: int, index: int, kind: int, parent: int, by_user: bool = False) -> None:
    r = rules(R, obj)
    row = Row(kind, r.rows[parent] if 0 <= parent < len(r.rows) else None)
    index = max(0, min(index, len(r.rows)))
    r.rows.insert(index, row)
    fill_row(R, obj, row, index)
    rows_changed(R, obj, by_user)


@method("NSRuleEditorButtons", "choose:")
def _choose(R, obj, sel):
    editor, sender = R.state[("rules-of", obj)], R.x(2)
    i, level, others = R.state[("rule-part", sender)]
    r = rules(R, editor)
    if i >= len(r.rows):
        return
    if r.rows[i].parts_of:
        from .appkit_predicates import choose

        choose(R, editor, r.rows[i], level, others[R.send(sender, "indexOfSelectedItem")])
        return rows_changed(R, editor, True)
    choice = others[R.send(sender, "indexOfSelectedItem")]
    if not _equal(R, choice, r.rows[i].criteria[level]):
        fill_row(R, editor, r.rows[i], i, level, choice)
        rows_changed(R, editor, True)


@method("NSRuleEditorButtons", "edited:")
def _edited(R, obj, sel):
    _act(R, R.state[("rules-of", obj)])


@method("NSRuleEditorButtons", "add:")
def _add_below(R, obj, sel):
    from .appkit_events import OPTION, events

    editor = R.state[("rules-of", obj)]
    i = R.state[("rule-part", R.x(2))][0]
    r = rules(R, editor)
    row = r.rows[i]
    compound = r.nesting == COMPOUND_MODE and bool(getattr(events(R), "flags", 0) & OPTION)
    inside = i if row.kind == COMPOUND else r.rows.index(row.parent) if row.parent in r.rows else -1
    insert_row(R, editor, i + 1, COMPOUND if compound else SIMPLE, inside, True)


@method("NSRuleEditorButtons", "remove:")
def _remove_this(R, obj, sel):
    remove_rows(R, R.state[("rules-of", obj)], [R.state[("rule-part", R.x(2))][0]], by_user=True)


# ======================================================================= the class

@method("NSRuleEditor", "initWithFrame:", "initWithCoder:")
def _init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    args = (coder,) if coder else ()
    obj = R.send(obj, sel, *args, cls=R.host("NSControl"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
    r = rules(R, obj)
    view(R, obj).kind = "rules"
    if coder:
        a, load = R.state[coder].arch, R.state[coder].loader
        r.height = float(a.get("NSRuleEditorSliceHeight") or 25.0)
        r.editable = bool(a.get("NSRuleEditorEditable", True))
        r.nesting = int(a.get("NSRuleEditorNestingMode") or 0)
        r.may_empty = not a.get("NSRuleEditorDisallowEmpty")
        if isinstance(a.get("NSRuleEditorFormattingDictionary"), ObjectRef):
            r.formatting = load.value(a.get("NSRuleEditorFormattingDictionary"))
        for sub in list(view(R, obj).subviews):           # the archived holder of the rows' views
            R.send(sub, "removeFromSuperview")
    R.ret(obj)


@method("NSRuleEditor", "isFlipped")
def _flipped(R, obj, sel):
    R.ret(1)


@method("NSRuleEditor", "delegate", "isEditable", "nestingMode", "canRemoveAllRows", "formattingDictionary",
        "numberOfRows")
def _get(R, obj, sel):
    r = rules(R, obj)
    R.ret(int({"delegate": r.delegate, "isEditable": r.editable, "nestingMode": r.nesting,
               "canRemoveAllRows": r.may_empty, "formattingDictionary": r.formatting,
               "numberOfRows": len(r.rows)}[sel]))


@method("NSRuleEditor", "setDelegate:", "setEditable:", "setNestingMode:", "setCanRemoveAllRows:",
        "setFormattingDictionary:")
def _set(R, obj, sel):
    r, x = rules(R, obj), R.x(2)
    if sel == "setEditable:":
        r.editable = bool(x & 0xFF)
        show(R, obj)
    elif sel == "setCanRemoveAllRows:":
        r.may_empty = bool(x & 0xFF)
    else:
        setattr(r, {"setDelegate:": "delegate", "setNestingMode:": "nesting"}.get(sel, "formatting"), x)


@method("NSRuleEditor", "rowHeight")
def _row_height(R, obj, sel):
    R.ret_d(rules(R, obj).height)


@method("NSRuleEditor", "setRowHeight:")
def _set_row_height(R, obj, sel):
    rules(R, obj).height = R.d(0)
    show(R, obj)


@method("NSRuleEditor", "setFrameSize:")
def _set_size(R, obj, sel):
    old = view(R, obj).frame[2]
    R.send(obj, "setFrameSize:", cls=R.host("NSControl"), fargs=(R.d(0), R.d(1)))
    if view(R, obj).frame[2] != old and rules(R, obj).rows:
        show(R, obj)


@method("NSRuleEditor", "addRow:")
def _add_row(R, obj, sel):
    r = rules(R, obj)
    last = max(r.selected) if r.selected else len(r.rows) - 1
    top = r.nesting == COMPOUND_MODE and not r.rows
    from .appkit_predicates import _templates

    groups = top and bool(_templates(R, obj, COMPOUND))
    parent = -1 if not r.rows else last if r.rows[last].kind == COMPOUND else next(
        (i for i, x in enumerate(r.rows) if x is r.rows[last].parent), -1)
    insert_row(R, obj, last + 1, COMPOUND if groups or top and _children(R, obj, 0, COMPOUND) else SIMPLE, parent, True)


@method("NSRuleEditor", "insertRowAtIndex:withType:asSubrowOfRow:animate:")
def _insert(R, obj, sel):
    insert_row(R, obj, _signed(R.x(2)), R.x(3), _signed(R.x(4)))


@method("NSRuleEditor", "removeRowAtIndex:", "removeRowsAtIndexes:includeSubrows:")
def _remove(R, obj, sel):
    if sel == "removeRowAtIndex:":
        remove_rows(R, obj, [R.x(2)], subrows=False)
    else:
        remove_rows(R, obj, _indexes(R, R.x(2)), bool(R.x(3) & 0xFF))


@method("NSRuleEditor", "reloadCriteria")
def _reload(R, obj, sel):
    for i, row in enumerate(list(rules(R, obj).rows)):
        fill_row(R, obj, row, i)
    show(R, obj)


@method("NSRuleEditor", "setCriteria:andDisplayValues:forRowAtIndex:")
def _set_criteria(R, obj, sel):
    r, criteria, values, i = rules(R, obj), _items(R, R.x(2)), _items(R, R.x(3)), R.x(4)
    if i < len(r.rows):
        r.rows[i].criteria, r.rows[i].values = list(criteria), list(values)
        show(R, obj)


@method("NSRuleEditor", "criteriaForRow:", "displayValuesForRow:")
def _row_lists(R, obj, sel):
    r, i = rules(R, obj), R.x(2)
    held = (r.rows[i].criteria if sel.startswith("c") else r.rows[i].values) if i < len(r.rows) else []
    R.ret(new_array(R, list(held), mutable=True))


@method("NSRuleEditor", "rowTypeForRow:")
def _row_type(R, obj, sel):
    r, i = rules(R, obj), R.x(2)
    R.ret(r.rows[i].kind if i < len(r.rows) else 0)


@method("NSRuleEditor", "parentRowForRow:")
def _parent_row(R, obj, sel):
    r, i = rules(R, obj), R.x(2)
    up = r.rows[i].parent if i < len(r.rows) else None
    R.ret(next((n for n, x in enumerate(r.rows) if x is up), -1) & NONE)


@method("NSRuleEditor", "subrowIndexesForRow:")
def _subrow_indexes(R, obj, sel):
    r, i = rules(R, obj), _signed(R.x(2))
    R.ret(new_index_set(R, _subrows(r, r.rows[i] if 0 <= i < len(r.rows) else None)))


@method("NSRuleEditor", "rowForDisplayValue:")
def _row_for_value(R, obj, sel):
    value = R.x(2)
    R.ret(next((i for i, row in enumerate(rules(R, obj).rows) if value in row.values), NOT_FOUND))


@method("NSRuleEditor", "selectedRowIndexes")
def _selected(R, obj, sel):
    R.ret(new_index_set(R, sorted(rules(R, obj).selected)))


@method("NSRuleEditor", "selectRowIndexes:byExtendingSelection:")
def _select(R, obj, sel):
    r, new = rules(R, obj), set(_indexes(R, R.x(2)))
    r.selected = r.selected | new if R.x(3) & 0xFF else new
    appkit._changed(R, view(R, obj))


@method("NSRuleEditor", "predicate", "predicateForRow:")
def _predicate(R, obj, sel):
    R.ret(bag_value(R, obj, "predicate") if sel == "predicate" else 0)


@method("NSRuleEditor", "reloadPredicate")
def _reload_predicate(R, obj, sel):
    pass


def _draw(R: Runtime, v, p) -> None:
    r = rules(R, v.obj)
    w = v.frame[2]
    for i in range(len(r.rows)):
        y = i * r.height
        p.fill_rect((0.0, y, w, r.height), (0.7, 0.84, 1.0, 1.0) if i in r.selected else
                    (0.96, 0.96, 0.96, 1.0) if r.rows[i].kind == COMPOUND else (0.93, 0.93, 0.93, 1.0))
        p.fill_rect((0.0, y + r.height - 1, w, 1.0), (0.82, 0.82, 0.82, 1.0))


appkit.HOST_DRAW["rules"] = _draw

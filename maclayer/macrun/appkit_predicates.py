"""NSPredicateEditor: a rule editor whose rows edit a predicate. Each row is a copy of one of its templates
(NSPredicateEditorRowTemplate): the menus and fields for the left side, the operator and the right side of a
comparison, or "Any / All / None of the following" for a group.

The menus of templates that agree so far are shown as one: choosing "Date" in a row made for texts swaps the
row's template for the one that has it."""

from __future__ import annotations

from typing import List, Optional, Tuple

from . import appkit
from .appkit import view
from .appkit_extras import APPKIT_MODULES
from .appkit_rules import COMPOUND, SIMPLE, Row, rules, rows_changed
from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import _items
from .foundation_predicate import _expr, key_path
from .objc import _HOST_CLASSES, Runtime, host_class, method

APPKIT_MODULES.add("appkit_predicates")
NOT, AND, OR = 0, 1, 2                                    # NSCompoundPredicateType
COMPOUND_TYPE = 2                                         # how a template for groups is archived
CONTAINS, BETWEEN = 99, 100
STRING, BOOLEAN, DATE = 700, 800, 900                     # NSAttributeType
INTEGERS, DECIMALS = (100, 200, 300), (400, 500, 600)
OPERATOR_TITLES = {0: "is less than", 1: "is less than or equal to", 2: "is greater than",
                   3: "is greater than or equal to", 4: "is", 5: "is not", 6: "matches", 7: "is like", 8: "begins with",
                   9: "ends with", 10: "in", CONTAINS: "contains", BETWEEN: "between"}
DATE_TITLES = {0: "is before", 1: "is before or equal to", 2: "is after", 3: "is after or equal to"}
GROUP_TITLES = {NOT: "None", AND: "All", OR: "Any"}

host_class("NSPredicateEditorRowTemplate", "NSObject")
for _name in ("NSKeyPathExpression", "NSSelfExpression", "NSKeyPathSpecifierExpression", "NSConstantValueExpression"):
    if _name not in _HOST_CLASSES:
        host_class(_name, "NSExpression")                 # how an archive keeps the kinds of expressions


@method("NSSelfExpression", "initWithCoder:")
def _self_coder(R, obj, sel):
    R.state[obj] = key_path(R, "SELF")
    R.ret(obj)


@method("NSKeyPathSpecifierExpression", "initWithCoder:")
def _specifier_coder(R, obj, sel):
    st = R.state[R.x(2)]
    R.state[obj] = key_path(R, st.loader.text(st.arch.get("NSKeyPath")))
    R.ret(obj)


@method("NSKeyPathExpression", "initWithCoder:")
def _key_path_coder(R, obj, sel):
    st = R.state[R.x(2)]
    parts = [i for i in st.loader.items(st.arch.get("NSArguments")) if i]
    R.state[obj] = _expr(R, parts[0]) if parts else key_path(R, "SELF")
    R.ret(obj)


@method("NSConstantValueExpression", "initWithCoder:")
def _constant_coder(R, obj, sel):
    from .foundation_predicate import _constant_expression

    st = R.state[R.x(2)]
    R.state[obj] = _constant_expression(R, st.loader.value(st.arch.get("NSConstantValue")) or 0)
    R.ret(obj)


# ======================================================================= NSPredicateEditorRowTemplate

class Template:
    def __init__(self, compound: bool = False):
        self.compound = compound
        self.views: List[int] = []
        self.right_type = self.modifier = self.options = 0
        self.lefts: List[int] = []                        # expressions; what the menus' items carry too
        self.rights: List[int] = []


def template(R: Runtime, obj: int) -> Template:
    t = R.state.get(("template", obj))
    if t is None:
        t = R.state[("template", obj)] = Template()
    return t


def _menu(R: Runtime, entries: List[Tuple[str, int]]) -> int:
    pop = R.send(R.send(R.host("NSPopUpButton").addr, "alloc"), "initWithFrame:pullsDown:", 0, fargs=(0.0, 0.0, 80.0, 21.0))
    for title, value in entries:
        R.send(pop, "addItemWithTitle:", new_string(R, title))
        R.send(R.send(pop, "lastItem"), "setRepresentedObject:", value)
    R.send(pop, "sizeToFit")
    return pop


def _title_of(R: Runtime, expression: int) -> str:
    e = _expr(R, expression)
    return py_str(R, e.what) if e.what and isinstance(e.what, int) and R.is_kind(e.what, "NSString") else e[1]


def _value_view(R: Runtime, kind: int) -> int:
    """The control for a value of an attribute type."""
    if kind == DATE:
        return R.send(R.send(R.host("NSDatePicker").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 120.0, 21.0))
    field = R.send(R.send(R.host("NSTextField").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 140.0, 21.0))
    if kind in INTEGERS + DECIMALS:
        f = R.send(R.send(R.host("NSNumberFormatter").addr, "alloc"), "init")
        if kind in DECIMALS:
            R.send(f, "setNumberStyle:", 1)
        R.send(field, "setFormatter:", f)
    return field


@method("NSPredicateEditorRowTemplate", "initWithLeftExpressions:rightExpressions:modifier:operators:options:",
        "initWithLeftExpressions:rightExpressionAttributeType:modifier:operators:options:")
def _init_single(R, obj, sel):
    t = R.state[("template", obj)] = Template()
    t.lefts, right, t.modifier, operators, t.options = _items(R, R.x(2)), R.x(3), R.x(4), _items(R, R.x(5)), R.x(6)
    if "AttributeType" in sel:
        t.right_type = right
    else:
        t.rights = _items(R, right)
    names = dict(OPERATOR_TITLES, **DATE_TITLES) if t.right_type == DATE else OPERATOR_TITLES
    t.views = [_menu(R, [(_title_of(R, e), e) for e in t.lefts]),
               _menu(R, [(names.get(R.send(o, "unsignedIntegerValue"), "is"), o) for o in operators])]
    if t.rights:
        t.views.append(_menu(R, [(_title_of(R, e), e) for e in t.rights]))
    elif t.right_type != BOOLEAN:
        t.views.append(_value_view(R, t.right_type))
    R.ret(obj)


@method("NSPredicateEditorRowTemplate", "initWithCompoundTypes:")
def _init_compound(R, obj, sel):
    t = R.state[("template", obj)] = Template(True)
    t.views = [_menu(R, [(GROUP_TITLES.get(R.send(n, "unsignedIntegerValue"), "All"), n) for n in _items(R, R.x(2))]),
               _menu(R, [("of the following are true", 0)])]
    R.ret(obj)


@method("NSPredicateEditorRowTemplate", "initWithCoder:")
def _init_coder(R, obj, sel):
    st = R.state[R.x(2)]
    a = st.arch
    t = R.state[("template", obj)] = Template(int(a.get("NSPredicateTemplateType") or 0) == COMPOUND_TYPE)
    t.views = [v for v in st.loader.items(a.get("NSPredicateTemplateViews")) if v]
    t.right_type = int(a.get("NSPredicateTemplateRightAttributeType") or 0)
    t.modifier, t.options = (int(a.get("NSPredicateTemplate" + k) or 0) for k in ("Modifier", "Options"))
    R.ret(obj)


def _copy_view(R: Runtime, v: int) -> int:
    if R.is_kind(v, "NSPopUpButton"):
        items = [R.send(v, "itemAtIndex:", i) for i in range(R.send(v, "numberOfItems"))]
        pop = _menu(R, [(py_str(R, R.send(i, "title")), R.send(i, "representedObject")) for i in items])
        for n, i in enumerate(items):
            R.send(R.send(pop, "itemAtIndex:", n), "setTag:", R.send(i, "tag"))
        R.send(pop, "selectItemAtIndex:", R.send(v, "indexOfSelectedItem"))
        view(R, pop).font = view(R, v).font
        return pop
    f = view(R, v).frame
    c = R.send(R.send(R.class_of(v).addr, "alloc"), "initWithFrame:", fargs=f)
    if R.is_kind(v, "NSTextField"):
        old, new = view(R, v), view(R, c)
        new.kind, new.editable, new.font, new.text, new.placeholder = old.kind, old.editable, old.font, old.text, old.placeholder
        formatter = R.send(v, "formatter")
        if formatter:
            R.send(c, "setFormatter:", formatter)
    return c


@method("NSPredicateEditorRowTemplate", "copy", "copyWithZone:")
def _copy(R, obj, sel):
    if sel == "copy":                                     # (a subclass extends -copyWithZone:)
        return R.ret(R.send(obj, "copyWithZone:", 0))
    old, c = template(R, obj), R.class_of(obj)
    new = R.alloc(c)
    size = max(c.instance_size, 8)
    if size > 8:                                          # the program's own ivars, bit for bit as AppKit does
        R.m.write(new + 8, bytes(R.m.read(obj + 8, size - 8)))
    t = R.state[("template", new)] = Template(old.compound)
    t.__dict__.update(old.__dict__)
    t.views = [_copy_view(R, v) for v in old.views]
    R.ret(new)


@method("NSPredicateEditorRowTemplate", "templateViews")
def _views(R, obj, sel):
    R.ret(new_array(R, list(template(R, obj).views)))


@method("NSPredicateEditorRowTemplate", "rightExpressionAttributeType", "modifier", "options")
def _numbers(R, obj, sel):
    t = template(R, obj)
    R.ret({"modifier": t.modifier, "options": t.options}.get(sel, t.right_type))


def _carried(R: Runtime, pop: int) -> List[int]:
    return [R.send(R.send(pop, "itemAtIndex:", i), "representedObject") for i in range(R.send(pop, "numberOfItems"))]


@method("NSPredicateEditorRowTemplate", "leftExpressions", "rightExpressions", "operators", "compoundTypes")
def _lists(R, obj, sel):
    t = template(R, obj)
    at = {"leftExpressions": 0, "operators": 1, "rightExpressions": 2, "compoundTypes": 0}[sel]
    if t.compound != (sel == "compoundTypes") or at >= len(t.views) or not R.is_kind(t.views[at], "NSPopUpButton"):
        return R.ret(0)
    R.ret(new_array(R, _carried(R, t.views[at])))


def _find(R: Runtime, pop: int, wanted) -> int:
    """The index of the item that carries an expression or a number, -1 for none."""
    for i, o in enumerate(_carried(R, pop)):
        if isinstance(wanted, int):
            if o and R.send(o, "unsignedIntegerValue") == wanted:
                return i
        elif o and _expr(R, o)[1] == wanted[1]:
            return i
    return -1


def _parts(R: Runtime, p: int):
    """(left, right, operator, options, modifier) of a comparison, or None."""
    if not p or not R.is_kind(p, "NSComparisonPredicate"):
        return None
    return (R.send(p, "leftExpression"), R.send(p, "rightExpression"), R.send(p, "predicateOperatorType"),
            R.send(p, "options"), R.send(p, "comparisonPredicateModifier"))


def _fits_type(R: Runtime, kind: int, value: int) -> bool:
    if kind == DATE:
        return bool(value) and R.is_kind(value, "NSDate")
    if kind == STRING:
        return not value or R.is_kind(value, "NSString")
    return bool(value) and R.is_kind(value, "NSNumber")


@method("NSPredicateEditorRowTemplate", "matchForPredicate:")
def _match(R, obj, sel):
    p, t = R.x(2), template(R, obj)
    if t.compound:
        ok = p and R.is_kind(p, "NSCompoundPredicate") and _find(R, t.views[0], R.send(p, "compoundPredicateType")) >= 0
        return R.ret_d(1.0 if ok else 0.0)
    c = _parts(R, p)
    if c is None or len(t.views) < 2 or c[4] != t.modifier or _find(R, t.views[0], _expr(R, c[0])) < 0 or \
            _find(R, t.views[1], c[2]) < 0:
        return R.ret_d(0.0)
    if len(t.views) > 2 and R.is_kind(t.views[2], "NSPopUpButton"):
        fits = _find(R, t.views[2], _expr(R, c[1])) >= 0
    else:
        fits = _expr(R, c[1]).kind == 0 and _fits_type(R, t.right_type, R.send(c[1], "constantValue"))
    R.ret_d(0.0 if not fits else 1.0 if c[3] == t.options else 0.5)


@method("NSPredicateEditorRowTemplate", "setPredicate:")
def _set_predicate(R, obj, sel):
    p, t = R.x(2), template(R, obj)
    if t.compound:
        if p and R.is_kind(p, "NSCompoundPredicate"):
            R.send(t.views[0], "selectItemAtIndex:", max(0, _find(R, t.views[0], R.send(p, "compoundPredicateType"))))
        return
    c = _parts(R, p)
    if c is None:
        return
    R.send(t.views[0], "selectItemAtIndex:", max(0, _find(R, t.views[0], _expr(R, c[0]))))
    R.send(t.views[1], "selectItemAtIndex:", max(0, _find(R, t.views[1], c[2])))
    if len(t.views) < 3:
        return
    if R.is_kind(t.views[2], "NSPopUpButton"):
        R.send(t.views[2], "selectItemAtIndex:", max(0, _find(R, t.views[2], _expr(R, c[1]))))
    else:
        value = R.send(c[1], "constantValue")
        R.send(t.views[2], "setDateValue:" if R.is_kind(t.views[2], "NSDatePicker") else "setObjectValue:", value)


def _chosen(R: Runtime, pop: int) -> int:
    item = R.send(pop, "selectedItem")
    return R.send(item, "representedObject") if item else 0


@method("NSPredicateEditorRowTemplate", "predicateWithSubpredicates:")
def _predicate_with(R, obj, sel):
    subs, t = R.x(2), template(R, obj)
    if t.compound:
        kind = _chosen(R, t.views[0])
        p = R.send(R.host("NSCompoundPredicate").addr, "alloc")
        return R.ret(R.send(p, "initWithType:subpredicates:", R.send(kind, "unsignedIntegerValue") if kind else AND,
                            subs or new_array(R, [])))
    if len(t.views) < 2:
        return R.ret(0)
    if len(t.views) > 2 and R.is_kind(t.views[2], "NSPopUpButton"):
        right = _chosen(R, t.views[2])
    else:
        v = t.views[2] if len(t.views) > 2 else 0
        value = R.send(v, "dateValue" if R.is_kind(v, "NSDatePicker") else "objectValue") if v else new_number(R, True)
        if t.right_type in INTEGERS + DECIMALS and (not value or not R.is_kind(value, "NSNumber")):
            text = py_str(R, value) if value else ""
            try:
                value = new_number(R, float(text) if t.right_type in DECIMALS else int(float(text)))
            except ValueError:
                value = new_number(R, 0)
        right = R.send(R.host("NSExpression").addr, "expressionForConstantValue:", value or new_string(R, ""))
    operator = _chosen(R, t.views[1])
    R.ret(R.send(R.host("NSComparisonPredicate").addr,
                 "predicateWithLeftExpression:rightExpression:modifier:type:options:", _chosen(R, t.views[0]), right,
                 t.modifier, R.send(operator, "unsignedIntegerValue") if operator else 4, t.options))


@method("NSPredicateEditorRowTemplate", "displayableSubpredicatesOfPredicate:")
def _displayable(R, obj, sel):
    p = R.x(2)
    R.ret(R.send(p, "subpredicates") if template(R, obj).compound and p and R.is_kind(p, "NSCompoundPredicate") else 0)


# ======================================================================= the editor

def _templates(R: Runtime, obj: int, kind: int) -> List[int]:
    return [t for t in R.state.get(("row-templates", obj), []) if template(R, t).compound == (kind == COMPOUND)]


def _titles(R: Runtime, pop: int) -> List[str]:
    if not R.is_kind(pop, "NSPopUpButton"):               # a text between the menus
        return [_title_now(R, pop)]
    return [py_str(R, i) for i in _items(R, R.send(pop, "itemTitles"))]


def _title_now(R: Runtime, pop: int) -> str:
    if not R.is_kind(pop, "NSPopUpButton"):
        return py_str(R, R.send(pop, "stringValue")) if R.responds(pop, "stringValue") else ""
    i, titles = R.send(pop, "indexOfSelectedItem"), _titles(R, pop)
    return titles[i] if 0 <= i < len(titles) else ""


def _prototype_views(R: Runtime, t: int) -> List[int]:
    return _items(R, R.send(t, "templateViews"))


def alternatives(R: Runtime, obj: int, row: Row, level: int) -> List[Tuple[str, int, int]]:
    """What a row's menu offers: (title, template, index) of the menus at this level of every template whose
    earlier menus have what the row chose."""
    before = [_title_now(R, v) for v in row.parts_of[:level]]
    out: List[Tuple[str, int, int]] = []
    for t in _templates(R, obj, row.kind):
        views = _prototype_views(R, t)
        if len(views) <= level or not R.is_kind(views[level], "NSPopUpButton") or \
                not all(b in _titles(R, v) for b, v in zip(before, views)):
            continue
        out += [(title, t, i) for i, title in enumerate(_titles(R, views[level])) if title not in [o[0] for o in out]
                or t == row.prototype and not any(o[0] == title and o[1] == t for o in out)]
    seen, merged = set(), []
    for title, t, i in out:                               # the row's own template first where several have it
        if title not in seen:
            seen.add(title)
            merged.append(next((o for o in out if o[0] == title and o[1] == row.prototype), (title, t, i)))
    return merged


def use(R: Runtime, row: Row, prototype: int, predicate: int = 0) -> None:
    row.prototype, row.template = prototype, R.send(prototype, "copy")
    if predicate:
        R.send(row.template, "setPredicate:", predicate)
    row.parts_of = _items(R, R.send(row.template, "templateViews"))


def choose(R: Runtime, obj: int, row: Row, level: int, option: Tuple[str, int, int]) -> None:
    title, prototype, _index = option
    if prototype != row.prototype:
        before = [_title_now(R, v) for v in row.parts_of[:level]]
        use(R, row, prototype)
        for name, v in zip(before, row.parts_of):
            if R.is_kind(v, "NSPopUpButton"):
                R.send(v, "selectItemWithTitle:", new_string(R, name))
    pop = row.parts_of[level]
    R.send(pop, "selectItemWithTitle:", new_string(R, title))
    act = view(R, pop)
    if act.action and act.target:                         # the program watches its own menu
        appkit.perform_action(R, act.action, act.target, pop)


def fill_template_row(R: Runtime, obj: int, row: Row) -> bool:
    """A new row of a predicate editor starts as its first template says. False: no predicate editor."""
    if ("row-templates", obj) not in R.state:
        return False
    if getattr(row, "template", 0):
        return True
    fitting = _templates(R, obj, row.kind)
    if fitting:
        use(R, row, fitting[0])
    else:
        row.prototype, row.template, row.parts_of = 0, 0, []
    return True


@method("NSPredicateEditor", "initWithFrame:", "initWithCoder:")
def _pe_init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    args = (coder,) if coder else ()
    obj = R.send(obj, sel, *args, cls=R.host("NSRuleEditor"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
    templates = []
    if coder:
        st = R.state[coder]
        templates = [t for t in st.loader.items(st.arch.get("NSPredicateTemplates")) if t]
    R.state[("row-templates", obj)] = templates
    R.ret(obj)


@method("NSPredicateEditor", "rowTemplates")
def _pe_templates(R, obj, sel):
    R.ret(new_array(R, list(R.state.get(("row-templates", obj), []))))


@method("NSPredicateEditor", "setRowTemplates:")
def _pe_set_templates(R, obj, sel):
    R.state[("row-templates", obj)] = list(_items(R, R.x(2)))
    if rules(R, obj).rows:
        now = current(R, obj)
        rebuild(R, obj, now)


def _best(R: Runtime, obj: int, p: int) -> int:
    best, found = 0.0, 0
    for t in R.state.get(("row-templates", obj), []):
        score = R.send(t, "matchForPredicate:", p, full=True)[2][0]
        if score > best:
            best, found = score, t
    return found


def rebuild(R: Runtime, obj: int, p: int) -> None:
    """Make the rows that show a predicate."""
    r = rules(R, obj)
    r.rows = []

    def add(p: int, parent: Optional[Row]) -> None:
        t = _best(R, obj, p)
        if not t:
            return
        row = Row(COMPOUND if template(R, t).compound else SIMPLE, parent)
        use(R, row, t, p)
        r.rows.append(row)
        subs = R.send(t, "displayableSubpredicatesOfPredicate:", p)
        for sub in _items(R, subs) if subs else []:
            add(sub, row)
    if p:
        if r.nesting == 2 and not R.is_kind(p, "NSCompoundPredicate") and _templates(R, obj, COMPOUND):
            p = R.send(R.host("NSCompoundPredicate").addr, "andPredicateWithSubpredicates:", new_array(R, [p]))
        if r.nesting in (1, 3) and R.is_kind(p, "NSCompoundPredicate") and not _best(R, obj, p):
            for sub in _items(R, R.send(p, "subpredicates")):         # a plain list: all of them
                add(sub, None)
        else:
            add(p, None)
    rows_changed(R, obj)


def row_predicate(R: Runtime, obj: int, row: Row) -> int:
    subs = [row_predicate(R, obj, x) for x in rules(R, obj).rows if x.parent is row]
    return R.send(row.template, "predicateWithSubpredicates:",
                  new_array(R, [s for s in subs if s]) if row.kind == COMPOUND else 0) if row.template else 0


def current(R: Runtime, obj: int) -> int:
    made = [row_predicate(R, obj, row) for row in rules(R, obj).rows if row.parent is None]
    made = [m for m in made if m]
    if len(made) < 2:
        return made[0] if made else 0
    return R.send(R.host("NSCompoundPredicate").addr, "andPredicateWithSubpredicates:", new_array(R, made))


@method("NSPredicateEditor", "objectValue", "predicate")
def _pe_value(R, obj, sel):
    from .appkit_fields import session

    win = view(R, obj).window
    if win and session(R, win) is not None and any(
            view(R, v).superview == obj for row in rules(R, obj).rows for v in row.parts_of):
        R.send(win, "makeFirstResponder:", 0)             # (what is being typed counts)
    R.ret(current(R, obj))


@method("NSPredicateEditor", "setObjectValue:")
def _pe_set_value(R, obj, sel):
    rebuild(R, obj, R.x(2))


@method("NSPredicateEditor", "predicateForRow:")
def _pe_row(R, obj, sel):
    rows = rules(R, obj).rows
    R.ret(row_predicate(R, obj, rows[R.x(2)]) if R.x(2) < len(rows) else 0)


@method("NSPredicateEditor", "reloadPredicate", "reloadCriteria")
def _pe_reload(R, obj, sel):
    rows_changed(R, obj)


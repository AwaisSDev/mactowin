"""NSTableView and NSOutlineView: rows from a data source, view-based or cell-based, with a header, selection,
sorting and outlines that expand.

View-based tables get their row and cell views from the delegate, for the rows that show, and reuse them
(makeViewWithIdentifier:owner:, prototype views archived in nibs). Cell-based tables draw each column's cell.
An outline view is a table whose rows are the visible items, flattened.
"""

from __future__ import annotations

from bisect import bisect_right
from typing import Dict, List, Optional

from . import appkit
from .appkit import gui, view, window
from .appkit_extras import APPKIT_MODULES, _color_rgba, bag_value, from_window
from .foundation import method, new_array, new_string, post_notification, py_str
from .foundation_collections import _indexes, new_dictionary, new_index_set
from .objc import Runtime, call_block, host_class

APPKIT_MODULES.add("appkit_table")
for _n, _s in (("NSTableHeaderCell", "NSTextFieldCell"), ("NSTableCornerView", "NSView")):
    host_class(_n, _s)

NONE = 0xFFFFFFFFFFFFFFFF
HEADER = 23.0


class TableState:
    def __init__(self):
        self.columns: List[int] = []
        self.source = self.delegate = 0
        self.header = 0
        self.row_height = 17.0
        self.spacing = (3.0, 2.0)
        self.selection: set = set()
        self.selected_columns: set = set()
        self.lead = self.anchor = -1
        self.rows: Optional[int] = None
        self.offsets: Optional[List[float]] = None      # each row's top, when heights differ
        self.shown: Dict[int, dict] = {}                # row -> {"row": row view, "cells": {column: view}}
        self.pool: Dict[str, List[int]] = {}
        self.nibs: Dict[str, object] = {}
        self.clicked = (-1, -1)
        self.sort = 0
        self.multiple = False
        self.empty = True
        self.column_selection = False
        self.alternating = False
        self.grid = 0
        self.grid_color = self.background = 0
        self.dirty = True
        self.updating = 0
        self.column_style = 4                           # last column only
        # outline views
        self.outline = False
        self.outline_column = 0
        self.indent = 16.0
        self.items: List[tuple] = []                    # (item, level, expandable, parent)
        self.expanded: set = set()
        self.objects: List[int] = []                    # the rows' objects, when bindings give them
        self.drop: Optional[tuple] = None               # where dragged rows would go: (row, on or above)
        self.drop_item: tuple = (0, -1)                 # in an outline: (parent, child index)


def table(R: Runtime, obj: int) -> TableState:
    t = R.state.get(("table", obj))
    if t is None:
        t = R.state[("table", obj)] = TableState()
        t.outline = R.is_kind(obj, "NSOutlineView")
        v = view(R, obj)
        v.kind, v.flipped = "table", True
        R.data_cells.setdefault("tables", []).append(obj)
    return t


def _ask(R: Runtime, target: int, sel: str, *args, default=0, **kw):
    return R.send(target, sel, *args, **kw) if target and R.responds(target, sel) else default


def _i(n: int) -> int:
    """An unsigned register as the NSInteger it is."""
    return n - (1 << 64) if n >> 63 else n


# ======================================================================= rows and geometry

def _key(R: Runtime, t: TableState, item: int) -> int:
    """The expanded set holds items; a data source may hand out equal objects instead of the same one."""
    if item in t.expanded:
        return item
    if item and not R.is_kind(item, "NSString") and not R.is_kind(item, "NSNumber") and \
            not R.is_kind(item, "NSURL"):
        return item
    return next((e for e in t.expanded if e and R.send(e, "isEqual:", item) & 0xFF), item)


def _flatten(R: Runtime, obj: int, t: TableState) -> None:
    t.items = []
    from .bindings import outline_root

    root = outline_root(R, obj)
    if root is not None:
        from .controllers import is_leaf, node_children

        def visit_nodes(parent: int, level: int):
            for node in node_children(R, parent) if parent else ():
                opens = not is_leaf(R, node)
                t.items.append((node, level, opens, 0 if parent == root else parent))
                if opens and node in t.expanded and level < 60:
                    visit_nodes(node, level + 1)
        return visit_nodes(root, 0)
    src = t.source
    if not src or not R.responds(src, "outlineView:numberOfChildrenOfItem:"):
        return

    def visit(parent: int, level: int):
        n = _i(R.send(src, "outlineView:numberOfChildrenOfItem:", obj, parent))
        for i in range(max(0, n)):
            item = R.send(src, "outlineView:child:ofItem:", obj, i, parent)
            opens = bool(R.send(src, "outlineView:isItemExpandable:", obj, item) & 0xFF)
            t.items.append((item, level, opens, parent))
            if opens and _key(R, t, item) in t.expanded and level < 60:
                visit(item, level + 1)
    visit(0, 0)


def count(R: Runtime, obj: int) -> int:
    t = table(R, obj)
    if t.rows is None:
        t.rows = 0                               # a data source that asks back gets an answer
        if t.outline:
            _flatten(R, obj, t)
            t.rows = len(t.items)
        else:
            from .bindings import table_rows

            bound = table_rows(R, obj)
            if bound is not None:
                t.objects, t.rows = bound, len(bound)
            else:
                t.rows = max(0, _i(_ask(R, t.source, "numberOfRowsInTableView:", obj)))
        t.selection = {r for r in t.selection if r < t.rows}
    return t.rows


def _heights(R: Runtime, obj: int, t: TableState) -> Optional[List[float]]:
    n = count(R, obj)
    sel = "outlineView:heightOfRowByItem:" if t.outline else "tableView:heightOfRow:"
    if t.offsets is None and t.delegate and R.responds(t.delegate, sel):
        tops, y = [0.0], 0.0
        for r in range(n):
            y += R.send(t.delegate, sel, obj, t.items[r][0] if t.outline else r, float_result=True) + t.spacing[1]
            tops.append(y)
        t.offsets = tops
    return t.offsets


def total_height(R: Runtime, obj: int) -> float:
    t = table(R, obj)
    tops = _heights(R, obj, t)
    return tops[-1] if tops else count(R, obj) * (t.row_height + t.spacing[1])


def row_rect(R: Runtime, obj: int, row: int):
    t = table(R, obj)
    if not 0 <= row < count(R, obj):
        return (0.0, 0.0, 0.0, 0.0)
    tops, width = _heights(R, obj, t), view(R, obj).frame[2]
    if tops:
        return (0.0, tops[row], width, tops[row + 1] - tops[row])
    h = t.row_height + t.spacing[1]
    return (0.0, row * h, width, h)


def row_at(R: Runtime, obj: int, y: float) -> int:
    t, n = table(R, obj), count(R, obj)
    if y < 0 or not n:
        return -1
    tops = _heights(R, obj, t)
    r = bisect_right(tops, y) - 1 if tops else int(y // (t.row_height + t.spacing[1]))
    return r if r < n else -1


def rows_in(R: Runtime, obj: int, top: float, height: float):
    """(first, end) of the rows that touch a stretch of the table."""
    n = count(R, obj)
    if not n or height <= 0:
        return 0, 0
    first = row_at(R, obj, max(0.0, top))
    last = row_at(R, obj, top + height - 0.01)
    if first < 0:
        return 0, 0
    return first, (last + 1 if last >= 0 else n)


def _bag(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("props", obj), {})


def column_width(R: Runtime, col: int) -> float:
    w = _bag(R, col).get("width")
    return w[1] if w else 100.0


def columns(R: Runtime, obj: int):
    """[(column, x, width with spacing)] of the columns that show."""
    t, out, x = table(R, obj), [], 0.0
    for c in t.columns:
        w = 0.0 if bag_value(R, c, "hidden") & 0xFF else column_width(R, c) + t.spacing[0]
        out.append((c, x, w))
        x += w
    return out


def natural_size(R: Runtime, obj: int):
    cols = columns(R, obj)
    return (cols[-1][1] + cols[-1][2] if cols else 0.0), total_height(R, obj)


def _clip(R: Runtime, obj: int):
    parent = view(R, obj).superview
    return view(R, parent) if parent and view(R, parent).clips else None


def fit(R: Runtime, obj: int) -> None:
    """The table is as large as its rows and columns, and at least fills its clip view."""
    t, v, clip = table(R, obj), view(R, obj), _clip(R, obj)
    if clip is None:
        return
    w, h = natural_size(R, obj)
    size = max(w, clip.frame[2]), max(h, clip.frame[3])
    if size != tuple(v.frame[2:]):
        R.send(obj, "setFrameSize:", fargs=size)
    if t.header:
        hv = view(R, t.header)
        if hv.frame[2] != size[0]:
            hv.frame = (0.0, 0.0, size[0], hv.frame[3])


def resize_columns(R: Runtime, obj: int, style: Optional[int] = None) -> None:
    """Give the clip view's spare width to columns, by the table's autoresizing style."""
    t, clip = table(R, obj), _clip(R, obj)
    style = t.column_style if style is None else style
    cols = [c for c in t.columns if not bag_value(R, c, "hidden") & 0xFF]
    if clip is None or not cols or style == 0:
        return
    spare = clip.frame[2] - natural_size(R, obj)[0]
    if abs(spare) < 0.5:
        return
    able = [c for c in cols if bag_value(R, c, "resizingMask", 3) & 1]
    if style in (1, 2, 3):
        targets = able
    else:
        targets = (able[-1:] if style == 4 else able[:1])
    for c in targets:
        lo = _bag(R, c).get("minWidth", (0, 10.0))[1]
        hi = _bag(R, c).get("maxWidth", (0, 1e6))[1]
        new = max(lo, min(hi, column_width(R, c) + spare / len(targets)))
        _bag(R, c)["width"] = (0, new)
    _place_cells(R, obj)


def changed(R: Runtime, obj: int) -> None:
    """Rows or their looks changed: fill in what shows before the next drawing."""
    t = table(R, obj)
    t.dirty = True
    v = view(R, obj)
    if v.window and window(R, v.window).visible:
        gui(R).rows_soon()
        appkit._changed(R, v)


def reload(R: Runtime, obj: int) -> None:
    t = table(R, obj)
    before = set(t.selection)
    t.rows = t.offsets = None
    for r in list(t.shown):
        _retire(R, obj, t, r)
    fit(R, obj)
    parent = _clip(R, obj)
    if parent is not None:
        from .appkit_scroll import _content_changed

        _content_changed(R, parent.obj)
    changed(R, obj)
    if t.selection != before and t.rows is not None:
        _selection_changed(R, obj)


# ======================================================================= rows as views

def view_based(R: Runtime, t: TableState) -> bool:
    if t.delegate and R.responds(t.delegate, "outlineView:viewForTableColumn:item:" if t.outline else
                                 "tableView:viewForTableColumn:row:"):
        return True
    return bool(t.nibs) and any(_column_name(R, c) in t.nibs for c in t.columns)


def _column_name(R: Runtime, col: int) -> str:
    name = R.send(col, "identifier") if col else 0
    return py_str(R, name) if name else ""


def _cell_view(R: Runtime, obj: int, t: TableState, row: int, col: int) -> int:
    """The view for a cell: the delegate's, or the one made for the column in the nib."""
    sel = "outlineView:viewForTableColumn:item:" if t.outline else "tableView:viewForTableColumn:row:"
    if t.delegate and R.responds(t.delegate, sel):
        return R.send(t.delegate, sel, obj, col, t.items[row][0] if t.outline else row)
    return R.send(obj, "makeViewWithIdentifier:owner:", R.send(col, "identifier"), t.delegate) if col else 0


def _retire(R: Runtime, obj: int, t: TableState, row: int) -> None:
    parts = t.shown.pop(row, None)
    if parts is None:
        return
    for v in list(parts["cells"].values()) + [parts["row"]]:
        R.state.pop(("table-row", v), None)
        name = R.send(v, "identifier")
        if v != parts["row"]:
            R.send(v, "removeFromSuperview")
        if name:
            t.pool.setdefault(py_str(R, name), []).append(v)
    R.send(parts["row"], "removeFromSuperview")
    if R.responds(t.delegate, "tableView:didRemoveRowView:forRow:"):
        R.send(t.delegate, "tableView:didRemoveRowView:forRow:", obj, parts["row"], row)


def _cell_rect(R: Runtime, obj: int, t: TableState, row: int, index: int):
    """Where a cell goes, in the table's coordinates."""
    cols = columns(R, obj)
    if not 0 <= index < len(cols):
        return (0.0,) * 4
    c, x, w = cols[index]
    _x, y, _w, h = row_rect(R, obj, row)
    sx, sy = t.spacing
    x, w = x + sx / 2, max(0.0, w - sx)
    if t.outline and c == _outline_column(t):
        inset = _indent(t, row)
        x, w = x + inset, max(0.0, w - inset)
    return (x, y + sy / 2, w, max(0.0, h - sy))


def _outline_column(t: TableState) -> int:
    return t.outline_column or (t.columns[0] if t.columns else 0)


def _indent(t: TableState, row: int) -> float:
    return (t.items[row][1] + 1) * t.indent if row < len(t.items) else 0.0


def _is_group(R: Runtime, obj: int, t: TableState, row: int) -> bool:
    if t.outline:
        return bool(_ask(R, t.delegate, "outlineView:isGroupItem:", obj, t.items[row][0]) & 0xFF)
    return bool(_ask(R, t.delegate, "tableView:isGroupRow:", obj, row) & 0xFF)


def _new_row(R: Runtime, obj: int, t: TableState, row: int) -> None:
    item = t.items[row][0] if t.outline else 0
    rv = _ask(R, t.delegate, "outlineView:rowViewForItem:", obj, item) if t.outline else \
        _ask(R, t.delegate, "tableView:rowViewForRow:", obj, row)
    if not rv:
        rv = R.send(obj, "makeViewWithIdentifier:owner:", new_string(R, "NSTableViewRowViewKey"), t.delegate) or \
            R.send(R.send(R.host("NSTableRowView").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 10.0, 10.0))
    parts = t.shown[row] = {"row": rv, "cells": {}}
    R.state[("table-row", rv)] = (obj, row, -1)
    v = view(R, rv)
    v.kind, v.flipped = "row", True
    v.frame = row_rect(R, obj, row)
    R.send(obj, "addSubview:", rv, cls=R.host("NSView"))
    group = _is_group(R, obj, t, row)
    _bag(R, rv)["groupRowStyle"] = (int(group), 0.0)
    for i, c in enumerate(t.columns):
        if group and i:
            break
        col = 0 if group else c
        cell = _cell_view(R, obj, t, row, col)
        if not cell and group:
            cell = _cell_view(R, obj, t, row, c) if t.outline else 0
        if not cell:
            continue
        old = R.state.get(("table-row", cell))
        if old and old[0] == obj and old[1] != row and old[1] in t.shown:   # the program handed out the same view
            t.shown[old[1]]["cells"].pop(old[2], None)
        parts["cells"][i] = cell
        R.state[("table-row", cell)] = (obj, row, i)
        if R.is_kind(cell, "NSTableCellView"):
            # (what the program itself put there stays, unless its data source has values to give)
            if _gives_values(R, obj, t, row, c):
                R.send(cell, "setObjectValue:", _value(R, obj, t, row, c))
        cv = view(R, cell)
        x, y, w, h = _cell_rect(R, obj, t, row, i)
        if group:
            x, w = 2.0 + (_indent(t, row) if t.outline else 0.0), v.frame[2] - 4.0
        cv.translates = True
        R.send(cell, "setFrame:", fargs=(x, y - v.frame[1], w, h))
        R.send(rv, "addSubview:", cell)
        cv.placed = True                                  # (as wide as its column, whatever its own constraints)
    if R.responds(t.delegate, "tableView:didAddRowView:forRow:"):
        R.send(t.delegate, "tableView:didAddRowView:forRow:", obj, rv, row)
    _show_selected(R, obj, t, row)


def _place_cells(R: Runtime, obj: int) -> None:
    t = table(R, obj)
    for row, parts in list(t.shown.items()):
        rv = view(R, parts["row"])
        rect = row_rect(R, obj, row)
        if rect != rv.frame:
            R.send(rv.obj, "setFrame:", fargs=rect)
        if bag_value(R, rv.obj, "groupRowStyle"):
            for cell in parts["cells"].values():
                x, y, _w, h = view(R, cell).frame
                R.send(cell, "setFrame:", fargs=(x, y, rect[2] - x - 2.0, h))
            continue
        for i, cell in parts["cells"].items():
            x, y, w, h = _cell_rect(R, obj, t, row, i)
            if view(R, cell).frame != (x, y - rect[1], w, h):
                R.send(cell, "setFrame:", fargs=(x, y - rect[1], w, h))


def fill(R: Runtime, obj: int) -> bool:
    """Make the row views that show (and drop those far away). True if any view was added."""
    t, v = table(R, obj), view(R, obj)
    if not t.dirty or not v.window:
        return False
    t.dirty = False
    if not view_based(R, t):
        return False
    _x, y, _w, h = appkit.visible_rect(R, v)
    first, end = rows_in(R, obj, y, h)
    for r in [r for r in t.shown if r < first - 8 or r >= end + 8]:
        _retire(R, obj, t, r)
    new = [r for r in range(first, end) if r not in t.shown]
    for r in new:
        _new_row(R, obj, t, r)
    return bool(new)


def fill_all(R: Runtime, win: int = 0) -> bool:
    """Before a window is drawn: every table in it has its rows."""
    any_new = False
    for _ in range(3):                                   # laying rows out can show more of them
        again = False
        for obj in list(R.data_cells.get("tables", [])):
            v = view(R, obj)
            if v.window and (not win or v.window == win):
                again |= fill(R, obj)
        any_new |= again
        if not again:
            break
        from .autolayout import layout_window

        for w in {view(R, o).window for o in R.data_cells.get("tables", [])} if not win else (win,):
            if w:
                layout_window(R, window(R, w))
    return any_new


def scrolled(R: Runtime, obj: int) -> None:
    table(R, obj).dirty = True
    gui(R).rows_soon()


# ======================================================================= values

def _gives_values(R: Runtime, obj: int, t: TableState, row: int, col: int) -> bool:
    from .bindings import cell_value

    method_name = "outlineView:objectValueForTableColumn:byItem:" if t.outline else "tableView:objectValueForTableColumn:row:"
    return bool(t.source) and R.responds(t.source, method_name) or cell_value(R, obj, col, row)[0]


def _value(R: Runtime, obj: int, t: TableState, row: int, col: int) -> int:
    from .bindings import cell_value

    found, value = cell_value(R, obj, col, row)
    if found:
        return value
    if t.outline:
        return _ask(R, t.source, "outlineView:objectValueForTableColumn:byItem:", obj, col, t.items[row][0])
    return _ask(R, t.source, "tableView:objectValueForTableColumn:row:", obj, col, row)


def _set_value(R: Runtime, obj: int, t: TableState, row: int, index: int, value: int) -> None:
    from .bindings import set_cell_value

    col = t.columns[index]
    if set_cell_value(R, obj, col, row, value):
        pass
    elif t.outline:
        _ask(R, t.source, "outlineView:setObjectValue:forTableColumn:byItem:", obj, value, col, t.items[row][0])
    else:
        _ask(R, t.source, "tableView:setObjectValue:forTableColumn:row:", obj, value, col, row)
    changed(R, obj)


def prepared_cell(R: Runtime, obj: int, row: int, index: int) -> int:
    """The cell of a cell-based table, holding a row's value and looks."""
    from .bindings import bindings, cell_state

    t = table(R, obj)
    col = t.columns[index]
    cell = _ask(R, t.delegate, "outlineView:dataCellForTableColumn:item:", obj, col, t.items[row][0]) if t.outline else \
        _ask(R, t.delegate, "tableView:dataCellForTableColumn:row:", obj, col, row)
    cell = cell or R.send(col, "dataCellForRow:", row)
    if not cell:
        return 0
    R.send(cell, "setControlView:", 0)
    value = _value(R, obj, t, row, col)
    if R.is_kind(cell, "NSTextFieldCell") or not value or not R.is_kind(value, "NSImage"):
        R.send(cell, "setObjectValue:", value)
    else:
        R.send(cell, "setImage:", value)
    if any((col, name) in bindings(R) for name in ("enabled", "enabled2")):
        R.send(cell, "setEnabled:", int(cell_state(R, obj, col, row, "enabled")))
    R.send(cell, "setHighlighted:", 1 if row in t.selection else 0)
    R.send(cell, "setBackgroundStyle:", 1 if row in t.selection else 0)
    if t.outline:
        _ask(R, t.delegate, "outlineView:willDisplayCell:forTableColumn:item:", obj, cell, col, t.items[row][0])
    else:
        _ask(R, t.delegate, "tableView:willDisplayCell:forTableColumn:row:", obj, cell, col, row)
    return cell


# ======================================================================= selection

def _show_selected(R: Runtime, obj: int, t: TableState, row: int) -> None:
    parts = t.shown.get(row)
    if parts is None:
        return
    on = row in t.selection
    R.send(parts["row"], "setSelected:", int(on))
    R.send(parts["row"], "setEmphasized:", int(on))
    dark = on and bag_value(R, obj, "selectionHighlightStyle") != NONE and \
        R.send(parts["row"], "interiorBackgroundStyle") == 1
    for cell in parts["cells"].values():
        for v in gui(R).walk(cell):
            v.on_dark = dark
        if R.responds(cell, "setBackgroundStyle:"):
            R.send(cell, "setBackgroundStyle:", 1 if dark else 0)


def _note(R: Runtime, obj: int, t: TableState, what: str, info: int = 0) -> None:
    prefix = "NSOutlineView" if t.outline else "NSTableView"
    name = f"{prefix}{what}Notification"
    sel = f"{'outlineView' if t.outline else 'tableView'}{what}:"
    d = t.delegate
    if d and R.responds(d, sel):
        note = R.alloc(R.host("NSNotification"))
        R.state[note] = (new_string(R, name), obj, info)
        R.send(d, sel, note)
    post_notification(R, name, obj, info)


def _selection_changed(R: Runtime, obj: int) -> None:
    from .bindings import table_selection_changed

    t = table(R, obj)
    for row in t.shown:
        _show_selected(R, obj, t, row)
    appkit._changed(R, view(R, obj))
    table_selection_changed(R, obj)
    _note(R, obj, t, "SelectionDidChange")


def select(R: Runtime, obj: int, rows, lead: Optional[int] = None) -> None:
    t = table(R, obj)
    rows = {r for r in rows if 0 <= r < count(R, obj)}
    if lead is not None:
        t.lead = lead
    elif rows:
        t.lead = max(rows)
    if rows != t.selection:
        t.selection = rows
        _selection_changed(R, obj)


def _user_select(R: Runtime, obj: int, rows, lead: int) -> bool:
    """The user picked rows: the delegate may object."""
    t, wanted = table(R, obj), bool(rows)
    d = t.delegate
    name = "outlineView" if t.outline else "tableView"
    if rows == t.selection:
        t.lead = lead
        return True
    ask = "selectionShouldChangeInOutlineView:" if t.outline else "selectionShouldChangeInTableView:"
    if not _ask(R, d, ask, obj, default=1) & 0xFF:
        return False
    proposed = f"{name}:selectionIndexesForProposedSelection:"
    if d and R.responds(d, proposed):
        rows = set(_indexes(R, R.send(d, proposed, obj, new_index_set(R, rows))))
    else:
        sel = f"{name}:shouldSelect{'Item' if t.outline else 'Row'}:"
        if d and R.responds(d, sel):
            rows = {r for r in rows if r in t.selection or
                    R.send(d, sel, obj, t.items[r][0] if t.outline else r) & 0xFF}
    if not rows and (wanted or not t.empty):           # nothing the user picked may be selected
        return False
    select(R, obj, rows, lead)
    return True


@method("NSTableView", "mouseDown:")
def _table_mouse(R, obj, sel):
    from .appkit_events import COMMAND, SHIFT, _info

    t, v, event = table(R, obj), view(R, obj), R.x(2)
    if not v.enabled:
        return
    e = _info(R, event)
    x, y = from_window(R, obj, *e.get("location", (0.0, 0.0)))
    row, col = row_at(R, obj, y), column_at(R, obj, x)
    t.clicked = (row, col)
    if row >= 0 and t.outline and col >= 0 and t.columns[col] == _outline_column(t) and t.items[row][2]:
        left = columns(R, obj)[col][1] + _indent(t, row)
        if left - t.indent <= x < left:
            return _toggle(R, obj, t, row, bool(e.get("flags", 0) & 1 << 19))
    flags = e.get("flags", 0)
    if row < 0:
        if t.empty and not flags & (COMMAND | SHIFT):
            _user_select(R, obj, set(), -1)
    elif flags & SHIFT and t.multiple and t.lead >= 0:
        start = t.anchor if t.anchor >= 0 else t.lead
        _user_select(R, obj, set(range(min(start, row), max(start, row) + 1)), row)
    elif flags & COMMAND:
        rows = t.selection ^ {row}
        _user_select(R, obj, rows if t.multiple else rows - (t.selection - {row}), row)
        t.anchor = row
    else:
        if e.get("clicks", 1) == 1 and not (row in t.selection and len(t.selection) == 1):
            _user_select(R, obj, {row}, row)
        t.anchor = row
    if row >= 0 and col >= 0 and not view_based(R, t) and _click_cell(R, obj, t, row, col):
        return
    if row >= 0 and e.get("clicks", 1) == 1:
        from .appkit_drag import table_drag

        if table_drag(R, obj, t, row, event):
            return
    if e.get("clicks", 1) == 2:
        double = bag_value(R, obj, "doubleAction")
        if double:
            appkit.perform_action(R, R.sel_name(double), v.target, obj)
        elif row >= 0 and col >= 0 and not view_based(R, t):
            edit(R, obj, row, col)
        return
    if v.action:
        appkit.perform_action(R, v.action, v.target, obj)


def _click_cell(R: Runtime, obj: int, t: TableState, row: int, col: int) -> bool:
    """A click on a checkbox or button in a cell-based table."""
    from .appkit_cells import cell_kind

    cell = prepared_cell(R, obj, row, col)
    if not cell or cell_kind(R, cell) not in ("checkbox", "radio", "button") or \
            not R.send(cell, "isEnabled") & 0xFF:
        return False
    if bag_value(R, t.columns[col], "editable", 1) & 0xFF:
        from .foundation import new_number

        on = 0 if R.send(cell, "state") else 1
        _set_value(R, obj, t, row, col, new_number(R, on, "q"))
    action, target = R.send(cell, "action"), R.send(cell, "target")
    if action:
        appkit.perform_action(R, R.sel_name(action), target, obj)
    return True


@method("NSTableView", "keyDown:")
def _table_key(R, obj, sel):
    from .appkit_events import OPTION, SHIFT, _info

    t, e = table(R, obj), _info(R, R.x(2))
    key, n, flags = e.get("plain", ""), count(R, obj), e.get("flags", 0)
    if key in ("\uf700", "\uf701") and n:
        step = -1 if key == "\uf700" else 1
        row = t.lead + step if t.lead >= 0 and t.selection else (n - 1 if step < 0 else 0)
        while 0 <= row < n:
            before = set(t.selection)
            if flags & SHIFT and t.multiple and t.anchor >= 0:
                rows = set(range(min(t.anchor, row), max(t.anchor, row) + 1))
            else:
                rows, t.anchor = {row}, row
            _user_select(R, obj, rows, row)
            if t.selection != before or flags & SHIFT:
                break
            row += step                                  # a row that cannot be selected (a group): the next one
        if 0 <= row < n:
            scroll_to_row(R, obj, row)
        return
    if t.outline and key in ("\uf702", "\uf703") and t.selection:
        for row in sorted(t.selection, reverse=True):
            item, _level, opens, parent = t.items[row]
            is_open = _key(R, t, item) in t.expanded
            if key == "\uf703" and opens and not is_open:
                expand(R, obj, item, bool(flags & OPTION))
            elif key == "\uf702" and is_open:
                collapse(R, obj, item)
            elif key == "\uf702" and parent and len(t.selection) == 1:
                _user_select(R, obj, {row_for(R, obj, parent)}, row_for(R, obj, parent))
        return
    R.send(obj, "keyDown:", R.x(2), cls=R.host("NSControl"))


@method("NSTableView", "acceptsFirstResponder", "isOpaque")
def _table_yes(R, obj, sel):
    R.ret(1)


@method("NSTableView", "isFlipped")
def _table_flipped(R, obj, sel):
    R.ret(1)


def takes_click(R: Runtime, hit: int, ev: dict) -> int:
    """Who gets a click on hit: text in a row is edited only once its row is selected, else the table's."""
    v = view(R, hit)
    if v.kind != "field" or bag_value(R, hit, "bezeled", 1) & 0xFF:
        return hit
    cur = v.superview
    while cur and not R.is_kind(cur, "NSTableView"):
        cur = view(R, cur).superview
    if not cur:
        return hit
    row = row_for_view(R, cur, hit)
    t = table(R, cur)
    return hit if row in t.selection and len(t.selection) == 1 and ev.get("clicks", 1) == 1 else cur


# ---------------------------------------------------------------- editing cells

def edit(R: Runtime, obj: int, row: int, col: int) -> bool:
    """Edit a cell-based table's text cell in place."""
    from .appkit_cells import cell_kind

    t = table(R, obj)
    if not 0 <= row < count(R, obj) or not 0 <= col < len(t.columns):
        return False
    c = t.columns[col]
    cell = prepared_cell(R, obj, row, col)
    if not cell or cell_kind(R, cell) not in ("label", "field") or not bag_value(R, c, "editable", 1) & 0xFF:
        return False
    if not (_ask(R, t.delegate, "outlineView:shouldEditTableColumn:item:", obj, c, t.items[row][0], default=1) if
            t.outline else _ask(R, t.delegate, "tableView:shouldEditTableColumn:row:", obj, c, row, default=1)) & 0xFF:
        return False
    f = R.send(R.send(R.host("NSTextField").addr, "alloc"), "initWithFrame:", fargs=_cell_rect(R, obj, t, row, col))
    R.send(f, "setObjectValue:", _value(R, obj, t, row, c))
    R.send(f, "setDelegate:", t.delegate)
    R.state[("cell-edit", f)] = (obj, row, col)
    R.send(obj, "addSubview:", f, cls=R.host("NSView"))
    R.send(view(R, obj).window, "makeFirstResponder:", f)
    return True


def finish_edit(R: Runtime, field: int, changed_text: bool) -> None:
    obj, row, col = R.state.pop(("cell-edit", field))
    if changed_text and row < count(R, obj):
        _set_value(R, obj, table(R, obj), row, col, R.send(field, "objectValue"))
    win = view(R, obj).window
    R.send(field, "removeFromSuperview")
    if win and R.state.get(("first-responder", win)) == field:
        R.state[("first-responder", win)] = obj
        gui(R).focus(window(R, win), view(R, obj))


@method("NSTableView", "editColumn:row:withEvent:select:")
def _table_edit(R, obj, sel):
    row, col = _i(R.x(3)), _i(R.x(2))
    if view_based(R, table(R, obj)):
        cell = R.send(obj, "viewAtColumn:row:makeIfNecessary:", col, row, 1)
        for v in gui(R).walk(cell) if cell else ():
            if v.kind == "field":
                return R.send(view(R, obj).window, "makeFirstResponder:", v.obj) and None
        return
    edit(R, obj, row, col)


@method("NSTableView", "editedRow", "editedColumn")
def _table_edited(R, obj, sel):
    from .appkit_fields import session

    s = session(R, view(R, obj).window)
    at = R.state.get(("cell-edit", s.v.obj)) if s else None
    R.ret((at[1] if sel == "editedRow" else at[2]) if at and at[0] == obj else NONE)


# ======================================================================= the API

@method("NSTableView", "initWithFrame:")
def _table_init(R, obj, sel):
    R.ret(R.send(obj, "initWithFrame:", fargs=tuple(R.d(i) for i in range(4)), cls=R.host("NSControl")))
    t = table(R, obj)
    if not t.header:
        t.header = R.send(R.send(R.host("NSTableHeaderView").addr, "alloc"), "initWithFrame:",
                          fargs=(0.0, 0.0, 100.0, HEADER))
        R.state[("header-table", t.header)] = obj


@method("NSTableView", "initWithCoder:")
def _table_init_coder(R, obj, sel):
    from .nib import _arch
    from .nibarchive import ObjectRef

    coder = R.x(2)
    R.ret(R.send(obj, "initWithCoder:", coder, cls=R.host("NSControl")))
    t = table(R, obj)
    arch = _arch(R, coder)
    a, load = arch.arch, arch.loader

    def part(key):
        ref = a.get(key)
        return load.decode(ref.index) if isinstance(ref, ObjectRef) else 0
    if a.get("NSRowHeight"):
        t.row_height = float(a.get("NSRowHeight"))
    t.spacing = (float(a.get("NSIntercellSpacingWidth") or 0.0), float(a.get("NSIntercellSpacingHeight") or 0.0)) \
        if a.get("NSIntercellSpacingWidth") is not None or a.get("NSIntercellSpacingHeight") is not None else t.spacing
    flags = int(a.get("NSTvFlags") or 0) & 0xFFFFFFFF
    t.empty, t.multiple = bool(flags & 0x10000000), bool(flags & 0x08000000)
    t.column_selection = bool(flags & 0x04000000)
    t.alternating = bool(flags & 0x00800000)
    t.grid = int(a.get("NSGridStyleMask") or 0)
    t.background, t.grid_color = part("NSBackgroundColor"), part("NSGridColor")
    if a.get("NSColumnAutoresizingStyle") is not None:
        t.column_style = int(a.get("NSColumnAutoresizingStyle"))
    if a.get("NSOutlineViewIndentationPerLevelKey"):
        t.indent = float(a.get("NSOutlineViewIndentationPerLevelKey"))
    bag = _bag(R, obj)
    if a.get("NSTableViewSelectionHighlightStyle") is not None:
        bag["selectionHighlightStyle"] = (int(a.get("NSTableViewSelectionHighlightStyle")) & NONE, 0.0)
    for c in load.items(a.get("NSTableColumns")):
        if c:
            t.columns.append(c)
            R.state[("column-table", c)] = obj
    t.header = part("NSHeaderView")
    if t.header:
        R.state[("header-table", t.header)] = obj
        view(R, t.header).kind = "header"
    nibs = a.get("NSTableViewArchivedReusableViewsKey")
    d = load.a.obj(nibs) if isinstance(nibs, ObjectRef) else None
    if d is not None:                                     # identifier -> NSNib holding the prototype view
        parts = [v for k, v in d.values if isinstance(v, ObjectRef)]
        for k, n in zip(parts[::2], parts[1::2]):
            nib = load.a.obj(n)
            data = load.a.obj(nib.get("NSNibFileData")) if nib is not None and nib.get("NSNibFileData") else None
            raw = data.get("NS.bytes") if data is not None else None
            if raw:
                t.nibs[load.text(k)] = (bytes(raw), load)


@method("NSOutlineView", "initWithFrame:", "initWithCoder:")
def _outline_init(R, obj, sel):
    args = (R.x(2),) if sel == "initWithCoder:" else ()
    R.ret(R.send(obj, sel, *args, fargs=() if args else tuple(R.d(i) for i in range(4)), cls=R.host("NSTableView")))
    table(R, obj).outline = True
    if args:
        from .nib import _arch
        from .nibarchive import ObjectRef

        arch = _arch(R, args[0])
        ref = arch.arch.get("NSOutlineTableColumn") or arch.arch.get("NSOutlineViewOutlineTableColumnKey")
        if isinstance(ref, ObjectRef):
            table(R, obj).outline_column = arch.loader.decode(ref.index)


@method("NSTableView", "setDataSource:", "setDelegate:")
def _table_set_source(R, obj, sel):
    t = table(R, obj)
    if sel == "setDelegate:":
        t.delegate = R.x(2)
        t.offsets = None
        for r in list(t.shown):
            _retire(R, obj, t, r)
        return changed(R, obj)
    t.source = R.x(2)
    reload(R, obj)


@method("NSTableView", "dataSource", "delegate", "headerView")
def _table_get(R, obj, sel):
    t = table(R, obj)
    R.ret({"dataSource": t.source, "delegate": t.delegate, "headerView": t.header}[sel])


@method("NSTableView", "setHeaderView:")
def _table_set_header(R, obj, sel):
    t, new = table(R, obj), R.x(2)
    old, t.header = t.header, new
    if old and old != new:
        R.send(old, "removeFromSuperview")
    if new:
        R.state[("header-table", new)] = obj
        view(R, new).kind = "header"
    scroll = R.send(obj, "enclosingScrollView")
    if scroll:
        R.send(scroll, "tile")


@method("NSTableView", "reloadData")
def _table_reload(R, obj, sel):
    reload(R, obj)


@method("NSTableView", "noteNumberOfRowsChanged", "endUpdates")
def _table_rows_changed(R, obj, sel):
    t = table(R, obj)
    if sel == "endUpdates":
        t.updating = max(0, t.updating - 1)
        if t.updating:
            return
    reload(R, obj)


@method("NSTableView", "beginUpdates")
def _table_begin(R, obj, sel):
    table(R, obj).updating += 1


def _shift(rows: set, at: List[int], sign: int) -> set:
    out = set()
    for r in rows:
        if sign > 0:
            for i in sorted(at):
                r += 1 if i <= r else 0
            out.add(r)
        elif r not in at:
            out.add(r - sum(1 for i in at if i < r))
    return out


@method("NSTableView", "insertRowsAtIndexes:withAnimation:", "removeRowsAtIndexes:withAnimation:")
def _table_insert_rows(R, obj, sel):
    t = table(R, obj)
    count(R, obj)
    t.selection = _shift(t.selection, _indexes(R, R.x(2)), 1 if sel.startswith("insert") else -1)
    if not t.updating:
        reload(R, obj)


@method("NSTableView", "moveRowAtIndex:toIndex:")
def _table_move_row(R, obj, sel):
    t, a, b = table(R, obj), _i(R.x(2)), _i(R.x(3))
    was = a in t.selection
    t.selection = _shift(_shift(t.selection, [a], -1), [b], 1) | ({b} if was else set())
    if not t.updating:
        reload(R, obj)


@method("NSTableView", "reloadDataForRowIndexes:columnIndexes:")
def _table_reload_rows(R, obj, sel):
    t = table(R, obj)
    for r in _indexes(R, R.x(2)):
        _retire(R, obj, t, r)
    changed(R, obj)


@method("NSTableView", "noteHeightOfRowsWithIndexesChanged:")
def _table_heights_changed(R, obj, sel):
    t = table(R, obj)
    t.offsets = None
    fit(R, obj)
    _place_cells(R, obj)
    changed(R, obj)


@method("NSTableView", "numberOfRows")
def _table_count(R, obj, sel):
    R.ret(count(R, obj))


@method("NSTableView", "numberOfColumns")
def _table_column_count(R, obj, sel):
    R.ret(len(table(R, obj).columns))


@method("NSTableView", "tableColumns")
def _table_columns_list(R, obj, sel):
    R.ret(new_array(R, list(table(R, obj).columns)))


def _columns_changed(R: Runtime, obj: int) -> None:
    t = table(R, obj)
    for r in list(t.shown):
        _retire(R, obj, t, r)
    fit(R, obj)
    if t.header:
        appkit._changed(R, view(R, t.header))
    changed(R, obj)


@method("NSTableView", "addTableColumn:")
def _table_add_column(R, obj, sel):
    table(R, obj).columns.append(R.x(2))
    R.state[("column-table", R.x(2))] = obj
    _columns_changed(R, obj)


@method("NSTableView", "removeTableColumn:")
def _table_remove_column(R, obj, sel):
    t = table(R, obj)
    if R.x(2) in t.columns:
        t.columns.remove(R.x(2))
        _columns_changed(R, obj)


@method("NSTableView", "moveColumn:toColumn:")
def _table_move_column(R, obj, sel):
    t, a, b = table(R, obj), _i(R.x(2)), _i(R.x(3))
    if 0 <= a < len(t.columns) and 0 <= b < len(t.columns):
        t.columns.insert(b, t.columns.pop(a))
        _columns_changed(R, obj)


def _find_column(R: Runtime, obj: int, ident: int) -> int:
    want = py_str(R, ident) if ident else ""
    for i, c in enumerate(table(R, obj).columns):
        name = R.send(c, "identifier")
        if name and py_str(R, name) == want:
            return i
    return -1


@method("NSTableView", "tableColumnWithIdentifier:")
def _table_column_named(R, obj, sel):
    i = _find_column(R, obj, R.x(2))
    R.ret(table(R, obj).columns[i] if i >= 0 else 0)


@method("NSTableView", "columnWithIdentifier:")
def _table_column_index(R, obj, sel):
    R.ret(_find_column(R, obj, R.x(2)) & NONE)


def sort_prototype(R: Runtime, col: int) -> int:
    """What a click on the column's header sorts by: its prototype, or its binding's key."""
    from .bindings import column_order

    proto = bag_value(R, col, "sortDescriptorPrototype")
    if not proto:
        proto = column_order(R, col)
        if proto:
            _bag(R, col)["sortDescriptorPrototype"] = (proto, 0.0)
    return proto


def column_at(R: Runtime, obj: int, x: float) -> int:
    return next((i for i, (_c, cx, cw) in enumerate(columns(R, obj)) if cx <= x < cx + cw), -1)


@method("NSTableView", "rowAtPoint:")
def _table_row_at(R, obj, sel):
    R.ret(row_at(R, obj, R.d(1)) & NONE)


@method("NSTableView", "columnAtPoint:")
def _table_column_at(R, obj, sel):
    R.ret(column_at(R, obj, R.d(0)) & NONE)


@method("NSTableView", "rectOfRow:")
def _table_row_rect(R, obj, sel):
    R.ret_d(*row_rect(R, obj, _i(R.x(2))))


@method("NSTableView", "rectOfColumn:")
def _table_column_rect(R, obj, sel):
    cols, i = columns(R, obj), _i(R.x(2))
    R.ret_d(*((cols[i][1], 0.0, cols[i][2], total_height(R, obj)) if 0 <= i < len(cols) else (0.0,) * 4))


@method("NSTableView", "frameOfCellAtColumn:row:")
def _table_cell_frame(R, obj, sel):
    row = _i(R.x(3))
    ok = 0 <= row < count(R, obj)
    R.ret_d(*(_cell_rect(R, obj, table(R, obj), row, _i(R.x(2))) if ok else (0.0,) * 4))


@method("NSTableView", "rowsInRect:")
def _table_rows_in(R, obj, sel):
    a, b = rows_in(R, obj, R.d(1), R.d(3))
    R.ret(a)
    R.m.set_x(1, b - a)


@method("NSTableView", "columnIndexesInRect:")
def _table_columns_in(R, obj, sel):
    x, w = R.d(0), R.d(2)
    R.ret(new_index_set(R, [i for i, (_c, cx, cw) in enumerate(columns(R, obj)) if cx + cw > x and cx < x + w]))


@method("NSTableView", "intrinsicContentSize")
def _table_intrinsic(R, obj, sel):
    R.ret_d(-1.0, total_height(R, obj))


@method("NSTableView", "rowHeight")
def _table_row_height(R, obj, sel):
    R.ret_d(table(R, obj).row_height)


@method("NSTableView", "setRowHeight:")
def _table_set_row_height(R, obj, sel):
    table(R, obj).row_height = max(1.0, R.d(0))
    _table_heights_changed(R, obj, sel)


@method("NSTableView", "intercellSpacing")
def _table_spacing(R, obj, sel):
    R.ret_d(*table(R, obj).spacing)


@method("NSTableView", "setIntercellSpacing:")
def _table_set_spacing(R, obj, sel):
    table(R, obj).spacing = (R.d(0), R.d(1))
    _table_heights_changed(R, obj, sel)


@method("NSTableView", "selectedRow", "clickedRow", "clickedColumn", "selectedColumn")
def _table_selected_row(R, obj, sel):
    t = table(R, obj)
    if sel == "selectedRow":
        return R.ret((t.lead if t.lead in t.selection else max(t.selection, default=-1)) & NONE)
    if sel == "selectedColumn":
        return R.ret(max(t.selected_columns, default=-1) & NONE)
    R.ret(t.clicked[0 if sel == "clickedRow" else 1] & NONE)


@method("NSTableView", "selectedRowIndexes", "selectedColumnIndexes")
def _table_selected_rows(R, obj, sel):
    t = table(R, obj)
    R.ret(new_index_set(R, t.selection if "Row" in sel else t.selected_columns))


@method("NSTableView", "numberOfSelectedRows", "numberOfSelectedColumns")
def _table_selected_count(R, obj, sel):
    t = table(R, obj)
    R.ret(len(t.selection if "Rows" in sel else t.selected_columns))


@method("NSTableView", "isRowSelected:", "isColumnSelected:")
def _table_is_selected(R, obj, sel):
    t = table(R, obj)
    R.ret(1 if R.x(2) in (t.selection if "Row" in sel else t.selected_columns) else 0)


@method("NSTableView", "selectRowIndexes:byExtendingSelection:")
def _table_select_rows(R, obj, sel):
    rows = set(_indexes(R, R.x(2)))
    t = table(R, obj)
    if R.x(3) & 0xFF:
        rows |= t.selection
    elif rows and not t.multiple:
        rows = {min(rows)}
    if rows:
        t.anchor = min(rows)
    select(R, obj, rows)


@method("NSTableView", "deselectAll:", "selectAll:", "deselectRow:", "selectRow:byExtendingSelection:")
def _table_select_all(R, obj, sel):
    t = table(R, obj)
    if sel == "selectAll:":
        if t.multiple:
            _user_select(R, obj, set(range(count(R, obj))), count(R, obj) - 1)
    elif sel == "deselectAll:":
        if t.empty:
            select(R, obj, set())
    elif sel == "deselectRow:":
        select(R, obj, t.selection - {_i(R.x(2))})
    else:
        select(R, obj, {_i(R.x(2))} | (t.selection if R.x(3) & 0xFF else set()))


def scroll_to_row(R: Runtime, obj: int, row: int) -> None:
    from .appkit_scroll import scroll_rect

    if 0 <= row < count(R, obj):
        fit(R, obj)
        x = appkit.visible_rect(R, view(R, obj))[0]
        _x, y, _w, h = row_rect(R, obj, row)
        scroll_rect(R, obj, (x, y, 1.0, h))


@method("NSTableView", "scrollRowToVisible:")
def _table_scroll_row(R, obj, sel):
    scroll_to_row(R, obj, _i(R.x(2)))


@method("NSTableView", "scrollColumnToVisible:")
def _table_scroll_column(R, obj, sel):
    from .appkit_scroll import scroll_rect

    cols, i = columns(R, obj), _i(R.x(2))
    if 0 <= i < len(cols):
        scroll_rect(R, obj, (cols[i][1], appkit.visible_rect(R, view(R, obj))[1], cols[i][2], 1.0))


@method("NSTableView", "sizeToFit", "sizeLastColumnToFit", "tile")
def _table_tile(R, obj, sel):
    if sel != "tile":
        resize_columns(R, obj, 1 if sel == "sizeToFit" else 4)
    fit(R, obj)


for _name, _attr in (("allowsMultipleSelection", "multiple"), ("allowsEmptySelection", "empty"),
                     ("allowsColumnSelection", "column_selection"),
                     ("usesAlternatingRowBackgroundColors", "alternating"), ("gridStyleMask", "grid"),
                     ("gridColor", "grid_color"), ("backgroundColor", "background"),
                     ("columnAutoresizingStyle", "column_style")):
    def _get(R, obj, sel, _attr=_attr):
        got = getattr(table(R, obj), _attr)
        if _attr in ("background", "grid_color") and not got:
            got = appkit._color(R, (1.0, 1.0, 1.0, 1.0) if _attr == "background" else (0.85, 0.85, 0.85, 1.0))
        R.ret(int(got))

    def _set(R, obj, sel, _attr=_attr):
        old = getattr(table(R, obj), _attr)
        setattr(table(R, obj), _attr, bool(R.x(2) & 0xFF) if isinstance(old, bool) else R.x(2))
        appkit._changed(R, view(R, obj))
    method("NSTableView", _name)(_get)
    method("NSTableView", f"set{_name[0].upper()}{_name[1:]}:")(_set)


@method("NSTableView", "sortDescriptors")
def _table_sort(R, obj, sel):
    R.ret(table(R, obj).sort or new_array(R, []))


@method("NSTableView", "setSortDescriptors:")
def _table_set_sort(R, obj, sel):
    t, new = table(R, obj), R.x(2)
    old = t.sort or new_array(R, [])
    if old == new or R.send(old, "isEqual:", new) & 0xFF:
        return
    from .bindings import table_order_changed

    t.sort = R.send(new, "copy") if new else 0
    table_order_changed(R, obj, t.sort)
    _ask(R, t.source, "outlineView:sortDescriptorsDidChange:" if t.outline else "tableView:sortDescriptorsDidChange:",
         obj, old)
    if t.header:
        appkit._changed(R, view(R, t.header))


@method("NSTableView", "preparedCellAtColumn:row:")
def _table_prepared(R, obj, sel):
    R.ret(prepared_cell(R, obj, _i(R.x(3)), _i(R.x(2))))


@method("NSTableView", "highlightedTableColumn")
def _table_highlighted(R, obj, sel):
    R.ret(bag_value(R, obj, "highlightedTableColumn"))


@method("NSTableView", "setIndicatorImage:inTableColumn:")
def _table_indicator(R, obj, sel):
    R.state[("indicator", R.x(3))] = R.x(2)


# ---------------------------------------------------------------- views

@method("NSTableView", "makeViewWithIdentifier:owner:")
def _table_make_view(R, obj, sel):
    t, name, owner = table(R, obj), py_str(R, R.x(2)) if R.x(2) else "", R.x(3)
    spare = t.pool.get(name)
    if spare:
        v = spare.pop()
        if R.responds(v, "prepareForReuse"):
            R.send(v, "prepareForReuse")
        return R.ret(v)
    nib = t.nibs.get(name)
    if nib is None:
        return R.ret(0)
    v = _from_nib(R, nib, owner)
    if v:
        R.send(v, "setIdentifier:", new_string(R, name))
    R.ret(v)


def _from_nib(R: Runtime, nib, owner: int) -> int:
    """The view in a prototype nib: (archive bytes, the loader of the nib it was in), or an NSNib."""
    from .nib import NibLoader
    from .nibarchive import parse_nib

    if isinstance(nib, tuple):
        raw, outer = nib
        archive = R.data_cells.setdefault("prototype-nibs", {}).get(raw)
        if archive is None:
            archive = R.data_cells["prototype-nibs"][raw] = parse_nib(raw)
        top = NibLoader(R, archive, owner, outer.bundle_path, nib_dir=outer.nib_dir).instantiate()
    else:
        out = R.m.libc.malloc_(8)
        R.m.put_u64(out, 0)
        R.send(nib, "instantiateWithOwner:topLevelObjects:", owner, out)
        array = R.m.u64(out)
        top = list(R.state.get(array) or []) if array else []
    return next((v for v in top if v and R.is_kind(v, "NSView")), 0)


@method("NSTableView", "registerNib:forIdentifier:")
def _table_register(R, obj, sel):
    t, name = table(R, obj), py_str(R, R.x(3))
    if R.x(2):
        t.nibs[name] = R.x(2)
    else:
        t.nibs.pop(name, None)


@method("NSTableView", "rowViewAtRow:makeIfNecessary:")
def _table_row_view(R, obj, sel):
    t, row, make = table(R, obj), _i(R.x(2)), R.x(3) & 0xFF
    if row not in t.shown and make and 0 <= row < count(R, obj) and view_based(R, t):
        _new_row(R, obj, t, row)
    R.ret(t.shown[row]["row"] if row in t.shown else 0)


@method("NSTableView", "viewAtColumn:row:makeIfNecessary:")
def _table_view_at(R, obj, sel):
    col, row, make = _i(R.x(2)), _i(R.x(3)), R.x(4) & 0xFF
    t = table(R, obj)
    fill(R, obj)
    R.send(obj, "rowViewAtRow:makeIfNecessary:", row, make)
    R.ret(t.shown[row]["cells"].get(col, 0) if row in t.shown else 0)


def row_for_view(R: Runtime, obj: int, v: int, which: int = 1) -> int:
    while v:
        at = R.state.get(("table-row", v))
        if at and at[0] == obj:
            return at[which]
        v = view(R, v).superview
    return -1


@method("NSTableView", "rowForView:", "columnForView:")
def _table_row_for_view(R, obj, sel):
    R.ret(row_for_view(R, obj, R.x(2), 1 if sel == "rowForView:" else 2) & NONE)


@method("NSTableView", "enumerateAvailableRowViewsUsingBlock:")
def _table_each_row(R, obj, sel):
    block = R.x(2)
    for row, parts in sorted(table(R, obj).shown.items()):
        call_block(R, block, parts["row"], row)


@method("NSTableView", "registeredNibsByIdentifier")
def _table_registered(R, obj, sel):
    nibs = table(R, obj).nibs
    R.ret(new_dictionary(R, [(new_string(R, k), n) for k, n in nibs.items() if isinstance(n, int)]))


@method("NSTableView", "beginUpdatesAndReload", "setDropRow:dropOperation:", "drawRow:clipRect:",
        "highlightSelectionInClipRect:", "drawBackgroundInClipRect:", "drawGridInClipRect:", "viewWillDraw",
        "cancelOperation:", "drawRow:clipRect:", "hideRowsAtIndexes:withAnimation:", "unhideRowsAtIndexes:withAnimation:",
        "setDraggingSourceOperationMask:forLocal:", "performClickOnCellAtColumn:row:", "closeSwipeActions")
def _table_nothing(R, obj, sel):
    pass


# ======================================================================= NSTableColumn

@method("NSTableColumn", "initWithIdentifier:")
def _column_init(R, obj, sel):
    _bag(R, obj)["identifier"] = (R.x(2), 0.0)
    R.ret(obj)


@method("NSTableColumn", "init")
def _column_plain_init(R, obj, sel):
    R.ret(obj)


@method("NSTableColumn", "initWithCoder:")
def _column_init_coder(R, obj, sel):
    from .nib import _arch
    from .nibarchive import ObjectRef

    arch = _arch(R, R.x(2))
    a, load, bag = arch.arch, arch.loader, _bag(R, obj)
    if a.get("NSIdentifier") is not None:
        bag["identifier"] = (new_string(R, load.text(a.get("NSIdentifier"))), 0.0)
    for key, name in (("NSWidth", "width"), ("NSMinWidth", "minWidth"), ("NSMaxWidth", "maxWidth")):
        if a.get(key) is not None:
            bag[name] = (0, float(a.get(key)))
    bag["editable"] = (int(bool(a.get("NSIsEditable"))), 0.0)
    bag["hidden"] = (int(bool(a.get("NSHidden"))), 0.0)
    if a.get("NSResizingMask") is not None:
        bag["resizingMask"] = (int(a.get("NSResizingMask")), 0.0)
    for key, name in (("NSSortDescriptorPrototype", "sortDescriptorPrototype"), ("NSHeaderCell", "headerCell"),
                      ("NSDataCell", "dataCell"), ("NSHeaderToolTip", "headerToolTip")):
        if isinstance(a.get(key), ObjectRef):
            bag[name] = (load.decode(a.get(key).index), 0.0)
    R.ret(obj)


@method("NSTableColumn", "identifier")
def _column_identifier(R, obj, sel):
    got = bag_value(R, obj, "identifier")
    if not got:                                      # AppKit names a column that has no identifier
        got = new_string(R, f"AutomaticTableColumnIdentifier.{obj:x}")
        _bag(R, obj)["identifier"] = (got, 0.0)
    R.ret(got)


@method("NSTableColumn", "width", "minWidth", "maxWidth")
def _column_width(R, obj, sel):
    default = {"width": 100.0, "minWidth": 10.0, "maxWidth": 3.4e38}[sel]
    R.ret_d(_bag(R, obj).get(sel, (0, default))[1])


@method("NSTableColumn", "setWidth:")
def _column_set_width(R, obj, sel):
    bag, w = _bag(R, obj), R.d(0)
    w = max(bag.get("minWidth", (0, 0.0))[1], min(bag.get("maxWidth", (0, 1e6))[1], w))
    if bag.get("width", (0, 100.0))[1] == w and "width" in bag:
        return
    bag["width"] = (0, w)
    t = R.state.get(("column-table", obj))
    if t:
        fit(R, t)
        _place_cells(R, t)
        changed(R, t)
        _note(R, t, table(R, t), "ColumnDidResize", new_dictionary(R, [(new_string(R, "NSTableColumn"), obj)]))


@method("NSTableColumn", "setHidden:")
def _column_set_hidden(R, obj, sel):
    _bag(R, obj)["hidden"] = (R.x(2) & 0xFF, 0.0)
    t = R.state.get(("column-table", obj))
    if t:
        _columns_changed(R, t)


@method("NSTableColumn", "isHidden", "isEditable", "resizingMask", "sortDescriptorPrototype", "headerToolTip")
def _column_flags(R, obj, sel):
    key = sel[2].lower() + sel[3:] if sel.startswith("is") else sel
    R.ret(bag_value(R, obj, key, {"editable": 1, "resizingMask": 3}.get(key, 0)))


@method("NSTableColumn", "tableView")
def _column_table(R, obj, sel):
    R.ret(R.state.get(("column-table", obj), 0))


@method("NSTableColumn", "headerCell", "dataCell")
def _column_cell(R, obj, sel):
    bag = _bag(R, obj)
    if not bag.get(sel, (0,))[0]:
        cls = "NSTableHeaderCell" if sel == "headerCell" else "NSTextFieldCell"
        bag[sel] = (R.send(R.send(R.host(cls).addr, "alloc"), "init"), 0.0)
    R.ret(bag[sel][0])


@method("NSTableColumn", "setHeaderCell:", "setDataCell:")
def _column_set_cell(R, obj, sel):
    _bag(R, obj)["headerCell" if "Header" in sel else "dataCell"] = (R.x(2), 0.0)


@method("NSTableColumn", "dataCellForRow:")
def _column_cell_for(R, obj, sel):
    R.ret(R.send(obj, "dataCell"))


@method("NSTableColumn", "title")
def _column_title(R, obj, sel):
    R.ret(R.send(R.send(obj, "headerCell"), "stringValue"))


@method("NSTableColumn", "setTitle:")
def _column_set_title(R, obj, sel):
    R.send(R.send(obj, "headerCell"), "setStringValue:", R.x(2))
    t = R.state.get(("column-table", obj))
    if t and table(R, t).header:
        appkit._changed(R, view(R, table(R, t).header))


@method("NSTableColumn", "sizeToFit")
def _column_size_to_fit(R, obj, sel):
    title = py_str(R, R.send(obj, "title") or 0) if R.send(obj, "title") else ""
    R.send(obj, "setWidth:", fargs=(gui(R).text_width(title, (11.0, False)) + 12.0,))


# ======================================================================= the header

@method("NSTableHeaderView", "initWithFrame:", "initWithCoder:")
def _header_init(R, obj, sel):
    args = (R.x(2),) if sel == "initWithCoder:" else ()
    R.ret(R.send(obj, sel, *args, fargs=() if args else tuple(R.d(i) for i in range(4)), cls=R.host("NSView")))
    v = view(R, obj)
    v.kind, v.flipped = "header", True


@method("NSTableHeaderView", "tableView")
def _header_table(R, obj, sel):
    R.ret(R.state.get(("header-table", obj), 0))


@method("NSTableHeaderView", "setTableView:")
def _header_set_table(R, obj, sel):
    R.state[("header-table", obj)] = R.x(2)


@method("NSTableHeaderView", "headerRectOfColumn:")
def _header_rect(R, obj, sel):
    t = R.state.get(("header-table", obj), 0)
    cols, i = columns(R, t) if t else [], _i(R.x(2))
    R.ret_d(*((cols[i][1], 0.0, cols[i][2], view(R, obj).frame[3]) if 0 <= i < len(cols) else (0.0,) * 4))


@method("NSTableHeaderView", "columnAtPoint:")
def _header_column_at(R, obj, sel):
    t = R.state.get(("header-table", obj), 0)
    R.ret((column_at(R, t, R.d(0)) if t else -1) & NONE)


@method("NSTableHeaderView", "mouseDown:")
def _header_mouse(R, obj, sel):
    from .appkit_events import DRAGGED, UP, _info, next_event

    tab = R.state.get(("header-table", obj), 0)
    if not tab:
        return
    t = table(R, tab)
    x = from_window(R, obj, *_info(R, R.x(2))["location"])[0]
    cols = columns(R, tab)
    for i, (c, cx, cw) in enumerate(cols):                 # near a right edge: resize that column
        if cw and abs(x - (cx + cw)) <= 3 and bag_value(R, c, "resizingMask", 3) & 2:
            start = column_width(R, c)
            while True:
                ev = next_event(R, 1 << DRAGGED | 1 << UP, None, True)
                if not ev or _info(R, ev)["type"] == UP:
                    return
                R.send(c, "setWidth:", fargs=(start + from_window(R, obj, *_info(R, ev)["location"])[0] - x,))
                appkit._changed(R, view(R, obj))
    i = column_at(R, tab, x)
    if i >= 0:
        click_header(R, tab, t, i)


def click_header(R: Runtime, obj: int, t: TableState, index: int) -> None:
    c = t.columns[index]
    name = "outlineView" if t.outline else "tableView"
    _ask(R, t.delegate, f"{name}:mouseDownInHeaderOfTableColumn:", obj, c)
    proto = sort_prototype(R, c)
    if proto:
        now = R.state.get(t.sort) or [] if t.sort else []
        first = now[0] if now else 0
        same = first and py_str(R, R.send(first, "key") or 0) == py_str(R, R.send(proto, "key") or 0)
        new = R.send(first, "reversedSortDescriptor") if same else proto
        rest = [d for d in now if d != first and py_str(R, R.send(d, "key") or 0) != py_str(R, R.send(new, "key") or 0)]
        if not same and first:
            rest.insert(0, first)
        R.send(obj, "setSortDescriptors:", new_array(R, [new] + rest))
    _ask(R, t.delegate, f"{name}:didClickTableColumn:", obj, c)


# ======================================================================= NSTableRowView, NSTableCellView

@method("NSTableRowView", "initWithFrame:", "initWithCoder:")
def _row_init(R, obj, sel):
    args = (R.x(2),) if sel == "initWithCoder:" else ()
    R.ret(R.send(obj, sel, *args, fargs=() if args else tuple(R.d(i) for i in range(4)), cls=R.host("NSView")))
    v = view(R, obj)
    v.kind, v.flipped = "row", True


@method("NSTableRowView", "setSelected:", "setEmphasized:", "setGroupRowStyle:", "setBackgroundColor:",
        "setSelectionHighlightStyle:", "setNextRowSelected:", "setPreviousRowSelected:", "setFloating:")
def _row_set(R, obj, sel):
    R.state.setdefault(("props", obj), {})[sel[3].lower() + sel[4:-1]] = (R.x(2), 0.0)
    appkit._changed(R, view(R, obj))


@method("NSTableRowView", "isSelected", "isEmphasized", "isGroupRowStyle", "isNextRowSelected",
        "isPreviousRowSelected", "isFloating", "selectionHighlightStyle", "backgroundColor")
def _row_get(R, obj, sel):
    key = sel[2].lower() + sel[3:] if sel.startswith("is") else sel
    R.ret(bag_value(R, obj, key) & (0xFF if sel.startswith("is") else NONE))


@method("NSTableRowView", "interiorBackgroundStyle")
def _row_style(R, obj, sel):
    R.ret(1 if bag_value(R, obj, "selected") & 0xFF and bag_value(R, obj, "emphasized") & 0xFF else 0)


@method("NSTableRowView", "viewAtColumn:")
def _row_view_at(R, obj, sel):
    at = R.state.get(("table-row", obj))
    parts = table(R, at[0]).shown.get(at[1]) if at else None
    R.ret(parts["cells"].get(_i(R.x(2)), 0) if parts else 0)


@method("NSTableRowView", "numberOfColumns")
def _row_columns(R, obj, sel):
    at = R.state.get(("table-row", obj))
    R.ret(len(table(R, at[0]).columns) if at else 0)


@method("NSTableRowView", "drawBackgroundInRect:")
def _row_background(R, obj, sel):
    p = appkit.painter(R)
    at, v = R.state.get(("table-row", obj)), view(R, obj)
    color = bag_value(R, obj, "backgroundColor")
    if p is None:
        return
    if color:
        p.fill_rect((0.0, 0.0, v.frame[2], v.frame[3]), _color_rgba(R, color))
    elif at and bag_value(R, obj, "groupRowStyle"):
        p.fill_rect((0.0, 0.0, v.frame[2], v.frame[3]), (0.95, 0.95, 0.95, 1.0))


@method("NSTableRowView", "drawSelectionInRect:")
def _row_selection(R, obj, sel):
    from .gui.draw import ACCENT

    p, v = appkit.painter(R), view(R, obj)
    if p is not None:
        p.fill_rect((0.0, 0.0, v.frame[2], v.frame[3]),
                    ACCENT if bag_value(R, obj, "emphasized") & 0xFF else (0.82, 0.82, 0.82, 1.0))


@method("NSTableRowView", "drawSeparatorInRect:", "drawDraggingDestinationFeedbackInRect:")
def _row_nothing(R, obj, sel):
    pass


@method("NSTableRowView", "drawRect:")
def _row_draw(R, obj, sel):
    v = view(R, obj)
    if appkit.painter(R) is not None:
        _draw_row(R, v, appkit.painter(R))


@method("NSTableCellView", "initWithCoder:")
def _cell_view_coder(R, obj, sel):
    R.ret(R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSView")))


@method("NSTableCellView", "textField", "imageView", "objectValue", "rowSizeStyle", "backgroundStyle")
def _cell_view_get(R, obj, sel):
    got = bag_value(R, obj, sel) or R.state.get(("outlets", obj), {}).get(sel, 0)
    R.ret(got)


@method("NSTableCellView", "setTextField:", "setImageView:", "setRowSizeStyle:", "setBackgroundStyle:")
def _cell_view_set(R, obj, sel):
    _bag(R, obj)[sel[3].lower() + sel[4:-1]] = (R.x(2), 0.0)


@method("NSTableCellView", "setObjectValue:")
def _cell_view_set_value(R, obj, sel):
    value, key = R.x(2), new_string(R, "objectValue")
    R.send(obj, "willChangeValueForKey:", key)
    _bag(R, obj)["objectValue"] = (value, 0.0)
    R.send(obj, "didChangeValueForKey:", key)


# ======================================================================= NSOutlineView

def row_for(R: Runtime, obj: int, item: int) -> int:
    t = table(R, obj)
    count(R, obj)
    for r, it in enumerate(t.items):
        if it[0] == item:
            return r
    if item and (R.is_kind(item, "NSString") or R.is_kind(item, "NSNumber") or R.is_kind(item, "NSURL")):
        return next((r for r, it in enumerate(t.items) if it[0] and R.send(it[0], "isEqual:", item) & 0xFF), -1)
    return -1


def _item_note(R: Runtime, obj: int, t: TableState, what: str, item: int) -> None:
    _note(R, obj, t, what, new_dictionary(R, [(new_string(R, "NSObject"), item)]))


def _keep_rows(R: Runtime, obj: int, t: TableState, change) -> None:
    """Rows come and go; the selected items stay selected."""
    chosen = [t.items[r][0] for r in sorted(t.selection) if r < len(t.items)]
    before = len(chosen)
    lead = t.items[t.lead][0] if 0 <= t.lead < len(t.items) else 0
    t.selection = set()
    change()
    t.rows = t.offsets = None
    count(R, obj)
    where = {it[0]: r for r, it in enumerate(t.items)}
    t.selection = {where[i] for i in chosen if i in where}
    t.lead = where.get(lead, max(t.selection, default=-1))
    keep = set(t.selection)
    for r in list(t.shown):
        _retire(R, obj, t, r)
    reload(R, obj)
    t.selection = keep
    if len(keep) != before:
        _selection_changed(R, obj)


def expand(R: Runtime, obj: int, item: int, children: bool = False) -> None:
    t = table(R, obj)
    count(R, obj)
    src = t.source
    if item:
        if not _ask(R, src, "outlineView:isItemExpandable:", obj, item) & 0xFF:
            return
        if _key(R, t, item) not in t.expanded:
            if not _ask(R, t.delegate, "outlineView:shouldExpandItem:", obj, item, default=1) & 0xFF:
                return
            _item_note(R, obj, t, "ItemWillExpand", item)
            _keep_rows(R, obj, t, lambda: t.expanded.add(item))
            _item_note(R, obj, t, "ItemDidExpand", item)
    if children or not item:
        n = _i(_ask(R, src, "outlineView:numberOfChildrenOfItem:", obj, item))
        for i in range(max(0, n)):
            child = R.send(src, "outlineView:child:ofItem:", obj, i, item)
            if _ask(R, src, "outlineView:isItemExpandable:", obj, child) & 0xFF:
                expand(R, obj, child, children)


def collapse(R: Runtime, obj: int, item: int, children: bool = False) -> None:
    t = table(R, obj)
    count(R, obj)
    if not item:
        for e in [it[0] for it in t.items if it[1] == 0]:
            collapse(R, obj, e, children)
        return
    k = _key(R, t, item)
    if k not in t.expanded:
        return
    if not _ask(R, t.delegate, "outlineView:shouldCollapseItem:", obj, item, default=1) & 0xFF:
        return
    if children:
        for it in list(t.items):
            if it[3] == item:
                collapse(R, obj, it[0], True)
    _item_note(R, obj, t, "ItemWillCollapse", item)
    _keep_rows(R, obj, t, lambda: t.expanded.discard(k))
    _item_note(R, obj, t, "ItemDidCollapse", item)


def _toggle(R: Runtime, obj: int, t: TableState, row: int, children: bool) -> None:
    item = t.items[row][0]
    (collapse if _key(R, t, item) in t.expanded else expand)(R, obj, item, children)


@method("NSOutlineView", "expandItem:", "expandItem:expandChildren:", "collapseItem:", "collapseItem:collapseChildren:")
def _outline_expand(R, obj, sel):
    children = sel.count(":") == 2 and bool(R.x(3) & 0xFF)
    (expand if sel.startswith("expand") else collapse)(R, obj, R.x(2), children)


@method("NSOutlineView", "isItemExpanded:")
def _outline_expanded(R, obj, sel):
    t = table(R, obj)
    R.ret(1 if not R.x(2) or _key(R, t, R.x(2)) in t.expanded else 0)


@method("NSOutlineView", "isExpandable:")
def _outline_expandable(R, obj, sel):
    R.ret(_ask(R, table(R, obj).source, "outlineView:isItemExpandable:", obj, R.x(2)) & 0xFF)


@method("NSOutlineView", "itemAtRow:")
def _outline_item(R, obj, sel):
    row = _i(R.x(2))
    R.ret(table(R, obj).items[row][0] if 0 <= row < count(R, obj) else 0)


@method("NSOutlineView", "rowForItem:")
def _outline_row(R, obj, sel):
    R.ret(row_for(R, obj, R.x(2)) & NONE)


@method("NSOutlineView", "levelForRow:", "levelForItem:")
def _outline_level(R, obj, sel):
    row = _i(R.x(2)) if sel == "levelForRow:" else row_for(R, obj, R.x(2))
    R.ret(table(R, obj).items[row][1] if 0 <= row < count(R, obj) else NONE)


@method("NSOutlineView", "parentForItem:")
def _outline_parent(R, obj, sel):
    row = row_for(R, obj, R.x(2)) if R.x(2) else -1
    R.ret(table(R, obj).items[row][3] if row >= 0 else 0)


@method("NSOutlineView", "numberOfChildrenOfItem:")
def _outline_children(R, obj, sel):
    R.ret(_ask(R, table(R, obj).source, "outlineView:numberOfChildrenOfItem:", obj, R.x(2)))


@method("NSOutlineView", "child:ofItem:")
def _outline_child(R, obj, sel):
    R.ret(_ask(R, table(R, obj).source, "outlineView:child:ofItem:", obj, R.x(2), R.x(3)))


@method("NSOutlineView", "childIndexForItem:")
def _outline_child_index(R, obj, sel):
    t, row = table(R, obj), row_for(R, obj, R.x(2))
    if row < 0:
        return R.ret(NONE)
    parent = t.items[row][3]
    R.ret([it[0] for it in t.items if it[3] == parent].index(t.items[row][0]))


@method("NSOutlineView", "reloadItem:", "reloadItem:reloadChildren:")
def _outline_reload_item(R, obj, sel):
    t = table(R, obj)
    if sel == "reloadItem:" or not R.x(3) & 0xFF and R.x(2):
        row = row_for(R, obj, R.x(2))
        if row >= 0:
            _retire(R, obj, t, row)
            item, level, _o, parent = t.items[row]
            opens = bool(_ask(R, t.source, "outlineView:isItemExpandable:", obj, item) & 0xFF)
            t.items[row] = (item, level, opens, parent)
        return changed(R, obj)
    count(R, obj)
    _keep_rows(R, obj, t, lambda: None)


@method("NSOutlineView", "reloadData")
def _outline_reload(R, obj, sel):
    t = table(R, obj)
    if t.rows is None:
        return reload(R, obj)
    reload(R, obj)


@method("NSOutlineView", "insertItemsAtIndexes:inParent:withAnimation:",
        "removeItemsAtIndexes:inParent:withAnimation:", "moveItemAtIndex:inParent:toIndex:inParent:")
def _outline_change_items(R, obj, sel):
    t = table(R, obj)
    if t.updating:
        return
    count(R, obj)
    _keep_rows(R, obj, t, lambda: None)


@method("NSOutlineView", "outlineTableColumn")
def _outline_get_column(R, obj, sel):
    R.ret(_outline_column(table(R, obj)))


@method("NSOutlineView", "setOutlineTableColumn:")
def _outline_set_column(R, obj, sel):
    table(R, obj).outline_column = R.x(2)


@method("NSOutlineView", "indentationPerLevel")
def _outline_indent(R, obj, sel):
    R.ret_d(table(R, obj).indent)


@method("NSOutlineView", "setIndentationPerLevel:")
def _outline_set_indent(R, obj, sel):
    table(R, obj).indent = R.d(0)
    _place_cells(R, obj)
    changed(R, obj)


@method("NSOutlineView", "frameOfOutlineCellAtRow:")
def _outline_triangle_rect(R, obj, sel):
    row = _i(R.x(2))
    t = table(R, obj)
    if not 0 <= row < count(R, obj) or not t.items[row][2]:
        return R.ret_d(0.0, 0.0, 0.0, 0.0)
    _x, y, _w, h = row_rect(R, obj, row)
    left = next((x for c, x, _cw in columns(R, obj) if c == _outline_column(t)), 0.0)
    R.ret_d(left + _indent(t, row) - t.indent, y, t.indent, h)


# ======================================================================= drawing

def _triangle(p, x: float, y: float, is_open: bool, color) -> None:
    """A disclosure triangle centred on (x, y)."""
    p.polygon([(x - 4, y - 2), (x + 4, y - 2), (x, y + 3)] if is_open else [(x - 2, y - 4), (x + 3, y), (x - 2, y + 4)],
              color)


def _draw_row(R, v, p) -> None:
    from .gui.draw import WHITE

    at = R.state.get(("table-row", v.obj))
    rect = (0.0, 0.0, v.frame[2], v.frame[3])
    R.send(v.obj, "drawBackgroundInRect:", fargs=rect)
    if bag_value(R, v.obj, "selected") & 0xFF:
        R.send(v.obj, "drawSelectionInRect:", fargs=rect)
    if not at:
        return
    t, row = table(R, at[0]), at[1]
    if t.outline and row < len(t.items) and t.items[row][2]:
        left = next((x for c, x, _w in columns(R, at[0]) if c == _outline_column(t)), 0.0)
        dark = bag_value(R, v.obj, "selected") & 0xFF
        _triangle(p, left + _indent(t, row) - t.indent / 2, v.frame[3] / 2, _key(R, t, t.items[row][0]) in t.expanded,
                  WHITE if dark else (0.4, 0.4, 0.4, 1.0))


def _draw_table(R, v, p) -> None:
    from .gui.draw import ACCENT, WHITE

    obj = v.obj
    t, w = table(R, obj), v.frame[2]
    _x, top, _w, height = appkit.visible_rect(R, v)
    p.fill_rect((0.0, top, w, height), _color_rgba(R, t.background) if t.background else WHITE)
    first, end = rows_in(R, obj, top, height)
    cols, views = columns(R, obj), view_based(R, t)
    if t.alternating:
        for r in range(first, end):
            if r % 2:
                _rx, y, _rw, h = row_rect(R, obj, r)
                p.fill_rect((0.0, y, w, h), (0.955, 0.96, 0.97, 1.0))
    line = _color_rgba(R, t.grid_color) if t.grid_color else (0.85, 0.85, 0.85, 1.0)
    if not views:
        for r in range(first, end):
            _rx, y, _rw, h = row_rect(R, obj, r)
            if r in t.selection:
                p.fill_rect((0.0, y, w, h), ACCENT)
            group = _is_group(R, obj, t, r)
            for i, (c, _cx, cw) in enumerate(cols):
                if not cw or group and i:
                    continue
                cell = prepared_cell(R, obj, r, i)
                rect = _cell_rect(R, obj, t, r, i)
                if t.outline and c == _outline_column(t) and t.items[r][2]:
                    _triangle(p, rect[0] - t.indent / 2, y + h / 2, _key(R, t, t.items[r][0]) in t.expanded,
                              WHITE if r in t.selection else (0.4, 0.4, 0.4, 1.0))
                if cell:
                    p.push(0.0, 0.0, rect)
                    try:
                        R.send(cell, "drawWithFrame:inView:", obj, fargs=rect)
                    finally:
                        p.pop()
            if t.grid & 2:
                p.fill_rect((0.0, y + h - 1, w, 1.0), line)
    if t.grid & 1:
        for _c, cx, cw in cols:
            if cw:
                p.fill_rect((cx + cw - 1, top, 1.0, height), line)
    if t.drop is not None:
        from .appkit_drag import draw_drop

        draw_drop(R, obj, t, p)


def _draw_header(R, v, p) -> None:
    from .gui.draw import TEXT, text_in

    tab = R.state.get(("header-table", v.obj), 0)
    w, h = v.frame[2], v.frame[3]
    p.fill_rect((0.0, 0.0, w, h), (0.97, 0.97, 0.97, 1.0))
    p.fill_rect((0.0, h - 1, w, 1.0), (0.82, 0.82, 0.82, 1.0))
    if not tab:
        return
    t = table(R, tab)
    now = R.state.get(t.sort) or [] if t.sort else []
    key = py_str(R, R.send(now[0], "key")) if now and R.send(now[0], "key") else None
    for c, x, cw in columns(R, tab):
        if not cw:
            continue
        cell = R.send(c, "headerCell")
        found = R.lookup(R.class_of(cell), "drawWithFrame:inView:")
        inner = R.lookup(R.class_of(cell), "drawInteriorWithFrame:inView:")
        if found and found[0] == "guest" or inner and inner[0] == "guest":
            R.send(cell, "drawWithFrame:inView:", v.obj, fargs=(x, 0.0, cw, h))
        else:
            text = R.send(cell, "stringValue")
            align = R.send(cell, "alignment")
            text_in(gui(R), p, (x + 4, 0.0, max(0.0, cw - 10), h - 1), py_str(R, text) if text else "", (11.0, False),
                    TEXT, align=align if align in (1, 2) else 0, ellipsis=True)
        proto = sort_prototype(R, c)
        if proto and key is not None and py_str(R, R.send(proto, "key") or 0) == key:
            up = R.send(now[0], "ascending") & 0xFF
            cx, cy = x + cw - 9, h / 2
            p.polyline([(cx - 3, cy + (1 if up else -1)), (cx, cy - (2 if up else -2)), (cx + 3, cy + (1 if up else -1))],
                       (0.4, 0.4, 0.4, 1.0), 1.0, False)
        p.fill_rect((x + cw - 1, 4.0, 1.0, h - 9), (0.85, 0.85, 0.85, 1.0))


appkit.HOST_DRAW.update({"table": _draw_table, "header": _draw_header, "row": _draw_row})


def _moved(R: Runtime, v, old) -> None:
    """The clip view around a table changed size: the columns share the new width."""
    if v.clips and v.frame[2:] != tuple(old[2:]):
        doc = R.state.get(("document", v.obj), 0)
        if doc and ("table", doc) in R.state:
            if v.frame[2] != old[2]:
                resize_columns(R, doc)
            fit(R, doc)
            changed(R, doc)


def install() -> None:
    from .appkit_extras import FRAME_HOOKS

    FRAME_HOOKS.append(_moved)


install()


@method("NSView", "prepareForReuse")
def _reuse(R, obj, sel):
    """A cell's or row's view is about to show something else: a program's own class takes back what it changed."""
    view(R, obj).hidden = False
    R.state.setdefault(("props", obj), {})["alphaValue"] = (0, 1.0)

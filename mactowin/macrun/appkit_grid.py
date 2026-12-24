"""NSGridView: views in rows and columns, each column as wide as its widest cell. Laid out with constraints
like everything else, so cells stretch and texts line up."""

from __future__ import annotations

from typing import Dict, List, Optional

from .appkit import view
from .appkit_extras import APPKIT_MODULES
from .autolayout import _strength, request_layout
from .foundation import new_array
from .foundation_collections import _items
from .nibarchive import ObjectRef
from .objc import Runtime, classmethod_, host_class, method

APPKIT_MODULES.add("appkit_grid")
INHERITED, NOTHING, LEADING, TRAILING, CENTER, FILL = range(6)                   # placements (top 2, bottom 3)
NO_ALIGNMENT, FIRST_BASELINE, LAST_BASELINE = 1, 2, 3
FOR_CONTENT = 1.1754943508222875e-38                     # NSGridViewSizeForContent

for _name, _super in (("NSGridView", "NSView"), ("NSGridRow", "NSObject"), ("NSGridColumn", "NSObject"),
                      ("NSGridCell", "NSObject")):
    host_class(_name, _super)


class Track:
    """A row or a column."""

    def __init__(self, grid: int):
        self.grid = grid
        self.placement, self.alignment, self.size = INHERITED, INHERITED, FOR_CONTENT
        self.before = self.after = 0.0
        self.hidden = False


class Cell:
    def __init__(self, row: int, column: int):
        self.row, self.column, self.view = row, column, 0
        self.x = self.y = self.alignment = INHERITED
        self.head: Optional["Cell"] = None               # merged into this one
        self.spans = (1, 1)                              # rows, columns
        self.constraints: List[int] = []
        self.obj = 0


class Grid:
    def __init__(self):
        self.rows: List[int] = []
        self.columns: List[int] = []
        self.cells: Dict[tuple, Cell] = {}               # (row object, column object) -> cell
        self.x, self.y, self.alignment = LEADING, LEADING, NO_ALIGNMENT
        self.row_gap = self.column_gap = 6.0


def grid(R: Runtime, obj: int) -> Grid:
    g = R.state.get(("grid", obj))
    if g is None:
        g = R.state[("grid", obj)] = Grid()
    return g


def track(R: Runtime, obj: int) -> Track:
    return R.state[("track", obj)]


def cell_at(R: Runtime, obj: int, row: int, column: int) -> Cell:
    g = grid(R, obj)
    return g.cells.setdefault((row, column), Cell(row, column))


def _new_track(R: Runtime, obj: int, cls: str) -> int:
    t = R.alloc(R.host(cls))
    R.state[("track", t)] = Track(obj)
    return t


def cell_object(R: Runtime, c: Cell) -> int:
    if not c.obj:
        c.obj = R.alloc(R.host("NSGridCell"))
        R.state[("grid-cell", c.obj)] = c
    return c.obj


def _cell(R: Runtime, obj: int) -> Cell:
    c = R.state.get(("grid-cell", obj))
    if c is None:
        c = R.state[("grid-cell", obj)] = Cell(0, 0)
        c.obj = obj
    return c


def put(R: Runtime, obj: int, c: Cell, child: int) -> None:
    if child == R.send(R.host("NSGridCell").addr, "emptyContentView"):
        child = 0
    if c.view and c.view != child and view(R, c.view).superview == obj:
        R.send(c.view, "removeFromSuperview")
    c.view = child
    if child:
        if view(R, child).superview != obj:
            R.send(obj, "addSubview:", child)
        view(R, child).translates = False
    request_layout(R)


def in_grid(R: Runtime, v) -> bool:
    g = R.state.get(("grid", v.superview)) if v.superview else None
    return g is not None and any(c.view == v.obj for c in g.cells.values())


def absent(R: Runtime, v) -> List[int]:
    """The views in hidden rows and columns."""
    g = R.state.get(("grid", v.obj))
    return [] if g is None else [c.view for (r, k), c in g.cells.items() if c.view and (
        track(R, r).hidden or track(R, k).hidden)]


# ======================================================================= layout

def grid_constraints(R: Runtime, kiwi, solver, var, gv) -> None:
    g, me = grid(R, gv.obj), var[gv.obj]

    def add(constraint, strength) -> None:
        try:
            solver.addConstraint(constraint | (strength if isinstance(strength, str) else _strength(kiwi, strength)))
        except (kiwi.UnsatisfiableConstraint, kiwi.DuplicateConstraint):
            pass
    spans = []
    for tracks, start, size, gap, name in ((g.columns, me.left, me.width, g.column_gap, "column"),
                                           (g.rows, me.top, me.height, g.row_gap, "row")):
        places, at = {}, None
        for i, t in enumerate(tracks):
            tr = track(R, t)
            if tr.hidden:
                continue
            a, n = kiwi.Variable(f"{name}{i}.a"), kiwi.Variable(f"{name}{i}.n")
            places[t] = (a, n)
            add(n >= 0, "required")
            add(a == (start + tr.before if at is None else at + gap + tr.before), "required")
            if tr.size > 1e-30:
                add(n == tr.size, 999.0)
            else:
                add(n == 0, 30.0)                         # no larger than what is in it
            at = a + n + tr.after
        if at is not None:
            add(at == start + size, 999.0)
        spans.append(places)
    columns, rows = spans
    baselines: Dict[int, object] = {}
    for (r, k), c in g.cells.items():
        if not c.view or c.head is not None or r not in rows or k not in columns or c.view not in var:
            continue
        v = var[c.view]
        last_r = [x for x in g.rows[g.rows.index(r):g.rows.index(r) + c.spans[0]] if x in rows][-1]
        last_k = [x for x in g.columns[g.columns.index(k):g.columns.index(k) + c.spans[1]] if x in columns][-1]
        x0, x1 = columns[k][0], columns[last_k][0] + columns[last_k][1]
        y0, y1 = rows[r][0], rows[last_r][0] + rows[last_r][1]
        loose = 760.0
        add(v.left >= x0, loose)
        add(v.left + v.width <= x1, loose)
        add(v.top >= y0, loose)
        add(v.top + v.height <= y1, loose)
        px = c.x or track(R, k).placement or g.x
        py = c.y or track(R, r).placement or g.y
        line = c.alignment or track(R, r).alignment or g.alignment
        if line in (FIRST_BASELINE, LAST_BASELINE) and c.spans[0] == 1 and view(R, c.view).kind != "view":
            base = v.top + v.height / 2                   # one line of text, centered in its control
            if r in baselines:
                add(base == baselines[r], 900.0)
            else:
                baselines[r] = base
            add(v.top == y0, 40.0)
        elif py != NOTHING:
            for side in {LEADING: (v.top == y0,), TRAILING: (v.top + v.height == y1,),
                         CENTER: (v.top + v.height / 2 == (y0 + y1) / 2,),
                         FILL: (v.top == y0, v.top + v.height == y1)}.get(py, ()):
                add(side, 900.0)
        if px != NOTHING:
            for side in {LEADING: (v.left == x0,), TRAILING: (v.left + v.width == x1,),
                         CENTER: (v.left + v.width / 2 == (x0 + x1) / 2,),
                         FILL: (v.left == x0, v.left + v.width == x1)}.get(px, ()):
                add(side, 900.0)


# ======================================================================= NSGridView

def _add_rows(R: Runtime, obj: int, rows: List[List[int]], at: Optional[int] = None) -> List[int]:
    g = grid(R, obj)
    while len(g.columns) < max([len(r) for r in rows], default=0):
        g.columns.append(_new_track(R, obj, "NSGridColumn"))
    made = []
    for n, views in enumerate(rows):
        row = _new_track(R, obj, "NSGridRow")
        g.rows.insert(len(g.rows) if at is None else at + n, row)
        made.append(row)
        for column, child in zip(g.columns, views):
            put(R, obj, cell_at(R, obj, row, column), child)
    request_layout(R)
    return made


@classmethod_("NSGridView", "gridViewWithViews:")
def _with_views(R, cls, sel):
    rows = [_items(R, r) for r in _items(R, R.x(2))]
    obj = R.send(R.send(cls, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 0.0, 0.0))
    _add_rows(R, obj, rows)
    R.ret(obj)


@classmethod_("NSGridView", "gridViewWithNumberOfColumns:rows:")
def _with_size(R, cls, sel):
    columns, rows = R.x(2), R.x(3)
    obj = R.send(R.send(cls, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 0.0, 0.0))
    _add_rows(R, obj, [[0] * columns for _ in range(rows)])
    R.ret(obj)


@method("NSGridView", "initWithFrame:")
def _init(R, obj, sel):
    R.ret(R.send(obj, sel, cls=R.host("NSView"), fargs=tuple(R.d(i) for i in range(4))) or obj)
    grid(R, obj)


@method("NSGridView", "initWithCoder:")
def _init_coder(R, obj, sel):
    st = R.state[R.x(2)]
    a, load = st.arch, st.loader
    g = grid(R, obj)
    obj = R.send(obj, sel, R.x(2), cls=R.host("NSView")) or obj
    g.row_gap, g.column_gap = float(a.get("NSGrid_rowSpacing") or 0.0), float(a.get("NSGrid_columnSpacing") or 0.0)
    g.x, g.y = int(a.get("NSGrid_xPlacement") or LEADING), int(a.get("NSGrid_yPlacement") or LEADING)
    g.alignment = int(a.get("NSGrid_alignment") or NO_ALIGNMENT)
    g.columns = [c for c in load.items(a.get("NSGrid_columns")) if c]
    g.rows = [r for r in load.items(a.get("NSGrid_rows")) if r]
    for t in g.columns + g.rows:
        track(R, t).grid = obj
    for r in g.rows:
        for k, held in zip(g.columns, R.state.get(("grid-row-cells", r), [])):
            c = _cell(R, held)
            c.row, c.column = r, k
            g.cells[(r, k)] = c
    for (r, k), c in g.cells.items():
        if c.head is not None:                            # how far a merged cell reaches
            rows, columns = g.rows.index(r) - g.rows.index(c.head.row), g.columns.index(k) - g.columns.index(c.head.column)
            c.head.spans = (max(c.head.spans[0], rows + 1), max(c.head.spans[1], columns + 1))
        elif c.view:
            put(R, obj, c, c.view)
    R.ret(obj)


@method("NSGridView", "numberOfRows", "numberOfColumns", "xPlacement", "yPlacement", "rowAlignment")
def _get(R, obj, sel):
    g = grid(R, obj)
    R.ret({"numberOfRows": len(g.rows), "numberOfColumns": len(g.columns), "xPlacement": g.x, "yPlacement": g.y,
           "rowAlignment": g.alignment}[sel])


@method("NSGridView", "setXPlacement:", "setYPlacement:", "setRowAlignment:")
def _set(R, obj, sel):
    setattr(grid(R, obj), {"setXPlacement:": "x", "setYPlacement:": "y"}.get(sel, "alignment"), R.x(2))
    request_layout(R)


@method("NSGridView", "rowSpacing", "columnSpacing")
def _gaps(R, obj, sel):
    g = grid(R, obj)
    R.ret_d(g.row_gap if sel == "rowSpacing" else g.column_gap)


@method("NSGridView", "setRowSpacing:", "setColumnSpacing:")
def _set_gaps(R, obj, sel):
    setattr(grid(R, obj), "row_gap" if sel == "setRowSpacing:" else "column_gap", R.d(0))
    request_layout(R)


@method("NSGridView", "rowAtIndex:", "columnAtIndex:")
def _track_at(R, obj, sel):
    g = grid(R, obj)
    held = g.rows if sel == "rowAtIndex:" else g.columns
    R.ret(held[R.x(2)] if R.x(2) < len(held) else 0)


@method("NSGridView", "indexOfRow:", "indexOfColumn:")
def _track_index(R, obj, sel):
    g = grid(R, obj)
    held = g.rows if sel == "indexOfRow:" else g.columns
    R.ret(held.index(R.x(2)) if R.x(2) in held else 0x7FFFFFFFFFFFFFFF)


@method("NSGridView", "cellAtColumnIndex:rowIndex:")
def _cell_at_index(R, obj, sel):
    g, k, r = grid(R, obj), R.x(2), R.x(3)
    R.ret(cell_object(R, cell_at(R, obj, g.rows[r], g.columns[k])) if r < len(g.rows) and k < len(g.columns) else 0)


@method("NSGridView", "cellForView:")
def _cell_for(R, obj, sel):
    v = R.x(2)
    while v and view(R, v).superview != obj:
        v = view(R, v).superview
    R.ret(next((cell_object(R, c) for c in grid(R, obj).cells.values() if v and c.view == v), 0))


@method("NSGridView", "addRowWithViews:", "insertRowAtIndex:withViews:")
def _add_row(R, obj, sel):
    at, views = (None, R.x(2)) if sel == "addRowWithViews:" else (R.x(2), R.x(3))
    R.ret(_add_rows(R, obj, [_items(R, views)], at)[0])


@method("NSGridView", "addColumnWithViews:", "insertColumnAtIndex:withViews:")
def _add_column(R, obj, sel):
    g = grid(R, obj)
    at, views = (len(g.columns), R.x(2)) if sel == "addColumnWithViews:" else (R.x(2), R.x(3))
    given = _items(R, views)
    column = _new_track(R, obj, "NSGridColumn")
    g.columns.insert(at, column)
    while len(g.rows) < len(given):
        g.rows.append(_new_track(R, obj, "NSGridRow"))
    for row, child in zip(g.rows, given):
        put(R, obj, cell_at(R, obj, row, column), child)
    request_layout(R)
    R.ret(column)


@method("NSGridView", "removeRowAtIndex:", "removeColumnAtIndex:")
def _remove(R, obj, sel):
    g = grid(R, obj)
    held = g.rows if sel == "removeRowAtIndex:" else g.columns
    if R.x(2) < len(held):
        gone = held.pop(R.x(2))
        g.cells = {k: c for k, c in g.cells.items() if gone not in k}
        request_layout(R)


@method("NSGridView", "moveRowAtIndex:toIndex:", "moveColumnAtIndex:toIndex:")
def _move(R, obj, sel):
    held = grid(R, obj).rows if sel.startswith("moveRow") else grid(R, obj).columns
    if R.x(2) < len(held):
        held.insert(R.x(3), held.pop(R.x(2)))
        request_layout(R)


def merge(R: Runtime, obj: int, rows, columns) -> None:
    """Make one cell of a block: the first one's view, or the first there is, takes all of it."""
    g = grid(R, obj)
    block = [cell_at(R, obj, g.rows[r], g.columns[k]) for r in rows for k in columns
             if r < len(g.rows) and k < len(g.columns)]
    if not block:
        return
    head = block[0]
    head.spans = (len(rows), len(columns))
    for c in block[1:]:
        c.head = head
        if c.view and not head.view:
            head.view, c.view = c.view, 0
    request_layout(R)


@method("NSGridView", "mergeCellsInHorizontalRange:verticalRange:")
def _merge(R, obj, sel):
    merge(R, obj, range(R.x(4), R.x(4) + R.x(5)), range(R.x(2), R.x(2) + R.x(3)))


# ======================================================================= rows, columns, cells

@method("NSGridRow", "initWithCoder:")
@method("NSGridColumn", "initWithCoder:")
def _track_coder(R, obj, sel):
    st = R.state[R.x(2)]
    a, load = st.arch, st.loader
    t = R.state[("track", obj)] = Track(0)
    row = R.is_kind(obj, "NSGridRow")
    t.placement = int(a.get("NSGrid_yPlacement" if row else "NSGrid_xPlacement") or 0)
    t.alignment = int(a.get("NSGrid_alignment") or 0)
    t.size = float(a.get("NSGrid_height" if row else "NSGrid_width") or FOR_CONTENT)
    t.before = float(a.get("NSGrid_topPadding" if row else "NSGrid_leadingPadding") or 0.0)
    t.after = float(a.get("NSGrid_bottomPadding" if row else "NSGrid_trailingPadding") or 0.0)
    t.hidden = bool(a.get("NSGrid_hidden"))
    if row:
        R.state[("grid-row-cells", obj)] = load.items(a.get("NSGrid_cells"))
    R.ret(obj)


@method("NSGridCell", "initWithCoder:")
def _cell_coder(R, obj, sel):
    st = R.state[R.x(2)]
    a, load = st.arch, st.loader
    c = _cell(R, obj)
    c.x, c.y, c.alignment = (int(a.get("NSGrid_" + k) or 0) for k in ("xPlacement", "yPlacement", "alignment"))
    for key in ("NSGrid_content", "NSGrid_contentView"):
        if isinstance(a.get(key), ObjectRef):
            c.view = load.value(a.get(key))
    if isinstance(a.get("NSGrid_mergeHead"), ObjectRef):
        head = load.value(a.get("NSGrid_mergeHead"))
        if head and head != obj:
            c.head = _cell(R, head)
    R.ret(obj)


@classmethod_("NSGridCell", "emptyContentView")
def _empty(R, cls, sel):
    if "empty-grid-view" not in R.data_cells:
        R.data_cells["empty-grid-view"] = R.send(R.send(R.host("NSView").addr, "alloc"), "init")
    R.ret(R.data_cells["empty-grid-view"])


_FLOATS = {"height": "size", "width": "size", "topPadding": "before", "bottomPadding": "after",
           "leadingPadding": "before", "trailingPadding": "after"}
_INTS = {"yPlacement": "placement", "xPlacement": "placement", "rowAlignment": "alignment", "isHidden": "hidden"}

for _cls in ("NSGridRow", "NSGridColumn"):
    @method(_cls, *_FLOATS)
    def _track_float(R, obj, sel):
        R.ret_d(getattr(track(R, obj), _FLOATS[sel]))

    @method(_cls, *(f"set{k[0].upper()}{k[1:]}:" for k in _FLOATS))
    def _track_set_float(R, obj, sel):
        setattr(track(R, obj), _FLOATS[sel[3].lower() + sel[4:-1]], R.d(0))
        request_layout(R)

    @method(_cls, *_INTS)
    def _track_int(R, obj, sel):
        R.ret(int(getattr(track(R, obj), _INTS[sel])))

    @method(_cls, "setYPlacement:", "setXPlacement:", "setRowAlignment:", "setHidden:")
    def _track_set_int(R, obj, sel):
        t, x = track(R, obj), R.x(2)
        if sel == "setHidden:":
            t.hidden = bool(x & 0xFF)
        else:
            setattr(t, "alignment" if sel == "setRowAlignment:" else "placement", x)
        request_layout(R)

    @method(_cls, "gridView", "numberOfCells")
    def _track_grid(R, obj, sel):
        t = track(R, obj)
        g = grid(R, t.grid)
        R.ret(t.grid if sel == "gridView" else len(g.columns if obj in g.rows else g.rows))

    @method(_cls, "cellAtIndex:")
    def _track_cell(R, obj, sel):
        t, i = track(R, obj), R.x(2)
        g = grid(R, t.grid)
        across = g.columns if obj in g.rows else g.rows
        if i >= len(across):
            return R.ret(0)
        R.ret(cell_object(R, cell_at(R, t.grid, *((obj, across[i]) if obj in g.rows else (across[i], obj)))))

    @method(_cls, "mergeCellsInRange:")
    def _track_merge(R, obj, sel):
        t, some = track(R, obj), range(R.x(2), R.x(2) + R.x(3))
        g = grid(R, t.grid)
        if obj in g.rows:
            merge(R, t.grid, [g.rows.index(obj)], some)
        else:
            merge(R, t.grid, some, [g.columns.index(obj)])


@method("NSGridCell", "contentView", "row", "column", "xPlacement", "yPlacement", "rowAlignment")
def _cell_get(R, obj, sel):
    c = _cell(R, obj)
    R.ret({"contentView": c.view, "row": c.row, "column": c.column, "xPlacement": c.x, "yPlacement": c.y}.get(sel, c.alignment))


@method("NSGridCell", "setXPlacement:", "setYPlacement:", "setRowAlignment:")
def _cell_set(R, obj, sel):
    setattr(_cell(R, obj), {"setXPlacement:": "x", "setYPlacement:": "y"}.get(sel, "alignment"), R.x(2))
    request_layout(R)


@method("NSGridCell", "setContentView:")
def _cell_set_view(R, obj, sel):
    c = _cell(R, obj)
    put(R, track(R, c.row).grid, c, R.x(2))


@method("NSGridCell", "customPlacementConstraints")
def _cell_constraints(R, obj, sel):
    R.ret(new_array(R, list(_cell(R, obj).constraints)))


@method("NSGridCell", "setCustomPlacementConstraints:")
def _cell_set_constraints(R, obj, sel):
    c, new = _cell(R, obj), _items(R, R.x(2))
    for old in c.constraints:
        R.send(old, "setActive:", 0)
    c.constraints = new
    for one in new:
        R.send(one, "setActive:", 1)

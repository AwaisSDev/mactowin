"""NSMatrix, a grid of cells (the radio buttons of older programs), and NSPopUpButtonCell on its own."""

from __future__ import annotations

from typing import List, Optional, Tuple

from . import appkit
from .appkit import perform_action, view
from .appkit_extras import APPKIT_MODULES, bag_value, from_window
from .foundation import new_array
from .foundation_collections import _items
from .nibarchive import ObjectRef
from .objc import Runtime, host_class, method

APPKIT_MODULES.add("appkit_matrix")
RADIO, HIGHLIGHT, LIST, TRACK = 0, 1, 2, 3                # NSMatrixMode
NONE = 0xFFFFFFFFFFFFFFFF

host_class("NSMatrix", "NSControl")
host_class("NSForm", "NSMatrix")


class Matrix:
    def __init__(self):
        self.mode = TRACK
        self.rows = self.columns = 0
        self.cells: List[int] = []                        # row after row
        self.size = (100.0, 17.0)
        self.gap = (1.0, 1.0)
        self.prototype = self.cell_class = 0
        self.selected: set = set()
        self.may_empty = False
        self.back: Optional[tuple] = None


def matrix(R: Runtime, obj: int) -> Matrix:
    m = R.state.get(("matrix", obj))
    if m is None:
        m = R.state[("matrix", obj)] = Matrix()
        v = view(R, obj)
        v.kind, v.flipped = "matrix", True
    return m


def _n(x: int) -> int:
    return x - (1 << 64) if x >> 63 else x


def _new_cell(R: Runtime, obj: int) -> int:
    m = matrix(R, obj)
    cell = R.send(m.prototype, "copy") if m.prototype else R.send(R.send(
        m.cell_class or R.host("NSActionCell").addr, "alloc"), "init")
    R.send(cell, "setControlView:", obj)
    return cell


def resize(R: Runtime, obj: int, rows: int, columns: int) -> None:
    m = matrix(R, obj)
    old, had = m.cells, m.columns
    m.cells = [old[r * had + c] if r < m.rows and c < had else _new_cell(R, obj) for r in range(rows)
               for c in range(columns)]
    m.rows, m.columns = rows, columns
    m.selected = {i for i in m.selected if i < len(m.cells)}
    if m.mode == RADIO and not m.may_empty and not m.selected and m.cells:
        choose(R, obj, 0)


def cell_rect(m: Matrix, index: int) -> Tuple[float, float, float, float]:
    r, c = divmod(index, max(1, m.columns))
    return (c * (m.size[0] + m.gap[0]), r * (m.size[1] + m.gap[1]), m.size[0], m.size[1])


def choose(R: Runtime, obj: int, index: int) -> None:
    """Select one cell: in a group of radio buttons it goes on and the others off."""
    m = matrix(R, obj)
    if index < 0:
        gone, m.selected = m.selected, set()
    else:
        gone, m.selected = m.selected - {index}, {index}
    if m.mode in (RADIO, LIST):
        for i in gone:
            R.send(m.cells[i], "setState:", 0)
        if index >= 0:
            R.send(m.cells[index], "setState:", 1)
    appkit._changed(R, view(R, obj))


def _index(m: Matrix, row: int, column: int) -> int:
    row, column = _n(row), _n(column)
    return row * m.columns + column if 0 <= row < m.rows and 0 <= column < m.columns else -1


def _tagged(R: Runtime, m: Matrix, tag: int) -> int:
    return next((i for i, c in enumerate(m.cells) if R.send(c, "tag") == tag), -1)


@method("NSMatrix", "initWithFrame:", "initWithCoder:")
def _init(R, obj, sel):
    coder = R.x(2) if sel == "initWithCoder:" else 0
    args = (coder,) if coder else ()
    obj = R.send(obj, sel, *args, cls=R.host("NSControl"), fargs=() if args else tuple(R.d(i) for i in range(4))) or obj
    m = matrix(R, obj)
    view(R, obj).kind = "matrix"
    if coder:
        from .nib import parse_rect

        a, load = R.state[coder].arch, R.state[coder].loader
        flags = int(a.get("NSMatrixFlags") or 0) & 0xFFFFFFFF
        m.mode = RADIO if flags & 0x40000000 else LIST if flags & 0x10000000 else HIGHLIGHT if flags & 0x20000000 else TRACK
        m.may_empty = not flags & 0x80000 if m.mode != RADIO else bool(a.get("NSSelectedRow", 0) == -1)
        m.rows, m.columns = int(a.get("NSNumRows") or 0), int(a.get("NSNumCols") or 0)
        m.cells = [c for c in load.items(a.get("NSCells")) if c]
        m.size = parse_rect(load.text(a.get("NSCellSize")))[2:]
        m.gap = parse_rect(load.text(a.get("NSIntercellSpacing")))[2:]
        if isinstance(a.get("NSProtoCell"), ObjectRef):
            m.prototype = load.value(a.get("NSProtoCell"))
        m.selected = {i for i, c in enumerate(m.cells) if R.send(c, "state") == 1}
        chosen = _index(m, int(a.get("NSSelectedRow", -1)) & NONE, int(a.get("NSSelectedCol", -1)) & NONE)
        if chosen >= 0:
            choose(R, obj, chosen)
    R.ret(obj)


@method("NSMatrix", "initWithFrame:mode:prototype:numberOfRows:numberOfColumns:",
        "initWithFrame:mode:cellClass:numberOfRows:numberOfColumns:")
def _init_grid(R, obj, sel):
    frame, mode, what, rows, columns = tuple(R.d(i) for i in range(4)), R.x(2), R.x(3), R.x(4), R.x(5)
    obj = R.send(obj, "initWithFrame:", cls=R.host("NSMatrix"), fargs=frame) or obj
    m = matrix(R, obj)
    m.mode = mode
    if ":prototype:" in sel:
        m.prototype = what
    else:
        m.cell_class = what
    resize(R, obj, rows, columns)
    R.ret(obj)


@method("NSMatrix", "isFlipped", "acceptsFirstResponder")
def _yes(R, obj, sel):
    R.ret(1)


@method("NSMatrix", "mode", "numberOfRows", "numberOfColumns", "allowsEmptySelection", "prototype", "cellClass",
        "isAutosizesCells", "tabKeyTraversesCells")
def _get(R, obj, sel):
    m = matrix(R, obj)
    R.ret(int({"mode": m.mode, "numberOfRows": m.rows, "numberOfColumns": m.columns, "allowsEmptySelection": m.may_empty,
               "prototype": m.prototype, "cellClass": m.cell_class}.get(sel, 0)))


@method("NSMatrix", "setMode:", "setAllowsEmptySelection:", "setPrototype:", "setCellClass:")
def _set(R, obj, sel):
    m, x = matrix(R, obj), R.x(2)
    if sel == "setAllowsEmptySelection:":
        m.may_empty = bool(x & 0xFF)
    else:
        setattr(m, {"setMode:": "mode", "setPrototype:": "prototype"}.get(sel, "cell_class"), x)


@method("NSMatrix", "cellSize", "intercellSpacing")
def _sizes(R, obj, sel):
    m = matrix(R, obj)
    R.ret_d(*(m.size if sel == "cellSize" else m.gap))


@method("NSMatrix", "setCellSize:", "setIntercellSpacing:")
def _set_sizes(R, obj, sel):
    setattr(matrix(R, obj), "size" if sel == "setCellSize:" else "gap", (R.d(0), R.d(1)))
    appkit._changed(R, view(R, obj))


@method("NSMatrix", "getNumberOfRows:columns:")
def _numbers(R, obj, sel):
    m = matrix(R, obj)
    for at, n in ((R.x(2), m.rows), (R.x(3), m.columns)):
        if at:
            R.m.put_u64(at, n)


@method("NSMatrix", "cells", "selectedCells")
def _cells(R, obj, sel):
    m = matrix(R, obj)
    R.ret(new_array(R, list(m.cells) if sel == "cells" else [m.cells[i] for i in sorted(m.selected)]))


@method("NSMatrix", "cellAtRow:column:", "cellWithTag:")
def _cell_at(R, obj, sel):
    m = matrix(R, obj)
    i = _tagged(R, m, R.x(2)) if sel == "cellWithTag:" else _index(m, R.x(2), R.x(3))
    R.ret(m.cells[i] if i >= 0 else 0)


@method("NSMatrix", "selectedCell", "selectedRow", "selectedColumn", "selectedTag")
def _selected(R, obj, sel):
    m = matrix(R, obj)
    i = min(m.selected) if m.selected else -1
    if sel == "selectedCell":
        return R.ret(m.cells[i] if i >= 0 else 0)
    if sel == "selectedTag":
        return R.ret(R.send(m.cells[i], "tag") if i >= 0 else NONE)
    R.ret((i // m.columns if sel == "selectedRow" else i % m.columns) if i >= 0 else NONE)


@method("NSMatrix", "selectCellAtRow:column:", "selectCell:", "selectCellWithTag:")
def _select(R, obj, sel):
    m, x = matrix(R, obj), R.x(2)
    i = _index(m, x, R.x(3)) if sel == "selectCellAtRow:column:" else _tagged(R, m, x) if sel == "selectCellWithTag:" else \
        m.cells.index(x) if x in m.cells else -1
    if i >= 0:
        choose(R, obj, i)
    elif sel == "selectCellAtRow:column:" and m.may_empty:
        choose(R, obj, -1)
    R.ret(int(i >= 0))


@method("NSMatrix", "deselectSelectedCell", "deselectAllCells")
def _deselect(R, obj, sel):
    if matrix(R, obj).mode != RADIO or matrix(R, obj).may_empty:
        choose(R, obj, -1)


@method("NSMatrix", "setState:atRow:column:")
def _set_state(R, obj, sel):
    m, state = matrix(R, obj), R.x(2)
    i = _index(m, R.x(3), R.x(4))
    if i < 0:
        return
    if m.mode == RADIO:
        return choose(R, obj, i if state else -1)
    R.send(m.cells[i], "setState:", state)
    appkit._changed(R, view(R, obj))


@method("NSMatrix", "putCell:atRow:column:")
def _put(R, obj, sel):
    m = matrix(R, obj)
    i = _index(m, R.x(3), R.x(4))
    if i >= 0:
        m.cells[i] = R.x(2)


@method("NSMatrix", "renewRows:columns:")
def _renew(R, obj, sel):
    resize(R, obj, R.x(2), R.x(3))


@method("NSMatrix", "addRow", "addColumn", "removeRow:", "removeColumn:", "addRowWithCells:", "insertRow:")
def _change(R, obj, sel):
    m = matrix(R, obj)
    if sel == "addColumn":
        return resize(R, obj, m.rows, m.columns + 1)
    if sel in ("addRow", "addRowWithCells:", "insertRow:"):
        given = _items(R, R.x(2)) if sel == "addRowWithCells:" else []
        at = R.x(2) if sel == "insertRow:" else m.rows
        columns = m.columns or len(given) or 1
        new = (given + [_new_cell(R, obj) for _ in range(columns)])[:columns]
        m.cells[at * columns:at * columns] = new
        m.rows, m.columns = m.rows + 1, columns
    else:
        n = R.x(2)
        m.cells = [c for i, c in enumerate(m.cells) if (i // m.columns if sel == "removeRow:" else i % m.columns) != n]
        if sel == "removeRow:":
            m.rows -= 1
        else:
            m.columns -= 1
        m.selected = set()
    appkit._changed(R, view(R, obj))


@method("NSMatrix", "sizeToCells")
def _size_to_cells(R, obj, sel):
    m, f = matrix(R, obj), view(R, obj).frame
    w = m.columns * (m.size[0] + m.gap[0]) - m.gap[0]
    h = m.rows * (m.size[1] + m.gap[1]) - m.gap[1]
    R.send(obj, "setFrame:", fargs=(f[0], f[1], max(0.0, w), max(0.0, h)))


@method("NSMatrix", "cellFrameAtRow:column:")
def _cell_frame(R, obj, sel):
    m = matrix(R, obj)
    i = _index(m, R.x(2), R.x(3))
    R.ret_d(*(cell_rect(m, i) if i >= 0 else (0.0,) * 4))


@method("NSMatrix", "getRow:column:ofCell:", "getRow:column:forPoint:")
def _get_row(R, obj, sel):
    m = matrix(R, obj)
    if sel.endswith("ofCell:"):
        i = m.cells.index(R.x(4)) if R.x(4) in m.cells else -1
    else:
        i = _hit(m, R.d(0), R.d(1))
    if i >= 0:
        for at, n in ((R.x(2), i // m.columns), (R.x(3), i % m.columns)):
            if at:
                R.m.put_u64(at, n)
    R.ret(int(i >= 0))


@method("NSMatrix", "setEnabled:")
def _set_enabled(R, obj, sel):
    on = R.x(2)
    R.send(obj, "setEnabled:", on, cls=R.host("NSControl"))
    for c in matrix(R, obj).cells:
        R.send(c, "setEnabled:", on)


@method("NSMatrix", "sendAction")
def _send_action(R, obj, sel):
    m, v = matrix(R, obj), view(R, obj)
    i = min(m.selected) if m.selected else -1
    action = R.send(m.cells[i], "action") if i >= 0 else 0
    if action:
        return R.ret(int(perform_action(R, R.sel_name(action), R.send(m.cells[i], "target") or v.target, obj)))
    R.ret(int(perform_action(R, v.action, v.target, obj)) if v.action else 0)


def _hit(m: Matrix, x: float, y: float) -> int:
    for i in range(len(m.cells)):
        a, b, w, h = cell_rect(m, i)
        if a <= x < a + w and b <= y < b + h:
            return i
    return -1


@method("NSMatrix", "mouseDown:")
def _mouse(R, obj, sel):
    from .appkit_events import DRAGGED, UP, _info, next_event
    from .appkit_fields import control_value_changed

    m, v, event = matrix(R, obj), view(R, obj), R.x(2)
    at = from_window(R, obj, *_info(R, event)["location"])
    i = _hit(m, *at)
    if i < 0 or not v.enabled or not R.send(m.cells[i], "isEnabled") & 0xFF:
        return
    while True:
        ev = next_event(R, 1 << DRAGGED | 1 << UP, None, True)
        if not ev or _info(R, ev)["type"] == UP:
            break
    if ev and _hit(m, *from_window(R, obj, *_info(R, ev)["location"])) != i:
        return
    if m.mode == RADIO:
        choose(R, obj, i)
    else:
        m.selected = {i}
        R.send(m.cells[i], "setState:", 0 if R.send(m.cells[i], "state") else 1)
    control_value_changed(R, v)
    appkit._changed(R, v)
    if m.cells[i:i + 1]:
        R.send(obj, "sendAction")
    if _info(R, event).get("clicks", 1) == 2 and bag_value(R, obj, "doubleAction"):
        perform_action(R, R.sel_name(bag_value(R, obj, "doubleAction")), v.target, obj)


def _draw(R: Runtime, v, p) -> None:
    m = matrix(R, v.obj)
    for i, cell in enumerate(m.cells):
        R.send(cell, "drawWithFrame:inView:", v.obj, fargs=cell_rect(m, i))


appkit.HOST_DRAW["matrix"] = _draw

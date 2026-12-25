"""Drag and drop: sessions a view starts, the views and windows that take drops, files dropped on a window
from Windows' Explorer, and rows of tables and outlines.

While something is dragged, the mouse's events come here (feed) instead of going to the program."""

from __future__ import annotations

from typing import List, Optional

from . import appkit
from .appkit import gui, view, window
from .appkit_extras import APPKIT_MODULES, bag_value, from_window
from .appkit_pasteboard import available_types, board, canonical, files, item_object, named_board, put_files, written
from .foundation import new_array, new_string, py_str
from .foundation_collections import _items, new_index_set
from .objc import Runtime, call_block, host_class, method

APPKIT_MODULES.add("appkit_drag")
COPY, LINK, GENERIC, PRIVATE, MOVE, DELETE = 1, 2, 4, 8, 16, 32
EVERY = 0xFFFFFFFFFFFFFFFF
ON, ABOVE = 0, 1                                          # NSTableViewDropOperation
NOT_FOUND = 0x7FFFFFFFFFFFFFFF
FILENAMES, FILE_URL = "NSFilenamesPboardType", "public.file-url"

for _name, _super in (("NSDraggingItem", "NSObject"), ("NSDraggingSession", "NSObject"),
                      ("NSDraggingImageComponent", "NSObject"), ("NSDraggingDestinationInfo", "NSObject")):
    host_class(_name, _super)


class Drag:
    """What is being dragged now."""

    def __init__(self, source: int = 0, mask: int = EVERY):
        self.source, self.mask = source, mask
        self.board = 0
        self.items: List[int] = []                        # NSDraggingItem objects
        self.session = self.info = 0
        self.dest = 0                                     # the view or window that would take it
        self.op = 0
        self.window = 0
        self.at = (0.0, 0.0)                              # in the window
        self.image, self.image_size, self.grip = 0, (32.0, 32.0), (16.0, 16.0)
        self.done = False
        self.start_view = 0
        self.legacy = False


def current(R: Runtime) -> Optional[Drag]:
    return R.data_cells.get("drag")


# ======================================================================= who takes what

def _registered(R: Runtime, obj: int) -> List[str]:
    return R.state.get(("dragged-types", obj), [])


@method("NSView", "registerForDraggedTypes:")
@method("NSWindow", "registerForDraggedTypes:")
def _register(R, obj, sel):
    have = R.state.setdefault(("dragged-types", obj), [])
    have += [t for t in (canonical(py_str(R, t)) for t in _items(R, R.x(2))) if t not in have]


@method("NSView", "unregisterDraggedTypes")
@method("NSWindow", "unregisterDraggedTypes")
def _unregister(R, obj, sel):
    R.state.pop(("dragged-types", obj), None)


@method("NSView", "registeredDraggedTypes")
def _registered_types(R, obj, sel):
    R.ret(new_array(R, [new_string(R, t) for t in _registered(R, obj)]))


def _fits(R: Runtime, wanted: List[str], have: List[str]) -> bool:
    if not wanted:
        return False
    if any(t in have or t == "public.url" and FILE_URL in have for t in wanted):
        return True
    from .uniform_types import conforms

    return any(conforms(h, w) for h in have for w in wanted if w.startswith("public."))


def destination(R: Runtime, d: Drag) -> int:
    from .appkit_events import hit_view

    if not d.window:
        return 0
    have = available_types(R, board(R, d.board))
    cur = hit_view(R, window(R, d.window), d.at)
    while cur:
        if _fits(R, _registered(R, cur), have):
            return cur
        cur = view(R, cur).superview
    return d.window if _fits(R, _registered(R, d.window), have) else 0


def _ask(R: Runtime, d: Drag, sel: str, default: int = 0) -> int:
    return R.send(d.dest, sel, d.info) if d.dest and R.responds(d.dest, sel) else default


def _allowed(R: Runtime, d: Drag) -> int:
    """The operations left by the keys held: Option copies, Control links, Command moves."""
    from .appkit_events import COMMAND, CONTROL, OPTION, events

    flags = events(R).flags
    for key, op in ((OPTION, COPY), (CONTROL, LINK), (COMMAND, GENERIC | MOVE)):
        if flags & key and d.mask & op:
            return d.mask & op
    return d.mask


def move(R: Runtime, d: Drag, win: int, at) -> None:
    """The pointer is over a window: tell what it leaves, enters or is still over."""
    d.window, d.at = win, at
    to = destination(R, d)
    if to != d.dest:
        _ask(R, d, "draggingExited:")
        d.dest, d.op = to, 0
        if to:
            d.op = _ask(R, d, "draggingEntered:")
    elif to and R.responds(to, "draggingUpdated:"):
        d.op = _ask(R, d, "draggingUpdated:")
    if win:
        appkit._changed(R, view(R, window(R, win).content))


def drop(R: Runtime, d: Drag) -> int:
    """Let go: the operation that was carried out, 0 when nothing took it."""
    done = 0
    if d.dest and d.op:
        if _ask(R, d, "prepareForDragOperation:", 1) & 0xFF and _ask(R, d, "performDragOperation:") & 0xFF:
            done = d.op
            _ask(R, d, "concludeDragOperation:")
    elif d.dest:
        _ask(R, d, "draggingExited:")
    _ask(R, d, "draggingEnded:")
    d.done = True
    R.data_cells.pop("drag", None)
    if d.window:
        appkit._changed(R, view(R, window(R, d.window).content))
    return done


# ======================================================================= a session

def _screen(R: Runtime, win: int, at):
    f = window(R, win).frame
    return f[0] + at[0], f[1] + at[1]


def _window_at(R: Runtime, x: float, y: float) -> int:
    for w in reversed(appkit.app_state(R).windows):
        ws = window(R, w)
        fx, fy, fw, fh = ws.frame
        if ws.visible and not ws.closed and fx <= x < fx + fw and fy <= y < fy + fh + ws.bar:
            return w
    return 0


def start(R: Runtime, obj: int, items: List[int], source: int, event: int) -> Drag:
    from .appkit_events import _info

    d = Drag(source)
    d.board = named_board(R, "drag")
    R.send(d.board, "clearContents")
    b = board(R, d.board)
    d.items, d.start_view = items, obj
    for o in items:
        i = written(R, R.state.get(("drag-item", o), {}).get("writer", 0) or o)
        if i is not None:
            i.board = b
            b.items.append(i)
    return begin(R, d, _info(R, event).get("location", (0.0, 0.0)) if event else (0.0, 0.0))


def begin(R: Runtime, d: Drag, at) -> Drag:
    d.session = R.alloc(R.host("NSDraggingSession"))
    d.info = R.alloc(R.host("NSDraggingDestinationInfo"))
    R.state[("drag", d.session)] = R.state[("drag", d.info)] = d
    d.window = view(R, d.start_view).window if d.start_view else 0
    d.at = at
    if d.source and R.responds(d.source, "draggingSession:sourceOperationMaskForDraggingContext:"):
        d.mask = R.send(d.source, "draggingSession:sourceOperationMaskForDraggingContext:", d.session, 1)
    elif d.source and R.responds(d.source, "draggingSourceOperationMaskForLocal:"):
        d.mask = R.send(d.source, "draggingSourceOperationMaskForLocal:", 1)
    first = R.state.get(("drag-item", d.items[0]), {}) if d.items else {}
    if first.get("contents") and R.is_kind(first["contents"], "NSImage"):
        d.image, d.image_size = first["contents"], first["frame"][2:]
        if d.start_view:
            x, y = from_window(R, d.start_view, *at)
            fx, fy, _w, fh = first["frame"]
            d.grip = (x - fx, y - fy if view(R, d.start_view).flipped else fh - (y - fy))
    R.data_cells["drag"] = d
    if d.source and R.responds(d.source, "draggingSession:willBeginAtPoint:"):
        R.send(d.source, "draggingSession:willBeginAtPoint:", d.session, fargs=_screen(R, d.window, at) if d.window else at)
    return d


def feed(R: Runtime, ev: int) -> bool:
    """An event while something is dragged. True: it was the drag's."""
    from .appkit_events import DRAGGED, KEY_DOWN, UP, _info

    d = current(R)
    if d is None:
        return False
    e = _info(R, ev)
    kind = e.get("type", 0)
    if kind == KEY_DOWN and e.get("plain") == "\x1b":
        d.op = 0
        end(R, d)
        return True
    if kind not in (DRAGGED, UP):
        return False
    x, y = _screen(R, e["window"], e["location"])
    win = _window_at(R, x, y)
    f = window(R, win).frame if win else (0.0, 0.0)
    move(R, d, win, (x - f[0], y - f[1]))
    if d.source and R.responds(d.source, "draggingSession:movedToPoint:") and kind == DRAGGED:
        R.send(d.source, "draggingSession:movedToPoint:", d.session, fargs=(x, y))
    if kind == UP:
        end(R, d, (x, y))
    return True


def end(R: Runtime, d: Drag, at=(0.0, 0.0)) -> int:
    source, op = d.source, drop(R, d)
    if source and R.responds(source, "draggingSession:endedAtPoint:operation:"):
        R.send(source, "draggingSession:endedAtPoint:operation:", d.session, op, fargs=at)
    elif source and R.responds(source, "draggedImage:endedAt:operation:"):
        R.send(source, "draggedImage:endedAt:operation:", d.image, op, fargs=at)
    d.op = op
    return op


def drop_files(R: Runtime, w, x: float, y: float, paths: List[str]) -> int:
    """Files (the program's paths) came down on a window's content at (x, y), y down."""
    d = Drag(0, COPY | LINK | GENERIC | MOVE)
    d.board = named_board(R, "drag")
    R.send(d.board, "clearContents")
    put_files(R, board(R, d.board), paths)
    begin(R, d, (x, w.frame[3] - y))
    move(R, d, w.obj, d.at)
    if d.dest:
        move(R, d, w.obj, d.at)                           # (some decide only once it moves over them)
    return drop(R, d)


def draw_dragged(R: Runtime, w, p) -> None:
    """The picture that follows the pointer."""
    from .appkit_extras import draw_image

    d = current(R)
    if d is not None and d.image and d.window == w.obj:
        x, y = d.at[0], w.frame[3] - d.at[1]
        draw_image(R, d.image, (x - d.grip[0], y - d.grip[1], *d.image_size), p, 0.7)


# ======================================================================= what the destination is told

def _drag(R: Runtime, obj: int) -> Drag:
    return R.state[("drag", obj)]


@method("NSDraggingDestinationInfo", "draggingPasteboard", "draggingSource", "draggingSourceOperationMask",
        "draggingDestinationWindow", "draggingSequenceNumber", "draggedImage", "numberOfValidItemsForDrop",
        "animatesToDestination", "draggingFormation", "springLoadingHighlight")
@method("NSDraggingSession", "draggingPasteboard", "draggingSequenceNumber", "draggingFormation",
        "animatesToStartingPositionsOnCancelOrFail", "draggingLeaderIndex")
def _info_get(R, obj, sel):
    d = _drag(R, obj)
    R.ret({"draggingPasteboard": d.board, "draggingSource": d.source, "draggingSourceOperationMask": _allowed(R, d),
           "draggingDestinationWindow": d.window, "draggedImage": d.image,
           "numberOfValidItemsForDrop": len(board(R, d.board).items), "draggingSequenceNumber": board(R, d.board).count,
           "draggingFormation": bag_value(R, obj, "draggingFormation"),
           "animatesToStartingPositionsOnCancelOrFail": 1}.get(sel, 0))


@method("NSDraggingDestinationInfo", "draggingLocation", "draggedImageLocation")
def _info_location(R, obj, sel):
    R.ret_d(*_drag(R, obj).at)


@method("NSDraggingSession", "draggingLocation")
def _session_location(R, obj, sel):
    d = _drag(R, obj)
    R.ret_d(*(_screen(R, d.window, d.at) if d.window else d.at))


@method("NSDraggingDestinationInfo", "setNumberOfValidItemsForDrop:", "setAnimatesToDestination:",
        "slideDraggedImageTo:", "resetSpringLoading", "setDraggingFormation:")
@method("NSDraggingSession", "setAnimatesToStartingPositionsOnCancelOrFail:", "setDraggingLeaderIndex:",
        "setDraggingFormation:")
def _info_set(R, obj, sel):
    pass


@method("NSDraggingDestinationInfo", "namesOfPromisedFilesDroppedAtDestination:")
def _info_promised(R, obj, sel):
    R.ret(new_array(R, []))


@method("NSDraggingDestinationInfo", "enumerateDraggingItemsWithOptions:forView:classes:searchOptions:usingBlock:")
@method("NSDraggingSession", "enumerateDraggingItemsWithOptions:forView:classes:searchOptions:usingBlock:")
def _info_items(R, obj, sel):
    from .appkit_pasteboard import read_as

    d, classes, options, block = _drag(R, obj), _items(R, R.x(4)), R.x(5), R.x(6)
    stop = R.m.alloc_data(8)
    for n, i in enumerate(board(R, d.board).items):
        found = next((o for o in (read_as(R, i, c, options) for c in classes) if o), 0)
        if not found:
            continue
        item = d.items[n] if n < len(d.items) else 0
        if not item:
            item = R.send(R.send(R.host("NSDraggingItem").addr, "alloc"), "initWithPasteboardWriter:", item_object(R, i))
        R.state[("drag-item", item)]["item"] = found
        call_block(R, block, item, n, stop)
        if R.m.u8(stop):
            break


@method("NSView", "draggingEntered:", "draggingUpdated:")
@method("NSWindow", "draggingEntered:")
def _default_entered(R, obj, sel):
    d = current(R)
    R.ret(d.op if d is not None and sel == "draggingUpdated:" else 0)


@method("NSView", "prepareForDragOperation:", "performDragOperation:")
def _default_perform(R, obj, sel):
    R.ret(int(sel.startswith("prepare")))


@method("NSView", "draggingExited:", "concludeDragOperation:", "draggingEnded:", "updateDraggingItemsForDrag:")
@method("NSWindow", "draggingExited:", "concludeDragOperation:", "draggingEnded:")
def _default_rest(R, obj, sel):
    pass


# ======================================================================= NSDraggingItem, starting a drag

@method("NSDraggingItem", "initWithPasteboardWriter:")
def _di_init(R, obj, sel):
    R.state[("drag-item", obj)] = {"writer": R.x(2), "item": R.x(2), "frame": (0.0, 0.0, 32.0, 32.0), "contents": 0}
    R.ret(obj)


@method("NSDraggingItem", "item")
def _di_item(R, obj, sel):
    R.ret(R.state[("drag-item", obj)]["item"])


@method("NSDraggingItem", "draggingFrame")
def _di_frame(R, obj, sel):
    R.ret_d(*R.state[("drag-item", obj)]["frame"])


@method("NSDraggingItem", "setDraggingFrame:contents:", "setDraggingFrame:")
def _di_set_frame(R, obj, sel):
    st = R.state[("drag-item", obj)]
    st["frame"] = tuple(R.d(i) for i in range(4))
    if sel.endswith("contents:"):
        st["contents"] = R.x(2)


@method("NSDraggingItem", "imageComponents", "imageComponentsProvider")
def _di_components(R, obj, sel):
    R.ret(0)


@method("NSDraggingItem", "setImageComponentsProvider:")
def _di_set_provider(R, obj, sel):
    pass


@method("NSView", "beginDraggingSessionWithItems:event:source:")
def _begin_session(R, obj, sel):
    items, event, source = _items(R, R.x(2)), R.x(3), R.x(4)
    R.ret(start(R, obj, items, source, event).session)


def _drag_now(R: Runtime, obj: int, image: int, at, event: int, pb: int, source: int) -> None:
    """The older calls: they come back once the drop is over."""
    from .appkit_events import _info
    from .appkit_extras import _img

    d = Drag(source)
    d.board, d.start_view = pb or named_board(R, "drag"), obj
    d.image, d.image_size = image, _img(R, image).size if image else (32.0, 32.0)
    begin(R, d, _info(R, event).get("location", at) if event else at)
    d.image = image
    gui(R).run_until(lambda: d.done, None)


@method("NSView", "dragImage:at:offset:event:pasteboard:source:slideBack:")
@method("NSWindow", "dragImage:at:offset:event:pasteboard:source:slideBack:")
def _drag_image(R, obj, sel):
    image, event, pb, source = R.x(2), R.x(3), R.x(4), R.x(5)
    _drag_now(R, obj if R.is_kind(obj, "NSView") else window(R, obj).content, image, (R.d(0), R.d(1)), event, pb, source)


@method("NSView", "dragFile:fromRect:slideBack:event:")
def _drag_file(R, obj, sel):
    path, event = R.x(2), R.x(4)
    pb = named_board(R, "drag")
    R.send(pb, "clearContents")
    put_files(R, board(R, pb), [py_str(R, path)])
    _drag_now(R, obj, 0, (0.0, 0.0), event, pb, 0)
    R.ret(1)


# ======================================================================= tables and outlines

def table_drag(R: Runtime, obj: int, t, row: int, event: int) -> bool:
    """A press on a row: if the pointer moves on while the button is down, and the data source has something
    for the pasteboard, the rows are dragged."""
    from .appkit_events import DRAGGED, UP, _info, next_event

    name = "outlineView" if t.outline else "tableView"
    modern = f"{name}:pasteboardWriterForItem:" if t.outline else f"{name}:pasteboardWriterForRow:"
    older = f"{name}:writeItems:toPasteboard:" if t.outline else f"{name}:writeRowsWithIndexes:toPasteboard:"
    if not t.source or not (R.responds(t.source, modern) or R.responds(t.source, older)):
        return False
    x0, y0 = _info(R, event)["location"]
    while True:
        ev = next_event(R, 1 << DRAGGED | 1 << UP, None, True)
        if not ev or _info(R, ev)["type"] == UP:
            return False
        x, y = _info(R, ev)["location"]
        if abs(x - x0) + abs(y - y0) > 4:
            break
    rows = sorted(t.selection) if row in t.selection else [row]
    if R.responds(t.source, modern):
        items = []
        for r in rows:
            writer = R.send(t.source, modern, obj, t.items[r][0] if t.outline else r)
            if writer:
                item = R.send(R.send(R.host("NSDraggingItem").addr, "alloc"), "initWithPasteboardWriter:", writer)
                R.send(item, "setDraggingFrame:contents:", 0, fargs=R.send(obj, "rectOfRow:", r, full=True)[2])
                items.append(item)
        if not items:
            return False
        d = start(R, obj, items, obj, event)
        d.source = obj
        if R.responds(t.source, f"{name}:draggingSession:willBeginAtPoint:forRowIndexes:") and not t.outline:
            R.send(t.source, f"{name}:draggingSession:willBeginAtPoint:forRowIndexes:", obj, d.session,
                   new_index_set(R, rows), fargs=(0.0, 0.0))
        return True
    pb = named_board(R, "drag")
    R.send(pb, "clearContents")
    what = new_array(R, [t.items[r][0] for r in rows]) if t.outline else new_index_set(R, rows)
    if not R.send(t.source, older, obj, what, pb) & 0xFF:
        return False
    d = Drag(obj)
    d.board, d.start_view = pb, obj
    begin(R, d, (x0, y0))
    return True


@method("NSTableView", "setDraggingSourceOperationMask:forLocal:")
def _table_mask(R, obj, sel):
    R.state[("drag-mask", obj, R.x(3) & 0xFF)] = R.x(2)


@method("NSTableView", "draggingSession:sourceOperationMaskForDraggingContext:", "draggingSourceOperationMaskForLocal:")
def _table_source_mask(R, obj, sel):
    local = R.x(3) if sel.startswith("draggingSession") else R.x(2) & 0xFF
    R.ret(R.state.get(("drag-mask", obj, local), EVERY if local else 0))


@method("NSTableView", "draggingSession:endedAtPoint:operation:")
def _table_ended(R, obj, sel):
    from .appkit_table import table

    t = table(R, obj)
    tell = ("outlineView" if t.outline else "tableView") + ":draggingSession:endedAtPoint:operation:"
    if t.source and R.responds(t.source, tell):
        R.send(t.source, tell, obj, R.x(2), R.x(3), fargs=(R.d(0), R.d(1)))


def _proposal(R: Runtime, obj: int, t, info: int):
    """(row, on or above) under the pointer: the middle half of a row means the row itself."""
    from .appkit_table import count, row_at, row_rect

    _x, y = from_window(R, obj, *_drag(R, info).at)
    row = row_at(R, obj, y)
    if row < 0:
        return count(R, obj), ABOVE
    _rx, ry, _rw, rh = row_rect(R, obj, row)
    part = (y - ry) / rh if rh else 0.0
    return (row, ON) if 0.25 <= part <= 0.75 else (row + (part > 0.75), ABOVE)


def _outline_place(R: Runtime, obj: int, t, row: int, how: int):
    """The proposal as (parent item, child index); -1: on the item itself."""
    if how == ON:
        return t.items[row][0], -1
    if row < len(t.items):
        parent = t.items[row][3]
        before = [r for r in range(row) if t.items[r][3] == parent]
        return parent, len(before)
    return 0, sum(1 for i in t.items if i[1] == 0)


@method("NSTableView", "draggingEntered:", "draggingUpdated:")
def _table_over(R, obj, sel):
    from .appkit_table import table

    t, info = table(R, obj), R.x(2)
    row, how = _proposal(R, obj, t, info)
    t.drop, op = (row, how), 0
    if t.outline and t.source and R.responds(t.source, "outlineView:validateDrop:proposedItem:proposedChildIndex:"):
        item, index = _outline_place(R, obj, t, row, how)
        t.drop_item = (item, index)
        op = R.send(t.source, "outlineView:validateDrop:proposedItem:proposedChildIndex:", obj, info, item, index & EVERY)
    elif not t.outline and t.source and R.responds(t.source, "tableView:validateDrop:proposedRow:proposedDropOperation:"):
        op = R.send(t.source, "tableView:validateDrop:proposedRow:proposedDropOperation:", obj, info, row, how)
    if not op:
        t.drop = None
    R.ret(op)


@method("NSTableView", "setDropRow:dropOperation:")
def _table_set_drop(R, obj, sel):
    from .appkit_table import count, table

    row = R.x(2)
    table(R, obj).drop = (count(R, obj) if row >> 63 else row, R.x(3) if not row >> 63 else ON)


@method("NSOutlineView", "setDropItem:dropChildIndex:")
def _outline_set_drop(R, obj, sel):
    from .appkit_table import table

    t, item, index = table(R, obj), R.x(2), R.x(3)
    index = index - (1 << 64) if index >> 63 else index
    t.drop_item = (item, index)
    row = next((i for i, x in enumerate(t.items) if x[0] == item), -1)
    children = [i for i, x in enumerate(t.items) if x[3] == item]
    t.drop = (row, ON) if index < 0 or index >= 0x7FFFFFFF else \
        (children[index] if index < len(children) else (children[-1] if children else row) + 1, ABOVE)


@method("NSTableView", "draggingExited:", "concludeDragOperation:", "draggingEnded:")
def _table_out(R, obj, sel):
    from .appkit_table import table

    table(R, obj).drop = None
    appkit._changed(R, view(R, obj))


@method("NSTableView", "performDragOperation:")
def _table_perform(R, obj, sel):
    from .appkit_table import table

    t, info = table(R, obj), R.x(2)
    if t.drop is None or not t.source:
        return R.ret(0)
    if t.outline:
        item, index = t.drop_item
        return R.ret(R.send(t.source, "outlineView:acceptDrop:item:childIndex:", obj, info, item, index & EVERY) & 0xFF if
                     R.responds(t.source, "outlineView:acceptDrop:item:childIndex:") else 0)
    R.ret(R.send(t.source, "tableView:acceptDrop:row:dropOperation:", obj, info, *t.drop) & 0xFF if
          R.responds(t.source, "tableView:acceptDrop:row:dropOperation:") else 0)


def draw_drop(R: Runtime, obj: int, t, p) -> None:
    """Where the rows would go: a line between two, or a frame around one."""
    from .appkit_table import count, row_rect

    if t.drop is None:
        return
    row, how = t.drop
    n, width, blue = count(R, obj), view(R, obj).frame[2], (0.0, 0.48, 1.0, 1.0)
    if how == ON and row < n:
        x, y, w, h = row_rect(R, obj, row)
        return p.round_rect((x + 1, y + 1, w - 2, h - 2), 4, 4, blue, False, 2)
    y = row_rect(R, obj, row)[1] if row < n else sum(row_rect(R, obj, n - 1)[1::2]) if n else 0.0
    p.fill_rect((0.0, max(0.0, y - 1), width, 2.0), blue)


# ======================================================================= text

@method("NSTextView", "draggingEntered:", "draggingUpdated:")
def _text_over(R, obj, sel):
    d = _drag(R, R.x(2))
    R.ret(COPY if view(R, obj) and R.send(obj, "isEditable") & 0xFF and d.mask & (COPY | GENERIC) else 0)


@method("NSTextView", "performDragOperation:")
def _text_perform(R, obj, sel):
    d = _drag(R, R.x(2))
    paths = files(R, board(R, d.board))
    at = R.send(obj, "characterIndexForInsertionAtPoint:", fargs=from_window(R, obj, *d.at)) if \
        R.responds(obj, "characterIndexForInsertionAtPoint:") else NOT_FOUND
    if at != NOT_FOUND:
        R.send(obj, "setSelectedRange:", at, 0)
    if paths:
        R.send(obj, "insertText:replacementRange:", new_string(R, " ".join(paths)), NOT_FOUND, 0)
        return R.ret(1)
    R.ret(R.send(obj, "readSelectionFromPasteboard:", d.board) & 0xFF)

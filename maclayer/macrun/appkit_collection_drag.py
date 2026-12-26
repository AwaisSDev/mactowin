"""Items of an NSCollectionView dragged away with the mouse, and things dropped on one: between two items or on one."""

from __future__ import annotations

from typing import Any, List, Optional, Tuple

from . import appkit
from .appkit import view
from .appkit_collection import ITEM, _a, _all_paths, _has, _path, _view_for, collection, item_at, prepare
from .appkit_drag import EVERY, Drag, _drag, begin, start
from .appkit_extras import from_window
from .appkit_pasteboard import named_board
from .foundation import new_set
from .foundation_collections import new_index_set
from .foundation_objects import _ip
from .objc import Runtime, method

ON, BEFORE = 0, 1


def _delegate(R: Runtime, c, *sels: str) -> str:
    """The first of these methods that the delegate has (those by index path come before the older ones by index)."""
    return next((s for s in sels if _has(R, c.delegate, s)), "")


def _those(R: Runtime, sel: str, paths: List[tuple]) -> int:
    return new_set(R, [_path(R, p) for p in paths]) if "Path" in sel else new_index_set(R, [p[1] for p in paths])


def _picture(R: Runtime, obj: int, at: tuple) -> Tuple[int, tuple]:
    """What an item looks like, and where it is."""
    c = collection(R, obj)
    what = c.shown.get((ITEM, "", at))
    v = _view_for(R, what, ITEM) if what else 0
    if not v:
        return 0, (0.0, 0.0, 32.0, 32.0)
    x, y, w, h = view(R, v).frame
    if w < 1 or h < 1:
        return 0, (x, y, w, h)
    rep = R.send(v, "bitmapImageRepForCachingDisplayInRect:", fargs=(0.0, 0.0, w, h))
    if not rep:
        return 0, (x, y, w, h)
    R.send(v, "cacheDisplayInRect:toBitmapImageRep:", rep, fargs=(0.0, 0.0, w, h))
    image = R.send(R.send(R.host("NSImage").addr, "alloc"), "initWithSize:", fargs=(w, h))
    R.send(image, "addRepresentation:", rep)
    return image, (x, y, w, h)


def item_drag(R: Runtime, obj: int, at: tuple, event: int) -> bool:
    """A press on an item: if the pointer moves on while the button is down, and the delegate has something for the pasteboard, it is
    dragged, and with it the others that are chosen."""
    from .appkit_events import DRAGGED, UP, _info, next_event

    c = collection(R, obj)
    writer = _delegate(R, c, "collectionView:pasteboardWriterForItemAtIndexPath:", "collectionView:pasteboardWriterForItemAtIndex:")
    whole = _delegate(R, c, "collectionView:writeItemsAtIndexPaths:toPasteboard:", "collectionView:writeItemsAtIndexes:toPasteboard:")
    if not writer and not whole:
        return False
    x0, y0 = _info(R, event)["location"]
    while True:
        ev = next_event(R, 1 << DRAGGED | 1 << UP, None, True)
        if not ev or _info(R, ev)["type"] == UP:
            return False
        x, y = _info(R, ev)["location"]
        if abs(x - x0) + abs(y - y0) > 4:
            break
    paths = sorted(c.selection) if at in c.selection else [at]
    may = _delegate(R, c, "collectionView:canDragItemsAtIndexPaths:withEvent:", "collectionView:canDragItemsAtIndexes:withEvent:")
    if may and not R.send(c.delegate, may, obj, _those(R, may, paths), event) & 0xFF:
        return False
    if writer:
        items = []
        for p in paths:
            what = R.send(c.delegate, writer, obj, _path(R, p) if "Path" in writer else p[1])
            if what:
                item = R.send(R.send(R.host("NSDraggingItem").addr, "alloc"), "initWithPasteboardWriter:", what)
                image, frame = _picture(R, obj, p)
                R.send(item, "setDraggingFrame:contents:", image, fargs=frame)
                items.append(item)
        if not items:
            return False
        d = start(R, obj, items, obj, event)
    else:
        pb = named_board(R, "drag")
        R.send(pb, "clearContents")
        if not R.send(c.delegate, whole, obj, _those(R, whole, paths), pb) & 0xFF:
            return False
        d = Drag(obj)
        d.board, d.start_view = pb, obj
        image, frame = _picture(R, obj, at)
        if image:
            px, py = from_window(R, obj, x0, y0)
            d.image, d.image_size, d.grip = image, frame[2:], (px - frame[0], py - frame[1])
        begin(R, d, (x0, y0))
    tell = _delegate(R, c, "collectionView:draggingSession:willBeginAtPoint:forItemsAtIndexPaths:",
                     "collectionView:draggingSession:willBeginAtPoint:forItemsAtIndexes:")
    if tell:
        R.send(c.delegate, tell, obj, d.session, _those(R, tell, paths), fargs=(x0, y0))
    return True


@method("NSCollectionView", "setDraggingSourceOperationMask:forLocal:")
def _mask(R, obj, sel):
    R.state[("drag-mask", obj, R.x(3) & 0xFF)] = R.x(2)


@method("NSCollectionView", "draggingSession:sourceOperationMaskForDraggingContext:", "draggingSourceOperationMaskForLocal:")
def _source_mask(R, obj, sel):
    local = R.x(3) if sel.startswith("draggingSession") else R.x(2) & 0xFF
    R.ret(R.state.get(("drag-mask", obj, local), EVERY if local else 0))


@method("NSCollectionView", "draggingSession:endedAtPoint:operation:")
def _ended(R, obj, sel):
    c = collection(R, obj)
    if _has(R, c.delegate, "collectionView:draggingSession:endedAtPoint:dragOperation:"):
        R.send(c.delegate, "collectionView:draggingSession:endedAtPoint:dragOperation:", obj, R.x(2), R.x(3), fargs=(R.d(0), R.d(1)))


# ======================================================================= dropping

def _frame(R: Runtime, obj: int, at: tuple) -> Optional[tuple]:
    found = R.send(collection(R, obj).layout, "layoutAttributesForItemAtIndexPath:", _path(R, at))
    return _a(R, found).frame if found else None


def _proposal(R: Runtime, obj: int, info: int) -> Tuple[tuple, int]:
    """(index path, on or before) for the pointer: the middle half of an item means itself."""
    prepare(R, obj)
    x, y = from_window(R, obj, *_drag(R, info).at)
    at = item_at(R, obj, x, y)
    if at is not None:
        fx, _fy, fw, _fh = _frame(R, obj, at) or (x, y, 1.0, 1.0)
        part = (x - fx) / (fw or 1.0)
        return (at, ON) if 0.25 <= part <= 0.75 else ((at[0], at[1] + (part > 0.75)), BEFORE)
    last: Any = None
    for p in _all_paths(R, obj):                          # beside them: in its line, before the first that is further right
        f = _frame(R, obj, p)
        if f is None or y >= f[1] + f[3]:
            last = p
            continue
        if y < f[1] or x < f[0]:
            return p, BEFORE
        last = p
    return ((last[0], last[1] + 1) if last else (0, 0)), BEFORE


@method("NSCollectionView", "draggingEntered:", "draggingUpdated:")
def _over(R, obj, sel):
    c, info = collection(R, obj), R.x(2)
    at, how = _proposal(R, obj, info)
    ask = _delegate(R, c, "collectionView:validateDrop:proposedIndexPath:dropOperation:", "collectionView:validateDrop:proposedIndex:dropOperation:")
    op = 0
    if ask:
        m = R.m
        cells = m.libc.malloc_(16)                        # (it may name another place)
        m.put_u64(cells, _path(R, at) if "Path" in ask else at[1])
        m.put_u64(cells + 8, how)
        op = R.send(c.delegate, ask, obj, info, cells, cells + 8)
        there, how = m.u64(cells), m.u64(cells + 8)
        at = (_ip(R, there) if there else at) if "Path" in ask else (0, there)
        m.libc.free_(cells)
    c.drop = (tuple(at), how) if op else None
    appkit._changed(R, view(R, obj))
    R.ret(op)


@method("NSCollectionView", "draggingExited:", "concludeDragOperation:", "draggingEnded:")
def _out(R, obj, sel):
    collection(R, obj).drop = None
    appkit._changed(R, view(R, obj))


@method("NSCollectionView", "performDragOperation:")
def _perform(R, obj, sel):
    c, info = collection(R, obj), R.x(2)
    take = _delegate(R, c, "collectionView:acceptDrop:indexPath:dropOperation:", "collectionView:acceptDrop:index:dropOperation:")
    if c.drop is None or not take:
        return R.ret(0)
    at, how = c.drop
    R.ret(R.send(c.delegate, take, obj, info, _path(R, at) if "Path" in take else at[1], how) & 0xFF)


def draw_drop(R: Runtime, obj: int, p) -> None:
    """Where it would go: a line before an item, or a frame around one."""
    c = collection(R, obj)
    if c.drop is None:
        return
    at, how, blue = *c.drop, (0.0, 0.48, 1.0, 1.0)
    f = _frame(R, obj, at) if at in _all_paths(R, obj) else None
    if f is not None and how == ON:
        return p.round_rect((f[0] - 1, f[1] - 1, f[2] + 2, f[3] + 2), 4, 4, blue, False, 2)
    if f is None and at[1]:
        f = _frame(R, obj, (at[0], at[1] - 1))
        f = (f[0] + f[2] + 6, *f[1:]) if f is not None else None
    if f is not None:
        p.fill_rect((max(0.0, f[0] - 4), f[1], 2.0, f[3]), blue)

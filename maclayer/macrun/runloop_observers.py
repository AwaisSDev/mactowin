"""CFRunLoopObserver: what a program wants done at the turns of the run loop. SwiftUI puts its changes on the screen just before
the loop goes to sleep."""

from __future__ import annotations

from typing import List

from .libsystem import libc
from .objc import Runtime, _R, host_class
from .watchers import _context_info

ENTRY, BEFORE_TIMERS, BEFORE_SOURCES, BEFORE_WAITING, AFTER_WAITING, EXIT = 1, 2, 4, 32, 64, 128

host_class("__CFRunLoopObserver", "NSObject")


class Observer:
    def __init__(self, obj: int, activities: int, repeats: bool, order: int, function: int, info: int, block: int):
        self.obj, self.activities, self.repeats, self.order = obj, activities, repeats, order
        self.function, self.info, self.block, self.valid = function, info, block, True


def _added(R: Runtime) -> List[Observer]:
    return R.data_cells.setdefault("cf observers", [])                                  # type: ignore[return-value]


def tell(R: Runtime, activity: int) -> None:
    """The run loop is at one of its turns."""
    from .objc import call_block

    for o in sorted((o for o in _added(R) if o.activities & activity), key=lambda o: o.order):
        if not o.valid or o not in _added(R):
            continue
        if not o.repeats:
            o.valid = False
            _added(R).remove(o)
        if o.block:
            call_block(R, o.block, o.obj, activity)
        elif o.function:
            R.m.call(o.function, o.obj, activity, o.info)


def about_to_wait(R: Runtime) -> None:
    if R.data_cells.get("cf observers") and not R.data_cells.get("telling observers"):
        R.data_cells["telling observers"] = True                                        # type: ignore[assignment]
        try:
            tell(R, BEFORE_WAITING)
            tell(R, AFTER_WAITING)
        finally:
            R.data_cells["telling observers"] = False                                   # type: ignore[assignment]


@libc("CFRunLoopObserverCreate", "CFRunLoopObserverCreateWithHandler")
def _create(L):
    R = _R(L)
    obj = R.alloc(R.host("__CFRunLoopObserver"))
    order = L.sarg(3)
    if L.stub_kind.endswith("Handler"):
        block = R.send(L.arg(4), "copy") if L.arg(4) else 0
        R.state[obj] = Observer(obj, L.arg(1), bool(L.arg(2) & 0xFF), order, 0, 0, block)
    else:
        R.state[obj] = Observer(obj, L.arg(1), bool(L.arg(2) & 0xFF), order, L.arg(4), _context_info(L, L.arg(5)), 0)
    L.ret(obj)


@libc("CFRunLoopAddObserver")
def _add(L):
    R = _R(L)
    o = R.state.get(L.arg(1))
    if isinstance(o, Observer) and o.valid and o not in _added(R):
        _added(R).append(o)


@libc("CFRunLoopRemoveObserver", "CFRunLoopObserverInvalidate")
def _remove(L):
    R = _R(L)
    o = R.state.get(L.arg(0 if L.stub_kind.endswith("Invalidate") else 1))
    if o in _added(R):
        _added(R).remove(o)
    if isinstance(o, Observer) and L.stub_kind.endswith("Invalidate"):
        o.valid = False


@libc("CFRunLoopContainsObserver")
def _contains(L):
    R = _R(L)
    L.ret(int(R.state.get(L.arg(1)) in _added(R)))


@libc("CFRunLoopObserverIsValid")
def _is_valid(L):
    L.ret(int(getattr(_R(L).state.get(L.arg(0)), "valid", False)))


@libc("CFRunLoopObserverGetActivities")
def _activities(L):
    L.ret(getattr(_R(L).state.get(L.arg(0)), "activities", 0))

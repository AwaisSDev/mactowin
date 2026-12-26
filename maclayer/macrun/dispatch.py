"""libdispatch (Grand Central Dispatch): queues, groups, timers and data, on macrun's green threads.

A queue is an Objective-C object (OS_dispatch_queue, as on macOS: ARC retains queues and Swift
sees them as a class). Work for the main queue runs on the main thread from the run loop (the GUI
backend's event loop, or dispatch_main()). Work for any other queue runs on green-thread workers:
a serial queue has at most one, a concurrent queue up to four. A worker is a trampoline in guest
code: its stub calls each work item with the return address pointing back at the stub, so an item
runs as ordinary guest code, free to block (semaphores, locks, sleeps) as any thread can.
"""

from __future__ import annotations

import collections
import heapq
import struct
import time
from typing import Callable, Deque, Dict, List, NamedTuple, Optional, Tuple

from .libsystem import libc
from .objc import Runtime, data_provider, host_class
from .threads import dispatch_deadline

for _n in ("OS_dispatch_object", ):
    host_class(_n, "NSObject")
for _n in ("OS_dispatch_queue", "OS_dispatch_group", "OS_dispatch_semaphore", "OS_dispatch_source", "OS_dispatch_data"):
    host_class(_n, "OS_dispatch_object")
host_class("OS_dispatch_queue_main", "OS_dispatch_queue")

FOREVER = 0xFFFFFFFFFFFFFFFF
WORKER = "_maclayer_dispatch_worker"
TIMER = "_maclayer_dispatch_timer"
CONCURRENT_WORKERS = 4

class Item(NamedTuple):
    """A work item: call fn(ctx)."""
    fn: int
    ctx: int
    group: int = 0
    is_block: bool = False                 # ctx is a copied block, released afterwards
    barrier: bool = False                  # runs alone, even on a concurrent queue
    waiter: Optional[dict] = None          # instead of code: a dispatch_sync waiting for its turn
    done: Optional[Callable[[], None]] = None       # called when it has run


class Queue:
    def __init__(self, label: str, concurrent: bool, main: bool = False):
        self.label = label
        self.concurrent = concurrent
        self.main = main
        self.items: Deque[Item] = collections.deque()
        self.workers = 0                                # threads made for this queue
        self.starting = 0                               # those that have not taken an item yet
        self.running = 0                                # items being run
        self.exclusive = False                          # ... by one that runs alone
        self.granted: Optional[Item] = None             # a dispatch_sync told to go on that has not yet
        self.suspended = 0
        self.specific: Dict[int, int] = {}
        self.label_ptr = 0

    def next(self) -> Optional[Item]:
        """Take the first item if it may run now: a serial queue's items and barriers run alone."""
        if not self.items or self.suspended or self.exclusive:
            return None
        alone = not self.concurrent or self.items[0].barrier
        if alone and self.running:
            return None
        self.running += 1
        self.exclusive = alone
        return self.items.popleft()

    def next_waiter(self, R: Runtime) -> bool:
        """If a dispatch_sync is first in line and may run now, wake it."""
        if not self.items or self.items[0].waiter is None:
            return False
        item = self.next()
        if item is None:
            return False
        item.waiter["ready"] = True
        self.granted = item if self.exclusive else None
        R.m.sched.wake_all()
        return True

    def take_turn(self, R: Runtime, me: dict) -> None:
        """The queue is for a thread that is parked in a Python frame below the one that wants it now (me): it
        could go on only after me, so me goes first."""
        g, sched = self.granted, R.m.sched
        if g is None or not g.waiter["ready"] or g.waiter["thread"] not in sched.parked:
            return
        mine = next((i for i in self.items if i.waiter is me), None)
        if mine is not None:
            self.items.remove(mine)
            g.waiter["ready"], me["ready"] = False, True
            g.waiter["thread"].blocked = True
            self.items.appendleft(g)
            self.granted = mine


class Group:
    def __init__(self):
        self.count = 0
        self.notify: List[Tuple[int, Item]] = []      # (queue, item)


class Source:
    def __init__(self, kind: str, queue: int, handle: int = 0, mask: int = 0):
        self.kind, self.queue, self.handle, self.mask = kind, queue, handle, mask
        self.data = 0                                  # what the handler is told
        self.merged: Optional[int] = None              # what came while it was busy or not started
        self.busy = False                              # the handler is queued or runs
        self.watched = False                           # (see watchers)
        self.state: object = None
        self.next_look = 0.0
        self.handler: Optional[Item] = None
        self.cancel_handler: Optional[Item] = None
        self.interval = 0.0
        self.start = 0.0
        self.active = False
        self.cancelled = False
        self.generation = 0


def _R(L) -> Runtime:
    return L.m.objc


def _state(R: Runtime) -> dict:
    st = R.data_cells.get("dispatch")
    if st is None:
        st = R.data_cells["dispatch"] = {"main": 0, "globals": {}, "pending_main": False, "concurrent_attr": 0,
                                          "thread_queue": {}}
    return st


def new_queue(R: Runtime, label: str, concurrent: bool, main: bool = False) -> int:
    obj = R.alloc(R.host("OS_dispatch_queue_main" if main else "OS_dispatch_queue"), 64)
    q = Queue(label, concurrent, main)
    q.label_ptr = R._cstr(label)
    R.state[obj] = q
    return obj


def main_queue(R: Runtime) -> int:
    st = _state(R)
    if not st["main"]:
        st["main"] = new_queue(R, "com.apple.main-thread", False, True)
    return st["main"]


def _queue(R: Runtime, obj: int) -> Optional[Queue]:
    q = R.state.get(obj) if obj else None
    return q if isinstance(q, Queue) else None


@data_provider("__dispatch_main_q")
def _main_q_symbol(R):
    return main_queue(R)            # dispatch_get_main_queue() is &_dispatch_main_q


@data_provider("__dispatch_queue_attr_concurrent")
def _concurrent_attr_symbol(R):
    st = _state(R)
    if not st["concurrent_attr"]:
        st["concurrent_attr"] = R.m.alloc_data(64)
    return st["concurrent_attr"]


def _finished(R: Runtime, item: Item) -> None:
    """An item has run: its group is told, and its block let go."""
    if item.done is not None:
        item.done()
    if item.group:
        _group_leave(R, item.group)
    if item.is_block:
        from .objc import block_release
        block_release(R, item.ctx)


def _pump(R: Runtime, qobj: int, q: Queue) -> None:
    """Something changed: let dispatch_sync calls whose turn it is go on, and give the rest threads."""
    while q.next_waiter(R):
        pass
    if q.items and q.items[0].waiter is None:
        _ensure_worker(R, qobj, q)


def _leave_queue(R: Runtime, qobj: int, q: Queue) -> None:
    q.running -= 1
    q.exclusive = False
    _pump(R, qobj, q)


def _block_item(R: Runtime, block: int, group: int = 0) -> Item:
    """A block to run later: copied (Block_copy), called through its invoke pointer."""
    copied = R.send(block, "copy") or block
    return Item(R.m.u64(copied + 16), copied, group, True)


# ======================================================================= running work

def enqueue(R: Runtime, qobj: int, item: Item) -> None:
    q = _queue(R, qobj)
    if q is None:
        q = _queue(R, main_queue(R))
        qobj = main_queue(R)
    q.items.append(Item(*item))
    if q.main:
        _schedule_main(R)
    else:
        _pump(R, qobj, q)


def _schedule_main(R: Runtime) -> None:
    from .appkit import app_state

    st = _state(R)
    backend = app_state(R).backend
    if backend is not None and not st["pending_main"]:
        st["pending_main"] = True
        backend.after(0.0, lambda: drain_main(R))


def drain_main(R: Runtime) -> int:
    """Run the main queue's work items (on the main thread, from the run loop). Returns how many."""
    st = _state(R)
    st["pending_main"] = False
    q = _queue(R, main_queue(R))
    # Those that were there when this began, and no more: a block that queues its successor would keep the run loop from everything
    # else for good (input, timers, the turns of other threads).
    done, waiting = 0, len(q.items)
    while q.items and done < waiting:
        item = q.items.popleft()
        R.m.call(item.fn, item.ctx)
        done += 1
        _finished(R, item)
    if q.items:
        _schedule_main(R)
    return done


def on_backend_ready(R: Runtime) -> None:
    """The GUI backend exists now: run main-queue work queued before it, and let it keep the timers."""
    timers = _state(R).get("timers", [])
    if timers:
        from .appkit import app_state

        waiting, timers[:] = sorted(timers), []
        for when, _n, fn in waiting:
            app_state(R).backend.after(max(0.0, when - time.time()), fn)
        R.m.sched.wake_all()                         # (the timer thread sees it has nothing left to do)
    if _queue(R, main_queue(R)).items:
        _schedule_main(R)


def _ensure_worker(R: Runtime, qobj: int, q: Queue) -> None:
    limit = CONCURRENT_WORKERS if q.concurrent else 1
    if q.starting >= min(limit, len(q.items)) or q.workers >= CONCURRENT_WORKERS or q.suspended or q.exclusive:
        return                                       # (after an exclusive item, _leave_queue asks again)
    q.workers += 1
    q.starting += 1
    _start_thread(R, WORKER, qobj)


def _start_thread(R: Runtime, stub: str, arg: int) -> None:
    m = R.m
    S = m.sched
    if S.base_ctx is None:
        S.base_ctx = m.uc.context_save()
    S.create(m.stub_for(stub), arg, 0x40_0000).detached = True
    if m.call_depth == 0 and m.current_stub is not None:
        m.restart_after_stub()                       # so time slicing includes the new thread


@libc(WORKER.lstrip("_"))
def _worker(L):
    """A queue's worker thread: run the next item, returning here afterwards; exit when none is left."""
    R = _R(L)
    m = L.m
    t = m.sched.current
    me = m.stub_for(WORKER)
    st = getattr(t, "dispatch", None)
    if st is None:                                   # first entry: x0 is the queue
        st = t.dispatch = {"queue": L.arg(0), "lr": m.take_return(), "item": None}
        _state(R)["thread_queue"][t.handle] = L.arg(0)
        _queue(R, st["queue"]).starting -= 1
    q = _queue(R, st["queue"])
    if st["item"] is not None:                       # back from an item
        item, st["item"] = st["item"], None
        q.running -= 1
        q.exclusive = False
        _finished(R, item)
    while q.next_waiter(R):
        pass
    item = q.next() if q.items and q.items[0].waiter is None else None
    if item is not None:
        st["item"] = item
        if q.items:
            _ensure_worker(R, st["queue"], q)        # others may run beside this one
        m.set_x(0, item.ctx)
        m.return_to(me)                              # the item returns into this stub
        m.redirect_pc = item.fn
        return
    q.workers -= 1
    _state(R)["thread_queue"].pop(t.handle, None)
    m.return_to(st["lr"])                            # back to the thread's exit
    L.ret(0)


def current_queue(R: Runtime) -> int:
    t = R.m.sched.current
    inline = getattr(t, "dispatch_sync", None)
    if inline:
        return inline[-1][1]                         # inside dispatch_sync: that queue
    if t is R.m.sched.main:
        return main_queue(R)
    return _state(R)["thread_queue"].get(t.handle, 0)


# ======================================================================= queues

@libc("dispatch_get_main_queue")
def _get_main_queue(L):
    L.ret(main_queue(_R(L)))


def _get_global(R: Runtime, key: int = 0) -> int:
    globals_ = _state(R)["globals"]
    if key not in globals_:
        globals_[key] = new_queue(R, f"com.apple.root.qos.{key}", True)
    return globals_[key]


@libc("dispatch_get_global_queue")
def _get_global_queue(L):
    L.ret(_get_global(_R(L), L.sarg(0)))


@libc("dispatch_queue_create", "dispatch_queue_create_with_target$V2", "dispatch_queue_create_with_target")
def _queue_create(L):
    R = _R(L)
    label = L.s(0).decode("utf-8", "replace") if L.arg(0) else ""
    attr = L.arg(1)
    concurrent = bool(attr) and attr == _state(R)["concurrent_attr"] or bool(R.state.get(("concurrent_attr", attr)))
    L.ret(new_queue(R, label, concurrent))


@libc("dispatch_queue_attr_make_with_qos_class", "dispatch_queue_attr_make_initially_inactive",
      "dispatch_queue_attr_make_with_autorelease_frequency")
def _queue_attr(L):
    L.ret(L.arg(0))


@libc("dispatch_queue_get_label")
def _queue_label(L):
    R = _R(L)
    q = _queue(R, L.arg(0) or current_queue(R))
    L.ret(q.label_ptr if q else 0)


@libc("dispatch_get_current_queue")
def _get_current_queue(L):
    L.ret(current_queue(_R(L)))


@libc("dispatch_set_target_queue", "dispatch_set_finalizer_f", "dispatch_set_context", "dispatch_queue_set_width",
      "dispatch_set_qos_class_floor", "dispatch_workloop_set_autorelease_frequency")
def _queue_ignore(L):
    pass


@libc("dispatch_get_context")
def _get_context(L):
    L.ret(0)


@libc("dispatch_queue_set_specific")
def _set_specific(L):
    q = _queue(_R(L), L.arg(0))
    if q is not None:
        if L.arg(2):
            q.specific[L.arg(1)] = L.arg(2)
        else:
            q.specific.pop(L.arg(1), None)


@libc("dispatch_queue_get_specific")
def _queue_get_specific(L):
    q = _queue(_R(L), L.arg(0))
    L.ret(q.specific.get(L.arg(1), 0) if q else 0)


@libc("dispatch_get_specific")
def _get_specific(L):
    R = _R(L)
    q = _queue(R, current_queue(R))
    L.ret(q.specific.get(L.arg(0), 0) if q else 0)


# --- async / sync

@libc("dispatch_async", "dispatch_barrier_async")
def _async(L):
    R = _R(L)
    enqueue(R, L.arg(0), _block_item(R, L.arg(1))._replace(barrier="barrier" in L.stub_kind))


@libc("dispatch_async_f", "dispatch_barrier_async_f")
def _async_f(L):
    enqueue(_R(L), L.arg(0), Item(L.arg(2), L.arg(1), barrier="barrier" in L.stub_kind))


SYNC_RETURN = "_maclayer_dispatch_sync_return"


def _on_queue(R: Runtime, qobj: int) -> bool:
    """Is the current thread running an item of this queue already?"""
    t = R.m.sched.current
    st = getattr(t, "dispatch", None)
    return bool(st and st["queue"] == qobj) or any(q == qobj for _lr, q, _h in getattr(t, "dispatch_sync", ()))


def _run_inline(L, qobj: int, fn: int, ctx: int) -> None:
    """dispatch_sync: when the queue gets to it, run fn(ctx) on this thread as code of queue qobj
    (dispatch_get_specific sees its data), returning to the caller through SYNC_RETURN, which restores
    the queue."""
    R = _R(L)
    m = L.m
    t = m.sched.current
    q = _queue(R, qobj)
    held = False
    if q is not None and not q.main and not _on_queue(R, qobj):
        w = t.wait if isinstance(t.wait, dict) and t.wait.get("kind") == "dispatch_sync" else None
        if w is None:
            t.wait = w = {"kind": "dispatch_sync", "ready": False, "thread": t}
            q.items.append(Item(0, 0, barrier="barrier" in L.stub_kind, waiter=w))
            _pump(R, qobj, q)
        if not w["ready"]:
            q.take_turn(R, w)
        if not w["ready"]:
            return m.sched.block()                   # (retries this call when woken)
        t.wait = None
        q.granted = None
        held = True
    stack = getattr(t, "dispatch_sync", None)
    if stack is None:
        stack = t.dispatch_sync = []
    stack.append((m.take_return(), qobj, held))
    m.return_to(m.stub_for(SYNC_RETURN))
    m.set_x(0, ctx)
    m.redirect_pc = fn


@libc(SYNC_RETURN.lstrip("_"))
def _sync_return(L):
    R = _R(L)
    result = L.m.returned
    lr, qobj, held = L.m.sched.current.dispatch_sync.pop()
    if held:
        _leave_queue(R, qobj, _queue(R, qobj))
    L.m.return_to(lr)
    L.ret(result)                                    # the function's result is left as it is


@libc("dispatch_sync", "dispatch_barrier_sync", "dispatch_async_and_wait")
def _sync(L):
    block = L.arg(1)
    _run_inline(L, L.arg(0), L.m.u64(block + 16), block)


@libc("dispatch_sync_f", "dispatch_barrier_sync_f", "dispatch_async_and_wait_f")
def _sync_f(L):
    _run_inline(L, L.arg(0), L.arg(2), L.arg(1))


@libc("dispatch_apply")
def _apply(L):
    n, block = L.arg(0), L.arg(2)
    invoke = L.m.u64(block + 16)
    for i in range(n):
        L.m.call(invoke, block, i)


@libc("dispatch_apply_f")
def _apply_f(L):
    n, ctx, fn = L.arg(0), L.arg(2), L.arg(3)
    for i in range(n):
        L.m.call(fn, ctx, i)


def _delay(L, when: int) -> float:
    if when == FOREVER:
        return -1.0
    return max(0.0, dispatch_deadline(L.m, when) - time.time())


def aside(fn):
    """What the host's loop does for other threads of the program: on a Mac the main thread's run loop sleeps meanwhile, so its observers
    are not told of it."""
    def run():
        fn()
    run.aside = True                                       # type: ignore[attr-defined]
    return run


def later(R: Runtime, seconds: float, fn) -> None:
    """Call a Python function after a delay: by the GUI's event loop, or without one by a thread that
    sleeps until then."""
    from .appkit import app_state

    backend = app_state(R).backend
    if backend is not None:
        backend.after(seconds, fn)
        return
    st = _state(R)
    st["timer_count"] = st.get("timer_count", 0) + 1
    timers = st.setdefault("timers", [])
    heapq.heappush(timers, (time.time() + seconds, st["timer_count"], fn))
    if not st.get("timer_thread"):
        st["timer_thread"] = True
        _start_thread(R, TIMER, 0)
    else:
        R.m.sched.wake_all()                         # (it may be earlier than what the thread waits for)


@libc(TIMER.lstrip("_"))
def _timer_thread(L):
    R = _R(L)
    st = _state(R)
    timers = st["timers"]
    while timers and timers[0][0] <= time.time():
        heapq.heappop(timers)[2]()
    if timers:
        return L.m.sched.block(timers[0][0])         # (retries this call)
    st["timer_thread"] = False                       # nothing left: the thread ends


def _enqueue_later(R: Runtime, seconds: float, qobj: int, item: Item) -> None:
    if seconds > 0:
        later(R, seconds, lambda: enqueue(R, qobj, item))
    else:
        enqueue(R, qobj, item)


@libc("dispatch_after")
def _after(L):
    R = _R(L)
    seconds = _delay(L, L.arg(0))
    if seconds >= 0:
        _enqueue_later(R, seconds, L.arg(1), _block_item(R, L.arg(2)))


@libc("dispatch_after_f")
def _after_f(L):
    R = _R(L)
    seconds = _delay(L, L.arg(0))
    if seconds >= 0:
        _enqueue_later(R, seconds, L.arg(1), Item(L.arg(3), L.arg(2)))


@libc("dispatch_main")
def _dispatch_main(L):
    """Never returns: runs the main queue (and timers) while other threads work."""
    R = _R(L)
    from .appkit import app_state

    backend = app_state(R).backend
    if backend is not None:
        backend.run()
        return
    S = L.m.sched
    if drain_main(R) == 0:
        if S.alive < 2:
            time.sleep(0.01)
        S.block(time.time() + 0.01)          # let the workers run, then look again (retried)
        return
    L.m.redirect_pc = L.m.current_stub       # call again (never returns)


# ======================================================================= groups

def _group(R: Runtime, obj: int) -> Optional[Group]:
    g = R.state.get(obj) if obj else None
    return g if isinstance(g, Group) else None


@libc("dispatch_group_create")
def _group_create(L):
    R = _R(L)
    obj = R.alloc(R.host("OS_dispatch_group"), 32)
    R.state[obj] = Group()
    L.ret(obj)


@libc("dispatch_group_enter")
def _group_enter(L):
    g = _group(_R(L), L.arg(0))
    if g is not None:
        g.count += 1


def _group_leave(R: Runtime, obj: int) -> None:
    g = _group(R, obj)
    if g is None:
        return
    g.count = max(0, g.count - 1)
    if g.count == 0:
        pending, g.notify = g.notify, []
        for qobj, item in pending:
            enqueue(R, qobj, item)
        R.m.sched.wake_all()


@libc("dispatch_group_leave")
def _group_leave_fn(L):
    _group_leave(_R(L), L.arg(0))


@libc("dispatch_group_async")
def _group_async(L):
    R = _R(L)
    g = _group(R, L.arg(0))
    if g is not None:
        g.count += 1
    enqueue(R, L.arg(1), _block_item(R, L.arg(2), L.arg(0) if g else 0))


@libc("dispatch_group_async_f")
def _group_async_f(L):
    R = _R(L)
    g = _group(R, L.arg(0))
    if g is not None:
        g.count += 1
    enqueue(R, L.arg(1), Item(L.arg(3), L.arg(2), L.arg(0) if g else 0))


@libc("dispatch_group_notify")
def _group_notify(L):
    R = _R(L)
    g = _group(R, L.arg(0))
    item = _block_item(R, L.arg(2))
    if g is None or g.count == 0:
        enqueue(R, L.arg(1), item)
    else:
        g.notify.append((L.arg(1), item))


@libc("dispatch_group_notify_f")
def _group_notify_f(L):
    R = _R(L)
    g = _group(R, L.arg(0))
    item = Item(L.arg(3), L.arg(2))
    if g is None or g.count == 0:
        enqueue(R, L.arg(1), item)
    else:
        g.notify.append((L.arg(1), item))


@libc("dispatch_group_wait")
def _group_wait(L):
    R = _R(L)
    g = _group(R, L.arg(0))
    if g is None or g.count == 0:
        return L.ret(0)
    timeout = L.arg(1)
    if timeout == 0:
        return L.ret(49)                               # KERN_OPERATION_TIMED_OUT
    deadline = None if timeout == FOREVER else dispatch_deadline(L.m, timeout)
    if deadline is not None and time.time() >= deadline:
        return L.ret(49)
    if L.m.sched.current is L.m.sched.main and _queue(R, main_queue(R)).items:
        drain_main(R)                                  # (work the group may wait for)
    L.m.sched.block(deadline)


# ======================================================================= sources (timers)

def _source(R: Runtime, obj: int) -> Optional[Source]:
    s = R.state.get(obj) if obj else None
    return s if isinstance(s, Source) else None


@data_provider("__dispatch_source_type_timer")
def _timer_type(R):
    return _type_cell(R, "timer")


for _kind in ("read", "write", "signal", "proc", "vnode", "data_add", "data_or", "data_replace", "mach_recv",
              "mach_send", "memorypressure"):
    data_provider(f"__dispatch_source_type_{_kind}")(lambda R, k=_kind: _type_cell(R, k))


def _type_cell(R: Runtime, kind: str) -> int:
    cells = R.data_cells.setdefault("dispatch_source_types", {})
    if kind not in cells:
        cells[kind] = R.m.alloc_data(16)
        R.data_cells.setdefault("dispatch_source_kind", {})[cells[kind]] = kind
    return cells[kind]


@libc("dispatch_source_create")
def _source_create(L):
    R = _R(L)
    kind = R.data_cells.get("dispatch_source_kind", {}).get(L.arg(0), "other")
    obj = R.alloc(R.host("OS_dispatch_source"), 32)
    R.state[obj] = Source(kind, L.arg(3) or main_queue(R), L.arg(1), L.arg(2))
    L.ret(obj)


@libc("dispatch_source_set_timer")
def _source_set_timer(L):
    R = _R(L)
    s = _source(R, L.arg(0))
    if s is not None:
        s.start = _delay(L, L.arg(1)) if L.arg(1) else 0.0      # (-1: never)
        s.interval = L.arg(2) / 1e9 if L.arg(2) != FOREVER else 0.0
        s.generation += 1
        if s.active:
            _arm(R, L.arg(0), s)


@libc("dispatch_source_set_event_handler", "dispatch_source_set_cancel_handler")
def _source_set_handler(L):
    R = _R(L)
    s = _source(R, L.arg(0))
    if s is not None and L.arg(1):
        item = _block_item(R, L.arg(1))
        if L.stub_kind.endswith("cancel_handler"):
            s.cancel_handler = item
        else:
            s.handler = item


@libc("dispatch_source_set_event_handler_f", "dispatch_source_set_cancel_handler_f")
def _source_set_handler_f(L):
    R = _R(L)
    s = _source(R, L.arg(0))
    if s is not None and L.arg(1):
        item = Item(L.arg(1), 0)
        if L.stub_kind.endswith("cancel_handler_f"):
            s.cancel_handler = item
        else:
            s.handler = item


def _arm(R: Runtime, obj: int, s: Source) -> None:
    if s.kind != "timer" and not s.cancelled:
        from .watchers import _flush, arm

        arm(R, obj, s)
        _flush(R, obj, s)
    if s.kind != "timer" or s.handler is None or s.cancelled or s.start < 0:
        return
    gen = s.generation

    def fire():
        if s.cancelled or s.generation != gen or not s.active:
            return
        # the source keeps its handler (a block here is not released after it runs)
        ctx = s.handler.ctx if s.handler.is_block else _source_context(R, obj)
        enqueue(R, s.queue, Item(s.handler.fn, ctx))
        if s.interval > 0:
            later(R, s.interval, fire)
    later(R, s.start, fire)


def _source_context(R: Runtime, obj: int) -> int:
    return R.state.get(("dispatch_context", obj), 0)


@libc("dispatch_resume", "dispatch_activate")
def _resume(L):
    R = _R(L)
    s = _source(R, L.arg(0))
    if s is not None and not s.active:
        s.active = True
        _arm(R, L.arg(0), s)
    q = _queue(R, L.arg(0))
    if q is not None and q.suspended:
        q.suspended -= 1
        _pump(R, L.arg(0), q)


@libc("dispatch_suspend")
def _suspend(L):
    s = _source(_R(L), L.arg(0))
    if s is not None:
        s.active = False
        s.generation += 1
    q = _queue(_R(L), L.arg(0))
    if q is not None and not q.main:
        q.suspended += 1


@libc("dispatch_source_cancel")
def _source_cancel(L):
    R = _R(L)
    s = _source(R, L.arg(0))
    if s is not None and not s.cancelled:
        s.cancelled = True
        if s.cancel_handler:
            enqueue(R, s.queue, s.cancel_handler)


@libc("dispatch_source_testcancel")
def _source_testcancel(L):
    s = _source(_R(L), L.arg(0))
    L.ret(1 if s is not None and s.cancelled else 0)


# ======================================================================= data

def new_data(R: Runtime, data: bytes) -> int:
    obj = R.alloc(R.host("OS_dispatch_data"), 32)
    R.state[obj] = bytes(data)
    return obj


@data_provider("__dispatch_data_empty")
def _data_empty(R):
    return new_data(R, b"")


@libc("dispatch_data_create")
def _data_create(L):
    L.ret(new_data(_R(L), L.m.read(L.arg(0), L.arg(1)) if L.arg(1) else b""))


@libc("dispatch_data_get_size")
def _data_size(L):
    d = _R(L).state.get(L.arg(0))
    L.ret(len(d) if isinstance(d, bytes) else 0)


@libc("dispatch_data_create_map")
def _data_map(L):
    R = _R(L)
    d = R.state.get(L.arg(0))
    d = d if isinstance(d, bytes) else b""
    buf = L.malloc_(max(len(d), 1))
    L.m.write(buf, d)
    if L.arg(1):
        L.m.put_u64(L.arg(1), buf)
    if L.arg(2):
        L.m.put_u64(L.arg(2), len(d))
    L.ret(new_data(R, d))


@libc("dispatch_data_create_concat")
def _data_concat(L):
    R = _R(L)
    a, b = R.state.get(L.arg(0)), R.state.get(L.arg(1))
    L.ret(new_data(R, (a if isinstance(a, bytes) else b"") + (b if isinstance(b, bytes) else b"")))


@libc("dispatch_data_create_subrange")
def _data_subrange(L):
    R = _R(L)
    d = R.state.get(L.arg(0))
    d = d if isinstance(d, bytes) else b""
    L.ret(new_data(R, d[L.arg(1): L.arg(1) + L.arg(2)]))


@libc("dispatch_data_apply")
def _data_apply(L):
    R = _R(L)
    from .objc import call_block

    d = R.state.get(L.arg(0))
    d = d if isinstance(d, bytes) else b""
    buf = L.malloc_(max(len(d), 1))
    L.m.write(buf, d)
    L.ret(call_block(R, L.arg(1), L.arg(0), 0, buf, len(d)) & 1)


# NSData-style access, so Foundation and Metal code can read a dispatch_data_t
from .objc import method  # noqa: E402


@method("OS_dispatch_data", "length")
def _data_length(R, obj, sel):
    d = R.state.get(obj)
    R.ret(len(d) if isinstance(d, bytes) else 0)


@method("OS_dispatch_data", "bytes")
def _data_bytes(R, obj, sel):
    d = R.state.get(obj)
    d = d if isinstance(d, bytes) else b""
    cells = R.data_cells.setdefault("dispatch_data_bytes", {})
    if obj not in cells:
        cells[obj] = R.m.libc.malloc_(max(len(d), 1))
        R.m.write(cells[obj], d)
    R.ret(cells[obj])


__all__ = ["main_queue", "drain_main", "enqueue", "new_queue", "on_backend_ready"]


# ======================================================================= more of libdispatch: what the Swift
# Dispatch overlay links against (dispatch I/O, block objects, data regions, queue assertions)

def _call_later(R: Runtime, fn) -> None:
    """Run a Python callable from the run loop soon (where handlers of asynchronous calls run)."""
    from .appkit import app_state

    backend = app_state(R).backend
    if backend is not None:
        backend.after(0.0, fn)
    else:
        fn()


def _copy_block(R: Runtime, block: int) -> int:
    return R.send(block, "copy") or block if block else 0


@libc("dispatch_assert_queue", "dispatch_assert_queue$V2", "dispatch_assert_queue_not", "dispatch_assert_queue_not$V2",
      "dispatch_assert_queue_barrier")
def _assert_queue(L):
    pass                                  # maclayer's queues are not checked


# A dispatch block object (dispatch_block_create, Swift's DispatchWorkItem): a block of maclayer's own around
# the program's, so that however it is run it can be cancelled, waited for and followed by others.
BLOCK_RUN, BLOCK_RETURN, BLOCK_DISPOSE = ("_maclayer_dispatch_block_run", "_maclayer_dispatch_block_return",
                                          "_maclayer_dispatch_block_dispose")


@libc("dispatch_block_create", "dispatch_block_create_with_qos_class")
def _block_create(L):
    R = _R(L)
    m = L.m
    from .objc import BLOCK_HAS_COPY_DISPOSE, BLOCK_NEEDS_FREE, BLOCK_ONE
    inner = _copy_block(R, L.arg(1) if L.stub_kind == "dispatch_block_create" else L.arg(3))
    st = _state(R)
    if "block_descriptor" not in st:
        st["block_descriptor"] = d = m.alloc_data(32)
        m.write(d, struct.pack("<QQQQ", 0, 40, 0, m.stub_for(BLOCK_DISPOSE)))
    b = L.malloc_(40)
    m.write(b, struct.pack("<QiiQQQ", R.host("__NSMallocBlock").addr, BLOCK_HAS_COPY_DISPOSE | BLOCK_NEEDS_FREE | BLOCK_ONE, 0,
                           m.stub_for(BLOCK_RUN), st["block_descriptor"], inner))
    R.state[("dispatch-block", b)] = {"cancelled": False, "done": False, "notify": []}
    L.ret(b)


def _block_state(L, b: int) -> dict:
    st = _R(L).state.get(("dispatch-block", b))
    if st is None:
        from ..util import MacLayerError
        raise MacLayerError(f"{L.stub_kind}: the block was not made by dispatch_block_create")
    return st


@libc(BLOCK_RUN.lstrip("_"))
def _block_run(L):
    m = L.m
    b = L.arg(0)
    if _block_state(L, b)["cancelled"]:
        return _block_done(L, b)
    t = m.sched.current
    if not hasattr(t, "dispatch_blocks"):
        t.dispatch_blocks = []
    t.dispatch_blocks.append((m.take_return(), b))
    m.return_to(m.stub_for(BLOCK_RETURN))
    inner = m.u64(b + 32)
    m.set_x(0, inner)
    m.redirect_pc = m.u64(inner + 16)


@libc(BLOCK_RETURN.lstrip("_"))
def _block_return(L):
    lr, b = L.m.sched.current.dispatch_blocks.pop()
    L.m.return_to(lr)
    _block_done(L, b)


def _block_done(L, b: int) -> None:
    R = _R(L)
    st = _block_state(L, b)
    st["done"] = True
    waiting, st["notify"] = st["notify"], []
    for qobj, item in waiting:
        enqueue(R, qobj, item)
    R.m.sched.wake_all()


@libc(BLOCK_DISPOSE.lstrip("_"))
def _block_dispose(L):
    from .objc import block_release

    R = _R(L)
    R.state.pop(("dispatch-block", L.arg(0)), None)
    block_release(R, L.m.u64(L.arg(0) + 32))


@libc("dispatch_block_cancel")
def _block_cancel(L):
    _block_state(L, L.arg(0))["cancelled"] = True


@libc("dispatch_block_testcancel")
def _block_testcancel(L):
    L.ret(1 if _block_state(L, L.arg(0))["cancelled"] else 0)


@libc("dispatch_block_wait")
def _block_wait(L):
    if _block_state(L, L.arg(0))["done"]:
        return L.ret(0)
    timeout = L.arg(1)
    deadline = None if timeout == FOREVER else dispatch_deadline(L.m, timeout)
    if deadline is not None and time.time() >= deadline:
        return L.ret(49)                               # KERN_OPERATION_TIMED_OUT
    R = _R(L)
    if L.m.sched.current is L.m.sched.main and _queue(R, main_queue(R)).items:
        drain_main(R)                                  # (work the block may wait for)
        if _block_state(L, L.arg(0))["done"]:
            return L.ret(0)
    L.m.sched.block(deadline)


@libc("dispatch_block_notify")
def _block_notify(L):
    R = _R(L)
    st = _block_state(L, L.arg(0))
    item = _block_item(R, L.arg(2))
    if st["done"]:
        enqueue(R, L.arg(1), item)
    else:
        st["notify"].append((L.arg(1), item))


@libc("dispatch_block_perform")
def _block_perform(L):
    from .objc import call_block
    call_block(_R(L), L.arg(1))


@libc("dispatch_data_copy_region")
def _data_copy_region(L):
    # (data, location, size_t *offset_ptr) -> the region (here: the whole data, which is contiguous)
    if L.arg(2):
        L.m.put_u64(L.arg(2), 0)
    L.ret(L.arg(0))


def _destructor_cell(R: Runtime, name: str) -> int:
    cells = R.data_cells.setdefault("dispatch-destructors", {})
    if name not in cells:
        from .appkit_controls import noop_block
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, noop_block(R))
        cells[name] = cell
    return cells[name]


for _d in ("free", "munmap", "default", "vm_deallocate", "inline"):
    data_provider(f"__dispatch_data_destructor_{_d}")(lambda R, n=_d: _destructor_cell(R, n))


# dispatch I/O over the program's file descriptors (whole requests at once, reported as done)
class Channel:
    def __init__(self, fd: int, path: str = "", own: bool = False):
        self.fd, self.path, self.own = fd, path, own
        self.closed = False


def _fd_read(L, fd: int, length: int, offset: int = -1) -> tuple:
    f = L.fds.get(fd) if hasattr(L, "fds") else None
    if f is None or getattr(f, "fh", None) is None:
        return b"", 9                     # EBADF
    try:
        if offset >= 0:
            f.fh.seek(offset)
        data = f.fh.read(length if length and length < (1 << 62) else -1)
        return data or b"", 0
    except OSError as e:
        return b"", e.errno or 5


def _fd_write(L, fd: int, data: bytes, offset: int = -1) -> int:
    f = L.fds.get(fd) if hasattr(L, "fds") else None
    if fd in (1, 2) and f is None:
        import sys
        (sys.stdout if fd == 1 else sys.stderr).write(data.decode("utf-8", "replace"))
        return 0
    if f is None or getattr(f, "fh", None) is None:
        return 9
    try:
        if offset >= 0:
            f.fh.seek(offset)
        f.fh.write(data)
        f.fh.flush()
        return 0
    except OSError as e:
        return e.errno or 5


@libc("dispatch_read")
def _dispatch_read(L):
    # (fd, length, queue, ^(dispatch_data_t data, int error))
    R = _R(L)
    data, err = _fd_read(L, L.iarg(0), L.arg(1))
    handler = _copy_block(R, L.arg(3))
    from .objc import call_block
    _call_later(R, lambda: call_block(R, handler, new_data(R, data), err))


@libc("dispatch_write")
def _dispatch_write(L):
    # (fd, data, queue, ^(dispatch_data_t remaining, int error))
    R = _R(L)
    d = R.state.get(L.arg(1))
    err = _fd_write(L, L.iarg(0), d if isinstance(d, bytes) else b"")
    handler = _copy_block(R, L.arg(3))
    from .objc import call_block
    _call_later(R, lambda: call_block(R, handler, 0, err))


@libc("dispatch_io_create")
def _io_create(L):
    # (type, fd, queue, ^(int error) cleanup)
    R = _R(L)
    obj = R.alloc(R.host("OS_dispatch_io"), 32)
    R.state[obj] = Channel(L.iarg(1))
    R.state[("io-cleanup", obj)] = _copy_block(R, L.arg(3))
    L.ret(obj)


@libc("dispatch_io_create_with_path")
def _io_create_path(L):
    # (type, path, oflag, mode, queue, cleanup)
    R = _R(L)
    from .libsystem import _open
    path = L.s(1).decode("utf-8", "replace")
    saved = (L.m.x(0), L.m.x(1), L.m.x(2))
    L.m.set_x(0, L.arg(1))
    L.m.set_x(1, L.arg(2))
    _open(L)
    fd = L.m.x(0)
    L.m.set_x(0, saved[0])
    obj = R.alloc(R.host("OS_dispatch_io"), 32)
    R.state[obj] = Channel(fd if fd < (1 << 31) else -1, path, True)
    R.state[("io-cleanup", obj)] = _copy_block(R, L.arg(5))
    L.ret(obj)


@libc("dispatch_io_create_with_io")
def _io_create_io(L):
    R = _R(L)
    src = R.state.get(L.arg(1))
    obj = R.alloc(R.host("OS_dispatch_io"), 32)
    R.state[obj] = Channel(src.fd if isinstance(src, Channel) else -1)
    R.state[("io-cleanup", obj)] = _copy_block(R, L.arg(3))
    L.ret(obj)


@libc("dispatch_io_read")
def _io_read(L):
    # (channel, off_t offset, size_t length, queue, ^(bool done, dispatch_data_t data, int error))
    R = _R(L)
    ch = R.state.get(L.arg(0))
    offset = L.sarg(1)
    data, err = _fd_read(L, ch.fd, L.arg(2), offset) if isinstance(ch, Channel) else (b"", 9)
    handler = _copy_block(R, L.arg(4))
    from .objc import call_block
    _call_later(R, lambda: call_block(R, handler, 1, new_data(R, data), err))


@libc("dispatch_io_write")
def _io_write(L):
    # (channel, off_t offset, dispatch_data_t data, queue, ^(bool done, dispatch_data_t remaining, int error))
    R = _R(L)
    ch = R.state.get(L.arg(0))
    d = R.state.get(L.arg(2))
    err = _fd_write(L, ch.fd, d if isinstance(d, bytes) else b"", L.sarg(1)) if isinstance(ch, Channel) else 9
    handler = _copy_block(R, L.arg(4))
    from .objc import call_block
    _call_later(R, lambda: call_block(R, handler, 1, 0, err))


@libc("dispatch_io_close")
def _io_close(L):
    R = _R(L)
    ch = R.state.get(L.arg(0))
    if not isinstance(ch, Channel) or ch.closed:
        return
    ch.closed = True
    if ch.own and ch.fd >= 0 and hasattr(L, "fds") and ch.fd in L.fds:
        try:
            f = L.fds.pop(ch.fd)
            if getattr(f, "fh", None):
                f.fh.close()
        except OSError:
            pass
    cleanup = R.state.get(("io-cleanup", L.arg(0)))
    if cleanup:
        from .objc import call_block
        _call_later(R, lambda: call_block(R, cleanup, 0))


@libc("dispatch_io_set_interval", "dispatch_io_set_low_water", "dispatch_io_set_high_water", "dispatch_io_barrier")
def _io_settings(L):
    if L.stub_kind == "dispatch_io_barrier":
        from .objc import call_block
        call_block(_R(L), L.arg(1))


@libc("dispatch_io_get_descriptor")
def _io_descriptor(L):
    ch = _R(L).state.get(L.arg(0))
    L.ret((ch.fd if isinstance(ch, Channel) else -1) & 0xFFFFFFFF)


@libc("_swift_dispatch_source_create_abort")
def _source_create_abort(L):
    from ..util import MacLayerError
    raise MacLayerError("dispatch_source_create failed (the Swift Dispatch overlay aborts here)")


@libc("dispatch_queue_get_qos_class")
def _queue_qos(L):
    if L.arg(1):
        L.m.write(L.arg(1), b"\0\0\0\0")
    L.ret(0x15)                           # QOS_CLASS_DEFAULT


@libc("dispatch_async_swift_job")
def _async_swift_job(L):
    """(queue, job, priority): Swift's concurrency runtime lines up a job of its own."""
    R = _R(L)
    q = _queue(R, L.arg(0))
    main = q is None or q.main
    enqueue(R, L.arg(0), Item(L.m.stub_for("__maclayer_swift_main_job" if main else "__maclayer_swift_job"), L.arg(1)))


@libc("_maclayer_swift_job", "_maclayer_swift_main_job")
def _run_swift_job(L):
    """swift_job_run(job, executor): those of the main queue belong to Swift's main executor, others to none."""
    m, job, executor = L.m, L.arg(0), (0, 0)
    if L.stub_kind == "_maclayer_swift_main_job":
        executor = m.call(m.exported["_swift_task_getMainExecutor"]), m.second_result
    m.set_arguments(job, *executor)
    m.redirect_pc = m.exported["_swift_job_run"]           # it returns to whoever ran the item

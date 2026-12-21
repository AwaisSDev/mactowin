"""NSOperation and NSOperationQueue, on mactowin's dispatch queues.

A queue keeps its unfinished operations and starts those that may run: ready (every dependency has
finished), within the concurrency limit, highest priority first. An operation's code runs as ordinary
guest code on a dispatch worker (or the main thread, for the main queue), so it can block like any thread.

Asynchronous operations (subclasses overriding -start and -isFinished) finish when they say so through
key-value observing, as on macOS: didChangeValueForKey: ends up in `changed`.
"""

from __future__ import annotations

from typing import List, Optional

from .foundation import new_array, new_string, py_str
from .libsystem import libc
from .objc import Runtime, block_release, call_block, classmethod_, host_class, method

for _n in ("NSOperationQueue", "NSOperation"):
    host_class(_n, "NSObject")
host_class("NSBlockOperation", "NSOperation")

RUN, RETURN = "_mactowin_operation_run", "_mactowin_operation_return"


class Op:
    """An NSOperation's state."""

    def __init__(self):
        self.blocks: List[int] = []             # NSBlockOperation's
        self.deps: List[int] = []
        self.executing = self.finished = self.cancelled = False
        self.completion = 0
        self.queue = 0                          # the queue it was added to
        self.started = False                    # by that queue
        self.barrier = False
        self.priority = 0
        self.qos = -1
        self.name = ""


class OpQueue:
    """An NSOperationQueue's state."""

    def __init__(self, queue: int):
        self.queue = queue                      # the dispatch queue its operations run on
        self.ops: List[int] = []                # unfinished, in the order they were added
        self.running = 0
        self.max = -1
        self.suspended = False
        self.name = ""
        self.qos = -1


def _op(R: Runtime, obj: int) -> Op:
    st = R.state.get(("op", obj))
    if st is None:
        st = R.state[("op", obj)] = Op()
    return st


def _opq(R: Runtime, obj: int) -> OpQueue:
    st = R.state.get(obj)
    if not isinstance(st, OpQueue):
        from .dispatch import new_queue

        st = R.state[obj] = OpQueue(new_queue(R, "NSOperationQueue", True))
    return st


def _yes(R: Runtime, obj: int, sel: str) -> bool:
    return bool(R.send(obj, sel) & 0xFF)          # (a program's subclass may override these)


# ======================================================================= scheduling

def _schedule(R: Runtime, qobj: int) -> None:
    """Start what may run now."""
    from .dispatch import Item, _queue, enqueue

    q = _opq(R, qobj)
    dq = _queue(R, q.queue)
    limit = 1 if dq is not None and dq.main else q.max
    while not q.suspended and (limit < 0 or q.running < limit):
        best = 0
        for i, o in enumerate(q.ops):
            st = _op(R, o)
            if st.barrier and i > 0:
                break                              # it and what follows wait for those before it
            if not st.started and (not best or st.priority > _op(R, best).priority) and _yes(R, o, "isReady"):
                best = o
            if st.barrier:
                break
        if not best:
            return
        _op(R, best).started = True
        q.running += 1
        enqueue(R, q.queue, Item(R.m.stub_for(RUN), best))


def _overrides(R: Runtime, obj: int, sel: str) -> bool:
    found = R.lookup(R.class_of(obj), sel)
    return found is not None and found[0] == "guest"


@libc(RUN.lstrip("_"))
def _run(L):
    """A work item: run operation x0, coming back through RETURN."""
    from unicorn.arm64_const import UC_ARM64_REG_LR

    R = L.m.objc
    obj = L.arg(0)
    st = _op(R, obj)
    frame = {"lr": L.m.uc.reg_read(UC_ARM64_REG_LR), "op": obj, "blocks": [], "start": _overrides(R, obj, "start")}
    if not frame["start"]:
        if st.cancelled or _yes(R, obj, "isCancelled"):
            return _finish(R, obj)
        _set(R, obj, "isExecuting", "executing", True)
        frame["blocks"] = list(st.blocks) if not _overrides(R, obj, "main") else []
    t = L.m.sched.current
    if not hasattr(t, "operations"):
        t.operations = []
    t.operations.append(frame)
    L.m.uc.reg_write(UC_ARM64_REG_LR, L.m.stub_for(RETURN))
    if frame["start"]:
        L.m.set_x(1, R.sel("start"))
        L.m.redirect_pc = L.m.stub_for("_objc_msgSend")
    elif not _next_block(L, frame):
        L.m.set_x(1, R.sel("main"))
        L.m.redirect_pc = L.m.stub_for("_objc_msgSend")


def _next_block(L, frame: dict) -> bool:
    if not frame["blocks"]:
        return False
    block = frame["blocks"].pop(0)
    L.m.set_x(0, block)
    L.m.redirect_pc = L.m.u64(block + 16)
    return True


@libc(RETURN.lstrip("_"))
def _returned(L):
    from unicorn.arm64_const import UC_ARM64_REG_LR

    R = L.m.objc
    t = L.m.sched.current
    frame = t.operations[-1]
    if _next_block(L, frame):
        L.m.uc.reg_write(UC_ARM64_REG_LR, L.m.stub_for(RETURN))
        return
    t.operations.pop()
    L.m.uc.reg_write(UC_ARM64_REG_LR, frame["lr"])
    if frame["start"]:
        changed(R, frame["op"])                    # an asynchronous one may well go on
    else:
        _finish(R, frame["op"])


def _set(R: Runtime, obj: int, key: str, attr: str, value: bool) -> None:
    observed = (obj, key) in R.data_cells.get("kvo", {})
    if observed:
        R.send(obj, "willChangeValueForKey:", new_string(R, key))
    setattr(_op(R, obj), attr, value)
    if observed:
        R.send(obj, "didChangeValueForKey:", new_string(R, key))


def _finish(R: Runtime, obj: int) -> None:
    """The default -start is through with an operation."""
    st = _op(R, obj)
    if st.finished:
        return
    if st.executing:
        _set(R, obj, "isExecuting", "executing", False)
    _set(R, obj, "isFinished", "finished", True)
    _done(R, obj)


def changed(R: Runtime, obj: int) -> None:
    """An operation's isFinished or isReady may have changed (key-value observing, or -start returned)."""
    st = R.state.get(("op", obj))
    if st is None:
        return
    if _yes(R, obj, "isFinished"):
        _done(R, obj)
    elif st.queue and not st.started:
        _schedule(R, st.queue)


def _done(R: Runtime, obj: int) -> None:
    """It has finished: leave the queue, run the completion block, and start what waited for it."""
    from .dispatch import _block_item, _get_global, enqueue

    st = _op(R, obj)
    if st.completion:
        block, st.completion = st.completion, 0
        enqueue(R, _get_global(R), _block_item(R, block))
        block_release(R, block)
    qobj, st.queue = st.queue, 0
    if qobj:
        q = _opq(R, qobj)
        if obj in q.ops:
            q.ops.remove(obj)
            if st.started:
                q.running -= 1
    for block in st.blocks:
        block_release(R, block)
    st.blocks = []
    R.m.sched.wake_all()
    for other in list(R.data_cells.get("op_queues", {})):   # (dependencies may be in other queues)
        if _opq(R, other).ops:
            _schedule(R, other)


def _wait(R: Runtime, over) -> bool:
    """Wait (retrying the current call) until over(); True once it is."""
    from .dispatch import _queue, drain_main, main_queue

    if over():
        return True
    if R.m.sched.current is R.m.sched.main and _queue(R, main_queue(R)).items:
        drain_main(R)                              # work it may wait for
        if over():
            return True
    R.m.sched.block()
    return False


# ======================================================================= NSOperationQueue

@classmethod_("NSOperationQueue", "mainQueue")
def _opq_main(R, cls, sel):
    if "op_main" not in R.data_cells:
        from .dispatch import main_queue

        obj = R.data_cells["op_main"] = R.alloc(R.by_addr[cls])
        R.state[obj] = q = OpQueue(main_queue(R))
        q.name, q.max = "NSOperationQueue Main Queue", 1
    R.ret(R.data_cells["op_main"])


@classmethod_("NSOperationQueue", "currentQueue")
def _opq_current(R, cls, sel):
    t = R.m.sched.current
    frames = getattr(t, "operations", None)
    if frames:
        return R.ret(_op(R, frames[-1]["op"]).queue)
    R.ret(R.send(cls, "mainQueue") if t is R.m.sched.main else 0)


@method("NSOperationQueue", "init")
def _opq_init(R, obj, sel):
    _opq(R, obj)
    R.ret(obj)


@method("NSOperationQueue", "setMaxConcurrentOperationCount:")
def _opq_max(R, obj, sel):
    v = R.x(2)
    _opq(R, obj).max = v - (1 << 64) if v >> 63 else v
    _schedule(R, obj)


@method("NSOperationQueue", "maxConcurrentOperationCount")
def _opq_get_max(R, obj, sel):
    R.ret(_opq(R, obj).max & 0xFFFFFFFFFFFFFFFF)


@method("NSOperationQueue", "setName:")
@method("NSOperation", "setName:")
def _set_name(R, obj, sel):
    (_opq if R.is_kind(obj, "NSOperationQueue") else _op)(R, obj).name = py_str(R, R.x(2)) if R.x(2) else ""


@method("NSOperationQueue", "name")
@method("NSOperation", "name")
def _name(R, obj, sel):
    if R.is_kind(obj, "NSOperationQueue"):
        return R.ret(new_string(R, _opq(R, obj).name or f"NSOperationQueue {obj:#x}"))
    R.ret(new_string(R, _op(R, obj).name) if _op(R, obj).name else 0)


@method("NSOperationQueue", "setQualityOfService:")
@method("NSOperation", "setQualityOfService:")
def _set_qos(R, obj, sel):
    v = R.x(2)
    (_opq if R.is_kind(obj, "NSOperationQueue") else _op)(R, obj).qos = v - (1 << 64) if v >> 63 else v


@method("NSOperationQueue", "qualityOfService")
@method("NSOperation", "qualityOfService")
def _qos(R, obj, sel):
    R.ret((_opq if R.is_kind(obj, "NSOperationQueue") else _op)(R, obj).qos & 0xFFFFFFFFFFFFFFFF)


@method("NSOperationQueue", "setUnderlyingQueue:")
def _opq_set_underlying(R, obj, sel):
    from .dispatch import new_queue

    _opq(R, obj).queue = R.x(2) or new_queue(R, "NSOperationQueue", True)


@method("NSOperationQueue", "underlyingQueue")
def _opq_underlying(R, obj, sel):
    R.ret(_opq(R, obj).queue)


def _add(R: Runtime, qobj: int, op: int) -> None:
    from .objc import ObjCError

    st = _op(R, op)
    if st.queue or st.finished or st.executing:
        raise ObjCError("NSInvalidArgumentException: *** -[NSOperationQueue addOperation:]: operation is "
                        + ("finished" if st.finished else "executing" if st.executing else "already enqueued on a queue")
                        + " and cannot be enqueued")
    st.queue = qobj
    _opq(R, qobj).ops.append(op)
    R.data_cells.setdefault("op_queues", {})[qobj] = True


@method("NSOperationQueue", "addOperation:")
def _opq_add(R, obj, sel):
    _add(R, obj, R.x(2))
    _schedule(R, obj)


@method("NSOperationQueue", "addOperationWithBlock:", "addBarrierBlock:")
def _opq_add_block(R, obj, sel):
    op = R.send(R.host("NSBlockOperation").addr, "blockOperationWithBlock:", R.x(2))
    _op(R, op).barrier = sel == "addBarrierBlock:"
    _add(R, obj, op)
    _schedule(R, obj)


@method("NSOperationQueue", "addOperations:waitUntilFinished:")
def _opq_add_many(R, obj, sel):
    ops = list(R.state.get(R.x(2), []))
    t = R.m.sched.current
    waiting = t.wait if isinstance(t.wait, dict) and t.wait.get("kind") == "operations" else None
    if waiting is None:
        for op in ops:
            _add(R, obj, op)
        _schedule(R, obj)
        if not R.x(3) & 0xFF:
            return
        t.wait = {"kind": "operations"}
    if _wait(R, lambda: all(_yes(R, op, "isFinished") for op in ops)):
        t.wait = None


@method("NSOperationQueue", "operationCount")
def _opq_count(R, obj, sel):
    R.ret(len(_opq(R, obj).ops))


@method("NSOperationQueue", "operations")
def _opq_operations(R, obj, sel):
    R.ret(new_array(R, list(_opq(R, obj).ops)))


@method("NSOperationQueue", "cancelAllOperations")
def _opq_cancel(R, obj, sel):
    for op in list(_opq(R, obj).ops):
        R.send(op, "cancel")


@method("NSOperationQueue", "setSuspended:")
def _opq_suspend(R, obj, sel):
    _opq(R, obj).suspended = bool(R.x(2) & 0xFF)
    _schedule(R, obj)


@method("NSOperationQueue", "isSuspended")
def _opq_is_suspended(R, obj, sel):
    R.ret(1 if _opq(R, obj).suspended else 0)


@method("NSOperationQueue", "waitUntilAllOperationsAreFinished")
def _opq_wait(R, obj, sel):
    _wait(R, lambda: not _opq(R, obj).ops)


# ======================================================================= NSOperation

@classmethod_("NSBlockOperation", "blockOperationWithBlock:")
def _blockop_new(R, cls, sel):
    block = R.x(2)
    obj = R.send(R.send(cls, "alloc"), "init")
    _op(R, obj).blocks.append(R.send(block, "copy"))
    R.ret(obj)


@method("NSBlockOperation", "addExecutionBlock:")
def _blockop_add(R, obj, sel):
    _op(R, obj).blocks.append(R.send(R.x(2), "copy"))


@method("NSBlockOperation", "executionBlocks")
def _blockop_blocks(R, obj, sel):
    R.ret(new_array(R, list(_op(R, obj).blocks)))


@method("NSOperation", "init")
def _op_init(R, obj, sel):
    _op(R, obj)
    R.ret(obj)


@method("NSOperation", "start")
def _op_start(R, obj, sel):
    """-start called by the program (a queue runs operations through RUN instead)."""
    from .objc import ObjCError

    st = _op(R, obj)
    if st.finished or st.executing:
        return
    if not _yes(R, obj, "isReady"):
        raise ObjCError("NSInvalidArgumentException: *** -[NSOperation start]: receiver is not yet ready to execute")
    if not _yes(R, obj, "isCancelled"):
        _set(R, obj, "isExecuting", "executing", True)
        R.send(obj, "main")
    _finish(R, obj)


@method("NSOperation", "main")
def _op_main(R, obj, sel):
    for block in list(_op(R, obj).blocks):
        call_block(R, block)


@method("NSOperation", "cancel")
def _op_cancel(R, obj, sel):
    st = _op(R, obj)
    if st.cancelled or st.finished:
        return
    _set(R, obj, "isCancelled", "cancelled", True)
    if st.queue and not st.started:
        _schedule(R, st.queue)                     # a cancelled operation no longer waits: it just ends


_FLAGS = {"isCancelled": "cancelled", "isFinished": "finished", "isExecuting": "executing"}


@method("NSOperation", *_FLAGS)
def _op_flags(R, obj, sel):
    R.ret(1 if getattr(_op(R, obj), _FLAGS[sel]) else 0)


@method("NSOperation", "isReady")
def _op_ready(R, obj, sel):
    st = _op(R, obj)
    R.ret(1 if st.cancelled or all(_yes(R, d, "isFinished") for d in st.deps) else 0)


@method("NSOperation", "isConcurrent", "isAsynchronous")
def _op_async(R, obj, sel):
    R.ret(0)


@method("NSOperation", "setCompletionBlock:")
def _op_set_completion(R, obj, sel):
    st = _op(R, obj)
    old, st.completion = st.completion, R.send(R.x(2), "copy") if R.x(2) else 0
    if old:
        block_release(R, old)


@method("NSOperation", "completionBlock")
def _op_completion(R, obj, sel):
    R.ret(_op(R, obj).completion)


@method("NSOperation", "addDependency:")
def _op_add_dependency(R, obj, sel):
    if R.x(2) not in _op(R, obj).deps:
        _op(R, obj).deps.append(R.x(2))


@method("NSOperation", "removeDependency:")
def _op_remove_dependency(R, obj, sel):
    st = _op(R, obj)
    if R.x(2) in st.deps:
        st.deps.remove(R.x(2))
        changed(R, obj)


@method("NSOperation", "dependencies")
def _op_dependencies(R, obj, sel):
    R.ret(new_array(R, list(_op(R, obj).deps)))


@method("NSOperation", "setQueuePriority:")
def _op_set_priority(R, obj, sel):
    v = R.x(2)
    _op(R, obj).priority = v - (1 << 64) if v >> 63 else v


@method("NSOperation", "queuePriority")
def _op_priority(R, obj, sel):
    R.ret(_op(R, obj).priority & 0xFFFFFFFFFFFFFFFF)


@method("NSOperation", "setThreadPriority:")
def _op_thread_priority(R, obj, sel):
    pass                                           # every thread here has the same


@method("NSOperation", "waitUntilFinished")
def _op_wait(R, obj, sel):
    _wait(R, lambda: _yes(R, obj, "isFinished"))


__all__ = ["OpQueue", "changed"]

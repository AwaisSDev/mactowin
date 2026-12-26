"""Guest threads: pthreads, locks, condition variables, dispatch semaphores and futexes.

Unicorn runs one CPU, so guest threads are green threads. Each has its own stack and CPU
context (Unicorn's context_save/restore). The scheduler switches when a thread blocks and,
while more than one thread is alive, preempts the running thread after a time slice
(a fixed number of instructions, so runs are deterministic).

A blocking call never waits inside Python: it records what it waits for and switches away,
and the blocked thread later resumes *at the same stub*, so the call simply runs again and
re-checks its condition ("retry" semantics). Waking is cheap and coarse: any release event
makes every blocked thread retry.
"""

from __future__ import annotations

import struct
import sys
import time
from typing import Dict, List, Optional

from ..util import MacLayerError
from .libsystem import libc

EBUSY, ESRCH, EDEADLK, ETIMEDOUT, EINVAL = 16, 3, 11, 60, 22
KERN_OPERATION_TIMED_OUT = 49
FOREVER = 0xFFFFFFFFFFFFFFFF
THREAD_TLS_STRIDE = 0x1000


class GuestThread:
    def __init__(self, tid: int, handle: int, errno_addr: int, tls: int):
        self.tid = tid
        self.handle = handle            # the pthread_t value
        self.errno_addr = errno_addr
        self.tls = tls                  # TPIDRRO_EL0 for this thread
        self.ctx = None                 # saved Unicorn context
        self.pc = 0                     # where to resume
        self.start: Optional[tuple] = None   # (fn, arg) until first run
        self.done = False
        self.blocked = False
        self.deadline: Optional[float] = None
        self.wait: Optional[dict] = None     # state of an in-progress blocking call
        self.retval = 0
        self.tlv: Dict[int, int] = {}
        self.stack_top = 0
        self.stack_size = 0
        self.detached = False                # nobody will join it
        self.joined = False
        self.spare = (0, 0)                  # the stack of the thread whose place it took
        self.at_exit: List[tuple] = []       # (function, argument) for its end


class Scheduler:

    def __init__(self, m):
        from .runtime import STACK_SIZE, STACK_TOP, TLS_BASE

        self.m = m
        self.tls_base = TLS_BASE
        self.threads: List[GuestThread] = []
        self.next_tid = 0x103
        self.main = self._new_thread()
        self.main.stack_top, self.main.stack_size = STACK_TOP, STACK_SIZE
        self.current = self.main
        self.mutexes: Dict[int, list] = {}        # @synchronized's: key -> [owner tid or None, depth]
        self.depths: Dict[int, int] = {}          # locks taken more than once by the same thread: how often besides
        self.rwlocks: Dict[int, dict] = {}
        self.conds: Dict[int, List[GuestThread]] = {}
        self.sems: Dict[int, list] = {}
        self.attrs: Dict[int, dict] = {}
        self.keys: Dict[int, int] = {}
        self.next_key = 0x100
        self.base_ctx = None
        self.exit_stub = m._make_stub("<thread exit>", self._thread_exit)
        self.parked: set = set()                  # threads waiting inside a host callback (see run_others)
        self.nothing_runnable = False
        self.in_run_others = 0
        self.tick_pending = False
        self.wake_up: Optional[tuple] = None      # (when, its timer): for the first of the threads that sleep
        self.slice_deadline: Optional[float] = None
        self.slice_over: Optional[int] = None

    # ------------------------------------------------------------------ threads
    def _new_thread(self) -> GuestThread:
        idx = len(self.threads)
        for i, old in enumerate(self.threads):                    # the place of one that is over and forgotten
            if old.done and (old.detached or old.joined) and old is not self.current and old not in self.parked:
                t = GuestThread(self.next_tid, old.handle, old.errno_addr, old.tls)
                self.next_tid += 1
                self.threads[i] = t
                self.m.write(old.handle, bytes(0x100))
                self.m.write(old.tls, bytes(THREAD_TLS_STRIDE))
                self._introduce(t)
                t.spare = old.stack_top - old.stack_size, old.stack_size
                objc = getattr(self.m, "objc", None)
                if objc is not None:
                    objc.data_cells.get("threads", {}).pop(old.handle, None)       # (its NSThread)
                return t
        if idx >= 256:
            raise MacLayerError("the program has more than 256 threads at the same time")
        handle = self.m.alloc_data(0x100)
        t = GuestThread(self.next_tid, handle, self.m.alloc_data(8), self.tls_base + idx * THREAD_TLS_STRIDE)
        self.next_tid += 1
        self.threads.append(t)
        self._introduce(t)
        return t

    def _introduce(self, t: GuestThread) -> None:
        """Where the thread's own code finds who it is (tools/macrun-memory/memory.c)."""
        self.m.put_u64(t.tls, t.handle)
        self.m.put_u64(t.tls + 24, t.tid)

    def by_handle(self, handle: int) -> Optional[GuestThread]:
        for t in self.threads:
            if t.handle == handle:
                return t
        return None

    @property
    def alive(self) -> int:
        return sum(1 for t in self.threads if not t.done)

    def sliced(self) -> bool:
        """Do threads take turns in the run that starts now? (Not inside a callback: see run_others.)"""
        return self.m.call_depth == 0 and not self.in_run_others and self.m.libc.forked is None and self.alive > 1

    def create(self, fn: int, arg: int, stack_size: int) -> GuestThread:
        t = self._new_thread()
        stack_size = max(stack_size, 0x10_0000)
        base, size = t.spare
        if size != stack_size:
            if size:
                self.m.unmap(base, size)
            base = self.m.map_anon(stack_size)
        t.stack_top, t.stack_size = base + stack_size, stack_size
        t.start = (fn, arg)
        self.schedule_tick()
        return t

    # ------------------------------------------------------------------ switching
    def _save(self, t: GuestThread, pc: int) -> None:
        t.ctx = self.m.uc.context_save()
        t.pc = pc

    def _load(self, t: GuestThread) -> int:
        uc = self.m.uc
        self.current = t
        if t.start is not None:
            fn, arg = t.start
            t.start = None
            uc.context_restore(self.base_ctx)
            self.m.begin_thread(arg, t.stack_top, self.exit_stub, t.tls)
            return fn
        uc.context_restore(t.ctx)
        return t.pc

    def _deadlock(self) -> MacLayerError:
        """Every thread waits for another one: say where each of them is."""
        uc = self.m.uc
        now = uc.context_save()
        for t in self.threads:
            if t.done:
                continue
            if t.ctx is not None and t is not self.current:
                uc.context_restore(t.ctx)
            else:
                uc.context_restore(now)
            what = t.wait.get("kind", "") if isinstance(t.wait, dict) else ""
            sys.stderr.write(f"[macrun] thread {t.tid}{' (main)' if t is self.main else ''} waits{' in ' + what if what else ''}: "
                             f"{' < '.join(self.m.backtrace(12))}\n")
        uc.context_restore(now)
        return MacLayerError("deadlock: every thread of the program is waiting")

    def _pick(self, after: GuestThread) -> GuestThread:
        now = time.time()
        if self.m.libc.forked is not None:                # a forked child has this one thread: it waits by itself
            if after.blocked:
                time.sleep(0.005 if after.deadline is None else min(0.005, max(0.0, after.deadline - now)))
                after.blocked = False
            return after
        n = len(self.threads)
        start = self.threads.index(after)
        for t in self.threads:
            if t.blocked and t.deadline is not None and t.deadline <= now:
                t.blocked = False
        for i in range(1, n + 1):
            t = self.threads[(start + i) % n]
            if not t.done and not t.blocked and t not in self.parked:
                return t
        if self.parked:
            # inside run_others: the parked thread is waiting in a callback; let run_others decide
            self.nothing_runnable = True
            return after
        if self.alive == 0:
            from .runtime import GuestExit

            raise GuestExit(0)
        timed = [t for t in self.threads if not t.done and t.blocked and t.deadline is not None]
        if not timed:
            raise self._deadlock()
        t = min(timed, key=lambda c: c.deadline)
        time.sleep(max(0.0, t.deadline - time.time()))
        t.blocked = False
        return t

    def _switch(self, from_t: GuestThread, resume_pc: Optional[int], retry: bool = False, returned: bool = False) -> None:
        """Called inside a stub hook: park from_t and continue with another thread."""
        if resume_pc is not None:
            self._save(from_t, resume_pc)
        self.nothing_runnable = False
        nxt = self._pick(from_t)
        if self.nothing_runnable:
            self.m.resume_pc = None                # back to run_others: nothing else can run now
            self.m.uc.emu_stop()
            return
        if nxt is from_t:
            if not retry:                     # a yield with nothing else to run: just continue
                if returned:
                    self.m.return_to(resume_pc)
                return
            self.m.resume_pc = resume_pc  # its timeout passed: run the call again
        else:
            self.m.resume_pc = self._load(nxt)
        self.m.uc.emu_stop()

    def block(self, deadline: Optional[float] = None) -> None:
        """Park the current thread; it retries its current call when woken."""
        if self.m.call_depth:
            return self._block_in_callback(deadline)
        t = self.current
        t.blocked = True
        t.deadline = deadline
        self._switch(t, self.m.current_stub, retry=True)

    def wait_off_main(self, deadline: Optional[float]) -> bool:
        """A run loop run on a thread other than the main one: maclayer's run loop sources (windows,
        timers, the main queue) all belong to the main thread, so the thread just sleeps until the
        date. Returns False on the main thread (the caller runs the real loop); True once the wait is
        over (the call then returns); otherwise parks the thread, which retries the call when woken."""
        t = self.current
        if t is self.main:
            return False
        w = t.wait if isinstance(t.wait, dict) and t.wait.get("kind") == "runloop" else None
        if w is None:
            t.wait = w = {"kind": "runloop", "deadline": deadline}
        if w["deadline"] is not None and time.time() >= w["deadline"]:
            t.wait = None
            return True
        # "forever" sleeps in one-second naps, so it never looks like a deadlock to run_others
        self.block(w["deadline"] if w["deadline"] is not None else time.time() + 1.0)
        return True

    def yield_(self) -> None:
        if self.m.call_depth or self.alive < 2:
            return
        self._switch(self.current, self.m.take_return(), returned=True)

    def whole(self, pc: int) -> bool:
        """Is this in machine code of maclayer's own that has to run to its end before another thread does (a change to a
        collection, the making of an object)? None of it takes long, and none waits for anything."""
        return any(lo <= pc < hi for lo, hi in self.m.undivided)

    def preempt(self, pc: int) -> int:
        """Time slice expired at pc (outside any stub): returns where to continue."""
        t = self.current
        if self.m.libc.forked is not None:
            return pc
        self._save(t, pc)
        nxt = self._pick(t)
        if nxt is t:
            return pc
        return self._load(nxt)

    def wake_all(self) -> None:
        for t in self.threads:
            if t.blocked:
                t.blocked = False
        self.schedule_tick()

    # ------------------------------------------------------------------ threads inside callbacks
    # A GUI program spends its life in callbacks from the host's run loop (Python calling guest code), where
    # a thread's Python stack cannot be set aside. So the other threads run from there: the run loop gives them
    # time slices (schedule_tick), and a thread that must wait inside a callback stays parked in its Python
    # frame while the others run, then retries its call (the same retry-on-wake as everywhere else).

    def _others(self, me: GuestThread) -> List[GuestThread]:
        return [t for t in self.threads if t is not me and not t.done and t not in self.parked]

    def run_others(self, until=None, max_slices: Optional[int] = None, at_least: float = 0.0) -> None:
        """Give the other threads their turns: until something is so, or so many turns and seconds."""
        m = self.m
        me = self.current
        if not self._others(me):
            if until is None or until():
                return
        if self.base_ctx is None:
            self.base_ctx = m.uc.context_save()
        saved_ctx = m.uc.context_save()
        saved = (m.call_depth, m.resume_pc, m.slice_armed, m.redirect_pc, m.current_stub)
        # how the round we may be part of stands: this one must not be taken for its end
        round_ = (self.nothing_runnable, self.slice_over, self.slice_deadline)
        self.parked.add(me)
        self.in_run_others += 1
        m.nested_calls += 1                 # the stub hook we are in must restart its emulation afterwards
        m.call_depth = 0
        slices, enough = 0, time.time() + at_least
        try:
            while True:
                if until is not None and until():
                    break
                if max_slices is not None and slices >= max_slices and (not at_least or time.time() >= enough):
                    break
                now = time.time()
                for t in self.threads:
                    if t.blocked and t.deadline is not None and t.deadline <= now:
                        t.blocked = False
                runnable = [t for t in self._others(me) if not t.blocked]
                if not runnable:
                    if until is None:
                        break
                    waits = [t.deadline for t in self._others(me) + [me] if t.blocked and t.deadline is not None]
                    if not waits:
                        if until():                      # (its own time came since this was asked, a moment ago)
                            break
                        raise self._deadlock()
                    time.sleep(max(0.0, min(waits) - time.time()))
                    continue
                nxt = runnable[0]
                # round robin: next time start after this one
                self.threads.remove(nxt)
                self.threads.append(nxt)
                self._run_slice(self._load(nxt))
                slices += 1
        finally:
            self.in_run_others -= 1
            self.parked.discard(me)
            self.current = me
            m.uc.context_restore(saved_ctx)
            m.call_depth, m.resume_pc, m.slice_armed, m.redirect_pc, m.current_stub = saved
            self.nothing_runnable, self.slice_over, self.slice_deadline = round_

    def _run_slice(self, pc: int) -> None:
        """Run the current thread (and any it switches to) for one time slice."""
        from .runtime import NOWHERE, GuestExit

        m, turns, outer_left = self.m, self.m.turns, self.m.turns.left
        m.slice_armed = True
        turns.left = turns.BLOCKS
        self.slice_deadline = time.time() + self.NESTED_SLICE
        try:
            while True:
                if turns.left <= 0:
                    turns.left = turns.BLOCKS
                m.resume_pc = None
                self.nothing_runnable = False
                self.slice_over = None
                m.uc.emu_start(pc, NOWHERE)
                if m.exit_code is not None:
                    raise GuestExit(m.exit_code)
                if self.nothing_runnable:
                    return                           # the thread that ran blocked; it saved itself
                if self.slice_over is not None:
                    self._save(self.current, self.slice_over)
                    return
                if m.resume_pc is not None:
                    pc = m.resume_pc                 # it switched threads, or a stub ran guest code: go on
                    continue
                if m.stores.crowded:
                    m.stores.grow()
                    pc = m.pc
                    continue
                if m.libc.forked is not None and m.pc != m.return_trap:
                    pc = m.pc                                    # (a child that was just forked has no other threads)
                    continue
                if self.whole(m.pc) and m.pc != m.return_trap:
                    pc, turns.left = m.pc, turns.FEW             # (not here: a little further)
                    continue
                self._save(self.current, m.pc)
                return
        finally:
            turns.left = outer_left
            self.slice_deadline = None

    NESTED_SLICE = 0.02          # seconds a thread runs inside run_others before the next one gets a turn

    def slice_check(self, lr: int) -> bool:
        """At a stub call inside run_others: has this thread had its turn? Then park it at lr."""
        if self.slice_deadline is None or time.time() < self.slice_deadline or self.m.libc.forked is not None:
            return False
        self.slice_over = lr
        return True

    def _block_in_callback(self, deadline: Optional[float]) -> None:
        t = self.current
        t.blocked = True
        t.deadline = deadline
        stub = self.m.current_stub
        self.run_others(until=lambda: not t.blocked or (t.deadline is not None and time.time() >= t.deadline))
        t.blocked = False
        # retry the call: the stub runs again with the registers it had
        self.m.resume_pc = stub
        self.m.uc.emu_stop()

    def schedule_tick(self) -> None:
        """Let the GUI run loop give the other threads time soon (when there is a run loop)."""
        if self.tick_pending or self.alive < 2:
            return
        from .appkit import app_state

        backend = app_state(self.m.objc).backend if getattr(self.m, "objc", None) is not None else None
        if backend is None:
            return
        from .dispatch import aside

        self.tick_pending = True
        due = time.time() + self.SOON

        def tick(due=due):
            self.tick_pending = False
            if self.in_run_others or self.m.current_stub is None:
                # not a moment the others can run (a nested run, or outside any call): try again
                # later rather than leave them waiting for a tick nobody schedules
                if self.alive >= 2:
                    self.schedule_tick()
                return
            # When the main thread was busy for long, it is their turn for as long (on a Mac they had run meanwhile): else a program
            # that draws all the time, each frame taking its time, would leave next to nothing for its other threads.
            late = min(self.LONGEST_TURN, time.time() - due)
            self.run_others(max_slices=max(1, len(self._others(self.current))), at_least=late if late > self.NESTED_SLICE else 0.0)
            others = self._others(self.current)
            if any(not t.blocked for t in others):
                self.schedule_tick()
            else:
                timed = [t.deadline for t in others if t.blocked and t.deadline is not None]
                if timed:
                    # a wake-up for the sleepers; it does not count as the pending tick, so work that
                    # arrives meanwhile (a new thread, a queued item) still gets one right away
                    first = min(timed)
                    if self.wake_up is not None:
                        if self.wake_up[0] <= first + 0.0005:
                            return                         # (one will come in time)
                        backend.cancel(self.wake_up[1])

                    def wake():
                        self.wake_up = None
                        tick(first)
                    self.wake_up = first, backend.after(max(0.0, first - time.time()), aside(wake))
        backend.after(self.SOON, aside(tick))

    SOON = 0.01                  # seconds until the other threads get their turn from the run loop
    LONGEST_TURN = 0.5           # all of them together, after the main thread was busy so long

    def _thread_exit(self) -> None:
        self.finish(self.m.returned)

    def finish(self, value: int) -> None:
        t = self.current
        self._last_words(t)
        t.done = True
        t.retval = value
        self.wake_all()
        if t is self.main and self.alive == 0:
            from .runtime import GuestExit

            raise GuestExit(0)
        self._switch(t, None)

    def _last_words(self, t: GuestThread) -> None:
        """What a thread asked to be called at its end: C++'s destructors, then those of its pthread keys' values."""
        while t.at_exit:
            fn, arg = t.at_exit.pop()
            self.m.call(fn, arg)
        for _round in range(4):                                   # (they may set values again)
            found = [(fn, 8 * key, v) for key, fn in list(self.keys.items()) if fn and (v := self.m.u64(t.tls + 8 * key))]
            for fn, at, v in found:
                self.m.put_u64(t.tls + at, 0)
                self.m.call(fn, v)
            if not found:
                break
        for block in t.tlv.values():
            self.m.libc.free_(block)
        t.tlv = {}

    # ------------------------------------------------------------------ TLV (macOS thread-local variables)
    def tlv_address(self, key: int, offset: int) -> int:
        t = self.current
        block = t.tlv.get(key)
        if block is None:
            start, size = self.m.tlv_templates[key]
            block = self.m.libc.malloc_(max(size, 16))
            self.m.write(block, self.m.read(start, size) if size else b"")
            t.tlv[key] = block
        return block + offset


# ======================================================================= helpers

def _S(L) -> Scheduler:
    return L.m.sched


def _deadline_from_timespec(L, addr: int, relative: bool) -> float:
    sec, nsec = struct.unpack("<qq", L.m.read(addr, 16))
    return (time.time() if relative else 0.0) + sec + nsec / 1e9


def _retrying(t: GuestThread, kind: str) -> Optional[dict]:
    return t.wait if t.wait is not None and t.wait.get("kind") == kind else None


# ======================================================================= pthreads

@libc("pthread_create")
def _pthread_create(L):
    S = _S(L)
    if S.base_ctx is None:
        S.base_ctx = L.m.uc.context_save()
    size = S.attrs.get(L.arg(1), {}).get("stack", 0x80_0000) if L.arg(1) else 0x80_0000
    t = S.create(L.arg(2), L.arg(3), size)
    t.detached = bool(L.arg(1) and S.attrs.get(L.arg(1), {}).get("detached"))
    L.m.put_u64(L.arg(0), t.handle)
    L.ret(0)
    if L.m.call_depth == 0:
        # Restart the CPU loop so that time slicing starts now that there are two threads.
        L.m.resume_pc = L.m.take_return()
        L.m.uc.emu_stop()


@libc("pthread_join")
def _pthread_join(L):
    S = _S(L)
    t = S.by_handle(L.arg(0))
    if t is None:
        return L.ret(ESRCH)
    if t is S.current:
        return L.ret(EDEADLK)
    if not t.done:
        return S.block()
    if L.arg(1):
        L.m.put_u64(L.arg(1), t.retval)
    t.joined = True
    L.ret(0)


@libc("pthread_detach")
def _pthread_detach(L):
    t = _S(L).by_handle(L.arg(0))
    if t is not None:
        t.detached = True
    L.ret(0 if t is not None else ESRCH)


@libc("pthread_exit")
def _pthread_exit(L):
    _S(L).finish(L.arg(0))


@libc("pthread_kill", "pthread_sigmask", "pthread_setname_np", "pthread_attr_destroy",
      "pthread_attr_setguardsize", "pthread_attr_setscope", "pthread_attr_setschedparam",
      "pthread_attr_setinheritsched", "pthread_mutexattr_destroy", "pthread_mutexattr_setpshared",
      "pthread_condattr_init", "pthread_condattr_destroy", "pthread_condattr_setclock",
      "pthread_rwlockattr_init", "pthread_rwlockattr_destroy", "pthread_setschedparam",
      "pthread_set_qos_class_self_np", "pthread_attr_set_qos_class_np", "pthread_introspection_hook_install",
      "pthread_cond_init", "pthread_cond_destroy", "pthread_rwlock_init", "pthread_rwlock_destroy",
      "pthread_setcancelstate", "pthread_setcanceltype", "pthread_testcancel", "pthread_atfork")
def _pthread_ok(L):
    L.ret(0)


@libc("pthread_self", "pthread_main_thread_np")
def _pthread_self(L):
    S = _S(L)
    L.ret((S.main if L.stub_kind == "pthread_main_thread_np" else S.current).handle)


@libc("pthread_main_np")
def _pthread_main_np(L):
    S = _S(L)
    L.ret(1 if S.current is S.main else 0)


@libc("pthread_equal")
def _pthread_equal(L):
    L.ret(1 if L.arg(0) == L.arg(1) else 0)


@libc("pthread_threadid_np")
def _pthread_threadid_np(L):
    S = _S(L)
    t = S.by_handle(L.arg(0)) if L.arg(0) else S.current
    if t is None:
        return L.ret(ESRCH)
    if L.arg(1):
        L.m.put_u64(L.arg(1), t.tid)
    L.ret(0)


@libc("pthread_mach_thread_np")
def _pthread_mach_thread_np(L):
    t = _S(L).by_handle(L.arg(0))
    L.ret(t.tid if t else 0)


@libc("pthread_get_stackaddr_np")
def _pthread_get_stackaddr_np(L):
    t = _S(L).by_handle(L.arg(0)) or _S(L).current
    L.ret(t.stack_top)


@libc("pthread_get_stacksize_np")
def _pthread_get_stacksize_np(L):
    t = _S(L).by_handle(L.arg(0)) or _S(L).current
    L.ret(t.stack_size)


@libc("pthread_getname_np")
def _pthread_getname_np(L):
    if L.arg(2):
        L.m.write(L.arg(1), b"\0")
    L.ret(0)


@libc("pthread_attr_init")
def _pthread_attr_init(L):
    _S(L).attrs[L.arg(0)] = {"stack": 0x80_0000}
    L.ret(0)


@libc("pthread_attr_setstacksize")
def _pthread_attr_setstacksize(L):
    _S(L).attrs.setdefault(L.arg(0), {})["stack"] = L.arg(1)
    L.ret(0)


@libc("pthread_attr_getstacksize")
def _pthread_attr_getstacksize(L):
    L.m.put_u64(L.arg(1), _S(L).attrs.get(L.arg(0), {}).get("stack", 0x80_0000))
    L.ret(0)


@libc("pthread_attr_setdetachstate")
def _pthread_attr_setdetachstate(L):
    _S(L).attrs.setdefault(L.arg(0), {})["detached"] = L.iarg(1) == 2
    L.ret(0)


@libc("pthread_attr_getguardsize")
def _pthread_attr_getguardsize(L):
    L.m.put_u64(L.arg(1), 0x4000)
    L.ret(0)


# Thread-specific data lives where Darwin keeps it: slot <key> of an array at the thread's
# TPIDRRO_EL0 (Go's runtime reads its slot from there directly).
MAX_KEYS = THREAD_TLS_STRIDE // 8


@libc("pthread_key_create")
def _pthread_key_create(L):
    S = _S(L)
    key = S.next_key
    if key >= MAX_KEYS:
        return L.ret(35)  # EAGAIN
    S.next_key += 1
    S.keys[key] = L.arg(1)
    for t in S.threads:
        L.m.put_u64(t.tls + 8 * key, 0)
    L.m.put_u64(L.arg(0), key)
    L.ret(0)


@libc("pthread_key_delete")
def _pthread_key_delete(L):
    _S(L).keys.pop(L.arg(0), None)
    L.ret(0)


@libc("pthread_getspecific")
def _pthread_getspecific(L):
    key = L.arg(0)
    L.ret(L.m.u64(_S(L).current.tls + 8 * key) if key < MAX_KEYS else 0)


@libc("pthread_setspecific")
def _pthread_setspecific(L):
    key = L.arg(0)
    if key >= MAX_KEYS:
        return L.ret(EINVAL)
    L.m.put_u64(_S(L).current.tls + 8 * key, L.arg(1))
    L.ret(0)


@libc("sched_yield", "pthread_yield_np", "thread_switch", "swtch_pri")
def _sched_yield(L):
    L.ret(0)
    _S(L).yield_()


# ======================================================================= mutexes and locks

def _lock(L, addr: int, trylock: bool) -> Optional[bool]:
    """True: acquired. False: busy (trylock). None: the thread was parked."""
    S = _S(L)
    rec = S.mutexes.get(addr)
    tid = S.current.tid
    if rec is None or rec[0] is None:
        S.mutexes[addr] = [tid, 1]
        return True
    if rec[0] == tid:
        rec[1] += 1   # lenient: behaves as a recursive mutex instead of deadlocking
        return True
    if trylock:
        return False
    S.block()
    return None


def _unlock(L, addr: int) -> None:
    S = _S(L)
    rec = S.mutexes.get(addr)
    if rec and rec[0] == S.current.tid:
        rec[1] -= 1
        if rec[1] <= 0:
            rec[0], rec[1] = None, 0
            S.wake_all()


# --- locks that are a number in the program's memory: whose it is, and a bit for "Python has to look when it is let go". Taken and
# let go by compiled code (tools/macrun-memory/memory.c), which comes here when somebody else has it, or its owner once more.

LOOK = 1 << 31


def _lock_word(L, addr: int, trylock: bool) -> Optional[bool]:
    """True: acquired. False: busy (trylock). None: the thread was parked."""
    S = _S(L)
    word, tid = L.m.u32(addr), S.current.tid
    owner = word & ~LOOK
    if owner == 0:
        L.m.write(addr, struct.pack("<I", tid))
        return True
    if owner == tid:                                      # lenient: a recursive mutex instead of a deadlock
        S.depths[addr] = S.depths.get(addr, 0) + 1
        L.m.write(addr, struct.pack("<I", tid | LOOK))
        return True
    if trylock:
        return False
    L.m.write(addr, struct.pack("<I", word | LOOK))
    S.block()
    return None


def _unlock_word(L, addr: int, whole: bool = False) -> int:
    """Let go once (or of all). How often it was taken besides the first time."""
    S = _S(L)
    if L.m.u32(addr) & ~LOOK != S.current.tid:
        return 0
    more = S.depths.get(addr, 0)
    if more and not whole:
        S.depths[addr] = more - 1
        return more
    S.depths.pop(addr, None)
    L.m.write(addr, bytes(4))
    S.wake_all()
    return more


@libc("pthread_mutex_lock", "maclayer_mutex_lock")
def _pthread_mutex_lock(L):
    if _lock_word(L, L.arg(0) + 8, False):
        L.ret(0)


@libc("pthread_mutex_trylock")
def _pthread_mutex_trylock(L):
    L.ret(0 if _lock_word(L, L.arg(0) + 8, True) else EBUSY)


@libc("pthread_mutex_unlock", "maclayer_mutex_unlock")
def _pthread_mutex_unlock(L):
    _unlock_word(L, L.arg(0) + 8)
    L.ret(0)


@libc("pthread_mutex_init", "pthread_mutex_destroy")
def _pthread_mutex_init(L):
    _S(L).depths.pop(L.arg(0) + 8, None)
    L.m.write(L.arg(0) + 8, bytes(4))
    L.ret(0)


@libc("pthread_mutexattr_init", "pthread_mutexattr_settype", "pthread_mutexattr_setprotocol",
      "pthread_mutexattr_setpolicy_np")
def _pthread_mutexattr(L):
    L.ret(0)


@libc("os_unfair_lock_lock", "os_unfair_lock_lock_with_options", "os_unfair_recursive_lock_lock_with_options", "maclayer_lock")
def _os_unfair_lock_lock(L):
    _lock_word(L, L.arg(0), False)


@libc("os_unfair_lock_trylock", "os_unfair_recursive_lock_trylock", "maclayer_trylock")
def _os_unfair_lock_trylock(L):
    L.ret(1 if _lock_word(L, L.arg(0), True) else 0)


@libc("os_unfair_lock_unlock", "os_unfair_recursive_lock_unlock", "maclayer_unlock")
def _os_unfair_lock_unlock(L):
    _unlock_word(L, L.arg(0))


@libc("os_unfair_lock_assert_owner", "os_unfair_lock_assert_not_owner")
def _os_unfair_lock_assert(L):
    pass


def _rw(L, addr: int, write: bool, try_: bool) -> None:
    S = _S(L)
    tid = S.current.tid
    st = S.rwlocks.setdefault(addr, {"writer": None, "wdepth": 0, "readers": {}})
    others_reading = any(t != tid and n for t, n in st["readers"].items())
    if write:
        ok = st["writer"] in (None, tid) and not others_reading
    else:
        ok = st["writer"] in (None, tid)
    if not ok:
        if try_:
            return L.ret(EBUSY)
        return S.block()
    if write:
        st["writer"] = tid
        st["wdepth"] += 1
    else:
        st["readers"][tid] = st["readers"].get(tid, 0) + 1
    L.ret(0)


@libc("pthread_rwlock_rdlock")
def _rwlock_rdlock(L):
    _rw(L, L.arg(0), False, False)


@libc("pthread_rwlock_tryrdlock")
def _rwlock_tryrdlock(L):
    _rw(L, L.arg(0), False, True)


@libc("pthread_rwlock_wrlock")
def _rwlock_wrlock(L):
    _rw(L, L.arg(0), True, False)


@libc("pthread_rwlock_trywrlock")
def _rwlock_trywrlock(L):
    _rw(L, L.arg(0), True, True)


@libc("pthread_rwlock_unlock")
def _rwlock_unlock(L):
    S = _S(L)
    tid = S.current.tid
    st = S.rwlocks.get(L.arg(0))
    if st:
        if st["writer"] == tid:
            st["wdepth"] -= 1
            if st["wdepth"] <= 0:
                st["writer"], st["wdepth"] = None, 0
        elif st["readers"].get(tid):
            st["readers"][tid] -= 1
        S.wake_all()
    L.ret(0)


# ======================================================================= condition variables

def _cond_wait(L, cond: int, mutex: int, deadline: Optional[float]) -> None:
    S = _S(L)
    t = S.current
    w = _retrying(t, "cond")
    if w is None:
        depth = _unlock_word(L, mutex + 8, True)
        t.wait = w = {"kind": "cond", "cond": cond, "mutex": mutex, "depth": depth, "signaled": False,
                      "timedout": False, "deadline": deadline}
        S.conds.setdefault(cond, []).append(t)
        S.wake_all()  # the mutex was released
        return S.block(deadline)
    if not w["signaled"]:
        if w["deadline"] is not None and time.time() >= w["deadline"]:
            w["signaled"] = w["timedout"] = True
        else:
            return S.block(w["deadline"])
    queue = S.conds.get(cond, [])
    if t in queue:
        queue.remove(t)
    if L.m.u32(mutex + 8) & ~LOOK not in (0, t.tid):
        L.m.write(mutex + 8, struct.pack("<I", L.m.u32(mutex + 8) | LOOK))
        return S.block()
    if w["depth"]:
        S.depths[mutex + 8] = w["depth"]
    L.m.write(mutex + 8, struct.pack("<I", t.tid | (LOOK if w["depth"] else 0)))
    t.wait = None
    L.ret(ETIMEDOUT if w["timedout"] else 0)


@libc("pthread_cond_wait")
def _pthread_cond_wait(L):
    _cond_wait(L, L.arg(0), L.arg(1), None)


@libc("pthread_cond_timedwait")
def _pthread_cond_timedwait(L):
    t = _S(L).current
    w = _retrying(t, "cond")
    deadline = w["deadline"] if w else _deadline_from_timespec(L, L.arg(2), False)
    _cond_wait(L, L.arg(0), L.arg(1), deadline)


@libc("pthread_cond_timedwait_relative_np")
def _pthread_cond_timedwait_relative(L):
    t = _S(L).current
    w = _retrying(t, "cond")
    deadline = w["deadline"] if w else _deadline_from_timespec(L, L.arg(2), True)
    _cond_wait(L, L.arg(0), L.arg(1), deadline)


@libc("pthread_cond_signal", "pthread_cond_broadcast", "pthread_cond_signal_thread_np")
def _pthread_cond_signal(L):
    S = _S(L)
    for t in list(S.conds.get(L.arg(0), [])):
        if t.wait and not t.wait["signaled"]:
            t.wait["signaled"] = True
            if L.stub_kind != "pthread_cond_broadcast":
                break
    S.wake_all()
    L.ret(0)


# ======================================================================= sleeping

def _sleep_alone(L, deadline: float) -> bool:
    from .signals import interrupts

    while time.time() < deadline:
        if interrupts(L):                                 # a signal ends the sleep
            L.set_errno(4)                                # EINTR
            L.ret(-1)
            return False
        left = max(0.0, deadline - time.time())
        time.sleep(left if L.m.__dict__.get("signals") is None else min(left, 0.02))
    return True


def _sleep_until(L, deadline: float) -> bool:
    """Returns True once the deadline passed; parks the thread otherwise (multi-threaded only)."""
    S = _S(L)
    t = S.current
    w = _retrying(t, "sleep")
    if w is None:
        if S.alive < 2:
            return _sleep_alone(L, deadline)
        t.wait = w = {"kind": "sleep", "deadline": deadline}
    if time.time() >= w["deadline"]:
        t.wait = None
        return True
    if L.m.__dict__.get("signals") is not None:           # a signal ends the sleep: look out for one
        from .signals import interrupts

        if interrupts(L):
            t.wait = None
            L.set_errno(4)                                # EINTR
            L.ret(-1)
            return False
        S.block(min(w["deadline"], time.time() + 0.02))
        return False
    S.block(w["deadline"])
    return False


@libc("usleep")
def _usleep(L):
    if _sleep_until(L, time.time() + L.arg(0) / 1e6):
        L.ret(0)


@libc("sleep")
def _sleep(L):
    if _sleep_until(L, time.time() + L.arg(0)):
        L.ret(0)


@libc("nanosleep")
def _nanosleep(L):
    if _sleep_until(L, _deadline_from_timespec(L, L.arg(0), True)):
        L.ret(0)


# ======================================================================= libdispatch (subset)

WALL_NOW = FOREVER - 1                       # DISPATCH_WALLTIME_NOW
MONOTONIC = 1 << 63                          # how a dispatch_time_t says which clock it is on: the time since the start
WALL = 1 << 62                               # as it is, or with this bit; the time of day: a negative number, both bits set


def _dispatch_clock(m, when: int):
    """A dispatch_time_t as (its clock's bits, its nanoseconds on that clock). (Times since the start are in ticks of the host's clock.)"""
    if when in (0, MONOTONIC):
        return when, time.monotonic_ns()
    if when == WALL_NOW:
        return MONOTONIC | WALL, time.time_ns()
    if when & MONOTONIC and when & WALL:
        return MONOTONIC | WALL, (1 << 64) - when
    return when & MONOTONIC, m.nanoseconds(when & ~MONOTONIC)


def dispatch_deadline(m, when: int) -> float:
    """The time (as time.time() gives it) of a dispatch_time_t other than DISPATCH_TIME_FOREVER."""
    clock, ns = _dispatch_clock(m, when)
    if clock & WALL:
        return ns / 1e9
    return time.time() + (ns - time.monotonic_ns()) / 1e9


@libc("dispatch_time", "dispatch_walltime")
def _dispatch_time(L):
    when, delta = L.arg(0), L.sarg(1)
    if L.stub_kind == "dispatch_walltime":             # (a timespec, or NULL for now)
        if when:
            seconds, ns = struct.unpack("<qq", L.m.read(when, 16))
            when = (1 << 64) - (seconds * 1_000_000_000 + ns)
        else:
            when = WALL_NOW
    elif when == FOREVER:
        return L.ret(FOREVER)
    clock, ns = _dispatch_clock(L.m, when)
    ns = max(1, ns + delta)
    if ns >= WALL:
        return L.ret(FOREVER)
    L.ret((1 << 64) - ns if clock & WALL else clock | L.m.ticks(ns))


@libc("dispatch_semaphore_create")
def _dispatch_semaphore_create(L):
    R = L.m.objc
    h = R.alloc(R.host("OS_dispatch_semaphore"), 56)       # (an object: programs retain it)
    _S(L).sems[h] = [L.sarg(0)]
    L.ret(h)


@libc("dispatch_semaphore_signal")
def _dispatch_semaphore_signal(L):
    S = _S(L)
    sem = S.sems.setdefault(L.arg(0), [0])
    sem[0] += 1
    S.wake_all()
    L.ret(0)


@libc("dispatch_semaphore_wait")
def _dispatch_semaphore_wait(L):
    S = _S(L)
    sem = S.sems.setdefault(L.arg(0), [0])
    t = S.current
    if sem[0] > 0:
        sem[0] -= 1
        t.wait = None
        return L.ret(0)
    timeout = L.arg(1)
    if timeout == 0:
        return L.ret(KERN_OPERATION_TIMED_OUT)
    deadline = None if timeout == FOREVER else dispatch_deadline(L.m, timeout)
    if deadline is not None and time.time() >= deadline:
        t.wait = None
        return L.ret(KERN_OPERATION_TIMED_OUT)
    t.wait = {"kind": "sem"}
    S.block(deadline)


@libc("dispatch_release", "dispatch_retain")
def _dispatch_retain(L):
    pass


@libc("dispatch_once_f", "maclayer_dispatch_once_f")
def _dispatch_once_f(L):
    pred = L.arg(0)
    if L.m.u64(pred) != FOREVER:
        L.m.put_u64(pred, FOREVER)
        L.m.call(L.arg(2), L.arg(1))


@libc("dispatch_once", "maclayer_dispatch_once")
def _dispatch_once(L):
    pred, block = L.arg(0), L.arg(1)
    if L.m.u64(pred) != FOREVER:
        L.m.put_u64(pred, FOREVER)
        L.m.call(L.m.u64(block + 16), block)


# ======================================================================= futexes (__ulock_*)

ULF_NO_ERRNO = 0x01000000
ULF_WAKE_ALL = 0x00000100


def _ulock_value(L, op: int, addr: int) -> int:
    if (op & 0xFF) in (5, 6):  # UL_COMPARE_AND_WAIT64 variants
        return L.m.u64(addr)
    return struct.unpack("<I", L.m.read(addr, 4))[0]


def _ulock_wait(L, timeout_s: Optional[float]) -> None:
    S = _S(L)
    t = S.current
    op, addr, value = L.iarg(0) & 0xFFFFFFFF, L.arg(1), L.arg(2)
    w = _retrying(t, "ulock")
    if w is None:
        if _ulock_value(L, op, addr) != (value & (0xFFFFFFFFFFFFFFFF if (op & 0xFF) in (5, 6) else 0xFFFFFFFF)):
            return L.ret(0)
        t.wait = w = {"kind": "ulock", "addr": addr, "woken": False,
                      "deadline": time.time() + timeout_s if timeout_s else None}
        return S.block(w["deadline"])
    if w["woken"] or _ulock_value(L, op, addr) != value & 0xFFFFFFFF:
        t.wait = None
        return L.ret(0)
    if w["deadline"] is not None and time.time() >= w["deadline"]:
        t.wait = None
        if op & ULF_NO_ERRNO:
            return L.ret(-ETIMEDOUT)
        L.set_errno(ETIMEDOUT)
        return L.ret(-1)
    S.block(w["deadline"])


@libc("__ulock_wait")
def _ulock_wait_us(L):
    _ulock_wait(L, L.arg(3) / 1e6 if L.arg(3) else None)


@libc("__ulock_wait2")
def _ulock_wait_ns(L):
    _ulock_wait(L, L.arg(3) / 1e9 if L.arg(3) else None)


@libc("__ulock_wake")
def _ulock_wake(L):
    S = _S(L)
    op, addr = L.iarg(0) & 0xFFFFFFFF, L.arg(1)
    for t in S.threads:
        if t.wait and t.wait.get("kind") == "ulock" and t.wait["addr"] == addr and not t.wait["woken"]:
            t.wait["woken"] = True
            if not op & ULF_WAKE_ALL:
                break
    S.wake_all()
    L.ret(0)


# ======================================================================= thread-local variables

@libc("_tlv_bootstrap", "tlv_get_addr")
def _tlv_bootstrap(L):
    desc = L.arg(0)
    key, offset = L.m.u64(desc + 8), L.m.u64(desc + 16)
    L.ret(_S(L).tlv_address(key, offset))


@libc("_tlv_atexit")
def _tlv_atexit(L):
    _S(L).current.at_exit.append((L.arg(0), L.arg(1)))


@libc("qos_class_self", "qos_class_main")
def _qos_self(L):
    """QOS_CLASS_USER_INTERACTIVE on the main thread, QOS_CLASS_DEFAULT on others."""
    main = L.stub_kind == "qos_class_main" or L.m.sched.current is L.m.sched.main
    L.ret(0x21 if main else 0x15)


@libc("voucher_copy", "voucher_adopt", "voucher_release", "voucher_retain")
def _voucher(L):
    L.ret(0)

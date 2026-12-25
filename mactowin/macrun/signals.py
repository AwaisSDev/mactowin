"""Signals: handlers, masks, timers, and signals between a program and the programs it started.

A signal that arrives while the program computes waits for its next call of a system function; there its handler
runs, as if the program had been interrupted at that point."""

from __future__ import annotations

import os
import signal as host_signal
import struct
import threading
import time
from typing import Dict, List, Tuple

from .libsystem import libc

EINTR, ESRCH, EPERM, EINVAL = 4, 3, 1, 22
HUP, INT, ABRT, KILL, ALRM, TERM, CHLD, WINCH = 1, 2, 6, 9, 14, 15, 20, 28
IGNORED_BY_DEFAULT = {16, 17, 18, 19, 20, 21, 22, 23, 28, 29}      # urgent data, stops, child, continue, i/o, window, info
SIGINFO, RESETHAND, NODEFER, ONSTACK = 0x40, 0x4, 0x10, 0x1
# what the host can tell us of, by Darwin's number
FROM_HOST = {n: getattr(host_signal, name) for n, name in (
    (HUP, "SIGHUP"), (INT, "SIGINT"), (3, "SIGQUIT"), (TERM, "SIGTERM"), (18, "SIGTSTP"), (19, "SIGCONT"), (21, "SIGTTIN"), (22, "SIGTTOU"),
    (WINCH, "SIGWINCH"), (30, "SIGUSR1"), (31, "SIGUSR2")) if hasattr(host_signal, name)}
STOPS = (17, 18, 21, 22)                                             # SIGSTOP, and those from the terminal


class Signals:
    def __init__(self, m):
        self.m = m
        self.handlers: Dict[int, Tuple[int, int, int]] = {}          # signal -> (handler, mask, flags)
        self.mask = 0
        self.pending: List[int] = []                                 # arrived, not yet handled
        self.stacks: Dict[int, Tuple[int, int, int]] = {}            # a thread's own stack for handlers
        self.timer = None
        self.timer_ends = 0.0

    def blocked(self, sig: int) -> bool:
        return bool(self.mask >> (sig - 1) & 1)

    def arrived(self, sig: int) -> None:
        """From any thread of the host."""
        if sig not in self.pending:
            self.pending.append(sig)
        self.m.interrupted = True

    def deliverable(self) -> bool:
        return any(not self.blocked(s) for s in self.pending)

    def acts(self) -> bool:
        """Would a waiting signal be noticed by the program (and end a call that waits)?"""
        return any(not self.blocked(s) and (h := self.handlers.get(s, (0, 0, 0))[0]) != 1 and
                   (h or s not in IGNORED_BY_DEFAULT) for s in self.pending)

    def deliver_all(self) -> None:
        self.m.interrupted = False
        if "signal-sources" in self.m.libc.data:
            from .watchers import signal_came

            for sig in list(self.pending):                # (these come whether the signal is blocked or ignored)
                signal_came(self.m.libc, sig)
        for sig in [s for s in self.pending if not self.blocked(s)]:
            if sig in self.pending:
                self.pending.remove(sig)
                self.handle(sig)
        if self.pending:
            self.m.interrupted = self.deliverable()

    def handle(self, sig: int) -> None:
        from .runtime import GuestExit

        handler, mask, flags = self.handlers.get(sig, (0, 0, 0))
        L = self.m.libc
        if handler == 0 and sig in STOPS and os.name != "nt" and L.forked is None:
            L.flush_all()
            os.kill(os.getpid(), host_signal.SIGSTOP)
            return
        if handler == 1 or handler == 0 and sig in IGNORED_BY_DEFAULT:
            return
        if handler == 0 or sig == KILL:
            L.flush_all()
            if sig == ABRT:
                L.err.write(b"Abort trap: 6\n")
            real = to_host_signal(sig) if os.name != "nt" and os.environ.get("MACTOWIN_CHILD") and L.forked is None else None
            if real is not None and sig not in (4, 5, 8, 10, 11):    # (another Mac program waits: it wants to know what ended this one)
                host_signal.signal(real, host_signal.SIG_DFL)
                os.kill(os.getpid(), real)
            raise GuestExit(128 + sig)
        if flags & RESETHAND:
            self.handlers[sig] = (0, 0, 0)
        before, self.mask = self.mask, self.mask | mask | (0 if flags & NODEFER else 1 << (sig - 1))
        saved = self.m.uc.context_save()
        info, context, state = 0, 0, b""
        if flags & SIGINFO:
            info = L.malloc_(104 + 64 + self.m.CONTEXT_SIZE)
            context = info + 104
            state = self.interrupted_state()
            self.m.write(info, struct.pack("<iiiiIi", sig, 0, 0, os.getpid(), 501, 0) + bytes(80))
            base, size, off = self.stacks.get(id(self.m.sched.current), (0, 0, 4))
            self.m.write(context, struct.pack("<iIQQi4xQQQQ", 0, before, base, size, off, 0, self.m.CONTEXT_SIZE, context + 64, 0) + state)
        base, size, off = self.stacks.get(id(self.m.sched.current), (0, 0, 4))
        if flags & ONSTACK and not off & 4 and not base <= self.m.stack < base + size:
            self.m.stack = base + size & ~15
        self.m.call(handler, sig, info, context)
        after = bytes(self.m.read(context + 64, self.m.CONTEXT_SIZE)) if info else b""
        if info:
            L.free_(info)
        self.m.uc.context_restore(saved)
        if after != state and not self.m.call_depth:
            self.go_on_with(after)                        # the handler changed where and how the program goes on
        self.mask = before

    def interrupted_state(self) -> bytes:
        """The registers where the program was interrupted, as its handler sees them."""
        m = self.m
        return m.context_state(m.resume_pc if m.resume_pc is not None else m.return_address())

    def go_on_with(self, state: bytes) -> None:
        self.m.resume_pc = self.m.set_context_state(state)
        self.m.uc.emu_stop()

    # ---------------------------------------------------------------- from the host
    def listen(self, sig: int, handler: int = 2) -> None:
        """The program handles this one now: pass on what the user does (control-C, a new window size). Or it ignores it, as do the
        programs it starts; or it is as before."""
        if sig in FROM_HOST and threading.current_thread() is threading.main_thread():
            from .watchers import watches_signal

            if handler < 2 and watches_signal(self.m.libc, sig):
                handler = 2
            before = host_signal.default_int_handler if sig == INT else host_signal.SIG_DFL
            try:
                host_signal.signal(FROM_HOST[sig], host_signal.SIG_IGN if handler == 1 else before if handler == 0 else
                                   lambda _n, _f: self.arrived(sig))
            except (ValueError, OSError):
                pass

    def watch(self, proc) -> None:
        """Tell the program when a program it started has ended."""
        def wait():
            proc.wait()
            self.arrived(CHLD)
        from .watchers import watches_signal

        if self.handlers.get(CHLD, (0,))[0] > 1 or watches_signal(self.m.libc, CHLD):
            threading.Thread(target=wait, daemon=True).start()

    def set_timer(self, seconds: float, again: float = 0.0) -> float:
        """SIGALRM after a while; how long the one before still had."""
        left = max(0.0, self.timer_ends - time.time()) if self.timer is not None else 0.0
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        if seconds > 0:
            def ring():
                self.timer = None
                self.arrived(ALRM)
                if again > 0:
                    self.set_timer(again, again)
            self.timer, self.timer_ends = threading.Timer(seconds, ring), time.time() + seconds
            self.timer.daemon = True
            self.timer.start()
        return left


def signals(L) -> Signals:
    s = L.m.__dict__.get("signals")
    if s is None:
        s = L.m.signals = Signals(L.m)
    return s


def interrupts(L) -> bool:
    """For a call that waits: has a signal come that ends it?"""
    s = L.m.__dict__.get("signals")
    return s is not None and L.m.interrupted and s.acts()


def _fail(L, e: int) -> None:
    L.set_errno(e)
    L.ret(-1)


# ======================================================================= handlers

@libc("signal", "bsd_signal")
def _signal(L):
    s, sig, handler = signals(L), L.iarg(0), L.arg(1)
    if not 0 < sig < 32 or sig in (KILL, 17):
        L.set_errno(EINVAL)
        return L.ret(-1)
    old = s.handlers.get(sig, (0, 0, 0))[0]
    s.handlers[sig] = (handler, 0, 2)
    s.listen(sig, handler)
    L.ret(old)


@libc("sigaction")
def _sigaction(L):
    s, sig, new, old = signals(L), L.iarg(0), L.arg(1), L.arg(2)
    if not 0 < sig < 32 or new and sig in (KILL, 17):
        return _fail(L, EINVAL)
    handler = s.handlers.get(sig, (0, 0, 0))
    if new:
        s.handlers[sig] = struct.unpack("<QII", L.m.read(new, 16))
        s.listen(sig, s.handlers[sig][0])
    if old:
        L.m.write(old, struct.pack("<QII", *handler))
    L.ret(0)


@libc("raise")
def _raise(L):
    s, sig = signals(L), L.iarg(0)
    L.ret(0)
    if sig:
        s.arrived(sig)
        s.deliver_all()


@libc("pthread_kill")
def _raise_in(L):
    """To one thread. A handler has to run on that very thread; one that is not running now is left alone
    (those who do that, like Go's scheduler, only mean to hurry it)."""
    s, sig, me = signals(L), L.iarg(1), L.m.call(L.m.stub_for("_pthread_self"))
    to = L.arg(0)
    L.ret(0)
    if sig and (to == me or s.handlers.get(sig, (0,))[0] == 0):
        s.arrived(sig)
        s.deliver_all()


# ======================================================================= sets and masks

@libc("sigemptyset", "sigfillset", "sigaddset", "sigdelset", "sigismember")
def _sets(L):
    at, bit = L.arg(0), 1 << ((L.iarg(1) - 1) & 31)
    now = struct.unpack("<I", L.m.read(at, 4))[0]
    if L.stub_kind == "sigismember":
        return L.ret(int(bool(now & bit)))
    L.m.write(at, struct.pack("<I", {"sigemptyset": 0, "sigfillset": 0xFFFFFFFF, "sigaddset": now | bit}.get(
        L.stub_kind, now & ~bit & 0xFFFFFFFF)))
    L.ret(0)


@libc("sigprocmask", "pthread_sigmask")
def _mask(L):
    # (how: 1 block, 2 unblock, 3 set; *set, *old)
    s, how, new, old = signals(L), L.iarg(0), L.arg(1), L.arg(2)
    before = s.mask
    if new:
        bits = struct.unpack("<I", L.m.read(new, 4))[0]
        s.mask = {1: before | bits, 2: before & ~bits}.get(how, bits) & ~(1 << (KILL - 1) | 1 << 16)
    if old:
        L.m.write(old, struct.pack("<I", before))
    L.m.interrupted = s.deliverable()
    L.ret(0)


@libc("sigpending")
def _pending(L):
    L.m.write(L.arg(0), struct.pack("<I", sum(1 << (n - 1) for n in signals(L).pending)))
    L.ret(0)


@libc("sigaltstack")
def _other_stack(L):
    # ({address, size, flags: 4 none} *new, *old), for each thread
    stacks, t = signals(L).stacks, L.m.sched.current
    new, old = L.arg(0), L.arg(1)
    before = stacks.get(id(t), (0, 0, 4))
    if new:
        stacks[id(t)] = struct.unpack("<QQi", L.m.read(new, 20))
    if old:
        L.m.write(old, struct.pack("<QQi", *before))
    L.ret(0)


@libc("siginterrupt")
def _accepted(L):
    L.ret(0)


# ======================================================================= waiting for one

@libc("sigsuspend", "pause")
def _suspend(L):
    s, before = signals(L), None
    if L.stub_kind == "sigsuspend":
        before, s.mask = s.mask, struct.unpack("<I", L.m.read(L.arg(0), 4))[0]
    try:
        while not s.acts():
            if L.m.sched.alive > 1:
                L.m.sched.block(time.time() + 0.01)
                return
            time.sleep(0.005)
        s.deliver_all()
    finally:
        if before is not None:
            s.mask = before
    _fail(L, EINTR)


@libc("sigwait")
def _sigwait(L):
    s, wanted = signals(L), struct.unpack("<I", L.m.read(L.arg(0), 4))[0]
    while True:
        got = next((n for n in s.pending if wanted >> (n - 1) & 1), 0)
        if got:
            break
        if L.m.sched.alive > 1:
            return L.m.sched.block(time.time() + 0.01)
        time.sleep(0.005)
    s.pending.remove(got)
    L.m.write(L.arg(1), struct.pack("<i", got))
    L.ret(0)


# ======================================================================= timers

@libc("alarm")
def _alarm(L):
    left = signals(L).set_timer(float(L.arg(0) & 0xFFFFFFFF))
    L.ret(int(left + 0.999))


@libc("setitimer", "getitimer")
def _itimer(L):
    # (which: 0 real time, *new {again, first}, *old)
    s, reads = signals(L), L.stub_kind == "getitimer"
    left = max(0.0, s.timer_ends - time.time()) if s.timer is not None else 0.0
    old = L.arg(1 if reads else 2)
    if L.iarg(0) == 0 and not reads and L.arg(1):
        a, b, c, d = struct.unpack("<qi4xqi4x", L.m.read(L.arg(1), 32))
        s.set_timer(c + d / 1e6, a + b / 1e6)
    if old:
        L.m.write(old, struct.pack("<qi4xqi4x", 0, 0, int(left), int(left % 1 * 1e6)))
    L.ret(0)


# ======================================================================= to other programs

def _exists(pid: int) -> int:
    """0, or the error of signalling a process that is not one of ours."""
    if os.name == "nt":
        import ctypes

        k = ctypes.windll.kernel32                                                   # type: ignore[attr-defined]
        k.OpenProcess.restype = ctypes.c_void_p
        handle = k.OpenProcess(0x101000, False, pid)                                 # (SYNCHRONIZE as well)
        if not handle:
            return ESRCH if k.GetLastError() != 5 else EPERM
        over = k.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0                # one that has ended is there as long as somebody
        k.CloseHandle(ctypes.c_void_p(handle))                                       # has it open
        return ESRCH if over else 0
    try:
        os.kill(pid, 0)
        return 0
    except ProcessLookupError:
        return ESRCH
    except OSError:
        return EPERM


_NAMES = {HUP: "SIGHUP", INT: "SIGINT", 3: "SIGQUIT", 4: "SIGILL", 5: "SIGTRAP", ABRT: "SIGABRT", 8: "SIGFPE", KILL: "SIGKILL", 10: "SIGBUS",
          11: "SIGSEGV", 12: "SIGSYS", 13: "SIGPIPE", ALRM: "SIGALRM", TERM: "SIGTERM", 16: "SIGURG", 17: "SIGSTOP", 18: "SIGTSTP", 19: "SIGCONT",
          20: "SIGCHLD", 21: "SIGTTIN", 22: "SIGTTOU", 24: "SIGXCPU", 25: "SIGXFSZ", 26: "SIGVTALRM", 27: "SIGPROF", WINCH: "SIGWINCH",
          30: "SIGUSR1", 31: "SIGUSR2"}


def to_host_signal(sig: int):
    """The host's number for one of macOS's signals, or None."""
    return getattr(host_signal, _NAMES.get(sig, ""), None)


def from_host_signal(number: int) -> int:
    return next((ours for ours, name in _NAMES.items() if getattr(host_signal, name, None) == number), number)


def signal_child(proc, sig: int) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        if sig in (HUP, INT, 3, ABRT, KILL, TERM):
            proc.terminate()
        return
    number = to_host_signal(sig)
    if number is not None:
        proc.send_signal(number)


@libc("kill", "killpg")
def _kill(L):
    from .process import _children

    pid, sig = L.iarg(0), L.iarg(1)
    kids, me = _children(L), (os.getpid(), L.data.get("pid"))
    if not 0 <= sig < 32:
        return _fail(L, EINVAL)
    child = kids.get(abs(pid)) if pid not in (0, -1) else None
    if os.name != "nt" and (pid < -1 or L.stub_kind == "killpg" and pid > 1):
        group = abs(pid)
        try:                                              # a group of this session (a shell's job), or a child's own
            if child is None and os.getsid(group) != os.getsid(0):
                raise PermissionError(1, "Operation not permitted")
            if group != os.getpgrp():
                os.killpg(group, to_host_signal(sig) or 0)
                return L.ret(0)
        except ProcessLookupError:
            return _fail(L, 3)
        except OSError as e:
            return _fail(L, e.errno)
    if child is not None:
        if sig:
            signal_child(child, sig)
        return L.ret(0)
    if pid in (0,) + me or -pid in me or L.stub_kind == "killpg" and pid in me:
        L.ret(0)
        if sig:
            if pid <= 0 or L.stub_kind == "killpg":
                for proc in list(kids.values()):
                    signal_child(proc, sig)
            signals(L).arrived(sig)
            signals(L).deliver_all()
        return None
    error = _exists(abs(pid)) if pid not in (-1,) else EPERM
    if error or sig:                                      # other programs of the user are not a Mac program's to end
        return _fail(L, error or EPERM)
    L.ret(0)

"""fork and vfork. The child runs in the parent's place, on a copy of its registers, memory, open files, folder and
environment, up to the exec that turns it into another program, or its _exit. Then everything is put back
and the parent goes on, with the child's process id: what programs that start others see, without a second
emulator. (A child that waits for its parent to do something first would wait forever: that is not done.)"""

from __future__ import annotations

import os
import struct
from typing import Dict, List, Optional, Tuple

from . import modes
from .libsystem import libc

MASK64 = (1 << 64) - 1
MOST_MEMORY = 4 << 30
CHUNK = 1 << 20


class Finished:
    """The process of a child that ended without becoming another program."""

    count = 0

    def __init__(self, code: int):
        Finished.count += 1
        self.pid, self.code = 900000 + Finished.count, code

    def poll(self) -> int:
        return self.code

    def wait(self, timeout=None) -> int:
        return self.code

    def send_signal(self, _n) -> None:
        pass

    terminate = kill = lambda self: None


class Parent:
    """All there is to put back."""

    outer: Optional["Parent"] = None
    wishes: Optional[dict] = None                         # the session, group and terminal the child asked for (see ttys)
    closes: tuple = ()                                    # descriptors only the child is to have

    def __init__(self, L, memory: bool):
        m = L.m
        self.registers = m.kept_registers()
        self.fds, self.files, self.cloexec = dict(L.fds), dict(L.files), set(L.cloexec)
        self.cwd, self.env, self.mask = os.getcwd(), dict(m.env), modes.mask()
        s = m.__dict__.get("signals")
        self.signals = (dict(s.handlers), s.mask, list(s.pending)) if s is not None else None
        self.memory: List[Tuple[int, bytes]] = _memory(L) if memory else []
        self.depth = m.call_depth
        if not memory:                                    # vfork's child shares memory, but not what it does to the
            sp = m.stack                                  # frames the parent goes back to
            self.memory = [(sp, bytes(m.read(sp, min(1 << 16, _stack_top(L, sp) - sp))))]


def _stack_top(L, sp: int) -> int:
    t = L.m.sched.current
    return t.stack_top if t.stack_top - t.stack_size <= sp <= t.stack_top else sp + 4096


def _memory(L) -> List[Tuple[int, bytes]]:
    from unicorn import UC_PROT_WRITE

    from .runtime import HEAP_BASE, HEAP_END

    m, out, total = L.m, [], 0
    for begin, end, protection in m.uc.mem_regions():
        if not protection & UC_PROT_WRITE:
            continue
        if HEAP_BASE <= begin < HEAP_END:
            end = min(end, L.heap_next - 1)
        size = end + 1 - begin
        if size <= 0:
            continue
        total += size
        if total > MOST_MEMORY:                           # (a part of it would be worse than none)
            raise MemoryError
        for at in range(begin, begin + size, CHUNK):
            out.append((at, bytes(m.read(at, min(CHUNK, begin + size - at)))))
    return out


@libc("fork", "vfork")
def _fork(L):
    L.flush_all()
    waiting = L.forked                                    # (a child's own child: its parent waits for the outer one)
    try:
        L.forked = Parent(L, memory=L.stub_kind == "fork")
    except MemoryError:
        L.set_errno(12)                                   # ENOMEM
        return L.ret(-1)
    L.forked.outer = waiting
    L.ret(0)


def resume_parent(L, pid: int) -> None:
    """The child is a process of its own now, or gone: be the parent again. (Called from the child's last call.)"""
    p = L.forked
    L.forked = p.outer
    L.flush_all()
    kept = {id(f) for f in p.fds.values()} | {id(f) for f in p.files.values()}
    for fd, f in L.fds.items():
        if fd > 2 and id(f) not in kept and f.fh is not None:
            try:
                f.fh.close()
            except OSError:
                pass
    L.fds, L.files, L.cloexec = p.fds, p.files, p.cloexec
    for fd in p.closes:
        f = L.fds.pop(fd, None)
        if f is not None and f.fh is not None:
            f.fh.close()
    L.m.env.clear()
    L.m.env.update(p.env)
    try:
        modes.set_mask(p.mask)
        os.chdir(p.cwd)
    except OSError:
        pass
    used = L.heap_next
    for at, data in p.memory:
        try:
            if L.m.read(at, len(data)) != data:
                L.m.write(at, data)
        except Exception:  # noqa: BLE001 - unmapped meanwhile
            pass
    for at in range(L.heap_next, used, CHUNK):            # what the child took of the heap was never used, for the parent: it is clear
        L.m.write(at, bytes(min(CHUNK, used - at)))
    s = L.m.__dict__.get("signals")
    if s is not None:                                     # (a shell's child has the handlers it was started with)
        mine, (s.handlers, s.mask, s.pending) = s.handlers, p.signals or ({}, 0, [])
        for sig in {*mine, *s.handlers}:
            now = s.handlers.get(sig, (0,))[0]
            if mine.get(sig, (0,))[0] != now:
                s.listen(sig, now)
        L.m.interrupted = s.deliverable()
    L.m.objc.state.reload()
    L.m.restore_registers(p.registers)
    L.ret(pid)


def exec_child(L, path: str, argv: List[str], env: Dict[str, str], search: bool) -> bool:
    """The child's exec. False: there is no such program (the child goes on)."""
    from .process import spawn

    pid, err = spawn(L, path, argv, env, [], search, wishes=L.forked.wishes)
    if pid is None:
        L.set_errno(err)
        L.ret(-1)
        return False
    from .process import _children

    resume_parent(L, pid)
    if L.m.__dict__.get("signals") is not None:
        L.m.signals.watch(_children(L)[pid])              # (now that the parent's handlers are back)
    return True


def exit_child(L, code: int) -> None:
    from .process import _children

    child = Finished(code)
    _children(L)[child.pid] = child
    resume_parent(L, child.pid)
    if L.m.__dict__.get("signals") is not None:
        L.m.signals.arrived(20)                           # SIGCHLD


@libc("execl", "execlp", "execle")
def _exec_list(L):
    """The arguments follow one another, up to NULL: from the second on, on the stack."""
    from .process import _env_list, _exec_program

    argv, at = [], L.m.sp
    p = L.arg(1)
    while p:
        argv.append(L.m.cstr(p).decode("utf-8", "replace"))
        p, at = struct.unpack("<Q", L.m.read(at, 8))[0], at + 8
    env = _env_list(L, L.m.u64(at)) if L.stub_kind == "execle" else dict(L.m.env)
    _exec_program(L, L.s(0).decode("utf-8", "replace"), argv, env, L.stub_kind == "execlp")

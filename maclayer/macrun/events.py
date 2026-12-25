"""kqueue/kevent: the event interface Go's runtime (and libuv, libdispatch users...) wait on.

Supported filters: EVFILT_USER (wake-ups between threads), EVFILT_READ and EVFILT_WRITE on file
descriptors, and timeouts. A wait parks the calling green thread so other threads keep running.
"""

from __future__ import annotations

import struct
import time
from typing import Dict, Optional, Tuple

from .libsystem import EBADF, GuestFile, libc
from .threads import _retrying

EVFILT_READ, EVFILT_WRITE, EVFILT_USER, EVFILT_TIMER, EVFILT_MACHPORT = -1, -2, -10, -7, -8
EV_ADD, EV_DELETE, EV_ENABLE, EV_DISABLE, EV_ONESHOT, EV_CLEAR, EV_RECEIPT, EV_ERROR = (
    0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x40, 0x4000)
NOTE_TRIGGER = 0x01000000
KEVENT = struct.Struct("<QhHIqQ")   # ident, filter, flags, fflags, data, udata: 32 bytes
KEVENT64 = struct.Struct("<QhHIqQQQ")  # + ext[2]: 48 bytes


class Queue:
    def __init__(self):
        # (ident, filter) -> {"flags", "fflags", "udata", "triggered", "enabled", "deadline", "period"}
        self.watches: Dict[Tuple[int, int], dict] = {}


def _queues(L) -> Dict[int, Queue]:
    return L.data.setdefault("kqueues", {})


@libc("kqueue")
def _kqueue(L):
    fd = L._next_fd()
    L.fds[fd] = GuestFile(None, "<kqueue>", False, False, fd)
    _queues(L)[fd] = Queue()
    L.ret(fd)


def _apply(L, q: Queue, ident: int, filt: int, flags: int, fflags: int, data: int, udata: int, *ext: int) -> int:
    key = (ident, filt)
    if flags & EV_DELETE:
        return 0 if q.watches.pop(key, None) is not None else 2  # ENOENT
    w = q.watches.get(key)
    if flags & EV_ADD and w is None:
        if filt in (EVFILT_READ, EVFILT_WRITE) and ident not in L.fds:
            return EBADF
        w = q.watches[key] = {"flags": flags, "fflags": 0, "udata": udata, "triggered": False, "enabled": True,
                              "deadline": None, "period": None}
        if filt == EVFILT_TIMER:
            ms = data / 1000.0  # default unit: milliseconds
            w["period"] = ms
            w["deadline"] = time.time() + ms
    if w is None:
        return 2
    if flags & EV_ADD:  # re-adding updates the registration; a trigger leaves it alone
        w["udata"] = udata
        w["flags"] = (w["flags"] & ~(EV_CLEAR | EV_ONESHOT)) | (flags & (EV_CLEAR | EV_ONESHOT))
    if flags & EV_DISABLE:
        w["enabled"] = False
    if flags & EV_ENABLE:
        w["enabled"] = True
    if filt == EVFILT_MACHPORT and flags & EV_ADD:
        w["fflags"], w["ext"] = fflags, ext                 # (MACH_RCV_MSG: receive it too, into ext[0], ext[1] bytes)
    if filt == EVFILT_USER:
        w["fflags"] |= fflags & 0x00FFFFFF
        if fflags & NOTE_TRIGGER:
            w["triggered"] = True
    return 0


def _collect(L, q: Queue, limit: int):
    from .watchers import waiting, writable

    out = []
    now = time.time()
    for (ident, filt), w in list(q.watches.items()):
        if len(out) >= limit:
            break
        if not w["enabled"]:
            continue
        data, ended = 0, False
        if filt == EVFILT_USER:
            ready = w["triggered"]
        elif filt == EVFILT_READ:
            data = waiting(L, ident)
            ready = data is not None
            ended = data == 0
        elif filt == EVFILT_WRITE:
            ready = writable(L, ident)
            data = 65536
        elif filt == EVFILT_TIMER:
            ready = w["deadline"] is not None and now >= w["deadline"]
            data = 1
        elif filt == EVFILT_MACHPORT:
            from . import mach_ports

            port = mach_ports.waiting(L, ident)
            ready = port is not None
        else:
            ready = False
        if not ready:
            continue
        if filt == EVFILT_MACHPORT:
            result, ext = 0, (0, 0)
            if w["fflags"] & mach_ports.RCV and len(w["ext"]) == 2 and w["ext"][0]:
                size = len(port.queue[0])
                result = mach_ports.receive(L, ident, *w["ext"], w["fflags"])
                ext = w["ext"][0], size
            out.append((ident, filt, w["flags"] & (EV_CLEAR | EV_ONESHOT), result, port.name, w["udata"], *ext))
            if w["flags"] & EV_ONESHOT:
                q.watches.pop((ident, filt), None)
            continue
        out.append((ident, filt, w["flags"] & (EV_CLEAR | EV_ONESHOT) | (0x8000 if ended else 0), w["fflags"], data, w["udata"]))
        if filt == EVFILT_USER and w["flags"] & EV_CLEAR:
            w["triggered"] = False
            w["fflags"] = 0
        if filt == EVFILT_TIMER:
            w["deadline"] = now + w["period"] if not w["flags"] & EV_ONESHOT else None
        if w["flags"] & EV_ONESHOT:
            q.watches.pop((ident, filt), None)
    return out


def _pack(rec: struct.Struct, ev: tuple) -> bytes:
    return rec.pack(*(ev + (0, 0))[:8 if rec is KEVENT64 else 6])


def _next_timer(q: Queue) -> Optional[float]:
    times = [w["deadline"] for w in q.watches.values() if w["deadline"] is not None and w["enabled"]]
    return min(times) if times else None


def _kevent_common(L, wide: bool) -> None:
    S = L.m.sched
    t = S.current
    kq, changes, nchanges, events, nevents = L.iarg(0), L.arg(1), L.iarg(2), L.arg(3), L.iarg(4)
    q = _queues(L).get(kq)
    if q is None:
        L.set_errno(EBADF)
        return L.ret(-1)
    st = _retrying(t, "kevent")
    rec = KEVENT64 if wide else KEVENT
    timeout_ptr = L.arg(6) if wide else L.arg(5)  # kevent64(kq, ch, n, ev, n, flags, timeout)
    if st is None:
        receipts = []
        for i in range(nchanges):
            ident, filt, flags, fflags, data, udata, *ext = rec.unpack(L.m.read(changes + rec.size * i, rec.size))
            err = _apply(L, q, ident, filt, flags, fflags, data, udata, *ext)
            if err or flags & EV_RECEIPT:
                receipts.append((ident, filt, EV_ERROR, 0, err, udata))
            if filt == EVFILT_USER and fflags & NOTE_TRIGGER:
                S.wake_all()  # a thread may be waiting on this queue
        if receipts and nevents:
            for i, ev in enumerate(receipts[:nevents]):
                L.m.write(events + rec.size * i, _pack(rec, ev))
            return L.ret(min(len(receipts), nevents))
        if nevents == 0:
            return L.ret(0)
        deadline = None
        if timeout_ptr:
            sec, nsec = struct.unpack("<qq", L.m.read(timeout_ptr, 16))
            deadline = time.time() + sec + nsec / 1e9
        st = {"kind": "kevent", "deadline": deadline}
    found = _collect(L, q, nevents)
    if found or (st["deadline"] is not None and time.time() >= st["deadline"]):
        t.wait = None
        for i, ev in enumerate(found):
            L.m.write(events + rec.size * i, _pack(rec, ev))
        return L.ret(len(found))
    wake = st["deadline"]
    timer = _next_timer(q)
    if timer is not None:
        wake = timer if wake is None else min(wake, timer)
    if any(f in (EVFILT_READ, EVFILT_WRITE) for (_i, f) in q.watches):
        poll_at = time.time() + 0.02  # file readiness is polled
        wake = poll_at if wake is None else min(wake, poll_at)
    if S.alive > 1 and L.m.call_depth == 0:
        t.wait = st
        return S.block(wake)
    # Only thread: nothing can trigger a user event, so wait for fds or the deadline here.
    while True:
        time.sleep(0.005)
        found = _collect(L, q, nevents)
        if found or (wake is not None and time.time() >= wake):
            for i, ev in enumerate(found):
                L.m.write(events + rec.size * i, _pack(rec, ev))
            t.wait = None
            return L.ret(len(found))


@libc("kevent")
def _kevent(L):
    _kevent_common(L, False)


@libc("kevent64")
def _kevent64(L):
    _kevent_common(L, True)

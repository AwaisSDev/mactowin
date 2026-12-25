"""Mach ports inside the program: queues of messages by which its threads wake one another (event loops use them), waited for with
mach_msg, kqueue's EVFILT_MACHPORT and dispatch sources. There are no other processes to talk to: messages to ports nobody here made
are refused."""

from __future__ import annotations

import struct
import time
from collections import deque
from typing import Dict, List, Optional

from .libsystem import libc

SUCCESS, INVALID_ARGUMENT, INVALID_NAME, INVALID_RIGHT = 0, 4, 15, 17
RECEIVE, PORT_SET, DEAD_NAME = 1, 3, 4
SEND, RCV, SEND_TIMEOUT, RCV_TIMEOUT, RCV_LARGE = 1, 2, 0x10, 0x100, 4
SEND_INVALID_DEST, SEND_TIMED_OUT = 0x10000003, 0x10000004
RCV_INVALID_NAME, RCV_TIMED_OUT, RCV_TOO_LARGE, RCV_PORT_DIED = 0x10004002, 0x10004003, 0x10004004, 0x10004009
HEADER = struct.Struct("<5Ii")                             # bits, size, remote port, local port, voucher, id


class Port:
    def __init__(self, name: int, members: Optional[List[int]] = None):
        self.name, self.members = name, members            # members: of a port set
        self.queue: deque = deque()
        self.limit = 5                                     # MACH_PORT_QLIMIT_DEFAULT
        self.sources: List = []                            # what to call when a message comes: fn()
        self.references = 1


def ports(L) -> Dict[int, Port]:
    return L.data.setdefault("mach_ports", {})


def new_port(L, members: Optional[List[int]] = None) -> int:
    table = ports(L)
    name = L.data["mach_port_next"] = L.data.get("mach_port_next", 0x1003) + 0x100
    table[name] = Port(name, members)
    return name


def waiting(L, name: int) -> Optional[Port]:
    """The port with the next message: this one, or one of the set."""
    p = ports(L).get(name)
    if p is None:
        return None
    for q in [p] if p.members is None else [ports(L)[m] for m in p.members if m in ports(L)]:
        if q.queue:
            return q
    return None


def send(L, addr: int, size: int) -> int:
    raw = bytes(L.m.read(addr, max(size, HEADER.size)))
    bits, _size, remote, local, voucher, ident = HEADER.unpack(raw[:HEADER.size])
    p = ports(L).get(remote)
    if p is None or p.members is not None:
        return SEND_INVALID_DEST
    swapped = bits & ~0xFFFF | (bits & 0xFF) << 8 | bits >> 8 & 0xFF          # who gets it sees it from the other side
    p.queue.append(HEADER.pack(swapped, len(raw), local, remote, voucher, ident) + raw[HEADER.size:])
    L.m.sched.wake_all()
    for source in list(p.sources):
        source()
    return SUCCESS


def receive(L, name: int, addr: int, room: int, options: int) -> int:
    """The next message, with the smallest trailer behind it."""
    p = waiting(L, name)
    if p is None:
        return RCV_TIMED_OUT
    message = p.queue[0]
    if len(message) + 8 > room:
        if not options & RCV_LARGE:
            p.queue.popleft()
        elif room >= HEADER.size:
            L.m.write(addr, message[:HEADER.size])
        return RCV_TOO_LARGE
    p.queue.popleft()
    L.m.write(addr, message + struct.pack("<2I", 0, 8))
    return SUCCESS


# ======================================================================= names and rights

@libc("mach_port_allocate", "mach_port_construct")
def _allocate(L):
    """(task, right, *name), or (task, options, context, *name)"""
    if L.stub_kind == "mach_port_construct":
        L.m.write(L.arg(3), struct.pack("<I", new_port(L)))
        return L.ret(SUCCESS)
    right = L.arg(1) & 0xFFFFFFFF
    if right not in (RECEIVE, PORT_SET, DEAD_NAME):
        return L.ret(INVALID_ARGUMENT)
    L.m.write(L.arg(2), struct.pack("<I", new_port(L, [] if right == PORT_SET else None)))
    L.ret(SUCCESS)


@libc("mach_reply_port", "mig_get_reply_port")
def _reply_port(L):
    L.ret(new_port(L))


def _gone(L, name: int) -> None:
    ports(L).pop(name, None)
    for p in ports(L).values():
        if p.members and name in p.members:
            p.members.remove(name)
    L.m.sched.wake_all()


@libc("mach_port_insert_right")
def _insert_right(L):
    # (task, name, port, disposition): the rights of one's own ports are there from the beginning
    L.ret(SUCCESS if L.arg(1) & 0xFFFFFFFF in ports(L) else INVALID_NAME)


@libc("mach_port_mod_refs")
def _mod_refs(L):
    name, right, change = L.arg(1) & 0xFFFFFFFF, L.arg(2) & 0xFFFFFFFF, L.iarg(3)
    if right in (RECEIVE, PORT_SET) and change < 0:
        _gone(L, name)
    L.ret(SUCCESS)


@libc("mach_port_destroy", "mach_port_destruct")
def _destroy(L):
    _gone(L, L.arg(1) & 0xFFFFFFFF)
    L.ret(SUCCESS)


@libc("mach_port_deallocate")
def _deallocate(L):
    L.ret(SUCCESS)                                         # (a right to send; the port stays while somebody may receive)


@libc("mach_port_type")
def _port_type(L):
    p = ports(L).get(L.arg(1) & 0xFFFFFFFF)
    L.m.write(L.arg(2), struct.pack("<I", 0x10000 if p is None else 0x30000 if p.members is None else 0x80000))
    L.ret(SUCCESS)


@libc("mach_port_move_member", "mach_port_insert_member", "mach_port_extract_member")
def _members(L):
    """(task, member, set)"""
    name, into = L.arg(1) & 0xFFFFFFFF, L.arg(2) & 0xFFFFFFFF
    if name not in ports(L):
        return L.ret(INVALID_NAME)
    if L.stub_kind != "mach_port_insert_member":
        for p in ports(L).values():
            if p.members and name in p.members and (p.name == into or L.stub_kind.endswith("move_member")):
                p.members.remove(name)
    if into and not L.stub_kind.endswith("extract_member"):
        holder = ports(L).get(into)
        if holder is None or holder.members is None:
            return L.ret(INVALID_RIGHT)
        holder.members.append(name)
    L.ret(SUCCESS)


@libc("mach_port_set_attributes")
def _set_attributes(L):
    """(task, name, which, info, count): 1 is how many messages may wait"""
    p = ports(L).get(L.arg(1) & 0xFFFFFFFF)
    if p is None:
        return L.ret(INVALID_NAME)
    if L.arg(2) & 0xFFFFFFFF == 1:
        p.limit = max(1, L.m.u32(L.arg(3)))
    L.ret(SUCCESS)


@libc("mach_port_get_attributes")
def _get_attributes(L):
    p = ports(L).get(L.arg(1) & 0xFFFFFFFF)
    if p is None:
        return L.ret(INVALID_NAME)
    which = L.arg(2) & 0xFFFFFFFF
    if which == 1:
        L.m.write(L.arg(3), struct.pack("<I", p.limit))
    elif which == 2:                                       # its state: set, sequence number, make-send count, limit, waiting, rights
        L.m.write(L.arg(3), struct.pack("<10I", 0, 0, 0, p.limit, len(p.queue), 1, 1, 0, 0, 0))
    else:
        return L.ret(INVALID_ARGUMENT)
    L.ret(SUCCESS)


@libc("mach_port_request_notification")
def _notification(L):
    L.m.write(L.arg(6), bytes(4))
    L.ret(SUCCESS)


# ======================================================================= messages

@libc("mach_msg", "mach_msg_overwrite")
def _mach_msg(L):
    """(message, options, bytes to send, room to receive, port to receive from, timeout in ms, notify[, where to receive])"""
    from .threads import _retrying

    S = L.m.sched
    addr, options, size, room, name, ms = L.arg(0), L.arg(1) & 0xFFFFFFFF, *(L.arg(i) & 0xFFFFFFFF for i in range(2, 6))
    into = L.arg(7) or addr if L.stub_kind.endswith("overwrite") else addr
    st = _retrying(S.current, "mach_msg")
    if st is None:
        if options & SEND:
            p = ports(L).get(L.m.u32(addr + 8))
            if p is not None and len(p.queue) >= p.limit:
                if options & SEND_TIMEOUT and (not ms or S.alive < 2):
                    return L.ret(SEND_TIMED_OUT)
            got = send(L, addr, size)
            if got:
                return L.ret(got)
        if not options & RCV:
            return L.ret(SUCCESS)
        if name not in ports(L):
            return L.ret(RCV_INVALID_NAME)
        st = {"kind": "mach_msg", "deadline": time.time() + ms / 1000.0 if options & RCV_TIMEOUT else None}
    if name not in ports(L):
        S.current.wait = None
        return L.ret(RCV_PORT_DIED)
    if waiting(L, name) is None and (st["deadline"] is None or time.time() < st["deadline"]):
        S.current.wait = st
        return S.block(st["deadline"])
    S.current.wait = None
    L.ret(receive(L, name, into, room, options))


@libc("mach_msg_send")
def _msg_send(L):
    L.ret(send(L, L.arg(0), L.m.u32(L.arg(0) + 4)))


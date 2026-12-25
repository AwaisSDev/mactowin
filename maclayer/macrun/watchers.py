"""Being told rather than asking: dispatch sources for open files, processes, signals and changes to files, and
Core Foundation's file descriptors and sockets in run loops.

One look at everything watched is taken now and then: often while things arrive, less often when nothing does."""

from __future__ import annotations

import os
import struct
import time
from typing import Callable, Optional

from .dispatch import Item, Source, _copy_block, _R, _source, aside, enqueue, later
from .libsystem import libc
from .objc import Runtime

SOON, SELDOM = 0.004, 0.03
PROC_EXIT, PROC_FORK, PROC_EXEC, PROC_SIGNAL = 0x80000000, 0x40000000, 0x20000000, 0x08000000
DELETE, WRITE, EXTEND, ATTRIB, LINK, RENAME = 1, 2, 4, 8, 0x10, 0x20


# ======================================================================= is there something?

def waiting(L, fd: int) -> Optional[int]:
    """How many bytes can be read right now (0: the end; for a listening socket: connections), or None: nothing yet."""
    from .terminal import _readable, pipe_waiting

    f = L.fds.get(fd)
    if f is None or f.fh is None:
        return None
    if not (fd == 0 or getattr(f, "stream", False)):
        try:
            return max(0, os.fstat(f.fh.fileno()).st_size - f.fh.tell()) or None
        except (OSError, ValueError):
            return None
    if not _readable(L, fd):
        return None
    try:
        if os.name == "nt" and not hasattr(f.fh, "sock") and (hasattr(f.fh, "tty") or not f.fh.isatty()):
            return pipe_waiting(f.fh.fileno())
        if hasattr(f.fh, "sock"):
            import socket

            sock = f.fh.sock
            if hasattr(sock, "pending"):
                return sock.pending()
            if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
                return 1
            if os.name == "nt":
                return len(sock.recv(65536, socket.MSG_PEEK))
        if os.name != "nt":
            import fcntl
            import termios

            return struct.unpack("<i", fcntl.ioctl(f.fh.fileno(), termios.FIONREAD, bytes(4)))[0]
    except (OSError, ValueError, AttributeError):
        pass
    return 1


def writable(L, fd: int) -> bool:
    f = L.fds.get(fd)
    if f is None or f.fh is None:
        return False
    if os.name == "nt" and not hasattr(f.fh, "sock") or not getattr(f, "stream", False):
        return True
    import select

    try:
        return bool(select.select([], [f.fh.fileno()], [], 0)[1])
    except (OSError, ValueError):
        return True


# ======================================================================= the looks

class Watcher:
    """look() says whether it had something to do; None: it is over."""

    def __init__(self, R: Runtime):
        self.R, self.looks, self.planned, self.pause = R, [], False, SOON

    def add(self, look: Callable[[], Optional[bool]]) -> None:
        self.looks.append(look)
        self.pause = SOON
        self.plan()

    def plan(self) -> None:
        if not self.planned and self.looks:
            self.planned = True
            later(self.R, self.pause, aside(self.turn))

    def turn(self) -> None:
        self.planned = False
        busy, over = False, []
        for look in list(self.looks):
            did = look()
            busy = busy or bool(did)
            if did is None:
                over.append(look)
        self.looks = [k for k in self.looks if k not in over]
        self.pause = SOON if busy else min(SELDOM, self.pause * 1.3)
        self.plan()


def watcher(R: Runtime) -> Watcher:
    w = R.data_cells.get("watcher")
    if w is None:
        w = R.data_cells["watcher"] = Watcher(R)
    return w


# ======================================================================= dispatch sources

def _deliver(R: Runtime, obj: int, s: Source) -> None:
    """Queue the handler; the source is quiet until it has run."""
    from .dispatch import _source_context

    s.busy = True
    ctx = s.handler.ctx if s.handler.is_block else _source_context(R, obj)
    enqueue(R, s.queue, Item(s.handler.fn, ctx, done=lambda: _delivered(R, obj, s)))


def _delivered(R: Runtime, obj: int, s: Source) -> None:
    s.busy = False
    if s.kind.startswith("data_") and s.merged is not None:
        _flush(R, obj, s)
    elif s.kind == "signal" and s.merged:
        s.data, s.merged = s.merged, 0
        _deliver(R, obj, s)
    elif s.kind == "mach_recv":
        _message(R, obj, s)                                # (another one, or the handler left it there)
    else:
        watcher(R).pause = SOON


def _message(R: Runtime, obj: int, s: Source) -> None:
    """A Mach port's source: its handler runs as long as there are messages."""
    from .mach_ports import waiting as next_message

    if s.active and not s.cancelled and not s.busy and s.handler is not None and next_message(R.m.libc, s.handle) is not None:
        _deliver(R, obj, s)


def _file_state(L, fd: int):
    """What changes when a file or folder does: (size, time of change of its contents, of the rest, links, path)."""
    f = L.fds.get(fd)
    path = getattr(f, "name", None)
    if not isinstance(path, str):
        return None
    try:
        st = os.stat(path)
    except OSError:
        return "gone"
    return st.st_size, st.st_mtime_ns, st.st_ctime_ns if os.name != "nt" else 0, st.st_nlink, st.st_ino


def _changes(before, now) -> int:
    if now == before:
        return 0
    if now == "gone":
        return DELETE | RENAME
    if before in (None, "gone") or now is None:
        return WRITE | ATTRIB
    if now[4] != before[4]:                               # another file took its place, as when an editor saves
        return DELETE | RENAME
    what = (WRITE if now[1] != before[1] else 0) | (EXTEND if now[0] > before[0] else 0) | (LINK if now[3] != before[3] else 0)
    return what or ATTRIB


def arm(R: Runtime, obj: int, s: Source) -> None:
    """The source is active: look for what it waits for until it is cancelled or gone."""
    L = R.m.libc
    if s.kind == "signal":
        _signal_sources(L).setdefault(s.handle, [])
        if (obj, s) not in _signal_sources(L)[s.handle]:
            _signal_sources(L)[s.handle].append((obj, s))
        from .signals import signals

        signals(L).listen(s.handle, 2)
        return
    if s.kind == "mach_recv":
        from .mach_ports import ports

        port = ports(L).get(s.handle)
        if port is not None and not s.watched:
            s.watched = True
            port.sources.append(lambda: _message(R, obj, s))
        return _message(R, obj, s)
    if s.kind not in ("read", "write", "proc", "vnode") or s.watched:
        return
    s.watched = True
    if s.kind == "vnode":
        s.state = _file_state(L, s.handle)
        s.next_look = 0.0

    def look() -> Optional[bool]:
        if s.cancelled or R.state.get(obj) is not s:
            s.watched = False
            return None
        if not s.active or s.busy or s.handler is None:
            return False
        if s.kind == "read":
            n = waiting(L, s.handle)
            if n is None:
                if s.handle not in L.fds:
                    s.watched = False
                    return None
                return False
            s.data = n
        elif s.kind == "write":
            if not writable(L, s.handle):
                return False
            s.data = 65536
        elif s.kind == "proc":
            if not _ended(L, s.handle):
                return False
            s.data = PROC_EXIT
            s.watched = False
            if s.mask & PROC_EXIT:
                _deliver(R, obj, s)
            return None
        else:
            if time.monotonic() < s.next_look:
                return False
            s.next_look = time.monotonic() + 0.2
            now = _file_state(L, s.handle)
            what, s.state = _changes(s.state, now) & s.mask, now
            if not what:
                return False
            s.data = what
        _deliver(R, obj, s)
        return True
    watcher(R).add(look)


def _ended(L, pid: int) -> bool:
    from .process import _children

    child = _children(L).get(pid)
    if child is not None:
        return child.poll() is not None
    if os.name == "nt":
        from .signals import _exists

        return bool(_exists(pid))
    try:
        os.kill(pid, 0)
        return False
    except ProcessLookupError:
        return True
    except OSError:
        return False


def _signal_sources(L) -> dict:
    return L.data.setdefault("signal-sources", {})


def signal_came(L, sig: int) -> None:
    """Tell the sources that watch for it, whatever the program's handler is."""
    for obj, s in list(_signal_sources(L).get(sig, ())):
        if s.cancelled or L.m.objc.state.get(obj) is not s:
            _signal_sources(L)[sig].remove((obj, s))
        elif s.active and s.handler is not None:
            if s.busy:
                s.merged = (s.merged or 0) + 1
            else:
                s.data = 1
                _deliver(L.m.objc, obj, s)


def watches_signal(L, sig: int) -> bool:
    return bool(_signal_sources(L).get(sig))


def _flush(R: Runtime, obj: int, s: Source) -> None:
    if s.merged is not None and s.active and not s.busy and s.handler is not None and not s.cancelled:
        if s.merged or s.kind == "data_replace":
            s.data, s.merged = s.merged, None
            _deliver(R, obj, s)


@libc("dispatch_source_merge_data")
def _merge(L):
    R = _R(L)
    s = _source(R, L.arg(0))
    if s is None or s.cancelled:
        return
    v, old = L.arg(1), s.merged or 0
    s.merged = v if s.kind == "data_replace" else old | v if s.kind == "data_or" else old + v & (1 << 64) - 1
    _flush(R, L.arg(0), s)


@libc("dispatch_source_get_data", "dispatch_source_get_handle", "dispatch_source_get_mask")
def _source_data(L):
    s = _source(_R(L), L.arg(0))
    L.ret(getattr(s, L.stub_kind.rsplit("_", 1)[1]) if s is not None else 0)


# ======================================================================= CFFileDescriptor and CFSocket

class Descriptor:
    """Either: an open file whose events call a function, from the run loop its source is added to."""

    def __init__(self, fd: int, call: int, info: int, owned: bool, socket: bool = False, kinds: int = 0):
        self.fd, self.call, self.info, self.owned, self.socket = fd, call, info, owned, socket
        self.enabled = kinds                                  # what it is to tell of: 1 (or 2, 3) reading, 2 (8) writing
        self.flags = 1 | 2 | 3 | 0x80                         # a socket's: told again by itself, and closed with it
        self.kinds, self.valid, self.scheduled, self.connected = kinds, True, False, False


def _descriptor(L, obj: int) -> Optional[Descriptor]:
    st = _R(L).state.get(obj) if obj else None
    return st if isinstance(st, Descriptor) else None


def _context_info(L, context: int) -> int:
    """The info of a context {version, info, retain, release, copyDescription}, retained."""
    if not context:
        return 0
    _version, info, retain = struct.unpack("<qQQ", L.m.read(context, 24))
    return L.m.call(retain, info) or info if retain and info else info


@libc("CFFileDescriptorCreate")
def _fd_create(L):
    """(allocator, descriptor, close it on invalidate, function, context)"""
    R = _R(L)
    obj = R.alloc(R.host("__CFFileDescriptor"))
    R.state[obj] = Descriptor(L.iarg(1), L.arg(3), _context_info(L, L.arg(4)), bool(L.arg(2) & 0xFF))
    L.ret(obj)


@libc("CFFileDescriptorGetNativeDescriptor", "CFSocketGetNative")
def _fd_native(L):
    d = _descriptor(L, L.arg(0))
    L.ret((d.fd if d is not None else -1) & 0xFFFFFFFF)


@libc("CFFileDescriptorGetContext", "CFSocketGetContext")
def _fd_context(L):
    d = _descriptor(L, L.arg(0))
    L.m.write(L.arg(1), struct.pack("<qQQQQ", 0, d.info if d is not None else 0, 0, 0, 0))


@libc("CFFileDescriptorEnableCallBacks", "CFSocketEnableCallBacks")
def _fd_enable(L):
    d = _descriptor(L, L.arg(0))
    if d is not None:
        d.enabled |= L.arg(1) & 0xF
        watcher(_R(L)).pause = SOON


@libc("CFFileDescriptorDisableCallBacks", "CFSocketDisableCallBacks")
def _fd_disable(L):
    d = _descriptor(L, L.arg(0))
    if d is not None:
        d.enabled &= ~L.arg(1)


@libc("CFFileDescriptorIsValid", "CFSocketIsValid")
def _fd_valid(L):
    d = _descriptor(L, L.arg(0))
    L.ret(int(d is not None and d.valid))


@libc("CFFileDescriptorInvalidate", "CFSocketInvalidate")
def _fd_invalidate(L):
    from .foundation_task import close_fd

    d = _descriptor(L, L.arg(0))
    if d is not None and d.valid:
        d.valid = False
        if d.owned if not d.socket else d.flags & 0x80:
            close_fd(_R(L), d.fd)


@libc("CFFileDescriptorCreateRunLoopSource", "CFSocketCreateRunLoopSource")
def _fd_source(L):
    from .corefoundation import Source as LoopSource

    R = _R(L)
    s = R.alloc(R.host("__CFRunLoopSource"))
    R.state[s] = LoopSource(0, 0, 0, 0)
    d = _descriptor(L, L.arg(1))
    if d is not None:
        R.state[("source-watches", s)] = L.arg(1)
    L.ret(s)


def source_added(R: Runtime, source: int) -> None:
    """A run loop got the source of a descriptor: from now on it tells."""
    obj = R.state.get(("source-watches", source), 0)
    d = R.state.get(obj) if obj else None
    if not isinstance(d, Descriptor) or d.scheduled:
        return
    d.scheduled = True

    def look() -> Optional[bool]:
        if not d.valid or R.state.get(obj) is not d or not d.scheduled:
            return None
        return _tell_socket(R, obj, d) if d.socket else _tell_file(R, obj, d)
    watcher(R).add(look)


def source_removed(R: Runtime, source: int) -> None:
    d = R.state.get(R.state.get(("source-watches", source), 0))
    if isinstance(d, Descriptor):
        d.scheduled = False


def _tell_file(R: Runtime, obj: int, d: Descriptor) -> bool:
    L, what = R.m.libc, 0
    if d.enabled & 1 and waiting(L, d.fd) is not None:
        what |= 1
    if d.enabled & 2 and writable(L, d.fd):
        what |= 2
    if what:
        d.enabled &= ~what                                    # (each is told once; the program asks again)
        R.m.call(d.call, obj, what, d.info)
    return bool(what)


READ, ACCEPT, DATA, CONNECT, CAN_WRITE = 1, 2, 3, 4, 8


def _tell_socket(R: Runtime, obj: int, d: Descriptor) -> bool:
    from .foundation_extras import new_data
    from .net import _new_fd, sockaddr_bytes

    L, did = R.m.libc, False
    f = L.fds.get(d.fd)
    sock = getattr(getattr(f, "fh", None), "sock", None)
    if sock is None:
        return False
    if d.kinds & CONNECT and not d.connected and writable(L, d.fd):
        import socket

        d.connected, error = True, sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        at = L.malloc_(8)
        L.m.write(at, struct.pack("<i", error))
        R.m.call(d.call, obj, CONNECT, 0, at if error else 0, d.info)
        L.free_(at)
        did = True
    way = d.enabled & 3
    if way and d.valid and waiting(L, d.fd) is not None:
        if way != ACCEPT and not d.flags & way or way == READ and not d.flags & READ:
            d.enabled &= ~3
        if way == ACCEPT:
            try:
                conn, address = sock.accept()
            except OSError:
                return did
            at = L.malloc_(8)
            L.m.write(at, struct.pack("<i", _new_fd(L, conn)))
            R.m.call(d.call, obj, ACCEPT, new_data(R, sockaddr_bytes(conn.family, address)), at, d.info)
            L.free_(at)
        elif way == DATA:
            try:
                data = sock.recv(65536)
            except OSError:
                data = b""
            if not data:
                d.enabled &= ~3
            R.m.call(d.call, obj, DATA, 0, new_data(R, data), d.info)
        else:
            R.m.call(d.call, obj, READ, 0, 0, d.info)
        did = True
    if d.enabled & CAN_WRITE and d.valid and writable(L, d.fd):
        d.enabled &= ~CAN_WRITE
        R.m.call(d.call, obj, CAN_WRITE, 0, 0, d.info)
        did = True
    return did


def _new_socket(L, fd: int, kinds: int, call: int, context: int) -> int:
    R = _R(L)
    obj = R.alloc(R.host("__CFSocket"))
    R.state[obj] = Descriptor(fd, call, _context_info(L, context), True, True, kinds)
    return obj


@libc("CFSocketCreateWithNative")
def _socket_native(L):
    """(allocator, socket, kinds, function, context)"""
    L.ret(_new_socket(L, L.iarg(1), L.iarg(2), L.arg(3), L.arg(4)))


@libc("CFSocketCreate")
def _socket_create(L):
    """(allocator, family, type, protocol, kinds, function, context)"""
    from .net import AF_INET, SOCK_DGRAM, SOCK_STREAM

    family, kind = L.iarg(1), L.iarg(2)
    kinds, call, context = L.iarg(4), L.arg(5), L.arg(6)
    family = family if family > 0 else AF_INET
    fd = L.m.call(L.m.stub_for("_socket"), family, kind if kind in (SOCK_STREAM, SOCK_DGRAM) else SOCK_STREAM, 0)
    if fd & 0xFFFFFFFF == 0xFFFFFFFF:
        return L.ret(0)
    L.ret(_new_socket(L, fd, kinds, call, context))


@libc("CFSocketGetSocketFlags")
def _socket_flags(L):
    d = _descriptor(L, L.arg(0))
    L.ret(d.flags if d is not None else 0)


@libc("CFSocketSetSocketFlags")
def _socket_set_flags(L):
    d = _descriptor(L, L.arg(0))
    if d is not None:
        d.flags = L.arg(1)


def _at_address(L, function: str, d: Descriptor, data: int, *more: int) -> int:
    from .foundation_extras import data_bytes

    raw = data_bytes(_R(L), data)
    at = L.malloc_(len(raw) + 1)
    L.m.write(at, raw)
    got = L.m.call(L.m.stub_for(function), d.fd, at, len(raw), *more) & 0xFFFFFFFF
    L.free_(at)
    return got


@libc("CFSocketSetAddress")
def _socket_set_address(L):
    """Binds it and listens: kCFSocketSuccess 0, kCFSocketError -1."""
    d = _descriptor(L, L.arg(0))
    if d is None or _at_address(L, "_bind", d, L.arg(1)):
        return L.ret(-1)
    L.m.call(L.m.stub_for("_listen"), d.fd, 256)
    L.ret(0)


@libc("CFSocketConnectToAddress")
def _socket_connect(L):
    """(socket, address, timeout: negative means to go on without waiting)"""
    from .libsystem import EBADF

    d, wait = _descriptor(L, L.arg(0)), L.m.objc.d(0) >= 0
    if d is None:
        L.set_errno(EBADF)
        return L.ret(-1)
    if not wait:
        from .net import set_nonblocking

        set_nonblocking(L, d.fd, True)
    failed = _at_address(L, "_connect", d, L.arg(1))
    if failed and not wait and struct.unpack("<i", L.m.read(L.errno_addr, 4))[0] == 36:    # EINPROGRESS
        failed = 0
    if wait:
        d.connected = True
    L.ret(-1 if failed else 0)


@libc("CFSocketCopyAddress", "CFSocketCopyPeerAddress")
def _socket_address(L):
    from .foundation_extras import new_data
    from .net import sockaddr_bytes

    d = _descriptor(L, L.arg(0))
    sock = getattr(getattr(L.fds.get(d.fd) if d is not None else None, "fh", None), "sock", None)
    try:
        address = sock.getpeername() if L.stub_kind.endswith("PeerAddress") else sock.getsockname()
        L.ret(new_data(_R(L), sockaddr_bytes(sock.family, address)))
    except (OSError, AttributeError):
        L.ret(0)


@libc("CFSocketSendData")
def _socket_send(L):
    from .foundation_extras import data_bytes

    d = _descriptor(L, L.arg(0))
    sock = getattr(getattr(L.fds.get(d.fd) if d is not None else None, "fh", None), "sock", None)
    try:
        sock.sendall(data_bytes(_R(L), L.arg(2)))
        L.ret(0)
    except (OSError, AttributeError):
        L.ret(-1)


@libc("dispatch_source_set_registration_handler")
def _source_registration(L):
    """The source is registered when it is resumed; maclayer's are at once, so run the handler soon."""
    from .dispatch import _call_later
    from .objc import call_block

    R = _R(L)
    handler = _copy_block(R, L.arg(1))
    if handler:
        _call_later(R, lambda: call_block(R, handler))



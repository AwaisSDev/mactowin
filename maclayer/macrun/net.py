"""Networking: BSD sockets for emulated programs, on top of the host's sockets.

Darwin's address structures carry a length byte (sin_len) and use AF_INET6 = 30; both are
translated here. Sockets are file descriptors like any other, so read/write/poll/select/kqueue
work on them through the existing layers.
"""

from __future__ import annotations

import os
import socket
import struct
import weakref
from typing import Optional, Tuple

from .libsystem import EBADF, GuestFile, guest_path, libc
from .unix_sockets import NATIVE, Native, UnixSocket, new_socket

AF_UNSPEC, AF_UNIX, AF_INET, AF_INET6 = 0, 1, 2, 30
SOCK_STREAM, SOCK_DGRAM = 1, 2
EAGAIN, EINPROGRESS, ECONNREFUSED, ENOTCONN, ETIMEDOUT, EHOSTUNREACH = 35, 36, 61, 57, 60, 65
O_NONBLOCK = 0x4
EAI_NONAME, EAI_AGAIN, EAI_FAMILY = 8, 2, 5
MSG_PEEK = 0x2


class SocketFile:
    """A socket that behaves like the file objects GuestFile expects."""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.closed = False

    def read(self, n: int = -1) -> bytes:
        return self.sock.recv(n if n > 0 else 65536)

    read1 = read

    def write(self, data: bytes) -> int:
        self.sock.sendall(data)
        return len(data)

    def flush(self) -> None:
        pass

    def fileno(self) -> int:
        return self.sock.fileno()

    def isatty(self) -> bool:
        return False

    def seekable(self) -> bool:
        return False

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.sock.close()


UNIX_FAMILIES = (UnixSocket.family, *([socket.AF_UNIX] if hasattr(socket, "AF_UNIX") else []))


def _host_family(fam: int) -> int:
    return {AF_INET: socket.AF_INET, AF_INET6: socket.AF_INET6}.get(fam, -1)


def _darwin_family(fam: int) -> int:
    return {socket.AF_INET: AF_INET, socket.AF_INET6: AF_INET6}.get(fam, 0)


def read_sockaddr(L, addr: int) -> Tuple[int, tuple]:
    """Darwin sockaddr -> (Darwin family, host address tuple)."""
    _len, fam = struct.unpack("<BB", L.m.read(addr, 2))
    if fam == AF_INET:
        port = struct.unpack(">H", L.m.read(addr + 2, 2))[0]
        ip = socket.inet_ntoa(L.m.read(addr + 4, 4))
        return fam, (ip, port)
    if fam == AF_INET6:
        port, flow = struct.unpack(">HI", L.m.read(addr + 2, 6))
        ip = socket.inet_ntop(socket.AF_INET6, L.m.read(addr + 8, 16))
        scope = struct.unpack("<I", L.m.read(addr + 24, 4))[0]
        return fam, (ip, port, flow, scope)
    if fam == AF_UNIX:                                    # {length, family, path...}
        raw = L.m.read(addr + 2, 104)
        return fam, L.m.map_path(raw.split(b"\0", 1)[0].decode("utf-8", "surrogateescape"))
    raise OSError(47, "Address family not supported")


def sockaddr_bytes(host_fam: int, address) -> bytes:
    if host_fam in UNIX_FAMILIES:
        path = guest_path(address if isinstance(address, str) else "")[:103] if address else b""
        return struct.pack("<BB", len(path) + 3, AF_UNIX) + path + b"\0"
    if host_fam == socket.AF_INET:
        return struct.pack("<BB", 16, AF_INET) + struct.pack(">H", address[1]) + socket.inet_aton(address[0]) + bytes(8)
    if host_fam == socket.AF_INET6:
        flow = address[2] if len(address) > 2 else 0
        scope = address[3] if len(address) > 3 else 0
        return (struct.pack("<BB", 28, AF_INET6) + struct.pack(">HI", address[1], flow)
                + socket.inet_pton(socket.AF_INET6, address[0].split("%")[0]) + struct.pack("<I", scope))
    return struct.pack("<BB", 2, 0)


def write_sockaddr(L, out: int, lenp: int, host_fam: int, address) -> None:
    if not out:
        return
    data = sockaddr_bytes(host_fam, address)
    have = struct.unpack("<I", L.m.read(lenp, 4))[0] if lenp else len(data)
    L.m.write(out, data[:have])
    if lenp:
        L.m.write(lenp, struct.pack("<I", len(data)))


def _sock(L, fd: int) -> Optional[socket.socket]:
    f = L.fds.get(fd)
    if f is None or not isinstance(f.fh, SocketFile):
        L.set_errno(EBADF if f is None else 38)   # ENOTSOCK
        return None
    return f.fh.sock


def _fail(L, exc: OSError) -> None:
    if isinstance(exc, BlockingIOError):
        L.set_errno(EINPROGRESS if getattr(exc, "connecting", False) else EAGAIN)
    elif isinstance(exc, socket.timeout):
        L.set_errno(ETIMEDOUT)
    elif isinstance(exc, ConnectionRefusedError):
        L.set_errno(ECONNREFUSED)
    else:
        L.errno_from(exc)
    L.ret(-1)


_patience: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()       # socket: how long to wait for something (SO_RCVTIMEO)
_until: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()          # and till when the wait that goes on now lasts


def _arrived(sock, wait: float = 0.0) -> bool:
    import select

    try:
        if isinstance(sock, UnixSocket):
            if sock.pending() is None and wait:
                select.select([sock.fileno()], [], [], wait)
            return sock.pending() is not None
        return bool(select.select([sock.fileno()], [], [], wait)[0])
    except (OSError, ValueError):
        return True                                        # (the call itself will say what is wrong)


def lets_others_run(L, sock) -> bool:
    """For a call that would wait for something to arrive: if other threads of the program could go on
    meanwhile, park this one (it makes its call again a little later) and say so. Or the time is up that it wanted to wait."""
    import time

    if sock.gettimeout() == 0.0:
        return False
    limit, alone = _patience.get(sock), L.m.sched.alive < 2
    if alone and not limit:
        return False
    end = _until.setdefault(sock, time.time() + limit) if limit else None
    while not _arrived(sock, min(0.05, max(0.0, end - time.time())) if alone and end is not None else 0.0):
        if end is not None and time.time() >= end:
            _until.pop(sock, None)
            L.set_errno(EAGAIN)
            L.ret(-1)
            return True
        if not alone:
            L.m.sched.block(time.time() + 0.005)
            return True
    _until.pop(sock, None)
    return False


def _new_fd(L, sock: socket.socket) -> int:
    fd = L._next_fd()
    f = GuestFile(SocketFile(sock), "<socket>", True, True, fd)
    f.stream = True
    L.fds[fd] = f
    return fd


@libc("socket")
def _socket(L):
    fam, typ = _host_family(L.iarg(0)), L.iarg(1) & 0xFFFF
    if L.iarg(0) == AF_UNIX and (typ == SOCK_STREAM or NATIVE):
        return L.ret(_new_fd(L, new_socket(socket.SOCK_STREAM if typ == SOCK_STREAM else socket.SOCK_DGRAM)))
    if fam < 0:
        L.set_errno(47)   # EAFNOSUPPORT
        return L.ret(-1)
    try:
        s = socket.socket(fam, socket.SOCK_STREAM if typ == SOCK_STREAM else socket.SOCK_DGRAM)
    except OSError as e:
        return _fail(L, e)
    L.ret(_new_fd(L, s))


@libc("connect")
def _connect(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    try:
        _fam, address = read_sockaddr(L, L.arg(1))
        err = s.connect_ex(address)
        if err in (0,):
            return L.ret(0)
        if s.gettimeout() == 0.0 and err in (getattr(__import__("errno"), "EINPROGRESS", 115), 10035, 11, 115, 36):
            L.set_errno(EINPROGRESS)
            return L.ret(-1)
        raise OSError(err, "connect")
    except OSError as e:
        _fail(L, e)


@libc("bind")
def _bind(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    try:
        s.bind(read_sockaddr(L, L.arg(1))[1])
        L.ret(0)
    except OSError as e:
        _fail(L, e)


@libc("listen")
def _listen(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    try:
        s.listen(max(1, L.iarg(1)))
    except OSError as e:
        return _fail(L, e)
    L.ret(0)


@libc("accept")
def _accept(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    if lets_others_run(L, s):
        return
    try:
        conn, address = s.accept()
    except OSError as e:
        return _fail(L, e)
    write_sockaddr(L, L.arg(1), L.arg(2), conn.family, address)
    L.ret(_new_fd(L, conn))


@libc("send", "sendto")
def _send(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    data = L.m.read(L.arg(1), L.arg(2)) if L.arg(2) else b""
    try:
        if L.stub_kind == "sendto" and L.arg(4):
            n = s.sendto(data, read_sockaddr(L, L.arg(4))[1])
        else:
            n = s.send(data)
        L.ret(n)
    except OSError as e:
        _fail(L, e)


@libc("recv", "recvfrom")
def _recv(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    flags = socket.MSG_PEEK if L.iarg(3) & MSG_PEEK else 0
    if not L.iarg(3) & 0x80 and lets_others_run(L, s):    # (0x80: MSG_DONTWAIT)
        return
    try:
        if L.stub_kind == "recvfrom" and L.arg(4):
            data, address = s.recvfrom(L.arg(2), flags)
            write_sockaddr(L, L.arg(4), L.arg(5), s.family, address)
        else:
            data = s.recv(L.arg(2), flags)
    except OSError as e:
        return _fail(L, e)
    L.m.write(L.arg(1), data)
    L.ret(len(data))


@libc("socketpair")
def _socketpair(L):
    if L.iarg(0) != AF_UNIX:
        L.set_errno(45)                                    # EOPNOTSUPP
        return L.ret(-1)
    if NATIVE:
        kind = socket.SOCK_STREAM if L.iarg(1) & 0xFFFF == SOCK_STREAM else socket.SOCK_DGRAM
        pair = [Native(s.family, s.type, fileno=s.detach()) for s in socket.socketpair(socket.AF_UNIX, kind)]
    else:
        pair = [UnixSocket(s, peer_pid=os.getpid()) for s in socket.socketpair()]
    L.m.write(L.arg(3), struct.pack("<2i", *(_new_fd(L, s) for s in pair)))
    L.ret(0)


# ======================================================================= messages: several buffers, and open files along with them

def _message(L, at: int) -> tuple:
    """struct msghdr: name, its length, the buffers as (address, length), control data, its length."""
    name, name_size, vectors, count, control, control_size = struct.unpack("<QI4xQi4xQI", L.m.read(at, 44))
    pairs = [struct.unpack("<QQ", L.m.read(vectors + 16 * i, 16)) for i in range(max(0, count))]
    return name, name_size, pairs, control, control_size


@libc("sendmsg")
def _sendmsg(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    name, _n, pairs, control, size = _message(L, L.arg(1))
    data, files, at = b"".join(L.m.read(a, n) for a, n in pairs if n), [], 0
    while control and at + 12 <= size:                    # struct cmsghdr: its length, level, type; then descriptors
        length, level, kind = struct.unpack("<Iii", L.m.read(control + at, 12))
        if length < 12:
            break
        if level == 0xFFFF and kind == 1:                 # SOL_SOCKET, SCM_RIGHTS
            files += struct.unpack(f"<{(length - 12) // 4}i", L.m.read(control + at + 12, (length - 12) // 4 * 4))
        at += length + 3 & ~3
    try:
        if not files:
            n = s.sendto(data, read_sockaddr(L, name)[1]) if name else s.send(data)
            return L.ret(n)
        if isinstance(s, UnixSocket) and os.name == "nt":
            from . import winfiles

            said = [winfiles.describe(L.fds[fd]) if fd in L.fds else None for fd in files]
            if None in said:
                L.set_errno(EBADF)
                return L.ret(-1)
            return L.ret(s.send(data, [winfiles.for_process(d, s.who()) for d in said if d is not None]))
        hosts = []
        for fd in files:
            f = L.fds.get(fd)
            if f is None or f.fh is None:
                L.set_errno(EBADF)
                return L.ret(-1)
            f.fh.flush()
            hosts.append(f.fh.fileno())
        if not isinstance(s, Native):
            L.set_errno(45)
            return L.ret(-1)
        L.ret(socket.send_fds(s, [data], hosts))
    except OSError as e:
        _fail(L, e)


@libc("recvmsg")
def _recvmsg(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    if not L.iarg(2) & 0x80 and lets_others_run(L, s):
        return
    name, name_size, pairs, control, size = _message(L, L.arg(1))
    room, flags = sum(n for _a, n in pairs), socket.MSG_PEEK if L.iarg(2) & MSG_PEEK else 0
    files, said_files, address = [], [], None
    try:
        if isinstance(s, UnixSocket):
            data, said_files = s.recv_files(room, flags)
        elif isinstance(s, Native) and control:
            data, files, _flags, address = socket.recv_fds(s, room, 16, flags)
        elif name:
            data, address = s.recvfrom(room, flags)
        else:
            data = s.recv(room, flags)
    except OSError as e:
        return _fail(L, e)
    rest = data
    for a, n in pairs:
        L.m.write(a, rest[:n])
        rest = rest[n:]
    said, told = 0, 0
    if files or said_files:
        from .ttys import new_descriptor

        numbers = [new_descriptor(L, fd) for fd in files]
        for d in said_files:
            from . import winfiles

            f = winfiles.together(d, L._next_fd())
            L.fds[f.fd] = f
            numbers.append(f.fd)
        block = struct.pack(f"<Iii{len(numbers)}i", 12 + 4 * len(numbers), 0xFFFF, 1, *numbers)
        told = 0x20 if len(block) > size else 0           # MSG_CTRUNC
        L.m.write(control, block[:size])
        said = min(len(block), size)
    if name and address:
        out = sockaddr_bytes(s.family, address)
        L.m.write(name, out[:name_size])
        L.m.write(L.arg(1) + 8, struct.pack("<I", len(out)))
    L.m.write(L.arg(1) + 40, struct.pack("<Ii", said, told))
    L.ret(len(data))


@libc("shutdown")
def _shutdown(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    try:
        s.shutdown(L.iarg(1))
        L.ret(0)
    except OSError as e:
        _fail(L, e)


@libc("getsockname", "getpeername")
def _sockname(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    try:
        address = s.getsockname() if L.stub_kind == "getsockname" else s.getpeername()
    except OSError as e:
        return _fail(L, e)
    write_sockaddr(L, L.arg(1), L.arg(2), s.family, address)
    L.ret(0)


SOL_SOCKET, SOL_LOCAL = 0xFFFF, 0
# option of macOS: the host's
_OPTIONS = {(SOL_SOCKET, 0x4): (socket.SOL_SOCKET, socket.SO_REUSEADDR), (SOL_SOCKET, 0x8): (socket.SOL_SOCKET, socket.SO_KEEPALIVE),
            (SOL_SOCKET, 0x20): (socket.SOL_SOCKET, socket.SO_BROADCAST), (6, 1): (socket.IPPROTO_TCP, socket.TCP_NODELAY),
            (41, 27): (getattr(socket, "IPPROTO_IPV6", 41), getattr(socket, "IPV6_V6ONLY", 27))}
_said: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()           # socket: {option: the bytes it was given}


@libc("setsockopt")
def _setsockopt(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    option, size = (L.iarg(1), L.iarg(2)), min(max(L.iarg(4), 0), 256)
    raw = bytes(L.m.read(L.arg(3), size)) if L.arg(3) and size else b""
    if option in _OPTIONS and size >= 4:
        try:
            s.setsockopt(*_OPTIONS[option], int(any(raw[:4])))
        except OSError:
            pass
    elif option == (SOL_SOCKET, 0x1006) and size >= 12:    # SO_RCVTIMEO: a timeval
        seconds, micro = struct.unpack_from("<qi", raw)
        _patience[s] = seconds + micro / 1e6
        _until.pop(s, None)
    _said.setdefault(s, {})[option] = raw                  # (the others are accepted, and remembered)
    L.ret(0)


def _option(L, s, level: int, name: int) -> bytes:
    number = struct.Struct("<i").pack
    if level == SOL_LOCAL and name in (1, 2, 3, 6):        # LOCAL_PEERCRED, _PEERPID, _PEEREPID, _PEERTOKEN
        from .peers import peer

        user, group, pid = peer(s)
        if name == 1:
            return struct.pack("<IIh2x16I", 0, user, 1, group, *[0] * 15)                      # struct xucred
        return number(pid) if name < 6 else struct.pack("<8I", user, user, group, user, group, pid & 0xFFFFFFFF, 0, 1)
    if level == SOL_SOCKET:
        if name == 0x1007:                                 # SO_ERROR: the result of a connect that was not waited for
            from .errnos import from_host

            err = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
            return number(from_host(err) if err else 0)
        if name == 0x1008:                                 # SO_TYPE
            return number(SOCK_STREAM if s.type == socket.SOCK_STREAM else SOCK_DGRAM)
        if name == 0x2:                                    # SO_ACCEPTCONN
            return number(2 if getattr(s, "listening", False) or hasattr(socket, "SO_ACCEPTCONN") and
                          s.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) else 0)
    said = _said.get(s, {}).get((level, name))
    if said:
        return said
    if (level, name) in _OPTIONS:
        try:
            return number(name if s.getsockopt(*_OPTIONS[level, name]) else 0)
        except OSError:
            pass
    if level == SOL_SOCKET and name in (0x1001, 0x1002):   # SO_SNDBUF, SO_RCVBUF
        return number(131072)
    return bytes(16) if level == SOL_SOCKET and name in (0x1005, 0x1006) else number(0)


@libc("getsockopt")
def _getsockopt(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    out, lenp = L.arg(3), L.arg(4)
    try:
        value = _option(L, s, L.iarg(1), L.iarg(2))
    except OSError as e:
        return _fail(L, e)
    n = min(len(value), L.m.u32(lenp)) if lenp else len(value)
    if out and n:
        L.m.write(out, value[:n])
    if lenp:
        L.m.write(lenp, struct.pack("<I", n))
    L.ret(0)


@libc("getpeereid")
def _getpeereid(L):
    s = _sock(L, L.iarg(0))
    if s is None:
        return L.ret(-1)
    from .peers import peer

    try:
        user, group, _pid = peer(s)
    except OSError as e:
        return _fail(L, e)
    L.m.write(L.arg(1), struct.pack("<I", user))
    L.m.write(L.arg(2), struct.pack("<I", group))
    L.ret(0)


def set_nonblocking(L, fd: int, on: bool) -> bool:
    f = L.fds.get(fd)
    if f is not None and isinstance(f.fh, SocketFile):
        f.fh.sock.setblocking(not on)
        return True
    return False


# ======================================================================= name resolution

@libc("getaddrinfo")
def _getaddrinfo(L):
    node = L.s(0).decode() if L.arg(0) else None
    service = L.s(1).decode() if L.arg(1) else None
    fam, typ, flags = AF_UNSPEC, 0, 0
    if L.arg(2):
        flags, fam, typ, _proto = struct.unpack("<iiii", L.m.read(L.arg(2), 16))
    try:
        infos = socket.getaddrinfo(node, service, _host_family(fam) if fam else 0,
                                   socket.SOCK_STREAM if typ == SOCK_STREAM else socket.SOCK_DGRAM if typ == SOCK_DGRAM
                                   else 0, 0, socket.AI_PASSIVE if flags & 1 else 0)
    except socket.gaierror:
        return L.ret(EAI_NONAME)
    except OSError:
        return L.ret(EAI_AGAIN)
    prev = 0
    head = 0
    for hfam, htype, proto, canon, address in infos:
        dfam = _darwin_family(hfam)
        if not dfam:
            continue
        sa = sockaddr_bytes(hfam, address)
        sa_addr = L.malloc_(len(sa))
        L.m.write(sa_addr, sa)
        node_addr = L.malloc_(48)
        L.m.write(node_addr, struct.pack("<iiiiI4xQQQ", 0, dfam, SOCK_STREAM if htype == socket.SOCK_STREAM else
                                         SOCK_DGRAM, proto, len(sa), L.new_cstr(canon.encode()) if canon else 0,
                                         sa_addr, 0))
        if prev:
            L.m.put_u64(prev + 40, node_addr)
        else:
            head = node_addr
        prev = node_addr
    if not head:
        return L.ret(EAI_NONAME)
    L.m.put_u64(L.arg(3), head)
    L.ret(0)


@libc("freeaddrinfo")
def _freeaddrinfo(L):
    pass


@libc("gai_strerror")
def _gai_strerror(L):
    msgs = {EAI_NONAME: b"nodename nor servname provided, or not known", EAI_AGAIN:
            b"temporary failure in name resolution", EAI_FAMILY: b"ai_family not supported"}
    L.ret(L.new_cstr(msgs.get(L.iarg(0), b"unknown getaddrinfo error")))


@libc("getnameinfo")
def _getnameinfo(L):
    try:
        _fam, address = read_sockaddr(L, L.arg(0))
        host, serv = socket.getnameinfo(address[:2], socket.NI_NUMERICHOST | socket.NI_NUMERICSERV
                                        if L.iarg(6) & 0x2 else 0)
    except OSError:
        return L.ret(EAI_NONAME)
    if L.arg(2):
        L.m.write(L.arg(2), host.encode()[:L.arg(3) - 1] + b"\0")
    if L.arg(4):
        L.m.write(L.arg(4), serv.encode()[:L.arg(5) - 1] + b"\0")
    L.ret(0)


@libc("inet_pton")
def _inet_pton(L):
    fam = _host_family(L.iarg(0))
    try:
        L.m.write(L.arg(2), socket.inet_pton(fam, L.s(1).decode()))
        L.ret(1)
    except (OSError, ValueError):
        L.ret(0)


@libc("inet_ntop")
def _inet_ntop(L):
    fam = _host_family(L.iarg(0))
    raw = L.m.read(L.arg(1), 4 if fam == socket.AF_INET else 16)
    text = socket.inet_ntop(fam, raw).encode()
    if len(text) + 1 > L.arg(3):
        L.set_errno(28)
        return L.ret(0)
    L.m.write(L.arg(2), text + b"\0")
    L.ret(L.arg(2))


@libc("inet_addr")
def _inet_addr(L):
    try:
        L.ret(struct.unpack("<I", socket.inet_aton(L.s(0).decode()))[0])
    except OSError:
        L.ret(0xFFFFFFFF)


@libc("inet_ntoa")
def _inet_ntoa(L):
    L.ret(L.new_cstr(socket.inet_ntoa(struct.pack("<I", L.arg(0) & 0xFFFFFFFF)).encode()))


@libc("htons", "ntohs")
def _htons(L):
    L.ret(struct.unpack(">H", struct.pack("<H", L.arg(0) & 0xFFFF))[0])


@libc("htonl", "ntohl")
def _htonl(L):
    L.ret(struct.unpack(">I", struct.pack("<I", L.arg(0) & 0xFFFFFFFF))[0])


@libc("gethostname")
def _gethostname(L):
    name = socket.gethostname().encode()[:L.arg(1) - 1]
    L.m.write(L.arg(0), name + b"\0")
    L.ret(0)


@libc("if_nametoindex")
def _if_nametoindex(L):
    L.ret(0)


@libc("res_9_init", "res_init")
def _res_init(L):
    L.ret(0)

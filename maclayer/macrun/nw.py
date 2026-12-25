"""Network.framework's sockets: the host's part of tools/macrun-swift/overlays/Network/Connection.swift, and the C settings of TLS.

Each socket has a thread that connects and reads; what happens goes into one queue, which the run loop empties into the block the
program's side listens with: (kind, bytes, their number or an error's domain, a number)."""

from __future__ import annotations

import queue
import socket
import ssl
import threading
from typing import List, Optional

from .dispatch import later
from .libsystem import libc
from .objc import Runtime, _R, call_block, host_block, host_class

READY, DATA, END, FAILED, SENT, ACCEPTED, PORT, WAITING = range(1, 9)
CONNECT, LISTEN, SEND, CLOSE, FINISH, ADOPT = range(6)
POSIX, DNS, TLS = range(3)
DARWIN = {"ConnectionRefusedError": 61, "ConnectionResetError": 54, "ConnectionAbortedError": 53, "BrokenPipeError": 32, "TimeoutError": 60,
          "PermissionError": 13, "FileNotFoundError": 2}

for _name in ("OS_sec_object", "OS_sec_protocol_options", "OS_sec_protocol_metadata", "OS_sec_trust"):
    host_class(_name, "NSObject" if _name == "OS_sec_object" else "OS_sec_object")


class Socket:
    def __init__(self, number: int, block: int = 0):
        self.number, self.block, self.sock, self.closed = number, block, None, False
        self.held: list = []                              # what happened before anybody listened
        self.out: "queue.Queue" = queue.Queue()
        self.datagram = self.writes = False


class Net:
    """The sockets of a program."""

    def __init__(self, R: Runtime):
        self.R, self.sockets, self.last = R, {}, 0        # type: Runtime, Dict[int, Socket], int
        self.happened: "queue.Queue" = queue.Queue()
        self.looking = False

    def new(self, block: int = 0) -> Socket:
        self.last += 1
        s = self.sockets[self.last] = Socket(self.last, block)
        if not self.looking:
            self.looking = True
            later(self.R, 0.0, self.look)
        return s

    def say(self, s: Socket, kind: int, data: bytes = b"", count: Optional[int] = None, number: int = 0) -> None:
        self.happened.put((s, kind, data, len(data) if count is None else count, number))

    def look(self) -> None:
        while True:
            try:
                s, kind, data, count, number = self.happened.get_nowait()
            except queue.Empty:
                break
            if callable(kind):
                kind()
            elif s.closed:
                continue
            elif not s.block:
                s.held.append((kind, data, count, number))
            else:
                self.tell(s, kind, data, count, number)
        if self.sockets:
            later(self.R, 0.005 if self.busy() else 0.02, self.look)
        else:
            self.looking = False

    def busy(self) -> bool:
        return not self.happened.empty()

    def tell(self, s: Socket, kind: int, data: bytes, count: int, number: int) -> None:
        L = self.R.m.libc
        at = L.malloc_(len(data) or 1) if data else 0
        if data:
            self.R.m.write(at, data)
        call_block(self.R, s.block, kind, at, count & 0xFFFFFFFFFFFFFFFF, number & 0xFFFFFFFFFFFFFFFF)
        if at:
            L.free_(at)

    def fail(self, s: Socket, e: Exception) -> None:
        if isinstance(e, socket.gaierror):
            return self.say(s, FAILED, count=DNS, number=-65554)       # kDNSServiceErr_NoSuchRecord
        if isinstance(e, ssl.SSLError):
            return self.say(s, FAILED, count=TLS, number=-9807 if isinstance(e, ssl.SSLCertVerificationError) else -9806)
        self.say(s, FAILED, count=POSIX, number=DARWIN.get(type(e).__name__, getattr(e, "errno", None) or 5))


def net(R: Runtime) -> Net:
    if "nw" not in R.data_cells:
        R.data_cells["nw"] = Net(R)
    return R.data_cells["nw"]


def _address(a) -> bytes:
    if isinstance(a, tuple):
        return f"{a[0]}\n{a[1]}".encode()
    return b"unix\n" + (a if isinstance(a, bytes) else str(a or "").encode())


def _connect(n: Net, s: Socket, words: List[str], seconds: int, verify: int) -> None:
    kind, tls, name, any_certificate, host, port = words
    try:
        if host == "unix":
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)          # type: ignore[attr-defined]
            sock.connect(n.R.m.map_path(port))
        elif kind == "udp":
            family, _t, _p, _c, address = socket.getaddrinfo(host, int(port), type=socket.SOCK_DGRAM)[0]
            sock = socket.socket(family, socket.SOCK_DGRAM)
            sock.connect(address)
        else:
            sock = socket.create_connection((host, int(port)), timeout=seconds or 30)
            sock.settimeout(None)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if tls and kind == "tcp":
            context = ssl.create_default_context()
            if any_certificate:
                context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
            sock = context.wrap_socket(sock, server_hostname=name or host)
            if any_certificate and not _program_agrees(n, s, verify, sock.getpeercert(True) or b""):
                sock.close()
                raise ssl.SSLCertVerificationError("the program refused the certificate")
    except Exception as e:  # noqa: BLE001 - the program hears of it
        return n.fail(s, e)
    s.sock = sock
    if s.closed:
        return sock.close()
    _run(n, s)


def _program_agrees(n: Net, s: Socket, verify: int, der: bytes) -> bool:
    """Ask the program's block about a certificate, on the run loop."""
    from .certificates import Trust, new_certificate

    answer: "queue.Queue" = queue.Queue()

    def ask():
        R = n.R
        cert = new_certificate(R, der)
        trust = R.alloc(R.host("__SecTrust"))
        R.state[trust] = Trust([cert] if cert else [])
        call_block(R, verify, R.alloc(R.host("OS_sec_protocol_metadata")), trust, host_block(R, lambda L: answer.put(bool(L.arg(1) & 0xFF))))
    if not verify:
        return False
    n.happened.put((s, ask, b"", 0, 0))
    try:
        return answer.get(timeout=60)
    except queue.Empty:
        return False


def _run(n: Net, s: Socket) -> None:
    """A connected socket: ready, then its reading here and its writing in another thread."""
    sock = s.sock
    try:
        n.say(s, READY, _address(sock.getsockname()))
    except OSError as e:
        return n.fail(s, e)

    def write():
        while True:
            item = s.out.get()
            if item is None:                              # closed: what was sent before has gone out
                return _shut(sock)
            number, data = item
            try:
                if data is None:
                    sock.shutdown(socket.SHUT_WR)
                    continue
                sock.send(data) if s.datagram else sock.sendall(data)
                n.say(s, SENT, count=0, number=number)
            except OSError as e:
                if number:
                    n.say(s, SENT, count=DARWIN.get(type(e).__name__, e.errno or 32), number=number)
    s.writes = True
    threading.Thread(target=write, daemon=True).start()
    while not s.closed:
        try:
            data = sock.recv(65536)
        except OSError as e:
            if not s.closed:
                n.fail(s, e)
            return
        if not data and not s.datagram:
            return n.say(s, END)
        n.say(s, DATA, data)


def _shut(sock) -> None:
    """Close, so that a thread reading from it wakes."""
    for f in (lambda: sock.shutdown(socket.SHUT_RDWR), sock.close):
        try:
            f()
        except OSError:
            pass


def _listen(n: Net, s: Socket, words: List[str]) -> None:
    kind, tls, _name, _any, host, port = words
    try:
        if tls:
            raise OSError(102, "a listener with a certificate of its own")
        if host == "unix":
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)          # type: ignore[attr-defined]
            sock.bind(n.R.m.map_path(port))
        elif host:
            family, _t, _p, _c, address = socket.getaddrinfo(host, int(port), type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)[0]
            sock = socket.socket(family, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(address)
        else:
            sock = socket.create_server(("", int(port)), family=socket.AF_INET)
        if kind == "udp":
            raise OSError(102, "a listener for datagrams")
        sock.listen(64)
    except OSError as e:
        e = OSError(48, "in use") if e.errno in (98, 48, 10048) else e
        n.say(s, FAILED, count=POSIX, number=DARWIN.get(type(e).__name__, e.errno or 5))
        return
    s.sock = sock
    where = sock.getsockname()
    n.say(s, PORT, number=where[1] if isinstance(where, tuple) else 0)
    while not s.closed:
        try:
            peer, address = sock.accept()
        except OSError:
            return

        def accepted(peer=peer, address=address):
            c = n.new()
            c.sock = peer
            threading.Thread(target=_run, args=(n, c), daemon=True).start()
            n.tell(s, ACCEPTED, _address(address), len(_address(address)), c.number)
        n.happened.put((s, accepted, b"", 0, 0))


@libc("maclayer_nw")
def _nw(L):
    R = _R(L)
    n, op, s = net(R), L.arg(0), net(R).sockets.get(L.arg(1))
    if op in (CONNECT, LISTEN):
        words = L.m.read(L.arg(2), L.arg(3)).decode("utf-8", "replace").split("\n")
        seconds, verify = L.arg(4), 0
        options = R.data_cells.pop("tls-now", 0)
        if options:
            verify = R.state.get(options, {}).get("verify", 0)
        s = n.new(R.send(L.arg(5), "copy"))
        s.datagram = words[0] == "udp"
        threading.Thread(target=_connect if op == CONNECT else _listen, args=(n, s, words, seconds, verify) if op == CONNECT else (n, s, words),
                         daemon=True).start()
        return L.ret(s.number)
    if s is None:
        return L.ret(0)
    if op == SEND:
        s.out.put((L.arg(4), L.m.read(L.arg(2), L.arg(3)) if L.arg(3) else b""))
    elif op == FINISH:
        s.out.put((0, None))
    elif op == CLOSE:
        s.closed = True
        n.sockets.pop(s.number, None)
        s.out.put(None)
        if s.sock is not None and not s.writes:
            _shut(s.sock)
    elif op == ADOPT:
        s.block = R.send(L.arg(5), "copy")
        held, s.held = s.held, []
        for kind, data, count, number in held:
            n.say(s, kind, data, count, number)
    L.ret(0)


# ======================================================================= the C settings of TLS

def _options(L) -> dict:
    return _R(L).state.setdefault(L.arg(0), {})


@libc("sec_protocol_options_set_tls_server_name")
def _server_name(L):
    _options(L)["name"] = L.new_cstr(L.m.cstr(L.arg(1)))


@libc("sec_protocol_options_set_verify_block")
def _verify_block(L):
    _options(L)["verify"] = _R(L).send(L.arg(1), "copy") if L.arg(1) else 0


@libc("sec_protocol_options_add_tls_application_protocol", "sec_protocol_options_set_min_tls_protocol_version",
      "sec_protocol_options_set_max_tls_protocol_version", "sec_protocol_options_set_peer_authentication_required",
      "sec_protocol_options_set_local_identity", "sec_protocol_options_set_challenge_block", "sec_protocol_options_set_tls_resumption_enabled")
def _other_option(L):
    pass


@libc("sec_trust_copy_ref", "sec_trust_create")
def _trust(L):
    L.ret(L.arg(0))


@libc("maclayer_tls_options")
def _asked(L):
    """What Connection.swift asks of the settings: 0 the server's name, 1 whether the program checks certificates itself."""
    st = _options(L)
    if L.arg(1) == 1:
        if st.get("verify"):
            _R(L).data_cells["tls-now"] = L.arg(0)
        return L.ret(st.get("verify", 0))
    L.ret(st.get("name", 0))

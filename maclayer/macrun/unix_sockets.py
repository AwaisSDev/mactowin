"""Unix-domain sockets, for programs that talk to one another on this computer through a name in the file system.

Where the host has them, they are its own (Native). On Windows, where Python has none, they are loopback connections underneath. The file that stands for
the socket holds the port and a secret, and only its owner can read it: whoever connects sends the secret
first, so that being able to open the file is still what it takes to connect."""

from __future__ import annotations

import errno
import hmac
import json
import os
import secrets
import socket
import struct
from typing import List, Optional

MARK, SECRET = b"maclayer socket ", 16
NATIVE = hasattr(socket, "AF_UNIX") and os.name != "nt" and os.environ.get("MACLAYER_UNIX_SOCKETS") != "loopback"


def stands_for_socket(path: str, size: int) -> bool:
    """Is this small file the name of one of ours?"""
    if NATIVE or size != len(MARK) + 2 + SECRET:
        return False
    try:
        with open(path, "rb") as f:
            return f.read(len(MARK)) == MARK
    except OSError:
        return False


def new_socket(kind: int = socket.SOCK_STREAM):
    """One without a name yet."""
    return Native(socket.AF_UNIX, kind) if NATIVE else UnixSocket()


class Native(socket.socket):
    """The host's. A name may be longer than its addresses have room for: then it goes through the folder's descriptor."""

    def _near(self, path: str, then):
        if len(os.fsencode(path)) < 104 or not os.path.isdir("/proc/self/fd"):
            return then(path)
        folder = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
        try:
            return then(f"/proc/self/fd/{folder}/{os.path.basename(path)}")
        finally:
            os.close(folder)

    def bind(self, path) -> None:
        self._near(path, super().bind)
        self._path = path

    def connect_ex(self, path) -> int:
        try:
            return self._near(path, super().connect_ex)
        except OSError as e:
            return e.errno or errno.ENOENT

    def accept(self):
        fd, _address = self._accept()                     # type: ignore[attr-defined]
        return Native(self.family, self.type, fileno=fd), ""


HEAD = struct.Struct("<4sIII")                            # a mark, the length of the data, the sender's process, the length of the files


class UnixSocket:
    """Behaves like a socket.socket whose addresses are paths. What is sent goes in parcels, each with the data and what is said
    of the open files that come with it."""

    family, type = -1, socket.SOCK_STREAM

    def __init__(self, sock: Optional[socket.socket] = None, path: str = "", peer: str = "", peer_pid: int = 0):
        self.sock = sock or socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.path, self.peer, self.secret, self.peer_pid = path, peer, b"", peer_pid
        self.listening = False
        self.raw = bytearray()                            # arrived, not a whole parcel yet
        self.parcels: List[list] = []                     # [data, descriptions of files]
        self.over = False

    def __getattr__(self, name):
        return getattr(self.sock, name)                   # setblocking, fileno, shutdown, close...

    # ---------------------------------------------------------------- to another process and back
    def state(self) -> dict:
        return {"path": self.path, "peer": self.peer, "pid": self.peer_pid, "secret": self.secret.hex(), "listening": self.listening,
                "raw": self.raw.hex(), "parcels": [[bytes(d).hex(), f] for d, f in self.parcels]}

    @classmethod
    def again(cls, sock: socket.socket, state: dict) -> "UnixSocket":
        s = cls(sock, state["path"], state["peer"], state["pid"])
        s.secret, s.listening, s.raw = bytes.fromhex(state["secret"]), state["listening"], bytearray.fromhex(state["raw"])
        s.parcels = [[bytes.fromhex(d), f] for d, f in state["parcels"]]
        return s

    # ---------------------------------------------------------------- connections
    def bind(self, path: str) -> None:
        if os.path.lexists(path):
            raise OSError(errno.EADDRINUSE, "Address already in use", path)
        self.sock.bind(("127.0.0.1", 0))
        self.secret, self.path = secrets.token_bytes(SECRET), path
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(MARK + struct.pack("<H", self.sock.getsockname()[1]) + self.secret)

    def listen(self, n: int) -> None:
        self.listening = True
        self.sock.listen(n)

    def connect_ex(self, path: str) -> int:
        try:
            with open(path, "rb") as f:
                head = f.read(len(MARK) + 2 + SECRET + 1)
        except OSError as e:
            return e.errno or errno.ENOENT
        if not head.startswith(MARK) or len(head) != len(MARK) + 2 + SECRET:
            return errno.ECONNREFUSED                     # (some other file)
        waits = self.sock.gettimeout()
        self.sock.settimeout(2.0)                         # it is this computer: no need to go on without waiting
        try:
            self.sock.connect(("127.0.0.1", struct.unpack("<H", head[len(MARK):len(MARK) + 2])[0]))
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.sock.sendall(head[len(MARK) + 2:] + struct.pack("<I", os.getpid()))
        except OSError:
            return errno.ECONNREFUSED                     # nobody listens any more
        finally:
            self.sock.settimeout(waits)
        self.peer = path
        return 0

    def accept(self):
        while True:
            conn, _address = self.sock.accept()
            conn.settimeout(1.0)
            said = b""
            try:
                while len(said) < SECRET + 4:
                    more = conn.recv(SECRET + 4 - len(said))
                    if not more:
                        break
                    said += more
            except OSError:
                pass
            if len(said) == SECRET + 4 and hmac.compare_digest(said[:SECRET], self.secret):
                conn.settimeout(None)
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                new = UnixSocket(conn, path=self.path, peer_pid=struct.unpack("<I", said[SECRET:])[0])
                new.send(b"")                             # (says which process this is)
                return new, ""
            conn.close()                                  # it does not know the secret: not one of ours

    # ---------------------------------------------------------------- parcels
    def send(self, data: bytes, files: Optional[list] = None) -> int:
        told = json.dumps(files).encode() if files else b""
        waits = self.sock.gettimeout()
        self.sock.settimeout(10.0 if waits is not None else None)          # (half a parcel would be no use to anyone)
        try:
            self.sock.sendall(HEAD.pack(b"mtw1", len(data), os.getpid(), len(told)) + told + bytes(data))
        finally:
            self.sock.settimeout(waits)
        return len(data)

    def sendall(self, data: bytes) -> None:
        self.send(data)

    def _arrived(self, data: bytes) -> None:
        if not data:
            self.over = True
        self.raw += data
        while len(self.raw) >= HEAD.size:
            mark, size, pid, told = HEAD.unpack_from(self.raw)
            if mark != b"mtw1":
                raise OSError(errno.ECONNRESET, "Connection reset by peer")
            end = HEAD.size + told + size
            if len(self.raw) < end:
                return
            files = json.loads(bytes(self.raw[HEAD.size:HEAD.size + told])) if told else []
            data, self.peer_pid = bytes(self.raw[HEAD.size + told:end]), pid
            del self.raw[:end]
            if data or files:
                if self.parcels and not files and not self.parcels[-1][1]:
                    self.parcels[-1][0] += data
                else:
                    self.parcels.append([data, files])

    def pending(self) -> Optional[int]:
        """How much there is to read without waiting (0: the end); None: nothing."""
        import select

        try:
            if self.listening:
                return 1 if select.select([self.sock.fileno()], [], [], 0)[0] else None
            while not self.over and select.select([self.sock.fileno()], [], [], 0)[0]:
                waits = self.sock.gettimeout()
                self.sock.settimeout(0)
                try:
                    self._arrived(self.sock.recv(1 << 16))
                finally:
                    self.sock.settimeout(waits)
        except BlockingIOError:
            pass
        except (OSError, ValueError):
            self.over = True
        return sum(len(d) for d, _f in self.parcels) if self.parcels else 0 if self.over else None

    def recv_files(self, n: int, flags: int = 0) -> tuple:
        """(data, descriptions of the files that came with it): what was sent together stays apart from the rest."""
        while not self.parcels and not self.over:
            self._arrived(self.sock.recv(1 << 16))        # (waits, or raises, as the socket is set to)
        if not self.parcels:
            return b"", []
        first = self.parcels[0]
        data, files = bytes(first[0][:n]), first[1]
        if not flags & socket.MSG_PEEK:
            first[0], first[1] = first[0][n:], []
            if not first[0]:
                self.parcels.pop(0)
        return data, files

    def recv(self, n: int, flags: int = 0) -> bytes:
        return self.recv_files(n, flags)[0]

    def recvfrom(self, n: int, flags: int = 0) -> tuple:
        return self.recv(n, flags), ""

    def who(self) -> int:
        """The other end's process."""
        waits = self.sock.gettimeout()
        self.sock.settimeout(2.0)
        try:
            while not self.peer_pid and not self.over:
                self._arrived(self.sock.recv(1 << 16))
        except OSError:
            pass
        finally:
            self.sock.settimeout(waits)
        return self.peer_pid

    def getsockname(self) -> str:
        return self.path

    def getpeername(self) -> str:
        self.sock.getpeername()
        return self.peer

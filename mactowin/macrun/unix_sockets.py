"""Unix-domain sockets, for programs that talk to one another on this computer through a name in the file system.

Where the host has them, they are its own (Native). On Windows, where Python has none, they are loopback connections underneath. The file that stands for
the socket holds the port and a secret, and only its owner can read it: whoever connects sends the secret
first, so that being able to open the file is still what it takes to connect."""

from __future__ import annotations

import errno
import hmac
import os
import secrets
import socket
import struct
from typing import Optional

MARK, SECRET = b"mactowin socket ", 16
NATIVE = hasattr(socket, "AF_UNIX") and os.name != "nt" and os.environ.get("MACTOWIN_UNIX_SOCKETS") != "loopback"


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


class UnixSocket:
    """Behaves like a socket.socket whose addresses are paths."""

    family, type = -1, socket.SOCK_STREAM

    def __init__(self, sock: Optional[socket.socket] = None, path: str = "", peer: str = ""):
        self.sock = sock or socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.path, self.peer, self.secret = path, peer, b""

    def __getattr__(self, name):
        return getattr(self.sock, name)                   # recv, send, sendall, setblocking, fileno, close...

    def bind(self, path: str) -> None:
        if os.path.lexists(path):
            raise OSError(errno.EADDRINUSE, "Address already in use", path)
        self.sock.bind(("127.0.0.1", 0))
        self.secret, self.path = secrets.token_bytes(SECRET), path
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(MARK + struct.pack("<H", self.sock.getsockname()[1]) + self.secret)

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
            self.sock.sendall(head[len(MARK) + 2:])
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
                while len(said) < SECRET:
                    more = conn.recv(SECRET - len(said))
                    if not more:
                        break
                    said += more
            except OSError:
                pass
            if hmac.compare_digest(said, self.secret):
                conn.settimeout(None)
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                return UnixSocket(conn, path=self.path), ""
            conn.close()                                  # it does not know the secret: not one of ours

    def getsockname(self) -> str:
        return self.path

    def getpeername(self) -> str:
        self.sock.getpeername()
        return self.peer

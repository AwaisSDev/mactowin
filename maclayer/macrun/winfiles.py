"""Open files that go from one program to another on Windows, where they are handles: to a program that is started, or through a socket to
one that runs. Each is described in a few words, with its handles, and put together again on the other side."""

from __future__ import annotations

import base64
import json
import os
import socket
from typing import List, Optional

from .conpty import Master, Slave, duplicate
from .libsystem import GuestFile
from .net import SocketFile
from .unix_sockets import UnixSocket

HANDLES = ("handle", "read", "write", "signal")


def describe(f) -> Optional[dict]:
    """None: it cannot go anywhere (a terminal's slave does as the console of a new program)."""
    import msvcrt

    fh = f.fh
    if isinstance(fh, Slave) or fh is None:
        return None
    if isinstance(fh, Master):
        return {"kind": "terminal", **dict(zip(("read", "write", "signal"), fh.handles)), "size": fh.size, "name": fh.tty}
    if isinstance(fh, SocketFile):
        if isinstance(fh.sock, UnixSocket):
            return {"kind": "unix", "handle": fh.sock.fileno(), **fh.sock.state()}
        return {"kind": "socket", "handle": fh.sock.fileno()}
    try:
        fh.flush()
        handle = msvcrt.get_osfhandle(fh.fileno())            # type: ignore[attr-defined]
    except (OSError, ValueError, AttributeError):
        return None
    return {"kind": "file", "handle": handle, "way": ("r" if f.readable else "") + ("w" if f.writable else ""),
            "stream": bool(getattr(f, "stream", False)), "name": str(getattr(f, "name", "") or "")}


def handles(d: dict) -> List[int]:
    return [d[k] for k in HANDLES if k in d]


def for_process(d: dict, pid: int) -> dict:
    """The same with handles that are the other process's own."""
    from .conpty import _kernel

    k = _kernel()
    out = dict(d)
    if d["kind"] in ("unix", "socket"):
        shared = socket.socket(fileno=d["handle"])
        try:
            out["shared"] = base64.b64encode(shared.share(pid)).decode()          # type: ignore[attr-defined]
        finally:
            shared.detach()
        out.pop("handle")
        return out
    other = k.OpenProcess(0x40, False, pid)                   # PROCESS_DUP_HANDLE
    if not other:
        raise OSError(1, "Operation not permitted")
    try:
        for key in HANDLES:
            if key in d:
                out[key] = duplicate(d[key], other)
    finally:
        k.CloseHandle(other)
    return out


def together(d: dict, n: int = -1) -> GuestFile:
    import msvcrt

    if d["kind"] == "terminal":
        f = GuestFile(Master(d["read"], d["write"], d["signal"], d["size"], d["name"]), "/dev/ptmx", True, True, n)
        f.stream = True
        return f
    if d["kind"] in ("unix", "socket"):
        sock = socket.fromshare(base64.b64decode(d["shared"])) if "shared" in d else socket.socket(fileno=d["handle"])    # type: ignore
        sock = UnixSocket.again(sock, d) if d["kind"] == "unix" else sock
        f = GuestFile(SocketFile(sock), "<socket>", True, True, n)
        f.stream = True
        return f
    way = d["way"]
    fd = msvcrt.open_osfhandle(d["handle"], os.O_RDONLY if way == "r" else os.O_WRONLY if way == "w" else os.O_RDWR)       # type: ignore
    f = GuestFile(os.fdopen(fd, {"r": "rb", "w": "wb"}.get(way, "r+b"), 0), d["name"] or f"/dev/fd/{n}", "r" in way, "w" in way, n)
    f.stream = d["stream"]
    return f


def pack(d: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(d).encode()).decode()


def unpack(text: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(text))

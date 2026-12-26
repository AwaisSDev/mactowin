"""Who is at the other end of a connection between two programs of this computer: programs ask before they do what they are told."""

from __future__ import annotations

import os
import socket
import struct
import sys
from typing import Optional, Tuple

from .modes import GROUP, USER

NOBODY = 0xFFFFFFFE


def peer(sock) -> Tuple[int, int, int]:
    """(user, group, process) as the program sees them. Somebody who cannot be known for certain is nobody."""
    if os.name == "nt":
        return _windows(sock)
    if sys.platform.startswith("linux") and getattr(sock, "family", None) == getattr(socket, "AF_UNIX", 1):
        pid, user, group = struct.unpack("<iII", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        return USER if user == os.getuid() else user, GROUP if group == os.getgid() else group, pid
    if sys.platform == "darwin" and getattr(sock, "family", None) == socket.AF_UNIX:
        _version, user, _n, group = struct.unpack_from("<IIh2xI", sock.getsockopt(0, 1, 76))
        return USER if user == os.getuid() else user, GROUP if group == os.getgid() else group, struct.unpack("<i", sock.getsockopt(0, 2, 4))[0]
    if hasattr(sock, "pending"):
        sock.pending()
    return USER, GROUP, getattr(sock, "peer_pid", 0)          # (a connection by unix_sockets.py: the other end knew the secret)


def _windows(sock) -> Tuple[int, int, int]:
    if hasattr(sock, "pending"):
        sock.pending()                                     # (what has arrived says which process it is from)
    pid = _process_at_other_end(sock)
    if pid is None:                                       # (Windows would not tell: the secret has to do)
        return USER, GROUP, getattr(sock, "peer_pid", 0)
    return (USER, GROUP, pid) if pid and (pid == os.getpid() or _user_of(pid) == _user_of(os.getpid()) is not None) else (NOBODY, NOBODY, pid)


def _process_at_other_end(sock) -> Optional[int]:
    """From the system's table of connections, for one within this computer. 0: it is not there any more."""
    import ctypes

    mine, theirs = sock.sock.getsockname() if hasattr(sock, "sock") else sock.getsockname(), \
        sock.sock.getpeername() if hasattr(sock, "sock") else sock.getpeername()
    size = ctypes.c_uint32(0)
    try:
        ask = ctypes.windll.iphlpapi.GetExtendedTcpTable   # type: ignore[attr-defined]
        for _ in range(5):                                 # (it may grow between two questions)
            room = ctypes.create_string_buffer(size.value + 4096)
            size.value = len(room)
            code = ask(room, ctypes.byref(size), False, 2, 5, 0)          # AF_INET, TCP_TABLE_OWNER_PID_ALL
            if code == 0:
                break
            if code != 122:                                # ERROR_INSUFFICIENT_BUFFER
                return None
        else:
            return None
    except (AttributeError, OSError):
        return None
    for i in range(struct.unpack_from("<I", room)[0]):     # its end of the connection: ours, the other way round
        _state, at, port, _to, to_port, pid = struct.unpack_from("<I4sI4sII", room, 4 + 24 * i)
        if socket.ntohs(port & 0xFFFF) == theirs[1] and socket.ntohs(to_port & 0xFFFF) == mine[1] and at == socket.inet_aton(theirs[0]):
            return pid or None                             # (Wine has the connection in its table, but not whose it is)
    return 0


def _user_of(pid: int) -> Optional[bytes]:
    """A process' user, as Windows numbers them (a SID)."""
    import ctypes
    from ctypes import wintypes as W

    k32, advapi = ctypes.windll.kernel32, ctypes.windll.advapi32         # type: ignore[attr-defined]
    k32.OpenProcess.restype, k32.OpenProcess.argtypes = W.HANDLE, (W.DWORD, W.BOOL, W.DWORD)
    k32.CloseHandle.argtypes = (W.HANDLE,)
    advapi.OpenProcessToken.argtypes = (W.HANDLE, W.DWORD, ctypes.POINTER(W.HANDLE))
    advapi.GetTokenInformation.argtypes = (W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD))
    advapi.GetLengthSid.argtypes = (ctypes.c_void_p,)
    process = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return None
    token = W.HANDLE()
    try:
        if not advapi.OpenProcessToken(process, 8, ctypes.byref(token)):                  # TOKEN_QUERY
            return None
        try:
            room, size = ctypes.create_string_buffer(256), W.DWORD()
            if not advapi.GetTokenInformation(token, 1, room, 256, ctypes.byref(size)):     # TokenUser: a pointer to the SID
                return None
            sid = ctypes.c_void_p.from_buffer(room).value
            return ctypes.string_at(sid, advapi.GetLengthSid(sid))
        finally:
            k32.CloseHandle(token)
    finally:
        k32.CloseHandle(process)

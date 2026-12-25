"""open's flags and flock on the host: Unix has the same calls; on Windows they are LockFileEx's, on bytes no file reaches (locks
there would otherwise keep others from reading)."""

from __future__ import annotations

import errno
import os
import time

from .libsystem import EBADF, libc

SHARED, EXCLUSIVE, NO_WAIT, UNLOCK = 1, 2, 4, 8
WOULD_BLOCK = 35                                           # EWOULDBLOCK

_FLAGS = ((0x8, "O_APPEND"), (0x200, "O_CREAT"), (0x400, "O_TRUNC"), (0x800, "O_EXCL"), (0x100, "O_NOFOLLOW"), (0x100000, "O_DIRECTORY"),
          (0x4, "O_NONBLOCK"))


def open_file(path: str, flags: int, permissions: int):
    """A file as open(2) of macOS opens it: (an unbuffered file object, whether it is one that is read as things come in)."""
    import stat

    host = (os.O_RDONLY, os.O_WRONLY, os.O_RDWR, os.O_RDWR)[flags & 3] | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0) \
        | getattr(os, "O_CLOEXEC", 0)
    for bit, name in _FLAGS:
        if flags & bit:
            host |= getattr(os, name, 0)
    if flags & 0x100 and not hasattr(os, "O_NOFOLLOW") and os.path.islink(path):
        raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), path)
    fd = os.open(path, host, permissions & 0o7777)
    kind = stat.S_IFMT(os.fstat(fd).st_mode)
    waits = kind in (stat.S_IFIFO, stat.S_IFCHR)
    if flags & 4 and not waits and hasattr(os, "set_blocking"):
        os.set_blocking(fd, True)                          # (it says nothing about files, but Python would mind)
    mode = "rb" if flags & 3 == 0 else ("ab" if flags & 8 else "wb") if flags & 3 == 1 else "a+b" if flags & 8 else "r+b"
    fh = os.fdopen(fd, mode, 0)
    if flags & 0x30:
        try:
            lock(fh, (EXCLUSIVE if flags & 0x20 else SHARED) | (NO_WAIT if flags & 4 else 0))
        except OSError:
            fh.close()
            raise
    return fh, waits


def lock(fh, how: int) -> None:
    """Raises BlockingIOError if somebody else has it and NO_WAIT says so."""
    if os.name != "nt":
        import fcntl

        fcntl.flock(fh.fileno(), how)
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes as W

    class Overlapped(ctypes.Structure):
        _fields_ = [("a", ctypes.c_void_p), ("b", ctypes.c_void_p), ("low", W.DWORD), ("high", W.DWORD), ("event", W.HANDLE)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = W.HANDLE(msvcrt.get_osfhandle(fh.fileno()))
    at = Overlapped(low=0, high=0x7FFFFFFF)
    kernel.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(at))      # (another lock takes the place of the one there is)
    if how & UNLOCK:
        return
    if not kernel.LockFileEx(handle, (2 if how & EXCLUSIVE else 0) | (1 if how & NO_WAIT else 0), 0, 1, 0, ctypes.byref(at)):
        code = ctypes.get_last_error()
        if code in (33, 997):
            raise BlockingIOError(errno.EWOULDBLOCK, "Resource temporarily unavailable")
        raise OSError(errno.EIO, "Input/output error")


@libc("flock", "flock$NOCANCEL")
def _flock(L):
    f, how = L.fds.get(L.iarg(0)), L.iarg(1)
    if f is None or f.fh is None:
        L.set_errno(EBADF)
        return L.ret(-1)
    try:
        # other threads of the program may be what lets go of it: never wait here for long
        lock(f.fh, how | (NO_WAIT if not how & UNLOCK else 0))
    except (BlockingIOError, PermissionError):
        if not how & NO_WAIT:
            if L.m.sched.alive > 1:
                return L.m.sched.block(time.time() + 0.01)       # (the call is made again)
            lock(f.fh, how)
            return L.ret(0)
        L.set_errno(WOULD_BLOCK)
        return L.ret(-1)
    except (OSError, ValueError, AttributeError):
        pass                                               # (something that cannot be locked)
    L.ret(0)

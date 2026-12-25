"""open's flags and flock on the host, and files that are renamed or removed while they are open. Unix has the same calls. On Windows
locks are LockFileEx's, on bytes no file reaches (locks there would otherwise keep others from reading), and files are opened so that
they can be renamed and removed meanwhile, as programs of a Mac expect."""

from __future__ import annotations

import errno
import io
import os
import time

from .libsystem import EBADF, libc

SHARED, EXCLUSIVE, NO_WAIT, UNLOCK = 1, 2, 4, 8
WOULD_BLOCK = 35                                           # EWOULDBLOCK

_FLAGS = ((0x8, "O_APPEND"), (0x200, "O_CREAT"), (0x400, "O_TRUNC"), (0x800, "O_EXCL"), (0x100, "O_NOFOLLOW"), (0x100000, "O_DIRECTORY"),
          (0x4, "O_NONBLOCK"))


def share_open(path: str, flags: int, permissions: int = 0o666) -> int:
    """os.open that lets others, and this program, rename and remove the file while it is open."""
    if os.name != "nt" or os.path.isdir(path) or path.upper() in ("NUL", "CON", "CONIN$", "CONOUT$"):
        return os.open(path, flags, permissions)
    import ctypes
    import msvcrt

    create, there = ctypes.windll.kernel32.CreateFileW, os.path.exists(path)     # type: ignore[attr-defined]
    create.restype, create.argtypes = ctypes.c_void_p, (ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                                                        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p)
    way = {os.O_RDONLY: 0x80000000, os.O_WRONLY: 0x40000000}.get(flags & 3, 0xC0000000)
    how = (1 if flags & os.O_EXCL else 4) if flags & os.O_CREAT else 3           # CREATE_NEW, OPEN_ALWAYS, OPEN_EXISTING
    handle = create(os.path.abspath(path), way, 7, None, how, 0x80 if there or permissions & 0o200 else 1, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        raise ctypes.WinError()                                                  # type: ignore[attr-defined]
    fd = msvcrt.open_osfhandle(handle, flags & (os.O_APPEND | 3) | os.O_BINARY | os.O_NOINHERIT)      # type: ignore[attr-defined]
    if flags & os.O_TRUNC and flags & 3:
        os.ftruncate(fd, 0)
    return fd


def _aside(path: str) -> str:
    return os.path.join(os.path.dirname(path), f".maclayer-{os.getpid()}-{time.monotonic_ns():x}")


def remove_file(path: str) -> None:
    """os.remove; the name is free at once, even if the file is still open (Windows would keep it until it is closed)."""
    if os.name == "nt" and os.path.isfile(path) and not os.path.islink(path):
        aside = _aside(path)
        try:
            os.rename(path, aside)
        except OSError:
            aside = path                                                         # (another program holds it: say what remove says)
        try:
            if not os.access(aside, os.W_OK):
                os.chmod(aside, 0o600)                                           # (a Mac asks the folder, not the file)
            os.remove(aside)
        except OSError:
            if aside != path:
                os.rename(aside, path)
            raise
        return
    os.remove(path)


def replace_file(old: str, new: str) -> None:
    """os.replace, also onto a file that is open."""
    try:
        os.replace(old, new)
    except PermissionError:
        if os.name != "nt" or not os.path.isfile(new):
            raise
        aside = _aside(new)
        os.rename(new, aside)
        try:
            os.replace(old, new)
        except OSError:
            os.rename(aside, new)
            raise
        remove_file(aside)


class Device(io.RawIOBase):
    """/dev/zero, /dev/random and /dev/tty, where the host has none."""

    def __init__(self, kind: str):
        self.kind = kind
        self.ends = [open("CONIN$", "rb", 0), open("CONOUT$", "wb", 0)] if kind == "tty" else []
        self.null = os.open(os.devnull, os.O_RDWR)        # (something to be known by)

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return True

    def read(self, n: int = -1) -> bytes:
        n = 65536 if n < 0 else n
        return self.ends[0].read(n) if self.ends else bytes(n) if self.kind == "zero" else os.urandom(n)

    read1 = read

    def write(self, data) -> int:
        return self.ends[1].write(data) if self.ends else len(data)

    def isatty(self) -> bool:
        return bool(self.ends)

    def fileno(self) -> int:
        return self.ends[0].fileno() if self.ends else self.null

    def close(self) -> None:
        if not self.closed:
            super().close()
            os.close(self.null)
            for end in self.ends:
                end.close()


def device(path: str):
    """On Windows: what stands for a file in /dev, or None."""
    name = path[5:] if os.name == "nt" and path.startswith("/dev/") else ""
    if name == "null":
        return open(os.devnull, "r+b", 0)
    if name in ("zero", "random", "urandom", "tty"):
        return Device("random" if name == "urandom" else name)
    return None


def open_file(path: str, flags: int, permissions: int):
    """A file as open(2) of macOS opens it: (an unbuffered file object, whether it is one that is read as things come in)."""
    import stat

    special = device(path)
    if special is not None:
        return special, False
    host = (os.O_RDONLY, os.O_WRONLY, os.O_RDWR, os.O_RDWR)[flags & 3] | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0) \
        | getattr(os, "O_CLOEXEC", 0)
    for bit, name in _FLAGS:
        if flags & bit:
            host |= getattr(os, name, 0)
    if flags & 0x100 and not hasattr(os, "O_NOFOLLOW") and os.path.islink(path):
        raise OSError(errno.ELOOP, os.strerror(errno.ELOOP), path)
    if os.name == "nt" and flags & 0x33 == 0x20:
        try:                                               # (a lock nobody shares may want a file that can be written)
            fd = share_open(path, host & ~3 | os.O_RDWR, permissions & 0o7777)
        except PermissionError:
            fd = share_open(path, host, permissions & 0o7777)
    else:
        fd = share_open(path, host, permissions & 0o7777)
    kind = stat.S_IFMT(os.fstat(fd).st_mode)
    waits = kind in (stat.S_IFIFO, stat.S_IFCHR)
    if flags & 4 and not waits and os.name != "nt":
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

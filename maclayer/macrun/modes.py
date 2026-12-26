"""Whose a file is, who may do what with it, and when it was changed.

A Mac program sees its user as number 501, and what the user of this computer has belongs to them. Windows only knows files that are
read-only: the permissions a program gives a file are kept in a stream beside its content (as extended attributes are), so that
`chmod 600` and `chmod +x` are still so when another program looks. A file nobody has said anything about can be read by all."""

from __future__ import annotations

import os
import stat
import struct
import time
from typing import Dict, Optional, Tuple

from .libsystem import libc
from .unix_sockets import stands_for_socket

USER, GROUP = 501, 20
STREAM = ":maclayer.mode"
_known: Dict[str, int] = {}                               # where a disk has no streams: for as long as the program runs
_mask = [0o022]
NOW, OMIT = -1, -2                                        # instead of nanoseconds
AT_NOFOLLOW = 0x20


# ======================================================================= permissions and owners
def _kept(path: str) -> Optional[int]:
    try:
        with open(path + STREAM, "rb") as f:
            return int(f.read(8), 8)
    except (OSError, ValueError):
        return _known.get(os.path.normcase(os.path.abspath(path))) if _known else None


def seen(st: os.stat_result, path: str = "") -> Tuple[int, int, int]:
    """(mode, user, group) as a program for macOS sees them."""
    mode = st.st_mode & 0xFFFF
    if stat.S_ISREG(mode) and path and stands_for_socket(path, st.st_size):
        mode = stat.S_IFSOCK | mode & 0o7777
    if os.name != "nt":
        return mode, USER if st.st_uid == os.getuid() else st.st_uid, GROUP if st.st_gid == os.getgid() else st.st_gid
    kind = stat.S_IFMT(mode)
    if kind in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFSOCK):
        bits = _kept(path) if path else None
        if bits is None:
            bits = 0o755 if kind == stat.S_IFDIR or mode & 0o100 else 0o644
            if kind != stat.S_IFDIR and not mode & 0o200:
                bits &= ~0o222
        mode = kind | bits
    elif kind == stat.S_IFLNK:
        mode = kind | 0o755
    return mode, USER, GROUP


def change(path: str, mode: int, new: bool = False) -> None:
    """chmod. (new: the file was made a moment ago)"""
    mode &= 0o7777
    if os.name != "nt":
        return os.chmod(path, mode)
    st = os.stat(path)
    folder = stat.S_ISDIR(st.st_mode)
    if new and mode == (0o755 if folder else 0o644):
        return
    if not folder and not st.st_mode & 0o200:
        os.chmod(path, 0o600)                              # (else nothing can be put beside it)
    try:
        with open(path + STREAM, "wb") as f:
            f.write(b"%o" % mode)
        if not new:
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    except OSError:
        _known[os.path.normcase(os.path.abspath(path))] = mode
    if not folder and not mode & 0o200:
        os.chmod(path, 0o400)


def masked(mode: int) -> int:
    """What becomes of the permissions wished for a new file (elsewhere the system sees to that)."""
    return mode & 0o7777 & ~_mask[0] if os.name == "nt" else mode & 0o7777


def copy(old: str, new: str) -> None:
    """A copy has its original's permissions (shutil does that elsewhere)."""
    if os.name == "nt":
        bits = _kept(old)
        if bits is not None:
            change(new, bits)


def _answer(L, act) -> None:
    try:
        act()
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    except (AttributeError, NotImplementedError, ValueError):
        pass
    L.ret(0)


def _path_of(L, fd: int) -> str:
    from .posix import fd_path

    path = fd_path(L, fd)
    if not path:
        raise OSError(9 if fd not in L.fds else 22, "no file")
    return path


@libc("chmod")
def _chmod(L):
    _answer(L, lambda: change(L.path(0), L.arg(1) & 0xFFFF))


@libc("fchmod")
def _fchmod(L):
    f = L.fds.get(L.iarg(0))
    if f is not None and f.fh is not None and os.name != "nt":
        return _answer(L, lambda: os.chmod(f.fh.fileno(), L.arg(1) & 0o7777))
    _answer(L, lambda: change(_path_of(L, L.iarg(0)), L.arg(1) & 0xFFFF))


@libc("fchmodat")
def _fchmodat(L):
    from .posix import _at_path

    _answer(L, lambda: change(_at_path(L, 0, 1), L.arg(2) & 0xFFFF))


@libc("umask")
def _umask(L):
    before, _mask[0] = _mask[0], L.arg(0) & 0o777
    if os.name != "nt":
        before = os.umask(_mask[0])
    L.ret(before)


def mask() -> int:
    """For a program's child that runs in its place for a while (forking.py)."""
    if os.name != "nt":
        _mask[0] = os.umask(0o022)
        os.umask(_mask[0])
    return _mask[0]


def set_mask(mask_: int) -> None:
    _mask[0] = mask_
    if os.name != "nt":
        os.umask(mask_)


# ======================================================================= times
def set_times(path: str, read: Optional[int], changed: Optional[int], follow: bool = True, fh=None) -> None:
    """In nanoseconds since 1970; None: as it is."""
    if read is None or changed is None:
        st = os.stat(path) if follow else os.lstat(path)
        read, changed = st.st_atime_ns if read is None else read, st.st_mtime_ns if changed is None else changed
    if os.name == "nt" and fh is not None:                 # (through the open file itself: else closing it sets the time of the last write)
        import ctypes
        import msvcrt

        times = [ctypes.c_uint64(n // 100 + 116444736000000000) for n in (read, changed)]
        if ctypes.windll.kernel32.SetFileTime(ctypes.c_void_p(msvcrt.get_osfhandle(fh.fileno())), None,      # type: ignore[attr-defined]
                                              ctypes.byref(times[0]), ctypes.byref(times[1])):
            return
    if follow or os.utime not in os.supports_follow_symlinks:
        if not follow and os.path.islink(path):
            return
        os.utime(path, ns=(read, changed))
    else:
        os.utime(path, ns=(read, changed), follow_symlinks=False)


def _pair(L, at: int, form: str) -> tuple:
    """Two times in the program's memory (none: now)."""
    now = time.time_ns()
    if not at:
        return now, now
    if form == "utimbuf":
        a, b = struct.unpack("<qq", L.m.read(at, 16))
        return a * 10 ** 9, b * 10 ** 9
    a, x, b, y = struct.unpack("<qi4xqi4x" if form == "timeval" else "<qqqq", L.m.read(at, 32))
    if form == "timeval":
        return a * 10 ** 9 + x * 1000, b * 10 ** 9 + y * 1000
    return tuple(now if n == NOW else None if n == OMIT else s * 10 ** 9 + n for s, n in ((a, x), (b, y)))


@libc("utime", "utimes", "lutimes")
def _utimes(L):
    kind = L.stub_kind
    _answer(L, lambda: set_times(L.path(0), *_pair(L, L.arg(1), "utimbuf" if kind == "utime" else "timeval"), follow=kind != "lutimes"))


@libc("futimes", "futimens")
def _futimes(L):
    f, form = L.fds.get(L.iarg(0)), "timeval" if L.stub_kind == "futimes" else "timespec"
    _answer(L, lambda: set_times(_path_of(L, L.iarg(0)), *_pair(L, L.arg(1), form), fh=f.fh if f is not None else None))


@libc("utimensat")
def _utimensat(L):
    from .posix import _at_path

    _answer(L, lambda: set_times(_at_path(L, 0, 1), *_pair(L, L.arg(2), "timespec"), follow=not L.arg(3) & AT_NOFOLLOW))

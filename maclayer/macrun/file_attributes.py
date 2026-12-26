"""Extended attributes: named values kept with a file. On Windows they are streams of an NTFS file, elsewhere
the system's own (in the "user." name space on Linux). And copyfile()."""

from __future__ import annotations

import errno
import os
import shutil
import sys
import urllib.parse
from typing import List

from . import modes
from .libsystem import libc

NOFOLLOW, CREATE, REPLACE = 1, 2, 4                       # xattr options
ENOATTR, ERANGE, ENOENT, EEXIST, EPERM = 93, 34, 2, 17, 1
STREAM = "xattr."                                         # an NTFS stream's name starts so
QUARANTINE = "com.apple.quarantine"


def _stream(path: str, name: str) -> str:
    return f"{path}:{STREAM}{urllib.parse.quote(name, safe='')}"


def names(path: str) -> List[str]:
    if os.name == "nt":
        return [urllib.parse.unquote(s[len(STREAM):]) for s in _streams(path) if s.startswith(STREAM)]
    if sys.platform.startswith("linux"):
        return [n[5:] for n in os.listxattr(path) if n.startswith("user.")]
    return []


def _streams(path: str) -> List[str]:
    import ctypes
    from ctypes import wintypes as W

    class Data(ctypes.Structure):
        _fields_ = [("size", ctypes.c_longlong), ("name", ctypes.c_wchar * 296)]
    k32, data, found = ctypes.windll.kernel32, Data(), []
    k32.FindFirstStreamW.restype = W.HANDLE
    h = k32.FindFirstStreamW(ctypes.c_wchar_p(path), 0, ctypes.byref(data), 0)
    if h in (None, W.HANDLE(-1).value):
        return []
    while True:
        parts = data.name.split(":")                      # ":name:$DATA"
        if len(parts) > 1 and parts[1]:
            found.append(parts[1])
        if not k32.FindNextStreamW(W.HANDLE(h), ctypes.byref(data)):
            break
    k32.FindClose(W.HANDLE(h))
    return found


def get(path: str, name: str) -> bytes:
    """Raises KeyError when the file has none of that name."""
    try:
        if os.name == "nt":
            with open(_stream(path, name), "rb") as f:
                return f.read()
        if sys.platform.startswith("linux"):
            return os.getxattr(path, "user." + name)
    except OSError:
        if not os.path.lexists(path):
            raise
    raise KeyError(name)


def put(path: str, name: str, value: bytes) -> None:
    if os.name == "nt":
        with open(_stream(path, name), "wb") as f:
            f.write(value)
    elif sys.platform.startswith("linux"):
        os.setxattr(path, "user." + name, value)


def remove(path: str, name: str) -> None:
    get(path, name)
    if os.name == "nt":
        os.remove(_stream(path, name))
    elif sys.platform.startswith("linux"):
        os.removexattr(path, "user." + name)


def carry_over(old: str, new: str) -> None:
    """Give a file that takes another's place the attributes it does not have itself."""
    try:
        have = set(names(new))
        for n in names(old):
            if n not in have:
                put(new, n, get(old, n))
        shutil.copymode(old, new)
        modes.copy(old, new)
    except (OSError, KeyError):
        pass


# ======================================================================= the C functions

def _file(L) -> str:
    """The path of the first argument: a path, or a descriptor's file."""
    if L.stub_kind.startswith("f"):
        from .posix import fd_path

        return fd_path(L, L.iarg(0)) or ""
    return L.path(0)


def _fail(L, code: int) -> None:
    L.set_errno(code)
    L.ret(-1)


@libc("getxattr", "fgetxattr")
def _getxattr(L):
    # (path, name, value, size, position, options)
    path, name, out, size, at = _file(L), L.m.cstr(L.arg(1)).decode("utf-8", "replace"), L.arg(2), L.arg(3), L.arg(4) & 0xFFFFFFFF
    try:
        value = get(path, name)[at:]
    except KeyError:
        return _fail(L, ENOATTR)
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    if out and size:
        if size < len(value):
            return _fail(L, ERANGE)
        if value:
            L.m.write(out, value)
    L.ret(len(value))


@libc("setxattr", "fsetxattr")
def _setxattr(L):
    # (path, name, value, size, position, options)
    path, name = _file(L), L.m.cstr(L.arg(1)).decode("utf-8", "replace")
    value, options = bytes(L.m.read(L.arg(2), L.arg(3))) if L.arg(3) else b"", L.arg(5)
    try:
        there = name in names(path)
        if options & CREATE and there:
            return _fail(L, EEXIST)
        if options & REPLACE and not there:
            return _fail(L, ENOATTR)
        put(path, name, value)
    except OSError as e:
        if e.errno in (errno.ENOTSUP, errno.ENOSPC, errno.E2BIG):
            return _fail(L, 45 if e.errno == errno.ENOTSUP else 7)
        L.errno_from(e)
        return L.ret(-1)
    L.ret(0)


@libc("removexattr", "fremovexattr")
def _removexattr(L):
    try:
        remove(_file(L), L.m.cstr(L.arg(1)).decode("utf-8", "replace"))
    except KeyError:
        return _fail(L, ENOATTR)
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    L.ret(0)


@libc("listxattr", "flistxattr")
def _listxattr(L):
    # (path, names, size, options)
    try:
        raw = b"".join(n.encode() + b"\0" for n in names(_file(L)))
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    out, size = L.arg(1), L.arg(2)
    if out and size:
        if size < len(raw):
            return _fail(L, ERANGE)
        if raw:
            L.m.write(out, raw)
    L.ret(len(raw))


COPY_ACL, COPY_STAT, COPY_XATTR, COPY_DATA = 1, 2, 4, 8
COPY_RECURSIVE, COPY_CHECK, COPY_EXCL, COPY_MOVE, COPY_UNLINK = 1 << 15, 1 << 16, 1 << 17, 1 << 20, 1 << 21


@libc("copyfile", "clonefile")
def _copyfile(L):
    # copyfile(from, to, state, flags); clonefile(from, to, flags)
    here, there = L.path(0), L.path(1)
    flags = L.arg(3) & 0xFFFFFFFF if L.stub_kind == "copyfile" else COPY_DATA | COPY_STAT | COPY_XATTR | COPY_EXCL | COPY_RECURSIVE
    try:
        if flags & COPY_CHECK:
            return L.ret(flags & (COPY_XATTR if names(here) else 0))
        if flags & COPY_EXCL and os.path.lexists(there):
            return _fail(L, EEXIST)
        if flags & COPY_UNLINK and os.path.isfile(there):
            os.remove(there)
        if os.path.isdir(here) and not os.path.islink(here):
            if flags & COPY_RECURSIVE:
                shutil.copytree(here, there, symlinks=True, dirs_exist_ok=True)
            elif flags & COPY_DATA:
                os.makedirs(there, exist_ok=True)
        elif flags & COPY_DATA:
            shutil.copyfile(here, there, follow_symlinks=True)
        if flags & COPY_XATTR and os.path.lexists(there):
            for n in names(here):
                put(there, n, get(here, n))
        if flags & COPY_STAT and os.path.lexists(there):
            shutil.copystat(here, there)
            modes.copy(here, there)
        if flags & COPY_MOVE:
            shutil.rmtree(here) if os.path.isdir(here) else os.remove(here)
    except (OSError, KeyError) as e:
        L.errno_from(e) if isinstance(e, OSError) else L.set_errno(ENOATTR)
        return L.ret(-1)
    L.ret(0)


@libc("fcopyfile")
def _fcopyfile(L):
    # (from descriptor, to descriptor, state, flags)
    from .posix import fd_path

    here, there = fd_path(L, L.iarg(0)), fd_path(L, L.iarg(1))
    if not here or not there:
        return _fail(L, 9)
    try:
        if L.arg(3) & COPY_DATA:
            with open(here, "rb") as a, open(there, "wb") as b:
                shutil.copyfileobj(a, b)
        if L.arg(3) & COPY_XATTR:
            for n in names(here):
                put(there, n, get(here, n))
        if L.arg(3) & COPY_STAT:
            shutil.copystat(here, there)
            modes.copy(here, there)
    except (OSError, KeyError):
        return _fail(L, 5)
    L.ret(0)


@libc("copyfile_state_alloc")
def _state_alloc(L):
    L.ret(L.m.libc.malloc_(64))


@libc("copyfile_state_free")
def _state_free(L):
    if L.arg(0):
        L.m.libc.free_(L.arg(0))
    L.ret(0)


@libc("copyfile_state_set", "copyfile_state_get")
def _state_set(L):
    L.ret(0)

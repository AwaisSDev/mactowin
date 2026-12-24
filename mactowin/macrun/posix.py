"""More of libSystem: getopt_long, setjmp, pipes, mmap, sysctl, file metadata, *at() calls..."""

from __future__ import annotations

import math
import os
import platform
import re
import random
import shutil
import struct
import sys
import subprocess
import time

from .libsystem import EBADF, EINVAL, ENOENT, GuestFile, _write_stat, guest_path, libc

ENOTSUP, ECHILD, EPERM, ENOTTY, EEXIST = 45, 10, 1, 25, 17
AT_FDCWD = -2
AT_SYMLINK_NOFOLLOW = 0x20
AT_REMOVEDIR = 0x80
MASK64 = (1 << 64) - 1


def _i32(L, addr: int) -> int:
    return struct.unpack("<i", L.m.read(addr, 4))[0]


def _put_i32(L, addr: int, v: int) -> None:
    L.m.write(addr, struct.pack("<i", v))


VA_OVERRIDE: list = []      # variadic arguments a non-variadic helper passes in registers (see below)


def _va(L, i: int) -> int:
    """The i-th variadic argument: Apple's arm64 ABI passes them on the stack in 8-byte slots."""
    if VA_OVERRIDE:
        return VA_OVERRIDE[-1][i] if i < len(VA_OVERRIDE[-1]) else 0
    return L.m.u64(L.m.sp + 8 * i)


def _with_va(L, impl, values) -> None:
    VA_OVERRIDE.append(list(values))
    try:
        impl(L)
    finally:
        VA_OVERRIDE.pop()


# Non-variadic forms of open, openat, fcntl and ioctl for mactowin's Swift Darwin overlay (Swift cannot
# call C variadic functions; Apple's overlay calls private shims of the same kind).
@libc("mactowin_open")
def _mt_open(L):
    from .libsystem import _open
    _with_va(L, _open, (L.arg(2) & 0xFFFF,))


@libc("mactowin_openat")
def _mt_openat(L):
    _with_va(L, _openat, (L.arg(3) & 0xFFFF,))


@libc("mactowin_fcntl")
def _mt_fcntl(L):
    _with_va(L, _fcntl, (L.arg(2),))


@libc("mactowin_ioctl")
def _mt_ioctl(L):
    from .terminal import do_ioctl
    do_ioctl(L, L.iarg(0), L.arg(1) & 0xFFFFFFFF, L.arg(2))


def _fail(L, e: int, ret: int = -1) -> None:
    L.set_errno(e)
    L.ret(ret)


def _oserr(L, exc: OSError) -> None:
    L.errno_from(exc)
    L.ret(-1)


# ======================================================================= getopt family (BSD semantics)

class _GetoptState:
    def __init__(self):
        self.place = b""
        self.pos = 0          # index into place of the next option character
        self.nonopt_start = -1
        self.nonopt_end = -1


def _getopt_state(L) -> _GetoptState:
    st = L.data.get("getopt_state")
    if st is None:
        st = L.data["getopt_state"] = _GetoptState()
    return st


def _permute(L, argv: int, start: int, end: int, opt_end: int) -> None:
    """Move argv[start:end] (non-options) after argv[end:opt_end] (options)."""
    ptrs = [L.m.u64(argv + 8 * i) for i in range(start, opt_end)]
    k = end - start
    ptrs = ptrs[k:] + ptrs[:k]
    for i, p in enumerate(ptrs):
        L.m.put_u64(argv + 8 * (start + i), p)


def _getopt_impl(L, long_opts: int, long_only: bool, permute: bool) -> int:
    argc, argv, optstring = L.iarg(0), L.arg(1), L.s(2)
    idx_ptr = L.arg(4) if long_opts else 0
    st = _getopt_state(L)
    d = L.data
    optind = _i32(L, d["_optind"])
    opterr = _i32(L, d["_opterr"])
    prog = L.m.cstr(L.m.u64(d["___progname"]))
    if optstring[:1] in (b"+", b"-"):
        permute = permute and optstring[:1] == b"-"
        optstring = optstring[1:]
    if os.environ.get("POSIXLY_CORRECT"):
        permute = False
    colon = optstring[:1] == b":"
    if optind == 0 or _i32(L, d["_optreset"]):
        if optind == 0:
            optind = 1
        st.__init__()
        _put_i32(L, d["_optreset"], 0)

    def done(v):
        _put_i32(L, d["_optind"], optind)
        return v

    def err(msg: bytes):
        if opterr and not colon:
            L.err.write(prog + b": " + msg + b"\n")

    def arg_at(i):
        return L.m.cstr(L.m.u64(argv + 8 * i))

    if st.pos == 0 or st.pos >= len(st.place):
        st.place, st.pos = b"", 0
        while True:
            if optind >= argc:
                if st.nonopt_end != -1:
                    _permute(L, argv, st.nonopt_start, st.nonopt_end, optind)
                    optind -= st.nonopt_end - st.nonopt_start
                elif st.nonopt_start != -1:
                    optind = st.nonopt_start
                st.nonopt_start = st.nonopt_end = -1
                return done(-1)
            cur = arg_at(optind)
            if cur[:1] != b"-" or cur == b"-":
                if not permute:
                    return done(-1)
                if st.nonopt_start == -1:
                    st.nonopt_start = optind
                elif st.nonopt_end != -1:
                    _permute(L, argv, st.nonopt_start, st.nonopt_end, optind)
                    st.nonopt_start = optind - (st.nonopt_end - st.nonopt_start)
                    st.nonopt_end = -1
                optind += 1
                continue
            break
        if st.nonopt_start != -1 and st.nonopt_end == -1:
            st.nonopt_end = optind
        if cur == b"--":
            optind += 1
            if st.nonopt_end != -1:
                _permute(L, argv, st.nonopt_start, st.nonopt_end, optind)
                optind -= st.nonopt_end - st.nonopt_start
            st.nonopt_start = st.nonopt_end = -1
            return done(-1)
        st.place, st.pos = cur, 1
        # long option?
        if long_opts and (cur[:2] == b"--" or long_only):
            body = cur[2:] if cur[:2] == b"--" else cur[1:]
            is_long = cur[:2] == b"--"
            if not is_long and len(body) == 1 and optstring.find(body) >= 0:
                pass  # -x in long_only mode that is also a short option
            else:
                r = _long_option(L, argv, argc, optind, body, long_opts, idx_ptr, prog, err,
                                 colon, short_fallback=not is_long and optstring.find(body[:1]) >= 0)
                if r is not None:
                    optind, value = r
                    st.place, st.pos = b"", 0
                    return done(value)
    # short option
    c = st.place[st.pos]
    st.pos += 1
    _put_i32(L, d["_optopt"], c)
    i = optstring.find(bytes([c]))
    if i < 0 or c == ord(":"):
        err(b"illegal option -- " + bytes([c]))
        if st.pos >= len(st.place):
            optind += 1
            st.pos = 0
        return done(ord("?"))
    if optstring[i + 1:i + 2] == b":":
        optional = optstring[i + 2:i + 3] == b":"
        word = L.m.u64(argv + 8 * optind)
        if st.pos < len(st.place):
            L.m.put_u64(d["_optarg"], word + st.pos)
            optind += 1
        elif optional:
            L.m.put_u64(d["_optarg"], 0)
            optind += 1
        elif optind + 1 < argc:
            L.m.put_u64(d["_optarg"], L.m.u64(argv + 8 * (optind + 1)))
            optind += 2
        else:
            optind += 1
            st.pos = 0
            err(b"option requires an argument -- " + bytes([c]))
            return done(ord(":") if colon else ord("?"))
        st.pos = 0
        return done(c)
    if st.pos >= len(st.place):
        optind += 1
        st.pos = 0
    return done(c)


def _long_option(L, argv, argc, optind, body, long_opts, idx_ptr, prog, err, colon, short_fallback):
    """Parse one long option. Returns (new optind, return value) or None to fall back to short."""
    name, eq, value = body.partition(b"=")
    options = []
    p = long_opts
    while True:
        nptr = L.m.u64(p)
        if not nptr:
            break
        has_arg, flag, val = _i32(L, p + 8), L.m.u64(p + 16), _i32(L, p + 24)
        options.append((L.m.cstr(nptr), has_arg, flag, val))
        p += 32
    exact = [i for i, o in enumerate(options) if o[0] == name]
    matches = exact or [i for i, o in enumerate(options) if o[0].startswith(name)]
    if len(matches) > 1 and not exact:
        distinct = {(options[i][1], options[i][2], options[i][3]) for i in matches}
        if len(distinct) > 1:
            if short_fallback:
                return None
            err(b"option `" + name + b"' is ambiguous")
            _put_i32(L, L.data["_optopt"], 0)
            return optind + 1, ord("?")
    if not matches:
        if short_fallback:
            return None
        err(b"unrecognized option `--" + name + b"'")
        _put_i32(L, L.data["_optopt"], 0)
        return optind + 1, ord("?")
    i = matches[0]
    lname, has_arg, flag, val = options[i]
    word = L.m.u64(argv + 8 * optind)
    optind += 1
    if has_arg == 0 and eq:
        err(b"option `--" + lname + b"' doesn't allow an argument")
        _put_i32(L, L.data["_optopt"], val if not flag else 0)
        return optind, ord("?")
    if has_arg in (1, 2):
        if eq:
            prefix = 2 if L.m.cstr(word)[:2] == b"--" else 1
            L.m.put_u64(L.data["_optarg"], word + prefix + len(name) + 1)
        elif has_arg == 1:
            if optind < argc:
                L.m.put_u64(L.data["_optarg"], L.m.u64(argv + 8 * optind))
                optind += 1
            else:
                err(b"option `--" + lname + b"' requires an argument")
                _put_i32(L, L.data["_optopt"], val if not flag else 0)
                return optind, ord(":") if colon else ord("?")
        else:
            L.m.put_u64(L.data["_optarg"], 0)
    else:
        L.m.put_u64(L.data["_optarg"], 0)
    if idx_ptr:
        _put_i32(L, idx_ptr, i)
    if flag:
        _put_i32(L, flag, val)
        return optind, 0
    return optind, val


@libc("getopt")
def _getopt(L):
    L.ret(_getopt_impl(L, 0, False, False) & 0xFFFFFFFF)


@libc("getopt_long")
def _getopt_long(L):
    L.ret(_getopt_impl(L, L.arg(3), False, True) & 0xFFFFFFFF)


@libc("getopt_long_only")
def _getopt_long_only(L):
    L.ret(_getopt_impl(L, L.arg(3), True, True) & 0xFFFFFFFF)


# ======================================================================= setjmp / longjmp

def _jmp_save(L) -> None:
    from unicorn.arm64_const import UC_ARM64_REG_LR, UC_ARM64_REG_SP

    m = L.m
    buf = L.arg(0)
    regs = [m.x(i) for i in range(19, 30)] + [m.uc.reg_read(UC_ARM64_REG_LR), m.uc.reg_read(UC_ARM64_REG_SP)]
    import unicorn.arm64_const as A

    fp = [m.uc.reg_read(getattr(A, f"UC_ARM64_REG_D{i}")) & MASK64 for i in range(8, 16)]
    m.write(buf, struct.pack("<13Q8Q", *regs, *fp))
    L.ret(0)


@libc("setjmp", "_setjmp", "sigsetjmp")
def _setjmp(L):
    _jmp_save(L)


@libc("longjmp", "_longjmp", "siglongjmp")
def _longjmp(L):
    from unicorn.arm64_const import UC_ARM64_REG_LR, UC_ARM64_REG_SP
    import unicorn.arm64_const as A

    m = L.m
    vals = struct.unpack("<13Q8Q", m.read(L.arg(0), 168))
    value = L.iarg(1) or 1
    for i, v in enumerate(vals[:11]):
        m.set_x(19 + i, v)
    m.uc.reg_write(UC_ARM64_REG_LR, vals[11])
    m.uc.reg_write(UC_ARM64_REG_SP, vals[12])
    for i, v in enumerate(vals[13:]):
        m.uc.reg_write(getattr(A, f"UC_ARM64_REG_D{8 + i}"), v)
    m.set_x(0, value)


# ======================================================================= file descriptors

def _fd(L, i: int = 0):
    f = L.fds.get(L.iarg(i))
    if f is None:
        L.set_errno(EBADF)
    return f


def _host_fd(f) -> int:
    return f.fh.fileno()


@libc("pipe")
def _pipe(L):
    r, w = os.pipe()
    fr, fw = L._next_fd(), 0
    L.fds[fr] = GuestFile(os.fdopen(r, "rb", 0), "<pipe>", True, False, fr)
    fw = L._next_fd()
    L.fds[fw] = GuestFile(os.fdopen(w, "wb", 0), "<pipe>", False, True, fw)
    L.fds[fr].stream = L.fds[fw].stream = True
    L.m.write(L.arg(0), struct.pack("<ii", fr, fw))
    L.ret(0)


@libc("dup")
def _dup(L):
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    n = L._next_fd()
    L.fds[n] = f
    L.ret(n)


@libc("dup2")
def _dup2(L):
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    n = L.iarg(1)
    old = L.fds.get(n)
    if old is not None and old is not f and n > 2 and not any(o is old for k, o in L.fds.items() if k != n):
        try:
            old.fh.close()
        except OSError:
            pass
    L.fds[n] = f
    L.ret(n)


@libc("close")
def _close(L):
    n = L.iarg(0)
    f = L.fds.pop(n, None)
    if f is None:
        return _fail(L, EBADF)
    shared = any(o is f for o in L.fds.values()) or any(o is f for o in L.files.values())
    if n > 2 and not shared and f.fh is not None:   # directory fds have no file object
        try:
            f.fh.close()
        except OSError:
            pass
    L.ret(0)


@libc("pread")
def _pread(L):
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    try:
        pos = f.fh.tell()
        f.fh.seek(L.sarg(3))
        data = f.fh.read(L.arg(2))
        f.fh.seek(pos)
    except (OSError, ValueError) as e:
        return _oserr(L, e) if isinstance(e, OSError) else _fail(L, EINVAL)
    L.m.write(L.arg(1), data)
    L.ret(len(data))


@libc("pwrite")
def _pwrite(L):
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    try:
        pos = f.fh.tell()
        f.fh.seek(L.sarg(3))
        f.fh.write(L.m.read(L.arg(1), L.arg(2)))
        f.fh.seek(pos)
    except OSError as e:
        return _oserr(L, e)
    L.ret(L.arg(2))


def _iovecs(L, addr: int, count: int):
    return [struct.unpack("<QQ", L.m.read(addr + 16 * i, 16)) for i in range(count)]


@libc("writev")
def _writev(L):
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    data = b"".join(L.m.read(b, n) for b, n in _iovecs(L, L.arg(1), L.iarg(2)) if n)
    if not data:
        return L.ret(0)
    L.ret(len(data) if L.write_file(f, data) >= 0 else -1)


@libc("readv")
def _readv(L):
    from .libsystem import _read_bytes

    f = _fd(L)
    if f is None:
        return L.ret(-1)
    total = 0
    for base, n in _iovecs(L, L.arg(1), L.iarg(2)):
        data = _read_bytes(L, f, n)
        L.m.write(base, data)
        total += len(data)
        if len(data) < n:
            break
    L.ret(total)


def _file_lock(fd: int, offset: int, size: int, kind: int) -> None:
    """Lock bytes of an open file for that opening of it only (Windows's locks; Linux's open file description
    locks), without waiting. kind: 0 unlock, 1 shared, 2 exclusive. Raises OSError if somebody has them."""
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes as W

        class Overlapped(ctypes.Structure):
            _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p), ("Offset", W.DWORD),
                        ("OffsetHigh", W.DWORD), ("hEvent", W.HANDLE)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        at = Overlapped(None, None, offset & 0xFFFFFFFF, offset >> 32, None)
        handle = W.HANDLE(msvcrt.get_osfhandle(fd))
        if kind:             # LOCKFILE_FAIL_IMMEDIATELY | LOCKFILE_EXCLUSIVE_LOCK
            done = k.LockFileEx(handle, W.DWORD(1 | (2 if kind == 2 else 0)), W.DWORD(0), W.DWORD(size), W.DWORD(0),
                                ctypes.byref(at))
        else:
            done = k.UnlockFileEx(handle, W.DWORD(0), W.DWORD(size), W.DWORD(0), ctypes.byref(at))
        if not done:
            raise OSError(11, "locked")
        return
    import fcntl

    if not sys.platform.startswith("linux"):
        return               # (a Mac: whole-process locks would only get in the way)
    how = (fcntl.F_UNLCK, fcntl.F_RDLCK, fcntl.F_WRLCK)[kind]
    fcntl.fcntl(fd, 37, struct.pack("hhqqi4x", how, 0, offset, size, 0))         # F_OFD_SETLK


@libc("mactowin_lock_bytes")
def _lock_bytes(L):
    """For the bundled SQLite (tools/macrun-syslibs/sqlite_vfs.c)."""
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    try:
        _file_lock(f.fh.fileno(), L.arg(1), L.arg(2), L.iarg(3))
    except OSError:
        return L.ret(-1)
    L.ret(0)


@libc("fsync", "fdatasync", "fcntl_nocancel", "flock")
def _fsync(L):
    f = L.fds.get(L.iarg(0))
    if f is not None:
        try:
            f.fh.flush()
        except (OSError, ValueError):
            pass
    L.ret(0)


@libc("ftruncate")
def _ftruncate(L):
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    try:
        f.fh.flush()
        f.fh.truncate(L.sarg(1))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("truncate")
def _truncate(L):
    try:
        os.truncate(L.path(0), L.sarg(1))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("fcntl")
def _fcntl(L):
    cmd = L.iarg(1)
    if cmd == 0 or cmd == 67:  # F_DUPFD, F_DUPFD_CLOEXEC
        f = _fd(L)
        if f is None:
            return L.ret(-1)
        n = max(L._next_fd(), _va(L, 0) & 0xFFFFFFFF)
        while n in L.fds:
            n += 1
        L.fds[n] = f
        return L.ret(n)
    if cmd == 4:  # F_SETFL: O_NONBLOCK switches a socket to non-blocking mode
        from .net import set_nonblocking

        f = L.fds.get(L.iarg(0))
        if f is None:
            return _fail(L, EBADF)
        f.nonblock = bool(_va(L, 0) & 0x4)
        set_nonblocking(L, L.iarg(0), f.nonblock)
        return L.ret(0)
    if cmd == 3:  # F_GETFL
        f = L.fds.get(L.iarg(0))
        if f is None:
            return _fail(L, EBADF)
        return L.ret((2 if f.readable and f.writable else 1 if f.writable else 0)
                     | (0x4 if getattr(f, "nonblock", False) else 0))
    if cmd == 50:  # F_GETPATH
        f = L.fds.get(L.iarg(0))
        if f is None:
            return _fail(L, EBADF)
        L.m.write(_va(L, 0), guest_path(fd_path(L, L.iarg(0)) or "")[:1023] + b"\0")
        return L.ret(0)
    L.ret(0)


def fd_path(L, fd: int):
    """The host's path of an open file."""
    f = L.fds.get(fd)
    name = getattr(f, "name", None)
    return os.path.abspath(name) if isinstance(name, str) else None


# ======================================================================= file metadata and directories

def _ignore_ok(fn):
    def impl(L):
        try:
            fn(L)
        except (OSError, AttributeError, NotImplementedError):
            pass
        L.ret(0)
    return impl


libc("chmod")(_ignore_ok(lambda L: os.chmod(L.path(0), L.iarg(1) & 0o7777)))
libc("lchmod")(_ignore_ok(lambda L: None))
libc("fchmod")(_ignore_ok(lambda L: os.chmod(L.fds[L.iarg(0)].fh.fileno(), L.iarg(1) & 0o7777)
                          if os.name != "nt" else None))
libc("chown", "lchown", "fchown", "fchownat")(_ignore_ok(lambda L: None))
libc("chflags", "lchflags", "fchflags", "chflagsat")(_ignore_ok(lambda L: None))  # BSD file flags
libc("utime", "utimes", "futimes", "lutimes", "futimens", "utimensat")(_ignore_ok(lambda L: None))
libc("umask")(lambda L: L.ret(0o022))
libc("sync")(lambda L: None)


@libc("rmdir")
def _rmdir(L):
    try:
        os.rmdir(L.path(0))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("symlink")
def _symlink(L):
    try:
        os.symlink(L.s(0).decode(), L.path(1))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("link")
def _link(L):
    try:
        os.link(L.path(0), L.path(1))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


def _fill_template(L, tmpl: bytes, suffix_len: int, make) -> bytes:
    """Replace the trailing X's of a mkstemp() template until make(path) succeeds."""
    head, suffix = tmpl[:len(tmpl) - suffix_len], tmpl[len(tmpl) - suffix_len:]
    stem = head.rstrip(b"X")
    nx = len(head) - len(stem)
    chars = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    for _ in range(100):
        name = stem + bytes(random.choice(chars) for _ in range(nx)) + suffix
        try:
            make(L.m.map_path(name.decode("utf-8", "replace")))
            return name
        except FileExistsError:
            continue
    raise FileExistsError(EEXIST, "exists")


@libc("mkstemp", "mkstemps")
def _mkstemp(L):
    tmpl = L.s(0)
    holder = {}

    def make(path):
        holder["fh"] = open(path, "x+b")
        holder["path"] = path
    try:
        name = _fill_template(L, tmpl, L.iarg(1) if L.stub_kind == "mkstemps" else 0, make)
    except OSError as e:
        return _oserr(L, e)
    L.m.write(L.arg(0), name + b"\0")
    n = L._next_fd()
    L.fds[n] = GuestFile(holder["fh"], holder["path"], True, True, n)
    L.ret(n)


@libc("mktemp")
def _mktemp(L):
    """Only a name nobody uses yet."""
    def free(path):
        if os.path.lexists(path):
            raise FileExistsError(EEXIST, "exists")
    try:
        L.m.write(L.arg(0), _fill_template(L, L.s(0), 0, free) + b"\0")
    except OSError as e:
        L.errno_from(e)
        L.m.write(L.arg(0), b"\0")
    L.ret(L.arg(0))


@libc("mkdtemp")
def _mkdtemp(L):
    try:
        name = _fill_template(L, L.s(0), 0, os.mkdir)
    except OSError as e:
        L.errno_from(e)
        return L.ret(0)
    L.m.write(L.arg(0), name + b"\0")
    L.ret(L.arg(0))


def _at_path(L, dirfd_idx: int, path_idx: int) -> str:
    p = L.path(path_idx)
    dirfd = L.iarg(dirfd_idx)
    if os.path.isabs(p) or p.startswith("/") or dirfd == AT_FDCWD:
        return p
    d = L.data.get("dirfds", {}).get(dirfd)
    if d is None:
        f = L.fds.get(dirfd)
        d = f.name if f else "."
    return os.path.join(d, p)


@libc("openat")
def _openat(L):
    from .libsystem import _open

    path = _at_path(L, 0, 1)
    tmp = L.new_cstr(path.encode())
    L.m.set_x(1, L.arg(2))
    L.m.set_x(0, tmp)
    if os.path.isdir(path):
        n = L._next_fd()
        L.fds[n] = GuestFile(None, path, True, False, n)
        L.data.setdefault("dirfds", {})[n] = path
        L.ret(n)
    else:
        _open(L)
    L.free_(tmp)


@libc("fstatat")
def _fstatat(L):
    path = _at_path(L, 0, 1)
    try:
        st = os.lstat(path) if L.iarg(3) & AT_SYMLINK_NOFOLLOW else os.stat(path)
        _write_stat(L, L.arg(2), st)
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("faccessat")
def _faccessat(L):
    L.ret(0 if os.path.exists(_at_path(L, 0, 1)) else (L.set_errno(ENOENT) or -1))


@libc("unlinkat")
def _unlinkat(L):
    path = _at_path(L, 0, 1)
    try:
        (os.rmdir if L.iarg(2) & AT_REMOVEDIR else os.remove)(path)
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("mkdirat")
def _mkdirat(L):
    try:
        os.mkdir(_at_path(L, 0, 1))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("readlinkat")
def _readlinkat(L):
    try:
        target = os.readlink(_at_path(L, 0, 1)).encode()
    except OSError as e:
        return _oserr(L, e)
    n = min(len(target), L.arg(3))
    L.m.write(L.arg(2), target[:n])
    L.ret(n)


@libc("renameat")
def _renameat(L):
    try:
        os.replace(_at_path(L, 0, 1), _at_path(L, 2, 3))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("fdopendir")
def _fdopendir(L):
    from .libsystem import _opendir

    path = L.data.get("dirfds", {}).get(L.iarg(0)) or (L.fds.get(L.iarg(0)).name if L.fds.get(L.iarg(0)) else ".")
    tmp = L.new_cstr(path.encode())
    L.m.set_x(0, tmp)
    _opendir(L)
    L.free_(tmp)


@libc("dirfd")
def _dirfd(L):
    d = L.data.get("dirs", {}).get(L.arg(0))
    if d is None:
        return _fail(L, EINVAL)
    n = L._next_fd()
    L.fds[n] = GuestFile(None, d[0], True, False, n)
    L.data.setdefault("dirfds", {})[n] = d[0]
    L.ret(n)


@libc("readdir_r")
def _readdir_r(L):
    from .libsystem import _readdir

    out, result = L.arg(1), L.arg(2)
    _readdir(L)
    ent = L.m.x(0)
    if ent:
        reclen = struct.unpack("<H", L.m.read(ent + 16, 2))[0]
        L.m.write(out, L.m.read(ent, reclen))
        L.m.put_u64(result, out)
    else:
        L.m.put_u64(result, 0)
    L.ret(0)


@libc("fchdir")
def _fchdir(L):
    path = L.data.get("dirfds", {}).get(L.iarg(0))
    try:
        os.chdir(path)
        L.ret(0)
    except (OSError, TypeError):
        _fail(L, EBADF)


def _statfs_blob(mount: bytes = b"/", fstype: bytes = b"apfs") -> bytes:
    """Darwin's struct statfs (64-bit inodes): 2168 bytes."""
    total = shutil.disk_usage(os.path.abspath(os.sep))
    bsize = 4096
    head = struct.pack("<IiQQQQQ8sIIII", bsize, bsize * 256, total.total // bsize, total.free // bsize,
                       total.free // bsize, 1 << 24, 1 << 23, b"\1\0\0\0\x1a\0\0\0", 501, 0x1a, 0x1000, 0)
    return (head + fstype[:15].ljust(16, b"\0") + mount[:1023].ljust(1024, b"\0")
            + b"/dev/disk3s1".ljust(1024, b"\0") + bytes(32))


@libc("statfs", "fstatfs")
def _statfs(L):
    L.m.write(L.arg(1), _statfs_blob())
    L.ret(0)


@libc("getfsstat", "getmntinfo")
def _getfsstat(L):
    if L.stub_kind == "getmntinfo":
        buf = L.data.get("mntinfo") or L.data.setdefault("mntinfo", L.malloc_(2168))
        L.m.write(buf, _statfs_blob())
        L.m.put_u64(L.arg(0), buf)
        return L.ret(1)
    if L.arg(0) and L.iarg(1) >= 2168:
        L.m.write(L.arg(0), _statfs_blob())
    L.ret(1)


@libc("getattrlist", "fgetattrlist", "sendfile",
      "execl", "execlp", "fork", "vfork",
      "chroot", "mkfifo", "mknod", "socketpair", "sendmsg", "recvmsg")
def _unsupported(L):
    L.set_errno(ENOTSUP)
    L.ret(-1)


@libc("kevent_qos")
def _noop_void(L):
    pass


@libc("system")
def _system(L):
    if not L.arg(0):
        return L.ret(1)
    cmd = L.s(0).decode("utf-8", "replace")
    L.flush_all()
    if os.name == "nt" and cmd.strip() in ("clear", "tput clear"):
        L.out.write(b"\x1b[2J\x1b[H")
        return L.ret(0)
    try:
        rc = subprocess.call(cmd, shell=True)
    except OSError:
        return L.ret(127 << 8)
    L.ret((rc & 0xFF) << 8)


@libc("popen")
def _popen(L):
    cmd, mode = L.s(0).decode("utf-8", "replace"), L.s(1)
    L.flush_all()
    try:
        if mode.startswith(b"r"):
            proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE)
            f = GuestFile(proc.stdout, "<popen>", True, False, L._next_fd())
        else:
            proc = subprocess.Popen(cmd, shell=True, stdin=subprocess.PIPE)
            f = GuestFile(proc.stdin, "<popen>", False, True, L._next_fd())
    except OSError as e:
        L.errno_from(e)
        return L.ret(0)
    f.proc = proc
    f.stream = True
    L.ret(L._new_file(f))


@libc("pclose")
def _pclose(L):
    f = L.files.pop(L.arg(0), None)
    if f is None or not hasattr(f, "proc"):
        return _fail(L, ECHILD)
    L.fds.pop(f.fd, None)
    f.fh.close()
    L.ret((f.proc.wait() & 0xFF) << 8)


# ======================================================================= paths

def _dirname(p: bytes) -> bytes:
    if not p:
        return b"."
    p = p.rstrip(b"/") or b"/"
    if p == b"/":
        return p
    i = p.rfind(b"/")
    if i < 0:
        return b"."
    return p[:i].rstrip(b"/") or b"/"


def _basename(p: bytes) -> bytes:
    if not p:
        return b"."
    p = p.rstrip(b"/")
    return p.rsplit(b"/", 1)[-1] if p else b"/"


def _path_result(L, value: bytes, out_idx: int = -1) -> None:
    if out_idx >= 0 and L.arg(out_idx):
        buf = L.arg(out_idx)
    else:
        key = "pathbuf:" + L.stub_kind
        buf = L.data.get(key)
        if buf is None:
            buf = L.data[key] = L.malloc_(1024)
    L.m.write(buf, value[:1023] + b"\0")
    L.ret(buf)


libc("dirname")(lambda L: _path_result(L, _dirname(L.m.cstr(L.arg(0)) if L.arg(0) else b"")))
libc("basename")(lambda L: _path_result(L, _basename(L.m.cstr(L.arg(0)) if L.arg(0) else b"")))
libc("dirname_r")(lambda L: _path_result(L, _dirname(L.s(0)), 1))
libc("basename_r")(lambda L: _path_result(L, _basename(L.s(0)), 1))


_FNM_NOESCAPE, _FNM_PATHNAME, _FNM_PERIOD, _FNM_LEADING_DIR, _FNM_CASEFOLD = 1, 2, 4, 8, 16


def fnmatch_bytes(pat: bytes, name: bytes, flags: int) -> bool:
    i, out = 0, []
    sep = "/" if flags & _FNM_PATHNAME else ""
    any_char = f"[^{re.escape(sep)}]" if sep else "."
    p = pat.decode("latin-1")
    while i < len(p):
        c = p[i]
        i += 1
        if c == "*":
            out.append(any_char + "*")
        elif c == "?":
            out.append(any_char)
        elif c == "\\" and not flags & _FNM_NOESCAPE and i < len(p):
            out.append(re.escape(p[i]))
            i += 1
        elif c == "[":
            j = i
            if j < len(p) and p[j] in "!^":
                j += 1
            if j < len(p) and p[j] == "]":
                j += 1
            while j < len(p) and p[j] != "]":
                j += 1
            if j >= len(p):
                out.append("\\[")
            else:
                body = p[i:j]
                neg = body[:1] in ("!", "^")
                body = body[1:] if neg else body
                body = body.replace("\\", "\\\\")
                out.append(f"[{'^' if neg else ''}{body}]")
                i = j + 1
        else:
            out.append(re.escape(c))
    rx = "".join(out) + ("(/.*)?" if flags & _FNM_LEADING_DIR else "")
    n = name.decode("latin-1")
    if flags & _FNM_PERIOD and n.startswith(".") and not p.startswith("."):
        return False
    return re.fullmatch(rx, n, re.S | (re.I if flags & _FNM_CASEFOLD else 0)) is not None


@libc("fnmatch")
def _fnmatch(L):
    L.ret(0 if fnmatch_bytes(L.s(0), L.s(1), L.iarg(2)) else 1)


# ======================================================================= memory mapping

PROT_WRITE, MAP_SHARED, MAP_FIXED, MAP_ANON = 2, 1, 0x10, 0x1000
MAP_FAILED = MASK64


@libc("mmap")
def _mmap(L):
    addr, length, prot, flags, fd, off = L.arg(0), L.arg(1), L.iarg(2), L.iarg(3), L.iarg(4), L.sarg(5)
    try:
        base = L.m.map_anon(length, addr if flags & MAP_FIXED else 0)
    except Exception:  # noqa: BLE001 - out of emulated memory
        L.set_errno(12)
        return L.ret(MAP_FAILED)
    if not flags & MAP_ANON and fd >= 0:
        f = L.fds.get(fd)
        if f is None:
            L.m.unmap(base, length)
            return _fail(L, EBADF, MAP_FAILED)
        try:
            with open(f.name, "rb") as fh:
                fh.seek(off)
                L.m.write(base, fh.read(length))
        except OSError as e:
            L.m.unmap(base, length)
            L.errno_from(e)
            return L.ret(MAP_FAILED)
        if flags & MAP_SHARED and prot & PROT_WRITE:
            L.data.setdefault("shared_maps", {})[base] = (f.name, off, length)
    L.ret(base)


@libc("munmap")
def _munmap(L):
    base, length = L.arg(0), L.arg(1)
    shared = L.data.get("shared_maps", {}).pop(base, None)
    if shared:
        name, off, n = shared
        try:
            with open(name, "r+b") as fh:
                fh.seek(off)
                fh.write(L.m.read(base, min(n, length)))
        except OSError:
            pass
    L.m.unmap(base, length)
    L.ret(0)


@libc("mprotect", "madvise", "posix_madvise", "msync", "mlock", "munlock", "minherit")
def _mprotect(L):
    L.ret(0)


@libc("vm_page_size")
def _vm_page_size(L):
    L.ret(0x4000)


# ======================================================================= signals, limits, priorities

@libc("raise")
def _raise(L):
    from .runtime import GuestExit

    sig = L.iarg(0)
    handlers = L.data.get("sig_handlers", {})
    h = handlers.get(sig, 0)
    if h > 1:
        L.m.call(h, sig)
        return L.ret(0)
    if h == 1 or sig in (13, 18, 20, 23, 28, 29):  # SIG_IGN, or ignored by default
        return L.ret(0)
    L.flush_all()
    if sig == 6:
        L.err.write(b"Abort trap: 6\n")
    raise GuestExit(128 + sig)


@libc("signal")
def _signal(L):
    handlers = L.data.setdefault("sig_handlers", {})
    old = handlers.get(L.iarg(0), 0)
    handlers[L.iarg(0)] = L.arg(1)
    L.ret(old)


@libc("sigaction")
def _sigaction(L):
    handlers = L.data.setdefault("sig_handlers", {})
    sig, new, old = L.iarg(0), L.arg(1), L.arg(2)
    if old:
        L.m.write(old, struct.pack("<QII", handlers.get(sig, 0), 0, 0))
    if new:
        handlers[sig] = L.m.u64(new)
    L.ret(0)


@libc("sigprocmask", "pthread_sigmask", "sigemptyset", "sigfillset", "sigaddset", "sigdelset",
      "sigaltstack", "siginterrupt", "sigsuspend")
def _sigmask(L):
    if L.stub_kind in ("sigemptyset", "sigfillset") and L.arg(0):
        L.m.write(L.arg(0), struct.pack("<I", 0 if L.stub_kind == "sigemptyset" else 0xFFFFFFFF))
    L.ret(0)


@libc("sigpending")
def _sigpending(L):
    L.m.write(L.arg(0), struct.pack("<I", 0))   # nothing is ever pending
    L.ret(0)


@libc("sigismember")
def _sigismember(L):
    L.ret(0)


@libc("kill", "killpg")
def _kill(L):
    if L.iarg(0) in (0, os.getpid()) or L.iarg(0) == L.data.get("pid"):
        if L.iarg(1) == 0:
            return L.ret(0)
        L.m.set_x(0, L.arg(1))
        return _raise(L)
    _fail(L, EPERM)


@libc("alarm")
def _alarm(L):
    L.ret(0)


@libc("pause")
def _pause(L):
    from .runtime import GuestExit

    raise GuestExit(0)


@libc("getrlimit")
def _getrlimit(L):
    res = L.iarg(0)
    cur = {3: 8 << 20, 8: 256, 2: MASK64 >> 1}.get(res, MASK64 >> 1)  # STACK, NOFILE, DATA
    L.m.write(L.arg(1), struct.pack("<QQ", cur, MASK64 >> 1 if res != 8 else 10240))
    L.ret(0)


@libc("setrlimit", "setpriority", "setpgid", "setsid", "setuid", "setgid", "seteuid", "setegid",
      "setreuid", "setregid", "setgroups", "initgroups", "nice")
def _set_ok(L):
    L.ret(0)


@libc("getpriority", "getpgrp", "getsid", "getpgid")
def _get_zero(L):
    L.ret(0 if L.stub_kind == "getpriority" else os.getpid())


@libc("getppid")
def _getppid(L):
    L.ret(os.getppid() if hasattr(os, "getppid") else 1)


@libc("getgroups")
def _getgroups(L):
    if L.iarg(0) > 0:
        L.m.write(L.arg(1), struct.pack("<I", 20))
    L.ret(1)


@libc("getrusage")
def _getrusage(L):
    t = time.process_time()
    blob = struct.pack("<qiiqi4x", int(t), int((t % 1) * 1e6), 0, 0, 0) + b"\0" * 128
    L.m.write(L.arg(1), blob[:144])
    L.ret(0)


@libc("times")
def _times(L):
    t = int(time.process_time() * 100)
    if L.arg(0):
        L.m.write(L.arg(0), struct.pack("<QQQQ", t, 0, 0, 0))
    L.ret(int(time.monotonic() * 100))


@libc("ttyname")
def _ttyname(L):
    key = "ttyname"
    if key not in L.data:
        L.data[key] = L.new_cstr(b"/dev/ttys000")
    L.ret(L.data[key])


@libc("ctermid")
def _ctermid(L):
    p = L.arg(0) or L.data.setdefault("ctermid", L.malloc_(16))
    L.m.write(p, b"/dev/tty\0")
    L.ret(p)


# ======================================================================= system information

def _sysctl_value(name: str):
    ncpu = os.cpu_count() or 1
    try:
        mem = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        mem = 8 << 30
    ints = {"hw.ncpu": ncpu, "hw.activecpu": ncpu, "hw.physicalcpu": ncpu, "hw.logicalcpu": ncpu,
            "hw.physicalcpu_max": ncpu, "hw.logicalcpu_max": ncpu, "hw.perflevel0.physicalcpu": ncpu,
            "hw.perflevel0.logicalcpu": ncpu, "hw.nperflevels": 1, "hw.pagesize": 16384,
            "hw.cachelinesize": 128, "hw.l1dcachesize": 65536, "hw.l2cachesize": 4 << 20,
            "hw.byteorder": 1234, "kern.argmax": 1 << 20, "kern.maxfilesperproc": 10240,
            "hw.cpufamily": 0x8765EDEA, "hw.cputype": 0x0100000C, "hw.cpusubtype": 2,
            "kern.osrevision": 199506, "hw.optional.arm64": 1, "hw.optional.neon": 1,
            "hw.optional.floatingpoint": 1, "hw.optional.AdvSIMD": 1, "hw.optional.armv8_crc32": 1,
            "hw.optional.arm.FEAT_CRC32": 1, "hw.optional.arm.FEAT_LSE": 1, "hw.optional.armv8_1_atomics": 1,
            "hw.optional.arm.FEAT_AES": 1, "hw.optional.arm.FEAT_SHA256": 1, "hw.optional.arm.FEAT_PMULL": 1,
            "hw.optional.arm.FEAT_SHA1": 1, "kern.hv_vmm_present": 0, "sysctl.proc_translated": 0,
            "kern.secure_kernel": 0, "hw.memsize": mem, "hw.memsize_usable": mem}
    if name in ints:
        return ints[name], 8 if name.startswith("hw.memsize") else 4
    strs = {"kern.ostype": b"Darwin", "kern.osrelease": b"24.0.0", "kern.osproductversion": b"15.0",
            "kern.version": b"Darwin Kernel Version 24.0.0", "hw.machine": b"arm64", "hw.model": b"Mac14,2",
            "machdep.cpu.brand_string": b"Apple M2 (emulated by mactowin)", "kern.hostname":
            platform.node().encode() or b"localhost", "kern.osversion": b"24A335",
            "user.cs_path": b"/usr/bin:/bin:/usr/sbin:/sbin"}
    if name in strs:
        return strs[name] + b"\0", None
    if name.startswith("hw.optional."):
        return 0, 4
    return None


def _sysctl_answer(L, value, out: int, outlen_ptr: int) -> None:
    val, size = value
    data = struct.pack("<Q" if size == 8 else "<i", val) if size else val
    if outlen_ptr:
        have = L.m.u64(outlen_ptr)
        if out:
            if have < len(data) and size is None:
                L.m.put_u64(outlen_ptr, len(data))
                return _fail(L, 12)
            if size == 8 and have == 4:
                data = struct.pack("<i", min(val, 0x7FFFFFFF))
            L.m.write(out, data[:max(have, 0)])
        L.m.put_u64(outlen_ptr, len(data))
    L.ret(0)


@libc("sysctlbyname")
def _sysctlbyname(L):
    value = _sysctl_value(L.s(0).decode("utf-8", "replace"))
    if value is None:
        return _fail(L, ENOENT)
    _sysctl_answer(L, value, L.arg(1), L.arg(2))


_MIB = {(6, 3): "hw.ncpu", (6, 25): "hw.activecpu", (6, 24): "hw.memsize", (6, 7): "hw.pagesize",
        (6, 1): "hw.machine", (6, 2): "hw.model", (1, 1): "kern.ostype", (1, 2): "kern.osrelease",
        (1, 4): "kern.version", (1, 8): "kern.argmax", (1, 10): "kern.hostname", (1, 3): "kern.osrevision",
        (8, 1): "user.cs_path"}


@libc("sysctl")
def _sysctl(L):
    mib, n = L.arg(0), L.iarg(1)
    key = tuple(struct.unpack(f"<{n}i", L.m.read(mib, 4 * n))) if 0 < n <= 8 else ()
    if key[:2] == (1, 14):  # KERN_PROC: report "not being debugged"
        if L.arg(2):
            L.m.write(L.arg(2), b"\0" * min(L.m.u64(L.arg(3)), 648))
        return L.ret(0)
    if key[:2] == (1, 49):  # KERN_PROCARGS2
        return _fail(L, EINVAL)
    name = _MIB.get(key[:2])
    value = _sysctl_value(name) if name else None
    if value is None:
        return _fail(L, ENOENT)
    _sysctl_answer(L, value, L.arg(2), L.arg(3))


@libc("sysctlnametomib")
def _sysctlnametomib(L):
    name = L.s(0).decode()
    for k, v in _MIB.items():
        if v == name:
            L.m.write(L.arg(1), struct.pack("<2i", *k))
            L.m.put_u64(L.arg(2), 2)
            return L.ret(0)
    _fail(L, ENOENT)


@libc("uname")
def _uname(L):
    fields = [b"Darwin", platform.node().encode() or b"localhost", b"24.0.0",
              b"Darwin Kernel Version 24.0.0 (mactowin)", b"arm64"]
    L.m.write(L.arg(0), b"".join(f[:255].ljust(256, b"\0") for f in fields))
    L.ret(0)


@libc("pathconf", "fpathconf")
def _pathconf(L):
    # _PC_LINK_MAX 1, _PC_MAX_CANON 2, _PC_MAX_INPUT 3, _PC_NAME_MAX 4, _PC_PATH_MAX 5, _PC_PIPE_BUF 6
    L.ret({1: 32767, 2: 1024, 3: 1024, 4: 255, 5: 1024, 6: 512}.get(L.iarg(1), 0))


@libc("getloadavg")
def _getloadavg(L):
    n = L.iarg(1)
    L.m.write(L.arg(0), struct.pack(f"<{n}d", *([0.5] * n)))
    L.ret(n)


@libc("getdtablesize")
def _getdtablesize(L):
    L.ret(10240)


@libc("getpagesize")
def _getpagesize(L):
    L.ret(16384)


@libc("sysconf")
def _sysconf(L):
    name = L.iarg(0)
    ncpu = os.cpu_count() or 1
    L.ret({29: 16384, 47: 16384, 57: ncpu, 58: ncpu, 5: 10240, 1: 1 << 20, 3: 100, 2: 128, 26: 128,
           71: 1024, 70: 1024, 200: (8 << 30) // 16384}.get(name, MASK64))


# ======================================================================= users and groups

def _put_passwd(L, buf: int, name: bytes, uid: int, home: bytes) -> int:
    strs = [name, b"*", b"", home, b"/bin/zsh", name]
    ptrs = []
    for s in strs:
        p = L.new_cstr(s)
        ptrs.append(p)
    # struct passwd: name, passwd, uid, gid, change, class, gecos, dir, shell, expire
    L.m.write(buf, struct.pack("<QQIIqQQQQq4x", ptrs[0], ptrs[1], uid, 20, 0, ptrs[2], ptrs[5], ptrs[3],
                               ptrs[4], 0)[:72])
    return buf


def _user():
    name = (os.environ.get("USER") or os.environ.get("USERNAME") or "user").encode()
    return name, guest_path(os.path.expanduser("~"))


@libc("getpwuid_r", "getpwnam_r")
def _getpw_r(L):
    name, home = _user()
    if L.stub_kind == "getpwnam_r" and L.s(0) != name:
        L.m.put_u64(L.arg(4), 0)
        return L.ret(0)
    _put_passwd(L, L.arg(1), name, 501, home)
    L.m.put_u64(L.arg(4), L.arg(1))
    L.ret(0)


@libc("getpwnam")
def _getpwnam(L):
    name, home = _user()
    if L.s(0) != name:
        return L.ret(0)
    buf = L.data.get("pw_static") or L.data.setdefault("pw_static", L.malloc_(80))
    L.ret(_put_passwd(L, buf, name, 501, home))


@libc("getgrnam_r", "getgrgid_r")
def _getgr_r(L):
    buf = L.arg(1)
    name = L.new_cstr(b"staff")
    members = L.malloc_(8)
    L.m.put_u64(members, 0)
    L.m.write(buf, struct.pack("<QQI4xQ", name, L.new_cstr(b"*"), 20, members))
    L.m.put_u64(L.arg(4), buf)
    L.ret(0)


@libc("getgrnam")
def _getgrnam(L):
    buf = L.data.get("gr_static") or L.data.setdefault("gr_static", L.malloc_(32))
    members = L.malloc_(8)
    L.m.put_u64(members, 0)
    L.m.write(buf, struct.pack("<QQI4xQ", L.new_cstr(L.s(0)), L.new_cstr(b"*"), 20, members))
    L.ret(buf)


@libc("getlogin")
def _getlogin(L):
    L.ret(L.data.get("login") or L.data.setdefault("login", L.new_cstr(_user()[0])))


@libc("getlogin_r")
def _getlogin_r(L):
    L.m.write(L.arg(0), _user()[0][:L.arg(1) - 1] + b"\0")
    L.ret(0)


@libc("ptrace")
def _ptrace(L):
    L.ret(0)




@libc("issetugid")
def _issetugid(L):
    L.ret(0)


# ======================================================================= math and numbers

@libc("frexp")
def _frexp(L):
    mant, exp = math.frexp(L.m.d(0))
    _put_i32(L, L.arg(0), exp)
    L.m.set_d(0, mant)


@libc("ldexp", "scalbn")
def _ldexp(L):
    try:
        L.m.set_d(0, math.ldexp(L.m.d(0), L.iarg(0)))
    except OverflowError:
        L.m.set_d(0, math.copysign(math.inf, L.m.d(0)))


@libc("modf")
def _modf(L):
    v = L.m.d(0)
    frac, whole = math.modf(v)
    L.m.write(L.arg(0), struct.pack("<d", whole))
    L.m.set_d(0, frac)


@libc("fmin", "fmax")
def _fminmax(L):
    a, b = L.m.d(0), L.m.d(1)
    if math.isnan(a):
        r = b
    elif math.isnan(b):
        r = a
    else:
        r = min(a, b) if L.stub_kind == "fmin" else max(a, b)
    L.m.set_d(0, r)


@libc("expm1", "log1p", "asinh", "acosh", "atanh", "erf", "erfc", "tgamma", "lgamma", "exp2", "nearbyint",
      "rint")
def _math_extra(L):
    fn = {"expm1": math.expm1, "log1p": math.log1p, "asinh": math.asinh, "acosh": math.acosh,
          "atanh": math.atanh, "erf": math.erf, "erfc": math.erfc, "tgamma": math.gamma,
          "lgamma": math.lgamma, "exp2": lambda v: 2.0 ** v, "nearbyint": lambda v: float(round(v)),
          "rint": lambda v: float(round(v))}[L.stub_kind]
    try:
        L.m.set_d(0, float(fn(L.m.d(0))))
    except (ValueError, OverflowError):
        L.m.set_d(0, math.nan)


@libc("lround", "llround", "lrint", "llrint")
def _lround(L):
    v = L.m.d(0)
    r = math.floor(v + 0.5) if v >= 0 else -math.floor(-v + 0.5)
    if L.stub_kind.endswith("rint"):
        r = round(v)
    L.ret(int(r))


@libc("copysign")
def _copysign(L):
    L.m.set_d(0, math.copysign(L.m.d(0), L.m.d(1)))


@libc("remainder")
def _remainder(L):
    try:
        L.m.set_d(0, math.remainder(L.m.d(0), L.m.d(1)))
    except ValueError:
        L.m.set_d(0, math.nan)


def _f(L, i):
    import unicorn.arm64_const as A

    raw = L.m.uc.reg_read(getattr(A, f"UC_ARM64_REG_S{i}")) & 0xFFFFFFFF
    return struct.unpack("<f", struct.pack("<I", raw))[0]


for _name, _fn in {"sqrtf": math.sqrt, "sinf": math.sin, "cosf": math.cos, "tanf": math.tan, "fabsf": abs,
                   "floorf": math.floor, "ceilf": math.ceil, "logf": math.log, "expf": math.exp,
                   "log10f": math.log10, "log2f": math.log2, "atanf": math.atan, "roundf": round,
                   "truncf": math.trunc, "asinf": math.asin, "acosf": math.acos}.items():
    def _mk(fn):
        def impl(L):
            try:
                L.m.set_s(0, float(fn(_f(L, 0))))
            except (ValueError, OverflowError):
                L.m.set_s(0, math.nan)
        return impl
    libc(_name)(_mk(_fn))


@libc("powf")
def _powf(L):
    try:
        L.m.set_s(0, math.pow(_f(L, 0), _f(L, 1)))
    except (ValueError, OverflowError):
        L.m.set_s(0, math.nan)


@libc("atan2f")
def _atan2f(L):
    L.m.set_s(0, math.atan2(_f(L, 0), _f(L, 1)))


@libc("fmodf")
def _fmodf(L):
    try:
        L.m.set_s(0, math.fmod(_f(L, 0), _f(L, 1)))
    except ValueError:
        L.m.set_s(0, math.nan)


def _i128(lo: int, hi: int, signed: bool) -> int:
    v = (hi << 64) | lo
    return v - (1 << 128) if signed and hi >> 63 else v


def _ret128(L, v: int) -> None:
    v &= (1 << 128) - 1
    L.m.set_x(0, v & MASK64)
    L.m.set_x(1, v >> 64)


def _trunc_div(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


@libc("__divti3", "__udivti3", "__modti3", "__umodti3", "__multi3")
def _ti3(L):
    kind = L.stub_kind
    signed = kind in ("__divti3", "__modti3", "__multi3")
    a, b = _i128(L.arg(0), L.arg(1), signed), _i128(L.arg(2), L.arg(3), signed)
    if kind == "__multi3":
        return _ret128(L, a * b)
    if b == 0:
        return _ret128(L, 0)
    q = _trunc_div(a, b)
    _ret128(L, q if "div" in kind else a - q * b)


# ======================================================================= misc libc

@libc("localeconv")
def _localeconv(L):
    lc = L.data.get("lconv")
    if lc is None:
        dot, empty = L.new_cstr(b"."), L.new_cstr(b"")
        lc = L.data["lconv"] = L.malloc_(96)
        L.m.write(lc, struct.pack("<10Q", dot, empty, empty, empty, empty, empty, empty, empty, empty, empty)
                  + bytes([127] * 14) + b"\0" * 2)
    L.ret(lc)


@libc("getentropy")
def _getentropy(L):
    L.m.write(L.arg(0), os.urandom(L.arg(1)))
    L.ret(0)


@libc("arc4random_buf")
def _arc4random_buf(L):
    L.m.write(L.arg(0), os.urandom(L.arg(1)))


@libc("CCRandomGenerateBytes", "SecRandomCopyBytes")
def _cc_random(L):
    if L.stub_kind == "SecRandomCopyBytes":
        L.m.write(L.arg(2), os.urandom(L.arg(1)))
    else:
        L.m.write(L.arg(0), os.urandom(L.arg(1)))
    L.ret(0)


@libc("backtrace")
def _backtrace(L):
    L.ret(0)


@libc("backtrace_symbols")
def _backtrace_symbols(L):
    L.ret(L.malloc_(8 * max(L.iarg(1), 1)))


@libc("backtrace_symbols_fd")
def _backtrace_symbols_fd(L):
    pass


@libc("strsignal")
def _strsignal(L):
    names = {1: b"Hangup", 2: b"Interrupt", 3: b"Quit", 6: b"Abort trap", 9: b"Killed", 11:
             b"Segmentation fault", 13: b"Broken pipe", 14: b"Alarm clock", 15: b"Terminated"}
    L.ret(L.new_cstr(names.get(L.iarg(0), b"Unknown signal")))


@libc("psignal")
def _psignal(L):
    L.err.write(L.s(1) + b": signal %d\n" % L.iarg(0))


@libc("strerror")
def _strerror(L):
    from .errnos import strerror as darwin_strerror

    e = L.iarg(0)
    msg = darwin_strerror(e)
    key = "strerror:%d" % e
    if key not in L.data:
        L.data[key] = L.new_cstr(msg.encode())
    L.ret(L.data[key])


@libc("strtoll", "strtoq", "strtoimax")
def _strtoll(L):
    from .libsystem import _strtol

    _strtol(L)


@libc("strtoull", "strtoul", "strtouq", "strtoumax")
def _strtoull(L):
    from .libsystem import _strtol

    _strtol(L)


@libc("reallocf")
def _reallocf(L):
    from .libsystem import _realloc

    _realloc(L)


@libc("valloc")
def _valloc(L):
    p = L.malloc_(L.arg(0) + 0x4000)
    L.ret((p + 0x3FFF) & ~0x3FFF)


@libc("aligned_alloc")
def _aligned_alloc(L):
    align, size = L.arg(0), L.arg(1)
    p = L.malloc_(size + align)
    L.ret((p + align - 1) & ~(align - 1))


@libc("ffs", "ffsl", "ffsll")
def _ffs(L):
    v = L.arg(0) & (0xFFFFFFFF if L.stub_kind == "ffs" else MASK64)
    L.ret((v & -v).bit_length())


@libc("fls", "flsl", "flsll")
def _fls(L):
    L.ret((L.arg(0) & (0xFFFFFFFF if L.stub_kind == "fls" else MASK64)).bit_length())


@libc("labs", "llabs", "imaxabs")
def _labs(L):
    L.ret(abs(L.sarg(0)))


@libc("div")
def _div(L):
    a, b = L.iarg(0), L.iarg(1)
    q = _trunc_div(a, b) if b else 0
    L.ret(((a - q * b) & 0xFFFFFFFF) << 32 | (q & 0xFFFFFFFF))


@libc("ldiv", "lldiv")
def _ldiv(L):
    a, b = L.sarg(0), L.sarg(1)
    q = _trunc_div(a, b) if b else 0
    L.m.set_x(0, q)
    L.m.set_x(1, a - q * b)


@libc("random")
def _random(L):
    L.ret(L.rng.getrandbits(31))


@libc("srandom", "srandomdev", "srand48", "seed48")
def _srandom(L):
    L.rng.seed(L.arg(0))


@libc("drand48", "erand48")
def _drand48(L):
    L.m.set_d(0, L.rng.random())


@libc("lrand48", "mrand48", "nrand48", "jrand48")
def _lrand48(L):
    L.ret(L.rng.getrandbits(31))


@libc("getline_unlocked", "fgetln")
def _fgetln(L):
    f = L.files.get(L.arg(0))
    if f is None:
        return L.ret(0)
    from .libsystem import _read_bytes

    line = b""
    while not line.endswith(b"\n"):
        c = _read_bytes(L, f, 1)
        if not c:
            break
        line += c
    if not line:
        return L.ret(0)
    buf = L.data.get("fgetln_buf")
    size = L.data.get("fgetln_size", 0)
    if buf is None or size < len(line):
        buf = L.malloc_(len(line) + 64)
        L.data["fgetln_buf"], L.data["fgetln_size"] = buf, len(line) + 64
    L.m.write(buf, line)
    L.m.put_u64(L.arg(1), len(line))
    L.ret(buf)


@libc("fpurge", "__fpurge")
def _fpurge(L):
    L.ret(0)


@libc("ttyslot")
def _ttyslot(L):
    L.ret(0)


@libc("isatty")
def _isatty(L):
    f = L.fds.get(L.iarg(0))
    try:
        ok = f is not None and f.fh is not None and f.fh.isatty()
    except (OSError, AttributeError, ValueError):
        ok = False
    if not ok:
        L.set_errno(ENOTTY)
    L.ret(1 if ok else 0)


@libc("tcflush", "tcdrain", "tcsendbreak", "tcflow", "cfsetispeed", "cfsetospeed", "cfsetspeed")
def _termios(L):
    L.ret(0)


@libc("cfgetispeed", "cfgetospeed")
def _cfget(L):
    L.ret(38400)


# ======================================================================= <err.h>: err, warn and friends

def _err_message(L, fmt_reg: int, va, code) -> None:
    from .errnos import strerror as darwin_strerror

    prog = L.m.cstr(L.m.u64(L.data["___progname"]))
    text = prog + b": "
    if L.arg(fmt_reg):
        text += L.vformat(fmt_reg, va)
        if code is not None:
            text += b": "
    if code is not None:
        text += darwin_strerror(code).encode()
    L.flush_all()
    L.err.write(text + b"\n")
    L.err.flush()


def _errno_now(L) -> int:
    return _i32(L, L.errno_addr)


def _exit_with(L, code: int) -> None:
    from .runtime import GuestExit

    L.do_exit_handlers()
    L.flush_all()
    raise GuestExit(code & 0xFF)


@libc("warn")
def _warn(L):
    _err_message(L, 0, None, _errno_now(L))


@libc("warnx")
def _warnx(L):
    _err_message(L, 0, None, None)


@libc("vwarn")
def _vwarn(L):
    _err_message(L, 0, L.arg(1), _errno_now(L))


@libc("vwarnx")
def _vwarnx(L):
    _err_message(L, 0, L.arg(1), None)


@libc("warnc")
def _warnc(L):
    _err_message(L, 1, None, L.iarg(0))


@libc("err")
def _err(L):
    _err_message(L, 1, None, _errno_now(L))
    _exit_with(L, L.iarg(0))


@libc("errx")
def _errx(L):
    _err_message(L, 1, None, None)
    _exit_with(L, L.iarg(0))


@libc("verr")
def _verr(L):
    _err_message(L, 1, L.arg(2), _errno_now(L))
    _exit_with(L, L.iarg(0))


@libc("verrx")
def _verrx(L):
    _err_message(L, 1, L.arg(2), None)
    _exit_with(L, L.iarg(0))


@libc("errc")
def _errc(L):
    _err_message(L, 2, None, L.iarg(1))
    _exit_with(L, L.iarg(0))


@libc("memset_s")
def _memset_s(L):
    # memset_s(dest, destsz, ch, n): like memset, never optimized away
    dest, destsz, ch, n = L.arg(0), L.arg(1), L.iarg(2) & 0xFF, L.arg(3)
    if not dest:
        return L.ret(22)
    L.m.write(dest, bytes([ch]) * min(destsz, n))
    L.ret(0 if n <= destsz else 84)


@libc("timingsafe_bcmp")
def _timingsafe_bcmp(L):
    L.ret(0 if L.m.read(L.arg(0), L.arg(2)) == L.m.read(L.arg(1), L.arg(2)) else 1)

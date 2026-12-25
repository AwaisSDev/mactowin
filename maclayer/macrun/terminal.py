"""Terminal control for emulated programs: termios, select/poll on the console, window size.

macOS programs describe the terminal with Darwin's struct termios. Here it is translated to the
host's terminal: POSIX termios on Linux/macOS hosts, console modes on Windows (where VT input
mode makes arrow keys arrive as the escape sequences the program expects).
"""

from __future__ import annotations

import os
import shutil
import struct
import sys
import time

from .libsystem import EBADF, libc

ENOTTY = 25

# Darwin struct termios: tcflag_t (unsigned long) iflag, oflag, cflag, lflag; cc_t c_cc[20];
# speed_t (unsigned long) ispeed, ospeed  -> 72 bytes
TERMIOS = struct.Struct("<QQQQ20s4xQQ")
# Darwin flag bits
D_ICRNL, D_IXON, D_BRKINT, D_INPCK, D_ISTRIP = 0x100, 0x200, 0x2, 0x10, 0x20
D_OPOST, D_ONLCR = 0x1, 0x2
D_ECHO, D_ECHOE, D_ECHOK, D_ECHONL, D_ISIG, D_ICANON, D_IEXTEN = 0x8, 0x2, 0x4, 0x10, 0x80, 0x100, 0x400
D_CS8, D_CREAD = 0x300, 0x800
D_VMIN, D_VTIME = 16, 17
DEFAULT_CC = bytes([4, 0xFF, 0xFF, 0x7F, 23, 21, 18, 0xFF, 3, 28, 26, 25, 17, 19, 22, 15, 1, 0, 20, 0xFF])
DEFAULT = (D_ICRNL | D_IXON | D_BRKINT, D_OPOST | D_ONLCR, D_CS8 | D_CREAD,
           D_ECHO | D_ECHOE | D_ECHOK | D_ISIG | D_ICANON | D_IEXTEN, DEFAULT_CC, 38400, 38400)


def _host_is_tty(L, fd: int) -> bool:
    f = L.fds.get(fd)
    try:
        return f is not None and f.fh is not None and f.fh.isatty()
    except (OSError, ValueError, AttributeError):
        return False


def _state(L, fd: int):
    return L.data.setdefault("termios", {}).get(fd, DEFAULT)


def _apply(L, fd: int, iflag: int, oflag: int, lflag: int, cc: bytes) -> None:
    raw = not (lflag & D_ICANON)
    echo = bool(lflag & D_ECHO)
    if os.name == "nt":
        _apply_windows(fd, raw, echo, bool(lflag & D_ISIG))
        return
    try:
        import termios

        host_fd = L.fds[fd].fh.fileno()
        a = termios.tcgetattr(host_fd)
        a[0] = (a[0] | termios.ICRNL) if iflag & D_ICRNL else (a[0] & ~termios.ICRNL)
        a[0] = (a[0] | termios.IXON) if iflag & D_IXON else (a[0] & ~termios.IXON)
        a[1] = (a[1] | termios.OPOST) if oflag & D_OPOST else (a[1] & ~termios.OPOST)
        for d_bit, h_bit in ((D_ECHO, termios.ECHO), (D_ICANON, termios.ICANON), (D_ISIG, termios.ISIG),
                             (D_IEXTEN, termios.IEXTEN), (D_ECHONL, termios.ECHONL)):
            a[3] = (a[3] | h_bit) if lflag & d_bit else (a[3] & ~h_bit)
        a[6][termios.VMIN] = cc[D_VMIN]
        a[6][termios.VTIME] = cc[D_VTIME]
        termios.tcsetattr(host_fd, termios.TCSANOW, a)
    except (ImportError, OSError, KeyError, AttributeError, ValueError):
        pass


def _apply_windows(fd: int, raw: bool, echo: bool, isig: bool) -> None:
    try:
        import ctypes

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        h = k32.GetStdHandle(-10)  # STD_INPUT_HANDLE
        mode = ctypes.c_uint32()
        if not k32.GetConsoleMode(h, ctypes.byref(mode)):
            return
        m = mode.value
        ENABLE_PROCESSED_INPUT, ENABLE_LINE_INPUT, ENABLE_ECHO_INPUT, ENABLE_VT_INPUT = 0x1, 0x2, 0x4, 0x200
        m = (m & ~ENABLE_LINE_INPUT) if raw else (m | ENABLE_LINE_INPUT)
        m = (m | ENABLE_ECHO_INPUT) if echo and not raw else (m & ~ENABLE_ECHO_INPUT)
        m = (m | ENABLE_PROCESSED_INPUT) if isig else (m & ~ENABLE_PROCESSED_INPUT)
        m = (m | ENABLE_VT_INPUT) if raw else (m & ~ENABLE_VT_INPUT)
        k32.SetConsoleMode(h, m)
    except (OSError, AttributeError):
        pass


@libc("cfmakeraw")
def _cfmakeraw(L):
    iflag, oflag, cflag, lflag, cc, isp, osp = TERMIOS.unpack(L.m.read(L.arg(0), TERMIOS.size))
    iflag &= ~(D_ICRNL | D_IXON | D_BRKINT | D_INPCK | D_ISTRIP)
    oflag &= ~D_OPOST
    lflag &= ~(D_ECHO | D_ECHONL | D_ICANON | D_ISIG | D_IEXTEN)
    cc = bytearray(cc)
    cc[D_VMIN], cc[D_VTIME] = 1, 0
    L.m.write(L.arg(0), TERMIOS.pack(iflag, oflag, cflag | D_CS8, lflag, bytes(cc), isp, osp))


def restore_terminal(L) -> None:
    """Put the terminal back the way the program found it (called at exit)."""
    from . import ttys

    ttys.put_back(L)
    fd = L.data.get("termios_restore")                    # (Windows)
    if fd is not None:
        iflag, oflag, _c, lflag, cc = DEFAULT[:5]
        _apply(L, fd, iflag, oflag, lflag, cc)


# ======================================================================= readiness: select and poll

def _readable(L, fd: int) -> bool:
    f = L.fds.get(fd)
    if f is None or not f.readable:
        return False
    if f.unget:
        return True
    if fd != 0 and not getattr(f, "stream", False):
        return True  # regular files are always ready
    if hasattr(getattr(f.fh, "sock", None), "pending"):
        return f.fh.sock.pending() is not None
    try:
        if os.name == "nt" and not hasattr(f.fh, "sock"):
            if f.fh.isatty() and not hasattr(f.fh, "tty"):
                import msvcrt

                return bool(msvcrt.kbhit())
            return _pipe_has_data(f.fh.fileno())
        import select

        r, _w, _x = select.select([f.fh.fileno()], [], [], 0)
        return bool(r)
    except (OSError, ValueError, AttributeError, ImportError):
        return True


def pipe_waiting(host_fd: int):
    """How much there is to read in a pipe on Windows; 0: its other end is closed; None: nothing yet."""
    import ctypes
    import msvcrt

    there = ctypes.c_uint32()
    peek = ctypes.windll.kernel32.PeekNamedPipe                                  # type: ignore[attr-defined]
    if peek(ctypes.c_void_p(msvcrt.get_osfhandle(host_fd)), None, 0, None, ctypes.byref(there), None):    # type: ignore[attr-defined]
        return there.value or None
    return 0


def _pipe_has_data(host_fd: int) -> bool:
    try:
        import ctypes
        import msvcrt

        avail = ctypes.c_uint32()
        h = ctypes.c_void_p(msvcrt.get_osfhandle(host_fd))
        if ctypes.windll.kernel32.PeekNamedPipe(h, None, 0, None, ctypes.byref(avail), None):  # type: ignore
            return avail.value > 0
        return True  # not a pipe (e.g. a file): ready
    except (OSError, ImportError, AttributeError):
        return True


def _wait(L, ready, seconds, write) -> None:
    """For select and poll: once ready() counts something, or the time has passed, write() what came of it and return the
    count. Until then the thread is parked, and makes its call again."""
    from .signals import interrupts
    from .threads import _retrying

    S, t = L.m.sched, L.m.sched.current
    w = _retrying(t, "ready") or {"kind": "ready", "deadline": None if seconds is None else time.time() + seconds}
    while True:
        n, now = ready(), time.time()
        if n or w["deadline"] is not None and now >= w["deadline"]:
            t.wait = None
            write()
            return L.ret(n)
        if interrupts(L):
            t.wait = None
            L.set_errno(4)                                # EINTR
            return L.ret(-1)
        soon = min(now + 0.005, w["deadline"] or now + 1)
        if S.alive > 1 and L.forked is None:
            t.wait = w
            return S.block(soon)
        time.sleep(max(0.0, soon - now))


@libc("select", "__select", "select$DARWIN_EXTSN", "pselect")
def _select(L):
    from .watchers import writable

    nfds = L.iarg(0)
    rset, wset, eset, tv = L.arg(1), L.arg(2), L.arg(3), L.arg(4)
    nbytes = (max(nfds, 0) + 31) // 32 * 4

    def bits(addr):
        if not addr or not nbytes:
            return set()
        raw = int.from_bytes(L.m.read(addr, nbytes), "little")
        return {i for i in range(nfds) if raw >> i & 1}

    want_r, want_w = bits(rset), bits(wset)
    timeout = None
    if tv:
        sec, usec = struct.unpack("<qi", L.m.read(tv, 12))
        if L.stub_kind == "pselect":  # struct timespec
            sec, nsec = struct.unpack("<qq", L.m.read(tv, 16))
            usec = nsec // 1000
        timeout = sec + usec / 1e6
    out = {}

    def ready():
        out["r"] = {fd for fd in want_r if _readable(L, fd)}
        out["w"] = {fd for fd in want_w if writable(L, fd)}
        return len(out["r"]) + len(out["w"])

    def write():
        for addr, chosen in ((rset, out["r"]), (wset, out["w"]), (eset, set())):
            if addr and nbytes:
                L.m.write(addr, sum(1 << fd for fd in chosen).to_bytes(nbytes, "little"))
    _wait(L, ready, timeout, write)


@libc("poll")
def _poll(L):
    from .watchers import waiting, writable

    fds, n, timeout_ms = L.arg(0), L.iarg(1), L.iarg(2)
    entries = [struct.unpack("<ih", L.m.read(fds + 8 * i, 6)) for i in range(n)]
    result = {}

    def ready():
        count = 0
        for i, (fd, events) in enumerate(entries):
            rev = 0
            if fd >= 0:
                if fd not in L.fds:
                    rev = 0x20  # POLLNVAL
                else:
                    if events & 0x1 and _readable(L, fd):
                        rev |= 0x1  # POLLIN
                    if events & 0x4 and writable(L, fd):
                        rev |= 0x4  # POLLOUT
                    if rev & 0x1 and waiting(L, fd) == 0:
                        rev |= 0x10  # POLLHUP: the other end is closed
            result[i] = rev
            count += 1 if rev else 0
        return count

    def write():
        for i in range(n):
            L.m.write(fds + 8 * i + 6, struct.pack("<h", result.get(i, 0)))
    _wait(L, ready, None if timeout_ms < 0 else timeout_ms / 1000, write)


@libc("__darwin_check_fd_set_overflow")
def _check_fd_set(L):
    L.ret(1)


# ======================================================================= window size

@libc("ioctl")
def _ioctl(L):
    # the third argument is variadic: on the stack
    do_ioctl(L, L.iarg(0), L.arg(1) & 0xFFFFFFFF, L.m.u64(L.m.sp))


def do_ioctl(L, fd: int, req: int, argp: int) -> None:
    from . import ttys

    try:
        done = ttys.ioctl(L, L.fds.get(fd), req, argp) if ttys.is_terminal(L.fds.get(fd)) else None
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    if done is not None:
        return L.ret(done)
    if req == 0x40087468:  # TIOCGWINSZ
        if not _host_is_tty(L, fd) and not os.environ.get("COLUMNS"):
            L.set_errno(ENOTTY)
            return L.ret(-1)
        cols, rows = shutil.get_terminal_size((80, 24))
        L.m.write(argp, struct.pack("<HHHH", rows, cols, 0, 0))
        return L.ret(0)
    if req in (0x20007461, 0x80087467):  # TIOCSCTTY, TIOCSWINSZ
        return L.ret(0)
    if req in (0x20006601, 0x20006602, 0x8004667E):  # FIOCLEX, FIONCLEX, FIONBIO
        if fd not in L.fds:
            L.set_errno(EBADF)
            return L.ret(-1)
        if req == 0x8004667E:
            from .net import set_nonblocking

            set_nonblocking(L, fd, bool(struct.unpack("<i", L.m.read(argp, 4))[0]))
        return L.ret(0)
    L.set_errno(ENOTTY)
    L.ret(-1)


def flush_stdout(L) -> None:
    try:
        sys.stdout.flush()
    except (OSError, ValueError):
        pass

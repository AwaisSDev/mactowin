"""Terminals as Unix programs know them: pseudo-terminals, the terminal's settings as the host's kernel has them, sessions, process
groups and controlling terminals.

On a Unix host these are the host's own, translated: macOS numbers the settings' flags and control characters differently. What a
forked child asks for (a session, a group, a terminal) is noted, as there is no process yet to do it to; the program it becomes
gets it when it starts (see spawn in process.py and take_over in inherit.py)."""

from __future__ import annotations

import os
import re
import stat
import struct
from typing import Dict, List, Optional, Tuple

from .libsystem import EBADF, GuestFile, libc

ENOTTY, EINVAL, EPERM, ESRCH, EIO = 25, 22, 1, 3, 5
UNIX = os.name != "nt"
TERMIOS = struct.Struct("<QQQQ20s4xQQ")                       # Darwin's: input, output, control and local flags, characters, two speeds
SETTINGS = "MACTOWIN_TERMINAL"                                # how a started program hears of its session (inherit.take_over)

if UNIX:
    import fcntl
    import termios

    # (macOS's bit, the host's bit), for each of the four words of flags
    _T = lambda *names: [(bit, getattr(termios, n)) for bit, n in names if hasattr(termios, n)]     # noqa: E731
    INPUT = _T((1, "IGNBRK"), (2, "BRKINT"), (4, "IGNPAR"), (8, "PARMRK"), (0x10, "INPCK"), (0x20, "ISTRIP"), (0x40, "INLCR"), (0x80, "IGNCR"),
               (0x100, "ICRNL"), (0x200, "IXON"), (0x400, "IXOFF"), (0x800, "IXANY"), (0x2000, "IMAXBEL"))
    OUTPUT = _T((1, "OPOST"), (2, "ONLCR"), (0x10, "OCRNL"), (0x20, "ONOCR"), (0x40, "ONLRET"))
    CONTROL = _T((0x400, "CSTOPB"), (0x800, "CREAD"), (0x1000, "PARENB"), (0x2000, "PARODD"), (0x4000, "HUPCL"), (0x8000, "CLOCAL"))
    LOCAL = _T((1, "ECHOKE"), (2, "ECHOE"), (4, "ECHOK"), (8, "ECHO"), (0x10, "ECHONL"), (0x20, "ECHOPRT"), (0x40, "ECHOCTL"), (0x80, "ISIG"),
               (0x100, "ICANON"), (0x400, "IEXTEN"), (0x400000, "TOSTOP"), (0x800000, "FLUSHO"), (0x20000000, "PENDIN"), (0x80000000, "NOFLSH"))
    UTF8, HOST_UTF8 = 0x4000, 0x4000                          # IUTF8, which Python does not name (Linux and macOS have the same number)
    SIZES = [(0, termios.CS5), (0x100, termios.CS6), (0x200, termios.CS7), (0x300, termios.CS8)]
    # where macOS keeps a control character, and the host
    CHARACTERS = [(at, getattr(termios, n)) for at, n in ((0, "VEOF"), (1, "VEOL"), (2, "VEOL2"), (3, "VERASE"), (4, "VWERASE"), (5, "VKILL"),
                                                          (6, "VREPRINT"), (8, "VINTR"), (9, "VQUIT"), (10, "VSUSP"), (12, "VSTART"), (13, "VSTOP"),
                                                          (14, "VLNEXT"), (15, "VDISCARD"), (16, "VMIN"), (17, "VTIME")) if hasattr(termios, n)]
    SPEEDS = {getattr(termios, f"B{n}"): n for n in (0, 50, 75, 110, 134, 150, 200, 300, 600, 1200, 1800, 2400, 4800, 9600, 19200, 38400, 57600,
                                                     115200, 230400) if hasattr(termios, f"B{n}")}


def is_terminal(f) -> bool:
    try:
        return f is not None and f.fh is not None and f.fh.isatty()
    except (OSError, ValueError, AttributeError):
        return False


# ======================================================================= the terminal's settings

def read_settings(fd: int) -> tuple:
    """macOS's struct termios for a terminal of the host, as TERMIOS packs it."""
    i, o, c, li, speed_in, speed_out, cc = termios.tcgetattr(fd)

    def ours(word, table):
        return sum(bit for bit, host in table if word & host)

    control = ours(c, CONTROL) | next((ours_ for ours_, host in SIZES if c & termios.CSIZE == host), 0x300)
    characters = bytearray(b"\xff" * 20)
    for at, host in CHARACTERS:
        v = cc[host]
        v = v if isinstance(v, int) else v[0]
        characters[at] = 0xFF if v == 0 and at not in (16, 17) else v              # (what is switched off is 0 on Linux)
    return (ours(i, INPUT) | (UTF8 if i & HOST_UTF8 else 0), ours(o, OUTPUT), control, ours(li, LOCAL), bytes(characters),
            SPEEDS.get(speed_in, 38400), SPEEDS.get(speed_out, 38400))


def write_settings(fd: int, values: tuple, when: int) -> None:
    now = termios.tcgetattr(fd)

    def theirs(word, table, old):
        for bit, host in table:
            old = old | host if word & bit else old & ~host
        return old

    now[0] = theirs(values[0], INPUT + [(UTF8, HOST_UTF8)], now[0])
    now[1] = theirs(values[1], OUTPUT, now[1])
    now[2] = theirs(values[2], CONTROL, now[2]) & ~termios.CSIZE | next(host for ours_, host in SIZES if ours_ == values[2] & 0x300)
    now[3] = theirs(values[3], LOCAL, now[3])
    raw = not values[3] & 0x100
    for at, host in CHARACTERS:
        if at in (16, 17):
            if raw:
                now[6][host] = values[4][at]                                       # (elsewhere these are VEOF's and VEOL's places)
        elif not (raw and host in (termios.VMIN, termios.VTIME)):
            now[6][host] = bytes([0 if values[4][at] == 0xFF else values[4][at]])
    termios.tcsetattr(fd, (termios.TCSANOW, termios.TCSADRAIN, termios.TCSAFLUSH)[when & 3 if when & 3 < 3 else 0], now)


# ======================================================================= names: /dev/ttys003 is the host's /dev/pts/3

def guest_name(host: str) -> str:
    m = re.fullmatch(r"/dev/pts/(\d+)", host)
    return f"/dev/ttys{int(m[1]):03d}" if m else host


def host_name(name: str) -> str:
    m = re.fullmatch(r"/dev/ttys(\d+)", name)
    return f"/dev/pts/{int(m[1])}" if m and UNIX and os.path.isdir("/dev/pts") else name


def new_descriptor(L, fd: int, name: str = "", wanted: Optional[int] = None) -> int:
    """A descriptor of the host's as one of the program's."""
    f = adopted(fd, name, True, True)
    n = L._next_fd() if wanted is None else wanted
    f.fd = n
    L.fds[n] = f
    return n


def adopted(fd: int, name: str, readable: bool, writable: bool) -> GuestFile:
    """An open file of the host's as the program's functions want it: a socket, a terminal or pipe, or a plain file."""
    import socket

    kind = os.fstat(fd).st_mode
    if stat.S_ISSOCK(kind):
        from .net import SocketFile

        sock = socket.socket(fileno=fd)
        if sock.family == socket.AF_UNIX:
            from .unix_sockets import Native

            sock = Native(sock.family, sock.type, fileno=sock.detach())
        fh = SocketFile(sock)
        name = "<socket>"
    else:
        way = {(True, False): "rb", (False, True): "wb"}.get((readable, writable), "r+b")
        fh = os.fdopen(fd, way, 0)
    f = GuestFile(fh, name or "?", readable, writable, -1)
    f.stream = not stat.S_ISREG(kind)
    return f


# ======================================================================= pseudo-terminals

def set_size(fd: int, size: bytes) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, size)


def _pair(L, settings: int, size: int) -> Optional[Tuple[int, int, str]]:
    """(master, slave, its name), as descriptors of the program's."""
    if not UNIX:
        rows, cols = struct.unpack("<HH", L.m.read(size, 4)) if size else (24, 80)
        try:
            return _windows_pair(L, cols, rows)
        except OSError as e:
            L.errno_from(e)
            return None
    try:
        master, slave = os.openpty()
    except OSError as e:
        L.errno_from(e)
        return None
    name = guest_name(os.ttyname(slave))
    if settings:
        write_settings(slave, TERMIOS.unpack(L.m.read(settings, TERMIOS.size)), 0)
    set_size(slave, L.m.read(size, 8) if size else struct.pack("<4H", 24, 80, 0, 0))
    m = new_descriptor(L, master, "/dev/ptmx")
    s = new_descriptor(L, slave, name)
    L.data.setdefault("pty-names", {})[id(L.fds[m])] = name
    return m, s, name


def _windows_pair(L, cols: int, rows: int, both: bool = True) -> Tuple[int, int, str]:
    from . import conpty

    numbers = []
    ends = conpty.pair(cols, rows)
    L.data.setdefault("ptys", {})[ends[0].tty] = ends[1]          # (to be opened by its name)
    for end in ends if both else ends[:1]:
        n = L._next_fd()
        f = L.fds[n] = GuestFile(end, end.tty if numbers else "/dev/ptmx", True, True, n)
        f.stream = True
        numbers.append(n)
    return numbers[0], numbers[-1], ends[0].tty


def slave_named(L, name: str):
    """On Windows: the slave of a pseudo-terminal of this program by its name, or None."""
    return L.data.get("ptys", {}).get(name)


@libc("openpty")
def _openpty(L):
    """(int *master, int *slave, char *name, const struct termios *, const struct winsize *)"""
    pair = _pair(L, L.arg(3), L.arg(4))
    if pair is None:
        return L.ret(-1)
    L.m.write(L.arg(0), struct.pack("<i", pair[0]))
    L.m.write(L.arg(1), struct.pack("<i", pair[1]))
    if L.arg(2):
        L.m.write(L.arg(2), pair[2].encode() + b"\0")
    L.ret(0)


@libc("forkpty")
def _forkpty(L):
    """(int *master, char *name, const struct termios *, const struct winsize *) -> as fork does"""
    from .forking import Parent

    out, name_at = L.arg(0), L.arg(1)
    pair = _pair(L, L.arg(2), L.arg(3))
    if pair is None:
        return L.ret(-1)
    master, slave, name = pair
    L.m.write(out, struct.pack("<i", master))
    if name_at:
        L.m.write(name_at, name.encode() + b"\0")
    L.flush_all()
    waiting = L.forked
    L.forked = Parent(L, memory=True)
    L.forked.outer = waiting
    L.forked.closes = (slave,)                                  # (the parent has no use for it)
    _login(L, slave)
    L.fds.pop(master, None)
    L.ret(0)


def _login(L, fd: int) -> None:
    """The terminal becomes the standard three files, and the one of a session of the child's own."""
    f = L.fds[fd]
    child = wishes(L)
    if child is not None:
        child["session"], child["terminal"] = True, True
    elif UNIX:
        _own_session()
        _take_terminal(f.fh.fileno())
    for n in (0, 1, 2):
        L.fds[n] = f
        L.cloexec.discard(n)
    if fd > 2:
        L.fds.pop(fd, None)


@libc("login_tty")
def _login_tty(L):
    if not is_terminal(L.fds.get(L.iarg(0))):
        L.set_errno(ENOTTY if L.iarg(0) in L.fds else EBADF)
        return L.ret(-1)
    _login(L, L.iarg(0))
    L.ret(0)


@libc("posix_openpt", "getpt")
def _posix_openpt(L):
    if not UNIX:
        try:
            return L.ret(_windows_pair(L, 80, 24, both=False)[0])
        except OSError as e:
            L.errno_from(e)
            return L.ret(-1)
    try:
        fd = os.open("/dev/ptmx", os.O_RDWR | getattr(os, "O_NOCTTY", 0))
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    n = new_descriptor(L, fd, "/dev/ptmx")
    L.ret(n)


def _slave_of(f) -> str:
    """The name of a master's other end."""
    if not is_terminal(f):
        raise OSError(ENOTTY, "Inappropriate ioctl for device")
    if not UNIX:
        return f.fh.tty
    if hasattr(os, "ptsname"):
        return guest_name(os.ptsname(f.fh.fileno()))
    number = struct.unpack("<i", fcntl.ioctl(f.fh.fileno(), 0x80045430, bytes(4)))[0]          # TIOCGPTN
    return f"/dev/ttys{number:03d}"


@libc("grantpt", "unlockpt")
def _grantpt(L):
    f = L.fds.get(L.iarg(0))
    if not is_terminal(f):
        L.set_errno(ENOTTY if f else EBADF)
        return L.ret(-1)
    if UNIX and L.stub_kind == "unlockpt" and os.path.isdir("/dev/pts"):
        try:
            fcntl.ioctl(f.fh.fileno(), 0x40045431, struct.pack("<i", 0))                       # TIOCSPTLCK
        except OSError as e:
            L.errno_from(e)
            return L.ret(-1)
    L.ret(0)


def _cell(L, key: str, text: str) -> int:
    at = L.data.setdefault(key, L.malloc_(128))
    L.m.write(at, text.encode()[:127] + b"\0")
    return at


@libc("ptsname")
def _ptsname(L):
    try:
        L.ret(_cell(L, "ptsname", _slave_of(L.fds.get(L.iarg(0)))))
    except OSError as e:
        L.errno_from(e)
        L.ret(0)


@libc("ptsname_r")
def _ptsname_r(L):
    try:
        name = _slave_of(L.fds.get(L.iarg(0))).encode() + b"\0"
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    L.m.write(L.arg(1), name[:L.arg(2)])
    L.ret(0)


def name_of(f) -> str:
    if not UNIX:
        return getattr(f.fh, "tty", "") or os.environ.get("MACTOWIN_TTY", "/dev/ttys000")
    try:
        return guest_name(os.ttyname(f.fh.fileno()))
    except (OSError, ValueError, AttributeError):
        return "/dev/ttys000"


@libc("ttyname")
def _ttyname(L):
    f = L.fds.get(L.iarg(0))
    if not is_terminal(f):
        L.set_errno(ENOTTY if f else EBADF)
        return L.ret(0)
    L.ret(_cell(L, "ttyname", name_of(f)))


@libc("ttyname_r")
def _ttyname_r(L):
    f = L.fds.get(L.iarg(0))
    if not is_terminal(f):
        return L.ret(ENOTTY if f else EBADF)
    name = name_of(f).encode() + b"\0"
    if len(name) > L.arg(2):
        return L.ret(34)                                        # ERANGE
    L.m.write(L.arg(1), name)
    L.ret(0)


@libc("isatty")
def _isatty(L):
    f = L.fds.get(L.iarg(0))
    yes = is_terminal(f)
    if not yes:
        L.set_errno(ENOTTY if f else EBADF)
    L.ret(1 if yes else 0)


# ======================================================================= sessions and process groups

def wishes(L) -> Optional[Dict[str, object]]:
    """What a forked child wants of the process it will be; None: this is a process already."""
    if L.forked is None:
        return None
    if getattr(L.forked, "wishes", None) is None:
        L.forked.wishes = {}
    return L.forked.wishes


def _own_session() -> bool:
    try:
        os.setsid()
        return True
    except OSError:
        return False


def _take_terminal(fd: int) -> None:
    try:
        fcntl.ioctl(fd, termios.TIOCSCTTY, 0)
    except OSError:
        pass


def start_as(settings: str) -> None:
    """In a new process: its session, terminal and group, as its parent's forked child wished."""
    import signal

    if not UNIX:
        return
    parts = settings.split(",")
    if "session" in parts:
        _own_session()
    group = next((p[6:] for p in parts if p.startswith("group=")), None)
    if group is not None:
        try:
            os.setpgid(0, int(group))
        except OSError:
            pass
    if "terminal" in parts:
        _take_terminal(0)
    if "front" in parts:
        before = signal.signal(signal.SIGTTOU, signal.SIG_IGN)
        try:
            os.tcsetpgrp(0, os.getpgrp())
        except OSError:
            pass
        signal.signal(signal.SIGTTOU, before)


def as_text(child: Optional[Dict[str, object]]) -> str:
    if not child:
        return ""
    parts: List[str] = [k for k in ("session", "terminal", "front") if child.get(k)]
    if child.get("group") is not None:
        parts.insert(1 if "session" in parts else 0, f"group={child['group']}")
    return ",".join(parts)


@libc("setsid")
def _setsid(L):
    child = wishes(L)
    if child is not None:
        child["session"] = True
        child.pop("group", None)
        return L.ret(os.getpid())
    if not UNIX:
        return L.ret(os.getpid())
    if not _own_session():
        L.set_errno(EPERM)
        return L.ret(-1)
    L.ret(os.getpid())


@libc("setpgid", "setpgrp")
def _setpgid(L):
    pid, group = (L.iarg(0), L.iarg(1)) if L.stub_kind == "setpgid" else (0, 0)
    child, me = wishes(L), os.getpid()
    if child is not None and pid in (0, me):
        child["group"] = 0 if group in (0, me) else group
        return L.ret(0)
    if not UNIX:
        return L.ret(0)
    try:
        os.setpgid(pid, group)
        L.ret(0)
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


@libc("getpgrp", "getpgid", "getsid")
def _getpgrp(L):
    pid = 0 if L.stub_kind == "getpgrp" else L.iarg(0)
    child = wishes(L) if L.forked is not None else None
    if child and pid in (0, os.getpid()) and (child.get("session") or child.get("group") == 0):
        return L.ret(os.getpid())
    if not UNIX:
        return L.ret(pid or os.getpid())
    try:
        L.ret(os.getsid(pid) if L.stub_kind == "getsid" else os.getpgid(pid))
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


@libc("tcgetpgrp")
def _tcgetpgrp(L):
    f = L.fds.get(L.iarg(0))
    if not is_terminal(f):
        L.set_errno(ENOTTY if f else EBADF)
        return L.ret(-1)
    if not UNIX:
        return L.ret(L.data.get("foreground", os.getpid()))
    try:
        L.ret(os.tcgetpgrp(f.fh.fileno()))
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


@libc("tcsetpgrp")
def _tcsetpgrp(L):
    f, group = L.fds.get(L.iarg(0)), L.iarg(1)
    if not is_terminal(f):
        L.set_errno(ENOTTY if f else EBADF)
        return L.ret(-1)
    child = wishes(L) if L.forked is not None else None
    if child is not None:
        child["front"] = True
        return L.ret(0)
    if not UNIX:
        L.data["foreground"] = group
        return L.ret(0)
    try:
        os.tcsetpgrp(f.fh.fileno(), group)
        L.ret(0)
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


@libc("tcgetsid")
def _tcgetsid(L):
    f = L.fds.get(L.iarg(0))
    if not is_terminal(f):
        L.set_errno(ENOTTY if f else EBADF)
        return L.ret(-1)
    L.ret(os.getsid(0) if UNIX else os.getpid())


# ======================================================================= settings and size, as functions and as ioctls

@libc("tcgetattr")
def _tcgetattr(L):
    from . import terminal

    f = L.fds.get(L.iarg(0))
    if not is_terminal(f):
        L.set_errno(ENOTTY if f else EBADF)
        return L.ret(-1)
    try:
        values = read_settings(f.fh.fileno()) if UNIX else terminal._state(L, L.iarg(0))
    except (OSError, termios.error if UNIX else OSError) as e:
        L.set_errno(getattr(e, "errno", None) or EIO)
        return L.ret(-1)
    L.m.write(L.arg(1), TERMIOS.pack(*values))
    L.ret(0)


@libc("tcsetattr")
def _tcsetattr(L):
    from . import terminal

    fd = L.iarg(0)
    f = L.fds.get(fd)
    if not is_terminal(f):
        L.set_errno(ENOTTY if f else EBADF)
        return L.ret(-1)
    values = TERMIOS.unpack(L.m.read(L.arg(2), TERMIOS.size))
    if not UNIX:
        L.data.setdefault("termios", {})[fd] = values
        if hasattr(f.fh, "tty"):                                # (one of a pair: the program in it sets the console itself)
            return L.ret(0)
        terminal._apply(L, fd, values[0], values[1], values[3], values[4])
        L.data.setdefault("termios_restore", fd)
        return L.ret(0)
    try:
        if fd <= 2 and "termios_found" not in L.data:
            L.data["termios_found"] = (fd, termios.tcgetattr(f.fh.fileno()))
        write_settings(f.fh.fileno(), values, L.iarg(1))
    except (OSError, termios.error) as e:
        L.set_errno(getattr(e, "errno", None) or (e.args[0] if e.args else EIO))
        return L.ret(-1)
    L.ret(0)


@libc("tcflush", "tcdrain", "tcsendbreak", "tcflow")
def _tcflush(L):
    f = L.fds.get(L.iarg(0))
    if not is_terminal(f):
        L.set_errno(ENOTTY if f else EBADF)
        return L.ret(-1)
    if UNIX:
        try:
            if L.stub_kind == "tcflush":                        # TCIFLUSH 1, TCOFLUSH 2, TCIOFLUSH 3
                termios.tcflush(f.fh.fileno(), {1: termios.TCIFLUSH, 2: termios.TCOFLUSH}.get(L.iarg(1), termios.TCIOFLUSH))
            elif L.stub_kind == "tcdrain" and L.m.sched.alive < 2:
                termios.tcdrain(f.fh.fileno())
        except termios.error:
            pass
    L.ret(0)


@libc("cfgetispeed", "cfgetospeed")
def _cfget(L):
    L.ret(L.m.u64(L.arg(0) + (56 if L.stub_kind == "cfgetispeed" else 64)))


@libc("cfsetispeed", "cfsetospeed", "cfsetspeed")
def _cfset(L):
    for name, at in (("cfsetospeed", 56), ("cfsetispeed", 64)):
        if L.stub_kind != name:
            L.m.put_u64(L.arg(0) + at, L.arg(1))
    L.ret(0)


def ioctl(L, f, request: int, at: int) -> Optional[int]:
    """A terminal's own requests: the result, or None if this is none of them. (Raises OSError.)"""
    names = {0x40487413: "get", 0x80487414: "set", 0x80487415: "set", 0x80487416: "set", 0x40087468: "size", 0x80087467: "resize",
             0x20007461: "take", 0x20007471: "leave", 0x40047477: "front", 0x80047476: "to front", 0x4004667F: "waiting",
             0x20007454: "grant", 0x20007452: "unlock", 0x40807453: "slave", 0x40047473: "queued", 0x40047463: "session", 0x80047410: "flush"}
    what = names.get(request)
    if what is None:
        return None
    if not is_terminal(f):
        if what == "waiting":
            return None
        raise OSError(ENOTTY, "Inappropriate ioctl for device")
    if not UNIX:
        if not hasattr(f.fh, "tty"):
            return None
        if what == "size":
            L.m.write(at, struct.pack("<4H", f.fh.size[1], f.fh.size[0], 0, 0))
        elif what == "resize":
            rows, cols = struct.unpack("<HH", L.m.read(at, 4))
            f.fh.resize(cols, rows)
        elif what == "slave":
            L.m.write(at, f.fh.tty.encode().ljust(128, b"\0"))
        elif what in ("take", "leave", "to front", "grant", "unlock", "flush"):
            pass
        else:
            return None
        return 0
    fd = f.fh.fileno()
    if what == "get":
        L.m.write(at, TERMIOS.pack(*read_settings(fd)))
    elif what == "set":
        write_settings(fd, TERMIOS.unpack(L.m.read(at, TERMIOS.size)), request & 3)
    elif what == "size":
        L.m.write(at, fcntl.ioctl(fd, termios.TIOCGWINSZ, bytes(8)))
    elif what == "resize":
        set_size(fd, L.m.read(at, 8))
    elif what == "take":
        child = wishes(L) if L.forked is not None else None
        if child is not None:
            child["terminal"] = True
        else:
            _take_terminal(fd)
    elif what == "front":
        L.m.write(at, struct.pack("<i", os.tcgetpgrp(fd)))
    elif what == "to front":
        os.tcsetpgrp(fd, struct.unpack("<i", L.m.read(at, 4))[0])
    elif what in ("waiting", "queued"):
        request_ = termios.FIONREAD if what == "waiting" else termios.TIOCOUTQ
        L.m.write(at, fcntl.ioctl(fd, request_, bytes(4)))
    elif what == "slave":
        L.m.write(at, _slave_of(f).encode().ljust(128, b"\0"))
    elif what == "session":
        L.m.write(at, struct.pack("<i", os.getsid(0)))
    return 0


def put_back(L) -> None:
    """At the program's end: a terminal it left without echo or lines gets them back, if nobody else will see to it."""
    found = L.data.get("termios_found")
    if not UNIX or found is None or os.environ.get("MACTOWIN_CHILD"):
        return
    fd, values = found
    try:
        now = termios.tcgetattr(fd)
        if not now[3] & termios.ICANON and values[3] & termios.ICANON and os.isatty(fd):
            termios.tcsetattr(fd, termios.TCSADRAIN, values)
    except (OSError, termios.error, ValueError):
        pass

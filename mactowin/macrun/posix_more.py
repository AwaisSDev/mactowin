"""More of libSystem: walking a tree of files (fts), names of protocols, services, hosts and interfaces, file
system figures, small string and number helpers, and the Mach calls that only programs' crash reporters make."""

from __future__ import annotations

import os
import socket
import stat as stat_
import struct
import time
from typing import List, Optional

from .libsystem import _write_stat, guest_path, libc

# ======================================================================= fts: a walk through directories

COMFOLLOW, LOGICAL, NOCHDIR, NOSTAT, PHYSICAL, SEEDOT, XDEV = 1, 2, 4, 8, 16, 32, 64
(D, DC, DEFAULT, DNR, DOT, DP, ERR, F, INIT, NS, NSOK, SL, SLNONE) = range(1, 14)
AGAIN, FOLLOW, NOINSTR, SKIP = 1, 2, 3, 4


class _Entry:
    """One file of a walk, and the FTSENT the program sees of it."""

    def __init__(self, L, walk: "_Walk", path: str, name: str, level: int, parent: Optional["_Entry"]):
        self.host, self.name, self.level, self.parent = path, name, level, parent
        self.guest = guest_path(path).decode("utf-8", "surrogateescape")
        self.children: Optional[List["_Entry"]] = None
        self.at, self.instruction, self.addr = 0, NOINSTR, 0
        self.info = NS
        self.classify(L, walk)

    def classify(self, L, walk: "_Walk", follow: bool = False) -> None:
        self.stat_result = None
        try:
            linked = os.path.islink(self.host)
            follows = walk.options & LOGICAL or follow or walk.options & COMFOLLOW and self.level == 0
            st = os.stat(self.host) if follows and linked and os.path.exists(self.host) else os.lstat(self.host)
        except OSError:
            self.info = NS
            return
        self.stat_result = st
        mode = st.st_mode
        self.info = D if stat_.S_ISDIR(mode) else F if stat_.S_ISREG(mode) else (SLNONE if follows else SL) if \
            stat_.S_ISLNK(mode) else DEFAULT

    def write(self, L) -> int:
        """fts_cycle, parent, link, number, pointer, accpath, path, errno, symfd, pathlen, namelen, ino, dev,
        nlink, level, info, flags, instr, statp, name[]"""
        m = L.m
        path, name = self.guest.encode("utf-8", "surrogateescape") + b"\0", self.name.encode("utf-8", "surrogateescape") + b"\0"
        if not self.addr:
            size = 104 + len(name) + 8
            self.addr = L.malloc_(size + len(path) + 144 + 16)
            self.name_at, self.path_at = self.addr + 104, self.addr + size
            self.stat_at = (self.path_at + len(path) + 15) & ~15
            m.write(self.name_at, name)
            m.write(self.path_at, path)
            m.write(self.addr, bytes(104))
        st = self.stat_result
        if st is not None:
            _write_stat(L, self.stat_at, st)
        number, pointer = m.u64(self.addr + 24), m.u64(self.addr + 32)          # the program's own
        m.write(self.addr, struct.pack(
            "<QQQQQQQiiHH4xQiHhHHH2xQ", 0, self.parent.addr if self.parent else 0, 0, number, pointer, self.path_at, self.path_at, 0, 0,
            min(len(path) - 1, 65535), min(len(name) - 1, 65535), st.st_ino & 0xFFFFFFFFFFFFFFFF if st else 0, 0,
            min(st.st_nlink, 65535) if st else 0, self.level, self.info, 0, self.instruction, self.stat_at if st else 0))
        return self.addr


class _Walk:
    def __init__(self, options: int, compare: int):
        self.options, self.compare = options, compare
        self.roots: List[_Entry] = []
        self.current: Optional[_Entry] = None
        self.root_at = 0
        self.entries: List[_Entry] = []


def _sorted(L, walk: _Walk, entries: List[_Entry]) -> List[_Entry]:
    if not walk.compare:
        return entries
    import functools

    cells = [L.malloc_(8), L.malloc_(8)]

    def compare(a: _Entry, b: _Entry) -> int:
        for cell, e in zip(cells, (a, b)):
            L.m.put_u64(cell, e.write(L))
        n = L.m.call(walk.compare, *cells) & 0xFFFFFFFF
        return n - (1 << 32) if n >> 31 else n
    out = sorted(entries, key=functools.cmp_to_key(compare))
    for c in cells:
        L.free_(c)
    return out


@libc("fts_open")
def _fts_open(L):
    # (char * const *paths, options, compare)
    walk = _Walk(L.arg(1) & 0xFFFFFFFF, L.arg(2))
    at = L.arg(0)
    while L.m.u64(at):
        path = L.m.map_path(L.m.cstr(L.m.u64(at)).decode("utf-8", "surrogateescape"))
        clean = path.rstrip("/") or path
        walk.roots.append(_Entry(L, walk, clean, os.path.basename(clean) or clean, 0, None))
        at += 8
    walk.roots = _sorted(L, walk, walk.roots)
    handle = L.malloc_(128)
    L.m.write(handle, bytes(128))
    L.__dict__.setdefault("walks", {})[handle] = walk
    L.ret(handle)


def _list(L, walk: _Walk, e: _Entry) -> List[_Entry]:
    if e.children is None:
        try:
            names = sorted(os.listdir(e.host))
        except OSError:
            e.info, e.children = DNR, []
            return []
        if walk.options & SEEDOT:
            names = [".", ".."] + names
        e.children = _sorted(L, walk, [_Entry(L, walk, os.path.join(e.host, n), n, e.level + 1, e) for n in names])
        for c in e.children:
            if c.name in (".", ".."):
                c.info = DOT
    return e.children


@libc("fts_read")
def _fts_read(L):
    walk = L.__dict__.get("walks", {}).get(L.arg(0))
    if walk is None:
        return L.ret(0)
    e = walk.current
    if e is None:
        e = walk.roots[0] if walk.roots else None
        walk.root_at = 0
    else:
        order, e.instruction = e.instruction, NOINSTR
        if order == AGAIN:
            e.classify(L, walk)
        elif order == FOLLOW and e.info in (SL, SLNONE):
            e.classify(L, walk, follow=True)
        elif e.info == D:
            inside = _list(L, walk, e) if order != SKIP else []
            if inside:
                e.at, e = 0, inside[0]
            elif e.info == D:                             # an empty one, or not to be entered
                e.info = DP
        else:
            up = e.parent
            if up is None:
                walk.root_at += 1
                e = walk.roots[walk.root_at] if walk.root_at < len(walk.roots) else None
            else:
                up.at += 1
                e = up.children[up.at] if up.at < len(up.children) else up
                if e is up:
                    up.info = DP
    walk.current = e
    if e is None:
        L.set_errno(0)
        return L.ret(0)
    walk.entries.append(e)
    L.ret(e.write(L))


@libc("fts_children")
def _fts_children(L):
    walk = L.__dict__.get("walks", {}).get(L.arg(0))
    if walk is None:
        return L.ret(0)
    found = walk.roots if walk.current is None else _list(L, walk, walk.current) if walk.current.info == D else []
    for a, b in zip(found, found[1:] + [None]):
        a.write(L)
        if b is not None:
            L.m.put_u64(a.addr + 16, b.write(L))          # fts_link
    L.ret(found[0].addr if found else 0)


@libc("fts_set")
def _fts_set(L):
    walk, at = L.__dict__.get("walks", {}).get(L.arg(0)), L.arg(1)
    if walk is not None and walk.current is not None and walk.current.addr == at:
        walk.current.instruction = L.arg(2) & 0xFFFFFFFF
    L.ret(0)


@libc("fts_close")
def _fts_close(L):
    walk = L.__dict__.get("walks", {}).pop(L.arg(0), None)
    if walk is not None:
        for e in {id(e): e for e in walk.entries}.values():
            if e.addr:
                L.free_(e.addr)
                e.addr = 0
        L.free_(L.arg(0))
    L.ret(0)


# ======================================================================= names on the network

def _kept(L, key, build) -> int:
    cells = L.__dict__.setdefault("netdb", {})
    if key not in cells:
        cells[key] = build()
    return cells[key]


def _strings(L, texts) -> int:
    """A NULL-terminated array of strings."""
    at = L.m.alloc_data(8 * (len(texts) + 1))
    for i, t in enumerate(texts):
        L.m.put_u64(at + 8 * i, _cstr(L, t))
    L.m.put_u64(at + 8 * len(texts), 0)
    return at


def _cstr(L, t) -> int:
    raw = (t if isinstance(t, bytes) else t.encode()) + b"\0"
    at = L.m.alloc_data(len(raw))
    L.m.write(at, raw)
    return at


_PROTOCOLS = {"ip": 0, "icmp": 1, "igmp": 2, "tcp": 6, "udp": 17, "ipv6": 41, "ipv6-icmp": 58, "sctp": 132}


def _protoent(L, name: str, number: int) -> int:
    def build():
        at = L.m.alloc_data(24)
        L.m.write(at, struct.pack("<QQi4x", _cstr(L, name), _strings(L, [name.upper()]), number))
        return at
    return _kept(L, ("proto", number), build)


@libc("getprotobynumber", "getprotobyname")
def _getproto(L):
    if L.stub_kind.endswith("number"):
        found = next(((n, v) for n, v in _PROTOCOLS.items() if v == L.iarg(0)), None)
    else:
        name = L.m.cstr(L.arg(0)).decode("latin-1").lower()
        found = (name, _PROTOCOLS[name]) if name in _PROTOCOLS else None
    L.ret(_protoent(L, *found) if found else 0)


@libc("getservbyname", "getservbyport")
def _getserv(L):
    protocol = L.m.cstr(L.arg(1)).decode("latin-1") if L.arg(1) else "tcp"
    try:
        if L.stub_kind.endswith("name"):
            name = L.m.cstr(L.arg(0)).decode("latin-1")
            port = socket.getservbyname(name, protocol)
        else:
            port = socket.ntohs(L.arg(0) & 0xFFFF)
            name = socket.getservbyport(port, protocol)
    except OSError:
        return L.ret(0)

    def build():
        at = L.m.alloc_data(32)
        L.m.write(at, struct.pack("<QQi4xQ", _cstr(L, name), _strings(L, []), socket.htons(port), _cstr(L, protocol)))
        return at
    L.ret(_kept(L, ("serv", port, protocol), build))


@libc("gethostbyname", "gethostbyname2")
def _gethost(L):
    name = L.m.cstr(L.arg(0)).decode("latin-1")
    try:
        _n, aliases, addresses = socket.gethostbyname_ex(name)
    except OSError:
        return L.ret(0)

    def build():
        lists = L.m.alloc_data(8 * (len(addresses) + 1))
        for i, a in enumerate(addresses):
            raw = L.m.alloc_data(4)
            L.m.write(raw, socket.inet_aton(a))
            L.m.put_u64(lists + 8 * i, raw)
        L.m.put_u64(lists + 8 * len(addresses), 0)
        at = L.m.alloc_data(32)
        L.m.write(at, struct.pack("<QQiiQ", _cstr(L, name), _strings(L, aliases), 2, 4, lists))
        return at
    L.ret(_kept(L, ("host", name, tuple(addresses)), build))


@libc("if_indextoname")
def _if_name(L):
    n = L.arg(0) & 0xFFFFFFFF
    name = {1: b"lo0", 2: b"en0"}.get(n)
    if name is None:
        return L.ret(0)
    L.m.write(L.arg(1), name + b"\0")
    L.ret(L.arg(1))


@libc("getifaddrs")
def _getifaddrs(L):
    """lo0 and en0, the interface this computer reaches others with."""
    addresses = [("lo0", "127.0.0.1", "255.0.0.0", 0x8049)]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))                   # (nothing is sent: it only chooses an interface)
            addresses.append(("en0", s.getsockname()[0], "255.255.255.0", 0x8863))
    except OSError:
        pass
    first, last = 0, 0
    for name, address, mask, flags in addresses:
        at = L.malloc_(56 + 16 * 2 + 16)
        at_address, at_mask, at_name = at + 56, at + 72, at + 88
        for where, a in ((at_address, address), (at_mask, mask)):
            L.m.write(where, struct.pack("<BBH4s8x", 16, 2, 0, socket.inet_aton(a)))
        L.m.write(at_name, name.encode() + b"\0")
        L.m.write(at, struct.pack("<QQI4xQQQQ", 0, at_name, flags, at_address, at_mask, 0, 0))
        if last:
            L.m.put_u64(last, at)
        first, last = first or at, at
    L.m.put_u64(L.arg(0), first)
    L.ret(0)


@libc("freeifaddrs")
def _freeifaddrs(L):
    at = L.arg(0)
    while at:
        following = L.m.u64(at)
        L.free_(at)
        at = following


# ======================================================================= files

@libc("statvfs", "fstatvfs")
def _statvfs(L):
    import shutil

    from .posix import fd_path

    path = fd_path(L, L.iarg(0)) if L.stub_kind.startswith("f") else L.path(0)
    try:
        total, _used, free = shutil.disk_usage(path or "/")
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    block = 4096
    L.m.write(L.arg(1), struct.pack("<QQIIIIIIQQQ", block, block, *(min(n // block, 0xFFFFFFFF) for n in (total, free, free)),
                                    0xFFFFFFF, 0xFFFFFFF, 0xFFFFFFF, 0, 0, 255))
    L.ret(0)


@libc("quotactl")
def _quotactl(L):
    L.set_errno(45)                                       # ENOTSUP
    L.ret(-1)


@libc("exchangedata")
def _exchangedata(L):
    a, b = L.path(0), L.path(1)
    aside = f"{a}.exchange-{os.getpid():x}"
    try:
        os.rename(a, aside)
        os.rename(b, a)
        os.rename(aside, b)
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    L.ret(0)


@libc("devname_r", "devname")
def _devname(L):
    L.ret(0)


# ======================================================================= strings, times, numbers

@libc("strnstr")
def _strnstr(L):
    # (haystack, needle, length)
    n = L.arg(2)
    hay = L.m.cstr(L.arg(0), n) if n < 1 << 20 else L.m.cstr(L.arg(0))
    at = hay[:n].find(L.m.cstr(L.arg(1)))
    L.ret(L.arg(0) + at if at >= 0 else 0)


@libc("strptime_l")                                       # (strptime itself is in the bundled libc)
def _strptime(L):
    # (text, format, struct tm *[, locale]) -> after what was read
    text, form = L.m.cstr(L.arg(0)).decode("latin-1"), L.m.cstr(L.arg(1)).decode("latin-1")
    form = {"%T": "%H:%M:%S", "%D": "%m/%d/%y", "%F": "%Y-%m-%d", "%R": "%H:%M"}.get(form, form)
    for short, full in (("%T", "%H:%M:%S"), ("%D", "%m/%d/%y"), ("%F", "%Y-%m-%d"), ("%R", "%H:%M"), ("%e", "%d"),
                        ("%h", "%b"), ("%n", " "), ("%t", " ")):
        form = form.replace(short, full)
    for end in range(len(text), 0, -1):                   # the longest beginning that fits
        try:
            t = time.strptime(text[:end], form)
        except ValueError:
            continue
        zone = t.tm_gmtoff or 0
        L.m.write(L.arg(2), struct.pack("<9i4xqQ", t.tm_sec, t.tm_min, t.tm_hour, t.tm_mday, t.tm_mon - 1, t.tm_year - 1900,
                                        (t.tm_wday + 1) % 7, t.tm_yday - 1, max(t.tm_isdst, 0), zone, 0))
        return L.ret(L.arg(0) + len(text[:end].encode("latin-1")))
    L.ret(0)


@libc("__floatuntidf", "__floattidf")
def _float_from_128(L):
    n = L.m.x(0) | L.m.x(1) << 64
    if L.stub_kind == "__floattidf" and n >> 127:
        n -= 1 << 128
    L.m.set_d(0, float(n))


@libc("__powidf2")
def _powi(L):
    try:
        L.m.set_d(0, L.m.d(0) ** L.iarg(0))
    except (ZeroDivisionError, OverflowError):
        L.m.set_d(0, float("inf"))


# ======================================================================= Mach, for crash reporters

@libc("mach_msg", "mach_msg_send", "mach_msg_receive", "mach_port_insert_right", "thread_suspend", "thread_resume",
      "thread_terminate", "vm_protect", "vm_read_overwrite", "fileport_makefd", "pthread_cancel")
def _mach_no(L):
    L.ret(4)                                              # KERN_INVALID_ARGUMENT


@libc("mach_msg_destroy", "mig_put_reply_port", "mig_dealloc_reply_port", "mig_get_reply_port", "voucher_adopt",
      "pthread_from_mach_thread_np", "_os_log_internal", "_os_log_create")
def _mach_nothing(L):
    L.ret(0)


@libc("mig_strncpy", "mig_strncpy_zerofill")
def _mig_strncpy(L):
    # (to, from, size) -> how many bytes, the end included
    n = L.arg(2) & 0xFFFFFFFF
    raw = L.m.cstr(L.arg(1))[:max(0, n - 1)] + b"\0"
    if n:
        L.m.write(L.arg(0), raw.ljust(n, b"\0") if "zerofill" in L.stub_kind else raw)
    L.ret(len(raw))


@libc("CC_MD2", "CC_MD4")
def _old_digests(L):
    import hashlib

    data = bytes(L.m.read(L.arg(0), L.arg(1) & 0xFFFFFFFF)) if L.arg(1) & 0xFFFFFFFF else b""
    try:
        digest = hashlib.new(L.stub_kind[3:].lower(), data).digest()
    except ValueError:                                    # (OpenSSL of today leaves them out)
        digest = _md4(data) if L.stub_kind == "CC_MD4" else bytes(16)
    L.m.write(L.arg(2), digest)
    L.ret(L.arg(2))


def _md4(data: bytes) -> bytes:
    def rol(v, n):
        v &= 0xFFFFFFFF
        return (v << n | v >> (32 - n)) & 0xFFFFFFFF
    state = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476]
    data += b"\x80" + bytes(-(len(data) + 9) % 64) + struct.pack("<Q", 8 * len(data))
    rounds = [(lambda x, y, z: x & y | ~x & z, 0, range(16), (3, 7, 11, 19)),
              (lambda x, y, z: x & y | x & z | y & z, 0x5A827999, [i + 4 * j for i in range(4) for j in range(4)], (3, 5, 9, 13)),
              (lambda x, y, z: x ^ y ^ z, 0x6ED9EBA1, [0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15], (3, 9, 11, 15))]
    for at in range(0, len(data), 64):
        x, (a, b, c, d) = struct.unpack("<16I", data[at:at + 64]), state
        for f, k, order, shifts in rounds:
            for i, n in enumerate(order):
                a, b, c, d = d, rol(a + f(b, c, d) + x[n] + k, shifts[i % 4]), b, c
        state = [(p + q) & 0xFFFFFFFF for p, q in zip(state, (a, b, c, d))]
    return struct.pack("<4I", *state)


# ======================================================================= terminals, users one by one, locales

@libc("tcgetpgrp")
def _tcgetpgrp(L):
    f = L.fds.get(L.iarg(0))
    try:
        if f is not None and f.fh.isatty():
            return L.ret(L.__dict__.get("foreground", os.getpid()))
    except (OSError, ValueError, AttributeError):
        pass
    L.set_errno(25)                                       # ENOTTY
    L.ret(-1)


@libc("tcsetpgrp")
def _tcsetpgrp(L):
    L.__dict__["foreground"] = L.iarg(1)
    L.ret(0)


@libc("getpwent", "getgrent")
def _entries(L):
    """The one user (or group) there is here, then no more."""
    said = L.__dict__.setdefault("entries", set())
    if L.stub_kind in said:
        return L.ret(0)
    said.add(L.stub_kind)
    L.m.set_x(0, L.m.call(L.m.stub_for("_getpwuid"), L.m.call(L.m.stub_for("_getuid"))) if "pw" in L.stub_kind else
              L.m.call(L.m.stub_for("_getgrgid"), L.m.call(L.m.stub_for("_getgid"))))


@libc("setpwent", "endpwent", "setgrent", "endgrent")
def _entries_again(L):
    L.__dict__.setdefault("entries", set()).discard("getpwent" if "pw" in L.stub_kind else "getgrent")
    L.ret(1)


@libc("setservent", "endservent", "getservent", "setprotoent", "endprotoent", "getprotoent")
def _no_list(L):
    L.ret(0)


@libc("strchrnul")
def _strchrnul(L):
    text, c = L.m.cstr(L.arg(0)), L.arg(1) & 0xFF
    at = text.find(bytes([c])) if c else -1
    L.ret(L.arg(0) + (at if at >= 0 else len(text)))


@libc("tzset", "tzsetwall")
def _tzset(L):
    pass


@libc("querylocale")
def _querylocale(L):
    # (which: one bit, locale)
    names = L.__dict__.setdefault("locale-name", 0) or L.__dict__.__setitem__("locale-name", _cstr(L, "en_US.UTF-8"))
    L.ret(names or L.__dict__["locale-name"])

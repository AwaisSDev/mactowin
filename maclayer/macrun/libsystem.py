"""A high-level stand-in for macOS's libSystem (libc, libm, POSIX) used by emulated programs.

Functions follow Apple's arm64 calling convention: integer/pointer arguments in x0-x7,
floating point in d0-d7, and variadic arguments on the stack in 8-byte slots.
"""

from __future__ import annotations

import importlib
import math
import os
import random
import re
import struct
import sys
import time
from typing import Callable, Dict, List, Optional, Tuple

from ..util import MacLayerError
from .errnos import strerror as darwin_strerror

_FUNCS: Dict[str, Callable] = {}


FUNC_MODULES: Dict[str, str] = {}


def libc(*names):
    """Register a host implementation for one or more C symbols (without leading underscore)."""
    def deco(fn):
        for n in names or (fn.__name__.rstrip("_"),):
            _FUNCS[n] = fn
            FUNC_MODULES[n] = fn.__module__.rsplit(".", 1)[-1]   # which library: for the SDK's .tbd files
        return fn
    return deco


# Darwin <ctype.h> rune masks
CT_A, CT_C, CT_D, CT_G, CT_L, CT_P, CT_S, CT_U, CT_X, CT_B, CT_R = (0x100, 0x200, 0x400, 0x800, 0x1000, 0x2000,
                                                                   0x4000, 0x8000, 0x10000, 0x20000, 0x40000)
EBADF, ENOENT, EINVAL, ENOMEM, EEXIST, EACCES, EISDIR, ENOTDIR = 9, 2, 22, 12, 17, 13, 21, 20

# Darwin open(2) flags
O_WRONLY, O_RDWR, O_APPEND, O_CREAT, O_TRUNC, O_EXCL = 1, 2, 8, 0x200, 0x400, 0x800


# (host prefix, guest prefix): host directories a program sees elsewhere (its bundle in /Applications)
GUEST_ALIASES: List[Tuple[str, str]] = []


def guest_path_str(path) -> str:
    """A host path as a macOS program sees it. On Windows: MSYS-style, C:\\Users\\x -> /c/Users/x
    (absolute, '/'-separated and colon-free, so it also works inside PATH-like lists)."""
    s = str(path)
    for host, guest in GUEST_ALIASES:
        t = s.replace("\\", "/")
        if t == host or t.startswith(host.rstrip("/") + "/"):
            return guest + t[len(host):]
    if os.name != "nt":
        return s
    s = s.replace("\\", "/")
    if len(s) >= 2 and s[1] == ":" and s[0].isalpha():
        s = "/" + s[0].lower() + (s[2:] if s[2:].startswith("/") else "/" + s[2:])
    return s


def guest_path(path) -> bytes:
    return guest_path_str(path).encode("utf-8", "surrogateescape")


def host_path_str(path: str) -> str:
    """The inverse of guest_path_str for /c/... paths (Windows only)."""
    if os.name == "nt" and len(path) >= 2 and path[0] == "/" and path[1].isalpha() and \
            (len(path) == 2 or path[2] == "/"):
        return path[1].upper() + ":" + (path[2:] or "/")
    return path


def _ctype_mask(c: int) -> int:
    if c < 0 or c > 255:
        return 0
    ch = chr(c)
    m = 0
    if c < 128:
        if ch.isalpha():
            m |= CT_A
        if ch.isdigit():
            m |= CT_D
        if ch.islower():
            m |= CT_L
        if ch.isupper():
            m |= CT_U
        if ch in " \t\n\v\f\r":
            m |= CT_S
        if ch in " \t":
            m |= CT_B
        if c < 32 or c == 127:
            m |= CT_C
        if 33 <= c <= 126:
            m |= CT_G
            if not ch.isalnum():
                m |= CT_P
        if 32 <= c <= 126:
            m |= CT_R
        if ch in "0123456789abcdefABCDEF":
            m |= CT_X
    if m & CT_D:
        m |= c - 48  # digit value in the low bits, as Darwin does
    return m


class GuestFile:
    def __init__(self, fh, name: str, readable: bool, writable: bool, fd: int):
        self.fh = fh
        self.name = name
        self.readable = readable
        self.writable = writable
        self.fd = fd
        self.eof = False
        self.error = False
        self.unget: List[int] = []
        self.stream = False   # pipe-like: reads return what is available
        self.nonblock = False   # O_NONBLOCK


MAGIC, ALIGNED = 0x6D61632D746F2D77, 0x616C69676E65642D
SMALL = 32768                                             # up to here the compiled allocator answers itself


class Blocks:
    """The sizes of the program's blocks of memory, by address. (tools/macrun-memory/memory.c keeps them: 16 bytes in front of a block.)"""

    def __init__(self, L):
        self.L, self.big = L, {}                          # type: ignore[var-annotated]

    def get(self, addr: int, default=None):
        L = self.L
        if L.heap_start < addr < L.heap_next and not addr & 15:
            mark = L.m.u64(addr - 8) ^ addr
            if mark == MAGIC:
                return L.m.u64(addr - 16)
            if mark == ALIGNED:                           # inside a larger one
                whole = L.m.u64(addr - 16)
                return whole + L.m.u64(whole - 16) - addr
            return default
        return self.big.get(addr, default)

    def __contains__(self, addr: int) -> bool:
        return self.get(addr) is not None


class LibSystem:
    def __init__(self, m):
        self.m = m
        self.heap_start = 0
        self.alloc_sizes = Blocks(self)
        self.fmt_buf = 0
        self.free_lists: Dict[int, List[int]] = {}
        self.files: Dict[int, GuestFile] = {}      # FILE* address -> file
        self.fds: Dict[int, GuestFile] = {}        # fd -> file
        self.atexit: List[int] = []
        self.out = sys.stdout.buffer
        self.err = sys.stderr.buffer
        self.rng = random.Random(1)
        self.strtok_state = 0
        self.stub_kind = ""
        from .runtime import HEAP_BASE, HEAP_SIZE

        self.heap = m.alloc_data(32 + 8 * (SMALL // 16 + 1))         # struct heap
        self.heap_start = HEAP_BASE + 0x1000
        self.heap_next, self.heap_end = self.heap_start, HEAP_BASE + HEAP_SIZE
        m.put_u64(self.heap + 24, self.heap_start)
        self.data: Dict[str, int] = {}
        self.cloexec: set = set()                         # descriptors that programs it starts do not get
        self._forked = None
        self._setup_data()

    @property
    def heap_next(self) -> int:
        return self.m.u64(self.heap)

    @heap_next.setter
    def heap_next(self, v: int) -> None:
        self.m.put_u64(self.heap, v)

    @property
    def heap_end(self) -> int:
        return self.m.u64(self.heap + 8)

    @heap_end.setter
    def heap_end(self, v: int) -> None:
        self.m.put_u64(self.heap + 8, v)

    @property
    def forked(self):
        """While a forked child runs: its parent (see forking)."""
        return self._forked

    @forked.setter
    def forked(self, parent) -> None:
        self._forked = parent
        self.m.put_u64(self.heap + 16, int(parent is not None))

    @property
    def errno_addr(self) -> int:
        return self.m.sched.current.errno_addr

    # ------------------------------------------------------------ registry
    def lookup(self, symbol: str) -> Optional[Callable]:
        name = symbol[1:] if symbol.startswith("_") else symbol
        if not name.startswith("$"):            # Swift symbols start with "$s"; C ones may end in $UNIX2003
            name = name.split("$", 1)[0]
        fn = _FUNCS.get(name)
        if fn is None:
            return None

        def call():
            outer, self.stub_kind = self.stub_kind, name
            fn(self)
            self.stub_kind = outer                      # (for the function that called this one meanwhile)
        return call

    def data_symbol(self, symbol: str) -> Optional[int]:
        objc = getattr(self.m, "objc", None)
        if objc is not None:
            found = objc.data_symbol(symbol)
            if found is not None:
                return found
        return self.data.get(symbol if symbol.startswith("_$s") else symbol.split("$", 1)[0])

    def _setup_data(self) -> None:
        m = self.m
        guard = m.alloc_data(8)
        m.put_u64(guard, 0x2B992DDFA23249D6)
        self.data["___stack_chk_guard"] = guard
        for name, fd, mode in (("___stdinp", 0, "r"), ("___stdoutp", 1, "w"), ("___stderrp", 2, "w")):
            stream = {0: sys.stdin.buffer, 1: sys.stdout.buffer, 2: sys.stderr.buffer}[fd]
            fp = self._new_file(GuestFile(stream, name, mode == "r", mode == "w", fd))
            cell = m.alloc_data(8)
            m.put_u64(cell, fp)
            self.data[name] = cell
        page = m.PAGE
        for name, val in (("_vm_page_size", page), ("_vm_page_mask", page - 1), ("_vm_page_shift", page.bit_length() - 1),
                          ("_vm_kernel_page_size", page), ("_vm_kernel_page_mask", page - 1), ("_vm_kernel_page_shift", page.bit_length() - 1)):
            self.data[name] = m.alloc_data(8)
            m.put_u64(self.data[name], val)
        self.data["_mach_task_self_"] = m.alloc_data(8)
        m.put_u64(self.data["_mach_task_self_"], 0x103)
        self.data["_NDR_record"] = m.alloc_data(8)
        m.write(self.data["_NDR_record"], b"\0\0\0\0\1\0\0\0")          # little-endian, ASCII, IEEE
        # getopt globals
        for name, val in (("_optind", 1), ("_opterr", 1), ("_optopt", 0), ("_optreset", 0)):
            cell = m.alloc_data(8)
            m.write(cell, struct.pack("<i", val))
            self.data[name] = cell
        self.data["_optarg"] = m.alloc_data(8)
        self.optpos = 1
        self.data["___progname"] = m.alloc_data(8)
        self.data["_environ"] = m.alloc_data(8)
        self.data["___mb_cur_max"] = m.alloc_data(8)
        m.write(self.data["___mb_cur_max"], struct.pack("<i", 4))      # (text is UTF-8 here)
        # _DefaultRuneLocale: runetype[256] at +60, maplower at +1084, mapupper at +2108
        rl = m.alloc_data(3200)
        m.write(rl, b"RuneMagA".ljust(8, b"\0") + b"NONE".ljust(32, b"\0"))
        m.write(rl + 60, struct.pack("<256I", *[_ctype_mask(c) for c in range(256)]))
        m.write(rl + 1084, struct.pack("<256i", *[ord(chr(c).lower()) if c < 128 else c for c in range(256)]))
        m.write(rl + 2108, struct.pack("<256i", *[ord(chr(c).upper()) if c < 128 else c for c in range(256)]))
        self.data["__DefaultRuneLocale"] = rl
        self.data["___stdinp_"] = self.data["___stdinp"]
        dso = m.alloc_data(8)
        self.data["___dso_handle"] = dso
        # CoreFoundation constants: CFSTR() literals point at the class reference
        self.data["___CFConstantStringClassReference"] = m.alloc_data(64)
        for cf in ("_kCFPreferencesCurrentApplication", "_kCFPreferencesAnyApplication",
                   "_kCFPreferencesCurrentUser", "_kCFPreferencesAnyHost", "_kCFAllocatorDefault",
                   "_kCFAllocatorNull", "_kCFTypeArrayCallBacks", "_kCFTypeDictionaryKeyCallBacks",
                   "_kCFTypeDictionaryValueCallBacks"):
            self.data[cf] = m.alloc_data(64)

    def set_process_info(self, argv_addr: int, env_addr: int) -> None:
        m = self.m
        m.put_u64(self.data["_environ"], env_addr)
        self.data["argv_addr"] = argv_addr
        prog = m.u64(argv_addr)
        name = m.cstr(prog).decode("utf-8", "replace").replace("\\", "/").rsplit("/", 1)[-1].encode() + b"\0"
        p = m.alloc_data(len(name), 1)
        m.write(p, name)
        m.put_u64(self.data["___progname"], p)

    def run_initializers(self, images=None) -> None:
        """Run __mod_init_func entries (C++ constructors, __attribute__((constructor))): libraries
        before the programs that use them."""
        m = self.m
        for img in images if images is not None else list(reversed(m.images)):
            slide = m.slides[id(img)]
            for seg in img.segments:
                for sect, addr, size, _off in seg.sections:
                    if sect == "__mod_init_func":
                        for i in range(size // 8):
                            fn = m.u64(addr + slide + 8 * i)
                            if fn:
                                m.call(fn, 0, 0, 0)
                    elif sect == "__init_offsets":
                        for i in range(size // 4):
                            off = struct.unpack("<I", m.read(addr + slide + 4 * i, 4))[0]
                            m.call(img.base + slide + off, 0, 0, 0)

    def do_exit_handlers(self) -> None:
        while self.atexit:
            fn = self.atexit.pop()
            self.m.call(fn)

    def flush_all(self) -> None:
        for f in self.files.values():
            try:
                f.fh.flush()
            except (OSError, ValueError, AttributeError):
                pass

    # ------------------------------------------------------------ helpers
    def ret(self, v: int) -> None:
        self.m.set_x(0, v)

    def arg(self, i: int) -> int:
        return self.m.x(i)

    def sarg(self, i: int) -> int:
        v = self.m.x(i)
        return v - (1 << 64) if v >> 63 else v

    def iarg(self, i: int) -> int:
        v = self.m.x(i) & 0xFFFFFFFF
        return v - (1 << 32) if v >> 31 else v

    def s(self, i: int) -> bytes:
        return self.m.cstr(self.m.x(i))

    def path(self, i: int) -> str:
        return self.m.map_path(self.m.cstr(self.m.x(i)).decode("utf-8", "replace"))

    def set_errno(self, e: int) -> None:
        self.m.write(self.errno_addr, struct.pack("<i", e))

    def errno_from(self, exc: OSError) -> int:
        from .errnos import from_host

        e = from_host(exc.errno) if exc.errno else EINVAL
        self.set_errno(e)
        return e

    def _new_file(self, f: GuestFile, fd: Optional[int] = None) -> int:
        fd = f.fd if fd is None else fd
        fp = self.m.alloc_data(152)  # sizeof(FILE) on Darwin
        self.m.write(fp + 18, struct.pack("<h", fd))  # _file field
        self.files[fp] = f
        self.fds[fd] = f
        return fp

    def number_of(self, fp: int) -> int:
        """A FILE's descriptor. (Not always the one its file was opened with: there may be several.)"""
        return struct.unpack("<h", self.m.read(fp + 18, 2))[0]

    def in_use(self, f: GuestFile) -> bool:
        """Does another descriptor, or FILE, or the program a child will go back to, have this open file?"""
        return any(o is f for o in self.fds.values()) or any(o is f for o in self.files.values()) or self.parent_has(f)

    def _next_fd(self) -> int:
        fd = 3
        while fd in self.fds:
            fd += 1
        self.cloexec.discard(fd)
        return fd

    BIG = 1 << 20

    def malloc_(self, size: int) -> int:
        size = (max(size, 1) + 15) & ~15
        if size >= self.BIG:
            try:
                addr = self.m.map_anon(size)
            except MacLayerError:
                self.set_errno(ENOMEM)
                return 0
            self.alloc_sizes.big[addr] = size
            return addr
        u64, put = self.m.u64, self.m.put_u64
        if size <= SMALL:
            at = self.heap + 32 + (size >> 4) * 8
            addr = u64(at)
            if addr:
                put(at, u64(addr))
        else:
            bucket = self.free_lists.get(size)
            addr = bucket.pop() if bucket else 0
        if not addr:
            addr = u64(self.heap) + 16
            if addr + size > u64(self.heap + 8) and not self.more_heap():
                self.set_errno(ENOMEM)
                return 0
            put(self.heap, addr + size)
            put(addr - 16, size)
        put(addr - 8, MAGIC ^ addr)
        return addr

    def more_heap(self) -> bool:
        """Another stretch of memory right behind the heap's end; False when there is no room for one."""
        from .runtime import HEAP_END, HEAP_SIZE

        if self.heap_end + HEAP_SIZE > HEAP_END:
            return False
        self.m.memory.map(self.heap_end, HEAP_SIZE, plain=True)
        self.heap_end += HEAP_SIZE
        return True

    def parent_has(self, f) -> bool:
        """Is this open file the waiting parent's too (a child that closes it closes only its own)?"""
        p = self.forked
        while p is not None:
            if any(o is f for o in p.fds.values()) or any(o is f for o in p.files.values()):
                return True
            p = p.outer
        return False

    def free_(self, addr: int) -> None:
        if self._forked is not None:
            return                                        # the parent gets its memory back: it still uses this
        big = self.alloc_sizes.big.pop(addr, None)
        if big:
            return self.m.unmap(addr, big)
        if not self.heap_start < addr < self.heap_next or addr & 15:
            return
        u64, put = self.m.u64, self.m.put_u64
        mark = u64(addr - 8) ^ addr
        if mark == ALIGNED:
            put(addr - 8, 0)
            return self.free_(u64(addr - 16))
        if mark != MAGIC:
            return
        size = u64(addr - 16)
        put(addr - 8, 0)
        if size <= SMALL:
            at = self.heap + 32 + (size >> 4) * 8
            put(addr, u64(at))
            put(at, addr)
        else:
            self.free_lists.setdefault(size, []).append(addr)

    def new_cstr(self, b: bytes) -> int:
        addr = self.malloc_(len(b) + 1)
        self.m.write(addr, b + b"\0")
        return addr

    # ------------------------------------------------------------ printf engine
    _SPEC = re.compile(rb"%([-+ #0']*)(\*|\d+)?(?:\.(\*|\d+)?)?(hh|h|ll|l|j|z|t|L|q)?([diouxXeEfFgGaAcspn%])")

    def format(self, fmt: bytes, next_int, next_float) -> bytes:
        out = bytearray()
        pos = 0
        for mt in self._SPEC.finditer(fmt):
            out += fmt[pos:mt.start()]
            pos = mt.end()
            flags, width, prec, length, conv = mt.groups()
            if conv == b"%":
                out += b"%"
                continue
            if width == b"*":
                w = next_int() & 0xFFFFFFFF
                w = w - (1 << 32) if w >> 31 else w
                if w < 0:
                    flags += b"-"
                    w = -w
                width = str(w).encode()
            if prec == b"*":
                p = next_int() & 0xFFFFFFFF
                prec = str(p - (1 << 32) if p >> 31 else p).encode()
            flags = flags.replace(b"'", b"")
            spec = b"%" + flags + (width or b"") + ((b"." + (prec or b"0")) if prec is not None or b"." in
                                                   mt.group(0)[:mt.group(0).find(conv)] else b"")
            if conv in b"di":
                v = next_int()
                bits = {b"hh": 8, b"h": 16, b"l": 64, b"ll": 64, b"j": 64, b"z": 64, b"t": 64, b"q": 64}.get(length, 32)
                v &= (1 << bits) - 1
                if v >> (bits - 1):
                    v -= 1 << bits
                out += (spec + b"d") % v
            elif conv in b"ouxX":
                v = next_int()
                bits = {b"hh": 8, b"h": 16, b"l": 64, b"ll": 64, b"j": 64, b"z": 64, b"t": 64, b"q": 64}.get(length, 32)
                v &= (1 << bits) - 1
                out += (spec + (b"d" if conv == b"u" else conv)) % v
            elif conv in b"eEfFgGaA":
                v = next_float()
                if conv in b"aA":
                    out += float.hex(v).encode()
                else:
                    out += (spec + conv) % v
            elif conv == b"c":
                if length == b"l":
                    out += chr(next_int() & 0x1FFFFF).encode("utf-8", "replace")
                else:
                    out += (spec + b"c") % (next_int() & 0xFF)
            elif conv == b"s":
                p = next_int()
                if length == b"l":
                    s = "".join(chr(c) for c in _wread(self, p)).encode("utf-8", "replace") if p else b"(null)"
                else:
                    s = self.m.cstr(p)
                if prec is not None and prec != b"":
                    s = s[:int(prec)]
                out += (b"%" + flags.replace(b"0", b"") + (width or b"") + b"s") % s
            elif conv == b"p":
                out += (b"%" + flags + (width or b"") + b"s") % (b"0x%x" % next_int())
            elif conv == b"n":
                next_int()
        out += fmt[pos:]
        return bytes(out)

    def vformat(self, fmt_reg: int, va_ptr: Optional[int] = None) -> bytes:
        """printf-style formatting of the format string in register fmt_reg.

        Variadic arguments are on the stack (Apple arm64 ABI) unless a va_list is given; an Apple
        va_list is simply a pointer to those stacked arguments, so the bundled C library's
        vsnprintf can format them exactly as macOS would.
        """
        m = self.m
        fmt = m.x(fmt_reg)
        va = m.va_list() if va_ptr is None else va_ptr
        fn = m.exported.get("_vsnprintf")
        if fn is None:
            return self.format(m.cstr(fmt), *self._varargs(0, va))
        if not self.fmt_buf:
            self.fmt_buf = self.malloc_(self.FMT_BUF)
        n = m.call(fn, self.fmt_buf, self.FMT_BUF, fmt, va) & 0xFFFFFFFF
        if n >> 31:
            return b""
        if n < self.FMT_BUF:
            return m.read(self.fmt_buf, n)
        big = self.malloc_(n + 1)
        m.call(fn, big, n + 1, fmt, va)
        data = m.read(big, n)
        self.free_(big)
        return data

    FMT_BUF = 4096

    def _varargs(self, first_fixed: int, va_ptr: Optional[int] = None):
        """Iterators over variadic arguments: on the stack (Apple arm64) or from a va_list."""
        m = self.m
        state = {"p": va_ptr if va_ptr is not None else m.sp}

        def nxt_int():
            v = m.u64(state["p"])
            state["p"] += 8
            return v

        def nxt_float():
            v = struct.unpack("<d", m.read(state["p"], 8))[0]
            state["p"] += 8
            return v
        return nxt_int, nxt_float

    def write_file(self, fp_or_file, data: bytes) -> int:
        f = fp_or_file if isinstance(fp_or_file, GuestFile) else self.files.get(fp_or_file)
        if f is None or not f.writable:
            self.set_errno(EBADF)
            return -1
        try:
            f.fh.write(data)
            if f.fd in (1, 2) and (b"\n" in data or f.fd == 2):
                f.fh.flush()
        except OSError as e:
            self.errno_from(e)
            f.error = True
            return -1
        return len(data)


# ======================================================================= stdio

@libc("printf")
def _printf(L):
    L.ret(L.write_file(L.m.u64(L.data["___stdoutp"]), L.vformat(0)))


@libc("vprintf")
def _vprintf(L):
    L.ret(L.write_file(L.m.u64(L.data["___stdoutp"]), L.vformat(0, L.arg(1))))


@libc("fprintf")
def _fprintf(L):
    L.ret(L.write_file(L.arg(0), L.vformat(1)))


@libc("vfprintf")
def _vfprintf(L):
    L.ret(L.write_file(L.arg(0), L.vformat(1, L.arg(2))))


@libc("dprintf")
def _dprintf(L):
    f = L.fds.get(L.iarg(0))
    L.ret(L.write_file(f, L.vformat(1)) if f else -1)


def _store_string(L, dest: int, cap: Optional[int], data: bytes) -> None:
    if cap is None:
        L.m.write(dest, data + b"\0")
    elif cap > 0:
        chunk = data[:cap - 1]
        L.m.write(dest, chunk + b"\0")


@libc("sprintf")
def _sprintf(L):
    data = L.vformat(1)
    _store_string(L, L.arg(0), None, data)
    L.ret(len(data))


@libc("snprintf")
def _snprintf(L):
    data = L.vformat(2)
    _store_string(L, L.arg(0), L.arg(1), data)
    L.ret(len(data))


@libc("vsprintf")
def _vsprintf(L):
    data = L.vformat(1, L.arg(2))
    _store_string(L, L.arg(0), None, data)
    L.ret(len(data))


@libc("vsnprintf")
def _vsnprintf(L):
    data = L.vformat(2, L.arg(3))
    _store_string(L, L.arg(0), L.arg(1), data)
    L.ret(len(data))


@libc("asprintf")
def _asprintf(L):
    data = L.vformat(1)
    L.m.put_u64(L.arg(0), L.new_cstr(data))
    L.ret(len(data))


@libc("vasprintf")
def _vasprintf(L):
    data = L.vformat(1, L.arg(2))
    L.m.put_u64(L.arg(0), L.new_cstr(data))
    L.ret(len(data))


@libc("puts")
def _puts(L):
    L.ret(L.write_file(L.m.u64(L.data["___stdoutp"]), L.s(0) + b"\n"))


@libc("putchar")
def _putchar(L):
    c = L.arg(0) & 0xFF
    L.write_file(L.m.u64(L.data["___stdoutp"]), bytes([c]))
    L.ret(c)


@libc("fputs")
def _fputs(L):
    r = L.write_file(L.arg(1), L.s(0))
    L.ret(0 if r >= 0 else -1)


@libc("fputc", "putc", "putc_unlocked", "__swbuf")
def _fputc(L):
    c = L.arg(0) & 0xFF
    r = L.write_file(L.arg(1), bytes([c]))
    L.ret(c if r >= 0 else -1)


@libc("fwrite")
def _fwrite(L):
    size, n = L.arg(1), L.arg(2)
    if not size or not n:
        return L.ret(0)
    r = L.write_file(L.arg(3), L.m.read(L.arg(0), size * n))
    L.ret(n if r >= 0 else 0)


@libc("write")
def _write(L):
    f = L.fds.get(L.iarg(0))
    if f is None:
        L.set_errno(EBADF)
        return L.ret(-1)
    n = L.write_file(f, L.m.read(L.arg(1), L.arg(2))) if L.arg(2) else 0
    if f.fd in (1, 2):
        try:
            f.fh.flush()  # write(2) is unbuffered: full-screen programs rely on it
        except (OSError, ValueError):
            pass
    L.ret(n)


def _read_bytes(L, f: GuestFile, n: int) -> bytes:
    data = b""
    while f.unget and len(data) < n:
        data += bytes([f.unget.pop()])
    if len(data) < n:
        try:
            if f.fd == 0 or getattr(f, "stream", False):
                chunk = f.fh.read1(n - len(data)) if hasattr(f.fh, "read1") else f.fh.read(n - len(data))
            else:
                chunk = f.fh.read(n - len(data))
        except OSError as e:
            chunk = b""
            if e.errno != 5 or not f.stream:             # (EIO: a pseudo-terminal whose other end is closed; macOS says: the end)
                L.errno_from(e)
                f.error = True
        if not chunk:
            f.eof = True
        elif f.fd == 0 and os.name == "nt" and b"\r" in chunk and _console_line_mode(f):
            chunk = chunk.replace(b"\r\n", b"\n")  # a Windows console line ends in CR LF; macOS's in LF
        data += chunk or b""
    return data


def _console_line_mode(f: GuestFile) -> bool:
    try:
        return f.fh.isatty()
    except (OSError, ValueError, AttributeError):
        return False


@libc("fread")
def _fread(L):
    f = L.files.get(L.arg(3))
    size, n = L.arg(1), L.arg(2)
    if f is None or not size or not n:
        return L.ret(0)
    want = size * n
    data = b""
    while len(data) < want and not f.eof:
        chunk = _read_bytes(L, f, want - len(data))
        if not chunk:
            break
        data += chunk
    L.m.write(L.arg(0), data)
    L.ret(len(data) // size)


@libc("read")
def _read(L):
    f = L.fds.get(L.iarg(0))
    if f is None:
        L.set_errno(EBADF)
        return L.ret(-1)
    if getattr(f, "nonblock", False) and f.stream and L.arg(2):
        from .terminal import _readable

        if not _readable(L, f.fd):
            L.set_errno(35)   # EAGAIN: a non-blocking pipe or socket with nothing to read
            return L.ret(-1)
    elif f.stream and L.arg(2) and hasattr(f.fh, "sock"):
        from .net import lets_others_run

        if lets_others_run(L, f.fh.sock):
            return
    data = _read_bytes(L, f, L.arg(2))
    L.m.write(L.arg(1), data)
    L.ret(len(data))


@libc("fgetc", "getc", "getc_unlocked", "__srget")
def _fgetc(L):
    f = L.files.get(L.arg(0))
    if f is None:
        return L.ret(-1 & 0xFFFFFFFF)
    b = _read_bytes(L, f, 1)
    L.ret(b[0] if b else 0xFFFFFFFF)


@libc("getchar")
def _getchar(L):
    f = L.files[L.m.u64(L.data["___stdinp"])]
    b = _read_bytes(L, f, 1)
    L.ret(b[0] if b else 0xFFFFFFFF)


@libc("ungetc")
def _ungetc(L):
    f = L.files.get(L.arg(1))
    c = L.iarg(0)
    if f is None or c < 0:
        return L.ret(0xFFFFFFFF)
    f.unget.append(c & 0xFF)
    f.eof = False
    L.ret(c & 0xFF)


@libc("fgets")
def _fgets(L):
    buf, n, f = L.arg(0), L.iarg(1), L.files.get(L.arg(2))
    if f is None or n <= 0:
        return L.ret(0)
    line = bytearray()
    while len(line) < n - 1:
        b = _read_bytes(L, f, 1)
        if not b:
            break
        line += b
        if b == b"\n":
            break
    if not line:
        return L.ret(0)
    L.m.write(buf, bytes(line) + b"\0")
    L.ret(buf)


@libc("getline")
def _getline(L):
    lineptr, nptr, f = L.arg(0), L.arg(1), L.files.get(L.arg(2))
    if f is None:
        return L.ret(-1)
    line = bytearray()
    while True:
        b = _read_bytes(L, f, 1)
        if not b:
            break
        line += b
        if b == b"\n":
            break
    if not line:
        return L.ret(-1)
    cap = L.m.u64(nptr)
    buf = L.m.u64(lineptr)
    if not buf or cap < len(line) + 1:
        buf = L.malloc_(len(line) + 1)
        L.m.put_u64(lineptr, buf)
        L.m.put_u64(nptr, len(line) + 1)
    L.m.write(buf, bytes(line) + b"\0")
    L.ret(len(line))


@libc("fopen")
def _fopen(L):
    from .filelocks import device, share_open

    path, mode = L.path(0), L.s(1).decode()
    pymode = mode.replace("t", "")
    if "b" not in pymode:
        pymode += "b"
    if L.s(0).startswith(b"/dev/"):
        from .inherit import own_descriptor

        own = own_descriptor(L, L.s(0).decode("utf-8", "replace"))
        if own is not None:
            fp = L._new_file(own)
            return L.ret(fp)
    try:
        fh = device(path) or open(path, pymode, opener=share_open)
    except OSError as e:
        L.errno_from(e)
        return L.ret(0)
    f = GuestFile(fh, path, "r" in mode or "+" in mode, any(c in mode for c in "wa+"), L._next_fd())
    L.ret(L._new_file(f))


@libc("freopen")
def _freopen(L):
    """Another file for a stream that is open: stdout into a log, say."""
    from .filelocks import share_open

    path, mode, fp = L.path(0) if L.arg(0) else "", L.s(1).decode(), L.arg(2)
    old = L.files.get(fp)
    n = L.number_of(fp) if old is not None else -1
    if old is None or not path:
        L.set_errno(EBADF)
        return L.ret(0)
    try:
        old.fh.flush()
        fh = open(path, mode.replace("t", "").replace("b", "") + "b", opener=share_open)
    except (OSError, ValueError) as e:
        if isinstance(e, OSError):
            L.errno_from(e)
        return L.ret(0)
    f = GuestFile(fh, path, "r" in mode or "+" in mode, any(c in mode for c in "wa+"), n)
    L.files[fp] = L.fds[n] = f
    if n == 1:
        L.out = fh
    elif n == 2:
        L.err = fh
    elif n > 2 and not L.in_use(old):
        old.fh.close()
    L.ret(fp)


@libc("fdopen")
def _fdopen(L):
    f = L.fds.get(L.iarg(0))
    L.ret(L._new_file(f, L.iarg(0)) if f else 0)


@libc("fclose")
def _fclose(L):
    f = L.files.pop(L.arg(0), None)
    if f is None:
        return L.ret(0xFFFFFFFF)
    n = L.number_of(L.arg(0))
    if L.fds.get(n) is f:
        del L.fds[n]
    try:
        f.fh.flush() if n <= 2 or L.in_use(f) else f.fh.close()
    except (OSError, ValueError, AttributeError):
        pass
    L.ret(0)


@libc("fflush")
def _fflush(L):
    if L.arg(0) == 0:
        L.flush_all()
    else:
        f = L.files.get(L.arg(0))
        if f:
            try:
                f.fh.flush()
            except (OSError, ValueError):
                pass
    L.ret(0)


@libc("fseek", "fseeko")
def _fseek(L):
    f = L.files.get(L.arg(0))
    try:
        f.fh.seek(L.sarg(1), L.iarg(2))
        f.eof = False
        f.unget.clear()
        L.ret(0)
    except (OSError, AttributeError, ValueError):
        L.ret(0xFFFFFFFF)


@libc("ftell", "ftello")
def _ftell(L):
    f = L.files.get(L.arg(0))
    try:
        L.ret(f.fh.tell() - len(f.unget))
    except (OSError, AttributeError, ValueError):
        L.ret(-1)


@libc("rewind")
def _rewind(L):
    f = L.files.get(L.arg(0))
    if f:
        f.fh.seek(0)
        f.eof = False


@libc("feof")
def _feof(L):
    f = L.files.get(L.arg(0))
    L.ret(1 if f and f.eof else 0)


@libc("ferror")
def _ferror(L):
    f = L.files.get(L.arg(0))
    L.ret(1 if f and f.error else 0)


@libc("clearerr")
def _clearerr(L):
    f = L.files.get(L.arg(0))
    if f:
        f.eof = f.error = False


@libc("fileno")
def _fileno(L):
    L.ret(L.number_of(L.arg(0)) if L.arg(0) in L.files else -1)


@libc("setvbuf", "setbuf", "setlinebuf")
def _setvbuf(L):
    L.ret(0)


@libc("perror")
def _perror(L):
    e = struct.unpack("<i", L.m.read(L.errno_addr, 4))[0]
    prefix = L.s(0) + b": " if L.arg(0) else b""
    L.err.write(prefix + darwin_strerror(e).encode() + b"\n")
    L.err.flush()


# Files every Mac has and only lets those programs open that the user allowed to see everything ("full disk
# access"). Programs try them to find out if they may: here nothing is kept from them, so they open (empty).
PROTECTED = (b"/Library/Safari/Bookmarks.plist", b"/Library/Safari/CloudTabs.db", b"/com.apple.TCC/TCC.db",
             b"/Library/Preferences/com.apple.TimeMachine.plist")


@libc("open")
def _open(L):
    path, flags = L.path(0), L.iarg(1)
    acc = flags & 3
    if L.s(0).startswith(b"/dev/"):
        from .ttys import host_name, slave_named

        slave = slave_named(L, L.s(0).decode("utf-8", "replace"))
        if slave is not None:
            n = L._next_fd()
            f = L.fds[n] = GuestFile(slave, slave.tty, True, True, n)
            f.stream = True
            return L.ret(n)
        path = host_name(path)
        from .inherit import own_descriptor

        own = own_descriptor(L, L.s(0).decode("utf-8", "replace"))
        if own is not None:                               # /dev/fd/5: another number for the same open file
            fd = L._next_fd()
            L.fds[fd] = own
            return L.ret(fd)
    if acc == 0 and os.path.isdir(path):
        # a directory opened for reading: used with fstat, fchdir, openat, fdopendir...
        fd = L._next_fd()
        L.fds[fd] = GuestFile(None, path, True, False, fd)
        L.data.setdefault("dirfds", {})[fd] = path
        return L.ret(fd)
    from .filelocks import open_file

    try:
        if acc == 0 and L.s(0).endswith(PROTECTED) and not os.path.exists(path):
            path = os.devnull
        from . import modes, posix

        permissions = modes.masked(posix._va(L, 0)) if flags & O_CREAT else 0o666                # (variadic: on the stack)
        new = os.name == "nt" and flags & O_CREAT and not path.startswith("/dev/") and not os.path.exists(path)   # (devices are no files there)
        fh, waits = open_file(path, flags, permissions)
        if new:
            modes.change(path, permissions, new=True)
    except BlockingIOError:                               # O_EXLOCK, and somebody else has it
        L.set_errno(35)
        return L.ret(-1)
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    fd = L._next_fd()
    f = L.fds[fd] = GuestFile(fh, path, acc != O_WRONLY, acc != 0, fd)
    f.stream, f.nonblock = waits and path != os.devnull, bool(flags & 4)
    (L.cloexec.add if flags & 0x1000000 else L.cloexec.discard)(fd)
    L.ret(fd)


@libc("lseek")
def _lseek(L):
    f = L.fds.get(L.iarg(0))
    if f is None:
        L.set_errno(EBADF)
        return L.ret(-1)
    try:
        if f.stream or (f.fh is not None and not f.fh.seekable()):
            raise OSError(29, "Illegal seek")
        L.ret(f.fh.seek(L.sarg(1), L.iarg(2)))
    except (OSError, ValueError, AttributeError):
        L.set_errno(29)  # ESPIPE
        L.ret(-1)


@libc("remove", "unlink")
def _remove(L):
    from .filelocks import remove_file

    try:
        remove_file(L.path(0))
        L.ret(0)
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


@libc("rename")
def _rename(L):
    from .filelocks import replace_file

    try:
        replace_file(L.path(0), L.path(1))
        L.ret(0)
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


@libc("mkdir")
def _mkdir(L):
    try:
        from . import modes

        os.mkdir(L.path(0), L.arg(1) & 0o7777)
        if os.name == "nt":
            modes.change(L.path(0), modes.masked(L.arg(1)), new=True)
        L.ret(0)
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


@libc("access")
def _access(L):
    path, mode = L.path(0), L.iarg(1) & 7
    if not os.path.exists(path):
        L.set_errno(ENOENT)
    elif mode and not (os.access(path, mode & 6) if os.name == "nt" else os.access(path, mode)):
        L.set_errno(13)                                   # EACCES
    else:
        return L.ret(0)
    L.ret(-1)


def _write_stat(L, addr: int, st: os.stat_result, path: str = "") -> None:
    from .modes import seen

    def ts(ns):
        return struct.pack("<qq", *divmod(ns, 10 ** 9))
    mode, user, group = seen(st, path)
    born = int(st.st_birthtime * 10 ** 9) if hasattr(st, "st_birthtime") else st.st_ctime_ns if os.name == "nt" else min(st.st_ctime_ns, st.st_mtime_ns)
    blob = struct.pack("<iHHQIIi4x", 0, mode, st.st_nlink & 0xFFFF, st.st_ino & 0xFFFFFFFFFFFFFFFF,
                       user, group, 0)
    blob += ts(st.st_atime_ns) + ts(st.st_mtime_ns) + ts(st.st_ctime_ns) + ts(born)
    blob += struct.pack("<qqiIIi", st.st_size, (st.st_size + 511) // 512, 4096, 0, 0, 0) + b"\0" * 16
    L.m.write(addr, blob)


@libc("stat", "stat64", "lstat", "lstat64")
def _stat(L):
    try:
        path = L.path(0)
        _write_stat(L, L.arg(1), os.lstat(path) if L.stub_kind in ("lstat", "lstat64") else os.stat(path), path)
        L.ret(0)
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


@libc("fstat", "fstat64")
def _fstat(L):
    f = L.fds.get(L.iarg(0))
    try:
        st = os.stat(f.name) if f is not None and f.fh is None else os.fstat(f.fh.fileno())
        _write_stat(L, L.arg(1), st, f.name if isinstance(f.name, str) else "")
        L.ret(0)
    except (OSError, AttributeError, ValueError):
        L.set_errno(EBADF)
        L.ret(-1)


@libc("getcwd")
def _getcwd(L):
    cwd = guest_path(os.getcwd())
    buf, size = L.arg(0), L.arg(1)
    if not buf:
        buf = L.malloc_(len(cwd) + 1)
    elif size < len(cwd) + 1:
        return L.ret(0)
    L.m.write(buf, cwd + b"\0")
    L.ret(buf)


@libc("chdir")
def _chdir(L):
    try:
        os.chdir(L.path(0))
        L.ret(0)
    except OSError as e:
        L.errno_from(e)
        L.ret(-1)


# ======================================================================= memory & strings

# (tools/macrun-memory/memory.c answers these itself, and comes here with what is large)
@libc("malloc", "maclayer_malloc")
def _malloc(L):
    L.ret(L.malloc_(L.arg(0)))


@libc("calloc")
def _calloc(L):
    n = L.arg(0) * L.arg(1)
    p = L.malloc_(n)
    if p:
        L.m.write(p, b"\0" * max(n, 1))
    L.ret(p)


@libc("realloc")
def _realloc(L):
    old, size = L.arg(0), L.arg(1)
    p = L.malloc_(size)
    if old and p:
        old_size = L.alloc_sizes.get(old, 0)
        L.m.write(p, L.m.read(old, min(old_size, size)))
        L.free_(old)
    L.ret(p)


@libc("free", "maclayer_free")
def _free(L):
    if L.arg(0):
        L.free_(L.arg(0))


@libc("posix_memalign")
def _posix_memalign(L):
    p = L.malloc_(L.arg(2) + L.arg(1))
    aligned = (p + L.arg(1) - 1) & ~(L.arg(1) - 1)
    L.m.put_u64(L.arg(0), aligned)
    L.ret(0)


@libc("malloc_size", "malloc_usable_size", "maclayer_malloc_size")
def _malloc_size(L):
    L.ret(L.alloc_sizes.get(L.arg(0), 0))


@libc("strlen")
def _strlen(L):
    L.ret(len(L.s(0)))


@libc("strnlen")
def _strnlen(L):
    L.ret(min(len(L.s(0)), L.arg(1)))


def _cmp(a: bytes, b: bytes) -> int:
    for x, y in zip(a, b):
        if x != y:
            return x - y
    return len(a) - len(b) and (a[len(b)] if len(a) > len(b) else -b[len(a)])


@libc("strcmp")
def _strcmp(L):
    L.ret(_cmp(L.s(0), L.s(1)))


@libc("strncmp")
def _strncmp(L):
    n = L.arg(2)
    L.ret(_cmp(L.s(0)[:n], L.s(1)[:n]))


@libc("strcasecmp")
def _strcasecmp(L):
    L.ret(_cmp(L.s(0).lower(), L.s(1).lower()))


@libc("strncasecmp")
def _strncasecmp(L):
    n = L.arg(2)
    L.ret(_cmp(L.s(0)[:n].lower(), L.s(1)[:n].lower()))


@libc("strcpy", "stpcpy")
def _strcpy(L):
    src = L.s(1)
    L.m.write(L.arg(0), src + b"\0")
    L.ret(L.arg(0))


@libc("__strcpy_chk")
def _strcpy_chk(L):
    _strcpy(L)


@libc("strncpy")
def _strncpy(L):
    n = L.arg(2)
    src = L.s(1)[:n]
    L.m.write(L.arg(0), src + b"\0" * (n - len(src)))
    L.ret(L.arg(0))


@libc("strlcpy")
def _strlcpy(L):
    src, n = L.s(1), L.arg(2)
    if n:
        L.m.write(L.arg(0), src[:n - 1] + b"\0")
    L.ret(len(src))


@libc("strcat", "__strcat_chk")
def _strcat(L):
    dst = L.arg(0)
    L.m.write(dst + len(L.m.cstr(dst)), L.s(1) + b"\0")
    L.ret(dst)


@libc("strncat")
def _strncat(L):
    dst = L.arg(0)
    L.m.write(dst + len(L.m.cstr(dst)), L.s(1)[:L.arg(2)] + b"\0")
    L.ret(dst)


@libc("strlcat")
def _strlcat(L):
    dst, n = L.arg(0), L.arg(2)
    cur = L.m.cstr(dst)
    src = L.s(1)
    room = n - len(cur) - 1
    if room > 0:
        L.m.write(dst + len(cur), src[:room] + b"\0")
    L.ret(len(cur) + len(src))


@libc("strchr", "index")
def _strchr(L):
    s, c = L.s(0), L.arg(1) & 0xFF
    if c == 0:
        return L.ret(L.arg(0) + len(s))
    i = s.find(bytes([c]))
    L.ret(L.arg(0) + i if i >= 0 else 0)


@libc("strrchr", "rindex")
def _strrchr(L):
    s, c = L.s(0), L.arg(1) & 0xFF
    if c == 0:
        return L.ret(L.arg(0) + len(s))
    i = s.rfind(bytes([c]))
    L.ret(L.arg(0) + i if i >= 0 else 0)


@libc("strstr")
def _strstr(L):
    i = L.s(0).find(L.s(1))
    L.ret(L.arg(0) + i if i >= 0 else 0)


@libc("strpbrk")
def _strpbrk(L):
    s, chars = L.s(0), set(L.s(1))
    for i, c in enumerate(s):
        if c in chars:
            return L.ret(L.arg(0) + i)
    L.ret(0)


@libc("strspn")
def _strspn(L):
    s, chars = L.s(0), set(L.s(1))
    n = 0
    while n < len(s) and s[n] in chars:
        n += 1
    L.ret(n)


@libc("strcspn")
def _strcspn(L):
    s, chars = L.s(0), set(L.s(1))
    n = 0
    while n < len(s) and s[n] not in chars:
        n += 1
    L.ret(n)


@libc("strtok")
def _strtok(L):
    start = L.arg(0) or L.strtok_state
    if not start:
        return L.ret(0)
    s, delim = L.m.cstr(start), set(L.s(1))
    i = 0
    while i < len(s) and s[i] in delim:
        i += 1
    if i == len(s):
        L.strtok_state = 0
        return L.ret(0)
    j = i
    while j < len(s) and s[j] not in delim:
        j += 1
    if j < len(s):
        L.m.write(start + j, b"\0")
        L.strtok_state = start + j + 1
    else:
        L.strtok_state = 0
    L.ret(start + i)


@libc("strdup")
def _strdup(L):
    L.ret(L.new_cstr(L.s(0)))


@libc("strndup")
def _strndup(L):
    L.ret(L.new_cstr(L.s(0)[:L.arg(1)]))


@libc("memcpy", "memmove", "__memcpy_chk", "__memmove_chk")
def _memcpy(L):
    n = L.arg(2)
    if n:
        L.m.write(L.arg(0), L.m.read(L.arg(1), n))
    L.ret(L.arg(0))


@libc("memset", "__memset_chk")
def _memset(L):
    n = L.arg(2)
    if n:
        L.m.write(L.arg(0), bytes([L.arg(1) & 0xFF]) * n)
    L.ret(L.arg(0))


@libc("bzero")
def _bzero(L):
    if L.arg(1):
        L.m.write(L.arg(0), b"\0" * L.arg(1))


@libc("memcmp", "bcmp")
def _memcmp(L):
    n = L.arg(2)
    L.ret(_cmp(L.m.read(L.arg(0), n), L.m.read(L.arg(1), n)) if n else 0)


@libc("memchr")
def _memchr(L):
    data = L.m.read(L.arg(0), L.arg(2))
    i = data.find(bytes([L.arg(1) & 0xFF]))
    L.ret(L.arg(0) + i if i >= 0 else 0)


@libc("strerror")
def _strerror(L):
    msg = darwin_strerror(L.iarg(0)).encode()
    L.ret(L.new_cstr(msg))


@libc("__error")
def _error(L):
    L.ret(L.errno_addr)


# ======================================================================= numbers

def _parse_int(s: bytes, base: int):
    i = 0
    while i < len(s) and s[i:i + 1] in (b" ", b"\t", b"\n", b"\r", b"\v", b"\f"):
        i += 1
    start = i
    sign = 1
    if i < len(s) and s[i:i + 1] in (b"+", b"-"):
        sign = -1 if s[i:i + 1] == b"-" else 1
        i += 1
    if base in (0, 16) and s[i:i + 2].lower() == b"0x":
        i += 2
        base = 16
    elif base == 0:
        base = 8 if s[i:i + 1] == b"0" else 10
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"[:base]
    j = i
    while j < len(s) and chr(s[j]).lower() in digits:
        j += 1
    if j == i:
        return 0, start
    return sign * int(s[i:j].decode(), base), j


@libc("atoi", "atol", "atoll")
def _atoi(L):
    L.ret(_parse_int(L.s(0), 10)[0])


@libc("strtol", "strtoll", "strtoul", "strtoull", "strtoimax", "strtoumax")
def _strtol(L):
    v, end = _parse_int(L.s(0), L.iarg(2))
    if L.arg(1):
        L.m.put_u64(L.arg(1), L.arg(0) + end)
    L.ret(v)


_FLOAT_RE = re.compile(rb"\s*([+-]?(?:inf(?:inity)?|nan|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?))", re.I)


def _parse_float(L):
    s = L.s(0)
    m = _FLOAT_RE.match(s)
    return (float(m.group(1)), m.end()) if m else (0.0, 0)


@libc("strtod")
def _strtod(L):
    v, end = _parse_float(L)
    if L.arg(1):
        L.m.put_u64(L.arg(1), L.arg(0) + end)
    L.m.set_d(0, v)


@libc("atof")
def _atof(L):
    L.m.set_d(0, _parse_float(L)[0])


@libc("strtof")
def _strtof(L):
    v, end = _parse_float(L)
    if L.arg(1):
        L.m.put_u64(L.arg(1), L.arg(0) + end)
    L.m.set_s(0, v)


@libc("abs", "labs", "llabs")
def _abs(L):
    L.ret(abs(L.sarg(0)))


@libc("rand", "random")
def _rand(L):
    L.ret(L.rng.randrange(0, 2 ** 31))


@libc("srand", "srandom")
def _srand(L):
    L.rng.seed(L.arg(0) & 0xFFFFFFFF)


@libc("arc4random")
def _arc4random(L):
    L.ret(random.getrandbits(32))


@libc("arc4random_uniform")
def _arc4random_uniform(L):
    n = L.arg(0) & 0xFFFFFFFF
    L.ret(random.randrange(n) if n else 0)


@libc("qsort")
def _qsort(L):
    base, n, size, cmp = L.arg(0), L.arg(1), L.arg(2), L.arg(3)
    if n < 2:
        return
    items = [L.m.read(base + i * size, size) for i in range(n)]
    a = L.malloc_(size)
    b = L.malloc_(size)
    import functools

    def compare(x, y):
        L.m.write(a, x)
        L.m.write(b, y)
        r = L.m.call(cmp, a, b) & 0xFFFFFFFF
        return r - (1 << 32) if r >> 31 else r

    items.sort(key=functools.cmp_to_key(compare))
    L.m.write(base, b"".join(items))


@libc("bsearch")
def _bsearch(L):
    key, base, n, size, cmp = (L.arg(i) for i in range(5))
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi) // 2
        r = L.m.call(cmp, key, base + mid * size) & 0xFFFFFFFF
        r = r - (1 << 32) if r >> 31 else r
        if r == 0:
            return L.ret(base + mid * size)
        if r < 0:
            hi = mid
        else:
            lo = mid + 1
    L.ret(0)


# ======================================================================= math (double in d0/d1)

def _math1(name, fn):
    @libc(name)
    def impl(L):
        try:
            L.m.set_d(0, fn(L.m.d(0)))
        except (ValueError, OverflowError):
            L.m.set_d(0, float("nan"))
    return impl


for _n, _f in {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "fabs": math.fabs,
               "floor": math.floor, "ceil": math.ceil, "log": math.log, "log10": math.log10, "log2": math.log2,
               "exp": math.exp, "round": lambda v: float(math.floor(v + 0.5)) if v >= 0 else -float(math.floor(-v + 0.5)),
               "trunc": math.trunc, "atan": math.atan, "asin": math.asin, "acos": math.acos,
               "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "cbrt": lambda v: math.copysign(abs(v) ** (1 / 3), v)}.items():
    _math1(_n, lambda v, _fn=_f: float(_fn(v)))


@libc("pow")
def _pow(L):
    try:
        L.m.set_d(0, math.pow(L.m.d(0), L.m.d(1)))
    except (ValueError, OverflowError):
        L.m.set_d(0, float("nan"))


@libc("atan2")
def _atan2(L):
    L.m.set_d(0, math.atan2(L.m.d(0), L.m.d(1)))


@libc("fmod")
def _fmod(L):
    try:
        L.m.set_d(0, math.fmod(L.m.d(0), L.m.d(1)))
    except ValueError:
        L.m.set_d(0, float("nan"))


@libc("hypot")
def _hypot(L):
    L.m.set_d(0, math.hypot(L.m.d(0), L.m.d(1)))


# ======================================================================= ctype

@libc("__maskrune", "__istype")
def _maskrune(L):
    L.ret(_ctype_mask(L.iarg(0)) & L.arg(1))


@libc("__toupper", "toupper")
def _toupper(L):
    c = L.iarg(0)
    L.ret(ord(chr(c).upper()) if 0 <= c < 128 else c)


@libc("__tolower", "tolower")
def _tolower(L):
    c = L.iarg(0)
    L.ret(ord(chr(c).lower()) if 0 <= c < 128 else c)


for _name, _mask in {"isalpha": CT_A, "isdigit": CT_D, "isspace": CT_S, "isupper": CT_U, "islower": CT_L,
                     "isalnum": CT_A | CT_D, "ispunct": CT_P, "isxdigit": CT_X, "isprint": CT_R,
                     "isgraph": CT_G, "iscntrl": CT_C, "isblank": CT_B}.items():
    libc(_name)(lambda L, _m=_mask: L.ret(1 if _ctype_mask(L.iarg(0)) & _m else 0))


# ======================================================================= process & environment

@libc("exit", "_exit", "_Exit")
def _exit(L):
    from .runtime import GuestExit

    code = L.arg(0) & 0xFF
    if L.stub_kind == "exit":
        L.do_exit_handlers()
    L.flush_all()
    if L.forked is not None:
        from .forking import exit_child

        return exit_child(L, code)
    raise GuestExit(code)


@libc("abort")
def _abort(L):
    from .runtime import GuestExit

    L.flush_all()
    L.err.write(b"Abort trap: 6\n")
    raise GuestExit(134)


@libc("__stack_chk_fail")
def _stack_chk_fail(L):
    from .runtime import GuestExit

    L.err.write(b"stack buffer overflow detected in " + "\n    called from ".join(L.m.backtrace()).encode() + b"\n")
    raise GuestExit(134)


@libc("__assert_rtn")
def _assert_rtn(L):
    from .runtime import GuestExit

    L.err.write(b"Assertion failed: (%s), function %s, file %s, line %d.\n" % (L.s(3), L.s(0), L.s(1),
                                                                                L.iarg(2)))
    raise GuestExit(134)


@libc("atexit")
def _atexit(L):
    L.atexit.append(L.arg(0))
    L.ret(0)


@libc("__cxa_atexit")
def _cxa_atexit(L):
    L.ret(0)


@libc("getenv")
def _getenv(L):
    name = L.s(0).decode("utf-8", "replace")
    if name not in L.m.env:
        return L.ret(0)
    key = "env:" + name
    if key not in L.data:
        L.data[key] = L.new_cstr(L.m.env[name].encode())
    L.ret(L.data[key])


@libc("setenv")
def _setenv(L):
    L.m.env[L.s(0).decode()] = L.s(1).decode()
    L.data.pop("env:" + L.s(0).decode(), None)
    L.ret(0)


@libc("unsetenv")
def _unsetenv(L):
    L.m.env.pop(L.s(0).decode(), None)
    L.ret(0)


@libc("getpid")
def _getpid(L):
    L.ret(os.getpid())


@libc("getuid", "geteuid", "getgid", "getegid")
def _getuid(L):
    L.ret(20 if L.stub_kind.endswith("gid") else 501)     # (group 20: staff)


@libc("setlocale")
def _setlocale(L):
    """(category or 0 for all, name; "": what the environment says; NULL: only ask)"""
    now = L.data.setdefault("locales", ["C"] * 7)             # [all], collate, ctype, monetary, numeric, time, messages
    category, name = L.iarg(0), L.s(1).decode("utf-8", "replace") if L.arg(1) else None
    if not 0 <= category <= 6:
        return L.ret(0)
    which = range(1, 7) if category == 0 else (category,)
    if name is not None:
        parts = name.split("/")
        chosen = dict(zip(range(1, 7), parts)) if len(parts) == 6 and category == 0 else dict.fromkeys(which, name)
        for i, n in chosen.items():
            if not n:
                own = ("", "LC_COLLATE", "LC_CTYPE", "LC_MONETARY", "LC_NUMERIC", "LC_TIME", "LC_MESSAGES")[i]
                n = L.m.env.get("LC_ALL") or L.m.env.get(own) or L.m.env.get("LANG") or "C"
            if not re.fullmatch(r"C|POSIX|C\.UTF-8|UTF-8|[a-z]{2,3}(_[A-Z]{2})?(\.[\w-]+)?(@\w+)?", n):
                return L.ret(0)
            chosen[i] = n
        for i, n in chosen.items():
            now[i] = n
    told = now[category] if category else now[1] if len(set(now[1:])) == 1 else "/".join(now[1:])
    key = "locale:" + told
    if key not in L.data:
        L.data[key] = L.new_cstr(told.encode())
    L.ret(L.data[key])


@libc("sysconf")
def _sysconf(L):
    L.ret({29: L.m.PAGE, 58: os.cpu_count() or 1}.get(L.iarg(0), 0))


@libc("ioctl")
def _ioctl(L):
    L.set_errno(EINVAL)
    L.ret(-1)


@libc("getopt")
def _getopt(L):
    argc, argv, opts = L.iarg(0), L.arg(1), L.s(2)
    optind_cell = L.data["_optind"]
    optind = struct.unpack("<i", L.m.read(optind_cell, 4))[0]
    if struct.unpack("<i", L.m.read(L.data["_optreset"], 4))[0]:
        L.optpos = 1
        L.m.write(L.data["_optreset"], struct.pack("<i", 0))
    if optind >= argc:
        return L.ret(0xFFFFFFFF)
    arg = L.m.cstr(L.m.u64(argv + 8 * optind))
    if L.optpos == 1:
        if arg == b"--":
            L.m.write(optind_cell, struct.pack("<i", optind + 1))
            return L.ret(0xFFFFFFFF)
        if len(arg) < 2 or arg[0:1] != b"-":
            return L.ret(0xFFFFFFFF)
    c = arg[L.optpos]
    L.optpos += 1
    idx = opts.find(bytes([c]))
    L.m.write(L.data["_optopt"], struct.pack("<i", c))

    def advance():
        nonlocal optind
        if L.optpos >= len(arg):
            optind += 1
            L.optpos = 1
        L.m.write(optind_cell, struct.pack("<i", optind))

    if idx < 0 or c == ord(":"):
        advance()
        prog = L.m.cstr(L.m.u64(L.data["___progname"]))
        L.err.write(prog + b": illegal option -- " + bytes([c]) + b"\n")
        return L.ret(ord("?"))
    if idx + 1 < len(opts) and opts[idx + 1:idx + 2] == b":":
        if L.optpos < len(arg):
            L.m.put_u64(L.data["_optarg"], L.m.u64(argv + 8 * optind) + L.optpos)
            optind += 1
        elif optind + 1 < argc:
            L.m.put_u64(L.data["_optarg"], L.m.u64(argv + 8 * (optind + 1)))
            optind += 2
        else:
            L.optpos = 1
            L.m.write(optind_cell, struct.pack("<i", optind + 1))
            return L.ret(ord(":") if opts[:1] == b":" else ord("?"))
        L.optpos = 1
        L.m.write(optind_cell, struct.pack("<i", optind))
        return L.ret(c)
    advance()
    L.ret(c)


# ======================================================================= time

@libc("time")
def _time(L):
    t = int(time.time())
    if L.arg(0):
        L.m.put_u64(L.arg(0), t)
    L.ret(t)


@libc("clock")
def _clock(L):
    L.ret(int(time.process_time() * 1_000_000))


@libc("gettimeofday")
def _gettimeofday(L):
    t = time.time()
    if L.arg(0):
        L.m.write(L.arg(0), struct.pack("<qi4x", int(t), int((t % 1) * 1e6)))
    L.ret(0)


@libc("clock_gettime")
def _clock_gettime(L):
    t = time.time() if L.iarg(0) == 0 else time.monotonic()
    L.m.write(L.arg(1), struct.pack("<qq", int(t), int((t % 1) * 1e9)))
    L.ret(0)


@libc("mach_absolute_time")
def _mach_absolute_time(L):
    L.ret(L.m.ticks())


@libc("mach_timebase_info")
def _mach_timebase_info(L):
    L.m.write(L.arg(0), struct.pack("<II", *L.m.TIMEBASE))
    L.ret(0)


def _tm_bytes(unix: int, utc: bool) -> bytes:
    """struct tm (Darwin): 9 ints, long tm_gmtoff, char *tm_zone"""
    from .foundation_time import MAX_UNIX, MIN_UNIX, from_unix

    unix -= (1 << 64) if unix >> 63 else 0
    t = from_unix(min(max(unix, MIN_UNIX), MAX_UNIX)) if utc else from_unix(min(max(unix, MIN_UNIX), MAX_UNIX), None)
    off = 0 if utc else int(t.utcoffset().total_seconds())
    summer = 0 if utc else int(time.localtime(unix).tm_isdst > 0) if 0 <= unix < 32503680000 else 0
    return struct.pack("<9i4xq8x", t.second, t.minute, t.hour, t.day, t.month - 1, t.year - 1900, (t.weekday() + 1) % 7,
                       t.timetuple().tm_yday - 1, summer, off)


@libc("localtime", "gmtime")
def _localtime(L):
    t = L.m.u64(L.arg(0))
    buf = L.data.setdefault("tm", L.malloc_(56))
    L.m.write(buf, _tm_bytes(t, L.stub_kind == "gmtime"))
    L.ret(buf)


@libc("localtime_r", "gmtime_r")
def _localtime_r(L):
    t = L.m.u64(L.arg(0))
    L.m.write(L.arg(1), _tm_bytes(t, L.stub_kind == "gmtime_r"))
    L.ret(L.arg(1))


@libc("strftime")
def _strftime(L):
    vals = struct.unpack("<9i", L.m.read(L.arg(3), 36))
    st = time.struct_time((vals[5] + 1900, vals[4] + 1, vals[3], vals[2], vals[1], vals[0], (vals[6] - 1) % 7,
                           vals[7] + 1, vals[8]))
    try:
        out = time.strftime(L.s(2).decode("utf-8", "replace"), st).encode()
    except ValueError:
        out = b""
    if len(out) + 1 > L.arg(1):
        return L.ret(0)
    L.m.write(L.arg(0), out + b"\0")
    L.ret(len(out))


# ======================================================================= dyld / runtime glue

@libc("dyld_stub_binder")
def _dyld_stub_binder(L):
    raise MacLayerError("lazy binding was not resolved")




@libc("pthread_once")
def _pthread_once(L):
    ctl = L.arg(0)
    if L.m.u64(ctl) != 1:
        L.m.put_u64(ctl, 1)
        L.m.call(L.arg(1))
    L.ret(0)






@libc("_NSGetExecutablePath")
def _ns_exe_path(L):
    """(buffer, *size): -1 and the size needed if there is less room"""
    p = guest_path(L.m.exe_path) + b"\0"
    if L.arg(1) and L.m.u32(L.arg(1)) < len(p) or not L.arg(0):
        if L.arg(1):
            L.m.write(L.arg(1), struct.pack("<I", len(p)))
        return L.ret(-1)
    L.m.write(L.arg(0), p)
    L.ret(0)



@libc("objc_autoreleasePoolPush", "objc_autoreleasePoolPop")
def _objc_pool(L):
    L.ret(0)


# ======================================================================= more POSIX / Darwin

@libc("__chkstk_darwin", "___chkstk_darwin", "flockfile", "funlockfile", "__cxa_finalize")
def _noop(L):
    pass


# ---------------------------------------------------------------- <uuid/uuid.h>: uuid_t is 16 bytes

@libc("uuid_generate", "uuid_generate_random", "uuid_generate_time", "uuid_generate_early_random")
def _uuid_generate(L):
    import uuid as pyuuid

    L.m.write(L.arg(0), (pyuuid.uuid1() if L.stub_kind == "uuid_generate_time" else pyuuid.uuid4()).bytes)


@libc("uuid_parse")
def _uuid_parse(L):
    import uuid as pyuuid

    text = L.s(0).decode("ascii", "replace")
    if len(text) != 36:
        return L.ret(0xFFFFFFFF)
    try:
        L.m.write(L.arg(1), pyuuid.UUID(text).bytes)
        L.ret(0)
    except ValueError:
        L.ret(0xFFFFFFFF)


@libc("uuid_unparse", "uuid_unparse_lower", "uuid_unparse_upper")
def _uuid_unparse(L):
    import uuid as pyuuid

    text = str(pyuuid.UUID(bytes=L.m.read(L.arg(0), 16)))
    L.m.write(L.arg(1), (text if L.stub_kind == "uuid_unparse_lower" else text.upper()).encode() + b"\0")


@libc("uuid_clear")
def _uuid_clear(L):
    L.m.write(L.arg(0), bytes(16))


@libc("uuid_copy")
def _uuid_copy(L):
    L.m.write(L.arg(0), L.m.read(L.arg(1), 16))


@libc("uuid_compare")
def _uuid_compare(L):
    a, b = L.m.read(L.arg(0), 16), L.m.read(L.arg(1), 16)
    L.ret(((a > b) - (a < b)) & 0xFFFFFFFF)


@libc("uuid_is_null")
def _uuid_is_null(L):
    L.ret(1 if L.m.read(L.arg(0), 16) == bytes(16) else 0)


@libc("gethostuuid")
def _gethostuuid(L):
    import uuid as pyuuid

    L.m.write(L.arg(0), pyuuid.uuid5(pyuuid.NAMESPACE_DNS, str(pyuuid.getnode())).bytes)
    L.ret(0)


@libc("availability_version_check")
def _availability(L):
    L.ret(1)     # "is this OS at least version x?": yes (maclayer presents a current macOS)


@libc("___mb_cur_max", "___mb_cur_max_l")
def _mb_cur_max(L):
    L.ret(4)


@libc("fcntl")
def _fcntl(L):
    L.ret(0)


@libc("getprogname")
def _getprogname(L):
    L.ret(L.m.u64(L.data["___progname"]))


@libc("nl_langinfo")
def _nl_langinfo(L):
    key = "langinfo:%d" % L.iarg(0)
    if key not in L.data:
        days = "Sunday Monday Tuesday Wednesday Thursday Friday Saturday".split()
        months = "January February March April May June July August September October November December".split()
        said = {0: "UTF-8", 1: "%a %b %e %H:%M:%S %Y", 2: "%m/%d/%y", 3: "%H:%M:%S", 4: "%I:%M:%S %p", 5: "AM", 6: "PM", 50: ".",
                52: "^[yY]", 53: "^[nN]", 56: "-", 57: "md"}
        said.update({7 + i: d for i, d in enumerate(days)})
        said.update({14 + i: d[:3] for i, d in enumerate(days)})
        said.update({21 + i: m for i, m in enumerate(months)})
        said.update({33 + i: m[:3] for i, m in enumerate(months)})
        L.data[key] = L.new_cstr(said.get(L.iarg(0), "").encode())
    L.ret(L.data[key])


@libc("uselocale", "newlocale", "duplocale")
def _uselocale(L):
    L.ret(0x1)


@libc("freelocale")
def _freelocale(L):
    pass


@libc("strerror_r")
def _strerror_r(L):
    msg = darwin_strerror(L.iarg(0)).encode()[:max(L.arg(2) - 1, 0)]
    L.m.write(L.arg(1), msg + b"\0")
    L.ret(0)


@libc("strcoll")
def _strcoll(L):
    L.ret(_cmp(L.s(0), L.s(1)))


@libc("gethostname")
def _gethostname(L):
    import socket

    name = socket.gethostname().encode()[:max(L.arg(1) - 1, 0)]
    L.m.write(L.arg(0), name + b"\0")
    L.ret(0)


def _passwd(L, kind: str) -> int:
    key = "pw:" + kind
    if key not in L.data:
        user = (os.environ.get("USERNAME") or os.environ.get("USER") or "user").encode()
        name = L.new_cstr(user if kind == "pw" else b"staff")
        home = L.new_cstr(guest_path(os.path.expanduser("~")))
        from .process import user_shell

        shell = L.new_cstr(user_shell().encode())
        empty = L.new_cstr(b"")
        if kind == "pw":
            # struct passwd: name, passwd, uid, gid, change, class, gecos, dir, shell, expire, fields
            blob = struct.pack("<QQIIqQQQQqi4x", name, empty, 501, 20, 0, empty, empty, home, shell, 0, 0)
        else:
            # struct group: name, passwd, gid, members
            blob = struct.pack("<QQi4xQ", name, empty, 20, 0)
        addr = L.malloc_(len(blob))
        L.m.write(addr, blob)
        L.data[key] = addr
    return L.data[key]


@libc("getpwuid", "getpwnam")
def _getpwuid(L):
    L.ret(_passwd(L, "pw"))


@libc("getgrgid", "getgrnam")
def _getgrgid(L):
    L.ret(_passwd(L, "gr"))


@libc("readlink")
def _readlink(L):
    try:
        target = os.readlink(L.path(0)).encode()
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    n = min(len(target), L.arg(2))
    L.m.write(L.arg(1), target[:n])
    L.ret(n)


@libc("realpath")
def _realpath(L):
    try:
        p = guest_path(os.path.realpath(L.path(0)))
    except OSError as e:
        L.errno_from(e)
        return L.ret(0)
    buf = L.arg(1) or L.malloc_(1024)
    L.m.write(buf, p + b"\0")
    L.ret(buf)


@libc("tmpfile")
def _tmpfile(L):
    import tempfile

    fh = tempfile.TemporaryFile()
    L.ret(L._new_file(GuestFile(fh, "<tmpfile>", True, True, L._next_fd())))


@libc("memset_pattern16", "memset_pattern8", "memset_pattern4")
def _memset_pattern(L):
    n = L.arg(2)
    pat = L.m.read(L.arg(1), 16)
    if n:
        L.m.write(L.arg(0), (pat * (n // 16 + 1))[:n])


@libc("__sprintf_chk")
def _sprintf_chk(L):
    data = L.vformat(3)
    L.m.write(L.arg(0), data + b"\0")
    L.ret(len(data))


@libc("__snprintf_chk")
def _snprintf_chk(L):
    data = L.vformat(4)
    _store_string(L, L.arg(0), L.arg(1), data)
    L.ret(len(data))


@libc("__vsnprintf_chk")
def _vsnprintf_chk(L):
    data = L.vformat(4, L.arg(5))
    _store_string(L, L.arg(0), L.arg(1), data)
    L.ret(len(data))


@libc("__strncpy_chk")
def _strncpy_chk(L):
    _strncpy(L)


@libc("__strncat_chk")
def _strncat_chk(L):
    _strncat(L)


@libc("__strlcpy_chk")
def _strlcpy_chk(L):
    _strlcpy(L)


@libc("__strlcat_chk")
def _strlcat_chk(L):
    _strlcat(L)


# --- directories: Darwin's struct dirent (64-bit inodes)
DT = {"dir": 4, "file": 8, "link": 10}


@libc("opendir")
def _opendir(L):
    path = L.path(0)
    try:
        entries = [".", ".."] + sorted(os.listdir(path))
    except OSError as e:
        L.errno_from(e)
        return L.ret(0)
    handle = L.malloc_(2048)
    L.data.setdefault("dirs", {})[handle] = (path, entries, [0])
    L.ret(handle)


@libc("readdir")
def _readdir(L):
    d = L.data.get("dirs", {}).get(L.arg(0))
    if d is None:
        return L.ret(0)
    path, entries, pos = d
    if pos[0] >= len(entries):
        return L.ret(0)
    pos[0] += 1
    buf = L.arg(0) + 8  # dirent storage lives inside the DIR handle
    L.m.write(buf, _dirent(path, entries[pos[0] - 1], pos[0]))
    L.ret(buf)


def _dirent(path, name: str, number: int) -> bytes:
    full = os.path.join(path, name)
    kind = DT["link"] if os.path.islink(full) else DT["dir"] if os.path.isdir(full) else DT["file"]
    nb = name.encode()[:1023]
    return struct.pack("<QQHHB", number, number, 21 + len(nb) + 1, len(nb), kind) + nb + b"\0"


@libc("scandir")
def _scandir(L):
    """An allocated array of allocated entries, chosen and sorted by the program's functions."""
    import functools

    path, out, select, compare = L.path(0), L.arg(1), L.arg(2), L.arg(3)
    try:
        names = [".", ".."] + sorted(os.listdir(path))
    except OSError as e:
        L.errno_from(e)
        return L.ret(-1)
    found = []
    for i, name in enumerate(names):
        rec = _dirent(path, name, i + 1)
        p = L.malloc_(len(rec))
        L.m.write(p, rec)
        if select and not L.m.call(select, p) & 0xFFFFFFFF:
            L.free_(p)
        else:
            found.append(p)
    if compare:
        cells = L.malloc_(16)

        def order(x, y):
            L.m.write(cells, struct.pack("<QQ", x, y))
            r = L.m.call(compare, cells, cells + 8) & 0xFFFFFFFF
            return r - (1 << 32) if r >> 31 else r

        found.sort(key=functools.cmp_to_key(order))
        L.free_(cells)
    array = L.malloc_(8 * max(1, len(found)))
    L.m.write(array, struct.pack(f"<{len(found)}Q", *found))
    L.m.write(out, struct.pack("<Q", array))
    L.ret(len(found))


@libc("alphasort")
def _alphasort(L):
    a, b = (L.m.cstr(L.m.u64(L.arg(i)) + 21) for i in (0, 1))
    L.ret((a > b) - (a < b))


@libc("closedir")
def _closedir(L):
    L.data.get("dirs", {}).pop(L.arg(0), None)
    L.ret(0)


@libc("rewinddir")
def _rewinddir(L):
    d = L.data.get("dirs", {}).get(L.arg(0))
    if d:
        d[2][0] = 0


# --- wide characters (wchar_t is 32-bit on Darwin)
def _wread(L, addr: int) -> List[int]:
    out = []
    while True:
        c = struct.unpack("<I", L.m.read(addr + 4 * len(out), 4))[0]
        if not c:
            return out
        out.append(c)


def _wwrite(L, addr: int, chars: List[int]) -> None:
    L.m.write(addr, struct.pack(f"<{len(chars) + 1}I", *chars, 0))


@libc("wcslen")
def _wcslen(L):
    L.ret(len(_wread(L, L.arg(0))))


@libc("wcscpy")
def _wcscpy(L):
    _wwrite(L, L.arg(0), _wread(L, L.arg(1)))
    L.ret(L.arg(0))


@libc("wcscat")
def _wcscat(L):
    _wwrite(L, L.arg(0), _wread(L, L.arg(0)) + _wread(L, L.arg(1)))
    L.ret(L.arg(0))


@libc("wcscmp")
def _wcscmp(L):
    a, b = _wread(L, L.arg(0)), _wread(L, L.arg(1))
    L.ret(0 if a == b else (-1 if a < b else 1))


@libc("mbstowcs", "mbsrtowcs")
def _mbstowcs(L):
    src = L.arg(1)
    if L.stub_kind == "mbsrtowcs":
        src = L.m.u64(src)
    text = L.m.cstr(src).decode("utf-8", "replace")
    chars = [ord(c) for c in text][:L.arg(2)]
    if L.arg(0):
        _wwrite(L, L.arg(0), chars)
    L.ret(len(chars))


@libc("wcstombs")
def _wcstombs(L):
    data = "".join(chr(c) for c in _wread(L, L.arg(1))).encode("utf-8")[:L.arg(2)]
    if L.arg(0):
        L.m.write(L.arg(0), data + (b"\0" if len(data) < L.arg(2) else b""))
    L.ret(len(data))


@libc("mbrtowc", "mbtowc")
def _mbrtowc(L):
    pwc, s, n = L.arg(0), L.arg(1), L.arg(2)
    if not s:
        return L.ret(0)
    raw = L.m.read(s, min(max(n, 1), 4))
    if raw[0] == 0:
        if pwc:
            L.m.write(pwc, b"\0\0\0\0")
        return L.ret(0)
    length = 1 if raw[0] < 0x80 else 2 if raw[0] >> 5 == 6 else 3 if raw[0] >> 4 == 14 else 4
    if length > len(raw):
        return L.ret((1 << 64) - 2)  # (size_t)-2: incomplete
    try:
        ch = raw[:length].decode("utf-8")
    except UnicodeDecodeError:
        L.set_errno(92)  # EILSEQ
        return L.ret((1 << 64) - 1)
    if pwc:
        L.m.write(pwc, struct.pack("<I", ord(ch)))
    L.ret(length)


@libc("mbsinit")
def _mbsinit(L):
    L.ret(1)


@libc("wcrtomb", "wctomb")
def _wcrtomb(L):
    b = chr(L.arg(1) & 0x1FFFFF).encode("utf-8", "replace")
    if L.arg(0):
        L.m.write(L.arg(0), b)
    L.ret(len(b))


@libc("wcwidth")
def _wcwidth(L):
    c = L.arg(0) & 0xFFFFFFFF
    L.ret(0 if c == 0 else 1 if c >= 32 else 0xFFFFFFFF)


@libc("wprintf")
def _wprintf(L):
    fmt = "".join(chr(c) for c in _wread(L, L.arg(0))).encode("utf-8")
    L.ret(L.write_file(L.m.u64(L.data["___stdoutp"]), L.format(fmt, *L._varargs(1))))


# --- iconv (identity conversion; enough for UTF-8 based tools)
@libc("iconv_open")
def _iconv_open(L):
    L.ret(L.malloc_(16))


@libc("iconv_close")
def _iconv_close(L):
    L.ret(0)


@libc("iconv")
def _iconv(L):
    inbuf_pp, inleft_p, outbuf_pp, outleft_p = L.arg(1), L.arg(2), L.arg(3), L.arg(4)
    if not inbuf_pp or not L.m.u64(inbuf_pp):
        return L.ret(0)
    inbuf, inleft = L.m.u64(inbuf_pp), L.m.u64(inleft_p)
    outbuf, outleft = L.m.u64(outbuf_pp), L.m.u64(outleft_p)
    n = min(inleft, outleft)
    L.m.write(outbuf, L.m.read(inbuf, n))
    L.m.put_u64(inbuf_pp, inbuf + n)
    L.m.put_u64(inleft_p, inleft - n)
    L.m.put_u64(outbuf_pp, outbuf + n)
    L.m.put_u64(outleft_p, outleft - n)
    L.ret(0)


# --- sscanf (common conversions)
_SCAN = re.compile(rb"%(\*)?(\d+)?(hh|h|ll|l|L|j|z|q)?([diouxXfeEgGscn%]|\[[^\]]+\])")


@libc("sscanf")
def _sscanf(L):
    text, fmt = L.s(0), L.s(1)
    next_ptr, _ = L._varargs(2)
    ti, fi, count = 0, 0, 0
    while fi < len(fmt):
        c = fmt[fi:fi + 1]
        if c.isspace():
            while ti < len(text) and text[ti:ti + 1].isspace():
                ti += 1
            fi += 1
            continue
        if c != b"%":
            if text[ti:ti + 1] != c:
                break
            ti += 1
            fi += 1
            continue
        m = _SCAN.match(fmt, fi)
        if not m:
            break
        fi = m.end()
        skip, width, length, conv = m.groups()
        width = int(width) if width else None
        if conv == b"%":
            if text[ti:ti + 1] != b"%":
                break
            ti += 1
            continue
        if conv == b"n":
            if not skip:
                L.m.write(next_ptr(), struct.pack("<i", ti))
            continue
        if conv not in (b"c",) and not conv.startswith(b"["):
            while ti < len(text) and text[ti:ti + 1].isspace():
                ti += 1
        if ti >= len(text):
            break
        if conv in b"diouxX":
            base = {b"d": 10, b"i": 0, b"u": 10, b"o": 8, b"x": 16, b"X": 16}[conv]
            chunk = text[ti:ti + width] if width else text[ti:]
            v, used = _parse_int(chunk, base)
            if used == 0:
                break
            ti += used
            if not skip:
                size = 8 if length in (b"l", b"ll", b"j", b"z", b"q") else 2 if length == b"h" else 1 if length == b"hh" else 4
                L.m.write(next_ptr(), (v & ((1 << (8 * size)) - 1)).to_bytes(size, "little"))
                count += 1
        elif conv in b"feEgG":
            mm = _FLOAT_RE.match(text, ti)
            if not mm:
                break
            v = float(mm.group(1))
            ti = mm.end()
            if not skip:
                L.m.write(next_ptr(), struct.pack("<d" if length in (b"l", b"L") else "<f", v))
                count += 1
        elif conv == b"s":
            j = ti
            while j < len(text) and not text[j:j + 1].isspace() and (width is None or j - ti < width):
                j += 1
            if not skip:
                L.m.write(next_ptr(), text[ti:j] + b"\0")
                count += 1
            ti = j
        elif conv == b"c":
            n = width or 1
            if not skip:
                L.m.write(next_ptr(), text[ti:ti + n])
                count += 1
            ti += n
        elif conv.startswith(b"["):
            spec = conv[1:-1]
            neg = spec.startswith(b"^")
            chars = set(spec[1:] if neg else spec)
            j = ti
            while j < len(text) and ((text[j] not in chars) if neg else (text[j] in chars)) and \
                    (width is None or j - ti < width):
                j += 1
            if j == ti:
                break
            if not skip:
                L.m.write(next_ptr(), text[ti:j] + b"\0")
                count += 1
            ti = j
    L.ret(count if count or ti < len(text) else 0xFFFFFFFF)


# More implementations register themselves on import: pthreads, locks and TLV; more POSIX calls;
# dyld, the unwinder and other Darwin runtime calls.
for _module in ("unavailable", "unified_log", "threads", "forking", "signals", "posix", "modes", "darwin", "mach_ports", "terminal", "process", "events", "net", "filelocks", "ttys", "objc", "objc_dynamic", "foundation",
                "appkit", "pathops", "autolayout", "stackview", "nib", "storyboard", "attributed", "coregraphics", "corefoundation", "dispatch", "watchers",
                "foundation_extras", "foundation_time", "foundation_calendar", "foundation_plist", "foundation_collections", "foundation_tables", "kvo", "exceptions", "foundation_geometry", "foundation_misc", "appkit_extras", "appkit_tree", "appkit_fonts", "coregraphics_image", "coretext", "gradients", "appkit_controls", "appkit_drawing", "bezier", "foundation_archive", "typedstream", "foundation_decimal", "foundation_net", "websockets", "foundation_units", "foundation_more", "foundation_strings", "foundation_predicate", "foundation_operation", "foundation_task", "foundation_invocation", "foundation_objects", "foundation_values", "foundation_xml", "system_more", "authorization", "eventkit", "corelocation", "iokit", "pcstate", "diskarbitration", "appkit_events", "quartz_events", "appkit_windows", "appkit_scroll", "appkit_containers", "appkit_cursor", "appkit_buttons", "appkit_grid", "appkit_indicators", "appkit_toolbar", "appkit_cells", "appkit_table", "appkit_collection", "appkit_matrix", "appkit_popup", "appkit_spelling", "appkit_rules", "appkit_predicates", "controllers", "bindings", "appkit_fields", "appkit_combo", "appkit_textkit", "appkit_text", "appkit_textview", "uniform_types", "appkit_panels", "richtext", "appkit_pasteboard", "appkit_drag", "appkit_collection_drag", "appkit_popover", "appkit_sharing", "appkit_bitmaps", "pdfkit", "pdfannotation", "cgpdf", "pdfview", "foundation_filewrapper", "file_attributes", "appkit_saving", "posix_more", "cf_streams", "launch_services", "icu", "icu_formats", "apple_events", "sec_transforms", "accessibility", "cf_text", "imageio", "carbon_files", "carbon_events", "screens", "appkit_print", "audio", "coreanimation", "metal", "metal_draw", "metalkit", "javascriptcore", "displays", "appkit_switch", "view_effects", "gestures", "colorspaces", "runloop_observers", "swiftui_host", "trash", "file_icons", "appkit_small", "appkit_alert", "touchbar", "processes", "terminfo", "system_functions", "pixelbuffers", "coreimage", "webkit", "appkit_document", "commoncrypto", "keychain", "localauth", "loginitems", "foundation_rest", "system_rest", "screencapture", "opendirectory", "certificates", "cookies", "storekit", "usernotifications", "xpc", "iosurface", "system_later", "nw", "signing_in", "video", "cryptokit", "swift", "swift_os", "coredata", "appkit_designated", "properties"):
    importlib.import_module("." + _module, __package__)


def supported_symbols() -> List[str]:
    return sorted(_FUNCS)


__all__ = ["LibSystem", "supported_symbols"]

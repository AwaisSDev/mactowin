"""Run arm64 macOS executables on any OS: Unicorn executes the ARM code, and calls into
Apple's system library are answered by Python implementations (see libsystem.py).
"""

from __future__ import annotations

import functools
import os
import struct
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from ..util import MacLayerError
from .fastcpu import FastStores, Memory, RegisterSet, Turns
from .loader import Import, MachOImage, architecture, load_macho
from .swift import FOUNDATION_FRAMEWORK, runtime_library as swift_runtime_library

try:
    from unicorn import (UC_ARCH_ARM64, UC_HOOK_BLOCK, UC_HOOK_INTR, UC_HOOK_MEM_INVALID, UC_MODE_ARM,
                         Uc, UcError)
    from unicorn.arm64_const import (UC_ARM64_REG_CPACR_EL1, UC_ARM64_REG_LR, UC_ARM64_REG_PC,
                                     UC_ARM64_REG_SP, UC_ARM64_REG_TPIDRRO_EL0)
    import unicorn.arm64_const as A
except ImportError:  # pragma: no cover - reported at run time
    Uc = None

PAGE = 0x4000
_XREGS = [getattr(A, f"UC_ARM64_REG_X{i}") for i in range(31)] if Uc is not None else []
_DREGS = [getattr(A, f"UC_ARM64_REG_D{i}") for i in range(32)] if Uc is not None else []
_QUAD, _DOUBLE = struct.Struct("<Q"), struct.Struct("<d")
STUB_LOW = 0xFFFF_FFFF              # (nothing is mapped below: where programs that follow nil end up)
UNMAPPED = (6, 7, 8, 12, 13, 14)     # Unicorn's errors for memory that is not there, or not to be used so
STUB_BASE = 0xF0_0000_0000
STUB_SIZE = 0x10_0000
RETURN_TRAP = STUB_BASE + STUB_SIZE - 0x2000              # where calls from here into the program return to
NOWHERE = RETURN_TRAP + 0x100                             # nothing comes here
DATA_BASE = 0xF1_0000_0000
DATA_SIZE = 0x100_0000
HEAP_BASE = 0x2_0000_0000
HEAP_SIZE = 0x400_0000           # 64 MB; more follows as it is needed (LibSystem.more_heap), up to HEAP_END
HEAP_END = 0x3_0000_0000
STACK_TOP = 0x7_0000_0000
STACK_SIZE = 0x80_0000           # 8 MB
TLS_BASE = 0xF2_0000_0000
TLS_SIZE = 0x10_0000             # 4 KB per thread, 256 threads
DYLIB_BASE = 0x3_0000_0000
# Apple system libraries maclayer ships its own build of (in Machine.LIBRARIES)
BUNDLED = {"/usr/lib/libc++.1.dylib": "libc++.1.dylib", "/usr/lib/libc++abi.dylib": "libc++.1.dylib",
           "/usr/lib/libsqlite3.dylib": "libsqlite3.dylib", "/usr/lib/libsqlite3.0.dylib": "libsqlite3.dylib",
           "/usr/lib/libz.1.dylib": "libz.1.dylib", "/usr/lib/libz.dylib": "libz.1.dylib",
           "/usr/lib/libbz2.1.0.dylib": "libbz2.1.0.dylib",
           "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/JavaScriptCore": "JavaScriptCore.dylib"}
MMAP_BASE = 0x10_0000_0000       # mmap() and large malloc() blocks
MMAP_END = 0x80_0000_0000


class GuestExit(Exception):
    def __init__(self, code: int):
        super().__init__(code)
        self.code = code


class Thrown(BaseException):
    """An exception of the program's, on its way through Python (see exceptions.py). Not an Exception:
    "except Exception" is for maclayer's own trouble. obj is the Objective-C object, or 0; unwind the
    _Unwind_Exception, if there is one yet."""

    def __init__(self, obj: int, unwind: int = 0):
        super().__init__(obj)
        self.obj, self.unwind = obj, unwind


def _align(v: int, a: int) -> int:
    return (v + a - 1) & ~(a - 1)


MAX_CALL_DEPTH = 58                      # Unicorn nests at most 64 runs, and crashes beyond


def _called_slots(img) -> set:
    """The import slots an image calls through (its __stubs jump there): the symbols that are functions.
    What is imported any other way is most likely data, or a function whose address is taken."""
    slots = set()
    for seg in img.segments:
        for name, addr, size, offset in seg.sections:
            if name == "__la_symbol_ptr":                        # bound when first called
                slots.update(range(addr, addr + size, 8))
            if name not in ("__stubs", "__auth_stubs"):
                continue
            words = struct.unpack(f"<{size // 4}I", img.data[offset:offset + size // 4 * 4])
            for i, (a, b) in enumerate(zip(words, words[1:] + (0,))):
                if a & 0xFF000000 == 0x58000000:                 # ldr x16, slot (nearby)
                    words_away = a >> 5 & 0x7FFFF
                    slots.add(addr + 4 * i + 4 * (words_away - (1 << 19) if words_away >> 18 else words_away))
                if a & 0x9F000000 != 0x90000000:                 # adrp x16, page
                    continue
                pages = (a >> 5 & 0x7FFFF) << 2 | a >> 29 & 3
                page = (addr + 4 * i & ~0xFFF) + ((pages - (1 << 21) if pages >> 20 else pages) << 12)
                if b & 0xFFC00000 == 0xF9400000:                 # ldr x16, [x16, #offset]
                    slots.add(page + (b >> 10 & 0xFFF) * 8)
                elif b & 0xFFC00000 == 0x91000000:               # add x17, x16, #offset
                    slots.add(page + (b >> 10 & 0xFFF))
    return slots


class Machine:
    """One emulated macOS process. (This class runs arm64 programs; x86_64.MachineX86 overrides what an Intel
    processor does differently.)"""

    ARCH = "arm64"
    TIMEBASE = 125, 3                                    # nanoseconds to a tick of the host's clock, as a fraction: 24 MHz on Apple silicon,
                                                         # which programs for it take for granted
    PAGE = PAGE                                          # memory pages: 16 KB on Apple silicon
    RETURN = struct.pack("<I", 0xD65F03C0)               # RET, which a stub consists of
    LIBRARIES = Path(__file__).resolve().parent          # where maclayer's own builds of system libraries are
    ALL_WORDS, ALL_FLOATS = _XREGS, [getattr(A, f"UC_ARM64_REG_Q{i}") for i in range(32)] if Uc is not None else []
    STACK_POINTER = UC_ARM64_REG_SP if Uc is not None else 0
    STUBS, HEAP = (STUB_BASE, STUB_BASE + STUB_SIZE), (HEAP_BASE, HEAP_END)

    def __new__(cls, exe=None, *_args, **_kw):
        if cls is Machine and exe is not None and architecture(str(exe)) == "x86_64":
            from .x86_64 import MachineX86

            return object.__new__(MachineX86)
        return object.__new__(cls)

    def __init__(self, exe: Path, argv: List[str], env: Optional[Dict[str, str]] = None,
                 search_paths: Optional[List[Path]] = None, path_map: Optional[Dict[str, str]] = None,
                 trace: bool = False, homebrew=None):
        if Uc is None:
            raise MacLayerError("maclayer run needs the Unicorn CPU emulator: pip install unicorn")
        self._make_cpu()
        self.trace = trace
        self.exe_path = Path(exe)
        self.argv = argv
        self.env = dict(env if env is not None else os.environ)
        self.search_paths = [Path(p) for p in (search_paths or [])]
        self.missing_seen: set = set()   # what the program asked for in vain
        self.path_map = dict(path_map or {})
        from .process import shared_paths

        for guest, host in shared_paths().items():
            self._show_as(guest, host)
        self._install_in_applications()
        self.homebrew = homebrew          # homebrew.Homebrew: finds (and fetches) libraries
        self.images: List[MachOImage] = []
        self.slides: Dict[int, int] = {}
        self.exported: Dict[str, int] = {}
        self.binding_call = False                  # the import being bound is one the program calls
        self.stubs: List[Callable] = []
        self.stub_names: List[str] = []
        self.stub_index: Dict[str, int] = {}
        self.data_next = DATA_BASE
        self.exit_code: Optional[int] = None
        self.call_depth = 0
        self.nested_calls = 0
        self.boundary_fp = 0                      # x29 where Python's innermost call() began
        self.unwound: Optional[Thrown] = None     # the unwinder reached that call()
        self.resume_pc: Optional[int] = None
        self.current_stub = 0
        self.interrupted = False                          # a signal waits for its handler (see signals)
        self.slice_armed = False   # some active emu_start can stop at the end of a time slice
        self.mmap_next = MMAP_BASE
        self.mmap_free: List[tuple] = []
        self.tlv_templates: Dict[int, tuple] = {}
        self.next_base = DYLIB_BASE
        self.loaded: set = set()

        self.opened = False                              # like an app from the Finder, not from a terminal
        self.several: Dict[str, List[MachOImage]] = {}   # names more than one image has
        self.undivided: List[tuple] = []                 # ranges of code in which threads are not switched
        self.memory = Memory(self.uc, self.PAGE.bit_length() - 1)
        self.read, self.write, self.u64, self.u32, self.put_u64 = self.memory.readers()
        self.memory.map(STUB_BASE, STUB_SIZE)
        self.memory.map(DATA_BASE, DATA_SIZE)
        self.memory.map(HEAP_BASE, HEAP_SIZE, plain=True)
        self.memory.map(STACK_TOP - STACK_SIZE, STACK_SIZE, plain=True)
        self.memory.map(TLS_BASE, TLS_SIZE, plain=True)
        self.set_tls(TLS_BASE)
        # (Not UC_HOOK_CODE: while there is one, a stop in a block hook (Turns) leaves the program counter where it was long ago.)
        self.uc.hook_add(UC_HOOK_BLOCK, self._on_stub, begin=STUB_BASE, end=RETURN_TRAP - 1)
        self.turns = Turns(self.uc, STUB_BASE)
        # (Not as emu_start's `until`: Unicorn translates that place again each time.)
        self.write(RETURN_TRAP, self.RETURN)
        self.turns.stop_at(RETURN_TRAP)
        self.stores = FastStores(self.uc, self.turns)
        # (a hook for the faults of all memory would send all stores the slow way; those elsewhere: _explain)
        self.uc.hook_add(UC_HOOK_MEM_INVALID, self._on_bad_mem, **({"begin": 0, "end": STUB_LOW} if self.stores.works else {}))
        self.fault_told = False
        self.uc.hook_add(UC_HOOK_INTR, self._on_trap)
        self.trap_error: Optional[str] = None

        from .libsystem import LibSystem
        from .threads import Scheduler

        self.sched = Scheduler(self)
        self.libc = LibSystem(self)
        from .objc import Runtime as ObjCRuntime

        self.objc = ObjCRuntime(self)
        self.redirect_pc: Optional[int] = None
        self.second_result = 0                   # x1 after the last call() (results of two registers)
        self.return_trap = RETURN_TRAP

    # ------------------------------------------------------------------ the processor
    def _make_cpu(self) -> None:
        self.uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        # Apple Silicon code uses ARMv8.1+ instructions (LSE atomics such as CAS/LDADD, CRC32,
        # crypto); the "max" model enables them all.
        self.uc.ctl_set_cpu_model(A.UC_CPU_ARM64_MAX)
        self._fast_registers(_XREGS[9])
        self.uc.reg_write(UC_ARM64_REG_CPACR_EL1, 0x300000)  # enable FP/SIMD at EL0
        # what call() puts back: the frame pointer first, then the stack's, where to return to, where it was, x1 to x28
        self.kept_over_calls = RegisterSet(self.uc, [_XREGS[29], UC_ARM64_REG_SP, UC_ARM64_REG_LR, UC_ARM64_REG_PC, *_XREGS[1:29]])

    def set_tls(self, addr: int) -> None:
        self.uc.reg_write(UC_ARM64_REG_TPIDRRO_EL0, addr)

    @staticmethod
    def called_slots(img) -> set:
        return _called_slots(img)

    # What an Intel processor passes elsewhere (see x86_64.py): here a program and maclayer's functions agree.
    def host_method(self, fn: Callable, sel: str, obj: Optional[int] = None) -> None:
        """Runs a method written in Python, inside objc_msgSend. obj: the receiver, if x0 is not."""
        fn(self.objc, self.x(0) if obj is None else obj, sel)

    def call_method(self, addr: int, args, fargs=(), types: str = "") -> int:
        """Calls a method of the program: integers in x0.., floating-point numbers in d0.."""
        return self.call_with_floats(addr, args, fargs)

    def set_arguments(self, *values: int) -> None:
        """Integer arguments for code that is jumped to."""
        for i, v in enumerate(values):
            self.set_x(i, v)

    def result_d(self, i: int) -> float:
        """The floating-point result of what call() called."""
        return self.d(i)

    def variadic(self, va: int, kinds: str) -> int:
        """The arguments after the "..." (va: sp, or a va_list) as 8 bytes each; kinds has "d" for each double."""
        return va

    def va_list(self) -> int:
        """The arguments after the "..." of the function that runs, as a va_list."""
        return self.sp

    # ------------------------------------------------------------------ memory
    read: Callable[[int, int], bytes] = None              # type: ignore[assignment]  # (these are functions made by
    write: Callable[[int, bytes], None] = None            # type: ignore[assignment]  #  fastcpu.Memory, one set a machine)
    u64: Callable[[int], int] = None                      # type: ignore[assignment]
    u32: Callable[[int], int] = None                      # type: ignore[assignment]
    put_u64: Callable[[int, int], None] = None            # type: ignore[assignment]

    def u8(self, addr: int) -> int:
        return self.read(addr, 1)[0]

    def f64(self, addr: int) -> float:
        return struct.unpack("<d", self.read(addr, 8))[0]

    def u16(self, addr: int) -> int:
        return int.from_bytes(self.read(addr, 2), "little")

    def cstr(self, addr: int, limit: int = 1 << 20) -> bytes:
        if not addr:
            return b"(null)"
        out = bytearray()
        while len(out) < limit:
            chunk = self.read(addr + len(out), 256 - ((addr + len(out)) % 256))
            i = chunk.find(b"\0")
            if i >= 0:
                out += chunk[:i]
                return bytes(out)
            out += chunk
        return bytes(out)

    def map_anon(self, size: int, addr: int = 0) -> int:
        """Map fresh zeroed memory (mmap); returns its address."""
        size = _align(max(size, 1), self.PAGE)
        if addr:
            self.unmap(addr, size)
            self._map_range(addr & ~(self.PAGE - 1), _align(addr + size, self.PAGE))
            self.write(addr, bytes(size))
            return addr
        for i, (base, length) in enumerate(self.mmap_free):
            if length >= size:
                self.mmap_free[i] = (base + size, length - size)
                if length == size:
                    self.mmap_free.pop(i)
                self.memory.map(base, size)
                return base
        base = self.mmap_next
        if base + size > MMAP_END:
            raise MacLayerError("out of emulated address space")
        self.mmap_next = base + size + self.PAGE  # leave a guard gap
        self.memory.map(base, size)
        return base

    def unmap(self, addr: int, size: int) -> None:
        start, end = addr & ~(self.PAGE - 1), _align(addr + size, self.PAGE)
        for b, e, _p in list(self.uc.mem_regions()):
            lo, hi = max(b, start), min(e + 1, end)
            if lo < hi:
                self.memory.unmap(lo, hi)
                if MMAP_BASE <= lo < MMAP_END:
                    self.mmap_free.append((lo, hi - lo))

    def alloc_data(self, size: int, align: int = 16) -> int:
        self.data_next = _align(self.data_next, align)
        addr = self.data_next
        self.data_next += max(size, 8)
        if self.data_next > DATA_BASE + DATA_SIZE:
            raise MacLayerError("out of runtime data memory")
        return addr

    # ------------------------------------------------------------------ registers
    def x(self, i: int) -> int:
        return self._reg_read(_XREGS[i])

    def set_x(self, i: int, v: int) -> None:
        self._reg_write(_XREGS[i], v & 0xFFFFFFFFFFFFFFFF)

    def _fast_registers(self, spare: int) -> None:
        """64-bit register access straight through Unicorn's C API (2-3x cheaper per call)."""
        self._reg_read, self._reg_write = self.uc.reg_read, self.uc.reg_write
        try:
            import ctypes

            from unicorn.unicorn_py3.unicorn import uclib

            handle, buf = self.uc._uch, ctypes.c_uint64()
            ref, rd, wr = ctypes.byref(buf), uclib.uc_reg_read, uclib.uc_reg_write

            def read(reg: int) -> int:
                rd(handle, reg, ref)
                return buf.value

            def write(reg: int, v: int) -> None:
                buf.value = v
                wr(handle, reg, ref)

            write(spare, 0x1122334455667788)      # check the fast path against the API
            if self.uc.reg_read(spare) == 0x1122334455667788 and read(spare) == 0x1122334455667788:
                self._reg_read, self._reg_write = read, write
        except (ImportError, AttributeError, OSError):
            pass

    def d(self, i: int) -> float:
        return _DOUBLE.unpack(_QUAD.pack(self._reg_read(_DREGS[i])))[0]

    def set_d(self, i: int, v: float) -> None:
        self._reg_write(_DREGS[i], _QUAD.unpack(_DOUBLE.pack(v))[0])

    def set_s(self, i: int, v: float) -> None:
        self.uc.reg_write(getattr(A, f"UC_ARM64_REG_S{i}"), struct.unpack("<I", struct.pack("<f", v))[0])

    def s(self, i: int) -> float:
        """A C float."""
        return struct.unpack("<f", struct.pack("<I", self.uc.reg_read(getattr(A, f"UC_ARM64_REG_S{i}")) & 0xFFFFFFFF))[0]

    @property
    def sp(self) -> int:
        """Where the arguments that are not in registers are."""
        return self._reg_read(UC_ARM64_REG_SP)

    @sp.setter
    def sp(self, v: int) -> None:
        self._reg_write(UC_ARM64_REG_SP, v)

    stack = sp                                            # the stack pointer itself

    @property
    def pc(self) -> int:
        return self._reg_read(UC_ARM64_REG_PC)

    @pc.setter
    def pc(self, v: int) -> None:
        self._reg_write(UC_ARM64_REG_PC, v)

    @property
    def fp(self) -> int:
        """The frame the program is in (its frame pointer)."""
        return self._reg_read(A.UC_ARM64_REG_X29)

    # Where the current host function returns to. take_return() takes that address away (an Intel processor
    # keeps it on the stack), return_to() puts another one there; between the two there is none.
    def take_return(self) -> int:
        return self._reg_read(UC_ARM64_REG_LR)

    _pop_return = take_return                             # (once the function's results are in place)

    def return_to(self, addr: int) -> None:
        self._reg_write(UC_ARM64_REG_LR, addr)

    def return_address(self) -> int:
        return self._reg_read(UC_ARM64_REG_LR)

    @property
    def returned(self) -> int:
        """For a function that is returned to: the result."""
        return self.x(0)

    # What a function keeps for its caller (fork): registers, and the stack pointer.
    _KEPT = ([getattr(A, f"UC_ARM64_REG_X{i}") for i in range(19, 31)] + [A.UC_ARM64_REG_SP]
             + [getattr(A, f"UC_ARM64_REG_D{i}") for i in range(8, 16)]) if Uc is not None else []

    def kept_registers(self) -> list:
        return [(r, self.uc.reg_read(r)) for r in self._KEPT]

    def restore_registers(self, kept: list) -> None:
        for r, v in kept:
            self.uc.reg_write(r, v)

    def begin_thread(self, arg: int, stack_top: int, returns_to: int, tls: int) -> None:
        """The registers a new thread starts with."""
        for i in range(31):
            self.set_x(i, 0)
        self.set_x(0, arg)
        self.uc.reg_write(UC_ARM64_REG_SP, stack_top - 0x100)
        self.uc.reg_write(UC_ARM64_REG_LR, returns_to)
        self.uc.reg_write(UC_ARM64_REG_TPIDRRO_EL0, tls)

    # setjmp and longjmp: x19 to x29, lr, sp, d8 to d15, as Apple's jmp_buf has room for
    def save_jump(self, buf: int) -> None:
        regs = [self.x(i) for i in range(19, 30)] + [self.uc.reg_read(UC_ARM64_REG_LR), self.sp]
        fp = [self.uc.reg_read(getattr(A, f"UC_ARM64_REG_D{i}")) & 0xFFFFFFFFFFFFFFFF for i in range(8, 16)]
        self.write(buf, struct.pack("<13Q8Q", *regs, *fp))

    def jump(self, buf: int) -> None:
        vals = struct.unpack("<13Q8Q", self.read(buf, 168))
        for i, v in enumerate(vals[:11]):
            self.set_x(19 + i, v)
        self.uc.reg_write(UC_ARM64_REG_LR, vals[11])
        self.uc.reg_write(UC_ARM64_REG_SP, vals[12])
        for i, v in enumerate(vals[13:]):
            self.uc.reg_write(getattr(A, f"UC_ARM64_REG_D{8 + i}"), v)

    # a signal handler's mcontext64: the fault (none), x0 to x28, fp, lr, sp, pc, flags, then v0 to v31
    CONTEXT_SIZE = 816

    def context_state(self, pc: int) -> bytes:
        uc = self.uc
        x = [uc.reg_read(r) for r in _XREGS]
        v = [uc.reg_read(getattr(A, f"UC_ARM64_REG_Q{i}")) for i in range(32)]
        return bytes(16) + struct.pack("<33QI4x", *x, self.sp, pc, uc.reg_read(A.UC_ARM64_REG_NZCV)) \
            + b"".join(n.to_bytes(16, "little") for n in v) + bytes(16)

    def set_context_state(self, state: bytes) -> int:
        """Returns where to go on."""
        uc = self.uc
        *x, sp, pc, flags = struct.unpack("<33QI", state[16:284])
        for r, n in zip(_XREGS, x):
            uc.reg_write(r, n)
        uc.reg_write(UC_ARM64_REG_SP, sp)
        uc.reg_write(A.UC_ARM64_REG_NZCV, flags & 0xF0000000)
        for i in range(32):
            uc.reg_write(getattr(A, f"UC_ARM64_REG_Q{i}"), int.from_bytes(state[288 + 16 * i:304 + 16 * i], "little"))
        return pc

    def block_method(self, block: int) -> int:
        """Code for a method that calls a block: mov x1, x0 (self); ldr x0, block; ldr x16, [x0, #16]; br x16."""
        at = self.alloc_data(24, 16)
        self.write(at, struct.pack("<IIIIQ", 0xAA0003E1, 0x58000060, 0xF9400810, 0xD61F0200, block))
        return at

    # ------------------------------------------------------------------ stubs (host functions)
    def _make_stub(self, name: str, fn: Callable) -> int:
        idx = len(self.stubs)
        self.stubs.append(fn)
        self.stub_names.append(name)
        self.stub_index[name] = idx
        addr = STUB_BASE + idx * 4
        self.write(addr, self.RETURN)
        return addr

    def stub_for(self, symbol: str) -> Optional[int]:
        if symbol in self.stub_index:
            return STUB_BASE + self.stub_index[symbol] * 4
        if symbol in self.objc.arc:
            return self.objc.arc[symbol]
        fn = self.libc.lookup(symbol)
        if fn is None:
            return None
        return self._make_stub(symbol, fn)

    def restart_after_stub(self) -> None:
        """Leave and re-enter the CPU loop once the current host function is done (where it returns to, or
        the code it redirected to, stays the same)."""
        self.nested_calls += 1

    def _on_stub(self, uc, address, size, user):
        idx = (address - STUB_BASE) // 4
        if idx >= len(self.stubs):
            return
        fn = self.stubs[idx]
        if self.trace:
            print(f"[macrun] -> {self.stub_names[idx]}", file=sys.stderr)
        before = self.nested_calls
        self.current_stub = address
        try:
            self._call_host(fn, self.stub_names[idx])
        except GuestExit as e:
            self.exit_code = e.code
            uc.emu_stop()
            return
        except UcError as e:                 # (not to be taken for a fault of the program's own code: _run_until_return)
            raise MacLayerError(f"CPU error {e} in {self.describe(address)}, called from {self.describe(self.return_address())}") from e
        except Thrown as t:                  # throw it in the program, at the call of this host function
            from . import exceptions

            self.redirect_pc = None
            if self.objc.data_cells.get("unwind_tables"):
                self.resume_pc = exceptions.throw_in_program(self, t)
            elif self.call_depth:
                raise                        # no part of the program could catch it
            else:
                try:
                    exceptions.uncaught(self, t.obj)
                except GuestExit as e:
                    self.exit_code = e.code
            uc.emu_stop()
            return
        garbage = self.objc.garbage
        if garbage.due and not self.call_depth:
            garbage.here()                                # nothing written in Python is under way in this thread
        if self.interrupted and self.resume_pc is None and self.redirect_pc is None and not self.call_depth:
            try:
                self.signals.deliver_all()                # a signal came: its handler runs here
            except GuestExit as e:
                self.exit_code = e.code
                uc.emu_stop()
                return
        if self.resume_pc is not None:
            return  # the host function switched threads or asked to stop
        if self.redirect_pc is not None:
            # a tail call (objc_msgSend): continue in the target with the caller's registers
            target, self.redirect_pc = self.redirect_pc, None
            if self.nested_calls != before:
                self.resume_pc = target
                uc.emu_stop()
            else:
                self.pc = target
            return
        if self.nested_calls != before:
            # The host function ran guest code (e.g. a qsort comparator); Unicorn's outer run
            # does not survive that, so stop and resume at the caller's return address.
            self.resume_pc = self._pop_return()
            uc.emu_stop()
        elif self.sched.slice_deadline is not None and self.call_depth == 0 and \
                self.sched.slice_check(self.return_address()):
            self._pop_return()
            uc.emu_stop()                    # a thread run from a callback had its turn (threads.run_others)
        elif self.slice_armed:
            # Return right here instead of through the stub's RET: if the time slice ends now,
            # the thread is then parked *after* the call, never with the call half done.
            self.pc = self._pop_return()

    def _call_host(self, fn: Callable, name: str) -> None:
        fn()

    def _explain(self) -> None:
        """What the program stopped on, if that was not in the memory watched for it: once more, with all of it watched."""
        hook = self.uc.hook_add(UC_HOOK_MEM_INVALID, self._on_bad_mem)
        try:
            self.uc.emu_start(self.pc, 0, count=1)
        except UcError:
            pass
        self.uc.hook_del(hook)

    def _on_bad_mem(self, uc, access, address, size, value, user):
        if self.fault_told:
            return False
        self.fault_told = True
        pc = self.pc
        print(f"[macrun] invalid memory access at {address:#x} (pc={pc:#x}, {self.describe(pc)})", file=sys.stderr)
        runtime = getattr(self, "objc", None)
        if runtime is not None and runtime.sending is not None and "?" in self.describe(pc):       # (in the code that finds methods)
            def text(at, n):
                try:
                    return bytes(self.uc.mem_read(at, n))
                except UcError:
                    return b""
            message = text(self.x(1), 80).split(b"\0")[0].decode("ascii", "replace")
            print(f"[macrun]   (sending {message!r} to {self.x(0):#x}: {text(self.x(0), 32)!r})", file=sys.stderr)
        for i, where in enumerate(self.backtrace(), 1):
            print(f"[macrun]   #{i} {where}", file=sys.stderr)
        return False

    def _on_trap(self, uc, intno, user):
        """A CPU exception the program raised itself: brk (assertions, __builtin_trap, Swift's fatal
        errors), udf, or an svc outside the stubs. Report where, with the callers, and stop."""
        self._trapped(*self._trap_kind(uc, intno))

    def _trap_kind(self, uc, intno) -> tuple:
        pc = self.pc
        what = f"CPU exception {intno}"
        for at in (pc - 4, pc):
            try:
                insn = struct.unpack("<I", bytes(uc.mem_read(at, 4)))[0]
            except UcError:
                continue
            if insn & 0xFFE0001F == 0xD4200000:
                imm = (insn >> 5) & 0xFFFF
                kind = {1: "a trap (__builtin_trap, a Swift runtime failure or an assertion)",
                        0xC471: "an Objective-C runtime check", 0xF000: "a sanitizer check"}.get(imm, "a breakpoint")
                what = f"brk #{imm:#x}: {kind}"
                pc = at
                break
            if insn & 0xFFFF0000 == 0:
                what = f"udf #{insn & 0xFFFF}: an undefined instruction (a trap the compiler placed)"
                pc = at
                break
        return what, pc

    def _trapped(self, what: str, pc: int) -> None:
        print(f"[macrun] {what} at {pc:#x} ({self.describe(pc)})", file=sys.stderr)
        for i, where in enumerate(self.backtrace(), 1):
            print(f"[macrun]   #{i} {where}", file=sys.stderr)
        if self.trap_error is None:
            self.trap_error = f"the program stopped on {what} at {self.describe(pc)}"
        self.uc.emu_stop()

    def backtrace(self, limit: int = int(os.environ.get("MACLAYER_FRAMES", "16"))) -> List[str]:
        """The guest's callers, from LR and the frame-pointer (x29) chain."""
        out = [self.describe(self.return_address())]
        fp = self.fp
        for _ in range(limit):
            if not fp or fp & 7:
                break
            try:
                nxt, ret = struct.unpack("<QQ", bytes(self.uc.mem_read(fp, 16)))
            except UcError:
                break
            if not ret:
                break
            out.append(self.describe(ret))
            if nxt <= fp:
                break
            fp = nxt
        return out

    def describe(self, pc: int) -> str:
        for img in self.images:
            slide = self.slides[id(img)]
            if img.base + slide <= pc < img.vm_end + slide:
                best = None
                for name, a in img.symbols.items():
                    a += slide
                    if a <= pc and (best is None or a > best[1]):
                        best = (name, a)
                method = self.objc.method_at(pc) if hasattr(self, "objc") else None
                if method is not None and method[1] >= max(img.base + slide, best[1] if best else 0):
                    best = method                          # (a program without symbols still names its methods)
                where = f"{best[0]}+{pc - best[1]:#x}" if best else f"+{pc - img.base - slide:#x}"
                return f"{Path(img.path).name}`{where}"
        if STUB_BASE <= pc < STUB_BASE + STUB_SIZE:
            return "stub <return>" if pc >= RETURN_TRAP else f"stub {self.stub_names[(pc - STUB_BASE) // 4]}"
        return "?"

    # ------------------------------------------------------------------ loading
    def load_image(self, path: Path, slide: int = 0) -> MachOImage:
        img = load_macho(str(path), arch=self.ARCH)
        for seg in img.segments:
            if seg.name == "__PAGEZERO" or not seg.vmsize:
                continue
            start = (seg.vmaddr + slide) & ~(self.PAGE - 1)
            end = _align(seg.vmaddr + slide + seg.vmsize, self.PAGE)
            self._map_range(start, end)
            if seg.filesize:
                self.write(seg.vmaddr + slide, img.data[seg.fileoff: seg.fileoff + seg.filesize])
            if seg.name.startswith("__TEXT"):
                self.stores.never_to(start, end)
        self.images.append(img)
        self.slides[id(img)] = slide
        mine = self._is_mine(path)
        for name, addr in img.symbols.items():
            if name not in self.exported:
                self.exported[name] = addr + slide
                continue
            several = self.several.get(name)
            if several is None:
                several = self.several[name] = [i for i in self.images if name in i.symbols]
            else:
                several.append(img)
            if mine:                                       # (what Python looks for by name is maclayer's, whatever else has the name)
                self.exported[name] = addr + slide
        return img

    def _is_mine(self, path: Path) -> bool:
        path = str(path)
        return path.startswith(str(self.LIBRARIES)) or "swift-runtime" in path

    def one_of_several(self, symbol: str, img: MachOImage, ordinal: int) -> Optional[int]:
        """Several images have something of this name: which one does this image mean? (It says in which library it is.)"""
        having = self.several[symbol]
        if ordinal == 0:
            meant = img if symbol in img.symbols else None
        elif 0 < ordinal <= len(img.dylibs):
            name = img.dylibs[ordinal - 1]
            meant = next((i for i in having if i.install_name == name), None)
            if meant is None and name.startswith(("/usr/lib/", "/System/")):
                return self.exported[symbol]
            meant = meant or next((i for i in having if os.path.basename(i.path) == os.path.basename(name)), None)
        else:                                              # any: the first that was loaded
            meant = having[0]
        return meant.symbols[symbol] + self.slides[id(meant)] if meant is not None else None

    def _map_range(self, start: int, end: int) -> None:
        mapped = [(b, e) for (b, e, _p) in self.uc.mem_regions()]
        addr = start
        while addr < end:
            if not any(b <= addr <= e for b, e in mapped):
                nxt = end
                for b, _e in mapped:
                    if addr < b < nxt:
                        nxt = b
                self.memory.map(addr, nxt - addr)
                mapped.append((addr, nxt - 1))
                addr = nxt
            else:
                addr = next(e for b, e in mapped if b <= addr <= e) + 1

    def _find_dylib(self, install_name: str, loader_dir: Optional[Path] = None) -> Optional[Path]:
        relative = install_name.startswith(("@rpath/", "@loader_path/", "@executable_path/"))
        if not relative:
            mapped = self.map_path(install_name)
            if mapped != install_name and Path(mapped).is_file():
                return Path(mapped)
            if self.homebrew is not None:
                found = self.homebrew.library(install_name)
                if found is not None:
                    return found
        name = install_name.split("/", 1)[1] if relative else install_name
        bases = ([loader_dir, loader_dir.parent / "lib"] if loader_dir else []) + [self.exe_path.parent]
        if install_name.startswith("@rpath/"):
            bases = self.rpath_dirs + bases          # the run paths of the images loaded so far
        if relative and self.homebrew is not None:   # @rpath: the lib/ folders of the kegs in use
            bases += [k / "lib" for k in self.homebrew.kegs.values()]
        for base in bases + self.search_paths:
            for cand in (base / name.lstrip("/"), base / Path(name).name):
                if cand.is_file() and cand.resolve() != self.exe_path.resolve():
                    return cand
        return None

    def _note_rpaths(self, img: MachOImage, path: Path) -> None:
        """An image's LC_RPATH entries, as directories (dyld searches them for @rpath/ names)."""
        for r in img.rpaths:
            if r.startswith("@executable_path"):
                d = Path(str(self.exe_path.parent) + r[len("@executable_path"):])
            elif r.startswith("@loader_path"):
                d = Path(str(Path(path).parent) + r[len("@loader_path"):])
            else:
                d = Path(self.map_path(r))
            try:
                d = d.resolve()
            except OSError:
                continue
            if d.is_dir() and d not in self.rpath_dirs:
                self.rpath_dirs.append(d)

    def load(self) -> MachOImage:
        exe = self.load_image(self.exe_path)
        self.rpath_dirs: List[Path] = []
        self._note_rpaths(exe, self.exe_path)
        if exe.entry_offset is None and exe.start is None:
            raise MacLayerError("This binary has no LC_MAIN entry point (not a modern macOS executable)")
        self.next_base = DYLIB_BASE
        self.loaded = {str(Path(self.exe_path).resolve())}   # install names and resolved files
        # maclayer's C library (musl compiled for arm64 macOS) answers most of libSystem; the
        # Python layer answers what needs the operating system.
        libc, unwind = self.LIBRARIES / "libc.dylib", self.LIBRARIES / "libunwind.dylib"
        if libc.is_file() and not os.environ.get("MACLAYER_NO_LIBC"):
            img = self._load_at_next_base(self.LIBRARIES / "memory.dylib")       # the allocator, uncontended locks
            self.undivided.append((img.base + self.slides[id(img)], img.vm_end + self.slides[id(img)]))
            self.put_u64(img.symbols["_maclayer_heap"] + self.slides[id(img)], self.libc.heap)
            self.objc.garbage.watch_heap(img.symbols, self.slides[id(img)])
            self._load_at_next_base(libc)
            if unwind.is_file():           # real exception unwinding (C++ exceptions, Rust panics)
                self._load_at_next_base(unwind)
        # Non-system dylibs (e.g. Homebrew dependencies) run as emulated code too.
        deps = list(exe.dylibs)
        if any(d.startswith("/System/Library/Frameworks/") for d in deps) and self.objc.sending is not None:
            img = self._load_at_next_base(self.LIBRARIES / "collections.dylib")  # (see containers.py)
            if os.environ.get("MACLAYER_NO_GEOMETRY"):                           # (to compare the two: see geometry.c)
                for name in [n for n in img.symbols if n.startswith(("_CG", "_NS"))]:
                    self.exported.pop(name, None)
                    del img.symbols[name]
            self.undivided.append((img.base + self.slides[id(img)], img.vm_end + self.slides[id(img)]))
        if any(d.startswith("/usr/lib/swift/") for d in deps) and FOUNDATION_FRAMEWORK in deps:
            deps.append("/usr/lib/swift/libswiftFoundation.dylib")   # Foundation's Swift layer
        self._load_dependencies([(d, self.exe_path.parent) for d in deps])
        if self.homebrew is not None:
            for mac, host in self.homebrew.path_map().items():
                self.path_map.setdefault(mac, host)
        self._link(self.images)
        return exe

    def _load_at_next_base(self, path: Path) -> MachOImage:
        probe = load_macho(str(path), arch=self.ARCH)
        slide = self.next_base - probe.base
        img = self.load_image(path, slide)
        if hasattr(self, "rpath_dirs"):
            self._note_rpaths(img, Path(path))
        self.next_base = _align(img.vm_end + slide + 0x100000, 0x100000)
        return img

    def _load_dependencies(self, queue: List[tuple], strict: bool = True) -> List[MachOImage]:
        """Load (install name, directory of the image that needs it) pairs and what they need."""
        new = []
        while queue:
            name, loader_dir = queue.pop(0)
            if name in self.loaded:
                continue
            if name in BUNDLED and (self.LIBRARIES / BUNDLED[name]).is_file():
                path = self.LIBRARIES / BUNDLED[name]
            elif name.startswith(("/usr/lib/swift/", "/System/Library/Frameworks/")) and swift_runtime_library(name, self.ARCH) is not None:
                path = swift_runtime_library(name, self.ARCH)     # the Swift project's runtime (see swift.py)
            elif name.startswith(("/usr/lib/", "/System/")):
                # libSystem is answered by Python; other system libraries may have a Homebrew build.
                path = self.homebrew.library(name) if self.homebrew is not None else None
                if path is None:
                    continue
            elif name.startswith("@rpath/libswift"):
                # the system's, by another name (the copy in an app is for Macs from before there was one)
                path = swift_runtime_library("/usr/lib/swift/" + name[len("@rpath/"):], self.ARCH)
                if path is None:                          # one of those maclayer answers itself
                    continue
            else:
                path = self._find_dylib(name, loader_dir)
            if not path:
                if not strict:
                    continue
                raise MacLayerError(f"Needs library {name}, which was not found (use --lib-path)")
            self.loaded.add(name)
            if str(path.resolve()) in self.loaded:
                continue
            self.loaded.add(str(path.resolve()))
            img = self._load_at_next_base(path)
            new.append(img)
            queue += [(d, Path(path).parent) for d in img.dylibs]
        return new

    def _link(self, images: List[MachOImage]) -> List[MachOImage]:
        """Bind the images; returns them, with the C++ runtime if one of them is the first to need it."""
        from . import exceptions

        if exceptions.needs_unwinder(images) and not exceptions.has_unwinder(self) and (self.LIBRARIES / "libc++.1.dylib").is_file():
            more = self._load_dependencies([("/usr/lib/libc++.1.dylib", self.exe_path.parent)])
            images = list(images) + [i for i in more if i not in images]
        for img in images:
            self._fixup(img)
        for img in images:
            self._setup_tlv(self.images.index(img), img)
        self.objc.link_swift(self.exported)
        return images

    def image_handle(self, img: MachOImage) -> int:
        return img.base + self.slides[id(img)]   # the address of its Mach-O header, as dyld uses

    def dlopen(self, path: str) -> Optional[int]:
        """Load a library (and what it needs) while the program runs; returns its handle."""
        from . import exceptions

        own = BUNDLED.get(path)
        host = self.LIBRARIES / own if own else Path(self.map_path(path))
        if not host.is_file():
            found = self._find_dylib(path)
            if found is None:
                return None
            host = found
        resolved = str(host.resolve())
        for img in self.images:
            if str(Path(img.path).resolve()) == resolved:
                return self.image_handle(img)
        self.loaded.add(resolved)
        root = self._load_at_next_base(host)
        new = [root] + self._load_dependencies([(d, host.parent) for d in root.dylibs], strict=False)
        new = self._link(new)
        exceptions.install(self)
        self.objc.load_images(new)
        self.libc.run_initializers(list(reversed(new)))
        return self.image_handle(root)

    def _setup_tlv(self, key: int, img: MachOImage) -> None:
        """Point each thread-local variable descriptor at this image's template (key)."""
        slide = self.slides[id(img)]
        tmpl = [(addr + slide, size) for seg in img.segments for sect, addr, size, _o in seg.sections
                if sect in ("__thread_data", "__thread_bss")]
        if not tmpl:
            return
        start = min(a for a, _s in tmpl)
        end = max(a + s for a, s in tmpl)
        self.tlv_templates[key] = (start, end - start)
        for seg in img.segments:
            for sect, addr, size, _o in seg.sections:
                if sect == "__thread_vars":
                    for i in range(size // 24):
                        self.put_u64(addr + slide + 24 * i + 8, key)

    def _fixup(self, img: MachOImage) -> None:
        slide = self.slides[id(img)]
        for slot, target in img.rebases:
            if target:
                self.put_u64(slot + slide, target + slide)
            elif slide:
                self.put_u64(slot + slide, self.u64(slot + slide) + slide)
        missing = set()
        called = self.called_slots(img)
        for imp in img.imports:
            self.binding_call = imp.address in called
            addr = self.one_of_several(imp.symbol, img, imp.library) if imp.symbol in self.several else None
            if addr is None:
                addr = self._resolve(imp)
            # (a newer system's constant, which a program tells by the system's version)
            if addr is None and imp.address not in called and (not imp.weak or imp.symbol.startswith(("_NS", "_CA", "_kCA", "_kCG", "_AV", "_UN"))):
                addr = self.objc.unknown_constant(imp.symbol)
            if addr is None:
                if imp.weak:
                    addr = 0
                else:
                    missing.add(imp.symbol)
                    addr = self._missing_stub(imp.symbol)
            self.put_u64(imp.address + slide, addr + imp.addend)
        self.binding_call = False
        if missing and self.trace:
            print(f"[macrun] unresolved: {', '.join(sorted(missing))}", file=sys.stderr)

    def _resolve(self, imp: Import) -> Optional[int]:
        sym = imp.symbol
        if sym in self.exported:
            return self.exported[sym]
        if "$" in sym and sym.split("$", 1)[0] in self.exported:
            return self.exported[sym.split("$", 1)[0]]   # e.g. _initscr$NCURSES60 -> _initscr
        from .exceptions import ALIASES

        if ALIASES.get(sym) in self.exported:
            return self.exported[ALIASES[sym]]
        data = self.libc.data_symbol(sym)
        if data is not None:
            return data
        return self.stub_for(sym)

    @functools.cached_property
    def lenient(self) -> bool:
        """Whether the program goes on when it asks for something that is not here. One with windows does: most of it may work without.
        A command-line tool stops, for a wrong result is worse than none. MACLAYER_LENIENT says otherwise: 1 always, 0 never."""
        wish = os.environ.get("MACLAYER_LENIENT", "")
        if wish:
            return wish != "0"
        return any(f"/{kit}.framework/" in d for i in self.images for d in i.dylibs for kit in ("AppKit", "SwiftUI"))

    def goes_on(self, what: str) -> bool:
        """The program asked for something that is not here. True: it goes on, with nothing for an answer."""
        if not self.lenient:
            return False
        if what not in self.missing_seen:
            if not self.missing_seen:
                sys.stderr.write("[maclayer] This program uses something maclayer does not have yet. It goes on, but something in it may not work:\n")
            self.missing_seen.add(what)
            sys.stderr.write(f"[maclayer] missing: {what}\n")
        return True

    def _missing_stub(self, symbol: str) -> int:
        def missing():
            if symbol in self.exported:                    # of a library that was loaded since
                self.redirect_pc = self.exported[symbol]
                return
            if self.goes_on(f"{symbol.lstrip('_')}()"):
                self.set_x(0, 0)
                return
            raise MacLayerError(f"the program called {symbol.lstrip('_')}(), which maclayer's macOS layer "
                                f"does not implement yet")
        return self._make_stub(symbol, missing)

    # ------------------------------------------------------------------ calls
    def ticks(self, ns: Optional[int] = None) -> int:
        """Nanoseconds in ticks of the host's clock (mach_absolute_time); by default those since the start."""
        a, b = self.TIMEBASE
        return (time.monotonic_ns() if ns is None else ns) * b // a

    def nanoseconds(self, ticks: int) -> int:
        a, b = self.TIMEBASE
        return ticks * a // b

    def _run_until_return(self, addr: int) -> None:
        """Execute guest code from addr until it returns to the trap (or the program exits)."""
        pc = addr
        outer_armed, turns, outer_left = self.slice_armed, self.turns, self.turns.left
        turns.left = 0                                     # (a run inside a sliced one is left alone)
        try:
            while True:
                self.resume_pc = None
                sliced = self.sched.sliced()
                self.slice_armed = outer_armed or sliced
                if sliced and turns.left <= 0:
                    turns.left = turns.BLOCKS
                try:
                    self.uc.emu_start(pc, NOWHERE)
                except UcError as e:
                    if not self.fault_told and e.errno in UNMAPPED:
                        self._explain()
                    raise
                if self.trap_error is not None:
                    raise MacLayerError(self.trap_error)
                if self.exit_code is not None:
                    return
                if self.unwound is not None:
                    thrown, self.unwound = self.unwound, None
                    raise thrown
                if self.resume_pc is not None:
                    pc = self.resume_pc
                    continue
                cur = self.pc
                if cur == self.return_trap:
                    return
                if self.stores.crowded:
                    self.stores.grow()
                # Stopped elsewhere: our time slice ended, or (inside a nested call) the time
                # slice of the outer run did. Switch threads if we may; otherwise carry on.
                if sliced and self.sched.whole(cur):
                    pc, turns.left = cur, turns.FEW                  # (not here: a little further)
                else:
                    pc = self.sched.preempt(cur) if sliced else cur
        finally:
            self.slice_armed = outer_armed
            turns.left = outer_left

    def call_with_floats(self, addr: int, args, fargs=()) -> int:
        """Call guest code with integer arguments in x0.. and floating-point ones in d0.."""
        for i, f in enumerate(fargs):
            self.set_d(i, f)
        return self.call(addr, *args)

    def call(self, addr: int, *args: int) -> int:
        """Call guest code at addr from a host function (qsort comparators, atexit handlers...)."""
        saved = self.kept_over_calls.read()
        saved_resume, saved_stub = self.resume_pc, self.current_stub
        if self.call_depth >= MAX_CALL_DEPTH:            # before the emulator itself runs out of stack
            raise MacLayerError(f"calls between the program and maclayer's macOS layer nest endlessly "
                                f"(in {self.describe(addr)})")
        for i, a in enumerate(args):
            self.set_x(i, a)
        self._reg_write(UC_ARM64_REG_LR, self.return_trap)
        self.nested_calls += 1
        self.call_depth += 1
        outer_fp, self.boundary_fp = self.boundary_fp, _QUAD.unpack_from(saved, 0)[0]
        try:
            self._run_until_return(addr)
        except Thrown:
            self.kept_over_calls.write(saved)
            self.resume_pc, self.current_stub = saved_resume, saved_stub
            raise
        finally:
            self.call_depth -= 1
            self.boundary_fp = outer_fp
        result, self.second_result = self.x(0), self.x(1)
        self.kept_over_calls.write(saved)
        self.resume_pc, self.current_stub = saved_resume, saved_stub      # (a blocked call is retried by its stub)
        if self.exit_code is not None:
            raise GuestExit(self.exit_code)
        return result

    def run(self) -> int:
        exe = self.load()
        from .inherit import take_over

        take_over(self.libc)
        argv_ptrs = [self._push_string(a) for a in self.argv]
        env_ptrs = [self._push_string(f"{k}={v}") for k, v in self.env.items()]
        apple_ptrs = [self._push_string(f"executable_path={self.argv[0]}")]

        def ptr_array(ptrs):
            addr = self.alloc_data(8 * (len(ptrs) + 1))
            for i, p in enumerate(ptrs):
                self.put_u64(addr + 8 * i, p)
            self.put_u64(addr + 8 * len(ptrs), 0)
            return addr

        argv_addr, env_addr, apple_addr = ptr_array(argv_ptrs), ptr_array(env_ptrs), ptr_array(apple_ptrs)
        self.libc.set_process_info(argv_addr, env_addr)
        self.stack = STACK_TOP - 0x1000
        entry = self.slides[id(exe)] + (exe.start if exe.entry_offset is None else exe.base + exe.entry_offset)
        from . import exceptions

        exceptions.install(self)
        try:
            self.objc.load_images(self.images)   # Objective-C classes, categories and +load
            self.libc.run_initializers()
            if exe.entry_offset is None:                  # its own start code: everything is on the stack
                words = [len(self.argv), *argv_ptrs, 0, *env_ptrs, 0, *apple_ptrs, 0]
                self.stack = (self.stack - 8 * len(words)) & ~15
                self.write(self.stack, struct.pack(f"<{len(words)}Q", *words))
                self._run_until_return(entry)
                code = 0
            else:
                code = self._run_main(entry, (len(self.argv), argv_addr, env_addr, apple_addr))
            if self.exit_code is None:
                self.exit_code = code & 0xFF
                try:
                    self.libc.do_exit_handlers()
                except GuestExit as e:  # an atexit handler called exit()
                    self.exit_code = e.code
        except Thrown as t:             # from a constructor or +load
            try:
                exceptions.end(self, t)
            except GuestExit as e:
                self.exit_code = e.code
        except UcError as e:
            pc = self.pc
            raise MacLayerError(f"CPU error {e} at pc={pc:#x} ({self.describe(pc)})") from None
        finally:
            self.libc.flush_all()
            from .terminal import restore_terminal

            restore_terminal(self.libc)
        return self.exit_code if self.exit_code is not None else 0

    def _run_main(self, entry: int, args) -> int:
        self.uc.reg_write(UC_ARM64_REG_LR, self.return_trap)
        for i, v in enumerate(args):
            self.set_x(i, v)
        self._run_until_return(entry)
        return self.x(0)

    def _push_string(self, s: str) -> int:
        b = s.encode("utf-8") + b"\0"
        addr = self.alloc_data(len(b), 1)
        self.write(addr, b)
        return addr

    def _install_in_applications(self) -> None:
        """An app bundle is seen by its program at /Applications/<Name>.app, where macOS apps live (some
        refuse to run anywhere else); host paths inside the bundle are shown under it."""
        from .process import share_path

        parts = Path(self.exe_path).resolve().parts
        if len(parts) < 4 or parts[-2] != "MacOS" or parts[-3] != "Contents" or not parts[-4].endswith(".app") \
                or os.environ.get("MACLAYER_KEEP_BUNDLE_PATH"):
            return
        host = str(Path(*parts[:-3]))
        guest = "/Applications/" + parts[-4]
        if any(host == h or host.startswith(h + os.sep) for h in self.path_map.values()):
            return                                        # (a helper inside an app that has its place)
        self._show_as(guest, host)
        share_path(guest, host)

    def _show_as(self, guest: str, host: str) -> None:
        from .libsystem import GUEST_ALIASES

        self.path_map.setdefault(guest, host)
        GUEST_ALIASES[:] = [(h, g) for h, g in GUEST_ALIASES if g != guest] + [(host.replace("\\", "/"), guest)]

    def map_path(self, path: str) -> str:
        """Translate macOS paths (e.g. /opt/homebrew/...) to host paths."""
        for mac, host in sorted(self.path_map.items(), key=lambda kv: -len(kv[0])):
            if path == mac or path.startswith(mac.rstrip("/") + "/"):
                return host + path[len(mac):]
        from .libsystem import host_path_str

        return host_path_str(path)

"""Quick ways into the emulated processor: registers through Unicorn's C library itself, several of them in one call, and
memory that Python reads and writes directly. What cannot be done quickly goes through Unicorn's own Python interface."""

from __future__ import annotations

import ctypes
import mmap
import struct
from typing import Dict, List, Sequence

try:
    from unicorn import UC_PROT_ALL
    from unicorn.unicorn_py3.unicorn import uclib
except (ImportError, AttributeError):                    # another version of Unicorn: everything the slow way
    uclib = None
    UC_PROT_ALL = 7


class RegisterSet:
    """Registers that are kept and put back together. read() gives bytes only write() understands."""

    def __init__(self, uc, ids: Sequence[int], width: int = 8):
        self.uc, self.ids, self.width, self.size = uc, list(ids), width, len(ids) * width
        self.values = (ctypes.c_uint64 * (self.size // 8))()
        at = ctypes.addressof(self.values)
        self.at = at
        self.c_ids = (ctypes.c_int * len(ids))(*ids)
        self.places = (ctypes.c_void_p * len(ids))(*(at + i * width for i in range(len(ids))))
        self.count = ctypes.c_int(len(ids))
        if uclib is None:
            self.read, self.write = self._slow_read, self._slow_write    # type: ignore[method-assign]
        else:
            self.handle = uc._uch

    def read(self) -> bytes:
        uclib.uc_reg_read_batch(self.handle, self.c_ids, self.places, self.count)
        return bytes(self.values)

    def write(self, data: bytes) -> None:
        ctypes.memmove(self.at, data, self.size)
        uclib.uc_reg_write_batch(self.handle, self.c_ids, self.places, self.count)

    def _slow_read(self) -> bytes:
        return b"".join((self.uc.reg_read(r) & (1 << 8 * self.width) - 1).to_bytes(self.width, "little") for r in self.ids)

    def _slow_write(self, data: bytes) -> None:
        for i, r in enumerate(self.ids):
            self.uc.reg_write(r, int.from_bytes(data[i * self.width: (i + 1) * self.width], "little"))


class Memory:
    """The program's memory: ranges of host memory that both the emulated processor and Python use.

    pages[address >> shift] is (begin, end, the host memory, where it begins there, whether Python may write to it directly).
    Code may be anywhere but in the ranges mapped as plain data: Unicorn has to hear of changes to what it has translated."""

    def __init__(self, uc, shift: int):
        self.uc, self.shift = uc, shift
        self.pages: Dict[int, tuple] = {}

    def map(self, at: int, size: int, plain: bool = False) -> None:
        if uclib is None:
            return self.uc.mem_map(at, size, UC_PROT_ALL)
        host = mmap.mmap(-1, size)
        anchor = ctypes.c_char.from_buffer(host)
        self.uc.mem_map_ptr(at, size, UC_PROT_ALL, ctypes.addressof(anchor))
        region = (at, at + size, host, 0, plain, anchor)
        self.pages.update(dict.fromkeys(range(at >> self.shift, at + size >> self.shift), region))

    def mirror(self, at: int, size: int, source: int) -> None:
        """The memory at `source` at a second address too: what is written at one is there at the other."""
        while size > 0:
            region = self.pages.get(source >> self.shift) if uclib is not None else None
            if region is None:                                     # (without direct access: a copy)
                data = bytes(self.uc.mem_read(source, size))
                self.map(at, size)
                return self.uc.mem_write(at, data)
            begin, end, host, start, plain, anchor = region
            part, offset = min(size, end - source), start + source - begin
            self.uc.mem_map_ptr(at, part, UC_PROT_ALL, ctypes.addressof(anchor) + offset)
            self.pages.update(dict.fromkeys(range(at >> self.shift, at + part >> self.shift), (at, at + part, host, offset, plain, anchor)))
            at, source, size = at + part, source + part, size - part

    def unmap(self, lo: int, hi: int) -> None:
        """A range that is mapped throughout."""
        self.uc.mem_unmap(lo, hi - lo)
        seen: List[tuple] = []
        for page in range(lo >> self.shift, hi >> self.shift):
            region = self.pages.pop(page, None)
            if region is not None and region not in seen:
                seen.append(region)
        for begin, end, host, start, plain, anchor in seen:                 # what is left of the ranges cut
            for b, e in ((begin, min(lo, end)), (max(hi, begin), end)):
                if b < e:
                    left = (b, e, host, start + b - begin, plain, anchor)
                    self.pages.update(dict.fromkeys(range(b >> self.shift, e >> self.shift), left))

    def readers(self) -> tuple:
        """(read, write, u64, u32, put_u64), functions rather than methods: they run millions of times."""
        pages, shift, uc = self.pages.get, self.shift, self.uc
        quad, word = struct.Struct("<Q"), struct.Struct("<I")
        get_quad, get_word, set_quad = quad.unpack_from, word.unpack_from, quad.pack_into

        def read(at: int, size: int) -> bytes:
            r = pages(at >> shift)
            if r is not None and at + size <= r[1] and size >= 0:
                i = at - r[0] + r[3]
                return r[2][i:i + size]
            return bytes(uc.mem_read(at, size))

        def write(at: int, data) -> None:
            r = pages(at >> shift)
            size = len(data)
            if r is not None and r[4] and at + size <= r[1]:
                i = at - r[0] + r[3]
                r[2][i:i + size] = bytes(data)
            else:
                uc.mem_write(at, bytes(data))

        def u64(at: int) -> int:
            r = pages(at >> shift)
            if r is not None and at + 8 <= r[1]:
                return get_quad(r[2], at - r[0] + r[3])[0]
            return quad.unpack(uc.mem_read(at, 8))[0]

        def u32(at: int) -> int:
            r = pages(at >> shift)
            if r is not None and at + 4 <= r[1]:
                return get_word(r[2], at - r[0] + r[3])[0]
            return word.unpack(uc.mem_read(at, 4))[0]

        def put_u64(at: int, v: int) -> None:
            r = pages(at >> shift)
            if r is not None and r[4] and at + 8 <= r[1]:
                set_quad(r[2], at - r[0] + r[3], v & 0xFFFFFFFFFFFFFFFF)
            else:
                uc.mem_write(at, quad.pack(v & 0xFFFFFFFFFFFFFFFF))

        return read, write, u64, u32, put_u64


# ======================================================================= stores
# Unicorn takes a slow way for each store to a page that could hold code, and with its usual TLB every page could. With the
# "virtual" one a callback says what a page is for. It is these few instructions (tools/macrun-cpu): what is fetched is code,
# what is read or written is data, but for the ranges in a table, which a program both writes and runs.

_FILL_SYSV = (
    "48893149ff4808750b498b401048c70001000000b80500000083fa127425b803000000498b104885d274184983c01048ffca493b701072ee493b7018"
    "73e8b807000000894108b801000000c3")
_FILL_WINDOWS = (
    "4989114c8b5c242849ff4b08750b498b431048c70001000000b8050000004183f8127425b8030000004d8b134d85d274184983c31049ffca493b5310"
    "72ee493b531873e8b80700000041894108b801000000c3")
_FILL_ARM64 = (
    "610000f9850440f9a50400f1850400f981000054860840f9250080d2c50000f9a50080525f4800718001005465008052860040f9260100b484400091"
    "c60400d1872441a93f0007eb63ffff543f0009eb22ffff54e5008052650800b920008052c0035fd6")
_TURN_SYSV, _TURN_WINDOWS = "48ff097401c3ff6108", "49ff097401c341ff6108"
_TURN_ARM64 = "640040f9840400f1640000f940000054c0035fd6650440f9a0001fd6"
MAX_RANGES = 250


def host_code(sysv: str, windows: str, arm64: str) -> str:
    import os
    import platform

    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return arm64
    return (windows if os.name == "nt" else sysv) if machine in ("amd64", "x86_64", "x64") else ""


def executable(code: bytes) -> tuple:
    """Where the code is now, and what keeps it there."""
    import os

    room = None
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.VirtualAlloc.restype = ctypes.c_void_p
        kernel.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_uint32]
        at = kernel.VirtualAlloc(None, 4096, 0x3000, 0x40)                # commit and reserve; read, write and run
        if not at:
            raise OSError("no memory that can be run")
    else:
        room = mmap.mmap(-1, 4096, prot=mmap.PROT_READ | mmap.PROT_WRITE | mmap.PROT_EXEC)
        at = ctypes.addressof(ctypes.c_char.from_buffer(room))
    ctypes.memmove(at, code, len(code))
    return at, room


class FastStores:
    """Lets stores of an emulated processor go the quick way. `works` is False where that cannot be arranged.

    And sees to it that the processor's table of pages grows with the memory a program uses: it has 256 places to begin with, a page that
    is not there costs eight times as much as one that is, and it only ever grows (to twice its size) when it is emptied."""

    MOST = 1 << 16                                        # places

    def __init__(self, uc, turns):
        import os

        self.works, self.count = False, 0
        code = host_code(_FILL_SYSV, _FILL_WINDOWS, _FILL_ARM64)
        if uclib is None or not code or os.environ.get("MACTOWIN_SLOW_STORES"):
            return
        self.table = (ctypes.c_uint64 * (4 + 2 * MAX_RANGES))()
        self.places, self.turns = 256, turns
        self.table[1], self.table[2] = self.places * 8, ctypes.addressof(turns.cell)      # misses until a stop; where to ask for it
        try:
            from unicorn import unicorn_const as K

            self.at, self.room = executable(bytes.fromhex(code))
            uc.ctl_set_tlb_mode(K.UC_TLB_VIRTUAL)
            self.hook = ctypes.c_size_t(0)
            uclib.uc_hook_add.restype = ctypes.c_int
            self.works = uclib.uc_hook_add(uc._uch, ctypes.byref(self.hook), K.UC_HOOK_TLB_FILL, ctypes.c_void_p(self.at),
                                           ctypes.c_void_p(ctypes.addressof(self.table)), ctypes.c_uint64(1), ctypes.c_uint64(0)) == 0
            if not self.works:
                uc.ctl_set_tlb_mode(K.UC_TLB_CPU)
        except (AttributeError, OSError, ValueError, ctypes.ArgumentError):
            self.works = False
        self.uc = uc

    @property
    def crowded(self) -> bool:
        """Did the processor stop because its table of pages is too small?"""
        return self.works and self.table[1] - 1 >= 1 << 62           # (it counted down to 0, or beyond)

    def grow(self) -> None:
        from unicorn import unicorn_const as K

        self.places = min(self.places * 2, self.MOST)
        self.uc.ctl(K.UC_CTL_TLB_FLUSH, K.UC_CTL_IO_WRITE)
        self.table[1] = self.places * 8                   # (filling it again costs an eighth of that at most)

    def never_to(self, lo: int, hi: int) -> None:
        """Code that never changes. (After every block it translates the processor goes through its whole table of pages, to notice stores to
        that code; but not where somebody watches the memory, whatever for. A quarter of a large program's start.)"""
        from unicorn import UC_HOOK_MEM_FETCH_UNMAPPED

        if self.works:
            self.uc.hook_add(UC_HOOK_MEM_FETCH_UNMAPPED, lambda *a: False, begin=lo, end=hi - 1)

    def runs(self, lo: int, hi: int) -> None:
        """Memory the program writes code into: every store there looks for code it changes."""
        from unicorn import unicorn_const as K

        if not self.works:
            return
        for i in range(self.count):
            a, b = self.table[4 + 2 * i], self.table[5 + 2 * i]
            if a <= lo and hi <= b:
                return
            if lo <= b and a <= hi:                       # they touch: one
                self.table[4 + 2 * i], self.table[5 + 2 * i] = min(a, lo), max(b, hi)
                break
        else:
            if self.count == MAX_RANGES:
                lo, hi = 0, (1 << 64) - 1                 # (more than anybody has: everything goes the slow way)
                self.count = 0
            self.table[4 + 2 * self.count], self.table[5 + 2 * self.count] = lo, hi
            self.count += 1
            self.table[0] = self.count
        self.uc.ctl(K.UC_CTL_TLB_FLUSH, K.UC_CTL_IO_WRITE)


# ======================================================================= time slices

class Turns:
    """Stops the processor at the beginning of a block of code after so many blocks, so that another thread of the program gets its turn.

    (Unicorn can count instructions, but then it looks at each of them, and everything takes five times as long. And a stop from outside,
    by a timer, comes in the middle of an instruction, which then runs twice.)"""

    BLOCKS = 40000                                        # a turn: about 200 000 instructions
    FEW = 40                                              # it ended where it must not: how much further

    def __init__(self, uc, below: int):
        """below: where the blocks to count end (what is above are calls of the Python layer)."""
        import os

        from unicorn import UC_HOOK_BLOCK

        self.BLOCKS = int(os.environ.get("MACRUN_SLICE", self.BLOCKS))
        self.uc, self.cell = uc, (ctypes.c_int64 * 2)()
        code = host_code(_TURN_SYSV, _TURN_WINDOWS, _TURN_ARM64)
        try:
            if uclib is None or not code:
                raise OSError
            self.at, self.room = executable(bytes.fromhex(code))
            self.cell[1] = ctypes.cast(uclib.uc_emu_stop, ctypes.c_void_p).value
            self.hook = ctypes.c_size_t(0)
            uclib.uc_hook_add.restype = ctypes.c_int
            if uclib.uc_hook_add(uc._uch, ctypes.byref(self.hook), UC_HOOK_BLOCK, ctypes.c_void_p(self.at),
                                 ctypes.c_void_p(ctypes.addressof(self.cell)), ctypes.c_uint64(0), ctypes.c_uint64(below - 1)):
                raise OSError
        except (AttributeError, OSError, ValueError, ctypes.ArgumentError):
            self.cell[1] = 0

            def count(uc, address, size, user):           # the same, slowly
                self.cell[0] -= 1
                if not self.cell[0]:
                    uc.emu_stop()

            uc.hook_add(UC_HOOK_BLOCK, count, begin=0, end=below - 1)

    def stop_at(self, address: int) -> None:
        """Stop whenever the program comes to this address."""
        from unicorn import UC_HOOK_BLOCK

        hook = ctypes.c_size_t(0)
        if self.cell[1] and not uclib.uc_hook_add(self.uc._uch, ctypes.byref(hook), UC_HOOK_BLOCK, ctypes.c_void_p(self.cell[1]), None,
                                                  ctypes.c_uint64(address), ctypes.c_uint64(address)):
            return
        self.uc.hook_add(UC_HOOK_BLOCK, lambda uc, *a: uc.emu_stop(), begin=address, end=address)

    @property
    def left(self) -> int:
        """Blocks until the stop; 0 or less: none is to come."""
        return self.cell[0]

    @left.setter
    def left(self, n: int) -> None:
        self.cell[0] = n

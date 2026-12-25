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

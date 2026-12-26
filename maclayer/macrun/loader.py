"""Mach-O loader for arm64 macOS executables and dylibs.

Reads segments, the entry point, linked libraries and imports. Imports are resolved
through both of Apple's formats: classic dyld bind opcodes (LC_DYLD_INFO[_ONLY]) and
chained fixups (LC_DYLD_CHAINED_FIXUPS, the default since macOS 12 toolchains).
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from ..util import MacLayerError

MH_MAGIC_64 = 0xFEEDFACF
FAT_MAGIC = 0xCAFEBABE
CPU_ARM64 = 0x0100000C
CPU_X86_64 = 0x01000007

LC_SEGMENT_64 = 0x19
LC_SYMTAB = 0x2
LC_LOAD_DYLIB = 0xC
LC_LOAD_WEAK_DYLIB = 0x80000018
LC_REEXPORT_DYLIB = 0x8000001F
LC_LOAD_UPWARD_DYLIB, LC_LAZY_LOAD_DYLIB = 0x80000023, 0x20
LC_RPATH = 0x8000001C
LC_ID_DYLIB = 0xD
LC_DYLD_INFO = 0x22
LC_DYLD_INFO_ONLY = 0x80000022
LC_MAIN = 0x80000028
LC_DYLD_CHAINED_FIXUPS = 0x80000034
LC_DYLD_EXPORTS_TRIE = 0x80000033
LC_UNIXTHREAD = 0x5
LC_VERSION_MIN_MACOSX = 0x24
LC_BUILD_VERSION = 0x32


@dataclass
class Segment:
    name: str
    vmaddr: int
    vmsize: int
    fileoff: int
    filesize: int
    prot: int
    sections: List[Tuple[str, int, int, int]] = field(default_factory=list)  # (sectname, addr, size, offset)


@dataclass
class Import:
    """A pointer-sized slot at `address` that must point at `symbol` (+ addend)."""
    address: int
    symbol: str
    library: int          # 1-based dylib ordinal; 0 = self, negative = special
    addend: int = 0
    weak: bool = False


@dataclass
class MachOImage:
    path: str
    data: bytes
    segments: List[Segment]
    entry_offset: Optional[int]
    dylibs: List[str]
    imports: List[Import]
    rebases: List[Tuple[int, int]]     # (slot address, target address) before sliding
    symbols: Dict[str, int]            # defined symbol -> address (unslid)
    is_dylib: bool = False
    install_name: str = ""
    start: Optional[int] = None        # where a program from before OS X 10.8 starts (LC_UNIXTHREAD)
    rpaths: List[str] = field(default_factory=list)   # LC_RPATH entries (@executable_path/../Frameworks...)
    built_for: Tuple[int, int] = (0, 0)               # the oldest macOS it runs on, and the SDK it was built with: 0x000F0100 is 15.1

    @property
    def base(self) -> int:
        text = next((s for s in self.segments if s.name == "__TEXT"), None)
        return text.vmaddr if text else 0

    @property
    def vm_end(self) -> int:
        return max(s.vmaddr + s.vmsize for s in self.segments if s.name != "__PAGEZERO")


def _cstr(b: bytes, off: int = 0) -> str:
    end = b.find(b"\0", off)
    return b[off:end if end >= 0 else len(b)].decode("utf-8", "replace")


def _uleb(data: bytes, p: int) -> Tuple[int, int]:
    result = shift = 0
    while True:
        b = data[p]
        p += 1
        result |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            return result, p


def _sleb(data: bytes, p: int) -> Tuple[int, int]:
    result = shift = 0
    while True:
        b = data[p]
        p += 1
        result |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            if b & 0x40:
                result -= 1 << shift
            return result, p


def slices(data: bytes) -> Dict[int, bytes]:
    """CPU type -> the Mach-O file for it, of a universal binary or a plain one."""
    if len(data) >= 8 and struct.unpack_from(">I", data, 0)[0] == FAT_MAGIC:
        out = {}
        for i in range(struct.unpack_from(">I", data, 4)[0]):
            cpu, _sub, off, size, _al = struct.unpack_from(">iiIII", data, 8 + 20 * i)
            out[cpu & 0xFFFFFFFF] = data[off:off + size]
        return out
    if len(data) < 32 or struct.unpack_from("<I", data, 0)[0] != MH_MAGIC_64:
        raise MacLayerError("Not a 64-bit Mach-O file")
    return {struct.unpack_from("<I", data, 4)[0]: data}


CPUS = {"arm64": CPU_ARM64, "x86_64": CPU_X86_64}


def architecture(path: str) -> str:
    """Which processor to run a program for: Apple's own when it has code for it (MACLAYER_ARCH says otherwise)."""
    with open(path, "rb") as f:
        head = f.read(4096)
    try:
        have = slices(head)
    except MacLayerError:
        return "arm64"
    here = os.path.dirname(os.path.abspath(__file__))     # (a wrapped program has the libraries for one processor only)
    ready = {"arm64": os.path.join(here, "libc.dylib"), "x86_64": os.path.join(here, "x86_64", "libc.dylib")}
    wanted = [a for a in (os.environ.get("MACLAYER_ARCH", ""), "arm64", "x86_64")
              if CPUS.get(a) in have and os.path.exists(ready[a])]
    return wanted[0] if wanted else "arm64"


def slice_for(data: bytes, arch: str, path: str = "") -> bytes:
    have = slices(data)
    if CPUS[arch] in have:
        return have[CPUS[arch]]
    kinds = {CPU_ARM64: "Apple silicon", CPU_X86_64: "Intel"}
    raise MacLayerError(f"{path or 'This file'} has no code for {arch} ({', '.join(kinds.get(c, hex(c)) for c in have)} only)")


def load_macho(path: str, data: Optional[bytes] = None, arch: str = "arm64") -> MachOImage:
    if data is None:
        with open(path, "rb") as f:
            data = f.read()
    data = slice_for(data, arch, path)
    _magic, _cpu, sub, filetype, ncmds, _size, _flags, _res = struct.unpack_from("<IiiIIIII", data, 0)
    if arch == "arm64" and sub & 0xFF == 2:
        raise MacLayerError("arm64e (pointer-authenticated) binaries are not supported yet")
    segments: List[Segment] = []
    dylibs: List[str] = []
    entry = start = None
    dyld_info = None
    chained = None
    symtab = exports = None
    install_name = ""
    rpaths: List[str] = []
    built_for = (0, 0)
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, off)
        if cmd == LC_SEGMENT_64:
            name = _cstr(data[off + 8: off + 24])
            vmaddr, vmsize, fileoff, filesize, _maxprot, initprot, nsects, _flags = \
                struct.unpack_from("<QQQQiiII", data, off + 24)
            seg = Segment(name, vmaddr, vmsize, fileoff, filesize, initprot)
            for i in range(nsects):
                so = off + 72 + 80 * i
                sect = _cstr(data[so: so + 16])
                addr, ssize, soffset = struct.unpack_from("<QQI", data, so + 32)
                seg.sections.append((sect, addr, ssize, soffset))
            segments.append(seg)
        elif cmd in (LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LOAD_UPWARD_DYLIB, LC_LAZY_LOAD_DYLIB):
            name_off = struct.unpack_from("<I", data, off + 8)[0]
            dylibs.append(_cstr(data[off + name_off: off + size]))
        elif cmd == LC_RPATH:
            path_off = struct.unpack_from("<I", data, off + 8)[0]
            rpaths.append(_cstr(data[off + path_off: off + size]))
        elif cmd == LC_ID_DYLIB:
            name_off = struct.unpack_from("<I", data, off + 8)[0]
            install_name = _cstr(data[off + name_off: off + size])
        elif cmd == LC_UNIXTHREAD:                        # flavor, count, then the registers: rip or pc
            start = struct.unpack_from("<Q", data, off + 16 + (16 * 8 if arch == "x86_64" else 32 * 8))[0]
        elif cmd in (LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX):
            built_for = struct.unpack_from("<2I", data, off + (12 if cmd == LC_BUILD_VERSION else 8))
        elif cmd == LC_MAIN:
            entry = struct.unpack_from("<Q", data, off + 8)[0]
        elif cmd in (LC_DYLD_INFO, LC_DYLD_INFO_ONLY):
            dyld_info = struct.unpack_from("<10I", data, off + 8)
            exports = exports or dyld_info[8:]
        elif cmd == LC_DYLD_EXPORTS_TRIE:
            exports = struct.unpack_from("<II", data, off + 8)
        elif cmd == LC_DYLD_CHAINED_FIXUPS:
            chained = struct.unpack_from("<II", data, off + 8)
        elif cmd == LC_SYMTAB:
            symtab = struct.unpack_from("<IIII", data, off + 8)
        off += size

    img = MachOImage(path, data, segments, entry, dylibs, [], [], {}, is_dylib=(filetype == 6),
                     install_name=install_name, rpaths=rpaths, start=start, built_for=built_for)
    if symtab:
        _read_symbols(img, *symtab)
    if exports and exports[1]:
        _read_exports(img, *exports)
    if dyld_info:
        _read_dyld_info(img, dyld_info)
    if chained:
        _read_chained_fixups(img, *chained)
    return img


def _read_symbols(img: MachOImage, symoff: int, nsyms: int, stroff: int, strsize: int) -> None:
    d = img.data
    for i in range(nsyms):
        strx, ntype, sect, _desc, value = struct.unpack_from("<IBBHQ", d, symoff + 16 * i)
        if ntype & 0xE0:  # stab
            continue
        if (ntype & 0x0E) == 0x0E and ntype & 0x01 and sect:  # N_SECT | N_EXT
            img.symbols[_cstr(d, stroff + strx)] = value


def _read_exports(img: MachOImage, at: int, size: int) -> None:
    """What the image offers to others: a tree of the names' beginnings. (Its symbol table may have been stripped of them.)"""
    d, base = img.data[at:at + size], img.base
    todo, seen = [(0, b"")], set()
    while todo:
        p, name = todo.pop()
        if p in seen or p >= len(d):
            continue
        seen.add(p)
        length, p = _uleb(d, p)
        if length:
            flags, q = _uleb(d, p)
            if not flags & 8:                              # (else it is another library's, which offers it itself)
                value, q = _uleb(d, q)
                img.symbols.setdefault(name.decode("utf-8", "replace"), value if flags & 3 == 2 else base + value)
        p += length
        count, p = d[p], p + 1
        for _ in range(count):
            end = d.index(b"\0", p)
            child, q = _uleb(d, end + 1)
            todo.append((child, name + d[p:end]))
            p = q


def _seg_addr(img: MachOImage, seg_index: int, offset: int) -> int:
    return img.segments[seg_index].vmaddr + offset


def _read_dyld_info(img: MachOImage, info: tuple) -> None:
    (rebase_off, rebase_size, bind_off, bind_size, weak_off, weak_size,
     lazy_off, lazy_size, _exp_off, _exp_size) = info
    d = img.data
    # --- rebases
    p, end = rebase_off, rebase_off + rebase_size
    seg = addr = 0
    while p < end:
        b = d[p]
        p += 1
        op, imm = b & 0xF0, b & 0x0F
        if op == 0x00:
            break
        elif op == 0x10:      # SET_TYPE_IMM
            pass
        elif op == 0x20:      # SET_SEGMENT_AND_OFFSET_ULEB
            seg = imm
            off, p = _uleb(d, p)
            addr = _seg_addr(img, seg, off)
        elif op == 0x30:      # ADD_ADDR_ULEB
            v, p = _uleb(d, p)
            addr += v
        elif op == 0x40:      # ADD_ADDR_IMM_SCALED
            addr += imm * 8
        elif op == 0x50:      # DO_REBASE_IMM_TIMES
            for _ in range(imm):
                img.rebases.append((addr, 0))
                addr += 8
        elif op == 0x60:      # DO_REBASE_ULEB_TIMES
            n, p = _uleb(d, p)
            for _ in range(n):
                img.rebases.append((addr, 0))
                addr += 8
        elif op == 0x70:      # DO_REBASE_ADD_ADDR_ULEB
            img.rebases.append((addr, 0))
            v, p = _uleb(d, p)
            addr += 8 + v
        elif op == 0x80:      # DO_REBASE_ULEB_TIMES_SKIPPING_ULEB
            n, p = _uleb(d, p)
            skip, p = _uleb(d, p)
            for _ in range(n):
                img.rebases.append((addr, 0))
                addr += 8 + skip

    # --- binds (regular, weak, lazy); all are resolved eagerly
    def binds(start: int, size: int, lazy: bool, weak: bool):
        p, end = start, start + size
        seg = addr = 0
        ordinal = 0
        sym = ""
        addend = 0
        while p < end:
            b = d[p]
            p += 1
            op, imm = b & 0xF0, b & 0x0F
            if op == 0x00:
                if lazy:
                    continue  # lazy bind entries are separated by DONE
                break
            elif op == 0x10:
                ordinal = imm
            elif op == 0x20:
                ordinal, p = _uleb(d, p)
            elif op == 0x30:  # SET_DYLIB_SPECIAL_IMM: 0 self, -1 main, -2 flat, -3 weak
                ordinal = imm - 16 if imm else 0
            elif op == 0x40:  # SET_SYMBOL_TRAILING_FLAGS_IMM
                e = d.index(b"\0", p)
                sym = d[p:e].decode("utf-8", "replace")
                p = e + 1
            elif op == 0x50:  # SET_TYPE_IMM
                pass
            elif op == 0x60:  # SET_ADDEND_SLEB
                addend, p = _sleb(d, p)
            elif op == 0x70:  # SET_SEGMENT_AND_OFFSET_ULEB
                seg = imm
                off, p = _uleb(d, p)
                addr = _seg_addr(img, seg, off)
            elif op == 0x80:  # ADD_ADDR_ULEB
                v, p = _uleb(d, p)
                addr += v
            elif op == 0x90:  # DO_BIND
                img.imports.append(Import(addr, sym, ordinal, addend, weak))
                addr += 8
            elif op == 0xA0:  # DO_BIND_ADD_ADDR_ULEB
                img.imports.append(Import(addr, sym, ordinal, addend, weak))
                v, p = _uleb(d, p)
                addr += 8 + v
            elif op == 0xB0:  # DO_BIND_ADD_ADDR_IMM_SCALED
                img.imports.append(Import(addr, sym, ordinal, addend, weak))
                addr += 8 + imm * 8
            elif op == 0xC0:  # DO_BIND_ULEB_TIMES_SKIPPING_ULEB
                n, p = _uleb(d, p)
                skip, p = _uleb(d, p)
                for _ in range(n):
                    img.imports.append(Import(addr, sym, ordinal, addend, weak))
                    addr += 8 + skip

    binds(bind_off, bind_size, lazy=False, weak=False)
    binds(lazy_off, lazy_size, lazy=True, weak=False)
    # weak binds only matter when several images define the symbol; the first definition wins.
    _ = (weak_off, weak_size)


def _read_chained_fixups(img: MachOImage, dataoff: int, datasize: int) -> None:
    d = img.data
    (_ver, starts_off, imports_off, symbols_off, imports_count, imports_format,
     _symfmt) = struct.unpack_from("<IIIIIII", d, dataoff)
    imports: List[Tuple[int, str, int, bool]] = []
    for i in range(imports_count):
        if imports_format == 1:
            raw = struct.unpack_from("<I", d, dataoff + imports_off + 4 * i)[0]
            lib, weak, name_off, addend = raw & 0xFF, (raw >> 8) & 1, raw >> 9, 0
        elif imports_format == 2:
            raw, addend = struct.unpack_from("<Ii", d, dataoff + imports_off + 8 * i)
            lib, weak, name_off = raw & 0xFF, (raw >> 8) & 1, raw >> 9
        elif imports_format == 3:
            raw, addend = struct.unpack_from("<Qq", d, dataoff + imports_off + 16 * i)
            lib, weak, name_off = raw & 0xFFFF, (raw >> 16) & 1, raw >> 32
        else:
            raise MacLayerError(f"Unknown chained import format {imports_format}")
        if lib > 0xF0:
            lib = lib - 0x100  # special ordinals (self/main/flat/weak) are negative
        imports.append((lib, _cstr(d, dataoff + symbols_off + name_off), addend, bool(weak)))

    seg_count = struct.unpack_from("<I", d, dataoff + starts_off)[0]
    base = img.base
    for si in range(seg_count):
        seg_info = struct.unpack_from("<I", d, dataoff + starts_off + 4 + 4 * si)[0]
        if not seg_info:
            continue
        so = dataoff + starts_off + seg_info
        _size, page_size, ptr_fmt, seg_offset, _maxv, page_count = struct.unpack_from("<IHHQIH", d, so)
        if ptr_fmt not in (2, 6):
            raise MacLayerError(f"Chained pointer format {ptr_fmt} (arm64e) is not supported yet")
        starts = struct.unpack_from(f"<{page_count}H", d, so + 22)
        seg = img.segments[si]
        for pi, start in enumerate(starts):
            if start == 0xFFFF:
                continue
            off = seg_offset + pi * page_size + start
            while True:
                raw = struct.unpack_from("<Q", d, seg.fileoff + (off - seg_offset))[0]
                address = seg.vmaddr + (off - seg_offset)
                nxt = (raw >> 51) & 0xFFF
                if raw >> 63:  # bind
                    ordinal = raw & 0xFFFFFF
                    addend = (raw >> 24) & 0xFF
                    lib, name, iaddend, weak = imports[ordinal]
                    img.imports.append(Import(address, name, lib, addend + iaddend, weak))
                else:          # rebase
                    target = raw & 0xFFFFFFFFF
                    high8 = (raw >> 36) & 0xFF
                    if ptr_fmt == 6:
                        target += base
                    img.rebases.append((address, target | (high8 << 56)))
                if not nxt:
                    break
                off += nxt * 4


ImportResolver = Callable[[Import], Optional[int]]

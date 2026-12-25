"""Minimal Mach-O reader: enough to tell what a macOS binary is and what it links to.

Supports thin 32/64-bit Mach-O files and universal ("fat") binaries.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

FAT_MAGIC = 0xCAFEBABE
FAT_MAGIC_64 = 0xCAFEBABF
MH_MAGIC = 0xFEEDFACE
MH_MAGIC_64 = 0xFEEDFACF
MH_CIGAM = 0xCEFAEDFE
MH_CIGAM_64 = 0xCFFAEDFE

CPU_TYPES = {
    7: "i386",
    0x01000007: "x86_64",
    12: "arm",
    0x0100000C: "arm64",
    0x0200000C: "arm64_32",
    18: "ppc",
    0x01000012: "ppc64",
}

FILE_TYPES = {1: "object", 2: "executable", 6: "dylib", 8: "bundle", 7: "dylinker", 0xB: "dsym"}

LC_SEGMENT = 0x1
LC_LOAD_DYLIB = 0xC
LC_ID_DYLIB = 0xD
LC_LOAD_WEAK_DYLIB = 0x80000018
LC_REEXPORT_DYLIB = 0x8000001F
LC_LAZY_LOAD_DYLIB = 0x20
LC_LOAD_UPWARD_DYLIB = 0x80000023
LC_RPATH = 0x8000001C
LC_SEGMENT_64 = 0x19
LC_VERSION_MIN_MACOSX = 0x24
LC_BUILD_VERSION = 0x32
LC_MAIN = 0x80000028
LC_CODE_SIGNATURE = 0x1D

_DYLIB_CMDS = {LC_LOAD_DYLIB, LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LAZY_LOAD_DYLIB, LC_LOAD_UPWARD_DYLIB}


@dataclass
class MachOSlice:
    arch: str
    filetype: str
    dylibs: List[str] = field(default_factory=list)
    rpaths: List[str] = field(default_factory=list)
    min_os: Optional[str] = None
    segments: List[str] = field(default_factory=list)
    sections: List[tuple] = field(default_factory=list)  # (segname, sectname, fileoff, size)
    signed: bool = False
    offset: int = 0


@dataclass
class MachOInfo:
    path: str
    slices: List[MachOSlice]

    @property
    def archs(self) -> List[str]:
        return [s.arch for s in self.slices]

    @property
    def dylibs(self) -> List[str]:
        seen: List[str] = []
        for s in self.slices:
            for d in s.dylibs:
                if d not in seen:
                    seen.append(d)
        return seen

    @property
    def filetype(self) -> str:
        return self.slices[0].filetype if self.slices else "unknown"

    @property
    def min_os(self) -> Optional[str]:
        return self.slices[0].min_os if self.slices else None


def _ver(v: int) -> str:
    return f"{v >> 16}.{(v >> 8) & 0xFF}.{v & 0xFF}".removesuffix(".0")


def _cstr(b: bytes) -> str:
    return b.split(b"\0", 1)[0].decode("utf-8", "replace")


def is_macho_magic(head: bytes) -> bool:
    if len(head) < 8:
        return False
    magic_be = struct.unpack(">I", head[:4])[0]
    if magic_be in (MH_MAGIC, MH_MAGIC_64, MH_CIGAM, MH_CIGAM_64):
        return True
    if magic_be in (FAT_MAGIC, FAT_MAGIC_64):
        # Java class files share 0xCAFEBABE; their next field is the class version (>= 45).
        nfat = struct.unpack(">I", head[4:8])[0]
        return 0 < nfat < 20
    return False


def is_macho(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return is_macho_magic(f.read(8))
    except OSError:
        return False


def _parse_thin(data: bytes, base: int) -> Optional[MachOSlice]:
    magic = struct.unpack_from("<I", data, base)[0]
    if magic in (MH_MAGIC, MH_MAGIC_64):
        e = "<"
    elif magic in (MH_CIGAM, MH_CIGAM_64):
        e = ">"
    else:
        return None
    is64 = magic in (MH_MAGIC_64, MH_CIGAM_64)
    cputype, _sub, filetype, ncmds, sizeofcmds, _flags = struct.unpack_from(e + "iiIIII", data, base + 4)
    hdr = 32 if is64 else 28
    sl = MachOSlice(arch=CPU_TYPES.get(cputype & 0xFFFFFFFF, hex(cputype & 0xFFFFFFFF)),
                    filetype=FILE_TYPES.get(filetype, str(filetype)), offset=base)
    off = base + hdr
    end = off + sizeofcmds
    for _ in range(ncmds):
        if off + 8 > len(data) or off >= end:
            break
        cmd, cmdsize = struct.unpack_from(e + "II", data, off)
        if cmdsize < 8:
            break
        if cmd in _DYLIB_CMDS:
            name_off = struct.unpack_from(e + "I", data, off + 8)[0]
            sl.dylibs.append(_cstr(data[off + name_off: off + cmdsize]))
        elif cmd == LC_RPATH:
            p_off = struct.unpack_from(e + "I", data, off + 8)[0]
            sl.rpaths.append(_cstr(data[off + p_off: off + cmdsize]))
        elif cmd == LC_VERSION_MIN_MACOSX:
            sl.min_os = _ver(struct.unpack_from(e + "I", data, off + 8)[0])
        elif cmd == LC_BUILD_VERSION:
            platform, minos = struct.unpack_from(e + "II", data, off + 8)
            if platform in (1, 6):  # macOS, Mac Catalyst
                sl.min_os = _ver(minos)
        elif cmd == LC_CODE_SIGNATURE:
            sl.signed = True
        elif cmd in (LC_SEGMENT, LC_SEGMENT_64):
            segname = _cstr(data[off + 8: off + 24])
            sl.segments.append(segname)
            if cmd == LC_SEGMENT_64:
                nsects = struct.unpack_from(e + "I", data, off + 64)[0]
                s_off, s_size = off + 72, 80
            else:
                nsects = struct.unpack_from(e + "I", data, off + 48)[0]
                s_off, s_size = off + 56, 68
            for i in range(nsects):
                so = s_off + i * s_size
                sect = _cstr(data[so: so + 16])
                seg = _cstr(data[so + 16: so + 32])
                if cmd == LC_SEGMENT_64:
                    size = struct.unpack_from(e + "Q", data, so + 40)[0]
                    fileoff = struct.unpack_from(e + "I", data, so + 48)[0]
                else:
                    size = struct.unpack_from(e + "I", data, so + 36)[0]
                    fileoff = struct.unpack_from(e + "I", data, so + 40)[0]
                sl.sections.append((seg, sect, base + fileoff, size))
        off += cmdsize
    return sl


def parse_macho(path: Path, max_header: int = 4 * 1024 * 1024) -> Optional[MachOInfo]:
    """Parse the load commands of a Mach-O file. Returns None if it is not Mach-O."""
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            if not is_macho_magic(head):
                return None
            f.seek(0)
            magic = struct.unpack(">I", head[:4])[0]
            if magic in (FAT_MAGIC, FAT_MAGIC_64):
                hdr = f.read(8 + 32 * 20)
                nfat = struct.unpack_from(">I", hdr, 4)[0]
                slices = []
                for i in range(nfat):
                    if magic == FAT_MAGIC:
                        _cpu, _sub, offset, _size, _align = struct.unpack_from(">iiIII", hdr, 8 + i * 20)
                    else:
                        _cpu, _sub, offset, _size, _align, _r = struct.unpack_from(">iiQQII", hdr, 8 + i * 32)
                    f.seek(offset)
                    chunk = f.read(max_header)
                    sl = _parse_thin(chunk, 0)
                    if sl:
                        sl.offset = offset
                        sl.sections = [(a, b, c + offset, d) for (a, b, c, d) in sl.sections]
                        slices.append(sl)
                return MachOInfo(str(path), slices)
            chunk = f.read(max_header)
            sl = _parse_thin(chunk, 0)
            return MachOInfo(str(path), [sl] if sl else [])
    except (OSError, struct.error):
        return None


def scan_strings(path: Path, patterns, chunk_size: int = 8 * 1024 * 1024, max_bytes: Optional[int] = None):
    """Search a (possibly huge) binary for regex byte patterns. Returns {pattern: first match}."""
    import re

    compiled = {p: re.compile(p) for p in patterns}
    found = {}
    overlap = 256
    read = 0
    try:
        with open(path, "rb") as f:
            prev = b""
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                read += len(chunk)
                buf = prev + chunk
                for p, rx in compiled.items():
                    if p in found:
                        continue
                    m = rx.search(buf)
                    if m:
                        found[p] = m
                if len(found) == len(compiled):
                    break
                if max_bytes and read >= max_bytes:
                    break
                prev = buf[-overlap:]
    except OSError:
        pass
    return found

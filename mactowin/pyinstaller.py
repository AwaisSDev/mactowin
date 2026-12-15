"""Readers for PyInstaller archives (CArchive/PKG and PYZ), no execution of app code.

Only the archive tables of contents are unmarshalled (they hold basic types whose
marshal format is stable across Python versions); module code objects are kept as
raw bytes and written out as .pyc files for the matching Windows interpreter.
"""

from __future__ import annotations

import marshal
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

MAGIC = b"MEI\014\013\012\013\016"


@dataclass
class TocEntry:
    pos: int
    csize: int
    usize: int
    compressed: bool
    kind: str
    name: str


class CArchive:
    def __init__(self, path: Path):
        self.path = Path(path)
        data = self.path.read_bytes()
        idx = data.rfind(MAGIC)
        if idx < 0:
            raise ValueError("not a PyInstaller executable")
        cookie = data[idx: idx + 88]
        pkg_len, toc_off, toc_len, pyvers = struct.unpack(">IIII", cookie[8:24])
        self.pyvers = pyvers  # e.g. 312
        self.pylib = cookie[24:88].split(b"\0", 1)[0].decode("ascii", "replace") if len(cookie) >= 88 else ""
        cookie_size = 88 if len(cookie) >= 88 and (24 + 64) <= len(cookie) else 24
        self.start = idx + cookie_size - pkg_len
        self.data = data
        self.entries: List[TocEntry] = []
        p = self.start + toc_off
        end = p + toc_len
        while p < end:
            esize, epos, csize, usize, cflag, kind = struct.unpack(">IIIIBc", data[p:p + 18])
            name = data[p + 18: p + esize].split(b"\0", 1)[0].decode("utf-8", "replace")
            self.entries.append(TocEntry(epos, csize, usize, bool(cflag), kind.decode("ascii", "replace"), name))
            p += esize

    @property
    def python_version(self) -> str:
        v = str(self.pyvers)
        return f"{v[0]}.{v[1:]}" if len(v) >= 2 else v

    def read(self, e: TocEntry) -> bytes:
        raw = self.data[self.start + e.pos: self.start + e.pos + e.csize]
        return zlib.decompress(raw) if e.compressed else raw

    def scripts(self) -> List[TocEntry]:
        return [e for e in self.entries if e.kind == "s"]

    def pyz(self) -> Optional[TocEntry]:
        return next((e for e in self.entries if e.kind in ("z", "Z")), None)


class PYZ:
    def __init__(self, blob: bytes):
        if blob[:4] != b"PYZ\0":
            raise ValueError("not a PYZ archive")
        self.pyc_magic = blob[4:8]
        toc_pos = struct.unpack(">I", blob[8:12])[0]
        toc = marshal.loads(blob[toc_pos:])
        if isinstance(toc, dict):
            toc = list(toc.items())
        self.blob = blob
        self.toc: Dict[str, tuple] = {}
        for name, entry in toc:
            if isinstance(name, bytes):
                name = name.decode("utf-8")
            self.toc[name] = tuple(entry)

    def modules(self):
        for name, (typ, pos, length) in self.toc.items():
            yield name, typ, pos, length

    def code_bytes(self, name: str) -> bytes:
        typ, pos, length = self.toc[name]
        data = self.blob[pos: pos + length]
        try:
            return zlib.decompress(data)
        except zlib.error as e:
            raise ValueError(f"{name}: encrypted or corrupt PYZ entry ({e})") from e

    def is_package(self, name: str) -> bool:
        return self.toc[name][0] in (1, 3)  # PYZ_ITEM_PKG / NSPKG


def pyc_header(magic: bytes) -> bytes:
    return magic + b"\0" * 12  # flags=0, mtime=0, size=0 (unchecked hash-less)

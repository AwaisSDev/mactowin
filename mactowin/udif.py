"""Decode Apple UDIF disk images (.dmg) into a raw disk image.

7-Zip reads HFS+/APFS volumes well, but not every 7-Zip build understands every
DMG block compression (e.g. LZMA "ULMO" images). Decoding the UDIF layer here
means 7-Zip only ever sees a plain raw disk.
"""

from __future__ import annotations

import bz2
import lzma
import plistlib
import struct
import zlib
from pathlib import Path
from typing import List, Tuple

from .util import MacToWinError

SECTOR = 512

ZERO_FILL = 0x00000000
RAW = 0x00000001
IGNORE = 0x00000002
ADC = 0x80000004
ZLIB = 0x80000005
BZIP2 = 0x80000006
LZFSE = 0x80000007
LZMA = 0x80000008
COMMENT = 0x7FFFFFFE
END = 0xFFFFFFFF


def is_udif(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            f.seek(-512, 2)
            return f.read(4) == b"koly"
    except OSError:
        return False


def adc_decompress(data: bytes, out_len: int) -> bytes:
    """Apple Data Compression (old DMGs)."""
    out = bytearray()
    i = 0
    n = len(data)
    while i < n and len(out) < out_len:
        b = data[i]
        if b & 0x80:  # literal run
            length = (b & 0x7F) + 1
            out += data[i + 1:i + 1 + length]
            i += 1 + length
            continue
        if b & 0x40:  # three-byte copy
            length = (b & 0x3F) + 4
            offset = (data[i + 1] << 8) | data[i + 2]
            i += 3
        else:  # two-byte copy
            length = ((b & 0x3C) >> 2) + 3
            offset = ((b & 0x03) << 8) | data[i + 1]
            i += 2
        start = len(out) - offset - 1
        for k in range(length):
            out.append(out[start + k])
    return bytes(out)


def _decode_chunk(kind: int, blob: bytes, out_len: int) -> bytes:
    if kind == ZLIB:
        return zlib.decompress(blob)
    if kind == BZIP2:
        return bz2.decompress(blob)
    if kind == LZMA:
        try:
            return lzma.decompress(blob)
        except lzma.LZMAError:
            return lzma.decompress(blob, format=lzma.FORMAT_RAW,
                                   filters=[{"id": lzma.FILTER_LZMA1}])
    if kind == ADC:
        return adc_decompress(blob, out_len)
    if kind == LZFSE:
        try:
            import liblzfse  # type: ignore

            return liblzfse.decompress(blob)
        except ImportError as e:
            raise MacToWinError("This .dmg uses LZFSE compression; install it with `pip install pyliblzfse` "
                                "or convert the image on a Mac (hdiutil convert -format UDZO)") from e
    raise MacToWinError(f"Unsupported DMG block compression {kind:#x}")


def read_partitions(path: Path) -> Tuple[List[dict], int]:
    with open(path, "rb") as f:
        f.seek(-512, 2)
        koly = f.read(512)
        if koly[:4] != b"koly":
            raise MacToWinError(f"{path.name} is not a UDIF disk image")
        data_off = struct.unpack_from(">Q", koly, 0x18)[0]
        xml_off, xml_len = struct.unpack_from(">QQ", koly, 0xD8)
        f.seek(xml_off)
        plist = plistlib.loads(f.read(xml_len))
    parts = []
    total_sectors = 0
    for entry in plist.get("resource-fork", {}).get("blkx", []):
        mish = entry["Data"]
        if mish[:4] != b"mish":
            continue
        first_sector, sector_count, base_off = struct.unpack_from(">QQQ", mish, 8)
        n_chunks = struct.unpack_from(">I", mish, 200)[0]
        chunks = []
        for i in range(n_chunks):
            kind, _c, s, cnt, coff, clen = struct.unpack_from(">IIQQQQ", mish, 204 + 40 * i)
            chunks.append((kind, first_sector + s, cnt, data_off + base_off + coff, clen))
        parts.append({"name": entry.get("Name") or entry.get("CFName", ""), "first": first_sector,
                      "count": sector_count, "chunks": chunks})
        total_sectors = max(total_sectors, first_sector + sector_count)
    return parts, total_sectors


def udif_to_raw(path: Path, dest: Path) -> Path:
    """Write the whole disk described by a UDIF image as a raw (sparse) file."""
    parts, total = read_partitions(path)
    if not parts:
        raise MacToWinError(f"{path.name}: no partitions found in the disk image")
    with open(path, "rb") as src, open(dest, "wb") as out:
        out.truncate(total * SECTOR)
        for part in parts:
            for kind, sector, count, off, length in part["chunks"]:
                if kind in (ZERO_FILL, IGNORE, COMMENT, END) or count == 0:
                    continue
                src.seek(off)
                blob = src.read(length)
                data = blob if kind == RAW else _decode_chunk(kind, blob, count * SECTOR)
                out.seek(sector * SECTOR)
                out.write(data[:count * SECTOR])
    return dest

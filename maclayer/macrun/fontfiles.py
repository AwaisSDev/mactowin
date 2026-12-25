"""Fonts a program brings along: TrueType and OpenType files read here (names, style, measures, which characters they have), so that the
program finds them by name; the backends draw with them. Nothing is installed: they are there while the program runs."""

from __future__ import annotations

import hashlib
import struct
from typing import Dict, List, Optional, Tuple

_WEIGHTS = {100: "Thin", 200: "ExtraLight", 300: "Light", 500: "Medium", 600: "SemiBold", 800: "ExtraBold", 900: "Black"}


class FontFile:
    """One font of a file."""

    def __init__(self, data: bytes, start: int = 0, index: int = 0, path: str = ""):
        self.data, self.index, self.path = data, index, path
        kind, count = data[start:start + 4], struct.unpack(">H", data[start + 4:start + 6])[0]
        if kind not in (b"\0\1\0\0", b"OTTO", b"true") or start + 12 + 16 * count > len(data):
            raise ValueError("not a font")
        self.tables: Dict[bytes, Tuple[int, int]] = {}
        for i in range(count):
            tag, _sum, at, size = struct.unpack(">4s3I", data[start + 12 + 16 * i:start + 28 + 16 * i])
            if at + size <= len(data):
                self.tables[tag] = at, size
        head, hhea, os2, post = (self.table(t) for t in (b"head", b"hhea", b"OS/2", b"post"))
        if len(head) < 54 or b"cmap" not in self.tables:
            raise ValueError("not a font")
        self.units = struct.unpack(">H", head[18:20])[0] or 1000
        mac = struct.unpack(">H", head[44:46])[0]
        self.box = struct.unpack(">4h", head[36:44])
        up, down, gap = struct.unpack(">3h", hhea[4:10]) if len(hhea) >= 10 else (self.units, 0, 0)
        self.ascent, self.descent, self.leading = up, abs(down), gap
        self.weight = struct.unpack(">H", os2[4:6])[0] if len(os2) >= 6 else 700 if mac & 1 else 400
        chosen = struct.unpack(">H", os2[62:64])[0] if len(os2) >= 64 else mac & 1 and 32 | mac & 2 and 1
        self.bold = bool(chosen & 32 or mac & 1 or self.weight >= 700)
        self.italic = bool(chosen & 1 or mac & 2)
        self.x_height, self.cap_height = struct.unpack(">2h", os2[86:90]) if len(os2) >= 90 else (0, 0)
        self.fixed = len(post) >= 16 and struct.unpack(">I", post[12:16])[0] != 0
        self.line, self.thick = struct.unpack(">2h", post[8:12]) if len(post) >= 12 else (0, 0)
        maxp = self.table(b"maxp")
        self.glyphs = struct.unpack(">H", maxp[4:6])[0] if len(maxp) >= 6 else 0
        names = self._names()
        self.gdi = names.get(1, "") or names.get(16, "")
        self.family = names.get(16) or names.get(1, "") or "Unknown"
        self.style = names.get(17) or names.get(2, "") or "Regular"
        self.full = names.get(4) or f"{self.family} {self.style}"
        self.name = names.get(6) or f"{self.family}-{self.style}".replace(" ", "")
        self.axes = self._axes(names)
        self._cmap: Optional[List[Tuple[int, int]]] = None

    def table(self, tag: bytes) -> bytes:
        at, size = self.tables.get(tag, (0, 0))
        return self.data[at:at + size]

    def _names(self) -> Dict[int, str]:
        t, out = self.table(b"name"), {}
        if len(t) < 6:
            return out
        count, text = struct.unpack(">2H", t[2:6])
        best: Dict[int, int] = {}
        for i in range(count):
            row = t[6 + 12 * i:18 + 12 * i]
            if len(row) < 12:
                break
            platform, _enc, language, which, size, at = struct.unpack(">6H", row)
            # English for Windows first, then any other, then the Mac's
            worth = 3 if (platform, language) == (3, 0x409) else 2 if platform in (0, 3) else 1 if language == 0 else 0
            if worth <= best.get(which, -1):
                continue
            raw = t[text + at:text + at + size]
            best[which], out[which] = worth, raw.decode("utf-16-be" if platform in (0, 3) else "mac-roman", "replace").strip("\0")
        return out

    def _axes(self, names: Dict[int, str]) -> List[tuple]:
        """What can be varied: (tag, least, usual, most, name)."""
        t = self.table(b"fvar")
        if len(t) < 16:
            return []
        at, _two, count, size = struct.unpack(">4H", t[4:12])
        out = []
        for i in range(count):
            row = t[at + size * i:at + size * i + 20]
            if len(row) == 20:
                tag, low, usual, high, _flags, name = struct.unpack(">4s3i2H", row)
                out.append((tag, low / 65536, usual / 65536, high / 65536, names.get(name, tag.decode("latin-1"))))
        return out

    def ranges(self) -> List[Tuple[int, int]]:
        """The characters it has glyphs for: (first, last), in order."""
        if self._cmap is None:
            t, found = self.table(b"cmap"), []
            tables = [struct.unpack(">2HI", t[4 + 8 * i:12 + 8 * i]) for i in range(struct.unpack(">H", t[2:4])[0])]
            for platform, encoding, at in sorted(tables, key=lambda e: (e[1] not in (10, 4), e[0] != 3)):
                if platform not in (0, 3) or at + 8 > len(t):
                    continue
                kind = struct.unpack(">H", t[at:at + 2])[0]
                if kind == 12:
                    n = struct.unpack(">I", t[at + 12:at + 16])[0]
                    found = [struct.unpack(">2I", t[at + 16 + 12 * i:at + 24 + 12 * i]) for i in range(min(n, (len(t) - at - 16) // 12))]
                elif kind == 4:
                    n = struct.unpack(">H", t[at + 6:at + 8])[0] // 2
                    ends = struct.unpack(f">{n}H", t[at + 14:at + 14 + 2 * n])
                    starts = struct.unpack(f">{n}H", t[at + 16 + 2 * n:at + 16 + 4 * n])
                    found = [(a, b) for a, b in zip(starts, ends) if a != 0xFFFF]
                    if encoding == 0:                      # a font of symbols: its characters are there twice
                        found += [(a - 0xF000, b - 0xF000) for a, b in found if a >= 0xF020]
                else:
                    continue
                break
            self._cmap = sorted(found)
        return self._cmap

    def has(self, char: int) -> bool:
        from bisect import bisect_right

        r = self.ranges()
        i = bisect_right(r, (char, 0x7FFFFFFF)) - 1
        return i >= 0 and r[i][0] <= char <= r[i][1]


def read(data: bytes, path: str = "") -> List[FontFile]:
    """The fonts of a file (several in a collection); none if it is no font."""
    try:
        if data[:4] == b"ttcf":
            n = struct.unpack(">I", data[8:12])[0]
            return [FontFile(data, at, i, path) for i, at in enumerate(struct.unpack(f">{n}I", data[12:12 + 4 * n]))]
        return [FontFile(data, 0, 0, path)]
    except (ValueError, struct.error, IndexError):
        return []


_known: Dict[bytes, List[FontFile]] = {}
by_name: Dict[str, FontFile] = {}
by_family: Dict[str, List[FontFile]] = {}


def register(R, data: bytes, path: str = "") -> List[FontFile]:
    """Make a file's fonts known; the same file twice is the same fonts."""
    key = hashlib.sha1(data).digest()
    if key in _known:
        return _known[key]
    fonts = _known[key] = read(data, path)
    if fonts:
        for f in fonts:
            by_name.setdefault(f.name.lower(), f)
            by_name.setdefault(f.full.lower(), f)
            by_family.setdefault(f.family.lower(), []).append(f)
        from .appkit import gui

        R.data_cells.pop("font-families", None)
        gui(R).fonts_came(data, fonts)
    return fonts


def register_file(R, path: str) -> List[FontFile]:
    """The same for a file, by its path as the program sees it."""
    from .foundation_extras import _read_file

    return register(R, _read_file(R, path) or b"", path)


def bundled(R) -> None:
    """Those an app's Info.plist names (ATSApplicationFontsPath: a file or a folder of its resources)."""
    if R.data_cells.get("bundled-fonts"):
        return
    R.data_cells["bundled-fonts"] = True
    import os

    from .foundation import bundle_dir, info_plist

    named, where = info_plist(R).get("ATSApplicationFontsPath"), bundle_dir(R)
    if not isinstance(named, str) or not where:
        return
    top = os.path.join(where, "Contents", "Resources", named)
    files = [top] if os.path.isfile(top) else [os.path.join(d, n) for d, _s, names in os.walk(top) for n in sorted(names)]
    for name in files:
        if name.lower().endswith((".ttf", ".otf", ".ttc")):
            with open(name, "rb") as f:
                register(R, f.read(), name)


def best(family: str, bold: bool, italic: bool, weight: str) -> Optional[FontFile]:
    """The font of a family that comes closest; None for a family no program brought."""
    fonts = by_family.get(family.lower())
    if not fonts:
        return None
    if weight:
        for f in fonts:
            if f.style.lower() == (weight + (" Italic" if italic and "italic" not in weight.lower() else "")).lower():
                return f
    want = 700 if bold else next((n for n, w in _WEIGHTS.items() if w.lower() == weight.lower()), 400)
    return min(fonts, key=lambda f: (f.italic != italic, abs(f.weight - want)))

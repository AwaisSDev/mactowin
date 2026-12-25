"""Makes PDF files: a painter (see gui/draw.py) whose shapes stay shapes and whose text stays text, in the font it
is drawn with on the screen. Of a font only the glyphs that occur go into the file."""

from __future__ import annotations

import struct
import zlib
from typing import Dict, List, Optional, Tuple

from .gui.draw import Shapes


def _n(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".") if v != int(v) else str(int(v))


# ======================================================================= fonts

class Sfnt:
    """A TrueType or OpenType font's tables: enough to measure text and to embed it."""

    def __init__(self, data: bytes):
        self.data = data
        start = struct.unpack(">I", data[12:16])[0] if data[:4] == b"ttcf" else 0       # a collection: its first font
        self.kind = data[start:start + 4]
        count = struct.unpack(">H", data[start + 4:start + 6])[0]
        self.tables: Dict[bytes, bytes] = {}
        for i in range(count):
            tag, _sum, at, size = struct.unpack(">4sIII", data[start + 12 + 16 * i:start + 28 + 16 * i])
            self.tables[tag] = data[at:at + size]
        head, hhea = self.tables[b"head"], self.tables[b"hhea"]
        self.em = struct.unpack(">H", head[18:20])[0]
        self.box = struct.unpack(">4h", head[36:44])
        self.long_loca = struct.unpack(">h", head[50:52])[0] == 1
        self.ascent, self.descent = struct.unpack(">2h", hhea[4:8])
        self.wide = struct.unpack(">H", hhea[34:36])[0]
        self.glyphs = struct.unpack(">H", self.tables[b"maxp"][4:6])[0]
        self.is_cff = b"CFF " in self.tables
        self.chars = self._cmap()

    def _cmap(self) -> Dict[int, int]:
        t = self.tables.get(b"cmap", b"")
        best: Tuple[int, int] = (0, 0)
        for i in range(struct.unpack(">H", t[2:4])[0] if t else 0):
            platform, encoding, at = struct.unpack(">HHI", t[4 + 8 * i:12 + 8 * i])
            form = struct.unpack(">H", t[at:at + 2])[0]
            rank = {12: 3, 4: 2}.get(form, 0) if (platform, encoding) in ((3, 10), (3, 1), (0, 3), (0, 4), (0, 6), (3, 0)) else 0
            best = max(best, (rank, at))
        rank, at = best
        out: Dict[int, int] = {}
        if rank == 3:
            for i in range(struct.unpack(">I", t[at + 12:at + 16])[0]):
                a, b, g = struct.unpack(">III", t[at + 16 + 12 * i:at + 28 + 12 * i])
                for c in range(a, min(b, a + 70000) + 1):
                    out[c] = g + c - a
        elif rank == 2:
            n = struct.unpack(">H", t[at + 6:at + 8])[0] // 2
            ends = struct.unpack(f">{n}H", t[at + 14:at + 14 + 2 * n])
            starts = struct.unpack(f">{n}H", t[at + 16 + 2 * n:at + 16 + 4 * n])
            deltas = struct.unpack(f">{n}H", t[at + 16 + 4 * n:at + 16 + 6 * n])
            where = at + 16 + 6 * n
            offsets = struct.unpack(f">{n}H", t[where:where + 2 * n])
            for i in range(n):
                for c in range(starts[i], min(ends[i], 0xFFFE) + 1):
                    if offsets[i] == 0:
                        g = c + deltas[i] & 0xFFFF
                    else:
                        p = where + 2 * i + offsets[i] + 2 * (c - starts[i])
                        g = struct.unpack(">H", t[p:p + 2])[0] if p + 2 <= len(t) else 0
                        g = g + deltas[i] & 0xFFFF if g else 0
                    if g:
                        out[c] = g
        return out

    def advance(self, glyph: int) -> int:
        i = min(glyph, self.wide - 1)
        return struct.unpack(">H", self.tables[b"hmtx"][4 * i:4 * i + 2])[0]

    def width(self, text: str) -> float:
        """In parts of the em."""
        return sum(self.advance(self.chars.get(ord(c), 0)) for c in text) / self.em

    def _loca(self) -> List[int]:
        t = self.tables[b"loca"]
        if self.long_loca:
            return list(struct.unpack(f">{self.glyphs + 1}I", t[:4 * (self.glyphs + 1)]))
        return [2 * v for v in struct.unpack(f">{self.glyphs + 1}H", t[:2 * (self.glyphs + 1)])]

    def subset(self, used) -> bytes:
        """The font with the outlines of only these glyphs (their numbers stay the same)."""
        if self.is_cff:
            return self.tables[b"CFF "]
        loca, glyf = self._loca(), self.tables[b"glyf"]
        keep, todo = set(), [0, *used]
        while todo:
            g = todo.pop()
            if g in keep or g >= self.glyphs:
                continue
            keep.add(g)
            one = glyf[loca[g]:loca[g + 1]]
            if len(one) > 10 and struct.unpack(">h", one[:2])[0] < 0:           # made of other glyphs
                at = 10
                while True:
                    flags, part = struct.unpack(">HH", one[at:at + 4])
                    todo.append(part)
                    at += 4 + (4 if flags & 1 else 2) + (2 if flags & 8 else 4 if flags & 0x40 else 8 if flags & 0x80 else 0)
                    if not flags & 0x20:
                        break
        parts, places, size = [], [0], 0
        for g in range(self.glyphs):
            if g in keep:
                one = glyf[loca[g]:loca[g + 1]]
                parts.append(one + bytes(-len(one) % 4))
                size += len(parts[-1])
            places.append(size)
        tables = {t: self.tables[t] for t in (b"head", b"hhea", b"maxp", b"hmtx", b"cvt ", b"fpgm", b"prep") if t in self.tables}
        tables[b"glyf"] = b"".join(parts)
        tables[b"loca"] = struct.pack(f">{len(places)}I", *places)
        tables[b"head"] = tables[b"head"][:50] + struct.pack(">h", 1) + tables[b"head"][52:]
        return _sfnt(tables)


def _sfnt(tables: Dict[bytes, bytes]) -> bytes:
    n = len(tables)
    power = 1 << n.bit_length() - 1
    head = struct.pack(">IHHHH", 0x10000, n, 16 * power, power.bit_length() - 1, 16 * (n - power))
    at, entries, body = 12 + 16 * n, b"", b""
    for tag in sorted(tables):
        data = tables[tag]
        padded = data + bytes(-len(data) % 4)
        total = sum(struct.unpack(f">{len(padded) // 4}I", padded)) & 0xFFFFFFFF
        entries += struct.pack(">4sIII", tag, total, at + len(body), len(data))
        body += padded
    return head + entries + body


class PdfFont:
    def __init__(self, name: str, sfnt: Sfnt):
        self.name, self.sfnt = name, sfnt
        self.used: Dict[int, str] = {}                    # glyph -> what it stands for

    def encode(self, text: str) -> str:
        out = []
        for ch in text:
            g = self.sfnt.chars.get(ord(ch), 0)
            self.used.setdefault(g, ch)
            out.append(f"{g:04X}")
        return "".join(out)


# ======================================================================= the file

class PdfFile:
    """Pages, and what they share. fonts(size, face) -> (a key, the font's file, the size it is drawn in, how far its
    baseline is below the top of a line)."""

    def __init__(self, fonts, facts: Optional[Dict[str, str]] = None):
        self.objects: List[Optional[bytes]] = [None, None]          # 1: the catalogue, 2: the pages
        self.fonts, self.facts = fonts, facts or {}
        self.pages: List[int] = []
        self.known_fonts: Dict[object, PdfFont] = {}
        self.known_images: Dict[tuple, int] = {}
        self.states: Dict[tuple, str] = {}

    def add(self, body) -> int:
        self.objects.append(body.encode("latin-1") if isinstance(body, str) else body)
        return len(self.objects)

    def stream(self, data: bytes, more: str = "") -> int:
        packed = zlib.compress(data)
        return self.add(f"<< /Length {len(packed)} /Filter /FlateDecode {more} >>\nstream\n".encode("latin-1") + packed + b"\nendstream")

    def font(self, size: float, face) -> Tuple[PdfFont, float, float]:
        key, data, drawn, ascent = self.fonts(size, face)
        if key not in self.known_fonts:
            self.known_fonts[key] = PdfFont(f"F{len(self.known_fonts) + 1}", Sfnt(data() if callable(data) else data))
        return self.known_fonts[key], drawn, ascent

    def image(self, width: int, height: int, rgba: bytes) -> int:
        import hashlib

        key = (width, height, hashlib.sha1(rgba).digest())
        if key not in self.known_images:
            from PIL import Image

            im = Image.frombytes("RGBA", (width, height), bytes(rgba))
            alpha, more = im.getchannel("A"), ""
            if alpha.getextrema()[0] < 255:
                mask = self.stream(alpha.tobytes(), f"/Type /XObject /Subtype /Image /Width {width} /Height {height} "
                                                    "/ColorSpace /DeviceGray /BitsPerComponent 8")
                more = f"/SMask {mask} 0 R"
            self.known_images[key] = self.stream(
                im.convert("RGB").tobytes(), f"/Type /XObject /Subtype /Image /Width {width} /Height {height} "
                                             f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Interpolate true {more}")
        return self.known_images[key]

    def page(self, width: float, height: float, content: str, images, links=()) -> None:
        body = self.stream(content.encode("latin-1", "replace"))
        pictures = " ".join(f"/I{i} {i} 0 R" for i in sorted(images))
        notes = " ".join(f"{self.add(link)} 0 R" for link in links)
        # (fonts and states are known only at the end: objects of their own, filled in then)
        self.pages.append(self.add(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_n(width)} {_n(height)}] /Contents {body} 0 R "
                                   f"/Resources << /Font @FONTS@ /ExtGState @STATES@ /XObject << {pictures} >> >>"
                                   + (f" /Annots [{notes}]" if notes else "") + " >>"))

    def _font_objects(self, f: PdfFont) -> int:
        s, k = f.sfnt, 1000.0 / f.sfnt.em
        name = "".join(chr(65 + (int(b) % 26)) for b in zlib.crc32(repr(sorted(f.used)).encode()).to_bytes(4, "big") * 2)[:6] + "+" + f.name
        if s.is_cff:
            file = f"/FontFile3 {self.stream(s.subset(f.used), '/Subtype /CIDFontType0C')} 0 R"
        else:
            data = s.subset(f.used)
            file = f"/FontFile2 {self.stream(data, f'/Length1 {len(data)}')} 0 R"
        x0, y0, x1, y1 = (int(v * k) for v in s.box)
        about = self.add(f"<< /Type /FontDescriptor /FontName /{name} /Flags 4 /FontBBox [{x0} {y0} {x1} {y1}] /ItalicAngle 0 "
                         f"/Ascent {int(s.ascent * k)} /Descent {int(s.descent * k)} /CapHeight {int(s.ascent * k * .8)} /StemV 80 {file} >>")
        widths = " ".join(f"{g} [{_n(s.advance(g) * k)}]" for g in sorted(f.used))
        inner = self.add(f"<< /Type /Font /Subtype /CIDFontType{0 if s.is_cff else 2} /BaseFont /{name} /CIDSystemInfo << /Registry "
                         f"(Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor {about} 0 R /W [{widths}] /DW 1000"
                         + ("" if s.is_cff else " /CIDToGIDMap /Identity") + " >>")
        pairs = [f"<{g:04X}> <{ch.encode('utf-16-be').hex().upper()}>" for g, ch in sorted(f.used.items())]
        chunks = "".join(f"{len(pairs[i:i + 100])} beginbfchar\n" + "\n".join(pairs[i:i + 100]) + "\nendbfchar\n"
                         for i in range(0, len(pairs), 100))
        meaning = self.stream(("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CIDSystemInfo << /Registry (Adobe) "
                               "/Ordering (UCS) /Supplement 0 >> def /CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
                               "1 begincodespacerange <0000> <FFFF> endcodespacerange\n" + chunks +
                               "endcmap CMapName currentdict /CMap defineresource pop end end").encode("latin-1"))
        return self.add(f"<< /Type /Font /Subtype /Type0 /BaseFont /{name} /Encoding /Identity-H /DescendantFonts [{inner} 0 R] "
                        f"/ToUnicode {meaning} 0 R >>")

    def finish(self) -> bytes:
        fonts = " ".join(f"/{f.name} {self._font_objects(f)} 0 R" for f in self.known_fonts.values() if f.used)
        states = " ".join(f"/{name} << /ca {_n(a)} /CA {_n(a)} >>" for (a,), name in self.states.items())
        for i in self.pages:
            self.objects[i - 1] = self.objects[i - 1].replace(b"@FONTS@", f"<< {fonts} >>".encode()).replace(
                b"@STATES@", f"<< {states} >>".encode())
        self.objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        self.objects[1] = f"<< /Type /Pages /Count {len(self.pages)} /Kids [{' '.join(f'{p} 0 R' for p in self.pages)}] >>".encode()
        facts = self.add(b"<< " + b" ".join(b"/" + k.encode() + b" " + _text(v) for k, v in
                                            {**self.facts, "Producer": "mactowin"}.items()) + b" >>")
        out, places = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n"), []
        for i, body in enumerate(self.objects, 1):
            places.append(len(out))
            out += f"{i} 0 obj\n".encode() + (body or b"null") + b"\nendobj\n"
        table = len(out)
        out += f"xref\n0 {len(places) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{p:010} 00000 n \n".encode() for p in places)
        out += f"trailer\n<< /Size {len(places) + 1} /Root 1 0 R /Info {facts} 0 R >>\nstartxref\n{table}\n%%EOF\n".encode()
        return bytes(out)


def _text(s: str) -> bytes:
    return b"<" + (b"\xfe\xff" + s.encode("utf-16-be", "replace")).hex().encode() + b">"


# ======================================================================= the painter

class PdfPainter(Shapes):
    """Draws one page. Its points run from the page's top left corner downwards, as every painter's do."""

    fine = True                                           # curves are wanted in many short lines

    def __init__(self, file: PdfFile, width: float, height: float):
        self.file, self.width, self.height = file, width, height
        self.out: List[str] = [f"1 0 0 -1 0 {_n(height)} cm"]
        self.images, self.links = set(), []

    # ---------------------------------------------------------------- state
    def push(self, x, y, clip=None):
        self.save()
        if clip is not None:
            self.clip_rect(clip)
        self.out.append(f"1 0 0 1 {_n(x)} {_n(y)} cm")

    def pop(self):
        self.restore()

    def scale(self, k: float) -> None:
        if k != 1.0:
            self.out.append(f"{_n(k)} 0 0 {_n(k)} 0 0 cm")

    def save(self):
        self.out.append("q")

    def restore(self):
        self.out.append("Q")

    def close(self):
        pass

    def clip_rect(self, r):
        self.out.append(" ".join(_n(v) for v in (r[0], r[1], max(0.0, r[2]), max(0.0, r[3]))) + " re W n")

    def clip_path(self, contours, even_odd=False):
        self.out.append(self._lines([(c, True) for c in contours]) + (" W* n" if even_odd else " W n") if contours else "0 0 0 0 re W n")

    # ---------------------------------------------------------------- shapes
    @staticmethod
    def _lines(contours) -> str:
        parts = []
        for points, closed in contours:
            parts += [f"{_n(x)} {_n(y)} {'l' if i else 'm'}" for i, (x, y) in enumerate(points)] + (["h"] if closed else [])
        return " ".join(parts)

    def _color(self, color, how: str) -> str:
        r, g, b, a = (list(color) + [1.0] * 4)[:4]
        a = round(max(0.0, min(1.0, a)), 3)
        name = self.file.states.setdefault((a,), f"G{len(self.file.states) + 1}")
        return f"/{name} gs {' '.join(_n(max(0.0, min(1.0, v))) for v in (r, g, b))} {how}"

    def fill_rect(self, r, color):
        if r[2] > 0 and r[3] > 0:
            self.out.append(f"{self._color(color, 'rg')} {' '.join(_n(v) for v in r)} re f")

    def clear_rect(self, r):
        pass                                              # paper is clear

    def fill_path(self, contours, color, even_odd=False):
        contours = [c for c in contours if len(c) > 2]
        if contours:
            self.out.append(f"{self._color(color, 'rg')} {self._lines([(c, True) for c in contours])} {'f*' if even_odd else 'f'}")

    def stroke_path(self, contours, color, width, cap=0, join=0, miter=10.0):
        if contours:
            self.out.append(f"q {self._color(color, 'RG')} {_n(width)} w {cap} J {join} j {_n(max(1.0, miter))} M "
                            f"{self._lines(contours)} S Q")

    # ---------------------------------------------------------------- text and pictures
    def text(self, x, y, s, size, bold, color):
        _font, _drawn, ascent = self.file.font(size, bold)
        self.text_on(x, y + ascent, s, size, bold, color)

    def text_on(self, x, baseline, s, size, bold, color):
        if "\n" in s:
            for i, line in enumerate(s.split("\n")):
                self.text_on(x, baseline + i * size * 1.25, line, size, bold, color)
            return
        if not s.strip():
            return
        font, drawn, _ascent = self.file.font(size, bold)
        natural, wanted = font.sfnt.width(s) * drawn, self.file.measure(s, size, bold) if hasattr(self.file, "measure") else 0.0
        # as wide as it was on the screen, where the lines were broken
        squeeze = max(80.0, min(120.0, 100.0 * wanted / natural)) if natural and wanted else 100.0
        self.out.append(f"BT {self._color(color, 'rg')} /{font.name} {_n(drawn)} Tf {_n(squeeze)} Tz "
                        f"1 0 0 -1 {_n(x)} {_n(baseline)} Tm <{font.encode(s)}> Tj ET")

    def image(self, r, width, height, rgba, alpha=1.0):
        x, y, w, h = r
        if w <= 0 or h <= 0 or not width or not height:
            return
        i = self.file.image(width, height, bytes(rgba))
        self.images.add(i)
        self.out.append(f"q {self._color((0, 0, 0, alpha), 'rg')} {_n(w)} 0 0 {_n(-h)} {_n(x)} {_n(y + h)} cm /I{i} Do Q")

    def link(self, r, address: str) -> None:
        """A place that leads to an address, in the page's own coordinates."""
        x, y, w, h = r
        self.links.append(f"<< /Type /Annot /Subtype /Link /Border [0 0 0] /Rect [{_n(x)} {_n(self.height - y - h)} {_n(x + w)} "
                          f"{_n(self.height - y)}] /A << /S /URI /URI ({address.translate({40: '%28', 41: '%29', 92: '%5C'})}) >> >>")

    def done(self) -> None:
        self.file.page(self.width, self.height, "\n".join(self.out), self.images, self.links)

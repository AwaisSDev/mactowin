"""CoreText: fonts, lines, runs, typesetters, frames and paragraph styles, over the same layout AppKit's text uses.

A glyph is a UTF-16 unit and its number the unit's value, so text can be measured and drawn by glyphs without the
fonts' own tables. A string index is a UTF-16 index into the text a line was made from. Baselines are y = 0 and y
grows upwards, as in Quartz.
"""

from __future__ import annotations

import math
import struct
import unicodedata
from bisect import bisect_left, bisect_right
from typing import List, Optional, Tuple

from . import coregraphics as cg
from . import fontfiles
from .appkit_fonts import _desc, _descriptor, _from_attributes
from .attributed import AttributedText, _atext, attribute
from .fonts import Face, font as font_of, font_face, make_font, named_font, own_face, parse_name
from .foundation import new_array, new_string, py_str
from .foundation_collections import new_dictionary
from .graphics import ContextData, ScaledPainter, apply, scale_of
from .libsystem import libc
from .objc import Runtime, call_block, data_provider, host_class
from .textlayout import ASCENT, DESCENT, FAR, Layout, ParagraphStyle, styles

for _n in ("__CTLine", "__CTRun", "__CTTypesetter", "__CTFramesetter", "__CTFrame"):
    host_class(_n, "NSObject")
BLACK = (0.0, 0.0, 0.0, 1.0)


def _R(L) -> Runtime:
    return L.m.objc


def _object(R: Runtime, cls: str, state) -> int:
    obj = R.alloc(R.host(cls))
    R.state[obj] = state
    return obj


def _double(L, ptr: int, v: float) -> None:
    if ptr:
        L.m.write(ptr, struct.pack("<d", v))


# ======================================================================= fonts

@libc("CTFontCreateWithName", "CTFontCreateWithNameAndOptions")
def _font_with_name(L):
    R = _R(L)
    L.ret(named_font(R, py_str(R, L.arg(0)) if L.arg(0) else "", R.d(0) or 12.0))


@libc("CTFontCreateUIFontForLanguage")
def _ui_font(L):
    # 1 is the user's fixed pitch font; the others are the system font, emphasized ones bold
    R, kind = _R(L), L.arg(0) & 0xFFFFFFFF
    L.ret(make_font(R, R.d(0) or 13.0, Face("Menlo") if kind == 1 else kind in (3, 9, 101)))


@libc("CTFontCreateCopyWithAttributes", "CTFontCreateCopyWithSymbolicTraits", "CTFontCreateCopyWithFamily")
def _font_copy(L):
    R = _R(L)
    size, face = font_of(R, L.arg(0))
    f = font_face(R, L.arg(0))
    if L.stub_kind.endswith("Traits"):                       # (font, size, matrix, value, mask)
        value, mask = L.arg(2), L.arg(3)
        face = Face(f.family, bool(value & 2) if mask & 2 else f.bold, bool(value & 1) if mask & 1 else f.italic)
    elif L.stub_kind.endswith("Family") and L.arg(2):
        face = Face(py_str(R, L.arg(2)), f.bold, f.italic)
    L.ret(make_font(R, R.d(0) or size, face))


@libc("CTFontGetSize")
def _font_size(L):
    _R(L).ret_d(font_of(_R(L), L.arg(0))[0])


_METRICS = {"CTFontGetAscent": ASCENT, "CTFontGetDescent": DESCENT, "CTFontGetLeading": 0.0,
            "CTFontGetCapHeight": 0.70, "CTFontGetXHeight": 0.52, "CTFontGetUnderlinePosition": -0.12,
            "CTFontGetUnderlineThickness": 0.05, "CTFontGetSlantAngle": 0.0}


_OWN_METRICS = {"CTFontGetAscent": "ascent", "CTFontGetDescent": "descent", "CTFontGetLeading": "leading", "CTFontGetCapHeight": "cap_height",
                "CTFontGetXHeight": "x_height", "CTFontGetUnderlinePosition": "line", "CTFontGetUnderlineThickness": "thick"}


@libc(*_METRICS)
def _font_metric(L):
    size, own = font_of(_R(L), L.arg(0))[0], font_face(_R(L), L.arg(0)).own
    if own is not None and L.stub_kind in _OWN_METRICS:
        return _R(L).ret_d(size * getattr(own, _OWN_METRICS[L.stub_kind]) / own.units)
    _R(L).ret_d(size * _METRICS[L.stub_kind])


@libc("CTFontGetMatrix")
def _font_matrix(L):
    L.m.write(L.m.x(8), struct.pack("<6d", 1.0, 0.0, 0.0, 1.0, 0.0, 0.0))


@libc("CTFontGetBoundingBox")
def _font_box(L):
    s, own = font_of(_R(L), L.arg(0))[0], font_face(_R(L), L.arg(0)).own
    if own is not None:
        x0, y0, x1, y1 = (v * s / own.units for v in own.box)
        return _R(L).ret_d(x0, y0, x1 - x0, y1 - y0)
    _R(L).ret_d(-0.3 * s, -0.3 * s, 1.6 * s, 1.3 * s)


@libc("CTFontGetUnitsPerEm", "CGFontGetUnitsPerEm")
def _font_units(L):
    own = font_face(_R(L), L.arg(0)).own
    L.ret(own.units if own is not None else 2048)


_CGFONT_METRICS = {"CGFontGetAscent": ASCENT, "CGFontGetDescent": -DESCENT, "CGFontGetLeading": 0.0,
                   "CGFontGetCapHeight": 0.70, "CGFontGetXHeight": 0.52}


@libc(*_CGFONT_METRICS)
def _cgfont_metric(L):
    own = font_face(_R(L), L.arg(0)).own
    if own is not None:
        n = getattr(own, _OWN_METRICS[L.stub_kind.replace("CGFont", "CTFont")])
        return L.ret((-n if L.stub_kind.endswith("Descent") else n) & 0xFFFFFFFF)
    L.ret(int(2048 * _CGFONT_METRICS[L.stub_kind]) & 0xFFFFFFFF)


@libc("CTFontGetGlyphCount", "CGFontGetNumberOfGlyphs")
def _font_glyph_count(L):
    L.ret(0xFFFF)


@libc("CTFontGetSymbolicTraits")
def _font_traits(L):
    f = font_face(_R(L), L.arg(0))
    L.ret((2 if f.bold else 0) | (1 if f.italic else 0) | (1 << 10 if f.mono else 0))


def _name(f: Face, kind: str) -> str:
    if "Family" in kind:
        return f.family
    if "PostScript" in kind:
        return f.name
    if f.own is not None:
        return f.own.full
    return f.family + ("" if f.style == "Regular" else " " + f.style)


@libc("CTFontCopyFullName", "CTFontCopyFamilyName", "CTFontCopyPostScriptName", "CTFontCopyDisplayName",
      "CGFontCopyFullName", "CGFontCopyPostScriptName")
def _font_names(L):
    L.ret(new_string(_R(L), _name(font_face(_R(L), L.arg(0)), L.stub_kind)))


@libc("CTFontCopyFeatures", "CTFontCopyFeatureSettings", "CTFontCopyVariationAxes", "CTFontCopyVariation",
      "CTFontCopyAvailableTables")
def _font_nothing(L):
    L.ret(0)


@libc("CTFontCopyTable", "CGFontCopyTableForTag")
def _font_table(L):
    """A part of the font's file, as it is: only for a program's own fonts (their glyphs here are characters, but nobody compares)."""
    from .foundation_extras import new_data

    own = font_face(_R(L), L.arg(0)).own
    data = own.table((L.arg(1) & 0xFFFFFFFF).to_bytes(4, "big")) if own is not None else b""
    L.ret(new_data(_R(L), data) if data else 0)


# --- a CGFont is a font without a size: here, one of size 1

@libc("CGFontCreateWithFontName")
def _cgfont_named(L):
    L.ret(named_font(_R(L), py_str(_R(L), L.arg(0)) if L.arg(0) else "", 1.0))


@libc("CTFontCopyGraphicsFont")
def _font_graphics(L):
    R = _R(L)
    L.ret(make_font(R, 1.0, font_face(R, L.arg(0))))


@libc("CTFontCreateWithGraphicsFont")
def _font_from_graphics(L):
    R = _R(L)
    L.ret(make_font(R, R.d(0) or 12.0, font_face(R, L.arg(0))))


@libc("CGFontRetain", "CGFontRelease")
def _cgfont_retain(L):
    L.ret(L.arg(0))


# --- descriptors: a font and the attributes it was asked for with

_FONT_NAME, _FONT_FAMILY, _FONT_SIZE = "NSFontNameAttribute", "NSFontFamilyAttribute", "NSFontSizeAttribute"
for _sym, _text in (("_kCTFontNameAttribute", _FONT_NAME), ("_kCTFontFamilyNameAttribute", _FONT_FAMILY),
                    ("_kCTFontSizeAttribute", _FONT_SIZE), ("_kCTFontDisplayNameAttribute", "NSFontVisibleNameAttribute"),
                    ("_kCTFontStyleNameAttribute", "NSFontFaceAttribute"), ("_kCTFontTraitsAttribute", "NSCTFontTraitsAttribute"),
                    ("_kCTFontURLAttribute", "NSCTFontFileURLAttribute"), ("_kCTFontSymbolicTrait", "NSCTFontSymbolicTrait"),
                    ("_kCTFontWeightTrait", "NSCTFontWeightTrait"), ("_kCTFontSlantTrait", "NSCTFontSlantTrait"),
                    ("_kCTFontFeatureSettingsAttribute", "NSCTFontFeatureSettingsAttribute"),
                    ("_kCTFontCascadeListAttribute", "NSCTFontCascadeListAttribute"),
                    ("_kCTFontVariationAttribute", "NSCTFontVariationAttribute"),
                    ("_kCTFontCharacterSetAttribute", "NSCTFontCharacterSetAttribute"),
                    ("_kCTFontFeatureTypeIdentifierKey", "CTFeatureTypeIdentifier"),
                    ("_kCTFontFeatureSelectorIdentifierKey", "CTFeatureSelectorIdentifier")):
    data_provider(_sym)(lambda R, t=_text: cg._string_cell(R, t))


@libc("CTFontDescriptorCreateWithNameAndSize")
def _descriptor_named(L):
    R = _R(L)
    L.ret(_descriptor(R, R.d(0), parse_name(py_str(R, L.arg(0)) if L.arg(0) else "")))


@libc("CTFontDescriptorCreateWithAttributes", "CTFontDescriptorCreateCopyWithAttributes")
def _descriptor_attributes(L):
    R = _R(L)
    copy = "Copy" in L.stub_kind
    obj = R.alloc(R.host("NSFontDescriptor"))
    R.state[obj] = _from_attributes(R, L.arg(1) if copy else L.arg(0), _desc(R, L.arg(0)) if copy else None)
    L.ret(obj)


@libc("CTFontCopyFontDescriptor")
def _font_descriptor(L):
    size, _f = font_of(_R(L), L.arg(0))
    L.ret(_descriptor(_R(L), size, font_face(_R(L), L.arg(0))))


@libc("CTFontCreateWithFontDescriptor", "CTFontCreateWithFontDescriptorAndOptions")
def _font_from_descriptor(L):
    R = _R(L)
    d = _desc(R, L.arg(0))
    L.ret(make_font(R, R.d(0) or d["size"] or 12.0, d["face"]))


@libc("CTFontDescriptorCopyAttribute", "CTFontCopyAttribute")
def _copy_attribute(L):
    from .foundation import new_number

    R, key = _R(L), py_str(_R(L), L.arg(1)) if L.arg(1) else ""
    if "Descriptor" in L.stub_kind:
        d = _desc(R, L.arg(0))
        size, f, extra = d["size"], d["face"], d["extra"]
    else:
        size, f, extra = font_of(R, L.arg(0))[0], font_face(R, L.arg(0)), {}
    if extra.get(key):
        return L.ret(extra[key])
    if key == _FONT_SIZE:
        return L.ret(new_number(R, size))
    text = {_FONT_NAME: f.name, _FONT_FAMILY: f.family, "NSFontVisibleNameAttribute": _name(f, "Full"),
            "NSFontFaceAttribute": f.style}.get(key)
    L.ret(new_string(R, text) if text is not None else 0)


@libc("CTFontManagerCreateFontDescriptorsFromURL", "CTFontManagerCreateFontDescriptorsFromData")
def _descriptors_of(L):
    from .foundation_extras import data_bytes, url_path

    R = _R(L)
    if not L.arg(0):
        return L.ret(0)
    found = fontfiles.register_file(R, url_path(R, L.arg(0))) if L.stub_kind.endswith("URL") else fontfiles.register(R, data_bytes(R, L.arg(0)))
    L.ret(new_array(R, [_descriptor(R, 0.0, own_face(f)) for f in found]))


@libc("CTFontManagerCreateFontDescriptorFromData")
def _descriptor_of(L):
    from .foundation_extras import data_bytes

    R = _R(L)
    found = fontfiles.register(R, data_bytes(R, L.arg(0))) if L.arg(0) else []
    L.ret(_descriptor(R, 0.0, own_face(found[0])) if found else 0)


@libc("CGFontCreateWithDataProvider")
def _cgfont_of(L):
    from .coregraphics_image import _provider_bytes

    R = _R(L)
    found = fontfiles.register(R, _provider_bytes(R, L.arg(0)) or b"") if L.arg(0) else []
    L.ret(make_font(R, 1.0, own_face(found[0])) if found else 0)


@libc("CTFontDescriptorCreateMatchingFontDescriptor")
def _descriptor_same(L):
    L.ret(L.arg(0))


@libc("CTFontManagerRegisterFontsForURL")
def _register_fonts(L):
    from .foundation import set_error
    from .foundation_extras import _read_file, url_path

    R = _R(L)
    path = url_path(R, L.arg(0)) if L.arg(0) else ""
    if fontfiles.register_file(R, path):
        return L.ret(1)
    if L.arg(2):                                             # kCTFontManagerErrorFileNotFound, ...ErrorUnrecognizedFormat
        there = _read_file(R, path) is not None
        set_error(R, L.arg(2), "com.apple.CoreText.CTFontManagerErrorDomain", 103 if there else 101,
                  "The font's format is not known." if there else "The font file could not be found.")
    L.ret(0)


@libc("CTFontManagerUnregisterFontsForURL", "CTFontManagerRegisterGraphicsFont", "CTFontManagerUnregisterGraphicsFont")
def _register_font(L):
    L.ret(1)                                                 # (a font is known from the moment it is read, and stays)


@libc("CTFontManagerRegisterFontDescriptors", "CTFontManagerRegisterFontURLs", "CTFontManagerUnregisterFontURLs")
def _register_later(L):
    """(fonts, scope[, enabled], handler(errors, done) -> bool)"""
    from .foundation_collections import _items
    from .foundation_extras import url_path
    from .objc import call_block

    R, handler = _R(L), L.arg(2 if L.stub_kind.startswith("CTFontManagerUn") else 3)
    if L.stub_kind == "CTFontManagerRegisterFontURLs" and L.arg(0):
        for u in _items(R, L.arg(0)):
            fontfiles.register_file(R, url_path(R, u))
    if handler:
        call_block(R, handler, new_array(R, []), 1)


@libc("CTFontManagerCopyAvailableFontFamilyNames")
def _font_families(L):
    R = _R(L)
    from .appkit_fonts import families

    L.ret(new_array(R, [f if isinstance(f, int) else new_string(R, f) for f in families(R)]))


# ======================================================================= glyphs

def _units(L, ptr: int, n: int) -> Tuple[int, ...]:
    return struct.unpack(f"<{n}H", L.m.read(ptr, 2 * n)) if n and ptr else ()


def _characters(glyphs) -> List[str]:
    """The text of each glyph; the second half of a pair and glyph 0 have none."""
    out, i = [], 0
    while i < len(glyphs):
        g = glyphs[i]
        if 0xD800 <= g < 0xDC00 and i + 1 < len(glyphs) and 0xDC00 <= glyphs[i + 1] < 0xE000:
            out += [chr(0x10000 + ((g - 0xD800) << 10) + glyphs[i + 1] - 0xDC00), ""]
            i += 2
            continue
        out.append("" if g == 0 or 0xD800 <= g < 0xE000 else chr(g))
        i += 1
    return out


def _widths(R: Runtime, font: int, glyphs) -> List[float]:
    size, *face = font_of(R, font)
    # (a graphics font has size 1, and Windows measures in whole pixels: so it is measured large)
    scale = 256.0 if size < 4 else 1.0
    adv = styles(R).advances((size * scale, *face))
    return [adv[c] / scale if c else 0.0 for c in _characters(glyphs)]


@libc("CTFontGetGlyphsForCharacters")
def _glyphs(L):
    # (font, const UniChar *characters, CGGlyph *glyphs, CFIndex count) -> bool
    out, found = [], True
    units, own = _units(L, L.arg(1), L.arg(3)), font_face(_R(L), L.arg(0)).own
    if own is not None:                                      # one of the program's: what its file says
        chars = _characters(units)
        for i, u in enumerate(units):
            pair = 0xDC00 <= u < 0xE000
            there = own.has(ord(chars[i - 1 if pair and i else i] or "\0"))
            out.append(u if there else 0)
            found = found and there
        units = ()
    for u in units:
        # none (0) for controls and unassigned code points, as a real font has no glyph for them
        missing = not 0xD800 <= u < 0xE000 and unicodedata.category(chr(u)) in ("Cc", "Cn", "Co")
        out.append(0 if missing else u)
        found = found and not missing
    if L.arg(2) and out:
        L.m.write(L.arg(2), struct.pack(f"<{len(out)}H", *out))
    L.ret(1 if found else 0)


@libc("CTFontGetGlyphWithName")
def _glyph_named(L):
    name = py_str(_R(L), L.arg(1)) if L.arg(1) else ""
    L.ret(ord(name) if len(name) == 1 else 0)


@libc("CTFontGetAdvancesForGlyphs")
def _glyph_advances(L):
    # (font, orientation, const CGGlyph *glyphs, CGSize *advances, CFIndex count) -> double total
    widths = _widths(_R(L), L.arg(0), _units(L, L.arg(2), L.arg(4)))
    if L.arg(3) and widths:
        L.m.write(L.arg(3), b"".join(struct.pack("<2d", w, 0.0) for w in widths))
    _R(L).ret_d(sum(widths))


@libc("CGFontGetGlyphAdvances")
def _cgfont_advances(L):
    """(CGFont, const CGGlyph *, count, int *advances) -> bool, in the font's units (2048 to its size)"""
    widths = [2048.0 * w for w in _widths(_R(L), L.arg(0), _units(L, L.arg(1), L.arg(2)))]
    L.m.write(L.arg(3), struct.pack(f"<{len(widths)}i", *(round(w) for w in widths)))
    L.ret(1)


@libc("CTFontGetBoundingRectsForGlyphs", "CTFontGetOpticalBoundsForGlyphs")
def _glyph_rects(L):
    # (font, orientation, const CGGlyph *glyphs, CGRect *rects, CFIndex count) -> CGRect
    R = _R(L)
    s = font_of(R, L.arg(0))[0]
    widths = _widths(R, L.arg(0), _units(L, L.arg(2), L.arg(4)))
    if L.arg(3) and widths:
        L.m.write(L.arg(3), b"".join(struct.pack("<4d", 0.0, -DESCENT * s, w, (ASCENT + DESCENT) * s) for w in widths))
    R.ret_d(0.0, -DESCENT * s, max(widths, default=0.0), (ASCENT + DESCENT) * s)


@libc("CTFontCreatePathForGlyph")
def _glyph_path(L):
    L.ret(0)                                                 # outlines are the host's


def draw_glyphs(R: Runtime, c: ContextData, font, glyphs, positions) -> None:
    """Characters standing on points of user space, in the fill colour."""
    if c.painter is None:
        return
    m, (size, face) = c.full(), font
    size *= scale_of(m) * scale_of(c.gs.text_matrix)
    color = c.color(c.gs.fill)
    for s, at in zip(_characters(glyphs), positions):
        if s.strip():
            x, y = apply(m, *at)
            c.painter.text_on(x, y, s, size, face, color)


def _points(L, ptr: int, n: int):
    return [struct.unpack("<2d", L.m.read(ptr + 16 * i, 16)) for i in range(n)]


@libc("CTFontDrawGlyphs")
def _font_draw_glyphs(L):
    # (font, const CGGlyph *glyphs, const CGPoint *positions, size_t count, CGContextRef context)
    R = _R(L)
    c = cg._ctx(R, L.arg(4))
    if c is not None:
        tx, ty = c.gs.text_pos
        at = [(x + tx, y + ty) for x, y in _points(L, L.arg(2), L.arg(3))]
        draw_glyphs(R, c, font_of(R, L.arg(0)), _units(L, L.arg(1), L.arg(3)), at)


# --- the same, the CGContext way

@cg.on_context("CGContextSetFont")
def _cg_set_font(R, L, c):
    c.gs.font = (c.gs.font[0], font_of(R, L.arg(1))[1])


@cg.on_context("CGContextSetFontSize")
def _cg_set_font_size(R, L, c):
    c.gs.font = (R.d(0), c.gs.font[1])


@cg.on_context("CGContextSelectFont")
def _cg_select_font(R, L, c):
    c.gs.font = font_of(R, named_font(R, L.s(1).decode("utf-8", "replace"), R.d(0) or 12.0))


@cg.on_context("CGContextSetTextMatrix")
def _cg_set_text_matrix(R, L, c):
    c.gs.text_matrix = cg._read_matrix(R, L.arg(1))


@libc("CGContextGetTextMatrix")
def _cg_text_matrix(L):
    c = cg._ctx(_R(L), L.arg(0))
    cg._ret_matrix(_R(L), c.gs.text_matrix if c else cg.IDENTITY)


@cg.on_context("CGContextSetTextPosition")
def _cg_set_text_position(R, L, c):
    c.gs.text_pos = (R.d(0), R.d(1))


@libc("CGContextGetTextPosition")
def _cg_text_position(L):
    c = cg._ctx(_R(L), L.arg(0))
    _R(L).ret_d(*(c.gs.text_pos if c else (0.0, 0.0)))


def _show(R: Runtime, c: ContextData, glyphs, advances=None) -> None:
    """Glyphs one after the other from the text position, which moves along."""
    if advances is None:
        adv = styles(R).advances(c.gs.font)
        advances = [(adv[s] if s else 0.0, 0.0) for s in _characters(glyphs)]
    x, y = c.gs.text_pos
    at = []
    for dx, dy in advances:
        at.append((x, y))
        x, y = x + dx, y + dy
    draw_glyphs(R, c, c.gs.font, glyphs, at)
    c.gs.text_pos = (x, y)


@cg.on_context("CGContextShowGlyphsWithAdvances")
def _cg_show_advances(R, L, c):
    _show(R, c, _units(L, L.arg(1), L.arg(3)), _points(L, L.arg(2), L.arg(3)))


@cg.on_context("CGContextShowGlyphsAtPositions")
def _cg_show_positions(R, L, c):
    m = c.gs.text_matrix
    draw_glyphs(R, c, c.gs.font, _units(L, L.arg(1), L.arg(3)),
                [apply(m, *p) for p in _points(L, L.arg(2), L.arg(3))])


@cg.on_context("CGContextShowGlyphs", "CGContextShowGlyphsAtPoint")
def _cg_show(R, L, c):
    if L.stub_kind.endswith("Point"):
        c.gs.text_pos = (R.d(0), R.d(1))
    _show(R, c, _units(L, L.arg(1), L.arg(2)))


@cg.on_context("CGContextShowText", "CGContextShowTextAtPoint")
def _cg_show_text(R, L, c):
    if L.stub_kind.endswith("Point"):
        c.gs.text_pos = (R.d(0), R.d(1))
    text = L.m.read(L.arg(1), L.arg(2)).decode("mac_roman")
    _show(R, c, struct.unpack(f"<{len(text)}H", text.encode("utf-16-le")))


# ======================================================================= lines

class LineData:
    """Characters [start, end) of a text on one line, whatever separators are in them."""

    def __init__(self, R: Runtime, text: AttributedText, start: int = 0, end: Optional[int] = None):
        self.source, self.start = text, start
        self.end = len(text.text) if end is None else end
        self.text = text.slice(start, self.end)
        if any(c in self.text.text for c in "\n\r\u2028\u2029\x0b\x0c"):
            self.text.text = self.text.text.translate(dict.fromkeys(map(ord, "\n\r\u2028\u2029\x0b\x0c"), "\u200b"))
        self.layout = Layout(R, self.text, FAR)
        self.par, self.line = self.layout.line_at(0)

    @property
    def x0(self) -> float:
        return self.line.xs[0]

    @property
    def width(self) -> float:
        return self.line.xs[-1] - self.line.xs[0]

    @property
    def ascent(self) -> float:
        return max((st.font[0] * ASCENT + max(0.0, st.shift) for st in self._styles()), default=12.0 * ASCENT)

    @property
    def descent(self) -> float:
        return max((st.font[0] * DESCENT + max(0.0, -st.shift) for st in self._styles()), default=12.0 * DESCENT)

    def _styles(self):
        return [self.layout.styles.get(k) for a, b, k in self.text.runs if b > a]

    @property
    def trailing(self) -> float:
        """The width of the spaces at the end."""
        n = len(self.text.text.rstrip(" \t\u200b"))
        return self.line.xs[-1] - self.line.xs[n]

    # ---- string indexes
    def unit(self, i: int) -> int:
        """The string index of the line's character i."""
        return self.source.units(self.start + i)

    def character(self, unit: int) -> int:
        return max(0, min(len(self.text.text), self.source.index(max(0, unit)) - self.start))

    def offset(self, i: int) -> float:
        return self.line.xs[i] - self.x0

    def at(self, x: float) -> int:
        """The boundary between characters nearest to x."""
        xs, x = self.line.xs, x + self.x0
        i = bisect_left(xs, x)
        if i == 0:
            return 0
        if i >= len(xs):
            return len(xs) - 1
        return i if xs[i] - x < x - xs[i - 1] else bisect_left(xs, xs[i - 1])

    # ---- drawing
    def draw(self, R: Runtime, c: ContextData, start: int = 0, end: Optional[int] = None, x: float = 0.0,
             y: float = 0.0) -> None:
        """Characters [start, end), the line's beginning standing on a point of user space."""
        if c.painter is None:
            return
        m = c.full()
        px, py = apply(m, x, y)
        k = scale_of(m) * scale_of(c.gs.text_matrix)
        p = ScaledPainter(c.painter, k, px, py) if abs(k - 1) > 0.01 else c.painter
        px, py = (0.0, 0.0) if p is not c.painter else (px, py)
        for a, b, attrs in self.text.runs_in(start, len(self.text.text) if end is None else end):
            ink = c.gs.fill if attribute(R, attrs, "CTForegroundColorFromContext") else BLACK
            self.layout.draw(p, px - self.x0, py - self.par.y - self.line.y - self.line.baseline, a, b, c.color(ink))


def _line(R: Runtime, obj: int) -> Optional[LineData]:
    st = R.state.get(obj)
    return st if isinstance(st, LineData) else None


def new_line(R: Runtime, text: AttributedText, start: int = 0, end: Optional[int] = None) -> int:
    return _object(R, "__CTLine", LineData(R, text, start, end))


@libc("CTLineCreateWithAttributedString")
def _line_create(L):
    L.ret(new_line(_R(L), _atext(_R(L), L.arg(0)).copy()))


@libc("CTLineCreateTruncatedLine")
def _line_truncated(L):
    # (line, double width, CTLineTruncationType type, CTLineRef token): start, end or middle
    R = _R(L)
    line, token = _line(R, L.arg(0)), _line(R, L.arg(2))
    width, kind = R.d(0), L.arg(1) & 0xFFFFFFFF
    if line is None or line.width <= width:
        return L.ret(L.arg(0))
    n = len(line.text.text)
    dots = token.text if token else AttributedText("…", line.text.run_at(n - 1 if kind == 1 else 0)[2])
    room = width - LineData(R, dots).width
    if room < 0:
        return L.ret(0)
    head = {0: 0.0, 1: room}.get(kind, room / 2)
    a = max(0, bisect_right(line.line.xs, line.x0 + head) - 1) if kind else 0
    b = n if kind == 1 else bisect_left(line.line.xs, line.line.xs[-1] - (room - head))
    text = line.text.copy()
    text.replace(a, b, dots)
    L.ret(new_line(R, text))


@libc("CTLineCreateJustifiedLine")
def _line_justified(L):
    L.ret(L.arg(0))


@libc("CTLineDraw")
def _line_draw(L):
    R = _R(L)
    line, c = _line(R, L.arg(0)), cg._ctx(R, L.arg(1))
    if line and c:
        x, y = c.gs.text_pos
        line.draw(R, c, x=x, y=y)
        c.gs.text_pos = (x + line.width, y)


@libc("CTLineGetTypographicBounds")
def _line_bounds(L):
    line = _line(_R(L), L.arg(0))
    if line:
        for ptr, v in ((L.arg(1), line.ascent), (L.arg(2), line.descent), (L.arg(3), 0.0)):
            _double(L, ptr, v)
    _R(L).ret_d(line.width if line else 0.0)


@libc("CTLineGetImageBounds", "CTLineGetBoundsWithOptions")
def _line_box(L):
    line = _line(_R(L), L.arg(0))
    if line is None or L.stub_kind == "CTLineGetImageBounds" and not line.text.text.strip():
        return _R(L).ret_d(*cg.NULL_RECT)
    width = line.width - (line.trailing if L.stub_kind == "CTLineGetImageBounds" or L.arg(1) & 4 else 0.0)
    _R(L).ret_d(0.0, -line.descent, width, line.ascent + line.descent)


@libc("CTLineGetTrailingWhitespaceWidth")
def _line_trailing(L):
    line = _line(_R(L), L.arg(0))
    _R(L).ret_d(line.trailing if line else 0.0)


@libc("CTLineGetPenOffsetForFlush")
def _line_pen(L):
    R = _R(L)
    line = _line(R, L.arg(0))
    R.ret_d(max(0.0, (R.d(1) - (line.width - line.trailing)) * max(0.0, min(1.0, R.d(0)))) if line else 0.0)


@libc("CTLineGetGlyphCount")
def _line_glyphs(L):
    line = _line(_R(L), L.arg(0))
    L.ret(line.unit(len(line.text.text)) - line.unit(0) if line else 0)


def _ret_range(R: Runtime, start: int, length: int) -> None:
    R.m.set_x(0, start)
    R.m.set_x(1, length)


@libc("CTLineGetStringRange")
def _line_range(L):
    line = _line(_R(L), L.arg(0))
    first = line.unit(0) if line else 0
    _ret_range(_R(L), first, line.unit(len(line.text.text)) - first if line else 0)


@libc("CTLineGetOffsetForStringIndex")
def _line_offset(L):
    # (line, CFIndex index, CGFloat *secondary) -> CGFloat
    line = _line(_R(L), L.arg(0))
    x = line.offset(line.character(L.iarg(1))) if line else 0.0
    _double(L, L.arg(2), x)
    _R(L).ret_d(x)


@libc("CTLineGetStringIndexForPosition")
def _line_index(L):
    line = _line(_R(L), L.arg(0))
    L.ret(line.unit(line.at(_R(L).d(0))) if line else -1)


@libc("CTLineEnumerateCaretOffsets")
def _line_carets(L):
    # ^(double offset, CFIndex index, bool leadingEdge, bool *stop)
    R = _R(L)
    line = _line(R, L.arg(0))
    if line is None:
        return
    stop = L.malloc_(8)
    L.m.write(stop, bytes(8))
    for i in range(len(line.text.text)):
        for edge in (1, 0):
            call_block(R, L.arg(1), line.unit(i), edge, stop, fargs=(line.offset(i if edge else i + 1),))
            if L.m.read(stop, 1) != b"\0":
                return L.free_(stop)
    L.free_(stop)


# ======================================================================= runs

class RunData:
    """Characters [start, end) of a line, with one set of attributes."""

    def __init__(self, line: LineData, start: int, end: int, attrs: int):
        self.line, self.start, self.end, self.attrs = line, start, end, attrs
        # each glyph (a UTF-16 unit): (its number, character it belongs to, whether it is that one's first)
        self.glyphs: List[Tuple[int, int, bool]] = []
        for i in range(start, end):
            units = line.text.text[i].encode("utf-16-le", "surrogatepass")
            self.glyphs += [(u, i, k == 0) for k, u in enumerate(struct.unpack(f"<{len(units) // 2}H", units))]

    def part(self, L, first: int) -> List[Tuple[int, int, bool]]:
        """The glyphs of a CFRange argument; an empty one means all from its location."""
        at, n = L.arg(first), L.arg(first + 1)
        return self.glyphs[at:at + n if n else None]

    def position(self, g) -> float:
        return self.line.offset(g[1] if g[2] else g[1] + 1)

    def advance(self, g) -> float:
        return self.line.offset(g[1] + 1) - self.line.offset(g[1]) if g[2] else 0.0


def _run(L) -> Optional[RunData]:
    st = _R(L).state.get(L.arg(0))
    return st if isinstance(st, RunData) else None


@libc("CTLineGetGlyphRuns")
def _line_runs(L):
    R = _R(L)
    line = _line(R, L.arg(0))
    if line and not hasattr(line, "runs"):
        line.runs = new_array(R, [_object(R, "__CTRun", RunData(line, a, b, k)) for a, b, k in line.text.runs if b > a])
    L.ret(line.runs if line else 0)


@libc("CTRunGetGlyphCount")
def _run_count(L):
    r = _run(L)
    L.ret(len(r.glyphs) if r else 0)


@libc("CTRunGetAttributes")
def _run_attributes(L):
    r = _run(L)
    L.ret((r.attrs or new_dictionary(_R(L), [])) if r else 0)


@libc("CTRunGetStatus")
def _run_status(L):
    L.ret(0)


@libc("CTRunGetStringRange")
def _run_range(L):
    r = _run(L)
    first = r.line.unit(r.start) if r else 0
    _ret_range(_R(L), first, r.line.unit(r.end) - first if r else 0)


@libc("CTRunGetTextMatrix")
def _run_matrix(L):
    cg._ret_matrix(_R(L), cg.IDENTITY)


_RUN_DATA = {"Glyphs": lambda r, g: struct.pack("<H", g[0]),
             "Positions": lambda r, g: struct.pack("<2d", r.position(g), 0.0),
             "Advances": lambda r, g: struct.pack("<2d", r.advance(g), 0.0),
             "StringIndices": lambda r, g: struct.pack("<q", r.line.unit(g[1]) + (0 if g[2] else 1))}


@libc(*(f"CTRunGet{k}" for k in _RUN_DATA))
def _run_copy(L):
    r, pack = _run(L), _RUN_DATA[L.stub_kind[8:]]            # (run, CFRange, buffer)
    if r and L.arg(3):
        L.m.write(L.arg(3), b"".join(pack(r, g) for g in r.part(L, 1)))


@libc(*(f"CTRunGet{k}Ptr" for k in _RUN_DATA))
def _run_pointer(L):
    L.ret(0)                                                 # allowed: the program copies them instead


@libc("CTRunGetTypographicBounds")
def _run_bounds(L):
    # (run, CFRange, CGFloat *ascent, *descent, *leading) -> double width
    r = _run(L)
    if r is None:
        return _R(L).ret_d(0.0)
    st = r.line.layout.styles.get(r.attrs)
    for ptr, v in ((L.arg(3), st.font[0] * ASCENT), (L.arg(4), st.font[0] * DESCENT), (L.arg(5), 0.0)):
        _double(L, ptr, v)
    _R(L).ret_d(sum(r.advance(g) for g in r.part(L, 1)))


@libc("CTRunGetImageBounds")
def _run_box(L):
    r = _run(L)                                              # (run, context, CFRange)
    part = r.part(L, 2) if r else []
    if not part:
        return _R(L).ret_d(*cg.NULL_RECT)
    size = r.line.layout.styles.get(r.attrs).font[0]
    _R(L).ret_d(r.position(part[0]), -DESCENT * size, sum(r.advance(g) for g in part), (ASCENT + DESCENT) * size)


@libc("CTRunDraw")
def _run_draw(L):
    r, c = _run(L), cg._ctx(_R(L), L.arg(1))                 # (run, context, CFRange)
    part = r.part(L, 2) if r else []
    if part and c:
        r.line.draw(_R(L), c, part[0][1], part[-1][1] + 1, *c.gs.text_pos)


# ======================================================================= breaking text into lines

def _break_at(R: Runtime, a: AttributedText, start: int, width: float, by_character: bool = False) -> int:
    """Where the line that begins at a character ends."""
    text = a.text
    end = min(len(text), start + 4000)
    for i in range(start, end):
        if text[i] in "\n\u2028\u2029\x0b\x0c" or text[i] == "\r" and text[i + 1:i + 2] != "\n":
            end = i + 1
            break
    piece = a.slice(start, end)
    lay = Layout(R, piece, FAR)
    adv: List[float] = []
    for s, e, k in piece.runs:
        st = lay.styles.get(k)
        adv += [(st.attachment[1] if st.attachment and c == "\ufffc" else st.advances[c]) + (st.kern if st.advances[c]
                else 0.0) for c in piece.text[s:e]]
    style = ParagraphStyle()
    style.tabs = lay.styles.get(piece.runs[0][2]).paragraph.tabs if piece.runs else None
    style.mode = 1 if by_character else 0
    return start + lay._break(piece.text, adv, style, max(1.0, width))[0].end


@libc("CTTypesetterCreateWithAttributedString", "CTTypesetterCreateWithAttributedStringAndOptions",
      "CTFramesetterCreateWithAttributedString")
def _setter_create(L):
    R = _R(L)
    cls = "__CTFramesetter" if "Frame" in L.stub_kind else "__CTTypesetter"
    L.ret(_object(R, cls, _atext(R, L.arg(0)).copy()))


@libc("CTFramesetterGetTypesetter")
def _framesetter_typesetter(L):
    L.ret(_object(_R(L), "__CTTypesetter", _R(L).state.get(L.arg(0))))


@libc("CTFramesetterCreateWithTypesetter")
def _framesetter_from(L):
    L.ret(_object(_R(L), "__CTFramesetter", _R(L).state.get(L.arg(0))))


def _characters_of(L, a: AttributedText, first: int) -> Tuple[int, int]:
    """A CFRange argument as characters; an empty one goes to the end."""
    at, n = L.arg(first), L.arg(first + 1)
    return a.index(at), a.index(at + n) if n else len(a.text)


@libc("CTTypesetterCreateLine", "CTTypesetterCreateLineWithOffset")
def _typesetter_line(L):
    a = _R(L).state.get(L.arg(0))
    L.ret(new_line(_R(L), a, *_characters_of(L, a, 1)) if isinstance(a, AttributedText) else 0)


@libc("CTTypesetterSuggestLineBreak", "CTTypesetterSuggestLineBreakWithOffset", "CTTypesetterSuggestClusterBreak",
      "CTTypesetterSuggestClusterBreakWithOffset")
def _typesetter_break(L):
    # (typesetter, CFIndex start, double width) -> how many
    a = _R(L).state.get(L.arg(0))
    if not isinstance(a, AttributedText):
        return L.ret(0)
    start = a.index(L.arg(1))
    if start >= len(a.text):
        return L.ret(0)
    L.ret(a.units(_break_at(_R(L), a, start, _R(L).d(0), "Cluster" in L.stub_kind)) - L.arg(1))


# ======================================================================= frames

class FrameData:
    """Text laid out in a path's bounding box from the top; what does not fit is left out."""

    def __init__(self, R: Runtime, text: AttributedText, start: int, end: int, path: int, box, attrs: int = 0):
        self.source, self.start, self.path, self.box, self.attrs = text, start, path, box, attrs
        self.text = text.slice(start, end)
        self.layout = Layout(R, self.text, box[2] + 0.01)
        self.lines = []                                      # (paragraph, line, baseline from the top)
        if self.text.text:
            for par, ln in self.layout.lines(0, len(self.text.text)):
                if par.y + ln.y + ln.height - ln.gap > box[3] + 0.5:
                    break
                self.lines.append((par, ln, par.y + ln.y + ln.baseline))
        self.shown = self.lines[-1][0].start + self.lines[-1][1].end if self.lines else 0
        self.objects = 0


def _frame(L) -> Optional[FrameData]:
    st = _R(L).state.get(L.arg(0))
    return st if isinstance(st, FrameData) else None


@libc("CTFramesetterCreateFrame")
def _frame_create(L):
    # (framesetter, CFRange, CGPathRef, CFDictionaryRef)
    R = _R(L)
    a, path = R.state.get(L.arg(0)), cg._pathdata(R, L.arg(3))
    if not isinstance(a, AttributedText):
        return L.ret(0)
    box = (path.bounds() if path else None) or (0.0, 0.0, 0.0, 0.0)
    L.ret(_object(R, "__CTFrame", FrameData(R, a, *_characters_of(L, a, 1), L.arg(3), box, L.arg(4))))


@libc("CTFrameDraw")
def _frame_draw(L):
    R = _R(L)
    f, c = _frame(L), cg._ctx(R, L.arg(1))
    if not f or not c or c.painter is None or not f.lines:
        return
    m, (x, y, _w, h) = c.full(), f.box
    px, py = apply(m, x, y + h)
    k = scale_of(m)
    p = ScaledPainter(c.painter, k, px, py) if abs(k - 1) > 0.01 else c.painter
    px, py = (0.0, 0.0) if p is not c.painter else (px, py)
    for a, b, attrs in f.text.runs_in(0, f.shown):
        ink = c.gs.fill if attribute(R, attrs, "CTForegroundColorFromContext") else BLACK
        f.layout.draw(p, px, py, a, b, c.color(ink))


@libc("CTFrameGetLines")
def _frame_lines(L):
    f, R = _frame(L), _R(L)
    if f and not f.objects:
        f.objects = new_array(R, [new_line(R, f.source, f.start + p.start + ln.start, f.start + p.start + ln.end)
                                  for p, ln, _b in f.lines])
    L.ret(f.objects if f else 0)


@libc("CTFrameGetLineOrigins")
def _frame_origins(L):
    f = _frame(L)                                            # (frame, CFRange, CGPoint *)
    if f:
        at, n = L.arg(1), L.arg(2)
        L.m.write(L.arg(3), b"".join(struct.pack("<2d", ln.x, f.box[3] - base)
                                     for _p, ln, base in f.lines[at:at + n if n else None]))


@libc("CTFrameGetStringRange", "CTFrameGetVisibleStringRange")
def _frame_range(L):
    f = _frame(L)
    if not f:
        return _ret_range(_R(L), 0, 0)
    first = f.source.units(f.start)
    _ret_range(_R(L), first, f.source.units(f.start + (f.shown if "Visible" in L.stub_kind else len(f.text.text))) - first)


@libc("CTFrameGetPath", "CTFrameGetFrameAttributes")
def _frame_get(L):
    f = _frame(L)
    L.ret((f.path if L.stub_kind.endswith("Path") else f.attrs) if f else 0)


@libc("CTFramesetterSuggestFrameSizeWithConstraints")
def _suggest_size(L):
    # (framesetter, CFRange, attributes, CGSize constraints, CFRange *fits)
    R = _R(L)
    a = R.state.get(L.arg(0))
    if not isinstance(a, AttributedText):
        return R.ret_d(0.0, 0.0)
    start, end = _characters_of(L, a, 1)
    width, height = (v if 0 < v < FAR else FAR for v in (R.d(0), R.d(1)))
    f = FrameData(R, a, start, end, 0, (0.0, 0.0, width, height))
    if L.arg(4):
        first = a.units(start)
        L.m.write(L.arg(4), struct.pack("<qq", first, a.units(start + f.shown) - first))
    if not f.lines:
        return R.ret_d(0.0, 0.0)
    par, ln, _b = f.lines[-1]
    R.ret_d(math.ceil(max(k.x + k.width for _p, k, _b in f.lines)), par.y + ln.y + ln.height - ln.gap)


# ======================================================================= paragraph styles and tabs

# CTParagraphStyleSpecifier -> (key of an NSParagraphStyle, struct format)
_SPECIFIERS = {0: ("alignment", "B"), 1: ("firstLineHeadIndent", "d"), 2: ("headIndent", "d"), 3: ("tailIndent", "d"),
               4: ("tabStops", "Q"), 5: ("defaultTabInterval", "d"), 6: ("lineBreakMode", "B"),
               7: ("lineHeightMultiple", "d"), 8: ("maximumLineHeight", "d"), 9: ("minimumLineHeight", "d"),
               10: ("lineSpacing", "d"), 11: ("paragraphSpacing", "d"), 12: ("paragraphSpacingBefore", "d"),
               13: ("baseWritingDirection", "b"), 14: ("maximumLineSpacing", "d"), 15: ("minimumLineSpacing", "d"),
               16: ("lineSpacing", "d")}
_ALIGN = {1: 2, 2: 1}                                        # CoreText: right 1, center 2; AppKit the other way round


@libc("CTParagraphStyleCreate")
def _style_create(L):
    # (const CTParagraphStyleSetting {uint32 spec; size_t size; const void *value} *settings, size_t count)
    R = _R(L)
    bag = {}
    for i in range(L.arg(1) if L.arg(0) else 0):
        spec, size, value = struct.unpack("<QQQ", L.m.read(L.arg(0) + 24 * i, 24))
        key, fmt = _SPECIFIERS.get(spec & 0xFFFFFFFF, ("", ""))
        if not key or not value or size < struct.calcsize(fmt):
            continue
        v = struct.unpack("<" + fmt, L.m.read(value, struct.calcsize(fmt)))[0]
        if key == "alignment":
            v = _ALIGN.get(v, v)
        bag[key] = (0, v) if fmt == "d" else (v, 0.0)
    obj = R.alloc(R.host("NSParagraphStyle"))
    R.state[("props", obj)] = bag
    L.ret(obj)


@libc("CTParagraphStyleCreateCopy")
def _style_copy(L):
    R = _R(L)
    obj = R.alloc(R.host("NSParagraphStyle"))
    R.state[("props", obj)] = dict(R.state.get(("props", L.arg(0)), {}))
    L.ret(obj)


@libc("CTParagraphStyleGetValueForSpecifier")
def _style_value(L):
    # (style, specifier, size_t size, void *buffer) -> bool
    key, fmt = _SPECIFIERS.get(L.arg(1) & 0xFFFFFFFF, ("", ""))
    if not key or not L.arg(3) or L.arg(2) < struct.calcsize(fmt):
        return L.ret(0)
    v = _R(L).state.get(("props", L.arg(0)), {}).get(key, (4 if key == "alignment" else 0, 0.0))
    v = v[1] if fmt == "d" else _ALIGN.get(v[0], v[0]) if key == "alignment" else v[0]
    L.m.write(L.arg(3), struct.pack("<" + fmt, v))
    L.ret(1)


@libc("CTTextTabCreate")
def _tab_create(L):
    # (CTTextAlignment alignment, double location, CFDictionaryRef options)
    R = _R(L)
    obj, align = R.alloc(R.host("NSTextTab")), L.arg(0) & 0xFF
    R.state[("tab", obj)] = (R.d(0), _ALIGN.get(align, align), L.arg(1))
    L.ret(obj)


@libc("CTTextTabGetLocation")
def _tab_location(L):
    _R(L).ret_d(_R(L).state.get(("tab", L.arg(0)), (0.0,))[0])


@libc("CTTextTabGetAlignment")
def _tab_alignment(L):
    align = _R(L).state.get(("tab", L.arg(0)), (0.0, 0))[1]
    L.ret(_ALIGN.get(align, align))


_TYPE_IDS = {"CTLineGetTypeID": 1100, "CTFontGetTypeID": 1101, "CTFrameGetTypeID": 1102, "CTFramesetterGetTypeID": 1103,
             "CTRunGetTypeID": 1106, "CTTypesetterGetTypeID": 1107, "CTFontDescriptorGetTypeID": 1108,
             "CTParagraphStyleGetTypeID": 1109, "CTTextTabGetTypeID": 1110, "CGFontGetTypeID": 1111}


@libc(*_TYPE_IDS)
def _type_ids(L):
    L.ret(_TYPE_IDS[L.stub_kind])


for _sym, _text in (("_kCTFontAttributeName", "NSFont"), ("_kCTForegroundColorAttributeName", "CTForegroundColor"),
                    ("_kCTForegroundColorFromContextAttributeName", "CTForegroundColorFromContext"),
                    ("_kCTParagraphStyleAttributeName", "NSParagraphStyle"), ("_kCTKernAttributeName", "NSKern"),
                    ("_kCTLigatureAttributeName", "NSLigature"), ("_kCTUnderlineStyleAttributeName", "NSUnderline"),
                    ("_kCTUnderlineColorAttributeName", "NSUnderlineColor"),
                    ("_kCTStrokeWidthAttributeName", "NSStrokeWidth"), ("_kCTStrokeColorAttributeName", "NSStrokeColor"),
                    ("_kCTSuperscriptAttributeName", "NSSuperScript"), ("_kCTVerticalFormsAttributeName", "CTVerticalForms"),
                    ("_kCTBaselineOffsetAttributeName", "NSBaselineOffset"),
                    ("_kCTBackgroundColorAttributeName", "NSBackgroundColor"), ("_kCTRunDelegateAttributeName", "CTRunDelegate"),
                    ("_kCTFrameProgressionAttributeName", "CTFrameProgression"),
                    ("_kCTTabColumnTerminatorsAttributeName", "NSTabColumnTerminatorsAttributeName")):
    data_provider(_sym)(lambda R, t=_text: cg._string_cell(R, t))

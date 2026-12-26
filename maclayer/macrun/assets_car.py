"""Reader for compiled asset catalogs (Assets.car).

An Assets.car file is a BOMStore ("bill of materials" container) holding a few named blocks and B+trees:

    CARHEADER       'CTAR' header (versions, rendition count)
    KEYFORMAT       'kfmt': which attribute each 16-bit slot of a rendition key holds
    FACETKEYS       tree: asset name -> attribute list (element, part, identifier, ...)
    APPEARANCEKEYS  tree: appearance name (NSAppearanceNameDarkAqua, ...) -> appearance id
    RENDITIONS      tree: rendition key -> CSI rendition ('CTSI' header, TLVs, payload)

BOM structures are big-endian; everything CoreUI writes inside them is little-endian. Bitmap payloads are 'CELM'
(MLEC) wrappers around raw, RLE, gzip, LZVN, LZFSE, palette, "deepmap" or "deepmap2" pixel data, optionally split into
'KCBC' row chunks;
small images are usually packed into shared atlases ("ZZZZPackedAsset-...") that other renditions reference with an
'INLK' internal link. Format knowledge comes from public reverse-engineering write-ups (notably Timac's "Reverse
engineering the .car file format") plus analysis of real catalogs; the deepmaps were worked out from sample data.

Pure Python; Pillow is only imported (lazily) to decode embedded JPEG/HEIF renditions. Malformed input raises
ValueError.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple, Union

from . import lzfse

__all__ = ['AssetCatalog', 'Rendition', 'BOMStore', 'CARError', 'decode_deepmap', 'decode_deepmap2', 'encode_png']


class CARError(ValueError):
    """Raised for malformed BOM / asset catalog data."""


# --------------------------------------------------------------------------------------------------------------------
# BOMStore container

class BOMStore:
    """A parsed BOMStore file: numbered blocks, named variables and B+trees."""

    MAX_TREE_NODES = 1 << 20

    def __init__(self, data: bytes):
        self.data = bytes(data)
        d = self.data
        if len(d) < 32 or d[:8] != b'BOMStore':
            raise CARError('not a BOMStore file')
        _version, _nblocks, index_off, index_len, vars_off, vars_len = struct.unpack_from('>6I', d, 8)
        if index_off + 4 > len(d) or vars_off + 4 > len(d):
            raise CARError('BOM: index/vars outside file')
        count = struct.unpack_from('>I', d, index_off)[0]
        if index_off + 4 + 8 * count > len(d):
            raise CARError('BOM: block table truncated')
        self.blocks: List[Tuple[int, int]] = [struct.unpack_from('>II', d, index_off + 4 + 8 * i) for i in range(count)]
        self.vars: Dict[str, int] = {}
        nvars = struct.unpack_from('>I', d, vars_off)[0]
        p = vars_off + 4
        for _ in range(nvars):
            if p + 5 > len(d):
                raise CARError('BOM: vars table truncated')
            idx, nlen = struct.unpack_from('>IB', d, p)
            if p + 5 + nlen > len(d):
                raise CARError('BOM: vars table truncated')
            self.vars[d[p + 5:p + 5 + nlen].decode('utf-8', 'replace')] = idx
            p += 5 + nlen

    def block(self, index: int) -> bytes:
        if not 0 <= index < len(self.blocks):
            raise CARError(f'BOM: block index {index} out of range')
        off, length = self.blocks[index]
        if off + length > len(self.data):
            raise CARError(f'BOM: block {index} extends past end of file')
        return self.data[off:off + length]

    def named_block(self, name: str) -> Optional[bytes]:
        idx = self.vars.get(name)
        return None if idx is None else self.block(idx)

    def tree(self, name: str) -> List[Tuple[bytes, bytes]]:
        """All (key, value) pairs of the named B+tree, in key order."""
        return list(self.iter_tree(name))

    def iter_tree(self, name: str) -> Iterator[Tuple[bytes, bytes]]:
        header = self.named_block(name)
        if header is None:
            return
        if len(header) < 21 or header[:4] != b'tree':
            raise CARError(f'BOM: {name} is not a tree')
        node_idx = struct.unpack_from('>I', header, 8)[0]
        seen = set()
        node = self._node(node_idx, seen)
        while not struct.unpack_from('>H', node, 0)[0]:  # descend to the leftmost leaf
            if struct.unpack_from('>H', node, 2)[0] == 0:
                return
            node = self._node(struct.unpack_from('>I', node, 12)[0], seen)
        while True:
            _is_leaf, count, forward, _backward = struct.unpack_from('>HHII', node, 0)
            if 12 + 8 * count > len(node):
                raise CARError('BOM: tree node truncated')
            for i in range(count):
                value_idx, key_idx = struct.unpack_from('>II', node, 12 + 8 * i)
                yield self.block(key_idx), self.block(value_idx)
            if not forward:
                break
            node = self._node(forward, seen)

    def _node(self, idx: int, seen: set) -> bytes:
        if idx in seen or len(seen) > self.MAX_TREE_NODES:
            raise CARError('BOM: cycle in tree')
        seen.add(idx)
        node = self.block(idx)
        if len(node) < 12:
            raise CARError('BOM: tree node truncated')
        return node


# --------------------------------------------------------------------------------------------------------------------
# Constants

ATTR_NAMES = {
    0: 'look', 1: 'element', 2: 'part', 3: 'size', 4: 'direction', 5: 'placeholder', 6: 'value', 7: 'appearance',
    8: 'dimension1', 9: 'dimension2', 10: 'state', 11: 'layer', 12: 'scale', 13: 'localization',
    14: 'presentation_state', 15: 'idiom', 16: 'subtype', 17: 'identifier', 18: 'previous_value',
    19: 'previous_state', 20: 'size_class_horizontal', 21: 'size_class_vertical', 22: 'memory_class',
    23: 'graphics_class', 24: 'display_gamut', 25: 'deployment_target', 26: 'glyph_weight', 27: 'glyph_size',
}
ATTR_APPEARANCE, ATTR_DIM1, ATTR_DIM2, ATTR_SCALE, ATTR_IDIOM, ATTR_IDENTIFIER = 7, 8, 9, 12, 15, 17
ATTR_ELEMENT, ATTR_PART, ATTR_GAMUT = 1, 2, 24

LAYOUT_VECTOR = 9
LAYOUT_DATA = 1000
LAYOUT_EXTERNAL_LINK = 1001
LAYOUT_INTERNAL_LINK = 1003
LAYOUT_PACKED_IMAGE = 1004
LAYOUT_NAME_LIST = 1005
LAYOUT_TEXTURE = 1007
LAYOUT_TEXTURE_IMAGE = 1008
LAYOUT_COLOR = 1009
LAYOUT_MULTISIZE = 1010
LAYOUT_GRADIENT = 1021

TLV_SLICES = 1001
TLV_METRICS = 1003
TLV_COMPOSITION = 1004
TLV_UTI = 1005
TLV_EXIF_ORIENTATION = 1006
TLV_BYTES_PER_ROW = 1007
TLV_INTERNAL_LINK = 1010

COMPRESSION_NAMES = {
    0: 'uncompressed', 1: 'rle', 2: 'zip', 3: 'lzvn', 4: 'lzfse', 5: 'jpeg-lzfse', 6: 'blurred', 7: 'astc',
    8: 'palette-img', 9: 'hevc', 10: 'deepmap-lzfse', 11: 'deepmap2',
}

_BYTES_PER_PIXEL = {'ARGB': 4, 'GA8 ': 2}
_APPEARANCE_ALIASES = {
    'any': 'NSAppearanceNameSystem', 'system': 'NSAppearanceNameSystem', 'light': 'NSAppearanceNameAqua',
    'aqua': 'NSAppearanceNameAqua', 'dark': 'NSAppearanceNameDarkAqua', 'darkaqua': 'NSAppearanceNameDarkAqua',
}
_IMAGE_KINDS = ('bitmap', 'pdf', 'svg')


def _fourcc(raw: bytes) -> str:
    """CoreUI stores four-character codes as little-endian integers: b'BGRA' on disk is 'ARGB'."""
    return raw[::-1].decode('latin-1')


# --------------------------------------------------------------------------------------------------------------------
# Pixel helpers

RGBAImage = Tuple[int, int, bytes]


def _unpremultiply_rgba(px: bytearray) -> bytearray:
    """Un-premultiply RGBA pixels in place (only pixels with 0 < alpha < 255 need work)."""
    alpha = bytes(px[3::4])
    partial = alpha.translate(bytes([0] + [1] * 254 + [0]))
    if 1 not in partial:
        if 0 in alpha:  # fully transparent pixels: normalise colour to 0
            _zero_transparent(px, alpha)
        return px
    tables: Dict[int, bytes] = {}
    i = partial.find(1)
    while i >= 0:
        a = alpha[i]
        t = tables.get(a)
        if t is None:
            t = tables[a] = bytes(min(255, (c * 255 + a // 2) // a) for c in range(256))
        j = 4 * i
        px[j] = t[px[j]]
        px[j + 1] = t[px[j + 1]]
        px[j + 2] = t[px[j + 2]]
        i = partial.find(1, i + 1)
    if 0 in alpha:
        _zero_transparent(px, alpha)
    return px


def _zero_transparent(px: bytearray, alpha: bytes) -> None:
    i = alpha.find(0)
    while i >= 0:
        px[4 * i:4 * i + 3] = b'\0\0\0'
        i = alpha.find(0, i + 1)


def _bgra_to_rgba(w: int, h: int, data: bytes, stride: int, premultiplied: bool = True) -> RGBAImage:
    """Tightly packed straight-alpha RGBA from premultiplied BGRA rows with the given stride."""
    row = 4 * w
    if stride != row:
        data = b''.join(data[y * stride:y * stride + row] for y in range(h))
    else:
        data = data[:row * h]
    if len(data) < row * h:
        raise CARError('bitmap data shorter than its dimensions')
    px = bytearray(len(data))
    px[0::4] = data[2::4]
    px[1::4] = data[1::4]
    px[2::4] = data[0::4]
    px[3::4] = data[3::4]
    if premultiplied:
        _unpremultiply_rgba(px)
    return w, h, bytes(px)


def _ga_to_rgba(w: int, h: int, data: bytes, stride: int, premultiplied: bool = True) -> RGBAImage:
    """Straight-alpha RGBA from premultiplied (gray, alpha) byte pairs."""
    row = 2 * w
    if stride != row:
        data = b''.join(data[y * stride:y * stride + row] for y in range(h))
    else:
        data = data[:row * h]
    if len(data) < row * h:
        raise CARError('bitmap data shorter than its dimensions')
    g = data[0::2]
    px = bytearray(4 * w * h)
    px[0::4] = g
    px[1::4] = g
    px[2::4] = g
    px[3::4] = data[1::2]
    if premultiplied:
        _unpremultiply_rgba(px)
    return w, h, bytes(px)


def crop_rgba(img: RGBAImage, x: int, y: int, w: int, h: int) -> RGBAImage:
    """Crop an RGBA image (rows top to bottom); the rectangle must lie inside the image."""
    iw, ih, data = img
    if x < 0 or y < 0 or w < 0 or h < 0 or x + w > iw or y + h > ih:
        raise CARError(f'crop rectangle {(x, y, w, h)} outside {iw}x{ih} image')
    row = 4 * iw
    return w, h, b''.join(data[(y + r) * row + 4 * x:(y + r) * row + 4 * (x + w)] for r in range(h))


def encode_png(img: RGBAImage) -> bytes:
    """Encode an RGBA image as PNG (stdlib only)."""
    w, h, data = img
    row = 4 * w
    raw = b''.join(b'\0' + data[y * row:(y + 1) * row] for y in range(h))

    def chunk(tag: bytes, body: bytes) -> bytes:
        return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', zlib.crc32(tag + body) & 0xffffffff)

    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


# --------------------------------------------------------------------------------------------------------------------
# Decompression

def _decompress_lz(payload: bytes, expected: Optional[int] = None) -> bytes:
    """LZFSE stream (starts with a 'bvx' block magic) or a bare LZVN stream."""
    try:
        if payload[:3] == b'bvx':
            return lzfse.decompress(payload, max_size=expected)
        return lzfse.lzvn_decompress(payload, expected)
    except lzfse.LZFSEError as e:
        raise CARError(str(e)) from None


def _decode_rle(data: bytes, bpp: int, width: int, height: int) -> bytes:
    """CoreUI RLE: u32 kind, u32 width, u32 height, u32 row offsets[height], then per row a list of runs.

    A run header with the high bit set repeats the following pixel (low 31 bits) times; otherwise that many literal
    pixels follow.
    """
    if len(data) < 12:
        raise CARError('RLE: truncated header')
    _kind, w, h = struct.unpack_from('<III', data, 0)
    if w != width or h != height or 12 + 4 * h > len(data):
        raise CARError('RLE: header does not match the rendition size')
    offsets = struct.unpack_from(f'<{h}I', data, 12)
    out = bytearray()
    row_bytes = bpp * w
    for y in range(h):
        p = offsets[y]
        row = bytearray()
        while len(row) < row_bytes:
            if p + 4 > len(data):
                raise CARError('RLE: truncated row')
            n = struct.unpack_from('<I', data, p)[0]
            p += 4
            count = n & 0x7fffffff
            if count == 0 or len(row) + count * bpp > row_bytes:
                raise CARError('RLE: bad run length')
            if n & 0x80000000:
                pixel = data[p:p + bpp]
                p += bpp
                row += pixel * count
            else:
                row += data[p:p + count * bpp]
                p += count * bpp
            if p > len(data):
                raise CARError('RLE: truncated run')
        out += row
    return bytes(out)


def _decompress_pixels(comp: int, payload: bytes, expected: int, bpp: int, width: int, rows: int) -> Optional[bytes]:
    """Decompress one MLEC payload (or KCBC chunk). Returns None for unsupported compression types."""
    if comp == 0:
        return payload
    if comp == 1:
        return _decode_rle(payload, bpp, width, rows)
    if comp == 2:
        try:
            d = zlib.decompressobj(47)  # zlib or gzip header, auto-detected
            out = d.decompress(payload, expected + 1 if expected else 0)
        except zlib.error as e:
            raise CARError(f'zip: {e}') from None
        return out
    if comp in (3, 4):
        return _decompress_lz(payload, expected or None)
    if comp == 8:
        return _decode_palette(_decompress_lz(payload), width, rows, bpp)
    if comp == 10:
        return decode_deepmap(payload, width, rows, bpp)
    return None


# --------------------------------------------------------------------------------------------------------------------
# deepmap2

def _sm_decode(hi: bytes, lo: bytes) -> List[int]:
    """Residuals are 16-bit (hi and lo bytes in separate planes), sign in bit 0, magnitude in the rest."""
    out = []
    for h, l in zip(hi, lo):
        v = (h << 8) | l
        out.append(-(v >> 1) if v & 1 else v >> 1)
    return out


def _deepmap2_unfilter(modes: bytes, residual_hi: bytes, residual_lo: bytes, w: int, h: int, nch: int) -> List[List[int]]:
    """Undo the per-row prediction of deepmap2 colour planes. Returns per row a flat list of w*nch values."""
    rows: List[List[int]] = []
    prev = [0] * (w * nch)
    zero_row = bytes(w * nch)
    rowlen = w * nch
    for y in range(h):
        mode = modes[y]
        hi = residual_hi[y * rowlen:(y + 1) * rowlen]
        lo = residual_lo[y * rowlen:(y + 1) * rowlen]
        if hi == zero_row and lo == zero_row and mode in (0, 2, 3):
            cur = prev[:] if mode == 3 else [0] * rowlen
            rows.append(cur)
            prev = cur
            continue
        d = _sm_decode(hi, lo)
        if mode == 0:
            cur = d
        elif mode == 3:  # up
            cur = [a + b for a, b in zip(prev, d)]
        elif mode == 2:  # left
            cur = d[:]
            for i in range(nch, rowlen):
                cur[i] += cur[i - nch]
        elif mode == 4:  # average of left and up, rounded up; for the first pixel: up
            cur = [a + b for a, b in zip(prev, d)]
            for i in range(nch, rowlen):
                cur[i] = ((cur[i - nch] + prev[i] + 1) >> 1) + d[i]
        elif mode == 1:  # select left or up for the whole pixel, by the first channel (brightness) alone
            cur = [0] * rowlen
            for c in range(nch):
                cur[c] = prev[c] + d[c]  # x == 0: left and upper-left are 0, so up always wins
            for i in range(nch, rowlen, nch):
                corner = prev[i - nch]
                if abs(prev[i] - corner) <= abs(cur[i - nch] - corner):
                    src, off = cur, i - nch
                else:
                    src, off = prev, i
                for c in range(nch):
                    cur[i + c] = src[off + c] + d[i + c]
        else:
            raise CARError(f'deepmap2: unknown row predictor {mode}')
        rows.append(cur)
        prev = cur
    return rows


def _deepmap2_chunk_filtered(raw: bytes, w: int, h: int, nch: int) -> bytes:
    """Decode one predicted deepmap2 chunk to premultiplied BGRA (nch == 3) or GA (nch == 1) pixels."""
    n = w * h
    need = n + h + 2 * nch * n
    if len(raw) < need:
        raise CARError('deepmap2: chunk too short')
    alpha = raw[:n]
    modes = raw[n:n + h]
    p = n + h
    hi = raw[p:p + nch * n]
    lo = raw[p + nch * n:p + 2 * nch * n]
    rows = _deepmap2_unfilter(modes, hi, lo, w, h, nch)
    if nch == 1:
        gray = bytes(min(255, max(0, v)) for row in rows for v in row)
        out = bytearray(2 * n)
        out[0::2] = gray
        out[1::2] = alpha
        return bytes(out)
    out = bytearray(4 * n)
    out[3::4] = alpha
    k = 0
    for row in rows:
        for i in range(0, len(row), 3):
            yv, co, cg = row[i], row[i + 1], row[i + 2]
            # Inverse of: co = (B - R) / 2, t = R + co, cg = (G - t) / 2, Y = t + cg (C division, so slightly lossy)
            t = yv - cg
            g = t + 2 * cg
            r = t - co
            b = r + 2 * co
            out[k] = b if 0 <= b <= 255 else (0 if b < 0 else 255)
            out[k + 1] = g if 0 <= g <= 255 else (0 if g < 0 else 255)
            out[k + 2] = r if 0 <= r <= 255 else (0 if r < 0 else 255)
            k += 4
    return bytes(out)


def decode_deepmap2(payload: bytes, width: int, height: int, bpp: int) -> bytes:
    """Decode a deepmap2 ('dmp2') payload to premultiplied BGRA (bpp 4) or gray+alpha (bpp 2) rows, tightly packed.

    Layout (little-endian): 'dmp2', u8 encoding, u8, u8, u8 channels, u16 width, u16 rows per chunk, then chunks,
    each an LZFSE or bare LZVN stream; the first chunk's length is in the header (u32), later ones are prefixed with
    their u32 length. Encodings:
      2  predicted: alpha plane, one predictor id per row, then 16-bit residual planes (high bytes, then low bytes)
         for Y/Co/Cg (colour) or gray, padded to 16 bytes
      3  raw premultiplied pixels
      4  palette: u16 colour count, u16 entry size, palette entries, then u32 length + compressed 8-bit indices
    """
    if len(payload) < 16 or payload[:4] != b'dmp2':
        raise CARError('deepmap2: bad header')
    encoding, _flags, _unk, channels = payload[4:8]
    w, rows_per_chunk = struct.unpack_from('<HH', payload, 8)
    if w != width or channels != bpp or bpp not in (2, 4):
        raise CARError('deepmap2: header does not match the rendition')
    n = width * height
    if encoding == 4:
        count, entry = struct.unpack_from('<HH', payload, 12)
        p = 16 + count * entry
        if entry != bpp or p + 4 > len(payload):
            raise CARError('deepmap2: bad palette')
        palette = [payload[16 + i * entry:16 + (i + 1) * entry] for i in range(count)]
        out = bytearray()
        while len(out) < n * bpp:
            ln = struct.unpack_from('<I', payload, p)[0]
            if p + 4 + ln > len(payload):
                raise CARError('deepmap2: truncated palette chunk')
            idx = _decompress_lz(payload[p + 4:p + 4 + ln], None)
            if not idx or max(idx) >= count:
                raise CARError('deepmap2: palette index out of range')
            out += b''.join(palette[i] for i in idx)
            p += 4 + ln
        return bytes(out[:n * bpp])
    if encoding not in (2, 3):
        raise CARError(f'deepmap2: unsupported encoding {encoding}')
    if rows_per_chunk == 0:
        raise CARError('deepmap2: zero rows per chunk')
    ln = struct.unpack_from('<I', payload, 12)[0]
    p = 16
    out = bytearray()
    y = 0
    while y < height:
        if y:
            if p + 4 > len(payload):
                raise CARError('deepmap2: truncated chunk header')
            ln = struct.unpack_from('<I', payload, p)[0]
            p += 4
        if p + ln > len(payload):
            raise CARError('deepmap2: truncated chunk')
        rows = min(rows_per_chunk, height - y)
        if encoding == 3:
            raw = _decompress_lz(payload[p:p + ln], rows * w * bpp)
            out += raw[:rows * w * bpp]
            if len(raw) < rows * w * bpp:
                raise CARError('deepmap2: chunk too short')
        else:
            nch = 3 if bpp == 4 else 1
            expected = rows * w * (1 + 2 * nch) + rows
            raw = _decompress_lz(payload[p:p + ln], (expected + 15) & ~15)
            out += _deepmap2_chunk_filtered(raw, w, rows, nch)
        p += ln
        y += rows
    return bytes(out)


def decode_deepmap(payload: bytes, width: int, rows: int, bpp: int) -> bytes:
    """Decode the first deepmap ('dmap', one per band of rows) to what decode_deepmap2 gives.

    Layout (little-endian): u32 5, u32 channels, u64 length, 'dmap', u8 encoding, u8, u8, u8 channels; for encoding 4 a
    palette (u32 colour count, the colours); then tiles from left to right, 256 pixels wide (the last: what is left), each
    a u32 length and an LZFSE or bare LZVN stream. The encodings are deepmap2's, except for the palette: there the tile
    has its alpha plane first, and then the 8-bit indices (what a colour of the palette says about alpha is not used).
    """
    if len(payload) < 24 or payload[16:20] != b'dmap' or payload[23] != bpp or bpp not in (2, 4):
        raise CARError('deepmap: bad header')
    encoding, p, palette = payload[20], 24, []
    if encoding == 4:
        count = struct.unpack_from('<I', payload, p)[0]
        palette = [payload[p + 4 + i * bpp:p + 4 + (i + 1) * bpp] for i in range(min(count, 256))]
        p += 4 + count * bpp
    elif encoding not in (2, 3):
        raise CARError(f'deepmap: unsupported encoding {encoding}')
    out = [bytearray() for _ in range(rows)]
    for x in range(0, width, 256):
        w = min(256, width - x)
        if p + 4 > len(payload):
            raise CARError('deepmap: truncated tile header')
        ln = struct.unpack_from('<I', payload, p)[0]
        if p + 4 + ln > len(payload):
            raise CARError('deepmap: truncated tile')
        nch = 3 if bpp == 4 else 1
        size = {2: rows * w * (1 + 2 * nch) + rows, 3: rows * w * bpp, 4: 2 * rows * w}[encoding]
        raw = _decompress_lz(payload[p + 4:p + 4 + ln], size + 7 & ~7)
        if len(raw) < size:
            raise CARError('deepmap: tile too short')
        if encoding == 2:
            raw = _deepmap2_chunk_filtered(raw, w, rows, nch)
        elif encoding == 4:
            alpha, numbers = raw[:rows * w], raw[rows * w:size]
            if max(numbers) >= len(palette):
                raise CARError('deepmap: palette index out of range')
            raw = bytearray(b''.join([palette[i] for i in numbers]))
            raw[bpp - 1::bpp] = alpha
        for y in range(rows):
            out[y] += raw[y * w * bpp:(y + 1) * w * bpp]
        p += 4 + ln
    return b''.join(out)


def _decode_palette(data: bytes, width: int, rows: int, bpp: int) -> bytes:
    """An image with a table of its colours: u32 0xcafef00d, u32 1, u16 count, the colours (alpha first), then for each
    pixel a number: one byte, or two if there are more than 256 colours."""
    if len(data) < 10 or data[:4] != b'\x0d\xf0\xfe\xca':
        raise CARError('palette: bad header')
    count, n = struct.unpack_from('<H', data, 8)[0], width * rows
    p = 10 + count * bpp
    kind, size = ('H', 2) if count > 256 else ('B', 1)
    if p + n * size > len(data):
        raise CARError('palette: truncated')
    colors = [data[i:i + bpp][::-1] for i in range(10, p, bpp)]
    numbers = struct.unpack_from(f'<{n}{kind}', data, p)
    if n and max(numbers) >= count:
        raise CARError('palette: index out of range')
    return b''.join([colors[i] for i in numbers])


# --------------------------------------------------------------------------------------------------------------------
# Renditions

@dataclass
class _CSI:
    key: Dict[int, int]
    version: int
    flags: int
    width: int
    height: int
    scale: float
    pixel_format: str
    colorspace: int
    layout: int
    name: str
    tlvs: Dict[int, bytes]
    payload: bytes


def _parse_csi(key: Dict[int, int], v: bytes) -> _CSI:
    if len(v) < 184 or v[:4] != b'ISTC':
        raise CARError('rendition: bad CSI header')
    version, flags, width, height, scale100 = struct.unpack_from('<5I', v, 4)
    pixel_format = _fourcc(v[24:28])
    colorspace = struct.unpack_from('<I', v, 28)[0]
    layout = struct.unpack_from('<H', v, 36)[0]
    name = v[40:168].split(b'\0', 1)[0].decode('utf-8', 'replace')
    tlv_len, _unk, _zero, payload_len = struct.unpack_from('<4I', v, 168)
    if 184 + tlv_len > len(v):
        raise CARError('rendition: TLV section truncated')
    tlvs: Dict[int, bytes] = {}
    p = 184
    while p + 8 <= 184 + tlv_len:
        t, ln = struct.unpack_from('<II', v, p)
        if p + 8 + ln > 184 + tlv_len:
            raise CARError('rendition: TLV truncated')
        tlvs[t] = v[p + 8:p + 8 + ln]
        p += 8 + ln
    start = 184 + tlv_len
    payload = v[start:start + payload_len] if payload_len else v[start:]
    return _CSI(key, version, flags, width, height, scale100 / 100.0, pixel_format, colorspace & 0xff, layout, name,
                tlvs, payload)


@dataclass
class Rendition:
    """One rendition (a concrete image/colour/data variant) of a named asset."""

    name: str
    rendition_name: str
    kind: str
    width: int
    height: int
    scale: float
    is_template: bool
    layout: int
    pixel_format: str
    attributes: Dict[str, int] = field(default_factory=dict)
    appearance: Optional[str] = None
    compression: Optional[str] = None
    uti: Optional[str] = None
    _catalog: Optional['AssetCatalog'] = field(default=None, repr=False, compare=False)
    _csi: Optional[_CSI] = field(default=None, repr=False, compare=False)

    @property
    def raw(self) -> Optional[bytes]:
        """Payload bytes of pdf/svg/data/jpeg renditions (decompressed); None for other kinds."""
        if self._csi is None or self._catalog is None:
            return None
        return self._catalog._raw_data(self._csi)

    @property
    def color(self) -> Optional[Tuple[float, float, float, float]]:
        """(r, g, b, a) components of a colour rendition."""
        if self._csi is None or self.kind != 'color':
            return None
        return _parse_color(self._csi.payload)

    def rgba(self) -> Optional[RGBAImage]:
        """(width, height, straight-alpha RGBA bytes, rows top to bottom) for bitmaps; None if undecodable."""
        if self._csi is None or self._catalog is None or self.kind != 'bitmap':
            return None
        return self._catalog._rgba(self._csi)

    def png(self) -> Optional[bytes]:
        img = self.rgba()
        return None if img is None else encode_png(img)


def _parse_color(payload: bytes) -> Optional[Tuple[float, float, float, float]]:
    if len(payload) < 16 or payload[:4] != b'RLOC':
        return None
    _version, _cs, count = struct.unpack_from('<III', payload, 4)
    if count > 16 or 16 + 8 * count > len(payload):
        return None
    comps = struct.unpack_from(f'<{count}d', payload, 16)
    if count == 2:
        return comps[0], comps[0], comps[0], comps[1]
    if count == 4:
        return comps[0], comps[1], comps[2], comps[3]
    if count == 1:
        return comps[0], comps[0], comps[0], 1.0
    if count == 3:
        return comps[0], comps[1], comps[2], 1.0
    return None


# --------------------------------------------------------------------------------------------------------------------
# Catalog

class AssetCatalog:
    """A compiled asset catalog (Assets.car)."""

    def __init__(self, path: Union[str, Path, bytes]):
        if isinstance(path, (bytes, bytearray)):
            data = bytes(path)
        else:
            data = Path(path).read_bytes()
        self.bom = BOMStore(data)
        self._decoded: Dict[Tuple[int, ...], Optional[RGBAImage]] = {}
        self._parse()

    # -- parsing ------------------------------------------------------------------------------------------------------

    def _parse(self) -> None:
        bom = self.bom
        header = bom.named_block('CARHEADER')
        if header is None or len(header) < 20 or header[:4] != b'RATC':
            raise CARError('asset catalog: missing CARHEADER')
        self.coreui_version, self.storage_version = struct.unpack_from('<II', header, 4)
        kf = bom.named_block('KEYFORMAT')
        if kf is None or len(kf) < 12 or kf[:4] != b'tmfk':
            raise CARError('asset catalog: missing KEYFORMAT')
        count = struct.unpack_from('<I', kf, 8)[0]
        if count > 64 or 12 + 4 * count > len(kf):
            raise CARError('asset catalog: bad KEYFORMAT')
        self.key_format: Tuple[int, ...] = struct.unpack_from(f'<{count}I', kf, 12)

        self.appearances: Dict[str, int] = {}
        for k, v in bom.iter_tree('APPEARANCEKEYS'):
            if len(v) >= 2:
                self.appearances[k.decode('utf-8', 'replace')] = struct.unpack_from('<H', v, 0)[0]
        self._appearance_names = {v: k for k, v in self.appearances.items()}

        self.facets: Dict[str, Dict[int, int]] = {}
        for k, v in bom.iter_tree('FACETKEYS'):
            if len(v) < 6:
                raise CARError('asset catalog: bad facet key')
            n = struct.unpack_from('<H', v, 4)[0]
            if 6 + 4 * n > len(v):
                raise CARError('asset catalog: facet key truncated')
            attrs = dict(struct.unpack_from('<HH', v, 6 + 4 * i) for i in range(n))
            self.facets[k.decode('utf-8', 'replace')] = attrs

        nkey = len(self.key_format)
        self._renditions: List[Tuple[Dict[int, int], bytes]] = []
        self._by_key: Dict[Tuple[int, ...], int] = {}
        for k, v in bom.iter_tree('RENDITIONS'):
            if len(k) < 2 * nkey:
                raise CARError('asset catalog: rendition key truncated')
            values = struct.unpack_from(f'<{nkey}H', k, 0)
            self._by_key[values] = len(self._renditions)
            self._renditions.append((dict(zip(self.key_format, values)), v))
        self._csi_cache: Dict[int, _CSI] = {}

    def _csi(self, index: int) -> _CSI:
        csi = self._csi_cache.get(index)
        if csi is None:
            key, v = self._renditions[index]
            csi = self._csi_cache[index] = _parse_csi(key, v)
        return csi

    def _facet_matches(self, facet: Dict[int, int]) -> List[int]:
        ident = facet.get(ATTR_IDENTIFIER)
        if ident is not None and ATTR_IDENTIFIER in self.key_format:
            return [i for i, (key, _v) in enumerate(self._renditions) if key.get(ATTR_IDENTIFIER) == ident]
        wanted = {a: v for a, v in facet.items() if a in self.key_format}
        return [i for i, (key, _v) in enumerate(self._renditions)
                if all(key.get(a) == v for a, v in wanted.items())]

    # -- public API ---------------------------------------------------------------------------------------------------

    def facet_names(self) -> List[str]:
        """Every asset name in the catalog (images, colours, data, ...)."""
        return sorted(self.facets)

    def names(self) -> List[str]:
        """Names of image sets (assets with bitmap/pdf/svg renditions)."""
        return sorted(n for n in self.facets if any(r.kind in _IMAGE_KINDS for r in self.renditions(n)))

    def color_names(self) -> List[str]:
        return sorted(n for n in self.facets if any(r.kind == 'color' for r in self.renditions(n)))

    def renditions(self, name: str) -> List[Rendition]:
        """All renditions of an asset."""
        facet = self.facets.get(name)
        if facet is None:
            return []
        out = []
        for i in self._facet_matches(facet):
            try:
                out.append(self._make_rendition(name, self._csi(i)))
            except CARError:
                continue
        return out

    def image(self, name: str, scale: Optional[float] = None, appearance: Union[str, int, None] = None,
              size: Optional[float] = None) -> Optional[Rendition]:
        """Best image rendition of an image set: bitmaps before vectors, the requested (or any/light) appearance,
        universal idiom, then the requested scale (default: 2, then 1). For multi-size sets (app icons) the
        largest is chosen unless `size` (in points) is given."""
        cands = [r for r in self.renditions(name) if r.kind in _IMAGE_KINDS]
        if not cands:
            return None
        app_rank = self._appearance_ranker(appearance)
        want_scale = float(scale) if scale else 2.0

        def rank(r: Rendition):
            a = r.attributes
            kind = _IMAGE_KINDS.index(r.kind)
            idiom = a.get('idiom', 0)
            s = r.scale or 1.0
            scale_rank = (0 if s == want_scale else (1 if s > want_scale else 2), abs(s - want_scale))
            others = sum(1 for k, v in a.items() if v and k not in (
                'element', 'part', 'identifier', 'scale', 'appearance', 'idiom', 'dimension2', 'display_gamut'))
            if size:
                px = size * s
                size_rank = (0 if r.width >= px else 1, abs(r.width - px))
            else:
                size_rank = (0, -r.width)
            return (kind, app_rank(a.get('appearance', 0)), 0 if idiom in (0, 7) else 1, scale_rank, others,
                    a.get('display_gamut', 0), size_rank)

        return min(cands, key=rank)

    def color(self, name: str, appearance: Union[str, int, None] = None) -> Optional[Tuple[float, float, float, float]]:
        """(r, g, b, a) floats of a named colour (components as stored, in the colour's own colour space)."""
        cands = [r for r in self.renditions(name) if r.kind == 'color']
        if not cands:
            return None
        app_rank = self._appearance_ranker(appearance)
        best = min(cands, key=lambda r: (app_rank(r.attributes.get('appearance', 0)), r.attributes.get('idiom', 0)))
        return best.color

    def data(self, name: str) -> Optional[bytes]:
        """Contents of a data set (NSDataAsset)."""
        for r in self.renditions(name):
            if r.kind == 'data':
                return r.raw
        return None

    # -- helpers ------------------------------------------------------------------------------------------------------

    def _appearance_ranker(self, appearance: Union[str, int, None]) -> Callable[[int], int]:
        order: List[int] = []
        if isinstance(appearance, int):
            order.append(appearance)
        elif appearance:
            full = _APPEARANCE_ALIASES.get(appearance.lower(), appearance)
            if full in self.appearances:
                order.append(self.appearances[full])
        for nm in ('NSAppearanceNameSystem', 'NSAppearanceNameAqua'):
            if nm in self.appearances:
                order.append(self.appearances[nm])
        order.append(0)

        def rank(value: int) -> int:
            return order.index(value) if value in order else len(order) + value
        return rank

    def _make_rendition(self, facet_name: str, csi: _CSI) -> Rendition:
        layout = csi.layout
        pf = csi.pixel_format
        width, height = csi.width, csi.height
        compression = None
        if layout == LAYOUT_COLOR or csi.payload[:4] == b'RLOC':
            kind = 'color'
        elif layout == LAYOUT_MULTISIZE:
            kind = 'multisize'
        elif layout == LAYOUT_GRADIENT:
            kind = 'gradient'
        elif pf == 'PDF ':
            kind = 'pdf'
        elif pf == 'SVG ':
            kind = 'svg'
        elif pf in ('JPEG', 'HEIF'):
            kind = 'bitmap'
            compression = pf.lower()
        elif pf == 'DATA' or layout in (LAYOUT_DATA, 1019, 1020):
            kind = 'data'
        elif layout == LAYOUT_INTERNAL_LINK:
            kind = 'bitmap'
            link = self._parse_link(csi)
            if link is not None:
                (_x, _y, width, height), target = link
                if target is not None:
                    compression = self._compression_name(self._csi(target))
        elif layout == LAYOUT_PACKED_IMAGE or pf in _BYTES_PER_PIXEL or 10 <= layout <= 50:
            kind = 'bitmap'
            compression = self._compression_name(csi)
        else:
            kind = 'other'
        attrs = {ATTR_NAMES.get(a, str(a)): v for a, v in csi.key.items()}
        uti = None
        if TLV_UTI in csi.tlvs and len(csi.tlvs[TLV_UTI]) > 8:
            uti = csi.tlvs[TLV_UTI][8:].split(b'\0', 1)[0].decode('utf-8', 'replace') or None
        return Rendition(
            name=facet_name, rendition_name=csi.name, kind=kind, width=width, height=height, scale=csi.scale,
            is_template=((csi.flags >> 3) & 7) == 1, layout=layout, pixel_format=pf, attributes=attrs,
            appearance=self._appearance_names.get(csi.key.get(ATTR_APPEARANCE, 0)), compression=compression,
            uti=uti, _catalog=self, _csi=csi)

    @staticmethod
    def _compression_name(csi: _CSI) -> Optional[str]:
        p = csi.payload
        if p[:4] == b'MLEC' and len(p) >= 12:
            comp = struct.unpack_from('<I', p, 8)[0]
            return COMPRESSION_NAMES.get(comp, str(comp))
        return None

    def _parse_link(self, csi: _CSI) -> Optional[Tuple[Tuple[int, int, int, int], Optional[int]]]:
        """Frame and target rendition index of an 'INLK' internal link."""
        t = csi.tlvs.get(TLV_INTERNAL_LINK)
        if t is None or len(t) < 30 or t[:4] != b'KLNI':
            return None
        frame = struct.unpack_from('<4I', t, 8)
        _layout, key_len = struct.unpack_from('<HI', t, 24)
        if 30 + key_len > len(t):
            raise CARError('internal link: key truncated')
        attrs: Dict[int, int] = {}
        for i in range(key_len // 4):
            a, v = struct.unpack_from('<HH', t, 30 + 4 * i)
            if a == 0 and v == 0:
                break
            attrs[a] = v
        key = tuple(attrs.get(a, 0) for a in self.key_format)
        return frame, self._by_key.get(key)

    def _raw_data(self, csi: _CSI) -> Optional[bytes]:
        p = csi.payload
        if p[:4] == b'DWAR' and len(p) >= 12:
            version, length = struct.unpack_from('<II', p, 4)
            body = p[12:12 + length]
            if version == 1 or body[:3] == b'bvx':
                return _decompress_lz(body)
            return body
        if p[:4] == b'MLEC':
            return None
        return p or None

    def _rgba(self, csi: _CSI) -> Optional[RGBAImage]:
        if csi.layout == LAYOUT_INTERNAL_LINK:
            link = self._parse_link(csi)
            if link is None or link[1] is None:
                return None
            (x, y, w, h), target = link
            atlas = self._decoded_bitmap(target)
            if atlas is None:
                return None
            # Link frames use a bottom-left origin; decoded rows run top to bottom.
            return crop_rgba(atlas, x, atlas[1] - y - h, w, h)
        key = tuple(csi.key.get(a, 0) for a in self.key_format)
        idx = self._by_key.get(key)
        if idx is not None:
            return self._decoded_bitmap(idx)
        return _decode_bitmap(csi)

    def _decoded_bitmap(self, index: int) -> Optional[RGBAImage]:
        key = (index,)
        if key not in self._decoded:
            self._decoded[key] = _decode_bitmap(self._csi(index))
        return self._decoded[key]


def _decode_bitmap(csi: _CSI) -> Optional[RGBAImage]:
    """Decode a bitmap CSI to straight-alpha RGBA, or None when its encoding is not supported."""
    pf = csi.pixel_format
    w, h = csi.width, csi.height
    p = csi.payload
    if pf in ('JPEG', 'HEIF'):
        if p[:4] != b'DWAR' or len(p) < 12:
            return None
        length = struct.unpack_from('<I', p, 8)[0]
        return _decode_with_pillow(p[12:12 + length])
    bpp = _BYTES_PER_PIXEL.get(pf)
    if bpp is None or w <= 0 or h <= 0 or p[:4] != b'MLEC' or len(p) < 16:
        return None
    if w > 16384 or h > 16384:
        raise CARError('bitmap: unreasonable dimensions')
    version, comp, length = struct.unpack_from('<III', p, 4)
    stride = bpp * w
    bpr = csi.tlvs.get(TLV_BYTES_PER_ROW)
    if bpr and len(bpr) >= 4:
        stride = max(stride, struct.unpack_from('<I', bpr, 0)[0])
    if comp == 11:
        body = p[16:16 + length]
        if len(body) < 16 + 16:
            raise CARError('deepmap2: truncated')
        pixels = decode_deepmap2(body[16:], w, h, bpp)
        stride = bpp * w
    elif comp in (5, 6, 7, 9):
        return None
    elif version == 1 or p[16:20] == b'KCBC':             # (version 3 has them too)
        # 'KCBC' chunks, each holding a band of rows.
        chunks = []
        pos = 16
        rows_total = 0
        for _ in range(length):
            if pos + 20 > len(p) or p[pos:pos + 4] != b'KCBC':
                raise CARError('bitmap: bad KCBC chunk')
            _a, _b, rows, clen = struct.unpack_from('<IIII', p, pos + 4)
            body = p[pos + 20:pos + 20 + clen]
            if len(body) != clen:
                raise CARError('bitmap: truncated KCBC chunk')
            data = _decompress_pixels(comp, body, rows * stride, bpp, w, rows)
            if data is None:
                return None
            if comp in (1, 8, 10):  # their rows are tightly packed
                data = b''.join(data[r * bpp * w:(r + 1) * bpp * w].ljust(stride, b'\0') for r in range(rows))
            chunks.append(data[:rows * stride])
            rows_total += rows
            pos += 20 + clen
        if rows_total < h:
            raise CARError('bitmap: KCBC chunks cover too few rows')
        pixels = b''.join(chunks)
    else:
        body = p[16:16 + length]
        pixels = _decompress_pixels(comp, body, h * stride, bpp, w, h)
        if pixels is None:
            return None
        if comp in (1, 8, 10):
            stride = bpp * w
    if len(pixels) < stride * (h - 1) + bpp * w:
        raise CARError('bitmap: pixel data too short')
    if bpp == 4:
        return _bgra_to_rgba(w, h, pixels, stride)
    return _ga_to_rgba(w, h, pixels, stride)


def _decode_with_pillow(data: bytes) -> Optional[RGBAImage]:
    try:
        import io
        from PIL import Image  # optional dependency, only for JPEG/HEIF/PNG renditions
    except ImportError:
        return None
    try:
        im = Image.open(io.BytesIO(data))
        im = im.convert('RGBA')
        return im.width, im.height, im.tobytes()
    except Exception:
        return None


def iter_all_renditions(catalog: AssetCatalog) -> Iterator[Rendition]:
    """Every rendition of every asset (debugging helper)."""
    for name in catalog.facet_names():
        yield from catalog.renditions(name)

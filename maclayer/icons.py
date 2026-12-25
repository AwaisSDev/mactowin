"""Convert macOS .icns icons into Windows .ico files.

Works without third-party packages: PNG entries are decoded/encoded in pure Python and
legacy RLE/ARGB entries are decoded by hand. Pillow is used when available (faster, and
it can read JPEG 2000 entries found in some old icons).
"""

from __future__ import annotations

import io
import struct
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .util import Log

PNG_SIG = b"\x89PNG\r\n\x1a\n"

# icns type -> pixel size (retina variants map to their real pixel size)
_PNG_TYPES = {
    b"icp4": 16, b"icp5": 32, b"icp6": 64, b"ic07": 128, b"ic08": 256, b"ic09": 512,
    b"ic10": 1024, b"ic11": 32, b"ic12": 64, b"ic13": 256, b"ic14": 512, b"ic04": 16, b"ic05": 32,
}
_LEGACY = {b"is32": (16, b"s8mk"), b"il32": (32, b"l8mk"), b"ih32": (48, b"h8mk"), b"it32": (128, b"t8mk")}

ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


class Image:
    """Bare RGBA image: width, height, bytes (row-major, 4 bytes per pixel)."""

    def __init__(self, w: int, h: int, rgba: bytes):
        self.w, self.h, self.rgba = w, h, bytes(rgba)

    def __repr__(self) -> str:
        return f"Image({self.w}x{self.h})"


# --------------------------------------------------------------------------- PNG

def png_encode(img: Image) -> bytes:
    raw = bytearray()
    stride = img.w * 4
    for y in range(img.h):
        raw.append(0)
        raw += img.rgba[y * stride:(y + 1) * stride]

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", img.w, img.h, 8, 6, 0, 0, 0)
    return PNG_SIG + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")


def png_size(data: bytes) -> Tuple[int, int]:
    return struct.unpack(">II", data[16:24])


def png_decode(data: bytes) -> Image:
    """Decode 8-bit non-interlaced PNGs (gray, RGB, palette, gray+alpha, RGBA)."""
    if data[:8] != PNG_SIG:
        raise ValueError("not a PNG")
    pos = 8
    idat = bytearray()
    palette = b""
    trns = b""
    w = h = depth = ctype = interlace = 0
    while pos < len(data):
        length, tag = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8: pos + 8 + length]
        pos += 12 + length
        if tag == b"IHDR":
            w, h, depth, ctype, _c, _f, interlace = struct.unpack(">IIBBBBB", body)
        elif tag == b"PLTE":
            palette = body
        elif tag == b"tRNS":
            trns = body
        elif tag == b"IDAT":
            idat += body
        elif tag == b"IEND":
            break
    if depth != 8 or interlace:
        raise ValueError(f"unsupported PNG (depth={depth}, interlace={interlace})")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bpp = channels
    stride = w * bpp
    raw = zlib.decompress(bytes(idat))
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        ft = raw[p]
        line = bytearray(raw[p + 1: p + 1 + stride])
        p += 1 + stride
        if ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        out[y * stride:(y + 1) * stride] = line
        prev = line
    if ctype == 6:
        return Image(w, h, bytes(out))
    rgba = bytearray(w * h * 4)
    for i in range(w * h):
        if ctype == 2:
            r, g, b = out[i * 3: i * 3 + 3]
            a = 255
        elif ctype == 0:
            r = g = b = out[i]
            a = 255
        elif ctype == 4:
            r = g = b = out[i * 2]
            a = out[i * 2 + 1]
        else:  # palette
            idx = out[i]
            r, g, b = palette[idx * 3: idx * 3 + 3]
            a = trns[idx] if idx < len(trns) else 255
        rgba[i * 4: i * 4 + 4] = bytes((r, g, b, a))
    return Image(w, h, bytes(rgba))


def resize(img: Image, size: int) -> Image:
    """Area-average downscale (or nearest upscale) to a square size."""
    if img.w == size and img.h == size:
        return img
    try:
        from PIL import Image as PILImage  # type: ignore

        pil = PILImage.frombytes("RGBA", (img.w, img.h), img.rgba)
        pil = pil.resize((size, size), PILImage.LANCZOS)
        return Image(size, size, pil.tobytes())
    except ImportError:
        pass
    sw, sh, src = img.w, img.h, img.rgba
    out = bytearray(size * size * 4)
    for y in range(size):
        y0 = y * sh // size
        y1 = max(y0 + 1, (y + 1) * sh // size)
        for x in range(size):
            x0 = x * sw // size
            x1 = max(x0 + 1, (x + 1) * sw // size)
            # premultiplied-alpha average so transparent pixels don't darken edges
            r = g = b = a = 0
            n = 0
            for yy in range(y0, y1):
                row = yy * sw * 4
                for xx in range(x0, x1):
                    o = row + xx * 4
                    pa = src[o + 3]
                    r += src[o] * pa
                    g += src[o + 1] * pa
                    b += src[o + 2] * pa
                    a += pa
                    n += 1
            o = (y * size + x) * 4
            if a:
                out[o] = r // a
                out[o + 1] = g // a
                out[o + 2] = b // a
            out[o + 3] = a // n
    return Image(size, size, bytes(out))


# --------------------------------------------------------------------------- ICNS

def _unpack_icns_rle(data: bytes, pixels: int, channels: int = 3) -> List[bytes]:
    """PackBits variant used by is32/il32/ih32/it32 and ARGB entries."""
    planes = []
    pos = 0
    for _ in range(channels):
        plane = bytearray()
        while len(plane) < pixels and pos < len(data):
            n = data[pos]
            pos += 1
            if n < 0x80:
                plane += data[pos: pos + n + 1]
                pos += n + 1
            else:
                plane += bytes([data[pos]]) * (n - 125)
                pos += 1
        planes.append(bytes(plane[:pixels]).ljust(pixels, b"\0"))
    return planes


def read_icns(path: Path) -> Dict[int, Image]:
    """Return the best image for each pixel size found in an .icns file."""
    data = Path(path).read_bytes()
    if data[:4] != b"icns":
        raise ValueError(f"{path} is not an icns file")
    entries: Dict[bytes, bytes] = {}
    pos = 8
    total = min(struct.unpack(">I", data[4:8])[0], len(data))
    while pos + 8 <= total:
        typ, length = struct.unpack(">4sI", data[pos:pos + 8])
        if length < 8:
            break
        entries[typ] = data[pos + 8: pos + length]
        pos += length

    images: Dict[int, Image] = {}
    for typ, size in _PNG_TYPES.items():
        blob = entries.get(typ)
        if not blob:
            continue
        img = None
        try:
            if blob[:8] == PNG_SIG:
                img = png_decode(blob)
            elif blob[:4] == b"ARGB":
                planes = _unpack_icns_rle(blob[4:], size * size, 4)
                img = Image(size, size, bytes(v for px in zip(planes[1], planes[2], planes[3], planes[0]) for v in px))
            else:  # JPEG 2000 or PNG we can't decode: needs Pillow
                from PIL import Image as PILImage  # type: ignore

                pil = PILImage.open(io.BytesIO(blob)).convert("RGBA")
                img = Image(pil.width, pil.height, pil.tobytes())
        except Exception as e:  # noqa: BLE001
            Log.debug(f"icns entry {typ!r} skipped: {e}")
        if img and (img.w not in images or img.w >= size):
            images[img.w] = img

    for typ, (size, mask_typ) in _LEGACY.items():
        if size in images or typ not in entries:
            continue
        blob = entries[typ]
        if typ == b"it32":
            blob = blob[4:]
        n = size * size
        try:
            if len(blob) == n * 4:
                planes = [bytes(blob[i::4]) for i in (1, 2, 3)]
            else:
                planes = _unpack_icns_rle(blob, n, 3)
            mask = entries.get(mask_typ, b"\xff" * n)[:n].ljust(n, b"\xff")
            rgba = bytes(v for px in zip(planes[0], planes[1], planes[2], mask) for v in px)
            images[size] = Image(size, size, rgba)
        except Exception as e:  # noqa: BLE001
            Log.debug(f"legacy icns entry {typ!r} skipped: {e}")
    return images


# --------------------------------------------------------------------------- ICO

def _bmp_entry(img: Image) -> bytes:
    """Classic 32-bit DIB icon entry (used for sizes < 256 for best compatibility)."""
    w, h = img.w, img.h
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    rows = []
    for y in range(h - 1, -1, -1):
        row = img.rgba[y * w * 4:(y + 1) * w * 4]
        bgra = bytearray(len(row))
        bgra[0::4] = row[2::4]
        bgra[1::4] = row[1::4]
        bgra[2::4] = row[0::4]
        bgra[3::4] = row[3::4]
        rows.append(bytes(bgra))
    mask_stride = ((w + 31) // 32) * 4
    mask = bytearray()
    for y in range(h - 1, -1, -1):
        bits = bytearray(mask_stride)
        for x in range(w):
            if img.rgba[(y * w + x) * 4 + 3] == 0:
                bits[x // 8] |= 0x80 >> (x % 8)
        mask += bits
    return header + b"".join(rows) + bytes(mask)


def build_ico_images(images: Dict[int, Image], sizes=ICO_SIZES) -> List[Tuple[int, bytes]]:
    """Return [(size, image_bytes)] ready to put into an .ico or PE icon group."""
    if not images:
        return []
    out = []
    for size in sizes:
        # pick the smallest source >= size, else the largest available
        bigger = sorted(s for s in images if s >= size)
        src = images[bigger[0]] if bigger else images[max(images)]
        img = resize(src, size)
        out.append((size, png_encode(img) if size >= 256 else _bmp_entry(img)))
    return out


def ico_bytes(entries: List[Tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    dir_, blobs = b"", b""
    for size, blob in entries:
        dim = 0 if size >= 256 else size
        dir_ += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset + len(blobs))
        blobs += blob
    return header + dir_ + blobs


def icns_to_ico(icns: Path, ico: Path) -> Optional[List[Tuple[int, bytes]]]:
    """Convert; returns the entries (for PE embedding) or None if nothing was usable."""
    try:
        images = read_icns(icns)
    except Exception as e:  # noqa: BLE001
        Log.warn(f"Could not read icon {icns.name}: {e}")
        return None
    if not images:
        Log.warn(f"No decodable images in {icns.name} (install Pillow for JPEG 2000 icons)")
        return None
    entries = build_ico_images(images)
    Path(ico).write_bytes(ico_bytes(entries))
    return entries


def read_ico(path: Path) -> List[Tuple[int, bytes]]:
    data = Path(path).read_bytes()
    _r, _t, count = struct.unpack("<HHH", data[:6])
    out = []
    for i in range(count):
        w, _h, _c, _r2, _p, _b, size, off = struct.unpack("<BBBBHHII", data[6 + i * 16: 22 + i * 16])
        out.append((w or 256, data[off: off + size]))
    return out


def png_to_ico_entries(png_path: Path) -> List[Tuple[int, bytes]]:
    img = png_decode(Path(png_path).read_bytes())
    return build_ico_images({img.w: img})

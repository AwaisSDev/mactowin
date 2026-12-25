"""The Windows clipboard, as Uniform Type Identifiers and bytes: text, files, pictures, rich text and HTML."""

from __future__ import annotations

import os
import re
import struct
from typing import Dict, List, Optional

CF_DIB, CF_UNICODETEXT, CF_HDROP = 8, 13, 15
TEXT, FILES, PNG, RTF, HTML = ("public.utf8-plain-text", "public.file-url", "public.png", "public.rtf", "public.html")


def available() -> bool:
    return os.name == "nt" and os.environ.get("MACLAYER_GUI") != "image"


# ======================================================================= formats

def html_clip(fragment: str) -> bytes:
    """The "HTML Format" of Windows: the text with byte offsets to its parts in front."""
    head = "Version:0.9\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\nStartFragment:{:010d}\r\nEndFragment:{:010d}\r\n"
    before, after = "<html><body>\r\n<!--StartFragment-->", "<!--EndFragment-->\r\n</body></html>"
    size, body = len(head.format(0, 0, 0, 0)), fragment.encode("utf-8")
    start = size + len(before)
    return (head.format(size, start + len(body) + len(after), start, start + len(body)) + before).encode() + body + \
        after.encode() + b"\0"


def html_fragment(data: bytes) -> str:
    places = {k: int(v) for k, v in re.findall(rb"(StartFragment|EndFragment):(\d+)", data)}
    if len(places) == 2:
        data = data[places[b"StartFragment"]:places[b"EndFragment"]]
    return data.rstrip(b"\0").decode("utf-8", "replace")


def drop_files(paths: List[str]) -> bytes:
    """A DROPFILES structure: a header and the paths, each ending in a zero, then one more."""
    return struct.pack("<IiiII", 20, 0, 0, 0, 1) + ("\0".join(paths) + "\0\0").encode("utf-16-le")


def dropped_files(data: bytes) -> List[str]:
    start, _x, _y, _nc, wide = struct.unpack_from("<IiiII", data)
    text = data[start:].decode("utf-16-le" if wide else "mbcs", "replace")
    return [p for p in text.split("\0\0")[0].split("\0") if p]


def dib_from_png(png: bytes) -> Optional[bytes]:
    import io

    try:
        from PIL import Image

        out = io.BytesIO()
        Image.open(io.BytesIO(png)).convert("RGB").save(out, "BMP")
        return out.getvalue()[14:]
    except Exception:  # noqa: BLE001 - no Pillow, or not a picture
        return None


def png_from_dib(dib: bytes) -> Optional[bytes]:
    import io

    try:
        from PIL import Image

        size, bits, used = struct.unpack_from("<I", dib)[0], struct.unpack_from("<H", dib, 14)[0], \
            struct.unpack_from("<I", dib, 32)[0]
        colors = (used or (1 << bits if bits <= 8 else 0)) * 4 + (12 if struct.unpack_from("<I", dib, 16)[0] == 3 and
                                                                 size == 40 else 0)
        out = io.BytesIO()
        Image.open(io.BytesIO(b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, 14 + size + colors) + dib)).save(out, "PNG")
        return out.getvalue()
    except Exception:  # noqa: BLE001
        return None


# ======================================================================= the clipboard

def _api():
    import ctypes
    from ctypes import wintypes as W

    u, k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    for fn, res, args in ((u.OpenClipboard, W.BOOL, (W.HWND,)), (u.GetClipboardData, ctypes.c_void_p, (W.UINT,)),
                          (u.SetClipboardData, ctypes.c_void_p, (W.UINT, ctypes.c_void_p)),
                          (u.EnumClipboardFormats, W.UINT, (W.UINT,)),
                          (u.RegisterClipboardFormatW, W.UINT, (W.LPCWSTR,)),
                          (k.GlobalAlloc, ctypes.c_void_p, (W.UINT, ctypes.c_size_t)),
                          (k.GlobalLock, ctypes.c_void_p, (ctypes.c_void_p,)),
                          (k.GlobalUnlock, W.BOOL, (ctypes.c_void_p,)),
                          (k.GlobalSize, ctypes.c_size_t, (ctypes.c_void_p,))):
        fn.restype, fn.argtypes = res, args
    return u, k


def sequence() -> int:
    """A number that changes whenever any program changes the clipboard."""
    if not available():
        return 0
    import ctypes

    return ctypes.WinDLL("user32").GetClipboardSequenceNumber()


def _open(u) -> bool:
    import time

    for _ in range(10):                                   # another program may be using it for a moment
        if u.OpenClipboard(None):
            return True
        time.sleep(0.01)
    return False


def read() -> Dict[str, object]:
    """What the clipboard holds: type -> str (text, HTML), bytes, or a list of paths."""
    if not available():
        return {}
    import ctypes

    u, k = _api()
    if not _open(u):
        return {}
    raw: Dict[int, bytes] = {}
    try:
        names = {u.RegisterClipboardFormatW(n): t for n, t in (("PNG", PNG), ("Rich Text Format", RTF),
                                                               ("HTML Format", HTML))}
        for kind in (CF_UNICODETEXT, CF_HDROP, CF_DIB, *names):
            handle = u.GetClipboardData(kind)
            p = k.GlobalLock(handle) if handle else None
            if p:
                raw[kind] = ctypes.string_at(p, k.GlobalSize(handle))
                k.GlobalUnlock(handle)
    finally:
        u.CloseClipboard()
    out: Dict[str, object] = {}
    if CF_HDROP in raw:
        out[FILES] = dropped_files(raw[CF_HDROP])
    for kind, name in names.items():
        if kind in raw:
            out[name] = html_fragment(raw[kind]) if name == HTML else raw[kind].rstrip(b"\0") if name == RTF else raw[kind]
    if PNG not in out and CF_DIB in raw:
        png = png_from_dib(raw[CF_DIB])
        if png:
            out[PNG] = png
    if CF_UNICODETEXT in raw:
        out[TEXT] = raw[CF_UNICODETEXT].decode("utf-16-le", "replace").split("\0")[0].replace("\r\n", "\n")
    return out


def write(content: Dict[str, object]) -> bool:
    if not available():
        return False
    import ctypes

    u, k = _api()
    raw: Dict[int, bytes] = {}
    for kind, value in content.items():
        if kind == TEXT:
            raw[CF_UNICODETEXT] = (value.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")
        elif kind == FILES and value:
            raw[CF_HDROP] = drop_files([os.path.normpath(p) for p in value])
        elif kind == PNG:
            raw[u.RegisterClipboardFormatW("PNG")] = value
            dib = dib_from_png(value)
            if dib:
                raw[CF_DIB] = dib
        elif kind == RTF:
            raw[u.RegisterClipboardFormatW("Rich Text Format")] = value + b"\0"
        elif kind == HTML:
            raw[u.RegisterClipboardFormatW("HTML Format")] = html_clip(value)
    if not _open(u):
        return False
    try:
        u.EmptyClipboard()
        for kind, data in raw.items():
            handle = k.GlobalAlloc(0x0002, len(data))     # GMEM_MOVEABLE; the clipboard owns it from then on
            ctypes.memmove(k.GlobalLock(handle), data, len(data))
            k.GlobalUnlock(handle)
            u.SetClipboardData(kind, handle)
    finally:
        u.CloseClipboard()
    return True

"""ImageIO: CGImageSource (images and what is known about them, from data or files) and CGImageDestination
(writing them). Pictures are read and written by Pillow."""

from __future__ import annotations

import io
from typing import List, Optional

from .appkit_extras import _decode, image_rgba
from .coregraphics_image import _provider_bytes, new_image, pixels
from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import new_dictionary
from .libsystem import libc
from .objc import Runtime, host_class

host_class("__CGImageSource", "NSObject")
host_class("__CGImageDestination", "NSObject")
_KINDS = {"PNG": "public.png", "JPEG": "public.jpeg", "TIFF": "public.tiff", "GIF": "com.compuserve.gif",
          "BMP": "com.microsoft.bmp", "ICNS": "com.apple.icns", "ICO": "com.microsoft.ico", "WEBP": "org.webmproject.webp",
          "JPEG2000": "public.jpeg-2000", "HEIF": "public.heic"}
_FORMATS = {v: k for k, v in _KINDS.items()}


def _R(L) -> Runtime:
    return L.m.objc


class Source:
    def __init__(self, raw: bytes):
        self.raw = raw
        self.pictures: List[tuple] = []                   # (width, height, RGBA)
        self.kind = ""
        self.dpi = 72.0
        self.modes: List[str] = []
        self.orientation = 1
        if raw[:5] == b"%PDF-":
            got = _decode(raw)
            self.kind, self.pictures = "com.adobe.pdf", [got[:3]] if got else []
            return
        try:
            from PIL import Image, ImageSequence

            im = Image.open(io.BytesIO(raw))
            self.kind = _KINDS.get(im.format or "", "public.image")
            dpi = im.info.get("dpi")
            self.dpi = float(dpi[0]) if dpi and dpi[0] else 72.0
            try:
                self.orientation = int(im.getexif().get(274, 1))
            except Exception:  # noqa: BLE001 - a damaged header
                pass
            if im.format == "ICNS":                       # every size is an image of its own
                frames = [im.icns.getimage(size) for size in sorted(im.info["sizes"], reverse=True)]
            else:
                frames = [f.copy() for f in ImageSequence.Iterator(im)][:512]
            for f in frames:
                self.modes.append(f.mode)
                self.pictures.append((f.width, f.height, f.convert("RGBA").tobytes()))
        except Exception:  # noqa: BLE001 - no image, or Pillow is not installed
            self.pictures = []


def source(R: Runtime, obj: int) -> Optional[Source]:
    s = R.state.get(("image-source", obj)) if obj else None
    return s if isinstance(s, Source) else None


@libc("CGImageSourceCreateWithData", "CGImageSourceCreateWithURL", "CGImageSourceCreateWithDataProvider",
      "CGImageSourceCreateIncremental")
def _create(L):
    from .foundation_extras import data_bytes

    R, given = _R(L), L.arg(0)
    if L.stub_kind.endswith("Incremental"):
        raw = b""
    elif not given:
        return L.ret(0)
    elif L.stub_kind.endswith("URL"):
        data = R.send(R.host("NSData").addr, "dataWithContentsOfURL:", given)
        if not data:
            return L.ret(0)
        raw = data_bytes(R, data)
    else:
        raw = data_bytes(R, given) if L.stub_kind.endswith("Data") else _provider_bytes(R, given) or b""
    obj = R.alloc(R.host("__CGImageSource"))
    R.state[("image-source", obj)] = Source(raw)
    L.ret(obj)


@libc("CGImageSourceUpdateData")
def _update(L):
    from .foundation_extras import data_bytes

    R = _R(L)
    R.state[("image-source", L.arg(0))] = Source(data_bytes(R, L.arg(1)) if L.arg(1) else b"")
    L.ret(0)


@libc("CGImageSourceGetCount")
def _count(L):
    s = source(_R(L), L.arg(0))
    L.ret(len(s.pictures) if s else 0)


@libc("CGImageSourceGetPrimaryImageIndex")
def _primary(L):
    L.ret(0)


@libc("CGImageSourceGetStatus", "CGImageSourceGetStatusAtIndex")
def _status(L):
    s = source(_R(L), L.arg(0))
    L.ret(0 if s and s.pictures else -4 & 0xFFFFFFFF)     # complete, or invalid data


@libc("CGImageSourceGetType")
def _type(L):
    s = source(_R(L), L.arg(0))
    L.ret(new_string(_R(L), s.kind) if s and s.kind else 0)


def _option(R: Runtime, options: int, key: str) -> int:
    return R.send(options, "objectForKey:", new_string(R, key)) if options else 0


@libc("CGImageSourceCreateImageAtIndex")
def _image(L):
    s, i = source(_R(L), L.arg(0)), L.arg(1)
    L.ret(new_image(_R(L), *s.pictures[i]) if s and i < len(s.pictures) else 0)


@libc("CGImageSourceCreateThumbnailAtIndex")
def _thumbnail(L):
    R, s, i, options = _R(L), source(_R(L), L.arg(0)), L.arg(1), L.arg(2)
    if not s or i >= len(s.pictures):
        return L.ret(0)
    w, h, rgba = s.pictures[i]
    most = _option(R, options, "kCGImageSourceThumbnailMaxPixelSize")
    most = R.send(most, "intValue") & 0xFFFFFFFF if most else 0
    if most and max(w, h) > most:
        from PIL import Image

        k = most / max(w, h)
        im = Image.frombytes("RGBA", (w, h), rgba).resize((max(1, round(w * k)), max(1, round(h * k))))
        w, h, rgba = im.width, im.height, im.tobytes()
    L.ret(new_image(R, w, h, rgba))


@libc("CGImageSourceCopyPropertiesAtIndex", "CGImageSourceCopyProperties")
def _properties(L):
    R, s = _R(L), source(_R(L), L.arg(0))
    if not s:
        return L.ret(0)
    if L.stub_kind.endswith("Properties"):
        return L.ret(new_dictionary(R, [(new_string(R, "FileSize"), new_number(R, len(s.raw)))]))
    i = L.arg(1)
    if i >= len(s.pictures):
        return L.ret(0)
    w, h, _rgba = s.pictures[i]
    mode = s.modes[i] if i < len(s.modes) else "RGBA"
    facts = {"PixelWidth": new_number(R, w), "PixelHeight": new_number(R, h), "DPIWidth": new_number(R, s.dpi, "d"),
             "DPIHeight": new_number(R, s.dpi, "d"), "Depth": new_number(R, 8), "Orientation": new_number(R, s.orientation),
             "HasAlpha": new_number(R, mode in ("RGBA", "LA", "PA")),
             "ColorModel": new_string(R, {"L": "Gray", "LA": "Gray", "1": "Gray", "CMYK": "CMYK"}.get(mode, "RGB"))}
    L.ret(new_dictionary(R, [(new_string(R, k), v) for k, v in facts.items()]))


@libc("CGImageSourceCopyTypeIdentifiers", "CGImageDestinationCopyTypeIdentifiers")
def _types(L):
    L.ret(new_array(_R(L), [new_string(_R(L), t) for t in _FORMATS]))


# ======================================================================= destinations

class Destination:
    def __init__(self, kind: str, data: int, url: int, count: int):
        self.kind, self.data, self.url, self.count = kind, data, url, count
        self.pictures: List[tuple] = []
        self.quality: Optional[float] = None


@libc("CGImageDestinationCreateWithData", "CGImageDestinationCreateWithURL")
def _dest_create(L):
    R, where, kind = _R(L), L.arg(0), py_str(_R(L), L.arg(1)) if L.arg(1) else ""
    if not where or kind not in _FORMATS:
        return L.ret(0)
    obj, url = R.alloc(R.host("__CGImageDestination")), L.stub_kind.endswith("URL")
    R.state[("image-destination", obj)] = Destination(kind, 0 if url else where, where if url else 0, L.arg(2))
    L.ret(obj)


def _quality(R: Runtime, d: Destination, properties: int) -> None:
    n = _option(R, properties, "kCGImageDestinationLossyCompressionQuality")
    if n:
        d.quality = R.send(n, "doubleValue", float_result=True)


@libc("CGImageDestinationAddImage", "CGImageDestinationAddImageFromSource")
def _dest_add(L):
    R, d = _R(L), _R(L).state.get(("image-destination", L.arg(0)))
    if d is None:
        return L.ret(0)
    if L.stub_kind.endswith("Source"):
        s, i, properties = source(R, L.arg(1)), L.arg(2), L.arg(3)
        px = s.pictures[i] if s and i < len(s.pictures) else None
    else:
        image, properties = L.arg(1), L.arg(2)
        px = (image_rgba(R, image) if R.is_kind(image, "NSImage") else pixels(R, image)) if image else None
    if px:
        d.pictures.append(px)
    _quality(R, d, properties)
    L.ret(0)


@libc("CGImageDestinationSetProperties")
def _dest_properties(L):
    d = _R(L).state.get(("image-destination", L.arg(0)))
    if d is not None:
        _quality(_R(L), d, L.arg(1))
    L.ret(0)


@libc("CGImageDestinationFinalize")
def _dest_finalize(L):
    from .foundation_extras import new_data

    R, d = _R(L), _R(L).state.get(("image-destination", L.arg(0)))
    raw = _encoded(d) if d is not None and d.pictures else b""
    if not raw:
        return L.ret(0)
    data = new_data(R, raw)
    if d.data:
        R.send(d.data, "setData:", data)
        return L.ret(1)
    L.ret(R.send(data, "writeToURL:atomically:", d.url, 1) & 0xFF)


def _encoded(d: Destination) -> bytes:
    from PIL import Image

    fmt, out = _FORMATS[d.kind], io.BytesIO()
    frames = [Image.frombytes("RGBA", (w, h), bytes(rgba)) for w, h, rgba in d.pictures]
    if fmt in ("JPEG", "BMP"):
        frames = [Image.alpha_composite(Image.new("RGBA", f.size, (255, 255, 255, 255)), f).convert("RGB") for f in frames]
    more = {"quality": int(max(1, min(95, d.quality * 100)))} if fmt == "JPEG" and d.quality is not None else {}
    if len(frames) > 1 and fmt in ("TIFF", "GIF", "PNG"):
        more.update(save_all=True, append_images=frames[1:])
    try:
        frames[0].save(out, fmt, **more)
    except (OSError, KeyError, ValueError):
        return b""
    return out.getvalue()

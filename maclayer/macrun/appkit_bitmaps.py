"""Image representations: NSBitmapImageRep over pixels the program can read and write, drawing into one,
views drawn into one, NSCustomImageRep, PDF pages, and the representations an NSImage is made of."""

from __future__ import annotations

import io
from typing import List, Optional, Tuple

from . import appkit
from .appkit import rect_args, view
from .appkit_extras import APPKIT_MODULES, _decode, _img, _new_image, ImageState, image_rgba
from .appkit_drawing import Drawing, bitmap_drawing
from .coregraphics_image import ALPHA_FIRST, ALPHA_LAST, ALPHA_NONE, ALPHA_PREMUL_FIRST, ALPHA_PREMUL_LAST, Bitmap, Format, \
    new_image, pixels, to_rgba
from .foundation import new_array, new_string, py_str
from .foundation_collections import _items
from .objc import Runtime, call_block, classmethod_, host_class, method

APPKIT_MODULES.add("appkit_bitmaps")
FIRST, STRAIGHT, FLOATS = 1, 2, 4                         # NSBitmapFormat: alpha first, not premultiplied, floats
TIFF, BMP, GIF, JPEG, PNG, JPEG2000 = range(6)            # NSBitmapImageFileType
FORMATS = {TIFF: "TIFF", BMP: "BMP", GIF: "GIF", JPEG: "JPEG", PNG: "PNG", JPEG2000: "JPEG2000"}

for _name in ("NSCustomImageRep", "NSPDFImageRep", "NSCIImageRep", "NSEPSImageRep"):
    host_class(_name, "NSImageRep")


class Rep:
    """What one representation shows. The pixels are the program's buffer when there is one."""

    def __init__(self, size: Tuple[float, float] = (0.0, 0.0)):
        self.size = size
        self.wide = self.high = 0
        self.fmt: Optional[Format] = None
        self.data = 0                                     # the buffer, and whether it is ours to make
        self.image = 0                                    # an NSImage or CGImage it stands for
        self.rgba: Optional[bytes] = None
        self.bitmap: Optional[Bitmap] = None              # being drawn into
        self.space = "NSCalibratedRGBColorSpace"
        self.straight = True
        self.draw: Optional[tuple] = None                 # a custom one: ("selector", sel, delegate) or ("block", b, flipped)
        self.pdf: Optional[bytes] = None
        self.page = 0


def rep(R: Runtime, obj: int) -> Rep:
    r = R.state.get(("rep", obj))
    if r is None:
        r = R.state[("rep", obj)] = Rep()
        image = R.state.get(obj)
        if isinstance(image, int) and image:              # made by -representations of an image from a file
            r.image, r.size = image, _img(R, image).size
            px = image_rgba(R, image)
            if px:
                r.wide, r.high = px[0], px[1]
    return r


def new_rep(R: Runtime, width: int, height: int, rgba: bytes, size=None, cls: str = "NSBitmapImageRep") -> int:
    obj = R.alloc(R.host(cls))
    r = R.state[("rep", obj)] = Rep(size or (float(width), float(height)))
    r.wide, r.high, r.rgba = width, height, rgba
    return obj


def pdf_page(data: bytes, page: int, width: int, height: int) -> Optional[bytes]:
    """A page of a PDF as pixels (RGBA), when pypdfium2 is installed."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return None
    try:
        doc = pdfium.PdfDocument(data)
        p = doc[page]
        w, h = p.get_size()
        im = p.render(scale=max(width / w, height / h), fill_color=(0, 0, 0, 0), rev_byteorder=True,
                      maybe_alpha=True).to_pil().convert("RGBA")
        return im.resize((width, height)).tobytes() if im.size != (width, height) else im.tobytes()
    except Exception:  # noqa: BLE001 - a damaged file
        return None


def rep_pixels(R: Runtime, obj: int) -> Optional[Tuple[int, int, bytes]]:
    """(width, height, straight RGBA) of a representation, as it is now."""
    r = rep(R, obj)
    if r.data and r.fmt is not None:
        if r.bitmap is not None:
            r.bitmap.flush()
        got = to_rgba(bytes(R.m.read(r.data, r.fmt.bpr * r.fmt.height)), r.fmt)
        return (r.wide, r.high, got) if got else None
    if r.rgba is not None:
        return r.wide, r.high, r.rgba
    if r.image:
        return image_rgba(R, r.image) if R.is_kind(r.image, "NSImage") else pixels(R, r.image)
    w, h = (max(1, int(round(n * 2))) for n in r.size)
    if r.pdf is not None:
        got = pdf_page(r.pdf, r.page, w, h)
        return (w, h, got) if got else None
    if w * h > 16_000_000:
        return None
    d = bitmap_drawing(R, w, h, bool(r.draw and r.draw[0] == "block" and r.draw[2]))
    a, b, c, e, tx, ty = d.ctx.gs.ctm
    d.ctx.gs.ctm = (a * 2, b * 2, c * 2, e * 2, tx, ty)
    with appkit.drawing(R, d):
        if r.draw and r.draw[0] == "block":
            call_block(R, r.draw[1], fargs=(0.0, 0.0, *r.size))
        elif r.draw:
            R.send(r.draw[2], r.draw[1], obj)
        elif R.class_of(obj).guest:
            R.send(obj, "draw")                           # the program's own kind of representation
    d.ctx.finish()
    return w, h, d.ctx.bitmap.img.tobytes()


def _need_buffer(R: Runtime, obj: int) -> Rep:
    """Give a representation a buffer the program can reach, holding its pixels."""
    from .coregraphics_image import from_rgba

    r = rep(R, obj)
    if not r.data:
        px = rep_pixels(R, obj)
        w, h, rgba = px or (max(1, r.wide), max(1, r.high), bytes(4 * max(1, r.wide) * max(1, r.high)))
        r.wide, r.high = w, h
        r.fmt = Format(w, h, 8, 32, 4 * w, ALPHA_PREMUL_LAST, 3)
        r.data = R.m.libc.malloc_(4 * w * h)
        R.m.write(r.data, from_rgba(rgba, r.fmt) or bytes(4 * w * h))
        r.straight = False
    elif r.bitmap is not None:
        r.bitmap.flush()
    return r


# ======================================================================= making them

@method("NSBitmapImageRep", "initWithBitmapDataPlanes:pixelsWide:pixelsHigh:bitsPerSample:samplesPerPixel:hasAlpha:"
        "isPlanar:colorSpaceName:bytesPerRow:bitsPerPixel:",
        "initWithBitmapDataPlanes:pixelsWide:pixelsHigh:bitsPerSample:samplesPerPixel:hasAlpha:isPlanar:"
        "colorSpaceName:bitmapFormat:bytesPerRow:bitsPerPixel:")
def _init_planes(R, obj, sel):
    planes, wide, high, bits, samples, alpha = R.x(2), R.x(3), R.x(4), R.x(5), R.x(6), R.x(7) & 0xFF
    sp = R.m.sp                                           # isPlanar takes one byte, the rest eight each
    space = R.m.u64(sp + 8)
    bitmap_format = R.m.u64(sp + 16) if "bitmapFormat" in sel else 0
    at = sp + 24 if "bitmapFormat" in sel else sp + 16
    stride, depth = R.m.u64(at), R.m.u64(at + 8)
    if not wide or not high or bits != 8 or samples not in (1, 2, 3, 4) or R.m.u8(sp):
        import sys

        if wide and high:
            sys.stderr.write(f"[appkit] a bitmap of {samples} x {bits} bits{' in planes' * bool(R.m.u8(sp))} is not "
                             "supported\n")
        return R.ret(0)
    r = R.state[("rep", obj)] = Rep((float(wide), float(high)))
    colors = samples - (1 if alpha else 0)
    kind = ALPHA_NONE if not alpha else (ALPHA_FIRST if bitmap_format & STRAIGHT else ALPHA_PREMUL_FIRST) if \
        bitmap_format & FIRST else ALPHA_LAST if bitmap_format & STRAIGHT else ALPHA_PREMUL_LAST
    r.fmt = Format(wide, high, bits, depth or bits * samples, stride, kind, 1 if colors == 1 else 3)
    r.wide, r.high, r.straight = wide, high, bool(bitmap_format & STRAIGHT)
    r.space = py_str(R, space) if space else r.space
    size = r.fmt.bpr * high
    r.data = R.m.u64(planes) if planes else 0
    if not r.data:
        r.data = R.m.libc.malloc_(size)
        R.m.write(r.data, bytes(size))
    R.ret(obj)


@method("NSBitmapImageRep", "initWithCGImage:")
def _init_cg(R, obj, sel):
    px = image_rgba(R, R.x(2)) if R.x(2) and R.is_kind(R.x(2), "NSImage") else pixels(R, R.x(2)) if R.x(2) else None
    if px is None:
        return R.ret(0)
    r = R.state[("rep", obj)] = Rep((float(px[0]), float(px[1])))
    r.wide, r.high, r.rgba = px
    R.ret(obj)


def _from_data(R: Runtime, obj: int, raw: bytes) -> bool:
    px = _decode(raw)
    if px is None:
        return False
    r = R.state[("rep", obj)] = Rep((px[0] / px[3], px[1] / px[3]))
    r.wide, r.high, r.rgba = px[:3]
    return True


@method("NSBitmapImageRep", "initWithData:")
def _init_data(R, obj, sel):
    from .foundation_extras import data_bytes

    R.ret(obj if R.x(2) and _from_data(R, obj, data_bytes(R, R.x(2))) else 0)


@classmethod_("NSBitmapImageRep", "imageRepWithData:")
@classmethod_("NSImageRep", "imageRepWithData:")
def _with_data(R, cls, sel):
    from .foundation_extras import data_bytes

    raw = data_bytes(R, R.x(2)) if R.x(2) else b""
    if raw[:5] == b"%PDF-":
        return R.ret(pdf_reps(R, raw)[0])
    obj = R.alloc(R.host("NSBitmapImageRep"))
    R.ret(obj if _from_data(R, obj, raw) else 0)


@classmethod_("NSBitmapImageRep", "imageRepsWithData:")
@classmethod_("NSPDFImageRep", "imageRepsWithData:")
def _all_with_data(R, cls, sel):
    one = R.send(cls, "imageRepWithData:", R.x(2))
    R.ret(new_array(R, [one] if one else []))


@classmethod_("NSImageRep", "imageRepWithContentsOfFile:", "imageRepWithContentsOfURL:", "imageRepsWithContentsOfFile:",
              "imageRepsWithContentsOfURL:")
def _with_file(R, cls, sel):
    data = R.send(R.host("NSData").addr, "dataWithContentsOf" + ("File:" if "File" in sel else "URL:"), R.x(2))
    one = R.send(cls, "imageRepWithData:", data) if data else 0
    R.ret(new_array(R, [one] if one else []) if "Reps" in sel else one)


def pdf_reps(R: Runtime, raw: bytes) -> List[int]:
    obj = R.alloc(R.host("NSPDFImageRep"))
    r = R.state[("rep", obj)] = Rep((612.0, 792.0))
    r.pdf = raw
    try:
        import pypdfium2 as pdfium

        r.size = tuple(float(n) for n in pdfium.PdfDocument(raw)[0].get_size())
    except Exception:  # noqa: BLE001 - not installed, or a damaged file
        pass
    return [obj]


@method("NSPDFImageRep", "initWithData:")
def _pdf_init(R, obj, sel):
    from .foundation_extras import data_bytes

    raw = data_bytes(R, R.x(2)) if R.x(2) else b""
    if raw[:5] != b"%PDF-":
        return R.ret(0)
    R.state[("rep", obj)] = R.state[("rep", pdf_reps(R, raw)[0])]
    R.ret(obj)


@method("NSPDFImageRep", "pageCount", "currentPage")
def _pdf_count(R, obj, sel):
    r = rep(R, obj)
    if sel == "currentPage":
        return R.ret(r.page)
    try:
        import pypdfium2 as pdfium

        R.ret(len(pdfium.PdfDocument(r.pdf)))
    except Exception:  # noqa: BLE001
        R.ret(1)


@method("NSPDFImageRep", "setCurrentPage:")
def _pdf_page(R, obj, sel):
    rep(R, obj).page = R.x(2)


@method("NSPDFImageRep", "bounds")
def _pdf_bounds(R, obj, sel):
    R.ret_d(0.0, 0.0, *rep(R, obj).size)


@method("NSPDFImageRep", "PDFRepresentation")
def _pdf_data(R, obj, sel):
    from .foundation_extras import new_data

    R.ret(new_data(R, rep(R, obj).pdf or b""))


@method("NSCustomImageRep", "initWithDrawSelector:delegate:")
def _custom_selector(R, obj, sel):
    rep(R, obj).draw = ("selector", R.sel_name(R.x(2)), R.x(3))
    R.ret(obj)


@method("NSCustomImageRep", "initWithSize:flipped:drawingHandler:")
def _custom_block(R, obj, sel):
    size, flipped, block = (R.d(0), R.d(1)), bool(R.x(2) & 0xFF), R.x(3)
    r = rep(R, obj)
    r.size, r.draw = size, ("block", R.m.call(R.m.stub_for("__Block_copy"), block), flipped)
    R.ret(obj)


@method("NSImageRep", "init")
def _rep_init(R, obj, sel):
    rep(R, obj)
    R.ret(obj)


@method("NSImageRep", "copy", "copyWithZone:")
def _rep_copy(R, obj, sel):
    if sel == "copy":
        return R.ret(R.send(obj, "copyWithZone:", 0))
    c, old = R.class_of(obj), rep(R, obj)
    new = R.alloc(c)
    if c.instance_size > 8:
        R.m.write(new + 8, bytes(R.m.read(obj + 8, c.instance_size - 8)))
    r = R.state[("rep", new)] = Rep()
    r.__dict__.update(old.__dict__)
    r.bitmap = None
    if old.data and old.fmt is not None:
        size = old.fmt.bpr * old.fmt.height
        r.data = R.m.libc.malloc_(size)
        if old.bitmap is not None:
            old.bitmap.flush()
        R.m.write(r.data, bytes(R.m.read(old.data, size)))
    R.ret(new)


# ======================================================================= what they are

@method("NSImageRep", "size")
def _size(R, obj, sel):
    R.ret_d(*rep(R, obj).size)


@method("NSImageRep", "setSize:")
def _set_size(R, obj, sel):
    rep(R, obj).size = (R.d(0), R.d(1))


@method("NSImageRep", "pixelsWide", "pixelsHigh", "bitsPerSample", "hasAlpha", "isOpaque", "colorSpaceName",
        "bitsPerPixel", "bytesPerRow", "samplesPerPixel", "isPlanar", "numberOfPlanes", "bytesPerPlane", "bitmapFormat",
        "layoutDirection")
def _facts(R, obj, sel):
    r = rep(R, obj)
    if sel == "colorSpaceName":
        return R.ret(new_string(R, r.space))
    f = r.fmt or Format(r.wide, r.high, 8, 32, 4 * r.wide, ALPHA_PREMUL_LAST, 3)
    alpha = f.alpha not in (ALPHA_NONE,)
    samples = f.bpp // 8 if f.alpha != ALPHA_NONE else min(f.bpp // 8, f.components)
    R.ret(int({"pixelsWide": r.wide, "pixelsHigh": r.high, "bitsPerSample": f.bpc, "hasAlpha": alpha, "isOpaque": not alpha,
               "bitsPerPixel": f.bpp, "bytesPerRow": f.bpr, "samplesPerPixel": samples, "numberOfPlanes": 1,
               "bytesPerPlane": f.bpr * f.height,
               "bitmapFormat": (FIRST if f.alpha in (ALPHA_FIRST, ALPHA_PREMUL_FIRST) else 0) |
               (STRAIGHT if f.alpha in (ALPHA_FIRST, ALPHA_LAST) else 0)}.get(sel, 0)))


@method("NSImageRep", "setPixelsWide:", "setPixelsHigh:", "setAlpha:", "setOpaque:", "setBitsPerSample:",
        "setColorSpaceName:", "setLayoutDirection:", "setProperty:withValue:")
def _set_facts(R, obj, sel):
    if sel.startswith("setPixels"):
        setattr(rep(R, obj), "wide" if sel.endswith("Wide:") else "high", R.x(2))


@method("NSBitmapImageRep", "colorSpace")
def _color_space(R, obj, sel):
    R.ret(R.send(R.host("NSColorSpace").addr, "sRGBColorSpace"))


@method("NSBitmapImageRep", "valueForProperty:")
def _property(R, obj, sel):
    R.ret(0)


@method("NSBitmapImageRep", "bitmapImageRepByConvertingToColorSpace:renderingIntent:",
        "bitmapImageRepByRetaggingWithColorSpace:")
def _same(R, obj, sel):
    R.ret(obj)                                            # every picture here is sRGB


@method("NSBitmapImageRep", "bitmapData")
def _data(R, obj, sel):
    R.ret(_need_buffer(R, obj).data)


@method("NSBitmapImageRep", "getBitmapDataPlanes:")
def _planes(R, obj, sel):
    out = R.x(2)
    data = _need_buffer(R, obj).data
    for i in range(5):
        R.m.put_u64(out + 8 * i, data if i == 0 else 0)


# ======================================================================= pixels

@method("NSBitmapImageRep", "colorAtX:y:")
def _color_at(R, obj, sel):
    x, y = R.x(2), R.x(3)
    px = rep_pixels(R, obj)
    if px is None or x >= px[0] or y >= px[1]:
        return R.ret(0)
    at = 4 * (y * px[0] + x)
    R.ret(appkit._color(R, tuple(c / 255.0 for c in px[2][at:at + 4])))


@method("NSBitmapImageRep", "setColor:atX:y:")
def _set_color_at(R, obj, sel):
    color, x, y = R.x(2), R.x(3), R.x(4)
    r = _need_buffer(R, obj)
    if x >= r.wide or y >= r.high:
        return
    rgba = [max(0.0, min(1.0, c)) for c in R.state.get(color, (0.0, 0.0, 0.0, 1.0))]
    order, alpha = r.fmt.order() or "RGBA", rgba[3]
    if r.fmt.premultiplied:
        rgba = [c * alpha for c in rgba[:3]] + [alpha]
    grey = 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2]
    R.m.write(r.data + y * r.fmt.bpr + x * len(order), bytes(
        int(round(255 * (grey if ch == "L" else rgba["RGBA".index(ch)]))) if ch in "RGBAL" else 255 for ch in order))
    _refresh(r)


@method("NSBitmapImageRep", "getPixel:atX:y:", "setPixel:atX:y:")
def _pixel(R, obj, sel):
    values, x, y = R.x(2), R.x(3), R.x(4)
    r = _need_buffer(R, obj)
    n = len(r.fmt.order() or "RGBA")
    at = r.data + y * r.fmt.bpr + x * n
    if sel.startswith("get"):
        for i, c in enumerate(R.m.read(at, n)):
            R.m.put_u64(values + 8 * i, c)
    else:
        R.m.write(at, bytes(R.m.u64(values + 8 * i) & 0xFF for i in range(n)))
        _refresh(r)


def _refresh(r: Rep) -> None:
    r.bitmap = None                                       # (a context still open for it would hold the old pixels)


# ======================================================================= as files

def encoded(px, kind: int, quality: Optional[float] = None) -> bytes:
    try:
        from PIL import Image
    except ImportError:
        return b""
    im, fmt, out = Image.frombytes("RGBA", (px[0], px[1]), bytes(px[2])), FORMATS.get(kind, "PNG"), io.BytesIO()
    if fmt in ("JPEG", "BMP"):
        under = Image.new("RGB", im.size, (255, 255, 255))
        under.paste(im, mask=im.getchannel("A"))
        im = under
    more = {"quality": int(max(1, min(95, quality * 100)))} if fmt == "JPEG" and quality is not None else {}
    try:
        im.save(out, fmt, **more)
    except (OSError, KeyError):
        return b""
    return out.getvalue()


def _quality(R: Runtime, properties: int) -> Optional[float]:
    n = R.send(properties, "objectForKey:", new_string(R, "NSImageCompressionFactor")) if properties else 0
    return R.send(n, "doubleValue", float_result=True) if n else None


@method("NSBitmapImageRep", "representationUsingType:properties:", "TIFFRepresentation",
        "TIFFRepresentationUsingCompression:factor:")
def _as_file(R, obj, sel):
    from .foundation_extras import new_data

    kind, quality = (R.x(2), _quality(R, R.x(3))) if sel.startswith("rep") else (TIFF, None)
    px = rep_pixels(R, obj)
    R.ret(new_data(R, encoded(px, kind, quality)) if px else 0)


@classmethod_("NSBitmapImageRep", "representationOfImageRepsInArray:usingType:properties:",
              "TIFFRepresentationOfImageRepsInArray:", "TIFFRepresentationOfImageRepsInArray:usingCompression:factor:")
def _all_as_file(R, cls, sel):
    from .foundation_extras import new_data

    reps, kind = _items(R, R.x(2)), R.x(3) if sel.startswith("rep") else TIFF
    px = rep_pixels(R, reps[0]) if reps else None
    R.ret(new_data(R, encoded(px, kind)) if px else 0)


@method("NSImageRep", "CGImageForProposedRect:context:hints:")
@method("NSBitmapImageRep", "CGImage")
def _cg_image(R, obj, sel):
    px = rep_pixels(R, obj)
    R.ret(new_image(R, *px) if px else 0)


# ======================================================================= drawing them, and into them

def _draw(R: Runtime, obj: int, rect, src=(0.0, 0.0, 0.0, 0.0), alpha: float = 1.0, upright: bool = False,
          operation: int = 2) -> None:
    from .appkit_extras import _part
    from .gui import mixing

    d = appkit.app_state(R).drawing
    px = rep_pixels(R, obj) if d.ctx.painter is not None else None
    if px is not None and alpha > 0:
        with d.ctx.blending(mixing.operation(operation) or d.ctx.gs.blend):
            d.ctx.image(rect, *_part(px, rep(R, obj).size, src), alpha, upside_down=upright and d.flipped)


@method("NSImageRep", "draw")
def _draw_self(R, obj, sel):
    if not R.class_of(obj).guest:                         # (a program's own class that did not override it: nothing)
        _draw(R, obj, (0.0, 0.0, *rep(R, obj).size))
    R.ret(1)


@method("NSImageRep", "drawAtPoint:")
def _draw_at(R, obj, sel):
    _draw(R, obj, (R.d(0), R.d(1), *rep(R, obj).size))
    R.ret(1)


@method("NSImageRep", "drawInRect:")
def _draw_in(R, obj, sel):
    _draw(R, obj, rect_args(R))
    R.ret(1)


@method("NSImageRep", "drawInRect:fromRect:operation:fraction:respectFlipped:hints:")
def _draw_part(R, obj, sel):
    import struct

    fraction = struct.unpack("<d", R.m.read(R.m.sp, 8))[0]
    _draw(R, obj, rect_args(R), rect_args(R, 4), max(0.0, min(1.0, fraction)), bool(R.x(3) & 0xFF), R.x(2))
    R.ret(1)


@classmethod_("NSGraphicsContext", "graphicsContextWithBitmapImageRep:")
def _gc_bitmap(R, cls, sel):
    r = _need_buffer(R, R.x(2)) if R.x(2) else None
    if r is None:
        return R.ret(0)
    r.bitmap = Bitmap(R, r.fmt, r.data, False)
    c = r.bitmap.context()
    if r.size[0] and r.size[1] and r.size != (r.wide, r.high):          # drawn in points
        a, b, cc, d, tx, ty = c.gs.ctm
        kx, ky = r.wide / r.size[0], r.high / r.size[1]
        c.gs.ctm = (a * kx, b * kx, cc * ky, d * ky, tx, ty)
    obj, handle = R.alloc(R.by_addr[cls]), R.alloc(R.host("__CGContext"))
    R.state[handle] = c
    R.state[("gc", obj)] = Drawing(c, None, False, handle, obj)
    R.ret(obj)


@method("NSView", "bitmapImageRepForCachingDisplayInRect:")
def _for_caching(R, obj, sel):
    w, h = max(1, int(round(R.d(2)))), max(1, int(round(R.d(3))))
    R.ret(new_rep(R, w, h, bytes(4 * w * h)))


def picture_of(R: Runtime, obj: int, rect, itself: bool = True) -> Tuple[int, int, bytes]:
    """A part of a view with everything in it, as pixels. itself=False: only what is in it."""
    from PIL import Image, ImageDraw

    from .gui.image import PilPainter

    v = view(R, obj)
    x, y, w, h = rect
    if not v.flipped:
        y = v.frame[3] - y - h                            # from the top
    im = Image.new("RGBA", (max(1, int(round(w))), max(1, int(round(h)))), (0, 0, 0, 0))
    appkit.gui(R).compose_views(list(appkit.shown_views(R, obj)), PilPainter(ImageDraw.Draw(im), -x, v.above - y),
                               skip=lambda one: one is v and not itself)
    return im.width, im.height, im.tobytes()


@method("NSView", "cacheDisplayInRect:toBitmapImageRep:")
def _cache(R, obj, sel):
    from .coregraphics_image import from_rgba

    rect, target = rect_args(R), R.x(2)
    r = rep(R, target)
    w, h, rgba = picture_of(R, obj, rect)
    if (w, h) != (r.wide, r.high) and r.wide and r.high:
        from PIL import Image

        rgba = Image.frombytes("RGBA", (w, h), rgba).resize((r.wide, r.high)).tobytes()
    if r.data:
        R.m.write(r.data, from_rgba(rgba, r.fmt) or b"")
        _refresh(r)
    else:
        r.rgba = rgba


@method("NSBitmapImageRep", "initWithFocusedViewRect:")
def _init_focused(R, obj, sel):
    rect, d = rect_args(R), appkit.app_state(R).drawing
    b = d.ctx.bitmap
    if d.view is not None:
        px = picture_of(R, d.view.obj, rect)
    elif b is not None:                                   # an image that has the focus
        x, y, w, h = (int(round(n)) for n in rect)
        im = b.img.crop((x, b.img.height - y - h, x + w, b.img.height - y))
        px = (im.width, im.height, im.tobytes())
    else:
        return R.ret(0)
    r = R.state[("rep", obj)] = Rep((rect[2], rect[3]))
    r.wide, r.high, r.rgba = px
    R.ret(obj)


@method("NSView", "displayRectIgnoringOpacity:inContext:")
def _display_in(R, obj, sel):
    from .appkit_drawing import drawing_of

    rect, d = rect_args(R), drawing_of(R, R.x(2))
    if d is None:
        return
    w, h, rgba = picture_of(R, obj, rect)
    d.ctx.image(rect, w, h, rgba, 1.0, upside_down=d.flipped)


@method("NSView", "dataWithEPSInsideRect:")
def _as_pdf(R, obj, sel):
    from PIL import Image

    from .foundation_extras import new_data

    w, h, rgba = picture_of(R, obj, rect_args(R))
    im, out = Image.frombytes("RGBA", (w, h), rgba), io.BytesIO()
    page = Image.new("RGB", im.size, (255, 255, 255))
    page.paste(im, mask=im.getchannel("A"))
    page.save(out, "PDF", resolution=72.0)
    R.ret(new_data(R, out.getvalue()))


# ======================================================================= an image's representations

def _reps(R: Runtime, obj: int) -> List[int]:
    held = R.state.get(("image-reps", obj))
    if held is None:
        held = []
        st = _img(R, obj)
        if st.rgba is not None or st.path or st.data or st.rendition is not None or st.handler or st.symbol:
            one = R.alloc(R.host("NSBitmapImageRep"))
            r = R.state[("rep", one)] = Rep(st.size)
            r.image = obj
            px = image_rgba(R, obj)
            if px:
                r.wide, r.high = px[0], px[1]
            held = [one]
        R.state[("image-reps", obj)] = held
    return held


def _show_reps(R: Runtime, obj: int) -> None:
    """An image shows the most detailed of the representations it was given."""
    st = _img(R, obj)
    own = [i for i in R.state.get(("image-reps", obj), []) if rep(R, i).image != obj]
    if not own:
        return
    best = max(own, key=lambda i: rep(R, i).wide * rep(R, i).high)
    if not st.size[0] or not st.size[1]:
        st.size = rep(R, best).size
    st.rgba, st.loaded, st.pending = None, True, best


@method("NSImage", "addRepresentation:", "addRepresentations:")
def _add_rep(R, obj, sel):
    new = [R.x(2)] if sel == "addRepresentation:" else _items(R, R.x(2))
    _reps(R, obj).extend(i for i in new if i)
    _show_reps(R, obj)


@method("NSImage", "removeRepresentation:")
def _remove_rep(R, obj, sel):
    held = _reps(R, obj)
    if R.x(2) in held:
        held.remove(R.x(2))
        _show_reps(R, obj)


@method("NSImage", "representations")
def _get_reps(R, obj, sel):
    R.ret(new_array(R, list(_reps(R, obj))))


@method("NSImage", "bestRepresentationForRect:context:hints:", "bestRepresentationForDevice:")
def _best_rep(R, obj, sel):
    held, want = _reps(R, obj), R.d(2) if "Rect" in sel else 0.0
    enough = [i for i in held if rep(R, i).wide >= want]
    R.ret(min(enough, key=lambda i: rep(R, i).wide) if enough else
          max(held, key=lambda i: rep(R, i).wide) if held else 0)


@method("NSImage", "isValid")
def _valid(R, obj, sel):
    R.ret(int(bool(_reps(R, obj))))


@classmethod_("NSImage", "imageWithCGImage:")
def _image_with_cg(R, cls, sel):
    px = pixels(R, R.x(2)) if R.x(2) else None
    st = ImageState("", (float(px[0]), float(px[1])) if px else (0.0, 0.0))
    if px:
        st.rgba, st.loaded = px, True
    R.ret(_new_image(R, st))

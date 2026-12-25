"""CoreGraphics images: CGImage, CGDataProvider, bitmap contexts and CGContextDrawImage.

A CGImage here is an object whose state is appkit_extras.ImageState with its pixels decoded (straight
RGBA, top row first), the same state an NSImage has, so NSImage and CGImage hand pixels to each other
freely. A bitmap context is a CGContext (graphics.ContextData) whose drawing goes to a Pillow image
instead of the window; its pixels are copied out to the program's buffer in the format it asked for
(premultiplied or not, alpha first or last, either byte order, or 8-bit gray).
"""

from __future__ import annotations

import math
from typing import Optional, Tuple

from . import coregraphics as cg
from .appkit_extras import ImageState, _decode, image_rgba
from .foundation import py_str
from .graphics import ContextData
from .libsystem import libc
from .objc import Runtime, host_class

host_class("__CGImage", "NSObject")
host_class("__CGDataProvider", "NSObject")

# CGImageAlphaInfo
ALPHA_NONE, ALPHA_PREMUL_LAST, ALPHA_PREMUL_FIRST, ALPHA_LAST, ALPHA_FIRST = 0, 1, 2, 3, 4
ALPHA_SKIP_LAST, ALPHA_SKIP_FIRST, ALPHA_ONLY = 5, 6, 7
ALPHA_MASK = 0x1F
ORDER_MASK = 0x7000
ORDER_16_LITTLE, ORDER_32_LITTLE = 0x1000, 0x2000


def _R(L) -> Runtime:
    return L.m.objc


# ======================================================================= pixel formats

class Format:
    """A bitmap layout: bits per component and pixel, row stride and CGBitmapInfo."""

    def __init__(self, width: int, height: int, bpc: int, bpp: int, bpr: int, info: int, components: int):
        self.width, self.height = width, height
        self.bpc, self.bpp = bpc or 8, bpp or 32
        self.bpr = bpr or (width * self.bpp + 7) // 8
        self.info = info
        self.components = components      # color components (1 gray, 3 RGB)

    @property
    def alpha(self) -> int:
        return self.info & ALPHA_MASK

    def order(self) -> Optional[str]:
        """The channels in memory, one letter a byte: R G B A, X (ignored), L (gray); None if unsupported."""
        if self.bpc != 8:
            return None
        a = self.alpha
        if self.components == 1 or self.bpp == 8 or a == ALPHA_ONLY:
            if self.bpp == 8:
                return "A" if a == ALPHA_ONLY else "L"
            if self.bpp == 16:
                return {ALPHA_PREMUL_LAST: "LA", ALPHA_LAST: "LA", ALPHA_PREMUL_FIRST: "AL", ALPHA_FIRST: "AL",
                        ALPHA_SKIP_LAST: "LX", ALPHA_SKIP_FIRST: "XL"}.get(a, None)
            return None
        if self.bpp == 24:
            return "RGB"
        if self.bpp != 32:
            return None
        base = {ALPHA_PREMUL_LAST: "RGBA", ALPHA_LAST: "RGBA", ALPHA_PREMUL_FIRST: "ARGB", ALPHA_FIRST: "ARGB",
                ALPHA_SKIP_LAST: "RGBX", ALPHA_SKIP_FIRST: "XRGB", ALPHA_NONE: "RGBX"}.get(a)
        if base and self.info & ORDER_MASK == ORDER_32_LITTLE:
            base = base[::-1]
        return base

    @property
    def premultiplied(self) -> bool:
        return self.alpha in (ALPHA_PREMUL_LAST, ALPHA_PREMUL_FIRST)


def to_rgba(raw: bytes, fmt: Format) -> Optional[bytes]:
    """Pixels in fmt to straight RGBA, top row first."""
    order = fmt.order()
    if order is None:
        return None
    w, h, n = fmt.width, fmt.height, len(order)
    rows = bytearray()
    for y in range(h):
        rows += raw[y * fmt.bpr:y * fmt.bpr + w * n].ljust(w * n, b"\0")
    out = bytearray(b"\xff" * (4 * w * h))
    for i, ch in enumerate(order):
        src = rows[i::n]
        if ch == "L":
            out[0::4] = src
            out[1::4] = src
            out[2::4] = src
        elif ch in "RGBA":
            out["RGBA".index(ch)::4] = src
    if order == "A":
        out[0::4] = bytes(w * h)
        out[1::4] = bytes(w * h)
        out[2::4] = bytes(w * h)
    if fmt.premultiplied:
        from PIL import Image
        out = bytearray(Image.frombytes("RGBa", (w, h), bytes(out)).convert("RGBA").tobytes())
    return bytes(out)


def from_rgba(rgba: bytes, fmt: Format) -> Optional[bytes]:
    """Straight RGBA (top row first) to fmt's layout, rows padded to its stride."""
    order = fmt.order()
    if order is None:
        return None
    w, h, n = fmt.width, fmt.height, len(order)
    if fmt.premultiplied:
        from PIL import Image
        rgba = Image.frombytes("RGBA", (w, h), rgba).convert("RGBa").tobytes()
    src = memoryview(rgba)
    packed = bytearray(w * h * n)
    for i, ch in enumerate(order):
        if ch in "RGBA":
            packed[i::n] = src["RGBA".index(ch)::4]
        elif ch == "L":
            r, g, b = src[0::4], src[1::4], src[2::4]
            packed[i::n] = bytes((299 * x + 587 * y + 114 * z) // 1000 for x, y, z in zip(r, g, b))
        else:
            packed[i::n] = b"\xff" * (w * h)
    if fmt.bpr == w * n:
        return bytes(packed)
    out = bytearray(fmt.bpr * h)
    for y in range(h):
        out[y * fmt.bpr:y * fmt.bpr + w * n] = packed[y * w * n:(y + 1) * w * n]
    return bytes(out)


def _components(R: Runtime, space: int) -> int:
    if not space:
        return 1                      # no color space: an alpha-only or gray mask
    st = R.state.get(space)
    return st if isinstance(st, int) and st in (1, 3, 4) else 3


# ======================================================================= CGImage

def new_image(R: Runtime, width: int, height: int, rgba: bytes) -> int:
    obj = R.alloc(R.host("__CGImage"))
    st = ImageState("", (float(width), float(height)))
    st.rgba = (width, height, rgba)
    st.loaded = True
    R.state[obj] = st
    return obj


def pixels(R: Runtime, image: int) -> Optional[Tuple[int, int, bytes]]:
    if not image or not isinstance(R.state.get(image), ImageState):
        return None
    return image_rgba(R, image)


@libc("CGImageCreate")
def _image_create(L):
    R = _R(L)
    fmt = Format(L.arg(0), L.arg(1), L.arg(2), L.arg(3), L.arg(4), L.arg(6) & 0xFFFFFFFF,
                 _components(R, L.arg(5)))
    raw = _provider_bytes(R, L.arg(7))
    rgba = to_rgba(raw, fmt) if raw is not None and fmt.width and fmt.height else None
    if rgba is None:
        rgba = bytes(4 * fmt.width * fmt.height)
    L.ret(new_image(R, fmt.width, fmt.height, rgba))


@libc("CGImageMaskCreate")
def _image_mask_create(L):
    R = _R(L)
    fmt = Format(L.arg(0), L.arg(1), L.arg(2), L.arg(3), L.arg(4), ALPHA_NONE, 1)
    raw = _provider_bytes(R, L.arg(5)) or b""
    rgba = to_rgba(raw, fmt) or bytes(4 * fmt.width * fmt.height)
    # a mask paints where it is 0: keep its gray as inverted alpha over black
    mask = bytearray(len(rgba))
    mask[3::4] = bytes(255 - v for v in rgba[0::4])
    L.ret(new_image(R, fmt.width, fmt.height, bytes(mask)))


@libc("CGImageCreateWithPNGDataProvider", "CGImageCreateWithJPEGDataProvider")
def _image_from_encoded(L):
    R = _R(L)
    raw = _provider_bytes(R, L.arg(0))
    decoded = _decode(raw) if raw else None
    if not decoded:
        return L.ret(0)
    w, h, rgba = decoded[:3]
    L.ret(new_image(R, w, h, rgba))


@libc("CGImageGetWidth", "CGImageGetHeight")
def _image_size(L):
    R = _R(L)
    px = pixels(R, L.arg(0))
    if px is None:
        st = R.state.get(L.arg(0))
        size = st.size if isinstance(st, ImageState) else (0, 0)
        return L.ret(int(size[0] if L.stub_kind.endswith("Width") else size[1]))
    L.ret(px[0] if L.stub_kind.endswith("Width") else px[1])


@libc("CGImageGetBitsPerComponent")
def _image_bpc(L):
    L.ret(8)


@libc("CGImageGetBitsPerPixel")
def _image_bpp(L):
    L.ret(32)


@libc("CGImageGetBytesPerRow")
def _image_bpr(L):
    px = pixels(_R(L), L.arg(0))
    L.ret(4 * px[0] if px else 0)


@libc("CGImageGetAlphaInfo")
def _image_alpha_info(L):
    L.ret(ALPHA_LAST)


@libc("CGImageGetBitmapInfo")
def _image_bitmap_info(L):
    L.ret(ALPHA_LAST)


@libc("CGImageGetByteOrderInfo")
def _image_byte_order(L):
    L.ret(0)


@libc("CGImageGetPixelFormatInfo")
def _image_pixel_format(L):
    L.ret(0)


@libc("CGImageIsMask", "CGImageGetShouldInterpolate")
def _image_flags(L):
    L.ret(1 if L.stub_kind == "CGImageGetShouldInterpolate" else 0)


@libc("CGImageGetRenderingIntent")
def _image_intent(L):
    L.ret(0)


@libc("CGImageGetDecode")
def _image_decode(L):
    L.ret(0)


@libc("CGImageGetUTType")
def _image_uttype(L):
    L.ret(0)


@libc("CGImageGetColorSpace")
def _image_colorspace(L):
    L.ret(_rgb_space(_R(L)))


def _rgb_space(R: Runtime) -> int:
    obj = R.data_cells.get("cg-image-rgb-space")
    if obj is None:
        obj = R.data_cells["cg-image-rgb-space"] = R.alloc(R.host("__CGColorSpace"))
        R.state[obj] = 3
    return obj


@libc("CGImageGetDataProvider")
def _image_provider(L):
    R = _R(L)
    px = pixels(R, L.arg(0))
    L.ret(new_provider(R, px[2] if px else b""))


@libc("CGImageRetain", "CGImageCreateCopy", "CGImageCreateCopyWithColorSpace")
def _image_retain(L):
    L.ret(L.arg(0))


@libc("CGImageRelease")
def _image_release(L):
    pass


@libc("CGImageCreateWithImageInRect")
def _image_crop(L):
    R = _R(L)
    px = pixels(R, L.arg(0))
    if px is None:
        return L.ret(0)
    w, h, rgba = px
    x, y, cw, ch = (int(round(R.d(i))) for i in range(4))
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(w, x + cw), min(h, y + ch)
    if x1 <= x0 or y1 <= y0:
        return L.ret(0)
    out = bytearray()
    for row in range(y0, y1):
        out += rgba[(row * w + x0) * 4:(row * w + x1) * 4]
    L.ret(new_image(R, x1 - x0, y1 - y0, bytes(out)))


@libc("CGImageCreateWithMask", "CGImageCreateWithMaskingColors")
def _image_with_mask(L):
    L.ret(L.arg(0))


@libc("CGImageGetTypeID")
def _image_type_id(L):
    L.ret(1103)


# ======================================================================= CGDataProvider

def new_provider(R: Runtime, data: bytes) -> int:
    obj = R.alloc(R.host("__CGDataProvider"))
    R.state[obj] = ("provider", bytes(data))
    return obj


def _provider_bytes(R: Runtime, obj: int) -> Optional[bytes]:
    st = R.state.get(obj) if obj else None
    if isinstance(st, tuple) and st and st[0] == "provider":
        return st[1]
    return None


@libc("CGDataProviderCreateWithData")
def _provider_with_data(L):
    # (void *info, const void *data, size_t size, CGDataProviderReleaseDataCallback releaseData)
    R = _R(L)
    n = L.arg(2)
    L.ret(new_provider(R, L.m.read(L.arg(1), n) if n and L.arg(1) else b""))


@libc("CGDataProviderCreateWithCFData")
def _provider_with_cfdata(L):
    from .foundation_extras import data_bytes
    R = _R(L)
    L.ret(new_provider(R, data_bytes(R, L.arg(0)) if L.arg(0) else b""))


@libc("CGDataProviderCreateWithURL", "CGDataProviderCreateWithFilename")
def _provider_with_file(L):
    from .libsystem import guest_path_str
    R = _R(L)
    if L.stub_kind.endswith("URL"):
        path = py_str(R, R.send(L.arg(0), "path")) if L.arg(0) else ""
    else:
        path = L.s(0)
    try:
        with open(guest_path_str(path), "rb") as f:
            L.ret(new_provider(R, f.read()))
    except OSError:
        L.ret(0)


@libc("CGDataProviderCopyData")
def _provider_copy_data(L):
    from .foundation_extras import new_data
    R = _R(L)
    data = _provider_bytes(R, L.arg(0))
    L.ret(new_data(R, data) if data is not None else 0)


@libc("CGDataProviderRetain")
def _provider_retain(L):
    L.ret(L.arg(0))


@libc("CGDataProviderRelease")
def _provider_release(L):
    pass


# ======================================================================= bitmap contexts

class Bitmap:
    """The pixels of a bitmap context and where the program reads them."""

    def __init__(self, R: Runtime, fmt: Format, data: int, owned: bool):
        from PIL import Image, ImageDraw

        from .gui.image import PilPainter

        self.R, self.fmt, self.data, self.owned = R, fmt, data, owned
        self.img = Image.new("RGBA", (max(1, fmt.width), max(1, fmt.height)), (0, 0, 0, 0))
        if data and not owned:
            raw = R.m.read(data, fmt.bpr * fmt.height)
            rgba = to_rgba(raw, fmt)
            if rgba:
                self.img = Image.frombytes("RGBA", (fmt.width, fmt.height), rgba)
        self.draw = ImageDraw.Draw(self.img)
        self.painter = PilPainter(self.draw, 0, 0)
        self.dirty = False

    def context(self) -> ContextData:
        """A fresh context that draws into it. Quartz bitmap space: origin at the bottom left, y up."""
        w, h = self.fmt.width, self.fmt.height
        c = ContextData(_TouchingPainter(self), lambda x, y: (x, h - y), (0.0, 0.0, float(w), float(h)))
        c.bitmap = self
        return c

    def flush(self) -> None:
        if not self.dirty or not self.data:
            return
        raw = from_rgba(self.painter.settled().tobytes(), self.fmt)
        if raw is not None:
            self.R.m.write(self.data, raw)
        self.dirty = False

    def touched(self) -> None:
        self.dirty = True
        if self.data and not self.owned and self.fmt.width * self.fmt.height <= 512 * 512:
            self.flush()                       # the program may read its buffer without asking us


def blank_bitmap(R: Runtime, width: int, height: int) -> Bitmap:
    """Pixels no program buffer goes with."""
    return Bitmap(R, Format(width, height, 8, 32, 4 * width, ALPHA_PREMUL_LAST, 3), 0, True)


class _TouchingPainter:
    """A bitmap's painter that notes each drawing operation, so the pixels reach the program's buffer."""

    def __init__(self, bitmap: Bitmap):
        self._b = bitmap

    def __getattr__(self, name):
        target = getattr(self._b.painter, name)
        if not callable(target):
            return target

        def call(*a, **k):
            r = target(*a, **k)
            if name not in ("save", "clip_rect", "clip_path"):
                self._b.touched()
            return r
        self.__dict__[name] = call
        return call


def bitmap_of(R: Runtime, ctx: int) -> Optional[Bitmap]:
    c = cg._ctx(R, ctx)
    return getattr(c, "bitmap", None) if c else None


@libc("CGBitmapContextCreate", "CGBitmapContextCreateWithData")
def _bitmap_create(L):
    # (void *data, size_t width, size_t height, size_t bitsPerComponent, size_t bytesPerRow,
    #  CGColorSpaceRef space, uint32_t bitmapInfo[, releaseCallback, releaseInfo])
    R = _R(L)
    comps = _components(R, L.arg(5))
    info = L.arg(6) & 0xFFFFFFFF
    bpc = L.arg(3) or 8
    alpha = info & ALPHA_MASK
    has_extra = alpha not in (ALPHA_NONE,) or comps == 3
    bpp = bpc * (comps + (1 if alpha not in (ALPHA_NONE, ALPHA_ONLY) else 0)) if alpha != ALPHA_ONLY else bpc
    if comps == 3 and bpp == 24 and has_extra and alpha == ALPHA_NONE:
        bpp = 24
    fmt = Format(L.arg(1), L.arg(2), bpc, bpp, L.arg(4), info, comps)
    if fmt.order() is None or not fmt.width or not fmt.height:
        return L.ret(0)
    data, owned = L.arg(0), False
    if not data:
        data, owned = L.m.libc.malloc_(fmt.bpr * fmt.height), True
        L.m.write(data, bytes(fmt.bpr * fmt.height))
    obj = R.alloc(R.host("__CGContext"))
    R.state[obj] = Bitmap(R, fmt, data, owned).context()
    L.ret(obj)


@libc("CGBitmapContextGetData")
def _bitmap_data(L):
    b = bitmap_of(_R(L), L.arg(0))
    if b is None:
        return L.ret(0)
    b.flush()
    L.ret(b.data)


@libc("CGBitmapContextGetWidth", "CGBitmapContextGetHeight", "CGBitmapContextGetBytesPerRow",
      "CGBitmapContextGetBitsPerComponent", "CGBitmapContextGetBitsPerPixel", "CGBitmapContextGetBitmapInfo",
      "CGBitmapContextGetAlphaInfo")
def _bitmap_get(L):
    b = bitmap_of(_R(L), L.arg(0))
    if b is None:
        return L.ret(0)
    f = b.fmt
    L.ret({"CGBitmapContextGetWidth": f.width, "CGBitmapContextGetHeight": f.height,
           "CGBitmapContextGetBytesPerRow": f.bpr, "CGBitmapContextGetBitsPerComponent": f.bpc,
           "CGBitmapContextGetBitsPerPixel": f.bpp, "CGBitmapContextGetBitmapInfo": f.info,
           "CGBitmapContextGetAlphaInfo": f.alpha}[L.stub_kind])


@libc("CGBitmapContextGetColorSpace")
def _bitmap_space(L):
    L.ret(_rgb_space(_R(L)))


@libc("CGBitmapContextCreateImage")
def _bitmap_image(L):
    R = _R(L)
    b = bitmap_of(R, L.arg(0))
    if b is None:
        return L.ret(0)
    b.flush()
    L.ret(new_image(R, b.fmt.width, b.fmt.height, b.painter.settled().tobytes()))


# ======================================================================= drawing images

def mask_alpha(R: Runtime, image: int) -> Optional[Tuple[int, int, bytes]]:
    """(width, height, how much shows at each pixel) of an image used to clip."""
    px = pixels(R, image)
    if px is None:
        return None
    w, h, rgba = px
    alpha = rgba[3::4]
    if alpha.count(255) == len(alpha):                      # no transparency: a gray image shows where it is light
        alpha = bytes(rgba[0::4])
    return w, h, bytes(alpha)


def draw_cg_image(R: Runtime, c, rect, image: int, tiled: bool = False) -> None:
    px = pixels(R, image) if c.painter is not None else None
    if px is None:
        return
    x, y, w, h = rect
    if not tiled or w <= 0 or h <= 0:
        return c.image(rect, *px)
    cx, cy, cw, ch = c.user_clip()
    if cw * ch / (w * h) > 20000:
        return
    for j in range(math.floor((cy - y) / h), math.ceil((cy + ch - y) / h)):
        for i in range(math.floor((cx - x) / w), math.ceil((cx + cw - x) / w)):
            c.image((x + i * w, y + j * h, w, h), *px)


@libc("CGContextDrawImage", "CGContextDrawTiledImage")
def _draw_image(L):
    R = _R(L)
    c = cg._ctx(R, L.arg(0))
    if c is not None:
        draw_cg_image(R, c, tuple(R.d(i) for i in range(4)), L.arg(1), "Tiled" in L.stub_kind)


@libc("CGContextBeginTransparencyLayer", "CGContextBeginTransparencyLayerWithRect",
      "CGContextEndTransparencyLayer")
def _transparency_layer(L):
    """The layer's own state, over what is there: its alpha applies to each thing drawn, not to the whole."""
    c = cg._ctx(_R(L), L.arg(0))
    if c is not None:
        c.restore() if "End" in L.stub_kind else c.save()


# ======================================================================= layers: pictures drawn once and used often

LAYER_SCALE = 2


@libc("CGLayerCreateWithContext")
def _layer_create(L):
    R = _R(L)
    w, h = R.d(0), R.d(1)
    if not (0 < w < 1 << 15 and 0 < h < 1 << 15):
        return L.ret(0)
    ctx, obj = R.alloc(R.host("__CGContext")), R.alloc(R.host("CGLayer"))
    c = R.state[ctx] = blank_bitmap(R, math.ceil(w * LAYER_SCALE), math.ceil(h * LAYER_SCALE)).context()
    prepend(c, (LAYER_SCALE, 0.0, 0.0, LAYER_SCALE, 0.0, 0.0))
    R.state[obj] = (ctx, w, h)
    L.ret(obj)


host_class("CGLayer", "NSObject")


@libc("CGLayerGetContext")
def _layer_context(L):
    L.ret(_R(L).state.get(L.arg(0), (0,))[0])


@libc("CGLayerGetSize")
def _layer_size(L):
    R = _R(L)
    _ctx, w, h = R.state.get(L.arg(0), (0, 0.0, 0.0))
    L.m.set_d(0, w)
    L.m.set_d(1, h)


@libc("CGLayerRetain")
def _layer_retain(L):
    L.ret(L.arg(0))


@libc("CGLayerRelease")
def _layer_release(L):
    L.ret(0)


@libc("CGLayerGetTypeID")
def _layer_type(L):
    L.ret(0x4C41)


@libc("CGContextDrawLayerAtPoint", "CGContextDrawLayerInRect")
def _layer_draw(L):
    R = _R(L)
    c, layer = cg._ctx(R, L.arg(0)), R.state.get(L.arg(1))
    if c is None or not layer:
        return
    b = bitmap_of(R, layer[0])
    rect = tuple(R.d(i) for i in range(4)) if L.stub_kind.endswith("Rect") else (R.d(0), R.d(1), layer[1], layer[2])
    c.image(rect, b.fmt.width, b.fmt.height, b.painter.settled().tobytes())

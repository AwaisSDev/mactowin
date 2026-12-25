"""What AppKit draws into: NSGraphicsContext (a view's, a bitmap's or a CGContext's), images with the focus locked or
drawn by a block, NSShadow and transforms applied to the context, NSColorSpace, a few more NSColor methods, and
CGDataConsumer (PDF contexts are in appkit_print.py).

app_state(R).drawing is the drawing in progress (appkit.Drawing). Quartz and AppKit share its context's state.
"""

from __future__ import annotations

import struct
from typing import Optional

from . import appkit
from . import coregraphics as cg
from .appkit import Drawing, app_state
from .appkit_extras import APPKIT_MODULES, _color_rgba, _img, bag_value, image_rgba
from .foundation_collections import _cls_new, _new, _raise
from .graphics import ContextData, concat
from .libsystem import libc
from .objc import Runtime, call_block, host_class

APPKIT_MODULES.add("appkit_drawing")

for _n, _s in (("NSColorSpace", "NSObject"), ("__CGDataConsumer", "NSObject")):
    host_class(_n, _s)


# ======================================================================= NSGraphicsContext

def drawing_of(R: Runtime, gc: int) -> Optional[Drawing]:
    d = R.state.get(("gc", gc)) if gc else None
    return d if isinstance(d, Drawing) else None


def on_paper(d: Drawing) -> bool:
    from .pdfwriter import PdfPainter

    return isinstance(d.ctx.painter, PdfPainter)


def current(R: Runtime) -> Optional[Drawing]:
    """The drawing in progress, or None."""
    st = app_state(R)
    return None if st.drawing is st.idle else st.drawing


def _reused(R: Runtime, kind: str, d: Drawing, cls: str) -> int:
    """The object that stands for a view's drawings: one for each view, not for each time it is drawn."""
    key = (kind, d.view.obj if d.view is not None else 0)
    if key[1] and key in R.data_cells:
        return R.data_cells[key]
    obj = R.data_cells[key] = R.alloc(R.host(cls))
    return obj


def graphics_context(R: Runtime, d: Drawing) -> int:
    if not d.gc:
        d.gc = _reused(R, "gc-of", d, "NSGraphicsContext")
    R.state[("gc", d.gc)] = d
    return d.gc


def cg_context(R: Runtime, d: Drawing) -> int:
    if not d.cg:
        d.cg = _reused(R, "cg-of", d, "__CGContext")
        R.state[d.cg] = d.ctx
    return d.cg


def bitmap_drawing(R: Runtime, width: int, height: int, flipped: bool = False, rgba: bytes = b"") -> Drawing:
    """Drawing into pixels: d.ctx.bitmap.img."""
    from PIL import Image

    from .coregraphics_image import blank_bitmap

    b = blank_bitmap(R, width, height)
    if rgba:
        b.img.paste(Image.frombytes("RGBA", (width, height), bytes(rgba)))
    d = Drawing(b.context(), None, flipped)
    if flipped:
        d.ctx.gs.ctm = (1.0, 0.0, 0.0, -1.0, 0.0, float(height))
    d.cg = R.alloc(R.host("__CGContext"))
    R.state[d.cg] = d.ctx
    return d


@_cls_new("NSGraphicsContext", "currentContext")
def _gc_current(R, cls, sel):
    d = current(R)
    R.ret(graphics_context(R, d) if d else 0)


@_cls_new("NSGraphicsContext", "graphicsContextWithCGContext:flipped:", "graphicsContextWithGraphicsPort:flipped:")
def _gc_with_cg(R, cls, sel):
    c = cg._ctx(R, R.x(2))
    if c is None:
        return R.ret(0)
    obj = R.alloc(R.by_addr[cls])
    R.state[("gc", obj)] = Drawing(c, None, bool(R.x(3) & 0xFF), R.x(2), obj)
    R.ret(obj)


@_cls_new("NSGraphicsContext", "graphicsContextWithWindow:")
def _gc_with_window(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])                          # drawing outside -drawRect: does not show here
    R.state[("gc", obj)] = Drawing(ContextData(), None, False, 0, obj)
    R.ret(obj)


@_cls_new("NSGraphicsContext", "setCurrentContext:", "setGraphicsState:")
def _gc_set_current(R, cls, sel):
    st = app_state(R)
    st.drawing = drawing_of(R, R.x(2)) or st.idle


@_cls_new("NSGraphicsContext", "saveGraphicsState")
def _gc_save_class(R, cls, sel):
    """Keeps which context is current as well as its state."""
    st = app_state(R)
    st.saved_drawings.append(st.drawing)
    st.drawing.ctx.save()


@_cls_new("NSGraphicsContext", "restoreGraphicsState")
def _gc_restore_class(R, cls, sel):
    st = app_state(R)
    if st.saved_drawings:
        st.drawing = st.saved_drawings.pop()
        st.drawing.ctx.restore()


@_new("NSGraphicsContext", "saveGraphicsState", "restoreGraphicsState")
def _gc_save(R, obj, sel):
    d = drawing_of(R, obj)
    if d is not None:
        d.ctx.save() if sel.startswith("save") else d.ctx.restore()


@_new("NSGraphicsContext", "CGContext", "graphicsPort")
def _gc_cg(R, obj, sel):
    d = drawing_of(R, obj)
    R.ret(cg_context(R, d) if d else 0)


@_new("NSGraphicsContext", "isFlipped")
def _gc_flipped(R, obj, sel):
    d = drawing_of(R, obj)
    R.ret(1 if d and d.flipped else 0)


@_new("NSGraphicsContext", "isDrawingToScreen")
def _gc_to_screen(R, obj, sel):
    d = drawing_of(R, obj)
    R.ret(1 if d and d.ctx.bitmap is None and not on_paper(d) else 0)


@_cls_new("NSGraphicsContext", "currentContextDrawingToScreen")
def _gc_current_to_screen(R, cls, sel):
    d = current(R)
    R.ret(1 if d and d.ctx.bitmap is None and not on_paper(d) else 0)


@_new("NSGraphicsContext", "shouldAntialias")
def _gc_antialias(R, obj, sel):
    R.ret(1)


_GC_SETTINGS = {"imageInterpolation": 0, "colorRenderingIntent": 0}


@_new("NSGraphicsContext", "setCompositingOperation:")
def _gc_set_operation(R, obj, sel):
    from .gui.mixing import operation

    d = R.state.get(("gc", obj))
    if d is not None:
        d.ctx.gs.blend = operation(R.x(2))


@_new("NSGraphicsContext", "compositingOperation")
def _gc_operation(R, obj, sel):
    from .gui.mixing import OPERATIONS

    d = R.state.get(("gc", obj))
    R.ret(OPERATIONS.index(d.ctx.gs.blend) if d is not None else 2)


@_new("NSGraphicsContext", *_GC_SETTINGS)
def _gc_setting(R, obj, sel):
    R.ret(bag_value(R, obj, sel, _GC_SETTINGS[sel]))


@_new("NSGraphicsContext", "flushGraphics", "setPatternPhase:", "setShouldAntialias:")
def _gc_noop(R, obj, sel):
    pass


@_new("NSAffineTransform", "set", "concat")
def _transform_concat(R, obj, sel):
    from .foundation_values import matrix

    c = app_state(R).drawing.ctx
    if sel == "concat":
        c.gs.ctm = concat(matrix(R, obj), c.gs.ctm)
    else:                                                  # on top of the context's first transform
        c.gs.ctm = concat(matrix(R, obj), (c.stack[0] if c.stack else c.gs).ctm)


@_new("NSShadow", "set")
def _shadow_set(R, obj, sel):
    from .appkit_controls import _shadow

    st = _shadow(R, obj)
    color = _color_rgba(R, st["color"]) if st["color"] else (0.0, 0.0, 0.0, 1 / 3)
    app_state(R).drawing.ctx.gs.shadow = (*st["offset"], st["blur"], color)


@_new("NSFont", "set", "setInContext:")
def _font_set(R, obj, sel):
    d = drawing_of(R, R.x(2)) if sel.endswith(":") else app_state(R).drawing
    st = R.state.get(obj)
    if d is not None and isinstance(st, tuple):
        d.ctx.gs.font = st


# ======================================================================= drawing into images

def draw_with_handler(R: Runtime, st) -> None:
    """The pixels of +imageWithSize:flipped:drawingHandler:, drawn when first needed."""
    w, h = max(1, int(round(st.size[0]))), max(1, int(round(st.size[1])))
    if w * h > 16_000_000:
        return
    d = bitmap_drawing(R, w, h, st.flipped)
    with appkit.drawing(R, d):
        call_block(R, st.handler, fargs=(0.0, 0.0, float(w), float(h)))
    st.rgba, st.loaded = (w, h, d.ctx.bitmap.img.tobytes()), True


@_new("NSImage", "lockFocus", "lockFocusFlipped:")
def _image_lock(R, obj, sel):
    st, image = app_state(R), _img(R, obj)
    w, h = int(round(image.size[0])), int(round(image.size[1]))
    if w <= 0 or h <= 0:
        return _raise(R, "NSImageCacheException", "Can't lock focus on image <%#x>, because the size of the image is "
                                                  "{%g, %g}." % ((obj,) + tuple(image.size)))
    before = image_rgba(R, obj)
    d = bitmap_drawing(R, w, h, sel.endswith(":") and bool(R.x(2) & 0xFF) or bool(bag_value(R, obj, "flipped")))
    if before is not None:
        d.ctx.bitmap.painter.image((0, 0, w, h), *before)
    st.saved_drawings.append(st.drawing)
    R.state.setdefault("image-focus", []).append((obj, d, st.drawing))
    st.drawing = d


@_new("NSImage", "unlockFocus")
def _image_unlock(R, obj, sel):
    st, locked = app_state(R), R.state.get("image-focus") or []
    if not locked:
        return
    obj, d, before = locked.pop()
    if before in st.saved_drawings:
        del st.saved_drawings[max(i for i, x in enumerate(st.saved_drawings) if x is before):]
    st.drawing = before
    d.ctx.finish()
    image, img = _img(R, obj), d.ctx.bitmap.img
    image.rgba, image.loaded, image.handler = (img.width, img.height, img.tobytes()), True, 0


# ======================================================================= NSColorSpace

_SPACES = {"sRGBColorSpace": 3, "genericRGBColorSpace": 3, "deviceRGBColorSpace": 3, "displayP3ColorSpace": 3,
           "extendedSRGBColorSpace": 3, "adobeRGB1998ColorSpace": 3, "genericGrayColorSpace": 1,
           "deviceGrayColorSpace": 1, "genericGamma22GrayColorSpace": 1, "extendedGenericGamma22GrayColorSpace": 1,
           "genericCMYKColorSpace": 4, "deviceCMYKColorSpace": 4}

for _name, _n in _SPACES.items():
    def _space(R, cls, sel, _k=_name, _c=_n):
        cells = R.data_cells.setdefault("ns-color-spaces", {})
        if _k not in cells:
            obj = R.alloc(R.by_addr[cls])
            R.state[obj] = {"name": _k, "components": _c}
            cells[_k] = obj
        R.ret(cells[_k])
    _cls_new("NSColorSpace", _name)(_space)


@_new("NSColorSpace", "initWithCGColorSpace:", "initWithICCProfileData:")
def _space_from(R, obj, sel):
    n = R.state.get(R.x(2)) if sel == "initWithCGColorSpace:" else 3
    R.state[obj] = {"name": "Colour space", "components": n if isinstance(n, int) else 3}
    R.ret(obj)


@_new("NSColorSpace", "numberOfColorComponents")
def _space_components(R, obj, sel):
    st = R.state.get(obj)
    R.ret(st["components"] if isinstance(st, dict) else 3)


@_new("NSColorSpace", "colorSpaceModel")
def _space_model(R, obj, sel):
    st = R.state.get(obj)
    n = st["components"] if isinstance(st, dict) else 3
    R.ret({1: 0, 3: 1, 4: 2}.get(n, 1))       # NSColorSpaceModelGray / RGB / CMYK


@_new("NSColorSpace", "CGColorSpace")
def _space_cg(R, obj, sel):
    st = R.state.get(obj)
    from .colorspaces import space

    n = st["components"] if isinstance(st, dict) else 3
    R.ret(space(R, {1: "GenericGrayGamma2_2", 4: "GenericCMYK"}.get(n, "SRGB")))


@_new("NSColorSpace", "localizedName")
def _space_name(R, obj, sel):
    from .foundation import new_string
    st = R.state.get(obj)
    R.ret(new_string(R, st["name"] if isinstance(st, dict) else "sRGB"))


@_new("NSColor", "colorSpace")
def _color_space(R, obj, sel):
    R.ret(R.send(R.host("NSColorSpace").addr, "sRGBColorSpace"))


# ======================================================================= more NSColor

@_cls_new("NSColor", "colorWithGenericGamma22White:alpha:", "colorWithCalibratedWhite:alpha:",
          "colorWithDeviceWhite:alpha:", "colorWithWhite:alpha:")
def _color_white(R, cls, sel):
    R.ret(appkit._color(R, (R.d(0), R.d(0), R.d(0), R.d(1))))


@_cls_new("NSColor", "colorWithColorSpace:components:count:")
def _color_components(R, cls, sel):
    n = R.x(4)
    vals = struct.unpack(f"<{n}d", R.m.read(R.x(3), 8 * n)) if n and R.x(3) else ()
    if n == 2:
        rgba = (vals[0], vals[0], vals[0], vals[1])
    elif n >= 4:
        rgba = tuple(vals[:4])
    elif n == 3:
        rgba = (*vals, 1.0)
    else:
        rgba = (0.0, 0.0, 0.0, 1.0)
    R.ret(appkit._color(R, rgba))


def _rgba(R: Runtime, obj: int):
    st = R.state.get(obj)
    return st if isinstance(st, tuple) and len(st) == 4 else (0.0, 0.0, 0.0, 1.0)


@_new("NSColor", "highlightWithLevel:", "shadowWithLevel:")
def _color_level(R, obj, sel):
    level = max(0.0, min(1.0, R.d(0)))
    target = 1.0 if sel.startswith("highlight") else 0.0
    r, g, b, a = _rgba(R, obj)
    R.ret(appkit._color(R, (r + (target - r) * level, g + (target - g) * level, b + (target - b) * level, a)))


# ======================================================================= CGDataConsumer

@libc("CGDataConsumerCreateWithCFData", "CGDataConsumerCreateWithURL", "CGDataConsumerCreate")
def _consumer_create(L):
    R = L.m.objc
    obj = R.alloc(R.host("__CGDataConsumer"))
    R.state[obj] = {"target": L.arg(0), "kind": L.stub_kind,
                    "callbacks": L.arg(1) if L.stub_kind == "CGDataConsumerCreate" else 0}
    L.ret(obj)


@libc("CGDataConsumerRelease", "CGDataConsumerRetain")
def _consumer_retain(L):
    L.ret(L.arg(0))

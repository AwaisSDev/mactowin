"""What shows Metal's pictures: CAMetalLayer and its drawables, MTKView, MTKTextureLoader; and display links, which
tell a program when to draw the next one.

A drawable's texture is read back as it is presented and the layer drawn with it (see coreanimation.py). Pictures
that differ from the screen's colours (HDR, wide gamuts) are cut to what a screen shows.
"""

from __future__ import annotations

import math
import struct
from typing import Dict, List, Optional, Tuple

from . import appkit
from .appkit import app_state, view
from .coreanimation import KINDS, Layer, _define, layer, now, touched
from .dispatch import aside, later
from .foundation import py_str
from .libsystem import libc
from .metal import TextureState, _error_out, default_device, new_texture, props, texture_bytes
from .objc import Runtime, call_block, classmethod_, host_class, method

for _name, _super in (("CAMetalLayer", "CALayer"), ("_CAMetalDrawable", "NSObject"), ("MTKView", "NSView"),
                      ("MTKTextureLoader", "NSObject"), ("CAMetalDisplayLink", "NSObject"), ("_CAMetalDisplayLinkUpdate", "NSObject"),
                      ("__CVDisplayLink", "NSObject")):
    host_class(_name, _super)

FRAME = 1 / 60
BGRA8, BGRA8_SRGB = 80, 81

KINDS["CAMetalLayer"] = {
    "device": ("@", 0), "pixelFormat": ("i", BGRA8), "framebufferOnly": ("b", True), "maximumDrawableCount": ("i", 3),
    "presentsWithTransaction": ("b", False), "colorspace": ("@", 0), "EDRMetadata": ("@", 0), "displaySyncEnabled": ("b", True),
    "allowsNextDrawableTimeout": ("b", True), "developerHUDProperties": ("@", 0)}
_define("CAMetalLayer", KINDS["CAMetalLayer"])


# ======================================================================= pictures

def rgba_picture(R: Runtime, st: TextureState) -> Optional[Tuple[int, int, bytes]]:
    """A texture's first level as pixels to draw: 8 bits a channel, not multiplied by their alpha."""
    from PIL import Image

    d = st.props
    w, h, fmt = d["width"], d["height"], d["pixelFormat"]
    size = {115: 8, 552: 8, 553: 8, 125: 16}.get(fmt, 4)
    raw = texture_bytes(R, st, [0, 0, 0, w, h, 1], 0, 0, w * size)
    if raw is None:
        return None
    if fmt in (BGRA8, BGRA8_SRGB, 70, 71):
        img = Image.frombuffer("RGBA", (w, h), raw, "raw", "BGRA" if fmt in (BGRA8, BGRA8_SRGB) else "RGBA", 0, 1)
        return w, h, img.tobytes()
    return w, h, _wide(fmt, raw)


def _wide(fmt: int, raw: bytes) -> bytes:
    """Formats of more than 8 bits a channel."""
    import array

    def byte(v: float) -> int:
        return 0 if v <= 0 else 255 if v >= 1 else int(v * 255 + 0.5)
    if fmt in (90, 94):                                    # RGB10A2Unorm, BGR10A2Unorm
        out = bytearray(len(raw))
        for i, v in enumerate(array.array("I", raw)):
            a, b, c = v >> 2 & 255, v >> 12 & 255, v >> 22 & 255
            out[4 * i:4 * i + 4] = bytes((a, b, c, 255)) if fmt == 90 else bytes((c, b, a, 255))
        return bytes(out)
    if fmt == 115:                                         # RGBA16Float: linear light, as the layer's extended sRGB has it
        table = {}
        out = bytearray(len(raw) // 2)
        for i, v in enumerate(array.array("H", raw)):
            if v not in table:
                f = struct.unpack("<e", struct.pack("<H", v))[0]
                f = 0.0 if math.isnan(f) else f
                table[v] = byte(f), byte(f * 12.92 if f <= 0.0031308 else 1.055 * f ** (1 / 2.4) - 0.055)
            out[i] = table[v][0 if i % 4 == 3 else 1]
        return bytes(out)
    return raw


# ======================================================================= CAMetalLayer

def drawable_size(R: Runtime, st: Layer) -> Tuple[float, float]:
    if "drawable-size" in st.extra:
        return st.extra["drawable-size"]                   # type: ignore[return-value]
    w, h = st["bounds"][2:]
    return w * st["contentsScale"], h * st["contentsScale"]


@method("CAMetalLayer", "drawableSize")
def _layer_drawable_size(R, obj, sel):
    R.ret_d(*drawable_size(R, layer(R, obj)))


@method("CAMetalLayer", "setDrawableSize:")
def _layer_set_drawable_size(R, obj, sel):
    layer(R, obj).extra["drawable-size"] = (R.d(0), R.d(1))


@method("CAMetalLayer", "preferredDevice")
def _layer_preferred_device(R, obj, sel):
    R.ret(default_device(R))


class Drawable:
    def __init__(self, layer_: int, texture: int, number: int):
        self.layer, self.texture, self.number = layer_, texture, number
        self.handlers: List[int] = []
        self.presented = 0.0


@method("CAMetalLayer", "nextDrawable")
def _layer_next(R, obj, sel):
    """One of a few textures in turn: the program holds one only until its picture is presented."""
    st = layer(R, obj)
    w, h = (int(round(v)) for v in drawable_size(R, st))
    device = st["device"]
    if not device or w <= 0 or h <= 0:
        return R.ret(0)
    pool = R.state.setdefault(("drawables", obj), {"key": None, "textures": [], "next": 0, "count": 0})
    key = (w, h, st["pixelFormat"], st["framebufferOnly"])
    if pool["key"] != key:
        d = R.send(R.send(R.host("MTLTextureDescriptor").addr, "alloc"), "init")
        props(R, d).update(width=w, height=h, pixelFormat=st["pixelFormat"], usage=4 if st["framebufferOnly"] else 7)
        pool.update(key=key, textures=[new_texture(R, device, props(R, d)) for _ in range(max(2, st["maximumDrawableCount"]))], next=0)
    texture = pool["textures"][pool["next"]]
    pool["next"] = (pool["next"] + 1) % len(pool["textures"])
    pool["count"] += 1
    if not texture:
        return R.ret(0)
    reused = R.state.setdefault(("drawable-objects", obj), [])
    if len(reused) < 2 * len(pool["textures"]):
        reused.append(R.alloc(R.host("_CAMetalDrawable")))
    drawable = reused[pool["count"] % len(reused)]
    R.state[drawable] = Drawable(obj, texture, pool["count"])
    R.ret(drawable)


@method("_CAMetalDrawable", "texture", "layer", "drawableID")
def _drawable_property(R, obj, sel):
    d = R.state[obj]
    R.ret({"texture": d.texture, "layer": d.layer, "drawableID": d.number}[sel])


@method("_CAMetalDrawable", "presentedTime")
def _drawable_time(R, obj, sel):
    R.ret_d(R.state[obj].presented)


@method("_CAMetalDrawable", "addPresentedHandler:")
def _drawable_handler(R, obj, sel):
    R.state[obj].handlers.append(R.m.call(R.m.stub_for("__Block_copy"), R.x(2)))


def present(R: Runtime, obj: int) -> None:
    d = R.state.get(obj)
    if not isinstance(d, Drawable):
        return
    st, picture = layer(R, d.layer), rgba_picture(R, R.state[d.texture])
    if picture is not None:
        if st["opaque"]:
            from PIL import Image

            w, h, rgba = picture
            img = Image.frombytes("RGBA", (w, h), rgba)
            img.putalpha(255)
            picture = w, h, img.tobytes()
        else:
            picture = _straight(picture)
        st.picture = lambda: picture
        touched(R, st)
    d.presented = now(R)
    handlers, d.handlers = d.handlers, []
    for block in handlers:
        later(R, 0.0, lambda block=block: call_block(R, block, obj))


def _straight(picture):
    """A layer's colours are multiplied by their alpha."""
    from PIL import Image

    w, h, rgba = picture
    img = Image.frombytes("RGBA", (w, h), rgba)
    if img.getchannel("A").getextrema() == (255, 255):
        return picture
    return w, h, Image.frombuffer("RGBa", (w, h), rgba, "raw", "RGBa", 0, 1).convert("RGBA").tobytes()


@method("_CAMetalDrawable", "present", "presentAtTime:", "presentAfterMinimumDuration:")
def _drawable_present(R, obj, sel):
    present(R, obj)


@method("_MTLCommandBuffer", "presentDrawable:", "presentDrawable:atTime:", "presentDrawable:afterMinimumDuration:")
def _cb_present(R, obj, sel):
    drawable = R.x(2)
    if drawable:
        R.state[obj].present.append(lambda: present(R, drawable))


# ======================================================================= MTKView

MTK = {"device": ("@", 0), "delegate": ("@", 0), "framebufferOnly": ("b", True), "colorPixelFormat": ("I", BGRA8),
       "depthStencilPixelFormat": ("I", 0), "depthStencilAttachmentTextureUsage": ("I", 4), "depthStencilStorageMode": ("I", 2),
       "multisampleColorAttachmentTextureUsage": ("I", 4), "sampleCount": ("I", 1), "clearColor": ("r", (0.0, 0.0, 0.0, 1.0)),
       "clearDepth": ("d", 1.0), "clearStencil": ("i", 0), "preferredFramesPerSecond": ("I", 60), "enableSetNeedsDisplay": ("b", False),
       "autoResizeDrawable": ("b", True), "paused": ("b", False), "presentsWithTransaction": ("b", False), "colorspace": ("@", 0)}


class KitView:
    def __init__(self):
        self.props = {k: v for k, (_kind, v) in MTK.items()}
        self.drawable = 0
        self.size: Optional[Tuple[float, float]] = None    # of the drawable, once told
        self.textures: Dict[str, tuple] = {}
        self.ticking = False


def kit(R: Runtime, obj: int) -> KitView:
    return R.state.setdefault(("mtk", obj), KitView())


def _define_kit() -> None:
    from .coreanimation import answer, argument

    for name, (kind, _default) in MTK.items():
        cap = name[0].upper() + name[1:]

        def get(R, obj, sel, name=name, kind=kind):
            value = kit(R, obj).props[name]
            R.ret(value) if kind == "I" else answer(R, kind, value)

        def set_(R, obj, sel, name=name, kind=kind):
            st = kit(R, obj)
            st.props[name] = R.x(2) if kind == "I" else argument(R, kind)
            changed(R, obj, name)
        method("MTKView", name, *(["is" + cap] if kind == "b" else []))(get)
        method("MTKView", f"set{cap}:")(set_)


_define_kit()


def metal_layer(R: Runtime, obj: int) -> Layer:
    return layer(R, R.send(obj, "layer"))


def changed(R: Runtime, obj: int, name: str) -> None:
    st = kit(R, obj)
    if name in ("device", "colorPixelFormat", "framebufferOnly", "presentsWithTransaction", "colorspace"):
        la = metal_layer(R, obj)
        la.props[{"colorPixelFormat": "pixelFormat"}.get(name, name)] = st.props[name]
        st.drawable = 0
    if name in ("depthStencilPixelFormat", "sampleCount", "colorPixelFormat"):
        st.textures.clear()
    if name in ("paused", "enableSetNeedsDisplay", "delegate", "device", "preferredFramesPerSecond"):
        tick(R, obj)


@method("MTKView", "initWithFrame:")
@method("MTKView", "initWithFrame:device:")
def _kit_init(R, obj, sel):
    device = R.x(2) if sel.endswith("device:") else 0
    R.send(obj, "initWithFrame:", cls=R.host("NSView"), fargs=tuple(R.d(i) for i in range(4)))
    _kit_start(R, obj, device)
    R.ret(obj)


@method("MTKView", "initWithCoder:")
def _kit_init_nib(R, obj, sel):
    R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSView"))
    _kit_start(R, obj, 0)
    R.ret(obj)


def _kit_start(R: Runtime, obj: int, device: int) -> None:
    v = view(R, obj)
    v.kind = "metal"
    R.send(obj, "setWantsLayer:", 1)
    metal_layer(R, obj).props["opaque"] = True
    if device:
        R.send(obj, "setDevice:", device)
    tick(R, obj)


@method("MTKView", "makeBackingLayer")
def _kit_layer(R, obj, sel):
    la = R.send(R.send(R.host("CAMetalLayer").addr, "alloc"), "init")
    layer(R, la).props["opaque"] = True
    R.ret(la)


@method("MTKView", "isOpaque")
def _kit_opaque(R, obj, sel):
    R.ret(1)


@method("MTKView", "preferredDevice")
def _kit_preferred(R, obj, sel):
    R.ret(default_device(R))


def _size(R: Runtime, obj: int) -> Tuple[float, float]:
    st, la = kit(R, obj), metal_layer(R, obj)
    if st.props["autoResizeDrawable"]:
        _x, _y, w, h = view(R, obj).frame
        la.extra.pop("drawable-size", None)
        la.props["bounds"] = (*la["bounds"][:2], w, h)
    return drawable_size(R, la)


@method("MTKView", "drawableSize", "preferredDrawableSize")
def _kit_drawable_size(R, obj, sel):
    R.ret_d(*_size(R, obj))


@method("MTKView", "setDrawableSize:")
def _kit_set_drawable_size(R, obj, sel):
    kit(R, obj).props["autoResizeDrawable"] = False
    metal_layer(R, obj).extra["drawable-size"] = (R.d(0), R.d(1))
    _resized(R, obj)


def _resized(R: Runtime, obj: int) -> None:
    """The delegate hears of a new size before it draws with it."""
    st, size = kit(R, obj), _size(R, obj)
    if st.size != size:
        st.size, st.drawable = size, 0
        st.textures.clear()
        d = st.props["delegate"]
        if d and R.responds(d, "mtkView:drawableSizeWillChange:"):
            R.send(d, "mtkView:drawableSizeWillChange:", obj, fargs=size)


@method("MTKView", "currentDrawable")
def _kit_drawable(R, obj, sel):
    R.ret(_current(R, obj))


def _current(R: Runtime, obj: int) -> int:
    st = kit(R, obj)
    if not st.drawable:
        _size(R, obj)
        st.drawable = R.send(metal_layer(R, obj).obj, "nextDrawable")
    return st.drawable


def _side_texture(R: Runtime, obj: int, what: str) -> int:
    """The depth and the multisample texture, as large as the drawable."""
    st = kit(R, obj)
    fmt = st.props["depthStencilPixelFormat" if what == "depth" else "colorPixelFormat"]
    samples = st.props["sampleCount"]
    if not fmt or not st.props["device"] or what != "depth" and samples < 2:
        return 0
    size = tuple(max(1, int(round(v))) for v in _size(R, obj))
    key = (size, fmt, samples)
    if st.textures.get(what, (None, 0))[0] != key:
        d = R.send(R.send(R.host("MTLTextureDescriptor").addr, "alloc"), "init")
        props(R, d).update(width=size[0], height=size[1], pixelFormat=fmt, usage=4, storageMode=2, sampleCount=samples,
                           textureType=4 if samples > 1 else 2)
        st.textures[what] = (key, new_texture(R, st.props["device"], props(R, d)))
    return st.textures[what][1]


@method("MTKView", "depthStencilTexture", "multisampleColorTexture")
def _kit_texture(R, obj, sel):
    R.ret(_side_texture(R, obj, "depth" if sel.startswith("depth") else "color"))


@method("MTKView", "currentRenderPassDescriptor")
def _kit_pass(R, obj, sel):
    st, drawable = kit(R, obj), _current(R, obj)
    if not drawable:
        return R.ret(0)
    d = R.send(R.host("MTLRenderPassDescriptor").addr, "renderPassDescriptor")
    color = props(R, R.send(R.send(d, "colorAttachments"), "objectAtIndexedSubscript:", 0))
    picture, many = R.state[drawable].texture, _side_texture(R, obj, "color")
    color.update(texture=many or picture, loadAction=2, storeAction=2 if many else 1, clearColor=tuple(st.props["clearColor"]),
                 resolveTexture=picture if many else 0)
    depth, fmt = _side_texture(R, obj, "depth"), st.props["depthStencilPixelFormat"]
    if depth and fmt != 253:                               # (253: stencil alone)
        props(R, R.send(d, "depthAttachment")).update(texture=depth, clearDepth=st.props["clearDepth"])
    if depth and fmt in (253, 255, 260):
        props(R, R.send(d, "stencilAttachment")).update(texture=depth, clearStencil=st.props["clearStencil"])
    R.ret(d)


@method("MTKView", "releaseDrawables")
def _kit_release(R, obj, sel):
    kit(R, obj).textures.clear()
    kit(R, obj).drawable = 0


@method("MTKView", "draw")
def _kit_draw(R, obj, sel):
    draw_kit(R, obj)


def draw_kit(R: Runtime, obj: int) -> None:
    _resized(R, obj)
    st = kit(R, obj)
    st.drawable = 0
    v = view(R, obj)
    if v.custom_draw:
        R.send(obj, "drawRect:", fargs=(0.0, 0.0, v.frame[2], v.frame[3]))
    elif st.props["delegate"]:
        R.send(st.props["delegate"], "drawInMTKView:", obj)


@method("MTKView", "drawRect:")
def _kit_draw_rect(R, obj, sel):
    pass


@method("MTKView", "setNeedsDisplay:", "setNeedsDisplayInRect:", "setNeedsDisplay")
def _kit_needs(R, obj, sel):
    if sel == "setNeedsDisplay:" and not R.x(2) & 0xFF:
        return
    st = kit(R, obj)
    if st.props["enableSetNeedsDisplay"] and ("mtk-due", obj) not in R.state:
        R.state[("mtk-due", obj)] = True

        def turn():
            del R.state[("mtk-due", obj)]
            draw_kit(R, obj)
        later(R, 0.0, turn)


def shows(R: Runtime, obj: int) -> bool:
    v = view(R, obj)
    if not v.window or app_state(R).backend is None:
        return False
    w = appkit.window(R, v.window)
    while v is not None:
        if v.hidden:
            return False
        v = view(R, v.superview) if v.superview else None
    return bool(w.visible)


def tick(R: Runtime, obj: int) -> None:
    """Draw as often as the view says, while it does not wait to be asked."""
    st = kit(R, obj)
    if st.ticking or st.props["paused"] or st.props["enableSetNeedsDisplay"]:
        return
    st.ticking = True

    def turn():
        st.ticking = False
        if st.props["paused"] or st.props["enableSetNeedsDisplay"]:
            return
        if shows(R, obj) and st.props["device"]:
            draw_kit(R, obj)
        tick(R, obj)
    later(R, 1 / max(1, st.props["preferredFramesPerSecond"] or 60), turn)


def _paint_kit(R: Runtime, v, p) -> None:
    """The view asks for a picture the first time it shows; its layer has the last one."""
    st = kit(R, v.obj)
    if st.props["enableSetNeedsDisplay"] and ("mtk-shown", v.obj) not in R.state:
        R.state[("mtk-shown", v.obj)] = True
        R.send(v.obj, "setNeedsDisplay:", 1)


appkit.HOST_DRAW["metal"] = _paint_kit


# ======================================================================= MTKTextureLoader

@method("MTKTextureLoader", "initWithDevice:")
def _loader_init(R, obj, sel):
    R.state[("device", obj)] = R.x(2)
    R.ret(obj)


@method("MTKTextureLoader", "device")
def _loader_device(R, obj, sel):
    R.ret(R.state.get(("device", obj), 0))


def _option(R: Runtime, options: int, name: str, default: int = 0) -> int:
    from .foundation import new_string

    found = R.send(options, "objectForKey:", new_string(R, name)) if options else 0
    if not found:
        return default
    return R.send(found, "integerValue") if R.responds(found, "integerValue") and not R.is_kind(found, "NSString") else found


def load_texture(R: Runtime, loader: int, picture: Optional[Tuple[int, int, bytes]], options: int, error: int, srgb: int = 1) -> int:
    from PIL import Image

    if picture is None:
        _error_out(R, error, "The image could not be read.")
        return 0
    w, h, rgba = picture
    if _option(R, options, "MTKTextureLoaderOptionOrigin"):
        origin = py_str(R, _option(R, options, "MTKTextureLoaderOptionOrigin"))
        if "FlippedVertically" in origin or "BottomLeft" in origin:
            rgba = Image.frombytes("RGBA", (w, h), rgba).transpose(Image.FLIP_TOP_BOTTOM).tobytes()
    srgb = _option(R, options, "MTKTextureLoaderOptionSRGB", srgb)
    d = R.send(R.send(R.host("MTLTextureDescriptor").addr, "alloc"), "init")
    mips = bool(_option(R, options, "MTKTextureLoaderOptionAllocateMipmaps") or _option(R, options, "MTKTextureLoaderOptionGenerateMipmaps"))
    props(R, d).update(width=w, height=h, pixelFormat=71 if srgb else 70, usage=_option(R, options, "MTKTextureLoaderOptionTextureUsage", 1),
                       storageMode=0, mipmapLevelCount=max(w, h).bit_length() if mips else 1)
    texture = new_texture(R, R.state[("device", loader)], props(R, d))
    if not texture:
        _error_out(R, error, "The texture could not be made.")
        return 0
    from .metal import _check, backend
    import ctypes

    img = Image.frombytes("RGBA", (w, h), rgba)
    for level in range(max(w, h).bit_length() if mips else 1):
        n, k = max(1, w >> level), max(1, h >> level)
        data = img.resize((n, k), Image.BOX).tobytes() if level else rgba
        _check(R, backend(R).words("m2v_texture_write", [R.state[texture].handle], [0, 0, 0, n, k, 1, level, 0, 4 * n, 0], data,
                                   ctypes.c_size_t(len(data))), "MTKTextureLoader")
    return texture


def _picture(R: Runtime, sel: str) -> Optional[Tuple[int, int, bytes]]:
    from .appkit_extras import _decode
    from .coregraphics_image import pixels
    from .metal import _data_bytes, _read_host_file

    if "CGImage" in sel:
        return pixels(R, R.x(2))
    if "Name:" in sel:
        image = R.send(R.host("NSImage").addr, "imageNamed:", R.x(2))
        return pixels(R, image)
    data = _data_bytes(R, R.x(2)) if "Data" in sel else _read_host_file(R, py_str(R, R.send(R.x(2), "path")))
    got = _decode(data) if data else None
    return got[:3] if got else None


@method("MTKTextureLoader", "newTextureWithCGImage:options:error:", "newTextureWithData:options:error:",
        "newTextureWithContentsOfURL:options:error:", "newTextureWithName:scaleFactor:bundle:options:error:")
def _loader_load(R, obj, sel):
    n = sel.count(":")
    options, error = R.x(n), R.x(n + 1)
    R.ret(load_texture(R, obj, _picture(R, sel), options, error, int("CGImage" not in sel)))


@method("MTKTextureLoader", "newTextureWithCGImage:options:completionHandler:", "newTextureWithData:options:completionHandler:",
        "newTextureWithContentsOfURL:options:completionHandler:",
        "newTextureWithName:scaleFactor:bundle:options:completionHandler:")
def _loader_load_later(R, obj, sel):
    n, cell = sel.count(":"), R.m.alloc_data(8)
    block, options = R.x(n + 1), R.x(n)
    texture = load_texture(R, obj, _picture(R, sel), options, cell, int("CGImage" not in sel))
    from .metal import call_later

    call_later(R, R.m.call(R.m.stub_for("__Block_copy"), block), texture, R.m.u64(cell))


# ======================================================================= display links

class Link:
    """Something that wants to be called for every picture of the screen."""

    def __init__(self, call, main: bool = True):
        self.call, self.running, self.interval, self.main = call, False, FRAME, main      # main: called on the main thread
        self.last = self.next = 0.0
        self.turn = 0

    def start(self, R: Runtime) -> None:
        if not self.running:
            self.running = True
            self.turn += 1
            self._wait(R, self.turn)

    def _wait(self, R: Runtime, turn: int) -> None:
        def due():
            if self.running and self.turn == turn:
                self.last = now(R)
                self.next = self.last + self.interval
                self.call(self)
                self._wait(R, turn)
        later(R, self.interval, due if self.main else aside(due))

    def stop(self) -> None:
        self.running = False


def _time_stamp(R: Runtime, seconds: float) -> int:
    """A CVTimeStamp."""
    cell = R.data_cells.get("cv-time") or R.data_cells.setdefault("cv-time", [R.m.alloc_data(80), R.m.alloc_data(80), 0])
    cell[2] ^= 1
    at = cell[cell[2]]
    ticks = 24_000_000
    R.m.write(at, struct.pack("<IiqQdqQ", 0, ticks, int(seconds * ticks), R.m.ticks(int(seconds * 1e9)), 1.0, ticks // 60, 0) + bytes(16) +
              struct.pack("<QQ", 1 | 2 | 8 | 16, 0))
    return at


@libc("CVDisplayLinkCreateWithActiveCGDisplays", "CVDisplayLinkCreateWithCGDisplay", "CVDisplayLinkCreateWithCGDisplays",
      "CVDisplayLinkCreateWithOpenGLDisplayMask")
def _link_create(L):
    R = L.m.objc
    obj = R.alloc(R.host("__CVDisplayLink"))
    R.state[obj] = {"link": None, "fn": 0, "info": 0, "block": 0}

    def call(link):
        st, at, then = R.state[obj], _time_stamp(R, link.last), _time_stamp(R, link.next)
        flags = R.data_cells.get("cv-flags") or R.data_cells.setdefault("cv-flags", R.m.alloc_data(8))
        if st["fn"]:
            _off_main(R, st["fn"], obj, at, then, 0, flags, st["info"])
        elif st["block"]:
            _off_main(R, R.m.u64(st["block"] + 16), st["block"], obj, at, then, 0, flags)
    R.state[obj]["link"] = Link(call, False)
    L.m.put_u64(L.arg({"CVDisplayLinkCreateWithActiveCGDisplays": 0, "CVDisplayLinkCreateWithCGDisplays": 2}.get(L.stub_kind, 1)), obj)
    L.ret(0)


def _off_main(R: Runtime, fn: int, *args) -> None:
    """Calls a function on a thread of its own, one call at a time."""
    from .dispatch import Item, enqueue, new_queue

    if "link-queue" not in R.data_cells:
        R.data_cells["link-queue"] = new_queue(R, "CVDisplayLink", False)
        R.data_cells["link-calls"] = []
    waiting = R.data_cells["link-calls"]
    if len(waiting) < 3:                                   # (behind: pictures are left out)
        waiting.append((fn, args))
        enqueue(R, R.data_cells["link-queue"], Item(R.m.stub_for("__mactowin_link_call"), 0))


@libc("_mactowin_link_call")
def _link_call(L):
    waiting = L.m.objc.data_cells["link-calls"]
    if waiting:
        fn, args = waiting[0]
        try:
            L.m.call(fn, *args)
        finally:
            waiting.pop(0)


@libc("CVDisplayLinkSetOutputCallback")
def _link_callback(L):
    L.m.objc.state[L.arg(0)].update(fn=L.arg(1), info=L.arg(2))
    L.ret(0)


@libc("CVDisplayLinkSetOutputHandler")
def _link_handler(L):
    L.m.objc.state[L.arg(0)]["block"] = L.m.call(L.m.stub_for("__Block_copy"), L.arg(1))
    L.ret(0)


@libc("CVDisplayLinkStart")
def _link_start(L):
    link = L.m.objc.state[L.arg(0)]["link"]
    running = link.running
    link.start(L.m.objc)
    L.ret(0 if not running else (-6671) & 0xFFFFFFFF)     # kCVReturnDisplayLinkAlreadyRunning


@libc("CVDisplayLinkStop")
def _link_stop(L):
    st = L.m.objc.state.get(L.arg(0))
    running = bool(st and st["link"].running)
    if st:
        st["link"].stop()
    L.ret(0 if running else (-6672) & 0xFFFFFFFF)


@libc("CVDisplayLinkIsRunning")
def _link_running(L):
    st = L.m.objc.state.get(L.arg(0)) if L.arg(0) else None
    L.ret(int(bool(st and st["link"].running)))


@libc("CVDisplayLinkRelease", "CVDisplayLinkRetain", "CVDisplayLinkSetCurrentCGDisplay", "CVDisplayLinkSetCurrentCGDisplayFromOpenGLContext")
def _link_ok(L):
    L.ret(L.arg(0) if L.stub_kind.endswith("Retain") else 0)


@libc("CVDisplayLinkGetCurrentCGDisplay")
def _link_display(L):
    L.ret(1)


@libc("CVDisplayLinkGetActualOutputVideoRefreshPeriod")
def _link_period(L):
    L.m.objc.ret_d(FRAME)


@libc("CVDisplayLinkGetNominalOutputVideoRefreshPeriod", "CVDisplayLinkGetOutputVideoLatency")
def _link_nominal(L):
    L.ret(1)                                               # a CVTime: value, scale and flags
    L.m.set_x(1, 60)


@libc("CVDisplayLinkGetCurrentTime")
def _link_time(L):
    R = L.m.objc
    L.m.write(L.arg(1), L.m.read(_time_stamp(R, now(R)), 80))
    L.ret(0)


@libc("CVGetCurrentHostTime")
def _host_time(L):
    L.ret(L.m.ticks(int(now(L.m.objc) * 1e9)))


@libc("CVGetHostClockFrequency")
def _host_frequency(L):
    L.m.objc.ret_d(float(L.m.ticks(10 ** 9)))


# ---- CADisplayLink: a message to a target, on the main thread

def new_link(R: Runtime, target: int, sel: int) -> int:
    obj = R.alloc(R.host("CADisplayLink"))
    name = R.m.cstr(sel).decode()
    st = R.state[obj] = {"loops": 0, "paused": False, "rate": 0}
    st["link"] = Link(lambda link: R.send(target, name, obj))
    return obj


@classmethod_("CADisplayLink", "displayLinkWithTarget:selector:")
def _ca_link(R, cls, sel):
    R.ret(new_link(R, R.x(2), R.x(3)))


for _n in ("NSView", "NSWindow", "NSScreen"):
    @method(_n, "displayLinkWithTarget:selector:")
    def _view_link(R, obj, sel):
        R.ret(new_link(R, R.x(2), R.x(3)))


@method("CADisplayLink", "addToRunLoop:forMode:", "removeFromRunLoop:forMode:", "invalidate", "setPaused:")
def _ca_link_run(R, obj, sel):
    st = R.state[obj]
    if sel == "setPaused:":
        st["paused"] = bool(R.x(2) & 0xFF)
    else:
        st["loops"] = 0 if sel == "invalidate" else max(0, st["loops"] + (1 if sel.startswith("add") else -1))
    st["link"].start(R) if st["loops"] and not st["paused"] else st["link"].stop()


@method("CADisplayLink", "isPaused")
def _ca_link_paused(R, obj, sel):
    R.ret(int(R.state[obj]["paused"]))


@method("CADisplayLink", "timestamp", "targetTimestamp", "duration")
def _ca_link_time(R, obj, sel):
    link = R.state[obj]["link"]
    R.ret_d({"timestamp": link.last, "targetTimestamp": link.next, "duration": FRAME}[sel])


@method("CADisplayLink", "setPreferredFramesPerSecond:", "setFrameInterval:", "setPreferredFrameRateRange:")
def _ca_link_rate(R, obj, sel):
    link = R.state[obj]["link"]
    if sel.startswith("setPreferredFrames"):
        R.state[obj]["rate"] = R.x(2)
        link.interval = 1 / max(1, min(60, R.x(2) or 60))
    elif sel == "setFrameInterval:":
        link.interval = max(1, R.x(2)) * FRAME


@method("CADisplayLink", "preferredFramesPerSecond", "frameInterval", "maximumFramesPerSecond")
def _ca_link_get_rate(R, obj, sel):
    R.ret({"preferredFramesPerSecond": R.state[obj]["rate"], "maximumFramesPerSecond": 60}.get(sel, 1))

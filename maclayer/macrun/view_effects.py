"""What happens to a view with everything in it: transparency, turning and scaling, shadows, filters, masks, blend modes. Such a
group is painted aside and then put where it belongs."""

from __future__ import annotations

import math
import struct
from typing import Dict, List, Optional, Tuple

from . import appkit
from .appkit import Runtime, view
from .appkit_extras import APPKIT_MODULES
from .foundation import py_str
from .objc import classmethod_, host_class, method

APPKIT_MODULES.add("view_effects")
IDENTITY = (1.0, 0.0, 0.0, 1.0)
host_class("CAFilter", "NSObject")


class Effects:
    __slots__ = ("alpha", "turn", "shadow", "filters", "blend")

    def __init__(self):
        self.alpha = 1.0
        self.turn: Tuple[float, float, float, float] = IDENTITY                    # about the view's corner
        self.shadow: Optional[tuple] = None                                       # (dx, dy down, radius, colour)
        self.filters: List[tuple] = []                                            # (name, {input: value})
        self.blend = ""


def _all(R: Runtime) -> Dict[int, Effects]:
    return R.data_cells.setdefault("view effects", {})                             # type: ignore[return-value]


def _of(R: Runtime, obj: int) -> Effects:
    return _all(R).setdefault(obj, Effects())


def _changed(R: Runtime, obj: int) -> None:
    e = _all(R).get(obj)
    if e is not None and e.alpha >= 0.999 and e.turn == IDENTITY and not e.shadow and not e.filters and not e.blend:
        del _all(R)[obj]                                   # (nothing left of it)
    appkit._changed(R, view(R, obj))


def effects(R: Runtime, v) -> Optional[Effects]:
    """What is to be done with a view and all in it (None: nothing, as with nearly all)."""
    e = _all(R).get(v.obj)
    if e is None and ("layer", v.obj) in R.state:
        from .coreanimation import layer_of

        st = layer_of(R, v)
        if st is not None and st["mask"]:
            return Effects()
    return e


# ======================================================================= the view's properties

@method("NSView", "setAlphaValue:")
def _set_alpha(R, obj, sel):
    a = max(0.0, min(1.0, R.d(0)))
    R.state.setdefault(("props", obj), {})["alphaValue"] = (0, a)
    _of(R, obj).alpha = a
    _changed(R, obj)


@method("NSView", "setFrameTransform:")
def _set_turn(R, obj, sel):
    _of(R, obj).turn = tuple(round(x, 9) for x in struct.unpack("<4d", R.m.read(R.x(2), 32)))        # type: ignore[assignment]
    _changed(R, obj)


@method("NSView", "setShadow:")
def _set_shadow(R, obj, sel):
    from .appkit_extras import _color_rgba

    new = R.x(2)
    R.state[("shadow", obj)] = new
    e = _of(R, obj)
    e.shadow = None
    if new:
        color = R.send(new, "shadowColor")
        dx, dy = R.send(new, "shadowOffset", full=True)[2][:2]
        rgba = _color_rgba(R, color) if color else (0.0, 0.0, 0.0, 1 / 3)
        if rgba and rgba[3] > 0.002:
            e.shadow = (dx, dy if view(R, obj).flipped else -dy, R.send(new, "shadowBlurRadius", float_result=True), rgba)
    _changed(R, obj)


@method("NSView", "shadow")
def _shadow(R, obj, sel):
    R.ret(R.state.get(("shadow", obj), 0))


@method("NSView", "setContentFilters:", "setCompositingFilter:", "setBackgroundFilters:")
def _set_filters(R, obj, sel):
    from .foundation_collections import _items

    new = R.x(2)
    R.state[(sel[3].lower() + sel[4:-1], obj)] = new
    if sel == "setContentFilters:":
        _of(R, obj).filters = [f for f in (R.state.get(i) for i in _items(R, new)) if isinstance(f, tuple) and f[0] == "ca filter"] if new else []
    elif sel == "setCompositingFilter:":
        f = R.state.get(new) if new else None
        _of(R, obj).blend = f[1] if isinstance(f, tuple) and f[0] == "ca filter" else f if isinstance(f, str) else ""
    _changed(R, obj)


@method("NSView", "contentFilters", "compositingFilter", "backgroundFilters")
def _filters(R, obj, sel):
    R.ret(R.state.get((sel, obj), 0))


# ======================================================================= CAFilter

@classmethod_("CAFilter", "filterWithType:", "filterWithName:")
def _filter(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = ("ca filter", py_str(R, R.x(2)) if R.x(2) else "", {})
    R.ret(obj)


@method("CAFilter", "initWithType:", "initWithName:")
def _filter_init(R, obj, sel):
    R.state[obj] = ("ca filter", py_str(R, R.x(2)) if R.x(2) else "", {})
    R.ret(obj)


@method("CAFilter", "setValue:forKey:")
def _filter_set(R, obj, sel):
    f, key = R.state.get(obj), py_str(R, R.x(3)) if R.x(3) else ""
    if isinstance(f, tuple):
        f[2][key] = R.x(2)


@method("CAFilter", "valueForKey:")
def _filter_get(R, obj, sel):
    f = R.state.get(obj)
    R.ret(f[2].get(py_str(R, R.x(2)), 0) if isinstance(f, tuple) else 0)


@method("CAFilter", "type", "name", "setName:", "isEnabled", "setEnabled:", "setDefaults")
def _filter_misc(R, obj, sel):
    from .foundation import new_string

    f = R.state.get(obj)
    if sel == "setName:":
        f[2]["name"] = R.x(2)                                                       # type: ignore[index]
    elif sel == "name":
        R.ret(f[2].get("name", 0))                                                  # type: ignore[index]
    elif sel == "type":
        R.ret(new_string(R, f[1]))                                                  # type: ignore[index]
    else:
        R.ret(1)


@method("CAFilter", "copy", "copyWithZone:")
def _filter_copy(R, obj, sel):
    f = R.state[obj]
    new = R.alloc(R.class_of(obj))
    R.state[new] = (f[0], f[1], dict(f[2]))
    R.ret(new)


def _number(R: Runtime, obj: int, default: float) -> float:
    return R.send(obj, "doubleValue", float_result=True) if obj else default


def _matrix(img, m: List[float]):
    """Colours through a 4 x 5 matrix (rows: red, green, blue, alpha of the result; the last column is added)."""
    from PIL import Image

    r, g, b, a = img.split()
    rgb = Image.merge("RGB", (r, g, b))
    out = rgb.convert("RGB", tuple(v * (255 if i % 4 == 3 else 1) for row in range(3) for i, v in enumerate((*m[row * 5:row * 5 + 3], m[row * 5 + 4]))))
    row = m[15:20]
    if row != [0.0, 0.0, 0.0, 1.0, 0.0]:
        light = rgb.convert("L", (row[0], row[1], row[2], row[4] * 255))
        a = Image.blend(Image.new("L", img.size), a, 1.0) if not any(row[:3]) and not row[4] else light
        if row[3] not in (0.0, 1.0) and not any(row[:3]):
            a = a.point(lambda v: min(255, round(v * row[3])))
    return Image.merge("RGBA", (*out.split(), a))


def _saturate(s: float) -> List[float]:
    r, g, b = 0.2126 * (1 - s), 0.7152 * (1 - s), 0.0722 * (1 - s)
    return [r + s, g, b, 0, 0, r, g + s, b, 0, 0, r, g, b + s, 0, 0, 0, 0, 0, 1, 0]


def _hue(angle: float) -> List[float]:
    c, s = math.cos(angle), math.sin(angle)
    return [0.213 + c * 0.787 - s * 0.213, 0.715 - c * 0.715 - s * 0.715, 0.072 - c * 0.072 + s * 0.928, 0, 0,
            0.213 - c * 0.213 + s * 0.143, 0.715 + c * 0.285 + s * 0.140, 0.072 - c * 0.072 - s * 0.283, 0, 0,
            0.213 - c * 0.213 - s * 0.787, 0.715 - c * 0.715 + s * 0.715, 0.072 + c * 0.928 + s * 0.072, 0, 0, 0, 0, 0, 1, 0]


def filtered(R: Runtime, img, kind: str, inputs: dict):
    from PIL import Image, ImageFilter

    amount = _number(R, inputs.get("inputAmount", 0), 1.0)
    if kind in ("gaussianBlur", "variableBlur"):
        radius = _number(R, inputs.get("inputRadius", 0), 0.0)
        if radius <= 0:
            return img
        r, g, b, a = img.split()                           # (colours count by how much there is of them)
        weighted = Image.merge("RGBA", tuple(Image.composite(x, Image.new("L", img.size), a) for x in (r, g, b)) + (a,)).filter(
            ImageFilter.GaussianBlur(radius))
        r, g, b, a = weighted.split()
        whole = a.point(lambda v: max(v, 1))
        from PIL import ImageMath

        out = [ImageMath.lambda_eval(lambda e, x=x: e["convert"](e["min"](e["x"] * 255 / e["a"], 255), "L"), x=x, a=whole)
               if hasattr(ImageMath, "lambda_eval") else x for x in (r, g, b)]
        return Image.merge("RGBA", (*out, a))
    if kind == "colorMatrix":
        value = inputs.get("inputColorMatrix", 0)
        raw = R.state.get(value)
        numbers = _matrix_of(R, value, raw)
        return _matrix(img, numbers) if numbers else img
    if kind == "colorSaturate":
        return _matrix(img, _saturate(amount))
    if kind == "colorHueRotate":
        return _matrix(img, _hue(_number(R, inputs.get("inputAngle", 0), 0.0)))
    if kind == "colorBrightness":
        k = amount
        return _matrix(img, [1, 0, 0, 0, k, 0, 1, 0, 0, k, 0, 0, 1, 0, k, 0, 0, 0, 1, 0])
    if kind == "colorContrast":
        k = (1 - amount) / 2
        return _matrix(img, [amount, 0, 0, 0, k, 0, amount, 0, 0, k, 0, 0, amount, 0, k, 0, 0, 0, 1, 0])
    if kind == "colorInvert":
        return _matrix(img, [-1, 0, 0, 0, 1, 0, -1, 0, 0, 1, 0, 0, -1, 0, 1, 0, 0, 0, 1, 0])
    if kind == "luminanceToAlpha":
        r, g, b, a = img.split()
        light = Image.merge("RGB", (r, g, b)).convert("L")
        return Image.merge("RGBA", (*[Image.new("L", img.size)] * 3, Image.composite(light, Image.new("L", img.size), a)))
    if kind in ("multiplyColor", "colorMonochrome"):
        from .appkit_extras import _color_rgba

        color = inputs.get("inputColor", 0)
        rgba = R.state.get(color)
        rgba = rgba if isinstance(rgba, tuple) and len(rgba) == 4 else _color_rgba(R, color) if color else (1, 1, 1, 1)
        if kind == "multiplyColor":
            return _matrix(img, [rgba[0], 0, 0, 0, 0, 0, rgba[1], 0, 0, 0, 0, 0, rgba[2], 0, 0, 0, 0, 0, rgba[3], 0])
        gray = [0.2126, 0.7152, 0.0722]
        rows: List[float] = []
        for i in range(3):
            rows += [(1 - amount) * (j == i) + amount * rgba[i] * gray[j] for j in range(3)] + [0, 0]
        return _matrix(img, rows + [0, 0, 0, 1, 0])
    return img


def _matrix_of(R: Runtime, value: int, raw) -> Optional[List[float]]:
    """The twenty numbers of an NSValue with a CAColorMatrix."""
    data = raw[1] if isinstance(raw, tuple) and len(raw) > 1 and isinstance(raw[1], (bytes, bytearray)) else None
    if data is None and value and R.responds(value, "getValue:"):
        at = R.m.libc.malloc_(160)
        R.send(value, "getValue:", at)
        data = R.m.read(at, 80)
        R.m.libc.free_(at)
    return list(struct.unpack("<20f", bytes(data[:80]))) if data and len(data) >= 80 else None


# ======================================================================= painting a group

BLENDS = {"multiplyBlendMode": "multiply", "screenBlendMode": "screen", "overlayBlendMode": "overlay", "darkenBlendMode": "darker",
          "lightenBlendMode": "lighter", "differenceBlendMode": "difference", "softLightBlendMode": "soft_light", "hardLightBlendMode": "hard_light",
          "plusL": "add", "plusLighter": "add", "plusD": "multiply", "plusDarker": "multiply"}


class Group:
    """A view with all in it, painted aside: draw with .painter, then finish()."""

    def __init__(self, R: Runtime, v, rect, around, onto, e: Effects):
        from .appkit_drawing import bitmap_drawing

        self.R, self.v, self.rect, self.onto, self.effects = R, v, rect, onto, e
        x, y, w, h = around
        grow = 0.0
        for f in e.filters:
            if f[1] == "gaussianBlur":
                grow += 3 * _number(R, f[2].get("inputRadius", 0), 0.0)
        if e.shadow:
            grow += abs(e.shadow[0]) + abs(e.shadow[1]) + 3 * e.shadow[2]
        x0, y0 = math.floor(max(x - grow, -2000)), math.floor(max(y - grow, -2000))
        x1, y1 = math.ceil(min(x + w + grow, 6000)), math.ceil(min(y + h + grow, 6000))
        self.at = (x0, y0)
        self.size = (max(1, x1 - x0), max(1, y1 - y0))
        self.ctx = bitmap_drawing(R, *self.size).ctx
        self.img = self.ctx.bitmap.img
        painter = self.ctx.painter._b.painter
        if hasattr(onto, "found"):                         # (a script wants to know what is written where)
            from .gui.image import Reader

            painter = Reader(painter.d, onto.measure)
        self.painter = painter
        self.painter.ox, self.painter.oy = -x0, -y0

    def finish(self) -> None:
        from PIL import Image, ImageChops, ImageFilter

        R, e, img = self.R, self.effects, self.img
        img = self._masked(img)
        for _kind, name, inputs in e.filters:
            img = filtered(R, img, name, inputs)
        if e.shadow:
            dx, dy, radius, (r, g, b, a) = e.shadow
            shape = img.getchannel("A")
            if radius > 0:
                shape = shape.filter(ImageFilter.GaussianBlur(radius / 2 if radius > 1 else radius))
            shade = Image.new("L", img.size)
            shade.paste(shape, (round(dx), round(dy)))
            under = Image.merge("RGBA", [Image.new("L", img.size, round(255 * max(0.0, min(1.0, c)))) for c in (r, g, b)] +
                                [shade.point(lambda v: round(v * a))])
            img = Image.alpha_composite(under, img)
        x, y = self.at
        w, h = self.size
        ca, cb, cc, cd = e.turn
        ox, oy = self.rect[0], self.rect[1]

        def there(px: float, py: float) -> Tuple[float, float]:
            px, py = px - ox, py - oy
            return ox + ca * px + cc * py, oy + cb * px + cd * py
        if e.turn != IDENTITY:
            corners = [there(px, py) for px in (x, x + w) for py in (y, y + h)]
            nx, ny = math.floor(min(c[0] for c in corners)), math.floor(min(c[1] for c in corners))
            nw = min(6000, math.ceil(max(c[0] for c in corners)) - nx)
            nh = min(6000, math.ceil(max(c[1] for c in corners)) - ny)
            det = ca * cd - cb * cc
            if abs(det) < 1e-9 or nw < 1 or nh < 1:
                return
            ia, ib, ic, id_ = cd / det, -cb / det, -cc / det, ca / det
            # (output pixel -> the pixel of the group it shows; PIL counts from corners and asks for middles itself)
            tx, ty = nx - ox, ny - oy
            img = img.transform((nw, nh), Image.AFFINE, (ia, ic, ia * tx + ic * ty + ox - x, ib, id_, ib * tx + id_ * ty + oy - y), Image.BICUBIC)
            x, y, w, h = nx, ny, nw, nh
        if hasattr(self.onto, "found"):
            for text, tx, ty, tw, th in self.painter.found:
                mx, my = there(tx + self.at[0] + tw / 2, ty + self.at[1] + th / 2)
                self.onto.found.append([text, self.onto.ox + mx - tw / 2, self.onto.oy + my - th / 2, tw, th])
        blend = BLENDS.get(e.blend)
        if blend and hasattr(self.onto, "img"):
            box = (round(self.onto.ox + x), round(self.onto.oy + y))
            below = self.onto.img.convert("RGBA").crop((*box, box[0] + w, box[1] + h))
            mixed = getattr(ImageChops, blend)(below.convert("RGB"), img.convert("RGB")).convert("RGBA")
            mixed.putalpha(img.getchannel("A"))
            img = mixed
        self.onto.image((float(x), float(y), float(w), float(h)), w, h, img.tobytes(), e.alpha)

    def _masked(self, img):
        """Only where the mask of the view's layer shows something."""
        from PIL import ImageChops

        from .appkit_drawing import bitmap_drawing
        from .coreanimation import concat, draw_layer, fit, in_flipped_view, inner, layer, layer_of, shown_in_view, view_picture

        st = layer_of(self.R, self.v)
        if st is None or not st["mask"]:
            return img
        fit(self.R, self.v, st)
        x, y, _w, h = self.rect
        shape = layer(self.R, st["mask"])
        if shape.view:                                     # a view's: what shows is in its subviews too
            out = img.copy()
            seen = view_picture(self.R, shape, *self.size, x - self.at[0], y - self.at[1])
            out.putalpha(ImageChops.multiply(img.getchannel("A"), seen.getchannel("A")))
            return out
        ctx = bitmap_drawing(self.R, *self.size).ctx
        mask = ctx.bitmap.img
        # the view's box in this picture: 0,0 is its lower left corner
        ctx.gs.ctm = concat((1.0, 0.0, 0.0, 1.0, x - self.at[0], self.size[1] - (y + h - self.at[1])), ctx.gs.ctm)
        now_ = shown_in_view(self.R, self.v, st)
        ctx.gs.ctm = concat(inner(now_), ctx.gs.ctm)
        draw_layer(self.R, ctx, shape, bool(now_["geometryFlipped"]) or in_flipped_view(self.R, self.v))
        ctx.finish()
        out = img.copy()
        out.putalpha(ImageChops.multiply(img.getchannel("A"), mask.getchannel("A")))
        return out

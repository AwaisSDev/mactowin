"""How what is painted meets what is there: Quartz's blend modes, on pixels with an alpha channel, and drawing kept aside until it is
complete (transparency layers)."""

from __future__ import annotations

import math
from typing import Callable, Dict, Tuple

NORMAL, MULTIPLY, SCREEN, OVERLAY, DARKEN, LIGHTEN, DODGE, BURN, SOFT, HARD, DIFFERENCE, EXCLUSION, HUE, SATURATION, COLOR, LUMINOSITY, \
    CLEAR, COPY, SOURCE_IN, SOURCE_OUT, SOURCE_ATOP, DESTINATION_OVER, DESTINATION_IN, DESTINATION_OUT, DESTINATION_ATOP, XOR, \
    PLUS_DARKER, PLUS_LIGHTER = range(28)                                          # CGBlendMode

# NSCompositingOperation -> CGBlendMode
OPERATIONS = (CLEAR, COPY, NORMAL, SOURCE_IN, SOURCE_OUT, SOURCE_ATOP, DESTINATION_OVER, DESTINATION_IN, DESTINATION_OUT, DESTINATION_ATOP,
              XOR, PLUS_DARKER, NORMAL, PLUS_LIGHTER, MULTIPLY, SCREEN, OVERLAY, DARKEN, LIGHTEN, DODGE, BURN, SOFT, HARD, DIFFERENCE,
              EXCLUSION, HUE, SATURATION, COLOR, LUMINOSITY)

# how much of the source and of the destination stays: "1", "0", or an alpha (s, d) or what it leaves (S, D)
KEEP: Dict[int, Tuple[str, str]] = {
    CLEAR: ("0", "0"), COPY: ("1", "0"), SOURCE_IN: ("d", "0"), SOURCE_OUT: ("D", "0"), SOURCE_ATOP: ("d", "S"),
    DESTINATION_OVER: ("D", "1"), DESTINATION_IN: ("0", "s"), DESTINATION_OUT: ("0", "S"), DESTINATION_ATOP: ("D", "s"),
    XOR: ("D", "S"), PLUS_LIGHTER: ("1", "1")}


def operation(op: int) -> int:
    return OPERATIONS[op] if 0 <= op < len(OPERATIONS) else NORMAL


def _each(fn: Callable[[int, int], int]):
    """A mode that Pillow does not have, one channel at a time (s over d)."""
    from PIL import Image

    def mix(s, d):
        known: Dict[Tuple[int, int], int] = {}
        out = bytearray()
        for pair in zip(s.tobytes(), d.tobytes()):
            if pair not in known:
                known[pair] = max(0, min(255, fn(*pair)))
            out.append(known[pair])
        return Image.frombytes(s.mode, s.size, bytes(out))
    return mix


def _light(c) -> float:
    return 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2]


def _with_light(c, light: float) -> tuple:
    d = light - _light(c)
    c = [v + d for v in c]
    low, high = min(c), max(c)
    if low < 0:
        c = [light + (v - light) * light / (light - low) for v in c]
    if high > 255:
        c = [light + (v - light) * (255 - light) / (high - light) for v in c]
    return tuple(c)


def _with_saturation(c, much: float) -> tuple:
    low, high = min(c), max(c)
    return tuple((v - low) * much / (high - low) for v in c) if high > low else (0.0, 0.0, 0.0)


def _colors(mode: int, s, d):
    """The modes that look at a whole color: its hue, saturation and lightness."""
    from PIL import Image

    def one(a, b):
        if mode == HUE:
            return _with_light(_with_saturation(a, max(b) - min(b)), _light(b))
        if mode == SATURATION:
            return _with_light(_with_saturation(b, max(a) - min(a)), _light(b))
        return _with_light(a, _light(b)) if mode == COLOR else _with_light(b, _light(a))
    known: Dict[tuple, bytes] = {}
    out = bytearray()
    x, y = s.tobytes(), d.tobytes()
    for i in range(0, len(x), 3):
        pair = (x[i:i + 3], y[i:i + 3])
        if pair not in known:
            known[pair] = bytes(max(0, min(255, round(v))) for v in one(*pair))
        out += known[pair]
    return Image.frombytes("RGB", s.size, bytes(out))


def _blended(mode: int, s, d):
    """The color two opaque ones make."""
    from PIL import ImageChops as I

    if mode >= HUE:
        return _colors(mode, s, d)
    if mode == EXCLUSION:
        return I.subtract(I.screen(s, d), I.multiply(s, d))
    if mode == DODGE:
        return _each(lambda a, b: 0 if not b else 255 if a == 255 else b * 255 // (255 - a))(s, d)
    if mode == BURN:
        return _each(lambda a, b: 255 if b == 255 else 0 if not a else 255 - (255 - b) * 255 // a)(s, d)
    if mode == SOFT:
        return _each(_soft)(s, d)
    if mode == OVERLAY:
        return I.hard_light(d, s)
    return {MULTIPLY: I.multiply, SCREEN: I.screen, DARKEN: I.darker, LIGHTEN: I.lighter, HARD: I.hard_light, DIFFERENCE: I.difference}[mode](
        *((d, s) if mode == HARD else (s, d)))


def _soft(a: int, b: int) -> int:
    s, d = a / 255, b / 255
    if s <= 0.5:
        return round(255 * (d - (1 - 2 * s) * d * (1 - d)))
    root = ((16 * d - 12) * d + 4) * d if d <= 0.25 else math.sqrt(d)
    return round(255 * (d + (2 * s - 1) * (root - d)))


def mixed(there, source, mode: int, cover=None):
    """RGBA pictures of one size: what is there with source painted on it. cover: how much of each pixel that touches (L)."""
    from PIL import Image
    from PIL import ImageChops as I

    s, d = source.convert("RGBa"), there.convert("RGBa")                           # (premultiplied)
    sa, da = s.getchannel(3), d.getchannel(3)

    def times(picture, by):
        return Image.merge("RGBa", [I.multiply(band, by) for band in picture.split()])

    def plus(a, b):
        return Image.merge("RGBa", [I.add(x, y) for x, y in zip(a.split(), b.split())])
    if mode in KEEP:
        nothing = Image.new("RGBa", s.size, (0, 0, 0, 0))
        amounts = {"s": sa, "d": da, "S": I.invert(sa), "D": I.invert(da)}
        parts = [nothing if how == "0" else picture if how == "1" else times(picture, amounts[how])
                 for how, picture in zip(KEEP[mode], (s, d))]
        out = plus(*parts)
    elif mode == PLUS_DARKER:                              # 1 - ((1 - s) + (1 - d)), of premultiplied parts
        alpha = I.add(sa, da)
        dark = [I.subtract(alpha, I.add(I.subtract(sa, a), I.subtract(da, b))) for a, b in zip(s.split()[:3], d.split()[:3])]
        out = Image.merge("RGBa", [*dark, alpha])
    else:
        out = plus(times(s, I.invert(da)), times(d, I.invert(sa)))
        both = I.multiply(sa, da)
        if mode == NORMAL:
            color = source.convert("RGB")
        else:
            color = _blended(mode, source.convert("RGB"), there.convert("RGB"))
        out = plus(out, Image.merge("RGBa", [*(I.multiply(c, both) for c in color.split()), both]))
    if cover is not None:
        out = Image.composite(out, d, cover)
    return out.convert("RGBA")


class Mixing:
    """A painter whose colors and pictures meet what is there in some other way than lying on it."""

    def __init__(self, painter, mode: int):
        self.p, self.mode = painter, mode

    def __getattr__(self, name):
        return getattr(self.p, name)

    def _ink(self, name: str, color, *args, **more) -> None:
        """One of the painter's own shapes, drawn aside in full color to see which pixels it covers."""
        from PIL import Image

        r, g, b, a = (max(0, min(255, round(255 * v))) for v in (list(color) + [1.0])[:4])
        img = self.p.img
        other = beside(self.p, (0, 0, *img.size))
        getattr(other, name)(*args, color=(1.0, 1.0, 1.0, 1.0), **more)
        give_back(other, self.p, (0, 0))
        cover = other.img.getchannel("A")
        box = cover.getbbox()
        if box:
            size = (box[2] - box[0], box[3] - box[1])
            self.p.mix(Image.new("RGBA", size, (r, g, b, a)), cover.crop(box), box[:2], self.mode)

    def fill_rect(self, r, color):
        self._ink("fill_rect", color, r)

    def fill_path(self, contours, color, even_odd=False):
        self._ink("fill_path", color, contours, even_odd=even_odd)

    def stroke_path(self, contours, color, width, cap=0, join=0, miter=10.0):
        self._ink("stroke_path", color, contours, width=width, cap=cap, join=join, miter=miter)

    def text(self, x, y, s, size, bold, color):
        self._ink("text", color, x, y, s, size, bold)

    def text_on(self, x, baseline, s, size, bold, color):
        self._ink("text_on", color, x, baseline, s, size, bold)

    def image(self, r, width, height, rgba, alpha=1.0):
        from PIL import Image

        x, y, w, h = r
        if w < 1 or h < 1 or not width or not height:
            return
        src = Image.frombytes("RGBA", (width, height), bytes(rgba))
        size = (max(1, int(round(w))), max(1, int(round(h))))
        if size != src.size:
            src = src.resize(size, Image.LANCZOS)
        if alpha < 1.0:
            src.putalpha(src.getchannel("A").point(lambda a: int(a * alpha)))
        self.p.mix(src, None, (int(round(self.p.ox + x)), int(round(self.p.oy + y))), self.mode)


class Nothing:
    """In place of a painter that cannot mix: the view gets a surface of its own and is painted again."""

    def __init__(self, painter):
        self.p = painter

    def __getattr__(self, name):
        if name in ("fill_rect", "fill_path", "stroke_path", "text", "text_on", "image", "shadow", "clear_rect"):
            return lambda *a, **k: None
        return getattr(self.p, name)


def beside(painter, box):
    """A painter with a clear surface of its own for this box of pixels (x, y, width, height), in the other's coordinates."""
    from PIL import Image, ImageDraw

    from .image import PilPainter, Reader

    x, y, w, h = box
    draw = ImageDraw.Draw(Image.new("RGBA", (max(1, int(w)), max(1, int(h))), (0, 0, 0, 0)))
    if hasattr(painter, "found"):                          # (a script wants to know what is written where)
        new = Reader(draw, painter.measure)
        new.ox, new.oy = painter.ox - x, painter.oy - y
    else:
        new = PilPainter(draw, painter.ox - x, painter.oy - y)
    return new


def give_back(painter, onto, box) -> None:
    """What was written on a surface of its own is on this one now."""
    if hasattr(onto, "found"):
        onto.found.extend([text, x + box[0], y + box[1], w, h] for text, x, y, w, h in getattr(painter, "found", ()))


def shaded(img, by, blur: float, color):
    """A picture with the shadow of all of it."""
    from PIL import Image, ImageFilter

    r, g, b, a = color
    shape = img.getchannel("A")
    if blur > 0:
        shape = shape.filter(ImageFilter.GaussianBlur(blur / 2))
    shade = Image.new("L", img.size)
    shade.paste(shape, (round(by[0]), round(by[1])))
    under = Image.merge("RGBA", [Image.new("L", img.size, round(255 * max(0.0, min(1.0, c)))) for c in (r, g, b)] + [shade.point(lambda v: round(v * a))])
    return Image.alpha_composite(under, img)


# ======================================================================= views that mix

def mixers(R) -> set:
    """The classes of views whose drawing mixes with what they have drawn already. (Each of macOS's views has a surface of its own; here
    only these do, to spare the others the way over one.)"""
    return R.data_cells.setdefault("mixing views", set())


def draw_mixing(R, v, p, draw: Callable) -> None:
    """draw(painter) for a view at the painter's origin; aside, if it is one of those."""
    if R.class_of(v.obj) not in mixers(R):
        draw(p)
        if R.class_of(v.obj) not in mixers(R):             # (it did not turn out to be one)
            return
    w, h = math.ceil(v.frame[2]), math.ceil(v.frame[3])
    if not (0 < w <= 8000 and 0 < h <= 8000):
        return
    box = (int(round(p.ox)), int(round(p.oy)), w, h)
    own = beside(p, box)
    draw(own)
    p.image((float(box[0] - p.ox), float(box[1] - p.oy), float(w), float(h)), w, h, own.img.tobytes(), 1.0)
    give_back(own, p, box)

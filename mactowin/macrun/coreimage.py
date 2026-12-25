"""Core Image: CIColor, CIImage, CIFilter and CIContext, drawn with Pillow.

A CIImage is a recipe: a rectangle (its extent; None: without end) and a function that gives the pixels of any rectangle. Core
Image's coordinates have y upwards; Pillow's pictures have their first row at the top."""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Optional, Tuple

from . import appkit
from .appkit_extras import _color_rgba, _decode
from .coregraphics_image import new_image, pixels
from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import _cls_new, _new, _varargs, new_dictionary
from .objc import Runtime, data_provider, host_class, message_fallback

for _n in ("CIColor", "CIImage", "CIFilter", "CIContext", "CIVector", "CIKernel", "CISampler", "CIDetector"):
    host_class(_n, "NSObject")
for _n in ("CIColorKernel", "CIWarpKernel", "CIBlendKernel"):
    host_class(_n, "CIKernel")

Box = Tuple[int, int, int, int]                            # x0, y0, x1, y1: y upwards
WHITE, CLEAR = (1.0, 1.0, 1.0, 1.0), (0.0, 0.0, 0.0, 0.0)
FAR = 1e30


class Picture:
    def __init__(self, extent: Optional[Tuple[float, float, float, float]], render: Callable[[Box], object], color: Optional[tuple] = None):
        self.extent, self.render, self.color = extent, render, color

    def box(self) -> Box:
        x, y, w, h = self.extent or (0.0, 0.0, 1.0, 1.0)
        return math.floor(x), math.floor(y), math.ceil(x + w), math.ceil(y + h)


def _blank(box: Box, color=(0, 0, 0, 0)):
    from PIL import Image

    return Image.new("RGBA", (max(1, box[2] - box[0]), max(1, box[3] - box[1])), color)


def of_pixels(img, x: int = 0, y: int = 0) -> Picture:
    """A picture with its lower left corner at (x, y)."""
    def render(box: Box):
        out = _blank(box)
        out.paste(img, (x - box[0], box[3] - (y + img.height)))
        return out
    return Picture((float(x), float(y), float(img.width), float(img.height)), render)


def of_color(rgba) -> Picture:
    fill = tuple(int(max(0.0, min(1.0, c)) * 255 + 0.5) for c in rgba)
    return Picture(None, lambda box: _blank(box, fill), tuple(rgba))


def _joined(a, b):
    if a is None or b is None:
        return None
    x, y = min(a[0], b[0]), min(a[1], b[1])
    return x, y, max(a[0] + a[2], b[0] + b[2]) - x, max(a[1] + a[3], b[1] + b[3]) - y


def _common(a, b):
    if a is None or b is None:
        return a or b
    x, y = max(a[0], b[0]), max(a[1], b[1])
    return x, y, max(0.0, min(a[0] + a[2], b[0] + b[2]) - x), max(0.0, min(a[1] + a[3], b[1] + b[3]) - y)


def cropped(p: Picture, rect) -> Picture:
    extent = _common(p.extent, rect)

    def render(box: Box):
        x0, y0, x1, y1 = Picture(extent, p.render).box()
        inner = max(x0, box[0]), max(y0, box[1]), min(x1, box[2]), min(y1, box[3])
        out = _blank(box)
        if inner[2] > inner[0] and inner[3] > inner[1]:
            out.paste(p.render(inner), (inner[0] - box[0], box[3] - inner[3]))
        return out
    return Picture(extent, render)


def _through(t, x: float, y: float):
    a, b, c, d, tx, ty = t
    return a * x + c * y + tx, b * x + d * y + ty


def moved(p: Picture, t: tuple) -> Picture:
    """Under an affine transform."""
    if p.color is not None:
        return p
    a, b, c, d, tx, ty = t
    det = a * d - b * c or 1e-12
    back = (d / det, -b / det, -c / det, a / det, (c * ty - d * tx) / det, (b * tx - a * ty) / det)
    x, y, w, h = p.extent or (0.0, 0.0, 0.0, 0.0)
    corners = [_through(t, px, py) for px, py in ((x, y), (x + w, y), (x, y + h), (x + w, y + h))]
    left, low = min(q[0] for q in corners), min(q[1] for q in corners)
    extent = (left, low, max(q[0] for q in corners) - left, max(q[1] for q in corners) - low) if p.extent else None

    def render(box: Box):
        from PIL import Image

        if (a, b, c, d) == (1.0, 0.0, 0.0, 1.0) and tx == int(tx) and ty == int(ty):
            return p.render((box[0] - int(tx), box[1] - int(ty), box[2] - int(tx), box[3] - int(ty)))
        ends = [_through(back, px, py) for px, py in ((box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3]))]
        src = (math.floor(min(q[0] for q in ends)) - 1, math.floor(min(q[1] for q in ends)) - 1,
               math.ceil(max(q[0] for q in ends)) + 1, math.ceil(max(q[1] for q in ends)) + 1)
        if p.extent is not None:
            bx = p.box()
            src = max(src[0], bx[0] - 1), max(src[1], bx[1] - 1), min(src[2], bx[2] + 1), min(src[3], bx[3] + 1)
        if src[2] <= src[0] or src[3] <= src[1]:
            return _blank(box)
        img = p.render(src)
        shrink = max(1.0, math.sqrt(abs(1.0 / det)))
        if shrink > 1.5:                                     # (Pillow samples points: average first)
            small = max(1, round(img.width / shrink)), max(1, round(img.height / shrink))
            fx, fy = small[0] / img.width, small[1] / img.height
            img = img.convert("RGBa").resize(small, Image.BOX)
        else:
            fx = fy = 1.0
            img = img.convert("RGBa")
        # from a pixel of the result (its middle, y downwards) to one of the source
        ia, ib, ic, idd, itx, ity = back
        # u = box x0 + i, v = box y1 - j; sx = ia u + ic v + itx - src x0; sy = src y1 - (ib u + id v + ity)
        coefficients = (ia * fx, -ic * fx, (ia * box[0] + ic * box[3] + itx - src[0]) * fx,
                        -ib * fy, idd * fy, (src[3] - (ib * box[0] + idd * box[3] + ity)) * fy)
        size = (box[2] - box[0], box[3] - box[1])
        return img.transform(size, Image.AFFINE, coefficients, Image.BILINEAR).convert("RGBA")
    return Picture(extent, render)


def clamped(p: Picture) -> Picture:
    """The colours at its edges go on without end."""
    def render(box: Box):
        from PIL import Image

        x0, y0, x1, y1 = p.box()
        img = p.render((x0, y0, x1, y1))
        xs = [min(max(x, x0), x1 - 1) - x0 for x in range(box[0], box[2])]
        ys = [min(max(y, y0), y1 - 1) for y in range(box[1], box[3])]
        first = Image.new("RGBA", (len(xs), img.height))
        begin = 0
        for i in range(1, len(xs) + 1):                      # runs of columns that go on one by one, or stay the same
            if i == len(xs) or xs[i] != xs[i - 1] + 1 and xs[i] != xs[i - 1] or i - begin > 1 and (xs[i] - xs[i - 1]) != (xs[begin + 1] - xs[begin]):
                piece = img.crop((xs[begin], 0, xs[i - 1] + 1, img.height))
                first.paste(piece.resize((i - begin, img.height), Image.NEAREST) if piece.width != i - begin else piece, (begin, 0))
                begin = i
        out = Image.new("RGBA", (len(xs), len(ys)))
        for j, y in enumerate(reversed(ys)):
            out.paste(first.crop((0, y1 - 1 - y, first.width, y1 - y)), (0, j))
        return out
    return Picture(None, render)


def over(top: Picture, below: Picture) -> Picture:
    def render(box: Box):
        from PIL import Image

        return Image.alpha_composite(below.render(box), top.render(box))
    return Picture(_joined(top.extent, below.extent), render)


def each_pixel(p: Picture, change: Callable) -> Picture:
    """A filter that looks at one pixel at a time: change(RGBA picture) -> RGBA picture."""
    if p.color is not None:
        return of_color(tuple(c / 255 for c in change(p.render((0, 0, 1, 1))).getpixel((0, 0))))
    return Picture(p.extent, lambda box: change(p.render(box)))


def _rgb(change: Callable) -> Callable:
    """Applies to the colours and leaves the alpha."""
    def go(img):
        alpha = img.getchannel("A")
        out = change(img.convert("RGB")).convert("RGB")
        out.putalpha(alpha)
        return out
    return go


def _matrix(rows) -> Callable:
    """Each new colour as sums of the old ones and a constant (0...1)."""
    flat = [v if i < 3 else v * 255.0 for row in rows for i, v in enumerate(row)]
    return _rgb(lambda img: img.convert("RGB", flat))


def _curve(f: Callable[[float], float]) -> Callable:
    table = [int(max(0.0, min(1.0, f(i / 255))) * 255 + 0.5) for i in range(256)]
    return _rgb(lambda img: img.point(table * 3))


LUMA = (0.2126, 0.7152, 0.0722)


def _saturation(s: float, brightness: float = 0.0, contrast: float = 1.0) -> Callable:
    base = brightness + 0.5 - 0.5 * contrast
    return _matrix([[contrast * (LUMA[c] * (1 - s) + (s if c == r else 0.0)) for c in range(3)] + [base] for r in range(3)])


def _mono(color, amount: float = 1.0) -> Callable:
    return _matrix([[amount * LUMA[c] * color[r] + (1 - amount) * (c == r) for c in range(3)] + [0.0] for r in range(3)])


def _hue(angle: float) -> Callable:
    c, s = math.cos(angle), math.sin(angle)
    third, root = (1 - c) / 3, s / math.sqrt(3)
    m = [[c + third, third - root, third + root], [third + root, c + third, third - root], [third - root, third + root, c + third]]
    return _matrix([row + [0.0] for row in m])


def blurred(p: Picture, radius: float, box_blur: bool = False) -> Picture:
    from PIL import ImageFilter

    grow = math.ceil(radius if box_blur else 3 * radius)
    how = ImageFilter.BoxBlur(radius) if box_blur else ImageFilter.GaussianBlur(radius)

    def render(box: Box):
        img = p.render((box[0] - grow, box[1] - grow, box[2] + grow, box[3] + grow))
        return img.convert("RGBa").filter(how).crop((grow, grow, img.width - grow, img.height - grow)).convert("RGBA")
    x, y, w, h = p.extent or (0, 0, 0, 0)
    return p if p.color is not None or radius <= 0 else Picture((x - grow, y - grow, w + 2 * grow, h + 2 * grow) if p.extent else None, render)


def _sharp(p: Picture, amount: float, radius: float) -> Picture:
    from PIL import ImageFilter

    return Picture(p.extent, lambda box: _rgb(lambda i: i.filter(ImageFilter.UnsharpMask(radius, int(amount * 100), 0)))(p.render(box)))


BLENDS = {"Multiply": "multiply", "Screen": "screen", "Darken": "darker", "Lighten": "lighter", "Difference": "difference", "Overlay": "overlay",
          "HardLight": "hard_light", "SoftLight": "soft_light", "Addition": "add"}


def _blend(name: str, top: Picture, below: Picture) -> Picture:
    def render(box: Box):
        from PIL import Image, ImageChops

        a, b = top.render(box), below.render(box)
        mixed = getattr(ImageChops, BLENDS[name])(b.convert("RGB"), a.convert("RGB")).convert("RGB")
        mixed.putalpha(255)
        shown = Image.composite(mixed, a, b.getchannel("A"))   # (where nothing is below, the upper one as it is)
        shown.putalpha(a.getchannel("A"))
        return Image.alpha_composite(b, shown)
    return Picture(_joined(top.extent, below.extent), render)


def _masked(inside: Picture, outside: Picture, mask: Picture) -> Picture:
    def render(box: Box):
        from PIL import Image

        m = mask.render(box)
        light = Image.composite(m.convert("L"), Image.new("L", m.size), m.getchannel("A"))
        return Image.composite(inside.render(box), outside.render(box), light)
    return Picture(_joined(inside.extent, outside.extent), render)


def _pixellated(p: Picture, size: float, center) -> Picture:
    from PIL import Image

    step = max(1, round(size))

    def render(box: Box):
        x0 = math.floor((box[0] - center[0]) / step) * step + round(center[0])
        y1 = math.ceil((box[3] - center[1]) / step) * step + round(center[1])
        nx, ny = math.ceil((box[2] - x0) / step), math.ceil((y1 - box[1]) / step)
        img = p.render((x0, y1 - ny * step, x0 + nx * step, y1)).convert("RGBa").resize((nx, ny), Image.BOX)
        big = img.resize((nx * step, ny * step), Image.NEAREST).convert("RGBA")
        return big.crop((box[0] - x0, y1 - box[3], box[2] - x0, y1 - box[1]))
    return Picture(p.extent, render)


def _average(p: Picture, rect) -> Picture:
    from PIL import Image

    whole = cropped(p, rect) if rect else p
    one = whole.render(whole.box()).convert("RGBa").resize((1, 1), Image.BOX).convert("RGBA")
    return of_pixels(one)


def _gradient(a, b, ca, cb, radial: Optional[Tuple[float, float]] = None) -> Picture:
    def render(box: Box):
        from PIL import Image

        w, h = box[2] - box[0], box[3] - box[1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = dx * dx + dy * dy or 1.0
        out = bytearray()
        for j in range(h):
            y = box[3] - j - 0.5
            for i in range(w):
                x = box[0] + i + 0.5
                if radial:
                    t = (math.hypot(x - a[0], y - a[1]) - radial[0]) / ((radial[1] - radial[0]) or 1.0)
                else:
                    t = ((x - a[0]) * dx + (y - a[1]) * dy) / length
                t = max(0.0, min(1.0, t))
                out += bytes(int((p + (q - p) * t) * 255 + 0.5) for p, q in zip(ca, cb))
        return Image.frombytes("RGBA", (w, h), bytes(out))
    return Picture(None, render)


def _checkers(center, c0, c1, width: float) -> Picture:
    def render(box: Box):
        from PIL import Image

        fill = [bytes(int(c * 255 + 0.5) for c in rgba) for rgba in (c0, c1)]
        out = bytearray()
        for j in range(box[3] - box[1]):
            row = math.floor((box[3] - j - 0.5 - center[1]) / width)
            for i in range(box[2] - box[0]):
                out += fill[(row + math.floor((box[0] + i + 0.5 - center[0]) / width)) % 2]
        return Image.frombytes("RGBA", (box[2] - box[0], box[3] - box[1]), bytes(out))
    return Picture(None, render)


def _qr(message: bytes, level: str) -> Picture:
    from PIL import Image

    from .qrcode import encode

    rows = encode(message, level)
    n = len(rows) + 2                                         # (Core Image leaves one module of margin)
    img = Image.new("RGBA", (n, n), (255, 255, 255, 255))
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                img.putpixel((x + 1, y + 1), (0, 0, 0, 255))
    return of_pixels(img)


# name -> (inputs with their defaults, what gives the picture). A default that is a type has to be given.
IMAGE = "image"
_V = Dict[str, object]
FILTERS: Dict[str, Tuple[Dict[str, object], Callable[[_V], Optional[Picture]]]] = {
    "CIGaussianBlur": ({"Image": IMAGE, "Radius": 10.0}, lambda v: blurred(v["Image"], v["Radius"])),
    "CIBoxBlur": ({"Image": IMAGE, "Radius": 10.0}, lambda v: blurred(v["Image"], v["Radius"], True)),
    "CIDiscBlur": ({"Image": IMAGE, "Radius": 8.0}, lambda v: blurred(v["Image"], v["Radius"], True)),
    "CIColorControls": ({"Image": IMAGE, "Saturation": 1.0, "Brightness": 0.0, "Contrast": 1.0},
                        lambda v: each_pixel(v["Image"], _saturation(v["Saturation"], v["Brightness"], v["Contrast"]))),
    "CIExposureAdjust": ({"Image": IMAGE, "EV": 0.0}, lambda v: each_pixel(v["Image"], _curve(lambda x: (x ** 2.2 * 2 ** v["EV"]) ** (1 / 2.2)))),
    "CIGammaAdjust": ({"Image": IMAGE, "Power": 1.0}, lambda v: each_pixel(v["Image"], _curve(lambda x: x ** v["Power"]))),
    "CIHueAdjust": ({"Image": IMAGE, "Angle": 0.0}, lambda v: each_pixel(v["Image"], _hue(v["Angle"]))),
    "CIVibrance": ({"Image": IMAGE, "Amount": 0.0}, lambda v: each_pixel(v["Image"], _saturation(1.0 + v["Amount"] / 2))),
    "CISepiaTone": ({"Image": IMAGE, "Intensity": 1.0}, lambda v: each_pixel(v["Image"], _mono((1.08, 0.87, 0.65), v["Intensity"]))),
    "CIColorMonochrome": ({"Image": IMAGE, "Color": (0.6, 0.45, 0.3, 1.0), "Intensity": 1.0},
                          lambda v: each_pixel(v["Image"], _mono(v["Color"], v["Intensity"]))),
    "CIColorInvert": ({"Image": IMAGE}, lambda v: each_pixel(v["Image"], _curve(lambda x: 1 - x))),
    "CIPhotoEffectMono": ({"Image": IMAGE}, lambda v: each_pixel(v["Image"], _saturation(0.0))),
    "CIPhotoEffectNoir": ({"Image": IMAGE}, lambda v: each_pixel(v["Image"], _saturation(0.0, 0.0, 1.3))),
    "CIPhotoEffectTonal": ({"Image": IMAGE}, lambda v: each_pixel(v["Image"], _saturation(0.0, 0.05, 0.9))),
    "CIMaximumComponent": ({"Image": IMAGE}, lambda v: each_pixel(v["Image"], _rgb(lambda i: _extreme(i, True)))),
    "CIMinimumComponent": ({"Image": IMAGE}, lambda v: each_pixel(v["Image"], _rgb(lambda i: _extreme(i, False)))),
    "CIColorPosterize": ({"Image": IMAGE, "Levels": 6.0},
                         lambda v: each_pixel(v["Image"], _curve(lambda x: math.floor(min(x, 0.999) * v["Levels"]) / max(1.0, v["Levels"] - 1)))),
    "CIColorThreshold": ({"Image": IMAGE, "Threshold": 0.5}, lambda v: each_pixel(v["Image"], _curve(lambda x: float(x >= v["Threshold"])))),
    "CIColorMatrix": ({"Image": IMAGE, "RVector": (1.0, 0.0, 0.0, 0.0), "GVector": (0.0, 1.0, 0.0, 0.0), "BVector": (0.0, 0.0, 1.0, 0.0),
                       "AVector": (0.0, 0.0, 0.0, 1.0), "BiasVector": CLEAR}, lambda v: each_pixel(v["Image"], _color_matrix(v))),
    "CIFalseColor": ({"Image": IMAGE, "Color0": (0.3, 0.0, 0.0, 1.0), "Color1": (1.0, 0.9, 0.8, 1.0)}, lambda v: each_pixel(v["Image"], _two_colors(v))),
    "CIMaskToAlpha": ({"Image": IMAGE}, lambda v: each_pixel(v["Image"], _to_alpha)),
    "CIAffineTransform": ({"Image": IMAGE, "Transform": (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)}, lambda v: moved(v["Image"], v["Transform"])),
    "CIAffineClamp": ({"Image": IMAGE, "Transform": (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)}, lambda v: clamped(moved(v["Image"], v["Transform"]))),
    "CICrop": ({"Image": IMAGE, "Rectangle": (-FAR, -FAR, 2 * FAR, 2 * FAR)}, lambda v: cropped(v["Image"], v["Rectangle"])),
    "CILanczosScaleTransform": ({"Image": IMAGE, "Scale": 1.0, "AspectRatio": 1.0},
                                lambda v: moved(v["Image"], (v["Scale"] * v["AspectRatio"], 0.0, 0.0, v["Scale"], 0.0, 0.0))),
    "CIStraightenFilter": ({"Image": IMAGE, "Angle": 0.0},
                           lambda v: moved(v["Image"], (math.cos(v["Angle"]), math.sin(v["Angle"]), -math.sin(v["Angle"]), math.cos(v["Angle"]), 0.0, 0.0))),
    "CIPixellate": ({"Image": IMAGE, "Center": (150.0, 150.0), "Scale": 8.0}, lambda v: _pixellated(v["Image"], v["Scale"], v["Center"])),
    "CIUnsharpMask": ({"Image": IMAGE, "Radius": 2.5, "Intensity": 0.5}, lambda v: _sharp(v["Image"], v["Intensity"], v["Radius"])),
    "CISharpenLuminance": ({"Image": IMAGE, "Sharpness": 0.4, "Radius": 1.69}, lambda v: _sharp(v["Image"], v["Sharpness"], v["Radius"])),
    "CIAreaAverage": ({"Image": IMAGE, "Extent": None}, lambda v: _average(v["Image"], v["Extent"])),
    "CIConstantColorGenerator": ({"Color": WHITE}, lambda v: of_color(v["Color"])),
    "CILinearGradient": ({"Point0": (0.0, 0.0), "Point1": (200.0, 200.0), "Color0": WHITE, "Color1": (0.0, 0.0, 0.0, 1.0)},
                         lambda v: _gradient(v["Point0"], v["Point1"], v["Color0"], v["Color1"])),
    "CIRadialGradient": ({"Center": (150.0, 150.0), "Radius0": 5.0, "Radius1": 100.0, "Color0": WHITE, "Color1": (0.0, 0.0, 0.0, 1.0)},
                         lambda v: _gradient(v["Center"], v["Center"], v["Color0"], v["Color1"], (v["Radius0"], v["Radius1"]))),
    "CICheckerboardGenerator": ({"Center": (150.0, 150.0), "Color0": WHITE, "Color1": (0.0, 0.0, 0.0, 1.0), "Width": 80.0},
                                lambda v: _checkers(v["Center"], v["Color0"], v["Color1"], v["Width"])),
    "CIQRCodeGenerator": ({"Message": b"", "CorrectionLevel": "M"}, lambda v: _qr(v["Message"], v["CorrectionLevel"])),
    "CISourceOverCompositing": ({"Image": IMAGE, "BackgroundImage": IMAGE}, lambda v: over(v["Image"], v["BackgroundImage"])),
    "CIBlendWithMask": ({"Image": IMAGE, "BackgroundImage": of_color(CLEAR), "MaskImage": IMAGE},
                        lambda v: _masked(v["Image"], v["BackgroundImage"], v["MaskImage"])),
}
for _n in BLENDS:
    FILTERS[f"CI{_n}{'Compositing' if _n == 'Addition' else 'BlendMode'}"] = (
        {"Image": IMAGE, "BackgroundImage": IMAGE}, lambda v, name=_n: _blend(name, v["Image"], v["BackgroundImage"]))
FILTERS["CIMultiplyCompositing"] = FILTERS["CIMultiplyBlendMode"]


def _extreme(img, most: bool):
    from PIL import Image, ImageChops

    r, g, b = img.split()
    pick = ImageChops.lighter if most else ImageChops.darker
    v = pick(pick(r, g), b)
    return Image.merge("RGB", (v, v, v))


def _color_matrix(v: _V) -> Callable:
    rows, bias = [v[k] for k in ("RVector", "GVector", "BVector")], v["BiasVector"]
    rgb = _matrix([list(row[:3]) + [bias[i] + row[3]] for i, row in enumerate(rows)])
    alpha = v["AVector"]

    def go(img):
        out = rgb(img)
        if tuple(alpha) != (0.0, 0.0, 0.0, 1.0) or bias[3]:
            a = img.getchannel("A").point([int(max(0, min(255, i * alpha[3] + 255 * bias[3]))) for i in range(256)])
            out.putalpha(a)
        return out
    return go


def _two_colors(v: _V) -> Callable:
    a, b = v["Color0"], v["Color1"]
    return _matrix([[LUMA[c] * (b[r] - a[r]) for c in range(3)] + [a[r]] for r in range(3)])


def _to_alpha(img):
    from PIL import Image

    out = Image.new("RGBA", img.size, (255, 255, 255, 255))
    out.putalpha(img.convert("L"))
    return out


# ======================================================================= CIColor

def new_color(R: Runtime, rgba) -> int:
    obj = R.alloc(R.host("CIColor"))
    R.state[obj] = tuple(float(c) for c in rgba)
    return obj


@_cls_new("CIColor", "colorWithRed:green:blue:", "colorWithRed:green:blue:alpha:", "colorWithRed:green:blue:colorSpace:",
          "colorWithRed:green:blue:alpha:colorSpace:")
def _color_make(R, cls, sel):
    R.ret(new_color(R, (R.d(0), R.d(1), R.d(2), R.d(3) if "alpha" in sel else 1.0)))


@_new("CIColor", "initWithRed:green:blue:", "initWithRed:green:blue:alpha:")
def _color_init(R, obj, sel):
    R.state[obj] = (R.d(0), R.d(1), R.d(2), R.d(3) if "alpha" in sel else 1.0)
    R.ret(obj)


@_new("CIColor", "initWithColor:", "initWithCGColor:")
def _color_init_from(R, obj, sel):
    R.state[obj] = tuple(_color_rgba(R, R.x(2)))
    R.ret(obj)


@_cls_new("CIColor", "colorWithCGColor:")
def _color_from(R, cls, sel):
    R.ret(new_color(R, _color_rgba(R, R.x(2))))


@_cls_new("CIColor", "colorWithString:")
def _color_string(R, cls, sel):
    R.ret(new_color(R, ([float(p) for p in py_str(R, R.x(2)).split()] + [1.0])[:4]))


for _n, _c in (("blackColor", (0, 0, 0, 1)), ("whiteColor", WHITE), ("grayColor", (.5, .5, .5, 1)), ("redColor", (1, 0, 0, 1)),
               ("greenColor", (0, 1, 0, 1)), ("blueColor", (0, 0, 1, 1)), ("cyanColor", (0, 1, 1, 1)), ("magentaColor", (1, 0, 1, 1)),
               ("yellowColor", (1, 1, 0, 1)), ("clearColor", CLEAR)):
    _cls_new("CIColor", _n)(lambda R, cls, sel, c=_c: R.ret(new_color(R, c)))

for _i, _n in enumerate(("red", "green", "blue", "alpha")):
    _new("CIColor", _n)(lambda R, obj, sel, i=_i: R.ret_d(R.state.get(obj, WHITE)[i]))


@_new("CIColor", "numberOfComponents")
def _color_count(R, obj, sel):
    R.ret(4)


@_new("CIColor", "components")
def _color_components(R, obj, sel):
    import struct

    cells = R.data_cells.setdefault("cicolor-components", {})
    if obj not in cells:
        cells[obj] = R.m.libc.malloc_(32)
        R.m.write(cells[obj], struct.pack("<4d", *R.state[obj]))
    R.ret(cells[obj])


@_new("CIColor", "colorSpace")
def _color_space(R, obj, sel):
    space = R.alloc(R.host("__CGColorSpace"))
    R.state[space] = 3
    R.ret(space)


@_new("CIColor", "stringRepresentation", "description")
def _color_text(R, obj, sel):
    R.ret(new_string(R, " ".join(f"{c:g}" for c in R.state[obj])))


@_cls_new("NSColor", "colorWithCIColor:")
def _nscolor(R, cls, sel):
    R.ret(appkit._color(R, R.state.get(R.x(2), (0, 0, 0, 1))))


@_new("NSColor", "CIColor")
def _to_cicolor(R, obj, sel):
    R.ret(new_color(R, _color_rgba(R, obj)))


# ======================================================================= CIVector

@_cls_new("CIVector", "vectorWithX:", "vectorWithX:Y:", "vectorWithX:Y:Z:", "vectorWithX:Y:Z:W:", "vectorWithCGPoint:", "vectorWithCGRect:",
          "vectorWithCGAffineTransform:")
def _vector(R, cls, sel):
    import struct

    n = {"vectorWithCGPoint:": 2, "vectorWithCGRect:": 4}.get(sel, sel.count(":"))
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = struct.unpack("<6d", R.m.read(R.x(2), 48)) if "Affine" in sel else tuple(R.d(i) for i in range(n))
    R.ret(obj)


@_cls_new("CIVector", "vectorWithValues:count:")
def _vector_values(R, cls, sel):
    import struct

    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = struct.unpack(f"<{R.x(3)}d", R.m.read(R.x(2), 8 * R.x(3)))
    R.ret(obj)


for _i, _n in enumerate("XYZW"):
    _new("CIVector", _n)(lambda R, obj, sel, i=_i: R.ret_d((tuple(R.state[obj]) + (0.0,) * 4)[i]))


@_new("CIVector", "valueAtIndex:")
def _vector_at(R, obj, sel):
    v = R.state[obj]
    R.ret_d(v[R.x(2)] if R.x(2) < len(v) else 0.0)


@_new("CIVector", "count")
def _vector_count(R, obj, sel):
    R.ret(len(R.state[obj]))


@_new("CIVector", "CGPointValue", "CGRectValue")
def _vector_geometry(R, obj, sel):
    R.ret_d(*(tuple(R.state[obj]) + (0.0,) * 4)[:2 if "Point" in sel else 4])


# ======================================================================= CIImage

def picture(R: Runtime, obj: int) -> Optional[Picture]:
    p = R.state.get(obj) if obj else None
    return p if isinstance(p, Picture) else None


def new_picture(R: Runtime, p: Optional[Picture]) -> int:
    if p is None:
        return 0
    obj = R.alloc(R.host("CIImage"))
    R.state[obj] = p
    return obj


def _of_rgba(px) -> Optional[Picture]:
    from PIL import Image

    return of_pixels(Image.frombytes("RGBA", (px[0], px[1]), bytes(px[2]))) if px else None


def _source(R: Runtime, sel: str, x: int) -> Optional[Picture]:
    from .foundation_extras import data_bytes, url_path

    if not x:
        return None
    if "CGImage" in sel:
        return _of_rgba(pixels(R, x))
    if "BitmapImageRep" in sel:
        return _of_rgba(pixels(R, R.send(x, "CGImage")))
    if "ithData:" in sel:
        return _of_rgba(_decode(data_bytes(R, x)))
    if "ContentsOfURL" in sel:
        try:
            with open(R.m.map_path(url_path(R, x)), "rb") as f:
                return _of_rgba(_decode(f.read()))
        except OSError:
            return None
    if "Color:" in sel:
        return of_color(R.state.get(x, WHITE))
    if "PixelBuffer" in sel or "ImageBuffer" in sel:
        from .coregraphics_image import Format, to_rgba
        from .pixelbuffers import ARGB, BGRA, RGBA

        b = R.state.get(x)
        info = {BGRA: 0x2002, ARGB: 0x2, RGBA: 0x1}.get(b.format)
        rgba = to_rgba(R.m.read(b.address, b.row * b.height), Format(b.width, b.height, 8, 32, b.row, info, 3)) if info else None
        return _of_rgba((b.width, b.height, rgba)) if rgba else None
    return None


_SOURCES = ("CGImage:", "CGImage:options:", "Data:", "Data:options:", "ContentsOfURL:", "ContentsOfURL:options:", "Color:", "CVPixelBuffer:",
            "CVPixelBuffer:options:", "CVImageBuffer:", "CVImageBuffer:options:", "BitmapImageRep:")


@_cls_new("CIImage", *(f"imageWith{s}" for s in _SOURCES))
def _image_with(R, cls, sel):
    R.ret(new_picture(R, _source(R, sel, R.x(2))))


@_new("CIImage", *(f"initWith{s}" for s in _SOURCES))
def _image_init(R, obj, sel):
    p = _source(R, sel, R.x(2))
    if p is not None:
        R.state[obj] = p
    R.ret(obj if p is not None else 0)


@_cls_new("CIImage", "emptyImage")
def _image_empty(R, cls, sel):
    R.ret(new_picture(R, Picture((0.0, 0.0, 0.0, 0.0), _blank)))


@_new("CIImage", "extent")
def _image_extent(R, obj, sel):
    R.ret_d(*(picture(R, obj).extent or (-8.98846567431158e307, -8.98846567431158e307, 1.7976931348623157e308, 1.7976931348623157e308)))


def _transform(R: Runtime) -> tuple:
    import struct

    return struct.unpack("<6d", R.m.read(R.x(2), 48))


@_new("CIImage", "imageByApplyingTransform:", "imageByApplyingTransform:highQualityDownsample:")
def _image_transform(R, obj, sel):
    R.ret(new_picture(R, moved(picture(R, obj), _transform(R))))


@_new("CIImage", "imageByCroppingToRect:")
def _image_crop(R, obj, sel):
    R.ret(new_picture(R, cropped(picture(R, obj), tuple(R.d(i) for i in range(4)))))


@_new("CIImage", "imageByClampingToExtent")
def _image_clamp(R, obj, sel):
    R.ret(new_picture(R, clamped(picture(R, obj))))


@_new("CIImage", "imageByClampingToRect:")
def _image_clamp_rect(R, obj, sel):
    R.ret(new_picture(R, clamped(cropped(picture(R, obj), tuple(R.d(i) for i in range(4))))))


@_new("CIImage", "imageByCompositingOverImage:")
def _image_over(R, obj, sel):
    below = picture(R, R.x(2))
    R.ret(new_picture(R, over(picture(R, obj), below)) if below else obj)


@_new("CIImage", "imageByApplyingGaussianBlurWithSigma:")
def _image_blur(R, obj, sel):
    R.ret(new_picture(R, blurred(picture(R, obj), R.d(0))))


@_new("CIImage", "imageByApplyingFilter:withInputParameters:", "imageByApplyingFilter:")
def _image_filter(R, obj, sel):
    f = _make_filter(R, py_str(R, R.x(2)))
    if not f:
        return R.ret(0)
    st = R.state[f]
    st["values"]["Image"] = obj
    if "Parameters" in sel and R.x(3):
        _take(R, st, R.x(3))
    R.ret(_output(R, f))


@_new("CIImage", "imageBySettingAlphaOneInExtent:", "imageByPremultiplyingAlpha", "imageByUnpremultiplyingAlpha", "imageBySamplingNearest",
      "imageBySamplingLinear", "imageByInsertingIntermediate", "imageByColorMatchingWorkingSpaceToColorSpace:",
      "imageByColorMatchingColorSpaceToWorkingSpace:")
def _image_same(R, obj, sel):
    R.ret(obj)


@_new("CIImage", "properties")
def _image_properties(R, obj, sel):
    R.ret(new_dictionary(R, []))


@_new("CIImage", "colorSpace")
def _image_space(R, obj, sel):
    _color_space(R, obj, sel)


@_new("CIImage", "CGImage", "pixelBuffer", "url")
def _image_nothing(R, obj, sel):
    p = picture(R, obj)
    R.ret(_rendered(R, p, p.box()) if sel == "CGImage" and p.extent else 0)


def _rendered(R: Runtime, p: Picture, box: Box) -> int:
    img = p.render(box)
    return new_image(R, img.width, img.height, img.tobytes())


# ======================================================================= CIFilter

def _make_filter(R: Runtime, name: str) -> int:
    if name not in FILTERS:
        return 0
    obj = R.alloc(R.host("CIFilter"))
    R.state[obj] = {"name": name, "values": {}}
    return obj


def _take(R: Runtime, st: dict, dictionary: int) -> None:
    for k, v in R.state.get(dictionary, {}).values():
        st["values"][_key(py_str(R, k))] = v


def _key(k: str) -> str:
    return k[5:] if k.startswith("input") else k[:1].upper() + k[1:]


@_cls_new("CIFilter", "filterWithName:", "filterWithName:withInputParameters:", "filterWithName:keysAndValues:")
def _filter_named(R, cls, sel):
    obj = _make_filter(R, py_str(R, R.x(2)) if R.x(2) else "")
    if obj and "Parameters" in sel and R.x(3):
        _take(R, R.state[obj], R.x(3))
    elif obj and "keysAnd" in sel and R.x(3):
        words = _varargs(R, R.x(3))
        for k, v in zip(words[::2], words[1::2]):
            R.state[obj]["values"][_key(py_str(R, k))] = v
    R.ret(obj)


@_cls_new("CIFilter", "filterNamesInCategory:", "filterNamesInCategories:")
def _filter_names(R, cls, sel):
    R.ret(new_array(R, [new_string(R, n) for n in sorted(FILTERS)]))


@_new("CIFilter", "setDefaults")
def _filter_defaults(R, obj, sel):
    pass                                                      # (they hold wherever nothing is set)


@_new("CIFilter", "name")
def _filter_name(R, obj, sel):
    R.ret(new_string(R, R.state[obj]["name"]))


@_new("CIFilter", "setName:", "setEnabled:")
def _filter_names_set(R, obj, sel):
    pass


@_new("CIFilter", "inputKeys", "outputKeys")
def _filter_keys(R, obj, sel):
    keys = [f"input{k}" for k in FILTERS[R.state[obj]["name"]][0]] if sel == "inputKeys" else ["outputImage"]
    R.ret(new_array(R, [new_string(R, k) for k in keys]))


@_new("CIFilter", "attributes")
def _filter_attributes(R, obj, sel):
    name = R.state[obj]["name"]
    shown = [("CIAttributeFilterName", new_string(R, name)), ("CIAttributeFilterDisplayName", new_string(R, name[2:]))]
    for k, default in FILTERS[name][0].items():
        one = [(new_string(R, "CIAttributeDefault"), new_number(R, default, "d"))] if isinstance(default, float) else []
        shown.append((f"input{k}", new_dictionary(R, one)))
    R.ret(new_dictionary(R, [(new_string(R, k), v) for k, v in shown]))


@_new("CIFilter", "setValue:forKey:", "setValue:forKeyPath:")
def _filter_set(R, obj, sel):
    values, k = R.state[obj]["values"], _key(py_str(R, R.x(3)))
    if R.x(2):
        values[k] = R.x(2)
    else:
        values.pop(k, None)


@_new("CIFilter", "valueForKey:", "valueForKeyPath:")
def _filter_get(R, obj, sel):
    key = py_str(R, R.x(2))
    if key == "outputImage":
        return R.ret(_output(R, obj))
    st, k = R.state[obj], _key(key)
    if k in st["values"]:
        return R.ret(st["values"][k])
    default = FILTERS[st["name"]][0].get(k)
    R.ret(new_number(R, default, "d") if isinstance(default, float) else 0)


@_new("CIFilter", "outputImage")
def _filter_output(R, obj, sel):
    R.ret(_output(R, obj))


def _plain(R: Runtime, value, like):
    """An input as Python has it: pictures, numbers, vectors, colours, transforms, text and data."""
    from .foundation_extras import data_bytes

    if not isinstance(value, int):
        return value
    if like is IMAGE or isinstance(like, Picture):
        return picture(R, value)
    if isinstance(like, float):
        return R.send(value, "doubleValue", float_result=True)
    if isinstance(like, bytes):
        return data_bytes(R, value)
    if isinstance(like, str):
        return py_str(R, value)
    if R.is_kind(value, "NSAffineTransform"):
        import struct

        at = R.m.libc.malloc_(48)
        saved = R.m.x(8)
        R.m.set_x(8, at)
        R.send(value, "transformStruct")
        R.m.set_x(8, saved)
        out = struct.unpack("<6d", R.m.read(at, 48))
        R.m.libc.free_(at)
        return out
    if R.is_kind(value, "NSValue") and not R.is_kind(value, "NSNumber"):
        import struct

        out = R.m.libc.malloc_(48)
        R.send(value, "getValue:", out)
        found = struct.unpack("<6d", R.m.read(out, 48))
        R.m.libc.free_(out)
        return found[:len(like)] if isinstance(like, tuple) else found[:4]
    if R.is_kind(value, "NSColor"):
        return tuple(_color_rgba(R, value))
    return R.state.get(value)


def _output(R: Runtime, obj: int) -> int:
    st = R.state[obj]
    inputs, make = FILTERS[st["name"]]
    values = {k: _plain(R, st["values"][k], like) if k in st["values"] else like for k, like in inputs.items()}
    if any(v is None and inputs[k] is not None or isinstance(v, str) and inputs[k] is IMAGE for k, v in values.items()):
        return 0                                              # (an image is missing)
    return new_picture(R, make(values))


@message_fallback
def property_of_filter(R: Runtime, obj: int, c, sel: str) -> bool:
    """[filter setRadius:3], filter.inputImage...: the methods of the protocols newer SDKs have for each filter."""
    if c.is_meta or not R.is_kind(obj, "CIFilter"):
        return False
    st = R.state.get(obj)
    known = FILTERS[st["name"]][0] if isinstance(st, dict) else {}
    if sel.startswith("set") and sel.count(":") == 1:
        k = _key(sel[3:4].lower() + sel[4:-1])
        if k not in known:
            return False
        st["values"][k] = R.m.s(0) if isinstance(known[k], float) else R.m.x(2)
        return True
    k = _key(sel)
    if ":" in sel or k not in known:
        return False
    v = st["values"].get(k, known[k])
    if isinstance(known[k], float):
        R.ret_f(v if isinstance(v, float) else R.send(v, "doubleValue", float_result=True))
    else:
        R.ret(v if isinstance(v, int) else 0)
    return True


# ======================================================================= CIContext

@_cls_new("CIContext", "context", "contextWithOptions:", "contextWithCGContext:options:", "contextWithMTLDevice:", "contextWithMTLDevice:options:",
          "contextWithMTLCommandQueue:", "contextWithMTLCommandQueue:options:")
def _context(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = {"cg": R.x(2) if "CGContext" in sel else 0}
    R.ret(obj)


@_new("CIContext", "init", "initWithOptions:")
def _context_init(R, obj, sel):
    R.state[obj] = {"cg": 0}
    R.ret(obj)


@_new("CIContext", "clearCaches", "reclaimResources")
def _context_nothing(R, obj, sel):
    pass


@_new("CIContext", "createCGImage:fromRect:", "createCGImage:fromRect:format:colorSpace:", "createCGImage:fromRect:format:colorSpace:deferred:")
def _context_image(R, obj, sel):
    p = picture(R, R.x(2))
    x, y, w, h = (R.d(i) for i in range(4))
    if p is None or w <= 0 or h <= 0 or w > 1 << 15 or h > 1 << 15:
        return R.ret(0)
    R.ret(_rendered(R, p, (math.floor(x), math.floor(y), math.ceil(x + w), math.ceil(y + h))))


def _draw_into(R: Runtime, cg: int, p: Picture, to, source) -> None:
    from . import coregraphics
    from .coregraphics_image import draw_cg_image

    c = coregraphics._ctx(R, cg)
    if c is None or p is None or source[2] <= 0 or source[3] <= 0:
        return
    box = (math.floor(source[0]), math.floor(source[1]), math.ceil(source[0] + source[2]), math.ceil(source[1] + source[3]))
    draw_cg_image(R, c, to, _rendered(R, p, box), False)


@_new("CIContext", "drawImage:inRect:fromRect:")
def _context_draw(R, obj, sel):
    _draw_into(R, R.state[obj]["cg"], picture(R, R.x(2)), tuple(R.d(i) for i in range(4)), tuple(R.d(4 + i) for i in range(4)))


@_new("CIImage", "drawInRect:fromRect:operation:fraction:")
def _image_draw(R, obj, sel):
    cg = R.send(R.send(R.host("NSGraphicsContext").addr, "currentContext"), "CGContext")
    _draw_into(R, cg, picture(R, obj), tuple(R.d(i) for i in range(4)), tuple(R.d(4 + i) for i in range(4)))


@_new("CIContext", "render:toBitmap:rowBytes:bounds:format:colorSpace:")
def _context_bitmap(R, obj, sel):
    """(image, void *, bytes in a row, rectangle, format, colour space): RGBA8 unless the format says BGRA8 or ARGB8"""
    p, x, y, w, h = picture(R, R.x(2)), *(int(R.d(i)) for i in range(4))
    img = p.render((x, y, x + w, y + h)).convert("RGBa")
    r, g, b, a = img.split()
    from PIL import Image

    order = {_format(R, "BGRA8"): (b, g, r, a), _format(R, "ARGB8"): (a, r, g, b)}.get(R.x(5) & 0xFFFFFFFF, (r, g, b, a))
    data = Image.merge("RGBA", order).tobytes()
    for row in range(h):
        R.m.write(R.x(3) + row * R.x(4), data[4 * w * row: 4 * w * (row + 1)])


_FORMATS = {"ARGB8": 0x105, "BGRA8": 0x106, "RGBA8": 0x108, "ABGR8": 0x107, "RGBAh": 0x7F, "RGBAf": 0x8F, "R8": 0x101}


def _format(_R: Runtime, name: str) -> int:
    return _FORMATS[name]


@_new("CIContext", "render:toCVPixelBuffer:", "render:toCVPixelBuffer:bounds:colorSpace:")
def _context_buffer(R, obj, sel):
    from .coregraphics_image import Format, from_rgba

    p, b = picture(R, R.x(2)), R.state.get(R.x(3))
    x, y = (int(R.d(0)), int(R.d(1))) if "bounds" in sel else (0, 0)
    img = p.render((x, y, x + b.width, y + b.height))
    data = from_rgba(img.tobytes(), Format(b.width, b.height, 8, 32, b.row, 0x2002, 3))
    if data:
        R.m.write(b.address, data)


@_new("CIContext", "PNGRepresentationOfImage:format:colorSpace:options:", "JPEGRepresentationOfImage:colorSpace:options:",
      "TIFFRepresentationOfImage:format:colorSpace:options:")
def _context_file(R, obj, sel):
    import io

    from .foundation_extras import new_data

    p, out = picture(R, R.x(2)), io.BytesIO()
    img = p.render(p.box())
    (img.convert("RGB") if sel.startswith("JPEG") else img).save(out, sel.split("Rep")[0])
    R.ret(new_data(R, out.getvalue()))


@_new("CIContext", "workingColorSpace")
def _context_space(R, obj, sel):
    _color_space(R, obj, sel)


@_new("CIContext", "inputImageMaximumSize", "outputImageMaximumSize")
def _context_most(R, obj, sel):
    R.ret_d(16384.0, 16384.0)


@_new("NSGraphicsContext", "CIContext")
def _graphics_ci(R, obj, sel):
    kept = R.data_cells.setdefault("ci-contexts", {})
    cg = R.send(obj, "CGContext")
    if cg not in kept:
        kept[cg] = R.alloc(R.host("CIContext"))
        R.state[kept[cg]] = {"cg": cg}
    R.ret(kept[cg])


# ======================================================================= AppKit's side

@_cls_new("NSCIImageRep", "imageRepWithCIImage:")
def _rep_with(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithCIImage:", R.x(2)))


@_new("NSCIImageRep", "initWithCIImage:")
@_new("NSBitmapImageRep", "initWithCIImage:")
def _rep_init(R, obj, sel):
    from .appkit_bitmaps import new_rep

    p = picture(R, R.x(2))
    if p is None or p.extent is None:
        return R.ret(0)
    R.data_cells.setdefault("ci-of-rep", {})
    img = p.render(p.box())
    made = new_rep(R, img.width, img.height, img.tobytes())
    R.data_cells["ci-of-rep"][made] = R.x(2)
    R.ret(made)


@_new("NSImageRep", "CIImage")
def _rep_image(R, obj, sel):
    R.ret(R.data_cells.get("ci-of-rep", {}).get(obj, 0))


# ======================================================================= the names of things

_INPUTS = ("Image", "BackgroundImage", "TargetImage", "MaskImage", "DepthImage", "Radius", "Scale", "Intensity", "Color", "EV", "Extent", "Angle",
           "AspectRatio", "Center", "Saturation", "Brightness", "Contrast", "Sharpness", "Time", "Transform", "Version", "Width", "RefractionIndex")
_TEXTS = {**{f"kCIInput{n}Key": f"input{n}" for n in _INPUTS}, "kCIOutputImageKey": "outputImage",
          **{f"kCIAttribute{n}": f"CIAttribute{n}" for n in ("FilterName", "FilterDisplayName", "FilterCategories", "Default", "Identity", "Min", "Max",
                                                             "SliderMin", "SliderMax", "Class", "Type", "DisplayName", "Name", "Description")},
          **{f"kCICategory{n}": f"CICategory{n}" for n in ("Blur", "ColorAdjustment", "ColorEffect", "CompositeOperation", "Generator", "Gradient",
                                                           "Stylize", "Sharpen", "GeometryAdjustment", "BuiltIn", "StillImage", "Video")},
          "kCIContextUseSoftwareRenderer": "software_renderer", "kCIContextWorkingColorSpace": "working_color_space",
          "kCIContextOutputColorSpace": "output_color_space", "kCIContextWorkingFormat": "working_format", "kCIImageColorSpace": "CIImageColorSpace"}
for _n, _text in _TEXTS.items():
    def _provide(R: Runtime, text=_text) -> int:
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, new_string(R, text))
        return cell
    data_provider("_" + _n)(_provide)
for _n, _number in _FORMATS.items():
    def _provide_format(R: Runtime, number=_number) -> int:
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, number)
        return cell
    data_provider(f"_kCIFormat{_n}")(_provide_format)

__all__: List[str] = ["Picture", "of_pixels", "of_color", "FILTERS"]

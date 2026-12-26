"""What views look like: every view maclayer draws itself, through a painter both backends provide.

A painter works in points with the origin at the top left of what is being drawn:
    fill_rect text text_on image
    fill_path(contours, color, even_odd)             contours: lists of points
    stroke_path(contours, color, width, cap, join, miter)     contours: (points, closed)
    push(x, y, clip=None)   move the origin to (x, y), drawing only inside clip (a rect, old origin)
    pop()                   undo the last push
    save(), clip_rect(r), clip_path(contours, even_odd), restore()
and has the shapes of Shapes, made of these.
"""

from __future__ import annotations

import math
from typing import List, Tuple

from ..graphics import PathData

TEXT = (0.12, 0.12, 0.12, 1.0)
DIMMED = (0.62, 0.62, 0.62, 1.0)
BORDER = (0.74, 0.74, 0.74, 1.0)
WHITE = (1.0, 1.0, 1.0, 1.0)
SELECTION = (0.70, 0.84, 1.0, 1.0)
ACCENT = (0.0, 0.478, 1.0, 1.0)

Font = Tuple[float, bool]


def pixels(at: float, size: float) -> Tuple[int, int]:
    """The pixels a filled stretch takes up: (first, one past the last). One thinner than a pixel gets the pixel its middle
    lies in, so that a hairline never falls out of its view."""
    first, last = math.floor(at + 0.5), math.floor(at + size + 0.5)
    if last <= first:
        first = math.floor(at + size / 2)
        last = first + 1
    return first, last


class Shapes:
    """Simple shapes for a painter: crisp where their sides lie along the axes. Lines stay inside their rect."""

    def stroke_rect(self, r, color, width) -> None:
        x, y, w, h = r
        t = max(1.0, round(width))
        if w <= 2 * t or h <= 2 * t:
            return self.fill_rect(r, color)
        for bar in ((x, y, w, t), (x, y + h - t, w, t), (x, y + t, t, h - 2 * t), (x + w - t, y + t, t, h - 2 * t)):
            self.fill_rect(bar, color)

    def _shape(self, path: PathData, color, fill, width) -> None:
        if fill:
            self.fill_path([pts for pts, _c in path.contours()], color)
        else:
            self.stroke_path(path.contours(), color, width)

    def _inset(self, r, fill, width):
        d = 0.0 if fill else width / 2
        return r[0] + d, r[1] + d, max(0.0, r[2] - 2 * d), max(0.0, r[3] - 2 * d)

    def oval(self, r, color, fill, width) -> None:
        path = PathData()
        path.ellipse(*self._inset(r, fill, width))
        self._shape(path, color, fill, width)

    def round_rect(self, r, rx, ry, color, fill, width) -> None:
        path = PathData()
        path.rounded(*self._inset(r, fill, width), rx, ry)
        self._shape(path, color, fill, width)

    def shadow(self, contours, even_odd, offset, blur, color) -> None:
        """A blurred copy of a filled shape, moved by offset."""
        from PIL import Image, ImageDraw, ImageFilter

        from .image import PilPainter

        pts = [p for c in contours for p in c]
        pad = int(blur) + 2
        x0, y0 = math.floor(min(p[0] for p in pts)) - pad, math.floor(min(p[1] for p in pts)) - pad
        w = math.ceil(max(p[0] for p in pts)) + pad - x0
        h = math.ceil(max(p[1] for p in pts)) + pad - y0
        img = Image.new("RGBA", (w, h), tuple(int(max(0.0, min(1.0, v)) * 255) for v in color[:3]) + (0,))
        mask = PilPainter(ImageDraw.Draw(img), -x0, -y0)._cover(contours, even_odd)
        if mask is None:
            return
        full = Image.new("L", (w, h), 0)
        full.paste(mask[0], mask[1][:2])
        full = full.filter(ImageFilter.GaussianBlur(blur / 2)).point(lambda v: int(v * color[3]))
        img.putalpha(full)
        self.image((x0 + offset[0], y0 + offset[1], w, h), w, h, img.tobytes(), 1.0)

    def polygon(self, pts, color) -> None:
        if len(pts) > 2:
            self.fill_path([list(pts)], color)

    def polyline(self, pts, color, width, closed) -> None:
        if len(pts) < 2:
            return
        if int(round(width)) % 2 and all(a[0] == b[0] or a[1] == b[1] for a, b in zip(pts, pts[1:])):
            pts = [(int(x) + 0.5, int(y) + 0.5) for x, y in pts]        # along the pixels, not between them
        self.stroke_path([(list(pts), closed)], color, max(1.0, width))


def line_height(font: Font) -> float:
    return font[0] * 1.3


def wrap(b, text: str, font: Font, width: float) -> List[str]:
    """text broken into lines no wider than width, at spaces when it can."""
    out: List[str] = []
    for para in text.split("\n"):
        if width <= 0 or b.text_width(para, font) <= width + 0.5:
            out.append(para)
            continue
        line = ""
        for word in para.replace("\t", "    ").split(" "):
            trial = f"{line} {word}" if line else word
            if b.text_width(trial, font) <= width:
                line = trial
                continue
            if line:
                out.append(line)
            while word and b.text_width(word, font) > width:     # one word wider than the line
                n = max(1, int(len(word) * width / max(b.text_width(word, font), 1.0)))
                while n > 1 and b.text_width(word[:n], font) > width:
                    n -= 1
                out.append(word[:n])
                word = word[n:]
            line = word
        out.append(line)
    return out


def truncated(b, text: str, font: Font, width: float, mode: int = 4) -> str:
    """text with an ellipsis when it is wider than width: at its end, or (NSLineBreakMode) 3 start, 5 middle."""
    if b.text_width(text, font) <= width + 0.5:              # (frames are rounded)
        return text
    lo, hi = 0, len(text)
    if mode in (3, 5):
        def kept(n: int) -> str:
            tail = n if mode == 3 else n // 2
            return text[:n - tail] + "…" + (text[len(text) - tail:] if tail else "")
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if b.text_width(kept(mid), font) <= width else (lo, mid - 1)
        return kept(lo)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if b.text_width(text[:mid] + "…", font) <= width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + "…"


def text_in(b, p, rect, text: str, font: Font, color=TEXT, align: int = 0, middle: bool = True,
            ellipsis: bool = False, wraps: bool = False, cut: int = 4, most: int = 0) -> None:
    """Draw text in rect. align: 0 left, 1 center, 2 right; cut: where a line that is too long loses text;
    most: how many lines at most, 0 for any number."""
    x, y, w, h = rect
    lh = line_height(font)
    lines = wrap(b, text, font, w) if wraps else text.split("\n")
    if most and len(lines) > most:
        lines = lines[:most - 1] + [truncated(b, lines[most - 1] + "…", font, w)]
    if ellipsis:
        lines = [truncated(b, line, font, w, cut) for line in lines[:max(1, int(h / lh))]]
    top = y + max(0.0, (h - lh * len(lines)) / 2) if middle else y
    for i, line in enumerate(lines):
        if not line:
            continue
        dx = 0.0
        if align:
            free = w - b.text_width(line, font)
            dx = free / 2 if align == 1 else free
        p.text(x + dx, top + i * lh, line, font[0], font[1], color)


# ======================================================================= controls

def bezel(rect):
    """Where a push button's face is in its frame: as on macOS some points inside, more so below."""
    x, y, w, h = rect
    if h >= 27 and w >= 24:
        face = max(22.0, h - 10)                          # (never so thin that the words do not fit)
        return x + 5, y + (h - face) * 0.4, w - 10, face
    return x + 1, y + 1, w - 2, h - 2


HELP, DISCLOSURE, ROUNDED_DISCLOSURE = 9, 5, 14            # NSBezelStyle: buttons with a look of their own


def styled_button(b, p, rect, style: int, on: bool, down: bool, enabled=True) -> bool:
    """The buttons whose face says what they do. False: an ordinary one."""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    ink = (0.3, 0.3, 0.3, 1.0) if enabled else DIMMED
    if style == HELP:
        p.oval((cx - 10, cy - 10, 20, 20), (0.85, 0.85, 0.85, 1.0) if down else WHITE, True, 1)
        p.oval((cx - 10, cy - 10, 20, 20), BORDER, False, 1)
        text_in(b, p, (cx - 10, cy - 10, 20, 20), "?", (13.0, False), TEXT if enabled else DIMMED, align=1)
    elif style == DISCLOSURE:
        p.polygon([(cx - 4, cy - 3), (cx + 4, cy - 3), (cx, cy + 4)] if on else
                  [(cx - 3, cy - 4), (cx + 4, cy), (cx - 3, cy + 4)], ink)
    elif style == ROUNDED_DISCLOSURE:
        p.round_rect((x + 2, y + 2, w - 4, h - 4), 5, 5, WHITE, True, 1)
        p.round_rect((x + 2, y + 2, w - 4, h - 4), 5, 5, BORDER, False, 1)
        way = -1 if on else 1
        p.polyline([(cx - 4, cy - 2 * way), (cx, cy + 2 * way), (cx + 4, cy - 2 * way)], ink, 2, False)
    else:
        return False
    return True


def button(b, p, rect, title: str, font: Font, color=TEXT, image=None, enabled=True, state=0,
           bordered=True, position=2, align=1) -> None:
    """A push button. image: (size, draw function taking a rect and a painter); position: NSCellImagePosition."""
    x, y, w, h = rect
    if position == 0:
        image = None
    elif image and position == 1:
        title = ""
    if bordered:
        face = (0.85, 0.85, 0.85, 1.0) if state else WHITE
        x, y, w, h = rect = bezel(rect)
        p.round_rect(rect, 6, 6, face, True, 1)
        p.round_rect(rect, 6, 6, BORDER, False, 1)
    ink = color if enabled else DIMMED
    if image:
        (iw, ih), draw = image
        iw, ih = min(iw or 16, w - 4, 32), min(ih or 16, h - 4, 32)
        tw, lh = (b.text_width(title, font), line_height(font)) if title else (0.0, 0.0)
        ix, iy = x + (w - iw) / 2, y + (h - ih) / 2
        if title and position in (4, 5):                 # the image below, above the title
            iy = y + (h - ih - lh) / 2 + (lh if position == 4 else 0)
            text_in(b, p, (x, iy - lh if position == 4 else iy + ih, w, lh), title, font, ink, align=1)
        elif title and position != 6:                    # beside it: 3 right, else left
            pad = max(4.0, (w - iw - 4 - tw) / 2) if align == 1 else 4.0
            ix = x + (pad + tw + 4 if position == 3 else pad)
            text_in(b, p, (x + pad if position == 3 else ix + iw + 4, y, tw, h), title, font, ink)
        elif title:
            text_in(b, p, rect, title, font, ink, align=1)
        draw((ix, iy, iw, ih), p)
        return
    text_in(b, p, (x + 4, y, w - 8, h) if align != 1 else rect, title, font, ink, align=align)


def checkbox(b, p, rect, title: str, font: Font, state: int, color=TEXT, enabled=True, radio=False) -> None:
    x, y, w, h = rect
    top = y + max(0.0, (h - 16) / 2)
    x += 1 if font[0] < 12 else 2                         # where its alignment rectangle starts
    box = (x, top + 1, 14, 14)
    face = ACCENT if state and enabled else WHITE
    if radio:
        p.oval(box, face, True, 1)
        p.oval(box, BORDER, False, 1)
        if state:
            p.oval((x + 4, top + 5, 6, 6), WHITE, True, 1)
    else:
        p.round_rect(box, 3, 3, face, True, 1)
        p.round_rect(box, 3, 3, BORDER, False, 1)
        if state == 1:
            p.polyline([(x + 3, top + 8), (x + 6, top + 11), (x + 11, top + 4)], WHITE, 2, False)
        elif state:
            p.polyline([(x + 3, top + 8), (x + 11, top + 8)], WHITE, 2, False)
    if title:
        text_in(b, p, (x + 18, y, w - 20, h), title, font, color if enabled else DIMMED, middle="\n" not in title)


def in_table(R, v) -> bool:
    from ..appkit import view

    while v.superview:
        v = view(R, v.superview)
        if v.kind == "table":
            return True
    return False


def field(b, p, rect, text: str, placeholder: str, font: Font, color=TEXT, align=0, background=WHITE,
          bezeled=True, selection=None, ellipsis=False, lead=0.0) -> None:
    """selection: (start, end) of a field being edited, or None; lead: room at its beginning, for a magnifying glass."""
    x, y, w, h = rect
    if background:
        p.fill_rect(rect, background)
    if bezeled:
        p.stroke_rect(rect, BORDER, 1)
    if lead:
        cx, cy = x + 11, y + h / 2 - 1
        p.oval((cx - 4, cy - 4, 8, 8), DIMMED, False, 1.4)
        p.polyline([(cx + 3, cy + 3), (cx + 6.5, cy + 6.5)], DIMMED, 1.6, False)
        x, w = x + lead, max(0.0, w - lead)
    inner = (x + 4, y, max(0.0, w - 8), h)
    if selection:
        a, z = (b.text_width(text[:i], font) for i in selection)
        lh = line_height(font)
        inner = (x + 4 - max(0.0, z - (w - 9)), y, max(0.0, w - 8), h)      # the end being edited stays in view
        p.fill_rect((inner[0] + a, y if h > 2.2 * lh else y + (h - lh) / 2, max(1.0, z - a), lh), SELECTION if z > a else TEXT)
    if text or placeholder:
        many = h > 2.2 * line_height(font)
        text_in(b, p, inner, text or placeholder, font, color if text else DIMMED, align, wraps=many, middle=not many,
                ellipsis=ellipsis and not many)


def popup(b, p, rect, title: str, font: Font, enabled=True, color=TEXT) -> None:
    x, y, w, h = rect
    if h >= 24:
        x, y, w, h = x + 2, y + 1, w - 5, h - 4
    p.round_rect((x, y, w, h), 5, 5, WHITE, True, 1)
    p.round_rect((x, y, w, h), 5, 5, BORDER, False, 1)
    text_in(b, p, (x + 8, y, max(0.0, w - 26), h), title, font, color if enabled else DIMMED, ellipsis=True)
    p.polygon([(x + w - 16, y + h / 2 - 2), (x + w - 8, y + h / 2 - 2), (x + w - 12, y + h / 2 + 3)],
              (0.35, 0.35, 0.35, 1))


def segments(b, p, rect, segs, font: Font, color=TEXT, equal=False) -> None:
    """segs: [(label, image or None, width or 0, selected)], image as in button()."""
    from ..appkit_controls import segment_widths

    x, y, w, h = rect
    if not segs:
        return
    p.round_rect((x, y + 1, w, h - 2), 5, 5, WHITE, True, 1)
    p.round_rect((x, y + 1, w, h - 2), 5, 5, BORDER, False, 1)
    sx = x
    for i, ((label, image, _width, selected), sw) in enumerate(zip(segs, segment_widths(b, segs, font, w, equal))):
        if selected:
            p.fill_rect((sx + 1, y + 2, sw - 2, h - 4), (0.88, 0.88, 0.88, 1))
        if i:
            p.polyline([(sx, y + 4), (sx, y + h - 5)], (0.78, 0.78, 0.78, 1), 1, False)
        if image:
            (iw, ih), draw = image
            iw, ih = min(iw or 14, sw - 4, 18), min(ih or 14, h - 6, 18)
            lw = b.text_width(label, font) + 4 if label else 0.0
            ix = sx + (sw - iw - lw) / 2
            draw((ix, y + (h - ih) / 2, iw, ih), p)
            if label:
                text_in(b, p, (ix + iw + 4, y, lw, h), label, font, color)
        elif label:
            text_in(b, p, (sx, y, sw, h), label, font, color, align=1)
        sx += sw


def slider(b, p, rect, value: float, lo: float, hi: float, vertical=False) -> None:
    x, y, w, h = rect
    t = max(0.0, min(1.0, (value - lo) / (hi - lo))) if hi > lo else 0.0
    if vertical:
        p.fill_rect((x + w / 2 - 2, y, 4, h), (0.67, 0.67, 0.67, 1))
        knob = (x + w / 2 - 8, y + (1 - t) * (h - 16), 16, 16)
    else:
        p.fill_rect((x, y + h / 2 - 2, w, 4), (0.67, 0.67, 0.67, 1))
        knob = (x + t * (w - 16), y + h / 2 - 8, 16, 16)
    p.oval(knob, WHITE, True, 1)
    p.oval(knob, (0.6, 0.6, 0.6, 1), False, 1)


def progress(b, p, rect, value: float, lo: float, hi: float, indeterminate=False, spinning=False) -> None:
    x, y, w, h = rect
    if spinning:
        import math

        r = min(w, h) / 2
        cx, cy = x + w / 2, y + h / 2
        for i in range(8):
            a = math.pi * i / 4
            p.polyline([(cx + r * .45 * math.cos(a), cy + r * .45 * math.sin(a)),
                        (cx + r * .9 * math.cos(a), cy + r * .9 * math.sin(a))],
                       (0.45, 0.45, 0.45, 0.25 + 0.09 * i), max(1.0, r / 6), False)
        return
    bar = min(6.0, h)
    top = y + (h - bar) / 2
    p.round_rect((x, top, w, bar), 3, 3, (0.83, 0.83, 0.83, 1), True, 1)
    t = 0.3 if indeterminate else max(0.0, min(1.0, (value - lo) / (hi - lo))) if hi > lo else 0.0
    if t > 0:
        p.round_rect((x, top, max(bar, w * t), bar), 3, 3, ACCENT, True, 1)


def scroller(b, p, rect, start: float, length: float) -> None:
    """A scroll bar; the knob covers [start, start + length] of the track (fractions)."""
    x, y, w, h = rect
    p.fill_rect(rect, (0.965, 0.965, 0.965, 1))
    if length >= 1.0:
        return
    if h >= w:
        size = max(18.0, h * length)
        knob = (x + w / 2 - 4, y + 2 + (h - 4 - size) * (start / (1 - length) if length < 1 else 0), 8, size)
    else:
        size = max(18.0, w * length)
        knob = (x + 2 + (w - 4 - size) * (start / (1 - length) if length < 1 else 0), y + h / 2 - 4, size, 8)
    p.round_rect(knob, 4, 4, (0.72, 0.72, 0.72, 1), True, 1)


def stepper(b, p, rect) -> None:
    x, y, w, h = rect
    p.round_rect((x + 2, y + 1, max(8.0, w - 4), h - 2), 4, 4, WHITE, True, 1)
    p.round_rect((x + 2, y + 1, max(8.0, w - 4), h - 2), 4, 4, BORDER, False, 1)
    cx, q = x + w / 2, h / 4
    dark = (0.35, 0.35, 0.35, 1)
    p.polygon([(cx - 3, y + q + 2), (cx + 3, y + q + 2), (cx, y + q - 2)], dark)
    p.polygon([(cx - 3, y + 3 * q - 2), (cx + 3, y + 3 * q - 2), (cx, y + 3 * q + 2)], dark)


# ======================================================================= views

def _image(R, image: int):
    if not image:
        return None
    from .. import appkit_extras

    return appkit_extras._img(R, image).size, lambda r, p: appkit_extras.draw_image(R, image, r, p)


def draw_view(b, R, v, p) -> None:
    """Draw one view (not its subviews) with the painter's origin at the view's top left corner."""
    from .. import appkit

    if v.custom_draw or v.kind in appkit.HOST_DRAW:
        appkit.paint_view(R, v, p)
        return
    from ..appkit_cells import paint_custom_cell

    if not paint_custom_cell(R, v, p):
        draw_control(b, R, v, p)


def draw_control(b, R, v, p) -> None:
    """A control as its state says, whatever its cell class."""
    from .. import appkit_extras

    w, h = v.frame[2], v.frame[3]
    rect = (0.0, 0.0, w, h)
    color = WHITE if v.on_dark and v.kind in ("label", "checkbox", "radio") else v.text_color or TEXT
    if v.kind == "button":
        def bag(key, default):
            return appkit_extras.bag_value(R, v.obj, key, default)
        if bag("transparent", 0) & 0xFF:
            return
        down = v.state if v.pressed is None else 1
        if styled_button(b, p, rect, bag("bezelStyle", 1), bool(v.state), bool(v.pressed), v.enabled):
            return
        image = down and R.state.get(("alternate-image", v.obj)) or R.state.get(("image", v.obj), 0)
        button(b, p, rect, v.text, v.font, color, _image(R, image), v.enabled, down, bag("bordered", 1) & 0xFF,
               bag("imagePosition", 2), v.alignment if v.alignment in (1, 2) else 1)
    elif v.kind in ("checkbox", "radio"):
        checkbox(b, p, rect, v.text, v.font, v.state, color, v.enabled, v.kind == "radio")
    elif v.kind == "field":
        text = "•" * len(v.text) if R.is_kind(v.obj, "NSSecureTextField") else v.text
        from ..appkit_fields import field_session, lead, placeholder
        from ..appkit_labels import frame_style

        s, hint = field_session(R, v.obj), placeholder(R, v)
        if v.native is not None:                          # (Windows' own field lies in the frame, and shows the words)
            s, text, hint = None, "", ""
        bezel, back = frame_style(R, v)
        if s is not None and (v.on_dark or in_table(R, v)):    # what is edited in a list is on its own white
            back = bezel = True
        elif v.on_dark and not back:
            color = WHITE
        p.push(0.0, 0.0, rect)                            # (nothing of it shows beside it)
        try:
            field(b, p, rect, text, hint, v.font, color, v.alignment & 3 if v.alignment < 3 else 0,
                  (v.background or WHITE) if back else None, bezeled=bezel,
                  selection=(s.start, s.end) if s else None, ellipsis=s is None, lead=lead(R, v))
        finally:
            p.pop()
        if v.trailing:                                    # a combo box's arrow
            x = w - v.trailing
            p.fill_rect((x, 0.5, v.trailing - 0.5, h - 1), (0.94, 0.94, 0.94, 1.0))
            p.stroke_rect((x, 0.0, v.trailing, h), BORDER, 1)
            p.polygon([(x + 6, h / 2 - 2), (w - 6, h / 2 - 2), (w - v.trailing / 2, h / 2 + 3)], (0.35, 0.35, 0.35, 1))
    elif v.kind == "collection":
        if v.background:
            p.fill_rect(rect, v.background)
        from ..appkit_collection_drag import draw_drop

        draw_drop(R, v.obj, p)
    elif v.kind == "label":
        if v.background:
            p.fill_rect(rect, v.background)
        from ..appkit_labels import text_mode

        wraps, mode, most = text_mode(R, v)
        many = "\n" in v.text or wraps and h > 1.8 * line_height(v.font)
        text_in(b, p, (2.0, 0.0, max(0.0, w - 4), h), v.text, v.font, color, v.alignment if v.alignment in (1, 2) else 0,
                middle=not many, wraps=many and wraps, ellipsis=not many, cut=mode, most=most)
    elif v.kind == "popup":
        popup(b, p, rect, v.text, v.font, v.enabled, color)
    elif v.kind == "segmented":
        from .. import appkit_controls

        segments(b, p, rect, appkit_controls.segment_titles(R, v.obj), v.font, color,
                 appkit_extras.bag_value(R, v.obj, "segmentDistribution") == 2)
    elif v.kind == "image":
        appkit_extras.draw_image_view(R, v, p)
    elif v.kind == "slider":
        slider(b, p, rect, v.value, *v.range, vertical=h > w * 1.5)

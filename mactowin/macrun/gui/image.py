"""An offscreen backend: windows are rendered to images (Pillow). Used for tests and headless runs.

Time is virtual: timers fire in order without waiting, so runs are fast and deterministic.
"""

from __future__ import annotations

import heapq
import itertools
import os
import sys
import time
from typing import Callable, Optional

from . import Backend

TITLE_BAR = 28
BG = (236, 236, 236, 255)


def _rgba(c) -> tuple:
    r, g, b, a = (list(c) + [1.0] * 4)[:4]
    return (int(r * 255 + .5), int(g * 255 + .5), int(b * 255 + .5), int(a * 255 + .5))


def _font(size: float, bold: bool = False):
    from PIL import ImageFont

    for name in (("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), ("arialbd.ttf" if bold else "arial.ttf")):
        try:
            return ImageFont.truetype(name, int(size))
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=int(size))
    except TypeError:
        return ImageFont.load_default()


class PilPainter:
    """The painter -drawRect: draws with: device coordinates within the view (top-left origin)."""

    def __init__(self, draw, ox: float, oy: float):
        self.d, self.ox, self.oy = draw, ox, oy

    def _r(self, r):
        x, y, w, h = r
        return [self.ox + x, self.oy + y, self.ox + x + max(w, 0) - 1, self.oy + y + max(h, 0) - 1]

    def fill_rect(self, r, color):
        if r[2] > 0 and r[3] > 0:
            self.d.rectangle(self._r(r), fill=_rgba(color))

    def stroke_rect(self, r, color, width):
        self.d.rectangle(self._r(r), outline=_rgba(color), width=max(1, int(width)))

    def oval(self, r, color, fill, width):
        if fill:
            self.d.ellipse(self._r(r), fill=_rgba(color))
        else:
            self.d.ellipse(self._r(r), outline=_rgba(color), width=max(1, int(width)))

    def round_rect(self, r, rx, ry, color, fill, width):
        if fill:
            self.d.rounded_rectangle(self._r(r), radius=int(max(rx, ry)), fill=_rgba(color))
        else:
            self.d.rounded_rectangle(self._r(r), radius=int(max(rx, ry)), outline=_rgba(color),
                                     width=max(1, int(width)))

    def polygon(self, pts, color):
        if len(pts) > 2:
            self.d.polygon([(self.ox + x, self.oy + y) for x, y in pts], fill=_rgba(color))

    def polyline(self, pts, color, width, closed):
        pts = [(self.ox + x, self.oy + y) for x, y in pts]
        if closed and pts:
            pts.append(pts[0])
        if len(pts) > 1:
            self.d.line(pts, fill=_rgba(color), width=max(1, int(width)))

    def text(self, x, y, s, size, bold, color):
        self.d.text((self.ox + x, self.oy + y), s, fill=_rgba(color), font=_font(size * 1.1, bold))

    def image(self, r, width, height, rgba, alpha=1.0):
        """Draw RGBA pixels (straight alpha, top row first) scaled into rect r."""
        from PIL import Image

        x, y, w, h = r
        if w < 1 or h < 1 or not width or not height:
            return
        src = Image.frombytes("RGBA", (width, height), bytes(rgba))
        src = src.resize((max(1, int(round(w))), max(1, int(round(h)))), Image.LANCZOS)
        if alpha < 1.0:
            src.putalpha(src.getchannel("A").point(lambda a: int(a * alpha)))
        target = getattr(self.d, "_image", None)
        if target is not None:
            src = src.convert("RGBA")
            target.paste(src, (int(round(self.ox + x)), int(round(self.oy + y))), src)


class ImageBackend(Backend):
    def __init__(self, R):
        super().__init__(R)
        self.now = 0.0
        self.queue = []
        self.counter = itertools.count()
        self.running = False
        self.stop = False
        self.limit = float(os.environ.get("MACTOWIN_GUI_TIMEOUT", "30"))
        self.snapshot = os.environ.get("MACTOWIN_GUI_SNAPSHOT", "")

    def measure_text(self, text, font):
        from PIL import Image, ImageDraw

        d = ImageDraw.Draw(Image.new("RGB", (1, 1)))
        l, t, r, b = d.multiline_textbbox((0, 0), text or " ", font=_font(font[0] * 1.1, font[1]))
        lines = (text or " ").count("\n") + 1
        return float(r), max(float(b), lines * font[0] * 1.25)

    # ---------------------------------------------------------------- loop (virtual time)
    def after(self, seconds: float, fn: Callable[[], None]):
        entry = [self.now + max(seconds, 0.0), next(self.counter), fn, True]
        heapq.heappush(self.queue, entry)
        return entry

    def cancel(self, handle) -> None:
        handle[3] = False

    def run(self, until: Optional[float] = None) -> None:
        if until is not None:
            # a nested run (runUntilDate:, runMode:beforeDate:): what falls due by then, in virtual time
            deadline = self.now + max(0.0, min(until - time.time(), self.limit))
            was_running, self.stop = self.running, False
            self.running = True
            while self.queue and not self.stop and self.queue[0][0] <= deadline:
                when, _n, fn, live = heapq.heappop(self.queue)
                self.now = max(self.now, when)
                if live:
                    fn()
            self.now = max(self.now, deadline)
            self.running = was_running
            return
        if not self.script and not self.script_started:
            # nothing will ever click: render what the program shows, then end the session
            self.script = ([f"shot:{self.snapshot}"] if self.snapshot else []) + ["quit"]
            if not self.snapshot:
                sys.stderr.write("[gui] no display: the app ran headless (set MACTOWIN_GUI_SNAPSHOT=file.png "
                                 "to see its window)\n")
        self.start_script()
        self.running, self.stop = True, False
        while self.queue and not self.stop and self.now <= self.limit:
            when, _n, fn, live = heapq.heappop(self.queue)
            self.now = max(self.now, when)
            if live:
                fn()
        self.running = False

    def quit(self) -> None:
        self.stop = True

    def type_text(self, v, text: str) -> None:
        v.text = text

    # ---------------------------------------------------------------- rendering
    def render(self, w):
        from PIL import Image, ImageDraw

        from .. import appkit

        from ..autolayout import layout_window

        R = self.R
        layout_window(R, w)
        width, height = int(w.frame[2]), int(w.frame[3])
        # an RGB canvas: Pillow blends translucent shapes only into RGB images (on RGBA it overwrites)
        img = Image.new("RGB", (width, height + TITLE_BAR), BG[:3])
        d = ImageDraw.Draw(img, "RGBA")
        d.rectangle([0, 0, width, TITLE_BAR - 1], fill=(225, 225, 225, 255))
        for i, col in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
            d.ellipse([10 + 20 * i, 8, 22 + 20 * i, 20], fill=col + (255,))
        title_font = _font(13, True)
        tw = d.textlength(w.title, font=title_font)
        d.text(((width - tw) / 2, 7), w.title, fill=(60, 60, 60, 255), font=title_font)
        if w.background:
            d.rectangle([0, TITLE_BAR, width, height + TITLE_BAR], fill=_rgba(w.background))
        if w.content:
            for v in self.walk(w.content):
                if v.hidden:
                    continue
                x, y, vw, vh = appkit.window_rect(R, v)
                y += TITLE_BAR
                self._draw_view(d, R, v, x, y, vw, vh)
        return img

    def _draw_view(self, d, R, v, x, y, w, h) -> None:
        from .. import appkit

        size, bold = v.font
        font = _font(size * 1.1, bold)
        color = _rgba(v.text_color) if v.text_color else (30, 30, 30, 255)
        if v.custom_draw:
            appkit.paint_view(R, v, PilPainter(d, x, y))
        elif v.kind == "button":
            image = R.state.get(("image", v.obj), 0)
            if not (image and not v.text):           # an image-only button is usually borderless
                d.rounded_rectangle([x + 1, y + 3, x + w - 2, y + h - 4], radius=6, fill=(255, 255, 255, 255),
                                    outline=(190, 190, 190, 255))
            if image:
                from .. import appkit_extras

                iw, ih = appkit_extras._img(R, image).size
                iw, ih = min(iw or 16, w - 4, 32), min(ih or 16, h - 4, 32)
                ix = x + 4 if v.text else x + (w - iw) / 2
                appkit_extras.draw_image(R, image, (ix - x, (h - ih) / 2, iw, ih), PilPainter(d, x, y))
                if v.text:
                    d.text((ix + iw + 4, y + (h - size * 1.3) / 2), v.text, fill=color, font=font)
                return
            l, t, r, b = d.multiline_textbbox((0, 0), v.text, font=font)
            d.multiline_text((x + (w - (r - l)) / 2, y + (h - (b - t)) / 2 - t), v.text, fill=color, font=font,
                             align="center")
        elif v.kind == "checkbox":
            d.rounded_rectangle([x, y + 2, x + 14, y + 16], radius=3, fill=(255, 255, 255, 255),
                                outline=(150, 150, 150, 255))
            if v.state:
                d.line([(x + 3, y + 9), (x + 6, y + 13), (x + 12, y + 4)], fill=(0, 122, 255, 255), width=2)
            d.multiline_text((x + 20, y + 1), v.text, fill=color, font=font)
        elif v.kind == "field":
            d.rectangle([x, y, x + w - 1, y + h - 1], fill=(255, 255, 255, 255), outline=(180, 180, 180, 255))
            shown = v.text or v.placeholder
            d.text((x + 4, y + (h - size * 1.3) / 2), shown, fill=color if v.text else (160, 160, 160, 255),
                   font=font)
        elif v.kind == "label":
            d.multiline_text((x, y + max(0.0, (h - size * 1.3) / 2) if "\n" not in v.text else y), v.text,
                             fill=color, font=font)
        elif v.kind == "popup":
            d.rounded_rectangle([x, y + 1, x + w - 1, y + h - 2], radius=5, fill=(255, 255, 255, 255),
                                outline=(190, 190, 190, 255))
            d.text((x + 8, y + (h - size * 1.3) / 2), v.text, fill=color, font=font)
            d.polygon([(x + w - 16, y + h / 2 - 2), (x + w - 8, y + h / 2 - 2), (x + w - 12, y + h / 2 + 3)],
                      fill=(90, 90, 90, 255))
        elif v.kind == "segmented":
            from .. import appkit_controls

            segs = appkit_controls.segment_titles(R, v.obj)
            if segs:
                fixed = sum(s[2] for s in segs)
                free = [s for s in segs if not s[2]]
                each = (w - fixed) / len(free) if free else 0
                sx = x
                d.rounded_rectangle([x, y + 1, x + w - 1, y + h - 2], radius=5, fill=(255, 255, 255, 255),
                                    outline=(190, 190, 190, 255))
                for i, (label, has_image, width, selected) in enumerate(segs):
                    sw = width or each
                    if selected:
                        d.rectangle([sx + 1, y + 2, sx + sw - 2, y + h - 3], fill=(225, 225, 225, 255))
                    if i:
                        d.line([(sx, y + 4), (sx, y + h - 5)], fill=(200, 200, 200, 255))
                    text = label or ("□" if has_image else "")
                    if text:
                        l, t, r, b = d.textbbox((0, 0), text, font=font)
                        d.text((sx + (sw - (r - l)) / 2, y + (h - (b - t)) / 2 - t), text, fill=color, font=font)
                    sx += sw
        elif v.kind == "image":
            from .. import appkit_extras

            appkit_extras.draw_image_view(R, v, PilPainter(d, x, y))
        elif v.kind == "slider":
            d.line([(x, y + h / 2), (x + w, y + h / 2)], fill=(170, 170, 170, 255), width=4)
            lo, hi = v.range
            t = (v.value - lo) / (hi - lo) if hi > lo else 0
            d.ellipse([x + t * (w - 16), y + h / 2 - 8, x + t * (w - 16) + 16, y + h / 2 + 8],
                      fill=(255, 255, 255, 255), outline=(150, 150, 150, 255))

    def screenshot(self, w, path: str) -> None:
        img = self.render(w)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        img.convert("RGB").save(path)
        sys.stderr.write(f"[gui] saved {path}\n")

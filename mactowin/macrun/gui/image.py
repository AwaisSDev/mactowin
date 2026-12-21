"""An offscreen backend: windows are rendered to images (Pillow). Used for tests and headless runs.

Time is virtual: timers fire in order without waiting, so runs are fast and deterministic.
"""

from __future__ import annotations

import functools
import heapq
import itertools
import os
import sys
import time
from typing import Callable, Optional

from ..exceptions import guarded
from . import Backend

TITLE_BAR = 28
BG = (236, 236, 236, 255)


def _rgba(c) -> tuple:
    r, g, b, a = (list(c) + [1.0] * 4)[:4]
    return (int(r * 255 + .5), int(g * 255 + .5), int(b * 255 + .5), int(a * 255 + .5))


@functools.lru_cache(maxsize=256)
def _font(size: float, bold=False):
    """The font for a size and a face (see fonts.py)."""
    from PIL import ImageFont

    italic = getattr(bold, "italic", False)
    if getattr(bold, "mono", False):                 # as wide as Menlo: 0.602 of the size
        names = ["DejaVuSansMono" + {(0, 0): "", (1, 0): "-Bold", (0, 1): "-Oblique", (1, 1): "-BoldOblique"}[
            int(bool(bold)), int(italic)] + ".ttf", "DejaVuSansMono.ttf", "cour.ttf"]
    elif getattr(bold, "serif", False):
        size *= 1.1
        names = ["DejaVuSerif-Bold.ttf" if bold else "DejaVuSerif.ttf", "timesbd.ttf" if bold else "times.ttf"]
    else:
        size *= 1.1
        names = ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", "arialbd.ttf" if bold else "arial.ttf"]
        if italic:
            names = ["DejaVuSans-BoldOblique.ttf" if bold else "DejaVuSans-Oblique.ttf",
                     "FreeSansBoldOblique.ttf" if bold else "FreeSansOblique.ttf"] + names
    for name in names:
        try:
            return ImageFont.truetype(name, max(1, int(size)))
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
        self.saved = []

    def push(self, x, y, clip=None):
        """Move the origin to (x, y); draw only inside clip until pop()."""
        before = box = None
        img = getattr(self.d, "_image", None)
        if clip is not None and img is not None:
            cx, cy, cw, ch = clip
            box = (max(0, int(round(self.ox + cx))), max(0, int(round(self.oy + cy))),
                   min(img.width, int(round(self.ox + cx + cw))), min(img.height, int(round(self.oy + cy + ch))))
            before = img.copy()          # what falls outside is put back by pop()
        self.saved.append((self.ox, self.oy, before, box))
        self.ox, self.oy = self.ox + x, self.oy + y

    def pop(self):
        self.ox, self.oy, before, box = self.saved.pop()
        if before is None:
            return
        img = self.d._image
        inside = img.crop(box) if box[2] > box[0] and box[3] > box[1] else None
        img.paste(before, (0, 0))
        if inside is not None:
            img.paste(inside, box[:2])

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
        self.d.text((self.ox + x, self.oy + y), s, fill=_rgba(color), font=_font(size, bold))

    def text_on(self, x, baseline, s, size, bold, color):
        """Text standing on a baseline, whatever the font's ascent."""
        self.d.text((self.ox + x, self.oy + baseline), s, fill=_rgba(color), font=_font(size, bold), anchor="ls")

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
        f, lines = _font(font[0], font[1]), (text or " ").split("\n")
        return max(float(f.getlength(line)) for line in lines), len(lines) * font[0] * 1.25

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
                    guarded(self.R, fn)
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
                guarded(self.R, fn)
        self.running = False

    def run_until(self, ready, until: Optional[float]) -> None:
        """Run (in virtual time) until ready() or a point in time; None: as long as anything can happen."""
        deadline = None if until is None else self.now + max(0.0, min(until - time.time(), self.limit))
        was_running, self.running = self.running, True
        self.start_script()
        while self.queue and not self.stop and not ready():
            when = self.queue[0][0]
            if when > (self.limit if deadline is None else deadline):
                break
            _w, _n, fn, live = heapq.heappop(self.queue)
            self.now = max(self.now, when)
            if live:
                guarded(self.R, fn)
        if deadline is not None and not ready():
            self.now = max(self.now, deadline)
        self.running = was_running

    def quit(self) -> None:
        self.stop = True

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
        title_font = _font(12, True)
        tw = d.textlength(w.title, font=title_font)
        d.text(((width - tw) / 2, 7), w.title, fill=(60, 60, 60, 255), font=title_font)
        if w.background:
            d.rectangle([0, TITLE_BAR, width, height + TITLE_BAR], fill=_rgba(w.background))
        self.compose(w, PilPainter(d, 0, TITLE_BAR))
        return img

    def screenshot(self, w, path: str) -> None:
        img = self.render(w)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        img.convert("RGB").save(path)
        sys.stderr.write(f"[gui] saved {path}\n")

"""An offscreen backend: windows are rendered to images (Pillow). Used for tests and headless runs.

Time is virtual: timers fire in order without waiting, so runs are fast and deterministic.
"""

from __future__ import annotations

import functools
import heapq
import itertools
import math
import os
import sys
import time
from typing import Callable, Optional

from ..exceptions import guarded
from ..graphics import outline
from . import Backend, fontchoice
from .draw import Shapes

TITLE_BAR = 28
BG = (236, 236, 236, 255)


def _rgba(c) -> tuple:
    r, g, b, a = (list(c) + [1.0] * 4)[:4]
    return (int(r * 255 + .5), int(g * 255 + .5), int(b * 255 + .5), int(a * 255 + .5))


@functools.lru_cache(maxsize=256)
def _font(size: float, bold=False):
    """The font for a size and a face (see fonts.py)."""
    from PIL import ImageFont

    italic, own = getattr(bold, "italic", False), getattr(bold, "own", None)
    if own is not None:
        import io

        f = ImageFont.truetype(io.BytesIO(own.data), max(1.0, size), own.index)
        weight = [i for i, a in enumerate(own.axes) if a[0] == b"wght"]
        if weight and bold and not own.bold:                   # one file for all weights
            f.set_variation_by_axes([min(700.0, a[3]) if i in weight else a[2] for i, a in enumerate(own.axes)])
        return f
    if os.name == "nt":                              # the same ones as in a window, where it is measured
        name, scale = fontchoice.file_on_windows(bold)
        for file in (name, "arialbd.ttf" if bold else "arial.ttf"):
            try:
                return ImageFont.truetype(file, max(1, int(round(size * scale))))
            except OSError:
                continue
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


def _parts(s: str, font):
    """(part of a text, its font): another one for what the font has not."""
    if fontchoice.plain(s):
        return [(s, font)]
    return [(part, font if which < 0 else _other(which, font.size)) for part, which in fontchoice.pieces(s, _path(font))]


def _path(font) -> Optional[str]:
    return font.path if isinstance(getattr(font, "path", None), str) else None


@functools.lru_cache(maxsize=64)
def _other(which: int, size: float):
    from PIL import ImageFont

    return ImageFont.truetype(fontchoice.OTHERS[which][1], size)


SMOOTH = 4                          # samples per pixel, each way, for the edges of paths


class PilPainter(Shapes):
    """The painter -drawRect: draws with: device coordinates within the view (top-left origin)."""

    def __init__(self, draw, ox: float, oy: float):
        self.d, self.ox, self.oy = draw, ox, oy
        self.saved = []
        self.levels = []                # what save() and clips keep: [(image before, box or mask)]

    @property
    def img(self):
        return self.d._image

    @property
    def can_mix(self) -> bool:
        """Whether its pixels know how much of them is there (a window's do not: they show what lies behind a view, too)."""
        return self.img.mode == "RGBA"

    def mix(self, source, cover, at, mode: int) -> None:
        """A picture onto the pixels at a place, with a blend mode. cover: how much of each pixel it touches (None: all)."""
        from .mixing import mixed

        img, (x, y) = self.img, at
        box = (max(0, x), max(0, y), min(img.width, x + source.width), min(img.height, y + source.height))
        if box[2] <= box[0] or box[3] <= box[1]:
            return
        part = (box[0] - x, box[1] - y, box[2] - x, box[3] - y)
        img.paste(mixed(img.crop(box), source.crop(part), mode, cover.crop(part) if cover is not None else None), box[:2])

    # ---------------------------------------------------------------- clipping: draw everywhere, then put back
    def push(self, x, y, clip=None):
        """Move the origin to (x, y); draw only inside clip until pop()."""
        self.save()
        if clip is not None:
            self.clip_rect(clip)
        self.saved.append((self.ox, self.oy))
        self.ox, self.oy = self.ox + x, self.oy + y

    def pop(self):
        self.ox, self.oy = self.saved.pop()
        self.restore()

    def save(self):
        self.levels.append([])

    def clip_rect(self, r):
        img = self.img
        x, y, w, h = r
        box = (max(0, int(round(self.ox + x))), max(0, int(round(self.oy + y))),
               min(img.width, int(round(self.ox + x + w))), min(img.height, int(round(self.oy + y + h))))
        self.levels[-1].append((img.copy(), box))

    def clip_path(self, contours, even_odd=False):
        from PIL import Image

        img = self.img
        mask = Image.new("L", img.size, 0)
        got = self._cover(contours, even_odd)
        if got is not None:
            mask.paste(got[0], got[1][:2])
        self.levels[-1].append((img.copy(), mask))

    def settled(self):
        """The picture as it is now, with the clips that still hold applied."""
        img = self.img
        clips = [c for level in self.levels for c in level]
        if clips:
            img = img.copy()
            self._put_back(img, clips)
        return img

    def restore(self):
        self._put_back(self.img, self.levels.pop())

    @staticmethod
    def _put_back(img, clips):
        from PIL import Image

        for before, where in reversed(clips):
            if isinstance(where, tuple):
                inside = img.crop(where) if where[2] > where[0] and where[3] > where[1] else None
                img.paste(before, (0, 0))
                if inside is not None:
                    img.paste(inside, where[:2])
            else:
                img.paste(Image.composite(img, before, where), (0, 0))

    # ---------------------------------------------------------------- shapes
    def fill_rect(self, r, color):
        x, y, w, h = r
        if w <= 0 or h <= 0:
            return
        x0, y0 = math.floor(self.ox + x + 0.5), math.floor(self.oy + y + 0.5)
        x1, y1 = max(x0 + 1, math.floor(self.ox + x + w + 0.5)), max(y0 + 1, math.floor(self.oy + y + h + 0.5))
        self._paint(None, (x0, y0, x1, y1), color)

    def clear_rect(self, r):
        """Pixels as if never drawn on."""
        x, y, w, h = r
        box = tuple(int(math.floor(v + 0.5)) for v in (self.ox + x, self.oy + y, self.ox + x + w, self.oy + y + h))
        if box[2] > box[0] and box[3] > box[1]:
            self.img.paste((0, 0, 0, 0) if self.img.mode == "RGBA" else (255, 255, 255), box)

    def _paint(self, mask, box, color):
        """Colour through a mask of the box's size (None: all of it)."""
        from PIL import Image

        img = self.img
        x0, y0, x1, y1 = box
        cut = (max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1))
        if cut[2] <= cut[0] or cut[3] <= cut[1]:
            return
        if mask is not None and cut != tuple(box):
            mask = mask.crop((cut[0] - x0, cut[1] - y0, cut[2] - x0, cut[3] - y0))
        r, g, b, a = _rgba(color)
        if mask is None:
            if a == 255:
                return img.paste((r, g, b, 255) if img.mode == "RGBA" else (r, g, b), cut)
            mask = Image.new("L", (cut[2] - cut[0], cut[3] - cut[1]), a)
        elif a < 255:
            mask = mask.point(lambda v: v * a // 255)
        if img.mode == "RGBA":
            layer = Image.new("RGBA", mask.size, (r, g, b, 0))
            layer.putalpha(mask)
            img.alpha_composite(layer, cut[:2])
        else:
            img.paste((r, g, b), cut, mask)

    def _box(self, pts):
        """The pixels these points can touch, or None when they are off the image."""
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        x0, y0 = max(0, math.floor(self.ox + min(xs))), max(0, math.floor(self.oy + min(ys)))
        x1 = min(self.img.width, math.ceil(self.ox + max(xs)))
        y1 = min(self.img.height, math.ceil(self.oy + max(ys)))
        return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None

    def _samples(self, pts, box):
        s, dx, dy = SMOOTH, self.ox - box[0], self.oy - box[1]
        return [((x + dx) * s - 0.5, (y + dy) * s - 0.5) for x, y in pts]

    def _cover(self, contours, even_odd=False):
        """How much of each pixel the contours cover: (mask, box)."""
        from PIL import Image, ImageChops, ImageDraw

        pts = [p for c in contours for p in c]
        box = self._box(pts) if pts else None
        if box is None:
            return None
        size = ((box[2] - box[0]) * SMOOTH, (box[3] - box[1]) * SMOOTH)
        if len(contours) == 1:
            total = Image.new("L", size, 0)
            ImageDraw.Draw(total).polygon(self._samples(contours[0], box), fill=255)
        elif even_odd:
            total = Image.new("1", size, 0)
            for c in contours:
                one = Image.new("1", size, 0)
                ImageDraw.Draw(one).polygon(self._samples(c, box), fill=1)
                total = ImageChops.logical_xor(total, one)
            total = total.convert("L")
        else:                                   # nonzero winding: count turns around each sample from 128
            total = Image.new("L", size, 128)
            for c in contours:
                one = Image.new("L", size, 0)
                ImageDraw.Draw(one).polygon(self._samples(c, box), fill=1)
                area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(c, c[1:] + c[:1]))
                total = ImageChops.add(total, one) if area > 0 else ImageChops.subtract(total, one)
            total = total.point(lambda v: 0 if v == 128 else 255)
        return total.reduce(SMOOTH), box

    def fill_path(self, contours, color, even_odd=False):
        got = self._cover([c for c in contours if len(c) > 2], even_odd)
        if got is not None:
            self._paint(*got, color)

    def stroke_path(self, contours, color, width, cap=0, join=0, miter=10.0):
        from PIL import Image, ImageDraw

        parts = outline(contours, width, cap, join, miter)
        box = self._box([p for part in parts for p in part]) if parts else None
        if box is None:
            return
        mask = Image.new("L", ((box[2] - box[0]) * SMOOTH, (box[3] - box[1]) * SMOOTH), 0)
        d = ImageDraw.Draw(mask)
        for part in parts:                      # (their union, without counting turns)
            d.polygon(self._samples(part, box), fill=255)
        self._paint(mask.reduce(SMOOTH), box, color)

    def text(self, x, y, s, size, bold, color):
        font = _font(size, bold)
        if fontchoice.plain(s):
            return self.d.text((self.ox + x, self.oy + y), s, fill=_rgba(color), font=font)
        self.text_on(x, y + font.getmetrics()[0], s, size, bold, color)

    def text_on(self, x, baseline, s, size, bold, color):
        """Text standing on a baseline, whatever the font's ascent."""
        for part, font in _parts(s, _font(size, bold)):
            self.d.text((self.ox + x, self.oy + baseline), part, fill=_rgba(color), font=font, anchor="ls")
            x += font.getlength(part)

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
            at = int(round(self.ox + x)), int(round(self.oy + y))
            if target.mode != "RGBA":
                return target.paste(src, at, src)
            cut = max(0, -at[0]), max(0, -at[1])           # (Pillow wants a place inside)
            if cut[0] < src.width and cut[1] < src.height and at[0] < target.width and at[1] < target.height:
                target.alpha_composite(src, (at[0] + cut[0], at[1] + cut[1]), cut)



class Reader(PilPainter):
    """Takes down what is written where, for scripts: [text, x, y, width, height], from the picture's top left corner."""

    def __init__(self, draw, measure):
        super().__init__(draw, 0, 0)
        self.measure, self.found = measure, []

    def text_on(self, x, baseline, s, size, face, color):
        super().text_on(x, baseline, s, size, face, color)
        w = self.measure(s, (size, face))
        x, y, h = self.ox + x, self.oy + baseline - size * 0.93, size * 1.2
        last = self.found[-1] if self.found else None
        if last is not None and abs(last[2] + last[4] * 0.775 - (y + h * 0.775)) < 1 and -1 < x - last[1] - last[3] < size * 0.4:
            gap = " " if x - last[1] - last[3] > size * 0.15 and not last[0].endswith(" ") and not s.startswith(" ") else ""
            last[0], last[3] = last[0] + gap + s, x + w - last[1]          # (one line, written word by word)
        else:
            self.found.append([s, x, y, w, h])

    def text(self, x, y, s, size, face, color):
        self.text_on(x, y + size * 0.93, s, size, face, color)

class ImageBackend(Backend):
    def __init__(self, R):
        super().__init__(R)
        self.now = 0.0
        self.queue = []
        self.counter = itertools.count()
        self.running = False
        self.stop = False
        self.limit = float(os.environ.get("MACLAYER_GUI_TIMEOUT", "30"))
        self.snapshot = os.environ.get("MACLAYER_GUI_SNAPSHOT", "")
        # time normally jumps to the next thing that is due; programs that talk to others need it to pass
        windows = any("/AppKit.framework/" in d or "/SwiftUI.framework/" in d for i in R.m.images for d in i.dylibs)
        self.real_time = bool(os.environ.get("MACLAYER_GUI_REALTIME")) or not windows and not self.script
        self.started = time.monotonic()

    def fonts_came(self, data, fonts):
        _font.cache_clear()

    def font_file(self, size, face):
        own = getattr(face, "own", None)
        if own is not None:
            return own.name, lambda: own.data, float(size), own.ascent / own.units * size
        f = _font(size, face)
        return f.path, lambda: open(f.path, "rb").read(), float(f.size), float(f.getmetrics()[0])

    def measure_text(self, text, font):
        f, lines = _font(font[0], font[1]), (text or " ").split("\n")
        return max(sum(float(of.getlength(part)) for part, of in _parts(line, f)) for line in lines), len(lines) * font[0] * 1.25

    # ---------------------------------------------------------------- loop (virtual time)
    def waits(self) -> bool:
        return self.real_time

    def clock(self) -> float:
        return self.now

    def after(self, seconds: float, fn: Callable[[], None]):
        entry = [self.now + max(seconds, 0.0), next(self.counter), fn, True]
        heapq.heappush(self.queue, entry)
        return entry

    def cancel(self, handle) -> None:
        handle[3] = False

    def arrive(self, when: float) -> None:
        """Go on to a point in time."""
        if self.real_time:
            passed = time.monotonic() - self.started
            if passed < when:
                time.sleep(when - passed)
            when = max(when, passed)
        self.now = max(self.now, when)

    def settled(self) -> bool:
        """Before the loop would wait: its observers are told. (False, for conditions.)"""
        if self.worked and (not self.queue or self.queue[0][0] > self.now):
            from ..runloop_observers import about_to_wait

            self.worked = False
            guarded(self.R, lambda: about_to_wait(self.R))
        return False

    worked = True

    def _do(self, fn) -> None:
        self.worked = self.worked or not getattr(fn, "aside", False)
        guarded(self.R, fn)
        if self.R.garbage.due:
            self.R.garbage.here()

    def run(self, until: Optional[float] = None) -> None:
        if until is not None:
            # a nested run (runUntilDate:, runMode:beforeDate:): what falls due by then, in virtual time
            deadline = self.now + max(0.0, min(until - time.time(), self.limit))
            was_running, self.stop = self.running, False
            self.running = True
            while (self.settled() or self.queue) and not self.stop and self.queue[0][0] <= deadline:
                when, _n, fn, live = heapq.heappop(self.queue)
                self.arrive(when)
                if live:
                    self._do(fn)
            self.arrive(deadline)
            self.running = was_running
            return
        if not self.script and not self.script_started:
            # nothing will ever click: render what the program shows, then end the session
            self.script = ([f"shot:{self.snapshot}"] if self.snapshot else []) + ["quit"]
            if not self.snapshot:
                sys.stderr.write("[gui] no display: the app ran headless (set MACLAYER_GUI_SNAPSHOT=file.png "
                                 "to see its window)\n")
        self.start_script()
        self.running, self.stop = True, False
        while (self.settled() or self.queue) and not self.stop and self.now <= self.limit:
            when, _n, fn, live = heapq.heappop(self.queue)
            self.arrive(when)
            if live:
                self._do(fn)
        self.running = False

    def run_until(self, ready, until: Optional[float]) -> None:
        """Run (in virtual time) until ready() or a point in time; None: as long as anything can happen."""
        deadline = None if until is None else self.now + max(0.0, min(until - time.time(), self.limit))
        was_running, self.running = self.running, True
        self.start_script()
        while (self.settled() or self.queue) and not self.stop and not ready():
            when = self.queue[0][0]
            if when > (self.limit if deadline is None else deadline):
                break
            _w, _n, fn, live = heapq.heappop(self.queue)
            self.arrive(when)
            if live:
                self._do(fn)
        if deadline is not None and not ready():
            self.arrive(deadline)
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
        bar = int(w.bar)
        width, height = int(w.frame[2]), int(w.frame[3]) + bar
        top = TITLE_BAR if w.style & 1 else 0             # (a borderless window has none)
        # an RGB canvas: Pillow blends translucent shapes only into RGB images (on RGBA it overwrites)
        img = Image.new("RGB", (width, height + top), BG[:3])
        d = ImageDraw.Draw(img, "RGBA")
        if top:
            d.rectangle([0, 0, width, top - 1], fill=(225, 225, 225, 255))
            for i, col in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
                d.ellipse([10 + 20 * i, 8, 22 + 20 * i, 20], fill=col + (255,))
            title_font = _font(12, True)
            title, most = w.title, width - 80               # (beside the three buttons, cut off where it does not fit)
            while title and d.textlength(title, font=title_font) > most:
                title = title[:-2] + "…" if len(title) > 1 else ""
            tw = d.textlength(title, font=title_font)
            d.text((max((width - tw) / 2, 72), 7), title, fill=(60, 60, 60, 255), font=title_font)
        if w.background:
            d.rectangle([0, top + bar, width, height + top], fill=_rgba(w.background))
        self.compose(w, PilPainter(d, 0, top + bar))
        return img

    def screenshot(self, w, path: str) -> None:
        img = self.render(w)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        img.convert("RGB").save(path)
        sys.stderr.write(f"[gui] saved {path}\n")

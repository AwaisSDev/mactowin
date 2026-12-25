"""Laying out attributed text: paragraphs, lines and where every character stands.

A Layout works on an AttributedText and keeps one laid out Paragraph for each paragraph, so typing lays out only the
paragraph that changed. Positions are character indexes; a glyph is a character. Coordinates start at the top left
of the text container, y grows downwards. It draws through the painter both GUI backends provide.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_right
from typing import Union, Callable, Dict, List, Optional, Tuple

from .attributed import ATTACHMENT, AttributedText, attribute
from .objc import Runtime

ASCENT, DESCENT = 0.95, 0.243                 # of a font's size
SEPARATOR = re.compile("\r\n|[\n\r\u2029]")
_NEWLINES = "\n\r\u2029\u2028\x0b\x0c"
_INVISIBLE = frozenset("\u200b\u200c\u200d\u2060\ufeff\ufe0e\ufe0f\u00ad" + _NEWLINES)
WORD, CHAR, CLIP, HEAD, TAIL, MIDDLE = range(6)            # NSLineBreakMode
LEFT, CENTER, RIGHT, JUSTIFIED, NATURAL = range(5)         # NSTextAlignment
FAR = 1e7


def default_line_height(size: float) -> float:
    return float(math.ceil(size * (ASCENT + DESCENT)))


# ======================================================================= attributes, read once for each dictionary

class ParagraphStyle:
    __slots__ = ("alignment", "spacing", "after", "before", "head", "first", "tail", "least", "most", "multiple",
                 "tabs", "interval", "mode")

    def __init__(self):
        self.alignment, self.mode = LEFT, WORD
        self.spacing = self.after = self.before = self.head = self.first = self.tail = 0.0
        self.least = self.most = self.multiple = 0.0
        self.tabs: Optional[List[Tuple[float, int]]] = None       # (location, alignment); None: the default stops
        self.interval = 0.0


class Style:
    """What the attributes of a run mean for layout and drawing."""
    __slots__ = ("font", "color", "background", "underline", "strike", "underline_color", "strike_color", "link",
                 "shift", "kern", "attachment", "paragraph", "advances")


def _number(R: Runtime, obj: int, default: float = 0.0) -> float:
    if not obj:
        return default
    st = R.state.get(obj)
    return float(st[0]) if isinstance(st, tuple) and st and isinstance(st[0], (int, float)) else \
        R.send(obj, "doubleValue", float_result=True) if R.responds(obj, "doubleValue") else default


def paragraph_style(R: Runtime, obj: int) -> ParagraphStyle:
    p = ParagraphStyle()
    if not obj:
        return p
    bag = R.state.get(("props", obj), {})

    def number(key):
        return bag.get(key, (0, 0.0))[1]
    align = bag.get("alignment", (NATURAL, 0.0))[0]
    p.alignment = align if align in (LEFT, CENTER, RIGHT, JUSTIFIED) else LEFT
    p.mode = bag.get("lineBreakMode", (WORD, 0.0))[0]
    p.spacing, p.after, p.before = number("lineSpacing"), number("paragraphSpacing"), number("paragraphSpacingBefore")
    p.head, p.first, p.tail = number("headIndent"), number("firstLineHeadIndent"), number("tailIndent")
    p.least, p.most = number("minimumLineHeight"), number("maximumLineHeight")
    p.multiple, p.interval = number("lineHeightMultiple"), number("defaultTabInterval")
    if "tabStops" in bag:
        from .foundation_collections import _items

        p.tabs = sorted(R.state.get(("tab", t), (0.0, LEFT))[:2] for t in _items(R, bag["tabStops"][0]))
    return p


class _Advances(dict):
    """Character widths of a font, measured when first needed."""

    def __init__(self, measure: Callable[[str], float]):
        super().__init__({c: 0.0 for c in _INVISIBLE})
        self.measure = measure

    def __missing__(self, c: str) -> float:
        import unicodedata

        w = self[c] = 0.0 if unicodedata.combining(c) or c < " " and c != "\t" else self.measure(c)
        return w


class Styles:
    """Styles of attribute dictionaries. default: the font for text without one."""

    def __init__(self, R: Runtime):
        self.R = R
        self.known: Dict[tuple, Style] = {}
        self.fonts: Dict[tuple, _Advances] = {}

    def advances(self, font) -> _Advances:
        got = self.fonts.get(font)
        if got is None:
            from .appkit import gui

            b = gui(self.R)                      # (made here if need be: widths are kept)
            got = self.fonts[font] = _Advances(lambda c: b.text_width(c, font))
        return got

    def get(self, attrs: int, default=(12.0, False)) -> Style:
        s = self.known.get((attrs, default))
        if s is None:
            s = self._read(attrs, default)
            style = attribute(self.R, attrs, "NSParagraphStyle")
            if not (style and self.R.is_kind(style, "NSMutableParagraphStyle")) and not s.attachment:
                self.known[(attrs, default)] = s
        return s

    def _read(self, attrs: int, default) -> Style:
        from .appkit_extras import _color_rgba

        R, s = self.R, Style()

        def get(name):
            return attribute(R, attrs, name)

        def color(name):
            c = get(name)
            if not c:
                return None
            st = R.state.get(c)
            return _color_rgba(R, c) if R.is_kind(c, "NSColor") else st if isinstance(st, tuple) else None
        font = R.state.get(get("NSFont")) if get("NSFont") else None
        s.font = font if isinstance(font, tuple) and len(font) == 2 else default
        s.color = color("NSColor") or color("CTForegroundColor")
        s.background = color("NSBackgroundColor")
        s.underline, s.strike = int(_number(R, get("NSUnderline"))), int(_number(R, get("NSStrikethrough")))
        s.underline_color, s.strike_color = color("NSUnderlineColor"), color("NSStrikethroughColor")
        s.link = get("NSLink")
        s.kern = _number(R, get("NSKern"))
        s.shift = _number(R, get("NSBaselineOffset"))
        level = int(_number(R, get("NSSuperScript")))
        if level:
            s.shift += level * s.font[0] * 0.4
            s.font = (s.font[0] * 0.75, s.font[1])
        s.attachment = 0
        a = get("NSAttachment")
        if a:
            from .appkit_textkit import attachment_size

            s.attachment = (a,) + attachment_size(R, a)
        s.paragraph = paragraph_style(R, get("NSParagraphStyle"))
        s.advances = self.advances(s.font)
        return s


class ScaledStyles:
    """The same looks with everything smaller, for text that is made to fit."""

    def __init__(self, whole: Styles, scale: float):
        self.whole, self.scale, self.known = whole, scale, {}                    # type: ignore[var-annotated]

    def advances(self, font) -> _Advances:
        return self.whole.advances(font)

    def get(self, attrs: int, default=(12.0, False)) -> Style:
        s = self.known.get(attrs)
        if s is None:
            old, k = self.whole.get(attrs, default), self.scale
            s = self.known[attrs] = Style()
            for name in Style.__slots__:
                setattr(s, name, getattr(old, name))
            s.font = (old.font[0] * k, old.font[1])
            s.shift, s.kern, s.advances = old.shift * k, old.kern * k, self.advances(s.font)
            if old.attachment:
                s.attachment = (old.attachment[0],) + tuple(v * k for v in old.attachment[1:])
        return s


def styles(R: Runtime) -> Styles:
    s = R.state.get("text-styles")
    if s is None:
        s = R.state["text-styles"] = Styles(R)
    return s


# ======================================================================= lines

class Line:
    """Characters [start, end) of a paragraph. y is from the top of the paragraph."""
    __slots__ = ("start", "end", "x", "y", "height", "baseline", "width", "xs", "cut", "avail", "gap")

    def __init__(self, start: int, end: int):
        self.start, self.end = start, end
        self.x = self.y = self.width = self.height = self.baseline = self.avail = 0.0
        self.gap = 0.0                       # space below the line, part of height
        self.xs: List[float] = []            # where each character starts, and the last one ends
        self.cut: Optional[Tuple[int, int, float]] = None     # characters shown as an ellipsis, and its x


class Paragraph:
    __slots__ = ("length", "lines", "height", "width", "start", "y", "extra")

    def __init__(self, length: int, lines: List[Line], height: float, extra: bool = False):
        self.length, self.lines, self.height, self.extra = length, lines, height, extra
        self.width = max((ln.x + ln.width for ln in lines), default=0.0)
        self.start, self.y = 0, 0.0


def _breaks_after(c: str) -> bool:
    return c in " \t-\u2010\u2013\u2014\u200b\ufffc?/" or "\u2e80" <= c <= "\ud7ff" or "\uff00" <= c <= "\uffef"


def _tab_stop(p: ParagraphStyle, x: float, trailing: Callable[[int], float]) -> float:
    """Where the text after a tab at x starts. trailing(alignment): how much of it goes left of the stop."""
    for loc, align in p.tabs or ():
        if loc > x + 0.01:
            return max(x, loc - trailing(align))
    step = p.interval or 28.0
    if p.tabs is not None and p.tabs and not p.interval:
        return x + step / 7                                    # past the last stop
    return (math.floor((x + 0.01) / step) + 1) * step


class Layout:
    def __init__(self, R: Runtime, text: AttributedText, width: float = FAR, font=(12.0, False), padding: float = 0.0):
        self.R, self.text, self.width, self.font, self.padding = R, text, width, font, padding
        self.styles: Union[Styles, ScaledStyles] = styles(R)
        self.typing = 0                      # attributes of an empty last line
        self.max_lines = 0
        self.max_height = 0.0
        self.mode: Optional[int] = None      # the container's line break mode, for its last line
        self.wraps = False                   # lines that would be cut off are wrapped (limit() cuts the last one)
        self.paragraphs: List[Paragraph] = []
        self._starts: List[int] = []
        self._tops: List[float] = []
        self._measured = False
        self._valid = False

    # ---------------------------------------------------------------- keeping up with the text
    def invalidate(self) -> None:
        self._valid = False

    def set_width(self, width: float) -> None:
        if width != self.width:
            old, self.width = self.width, width
            inner = width - 2 * self.padding
            if self._valid and self.paragraphs and min(width, old) > 0:
                # lines that neither wrapped nor depend on the width keep their places
                pos = 0
                for i, p in enumerate(self.paragraphs):
                    ln = p.lines[0]
                    if len(p.lines) > 1 or ln.x + ln.width > inner or ln.cut or ln.avail < 0:
                        self.paragraphs[i] = self._paragraph(pos, pos + p.length, p.extra)
                    pos += p.length
                self._measured = False
            else:
                self._valid = False

    def changed(self, start: int, old: int, new: int) -> None:
        """Characters [start, start + old) became new characters (already in the text)."""
        if not self._valid:
            return
        self._measure()
        first = max(0, bisect_right(self._starts, start) - 1)
        while first > 0 and self._starts[first] == start and self.paragraphs[first].length == 0:
            first -= 1
        if first > 0 and self._starts[first] == start:
            first -= 1                       # a "\r" before may join a "\n"
        last = max(first, bisect_right(self._starts, start + old) - 1)
        a = self._starts[first]
        tail = self.paragraphs[last + 1:]
        b = self._starts[last] + self.paragraphs[last].length + new - old
        # the last paragraph has to end at a separator (or at the end of the text)
        text = self.text.text
        if tail and not (b > a and SEPARATOR.match(text, b - 1)):
            m = SEPARATOR.search(text, b)
            b = m.end() if m else len(text)
            pos = self._starts[last] + self.paragraphs[last].length + new - old
            while tail and pos < b:
                pos += tail.pop(0).length
        made = self._make(a, b)
        if tail and made and made[-1].extra:
            made.pop()
        self.paragraphs[first:] = made + tail
        if not tail and not (self.paragraphs and self.paragraphs[-1].extra) and self._ends_open():
            self.paragraphs.append(self._paragraph(len(text), len(text), True))
        self._measured = False

    def _ends_open(self) -> bool:
        t = self.text.text
        return not t or t[-1] in "\n\r\u2029"

    def _make(self, a: int, b: int) -> List[Paragraph]:
        text, out = self.text.text, []
        while a < b:
            m = SEPARATOR.search(text, a, b)
            end = m.end() if m else b
            out.append(self._paragraph(a, end))
            a = end
        if b == len(text) and self._ends_open():
            out.append(self._paragraph(b, b, True))
        return out

    def ensure(self) -> None:
        if not self._valid:
            self.paragraphs = self._make(0, len(self.text.text))
            self._valid, self._measured = True, False
        self._measure()

    def _measure(self) -> None:
        if self._measured:
            return
        pos, y = 0, 0.0
        starts, tops = [], []
        for p in self.paragraphs:
            p.start, p.y = pos, y
            starts.append(pos)
            tops.append(y)
            pos += p.length
            y += p.height
        self._starts, self._tops, self._measured = starts, tops, True

    # ---------------------------------------------------------------- one paragraph
    def _paragraph(self, a: int, b: int, extra: bool = False) -> Paragraph:
        get, font = self.styles.get, self.font
        runs = self.text.runs_in(a, b) if b > a else [(a, a, self.typing)]
        pieces = [(s - a, e - a, get(k, font)) for s, e, k in runs]
        style = pieces[0][2].paragraph
        text = self.text.text[a:b]
        adv: List[float] = []
        for s, e, st in pieces:
            if st.attachment:
                adv += [st.attachment[1] if c == ATTACHMENT else st.advances[c] for c in text[s:e]]
            elif st.kern:
                adv += [w + st.kern if w else w for w in map(st.advances.__getitem__, text[s:e])]
            else:
                adv += map(st.advances.__getitem__, text[s:e])
        inner = self.width - 2 * self.padding
        if style.tail > 0:
            inner = min(inner, style.tail)
        elif style.tail < 0:
            inner += style.tail
        lines = self._break(text, adv, style, max(1.0, inner))
        y = style.before if a else 0.0
        for i, ln in enumerate(lines):
            self._place(ln, text, adv, pieces, style, y, max(1.0, inner))
            y += ln.height
        if text and text[-1] in "\n\r\u2029":
            lines[-1].gap += style.after
            lines[-1].height += style.after
            y += style.after
        return Paragraph(b - a, lines, y, extra)

    def _break(self, text: str, adv: List[float], style: ParagraphStyle, width: float) -> List[Line]:
        n = len(text)
        hard = [m.end() for m in re.finditer("[\u2028\x0b\x0c]", text)] if not text.isascii() or "\x0b" in text or \
            "\x0c" in text else []
        room = width - style.first
        if not hard and (style.mode >= CLIP and not self.wraps or "\t" not in text and sum(adv) <= room + 0.01 or n == 0):
            return [Line(0, n)]
        out: List[Line] = []
        start = 0
        x = style.first
        point = -1                             # where the line can be broken
        i = 0
        by_char = style.mode == CHAR
        while i < n:
            c = text[i]
            if c == "\t":
                w = _tab_stop(style, x, lambda align, i=i: self._trailing(text, adv, i + 1, align)) - x
            else:
                w = adv[i]
            if x + w > width + 0.01 and c not in " \t" and i > start and w > 0:
                at = point if point > start and not by_char else i
                out.append(Line(start, at))
                start, x, point, i = at, style.head, -1, at
                continue
            x += w
            i += 1
            if _breaks_after(c):
                point = i
            if c in "\u2028\x0b\x0c":
                out.append(Line(start, i))
                start, x, point = i, style.first, -1
        if start < n or not out or hard and hard[-1] == n:
            out.append(Line(start, n))
        return out

    @staticmethod
    def _trailing(text: str, adv: List[float], i: int, align: int) -> float:
        """How much of the text after a tab goes left of a right, center or decimal stop."""
        if align in (LEFT, NATURAL):
            return 0.0
        end = i
        while end < len(text) and text[end] not in "\t\n\r":
            end += 1
        if align == 3 and "." in text[i:end]:                 # NSDecimalTabStopType, handed over as justified
            end = text.index(".", i)
        w = sum(adv[i:end])
        return w / 2 if align == CENTER else w

    def _place(self, ln: Line, text: str, adv: List[float], pieces, style: ParagraphStyle, y: float,
               width: float, cut: bool = False) -> None:
        up = down = 0.0
        for s, e, st in pieces:
            if e > ln.start and s < ln.end or len(pieces) == 1:
                size = st.font[0]
                hi, lo = size * ASCENT + max(0.0, st.shift), size * DESCENT + max(0.0, -st.shift)
                if st.attachment and ATTACHMENT in text[max(s, ln.start):min(e, ln.end)]:
                    _a, _w, h, drop = st.attachment
                    hi, lo = max(hi, h + drop), max(lo, -drop)
                up, down = max(up, hi), max(down, lo)
        natural = float(math.ceil(up + down - 0.01))
        height = natural * style.multiple if style.multiple > 0 else natural
        height = max(height, style.least)
        if style.most > 0:
            height = min(height, style.most)
        ln.y, ln.height, ln.gap, ln.baseline = y, height + style.spacing, style.spacing, height - (natural - up)
        x = left = style.first if ln.start == 0 or text[ln.start - 1] in "\u2028\x0b\x0c" else style.head
        xs = [x]
        for i in range(ln.start, ln.end):
            if text[i] == "\t":
                x = _tab_stop(style, x, lambda align, i=i: self._trailing(text, adv, i + 1, align))
            else:
                x += adv[i]
            xs.append(x)
        end = ln.end
        while end > ln.start and text[end - 1] in " \t" + _NEWLINES and (ln.end < len(text) or
                                                                        text[end - 1] in _NEWLINES):
            end -= 1
        used = xs[end - ln.start] - left
        ln.cut = None
        if cut or left + used > width + 0.01 and style.mode >= HEAD:
            used = self._truncate(ln, xs, end, left, width, style.mode if style.mode >= HEAD and left + used > width else TAIL, pieces)
        free = width - left - used
        dx = free / 2 if style.alignment == CENTER else free if style.alignment == RIGHT else 0.0
        ln.avail = -1.0 if style.alignment in (CENTER, RIGHT) else width
        if dx and (dx > 0 or style.alignment != LEFT) and width < FAR / 2:
            if dx > 0:
                xs = [v + dx for v in xs]
                left += dx
                if ln.cut:
                    ln.cut = (ln.cut[0], ln.cut[1], ln.cut[2] + dx)
        ln.x, ln.width, ln.xs = left, used, xs

    def limit(self, lines: int, height: float) -> bool:
        """Keeps so many lines, and no more than fit in a height (at least one); the last one ends in an ellipsis when
        something is missing. Whether something is."""
        self.ensure()
        ps = [p for p in self.paragraphs if not p.extra] or self.paragraphs
        every = [(p, i) for p in ps for i in range(len(p.lines))]
        n = min(lines or len(every), len(every))
        while n > 1 and height > 0 and every[n - 1][0].y + every[n - 1][0].lines[every[n - 1][1]].y + \
                every[n - 1][0].lines[every[n - 1][1]].height - every[n - 1][0].lines[every[n - 1][1]].gap > height + 0.5:
            n -= 1
        if n == len(every):
            return any(ln.cut for p in ps for ln in p.lines)
        par, i = every[n - 1]
        self.paragraphs = ps[:ps.index(par) + 1]
        text = self.text.text[par.start:par.start + par.length]
        pieces = [(s - par.start, e - par.start, self.styles.get(k, self.font)) for s, e, k in self.text.runs_in(par.start, par.start + par.length)] \
            or [(0, 0, self.styles.get(self.typing, self.font))]
        adv = [st.attachment[1] if st.attachment and c == ATTACHMENT else st.advances[c] + (st.kern if st.advances[c] else 0.0)
               for s, e, st in pieces for c in text[s:e]]
        style, old = pieces[0][2].paragraph, par.lines[i]
        inner = self.width - 2 * self.padding
        inner = max(1.0, min(inner, style.tail) if style.tail > 0 else inner + style.tail)
        ln = Line(old.start, len(text))
        self._place(ln, text, adv, pieces, style, old.y, inner, True)
        ln.height, ln.gap, ln.baseline = old.height - old.gap, 0.0, old.baseline
        par.lines[i:] = [ln]
        par.width = max(k.x + k.width for k in par.lines)
        par.height = ln.y + ln.height
        return True

    def _truncate(self, ln: Line, xs: List[float], end: int, left: float, width: float, mode: int, pieces) -> float:
        dots = pieces[-1][2].advances["…"]
        room = max(0.0, width - left - dots)
        n = end - ln.start
        if mode == TAIL:
            a = max(0, bisect_right(xs, left + room, 0, n + 1) - 1)
            b = n
        elif mode == HEAD:
            a = 0
            b = min(n, next((i for i in range(n + 1) if xs[n] - xs[i] <= room), n))
        else:
            a = max(0, bisect_right(xs, left + room / 2, 0, n + 1) - 1)
            b = next((i for i in range(a, n + 1) if xs[n] - xs[i] <= room / 2), n)
        at = xs[a]
        shift = at + dots - xs[b]
        for i in range(a + 1, b):
            xs[i] = at
        for i in range(b, len(xs)):
            xs[i] += shift
        ln.cut = (ln.start + a, ln.start + b, at)
        return xs[n] - left

    # ---------------------------------------------------------------- lines of the whole text
    @property
    def height(self) -> float:
        self.ensure()
        last = self.paragraphs[-1]
        return last.y + last.height

    def size(self) -> Tuple[float, float]:
        """What the text takes up, without padding; trailing line spacing does not count."""
        self.ensure()
        ps = [p for p in self.paragraphs if not p.extra] or self.paragraphs
        lines = [(p, ln) for p in ps[:self.max_lines or None] for ln in p.lines][:self.max_lines or None]
        if not lines:
            return 0.0, 0.0
        p, ln = lines[-1]
        w = max(q.width for q in ps) if not self.max_lines else max(k.x + k.width for _q, k in lines)
        return w, p.y + ln.y + ln.height - ln.gap

    def paragraph_at(self, pos: int) -> Paragraph:
        self.ensure()
        return self.paragraphs[max(0, bisect_right(self._starts, pos) - 1)]

    def line_at(self, pos: int) -> Tuple[Paragraph, Line]:
        p = self.paragraph_at(pos)
        at = pos - p.start
        for ln in p.lines:
            if at < ln.end:
                return p, ln
        return p, p.lines[-1]

    def line_near(self, y: float) -> Tuple[Paragraph, Line]:
        self.ensure()
        p = self.paragraphs[max(0, bisect_right(self._tops, y) - 1)]
        for ln in p.lines:
            if y - p.y < ln.y + ln.height:
                return p, ln
        return p, p.lines[-1]

    def lines(self, start: int, end: int):
        """(paragraph, line) of every line touching [start, end)."""
        self.ensure()
        i = max(0, bisect_right(self._starts, start) - 1)
        while i < len(self.paragraphs):
            p = self.paragraphs[i]
            if p.start > end or p.start == end and end > start:
                return
            for ln in p.lines:
                a, b = p.start + ln.start, p.start + ln.end
                if b > start and a < end or a == start == b or a == start == end:
                    yield p, ln
            i += 1

    def lines_between(self, top: float, bottom: float):
        self.ensure()
        for i in range(max(0, bisect_right(self._tops, top) - 1), len(self.paragraphs)):
            p = self.paragraphs[i]
            if p.y >= bottom:
                return
            for ln in p.lines:
                if p.y + ln.y < bottom and p.y + ln.y + ln.height > top:
                    yield p, ln

    # ---------------------------------------------------------------- places
    def line_rect(self, p: Paragraph, ln: Line) -> Tuple[float, float, float, float]:
        w = self.width if self.width < FAR / 2 else ln.x + ln.width + 2 * self.padding
        return 0.0, p.y + ln.y, w, ln.height

    def used_rect(self, p: Paragraph, ln: Line) -> Tuple[float, float, float, float]:
        return ln.x, p.y + ln.y, ln.width + 2 * self.padding, ln.height

    def x_of(self, p: Paragraph, ln: Line, pos: int) -> float:
        i = pos - p.start - ln.start
        return self.padding + ln.xs[max(0, min(i, len(ln.xs) - 1))]

    def caret(self, pos: int) -> Tuple[float, float, float]:
        """(x, top, height) of an insertion point."""
        p, ln = self.line_at(pos)
        return self.x_of(p, ln, pos), p.y + ln.y, ln.height - ln.gap

    def index_at(self, x: float, y: float) -> Tuple[int, float]:
        """The character at a point, and how far across it the point is (0 to 1)."""
        p, ln = self.line_near(y)
        x -= self.padding
        xs, n = ln.xs, ln.end - ln.start
        text = self.text.text
        while n and text[p.start + ln.start + n - 1] in _NEWLINES:
            n -= 1
        if n == 0 or x <= xs[0]:
            return p.start + ln.start, 0.0
        i = bisect_right(xs, x, 0, n + 1) - 1
        if i >= n:
            wrapped = ln.end < p.length and ln.end == ln.start + n
            return (p.start + ln.start + n - 1, 1.0) if wrapped or n else (p.start + ln.start, 0.0)
        w = xs[i + 1] - xs[i]
        return p.start + ln.start + i, (x - xs[i]) / w if w > 0 else 0.0

    def insertion_at(self, x: float, y: float) -> int:
        i, across = self.index_at(x, y)
        if across < 0.5:
            return i
        p, ln = self.line_near(y)
        pos = i + 1
        while pos < p.start + ln.end and ln.xs[pos - p.start - ln.start + 1] == ln.xs[pos - p.start - ln.start] and \
                self.text.text[pos] not in _NEWLINES:
            pos += 1
        if pos == p.start + ln.end and ln is not p.lines[-1] and pos > p.start + ln.start + 1:
            pos -= 1                                          # the end of a wrapped line is the next one's start
        return pos

    def rects(self, start: int, end: int, whole_lines: bool = False) -> List[Tuple[float, float, float, float]]:
        """Rectangles covering [start, end). whole_lines: to the right edge where the selection goes on."""
        out = []
        for p, ln in self.lines(start, end):
            a, b = max(start, p.start + ln.start), min(end, p.start + ln.end)
            x0, x1 = self.x_of(p, ln, a), self.x_of(p, ln, b)
            if whole_lines and end >= p.start + ln.end and (end > p.start + ln.end or ln is not p.lines[-1] or
                                                            self.text.text[end - 1:end] in ("\n", "\r", "\u2029")):
                x1 = max(x1, self.width - self.padding if self.width < FAR / 2 else x1 + 6)
            out.append((x0, p.y + ln.y, max(0.0, x1 - x0), ln.height))
        return out

    # ---------------------------------------------------------------- drawing
    def draw_background(self, p, ox: float, oy: float, start: int, end: int, extra: Callable = None) -> None:
        for par, ln in self.lines(start, end):
            for s, e, attrs in self.text.runs_in(max(start, par.start + ln.start), min(end, par.start + ln.end)):
                color = self.styles.get(attrs, self.font).background
                if color:
                    x0, x1 = self.x_of(par, ln, s), self.x_of(par, ln, e)
                    p.fill_rect((ox + x0, oy + par.y + ln.y, x1 - x0, ln.height - ln.gap), color)

    def draw(self, p, ox: float, oy: float, start: int = 0, end: Optional[int] = None, ink=(0.0, 0.0, 0.0, 1.0),
             temporary: Optional[Callable] = None, scale: float = 1.0) -> None:
        """Draw characters with the container's top left corner at (ox, oy) of the painter.
        temporary(start, end): [(start, end, {attribute: color})] overlays (a layout manager's temporary ones)."""
        end = len(self.text.text) if end is None else end
        shown = 0
        for par, ln in self.lines(start, end):
            shown += 1
            if self.max_lines and shown > self.max_lines:
                break
            if self.max_height and par.y + ln.y + ln.height - ln.gap > self.max_height + 1 and shown > 1:
                break
            a, b = max(start, par.start + ln.start), min(end, par.start + ln.end)
            base = oy + par.y + ln.y + ln.baseline
            for s, e, attrs in self.text.runs_in(a, b):
                st = self.styles.get(attrs, self.font)
                if temporary is None:
                    self._draw_run(p, par, ln, s, e, st, ox, base, ink)
                else:
                    for s2, e2, over in temporary(s, e):
                        self._draw_run(p, par, ln, s2, e2, st, ox, base, ink, over)
            if ln.cut and start <= par.start + ln.cut[0]:
                at = min(par.start + ln.cut[0], max(0, len(self.text.text) - 1))
                st = self.styles.get(self.text.run_at(at)[2], self.font)
                p.text_on(ox + self.padding + ln.cut[2], base, "…", st.font[0], st.font[1], st.color or ink)

    def _draw_run(self, p, par, ln, s: int, e: int, st: Style, ox: float, base: float, ink, over=None) -> None:
        if ln.cut:
            a, b = par.start + ln.cut[0], par.start + ln.cut[1]
            if s < a < e or s < b < e:
                for s2, e2 in ((s, min(e, a)), (max(s, b), e)):
                    if s2 < e2:
                        self._draw_run(p, par, ln, s2, e2, st, ox, base, ink, over)
                return
            if a <= s and e <= b:
                return
        text = self.text.text
        color = st.color or ink
        if st.link:
            color = st.color or (0.0, 0.41, 0.85, 1.0)
        if over:
            color = over.get("NSColor") or color
        size = st.font[0]
        stand = base - st.shift
        x0 = ox + self.x_of(par, ln, s)
        i = s
        while i < e:
            if text[i] == ATTACHMENT and st.attachment:
                from .appkit_textkit import draw_attachment

                obj, w, h, drop = st.attachment
                draw_attachment(self.R, p, obj, (ox + self.x_of(par, ln, i), base - h - drop, w, h), i)
                i += 1
                continue
            if text[i] == "\t" or text[i] in _INVISIBLE and text[i] in _NEWLINES:
                i += 1
                continue
            j = i + 1
            while j < e and text[j] != "\t" and text[j] not in _NEWLINES and not (st.attachment and
                                                                                 text[j] == ATTACHMENT):
                j += 1
            self._draw_text(p, par, ln, i, j, st, ox, stand, color)
            i = j
        x1 = ox + self.x_of(par, ln, e if text[e - 1:e] not in _NEWLINES or e == s else e - 1)
        width = max(1.0, round(size / 14))
        under = (over or {}).get("NSUnderline", st.underline) or (1 if st.link and not st.underline else 0)
        if under and x1 > x0:
            c = (over or {}).get("NSUnderlineColor") or st.underline_color or color
            y = base - st.shift + size * 0.12
            if under & 0x700:                                 # dots or dashes
                x = x0
                while x < x1:
                    p.fill_rect((x, y, min(2.0, x1 - x), width + (under & 2) / 2), c)
                    x += 4.0
            else:
                p.fill_rect((x0, y, x1 - x0, width * (2 if under & 0xF == 2 else 1)), c)
                if under & 0xF == 9:
                    p.fill_rect((x0, y + 2 * width, x1 - x0, width), c)
        if st.strike and x1 > x0:
            p.fill_rect((x0, base - st.shift - size * 0.27, x1 - x0, width), st.strike_color or color)

    def _draw_text(self, p, par, ln, i: int, j: int, st: Style, ox: float, base: float, color) -> None:
        text, x = self.text.text[i:j], self.x_of(par, ln, i)
        size, face = st.font
        if st.kern:
            for k, c in enumerate(text):
                p.text_on(ox + self.x_of(par, ln, i + k), base, c, size, face, color)
            return
        if " " in text and len(text) > 1:
            from .appkit import gui

            if abs(gui(self.R).text_width(text, st.font) - (self.x_of(par, ln, j) - x)) > 0.75:
                k = i
                for word in re.findall(r" *[^ ]+| +", text):   # each word in its own place
                    if word.strip():
                        p.text_on(ox + self.x_of(par, ln, k), base, word, size, face, color)
                    k += len(word)
                return
        if text.strip():
            p.text_on(ox + x, base, text, size, face, color)

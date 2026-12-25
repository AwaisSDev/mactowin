"""NSAttributedString and NSMutableAttributedString.

The text is an ordinary Python string and positions inside are character indexes; the API's UTF-16 indexes are
converted at the edge. Attribute dictionaries are interned: equal attributes are one NSDictionary, so runs can be
compared by pointer. A program's subclass that keeps its own text is used through the primitive methods only
(string, attributesAtIndex:effectiveRange:, replaceCharactersInRange:withString:, setAttributes:range:).
"""

from __future__ import annotations

import re
import struct
from bisect import bisect_right
from typing import Callable, List, Optional, Tuple

from .foundation import classmethod_, method, new_string, py_str, py_value
from .foundation_collections import _equal, _new, _raise, _stop_cell, _stopped
from .libsystem import libc
from .objc import Runtime, call_block, host_class
from .textedit import char_index, u16_index, word_at, word_left, word_right

host_class("NSAttributedString", "NSObject")
host_class("NSMutableAttributedString", "NSAttributedString")
host_class("__NSAttributedMutableString", "NSMutableString")
host_class("NSAttributedStringMarkdownSourcePosition", "NSObject")

ATTACHMENT = "\ufffc"
NOT_FOUND = 0x7FFFFFFFFFFFFFFF
_END = float("inf")
Run = Tuple[int, int, int]


class AttributedText:
    """Text with attribute runs: [(start, end, NSDictionary of attributes or 0)], in character indexes."""
    __slots__ = ("_text", "runs", "_wide", "string", "live")

    def __init__(self, text: str = "", attrs: int = 0):
        self.runs: List[Run] = [(0, len(text), attrs)] if text else []
        self.live = 0                        # -mutableString's object
        self.text = text

    @property
    def text(self) -> str:
        return self._text

    @text.setter
    def text(self, text: str) -> None:
        self._text = text
        self._wide: Optional[bool] = None    # whether some character takes two UTF-16 units
        self.string = 0                      # -string's object, until the text changes

    def copy(self) -> "AttributedText":
        new = AttributedText()
        new.text, new.runs, new._wide = self._text, list(self.runs), self._wide
        return new

    # ---- UTF-16
    @property
    def wide(self) -> bool:
        if self._wide is None:
            self._wide = bool(self._text) and max(self._text) > "\uffff"
        return self._wide

    def units(self, index: int) -> int:
        return u16_index(self._text, index) if self.wide else index

    def index(self, units: int) -> int:
        return char_index(self._text, units) if self.wide else max(0, min(units, len(self._text)))

    @property
    def length(self) -> int:
        return self.units(len(self._text))

    # ---- runs
    def pieces(self):
        for start, end, attrs in self.runs:
            if end > start:
                yield self._text[start:end], attrs

    def run_number(self, index: int) -> int:
        return max(0, bisect_right(self.runs, (index, _END)) - 1)

    def run_at(self, index: int) -> Run:
        return self.runs[self.run_number(index)] if self.runs else (0, 0, 0)

    def slice(self, start: int, end: int) -> "AttributedText":
        new = AttributedText()
        new.text = self._text[start:end]
        new.runs = [(a - start, b - start, k) for a, b, k in self.runs_in(start, end)]
        return new

    def runs_in(self, start: int, end: int) -> List[Run]:
        out = []
        if start < end and self.runs:
            for a, b, attrs in self.runs[self.run_number(start):bisect_right(self.runs, (end - 1, _END))]:
                if b > start:
                    out.append((max(a, start), min(b, end), attrs))
        return out

    def _put(self, start: int, end: int, new: List[Run], shift: int = 0) -> None:
        """Replace the runs of [start, end) by new; what follows moves by shift. Equal neighbours merge."""
        runs = self.runs
        if not runs:
            self.runs = _merged(new)
            return
        first = self.run_number(start)
        last = bisect_right(runs, (end, _END)) if end > start else first + 1
        middle: List[Run] = []
        for a, b, k in runs[first:last]:
            if a < start:
                middle.append((a, min(b, start), k))
        middle += new
        for a, b, k in runs[first:last]:
            if b > end:
                middle.append((max(a, end) + shift, b + shift, k))
        lo, hi = max(0, first - 1), min(len(runs), last + 1)
        after = runs[last:hi]
        middle = runs[lo:first] + middle + ([(a + shift, b + shift, k) for a, b, k in after] if shift else after)
        rest = runs[hi:]
        self.runs[lo:] = _merged(middle) + ([(a + shift, b + shift, k) for a, b, k in rest] if shift else rest)

    def replace(self, start: int, end: int, new: "AttributedText") -> None:
        n = len(new._text)
        runs = [(a + start, b + start, k) for a, b, k in new.runs]
        self._put(start, end, runs, n - (end - start))
        self.text = self._text[:start] + new._text + self._text[end:]
        if not self._text:
            self.runs = []

    def inherited(self, start: int, end: int) -> int:
        """The attributes plain text gets when it replaces [start, end)."""
        if not self.runs:
            return 0
        return self.run_at(start if end > start else max(0, start - 1))[2]

    def change_attributes(self, start: int, end: int, change: Callable[[int], int]) -> None:
        if start < end:
            self._put(start, end, [(a, b, change(k)) for a, b, k in self.runs_in(start, end)])


def _merged(runs: List[Run]) -> List[Run]:
    out: List[Run] = []
    for a, b, k in runs:
        if a >= b:
            continue
        if out and out[-1][2] == k and out[-1][1] == a:
            out[-1] = (out[-1][0], b, k)
        else:
            out.append((a, b, k))
    return out


# ======================================================================= attribute dictionaries

def entries(R: Runtime, d: int) -> dict:
    """{Python key: (key object, value)} of a dictionary, whoever implements it."""
    if not d:
        return {}
    st = R.state.get(d)
    if isinstance(st, dict):
        return st
    if not R.responds(d, "allKeys"):
        return {}
    from .foundation_collections import _items

    out = {}
    for k in _items(R, R.send(d, "allKeys")):
        out[py_value(R, k)] = (k, R.send(d, "objectForKey:", k))
    return out


_BY_VALUE = ("NSFont", "NSColor", "NSURL")


def _value(R: Runtime, obj: int):
    if not R.class_of(obj).guest:
        st = R.state.get(obj)
        for name in _BY_VALUE:
            if R.is_kind(obj, name) and isinstance(st, (tuple, str)):
                try:
                    hash(st)
                except TypeError:
                    break
                return name, st
        if R.is_kind(obj, "NSParagraphStyle") and not R.is_kind(obj, "NSMutableParagraphStyle"):
            return "style", frozenset((k, v) for k, v in R.state.get(("props", obj), {}).items())
    return py_value(R, obj)


def intern(R: Runtime, pairs: dict) -> int:
    """The one dictionary with these entries ({Python key: (key, value)}); 0 when there are none."""
    if not pairs:
        return 0
    known = R.state.setdefault("attribute-dictionaries", {})
    key = frozenset((k, _value(R, v[1])) for k, v in pairs.items())
    d = known.get(key)
    if d is None:
        d = known[key] = R.alloc(R.host("NSDictionary"))
        R.state[d] = {k: (new_string(R, k[1]) if k[0] == "s" else v[0], v[1]) for k, v in pairs.items()}
    return d


def attributes(R: Runtime, d: int) -> int:
    """A program's attribute dictionary as an interned one."""
    if not d:
        return 0
    made = R.state.setdefault("interned-attributes", set())
    if d in made:
        return d
    got = intern(R, entries(R, d))
    made.add(got)
    return got


def merge(R: Runtime, old: int, new: dict) -> int:
    if not old:
        return intern(R, new)
    pairs = dict(R.state.get(old) or {})
    pairs.update(new)
    return intern(R, pairs)


def without(R: Runtime, old: int, key) -> int:
    pairs = R.state.get(old) if old else None
    if not pairs or key not in pairs:
        return old
    return intern(R, {k: v for k, v in pairs.items() if k != key})


def attribute(R: Runtime, attrs: int, name: str) -> int:
    """The object an attribute dictionary has for a name, or 0."""
    hit = (R.state.get(attrs) or {}).get(("s", name)) if attrs else None
    return hit[1] if hit else 0


def _or_empty(R: Runtime, attrs: int) -> int:
    if attrs:
        return attrs
    d = R.data_cells.get("no-attributes")
    if d is None:
        d = R.data_cells["no-attributes"] = R.alloc(R.host("NSDictionary"))
        R.state[d] = {}
    return d


# ======================================================================= what a string object holds

def _own(R: Runtime, obj: int, sel: str) -> bool:
    found = R.lookup(R.class_of(obj), sel)
    return bool(found and found[0] == "guest")


def _atext(R: Runtime, obj: int) -> AttributedText:
    """The text of an attributed string. For a program's own class, a copy made with its primitives."""
    if not obj:
        return AttributedText()
    if _own(R, obj, "string"):
        return _snapshot(R, obj)
    a = R.state.get(obj)
    if not isinstance(a, AttributedText):
        a = R.state[obj] = AttributedText()
    return a


text_of = _atext


def _snapshot(R: Runtime, obj: int) -> AttributedText:
    a = AttributedText()
    a.text = py_str(R, R.send(obj, "string"))
    n, at, runs = a.length, 0, []
    cell = R.m.alloc_data(16)
    while at < n:
        R.m.write(cell, struct.pack("<QQ", at, n - at))
        attrs = R.send(obj, "attributesAtIndex:effectiveRange:", at, cell)
        loc, length = struct.unpack("<QQ", R.m.read(cell, 16))
        end = max(at + 1, min(n, loc + length))
        runs.append((a.index(at), a.index(end), attributes(R, attrs)))
        at = end
    a.runs = _merged(runs)
    return a


def new_attributed(R: Runtime, text, attrs: int = 0, mutable: bool = False) -> int:
    """A new attributed string from a str, or from an AttributedText (which it then owns)."""
    obj = R.alloc(R.host("NSMutableAttributedString" if mutable else "NSAttributedString"))
    R.state[obj] = text if isinstance(text, AttributedText) else AttributedText(text, attributes(R, attrs))
    return obj


def _range(R: Runtime, a: AttributedText, loc: int, n: int, sel: str) -> Optional[Tuple[int, int]]:
    if loc + n > a.length:
        _raise(R, "NSRangeException", f"NSMutableRLEArray {sel}: Out of bounds")
        return None
    return a.index(loc), a.index(loc + n)


def _write_range(R: Runtime, ptr: int, a: AttributedText, start: int, end: int) -> None:
    if ptr:
        loc = a.units(start)
        R.m.write(ptr, struct.pack("<QQ", loc, a.units(end) - loc))


# ======================================================================= NSAttributedString

@method("NSAttributedString", "init")
def _as_init_empty(R, obj, sel):
    if not isinstance(R.state.get(obj), AttributedText):
        R.state[obj] = AttributedText()
    R.ret(obj)


@method("NSAttributedString", "initWithString:", "initWithString:attributes:")
def _as_init(R, obj, sel):
    if not R.x(2):
        return _raise(R, "NSInvalidArgumentException", f"NSConcreteAttributedString {sel}: nil value")
    attrs = attributes(R, R.x(3)) if sel.endswith("attributes:") else 0
    _initial(R, obj, AttributedText(py_str(R, R.x(2)), attrs))


def formatted(R: Runtime, fmt: AttributedText, va: int) -> AttributedText:
    """What the arguments make of an attributed format: they look like the text they are put into, attributed ones like themselves."""
    from .foundation import Plural, ns_format

    if isinstance(fmt.text, Plural):
        return AttributedText(ns_format(R, fmt.text, va), fmt.run_at(0)[2])
    pieces: List[AttributedText] = []

    def show(obj: int) -> str:
        if obj and R.is_kind(obj, "NSAttributedString"):
            pieces.append(_atext(R, obj))
            return chr(0xF0000 + len(pieces) - 1)
        return py_str(R, obj)
    runs = [(a, b, k) for a, b, k in fmt.runs if b > a]
    text = ns_format(R, "\U000EFFFE".join(fmt.text[a:b] for a, b, _k in runs), va, show)
    out = AttributedText()
    for (_a, _b, attrs), part in zip(runs, text.split("\U000EFFFE")):
        for bit in re.split("([\U000F0000-\U000FFFFD])", part) if pieces else [part]:
            made = pieces[ord(bit) - 0xF0000] if pieces and len(bit) == 1 and 0 <= ord(bit) - 0xF0000 < len(pieces) else AttributedText(bit, attrs)
            if made.text:
                out.replace(len(out.text), len(out.text), made)
    return out


@method("NSAttributedString", "initWithFormat:options:locale:", "initWithFormat:options:locale:arguments:", "initWithFormat:options:locale:context:",
        "initWithFormat:options:locale:context:arguments:")
def _as_init_format(R, obj, sel):
    va = R.x(6 if "context:" in sel else 5) if sel.endswith("arguments:") else R.m.sp
    _initial(R, obj, formatted(R, _atext(R, R.x(2)), va))


@classmethod_("NSAttributedString", "localizedAttributedStringWithFormat:", "localizedAttributedStringWithFormat:options:")
def _as_with_format(R, cls, sel):
    R.ret(new_attributed(R, formatted(R, _atext(R, R.x(2)), R.m.sp)))


@method("NSMutableAttributedString", "appendLocalizedFormat:")
def _as_append_format(R, obj, sel):
    n = _atext(R, obj).length
    replace_text(R, obj, n, 0, formatted(R, _atext(R, R.x(2)), R.m.sp))


@method("NSAttributedString", "initWithAttributedString:")
def _as_init_copy(R, obj, sel):
    _initial(R, obj, _atext(R, R.x(2)).copy())


def _initial(R: Runtime, obj: int, a: AttributedText) -> None:
    if _own(R, obj, "string") and _own(R, obj, "replaceCharactersInRange:withString:"):
        R.state.setdefault(obj, AttributedText())     # a subclass with its own storage: through its primitives
        obj = R.send(obj, "init") or obj
        if a.text:
            _replace_through(R, obj, 0, 0, a)
        return R.ret(obj)
    R.state[obj] = a
    R.ret(obj)


@method("NSAttributedString", "string")
def _as_string(R, obj, sel):
    a = R.state.get(obj)
    if not isinstance(a, AttributedText):
        a = R.state[obj] = AttributedText()
    if not a.string:
        a.string = new_string(R, a.text)
    R.ret(a.string)


@method("NSAttributedString", "length")
def _as_length(R, obj, sel):
    if _own(R, obj, "string"):
        return R.ret(R.send(R.send(obj, "string"), "length"))
    R.ret(_atext(R, obj).length)


@method("NSAttributedString", "attributesAtIndex:effectiveRange:")
def _as_attrs_at(R, obj, sel):
    a, at, ptr = _atext(R, obj), R.x(2), R.x(3)
    if at >= a.length:
        if not a.text and at == 0:
            _write_range(R, ptr, a, 0, 0)
            return R.ret(_or_empty(R, 0))
        return _raise(R, "NSRangeException", f"NSMutableRLEArray objectAtIndex:effectiveRange:: Out of bounds ({at})")
    start, end, attrs = a.run_at(a.index(at))
    _write_range(R, ptr, a, start, end)
    R.ret(_or_empty(R, attrs))


def _spread(a: AttributedText, i: int, lo: int, hi: int, same: Callable[[int], bool]) -> Tuple[int, int]:
    """How far around run i the runs are the same, inside [lo, hi)."""
    first = last = i
    while first > 0 and a.runs[first][0] > lo and same(a.runs[first - 1][2]):
        first -= 1
    while last + 1 < len(a.runs) and a.runs[last][1] < hi and same(a.runs[last + 1][2]):
        last += 1
    return max(lo, a.runs[first][0]), min(hi, a.runs[last][1])


@method("NSAttributedString", "attributesAtIndex:longestEffectiveRange:inRange:")
def _as_attrs_longest(R, obj, sel):
    a, at, ptr = _atext(R, obj), R.x(2), R.x(3)
    got = _range(R, a, R.x(4), R.x(5), sel)
    if got is None or not a.runs:
        return R.ret(_or_empty(R, 0))
    start, end, attrs = a.run_at(a.index(at))
    _write_range(R, ptr, a, max(start, got[0]), min(end, got[1]))
    R.ret(_or_empty(R, attrs))


def same_value(R: Runtime, x: int, y: int) -> bool:
    return x == y or bool(x and y and (_value(R, x) == _value(R, y) or _equal(R, x, y)))


@method("NSAttributedString", "attribute:atIndex:effectiveRange:", "attribute:atIndex:longestEffectiveRange:inRange:")
def _as_attr_at(R, obj, sel):
    a, name, at, ptr = _atext(R, obj), py_str(R, R.x(2)), R.x(3), R.x(4)
    lo, hi = 0, len(a.text)
    if "inRange:" in sel:
        got = _range(R, a, R.x(5), R.x(6), sel)
        if got is None:
            return
        lo, hi = got
    if at >= a.length:
        if not a.text:
            _write_range(R, ptr, a, 0, 0)
            return R.ret(0)
        return _raise(R, "NSRangeException", f"NSMutableRLEArray objectAtIndex:effectiveRange:: Out of bounds ({at})")
    i = a.run_number(a.index(at))
    value = attribute(R, a.runs[i][2], name)
    if ptr:
        _write_range(R, ptr, a, *_spread(a, i, lo, hi, lambda k: same_value(R, attribute(R, k, name), value)))
    R.ret(value)


@method("NSAttributedString", "attributedSubstringFromRange:")
def _as_sub(R, obj, sel):
    a = _atext(R, obj)
    got = _range(R, a, R.x(2), R.x(3), sel)
    if got:
        R.ret(new_attributed(R, a.slice(*got)))


@method("NSAttributedString", "copy", "copyWithZone:")
def _as_copy(R, obj, sel):
    if not R.is_kind(obj, "NSMutableAttributedString") and not R.class_of(obj).guest:
        return R.ret(obj)
    R.ret(new_attributed(R, _atext(R, obj).copy()))


@method("NSAttributedString", "mutableCopy", "mutableCopyWithZone:")
def _as_mutable_copy(R, obj, sel):
    R.ret(new_attributed(R, _atext(R, obj).copy(), mutable=True))


def _same_text(R: Runtime, a: AttributedText, b: AttributedText) -> bool:
    if a.text != b.text:
        return False
    if a.runs == b.runs:
        return True
    cuts = sorted({r[0] for r in a.runs} | {r[0] for r in b.runs})
    for at in cuts:
        x, y = (entries(R, k.run_at(at)[2]) for k in (a, b))
        if x.keys() != y.keys() or any(not same_value(R, x[k][1], y[k][1]) for k in x):
            return False
    return True


@method("NSAttributedString", "isEqualToAttributedString:", "isEqual:")
def _as_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other == obj or (other and R.is_kind(other, "NSAttributedString") and
                                _same_text(R, _atext(R, obj), _atext(R, other))) else 0)


@method("NSAttributedString", "hash")
def _as_hash(R, obj, sel):
    R.ret(R.send(new_string(R, _atext(R, obj).text), "hash"))


@method("NSAttributedString", "description", "debugDescription")
def _as_description(R, obj, sel):
    out = []
    for text, attrs in _atext(R, obj).pieces():
        body = "".join(f"\n    {py_str(R, k)} = {_describe(R, v)};" for k, v in
                       sorted(entries(R, attrs).values(), key=lambda kv: py_str(R, kv[0])))
        out.append(f"{text}{{{body}\n}}")
    R.ret(new_string(R, "".join(out)))


def _describe(R: Runtime, obj: int) -> str:
    text = py_str(R, R.send(obj, "description"))
    return text if R.is_kind(obj, "NSNumber") or text.replace("_", "").isalnum() else f'"{text}"'


REVERSE = 2


def _enumerate(R: Runtime, a: AttributedText, pieces: list, options: int, block: int, extra) -> None:
    stop = _stop_cell(R)
    for start, end, value in reversed(pieces) if options & REVERSE else pieces:
        loc = a.units(start)
        call_block(R, block, extra(value), loc, a.units(end) - loc, stop)
        if _stopped(R, stop):
            break


@method("NSAttributedString", "enumerateAttributesInRange:options:usingBlock:")
def _as_enum_all(R, obj, sel):
    a = _atext(R, obj)
    got, options, block = _range(R, a, R.x(2), R.x(3), sel), R.x(4), R.x(5)
    if got:
        snap = a.copy()                      # the block may change the string
        _enumerate(R, snap, snap.runs_in(*got), options, block, lambda k: _or_empty(R, k))


@method("NSAttributedString", "enumerateAttribute:inRange:options:usingBlock:")
def _as_enum_one(R, obj, sel):
    a, name = _atext(R, obj), py_str(R, R.x(2))
    got, options, block = _range(R, a, R.x(3), R.x(4), sel), R.x(5), R.x(6)
    if not got:
        return
    pieces: list = []
    for start, end, attrs in a.runs_in(*got):
        value = attribute(R, attrs, name)
        if pieces and same_value(R, pieces[-1][2], value):
            pieces[-1] = (pieces[-1][0], end, pieces[-1][2])
        else:
            pieces.append((start, end, value))
    _enumerate(R, a.copy(), pieces, options, block, lambda k: k)


# ---- what AppKit adds for reading

_CHARACTER_KEYS = ("NSFont", "NSColor", "NSBackgroundColor", "NSUnderline", "NSUnderlineColor", "NSStrikethrough",
                   "NSStrikethroughColor", "NSKern", "NSLigature", "NSBaselineOffset", "NSSuperScript", "NSShadow",
                   "NSStrokeWidth", "NSStrokeColor", "NSObliqueness", "NSExpansion", "NSLink", "NSToolTip", "NSCursor")


@_new("NSAttributedString", "fontAttributesInRange:", "rulerAttributesInRange:")
def _as_some_attributes(R, obj, sel):
    a = _atext(R, obj)
    got = _range(R, a, R.x(2), R.x(3), sel)
    if got is None:
        return
    keys = _CHARACTER_KEYS if sel.startswith("font") else ("NSParagraphStyle",)
    have = entries(R, a.run_at(got[0])[2]) if a.runs else {}
    R.ret(_or_empty(R, intern(R, {k: v for k, v in have.items() if k[1] in keys})))


@_new("NSAttributedString", "containsAttachments", "containsAttachmentsInRange:")
def _as_contains_attachments(R, obj, sel):
    a = _atext(R, obj)
    lo, hi = (0, len(a.text)) if sel == "containsAttachments" else (a.index(R.x(2)), a.index(R.x(2) + R.x(3)))
    R.ret(1 if ATTACHMENT in a.text[lo:hi] else 0)


@_new("NSAttributedString", "doubleClickAtIndex:")
def _as_double_click(R, obj, sel):
    a = _atext(R, obj)
    lo, hi = word_at(a.text, a.index(R.x(2)))
    R.ret(a.units(lo))
    R.m.set_x(1, a.units(hi) - a.units(lo))


@_new("NSAttributedString", "nextWordFromIndex:forward:")
def _as_next_word(R, obj, sel):
    a = _atext(R, obj)
    at = a.index(R.x(2))
    R.ret(a.units(word_right(a.text, at) if R.x(3) & 0xFF else word_left(a.text, at)))


@_new("NSAttributedString", "lineBreakBeforeIndex:withinRange:", "lineBreakByHyphenatingBeforeIndex:withinRange:")
def _as_line_break(R, obj, sel):
    a = _atext(R, obj)
    at, lo = a.index(R.x(2)), a.index(R.x(3))
    while at > lo and not a.text[at - 1:at].isspace():
        at -= 1
    R.ret(a.units(at) if at > lo and "Hyphen" not in sel else NOT_FOUND)


@_new("NSAttributedString", "URLAtIndex:effectiveRange:")
def _as_url_at(R, obj, sel):
    import re

    a = _atext(R, obj)
    at = a.index(R.x(2))
    for m in re.finditer(r"\b(?:https?|ftp|file|mailto):[^\s<>\"]+[^\s<>\".,;:!?')]", a.text):
        if m.start() <= at < m.end():
            _write_range(R, R.x(3), a, m.start(), m.end())
            return R.ret(R.send(R.host("NSURL").addr, "URLWithString:", new_string(R, m.group())))
    R.ret(0)


@classmethod_("NSAttributedString", "attributedStringWithAttachment:", "attributedStringWithAttachment:attributes:")
def _as_with_attachment(R, cls, sel):
    pairs = dict(entries(R, R.x(3))) if sel.endswith("attributes:") else {}
    pairs[("s", "NSAttachment")] = (0, R.x(2))
    a = AttributedText(ATTACHMENT, intern(R, pairs))
    R.ret(new_attributed(R, a, mutable="Mutable" in R.by_addr[cls].name))


# ======================================================================= NSMutableAttributedString

ATTRIBUTES, CHARACTERS = 1, 2


def _edited(R: Runtime, obj: int, mask: int, loc: int, length: int, delta: int) -> None:
    """Text storages tell their layout managers."""
    if R.lookup(R.class_of(obj), "edited:range:changeInLength:"):
        R.send(obj, "edited:range:changeInLength:", mask, loc, length, delta & 0xFFFFFFFFFFFFFFFF)


def _splice(R: Runtime, obj: int, loc: int, length: int, new: AttributedText) -> None:
    a = _atext(R, obj)
    got = _range(R, a, loc, length, "replaceCharactersInRange:")
    if got:
        styled = any(k for _s, _e, k in new.runs) or a.runs
        a.replace(got[0], got[1], new)
        _edited(R, obj, CHARACTERS | (ATTRIBUTES if styled else 0), loc, length, new.length - length)


def _replace_through(R: Runtime, obj: int, loc: int, length: int, new: AttributedText) -> None:
    """The same with the primitives of a program's subclass."""
    R.send(obj, "beginEditing")
    R.send(obj, "replaceCharactersInRange:withString:", loc, length, new_string(R, new.text))
    for start, end, attrs in new.runs:
        R.send(obj, "setAttributes:range:", _or_empty(R, attrs), loc + new.units(start),
               new.units(end) - new.units(start))
    R.send(obj, "endEditing")


def replace_text(R: Runtime, obj: int, loc: int, length: int, new) -> None:
    """Replace a UTF-16 range of a mutable attributed string by a str or an AttributedText."""
    own = _own(R, obj, "replaceCharactersInRange:withString:")
    if isinstance(new, str):
        if own:
            R.send(obj, "replaceCharactersInRange:withString:", loc, length, new_string(R, new))
            return
        a = _atext(R, obj)
        new = AttributedText(new, a.inherited(a.index(loc), a.index(loc + length)))
    if own:
        _replace_through(R, obj, loc, length, new)
    else:
        _splice(R, obj, loc, length, new)


def change_attributes(R: Runtime, obj: int, loc: int, length: int, change: Callable[[int], int]) -> None:
    """Give every run of a UTF-16 range the attributes change(old) returns."""
    a = _atext(R, obj)
    got = _range(R, a, loc, length, "setAttributes:range:")
    if got is None or got[0] == got[1]:
        return
    if _own(R, obj, "setAttributes:range:"):
        runs = a.runs_in(*got)
        if len(runs) > 1:
            R.send(obj, "beginEditing")
        for start, end, attrs in runs:
            R.send(obj, "setAttributes:range:", _or_empty(R, change(attrs)), a.units(start),
                   a.units(end) - a.units(start))
        if len(runs) > 1:
            R.send(obj, "endEditing")
        return
    a.change_attributes(got[0], got[1], change)
    _edited(R, obj, ATTRIBUTES, loc, length, 0)


@method("NSMutableAttributedString", "replaceCharactersInRange:withString:")
def _mas_replace(R, obj, sel):
    loc, n, text = R.x(2), R.x(3), py_str(R, R.x(4))
    a = _atext(R, obj)
    if _range(R, a, loc, n, sel):
        _splice(R, obj, loc, n, AttributedText(text, a.inherited(a.index(loc), a.index(loc + n))))


@method("NSMutableAttributedString", "setAttributes:range:")
def _mas_set_attrs(R, obj, sel):
    new, loc, n = attributes(R, R.x(2)), R.x(3), R.x(4)
    a = _atext(R, obj)
    got = _range(R, a, loc, n, sel)
    if got and got[0] < got[1]:
        a.change_attributes(got[0], got[1], lambda _old: new)
        _edited(R, obj, ATTRIBUTES, loc, n, 0)


@method("NSMutableAttributedString", "addAttribute:value:range:")
def _mas_add_attr(R, obj, sel):
    name, value = R.x(2), R.x(3)
    if not value:
        return _raise(R, "NSInvalidArgumentException", "NSConcreteMutableAttributedString addAttribute:value:range:: "
                                                       "nil value")
    new, memo = {py_value(R, name): (name, value)}, {}

    def change(old):
        if old not in memo:
            memo[old] = merge(R, old, new)
        return memo[old]
    change_attributes(R, obj, R.x(4), R.x(5), change)


@method("NSMutableAttributedString", "addAttributes:range:")
def _mas_add_attrs(R, obj, sel):
    new = entries(R, R.x(2))
    if new:
        change_attributes(R, obj, R.x(3), R.x(4), lambda old: merge(R, old, new))


@method("NSMutableAttributedString", "removeAttribute:range:")
def _mas_remove_attr(R, obj, sel):
    key = py_value(R, R.x(2))
    change_attributes(R, obj, R.x(3), R.x(4), lambda old: without(R, old, key))


@method("NSMutableAttributedString", "appendAttributedString:")
def _mas_append(R, obj, sel):
    replace_text(R, obj, R.send(obj, "length"), 0, _atext(R, R.x(2)).copy())


@method("NSMutableAttributedString", "insertAttributedString:atIndex:")
def _mas_insert(R, obj, sel):
    replace_text(R, obj, R.x(3), 0, _atext(R, R.x(2)).copy())


@method("NSMutableAttributedString", "replaceCharactersInRange:withAttributedString:")
def _mas_replace_attributed(R, obj, sel):
    replace_text(R, obj, R.x(2), R.x(3), _atext(R, R.x(4)).copy())


@method("NSMutableAttributedString", "deleteCharactersInRange:")
def _mas_delete(R, obj, sel):
    replace_text(R, obj, R.x(2), R.x(3), "")


@method("NSMutableAttributedString", "setAttributedString:")
def _mas_set(R, obj, sel):
    replace_text(R, obj, 0, R.send(obj, "length"), _atext(R, R.x(2)).copy())


@method("NSMutableAttributedString", "beginEditing", "endEditing")
def _mas_editing(R, obj, sel):
    pass


@_new("NSMutableAttributedString", "fixAttributesInRange:", "fixFontAttributeInRange:",
      "fixParagraphStyleAttributeInRange:", "fixAttachmentAttributeInRange:")
def _mas_fix(R, obj, sel):
    pass


# ---- -mutableString: a string that edits the attributed string

@method("NSMutableAttributedString", "mutableString")
def _mas_mutable_string(R, obj, sel):
    a = R.state.get(obj)
    known = a.live if isinstance(a, AttributedText) else R.state.get(("mutable-string", obj), 0)
    if not known:
        known = R.alloc(R.host("__NSAttributedMutableString"))
        R.state[("edits", known)] = obj
        if isinstance(a, AttributedText):
            a.live = known
        else:
            R.state[("mutable-string", obj)] = known
    R.state[known] = _atext(R, obj).text
    R.ret(known)


def _through_mutable_string(R, obj, sel):
    target = R.state[("edits", obj)]
    a = _atext(R, target)
    before = R.state[obj] = a.text
    args = [R.x(i) for i in range(2, 8)]
    if sel == "replaceOccurrencesOfString:withString:options:range:":
        return R.ret(_replace_all(R, target, obj, args))
    got = R.send(obj, sel, *args, cls=R.host("NSMutableString"))
    after = py_str(R, obj)
    if after != before:                              # only what differs changes, so attributes stay
        n = min(len(before), len(after))
        lead = next((i for i in range(n) if before[i] != after[i]), n)
        n -= lead
        tail = next((i for i in range(n) if before[len(before) - 1 - i] != after[len(after) - 1 - i]), n)
        loc = a.units(lead)
        replace_text(R, target, loc, a.units(len(before) - tail) - loc, after[lead:len(after) - tail])
    R.ret(got)


def _replace_all(R: Runtime, target: int, obj: int, args) -> int:
    find, new, options, loc, length = args[:5]
    hits = []
    end = loc + length
    while loc <= end:
        at, n, _d = R.send(obj, "rangeOfString:options:range:", find, options & ~4, loc, end - loc, full=True)
        if at >= NOT_FOUND or not n:
            break
        hits.append((at, n))
        loc = at + n
    if hits:
        text = py_str(R, new)
        R.send(target, "beginEditing")
        for at, n in reversed(hits):
            replace_text(R, target, at, n, text)
        R.send(target, "endEditing")
        R.state[obj] = _atext(R, target).text
    return len(hits)


for _sel in ("appendString:", "setString:", "replaceCharactersInRange:withString:", "deleteCharactersInRange:",
             "insertString:atIndex:", "replaceOccurrencesOfString:withString:options:range:"):
    method("__NSAttributedMutableString", _sel)(_through_mutable_string)


@method("__NSAttributedMutableString", "appendFormat:")
def _live_append_format(R, obj, sel):
    from .foundation import ns_format

    target = R.state[("edits", obj)]
    replace_text(R, target, R.send(target, "length"), 0, ns_format(R, py_str(R, R.x(2)), R.m.sp))
    R.state[obj] = _atext(R, target).text


# ---- fonts, alignment, scripts

@_new("NSMutableAttributedString", "applyFontTraits:range:")
def _mas_font_traits(R, obj, sel):
    from .fonts import Face, font_face, font_size, make_font

    traits = R.x(2)

    def change(old):
        font = attribute(R, old, "NSFont")
        f = font_face(R, font)
        bold = False if traits & 4 else True if traits & 2 else f.bold       # (asked for both, the "un" one wins)
        italic = False if traits & 0x1000000 else True if traits & 1 else f.italic
        new = make_font(R, font_size(R, font), Face(f.family, bold, italic, "" if bold != f.bold else f.weight))
        return merge(R, old, {("s", "NSFont"): (0, new)})
    change_attributes(R, obj, R.x(3), R.x(4), change)


@_new("NSMutableAttributedString", "setAlignment:range:")
def _mas_alignment(R, obj, sel):
    align = R.x(2)
    a = _atext(R, obj)
    from .textedit import paragraph

    lo, hi = paragraph(a.text, a.index(R.x(3)), a.index(R.x(3) + R.x(4)))

    def change(old):
        style = attribute(R, old, "NSParagraphStyle") or R.send(R.host("NSParagraphStyle").addr,
                                                                "defaultParagraphStyle")
        style = R.send(style, "mutableCopy")
        R.send(style, "setAlignment:", align)
        return merge(R, old, {("s", "NSParagraphStyle"): (0, style)})
    change_attributes(R, obj, a.units(lo), a.units(hi) - a.units(lo), change)


@_new("NSMutableAttributedString", "superscriptRange:", "subscriptRange:", "unscriptRange:")
def _mas_script(R, obj, sel):
    from .foundation import new_number

    key, step = ("s", "NSSuperScript"), {"su": 1 if sel[2] == "p" else -1, "un": 0}[sel[:2]]

    def change(old):
        if not step:
            return without(R, old, key)
        now = attribute(R, old, "NSSuperScript")
        level = (R.state[now][0] if now else 0) + step
        return merge(R, old, {key: (0, new_number(R, level, "q"))}) if level else without(R, old, key)
    change_attributes(R, obj, R.x(2), R.x(3), change)


# ======================================================================= CFAttributedString

def _R(L) -> Runtime:
    return L.m.objc


@libc("CFAttributedStringCreate")
def _cf_as_create(L):
    R = _R(L)
    L.ret(new_attributed(R, py_str(R, L.arg(1)), L.arg(2)))


@libc("CFAttributedStringCreateMutable")
def _cf_as_create_mutable(L):
    L.ret(new_attributed(_R(L), "", 0, True))


@libc("CFAttributedStringCreateCopy", "CFAttributedStringCreateMutableCopy")
def _cf_as_copy(L):
    R, mutable = _R(L), "Mutable" in L.stub_kind
    L.ret(new_attributed(R, _atext(R, L.arg(2 if mutable else 1)).copy(), mutable=mutable))


@libc("CFAttributedStringCreateWithSubstring")
def _cf_as_sub(L):
    R = _R(L)
    a = _atext(R, L.arg(1))
    L.ret(new_attributed(R, a.slice(a.index(L.arg(2)), a.index(L.arg(2) + L.arg(3)))))


@libc("CFAttributedStringGetLength")
def _cf_as_length(L):
    L.ret(_R(L).send(L.arg(0), "length"))


@libc("CFAttributedStringGetString", "CFAttributedStringGetMutableString")
def _cf_as_string(L):
    L.ret(_R(L).send(L.arg(0), "mutableString" if "Mutable" in L.stub_kind else "string"))


@libc("CFAttributedStringGetAttributes")
def _cf_as_attributes(L):
    L.ret(_R(L).send(L.arg(0), "attributesAtIndex:effectiveRange:", L.arg(1), L.arg(2)))


@libc("CFAttributedStringGetAttribute")
def _cf_as_attribute(L):
    L.ret(_R(L).send(L.arg(0), "attribute:atIndex:effectiveRange:", L.arg(2), L.arg(1), L.arg(3)))


@libc("CFAttributedStringReplaceString", "CFAttributedStringReplaceAttributedString")
def _cf_as_replace(L):
    attributed = "ReplaceAttributed" in L.stub_kind
    _R(L).send(L.arg(0), "replaceCharactersInRange:withAttributedString:" if attributed else
               "replaceCharactersInRange:withString:", L.arg(1), L.arg(2), L.arg(3))


@libc("CFAttributedStringSetAttribute")
def _cf_as_set_attribute(L):
    _R(L).send(L.arg(0), "addAttribute:value:range:", L.arg(3), L.arg(4), L.arg(1), L.arg(2))


@libc("CFAttributedStringSetAttributes")
def _cf_as_set_attributes(L):
    _R(L).send(L.arg(0), "setAttributes:range:" if L.arg(4) & 0xFF else "addAttributes:range:", L.arg(3), L.arg(1),
               L.arg(2))


@libc("CFAttributedStringRemoveAttribute")
def _cf_as_remove_attribute(L):
    _R(L).send(L.arg(0), "removeAttribute:range:", L.arg(3), L.arg(1), L.arg(2))


@libc("CFAttributedStringBeginEditing", "CFAttributedStringEndEditing")
def _cf_as_editing(L):
    _R(L).send(L.arg(0), "beginEditing" if "Begin" in L.stub_kind else "endEditing")


def looks(R: Runtime, obj: int) -> List[tuple]:
    """[(text, font state or None, colour or None)] of an attributed string's runs, for drawing in one line."""
    held = R.state.get(obj)
    if not isinstance(held, AttributedText):
        held = R.state.get(R.send(obj, "copy"))
    out = []
    for start, end, attrs in held.runs if isinstance(held, AttributedText) else []:
        font = color = None
        d = R.state.get(attrs) if attrs else None
        for (_kind, key), (_k, value) in d.items() if isinstance(d, dict) else []:
            got = R.state.get(value)
            if key == "NSFont" and isinstance(got, tuple) and len(got) == 2:
                font = got
            elif key == "NSColor" and isinstance(got, tuple) and len(got) == 4:
                color = got
        out.append((held.text[start:end], font, color))
    return out


@method("NSAttributedStringMarkdownSourcePosition", "initWithStartLine:startColumn:endLine:endColumn:")
def _source_position(R, obj, sel):
    R.state[obj] = ("source", *(R.x(i) for i in range(2, 6)))
    R.ret(obj)


@method("NSAttributedStringMarkdownSourcePosition", "startLine", "startColumn", "endLine", "endColumn")
def _source_position_part(R, obj, sel):
    R.ret(R.state[obj][1 + ("startLine", "startColumn", "endLine", "endColumn").index(sel)])

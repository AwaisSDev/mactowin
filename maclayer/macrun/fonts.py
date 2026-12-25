"""Fonts: names, families and styles.

A font's state is (size, face). The face is False or True for the system font, plain or bold, and a Face for any
other font; a Face is true when it is bold, so code that only cares about bold keeps working.
"""

from __future__ import annotations

import re
from typing import Tuple

from . import fontfiles

SYSTEM = ".AppleSystemUIFont"

# the families every Mac has, and whether they are monospaced
FAMILIES = {"Andale Mono": True, "Arial": False, "Avenir": False, "Avenir Next": False, "Courier": True,
            "Courier New": True, "Futura": False, "Georgia": False, "Gill Sans": False, "Helvetica": False,
            "Helvetica Neue": False, "Lucida Grande": False, "Menlo": True, "Monaco": True, "Optima": False,
            "Palatino": False, "SF Mono": True, "SF Pro": False, "Times": False, "Times New Roman": False,
            "Trebuchet MS": False, "Verdana": False}
_POSTSCRIPT = {"TimesNewRomanPSMT": "Times New Roman", "TimesNewRomanPS": "Times New Roman", "ArialMT": "Arial",
               "Arial": "Arial", "CourierNewPSMT": "Courier New", "CourierNewPS": "Courier New", "SFMono": "SF Mono",
               "SFProText": "SF Pro", "SFProDisplay": "SF Pro", "SFNSText": SYSTEM, "SFNS": SYSTEM,
               "TrebuchetMS": "Trebuchet MS", ".AppleSystemUIFontMonospaced": "SF Mono", ".SFNSMono": "SF Mono"}
_NAMES = {"Times New Roman": ("TimesNewRomanPSMT", "TimesNewRomanPS-BoldMT", "TimesNewRomanPS-ItalicMT",
                              "TimesNewRomanPS-BoldItalicMT"),
          "Arial": ("ArialMT", "Arial-BoldMT", "Arial-ItalicMT", "Arial-BoldItalicMT"),
          "Courier New": ("CourierNewPSMT", "CourierNewPS-BoldMT", "CourierNewPS-ItalicMT",
                          "CourierNewPS-BoldItalicMT"),
          "Menlo": ("Menlo-Regular", "Menlo-Bold", "Menlo-Italic", "Menlo-BoldItalic"),
          "SF Mono": ("SFMono-Regular", "SFMono-Bold", "SFMono-RegularItalic", "SFMono-BoldItalic"),
          "Times": ("Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic"),
          "Helvetica": ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique"),
          "Courier": ("Courier", "Courier-Bold", "Courier-Oblique", "Courier-BoldOblique"),
          "Andale Mono": ("AndaleMono",) * 4}
_MONO = ("mono", "menlo", "monaco", "courier", "consol", "fixed", "typewriter", "terminal")
_SERIF = ("times", "georgia", "palatino", "serif", "garamond", "baskerville", "new york", "cambria")


def mono_family(family: str) -> bool:
    known = FAMILIES.get(family)
    return known if known is not None else any(h in family.lower() for h in _MONO)


class Face:
    """One style of a font family. family SYSTEM is the system font."""
    __slots__ = ("family", "bold", "italic", "weight")

    def __init__(self, family: str = SYSTEM, bold: bool = False, italic: bool = False, weight: str = ""):
        self.family, self.bold, self.italic, self.weight = family, bold, italic, weight

    def _key(self):
        return self.family, self.bold, self.italic, self.weight

    def __bool__(self):
        return self.bold

    def __eq__(self, other):
        return isinstance(other, Face) and self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    def __repr__(self):
        return f"Face({self.name})"

    @property
    def own(self):
        """The program's own font this is (see fontfiles), or None."""
        return fontfiles.best(self.family, self.bold, self.italic, self.weight) if fontfiles.by_family else None

    @property
    def mono(self) -> bool:
        own = self.own
        return own.fixed if own is not None else mono_family(self.family)

    @property
    def serif(self) -> bool:
        return any(h in self.family.lower() for h in _SERIF)

    @property
    def style(self) -> str:
        own = self.own
        if own is not None:
            return own.style
        if self.weight:
            return self.weight + (" Italic" if self.italic else "")
        slanted = "Oblique" if self.family in ("Helvetica", "Courier", "Avenir") else "Italic"
        return " ".join(w for w, on in (("Bold", self.bold), (slanted, self.italic)) if on) or "Regular"

    @property
    def name(self) -> str:
        """The PostScript name."""
        own = self.own
        if own is not None:
            return own.name
        n = self.bold + 2 * self.italic
        if self.family in _NAMES and not self.weight:
            return _NAMES[self.family][n]
        base = self.family.replace(" ", "")
        style = self.style.replace(" ", "")
        return base if style == "Regular" else base + style if self.family == SYSTEM else f"{base}-{style}"


def face(value) -> Face:
    """A face as a Face, whatever short form it has."""
    return value if isinstance(value, Face) else Face(bold=bool(value))


def compact(f: Face):
    return f.bold if f.family == SYSTEM and not f.italic and not f.weight else f


def own_face(f) -> Face:
    """The face that means this font of the program's."""
    plain = f.style.lower() in ("regular", "bold", "italic", "bold italic", "roman", "book", "normal", "oblique", "bold oblique")
    return Face(f.family, f.bold, f.italic, "" if plain else f.style)


def parse_name(name: str) -> Face:
    """The face a PostScript, full or family name means."""
    plain = name.strip()
    own = fontfiles.by_name.get(plain.lower())
    if own is not None:
        return own_face(own)
    if plain.lower() in fontfiles.by_family:
        return Face(fontfiles.by_family[plain.lower()][0].family)
    base, _, style = plain.partition("-")
    if not style:                                    # "Menlo Bold", ".AppleSystemUIFontBold"
        got = re.match(r"(.+?)[ ]?((?:Semi|Demi|Extra)?[ ]?(?:Bold|Italic|Oblique)(?: ?(?:Italic|Oblique))?)$", plain)
        if got and got.group(1) not in ("",):
            base, style = got.groups()
    low = style.lower()
    family = _POSTSCRIPT.get(base, base)
    if family not in FAMILIES and family != SYSTEM:
        known = {f.replace(" ", "").lower(): f for f in FAMILIES}
        family = known.get(base.replace(" ", "").lower()) or \
            (base if " " in base else re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base))
    weight = next((w for w in ("UltraLight", "Thin", "Light", "Medium", "Semibold", "SemiBold", "DemiBold", "Heavy",
                               "Black") if w.lower() in low), "")
    bold = "bold" in low or weight in ("Heavy", "Black")
    return Face(family, bold, "italic" in low or "oblique" in low, weight)


def font(R, obj: int) -> Tuple[float, object]:
    st = R.state.get(obj) if obj else None
    return st if isinstance(st, tuple) and len(st) == 2 else (12.0, False)


def font_face(R, obj: int) -> Face:
    return face(font(R, obj)[1])


def font_size(R, obj: int) -> float:
    return float(font(R, obj)[0])


def font_name(R, obj: int) -> str:
    return font_face(R, obj).name


def is_monospaced(R, obj: int) -> bool:
    return font_face(R, obj).mono


def make_font(R, size: float, f) -> int:
    obj = R.alloc(R.host("NSFont"))
    R.state[obj] = (float(size) or 12.0, compact(f) if isinstance(f, Face) else bool(f))
    return obj


def named_font(R, name: str, size: float) -> int:
    fontfiles.bundled(R)
    return make_font(R, size, parse_name(name))

"""Which of this computer's fonts stands for one of the Mac's, and which has the characters that another lacks."""

from __future__ import annotations

import functools
import os
from typing import List, Optional, Tuple

# the Windows fonts closest to the Mac's, and their size relative to it
FACES = {"Menlo": ("Consolas", 1.095), "Monaco": ("Consolas", 1.095), "SF Mono": ("Consolas", 1.095),
         "Andale Mono": ("Consolas", 1.095), "Courier": ("Courier New", 1.0), "Helvetica": ("Arial", 1.0),
         "Helvetica Neue": ("Arial", 1.0), "Times": ("Times New Roman", 1.0), "Palatino": ("Palatino Linotype", 1.0),
         "Lucida Grande": ("Lucida Sans Unicode", 1.0), "Gill Sans": ("Gill Sans MT", 1.0),
         "Avenir": ("Segoe UI", 1.0), "Avenir Next": ("Segoe UI", 1.0), "Futura": ("Segoe UI", 1.0),
         "Optima": ("Segoe UI", 1.0), "SF Pro": ("Segoe UI", 1.0)}

# their files: plain, bold, italic, both
FILES = {"Segoe UI": ("segoeui", "segoeuib", "segoeuii", "segoeuiz"), "Consolas": ("consola", "consolab", "consolai", "consolaz"),
         "Courier New": ("cour", "courbd", "couri", "courbi"), "Arial": ("arial", "arialbd", "ariali", "arialbi"),
         "Times New Roman": ("times", "timesbd", "timesi", "timesbi"), "Georgia": ("georgia", "georgiab", "georgiai", "georgiaz"),
         "Verdana": ("verdana", "verdanab", "verdanai", "verdanaz"), "Tahoma": ("tahoma", "tahomabd", "tahoma", "tahomabd"),
         "Trebuchet MS": ("trebuc", "trebucbd", "trebucit", "trebucbi"), "Palatino Linotype": ("pala", "palab", "palai", "palabi"),
         "Lucida Sans Unicode": ("l_10646",) * 4, "Comic Sans MS": ("comic", "comicbd", "comici", "comicz")}

# where to look for a character that a font has not
OTHERS = (("Segoe UI Symbol", "seguisym.ttf"), ("Segoe UI Emoji", "seguiemj.ttf"), ("Segoe UI", "segoeui.ttf"),
          ("Microsoft YaHei UI", "msyh.ttc"), ("Yu Gothic UI", "YuGothM.ttc"), ("Malgun Gothic", "malgun.ttf"),
          ("Segoe UI Historic", "seguihis.ttf"), ("Nirmala UI", "Nirmala.ttc"), ("Leelawadee UI", "LeelawUI.ttf")) if os.name == "nt" else (
    ("", "DejaVuSans.ttf"), ("", "NotoSansSymbols2-Regular.ttf"), ("", "NotoSansSymbols-Regular.ttf"), ("", "NotoSansCJK-Regular.ttc"),
    ("", "NotoSansCJKsc-Regular.otf"), ("", "wqy-zenhei.ttc"), ("", "FreeSans.ttf"), ("", "Symbola.ttf"))


def on_windows(face) -> Tuple[str, float]:
    """The name of the Windows font for a face (see fonts.py), and its size relative to the Mac's."""
    family = getattr(face, "family", "")
    name, scale = FACES.get(family, (family, 1.0)) if family and family[0] != "." else ("Segoe UI", 96 / 72 * 0.92)
    if not getattr(face, "mono", False) and scale == 1.0:
        scale = 1.1                              # as much larger as the system font is drawn
    return name, scale


def file_on_windows(face) -> Tuple[str, float]:
    """The same as a file."""
    name, scale = on_windows(face)
    if name not in FILES:
        name = "Consolas" if getattr(face, "mono", False) else "Times New Roman" if getattr(face, "serif", False) else "Arial"
    return FILES[name][bool(face) + 2 * bool(getattr(face, "italic", False))] + ".ttf", scale


@functools.lru_cache(None)
def _covers(path: str):
    from ..fontfiles import read

    try:
        with open(path, "rb") as f:
            return read(f.read(), path)[0]
    except (OSError, ValueError, IndexError, KeyError):
        return None


@functools.lru_cache(None)
def _find(name: str) -> Optional[str]:
    try:
        from PIL import ImageFont

        return ImageFont.truetype(name, 12).path
    except (ImportError, OSError):
        return None


def plain(s: str) -> bool:
    """Only characters that every font has: Latin letters and the usual punctuation."""
    return s.isascii() or all(c < "\u0250" or "\u2010" <= c <= "\u2026" for c in s)


@functools.lru_cache(4096)
def pieces(s: str, path: Optional[str]) -> List[Tuple[str, int]]:
    """A text cut where another font has to be taken: (part, which of OTHERS), -1 for the font itself (a file)."""
    main = _covers(path) if path else None
    if main is None:
        return [(s, -1)]
    out: List[Tuple[str, int]] = []
    for c in s:
        code, which = ord(c), -1
        if 0xFE00 <= code <= 0xFE0F or code == 0x200D:              # (says how to show the one before it)
            which = out[-1][1] if out else -1
        elif c >= "\u0250" and not main.has(code):
            for i, (_name, file) in enumerate(OTHERS):
                other = _find(file)
                font = _covers(other) if other else None
                if font is not None and font.has(code):
                    which = i
                    break
        if out and out[-1][1] == which:
            out[-1] = (out[-1][0] + c, which)
        else:
            out.append((c, which))
    return out

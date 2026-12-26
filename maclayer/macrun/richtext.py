"""Attributed strings from and to RTF and HTML, and the NSAttributedString methods that read and write documents."""

from __future__ import annotations

import re
import struct
from html import escape, unescape
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

from . import appkit
from .appkit_extras import _color_rgba
from .attributed import AttributedText, _atext, _merged, attribute, attributes, entries, intern
from .fonts import Face, font_face, font_size, make_font, mono_family, parse_name
from .foundation import method, new_number, new_string, py_str
from .foundation_collections import _raise, new_dictionary
from .objc import Runtime

PLAIN, RTF, RTFD, HTML = "NSPlainText", "NSRTF", "NSRTFD", "NSHTML"


class Look:
    """Character and paragraph formatting while reading a document."""
    __slots__ = ("family", "size", "bold", "italic", "color", "back", "under", "strike", "script", "link", "align",
                 "head", "first", "tail", "before", "after", "line", "tabs", "mono")

    def __init__(self, family: str = "Helvetica", size: float = 12.0):
        self.family, self.size = family, size
        self.bold = self.italic = self.strike = self.mono = False
        self.color = self.back = None
        self.under = self.script = 0
        self.link = ""
        self.paragraph()

    def paragraph(self) -> None:
        self.align: Optional[int] = None
        self.head = self.first = self.tail = self.before = self.after = self.line = 0.0
        self.tabs: tuple = ()

    def copy(self) -> "Look":
        new = Look.__new__(Look)
        for k in Look.__slots__:
            setattr(new, k, getattr(self, k))
        return new

    def key(self) -> tuple:
        return tuple(getattr(self, k) for k in Look.__slots__)


class Builder:
    """Collects text with looks and makes an AttributedText of it."""

    def __init__(self, R: Runtime):
        self.R = R
        self.parts: List[Tuple[str, int]] = []
        self.made: Dict[tuple, int] = {}
        self.last = ""

    def add(self, text: str, look: Look) -> None:
        if text:
            k = look.key()
            if k not in self.made:
                self.made[k] = self._attributes(look)
            self.parts.append((text, self.made[k]))
            self.last = text[-1]

    def _attributes(self, look: Look) -> int:
        R = self.R
        out = {("s", "NSFont"): (0, make_font(R, look.size, Face(look.family, look.bold, look.italic)))}

        def put(name, value):
            out[("s", name)] = (0, value)
        if look.color:
            put("NSColor", appkit._color(R, look.color))
        if look.back:
            put("NSBackgroundColor", appkit._color(R, look.back))
        if look.under:
            put("NSUnderline", new_number(R, look.under, "q"))
        if look.strike:
            put("NSStrikethrough", new_number(R, 1, "q"))
        if look.script:
            put("NSSuperScript", new_number(R, look.script, "q"))
        if look.link:
            url = R.send(R.host("NSURL").addr, "URLWithString:", new_string(R, look.link))
            put("NSLink", url or new_string(R, look.link))
        if look.align is not None or look.head or look.first or look.tail or look.before or look.after or look.tabs:
            style = R.send(R.send(R.host("NSMutableParagraphStyle").addr, "alloc"), "init")
            if look.align is not None:
                R.send(style, "setAlignment:", look.align)
            for sel, v in (("setHeadIndent:", look.head), ("setFirstLineHeadIndent:", look.first),
                           ("setTailIndent:", look.tail), ("setParagraphSpacingBefore:", look.before),
                           ("setParagraphSpacing:", look.after), ("setLineSpacing:", look.line)):
                if v:
                    R.send(style, sel, fargs=(float(v),))
            if look.tabs:
                from .appkit_textkit import _new_tab
                from .foundation import new_array

                R.send(style, "setTabStops:", new_array(R, [_new_tab(R, t, a) for t, a in look.tabs]))
            put("NSParagraphStyle", R.send(style, "copy"))
        return intern(R, out)

    def result(self) -> AttributedText:
        a, at, runs = AttributedText(), 0, []
        a.text = "".join(t for t, _k in self.parts)
        for text, attrs in self.parts:
            runs.append((at, at + len(text), attrs))
            at += len(text)
        a.runs = _merged(runs)
        return a


# ======================================================================= RTF, reading

_TOKEN = re.compile(rb"\\([a-zA-Z]+)(-?\d+)? ?|\\'([0-9a-fA-F]{2})|\\(.)|([{}])|([^\\{}\r\n]+)|[\r\n]+", re.S)
_SKIPPED = {"info", "stylesheet", "pict", "header", "footer", "headerl", "headerr", "footerl", "footerr", "footnote",
            "object", "themedata", "colorschememapping", "latentstyles", "datastore", "generator", "listtable",
            "listoverridetable", "expandedcolortbl", "xmlnstbl", "fldinst", "bkmkstart", "bkmkend", "nonshppict"}
_SPECIAL = {"par": "\n", "line": "\u2028", "tab": "\t", "emdash": "—", "endash": "–", "lquote": "‘", "rquote": "’",
            "ldblquote": "“", "rdblquote": "”", "bullet": "•", "emspace": "\u2003", "enspace": "\u2002", "page": "\f",
            "cell": "\t", "row": "\n", "sect": "\n"}


def parse_rtf(R: Runtime, data: bytes) -> AttributedText:
    out = Builder(R)
    look = Look()
    fonts: Dict[int, str] = {}
    colors: List[Optional[tuple]] = []
    codec = "cp1252"
    stack: list = []
    where = ""                               # "", "skip", "fonttbl", "colortbl", "field"
    font_no, name, rgb = 0, "", {}
    uc, skip = 1, 0
    field: List[str] = []                    # links of the fields we are in
    pending = b""

    def flush():
        nonlocal pending
        if pending:
            put(pending.decode(codec, "replace"))
            pending = b""

    def put(text: str):
        nonlocal name
        if where == "fonttbl":
            name += text
        elif where == "":
            out.add(text, look)
        elif where == "fldinst":
            field[-1] += text
    for m in _TOKEN.finditer(data):
        word, number, hexa, symbol, brace, text = m.groups()
        if hexa and skip:
            skip -= 1
            continue
        if not hexa:
            flush()
        if brace == b"{":
            stack.append((look.copy(), where, uc))
            skip = 0
        elif brace == b"}":
            if not stack:
                break
            was = where
            look, where, uc = stack.pop()
            skip = 0
            if was == "fldinst" and where != "fldinst" and field:
                got = re.search(r'HYPERLINK\s+"?([^"\s]+)', field[-1])
                field[-1] = got.group(1) if got else ""
        elif hexa:
            pending += bytes([int(hexa, 16)])
        elif symbol:
            c = symbol.decode("latin-1")
            if c == "*":
                if where == "" or where == "field":
                    where = "star"
            elif c in "\n\r":
                put("\n")
            else:
                put({"~": "\u00a0", "_": "\u2011", "-": "\u00ad"}.get(c, c))
        elif text is not None:
            s = text.decode(codec, "replace")
            if skip:
                n = min(skip, len(s))
                s, skip = s[n:], skip - n
            if where == "fonttbl":
                for i, piece in enumerate(s.split(";")):
                    if i:
                        fonts[font_no] = name.strip()
                        name = ""
                    name += piece
            elif where == "colortbl":
                for _ in range(s.count(";")):
                    colors.append((rgb.get("red", 0) / 255, rgb.get("green", 0) / 255, rgb.get("blue", 0) / 255, 1.0)
                                  if rgb else None)
                    rgb = {}
            else:
                put(s)
        elif word:
            w, n = word.decode(), int(number) if number else None
            if where == "star":
                where = "fldinst" if w == "fldinst" else "skip"
                if w == "fldinst" and not field:
                    field.append("")
                continue
            if where == "skip":
                continue
            if w == "fonttbl" or w == "colortbl":
                where = w
            elif w == "field":
                field.append("")
            elif w == "fldinst":
                where = "fldinst"
            elif w == "fldrslt":
                if field:
                    look.link = field[-1]
                where = ""
            elif w in _SKIPPED:
                where = "skip"
            elif where == "colortbl":
                rgb[w] = n or 0
            elif w == "f" and n is not None:
                if where == "fonttbl":
                    font_no, name = n, ""
                else:
                    f = parse_name(fonts.get(n, "Helvetica"))
                    look.family = f.family
                    if where == "" and "-" in fonts.get(n, ""):
                        look.bold, look.italic = f.bold, f.italic
            elif w == "u" and n is not None:
                code = n & 0xFFFF
                put(chr(code))
                skip = uc
            elif w == "uc":
                uc = n or 0
            elif w == "ansicpg" and n:
                codec = {10000: "mac_roman", 65001: "utf-8"}.get(n, f"cp{n}")
                try:
                    b"".decode(codec)
                except LookupError:
                    codec = "cp1252"
            elif w == "mac":
                codec = "mac_roman"
            elif where != "":
                continue
            elif w in _SPECIAL:
                put(_SPECIAL[w])
            elif w == "fs" and n:
                look.size = n / 2
            elif w == "b":
                look.bold = n != 0
            elif w == "i":
                look.italic = n != 0
            elif w in ("ul", "uldb", "ulth", "uld", "uldash"):
                look.under = 0 if n == 0 else {"uldb": 9, "ulth": 2, "uld": 0x101, "uldash": 0x201}.get(w, 1)
            elif w == "ulnone":
                look.under = 0
            elif w == "strike":
                look.strike = n != 0
            elif w in ("super", "sub", "nosupersub"):
                look.script = {"super": 1, "sub": -1}.get(w, 0) if n != 0 else 0
            elif w == "cf":
                look.color = colors[n] if n and n < len(colors) else None
            elif w in ("cb", "highlight", "chcbpat"):
                look.back = colors[n] if n and n < len(colors) else None
            elif w == "plain":
                fresh = Look()
                for k in ("align", "head", "first", "tail", "before", "after", "line", "tabs", "link"):
                    setattr(fresh, k, getattr(look, k))
                look = fresh
            elif w == "pard":
                look.paragraph()
            elif w in ("ql", "qc", "qr", "qj", "qnatural"):
                look.align = {"ql": 0, "qc": 1, "qr": 2, "qj": 3}.get(w, 4)
            elif w == "li" and n is not None:
                look.first += n / 20 - look.head
                look.head = n / 20
            elif w == "fi" and n is not None:
                look.first = look.head + n / 20
            elif w == "ri" and n:
                look.tail = -n / 20
            elif w == "sb" and n is not None:
                look.before = n / 20
            elif w == "sa" and n is not None:
                look.after = n / 20
            elif w == "slleading" and n is not None:
                look.line = n / 20
            elif w == "tx" and n is not None:
                look.tabs += ((n / 20, 0),)
    flush()
    a = out.result()
    if any("\ud800" <= c <= "\udfff" for c in a.text):         # \u pairs of one character
        a = _join_surrogates(a)
    return a


def _join_surrogates(a: AttributedText) -> AttributedText:
    new, at, runs = AttributedText(), 0, []
    parts = []
    for s, e, k in a.runs:
        t = a.text[s:e].encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
        parts.append(t)
        runs.append((at, at + len(t), k))
        at += len(t)
    new.text, new.runs = "".join(parts), runs
    return new


# ======================================================================= RTF, writing

def _rtf_text(text: str) -> str:
    out = []
    for c in text:
        if c in "\\{}":
            out.append("\\" + c)
        elif c == "\n" or c == "\u2029":
            out.append("\\\n")
        elif c == "\t":
            out.append("\t")
        elif c == "\u2028":
            out.append("\\line ")
        elif " " <= c < "\x7f":
            out.append(c)
        else:
            b = c.encode("utf-16-le", "surrogatepass")
            out += [f"\\uc0\\u{u} " for u in struct.unpack(f"<{len(b) // 2}H", b)]
    return "".join(out)


def rtf_from(R: Runtime, a: AttributedText) -> bytes:
    fonts: List[str] = []
    colors: List[tuple] = []
    body: List[str] = []
    last_style = None

    def color(obj) -> int:
        c = tuple(_color_rgba(R, obj)[:3])
        if c not in colors:
            colors.append(c)
        return colors.index(c) + 1
    for text, attrs in a.pieces():
        def get(name, attrs=attrs):
            return attribute(R, attrs, name)

        def number(name):
            return int(R.state[get(name)][0]) if get(name) and R.is_kind(get(name), "NSNumber") else 0
        style = get("NSParagraphStyle")
        if style != last_style or not body:
            body.append("\\pard" + (_rtf_paragraph(R, style) if style else "\\pardirnatural"))
            last_style = style
        f = font_face(R, get("NSFont")) if get("NSFont") else Face("Helvetica")
        if f.name not in fonts:
            fonts.append(f.name)
        size = font_size(R, get("NSFont")) if get("NSFont") else 12.0
        words = f"\\f{fonts.index(f.name)}\\b{int(f.bold)}\\i{int(f.italic)}\\fs{round(size * 2)}"
        words += f" \\cf{color(get('NSColor')) if get('NSColor') else 0}"
        if get("NSBackgroundColor"):
            words += f"\\cb{color(get('NSBackgroundColor'))}"
        words += {0: "", 9: "\\uldb", 2: "\\ulth"}.get(number("NSUnderline") & 0xF, "\\ul")
        words += "\\strike" if number("NSStrikethrough") else ""
        script = number("NSSuperScript")
        words += "\\super" if script > 0 else "\\sub" if script < 0 else ""
        link = get("NSLink")
        piece = f"{{{words} {_rtf_text(text)}}}"
        if link:
            url = py_str(R, R.send(link, "absoluteString") if R.is_kind(link, "NSURL") else link)
            piece = f'{{\\field{{\\*\\fldinst{{HYPERLINK "{url}"}}}}{{\\fldrslt {piece}}}}}'
        body.append(piece)
    table = "".join(f"\\f{i}\\f{'modern' if mono_family(parse_name(n).family) else 'swiss'}\\fcharset0 {n};"
                    for i, n in enumerate(fonts or ["Helvetica"]))
    palette = "".join("\\red%d\\green%d\\blue%d;" % tuple(round(v * 255) for v in c) for c in colors)
    head = "{\\rtf1\\ansi\\ansicpg1252\\cocoartf2580\n{\\fonttbl" + table + "}\n{\\colortbl;" + palette + "}\n"
    return (head + "\n".join(body) + "}").encode("ascii", "replace")


def _rtf_paragraph(R: Runtime, style: int) -> str:
    def number(sel):
        return R.send(style, sel, float_result=True)
    align = {0: "\\ql", 1: "\\qc", 2: "\\qr", 3: "\\qj"}.get(R.send(style, "alignment"), "")
    head, first = number("headIndent"), number("firstLineHeadIndent")
    out = ""
    bag = R.state.get(("props", style), {})
    if "tabStops" in bag:
        from .foundation_collections import _items

        for t in _items(R, bag["tabStops"][0]):
            out += f"\\tx{round(R.state.get(('tab', t), (0.0,))[0] * 20)}"
    if head or first:
        out += f"\\li{round(head * 20)}\\fi{round((first - head) * 20)}"
    for sel, word, sign in (("tailIndent", "ri", -20), ("paragraphSpacingBefore", "sb", 20),
                            ("paragraphSpacing", "sa", 20), ("lineSpacing", "slleading", 20)):
        if number(sel):
            out += f"\\{word}{round(number(sel) * sign)}"
    return out + "\\pardirnatural" + align


# ======================================================================= HTML

_NAMED = {"black": 0, "white": 0xFFFFFF, "red": 0xFF0000, "green": 0x008000, "blue": 0x0000FF, "gray": 0x808080,
          "grey": 0x808080, "silver": 0xC0C0C0, "yellow": 0xFFFF00, "orange": 0xFFA500, "purple": 0x800080,
          "maroon": 0x800000, "navy": 0x000080, "teal": 0x008080, "olive": 0x808000, "lime": 0x00FF00,
          "aqua": 0x00FFFF, "fuchsia": 0xFF00FF, "darkgray": 0xA9A9A9, "lightgray": 0xD3D3D3}
_SIZES = {"xx-small": 9, "x-small": 10, "small": 13, "medium": 16, "large": 18, "x-large": 24, "xx-large": 32}
_BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "table", "tr", "blockquote", "pre",
           "body", "section", "article", "header", "footer", "dl", "dt", "dd", "hr", "center", "address"}
_HEADINGS = {"h1": 24.0, "h2": 18.0, "h3": 14.0, "h4": 12.0, "h5": 10.0, "h6": 8.0}


def css_color(text: str) -> Optional[tuple]:
    t = text.strip().lower()
    if t in _NAMED:
        n = _NAMED[t]
        return (n >> 16) / 255, (n >> 8 & 255) / 255, (n & 255) / 255, 1.0
    if re.fullmatch(r"#[0-9a-f]{3}", t):
        t = "#" + "".join(c * 2 for c in t[1:])
    if re.fullmatch(r"#[0-9a-f]{6}", t):
        return tuple(int(t[i:i + 2], 16) / 255 for i in (1, 3, 5)) + (1.0,)
    got = re.match(r"rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,/\s]+([\d.]+))?", t)
    if got:
        return tuple(float(got.group(i)) / 255 for i in (1, 2, 3)) + (float(got.group(4) or 1.0),)
    return None


def _css_size(text: str, now: float) -> float:
    t = text.strip().lower()
    if t in _SIZES:
        return _SIZES[t] * 0.75
    got = re.match(r"([\d.]+)\s*(px|pt|em|rem|%)?", t)
    if not got:
        return now
    n, unit = float(got.group(1)), got.group(2)
    return {"pt": n, "em": now * n, "rem": 12.0 * n, "%": now * n / 100}.get(unit, n)


def _style(look: Look, declarations: str) -> None:
    for part in declarations.split(";"):
        key, _, value = part.partition(":")
        key, value = key.strip().lower(), value.replace("!important", "").strip()
        if not value:
            continue
        if key == "color":
            look.color = css_color(value) or look.color
        elif key in ("background-color", "background"):
            look.back = css_color(value) or look.back
        elif key == "font-weight":
            look.bold = value in ("bold", "bolder") or value.isdigit() and int(value) >= 600
        elif key == "font-style":
            look.italic = value in ("italic", "oblique")
        elif key == "font-size":
            look.size = _css_size(value, look.size)
        elif key == "font-family":
            _family(look, value)
        elif key == "font":
            got = re.match(r"(?:(bold|italic|\d00|normal)\s+)*([\d.]+(?:px|pt|em))(?:/\S+)?\s+(.+)", value)
            if got:
                look.bold, look.italic = "bold" in value, "italic" in value
                look.size = _css_size(got.group(2), look.size)
                _family(look, got.group(3))
        elif key in ("text-decoration", "text-decoration-line"):
            look.under, look.strike = int("underline" in value), "line-through" in value
        elif key == "text-align":
            look.align = {"left": 0, "center": 1, "right": 2, "justify": 3}.get(value, look.align)
        elif key == "margin-left":
            look.head = look.first = _css_size(value, look.size)


def _family(look: Look, value: str) -> None:
    from .fonts import FAMILIES

    for name in value.split(","):
        name = name.strip().strip("'\"")
        low = name.lower()
        if low in ("monospace", "ui-monospace"):
            look.family = "Courier"
        elif low == "sans-serif":
            look.family = "Helvetica"
        elif low == "serif":
            look.family = "Times"
        elif low in ("-apple-system", "system-ui", "blinkmacsystemfont", ".applesystemuifont"):
            from .fonts import SYSTEM

            look.family = SYSTEM
        elif parse_name(name).family in FAMILIES:
            look.family = parse_name(name).family
        else:
            continue
        return


class _Html(HTMLParser):
    def __init__(self, out: Builder):
        super().__init__(convert_charrefs=True)
        self.out = out
        self.look = Look("Times", 12.0)
        self.stack: List[Tuple[str, Look]] = []
        self.hidden = 0
        self.rules: List[Tuple[str, str]] = []
        self.css: Optional[List[str]] = None
        self.lists: List[list] = []
        self.pre = 0
        self.fresh = True                    # at the start of a line
        self.space: Optional[Look] = None    # white space seen and not yet written: how it looks
        self.title = ""
        self.in_title = False

    def newline(self) -> None:
        if not self.fresh:
            self.out.add("\n", self.look)
        self.fresh, self.space = True, None

    def write(self, text: str) -> None:
        if self.space and not self.fresh:
            self.out.add(" ", self.space)
        self.space = None
        self.out.add(text, self.look)
        self.fresh = False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "style":
            self.css = []
        if tag in ("style", "script", "head"):
            self.hidden += tag != "head"
            return
        if tag == "title":
            self.in_title = True
            return
        if tag in ("br", "hr", "img", "meta", "link", "input", "base", "wbr", "col"):
            if tag == "br":
                self.out.add("\n", self.look)
                self.fresh, self.space = True, None
            elif tag == "hr":
                self.newline()
            return
        if tag in _BLOCKS:
            self.newline()
        self.stack.append((tag, self.look))
        look = self.look = self.look.copy()
        if tag in _BLOCKS:
            look.after = 0.0
        if tag in ("b", "strong", "th"):
            look.bold = True
        elif tag in ("i", "em", "cite", "var", "dfn"):
            look.italic = True
        elif tag in ("u", "ins"):
            look.under = 1
        elif tag in ("s", "strike", "del"):
            look.strike = True
        elif tag in ("code", "tt", "kbd", "samp", "pre"):
            look.family, look.size = "Courier", look.size if tag == "code" and look.family == "Courier" else \
                look.size * 10 / 12
            self.pre += tag == "pre"
        elif tag in ("sup", "sub"):
            look.script = 1 if tag == "sup" else -1
        elif tag in ("small", "big"):
            look.size *= 0.83 if tag == "small" else 1.2
        elif tag in _HEADINGS:
            look.size, look.bold = _HEADINGS[tag], True
            look.after = 12.0
        elif tag == "p":
            look.after = look.size
        elif tag == "center":
            look.align = 1
        elif tag == "a" and a.get("href"):
            look.link, look.color, look.under = a["href"], (0.0, 0.0, 0.933, 1.0), 1
        elif tag == "font":
            look.color = css_color(a.get("color", "")) or look.color
            if a.get("size", "").isdigit():
                look.size = {1: 7.5, 2: 10, 3: 12, 4: 13.5, 5: 18, 6: 24, 7: 36}.get(int(a["size"]), look.size)
            if a.get("face"):
                _family(look, a["face"])
        elif tag in ("ul", "ol"):
            self.lists.append([tag, int(a.get("start") or 1) if (a.get("start") or "1").isdigit() else 1])
        elif tag == "li":
            depth = max(1, len(self.lists))
            look.head, look.first = 36.0 * depth, 36.0 * depth - 25.0
            look.tabs = ((36.0 * depth - 25.0, 0), (36.0 * depth, 0))
        if a.get("align"):
            look.align = {"left": 0, "center": 1, "right": 2, "justify": 3}.get(a["align"].lower(), look.align)
        for selector, body in self.rules:
            name, _, cls = selector.partition(".")
            ident = selector.partition("#")[2]
            if ident and a.get("id") == ident or not ident and (not name or name in (tag, "*")) and (
                    not cls or cls in a.get("class", "").split()):
                _style(look, body)
        if a.get("style"):
            _style(look, a["style"])
        if tag == "li":
            kind = self.lists[-1] if self.lists else ["ul", 1]
            self.out.add(f"\t{kind[1]}.\t" if kind[0] == "ol" else "\t•\t", look)
            kind[1] += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.hidden = max(0, self.hidden - 1)
            if tag == "style" and self.css is not None:
                css = re.sub(r"/\*.*?\*/", "", "".join(self.css), flags=re.S)
                for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
                    self.rules += [(s.strip().split()[-1].split(":")[0], body) for s in selectors.split(",")
                                   if s.strip()]
                self.css = None
            return
        if tag == "title":
            self.in_title = False
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                if tag in _BLOCKS:
                    self.newline()
                for name, _look in self.stack[i:]:
                    if name in ("ul", "ol") and self.lists:
                        self.lists.pop()
                    self.pre -= name == "pre"
                self.look = self.stack[i][1]
                del self.stack[i:]
                break
        if tag in ("td", "th"):
            self.out.add("\t", self.look)

    def handle_data(self, data):
        if self.css is not None:
            self.css.append(data)
        elif self.in_title:
            self.title += data
        elif not self.hidden:
            if self.pre > 0:
                self.write(data)
                self.fresh = data.endswith("\n")
                return
            words = re.split(r"[ \t\r\n\f]+", data)
            if words[0] == "" and len(words) > 1:
                self.space = self.space or self.look
            text = " ".join(w for w in words if w)
            if text:
                self.write(text)
                self.space = self.look if words[-1] == "" else None


def parse_html(R: Runtime, text: str) -> Tuple[AttributedText, str]:
    """(the text, the document's title)."""
    out = Builder(R)
    p = _Html(out)
    p.feed(text)
    p.close()
    return out.result(), unescape(p.title.strip())


def html_from(R: Runtime, a: AttributedText) -> str:
    body = []
    at = 0
    for line in a.text.split("\n"):
        spans = []
        style = 0
        for s, e, attrs in a.runs_in(at, at + len(line)):
            style = style or attribute(R, attrs, "NSParagraphStyle")
            css = []
            font = attribute(R, attrs, "NSFont")
            if font:
                f = font_face(R, font)
                css.append(f"font: {'italic ' if f.italic else ''}{'bold ' if f.bold else ''}"
                           f"{font_size(R, font):.1f}px '{f.family}'")
            color = attribute(R, attrs, "NSColor")
            if color:
                css.append("color: #%02x%02x%02x" % tuple(round(v * 255) for v in _color_rgba(R, color)[:3]))
            back = attribute(R, attrs, "NSBackgroundColor")
            if back:
                css.append("background-color: #%02x%02x%02x" % tuple(round(v * 255)
                                                                     for v in _color_rgba(R, back)[:3]))
            piece = escape(a.text[s:e], quote=False)
            if attribute(R, attrs, "NSUnderline"):
                css.append("text-decoration: underline")
            if css:
                piece = f'<span style="{"; ".join(css)}">{piece}</span>'
            link = attribute(R, attrs, "NSLink")
            if link:
                url = py_str(R, R.send(link, "absoluteString") if R.is_kind(link, "NSURL") else link)
                piece = f'<a href="{escape(url)}">{piece}</a>'
            spans.append(piece)
        align = {1: "center", 2: "right", 3: "justify"}.get(R.send(style, "alignment") if style else 0)
        margin = "margin: 0.0px 0.0px 0.0px 0.0px" + (f"; text-align: {align}" if align else "")
        body.append(f'<p style="{margin}">{"".join(spans) or "<br>"}</p>')
        at += len(line) + 1
    if body and not a.text.split("\n")[-1] and len(body) > 1:
        body.pop()
    return ('<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01//EN" "http://www.w3.org/TR/html4/strict.dtd">\n<html>\n'
            '<head>\n<meta http-equiv="Content-Type" content="text/html; charset=UTF-8">\n</head>\n<body>\n' +
            "\n".join(body) + "\n</body>\n</html>\n")


# ======================================================================= NSAttributedString documents

_ENCODINGS = {1: "ascii", 4: "utf-8", 5: "latin-1", 10: "utf-16", 12: "cp1252", 30: "mac_roman",
              0x90000100: "utf-16-be", 0x94000100: "utf-16-le"}


def guess_type(data: bytes, name: str = "") -> str:
    head = data[:512].lstrip().lower()
    if head.startswith(b"{\\rtf"):
        return RTF
    if head.startswith((b"<!doctype html", b"<html")) or name.lower().endswith((".html", ".htm")):
        return HTML
    return PLAIN


def read_document(R: Runtime, data: bytes, options: dict, name: str = "") -> Tuple[AttributedText, dict]:
    kind = py_str(R, options["DocumentType"]) if options.get("DocumentType") else guess_type(data, name)
    kind = {"public.rtf": RTF, "public.html": HTML, "public.plain-text": PLAIN}.get(kind, kind)
    found = {"DocumentType": new_string(R, kind)}
    if kind in (RTF, RTFD):
        return parse_rtf(R, data), found
    enc = options.get("CharacterEncoding")
    codec = _ENCODINGS.get(R.send(enc, "unsignedIntegerValue")) if enc else None
    if not codec and options.get("TextEncodingName"):
        codec = py_str(R, options["TextEncodingName"])
    if not codec and kind == HTML:
        got = re.search(rb"charset=[\"']?([\w-]+)", data[:2048], re.I)
        codec = got.group(1).decode() if got else None
    if not codec:
        codec = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        text = data.decode(codec, "strict")
    except (LookupError, UnicodeDecodeError):
        text = data.decode("cp1252" if kind == HTML else "mac_roman", "replace")
    found["CharacterEncoding"] = new_number(R, 4, "Q")
    if kind == HTML:
        a, title = parse_html(R, text)
        if title:
            found["NSTitleDocumentAttribute"] = new_string(R, title)
        return a, found
    return AttributedText(text, attributes(R, options.get("DefaultAttributes", 0))), found


def _options(R: Runtime, d: int) -> dict:
    return {k[1]: v[1] for k, v in entries(R, d).items() if k and k[0] == "s"}


def _finish(R: Runtime, obj: int, a: AttributedText, found: dict, out_attributes: int) -> None:
    from .attributed import _initial

    if out_attributes:
        R.m.put_u64(out_attributes, new_dictionary(R, [(new_string(R, k), v) for k, v in found.items()]))
    _initial(R, obj, a)


@method("NSAttributedString", "initWithRTF:documentAttributes:", "initWithRTFD:documentAttributes:",
        "initWithHTML:documentAttributes:", "initWithHTML:options:documentAttributes:",
        "initWithHTML:baseURL:documentAttributes:", "initWithData:options:documentAttributes:error:")
def _as_init_data(R, obj, sel):
    from .foundation_extras import data_bytes

    options, out = (_options(R, R.x(3)), R.x(4)) if "options:" in sel else ({}, R.x(4 if "baseURL" in sel else 3))
    for word, kind in (("RTF:", RTF), ("RTFD:", RTFD), ("HTML:", HTML)):
        if sel.startswith("initWith" + word):
            options["DocumentType"] = new_string(R, kind)
    if not R.x(2):
        return R.ret(0)
    _finish(R, obj, *read_document(R, data_bytes(R, R.x(2)), options), out)


@method("NSAttributedString", "initWithPath:documentAttributes:", "initWithURL:documentAttributes:",
        "initWithURL:options:documentAttributes:error:", "initWithFileURL:options:documentAttributes:error:")
def _as_init_url(R, obj, sel):
    import os

    from .foundation_extras import _set_error, url_text
    from .libsystem import host_path_str

    if "Path" in sel:
        path = py_str(R, R.x(2))
    else:
        path = py_str(R, R.send(R.x(2), "path")) if R.x(2) else ""
        if R.x(2) and not url_text(R, R.x(2)).startswith(("file:", "/")):
            return R.ret(0)
    out = R.x(4 if "options" in sel else 3)
    options = _options(R, R.x(3)) if "options" in sel else {}
    path = host_path_str(path)
    if os.path.isdir(path):
        path = os.path.join(path, "TXT.rtf")
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        if sel.endswith("error:") and R.x(5):
            _set_error(R, R.x(5), "The file couldn’t be opened because there is no such file.", 260)
        return R.ret(0)
    _finish(R, obj, *read_document(R, data, options, path), out)


def document_bytes(R: Runtime, a: AttributedText, options: dict) -> Optional[bytes]:
    kind = py_str(R, options["DocumentType"]) if options.get("DocumentType") else PLAIN
    if kind in (RTF, RTFD):
        return rtf_from(R, a)
    if kind == HTML:
        return html_from(R, a).encode()
    if kind == PLAIN:
        enc = options.get("CharacterEncoding")
        return a.text.encode(_ENCODINGS.get(R.send(enc, "unsignedIntegerValue") if enc else 4, "utf-8"), "replace")
    return None


@method("NSAttributedString", "RTFFromRange:documentAttributes:", "RTFDFromRange:documentAttributes:",
        "dataFromRange:documentAttributes:error:")
def _as_data(R, obj, sel):
    from .foundation_extras import new_data

    a = _atext(R, obj)
    if R.x(2) + R.x(3) > a.length:
        return _raise(R, "NSRangeException", f"-[NSAttributedString {sel}]: Out of bounds")
    options = _options(R, R.x(4))
    if sel.startswith("RTF"):
        options["DocumentType"] = new_string(R, RTF)
    data = document_bytes(R, a.slice(a.index(R.x(2)), a.index(R.x(2) + R.x(3))), options)
    R.ret(new_data(R, data) if data is not None else 0)


@method("NSMutableAttributedString", "readFromData:options:documentAttributes:error:",
        "readFromURL:options:documentAttributes:error:")
def _mas_read(R, obj, sel):
    from .attributed import replace_text

    new = R.send(R.send(R.host("NSAttributedString").addr, "alloc"), sel.replace("readFrom", "initWith"), R.x(2),
                 R.x(3), R.x(4), R.x(5))
    if new:
        replace_text(R, obj, 0, R.send(obj, "length"), _atext(R, new).copy())
    R.ret(1 if new else 0)


# ======================================================================= archives

@method("NSAttributedString", "initWithCoder:")
def _as_init_coder(R, obj, sel):
    """NSString, NSAttributes (one dictionary, or an array of them) and NSAttributeInfo: pairs of a length and an
    index into the array, as variable length numbers."""
    from .attributed import _initial
    from .foundation_collections import _items
    from .foundation_extras import data_bytes

    coder = R.x(2)

    def part(key):
        return R.send(coder, "decodeObjectForKey:", new_string(R, key))
    text, attrs, info = part("NSString"), part("NSAttributes"), part("NSAttributeInfo")
    a = AttributedText(py_str(R, text) if text else "")
    if attrs and R.is_kind(attrs, "NSDictionary"):
        a = AttributedText(a.text, attributes(R, attrs))
    elif attrs and info:
        known = [attributes(R, d) for d in _items(R, attrs)]
        numbers, n, shift = [], 0, 0
        for b in data_bytes(R, info):
            n |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                numbers.append(n)
                n = shift = 0
        at, runs = 0, []
        for length, which in zip(numbers[::2], numbers[1::2]):
            runs.append((a.index(at), a.index(at + length), known[which] if which < len(known) else 0))
            at += length
        if a.index(at) < len(a.text):                     # (lengths may stop short of the end)
            runs.append((a.index(at), len(a.text), runs[-1][2] if runs else 0))
        a.runs = _merged([r for r in runs if r[1] > r[0]])
    _initial(R, obj, a)


@method("NSAttributedString", "encodeWithCoder:")
def _as_encode(R, obj, sel):
    from .foundation import new_array
    from .foundation_extras import new_data

    coder, a = R.x(2), _atext(R, obj)

    def put(key, value):
        R.send(coder, "encodeObject:forKey:", value, new_string(R, key))
    put("NSString", new_string(R, a.text))
    if len(a.runs) == 1:
        if a.runs[0][2]:
            put("NSAttributes", a.runs[0][2])
    elif a.runs:
        known = sorted({k for _s, _e, k in a.runs})
        empty = new_dictionary(R, [])
        put("NSAttributes", new_array(R, [k or empty for k in known]))
        out = bytearray()
        for s, e, k in a.runs:
            for n in (a.units(e) - a.units(s), known.index(k)):
                while n > 0x7F:
                    out.append(n & 0x7F | 0x80)
                    n >>= 7
                out.append(n)
        put("NSAttributeInfo", new_data(R, bytes(out)))


def _archived(alignment: int) -> int:
    """Archives count as Intel Macs do: right is 1, center 2."""
    return {1: 2, 2: 1}.get(alignment, alignment)


@method("NSParagraphStyle", "initWithCoder:")
def _para_init_coder(R, obj, sel):
    coder, bag = R.x(2), {}

    def has(key):
        return R.send(coder, "containsValueForKey:", new_string(R, key)) & 0xFF
    for key, name in (("NSAlignment", "alignment"), ("NSLineBreakMode", "lineBreakMode"),
                      ("NSWritingDirection", "baseWritingDirection")):
        if has(key):
            value = R.send(coder, "decodeIntegerForKey:", new_string(R, key))
            bag[name] = (_archived(value) if key == "NSAlignment" else value, 0.0)
    for key, name in (("NSLineSpacing", "lineSpacing"), ("NSParagraphSpacing", "paragraphSpacing"),
                      ("NSParagraphSpacingBefore", "paragraphSpacingBefore"), ("NSHeadIndent", "headIndent"),
                      ("NSTailIndent", "tailIndent"), ("NSFirstLineHeadIndent", "firstLineHeadIndent"),
                      ("NSMinLineHeight", "minimumLineHeight"), ("NSMaxLineHeight", "maximumLineHeight"),
                      ("NSLineHeightMultiple", "lineHeightMultiple"), ("NSDefaultTabInterval", "defaultTabInterval")):
        if has(key):
            bag[name] = (0, R.send(coder, "decodeDoubleForKey:", new_string(R, key), float_result=True))
    if has("NSTabStops"):
        tabs = R.send(coder, "decodeObjectForKey:", new_string(R, "NSTabStops"))
        if tabs and R.is_kind(tabs, "NSArray"):
            bag["tabStops"] = (tabs, 0.0)
    R.state[("props", obj)] = bag
    R.ret(obj)


@method("NSTextTab", "initWithCoder:")
def _tab_init_coder(R, obj, sel):
    coder = R.x(2)
    R.state[("tab", obj)] = (R.send(coder, "decodeDoubleForKey:", new_string(R, "NSLocation"), float_result=True),
                             _archived(R.send(coder, "decodeIntegerForKey:", new_string(R, "NSAlignment"))), 0)
    R.ret(obj)


@method("NSTextStorage", "initWithCoder:")
def _storage_init_coder(R, obj, sel):
    R.ret(R.send(obj, "initWithCoder:", R.x(2), cls=R.host("NSAttributedString")))
    d = R.send(R.x(2), "decodeObjectForKey:", new_string(R, "NSDelegate"))
    if d:
        R.state.setdefault(("props", obj), {})["delegate"] = (d, 0.0)

"""Unit tests for pieces of the macOS layer that are plain Python: JSON5 reading, NSDecimal's memory layout,
the text-encoding table and CoreGraphics pixel-format conversion (no emulated program needed)."""

import importlib.util
import datetime as dt
import struct
from decimal import Decimal
from pathlib import Path

import pytest

from maclayer.macrun import encodings
from maclayer.macrun import foundation_decimal as dec
from maclayer.macrun.coregraphics_image import (ALPHA_LAST, ALPHA_NONE, ALPHA_PREMUL_FIRST, ORDER_32_LITTLE,
                                                Format, from_rgba, to_rgba)
from maclayer.macrun.foundation_calendar import NEXT_PRESERVING, NEXT_TIME, STRICT, UNITS, Calendar
from maclayer.macrun.foundation_misc import json5_loads


def test_json5_features():
    text = """{
        // comments, unquoted keys, single quotes, hex, trailing commas
        name: 'Hex \\'Fiend\\'', colors: [0xFF, +1, .5, -2e1,], /* block */ nothing: null,
        "quoted": Infinity,
    }"""
    v = json5_loads(text)
    assert v["name"] == "Hex 'Fiend'"
    assert v["colors"] == [255, 1, 0.5, -20.0]
    assert v["nothing"] is None
    assert v["quoted"] == float("inf")


def test_json5_rejects_garbage():
    with pytest.raises(ValueError):
        json5_loads("{a: }")
    with pytest.raises(ValueError):
        json5_loads("[1, 2] 3")


@pytest.mark.parametrize("value", ["0", "1", "-12.345", "3.14159265358979323846264338327950288", "1e100", "-1e-120"])
def test_nsdecimal_round_trip(value):
    assert dec.unpack(dec.pack(Decimal(value))) == Decimal(value)


def test_nsdecimal_layout():
    raw = dec.pack(Decimal("-12.5"))          # mantissa 125, exponent -1, negative, compact
    word, m0 = struct.unpack("<IH", raw[:6])
    assert len(raw) == 20
    assert word & 0xFF == 0xFF                 # exponent -1
    assert (word >> 8) & 0xF == 1              # one mantissa word
    assert (word >> 12) & 1 == 1               # negative
    assert m0 == 125
    assert dec.unpack(dec.pack(Decimal("NaN"))).is_nan()


def test_encoding_numbers():
    # Foundation's own numbers and CoreFoundation's map onto each other as on macOS
    assert encodings.ns_from_cf(0x08000100) == 4            # UTF-8
    assert encodings.ns_from_cf(0x0202) == 9                # ISO Latin 2
    assert encodings.ns_from_cf(0x0B01) == 2                # NEXTSTEP
    assert encodings.ns_from_cf(0x0A02) == 0x80000A02       # KOI8-R has no Foundation number
    assert encodings.cf_from_ns(30) == 0                    # Mac OS Roman
    assert encodings.cf_from_ns(0x80000A02) == 0x0A02
    assert encodings.codec_for_ns(0x80000A02) == "koi8_r"
    assert encodings.BY_IANA["windows-1252"].ns == 12


def test_pixel_formats_round_trip():
    rgba = bytes([255, 0, 0, 255, 0, 255, 0, 128, 0, 0, 255, 0, 10, 20, 30, 255])
    for info in (ALPHA_LAST, ALPHA_PREMUL_FIRST | ORDER_32_LITTLE):
        fmt = Format(2, 2, 8, 32, 0, info, 3)
        raw = from_rgba(rgba, fmt)
        back = to_rgba(raw, fmt)
        # premultiplication loses the color of fully transparent pixels; compare the visible ones
        for i in range(4):
            px, qx = rgba[4 * i:4 * i + 4], back[4 * i:4 * i + 4]
            assert px[3] == qx[3]
            if px[3] == 255:
                assert px == qx


def test_pixel_format_bgra_layout():
    fmt = Format(1, 1, 8, 32, 0, ALPHA_PREMUL_FIRST | ORDER_32_LITTLE, 3)
    assert fmt.order() == "BGRA"
    assert from_rgba(bytes([10, 20, 30, 255]), fmt) == bytes([30, 20, 10, 255])
    rgb = Format(1, 1, 8, 24, 0, ALPHA_NONE, 3)
    assert to_rgba(bytes([1, 2, 3]), rgb) == bytes([1, 2, 3, 255])


def new_york():
    cal = Calendar("gregorian", "en_US")
    cal.zone = "America/New_York"
    return cal


def test_calendar_iso_weeks_match_python():
    cal = Calendar("iso8601")
    cal.zone = "UTC"
    day = dt.datetime(1999, 12, 20)
    for _ in range(4000):
        f, iso = cal.fields(day), day.isocalendar()
        assert (f["yearForWeekOfYear"], f["weekOfYear"]) == iso[:2], day
        day += dt.timedelta(days=1)


def test_calendar_month_arithmetic():
    cal = new_york()
    jan31 = cal.make({"year": 2024, "month": 1, "day": 31, "hour": 9})
    feb = cal.fields(cal.local(cal.add(jan31, {"month": 1})))
    assert (feb["month"], feb["day"], feb["hour"]) == (2, 29, 9)            # a short month pins the day
    later = cal.make({"year": 2025, "month": 3, "day": 2, "hour": 10})
    units = UNITS["year"] | UNITS["month"] | UNITS["day"] | UNITS["hour"]
    assert cal.difference(jan31, later, units) == {"year": 1, "month": 1, "day": 2, "hour": 1}


def test_calendar_daylight_saving():
    cal = new_york()
    noon = cal.make({"year": 2024, "month": 3, "day": 9, "hour": 12})
    assert cal.add(noon, {"day": 1}) - noon == 23 * 3600                     # the same clock time
    assert cal.add(noon, {"hour": 24}) - noon == 24 * 3600                   # 24 real hours
    # 2:30 is skipped on March 10: what the matching policies answer
    want = {"hour": 2, "minute": 30}
    hits = {}
    for policy in (NEXT_TIME, NEXT_PRESERVING, STRICT):
        unix, _exact = next(iter(cal.matches(noon, want, policy)))
        f = cal.fields(cal.local(unix))
        hits[policy] = (f["day"], f["hour"], f["minute"])
    assert hits == {NEXT_TIME: (10, 3, 0), NEXT_PRESERVING: (10, 3, 30), STRICT: (11, 2, 30)}


def test_calendar_first_weekday_follows_the_region():
    assert Calendar("gregorian", "en_US").first_weekday == 1
    assert (Calendar("gregorian", "de_DE").first_weekday, Calendar("gregorian", "de_DE").min_days) == (2, 4)


# ---------------------------------------------------------------- XML

RSS = (b'<?xml version="1.0" encoding="utf-8"?><rss version="2.0" xmlns:sparkle="http://s"><channel>'
       b'<title>A &amp; B</title> <item id="1"><title>One</title><sparkle:version>10</sparkle:version>'
       b'<enclosure url="u1" sparkle:os="mac"/></item><item id="2"><title>Two</title>'
       b'<sparkle:version>20</sparkle:version></item></channel></rss>')


def test_xpath():
    from maclayer.macrun.foundation_xml import parse
    from maclayer.macrun.xpath import XPathError, evaluate

    doc = parse(RSS)

    def query(text):
        got = evaluate(doc, text)
        return [n.text() for n in got] if isinstance(got, list) else got
    for text, want in {
            "/rss/channel/item/title": ["One", "Two"], "//item[2]/title": ["Two"], "//item[last()]/@id": ["2"],
            "//item[sparkle:version>10]/@id": ["2"], "//enclosure/@*": ["u1", "mac"],
            "//item[not(title='One')][1]/@id": ["2"], "//title/text()": ["A & B", "One", "Two"],
            "count(//item)": 2.0, "string(/rss/@version)": "2.0", "//enclosure/../title": ["One"],
            "//item[1]/following-sibling::*/@id": ["2"], "//item[@id=2]/title | //channel/title": ["A & B", "Two"],
            "substring('hello', 2, 3)": "ell", "5 mod 3 * 2 - 1": 3.0, "//*[local-name()='version']": ["10", "20"],
            "//nothing": []}.items():
        assert query(text) == want, text
    for bad in ("//[", "foo(", "a b", ""):
        with pytest.raises(XPathError):
            evaluate(doc, bad)


def test_xml_documents():
    from maclayer.macrun.foundation_xml import COMPACT_EMPTY, KEEP_CDATA, PRETTY, parse, write

    doc = parse(RSS)
    assert write(parse(write(doc).encode())) == write(doc)
    assert write(doc.children[0].children[0].children[1], PRETTY | COMPACT_EMPTY) == (
        '<item id="1">\n    <title>One</title>\n    <sparkle:version>10</sparkle:version>\n'
        '    <enclosure url="u1" sparkle:os="mac"/>\n</item>')
    version = doc.children[0].children[0].children[1].children[1]
    assert (version.prefix(), version.uri()) == ("sparkle", "http://s")
    text = b"<a><![CDATA[1 < 2]]></a>"
    assert write(parse(text)) == "<a>1 &lt; 2</a>"
    assert write(parse(text, KEEP_CDATA)) == text.decode()


# ---------------------------------------------------------------- icons

def test_symbols():
    from maclayer.macrun import symbols

    for name in [*symbols.GLYPHS, *symbols.ALIASES, *symbols.NAMED.values(), "doc.badge.plus", "bell.slash",
                 "pause.circle.fill", "checkmark.circle.dotted", "exclamationmark.triangle.fill"]:
        assert symbols.known(name), name
    assert not symbols.known("no.such.symbol")

    def alpha(name, x, y, n=48):
        return symbols.picture(name, n)[(y * n + x) * 4 + 3]
    assert alpha("plus", 24, 24) == 255 and alpha("plus", 12, 12) == 0
    assert alpha("circle.fill", 24, 24) == 255 and alpha("circle", 24, 24) == 0
    assert alpha("minus.circle.fill", 24, 24) == 0 and alpha("minus.circle.fill", 24, 12) == 255    # cut out of the disc


def test_imported_constants_and_functions():
    """An import that a stub calls is a function; one only read is taken for a constant."""
    from maclayer.macrun.loader import load_macho
    from maclayer.macrun.runtime import _called_slots

    image = load_macho(str(Path(__file__).parent / "data" / "macrun" / "gui" / "guitest"))
    called = {i.symbol for i in image.imports if i.address in _called_slots(image)}
    assert {"_objc_msgSend", "_puts", "_CGContextDrawImage"} <= called
    assert not {"_NSFontAttributeName", "_OBJC_CLASS_$_NSView"} & called



def test_public_class_names():
    """Programs see a Swift class as Module.Class, unless it is nested in another type."""
    from maclayer.macrun.objc import public_name

    assert public_name("_TtC6Vienna10MainWindow") == "Vienna.MainWindow"
    assert public_name("_TtCC6Vienna5Outer5Inner") == "_TtCC6Vienna5Outer5Inner"
    assert public_name("NSWindow") == "NSWindow"


def test_locale_names():
    from maclayer.macrun.locale_names import identifier_name

    assert identifier_name("en") == "English"
    assert identifier_name("en_GB") == "English (United Kingdom)"
    assert identifier_name("zh-Hans") == "Chinese, Simplified"
    assert identifier_name("xx") == "xx"


def test_windows_clipboard_formats():
    from maclayer.macrun.gui import clipboard as c

    clip = c.html_clip("<b>\u00e9t\u00e9</b>")
    assert clip.startswith(b"Version:0.9") and c.html_fragment(clip) == "<b>\u00e9t\u00e9</b>"
    assert c.dropped_files(c.drop_files(["C:\\a b.txt", "D:\\c"])) == ["C:\\a b.txt", "D:\\c"]


def test_label_line_breaks():
    """Wrapping, and where a text that is too long loses letters (NSLineBreakMode)."""
    from maclayer.macrun.appkit_labels import nib_mode
    from maclayer.macrun.gui.draw import truncated, wrap

    class Ten:                                            # every letter is ten wide
        def text_width(self, text, font):
            return 10.0 * len(text)
    font = (13.0, False)
    assert wrap(Ten(), "one two three", font, 80.0) == ["one two", "three"]
    assert truncated(Ten(), "abcdefgh", font, 50.0) == "abcd…"
    assert truncated(Ten(), "abcdefgh", font, 50.0, 3) == "…efgh"
    assert truncated(Ten(), "abcdefgh", font, 50.0, 5) == "ab…gh"
    # flags of cells in real nibs: a caption, a description that wraps, an old one that does not
    assert nib_mode(0x04200001, 0x10000000) == (True, 0)
    assert nib_mode(0x04000040, 0x10000400) == (False, 2)
    assert nib_mode(0x04000000, 0x00400000) == (True, 0)


@pytest.mark.skipif(importlib.util.find_spec("kiwisolver") is None, reason="needs kiwisolver")
def test_layout_priorities_rank():
    """A higher priority wins over many points of a lower one, and required ones over all."""
    import kiwisolver as kiwi

    from maclayer.macrun.autolayout import STAY_NEAR, _strength

    solver, x = kiwi.Solver(), kiwi.Variable("x")
    solver.addConstraint((x == 0) | _strength(kiwi, 750.0))
    for _ in range(40):
        solver.addConstraint((x == 1000) | _strength(kiwi, 500.0))
    solver.updateVariables()
    assert x.value() == 0
    assert STAY_NEAR < _strength(kiwi, 1.0) < _strength(kiwi, 250.0) < _strength(kiwi, 251.0)
    assert _strength(kiwi, 1000.0) == "required"


def _defined(path) -> set:
    """The names a module's text gives: functions, classes, variables, what it imports."""
    import ast

    out = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            out.add(n.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            out |= {(a.asname or a.name).split(".")[0] for a in n.names}
    return out


def test_every_import_inside_the_package_exists():
    """Imports made inside functions fail only when that function runs: check them all."""
    import ast

    import maclayer.macrun as package
    import maclayer.macrun.libsystem  # noqa: F401 - all modules, in their order

    root, stale = Path(package.__file__).parent, []
    for f in sorted(root.rglob("*.py")):
        home = ["maclayer", "macrun", *f.parent.relative_to(root).parts]
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(n, ast.ImportFrom) or not n.level:
                continue
            name = ".".join(home[:len(home) - n.level + 1] + ([n.module] if n.module else []))
            if ".win32" in name:                          # only Windows can load it: what its text defines
                known = _defined(root.joinpath(*name.split(".")[2:]).with_suffix(".py"))
                stale += [f"{f.name}:{n.lineno} {name}.{a.name}" for a in n.names if a.name not in known]
                continue
            module = importlib.import_module(name)
            for a in n.names:
                if a.name != "win32" and not hasattr(module, a.name) and importlib.util.find_spec(f"{name}.{a.name}") is None:
                    stale.append(f"{f.name}:{n.lineno} {name}.{a.name}")
    assert not stale


def test_standard_paths():
    from maclayer.macrun.foundation_extras import standard_path

    home = "/Users/ada"
    assert standard_path("~/.config//x/", home) == "/Users/ada/.config/x"
    assert standard_path("~", home) == home and standard_path("~bob/x", home) == "~bob/x"
    assert standard_path("/a/./b/../c", home) == "/a/c" and standard_path("/../..", home) == "/"
    assert standard_path("a/../b", home) == "a/../b"       # relative: where ".." leads is not known
    assert standard_path("", home) == ""


def test_date_patterns_from_templates():
    from maclayer.macrun.foundation_time import pattern_from_template as p

    assert [p(t) for t in ("yMMMd", "MMMd", "MMMMEEEEd", "yMd", "MEd", "yMMMM", "d", "Ed", "yMMMEd")] == [
        "MMM d, y", "MMM d", "EEEE, MMMM d", "M/d/y", "E, M/d", "MMMM y", "d", "d E", "E, MMM d, y"]
    assert [p(t) for t in ("j", "jm", "jmm", "Hm", "hms", "ms", "jmz", "J")] == [
        "h a", "h:mm a", "h:mm a", "HH:mm", "h:mm:ss a", "mm:ss", "h:mm a z", "h"]
    assert p("yMMMdjm") == "MMM d, y, h:mm a" and p("") == ""


def test_trash_keeps_what_it_is_given(tmp_path):
    import os

    import pytest

    if os.name == "nt":
        pytest.skip("Windows has the Recycle Bin")
    from maclayer.macrun.trash import to_trash

    class R:
        class m:
            env = {"HOME": str(tmp_path)}
            map_path = staticmethod(lambda p: p)
    for n in range(3):
        (tmp_path / "a.txt").write_text(str(n))
        to_trash(R, str(tmp_path / "a.txt"))
    assert {p.name: p.read_text() for p in (tmp_path / ".Trash").iterdir()} == {"a.txt": "0", "a 2.txt": "1", "a 3.txt": "2"}
    with pytest.raises(OSError):
        to_trash(R, str(tmp_path / "a.txt"))


def test_file_icons():
    from maclayer.macrun import file_icons

    for draw in (file_icons.folder, file_icons.page, file_icons.program, file_icons.command, file_icons.drive):
        w, h, pixels = draw()
        assert (w, h, len(pixels)) == (256, 256, 256 * 256 * 4)
        assert pixels[3] == 0 and pixels[4 * (128 * 256 + 128) + 3] == 255          # clear corners, solid middle


def test_encoding_what_fits():
    from maclayer.macrun.corefoundation import _sub16, encoded

    assert encoded("abc", "utf-8", 0, None) == (b"abc", 3) and encoded("", "utf-8", 0, 0) == (b"", 0)
    assert encoded("a\u00e9\U0001f600", "utf-8", 0, None) == ("a\u00e9\U0001f600".encode(), 4)
    assert encoded("a\u00e9b", "utf-8", 0, 2) == (b"a", 1)  # never half a character
    assert encoded("a\u00e9b", "ascii", 0, None) == (b"a", 1) and encoded("a\u00e9b", "ascii", ord("?"), None) == (b"a?b", 3)
    assert _sub16("abcdef", 2, 3) == "cde" and _sub16("a\U0001f600b", 3, 1) == "b"


def test_the_machine_has_what_is_called():
    """R.m.something() fails only when that line runs: look at all of them."""
    import re

    import maclayer.macrun as package
    from maclayer.macrun.runtime import Machine

    root = Path(package.__file__).parent
    from maclayer.macrun.x86_64 import MachineX86

    have = set(dir(Machine)) | set(dir(MachineX86)) | {"signals", "carbon"}        # (these two are made when first needed)
    text = (root / "runtime.py").read_text("utf-8")
    have |= set(re.findall(r"self\.(\w+)(?:: [^=\n]+)? = ", text)) | set(re.findall(r"self\.(\w+), self\.\w+ = ", text))
    called = {(m.group(1), f.name) for f in root.rglob("*.py") for m in re.finditer(r"\b[RL]\.m\.(\w+)", f.read_text("utf-8"))}
    assert not sorted(c for c in called if c[0] not in have)


def test_typed_streams():
    """What NSArchiver wrote; the first two from a real program's preferences, in either byte order."""
    from maclayer.macrun.typedstream import is_typedstream, read, split_types

    little = (b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x07NSColor\x00\x84\x84\x08NSObject\x00\x85\x84\x01c\x01"
              b"\x84\x04ffff\x83@p|?\x83Rn|?\x83jo|?\x01\x86")
    big = (b"\x04\x0btypedstream\x81\x03\xe8\x84\x01@\x84\x84\x84\x07NSColor\x00\x84\x84\x08NSObject\x00\x85\x84\x01c\x01"
           b"\x84\x04ffff\x01\x01\x01\x83>\x99\x99\x9a\x86")
    a, b = read(little)[0], read(big)[0]
    assert a.classes == [("NSColor", 0), ("NSObject", 0)] and [round(v, 3) for v in a.values()] == [1, 0.986, 0.986, 0.986, 1.0]
    assert [round(v, 3) for v in b.values()] == [1, 1.0, 1.0, 1.0, 0.3]
    # an array with the same string twice: the second one, its class and its type are references
    array = (b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x07NSArray\x00\x84\x84\x08NSObject\x00\x85\x84\x01i\x03\x92"
             b"\x84\x84\x84\x08NSString\x01\x94\x84\x01+\x02hi\x86\x92\x95\x92\x84\x96\x97\x03you\x86\x86")
    items = read(array)[0].values()
    assert items[0] == 3 and items[1] is items[2]
    assert [i.values()[0] for i in items[1:]] == [b"hi", b"hi", b"you"] and items[3].classes[1][0] == "NSObject"
    assert split_types("ffi[4c]{p=f@}@") == ["f", "f", "i", "[4c]", "{p=f@}", "@"]
    assert is_typedstream(little) and not is_typedstream(b"bplist00")
    for cut in (5, 20, 40, len(little) - 1):
        try:
            read(little[:cut])
        except ValueError:
            continue
        raise AssertionError(cut)

"""The rest of NSString: comparison options, folding, padding, line, paragraph and character ranges,
normalization, locale-aware case and transforms; NSLocale's identifier tools; NSData searches."""

from __future__ import annotations

import locale as _pylocale
import re
import unicodedata
from typing import Iterator, List, Tuple

from .foundation import decode_bytes, from_python, new_array, new_string, ns_format, py_str
from .foundation_collections import _cls_new, _new
from .foundation_extras import _set_error, data_bytes, new_url, url_text
from .foundation_misc import _folded, _py_index, find_text, utf16_offsets
from .objc import Runtime, call_block

NOT_FOUND = 0x7FFFFFFFFFFFFFFF
MASK = 0xFFFFFFFFFFFFFFFF
CASE, BACKWARDS, NUMERIC, DIACRITIC, FORCED = 1, 4, 64, 128, 512


def _ret_range(R: Runtime, location: int, length: int) -> None:
    R.ret(location)
    R.m.set_x(1, length)


def _arg_text(R: Runtime, i: int) -> str:
    return py_str(R, R.x(i)) if R.x(i) else ""


# ======================================================================= comparing

def compare_text(a: str, b: str, opts: int) -> int:
    """NSComparisonResult for two strings under NSStringCompareOptions."""
    fa, fb = _folded(a, opts)[0], _folded(b, opts)[0]
    if opts & NUMERIC:                       # runs of digits compare by value: "file9" < "file10"
        ka = [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.findall(r"[0-9]+|[^0-9]", fa)]
        kb = [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.findall(r"[0-9]+|[^0-9]", fb)]
    else:
        ka, kb = fa, fb
    if ka != kb:
        return -1 if ka < kb else 1
    if opts & FORCED and a != b:
        return -1 if a < b else 1
    return 0


@_new("NSString", "compare:options:", "compare:options:range:", "compare:options:range:locale:")
def _compare_options(R, obj, sel):
    a, b, opts = py_str(R, obj), _arg_text(R, 2), R.x(3)
    if "range:" in sel:
        off = utf16_offsets(a)
        a = a[_py_index(off, R.x(4)):_py_index(off, R.x(4) + R.x(5))]
    R.ret(compare_text(a, b, opts) & MASK)


@_new("NSString", "localizedStandardCompare:")
def _standard_compare(R, obj, sel):          # the Finder's order
    R.ret(compare_text(py_str(R, obj), _arg_text(R, 2), CASE | DIACRITIC | NUMERIC | FORCED) & MASK)


@_new("NSString", "localizedStandardContainsString:", "localizedStandardRangeOfString:")
def _standard_find(R, obj, sel):
    text = py_str(R, obj)
    hit = find_text(text, _arg_text(R, 2), CASE | DIACRITIC)
    if "Contains" in sel:
        return R.ret(1 if hit else 0)
    off = utf16_offsets(text)
    _ret_range(R, off[hit[0]], off[hit[1]] - off[hit[0]]) if hit else _ret_range(R, NOT_FOUND, 0)


@_new("NSString", "commonPrefixWithString:options:")
def _common_prefix(R, obj, sel):
    a, b, opts = py_str(R, obj), _arg_text(R, 2), R.x(3)
    n = 0
    while n < min(len(a), len(b)) and _folded(a[n], opts)[0] == _folded(b[n], opts)[0]:
        n += 1
    R.ret(new_string(R, a[:n]))


# ======================================================================= making strings

@_new("NSString", "stringByPaddingToLength:withString:startingAtIndex:")
def _padding(R, obj, sel):
    units = py_str(R, obj).encode("utf-16-le", "surrogatepass")
    n, pad, start = R.x(2) * 2, _arg_text(R, 3).encode("utf-16-le", "surrogatepass"), R.x(4) * 2
    if len(units) < n and pad:
        need = n - len(units)
        units += (pad[start:] + pad * (need // len(pad) + 1))[:need]
    R.ret(new_string(R, units[:n].decode("utf-16-le", "surrogatepass")))


@_new("NSString", "stringByReplacingCharactersInRange:withString:")
def _replace_range(R, obj, sel):
    text = py_str(R, obj)
    off = utf16_offsets(text)
    lo, hi = _py_index(off, R.x(2)), _py_index(off, R.x(2) + R.x(3))
    R.ret(new_string(R, text[:lo] + _arg_text(R, 4) + text[hi:]))


@_new("NSString", "stringByFoldingWithOptions:locale:")
def _folding(R, obj, sel):
    text, opts = py_str(R, obj), R.x(2)
    out = _folded(text, opts & DIACRITIC)[0]
    if opts & CASE:
        out = out.lower()
    if opts & 256:                           # NSWidthInsensitiveSearch
        out = unicodedata.normalize("NFKC", out)
    R.ret(new_string(R, out))


for _sel, _form in (("decomposedStringWithCanonicalMapping", "NFD"), ("precomposedStringWithCanonicalMapping", "NFC"),
                    ("decomposedStringWithCompatibilityMapping", "NFKD"),
                    ("precomposedStringWithCompatibilityMapping", "NFKC")):
    _new("NSString", _sel)(lambda R, obj, sel, form=_form: R.ret(
        new_string(R, unicodedata.normalize(form, py_str(R, obj)))))


@_new("NSString", "uppercaseStringWithLocale:", "lowercaseStringWithLocale:", "capitalizedStringWithLocale:",
      "localizedUppercaseString", "localizedLowercaseString", "localizedCapitalizedString")
def _locale_case(R, obj, sel):
    kind = "uppercase" if "pper" in sel else "lowercase" if "ower" in sel else "capitalized"
    R.ret(R.send(obj, kind + "String"))


@_new("NSString", "stringByApplyingTransform:reverse:")
def _transform(R, obj, sel):
    text, name, back = py_str(R, obj), _arg_text(R, 2), bool(R.x(3) & 0xFF)
    kind = name.replace("kCFStringTransform", "").replace("NSStringTransform", "")
    if kind in ("StripDiacritics", "StripCombiningMarks", "Any-Latin; Latin-ASCII", "ToLatin", "Latin-ASCII", "Any-Latin"):
        # (other scripts stay as they are: their romanization needs tables maclayer does not have)
        return R.ret(new_string(R, _folded(text, DIACRITIC)[0]))
    if kind == "FullwidthToHalfwidth" or kind == "FullwidthHalfwidth":
        if not back:
            return R.ret(new_string(R, unicodedata.normalize("NFKC", text)))
        return R.ret(new_string(R, "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else "\u3000" if c == " " else c
                                           for c in text)))
    if kind in ("ToXMLHex", "Any-Hex/XML"):
        import html

        return R.ret(new_string(R, html.unescape(text) if back else "".join(
            c if ord(c) < 128 else f"&#x{ord(c):X};" for c in text)))
    R.ret(0)                                 # a transform maclayer doesn't have: nil, as for an unknown one


@_new("NSString", "initWithFormat:locale:arguments:")
def _init_format_locale(R, obj, sel):
    R.state[obj] = ns_format(R, _arg_text(R, 2), R.x(4))
    R.ret(obj)


@_new("NSString", "initWithFormat:locale:")
def _init_format_locale_va(R, obj, sel):
    R.state[obj] = ns_format(R, _arg_text(R, 2), R.m.sp)
    R.ret(obj)


@_new("NSString", "stringByReplacingPercentEscapesUsingEncoding:")
def _unescape(R, obj, sel):
    from urllib.parse import unquote_to_bytes
    text = decode_bytes(unquote_to_bytes(py_str(R, obj)), R.x(2))
    R.ret(new_string(R, text) if text is not None else 0)


@_new("NSString", "stringByAddingPercentEscapesUsingEncoding:")
def _escape(R, obj, sel):
    from urllib.parse import quote
    R.ret(new_string(R, quote(py_str(R, obj), safe="!$&'()*+,-./:;=?@_~#")))


@_new("NSString", "canBeConvertedToEncoding:")
def _can_convert(R, obj, sel):
    from . import encodings
    try:
        py_str(R, obj).encode(encodings.codec_for_ns(R.x(2)) or "ascii")
        R.ret(1)
    except (UnicodeEncodeError, LookupError):
        R.ret(0)


@_new("NSString", "maximumLengthOfBytesUsingEncoding:")
def _max_bytes(R, obj, sel):
    from . import encodings
    codec = encodings.codec_for_ns(R.x(2)) or ""
    per = 3 if codec == "utf-8" else 2 if codec.startswith("utf-16") else 4 if codec.startswith("utf-32") else \
        2 if codec.startswith(("shift", "euc", "big5", "gb", "cp93", "cp94", "cp95")) else 1
    R.ret(per * utf16_offsets(py_str(R, obj))[-1])


def _sniff(raw: bytes) -> Tuple[str, int]:
    """(text, NSStringEncoding) of a file's bytes: byte-order mark, UTF-8, else Mac OS Roman."""
    for bom, codec, ns in ((b"\xef\xbb\xbf", "utf-8", 4), (b"\xff\xfe\0\0", "utf-32-le", 0x9C000100),
                           (b"\xff\xfe", "utf-16-le", 10), (b"\xfe\xff", "utf-16-be", 10)):
        if raw.startswith(bom):
            return raw[len(bom):].decode(codec, "replace"), ns
    try:
        return raw.decode("utf-8"), 4
    except UnicodeDecodeError:
        return raw.decode("mac_roman"), 30


@_new("NSString", "initWithContentsOfFile:usedEncoding:error:", "initWithContentsOfURL:usedEncoding:error:")
def _init_file_sniff(R, obj, sel):
    from .foundation_extras import _host, url_path
    path = url_path(R, R.x(2)) if "URL" in sel else _arg_text(R, 2)
    try:
        with open(_host(R, path), "rb") as f:
            R.state[obj], ns = _sniff(f.read())
    except OSError:
        _set_error(R, R.x(4), f"The file \u201c{path.rsplit('/', 1)[-1]}\u201d couldn\u2019t be opened.", 260)
        return R.ret(0)
    if R.x(3):
        R.m.put_u64(R.x(3), ns)
    R.ret(obj)


# ======================================================================= lines, paragraphs, characters

_LINE_END = re.compile("\r\n|[\n\r\x0b\x0c\x85\u2028\u2029]")
_PARAGRAPH_END = re.compile("\r\n|[\n\r\u2029]")


def _spans(text: str, ends) -> List[Tuple[int, int, int]]:
    """(start, contents end, end) of each line or paragraph."""
    out, start = [], 0
    for m in ends.finditer(text):
        out.append((start, m.start(), m.end()))
        start = m.end()
    if start < len(text) or not out:
        out.append((start, len(text), len(text)))
    return out


def _covering(text: str, lo: int, hi: int, ends) -> Tuple[int, int, int]:
    """(start, end, contents end) of the lines a range touches, as getLineStart:end:contentsEnd:forRange:."""
    spans = _spans(text, ends)
    if lo == len(text) and _LINE_END.search(text[-1:]):
        return lo, lo, lo                    # the empty line after a final newline
    first = next(s for s in reversed(spans) if s[0] <= lo)
    last = first
    for s in spans:
        if s[0] < hi and s[0] >= first[0]:
            last = s
    return first[0], last[2], last[1]


@_new("NSString", "getLineStart:end:contentsEnd:forRange:", "getParagraphStart:end:contentsEnd:forRange:")
def _get_line(R, obj, sel):
    text = py_str(R, obj)
    off = utf16_offsets(text)
    lo, hi = _py_index(off, R.x(5)), _py_index(off, R.x(5) + R.x(6))
    for reg, i in zip((2, 3, 4), _covering(text, lo, hi, _LINE_END if "Line" in sel else _PARAGRAPH_END)):
        if R.x(reg):
            R.m.put_u64(R.x(reg), off[i])


@_new("NSString", "lineRangeForRange:", "paragraphRangeForRange:")
def _line_range(R, obj, sel):
    text = py_str(R, obj)
    off = utf16_offsets(text)
    lo, hi = _py_index(off, R.x(2)), _py_index(off, R.x(2) + R.x(3))
    start, end, _ = _covering(text, lo, hi, _LINE_END if "line" in sel else _PARAGRAPH_END)
    _ret_range(R, off[start], off[end] - off[start])


def clusters(text: str) -> Iterator[Tuple[int, int]]:
    """Composed character sequences: a base with its marks, joined emoji, flags, CR LF."""
    i, n = 0, len(text)
    while i < n:
        j = i + 1
        if text[i] == "\r" and text[j:j + 1] == "\n":
            j += 1
        elif "\U0001F1E6" <= text[i] <= "\U0001F1FF" and "\U0001F1E6" <= text[j:j + 1] <= "\U0001F1FF":
            j += 1
        else:
            while j < n and (unicodedata.category(text[j]) in ("Mn", "Me", "Mc") or text[j] == "\u200d"
                             or text[j - 1] == "\u200d" or "\U0001F3FB" <= text[j] <= "\U0001F3FF"):
                j += 1
        yield i, j
        i = j


@_new("NSString", "rangeOfComposedCharacterSequenceAtIndex:", "rangeOfComposedCharacterSequencesForRange:")
def _composed(R, obj, sel):
    text = py_str(R, obj)
    off = utf16_offsets(text)
    lo16 = R.x(2)
    hi16 = lo16 + (max(R.x(3), 1) if sel.endswith("ForRange:") else 1)
    hit = [(off[a], off[b]) for a, b in clusters(text) if off[a] < hi16 and off[b] > lo16]
    _ret_range(R, hit[0][0], hit[-1][1] - hit[0][0]) if hit else _ret_range(R, lo16, 0)


def _stop_cell(R: Runtime) -> int:
    cell = R.m.libc.malloc_(8)
    R.m.put_u64(cell, 0)
    return cell


@_new("NSString", "enumerateLinesUsingBlock:")
def _enumerate_lines(R, obj, sel):
    text, block, stop = py_str(R, obj), R.x(2), _stop_cell(R)
    for start, end, _ in _spans(text, _LINE_END) if text else ():
        call_block(R, block, new_string(R, text[start:end]), stop)
        if R.m.u64(stop) & 0xFF:
            break


@_new("NSString", "enumerateSubstringsInRange:options:usingBlock:")
def _enumerate_substrings(R, obj, sel):
    text = py_str(R, obj)
    off = utf16_offsets(text)
    lo, hi, opts, block = _py_index(off, R.x(2)), _py_index(off, R.x(2) + R.x(3)), R.x(4), R.x(5)
    part, kind = text[lo:hi], opts & 0xFF
    if kind in (0, 1):
        spans = _spans(part, _LINE_END if kind == 0 else _PARAGRAPH_END) if part else []
    elif kind in (3, 4):
        found = [m.span() for m in re.finditer(r"\w+(?:['\u2019.]\w+)*" if kind == 3 else r"\S[^.!?]*(?:[.!?]+|$)", part)]
        # each word's enclosing range runs up to the next word (the first also takes what precedes it)
        spans = [(a, b, found[i + 1][0] if i + 1 < len(found) else len(part)) for i, (a, b) in enumerate(found)]
    else:
        spans = [(a, b, b) for a, b in clusters(part)]
    stop = _stop_cell(R)
    for a, b, end in reversed(spans) if opts & 256 else spans:
        a, b, end = a + lo, b + lo, end + lo
        call_block(R, block, 0 if opts & 512 else new_string(R, text[a:b]), off[a], off[b] - off[a], off[a],
                   off[end] - off[a], stop)
        if R.m.u64(stop) & 0xFF:
            break


# ======================================================================= NSLocale's identifiers

_LANGUAGES = ("ar bg ca cs da de el en es et fa fi fr he hi hr hu id is it ja ko lt lv ms nb nl nn no pl pt ro ru "
              "sk sl sq sr sv sw ta te th tr uk ur vi zh").split()
_COUNTRIES = ("AE AR AT AU BE BG BR CA CH CL CN CO CZ DE DK EE EG ES FI FR GB GR HK HR HU ID IE IL IN IS IT JP KE "
              "KR LT LV MA MX MY NG NL NO NZ PE PH PK PL PT RO RS RU SA SE SG SI SK TH TR TW UA US VN ZA").split()
_CURRENCIES = ("AED ARS AUD BGN BRL CAD CHF CLP CNY COP CZK DKK EGP EUR GBP HKD HUF IDR ILS INR ISK JPY KES KRW "
               "MAD MXN MYR NGN NOK NZD PEN PHP PKR PLN RON RSD RUB SAR SEK SGD THB TRY TWD UAH USD VND ZAR").split()


@_cls_new("NSLocale", "ISOLanguageCodes", "ISOCountryCodes", "ISOCurrencyCodes", "commonISOCurrencyCodes",
          "availableLocaleIdentifiers")
def _locale_lists(R, cls, sel):
    vals = {"ISOLanguageCodes": _LANGUAGES, "ISOCountryCodes": _COUNTRIES}.get(
        sel, sorted({k.split(".")[0] for k in _pylocale.locale_alias.values() if "_" in k and "@" not in k
                     and k != "C"}) if sel.startswith("avail") else _CURRENCIES)
    R.ret(new_array(R, [new_string(R, v) for v in vals]))


@_cls_new("NSLocale", "componentsFromLocaleIdentifier:")
def _locale_components(R, cls, sel):
    out = {}
    for i, p in enumerate(re.split("[-_]", _arg_text(R, 2).split("@")[0])):
        out["kCFLocaleLanguageCodeKey" if i == 0 else "kCFLocaleScriptCodeKey" if len(p) == 4 else
            "kCFLocaleCountryCodeKey"] = p
    R.ret(from_python(R, out))


@_cls_new("NSLocale", "localeIdentifierFromComponents:")
def _locale_from_components(R, cls, sel):
    from .foundation import to_python
    d = to_python(R, R.x(2)) or {}
    R.ret(new_string(R, "_".join(d[k] for k in ("kCFLocaleLanguageCodeKey", "kCFLocaleScriptCodeKey",
                                                "kCFLocaleCountryCodeKey") if d.get(k))))


@_cls_new("NSLocale", "canonicalLocaleIdentifierFromString:", "canonicalLanguageIdentifierFromString:")
def _locale_canonical(R, cls, sel):
    sep = "_" if "Locale" in sel else "-"
    parts = re.split("[-_]", _arg_text(R, 2))
    R.ret(new_string(R, sep.join([parts[0].lower()] + [p.title() if len(p) == 4 else p.upper() for p in parts[1:]])))


@_cls_new("NSLocale", "characterDirectionForLanguage:", "lineDirectionForLanguage:")
def _locale_direction(R, cls, sel):
    rtl = re.split("[-_]", _arg_text(R, 2))[0] in ("ar", "he", "iw", "fa", "ur", "yi", "ps", "dv")
    R.ret(3 if sel.startswith("line") else 2 if rtl else 1)


@_cls_new("NSLocale", "localeIdentifierFromWindowsLocaleCode:")
def _locale_from_windows(R, cls, sel):
    v = _pylocale.windows_locale.get(R.x(2) & 0xFFFFFFFF)
    R.ret(new_string(R, v) if v else 0)


@_cls_new("NSLocale", "windowsLocaleCodeFromLocaleIdentifier:")
def _locale_to_windows(R, cls, sel):
    want = _arg_text(R, 2).replace("-", "_")
    R.ret(next((k for k, v in _pylocale.windows_locale.items() if v == want), 0))


# ======================================================================= NSURL, NSData, NSCharacterSet

@_new("NSURL", "baseURL")
def _url_base(R, obj, sel):
    R.ret(0)                                 # URLs are kept absolute here


@_new("NSURL", "initFileURLWithPath:relativeToURL:", "initFileURLWithPath:isDirectory:relativeToURL:")
def _url_file_relative(R, obj, sel):
    path, base = _arg_text(R, 2), R.x(4) if "isDirectory" in sel else R.x(3)
    if not path.startswith("/") and base:
        from .foundation_extras import url_path
        root = url_path(R, base)
        path = (root if root.endswith("/") else root.rsplit("/", 1)[0] + "/") + path
    is_dir = bool(R.x(3) & 0xFF) if "isDirectory" in sel else path.endswith("/")
    made = R.send(R.host("NSURL").addr, "fileURLWithPath:isDirectory:", new_string(R, path), int(is_dir))
    R.ret(new_url(R, url_text(R, made)))


@_new("NSData", "rangeOfData:options:range:")
def _data_range(R, obj, sel):
    data, want, opts, loc, n = data_bytes(R, obj), data_bytes(R, R.x(2)), R.x(3), R.x(4), R.x(5)
    end = min(len(data), loc + n)
    if not want:
        i = -1
    elif opts & 2:                           # NSDataSearchAnchored
        i = end - len(want) if opts & 1 else loc
        i = i if i >= loc and data[i:i + len(want)] == want and i + len(want) <= end else -1
    else:
        i = data.rfind(want, loc, end) if opts & 1 else data.find(want, loc, end)
    _ret_range(R, i, len(want)) if i >= 0 else _ret_range(R, NOT_FOUND, 0)


@_new("NSData", "_isCompact")
def _data_compact(R, obj, sel):
    R.ret(1)


@_new("NSData", "_providesConcreteBacking")
def _data_backing(R, obj, sel):
    R.ret(0)


@_cls_new("NSCharacterSet", "decomposableCharacterSet")
def _decomposable(R, cls, sel):
    from .foundation_extras import new_charset
    R.ret(new_charset(R, lambda c: unicodedata.normalize("NFD", c) != c))



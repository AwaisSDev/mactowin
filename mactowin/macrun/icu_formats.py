"""The part of ICU that Swift's Foundation formats with: dates, spans of time, numbers, units, lists, and the parts of a
locale's name. The words are English; the separators of numbers and the 12 or 24 hours follow the locale."""

from __future__ import annotations

import datetime as dt
import decimal
import re
import struct
from typing import Dict, List, Optional, Tuple

from .icu import OVERFLOW, _status, raw, units
from .libsystem import libc

FAIL = 16                                                  # U_UNSUPPORTED_ERROR
WARNING_DEFAULT = -127                                     # U_USING_DEFAULT_WARNING
Field = Tuple[int, int, int]                               # which, where it begins and ends


# ======================================================================= handles, texts

def keep(L, thing) -> int:
    """A pointer that stands for a Python object."""
    at = L.malloc_(16)
    L.m.objc.data_cells.setdefault("icu", {})[at] = thing
    return at


def held(L, i: int):
    return L.m.objc.data_cells.setdefault("icu", {}).get(L.arg(i))


def _s(L, i: int) -> str:
    return L.s(i).decode("utf-8", "replace") if L.arg(i) else ""


def drop(L, i: int = 0) -> None:
    if L.m.objc.data_cells.setdefault("icu", {}).pop(L.arg(i), None) is not None:
        L.free_(L.arg(i))


def text_out(L, text: str, at: int, room: int, status: int, wide: bool = True) -> None:
    """The length, and the text as far as it fits (ICU's preflighting)."""
    data = raw(text) if wide else text.encode()
    n, size = (len(data) // 2, 2) if wide else (len(data), 1)
    room = room if room < 1 << 31 else 0
    if at and n <= room:
        L.m.write(at, data + (b"\0" * size if n < room else b""))
    if n > room:
        _status(L, status, OVERFLOW)
    L.ret(n)


def static(L, text: str) -> int:
    """A C string that stays."""
    known = L.m.objc.data_cells.setdefault("icu strings", {})
    if text not in known:
        known[text] = L.new_cstr(text.encode())
    return known[text]


def signed(value: int, bits: int = 32) -> int:
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def wide_arg(L, i: int, n: int) -> str:
    return units(L, L.arg(i), signed(L.arg(n))) if L.arg(i) else ""


# ======================================================================= locales

def parts(name: str) -> Dict[str, object]:
    """language, script, region, variant and the keywords of en_US@calendar=gregorian or en-US-u-ca-gregory."""
    base, _, words = name.partition("@")
    base = base.split(".")[0].replace("-", "_")
    out: Dict[str, object] = {"language": "", "script": "", "region": "", "variant": ""}
    keywords: Dict[str, str] = {}
    pieces = base.split("_")
    if "u" in [p.lower() for p in pieces[1:]]:             # (a Unicode extension)
        at = [p.lower() for p in pieces].index("u", 1)
        extension, pieces, key = pieces[at + 1:], pieces[:at], ""
        for p in extension:
            if len(p) == 2:
                key = p.lower()
                keywords[LEGACY.get(key, key)] = "yes"
            elif key:
                k = LEGACY.get(key, key)
                keywords[k] = p if keywords[k] == "yes" else f"{keywords[k]}-{p}"
        if keywords.get("calendar"):
            keywords["calendar"] = {"gregory": "gregorian", "islamicc": "islamic-civil"}.get(keywords["calendar"], keywords["calendar"])
    out["language"] = pieces[0].lower() if pieces and pieces[0].lower() != "root" else ""
    rest = pieces[1:]
    if rest and len(rest[0]) == 4 and rest[0].isalpha():
        out["script"] = rest.pop(0).title()
    if rest and (len(rest[0]) == 2 and rest[0].isalpha() or len(rest[0]) == 3 and rest[0].isdigit()):
        out["region"] = rest.pop(0).upper()
    out["variant"] = "_".join(p for p in rest if p).upper()
    for word in words.split(";"):
        key, eq, value = word.partition("=")
        if eq:
            keywords[LEGACY.get(key.strip().lower(), key.strip().lower())] = value.strip()
    out["keywords"] = keywords
    return out


LEGACY = {"ca": "calendar", "co": "collation", "cu": "currency", "nu": "numbers", "hc": "hours", "ms": "measure", "tz": "timezone",
          "ks": "colstrength", "kn": "colnumeric", "kf": "colcasefirst"}


def join(p: Dict[str, object], separator: str = "_") -> str:
    name = separator.join(str(p[k]) for k in ("language", "script", "region") if p[k])
    if p["variant"]:
        name += ("__" if separator == "_" and not p["region"] else separator) + str(p["variant"])
    return name


def canonical(name: str) -> str:
    p = parts(name)
    words = ";".join(f"{k}={v}" for k, v in sorted(p["keywords"].items()))                     # type: ignore[attr-defined]
    return join(p) + (f"@{words}" if words else "")


LIKELY = {n: tuple(v.split()) for n, v in {
    "en": "Latn US", "de": "Latn DE", "fr": "Latn FR", "es": "Latn ES", "it": "Latn IT", "pt": "Latn BR", "nl": "Latn NL", "sv": "Latn SE", "da": "Latn DK",
    "nb": "Latn NO", "no": "Latn NO", "nn": "Latn NO", "fi": "Latn FI", "is": "Latn IS", "pl": "Latn PL", "cs": "Latn CZ", "sk": "Latn SK", "sl": "Latn SI",
    "hr": "Latn HR", "hu": "Latn HU", "ro": "Latn RO", "tr": "Latn TR", "et": "Latn EE", "lv": "Latn LV", "lt": "Latn LT", "ca": "Latn ES", "eu": "Latn ES",
    "gl": "Latn ES", "ga": "Latn IE", "cy": "Latn GB", "sq": "Latn AL", "id": "Latn ID", "ms": "Latn MY", "vi": "Latn VN", "sw": "Latn TZ", "af": "Latn ZA",
    "fil": "Latn PH", "ru": "Cyrl RU", "uk": "Cyrl UA", "be": "Cyrl BY", "bg": "Cyrl BG", "sr": "Cyrl RS", "mk": "Cyrl MK", "kk": "Cyrl KZ", "el": "Grek GR",
    "he": "Hebr IL", "ar": "Arab EG", "fa": "Arab IR", "ur": "Arab PK", "hi": "Deva IN", "mr": "Deva IN", "ne": "Deva NP", "bn": "Beng BD", "ta": "Taml IN",
    "te": "Telu IN", "kn": "Knda IN", "ml": "Mlym IN", "gu": "Gujr IN", "pa": "Guru IN", "th": "Thai TH", "lo": "Laoo LA", "km": "Khmr KH", "my": "Mymr MM",
    "ka": "Geor GE", "hy": "Armn AM", "am": "Ethi ET", "ja": "Jpan JP", "ko": "Kore KR", "zh": "Hans CN", "yue": "Hant HK", "yi": "Hebr UA"}.items()}
SCRIPT_OF_REGION = {("zh", "TW"): "Hant", ("zh", "HK"): "Hant", ("zh", "MO"): "Hant", ("pa", "PK"): "Arab", ("uz", "AF"): "Arab"}
REGION_OF_SCRIPT = {("zh", "Hant"): "TW", ("pa", "Arab"): "PK", ("sr", "Latn"): "RS"}
RIGHT_TO_LEFT = {"Arab", "Hebr", "Syrc", "Thaa", "Nkoo", "Adlm", "Rohg"}


def likely(name: str) -> Dict[str, object]:
    p = parts(name)
    lang = str(p["language"]) or "en"
    if lang == "und":
        lang = next((k for k, v in LIKELY.items() if v[1] == p["region"]), "en")
    script, region = LIKELY.get(lang, ("Latn", ""))
    known = SCRIPT_OF_REGION.get((lang, str(p["region"])))
    region = REGION_OF_SCRIPT.get((lang, str(p["script"])), region)
    p.update(language=lang, script=p["script"] or known or script, region=p["region"] or region)
    return p


def minimized(name: str) -> str:
    whole = likely(name)
    p = parts(name)
    for keep_ in ((), ("region",), ("script",)):
        short = {"language": whole["language"], "script": whole["script"] if "script" in keep_ else "",
                 "region": whole["region"] if "region" in keep_ else "", "variant": "", "keywords": {}}
        full = likely(join(short))
        if (full["script"], full["region"]) == (whole["script"], whole["region"]):
            return join({**short, "variant": p["variant"]})
    return join(whole)


def _name_call(names, make):
    @libc(*names)
    def call(L):
        value = make(_s(L, 0))
        text_out(L, value, L.arg(1), L.arg(2), 3, False)
    return call


_name_call(("uloc_getLanguage",), lambda n: parts(n)["language"])
_name_call(("uloc_getScript",), lambda n: parts(n)["script"])
_name_call(("uloc_getCountry",), lambda n: parts(n)["region"])
_name_call(("uloc_getVariant",), lambda n: parts(n)["variant"])
_name_call(("uloc_canonicalize", "uloc_getName", "ualoc_canonicalForm"), canonical)
_name_call(("uloc_getBaseName",), lambda n: join(parts(n)))
_name_call(("uloc_addLikelySubtags",), lambda n: join(likely(n)))
_name_call(("uloc_minimizeSubtags",), minimized)


@libc("ualoc_getAppleParent")
def _parent(L):
    p = parts(_s(L, 0))
    for k in ("variant", "region", "script", "language"):
        if p[k]:
            p[k] = ""
            break
    p["keywords"] = {}
    text_out(L, join(p) or "root", L.arg(1), L.arg(2), 3, False)


@libc("uloc_toLanguageTag")
def _tag(L):
    p = parts(_s(L, 0))
    back = {v: k for k, v in LEGACY.items()}
    words = [f"{back.get(k, k)}-{ {'gregorian': 'gregory'}.get(v, v) }" for k, v in sorted(p["keywords"].items()) if len(back.get(k, k)) == 2]
    text = (join(p, "-") or "und") + ("-u-" + "-".join(words) if words else "")
    text_out(L, text, L.arg(1), L.arg(2), 4, False)


@libc("uloc_getKeywordValue")
def _keyword(L):
    key = _s(L, 1).lower()
    text_out(L, parts(_s(L, 0))["keywords"].get(LEGACY.get(key, key), ""), L.arg(2), L.arg(3), 4, False)


@libc("uloc_setKeywordValue")
def _set_keyword(L):
    p, key = parts(_s(L, 2)), _s(L, 0).lower()
    words: Dict[str, str] = p["keywords"]                                                       # type: ignore[assignment]
    words.pop(LEGACY.get(key, key), None)
    if L.arg(1) and _s(L, 1):
        words[LEGACY.get(key, key)] = _s(L, 1)
    said = ";".join(f"{k}={v}" for k, v in sorted(words.items()))
    text_out(L, join(p) + (f"@{said}" if said else ""), L.arg(2), L.arg(3), 4, False)


@libc("uloc_toLegacyKey")
def _legacy(L):
    L.ret(static(L, LEGACY.get(_s(L, 0).lower(), _s(L, 0).lower())))


@libc("uloc_getCharacterOrientation")
def _orientation(L):
    L.ret(1 if likely(_s(L, 0))["script"] in RIGHT_TO_LEFT else 0)


@libc("uloc_getLineOrientation")
def _lines(L):
    L.ret(2)


ISO3 = {"en": "eng", "de": "deu", "fr": "fra", "es": "spa", "it": "ita", "pt": "por", "nl": "nld", "sv": "swe", "da": "dan", "nb": "nob", "no": "nor", "fi": "fin",
        "pl": "pol", "cs": "ces", "sk": "slk", "hu": "hun", "ro": "ron", "tr": "tur", "ru": "rus", "uk": "ukr", "bg": "bul", "el": "ell", "he": "heb", "ar": "ara",
        "fa": "fas", "hi": "hin", "th": "tha", "ja": "jpn", "ko": "kor", "zh": "zho", "vi": "vie", "id": "ind", "ms": "msa", "ca": "cat", "hr": "hrv", "sr": "srp"}


@libc("uloc_getISO3Language")
def _iso3(L):
    lang = str(parts(_s(L, 0))["language"])
    L.ret(static(L, ISO3.get(lang, lang if len(lang) == 3 else "")))


def _c_list(L, values) -> int:
    known = L.m.objc.data_cells.setdefault("icu lists", {})
    key = tuple(values)
    if key not in known:
        cells = [static(L, v) for v in values] + [0]
        known[key] = L.malloc_(8 * len(cells))
        L.m.write(known[key], struct.pack(f"<{len(cells)}Q", *cells))
    return known[key]


@libc("uloc_getISOLanguages", "uloc_getISOCountries")
def _iso_lists(L):
    from .foundation_strings import _COUNTRIES, _LANGUAGES

    L.ret(_c_list(L, sorted(set(_LANGUAGES) | set(LIKELY)) if L.stub_kind == "uloc_getISOLanguages" else _COUNTRIES))


# --- lists of names

def _names(L, values, status: int) -> None:
    _status(L, status)
    L.ret(keep(L, iter(list(values))))


@libc("uenum_next")
def _next(L):
    value = next(held(L, 0), None)
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<i", len(value or "")))
    L.ret(static(L, value) if value is not None else 0)


@libc("uenum_close", "ucal_close", "udat_close", "udatpg_close", "udtitvfmt_close", "ufieldpositer_close", "ufmt_close", "ulistfmt_close",
      "ulocdata_close", "unum_close", "unumf_close", "unumf_closeResult", "unumsys_close", "ureldatefmt_close", "uset_close", "uameasfmt_close")
def _close(L):
    drop(L)


@libc("uloc_openKeywords")
def _keywords(L):
    words = sorted(parts(_s(L, 0))["keywords"])                                                   # type: ignore[call-overload]
    if not words:
        return L.ret(0)
    _names(L, words, 1)


@libc("ucol_getKeywordValues", "ucol_getKeywordValuesForLocale")
def _collations(L):
    _names(L, ["standard", "search", "emoji", "eor"] if L.stub_kind.endswith("Locale") else [
        "big5han", "compat", "dict", "emoji", "eor", "phonebk", "phonetic", "pinyin", "search", "searchjl", "standard", "stroke", "trad", "unihan",
        "zhuyin"], 3 if L.stub_kind.endswith("Locale") else 1)


@libc("ucurr_openISOCurrencies")
def _currencies(L):
    _names(L, sorted(SYMBOLS), 1)


@libc("ucurr_getNumericCode")
def _currency_code(L):
    L.ret(1 if units(L, L.arg(0), -1).upper() in SYMBOLS else 0)


# --- numbering systems, scripts, regions

@libc("unumsys_open")
def _numbering(L):
    _status(L, 1)
    L.ret(keep(L, parts(_s(L, 0) if L.arg(0) else "")["keywords"].get("numbers", "latn")))        # type: ignore[attr-defined]


@libc("unumsys_getName")
def _numbering_name(L):
    L.ret(static(L, held(L, 0)))


@libc("unumsys_openAvailableNames")
def _numberings(L):
    _names(L, ["arab", "arabext", "beng", "deva", "fullwide", "gujr", "guru", "hanidec", "khmr", "knda", "laoo", "latn", "mlym", "mymr", "orya", "tamldec",
               "telu", "thai", "tibt"], 0)


@libc("uscript_getCode")
def _script(L):
    known = {"Latn": 25, "Cyrl": 8, "Grek": 14, "Arab": 2, "Hebr": 19, "Deva": 10, "Hans": 73, "Hant": 74, "Jpan": 105, "Kore": 119, "Thai": 38, "Beng": 4,
             "Armn": 3, "Geor": 12, "Hang": 18, "Hani": 17, "Hira": 20, "Kana": 22, "Taml": 35, "Telu": 36, "Gujr": 15, "Guru": 16, "Khmr": 23, "Knda": 21,
             "Laoo": 24, "Mlym": 26, "Mymr": 28, "Ethi": 11}
    code = known.get(_s(L, 0).title())
    if code is None:
        return L.ret(0)
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<i", code))
    L.ret(1)


WORLD = {"002": ("014 015 011 017 018", "DZ EG MA ZA NG KE ET TZ"), "019": ("005 013 021 029", "US CA MX BR AR CO CL PE"),
         "142": ("030 034 035 143 145", "CN JP KR IN ID TH VN SA IL TR PK BD PH MY SG TW HK KZ AE"),
         "150": ("039 151 154 155", "DE FR GB IT ES NL BE AT CH SE NO DK FI PL CZ SK HU RO GR PT IE UA RU"), "009": ("053 054 057 061", "AU NZ")}


def _region_kind(code: str) -> int:
    return 2 if code == "001" else 3 if code in WORLD else 4 if code.isdigit() else 1 if len(code) == 2 else 0


@libc("uregion_getRegionFromCode")
def _region(L):
    code = _s(L, 0).upper()
    if not _region_kind(code):
        _status(L, 1, 1)
        return L.ret(0)
    _status(L, 1)
    L.ret(static(L, code))


@libc("uregion_getRegionCode")
def _region_code(L):
    L.ret(L.arg(0))


@libc("uregion_getType")
def _region_type(L):
    L.ret(_region_kind(_s(L, 0)))


@libc("uregion_getAvailable")
def _regions(L):
    from .foundation_strings import _COUNTRIES

    _names(L, {1: sorted(_COUNTRIES), 2: ["001"], 3: sorted(WORLD), 4: sorted(" ".join(v[0] for v in WORLD.values()).split())}.get(L.arg(0), []), 1)


@libc("uregion_getContainedRegions", "uregion_getContainedRegionsOfType")
def _contained(L):
    code, typed = _s(L, 0), L.stub_kind.endswith("Type")
    inside = sorted(WORLD) if code == "001" else WORLD.get(code, ("", ""))[0].split()
    if typed and L.arg(1) == 1:
        inside = " ".join(v[1] for k, v in WORLD.items() if code in ("001", k)).split()
    _names(L, inside, 2 if typed else 1)


@libc("uregion_getContainingRegion", "uregion_getContainingRegionOfType")
def _containing(L):
    code = _s(L, 0)
    kind = L.arg(1) if L.stub_kind.endswith("Type") else 0
    found = next((k for k, v in WORLD.items() if code in v[0].split() or code in v[1].split()), None)
    up = "001" if kind == 2 or code in WORLD else found if kind in (0, 3) else None
    L.ret(static(L, up) if up and code != "001" else 0)


@libc("ulocdata_open")
def _locale_data(L):
    _status(L, 1)
    L.ret(keep(L, _s(L, 0) if L.arg(0) else ""))


@libc("ulocdata_getExemplarSet")
def _exemplars(L):
    _status(L, 4)
    L.ret(keep(L, likely(held(L, 0))["script"] in ("Hans", "Hant", "Jpan")))


@libc("uset_contains")
def _set_contains(L):
    L.ret(1 if held(L, 0) and L.arg(1) >= 0xFF00 else 0)


# ======================================================================= where the parts of a text are

@libc("ufieldpositer_open")
def _positions(L):
    _status(L, 0)
    L.ret(keep(L, {"fields": [], "at": 0}))


@libc("ufieldpositer_next")
def _position(L):
    p = held(L, 0)
    if p["at"] >= len(p["fields"]):
        return L.ret(-1)
    which, begin, end = p["fields"][p["at"]]
    p["at"] += 1
    L.m.write(L.arg(1), struct.pack("<i", begin))
    L.m.write(L.arg(2), struct.pack("<i", end))
    L.ret(which)


def tell(L, i: int, fields: List[Field]) -> None:
    p = held(L, i) if L.arg(i) else None
    if p is not None:
        p.update(fields=fields, at=0)


# ======================================================================= dates

LETTERS = "GyMdkHmsSEDFwWahKzYeugAZvcLQqVUOXxrbB:"         # in the order of UDateFormatField
FIELD_OF = dict(zip(LETTERS, (0, 1, 2, 5, 11, 11, 12, 13, 14, 7, 6, 8, 3, 4, 9, 10, 10, 15, 17, 18, 19, 20, 21, 15, 15, 18, 2, 2, 2, 15, 1, 15, 15, 15,
                              19, 23, 23, 23)))
TWELVE = set("US CA AU NZ IN PH EG SA PK BD MY CO AE KW QA BH OM JO LB SG HK TW KR ZA".split())
UNIX_YEAR_ONE = -62135596800.0


def twelve_hours(locale: str) -> bool:
    said = parts(locale)["keywords"].get("hours", "")                                           # type: ignore[attr-defined]
    return said in ("h11", "h12") if said else likely(locale)["region"] in TWELVE


class Dates:
    """An ICU calendar, or a date format with one."""

    def __init__(self, zone: str = "", locale: str = "", pattern: str = ""):
        self.zone, self.locale, self.pattern = zone, locale, pattern
        self.first, self.least, self.unix, self.context = 1, 1, 0.0, 256
        self.lenient, self.century = True, 1950

    def copy(self) -> "Dates":
        new = Dates()
        new.__dict__.update(self.__dict__)
        return new

    @property
    def tz(self) -> dt.tzinfo:
        from .foundation_time import _local_zone_name, _zone

        return _zone(self.zone or _local_zone_name())

    def calendar(self):
        from .foundation_calendar import Calendar

        ident = parts(self.locale)["keywords"].get("calendar", "gregorian")                     # type: ignore[attr-defined]
        c = Calendar(ident)
        c.zone, c.first_weekday, c.min_days = self.zone or None, self.first, self.least
        return c

    def text(self, unix: float, pattern: Optional[str] = None) -> Tuple[str, List[Field]]:
        from .foundation_time import local_datetime, pattern_parts

        out, fields = "", []
        for letter, piece in pattern_parts(self.pattern if pattern is None else pattern, local_datetime(unix, self.tz), self.calendar()):
            if letter and piece:
                n = len(raw(out)) // 2
                fields.append((LETTERS.find(letter), n, n + len(raw(piece)) // 2))
            out += piece
        if self.context in (258, 260, 259) and out[:1].islower():
            out = out[:1].upper() + out[1:]
        return out, fields


@libc("ucal_open")
def _calendar_open(L):
    _status(L, 4)
    L.ret(keep(L, Dates(wide_arg(L, 0, 1), _s(L, 2) if L.arg(2) else "")))


@libc("ucal_clone", "udatpg_clone")
def _clone(L):
    _status(L, 1)
    old = held(L, 0)
    L.ret(keep(L, old.copy() if isinstance(old, Dates) else old))


@libc("ucal_clear")
def _clear(L):
    held(L, 0).unix = 0.0


@libc("ucal_setAttribute")
def _calendar_set(L):
    setattr(held(L, 0), {1: "first", 2: "least"}.get(L.arg(1), "ignored"), L.arg(2))


@libc("ucal_setMillis")
def _set_millis(L):
    _status(L, 1)
    held(L, 0).unix = L.m.d(0) / 1000


@libc("ucal_getMillis", "ucal_getNow")
def _get_millis(L):
    _status(L, 1)
    L.m.set_d(0, held(L, 0).unix * 1000)


@libc("ucal_setDateTime")
def _set_date(L):
    _status(L, 7)
    c = held(L, 0)
    y, mo, d, h, mi, s = (signed(L.arg(i)) for i in range(1, 7))
    c.unix = dt.datetime(max(min(y, 9999), 1), mo + 1, d, h, mi, s, tzinfo=c.tz).timestamp()


@libc("ucal_get")
def _get_field(L):
    from .foundation_time import local_datetime

    _status(L, 2)
    c = held(L, 0)
    d = local_datetime(c.unix, c.tz)
    f = c.calendar().fields(d)
    L.ret({0: 1, 1: d.year, 2: d.month - 1, 3: f["weekOfYear"], 4: f["weekOfMonth"], 5: d.day, 6: d.timetuple().tm_yday, 7: f["weekday"], 8: f["weekdayOrdinal"],
           9: d.hour // 12, 10: d.hour % 12, 11: d.hour, 12: d.minute, 13: d.second, 14: d.microsecond // 1000, 17: f["yearForWeekOfYear"],
           19: d.year}.get(L.arg(1), 0) & 0xFFFFFFFF)


@libc("udat_open")
def _date_open(L):
    pattern, length, status = L.arg(5), L.arg(6), 7
    _status(L, status)
    L.ret(keep(L, Dates(wide_arg(L, 3, 4), _s(L, 2) if L.arg(2) else "", units(L, pattern, signed(length)) if pattern else "")))


@libc("udat_getCalendar")
def _date_calendar(L):
    L.ret(L.arg(0))                                        # (a format is its own calendar)


@libc("udat_setCalendar")
def _date_set_calendar(L):
    f, c = held(L, 0), held(L, 1)
    f.first, f.least = c.first, c.least


@libc("udat_set2DigitYearStart")
def _date_century(L):
    from .foundation_time import local_datetime

    _status(L, 1)
    f = held(L, 0)
    f.century = local_datetime(L.m.d(0) / 1000, f.tz).year


@libc("udat_setContext", "unum_setContext")
def _context(L):
    _status(L, 2)
    f = held(L, 0)
    if f is not None:
        f.context = L.arg(1)


@libc("udat_setLenient")
def _lenient(L):
    held(L, 0).lenient = bool(L.arg(1) & 0xFF)


@libc("udat_setBooleanAttribute", "udtitvfmt_setAttribute")
def _date_attribute(L):
    _status(L, 3)


@libc("udat_formatForFields", "udat_format")
def _date_format(L):
    text, fields = held(L, 0).text(L.m.d(0) / 1000)
    if L.stub_kind.endswith("Fields"):
        tell(L, 3, fields)
    text_out(L, text, L.arg(1), L.arg(2), 4)


@libc("udat_parseCalendar")
def _date_parse(L):
    from .foundation_time import parse_date

    f, c = held(L, 0), held(L, 1)
    text = wide_arg(L, 2, 3)
    at = struct.unpack("<i", L.m.read(L.arg(4), 4))[0] if L.arg(4) else 0
    found = parse_date(f.pattern, text[at:], f.tz, f.century, f.lenient)
    if found is None:
        _status(L, 5, 9)                                   # U_PARSE_ERROR
        return
    when, used = found
    c.unix = when.timestamp()
    if L.arg(4):
        L.m.write(L.arg(4), struct.pack("<i", at + used))


@libc("udat_patternCharToDateFormatField")
def _pattern_field(L):
    at = LETTERS.find(chr(L.arg(0) & 0xFFFF))
    L.ret(at if at >= 0 else 38)


@libc("udat_toCalendarDateField")
def _calendar_field(L):
    n = L.arg(0) & 0xFFFFFFFF
    L.ret(FIELD_OF[LETTERS[n]] if n < len(LETTERS) else 23)


# --- the pattern for the fields asked for

@libc("udatpg_open")
def _patterns(L):
    _status(L, 1)
    L.ret(keep(L, _s(L, 0) if L.arg(0) else ""))


def best_pattern(skeleton: str, locale: str) -> str:
    from .foundation_time import pattern_from_template

    if not twelve_hours(locale):
        skeleton = re.sub(r"[jJC]+", lambda m: "H" * min(len(m[0]), 2), skeleton)
    return pattern_from_template(skeleton)


@libc("udatpg_getBestPatternWithOptions", "udatpg_getBestPattern")
def _best(L):
    options = L.stub_kind.endswith("Options")
    k = 1 if options else 0
    text_out(L, best_pattern(wide_arg(L, 1, 2), held(L, 0)), L.arg(3 + k), L.arg(4 + k), 5 + k)


# --- from one time to another

@libc("udtitvfmt_open")
def _interval_open(L):
    _status(L, 5)
    f = Dates(wide_arg(L, 3, 4), _s(L, 0) if L.arg(0) else "")
    f.pattern = wide_arg(L, 1, 2)
    L.ret(keep(L, f))


def interval(f: Dates, start: float, end: float) -> str:
    from .foundation_time import local_datetime

    skeleton, dash = f.pattern, " \u2013 "
    a, b = local_datetime(start, f.tz), local_datetime(end, f.tz)
    date = "".join(c for c in skeleton if c in "GyYuUrQqMLdDEecwWF")
    time = "".join(c for c in skeleton if c not in date)
    if time and not date and a.date() != b.date():          # (times of two days say which days)
        skeleton, date = "yMd" + skeleton, "yMd"

    def text(when: float, asked: str) -> str:
        return f.text(when, best_pattern(asked, f.locale))[0]
    first, last = text(start, skeleton), text(end, skeleton)
    if first == last:
        return first
    if time and a.date() == b.date():
        one, two = text(start, time), text(end, time)
        if a.hour // 12 == b.hour // 12 and "s" not in time and one[-3:] == two[-3:] and one[-3:] in (" AM", " PM"):
            one = one[:-3]
        elif "s" not in time and re.search(r" [AP]M \S+$", one):  # (the zone is said once)
            head, zone = one.rsplit(" ", 1)
            one = head[:-3] if a.hour // 12 == b.hour // 12 else head
        return (text(start, date) + ", " if date else "") + f"{one}{dash}{two}"
    if not time and a.year == b.year and "MMM" in date and "y" in date:
        first = text(start, date.replace("y", ""))
    if not time and (a.year, a.month) == (b.year, b.month) and "MMM" in date and "d" in date and not set(date) & set("Ec"):
        return f"{first}{dash}{b.day}" + (f", {b.year}" if "y" in date else "")
    return f"{first}{dash}{last}"


@libc("udtitvfmt_format")
def _interval(L):
    text_out(L, interval(held(L, 0), L.m.d(0) / 1000, L.m.d(1) / 1000), L.arg(1), L.arg(2), 4)


# --- how long ago

SPANS = ("year", "quarter", "month", "week", "day", "hour", "minute", "second")
SHORT_SPAN = {"year": "yr.", "quarter": "qtr.", "month": "mo.", "week": "wk.", "day": "day", "hour": "hr.", "minute": "min.", "second": "sec."}
NARROW_SPAN = {"year": "y", "quarter": "q", "month": "mo", "week": "w", "day": "d", "hour": "h", "minute": "min", "second": "s"}
DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")


def relative(offset: float, unit: int, width: int, named: bool, spell: bool = False) -> str:
    from .foundation_misc import _spell

    if unit >= 8:
        return ("next " if offset > 0 else "last " if offset < 0 else "this ") + DAY_NAMES[unit - 8]
    word = SPANS[unit]
    if named and offset in (-1, 0, 1):
        if word == "day":
            return {-1: "yesterday", 0: "today", 1: "tomorrow"}[int(offset)]
        if word == "second" and not offset:
            return "now"
        if word in ("year", "quarter", "month", "week") or not offset:
            return {-1: "last ", 0: "this ", 1: "next "}[int(offset)] + (word if not width else SHORT_SPAN[word])
    n = abs(offset)
    number = _spell(int(n)) if spell and n == int(n) else str(Number().text(decimal.Decimal(repr(n)))[0])
    if width == 2:
        said = number + NARROW_SPAN[word]
    elif width == 1:
        said = f"{number} {SHORT_SPAN[word]}" if word != "day" and word != "quarter" or n == 1 else f"{number} {word}s" if word == "day" else f"{number} qtrs."
    else:
        said = f"{number} {word}{'' if n == 1 else 's'}"
    return f"{said} ago" if offset < 0 or str(offset) == "-0.0" else f"in {said}"


@libc("ureldatefmt_open")
def _relative_open(L):
    _status(L, 4)
    numbers = held(L, 1) if L.arg(1) else None
    L.ret(keep(L, (L.arg(2), L.arg(3), getattr(numbers, "style", 1) == 5)))


@libc("ureldatefmt_format", "ureldatefmt_formatNumeric")
def _relative(L):
    width, context, spell = held(L, 0)
    text = relative(L.m.d(0), L.arg(1), width, L.stub_kind == "ureldatefmt_format", spell)
    if context in (258, 259, 260):
        text = text[:1].upper() + text[1:]
    text_out(L, text, L.arg(2), L.arg(3), 4)


# ======================================================================= lists

def listed(items: List[str], kind: int, width: int) -> str:
    if kind == 2:
        return (" " if width == 2 else ", ").join(items)
    word = "or" if kind == 1 else "and" if width == 0 else "&" if width == 1 else ""
    if len(items) < 2:
        return "".join(items)
    if not word:
        return ", ".join(items)
    if len(items) == 2:
        return f"{items[0]} {word} {items[1]}"
    return ", ".join(items[:-1]) + f", {word} {items[-1]}"


@libc("ulistfmt_openForType")
def _list_open(L):
    _status(L, 3)
    L.ret(keep(L, (L.arg(1), L.arg(2))))


@libc("ulistfmt_format")
def _list(L):
    n = signed(L.arg(3))
    at = struct.unpack(f"<{n}Q", L.m.read(L.arg(1), 8 * n))
    lengths = struct.unpack(f"<{n}i", L.m.read(L.arg(2), 4 * n)) if L.arg(2) else [-1] * n
    text_out(L, listed(["".join(units(L, a, k)) for a, k in zip(at, lengths)], *held(L, 0)), L.arg(4), L.arg(5), 6)


# ======================================================================= numbers

SEPARATORS = {"de": ",.", "de_AT": ",\u00a0", "de_CH": ".\u2019", "de_LI": ".\u2019", "fr": ",\u202f", "fr_CH": ",\u202f", "it": ",.", "it_CH": ".\u2019", "es": ",.",
              "es_MX": ".,", "es_US": ".,", "pt": ",.", "pt_PT": ",\u00a0", "nl": ",.", "sv": ",\u00a0", "nb": ",\u00a0", "no": ",\u00a0", "nn": ",\u00a0", "da": ",.",
              "fi": ",\u00a0", "is": ",.", "pl": ",\u00a0", "cs": ",\u00a0", "sk": ",\u00a0", "sl": ",.", "hr": ",.", "sr": ",.", "hu": ",\u00a0", "ro": ",.", "tr": ",.",
              "ru": ",\u00a0", "uk": ",\u00a0", "be": ",\u00a0", "bg": ",\u00a0", "el": ",.", "et": ",\u00a0", "lv": ",\u00a0", "lt": ",\u00a0", "id": ",.", "vi": ",.",
              "ca": ",.", "eu": ",.", "gl": ",.", "kk": ",\u00a0", "ka": ",\u00a0", "hy": ",\u00a0", "mk": ",.", "sq": ",\u00a0", "az": ",.", "af": ",\u00a0"}
SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "CN¥", "INR": "₹", "KRW": "₩", "BRL": "R$", "CAD": "CA$", "AUD": "A$", "MXN": "MX$",
           "NZD": "NZ$", "HKD": "HK$", "TWD": "NT$", "ILS": "₪", "VND": "₫", "PHP": "₱", **{c: c + "\u00a0" for c in (
               "AED ARS BGN CHF CLP COP CZK DKK EGP HUF IDR ISK KES MAD MYR NGN NOK PEN PKR PLN RON RSD RUB SAR SEK SGD THB TRY UAH ZAR KWD TND JOD").split()}}
CURRENCY_NAMES = {"USD": "US dollars", "EUR": "euros", "GBP": "British pounds", "JPY": "Japanese yen", "CNY": "Chinese yuan", "INR": "Indian rupees",
                  "CAD": "Canadian dollars", "AUD": "Australian dollars", "CHF": "Swiss francs", "MXN": "Mexican pesos", "BRL": "Brazilian reals"}
CURRENCY_DIGITS = {"JPY": 0, "KRW": 0, "VND": 0, "CLP": 0, "ISK": 0, "KWD": 3, "TND": 3, "JOD": 3}
ROUNDING = {"up": decimal.ROUND_UP, "down": decimal.ROUND_DOWN, "half-up": decimal.ROUND_HALF_UP, "half-even": decimal.ROUND_HALF_EVEN,
            "ceiling": decimal.ROUND_CEILING, "floor": decimal.ROUND_FLOOR, "half-down": decimal.ROUND_HALF_DOWN}
EXACT = decimal.Context(prec=60)
# name of a unit: (one, more, short for one, short for more, narrow)
TIMES = {"year": ("yr", "yrs", "y"), "month": ("mth", "mths", "m"), "week": ("wk", "wks", "w"), "day": ("day", "days", "d"), "hour": ("hr", "hr", "h"),
         "minute": ("min", "min", "m"), "second": ("sec", "sec", "s"), "millisecond": ("ms", "ms", "ms"), "microsecond": ("μs", "μs", "μs"),
         "nanosecond": ("ns", "ns", "ns")}
DATA = {"bit": ("bit", "bit", "bit"), "byte": ("byte", "byte", "B"), "kilobyte": ("kB", "kB", "kB"), "megabyte": ("MB", "MB", "MB"), "gigabyte": ("GB", "GB", "GB"),
        "terabyte": ("TB", "TB", "TB"), "petabyte": ("PB", "PB", "PB")}
TIGHT = {"celsius", "fahrenheit", "generic", "degree"}      # written right behind the number


def separators(locale: str) -> str:
    p = parts(locale)
    return SEPARATORS.get(f"{p['language']}_{p['region']}") or SEPARATORS.get(str(p["language"])) or ".,"


BEFORE = {"en", "ja", "zh", "ko", "th", "hi", "bn", "ta", "te", "pt_BR", "nl", "tr", "id", "ms", "fil", "es_MX", "es_US", "sw", "cy", "ga", "de_AT", "de_CH", "it_CH"}
SPACED = {"pt_BR", "nl", "id", "de_AT", "de_CH", "it_CH", "ms"}       # (with a space between it and the number)
PERCENT = {"de": "\u00a0", "fr": "\u202f", "es": "\u00a0", "sv": "\u00a0", "nb": "\u00a0", "no": "\u00a0", "nn": "\u00a0", "da": "\u00a0", "fi": "\u00a0",
           "cs": "\u00a0", "sk": "\u00a0", "ru": "\u00a0", "be": "\u00a0", "bg": "", "ro": "\u00a0", "sl": "\u00a0", "hr": "\u00a0", "lt": "\u00a0", "de_CH": "", "es_MX": "",
           "es_US": ""}


def by_locale(table, locale: str, otherwise):
    """What a table says for a locale, or for its language."""
    p = parts(locale)
    for key in (f"{p['language']}_{p['region']}", str(p["language"])):
        if key in table:
            return table[key] if isinstance(table, dict) else True
    return otherwise


class Number:
    """How a number is written: what an ICU skeleton says."""

    def __init__(self, skeleton: str = "", locale: str = "en_US"):
        self.point, self.comma = separators(locale)
        self.locale = locale
        self.fraction: Optional[Tuple[int, Optional[int]]] = None
        self.significant: Optional[Tuple[int, Optional[int]]] = None
        self.whole: Tuple[int, Optional[int]] = (1, None)
        self.step: Optional[decimal.Decimal] = None
        self.grouped, self.sign, self.always_point, self.mode = True, "auto", False, decimal.ROUND_HALF_EVEN
        self.notation, self.scale, self.percent, self.currency, self.width, self.unit = "", decimal.Decimal(1), False, "", "short", ""
        for word in skeleton.split():
            stem, _, option = word.partition("/")
            if word[0] == ".":
                self.fraction = (word.count("0"), None if "+" in word or "*" in word else word.count("0") + word.count("#"))
            elif word[0] == "@":
                self.significant = (word.count("@"), None if "+" in word or "*" in word else word.count("@") + word.count("#"))
            elif stem == "precision-integer":
                self.fraction = (0, 0)
            elif stem == "precision-unlimited":
                self.fraction = (0, None)
            elif stem == "precision-increment":
                self.step = decimal.Decimal(option)
                places = max(0, -self.step.as_tuple().exponent)                                 # type: ignore[operator]
                self.fraction = (places, places)
            elif stem == "integer-width":
                self.whole = (option.count("0"), None if "+" in option or "*" in option and "0" in option else option.count("0") + option.count("#"))
            elif stem == "group-off":
                self.grouped = False
            elif stem.startswith("sign-"):
                self.sign = stem[5:]
            elif stem == "decimal-always":
                self.always_point = True
            elif stem.startswith("rounding-mode-"):
                self.mode = ROUNDING.get(stem[14:], self.mode)
            elif stem in ("scientific", "engineering", "compact-short", "compact-long"):
                self.notation = stem
            elif stem == "scale":
                self.scale = decimal.Decimal(option)
            elif stem == "percent":
                self.percent = True
            elif stem == "currency":
                self.currency = option.upper()
            elif stem == "unit-width-full-name":
                self.width = "full"
            elif stem.startswith("unit-width-"):
                self.width = stem[11:]
            elif stem in ("measure-unit", "unit"):
                self.unit = option

    def rounded(self, n: decimal.Decimal) -> str:
        """The digits, with a point."""
        n = abs(n)
        if self.step:
            n = EXACT.divide(n, self.step).quantize(decimal.Decimal(1), self.mode, EXACT) * self.step
        if self.significant and not (self.step and self.fraction):
            low, high = self.significant
            if n and high is not None:
                n = n.quantize(decimal.Decimal(1).scaleb(n.adjusted() - high + 1), self.mode, EXACT)
            text = format(n, "f")
            if "." in text:
                text = text.rstrip("0").rstrip(".")
            digits = len(text.replace(".", "").lstrip("0")) or 1
            if digits < low:
                text += ("" if "." in text else ".") + "0" * (low - digits)
            return text
        low, high = self.fraction or ((CURRENCY_DIGITS.get(self.currency, 2),) * 2 if self.currency else (0, 6))
        if high is not None:
            n = n.quantize(decimal.Decimal(1).scaleb(-high), self.mode, EXACT)
        text = format(n, "f")
        body, _, tail = text.partition(".")
        tail = tail.rstrip("0").ljust(low, "0")
        return f"{body}.{tail}" if tail else body

    def digits(self, text: str, fields: List[Field], at: int) -> str:
        """Groups and separators; notes where what is."""
        body, _, tail = text.partition(".")
        low, high = self.whole
        body = body.lstrip("0") if low == 0 or len(body) > 1 else body
        if high is not None:
            body = body[len(body) - high:] if len(body) > high else body
        body = body.rjust(low, "0")
        if self.whole == (0, 0):
            body = ""
        out = body
        if self.grouped and len(body) > 3:
            first = len(body) % 3 or 3
            out = self.comma.join([body[:first], *[body[i:i + 3] for i in range(first, len(body), 3)]])
            fields += [(6, at + i, at + i + 1) for i, c in enumerate(out) if c == self.comma]
        if out:
            fields.append((0, at, at + len(out)))
        if tail or self.always_point:
            fields.append((2, at + len(out), at + len(out) + 1))
            out += self.point
        if tail:
            fields.append((1, at + len(out), at + len(out) + len(tail)))
        return out + tail

    def text(self, value: decimal.Decimal) -> Tuple[str, List[Field]]:
        if value.is_nan():
            return "NaN", [(0, 0, 3)]
        fields: List[Field] = []
        minus = value.is_signed()
        if value.is_infinite():
            body, suffix, n = "∞", "", value
        else:
            n, suffix, exponent = EXACT.multiply(value, self.scale), "", 0
            if self.notation.startswith("compact"):
                size = 0
                saved = (self.fraction, self.significant)
                while abs(n).scaleb(-3 * size) >= decimal.Decimal("999.5") and size < 4:
                    size += 1
                n = n.scaleb(-3 * size)
                suffix = ["", "K", "M", "B", "T"][size] if self.notation.endswith("short") else ["", " thousand", " million", " billion", " trillion"][size]
                if not self.fraction and not self.significant:
                    self.significant = (1, 2) if abs(n) < 10 else None
                    self.fraction = None if abs(n) < 10 else (0, 0)
                body = self.rounded(n)
                self.fraction, self.significant = saved
            elif self.notation:
                exponent = n.adjusted() if n else 0
                exponent -= exponent % 3 if self.notation == "engineering" else 0
                body = self.rounded(n.scaleb(-exponent))
                if body.partition(".")[0] == "10":
                    exponent, body = exponent + 1, self.rounded(n.scaleb(-exponent - 1))
                suffix = f"E{exponent}"
            else:
                body = self.rounded(n)
        zero = not value.is_infinite() and not body.strip("0.")
        kind = self.sign.replace("accounting-", "").replace("accounting", "auto")
        accounting = "accounting" in self.sign and minus and not (zero and kind != "always")
        sign = "" if kind == "never" or accounting else ("-" if minus else "+" if kind in ("always", "except-zero") else "")
        if zero and kind in ("except-zero", "negative"):
            sign = ""
        before = after = ""
        if self.currency and self.width != "full":
            before = {"iso-code": self.currency + "\u00a0", "narrow": SYMBOLS.get(self.currency, self.currency).strip("\u00a0").lstrip("CANZHKMXT")
                      if SYMBOLS.get(self.currency, "")[-1:] in "$¥" and self.currency not in ("BRL",) else SYMBOLS.get(self.currency, self.currency + "\u00a0")
                      }.get(self.width, SYMBOLS.get(self.currency, self.currency + "\u00a0"))
        elif self.currency:
            after = " " + CURRENCY_NAMES.get(self.currency, self.currency)
        if before and parts(self.locale)["language"] and not by_locale(BEFORE, self.locale, False):
            before, after = "", "\u00a0" + before.strip("\u00a0")
        elif before and by_locale(SPACED, self.locale, False):
            before = before.strip("\u00a0") + "\u00a0"
        if self.percent:
            after = by_locale(PERCENT, self.locale, "") + "%"
        out = "(" if accounting else sign
        if sign:
            fields.append((10, 0, len(sign)))
        if before:
            fields.append((7, len(out), len(out) + len(before.strip("\u00a0"))))
            out += before
        out += body if value.is_infinite() else self.digits(body, fields, len(out))
        if suffix[:1] == "E":
            fields.append((3, len(out), len(out) + 1))
            at = len(out) + 1
            if suffix[1] == "-":
                fields.append((4, at, at + 1))
                at += 1
            fields.append((5, at, len(out) + len(suffix)))
        elif suffix:
            fields.append((12, len(out), len(out) + len(suffix)))
        out += suffix
        if self.percent:
            fields.append((8, len(out) + len(after) - 1, len(out) + len(after)))
        elif after:
            fields.append((7, len(out) + 1, len(out) + len(after)))
        out += after
        if self.unit:
            one = body == "1"
            gap, name = unit_name(self.unit, self.width, one)
            fields.append((11, len(out) + len(gap), len(out) + len(gap) + len(name)))
            out += gap + name
        return out + (")" if accounting else ""), fields


def unit_name(unit: str, width: str, one: bool) -> Tuple[str, str]:
    """(what stands before it, the name)"""
    from .foundation_units import DIMENSIONS

    name = unit.split("-", 1)[-1] if unit.split("-")[0] in (
        "length", "mass", "duration", "temperature", "speed", "volume", "digital", "area", "angle", "pressure", "energy", "power", "frequency", "acceleration",
        "electric", "consumption", "concentr", "light", "graphics", "force", "torque") else unit
    known = TIMES.get(name) or DATA.get(name)
    if known and width != "full":
        return ("", known[2]) if width == "narrow" else (" ", known[0] if one else known[1])
    words = name.split("-")
    if width == "full":
        head = {"celsius": "degrees Celsius", "fahrenheit": "degrees Fahrenheit", "foot": "feet", "inch": "inches"}.get(words[0]) or words[0] + "s"
        head = {"celsius": "degree Celsius", "fahrenheit": "degree Fahrenheit"}.get(words[0], words[0]) if one else head
        return " ", " ".join([head, *words[1:]])
    plural = {"foot": "feet", "inch": "inches", "celsius": "celsius", "fahrenheit": "fahrenheit", "kelvin": "kelvin", "pound": "poundsMass", "ounce": "ounces",
              "hertz": "hertz", "gigahertz": "gigahertz", "megahertz": "megahertz", "kilohertz": "kilohertz"}.get(words[0], words[0] + "s")
    camel = plural + "".join(w.title() for w in words[1:])
    symbol = next((table[camel][0] for _base, table in DIMENSIONS.values() if camel in table), " ".join(words))
    if width == "narrow" and words[0] in ("foot", "inch", "celsius", "fahrenheit"):
        symbol = {"foot": "\u2032", "inch": "\u2033", "celsius": "°C", "fahrenheit": "°"}[words[0]]
    return ("" if width == "narrow" or words[0] in TIGHT else " "), symbol


@libc("unumf_openForSkeletonAndLocale")
def _number_open(L):
    _status(L, 3)
    try:
        made = Number(wide_arg(L, 0, 1), _s(L, 2) if L.arg(2) else "")
    except (decimal.InvalidOperation, ValueError):
        _status(L, 3, 1)
        return L.ret(0)
    L.ret(keep(L, made))


@libc("unumf_openResult")
def _result_open(L):
    _status(L, 0)
    L.ret(keep(L, {"text": "", "fields": []}))


def _put_result(L, i: int, value: decimal.Decimal, status: int) -> None:
    _status(L, status)
    text, fields = held(L, 0).text(value)
    held(L, i).update(text=text, fields=fields)


@libc("unumf_formatInt")
def _number_int(L):
    _put_result(L, 2, decimal.Decimal(signed(L.arg(1), 64)), 3)


@libc("unumf_formatDouble")
def _number_double(L):
    _put_result(L, 1, decimal.Decimal(repr(L.m.d(0))), 2)


@libc("unumf_formatDecimal")
def _number_decimal(L):
    text = L.m.read(L.arg(1), L.arg(2) & 0xFFFFFFFF).decode() if signed(L.arg(2)) >= 0 else _s(L, 1)
    try:
        _put_result(L, 3, decimal.Decimal(text), 4)
    except decimal.InvalidOperation:
        _status(L, 4, 65810)                               # U_DECIMAL_NUMBER_SYNTAX_ERROR


@libc("unumf_resultToString")
def _result_text(L):
    text_out(L, held(L, 0)["text"], L.arg(1), L.arg(2), 3)


@libc("unumf_resultGetAllFieldPositions")
def _result_fields(L):
    _status(L, 2)
    tell(L, 1, held(L, 0)["fields"])


# --- the older number format: reading numbers, and words

class OldNumber:
    def __init__(self, style: int, locale: str):
        self.style, self.locale, self.values, self.context, self.currency = style, locale, {}, 256, ""

    def write(self, value: decimal.Decimal) -> str:
        from .foundation_misc import _spell

        if self.style == 5:
            return _spell(int(value)) if value == int(value) else _spell(int(value)) + " point " + " ".join(_spell(int(c)) for c in str(value).split(".")[1])
        if self.style == 6:
            n = int(value)
            return f"{n}{'th' if 10 <= abs(n) % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(abs(n) % 10, 'th')}"
        words = {2: f"currency/{self.currency or 'USD'}", 3: "percent scale/100", 4: "scientific", 10: "currency/USD unit-width-iso-code",
                 14: "compact-short"}.get(self.style, "")
        n = Number(words, self.locale)
        low, high = self.values.get(7, 0), self.values.get(6)
        n.fraction = (int(low), int(high) if high is not None else None if not self.style else max(int(low), 3)) if 6 in self.values or 7 in self.values or (
            self.style == 1) else n.fraction
        n.grouped = bool(self.values.get(1, 1))
        n.whole = (int(self.values.get(4, 1)), None)
        return n.text(value)[0]

    def read(self, text: str, only_whole: bool = False) -> Optional[Tuple[decimal.Decimal, int]]:
        """(the number, how much of the text it took)"""
        point, comma = separators(self.locale)
        space = "\\s\u00a0\u202f" if comma in "\u00a0\u202f" else ""
        symbol = r"(?:[^\d\s.,+()-]{1,3}[\s\u00a0]?)?" if self.style in (2, 10, 11, 12) or self.values.get(19) else ""
        m = re.match(rf"\s*(\(?)({symbol}[-+\u2212]?{symbol})((?:\d[\d{re.escape(comma)}{space}]*)?(?:{re.escape(point)}\d*)?)([eE][-+]?\d+)?\s*(%?)(\)?)", text)
        if not m or not re.search(r"\d", m[3]):
            return None
        if self.style == 3 and not m[5] and not self.values.get(19):
            return None
        digits = re.sub(rf"[{re.escape(comma)}{space}]", "", m[3]).replace(point, ".")
        value = decimal.Decimal(digits + (m[4] or ""))
        value = -value if "-" in m[2] or "\u2212" in m[2] or m[1] and m[6] else value
        value = value / 100 if m[5] else value
        value = value / decimal.Decimal(str(self.values[9])) if self.values.get(9) and self.style != 3 else value
        end = m.end() if m[5] or m[6] else m.end(4) if m[4] else m.end(3)
        return (decimal.Decimal(int(value)) if only_whole or self.values.get(0) else value), end


@libc("unum_open")
def _old_open(L):
    _status(L, 5)
    L.ret(keep(L, OldNumber(L.arg(0), _s(L, 3) if L.arg(3) else "")))


@libc("unum_setAttribute")
def _old_set(L):
    held(L, 0).values[L.arg(1)] = signed(L.arg(2))


@libc("unum_setDoubleAttribute")
def _old_set_double(L):
    held(L, 0).values[L.arg(1)] = L.m.d(0)


@libc("unum_setTextAttribute")
def _old_set_text(L):
    _status(L, 4)
    if L.arg(1) == 5:
        held(L, 0).currency = wide_arg(L, 2, 3)


def _read(L, only_whole: bool):
    text = wide_arg(L, 1, 2)
    at = struct.unpack("<i", L.m.read(L.arg(3), 4))[0] if L.arg(3) else 0
    found = held(L, 0).read(text[at:], only_whole)
    if found is None:
        _status(L, 4, 9)
        return None
    _status(L, 4)
    if L.arg(3):
        L.m.write(L.arg(3), struct.pack("<i", at + found[1]))
    return found[0]


@libc("unum_parseInt64")
def _parse_int(L):
    value = _read(L, True)
    L.ret(max(min(int(value or 0), (1 << 63) - 1), -(1 << 63)) & 0xFFFFFFFFFFFFFFFF)


@libc("unum_parseDouble")
def _parse_double(L):
    value = _read(L, False)
    L.m.set_d(0, float(value or 0))


@libc("unum_parseToUFormattable")
def _parse_formattable(L):
    f = held(L, 0)
    text = wide_arg(L, 2, 3)
    at = struct.unpack("<i", L.m.read(L.arg(4), 4))[0] if L.arg(4) else 0
    found = f.read(text[at:])
    if found is None:
        _status(L, 5, 9)
        return L.ret(L.arg(1))
    _status(L, 5)
    held(L, 1)["value"] = found[0]
    if L.arg(4):
        L.m.write(L.arg(4), struct.pack("<i", at + found[1]))
    L.ret(L.arg(1))


@libc("ufmt_open")
def _formattable(L):
    _status(L, 0)
    L.ret(keep(L, {"value": decimal.Decimal(0)}))


@libc("ufmt_getDecNumChars")
def _formattable_text(L):
    _status(L, 2)
    text = format(held(L, 0)["value"], "f")
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<i", len(text)))
    L.ret(static(L, text))


@libc("unum_formatInt64")
def _old_int(L):
    text_out(L, held(L, 0).write(decimal.Decimal(signed(L.arg(1), 64))), L.arg(2), L.arg(3), 5)


@libc("unum_formatDouble")
def _old_double(L):
    text_out(L, held(L, 0).write(decimal.Decimal(repr(L.m.d(0)))), L.arg(1), L.arg(2), 4)


@libc("unum_formatDecimal")
def _old_decimal(L):
    text_out(L, held(L, 0).write(decimal.Decimal(L.m.read(L.arg(1), L.arg(2) & 0xFFFFFFFF).decode())), L.arg(3), L.arg(4), 6)


# ======================================================================= spans of time

MEASURES = ("year", "month", "week", "day", "hour", "minute", "second", "millisecond", "microsecond", "nanosecond")


@libc("uameasfmt_open")
def _measure_open(L):
    _status(L, 3)
    L.ret(keep(L, (_s(L, 0) if L.arg(0) else "", L.arg(1), held(L, 2) if L.arg(2) else None)))


def measured(f, value: float, unit: int) -> str:
    locale, width, numbers = f
    name = MEASURES[unit & 0xFF] if unit >> 8 == 4 else "second"
    if width == 4:                                         # UAMEASFMT_WIDTH_SHORTER
        width = 2
    n = Number(f"measure-unit/duration-{name} unit-width-{ {0: 'full-name', 1: 'short'}.get(width, 'narrow') }", locale)
    d = decimal.Decimal(repr(value))
    if numbers is not None:
        gap, word = unit_name("duration-" + name, "full" if width == 0 else "short", value == 1)
        return numbers.write(d) + gap + word
    return n.text(d)[0]


@libc("uameasfmt_format")
def _measure(L):
    text_out(L, measured(held(L, 0), L.m.d(0), L.arg(1)), L.arg(2), L.arg(3), 4)


@libc("uameasfmt_formatMultiple")
def _measures(L):
    f, n = held(L, 0), signed(L.arg(2))
    pairs = [struct.unpack("<diI", L.m.read(L.arg(1) + 16 * i, 16))[:2] for i in range(n)]
    if f[1] == 3:                                          # as a clock shows it
        text = ":".join(f"{int(v)}" if not i else f"{int(v):02d}" for i, (v, _u) in enumerate(pairs))
        text = text if len(pairs) > 1 or pairs and pairs[0][1] & 0xFF != 6 else f"0:{int(pairs[0][0]):02d}" if pairs else ""
    else:
        text = listed([measured(f, v, u) for v, u in pairs], 2, 2 if f[1] in (2, 4) else 0)
    text_out(L, text, L.arg(3), L.arg(4), 5)


@libc("uatmufmt_getTimePattern")
def _time_pattern(L):
    text_out(L, ("h:mm", "h:mm:ss", "m:ss")[min(L.arg(1), 2)], L.arg(2), L.arg(3), 4)


@libc("uatmufmt_getListPattern")
def _list_pattern(L):
    text_out(L, "{0} {1}" if L.arg(1) == 2 else "{0}, {1}", L.arg(3), L.arg(4), 5)

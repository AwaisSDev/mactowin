"""Dates and times: NSDate (more of it), NSTimeZone, NSLocale and NSDateFormatter, on Python's datetime and
zoneinfo. NSDate holds Unix time (float seconds). NSCalendar is in foundation_calendar."""

from __future__ import annotations

import datetime as dt
import os
import re
import time
from typing import Callable, Dict, List, Optional, Tuple

from . import language
from .foundation import new_array, new_number, new_string, py_str
from .objc import KNOWN_STRING_CONSTANTS, Runtime, classmethod_, host_class, method

host_class("NSTimeZone", "NSObject")
REFERENCE = 978307200.0          # 2001-01-01 00:00:00 UTC, NSDate's reference date
UNDEFINED = 0x7FFFFFFFFFFFFFFF   # NSDateComponentUndefined


def new_date(R: Runtime, unix: float) -> int:
    obj = R.alloc(R.host("NSDate"))
    R.state[obj] = float(unix)
    return obj


def date_value(R: Runtime, obj: int) -> float:
    v = R.state.get(obj)
    if isinstance(v, (int, float)):
        return float(v)
    if obj and R.responds(obj, "timeIntervalSince1970"):
        return R.send(obj, "timeIntervalSince1970", float_result=True)
    return time.time()


# ======================================================================= NSDate

@classmethod_("NSDate", "dateWithTimeIntervalSince1970:")
def _date_1970(R, cls, sel):
    R.ret(new_date(R, R.d(0)))


@classmethod_("NSDate", "dateWithTimeIntervalSinceReferenceDate:")
def _date_ref(R, cls, sel):
    R.ret(new_date(R, REFERENCE + R.d(0)))


@classmethod_("NSDate", "dateWithTimeInterval:sinceDate:")
def _date_interval_since(R, cls, sel):
    R.ret(new_date(R, date_value(R, R.x(2)) + R.d(0)))


@classmethod_("NSDate", "distantPast")
def _date_past(R, cls, sel):
    R.ret(new_date(R, REFERENCE - 63113904000.0))


@method("NSDate", "init")
def _date_init(R, obj, sel):
    R.state[obj] = time.time()
    R.ret(obj)


@method("NSDate", "initWithTimeIntervalSince1970:")
def _date_init_1970(R, obj, sel):
    R.state[obj] = R.d(0)
    R.ret(obj)


@method("NSDate", "initWithTimeIntervalSinceReferenceDate:")
def _date_init_ref(R, obj, sel):
    R.state[obj] = REFERENCE + R.d(0)
    R.ret(obj)


@method("NSDate", "initWithTimeIntervalSinceNow:")
def _date_init_now(R, obj, sel):
    R.state[obj] = time.time() + R.d(0)
    R.ret(obj)


@method("NSDate", "initWithTimeInterval:sinceDate:")
def _date_init_since(R, obj, sel):
    R.state[obj] = date_value(R, R.x(2)) + R.d(0)
    R.ret(obj)


@method("NSDate", "dateByAddingTimeInterval:", "addTimeInterval:")
def _date_add(R, obj, sel):
    R.ret(new_date(R, date_value(R, obj) + R.d(0)))


@method("NSDate", "timeIntervalSinceDate:")
def _date_since(R, obj, sel):
    R.ret_d(date_value(R, obj) - date_value(R, R.x(2)))


@method("NSDate", "compare:")
def _date_compare(R, obj, sel):
    a, b = date_value(R, obj), date_value(R, R.x(2))
    R.ret((-1 if a < b else 1 if a > b else 0) & 0xFFFFFFFFFFFFFFFF)


@method("NSDate", "isEqualToDate:", "isEqual:")
def _date_eq(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSDate") and date_value(R, obj) == date_value(R, other) else 0)


@method("NSDate", "hash")
def _date_hash(R, obj, sel):
    R.ret(int(date_value(R, obj)) & 0x7FFFFFFFFFFFFFFF)


@method("NSDate", "earlierDate:", "laterDate:")
def _date_pick(R, obj, sel):
    a, b = date_value(R, obj), date_value(R, R.x(2))
    R.ret(obj if (a <= b) == (sel == "earlierDate:") else R.x(2))


@method("NSDate", "copy", "copyWithZone:")
def _date_copy(R, obj, sel):
    R.ret(obj)


# ======================================================================= NSTimeZone

def _local_zone_name() -> str:
    tz = os.environ.get("TZ")
    if tz and "/" in tz:
        return tz
    try:
        import tzlocal  # type: ignore

        return str(tzlocal.get_localzone())
    except Exception:  # noqa: BLE001 - no tzlocal: a fixed-offset zone for the host's offset
        pass
    off = -time.altzone if time.daylight and time.localtime().tm_isdst else -time.timezone
    if off == 0:
        return "UTC"
    return "GMT%+03d%02d" % (off // 3600, abs(off) % 3600 // 60)


def _zone(name: str) -> dt.tzinfo:
    if name in ("UTC", "GMT"):
        return dt.timezone.utc
    m = re.fullmatch(r"GMT([+-])(\d\d)(\d\d)?", name)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        return dt.timezone(sign * dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0)), name)
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - unknown zone (or no tz database): UTC
        return dt.timezone.utc


def new_zone(R: Runtime, name: str) -> int:
    obj = R.alloc(R.host("NSTimeZone"))
    R.state[obj] = ("tz", name)
    return obj


def zone_name(R: Runtime, obj: int) -> str:
    st = R.state.get(obj) if obj else None
    return st[1] if isinstance(st, tuple) and st and st[0] == "tz" else _local_zone_name()


@classmethod_("NSTimeZone", "systemTimeZone")
def _tz_system(R, cls, sel):
    R.ret(new_zone(R, _local_zone_name()))


@classmethod_("NSTimeZone", "defaultTimeZone")
def _tz_default(R, cls, sel):
    R.ret(new_zone(R, R.data_cells.get("default_tz") or _local_zone_name()))


@classmethod_("NSTimeZone", "localTimeZone")
def _tz_local(R, cls, sel):
    obj = R.state.get(("local-zone",))                 # one object that follows the default (Swift compares it)
    if not obj:
        obj = R.state[("local-zone",)] = R.alloc(R.host("NSTimeZone"))
    R.state[obj] = ("tz", R.data_cells.get("default_tz") or _local_zone_name())
    R.ret(obj)


@classmethod_("NSTimeZone", "setDefaultTimeZone:")
def _tz_set_default(R, cls, sel):
    R.data_cells["default_tz"] = zone_name(R, R.x(2))


def _known_zone(name: str) -> bool:
    if name in ("UTC", "GMT") or re.fullmatch(r"GMT[+-]\d\d(\d\d)?", name):
        return True
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(name)
        return True
    except Exception:  # noqa: BLE001 - not a zone (or an impossible file name)
        return False


@classmethod_("NSTimeZone", "timeZoneWithName:", "timeZoneWithName:data:")
def _tz_named(R, cls, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(new_zone(R, name) if _known_zone(name) else 0)


@method("NSTimeZone", "initWithName:", "initWithName:data:")
def _tz_init(R, obj, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    if not _known_zone(name):
        return R.ret(0)
    R.state[obj] = ("tz", name)
    R.ret(obj)


ABBREVIATIONS = {
    "ADT": "America/Halifax", "AKDT": "America/Juneau", "AKST": "America/Juneau", "ART": "America/Argentina/Buenos_Aires",
    "AST": "America/Halifax", "BDT": "Asia/Dhaka", "BRST": "America/Sao_Paulo", "BRT": "America/Sao_Paulo",
    "BST": "Europe/London", "CAT": "Africa/Harare", "CDT": "America/Chicago", "CEST": "Europe/Paris",
    "CET": "Europe/Paris", "CLST": "America/Santiago", "CLT": "America/Santiago", "COT": "America/Bogota",
    "CST": "America/Chicago", "EAT": "Africa/Addis_Ababa", "EDT": "America/New_York", "EEST": "Europe/Athens",
    "EET": "Europe/Athens", "EST": "America/New_York", "GMT": "GMT", "GST": "Asia/Dubai", "HKT": "Asia/Hong_Kong",
    "HST": "Pacific/Honolulu", "ICT": "Asia/Bangkok", "IRST": "Asia/Tehran", "IST": "Asia/Kolkata", "JST": "Asia/Tokyo",
    "KST": "Asia/Seoul", "MDT": "America/Denver", "MSD": "Europe/Moscow", "MSK": "Europe/Moscow",
    "MST": "America/Phoenix", "NDT": "America/St_Johns", "NST": "America/St_Johns", "NZDT": "Pacific/Auckland",
    "NZST": "Pacific/Auckland", "PDT": "America/Los_Angeles", "PET": "America/Lima", "PHT": "Asia/Manila",
    "PKT": "Asia/Karachi", "PST": "America/Los_Angeles", "SGT": "Asia/Singapore", "TRT": "Europe/Istanbul",
    "UTC": "UTC", "WAT": "Africa/Lagos", "WEST": "Europe/Lisbon", "WET": "Europe/Lisbon", "WIT": "Asia/Jakarta"}


@classmethod_("NSTimeZone", "timeZoneWithAbbreviation:")
def _tz_abbrev(R, cls, sel):
    abbr = py_str(R, R.x(2)) if R.x(2) else ""
    m = re.fullmatch(r"(?:GMT|UTC)([+-])(\d{1,2})(?::?(\d\d))?", abbr)
    if m:
        return R.ret(new_zone(R, "GMT%s%02d%s" % (m.group(1), int(m.group(2)), m.group(3) or "00")))
    name = R.data_cells.get("tz_abbreviations", ABBREVIATIONS).get(abbr)
    R.ret(new_zone(R, name) if name else 0)


@classmethod_("NSTimeZone", "abbreviationDictionary")
def _tz_abbreviations(R, cls, sel):
    from .foundation import from_python

    R.ret(from_python(R, dict(R.data_cells.get("tz_abbreviations", ABBREVIATIONS))))


@classmethod_("NSTimeZone", "setAbbreviationDictionary:")
def _tz_set_abbreviations(R, cls, sel):
    from .foundation import to_python

    R.data_cells["tz_abbreviations"] = to_python(R, R.x(2)) if R.x(2) else dict(ABBREVIATIONS)


@classmethod_("NSTimeZone", "timeZoneDataVersion")
def _tz_version(R, cls, sel):
    from importlib import metadata

    try:
        year, release = metadata.version("tzdata").split(".")[:2]      # 2025.2 is the IANA's 2025b
        R.ret(new_string(R, year + chr(96 + int(release))))
    except (metadata.PackageNotFoundError, ValueError):
        R.ret(new_string(R, "2025b"))                # (the system's own time zone files do not say)


@classmethod_("NSTimeZone", "timeZoneForSecondsFromGMT:")
def _tz_offset(R, cls, sel):
    off = R.x(2)
    off = off - (1 << 64) if off >> 63 else off
    if abs(off) > 18 * 3600:
        return R.ret(0)
    minutes = (abs(off) + 30) // 60
    R.ret(new_zone(R, "GMT" if minutes == 0 else "GMT%s%02d%02d" % ("-" if off < 0 else "+", minutes // 60, minutes % 60)))


@classmethod_("NSTimeZone", "knownTimeZoneNames")
def _tz_known(R, cls, sel):
    try:
        from zoneinfo import available_timezones

        names = sorted(available_timezones())
    except Exception:  # noqa: BLE001
        names = ["UTC"]
    R.ret(new_array(R, [new_string(R, n) for n in names]))


@method("NSTimeZone", "name")
def _tz_name(R, obj, sel):
    R.ret(new_string(R, zone_name(R, obj)))


def _zone_time(R: Runtime, obj: int, reg: Optional[int]) -> dt.datetime:
    return local_datetime(date_value(R, R.x(reg)) if reg else time.time(), _zone(zone_name(R, obj)))


def gmt_name(offset: Optional[dt.timedelta]) -> str:
    """GMT, GMT+3, GMT-4:30: what a zone without letters of its own is called."""
    minutes = int((offset or dt.timedelta()).total_seconds() // 60)
    if not minutes:
        return "GMT"
    hours, rest = divmod(abs(minutes), 60)
    return f"GMT{'-' if minutes < 0 else '+'}{hours}" + (f":{rest:02d}" if rest else "")


def _abbreviation(d: dt.datetime) -> str:
    name = d.tzname() or ""
    return name if re.fullmatch(r"[A-Z]{3,5}", name) else gmt_name(d.utcoffset())


@method("NSTimeZone", "abbreviation", "abbreviationForDate:")
def _tz_abbreviation(R, obj, sel):
    R.ret(new_string(R, _abbreviation(_zone_time(R, obj, 2 if sel.endswith(":") else None))))


@method("NSTimeZone", "secondsFromGMT", "secondsFromGMTForDate:")
def _tz_seconds(R, obj, sel):
    off = _zone_time(R, obj, 2 if sel.endswith(":") else None).utcoffset() or dt.timedelta()
    R.ret(int(off.total_seconds()) & 0xFFFFFFFFFFFFFFFF)


@method("NSTimeZone", "isDaylightSavingTime", "isDaylightSavingTimeForDate:")
def _tz_dst(R, obj, sel):
    R.ret(1 if _zone_time(R, obj, 2 if sel.endswith(":") else None).dst() else 0)


@method("NSTimeZone", "daylightSavingTimeOffset", "daylightSavingTimeOffsetForDate:")
def _tz_dst_offset(R, obj, sel):
    R.ret_d((_zone_time(R, obj, 2 if sel.endswith(":") else None).dst() or dt.timedelta()).total_seconds())


def next_transition(tz: dt.tzinfo, unix: float) -> Optional[float]:
    """The next clock change after a time (within two years: a zone that changes does so every year)."""
    before = local_datetime(unix, tz).utcoffset()
    lo = unix
    for _ in range(110):
        hi = lo + 7 * 86400
        if local_datetime(hi, tz).utcoffset() != before:
            while hi - lo > 0.5:
                mid = (lo + hi) / 2
                if local_datetime(mid, tz).utcoffset() == before:
                    lo = mid
                else:
                    hi = mid
            return float(round(hi))
        lo = hi
    return None


@method("NSTimeZone", "nextDaylightSavingTimeTransition", "nextDaylightSavingTimeTransitionAfterDate:")
def _tz_next(R, obj, sel):
    when = next_transition(_zone(zone_name(R, obj)), date_value(R, R.x(2)) if sel.endswith(":") else time.time())
    R.ret(new_date(R, when) if when is not None else 0)


_ZONE_WORDS = {"E": "Eastern", "C": "Central", "M": "Mountain", "P": "Pacific", "AK": "Alaska", "H": "Hawaii-Aleutian",
               "A": "Atlantic", "N": "Newfoundland"}
_ZONE_NAMES = {"GMT": "Greenwich Mean Time", "UTC": "Coordinated Universal Time", "BST": "British Summer Time",
               "CET": "Central European Standard Time", "CEST": "Central European Summer Time",
               "EET": "Eastern European Standard Time", "EEST": "Eastern European Summer Time",
               "WET": "Western European Standard Time", "WEST": "Western European Summer Time",
               "JST": "Japan Standard Time", "KST": "Korean Standard Time", "IST": "India Standard Time",
               "PKT": "Pakistan Standard Time", "MSK": "Moscow Standard Time", "HKT": "Hong Kong Standard Time",
               "SAST": "South Africa Standard Time", "NZST": "New Zealand Standard Time",
               "NZDT": "New Zealand Daylight Time", "AEST": "Australian Eastern Standard Time",
               "AEDT": "Australian Eastern Daylight Time", "AWST": "Australian Western Standard Time"}


@method("NSTimeZone", "localizedName:locale:")
def _tz_localized(R, obj, sel):
    style, name = R.x(2), zone_name(R, obj)
    tz = _zone(name)
    now = dt.datetime.now(dt.timezone.utc)
    times = [(now + dt.timedelta(days=30 * i)).astimezone(tz) for i in range(12)]
    daylight = style in (2, 3)
    d = next((x for x in times if bool(x.dst()) == daylight), times[0])
    short = _abbreviation(d)
    if style in (1, 3):
        return R.ret(new_string(R, short))
    region = name.split("/")[0]
    m = re.fullmatch(r"(AK|[ECMPHAN])([SD])T", short)
    if m and region in ("America", "US", "Canada", "Pacific"):
        words = _ZONE_WORDS[m.group(1)]
        text = short[:-2] + "T" if style == 5 else words + (" Time" if style == 4 else
                                                            " Daylight Time" if m.group(2) == "D" else " Standard Time")
    elif style >= 4:
        text = name.split("/")[-1].replace("_", " ") + " Time" if "/" in name else short
    else:
        text = _ZONE_NAMES.get(short, "GMT" + short[3:] if short.startswith("GMT") else short)
    R.ret(new_string(R, text))


@method("NSTimeZone", "hash")
def _tz_hash(R, obj, sel):
    R.ret(hash(zone_name(R, obj)) & 0x7FFFFFFFFFFFFFFF)


@method("NSTimeZone", "isEqual:", "isEqualToTimeZone:")
def _tz_eq(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSTimeZone") and zone_name(R, obj) == zone_name(R, other) else 0)


@method("NSTimeZone", "copy", "copyWithZone:")
def _tz_copy(R, obj, sel):
    R.ret(obj)


# ======================================================================= NSLocale

def _host_locale() -> str:
    return language.identifier()


def new_locale(R: Runtime, ident: str) -> int:
    obj = R.alloc(R.host("NSLocale"))
    R.state[obj] = ("locale", ident.replace("-", "_"))
    return obj


def locale_id(R: Runtime, obj: int) -> str:
    st = R.state.get(obj) if obj else None
    return st[1] if isinstance(st, tuple) and st and st[0] == "locale" else _host_locale()


@classmethod_("NSLocale", "currentLocale", "autoupdatingCurrentLocale")
def _locale_current(R, cls, sel):
    R.ret(new_locale(R, _host_locale()))


@classmethod_("NSLocale", "systemLocale")
def _locale_system(R, cls, sel):
    R.ret(new_locale(R, ""))


@classmethod_("NSLocale", "localeWithLocaleIdentifier:")
def _locale_with(R, cls, sel):
    R.ret(new_locale(R, py_str(R, R.x(2))))


@method("NSLocale", "initWithLocaleIdentifier:")
def _locale_init(R, obj, sel):
    R.state[obj] = ("locale", py_str(R, R.x(2)).replace("-", "_"))
    R.ret(obj)


@classmethod_("NSLocale", "preferredLanguages")
def _locale_languages(R, cls, sel):
    R.ret(new_array(R, [new_string(R, tag) for tag in language.languages()]))


@method("NSLocale", "localeIdentifier", "identifier")
def _locale_ident(R, obj, sel):
    R.ret(new_string(R, locale_id(R, obj)))


@method("NSLocale", "languageIdentifier")
def _locale_language(R, obj, sel):
    R.ret(new_string(R, locale_id(R, obj).split("@")[0].split(".")[0].replace("_", "-") or "en"))


@method("NSLocale", "languageCode")
def _locale_lang(R, obj, sel):
    R.ret(new_string(R, locale_id(R, obj).split("_")[0] or "en"))


@method("NSLocale", "countryCode", "regionCode")
def _locale_country(R, obj, sel):
    parts = locale_id(R, obj).split("_")
    R.ret(new_string(R, parts[1]) if len(parts) > 1 else 0)


@method("NSLocale", "objectForKey:")
def _locale_object(R, obj, sel):
    key = py_str(R, R.x(2))
    ident = locale_id(R, obj)
    parts = ident.split("_")
    if key == "kCFLocaleUsesMetricSystemKey":
        return R.ret(new_number(R, not ident.endswith("_US"), "c"))
    us = ident.endswith("_US") or not ident
    v = {"kCFLocaleIdentifierKey": ident, "locale:": ident, "kCFLocaleLanguageCodeKey": parts[0] or "en",
         "kCFLocaleCountryCodeKey": parts[1] if len(parts) > 1 else None, "kCFLocaleDecimalSeparatorKey": ".",
         "kCFLocaleGroupingSeparatorKey": ",", "kCFLocaleCurrencySymbolKey": "$" if us else None,
         "kCFLocaleCurrencyCodeKey": "USD" if us else None, "kCFLocaleMeasurementSystemKey": "U.S." if us else "Metric",
         "kCFLocaleQuotationBeginDelimiterKey": "\u201c", "kCFLocaleQuotationEndDelimiterKey": "\u201d",
         "kCFLocaleAlternateQuotationBeginDelimiterKey": "\u2018", "kCFLocaleAlternateQuotationEndDelimiterKey": "\u2019",
         }.get(key)
    R.ret(new_string(R, v) if v else 0)


_LOCALE_KEYS = {"calendarIdentifier": "", "currencyCode": "CurrencyCode", "currencySymbol": "CurrencySymbol", "scriptCode": "", "variantCode": "",
                "collationIdentifier": "", "collatorIdentifier": "Identifier", "quotationBeginDelimiter": "QuotationBeginDelimiter",
                "quotationEndDelimiter": "QuotationEndDelimiter", "alternateQuotationBeginDelimiter": "AlternateQuotationBeginDelimiter",
                "alternateQuotationEndDelimiter": "AlternateQuotationEndDelimiter"}


@method("NSLocale", *_LOCALE_KEYS)
def _locale_property(R, obj, sel):
    key = _LOCALE_KEYS[sel]
    if sel == "calendarIdentifier":
        return R.ret(new_string(R, "gregorian"))
    R.ret(R.send(obj, "objectForKey:", new_string(R, f"kCFLocale{key}Key")) if key else 0)


@method("NSLocale", "localizedStringForCalendarIdentifier:", "localizedStringForCollationIdentifier:", "localizedStringForCollatorIdentifier:",
        "localizedStringForCurrencyCode:", "localizedStringForVariantCode:")
def _locale_other_name(R, obj, sel):
    names = {"gregorian": "Gregorian Calendar", "buddhist": "Buddhist Calendar", "chinese": "Chinese Calendar", "coptic": "Coptic Calendar",
             "hebrew": "Hebrew Calendar", "iso8601": "ISO-8601 Calendar", "indian": "Indian National Calendar", "islamic": "Hijri Calendar",
             "japanese": "Japanese Calendar", "persian": "Persian Calendar", "roc": "Minguo Calendar", "standard": "Standard Sort Order",
             "USD": "US Dollar", "EUR": "Euro", "GBP": "British Pound", "JPY": "Japanese Yen", "CNY": "Chinese Yuan", "INR": "Indian Rupee",
             "CHF": "Swiss Franc", "CAD": "Canadian Dollar", "AUD": "Australian Dollar"}
    name = names.get(py_str(R, R.x(2))) if R.x(2) else None
    R.ret(new_string(R, name) if name else 0)


@method("NSLocale", "decimalSeparator")
def _locale_decimal(R, obj, sel):
    R.ret(new_string(R, "."))


@method("NSLocale", "groupingSeparator")
def _locale_grouping(R, obj, sel):
    R.ret(new_string(R, ","))


@method("NSLocale", "usesMetricSystem")
def _locale_metric(R, obj, sel):
    R.ret(0 if locale_id(R, obj).endswith("_US") else 1)


@method("NSLocale", "displayNameForKey:value:", "localizedStringForLanguageCode:", "localizedStringForCountryCode:",
        "localizedStringForLocaleIdentifier:", "localizedStringForScriptCode:")
def _locale_display(R, obj, sel):
    from .locale_names import LANGUAGES, REGIONS, SCRIPTS, identifier_name

    key = py_str(R, R.x(2)) if sel.startswith("displayName") and R.x(2) else sel
    value = R.x(3) if sel.startswith("displayName") else R.x(2)
    code = py_str(R, value) if value else ""
    name = LANGUAGES.get(code.lower()) if "Language" in key else REGIONS.get(code.upper()) if "Country" in key else \
        SCRIPTS.get(code.title()) if "Script" in key else identifier_name(code) if "Identifier" in key else None
    if name is None and "Language" in key and code:
        name = identifier_name(code)                      # ("en_GB" given as a language)
    R.ret(new_string(R, name) if name else 0)


@method("NSLocale", "copy", "copyWithZone:")
def _locale_copy(R, obj, sel):
    R.ret(obj)


# ======================================================================= NSDateFormatter

_STYLE_DATE = {1: "M/d/yy", 2: "MMM d, y", 3: "MMMM d, y", 4: "EEEE, MMMM d, y"}
_STYLE_TIME = {1: "h:mm a", 2: "h:mm:ss a", 3: "h:mm:ss a z", 4: "h:mm:ss a zzzz"}


MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def format_pattern(pattern: str, d: dt.datetime) -> str:
    """A Unicode (UTS #35) date pattern, as NSDateFormatter's dateFormat."""
    return "".join(text for _letter, text in pattern_parts(pattern, d))


def pattern_runs(pattern: str) -> List[Tuple[str, str, int]]:
    """(letter, "", how many) for a field, ("", text, 0) for what is written as it is."""
    out: List[Tuple[str, str, int]] = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "'":
            if pattern[i + 1:i + 2] == "'":
                out.append(("", "'", 0))
                i += 2
                continue
            i += 1
            said = ""
            while i < len(pattern):
                if pattern[i] == "'":
                    if pattern[i + 1:i + 2] != "'":
                        break
                    i += 1
                said += pattern[i]
                i += 1
            i += 1
            out.append(("", said, 0))
        elif ch.isascii() and ch.isalpha():
            n = 1
            while pattern[i + n:i + n + 1] == ch:
                n += 1
            out.append((ch, "", n))
            i += n
        else:
            out.append(("", ch, 0))
            i += 1
    return out


def _offset(d: dt.datetime, ch: str, n: int) -> str:
    minutes = int((d.utcoffset() or dt.timedelta()).total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    hh, mm = divmod(abs(minutes), 60)
    if ch == "X" and minutes == 0 or ch == "Z" and n == 5 and minutes == 0:
        return "Z"
    if ch == "O" or ch == "Z" and n == 4:
        return "GMT" if ch == "O" and not minutes else f"GMT{sign}{hh}" + (f":{mm:02d}" if mm else "") if ch == "O" and n < 4 else f"GMT{sign}{hh:02d}:{mm:02d}"
    if ch in "xX" and n == 1:
        return f"{sign}{hh:02d}" + (f"{mm:02d}" if mm else "")
    return f"{sign}{hh:02d}:{mm:02d}" if n in (3, 5) and ch in "xX" or n == 5 else f"{sign}{hh:02d}{mm:02d}"


def _field(ch: str, n: int, d: dt.datetime, week: Callable[[], Dict[str, int]]) -> str:
    def named(name: str) -> str:
        return name if n == 4 else name[0] if n == 5 else name[:2] if n == 6 else name[:3]

    if ch in "yYur":
        year = week()["yearForWeekOfYear"] if ch == "Y" else d.year
        return str(year % 100).zfill(2) if n == 2 and ch != "u" else str(year).zfill(n)
    if ch in "ML":
        return named(MONTHS[d.month - 1]) if n >= 3 else str(d.month).zfill(n)
    if ch in "Ec":
        return named(DAYS[d.weekday()]) if n != 1 or ch == "E" else str(week()["weekday"])
    if ch == "e":
        return named(DAYS[d.weekday()]) if n > 2 else str((d.isoweekday() % 7) + 1).zfill(n)
    if ch == "S":
        return str(d.microsecond).zfill(6)[:n].ljust(n, "0")
    if ch in "ab" or ch == "B":
        word = "AM" if d.hour < 12 else "PM"
        if ch != "a" and d.hour == 12 and not d.minute:
            word = "noon"
        elif ch != "a" and not d.hour and not d.minute:
            word = "midnight"
        elif ch == "B":
            word = ("at night" if d.hour < 6 or d.hour >= 21 else "in the morning" if d.hour < 12 else "in the afternoon" if d.hour < 18 else "in the evening")
        return word[0].lower() if n == 5 and ch == "a" else word
    if ch in "zvV":
        return (d.tzname() or "GMT") if n < 4 or ch != "z" else _long_zone(d)
    if ch in "ZxXO":
        return _offset(d, ch, n)
    if ch in "Qq":
        quarter = (d.month - 1) // 3 + 1
        return (("1st", "2nd", "3rd", "4th")[quarter - 1] + " quarter") if n == 4 else f"Q{quarter}" if n == 3 else str(quarter).zfill(n if n < 3 else 1)
    if ch == "G":
        return "Anno Domini" if n == 4 else "A" if n == 5 else "AD"
    value = {"d": d.day, "D": d.timetuple().tm_yday, "H": d.hour, "h": d.hour % 12 or 12, "k": d.hour or 24, "K": d.hour % 12, "m": d.minute, "s": d.second,
             "F": (d.day - 1) // 7 + 1, "g": d.toordinal() + 1721425, "A": (d.hour * 3600 + d.minute * 60 + d.second) * 1000 + d.microsecond // 1000}.get(ch)
    if value is None and ch in "wW":
        value = week()["weekOfYear" if ch == "w" else "weekOfMonth"]
    return ch * n if value is None else str(value).zfill(n)


def _long_zone(d: dt.datetime) -> str:
    names = {"E": "Eastern", "C": "Central", "M": "Mountain", "P": "Pacific", "AK": "Alaska", "H": "Hawaii-Aleutian"}
    name = d.tzname() or "GMT"
    m = re.fullmatch(r"(E|C|M|P|AK|H)([SD])T", name)
    if m:
        return f"{names[m[1]]} {'Standard' if m[2] == 'S' else 'Daylight'} Time"
    return {"GMT": "Greenwich Mean Time", "UTC": "Coordinated Universal Time", "BST": "British Summer Time", "CET": "Central European Standard Time",
            "CEST": "Central European Summer Time"}.get(name, name)


def pattern_parts(pattern: str, d: dt.datetime, calendar=None) -> List[Tuple[str, str]]:
    """(the field's letter or "", its text) for every piece of a pattern."""
    def week() -> Dict[str, int]:
        from .foundation_calendar import Calendar

        return (calendar or Calendar("gregorian")).fields(d)
    return [(ch, text or _field(ch, n, d, week)) for ch, text, n in pattern_runs(pattern)]


ZONES = {"EST": -300, "EDT": -240, "CST": -360, "CDT": -300, "MST": -420, "MDT": -360, "PST": -480, "PDT": -420, "BST": 60, "CET": 60, "CEST": 120, "JST": 540}


def parse_pattern(pattern: str, text: str, tz: dt.tzinfo) -> Optional[dt.datetime]:
    """Parse text with a Unicode date pattern (the common fields)."""
    text = text.strip()
    found = parse_date(pattern, text, tz)
    return found[0] if found and found[1] == len(text) else None


def parse_date(pattern: str, text: str, tz: dt.tzinfo, century: int = 1950, lenient: bool = True) -> Optional[Tuple[dt.datetime, int]]:
    """(the date, how much of the text it took)"""
    regex: List[str] = []
    fields: List[Tuple[str, int]] = []
    runs = pattern_runs(pattern)
    for i, (ch, said, n) in enumerate(runs):
        tight = i + 1 < len(runs) and runs[i + 1][0] in tuple("yYuMLdDHhkKmsS") and runs[i + 1][2] < 3       # (digits right behind)
        if not ch:
            regex.append(r"[\s\u00a0\u202f]*" if lenient and said.isspace() else re.escape(said).replace("\\ ", r"[ \u00a0\u202f]"))
            continue
        if ch in "MLEecG" and n >= 3 or ch in "EG":
            regex.append("([A-Za-z]+)")
        elif ch in "ab":
            regex.append(r"([AaPp]\.?[Mm]?\.?)")
        elif ch in "ZxXzvVO":
            regex.append(r"(Z|[+-]\d\d(?::?\d\d)?|GMT(?:[+-]\d\d?(?::?\d\d)?)?|[A-Z]{2,5})")
        elif ch == "S":
            regex.append(r"(\d{%d})" % n if tight else r"(\d+)")
        elif tight:
            regex.append(r"(\d{%d})" % n)
        elif ch in "yYu":
            regex.append(r"(-?\d{%s})" % ("1,4" if lenient or n == 1 else "2" if n == 2 else f"{n},"))
        else:
            regex.append(r"(\d{1,%d})" % max(n, 2))
        fields.append((ch, n))
    m = re.match("".join(regex), text)
    if not m:
        return None
    v = {"y": 2000, "M": 1, "d": 1, "H": 0, "m": 0, "s": 0, "us": 0}
    pm: Optional[bool] = None
    offset: Optional[int] = None
    day_of_year = None
    for (ch, n), g in zip(fields, m.groups()):
        if ch in "yYu":
            v["y"] = int(g)
            if n == 2 and len(g) == 2:                     # (the hundred years that begin with `century`)
                v["y"] = century + (int(g) - century) % 100
        elif ch in "ML" and n >= 3:
            month = next((i for i, name in enumerate(MONTHS) if len(g) >= 3 and name.lower().startswith(g.lower())), None)
            if month is None:
                return None
            v["M"] = month + 1
        elif ch in "ab":
            pm = g.lower().startswith("p")
        elif ch in "ZxXzvVO":
            zone = re.match(r"(?:GMT)?([+-])(\d\d?):?(\d\d)?", g)
            offset = (1 if zone[1] == "+" else -1) * (int(zone[2]) * 60 + int(zone[3] or 0)) if zone else ZONES.get(g, 0)
        elif ch == "S":
            v["us"] = int((g + "000000")[:6])
        elif ch == "D":
            day_of_year = int(g)
        else:
            key = {"M": "M", "L": "M", "d": "d", "H": "H", "k": "H", "h": "H", "K": "H", "m": "m", "s": "s"}.get(ch)
            if key:
                v[key] = int(g) % (24 if ch == "k" else 12) if ch in "khK" else int(g)
    if pm:
        v["H"] = v["H"] % 12 + 12
    try:
        d = dt.datetime(v["y"], v["M"], v["d"], v["H"], v["m"], v["s"], v["us"],
                        tzinfo=dt.timezone(dt.timedelta(minutes=offset)) if offset is not None else tz)
    except ValueError:
        return None
    if day_of_year:
        d += dt.timedelta(days=day_of_year - 1)
    return d, m.end()


class Formatter:
    def __init__(self):
        self.pattern = ""
        self.date_style = 0
        self.time_style = 0
        self.zone: Optional[str] = None
        self.locale = ""
        self.relative = False
        self.symbols: Dict[str, object] = {}               # (names of months and so on that a program gave)


def _fmt(R: Runtime, obj: int) -> Formatter:
    f = R.state.get(obj)
    if not isinstance(f, Formatter):
        f = R.state[obj] = Formatter()
    return f


def _effective_pattern(f: Formatter) -> str:
    if f.pattern:
        return f.pattern
    parts = [p for p in (_STYLE_DATE.get(f.date_style), _STYLE_TIME.get(f.time_style)) if p]
    return ", ".join(parts) if len(parts) == 2 and f.date_style in (1, 2) else " 'at' ".join(parts)


@method("NSDateFormatter", "init")
def _df_init(R, obj, sel):
    _fmt(R, obj)
    R.ret(obj)


@method("NSDateFormatter", "setDateFormat:")
def _df_set_format(R, obj, sel):
    _fmt(R, obj).pattern = py_str(R, R.x(2)) if R.x(2) else ""


@method("NSDateFormatter", "dateFormat")
def _df_format(R, obj, sel):
    R.ret(new_string(R, _effective_pattern(_fmt(R, obj))))


@method("NSDateFormatter", "setDateStyle:", "setTimeStyle:")
def _df_set_style(R, obj, sel):
    f = _fmt(R, obj)
    f.pattern = ""
    if sel == "setDateStyle:":
        f.date_style = R.x(2)
    else:
        f.time_style = R.x(2)


@method("NSDateFormatter", "dateStyle", "timeStyle")
def _df_style(R, obj, sel):
    f = _fmt(R, obj)
    R.ret(f.date_style if sel == "dateStyle" else f.time_style)


@method("NSDateFormatter", "setTimeZone:")
def _df_set_zone(R, obj, sel):
    _fmt(R, obj).zone = zone_name(R, R.x(2)) if R.x(2) else None


@method("NSDateFormatter", "timeZone")
def _df_zone(R, obj, sel):
    R.ret(new_zone(R, _fmt(R, obj).zone or _local_zone_name()))


@method("NSDateFormatter", "setLocale:")
def _df_set_locale(R, obj, sel):
    _fmt(R, obj).locale = locale_id(R, R.x(2)) if R.x(2) else ""


@method("NSDateFormatter", "locale")
def _df_locale(R, obj, sel):
    R.ret(new_locale(R, _fmt(R, obj).locale or _host_locale()))


@method("NSDateFormatter", "setDoesRelativeDateFormatting:")
def _df_relative(R, obj, sel):
    _fmt(R, obj).relative = bool(R.x(2) & 0xFF)


@method("NSDateFormatter", "setCalendar:", "setFormatterBehavior:", "setLenient:", "setFormattingContext:",
        "setGeneratesCalendarDates:", "setTwoDigitStartDate:", "setDefaultDate:")
def _df_noop(R, obj, sel):
    pass


EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def from_unix(unix: float, tz: Optional[dt.tzinfo] = dt.timezone.utc) -> dt.datetime:
    """datetime.fromtimestamp, which on Windows knows no time before 1970 and none after 3000. tz None: this computer's."""
    return (EPOCH + dt.timedelta(seconds=unix)).astimezone(tz)


MIN_UNIX, MAX_UNIX = -62135596800.0 + 86400, 253402300799.0 - 86400     # years 1 ... 9999


def local_datetime(unix: float, tz) -> dt.datetime:
    """A datetime for any NSDate: Foundation's dates reach far beyond Python's years 1-9999
    (distantFuture is year 4001, a garbage interval much further), so clamp to what Python holds."""
    if unix != unix:                              # NaN
        unix = 0.0
    return from_unix(min(max(unix, MIN_UNIX), MAX_UNIX), tz)


def format_date(R: Runtime, f: Formatter, unix: float) -> str:
    d = local_datetime(unix, _zone(f.zone or _local_zone_name()))
    if f.relative and not f.pattern and f.date_style:
        today = dt.datetime.now(d.tzinfo).date()
        rel = {0: "Today", -1: "Yesterday", 1: "Tomorrow"}.get((d.date() - today).days)
        if rel:
            t = _STYLE_TIME.get(f.time_style)
            return rel + (", " + _with_symbols(f, t, d) if t else "")
    return _with_symbols(f, _effective_pattern(f), d)


def _with_symbols(f: "Formatter", pattern: str, d: dt.datetime) -> str:
    """format_pattern with the names of months, days and halves of the day that a program gave the formatter."""
    if not f.symbols:
        return format_pattern(pattern, d)
    out = []
    for (letter, _said, n), (_letter, text) in zip(pattern_runs(pattern), pattern_parts(pattern, d)):
        size = {4: "", 5: "veryShort"}.get(n, "short")
        alone = "Standalone" if letter in "Lc" and size else "standalone" if letter in "Lc" else ""
        if letter == "a":
            names, at = f.symbols.get("AMSymbol" if d.hour < 12 else "PMSymbol"), None
        elif letter and letter in "ML" and n >= 3:
            names, at = f.symbols.get(_symbol_name(size, alone, "Month")), d.month - 1
        elif letter and letter in "Ec" and (n != 1 or letter == "E"):
            names, at = f.symbols.get(_symbol_name(size, alone, "Weekday")), d.isoweekday() % 7
        else:
            names, at = None, 0
        out.append(text if names is None else names if at is None else names[at] if at < len(names) else text)
    return "".join(out)


def _symbol_name(size: str, alone: str, what: str) -> str:
    name = size + alone + what + "Symbols"
    return name[0].lower() + name[1:]


@method("NSDateFormatter", "stringFromDate:", "stringForObjectValue:")
def _df_string(R, obj, sel):
    if not R.x(2):
        return R.ret(0)
    R.ret(new_string(R, format_date(R, _fmt(R, obj), date_value(R, R.x(2)))))


@method("NSDateFormatter", "dateFromString:")
def _df_parse(R, obj, sel):
    f = _fmt(R, obj)
    if not R.x(2):
        return R.ret(0)
    d = parse_pattern(_effective_pattern(f), py_str(R, R.x(2)), _zone(f.zone or _local_zone_name()))
    R.ret(new_date(R, d.timestamp()) if d else 0)


@classmethod_("NSDateFormatter", "localizedStringFromDate:dateStyle:timeStyle:")
def _df_localized(R, cls, sel):
    f = Formatter()
    f.date_style, f.time_style = R.x(3), R.x(4)
    R.ret(new_string(R, format_date(R, f, date_value(R, R.x(2)))))


def pattern_from_template(template: str) -> str:
    """The American order of the fields a template asks for: "yMMMd" is "MMM d, y", "jm" is "h:mm a"."""
    fields: Dict[str, str] = {}
    for run in re.finditer(r"([A-Za-z])\1*", template):
        fields.setdefault(run.group(1), run.group(0))

    def pick(letters: str) -> str:
        return next((fields[c] for c in letters if c in fields), "")
    era, year, month, day, weekday = pick("G"), pick("yYu"), pick("ML"), pick("d"), pick("Eec")
    quarter = pick("Qq")
    if len(month) in (1, 2):                              # all in numbers
        date = "/".join(p for p in (month, day, year) if p)
        date = f"{weekday}, {date}" if weekday and date else weekday or date
    else:
        date = " ".join(p for p in (month, day) if p)
        date = f"{weekday}, {date}" if weekday and month else f"{day} {weekday}" if weekday and day else weekday or date
        if year:
            date = f"{date}, {year}" if day or weekday else f"{date} {year}" if date else year
    date = f"{quarter} {date}".strip() if quarter else date
    date = f"{date} {era}".strip() if era else date
    hour = pick("jJCHkhK")
    half = bool(hour) and hour[0] in "jChK"               # (the United States count to twelve)
    letter = "h" if hour[:1] in ("j", "C") else "h" if hour[:1] == "J" else hour[:1]
    minute, second = pick("m"), pick("s")
    if hour:
        clock = [letter * (min(len(hour), 2) if hour[0] not in "Hk" or len(hour) > 1 else 2)]
        clock += ["mm"] if minute else []
        clock += ["ss"] if second else []
        clock_text = ":".join(clock) + (" a" if half else "")
    else:
        clock_text = "mm:ss" if minute and second else minute or second
    if second and pick("S"):
        clock_text = clock_text.replace("ss", "ss." + pick("S"))
    zone = pick("zZvVOXx")
    clock_text = f"{clock_text} {zone}".strip() if zone else clock_text
    glue = " 'at' " if len(month) >= 4 and hour else ", "      # (written out it reads "November 14 at 10:13 PM")
    return glue.join(p for p in (date, clock_text) if p)


@classmethod_("NSDateFormatter", "dateFormatFromTemplate:options:locale:")
def _df_template(R, cls, sel):
    R.ret(new_string(R, pattern_from_template(py_str(R, R.x(2)))) if R.x(2) else 0)


@method("NSDateFormatter", "setLocalizedDateFormatFromTemplate:")
def _df_set_template(R, obj, sel):
    R.send(obj, "setDateFormat:", new_string(R, pattern_from_template(py_str(R, R.x(2)))) if R.x(2) else 0)


@method("NSDateFormatter", "weekdaySymbols", "shortWeekdaySymbols", "veryShortWeekdaySymbols", "standaloneWeekdaySymbols",
        "shortStandaloneWeekdaySymbols", "veryShortStandaloneWeekdaySymbols", "monthSymbols", "shortMonthSymbols",
        "veryShortMonthSymbols", "standaloneMonthSymbols", "shortStandaloneMonthSymbols", "veryShortStandaloneMonthSymbols",
        "quarterSymbols", "shortQuarterSymbols", "standaloneQuarterSymbols", "shortStandaloneQuarterSymbols", "eraSymbols",
        "longEraSymbols")
def _df_symbols(R, obj, sel):
    from .foundation_calendar import new_calendar

    if sel in _fmt(R, obj).symbols:
        return R.ret(new_array(R, [new_string(R, s) for s in _fmt(R, obj).symbols[sel]]))
    R.ret(R.send(new_calendar(R), sel))


@method("NSDateFormatter", "AMSymbol", "PMSymbol")
def _df_ampm(R, obj, sel):
    R.ret(new_string(R, _fmt(R, obj).symbols.get(sel, sel[:2])))


@method("NSDateFormatter", "setAMSymbol:", "setPMSymbol:")
def _df_set_ampm(R, obj, sel):
    _fmt(R, obj).symbols[sel[3:-1]] = py_str(R, R.x(2)) if R.x(2) else ""


@method("NSDateFormatter", *(f"set{a}{b}{what}Symbols:" for what in ("Month", "Weekday", "Quarter") for a, b in (
    ("", ""), ("Short", ""), ("VeryShort", ""), ("Standalone", ""), ("Short", "Standalone"), ("VeryShort", "Standalone"))
    if a != "VeryShort" or what != "Quarter"), "setEraSymbols:", "setLongEraSymbols:")
def _df_set_symbols(R, obj, sel):
    from .foundation_collections import _items

    name = sel[3].lower() + sel[4:-1]
    if R.x(2):
        _fmt(R, obj).symbols[name] = [py_str(R, s) for s in _items(R, R.x(2))]
    else:
        _fmt(R, obj).symbols.pop(name, None)


# ======================================================================= NSISO8601DateFormatter

host_class("NSISO8601DateFormatter", "NSFormatter")

ISO_YEAR, ISO_MONTH, ISO_WEEK, ISO_DAY, ISO_TIME, ISO_TZ = 1, 2, 4, 16, 32, 64
ISO_SPACE, ISO_DASH, ISO_COLON_TIME, ISO_COLON_TZ, ISO_FRACTION = 128, 256, 512, 1024, 2048
ISO_INTERNET = ISO_YEAR | ISO_MONTH | ISO_DAY | ISO_DASH | ISO_TIME | ISO_TZ | ISO_COLON_TIME | ISO_COLON_TZ


def _iso_options(R, obj) -> int:
    st = R.state.get(obj)
    return st.get("options", ISO_INTERNET) if isinstance(st, dict) else ISO_INTERNET


def _iso_format(unix: float, opts: int, tz: dt.tzinfo = dt.timezone.utc) -> str:
    d = from_unix(min(max(unix, MIN_UNIX), MAX_UNIX), tz)
    out = ""
    if opts & (ISO_YEAR | ISO_MONTH | ISO_DAY | ISO_WEEK):
        dash = "-" if opts & ISO_DASH else ""
        parts = []
        if opts & ISO_YEAR:
            parts.append(f"{d.year:04d}")
        if opts & ISO_MONTH:
            parts.append(f"{d.month:02d}")
        if opts & ISO_WEEK:
            parts.append(f"W{d.isocalendar()[1]:02d}")
        if opts & ISO_DAY:
            parts.append(f"{d.day:02d}")
        out = dash.join(parts)
    if opts & ISO_TIME:
        if out:
            out += " " if opts & ISO_SPACE else "T"
        colon = ":" if opts & ISO_COLON_TIME else ""
        out += f"{d.hour:02d}{colon}{d.minute:02d}{colon}{d.second:02d}"
        if opts & ISO_FRACTION:
            out += f".{d.microsecond // 1000:03d}"
    if opts & ISO_TZ:
        off = d.utcoffset() or dt.timedelta(0)
        if not off:
            out += "Z"
        else:
            mins = int(off.total_seconds() // 60)
            sign = "+" if mins >= 0 else "-"
            mins = abs(mins)
            out += f"{sign}{mins // 60:02d}{':' if opts & ISO_COLON_TZ else ''}{mins % 60:02d}"
    return out


def _iso_parse(text: str) -> Optional[float]:
    t = text.strip()
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    try:
        d = dt.datetime.fromisoformat(t.replace(" ", "T", 1) if "T" not in t and " " in t else t)
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.timestamp()


@method("NSISO8601DateFormatter", "init")
def _iso_init(R, obj, sel):
    R.state[obj] = {"options": ISO_INTERNET}
    R.ret(obj)


@method("NSISO8601DateFormatter", "formatOptions")
def _iso_get_options(R, obj, sel):
    R.ret(_iso_options(R, obj))


@method("NSISO8601DateFormatter", "setFormatOptions:")
def _iso_set_options(R, obj, sel):
    st = R.state.get(obj)
    if not isinstance(st, dict):
        st = R.state[obj] = {}
    st["options"] = R.x(2)


@method("NSISO8601DateFormatter", "stringFromDate:", "stringForObjectValue:")
def _iso_string(R, obj, sel):
    R.ret(new_string(R, _iso_format(date_value(R, R.x(2)), _iso_options(R, obj))) if R.x(2) else 0)


@method("NSISO8601DateFormatter", "dateFromString:")
def _iso_date(R, obj, sel):
    v = _iso_parse(py_str(R, R.x(2))) if R.x(2) else None
    R.ret(new_date(R, v) if v is not None else 0)


@classmethod_("NSISO8601DateFormatter", "stringFromDate:timeZone:formatOptions:")
def _iso_class_string(R, cls, sel):
    R.ret(new_string(R, _iso_format(date_value(R, R.x(2)), R.x(4))))


# ======================================================================= a format taken apart (SwiftUI's ranges of dates use these)

KNOWN_STRING_CONSTANTS.update({f"_NSDateFormatterPattern{k}Key": f"NSDateFormatterPattern{k}Key" for k in ("Literal", "String", "Character")})


def format_parts(pattern: str) -> List[tuple]:
    """(text, whether it is no field): "h:mm a" is h, ":", mm, " ", a."""
    return [(m.group(0), not m.group(0)[0].isalpha()) for m in re.finditer(r"([A-Za-z])\1*|(?:'(?:[^']|'')*'|[^A-Za-z'])+", pattern)]


@classmethod_("NSDateFormatter", "_componentsFromFormatString:")
def _df_components(R, cls, sel):
    from .foundation_collections import new_dictionary

    R.ret(new_array(R, [new_dictionary(R, [(new_string(R, "NSDateFormatterPatternLiteralKey"), new_number(R, literal)),
                                          (new_string(R, "NSDateFormatterPatternStringKey"), new_string(R, text))])
                        for text, literal in format_parts(py_str(R, R.x(2)) if R.x(2) else "")]))


@classmethod_("NSDateFormatter", "_formatStringFromComponents:")
def _df_from_components(R, cls, sel):
    from .foundation_collections import _items

    key = new_string(R, "NSDateFormatterPatternStringKey")
    R.ret(new_string(R, "".join(py_str(R, R.send(c, "objectForKey:", key)) for c in _items(R, R.x(2)))))


@method("NSDateFormatter", "_attributedStringWithFieldsFromDate:")
def _df_with_fields(R, obj, sel):
    from .foundation_collections import new_dictionary

    if not R.x(2):
        return R.ret(0)
    f = _fmt(R, obj)
    d = local_datetime(date_value(R, R.x(2)), _zone(f.zone or _local_zone_name()))
    out = R.send(R.send(R.host("NSMutableAttributedString").addr, "alloc"), "init")
    for text, literal in format_parts(_effective_pattern(f)):
        attributes = 0 if literal else new_dictionary(R, [(new_string(R, "NSDateFormatterPatternCharacterKey"), new_string(R, text))])
        part = R.send(R.send(R.host("NSAttributedString").addr, "alloc"), "initWithString:attributes:", new_string(R, format_pattern(text, d)), attributes)
        R.send(out, "appendAttributedString:", part)
    R.ret(out)

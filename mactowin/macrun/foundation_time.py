"""Dates and times: NSDate (more of it), NSTimeZone, NSLocale, NSCalendar, NSDateComponents and
NSDateFormatter, on Python's datetime and zoneinfo. NSDate holds Unix time (float seconds)."""

from __future__ import annotations

import datetime as dt
import locale as pylocale
import os
import re
import time
from typing import Optional

from .foundation import new_array, new_number, new_string, py_str
from .objc import Runtime, classmethod_, host_class, method

for _n in ("NSTimeZone", "NSCalendar", "NSDateComponents"):
    host_class(_n, "NSObject")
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


@classmethod_("NSTimeZone", "localTimeZone", "systemTimeZone", "defaultTimeZone")
def _tz_local(R, cls, sel):
    R.ret(new_zone(R, R.data_cells.get("default_tz") or _local_zone_name()))


@classmethod_("NSTimeZone", "setDefaultTimeZone:")
def _tz_set_default(R, cls, sel):
    R.data_cells["default_tz"] = zone_name(R, R.x(2))


@classmethod_("NSTimeZone", "timeZoneWithName:")
def _tz_named(R, cls, sel):
    R.ret(new_zone(R, py_str(R, R.x(2))))


@classmethod_("NSTimeZone", "timeZoneWithAbbreviation:")
def _tz_abbrev(R, cls, sel):
    abbr = py_str(R, R.x(2))
    names = {"UTC": "UTC", "GMT": "GMT", "EST": "America/New_York", "PST": "America/Los_Angeles",
             "CET": "Europe/Paris", "CST": "America/Chicago", "MST": "America/Denver", "JST": "Asia/Tokyo"}
    R.ret(new_zone(R, names.get(abbr, "UTC")))


@classmethod_("NSTimeZone", "timeZoneForSecondsFromGMT:")
def _tz_offset(R, cls, sel):
    off = R.x(2)
    off = off - (1 << 64) if off >> 63 else off
    R.ret(new_zone(R, "UTC" if off == 0 else "GMT%+03d%02d" % (off // 3600 if off >= 0 else -((-off) // 3600),
                                                                abs(off) % 3600 // 60)))


@classmethod_("NSTimeZone", "knownTimeZoneNames")
def _tz_known(R, cls, sel):
    try:
        from zoneinfo import available_timezones

        names = sorted(available_timezones())
    except Exception:  # noqa: BLE001
        names = ["UTC"]
    R.ret(new_array(R, [new_string(R, n) for n in names]))


@method("NSTimeZone", "name", "description")
def _tz_name(R, obj, sel):
    R.ret(new_string(R, zone_name(R, obj)))


@method("NSTimeZone", "abbreviation")
def _tz_abbreviation(R, obj, sel):
    now = dt.datetime.now(_zone(zone_name(R, obj)))
    R.ret(new_string(R, now.tzname() or "GMT"))


@method("NSTimeZone", "secondsFromGMT")
def _tz_seconds(R, obj, sel):
    off = dt.datetime.now(_zone(zone_name(R, obj))).utcoffset() or dt.timedelta()
    R.ret(int(off.total_seconds()) & 0xFFFFFFFFFFFFFFFF)


@method("NSTimeZone", "secondsFromGMTForDate:")
def _tz_seconds_for(R, obj, sel):
    when = dt.datetime.fromtimestamp(date_value(R, R.x(2)), _zone(zone_name(R, obj)))
    R.ret(int((when.utcoffset() or dt.timedelta()).total_seconds()) & 0xFFFFFFFFFFFFFFFF)


@method("NSTimeZone", "isDaylightSavingTime", "isDaylightSavingTimeForDate:")
def _tz_dst(R, obj, sel):
    when = (dt.datetime.fromtimestamp(date_value(R, R.x(2)), _zone(zone_name(R, obj))) if sel.endswith(":")
            else dt.datetime.now(_zone(zone_name(R, obj))))
    R.ret(1 if when.dst() else 0)


@method("NSTimeZone", "isEqual:", "isEqualToTimeZone:")
def _tz_eq(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSTimeZone") and zone_name(R, obj) == zone_name(R, other) else 0)


@method("NSTimeZone", "copy", "copyWithZone:")
def _tz_copy(R, obj, sel):
    R.ret(obj)


# ======================================================================= NSLocale

def _host_locale() -> str:
    for var in ("LC_ALL", "LC_TIME", "LANG"):
        v = os.environ.get(var)
        if v and v not in ("C", "POSIX"):
            return v.split(".")[0]
    try:
        loc = pylocale.getlocale()[0]
        if loc:
            return loc.split(".")[0]
    except Exception:  # noqa: BLE001
        pass
    return "en_US"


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
    R.ret(new_array(R, [new_string(R, _host_locale().replace("_", "-"))]))


@method("NSLocale", "localeIdentifier", "identifier")
def _locale_ident(R, obj, sel):
    R.ret(new_string(R, locale_id(R, obj)))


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


@method("NSLocale", "decimalSeparator")
def _locale_decimal(R, obj, sel):
    R.ret(new_string(R, "."))


@method("NSLocale", "groupingSeparator")
def _locale_grouping(R, obj, sel):
    R.ret(new_string(R, ","))


@method("NSLocale", "usesMetricSystem")
def _locale_metric(R, obj, sel):
    R.ret(0 if locale_id(R, obj).endswith("_US") else 1)


@method("NSLocale", "displayNameForKey:value:", "localizedStringForLanguageCode:", "localizedStringForCountryCode:")
def _locale_display(R, obj, sel):
    R.ret(R.x(3) if sel.startswith("displayName") else R.x(2))


@method("NSLocale", "copy", "copyWithZone:")
def _locale_copy(R, obj, sel):
    R.ret(obj)


# ======================================================================= NSCalendar, NSDateComponents

UNITS = {"era": 2, "year": 4, "month": 8, "day": 16, "hour": 32, "minute": 64, "second": 128, "weekday": 512,
         "weekdayOrdinal": 1024, "quarter": 2048, "weekOfMonth": 4096, "weekOfYear": 8192, "yearForWeekOfYear": 16384,
         "nanosecond": 32768}


class Components:
    def __init__(self):
        self.values = {}


def _comps(R: Runtime, obj: int) -> Components:
    c = R.state.get(obj)
    if not isinstance(c, Components):
        c = R.state[obj] = Components()
    return c


class Calendar:
    def __init__(self, ident: str = "gregorian"):
        self.ident = ident
        self.zone: Optional[str] = None
        self.first_weekday = 1
        self.locale = ""


def _cal(R: Runtime, obj: int) -> Calendar:
    c = R.state.get(obj)
    if not isinstance(c, Calendar):
        c = R.state[obj] = Calendar()
    return c


def new_calendar(R: Runtime, ident: str = "gregorian") -> int:
    obj = R.alloc(R.host("NSCalendar"))
    R.state[obj] = Calendar(ident)
    return obj


@classmethod_("NSCalendar", "currentCalendar", "autoupdatingCurrentCalendar")
def _cal_current(R, cls, sel):
    R.ret(new_calendar(R))


@classmethod_("NSCalendar", "calendarWithIdentifier:")
def _cal_with(R, cls, sel):
    R.ret(new_calendar(R, py_str(R, R.x(2))))


@method("NSCalendar", "initWithCalendarIdentifier:")
def _cal_init(R, obj, sel):
    R.state[obj] = Calendar(py_str(R, R.x(2)))
    R.ret(obj)


@method("NSCalendar", "calendarIdentifier")
def _cal_ident(R, obj, sel):
    R.ret(new_string(R, _cal(R, obj).ident))


@method("NSCalendar", "timeZone")
def _cal_zone(R, obj, sel):
    R.ret(new_zone(R, _cal(R, obj).zone or _local_zone_name()))


@method("NSCalendar", "setTimeZone:")
def _cal_set_zone(R, obj, sel):
    _cal(R, obj).zone = zone_name(R, R.x(2))


@method("NSCalendar", "firstWeekday")
def _cal_first(R, obj, sel):
    R.ret(_cal(R, obj).first_weekday)


@method("NSCalendar", "setFirstWeekday:")
def _cal_set_first(R, obj, sel):
    _cal(R, obj).first_weekday = R.x(2)


@method("NSCalendar", "locale")
def _cal_locale(R, obj, sel):
    R.ret(new_locale(R, _cal(R, obj).locale or _host_locale()))


@method("NSCalendar", "setLocale:", "setMinimumDaysInFirstWeek:")
def _cal_set_locale(R, obj, sel):
    if sel == "setLocale:":
        _cal(R, obj).locale = locale_id(R, R.x(2))


@method("NSCalendar", "minimumDaysInFirstWeek")
def _cal_min_days(R, obj, sel):
    R.ret(1)


def _local_dt(R: Runtime, cal: int, unix: float) -> dt.datetime:
    return local_datetime(unix, _zone(_cal(R, cal).zone or _local_zone_name()))


def _fill(R: Runtime, cal: int, d: dt.datetime, units: int) -> int:
    obj = R.alloc(R.host("NSDateComponents"))
    c = _comps(R, obj)
    weekday = (d.isoweekday() % 7) + 1                   # Sunday 1 ... Saturday 7
    iso_year, iso_week, _ = d.isocalendar()
    values = {"era": 1, "year": d.year, "month": d.month, "day": d.day, "hour": d.hour, "minute": d.minute,
              "second": d.second, "weekday": weekday, "weekdayOrdinal": (d.day - 1) // 7 + 1,
              "quarter": (d.month - 1) // 3 + 1, "weekOfMonth": (d.day + d.replace(day=1).isoweekday() % 7 - 1) // 7 + 1,
              "weekOfYear": iso_week, "yearForWeekOfYear": iso_year, "nanosecond": d.microsecond * 1000}
    for name, bit in UNITS.items():
        if units & bit:
            c.values[name] = values[name]
    return obj


@method("NSCalendar", "components:fromDate:")
def _cal_components(R, obj, sel):
    R.ret(_fill(R, obj, _local_dt(R, obj, date_value(R, R.x(3))), R.x(2)))


@method("NSCalendar", "componentsInTimeZone:fromDate:")
def _cal_components_in(R, obj, sel):
    d = dt.datetime.fromtimestamp(date_value(R, R.x(3)), _zone(zone_name(R, R.x(2))))
    R.ret(_fill(R, obj, d, 0xFFFFF))


@method("NSCalendar", "component:fromDate:")
def _cal_component(R, obj, sel):
    comps = _fill(R, obj, _local_dt(R, obj, date_value(R, R.x(3))), R.x(2))
    vals = _comps(R, comps).values
    R.ret(next(iter(vals.values()), 0))


def _from_components(R: Runtime, cal: int, values: dict) -> Optional[float]:
    tz = _zone(_cal(R, cal).zone or _local_zone_name())
    try:
        d = dt.datetime(values.get("year", 2001), 1, 1, tzinfo=tz)
        d += dt.timedelta(days=0)
        month = values.get("month", 1)
        year = d.year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        d = d.replace(year=year, month=month)
        d += dt.timedelta(days=values.get("day", 1) - 1, hours=values.get("hour", 0), minutes=values.get("minute", 0),
                          seconds=values.get("second", 0), microseconds=values.get("nanosecond", 0) // 1000)
        return d.timestamp()
    except (ValueError, OverflowError):
        return None


@method("NSCalendar", "dateFromComponents:")
def _cal_date_from(R, obj, sel):
    unix = _from_components(R, obj, _comps(R, R.x(2)).values)
    R.ret(new_date(R, unix) if unix is not None else 0)


@method("NSCalendar", "dateByAddingComponents:toDate:options:")
def _cal_add_components(R, obj, sel):
    d = _local_dt(R, obj, date_value(R, R.x(3)))
    add = _comps(R, R.x(2)).values
    R.ret(new_date(R, _shift(d, add).timestamp()))


def _shift(d: dt.datetime, add: dict) -> dt.datetime:
    months = add.get("year", 0) * 12 + add.get("month", 0)
    if months:
        total = d.month - 1 + months
        year, month = d.year + total // 12, total % 12 + 1
        import calendar

        day = min(d.day, calendar.monthrange(year, month)[1])
        d = d.replace(year=year, month=month, day=day)
    return d + dt.timedelta(days=add.get("day", 0) + 7 * add.get("weekOfYear", 0) + 7 * add.get("weekOfMonth", 0),
                            hours=add.get("hour", 0), minutes=add.get("minute", 0), seconds=add.get("second", 0))


@method("NSCalendar", "dateByAddingUnit:value:toDate:options:")
def _cal_add_unit(R, obj, sel):
    unit, value = R.x(2), R.x(3)
    value = value - (1 << 64) if value >> 63 else value
    name = next((n for n, b in UNITS.items() if b == unit), "day")
    d = _local_dt(R, obj, date_value(R, R.x(4)))
    R.ret(new_date(R, _shift(d, {name: value}).timestamp()))


@method("NSCalendar", "startOfDayForDate:")
def _cal_start_of_day(R, obj, sel):
    d = _local_dt(R, obj, date_value(R, R.x(2)))
    R.ret(new_date(R, d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()))


@method("NSCalendar", "isDateInToday:", "isDateInYesterday:", "isDateInTomorrow:", "isDateInWeekend:")
def _cal_is_day(R, obj, sel):
    d = _local_dt(R, obj, date_value(R, R.x(2))).date()
    today = _local_dt(R, obj, time.time()).date()
    ok = {"isDateInToday:": d == today, "isDateInYesterday:": d == today - dt.timedelta(days=1),
          "isDateInTomorrow:": d == today + dt.timedelta(days=1), "isDateInWeekend:": d.weekday() >= 5}[sel]
    R.ret(1 if ok else 0)


@method("NSCalendar", "isDate:inSameDayAsDate:")
def _cal_same_day(R, obj, sel):
    a = _local_dt(R, obj, date_value(R, R.x(2))).date()
    b = _local_dt(R, obj, date_value(R, R.x(3))).date()
    R.ret(1 if a == b else 0)


@method("NSCalendar", "components:fromDate:toDate:options:")
def _cal_difference(R, obj, sel):
    a, b = date_value(R, R.x(3)), date_value(R, R.x(4))
    units = R.x(2)
    comp = R.alloc(R.host("NSDateComponents"))
    c = _comps(R, comp)
    delta = b - a
    da, db = _local_dt(R, obj, a), _local_dt(R, obj, b)
    if units & UNITS["year"]:
        c.values["year"] = db.year - da.year - ((db.month, db.day) < (da.month, da.day))
    if units & UNITS["month"]:
        c.values["month"] = (db.year - da.year) * 12 + db.month - da.month - (db.day < da.day)
    if units & UNITS["day"]:
        c.values["day"] = int(delta // 86400)
    if units & UNITS["hour"]:
        c.values["hour"] = int(delta // 3600)
    if units & UNITS["minute"]:
        c.values["minute"] = int(delta // 60)
    if units & UNITS["second"]:
        c.values["second"] = int(delta)
    R.ret(comp)


@method("NSCalendar", "rangeOfUnit:inUnit:forDate:")
def _cal_range(R, obj, sel):
    import calendar

    d = _local_dt(R, obj, date_value(R, R.x(4)))
    small, big = R.x(2), R.x(3)
    if small == UNITS["day"] and big == UNITS["month"]:
        R.ret(1)
        R.m.set_x(1, calendar.monthrange(d.year, d.month)[1])
    elif small == UNITS["month"] and big == UNITS["year"]:
        R.ret(1)
        R.m.set_x(1, 12)
    elif small == UNITS["weekday"]:
        R.ret(1)
        R.m.set_x(1, 7)
    else:
        R.ret(0)
        R.m.set_x(1, 0)


@method("NSCalendar", "shortWeekdaySymbols", "weekdaySymbols", "veryShortWeekdaySymbols",
        "shortStandaloneWeekdaySymbols")
def _cal_weekdays(R, obj, sel):
    full = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    names = full if sel == "weekdaySymbols" else [n[:1] for n in full] if sel.startswith("veryShort") else [n[:3] for n in full]
    R.ret(new_array(R, [new_string(R, n) for n in names]))


@method("NSCalendar", "monthSymbols", "shortMonthSymbols", "standaloneMonthSymbols")
def _cal_months(R, obj, sel):
    full = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
            "November", "December"]
    R.ret(new_array(R, [new_string(R, n[:3] if sel.startswith("short") else n) for n in full]))


@method("NSCalendar", "copy", "copyWithZone:")
def _cal_copy(R, obj, sel):
    c = _cal(R, obj)
    new = new_calendar(R, c.ident)
    _cal(R, new).__dict__.update(c.__dict__)
    R.ret(new)


for _name in UNITS:
    def _getter(R, obj, sel, name=_name):
        R.ret(_comps(R, obj).values.get(name, UNDEFINED) & 0xFFFFFFFFFFFFFFFF)

    def _setter(R, obj, sel, name=_name):
        v = R.x(2)
        _comps(R, obj).values[name] = v - (1 << 64) if v >> 63 else v
    method("NSDateComponents", _name)(_getter)
    method("NSDateComponents", "set" + _name[0].upper() + _name[1:] + ":")(_setter)


@method("NSDateComponents", "init")
def _comps_init(R, obj, sel):
    _comps(R, obj)
    R.ret(obj)


@method("NSDateComponents", "setCalendar:", "setTimeZone:")
def _comps_noop(R, obj, sel):
    pass


@method("NSDateComponents", "date")
def _comps_date(R, obj, sel):
    unix = _from_components(R, new_calendar(R), _comps(R, obj).values)
    R.ret(new_date(R, unix) if unix is not None else 0)


# ======================================================================= NSDateFormatter

_STYLE_DATE = {1: "M/d/yy", 2: "MMM d, y", 3: "MMMM d, y", 4: "EEEE, MMMM d, y"}
_STYLE_TIME = {1: "h:mm a", 2: "h:mm:ss a", 3: "h:mm:ss a z", 4: "h:mm:ss a zzzz"}


def format_pattern(pattern: str, d: dt.datetime) -> str:
    """A Unicode (UTS #35) date pattern, as NSDateFormatter's dateFormat."""
    months = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
              "October", "November", "December"]
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    out = []
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "'":
            j = pattern.find("'", i + 1)
            if j == i + 1:
                out.append("'")
                i += 2
                continue
            j = len(pattern) if j < 0 else j
            out.append(pattern[i + 1:j])
            i = j + 1
            continue
        if not ch.isalpha():
            out.append(ch)
            i += 1
            continue
        n = 1
        while i + n < len(pattern) and pattern[i + n] == ch:
            n += 1
        i += n
        if ch in "yY":
            out.append(str(d.year % 100).zfill(2) if n == 2 else str(d.year).zfill(n))
        elif ch in "ML":
            out.append(months[d.month - 1] if n == 4 else months[d.month - 1][:3] if n == 3 else
                       months[d.month - 1][0] if n == 5 else str(d.month).zfill(n))
        elif ch == "d":
            out.append(str(d.day).zfill(n))
        elif ch == "D":
            out.append(str(d.timetuple().tm_yday).zfill(n))
        elif ch in "Ec":
            out.append(days[d.weekday()] if n == 4 else days[d.weekday()][0] if n == 5 else days[d.weekday()][:3])
        elif ch == "e":
            out.append(str(d.isoweekday() % 7 + 1)) if n <= 2 else out.append(days[d.weekday()][:3])
        elif ch == "H":
            out.append(str(d.hour).zfill(n))
        elif ch == "h":
            out.append(str(d.hour % 12 or 12).zfill(n))
        elif ch == "k":
            out.append(str(d.hour or 24).zfill(n))
        elif ch == "K":
            out.append(str(d.hour % 12).zfill(n))
        elif ch == "m":
            out.append(str(d.minute).zfill(n))
        elif ch == "s":
            out.append(str(d.second).zfill(n))
        elif ch == "S":
            out.append(str(d.microsecond).zfill(6)[:n].ljust(n, "0"))
        elif ch == "a":
            out.append("AM" if d.hour < 12 else "PM")
        elif ch in "zv":
            out.append(d.tzname() or "GMT")
        elif ch in "ZxX":
            off = d.utcoffset() or dt.timedelta()
            minutes = int(off.total_seconds() // 60)
            sign = "+" if minutes >= 0 else "-"
            hh, mm = divmod(abs(minutes), 60)
            if ch == "X" and minutes == 0:
                out.append("Z")
            elif ch == "Z" and n == 4:
                out.append(f"GMT{sign}{hh:02d}:{mm:02d}")
            elif ch == "Z" and n == 5 and minutes == 0:
                out.append("Z")
            elif n in (3, 5) or (ch in "xX" and n >= 3):
                out.append(f"{sign}{hh:02d}:{mm:02d}")
            else:
                out.append(f"{sign}{hh:02d}{mm:02d}")
        elif ch == "Q":
            out.append(str((d.month - 1) // 3 + 1))
        elif ch == "w":
            out.append(str(d.isocalendar()[1]).zfill(n))
        elif ch == "G":
            out.append("AD")
        else:
            out.append(ch * n)
    return "".join(out)


def parse_pattern(pattern: str, text: str, tz: dt.tzinfo) -> Optional[dt.datetime]:
    """Parse text with a Unicode date pattern (the common fields)."""
    regex, fields = [], []
    i = 0
    months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    while i < len(pattern):
        ch = pattern[i]
        if ch == "'":
            j = pattern.find("'", i + 1)
            j = len(pattern) if j < 0 else j
            regex.append(re.escape(pattern[i + 1:j]))
            i = j + 1
            continue
        if not ch.isalpha():
            regex.append(re.escape(ch))
            i += 1
            continue
        n = 1
        while i + n < len(pattern) and pattern[i + n] == ch:
            n += 1
        i += n
        if ch in "MLE" and n >= 3:
            regex.append(r"([A-Za-z]+)")
        elif ch == "a":
            regex.append(r"([AaPp][Mm])")
        elif ch in "ZxXz":
            regex.append(r"(Z|[+-]\d\d:?\d\d|GMT[+-]?\d*:?\d*|[A-Z]{2,5})")
        elif ch == "S":
            regex.append(r"(\d+)")
        else:
            regex.append(r"(\d{1,%d})" % max(n, 4 if ch in "yY" else 2))
        fields.append((ch, n))
    m = re.fullmatch("".join(regex), text.strip())
    if not m:
        return None
    v = {"y": 2001, "M": 1, "d": 1, "H": 0, "m": 0, "s": 0, "us": 0}
    pm, offset = None, None
    for (ch, n), g in zip(fields, m.groups()):
        if ch in "yY":
            v["y"] = int(g) + (2000 if n == 2 else 0)
        elif ch in "ML":
            v["M"] = months.index(g[:3].lower()) + 1 if n >= 3 else int(g)
        elif ch == "d":
            v["d"] = int(g)
        elif ch in "Hk":
            v["H"] = int(g) % 24
        elif ch in "hK":
            v["H"] = int(g) % 12
        elif ch == "m":
            v["m"] = int(g)
        elif ch == "s":
            v["s"] = int(g)
        elif ch == "S":
            v["us"] = int((g + "000000")[:6])
        elif ch == "a":
            pm = g.lower() == "pm"
        elif ch in "ZxX":
            if g == "Z":
                offset = 0
            else:
                mm = re.match(r"([+-])(\d\d):?(\d\d)", g.replace("GMT", ""))
                if mm:
                    offset = (1 if mm.group(1) == "+" else -1) * (int(mm.group(2)) * 60 + int(mm.group(3)))
    if pm is not None and pm:
        v["H"] = v["H"] % 12 + 12
    zone = dt.timezone(dt.timedelta(minutes=offset)) if offset is not None else tz
    try:
        return dt.datetime(v["y"], v["M"], v["d"], v["H"], v["m"], v["s"], v["us"], tzinfo=zone)
    except ValueError:
        return None


class Formatter:
    def __init__(self):
        self.pattern = ""
        self.date_style = 0
        self.time_style = 0
        self.zone: Optional[str] = None
        self.locale = ""
        self.relative = False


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


@method("NSDateFormatter", "setDateFormat:", "setLocalizedDateFormatFromTemplate:")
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


MIN_UNIX, MAX_UNIX = -62135596800.0 + 86400, 253402300799.0 - 86400     # years 1 ... 9999


def local_datetime(unix: float, tz) -> dt.datetime:
    """A datetime for any NSDate: Foundation's dates reach far beyond Python's years 1-9999
    (distantFuture is year 4001, a garbage interval much further), so clamp to what Python holds."""
    if unix != unix:                              # NaN
        unix = 0.0
    return dt.datetime.fromtimestamp(min(max(unix, MIN_UNIX), MAX_UNIX), tz)


def format_date(R: Runtime, f: Formatter, unix: float) -> str:
    d = local_datetime(unix, _zone(f.zone or _local_zone_name()))
    if f.relative and not f.pattern and f.date_style:
        today = dt.datetime.now(d.tzinfo).date()
        rel = {0: "Today", -1: "Yesterday", 1: "Tomorrow"}.get((d.date() - today).days)
        if rel:
            t = _STYLE_TIME.get(f.time_style)
            return rel + (", " + format_pattern(t, d) if t else "")
    return format_pattern(_effective_pattern(f), d)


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


@classmethod_("NSDateFormatter", "dateFormatFromTemplate:options:locale:")
def _df_template(R, cls, sel):
    R.ret(R.x(2))


@method("NSDateFormatter", "shortWeekdaySymbols", "weekdaySymbols", "veryShortWeekdaySymbols", "monthSymbols",
        "shortMonthSymbols", "standaloneMonthSymbols", "shortStandaloneWeekdaySymbols")
def _df_symbols(R, obj, sel):
    R.ret(R.send(new_calendar(R), sel))


@method("NSDateFormatter", "AMSymbol", "PMSymbol")
def _df_ampm(R, obj, sel):
    R.ret(new_string(R, sel[:2]))


# ======================================================================= NSISO8601DateFormatter

host_class("NSISO8601DateFormatter", "NSFormatter")

ISO_YEAR, ISO_MONTH, ISO_WEEK, ISO_DAY, ISO_TIME, ISO_TZ = 1, 2, 4, 16, 32, 64
ISO_SPACE, ISO_DASH, ISO_COLON_TIME, ISO_COLON_TZ, ISO_FRACTION = 128, 256, 512, 1024, 2048
ISO_INTERNET = ISO_YEAR | ISO_MONTH | ISO_DAY | ISO_DASH | ISO_TIME | ISO_TZ | ISO_COLON_TIME | ISO_COLON_TZ


def _iso_options(R, obj) -> int:
    st = R.state.get(obj)
    return st.get("options", ISO_INTERNET) if isinstance(st, dict) else ISO_INTERNET


def _iso_format(unix: float, opts: int, tz: dt.tzinfo = dt.timezone.utc) -> str:
    d = dt.datetime.fromtimestamp(unix, tz)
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

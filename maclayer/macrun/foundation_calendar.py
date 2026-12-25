"""NSCalendar, NSDateComponents and NSDateInterval.

The arithmetic follows what Foundation documents (and ICU does): weeks count from the calendar's first
weekday and minimum days, adding days keeps the clock time across a daylight saving change while adding
hours adds real hours, a month that is too short pins the day, and matching a date that a clock change
skips follows the options. Years are the Gregorian ones; the Buddhist and Republic of China calendars are
the same calendar with other year numbers, and the remaining identifiers are treated as Gregorian."""

from __future__ import annotations

import calendar as pycalendar
import datetime as dt
import time
from typing import Dict, Iterator, Optional, Tuple

from .foundation import new_array, new_string, py_str
from .foundation_time import (UNDEFINED, _host_locale, _local_zone_name, _zone, date_value, local_datetime, locale_id,
                              new_date, new_locale, new_zone, zone_name)
from .objc import Runtime, call_block, classmethod_, host_class, method

for _n in ("NSCalendar", "NSDateComponents", "NSDateInterval"):
    host_class(_n, "NSObject")

UNITS = {"era": 2, "year": 4, "month": 8, "day": 16, "hour": 32, "minute": 64, "second": 128, "weekday": 512,
         "weekdayOrdinal": 1024, "quarter": 2048, "weekOfMonth": 4096, "weekOfYear": 8192, "yearForWeekOfYear": 16384,
         "nanosecond": 32768, "dayOfYear": 65536}
CALENDAR_UNIT, ZONE_UNIT = 1 << 20, 1 << 21
NAMES = {bit: name for name, bit in UNITS.items()}
NAMES[256] = "weekOfYear"                                   # the deprecated NSWeekCalendarUnit
WRAP, STRICT, BACKWARDS, PREVIOUS_PRESERVING, NEXT_PRESERVING, NEXT_TIME, FIRST, LAST = \
    1, 2, 4, 256, 512, 1024, 4096, 8192
MASK = 0xFFFFFFFFFFFFFFFF
NOT_FOUND = 0x7FFFFFFFFFFFFFFF
DAY = dt.timedelta(days=1)
YEAR_OFFSETS = {"buddhist": 543, "roc": -1911}
# regions whose week starts on Monday with four days in the first week (ISO), and on Saturday
_ISO_REGIONS = set("AD AT AX BE BG CH CZ DE DK EE ES FI FJ FO FR GB GF GG GI GP GR HU IE IM IS IT JE LI LT LU MC MQ NL "
                   "NO PL PT RE RU SE SJ SK SM VA".split())
_MONDAY_REGIONS = set("AI AL AM AN AR AU AZ BA BM BN BY CL CM CN CR CY EC GE HR KG KZ LB LK LV MD ME MK MN MY NZ RO RS "
                      "SI TJ TM TR UA UY UZ VN XK".split())
_SATURDAY_REGIONS = set("AE AF BH DJ DZ EG IQ IR JO KW LY OM QA SD SY".split())


def _signed(v: int) -> int:
    return v - (1 << 64) if v >> 63 else v


class Calendar:
    def __init__(self, ident: str = "gregorian", region: Optional[str] = None):
        self.ident = ident
        self.zone: Optional[str] = None
        self.locale: Optional[str] = None
        self.first_weekday, self.min_days = (2, 4) if ident == "iso8601" else (1, 1)
        if region is not None:
            self.follow(region)

    def follow(self, locale: str) -> None:
        """The week rules of a locale (those set with setFirstWeekday: afterwards win)."""
        self.locale = locale
        if self.ident == "iso8601":
            return
        region = locale.split("@")[0].split("_")[-1] if "_" in locale else "US"
        self.first_weekday, self.min_days = ((2, 4) if region in _ISO_REGIONS else (2, 1) if region in _MONDAY_REGIONS
                                             else (7, 1) if region in _SATURDAY_REGIONS else (1, 1))

    @property
    def tz(self) -> dt.tzinfo:
        return _zone(self.zone or _local_zone_name())

    def key(self) -> tuple:
        return (self.ident, self.zone or _local_zone_name(), self.locale, self.first_weekday, self.min_days)

    # --- weeks

    def _week(self, day: int, weekday: int) -> int:
        """The week number of the day-th day of a period, which falls on `weekday`."""
        start = (weekday - self.first_weekday - day + 1) % 7
        return (day + start - 1) // 7 + (1 if 7 - start >= self.min_days else 0)

    def week_of_year(self, d) -> Tuple[int, int]:
        """(year for week of year, week of year)"""
        day, weekday = d.timetuple().tm_yday, weekday_of(d)
        week = self._week(day, weekday)
        length = 365 + pycalendar.isleap(d.year)
        if week == 0:
            return d.year - 1, self._week(day + 365 + pycalendar.isleap(d.year - 1), weekday)
        if day >= length - 5:
            rel = (weekday - self.first_weekday) % 7
            last = (rel + length - day) % 7
            if 6 - last >= self.min_days and day + 7 - rel > length:
                return d.year + 1, 1
        return d.year, week

    def week_start(self, day: dt.date) -> dt.date:
        return day - dt.timedelta(days=(weekday_of(day) - self.first_weekday) % 7)

    def first_week(self, year: int) -> dt.date:
        """The first day of week 1 of a year."""
        jan1 = dt.date(year, 1, 1)
        start = self.week_start(jan1)
        return start if 7 - (jan1 - start).days >= self.min_days else start + dt.timedelta(days=7)

    # --- fields

    def fields(self, d: dt.datetime) -> Dict[str, int]:
        wy, week = self.week_of_year(d)
        off = YEAR_OFFSETS.get(self.ident, 0)
        return {"era": 1, "year": d.year + off, "month": d.month, "day": d.day, "hour": d.hour, "minute": d.minute,
                "second": d.second, "weekday": weekday_of(d), "weekdayOrdinal": (d.day - 1) // 7 + 1,
                "quarter": (d.month - 1) // 3 + 1, "weekOfMonth": self._week(d.day, weekday_of(d)),
                "weekOfYear": week, "yearForWeekOfYear": wy + off, "nanosecond": d.microsecond * 1000,
                "dayOfYear": d.timetuple().tm_yday}

    def local(self, unix: float) -> dt.datetime:
        return local_datetime(unix, self.tz)

    def unix(self, wall: dt.datetime) -> float:
        """The time a clock shows as `wall` (one that a clock change skips lands after the gap)."""
        return wall.replace(tzinfo=self.tz).timestamp()

    def make(self, v: Dict[str, int]) -> Optional[float]:
        """The date for components (what is missing is the start of the unit)."""
        off = YEAR_OFFSETS.get(self.ident, 0)
        tz_day = None
        try:
            year = v.get("year", v.get("yearForWeekOfYear", 1 + off)) - off
            if "dayOfYear" in v and "day" not in v and "month" not in v:
                tz_day = dt.date(year, 1, 1) + dt.timedelta(days=v["dayOfYear"] - 1)
            elif "day" not in v and "month" not in v and ("weekOfYear" in v or ("yearForWeekOfYear" in v and "year" not in v)):
                year = v.get("yearForWeekOfYear", year + off) - off
                tz_day = self.first_week(year) + dt.timedelta(
                    days=7 * (v.get("weekOfYear", 1) - 1) + (v.get("weekday", self.first_weekday) - self.first_weekday) % 7)
            else:
                months = year * 12 + v.get("month", 1) - 1
                first = dt.date(months // 12, months % 12 + 1, 1)
                if "day" in v or not ({"weekday", "weekOfMonth"} & set(v)):
                    tz_day = first + dt.timedelta(days=v.get("day", 1) - 1)
                elif "weekOfMonth" in v:
                    start = self.week_start(first)
                    if 7 - (first - start).days < self.min_days:
                        start += dt.timedelta(days=7)
                    tz_day = start + dt.timedelta(days=7 * (v["weekOfMonth"] - 1)
                                                  + (v.get("weekday", self.first_weekday) - self.first_weekday) % 7)
                elif v.get("weekdayOrdinal", 1) < 0:
                    last = first.replace(day=pycalendar.monthrange(first.year, first.month)[1])
                    tz_day = last - dt.timedelta(days=(weekday_of(last) - v["weekday"]) % 7 - 7 * (v["weekdayOrdinal"] + 1))
                elif "weekdayOrdinal" in v:
                    tz_day = first + dt.timedelta(days=(v["weekday"] - weekday_of(first)) % 7 + 7 * (v["weekdayOrdinal"] - 1))
                else:
                    tz_day = first
            wall = dt.datetime(tz_day.year, tz_day.month, tz_day.day) + dt.timedelta(
                hours=v.get("hour", 0), minutes=v.get("minute", 0), seconds=v.get("second", 0),
                microseconds=v.get("nanosecond", 0) / 1000)
            return self.unix(wall)
        except (ValueError, OverflowError):
            return None

    # --- arithmetic

    def add(self, unix: float, v: Dict[str, int], wrap: bool = False) -> Optional[float]:
        d = self.local(unix)
        try:
            if wrap:
                return self._add_wrapping(d, v)
            months = 12 * (v.get("year", 0) + v.get("yearForWeekOfYear", 0)) + 3 * v.get("quarter", 0) + v.get("month", 0)
            days = (v.get("day", 0) + v.get("weekday", 0) + v.get("dayOfYear", 0)
                    + 7 * (v.get("weekOfYear", 0) + v.get("weekOfMonth", 0) + v.get("weekdayOrdinal", 0)))
            if months or days:
                wall = d.replace(tzinfo=None)
                if months:
                    total = wall.year * 12 + wall.month - 1 + months
                    year, month = total // 12, total % 12 + 1
                    wall = wall.replace(year=year, month=month, day=min(wall.day, pycalendar.monthrange(year, month)[1]))
                moved = self.unix(wall + dt.timedelta(days=days))
                unix = moved + (unix - d.timestamp())           # (what a datetime cannot hold: below a microsecond)
            return (unix + 3600 * v.get("hour", 0) + 60 * v.get("minute", 0) + v.get("second", 0)
                    + v.get("nanosecond", 0) / 1e9)
        except (ValueError, OverflowError):
            return None

    def _add_wrapping(self, d: dt.datetime, v: Dict[str, int]) -> float:
        for name, n in v.items():
            if name in ("era", "quarter") or not n:
                continue
            if name in ("year", "yearForWeekOfYear"):
                year = d.year + n
                d = d.replace(year=year, day=min(d.day, pycalendar.monthrange(year, d.month)[1]))
            elif name == "month":
                month = (d.month - 1 + n) % 12 + 1
                d = d.replace(month=month, day=min(d.day, pycalendar.monthrange(d.year, month)[1]))
            elif name == "dayOfYear":
                length = 365 + pycalendar.isleap(d.year)
                d = d + dt.timedelta(days=(d.timetuple().tm_yday - 1 + n) % length + 1 - d.timetuple().tm_yday)
            elif name == "day":
                d = d.replace(day=(d.day - 1 + n) % pycalendar.monthrange(d.year, d.month)[1] + 1)
            elif name == "hour":
                d = d.replace(hour=(d.hour + n) % 24)
            elif name in ("minute", "second"):
                d = d.replace(**{name: (getattr(d, name) + n) % 60})
            elif name == "nanosecond":
                d = d.replace(microsecond=(d.microsecond + n // 1000) % 1000000)
            elif name == "weekday":
                rel = (weekday_of(d) - self.first_weekday) % 7
                d = d + dt.timedelta(days=(rel + n) % 7 - rel)
            elif name in ("weekOfMonth", "weekdayOrdinal"):
                last = pycalendar.monthrange(d.year, d.month)[1]
                same = list(range((d.day - 1) % 7 + 1, last + 1, 7))
                d = d.replace(day=same[(same.index(d.day) + n) % len(same)])
            elif name == "weekOfYear":
                year, week = self.week_of_year(d)
                weeks = (self.first_week(year + 1) - self.first_week(year)).days // 7
                d = d + dt.timedelta(days=7 * ((week - 1 + n) % weeks + 1 - week))
        return self.unix(d.replace(tzinfo=None))

    _SPAN = {"year": 365.2425 * 86400, "yearForWeekOfYear": 365.2425 * 86400, "month": 30.436875 * 86400,
             "weekOfYear": 604800, "weekOfMonth": 604800, "weekdayOrdinal": 604800, "day": 86400, "weekday": 86400, "dayOfYear": 86400,
             "hour": 3600, "minute": 60, "second": 1, "nanosecond": 1e-9}

    def difference(self, a: float, b: float, units: int) -> Dict[str, int]:
        """b - a in the units asked for, the largest first and each the most that still fits."""
        out: Dict[str, int] = {}
        for name in ("era", "quarter"):
            if units & UNITS[name]:
                out[name] = 0
        sign = 1 if b >= a else -1
        cur = a
        for name, span in self._SPAN.items():
            if not units & UNITS[name] or name in out:
                continue
            if name == "nanosecond":
                out[name] = round((b - cur) * 1e9)
                continue
            n = int(abs(b - cur) / span) + 1
            while n > 0:
                there = self.add(cur, {name: sign * n})
                if there is not None and (there - b) * sign <= 1e-6 * (span < 1):
                    break
                n -= 1
            out[name] = sign * n
            if n:
                cur = self.add(cur, {name: sign * n})
        return out

    def bounds(self, name: str, unix: float) -> Optional[Tuple[float, float]]:
        """(start, end) of the year, month, week, day, ... a date is in."""
        d = self.local(unix)
        day = d.date()
        if name in ("hour", "minute", "second", "nanosecond"):
            size = {"hour": 3600, "minute": 60, "second": 1, "nanosecond": 1e-9}[name]
            off = d.utcoffset().total_seconds() if name == "hour" else 0
            start = (unix + off) // size * size - off
            return start, start + size
        try:
            if name == "era":
                return self.unix(dt.datetime(1, 1, 1)), self.unix(dt.datetime(9999, 12, 31))
            if name == "year":
                a, b = day.replace(month=1, day=1), day.replace(year=day.year + 1, month=1, day=1)
            elif name in ("month", "quarter"):
                size = 3 if name == "quarter" else 1
                m = (day.month - 1) // size * size
                a = day.replace(month=m + 1, day=1)
                b = dt.date(day.year + (m + size) // 12, (m + size) % 12 + 1, 1)
            elif name == "yearForWeekOfYear":
                year = self.week_of_year(d)[0]
                a, b = self.first_week(year), self.first_week(year + 1)
            elif name in ("weekOfYear", "weekOfMonth"):
                a = self.week_start(day)
                b = a + dt.timedelta(days=7)
            else:
                a, b = day, day + DAY
            return self.midnight(a), self.midnight(b)
        except (ValueError, OverflowError):
            return None

    def midnight(self, day: dt.date) -> float:
        return self.unix(dt.datetime(day.year, day.month, day.day))

    # --- matching

    def _days(self, start: dt.date, want: Dict[str, int], back: bool, lenient: bool) -> Iterator[Tuple[dt.date, bool]]:
        """The days that match the date part of the components, from `start` on (or back), and if exactly."""
        off = YEAR_OFFSETS.get(self.ident, 0)
        year, month = want.get("year"), want.get("month")
        year = year - off if year is not None else None
        quarter, dom, step = want.get("quarter"), want.get("day"), -1 if back else 1
        weeks = {k: want[k] for k in ("weekday", "weekdayOrdinal", "weekOfMonth", "weekOfYear", "yearForWeekOfYear")
                 if k in want}
        y, m = start.year, start.month
        for _ in range(12 * 60):
            if not 1 <= y <= 9998 or (year is not None and (y > year if not back else y < year)):
                return
            if (year in (None, y)) and month in (None, m) and quarter in (None, (m - 1) // 3 + 1):
                length = pycalendar.monthrange(y, m)[1]
                days = range(1, length + 1) if dom is None else [dom] if 1 <= dom <= length else []
                if back:
                    days = reversed(days)
                for n in days:
                    d = dt.date(y, m, n)
                    if (d < start) if not back else (d > start):
                        continue
                    if weeks:
                        have = self.fields(dt.datetime(y, m, n))
                        if "weekdayOrdinal" in weeks and weeks["weekdayOrdinal"] < 0:
                            have["weekdayOrdinal"] = -((length - n) // 7 + 1)
                        if any(have[k] != x for k, x in weeks.items()):
                            continue
                    yield d, True
                if lenient and month is not None and dom is not None and dom > length:
                    yield dt.date(y, m, length) + DAY, False           # 30 February: the 1st of March
            m += step
            if m in (0, 13):
                y, m = y + step, 12 if back else 1

    def matches(self, start: float, want: Dict[str, int], options: int) -> Iterator[Tuple[float, bool]]:
        """The dates after (or before) `start` that match, in order, and if they match exactly."""
        want = {k: v for k, v in want.items() if k in UNITS and v != UNDEFINED and k != "era"}
        if not want:
            return
        back, strict = bool(options & BACKWARDS), bool(options & STRICT)
        time_keys = [k for k in ("hour", "minute", "second") if k in want]
        spans = {"hour": range(24), "minute": range(60), "second": range(60)}
        choices = {}
        for i, k in enumerate(("hour", "minute", "second")):
            if k in want:
                choices[k] = [want[k]]
            else:                      # a finer unit than any asked for is 0, a coarser one is any
                finer = any(x in want for x in ("hour", "minute", "second", "nanosecond")[i + 1:])
                choices[k] = spans[k] if finer else [0]
        nano = want.get("nanosecond", 0)
        first = self.local(start).date()
        last = None
        for day, exact in self._days(first, want, back, not strict):
            midnight = dt.datetime(day.year, day.month, day.day)
            if not exact and not options & (NEXT_PRESERVING | PREVIOUS_PRESERVING):
                times = [(0, 0, 0)]
            else:
                times = ((h, m, s) for h in (reversed(choices["hour"]) if back else choices["hour"])
                         for m in (reversed(choices["minute"]) if back else choices["minute"])
                         for s in (reversed(choices["second"]) if back else choices["second"]))
            for h, m, s in times:
                if day == first and not time_keys and not nano and not back and self.unix(midnight) <= start:
                    break
                try:
                    wall = midnight + dt.timedelta(hours=h, minutes=m, seconds=s, microseconds=nano / 1000)
                except OverflowError:
                    return
                when, ok = self._resolve(wall, options)
                if when is None or ((when >= start) if back else (when <= start)) or when == last:
                    continue
                last = when
                yield when, ok and exact

    def _resolve(self, wall: dt.datetime, options: int) -> Tuple[Optional[float], bool]:
        """The time for a clock reading: one that a clock change skips or repeats follows the options."""
        a = wall.replace(tzinfo=self.tz, fold=0)
        b = a.replace(fold=1)
        if a.utcoffset() == b.utcoffset():
            return a.timestamp(), True
        if a.utcoffset() > b.utcoffset():                        # repeated: the first, unless the last is asked for
            return (b if options & LAST else a).timestamp(), True
        if options & STRICT:
            return None, False
        if options & NEXT_PRESERVING:
            return a.timestamp(), False
        if options & PREVIOUS_PRESERVING:
            return b.timestamp(), False
        lo, hi = b.timestamp(), a.timestamp()                    # the first moment after the gap
        before = self.local(lo).utcoffset()
        while hi - lo > 0.5:
            mid = (lo + hi) / 2
            if self.local(mid).utcoffset() == before:
                lo = mid
            else:
                hi = mid
        return float(round(hi)), False


def weekday_of(d) -> int:
    return d.isoweekday() % 7 + 1                                # Sunday 1 ... Saturday 7


class Components:
    def __init__(self):
        self.values: Dict[str, int] = {}
        self.calendar = 0
        self.zone = 0
        self.leap_month = False
        self.repeated_day = False

    def given(self) -> Dict[str, int]:
        return {k: v for k, v in self.values.items() if v != UNDEFINED}


def _comps(R: Runtime, obj: int) -> Components:
    c = R.state.get(obj)
    if not isinstance(c, Components):
        c = R.state[obj] = Components()
    return c


def _cal(R: Runtime, obj: int) -> Calendar:
    c = R.state.get(obj)
    if not isinstance(c, Calendar):
        c = R.state[obj] = Calendar(region=_host_locale())
    return c


def new_calendar(R: Runtime, ident: str = "gregorian") -> int:
    obj = R.alloc(R.host("NSCalendar"))
    R.state[obj] = Calendar(ident, _host_locale())
    return obj


def new_components(R: Runtime, values: Dict[str, int]) -> int:
    obj = R.alloc(R.host("NSDateComponents"))
    _comps(R, obj).values.update(values)
    return obj


def _ret_date(R: Runtime, unix: Optional[float]) -> None:
    R.ret(new_date(R, unix) if unix is not None else 0)


def _ret_range(R: Runtime, loc: int, length: int) -> None:
    R.ret(loc)
    R.m.set_x(1, length)


def _put(R: Runtime, ptr: int, v: int) -> None:
    if ptr:
        R.m.put_u64(ptr, v & MASK)


def _with_zone(R: Runtime, cal: Calendar, comps: Components) -> Calendar:
    """The calendar, in the components' own time zone if they have one."""
    if not comps.zone:
        return cal
    c = Calendar(cal.ident)
    c.__dict__.update(cal.__dict__)
    c.zone = zone_name(R, comps.zone)
    return c


# ======================================================================= NSCalendar: identity and settings

@classmethod_("NSCalendar", "currentCalendar")
def _cal_current(R, cls, sel):
    R.ret(new_calendar(R))


@classmethod_("NSCalendar", "autoupdatingCurrentCalendar")
def _cal_autoupdating(R, cls, sel):
    obj = R.state.get(("auto-calendar",))                        # one object: Swift's Calendar compares it
    if not obj:
        obj = R.state[("auto-calendar",)] = new_calendar(R)
    R.ret(obj)


@classmethod_("NSCalendar", "calendarWithIdentifier:")
def _cal_with(R, cls, sel):
    obj = R.alloc(R.host("NSCalendar"))
    R.state[obj] = Calendar(py_str(R, R.x(2)))
    R.ret(obj)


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
    _cal(R, obj).zone = zone_name(R, R.x(2)) if R.x(2) else None


@method("NSCalendar", "firstWeekday")
def _cal_first(R, obj, sel):
    R.ret(_cal(R, obj).first_weekday)


@method("NSCalendar", "setFirstWeekday:")
def _cal_set_first(R, obj, sel):
    if 1 <= R.x(2) <= 7:
        _cal(R, obj).first_weekday = R.x(2)


@method("NSCalendar", "minimumDaysInFirstWeek")
def _cal_min_days(R, obj, sel):
    R.ret(_cal(R, obj).min_days)


@method("NSCalendar", "setMinimumDaysInFirstWeek:")
def _cal_set_min_days(R, obj, sel):
    if 1 <= R.x(2) <= 7:
        _cal(R, obj).min_days = R.x(2)


@method("NSCalendar", "locale")
def _cal_locale(R, obj, sel):
    loc = _cal(R, obj).locale
    R.ret(new_locale(R, loc) if loc is not None else 0)


@method("NSCalendar", "setLocale:")
def _cal_set_locale(R, obj, sel):
    if R.x(2):
        _cal(R, obj).follow(locale_id(R, R.x(2)))
    else:
        _cal(R, obj).locale = None


@method("NSCalendar", "copy", "copyWithZone:")
def _cal_copy(R, obj, sel):
    new = R.alloc(R.class_of(obj))
    c = R.state[new] = Calendar()
    c.__dict__.update(_cal(R, obj).__dict__)
    R.ret(new)


@method("NSCalendar", "isEqual:")
def _cal_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other == obj or (other and R.is_kind(other, "NSCalendar") and _cal(R, obj).key() == _cal(R, other).key())
          else 0)


@method("NSCalendar", "hash")
def _cal_hash(R, obj, sel):
    R.ret(hash(_cal(R, obj).ident) & 0x7FFFFFFFFFFFFFFF)


# ======================================================================= symbols (in English)

_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December"]
SYMBOLS = {"eraSymbols": ["BC", "AD"], "longEraSymbols": ["Before Christ", "Anno Domini"]}
for _infix in ("", "Standalone"):
    for _kind, _full in (("Weekday", _DAYS), ("Month", _MONTHS)):
        for _pre, _cut in (("", None), ("short", 3), ("veryShort", 1)):
            _key = _pre + _infix + _kind + "Symbols"
            SYMBOLS[_key[0].lower() + _key[1:]] = [s[:_cut] for s in _full]
    SYMBOLS["standaloneQuarterSymbols" if _infix else "quarterSymbols"] = [
        f"{n} quarter" for n in ("1st", "2nd", "3rd", "4th")]
    SYMBOLS[f"short{_infix}QuarterSymbols"] = ["Q1", "Q2", "Q3", "Q4"]


@method("NSCalendar", *SYMBOLS)
def _cal_symbols(R, obj, sel):
    R.ret(new_array(R, [new_string(R, s) for s in SYMBOLS[sel]]))


@method("NSCalendar", "AMSymbol", "PMSymbol")
def _cal_ampm(R, obj, sel):
    R.ret(new_string(R, sel[:2]))


# ======================================================================= components of a date, and back

def _fill(R: Runtime, cal: Calendar, unix: float, units: int) -> int:
    d = cal.local(unix)
    values = cal.fields(d)
    # (a double holds today's dates to a few hundred nanoseconds; datetime rounds those away)
    values["nanosecond"] = int((unix - unix // 1) * 1e9) if d.microsecond else 0
    comps = new_components(R, {n: values[n] for n, bit in UNITS.items() if units & bit})
    if units & 256:
        _comps(R, comps).values["weekOfYear"] = values["weekOfYear"]
    return comps


@method("NSCalendar", "components:fromDate:")
def _cal_components(R, obj, sel):
    units, cal = R.x(2), _cal(R, obj)
    comps = _fill(R, cal, date_value(R, R.x(3)), units)
    if units & CALENDAR_UNIT:
        _comps(R, comps).calendar = R.send(obj, "copy")
    if units & ZONE_UNIT:
        _comps(R, comps).zone = new_zone(R, cal.zone or _local_zone_name())
    R.ret(comps)


@method("NSCalendar", "componentsInTimeZone:fromDate:")
def _cal_components_in(R, obj, sel):
    zone, when = R.x(2), date_value(R, R.x(3))
    copy = R.send(obj, "copy")
    cal = _cal(R, copy)
    cal.zone = zone_name(R, zone)
    comps = _fill(R, cal, when, sum(UNITS.values()))
    _comps(R, comps).calendar, _comps(R, comps).zone = copy, zone
    R.ret(comps)


@method("NSCalendar", "component:fromDate:")
def _cal_component(R, obj, sel):
    cal, name = _cal(R, obj), NAMES.get(R.x(2))
    unix = date_value(R, R.x(3))
    if name == "nanosecond":
        return R.ret(int((unix - unix // 1) * 1e9))
    R.ret(cal.fields(cal.local(unix)).get(name, UNDEFINED) & MASK)


@method("NSCalendar", "dateFromComponents:")
def _cal_date_from(R, obj, sel):
    c = _comps(R, R.x(2))
    _ret_date(R, _with_zone(R, _cal(R, obj), c).make(c.given()))


@method("NSCalendar", "getEra:year:month:day:fromDate:", "getHour:minute:second:nanosecond:fromDate:",
        "getEra:yearForWeekOfYear:weekOfYear:weekday:fromDate:")
def _cal_get(R, obj, sel):
    cal = _cal(R, obj)
    f = cal.fields(cal.local(date_value(R, R.x(6))))
    names = sel.split(":")[:4]
    for reg, name in zip((2, 3, 4, 5), [names[0][3:].lower()] + names[1:]):
        _put(R, R.x(reg), f[name])


@method("NSCalendar", "dateWithEra:year:month:day:hour:minute:second:nanosecond:",
        "dateWithEra:yearForWeekOfYear:weekOfYear:weekday:hour:minute:second:nanosecond:")
def _cal_date_with(R, obj, sel):
    # era x2, then the names in order up to x7; second and nanosecond are on the stack
    names = sel.split(":")[1:8]
    values = [R.x(i) for i in range(3, 8)] + [R.m.u64(R.m.sp), R.m.u64(R.m.sp + 8)]
    _ret_date(R, _cal(R, obj).make({n: _signed(v) for n, v in zip(names, values)}))


# ======================================================================= arithmetic

@method("NSCalendar", "dateByAddingComponents:toDate:options:")
def _cal_add_components(R, obj, sel):
    c = _comps(R, R.x(2))
    _ret_date(R, _with_zone(R, _cal(R, obj), c).add(date_value(R, R.x(3)), c.given(), bool(R.x(4) & WRAP)))


@method("NSCalendar", "dateByAddingUnit:value:toDate:options:")
def _cal_add_unit(R, obj, sel):
    name = NAMES.get(R.x(2))
    _ret_date(R, _cal(R, obj).add(date_value(R, R.x(4)), {name: _signed(R.x(3))}, bool(R.x(5) & WRAP)) if name else None)


@method("NSCalendar", "components:fromDate:toDate:options:")
def _cal_difference(R, obj, sel):
    R.ret(new_components(R, _cal(R, obj).difference(date_value(R, R.x(3)), date_value(R, R.x(4)), R.x(2))))


@method("NSCalendar", "components:fromDateComponents:toDateComponents:options:")
def _cal_difference_components(R, obj, sel):
    cal = _cal(R, obj)
    a, b = (_with_zone(R, cal, c).make(c.given()) for c in (_comps(R, R.x(3)), _comps(R, R.x(4))))
    R.ret(new_components(R, cal.difference(a or 0.0, b or 0.0, R.x(2))))


@method("NSCalendar", "startOfDayForDate:")
def _cal_start_of_day(R, obj, sel):
    cal = _cal(R, obj)
    _ret_date(R, cal.midnight(cal.local(date_value(R, R.x(2))).date()))


@method("NSCalendar", "rangeOfUnit:startDate:interval:forDate:")
def _cal_unit_bounds(R, obj, sel):
    name = NAMES.get(R.x(2))
    b = _cal(R, obj).bounds(name, date_value(R, R.x(5))) if name else None
    if b is None:
        return R.ret(0)
    _put_interval(R, R.x(3), R.x(4), b)


def _put_interval(R: Runtime, datep: int, tip: int, bounds: Tuple[float, float]) -> None:
    import struct

    if datep:
        R.m.put_u64(datep, new_date(R, bounds[0]))
    if tip:
        R.m.write(tip, struct.pack("<d", bounds[1] - bounds[0]))
    R.ret(1)


# ======================================================================= comparing and matching

@method("NSCalendar", "isDateInToday:", "isDateInYesterday:", "isDateInTomorrow:", "isDateInWeekend:")
def _cal_is_day(R, obj, sel):
    cal = _cal(R, obj)
    d = cal.local(date_value(R, R.x(2))).date()
    today = cal.local(time.time()).date()
    R.ret(1 if {"isDateInToday:": d == today, "isDateInYesterday:": d == today - DAY,
                "isDateInTomorrow:": d == today + DAY, "isDateInWeekend:": d.weekday() >= 5}[sel] else 0)


@method("NSCalendar", "isDate:inSameDayAsDate:")
def _cal_same_day(R, obj, sel):
    cal = _cal(R, obj)
    R.ret(1 if cal.local(date_value(R, R.x(2))).date() == cal.local(date_value(R, R.x(3))).date() else 0)


@method("NSCalendar", "compareDate:toDate:toUnitGranularity:", "isDate:equalToDate:toUnitGranularity:")
def _cal_compare(R, obj, sel):
    cal, name = _cal(R, obj), NAMES.get(R.x(4), "day")
    a, b = date_value(R, R.x(2)), date_value(R, R.x(3))
    sa, sb = cal.bounds(name, a), cal.bounds(name, b)
    if name == "nanosecond" or sa is None or sb is None:
        sa, sb = (a,), (b,)
    order = (sa[0] > sb[0]) - (sa[0] < sb[0])
    R.ret(order & MASK if sel.startswith("compare") else 1 if order == 0 else 0)


@method("NSCalendar", "date:matchesComponents:")
def _cal_date_matches(R, obj, sel):
    c = _comps(R, R.x(3))
    cal = _with_zone(R, _cal(R, obj), c)
    have = cal.fields(cal.local(date_value(R, R.x(2))))
    R.ret(1 if all(have.get(k) == v for k, v in c.given().items() if k != "nanosecond") else 0)


@method("NSCalendar", "nextDateAfterDate:matchingComponents:options:")
def _cal_next_matching(R, obj, sel):
    c = _comps(R, R.x(3))
    hit = next(_with_zone(R, _cal(R, obj), c).matches(date_value(R, R.x(2)), c.given(), R.x(4)), None)
    _ret_date(R, hit[0] if hit else None)


@method("NSCalendar", "nextDateAfterDate:matchingUnit:value:options:")
def _cal_next_unit(R, obj, sel):
    name = NAMES.get(R.x(3))
    hit = next(_cal(R, obj).matches(date_value(R, R.x(2)), {name: _signed(R.x(4))}, R.x(5)), None) if name else None
    _ret_date(R, hit[0] if hit else None)


@method("NSCalendar", "nextDateAfterDate:matchingHour:minute:second:options:")
def _cal_next_hms(R, obj, sel):
    want = {"hour": R.x(3), "minute": R.x(4), "second": R.x(5)}
    hit = next(_cal(R, obj).matches(date_value(R, R.x(2)), want, R.x(6)), None)
    _ret_date(R, hit[0] if hit else None)


@method("NSCalendar", "enumerateDatesStartingAfterDate:matchingComponents:options:usingBlock:")
def _cal_enumerate(R, obj, sel):
    c = _comps(R, R.x(3))
    block = R.x(5)
    stop = R.m.libc.malloc_(16)
    R.m.write(stop, b"\0" * 16)
    for when, exact in _with_zone(R, _cal(R, obj), c).matches(date_value(R, R.x(2)), c.given(), R.x(4)):
        call_block(R, block, new_date(R, when), 1 if exact else 0, stop)
        if R.m.read(stop, 1)[0]:
            return
    call_block(R, block, 0, 0, stop)                              # nothing (more) matches


@method("NSCalendar", "dateBySettingUnit:value:ofDate:options:")
def _cal_set_unit(R, obj, sel):
    cal, name, value = _cal(R, obj), NAMES.get(R.x(2)), _signed(R.x(3))
    unix = date_value(R, R.x(4))
    if name is None:
        return R.ret(0)
    if cal.fields(cal.local(unix)).get(name) == value:
        return _ret_date(R, unix)
    hit = next(cal.matches(unix, {name: value}, R.x(5)), None)     # (as documented: the next date it is true for)
    _ret_date(R, hit[0] if hit else None)


@method("NSCalendar", "dateBySettingHour:minute:second:ofDate:options:")
def _cal_set_hms(R, obj, sel):
    cal = _cal(R, obj)
    h, m, s = (_signed(R.x(i)) for i in (2, 3, 4))
    if not (0 <= h < 24 and 0 <= m < 60 and 0 <= s < 60):
        return R.ret(0)
    day = cal.local(date_value(R, R.x(5))).replace(tzinfo=None, hour=h, minute=m, second=s, microsecond=0)
    _ret_date(R, cal._resolve(day, R.x(6))[0])


def _weekend(cal: Calendar, day: dt.date) -> Tuple[float, float]:
    saturday = day - dt.timedelta(days=(day.weekday() - 5) % 7)
    return cal.midnight(saturday), cal.midnight(saturday + dt.timedelta(days=2))


@method("NSCalendar", "rangeOfWeekendStartDate:interval:containingDate:")
def _cal_weekend(R, obj, sel):
    cal = _cal(R, obj)
    day = cal.local(date_value(R, R.x(4))).date()
    if day.weekday() < 5:
        return R.ret(0)
    _put_interval(R, R.x(2), R.x(3), _weekend(cal, day))


@method("NSCalendar", "nextWeekendStartDate:interval:options:afterDate:")
def _cal_next_weekend(R, obj, sel):
    cal = _cal(R, obj)
    day = cal.local(date_value(R, R.x(5))).date()
    if R.x(4) & BACKWARDS:
        day -= dt.timedelta(days=(day.weekday() - 5) % 7 + 1 if day.weekday() >= 5 else 0)
    else:
        day += dt.timedelta(days=(4 - day.weekday()) % 7 + 1)
    _put_interval(R, R.x(2), R.x(3), _weekend(cal, day))


# ======================================================================= ranges

@method("NSCalendar", "maximumRangeOfUnit:", "minimumRangeOfUnit:")
def _cal_unit_range(R, obj, sel):
    big = sel.startswith("max")
    _ret_range(R, *{"era": (0, 2), "year": (1, 9998), "yearForWeekOfYear": (1, 9998), "month": (1, 12),
                    "day": (1, 31 if big else 28), "hour": (0, 24), "minute": (0, 60), "second": (0, 60),
                    "weekday": (1, 7), "weekdayOrdinal": (1, 5 if big else 4), "quarter": (1, 4),
                    "weekOfMonth": (1, 6 if big else 4), "weekOfYear": (1, 53 if big else 52),
                    "nanosecond": (0, 1000000000)}.get(NAMES.get(R.x(2)), (NOT_FOUND, NOT_FOUND)))


@method("NSCalendar", "rangeOfUnit:inUnit:forDate:")
def _cal_range(R, obj, sel):
    cal = _cal(R, obj)
    small, big = NAMES.get(R.x(2)), NAMES.get(R.x(3))
    d = cal.local(date_value(R, R.x(4)))
    order = ["era", "year", "quarter", "month", "weekOfYear", "day", "hour", "minute", "second", "nanosecond"]
    rank = {n: i for i, n in enumerate(order)}
    rank.update(yearForWeekOfYear=1, weekOfMonth=4, weekday=5, weekdayOrdinal=5)
    if small is None or big is None or rank[small] <= rank[big]:
        return _ret_range(R, NOT_FOUND, NOT_FOUND)
    fixed = {"hour": (0, 24), "minute": (0, 60), "second": (0, 60), "nanosecond": (0, 1000000000), "weekday": (1, 7),
             "month": (1, 12), "quarter": (1, 4), "year": (1, 9998), "yearForWeekOfYear": (1, 9998)}
    if small == "month" and big == "quarter":
        return _ret_range(R, (d.month - 1) // 3 * 3 + 1, 3)
    if small in fixed:
        return _ret_range(R, *fixed[small])
    length = pycalendar.monthrange(d.year, d.month)[1]
    if big in ("month", "weekOfMonth", "weekOfYear") and small in ("day", "weekdayOrdinal", "weekOfMonth"):
        if small == "weekdayOrdinal":
            return _ret_range(R, 1, (length + 6) // 7)
        if small == "weekOfMonth":
            weeks = [cal.fields(d.replace(day=n))["weekOfMonth"] for n in (1, length)]
            return _ret_range(R, weeks[0], weeks[1] - weeks[0] + 1)
        if big == "month":
            return _ret_range(R, 1, length)
        start = cal.week_start(d.date())
        days = [x.day for x in (start + dt.timedelta(days=i) for i in range(7)) if x.month == d.month]
        return _ret_range(R, days[0], len(days))
    a, b = cal.bounds(big, date_value(R, R.x(4))) or (0.0, 0.0)
    days = round((b - a) / 86400)
    if small == "day":
        return _ret_range(R, 1, days)
    if small == "weekOfYear" and big in ("year", "yearForWeekOfYear"):
        year = d.year if big == "year" else cal.week_of_year(d)[0]
        return _ret_range(R, 1, (cal.first_week(year + 1) - cal.first_week(year)).days // 7)
    if small == "weekOfYear":
        weeks = sorted({cal.week_of_year(cal.local(a + 43200 + 86400 * i))[1] for i in range(days)})
        return _ret_range(R, weeks[0], len(weeks))
    _ret_range(R, 1, (days + 6) // 7)


@method("NSCalendar", "ordinalityOfUnit:inUnit:forDate:")
def _cal_ordinality(R, obj, sel):
    cal = _cal(R, obj)
    small, big = NAMES.get(R.x(2)), NAMES.get(R.x(3))
    unix = date_value(R, R.x(4))
    d = cal.local(unix)
    b = cal.bounds(big, unix) if big else None
    if b is None or small is None:
        return R.ret(NOT_FOUND)
    first = cal.local(b[0])
    days = (d.date() - first.date()).days
    if small in ("day", "weekday"):
        v = days // (7 if small == "weekday" and big not in ("weekOfYear", "weekOfMonth") else 1) + 1
    elif small == "month":
        v = (d.year - first.year) * 12 + d.month - first.month + 1
    elif small == "quarter":
        v = (d.year - first.year) * 4 + (d.month - 1) // 3 - (first.month - 1) // 3 + 1
    elif small in ("year", "yearForWeekOfYear"):
        v = d.year if big == "era" else NOT_FOUND
    elif small == "weekOfYear" and big in ("year", "yearForWeekOfYear"):
        v = cal.week_of_year(d)[1]
    elif small == "weekOfMonth" and big == "month":
        v = cal.fields(d)["weekOfMonth"]
    elif small in ("weekOfYear", "weekOfMonth", "weekdayOrdinal"):
        v = days // 7 + 1
    elif small in ("hour", "minute", "second"):
        v = int((unix - b[0]) // {"hour": 3600, "minute": 60, "second": 1}[small]) + 1
    else:
        v = int((unix - b[0]) * 1e9) + 1
    R.ret(v if 1 <= v <= NOT_FOUND else NOT_FOUND)


# ======================================================================= NSDateComponents

for _name in UNITS:
    def _getter(R, obj, sel, name=_name):
        R.ret(_comps(R, obj).values.get(name, UNDEFINED) & MASK)

    def _setter(R, obj, sel, name=_name):
        _comps(R, obj).values[name] = _signed(R.x(2))
    method("NSDateComponents", _name)(_getter)
    method("NSDateComponents", "set" + _name[0].upper() + _name[1:] + ":")(_setter)


@method("NSDateComponents", "week")
def _comps_week(R, obj, sel):
    R.ret(_comps(R, obj).values.get("weekOfYear", UNDEFINED) & MASK)


@method("NSDateComponents", "setWeek:")
def _comps_set_week(R, obj, sel):
    _comps(R, obj).values["weekOfYear"] = _signed(R.x(2))


@method("NSDateComponents", "init")
def _comps_init(R, obj, sel):
    _comps(R, obj)
    R.ret(obj)


@method("NSDateComponents", "valueForComponent:")
def _comps_value(R, obj, sel):
    R.ret(_comps(R, obj).values.get(NAMES.get(R.x(2)), UNDEFINED) & MASK)


@method("NSDateComponents", "setValue:forComponent:")
def _comps_set_value(R, obj, sel):
    if R.x(3) in NAMES:
        _comps(R, obj).values[NAMES[R.x(3)]] = _signed(R.x(2))


@method("NSDateComponents", "calendar", "timeZone")
def _comps_get_object(R, obj, sel):
    c = _comps(R, obj)
    R.ret(c.calendar if sel == "calendar" else c.zone)


@method("NSDateComponents", "setCalendar:", "setTimeZone:")
def _comps_set_object(R, obj, sel):
    c = _comps(R, obj)
    value = R.send(R.x(2), "copy") if R.x(2) else 0
    if sel == "setCalendar:":
        c.calendar = value
    else:
        c.zone = value


@method("NSDateComponents", "isLeapMonth")
def _comps_leap(R, obj, sel):
    R.ret(1 if _comps(R, obj).leap_month else 0)


@method("NSDateComponents", "setLeapMonth:")
def _comps_set_leap(R, obj, sel):
    _comps(R, obj).leap_month = bool(R.x(2) & 0xFF)


@method("NSDateComponents", "isRepeatedDay")
def _comps_repeated(R, obj, sel):
    R.ret(1 if _comps(R, obj).repeated_day else 0)


@method("NSDateComponents", "setRepeatedDay:")
def _comps_set_repeated(R, obj, sel):
    _comps(R, obj).repeated_day = bool(R.x(2) & 0xFF)


@method("NSDateComponents", "date")
def _comps_date(R, obj, sel):
    c = _comps(R, obj)
    _ret_date(R, _with_zone(R, _cal(R, c.calendar), c).make(c.given()) if c.calendar else None)


@method("NSDateComponents", "isValidDate", "isValidDateInCalendar:")
def _comps_valid(R, obj, sel):
    c = _comps(R, obj)
    cal = R.x(2) if sel.endswith(":") else c.calendar
    if not cal:
        return R.ret(0)
    k = _with_zone(R, _cal(R, cal), c)
    unix = k.make(c.given())
    have = k.fields(k.local(unix)) if unix is not None else {}
    R.ret(1 if unix is not None and all(have[n] == v for n, v in c.given().items() if n != "nanosecond") else 0)


@method("NSDateComponents", "copy", "copyWithZone:")
def _comps_copy(R, obj, sel):
    c = _comps(R, obj)
    new = R.alloc(R.class_of(obj))
    n = _comps(R, new)
    n.values, n.calendar, n.zone, n.leap_month = dict(c.values), c.calendar, c.zone, c.leap_month
    R.ret(new)


def _same(R: Runtime, a: int, b: int) -> bool:
    return a == b or bool(a and b and R.send(a, "isEqual:", b) & 0xFF)


@method("NSDateComponents", "isEqual:")
def _comps_equal(R, obj, sel):
    other = R.x(2)
    if not other or not R.is_kind(other, "NSDateComponents"):
        return R.ret(0)
    a, b = _comps(R, obj), _comps(R, other)
    R.ret(1 if a.given() == b.given() and a.leap_month == b.leap_month and _same(R, a.calendar, b.calendar)
          and _same(R, a.zone, b.zone) else 0)


@method("NSDateComponents", "hash")
def _comps_hash(R, obj, sel):
    R.ret(hash(tuple(sorted(_comps(R, obj).given().items()))) & 0x7FFFFFFFFFFFFFFF)


@method("NSDateComponents", "description")
def _comps_description(R, obj, sel):
    names = {"weekdayOrdinal": "Weekday Ordinal", "weekOfMonth": "Week of Month", "weekOfYear": "Week of Year",
             "yearForWeekOfYear": "Year for Week of Year"}
    rows = [f"    {names.get(k, k.capitalize())}: {v}" for k, v in _comps(R, obj).given().items()]
    R.ret(new_string(R, "\n".join([f"<NSDateComponents: 0x{obj:x}> {{"] + rows + ["}"])))


# ======================================================================= NSDateInterval

def _interval(R: Runtime, obj: int) -> Tuple[float, float]:
    """(start, duration)"""
    st = R.state.get(obj)
    if not isinstance(st, tuple):
        st = R.state[obj] = (time.time(), 0.0)
    return st


def new_interval(R: Runtime, start: float, duration: float) -> int:
    obj = R.alloc(R.host("NSDateInterval"))
    R.state[obj] = (start, duration)
    return obj


@method("NSDateInterval", "init")
def _di_init(R, obj, sel):
    _interval(R, obj)
    R.ret(obj)


@method("NSDateInterval", "initWithStartDate:duration:")
def _di_init_duration(R, obj, sel):
    R.state[obj] = (date_value(R, R.x(2)), R.d(0))
    R.ret(obj)


@method("NSDateInterval", "initWithStartDate:endDate:")
def _di_init_end(R, obj, sel):
    start = date_value(R, R.x(2))
    R.state[obj] = (start, date_value(R, R.x(3)) - start)
    R.ret(obj)


@method("NSDateInterval", "startDate")
def _di_start(R, obj, sel):
    R.ret(new_date(R, _interval(R, obj)[0]))


@method("NSDateInterval", "endDate")
def _di_end(R, obj, sel):
    R.ret(new_date(R, sum(_interval(R, obj))))


@method("NSDateInterval", "duration")
def _di_duration(R, obj, sel):
    R.ret_d(_interval(R, obj)[1])


@method("NSDateInterval", "compare:")
def _di_compare(R, obj, sel):
    a, b = _interval(R, obj), _interval(R, R.x(2))
    R.ret(((a > b) - (a < b)) & MASK)


@method("NSDateInterval", "isEqual:", "isEqualToDateInterval:")
def _di_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSDateInterval") and _interval(R, obj) == _interval(R, other) else 0)


@method("NSDateInterval", "hash")
def _di_hash(R, obj, sel):
    R.ret(hash(_interval(R, obj)) & 0x7FFFFFFFFFFFFFFF)


@method("NSDateInterval", "copy", "copyWithZone:")
def _di_copy(R, obj, sel):
    R.ret(obj)


@method("NSDateInterval", "containsDate:")
def _di_contains(R, obj, sel):
    start, length = _interval(R, obj)
    R.ret(1 if start <= date_value(R, R.x(2)) <= start + length else 0)


@method("NSDateInterval", "intersectsDateInterval:", "intersectionWithDateInterval:")
def _di_intersect(R, obj, sel):
    (a, la), (b, lb) = _interval(R, obj), _interval(R, R.x(2))
    lo, hi = max(a, b), min(a + la, b + lb)
    if sel.startswith("intersects"):
        return R.ret(1 if lo <= hi else 0)
    R.ret(new_interval(R, lo, hi - lo) if lo <= hi else 0)

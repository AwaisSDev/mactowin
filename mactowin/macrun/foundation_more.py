"""More Foundation: NSCalendar's era/component accessors and matching, NSTimer's designated initializer,
NSError's other localized strings, NSDictionaryOfVariableBindings, and the code-signing checks Sparkle makes.
"""

from __future__ import annotations

import datetime as dt
import time

from .foundation import Timer, new_string, py_str
from .foundation_collections import _new
from .foundation_time import UNITS, _cal, _comps, _from_components, _local_dt, date_value, new_date
from .libsystem import libc
from .objc import Runtime


# ======================================================================= NSCalendar

def _put(R: Runtime, ptr: int, v: int) -> None:
    if ptr:
        R.m.put_u64(ptr, v & 0xFFFFFFFFFFFFFFFF)


@_new("NSCalendar", "getEra:year:month:day:fromDate:")
def _cal_get_ymd(R, obj, sel):
    d = _local_dt(R, obj, date_value(R, R.x(6)))
    for reg, v in zip((2, 3, 4, 5), (1, d.year, d.month, d.day)):
        _put(R, R.x(reg), v)


@_new("NSCalendar", "getHour:minute:second:nanosecond:fromDate:")
def _cal_get_hms(R, obj, sel):
    d = _local_dt(R, obj, date_value(R, R.x(6)))
    for reg, v in zip((2, 3, 4, 5), (d.hour, d.minute, d.second, d.microsecond * 1000)):
        _put(R, R.x(reg), v)


@_new("NSCalendar", "getEra:yearForWeekOfYear:weekOfYear:weekday:fromDate:")
def _cal_get_week(R, obj, sel):
    d = _local_dt(R, obj, date_value(R, R.x(6)))
    y, w, _ = d.isocalendar()
    for reg, v in zip((2, 3, 4, 5), (1, y, w, d.isoweekday() % 7 + 1)):
        _put(R, R.x(reg), v)


@_new("NSCalendar", "dateWithEra:year:month:day:hour:minute:second:nanosecond:")
def _cal_date_with(R, obj, sel):
    # era x2, year x3, month x4, day x5, hour x6, minute x7, second and nanosecond on the stack
    second = R.m.u64(R.m.sp)
    nano = R.m.u64(R.m.sp + 8)
    vals = {"year": R.x(3), "month": R.x(4), "day": R.x(5), "hour": R.x(6), "minute": R.x(7),
            "second": second, "nanosecond": nano}
    unix = _from_components(R, obj, vals)
    R.ret(new_date(R, unix) if unix is not None else 0)


@_new("NSCalendar", "dateWithEra:yearForWeekOfYear:weekOfYear:weekday:hour:minute:second:nanosecond:")
def _cal_date_with_week(R, obj, sel):
    try:
        d = dt.date.fromisocalendar(R.x(3), R.x(4), (R.x(5) - 2) % 7 + 1)
    except ValueError:
        return R.ret(0)
    vals = {"year": d.year, "month": d.month, "day": d.day, "hour": R.x(6), "minute": R.x(7),
            "second": R.m.u64(R.m.sp), "nanosecond": R.m.u64(R.m.sp + 8)}
    unix = _from_components(R, obj, vals)
    R.ret(new_date(R, unix) if unix is not None else 0)


def _matches(R: Runtime, cal: int, d: dt.datetime, want: dict) -> bool:
    weekday = d.isoweekday() % 7 + 1
    have = {"year": d.year, "month": d.month, "day": d.day, "hour": d.hour, "minute": d.minute,
            "second": d.second, "weekday": weekday}
    return all(have.get(k, v) == v for k, v in want.items() if k in have)


@_new("NSCalendar", "nextDateAfterDate:matchingComponents:options:")
def _cal_next_matching(R, obj, sel):
    want = {k: v for k, v in _comps(R, R.x(3)).values.items() if v < 1 << 62}
    d = _local_dt(R, obj, date_value(R, R.x(2)))
    # step by the finest unit asked for; give up after about four years
    if any(k in want for k in ("second",)):
        step, limit = dt.timedelta(seconds=1), 86400 * 2
    elif "minute" in want:
        step, limit = dt.timedelta(minutes=1), 60 * 24 * 8
    elif "hour" in want:
        step, limit = dt.timedelta(hours=1), 24 * 400
    else:
        step, limit = dt.timedelta(days=1), 366 * 4
    base = d
    if step >= dt.timedelta(days=1):
        base = d.replace(hour=want.get("hour", 0), minute=want.get("minute", 0), second=want.get("second", 0),
                         microsecond=0)
    elif step >= dt.timedelta(hours=1):
        base = d.replace(minute=want.get("minute", 0), second=want.get("second", 0), microsecond=0)
    elif step >= dt.timedelta(minutes=1):
        base = d.replace(second=want.get("second", 0), microsecond=0)
    cur = base
    for _ in range(limit):
        if cur > d and _matches(R, obj, cur, want):
            return R.ret(new_date(R, cur.timestamp()))
        cur += step
    R.ret(0)


@_new("NSCalendar", "date:matchesComponents:")
def _cal_date_matches(R, obj, sel):
    want = {k: v for k, v in _comps(R, R.x(3)).values.items() if v < 1 << 62}
    R.ret(1 if _matches(R, obj, _local_dt(R, obj, date_value(R, R.x(2))), want) else 0)


@_new("NSCalendar", "compareDate:toDate:toUnitGranularity:")
def _cal_compare(R, obj, sel):
    a = _local_dt(R, obj, date_value(R, R.x(2)))
    b = _local_dt(R, obj, date_value(R, R.x(3)))
    unit = R.x(4)
    order = ["year", "month", "day", "hour", "minute", "second"]
    name = next((n for n, bit in UNITS.items() if bit == unit), "day")
    keys = order[:order.index(name) + 1] if name in order else order[:3]
    ka = tuple(getattr(a, k) for k in keys)
    kb = tuple(getattr(b, k) for k in keys)
    R.ret((-1 if ka < kb else 1 if ka > kb else 0) & 0xFFFFFFFFFFFFFFFF)


@_new("NSCalendar", "isDate:equalToDate:toUnitGranularity:")
def _cal_equal_to(R, obj, sel):
    a = _local_dt(R, obj, date_value(R, R.x(2)))
    b = _local_dt(R, obj, date_value(R, R.x(3)))
    name = next((n for n, bit in UNITS.items() if bit == R.x(4)), "day")
    order = ["year", "month", "day", "hour", "minute", "second"]
    keys = order[:order.index(name) + 1] if name in order else order[:3]
    R.ret(1 if all(getattr(a, k) == getattr(b, k) for k in keys) else 0)


@_new("NSCalendar", "dateBySettingHour:minute:second:ofDate:options:")
def _cal_set_hms(R, obj, sel):
    d = _local_dt(R, obj, date_value(R, R.x(5)))
    try:
        d = d.replace(hour=R.x(2), minute=R.x(3), second=R.x(4), microsecond=0)
    except ValueError:
        return R.ret(0)
    R.ret(new_date(R, d.timestamp()))


@_new("NSCalendar", "maximumRangeOfUnit:", "minimumRangeOfUnit:")
def _cal_unit_range(R, obj, sel):
    name = next((n for n, bit in UNITS.items() if bit == R.x(2)), "day")
    lo, n = {"month": (1, 12), "day": (1, 31 if sel.startswith("max") else 28), "hour": (0, 24),
             "minute": (0, 60), "second": (0, 60), "weekday": (1, 7), "weekOfYear": (1, 53)}.get(name, (1, 1))
    R.ret(lo)
    R.m.set_x(1, n)


@_new("NSCalendar", "ordinalityOfUnit:inUnit:forDate:")
def _cal_ordinality(R, obj, sel):
    small = next((n for n, bit in UNITS.items() if bit == R.x(2)), "day")
    big = next((n for n, bit in UNITS.items() if bit == R.x(3)), "month")
    d = _local_dt(R, obj, date_value(R, R.x(4)))
    if small == "day" and big == "year":
        v = d.timetuple().tm_yday
    elif small == "day" and big in ("month",):
        v = d.day
    elif small == "weekday" and big in ("weekOfMonth", "weekOfYear"):
        v = (d.isoweekday() - _cal(R, obj).first_weekday + 1) % 7 + 1
    elif small == "month" and big == "year":
        v = d.month
    elif small in ("weekOfMonth",) and big == "month":
        v = (d.day - 1) // 7 + 1
    elif small == "hour" and big == "day":
        v = d.hour + 1
    else:
        v = 1
    R.ret(v)


# ======================================================================= NSTimer

@_new("NSTimer", "initWithFireDate:interval:target:selector:userInfo:repeats:")
def _timer_init_fire(R, obj, sel):
    t = Timer(max(R.d(0), 0.0001), bool(R.x(6) & 0xFF), R.x(3), R.sel_name(R.x(4)), R.x(5))
    t.first = date_value(R, R.x(2)) - time.time() if R.x(2) else None
    R.state[obj] = t
    R.ret(obj)


@_new("NSTimer", "initWithFireDate:interval:repeats:block:")
def _timer_init_fire_block(R, obj, sel):
    block = R.send(R.x(4), "copy") or R.x(4)
    t = Timer(max(R.d(0), 0.0001), bool(R.x(3) & 0xFF), block=block)
    t.first = date_value(R, R.x(2)) - time.time() if R.x(2) else None
    R.state[obj] = t
    R.ret(obj)


@_new("NSTimer", "fireDate")
def _timer_fire_date(R, obj, sel):
    t = R.state.get(obj)
    first = getattr(t, "first", None) if t else None
    R.ret(new_date(R, time.time() + (first if first is not None else (t.interval if t else 0))))


@_new("NSTimer", "setFireDate:")
def _timer_set_fire_date(R, obj, sel):
    from .foundation import _schedule
    t = R.state.get(obj)
    if not isinstance(t, Timer):
        return
    t.first = date_value(R, R.x(2)) - time.time()
    if t.handle is not None and t.valid:
        from .appkit import gui
        gui(R).cancel(t.handle)
        _schedule(R, obj)


@_new("NSTimer", "timeInterval")
def _timer_interval(R, obj, sel):
    t = R.state.get(obj)
    R.ret_d(t.interval if isinstance(t, Timer) and t.repeats else 0.0)


@_new("NSTimer", "setTolerance:")
def _timer_set_tolerance(R, obj, sel):
    pass


@_new("NSTimer", "tolerance")
def _timer_tolerance(R, obj, sel):
    R.ret_d(0.0)


# ======================================================================= NSError

def _info_string(R: Runtime, err: int, key: str) -> int:
    st = R.state.get(err)
    info = st[2] if isinstance(st, tuple) and len(st) > 2 else 0
    d = R.state.get(info) if info else None
    if isinstance(d, dict):
        hit = d.get(("s", key))
        if hit:
            return hit[1]
    return 0


@_new("NSError", "localizedFailureReason")
def _error_reason(R, obj, sel):
    R.ret(_info_string(R, obj, "NSLocalizedFailureReason"))


@_new("NSError", "localizedRecoverySuggestion")
def _error_suggestion(R, obj, sel):
    R.ret(_info_string(R, obj, "NSLocalizedRecoverySuggestion"))


@_new("NSError", "localizedRecoveryOptions")
def _error_options(R, obj, sel):
    R.ret(_info_string(R, obj, "NSLocalizedRecoveryOptions"))


@_new("NSError", "recoveryAttempter", "helpAnchor")
def _error_misc(R, obj, sel):
    R.ret(_info_string(R, obj, "NSRecoveryAttempter" if sel == "recoveryAttempter" else "NSHelpAnchor"))


@_new("NSError", "underlyingErrors")
def _error_underlying(R, obj, sel):
    from .foundation import new_array
    u = _info_string(R, obj, "NSUnderlyingError")
    R.ret(new_array(R, [u] if u else []))


# ======================================================================= NSDictionaryOfVariableBindings

@libc("_NSDictionaryOfVariableBindings")
def _dict_of_bindings(L):
    # (NSString *commaSeparatedKeys, id firstValue, ...): the rest of the values are variadic (stack)
    R = L.m.objc
    names = [n.strip() for n in py_str(R, L.arg(0)).split(",") if n.strip()]
    values = [L.arg(1)] + [L.m.u64(L.m.sp + 8 * i) for i in range(max(0, len(names) - 1))]
    from .foundation_collections import new_dictionary
    L.ret(new_dictionary(R, [(new_string(R, n), v) for n, v in zip(names, values) if v]))


# ======================================================================= code signing (Security), for Sparkle

ERR_SEC_CS_UNSIGNED = -67062 & 0xFFFFFFFF


@libc("SecStaticCodeCreateWithPath", "SecCodeCopySelf", "SecCodeCopyGuestWithAttributes")
def _sec_code_create(L):
    out = L.arg(2) if L.stub_kind == "SecStaticCodeCreateWithPath" else (L.arg(1) if L.stub_kind == "SecCodeCopySelf"
                                                                        else L.arg(3))
    if out:
        L.m.put_u64(out, 0)
    L.ret(ERR_SEC_CS_UNSIGNED)          # mactowin runs programs as unsigned code


@libc("SecCodeCopyDesignatedRequirement", "SecCodeCopySigningInformation", "SecRequirementCopyString",
      "SecRequirementCreateWithString", "SecCodeCopyStaticCode")
def _sec_code_info(L):
    out = {"SecCodeCopyDesignatedRequirement": 2, "SecCodeCopySigningInformation": 2,
           "SecRequirementCopyString": 2, "SecRequirementCreateWithString": 2, "SecCodeCopyStaticCode": 2}[L.stub_kind]
    if L.arg(out):
        L.m.put_u64(L.arg(out), 0)
    L.ret(ERR_SEC_CS_UNSIGNED)


@libc("SecStaticCodeCheckValidity", "SecStaticCodeCheckValidityWithErrors", "SecCodeCheckValidity",
      "SecCodeCheckValidityWithErrors")
def _sec_check(L):
    L.ret(ERR_SEC_CS_UNSIGNED)


"""More of Foundation: NSUserDefaults in full (data, dates and URLs kept in its JSON file; suites; the
typed getters converting as Apple's do), NSByteCountFormatter, NSNumberFormatter, NSValueTransformer,
NSLock and its kin on green threads, NSCache, NSJSONSerialization, NSRegularExpression with
NSTextCheckingResult, NSScanner, NSUndoManager and NSProcessInfo's extras."""

from __future__ import annotations

import base64
import datetime as dt
import json
import math
import os
import re
import time
import unicodedata
from typing import List, Optional, Tuple

from . import language
from .foundation import (_defaults, bool_number, _save_defaults, info_plist, new_array, new_number, new_string,
                         post_notification, py_str, py_value)
from .foundation_collections import _cls_new, _items, _new, _raise, new_dictionary, signed
from .foundation_extras import _set_error
from .foundation_plist import from_plist, to_plist
from .foundation_time import from_unix
from .objc import _HOST_CLASSES, Runtime, call_block, classmethod_, host_class, method

for _n, _s in (("NSFormatter", "NSObject"), ("NSByteCountFormatter", "NSFormatter"),
               ("NSNumberFormatter", "NSFormatter"), ("NSValueTransformer", "NSObject"), ("NSLock", "NSObject"),
               ("NSRecursiveLock", "NSObject"), ("NSCondition", "NSObject"), ("NSConditionLock", "NSObject"),
               ("NSCache", "NSObject"), ("NSJSONSerialization", "NSObject"), ("NSRegularExpression", "NSObject"),
               ("NSTextCheckingResult", "NSObject"), ("NSScanner", "NSObject"), ("NSUndoManager", "NSObject"),
               ("NSDateComponentsFormatter", "NSFormatter"), ("NSMeasurementFormatter", "NSFormatter"),
               ("NSPersonNameComponentsFormatter", "NSFormatter"), ("NSListFormatter", "NSFormatter"),
               ("NSRelativeDateTimeFormatter", "NSFormatter"), ("NSDateIntervalFormatter", "NSFormatter")):
    if _n not in _HOST_CLASSES or _HOST_CLASSES[_n].get("missing"):
        host_class(_n, _s)

MASK = 0xFFFFFFFFFFFFFFFF


# ======================================================================= NSUserDefaults

def _encode(value):
    """Property-list data -> JSON: data and dates are tagged."""
    if isinstance(value, (bytes, bytearray)):
        return {"$data": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, dt.datetime):
        when = value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
        return {"$date": when.timestamp()}
    if isinstance(value, dict):
        return {str(k): _encode(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_encode(v) for v in value if v is not None]
    return value


def _decode(value):
    if isinstance(value, dict):
        if set(value) == {"$data"}:
            return base64.b64decode(value["$data"])
        if set(value) == {"$date"}:
            return from_unix(value["$date"]).replace(tzinfo=None)
        return {k: _decode(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_decode(v) for v in value]
    return value


class Suite:
    def __init__(self, name: str):
        self.name = name
        self.path = ""
        self.values: dict = {}


def _suite(R: Runtime, obj: int) -> Optional[Suite]:
    st = R.state.get(obj)
    return st if isinstance(st, Suite) else None


def _suite_file(name: str) -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    d = os.path.join(base, "maclayer", "defaults")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, re.sub(r"[^\w.-]", "_", name) + ".json")


def _store(R: Runtime, obj: int) -> dict:
    s = _suite(R, obj)
    return s.values if s is not None else _defaults(R)


def _save(R: Runtime, obj: int) -> None:
    s = _suite(R, obj)
    if s is None:
        return _save_defaults(R)
    try:
        with open(s.path, "w", encoding="utf-8") as fh:
            json.dump(s.values, fh, indent=1)
    except OSError:
        pass


def _registered(R: Runtime) -> dict:
    _defaults(R)
    return R.data_cells["registered"]


def _lookup(R: Runtime, obj: int, key: str):
    """The value for key: this suite, then the app's own defaults (for suites added), then registered."""
    store = _store(R, obj)
    if key in store:
        return _decode(store[key])
    for name in R.data_cells.get("added_suites", []):
        path = _suite_file(name)
        try:
            with open(path, encoding="utf-8") as fh:
                other = json.load(fh)
            if key in other:
                return _decode(other[key])
        except (OSError, ValueError):
            pass
    if key in ("AppleLanguages", "AppleLocale", "AppleMeasurementUnits", "AppleMetricUnits"):          # (the global domain's)
        inches = language.identifier().endswith(("_US", "_LR", "_MM"))
        return {"AppleLanguages": language.languages(), "AppleLocale": language.identifier(),
                "AppleMeasurementUnits": "Inches" if inches else "Centimeters", "AppleMetricUnits": not inches}[key]
    reg = _registered(R)
    return _decode(reg[key]) if key in reg else None


def _set(R: Runtime, obj: int, key: str, value) -> None:
    store = _store(R, obj)
    old = store.get(key)
    if value is None:
        store.pop(key, None)
    else:
        store[key] = _encode(value)
    _save(R, obj)
    if old != store.get(key):
        post_notification(R, "NSUserDefaultsDidChangeNotification", obj)
        R.send(obj, "didChangeValueForKey:", new_string(R, key))     # KVO observers of the key


@method("NSUserDefaults", "initWithSuiteName:", "initWithUser:")
def _ud_init_suite(R, obj, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    if not name or name == info_plist(R).get("CFBundleIdentifier"):
        R.ret(R.send(R.host("NSUserDefaults").addr, "standardUserDefaults"))
        return
    s = Suite(name)
    s.path = _suite_file(name)
    try:
        with open(s.path, encoding="utf-8") as fh:
            s.values = json.load(fh)
    except (OSError, ValueError):
        s.values = {}
    R.state[obj] = s
    R.ret(obj)


@method("NSUserDefaults", "init")
def _ud_init(R, obj, sel):
    R.ret(R.send(R.host("NSUserDefaults").addr, "standardUserDefaults"))


@classmethod_("NSUserDefaults", "resetStandardUserDefaults")
def _ud_reset(R, cls, sel):
    pass


@method("NSUserDefaults", "objectForKey:", "valueForKey:")
def _ud_object(R, obj, sel):
    R.ret(from_plist(R, _lookup(R, obj, py_str(R, R.x(2)))) if R.x(2) else 0)


@method("NSUserDefaults", "stringForKey:")
def _ud_string(R, obj, sel):
    v = _lookup(R, obj, py_str(R, R.x(2)))
    if isinstance(v, bool):
        v = None
    R.ret(new_string(R, v if isinstance(v, str) else format_number(v)) if isinstance(v, (str, int, float)) else 0)


@method("NSUserDefaults", "arrayForKey:", "stringArrayForKey:")
def _ud_array(R, obj, sel):
    v = _lookup(R, obj, py_str(R, R.x(2)))
    if not isinstance(v, list) or (sel == "stringArrayForKey:" and not all(isinstance(x, str) for x in v)):
        return R.ret(0)
    R.ret(from_plist(R, v))


@method("NSUserDefaults", "dictionaryForKey:")
def _ud_dict(R, obj, sel):
    v = _lookup(R, obj, py_str(R, R.x(2)))
    R.ret(from_plist(R, v) if isinstance(v, dict) else 0)


@method("NSUserDefaults", "dataForKey:")
def _ud_data(R, obj, sel):
    v = _lookup(R, obj, py_str(R, R.x(2)))
    R.ret(from_plist(R, v) if isinstance(v, (bytes, bytearray)) else 0)


@method("NSUserDefaults", "URLForKey:")
def _ud_url(R, obj, sel):
    from .foundation_extras import file_url, new_url

    v = _lookup(R, obj, py_str(R, R.x(2)))
    if isinstance(v, str):
        R.ret(new_url(R, v if "://" in v else file_url(os.path.expanduser(v) if v.startswith("~") else v)))
    else:
        R.ret(0)


def _scalar(v) -> float:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if s.upper() in ("YES", "TRUE"):
            return 1.0
        m = re.match(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", s)
        return float(m.group(0)) if m else 0.0
    return 0.0


@method("NSUserDefaults", "integerForKey:")
def _ud_int(R, obj, sel):
    R.ret(int(_scalar(_lookup(R, obj, py_str(R, R.x(2))))) & MASK)


@method("NSUserDefaults", "boolForKey:")
def _ud_bool(R, obj, sel):
    R.ret(1 if _scalar(_lookup(R, obj, py_str(R, R.x(2)))) else 0)


@method("NSUserDefaults", "doubleForKey:", "floatForKey:")
def _ud_double(R, obj, sel):
    R.result(sel, _scalar(_lookup(R, obj, py_str(R, R.x(2)))))


@method("NSUserDefaults", "setObject:forKey:", "setValue:forKey:")
def _ud_set_object(R, obj, sel):
    _set(R, obj, py_str(R, R.x(3)), to_plist(R, R.x(2)) if R.x(2) else None)


@method("NSUserDefaults", "setInteger:forKey:")
def _ud_set_int(R, obj, sel):
    _set(R, obj, py_str(R, R.x(3)), signed(R.x(2)))


@method("NSUserDefaults", "setBool:forKey:")
def _ud_set_bool(R, obj, sel):
    _set(R, obj, py_str(R, R.x(3)), bool(R.x(2) & 0xFF))


@method("NSUserDefaults", "setDouble:forKey:", "setFloat:forKey:")
def _ud_set_double(R, obj, sel):
    v = R.d(0)
    if sel == "setFloat:forKey:":
        import struct

        v = struct.unpack("<f", struct.pack("<d", v)[:4])[0]
    _set(R, obj, py_str(R, R.x(2)), v)


@method("NSUserDefaults", "setURL:forKey:")
def _ud_set_url(R, obj, sel):
    from .foundation_extras import url_text

    _set(R, obj, py_str(R, R.x(3)), url_text(R, R.x(2)) if R.x(2) else None)


@method("NSUserDefaults", "removeObjectForKey:")
def _ud_remove(R, obj, sel):
    _set(R, obj, py_str(R, R.x(2)), None)


@method("NSUserDefaults", "registerDefaults:")
def _ud_register(R, obj, sel):
    v = to_plist(R, R.x(2)) if R.x(2) else {}
    if isinstance(v, dict):
        _registered(R).update(_encode(v))


@method("NSUserDefaults", "dictionaryRepresentation")
def _ud_all(R, obj, sel):
    merged = dict(_registered(R))
    merged.update(_store(R, obj))
    R.ret(from_plist(R, _decode(merged)))


@method("NSUserDefaults", "persistentDomainForName:")
def _ud_domain(R, obj, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    if name == info_plist(R).get("CFBundleIdentifier"):
        return R.ret(from_plist(R, _decode(dict(_defaults(R)))))
    try:
        with open(_suite_file(name), encoding="utf-8") as fh:
            R.ret(from_plist(R, _decode(json.load(fh))))
    except (OSError, ValueError):
        R.ret(0)


@method("NSUserDefaults", "setPersistentDomain:forName:")
def _ud_set_domain(R, obj, sel):
    name = py_str(R, R.x(3)) if R.x(3) else ""
    values = _encode(to_plist(R, R.x(2)) or {})
    if name == info_plist(R).get("CFBundleIdentifier"):
        _defaults(R).clear()
        _defaults(R).update(values)
        return _save_defaults(R)
    with open(_suite_file(name), "w", encoding="utf-8") as fh:
        json.dump(values, fh, indent=1)


@method("NSUserDefaults", "removePersistentDomainForName:")
def _ud_remove_domain(R, obj, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    if name == info_plist(R).get("CFBundleIdentifier"):
        _defaults(R).clear()
        return _save_defaults(R)
    try:
        os.remove(_suite_file(name))
    except OSError:
        pass


@method("NSUserDefaults", "addSuiteNamed:")
def _ud_add_suite(R, obj, sel):
    lst = R.data_cells.setdefault("added_suites", [])
    name = py_str(R, R.x(2)) if R.x(2) else ""
    if name and name not in lst:
        lst.append(name)


@method("NSUserDefaults", "removeSuiteNamed:")
def _ud_remove_suite(R, obj, sel):
    lst = R.data_cells.setdefault("added_suites", [])
    name = py_str(R, R.x(2)) if R.x(2) else ""
    if name in lst:
        lst.remove(name)


@method("NSUserDefaults", "objectIsForcedForKey:", "objectIsForcedForKey:inDomain:")
def _ud_forced(R, obj, sel):
    R.ret(0)


@method("NSUserDefaults", "volatileDomainForName:")
def _ud_volatile(R, obj, sel):
    R.ret(new_dictionary(R, []))


# ======================================================================= number formatting

def format_number(v) -> str:
    """NSNumber's description: integers plainly, doubles in %.17g shortest form."""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float) and v == int(v) and abs(v) < 1e16:
        return str(int(v))
    return repr(v)


def _group(digits: str, sep: str) -> str:
    out = []
    while len(digits) > 3:
        out.insert(0, digits[-3:])
        digits = digits[:-3]
    out.insert(0, digits)
    return sep.join(out)


def _number_value(R: Runtime, obj: int) -> float:
    pv = py_value(R, obj) if obj else None
    if pv and pv[0] == "n":
        return pv[1]
    if pv and pv[0] == "s":
        try:
            return float(pv[1])
        except ValueError:
            return 0.0
    return R.send(obj, "doubleValue", float_result=True) if obj else 0.0


# ---------------------------------------------------------------- NSByteCountFormatter

class ByteCount:
    def __init__(self):
        self.style = 0                 # NSByteCountFormatterCountStyleFile
        self.units = 0                 # NSByteCountFormatterUseDefault (all)
        self.include_unit = True
        self.include_count = True
        self.include_actual = False
        self.nonnumeric = True         # "Zero KB"
        self.adaptive = True
        self.zero_pads = False
        self.full_names = False


def _bc(R: Runtime, obj: int) -> ByteCount:
    st = R.state.get(obj)
    if not isinstance(st, ByteCount):
        st = R.state[obj] = ByteCount()
    return st


UNITS = [("bytes", "bytes", 1), ("KB", "kilobytes", 2), ("MB", "megabytes", 4), ("GB", "gigabytes", 8),
         ("TB", "terabytes", 16), ("PB", "petabytes", 32), ("EB", "exabytes", 64), ("ZB", "zettabytes", 128),
         ("YB", "yottabytes", 256)]


def format_bytes(count: int, f: ByteCount) -> str:
    base = 1024 if f.style in (2, 3) else 1000         # Memory, Binary: 1024; File, Decimal: 1000
    allowed = [i for i, (_a, _b, bit) in enumerate(UNITS) if not f.units or f.units & bit] or [0]
    n = abs(count)
    unit = allowed[0]
    for i in allowed:
        if n >= base ** i or i == allowed[0]:
            unit = i
    if count == 0 and f.nonnumeric and f.include_count and f.include_unit:
        word = "Zero"
        name = "KB" if (not f.units or f.units & 2) else UNITS[allowed[0]][0]
        return f"{word} {name if not f.full_names else UNITS[allowed[0]][1]}"
    value = count / base ** unit
    if unit == 0:
        text = _group(str(abs(count)), ",")
        text = ("-" if count < 0 else "") + text
        name = "byte" if abs(count) == 1 else "bytes"
    else:
        digits = 0 if not f.adaptive else (0 if unit == 1 else 1 if unit == 2 else 2)
        if not f.adaptive:
            digits = 1
        text = f"{value:.{digits}f}"
        if not f.zero_pads and "." in text:
            text = text.rstrip("0").rstrip(".")
        whole, _, frac = text.lstrip("-").partition(".")
        text = ("-" if value < 0 else "") + _group(whole, ",") + ("." + frac if frac else "")
        name = UNITS[unit][1] if f.full_names else UNITS[unit][0]
    parts = []
    if f.include_count:
        parts.append(text)
    if f.include_unit:
        parts.append(name)
    out = " ".join(parts)
    if f.include_actual and unit:
        out += f" ({_group(str(abs(count)), ',')} bytes)"
    return out


@_cls_new("NSByteCountFormatter", "stringFromByteCount:countStyle:")
def _bc_class(R, cls, sel):
    f = ByteCount()
    f.style = R.x(3)
    R.ret(new_string(R, format_bytes(signed(R.x(2)), f)))


@_new("NSByteCountFormatter", "init")
def _bc_init(R, obj, sel):
    _bc(R, obj)
    R.ret(obj)


@_new("NSByteCountFormatter", "stringFromByteCount:")
def _bc_string(R, obj, sel):
    R.ret(new_string(R, format_bytes(signed(R.x(2)), _bc(R, obj))))


@_new("NSByteCountFormatter", "stringForObjectValue:")
def _bc_object(R, obj, sel):
    R.ret(new_string(R, format_bytes(int(_number_value(R, R.x(2))), _bc(R, obj))) if R.x(2) else 0)


_BC_FLAGS = {"setCountStyle:": "style", "setAllowedUnits:": "units", "setIncludesUnit:": "include_unit",
             "setIncludesCount:": "include_count", "setIncludesActualByteCount:": "include_actual",
             "setAllowsNonnumericFormatting:": "nonnumeric", "setAdaptive:": "adaptive",
             "setZeroPadsFractionDigits:": "zero_pads", "setFormattingContext:": None,
             "setIsAdaptive:": "adaptive"}


@_new("NSByteCountFormatter", *_BC_FLAGS)
def _bc_set(R, obj, sel):
    field = _BC_FLAGS[sel]
    if field:
        v = R.x(2)
        setattr(_bc(R, obj), field, v if field in ("style", "units") else bool(v & 0xFF))


@_new("NSByteCountFormatter", "countStyle", "allowedUnits", "includesUnit", "includesCount", "allowsNonnumericFormatting",
      "isAdaptive", "zeroPadsFractionDigits", "includesActualByteCount")
def _bc_get(R, obj, sel):
    f = _bc(R, obj)
    v = {"countStyle": f.style, "allowedUnits": f.units, "includesUnit": f.include_unit,
         "includesCount": f.include_count, "allowsNonnumericFormatting": f.nonnumeric, "isAdaptive": f.adaptive,
         "zeroPadsFractionDigits": f.zero_pads, "includesActualByteCount": f.include_actual}[sel]
    R.ret(int(v))


# ---------------------------------------------------------------- NSNumberFormatter

class NumberFormat:
    def __init__(self):
        self.style = 0                       # NSNumberFormatterNoStyle
        self.min_fraction: Optional[int] = None
        self.max_fraction: Optional[int] = None
        self.min_integer = 1
        self.grouping: Optional[bool] = None
        self.group_sep = ","
        self.decimal_sep = "."
        self.currency = "$"
        self.percent = "%"
        self.positive_prefix = ""
        self.positive_suffix = ""
        self.negative_prefix = "-"
        self.negative_suffix = ""
        self.multiplier: Optional[float] = None
        self.nil_symbol = ""
        self.zero_symbol: Optional[str] = None
        self.rounding = 6                    # NSNumberFormatterRoundHalfEven
        self.lenient = False
        self.allows_floats = True
        self.minimum: Optional[float] = None
        self.maximum: Optional[float] = None


def _nf(R: Runtime, obj: int) -> NumberFormat:
    st = R.state.get(obj)
    if not isinstance(st, NumberFormat):
        st = R.state[obj] = NumberFormat()
    return st


_SPELL = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
          "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _spell(n: int) -> str:
    if n < 0:
        return "minus " + _spell(-n)
    if n < 20:
        return _SPELL[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _SPELL[n % 10] if n % 10 else "")
    for size, word in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"), (100, "hundred")):
        if n >= size:
            head, rest = divmod(n, size)
            return _spell(head) + " " + word + (" " + _spell(rest) if rest else "")
    return str(n)


def format_with(f: NumberFormat, v: float) -> str:
    style = f.style
    if style == 5:                                   # spell out
        return _spell(int(round(v)))
    if style == 6:                                   # ordinal
        n = int(round(v))
        suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{n}{suffix}"
    if style == 4:                                   # scientific
        if v == 0:
            return "0E0"
        exp = int(math.floor(math.log10(abs(v))))
        mant = v / 10 ** exp
        digits = f.max_fraction if f.max_fraction is not None else 6
        text = f"{mant:.{digits}f}".rstrip("0").rstrip(".")
        return f"{text}E{exp}"
    mult = f.multiplier if f.multiplier is not None else (100.0 if style == 3 else 1.0)
    v = v * mult
    defaults = {0: (0, 0), 1: (0, 3), 2: (2, 2), 3: (0, 0), 7: (2, 2), 8: (2, 2), 9: (2, 2), 10: (2, 2)}
    lo, hi = defaults.get(style, (0, 0))
    lo = f.min_fraction if f.min_fraction is not None else lo
    hi = f.max_fraction if f.max_fraction is not None else max(hi, lo)
    hi = max(hi, lo)
    if f.zero_symbol is not None and v == 0:
        return f.zero_symbol
    neg = v < 0 or (v == 0 and math.copysign(1.0, v) < 0 and False)
    text = f"{abs(v):.{hi}f}"
    whole, _, frac = text.partition(".")
    frac = frac.rstrip("0")
    if len(frac) < lo:
        frac = frac.ljust(lo, "0")
    whole = whole.rjust(f.min_integer, "0") if f.min_integer else whole.lstrip("0")
    grouping = f.grouping if f.grouping is not None else style in (1, 2, 3, 8, 9, 10)
    if grouping:
        whole = _group(whole, f.group_sep)
    body = whole + (f.decimal_sep + frac if frac else "")
    if style in (2, 8, 9, 10):
        body = f.currency + body
    if style == 3:
        body += f.percent
    if neg and text.strip("0.") != "":
        return f.negative_prefix + body + f.negative_suffix
    return f.positive_prefix + body + f.positive_suffix


@_new("NSNumberFormatter", "init")
def _nf_init(R, obj, sel):
    _nf(R, obj)
    R.ret(obj)


@_new("NSNumberFormatter", "stringFromNumber:", "stringForObjectValue:")
def _nf_string(R, obj, sel):
    if not R.x(2):
        f = _nf(R, obj)
        return R.ret(new_string(R, f.nil_symbol) if f.nil_symbol else 0)
    R.ret(new_string(R, format_with(_nf(R, obj), _number_value(R, R.x(2)))))


@_cls_new("NSNumberFormatter", "localizedStringFromNumber:numberStyle:")
def _nf_class(R, cls, sel):
    f = NumberFormat()
    f.style = R.x(3)
    R.ret(new_string(R, format_with(f, _number_value(R, R.x(2)))))


def parse_number(f: NumberFormat, text: str) -> Optional[float]:
    t = text.strip()
    for sym in (f.currency, f.percent, f.positive_prefix, f.positive_suffix):
        if sym:
            t = t.replace(sym, "")
    neg = t.startswith(f.negative_prefix) and f.negative_prefix
    if neg:
        t = t[len(f.negative_prefix):]
    t = t.replace(f.group_sep, "").replace(f.decimal_sep, ".").strip()
    if not re.fullmatch(r"(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", t):
        return None
    v = float(t)
    if f.style == 3:
        v /= 100.0
    elif f.multiplier:
        v /= f.multiplier
    return -v if neg else v


def _parsed(R: Runtime, obj: int, v: float) -> int:
    """The number a formatter makes of a text: whole ones are integers."""
    return new_number(R, int(v), "q") if v == int(v) and _nf(R, obj).style != 4 else new_number(R, v, "d")


@_new("NSNumberFormatter", "numberFromString:")
def _nf_parse(R, obj, sel):
    v = parse_number(_nf(R, obj), py_str(R, R.x(2))) if R.x(2) else None
    if v is None:
        return R.ret(0)
    R.ret(_parsed(R, obj, v))


@_new("NSNumberFormatter", "getObjectValue:forString:errorDescription:", "getObjectValue:forString:range:error:")
def _nf_get_object(R, obj, sel):
    v = parse_number(_nf(R, obj), py_str(R, R.x(3))) if R.x(3) else None
    if R.x(2):
        R.m.put_u64(R.x(2), _parsed(R, obj, v) if v is not None else 0)
    R.ret(1 if v is not None else 0)


_NF_INT = {"setNumberStyle:": "style", "setMinimumFractionDigits:": "min_fraction",
           "setMaximumFractionDigits:": "max_fraction", "setMinimumIntegerDigits:": "min_integer",
           "setRoundingMode:": "rounding"}
_NF_BOOL = {"setUsesGroupingSeparator:": "grouping", "setLenient:": "lenient", "setAllowsFloats:": "allows_floats"}
_NF_STR = {"setGroupingSeparator:": "group_sep", "setDecimalSeparator:": "decimal_sep",
           "setCurrencySymbol:": "currency", "setPercentSymbol:": "percent", "setPositivePrefix:": "positive_prefix",
           "setPositiveSuffix:": "positive_suffix", "setNegativePrefix:": "negative_prefix",
           "setNegativeSuffix:": "negative_suffix", "setNilSymbol:": "nil_symbol", "setZeroSymbol:": "zero_symbol"}


@_new("NSNumberFormatter", *_NF_INT, *_NF_BOOL, *_NF_STR)
def _nf_set(R, obj, sel):
    f = _nf(R, obj)
    if sel in _NF_INT:
        setattr(f, _NF_INT[sel], R.x(2))
    elif sel in _NF_BOOL:
        setattr(f, _NF_BOOL[sel], bool(R.x(2) & 0xFF))
    else:
        setattr(f, _NF_STR[sel], py_str(R, R.x(2)) if R.x(2) else "")


@_new("NSNumberFormatter", "setMultiplier:", "setMinimum:", "setMaximum:")
def _nf_set_number(R, obj, sel):
    f = _nf(R, obj)
    v = _number_value(R, R.x(2)) if R.x(2) else None
    setattr(f, {"setMultiplier:": "multiplier", "setMinimum:": "minimum", "setMaximum:": "maximum"}[sel], v)


@_new("NSNumberFormatter", "setLocale:", "setFormatterBehavior:", "setGeneratesDecimalNumbers:",
      "setPositiveFormat:", "setNegativeFormat:", "setFormatWidth:", "setPaddingCharacter:", "setPaddingPosition:",
      "setUsesSignificantDigits:", "setMinimumSignificantDigits:", "setMaximumSignificantDigits:",
      "setRoundingIncrement:", "setAlwaysShowsDecimalSeparator:", "setPartialStringValidationEnabled:")
def _nf_noop(R, obj, sel):
    pass


@_new("NSNumberFormatter", "numberStyle", "minimumFractionDigits", "maximumFractionDigits", "minimumIntegerDigits")
def _nf_get_int(R, obj, sel):
    f = _nf(R, obj)
    v = {"numberStyle": f.style, "minimumFractionDigits": f.min_fraction or 0,
         "maximumFractionDigits": f.max_fraction if f.max_fraction is not None else 3,
         "minimumIntegerDigits": f.min_integer}[sel]
    R.ret(v)


@_new("NSNumberFormatter", "groupingSeparator", "decimalSeparator", "currencySymbol", "percentSymbol")
def _nf_get_str(R, obj, sel):
    f = _nf(R, obj)
    R.ret(new_string(R, {"groupingSeparator": f.group_sep, "decimalSeparator": f.decimal_sep,
                         "currencySymbol": f.currency, "percentSymbol": f.percent}[sel]))


@_new("NSFormatter", "stringForObjectValue:")
def _formatter_string(R, obj, sel):
    R.ret(R.send(R.x(2), "description") if R.x(2) else 0)


@_new("NSFormatter", "editingStringForObjectValue:")
def _formatter_editing(R, obj, sel):
    R.ret(R.send(obj, "stringForObjectValue:", R.x(2)))


@_new("NSDateComponentsFormatter", "stringFromTimeInterval:")
def _dcf_interval(R, obj, sel):
    secs = int(round(R.d(0)))
    h, rem = divmod(abs(secs), 3600)
    m, s = divmod(rem, 60)
    text = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    R.ret(new_string(R, ("-" if secs < 0 else "") + text))


@method("NSNull", "description")
def _null_description(R, obj, sel):
    R.ret(new_string(R, "<null>"))


# ======================================================================= NSValueTransformer

_BUILTIN_TRANSFORMERS = ("NSNegateBoolean", "NSIsNil", "NSIsNotNil", "NSUnarchiveFromData",
                         "NSKeyedUnarchiveFromData", "NSSecureUnarchiveFromData")


def _transformers(R: Runtime) -> dict:
    t = R.data_cells.get("value_transformers")
    if t is None:
        t = R.data_cells["value_transformers"] = {}
        for name in _BUILTIN_TRANSFORMERS:
            obj = R.alloc(R.host("NSValueTransformer"))
            R.state[("builtin-transformer", obj)] = name
            t[name] = obj
    return t


@_cls_new("NSValueTransformer", "setValueTransformer:forName:")
def _vt_register(R, cls, sel):
    name = py_str(R, R.x(3)) if R.x(3) else ""
    if R.x(2):
        _transformers(R)[name] = R.x(2)
    else:
        _transformers(R).pop(name, None)


@_cls_new("NSValueTransformer", "valueTransformerForName:")
def _vt_named(R, cls, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    found = _transformers(R).get(name)
    if found is None and name:
        c = R.by_name.get(name)                    # a class name: an instance of it
        if c is not None and not getattr(c, "missing", False):
            found = R.send(R.send(c.addr, "alloc"), "init")
            _transformers(R)[name] = found
    R.ret(found or 0)


@_cls_new("NSValueTransformer", "valueTransformerNames")
def _vt_names(R, cls, sel):
    R.ret(new_array(R, [new_string(R, n) for n in _transformers(R)]))


@_cls_new("NSValueTransformer", "allowsReverseTransformation")
def _vt_allows_reverse(R, cls, sel):
    R.ret(1)


@_cls_new("NSValueTransformer", "transformedValueClass")
def _vt_class(R, cls, sel):
    R.ret(R.host("NSObject").addr)


@_new("NSValueTransformer", "transformedValue:", "reverseTransformedValue:")
def _vt_transform(R, obj, sel):
    name = R.state.get(("builtin-transformer", obj))
    v = R.x(2)
    if name == "NSNegateBoolean":
        return R.ret(new_number(R, 0 if v and R.send(v, "boolValue") & 0xFF else 1, "c"))
    if name in ("NSIsNil", "NSIsNotNil"):
        return R.ret(new_number(R, 1 if (not v) == (name == "NSIsNil") else 0, "c"))
    if name in ("NSUnarchiveFromData", "NSKeyedUnarchiveFromData", "NSSecureUnarchiveFromData") and v:
        archiver = R.host("NSKeyedUnarchiver" if sel == "transformedValue:" else "NSKeyedArchiver").addr
        sel2 = "unarchiveObjectWithData:" if sel == "transformedValue:" else "archivedDataWithRootObject:"
        return R.ret(R.send(archiver, sel2, v) if R.responds(archiver, sel2) else v)
    R.ret(v)


# ======================================================================= locks on green threads

class LockState:
    def __init__(self, recursive: bool):
        self.owner: Optional[int] = None
        self.count = 0
        self.recursive = recursive
        self.condition = 0
        self.name = ""


def _lk(R: Runtime, obj: int) -> LockState:
    st = R.state.get(obj)
    if not isinstance(st, LockState):
        st = R.state[obj] = LockState(R.is_kind(obj, "NSRecursiveLock"))
    return st


def _tid(R: Runtime) -> int:
    return R.m.sched.current.tid


def _try_acquire(R: Runtime, st: LockState) -> bool:
    me = _tid(R)
    if st.owner is None or st.owner == me:
        st.owner = me
        st.count += 1
        return True
    return False


def _wait(R: Runtime, deadline: Optional[float] = None) -> None:
    """Park this thread; its message is sent again when a lock is released (retry semantics)."""
    R.m.sched.block(deadline)


def _release(R: Runtime, st: LockState) -> None:
    if st.owner == _tid(R):
        st.count -= 1
        if st.count <= 0:
            st.owner, st.count = None, 0
            R.m.sched.wake_all()


@_new("NSLock", "init")
@_new("NSRecursiveLock", "init")
@_new("NSCondition", "init")
def _lock_init(R, obj, sel):
    _lk(R, obj)
    R.ret(obj)


@_new("NSLock", "lock")
@_new("NSRecursiveLock", "lock")
@_new("NSCondition", "lock")
@_new("NSConditionLock", "lock")
def _lock_lock(R, obj, sel):
    if not _try_acquire(R, _lk(R, obj)):
        _wait(R)


@_new("NSLock", "tryLock")
@_new("NSRecursiveLock", "tryLock")
@_new("NSConditionLock", "tryLock")
def _lock_try(R, obj, sel):
    st = _lk(R, obj)
    if st.owner is not None and not st.recursive:
        return R.ret(0)                  # NSLock is not recursive: held (even by this thread) means NO
    R.ret(1 if _try_acquire(R, st) else 0)


@_new("NSLock", "lockBeforeDate:")
@_new("NSRecursiveLock", "lockBeforeDate:")
@_new("NSConditionLock", "lockBeforeDate:")
def _lock_before(R, obj, sel):
    from .foundation_time import date_value

    if _try_acquire(R, _lk(R, obj)):
        return R.ret(1)
    deadline = date_value(R, R.x(2))
    if time.time() >= deadline:
        return R.ret(0)
    _wait(R, deadline)


@_new("NSLock", "unlock")
@_new("NSRecursiveLock", "unlock")
@_new("NSCondition", "unlock")
@_new("NSConditionLock", "unlock")
def _lock_unlock(R, obj, sel):
    _release(R, _lk(R, obj))


@_new("NSLock", "setName:")
@_new("NSRecursiveLock", "setName:")
@_new("NSCondition", "setName:")
@_new("NSConditionLock", "setName:")
def _lock_set_name(R, obj, sel):
    _lk(R, obj).name = py_str(R, R.x(2)) if R.x(2) else ""


@_new("NSLock", "name")
@_new("NSRecursiveLock", "name")
@_new("NSCondition", "name")
@_new("NSConditionLock", "name")
def _lock_name(R, obj, sel):
    n = _lk(R, obj).name
    R.ret(new_string(R, n) if n else 0)


# NSCondition: wait releases the lock until signalled; a retried -wait finds its own record
def _cond_waits(R: Runtime) -> dict:
    return R.data_cells.setdefault("condition_waits", {})


@_new("NSCondition", "wait", "waitUntilDate:")
def _cond_wait(R, obj, sel):
    from .foundation_time import date_value

    st = _lk(R, obj)
    waits = _cond_waits(R)
    key = (obj, _tid(R))
    rec = waits.get(key)
    if rec is None:                                   # first time: give up the lock and park
        deadline = date_value(R, R.x(2)) if sel == "waitUntilDate:" else None
        waits[key] = {"signalled": False, "deadline": deadline, "count": st.count}
        st.owner, st.count = None, 0
        R.m.sched.wake_all()
        return _wait(R, deadline)
    timed_out = rec["deadline"] is not None and time.time() >= rec["deadline"]
    if not rec["signalled"] and not timed_out:
        return _wait(R, rec["deadline"])
    if st.owner not in (None, _tid(R)):               # signalled: take the lock back
        return _wait(R)
    st.owner, st.count = _tid(R), rec["count"]
    del waits[key]
    R.ret(0 if timed_out and not rec["signalled"] else 1)


@_new("NSCondition", "signal", "broadcast")
def _cond_signal(R, obj, sel):
    for (o, _t), rec in _cond_waits(R).items():
        if o == obj and not rec["signalled"]:
            rec["signalled"] = True
            if sel == "signal":
                break
    R.m.sched.wake_all()


@_new("NSConditionLock", "init")
def _clock_init(R, obj, sel):
    _lk(R, obj).condition = 0
    R.ret(obj)


@_new("NSConditionLock", "initWithCondition:")
def _clock_init_with(R, obj, sel):
    _lk(R, obj).condition = signed(R.x(2))
    R.ret(obj)


@_new("NSConditionLock", "condition")
def _clock_condition(R, obj, sel):
    R.ret(_lk(R, obj).condition & MASK)


@_new("NSConditionLock", "lockWhenCondition:", "tryLockWhenCondition:", "lockWhenCondition:beforeDate:")
def _clock_lock_when(R, obj, sel):
    st = _lk(R, obj)
    if st.condition == signed(R.x(2)) and _try_acquire(R, st):
        return R.ret(1)
    if sel == "tryLockWhenCondition:":
        return R.ret(0)
    if sel.endswith("beforeDate:"):
        from .foundation_time import date_value

        deadline = date_value(R, R.x(3))
        if time.time() >= deadline:
            return R.ret(0)
        return _wait(R, deadline)
    _wait(R)


@_new("NSConditionLock", "unlockWithCondition:")
def _clock_unlock_with(R, obj, sel):
    st = _lk(R, obj)
    st.condition = signed(R.x(2))
    _release(R, st)
    R.m.sched.wake_all()


# ======================================================================= NSCache

class CacheState:
    def __init__(self):
        self.entries: dict = {}         # py key -> (key, value, cost)
        self.count_limit = 0
        self.cost_limit = 0
        self.name = ""
        self.delegate = 0


def _cache(R: Runtime, obj: int) -> CacheState:
    st = R.state.get(obj)
    if not isinstance(st, CacheState):
        st = R.state[obj] = CacheState()
    return st


def _evict(R: Runtime, obj: int, st: CacheState) -> None:
    while st.entries and ((st.count_limit and len(st.entries) > st.count_limit)
                          or (st.cost_limit and sum(e[2] for e in st.entries.values()) > st.cost_limit)):
        k = next(iter(st.entries))
        _key, value, _cost = st.entries.pop(k)
        if st.delegate and R.responds(st.delegate, "cache:willEvictObject:"):
            R.send(st.delegate, "cache:willEvictObject:", obj, value)


@_new("NSCache", "init")
def _cache_init(R, obj, sel):
    _cache(R, obj)
    R.ret(obj)


@_new("NSCache", "objectForKey:")
def _cache_get(R, obj, sel):
    st = _cache(R, obj)
    k = py_value(R, R.x(2))
    hit = st.entries.pop(k, None)
    if hit is None:
        return R.ret(0)
    st.entries[k] = hit                     # most recently used last
    R.ret(hit[1])


@_new("NSCache", "setObject:forKey:", "setObject:forKey:cost:")
def _cache_set(R, obj, sel):
    st = _cache(R, obj)
    k = py_value(R, R.x(3))
    st.entries.pop(k, None)
    if R.x(2):
        st.entries[k] = (R.x(3), R.x(2), R.x(4) if sel.endswith("cost:") else 0)
    _evict(R, obj, st)


@_new("NSCache", "removeObjectForKey:")
def _cache_remove(R, obj, sel):
    _cache(R, obj).entries.pop(py_value(R, R.x(2)), None)


@_new("NSCache", "removeAllObjects")
def _cache_clear(R, obj, sel):
    _cache(R, obj).entries.clear()


@_new("NSCache", "setCountLimit:", "setTotalCostLimit:")
def _cache_limits(R, obj, sel):
    st = _cache(R, obj)
    if sel == "setCountLimit:":
        st.count_limit = R.x(2)
    else:
        st.cost_limit = R.x(2)
    _evict(R, obj, st)


@_new("NSCache", "countLimit", "totalCostLimit")
def _cache_get_limits(R, obj, sel):
    st = _cache(R, obj)
    R.ret(st.count_limit if sel == "countLimit" else st.cost_limit)


@_new("NSCache", "setName:", "setDelegate:", "setEvictsObjectsWithDiscardedContent:")
def _cache_set_misc(R, obj, sel):
    st = _cache(R, obj)
    if sel == "setName:":
        st.name = py_str(R, R.x(2)) if R.x(2) else ""
    elif sel == "setDelegate:":
        st.delegate = R.x(2)


@_new("NSCache", "name")
def _cache_name(R, obj, sel):
    R.ret(new_string(R, _cache(R, obj).name))


@_new("NSCache", "delegate")
def _cache_delegate(R, obj, sel):
    R.ret(_cache(R, obj).delegate)


# ======================================================================= NSJSONSerialization

def _to_json(R: Runtime, obj: int):
    if not obj:
        return None
    if R.is_kind(obj, "NSNull"):
        return None
    if R.is_kind(obj, "NSString"):
        return py_str(R, obj)
    if R.is_kind(obj, "NSNumber"):
        st = R.state.get(obj)
        if isinstance(st, tuple) and len(st) > 1 and st[1] in ("c", "B") and st[0] in (0, 1):
            return bool(st[0])
        return st[0] if isinstance(st, tuple) else _number_value(R, obj)
    if R.is_kind(obj, "NSArray"):
        return [_to_json(R, o) for o in _items(R, obj)]
    if R.is_kind(obj, "NSDictionary"):
        out = {}
        for k, v in R.state.get(obj, {}).values():
            if not R.is_kind(k, "NSString"):
                raise TypeError("dictionary keys must be strings")
            out[py_str(R, k)] = _to_json(R, v)
        return out
    raise TypeError(f"invalid type in JSON write ({R.class_of(obj).name})")


def _from_json(R: Runtime, v, mutable_containers: bool, mutable_leaves: bool) -> int:
    if v is None:
        return R.send(R.host("NSNull").addr, "null")
    if isinstance(v, bool):
        return bool_number(R, v)
    if isinstance(v, int):
        return new_number(R, v, "q")
    if isinstance(v, float):
        return new_number(R, v, "d")
    if isinstance(v, str):
        return new_string(R, v, "NSMutableString" if mutable_leaves else "NSString")
    if isinstance(v, list):
        return new_array(R, [_from_json(R, x, mutable_containers, mutable_leaves) for x in v], mutable_containers)
    d = new_dictionary(R, [(new_string(R, k), _from_json(R, x, mutable_containers, mutable_leaves))
                           for k, x in v.items()], mutable_containers)
    return d


def _json_error(R: Runtime, ptr: int, message: str, code: int = 3840) -> None:
    _set_error(R, ptr, message, code)


@_cls_new("NSJSONSerialization", "JSONObjectWithData:options:error:")
def _json_read(R, cls, sel):
    from .foundation_extras import data_bytes

    opts = R.x(3)
    raw = data_bytes(R, R.x(2)) if R.x(2) else b""
    try:
        text = raw.decode("utf-8-sig") if not raw.startswith((b"\xff\xfe", b"\xfe\xff")) else raw.decode("utf-16")
        if opts & 16 and not text.lstrip().startswith(("{", "[")):   # NSJSONReadingTopLevelDictionaryAssumed
            text = "{" + text + "}"
        value = json5_loads(text) if opts & 8 else json_loads(text)   # NSJSONReadingJSON5Allowed
    except (UnicodeDecodeError, ValueError) as e:
        _json_error(R, R.x(4), f"The data couldn't be read because it isn't in the correct format. ({e})")
        return R.ret(0)
    if not isinstance(value, (list, dict)) and not opts & 4:   # NSJSONReadingFragmentsAllowed
        _json_error(R, R.x(4), "JSON text did not start with array or object and option to allow fragments not set.")
        return R.ret(0)
    R.ret(_from_json(R, value, bool(opts & 1), bool(opts & 2)))


_JSON5_TOKEN = re.compile(r"""
    (?P<ws>(?:\s|//[^\n]*|/\*.*?\*/)+)
  | (?P<punct>[{}\[\]:,])
  | (?P<string>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
  | (?P<number>[+-]?(?:0[xX][0-9a-fA-F]+|Infinity|NaN|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?))
  | (?P<ident>[A-Za-z_$][A-Za-z0-9_$]*)
""", re.X | re.S)

_JSON5_ESCAPES = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "0": "\0", "\n": "", "\r": ""}


def _json5_string(tok: str) -> str:
    body, out, i = tok[1:-1], [], 0
    while i < len(body):
        c = body[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        e = body[i + 1]
        if e == "u":
            out.append(chr(int(body[i + 2:i + 6], 16)))
            i += 6
        elif e == "x":
            out.append(chr(int(body[i + 2:i + 4], 16)))
            i += 4
        else:
            out.append(_JSON5_ESCAPES.get(e, e))
            i += 2
    return "".join(out)


def json_loads(text: str):
    """JSON as Apple reads it: a comma after the last element is let through."""
    try:
        return json.loads(text)
    except ValueError:
        plain = re.sub(r'("(?:[^"\\]|\\.)*")|,(?=\s*[\]}])', lambda m: m[1] or "", text)
        if plain == text:
            raise
        return json.loads(plain)


def json5_loads(text: str):
    """JSON5 (https://json5.org): comments, trailing commas, unquoted keys, single quotes, hex
    numbers, Infinity and NaN, as NSJSONSerialization reads with NSJSONReadingJSON5Allowed."""
    tokens = []
    pos = 0
    while pos < len(text):
        m = _JSON5_TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"unexpected character at offset {pos}")
        pos = m.end()
        if m.lastgroup != "ws":
            tokens.append((m.lastgroup, m.group()))
    i = 0

    def value():
        nonlocal i
        kind, tok = tokens[i]
        i += 1
        if tok == "{":
            out = {}
            while tokens[i][1] != "}":
                k_kind, k = tokens[i]
                i += 1
                key = _json5_string(k) if k_kind == "string" else k
                if tokens[i][1] != ":":
                    raise ValueError("expected ':'")
                i += 1
                out[key] = value()
                if tokens[i][1] == ",":
                    i += 1
            i += 1
            return out
        if tok == "[":
            out = []
            while tokens[i][1] != "]":
                out.append(value())
                if tokens[i][1] == ",":
                    i += 1
            i += 1
            return out
        if kind == "string":
            return _json5_string(tok)
        if kind == "number":
            sign = -1 if tok.startswith("-") else 1
            t = tok.lstrip("+-")
            if t.lower().startswith("0x"):
                return sign * int(t, 16)
            if t in ("Infinity", "NaN"):
                return sign * float("inf") if t == "Infinity" else float("nan")
            return sign * (float(t) if any(c in t for c in ".eE") else int(t))
        if kind == "ident" and tok in ("true", "false", "null"):
            return {"true": True, "false": False, "null": None}[tok]
        raise ValueError(f"unexpected token {tok!r}")

    try:
        result = value()
    except IndexError:
        raise ValueError("unexpected end of JSON5 text") from None
    if i != len(tokens):
        raise ValueError("garbage after JSON5 value")
    return result


def apple_json(value, pretty: bool, sort: bool, escape_slashes: bool) -> str:
    """Write JSON the way NSJSONSerialization does: pretty output with two-space indents and " : "."""
    def enc(v, depth: int) -> str:
        if isinstance(v, dict):
            if not v:
                return "{\n\n}" if pretty else "{}"
            keys = sorted(v) if sort else list(v)
            if pretty:
                pad = "  " * (depth + 1)
                return "{\n" + ",\n".join(f"{pad}{scalar(k)} : {enc(v[k], depth + 1)}" for k in keys) + \
                    "\n" + "  " * depth + "}"
            return "{" + ",".join(f"{scalar(k)}:{enc(v[k], depth + 1)}" for k in keys) + "}"
        if isinstance(v, list):
            if not v:
                return "[\n\n]" if pretty else "[]"
            if pretty:
                pad = "  " * (depth + 1)
                return "[\n" + ",\n".join(pad + enc(x, depth + 1) for x in v) + "\n" + "  " * depth + "]"
            return "[" + ",".join(enc(x, depth + 1) for x in v) + "]"
        return scalar(v)

    def scalar(v) -> str:
        if v is None:
            return "null"
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, float):
            if v == int(v) and abs(v) < 1e15:
                return str(int(v))
            return repr(v)
        if isinstance(v, int):
            return str(v)
        s = json.dumps(v, ensure_ascii=False)
        return s.replace("/", "\\/") if escape_slashes else s

    return enc(value, 0)


@_cls_new("NSJSONSerialization", "dataWithJSONObject:options:error:")
def _json_write(R, cls, sel):
    from .foundation_extras import new_data

    opts = R.x(3)
    try:
        value = _to_json(R, R.x(2))
        if not isinstance(value, (list, dict)) and not opts & 4:
            raise TypeError("Invalid top-level type in JSON write")
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            raise TypeError("Invalid number value (NaN or infinity) in JSON write")
    except TypeError as e:
        _set_error(R, R.x(4), str(e), 3851)
        return R.ret(0)
    text = apple_json(value, bool(opts & 1), bool(opts & 2), not opts & 8)
    R.ret(new_data(R, text.encode("utf-8")))


@_cls_new("NSJSONSerialization", "isValidJSONObject:")
def _json_valid(R, cls, sel):
    try:
        v = _to_json(R, R.x(2))
        R.ret(1 if isinstance(v, (list, dict)) else 0)
    except TypeError:
        R.ret(0)


# ======================================================================= NSRegularExpression

def utf16_offsets(s: str) -> List[int]:
    """UTF-16 offset of each Python index of s (and of its end)."""
    if s.isascii() or max(s) <= "\uFFFF":
        return range(len(s) + 1)                     # type: ignore[return-value]
    out, n = [], 0
    for ch in s:
        out.append(n)
        n += 2 if ord(ch) > 0xFFFF else 1
    out.append(n)
    return out


def _py_index(offsets: List[int], u16: int) -> int:
    import bisect

    i = bisect.bisect_left(offsets, u16)
    return min(i, len(offsets) - 1)


def icu_to_python(pattern: str) -> str:
    """ICU regex syntax that Python's re spells differently."""
    p = re.sub(r"\(\?<([A-Za-z][A-Za-z0-9]*)>", r"(?P<\1>", pattern)        # named groups
    p = re.sub(r"\\k<([A-Za-z][A-Za-z0-9]*)>", r"(?P=\1)", p)
    p = p.replace("\\Q", "\x00Q").replace("\\E", "\x00E")
    if "\x00Q" in p:                                                            # \Q...\E quoting
        parts = re.split(r"\x00Q(.*?)(?:\x00E|$)", p, flags=re.S)
        p = "".join(re.escape(x) if i % 2 else x for i, x in enumerate(parts))
    p = p.replace("\\p{L}", "[^\\W\\d_]").replace("\\p{N}", "\\d").replace("\\h", "[ \\t]")
    p = re.sub(r"\[:(alpha|digit|space|alnum|upper|lower|punct):\]",
               lambda m: {"alpha": "a-zA-Z", "digit": "0-9", "space": "\\s", "alnum": "a-zA-Z0-9",
                          "upper": "A-Z", "lower": "a-z", "punct": "!-/:-@\\[-`{-~"}[m.group(1)], p)
    return p


class Regex:
    def __init__(self, pattern: str, options: int):
        self.pattern, self.options = pattern, options
        flags = 0
        if options & 1:
            flags |= re.IGNORECASE
        if options & 2:
            flags |= re.VERBOSE
        if options & 8:
            flags |= re.DOTALL
        if options & 16:
            flags |= re.MULTILINE
        self.compiled = re.compile(re.escape(pattern) if options & 4 else icu_to_python(pattern), flags)


def _rx(R: Runtime, obj: int) -> Optional[Regex]:
    st = R.state.get(obj)
    return st if isinstance(st, Regex) else None


def _make_regex(R: Runtime, obj: int, pattern: int, options: int, error: int) -> int:
    try:
        R.state[obj] = Regex(py_str(R, pattern) if pattern else "", options)
        return obj
    except re.error as e:
        _set_error(R, error, f"The value “{py_str(R, pattern)}” is invalid. ({e})", 2048)
        return 0


@_cls_new("NSRegularExpression", "regularExpressionWithPattern:options:error:")
def _rx_class(R, cls, sel):
    R.ret(_make_regex(R, R.alloc(R.by_addr[cls]), R.x(2), R.x(3), R.x(4)))


@_new("NSRegularExpression", "initWithPattern:options:error:")
def _rx_init(R, obj, sel):
    R.ret(_make_regex(R, obj, R.x(2), R.x(3), R.x(4)))


@_cls_new("NSRegularExpression", "escapedPatternForString:")
def _rx_escape(R, cls, sel):
    R.ret(new_string(R, re.sub(r"([\\^$.|?*+()\[\]{}])", r"\\\1", py_str(R, R.x(2)))))


@_cls_new("NSRegularExpression", "escapedTemplateForString:")
def _rx_escape_template(R, cls, sel):
    R.ret(new_string(R, py_str(R, R.x(2)).replace("\\", "\\\\").replace("$", "\\$")))


@_new("NSRegularExpression", "pattern")
def _rx_pattern(R, obj, sel):
    R.ret(new_string(R, _rx(R, obj).pattern))


@_new("NSRegularExpression", "options")
def _rx_options(R, obj, sel):
    R.ret(_rx(R, obj).options)


@_new("NSRegularExpression", "numberOfCaptureGroups")
def _rx_groups(R, obj, sel):
    R.ret(_rx(R, obj).compiled.groups)


def _matches(R: Runtime, rx: Regex, text: str, opts: int, loc: int, length: int):
    """Matches within the UTF-16 range, as (match, offsets) pairs."""
    offsets = utf16_offsets(text)
    start, end = _py_index(offsets, loc), _py_index(offsets, loc + length)
    pos = start
    while pos <= end:
        m = rx.compiled.match(text, pos, end) if opts & 4 else rx.compiled.search(text, pos, end)  # Anchored
        if m is None:
            return
        yield m, offsets
        if opts & 4:
            return
        pos = m.end() + (1 if m.end() == m.start() else 0)


def _result(R: Runtime, m, offsets: List[int], shift: int = 0) -> int:
    obj = R.alloc(R.host("NSTextCheckingResult"))
    ranges = []
    for g in range(m.re.groups + 1):
        a, b = m.span(g)
        ranges.append((offsets[a] + shift, offsets[b] - offsets[a]) if a >= 0 else (0x7FFFFFFFFFFFFFFF, 0))
    R.state[obj] = {"ranges": ranges, "names": dict(m.re.groupindex)}
    return obj


@_new("NSRegularExpression", "matchesInString:options:range:")
def _rx_matches(R, obj, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(new_array(R, [_result(R, m, off) for m, off in _matches(R, _rx(R, obj), text, R.x(3), R.x(4), R.x(5))]))


@_new("NSRegularExpression", "numberOfMatchesInString:options:range:")
def _rx_count(R, obj, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(sum(1 for _ in _matches(R, _rx(R, obj), text, R.x(3), R.x(4), R.x(5))))


@_new("NSRegularExpression", "firstMatchInString:options:range:")
def _rx_first(R, obj, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    for m, off in _matches(R, _rx(R, obj), text, R.x(3), R.x(4), R.x(5)):
        return R.ret(_result(R, m, off))
    R.ret(0)


@_new("NSRegularExpression", "rangeOfFirstMatchInString:options:range:")
def _rx_first_range(R, obj, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    for m, off in _matches(R, _rx(R, obj), text, R.x(3), R.x(4), R.x(5)):
        R.ret(off[m.start()])
        R.m.set_x(1, off[m.end()] - off[m.start()])
        return
    R.ret(0x7FFFFFFFFFFFFFFF)
    R.m.set_x(1, 0)


@_new("NSRegularExpression", "enumerateMatchesInString:options:range:usingBlock:")
def _rx_enumerate(R, obj, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    block = R.x(6)
    stop = R.m.libc.malloc_(8)
    R.m.put_u64(stop, 0)
    for m, off in list(_matches(R, _rx(R, obj), text, R.x(3), R.x(4), R.x(5))):
        call_block(R, block, _result(R, m, off), 0, stop)
        if R.m.read(stop, 1) != b"\0":
            break


def expand_template(template: str, m) -> str:
    """$0, $1... and \\ escapes, as NSRegularExpression templates."""
    out, i = [], 0
    while i < len(template):
        ch = template[i]
        if ch == "\\" and i + 1 < len(template):
            out.append(template[i + 1])
            i += 2
        elif ch == "$" and i + 1 < len(template) and template[i + 1].isdigit():
            j = i + 1
            while j < len(template) and template[j].isdigit() and int(template[i + 1:j + 1]) <= m.re.groups:
                j += 1
            n = int(template[i + 1:j]) if j > i + 1 else 0
            out.append(m.group(n) or "")
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _replace(R: Runtime, rx: Regex, text: str, opts: int, loc: int, length: int, template: str) -> Tuple[str, int]:
    pieces, last, n = [], 0, 0
    for m, _off in list(_matches(R, rx, text, opts, loc, length)):
        pieces.append(text[last:m.start()])
        pieces.append(expand_template(template, m))
        last = m.end()
        n += 1
    pieces.append(text[last:])
    return "".join(pieces), n


@_new("NSRegularExpression", "stringByReplacingMatchesInString:options:range:withTemplate:")
def _rx_replace(R, obj, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    out, _n = _replace(R, _rx(R, obj), text, R.x(3), R.x(4), R.x(5), py_str(R, R.x(6)) if R.x(6) else "")
    R.ret(new_string(R, out))


@_new("NSRegularExpression", "replaceMatchesInString:options:range:withTemplate:")
def _rx_replace_mutable(R, obj, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    out, n = _replace(R, _rx(R, obj), text, R.x(3), R.x(4), R.x(5), py_str(R, R.x(6)) if R.x(6) else "")
    R.send(R.x(2), "setString:", new_string(R, out))
    R.ret(n)


@_new("NSRegularExpression", "replacementStringForResult:inString:offset:template:")
def _rx_replacement(R, obj, sel):
    st = R.state.get(R.x(2)) or {"ranges": [(0, 0)]}
    text = py_str(R, R.x(3))
    groups = [_from_u16(text, loc + signed(R.x(4)), length) for loc, length in st["ranges"]]

    class _M:
        re = type("re", (), {"groups": len(groups) - 1})

        @staticmethod
        def group(n):
            return groups[n] if n < len(groups) else ""
    R.ret(new_string(R, expand_template(py_str(R, R.x(5)), _M)))


def _from_u16(text: str, loc: int, length: int) -> str:
    b = text.encode("utf-16-le", "surrogatepass")
    return b[2 * loc:2 * (loc + length)].decode("utf-16-le", "surrogatepass") if loc != 0x7FFFFFFFFFFFFFFF else ""


@_new("NSTextCheckingResult", "range")
def _tcr_range(R, obj, sel):
    loc, length = R.state[obj]["ranges"][0]
    R.ret(loc)
    R.m.set_x(1, length)


@_new("NSTextCheckingResult", "rangeAtIndex:")
def _tcr_range_at(R, obj, sel):
    ranges = R.state[obj]["ranges"]
    loc, length = ranges[R.x(2)] if R.x(2) < len(ranges) else (0x7FFFFFFFFFFFFFFF, 0)
    R.ret(loc)
    R.m.set_x(1, length)


@_new("NSTextCheckingResult", "rangeWithName:")
def _tcr_range_name(R, obj, sel):
    st = R.state[obj]
    i = st["names"].get(py_str(R, R.x(2)))
    loc, length = st["ranges"][i] if i is not None else (0x7FFFFFFFFFFFFFFF, 0)
    R.ret(loc)
    R.m.set_x(1, length)


@_new("NSTextCheckingResult", "numberOfRanges")
def _tcr_count(R, obj, sel):
    R.ret(len(R.state[obj]["ranges"]))


@_new("NSTextCheckingResult", "resultType")
def _tcr_type(R, obj, sel):
    R.ret(1 << 10)                       # NSTextCheckingTypeRegularExpression


# NSString's regular-expression search option (NSRegularExpressionSearch = 1024)
@method("NSString", "rangeOfString:", "rangeOfString:options:", "rangeOfString:options:range:",
        "rangeOfString:options:range:locale:")
def _str_range_regex(R, obj, sel):
    text = py_str(R, obj)
    needle = py_str(R, R.x(2)) if R.x(2) else ""
    opts = R.x(3) if "options:" in sel else 0
    offsets = utf16_offsets(text)
    loc, length = (R.x(4), R.x(5)) if "range:" in sel else (0, offsets[-1])
    lo, hi = _py_index(offsets, loc), _py_index(offsets, loc + length)
    if opts & 1024:
        rx = Regex(needle, 1 if opts & 1 else 0)
        m = (rx.compiled.match if opts & 8 else rx.compiled.search)(text, lo, hi)
        if m is None:
            R.ret(0x7FFFFFFFFFFFFFFF)
            return R.m.set_x(1, 0)
        R.ret(offsets[m.start()])
        return R.m.set_x(1, offsets[m.end()] - offsets[m.start()])
    found = find_text(text[lo:hi], needle, opts)
    if found is None:
        R.ret(0x7FFFFFFFFFFFFFFF)
        return R.m.set_x(1, 0)
    R.ret(offsets[lo + found[0]])
    R.m.set_x(1, offsets[lo + found[1]] - offsets[lo + found[0]])


def _folded(text: str, opts: int):
    """text folded for comparison, and for each folded character (and the end) its index in text, or -1
    in the middle of a character that folds to several ("\u00df" to "ss")."""
    if not opts & (1 | 128):
        return text, range(len(text) + 1)
    out, index = [], []
    for i, c in enumerate(text):
        if opts & 128:                             # NSDiacriticInsensitiveSearch
            c = "".join(d for d in unicodedata.normalize("NFD", c) if not unicodedata.combining(d))
        if opts & 1:                               # NSCaseInsensitiveSearch
            c = c.casefold()
        out.append(c)
        index += [i] + [-1] * (len(c) - 1) if c else []
    return "".join(out), index + [len(text)]


def find_text(text: str, needle: str, opts: int):
    """(start, end) of needle in text under NSStringCompareOptions, or None."""
    hay, index = _folded(text, opts)
    n, _ = _folded(needle, opts)
    if not n:
        return None
    backwards = bool(opts & 4)
    if opts & 8:                                   # NSAnchoredSearch
        i = len(hay) - len(n) if backwards else 0
        return (index[i], index[i + len(n)]) if i >= 0 and hay.startswith(n, i) and \
            index[i] >= 0 and index[i + len(n)] >= 0 else None
    i = hay.rfind(n) if backwards else hay.find(n)
    while i >= 0:
        if index[i] >= 0 and index[i + len(n)] >= 0:
            return index[i], index[i + len(n)]
        i = hay.rfind(n, 0, i + len(n) - 1) if backwards else hay.find(n, i + 1)
    return None


@method("NSString", "stringByReplacingOccurrencesOfString:withString:options:range:")
def _str_replace_options(R, obj, sel):
    text = py_str(R, obj)
    find = py_str(R, R.x(2)) if R.x(2) else ""
    repl = py_str(R, R.x(3)) if R.x(3) else ""
    opts, loc, length = R.x(4), R.x(5), R.x(6)
    offsets = utf16_offsets(text)
    lo, hi = _py_index(offsets, loc), _py_index(offsets, loc + length)
    if opts & 1024:
        rx = Regex(find, 1 if opts & 1 else 0)
        middle = rx.compiled.sub(lambda m: expand_template(repl, m), text[lo:hi])
    elif opts & 1:
        middle = re.sub(re.escape(find), lambda m: repl, text[lo:hi], flags=re.IGNORECASE) if find else text[lo:hi]
    else:
        middle = text[lo:hi].replace(find, repl) if find else text[lo:hi]
    R.ret(new_string(R, text[:lo] + middle + text[hi:]))


# ======================================================================= NSScanner

class ScanState:
    def __init__(self, text: str):
        self.text = text
        self.pos = 0                      # Python index
        self.skip = 0                     # a character set; 0: whitespace and newlines (the default)
        self.skip_set = True
        self.case_sensitive = False


def _sc(R: Runtime, obj: int) -> ScanState:
    st = R.state.get(obj)
    if not isinstance(st, ScanState):
        st = R.state[obj] = ScanState("")
    return st


def _skip(R: Runtime, st: ScanState) -> None:
    if not st.skip_set:
        return
    if st.skip:
        from .foundation_extras import charset

        pred = charset(R, st.skip)
        while st.pos < len(st.text) and pred(st.text[st.pos]):
            st.pos += 1
    else:
        while st.pos < len(st.text) and st.text[st.pos].isspace():
            st.pos += 1


@_cls_new("NSScanner", "scannerWithString:", "localizedScannerWithString:")
def _sc_new(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = ScanState(py_str(R, R.x(2)) if R.x(2) else "")
    R.ret(obj)


@_new("NSScanner", "initWithString:")
def _sc_init(R, obj, sel):
    R.state[obj] = ScanState(py_str(R, R.x(2)) if R.x(2) else "")
    R.ret(obj)


@_new("NSScanner", "string")
def _sc_string(R, obj, sel):
    R.ret(new_string(R, _sc(R, obj).text))


@_new("NSScanner", "isAtEnd")
def _sc_at_end(R, obj, sel):
    st = _sc(R, obj)
    pos = st.pos
    _skip(R, st)
    at_end = st.pos >= len(st.text)
    st.pos = pos
    R.ret(1 if at_end else 0)


@_new("NSScanner", "scanLocation", "currentIndex")
def _sc_location(R, obj, sel):
    st = _sc(R, obj)
    R.ret(utf16_offsets(st.text)[st.pos])


@_new("NSScanner", "setScanLocation:", "setCurrentIndex:")
def _sc_set_location(R, obj, sel):
    st = _sc(R, obj)
    st.pos = _py_index(utf16_offsets(st.text), R.x(2))


@_new("NSScanner", "setCharactersToBeSkipped:")
def _sc_set_skip(R, obj, sel):
    st = _sc(R, obj)
    st.skip, st.skip_set = R.x(2), bool(R.x(2))


@_new("NSScanner", "charactersToBeSkipped")
def _sc_skip(R, obj, sel):
    st = _sc(R, obj)
    if st.skip:
        return R.ret(st.skip)
    R.ret(R.send(R.host("NSCharacterSet").addr, "whitespaceAndNewlineCharacterSet") if st.skip_set else 0)


@_new("NSScanner", "setCaseSensitive:")
def _sc_case(R, obj, sel):
    _sc(R, obj).case_sensitive = bool(R.x(2) & 0xFF)


@_new("NSScanner", "caseSensitive")
def _sc_get_case(R, obj, sel):
    R.ret(1 if _sc(R, obj).case_sensitive else 0)


@_new("NSScanner", "setLocale:")
def _sc_locale(R, obj, sel):
    pass


def _put_string(R: Runtime, ptr: int, text: str) -> None:
    if ptr:
        R.m.put_u64(ptr, new_string(R, text))


@_new("NSScanner", "scanString:intoString:")
def _sc_scan_string(R, obj, sel):
    st = _sc(R, obj)
    start = st.pos
    _skip(R, st)
    want = py_str(R, R.x(2)) if R.x(2) else ""
    got = st.text[st.pos:st.pos + len(want)]
    if want and (got == want or (not st.case_sensitive and got.lower() == want.lower())):
        st.pos += len(want)
        _put_string(R, R.x(3), got)
        return R.ret(1)
    st.pos = start
    R.ret(0)


@_new("NSScanner", "scanUpToString:intoString:")
def _sc_up_to_string(R, obj, sel):
    st = _sc(R, obj)
    start = st.pos
    _skip(R, st)
    want = py_str(R, R.x(2)) if R.x(2) else ""
    hay = st.text if st.case_sensitive else st.text.lower()
    i = hay.find(want if st.case_sensitive else want.lower(), st.pos) if want else -1
    end = i if i >= 0 else len(st.text)
    if end == st.pos:
        st.pos = start
        return R.ret(0)
    _put_string(R, R.x(3), st.text[st.pos:end])
    st.pos = end
    R.ret(1)


@_new("NSScanner", "scanCharactersFromSet:intoString:", "scanUpToCharactersFromSet:intoString:")
def _sc_set(R, obj, sel):
    from .foundation_extras import charset

    st = _sc(R, obj)
    start = st.pos
    _skip(R, st)
    pred = charset(R, R.x(2))
    up_to = sel.startswith("scanUpTo")
    end = st.pos
    while end < len(st.text) and bool(pred(st.text[end])) != up_to:
        end += 1
    if end == st.pos:
        st.pos = start
        return R.ret(0)
    _put_string(R, R.x(3), st.text[st.pos:end])
    st.pos = end
    R.ret(1)


_INT_RE = re.compile(r"[+-]?\d+")
_FLOAT_RE = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")
_HEX_RE = re.compile(r"(0[xX])?[0-9a-fA-F]+")


def _scan_number(R: Runtime, obj: int, rx, hex_: bool = False):
    st = _sc(R, obj)
    start = st.pos
    _skip(R, st)
    m = rx.match(st.text, st.pos)
    if not m:
        st.pos = start
        return None
    st.pos = m.end()
    text = m.group(0)
    return int(text, 16) if hex_ else (float(text) if rx is _FLOAT_RE else int(text))


@_new("NSScanner", "scanInt:", "scanInteger:", "scanLongLong:", "scanUnsignedLongLong:")
def _sc_int(R, obj, sel):
    v = _scan_number(R, obj, _INT_RE)
    if v is None:
        return R.ret(0)
    if R.x(2):
        if sel == "scanInt:":
            v = max(-(1 << 31), min((1 << 31) - 1, v))
            R.m.write(R.x(2), (v & 0xFFFFFFFF).to_bytes(4, "little"))
        else:
            v = max(-(1 << 63), min((1 << 63) - 1, v)) if sel != "scanUnsignedLongLong:" else max(0, min(MASK, v))
            R.m.put_u64(R.x(2), v & MASK)
    R.ret(1)


@_new("NSScanner", "scanDouble:", "scanFloat:")
def _sc_float(R, obj, sel):
    import struct

    v = _scan_number(R, obj, _FLOAT_RE)
    if v is None:
        return R.ret(0)
    if R.x(2):
        R.m.write(R.x(2), struct.pack("<d" if sel == "scanDouble:" else "<f", v))
    R.ret(1)


@_new("NSScanner", "scanHexInt:", "scanHexLongLong:")
def _sc_hex(R, obj, sel):
    v = _scan_number(R, obj, _HEX_RE, hex_=True)
    if v is None:
        return R.ret(0)
    if R.x(2):
        if sel == "scanHexInt:":
            R.m.write(R.x(2), (min(v, 0xFFFFFFFF)).to_bytes(4, "little"))
        else:
            R.m.put_u64(R.x(2), min(v, MASK))
    R.ret(1)


# ======================================================================= NSUndoManager

class UndoState:
    def __init__(self):
        self.undo: List[list] = []       # groups of (target, selector, object, block)
        self.redo: List[list] = []
        self.open: Optional[list] = None
        self.depth = 0
        self.undoing = False
        self.redoing = False
        self.disabled = 0
        self.action_names: dict = {}
        self.pending_name = ""
        self.levels = 0
        self.groups_by_event = True


def _um(R: Runtime, obj: int) -> UndoState:
    st = R.state.get(obj)
    if not isinstance(st, UndoState):
        st = R.state[obj] = UndoState()
    return st


def _register(R: Runtime, obj: int, action) -> None:
    st = _um(R, obj)
    if st.disabled:
        return
    if st.open is None:
        st.open = []
        if st.groups_by_event and not st.depth:
            def close():
                if st.open is not None and not st.depth:
                    _close_group(R, obj, st)
            from .appkit import gui

            gui(R).after(0.0, close)
    st.open.append(action)
    if not st.undoing and not st.redoing:
        st.redo.clear()


def _document_heard(R: Runtime, obj: int, kind: int) -> None:
    """The undo manager of a document keeps count of its changes (kind: NSDocumentChangeType)."""
    if R.data_cells.get("open_documents"):
        from .appkit_saving import undo_event

        undo_event(R, obj, kind)


def _close_group(R: Runtime, obj: int, st: UndoState) -> None:
    group, st.open = st.open, None
    if not group:
        return
    stack = st.redo if st.undoing else st.undo
    stack.append(group)
    st.action_names[id(group)] = st.pending_name
    st.pending_name = ""
    if st.levels and len(st.undo) > st.levels:
        del st.undo[0]
    post_notification(R, "NSUndoManagerDidCloseUndoGroupNotification", obj)
    if not st.undoing and not st.redoing:
        _document_heard(R, obj, 0)


@_new("NSUndoManager", "init")
def _um_init(R, obj, sel):
    _um(R, obj)
    R.ret(obj)


@_new("NSUndoManager", "registerUndoWithTarget:selector:object:")
def _um_register(R, obj, sel):
    _register(R, obj, (R.x(2), R.sel_name(R.x(3)), R.x(4), 0))


@_new("NSUndoManager", "registerUndoWithTarget:handler:")
def _um_register_block(R, obj, sel):
    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(3)) if R.m.stub_for("__Block_copy") else R.x(3)
    _register(R, obj, (R.x(2), None, 0, block))


@_new("NSUndoManager", "beginUndoGrouping")
def _um_begin(R, obj, sel):
    st = _um(R, obj)
    if st.depth == 0 and st.open is None:
        st.open = []
    st.depth += 1


@_new("NSUndoManager", "endUndoGrouping")
def _um_end(R, obj, sel):
    st = _um(R, obj)
    st.depth = max(0, st.depth - 1)
    if st.depth == 0:
        _close_group(R, obj, st)


def _run_group(R: Runtime, obj: int, group: list) -> None:
    for target, selector, arg, block in reversed(group):
        if block:
            call_block(R, block, target)
        elif selector:
            R.send(target, selector, arg)


@_new("NSUndoManager", "undo", "undoNestedGroup")
def _um_undo(R, obj, sel):
    st = _um(R, obj)
    if st.open:
        _close_group(R, obj, st)
    if not st.undo:
        return
    group = st.undo.pop()
    name = st.action_names.get(id(group), "")
    post_notification(R, "NSUndoManagerWillUndoChangeNotification", obj)
    st.undoing = True
    st.open = []
    try:
        _run_group(R, obj, group)
    finally:
        st.pending_name = st.pending_name or name
        _close_group(R, obj, st)
        st.undoing = False
    post_notification(R, "NSUndoManagerDidUndoChangeNotification", obj)
    _document_heard(R, obj, 1)


@_new("NSUndoManager", "redo")
def _um_redo(R, obj, sel):
    st = _um(R, obj)
    if not st.redo:
        return
    group = st.redo.pop()
    name = st.action_names.get(id(group), "")
    post_notification(R, "NSUndoManagerWillRedoChangeNotification", obj)
    st.redoing = True
    st.open = []
    try:
        _run_group(R, obj, group)
    finally:
        g, st.open = st.open, None
        if g:
            st.undo.append(g)
            st.action_names[id(g)] = name
        st.redoing = False
    post_notification(R, "NSUndoManagerDidRedoChangeNotification", obj)
    _document_heard(R, obj, 5)


@_new("NSUndoManager", "canUndo", "canRedo")
def _um_can(R, obj, sel):
    st = _um(R, obj)
    can = bool(st.undo or st.open) if sel == "canUndo" else bool(st.redo)
    R.ret(1 if can else 0)


@_new("NSUndoManager", "isUndoing", "isRedoing", "isUndoRegistrationEnabled", "groupsByEvent")
def _um_flags(R, obj, sel):
    st = _um(R, obj)
    R.ret(int({"isUndoing": st.undoing, "isRedoing": st.redoing, "isUndoRegistrationEnabled": not st.disabled,
               "groupsByEvent": st.groups_by_event}[sel]))


@_new("NSUndoManager", "groupingLevel")
def _um_level(R, obj, sel):
    R.ret(_um(R, obj).depth)


@_new("NSUndoManager", "disableUndoRegistration", "enableUndoRegistration")
def _um_enable(R, obj, sel):
    st = _um(R, obj)
    st.disabled = st.disabled + 1 if sel.startswith("disable") else max(0, st.disabled - 1)


@_new("NSUndoManager", "setGroupsByEvent:")
def _um_set_groups(R, obj, sel):
    _um(R, obj).groups_by_event = bool(R.x(2) & 0xFF)


@_new("NSUndoManager", "setLevelsOfUndo:")
def _um_set_levels(R, obj, sel):
    _um(R, obj).levels = R.x(2)


@_new("NSUndoManager", "levelsOfUndo")
def _um_levels(R, obj, sel):
    R.ret(_um(R, obj).levels)


@_new("NSUndoManager", "setActionName:")
def _um_set_name(R, obj, sel):
    st = _um(R, obj)
    name = py_str(R, R.x(2)) if R.x(2) else ""
    if st.open is not None or not st.undo:
        st.pending_name = name
    else:
        st.action_names[id(st.undo[-1])] = name


def _top_name(st: UndoState, redo: bool) -> str:
    stack = st.redo if redo else st.undo
    if not redo and st.open is not None:
        return st.pending_name
    return st.action_names.get(id(stack[-1]), "") if stack else ""


@_new("NSUndoManager", "undoActionName", "redoActionName")
def _um_name(R, obj, sel):
    R.ret(new_string(R, _top_name(_um(R, obj), sel == "redoActionName")))


@_new("NSUndoManager", "undoMenuItemTitle", "redoMenuItemTitle")
def _um_title(R, obj, sel):
    redo = sel.startswith("redo")
    name = _top_name(_um(R, obj), redo)
    R.ret(new_string(R, ("Redo" if redo else "Undo") + (" " + name if name else "")))


@_new("NSUndoManager", "undoMenuTitleForUndoActionName:", "redoMenuTitleForUndoActionName:")
def _um_title_for(R, obj, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(new_string(R, ("Redo" if sel.startswith("redo") else "Undo") + (" " + name if name else "")))


@_new("NSUndoManager", "removeAllActions")
def _um_clear(R, obj, sel):
    st = _um(R, obj)
    st.undo.clear()
    st.redo.clear()
    st.open = None
    st.depth = 0


@_new("NSUndoManager", "removeAllActionsWithTarget:")
def _um_clear_target(R, obj, sel):
    st = _um(R, obj)
    for stack in (st.undo, st.redo):
        for group in stack:
            group[:] = [a for a in group if a[0] != R.x(2)]
        stack[:] = [g for g in stack if g]


@_new("NSUndoManager", "setActionIsDiscardable:", "setRunLoopModes:")
def _um_noop(R, obj, sel):
    pass


# ======================================================================= NSProcessInfo's extras

@_new("NSProcessInfo", "beginActivityWithOptions:reason:")
def _pi_activity(R, obj, sel):
    R.ret(R.alloc(R.host("NSObject")))


@_new("NSProcessInfo", "endActivity:", "disableSuddenTermination", "enableSuddenTermination",
      "disableAutomaticTermination:", "enableAutomaticTermination:", "setAutomaticTerminationSupportEnabled:",
      "performActivityWithOptions:reason:usingBlock:")
def _pi_noop(R, obj, sel):
    if sel == "performActivityWithOptions:reason:usingBlock:" and R.x(4):
        call_block(R, R.x(4))


@_new("NSProcessInfo", "thermalState", "isLowPowerModeEnabled")
def _pi_zero(R, obj, sel):
    R.ret(0)


@_new("NSProcessInfo", "physicalMemory")
def _pi_memory(R, obj, sel):
    R.ret(16 * 1024 ** 3)


@_new("NSProcessInfo", "systemUptime")
def _pi_uptime(R, obj, sel):
    R.ret_d(time.monotonic())


@_new("NSProcessInfo", "isMacCatalystApp", "isiOSAppOnMac")
def _pi_no(R, obj, sel):
    R.ret(0)


# ======================================================================= string encodings

@_cls_new("NSString", "availableStringEncodings")
def _string_available_encodings(R, cls, sel):
    import struct

    from . import encodings
    cells = R.data_cells.setdefault("ns-encodings", {})
    if "list" not in cells:
        vals = encodings.available_ns() + [0]
        p = R.m.libc.malloc_(8 * len(vals))
        R.m.write(p, struct.pack(f"<{len(vals)}Q", *vals))
        cells["list"] = p
    R.ret(cells["list"])


@_cls_new("NSString", "localizedNameOfStringEncoding:")
def _string_encoding_name(R, cls, sel):
    from . import encodings
    e = encodings.by_ns(R.x(2))
    R.ret(new_string(R, e.name if e else ""))


@_cls_new("NSString", "defaultCStringEncoding")
def _string_default_c_encoding(R, cls, sel):
    R.ret(30)                     # NSMacOSRomanStringEncoding, as on macOS

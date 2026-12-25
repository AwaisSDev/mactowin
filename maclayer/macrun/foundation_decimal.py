"""NSDecimal and NSDecimalNumber: Foundation's base-10 numbers.

An NSDecimal is a 20-byte struct: a 32-bit word (exponent:8 signed, length:4, isNegative:1,
isCompact:1, reserved:18) and a 128-bit mantissa in eight 16-bit words, least significant first.
Its value is mantissa * 10**exponent. The arithmetic here runs on Python's decimal module with
38 significant digits, the precision of the 128-bit mantissa.
"""

from __future__ import annotations

import decimal
import struct
from decimal import Decimal

from .foundation import new_string, py_str
from .libsystem import libc
from .objc import Runtime, classmethod_, host_class, method

host_class("NSDecimalNumber", "NSNumber")

SIZE = 20
_MAX_MANTISSA = (1 << 128) - 1
_ROUNDING = {0: decimal.ROUND_HALF_UP, 1: decimal.ROUND_FLOOR, 2: decimal.ROUND_CEILING, 3: decimal.ROUND_HALF_EVEN}
NAN = Decimal("NaN")

# NSCalculationError
NO_ERROR, LOSS_OF_PRECISION, UNDERFLOW, OVERFLOW, DIVIDE_BY_ZERO = range(5)


def _context(mode: int = 0) -> decimal.Context:
    return decimal.Context(prec=38, rounding=_ROUNDING.get(mode, decimal.ROUND_HALF_UP), Emax=127 + 38, Emin=-128 - 38)


def unpack(raw: bytes) -> Decimal:
    word, *parts = struct.unpack("<I8H", raw[:SIZE])
    exponent = word & 0xFF
    if exponent & 0x80:
        exponent -= 0x100
    length = (word >> 8) & 0xF
    negative = (word >> 12) & 1
    mantissa = 0
    for i in range(min(length, 8) - 1, -1, -1):
        mantissa = (mantissa << 16) | parts[i]
    if length == 0:
        return NAN if negative else Decimal(0)
    return Decimal((negative, tuple(int(c) for c in str(mantissa)), exponent))


def pack(value: Decimal) -> bytes:
    """The compact NSDecimal for value (NaN for values it cannot hold)."""
    if value.is_nan() or value.is_infinite():
        return struct.pack("<I8H", (1 << 12), *([0] * 8))
    if value == 0:
        return struct.pack("<I8H", 1 << 13, *([0] * 8))
    sign, digits, exponent = value.normalize(_context()).as_tuple()
    mantissa = int("".join(map(str, digits)))
    while mantissa > _MAX_MANTISSA:          # too many digits: drop the least significant
        mantissa = (mantissa + 5) // 10
        exponent += 1
    while exponent > 127 and mantissa * 10 <= _MAX_MANTISSA:
        mantissa *= 10
        exponent -= 1
    while exponent < -128 and mantissa:
        mantissa //= 10
        exponent += 1
    if exponent > 127:
        return struct.pack("<I8H", (1 << 12), *([0] * 8))
    if mantissa == 0:
        return struct.pack("<I8H", 1 << 13, *([0] * 8))
    words = []
    while mantissa:
        words.append(mantissa & 0xFFFF)
        mantissa >>= 16
    word = (exponent & 0xFF) | (len(words) << 8) | (sign << 12) | (1 << 13)
    return struct.pack("<I8H", word, *(words + [0] * (8 - len(words))))


def read(m, addr: int) -> Decimal:
    return unpack(bytes(m.read(addr, SIZE)))


def write(m, addr: int, value: Decimal) -> None:
    m.write(addr, pack(value))


def to_decimal(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        return Decimal(repr(value))
    return Decimal(int(value))


def describe(value: Decimal) -> str:
    if value.is_nan():
        return "NaN"
    text = format(value.normalize(_context()), "f")
    return text


# ------------------------------------------------------------------- C functions

def _store_result(L, value: Decimal, mode: int) -> None:
    """Write the (rounded) result to *x0 and return the NSCalculationError."""
    if value.is_nan():
        write(L.m, L.arg(0), NAN)
        return L.ret(NO_ERROR)
    rounded = _context(mode).plus(value)
    err = LOSS_OF_PRECISION if rounded != value else NO_ERROR
    if rounded.adjusted() > 127 + 38:
        write(L.m, L.arg(0), NAN)
        return L.ret(OVERFLOW)
    write(L.m, L.arg(0), rounded)
    L.ret(err)


def _binary(op):
    def fn(L):
        a, b = read(L.m, L.arg(1)), read(L.m, L.arg(2))
        mode = L.arg(3)
        if a.is_nan() or b.is_nan():
            write(L.m, L.arg(0), NAN)
            return L.ret(NO_ERROR)
        if op == "div" and b == 0:
            write(L.m, L.arg(0), NAN)
            return L.ret(DIVIDE_BY_ZERO)
        ctx = decimal.Context(prec=60)
        value = {"add": ctx.add, "sub": ctx.subtract, "mul": ctx.multiply, "div": ctx.divide}[op](a, b)
        _store_result(L, value, mode)
    return fn


libc("NSDecimalAdd")(_binary("add"))
libc("NSDecimalSubtract")(_binary("sub"))
libc("NSDecimalMultiply")(_binary("mul"))
libc("NSDecimalDivide")(_binary("div"))


@libc("NSDecimalPower")
def _decimal_power(L):
    a = read(L.m, L.arg(1))
    if a.is_nan():
        write(L.m, L.arg(0), NAN)
        return L.ret(NO_ERROR)
    _store_result(L, decimal.Context(prec=60).power(a, L.arg(2)), L.arg(3))


@libc("NSDecimalMultiplyByPowerOf10")
def _decimal_pow10(L):
    a = read(L.m, L.arg(1))
    power = L.arg(2) & 0xFFFF
    if power & 0x8000:
        power -= 0x10000
    if a.is_nan():
        write(L.m, L.arg(0), NAN)
        return L.ret(NO_ERROR)
    _store_result(L, a.scaleb(power, decimal.Context(prec=60)), L.arg(3))


@libc("NSDecimalCompare")
def _decimal_compare(L):
    a, b = read(L.m, L.arg(0)), read(L.m, L.arg(1))
    if a.is_nan() or b.is_nan():
        return L.ret((-1 if not a.is_nan() else (0 if b.is_nan() else 1)) & 0xFFFFFFFFFFFFFFFF)
    L.ret((-1 if a < b else (1 if a > b else 0)) & 0xFFFFFFFFFFFFFFFF)


@libc("NSDecimalCompact")
def _decimal_compact(L):
    write(L.m, L.arg(0), read(L.m, L.arg(0)))


@libc("NSDecimalCopy")
def _decimal_copy(L):
    L.m.write(L.arg(0), bytes(L.m.read(L.arg(1), SIZE)))


@libc("NSDecimalNormalize")
def _decimal_normalize(L):
    L.ret(NO_ERROR)


@libc("NSDecimalRound")
def _decimal_round(L):
    a = read(L.m, L.arg(1))
    scale = L.arg(2) & 0xFFFFFFFFFFFFFFFF
    if scale >> 63:
        scale -= 1 << 64
    if a.is_nan() or scale == 32767:   # NSDecimalNoScale
        write(L.m, L.arg(0), a)
        return
    q = Decimal(1).scaleb(-scale)
    write(L.m, L.arg(0), a.quantize(q, rounding=_ROUNDING.get(L.arg(3), decimal.ROUND_HALF_UP)))


@libc("NSDecimalIsNotANumber")
def _decimal_is_nan(L):
    L.ret(1 if read(L.m, L.arg(0)).is_nan() else 0)


@libc("NSDecimalString")
def _decimal_string(L):
    L.ret(new_string(L.m.objc, describe(read(L.m, L.arg(0)))))


# ------------------------------------------------------------------- NSDecimalNumber

def number_value(R: Runtime, obj: int) -> Decimal:
    st = R.state.get(obj)
    if isinstance(st, tuple) and st:
        try:
            return to_decimal(st[0])
        except (TypeError, ValueError, decimal.InvalidOperation):
            return NAN
    return NAN


def new_decimal_number(R: Runtime, value: Decimal) -> int:
    obj = R.alloc(R.host("NSDecimalNumber"))
    R.state[obj] = (value, "d")
    return obj


def _set(R: Runtime, obj: int, value: Decimal) -> int:
    R.state[obj] = (value, "d")
    return obj


@method("NSDecimalNumber", "initWithDecimal:")
def _dn_init_decimal(R, obj, sel):
    R.ret(_set(R, obj, read(R.m, R.x(2))))


@classmethod_("NSDecimalNumber", "decimalNumberWithDecimal:")
def _dn_with_decimal(R, cls, sel):
    R.ret(new_decimal_number(R, read(R.m, R.x(2))))


def _parse(text: str) -> Decimal:
    try:
        return Decimal(text.strip())
    except decimal.InvalidOperation:
        return NAN


@method("NSDecimalNumber", "initWithString:", "initWithString:locale:")
def _dn_init_string(R, obj, sel):
    R.ret(_set(R, obj, _parse(py_str(R, R.x(2))) if R.x(2) else NAN))


@classmethod_("NSDecimalNumber", "decimalNumberWithString:", "decimalNumberWithString:locale:")
def _dn_with_string(R, cls, sel):
    R.ret(new_decimal_number(R, _parse(py_str(R, R.x(2))) if R.x(2) else NAN))


def _mantissa_value(R) -> Decimal:
    mantissa, exponent, negative = R.x(2), R.x(3) & 0xFFFF, R.x(4) & 0xFF
    if exponent & 0x8000:
        exponent -= 0x10000
    return Decimal((1 if negative else 0, tuple(int(c) for c in str(mantissa)), exponent))


@method("NSDecimalNumber", "initWithMantissa:exponent:isNegative:")
def _dn_init_mantissa(R, obj, sel):
    R.ret(_set(R, obj, _mantissa_value(R)))


@classmethod_("NSDecimalNumber", "decimalNumberWithMantissa:exponent:isNegative:")
def _dn_with_mantissa(R, cls, sel):
    R.ret(new_decimal_number(R, _mantissa_value(R)))


for _name, _value in (("zero", Decimal(0)), ("one", Decimal(1)), ("notANumber", NAN),
                      ("maximumDecimalNumber", Decimal(_MAX_MANTISSA).scaleb(127)),
                      ("minimumDecimalNumber", -Decimal(_MAX_MANTISSA).scaleb(127))):
    def _constant(R, cls, sel, value=_value):
        R.ret(new_decimal_number(R, value))
    classmethod_("NSDecimalNumber", _name)(_constant)


@method("NSNumber", "decimalValue")
def _number_decimal_value(R, obj, sel):
    write(R.m, R.x(8), number_value(R, obj))


@method("NSDecimalNumber", "description", "stringValue", "descriptionWithLocale:")
def _dn_description(R, obj, sel):
    R.ret(new_string(R, describe(number_value(R, obj))))


@method("NSDecimalNumber", "doubleValue")
def _dn_double(R, obj, sel):
    v = number_value(R, obj)
    R.ret_d(float(v))


@method("NSDecimalNumber", "objCType")
def _dn_objctype(R, obj, sel):
    cells = R.data_cells.setdefault("objctypes", {})
    if "d" not in cells:
        cells["d"] = R._cstr("d")
    R.ret(cells["d"])


def _arith(op):
    def fn(R, obj, sel):
        a, b = number_value(R, obj), number_value(R, R.x(2))
        ctx = decimal.Context(prec=60)
        if a.is_nan() or b.is_nan() or (op == "div" and b == 0):
            return R.ret(new_decimal_number(R, NAN))
        value = {"add": ctx.add, "sub": ctx.subtract, "mul": ctx.multiply, "div": ctx.divide}[op](a, b)
        R.ret(new_decimal_number(R, _context().plus(value)))
    return fn


for _sel, _op in (("decimalNumberByAdding:", "add"), ("decimalNumberBySubtracting:", "sub"),
                  ("decimalNumberByMultiplyingBy:", "mul"), ("decimalNumberByDividingBy:", "div")):
    method("NSDecimalNumber", _sel, _sel + "withBehavior:")(_arith(_op))


@method("NSDecimalNumber", "decimalNumberByRaisingToPower:", "decimalNumberByRaisingToPower:withBehavior:")
def _dn_power(R, obj, sel):
    a = number_value(R, obj)
    R.ret(new_decimal_number(R, NAN if a.is_nan() else _context().power(a, R.x(2))))


@method("NSDecimalNumber", "decimalNumberByMultiplyingByPowerOf10:", "decimalNumberByMultiplyingByPowerOf10:withBehavior:")
def _dn_pow10(R, obj, sel):
    a = number_value(R, obj)
    p = R.x(2) & 0xFFFF
    if p & 0x8000:
        p -= 0x10000
    R.ret(new_decimal_number(R, NAN if a.is_nan() else a.scaleb(p)))


@method("NSDecimalNumber", "compare:")
def _dn_compare(R, obj, sel):
    a, b = number_value(R, obj), number_value(R, R.x(2))
    if a.is_nan() or b.is_nan():
        return R.ret(0)
    R.ret((-1 if a < b else (1 if a > b else 0)) & 0xFFFFFFFFFFFFFFFF)


@method("NSDecimalNumber", "isEqual:", "isEqualToNumber:")
def _dn_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSNumber") and number_value(R, obj) == number_value(R, other) else 0)

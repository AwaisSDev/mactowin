"""Units and measurements: NSUnit and Apple's dimensions, NSMeasurement, NSMeasurementFormatter."""

from __future__ import annotations

import re
from typing import Dict, Tuple

from .foundation import new_number, new_string, py_str
from .objc import Runtime, classmethod_, host_class, method

for _n, _s in (("NSUnitConverter", "NSObject"), ("NSUnitConverterLinear", "NSUnitConverter"), ("NSUnit", "NSObject"),
               ("NSDimension", "NSUnit"), ("NSMeasurement", "NSObject")):
    host_class(_n, _s)

# class -> (base unit, {name: (symbol, how many base units it is[, what is added])})
DIMENSIONS: Dict[str, Tuple[str, Dict[str, tuple]]] = {
    "NSUnitLength": ("meters", {
        "megameters": ("Mm", 1e6), "kilometers": ("km", 1e3), "hectometers": ("hm", 100.0), "decameters": ("dam", 10.0),
        "meters": ("m", 1.0), "decimeters": ("dm", 0.1), "centimeters": ("cm", 0.01), "millimeters": ("mm", 1e-3),
        "micrometers": ("µm", 1e-6), "nanometers": ("nm", 1e-9), "picometers": ("pm", 1e-12), "inches": ("in", 0.0254),
        "feet": ("ft", 0.3048), "yards": ("yd", 0.9144), "miles": ("mi", 1609.344), "scandinavianMiles": ("smi", 10000.0),
        "lightyears": ("ly", 9.461e15), "nauticalMiles": ("NM", 1852.0), "fathoms": ("ftm", 1.8288), "furlongs": ("fur", 201.168),
        "astronomicalUnits": ("ua", 1.496e11), "parsecs": ("pc", 3.086e16)}),
    "NSUnitMass": ("kilograms", {
        "kilograms": ("kg", 1.0), "grams": ("g", 1e-3), "decigrams": ("dg", 1e-4), "centigrams": ("cg", 1e-5), "milligrams": ("mg", 1e-6),
        "micrograms": ("µg", 1e-9), "nanograms": ("ng", 1e-12), "picograms": ("pg", 1e-15), "ounces": ("oz", 0.0283495),
        "poundsMass": ("lb", 0.453592), "stones": ("st", 6.35029), "metricTons": ("t", 1000.0), "shortTons": ("ton", 907.185),
        "carats": ("ct", 2e-4), "ouncesTroy": ("oz t", 0.03110348), "slugs": ("slug", 14.5939)}),
    "NSUnitTemperature": ("kelvin", {
        "kelvin": ("K", 1.0), "celsius": ("°C", 1.0, 273.15), "fahrenheit": ("°F", 5 / 9, 255.37222222222427)}),
    "NSUnitDuration": ("seconds", {
        "hours": ("hr", 3600.0), "minutes": ("min", 60.0), "seconds": ("s", 1.0), "milliseconds": ("ms", 1e-3),
        "microseconds": ("µs", 1e-6), "nanoseconds": ("ns", 1e-9), "picoseconds": ("ps", 1e-12)}),
    "NSUnitSpeed": ("metersPerSecond", {
        "metersPerSecond": ("m/s", 1.0), "kilometersPerHour": ("km/h", 0.277778), "milesPerHour": ("mph", 0.44704), "knots": ("kn", 0.514444)}),
    "NSUnitAngle": ("degrees", {
        "degrees": ("°", 1.0), "arcMinutes": ("ʹ", 0.016667), "arcSeconds": ("ʺ", 0.00027778), "radians": ("rad", 57.2958),
        "gradians": ("grad", 0.9), "revolutions": ("rev", 360.0)}),
    "NSUnitArea": ("squareMeters", {
        "squareMegameters": ("Mm²", 1e12), "squareKilometers": ("km²", 1e6), "squareMeters": ("m²", 1.0), "squareCentimeters": ("cm²", 1e-4),
        "squareMillimeters": ("mm²", 1e-6), "squareInches": ("in²", 0.00064516), "squareFeet": ("ft²", 0.092903),
        "squareYards": ("yd²", 0.836127), "squareMiles": ("mi²", 2.59e6), "acres": ("ac", 4046.86), "ares": ("a", 100.0), "hectares": ("ha", 1e4)}),
    "NSUnitVolume": ("liters", {
        "megaliters": ("ML", 1e6), "kiloliters": ("kL", 1e3), "liters": ("L", 1.0), "deciliters": ("dl", 0.1), "centiliters": ("cL", 0.01),
        "milliliters": ("mL", 1e-3), "cubicKilometers": ("km³", 1e12), "cubicMeters": ("m³", 1000.0), "cubicDecimeters": ("dm³", 1.0),
        "cubicCentimeters": ("cm³", 1e-3), "cubicMillimeters": ("mm³", 1e-6), "cubicInches": ("in³", 0.0163871), "cubicFeet": ("ft³", 28.3168),
        "cubicYards": ("yd³", 764.555), "cubicMiles": ("mi³", 4.168e12), "acreFeet": ("af", 1.233e6), "bushels": ("bsh", 35.2391),
        "teaspoons": ("tsp", 0.00492892), "tablespoons": ("tbsp", 0.0147868), "fluidOunces": ("fl oz", 0.0295735), "cups": ("cup", 0.24),
        "pints": ("pt", 0.473176), "quarts": ("qt", 0.946353), "gallons": ("gal", 3.78541), "imperialPints": ("pt", 0.568261),
        "imperialQuarts": ("qt", 1.13652), "imperialGallons": ("gal", 4.54609), "metricCups": ("metric cup", 0.25)}),
    "NSUnitPressure": ("newtonsPerMetersSquared", {
        "newtonsPerMetersSquared": ("N/m²", 1.0), "gigapascals": ("GPa", 1e9), "megapascals": ("MPa", 1e6), "kilopascals": ("kPa", 1e3),
        "hectopascals": ("hPa", 100.0), "inchesOfMercury": ("inHg", 3386.39), "bars": ("bar", 1e5), "millibars": ("mbar", 100.0),
        "millimetersOfMercury": ("mmHg", 133.322), "poundsForcePerSquareInch": ("psi", 6894.76)}),
    "NSUnitEnergy": ("joules", {
        "kilojoules": ("kJ", 1e3), "joules": ("J", 1.0), "kilocalories": ("kCal", 4184.0), "calories": ("cal", 4.184), "kilowattHours": ("kWh", 3.6e6)}),
    "NSUnitPower": ("watts", {
        "terawatts": ("TW", 1e12), "gigawatts": ("GW", 1e9), "megawatts": ("MW", 1e6), "kilowatts": ("kW", 1e3), "watts": ("W", 1.0),
        "milliwatts": ("mW", 1e-3), "microwatts": ("µW", 1e-6), "horsepower": ("hp", 745.7)}),
    "NSUnitFrequency": ("hertz", {
        "terahertz": ("THz", 1e12), "gigahertz": ("GHz", 1e9), "megahertz": ("MHz", 1e6), "kilohertz": ("kHz", 1e3), "hertz": ("Hz", 1.0),
        "millihertz": ("mHz", 1e-3), "framesPerSecond": ("fps", 1.0)}),
    "NSUnitElectricCurrent": ("amperes", {"kiloamperes": ("kA", 1e3), "amperes": ("A", 1.0), "milliamperes": ("mA", 1e-3)}),
    "NSUnitElectricPotentialDifference": ("volts", {"kilovolts": ("kV", 1e3), "volts": ("V", 1.0), "millivolts": ("mV", 1e-3)}),
    "NSUnitInformationStorage": ("bytes", {
        "bytes": ("B", 1.0), "bits": ("bit", 0.125),
        **{f"{p}bytes": (s + "B", 1000.0 ** (i + 1)) for i, (p, s) in enumerate(zip(("kilo", "mega", "giga", "tera", "peta", "exa"), "kMGTPE"))},
        **{f"{p}bytes": (s + "iB", 1024.0 ** (i + 1)) for i, (p, s) in enumerate(zip(("kibi", "mebi", "gibi", "tebi", "pebi", "exbi"), "KMGTPE"))},
        **{f"{p}bits": (s + "b", 125.0 * 1000.0 ** i) for i, (p, s) in enumerate(zip(("kilo", "mega", "giga", "tera"), "kMGT"))}}),
}


@method("NSUnitConverterLinear", "initWithCoefficient:", "initWithCoefficient:constant:")
def _linear(R, obj, sel):
    R.state[obj] = (R.d(0), R.d(1) if sel.endswith("constant:") else 0.0)
    R.ret(obj)


@method("NSUnitConverterLinear", "coefficient", "constant")
def _linear_get(R, obj, sel):
    R.ret_d(R.state.get(obj, (1.0, 0.0))[sel == "constant"])


@method("NSUnitConverter", "baseUnitValueFromValue:", "valueFromBaseUnitValue:")
def _convert(R, obj, sel):
    k, c = R.state.get(obj, (1.0, 0.0))
    R.ret_d(R.d(0) * k + c if sel.startswith("base") else (R.d(0) - c) / k)


@method("NSUnit", "initWithSymbol:")
@method("NSDimension", "initWithSymbol:converter:")
def _unit_init(R, obj, sel):
    R.state[obj] = (py_str(R, R.x(2)), R.x(3) if sel.endswith("converter:") else 0)
    R.ret(obj)


@method("NSUnit", "symbol")
def _unit_symbol(R, obj, sel):
    R.ret(new_string(R, R.state.get(obj, ("", 0))[0]))


@method("NSDimension", "converter")
def _unit_converter(R, obj, sel):
    R.ret(R.state.get(obj, ("", 0))[1])


@method("NSUnit", "isEqual:")
def _unit_equal(R, obj, sel):
    other = R.x(2)
    if other == obj or not other or not R.is_kind(other, "NSUnit"):
        return R.ret(int(other == obj))
    (a, ca), (b, cb) = R.state.get(obj, ("", 0)), R.state.get(other, ("", 0))
    R.ret(int(a == b and R.state.get(ca) == R.state.get(cb)))


@method("NSUnit", "hash")
def _unit_hash(R, obj, sel):
    R.ret(hash(R.state.get(obj, ("", 0))[0]) & 0xFFFFFFFF)


def _dimension(cls: str, base: str, units: Dict[str, tuple]) -> None:
    host_class(cls, "NSDimension")

    @classmethod_(cls, *units)
    def _get(R, c, sel):
        held = R.data_cells.setdefault("units", {})
        if (cls, sel) not in held:
            symbol, k, *more = units[sel]
            converter = R.alloc(R.host("NSUnitConverterLinear"))
            R.state[converter] = (k, more[0] if more else 0.0)
            unit = held[(cls, sel)] = R.alloc(R.host(cls))
            R.state[unit] = (symbol, converter)
        R.ret(held[(cls, sel)])

    @classmethod_(cls, "baseUnit")
    def _base(R, c, sel):
        R.ret(R.send(c, base))


for _cls, (_base_unit, _units) in DIMENSIONS.items():
    _dimension(_cls, _base_unit, _units)


# ======================================================================= measurements

@method("NSMeasurement", "initWithDoubleValue:unit:")
def _measure_init(R, obj, sel):
    R.state[obj] = (R.d(0), R.x(2))
    R.ret(obj)


@method("NSMeasurement", "doubleValue")
def _measure_value(R, obj, sel):
    R.ret_d(R.state[obj][0])


@method("NSMeasurement", "unit")
def _measure_unit(R, obj, sel):
    R.ret(R.state[obj][1])


def in_base(R: Runtime, value: float, unit: int) -> float:
    converter = R.send(unit, "converter") if R.responds(unit, "converter") else 0
    return R.send(converter, "baseUnitValueFromValue:", fargs=(value,), float_result=True) if converter else value


def converted(R: Runtime, value: float, unit: int, other: int) -> float:
    if unit == other or R.send(unit, "isEqual:", other) & 0xFF:
        return value
    converter = R.send(other, "converter") if R.responds(other, "converter") else 0
    base = in_base(R, value, unit)
    return R.send(converter, "valueFromBaseUnitValue:", fargs=(base,), float_result=True) if converter else base


def new_measurement(R: Runtime, value: float, unit: int) -> int:
    obj = R.alloc(R.host("NSMeasurement"))
    R.state[obj] = (value, unit)
    return obj


@method("NSMeasurement", "canBeConvertedToUnit:")
def _measure_can(R, obj, sel):
    unit = R.state[obj][1]
    R.ret(int(R.class_of(unit) is R.class_of(R.x(2)) and R.is_kind(unit, "NSDimension")))


@method("NSMeasurement", "measurementByConvertingToUnit:")
def _measure_convert(R, obj, sel):
    value, unit = R.state[obj]
    R.ret(new_measurement(R, converted(R, value, unit, R.x(2)), R.x(2)))


@method("NSMeasurement", "measurementByAddingMeasurement:", "measurementBySubtractingMeasurement:")
def _measure_add(R, obj, sel):
    value, unit = R.state[obj]
    other, its = R.state[R.x(2)]
    more = converted(R, other, its, unit)
    R.ret(new_measurement(R, value + more if "Adding" in sel else value - more, unit))


@method("NSMeasurement", "isEqual:")
def _measure_equal(R, obj, sel):
    other = R.state.get(R.x(2)) if R.x(2) and R.is_kind(R.x(2), "NSMeasurement") else None
    if other is None:
        return R.ret(0)
    value, unit = R.state[obj]
    R.ret(int(value == other[0] and bool(R.send(unit, "isEqual:", other[1]) & 0xFF)))


def _plain(v: float, digits: int = 3) -> str:
    text = f"{v:,.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


@method("NSMeasurement", "description")
def _measure_text(R, obj, sel):
    value, unit = R.state[obj]
    R.ret(new_string(R, f"<NSMeasurement: {obj:#x}> value: {value:f} unit: {R.state.get(unit, ('', 0))[0]}"))


PROVIDED, NATURAL, BARE_DEGREES = 1, 2, 4                 # NSMeasurementFormatterUnitOptions
SHORT, MEDIUM, LONG = 1, 2, 3                              # NSFormattingUnitStyle


def _formatter(R: Runtime, obj: int) -> dict:
    st = R.state.get(obj)
    if not isinstance(st, dict):
        st = R.state[obj] = {"style": MEDIUM, "options": 0, "numbers": 0, "locale": 0}
    return st


@method("NSMeasurementFormatter", "setUnitOptions:", "setUnitStyle:", "setNumberFormatter:", "setLocale:")
def _set_formatter(R, obj, sel):
    key = {"setUnitOptions:": "options", "setUnitStyle:": "style", "setNumberFormatter:": "numbers", "setLocale:": "locale"}[sel]
    _formatter(R, obj)[key] = R.send(R.x(2), "retain") if key in ("numbers", "locale") and R.x(2) else R.x(2)


@method("NSMeasurementFormatter", "unitOptions", "unitStyle")
def _get_formatter(R, obj, sel):
    R.ret(_formatter(R, obj)["options" if sel == "unitOptions" else "style"])


@method("NSMeasurementFormatter", "locale")
def _get_locale(R, obj, sel):
    R.ret(_formatter(R, obj)["locale"] or R.send(R.host("NSLocale").addr, "currentLocale"))


@method("NSMeasurementFormatter", "numberFormatter")
def _get_numbers(R, obj, sel):
    st = _formatter(R, obj)
    if not st["numbers"]:
        st["numbers"] = R.send(R.send(R.host("NSNumberFormatter").addr, "alloc"), "init")
        R.send(st["numbers"], "setNumberStyle:", 1)        # decimal: at most three digits behind the point
    R.ret(st["numbers"])


def _full_name(symbol: str, one: bool) -> str:
    for _base, units in DIMENSIONS.values():
        for name, (short, *_rest) in units.items():
            if short == symbol:
                words = re.sub(r"([A-Z])", lambda m: " " + m.group(1).lower(), name)
                return {"celsius": "degrees Celsius", "fahrenheit": "degrees Fahrenheit"}.get(name) or (
                    re.sub(r"s\b", "", {"feet": "foot", "inches": "inch"}.get(words, words), count=1) if one else words)
    return symbol


@method("NSMeasurementFormatter", "stringFromMeasurement:")
def _measure_format(R, obj, sel):
    """Written with the unit it has (as with NSMeasurementFormatterUnitOptionsProvidedUnit)."""
    st, (value, unit) = _formatter(R, obj), R.state[R.x(2)]
    symbol = R.state.get(unit, ("", 0))[0]
    number = py_str(R, R.send(st["numbers"], "stringFromNumber:", new_number(R, value))) if st["numbers"] else _plain(value)
    if symbol[:1] == "°" and st["style"] != LONG:
        return R.ret(new_string(R, number + ("°" if st["options"] & BARE_DEGREES or st["style"] == SHORT else symbol)))
    if st["style"] == LONG:
        symbol = _full_name(symbol, value == 1)
    R.ret(new_string(R, f"{number}{'' if st['style'] == SHORT else ' '}{symbol}"))


@method("NSMeasurementFormatter", "stringFromUnit:")
def _unit_format(R, obj, sel):
    R.ret(new_string(R, R.state.get(R.x(2), ("", 0))[0]))

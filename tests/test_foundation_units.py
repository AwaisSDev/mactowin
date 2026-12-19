"""Unit tests for pieces of the macOS layer that are plain Python: JSON5 reading, NSDecimal's memory layout,
the text-encoding table and CoreGraphics pixel-format conversion (no emulated program needed)."""

import struct
from decimal import Decimal

import pytest

from mactowin.macrun import encodings
from mactowin.macrun import foundation_decimal as dec
from mactowin.macrun.coregraphics_image import (ALPHA_LAST, ALPHA_NONE, ALPHA_PREMUL_FIRST, ORDER_32_LITTLE,
                                                Format, from_rgba, to_rgba)
from mactowin.macrun.foundation_misc import json5_loads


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

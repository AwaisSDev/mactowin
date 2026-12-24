"""Apple event descriptors as values (no emulator needed)."""

import struct

from mactowin.macrun.apple_events import (BOOL, DOUBLE, LIST, SINT32, TEXT, UNICODE, UTF8, Desc, code, text_desc)


def test_values_and_coercions():
    assert code("GURL") == 0x4755524C
    d = text_desc("42 ")
    assert d.kind == UNICODE and d.text() == "42 " and d.number() == 42
    assert d.coerced(SINT32).data == struct.pack("<i", 42)
    assert d.coerced(DOUBLE).number() == 42.0
    assert Desc(SINT32, struct.pack("<i", -7)).coerced(UTF8).data == b"-7"
    assert text_desc("caf\u00e9", TEXT).data == b"caf\x8e"
    assert Desc(SINT32, struct.pack("<i", 0)).coerced(BOOL).number() == 0
    assert text_desc("no number").coerced(SINT32) is None


def test_lists():
    one = Desc(SINT32, struct.pack("<i", 1)).coerced(LIST)
    assert one.kind == LIST and len(one.items) == 1
    assert one.coerced(SINT32).number() == 1               # a list of one stands for what is in it
    two = one.copy()
    two.items.append(text_desc("b"))
    assert two.coerced(SINT32) is None and len(one.items) == 1

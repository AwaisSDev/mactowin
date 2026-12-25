"""Apple event descriptors as values (no emulator needed)."""

import struct

from maclayer.macrun.apple_events import (BOOL, DOUBLE, LIST, SINT32, TEXT, UNICODE, UTF8, Desc, code, text_desc)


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


def test_http_messages():
    from maclayer.macrun.cf_streams import Message

    m = Message(True)
    assert m.append(b"POST /a?b=1 HTTP/1.1\r\nHost: x\r\nX-Long: one\r\n  two\r\n") and m.waiting is not None
    assert m.append(b"\r\nbo") and m.append(b"dy")
    assert (m.method, m.url, m.version, m.body, m.waiting) == ("POST", "/a?b=1", "HTTP/1.1", b"body", None)
    assert m.value("x-long") == "one two" and m.value("none") is None
    r = Message(False)
    assert r.append(b"HTTP/1.1 404 Not Found\nSet-Cookie: a\nSet-Cookie: b\n\n")
    assert (r.status, r.reason, r.value("set-cookie")) == (404, "Not Found", "a, b")
    assert not Message(False).append(b"garbage\r\n\r\n")
    q = Message(True)
    q.method, q.url = "GET", "http://me@example.org:81/p?q"
    q.set("Accept", "*/*")
    q.set("accept", "text/html")
    assert q.whole() == b"GET /p?q HTTP/1.1\r\nHost: example.org:81\r\naccept: text/html\r\n\r\n"


def test_transforms():
    import math

    from maclayer.macrun.launch_services import inverted, kind_string, moving, multiply, scaling, turning

    m = multiply(multiply(scaling(2, 3, 4), turning(math.pi / 2, 0, 0, 1)), moving(5, 6, 7))
    assert [round(v, 9) for v in m] == [0, 2, 0, 0, -3, 0, 0, 0, 0, 0, 4, 0, 5, 6, 7, 1]
    assert [round(v, 9) for v in multiply(m, inverted(m))] == list(scaling(1, 1, 1))
    assert kind_string("a.PDF", False) == "PDF document" and kind_string("A.app", True) == "Application"
    assert kind_string(".profile", False) == "Document" and kind_string("x.zzz", False) == "ZZZ file"

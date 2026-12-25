"""The accessibility API programs use to look at and move other programs' windows (AXUIElement). A program
here is like one the user has not allowed that yet: it is told so by every call. AXValue, which only holds
points, sizes and ranges, works."""

from __future__ import annotations

from .libsystem import libc
from .objc import Runtime, host_class

host_class("__AXUIElement", "NSObject")
host_class("__AXValue", "NSObject")
API_DISABLED, ILLEGAL = -25211 & 0xFFFFFFFF, -25201 & 0xFFFFFFFF
SIZES = {1: 16, 2: 16, 3: 32, 4: 16, 5: 4}                 # point, size, rect, range, error


def _R(L) -> Runtime:
    return L.m.objc


@libc("AXUIElementCreateApplication", "AXUIElementCreateSystemWide")
def _element(L):
    R = _R(L)
    obj = R.alloc(R.host("__AXUIElement"))
    R.state[("ax-pid", obj)] = L.arg(0) & 0xFFFFFFFF if L.stub_kind.endswith("Application") else 0
    L.ret(obj)


@libc("AXUIElementGetPid")
def _pid(L):
    import struct

    pid = _R(L).state.get(("ax-pid", L.arg(0)), 0)
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<I", pid))
    L.ret(0)


@libc("AXUIElementCopyAttributeNames", "AXUIElementCopyAttributeValue", "AXUIElementCopyAttributeValues",
      "AXUIElementGetAttributeValueCount", "AXUIElementSetAttributeValue", "AXUIElementIsAttributeSettable",
      "AXUIElementCopyMultipleAttributeValues", "AXUIElementCopyParameterizedAttributeNames",
      "AXUIElementCopyParameterizedAttributeValue", "AXUIElementCopyActionNames", "AXUIElementCopyActionDescription",
      "AXUIElementPerformAction", "AXUIElementCopyElementAtPosition", "AXUIElementPostKeyboardEvent",
      "AXObserverCreate", "AXObserverCreateWithInfoCallback", "AXObserverAddNotification", "AXObserverRemoveNotification",
      "AXMakeProcessTrusted")
def _disabled(L):
    L.ret(API_DISABLED)


@libc("AXUIElementSetMessagingTimeout")
def _timeout(L):
    L.ret(0)


@libc("AXObserverGetRunLoopSource")
def _source(L):
    L.ret(0)


@libc("AXUIElementGetTypeID", "AXValueGetTypeID", "AXObserverGetTypeID")
def _type_id(L):
    L.ret({"AXUIElementGetTypeID": 0xA11, "AXValueGetTypeID": 0xA12}.get(L.stub_kind, 0xA13))


@libc("AXValueCreate")
def _value_create(L):
    R, kind = _R(L), L.arg(0) & 0xFFFFFFFF
    if kind not in SIZES or not L.arg(1):
        return L.ret(0)
    obj = R.alloc(R.host("__AXValue"))
    R.state[("ax-value", obj)] = (kind, bytes(L.m.read(L.arg(1), SIZES[kind])))
    L.ret(obj)


@libc("AXValueGetType")
def _value_type(L):
    L.ret(_R(L).state.get(("ax-value", L.arg(0)), (0, b""))[0])


@libc("AXValueGetValue")
def _value_get(L):
    kind, raw = _R(L).state.get(("ax-value", L.arg(0)), (0, b""))
    ok = kind != 0 and kind == L.arg(1) & 0xFFFFFFFF and L.arg(2) != 0
    if ok:
        L.m.write(L.arg(2), raw)
    L.ret(int(ok))

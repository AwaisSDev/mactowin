"""Carbon events: handlers installed on a target, events with their parameters, and the keys a program is told
of whatever program is in front (hot keys). Those are what Mac programs still use this old interface for."""

from __future__ import annotations

import struct
import time
from typing import Dict, List, Optional, Tuple

from .libsystem import libc

NO_ERR, NOT_HANDLED, PARAM_ERR = 0, -9874, -50
ALREADY_THERE, NO_SUCH_KEY, NO_PARAMETER, WRONG_TYPE = -9878, -9879, -9870, -9871
KEYBOARD = int.from_bytes(b"keyb", "big")
PRESSED, RELEASED = 5, 6
DIRECT, HOT_KEY_ID = int.from_bytes(b"----", "big"), int.from_bytes(b"hkid", "big")
WILD = int.from_bytes(b"****", "big")
COMMAND, SHIFT, OPTION, CONTROL = 0x100, 0x200, 0x800, 0x1000


class Event:
    def __init__(self, cls: int, kind: int):
        self.cls, self.kind, self.time, self.held = cls, kind, time.monotonic(), 1
        self.parameters: Dict[int, Tuple[int, bytes]] = {}           # name -> (type, value)


class Handler:
    def __init__(self, ref: int, target: int, fn: int, types: List[Tuple[int, int]], data: int):
        self.ref, self.target, self.fn, self.types, self.data = ref, target, fn, types, data


class HotKey:
    def __init__(self, ref: int, code: int, modifiers: int, ident: bytes, target: int):
        self.ref, self.code, self.modifiers, self.ident, self.target = ref, code, modifiers, ident, target


class Carbon:
    def __init__(self):
        self.handlers: List[Handler] = []                 # the newest is asked first
        self.events: Dict[int, Event] = {}
        self.hot_keys: Dict[int, HotKey] = {}
        self.chain: List[Tuple[int, List[Handler]]] = []  # events being handled, and who is asked next
        self.current = 0


def carbon(m) -> Carbon:
    c = m.__dict__.get("carbon")
    if c is None:
        c = m.carbon = Carbon()
    return c


def _err(L, code: int) -> None:
    L.ret(code & 0xFFFFFFFF)


def _u32(L, at: int) -> int:
    return struct.unpack("<I", L.m.read(at, 4))[0]


# ======================================================================= targets and handlers

TARGETS = {"GetApplicationEventTarget": 0x1000, "GetEventDispatcherTarget": 0x1001, "GetEventMonitorTarget": 0x1002,
           "GetUserFocusEventTarget": 0x1003}


@libc(*TARGETS)
def _target(L):
    L.ret(TARGETS[L.stub_kind])


@libc("InstallEventHandler")
def _install(L):
    # (target, handler, how many, {class, kind} *, data, *ref)
    n, at = L.arg(2) & 0xFFFFFFFF, L.arg(3)
    types = [struct.unpack("<II", L.m.read(at + 8 * i, 8)) for i in range(min(n, 1024))]
    ref = L.m.alloc_data(16)
    carbon(L.m).handlers.insert(0, Handler(ref, L.arg(0), L.arg(1), types, L.arg(4)))
    if L.arg(5):
        L.m.put_u64(L.arg(5), ref)
    _err(L, NO_ERR)


@libc("RemoveEventHandler")
def _remove(L):
    c = carbon(L.m)
    c.handlers = [h for h in c.handlers if h.ref != L.arg(0)]
    _err(L, NO_ERR)


@libc("AddEventTypesToHandler", "RemoveEventTypesFromHandler")
def _types(L):
    h = next((h for h in carbon(L.m).handlers if h.ref == L.arg(0)), None)
    if h is None:
        return _err(L, PARAM_ERR)
    types = [struct.unpack("<II", L.m.read(L.arg(2) + 8 * i, 8)) for i in range(min(L.arg(1), 1024))]
    h.types = h.types + types if L.stub_kind.startswith("Add") else [t for t in h.types if t not in types]
    _err(L, NO_ERR)


def send(m, ref: int, target: int) -> int:
    """Hand an event to the handlers of a target, the newest first, until one takes it."""
    c = carbon(m)
    e = c.events[ref]
    asked = [h for h in c.handlers if (e.cls, e.kind) in h.types and h.target in (target, TARGETS["GetEventDispatcherTarget"])]
    return _next(m, ref, asked)


def _next(m, ref: int, asked: List[Handler]) -> int:
    c = carbon(m)
    for i, h in enumerate(asked):
        c.chain.append((ref, asked[i + 1:]))
        before, c.current = c.current, ref
        try:
            code = m.call(h.fn, h.ref, ref, h.data) & 0xFFFFFFFF
        finally:
            c.chain.pop()
            c.current = before
        if code != NOT_HANDLED & 0xFFFFFFFF:
            return code
    return NOT_HANDLED & 0xFFFFFFFF


@libc("CallNextEventHandler")
def _call_next(L):
    asked = next((rest for ref, rest in reversed(carbon(L.m).chain) if ref == L.arg(1)), [])
    L.ret(_next(L.m, L.arg(1), asked))


@libc("SendEventToEventTarget", "SendEventToEventTargetWithOptions")
def _send(L):
    if L.arg(0) not in carbon(L.m).events:
        return _err(L, PARAM_ERR)
    L.ret(send(L.m, L.arg(0), L.arg(1)))


# ======================================================================= events

def new_event(m, cls: int, kind: int) -> int:
    ref = m.libc.malloc_(16)
    carbon(m).events[ref] = Event(cls, kind)
    return ref


def _event(L) -> Optional[Event]:
    return carbon(L.m).events.get(L.arg(0))


@libc("CreateEvent")
def _create(L):
    # (allocator, class, kind, when d0, attributes, *event)
    ref = new_event(L.m, L.arg(1) & 0xFFFFFFFF, L.arg(2) & 0xFFFFFFFF)
    L.m.put_u64(L.arg(4), ref)
    _err(L, NO_ERR)


@libc("RetainEvent", "ReleaseEvent")
def _hold(L):
    e, ref = _event(L), L.arg(0)
    if e is not None:
        e.held += 1 if L.stub_kind == "RetainEvent" else -1
        if e.held <= 0:
            del carbon(L.m).events[ref]
            L.m.libc.free_(ref)
    L.ret(ref if L.stub_kind == "RetainEvent" else 0)


@libc("GetEventClass", "GetEventKind", "GetEventRetainCount")
def _facts(L):
    e = _event(L)
    L.ret(0 if e is None else {"GetEventClass": e.cls, "GetEventKind": e.kind}.get(L.stub_kind, e.held))


@libc("GetEventTime")
def _time(L):
    e = _event(L)
    L.m.set_d(0, e.time if e is not None else 0.0)


@libc("GetCurrentEvent")
def _current(L):
    L.ret(carbon(L.m).current)


@libc("GetCurrentEventTime")
def _now(L):
    L.m.set_d(0, time.monotonic())


@libc("SetEventParameter")
def _set_parameter(L):
    # (event, name, type, size, value)
    e = _event(L)
    if e is None:
        return _err(L, PARAM_ERR)
    e.parameters[L.arg(1) & 0xFFFFFFFF] = (L.arg(2) & 0xFFFFFFFF, bytes(L.m.read(L.arg(4), L.arg(3))) if L.arg(3) else b"")
    _err(L, NO_ERR)


@libc("GetEventParameter")
def _get_parameter(L):
    # (event, name, wanted type, *type, room, *size, value)
    e = _event(L)
    found = e.parameters.get(L.arg(1) & 0xFFFFFFFF) if e is not None else None
    if found is None:
        return _err(L, NO_PARAMETER)
    kind, value = found
    if L.arg(2) & 0xFFFFFFFF not in (kind, WILD):
        return _err(L, WRONG_TYPE)
    if L.arg(3):
        L.m.write(L.arg(3), struct.pack("<I", kind))
    if L.arg(5):
        L.m.put_u64(L.arg(5), len(value))
    if L.arg(6) and L.arg(4):
        L.m.write(L.arg(6), value[:L.arg(4)])
    _err(L, NO_ERR)


# ======================================================================= hot keys

def _backend(m):
    from .appkit import gui

    return gui(m.objc)


@libc("RegisterEventHotKey")
def _register(L):
    # (key code, modifiers, {signature, number} in one register, target, options, *ref)
    c, code, modifiers = carbon(L.m), L.arg(0) & 0xFFFFFFFF, L.arg(1) & 0xFFFF
    if any(k.code == code and k.modifiers == modifiers for k in c.hot_keys.values()):
        return _err(L, ALREADY_THERE)
    ref = L.m.alloc_data(16)
    key = HotKey(ref, code, modifiers, struct.pack("<Q", L.arg(2)), L.arg(3))
    out = L.arg(5)
    if not _backend(L.m).listen_for_key(ref, code, modifiers, lambda up=False: hot_key_used(L.m, ref, up)):
        return _err(L, ALREADY_THERE)                     # another program of the computer has it
    c.hot_keys[ref] = key
    if out:
        L.m.put_u64(out, ref)
    _err(L, NO_ERR)


@libc("UnregisterEventHotKey")
def _unregister(L):
    if carbon(L.m).hot_keys.pop(L.arg(0), None) is None:
        return _err(L, NO_SUCH_KEY)
    _backend(L.m).stop_listening(L.arg(0))
    _err(L, NO_ERR)


def hot_key_used(m, ref: int, up: bool = False) -> None:
    key = carbon(m).hot_keys.get(ref)
    if key is None:
        return
    event = new_event(m, KEYBOARD, RELEASED if up else PRESSED)
    carbon(m).events[event].parameters[DIRECT] = (HOT_KEY_ID, key.ident)
    send(m, event, key.target)
    e = carbon(m).events.get(event)
    if e is not None:                                     # (unless the program keeps it)
        e.held -= 1
        if e.held <= 0:
            del carbon(m).events[event]
            m.libc.free_(event)


# ======================================================================= the keyboard now

@libc("GetCurrentEventKeyModifiers", "GetCurrentKeyModifiers")
def _modifiers(L):
    from .appkit_events import events

    flags = events(L.m.objc).flags
    L.ret(sum(old for bit, old in ((1 << 20, COMMAND), (1 << 17, SHIFT), (1 << 19, OPTION), (1 << 18, CONTROL), (1 << 16, 0x400))
              if flags & bit))

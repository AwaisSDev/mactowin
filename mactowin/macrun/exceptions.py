"""Exceptions that cross mactowin's own frames, and Objective-C's @throw/@catch/@finally.

Programs carry the same unwind tables on macOS and here, so exceptions are unwound by the emulated libunwind and
libc++abi: an Objective-C exception is a C++ one whose type_info compares Objective-C classes. What needs help is
a stack that is part program, part Python: a program's @try around a Foundation call that calls the program back,
which throws. There

- the address Python's calls return to has an unwind table entry of its own, whose handler (`_boundary`) takes any
  exception. The program's frames up to there are unwound with their cleanups, then `Thrown` is raised in Python;
- a host function that ends with `Thrown` (raised by the program below it, or by the function itself: an index out
  of bounds) throws in the program again, at the call it was made from (`throw_in_program`).

A program without any handler (nothing refers to a personality function) has no unwinder loaded; `Thrown` then just
ends the Python calls one by one."""

from __future__ import annotations

import struct
import sys
from typing import Dict, Optional

from . import runtime as _rt
from .foundation import new_array, new_number, new_string, ns_format, py_str
from .foundation_collections import _new
from .libsystem import libc
from .objc import Runtime, classmethod_, data_provider, method
from .runtime import Thrown

_TABLES = _rt.STUB_BASE + _rt.STUB_SIZE - 0x1000        # unwind tables and a little code, after all the stubs
_CODE = _TABLES + 0x400
_CELLS = _TABLES + 0x800
_CXX_CLASS = b"++CGNLC"                                   # libc++abi's exception class, as stored
_UNWIND_HEADER = 32                                       # sizeof(_Unwind_Exception): the thrown object follows it
_CXX_HEADER = 128                                         # sizeof(__cxa_exception), which ends with that


# ======================================================================= the machine's side

def install(m) -> None:
    """Once everything is linked: tables for the boundary, and Objective-C's terminate handler."""
    if not has_unwinder(m) or m.objc.data_cells.get("unwind_tables"):
        return
    m.objc.data_cells["unwind_tables"] = _TABLES
    # rethrow(ue): raise it from the caller's frame; if nothing takes it, terminate as __cxa_throw does
    # (the frame pointer sits right under the caller's stack: the unwinder takes x29 + 16 for its sp)
    e = m.exported
    calls = [struct.pack("<Q", e[n]) for n in ("__Unwind_RaiseException", "___cxa_begin_catch", "__ZSt9terminatev")]
    if m.ARCH == "x86_64":                                # push rbp; mov rbp,rsp; push rdi twice; then each: mov rax,...; call rax
        code = b"\x55\x48\x89\xE5\x57\x57" + b"\x48\xB8" + calls[0] + b"\xFF\xD0" + b"\x5F\x5F" + b"".join(
            b"\x48\xB8" + c + b"\xFF\xD0" for c in calls[1:]) + b"\x0F\x0B"
        frame = 0x01000000                                # UNWIND_X86_64_MODE_RBP_FRAME
        m.write(_CODE, code)
    else:
        code = struct.pack("<12I", 0xA9BF7BFD, 0x910003FD, 0xF81F0FE0,         # stp x29,x30; mov x29,sp; push x0
                           0x58000000 | (9 << 5) | 16, 0xD63F0200, 0xF94003E0, # ldr x16,=raise; blr x16; ldr x0
                           0x58000000 | (8 << 5) | 16, 0xD63F0200,             # ldr x16,=begin_catch; blr x16
                           0x58000000 | (8 << 5) | 16, 0xD63F0200,             # ldr x16,=terminate; blr x16
                           0xD4200020, 0xD503201F)                             # brk #1; nop
        frame = 0x04000000                                # UNWIND_ARM64_MODE_FRAME
        m.write(_CODE, code + b"".join(calls))
    m.put_u64(_CELLS, m.stub_for("_mactowin_boundary"))
    base = _rt.STUB_BASE
    entries = [(0, frame | 1 << 28), (_CODE - base, frame), (_CODE - base + len(code), 0)]
    page = struct.pack("<IHH", 2, 8, len(entries)) + b"".join(struct.pack("<II", *en) for en in entries)
    personality, index = 28, 32
    second = index + 24
    header = struct.pack("<7I", 1, personality, 0, personality, 1, index, 2)
    lsda = second + len(page)
    table = header + struct.pack("<I", _CELLS - base) + \
        struct.pack("<3I", 0, second, lsda) + struct.pack("<3I", _rt.STUB_SIZE, 0, lsda) + page
    m.write(_TABLES, table)
    m.objc.data_cells["unwind_size"], m.objc.data_cells["unwind_code"] = len(table), len(code)
    old = m.call(e["__ZSt13set_terminatePFvvE"], m.stub_for("_mactowin_terminate"))
    m.objc.data_cells["old_terminate"] = old


def has_unwinder(m) -> bool:
    return "___cxa_throw" in m.exported and "__Unwind_RaiseException" in m.exported


def needs_unwinder(images) -> bool:
    return any(i.symbol in ("___objc_personality_v0", "___gxx_personality_v0") for img in images for i in img.imports)


def unwind_section(m, addr: int) -> Optional[bytes]:
    """The dyld_unwind_sections for an address in the boundary or in rethrow, if it is one."""
    if not m.objc.data_cells.get("unwind_tables"):
        return None
    at_boundary = m.call_depth > 0 and m.boundary_fp and addr in (m.return_trap - 1, m.return_trap)
    if not at_boundary and not _CODE <= addr < _CODE + m.objc.data_cells["unwind_code"]:
        return None
    return struct.pack("<QQQQQ", _rt.STUB_BASE, 0, 0, _TABLES, m.objc.data_cells["unwind_size"])


@libc("mactowin_boundary")
def _boundary(L):
    """The personality of the address Python's calls return to: (version, actions, class, exception, context)."""
    m, actions, ue, context = L.m, L.arg(1), L.arg(3), L.arg(4)
    if actions & 8:                                       # _UA_FORCE_UNWIND: nobody may stop it
        return L.ret(8)
    if actions & 1:                                       # _UA_SEARCH_PHASE
        return L.ret(6)                                   # _URC_HANDLER_FOUND
    m.call(m.exported["__Unwind_SetGR"], context, 5 if m.ARCH == "x86_64" else 0, ue)       # (the first argument)
    m.call(m.exported["__Unwind_SetIP"], context, m.stub_for("_mactowin_caught"))
    L.ret(7)                                              # _URC_INSTALL_CONTEXT


@libc("mactowin_caught")
def _caught(L):
    """Where the unwinder lands: every frame of the program's above Python is gone. Tell _run_until_return."""
    ue = L.arg(0)
    L.m.unwound = Thrown(_thrown_object(L.m, ue), ue)
    L.m.uc.emu_stop()


def _thrown_object(m, ue: int) -> int:
    """The Objective-C object an _Unwind_Exception carries, or 0 (a C++ exception, a Rust panic)."""
    if m.read(ue + 1, 7) != _CXX_CLASS:
        return 0
    body = ue + _UNWIND_HEADER
    if m.read(ue, 1) == b"\1":                             # std::rethrow_exception's: it refers to the real one
        body = m.u64(body - _CXX_HEADER + 8)
    return thrown_object(m, body)


def thrown_object(m, body: int) -> int:
    """The Objective-C object in what __cxa_allocate_exception gave throw_in_program; 0 for C++'s own."""
    return m.u64(body) if m.u64(body - _CXX_HEADER + 16) == body + 8 else 0      # (its type_info follows it)


def throw_in_program(m, t: Thrown) -> int:
    """Registers for throwing t at the call the current host function was made from; returns where to jump."""
    if t.unwind:
        m.set_arguments(t.unwind)
        return _CODE
    body = m.call(m.exported["___cxa_allocate_exception"], 32)
    R = m.objc
    cls = R.class_of(t.obj) if t.obj else None
    _type_info(R, body + 8, cls.addr if cls else 0, cls.name if cls else "nil")
    m.put_u64(body, t.obj)
    m.set_arguments(body, body + 8, 0)
    return m.exported["___cxa_throw"]


# ======================================================================= Objective-C's type_infos

def _vtable(R: Runtime) -> int:
    """The vtable of Objective-C's type_infos, laid out as libc++abi's __shim_type_info: two destructors, two
    unused entries, can_catch. (Followed by room: libc++abi's own classes have more entries.)"""
    m = R.m
    at = R.data_cells.get("ehtype_vtable")
    if not at:
        at = R.data_cells["ehtype_vtable"] = m.alloc_data(16 * 8)
        nothing, can_catch = m.stub_for("_mactowin_ehtype_noop"), m.stub_for("_mactowin_can_catch")
        for i in range(2, 16):
            m.put_u64(at + 8 * i, can_catch if i == 6 else nothing)
        real = m.exported.get("__ZTISt9type_info")            # what dynamic_cast sees: "not one of C++'s"
        m.put_u64(at + 8, real or 0)
    return at


def _type_info(R: Runtime, at: int, cls: int, name: str) -> int:
    names: Dict[str, int] = R.data_cells.setdefault("ehtype_names", {})
    if name not in names:
        names[name] = R.m._push_string(name)
    for i, v in enumerate((_vtable(R) + 16, names[name], cls)):
        R.m.put_u64(at + 8 * i, v)
    return at


@libc("mactowin_ehtype_noop")
def _ehtype_noop(L):
    L.ret(0)


@libc("mactowin_can_catch")
def _can_catch(L):
    """catch_type->can_catch(thrown_type, adjusted): does this @catch clause take what was thrown?"""
    m = L.m
    R = m.objc
    catch, thrown, adjusted = L.arg(0), L.arg(1), L.arg(2)
    if m.u64(thrown) != _vtable(R) + 16:
        return L.ret(0)                                   # a C++ exception is no id
    want = m.u64(catch + 16)
    k = R.by_addr.get(m.u64(thrown + 16))
    while want and k is not None and k.addr != want:
        k = k.superclass
    if want and k is None:
        return L.ret(0)
    m.put_u64(adjusted, m.u64(m.u64(adjusted)))           # the handler gets the object, not a pointer to it
    L.ret(1)


@data_provider("_objc_ehtype_vtable")
def _ehtype_vtable_symbol(R):
    return _vtable(R)


def ehtype(R: Runtime, name: str) -> int:
    """OBJC_EHTYPE_$_Class (or OBJC_EHTYPE_id, for "id")."""
    cells = R.data_cells.setdefault("ehtypes", {})
    if name not in cells:
        cells[name] = _type_info(R, R.m.alloc_data(24), 0 if name == "id" else R.host(name).addr, name)
    return cells[name]


@data_provider("_OBJC_EHTYPE_id")
def _ehtype_id(R):
    return ehtype(R, "id")


@data_provider("_OBJC_EHTYPE_$_NSException")
def _ehtype_exception(R):
    return ehtype(R, "NSException")


# ======================================================================= the runtime's functions

@libc("objc_exception_throw")
def _throw(L):
    raise Thrown(L.arg(0))


# compiled code calls these around handlers; with the unwinder loaded they are libc++abi's own
ALIASES = {"_objc_begin_catch": "___cxa_begin_catch", "_objc_end_catch": "___cxa_end_catch",
           "_objc_exception_rethrow": "___cxa_rethrow", "_objc_terminate": "__ZSt9terminatev",
           "___objc_personality_v0": "___gxx_personality_v0"}


@libc("objc_setUncaughtExceptionHandler", "NSSetUncaughtExceptionHandler")
def _set_uncaught(L):
    cells = L.m.objc.data_cells
    old, cells["uncaught"] = cells.get("uncaught", 0), L.arg(0)
    L.ret(old)


@libc("NSGetUncaughtExceptionHandler")
def _get_uncaught(L):
    L.ret(L.m.objc.data_cells.get("uncaught", 0))


@libc("mactowin_terminate")
def _terminate(L):
    """std::terminate's handler while Objective-C is around: say what an uncaught NSException was."""
    m = L.m
    body = m.call(m.exported["___cxa_current_primary_exception"])
    if body and thrown_object(m, body):
        uncaught(m, m.u64(body))
    m.redirect_pc = m.objc.data_cells["old_terminate"]


def describe(R: Runtime, obj: int) -> str:
    """'Name', reason: 'text' as macOS puts it."""
    def text(o):
        return py_str(R, o) if o else ""

    try:
        if obj and R.is_kind(obj, "NSException"):
            return f"'{text(R.send(obj, 'name'))}', reason: '{text(R.send(obj, 'reason'))}'"
        return f"of class '{R.class_of(obj).name}'" if obj else "'nil'"
    except Thrown:
        return "(an exception that throws when asked about itself)"


def uncaught(m, obj: int) -> None:
    R = m.objc
    handler, R.data_cells["uncaught"] = R.data_cells.get("uncaught", 0), 0
    if handler:
        try:
            m.call(handler, obj)
        except Thrown:
            pass
    m.libc.flush_all()
    m.libc.err.write(f"*** Terminating app due to uncaught exception {describe(R, obj)}\n".encode())
    m.libc.flush_all()
    raise _rt.GuestExit(134)


def end(m, t: Thrown) -> None:
    """t reached a place nothing can catch it: the outermost Python frame, a thread's start."""
    if t.obj or not t.unwind:
        uncaught(m, t.obj)
    m.call(m.exported["___cxa_begin_catch"], t.unwind)
    m.call(m.exported["__ZSt9terminatev"])


def guarded(R: Runtime, fn) -> None:
    """Run one event's or timer's work the way -[NSApplication run] does: an exception nobody caught is
    reported, and the app goes on with the next event."""
    from .appkit import app_state

    try:
        fn()
    except Thrown as t:
        st = app_state(R)
        if not st.running or st.terminating:
            raise
        if not t.obj:
            return end(R.m, t)
        try:
            R.send(st.app, "reportException:", t.obj)
        except Thrown:
            pass


@_new("NSApplication", "reportException:")
def _report(R, obj, sel):
    R.m.libc.flush_all()
    sys.stderr.write(f"An uncaught exception was raised: {describe(R, R.x(2))}\n")


# ======================================================================= NSException

class ExceptionState:
    def __init__(self, name: int = 0, reason: int = 0, info: int = 0):
        self.name, self.reason, self.info = name, reason, info
        self.frames = []                                  # where it was raised


def _exc(R, obj) -> ExceptionState:
    st = R.state.get(obj)
    if not isinstance(st, ExceptionState):
        st = R.state[obj] = ExceptionState()
    return st


def new_exception(R: Runtime, name: str, reason: str) -> int:
    obj = R.alloc(R.host("NSException"))
    R.state[obj] = ExceptionState(new_string(R, name), new_string(R, reason))
    return obj


def throw(R: Runtime, name: str, reason: str) -> None:
    """Raise an NSException from host code."""
    exc = new_exception(R, name, reason)
    _exc(R, exc).frames = R.m.backtrace()
    raise Thrown(exc)


@classmethod_("NSException", "exceptionWithName:reason:userInfo:")
def _exc_make(R, cls, sel):
    obj = R.send(R.send(cls, "alloc"), "initWithName:reason:userInfo:", R.x(2), R.x(3), R.x(4))
    R.ret(obj)


@method("NSException", "initWithName:reason:userInfo:")
def _exc_init(R, obj, sel):
    R.state[obj] = ExceptionState(R.x(2), R.x(3), R.x(4))
    R.ret(obj)


@classmethod_("NSException", "raise:format:", "raise:format:arguments:")
def _exc_raise(R, cls, sel):
    text = ns_format(R, py_str(R, R.x(3)), R.x(4) if sel.endswith("arguments:") else R.m.sp)
    R.send(R.send(cls, "exceptionWithName:reason:userInfo:", R.x(2), new_string(R, text), 0), "raise")


@method("NSException", "raise")
def _exc_raise_obj(R, obj, sel):
    _exc(R, obj).frames = R.m.backtrace()
    raise Thrown(obj)


@method("NSException", "name")
def _exc_name(R, obj, sel):
    R.ret(_exc(R, obj).name)


@method("NSException", "reason")
def _exc_reason(R, obj, sel):
    R.ret(_exc(R, obj).reason)


@method("NSException", "userInfo")
def _exc_info(R, obj, sel):
    R.ret(_exc(R, obj).info)


@method("NSException", "description")
def _exc_description(R, obj, sel):
    R.ret(R.send(obj, "reason") or R.send(obj, "name"))


@method("NSException", "copyWithZone:")
def _exc_copy(R, obj, sel):
    R.ret(obj)


@method("NSException", "isEqual:")
def _exc_equal(R, obj, sel):
    a, other = _exc(R, obj), R.x(2)
    if not other or not R.is_kind(other, "NSException"):
        return R.ret(0)
    b = _exc(R, other)
    R.ret(1 if other == obj or all(x == y or (x and y and R.send(x, "isEqual:", y))
                                   for x, y in ((a.name, b.name), (a.reason, b.reason), (a.info, b.info))) else 0)


@method("NSException", "callStackSymbols", "callStackReturnAddresses")
def _exc_stack(R, obj, sel):
    frames = _exc(R, obj).frames
    R.ret(new_array(R, [new_string(R, f"{i:<4}{f}") for i, f in enumerate(frames)] if sel.endswith("Symbols") else
                    [new_number(R, 0, "Q") for _ in frames]))

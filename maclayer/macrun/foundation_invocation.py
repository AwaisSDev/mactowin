"""NSMethodSignature, NSInvocation and message forwarding.

An invocation holds a call's arguments as bytes, by the C types of the method's signature; `capture`
reads them from the registers and stack of a message in progress, `invoke` puts them back and sends it.
A message nobody implements goes to -forwardInvocation: when the program's class has one (NSProxy
subclasses, delegates' multiplexers), and to the recorder of NSUndoManager's prepareWithInvocationTarget:.
"""

from __future__ import annotations

import struct
from typing import List, Tuple

from .foundation import new_string
from .foundation_collections import _cls_new, _new, _raise
from .foundation_extras import _HOST_TYPES, split_types
from .objc import Runtime, host_class, message_fallback

for _n, _s in (("NSMethodSignature", "NSObject"), ("NSInvocation", "NSObject")):
    host_class(_n, _s)
for _n in ("NSProxy", "_NSUndoRecorder"):       # root classes: an instance is at least its isa
    host_class(_n, None, 8)

_SIZES = {"c": 1, "C": 1, "B": 1, "s": 2, "S": 2, "i": 4, "I": 4, "f": 4, "v": 0}


# ======================================================================= C types

def flatten(t: str) -> List[str]:
    """The scalar members of a type: "{CGRect={CGPoint=dd}{CGSize=dd}}" -> ["d", "d", "d", "d"]."""
    t = t.lstrip("rnNoORVA")
    if t[:1] == "{":
        inner = t[1:-1].partition("=")[2]
        return [m for part in split_types(inner) for m in flatten(part)]
    if t[:1] == "[":
        n = t[1:-1][:len(t[1:-1]) - len(t[1:-1].lstrip("0123456789"))]
        return flatten(t[1 + len(n):-1]) * int(n or 0)
    if t[:1] == "(":
        parts = [flatten(p) for p in split_types(t[1:-1].partition("=")[2])]
        return max(parts, key=lambda p: sum(_SIZES.get(x, 8) for x in p), default=[])
    return [t[:1]]


def type_size(t: str) -> int:
    at = align = 0
    for m in flatten(t):
        n = _SIZES.get(m, 8)
        if n:
            at = (at + n - 1) // n * n + n
            align = max(align, n)
    return (at + align - 1) // align * align if align else 0


def _floats(t: str) -> int:
    """How many float registers a value takes (0: it goes in integer registers or memory)."""
    m = flatten(t)
    return len(m) if m and len(m) <= 4 and m[0] in "df" and set(m) == {m[0]} else 0


class Call:
    """Assigns arguments to registers and stack, as arm64 macOS does."""

    def __init__(self, sp: int):
        self.x, self.v, self.stack = 0, 0, sp

    def place(self, t: str) -> List[Tuple[str, int, int]]:
        """Where a value of type t is: ("v" | "x" | "at" | "ref", register or address, size) pieces."""
        size, n = type_size(t), _floats(t)
        if n:
            each = size // n
            if self.v + n <= 8:
                self.v += n
                return [("v", self.v - n + i, each) for i in range(n)]
            self.v = 8
        elif size > 16:                              # a large struct is passed by reference
            where = self.place("^")[0]
            return [("ref", where[1], size) if where[0] == "x" else ("refat", where[1], size)]
        else:
            words = max(1, (size + 7) // 8)
            if self.x + words <= 8:
                self.x += words
                return [("x", self.x - words + i, min(8, size - 8 * i)) for i in range(words)]
            self.x = 8
        align = min(8, size) or 1
        self.stack = (self.stack + align - 1) // align * align
        self.stack += size
        return [("at", self.stack - size, size)]


class Signature:
    def __init__(self, types: str):
        self.types = types
        parts = split_types(types)
        self.ret, self.args = (parts[0] if parts else "v"), parts[1:]


def new_signature(R: Runtime, types: str) -> int:
    known = R.data_cells.setdefault("signatures", {})
    if types not in known:
        obj = R.alloc(R.host("NSMethodSignature"))
        R.state[obj] = Signature(types)
        known[types] = obj
    return known[types]


def _guess(sel: str) -> str:
    """Types for one of maclayer's own methods (which carry none): objects, unless the name says more."""
    ret = "v" if sel.startswith("set") and sel.endswith(":") else _HOST_TYPES.get(sel, "@")
    if sel.startswith(("is", "has", "can", "should")) and sel[2:3].isupper():
        ret = "B"
    args = ""
    if sel.startswith("set") and sel.count(":") == 1:
        args = _HOST_TYPES.get(sel[3:4].lower() + sel[4:-1], "@")
    return f"{ret}@:" + (args or "@" * sel.count(":"))


def signature_for(R: Runtime, c, sel: str) -> int:
    if R.lookup(c, sel) is None:
        return 0
    return new_signature(R, R.method_types(c, sel) or _guess(sel))


@_cls_new("NSMethodSignature", "signatureWithObjCTypes:")
def _sig_new(R, cls, sel):
    R.ret(new_signature(R, R.m.cstr(R.x(2)).decode("latin-1")))


@_new("NSMethodSignature", "numberOfArguments")
def _sig_count(R, obj, sel):
    R.ret(len(R.state[obj].args))


@_new("NSMethodSignature", "getArgumentTypeAtIndex:")
def _sig_arg(R, obj, sel):
    args = R.state[obj].args
    if R.x(2) >= len(args):
        return _raise(R, "NSInvalidArgumentException",
                      f"*** -[NSMethodSignature getArgumentTypeAtIndex:]: index ({R.x(2)}) out of bounds [0, {len(args) - 1}]")
    R.ret(R._cstr(args[R.x(2)]))


@_new("NSMethodSignature", "methodReturnType")
def _sig_ret(R, obj, sel):
    R.ret(R._cstr(R.state[obj].ret))


@_new("NSMethodSignature", "methodReturnLength", "frameLength")
def _sig_len(R, obj, sel):
    R.ret(type_size(R.state[obj].ret) if sel == "methodReturnLength" else 224)


@_new("NSMethodSignature", "isOneway")
def _sig_oneway(R, obj, sel):
    R.ret(1 if R.state[obj].types.startswith("V") else 0)


@_new("NSObject", "methodSignatureForSelector:")
def _obj_signature(R, obj, sel):
    R.ret(signature_for(R, R.class_of(obj), R.sel_name(R.x(2))) if R.x(2) else 0)


@_cls_new("NSObject", "instanceMethodSignatureForSelector:")
def _cls_signature(R, cls, sel):
    R.ret(signature_for(R, R.by_addr[cls], R.sel_name(R.x(2))) if R.x(2) else 0)


# ======================================================================= NSInvocation

class Invocation:
    def __init__(self, sig_obj: int, sig: Signature):
        self.sig_obj, self.sig = sig_obj, sig
        self.args = [bytes(type_size(t)) for t in sig.args]
        self.result = bytes(type_size(sig.ret))
        self.retained = False


def new_invocation(R: Runtime, sig_obj: int) -> int:
    obj = R.alloc(R.host("NSInvocation"))
    R.state[obj] = Invocation(sig_obj, R.state[sig_obj])
    return obj


def _raw_v(R: Runtime, i: int, size: int) -> bytes:
    return struct.pack("<d", R.m.d(i))[:size]


def capture(R: Runtime, inv: Invocation) -> None:
    """Read the message being sent (registers and stack) into inv."""
    if R.m.ARCH == "x86_64":
        from .x86_64 import plan

        inv.args = R.m.capture_message(plan(inv.sig.types))
        return
    call = Call(R.m.sp)
    for i, t in enumerate(inv.sig.args):
        out = b""
        for kind, where, size in call.place(t):
            if kind == "v":
                out += _raw_v(R, where, size)
            elif kind == "x":
                out += struct.pack("<Q", R.x(where))[:size]
            elif kind == "at":
                out += R.m.read(where, size) if size else b""
            else:
                out += R.m.read(R.x(where) if kind == "ref" else R.m.u64(where), size)
        inv.args[i] = out


def invoke(R: Runtime, inv: Invocation) -> None:
    """Send the message; the result is kept in inv."""
    m = R.m
    if m.ARCH == "x86_64":
        from .x86_64 import plan

        inv.result = m.send_message(plan(inv.sig.types), inv.args)
        return
    call = Call(0)
    placed = [(call.place(t), v) for t, v in zip(inv.sig.args, inv.args)]
    sp = m.sp
    room = (call.stack + sum(len(v) + 15 for p, v in placed if p and p[0][0].startswith("ref")) + 31) & ~15
    base = (sp - room - 64) & ~15 if room else sp
    xs, ref_at = [0] * 9, base + call.stack + 15 & ~15
    for pieces, value in placed:
        at = 0
        for kind, where, size in pieces:
            piece = value[at:at + size]
            at += size
            if kind == "v":
                m.set_d(where, struct.unpack("<d", piece.ljust(8, b"\0"))[0])
            elif kind == "x":
                xs[where] = int.from_bytes(piece, "little")
            elif kind == "at" and size:
                m.write(base + where, piece)
            elif kind.startswith("ref"):
                m.write(ref_at, piece)
                if kind == "ref":
                    xs[where] = ref_at
                else:
                    m.put_u64(base + where, ref_at)
                ref_at += (size + 15) & ~15
    size, n = type_size(inv.sig.ret), _floats(inv.sig.ret)
    memory = size > 16 and not n
    if memory:
        xs[8] = R.m.libc.malloc_(size)               # a large result is written where x8 says
    m.sp = base
    try:
        x0 = m.call(m.stub_for("_objc_msgSend"), *xs)
        if memory:
            inv.result = m.read(xs[8], size)
        elif n:
            inv.result = b"".join(_raw_v(R, i, size // n) for i in range(n))
        else:
            inv.result = struct.pack("<QQ", x0, m.second_result)[:size]
    finally:
        m.sp = sp


def deliver(R: Runtime, inv: Invocation, x8: int) -> None:
    """Answer the message being sent with inv's result."""
    if R.m.ARCH == "x86_64":
        from .x86_64 import plan

        return R.m.answer_message(plan(inv.sig.types), inv.result)
    size, n = type_size(inv.sig.ret), _floats(inv.sig.ret)
    data = inv.result.ljust(max(size, 16), b"\0")
    if n:
        each = size // n
        for i in range(n):
            R.m.set_d(i, struct.unpack("<d", data[i * each:(i + 1) * each].ljust(8, b"\0"))[0])
    elif size > 16:
        R.m.write(x8, data[:size])
    else:
        R.ret(int.from_bytes(data[:8], "little"))
        R.m.set_x(1, int.from_bytes(data[8:16], "little"))


def _inv(R: Runtime, obj: int) -> Invocation:
    return R.state[obj]


@_cls_new("NSInvocation", "invocationWithMethodSignature:")
def _inv_new(R, cls, sel):
    if not R.x(2):
        return _raise(R, "NSInvalidArgumentException",
                      "*** +[NSInvocation invocationWithMethodSignature:]: method signature argument cannot be nil")
    R.ret(new_invocation(R, R.x(2)))


@_new("NSInvocation", "methodSignature")
def _inv_signature(R, obj, sel):
    R.ret(_inv(R, obj).sig_obj)


@_new("NSInvocation", "target", "selector")
def _inv_word(R, obj, sel):
    R.ret(int.from_bytes(_inv(R, obj).args[sel == "selector"], "little"))


@_new("NSInvocation", "setTarget:", "setSelector:")
def _inv_set_word(R, obj, sel):
    _inv(R, obj).args[sel == "setSelector:"] = struct.pack("<Q", R.x(2))


def _slot(R: Runtime, obj: int, i: int, sel: str) -> int:
    n = len(_inv(R, obj).args)
    if i >> 63 or i >= n:
        _raise(R, "NSInvalidArgumentException", f"*** -[NSInvocation {sel}]: index ({i}) out of bounds [-1, {n - 1}]")
    return i


@_new("NSInvocation", "setArgument:atIndex:")
def _inv_set_arg(R, obj, sel):
    inv, i = _inv(R, obj), _slot(R, obj, R.x(3), sel)
    inv.args[i] = R.m.read(R.x(2), type_size(inv.sig.args[i]))


@_new("NSInvocation", "getArgument:atIndex:")
def _inv_get_arg(R, obj, sel):
    R.m.write(R.x(2), _inv(R, obj).args[_slot(R, obj, R.x(3), sel)])


@_new("NSInvocation", "setReturnValue:")
def _inv_set_result(R, obj, sel):
    inv = _inv(R, obj)
    if inv.result:
        inv.result = R.m.read(R.x(2), len(inv.result))


@_new("NSInvocation", "getReturnValue:")
def _inv_get_result(R, obj, sel):
    if _inv(R, obj).result:
        R.m.write(R.x(2), _inv(R, obj).result)


@_new("NSInvocation", "retainArguments")
def _inv_retain(R, obj, sel):
    inv = _inv(R, obj)
    if inv.retained:
        return
    inv.retained = True
    for i, t in enumerate(inv.sig.args):
        v = int.from_bytes(inv.args[i], "little")
        if t.startswith("@?") and v:                 # a block: it must outlive the caller's stack
            inv.args[i] = struct.pack("<Q", R.send(v, "copy"))
        elif t == "*" and v:
            inv.args[i] = struct.pack("<Q", R._cstr(R.m.cstr(v).decode("latin-1")))


@_new("NSInvocation", "argumentsRetained")
def _inv_retained(R, obj, sel):
    R.ret(1 if _inv(R, obj).retained else 0)


@_new("NSInvocation", "invoke", "invokeWithTarget:", "invokeUsingIMP:")
def _inv_invoke(R, obj, sel):
    inv = _inv(R, obj)
    if sel == "invokeWithTarget:":
        inv.args[0] = struct.pack("<Q", R.x(2))
    if not int.from_bytes(inv.args[0], "little"):
        inv.result = bytes(len(inv.result))          # a message to nil
        return
    invoke(R, inv)


# ======================================================================= forwarding

@message_fallback
def _forward(R: Runtime, obj: int, c, sel: str) -> bool:
    if sel in ("methodSignatureForSelector:", "forwardInvocation:", "forwardingTargetForSelector:"):
        return False
    if c.name == "_NSUndoRecorder" and not c.is_meta:
        return _record(R, obj, sel)
    found = R.lookup(c, "forwardInvocation:")
    if found is None or found[0] != "guest":
        return False
    saved = [R.x(i) for i in range(9)], [R.m.d(i) for i in range(8)]
    sig = R.send(obj, "methodSignatureForSelector:", R.sel(sel))
    for i, v in enumerate(saved[0]):
        R.m.set_x(i, v)
    for i, v in enumerate(saved[1]):
        R.m.set_d(i, v)
    if not sig:
        return False
    inv = new_invocation(R, sig)
    capture(R, _inv(R, inv))
    R.send(obj, "forwardInvocation:", inv)
    deliver(R, _inv(R, inv), saved[0][8])
    return True


@_new("NSObject", "forwardInvocation:", "doesNotRecognizeSelector:")
@_new("NSProxy", "forwardInvocation:", "doesNotRecognizeSelector:")
def _unhandled(R, obj, sel):
    s = R.sel_name(int.from_bytes(_inv(R, R.x(2)).args[1], "little") if sel == "forwardInvocation:" else R.x(2))
    c = R.class_of(obj)
    _raise(R, "NSInvalidArgumentException",
           f"{'+' if c.is_meta else '-'}[{c.name} {s}]: unrecognized selector sent to instance {obj:#x}")


@_new("NSObject", "forwardingTargetForSelector:")
def _no_target(R, obj, sel):
    R.ret(0)


# --- NSProxy: a root class that implements next to nothing, so that everything is forwarded

@_cls_new("NSProxy", "alloc", "allocWithZone:")
def _proxy_alloc(R, cls, sel):
    R.ret(R.alloc(R.by_addr[cls]))


@_cls_new("NSProxy", "class", "self", "initialize", "load")
def _proxy_class(R, cls, sel):
    R.ret(cls)


@_cls_new("NSProxy", "respondsToSelector:")
def _proxy_cls_responds(R, cls, sel):
    R.ret(1 if R.implements(cls, R.sel_name(R.x(2))) else 0)


@_new("NSProxy", "retain", "autorelease", "self")
def _proxy_self(R, obj, sel):
    R.ret(obj)


@_new("NSProxy", "release", "dealloc", "finalize")
def _proxy_release(R, obj, sel):
    pass


@_new("NSProxy", "retainCount")
def _proxy_count(R, obj, sel):
    R.ret(1)


@_new("NSProxy", "isProxy")
def _proxy_yes(R, obj, sel):
    R.ret(1)


@_new("NSProxy", "description", "debugDescription")
def _proxy_description(R, obj, sel):
    R.ret(new_string(R, f"<{R.class_of(obj).name}: {obj:#x}>"))


# --- -[NSUndoManager prepareWithInvocationTarget:]: the next message is recorded, not sent

@_new("NSUndoManager", "prepareWithInvocationTarget:")
def _um_prepare(R, obj, sel):
    rec = R.alloc(R.host("_NSUndoRecorder"))
    R.state[rec] = (obj, R.x(2))
    R.ret(rec)


def _record(R: Runtime, rec: int, sel: str) -> bool:
    from .foundation_misc import _register

    manager, target = R.state[rec]
    sig = R.send(target, "methodSignatureForSelector:", R.sel(sel)) if R.responds(target, sel) else 0
    if not sig:
        return False
    obj = new_invocation(R, sig)
    inv = _inv(R, obj)
    capture(R, inv)
    inv.args[0] = struct.pack("<Q", target)
    R.send(obj, "retainArguments")
    _register(R, manager, (obj, "invoke", 0, 0))
    R.ret(0)
    return True


__all__ = ["Invocation", "Signature", "new_signature", "signature_for", "new_invocation", "capture", "invoke",
           "deliver", "type_size"]

"""JavaScriptCore: JSContext, JSValue and JSExport. The engine, with JavaScriptCore's C interface, is QuickJS in
JavaScriptCore.dylib (tools/macrun-js), which runs in the emulator beside the program; these classes call it as a
program would."""

from __future__ import annotations

import struct
from typing import Dict, List, Optional

from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import _items, new_dictionary
from .libsystem import libc
from .objc import Runtime, block_types, classmethod_, host_class, method

LIBRARY = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/JavaScriptCore"
for _name in ("JSContext", "JSValue", "JSVirtualMachine", "JSManagedValue"):
    host_class(_name, "NSObject")
UNDEFINED, NULL, BOOLEAN, NUMBER, STRING, OBJECT = range(6)


class Context:
    def __init__(self, ref: int, obj: int, machine: int = 0):
        self.ref, self.obj, self.machine = ref, obj, machine
        self.exception, self.handler, self.name = 0, 0, 0
        self.functions: Dict[int, tuple] = {}             # a JavaScript function -> what it stands for
        self.wrapped: Dict[int, int] = {}                 # a JavaScript object -> the program's object, and back
        self.objects: Dict[int, int] = {}                 # the program's object -> a JSValueRef


# ======================================================================= the engine

def js(R: Runtime, name: str, *args: int, floating: bool = False):
    """Calls a function of JavaScriptCore's C interface."""
    m = R.m
    if "_JSEvaluateScript" not in m.exported and not m.dlopen(LIBRARY):
        raise RuntimeError("JavaScriptCore.dylib is missing")
    result = m.call(m.exported["_" + name], *args)
    return m.result_d(0) if floating else result


def js_text(R: Runtime, text: str) -> int:
    """A JSStringRef; to be released."""
    data = text.encode("utf-16-le", "surrogatepass")
    at = R.m.libc.malloc_(len(data) + 2)
    R.m.write(at, data + b"\0\0")
    s = js(R, "JSStringCreateWithCharacters", at, len(data) // 2)
    R.m.libc.free_(at)
    return s


def text_of(R: Runtime, s: int, release: bool = True) -> str:
    n = js(R, "JSStringGetLength", s)
    text = R.m.read(js(R, "JSStringGetCharactersPtr", s), 2 * n).decode("utf-16-le", "replace") if n else ""
    if release:
        js(R, "JSStringRelease", s)
    return text


def ctx(R: Runtime, obj: int) -> Context:
    return R.state[("js-context", obj)]


def value(R: Runtime, c: Context, ref: int) -> int:
    """A JSValue object."""
    obj = R.alloc(R.host("JSValue"))
    R.state[("js-value", obj)] = (c, ref or js(R, "JSValueMakeUndefined", c.ref))
    return obj


def of(R: Runtime, obj: int):
    return R.state[("js-value", obj)]


class Attempt:
    """An exception a call may leave, and what a context does with it."""

    def __init__(self, R: Runtime, c: Context):
        self.R, self.c, self.cell = R, c, R.m.libc.malloc_(8)
        R.m.put_u64(self.cell, 0)

    def done(self) -> bool:
        """Whether all went well."""
        R, c, e = self.R, self.c, self.R.m.u64(self.cell)
        R.m.libc.free_(self.cell)
        if not e:
            return True
        thrown(R, c, value(R, c, e))
        return False


def thrown(R: Runtime, c: Context, e: int) -> None:
    from .objc import call_block

    if c.handler:
        call_block(R, c.handler, c.obj, e)
    else:
        c.exception = e


# ======================================================================= to JavaScript

def to_js(R: Runtime, c: Context, obj: int) -> int:
    """A JSValueRef for one of the program's objects."""
    if not obj:
        return js(R, "JSValueMakeUndefined", c.ref)
    if R.is_kind(obj, "JSValue"):
        return of(R, obj)[1]
    if R.is_kind(obj, "JSManagedValue"):
        return of(R, R.state[("js-managed", obj)])[1]
    if R.is_kind(obj, "NSNull"):
        return js(R, "JSValueMakeNull", c.ref)
    if R.is_kind(obj, "NSString"):
        s = js_text(R, py_str(R, obj))
        v = js(R, "JSValueMakeString", c.ref, s)
        js(R, "JSStringRelease", s)
        return v
    if R.is_kind(obj, "NSNumber"):
        kind = R.m.cstr(R.send(obj, "objCType"))
        if kind in (b"c", b"B"):
            return js(R, "JSValueMakeBoolean", c.ref, R.send(obj, "boolValue") & 0xFF)
        return number(R, c, R.send(obj, "doubleValue", float_result=True))
    if R.is_kind(obj, "NSDate"):
        ms = number(R, c, R.send(obj, "timeIntervalSince1970", float_result=True) * 1000)
        return js(R, "JSObjectMakeDate", c.ref, 1, _list(R, [ms]), 0)
    if R.is_kind(obj, "NSArray"):
        refs = [to_js(R, c, o) for o in _items(R, obj)]
        return js(R, "JSObjectMakeArray", c.ref, len(refs), _list(R, refs), 0)
    if R.is_kind(obj, "NSDictionary"):
        o = js(R, "JSObjectMake", c.ref, 0, 0)
        for k in _items(R, R.send(obj, "allKeys")):
            set_property(R, c, o, py_str(R, R.send(k, "description")), to_js(R, c, R.send(obj, "objectForKey:", k)))
        return o
    if _is_block(R, obj):
        return function(R, c, "", ("block", R.send(obj, "copy") or obj))
    return wrapper(R, c, obj)


def number(R: Runtime, c: Context, v: float) -> int:
    m = R.m
    return m.call_with_floats(m.exported["_JSValueMakeNumber"], (c.ref,), (v,))


def _list(R: Runtime, refs: List[int]) -> int:
    at = R.m.alloc_data(8 * len(refs) + 8) if len(refs) < 64 else R.m.libc.malloc_(8 * len(refs) + 8)
    R.m.write(at, struct.pack(f"<{len(refs)}Q", *refs))
    return at


def _is_block(R: Runtime, obj: int) -> bool:
    return R.class_of(obj).name in ("__NSMallocBlock", "__NSStackBlock", "__NSGlobalBlock")


def set_property(R: Runtime, c: Context, o: int, name: str, v: int, attributes: int = 0) -> None:
    s, a = js_text(R, name), Attempt(R, c)
    js(R, "JSObjectSetProperty", c.ref, o, s, v, attributes, a.cell)
    js(R, "JSStringRelease", s)
    a.done()


def get_property(R: Runtime, c: Context, o: int, name: str) -> int:
    s, a = js_text(R, name), Attempt(R, c)
    v = js(R, "JSObjectGetProperty", c.ref, o, s, a.cell)
    js(R, "JSStringRelease", s)
    a.done()
    return v


def identity(R: Runtime, ref: int) -> int:
    """The same for every JSValueRef of one JavaScript object."""
    return R.m.u64(ref)


def function(R: Runtime, c: Context, name: str, what: tuple) -> int:
    s = js_text(R, name)
    f = js(R, "JSObjectMakeFunctionWithCallback", c.ref, s, R.m.stub_for("_maclayer_js_function"))
    js(R, "JSStringRelease", s)
    c.functions[identity(R, f)] = what
    return f


# ---- JSExport: a class shows JavaScript the methods and properties of protocols that inherit from it

def exported(R: Runtime, obj: int) -> Dict[str, tuple]:
    """name -> ("method", selector) or ("property", getter, setter or "")."""
    from .objc_dynamic import protocol_members

    out: Dict[str, tuple] = {}
    k = R.class_of(obj)
    while k is not None:
        for p in k.protocols:
            members = protocol_members(R, p)
            if members is None or "JSExport" not in members["protocols"]:
                continue
            for name, attributes in members["properties"].items():
                parts = attributes.split(",")
                getter = next((a[1:] for a in parts if a[:1] == "G"), name)
                setter = "" if "R" in parts else next((a[1:] for a in parts if a[:1] == "S"), f"set{name[0].upper()}{name[1:]}:")
                out.setdefault(name, ("property", getter, setter))
            taken = {s for w in out.values() if w[0] == "property" for s in w[1:]}
            for sel in members["methods"]:
                if sel not in taken:
                    first, *rest = sel.split(":")
                    out.setdefault(first + "".join(r[:1].upper() + r[1:] for r in rest if r), ("method", sel))
        k = k.superclass
    return out


def wrapper(R: Runtime, c: Context, obj: int) -> int:
    known = c.objects.get(obj)
    if known:
        return known
    o = c.objects[obj] = js(R, "JSObjectMake", c.ref, 0, 0)
    c.wrapped[identity(R, o)] = obj
    R.send(obj, "retain")
    shown = exported(R, obj)
    define = 0
    for name, what in shown.items():
        if what[0] == "method":
            set_property(R, c, o, name, function(R, c, name, ("method", obj, what[1])), 4)
            continue
        if not define:
            define = get_property(R, c, get_property(R, c, js(R, "JSContextGetGlobalObject", c.ref), "Object"), "defineProperty")
        how = js(R, "JSObjectMake", c.ref, 0, 0)
        set_property(R, c, how, "enumerable", js(R, "JSValueMakeBoolean", c.ref, 1))
        set_property(R, c, how, "get", function(R, c, name, ("method", obj, what[1])))
        if what[2]:
            set_property(R, c, how, "set", function(R, c, name, ("method", obj, what[2])))
        s = js_text(R, name)
        js(R, "JSObjectCallAsFunction", c.ref, define, 0, 3, _list(R, [o, js(R, "JSValueMakeString", c.ref, s), how]), 0)
        js(R, "JSStringRelease", s)
    return o


@libc("maclayer_js_function")
def _called(L):
    """A block or a method, called by a script: (context, function, this, count, arguments, *exception)."""
    R = L.m.objc
    ref, f, this, n, argv, cell = (L.arg(i) for i in range(6))
    c = next((x for x in R.data_cells.get("js-contexts", {}).values() if x.ref == ref), None)
    what = c.functions.get(identity(R, f)) if c else None
    if what is None:
        return L.ret(0)
    refs = [L.m.u64(argv + 8 * i) for i in range(n)]
    before = R.data_cells.get("js-current")
    R.data_cells["js-current"] = (c, f, this, refs)
    held, c.exception = c.exception, 0
    try:
        L.ret(_run(R, c, what, refs))
    finally:
        R.data_cells["js-current"] = before
        if c.exception:
            L.m.put_u64(cell, to_js(R, c, c.exception))
        c.exception = held


def _run(R: Runtime, c: Context, what: tuple, refs: List[int]) -> int:
    from .foundation_extras import split_types

    if what[0] == "block":
        block = what[1]
        types = block_types(R, block) or "v@?"
        target, first, skip = R.m.u64(block + 16), (block,), 1
    else:
        obj, sel = what[1:]
        k = R.class_of(obj)
        types = R.method_types(k, sel) or "@@:" + "@" * sel.count(":")
        found = R.find(k, sel)
        if found is None:
            return js(R, "JSValueMakeUndefined", c.ref)
        target, first, skip = found[1] if found[0] == "guest" else 0, (obj, R.sel(sel)), 2
    ret, *kinds = split_types(types)
    ints, floats = [], []
    for i, kind in enumerate(kinds[skip:]):
        v = refs[i] if i < len(refs) else js(R, "JSValueMakeUndefined", c.ref)
        plain = kind.lstrip("rnNoORV")
        if plain[:1] in "df":
            floats.append(js(R, "JSValueToNumber", c.ref, v, 0, floating=True))
        elif plain[:1] == "B" or plain == "c":
            ints.append(js(R, "JSValueToBoolean", c.ref, v) & 1)
        elif plain[:1] in "@#":
            ints.append(as_class(R, c, v, plain[2:-1].partition("<")[0] if plain.startswith('@"') else ""))
        else:
            d = js(R, "JSValueToNumber", c.ref, v, 0, floating=True)
            ints.append(int(d) & 0xFFFFFFFFFFFFFFFF if d == d and abs(d) < 2 ** 63 else 0)
    if target:
        result = R.m.call_method(target, first + tuple(ints), tuple(floats), types)
        d = R.m.result_d(0)
    else:
        result, _x1, ds = R.send(first[0], what[2], *ints, fargs=tuple(floats), full=True)
        d = ds[0]
    ret = ret.lstrip("rnNoORV")
    if ret[:1] in ("v", ""):
        return js(R, "JSValueMakeUndefined", c.ref)
    if ret[:1] in "df":
        return number(R, c, d if ret[0] == "d" else struct.unpack("<f", struct.pack("<d", d)[:4])[0])
    if ret[:1] in "@#":
        return to_js(R, c, result)
    if ret[:1] == "B" or ret == "c":
        return js(R, "JSValueMakeBoolean", c.ref, int(result & 0xFF != 0))
    bits = {"i": 32, "I": 32, "s": 16, "S": 16, "C": 8}.get(ret[:1], 64)
    result &= (1 << bits) - 1
    return number(R, c, float(result - (1 << bits) if ret[:1].islower() and result >> (bits - 1) else result))


# ======================================================================= from JavaScript

def kind_of(R: Runtime, c: Context, ref: int) -> int:
    return js(R, "JSValueGetType", c.ref, ref) & 0xFFFFFFFF


def to_text(R: Runtime, c: Context, ref: int) -> str:
    a = Attempt(R, c)
    s = js(R, "JSValueToStringCopy", c.ref, ref, a.cell)
    return text_of(R, s) if a.done() and s else ""


def names_of(R: Runtime, c: Context, o: int) -> List[str]:
    names = js(R, "JSObjectCopyPropertyNames", c.ref, o)
    out = [text_of(R, js(R, "JSPropertyNameArrayGetNameAtIndex", names, i), release=False)
           for i in range(js(R, "JSPropertyNameArrayGetCount", names))]
    js(R, "JSPropertyNameArrayRelease", names)
    return out


def from_js(R: Runtime, c: Context, ref: int, inside: Optional[Dict[int, int]] = None) -> int:
    """-[JSValue toObject]: strings, numbers, dates, arrays and dictionaries; the program's own objects as they are."""
    kind = kind_of(R, c, ref)
    if kind == UNDEFINED:
        return 0
    if kind == NULL:
        return R.send(R.host("NSNull").addr, "null")
    if kind == BOOLEAN:
        return new_number(R, bool(js(R, "JSValueToBoolean", c.ref, ref) & 1))
    if kind == NUMBER:
        return a_number(R, js(R, "JSValueToNumber", c.ref, ref, 0, floating=True))
    if kind != OBJECT:
        return new_string(R, to_text(R, c, ref))
    seen = {} if inside is None else inside
    me = identity(R, ref)
    if me in c.wrapped:
        return c.wrapped[me]
    if me in seen:
        return seen[me]
    if js(R, "JSValueIsDate", c.ref, ref) & 1:
        from .foundation_time import new_date

        return new_date(R, js(R, "JSValueToNumber", c.ref, ref, 0, floating=True) / 1000)
    if js(R, "JSValueIsArray", c.ref, ref) & 1:
        out = seen[me] = new_array(R, [], True)
        n = int(js(R, "JSValueToNumber", c.ref, get_property(R, c, ref, "length"), 0, floating=True))
        for i in range(n):
            o = from_js(R, c, js(R, "JSObjectGetPropertyAtIndex", c.ref, ref, i, 0), seen)
            R.send(out, "addObject:", o or R.send(R.host("NSNull").addr, "null"))
        return out
    out = seen[me] = new_dictionary(R, [], True)
    for name in names_of(R, c, ref):
        o = from_js(R, c, get_property(R, c, ref, name), seen)
        if o:
            R.send(out, "setObject:forKey:", o, new_string(R, name))
    return out


def a_number(R: Runtime, d: float) -> int:
    return new_number(R, int(d)) if d == d and abs(d) < 2 ** 53 and d == int(d) else new_number(R, d, "d")


def as_class(R: Runtime, c: Context, ref: int, cls: str) -> int:
    """An argument of a block or method, as the class its declaration names."""
    if cls == "JSValue":
        return value(R, c, ref)
    if cls == "NSString":
        return new_string(R, to_text(R, c, ref)) if kind_of(R, c, ref) != UNDEFINED else new_string(R, "undefined")
    if cls == "NSNumber":
        return a_number(R, js(R, "JSValueToNumber", c.ref, ref, 0, floating=True))
    return from_js(R, c, ref)


# ======================================================================= JSContext

def _new_context(R: Runtime, obj: int, ref: int, machine: int = 0) -> int:
    c = Context(ref, obj, machine)
    R.state[("js-context", obj)] = c
    R.data_cells.setdefault("js-contexts", {})[obj] = c
    return obj


@method("JSVirtualMachine", "init")
def _machine_init(R, obj, sel):
    R.state[("js-machine", obj)] = js(R, "JSContextGroupCreate")
    R.ret(obj)


@method("JSVirtualMachine", "addManagedReference:withOwner:", "removeManagedReference:withOwner:")
def _machine_nothing(R, obj, sel):
    pass


@method("JSContext", "init", "initWithVirtualMachine:")
def _init(R, obj, sel):
    machine = R.x(2) if sel.endswith(":") else R.send(R.send(R.host("JSVirtualMachine").addr, "alloc"), "init")
    R.ret(_new_context(R, obj, js(R, "JSGlobalContextCreateInGroup", R.state[("js-machine", machine)], 0), machine))


@classmethod_("JSContext", "contextWithJSGlobalContextRef:")
def _with_ref(R, cls, sel):
    ref = R.x(2)
    known = next((c.obj for c in R.data_cells.get("js-contexts", {}).values() if c.ref == ref), 0)
    R.ret(known or _new_context(R, R.alloc(R.by_addr[cls]), js(R, "JSGlobalContextRetain", ref)))


@method("JSContext", "JSGlobalContextRef")
def _ref(R, obj, sel):
    R.ret(ctx(R, obj).ref)


@method("JSContext", "virtualMachine")
def _machine(R, obj, sel):
    R.ret(ctx(R, obj).machine)


@method("JSContext", "evaluateScript:", "evaluateScript:withSourceURL:")
def _evaluate(R, obj, sel):
    c, script, url = ctx(R, obj), R.x(2), R.x(3) if sel.endswith("URL:") else 0
    s, where = js_text(R, py_str(R, script) if script else ""), js_text(R, py_str(R, R.send(url, "absoluteString"))) if url else 0
    a = Attempt(R, c)
    v = js(R, "JSEvaluateScript", c.ref, s, 0, where, 1, a.cell)
    for t in (s, where):
        if t:
            js(R, "JSStringRelease", t)
    R.ret(value(R, c, v if a.done() else 0))


@method("JSContext", "globalObject")
def _global(R, obj, sel):
    c = ctx(R, obj)
    R.ret(value(R, c, js(R, "JSContextGetGlobalObject", c.ref)))


for _n in ("exception", "exceptionHandler", "name"):
    def _getter(R, obj, sel, key={"exceptionHandler": "handler"}.get(_n, _n)):
        R.ret(getattr(ctx(R, obj), key))

    def _setter(R, obj, sel, key={"exceptionHandler": "handler"}.get(_n, _n)):
        v = R.x(2)
        setattr(ctx(R, obj), key, R.send(v, "copy") if v and key != "exception" else v)
    method("JSContext", _n)(_getter)
    method("JSContext", f"set{_n[0].upper()}{_n[1:]}:")(_setter)


@method("JSContext", "objectForKeyedSubscript:")
def _context_get(R, obj, sel):
    c, key = ctx(R, obj), py_str(R, R.send(R.x(2), "description"))
    R.ret(value(R, c, get_property(R, c, js(R, "JSContextGetGlobalObject", c.ref), key)))


@method("JSContext", "setObject:forKeyedSubscript:")
def _context_set(R, obj, sel):
    c, v, key = ctx(R, obj), R.x(2), py_str(R, R.send(R.x(3), "description"))
    set_property(R, c, js(R, "JSContextGetGlobalObject", c.ref), key, to_js(R, c, v))


@classmethod_("JSContext", "currentContext", "currentThis", "currentCallee", "currentArguments")
def _now(R, cls, sel):
    now = R.data_cells.get("js-current")
    if not now:
        return R.ret(0)
    c, f, this, refs = now
    R.ret({"currentContext": lambda: c.obj, "currentThis": lambda: value(R, c, this), "currentCallee": lambda: value(R, c, f),
           "currentArguments": lambda: new_array(R, [value(R, c, r) for r in refs])}[sel]())


# ======================================================================= JSValue

@classmethod_("JSValue", "valueWithObject:inContext:")
def _v_object(R, cls, sel):
    c = ctx(R, R.x(3))
    R.ret(value(R, c, to_js(R, c, R.x(2))))


@classmethod_("JSValue", "valueWithBool:inContext:", "valueWithInt32:inContext:", "valueWithUInt32:inContext:")
def _v_int(R, cls, sel):
    c, v = ctx(R, R.x(3)), R.x(2) & 0xFFFFFFFF
    if "Bool" in sel:
        return R.ret(value(R, c, js(R, "JSValueMakeBoolean", c.ref, int(v & 0xFF != 0))))
    R.ret(value(R, c, number(R, c, float(v - (1 << 32) if "UInt" not in sel and v >> 31 else v))))


@classmethod_("JSValue", "valueWithDouble:inContext:")
def _v_double(R, cls, sel):
    c, d = ctx(R, R.x(2)), R.d(0)
    js(R, "JSContextGetGlobalObject", c.ref)              # (so that the library is there)
    R.ret(value(R, c, number(R, c, d)))


@classmethod_("JSValue", "valueWithNewObjectInContext:", "valueWithNewArrayInContext:", "valueWithNullInContext:",
              "valueWithUndefinedInContext:")
def _v_new(R, cls, sel):
    c = ctx(R, R.x(2))
    R.ret(value(R, c, js(R, "JSObjectMake", c.ref, 0, 0) if "NewObject" in sel else js(R, "JSObjectMakeArray", c.ref, 0, 0, 0)
                if "NewArray" in sel else js(R, "JSValueMakeNull" if "Null" in sel else "JSValueMakeUndefined", c.ref)))


@classmethod_("JSValue", "valueWithNewErrorFromMessage:inContext:")
def _v_error(R, cls, sel):
    c = ctx(R, R.x(3))
    R.ret(value(R, c, js(R, "JSObjectMakeError", c.ref, 1, _list(R, [to_js(R, c, R.x(2))]), 0)))


@classmethod_("JSValue", "valueWithNewRegularExpressionFromPattern:flags:inContext:")
def _v_regexp(R, cls, sel):
    c = ctx(R, R.x(4))
    R.ret(value(R, c, js(R, "JSObjectMakeRegExp", c.ref, 2, _list(R, [to_js(R, c, R.x(2)), to_js(R, c, R.x(3))]), 0)))


@classmethod_("JSValue", "valueWithJSValueRef:inContext:")
def _v_ref(R, cls, sel):
    R.ret(value(R, ctx(R, R.x(3)), R.x(2)))


@method("JSValue", "JSValueRef")
def _v_get_ref(R, obj, sel):
    R.ret(of(R, obj)[1])


@method("JSValue", "context")
def _v_context(R, obj, sel):
    R.ret(of(R, obj)[0].obj)


@method("JSValue", "toObject", "toArray", "toDictionary", "toDate")
def _v_to_object(R, obj, sel):
    c, ref = of(R, obj)
    if sel == "toDate":
        from .foundation_time import new_date

        return R.ret(new_date(R, js(R, "JSValueToNumber", c.ref, ref, 0, floating=True) / 1000))
    R.ret(from_js(R, c, ref))


@method("JSValue", "toObjectOfClass:")
def _v_to_class(R, obj, sel):
    cls = R.x(2)
    o = from_js(R, *of(R, obj))
    R.ret(o if o and R.send(o, "isKindOfClass:", cls) & 0xFF else 0)


@method("JSValue", "toString", "description")
def _v_to_string(R, obj, sel):
    R.ret(new_string(R, to_text(R, *of(R, obj))))


@method("JSValue", "toNumber")
def _v_to_number(R, obj, sel):
    c, ref = of(R, obj)
    if kind_of(R, c, ref) == BOOLEAN:
        return R.ret(from_js(R, c, ref))
    R.ret(a_number(R, js(R, "JSValueToNumber", c.ref, ref, 0, floating=True)))


@method("JSValue", "toDouble")
def _v_to_double(R, obj, sel):
    c, ref = of(R, obj)
    R.ret_d(js(R, "JSValueToNumber", c.ref, ref, 0, floating=True))


@method("JSValue", "toInt32", "toUInt32")
def _v_to_int(R, obj, sel):
    c, ref = of(R, obj)
    R.ret(js(R, "JSValueToInt32", c.ref, ref, 0) & 0xFFFFFFFF)


@method("JSValue", "toBool")
def _v_to_bool(R, obj, sel):
    c, ref = of(R, obj)
    R.ret(js(R, "JSValueToBoolean", c.ref, ref) & 1)


@method("JSValue", "isUndefined", "isNull", "isBoolean", "isNumber", "isString", "isObject", "isArray", "isDate", "isSymbol")
def _v_is(R, obj, sel):
    c, ref = of(R, obj)
    R.ret(js(R, "JSValueI" + sel[1:], c.ref, ref) & 1)


@method("JSValue", "isEqualToObject:", "isEqualWithTypeCoercionToObject:")
def _v_equal(R, obj, sel):
    c, ref = of(R, obj)
    other = to_js(R, c, R.x(2))
    R.ret((js(R, "JSValueIsStrictEqual", c.ref, ref, other) if sel == "isEqualToObject:" else
           js(R, "JSValueIsEqual", c.ref, ref, other, 0)) & 1)


@method("JSValue", "isInstanceOf:")
def _v_instance(R, obj, sel):
    c, ref = of(R, obj)
    R.ret(js(R, "JSValueIsInstanceOfConstructor", c.ref, ref, to_js(R, c, R.x(2)), 0) & 1)


@method("JSValue", "valueForProperty:", "objectForKeyedSubscript:")
def _v_get(R, obj, sel):
    (c, ref), key = of(R, obj), R.x(2)
    R.ret(value(R, c, get_property(R, c, ref, py_str(R, R.send(key, "description")))))


@method("JSValue", "setValue:forProperty:", "setObject:forKeyedSubscript:")
def _v_set(R, obj, sel):
    (c, ref), v, key = of(R, obj), R.x(2), R.x(3)
    set_property(R, c, ref, py_str(R, R.send(key, "description")), to_js(R, c, v))


@method("JSValue", "hasProperty:", "deleteProperty:")
def _v_has(R, obj, sel):
    c, ref = of(R, obj)
    s = js_text(R, py_str(R, R.x(2)))
    R.ret((js(R, "JSObjectHasProperty", c.ref, ref, s) if sel == "hasProperty:" else
           js(R, "JSObjectDeleteProperty", c.ref, ref, s, 0)) & 1)
    js(R, "JSStringRelease", s)


@method("JSValue", "valueAtIndex:", "objectAtIndexedSubscript:")
def _v_at(R, obj, sel):
    c, ref = of(R, obj)
    R.ret(value(R, c, js(R, "JSObjectGetPropertyAtIndex", c.ref, ref, R.x(2), 0)))


@method("JSValue", "setValue:atIndex:", "setObject:atIndexedSubscript:")
def _v_set_at(R, obj, sel):
    (c, ref), v, i = of(R, obj), R.x(2), R.x(3)
    js(R, "JSObjectSetPropertyAtIndex", c.ref, ref, i, to_js(R, c, v), 0)


@method("JSValue", "callWithArguments:", "constructWithArguments:")
def _v_call(R, obj, sel):
    c, ref = of(R, obj)
    args = [to_js(R, c, o) for o in _items(R, R.x(2))] if R.x(2) else []
    a = Attempt(R, c)
    if sel.startswith("call"):
        v = js(R, "JSObjectCallAsFunction", c.ref, ref, 0, len(args), _list(R, args), a.cell)
    else:
        v = js(R, "JSObjectCallAsConstructor", c.ref, ref, len(args), _list(R, args), a.cell)
    R.ret(value(R, c, v if a.done() else 0))


@method("JSValue", "invokeMethod:withArguments:")
def _v_invoke(R, obj, sel):
    (c, ref), name = of(R, obj), py_str(R, R.x(2))
    args = [to_js(R, c, o) for o in _items(R, R.x(3))] if R.x(3) else []
    f, a = get_property(R, c, ref, name), Attempt(R, c)
    v = js(R, "JSObjectCallAsFunction", c.ref, f, ref, len(args), _list(R, args), a.cell)
    R.ret(value(R, c, v if a.done() else 0))


@classmethod_("JSManagedValue", "managedValueWithValue:", "managedValueWithValue:andOwner:")
def _managed(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[("js-managed", obj)] = R.x(2)
    R.ret(obj)


@method("JSManagedValue", "initWithValue:")
def _managed_init(R, obj, sel):
    R.state[("js-managed", obj)] = R.x(2)
    R.ret(obj)


@method("JSManagedValue", "value")
def _managed_value(R, obj, sel):
    R.ret(R.state[("js-managed", obj)])


# ======================================================================= strings of Core Foundation

@libc("JSStringCreateWithCFString")
def _from_cf(L):
    R = L.m.objc
    L.ret(js_text(R, py_str(R, L.arg(0))))


@libc("JSStringCopyCFString")
def _to_cf(L):
    R = L.m.objc
    L.ret(new_string(R, text_of(R, L.arg(1), release=False)))

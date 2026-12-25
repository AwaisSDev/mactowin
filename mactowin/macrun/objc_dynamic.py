"""The rest of libobjc's reflection: classes made at run time (objc_allocateClassPair, class_addIvar,
object_setClass), method and property lists, ivar access, method exchange and block IMPs."""

from __future__ import annotations

import struct
from typing import List, Optional, Tuple

from .libsystem import libc
from .objc import ObjCClass, Runtime, _method_record


def _R(L) -> Runtime:
    return L.m.objc


def _ro(R: Runtime, c: ObjCClass) -> int:
    return R.m.u64(c.addr + 32) & 0x00007FFFFFFFFFF8


# ======================================================================= classes made at run time

@libc("objc_allocateClassPair")
def _allocate_class_pair(L):
    R = _R(L)
    sup = R.class_at(L.arg(0)) if L.arg(0) else None
    name = L.s(1).decode("utf-8", "replace")
    if name in R.by_name:
        return L.ret(0)
    m = R.m
    cls_addr, meta_addr = m.alloc_data(R.CLASS_SIZE), m.alloc_data(R.CLASS_SIZE)
    name_ptr = R._cstr(name)
    cls, meta = ObjCClass(cls_addr, name, False), ObjCClass(meta_addr, name, True)
    cls.meta = meta
    cls.superclass, meta.superclass = sup, (sup.meta if sup else cls)
    cls.instance_size = sup.instance_size if sup else 8
    cls.dynamic = meta.dynamic = True
    if sup is not None:
        cls.ivars = {}
    root = sup
    while root is not None and root.superclass is not None:
        root = root.superclass
    root_meta = root.meta if root is not None else meta
    for c, isa, super_addr, is_meta in ((cls, meta_addr, sup.addr if sup else 0, False),
                                         (meta, root_meta.addr, sup.meta.addr if sup else cls_addr, True)):
        ro = m.alloc_data(R.RO_SIZE)
        m.write(ro, struct.pack("<IIII", 0x81 if is_meta else 0x80, c.instance_size, c.instance_size, 0))
        m.put_u64(ro + 24, name_ptr)
        m.write(c.addr, struct.pack("<QQQQQ", isa, super_addr, R.empty_cache, 0, ro))
    R._register(cls)
    R._register(meta)
    R.initialized.discard(cls_addr)
    L.ret(cls_addr)


@libc("objc_registerClassPair")
def _register_class_pair(L):
    R = _R(L)
    if L.arg(0):
        c = R.class_at(L.arg(0))
        R.m.write(_ro(R, c) + 4, struct.pack("<II", c.instance_size, c.instance_size))
    L.ret(0)


@libc("objc_disposeClassPair")
def _dispose_class_pair(L):
    R = _R(L)
    c = R.by_addr.get(L.arg(0))
    if c is not None and getattr(c, "dynamic", False):
        R.by_addr.pop(c.addr, None)
        if c.meta is not None:
            R.by_addr.pop(c.meta.addr, None)
        if R.by_name.get(c.name) is c:
            del R.by_name[c.name]
        R.cache.clear()
    L.ret(0)


@libc("objc_duplicateClass")
def _duplicate_class(L):
    L.ret(L.arg(0))


@libc("class_addIvar")
def _class_add_ivar(L):
    R = _R(L)
    c = R.class_at(L.arg(0)) if L.arg(0) else None
    name = L.s(1).decode("utf-8", "replace")
    size, align_log2 = L.arg(2), L.arg(3) & 0xFF
    if c is None or name in c.ivars:
        return L.ret(0)
    align = 1 << align_log2
    offset = (c.instance_size + align - 1) & ~(align - 1)
    c.ivars[name] = offset
    c.instance_size = offset + size
    types = R.data_cells.setdefault("ivar_types", {})
    types[(c.addr, name)] = L.s(4).decode("utf-8", "replace") if L.arg(4) else "@"
    L.ret(1)


@libc("class_addProtocol")
def _class_add_protocol(L):
    from .objc import _protocol_name

    R = _R(L)
    if not L.arg(0) or not L.arg(1):
        return L.ret(0)
    c = R.class_at(L.arg(0))
    name = _protocol_name(R, L.arg(1))
    if name in c.protocols:
        return L.ret(0)
    c.protocols.append(name)
    L.ret(1)


@libc("class_addProperty", "class_replaceProperty")
def _class_add_property(L):
    R = _R(L)
    if not L.arg(0):
        return L.ret(0)
    c = R.class_at(L.arg(0))
    name = L.s(1).decode("utf-8", "replace")
    attrs = []
    for i in range(L.arg(3)):
        rec = L.arg(2) + 16 * i
        k = L.m.cstr(L.m.u64(rec)).decode("utf-8", "replace")
        v = L.m.cstr(L.m.u64(rec + 8)).decode("utf-8", "replace") if L.m.u64(rec + 8) else ""
        attrs.append(k + v)
    props = R.data_cells.setdefault("added_properties", {})
    existed = (c.addr, name) in props
    props[(c.addr, name)] = ",".join(attrs)
    L.ret(0 if existed and L.stub_kind == "class_addProperty" else 1)


@libc("object_setClass")
def _object_set_class(L):
    obj, cls = L.arg(0), L.arg(1)
    if not obj:
        return L.ret(0)
    old = L.m.u64(obj) & 0x00007FFFFFFFFFF8
    L.m.put_u64(obj, cls)
    L.ret(old)


@libc("class_getName")
def _class_get_name(L):
    R = _R(L)
    if not L.arg(0):
        return L.ret(R.data_cells.get("nil_name") or R.data_cells.setdefault("nil_name", R._cstr("nil")))
    c = R.class_at(L.arg(0))
    names = R.data_cells.setdefault("class_name_ptrs", {})
    if c.name not in names:
        names[c.name] = R._cstr(c.public)
    L.ret(names[c.name])


@libc("objc_lookUpClass", "objc_getRequiredClass")
def _lookup_class(L):
    from .objc import _HOST_CLASSES

    R = _R(L)
    name = L.s(0).decode("utf-8", "replace")
    c = R.by_name.get(name)
    if c is None and name in _HOST_CLASSES and not _HOST_CLASSES[name].get("missing"):
        c = R.host(name)
    L.ret(c.addr if c is not None and not getattr(c, "missing", False) else 0)


@libc("class_getVersion")
def _class_version(L):
    L.ret(_R(L).data_cells.get("class_versions", {}).get(L.arg(0), 0))


@libc("class_setVersion")
def _class_set_version(L):
    _R(L).data_cells.setdefault("class_versions", {})[L.arg(0)] = L.arg(1)
    L.ret(0)


@libc("class_setSuperclass")
def _class_set_superclass(L):
    R = _R(L)
    c, sup = R.class_at(L.arg(0)), R.class_at(L.arg(1))
    old = c.superclass.addr if c.superclass else 0
    c.superclass = sup
    if c.meta is not None:
        c.meta.superclass = sup.meta
    R.m.put_u64(c.addr + 8, sup.addr)
    R.cache.clear()
    L.ret(old)


@libc("objc_getClassList")
def _get_class_list(L):
    R = _R(L)
    classes = [c.addr for c in R.by_name.values() if not getattr(c, "missing", False)]
    buf, n = L.arg(0), L.arg(1) & 0x7FFFFFFF
    if buf:
        for i, a in enumerate(classes[:n]):
            L.m.put_u64(buf + 8 * i, a)
    L.ret(len(classes))


@libc("objc_copyClassList")
def _copy_class_list(L):
    R = _R(L)
    classes = [c.addr for c in R.by_name.values() if not getattr(c, "missing", False)]
    if L.arg(0):
        L.m.write(L.arg(0), struct.pack("<I", len(classes)))
    arr = L.malloc_(8 * (len(classes) + 1))
    for i, a in enumerate(classes):
        L.m.put_u64(arr + 8 * i, a)
    L.m.put_u64(arr + 8 * len(classes), 0)
    L.ret(arr)


@libc("objc_copyImageNames", "objc_copyClassNamesForImage")
def _copy_image_names(L):
    count_ptr = L.arg(1) if L.stub_kind == "objc_copyClassNamesForImage" else L.arg(0)
    if count_ptr:
        L.m.write(count_ptr, struct.pack("<I", 0))
    L.ret(0)


# ======================================================================= lists

def _ret_list(L, addrs: List[int], count_ptr: int) -> None:
    if count_ptr:
        L.m.write(count_ptr, struct.pack("<I", len(addrs)))
    if not addrs:
        return L.ret(0)
    arr = L.malloc_(8 * (len(addrs) + 1))
    for i, a in enumerate(addrs):
        L.m.put_u64(arr + 8 * i, a)
    L.m.put_u64(arr + 8 * len(addrs), 0)
    L.ret(arr)


@libc("class_copyMethodList")
def _class_copy_methods(L):
    R = _R(L)
    if not L.arg(0):
        return _ret_list(L, [], L.arg(1))
    c = R.class_at(L.arg(0))
    _ret_list(L, [_method_record(R, c, sel) for sel in list(c.methods)], L.arg(1))


@libc("class_copyProtocolList")
def _class_copy_protocols(L):
    R = _R(L)
    if not L.arg(0):
        return _ret_list(L, [], L.arg(1))
    c = R.class_at(L.arg(0))
    _ret_list(L, [_protocol(R, name) for name in c.protocols], L.arg(1))


def _protocol(R: Runtime, name: str) -> int:
    protos = R.data_cells.setdefault("protocols", {})
    if name not in protos:
        p = R.m.alloc_data(96)
        R.m.put_u64(p, R.host("Protocol").addr)
        R.m.put_u64(p + 8, R._cstr(name))
        protos[name] = p
        R.data_cells.setdefault("protocol_names", {})[p] = name
    return protos[name]


def _properties(R: Runtime, c: ObjCClass) -> List[int]:
    """property_t records {name, attributes} of a class: its compiled ones and any added at run time."""
    cache = R.data_cells.setdefault("property_records", {})
    if c.addr in cache:
        return cache[c.addr]
    out: List[int] = []
    m = R.m
    if c.guest:
        lst = m.u64(_ro(R, c) + 64)
        if lst:
            entsize, count = struct.unpack("<II", m.read(lst, 8))
            entsize &= ~3
            out += [lst + 8 + i * entsize for i in range(count)]
    for (addr, name), attrs in R.data_cells.get("added_properties", {}).items():
        if addr == c.addr:
            rec = m.alloc_data(16)
            m.put_u64(rec, R._cstr(name))
            m.put_u64(rec + 8, R._cstr(attrs))
            out.append(rec)
    cache[c.addr] = out
    return out


@libc("class_copyPropertyList")
def _class_copy_properties(L):
    R = _R(L)
    if not L.arg(0):
        return _ret_list(L, [], L.arg(1))
    R.data_cells.setdefault("property_records", {}).pop(L.arg(0), None)
    _ret_list(L, _properties(R, R.class_at(L.arg(0))), L.arg(1))


@libc("class_getProperty")
def _class_get_property(L):
    R = _R(L)
    if not L.arg(0) or not L.arg(1):
        return L.ret(0)
    want = L.s(1)
    k: Optional[ObjCClass] = R.class_at(L.arg(0))
    while k is not None:
        for rec in _properties(R, k):
            if L.m.cstr(L.m.u64(rec)) == want:
                return L.ret(rec)
        k = k.superclass
    L.ret(0)


@libc("property_getName")
def _property_name(L):
    L.ret(L.m.u64(L.arg(0)) if L.arg(0) else 0)


@libc("property_getAttributes")
def _property_attributes(L):
    L.ret(L.m.u64(L.arg(0) + 8) if L.arg(0) else 0)


@libc("property_copyAttributeValue")
def _property_attribute_value(L):
    if not L.arg(0):
        return L.ret(0)
    attrs = L.m.cstr(L.m.u64(L.arg(0) + 8)).decode("utf-8", "replace")
    want = L.s(1).decode("utf-8", "replace")
    for part in attrs.split(","):
        if part[:1] == want:
            b = part[1:].encode() + b"\0"
            p = L.malloc_(len(b))
            L.m.write(p, b)
            return L.ret(p)
    L.ret(0)


# a protocol_t: isa, name, protocols, then lists of methods (instance, class, optional instance, optional class), properties
_LISTS = {(True, True): 24, (True, False): 32, (False, True): 40, (False, False): 48}


def _compiled(R: Runtime, proto: int) -> int:
    """The program's own record of a protocol, which has its members."""
    from .objc import _protocol_name

    return R.guest_protocols.get(_protocol_name(R, proto), 0)


def _descriptions(R: Runtime, proto: int, required: bool, instance: bool) -> List[Tuple[str, int]]:
    """(selector, address of its types)."""
    m = R.m
    at = m.u64(proto + _LISTS[(required, instance)]) if proto else 0
    if not at:
        return []
    flags, count = struct.unpack("<II", m.read(at, 8))
    size, out = flags & 0xFFFC, []
    for i in range(count):
        e = at + 8 + i * size
        if flags & 0x80000000:
            name, types = struct.unpack("<ii", m.read(e, 8))
            out.append((R.sel_name(e + name if flags & 0x40000000 else m.u64(e + name)), e + 4 + types))
        else:
            out.append((R.sel_name(m.u64(e)), m.u64(e + 8)))
    return out


def _property_records(R: Runtime, proto: int) -> List[int]:
    at = R.m.u64(proto + 56) if proto else 0
    if not at:
        return []
    size, count = struct.unpack("<II", R.m.read(at, 8))
    return [at + 8 + i * size for i in range(count)]


def protocol_members(R: Runtime, name: str) -> Optional[dict]:
    """What a protocol the program compiled declares: methods, properties (name -> attributes), protocols it inherits."""
    proto = R.guest_protocols.get(name)
    if not proto:
        return None
    m = R.m
    return {"methods": [s for required in (True, False) for s, _t in _descriptions(R, proto, required, True)],
            "properties": {m.cstr(m.u64(p)).decode(): m.cstr(m.u64(p + 8)).decode() for p in _property_records(R, proto)},
            "protocols": R._protocol_names(m.u64(proto + 16)) if m.u64(proto + 16) else []}


@libc("protocol_copyPropertyList")
def _protocol_properties(L):
    R = _R(L)
    _ret_list(L, _property_records(R, _compiled(R, L.arg(0))), L.arg(1))


@libc("protocol_copyProtocolList")
def _protocol_protocols(L):
    R = _R(L)
    proto = _compiled(R, L.arg(0))
    at = R.m.u64(proto + 16) if proto else 0
    _ret_list(L, [R.m.u64(at + 8 + 8 * i) for i in range(R.m.u64(at))] if at else [], L.arg(1))


@libc("protocol_copyMethodDescriptionList")
def _protocol_methods(L):
    R, count_ptr = _R(L), L.arg(3)
    found = _descriptions(R, _compiled(R, L.arg(0)), bool(L.arg(1) & 0xFF), bool(L.arg(2) & 0xFF))
    if count_ptr:
        L.m.write(count_ptr, struct.pack("<I", len(found)))
    if not found:
        return L.ret(0)
    at = L.malloc_(16 * len(found) + 16)
    L.m.write(at, b"".join(struct.pack("<QQ", R.sel(s), t) for s, t in found) + bytes(16))
    L.ret(at)


@libc("protocol_getMethodDescription")
def _protocol_method_description(L):
    R = _R(L)
    from .objc import _protocol_name

    name, sel, how = _protocol_name(R, L.arg(0)), R.sel_name(L.arg(1)), (bool(L.arg(2) & 0xFF), bool(L.arg(3) & 0xFF))
    asked = L.arg(1)
    protos = [R.guest_protocols.get(name, 0)]
    if protos[0] and R.m.u64(protos[0] + 16):
        protos += [R.guest_protocols.get(n, 0) for n in R._protocol_names(R.m.u64(protos[0] + 16))]
    types = next((t for p in protos if p for s, t in _descriptions(R, p, *how) if s == sel), 0)
    L.ret(asked if types else 0)
    L.m.set_x(1, types)


@libc("objc_allocateProtocol")
def _allocate_protocol(L):
    R = _R(L)
    L.ret(_protocol(R, L.s(0).decode("utf-8", "replace")))


@libc("objc_registerProtocol", "protocol_addMethodDescription", "protocol_addProtocol", "protocol_addProperty")
def _protocol_noop(L):
    L.ret(0)


@libc("objc_copyProtocolList")
def _copy_protocols(L):
    R = _R(L)
    _ret_list(L, list(R.data_cells.get("protocols", {}).values()), L.arg(0))


# ======================================================================= ivars and methods

def _ivar_record(R: Runtime, c: ObjCClass, name: str, offset: int) -> int:
    records = R.data_cells.setdefault("ivar_records", {})
    key = (c.addr, name)
    if key not in records:
        rec = R.m.alloc_data(32)
        cell = R.m.alloc_data(4)
        R.m.write(cell, struct.pack("<i", offset))
        R.m.put_u64(rec, cell)
        R.m.put_u64(rec + 8, R._cstr(name))
        types = R.data_cells.get("ivar_types", {}).get(key, "@")
        R.m.put_u64(rec + 16, R._cstr(types))
        R.m.write(rec + 24, struct.pack("<II", 3, 8))
        records[key] = rec
    return records[key]


@libc("class_getInstanceVariable", "class_getClassVariable")
def _class_get_ivar(L):
    R = _R(L)
    if not L.arg(0) or not L.arg(1):
        return L.ret(0)
    name = L.s(1).decode("utf-8", "replace")
    k: Optional[ObjCClass] = R.class_at(L.arg(0))
    while k is not None:
        if name in k.ivars:
            return L.ret(_ivar_record(R, k, name, k.ivars[name]))
        k = k.superclass
    L.ret(0)


@libc("object_getIvar")
def _object_get_ivar(L):
    obj, ivar = L.arg(0), L.arg(1)
    if not obj or not ivar:
        return L.ret(0)
    off = struct.unpack("<i", L.m.read(L.m.u64(ivar), 4))[0]
    L.ret(L.m.u64(obj + off))


@libc("object_setIvar", "object_setIvarWithStrongDefault")
def _object_set_ivar(L):
    obj, ivar = L.arg(0), L.arg(1)
    if obj and ivar:
        off = struct.unpack("<i", L.m.read(L.m.u64(ivar), 4))[0]
        L.m.put_u64(obj + off, L.arg(2))
    L.ret(0)


@libc("object_getInstanceVariable")
def _object_get_instance_variable(L):
    R = _R(L)
    obj = L.arg(0)
    if not obj:
        return L.ret(0)
    name = L.s(1).decode("utf-8", "replace")
    k: Optional[ObjCClass] = R.class_of(obj)
    while k is not None:
        if name in k.ivars:
            if L.arg(2):
                L.m.put_u64(L.arg(2), L.m.u64(obj + k.ivars[name]))
            return L.ret(_ivar_record(R, k, name, k.ivars[name]))
        k = k.superclass
    L.ret(0)


@libc("method_exchangeImplementations")
def _method_exchange(L):
    R = _R(L)
    a, b = L.arg(0), L.arg(1)
    if not a or not b:
        return L.ret(0)
    ia, ib = L.m.u64(a + 16), L.m.u64(b + 16)
    owners = R.data_cells.get("method_owner", {})
    for rec, imp in ((a, ib), (b, ia)):          # (a host method's IMP is a stub that runs just it)
        L.m.put_u64(rec + 16, imp)
        if rec in owners:
            c, sel = owners[rec]
            c.methods[sel] = ("guest", imp)
    R.cache.clear()
    L.ret(0)


@libc("method_getNumberOfArguments")
def _method_nargs(L):
    R = _R(L)
    L.ret(R.sel_name(L.m.u64(L.arg(0))).count(":") + 2 if L.arg(0) else 0)


@libc("method_getDescription")
def _method_description(L):
    L.ret(L.arg(0))


@libc("method_copyReturnType", "method_copyArgumentType")
def _method_copy_type(L):
    p = L.malloc_(2)
    L.m.write(p, b"@\0")
    L.ret(p)


# ======================================================================= block IMPs

@libc("imp_implementationWithBlock")
def _imp_with_block(L):
    R = _R(L)
    block = L.arg(0)
    tramp = R.m.block_method(block)
    R.data_cells.setdefault("block_imps", {})[tramp] = block
    L.ret(tramp)


@libc("imp_getBlock")
def _imp_get_block(L):
    L.ret(_R(L).data_cells.get("block_imps", {}).get(L.arg(0), 0))


@libc("imp_removeBlock")
def _imp_remove_block(L):
    L.ret(1 if _R(L).data_cells.get("block_imps", {}).pop(L.arg(0), None) else 0)


# ======================================================================= garbage collection's write barriers

@libc("objc_assign_ivar")
def _assign_ivar(L):
    """Programs that could also run with a garbage collector store through these."""
    value = L.arg(0)
    L.m.put_u64(L.arg(1) + L.arg(2), value)
    L.ret(value)


@libc("objc_assign_global", "objc_assign_strongCast", "objc_assign_weak")
def _assign(L):
    value = L.arg(0)
    L.m.put_u64(L.arg(1), value)
    L.ret(value)


@libc("objc_read_weak")
def _read_weak(L):
    L.ret(L.m.u64(L.arg(0)))


@libc("class_getIvarLayout", "class_getWeakIvarLayout")
def _ivar_layout(L):
    L.ret(0)

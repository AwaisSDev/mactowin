"""NSMapTable, NSHashTable, NSPointerArray and NSPointerFunctions: tables whose keys may be objects compared as equal, bare
pointers, integers, C strings, or anything the program brings its own hash and comparison for; and their C
functions (NSMapGet, NSMapInsert, NSHashGet...)."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .foundation import fast_enumerate, new_array, new_enumerator, new_string, py_value
from .libsystem import libc
from .objc import Runtime, classmethod_, host_class, method

for _name in ("NSMapTable", "NSHashTable", "NSPointerFunctions", "NSPointerArray"):
    host_class(_name, "NSObject")

OBJECT, OPAQUE, OBJECT_POINTER, C_STRING, STRUCT, INTEGER = (n << 8 for n in range(6))    # personalities
PERSONALITY, COPY_IN = 0xFF00, 1 << 16
MEMORY, WEAK, OPAQUE_MEMORY = 0xFF, 1, 2


class Functions:
    """How one side of a table treats its pointers."""

    def __init__(self, options: int = 0):
        self.options = options
        self.hash = self.equal = self.size = self.describe = self.acquire = self.relinquish = 0

    @property
    def objects(self) -> bool:
        return self.options & PERSONALITY in (OBJECT, OBJECT_POINTER) and self.options & MEMORY != OPAQUE_MEMORY

    def key(self, R: Runtime, p: int):
        """What two pointers have in common when they are the same key."""
        if self.equal:
            return Custom(R, self, p)
        kind = self.options & PERSONALITY
        if kind == OBJECT and self.options & MEMORY != OPAQUE_MEMORY:
            return py_value(R, p)
        if kind == C_STRING:
            return ("c", R.m.cstr(p))
        return ("p", p)


    def take(self, R: Runtime, p: int) -> int:
        """What is kept of a pointer that is put in: itself, or a copy when the options ask for one."""
        if not p:
            return 0
        copies = bool(self.options & COPY_IN)
        if self.acquire:
            return R.m.call(self.acquire, p, self.size, int(copies))
        if not copies:
            return p
        kind = self.options & PERSONALITY
        if kind in (OBJECT, OBJECT_POINTER):
            return R.send(p, "copy")
        n = R.m.call(self.size, p) if self.size else len(R.m.cstr(p)) + 1 if kind == C_STRING else 0
        if not n:
            return p
        new = R.m.libc.malloc_(n)
        R.m.write(new, bytes(R.m.read(p, n)))
        return new


class Custom:
    """A key the program hashes and compares."""

    def __init__(self, R: Runtime, functions: Functions, p: int):
        self.R, self.f, self.p = R, functions, p
        self.n = R.m.call(functions.hash, p, functions.size) if functions.hash else 0

    def __hash__(self) -> int:
        return hash(self.n)

    def __eq__(self, other) -> bool:
        return isinstance(other, Custom) and (self.p == other.p or bool(
            self.R.m.call(self.f.equal, self.p, other.p, self.f.size) & 0xFF))


class Table:
    def __init__(self, keys: Optional[Functions] = None, values: Optional[Functions] = None):
        self.keys, self.values = keys or Functions(), values or Functions()
        self.held: Dict[object, Tuple[int, int]] = {}


def table(R: Runtime, obj: int) -> Table:
    t = R.state.get(obj)
    if not isinstance(t, Table):
        t = R.state[obj] = Table()
    return t


def _functions(R: Runtime, obj: int) -> Functions:
    f = R.state.get(obj) if obj else None
    if not isinstance(f, Functions):
        f = Functions()
        if obj:
            R.state[obj] = f
    return f


# ======================================================================= NSPointerFunctions

@classmethod_("NSPointerFunctions", "pointerFunctionsWithOptions:")
def _pf_with(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = Functions(R.x(2))
    R.ret(obj)


@method("NSPointerFunctions", "initWithOptions:")
def _pf_init(R, obj, sel):
    R.state[obj] = Functions(R.x(2))
    R.ret(obj)


_PARTS = {"hashFunction": "hash", "isEqualFunction": "equal", "sizeFunction": "size", "descriptionFunction": "describe",
          "acquireFunction": "acquire", "relinquishFunction": "relinquish"}


@method("NSPointerFunctions", *_PARTS)
def _pf_get(R, obj, sel):
    R.ret(getattr(_functions(R, obj), _PARTS[sel]))


@method("NSPointerFunctions", *(f"set{k[0].upper()}{k[1:]}:" for k in _PARTS))
def _pf_set(R, obj, sel):
    setattr(_functions(R, obj), _PARTS[sel[3].lower() + sel[4:-1]], R.x(2))


@method("NSPointerFunctions", "copy", "copyWithZone:")
def _pf_copy(R, obj, sel):
    new = R.alloc(R.host("NSPointerFunctions"))
    f = R.state[new] = Functions()
    f.__dict__.update(_functions(R, obj).__dict__)
    R.ret(new)


# ======================================================================= NSMapTable

_MADE = {"strongToStrongObjectsMapTable": (0, 0), "weakToStrongObjectsMapTable": (5, 0),
         "strongToWeakObjectsMapTable": (0, 5), "weakToWeakObjectsMapTable": (5, 5),
         "mapTableWithStrongToStrongObjects": (0, 0), "mapTableWithWeakToStrongObjects": (WEAK, 0),
         "mapTableWithStrongToWeakObjects": (0, WEAK), "mapTableWithWeakToWeakObjects": (WEAK, WEAK)}


@classmethod_("NSMapTable", "mapTableWithKeyOptions:valueOptions:", *_MADE)
def _m_new(R, cls, sel):
    keys, values = _MADE.get(sel) or (R.x(2), R.x(3))
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = Table(Functions(keys), Functions(values))
    R.ret(obj)


@method("NSMapTable", "init", "initWithKeyOptions:valueOptions:capacity:", "initWithKeyPointerFunctions:"
        "valuePointerFunctions:capacity:")
def _m_init(R, obj, sel):
    keys, values = (Functions(), Functions()) if sel == "init" else (Functions(R.x(2)), Functions(R.x(3))) if \
        "Options" in sel else (_functions(R, R.x(2)), _functions(R, R.x(3)))
    R.state[obj] = Table(keys, values)
    R.ret(obj)


def get(R: Runtime, obj: int, key: int) -> int:
    t = table(R, obj)
    hit = t.held.get(t.keys.key(R, key))
    return hit[1] if hit else 0


def put(R: Runtime, obj: int, key: int, value: int) -> None:
    t = table(R, obj)
    k = t.keys.key(R, key)
    before = t.held.get(k)
    if before is None:
        key = t.keys.take(R, key)
        k = t.keys.key(R, key)                            # (a program's own comparison looks at what is kept)
    t.held[k] = (before[0] if before else key, t.values.take(R, value) if value != key else value)


def drop(R: Runtime, obj: int, key: int) -> None:
    t = table(R, obj)
    t.held.pop(t.keys.key(R, key), None)


@method("NSMapTable", "objectForKey:")
def _m_get(R, obj, sel):
    R.ret(get(R, obj, R.x(2)))


@method("NSMapTable", "setObject:forKey:")
def _m_set(R, obj, sel):
    value, key = R.x(2), R.x(3)
    t = table(R, obj)
    if key or not t.keys.objects:
        if value or not t.values.objects:
            put(R, obj, key, value)
        else:
            drop(R, obj, key)


@method("NSMapTable", "removeObjectForKey:")
def _m_remove(R, obj, sel):
    drop(R, obj, R.x(2))


@method("NSMapTable", "removeAllObjects")
@method("NSHashTable", "removeAllObjects")
def _clear(R, obj, sel):
    table(R, obj).held.clear()


@method("NSMapTable", "count")
@method("NSHashTable", "count")
def _count(R, obj, sel):
    R.ret(len(table(R, obj).held))


@method("NSMapTable", "keyEnumerator", "objectEnumerator")
def _m_enumerators(R, obj, sel):
    side = 0 if sel == "keyEnumerator" else 1
    R.ret(new_enumerator(R, [pair[side] for pair in table(R, obj).held.values()]))


@method("NSMapTable", "dictionaryRepresentation")
def _m_dictionary(R, obj, sel):
    d = R.alloc(R.host("NSDictionary"))
    R.state[d] = {py_value(R, k): (k, v) for k, v in table(R, obj).held.values()}
    R.ret(d)


@method("NSMapTable", "countByEnumeratingWithState:objects:count:")
def _m_fast(R, obj, sel):
    fast_enumerate(R, [k for k, _v in table(R, obj).held.values()], R.x(2), R.x(3), R.x(4))


@method("NSMapTable", "copy", "copyWithZone:")
@method("NSHashTable", "copy", "copyWithZone:")
def _copy(R, obj, sel):
    old, new = table(R, obj), R.alloc(R.class_of(obj))
    t = R.state[new] = Table(old.keys, old.values)
    t.held = dict(old.held)
    R.ret(new)


@method("NSMapTable", "keyPointerFunctions", "valuePointerFunctions")
@method("NSHashTable", "pointerFunctions")
def _pointer_functions(R, obj, sel):
    new = R.alloc(R.host("NSPointerFunctions"))
    R.state[new] = table(R, obj).values if sel.startswith("value") else table(R, obj).keys
    R.ret(new)


@method("NSMapTable", "isEqual:", "isEqualToMapTable:")
def _m_equal(R, obj, sel):
    a, b = table(R, obj), R.state.get(R.x(2))
    R.ret(int(obj == R.x(2) or isinstance(b, Table) and {k: v[1] for k, v in a.held.items()} == {k: v[1] for k, v in b.held.items()}))


# ======================================================================= NSHashTable

@classmethod_("NSHashTable", "weakObjectsHashTable", "hashTableWithOptions:", "hashTableWithWeakObjects")
def _h_new(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = Table(Functions(R.x(2) if sel == "hashTableWithOptions:" else 5))
    R.ret(obj)


@method("NSHashTable", "init", "initWithOptions:capacity:", "initWithPointerFunctions:capacity:")
def _h_init(R, obj, sel):
    R.state[obj] = Table(None if sel == "init" else Functions(R.x(2)) if "Options" in sel else _functions(R, R.x(2)))
    R.ret(obj)


@method("NSHashTable", "addObject:")
def _h_add(R, obj, sel):
    if R.x(2) or not table(R, obj).keys.objects:
        put(R, obj, R.x(2), R.x(2))


@method("NSHashTable", "removeObject:")
def _h_remove(R, obj, sel):
    drop(R, obj, R.x(2))


@method("NSHashTable", "containsObject:", "member:")
def _h_contains(R, obj, sel):
    t = table(R, obj)
    hit = t.held.get(t.keys.key(R, R.x(2))) if R.x(2) else None
    R.ret(0 if hit is None else 1 if sel == "containsObject:" else hit[0])


def _elements(R: Runtime, obj: int) -> List[int]:
    return [k for k, _v in table(R, obj).held.values()]


@method("NSHashTable", "allObjects", "setRepresentation")
def _h_all(R, obj, sel):
    array = new_array(R, _elements(R, obj))
    R.ret(array if sel == "allObjects" else R.send(R.host("NSSet").addr, "setWithArray:", array))


@method("NSHashTable", "anyObject")
def _h_any(R, obj, sel):
    R.ret(next(iter(_elements(R, obj)), 0))


@method("NSHashTable", "countByEnumeratingWithState:objects:count:", "objectEnumerator")
def _h_fast(R, obj, sel):
    if sel == "objectEnumerator":
        return R.ret(new_enumerator(R, _elements(R, obj)))
    fast_enumerate(R, _elements(R, obj), R.x(2), R.x(3), R.x(4))


@method("NSHashTable", "unionHashTable:", "minusHashTable:", "intersectHashTable:")
def _h_combine(R, obj, sel):
    a, b = table(R, obj).held, table(R, R.x(2)).held
    if sel.startswith("union"):
        for k, v in b.items():
            a.setdefault(k, v)
    else:
        keep_common = sel.startswith("intersect")
        for k in [k for k in a if (k in b) != keep_common]:
            del a[k]


@method("NSHashTable", "isSubsetOfHashTable:", "intersectsHashTable:", "isEqualToHashTable:")
def _h_compare(R, obj, sel):
    a, b = set(table(R, obj).held), set(table(R, R.x(2)).held)
    R.ret(int(a <= b if sel.startswith("isSubset") else bool(a & b) if sel.startswith("intersects") else a == b))


# ======================================================================= the C functions

@libc("NSMapGet", "NSHashGet")
def _c_get(L):
    L.ret(get(L.m.objc, L.arg(0), L.arg(1)) if L.arg(0) else 0)


@libc("NSMapMember")
def _c_member(L):
    R, key = L.m.objc, L.arg(1)
    t = table(R, L.arg(0))
    hit = t.held.get(t.keys.key(R, key))
    if hit:
        for at, v in ((L.arg(2), hit[0]), (L.arg(3), hit[1])):
            if at:
                L.m.put_u64(at, v)
    L.ret(int(hit is not None))


@libc("NSMapInsert", "NSMapInsertKnownAbsent", "NSMapInsertIfAbsent")
def _c_insert(L):
    R, obj, key, value = L.m.objc, L.arg(0), L.arg(1), L.arg(2)
    if L.stub_kind == "NSMapInsertIfAbsent":
        t = table(R, obj)
        hit = t.held.get(t.keys.key(R, key))
        if hit:
            return L.ret(hit[1])
    put(R, obj, key, value)
    L.ret(0)


@libc("NSHashInsert", "NSHashInsertKnownAbsent", "NSHashInsertIfAbsent")
def _c_hash_insert(L):
    R, obj, p = L.m.objc, L.arg(0), L.arg(1)
    if L.stub_kind == "NSHashInsertIfAbsent":
        t = table(R, obj)
        hit = t.held.get(t.keys.key(R, p))
        if hit:
            return L.ret(hit[0])
    put(R, obj, p, p)
    L.ret(0)


@libc("NSMapRemove", "NSHashRemove")
def _c_remove(L):
    drop(L.m.objc, L.arg(0), L.arg(1))
    L.ret(0)


@libc("NSCountMapTable", "NSCountHashTable")
def _c_count(L):
    L.ret(len(table(L.m.objc, L.arg(0)).held) if L.arg(0) else 0)


@libc("NSResetMapTable", "NSResetHashTable", "NSFreeMapTable", "NSFreeHashTable")
def _c_reset(L):
    if L.arg(0):
        table(L.m.objc, L.arg(0)).held.clear()
    L.ret(0)


@libc("NSAllMapTableKeys", "NSAllMapTableValues", "NSAllHashTableObjects")
def _c_all(L):
    side = 1 if L.stub_kind == "NSAllMapTableValues" else 0
    L.ret(new_array(L.m.objc, [pair[side] for pair in table(L.m.objc, L.arg(0)).held.values()]))


@method("NSMapTable", "description")
@method("NSHashTable", "description")
def _description(R, obj, sel):
    R.ret(new_string(R, f"{R.class_of(obj).name} {{{len(table(R, obj).held)} entries}}"))


# ======================================================================= NSPointerArray

class Pointers:
    def __init__(self, functions: Optional[Functions] = None):
        self.f = functions or Functions()
        self.held: List[int] = []


def pointers(R: Runtime, obj: int) -> Pointers:
    p = R.state.get(obj)
    if not isinstance(p, Pointers):
        p = R.state[obj] = Pointers()
    return p


@classmethod_("NSPointerArray", "weakObjectsPointerArray", "strongObjectsPointerArray", "pointerArrayWithOptions:",
              "pointerArrayWithPointerFunctions:", "pointerArrayWithWeakObjects", "pointerArrayWithStrongObjects")
def _p_new(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = Pointers(Functions(R.x(2)) if sel.endswith("Options:") else _functions(R, R.x(2)) if sel.endswith("Functions:")
                            else Functions(5 if "eak" in sel else 0))
    R.ret(obj)


@method("NSPointerArray", "init", "initWithOptions:", "initWithPointerFunctions:")
def _p_init(R, obj, sel):
    R.state[obj] = Pointers(None if sel == "init" else Functions(R.x(2)) if "Options" in sel else _functions(R, R.x(2)))
    R.ret(obj)


@method("NSPointerArray", "count")
def _p_count(R, obj, sel):
    R.ret(len(pointers(R, obj).held))


@method("NSPointerArray", "setCount:")
def _p_set_count(R, obj, sel):
    held, n = pointers(R, obj).held, R.x(2)
    del held[n:]
    held += [0] * (n - len(held))


@method("NSPointerArray", "addPointer:")
def _p_add(R, obj, sel):
    p = pointers(R, obj)
    p.held.append(p.f.take(R, R.x(2)))


def _in_range(R: Runtime, obj: int, sel: str, i: int, n: int) -> bool:
    if i < n:
        return True
    from .foundation_collections import _raise

    _raise(R, "NSRangeException", f"*** -[NSConcretePointerArray {sel}]: attempt to access pointer at index {i} beyond "
                                  f"bounds {n}")
    return False


@method("NSPointerArray", "pointerAtIndex:")
def _p_at(R, obj, sel):
    held, i = pointers(R, obj).held, R.x(2)
    if _in_range(R, obj, sel, i, len(held)):
        R.ret(held[i])


@method("NSPointerArray", "insertPointer:atIndex:")
def _p_insert(R, obj, sel):
    p, value, i = pointers(R, obj), R.x(2), R.x(3)
    if _in_range(R, obj, sel, i, len(p.held) + 1):
        p.held.insert(i, p.f.take(R, value))


@method("NSPointerArray", "removePointerAtIndex:")
def _p_remove(R, obj, sel):
    held, i = pointers(R, obj).held, R.x(2)
    if _in_range(R, obj, sel, i, len(held)):
        del held[i]


@method("NSPointerArray", "replacePointerAtIndex:withPointer:")
def _p_replace(R, obj, sel):
    p, i, value = pointers(R, obj), R.x(2), R.x(3)
    if _in_range(R, obj, sel, i, len(p.held)):
        p.held[i] = p.f.take(R, value)


@method("NSPointerArray", "compact")
def _p_compact(R, obj, sel):
    p = pointers(R, obj)
    p.held = [i for i in p.held if i]


@method("NSPointerArray", "allObjects")
def _p_all(R, obj, sel):
    R.ret(new_array(R, [i for i in pointers(R, obj).held if i]))


@method("NSPointerArray", "copy", "copyWithZone:")
def _p_copy(R, obj, sel):
    old, new = pointers(R, obj), R.alloc(R.class_of(obj))
    p = R.state[new] = Pointers(old.f)
    p.held = list(old.held)
    R.ret(new)


@method("NSPointerArray", "pointerFunctions")
def _p_functions(R, obj, sel):
    new = R.alloc(R.host("NSPointerFunctions"))
    R.state[new] = pointers(R, obj).f
    R.ret(new)


@method("NSPointerArray", "countByEnumeratingWithState:objects:count:")
def _p_fast(R, obj, sel):
    fast_enumerate(R, pointers(R, obj).held, R.x(2), R.x(3), R.x(4))

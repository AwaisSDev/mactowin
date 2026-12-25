"""The rest of Foundation's collections: NSArray, NSDictionary and NSSet (and their mutable kinds) in
full, NSCountedSet, NSOrderedSet, NSIndexSet, NSSortDescriptor, and key-value coding's collection
operators (@count, @sum, @avg, @max, @min, @unionOfObjects, @distinctUnionOfObjects).

Only selectors no earlier module answers are added here (see _new), so the basics stay where they are."""

from __future__ import annotations

import functools
from typing import Callable, Dict, List, Optional

from .foundation import (_set, fast_enumerate, hold_items, new_array, new_enumerator, new_number, new_set, new_string, py_str,
                         py_value)
from .objc import _HOST_METHODS, Runtime, call_block, host_class

for _n, _s in (("NSCountedSet", "NSMutableSet"), ("NSOrderedSet", "NSObject"), ("NSMutableOrderedSet", "NSOrderedSet"),
               ("NSIndexSet", "NSObject"), ("NSMutableIndexSet", "NSIndexSet"), ("NSSortDescriptor", "NSObject")):
    host_class(_n, _s)

MASK = 0xFFFFFFFFFFFFFFFF
NOT_FOUND = 0x7FFFFFFFFFFFFFFF


def _new(cls: str, *selectors: str, meta: bool = False):
    """Register fn for the selectors of cls that no other module implements yet."""
    def deco(fn):
        table = _HOST_METHODS.setdefault((cls, meta), {})
        for s in selectors:
            table.setdefault(s, fn)
        return fn
    return deco


def _cls_new(cls: str, *selectors: str):
    return _new(cls, *selectors, meta=True)


def signed(v: int) -> int:
    v &= MASK
    return v - (1 << 64) if v >> 63 else v


def _items(R: Runtime, obj: int) -> List[int]:
    v = R.state.get(obj, []) if obj else []
    if isinstance(v, dict):
        return [e[1] if isinstance(e, tuple) else e for e in v.values()]
    return list(v) if isinstance(v, (list, tuple)) else []


def _entries(R: Runtime, obj: int) -> dict:
    v = R.state.get(obj, {}) if obj else {}
    return v if isinstance(v, dict) else {}


def _is_mutable(R: Runtime, cls_addr: int, name: str) -> bool:
    k = R.by_addr.get(cls_addr)
    while k is not None:
        if k.name == name:
            return True
        k = k.superclass
    return False


def _varargs(R: Runtime, first: int, sp_offset: int = 0) -> List[int]:
    """A nil-terminated variadic object list (Apple arm64: the variadic part is on the stack)."""
    if not first:
        return []
    out, p = [first], R.m.sp + sp_offset
    for _ in range(100000):
        o = R.m.u64(p)
        if not o:
            break
        out.append(o)
        p += 8
    return out


def _stop_cell(R: Runtime) -> int:
    cell = R.m.libc.malloc_(8)
    R.m.put_u64(cell, 0)
    return cell


def _stopped(R: Runtime, cell: int) -> bool:
    return R.m.read(cell, 1) != b"\0"


def _equal(R: Runtime, a: int, b: int) -> bool:
    if a == b:
        return True
    if not a or not b:
        return False
    pa, pb = py_value(R, a), py_value(R, b)
    if pa[0] != "o" or pb[0] != "o":
        return pa == pb
    return bool(R.send(a, "isEqual:", b) & 0xFF)


def compare(R: Runtime, a: int, b: int, sel: str = "compare:") -> int:
    """-1, 0 or 1, as [a sel b] answers (strings and numbers directly)."""
    if sel == "compare:":
        pa, pb = py_value(R, a), py_value(R, b)
        if pa and pb and pa[0] == pb[0] and pa[0] in ("s", "n"):
            return (pa[1] > pb[1]) - (pa[1] < pb[1])
    if not a:
        return -1 if b else 0
    r = signed(R.send(a, sel, b))
    return (r > 0) - (r < 0)


def _block_cmp(R: Runtime, block: int) -> Callable[[int, int], int]:
    return lambda a, b: signed(call_block(R, block, a, b))


def _sorted(items: List[int], cmp: Callable[[int, int], int], descending: bool = False) -> List[int]:
    return sorted(items, key=functools.cmp_to_key(cmp), reverse=descending)


def _raise(R: Runtime, name: str, reason: str) -> None:
    from .exceptions import throw

    throw(R, name, reason)


def _check_index(R: Runtime, i: int, n: int, what: str) -> bool:
    if 0 <= i < n:
        return True
    _raise(R, "NSRangeException", f"*** {what}: index {i} beyond bounds [0 .. {n - 1}]" if n else
           f"*** {what}: index {i} beyond bounds for empty array")
    return False


# ======================================================================= key paths and sort descriptors

def value_for_key_path(R: Runtime, obj: int, path: str) -> int:
    return R.send(obj, "valueForKeyPath:", new_string(R, path)) if obj else 0


def _number_value(R: Runtime, obj: int) -> float:
    if not obj:
        return 0.0
    pv = py_value(R, obj)
    if pv[0] == "n":
        return float(pv[1])
    if pv[0] == "s":
        try:
            return float(pv[1])
        except ValueError:
            return 0.0
    return R.send(obj, "doubleValue", float_result=True)


def collection_operator(R: Runtime, items: List[int], path: str) -> Optional[int]:
    """valueForKeyPath: on a collection: "@op.rest" operators, else the values of each element."""
    if path.startswith("@"):
        op, _, rest = path[1:].partition(".")
        if op == "count":
            return new_number(R, len(items), "q")
        values = [value_for_key_path(R, o, rest) if rest else o for o in items]
        if op in ("sum", "avg"):
            nums = [_number_value(R, v) for v in values if v]
            total = sum(nums)
            if op == "avg":
                return new_number(R, total / len(nums), "d") if nums else 0
            return new_number(R, int(total) if total == int(total) else total, "q" if total == int(total) else "d")
        if op in ("max", "min"):
            present = [v for v in values if v]
            if not present:
                return 0
            best = present[0]
            for v in present[1:]:
                c = compare(R, v, best)
                if (op == "max" and c > 0) or (op == "min" and c < 0):
                    best = v
            return best
        if op in ("unionOfObjects", "distinctUnionOfObjects"):
            vals = [v for v in values if v]
            if op.startswith("distinct"):
                seen, out = set(), []
                for v in vals:
                    k = py_value(R, v)
                    if k not in seen:
                        seen.add(k)
                        out.append(v)
                vals = out
            return new_array(R, vals)
        if op in ("unionOfArrays", "distinctUnionOfArrays"):
            vals = [o for v in values for o in _items(R, v)]
            return new_array(R, vals)
        return 0
    first, _, rest = path.partition(".")
    out = []
    null = R.send(R.host("NSNull").addr, "null")
    for o in items:
        v = R.send(o, "valueForKey:", new_string(R, first)) if o else 0
        out.append(v or null)
    arr = new_array(R, out)
    return value_for_key_path(R, arr, rest) if rest else arr


class SortDescriptor:
    def __init__(self, key: str, ascending: bool, selector: str = "compare:", comparator: int = 0):
        self.key, self.ascending, self.selector, self.comparator = key, ascending, selector, comparator


def _sd(R: Runtime, obj: int) -> SortDescriptor:
    v = R.state.get(obj)
    if not isinstance(v, SortDescriptor):
        v = R.state[obj] = SortDescriptor("", True)
    return v


def _descriptor_cmp(R: Runtime, descriptors: List[int]) -> Callable[[int, int], int]:
    ds = [_sd(R, d) for d in descriptors]

    def cmp(a: int, b: int) -> int:
        for d in ds:
            va = value_for_key_path(R, a, d.key) if d.key else a
            vb = value_for_key_path(R, b, d.key) if d.key else b
            c = signed(call_block(R, d.comparator, va, vb)) if d.comparator else compare(R, va, vb, d.selector)
            c = (c > 0) - (c < 0)
            if c:
                return c if d.ascending else -c
        return 0
    return cmp


@_cls_new("NSSortDescriptor", "sortDescriptorWithKey:ascending:", "sortDescriptorWithKey:ascending:selector:",
          "sortDescriptorWithKey:ascending:comparator:")
def _sd_make(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = _sd_state(R, sel)
    R.ret(obj)


def _sd_state(R: Runtime, sel: str) -> SortDescriptor:
    key = py_str(R, R.x(2)) if R.x(2) else ""
    d = SortDescriptor(key, bool(R.x(3) & 0xFF))
    if sel.endswith("selector:"):
        d.selector = R.sel_name(R.x(4)) if R.x(4) else "compare:"
    elif sel.endswith("comparator:"):
        d.comparator = R.x(4)
    return d


@_new("NSSortDescriptor", "initWithKey:ascending:", "initWithKey:ascending:selector:", "initWithKey:ascending:comparator:")
def _sd_init(R, obj, sel):
    R.state[obj] = _sd_state(R, sel)
    R.ret(obj)


@_new("NSSortDescriptor", "encodeWithCoder:")
def _sd_encode(R, obj, sel):
    d, coder = _sd(R, obj), R.x(2)
    R.send(coder, "encodeObject:forKey:", new_string(R, d.key) if d.key else 0, new_string(R, "NSKey"))
    R.send(coder, "encodeBool:forKey:", int(d.ascending), new_string(R, "NSAscending"))
    R.send(coder, "encodeObject:forKey:", new_string(R, d.selector), new_string(R, "NSSelector"))


@_new("NSSortDescriptor", "initWithCoder:")
def _sd_decode(R, obj, sel):
    coder = R.x(2)
    key, selector = (R.send(coder, "decodeObjectForKey:", new_string(R, k)) for k in ("NSKey", "NSSelector"))
    up = R.send(coder, "decodeBoolForKey:", new_string(R, "NSAscending")) & 0xFF
    R.state[obj] = SortDescriptor(py_str(R, key) if key else "", bool(up), py_str(R, selector) if selector else "compare:")
    R.ret(obj)


@_new("NSSortDescriptor", "isEqual:")
def _sd_equal(R, obj, sel):
    a, other = _sd(R, obj), R.state.get(R.x(2))
    R.ret(int(isinstance(other, SortDescriptor) and (a.key, a.ascending, a.selector, a.comparator) ==
              (other.key, other.ascending, other.selector, other.comparator)))


@_new("NSSortDescriptor", "key")
def _sd_key(R, obj, sel):
    d = _sd(R, obj)
    R.ret(new_string(R, d.key) if d.key else 0)


@_new("NSSortDescriptor", "ascending")
def _sd_ascending(R, obj, sel):
    R.ret(1 if _sd(R, obj).ascending else 0)


@_new("NSSortDescriptor", "selector")
def _sd_selector(R, obj, sel):
    R.ret(R.sel(_sd(R, obj).selector))


@_new("NSSortDescriptor", "comparator")
def _sd_comparator(R, obj, sel):
    R.ret(_sd(R, obj).comparator)


@_new("NSSortDescriptor", "reversedSortDescriptor")
def _sd_reversed(R, obj, sel):
    d = _sd(R, obj)
    new = R.alloc(R.class_of(obj))
    R.state[new] = SortDescriptor(d.key, not d.ascending, d.selector, d.comparator)
    R.ret(new)


@_new("NSSortDescriptor", "compareObject:toObject:")
def _sd_compare(R, obj, sel):
    R.ret(_descriptor_cmp(R, [obj])(R.x(2), R.x(3)) & MASK)


@_new("NSSortDescriptor", "copy", "copyWithZone:")
def _sd_copy(R, obj, sel):
    R.ret(obj)


# ======================================================================= NSArray

def _array_cls_mutable(R: Runtime, cls: int) -> bool:
    return _is_mutable(R, cls, "NSMutableArray")


@_cls_new("NSArray", "arrayWithObjects:")
def _arr_varargs(R, cls, sel):
    R.ret(new_array(R, _varargs(R, R.x(2)), _array_cls_mutable(R, cls)))


@_cls_new("NSMutableArray", "arrayWithCapacity:")
def _arr_capacity(R, cls, sel):
    R.ret(new_array(R, [], True))


@_cls_new("NSArray", "new")
def _arr_new(R, cls, sel):
    R.ret(new_array(R, [], _array_cls_mutable(R, cls)))


def _init_items(R: Runtime, obj: int, items: List[int]) -> None:
    hold_items(R, obj, items)
    R.ret(obj)


@_new("NSArray", "initWithArray:", "initWithArray:copyItems:")
def _arr_init_array(R, obj, sel):
    _init_items(R, obj, _items(R, R.x(2)))


@_new("NSArray", "initWithObjects:count:")
def _arr_init_objects(R, obj, sel):
    _init_items(R, obj, [R.m.u64(R.x(2) + 8 * i) for i in range(R.x(3))])


@_new("NSArray", "initWithObjects:")
def _arr_init_varargs(R, obj, sel):
    _init_items(R, obj, _varargs(R, R.x(2)))


@_new("NSArray", "initWithSet:")
def _arr_init_set(R, obj, sel):
    _init_items(R, obj, _items(R, R.x(2)))


@_new("NSMutableArray", "init", "initWithCapacity:")
def _marr_init(R, obj, sel):
    if not isinstance(R.state.get(obj), list):
        hold_items(R, obj)
    R.ret(obj)


@_new("NSArray", "arrayByAddingObject:")
def _arr_adding(R, obj, sel):
    R.ret(new_array(R, _items(R, obj) + [R.x(2)]))


@_new("NSArray", "arrayByAddingObjectsFromArray:")
def _arr_adding_array(R, obj, sel):
    R.ret(new_array(R, _items(R, obj) + _items(R, R.x(2))))


@_new("NSArray", "subarrayWithRange:")
def _arr_subarray(R, obj, sel):
    items = _items(R, obj)
    loc, length = R.x(2), R.x(3)
    if loc + length > len(items):
        _raise(R, "NSRangeException", f"*** -[NSArray subarrayWithRange:]: range {{{loc}, {length}}} extends beyond "
                                      f"bounds [0 .. {len(items) - 1}]")
        return
    R.ret(new_array(R, items[loc:loc + length]))


@_new("NSArray", "objectsAtIndexes:")
def _arr_at_indexes(R, obj, sel):
    items = _items(R, obj)
    R.ret(new_array(R, [items[i] for i in _indexes(R, R.x(2)) if i < len(items)]))


@_new("NSArray", "indexOfObject:")
def _arr_index_of(R, obj, sel):
    for i, o in enumerate(_items(R, obj)):
        if _equal(R, o, R.x(2)):
            return R.ret(i)
    R.ret(NOT_FOUND)


@_new("NSArray", "indexOfObject:inRange:")
def _arr_index_of_range(R, obj, sel):
    items = _items(R, obj)
    for i in range(R.x(3), min(len(items), R.x(3) + R.x(4))):
        if _equal(R, items[i], R.x(2)):
            return R.ret(i)
    R.ret(NOT_FOUND)


@_new("NSArray", "indexOfObjectIdenticalTo:")
def _arr_index_identical(R, obj, sel):
    items = _items(R, obj)
    R.ret(items.index(R.x(2)) if R.x(2) in items else NOT_FOUND)


@_new("NSArray", "indexOfObject:inSortedRange:options:usingComparator:")
def _arr_index_sorted(R, obj, sel):
    items = _items(R, obj)
    lo, hi = R.x(3), R.x(3) + R.x(4)
    cmp, target, opts = _block_cmp(R, R.x(6)), R.x(2), R.x(5)
    insertion = opts & (1 << 10 | 1 << 9)        # NSBinarySearchingInsertionIndex / LastEqual
    while lo < hi:
        mid = (lo + hi) // 2
        c = cmp(items[mid], target)
        if c < 0 or (c == 0 and opts & (1 << 9)):
            lo = mid + 1
        else:
            hi = mid
    if insertion:
        return R.ret(lo)
    for i in (lo, lo - 1):
        if 0 <= i < len(items) and cmp(items[i], target) == 0:
            return R.ret(i)
    R.ret(NOT_FOUND)


def _passing(R: Runtime, obj: int, sel: str, first_only: bool) -> List[int]:
    """The indexes of the objects a block says yes to; the arguments are [indexes,] [options,] block."""
    items, at = _items(R, obj), 2
    order = range(len(items))
    if "AtIndexes" in sel:
        order = [i for i in _indexes(R, R.x(at)) if i < len(items)]
        at += 1
    if "ptions:" in sel:
        order = reversed(order) if R.x(at) & 2 else order         # NSEnumerationReverse
        at += 1
    block, stop, hits = R.x(at), _stop_cell(R), []
    for i in order:
        if call_block(R, block, items[i], i, stop) & 0xFF:
            hits.append(i)
            if first_only:
                break
        if _stopped(R, stop):
            break
    return hits


@_new("NSArray", "indexOfObjectPassingTest:", "indexOfObjectWithOptions:passingTest:",
      "indexOfObjectAtIndexes:options:passingTest:")
def _arr_index_passing(R, obj, sel):
    hits = _passing(R, obj, sel, True)
    R.ret(hits[0] if hits else NOT_FOUND)


@_new("NSArray", "indexesOfObjectsPassingTest:", "indexesOfObjectsWithOptions:passingTest:",
      "indexesOfObjectsAtIndexes:options:passingTest:")
def _arr_indexes_passing(R, obj, sel):
    R.ret(new_index_set(R, sorted(_passing(R, obj, sel, False))))


@_new("NSArray", "enumerateObjectsWithOptions:usingBlock:")
def _arr_enum_options(R, obj, sel):
    items = list(enumerate(_items(R, obj)))
    if R.x(2) & 2:                                   # NSEnumerationReverse
        items.reverse()
    stop = _stop_cell(R)
    for i, o in items:
        call_block(R, R.x(3), o, i, stop)
        if _stopped(R, stop):
            break


@_new("NSArray", "enumerateObjectsAtIndexes:options:usingBlock:")
def _arr_enum_indexes(R, obj, sel):
    items = _items(R, obj)
    idx = [i for i in _indexes(R, R.x(2)) if i < len(items)]
    if R.x(3) & 2:
        idx.reverse()
    stop = _stop_cell(R)
    for i in idx:
        call_block(R, R.x(4), items[i], i, stop)
        if _stopped(R, stop):
            break


@_new("NSArray", "sortedArrayUsingSelector:")
def _arr_sorted_sel(R, obj, sel):
    s = R.sel_name(R.x(2))
    R.ret(new_array(R, _sorted(_items(R, obj), lambda a, b: compare(R, a, b, s))))


@_new("NSArray", "sortedArrayUsingComparator:")
def _arr_sorted_block(R, obj, sel):
    R.ret(new_array(R, _sorted(_items(R, obj), _block_cmp(R, R.x(2)))))


@_new("NSArray", "sortedArrayWithOptions:usingComparator:")
def _arr_sorted_options(R, obj, sel):
    R.ret(new_array(R, _sorted(_items(R, obj), _block_cmp(R, R.x(3)))))


@_new("NSArray", "sortedArrayUsingDescriptors:")
def _arr_sorted_desc(R, obj, sel):
    R.ret(new_array(R, _sorted(_items(R, obj), _descriptor_cmp(R, _items(R, R.x(2))))))


@_new("NSArray", "sortedArrayUsingFunction:context:")
def _arr_sorted_fn(R, obj, sel):
    fn, ctx = R.x(2), R.x(3)
    R.ret(new_array(R, _sorted(_items(R, obj), lambda a, b: signed(R.m.call(fn, a, b, ctx)))))


@_new("NSArray", "makeObjectsPerformSelector:", "makeObjectsPerformSelector:withObject:")
def _arr_perform(R, obj, sel):
    s = R.sel_name(R.x(2))
    for o in _items(R, obj):
        R.send(o, s, R.x(3)) if sel.endswith("withObject:") else R.send(o, s)


@_new("NSArray", "isEqualToArray:", "isEqual:")
def _arr_equal(R, obj, sel):
    other = R.x(2)
    if sel == "isEqual:" and not (other and R.is_kind(other, "NSArray")):
        return R.ret(1 if other == obj else 0)
    a, b = _items(R, obj), _items(R, other)
    R.ret(1 if len(a) == len(b) and all(_equal(R, x, y) for x, y in zip(a, b)) else 0)


@_new("NSArray", "hash")
def _arr_hash(R, obj, sel):
    R.ret(len(_items(R, obj)))


@_new("NSArray", "firstObjectCommonWithArray:")
def _arr_common(R, obj, sel):
    other = _items(R, R.x(2))
    for o in _items(R, obj):
        if any(_equal(R, o, p) for p in other):
            return R.ret(o)
    R.ret(0)


@_new("NSArray", "valueForKey:")
def _arr_value_for_key(R, obj, sel):
    key = py_str(R, R.x(2))
    if key.startswith("@"):
        return R.ret(collection_operator(R, _items(R, obj), key) or 0)
    R.ret(collection_operator(R, _items(R, obj), key) or 0)


@_new("NSArray", "valueForKeyPath:")
def _arr_value_for_key_path(R, obj, sel):
    R.ret(collection_operator(R, _items(R, obj), py_str(R, R.x(2))) or 0)


@_new("NSArray", "setValue:forKey:")
def _arr_set_value(R, obj, sel):
    for o in _items(R, obj):
        R.send(o, "setValue:forKey:", R.x(2), R.x(3))


@_new("NSArray", "getObjects:range:")
def _arr_get_objects(R, obj, sel):
    items = _items(R, obj)
    for i, o in enumerate(items[R.x(3):R.x(3) + R.x(4)]):
        R.m.put_u64(R.x(2) + 8 * i, o)


@_new("NSArray", "getObjects:")
def _arr_get_all(R, obj, sel):
    for i, o in enumerate(_items(R, obj)):
        R.m.put_u64(R.x(2) + 8 * i, o)


@_new("NSArray", "filteredArrayUsingPredicate:")
def _arr_filtered(R, obj, sel):
    pred = R.x(2)
    R.ret(new_array(R, [o for o in _items(R, obj) if R.send(pred, "evaluateWithObject:", o) & 0xFF]))


@_new("NSArray", "pathsMatchingExtensions:")
def _arr_paths_matching(R, obj, sel):
    exts = {py_str(R, e).lower() for e in _items(R, R.x(2))}
    out = [o for o in _items(R, obj) if py_str(R, o).rsplit(".", 1)[-1].lower() in exts and "." in py_str(R, o)]
    R.ret(new_array(R, out))


@_new("NSArray", "containsObject:")
def _arr_contains(R, obj, sel):
    R.ret(1 if any(_equal(R, o, R.x(2)) for o in _items(R, obj)) else 0)


@_new("NSArray", "reverseObjectEnumerator")
def _arr_reverse_enum(R, obj, sel):
    R.ret(new_enumerator(R, list(reversed(_items(R, obj)))))


@_new("NSArray", "lastObject")
def _arr_last(R, obj, sel):
    items = _items(R, obj)
    R.ret(items[-1] if items else 0)


# ---------------------------------------------------------------- NSMutableArray

def _mlist(R: Runtime, obj: int) -> list:
    v = R.state.get(obj)
    if not isinstance(v, list):
        v = R.state[obj] = list(_items(R, obj))
    return v


@_new("NSMutableArray", "removeObjectsInArray:")
def _marr_remove_array(R, obj, sel):
    drop = _items(R, R.x(2))
    lst = _mlist(R, obj)
    lst[:] = [o for o in lst if not any(_equal(R, o, d) for d in drop)]


@_new("NSMutableArray", "removeObjectsInRange:")
def _marr_remove_range(R, obj, sel):
    del _mlist(R, obj)[R.x(2):R.x(2) + R.x(3)]


@_new("NSMutableArray", "removeObjectsAtIndexes:")
def _marr_remove_indexes(R, obj, sel):
    lst = _mlist(R, obj)
    for i in sorted(_indexes(R, R.x(2)), reverse=True):
        if i < len(lst):
            del lst[i]


@_new("NSMutableArray", "removeObjectIdenticalTo:")
def _marr_remove_identical(R, obj, sel):
    lst = _mlist(R, obj)
    lst[:] = [o for o in lst if o != R.x(2)]


@_new("NSMutableArray", "removeObject:inRange:")
def _marr_remove_in_range(R, obj, sel):
    lst = _mlist(R, obj)
    lo, hi = R.x(3), R.x(3) + R.x(4)
    lst[lo:hi] = [o for o in lst[lo:hi] if not _equal(R, o, R.x(2))]


@_new("NSMutableArray", "insertObjects:atIndexes:")
def _marr_insert_indexes(R, obj, sel):
    lst = _mlist(R, obj)
    for o, i in zip(_items(R, R.x(2)), sorted(_indexes(R, R.x(3)))):
        lst.insert(i, o)


@_new("NSMutableArray", "replaceObjectsInRange:withObjectsFromArray:")
def _marr_replace_range(R, obj, sel):
    _mlist(R, obj)[R.x(2):R.x(2) + R.x(3)] = _items(R, R.x(4))


@_new("NSMutableArray", "replaceObjectsAtIndexes:withObjects:")
def _marr_replace_indexes(R, obj, sel):
    lst = _mlist(R, obj)
    for i, o in zip(sorted(_indexes(R, R.x(2))), _items(R, R.x(3))):
        if i < len(lst):
            lst[i] = o


@_new("NSMutableArray", "exchangeObjectAtIndex:withObjectAtIndex:")
def _marr_exchange(R, obj, sel):
    lst = _mlist(R, obj)
    a, b = R.x(2), R.x(3)
    if _check_index(R, max(a, b), len(lst), "-[NSMutableArray exchangeObjectAtIndex:withObjectAtIndex:]"):
        lst[a], lst[b] = lst[b], lst[a]


@_new("NSMutableArray", "setArray:")
def _marr_set_array(R, obj, sel):
    _mlist(R, obj)[:] = _items(R, R.x(2))


@_new("NSMutableArray", "sortUsingSelector:")
def _marr_sort_sel(R, obj, sel):
    s = R.sel_name(R.x(2))
    lst = _mlist(R, obj)
    lst[:] = _sorted(lst, lambda a, b: compare(R, a, b, s))


@_new("NSMutableArray", "sortUsingComparator:")
def _marr_sort_block(R, obj, sel):
    lst = _mlist(R, obj)
    lst[:] = _sorted(lst, _block_cmp(R, R.x(2)))


@_new("NSMutableArray", "sortWithOptions:usingComparator:")
def _marr_sort_options(R, obj, sel):
    lst = _mlist(R, obj)
    lst[:] = _sorted(lst, _block_cmp(R, R.x(3)))


@_new("NSMutableArray", "sortUsingDescriptors:")
def _marr_sort_desc(R, obj, sel):
    lst = _mlist(R, obj)
    lst[:] = _sorted(lst, _descriptor_cmp(R, _items(R, R.x(2))))


@_new("NSMutableArray", "sortUsingFunction:context:")
def _marr_sort_fn(R, obj, sel):
    fn, ctx = R.x(2), R.x(3)
    lst = _mlist(R, obj)
    lst[:] = _sorted(lst, lambda a, b: signed(R.m.call(fn, a, b, ctx)))


@_new("NSMutableArray", "filterUsingPredicate:")
def _marr_filter(R, obj, sel):
    lst = _mlist(R, obj)
    lst[:] = [o for o in lst if R.send(R.x(2), "evaluateWithObject:", o) & 0xFF]


@_new("NSMutableArray", "removeFirstObject")
def _marr_remove_first(R, obj, sel):
    lst = _mlist(R, obj)
    if lst:
        del lst[0]


@_new("NSMutableArray", "insertObject:atIndex:")
def _marr_insert(R, obj, sel):
    lst = _mlist(R, obj)
    if R.x(3) > len(lst):
        _check_index(R, R.x(3), len(lst) + 1, "-[NSMutableArray insertObject:atIndex:]")
        return
    lst.insert(R.x(3), R.x(2))


@_new("NSMutableArray", "copy", "copyWithZone:")
def _marr_copy(R, obj, sel):
    R.ret(new_array(R, _items(R, obj)))


# ======================================================================= NSDictionary

def new_dictionary(R: Runtime, pairs, mutable: bool = False) -> int:
    d = R.alloc(R.host("NSMutableDictionary" if mutable else "NSDictionary"))
    entries: Dict = {}
    for k, v in pairs:
        if k and v:
            entries[py_value(R, k)] = (k, v)
    R.state[d] = entries
    return d


def _dict_cls_mutable(R: Runtime, cls: int) -> bool:
    return _is_mutable(R, cls, "NSMutableDictionary")


def _dict_init(R: Runtime, obj: int, pairs) -> None:
    entries = {}
    for k, v in pairs:
        if k and v:
            entries[py_value(R, k)] = (k, v)
    R.state[obj] = entries
    R.ret(obj)


def _pairs_varargs(R: Runtime) -> list:
    flat = _varargs(R, R.x(2))
    return list(zip(flat[1::2], flat[0::2]))          # object, key, object, key, ... nil


@_cls_new("NSDictionary", "dictionaryWithObjectsAndKeys:")
def _dict_varargs(R, cls, sel):
    R.ret(new_dictionary(R, _pairs_varargs(R), _dict_cls_mutable(R, cls)))


@_cls_new("NSDictionary", "dictionaryWithDictionary:")
def _dict_with_dict(R, cls, sel):
    R.ret(new_dictionary(R, list(_entries(R, R.x(2)).values()), _dict_cls_mutable(R, cls)))


@_cls_new("NSDictionary", "dictionaryWithObjects:forKeys:")
def _dict_objects_keys(R, cls, sel):
    R.ret(new_dictionary(R, list(zip(_items(R, R.x(3)), _items(R, R.x(2)))), _dict_cls_mutable(R, cls)))


@_cls_new("NSDictionary", "new")
def _dict_new(R, cls, sel):
    R.ret(new_dictionary(R, [], _dict_cls_mutable(R, cls)))


@_cls_new("NSMutableDictionary", "dictionaryWithCapacity:")
def _mdict_capacity(R, cls, sel):
    R.ret(new_dictionary(R, [], True))


@_new("NSDictionary", "initWithDictionary:", "initWithDictionary:copyItems:")
def _dict_init_dict(R, obj, sel):
    _dict_init(R, obj, list(_entries(R, R.x(2)).values()))


@_new("NSDictionary", "initWithObjects:forKeys:")
def _dict_init_objects_keys(R, obj, sel):
    _dict_init(R, obj, list(zip(_items(R, R.x(3)), _items(R, R.x(2)))))


@_new("NSDictionary", "initWithObjects:forKeys:count:")
def _dict_init_objects_keys_count(R, obj, sel):
    n = R.x(4)
    _dict_init(R, obj, [(R.m.u64(R.x(3) + 8 * i), R.m.u64(R.x(2) + 8 * i)) for i in range(n)])


@_new("NSDictionary", "initWithObjectsAndKeys:")
def _dict_init_varargs(R, obj, sel):
    _dict_init(R, obj, _pairs_varargs(R))


@_new("NSMutableDictionary", "init", "initWithCapacity:")
def _mdict_init(R, obj, sel):
    if not isinstance(R.state.get(obj), dict):
        R.state[obj] = {}
    R.ret(obj)


@_new("NSDictionary", "objectsForKeys:notFoundMarker:")
def _dict_objects_for_keys(R, obj, sel):
    e = _entries(R, obj)
    out = []
    for k in _items(R, R.x(2)):
        hit = e.get(py_value(R, k))
        out.append(hit[1] if hit else R.x(3))
    R.ret(new_array(R, out))


@_new("NSDictionary", "allKeysForObject:")
def _dict_keys_for_object(R, obj, sel):
    R.ret(new_array(R, [k for k, v in _entries(R, obj).values() if _equal(R, v, R.x(2))]))


@_new("NSDictionary", "keysSortedByValueUsingSelector:")
def _dict_keys_sorted_sel(R, obj, sel):
    s = R.sel_name(R.x(2))
    pairs = list(_entries(R, obj).values())
    pairs = sorted(pairs, key=functools.cmp_to_key(lambda a, b: compare(R, a[1], b[1], s)))
    R.ret(new_array(R, [k for k, _ in pairs]))


@_new("NSDictionary", "keysSortedByValueUsingComparator:", "keysSortedByValueWithOptions:usingComparator:")
def _dict_keys_sorted_block(R, obj, sel):
    cmp = _block_cmp(R, R.x(3) if "Options" in sel else R.x(2))
    pairs = sorted(_entries(R, obj).values(), key=functools.cmp_to_key(lambda a, b: cmp(a[1], b[1])))
    R.ret(new_array(R, [k for k, _ in pairs]))


@_new("NSDictionary", "keysOfEntriesPassingTest:", "keysOfEntriesWithOptions:passingTest:")
def _dict_keys_passing(R, obj, sel):
    block = R.x(3) if "Options" in sel else R.x(2)
    stop = _stop_cell(R)
    hits = []
    for k, v in list(_entries(R, obj).values()):
        if call_block(R, block, k, v, stop) & 0xFF:
            hits.append(k)
        if _stopped(R, stop):
            break
    R.ret(new_set(R, hits))


@_new("NSDictionary", "enumerateKeysAndObjectsUsingBlock:", "enumerateKeysAndObjectsWithOptions:usingBlock:")
def _dict_enumerate(R, obj, sel):
    block = R.x(3) if "Options" in sel else R.x(2)
    stop = _stop_cell(R)
    for k, v in list(_entries(R, obj).values()):
        call_block(R, block, k, v, stop)
        if _stopped(R, stop):
            break


@_new("NSDictionary", "isEqualToDictionary:", "isEqual:")
def _dict_equal(R, obj, sel):
    other = R.x(2)
    if sel == "isEqual:" and not (other and R.is_kind(other, "NSDictionary")):
        return R.ret(1 if other == obj else 0)
    a, b = _entries(R, obj), _entries(R, other)
    R.ret(1 if a.keys() == b.keys() and all(_equal(R, a[k][1], b[k][1]) for k in a) else 0)


@_new("NSDictionary", "hash")
def _dict_hash(R, obj, sel):
    R.ret(len(_entries(R, obj)))


@_new("NSDictionary", "description", "debugDescription")
def _dict_description(R, obj, sel):
    parts = []
    for k, v in _entries(R, obj).values():
        dk = py_str(R, R.send(k, "description")) if k else "nil"
        dv = py_str(R, R.send(v, "description")) if v else "nil"
        parts.append(f"    {dk} = {dv};")
    R.ret(new_string(R, "{\n" + "\n".join(parts) + "\n}" if parts else "{\n}"))


@_new("NSDictionary", "valueForKeyPath:")
def _dict_value_for_key_path(R, obj, sel):
    path = py_str(R, R.x(2))
    first, _, rest = path.partition(".")
    hit = _entries(R, obj).get(("s", first))
    v = hit[1] if hit else 0
    R.ret(value_for_key_path(R, v, rest) if rest and v else v)


@_new("NSDictionary", "fileSize")
def _dict_file_size(R, obj, sel):
    hit = _entries(R, obj).get(("s", "NSFileSize"))
    R.ret(py_value(R, hit[1])[1] if hit else 0)


@_new("NSDictionary", "fileModificationDate")
def _dict_file_mod(R, obj, sel):
    hit = _entries(R, obj).get(("s", "NSFileModificationDate"))
    R.ret(hit[1] if hit else 0)


@_new("NSDictionary", "fileType")
def _dict_file_type(R, obj, sel):
    hit = _entries(R, obj).get(("s", "NSFileType"))
    R.ret(hit[1] if hit else 0)


# ---------------------------------------------------------------- NSMutableDictionary

def _mentries(R: Runtime, obj: int) -> dict:
    v = R.state.get(obj)
    if not isinstance(v, dict):
        v = R.state[obj] = dict(_entries(R, obj))
    return v


@_new("NSMutableDictionary", "setObject:forKey:", "setObject:forKeyedSubscript:")
def _mdict_set(R, obj, sel):
    v, k = R.x(2), R.x(3)
    if not k:
        _raise(R, "NSInvalidArgumentException", f"*** -[NSMutableDictionary {sel}]: key cannot be nil")
        return
    e = _mentries(R, obj)
    if not v:
        if sel == "setObject:forKeyedSubscript:":
            e.pop(py_value(R, k), None)
            return
        _raise(R, "NSInvalidArgumentException", f"*** -[NSMutableDictionary setObject:forKey:]: object cannot be "
                                                f"nil (key: {py_str(R, R.send(k, 'description'))})")
        return
    pk = py_value(R, k)
    if pk[0] == "s" and pk not in e and R.responds(k, "copy"):
        k = R.send(k, "copy")                        # keys are copied
    e[pk] = (k, v)


@_new("NSMutableDictionary", "setValue:forKey:")
def _mdict_set_value(R, obj, sel):
    e = _mentries(R, obj)
    k = R.x(3)
    if R.x(2):
        e[py_value(R, k)] = (k, R.x(2))
    else:
        e.pop(py_value(R, k), None)


@_new("NSMutableDictionary", "removeObjectForKey:")
def _mdict_remove(R, obj, sel):
    _mentries(R, obj).pop(py_value(R, R.x(2)), None)


@_new("NSMutableDictionary", "removeObjectsForKeys:")
def _mdict_remove_keys(R, obj, sel):
    e = _mentries(R, obj)
    for k in _items(R, R.x(2)):
        e.pop(py_value(R, k), None)


@_new("NSMutableDictionary", "removeAllObjects")
def _mdict_clear(R, obj, sel):
    _mentries(R, obj).clear()


@_new("NSMutableDictionary", "addEntriesFromDictionary:")
def _mdict_add_entries(R, obj, sel):
    _mentries(R, obj).update(_entries(R, R.x(2)))


@_new("NSMutableDictionary", "setDictionary:")
def _mdict_set_dict(R, obj, sel):
    e = _mentries(R, obj)
    e.clear()
    e.update(_entries(R, R.x(2)))


@_new("NSMutableDictionary", "copy", "copyWithZone:")
def _mdict_copy(R, obj, sel):
    R.ret(new_dictionary(R, list(_entries(R, obj).values())))


# ======================================================================= NSSet

def _set_cls_mutable(R: Runtime, cls: int) -> bool:
    return _is_mutable(R, cls, "NSMutableSet")


def _set_items(R: Runtime, obj: int) -> List[int]:
    v = R.state.get(obj) if obj else None
    if isinstance(v, dict):
        return list(v.values())
    return _items(R, obj)


def _new_set_of(R: Runtime, cls: int, items: List[int]) -> int:
    c = R.by_addr[cls]
    obj = R.alloc(c)
    s = _set(R, obj)
    for o in items:
        if o:
            s.setdefault(py_value(R, o), o)
    if c.name == "NSCountedSet" or _is_mutable(R, cls, "NSCountedSet"):
        counts = R.state.setdefault(("counts", obj), {})
        for o in items:
            counts[py_value(R, o)] = counts.get(py_value(R, o), 0) + 1
    return obj


@_cls_new("NSSet", "setWithObject:")
def _set_with_object(R, cls, sel):
    R.ret(_new_set_of(R, cls, [R.x(2)]))


@_cls_new("NSSet", "setWithObjects:")
def _set_varargs(R, cls, sel):
    R.ret(_new_set_of(R, cls, _varargs(R, R.x(2))))


@_cls_new("NSSet", "setWithSet:")
def _set_with_set(R, cls, sel):
    R.ret(_new_set_of(R, cls, _set_items(R, R.x(2))))


@_cls_new("NSSet", "new")
def _set_new(R, cls, sel):
    R.ret(_new_set_of(R, cls, []))


@_cls_new("NSMutableSet", "setWithCapacity:")
def _mset_capacity(R, cls, sel):
    R.ret(_new_set_of(R, cls, []))


@_new("NSSet", "initWithSet:", "initWithSet:copyItems:")
def _set_init_set(R, obj, sel):
    s = _set(R, obj)
    for o in _set_items(R, R.x(2)):
        s.setdefault(py_value(R, o), o)
    R.ret(obj)


@_new("NSSet", "initWithObjects:")
def _set_init_varargs(R, obj, sel):
    s = _set(R, obj)
    for o in _varargs(R, R.x(2)):
        s.setdefault(py_value(R, o), o)
    R.ret(obj)


@_new("NSMutableSet", "initWithCapacity:")
def _mset_init_capacity(R, obj, sel):
    _set(R, obj)
    R.ret(obj)


@_new("NSSet", "anyObject")
def _set_any(R, obj, sel):
    items = _set_items(R, obj)
    R.ret(items[0] if items else 0)


@_new("NSSet", "allObjects")
def _set_all(R, obj, sel):
    R.ret(new_array(R, _set_items(R, obj)))


@_new("NSSet", "containsObject:")
def _set_contains(R, obj, sel):
    R.ret(1 if R.x(2) and py_value(R, R.x(2)) in _set(R, obj) else 0)


@_new("NSSet", "isSubsetOfSet:")
def _set_subset(R, obj, sel):
    R.ret(1 if set(_set(R, obj)) <= set(_set(R, R.x(2))) else 0)


@_new("NSSet", "intersectsSet:")
def _set_intersects(R, obj, sel):
    R.ret(1 if set(_set(R, obj)) & set(_set(R, R.x(2))) else 0)


@_new("NSSet", "isEqualToSet:", "isEqual:")
def _set_equal(R, obj, sel):
    other = R.x(2)
    if sel == "isEqual:" and not (other and R.is_kind(other, "NSSet")):
        return R.ret(1 if other == obj else 0)
    R.ret(1 if set(_set(R, obj)) == set(_set(R, other)) else 0)


@_new("NSSet", "hash")
def _set_hash(R, obj, sel):
    R.ret(len(_set(R, obj)))


@_new("NSSet", "setByAddingObject:")
def _set_adding(R, obj, sel):
    R.ret(new_set(R, _set_items(R, obj) + [R.x(2)]))


@_new("NSSet", "setByAddingObjectsFromArray:", "setByAddingObjectsFromSet:")
def _set_adding_many(R, obj, sel):
    R.ret(new_set(R, _set_items(R, obj) + _set_items(R, R.x(2))))


@_new("NSSet", "objectEnumerator")
def _set_enum(R, obj, sel):
    R.ret(new_enumerator(R, _set_items(R, obj)))


@_new("NSSet", "countByEnumeratingWithState:objects:count:")
def _set_fast_enum(R, obj, sel):
    fast_enumerate(R, _set_items(R, obj), R.x(2), R.x(3), R.x(4))


@_new("NSSet", "enumerateObjectsUsingBlock:", "enumerateObjectsWithOptions:usingBlock:")
def _set_enumerate(R, obj, sel):
    block = R.x(3) if "Options" in sel else R.x(2)
    stop = _stop_cell(R)
    for o in _set_items(R, obj):
        call_block(R, block, o, stop)
        if _stopped(R, stop):
            break


@_new("NSSet", "objectsPassingTest:", "objectsWithOptions:passingTest:")
def _set_passing(R, obj, sel):
    block = R.x(3) if "Options" in sel else R.x(2)
    stop = _stop_cell(R)
    hits = []
    for o in _set_items(R, obj):
        if call_block(R, block, o, stop) & 0xFF:
            hits.append(o)
        if _stopped(R, stop):
            break
    R.ret(new_set(R, hits))


@_new("NSSet", "makeObjectsPerformSelector:", "makeObjectsPerformSelector:withObject:")
def _set_perform(R, obj, sel):
    s = R.sel_name(R.x(2))
    for o in _set_items(R, obj):
        R.send(o, s, R.x(3)) if sel.endswith("withObject:") else R.send(o, s)


@_new("NSSet", "sortedArrayUsingDescriptors:")
def _set_sorted(R, obj, sel):
    R.ret(new_array(R, _sorted(_set_items(R, obj), _descriptor_cmp(R, _items(R, R.x(2))))))


@_new("NSSet", "filteredSetUsingPredicate:")
def _set_filtered(R, obj, sel):
    R.ret(new_set(R, [o for o in _set_items(R, obj) if R.send(R.x(2), "evaluateWithObject:", o) & 0xFF]))


@_new("NSSet", "valueForKey:", "valueForKeyPath:")
def _set_value_for_key(R, obj, sel):
    v = collection_operator(R, _set_items(R, obj), py_str(R, R.x(2)))
    if v and R.is_kind(v, "NSArray"):
        v = new_set(R, _items(R, v))
    R.ret(v or 0)


@_new("NSSet", "description")
def _set_description(R, obj, sel):
    parts = [py_str(R, R.send(o, "description")) for o in _set_items(R, obj)]
    R.ret(new_string(R, "{(\n" + ",\n".join("    " + p for p in parts) + "\n)}"))


@_new("NSSet", "copy", "copyWithZone:")
def _set_copy(R, obj, sel):
    R.ret(obj if R.class_of(obj).name == "NSSet" else new_set(R, _set_items(R, obj)))


@_new("NSSet", "mutableCopy", "mutableCopyWithZone:")
def _set_mutable_copy(R, obj, sel):
    R.ret(new_set(R, _set_items(R, obj), True))


@_new("NSMutableSet", "addObject:")
@_new("NSCountedSet", "addObject:")
def _mset_add(R, obj, sel):
    if R.x(2):
        _set(R, obj).setdefault(py_value(R, R.x(2)), R.x(2))
        counts = R.state.get(("counts", obj))
        if counts is not None:
            pv = py_value(R, R.x(2))
            counts[pv] = counts.get(pv, 0) + 1


@_new("NSMutableSet", "removeObject:")
@_new("NSCountedSet", "removeObject:")
def _mset_remove(R, obj, sel):
    pv = py_value(R, R.x(2))
    counts = R.state.get(("counts", obj))
    if counts is not None and counts.get(pv, 0) > 1:
        counts[pv] -= 1
        return
    if counts is not None:
        counts.pop(pv, None)
    _set(R, obj).pop(pv, None)


@_new("NSMutableSet", "addObjectsFromArray:", "unionSet:")
def _mset_union(R, obj, sel):
    s = _set(R, obj)
    for o in _set_items(R, R.x(2)):
        s.setdefault(py_value(R, o), o)


@_new("NSMutableSet", "minusSet:")
def _mset_minus(R, obj, sel):
    s = _set(R, obj)
    for k in list(_set(R, R.x(2))):
        s.pop(k, None)


@_new("NSMutableSet", "intersectSet:")
def _mset_intersect(R, obj, sel):
    s, other = _set(R, obj), _set(R, R.x(2))
    for k in list(s):
        if k not in other:
            del s[k]


@_new("NSMutableSet", "removeAllObjects")
def _mset_clear(R, obj, sel):
    _set(R, obj).clear()


@_new("NSMutableSet", "setSet:")
def _mset_set(R, obj, sel):
    s = _set(R, obj)
    s.clear()
    for o in _set_items(R, R.x(2)):
        s.setdefault(py_value(R, o), o)


@_new("NSMutableSet", "filterUsingPredicate:")
def _mset_filter(R, obj, sel):
    s = _set(R, obj)
    for k, o in list(s.items()):
        if not R.send(R.x(2), "evaluateWithObject:", o) & 0xFF:
            del s[k]


@_new("NSCountedSet", "countForObject:")
def _cset_count(R, obj, sel):
    R.ret(R.state.get(("counts", obj), {}).get(py_value(R, R.x(2)), 0))


@_new("NSCountedSet", "init", "initWithCapacity:")
def _cset_init(R, obj, sel):
    _set(R, obj)
    R.state.setdefault(("counts", obj), {})
    R.ret(obj)


@_new("NSCountedSet", "initWithArray:", "initWithSet:")
def _cset_init_items(R, obj, sel):
    s = _set(R, obj)
    counts = R.state.setdefault(("counts", obj), {})
    for o in _set_items(R, R.x(2)):
        pv = py_value(R, o)
        s.setdefault(pv, o)
        counts[pv] = counts.get(pv, 0) + 1
    R.ret(obj)


# ======================================================================= NSOrderedSet

def _oset(R: Runtime, obj: int) -> list:
    v = R.state.get(obj)
    if not isinstance(v, list):
        v = R.state[obj] = []
    return v


def _oset_add(R: Runtime, lst: list, items: List[int]) -> None:
    keys = {py_value(R, o) for o in lst}
    for o in items:
        k = py_value(R, o)
        if o and k not in keys:
            keys.add(k)
            lst.append(o)


def new_ordered_set(R: Runtime, items: List[int], mutable: bool = False) -> int:
    obj = R.alloc(R.host("NSMutableOrderedSet" if mutable else "NSOrderedSet"))
    _oset_add(R, _oset(R, obj), items)
    return obj


@_cls_new("NSOrderedSet", "orderedSet", "new")
def _oset_empty(R, cls, sel):
    R.ret(new_ordered_set(R, [], _is_mutable(R, cls, "NSMutableOrderedSet")))


@_cls_new("NSOrderedSet", "orderedSetWithArray:", "orderedSetWithSet:", "orderedSetWithOrderedSet:")
def _oset_with(R, cls, sel):
    R.ret(new_ordered_set(R, _set_items(R, R.x(2)), _is_mutable(R, cls, "NSMutableOrderedSet")))


@_cls_new("NSOrderedSet", "orderedSetWithObject:")
def _oset_with_object(R, cls, sel):
    R.ret(new_ordered_set(R, [R.x(2)], _is_mutable(R, cls, "NSMutableOrderedSet")))


@_cls_new("NSMutableOrderedSet", "orderedSetWithCapacity:")
def _moset_capacity(R, cls, sel):
    R.ret(new_ordered_set(R, [], True))


@_new("NSOrderedSet", "init", "initWithCapacity:")
def _oset_init(R, obj, sel):
    _oset(R, obj)
    R.ret(obj)


@_new("NSOrderedSet", "initWithArray:", "initWithSet:", "initWithOrderedSet:")
def _oset_init_with(R, obj, sel):
    _oset_add(R, _oset(R, obj), _set_items(R, R.x(2)))
    R.ret(obj)


@_new("NSOrderedSet", "count")
def _oset_count(R, obj, sel):
    R.ret(len(_oset(R, obj)))


@_new("NSOrderedSet", "objectAtIndex:", "objectAtIndexedSubscript:")
def _oset_at(R, obj, sel):
    lst = _oset(R, obj)
    if _check_index(R, R.x(2), len(lst), f"-[NSOrderedSet {sel}]"):
        R.ret(lst[R.x(2)])


@_new("NSOrderedSet", "indexOfObject:")
def _oset_index(R, obj, sel):
    pv = py_value(R, R.x(2))
    for i, o in enumerate(_oset(R, obj)):
        if py_value(R, o) == pv:
            return R.ret(i)
    R.ret(NOT_FOUND)


@_new("NSOrderedSet", "containsObject:")
def _oset_contains(R, obj, sel):
    pv = py_value(R, R.x(2))
    R.ret(1 if any(py_value(R, o) == pv for o in _oset(R, obj)) else 0)


@_new("NSOrderedSet", "firstObject")
def _oset_first(R, obj, sel):
    lst = _oset(R, obj)
    R.ret(lst[0] if lst else 0)


@_new("NSOrderedSet", "lastObject")
def _oset_last(R, obj, sel):
    lst = _oset(R, obj)
    R.ret(lst[-1] if lst else 0)


@_new("NSOrderedSet", "array")
def _oset_array(R, obj, sel):
    R.ret(new_array(R, list(_oset(R, obj))))


@_new("NSOrderedSet", "set")
def _oset_set(R, obj, sel):
    R.ret(new_set(R, list(_oset(R, obj))))


@_new("NSOrderedSet", "objectEnumerator")
def _oset_enum(R, obj, sel):
    R.ret(new_enumerator(R, list(_oset(R, obj))))


@_new("NSOrderedSet", "reverseObjectEnumerator")
def _oset_reverse_enum(R, obj, sel):
    R.ret(new_enumerator(R, list(reversed(_oset(R, obj)))))


@_new("NSOrderedSet", "countByEnumeratingWithState:objects:count:")
def _oset_fast_enum(R, obj, sel):
    fast_enumerate(R, _oset(R, obj), R.x(2), R.x(3), R.x(4))


@_new("NSOrderedSet", "enumerateObjectsUsingBlock:")
def _oset_enumerate(R, obj, sel):
    stop = _stop_cell(R)
    for i, o in enumerate(list(_oset(R, obj))):
        call_block(R, R.x(2), o, i, stop)
        if _stopped(R, stop):
            break


@_new("NSOrderedSet", "copy", "copyWithZone:")
def _oset_copy(R, obj, sel):
    R.ret(new_ordered_set(R, list(_oset(R, obj))))


@_new("NSOrderedSet", "mutableCopy", "mutableCopyWithZone:")
def _oset_mutable_copy(R, obj, sel):
    R.ret(new_ordered_set(R, list(_oset(R, obj)), True))


@_new("NSMutableOrderedSet", "addObject:")
def _moset_add(R, obj, sel):
    _oset_add(R, _oset(R, obj), [R.x(2)])


@_new("NSMutableOrderedSet", "addObjectsFromArray:")
def _moset_add_many(R, obj, sel):
    _oset_add(R, _oset(R, obj), _items(R, R.x(2)))


@_new("NSMutableOrderedSet", "insertObject:atIndex:")
def _moset_insert(R, obj, sel):
    lst = _oset(R, obj)
    pv = py_value(R, R.x(2))
    if not any(py_value(R, o) == pv for o in lst):
        lst.insert(R.x(3), R.x(2))


@_new("NSMutableOrderedSet", "removeObject:")
def _moset_remove(R, obj, sel):
    pv = py_value(R, R.x(2))
    lst = _oset(R, obj)
    lst[:] = [o for o in lst if py_value(R, o) != pv]


@_new("NSMutableOrderedSet", "removeObjectAtIndex:")
def _moset_remove_at(R, obj, sel):
    lst = _oset(R, obj)
    if _check_index(R, R.x(2), len(lst), "-[NSMutableOrderedSet removeObjectAtIndex:]"):
        del lst[R.x(2)]


@_new("NSMutableOrderedSet", "removeAllObjects")
def _moset_clear(R, obj, sel):
    _oset(R, obj).clear()


@_new("NSMutableOrderedSet", "moveObjectsAtIndexes:toIndex:")
def _moset_move(R, obj, sel):
    lst = _oset(R, obj)
    idx = sorted(i for i in _indexes(R, R.x(2)) if i < len(lst))
    moving = [lst[i] for i in idx]
    rest = [o for i, o in enumerate(lst) if i not in set(idx)]
    lst[:] = rest[:R.x(3)] + moving + rest[R.x(3):]


# ======================================================================= NSIndexSet

MAX_INDEX_RANGE = 1 << 24      # index sets are Python sets here: a bigger range is a bogus one


def _rng(location: int, length: int) -> range:
    """The indexes of an NSRange (clamped: past MAX_INDEX_RANGE it can only be garbage or NSNotFound)."""
    if location >= NOT_FOUND:
        return range(0)
    return range(location, location + min(length, MAX_INDEX_RANGE))


def _indexes(R: Runtime, obj: int) -> List[int]:
    v = R.state.get(obj) if obj else None
    return sorted(v) if isinstance(v, set) else []


def _iset(R: Runtime, obj: int) -> set:
    v = R.state.get(obj)
    if not isinstance(v, set):
        v = R.state[obj] = set()
    return v


def new_index_set(R: Runtime, indexes, mutable: bool = False) -> int:
    obj = R.alloc(R.host("NSMutableIndexSet" if mutable else "NSIndexSet"))
    R.state[obj] = set(indexes)
    return obj


def _iset_mutable(R: Runtime, cls: int) -> bool:
    return _is_mutable(R, cls, "NSMutableIndexSet")


@_cls_new("NSIndexSet", "indexSet", "new")
def _iset_empty(R, cls, sel):
    R.ret(new_index_set(R, (), _iset_mutable(R, cls)))


@_cls_new("NSIndexSet", "indexSetWithIndex:")
def _iset_with_index(R, cls, sel):
    R.ret(new_index_set(R, (R.x(2),), _iset_mutable(R, cls)))


@_cls_new("NSIndexSet", "indexSetWithIndexesInRange:")
def _iset_with_range(R, cls, sel):
    R.ret(new_index_set(R, _rng(R.x(2), R.x(3)), _iset_mutable(R, cls)))


@_new("NSIndexSet", "init")
def _iset_init(R, obj, sel):
    _iset(R, obj)
    R.ret(obj)


@_new("NSIndexSet", "initWithIndex:")
def _iset_init_index(R, obj, sel):
    R.state[obj] = {R.x(2)}
    R.ret(obj)


@_new("NSIndexSet", "initWithIndexesInRange:")
def _iset_init_range(R, obj, sel):
    R.state[obj] = set(_rng(R.x(2), R.x(3)))
    R.ret(obj)


@_new("NSIndexSet", "initWithIndexSet:")
def _iset_init_set(R, obj, sel):
    R.state[obj] = set(_indexes(R, R.x(2)))
    R.ret(obj)


@_new("NSIndexSet", "count")
def _iset_count(R, obj, sel):
    R.ret(len(_iset(R, obj)))


@_new("NSIndexSet", "firstIndex")
def _iset_first(R, obj, sel):
    s = _iset(R, obj)
    R.ret(min(s) if s else NOT_FOUND)


@_new("NSIndexSet", "lastIndex")
def _iset_last(R, obj, sel):
    s = _iset(R, obj)
    R.ret(max(s) if s else NOT_FOUND)


@_new("NSIndexSet", "containsIndex:")
def _iset_contains(R, obj, sel):
    R.ret(1 if R.x(2) in _iset(R, obj) else 0)


@_new("NSIndexSet", "containsIndexes:")
def _iset_contains_all(R, obj, sel):
    R.ret(1 if set(_indexes(R, R.x(2))) <= _iset(R, obj) else 0)


@_new("NSIndexSet", "containsIndexesInRange:")
def _iset_contains_range(R, obj, sel):
    R.ret(1 if set(_rng(R.x(2), R.x(3))) <= _iset(R, obj) else 0)


@_new("NSIndexSet", "intersectsIndexesInRange:")
def _iset_intersects(R, obj, sel):
    R.ret(1 if set(_rng(R.x(2), R.x(3))) & _iset(R, obj) else 0)


@_new("NSIndexSet", "countOfIndexesInRange:")
def _iset_count_range(R, obj, sel):
    R.ret(len(set(_rng(R.x(2), R.x(3))) & _iset(R, obj)))


@_new("NSIndexSet", "indexGreaterThanIndex:", "indexGreaterThanOrEqualToIndex:", "indexLessThanIndex:",
      "indexLessThanOrEqualToIndex:")
def _iset_neighbour(R, obj, sel):
    i, s = R.x(2), _iset(R, obj)
    if sel.startswith("indexGreater"):
        hits = [j for j in s if j > i or (sel.endswith("EqualToIndex:") and j == i)]
        R.ret(min(hits) if hits else NOT_FOUND)
    else:
        hits = [j for j in s if j < i or (sel.endswith("EqualToIndex:") and j == i)]
        R.ret(max(hits) if hits else NOT_FOUND)


@_new("NSIndexSet", "isEqualToIndexSet:", "isEqual:")
def _iset_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSIndexSet") and _iset(R, obj) == set(_indexes(R, other)) else 0)


@_new("NSIndexSet", "getIndexes:maxCount:inIndexRange:")
def _iset_get(R, obj, sel):
    idx = _indexes(R, obj)
    rng = R.x(4)
    if rng:
        lo, n = R.m.u64(rng), R.m.u64(rng + 8)
        idx = [i for i in idx if lo <= i < lo + n]
    idx = idx[:R.x(3)]
    for k, i in enumerate(idx):
        R.m.put_u64(R.x(2) + 8 * k, i)
    if rng and idx:
        end = R.m.u64(rng) + R.m.u64(rng + 8)
        R.m.put_u64(rng, idx[-1] + 1)
        R.m.put_u64(rng + 8, end - idx[-1] - 1)
    R.ret(len(idx))


@_new("NSIndexSet", "enumerateIndexesUsingBlock:", "enumerateIndexesWithOptions:usingBlock:")
def _iset_enumerate(R, obj, sel):
    block = R.x(3) if "Options" in sel else R.x(2)
    idx = _indexes(R, obj)
    if "Options" in sel and R.x(2) & 2:
        idx.reverse()
    stop = _stop_cell(R)
    for i in idx:
        call_block(R, block, i, stop)
        if _stopped(R, stop):
            break


@_new("NSIndexSet", "enumerateRangesUsingBlock:")
def _iset_enum_ranges(R, obj, sel):
    stop = _stop_cell(R)
    for lo, n in _ranges(_indexes(R, obj)):
        call_block(R, R.x(2), lo, n, stop)
        if _stopped(R, stop):
            break


def _ranges(idx: List[int]):
    out = []
    for i in idx:
        if out and out[-1][0] + out[-1][1] == i:
            out[-1][1] += 1
        else:
            out.append([i, 1])
    return [tuple(r) for r in out]


@_new("NSIndexSet", "indexPassingTest:")
def _iset_index_passing(R, obj, sel):
    stop = _stop_cell(R)
    for i in _indexes(R, obj):
        if call_block(R, R.x(2), i, stop) & 0xFF:
            return R.ret(i)
        if _stopped(R, stop):
            break
    R.ret(NOT_FOUND)


@_new("NSIndexSet", "indexesPassingTest:")
def _iset_indexes_passing(R, obj, sel):
    stop = _stop_cell(R)
    hits = []
    for i in _indexes(R, obj):
        if call_block(R, R.x(2), i, stop) & 0xFF:
            hits.append(i)
        if _stopped(R, stop):
            break
    R.ret(new_index_set(R, hits))


@_new("NSIndexSet", "copy", "copyWithZone:")
def _iset_copy(R, obj, sel):
    R.ret(new_index_set(R, _iset(R, obj)))


@_new("NSIndexSet", "mutableCopy", "mutableCopyWithZone:")
def _iset_mutable_copy(R, obj, sel):
    R.ret(new_index_set(R, _iset(R, obj), True))


@_new("NSIndexSet", "description")
def _iset_description(R, obj, sel):
    parts = [f"{lo}" if n == 1 else f"{lo}-{lo + n - 1}" for lo, n in _ranges(_indexes(R, obj))]
    R.ret(new_string(R, f"<NSIndexSet: {obj:#x}>[number of indexes: {len(_iset(R, obj))} "
                        f"(in {len(parts)} ranges), indexes: ({' '.join(parts)})]"))


@_new("NSMutableIndexSet", "addIndex:")
def _miset_add(R, obj, sel):
    _iset(R, obj).add(R.x(2))


@_new("NSMutableIndexSet", "addIndexes:")
def _miset_add_set(R, obj, sel):
    _iset(R, obj).update(_indexes(R, R.x(2)))


@_new("NSMutableIndexSet", "addIndexesInRange:")
def _miset_add_range(R, obj, sel):
    _iset(R, obj).update(_rng(R.x(2), R.x(3)))


@_new("NSMutableIndexSet", "removeIndex:")
def _miset_remove(R, obj, sel):
    _iset(R, obj).discard(R.x(2))


@_new("NSMutableIndexSet", "removeIndexes:")
def _miset_remove_set(R, obj, sel):
    _iset(R, obj).difference_update(_indexes(R, R.x(2)))


@_new("NSMutableIndexSet", "removeIndexesInRange:")
def _miset_remove_range(R, obj, sel):
    _iset(R, obj).difference_update(_rng(R.x(2), R.x(3)))


@_new("NSMutableIndexSet", "removeAllIndexes")
def _miset_clear(R, obj, sel):
    _iset(R, obj).clear()


@_new("NSMutableIndexSet", "shiftIndexesStartingAtIndex:by:")
def _miset_shift(R, obj, sel):
    s = _iset(R, obj)
    start, delta = R.x(2), signed(R.x(3))
    moved = {i + delta for i in s if i >= start and i + delta >= 0}
    kept = {i for i in s if i < start and not (delta < 0 and i >= start + delta)}
    s.clear()
    s.update(kept | moved)


# ======================================================================= NSObject's scripting comparisons

@_new("NSObject", "isEqualTo:", "isNotEqualTo:")
def _obj_is_equal_to(R, obj, sel):
    same = _equal(R, obj, R.x(2))
    R.ret(1 if same == (sel == "isEqualTo:") else 0)


# ======================================================================= compiler-emitted constant literals

# Newer compilers emit @[...], @{...} and number literals as static objects in the binary's
# __objc_arrayobj / __objc_dictobj / __objc_intobj / __objc_doubleobj / __objc_floatobj sections, whose
# isa is one of these classes; load_constant_literals gives each its Python state when the image loads.
for _n, _s in (("NSConstantArray", "NSArray"), ("NSConstantDictionary", "NSDictionary"),
               ("NSConstantIntegerNumber", "NSNumber"), ("NSConstantDoubleNumber", "NSNumber"),
               ("NSConstantFloatNumber", "NSNumber")):
    host_class(_n, _s)


def load_constant_literals(R: Runtime, sections: dict) -> None:
    import struct
    m = R.m

    def each(name: str, size: int):
        if name in sections:
            addr, total = sections[name]
            for off in range(0, total - size + 1, size):
                yield addr + off

    for obj in each("__objc_intobj", 24):
        enc_ptr, value = struct.unpack("<Qq", m.read(obj + 8, 16))
        kind = m.cstr(enc_ptr).decode("latin-1")[:1] if enc_ptr else "q"
        R.state[obj] = (value, kind or "q")
    for obj in each("__objc_doubleobj", 16):
        R.state[obj] = (struct.unpack("<d", m.read(obj + 8, 8))[0], "d")
    for obj in each("__objc_floatobj", 16):
        R.state[obj] = (struct.unpack("<f", m.read(obj + 8, 4))[0], "f")
    # arrays before dictionaries; elements may be strings, numbers or other constant objects
    for obj in each("__objc_arrayobj", 24):
        count, items = struct.unpack("<QQ", m.read(obj + 8, 16))
        R.state[obj] = [m.u64(items + 8 * i) for i in range(count)] if count and items else []
    for obj in each("__objc_dictobj", 40):
        _options, count, keys, values = struct.unpack("<QQQQ", m.read(obj + 8, 32))
        entries: Dict = {}
        for i in range(count):
            k, v = m.u64(keys + 8 * i), m.u64(values + 8 * i)
            if k and v:
                entries[py_value(R, k)] = (k, v)
        R.state[obj] = entries

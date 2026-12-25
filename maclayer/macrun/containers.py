"""Arrays, sets and dictionaries that Python and the program share.

Python keeps an array as a list of its objects' addresses (Items), a set or dictionary as a dict by its keys' values (Table). The
program's half is compiled code (tools/macrun-collections/collections.c), which wants the elements in the program's memory: an
object is "laid out" there once that is worth it. After that either side may change it:

- the program sets CHANGED in the object's flags; ObjectState reads the elements back when Python next asks for the object;
- a change on Python's side takes the elements back (the flags become 0), until the program's half asks for them again.

An object in the program's memory: its class; flags; where the elements are; how many; room for how many; a count of changes. For
a table the elements are keys, followed by as many hashes, an index of twice as many 32 bit places, and a dictionary's values."""

from __future__ import annotations

import struct
from typing import Optional

LAID, CHANGED = 1, 2
MASK = 0xFFFFFFFFFFFFFFFF
FACTOR = 0x9E3779B97F4A7C15
INVERSE = pow(FACTOR, -1, 1 << 64)
_HEAD = struct.Struct("<5Q")                               # flags, elements, count, room, changes
EXTRA = 40                                                 # what such an object needs besides its class
ARRAYS, SETS = ("NSArray", "NSMutableArray"), ("NSSet", "NSMutableSet")
DICTIONARIES = ("NSDictionary", "NSMutableDictionary")
SHARED = {*ARRAYS, *SETS, *DICTIONARIES}
VALUES = {"NSString", "NSNumber", "NSURL", "NSUUID", "NSIndexPath", "NSDate", "__NSTaggedDate", "NSData", "NSArray", "NSSet", "NSDictionary"}
STRING, ITSELF, OWN, OTHER, COUNTED, CHANGES = 1, 2, 3, 4, 8, 16


def mixed(h: int) -> int:
    h = h * FACTOR & MASK
    return h ^ h >> 32


def unmixed(h: int) -> int:
    return (h ^ h >> 32) * INVERSE & MASK


def text_hash(data: bytes) -> int:
    n = h = len(data)
    whole = n & ~7
    for (word,) in struct.iter_unpack("<Q", data[:whole]):
        h = mixed(h ^ word)
    if n > whole:
        h = mixed(h ^ int.from_bytes(data[whole:], "little"))
    return mixed(h)


def key_hash(value, obj: int) -> int:
    """The hash that the program's half has for a key: value is what foundation.py_value makes of the object."""
    kind = value[0]
    if kind == "s":
        text = value[1]
        plain = text.isascii() and "\0" not in text
        return text_hash(text.encode("ascii") if plain else text.encode("utf-16-le", "surrogatepass"))
    if kind == "g":
        return mixed(value[1]._hash)
    if kind == "o":
        return mixed(obj >> 4)
    return mixed(hash(value) & MASK)


class _Shared:
    """What Items and Table have in common."""

    __slots__ = ()

    def begin(self, m, obj: int) -> None:
        self.m, self.obj, self.laid, self.reads = m, obj, False, 0

    def wanted(self) -> bool:
        """The program's half asks for the elements: worth it once it has asked often enough for how many there are."""
        self.reads += 1
        return self.reads > len(self) // self.WORTH

    def take_back(self) -> None:
        self.laid, self.reads = False, 0
        flags, items, count, room, changes = _HEAD.unpack(self.m.read(self.obj + 8, 40))
        self.m.write(self.obj + 8, _HEAD.pack(0, items, count, room, changes + 1))

    def _room(self, need: int, words: int, table: bool) -> tuple:
        """(where the elements go, how many fit, changes), with a new block if the old one is too small."""
        m = self.m
        _flags, items, _count, room, changes = _HEAD.unpack(m.read(self.obj + 8, 40))
        if need and (room < need or not items):
            if items:
                self._give(items)
            room = max(8, 1 << (need - 1).bit_length()) if table else max(4, need + (need >> 1))
            items = m.libc.malloc_(8 * words * room + 8) + 8
            m.put_u64(items - 8, 0)                        # (the compiled half's blocks have a number there: which list they are of)
        return items, room, changes

    def _give(self, items: int) -> None:
        if self.m.u64(items - 8) == 0:
            self.m.libc.free_(items - 8)


class Items(list, _Shared):
    """The elements of an array."""

    __slots__ = ("m", "obj", "laid", "reads")
    WORTH = 256                                            # (this many elements cost as much as asking Python once)

    def __init__(self, items=(), m=None, obj: int = 0):
        super().__init__(items)
        self.begin(m, obj)

    def lay_out(self) -> None:
        n = len(self)
        items, room, changes = self._room(n, 1, False)
        if n:
            self.m.write(items, struct.pack(f"<{n}Q", *self))
        self.m.write(self.obj + 8, _HEAD.pack(LAID, items, n, room, changes))
        self.laid = True

    def refresh(self) -> None:
        m = self.m
        if m.u64(self.obj + 8) & CHANGED:
            n = m.u64(self.obj + 24)
            _set_items(self, slice(None), struct.unpack(f"<{n}Q", m.read(m.u64(self.obj + 16), 8 * n)) if n else ())
            m.put_u64(self.obj + 8, LAID)


_set_items = list.__setitem__


class Table(dict, _Shared):
    """A set (value of an object -> the object) or a dictionary (value of a key -> (key, object))."""

    __slots__ = ("m", "obj", "laid", "reads", "R", "pairs")
    WORTH = 8

    def __init__(self, entries=(), R=None, obj: int = 0, pairs: bool = False):
        super().__init__(entries)
        self.begin(R.m, obj)
        self.R, self.pairs = R, pairs

    def lay_out(self) -> None:
        n = len(self)
        if not n:
            items, room, changes = self._room(0, 0, True)
            if items:                                       # (an empty table that has room has a clear index)
                self.m.write(items + 16 * room, bytes(8 * room))
        else:
            items, room, changes = self._room(n, 4 if self.pairs else 3, True)
            keys = [e[0] for e in self.values()] if self.pairs else list(self.values())
            hashes = [key_hash(v, k) for v, k in zip(self, keys)]
            index, mask = [0] * (2 * room), 2 * room - 1
            for at, h in enumerate(hashes, 1):
                i = h & mask
                while index[i]:
                    i = i + 1 & mask
                index[i] = at
            m = self.m
            m.write(items, struct.pack(f"<{n}Q", *keys))
            m.write(items + 8 * room, struct.pack(f"<{n}Q", *hashes))
            m.write(items + 16 * room, struct.pack(f"<{2 * room}I", *index))
            if self.pairs:
                m.write(items + 24 * room, struct.pack(f"<{n}Q", *(e[1] for e in self.values())))
        self.m.write(self.obj + 8, _HEAD.pack(LAID, items, n, room, changes))
        self.laid = True

    def refresh(self) -> None:
        m = self.m
        if not m.u64(self.obj + 8) & CHANGED:
            return
        _flags, items, n, room, _changes = _HEAD.unpack(m.read(self.obj + 8, 40))
        m.put_u64(self.obj + 8, LAID)
        known = {(e[0] if self.pairs else e): v for v, e in dict.items(self)}
        keys = struct.unpack(f"<{n}Q", m.read(items, 8 * n)) if n else ()
        hashes = struct.unpack(f"<{n}Q", m.read(items + 8 * room, 8 * n)) if n else ()
        fresh = [known.get(k) or self._value_of(k, h) for k, h in zip(keys, hashes)]
        entries = zip(keys, struct.unpack(f"<{n}Q", m.read(items + 24 * room, 8 * n)) if n else ()) if self.pairs else keys
        dict.clear(self)
        dict.update(self, zip(fresh, entries))

    def _value_of(self, key: int, h: int):
        from .foundation import GuestKey, py_value

        if self.R.kind_of(self.R.m.u64(key) & 0x00007FFFFFFFFFF8) & 7 == OWN:
            return ("g", GuestKey(self.R, key, unmixed(h)))      # (its hash is known: no need to ask the program)
        return py_value(self.R, key)


def _changing(base: type, name: str):
    plain = getattr(base, name)

    def change(self, *args, **kw):
        if self.laid:
            self.take_back()
        return plain(self, *args, **kw)

    change.__name__ = name
    return change


for _name in ("append", "extend", "insert", "pop", "remove", "clear", "sort", "reverse", "__setitem__", "__delitem__", "__iadd__", "__imul__"):
    setattr(Items, _name, _changing(list, _name))
for _name in ("__setitem__", "__delitem__", "clear", "pop", "popitem", "update", "__ior__"):
    setattr(Table, _name, _changing(dict, _name))


def _setdefault(self, key, default=None):
    if key in self:
        return dict.__getitem__(self, key)
    self[key] = default
    return default


Table.setdefault = _setdefault


# ======================================================================= the program's half

# in the order of the C code's list of ways: its name there, the classes, the messages it answers
STRINGS = ("NSString", "__NSCFConstantString")
WAYS = (
    ("array_count", ARRAYS, "count"), ("array_at", ARRAYS, "objectAtIndex: objectAtIndexedSubscript:"), ("array_first", ARRAYS, "firstObject"),
    ("array_last", ARRAYS, "lastObject"), ("array_add", ARRAYS[1:], "addObject:"), ("array_insert", ARRAYS[1:], "insertObject:atIndex:"),
    ("array_remove_at", ARRAYS[1:], "removeObjectAtIndex:"), ("array_remove_last", ARRAYS[1:], "removeLastObject"),
    ("array_clear", ARRAYS[1:], "removeAllObjects"), ("array_replace", ARRAYS[1:], "replaceObjectAtIndex:withObject:"),
    ("array_set_at", ARRAYS[1:], "setObject:atIndexedSubscript:"), ("array_contains", ARRAYS, "containsObject:"),
    ("array_index_of", ARRAYS, "indexOfObject:"), ("array_same_as", ARRAYS, "indexOfObjectIdenticalTo:"),
    ("array_next", ARRAYS, "countByEnumeratingWithState:objects:count:"), ("array_each", ARRAYS, "enumerateObjectsUsingBlock:"),
    ("set_count", SETS, "count"), ("set_contains", SETS, "containsObject:"), ("set_member", SETS, "member:"), ("set_add", SETS[1:], "addObject:"),
    ("set_remove", SETS[1:], "removeObject:"), ("set_clear", SETS[1:], "removeAllObjects"),
    ("set_next", SETS, "countByEnumeratingWithState:objects:count:"), ("set_each", SETS, "enumerateObjectsUsingBlock:"),
    ("set_equal", SETS, "isEqualToSet: isEqual:"),
    ("dict_count", DICTIONARIES, "count"), ("dict_get", DICTIONARIES, "objectForKey: objectForKeyedSubscript:"),
    ("dict_put", DICTIONARIES[1:], "setObject:forKey: setObject:forKeyedSubscript:"), ("dict_drop", DICTIONARIES[1:], "removeObjectForKey:"),
    ("dict_clear", DICTIONARIES[1:], "removeAllObjects"), ("dict_next", DICTIONARIES, "countByEnumeratingWithState:objects:count:"),
    ("dict_each", DICTIONARIES, "enumerateKeysAndObjectsUsingBlock:"), ("string_hash", STRINGS, "hash"),
    ("array_new", ARRAYS, "+array"), ("array_make", ARRAYS, "+arrayWithObjects:count:"), ("array_with", ARRAYS, "+arrayWithObject:"),
    ("array_copy", ARRAYS, "copy copyWithZone:"), ("array_mutable", ARRAYS, "mutableCopy mutableCopyWithZone:"),
    ("array_plus", ARRAYS, "arrayByAddingObject:"), ("array_part", ARRAYS, "subarrayWithRange:"), ("array_extend", ARRAYS[1:], "addObjectsFromArray:"),
    ("array_equal", ARRAYS, "isEqualToArray: isEqual:"), ("array_init", ARRAYS, "init"),
    ("array_sorted", ARRAYS, "sortedArrayUsingComparator:"), ("array_sort", ARRAYS[1:], "sortUsingComparator:"),
    ("array_sorted_by", ARRAYS, "sortedArrayUsingSelector:"), ("array_sort_by", ARRAYS[1:], "sortUsingSelector:"),
    ("set_new", SETS, "+set"), ("set_make", SETS, "+setWithObjects:count:"), ("set_with", SETS, "+setWithObject:"),
    ("set_copy", SETS, "copy copyWithZone:"), ("set_mutable", SETS, "mutableCopy mutableCopyWithZone:"), ("set_plus", SETS, "setByAddingObject:"),
    ("set_union", SETS[1:], "unionSet: addObjectsFromArray:"), ("set_minus", SETS[1:], "minusSet:"), ("set_intersect", SETS[1:], "intersectSet:"),
    ("set_all", SETS, "allObjects"), ("set_passing", SETS, "objectsPassingTest:"), ("set_init", SETS, "init"),
    ("dict_new", DICTIONARIES, "+dictionary"), ("dict_make", DICTIONARIES, "+dictionaryWithObjects:forKeys:count:"),
    ("dict_copy", DICTIONARIES, "copy copyWithZone:"), ("dict_mutable", DICTIONARIES, "mutableCopy mutableCopyWithZone:"),
    ("dict_keys", DICTIONARIES, "allKeys"), ("dict_values", DICTIONARIES, "allValues"),
    ("dict_extend", DICTIONARIES[1:], "addEntriesFromDictionary:"), ("dict_init", DICTIONARIES, "init"),
    ("string_bytes", STRINGS, "_fastCStringContents: _fastUTF8StringContents:"), ("string_length", STRINGS, "length"),
    ("string_equal", STRINGS, "isEqualToString: isEqual:"), ("character_member", ("NSCharacterSet", "NSMutableCharacterSet"), "longCharacterIsMember:"))


def link(sending) -> None:
    """Joins the two halves, if the program has the compiled one: tells it where Python's methods are, and the messages where its are."""
    R, m = sending.R, sending.m
    ways = m.exported.get("_maclayer_ways")
    if ways is None:
        return
    slow = []
    for name, classes, messages in WAYS:
        plus = messages.startswith("+")                    # methods of the class
        selectors = messages.lstrip("+").split()
        whose = [(c, R.host(c).meta if plus else R.host(c)) for c in classes]
        slow.append(sending.entry_for(R.lookup(whose[-1][1], selectors[0])[1]))
        for c, k in whose:
            for sel in selectors:
                if R.lookup(k, sel) is not None:
                    sending.native[("+" + c if plus else c, sel)] = m.exported["_maclayer_" + name]
    words = [*slow, R.host("NSString").addr, R.host("__NSCFConstantString").addr, R.sel("hash"), R.sel("isEqual:"), R.sel("copy"), R.sel("copyWithZone:"),
             *(R.host(c).addr for c in (*ARRAYS, *SETS, *DICTIONARIES))]
    m.write(ways, struct.pack(f"<{len(words)}Q", *words))
    sending.kinds = m.exported["_maclayer_kinds"]
    root = R.host("NSObject")
    if R.lookup(root, "copy") is not None:
        sending.everywhere[(R.lookup(root, "copy")[1], "copy")] = m.exported["_maclayer_object_copy"]


def found(R, obj: int, name: str):
    """What Python has from now on for a collection that the program's half has made, or that nobody has given anything."""
    v = Items((), R.m, obj) if name in ARRAYS else Table((), R, obj, name in DICTIONARIES)
    if R.m.u64(obj + 8) & LAID:
        v.laid = True
        R.m.put_u64(obj + 8, LAID | CHANGED)
        v.refresh()
    return v


def adopt(R, obj, value) -> Optional[object]:
    """What ObjectState keeps for a list or dict that is given to an object: one that is shared, if it is of these classes."""
    try:
        name = R.class_of(obj).name
    except Exception:  # noqa: BLE001 - some other kind of key
        return None
    if type(value) is list:
        return Items(value, R.m, obj) if name in ARRAYS else None
    if name in SETS or name in DICTIONARIES:
        return Table(value, R, obj, name in DICTIONARIES)
    return None

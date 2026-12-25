"""Key-value observing: key paths, keys that depend on other keys, collections and controllers.

An observation is a chain of steps, one per key of its path. Every step is registered under
(object, key) and holds the steps below it: the rest of the path from the key's present value, and one
for each key path the class says the key depends on (+keyPathsForValuesAffectingValueForKey:). When a
key changes, the steps below are built again from the new value, and the news travels up to the
observation, which sends -observeValueForKeyPath:ofObject:change:context:.

Some objects stand for others: an array (observing "arrangedObjects.name" watches every element), a
controller's selection, the values of NSUserDefaultsController. `STAND_INS` tells what to watch instead.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import _indexes, _items, new_dictionary, new_index_set
from .objc import Runtime, classmethod_, host_class, method

NEW, OLD, INITIAL, PRIOR = 1, 2, 4, 8                     # NSKeyValueObservingOptions
SETTING, INSERTION, REMOVAL, REPLACEMENT = 1, 2, 3, 4     # NSKeyValueChange

# host class name -> f(R, object, key): the objects whose key is watched in this object's place
STAND_INS: Dict[str, Callable] = {}


def registry(R: Runtime) -> dict:
    """(object, key) -> the steps that watch it."""
    return R.data_cells.setdefault("kvo", {})


def _observations(R: Runtime) -> dict:
    return R.data_cells.setdefault("kvo_observations", {})    # object -> [Observation]


def observed(R: Runtime, obj: int, key: str) -> bool:
    return bool(registry(R).get((obj, key)))


class Change:
    """What happened to a key: its kind and, for a change inside a collection, where."""
    __slots__ = ("kind", "indexes", "old", "new")

    def __init__(self, kind: int = SETTING, indexes: Optional[List[int]] = None, old=None, new=None):
        self.kind, self.indexes, self.old, self.new = kind, indexes, old, new


def _affecting(R: Runtime, obj: int, key: str) -> List[str]:
    """The key paths a key's value depends on."""
    c = R.class_of(obj)
    cache = R.data_cells.setdefault("kvo_affecting", {})
    paths = cache.get((c.addr, key))
    if paths is None:
        cache[(c.addr, key)] = []                         # (a class that asks about itself)
        found = R.send(c.addr, "keyPathsForValuesAffectingValueForKey:", new_string(R, key)) \
            if R.responds(c.addr, "keyPathsForValuesAffectingValueForKey:") else 0
        paths = cache[(c.addr, key)] = [p for p in (py_str(R, i) for i in _items(R, found)) if p and p != key]
    return paths


class Step:
    """Watches one key path from one object on."""
    __slots__ = ("parts", "tell", "at", "below", "rest", "dependent")

    def __init__(self, R: Runtime, obj: int, parts: List[str], tell: Callable, depth: int = 0):
        self.parts, self.tell = parts, tell
        self.at: List[Tuple[int, str]] = []
        self.rest: List[Step] = []                        # the rest of the path, from the value
        self.dependent: List[Step] = []                   # what the key depends on
        self.below: List[Step] = []                       # an array's elements, a stand-in's objects
        if obj and parts and depth < 24:
            self._attach(R, obj, depth)

    def _attach(self, R: Runtime, obj: int, depth: int) -> None:
        parts = self.parts
        if R.is_kind(obj, "NSArray") or R.is_kind(obj, "NSSet"):
            while parts and parts[0].startswith("@"):
                parts = parts[1:]
            if parts:
                self.below = [Step(R, o, parts, self.tell, depth + 1) for o in _items(R, obj) if o]
            return
        for name, stands_for in STAND_INS.items():
            if R.is_kind(obj, name):
                self.below = [Step(R, o, parts, self.tell, depth + 1) for o in stands_for(R, obj, parts[0]) if o]
                return
        key = parts[0]
        registry(R).setdefault((obj, key), []).append(self)
        self.at.append((obj, key))
        wrap_setter(R, obj, key)

        def changed(prior: bool, change: Change) -> None:
            if prior:
                self.tell(True, change)
            else:
                self.changed(R, change)

        self.dependent = [Step(R, obj, path.split("."), changed, depth + 1) for path in _affecting(R, obj, key)]
        self._follow(R, depth)

    def _follow(self, R: Runtime, depth: int = 0) -> None:
        if len(self.parts) > 1:
            obj, key = self.at[0]
            value = R.send(obj, "valueForKey:", new_string(R, key))
            self.rest = [Step(R, value, self.parts[1:], self.tell, depth + 1)] if value else []

    def changed(self, R: Runtime, change: Change) -> None:
        if len(self.parts) > 1:
            for s in self.rest:
                s.detach(R)
            self._follow(R)
            change = Change()                             # the end of the path was set, as far as one can tell
        self.tell(False, change)

    def detach(self, R: Runtime) -> None:
        for place in self.at:
            steps = registry(R).get(place)
            if steps and self in steps:
                steps.remove(self)
                if not steps:
                    del registry(R)[place]
        for s in self.rest + self.dependent + self.below:
            s.detach(R)
        self.at, self.rest, self.dependent, self.below = [], [], [], []


class Observation:
    """One -addObserver:forKeyPath:options:context:, or one of maclayer's own (with `call`)."""

    def __init__(self, R: Runtime, obj: int, path: str, observer: int = 0, options: int = 0, context: int = 0,
                 call: Optional[Callable] = None):
        self.R, self.obj, self.path = R, obj, path
        self.observer, self.options, self.context, self.call = observer, options, context, call
        self.old: Optional[int] = None
        self.live = True
        self.step = Step(R, obj, path.split("."), self._news)
        _observations(R).setdefault(obj, []).append(self)

    def value(self) -> int:
        return self.R.send(self.obj, "valueForKeyPath:", new_string(self.R, self.path))

    def _news(self, prior: bool, change: Change) -> None:
        if not self.live:
            return
        if prior:
            if self.options & OLD and change.kind == SETTING:
                self.old = self.value()
            if self.options & PRIOR:
                self.send(change, True)
            return
        self.send(change)
        self.old = None

    def send(self, change: Change, prior: bool = False) -> None:
        R = self.R
        if self.call is not None:
            self.call()
            return
        if not R.responds(self.observer, "observeValueForKeyPath:ofObject:change:context:"):
            return
        info = [("kind", new_number(R, change.kind))]
        null = R.send(R.host("NSNull").addr, "null")
        if change.indexes is not None:
            info.append(("indexes", new_index_set(R, change.indexes)))
            if self.options & OLD and change.old is not None:
                info.append(("old", new_array(R, change.old)))
            if self.options & NEW and change.new is not None and not prior:
                info.append(("new", new_array(R, change.new)))
        else:
            if self.options & OLD and self.old is not None:
                info.append(("old", self.old or null))
            if self.options & NEW and not prior:
                info.append(("new", self.value() or null))
        if prior:
            info.append(("notificationIsPrior", new_number(R, 1, "c")))
        R.send(self.observer, "observeValueForKeyPath:ofObject:change:context:", new_string(R, self.path), self.obj,
               new_dictionary(R, [(new_string(R, k), v) for k, v in info]), self.context)

    def stop(self) -> None:
        self.live = False
        self.step.detach(self.R)
        mine = _observations(self.R).get(self.obj, [])
        if self in mine:
            mine.remove(self)


def observe(R: Runtime, obj: int, path: str, call: Callable) -> Observation:
    """Run `call` whenever the value at a key path changes."""
    return Observation(R, obj, path, call=call)


# ======================================================================= telling

def _pending(R: Runtime) -> dict:
    return R.data_cells.setdefault("kvo_pending", {})     # (object, key) -> how many willChange are open


def will_change(R: Runtime, obj: int, key: str, change: Optional[Change] = None) -> None:
    steps = registry(R).get((obj, key))
    if not steps:
        return
    pending = _pending(R)
    pending[(obj, key)] = pending.get((obj, key), 0) + 1
    if pending[(obj, key)] == 1:                          # (nested: setValue:forKey: calling the setter)
        for s in list(steps):
            s.tell(True, change or Change())


def did_change(R: Runtime, obj: int, key: str, change: Optional[Change] = None) -> None:
    pending = _pending(R)
    n = pending.get((obj, key), 0)
    if n > 1:
        pending[(obj, key)] = n - 1
        return
    pending.pop((obj, key), None)
    for s in list(registry(R).get((obj, key), ())):
        if s.at:                                          # (one that an earlier observer took away)
            s.changed(R, change or Change())


def wrap_setter(R: Runtime, obj: int, key: str) -> None:
    """Automatic notification: an observed key's setter, and the methods that change its collection (the
    program's own), are wrapped so that a plain `obj.key = v` or -insertObject:in<Key>AtIndex: is announced
    as Foundation's isa-swizzled subclass would. Unobserved instances pass straight through."""
    c, name = R.class_of(obj), key[:1].upper() + key[1:]
    calls = [f"set{name}:", f"insertObject:in{name}AtIndex:", f"insert{name}:atIndexes:", f"removeObjectFrom{name}AtIndex:",
             f"remove{name}AtIndexes:", f"replaceObjectIn{name}AtIndex:withObject:", f"replace{name}AtIndexes:with{name}:",
             f"add{name}Object:", f"remove{name}Object:", f"add{name}:", f"remove{name}:", f"intersect{name}:"]
    found = [(sel, R.lookup(c, sel)) for sel in calls]
    found = [(sel, orig) for sel, orig in found if orig is not None and not getattr(orig[1], "kvo_wrapper", False)]
    if not found or not R.send(c.addr, "automaticallyNotifiesObserversForKey:", new_string(R, key)) & 0xFF:
        return
    for sel, orig in found:
        _wrap(R, c, sel, orig, key)
    R.cache.clear()


def _announcement(R: Runtime, sel: str, key: str):
    """(kind, indexes) of what a collection method is about to do, None for a plain change of the value."""
    if sel.startswith("insertObject:in"):
        return INSERTION, [R.x(3)]
    if sel.startswith("removeObjectFrom") and sel.endswith("AtIndex:"):
        return REMOVAL, [R.x(2)]
    if sel.startswith("replaceObjectIn"):
        return REPLACEMENT, [R.x(2)]
    if sel.startswith("insert"):
        return INSERTION, _indexes(R, R.x(3))
    if sel.endswith("AtIndexes:"):
        return REMOVAL, _indexes(R, R.x(2))
    if "AtIndexes:with" in sel:
        return REPLACEMENT, _indexes(R, R.x(2))
    return None


def _types(R: Runtime, imp: int) -> str:
    at = R.imp_type_ptrs.get(imp)
    return R.m.cstr(at).decode("latin-1") if at else ""


def _wrap(R: Runtime, c, sel: str, orig, key: str) -> None:
    def wrapper(R, obj, sel, orig=orig, key=key):
        m = R.m
        # (the first register is not read: retaining the new value, which a method that keeps it does first, leaves that in it)
        xs, ds = (obj, *(m.x(i) for i in range(1, 8))), tuple(m.d(i) for i in range(8))
        if not observed(R, obj, key) or not sel.startswith("set") and _pending(R).get((obj, key)):
            if orig[0] == "guest":                        # (or it is being announced already)
                m.call_method(orig[1], xs, ds, _types(R, orig[1]))
            else:
                orig[1](R, obj, sel)
            return
        what = _announcement(R, sel, key)
        where = new_index_set(R, what[1]) if what else 0
        if what:
            R.send(obj, "willChange:valuesAtIndexes:forKey:", what[0], where, new_string(R, key))
        else:
            R.send(obj, "willChangeValueForKey:", new_string(R, key))
        if orig[0] == "guest":
            m.call_method(orig[1], xs, ds, _types(R, orig[1]))
        else:
            for i, x in enumerate(xs):                    # the observers may have been called
                m.set_x(i, x)
            for i, d in enumerate(ds):
                m.set_d(i, d)
            orig[1](R, obj, sel)
        if what:
            R.send(obj, "didChange:valuesAtIndexes:forKey:", what[0], where, new_string(R, key))
        else:
            R.send(obj, "didChangeValueForKey:", new_string(R, key))

    wrapper.kvo_wrapper, wrapper.wrapped = True, orig
    c.methods[sel] = ("host", wrapper)


@method("NSObject", "willChangeValueForKey:")
def _will(R, obj, sel):
    will_change(R, obj, py_str(R, R.x(2)))


@method("NSObject", "didChangeValueForKey:")
def _did(R, obj, sel):
    key = py_str(R, R.x(2))
    if key in ("isFinished", "finished", "isReady", "ready") and ("op", obj) in R.state:
        from .foundation_operation import changed
        changed(R, obj)                                   # NSOperationQueue watches its operations this way
    did_change(R, obj, key)


@method("NSObject", "willChange:valuesAtIndexes:forKey:", "didChange:valuesAtIndexes:forKey:")
def _collection_change(R, obj, sel):
    kind, at, key = R.x(2), sorted(_indexes(R, R.x(3))), py_str(R, R.x(4))
    if not observed(R, obj, key):
        return
    before = sel.startswith("will")
    items = _items(R, R.send(obj, "valueForKey:", new_string(R, key)))
    there = [items[i] for i in at if i < len(items)]
    olds = R.data_cells.setdefault("kvo_old_items", {})
    if before:
        if kind != INSERTION:
            olds[(obj, key)] = there
        will_change(R, obj, key, Change(kind, at, there if kind != INSERTION else None))
    else:
        did_change(R, obj, key, Change(kind, at, olds.pop((obj, key), None), there if kind != REMOVAL else None))


@method("NSObject", "willChangeValueForKey:withSetMutation:usingObjects:")
def _will_set(R, obj, sel):
    will_change(R, obj, py_str(R, R.x(2)))


@method("NSObject", "didChangeValueForKey:withSetMutation:usingObjects:")
def _did_set(R, obj, sel):
    did_change(R, obj, py_str(R, R.x(2)))


@classmethod_("NSObject", "automaticallyNotifiesObserversForKey:")
def _automatic(R, cls, sel):
    key = py_str(R, R.x(2))
    own = "automaticallyNotifiesObserversOf" + key[:1].upper() + key[1:]
    R.ret(R.send(cls, own) & 0xFF if R.responds(cls, own) else 1)


@classmethod_("NSObject", "keyPathsForValuesAffectingValueForKey:")
def _affecting_default(R, cls, sel):
    key = py_str(R, R.x(2))
    own = "keyPathsForValuesAffecting" + key[:1].upper() + key[1:]
    old = R.data_cells.get("kvo_dependent", {}).get((cls, key))
    if R.responds(cls, own):
        return R.ret(R.send(cls, own))
    R.ret(R.send(R.host("NSSet").addr, "setWithArray:", old or new_array(R, [])))


@classmethod_("NSObject", "setKeys:triggerChangeNotificationsForDependentKey:")
def _dependent_key(R, cls, sel):
    R.data_cells.setdefault("kvo_dependent", {})[(cls, py_str(R, R.x(3)))] = R.x(2)


# ======================================================================= observing

@method("NSObject", "addObserver:forKeyPath:options:context:")
def _add(R, obj, sel):
    observer, path, options, context = R.x(2), py_str(R, R.x(3)), R.x(4), R.x(5)
    o = Observation(R, obj, path, observer, options, context)
    if options & INITIAL:
        o.send(Change())


@method("NSObject", "removeObserver:forKeyPath:", "removeObserver:forKeyPath:context:")
def _remove(R, obj, sel):
    observer, path, context = R.x(2), py_str(R, R.x(3)), R.x(4)
    for o in reversed(_observations(R).get(obj, [])):
        if o.observer == observer and o.path == path and o.call is None and \
                (not sel.endswith("context:") or o.context == context):
            o.stop()
            return


@method("NSArray", "addObserver:toObjectsAtIndexes:forKeyPath:options:context:")
def _add_to_items(R, obj, sel):
    observer, at, path, options, context = R.x(2), _indexes(R, R.x(3)), R.x(4), R.x(5), R.x(6)
    items = _items(R, obj)
    for i in at:
        R.send(items[i], "addObserver:forKeyPath:options:context:", observer, path, options, context)


@method("NSArray", "removeObserver:fromObjectsAtIndexes:forKeyPath:",
        "removeObserver:fromObjectsAtIndexes:forKeyPath:context:")
def _remove_from_items(R, obj, sel):
    observer, at, path, context = R.x(2), _indexes(R, R.x(3)), R.x(4), R.x(5)
    items = _items(R, obj)
    for i in at:
        if sel.endswith("context:"):
            R.send(items[i], "removeObserver:forKeyPath:context:", observer, path, context)
        else:
            R.send(items[i], "removeObserver:forKeyPath:", observer, path)


@method("NSObject", "observeValueForKeyPath:ofObject:change:context:")
def _default_observe(R, obj, sel):
    pass


@method("NSObject", "observationInfo")
def _observation_info(R, obj, sel):
    R.ret(obj if _observations(R).get(obj) else 0)


@method("NSObject", "setObservationInfo:")
def _set_observation_info(R, obj, sel):
    pass


# ======================================================================= -mutableArrayValueForKey:

class LiveList(list):
    """The items of -mutableArrayValueForKey:'s array: always the object's present ones; changing them
    goes through the object's own accessors, and its observers hear of it."""

    def __init__(self, R: Runtime, obj: int, path: str):
        super().__init__()
        self.R, self.obj = R, obj
        self.head, _, self.key = path.rpartition(".")

    def _owner(self) -> int:
        return self.R.send(self.obj, "valueForKeyPath:", new_string(self.R, self.head)) if self.head else self.obj

    def now(self) -> List[int]:
        owner = self._owner()
        return _items(self.R, self.R.send(owner, "valueForKey:", new_string(self.R, self.key))) if owner else []

    def _write(self, new: List[int], kind: int = SETTING, at: Optional[List[int]] = None) -> None:
        R, owner, key = self.R, self._owner(), self.key
        if not owner:
            return
        name = key[:1].upper() + key[1:]
        many = at is not None and len(at) != 1
        insert, inserts = f"insertObject:in{name}AtIndex:", f"insert{name}:atIndexes:"
        remove, removes = f"removeObjectFrom{name}AtIndex:", f"remove{name}AtIndexes:"
        can_insert, can_remove = R.responds(owner, insert) or R.responds(owner, inserts), \
            R.responds(owner, remove) or R.responds(owner, removes)
        if at is None and can_insert and can_remove:      # a new list altogether: take out, put in
            count = len(self.now())
            if count:
                self._write([], REMOVAL, list(range(count)))
            if new:
                self._write(new, INSERTION, list(range(len(new))))
            return
        if kind == REPLACEMENT and can_insert and can_remove:
            kept = [o for i, o in enumerate(new) if i not in at]
            self._write(kept, REMOVAL, at)
            return self._write(new, INSERTION, at)
        if kind in (INSERTION, REMOVAL) and (can_insert if kind == INSERTION else can_remove):
            where = new_index_set(R, at)
            R.send(owner, "willChange:valuesAtIndexes:forKey:", kind, where, new_string(R, key))
            if kind == INSERTION:
                if R.responds(owner, inserts) and (many or not R.responds(owner, insert)):
                    R.send(owner, inserts, new_array(R, [new[i] for i in at]), where)
                else:
                    for i in at:
                        R.send(owner, insert, new[i], i)
            elif R.responds(owner, removes) and (many or not R.responds(owner, remove)):
                R.send(owner, removes, where)
            else:
                for i in reversed(at):
                    R.send(owner, remove, i)
            R.send(owner, "didChange:valuesAtIndexes:forKey:", kind, where, new_string(R, key))
            return
        held = R.send(owner, "valueForKey:", new_string(R, key))
        if not R.responds(owner, f"set{name}:") and held and R.is_kind(held, "NSMutableArray") and \
                isinstance(R.state.get(held), list) and at is not None:
            where = new_index_set(R, at)                  # an instance variable: change its array in place
            R.send(owner, "willChange:valuesAtIndexes:forKey:", kind, where, new_string(R, key))
            R.state[held][:] = new
            R.send(owner, "didChange:valuesAtIndexes:forKey:", kind, where, new_string(R, key))
            return
        R.send(owner, "setValue:forKey:", new_array(R, new, mutable=True), new_string(R, key))

    # reading
    def __iter__(self):
        return iter(self.now())

    def __len__(self):
        return len(self.now())

    def __getitem__(self, i):
        return self.now()[i]

    def __contains__(self, o):
        return o in self.now()

    def __bool__(self):
        return bool(self.now())

    def __eq__(self, other):
        return self.now() == list(other) if isinstance(other, list) else NotImplemented

    __hash__ = None

    def __add__(self, other):
        return self.now() + list(other)

    def index(self, *args):
        return self.now().index(*args)

    def count(self, o):
        return self.now().count(o)

    def copy(self):
        return self.now()

    # writing
    def insert(self, i, o):
        new = self.now()
        i = max(0, min(i, len(new)))
        new.insert(i, o)
        self._write(new, INSERTION, [i])

    def append(self, o):
        new = self.now()
        self._write(new + [o], INSERTION, [len(new)])

    def extend(self, others):
        new, others = self.now(), list(others)
        if others:
            self._write(new + others, INSERTION, list(range(len(new), len(new) + len(others))))

    def __iadd__(self, others):
        self.extend(others)
        return self

    def pop(self, i=-1):
        new = self.now()
        i = i if i >= 0 else i + len(new)
        o = new.pop(i)
        self._write(new, REMOVAL, [i])
        return o

    def remove(self, o):
        self.pop(self.now().index(o))

    def clear(self):
        n = len(self.now())
        if n:
            self._write([], REMOVAL, list(range(n)))

    def __delitem__(self, i):
        new = self.now()
        at = sorted(range(len(new))[i]) if isinstance(i, slice) else [i if i >= 0 else i + len(new)]
        del new[i]
        if at:
            self._write(new, REMOVAL, at)

    def __setitem__(self, i, value):
        old = self.now()
        new = list(old)
        new[i] = value
        if new == old:
            return
        if not isinstance(i, slice):
            return self._write(new, REPLACEMENT, [i if i >= 0 else i + len(new)])
        gone = [n for n, o in enumerate(old) if o not in new]
        if len(new) == len(old) - len(gone) and [o for o in old if o in new] == new:
            return self._write(new, REMOVAL, gone)        # (removeObject: gives the list without it)
        self._write(new)

    def sort(self, **kw):
        new = self.now()
        new.sort(**kw)
        self._write(new)

    def reverse(self):
        self._write(self.now()[::-1])


host_class("NSKeyValueMutableArray", "NSMutableArray")


@method("NSObject", "mutableArrayValueForKey:", "mutableArrayValueForKeyPath:")
def _mutable_array(R, obj, sel):
    path = py_str(R, R.x(2))
    arr = R.alloc(R.host("NSKeyValueMutableArray"))
    R.state[arr] = LiveList(R, obj, path)
    R.ret(arr)


@method("NSObject", "mutableSetValueForKey:", "mutableSetValueForKeyPath:", "mutableOrderedSetValueForKey:")
def _mutable_set(R, obj, sel):
    R.ret(R.send(obj, "valueForKeyPath:", R.x(2)))


# ======================================================================= key-value validation

@method("NSObject", "validateValue:forKey:error:")
def _validate(R, obj, sel):
    value, key, error = R.x(2), py_str(R, R.x(3)), R.x(4)
    own = "validate" + key[:1].upper() + key[1:] + ":error:"
    R.ret(R.send(obj, own, value, error) & 0xFF if R.responds(obj, own) else 1)


@method("NSObject", "validateValue:forKeyPath:error:")
def _validate_path(R, obj, sel):
    value, error = R.x(2), R.x(4)
    head, _, key = py_str(R, R.x(3)).rpartition(".")
    owner = R.send(obj, "valueForKeyPath:", new_string(R, head)) if head else obj
    R.ret(R.send(owner, "validateValue:forKey:error:", value, new_string(R, key), error) & 0xFF if owner else 1)

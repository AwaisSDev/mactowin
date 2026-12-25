"""Controllers between a program's data and its views: NSObjectController, NSArrayController,
NSTreeController (with NSTreeNode) and NSUserDefaultsController, and the markers they answer with.

`selection` is an object that stands for the selected objects: asked for a key it gives the value they
share, or a marker (nothing selected, several values). Observing it observes them (kvo.STAND_INS).
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from . import kvo
from .foundation import new_array, new_string, py_str
from .foundation_collections import _descriptor_cmp, _equal, _indexes, _items, _sorted, new_index_set
from .foundation_objects import _ip, new_index_path
from .foundation_plist import to_plist
from .libsystem import libc
from .nibarchive import ObjectRef
from .objc import _HOST_CLASSES, Runtime, classmethod_, data_provider, host_class, method

NOT_FOUND = 0x7FFFFFFFFFFFFFFF

for _name, _super in (("NSController", "NSObject"), ("NSObjectController", "NSController"),
                      ("NSArrayController", "NSObjectController"), ("NSTreeController", "NSObjectController"),
                      ("NSUserDefaultsController", "NSController"), ("NSDictionaryController", "NSArrayController"),
                      ("NSTreeNode", "NSObject"), ("NSControllerObjectProxy", "NSObject"),
                      ("NSControllerTreeProxy", "NSTreeNode"), ("NSUserDefaultsValues", "NSObject"),
                      ("NSBindingMarker", "NSObject")):
    if _name not in _HOST_CLASSES or _HOST_CLASSES[_name].get("missing"):
        host_class(_name, _super)


# ======================================================================= markers

MARKERS = ("NSMultipleValuesMarker", "NSNoSelectionMarker", "NSNotApplicableMarker")


def marker(R: Runtime, name: str) -> int:
    made = R.data_cells.setdefault("binding_markers", {})
    if name not in made:
        made[name] = R.alloc(R.host("NSBindingMarker"))
        R.state[made[name]] = name
    return made[name]


def marker_name(R: Runtime, obj: int) -> str:
    """Which marker an object is ("" for none)."""
    name = R.state.get(obj) if obj else None
    return name if isinstance(name, str) and name in MARKERS and marker(R, name) == obj else ""


for _name in MARKERS:
    def _marker_cell(R, _n=_name):
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, marker(R, _n))
        return cell
    data_provider("_" + _name)(_marker_cell)


@libc("NSIsControllerMarker")
def _is_marker(L):
    L.ret(1 if marker_name(L.m.objc, L.arg(0)) else 0)


@method("NSBindingMarker", "valueForKey:", "valueForKeyPath:")
def _marker_value(R, obj, sel):
    R.ret(obj)


@method("NSBindingMarker", "setValue:forKey:", "setValue:forKeyPath:")
def _marker_set(R, obj, sel):
    pass


@method("NSBindingMarker", "description")
def _marker_description(R, obj, sel):
    R.ret(new_string(R, {"NSMultipleValuesMarker": "<MULTIPLE VALUES MARKER>", "NSNoSelectionMarker":
                         "<NO SELECTION MARKER>"}.get(marker_name(R, obj), "<NOT APPLICABLE MARKER>")))


# ======================================================================= shared state

class Controller:
    def __init__(self):
        self.content = 0
        self.arranged: List[int] = []                     # array controllers: the objects shown, in order
        self.indexes: List[int] = []                      # and which of them are selected
        self.proxy = 0                                    # what -selection answers
        self.object_class = 0
        self.class_name = ""
        self.filter = self.sort = 0
        self.busy = False                                 # changing its own content
        self.shown = 0                                    # the array -arrangedObjects answers with
        self.flags = {"editable": True, "automaticallyPreparesContent": False, "avoidsEmptySelection": True,
                      "preservesSelection": True, "selectsInsertedObjects": True,
                      "clearsFilterPredicateOnInsertion": True, "alwaysUsesMultipleValuesMarker": False,
                      "automaticallyRearrangesObjects": False, "usesLazyFetching": False}
        # tree controllers
        self.children_path = self.leaf_path = self.count_path = ""
        self.root = 0
        self.paths: List[Tuple[int, ...]] = []            # the selection
        self.watching: List[kvo.Observation] = []


def controller(R: Runtime, obj: int) -> Controller:
    c = R.state.get(("controller", obj))
    if c is None:
        c = R.state[("controller", obj)] = Controller()
    return c


def _tell(R: Runtime, obj: int, keys, change: Callable) -> None:
    for k in keys:
        kvo.will_change(R, obj, k)
    try:
        change()
    finally:
        for k in reversed(keys):
            kvo.did_change(R, obj, k)


def _is(R: Runtime, obj: int, name: str) -> bool:
    return bool(R.is_kind(obj, name))


def commit(R: Runtime, obj: int) -> None:
    """A field being edited that is bound to this controller hands its text over before things move."""
    from .appkit import app_state
    from .appkit_fields import session
    from .bindings import bindings

    for w in list(app_state(R).windows):
        s = session(R, w)
        if s is not None and any(b.observed == obj for (target, _n), b in list(bindings(R).items()) if target == s.v.obj):
            R.send(w, "makeFirstResponder:", 0)


def selected_objects(R: Runtime, obj: int) -> List[int]:
    c = controller(R, obj)
    if _is(R, obj, "NSArrayController"):
        return [c.arranged[i] for i in c.indexes if i < len(c.arranged)]
    if _is(R, obj, "NSTreeController"):
        return [o for o in (_node(R, n).object for n in _selected_nodes(R, obj)) if o]
    return [c.content] if c.content else []


def _content_items(R: Runtime, content: int) -> List[int]:
    if not content:
        return []
    if R.is_kind(content, "NSArray") or R.is_kind(content, "NSSet") or R.is_kind(content, "NSOrderedSet"):
        return _items(R, content)
    return [content]


@method("NSController", "init")
@method("NSObjectController", "initWithContent:")
def _controller_init(R, obj, sel):
    content = R.x(2) if sel == "initWithContent:" else 0
    controller(R, obj)
    if content:
        R.send(obj, "setContent:", content)
    R.ret(obj)


@method("NSController", "commitEditing", "commitEditingAndReturnError:")
def _commit(R, obj, sel):
    from .appkit import app_state, view
    from .appkit_fields import first_responder

    for w in list(app_state(R).windows):                  # a field being edited hands its text over
        first = first_responder(R, w)
        if first and first != w and R.is_kind(first, "NSView") and view(R, first).editable and \
                not R.send(w, "makeFirstResponder:", 0) & 0xFF:
            return R.ret(0)
    R.ret(1)


@method("NSController", "commitEditingWithDelegate:didCommitSelector:contextInfo:")
def _commit_delegate(R, obj, sel):
    delegate, action, info = R.x(2), R.x(3), R.x(4)
    ok = R.send(obj, "commitEditing") & 0xFF
    if delegate and action:
        R.send(delegate, R.sel_name(action), obj, ok, info)


@method("NSController", "discardEditing", "objectDidBeginEditing:", "objectDidEndEditing:")
def _discard(R, obj, sel):
    pass


@method("NSController", "isEditing")
def _editing(R, obj, sel):
    R.ret(0)


@method("NSObjectController", "initWithCoder:")
def _controller_coder(R, obj, sel):
    st = R.state[R.x(2)]
    c, a, text = controller(R, obj), st.arch, st.loader.text
    for key, flag in (("NSEditable", "editable"), ("NSAutomaticallyPreparesContent", "automaticallyPreparesContent"),
                      ("NSAvoidsEmptySelection", "avoidsEmptySelection"), ("NSPreservesSelection", "preservesSelection"),
                      ("NSSelectsInsertedObjects", "selectsInsertedObjects"),
                      ("NSClearsFilterPredicateOnInsertion", "clearsFilterPredicateOnInsertion"),
                      ("NSAutomaticallyRearrangesObjects", "automaticallyRearrangesObjects"),
                      ("NSAlwaysUsesMultipleValuesMarker", "alwaysUsesMultipleValuesMarker")):
        c.flags[flag] = bool(a.get(key))
    c.class_name = text(a.get("NSObjectClassName")) if isinstance(a.get("NSObjectClassName"), ObjectRef) else ""
    for key, attr in (("NSTreeContentChildrenKey", "children_path"), ("NSTreeContentLeafKey", "leaf_path"),
                      ("NSTreeContentCountKey", "count_path")):
        if isinstance(a.get(key), ObjectRef):
            setattr(c, attr, text(a.get(key)))
    R.ret(obj)


@method("NSObjectController", "awakeFromNib")
def _controller_awake(R, obj, sel):
    pass


for _flag in ("editable", "automaticallyPreparesContent", "avoidsEmptySelection", "preservesSelection",
              "selectsInsertedObjects", "clearsFilterPredicateOnInsertion", "alwaysUsesMultipleValuesMarker",
              "automaticallyRearrangesObjects", "usesLazyFetching"):
    def _flag_get(R, obj, sel, _f=_flag):
        R.ret(int(controller(R, obj).flags[_f]))

    def _flag_set(R, obj, sel, _f=_flag):
        controller(R, obj).flags[_f] = bool(R.x(2) & 0xFF)
    method("NSObjectController", "isEditable" if _flag == "editable" else _flag)(_flag_get)
    method("NSObjectController", f"set{_flag[0].upper()}{_flag[1:]}:")(_flag_set)


@method("NSObjectController", "objectClass")
def _object_class(R, obj, sel):
    c = controller(R, obj)
    if not c.object_class:
        found = R.by_name.get(c.class_name) if c.class_name else None
        if (found is None or getattr(found, "missing", False)) and c.class_name in _HOST_CLASSES:
            found = R.host(c.class_name)
        c.object_class = (found or R.host("NSMutableDictionary")).addr
    R.ret(c.object_class)


@method("NSObjectController", "setObjectClass:")
def _set_object_class(R, obj, sel):
    controller(R, obj).object_class = R.x(2)


@method("NSObjectController", "newObject")
def _new_object(R, obj, sel):
    R.ret(R.send(R.send(R.send(obj, "objectClass"), "alloc"), "init"))


@method("NSObjectController", "prepareContent")
def _prepare(R, obj, sel):
    new = R.send(obj, "newObject")
    R.send(obj, "setContent:", new_array(R, [new], mutable=True)
           if _is(R, obj, "NSArrayController") or _is(R, obj, "NSTreeController") else new)


@method("NSObjectController", "content")
def _content(R, obj, sel):
    R.ret(controller(R, obj).content)


@method("NSObjectController", "setContent:")
def _set_content(R, obj, sel):
    c, new = controller(R, obj), R.x(2)

    def change():
        c.content = new
    _tell(R, obj, ("content", "selection", "selectedObjects", "canAdd", "canRemove"), change)


@method("NSObjectController", "selectedObjects")
def _selected(R, obj, sel):
    R.ret(new_array(R, selected_objects(R, obj)))


@method("NSObjectController", "selection")
def _selection(R, obj, sel):
    c = controller(R, obj)
    if not c.proxy:
        c.proxy = R.alloc(R.host("NSControllerObjectProxy"))
        R.state[("proxy-of", c.proxy)] = obj
    R.ret(c.proxy)


@method("NSObjectController", "canAdd", "canInsert")
def _can_add(R, obj, sel):
    R.ret(int(controller(R, obj).flags["editable"]))


@method("NSObjectController", "canRemove")
def _can_remove(R, obj, sel):
    R.ret(int(controller(R, obj).flags["editable"] and bool(selected_objects(R, obj))))


@method("NSObjectController", "add:")
def _add(R, obj, sel):
    R.send(obj, "addObject:", R.send(obj, "newObject"))


@method("NSObjectController", "addObject:")
def _add_object(R, obj, sel):
    R.send(obj, "setContent:", R.x(2))


@method("NSObjectController", "remove:", "removeObject:")
def _remove(R, obj, sel):
    R.send(obj, "setContent:", 0)


@method("NSObjectController", "validateUserInterfaceItem:", "validateMenuItem:")
def _validate(R, obj, sel):
    action = R.sel_name(R.send(R.x(2), "action"))
    asks = {"add:": "canAdd", "insert:": "canInsert", "remove:": "canRemove", "selectNext:": "canSelectNext",
            "selectPrevious:": "canSelectPrevious"}.get(action)
    R.ret(R.send(obj, asks) & 0xFF if asks and R.responds(obj, asks) else 1)


@method("NSObjectController", "managedObjectContext", "entityName", "fetchPredicate", "defaultFetchRequest")
def _no_core_data(R, obj, sel):
    R.ret(0)


@method("NSObjectController", "setManagedObjectContext:", "setEntityName:", "setFetchPredicate:", "fetch:")
def _no_core_data_set(R, obj, sel):
    pass


# ----------------------------------------------------------------------- the object -selection answers

def _proxied(R: Runtime, proxy: int, key: str = "") -> List[int]:
    return selected_objects(R, R.state[("proxy-of", proxy)])


kvo.STAND_INS["NSControllerObjectProxy"] = _proxied


@method("NSControllerObjectProxy", "valueForKey:", "valueForKeyPath:")
def _proxy_value(R, obj, sel):
    path = R.x(2)
    objects = _proxied(R, obj)
    if py_str(R, path) == "@count":
        from .foundation import new_number

        return R.ret(new_number(R, len(objects)))
    if not objects:
        return R.ret(marker(R, "NSNoSelectionMarker"))
    first = R.send(objects[0], "valueForKeyPath:", path)
    several = controller(R, R.state[("proxy-of", obj)]).flags["alwaysUsesMultipleValuesMarker"] and len(objects) > 1
    for o in objects[1:]:
        value = 0 if several else R.send(o, "valueForKeyPath:", path)
        if several or bool(value) != bool(first) or value and not _equal(R, value, first):
            return R.ret(marker(R, "NSMultipleValuesMarker"))
    R.ret(first)


@method("NSControllerObjectProxy", "setValue:forKey:", "setValue:forKeyPath:")
def _proxy_set(R, obj, sel):
    value, path = R.x(2), R.x(3)
    for o in _proxied(R, obj):
        R.send(o, "setValue:forKeyPath:", value, path)


@method("NSControllerObjectProxy", "mutableArrayValueForKey:", "mutableArrayValueForKeyPath:")
def _proxy_mutable(R, obj, sel):
    path, objects = R.x(2), _proxied(R, obj)
    R.ret(R.send(objects[0], "mutableArrayValueForKeyPath:", path) if len(objects) == 1 else 0)


# ======================================================================= NSArrayController

_ARRANGED_KEYS = ("arrangedObjects", "selectionIndexes", "selectionIndex", "selectedObjects", "selection",
                  "canRemove", "canSelectNext", "canSelectPrevious")
_SELECTION_KEYS = _ARRANGED_KEYS[1:]


def _arrange(R: Runtime, obj: int) -> List[int]:
    content = new_array(R, _content_items(R, controller(R, obj).content))
    return _items(R, R.send(obj, "arrangeObjects:", content))


def rearrange(R: Runtime, obj: int, select: Optional[List[int]] = None, keys=()) -> None:
    """The content, filter or order changed; `select`: the objects to select afterwards."""
    c = controller(R, obj)
    if select is None:
        select = selected_objects(R, obj) if c.flags["preservesSelection"] else []
    old_indexes = c.indexes
    new = _arrange(R, obj)

    def change():
        c.arranged, c.shown = new, 0
        wanted = set(select)
        c.indexes = [i for i, o in enumerate(new) if o in wanted]
        if not c.indexes and select and all(R.is_kind(o, "NSDictionary") or R.is_kind(o, "NSString") for o in select):
            c.indexes = [i for i, o in enumerate(new) if any(_equal(R, o, s) for s in select)][:len(select)]
        if not c.indexes and c.flags["avoidsEmptySelection"] and new:
            c.indexes = [min(old_indexes[0], len(new) - 1) if old_indexes else 0]
    _tell(R, obj, tuple(keys) + _ARRANGED_KEYS, change)
    _selection_bound(R, obj, old_indexes)


def _selection_bound(R: Runtime, obj: int, before) -> None:
    from .bindings import bindings, binding_value_changed

    c = controller(R, obj)
    if c.indexes != before and (obj, "selectionIndexes") in bindings(R):
        binding_value_changed(R, obj, "selectionIndexes", new_index_set(R, c.indexes))


def select_indexes(R: Runtime, obj: int, indexes) -> bool:
    c = controller(R, obj)
    new = sorted({i for i in indexes if 0 <= i < len(c.arranged)})
    if not new and c.flags["avoidsEmptySelection"] and c.arranged:
        new = c.indexes[:1] or [0]
    before = c.indexes
    if new == before:
        return False
    commit(R, obj)

    def change():
        c.indexes = new
    _tell(R, obj, _SELECTION_KEYS, change)
    _selection_bound(R, obj, before)
    return True


@method("NSArrayController", "setContent:")
def _array_set_content(R, obj, sel):
    c, new = controller(R, obj), R.x(2)
    c.content = new if not marker_name(R, new) else 0
    rearrange(R, obj, keys=("content",))


@method("NSArrayController", "arrangeObjects:")
def _arrange_objects(R, obj, sel):
    c, items = controller(R, obj), _items(R, R.x(2))
    if c.filter:
        items = [o for o in items if R.send(c.filter, "evaluateWithObject:", o) & 0xFF]
    order = _items(R, c.sort)
    if order:
        items = _sorted(items, _descriptor_cmp(R, order))
    R.ret(new_array(R, items))


@method("NSArrayController", "rearrangeObjects")
def _rearrange(R, obj, sel):
    rearrange(R, obj)


@method("NSArrayController", "arrangedObjects")
def _arranged_objects(R, obj, sel):
    c = controller(R, obj)
    if not c.shown:
        c.shown = new_array(R, c.arranged)
    R.ret(c.shown)


@method("NSArrayController", "filterPredicate", "sortDescriptors")
def _array_order(R, obj, sel):
    c = controller(R, obj)
    R.ret(c.filter if sel == "filterPredicate" else c.sort or new_array(R, []))


@method("NSArrayController", "setFilterPredicate:")
def _set_filter(R, obj, sel):
    new = R.x(2)
    commit(R, obj)
    controller(R, obj).filter = new
    rearrange(R, obj)


@method("NSArrayController", "setSortDescriptors:")
def _set_sort(R, obj, sel):
    from .bindings import bindings, binding_value_changed

    c, new = controller(R, obj), R.x(2)
    if _equal(R, c.sort, new) if c.sort and new else c.sort == new:
        return
    commit(R, obj)
    c.sort = new
    rearrange(R, obj)
    if (obj, "sortDescriptors") in bindings(R):
        binding_value_changed(R, obj, "sortDescriptors", new)


@method("NSArrayController", "selectionIndexes")
def _selection_indexes(R, obj, sel):
    R.ret(new_index_set(R, controller(R, obj).indexes))


@method("NSArrayController", "selectionIndex")
def _selection_index(R, obj, sel):
    R.ret(next(iter(controller(R, obj).indexes), NOT_FOUND))


@method("NSArrayController", "setSelectionIndexes:", "addSelectionIndexes:", "removeSelectionIndexes:")
def _set_selection_indexes(R, obj, sel):
    given, now = set(_indexes(R, R.x(2))) if R.x(2) else set(), set(controller(R, obj).indexes)
    R.ret(int(select_indexes(R, obj, given if sel.startswith("set") else now | given if sel.startswith("add")
                             else now - given)))


@method("NSArrayController", "setSelectionIndex:")
def _set_selection_index(R, obj, sel):
    R.ret(int(select_indexes(R, obj, [R.x(2)] if R.x(2) != NOT_FOUND else [])))


@method("NSArrayController", "setSelectedObjects:", "addSelectedObjects:", "removeSelectedObjects:")
def _set_selected_objects(R, obj, sel):
    c, given = controller(R, obj), _items(R, R.x(2))
    at = {i for i, o in enumerate(c.arranged) if any(o == g or _equal(R, o, g) for g in given)}
    now = set(c.indexes)
    R.ret(int(select_indexes(R, obj, at if sel.startswith("set") else now | at if sel.startswith("add") else now - at)))


@method("NSArrayController", "canSelectNext", "canSelectPrevious")
def _can_step(R, obj, sel):
    c = controller(R, obj)
    if sel == "canSelectNext":
        R.ret(int(bool(c.arranged) and (not c.indexes or c.indexes[-1] < len(c.arranged) - 1)))
    else:
        R.ret(int(bool(c.arranged) and (not c.indexes or c.indexes[0] > 0)))


@method("NSArrayController", "selectNext:", "selectPrevious:")
def _step(R, obj, sel):
    c = controller(R, obj)
    if sel == "selectNext:":
        select_indexes(R, obj, [min(c.indexes[-1] + 1, len(c.arranged) - 1) if c.indexes else 0])
    else:
        select_indexes(R, obj, [max(c.indexes[0] - 1, 0) if c.indexes else len(c.arranged) - 1])


def edit_content(R: Runtime, obj: int, change: Callable) -> None:
    """Change the content array: through the binding it came from, or in place."""
    from .bindings import bindings

    c = controller(R, obj)
    for name in ("contentArray", "content", "contentSet"):
        b = bindings(R).get((obj, name))
        if b is None or not b.observed:
            continue
        if b.transformer(R):
            items = _content_items(R, c.content)
            change(items)
            b.write(R, new_array(R, items, mutable=True))
            c.content = R.send(b.observed, "valueForKeyPath:", new_string(R, b.key_path))
        else:
            change(R.state[R.send(b.observed, "mutableArrayValueForKeyPath:", new_string(R, b.key_path))])
        return
    if c.content and R.is_kind(c.content, "NSMutableArray"):
        kvo.will_change(R, obj, "content")
        change(R.state[c.content])
        kvo.did_change(R, obj, "content")
    else:
        items = _content_items(R, c.content)
        change(items)
        c.content = new_array(R, items, mutable=True)


def insert_objects(R: Runtime, obj: int, new: List[int], at: Optional[int] = None) -> None:
    c = controller(R, obj)
    if c.flags["clearsFilterPredicateOnInsertion"] and c.filter:
        c.filter = 0
    commit(R, obj)
    before = selected_objects(R, obj)
    where = None                                          # behind the object it is to stand after
    if at is not None and at < len(c.arranged):
        content = _content_items(R, c.content)
        where = content.index(c.arranged[at]) if c.arranged[at] in content else None

    def change(items):
        if where is None:
            items.extend(new)
        else:
            for i, o in enumerate(new):
                items.insert(where + i, o)
    edit_content(R, obj, change)
    rearrange(R, obj, select=new if c.flags["selectsInsertedObjects"] else before)


def remove_objects(R: Runtime, obj: int, gone: List[int]) -> None:
    c = controller(R, obj)
    kept = [o for o in selected_objects(R, obj) if o not in gone]

    def change(items):
        for o in gone:
            at = next((i for i, p in enumerate(items) if p == o or _equal(R, p, o)), None)
            if at is not None:
                del items[at]
    edit_content(R, obj, change)
    rearrange(R, obj, select=kept)
    if not c.flags["avoidsEmptySelection"] and not kept:
        select_indexes(R, obj, [])


@method("NSArrayController", "addObject:", "addObjects:")
def _array_add(R, obj, sel):
    insert_objects(R, obj, [R.x(2)] if sel == "addObject:" else _items(R, R.x(2)))


@method("NSArrayController", "insert:")
def _array_insert_new(R, obj, sel):
    at = next(iter(controller(R, obj).indexes), None)
    insert_objects(R, obj, [R.send(obj, "newObject")], at)


@method("NSArrayController", "insertObject:atArrangedObjectIndex:")
def _array_insert(R, obj, sel):
    insert_objects(R, obj, [R.x(2)], R.x(3))


@method("NSArrayController", "insertObjects:atArrangedObjectIndexes:")
def _array_insert_many(R, obj, sel):
    new, at = _items(R, R.x(2)), _indexes(R, R.x(3))
    for o, i in zip(new, sorted(at)):
        insert_objects(R, obj, [o], i)


@method("NSArrayController", "remove:")
def _array_remove_selected(R, obj, sel):
    remove_objects(R, obj, selected_objects(R, obj))


@method("NSArrayController", "removeObject:", "removeObjects:")
def _array_remove(R, obj, sel):
    remove_objects(R, obj, [R.x(2)] if sel == "removeObject:" else _items(R, R.x(2)))


@method("NSArrayController", "removeObjectAtArrangedObjectIndex:")
def _array_remove_at(R, obj, sel):
    c, i = controller(R, obj), R.x(2)
    remove_objects(R, obj, c.arranged[i:i + 1])


@method("NSArrayController", "removeObjectsAtArrangedObjectIndexes:")
def _array_remove_many(R, obj, sel):
    c = controller(R, obj)
    remove_objects(R, obj, [c.arranged[i] for i in _indexes(R, R.x(2)) if i < len(c.arranged)])


# ======================================================================= NSTreeNode

class Node:
    def __init__(self, obj: int = 0):
        self.object, self.parent, self.leaf = obj, 0, None
        self.children = 0                                 # an NSMutableArray over a NodeList


class NodeList(list):
    """The children of a tree node: each knows its parent."""

    def __init__(self, R: Runtime, owner: int, items=()):
        super().__init__(items)
        self.R, self.owner = R, owner
        self._adopt()

    def _adopt(self) -> None:
        for n in list.__iter__(self):
            _node(self.R, n).parent = self.owner

    def append(self, n):
        super().append(n)
        self._adopt()

    def insert(self, i, n):
        super().insert(i, n)
        self._adopt()

    def extend(self, more):
        super().extend(more)
        self._adopt()

    def __setitem__(self, i, value):
        super().__setitem__(i, value)
        self._adopt()


def _node(R: Runtime, obj: int) -> Node:
    n = R.state.get(("tree-node", obj))
    if n is None:
        n = R.state[("tree-node", obj)] = Node()
    return n


def new_node(R: Runtime, obj: int, cls: str = "NSTreeNode") -> int:
    node = R.alloc(R.host(cls))
    _node(R, node).object = obj
    return node


def node_children(R: Runtime, node: int) -> List[int]:
    n = _node(R, node)
    if not n.children:
        n.children = new_array(R, [], mutable=True)
        R.state[n.children] = NodeList(R, node)
        owner = R.state.get(("node-controller", node))
        if owner:
            _load_children(R, owner, node)
    return list(R.state[n.children])


def _node_path(R: Runtime, node: int) -> Tuple[int, ...]:
    path = []
    while node and _node(R, node).parent:
        parent = _node(R, node).parent
        siblings = node_children(R, parent)
        if node not in siblings:
            return ()
        path.append(siblings.index(node))
        node = parent
    return tuple(reversed(path))


def _node_at(R: Runtime, node: int, path) -> int:
    for i in path:
        children = node_children(R, node)
        if not 0 <= i < len(children):
            return 0
        node = children[i]
    return node


@classmethod_("NSTreeNode", "treeNodeWithRepresentedObject:")
def _node_with(R, cls, sel):
    given = R.x(2)
    R.ret(R.send(R.send(cls, "alloc"), "initWithRepresentedObject:", given))


@method("NSTreeNode", "initWithRepresentedObject:")
def _node_init(R, obj, sel):
    _node(R, obj).object = R.x(2)
    R.ret(obj)


@method("NSTreeNode", "representedObject")
def _node_object(R, obj, sel):
    R.ret(_node(R, obj).object)


@method("NSTreeNode", "parentNode")
def _node_parent(R, obj, sel):
    R.ret(_node(R, obj).parent)


@method("NSTreeNode", "childNodes", "mutableChildNodes")
def _node_child_nodes(R, obj, sel):
    node_children(R, obj)
    R.ret(_node(R, obj).children)


@method("NSTreeNode", "isLeaf")
def _node_leaf(R, obj, sel):
    R.ret(int(is_leaf(R, obj)))


@method("NSTreeNode", "indexPath")
def _node_index_path(R, obj, sel):
    R.ret(new_index_path(R, *_node_path(R, obj)))


@method("NSTreeNode", "descendantNodeAtIndexPath:")
def _node_descendant(R, obj, sel):
    R.ret(_node_at(R, obj, _ip(R, R.x(2))))


@method("NSTreeNode", "sortWithSortDescriptors:recursively:")
def _node_sort(R, obj, sel):
    order, deep = _items(R, R.x(2)), R.x(3) & 0xFF

    def sort(node):
        children = node_children(R, node)
        if order:
            R.state[_node(R, node).children][:] = _sorted(children, _descriptor_cmp(R, order))
        if deep:
            for n in children:
                sort(n)
    sort(obj)


@method("NSTreeNode", "description")
def _node_description(R, obj, sel):
    o = _node(R, obj).object
    text = py_str(R, R.send(o, "description")) if o else "(null)"
    R.ret(new_string(R, f"<NSTreeNode: {obj:#x}>, child nodes {len(node_children(R, obj))} {{{text}}}"))


# ======================================================================= NSTreeController

_TREE_KEYS = ("arrangedObjects", "selectionIndexPaths", "selectionIndexPath", "selectedObjects", "selectedNodes",
              "selection", "canRemove", "canAddChild", "canInsertChild")


def _children_of(R: Runtime, owner: int, obj: int) -> List[int]:
    path = controller(R, owner).children_path
    value = R.send(obj, "valueForKeyPath:", new_string(R, path)) if path and obj else 0
    return [] if marker_name(R, value) else _content_items(R, value)


def _load_children(R: Runtime, owner: int, node: int) -> None:
    """Make a node's children follow the objects', keeping the nodes there are."""
    c, n = controller(R, owner), _node(R, node)
    root = node == c.root
    objects = _content_items(R, c.content) if root else _children_of(R, owner, n.object)
    order = _items(R, c.sort)
    if order:
        objects = _sorted(objects, _descriptor_cmp(R, order))
    if not n.children:
        n.children = new_array(R, [], mutable=True)
        R.state[n.children] = NodeList(R, node)
    there: Dict[int, List[int]] = {}
    for child in R.state[n.children]:
        there.setdefault(_node(R, child).object, []).append(child)
    new = []
    for o in objects:
        child = there[o].pop(0) if there.get(o) else 0
        if not child:
            child = new_node(R, o)
            R.state[("node-controller", child)] = owner
        elif _node(R, child).children:
            _load_children(R, owner, child)
        new.append(child)
    R.state[n.children][:] = new
    if not root and c.children_path and ("node-watch", node) not in R.state:
        R.state[("node-watch", node)] = kvo.observe(R, n.object, c.children_path, lambda: _reload_tree(R, owner))


def is_leaf(R: Runtime, node: int) -> bool:
    owner = R.state.get(("node-controller", node))
    if owner:
        c, o = controller(R, owner), _node(R, node).object
        if c.leaf_path:
            value = R.send(o, "valueForKeyPath:", new_string(R, c.leaf_path))
            return bool(value and R.send(value, "boolValue") & 0xFF)
        if c.count_path:
            value = R.send(o, "valueForKeyPath:", new_string(R, c.count_path))
            return not (value and R.send(value, "integerValue"))
        if c.children_path:
            return not R.send(o, "valueForKeyPath:", new_string(R, c.children_path))
        return True
    return not node_children(R, node)


def tree_root(R: Runtime, obj: int) -> int:
    c = controller(R, obj)
    if not c.root:
        c.root = new_node(R, 0, "NSControllerTreeProxy")
        R.state[("node-controller", c.root)] = obj
        _load_children(R, obj, c.root)
    return c.root


def _selected_nodes(R: Runtime, obj: int) -> List[int]:
    root = tree_root(R, obj)
    return [n for n in (_node_at(R, root, p) for p in controller(R, obj).paths) if n]


def _reload_tree(R: Runtime, obj: int, keys=(), select: Optional[List[int]] = None) -> None:
    c = controller(R, obj)
    root = tree_root(R, obj)
    nodes = _selected_nodes(R, obj) if select is None else select

    def change():
        _load_children(R, obj, root)
        c.paths = [p for p in (_node_path(R, n) for n in nodes) if p]
        if not c.paths and c.flags["avoidsEmptySelection"] and node_children(R, root):
            c.paths = [(0,)]
    _tell(R, obj, tuple(keys) + _TREE_KEYS, change)


kvo.STAND_INS["NSControllerTreeProxy"] = lambda R, obj, key: []


@method("NSTreeController", "setContent:")
def _tree_set_content(R, obj, sel):
    new = R.x(2)
    controller(R, obj).content = new if not marker_name(R, new) else 0
    _reload_tree(R, obj, ("content",))


@method("NSTreeController", "arrangedObjects")
def _tree_arranged(R, obj, sel):
    R.ret(tree_root(R, obj))


@method("NSTreeController", "rearrangeObjects")
def _tree_rearrange(R, obj, sel):
    _reload_tree(R, obj)


for _key, _attr in (("childrenKeyPath", "children_path"), ("leafKeyPath", "leaf_path"), ("countKeyPath", "count_path")):
    def _path_get(R, obj, sel, _a=_attr):
        p = getattr(controller(R, obj), _a)
        R.ret(new_string(R, p) if p else 0)

    def _path_set(R, obj, sel, _a=_attr):
        setattr(controller(R, obj), _a, py_str(R, R.x(2)) if R.x(2) else "")
    method("NSTreeController", _key)(_path_get)
    method("NSTreeController", f"set{_key[0].upper()}{_key[1:]}:")(_path_set)


@method("NSTreeController", "childrenKeyPathForNode:", "leafKeyPathForNode:", "countKeyPathForNode:")
def _path_for_node(R, obj, sel):
    R.ret(R.send(obj, sel[:-len("ForNode:")]))


@method("NSTreeController", "sortDescriptors")
def _tree_sort(R, obj, sel):
    R.ret(controller(R, obj).sort or new_array(R, []))


@method("NSTreeController", "setSortDescriptors:")
def _tree_set_sort(R, obj, sel):
    controller(R, obj).sort = R.x(2)
    _reload_tree(R, obj)


def select_paths(R: Runtime, obj: int, paths) -> bool:
    c, root = controller(R, obj), tree_root(R, obj)
    new = [p for p in dict.fromkeys(tuple(p) for p in paths) if p and _node_at(R, root, p)]
    if not new and c.flags["avoidsEmptySelection"] and node_children(R, root):
        new = c.paths[:1] or [(0,)]
    if new == c.paths:
        return False

    def change():
        c.paths = new
    _tell(R, obj, _TREE_KEYS[1:], change)
    return True


@method("NSTreeController", "selectedNodes")
def _tree_nodes(R, obj, sel):
    R.ret(new_array(R, _selected_nodes(R, obj)))


@method("NSTreeController", "selectionIndexPaths")
def _tree_paths(R, obj, sel):
    R.ret(new_array(R, [new_index_path(R, *p) for p in controller(R, obj).paths]))


@method("NSTreeController", "selectionIndexPath")
def _tree_path(R, obj, sel):
    paths = controller(R, obj).paths
    R.ret(new_index_path(R, *paths[0]) if paths else 0)


@method("NSTreeController", "setSelectionIndexPaths:", "addSelectionIndexPaths:", "removeSelectionIndexPaths:")
def _tree_set_paths(R, obj, sel):
    given, now = [_ip(R, p) for p in _items(R, R.x(2))], list(controller(R, obj).paths)
    R.ret(int(select_paths(R, obj, given if sel.startswith("set") else now + given if sel.startswith("add")
                           else [p for p in now if p not in given])))


@method("NSTreeController", "setSelectionIndexPath:")
def _tree_set_path(R, obj, sel):
    R.ret(int(select_paths(R, obj, [_ip(R, R.x(2))] if R.x(2) else [])))


def _tree_insert(R: Runtime, obj: int, new: List[int], path: Tuple[int, ...]) -> None:
    c, root = controller(R, obj), tree_root(R, obj)
    parent = _node_at(R, root, path[:-1])
    if not parent:
        return
    if parent == root:
        edit_content(R, obj, lambda items: [items.insert(min(path[-1], len(items)) + i, o) for i, o in enumerate(new)])
    else:
        items = R.state[R.send(_node(R, parent).object, "mutableArrayValueForKeyPath:", new_string(R, c.children_path))]
        for i, o in enumerate(new):
            items.insert(min(path[-1], len(items)) + i, o)
    _reload_tree(R, obj)
    if c.flags["selectsInsertedObjects"]:
        select_paths(R, obj, [_node_path(R, n) for n in node_children(R, parent) if _node(R, n).object in new])


def _tree_remove(R: Runtime, obj: int, paths) -> None:
    c, root = controller(R, obj), tree_root(R, obj)
    for path in sorted((tuple(p) for p in paths), reverse=True):
        node = _node_at(R, root, path)
        if not node or not path:
            continue
        gone, parent = _node(R, node).object, _node(R, node).parent

        def change(items):
            at = next((i for i, o in enumerate(items) if o == gone), None)
            if at is not None:
                del items[at]
        if parent == root:
            edit_content(R, obj, change)
        else:
            change(R.state[R.send(_node(R, parent).object, "mutableArrayValueForKeyPath:",
                                  new_string(R, c.children_path))])
    _reload_tree(R, obj)


@method("NSTreeController", "insertObject:atArrangedObjectIndexPath:")
def _tree_insert_one(R, obj, sel):
    _tree_insert(R, obj, [R.x(2)], _ip(R, R.x(3)))


@method("NSTreeController", "insertObjects:atArrangedObjectIndexPaths:")
def _tree_insert_many(R, obj, sel):
    for o, p in list(zip(_items(R, R.x(2)), _items(R, R.x(3)))):
        _tree_insert(R, obj, [o], _ip(R, p))


@method("NSTreeController", "removeObjectAtArrangedObjectIndexPath:")
def _tree_remove_one(R, obj, sel):
    _tree_remove(R, obj, [_ip(R, R.x(2))])


@method("NSTreeController", "removeObjectsAtArrangedObjectIndexPaths:")
def _tree_remove_many(R, obj, sel):
    _tree_remove(R, obj, [_ip(R, p) for p in _items(R, R.x(2))])


@method("NSTreeController", "remove:")
def _tree_remove_selected(R, obj, sel):
    _tree_remove(R, obj, controller(R, obj).paths)


@method("NSTreeController", "add:", "insert:", "addChild:", "insertChild:", "addObject:")
def _tree_add(R, obj, sel):
    new = R.x(2) if sel == "addObject:" else R.send(obj, "newObject")
    root, paths = tree_root(R, obj), controller(R, obj).paths
    path = paths[0] if paths else ()
    if sel.endswith("Child:"):
        parent = _node_at(R, root, path)
        path = path + (len(node_children(R, parent)) if sel == "addChild:" else 0,)
    elif sel in ("add:", "addObject:") or not path:
        path = path[:-1] + (len(node_children(R, _node_at(R, root, path[:-1]))),)
    _tree_insert(R, obj, [new], path)


@method("NSTreeController", "canAddChild", "canInsertChild")
def _tree_can_child(R, obj, sel):
    R.ret(int(controller(R, obj).flags["editable"] and bool(controller(R, obj).paths)))


@method("NSTreeController", "moveNode:toIndexPath:")
def _tree_move(R, obj, sel):
    node, to = R.x(2), _ip(R, R.x(3))
    o = _node(R, node).object
    _tree_remove(R, obj, [_node_path(R, node)])
    _tree_insert(R, obj, [o], to)


# ======================================================================= NSUserDefaultsController

class DefaultsController:
    def __init__(self):
        self.defaults = self.values = self.initial = 0
        self.immediately = True
        self.unsaved: Dict[str, int] = {}


def _dc(R: Runtime, obj: int) -> DefaultsController:
    c = R.state.get(("defaults-controller", obj))
    if c is None:
        c = R.state[("defaults-controller", obj)] = DefaultsController()
        c.defaults = R.send(R.host("NSUserDefaults").addr, "standardUserDefaults")
        c.values = R.alloc(R.host("NSUserDefaultsValues"))
        R.state[("values-of", c.values)] = obj
    return c


kvo.STAND_INS["NSUserDefaultsValues"] = lambda R, obj, key: [_dc(R, R.state[("values-of", obj)]).defaults]


def _shared_defaults_controller(R: Runtime) -> int:
    c = R.data_cells.get("udc")
    if c is None:
        c = R.data_cells["udc"] = R.alloc(R.host("NSUserDefaultsController"))
    return c


@classmethod_("NSUserDefaultsController", "sharedUserDefaultsController")
def _dc_shared(R, cls, sel):
    R.ret(_shared_defaults_controller(R))


@method("NSUserDefaultsController", "initWithDefaults:initialValues:")
def _dc_init(R, obj, sel):
    defaults, initial = R.x(2), R.x(3)
    c = _dc(R, obj)
    c.defaults, c.initial = defaults or c.defaults, initial
    R.ret(obj)


@method("NSUserDefaultsController", "initWithCoder:")
def _dc_coder(R, obj, sel):
    a = R.state[R.x(2)].arch
    if a.get("NSSharedInstance"):
        return R.ret(_shared_defaults_controller(R))
    _dc(R, obj).immediately = bool(a.get("NSAppliesImmediately"))
    R.ret(obj)


@method("NSUserDefaultsController", "defaults", "values", "initialValues")
def _dc_get(R, obj, sel):
    c = _dc(R, obj)
    R.ret({"defaults": c.defaults, "values": c.values, "initialValues": c.initial}[sel])


@method("NSUserDefaultsController", "setInitialValues:")
def _dc_set_initial(R, obj, sel):
    _dc(R, obj).initial = R.x(2)


@method("NSUserDefaultsController", "appliesImmediately", "hasUnappliedChanges")
def _dc_flags(R, obj, sel):
    c = _dc(R, obj)
    R.ret(int(c.immediately if sel == "appliesImmediately" else bool(c.unsaved)))


@method("NSUserDefaultsController", "setAppliesImmediately:")
def _dc_set_immediately(R, obj, sel):
    _dc(R, obj).immediately = bool(R.x(2) & 0xFF)


def _dc_drop(R: Runtime, obj: int) -> None:
    c = _dc(R, obj)
    for key in list(c.unsaved):
        kvo.will_change(R, c.defaults, key)
        c.unsaved.pop(key, None)
        kvo.did_change(R, c.defaults, key)


@method("NSUserDefaultsController", "save:")
def _dc_save(R, obj, sel):
    c = _dc(R, obj)
    unsaved, c.unsaved = c.unsaved, {}
    for key, value in unsaved.items():
        R.send(c.defaults, "setObject:forKey:" if value else "removeObjectForKey:",
               *((value, new_string(R, key)) if value else (new_string(R, key),)))


@method("NSUserDefaultsController", "revert:")
def _dc_revert(R, obj, sel):
    _dc_drop(R, obj)


@method("NSUserDefaultsController", "revertToInitialValues:")
def _dc_initial(R, obj, sel):
    c = _dc(R, obj)
    _dc_drop(R, obj)
    if c.initial:
        for key in list(to_plist(R, c.initial)):
            value = R.send(c.initial, "objectForKey:", new_string(R, key))
            R.send(c.defaults, "setObject:forKey:", value, new_string(R, key))


@method("NSUserDefaultsValues", "valueForKey:")
def _dv_get(R, obj, sel):
    c, key = _dc(R, R.state[("values-of", obj)]), R.x(2)
    name = py_str(R, key)
    if name in c.unsaved:
        return R.ret(c.unsaved[name])
    value = R.send(c.defaults, "objectForKey:", key)
    R.ret(value or (R.send(c.initial, "objectForKey:", key) if c.initial else 0))


@method("NSUserDefaultsValues", "setValue:forKey:")
def _dv_set(R, obj, sel):
    c, value, key = _dc(R, R.state[("values-of", obj)]), R.x(2), R.x(3)
    if not c.immediately:
        name = py_str(R, key)
        kvo.will_change(R, c.defaults, name)
        c.unsaved[name] = value
        kvo.did_change(R, c.defaults, name)
    elif value:
        R.send(c.defaults, "setObject:forKey:", value, key)
    else:
        R.send(c.defaults, "removeObjectForKey:", key)


# ----------------------------------------------------------------------- telling observers

@classmethod_("NSObjectController", "automaticallyNotifiesObserversForKey:")
def _controllers_tell_themselves(R, cls, sel):
    """What a controller of AppKit's changes, it announces itself, and only when it did change."""
    key = py_str(R, R.x(2))
    own = R.lookup(R.by_addr[cls], f"set{key[:1].upper()}{key[1:]}:")
    R.ret(int(bool(own) and own[0] == "guest"))

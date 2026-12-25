"""Properties of the system's classes that nothing here acts on: they keep what the program puts into them.

macOS has thousands. A program that says how a layer is to look on a brighter screen gets what it said back, and goes on.
properties.txt (made by tools/macrun-swift/properties.py from the SDK's headers) says which there are, and of what type. A
property is read as nil, zero or an empty text or list until it is set; one that can only be read and is never nil is left
to be reported as missing, since a program could do nothing with an empty answer.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, NamedTuple, Optional, Tuple

from .objc import _FALLBACKS, Runtime


class Property(NamedTuple):
    name: str
    type: str                                             # an Objective-C type encoding
    of_class: bool
    read_only: bool
    never_nil: bool


_TABLE: Dict[str, Dict[Tuple[bool, str], Property]] = {}
_FOUND: Dict[Tuple[str, bool, str], Optional[Property]] = {}


def table() -> Dict[str, Dict[Tuple[bool, str], Property]]:
    """class -> (is it the class's own, selector) -> Property"""
    if not _TABLE:
        for line in Path(__file__).with_name("properties.txt").read_text("utf-8").splitlines():
            if line.startswith("#"):
                continue
            cls, *words = line.split(" ")
            of = _TABLE[cls] = {}
            for word in words:
                name, _, code = word.partition(":")
                of_class, name = name.startswith("+"), name.lstrip("+")
                read_only, name = name.startswith("-"), name.lstrip("-")
                name, _, getter = name.partition("=")
                p = Property(name, code.rstrip("!"), of_class, read_only, code.endswith("!"))
                of[(of_class, getter or name)] = p
                if not read_only:
                    of[(of_class, f"set{name[0].upper()}{name[1:]}:")] = p
    return _TABLE


def find(R: Runtime, c, sel: str) -> Optional[Property]:
    """The property of a class of objects (or of a class itself) that a message is about."""
    if sel.count(":") > 1 or ":" in sel and not sel.startswith("set"):
        return None
    k = c
    while k is not None and (k.guest or getattr(k, "dynamic", False)):
        k = k.superclass
    if k is None:
        return None
    key = (k.name, c.is_meta, sel)
    if key not in _FOUND:
        found = None
        while k is not None and found is None:
            found = table().get(k.name, {}).get((c.is_meta, sel))
            k = k.superclass
        _FOUND[key] = found
    return _FOUND[key]


def answers(R: Runtime, c, sel: str) -> bool:
    p = find(R, c, sel)
    return p is not None and not (p.read_only and p.never_nil)


def _in_memory(p: Property) -> int:
    """The size of a value too large for registers."""
    if p.type[0] != "{":
        return 0
    members = p.type.strip("{}").replace("{", "").replace("}", "")
    if set(members) <= {"d"} or set(members) <= {"f"}:
        return 0 if len(members) <= 4 else 8 * len(members)
    size = {"Q": 8, "q": 8, "d": 8, "I": 4, "i": 4, "f": 4, "C": 1, "c": 1, "S": 2, "s": 2, "B": 1}
    total = sum(size.get(m, 8) for m in members)
    return total if total > 16 else 0


def _keep_or_answer(R: Runtime, obj: int, c, sel: str) -> bool:
    p = find(R, c, sel)
    if p is None or p.read_only and p.never_nil:
        return False
    m, large = R.m, _in_memory(p)
    bag = R.state.get(("props", obj))
    if ":" in sel:
        if bag is None:
            bag = R.state[("props", obj)] = {}
        x, xs = m.x(2), (m.x(2), m.x(3))
        ds = tuple(m.d(i) for i in range(4))
        if p.type == "@" and x and R.swift_retain:
            R._hold_arguments(sel)
        bag[p.name] = (x, ds[0], xs, ds, m.read(x, large) if large else b"")
        return True
    kept = (bag or {}).get(p.name)
    if large:
        m.write(m.x(8), kept[4] if kept and len(kept) > 4 and kept[4] else bytes(large))
    elif kept is None:
        R.ret(_empty(R, p))
        m.set_x(1, 0)
        R.ret_d(0.0, 0.0, 0.0, 0.0)
    elif len(kept) > 2:
        R.ret(kept[0])
        m.set_x(1, kept[2][1])
        R.ret_d(*kept[3])
    else:                                                 # (kept by one of the classes' own methods)
        R.ret(kept[0])
        R.ret_d(kept[1])
    return True


def _empty(R: Runtime, p: Property) -> int:
    if not p.never_nil:
        return 0
    from .foundation_collections import new_dictionary
    from .foundation import new_array, new_string

    if p.name.endswith("s") and not p.name.endswith(("ss", "Options", "Attributes", "Settings")):
        return new_array(R, [])
    if p.name.endswith(("Options", "Attributes", "Settings", "Dictionary")):
        return new_dictionary(R, [])
    if p.name.endswith(("Color", "Font", "Image", "View", "Cell", "Date", "URL")):
        return 0                                          # (an empty text would be mistaken for one)
    return new_string(R, "")


_FALLBACKS.insert(0, _keep_or_answer)


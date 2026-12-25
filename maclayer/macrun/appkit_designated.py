"""Convenience initializers go through the designated one, as in AppKit: a program's subclass that overrides
-initWithWindow: is set up by it however it was made. Loaded last: it wraps the initializers there are."""

from __future__ import annotations

from .foundation import new_string
from .objc import _HOST_METHODS, Runtime

# (class, initializer) -> (the designated one, its arguments, the rectangle it takes)
_WAYS = {
    ("NSWindowController", "init"): ("initWithWindow:", lambda R: (0,), ()),
    ("NSWindowController", "initWithWindowNibName:"): ("initWithWindow:", lambda R: (0,), ()),
    ("NSWindowController", "initWithWindowNibName:owner:"): ("initWithWindow:", lambda R: (0,), ()),
    ("NSWindowController", "initWithWindowNibPath:owner:"): ("initWithWindow:", lambda R: (0,), ()),
    ("NSMenu", "init"): ("initWithTitle:", lambda R: (new_string(R, ""),), ()),
    ("NSMenuItem", "init"): ("initWithTitle:action:keyEquivalent:",
                             lambda R: (new_string(R, ""), 0, new_string(R, "")), ()),
    ("NSCell", "init"): ("initTextCell:", lambda R: (new_string(R, ""),), ()),
    ("NSTableColumn", "init"): ("initWithIdentifier:", lambda R: (new_string(R, ""),), ()),
    ("NSWindow", "init"): ("initWithContentRect:styleMask:backing:defer:", lambda R: (15, 2, 1), (0.0, 0.0, 100.0, 100.0)),
    ("NSWindow", "initWithContentRect:styleMask:backing:defer:screen:"):
        ("initWithContentRect:styleMask:backing:defer:", None, None),
    ("NSTabViewItem", "init"): ("initWithIdentifier:", lambda R: (0,), ()),
}


def _wrap(cls: str, sel: str, target: str, args, rect) -> None:
    table = _HOST_METHODS.setdefault((cls, False), {})
    own = table.get(sel)

    def init(R: Runtime, obj: int, s: str) -> None:
        found = R.lookup(R.class_of(obj), target)
        if ("designating", obj) in R.data_cells or not found or found[0] != "guest":
            if own is not None:
                return own(R, obj, s)
            return R.ret(R.send(obj, target, *(args(R) if args else ()), fargs=rect or ()))
        xs, ds = [R.x(i) for i in range(8)], [R.d(i) for i in range(8)]
        R.data_cells[("designating", obj)] = True
        try:
            new = R.send(obj, target, *(args(R) if args else xs[2:5]), fargs=rect if rect is not None else tuple(ds[:4]))
        finally:
            del R.data_cells[("designating", obj)]
        if new and own is not None and sel != "init" and cls == "NSWindowController":
            for i, x in enumerate([new] + xs[1:]):        # and what the convenient one adds: the nib's name
                R.m.set_x(i, x)
            return own(R, new, s)
        R.ret(new)
    table[sel] = init


for (_cls, _sel), (_target, _args, _rect) in _WAYS.items():
    _wrap(_cls, _sel, _target, _args, _rect)

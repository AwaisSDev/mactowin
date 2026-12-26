"""Loading Interface Builder nibs (and storyboards) into a running program.

Like AppKit's NSKeyedUnarchiver-based loader: every archived object is allocated from its class and
sent -initWithCoder: with a coder over its archived keys, so a program's own NSView or NSWindow
subclasses run their real -initWithCoder: (and their [super initWithCoder:] lands in maclayer's
AppKit). Then outlets and target/action connections are made, -awakeFromNib is sent, and windows
marked visible at launch are shown.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

from .foundation import bundle_dir, info_plist, new_array, new_number, new_string, py_str
from .appkit_labels import nib_mode
from .nibarchive import ArchivedObject, NibArchive, ObjectRef, load_nib_file
from .objc import _HOST_CLASSES, Runtime, classmethod_, host_class, method

host_class("NSCoder", "NSObject")
host_class("NSKeyedUnarchiver", "NSCoder")
host_class("NSNib", "NSObject")
host_class("NSWindowController", "NSResponder")
host_class("NSLayoutConstraint", "NSObject")
host_class("NSCell", "NSObject")
host_class("NSActionCell", "NSCell")
host_class("NSButtonCell", "NSActionCell")
host_class("NSTextFieldCell", "NSActionCell")
host_class("NSPopUpButtonCell", "NSButtonCell")
host_class("NSImageCell", "NSCell")
host_class("NSPopUpButton", "NSButton")
host_class("NSStoryboard", "NSObject")

_RECT = re.compile(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?")
PLACEHOLDER_CLASSES = {"FirstResponder": "first responder"}


def parse_rect(text) -> tuple:
    nums = [float(n) for n in _RECT.findall(text.decode() if isinstance(text, bytes) else str(text))]
    if len(nums) == 4:
        return tuple(nums)
    if len(nums) == 2:
        return (0.0, 0.0, nums[0], nums[1])
    return (0.0, 0.0, 0.0, 0.0)


class CoderState:
    def __init__(self, loader: "NibLoader", arch: ArchivedObject):
        self.loader, self.arch = loader, arch


# Interface Builder's private stand-ins for framework classes (storyboards use them)
_IB_ALIASES = {"IBNSWindowController": "NSWindowController", "IBNSViewController": "NSViewController",
               "IBNSTabViewController": "NSTabViewController", "IBNSSplitViewController": "NSSplitViewController"}


class NibLoader:
    def __init__(self, R: Runtime, archive: NibArchive, owner: int, bundle_path: Optional[str] = None,
                 externals: Optional[Dict[str, int]] = None, nib_dir: Optional[str] = None, name: str = ""):
        self.name = name                            # its .strings file holds the texts in other languages
        self.R = R
        self.a = archive
        self.owner = owner
        self.externals = dict(externals or {})      # NSNibExternalObjectPlaceholder identifier -> object
        self.nib_dir = nib_dir                      # where sibling nibs live (a .storyboardc)
        self.memo: Dict[int, int] = {}
        self.order: List[int] = []
        self.placeholders: List[str] = []
        self.bundle_path = bundle_path

    # ------------------------------------------------------------------ values
    def value(self, v):
        """An archived value as the program sees it (object pointer or plain number)."""
        if isinstance(v, ObjectRef):
            return self.decode(v.index)
        if isinstance(v, bool):
            return 1 if v else 0
        return v

    def text(self, v) -> str:
        if isinstance(v, ObjectRef):
            o = self.a.objects[v.index]
            if o.class_name in ("NSLocalizableString", "NSLocalizedString"):
                here = self._localized(o)
                if here is not None:
                    return here
            b = o.get("NS.bytes")
            if b is None:
                b = o.get("NS.string")              # keyed archives
                if isinstance(b, str):
                    return b
            if isinstance(b, (bytes, bytearray)):
                return bytes(b).decode("utf-8", "replace")
            return ""
        if isinstance(v, (bytes, bytearray)):
            return bytes(v).decode("utf-8", "replace")
        return "" if v is None else str(v)

    def _localized(self, o: ArchivedObject) -> Optional[str]:
        """An Interface Builder text in the user's language: from the nib's .strings file, by its key."""
        if self.name and isinstance(o.get("NSKey"), ObjectRef):
            from .foundation_extras import strings_table

            root = self.bundle_path or bundle_dir(self.R)
            if root:
                return strings_table(self.R, str(root), self.name).get(self.text(o.get("NSKey")))
        return None

    def items(self, ref) -> List[int]:
        o = self.a.obj(ref) if isinstance(ref, ObjectRef) else None
        if o is None:
            return []
        out = []
        for k, v in o.values:
            if k in ("UINibEncoderEmptyKey", "NS.object.0") or k.startswith("NS.object."):
                out.append(self.decode(v.index) if isinstance(v, ObjectRef) else 0)
        return out

    def raw_items(self, ref) -> List[ObjectRef]:
        o = self.a.obj(ref) if isinstance(ref, ObjectRef) else None
        return [v for k, v in (o.values if o else []) if k == "UINibEncoderEmptyKey" and isinstance(v, ObjectRef)]

    # ------------------------------------------------------------------ objects
    def decode(self, index: int) -> int:
        if index in self.memo:
            return self.memo[index]
        R = self.R
        arch = self.a.objects[index]
        name = arch.class_name
        simple = self._simple(arch, index)
        if simple is not None:
            self.memo[index] = simple
            return simple
        if name == "NSCustomObject":
            obj = self._custom_object(index, arch)
            self.memo[index] = obj
            return obj
        if name == "NSCustomResource":
            self.memo[index] = obj = self._resource(arch)
            return obj
        if name == "NSCustomView":
            return self._custom_view(index, arch)
        if name == "NSWindowTemplate":
            obj = self._window(index, arch)
            return obj
        if name == "NSNibExternalObjectPlaceholder":
            obj = self.externals.get(self.text(arch.get("NSExternalObjectPlaceholderIdentifier")), 0)
            self.memo[index] = obj
            return obj
        if name == "NSClassSwapper":
            return self._swapped(index, arch)
        cls = self._class_for(arch)
        obj = R.send(cls.addr, "alloc")
        self.memo[index] = obj                     # before init: archives can be cyclic
        coder = R.alloc(R.host("NSKeyedUnarchiver"))
        R.state[coder] = CoderState(self, arch)
        result = R.send(obj, "initWithCoder:", coder) or obj
        self.memo[index] = result
        self.order.append(result)
        return result

    def _resource(self, arch: ArchivedObject) -> int:
        """An image (or sound) the nib names: from the nib's own bundle, the program's, or the system's."""
        from .appkit_extras import named_image, system_image

        R = self.R
        name, kind = self.text(arch.get("NSResourceName")), self.text(arch.get("NSClassName"))
        if kind != "NSImage":
            return R.send(R.host("NSSound").addr, "soundNamed:", new_string(R, name)) if kind == "NSSound" else 0
        if self.text(arch.get("NSCatalogName")) == "system":
            own = system_image(R, name) if name != "NSApplicationIcon" else 0
            if own:
                return own
        if self.text(arch.get("NSCatalogName")) == "system" and not name.startswith("NS"):
            return R.send(R.host("NSImage").addr, "imageWithSystemSymbolName:accessibilityDescription:",
                          new_string(R, name), 0)
        if self.bundle_path and str(self.bundle_path) != str(bundle_dir(R) or ""):
            bundle = R.send(R.host("NSBundle").addr, "bundleWithPath:", new_string(R, str(self.bundle_path)))
            own = R.send(bundle, "imageForResource:", new_string(R, name)) if bundle else 0
            if own:
                return own
        return named_image(R, name)

    def _custom_view(self, index: int, arch: ArchivedObject) -> int:
        """A view of the program's own class, made with -initWithFrame: (Interface Builder's custom view)."""
        R = self.R
        name = self.text(arch.get("NSClassName")) or "NSView"
        cls = R.by_name.get(name)
        if cls is None or getattr(cls, "missing", False):
            if not _HOST_CLASSES.get(name, {"missing": True}).get("missing"):
                cls = R.host(name)
            else:
                self.placeholders.append(name)
                cls = R.host("NSView")
        frame = arch.get("NSFrame") if arch.get("NSFrame") is not None else arch.get("NSFrameSize")
        obj = R.send(cls.addr, "alloc")
        self.memo[index] = obj
        obj = R.send(obj, "initWithFrame:", fargs=parse_rect(self.text(frame))) or obj
        self.memo[index] = obj
        decode_view(R, obj, self, arch)
        self.order.append(obj)
        return obj

    def _swapped(self, index: int, arch: ArchivedObject) -> int:
        """An object of the program's own class (often Swift: _TtC...) standing on a framework class."""
        R = self.R
        name = self.text(arch.get("NSClassName"))
        original = self.text(arch.get("NSOriginalClassName")) or "NSObject"
        original = _IB_ALIASES.get(original, original)
        cls = R.by_name.get(name)
        if (cls is None or getattr(cls, "missing", False)) and not _HOST_CLASSES.get(name, {"missing": True}).get("missing"):
            cls = R.host(name)                       # a framework class maclayer implements
        if cls is None or getattr(cls, "missing", False):
            if name not in self.placeholders:
                self.placeholders.append(name)
            cls = R.by_name.get(original)
            if cls is None or getattr(cls, "missing", False):
                cls = R.host(original if original in _KNOWN_HOST or not _HOST_CLASSES.get(original, {"missing": True}).get("missing") else "NSObject")
        obj = R.send(cls.addr, "alloc")
        self.memo[index] = obj
        if arch.get("NSInitializeWithInit"):
            result = R.send(obj, "init") or obj
        else:
            coder = R.alloc(R.host("NSKeyedUnarchiver"))
            R.state[coder] = CoderState(self, arch)
            result = R.send(obj, "initWithCoder:", coder) or obj
        self.memo[index] = result
        self.order.append(result)
        return result

    def _class_for(self, arch: ArchivedObject):
        R = self.R
        names = [arch.class_name] + list(arch.fallback_classes)
        for n in names:
            c = R.by_name.get(n)
            if c is not None and not getattr(c, "missing", False):
                return c
            if n in _KNOWN_HOST or not _HOST_CLASSES.get(n, {"missing": True}).get("missing"):
                return R.host(n)
        # A class maclayer does not implement: stand in with the closest thing that works.
        stand_in = "NSView" if arch.get("NSFrame") is not None or arch.get("NSFrameSize") is not None else "NSObject"
        if arch.class_name not in self.placeholders:
            self.placeholders.append(arch.class_name)
        return R.host(stand_in)

    def _simple(self, arch: ArchivedObject, index: Optional[int] = None) -> Optional[int]:
        R = self.R
        n = arch.class_name
        if n in ("NSString", "NSMutableString", "NSLocalizableString", "NSLocalizedString"):
            index = next(i for i, o in enumerate(self.a.objects) if o is arch) if index is None else index
            return new_string(R, self.text(ObjectRef(index)), "NSMutableString" if n == "NSMutableString" else "NSString")
        if n == "NSNumber":
            for k, kind in (("NS.intval", "q"), ("NS.dblval", "d"), ("NS.boolval", "c")):
                v = arch.get(k)
                if v is not None:
                    return new_number(R, float(v) if kind == "d" else int(v), kind)
            return new_number(R, 0)
        if n in ("NSData", "NSMutableData"):
            from .foundation_extras import new_data

            held = next((v for k, v in arch.values if k in ("NS.bytes", "NS.data")), b"")
            while isinstance(held, ObjectRef):          # (keyed archives keep the bytes apart)
                held = self.a.objects[held.index].get("value", b"")
            return new_data(R, bytes(held) if isinstance(held, (bytes, bytearray)) else b"")
        if n == "$value":                               # a plain value in a keyed archive
            from .foundation_extras import new_data

            v = arch.get("value")
            if isinstance(v, (bool, int, float)):
                return new_number(R, v, "c" if isinstance(v, bool) else "d" if isinstance(v, float) else "q")
            return new_data(R, bytes(v)) if isinstance(v, (bytes, bytearray)) else 0
        if n in ("NSArray", "NSMutableArray", "NSSet", "NSMutableSet", "NSOrderedSet"):
            arr = new_array(R, [], mutable=n.startswith("NSMutable"))
            R.state[arr] = [self.value(v) for k, v in arch.values if k == "UINibEncoderEmptyKey"]
            return arr
        if n in ("NSDictionary", "NSMutableDictionary"):
            from .foundation import py_value

            d = R.alloc(R.host("NSMutableDictionary" if "Mutable" in n else "NSDictionary"))
            vals = [v for k, v in arch.values if k == "UINibEncoderEmptyKey"]
            keys = [v for k, v in arch.values if k == "NS.key"]        # keyed archives list them apart
            R.state[d] = {}
            for key, val in zip(keys, vals) if keys else zip(vals[::2], vals[1::2]):
                key, val = self.value(key), self.value(val)
                R.state[d][py_value(R, key)] = (key, val)
            return d
        return None

    def _custom_object(self, index: int, arch: ArchivedObject) -> int:
        R = self.R
        name = self.text(arch.get("NSClassName"))
        ref = arch.get("IBClassReference")
        if isinstance(ref, ObjectRef):
            ib_name = self.text(self.a.objects[ref.index].get("IBClassName"))
            # IB's reference says "NSObject" for placeholders such as the Application object, whose real
            # class is in NSClassName (NSApplication): keep the more specific name
            if ib_name and not (ib_name == "NSObject" and name):
                name = ib_name
        root = self.a.obj(self.objdata.get("NSRoot"))
        if root is arch:
            return self.owner                       # File's Owner
        if name in PLACEHOLDER_CLASSES:
            return 0                                # First Responder: nil target
        if name == "NSApplication":
            from .appkit import app_state

            app = app_state(R).app or R.send(R.host("NSApplication").addr, "sharedApplication")
            self.memo[index] = app
            menu = arch.get("IBMainMenu")             # storyboards name the menu bar here
            if isinstance(menu, ObjectRef):
                R.send(app, "setMainMenu:", self.decode(menu.index))
            return app
        cls = R.by_name.get(name) or R.by_name.get(name.rsplit(".", 1)[-1])
        if cls is None:
            if name not in self.placeholders:
                self.placeholders.append(name)
            cls = R.host("NSObject")
        obj = R.send(R.send(cls.addr, "alloc"), "init")
        self.order.append(obj)
        return obj

    @staticmethod
    def _on_screen(rect):
        """Where a window goes that was laid out on a larger screen: moved in, as far as it fits."""
        from .screens import of_rect

        x, y, w, h = rect
        left, bottom, wide, high = of_rect(rect).free
        high -= 28.0                                                  # (its title is above it)
        return max(left, min(x, left + wide - w)), max(bottom + min(0.0, high - h), min(y, bottom + high - h)), w, h

    def _window(self, index: int, arch: ArchivedObject) -> int:
        from .appkit import view as view_state

        R = self.R
        rect = self._on_screen(parse_rect(self.text(arch.get("NSWindowRect"))))
        style = int(arch.get("NSWindowStyleMask") or 15)
        cname = self.text(arch.get("NSWindowClass")) or "NSWindow"
        cls = R.by_name.get(cname) or R.host("NSWindow")
        win = R.send(cls.addr, "alloc")
        self.memo[index] = win
        win = R.send(win, "initWithContentRect:styleMask:backing:defer:", style, 2, 1, fargs=rect) or win
        self.memo[index] = win
        title = self.text(arch.get("NSWindowTitle"))
        R.send(win, "setTitle:", new_string(R, title))
        content_ref = arch.get("NSWindowView")
        if isinstance(content_ref, ObjectRef):
            content = self.decode(content_ref.index)
            view_state(R, content).frame = (0.0, 0.0, rect[2], rect[3])
            R.send(win, "setContentView:", content)
        for key, sel in (("NSWindowContentMinSize", "setContentMinSize:"), ("NSMinSize", "setMinSize:"),
                         ("NSWindowContentMaxSize", "setContentMaxSize:"), ("NSMaxSize", "setMaxSize:")):
            size = parse_rect(self.text(arch.get(key)))[2:] if isinstance(arch.get(key), ObjectRef) else (0.0, 0.0)
            if size[0] > 0 and size[1] > 0 and R.responds(win, sel):
                R.send(win, sel, fargs=size)
        for key, sel in (("NSWindowCollectionBehavior", "setCollectionBehavior:"),
                         ("NSWindowTabbingMode", "setTabbingMode:"), ("NSWindowTitleVisibility", "setTitleVisibility:"),
                         ("NSTitlebarAppearsTransparent", "setTitlebarAppearsTransparent:")):
            if arch.get(key):
                R.send(win, sel, int(arch.get(key)))
        bar = arch.get("NSViewClass")                                  # (what else was there once: a toolbar is now)
        if isinstance(bar, ObjectRef) and self.a.objects[bar.index].class_name != "NSString":
            bar = self.decode(bar.index)
            if bar and R.is_kind(bar, "NSToolbar"):
                R.send(win, "setToolbar:", bar)
        name = self.text(arch.get("NSFrameAutosaveName"))
        if name:
            R.send(win, "setFrameAutosaveName:", new_string(R, name))
        self.order.append(win)
        return win

    # ------------------------------------------------------------------ loading
    def instantiate(self) -> List[int]:
        R = self.R
        root = self.a.objects[self.a.root]
        od_ref = root.get("IB.objectdata")
        self.objdata = self.a.obj(od_ref) if od_ref is not None else root
        keys = self.raw_items(self.objdata.get("NSObjectsKeys"))
        parents = self.raw_items(self.objdata.get("NSObjectsValues"))
        root_ref = self.objdata.get("NSRoot")
        top_level = [k for k, p in zip(keys, parents) if isinstance(root_ref, ObjectRef) and p.index == root_ref.index]
        for k in keys:
            self.decode(k.index)
        # connections: outlets and target/action
        bound = []
        for c in self.raw_items(self.objdata.get("NSConnections")):
            conn = self.a.objects[c.index]
            if conn.class_name == "NSNibBindingConnector":
                bound.append(conn)
                continue
            if conn.class_name == "NSIBUserDefinedRuntimeAttributesConnector":
                target = self.value(conn.get("NSObject"))
                for path, v in zip(self.items(conn.get("NSKeyPaths")), self.items(conn.get("NSValues"))):
                    if target and path:
                        R.send(target, "setValue:forKeyPath:", v, path)
                continue
            if conn.class_name == "NSIBHelpConnector":
                target = self.value(conn.get("NSDestination"))
                if target and R.responds(target, "setToolTip:"):
                    R.send(target, "setToolTip:", self.value(conn.get("NSMarker")))
                continue
            src, dst = conn.get("NSSource"), conn.get("NSDestination")
            label = self.text(conn.get("NSLabel"))
            if conn.class_name in ("NSNibOutletConnector", "NSIBOutletConnector"):
                set_outlet(R, self.value(src), label, self.value(dst))
            elif conn.class_name in ("NSNibControlConnector", "NSIBControlConnector"):
                source = self.value(src)
                target = self.value(dst) if isinstance(dst, ObjectRef) else 0
                if source:
                    if R.responds(source, "setTarget:"):
                        R.send(source, "setTarget:", target)
                    if R.responds(source, "setAction:"):
                        R.send(source, "setAction:", R.sel(label))
            elif conn.class_name == "NSNibAuxiliaryActionConnector":
                source, trigger = self.value(src), self.text(conn.get("NSTrigger"))
                setter = f"set{trigger[:1].upper()}{trigger[1:]}:"
                if source and R.responds(source, setter):
                    R.send(source, setter, R.sel(label))
                    if not R.send(source, "target"):
                        R.send(source, "setTarget:", self.value(dst) if isinstance(dst, ObjectRef) else 0)
        self._bind(bound)
        top = [self.decode(k.index) for k in top_level]
        top = [t for t in top if t and t != self.owner]
        # -awakeFromNib, program objects included (as AppKit does)
        for obj in list(dict.fromkeys(self.order + [self.owner])):
            if obj and R.responds(obj, "awakeFromNib"):
                found = R.lookup(R.class_of(obj), "awakeFromNib")
                if found and found[0] == "guest":
                    R.send(obj, "awakeFromNib")
        for w in self.items(self.objdata.get("NSVisibleWindows")):
            if w:
                R.send(w, "makeKeyAndOrderFront:", 0)
        if self.placeholders and os.environ.get("MACLAYER_NIB_VERBOSE", "1") != "0":
            sys.stderr.write(f"[nib] stand-ins for classes maclayer does not implement yet: "
                             f"{', '.join(sorted(set(self.placeholders)))}\n")
        return top


    def _bind(self, connectors: List[ArchivedObject]) -> None:
        """Make the nib's bindings: controllers get their content first, and choices what to choose from."""
        R = self.R
        made = []
        for conn in connectors:
            source, observed = self.value(conn.get("NSSource")), self.value(conn.get("NSDestination"))
            name = self.text(conn.get("NSBinding"))
            if source and observed and name:
                rank = (not R.is_kind(source, "NSController"), not name.startswith("content"),
                        name.startswith("selected"))
                made.append((rank, len(made), source, name, observed, conn))
        for _rank, _i, source, name, observed, conn in sorted(made, key=lambda m: m[:2]):
            options = conn.get("NSOptions")
            R.send(source, "bind:toObject:withKeyPath:options:", new_string(R, name), observed,
                   new_string(R, self.text(conn.get("NSKeyPath"))),
                   self.value(options) if isinstance(options, ObjectRef) else 0)
        for obj in self.order:
            if R.is_kind(obj, "NSObjectController") and R.send(obj, "automaticallyPreparesContent") & 0xFF and \
                    not R.send(obj, "content"):
                R.send(obj, "prepareContent")


_KNOWN_HOST = {"NSView", "NSControl", "NSButton", "NSTextField", "NSSecureTextField", "NSPopUpButton", "NSMenu",
               "NSMenuItem", "NSFont", "NSColor", "NSButtonCell", "NSTextFieldCell", "NSPopUpButtonCell",
               "NSCell", "NSActionCell", "NSLayoutConstraint", "NSBox", "NSImageView", "NSSlider",
               "NSProgressIndicator", "NSStackView", "NSWindowController", "NSViewController", "NSObject",
               "NSResponder", "NSImageCell"}


def set_outlet(R: Runtime, source: int, name: str, value: int) -> None:
    """Connect an outlet the way -setValue:forKey: does: setter, then ivar (name or _name)."""
    if not source or not name:
        return
    setter = "set" + name[:1].upper() + name[1:] + ":"
    if R.responds(source, setter):
        R.send(source, setter, value)
        return
    c = R.class_of(source)
    k = c
    while k is not None:
        for ivar in (name, "_" + name):
            if ivar in k.ivars:
                R.m.put_u64(source + k.ivars[ivar], value)
                return
        k = k.superclass
    R.state.setdefault(("outlets", source), {})[name] = value


def find_nib(R: Runtime, name: str, bundle: Optional[str] = None) -> Optional[Path]:
    base = Path(bundle or bundle_dir(R) or os.path.dirname(str(R.m.exe_path)))
    res = base / "Contents" / "Resources" if (base / "Contents").is_dir() else \
        base / "Resources" if (base / "Resources").is_dir() else base       # a framework
    lang = [d for d in ("Base.lproj", "en.lproj", "English.lproj") if (res / d).is_dir()]
    for d in [res] + [res / x for x in lang] + sorted(res.glob("*.lproj")):
        for cand in (d / f"{name}.nib", d / name):
            if cand.exists() and (cand.suffix == ".nib" or cand.is_dir() and cand.name.endswith(".nib")):
                return cand
    return None


def load_nib(R: Runtime, name: str, owner: int, bundle: Optional[str] = None) -> Optional[List[int]]:
    path = find_nib(R, name, bundle)
    if path is None:
        return None
    return NibLoader(R, load_nib_file(path), owner, bundle, name=Path(name).stem).instantiate()


def load_nib_at(R: Runtime, path: Path, owner: int, externals: Optional[Dict[str, int]] = None) -> List[int]:
    """A nib at a known path (inside a .storyboardc), with its external objects."""
    return NibLoader(R, load_nib_file(path), owner, externals=externals, nib_dir=str(path.parent)).instantiate()


# ======================================================================= the coder

def _coder(R: Runtime, obj: int) -> CoderState:
    return R.state[obj]


@method("NSKeyedUnarchiver", "allowsKeyedCoding")
def _coder_keyed(R, obj, sel):
    R.ret(1)


@method("NSKeyedUnarchiver", "containsValueForKey:")
def _coder_contains(R, obj, sel):
    R.ret(1 if py_str(R, R.x(2)) in _coder(R, obj).arch.keys() else 0)


@method("NSKeyedUnarchiver", "decodeObjectForKey:", "decodeObjectOfClass:forKey:", "decodeObjectOfClasses:forKey:")
def _coder_object(R, obj, sel):
    st = _coder(R, obj)
    key = py_str(R, R.x(3) if sel.startswith("decodeObjectOf") else R.x(2))
    v = st.arch.get(key)
    R.ret(st.loader.value(v) if isinstance(v, ObjectRef) else 0)


@method("NSKeyedUnarchiver", "decodeIntegerForKey:", "decodeIntForKey:", "decodeInt32ForKey:", "decodeInt64ForKey:",
        "decodeBoolForKey:")
def _coder_int(R, obj, sel):
    v = _coder(R, obj).arch.get(py_str(R, R.x(2)))
    R.ret(int(v) & 0xFFFFFFFFFFFFFFFF if isinstance(v, (int, float, bool)) else 0)


@method("NSKeyedUnarchiver", "decodeDoubleForKey:", "decodeFloatForKey:")
def _coder_double(R, obj, sel):
    v = _coder(R, obj).arch.get(py_str(R, R.x(2)))
    val = float(v) if isinstance(v, (int, float)) else 0.0
    if sel == "decodeFloatForKey:":
        R.m.set_s(0, val)
    else:
        R.ret_d(val)


@method("NSKeyedUnarchiver", "decodeRectForKey:", "decodeSizeForKey:", "decodePointForKey:")
def _coder_rect(R, obj, sel):
    st = _coder(R, obj)
    x, y, w, h = parse_rect(st.loader.text(st.arch.get(py_str(R, R.x(2)))))
    R.ret_d(*((x, y, w, h) if sel == "decodeRectForKey:" else (w, h) if sel == "decodeSizeForKey:" else (x, y)))


@method("NSKeyedUnarchiver", "requiresSecureCoding", "decodingFailurePolicy")
def _coder_flags(R, obj, sel):
    R.ret(0)


@method("NSObject", "initWithCoder:")
def _object_init_coder(R, obj, sel):
    R.ret(R.send(obj, "init"))


@method("NSObject", "awakeFromNib", "awakeAfterUsingCoder:")
def _object_awake(R, obj, sel):
    R.ret(obj if sel == "awakeAfterUsingCoder:" else 0)


# ======================================================================= AppKit classes from a coder

def _arch(R: Runtime, coder: int) -> CoderState:
    return R.state[coder]


@method("NSView", "initWithCoder:")
def _view_init_coder(R, obj, sel):
    st = _arch(R, R.x(2))
    decode_view(R, obj, st.loader, st.arch)
    R.ret(obj)


def decode_view(R: Runtime, obj: int, loader: NibLoader, a: ArchivedObject) -> None:
    """What every view has in a nib: frame, flags, subviews, constraints."""
    from .appkit import _detect_custom, view

    v = view(R, obj)
    frame = a.get("NSFrame")
    if frame is not None:
        v.frame = parse_rect(loader.text(frame))
    elif a.get("NSFrameSize") is not None:
        v.frame = parse_rect(loader.text(a.get("NSFrameSize")))
    flags = a.get("NSvFlags") or 0
    v.hidden = bool(flags & 0x80000000)
    v.autoresizing = flags & 0x3F
    v.translates = not a.get("NSDoNotTranslateAutoresizingMask")
    v.tag = int(a.get("NSTag") or 0)
    for key, name in (("NSReuseIdentifierKey", "identifier"), ("NSToolTip", "toolTip")):
        if isinstance(a.get(key), ObjectRef) and loader.text(a.get(key)):
            R.state.setdefault(("props", obj), {})[name] = (new_string(R, loader.text(a.get(key))), 0.0)
    for key, attr in (("NSHuggingPriority", "hug"), ("NSAntiCompressionPriority", "resist")):
        pair = loader.text(a.get(key)) if a.get(key) is not None else ""
        nums = re.findall(r"-?[\d.]+", pair)
        if len(nums) == 2:
            setattr(v, attr + "_h", float(nums[0]))
            setattr(v, attr + "_v", float(nums[1]))
    if a.get("NSPreferredMaxLayoutWidth"):
        R.state[("max-layout-width", v.obj)] = float(a.get("NSPreferredMaxLayoutWidth"))
    _detect_custom(R, v)
    for sub in loader.items(a.get("NSSubviews")):
        if sub:
            R.send(obj, "addSubview:", sub)
    for c in loader.items(a.get("NSViewConstraints")):
        if c:
            R.send(c, "setActive:", 1)


def _apply_cell(R: Runtime, v, cell: int) -> None:
    cs = R.state.get(cell) or {}
    if not isinstance(cs, dict):
        return
    v.text = cs.get("text", v.text)
    if cs.get("font"):
        v.font = cs["font"]
    if cs.get("color"):
        v.text_color = cs["color"]
    if cs.get("action"):
        v.action = cs["action"]
    if cs.get("kind"):
        v.kind = cs["kind"]
    if "text_mode" in cs:
        v.text_mode = cs["text_mode"]
    if "frame_style" in cs:
        v.frame_style = cs["frame_style"]
    v.editable = cs.get("editable", v.editable)
    v.state = cs.get("state", v.state)
    v.alignment = cs.get("alignment", v.alignment)
    v.placeholder = cs.get("placeholder", v.placeholder)
    v.background = cs.get("background", v.background)
    v.toggles = cs.get("toggles", v.toggles)
    v.tag = v.tag or cs.get("tag", 0)
    bag = R.state.setdefault(("props", v.obj), {})
    if cs.get("kind") in ("button", "checkbox", "radio"):
        for key, name in (("bordered", "bordered"), ("transparent", "transparent"), ("bezel", "bezelStyle"),
                          ("image_position", "imagePosition")):
            bag[name] = (cs[key], 0.0)
        if cs["key"]:
            from .foundation import new_string

            bag["keyEquivalent"] = (new_string(R, cs["key"]), 0.0)
            if cs["key_mask"]:
                bag["keyEquivalentModifierMask"] = (cs["key_mask"], 0.0)
    if cs.get("formatter"):
        bag["formatter"] = (cs["formatter"], 0.0)
    if cs.get("alternate_image"):
        R.state[("alternate-image", v.obj)] = cs["alternate_image"]
    if cs.get("image") and not R.state.get(("image", v.obj)):
        R.state[("image", v.obj)] = cs["image"]
    if "image_scaling" in cs:
        v.kind = "image"
        bag["imageScaling"], bag["imageAlignment"] = (cs["image_scaling"], 0.0), (cs["image_alignment"], 0.0)
        if cs.get("tint"):
            bag["contentTintColor"] = (cs["tint"], 0.0)
    if cs.get("menu"):
        from .appkit import _popup_items, popup_select

        v.menu = cs["menu"]
        items = _popup_items(R, v)
        chosen = cs.get("selected_item")
        popup_select(R, v, items.index(chosen) if chosen in items else 0 if items else -1)


@method("NSControl", "initWithCoder:")
def _control_init_coder(R, obj, sel):
    from .appkit import view

    coder = R.x(2)
    st = _arch(R, coder)
    R.ret(R.send(obj, "initWithCoder:", coder, cls=R.host("NSView")))
    v = view(R, obj)
    k = R.class_of(obj)
    while k is not None and k.name not in ("NSButton", "NSTextField", "NSPopUpButton", "NSSlider"):
        k = k.superclass
    v.kind = {"NSButton": "button", "NSTextField": "label", "NSPopUpButton": "popup", "NSSlider": "slider"}.get(
        k.name if k else "", "view")
    v.enabled = bool(st.arch.get("NSEnabled", True))
    cell_ref = st.arch.get("NSCell")
    if isinstance(cell_ref, ObjectRef):
        cell = st.loader.decode(cell_ref.index)
        R.state[("cell", obj)] = cell
        R.state[("cell-control", cell)] = obj
        _apply_cell(R, v, cell)
    R.ret(obj)


@method("NSCell", "initWithCoder:")
def _cell_init_coder(R, obj, sel):
    st = _arch(R, R.x(2))
    a = st.arch
    cs = {"text": st.loader.text(a.get("NSContents")) if isinstance(a.get("NSContents"), ObjectRef) else ""}
    font = a.get("NSSupport")
    if isinstance(font, ObjectRef):
        fobj = st.loader.decode(font.index)
        if isinstance(R.state.get(fobj), tuple):
            cs["font"] = R.state[fobj]
    color = a.get("NSTextColor")
    if isinstance(color, ObjectRef):
        cobj = st.loader.decode(color.index)
        if isinstance(R.state.get(cobj), tuple) and len(R.state[cobj]) == 4:
            cs["color"] = R.state[cobj]
    image = a.get("NSNormalImage") or a.get("NSContents") if R.is_kind(obj, "NSImageCell") else a.get("NSNormalImage")
    if isinstance(image, ObjectRef):
        iobj = st.loader.decode(image.index)
        if iobj and R.is_kind(iobj, "NSImage"):
            cs["image"] = iobj
    if R.is_kind(obj, "NSImageCell"):
        cs["image_scaling"], cs["image_alignment"] = int(a.get("NSScale") or 0), int(a.get("NSAlign") or 0)
        tint = a.get("NSContentTintColor")
        cs["tint"] = st.loader.decode(tint.index) if isinstance(tint, ObjectRef) else 0
    name = R.class_of(obj).name
    flags = a.get("NSCellFlags") or 0
    if name == "NSTextFieldCell" or R.is_kind(obj, "NSTextFieldCell"):
        editable = bool(flags & 0x10000000)
        cs["kind"] = "field" if editable else "label"
        cs["frame_style"] = (bool(flags & 0xC00000), bool(a.get("NSDrawsBackground")))      # bezel or border, back
        cs["text_mode"] = nib_mode(int(flags), int(a.get("NSCellFlags2") or 0))
        cs["editable"] = editable
    elif name == "NSPopUpButtonCell" or R.is_kind(obj, "NSPopUpButtonCell"):
        cs["kind"] = "popup"
        menu = a.get("NSMenu")
        if isinstance(menu, ObjectRef):
            cs["menu"] = st.loader.decode(menu.index)
            chosen = a.get("NSMenuItem")             # the selected item
            cs["selected_item"] = st.loader.value(chosen) if isinstance(chosen, ObjectRef) else 0
        bag = R.state.setdefault(("props", obj), {})
        bag["pullsDown"] = (int(bool(a.get("NSPullDown"))), 0.0)
        bag["altersStateOfSelectedItem"] = (int(bool(a.get("NSAltersState"))), 0.0)
    elif R.is_kind(obj, "NSButtonCell"):
        # checkboxes and radio buttons: IB archives their image as an NSButtonImageSource named
        # NSSwitch / NSRadioButton (checked against real nibs)
        image = st.loader.a.obj(a.get("NSAlternateImage")) if isinstance(a.get("NSAlternateImage"), ObjectRef) else None
        image_name = st.loader.text(image.get("NSImageName")) if image is not None else ""
        cs["kind"] = {"NSSwitch": "checkbox", "NSRadioButton": "radio"}.get(image_name, "button")
        cs["state"] = int(a.get("NSState") or 0) or int(flags & 0x80000000 != 0)
        alternate = a.get("NSAlternateImage")
        if image is not None and image.class_name in ("NSCustomResource", "NSImage"):
            cs["alternate_image"] = st.loader.decode(alternate.index)
        bits = (a.get("NSButtonFlags") or 0) & 0xFFFFFFFF
        cs["bordered"] = int(bool(bits & 0x800000))
        cs["transparent"] = int(bool(bits & 0x8000))
        # bits 18-22: image and text, below or left, horizontal, image over text (checked against real nibs)
        cs["image_position"] = {0x0: 0, 0x10: 1, 0x12: 6}.get(
            bits >> 18 & 0x1E, (2 if bits & 0x100000 else 3) if bits & 0x200000 else (4 if bits & 0x100000 else 5))
        cs["toggles"] = bool(bits & 0x40000000) and cs["kind"] == "button"
        cs["key"] = st.loader.text(a.get("NSKeyEquivalent")) if a.get("NSKeyEquivalent") is not None else ""
        cs["key_mask"] = (a.get("NSButtonFlags2") or 0) & 0xFFFF0000
        cs["bezel"] = int(a.get("NSBezelStyle") or 0)
    # the archive keeps the alignments of old: 1 right, 2 center
    cs["alignment"] = {1: 2, 2: 1}.get((a.get("NSCellFlags2") or 0) >> 26 & 7, 0)
    cs["tag"] = int(a.get("NSTag") or 0)
    if a.get("NSPlaceholderString") is not None:
        cs["placeholder"] = st.loader.text(a.get("NSPlaceholderString"))
    if isinstance(a.get("NSFormatter"), ObjectRef):
        cs["formatter"] = st.loader.decode(a.get("NSFormatter").index)
    if a.get("NSDrawsBackground") and isinstance(a.get("NSBackgroundColor"), ObjectRef):
        back = R.state.get(st.loader.decode(a.get("NSBackgroundColor").index))
        if isinstance(back, tuple) and len(back) == 4:
            cs["background"] = back
    R.state[obj] = cs
    R.ret(obj)


@method("NSFont", "initWithCoder:")
def _font_init_coder(R, obj, sel):
    st = _arch(R, R.x(2))
    name = st.loader.text(st.arch.get("NSName"))
    from .fonts import compact, parse_name

    R.state[obj] = (float(st.arch.get("NSSize") or 13.0), compact(parse_name(name)))
    R.ret(obj)


def _catalog_color(R: Runtime, st: CoderState, a: ArchivedObject) -> tuple:
    """A system colour by name: as NSColor gives it, else what the archive keeps as a stand-in."""
    name = st.loader.text(a.get("NSColorName"))
    if name == "_sourceListBackgroundColor":
        return (0.93, 0.93, 0.94, 1.0)
    cls = R.host("NSColor").addr
    if name and R.responds(cls, name):
        rgba = R.state.get(R.send(cls, name))
        if isinstance(rgba, tuple) and len(rgba) == 4:
            return rgba
    kept = a.get("NSColor")
    rgba = R.state.get(st.loader.decode(kept.index)) if isinstance(kept, ObjectRef) else None
    return rgba if isinstance(rgba, tuple) and len(rgba) == 4 else (0.0, 0.0, 0.0, 1.0)


@method("NSColor", "initWithCoder:")
def _color_init_coder(R, obj, sel):
    st = _arch(R, R.x(2))
    a = st.arch
    space = a.get("NSColorSpace") or 0
    rgba = (0.0, 0.0, 0.0, 1.0)
    try:
        if space in (1, 2) and a.get("NSRGB") is not None:
            nums = [float(x) for x in bytes(a.get("NSRGB")).rstrip(b"\0").split()]
            rgba = tuple((nums + [1.0])[:4])
        elif space in (3, 4) and a.get("NSWhite") is not None:
            nums = [float(x) for x in bytes(a.get("NSWhite")).rstrip(b"\0").split()]
            rgba = (nums[0], nums[0], nums[0], nums[1] if len(nums) > 1 else 1.0)
        elif space == 6:
            rgba = _catalog_color(R, st, a)
        elif a.get("NSComponents") is not None:
            nums = [float(x) for x in bytes(a.get("NSComponents")).rstrip(b"\0").split()]
            rgba = tuple((nums + [1.0, 1.0, 1.0])[:4]) if len(nums) >= 3 else (nums[0], nums[0], nums[0], nums[-1])
    except (ValueError, IndexError):
        pass
    R.state[obj] = tuple(float(c) for c in rgba)
    R.ret(obj)


@method("NSMenu", "initWithCoder:")
def _menu_init_coder(R, obj, sel):
    from .appkit import _menu

    st = _arch(R, R.x(2))
    m = _menu(R, obj)
    m.title = st.loader.text(st.arch.get("NSTitle"))
    m.items = [i for i in st.loader.items(st.arch.get("NSMenuItems")) if i]
    name = st.loader.text(st.arch.get("NSName")) if st.arch.get("NSName") is not None else ""
    if name == "_NSMainMenu":   # MainMenu.nib's menu bar names itself instead of using an outlet
        R.send(R.send(R.host("NSApplication").addr, "sharedApplication"), "setMainMenu:", obj)
    R.ret(obj)


@method("NSMenuItem", "initWithCoder:")
def _item_init_coder(R, obj, sel):
    from .appkit import _item

    st = _arch(R, R.x(2))
    a = st.arch
    it = _item(R, obj)
    it.title = st.loader.text(a.get("NSTitle"))
    it.key = st.loader.text(a.get("NSKeyEquiv"))
    it.separator = bool(a.get("NSIsSeparator"))
    it.enabled = not a.get("NSIsDisabled")
    it.tag = int(a.get("NSTag") or 0)
    it.modifiers = int(a.get("NSKeyEquivModMask") if a.get("NSKeyEquivModMask") is not None else 1 << 20)
    it.state = int(a.get("NSState") or 0)
    it.hidden = bool(a.get("NSIsHidden"))
    if a.get("NSIsAlternate"):
        R.state.setdefault(("props", obj), {})["alternate"] = (1, 0.0)
    if isinstance(a.get("NSImage"), ObjectRef):
        it.image = st.loader.decode(a.get("NSImage").index)
    sub = a.get("NSSubmenu")
    if isinstance(sub, ObjectRef):
        it.submenu = st.loader.decode(sub.index)
    R.ret(obj)


@method("NSLayoutConstraint", "initWithCoder:")
def _constraint_init_coder(R, obj, sel):
    from .autolayout import constraint_from_coder

    constraint_from_coder(R, obj, _arch(R, R.x(2)))
    R.ret(obj)


# ======================================================================= public API

@classmethod_("NSBundle", "loadNibNamed:owner:")
def _bundle_load_nib_class(R, cls, sel):
    R.ret(1 if load_nib(R, py_str(R, R.x(2)), R.x(3)) is not None else 0)


@method("NSBundle", "loadNibNamed:owner:topLevelObjects:")
def _bundle_load_nib(R, obj, sel):
    out = R.x(4)
    top = load_nib(R, py_str(R, R.x(2)), R.x(3))
    if top is None:
        return R.ret(0)
    if out:
        R.m.put_u64(out, new_array(R, top))
    R.ret(1)


@method("NSNib", "initWithNibNamed:bundle:")
def _nib_init(R, obj, sel):
    R.state[obj] = py_str(R, R.x(2))
    R.ret(obj if find_nib(R, R.state[obj]) else 0)


@method("NSNib", "instantiateWithOwner:topLevelObjects:")
def _nib_instantiate(R, obj, sel):
    top = load_nib(R, R.state[obj], R.x(2))
    if top is None:
        return R.ret(0)
    if R.x(3):
        R.m.put_u64(R.x(3), new_array(R, top))
    R.ret(1)


def _wc(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("wc", obj), {"nib": None, "window": 0, "owner": obj, "loaded": False})


@method("NSWindowController", "initWithWindowNibName:", "initWithWindowNibName:owner:")
def _wc_init_nib(R, obj, sel):
    st = _wc(R, obj)
    st["nib"] = py_str(R, R.x(2))
    if sel.endswith("owner:") and R.x(3):
        st["owner"] = R.x(3)
    R.ret(obj)


@method("NSWindowController", "initWithWindow:")
def _wc_init_window(R, obj, sel):
    st = _wc(R, obj)
    st["window"], st["loaded"] = R.x(2), bool(R.x(2))
    if R.x(2):
        R.state[("window-controller", R.x(2))] = obj
    R.ret(obj)


@method("NSWindowController", "init")
def _wc_init(R, obj, sel):
    _wc(R, obj)
    R.ret(obj)


def _wc_nib(R: Runtime, obj: int) -> Optional[str]:
    nib = _wc(R, obj)["nib"]
    if nib is None and R.responds(obj, "windowNibName"):
        n = R.send(obj, "windowNibName")
        nib = py_str(R, n) if n else None
    return nib


@method("NSWindowController", "window")
def _wc_window(R, obj, sel):
    st = _wc(R, obj)
    if not st["loaded"]:
        st["loaded"] = True
        if _wc_nib(R, obj) is not None:                  # (a program that makes its window itself may answer "" and have a -loadWindow)
            from .appkit_document import after_window_nib, before_window_nib

            R.send(obj, "windowWillLoad")
            before_window_nib(R, obj, st["owner"])
            R.send(obj, "loadWindow")
            R.send(obj, "windowDidLoad")
            after_window_nib(R, obj, st["owner"])
    R.ret(st["window"])


@method("NSWindowController", "loadWindow")
def _wc_load(R, obj, sel):
    st, nib = _wc(R, obj), _wc_nib(R, obj)
    if nib:
        # AppKit looks in the bundle of the owner's class first (a framework's own window controllers)
        from .foundation_extras import _image_bundle_root

        root = _image_bundle_root(R, R.class_of(st["owner"] or obj).addr)
        load_nib(R, nib, st["owner"], root if root and find_nib(R, nib, root) is not None else None)


@method("NSWindowController", "setWindow:")
def _wc_set_window(R, obj, sel):
    st = _wc(R, obj)
    st["window"] = R.x(2)
    if R.x(2):
        st["loaded"] = True                      # (an outlet of a nib that holds the controller itself)
        R.state[("window-controller", st["window"])] = obj
        if st.get("content_vc") and R.state.get(("content-vc", st["window"]), 0) != st["content_vc"]:
            R.send(st["window"], "setContentViewController:", st["content_vc"])


@method("NSWindowController", "showWindow:")
def _wc_show(R, obj, sel):
    w = R.send(obj, "window")
    if w:
        R.send(w, "makeKeyAndOrderFront:", R.x(2))


@method("NSWindowController", "close")
def _wc_close(R, obj, sel):
    w = R.send(obj, "window")
    if w:
        R.send(w, "close")


@method("NSWindowController", "windowWillLoad", "windowDidLoad", "setShouldCascadeWindows:",
        "setWindowFrameAutosaveName:", "synchronizeWindowTitleWithDocumentName")
def _wc_noop(R, obj, sel):
    pass


@method("NSWindowController", "windowNibName")
def _wc_nib_name(R, obj, sel):
    n = _wc(R, obj)["nib"]
    R.ret(new_string(R, n) if n else 0)


def _vc(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("vc", obj), {"nib": None, "view": 0, "loaded": False, "title": ""})


@method("NSViewController", "initWithNibName:bundle:")
def _vc_init_nib(R, obj, sel):
    st = _vc(R, obj)
    st["nib"] = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(obj)


@method("NSViewController", "init")
def _vc_init(R, obj, sel):
    R.ret(R.send(obj, "initWithNibName:bundle:", 0, 0))


@method("NSViewController", "view")
def _vc_view(R, obj, sel):
    st = _vc(R, obj)
    if not st["loaded"]:
        st["loaded"] = True
        R.send(obj, "loadView")
        R.send(obj, "viewDidLoad")
    R.ret(st["view"])


@method("NSViewController", "setView:")
def _vc_set_view(R, obj, sel):
    _vc(R, obj)["view"] = R.x(2)
    if R.x(2):
        R.data_cells[("controller-of", R.x(2))] = obj


@method("NSViewController", "isViewLoaded")
def _vc_loaded(R, obj, sel):
    R.ret(1 if _vc(R, obj)["loaded"] else 0)


@method("NSViewController", "viewDidLoad", "viewWillAppear", "viewDidAppear", "viewWillDisappear",
        "viewDidDisappear", "viewWillLayout", "viewDidLayout", "setRepresentedObject:", "setPreferredContentSize:")
def _vc_noop(R, obj, sel):
    pass


@method("NSViewController", "title")
def _vc_title(R, obj, sel):
    R.ret(new_string(R, _vc(R, obj)["title"]))


@method("NSViewController", "setTitle:")
def _vc_set_title(R, obj, sel):
    _vc(R, obj)["title"] = py_str(R, R.x(2))


def load_main_interface(R: Runtime, app: int) -> bool:
    """NSApplicationMain's job: the Info.plist's main nib or storyboard, with NSApp as owner."""
    info = info_plist(R)
    nib = info.get("NSMainNibFile")
    if nib and load_nib(R, nib, app) is not None:
        return True
    sb = info.get("NSMainStoryboardFile")
    if sb:
        from .storyboard import load_main_storyboard

        return load_main_storyboard(R, sb, app)
    return False

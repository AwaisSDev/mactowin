"""AppKit for real apps: images (NSImage from files, data and asset catalogs, drawn by both GUI
backends), image views, status items (menu-bar extras, shown in the Windows notification area), and
the many smaller classes and methods apps touch while they start: NSWorkspace, NSRunningApplication,
NSAlert's extras, NSMenu's extras, NSUserDefaultsController, NSDocumentController, NSCursor,
NSAppearance, NSSound, NSPasteboard, event monitors, and AppKit's container views as plain views.

AppKit objects also accept configuration they cannot act on yet: an unknown -setX: on an AppKit
object is kept, and -x / -isX answer it back (see _property_bag)."""

from __future__ import annotations

import io
import math
import os
import sys
from typing import List, Optional, Tuple

from . import appkit
from .appkit import ViewState, app_state, gui, rect_args, view
from .foundation import new_array, new_string, py_str
from .foundation_collections import _cls_new, _new
from .libsystem import libc
from .objc import _HOST_CLASSES, Runtime, call_block, classmethod_, host_class, message_fallback, method

_CLASSES = [
    ("NSStatusBar", "NSObject"), ("NSStatusItem", "NSObject"), ("NSStatusBarButton", "NSButton"),
    ("NSImageRep", "NSObject"), ("NSBitmapImageRep", "NSImageRep"), ("NSController", "NSObject"),
    ("NSUserDefaultsController", "NSController"), ("NSObjectController", "NSController"),
    ("NSArrayController", "NSObjectController"), ("NSDocumentController", "NSObject"), ("NSDocument", "NSObject"),
    ("NSSound", "NSObject"), ("NSCursor", "NSObject"), ("NSAppearance", "NSObject"), ("NSHelpManager", "NSObject"),
    ("NSTrackingArea", "NSObject"), ("NSAnimationContext", "NSObject"), ("NSHapticFeedbackManager", "NSObject"),
    ("NSFontManager", "NSObject"), ("NSColorPanel", "NSPanel"), ("NSOpenPanel", "NSPanel"), ("NSSavePanel", "NSPanel"),
    ("NSToolbar", "NSObject"), ("NSToolbarItem", "NSObject"), ("NSPopover", "NSResponder"),
    ("NSVisualEffectView", "NSView"), ("NSScrollView", "NSView"), ("NSClipView", "NSView"), ("NSScroller", "NSControl"),
    ("NSTableView", "NSControl"), ("NSOutlineView", "NSTableView"), ("NSTableColumn", "NSObject"),
    ("NSTableHeaderView", "NSView"), ("NSTableCellView", "NSView"), ("NSTableRowView", "NSView"),
    ("NSSplitView", "NSView"), ("NSTabView", "NSView"), ("NSTabViewItem", "NSObject"),
    ("NSSegmentedControl", "NSControl"), ("NSDatePicker", "NSControl"), ("NSColorWell", "NSControl"),
    ("NSLevelIndicator", "NSControl"), ("NSPathControl", "NSControl"), ("NSStepper", "NSControl"),
    ("NSSearchField", "NSTextField"), ("NSTokenField", "NSTextField"), ("NSComboBox", "NSTextField"),
    ("NSText", "NSView"), ("NSTextView", "NSText"), ("NSCollectionView", "NSView"), ("NSGridView", "NSView"),
    ("NSSplitViewController", "NSViewController"), ("NSTabViewController", "NSViewController"),
    ("NSSplitViewItem", "NSObject"), ("NSTitlebarAccessoryViewController", "NSViewController"),
    ("NSWindowTab", "NSObject"), ("NSDockTile", "NSObject"), ("NSPrintInfo", "NSObject"),
    ("NSSharingServicePicker", "NSObject"), ("NSTouchBar", "NSObject"), ("NSGestureRecognizer", "NSObject"),
    ("NSClickGestureRecognizer", "NSGestureRecognizer"), ("NSPanGestureRecognizer", "NSGestureRecognizer"),
    ("NSTextContainer", "NSObject"), ("NSLayoutManager", "NSObject"), ("NSTextStorage", "NSObject"),
    ("NSWorkspaceOpenConfiguration", "NSObject"), ("UNUserNotificationCenter", "NSObject"),
    ("UNNotificationAction", "NSObject"), ("UNNotificationCategory", "NSObject"),
    ("UNMutableNotificationContent", "NSObject"), ("UNNotificationRequest", "NSObject"),
    ("NSUserNotificationCenter", "NSObject"), ("NSUserNotification", "NSObject"),
]
for _name, _super in _CLASSES:
    if _name not in _HOST_CLASSES:
        host_class(_name, _super)

APPKIT_MODULES = {"appkit", "appkit_extras", "nib", "autolayout", "storyboard"}


def _register_with_nibs() -> None:
    """Nibs may now instantiate these classes themselves instead of a stand-in."""
    from . import nib

    for name, _super in _CLASSES:
        if not name.startswith("UN") and name not in ("NSUserNotificationCenter", "NSUserNotification"):
            nib._KNOWN_HOST.add(name)


_register_with_nibs()


# ======================================================================= configuration apps set

def _host_ancestor(R: Runtime, c) -> Optional[str]:
    k = c
    while k is not None:
        if not k.guest and not getattr(k, "dynamic", False) and not getattr(k, "missing", False):
            return k.name
        k = k.superclass
    return None


@message_fallback
def _property_bag(R: Runtime, obj: int, c, sel: str) -> bool:
    """-setX: on an AppKit object keeps x; -x and -isX answer it (only once set)."""
    if c.is_meta:
        return False
    base = _host_ancestor(R, c)
    if base is None or _HOST_CLASSES.get(base, {}).get("module") not in APPKIT_MODULES:
        return False
    bag = R.state.get(("props", obj))
    if sel.startswith("set") and sel.endswith(":") and sel.count(":") == 1 and len(sel) > 4:
        if bag is None:
            bag = R.state[("props", obj)] = {}
        bag[sel[3].lower() + sel[4:-1]] = (R.m.x(2), R.m.d(0))
        return True
    if bag is None or ":" in sel:
        return False
    key = sel[2].lower() + sel[3:] if sel.startswith("is") and len(sel) > 2 and sel[2].isupper() else sel
    if key in bag:
        x, d = bag[key]
        R.ret(x)
        R.ret_d(d)
        return True
    return False


def bag_value(R: Runtime, obj: int, key: str, default: int = 0) -> int:
    v = R.state.get(("props", obj), {}).get(key)
    return v[0] if v else default


# ======================================================================= images

class ImageState:
    def __init__(self, name: str = "", size: Tuple[float, float] = (0.0, 0.0)):
        self.name = name
        self.size = size
        self.path: Optional[str] = None
        self.data: Optional[bytes] = None
        self.rendition = None              # an asset catalog rendition
        self.rgba: Optional[Tuple[int, int, bytes]] = None
        self.loaded = False
        self.template = False
        self.handler = 0                   # imageWithSize:flipped:drawingHandler: block
        self.flipped = False


def _img(R: Runtime, obj: int) -> ImageState:
    st = R.state.get(obj)
    if not isinstance(st, ImageState):
        st = R.state[obj] = ImageState()
    return st


def _new_image(R: Runtime, st: ImageState, cls: str = "NSImage") -> int:
    obj = R.alloc(R.host(cls))
    R.state[obj] = st
    return obj


def _decode(data: bytes) -> Optional[Tuple[int, int, bytes, float]]:
    """(width, height, RGBA, scale guess) for image file data, through Pillow when it is installed."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        im = Image.open(io.BytesIO(data))
        if getattr(im, "format", "") == "ICNS":
            sizes = sorted(im.info.get("sizes", []), key=lambda s: s[0] * s[2])
            pick = [s for s in sizes if s[0] * s[2] <= 256] or sizes
            if pick:
                im.size = pick[-1][:2]
                im.load(scale=pick[-1][2]) if len(pick[-1]) > 2 else im.load()
        im = im.convert("RGBA")
        return im.width, im.height, im.tobytes(), 1.0
    except Exception:  # noqa: BLE001 - unreadable (PDF, HEIC...): no pixels
        return None


def image_rgba(R: Runtime, obj: int) -> Optional[Tuple[int, int, bytes]]:
    st = _img(R, obj)
    if not st.loaded:
        st.loaded = True
        if st.rendition is not None:
            try:
                st.rgba = st.rendition.rgba()
            except Exception:  # noqa: BLE001
                st.rgba = None
        else:
            data = st.data
            if data is None and st.path:
                try:
                    with open(st.path, "rb") as f:
                        data = f.read()
                except OSError:
                    data = None
            decoded = _decode(data) if data else None
            if decoded:
                st.rgba = decoded[:3]
    return st.rgba


def _from_file(R: Runtime, host_path: str, name: str = "") -> Optional[ImageState]:
    if not os.path.isfile(host_path):
        return None
    st = ImageState(name)
    st.path = host_path
    base = os.path.splitext(os.path.basename(host_path))[0]
    scale = 2.0 if base.endswith("@2x") else 3.0 if base.endswith("@3x") else 1.0
    if host_path.lower().endswith(".pdf"):
        st.size = _pdf_size(host_path)
        st.template = base.endswith("Template")
        return st
    px = image_rgba_of(st)
    if px is None:
        return None
    st.size = (px[0] / scale, px[1] / scale)
    st.template = base.replace("@2x", "").replace("@3x", "").endswith("Template")
    return st


def image_rgba_of(st: ImageState) -> Optional[Tuple[int, int, bytes]]:
    if not st.loaded:
        st.loaded = True
        try:
            with open(st.path, "rb") as f:
                decoded = _decode(f.read())
        except OSError:
            decoded = None
        st.rgba = decoded[:3] if decoded else None
    return st.rgba


def _pdf_size(path: str) -> Tuple[float, float]:
    try:
        import re

        with open(path, "rb") as f:
            head = f.read(65536)
        m = re.search(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]", head)
        if m:
            x0, y0, x1, y1 = (float(v) for v in m.groups())
            return (x1 - x0, y1 - y0)
    except OSError:
        pass
    return (16.0, 16.0)


_IMAGE_EXTS = ("png", "tiff", "tif", "icns", "jpg", "jpeg", "gif", "bmp", "pdf")


def _resources_dirs(R: Runtime) -> List[str]:
    from .foundation_extras import _preferred_lprojs, _resources, bundle_root

    main = R.send(R.host("NSBundle").addr, "mainBundle")
    root = bundle_root(R, main)
    res = _resources(root)
    return [res] + _preferred_lprojs(root)


def _catalogs(R: Runtime) -> list:
    cats = R.data_cells.get("asset_catalogs")
    if cats is None:
        cats = []
        try:
            from .assets_car import AssetCatalog
        except ImportError:
            AssetCatalog = None
        if AssetCatalog is not None:
            for d in _resources_dirs(R)[:1]:
                p = os.path.join(d, "Assets.car")
                if os.path.isfile(p):
                    try:
                        cats.append(AssetCatalog(p))
                    except Exception as e:  # noqa: BLE001 - a catalog we cannot read
                        sys.stderr.write(f"[appkit] cannot read {p}: {e}\n")
        R.data_cells["asset_catalogs"] = cats
    return cats


SYSTEM_IMAGES = {
    "NSApplicationIcon": None, "NSActionTemplate": (14, 14), "NSAddTemplate": (11, 11),
    "NSRemoveTemplate": (11, 11), "NSRefreshTemplate": (10, 12), "NSStopProgressTemplate": (10, 10),
    "NSGoLeftTemplate": (9, 12), "NSGoRightTemplate": (9, 12), "NSMenuOnStateTemplate": (12, 12),
    "NSStatusAvailable": (16, 16), "NSStatusPartiallyAvailable": (16, 16), "NSStatusUnavailable": (16, 16),
    "NSStatusNone": (16, 16), "NSCaution": (32, 32), "NSInfo": (32, 32), "NSFolder": (32, 32),
    "NSUser": (32, 32), "NSUserGuest": (32, 32), "NSEveryone": (32, 32), "NSNetwork": (32, 32),
    "NSAdvanced": (32, 32), "NSPreferencesGeneral": (32, 32), "NSComputer": (32, 32), "NSTrashEmpty": (32, 32),
    "NSTrashFull": (32, 32), "NSSmartBadgeTemplate": (14, 14), "NSShareTemplate": (14, 14),
    "NSLockLockedTemplate": (10, 14), "NSLockUnlockedTemplate": (14, 14), "NSFollowLinkFreestandingTemplate": (14, 14),
    "NSQuickLookTemplate": (19, 12), "NSRevealFreestandingTemplate": (14, 14), "NSTouchBarAddTemplate": (14, 14),
}


def _app_icon(R: Runtime) -> Optional[ImageState]:
    from .foundation import info_plist

    name = info_plist(R).get("CFBundleIconFile") or info_plist(R).get("CFBundleIconName") or "AppIcon"
    for d in _resources_dirs(R)[:1]:
        for cand in (name, name + ".icns"):
            st = _from_file(R, os.path.join(d, cand), "NSApplicationIcon")
            if st is not None:
                st.size = (128.0, 128.0)
                return st
    for cat in _catalogs(R):
        st = _from_catalog(cat, name, "NSApplicationIcon")
        if st is not None:
            return st
    st = ImageState("NSApplicationIcon", (128.0, 128.0))
    return st


def _from_catalog(cat, name: str, as_name: str) -> Optional[ImageState]:
    try:
        rend = cat.image(name)
    except Exception:  # noqa: BLE001
        rend = None
    if rend is None:
        return None
    st = ImageState(as_name)
    st.rendition = rend
    scale = float(getattr(rend, "scale", 1) or 1)
    st.size = (rend.width / scale, rend.height / scale)
    st.template = bool(getattr(rend, "is_template", False))
    return st


def named_image(R: Runtime, name: str) -> int:
    cache = R.data_cells.setdefault("named_images", {})
    if name in cache:
        return cache[name]
    st: Optional[ImageState] = None
    if name == "NSApplicationIcon":
        st = _app_icon(R)
    if st is None:
        base, ext = os.path.splitext(name)
        candidates = [name] if ext[1:].lower() in _IMAGE_EXTS else []
        for e in _IMAGE_EXTS:
            candidates += [f"{name}@2x.{e}", f"{name}.{e}"]
        for d in _resources_dirs(R):
            for cand in candidates:
                st = _from_file(R, os.path.join(d, cand), name)
                if st is not None:
                    break
            if st is not None:
                break
    if st is None:
        for cat in _catalogs(R):
            st = _from_catalog(cat, name, name)
            if st is not None:
                break
    if st is None and name in SYSTEM_IMAGES:
        st = ImageState(name, tuple(float(v) for v in (SYSTEM_IMAGES[name] or (32, 32))))
        st.template = name.endswith("Template")
    obj = _new_image(R, st) if st is not None else 0
    cache[name] = obj
    return obj


@_cls_new("NSImage", "imageNamed:")
def _image_named(R, cls, sel):
    R.ret(named_image(R, py_str(R, R.x(2))) if R.x(2) else 0)


@_cls_new("NSImage", "imageWithSystemSymbolName:accessibilityDescription:", "imageWithSystemSymbolName:variableValue:"
          "accessibilityDescription:")
def _image_symbol(R, cls, sel):
    st = ImageState(py_str(R, R.x(2)), (16.0, 16.0))
    st.template = True
    R.ret(_new_image(R, st))


@_cls_new("NSImage", "imageWithSize:flipped:drawingHandler:")
def _image_with_handler(R, cls, sel):
    st = ImageState("", (R.d(0), R.d(1)))
    st.flipped = bool(R.x(2) & 0xFF)
    st.handler = R.x(3)
    R.ret(_new_image(R, st))


@_new("NSImage", "initWithSize:")
def _image_init_size(R, obj, sel):
    R.state[obj] = ImageState("", (R.d(0), R.d(1)))
    R.ret(obj)


@_new("NSImage", "init")
def _image_init(R, obj, sel):
    _img(R, obj)
    R.ret(obj)


@_new("NSImage", "initWithContentsOfFile:", "initByReferencingFile:", "initWithContentsOfURL:",
      "initByReferencingURL:")
def _image_init_file(R, obj, sel):
    from .foundation_extras import url_path

    if not R.x(2):
        return R.ret(0)
    path = url_path(R, R.x(2)) if "URL" in sel else py_str(R, R.x(2))
    st = _from_file(R, R.m.map_path(path), os.path.splitext(os.path.basename(path))[0])
    if st is None:
        return R.ret(0)
    R.state[obj] = st
    R.ret(obj)


@_new("NSImage", "initWithData:")
def _image_init_data(R, obj, sel):
    from .foundation_extras import data_bytes

    data = data_bytes(R, R.x(2)) if R.x(2) else b""
    decoded = _decode(data)
    if decoded is None:
        return R.ret(0)
    st = ImageState("", (float(decoded[0]), float(decoded[1])))
    st.data, st.rgba, st.loaded = data, decoded[:3], True
    R.state[obj] = st
    R.ret(obj)


@_new("NSImage", "initWithCGImage:size:")
def _image_init_cg(R, obj, sel):
    st = ImageState("", (R.d(0), R.d(1)))
    R.state[obj] = st
    R.ret(obj)


@_new("NSImage", "size")
def _image_size(R, obj, sel):
    w, h = _img(R, obj).size
    R.ret_d(w, h)


@_new("NSImage", "setSize:")
def _image_set_size(R, obj, sel):
    _img(R, obj).size = (R.d(0), R.d(1))


@_new("NSImage", "isTemplate")
def _image_is_template(R, obj, sel):
    R.ret(1 if _img(R, obj).template else 0)


@_new("NSImage", "setTemplate:")
def _image_set_template(R, obj, sel):
    _img(R, obj).template = bool(R.x(2) & 0xFF)


@_new("NSImage", "name")
def _image_name(R, obj, sel):
    n = _img(R, obj).name
    R.ret(new_string(R, n) if n else 0)


@_new("NSImage", "setName:")
def _image_set_name(R, obj, sel):
    _img(R, obj).name = py_str(R, R.x(2)) if R.x(2) else ""
    if R.x(2):
        R.data_cells.setdefault("named_images", {})[_img(R, obj).name] = obj
    R.ret(1)


@_new("NSImage", "isValid")
def _image_valid(R, obj, sel):
    st = _img(R, obj)
    R.ret(1 if st.size[0] > 0 or image_rgba(R, obj) else 0)


@_new("NSImage", "copy", "copyWithZone:", "mutableCopy")
def _image_copy(R, obj, sel):
    st = _img(R, obj)
    new = ImageState(st.name, st.size)
    new.__dict__.update(st.__dict__)
    R.ret(_new_image(R, new, R.class_of(obj).name if not R.class_of(obj).guest else "NSImage"))


@_new("NSImage", "lockFocus", "unlockFocus", "lockFocusFlipped:", "recache", "setCacheMode:",
      "addRepresentation:", "removeRepresentation:", "setAccessibilityDescription:", "setMatchesOnMultipleResolution:",
      "setResizingMode:", "setCapInsets:", "setAlignmentRect:", "setBackgroundColor:")
def _image_noop(R, obj, sel):
    pass


@_new("NSImage", "representations")
def _image_reps(R, obj, sel):
    rep = R.alloc(R.host("NSBitmapImageRep"))
    R.state[rep] = obj
    R.ret(new_array(R, [rep]))


@_new("NSImage", "bestRepresentationForRect:context:hints:")
def _image_best_rep(R, obj, sel):
    rep = R.alloc(R.host("NSBitmapImageRep"))
    R.state[rep] = obj
    R.ret(rep)


@_new("NSImage", "TIFFRepresentation", "TIFFRepresentationUsingCompression:factor:")
def _image_tiff(R, obj, sel):
    from .foundation_extras import new_data

    px = image_rgba(R, obj)
    out = b""
    if px is not None:
        try:
            from PIL import Image

            buf = io.BytesIO()
            Image.frombytes("RGBA", (px[0], px[1]), px[2]).save(buf, "TIFF")
            out = buf.getvalue()
        except ImportError:
            pass
    R.ret(new_data(R, out))


@_new("NSImage", "CGImageForProposedRect:context:hints:")
def _image_cg(R, obj, sel):
    R.ret(obj)                   # an opaque handle: CGImage calls on it answer its size


@_new("NSBitmapImageRep", "pixelsWide", "pixelsHigh")
def _rep_pixels(R, obj, sel):
    img = R.state.get(obj)
    px = image_rgba(R, img) if img else None
    R.ret((px[0] if sel == "pixelsWide" else px[1]) if px else 0)


@_new("NSBitmapImageRep", "size")
def _rep_size(R, obj, sel):
    img = R.state.get(obj)
    w, h = _img(R, img).size if img else (0.0, 0.0)
    R.ret_d(w, h)


@_new("NSBitmapImageRep", "representationUsingType:properties:")
def _rep_data(R, obj, sel):
    from .foundation_extras import new_data

    img = R.state.get(obj)
    px = image_rgba(R, img) if img else None
    out = b""
    if px is not None:
        try:
            from PIL import Image

            buf = io.BytesIO()
            fmt = {0: "TIFF", 1: "BMP", 2: "GIF", 3: "JPEG", 4: "PNG"}.get(R.x(2), "PNG")
            im = Image.frombytes("RGBA", (px[0], px[1]), px[2])
            (im.convert("RGB") if fmt in ("JPEG", "BMP") else im).save(buf, fmt)
            out = buf.getvalue()
        except ImportError:
            pass
    R.ret(new_data(R, out))


# ---------------------------------------------------------------- drawing images

def _tinted(rgba: bytes, color) -> bytes:
    """A template image: its alpha, in one color."""
    r, g, b, a = (int(max(0.0, min(1.0, c)) * 255) for c in (list(color) + [1.0] * 4)[:4])
    out = bytearray(len(rgba))
    out[0::4], out[1::4], out[2::4] = bytes([r]) * (len(rgba) // 4), bytes([g]) * (len(rgba) // 4), \
        bytes([b]) * (len(rgba) // 4)
    out[3::4] = bytes(v * a // 255 for v in rgba[3::4])
    return bytes(out)


def draw_image(R: Runtime, obj: int, device_rect, painter, alpha: float = 1.0, tint=None) -> None:
    if painter is None or not hasattr(painter, "image") or not obj:
        return
    st = _img(R, obj)
    if st.handler:
        return                         # drawn by a block into a context: not rendered yet
    px = image_rgba(R, obj)
    if px is None:
        return
    w, h, data = px
    if st.template:
        data = _tinted(data, tint or (0.0, 0.0, 0.0, 0.85))
    painter.image(device_rect, w, h, data, alpha)


def _current_rect(R: Runtime, r) -> tuple:
    return appkit.device_rect(R, r)


@_new("NSImage", "drawInRect:")
def _image_draw_in(R, obj, sel):
    draw_image(R, obj, _current_rect(R, rect_args(R)), appkit.painter(R))


@_new("NSImage", "drawInRect:fromRect:operation:fraction:", "drawInRect:fromRect:operation:fraction:respectFlipped:"
      "hints:")
def _image_draw_in_from(R, obj, sel):
    draw_image(R, obj, _current_rect(R, rect_args(R)), appkit.painter(R))


@_new("NSImage", "drawAtPoint:fromRect:operation:fraction:")
def _image_draw_at(R, obj, sel):
    w, h = _img(R, obj).size
    draw_image(R, obj, _current_rect(R, (R.d(0), R.d(1), w, h)), appkit.painter(R), max(0.0, min(1.0, R.d(6))))


@_new("NSImage", "compositeToPoint:operation:", "dissolveToPoint:fraction:")
def _image_composite(R, obj, sel):
    w, h = _img(R, obj).size
    draw_image(R, obj, _current_rect(R, (R.d(0), R.d(1), w, h)), appkit.painter(R))


# ---------------------------------------------------------------- image views

@_new("NSImageView", "setImage:")
def _image_view_set(R, obj, sel):
    v = view(R, obj)
    if v.kind == "view":
        v.kind = "image"
    R.state[("image", obj)] = R.x(2)
    appkit._changed(R, v)


@_new("NSImageView", "image")
def _image_view_get(R, obj, sel):
    R.ret(R.state.get(("image", obj), 0))


@_cls_new("NSImageView", "imageViewWithImage:")
def _image_view_with(R, cls, sel):
    obj = R.send(R.send(cls, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 0.0, 0.0))
    w, h = _img(R, R.x(2)).size if R.x(2) else (0.0, 0.0)
    v = view(R, obj)
    v.frame = (0.0, 0.0, w, h)
    v.kind = "image"
    R.state[("image", obj)] = R.x(2)
    R.ret(obj)


@_new("NSImageView", "setImageScaling:", "setImageAlignment:", "setImageFrameStyle:", "setEditable:",
      "setAnimates:")
def _image_view_noop(R, obj, sel):
    pass


@_new("NSButton", "setImage:")
def _button_set_image(R, obj, sel):
    R.state[("image", obj)] = R.x(2)
    appkit._changed(R, view(R, obj))


@_new("NSButton", "setAlternateImage:")
def _button_set_alternate(R, obj, sel):
    R.state[("alternate-image", obj)] = R.x(2)


@_new("NSButton", "alternateImage")
def _button_alternate(R, obj, sel):
    R.ret(R.state.get(("alternate-image", obj), 0))


@_new("NSButton", "setButtonType:")
def _button_set_type(R, obj, sel):
    # 0 momentaryLight, 1 pushOnPushOff, 2 toggle, 3 switch, 4 radio, 5 momentaryChange, 6 onOff, 7 momentaryPushIn
    v = view(R, obj)
    v.kind = {3: "checkbox", 4: "radio"}.get(R.x(2), "button")
    v.toggles = R.x(2) in (1, 2, 6)
    if R.x(2) in (3, 4):
        R.state.setdefault(("props", obj), {})["bordered"] = (0, 0.0)
    appkit._changed(R, v)


@_new("NSButton", "setBordered:", "setBezelStyle:", "setImagePosition:", "setTransparent:")
def _button_look(R, obj, sel):
    R.state.setdefault(("props", obj), {})[sel[3].lower() + sel[4:-1]] = (R.x(2) & 0xFFFFFFFF, 0.0)
    appkit._changed(R, view(R, obj))


@_new("NSButton", "isBordered")
def _button_bordered(R, obj, sel):
    R.ret(bag_value(R, obj, "bordered", 1) & 0xFF)


@_new("NSButton", "imagePosition")
def _button_image_position(R, obj, sel):
    default = (2 if view(R, obj).text else 1) if R.state.get(("image", obj)) else 0
    R.ret(bag_value(R, obj, "imagePosition", default))


@_new("NSButton", "image")
def _button_image(R, obj, sel):
    R.ret(R.state.get(("image", obj), 0))


def draw_image_view(R: Runtime, v: ViewState, painter) -> None:
    img = R.state.get(("image", v.obj), 0)
    if not img:
        return
    iw, ih = _img(R, img).size
    w, h = v.frame[2], v.frame[3]
    if iw and ih and w and h:
        s = min(1.0, w / iw, h / ih)            # NSImageScaleProportionallyDown, centered
        dw, dh = iw * s, ih * s
        draw_image(R, img, ((w - dw) / 2, (h - dh) / 2, dw, dh), painter)


# ======================================================================= status items

class StatusItemState:
    def __init__(self, length: float):
        self.length = length
        self.button = 0
        self.menu = 0
        self.visible = True
        self.title = ""
        self.image = 0
        self.tooltip = ""
        self.action: Optional[str] = None
        self.target = 0
        self.autosave = ""


def _si(R: Runtime, obj: int) -> StatusItemState:
    st = R.state.get(obj)
    if not isinstance(st, StatusItemState):
        st = R.state[obj] = StatusItemState(-1.0)
    return st


def _status_changed(R: Runtime, item: int) -> None:
    gui(R).set_status_item(item)


def _button_item(R: Runtime, button: int) -> int:
    return R.state.get(("status-item", button), 0)


@_cls_new("NSStatusBar", "systemStatusBar")
def _status_bar(R, cls, sel):
    bar = R.data_cells.get("status_bar")
    if bar is None:
        bar = R.data_cells["status_bar"] = R.alloc(R.by_addr[cls])
    R.ret(bar)


@_new("NSStatusBar", "statusItemWithLength:")
def _status_item_new(R, obj, sel):
    item = R.alloc(R.host("NSStatusItem"))
    st = R.state[item] = StatusItemState(R.d(0))
    button = R.send(R.send(R.host("NSStatusBarButton").addr, "alloc"), "initWithFrame:",
                    fargs=(0.0, 0.0, 22.0, 22.0))
    st.button = button
    R.state[("status-item", button)] = item
    _status_changed(R, item)
    R.ret(item)


@_new("NSStatusBar", "removeStatusItem:")
def _status_item_remove(R, obj, sel):
    gui(R).remove_status_item(R.x(2))


@_new("NSStatusBar", "thickness")
def _status_bar_thickness(R, obj, sel):
    R.ret_d(24.0)


@_new("NSStatusBar", "isVertical")
def _status_bar_vertical(R, obj, sel):
    R.ret(0)


@_new("NSStatusItem", "button")
def _si_button(R, obj, sel):
    R.ret(_si(R, obj).button)


@_new("NSStatusItem", "statusBar")
def _si_bar(R, obj, sel):
    R.ret(R.send(R.host("NSStatusBar").addr, "systemStatusBar"))


@_new("NSStatusItem", "menu")
def _si_menu(R, obj, sel):
    R.ret(_si(R, obj).menu)


@_new("NSStatusItem", "setMenu:")
def _si_set_menu(R, obj, sel):
    _si(R, obj).menu = R.x(2)
    _status_changed(R, obj)


@_new("NSStatusItem", "length")
def _si_length(R, obj, sel):
    R.ret_d(_si(R, obj).length)


@_new("NSStatusItem", "setLength:")
def _si_set_length(R, obj, sel):
    _si(R, obj).length = R.d(0)


@_new("NSStatusItem", "isVisible")
def _si_visible(R, obj, sel):
    R.ret(1 if _si(R, obj).visible else 0)


@_new("NSStatusItem", "setVisible:")
def _si_set_visible(R, obj, sel):
    _si(R, obj).visible = bool(R.x(2) & 0xFF)
    _status_changed(R, obj)


@_new("NSStatusItem", "setTitle:")
def _si_set_title(R, obj, sel):
    _si(R, obj).title = py_str(R, R.x(2)) if R.x(2) else ""
    _status_changed(R, obj)


@_new("NSStatusItem", "title")
def _si_title(R, obj, sel):
    R.ret(new_string(R, status_item_title(R, obj)))


@_new("NSStatusItem", "setImage:")
def _si_set_image(R, obj, sel):
    _si(R, obj).image = R.x(2)
    _status_changed(R, obj)


@_new("NSStatusItem", "image")
def _si_image(R, obj, sel):
    R.ret(status_item_image(R, obj))


@_new("NSStatusItem", "setToolTip:")
def _si_set_tooltip(R, obj, sel):
    _si(R, obj).tooltip = py_str(R, R.x(2)) if R.x(2) else ""
    _status_changed(R, obj)


@_new("NSStatusItem", "setAction:")
def _si_set_action(R, obj, sel):
    _si(R, obj).action = R.sel_name(R.x(2)) if R.x(2) else None


@_new("NSStatusItem", "setTarget:")
def _si_set_target(R, obj, sel):
    _si(R, obj).target = R.x(2)


@_new("NSStatusItem", "setAutosaveName:")
def _si_set_autosave(R, obj, sel):
    _si(R, obj).autosave = py_str(R, R.x(2)) if R.x(2) else ""


@_new("NSStatusItem", "autosaveName")
def _si_autosave(R, obj, sel):
    R.ret(new_string(R, _si(R, obj).autosave))


@_new("NSStatusItem", "setHighlightMode:", "setBehavior:", "setEnabled:", "setDoubleAction:",
      "sendActionOn:", "setView:", "setAlternateImage:", "setAttributedTitle:")
def _si_noop(R, obj, sel):
    pass


@_new("NSStatusItem", "behavior")
def _si_behavior(R, obj, sel):
    R.ret(0)


@_new("NSStatusItem", "popUpStatusItemMenu:")
def _si_pop_up(R, obj, sel):
    gui(R).show_status_menu(obj, R.x(2))


# the status item's button: image, title and tooltip changes show in the notification area
def _status_button_changed(R: Runtime, button: int) -> None:
    item = _button_item(R, button)
    if item:
        _status_changed(R, item)


@_new("NSStatusBarButton", "setImage:")
def _sb_set_image(R, obj, sel):
    R.state[("image", obj)] = R.x(2)
    _status_button_changed(R, obj)


@_new("NSStatusBarButton", "setTitle:")
def _sb_set_title(R, obj, sel):
    view(R, obj).text = py_str(R, R.x(2)) if R.x(2) else ""
    _status_button_changed(R, obj)


@_new("NSStatusBarButton", "setToolTip:")
def _sb_set_tooltip(R, obj, sel):
    R.state[("tooltip", obj)] = py_str(R, R.x(2)) if R.x(2) else ""
    _status_button_changed(R, obj)


@_new("NSStatusBarButton", "setAppearsDisabled:")
def _sb_disabled(R, obj, sel):
    R.state[("disabled", obj)] = bool(R.x(2) & 0xFF)


@_new("NSStatusBarButton", "appearsDisabled")
def _sb_appears_disabled(R, obj, sel):
    R.ret(1 if R.state.get(("disabled", obj)) else 0)


@_new("NSStatusBarButton", "window")
def _sb_window(R, obj, sel):
    R.ret(0)


def status_item_visible(R: Runtime, item: int) -> bool:
    return _si(R, item).visible


def status_item_menu(R: Runtime, item: int) -> int:
    return _si(R, item).menu


def status_item_image(R: Runtime, item: int) -> int:
    st = _si(R, item)
    return (R.state.get(("image", st.button), 0) if st.button else 0) or st.image


def status_item_title(R: Runtime, item: int) -> str:
    st = _si(R, item)
    return (view(R, st.button).text if st.button else "") or st.title


def status_item_tooltip(R: Runtime, item: int) -> str:
    st = _si(R, item)
    from .foundation import info_plist

    return (R.state.get(("tooltip", st.button), "") if st.button else "") or st.tooltip or \
        status_item_title(R, item) or info_plist(R).get("CFBundleName", "")


def status_item_summary(R: Runtime, item: int) -> str:
    st = _si(R, item)
    img = status_item_image(R, item)
    parts = [f"title={status_item_title(R, item)!r}"]
    if img:
        i = _img(R, img)
        parts.append(f"image={i.name or 'unnamed'!r} {i.size[0]:g}x{i.size[1]:g}"
                     f"{' template' if i.template else ''}{' (pixels)' if image_rgba(R, img) else ''}")
    if st.menu:
        parts.append("menu=[" + ", ".join(appkit._item(R, i).title for i in appkit._menu(R, st.menu).items
                                          if not appkit._item(R, i).separator) + "]")
    parts.append(f"tooltip={status_item_tooltip(R, item)!r}")
    if not st.visible:
        parts.append("hidden")
    return " ".join(parts)


def status_item_icon(R: Runtime, item: int, size: int) -> bytes:
    """size x size RGBA pixels for the notification area: the item's image (templates in white, as the
    Windows taskbar is dark), or its title's first letters."""
    img = status_item_image(R, item)
    px = image_rgba(R, img) if img else None
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        Image = None
    if Image is None:
        return bytes([255, 255, 255, 255 if px else 0]) * (size * size)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if px is not None:
        data = _tinted(px[2], (1.0, 1.0, 1.0, 1.0)) if _img(R, img).template else px[2]
        im = Image.frombytes("RGBA", (px[0], px[1]), data)
        im.thumbnail((size, size), Image.LANCZOS)
        canvas.alpha_composite(im, ((size - im.width) // 2, (size - im.height) // 2))
    else:
        title = status_item_title(R, item) or "?"
        d = ImageDraw.Draw(canvas)
        from .gui.image import _font

        f = _font(size * 0.8, True)
        text = title.strip()[:2]
        l, t, r, b = d.textbbox((0, 0), text, font=f)
        d.text(((size - (r - l)) / 2 - l, (size - (b - t)) / 2 - t), text, fill=(255, 255, 255, 255), font=f)
    return canvas.tobytes()


def status_item_clicked(R: Runtime, item: int, show_menu) -> None:
    st = _si(R, item)
    if st.menu:
        delegate = appkit._menu(R, st.menu).__dict__.get("delegate", 0)
        for sel_name in ("menuNeedsUpdate:", "menuWillOpen:"):
            if delegate and R.responds(delegate, sel_name):
                R.send(delegate, sel_name, st.menu)
        show_menu(item, st.menu)
        if delegate and R.responds(delegate, "menuDidClose:"):
            R.send(delegate, "menuDidClose:", st.menu)
        return
    button = st.button
    bv = view(R, button) if button else None
    if bv is not None and bv.action:
        appkit.perform_action(R, bv.action, bv.target, button)
    elif st.action:
        appkit.perform_action(R, st.action, st.target, item)


# ======================================================================= menus

@_new("NSMenu", "insertItem:atIndex:")
def _menu_insert(R, obj, sel):
    items = appkit._menu(R, obj).items
    items.insert(min(R.x(3), len(items)), R.x(2))


@_new("NSMenu", "insertItemWithTitle:action:keyEquivalent:atIndex:")
def _menu_insert_titled(R, obj, sel):
    it = R.send(R.send(R.host("NSMenuItem").addr, "alloc"), "initWithTitle:action:keyEquivalent:",
                R.x(2), R.x(3), R.x(4))
    items = appkit._menu(R, obj).items
    items.insert(min(R.x(5), len(items)), it)
    R.ret(it)


@_new("NSMenu", "removeItem:")
def _menu_remove(R, obj, sel):
    items = appkit._menu(R, obj).items
    if R.x(2) in items:
        items.remove(R.x(2))


@_new("NSMenu", "removeItemAtIndex:")
def _menu_remove_at(R, obj, sel):
    items = appkit._menu(R, obj).items
    if R.x(2) < len(items):
        del items[R.x(2)]


@_new("NSMenu", "itemAtIndex:")
def _menu_item_at(R, obj, sel):
    items = appkit._menu(R, obj).items
    R.ret(items[R.x(2)] if R.x(2) < len(items) else 0)


@_new("NSMenu", "numberOfItems")
def _menu_count(R, obj, sel):
    R.ret(len(appkit._menu(R, obj).items))


@_new("NSMenu", "itemWithTitle:")
def _menu_item_titled(R, obj, sel):
    title = py_str(R, R.x(2))
    R.ret(next((i for i in appkit._menu(R, obj).items if appkit._item(R, i).title == title), 0))


@_new("NSMenu", "itemWithTag:")
def _menu_item_tagged(R, obj, sel):
    R.ret(next((i for i in appkit._menu(R, obj).items if appkit._item(R, i).tag == R.x(2)), 0))


@_new("NSMenu", "indexOfItem:")
def _menu_index(R, obj, sel):
    items = appkit._menu(R, obj).items
    R.ret(items.index(R.x(2)) if R.x(2) in items else 0xFFFFFFFFFFFFFFFF)


@_new("NSMenu", "indexOfItemWithTitle:", "indexOfItemWithTag:", "indexOfItemWithSubmenu:",
      "indexOfItemWithTarget:andAction:")
def _menu_index_with(R, obj, sel):
    items = appkit._menu(R, obj).items
    for i, it_obj in enumerate(items):
        it = appkit._item(R, it_obj)
        if ((sel == "indexOfItemWithTitle:" and it.title == py_str(R, R.x(2)))
                or (sel == "indexOfItemWithTag:" and it.tag == R.x(2))
                or (sel == "indexOfItemWithSubmenu:" and it.submenu == R.x(2))
                or (sel.startswith("indexOfItemWithTarget") and it.target == R.x(2)
                    and it.action == (R.sel_name(R.x(3)) if R.x(3) else None))):
            return R.ret(i)
    R.ret(0xFFFFFFFFFFFFFFFF)


@_new("NSMenu", "setDelegate:")
def _menu_set_delegate(R, obj, sel):
    appkit._menu(R, obj).delegate = R.x(2)


@_new("NSMenu", "delegate")
def _menu_delegate(R, obj, sel):
    R.ret(getattr(appkit._menu(R, obj), "delegate", 0))


@_new("NSMenu", "title")
def _menu_title(R, obj, sel):
    R.ret(new_string(R, appkit._menu(R, obj).title))


@_new("NSMenu", "setTitle:")
def _menu_set_title(R, obj, sel):
    appkit._menu(R, obj).title = py_str(R, R.x(2)) if R.x(2) else ""


@_new("NSMenu", "setItemArray:")
def _menu_set_items(R, obj, sel):
    from .foundation_collections import _items

    appkit._menu(R, obj).items = _items(R, R.x(2))


@_new("NSMenu", "update", "setShowsStateColumn:", "setMinimumWidth:", "setFont:", "cancelTracking",
      "cancelTrackingWithoutAnimation", "setAllowsContextMenuPlugIns:", "performActionForItemAtIndex:",
      "setUserInterfaceLayoutDirection:", "setAppearance:", "itemChanged:")
def _menu_noop2(R, obj, sel):
    if sel == "performActionForItemAtIndex:":
        items = appkit._menu(R, obj).items
        if R.x(2) < len(items):
            appkit.menu_activated(R, items[R.x(2)])


@_new("NSMenu", "autoenablesItems")
def _menu_autoenables(R, obj, sel):
    R.ret(1 if appkit._menu(R, obj).autoenables else 0)


@method("NSMenu", "setAutoenablesItems:")
def _menu_set_autoenables(R, obj, sel):
    appkit._menu(R, obj).autoenables = bool(R.x(2) & 0xFF)


@_new("NSMenu", "supermenu")
def _menu_supermenu(R, obj, sel):
    for menu in R.data_cells.get("menus", []):
        if any(appkit._item(R, i).submenu == obj for i in appkit._menu(R, menu).items):
            return R.ret(menu)
    R.ret(0)


@_new("NSMenu", "highlightedItem")
def _menu_highlighted(R, obj, sel):
    R.ret(0)


@_cls_new("NSMenu", "menuBarVisible")
def _menu_bar_visible(R, cls, sel):
    R.ret(1)


@_new("NSMenuItem", "setState:")
def _mi_set_state(R, obj, sel):
    appkit._item(R, obj).state = R.x(2)


@_new("NSMenuItem", "state")
def _mi_state(R, obj, sel):
    R.ret(getattr(appkit._item(R, obj), "state", 0) & 0xFFFFFFFFFFFFFFFF)


@_new("NSMenuItem", "setEnabled:")
def _mi_set_enabled(R, obj, sel):
    appkit._item(R, obj).enabled = bool(R.x(2) & 0xFF)


@_new("NSMenuItem", "isEnabled")
def _mi_enabled(R, obj, sel):
    R.ret(1 if appkit._item(R, obj).enabled else 0)


@_new("NSMenuItem", "setHidden:")
def _mi_set_hidden(R, obj, sel):
    appkit._item(R, obj).hidden = bool(R.x(2) & 0xFF)


@_new("NSMenuItem", "isHidden")
def _mi_hidden(R, obj, sel):
    R.ret(1 if getattr(appkit._item(R, obj), "hidden", False) else 0)


@_new("NSMenuItem", "setRepresentedObject:")
def _mi_set_represented(R, obj, sel):
    appkit._item(R, obj).represented = R.x(2)


@_new("NSMenuItem", "representedObject")
def _mi_represented(R, obj, sel):
    R.ret(getattr(appkit._item(R, obj), "represented", 0))


@_new("NSMenuItem", "isSeparatorItem")
def _mi_is_separator(R, obj, sel):
    R.ret(1 if appkit._item(R, obj).separator else 0)


@_new("NSMenuItem", "hasSubmenu")
def _mi_has_submenu(R, obj, sel):
    R.ret(1 if appkit._item(R, obj).submenu else 0)


@_new("NSMenuItem", "keyEquivalent")
def _mi_key(R, obj, sel):
    R.ret(new_string(R, appkit._item(R, obj).key))


@_new("NSMenuItem", "setKeyEquivalent:")
def _mi_set_key(R, obj, sel):
    appkit._item(R, obj).key = py_str(R, R.x(2)) if R.x(2) else ""


@_new("NSMenuItem", "menu")
def _mi_menu(R, obj, sel):
    R.ret(appkit.menu_of(R, obj))


@_new("NSMenuItem", "setImage:")
def _mi_set_image(R, obj, sel):
    appkit._item(R, obj).image = R.x(2)


@_new("NSMenuItem", "image")
def _mi_image(R, obj, sel):
    R.ret(getattr(appkit._item(R, obj), "image", 0))


@_new("NSMenuItem", "init")
def _mi_init(R, obj, sel):
    appkit._item(R, obj)
    R.ret(obj)


# ======================================================================= alerts

def _alert(R: Runtime, obj: int) -> dict:
    a = R.state.get(obj)
    if not isinstance(a, dict):
        a = R.state[obj] = {"message": "", "info": "", "buttons": []}
    return a


@_cls_new("NSAlert", "alertWithMessageText:defaultButton:alternateButton:otherButton:informativeTextWithFormat:")
def _alert_legacy(R, cls, sel):
    from .foundation import ns_format

    obj = R.send(R.send(cls, "alloc"), "init")
    a = _alert(R, obj)
    a["message"] = py_str(R, R.x(2)) if R.x(2) else ""
    a["buttons"] = [py_str(R, b) for b in (R.x(3), R.x(4), R.x(5)) if b] or ["OK"]
    a["legacy"] = True
    a["info"] = ns_format(R, py_str(R, R.x(6)), R.m.sp) if R.x(6) else ""
    R.ret(obj)


@_cls_new("NSAlert", "alertWithError:")
def _alert_error(R, cls, sel):
    obj = R.send(R.send(cls, "alloc"), "init")
    err = R.x(2)
    desc = R.send(err, "localizedDescription") if err else 0
    _alert(R, obj)["message"] = py_str(R, desc) if desc else "An error occurred."
    R.ret(obj)


@_new("NSAlert", "messageText")
def _alert_message_text(R, obj, sel):
    R.ret(new_string(R, _alert(R, obj)["message"]))


@_new("NSAlert", "informativeText")
def _alert_info_text(R, obj, sel):
    R.ret(new_string(R, _alert(R, obj)["info"]))


@_new("NSAlert", "suppressionButton")
def _alert_suppression(R, obj, sel):
    a = _alert(R, obj)
    if "suppression" not in a:
        a["suppression"] = R.send(R.host("NSButton").addr, "checkboxWithTitle:target:action:",
                                  new_string(R, "Do not show this message again"), 0, 0)
    R.ret(a["suppression"])


@_new("NSAlert", "buttons")
def _alert_buttons(R, obj, sel):
    a = _alert(R, obj)
    objs = a.setdefault("button_objs", [])
    while len(objs) < len(a["buttons"]):
        objs.append(R.send(R.host("NSButton").addr, "buttonWithTitle:target:action:",
                           new_string(R, a["buttons"][len(objs)]), 0, 0))
    R.ret(new_array(R, objs))


@_new("NSAlert", "window")
def _alert_window(R, obj, sel):
    a = _alert(R, obj)
    if "window" not in a:
        a["window"] = R.send(R.host("NSPanel").addr, "alloc")
        R.send(a["window"], "init")
    R.ret(a["window"])


@_new("NSAlert", "setShowsHelp:", "setDelegate:", "setHelpAnchor:", "layout", "setAccessoryView:")
def _alert_noop2(R, obj, sel):
    pass


@_new("NSAlert", "beginSheetModalForWindow:completionHandler:")
def _alert_sheet(R, obj, sel):
    a = _alert(R, obj)
    index = gui(R).message_box(a["message"], a["info"], a["buttons"] or ["OK"])
    if R.x(3):
        call_block(R, R.x(3), 1000 + index)


@_new("NSAlert", "beginSheetModalForWindow:modalDelegate:didEndSelector:contextInfo:")
def _alert_sheet_legacy(R, obj, sel):
    a = _alert(R, obj)
    index = gui(R).message_box(a["message"], a["info"], a["buttons"] or ["OK"])
    if R.x(3) and R.x(4):
        R.send(R.x(3), R.sel_name(R.x(4)), obj, 1000 + index, R.x(5))


# ======================================================================= the application, fonts, workspace

@_new("NSApplication", "isActive")
def _app_is_active(R, obj, sel):
    R.ret(1)


@_new("NSApplication", "isHidden", "isRunning")
def _app_is_hidden(R, obj, sel):
    R.ret(1 if sel == "isRunning" and app_state(R).running else 0)


@_new("NSApplication", "activationPolicy")
def _app_activation_policy(R, obj, sel):
    R.ret(R.state.get(("policy", obj), 0))


@_new("NSApplication", "applicationIconImage")
def _app_icon_image(R, obj, sel):
    R.ret(named_image(R, "NSApplicationIcon"))


@_new("NSApplication", "orderFrontStandardAboutPanel:", "orderFrontStandardAboutPanelWithOptions:")
def _app_about(R, obj, sel):
    from .foundation import info_plist

    info = info_plist(R)
    name = info.get("CFBundleName") or info.get("CFBundleExecutable", "")
    version = info.get("CFBundleShortVersionString", "")
    build = info.get("CFBundleVersion", "")
    text = f"Version {version}" + (f" ({build})" if build and build != version else "")
    copyright_ = info.get("NSHumanReadableCopyright", "")
    gui(R).message_box(name, (text + ("\n" + copyright_ if copyright_ else "")).strip(), ["OK"])


@_new("NSApplication", "servicesMenu", "windowsMenu", "helpMenu")
def _app_menus(R, obj, sel):
    R.ret(R.state.get(("menu", sel, obj), 0))


@_new("NSApplication", "effectiveAppearance", "appearance")
def _app_appearance(R, obj, sel):
    R.ret(_appearance(R, "NSAppearanceNameAqua"))


@_new("NSApplication", "presentationOptions", "currentSystemPresentationOptions")
def _app_presentation(R, obj, sel):
    R.ret(0)


@_new("NSApplication", "dockTile")
def _app_dock_tile(R, obj, sel):
    tile = R.data_cells.get("dock_tile")
    if tile is None:
        tile = R.data_cells["dock_tile"] = R.alloc(R.host("NSDockTile"))
    R.ret(tile)


@_new("NSApplication", "setWindowsNeedUpdate:",
      "updateWindows", "registerServicesMenuSendTypes:returnTypes:", "registerUserInterfaceItemSearchHandler:",
      "setAutomaticCustomizeTouchBarMenuItemEnabled:", "replyToApplicationShouldTerminate:",
      "replyToOpenOrPrint:", "disableRelaunchOnLogin", "enableRelaunchOnLogin", "cancelUserAttentionRequest:",
      "orderFrontCharacterPalette:", "orderFrontColorPanel:", "unhideWithoutActivation", "hideOtherApplications:",
      "unhideAllApplications:", "yieldActivationToApplication:", "setDockTile:", "deactivate", "preventWindowOrdering")
def _app_noop2(R, obj, sel):
    pass


@_new("NSApplication", "attachedSheet")
def _app_no_window(R, obj, sel):
    R.ret(0)


@_new("NSApplication", "userInterfaceLayoutDirection")
def _app_layout_direction(R, obj, sel):
    R.ret(0)


@_new("NSApplication", "isFullKeyboardAccessEnabled", "isAutomaticCustomizeTouchBarMenuItemEnabled")
def _app_no(R, obj, sel):
    R.ret(0)


@_cls_new("NSFont", "smallSystemFontSize")
def _font_small(R, cls, sel):
    R.ret_d(11.0)


@_cls_new("NSFont", "labelFontSize")
def _font_label_size(R, cls, sel):
    R.ret_d(10.0)


@_cls_new("NSFont", "menuFontOfSize:", "menuBarFontOfSize:", "toolTipsFontOfSize:", "titleBarFontOfSize:",
          "paletteFontOfSize:")
def _font_ui(R, cls, sel):
    R.ret(appkit._font(R, R.d(0) or 13.0, sel.startswith("titleBar")))


@_new("NSFont", "fontName", "familyName", "displayName")
def _font_name(R, obj, sel):
    st = R.state.get(obj)
    bold = isinstance(st, tuple) and len(st) > 1 and st[1]
    name = {"fontName": ".AppleSystemUIFont" + ("Bold" if bold else ""), "familyName": ".AppleSystemUIFont",
            "displayName": "System Font" + (" Bold" if bold else "")}[sel]
    R.ret(new_string(R, name))


def _font_size_of(R: Runtime, obj: int) -> float:
    st = R.state.get(obj)
    return float(st[0]) if isinstance(st, tuple) and st else 13.0


@_new("NSFont", "ascender", "descender", "capHeight", "xHeight", "leading", "underlinePosition",
      "underlineThickness")
def _font_metric(R, obj, sel):
    s = _font_size_of(R, obj)
    R.ret_d({"ascender": 0.95, "descender": -0.24, "capHeight": 0.70, "xHeight": 0.52, "leading": 0.0,
             "underlinePosition": -0.12, "underlineThickness": 0.05}[sel] * s)


@_new("NSFont", "boundingRectForFont")
def _font_bounds(R, obj, sel):
    s = _font_size_of(R, obj)
    R.ret_d(-0.3 * s, -0.3 * s, 1.6 * s, 1.3 * s)


@_new("NSFont", "fontDescriptor", "screenFont", "printerFont")
def _font_self(R, obj, sel):
    R.ret(obj)


@_new("NSFont", "isFixedPitch")
def _font_fixed(R, obj, sel):
    R.ret(0)


def _workspace_center(R: Runtime) -> int:
    nc = R.data_cells.get("workspace_nc")
    if nc is None:
        nc = R.data_cells["workspace_nc"] = R.alloc(R.host("NSNotificationCenter"))
    return nc


@_new("NSWorkspace", "notificationCenter")
def _ws_center(R, obj, sel):
    R.ret(_workspace_center(R))


@_new("NSWorkspace", "openFile:", "openFile:withApplication:", "openURL:", "selectFile:inFileViewerRootedAtPath:",
      "launchApplication:", "openURLs:withAppBundleIdentifier:options:additionalEventParamDescriptor:"
      "launchIdentifiers:")
def _ws_open(R, obj, sel):
    from .foundation_extras import url_text

    target = R.x(2)
    if not target:
        return R.ret(0)
    if sel.startswith("openURLs"):
        return R.ret(0)
    text = url_text(R, target) if R.is_kind(target, "NSURL") else py_str(R, target)
    if sel == "selectFile:inFileViewerRootedAtPath:" or text.startswith("/") or text.startswith("file:"):
        if text.startswith("file://"):
            text = text[7:]
        text = R.m.map_path(text)
    R.ret(1 if _host_open(text, select=sel.startswith("selectFile")) else 0)


def _host_open(target: str, select: bool = False) -> bool:
    """Open a URL or file with the host's own handler (Explorer, the browser) — never during tests."""
    if os.environ.get("MACTOWIN_GUI") == "image" or os.environ.get("MACTOWIN_NO_OPEN"):
        sys.stderr.write(f"[appkit] open {target}\n")
        return True
    try:
        if os.name == "nt":
            if select:
                import subprocess

                subprocess.Popen(["explorer", "/select,", target])
            else:
                os.startfile(target)  # type: ignore[attr-defined]
            return True
        import webbrowser

        return webbrowser.open(target)
    except OSError:
        return False


@_new("NSWorkspace", "openURL:configuration:completionHandler:", "openApplicationAtURL:configuration:"
      "completionHandler:")
def _ws_open_config(R, obj, sel):
    from .foundation_extras import url_text

    if R.x(2) and sel.startswith("openURL"):
        _host_open(url_text(R, R.x(2)))
    if R.x(4):
        call_block(R, R.x(4), 0, 0)


@_new("NSWorkspace", "activateFileViewerSelectingURLs:")
def _ws_reveal(R, obj, sel):
    from .foundation_collections import _items
    from .foundation_extras import url_path

    for u in _items(R, R.x(2))[:1]:
        _host_open(R.m.map_path(url_path(R, u)), select=True)


@_new("NSWorkspace", "URLForApplicationWithBundleIdentifier:", "fullPathForApplication:",
      "absolutePathForAppBundleWithIdentifier:", "URLForApplicationToOpenURL:")
def _ws_app_url(R, obj, sel):
    R.ret(0)


@_new("NSWorkspace", "iconForFile:", "iconForFileType:", "iconForFiles:", "iconForContentType:")
def _ws_icon(R, obj, sel):
    st = ImageState("NSFolder", (32.0, 32.0))
    R.ret(_new_image(R, st))


@_new("NSWorkspace", "frontmostApplication", "menuBarOwningApplication")
def _ws_front(R, obj, sel):
    R.ret(_current_app(R))


@_new("NSWorkspace", "runningApplications")
def _ws_running(R, obj, sel):
    R.ret(new_array(R, [_current_app(R)]))


@_new("NSWorkspace", "isFilePackageAtPath:")
def _ws_is_package(R, obj, sel):
    p = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(1 if os.path.splitext(p)[1].lower() in (".app", ".bundle", ".framework", ".plugin", ".rtfd") else 0)


@_new("NSWorkspace", "setIcon:forFile:options:", "recycleURLs:completionHandler:",
      "accessibilityDisplayShouldReduceMotion", "accessibilityDisplayShouldIncreaseContrast",
      "accessibilityDisplayShouldReduceTransparency", "accessibilityDisplayShouldDifferentiateWithoutColor",
      "isSwitchControlEnabled", "isVoiceOverEnabled", "noteFileSystemChanged:", "showSearchResultsForQueryString:")
def _ws_misc(R, obj, sel):
    if sel == "recycleURLs:completionHandler:" and R.x(3):
        call_block(R, R.x(3), 0, 0)
    R.ret(0)


@_new("NSWorkspace", "typeOfFile:error:")
def _ws_type(R, obj, sel):
    p = py_str(R, R.x(2)) if R.x(2) else ""
    ext = os.path.splitext(p)[1].lstrip(".").lower()
    uti = {"txt": "public.plain-text", "png": "public.png", "jpg": "public.jpeg", "jpeg": "public.jpeg",
           "pdf": "com.adobe.pdf", "html": "public.html", "app": "com.apple.application-bundle",
           "torrent": "org.bittorrent.torrent"}.get(ext, "public.data" if ext else "public.folder")
    R.ret(new_string(R, uti))


def _current_app(R: Runtime) -> int:
    app = R.data_cells.get("current_running_app")
    if app is None:
        app = R.send(R.host("NSRunningApplication").addr, "currentApplication")
        R.data_cells["current_running_app"] = app
    return app


@_cls_new("NSRunningApplication", "runningApplicationsWithBundleIdentifier:")
def _ra_with_id(R, cls, sel):
    from .foundation import info_plist

    want = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(new_array(R, [_current_app(R)] if want and want == info_plist(R).get("CFBundleIdentifier") else []))


@_cls_new("NSRunningApplication", "runningApplicationWithProcessIdentifier:")
def _ra_with_pid(R, cls, sel):
    R.ret(_current_app(R) if R.x(2) & 0xFFFFFFFF == os.getpid() else 0)


@_cls_new("NSRunningApplication", "terminateAutomaticallyTerminableApplications")
def _ra_terminate_all(R, cls, sel):
    pass


@_new("NSRunningApplication", "bundleIdentifier", "localizedName")
def _ra_info(R, obj, sel):
    from .foundation import info_plist

    info = info_plist(R)
    v = info.get("CFBundleIdentifier") if sel == "bundleIdentifier" else (
        info.get("CFBundleDisplayName") or info.get("CFBundleName") or info.get("CFBundleExecutable"))
    R.ret(new_string(R, v) if v else 0)


@_new("NSRunningApplication", "processIdentifier")
def _ra_pid(R, obj, sel):
    R.ret(os.getpid())


@_new("NSRunningApplication", "bundleURL", "executableURL")
def _ra_urls(R, obj, sel):
    bundle = R.send(R.host("NSBundle").addr, "mainBundle")
    R.ret(R.send(bundle, "bundleURL" if sel == "bundleURL" else "executableURL"))


@_new("NSRunningApplication", "icon")
def _ra_icon(R, obj, sel):
    R.ret(named_image(R, "NSApplicationIcon"))


@_new("NSRunningApplication", "isActive", "isFinishedLaunching", "ownsMenuBar")
def _ra_yes(R, obj, sel):
    R.ret(1)


@_new("NSRunningApplication", "isHidden", "isTerminated", "activationPolicy", "executableArchitecture")
def _ra_no(R, obj, sel):
    R.ret(0x0100000C if sel == "executableArchitecture" else 0)


@_new("NSRunningApplication", "terminate", "forceTerminate", "hide", "unhide")
def _ra_act(R, obj, sel):
    if sel in ("terminate", "forceTerminate") and obj == _current_app(R):
        appkit.terminate(R)
    R.ret(1)


@_new("NSRunningApplication", "launchDate")
def _ra_launch(R, obj, sel):
    from .foundation_time import new_date
    import time as _time

    started = R.data_cells.setdefault("launch_time", _time.time())
    R.ret(new_date(R, started))


# ======================================================================= controllers, documents, misc classes

@_cls_new("NSUserDefaultsController", "sharedUserDefaultsController")
def _udc_shared(R, cls, sel):
    c = R.data_cells.get("udc")
    if c is None:
        c = R.data_cells["udc"] = R.alloc(R.by_addr[cls])
    R.ret(c)


@_new("NSUserDefaultsController", "defaults")
def _udc_defaults(R, obj, sel):
    R.ret(R.send(R.host("NSUserDefaults").addr, "standardUserDefaults"))


@_new("NSUserDefaultsController", "values")
def _udc_values(R, obj, sel):
    R.ret(R.send(R.host("NSUserDefaults").addr, "standardUserDefaults"))   # valueForKey: reads defaults


@_new("NSUserDefaultsController", "setAppliesImmediately:", "setInitialValues:", "save:", "revert:",
      "revertToInitialValues:")
def _udc_noop(R, obj, sel):
    pass


@_new("NSUserDefaultsController", "appliesImmediately", "hasUnappliedChanges")
def _udc_applies(R, obj, sel):
    R.ret(1 if sel == "appliesImmediately" else 0)


@_new("NSUserDefaults", "valueForKey:")
def _ud_value_for_key(R, obj, sel):
    R.ret(R.send(obj, "objectForKey:", R.x(2)))


@_new("NSUserDefaults", "setValue:forKey:")
def _ud_set_value(R, obj, sel):
    if R.x(2):
        R.send(obj, "setObject:forKey:", R.x(2), R.x(3))
    else:
        R.send(obj, "removeObjectForKey:", R.x(3))


@_new("NSUserDefaults", "valueForKeyPath:")
def _ud_value_for_key_path(R, obj, sel):
    path = py_str(R, R.x(2))
    if path.startswith("values."):
        path = path[len("values."):]
    first, _, rest = path.partition(".")
    v = R.send(obj, "objectForKey:", new_string(R, first))
    R.ret(R.send(v, "valueForKeyPath:", new_string(R, rest)) if rest and v else v)


@_cls_new("NSDocumentController", "sharedDocumentController")
def _dc_shared(R, cls, sel):
    c = R.data_cells.get("document_controller")
    if c is None:
        c = R.data_cells["document_controller"] = R.alloc(R.by_addr[cls])
        R.send(c, "init")
    R.ret(c)


@_new("NSDocumentController", "init")
def _dc_init(R, obj, sel):
    R.data_cells.setdefault("document_controller", obj)
    R.ret(obj)


@_new("NSDocumentController", "documents", "recentDocumentURLs")
def _dc_documents(R, obj, sel):
    R.ret(new_array(R, list(R.data_cells.get("recent_documents", [])) if sel == "recentDocumentURLs" else []))


@_new("NSDocumentController", "currentDocument")
def _dc_current(R, obj, sel):
    R.ret(0)


@_new("NSDocumentController", "noteNewRecentDocumentURL:", "noteNewRecentDocument:")
def _dc_note(R, obj, sel):
    lst = R.data_cells.setdefault("recent_documents", [])
    if R.x(2) and R.x(2) not in lst:
        lst.insert(0, R.x(2))


@_new("NSDocumentController", "clearRecentDocuments:")
def _dc_clear(R, obj, sel):
    R.data_cells["recent_documents"] = []


@_new("NSDocumentController", "maximumRecentDocumentCount")
def _dc_max(R, obj, sel):
    R.ret(10)


@_new("NSDocumentController", "setAutosavingDelay:", "addDocument:", "removeDocument:")
def _dc_noop(R, obj, sel):
    pass


@_new("NSDocumentController", "autosavingDelay")
def _dc_autosave(R, obj, sel):
    R.ret_d(0.0)


@_cls_new("NSSound", "soundNamed:")
def _sound_named(R, cls, sel):
    snd = R.alloc(R.by_addr[cls])
    R.state[snd] = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(snd)


@_new("NSSound", "initWithContentsOfFile:byReference:", "initWithContentsOfURL:byReference:", "initWithData:")
def _sound_init(R, obj, sel):
    R.state[obj] = "file"
    R.ret(obj)


@_new("NSSound", "play")
def _sound_play(R, obj, sel):
    if os.name == "nt" and os.environ.get("MACTOWIN_GUI") != "image":
        try:
            import winsound

            winsound.MessageBeep()
        except (ImportError, RuntimeError):
            pass
    R.ret(1)


@_new("NSSound", "stop", "pause", "resume", "setVolume:", "setLoops:", "setDelegate:", "setName:")
def _sound_noop(R, obj, sel):
    R.ret(1)


@_new("NSSound", "isPlaying")
def _sound_playing(R, obj, sel):
    R.ret(0)


@libc("NSBeep")
def _ns_beep(L):
    L.ret(0)


@_cls_new("NSCursor", "arrowCursor", "IBeamCursor", "pointingHandCursor", "closedHandCursor", "openHandCursor",
          "resizeLeftRightCursor", "resizeUpDownCursor", "crosshairCursor", "operationNotAllowedCursor",
          "dragCopyCursor", "currentCursor", "currentSystemCursor", "contextualMenuCursor", "disappearingItemCursor",
          "resizeLeftCursor", "resizeRightCursor", "resizeUpCursor", "resizeDownCursor", "dragLinkCursor",
          "IBeamCursorForVerticalLayout")
def _cursor(R, cls, sel):
    cache = R.data_cells.setdefault("cursors", {})
    if sel not in cache:
        cache[sel] = R.alloc(R.by_addr[cls])
    R.ret(cache[sel])


@_cls_new("NSCursor", "hide", "unhide", "setHiddenUntilMouseMoves:", "pop")
def _cursor_class_noop(R, cls, sel):
    pass


@_new("NSCursor", "set", "push", "pop", "setOnMouseEntered:", "setOnMouseExited:", "mouseEntered:", "mouseExited:")
def _cursor_noop(R, obj, sel):
    pass


@_new("NSCursor", "initWithImage:hotSpot:")
def _cursor_init(R, obj, sel):
    R.ret(obj)


def _appearance(R: Runtime, name: str) -> int:
    cache = R.data_cells.setdefault("appearances", {})
    if name not in cache:
        obj = R.alloc(R.host("NSAppearance"))
        R.state[obj] = name
        cache[name] = obj
    return cache[name]


@_cls_new("NSAppearance", "appearanceNamed:")
def _appearance_named(R, cls, sel):
    R.ret(_appearance(R, py_str(R, R.x(2)) if R.x(2) else "NSAppearanceNameAqua"))


@_cls_new("NSAppearance", "currentAppearance", "currentDrawingAppearance")
def _appearance_current(R, cls, sel):
    R.ret(_appearance(R, "NSAppearanceNameAqua"))


@_cls_new("NSAppearance", "setCurrentAppearance:")
def _appearance_set_current(R, cls, sel):
    pass


@_new("NSAppearance", "name")
def _appearance_name(R, obj, sel):
    R.ret(new_string(R, R.state.get(obj, "NSAppearanceNameAqua")))


@_new("NSAppearance", "bestMatchFromAppearancesWithNames:")
def _appearance_best(R, obj, sel):
    from .foundation_collections import _items

    names = _items(R, R.x(2))
    mine = R.state.get(obj, "NSAppearanceNameAqua")
    R.ret(next((n for n in names if py_str(R, n) == mine), names[0] if names else 0))


@_new("NSAppearance", "performAsCurrentDrawingAppearance:")
def _appearance_perform(R, obj, sel):
    call_block(R, R.x(2))


@_new("NSAppearance", "allowsVibrancy")
def _appearance_vibrancy(R, obj, sel):
    R.ret(0)


@_new("NSView", "effectiveAppearance", "appearance")
@_new("NSWindow", "effectiveAppearance", "appearance")
def _view_appearance(R, obj, sel):
    R.ret(_appearance(R, "NSAppearanceNameAqua"))


@_cls_new("NSHelpManager", "sharedHelpManager")
def _help_manager(R, cls, sel):
    R.ret(R.data_cells.get("help") or R.data_cells.setdefault("help", R.alloc(R.by_addr[cls])))


@_new("NSHelpManager", "registerBooksInBundle:", "openHelpAnchor:inBook:", "setContextHelp:forObject:")
def _help_noop(R, obj, sel):
    R.ret(1)


@_cls_new("NSAnimationContext", "runAnimationGroup:completionHandler:", "runAnimationGroup:")
def _anim_group(R, cls, sel):
    ctx = R.data_cells.get("anim_ctx") or R.data_cells.setdefault("anim_ctx", R.alloc(R.by_addr[cls]))
    call_block(R, R.x(2), ctx)
    if sel.endswith("completionHandler:") and R.x(3):
        call_block(R, R.x(3))


@_cls_new("NSAnimationContext", "currentContext")
def _anim_current(R, cls, sel):
    R.ret(R.data_cells.get("anim_ctx") or R.data_cells.setdefault("anim_ctx", R.alloc(R.by_addr[cls])))


@_cls_new("NSAnimationContext", "beginGrouping", "endGrouping")
def _anim_grouping(R, cls, sel):
    pass


@_new("NSTrackingArea", "initWithRect:options:owner:userInfo:")
def _tracking_init(R, obj, sel):
    R.state[obj] = (R.d(0), R.d(1), R.d(2), R.d(3), R.x(2), R.x(3))
    R.ret(obj)


@_new("NSView", "addTrackingArea:", "removeTrackingArea:", "updateTrackingAreas", "addCursorRect:cursor:",
      "discardCursorRects", "resetCursorRects", "setWantsLayer:", "setLayerContentsRedrawPolicy:",
      "setCanDrawSubviewsIntoLayer:", "setAppearance:", "registerForDraggedTypes:", "unregisterDraggedTypes",
      "setAccessibilityLabel:", "setAccessibilityIdentifier:", "setAccessibilityElement:", "setAccessibilityRole:",
      "setFocusRingType:", "setToolTip:", "setPostsFrameChangedNotifications:", "setPostsBoundsChangedNotifications:",
      "setAlphaValue:", "setShadow:", "setCompositingFilter:", "setContentFilters:", "setBackgroundFilters:",
      "setUserInterfaceLayoutDirection:", "setClipsToBounds:", "setLayer:", "setMenu:", "scrollRectToVisible:",
      "setBoundsOrigin:", "setBoundsSize:", "setFrameRotation:", "setBoundsRotation:")
def _view_noop2(R, obj, sel):
    if sel == "setToolTip:":
        R.state[("tooltip", obj)] = py_str(R, R.x(2)) if R.x(2) else ""
    elif sel == "setMenu:":
        R.state[("menu", obj)] = R.x(2)
    R.ret(0)


@_new("NSView", "trackingAreas")
def _view_tracking(R, obj, sel):
    R.ret(new_array(R, []))


@_new("NSView", "menu")
def _view_menu(R, obj, sel):
    R.ret(R.state.get(("menu", obj), 0))


@_new("NSView", "toolTip")
def _view_tooltip(R, obj, sel):
    t = R.state.get(("tooltip", obj))
    R.ret(new_string(R, t) if t else 0)


@_new("NSView", "wantsLayer", "isOpaque", "inLiveResize", "canBecomeKeyView", "needsLayout", "needsDisplay")
def _view_no(R, obj, sel):
    R.ret(0)


@_new("NSView", "alphaValue")
def _view_alpha(R, obj, sel):
    R.ret_d(1.0)


@_new("NSView", "layer")
def _view_layer(R, obj, sel):
    R.ret(0)


@_new("NSView", "userInterfaceLayoutDirection", "focusRingType")
def _view_zero(R, obj, sel):
    R.ret(0)


# ---------------------------------------------------------------- event monitors

@_cls_new("NSEvent", "addLocalMonitorForEventsMatchingMask:handler:",
          "addGlobalMonitorForEventsMatchingMask:handler:")
def _event_monitor(R, cls, sel):
    mon = R.alloc(R.host("NSObject"))
    R.data_cells.setdefault("event_monitors", {})[mon] = (R.x(2), R.x(3), "Global" in sel)
    R.ret(mon)


@_cls_new("NSEvent", "removeMonitor:")
def _event_remove_monitor(R, cls, sel):
    R.data_cells.setdefault("event_monitors", {}).pop(R.x(2), None)


@_cls_new("NSEvent", "mouseLocation")
def _event_mouse(R, cls, sel):
    R.ret_d(0.0, 0.0)


@_cls_new("NSEvent", "doubleClickInterval", "keyRepeatDelay", "keyRepeatInterval")
def _event_intervals(R, cls, sel):
    R.ret_d({"doubleClickInterval": 0.5, "keyRepeatDelay": 0.5, "keyRepeatInterval": 0.083}[sel])


@_cls_new("NSEvent", "pressedMouseButtons")
def _event_buttons(R, cls, sel):
    R.ret(0)


@_cls_new("NSEvent", "isSwipeTrackingFromScrollEventsEnabled", "isMouseCoalescingEnabled")
def _event_flags(R, cls, sel):
    R.ret(0)


@_cls_new("NSEvent", "otherEventWithType:location:modifierFlags:timestamp:windowNumber:context:subtype:data1:"
          "data2:", "keyEventWithType:location:modifierFlags:timestamp:windowNumber:context:characters:"
          "charactersIgnoringModifiers:isARepeat:keyCode:", "mouseEventWithType:location:modifierFlags:timestamp:"
          "windowNumber:context:eventNumber:clickCount:pressure:")
def _event_make(R, cls, sel):
    ev = R.alloc(R.by_addr[cls])
    R.state[ev] = {"type": R.x(2)}
    R.ret(ev)


# ---------------------------------------------------------------- pasteboard (in this process; the Windows
# clipboard for plain text)

def _board(R: Runtime, obj: int) -> dict:
    b = R.state.get(obj)
    if not isinstance(b, dict):
        b = R.state[obj] = {"items": {}, "count": 0}
    return b


@_cls_new("NSPasteboard", "generalPasteboard", "pasteboardWithName:", "pasteboardWithUniqueName")
def _pb_general(R, cls, sel):
    key = py_str(R, R.x(2)) if sel == "pasteboardWithName:" and R.x(2) else sel
    boards = R.data_cells.setdefault("pasteboards", {})
    if key not in boards or sel == "pasteboardWithUniqueName":
        boards[key] = R.alloc(R.by_addr[cls])
        _board(R, boards[key])
    R.ret(boards[key])


@_new("NSPasteboard", "clearContents", "declareTypes:owner:")
def _pb_clear(R, obj, sel):
    b = _board(R, obj)
    b["items"] = {}
    b["count"] += 1
    R.ret(b["count"])


@_new("NSPasteboard", "setString:forType:", "setData:forType:", "setPropertyList:forType:")
def _pb_set(R, obj, sel):
    b = _board(R, obj)
    t = py_str(R, R.x(3)) if R.x(3) else "public.utf8-plain-text"
    b["items"][t] = R.x(2)
    if sel == "setString:forType:" and t in ("public.utf8-plain-text", "NSStringPboardType"):
        _host_clipboard_set(py_str(R, R.x(2)) if R.x(2) else "")
    R.ret(1)


@_new("NSPasteboard", "stringForType:", "dataForType:", "propertyListForType:")
def _pb_get(R, obj, sel):
    b = _board(R, obj)
    t = py_str(R, R.x(2)) if R.x(2) else "public.utf8-plain-text"
    v = b["items"].get(t, 0)
    if not v and sel == "stringForType:" and t in ("public.utf8-plain-text", "NSStringPboardType"):
        text = _host_clipboard_get()
        v = new_string(R, text) if text is not None else 0
    R.ret(v)


@_new("NSPasteboard", "writeObjects:")
def _pb_write(R, obj, sel):
    from .foundation_collections import _items

    b = _board(R, obj)
    for o in _items(R, R.x(2)):
        if R.is_kind(o, "NSString"):
            b["items"]["public.utf8-plain-text"] = o
            _host_clipboard_set(py_str(R, o))
        elif R.is_kind(o, "NSURL"):
            b["items"]["public.url"] = o
    R.ret(1)


@_new("NSPasteboard", "readObjectsForClasses:options:")
def _pb_read(R, obj, sel):
    b = _board(R, obj)
    v = b["items"].get("public.utf8-plain-text") or b["items"].get("public.url")
    R.ret(new_array(R, [v] if v else []))


@_new("NSPasteboard", "types")
def _pb_types(R, obj, sel):
    R.ret(new_array(R, [new_string(R, t) for t in _board(R, obj)["items"]]))


@_new("NSPasteboard", "availableTypeFromArray:")
def _pb_available(R, obj, sel):
    from .foundation_collections import _items

    have = _board(R, obj)["items"]
    R.ret(next((t for t in _items(R, R.x(2)) if py_str(R, t) in have), 0))


@_new("NSPasteboard", "canReadObjectForClasses:options:")
def _pb_can_read(R, obj, sel):
    R.ret(1 if _board(R, obj)["items"] else 0)


@_new("NSPasteboard", "changeCount")
def _pb_change_count(R, obj, sel):
    R.ret(_board(R, obj)["count"])


@_new("NSPasteboard", "name")
def _pb_name(R, obj, sel):
    R.ret(new_string(R, "Apple CFPasteboard general"))


def _host_clipboard_set(text: str) -> None:
    if os.name != "nt" or os.environ.get("MACTOWIN_GUI") == "image":
        return
    try:
        import ctypes

        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        data = (text + "\0").encode("utf-16-le")
        if not u32.OpenClipboard(None):
            return
        try:
            u32.EmptyClipboard()
            h = k32.GlobalAlloc(0x0002, len(data))          # GMEM_MOVEABLE
            p = k32.GlobalLock(h)
            ctypes.memmove(p, data, len(data))
            k32.GlobalUnlock(h)
            u32.SetClipboardData(13, h)                     # CF_UNICODETEXT
        finally:
            u32.CloseClipboard()
    except (OSError, AttributeError):
        pass


def _host_clipboard_get() -> Optional[str]:
    if os.name != "nt" or os.environ.get("MACTOWIN_GUI") == "image":
        return None
    try:
        import ctypes

        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        u32.GetClipboardData.restype = ctypes.c_void_p
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        if not u32.OpenClipboard(None):
            return None
        try:
            h = u32.GetClipboardData(13)
            if not h:
                return None
            p = k32.GlobalLock(h)
            text = ctypes.wstring_at(p)
            k32.GlobalUnlock(h)
            return text
        finally:
            u32.CloseClipboard()
    except (OSError, AttributeError):
        return None


# ---------------------------------------------------------------- notifications (shown in the log)

@_cls_new("UNUserNotificationCenter", "currentNotificationCenter")
def _un_center(R, cls, sel):
    R.ret(R.data_cells.get("un_center") or R.data_cells.setdefault("un_center", R.alloc(R.by_addr[cls])))


@_new("UNUserNotificationCenter", "requestAuthorizationWithOptions:completionHandler:")
def _un_request(R, obj, sel):
    if R.x(3):
        call_block(R, R.x(3), 1, 0)


@_new("UNUserNotificationCenter", "getNotificationSettingsWithCompletionHandler:",
      "getDeliveredNotificationsWithCompletionHandler:", "getPendingNotificationRequestsWithCompletionHandler:")
def _un_get(R, obj, sel):
    if R.x(2):
        call_block(R, R.x(2), new_array(R, []) if "Delivered" in sel or "Pending" in sel else 0)


@_new("UNUserNotificationCenter", "addNotificationRequest:withCompletionHandler:")
def _un_add(R, obj, sel):
    sys.stderr.write("[notification] delivered\n")
    if R.x(3):
        call_block(R, R.x(3), 0)


@_new("UNUserNotificationCenter", "setDelegate:", "setNotificationCategories:", "removeAllDeliveredNotifications",
      "removeAllPendingNotificationRequests", "removeDeliveredNotificationsWithIdentifiers:",
      "removePendingNotificationRequestsWithIdentifiers:")
def _un_noop(R, obj, sel):
    pass


@_cls_new("UNNotificationAction", "actionWithIdentifier:title:options:")
@_cls_new("UNNotificationCategory", "categoryWithIdentifier:actions:intentIdentifiers:options:")
@_cls_new("UNNotificationRequest", "requestWithIdentifier:content:trigger:")
def _un_make(R, cls, sel):
    R.ret(R.alloc(R.by_addr[cls]))


@_cls_new("NSUserNotificationCenter", "defaultUserNotificationCenter")
def _nsun_center(R, cls, sel):
    R.ret(R.data_cells.get("nsun_center") or R.data_cells.setdefault("nsun_center", R.alloc(R.by_addr[cls])))


@_new("NSUserNotificationCenter", "deliverNotification:", "scheduleNotification:", "removeAllDeliveredNotifications",
      "setDelegate:", "removeDeliveredNotification:")
def _nsun_noop(R, obj, sel):
    if sel == "deliverNotification:":
        sys.stderr.write("[notification] delivered\n")


@_new("NSUserNotificationCenter", "deliveredNotifications", "scheduledNotifications")
def _nsun_list(R, obj, sel):
    R.ret(new_array(R, []))


# ======================================================================= Carbon events, hot keys, disks

@libc("GetApplicationEventTarget", "GetEventDispatcherTarget", "GetEventMonitorTarget", "GetUserFocusEventTarget")
def _event_target(L):
    L.ret(0x1000)


@libc("InstallEventHandler")
def _install_event_handler(L):
    if L.arg(5):
        L.m.put_u64(L.arg(5), 0x2000)
    L.ret(0)


@libc("RegisterEventHotKey")
def _register_hot_key(L):
    if L.arg(5):
        L.m.put_u64(L.arg(5), 0x3000 + (L.arg(0) & 0xFFFF))
    sys.stderr.write(f"[appkit] global hot key {L.arg(0)} (modifiers {L.arg(1):#x}) not registered on this host\n") \
        if os.environ.get("MACTOWIN_TRACE") else None
    L.ret(0)


@libc("UnregisterEventHotKey", "RemoveEventHandler", "GetEventParameter", "CallNextEventHandler",
      "SendEventToEventTarget", "ReleaseEvent")
def _carbon_noop(L):
    L.ret(0)


@libc("GetEventClass", "GetEventKind")
def _event_kind(L):
    L.ret(0)


@libc("GetCurrentEventKeyModifiers", "GetCurrentKeyModifiers")
def _key_modifiers(L):
    L.ret(0)


@libc("DASessionCreate", "DAApprovalSessionCreate")
def _da_session(L):
    R = L.m.objc
    L.ret(R.alloc(R.host("NSObject")))


@libc("DARegisterDiskAppearedCallback", "DARegisterDiskDisappearedCallback", "DARegisterDiskDescriptionChangedCallback",
      "DARegisterDiskMountApprovalCallback", "DARegisterDiskUnmountApprovalCallback", "DASessionScheduleWithRunLoop",
      "DASessionUnscheduleFromRunLoop", "DASessionSetDispatchQueue", "DAUnregisterCallback",
      "DAUnregisterApprovalCallback")
def _da_noop(L):
    L.ret(0)


@libc("DADiskCreateFromBSDName", "DADiskCreateFromVolumePath", "DADiskCopyDescription", "DADiskGetBSDName",
      "DADiskCopyWholeDisk")
def _da_disk(L):
    L.ret(0)


@libc("DADiskUnmount", "DADiskMount", "DADiskEject", "DADiskRename", "DADiskClaim", "DADiskUnclaim")
def _da_op(L):
    L.ret(0)


__all__ = ["named_image", "image_rgba", "draw_image", "draw_image_view", "status_item_clicked",
           "status_item_icon", "status_item_menu", "status_item_summary", "status_item_tooltip",
           "status_item_visible", "bag_value"]


# ======================================================================= Cocoa bindings

class Binding:
    def __init__(self, target: int, binding: str, observed: int, key_path: str, options: int):
        self.target, self.binding, self.observed, self.key_path, self.options = (target, binding, observed,
                                                                                key_path, options)


_BINDING_KEYS = {"value": "objectValue", "enabled": "enabled", "hidden": "hidden", "title": "title",
                 "toolTip": "toolTip", "image": "image", "textColor": "textColor", "font": "font",
                 "editable": "editable", "selectedIndex": "indexOfSelectedItem", "maxValue": "maxValue",
                 "minValue": "minValue"}


def _bindings(R: Runtime) -> dict:
    return R.data_cells.setdefault("bindings", {})        # (target, binding) -> Binding


def _option(R: Runtime, options: int, name: str) -> int:
    if not options:
        return 0
    return R.send(options, "objectForKey:", new_string(R, name))


def _transform(R: Runtime, b: Binding, value: int, reverse: bool = False) -> int:
    """The binding's value transformer, by object or by name (the built-in ones work without a class)."""
    from .foundation import new_number

    t = _option(R, b.options, "NSValueTransformer")
    if not t:
        name = _option(R, b.options, "NSValueTransformerName")
        if not name:
            return value
        vt = R.host("NSValueTransformer").addr
        if R.responds(vt, "valueTransformerForName:"):
            t = R.send(vt, "valueTransformerForName:", name)
        if not t:
            text = py_str(R, name)
            if text == "NSNegateBoolean":
                return new_number(R, 0 if value and R.send(value, "boolValue") & 0xFF else 1, "c")
            if text == "NSIsNil":
                return new_number(R, 0 if value else 1, "c")
            if text == "NSIsNotNil":
                return new_number(R, 1 if value else 0, "c")
            return value
    return R.send(t, "reverseTransformedValue:" if reverse else "transformedValue:", value)


def _push_binding(R: Runtime, b: Binding) -> None:
    """The observed value changed (or the binding was just made): give it to the bound object."""
    value = R.send(b.observed, "valueForKeyPath:", new_string(R, b.key_path)) if b.observed else 0
    value = _transform(R, b, value)
    key = b.binding
    base = _host_ancestor(R, R.class_of(b.target))
    if base and _HOST_CLASSES.get(base, {}).get("module") in APPKIT_MODULES and key in _BINDING_KEYS:
        key = _BINDING_KEYS[key]
    if key == "objectValue" and not R.responds(b.target, "setObjectValue:"):
        key = "value"
    R.send(b.target, "setValue:forKey:", value, new_string(R, key))


def _binding_observer(R: Runtime) -> int:
    obs = R.data_cells.get("binding_observer")
    if obs is None:
        obs = R.data_cells["binding_observer"] = R.alloc(R.host("_MTWBindingObserver"))
    return obs


host_class("_MTWBindingObserver", "NSObject")


@_new("_MTWBindingObserver", "observeValueForKeyPath:ofObject:change:context:")
def _binding_changed(R, obj, sel):
    b = _bindings(R).get(R.state.get(("binding-context", R.x(5))))
    if b is not None:
        _push_binding(R, b)


@_new("NSObject", "bind:toObject:withKeyPath:options:")
def _bind(R, obj, sel):
    binding = py_str(R, R.x(2))
    key_path = py_str(R, R.x(4))
    observed = R.x(3)
    b = Binding(obj, binding, observed, key_path, R.x(5))
    old = _bindings(R).get((obj, binding))
    if old is not None:
        R.send(obj, "unbind:", R.x(2))
    _bindings(R)[(obj, binding)] = b
    ctx = R.m.alloc_data(8)
    R.state[("binding-context", ctx)] = (obj, binding)
    R.state[("binding-ctx-of", obj, binding)] = ctx
    if observed:
        R.send(observed, "addObserver:forKeyPath:options:context:", _binding_observer(R), R.x(4), 1, ctx)
    _push_binding(R, b)


@_new("NSObject", "unbind:")
def _unbind(R, obj, sel):
    binding = py_str(R, R.x(2))
    b = _bindings(R).pop((obj, binding), None)
    if b is not None and b.observed:
        R.send(b.observed, "removeObserver:forKeyPath:", _binding_observer(R), new_string(R, b.key_path))


@_new("NSObject", "infoForBinding:")
def _binding_info(R, obj, sel):
    from .foundation_collections import new_dictionary

    b = _bindings(R).get((obj, py_str(R, R.x(2))))
    if b is None:
        return R.ret(0)
    R.ret(new_dictionary(R, [(new_string(R, "NSObservedObject"), b.observed),
                             (new_string(R, "NSObservedKeyPath"), new_string(R, b.key_path))]
                         + ([(new_string(R, "NSOptions"), b.options)] if b.options else [])))


@_new("NSObject", "exposedBindings")
def _exposed_bindings(R, obj, sel):
    R.ret(new_array(R, [new_string(R, k) for k in ("value", "enabled", "hidden")]))


@_new("NSObject", "valueClassForBinding:")
def _binding_class(R, obj, sel):
    R.ret(0)


def binding_value_changed(R: Runtime, target: int, binding: str, value: int) -> None:
    """The user changed a bound control: write the value back to the observed object."""
    b = _bindings(R).get((target, binding))
    if b is not None and b.observed:
        R.send(b.observed, "setValue:forKeyPath:", _transform(R, b, value, reverse=True),
               new_string(R, b.key_path))


# ======================================================================= Core Animation (kept, not drawn)

for _name, _super in (("CALayer", "NSObject"), ("CAShapeLayer", "CALayer"), ("CATextLayer", "CALayer"),
                      ("CAGradientLayer", "CALayer"), ("CAReplicatorLayer", "CALayer"),
                      ("CAMetalLayer", "CALayer"), ("CATransaction", "NSObject"), ("CAAnimation", "NSObject"),
                      ("CAPropertyAnimation", "CAAnimation"), ("CABasicAnimation", "CAPropertyAnimation"),
                      ("CAKeyframeAnimation", "CAPropertyAnimation"), ("CASpringAnimation", "CABasicAnimation"),
                      ("CAAnimationGroup", "CAAnimation"), ("CATransition", "CAAnimation"),
                      ("CAMediaTimingFunction", "NSObject"), ("CADisplayLink", "NSObject")):
    if _name not in _HOST_CLASSES:
        host_class(_name, _super)
APPKIT_MODULES.add("appkit_extras")


class LayerState:
    def __init__(self):
        self.frame = (0.0, 0.0, 0.0, 0.0)
        self.sublayers: List[int] = []
        self.superlayer = 0
        self.animations = {}


def _layer(R: Runtime, obj: int) -> LayerState:
    st = R.state.get(obj)
    if not isinstance(st, LayerState):
        st = R.state[obj] = LayerState()
    return st


@_cls_new("CALayer", "layer")
@_cls_new("CAAnimation", "animation")
def _layer_new(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.ret(R.send(obj, "init"))


@_new("CALayer", "init", "initWithLayer:")
def _layer_init(R, obj, sel):
    _layer(R, obj)
    R.ret(obj)


@_new("CALayer", "frame", "bounds")
def _layer_frame(R, obj, sel):
    x, y, w, h = _layer(R, obj).frame
    R.ret_d(*(x, y, w, h) if sel == "frame" else (0.0, 0.0, w, h))


@_new("CALayer", "setFrame:", "setBounds:")
def _layer_set_frame(R, obj, sel):
    st = _layer(R, obj)
    if sel == "setFrame:":
        st.frame = (R.d(0), R.d(1), R.d(2), R.d(3))
    else:
        st.frame = (st.frame[0], st.frame[1], R.d(2), R.d(3))


@_new("CALayer", "addSublayer:", "insertSublayer:atIndex:", "insertSublayer:above:", "insertSublayer:below:")
def _layer_add(R, obj, sel):
    st = _layer(R, obj)
    child = R.x(2)
    if child in st.sublayers:
        st.sublayers.remove(child)
    st.sublayers.append(child)
    _layer(R, child).superlayer = obj


@_new("CALayer", "removeFromSuperlayer")
def _layer_remove(R, obj, sel):
    st = _layer(R, obj)
    if st.superlayer:
        parent = _layer(R, st.superlayer)
        if obj in parent.sublayers:
            parent.sublayers.remove(obj)
        st.superlayer = 0


@_new("CALayer", "sublayers")
def _layer_sublayers(R, obj, sel):
    R.ret(new_array(R, list(_layer(R, obj).sublayers)))


@_new("CALayer", "superlayer")
def _layer_superlayer(R, obj, sel):
    R.ret(_layer(R, obj).superlayer)


@_new("CALayer", "addAnimation:forKey:")
def _layer_add_animation(R, obj, sel):
    _layer(R, obj).animations[py_str(R, R.x(3)) if R.x(3) else str(R.x(2))] = R.x(2)


@_new("CALayer", "removeAllAnimations", "removeAnimationForKey:")
def _layer_remove_animations(R, obj, sel):
    st = _layer(R, obj)
    if sel == "removeAllAnimations":
        st.animations.clear()
    else:
        st.animations.pop(py_str(R, R.x(2)), None)


@_new("CALayer", "animationForKey:")
def _layer_animation(R, obj, sel):
    R.ret(_layer(R, obj).animations.get(py_str(R, R.x(2)), 0))


@_new("CALayer", "setNeedsDisplay", "setNeedsLayout", "layoutIfNeeded", "displayIfNeeded", "display",
      "layoutSublayers")
def _layer_noop(R, obj, sel):
    pass


@_new("CALayer", "contentsScale", "opacity")
def _layer_scalar(R, obj, sel):
    v = bag_value(R, obj, sel, None)
    if v is None:
        return R.ret_f(1.0) if sel == "opacity" else R.ret_d(1.0)
    R.ret_d(R.state[("props", obj)][sel][1])       # (a float's bits, as they were set)


@_cls_new("CATransaction", "begin", "commit", "flush", "lock", "unlock", "setDisableActions:",
          "setAnimationDuration:", "setAnimationTimingFunction:", "setCompletionBlock:", "setValue:forKey:")
def _transaction(R, cls, sel):
    if sel == "setCompletionBlock:" and R.x(2):
        call_block(R, R.x(2))


@_cls_new("CATransaction", "disableActions")
def _transaction_disabled(R, cls, sel):
    R.ret(0)


@_cls_new("CATransaction", "animationDuration")
def _transaction_duration(R, cls, sel):
    R.ret_d(0.25)


@_cls_new("CAPropertyAnimation", "animationWithKeyPath:")
def _animation_with_key_path(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[("props", obj)] = {"keyPath": (R.x(2), 0.0)}
    R.ret(obj)


@_cls_new("CAMediaTimingFunction", "functionWithName:", "functionWithControlPoints::::")
def _timing_function(R, cls, sel):
    R.ret(R.alloc(R.by_addr[cls]))


@libc("CACurrentMediaTime")
def _media_time(L):
    import time as _time

    L.m.set_d(0, _time.monotonic())


# ======================================================================= dynamic and named colors

@_cls_new("NSColor", "colorWithName:dynamicProvider:")
def _color_dynamic(R, cls, sel):
    block = R.x(3)
    color = call_block(R, block, _appearance(R, "NSAppearanceNameAqua")) if block else 0
    R.ret(color or appkit._color(R, (0.0, 0.0, 0.0, 1.0)))


@_cls_new("NSColor", "colorNamed:", "colorNamed:bundle:")
def _color_named(R, cls, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    for cat in _catalogs(R):
        try:
            rgba = cat.color(name)
        except Exception:  # noqa: BLE001
            rgba = None
        if rgba is not None:
            return R.ret(appkit._color(R, rgba))
    R.ret(0)


# ======================================================================= fonts: names and glyph metrics
# A font object's state is (size, bold); its family is kept beside it, so metrics can tell a
# monospaced font (Menlo, Monaco, Courier, SF Mono...) from a proportional one.

_MONO_HINTS = ("mono", "menlo", "monaco", "courier", "consol", "fixed")


def font_name(R: Runtime, font: int) -> str:
    return R.state.get(("font-name", font), "")


def _font_size(R: Runtime, font: int) -> float:
    st = R.state.get(font)
    return float(st[0]) if isinstance(st, tuple) and st else 12.0


def is_monospaced(R: Runtime, font: int) -> bool:
    name = font_name(R, font).lower()
    return any(h in name for h in _MONO_HINTS)


def _named_font(R: Runtime, name: str, size: float) -> int:
    obj = appkit._font(R, size or 12.0, "bold" in name.lower())
    R.state[("font-name", obj)] = name
    return obj


@classmethod_("NSFont", "fontWithName:size:")
def _font_with_name(R, cls, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(_named_font(R, name, R.d(0)))


@classmethod_("NSFont", "monospacedSystemFontOfSize:weight:", "userFixedPitchFontOfSize:")
def _font_mono(R, cls, sel):
    R.ret(_named_font(R, "SFMono-Regular" if sel.startswith("monospaced") else "Menlo-Regular", R.d(0)))


def glyph_advance(R: Runtime, font: int, ch: str) -> float:
    size = _font_size(R, font)
    if is_monospaced(R, font):
        return round(size * 0.6021, 4)            # Menlo/Monaco/SF Mono: 1233 of 2048 units
    from .coregraphics import _measure

    return _measure(R, ch, R.state.get(font) if isinstance(R.state.get(font), tuple) else (size, False))


@method("NSFont", "fontName", "familyName", "displayName")
def _font_names(R, obj, sel):
    name = font_name(R, obj)
    if not name:
        st = R.state.get(obj)
        bold = isinstance(st, tuple) and len(st) > 1 and st[1]
        name = ".AppleSystemUIFont" + ("Bold" if bold and sel == "fontName" else "")
    if sel == "familyName":
        name = name.split("-")[0]
    elif sel == "displayName":
        name = name.replace("-", " ")
    R.ret(new_string(R, name))


@method("NSFont", "isFixedPitch")
def _font_fixed_pitch(R, obj, sel):
    R.ret(1 if is_monospaced(R, obj) else 0)


@_new("NSFont", "advancementForGlyph:", "advancementForCGGlyph:")
def _font_advance(R, obj, sel):
    R.ret_d(glyph_advance(R, obj, chr(R.x(2) & 0xFFFF or 32)), 0.0)


@_new("NSFont", "maximumAdvancement")
def _font_max_advance(R, obj, sel):
    R.ret_d(_font_size(R, obj) * (0.6021 if is_monospaced(R, obj) else 1.0), 0.0)


@_new("NSFont", "boundingRectForGlyph:", "boundingRectForCGGlyph:")
def _font_glyph_rect(R, obj, sel):
    s = _font_size(R, obj)
    R.ret_d(0.0, -0.24 * s, glyph_advance(R, obj, chr(R.x(2) & 0xFFFF or 32)), 1.19 * s)


@_new("NSFont", "glyphWithName:")
def _font_glyph_named(R, obj, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(ord(name) if len(name) == 1 else 0)


@_new("NSFont", "numberOfGlyphs")
def _font_glyph_count(R, obj, sel):
    R.ret(65535)


@_new("NSFont", "fontWithSize:")
def _font_with_size(R, obj, sel):
    new = appkit._font(R, R.d(0), bool(R.state.get(obj, (0, False))[1]) if isinstance(R.state.get(obj), tuple)
                       else False)
    if font_name(R, obj):
        R.state[("font-name", new)] = font_name(R, obj)
    R.ret(new)


@_new("NSLayoutManager", "defaultLineHeightForFont:")
def _lm_line_height(R, obj, sel):
    s = _font_size(R, R.x(2)) if R.x(2) else 12.0
    R.ret_d(float(math.ceil(s * (1.1641 if is_monospaced(R, R.x(2)) else 1.193))))


@_new("NSLayoutManager", "defaultBaselineOffsetForFont:")
def _lm_baseline(R, obj, sel):
    s = _font_size(R, R.x(2)) if R.x(2) else 12.0
    R.ret_d(float(math.ceil(s * 0.928)))


@_new("NSLayoutManager", "init")
def _lm_init(R, obj, sel):
    R.ret(obj)


@_new("NSWindow", "registerForDraggedTypes:", "unregisterDraggedTypes", "setRestorable:", "setRestorationClass:",
      "setTabbingMode:", "setTabbingIdentifier:", "setCollectionBehavior:", "setAnimationBehavior:",
      "setFrameAutosaveName:", "setHidesOnDeactivate:", "setReleasedWhenClosed:", "setExcludedFromWindowsMenu:",
      "setPreventsApplicationTerminationWhenModal:", "setAllowsConcurrentViewDrawing:", "setOpaque:",
      "setHasShadow:", "setMovableByWindowBackground:", "setTitleVisibility:", "setTitlebarAppearsTransparent:",
      "setToolbar:", "setRepresentedURL:", "setRepresentedFilename:", "setDocumentEdited:", "setCanHide:",
      "setDisplaysWhenScreenProfileChanges:", "setSharingType:", "setAutorecalculatesKeyViewLoop:",
      "setInitialFirstResponder:", "setAppearance:", "setAlphaValue:", "setIgnoresMouseEvents:", "invalidateShadow",
      "setContentMinSize:", "setContentMaxSize:", "setMinSize:", "setMaxSize:", "setLevel:", "setMovable:",
      "setShowsResizeIndicator:", "setStyleMask:", "setDelegateForTabs:", "useOptimizedDrawing:",
      "setAutodisplay:", "disableCursorRects", "enableCursorRects", "setAcceptsMouseMovedEvents:")
def _window_noop_more(R, obj, sel):
    pass


@_new("NSWindow", "minSize", "maxSize", "contentMinSize", "contentMaxSize")
def _window_size_limits(R, obj, sel):
    R.ret_d(*((0.0, 0.0) if sel.lower().startswith(("min", "contentmin")) else (10000.0, 10000.0)))


@_new("NSWindow", "standardWindowButton:")
def _window_button(R, obj, sel):
    cache = R.data_cells.setdefault("window_buttons", {})
    key = (obj, R.x(2))
    if key not in cache:
        cache[key] = R.send(R.send(R.host("NSButton").addr, "alloc"), "initWithFrame:", fargs=(0.0, 0.0, 14.0, 16.0))
    R.ret(cache[key])


@_new("NSWindow", "isRestorable", "isDocumentEdited", "hidesOnDeactivate", "isExcludedFromWindowsMenu",
      "titlebarAppearsTransparent", "isMovableByWindowBackground", "ignoresMouseEvents", "isSheet",
      "isMiniaturized", "isZoomed", "isOnActiveSpace", "inLiveResize")
def _window_flags_more(R, obj, sel):
    R.ret(1 if sel == "isOnActiveSpace" else 0)


@_new("NSWindow", "toolbar", "attachedSheet", "sheetParent", "parentWindow", "representedURL", "tabbedWindows",
      "initialFirstResponder", "screen", "childWindows")
def _window_nil_more(R, obj, sel):
    if sel == "screen":
        return R.ret(R.send(R.host("NSScreen").addr, "mainScreen"))
    R.ret(0)


@_new("NSWindow", "level", "styleMask", "tabbingMode", "collectionBehavior", "windowNumber", "titleVisibility",
      "backingType", "orderedIndex")
def _window_ints_more(R, obj, sel):
    st = R.state.get(obj)
    if sel == "styleMask":
        return R.ret(getattr(st, "style", 15))
    if sel == "windowNumber":
        numbers = R.data_cells.setdefault("window-numbers", {})
        return R.ret(numbers.setdefault(obj, len(numbers) + 101))
    R.ret(0)


@_new("NSWindow", "backingScaleFactor", "alphaValue", "userSpaceScaleFactor")
def _window_scale(R, obj, sel):
    R.ret_d(1.0)


# CoreText at the glyph level

@libc("CTFontGetGlyphsForCharacters")
def _ct_glyphs(L):
    # (font, const UniChar *characters, CGGlyph *glyphs, CFIndex count) -> bool
    import struct
    import unicodedata

    n = L.arg(3)
    units = struct.unpack(f"<{n}H", L.m.read(L.arg(1), 2 * n)) if n else ()
    glyphs, all_found = [], True
    for u in units:
        # a glyph per UTF-16 unit, numbered by its character; none (0) for controls and unassigned
        # code points, as a real font has no glyph for them (surrogates keep theirs: a pair is one char)
        if 0xD800 <= u <= 0xDFFF:
            glyphs.append(u)
            continue
        missing = unicodedata.category(chr(u)) in ("Cc", "Cn", "Co")
        glyphs.append(0 if missing else u)
        all_found = all_found and not missing
    if L.arg(2) and n:
        L.m.write(L.arg(2), struct.pack(f"<{n}H", *glyphs))
    L.ret(1 if all_found else 0)


@libc("CTFontGetAdvancesForGlyphs")
def _ct_advances(L):
    # (font, orientation, const CGGlyph *glyphs, CGSize *advances, CFIndex count) -> double total
    import struct

    R = L.m.objc
    n = L.arg(4)
    glyphs = struct.unpack(f"<{n}H", L.m.read(L.arg(2), 2 * n)) if n else ()
    total = 0.0
    for i, g in enumerate(glyphs):
        w = glyph_advance(R, L.arg(0), chr(g or 32))
        total += w
        if L.arg(3):
            L.m.write(L.arg(3) + 16 * i, struct.pack("<dd", w, 0.0))
    L.m.set_d(0, total)


@libc("CTFontGetBoundingRectsForGlyphs", "CTFontGetOpticalBoundsForGlyphs")
def _ct_glyph_rects(L):
    # (font, orientation, const CGGlyph *glyphs, CGRect *rects, CFIndex count) -> CGRect (d0..d3)
    import struct

    R = L.m.objc
    n = L.arg(4)
    s = _font_size(R, L.arg(0))
    glyphs = struct.unpack(f"<{n}H", L.m.read(L.arg(2), 2 * n)) if n else ()
    width = 0.0
    for i, g in enumerate(glyphs):
        w = glyph_advance(R, L.arg(0), chr(g or 32))
        width = max(width, w)
        if L.arg(3):
            L.m.write(L.arg(3) + 32 * i, struct.pack("<4d", 0.0, -0.24 * s, w, 1.19 * s))
    for i, v in enumerate((0.0, -0.24 * s, width, 1.19 * s)):
        L.m.set_d(i, v)


@libc("CTFontGetBoundingBox")
def _ct_bbox(L):
    s = _font_size(L.m.objc, L.arg(0))
    for i, v in enumerate((-0.3 * s, -0.3 * s, 1.6 * s, 1.3 * s)):
        L.m.set_d(i, v)


@libc("CTFontGetUnitsPerEm")
def _ct_units(L):
    L.ret(2048)


@libc("CTFontGetUnderlinePosition", "CTFontGetUnderlineThickness", "CTFontGetSlantAngle")
def _ct_underline(L):
    s = _font_size(L.m.objc, L.arg(0))
    L.m.set_d(0, {"CTFontGetUnderlinePosition": -0.12 * s, "CTFontGetUnderlineThickness": 0.05 * s,
                  "CTFontGetSlantAngle": 0.0}[L.stub_kind])


@libc("CTFontGetSymbolicTraits")
def _ct_traits(L):
    R = L.m.objc
    st = R.state.get(L.arg(0))
    bold = isinstance(st, tuple) and len(st) > 1 and st[1]
    L.ret((2 if bold else 0) | (1 << 10 if is_monospaced(R, L.arg(0)) else 0))


@libc("CTFontCopyFullName", "CTFontCopyFamilyName", "CTFontCopyPostScriptName", "CTFontCopyDisplayName")
def _ct_names(L):
    R = L.m.objc
    name = font_name(R, L.arg(0)) or ".AppleSystemUIFont"
    if L.stub_kind == "CTFontCopyFamilyName":
        name = name.split("-")[0]
    L.ret(new_string(R, name))


@libc("CTFontGetGlyphWithName")
def _ct_glyph_named(L):
    R = L.m.objc
    name = py_str(R, L.arg(1)) if L.arg(1) else ""
    L.ret(ord(name) if len(name) == 1 else 0)


@libc("CTFontDrawGlyphs")
def _ct_draw_glyphs(L):
    # (font, const CGGlyph *glyphs, const CGPoint *positions, size_t count, CGContextRef context)
    import struct

    from .coregraphics import _ctx, _draw_runs

    R = L.m.objc
    n = L.arg(3)
    c = _ctx(R, L.arg(4))
    if not n:
        return
    glyphs = struct.unpack(f"<{n}H", L.m.read(L.arg(1), 2 * n))
    pts = [struct.unpack("<dd", L.m.read(L.arg(2) + 16 * i, 16)) for i in range(n)]
    size = _font_size(R, L.arg(0))
    if c is None:
        p = appkit.painter(R)
        if p is None:
            return
        for g, (x, y) in zip(glyphs, pts):
            dx, dy = appkit.to_device(R, x, y + size * 0.93)
            p.text(dx, dy, chr(g), size, False, appkit.app_state(R).fill)
        return
    font = (size, False)
    for g, (x, y) in zip(glyphs, pts):
        if g and g != 32:
            _draw_runs(R, c, [(chr(g), font, None)], x, y)


@libc("CFStringGetNameOfEncoding")
def _cf_encoding_name(L):
    from . import encodings
    e = encodings.BY_CF.get(L.arg(0) & 0xFFFFFFFF)
    L.ret(new_string(L.m.objc, e.name) if e else 0)


# ======================================================================= view geometry between views

def _win_height(R: Runtime, v: ViewState) -> float:
    w = appkit.window(R, v.window) if v.window else None
    if w is not None:
        return w.frame[3]
    root = v
    while root.superview:
        root = view(R, root.superview)
    return root.frame[3]


def to_window(R: Runtime, obj: int, x: float, y: float):
    """A point in obj's coordinates (nil: the window's) to window coordinates (bottom-left origin)."""
    if not obj:
        return x, y
    v = view(R, obj)
    wx, wy_top, _w, h = appkit.window_rect(R, v)
    ox, oy = v.origin
    top = wy_top + (y - oy if v.flipped else h - (y - oy))
    return wx + x - ox, _win_height(R, v) - top


def from_window(R: Runtime, obj: int, x: float, y: float):
    if not obj:
        return x, y
    v = view(R, obj)
    wx, wy_top, _w, h = appkit.window_rect(R, v)
    top = (_win_height(R, v) - y) - wy_top
    ox, oy = v.origin
    return x - wx + ox, (top if v.flipped else h - top) + oy


def _convert_point(R: Runtime, src: int, dst: int, x: float, y: float):
    return from_window(R, dst, *to_window(R, src, x, y))


@method("NSView", "convertPoint:fromView:")
def _cv_point_from(R, obj, sel):
    R.ret_d(*_convert_point(R, R.x(2), obj, R.d(0), R.d(1)))


@method("NSView", "convertPoint:toView:")
def _cv_point_to(R, obj, sel):
    R.ret_d(*_convert_point(R, obj, R.x(2), R.d(0), R.d(1)))


def _convert_rect(R: Runtime, src: int, dst: int, r):
    x, y, w, h = r
    x0, y0 = _convert_point(R, src, dst, x, y)
    x1, y1 = _convert_point(R, src, dst, x + w, y + h)
    return min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)


@method("NSView", "convertRect:fromView:")
def _cv_rect_from(R, obj, sel):
    R.ret_d(*_convert_rect(R, R.x(2), obj, rect_args(R)))


@method("NSView", "convertRect:toView:")
def _cv_rect_to(R, obj, sel):
    R.ret_d(*_convert_rect(R, obj, R.x(2), rect_args(R)))


@method("NSView", "convertSize:fromView:", "convertSize:toView:")
def _cv_size(R, obj, sel):
    R.ret_d(R.d(0), R.d(1))


@method("NSView", "convertPointToBacking:", "convertPointFromBacking:", "convertSizeToBacking:",
        "convertSizeFromBacking:", "convertPointToLayer:", "convertPointFromLayer:")
def _cv_backing(R, obj, sel):
    R.ret_d(R.d(0), R.d(1))


@method("NSView", "convertRectToBacking:", "convertRectFromBacking:", "backingAlignedRect:options:",
        "centerScanRect:", "convertRectToLayer:", "convertRectFromLayer:")
def _cv_backing_rect(R, obj, sel):
    R.ret_d(*rect_args(R))


@method("NSView", "autoresizingMask")
def _view_autoresizing(R, obj, sel):
    R.ret(view(R, obj).autoresizing)


@method("NSView", "setAutoresizingMask:")
def _view_set_autoresizing(R, obj, sel):
    view(R, obj).autoresizing = R.x(2)


@_new("NSView", "autoresizesSubviews", "postsFrameChangedNotifications", "postsBoundsChangedNotifications")
def _view_yes(R, obj, sel):
    R.ret(1)


@_new("NSView", "visibleRect")
def _view_visible_rect(R, obj, sel):
    R.ret_d(*appkit.visible_rect(R, view(R, obj)))


@_new("NSView", "enclosingScrollView")
def _view_enclosing_scroll(R, obj, sel):
    cur = view(R, obj).superview
    while cur:
        if R.is_kind(cur, "NSScrollView"):
            return R.ret(cur)
        cur = view(R, cur).superview
    R.ret(0)


@_new("NSView", "isDescendantOf:")
def _view_descendant(R, obj, sel):
    cur = obj
    while cur:
        if cur == R.x(2):
            return R.ret(1)
        cur = view(R, cur).superview
    R.ret(0)


@_new("NSView", "ancestorSharedWithView:")
def _view_common_ancestor(R, obj, sel):
    mine = []
    cur = obj
    while cur:
        mine.append(cur)
        cur = view(R, cur).superview
    cur = R.x(2)
    while cur:
        if cur in mine:
            return R.ret(cur)
        cur = view(R, cur).superview
    R.ret(0)


# ---------------------------------------------------------------- scrollers, tables, windows' content borders

@_cls_new("NSScroller", "scrollerWidthForControlSize:scrollerStyle:", "scrollerWidth",
          "scrollerWidthForControlSize:")
def _scroller_width(R, cls, sel):
    style = R.x(3) if sel == "scrollerWidthForControlSize:scrollerStyle:" else 0
    R.ret_d(0.0 if style == 1 else 15.0)          # NSScrollerStyleOverlay: no width


@_cls_new("NSScroller", "preferredScrollerStyle")
def _scroller_style(R, cls, sel):
    R.ret(0)


@_new("NSControl", "controlSize")
def _control_size(R, obj, sel):
    R.ret(bag_value(R, obj, "controlSize", 0))


@_new("NSTableView", "numberOfRows")
def _table_rows(R, obj, sel):
    ds = R.send(obj, "dataSource") if R.responds(obj, "dataSource") else bag_value(R, obj, "dataSource")
    if ds and R.responds(ds, "numberOfRowsInTableView:"):
        return R.ret(R.send(ds, "numberOfRowsInTableView:", obj))
    if ds and R.responds(ds, "outlineView:numberOfChildrenOfItem:"):
        return R.ret(R.send(ds, "outlineView:numberOfChildrenOfItem:", obj, 0))
    R.ret(0)


@_new("NSTableView", "numberOfColumns")
def _table_columns(R, obj, sel):
    R.ret(len(R.state.get(("table-columns", obj), [])))


@_new("NSTableView", "tableColumns")
def _table_columns_list(R, obj, sel):
    R.ret(new_array(R, list(R.state.get(("table-columns", obj), []))))


@_new("NSTableView", "addTableColumn:")
def _table_add_column(R, obj, sel):
    R.state.setdefault(("table-columns", obj), []).append(R.x(2))


@_new("NSTableView", "removeTableColumn:")
def _table_remove_column(R, obj, sel):
    cols = R.state.setdefault(("table-columns", obj), [])
    if R.x(2) in cols:
        cols.remove(R.x(2))


@_new("NSTableView", "tableColumnWithIdentifier:")
def _table_column_with_id(R, obj, sel):
    want = py_str(R, R.x(2)) if R.x(2) else ""
    for c in R.state.get(("table-columns", obj), []):
        ident = R.state.get(("props", c), {}).get("identifier")
        if ident and ident[0] and py_str(R, ident[0]) == want:
            return R.ret(c)
    R.ret(0)


@_new("NSTableView", "selectedRow", "clickedRow", "clickedColumn", "selectedColumn", "editedRow", "editedColumn")
def _table_no_row(R, obj, sel):
    R.ret(0xFFFFFFFFFFFFFFFF)


@_new("NSTableView", "selectedRowIndexes", "selectedColumnIndexes")
def _table_selection(R, obj, sel):
    from .foundation_collections import new_index_set

    R.ret(new_index_set(R, []))


@_new("NSTableView", "noteNumberOfRowsChanged", "reloadData", "reloadDataForRowIndexes:columnIndexes:",
      "deselectAll:", "selectRowIndexes:byExtendingSelection:", "scrollRowToVisible:", "sizeToFit",
      "sizeLastColumnToFit", "beginUpdates", "endUpdates", "insertRowsAtIndexes:withAnimation:",
      "removeRowsAtIndexes:withAnimation:", "moveRowAtIndex:toIndex:", "noteHeightOfRowsWithIndexesChanged:",
      "registerNib:forIdentifier:", "setDraggingSourceOperationMask:forLocal:", "expandItem:", "collapseItem:",
      "expandItem:expandChildren:", "collapseItem:collapseChildren:", "reloadItem:", "reloadItem:reloadChildren:")
def _table_noop(R, obj, sel):
    pass


@_new("NSTableColumn", "initWithIdentifier:")
def _column_init(R, obj, sel):
    R.state[("props", obj)] = {"identifier": (R.x(2), 0.0)}
    R.ret(obj)


@_new("NSTableColumn", "identifier")
def _column_identifier(R, obj, sel):
    R.ret(bag_value(R, obj, "identifier"))


@_new("NSTableColumn", "width")
def _column_width(R, obj, sel):
    v = R.state.get(("props", obj), {}).get("width")
    R.ret_d(v[1] if v else 100.0)


@_new("NSTableColumn", "headerCell", "dataCell")
def _column_cell(R, obj, sel):
    key = ("column-cell", obj, sel)
    if key not in R.state:
        R.state[key] = R.send(R.send(R.host("NSTextFieldCell").addr, "alloc"), "init") \
            if "NSTextFieldCell" in _HOST_CLASSES else R.alloc(R.host("NSObject"))
    R.ret(R.state[key])


@_new("NSWindow", "setContentBorderThickness:forEdge:", "setAutorecalculatesContentBorderThickness:forEdge:")
def _window_border(R, obj, sel):
    pass


@_new("NSWindow", "contentBorderThicknessForEdge:")
def _window_border_thickness(R, obj, sel):
    R.ret_d(0.0)


@libc("_availability_version_check")
def _availability_alias(L):
    L.ret(1)


# ======================================================================= rect lists, colors, responders

def _rects(L, ptr: int, count: int):
    import struct

    return [struct.unpack("<4d", L.m.read(ptr + 32 * i, 32)) for i in range(count)]


def _fill(R: Runtime, rect, rgba) -> None:
    p = appkit.painter(R)
    if p is not None and rect[2] > 0 and rect[3] > 0:
        p.fill_rect(appkit.device_rect(R, rect), rgba)


def _color_rgba(R: Runtime, color: int):
    st = R.state.get(color)
    return st if isinstance(st, tuple) and len(st) == 4 else (0.0, 0.0, 0.0, 1.0)


@libc("NSRectFillList", "NSRectFillListUsingOperation")
def _rect_fill_list(L):
    R = L.m.objc
    for r in _rects(L, L.arg(0), L.arg(1)):
        _fill(R, r, app_state(R).fill)


@libc("NSRectFillListWithColors", "NSRectFillListWithColorsUsingOperation")
def _rect_fill_list_colors(L):
    # (const NSRect *rects, NSColor *const *colors, NSInteger count[, op])
    R = L.m.objc
    for i, r in enumerate(_rects(L, L.arg(0), L.arg(2))):
        _fill(R, r, _color_rgba(R, L.m.u64(L.arg(1) + 8 * i)))


@libc("NSRectFillListWithGrays")
def _rect_fill_list_grays(L):
    import struct

    R = L.m.objc
    for i, r in enumerate(_rects(L, L.arg(0), L.arg(2))):
        g = struct.unpack("<d", L.m.read(L.arg(1) + 8 * i, 8))[0]
        _fill(R, r, (g, g, g, 1.0))


@libc("NSFrameRectWithWidth", "NSFrameRectWithWidthUsingOperation")
def _frame_rect_width(L):
    R = L.m.objc
    x, y, w, h = (L.m.d(i) for i in range(4))
    t = L.m.d(4)
    c = app_state(R).fill
    for r in ((x, y, w, t), (x, y + h - t, w, t), (x, y, t, h), (x + w - t, y, t, h)):
        _fill(R, r, c)


@libc("NSDrawWindowBackground")
def _draw_window_background(L):
    _fill(L.m.objc, tuple(L.m.d(i) for i in range(4)), (236 / 255, 236 / 255, 236 / 255, 1.0))


@libc("NSRectClip", "NSRectClipList", "NSDottedFrameRect", "NSHighlightRect", "NSDrawGrayBezel", "NSDrawGroove",
      "NSDrawLightBezel", "NSDrawWhiteBezel", "NSDrawButton", "NSDrawBitmap", "NSShowAnimationEffect")
def _draw_noop(L):
    pass


@classmethod_("NSColor", "alternatingContentBackgroundColors", "controlAlternatingRowBackgroundColors")
def _alternating_colors(R, cls, sel):
    R.ret(new_array(R, [appkit._color(R, (1.0, 1.0, 1.0, 1.0)), appkit._color(R, (0.957, 0.961, 0.961, 1.0))]))


@_new("NSFont", "set", "setInContext:")
def _font_set(R, obj, sel):
    app_state(R).__dict__["current_font"] = obj


@_new("NSWindow", "firstResponder")
def _window_first(R, obj, sel):
    from .appkit_fields import first_responder

    R.ret(first_responder(R, obj) or obj)


@libc("CGContextGetTextMatrix")
def _cg_text_matrix(L):
    import struct

    L.m.write(L.m.x(8), struct.pack("<6d", 1.0, 0.0, 0.0, 1.0, 0.0, 0.0))


@method("NSWindow", "makeFirstResponder:")
def _window_make_first(R, obj, sel):
    from .appkit_fields import end_editing, session

    old = R.state.get(("first-responder", obj), 0)
    new = R.x(2)
    s = session(R, obj)
    if s is not None and new == s.obj:
        new = old                           # the field editor stands for its field
    if old == new:
        return R.ret(1)
    if old and old != obj and R.responds(old, "resignFirstResponder"):
        if not R.send(old, "resignFirstResponder") & 0xFF:
            return R.ret(0)
    if not end_editing(R, obj):             # a field whose class handles resignFirstResponder itself
        return R.ret(0)
    if new and new != obj and R.responds(new, "becomeFirstResponder"):
        R.state[("first-responder", obj)] = new
        if not R.send(new, "becomeFirstResponder") & 0xFF:
            R.state[("first-responder", obj)] = 0
            return R.ret(0)
    R.state[("first-responder", obj)] = new
    w = appkit.window(R, obj)
    gui(R).focus(w, view(R, new) if new and R.is_kind(new, "NSView") else None)
    for changed in (old, new):
        if changed and R.is_kind(changed, "NSView"):
            appkit._changed(R, view(R, changed))
    R.ret(1)


# -[NSColor set] sets the current CGContext's colors too (AppKit draws through one context)

def _cg_set_colors(R: Runtime, rgba, fill: bool, stroke: bool) -> None:
    if app_state(R).painter is None:
        return
    from .coregraphics import _ctx, current_context

    c = _ctx(R, current_context(R))
    if c is not None:
        if fill:
            c.gs.fill = rgba
        if stroke:
            c.gs.stroke = rgba


@method("NSColor", "set")
def _ns_color_set(R, obj, sel):
    st = app_state(R)
    st.fill = st.stroke = _color_rgba(R, obj)
    _cg_set_colors(R, st.fill, True, True)


@method("NSColor", "setFill")
def _ns_color_set_fill(R, obj, sel):
    app_state(R).fill = _color_rgba(R, obj)
    _cg_set_colors(R, app_state(R).fill, True, False)


@method("NSColor", "setStroke")
def _ns_color_set_stroke(R, obj, sel):
    app_state(R).stroke = _color_rgba(R, obj)
    _cg_set_colors(R, app_state(R).stroke, False, True)


# ======================================================================= autoresizing (springs and struts)

_MIN_X, _WIDTH, _MAX_X, _MIN_Y, _HEIGHT, _MAX_Y = 1, 2, 4, 8, 16, 32


def _share(delta: float, parts) -> list:
    """Split delta among the flexible parts, in proportion to their current lengths (AppKit's rule)."""
    flexible = [i for i, (flex, _len) in enumerate(parts) if flex]
    out = [0.0] * len(parts)
    if not flexible:
        return out
    total = sum(max(parts[i][1], 0.0) for i in flexible)
    for i in flexible:
        out[i] = delta * (max(parts[i][1], 0.0) / total) if total > 0 else delta / len(flexible)
    return out


def autoresized(frame, mask: int, old_parent, new_parent):
    x, y, w, h = frame
    dw, dh = new_parent[0] - old_parent[0], new_parent[1] - old_parent[1]
    left, width, right = _share(dw, [(mask & _MIN_X, x), (mask & _WIDTH, w), (mask & _MAX_X, old_parent[0] - x - w)])
    bottom, height, top = _share(dh, [(mask & _MIN_Y, y), (mask & _HEIGHT, h), (mask & _MAX_Y, old_parent[1] - y - h)])
    return (x + left, y + bottom, max(0.0, w + width), max(0.0, h + height))


def resize_subviews(R: Runtime, obj: int, old_size) -> None:
    v = view(R, obj)
    new_size = (v.frame[2], v.frame[3])
    if new_size == tuple(old_size) or not v.subviews:
        return
    if R.state.get(("props", obj), {}).get("autoresizesSubviews", (1, 0.0))[0] == 0:
        return
    found = R.lookup(R.class_of(obj), "resizeSubviewsWithOldSize:")
    if found and found[0] == "guest":
        R.send(obj, "resizeSubviewsWithOldSize:", fargs=tuple(old_size))
        return
    for sub in list(v.subviews):
        sv = view(R, sub)
        if not sv.translates or not sv.autoresizing:
            continue
        new = autoresized(sv.frame, sv.autoresizing, old_size, new_size)
        if new != sv.frame:
            R.send(sub, "setFrame:", fargs=new)


@method("NSView", "resizeSubviewsWithOldSize:")
def _view_resize_subviews(R, obj, sel):
    v = view(R, obj)
    old = (R.d(0), R.d(1))
    new_size = (v.frame[2], v.frame[3])
    for sub in list(v.subviews):
        sv = view(R, sub)
        if sv.translates and sv.autoresizing:
            new = autoresized(sv.frame, sv.autoresizing, old, new_size)
            if new != sv.frame:
                R.send(sub, "setFrame:", fargs=new)


@method("NSView", "resizeWithOldSuperviewSize:")
def _view_resize_with_old(R, obj, sel):
    v = view(R, obj)
    if not v.superview:
        return
    parent = view(R, v.superview)
    new = autoresized(v.frame, v.autoresizing, (R.d(0), R.d(1)), (parent.frame[2], parent.frame[3]))
    R.send(obj, "setFrame:", fargs=new)


def _wrap_frame_setter(sel: str) -> None:
    from .objc import _HOST_METHODS

    table = _HOST_METHODS[("NSView", False)]
    inner = table[sel]

    def setter(R, obj, s):
        v = view(R, obj)
        old_frame = v.frame
        inner(R, obj, s)
        resize_subviews(R, obj, (old_frame[2], old_frame[3]))
        if v.frame != old_frame and \
                R.state.get(("props", obj), {}).get("postsFrameChangedNotifications", (1, 0.0))[0]:
            from .foundation import post_notification

            post_notification(R, "NSViewFrameDidChangeNotification", obj)
    table[sel] = setter


for _sel in ("setFrame:", "setFrameSize:", "setFrameOrigin:"):
    _wrap_frame_setter(_sel)


def _route_set_frame() -> None:
    """-setFrame: goes through -setFrameOrigin: and -setFrameSize:, as in AppKit, so a view class that
    overrides either (to re-measure itself) sees every frame change."""
    from .objc import _HOST_METHODS

    table = _HOST_METHODS[("NSView", False)]
    direct = table["setFrame:"]

    def set_frame(R, obj, s):
        c = R.class_of(obj)
        size_impl = R.lookup(c, "setFrameSize:")
        origin_impl = R.lookup(c, "setFrameOrigin:")
        if (size_impl and size_impl[0] == "guest") or (origin_impl and origin_impl[0] == "guest"):
            x, y, w, h = rect_args(R)
            R.send(obj, "setFrameOrigin:", fargs=(x, y))
            R.send(obj, "setFrameSize:", fargs=(w, h))
            return
        direct(R, obj, s)
    table["setFrame:"] = set_frame


_route_set_frame()


def _wrap_window_setter(sel: str) -> None:
    from .objc import _HOST_METHODS

    table = _HOST_METHODS[("NSWindow", False)]
    inner = table[sel]

    def setter(R, obj, s):
        w = appkit.window(R, obj)
        content = w.content
        old = (view(R, content).frame[2], view(R, content).frame[3]) if content else None
        inner(R, obj, s)
        if content and old is not None:
            resize_subviews(R, content, old)
    table[sel] = setter


for _sel in ("setFrame:display:", "setFrame:display:animate:", "setContentSize:"):
    _wrap_window_setter(_sel)


# ======================================================================= CoreGraphics glyph drawing

def _cg_font_for(R: Runtime, c) -> tuple:
    """The font glyphs are drawn in: the NSFont last -set, else the context's (CGContextSetFontSize)."""
    current = app_state(R).__dict__.get("current_font")
    st = R.state.get(current) if current else None
    if isinstance(st, tuple) and st:
        return (float(st[0]), bool(st[1]) if len(st) > 1 else False)
    return c.gs.font


def _show_glyphs(L, ctx: int, glyphs, positions) -> None:
    from .coregraphics import _ctx, _draw_runs

    R = L.m.objc
    c = _ctx(R, ctx)
    if c is None:
        return
    font = _cg_font_for(R, c)
    for g, (x, y) in zip(glyphs, positions):
        if g and g != 32:
            _draw_runs(R, c, [(chr(g), font, None)], x, y)


def _glyph_list(L, ptr: int, count: int):
    import struct

    return struct.unpack(f"<{count}H", L.m.read(ptr, 2 * count)) if count and ptr else ()


@libc("CGContextShowGlyphsWithAdvances")
def _cg_glyphs_advances(L):
    # (context, const CGGlyph *glyphs, const CGSize *advances, size_t count)
    import struct

    from .coregraphics import _ctx

    R = L.m.objc
    c = _ctx(R, L.arg(0))
    if c is None:
        return
    glyphs = _glyph_list(L, L.arg(1), L.arg(3))
    x, y = c.gs.text_pos
    positions = []
    for i in range(len(glyphs)):
        positions.append((x, y))
        dx, dy = struct.unpack("<dd", L.m.read(L.arg(2) + 16 * i, 16))
        x, y = x + dx, y + dy
    _show_glyphs(L, L.arg(0), glyphs, positions)
    c.gs.text_pos = (x, y)


@libc("CGContextShowGlyphsAtPositions")
def _cg_glyphs_positions(L):
    # (context, const CGGlyph *glyphs, const CGPoint *positions, size_t count)
    import struct

    glyphs = _glyph_list(L, L.arg(1), L.arg(3))
    positions = [struct.unpack("<dd", L.m.read(L.arg(2) + 16 * i, 16)) for i in range(len(glyphs))]
    _show_glyphs(L, L.arg(0), glyphs, positions)


@libc("CGContextShowGlyphs", "CGContextShowGlyphsAtPoint")
def _cg_glyphs_at_point(L):
    from .coregraphics import _ctx

    R = L.m.objc
    c = _ctx(R, L.arg(0))
    if c is None:
        return
    if L.stub_kind == "CGContextShowGlyphsAtPoint":
        c.gs.text_pos = (L.m.d(0), L.m.d(1))
        glyphs = _glyph_list(L, L.arg(1), L.arg(2))
    else:
        glyphs = _glyph_list(L, L.arg(1), L.arg(2))
    font = _cg_font_for(R, c)
    x, y = c.gs.text_pos
    positions = []
    for g in glyphs:
        positions.append((x, y))
        x += glyph_advance(R, app_state(R).__dict__.get("current_font") or 0, chr(g or 32)) \
            if app_state(R).__dict__.get("current_font") else font[0] * 0.6
    _show_glyphs(L, L.arg(0), glyphs, positions)
    c.gs.text_pos = (x, y)


# ======================================================================= odds and ends apps touch at launch

@_new("NSMenuItem", "keyEquivalentModifierMask")
def _mi_modifier_mask(R, obj, sel):
    R.ret(getattr(appkit._item(R, obj), "modifiers", 1 << 20))      # NSEventModifierFlagCommand


@_new("NSMenuItem", "setKeyEquivalentModifierMask:")
def _mi_set_modifier_mask(R, obj, sel):
    appkit._item(R, obj).modifiers = R.x(2)


host_class("NSParagraphStyle", "NSObject") if "NSParagraphStyle" not in _HOST_CLASSES else None
host_class("NSMutableParagraphStyle", "NSParagraphStyle") if "NSMutableParagraphStyle" not in _HOST_CLASSES else None
host_class("NSDistributedNotificationCenter", "NSNotificationCenter") \
    if "NSDistributedNotificationCenter" not in _HOST_CLASSES else None
host_class("NSInvocationOperation", "NSOperation") if "NSInvocationOperation" not in _HOST_CLASSES else None


@_cls_new("NSParagraphStyle", "defaultParagraphStyle")
def _para_default(R, cls, sel):
    obj = R.data_cells.get("default_paragraph")
    if obj is None:
        obj = R.data_cells["default_paragraph"] = R.alloc(R.host("NSParagraphStyle"))
    R.ret(obj)


@_new("NSParagraphStyle", "copy", "copyWithZone:")
def _para_copy(R, obj, sel):
    R.ret(obj)


@_new("NSParagraphStyle", "mutableCopy", "mutableCopyWithZone:")
def _para_mutable(R, obj, sel):
    new = R.alloc(R.host("NSMutableParagraphStyle"))
    R.state[("props", new)] = dict(R.state.get(("props", obj), {}))
    R.ret(new)


@_new("NSParagraphStyle", "alignment", "lineBreakMode", "baseWritingDirection")
def _para_ints(R, obj, sel):
    R.ret(bag_value(R, obj, sel, 0))


@_new("NSParagraphStyle", "lineSpacing", "paragraphSpacing", "headIndent", "tailIndent", "firstLineHeadIndent",
      "minimumLineHeight", "maximumLineHeight", "lineHeightMultiple", "defaultTabInterval")
def _para_floats(R, obj, sel):
    v = R.state.get(("props", obj), {}).get(sel)
    R.ret_d(v[1] if v else (28.0 if sel == "defaultTabInterval" else 0.0))


@_new("NSParagraphStyle", "tabStops")
def _para_tabs(R, obj, sel):
    R.ret(new_array(R, []))


@_cls_new("NSDistributedNotificationCenter", "defaultCenter", "notificationCenterForType:")
def _distributed_center(R, cls, sel):
    c = R.data_cells.get("distributed_center")
    if c is None:
        c = R.data_cells["distributed_center"] = R.alloc(R.by_addr[cls])
    R.ret(c)


@_new("NSDistributedNotificationCenter", "addObserver:selector:name:object:suspensionBehavior:",
      "postNotificationName:object:userInfo:deliverImmediately:", "postNotificationName:object:userInfo:options:",
      "setSuspended:")
def _distributed_noop(R, obj, sel):
    if sel.startswith("addObserver"):
        R.send(R.send(R.host("NSNotificationCenter").addr, "defaultCenter"), "addObserver:selector:name:object:",
               R.x(2), R.x(3), R.x(4), R.x(5))


@_new("NSInvocationOperation", "initWithTarget:selector:object:")
def _invocation_operation(R, obj, sel):
    target, selector, arg = R.x(2), R.sel_name(R.x(3)), R.x(4)
    R.state[("invocation-op", obj)] = (target, selector, arg)
    R.ret(R.send(obj, "init") or obj)


@_new("NSInvocationOperation", "main")
def _invocation_main(R, obj, sel):
    target, selector, arg = R.state.get(("invocation-op", obj), (0, "", 0))
    if target and selector:
        R.send(target, selector, arg) if selector.endswith(":") else R.send(target, selector)


@_new("NSBundle", "URLsForResourcesWithExtension:subdirectory:", "pathsForResourcesOfType:inDirectory:")
def _bundle_urls_for_ext(R, obj, sel):
    from .foundation_extras import _guest, _resources, bundle_root, file_url, new_url

    root = _resources(bundle_root(R, obj))
    ext = py_str(R, R.x(2)) if R.x(2) else ""
    sub = py_str(R, R.x(3)) if R.x(3) else ""
    d = os.path.join(root, sub) if sub else root
    out = []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        names = []
    for n in names:
        if not ext or n.endswith("." + ext):
            g = _guest(os.path.join(d, n))
            out.append(new_url(R, file_url(g)) if sel.startswith("URLs") else new_string(R, g))
    R.ret(new_array(R, out))


# ---------------------------------------------------------------- NSColor conversions and components
# mactowin keeps every color as sRGB components, so converting to another space or type returns it.

@_new("NSColor", "colorUsingType:", "colorUsingColorSpace:", "colorUsingColorSpaceName:",
      "colorUsingColorSpaceName:device:")
def _color_convert(R, obj, sel):
    R.ret(obj)


@_new("NSColor", "type")
def _color_type(R, obj, sel):
    R.ret(0)                       # NSColorTypeComponentBased


@_new("NSColor", "numberOfComponents")
def _color_ncomponents(R, obj, sel):
    R.ret(4)


@_new("NSColor", "getRed:green:blue:alpha:", "getComponents:")
def _color_get_rgba(R, obj, sel):
    import struct
    rgba = _color_rgba(R, obj)
    if sel == "getComponents:":
        if R.x(2):
            R.m.write(R.x(2), struct.pack("<4d", *rgba))
        return
    for i in range(4):
        if R.x(2 + i):
            R.m.write(R.x(2 + i), struct.pack("<d", rgba[i]))


def _hsb(rgba):
    import colorsys
    return colorsys.rgb_to_hsv(*rgba[:3])


@_new("NSColor", "hueComponent", "saturationComponent", "brightnessComponent")
def _color_hsb_component(R, obj, sel):
    h, s, v = _hsb(_color_rgba(R, obj))
    R.ret_d({"hueComponent": h, "saturationComponent": s, "brightnessComponent": v}[sel])


@_new("NSColor", "getHue:saturation:brightness:alpha:")
def _color_get_hsba(R, obj, sel):
    import struct
    rgba = _color_rgba(R, obj)
    vals = (*_hsb(rgba), rgba[3])
    for i in range(4):
        if R.x(2 + i):
            R.m.write(R.x(2 + i), struct.pack("<d", vals[i]))


@_new("NSColor", "whiteComponent")
def _color_white(R, obj, sel):
    r, g, b, _a = _color_rgba(R, obj)
    R.ret_d(0.299 * r + 0.587 * g + 0.114 * b)


@_new("NSColor", "blendedColorWithFraction:ofColor:")
def _color_blend(R, obj, sel):
    f = max(0.0, min(1.0, R.d(0)))
    a, b = _color_rgba(R, obj), _color_rgba(R, R.x(2))
    R.ret(appkit._color(R, tuple(x + (y - x) * f for x, y in zip(a, b))))


# ======================================================================= CTFont: character coverage, fallback

@libc("CTFontCopyCharacterSet")
def _ct_character_set(L):
    # every assigned, printable character: mactowin draws all text with fonts that cover them
    import unicodedata

    from .foundation_extras import new_charset

    R = L.m.objc
    cache = R.data_cells.setdefault("ct-charset", {})
    if "all" not in cache:
        cache["all"] = new_charset(R, lambda c: unicodedata.category(c) not in ("Cc", "Cn", "Cs", "Co", "Zl", "Zp"))
    L.ret(cache["all"])


@libc("CTFontCreateForString", "CTFontCreateForStringWithLanguage")
def _ct_font_for_string(L):
    L.ret(L.arg(0))               # the font itself covers the string (see CTFontCopyCharacterSet)


# ======================================================================= UTType (CoreServices, deprecated C API)

def _ut_conforms(a: str, b: str) -> bool:
    if a == b:
        return True
    parents = {"public.plain-text": "public.text", "public.utf8-plain-text": "public.plain-text",
               "public.utf16-plain-text": "public.plain-text", "public.rtf": "public.text",
               "public.html": "public.text", "public.xml": "public.text", "public.source-code": "public.plain-text",
               "public.json": "public.text", "public.text": "public.data", "public.image": "public.data",
               "public.png": "public.image", "public.jpeg": "public.image", "public.tiff": "public.image",
               "com.compuserve.gif": "public.image", "com.adobe.pdf": "public.data", "public.data": "public.item",
               "public.folder": "public.directory", "public.directory": "public.item",
               "com.apple.package": "public.directory", "com.apple.application-bundle": "com.apple.package",
               "public.movie": "public.audiovisual-content", "public.audio": "public.audiovisual-content",
               "public.audiovisual-content": "public.data", "public.archive": "public.data",
               "public.zip-archive": "public.archive", "public.executable": "public.item",
               "public.unix-executable": "public.executable", "public.url": "public.data",
               "public.file-url": "public.url"}
    seen = set()
    while a in parents and a not in seen:
        seen.add(a)
        a = parents[a]
        if a == b:
            return True
    return False


@libc("UTTypeConformsTo")
def _ut_conforms_to(L):
    R = L.m.objc
    a = py_str(R, L.arg(0)) if L.arg(0) else ""
    b = py_str(R, L.arg(1)) if L.arg(1) else ""
    L.ret(1 if _ut_conforms(a, b) else 0)


@libc("UTTypeEqual")
def _ut_equal(L):
    R = L.m.objc
    a = py_str(R, L.arg(0)) if L.arg(0) else ""
    b = py_str(R, L.arg(1)) if L.arg(1) else ""
    L.ret(1 if a == b else 0)


@libc("UCConvertSecondsToCFAbsoluteTime")
def _uc_seconds_to_absolute(L):
    # (UInt32 seconds since 1904, CFAbsoluteTime *out) -> OSStatus
    import struct

    secs = L.arg(0) & 0xFFFFFFFF
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<d", secs - 3061152000.0))
    L.ret(0)


# ======================================================================= NSFontManager

_FAMILIES = ["Helvetica", "Helvetica Neue", "Menlo", "Monaco", "Courier", "Courier New", "Times", "Times New Roman",
             "Arial", "Avenir", "Georgia", "Gill Sans", "Lucida Grande", "Optima", "Palatino", "SF Mono",
             "SF Pro", "Verdana", "Andale Mono", "Futura"]
NS_BOLD, NS_ITALIC, NS_FIXED_PITCH = 0x2, 0x1, 0x400


@_cls_new("NSFontManager", "sharedFontManager")
def _font_manager(R, cls, sel):
    if "font-manager" not in R.data_cells:
        R.data_cells["font-manager"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["font-manager"])


@_new("NSFontManager", "availableFontFamilies")
def _fm_families(R, obj, sel):
    R.ret(new_array(R, [new_string(R, f) for f in _FAMILIES]))


@_new("NSFontManager", "availableFonts")
def _fm_fonts(R, obj, sel):
    names = []
    for f in _FAMILIES:
        base = f.replace(" ", "")
        names += [base, base + "-Bold"]
    R.ret(new_array(R, [new_string(R, n) for n in names]))


@_new("NSFontManager", "availableMembersOfFontFamily:")
def _fm_members(R, obj, sel):
    fam = py_str(R, R.x(2)) if R.x(2) else ""
    base = fam.replace(" ", "")
    members = []
    for style, weight, traits in (("Regular", 5, 0), ("Bold", 9, NS_BOLD)):
        members.append(new_array(R, [new_string(R, base if style == "Regular" else f"{base}-{style}"),
                                     new_string(R, style), _number(R, weight), _number(R, traits)]))
    R.ret(new_array(R, members) if fam in _FAMILIES else 0)


def _number(R: Runtime, v: int) -> int:
    from .foundation import new_number
    return new_number(R, v, "q")


def _font_with(R: Runtime, name: str, size: float, bold: bool) -> int:
    f = appkit._font(R, size, bold)
    R.state[("font-name", f)] = name
    return f


@_new("NSFontManager", "fontWithFamily:traits:weight:size:")
def _fm_font_with_family(R, obj, sel):
    fam = py_str(R, R.x(2)) if R.x(2) else "Helvetica"
    bold = bool(R.x(3) & NS_BOLD) or (R.x(4) & 0xFFFFFFFF) >= 9
    name = fam.replace(" ", "") + ("-Bold" if bold else "")
    R.ret(_font_with(R, name, R.d(0), bold))


@_new("NSFontManager", "convertFont:toHaveTrait:", "convertFont:toNotHaveTrait:")
def _fm_convert_trait(R, obj, sel):
    font = R.x(2)
    if not font:
        return R.ret(0)
    size = _font_size(R, font)
    bold = bool(R.state.get(font, (0, False))[1]) if isinstance(R.state.get(font), tuple) else False
    if R.x(3) & NS_BOLD:
        bold = "NotHave" not in sel
    R.ret(_font_with(R, font_name(R, font) or "Helvetica", size, bold))


@_new("NSFontManager", "convertFont:toSize:")
def _fm_convert_size(R, obj, sel):
    font = R.x(2)
    st = R.state.get(font)
    bold = bool(st[1]) if isinstance(st, tuple) and len(st) > 1 else False
    R.ret(_font_with(R, font_name(R, font) or "Helvetica", R.d(0), bold) if font else 0)


@_new("NSFontManager", "convertFont:toFamily:", "convertFont:toFace:")
def _fm_convert_family(R, obj, sel):
    font = R.x(2)
    st = R.state.get(font)
    bold = bool(st[1]) if isinstance(st, tuple) and len(st) > 1 else False
    name = py_str(R, R.x(3)) if R.x(3) else "Helvetica"
    R.ret(_font_with(R, name, _font_size(R, font) if font else 13.0, bold))


@_new("NSFontManager", "traitsOfFont:")
def _fm_traits(R, obj, sel):
    font = R.x(2)
    st = R.state.get(font)
    traits = NS_BOLD if isinstance(st, tuple) and len(st) > 1 and st[1] else 0
    if font and is_monospaced(R, font):
        traits |= NS_FIXED_PITCH
    R.ret(traits)


@_new("NSFontManager", "weightOfFont:")
def _fm_weight(R, obj, sel):
    st = R.state.get(R.x(2))
    R.ret(9 if isinstance(st, tuple) and len(st) > 1 and st[1] else 5)


@_new("NSFontManager", "fontNamed:hasTraits:")
def _fm_named_has_traits(R, obj, sel):
    name = (py_str(R, R.x(2)) if R.x(2) else "").lower()
    want = R.x(3)
    has = (NS_BOLD if "bold" in name else 0) | (NS_FIXED_PITCH if any(h in name for h in _MONO_HINTS) else 0)
    R.ret(1 if (want & has) == want else 0)


@_new("NSFontManager", "setDelegate:", "setTarget:", "setAction:", "setSelectedFont:isMultiple:",
      "orderFrontFontPanel:", "setEnabled:", "addFontTrait:", "removeFontTrait:", "modifyFont:")
def _fm_noop(R, obj, sel):
    pass


@_new("NSFontManager", "selectedFont")
def _fm_selected(R, obj, sel):
    R.ret(0)


@_new("NSFontManager", "localizedNameForFamily:face:")
def _fm_localized_family(R, obj, sel):
    R.ret(R.x(2))


@_new("NSFontManager", "availableFontNamesWithTraits:")
def _fm_names_with_traits(R, obj, sel):
    want = R.x(2)
    names = []
    for f in _FAMILIES:
        base = f.replace(" ", "")
        mono = any(h in base.lower() for h in _MONO_HINTS)
        for name, bold in ((base, False), (base + "-Bold", True)):
            has = (NS_BOLD if bold else 0) | (NS_FIXED_PITCH if mono else 0)
            if (want & has) == want:
                names.append(name)
    R.ret(new_array(R, [new_string(R, n) for n in names]))


@_new("NSFont", "coveredCharacterSet")
def _font_covered_set(R, obj, sel):
    import unicodedata

    from .foundation_extras import new_charset

    cache = R.data_cells.setdefault("ct-charset", {})
    if "all" not in cache:
        cache["all"] = new_charset(R, lambda c: unicodedata.category(c) not in ("Cc", "Cn", "Cs", "Co", "Zl", "Zp"))
    R.ret(cache["all"])

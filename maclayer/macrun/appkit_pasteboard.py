"""NSPasteboard and NSPasteboardItem: what programs copy, paste and drag. The general pasteboard is the
Windows clipboard too (gui/clipboard.py); the others live in the program."""

from __future__ import annotations

import os
from typing import Dict, List, Optional

from .appkit_extras import APPKIT_MODULES
from .foundation import new_array, new_string, py_str
from .foundation_collections import _items
from .foundation_extras import data_bytes, file_url, new_data, new_url, url_path, url_text
from .gui import clipboard
from .libsystem import guest_path_str
from .objc import Runtime, classmethod_, data_provider, host_class, method

APPKIT_MODULES.add("appkit_pasteboard")
TEXT, URL, FILE_URL, RTF, HTML, TIFF, PNG, COLOR = (
    "public.utf8-plain-text", "public.url", "public.file-url", "public.rtf", "public.html", "public.tiff", "public.png",
    "com.apple.cocoa.pasteboard.color")
FILENAMES = "NSFilenamesPboardType"
# the names from before Uniform Type Identifiers -> today's
ALIASES = {"NSStringPboardType": TEXT, "public.utf16-plain-text": TEXT, "public.text": TEXT, "public.plain-text": TEXT,
           "Apple URL pasteboard type": URL, "NSURLPboardType": URL,
           "NeXT Rich Text Format v1.0 pasteboard type": RTF, "NSRTFPboardType": RTF,
           "NeXT TIFF v4.0 pasteboard type": TIFF, "NSTIFFPboardType": TIFF, "Apple HTML pasteboard type": HTML,
           "NSHTMLPboardType": HTML, "Apple PDF pasteboard type": "com.adobe.pdf", "NSPDFPboardType": "com.adobe.pdf",
           "NSColor pasteboard type": COLOR, "NSColorPboardType": COLOR,
           "NeXT tabular text pasteboard type": "public.utf8-tab-separated-values-text",
           "NSTabularTextPboardType": "public.utf8-tab-separated-values-text"}
NAMES = {"NSGeneralPboard": "general", "NSFindPboard": "find", "NSDragPboard": "drag", "NSFontPboard": "font",
         "NSRulerPboard": "ruler", **{f"NSPasteboardName{k}": k.lower() for k in ("General", "Find", "Drag", "Font", "Ruler")}}

host_class("NSPasteboardItem", "NSObject")

for _symbol, _name in NAMES.items():
    def _name_constant(R, _n=_name):
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, new_string(R, f"Apple CFPasteboard {_n}"))
        return cell
    data_provider("_" + _symbol)(_name_constant)


class Item:
    """One thing on a pasteboard, in several forms: type -> a string, data or property list object."""

    def __init__(self):
        self.data: Dict[str, int] = {}
        self.providers: Dict[str, tuple] = {}             # type -> (who has it, how it is asked)
        self.obj = 0
        self.board: Optional["Board"] = None

    def types(self) -> List[str]:
        return list(self.data) + [t for t in self.providers if t not in self.data]


class Board:
    def __init__(self, name: str, obj: int = 0):
        self.name, self.obj = name, obj
        self.items: List[Item] = []
        self.count = 0
        self.seen = -1                                    # the Windows clipboard's number when last read or written


def canonical(kind: str) -> str:
    return ALIASES.get(kind, kind)


def board(R: Runtime, obj: int) -> Board:
    b = R.state.get(obj)
    if not isinstance(b, Board):
        b = R.state[obj] = Board("", obj)
    return b


def named_board(R: Runtime, name: str) -> int:
    boards = R.data_cells.setdefault("pasteboards", {})
    if name not in boards:
        boards[name] = obj = R.alloc(R.host("NSPasteboard"))
        R.state[obj] = Board(name, obj)
    return boards[name]


def item_object(R: Runtime, i: Item) -> int:
    if not i.obj:
        i.obj = R.alloc(R.host("NSPasteboardItem"))
        R.state[("pb-item", i.obj)] = i
    return i.obj


def _item(R: Runtime, obj: int) -> Item:
    i = R.state.get(("pb-item", obj))
    if i is None:
        i = R.state[("pb-item", obj)] = Item()
        i.obj = obj
    return i


# ======================================================================= values

def value_of(R: Runtime, i: Item, kind: str) -> int:
    """An item's object for a type, fetched from who promised it if need be."""
    kind = canonical(kind)
    if kind not in i.data and kind in i.providers:
        who, how = i.providers.pop(kind)
        named = new_string(R, kind)
        if how == "owner" and i.board is not None and R.responds(who, "pasteboard:provideDataForType:"):
            R.send(who, "pasteboard:provideDataForType:", i.board.obj, named)
        elif how == "provider" and R.responds(who, "pasteboard:item:provideDataForType:"):
            R.send(who, "pasteboard:item:provideDataForType:", i.board.obj if i.board else 0, item_object(R, i), named)
        elif how == "writer":
            v = R.send(who, "pasteboardPropertyListForType:", named)
            if v:
                i.data[kind] = v
    return i.data.get(kind, 0)


def as_string(R: Runtime, value: int) -> int:
    if not value or R.is_kind(value, "NSString"):
        return value
    if R.is_kind(value, "NSURL"):
        return new_string(R, url_text(R, value))
    if R.is_kind(value, "NSData"):
        raw = data_bytes(R, value)
        return new_string(R, raw.decode("utf-16", "replace") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else
                          raw.decode("utf-8", "replace"))
    return 0


def as_data(R: Runtime, value: int) -> int:
    if not value or R.is_kind(value, "NSData"):
        return value
    if R.is_kind(value, "NSString"):
        return new_data(R, py_str(R, value).encode("utf-8", "surrogatepass"))
    if R.is_kind(value, "NSURL"):
        return new_data(R, url_text(R, value).encode())
    return R.send(R.host("NSPropertyListSerialization").addr, "dataWithPropertyList:format:options:error:", value, 200, 0, 0)


def as_plist(R: Runtime, value: int) -> int:
    if value and R.is_kind(value, "NSData"):
        return R.send(R.host("NSPropertyListSerialization").addr, "propertyListWithData:options:format:error:", value, 0, 0, 0)
    return value


def files(R: Runtime, b: Board) -> List[str]:
    """The paths (the program's) of the files on a pasteboard."""
    out = []
    for i in b.items:
        s = as_string(R, value_of(R, i, FILE_URL)) if FILE_URL in i.types() else 0
        if s:
            out.append(url_path(R, new_url(R, py_str(R, s))).rstrip("/") or "/")
    return out


def put_files(R: Runtime, b: Board, paths: List[str]) -> None:
    for p in paths:
        i = Item()
        i.board = b
        i.data[FILE_URL] = new_string(R, file_url(p))
        b.items.append(i)


# ======================================================================= the Windows clipboard

def import_clipboard(R: Runtime, b: Board) -> None:
    if b.name != "general" or not clipboard.available():
        return
    now = clipboard.sequence()
    if now == b.seen:
        return
    b.seen = now
    b.items, b.count = [], b.count + 1
    got = clipboard.read()
    put_files(R, b, [guest_path_str(p) for p in got.pop(clipboard.FILES, [])])
    if got:
        i = Item()
        i.board = b
        for kind, value in got.items():
            i.data[kind] = new_string(R, value) if isinstance(value, str) else new_data(R, value)
        b.items.append(i)


def export_clipboard(R: Runtime, b: Board) -> None:
    if b.name != "general" or not clipboard.available():
        return
    from .libsystem import host_path_str

    out: Dict[str, object] = {}
    paths = files(R, b)
    if paths:
        out[clipboard.FILES] = [host_path_str(p) for p in paths]
    for i in b.items[:1]:
        for kind in (TEXT, HTML, RTF, PNG, TIFF):
            v = value_of(R, i, kind) if kind in i.types() else 0
            if not v:
                continue
            if kind in (TEXT, HTML):
                out[kind] = py_str(R, as_string(R, v))
            elif kind == TIFF:
                png = _png(data_bytes(R, as_data(R, v)))
                if png and PNG not in out:
                    out[PNG] = png
            else:
                out[kind] = data_bytes(R, as_data(R, v))
    if out and clipboard.write(out):
        b.seen = clipboard.sequence()


def _png(picture: bytes) -> Optional[bytes]:
    import io

    try:
        from PIL import Image

        out = io.BytesIO()
        Image.open(io.BytesIO(picture)).save(out, "PNG")
        return out.getvalue()
    except Exception:  # noqa: BLE001
        return None


# ======================================================================= NSPasteboard

@classmethod_("NSPasteboard", "generalPasteboard")
def _general(R, cls, sel):
    R.ret(named_board(R, "general"))


@classmethod_("NSPasteboard", "pasteboardWithName:")
def _with_name(R, cls, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    name = name[len("Apple CFPasteboard "):] if name.startswith("Apple CFPasteboard ") else NAMES.get(name, name)
    R.ret(named_board(R, name))


@classmethod_("NSPasteboard", "pasteboardWithUniqueName")
def _unique(R, cls, sel):
    import uuid

    R.ret(named_board(R, f"CFPasteboardUnique-{uuid.uuid4()}"))


@classmethod_("NSPasteboard", "pasteboardByFilteringFile:", "pasteboardByFilteringData:ofType:",
              "pasteboardByFilteringTypesInPasteboard:")
def _filtering(R, cls, sel):
    R.ret(R.x(2) if sel.endswith("InPasteboard:") else named_board(R, "filtered"))


@method("NSPasteboard", "name")
def _name(R, obj, sel):
    name = board(R, obj).name
    R.ret(new_string(R, f"Apple CFPasteboard {name}" if name in NAMES.values() else name))


@method("NSPasteboard", "changeCount")
def _change_count(R, obj, sel):
    b = board(R, obj)
    import_clipboard(R, b)
    R.ret(b.count)


@method("NSPasteboard", "releaseGlobally")
def _release(R, obj, sel):
    b = board(R, obj)
    R.data_cells.get("pasteboards", {}).pop(b.name, None)


@method("NSPasteboard", "clearContents", "prepareForNewContentsWithOptions:")
def _clear(R, obj, sel):
    b = board(R, obj)
    b.items, b.count = [], b.count + 1
    if b.name == "general":
        b.seen = clipboard.sequence()
    R.ret(b.count)


def _declare(R: Runtime, b: Board, types: int, owner: int) -> None:
    if not b.items:
        b.items.append(Item())
        b.items[0].board = b
    for t in _items(R, types):
        kind = canonical(py_str(R, t))
        if owner:
            b.items[0].providers[kind] = (owner, "owner")
        else:
            b.items[0].providers.setdefault(kind, (0, "declared"))


@method("NSPasteboard", "declareTypes:owner:")
def _declare_types(R, obj, sel):
    types, owner = R.x(2), R.x(3)
    count = R.send(obj, "clearContents")
    _declare(R, board(R, obj), types, owner)
    R.ret(count)


@method("NSPasteboard", "addTypes:owner:")
def _add_types(R, obj, sel):
    b = board(R, obj)
    _declare(R, b, R.x(2), R.x(3))
    R.ret(b.count)


@method("NSPasteboard", "setString:forType:", "setData:forType:", "setPropertyList:forType:")
def _set_value(R, obj, sel):
    b, value, kind = board(R, obj), R.x(2), py_str(R, R.x(3)) if R.x(3) else TEXT
    if kind == FILENAMES:
        b.items = [i for i in b.items if any(p[1] != "declared" for p in i.providers.values()) or i.data]
        put_files(R, b, [py_str(R, p) for p in _items(R, as_plist(R, value))])
    else:
        if not b.items:
            b.items.append(Item())
            b.items[0].board = b
        kind = canonical(kind)
        b.items[0].providers.pop(kind, None)
        b.items[0].data[kind] = R.send(value, "copy") if value and R.is_kind(value, "NSMutableString") else value
    export_clipboard(R, b)
    R.ret(1)


@method("NSPasteboard", "stringForType:", "dataForType:", "propertyListForType:")
def _get_value(R, obj, sel):
    b, kind = board(R, obj), py_str(R, R.x(2)) if R.x(2) else TEXT
    import_clipboard(R, b)
    if kind == FILENAMES:
        paths = files(R, b)
        value = new_array(R, [new_string(R, p) for p in paths]) if paths else 0
        return R.ret(as_data(R, value) if sel == "dataForType:" else value if sel.startswith("prop") else 0)
    if canonical(kind) == TEXT:                           # each item's text, a line each
        parts = [as_string(R, value_of(R, i, TEXT)) for i in b.items if TEXT in i.types()]
        text = new_string(R, "\n".join(py_str(R, p) for p in parts if p)) if len(parts) > 1 else parts[0] if parts else 0
        return R.ret(as_data(R, text) if sel == "dataForType:" else text)
    value = next((v for v in (value_of(R, i, kind) for i in b.items if canonical(kind) in i.types()) if v), 0)
    if not value and canonical(kind) == URL:              # a file is a URL too
        value = next((value_of(R, i, FILE_URL) for i in b.items if FILE_URL in i.types()), 0)
    if not value and canonical(kind) == TIFF:
        png = next((value_of(R, i, PNG) for i in b.items if PNG in i.types()), 0)
        value = _tiff(R, png) if png else 0
    R.ret({"stringForType:": as_string, "dataForType:": as_data}.get(sel, as_plist)(R, value))


def _tiff(R: Runtime, png: int) -> int:
    import io

    try:
        from PIL import Image

        out = io.BytesIO()
        Image.open(io.BytesIO(data_bytes(R, as_data(R, png)))).save(out, "TIFF")
        return new_data(R, out.getvalue())
    except Exception:  # noqa: BLE001
        return 0


def available_types(R: Runtime, b: Board) -> List[str]:
    out: List[str] = []
    for i in b.items:
        out += [t for t in i.types() if t not in out and i.providers.get(t, (1,))[0] or t in i.data and t not in out]
    if FILE_URL in out:
        out += [t for t in (FILENAMES,) if t not in out]
    if PNG in out and TIFF not in out:
        out.append(TIFF)
    return out


@method("NSPasteboard", "types")
def _types(R, obj, sel):
    b = board(R, obj)
    import_clipboard(R, b)
    R.ret(new_array(R, [new_string(R, t) for t in available_types(R, b)]))


def _has(R: Runtime, have: List[str], wanted: str) -> bool:
    wanted = canonical(wanted)
    return wanted in have or wanted == URL and FILE_URL in have


@method("NSPasteboard", "availableTypeFromArray:")
def _available(R, obj, sel):
    b = board(R, obj)
    import_clipboard(R, b)
    have = available_types(R, b)
    R.ret(next((t for t in _items(R, R.x(2)) if _has(R, have, py_str(R, t))), 0))


@method("NSPasteboard", "canReadItemWithDataConformingToTypes:")
def _can_read_types(R, obj, sel):
    b = board(R, obj)
    import_clipboard(R, b)
    R.ret(int(_conforming(R, available_types(R, b), _items(R, R.x(2)))))


def _conforming(R: Runtime, have: List[str], wanted: List[int]) -> bool:
    ut = R.host("UTType").addr
    for w in wanted:
        if _has(R, have, py_str(R, w)):
            return True
        b = R.send(ut, "typeWithIdentifier:", w)
        for kind in have:
            a = R.send(ut, "typeWithIdentifier:", new_string(R, kind))
            if a and b and R.send(a, "conformsToType:", b) & 0xFF:
                return True
    return False


@method("NSPasteboard", "pasteboardItems")
def _get_items(R, obj, sel):
    b = board(R, obj)
    import_clipboard(R, b)
    R.ret(new_array(R, [item_object(R, i) for i in b.items]))


@method("NSPasteboard", "indexOfPasteboardItem:")
def _index_of(R, obj, sel):
    objs = [i.obj for i in board(R, obj).items]
    R.ret(objs.index(R.x(2)) if R.x(2) in objs else 0x7FFFFFFFFFFFFFFF)


# ----------------------------------------------------------------------- objects that write themselves

def written(R: Runtime, o: int) -> Optional[Item]:
    """An object as an item, as its -writableTypesForPasteboard: says, or as Foundation's objects do."""
    if R.is_kind(o, "NSPasteboardItem"):
        return _item(R, o)
    i = Item()
    found = R.lookup(R.class_of(o), "writableTypesForPasteboard:")
    if found and found[0] == "guest":
        for t in _items(R, R.send(o, "writableTypesForPasteboard:", 0)):
            i.providers[canonical(py_str(R, t))] = (o, "writer")
    elif R.is_kind(o, "NSString"):
        i.data[TEXT] = o
    elif R.is_kind(o, "NSURL"):
        text = url_text(R, o)
        i.data[FILE_URL if text.startswith("file:") else URL] = new_string(R, text)
        if not text.startswith("file:"):
            i.data[TEXT] = new_string(R, text)
    elif R.is_kind(o, "NSAttributedString"):
        i.data[RTF] = R.send(o, "RTFFromRange:documentAttributes:", 0, R.send(o, "length"), 0)
        i.data[TEXT] = R.send(o, "string")
    elif R.is_kind(o, "NSImage"):
        i.data[TIFF] = R.send(o, "TIFFRepresentation")
    elif R.is_kind(o, "NSColor"):
        i.data[COLOR] = R.send(R.host("NSKeyedArchiver").addr, "archivedDataWithRootObject:", o)
    else:
        return None
    return i


@method("NSPasteboard", "writeObjects:")
def _write_objects(R, obj, sel):
    b, done = board(R, obj), False
    for o in _items(R, R.x(2)):
        i = written(R, o)
        if i is not None:
            i.board, done = b, True
            b.items.append(i)
    export_clipboard(R, b)
    R.ret(int(done))


def _file_type(R: Runtime, path: str) -> str:
    from .uniform_types import for_extension

    ext = os.path.splitext(path.rstrip("/"))[1].lstrip(".")
    folder = os.path.isdir(R.m.map_path(path))
    if ext:
        return for_extension(R, ext)
    return "public.folder" if folder else "public.data"


def _flag(R: Runtime, options: int, key: str) -> bool:
    v = R.send(options, "objectForKey:", new_string(R, key)) if options else 0
    return bool(v and R.send(v, "boolValue") & 0xFF)


def read_as(R: Runtime, i: Item, cls: int, options: int) -> int:
    """An item as an object of a class, 0 if it has no fitting form."""
    c, have = R.by_addr.get(cls), i.types()
    if c is None:
        return 0

    def text(kind):
        s = as_string(R, value_of(R, i, kind)) if kind in have else 0
        return py_str(R, s) if s else None
    found = R.lookup(c.meta, "readableTypesForPasteboard:")
    if found and found[0] == "guest":
        for t in _items(R, R.send(cls, "readableTypesForPasteboard:", i.board.obj if i.board else 0)):
            kind = canonical(py_str(R, t))
            value = value_of(R, i, kind) if kind in have else 0
            if not value:
                continue
            how = R.send(cls, "readingOptionsForType:pasteboard:", t, i.board.obj if i.board else 0) if \
                R.responds(cls, "readingOptionsForType:pasteboard:") else 0
            if how & 4:                                   # NSPasteboardReadingAsKeyedArchive
                return R.send(R.host("NSKeyedUnarchiver").addr, "unarchiveObjectWithData:", as_data(R, value))
            value = as_string(R, value) if how & 1 else as_plist(R, value) if how & 2 else as_data(R, value)
            return R.send(R.send(cls, "alloc"), "initWithPasteboardPropertyList:ofType:", value, t)
        return 0
    name = c.name
    while c.superclass is not None and c.guest:
        c = c.superclass
        name = c.name
    if name == "NSPasteboardItem":
        return item_object(R, i)
    if name in ("NSString", "NSMutableString"):
        s = text(TEXT)
        return new_string(R, s) if s is not None else 0
    if name == "NSURL":
        s = text(FILE_URL)
        if s is None and not _flag(R, options, "NSPasteboardURLReadingFileURLsOnlyKey"):
            s = text(URL)
        if s is None:
            return 0
        url = new_url(R, s)
        kinds = R.send(options, "objectForKey:", new_string(R, "NSPasteboardURLReadingContentsConformToTypesKey")) if \
            options else 0
        if kinds and s.startswith("file:"):
            kind = _file_type(R, url_path(R, url))
            if not kind or not _conforming(R, [kind], _items(R, kinds)):
                return 0
        return url
    if name in ("NSAttributedString", "NSMutableAttributedString"):
        if RTF in have:
            return R.send(R.send(cls, "alloc"), "initWithRTF:documentAttributes:", as_data(R, value_of(R, i, RTF)), 0)
        s = text(TEXT)
        return R.send(R.send(cls, "alloc"), "initWithString:", new_string(R, s)) if s is not None else 0
    if name == "NSImage":
        for kind in (PNG, TIFF, "public.jpeg", "com.compuserve.gif"):
            if kind in have:
                return R.send(R.send(cls, "alloc"), "initWithData:", as_data(R, value_of(R, i, kind)))
        s = text(FILE_URL)
        if s and os.path.splitext(s)[1].lower() in (".png", ".jpg", ".jpeg", ".gif", ".tiff", ".tif", ".bmp", ".icns"):
            return R.send(R.send(cls, "alloc"), "initWithContentsOfURL:", new_url(R, s))
        return 0
    if name == "NSColor" and COLOR in have:
        return R.send(R.host("NSKeyedUnarchiver").addr, "unarchiveObjectWithData:", as_data(R, value_of(R, i, COLOR)))
    return 0


def read_objects(R: Runtime, b: Board, classes: List[int], options: int) -> List[int]:
    out = []
    for i in b.items:
        o = next((o for o in (read_as(R, i, c, options) for c in classes) if o), 0)
        if o:
            out.append(o)
    return out


@method("NSPasteboard", "readObjectsForClasses:options:", "canReadObjectForClasses:options:")
def _read_objects(R, obj, sel):
    b, classes, options = board(R, obj), _items(R, R.x(2)), R.x(3)
    import_clipboard(R, b)
    got = read_objects(R, b, classes, options)
    R.ret(int(bool(got)) if sel.startswith("can") else new_array(R, got))


# ======================================================================= NSPasteboardItem

@method("NSPasteboardItem", "init")
def _item_init(R, obj, sel):
    _item(R, obj)
    R.ret(obj)


@method("NSPasteboardItem", "types")
def _item_types(R, obj, sel):
    R.ret(new_array(R, [new_string(R, t) for t in _item(R, obj).types()]))


@method("NSPasteboardItem", "availableTypeFromArray:")
def _item_available(R, obj, sel):
    have = _item(R, obj).types()
    R.ret(next((t for t in _items(R, R.x(2)) if _has(R, have, py_str(R, t))), 0))


@method("NSPasteboardItem", "setDataProvider:forTypes:")
def _item_provider(R, obj, sel):
    for t in _items(R, R.x(3)):
        _item(R, obj).providers[canonical(py_str(R, t))] = (R.x(2), "provider")
    R.ret(1)


@method("NSPasteboardItem", "setString:forType:", "setData:forType:", "setPropertyList:forType:")
def _item_set(R, obj, sel):
    _item(R, obj).data[canonical(py_str(R, R.x(3)))] = R.x(2)
    R.ret(1)


@method("NSPasteboardItem", "stringForType:", "dataForType:", "propertyListForType:")
def _item_get(R, obj, sel):
    v = value_of(R, _item(R, obj), py_str(R, R.x(2)))
    R.ret({"stringForType:": as_string, "dataForType:": as_data}.get(sel, as_plist)(R, v))


# ======================================================================= URLs and pasteboards

@classmethod_("NSURL", "URLFromPasteboard:")
def _url_from(R, cls, sel):
    got = read_objects(R, board(R, R.x(2)), [cls], 0)
    R.ret(got[0] if got else 0)


@method("NSURL", "writeToPasteboard:")
def _url_write(R, obj, sel):
    pb = R.x(2)
    R.ret(R.send(pb, "writeObjects:", new_array(R, [obj])))


@classmethod_("NSImage", "imageTypes", "imageUnfilteredTypes")
def _image_types(R, cls, sel):
    R.ret(new_array(R, [new_string(R, t) for t in (PNG, TIFF, "public.jpeg", "com.compuserve.gif", "com.microsoft.bmp",
                                                   "com.apple.icns", "com.microsoft.ico")]))



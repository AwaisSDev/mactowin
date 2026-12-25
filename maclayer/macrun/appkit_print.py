"""Printing: NSPrintInfo, NSPrintOperation, the panels around them, and CGPDFContext.

What is printed is first made into a PDF, page by page, by the views' own drawing (pdfwriter.py). It then goes to a
Windows printer, or is the file the program or the user asked for."""

from __future__ import annotations

import math
import os
import struct
import sys
from typing import Dict, List, Optional, Tuple

from . import appkit
from .appkit import Drawing, app_state, gui, view, window
from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import new_dictionary
from .graphics import ContextData
from .libsystem import libc
from .objc import KNOWN_STRING_CONSTANTS, Runtime, classmethod_, host_class, method
from .pdfwriter import PdfFile, PdfPainter

Rect = Tuple[float, float, float, float]

KNOWN_STRING_CONSTANTS.update({"_NSPrint" + a: b for a, b in {
    "PaperName": "NSPaperName", "PaperSize": "NSPaperSize", "Orientation": "NSOrientation",
    "ScalingFactor": "NSScalingFactor", "LeftMargin": "NSLeftMargin", "RightMargin": "NSRightMargin",
    "TopMargin": "NSTopMargin", "BottomMargin": "NSBottomMargin", "HorizontallyCentered": "NSHorizontallyCentered",
    "VerticallyCentered": "NSVerticallyCentered", "HorizontalPagination": "NSHorizontalPagination",
    "VerticalPagination": "NSVerticalPagination", "JobDisposition": "NSJobDisposition", "SavePath": "NSSavePath",
    "JobSavingURL": "NSJobSavingURL", "Copies": "NSCopies", "AllPages": "NSPrintAllPages", "FirstPage": "NSFirstPage",
    "LastPage": "NSLastPage", "MustCollate": "NSMustCollate", "ReversePageOrder": "NSReversePageOrder",
    "PagesAcross": "NSPagesAcross", "PagesDown": "NSPagesDown", "SelectionOnly": "NSPrintSelectionOnly",
    "SpoolJob": "NSPrintSpoolJob", "PreviewJob": "NSPrintPreviewJob", "SaveJob": "NSPrintSaveJob",
    "CancelJob": "NSPrintCancelJob", "Printer": "NSPrinter",
    "PanelAccessorySummaryItemNameKey": "name", "PanelAccessorySummaryItemDescriptionKey": "description"}.items()})
KNOWN_STRING_CONSTANTS.update({"_kCGPDFContext" + k: "kCGPDFContext" + k for k in (
    "MediaBox", "CropBox", "Title", "Author", "Creator", "Subject", "Keywords", "OwnerPassword", "UserPassword")})

for _name, _super in (("NSPrintInfo", "NSObject"), ("NSPrinter", "NSObject"), ("NSPrintOperation", "NSObject"),
                      ("NSPrintPanel", "NSObject"), ("NSPageLayout", "NSObject")):
    host_class(_name, _super)

A4, LETTER = (595.0, 842.0), (612.0, 792.0)
PAPERS = {"iso-a4": A4, "na-letter": LETTER, "iso-a3": (842.0, 1191.0), "iso-a5": (420.0, 595.0), "na-legal": (612.0, 1008.0)}
AUTO, FIT, CLIP = 0, 1, 2                                  # NSPrintingPaginationMode


# ======================================================================= NSPrintInfo: a dictionary with accessors

def _usual_paper() -> str:
    """Letter where it is used, A4 everywhere else."""
    import locale

    place = (os.environ.get("LC_ALL") or os.environ.get("LC_PAPER") or os.environ.get("LANG") or "")
    if os.name == "nt":
        place = locale.getlocale()[0] or ""
    return "na-letter" if any(p in place for p in ("_US", "_CA", "_MX", "United States", "Canada", "Mexico")) else "iso-a4"


def _defaults(R: Runtime) -> List[Tuple[str, int]]:
    paper = _usual_paper()
    size = R.send(R.host("NSValue").addr, "valueWithSize:", fargs=PAPERS[paper])
    numbers = {"NSOrientation": 0, "NSScalingFactor": 1.0, "NSLeftMargin": 72.0, "NSRightMargin": 72.0,
               "NSTopMargin": 90.0, "NSBottomMargin": 90.0, "NSHorizontallyCentered": True, "NSVerticallyCentered": True,
               "NSHorizontalPagination": CLIP, "NSVerticalPagination": AUTO, "NSCopies": 1, "NSPrintAllPages": True,
               "NSFirstPage": 1, "NSLastPage": 0x7FFFFFFF, "NSMustCollate": True, "NSReversePageOrder": False,
               "NSPagesAcross": 1, "NSPagesDown": 1, "NSPrintSelectionOnly": False, "NSPrintHeaderAndFooter": False}
    return [("NSPaperName", new_string(R, paper)), ("NSPaperSize", size),
            ("NSJobDisposition", new_string(R, "NSPrintSpoolJob")),
            *((k, new_number(R, v, "d") if isinstance(v, float) else new_number(R, v)) for k, v in numbers.items())]


def facts(R: Runtime, info: int) -> int:
    """The dictionary behind a print info; the program may change it directly."""
    d = R.state.get(("print-info", info))
    if not d:
        d = R.state[("print-info", info)] = new_dictionary(R, [(new_string(R, k), v) for k, v in _defaults(R)], True)
    return d


def get(R: Runtime, info: int, key: str) -> int:
    return R.send(facts(R, info), "objectForKey:", new_string(R, key))


def put(R: Runtime, info: int, key: str, value: int) -> None:
    d = facts(R, info)
    R.send(d, "setObject:forKey:", value, new_string(R, key)) if value else R.send(d, "removeObjectForKey:", new_string(R, key))


def number(R: Runtime, info: int, key: str, default: float = 0.0) -> float:
    v = get(R, info, key)
    return R.send(v, "doubleValue", float_result=True) if v else default


def paper(R: Runtime, info: int) -> Tuple[float, float]:
    v = get(R, info, "NSPaperSize")
    if not v:
        return A4
    return R.send(v, "sizeValue", full=True)[2][:2]


def imageable(size: Tuple[float, float]) -> Rect:
    """What a printer can reach: a quarter of an inch stays free on each side."""
    return 18.0, 18.0, size[0] - 36.0, size[1] - 36.0


@classmethod_("NSPrintInfo", "sharedPrintInfo")
def _shared(R, cls, sel):
    if not R.data_cells.get("print-info"):
        R.data_cells["print-info"] = R.send(R.send(cls, "alloc"), "init")
    R.ret(R.data_cells["print-info"])


@classmethod_("NSPrintInfo", "setSharedPrintInfo:")
def _set_shared(R, cls, sel):
    R.data_cells["print-info"] = R.x(2)


@classmethod_("NSPrintInfo", "defaultPrinter")
def _default_printer(R, cls, sel):
    R.ret(_printer(R, ""))


@method("NSPrintInfo", "init")
def _info_init(R, obj, sel):
    facts(R, obj)
    R.ret(obj)


@method("NSPrintInfo", "initWithDictionary:")
def _info_with(R, obj, sel):
    given = R.x(2)
    d = facts(R, obj)
    if given:
        R.send(d, "addEntriesFromDictionary:", given)
    R.ret(obj)


@method("NSPrintInfo", "copy", "copyWithZone:")
def _info_copy(R, obj, sel):
    new = R.alloc(R.by_addr[R.send(obj, "class")])
    R.state[("print-info", new)] = R.send(facts(R, obj), "mutableCopy")
    R.ret(new)


@method("NSPrintInfo", "initWithCoder:")
def _info_coder(R, obj, sel):
    coder = R.x(2)
    d = R.send(coder, "decodeObjectForKey:", new_string(R, "NSAttributes"))
    mine = facts(R, obj)
    if d and R.is_kind(d, "NSDictionary"):
        R.send(mine, "addEntriesFromDictionary:", d)
    R.ret(obj)


@method("NSPrintInfo", "encodeWithCoder:")
def _info_encode(R, obj, sel):
    R.send(R.x(2), "encodeObject:forKey:", facts(R, obj), new_string(R, "NSAttributes"))


@method("NSPrintInfo", "dictionary")
def _info_dictionary(R, obj, sel):
    R.ret(facts(R, obj))


@method("NSPrintInfo", "printSettings")
def _info_settings(R, obj, sel):
    key = ("print-settings", obj)
    if key not in R.state:
        R.state[key] = new_dictionary(R, [], True)
    R.ret(R.state[key])


def _accessor(name: str, key: str, kind: str) -> None:
    setter = f"set{name[2:] if name.startswith('is') else name[0].upper() + name[1:]}:"

    @method("NSPrintInfo", name)
    def _get(R, obj, sel):
        if kind == "d":
            R.ret_d(number(R, obj, key))
        elif kind == "@":
            R.ret(get(R, obj, key))
        else:
            R.ret(int(number(R, obj, key)))

    @method("NSPrintInfo", setter)
    def _set(R, obj, sel):
        if kind == "d":
            value = new_number(R, R.d(0), "d")
        elif kind == "@":
            value = R.x(2)
        else:
            value = new_number(R, bool(R.x(2) & 0xFF) if kind == "b" else R.x(2))
        put(R, obj, key, value)


for _n, _k, _t in (("leftMargin", "NSLeftMargin", "d"), ("rightMargin", "NSRightMargin", "d"), ("topMargin", "NSTopMargin", "d"),
                   ("bottomMargin", "NSBottomMargin", "d"), ("scalingFactor", "NSScalingFactor", "d"),
                   ("isHorizontallyCentered", "NSHorizontallyCentered", "b"), ("isVerticallyCentered", "NSVerticallyCentered", "b"),
                   ("horizontalPagination", "NSHorizontalPagination", "i"), ("verticalPagination", "NSVerticalPagination", "i"),
                   ("isSelectionOnly", "NSPrintSelectionOnly", "b"), ("jobDisposition", "NSJobDisposition", "@")):
    _accessor(_n, _k, _t)


@method("NSPrintInfo", "paperSize")
def _paper_size(R, obj, sel):
    R.ret_d(*paper(R, obj))


@method("NSPrintInfo", "setPaperSize:")
def _set_paper_size(R, obj, sel):
    w, h = R.d(0), R.d(1)
    put(R, obj, "NSPaperSize", R.send(R.host("NSValue").addr, "valueWithSize:", fargs=(w, h)))
    put(R, obj, "NSOrientation", new_number(R, int(w > h)))


@method("NSPrintInfo", "orientation")
def _orientation(R, obj, sel):
    R.ret(int(number(R, obj, "NSOrientation")))


@method("NSPrintInfo", "setOrientation:")
def _set_orientation(R, obj, sel):
    """The paper turns with it."""
    lying = int(bool(R.x(2)))
    w, h = paper(R, obj)
    if lying != int(w > h):
        put(R, obj, "NSPaperSize", R.send(R.host("NSValue").addr, "valueWithSize:", fargs=(h, w)))
    put(R, obj, "NSOrientation", new_number(R, lying))


@method("NSPrintInfo", "paperName", "localizedPaperName")
def _paper_name(R, obj, sel):
    name = get(R, obj, "NSPaperName")
    if sel == "paperName" or not name:
        return R.ret(name)
    R.ret(new_string(R, {"iso-a4": "A4", "na-letter": "US Letter", "iso-a3": "A3", "iso-a5": "A5",
                         "na-legal": "US Legal"}.get(py_str(R, name), py_str(R, name))))


@method("NSPrintInfo", "setPaperName:")
def _set_paper_name(R, obj, sel):
    name = R.x(2)
    size = PAPERS.get(py_str(R, name)) if name else None
    put(R, obj, "NSPaperName", name)
    if size:
        w, h = size if not number(R, obj, "NSOrientation") else size[::-1]
        put(R, obj, "NSPaperSize", R.send(R.host("NSValue").addr, "valueWithSize:", fargs=(w, h)))


@method("NSPrintInfo", "imageablePageBounds")
def _imageable(R, obj, sel):
    R.ret_d(*imageable(paper(R, obj)))


@method("NSPrintInfo", "printer")
def _info_printer(R, obj, sel):
    R.ret(get(R, obj, "NSPrinter") or _printer(R, ""))


@method("NSPrintInfo", "setPrinter:")
def _info_set_printer(R, obj, sel):
    put(R, obj, "NSPrinter", R.x(2))


@method("NSPrintInfo", "setUpPrintOperationDefaultValues", "updateFromPMPageFormat", "updateFromPMPrintSettings",
        "takeSettingsFromPDFInfo:")
def _info_nothing(R, obj, sel):
    pass


# ======================================================================= NSPrinter

def _printer(R: Runtime, name: str) -> int:
    known = R.data_cells.setdefault("printers", {})
    if name not in known:
        known[name] = R.alloc(R.host("NSPrinter"))
        R.state[("printer", known[name])] = name
    return known[name]


@classmethod_("NSPrinter", "printerWithName:", "printerNames", "printerTypes", "printerWithType:")
def _printers(R, cls, sel):
    names = gui(R).printers()
    if sel == "printerNames":
        return R.ret(new_array(R, [new_string(R, n) for n in names]))
    if sel == "printerTypes":
        return R.ret(new_array(R, []))
    name = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(_printer(R, name) if name in names else 0)


@method("NSPrinter", "name", "type")
def _printer_name(R, obj, sel):
    names = gui(R).printers()
    R.ret(new_string(R, R.state.get(("printer", obj)) or (names[0] if names else "")))


@method("NSPrinter", "languageLevel")
def _printer_level(R, obj, sel):
    R.ret(0)


# ======================================================================= the operation

class Operation:
    def __init__(self, target: int, info: int):
        self.view, self.info = target, info
        self.pdf_pages = None                             # what gives a document's own pages
        self.shows_panel = self.shows_progress = True
        self.title, self.panel, self.data, self.path = 0, 0, 0, ""
        self.inside: Optional[Rect] = None                # -[NSView dataWithPDFInsideRect:] and the like
        self.page, self.first, self.count = 0, 1, 0
        self.order, self.threaded, self.context = 1, 0, 0
        self.accessory = 0
        self.wrap = False                                 # a web page: laid out again, as wide as the paper


def _op(R: Runtime, obj: int) -> Operation:
    return R.state[("print-op", obj)]


def _make(R: Runtime, cls: int, target: int, info: int) -> int:
    obj = R.send(R.send(cls, "alloc"), "init")
    R.send(target, "retain")
    shared = info or R.send(R.host("NSPrintInfo").addr, "sharedPrintInfo")
    R.state[("print-op", obj)] = Operation(target, R.send(shared, "copy"))
    return obj


@classmethod_("NSPrintOperation", "printOperationWithView:", "printOperationWithView:printInfo:")
def _with_view(R, cls, sel):
    R.ret(_make(R, cls, R.x(2), R.x(3) if sel.endswith("Info:") else 0))


@classmethod_("NSPrintOperation", "PDFOperationWithView:insideRect:toData:", "PDFOperationWithView:insideRect:toData:printInfo:",
              "PDFOperationWithView:insideRect:toPath:printInfo:", "EPSOperationWithView:insideRect:toData:",
              "EPSOperationWithView:insideRect:toData:printInfo:", "EPSOperationWithView:insideRect:toPath:printInfo:")
def _pdf_of(R, cls, sel):
    target, where, info, rect = R.x(2), R.x(3), R.x(4) if sel.endswith("Info:") else 0, tuple(R.d(i) for i in range(4))
    obj = _make(R, cls, target, info)
    op = _op(R, obj)
    op.inside, op.shows_panel = rect, False
    if "toPath" in sel:
        op.path = R.m.map_path(py_str(R, where))
    else:
        op.data = where
    R.ret(obj)


@classmethod_("NSPrintOperation", "currentOperation")
def _current(R, cls, sel):
    R.ret(R.data_cells.get("print-operation", 0))


@classmethod_("NSPrintOperation", "setCurrentOperation:")
def _set_current(R, cls, sel):
    R.data_cells["print-operation"] = R.x(2)


def _property(name: str, field: str, kind: str = "@") -> None:
    @method("NSPrintOperation", name)
    def _get(R, obj, sel):
        R.ret(int(getattr(_op(R, obj), field)))

    @method("NSPrintOperation", f"set{name[0].upper()}{name[1:]}:")
    def _set(R, obj, sel):
        v = R.x(2)
        if kind == "@" and v:
            R.send(v, "retain")
        setattr(_op(R, obj), field, bool(v & 0xFF) if kind == "b" else v)


for _n, _f, _t in (("showsPrintPanel", "shows_panel", "b"), ("showsProgressPanel", "shows_progress", "b"),
                   ("canSpawnSeparateThread", "threaded", "b"), ("pageOrder", "order", "i"), ("jobTitle", "title", "@"),
                   ("printInfo", "info", "@"), ("accessoryView", "accessory", "@")):
    _property(_n, _f, _t)


@method("NSPrintOperation", "setShowPanels:")
def _show_panels(R, obj, sel):
    op = _op(R, obj)
    op.shows_panel = op.shows_progress = bool(R.x(2) & 0xFF)


@method("NSPrintOperation", "showPanels")
def _shows(R, obj, sel):
    R.ret(int(_op(R, obj).shows_panel))


@method("NSPrintOperation", "view", "currentPage", "isCopyingOperation", "context", "preferredRenderingQuality")
def _op_facts(R, obj, sel):
    op = _op(R, obj)
    R.ret({"view": op.view, "currentPage": op.page, "context": op.context,
           "isCopyingOperation": int(op.inside is not None)}.get(sel, 0))


@method("NSPrintOperation", "pageRange")
def _op_range(R, obj, sel):
    op = _op(R, obj)
    R.m.set_x(0, op.first)
    R.m.set_x(1, op.count or 0x7FFFFFFFFFFFFFFF)


@method("NSPrintOperation", "printPanel")
def _op_panel(R, obj, sel):
    op = _op(R, obj)
    if not op.panel:
        op.panel = R.send(R.send(R.host("NSPrintPanel").addr, "alloc"), "init")
    R.ret(op.panel)


@method("NSPrintOperation", "setPrintPanel:")
def _op_set_panel(R, obj, sel):
    _op(R, obj).panel = R.x(2)
    if R.x(2):
        R.send(R.x(2), "retain")


@method("NSPrintOperation", "createContext", "destroyContext", "cleanUpOperation", "deliverResult")
def _op_steps(R, obj, sel):
    R.ret(1)


@method("NSPrintOperation", "runOperation")
def _run(R, obj, sel):
    R.ret(int(run(R, obj)))


@method("NSPrintOperation", "runOperationModalForWindow:delegate:didRunSelector:contextInfo:")
def _run_modal(R, obj, sel):
    delegate, action, context = R.x(3), R.x(4), R.x(5)
    ok = run(R, obj)
    if delegate and action:
        R.send(delegate, R.m.cstr(action).decode(), obj, int(ok), context)


# ======================================================================= pages

class Sheet:
    """One page: which part of the view, and where on the paper, from its top left corner."""

    def __init__(self, rect: Rect, x: float = 0.0, y: float = 0.0, scale: float = 1.0):
        self.rect, self.x, self.y, self.scale = rect, x, y, scale


def new_file(R: Runtime, title: str = "") -> PdfFile:
    b = gui(R)
    file = PdfFile(b.font_file, {"Title": title} if title else {})
    file.measure = lambda text, size, face: b.text_width(text, (size, face))
    return file


def draw_part(R: Runtime, obj: int, rect: Rect, p) -> None:
    """A part of a view (in its own coordinates) with everything in it; the painter's origin is the part's top left
    corner."""
    from .gui.draw import draw_view

    v, st = view(R, obj), app_state(R)
    x, y, w, h = rect
    x -= v.origin[0]
    y -= v.origin[1]
    if not v.flipped:
        y = v.frame[3] - y - h                            # from the top
    before, st.page = st.page, (obj, (x, y, w, h))
    try:
        for sub, place, seen in appkit.shown_views(R, obj):
            left, top = seen[0] - x, seen[1] + v.above - y
            if left >= w or top >= h or left + seen[2] <= 0 or top + seen[3] <= 0:
                continue
            p.push(place[0] - x, place[1] + v.above - y, (left, top, seen[2], seen[3]))
            try:
                draw_view(gui(R), R, sub, p)
            finally:
                p.pop()
    finally:
        st.page = before


def as_pdf(R: Runtime, obj: int, rect: Rect) -> bytes:
    """A part of a view as a page of its own size."""
    file = new_file(R)
    p = PdfPainter(file, max(1.0, rect[2]), max(1.0, rect[3]))
    p.save()
    draw_part(R, obj, rect, p)
    p.restore()
    p.done()
    return file.finish()


def _own_range(R: Runtime, obj: int) -> Optional[Tuple[int, int]]:
    """The pages of a view that divides itself."""
    cell = R.m.libc.malloc_(16)
    R.m.write(cell, struct.pack("<QQ", 1, 0x7FFFFFFFFFFFFFFF))
    try:
        if not R.send(obj, "knowsPageRange:", cell) & 0xFF:
            return None
        return R.m.u64(cell), R.m.u64(cell + 8)
    finally:
        R.m.libc.free_(cell)


def _lowest(R: Runtime, obj: int, top: float, bottom: float) -> float:
    """Where a page may end so that nothing is cut in two (-adjustPageHeightNew:top:bottom:limit:)."""
    cell = R.m.libc.malloc_(8)
    R.m.write(cell, struct.pack("<d", bottom))
    try:
        R.send(obj, "adjustPageHeightNew:top:bottom:limit:", cell, fargs=(top, bottom, top + (bottom - top) * 0.8))
        return R.m.f64(cell)
    finally:
        R.m.libc.free_(cell)


def sheets(R: Runtime, op: Operation) -> List[Sheet]:
    """How the view is spread over the paper."""
    info, v = op.info, view(R, op.view)
    own = _own_range(R, op.view)                          # (first: programs set the margins while they are asked)
    pw, ph = paper(R, info)
    left, top = number(R, info, "NSLeftMargin"), number(R, info, "NSTopMargin")
    room_w = max(1.0, pw - left - number(R, info, "NSRightMargin"))
    room_h = max(1.0, ph - top - number(R, info, "NSBottomMargin"))
    scale = number(R, info, "NSScalingFactor", 1.0) or 1.0
    if v.kind == "textview":
        from .appkit_textview import fit_all

        fit_all(R)
    out: List[Sheet] = []
    if own is not None:
        first, count = own
        for n in range(first, first + min(count, 20000)):
            op.page = n
            rect = R.send(op.view, "rectForPage:", n, full=True)[2]
            if rect[2] <= 0 or rect[3] <= 0:              # there is no such page
                break
            out.append(Sheet(rect, scale=scale))
    else:
        bx, by = v.origin
        bw, bh = v.frame[2], v.frame[3]
        across, down = int(number(R, info, "NSHorizontalPagination")), int(number(R, info, "NSVerticalPagination"))
        if across == FIT and bw * scale > room_w:
            scale = room_w / bw
        if down == FIT and bh * scale > room_h:
            scale = min(scale, room_h / bh)
        page_w, page_h = room_w / scale, room_h / scale
        columns = [(x, min(page_w, bw - x)) for x in _steps(bw, page_w)] if across == AUTO else [(0.0, min(bw, page_w))]
        rows, at = [], 0.0
        while at < bh - 0.01:
            end = min(bh, at + page_h)
            if end < bh and v.flipped and down == AUTO:
                end = max(at + 1.0, min(end, _lowest(R, op.view, by + at, by + end) - by))
            rows.append((at, end - at))
            at = end
            if down == CLIP:
                break
        for x, w in columns:
            for y, h in rows:
                out.append(Sheet((bx + x, by + (y if v.flipped else bh - y - h), w, h), scale=scale))
    for s in out:
        w, h = s.rect[2] * s.scale, s.rect[3] * s.scale
        s.x, s.y = left, top
        if number(R, info, "NSHorizontallyCentered") and w < room_w:
            s.x += (room_w - w) / 2
        if number(R, info, "NSVerticallyCentered") and h < room_h and not op.wrap:
            s.y += (room_h - h) / 2
    return out


def _steps(whole: float, part: float) -> List[float]:
    return [i * part for i in range(max(1, math.ceil(whole / part - 1e-6)))]


def _title(R: Runtime, op: Operation) -> str:
    own = op.title or (R.send(op.view, "printJobTitle") if R.responds(op.view, "printJobTitle") else 0)
    return py_str(R, own) if own else ""


def page_context(p, height: float) -> ContextData:
    """A program's drawing on a whole page: from its lower left corner upwards."""
    return ContextData(p, lambda x, y: (x, height - y), (0.0, 0.0, p.width, height))


def make_pages(R: Runtime, obj: int) -> bytes:
    """The whole job as a PDF."""
    op = _op(R, obj)
    if op.inside is not None:
        return as_pdf(R, op.view, op.inside)
    pw, ph = paper(R, op.info)
    title = _title(R, op)
    file = new_file(R, title)
    all_of = sheets(R, op)
    wanted = list(enumerate(all_of, 1))
    if not number(R, op.info, "NSPrintAllPages", 1.0):
        first, last = number(R, op.info, "NSFirstPage", 1.0), number(R, op.info, "NSLastPage", 1e9)
        wanted = [(n, s) for n, s in wanted if first <= n <= last]
    if number(R, op.info, "NSReversePageOrder"):
        wanted.reverse()
    op.count = len(all_of)
    border = R.lookup(R.class_of(op.view), "drawPageBorderWithSize:")[0] == "guest"
    for n, s in wanted:
        op.page = n
        p = PdfPainter(file, pw, ph)
        if border:
            p.save()
            ctx = page_context(p, ph)
            with appkit.drawing(R, Drawing(ctx, None, False)):
                R.send(op.view, "drawPageBorderWithSize:", fargs=(pw, ph))
            p.restore()
        elif number(R, op.info, "NSPrintHeaderAndFooter"):
            _header(R, op, p, title, n, len(all_of))
        if R.lookup(R.class_of(op.view), "locationOfPrintRect:")[0] == "guest":
            x, y = R.send(op.view, "locationOfPrintRect:", fargs=s.rect, full=True)[2][:2]
            s.x, s.y = x, ph - y - s.rect[3] * s.scale
        p.push(s.x, s.y, (s.x, s.y, s.rect[2] * s.scale, s.rect[3] * s.scale))
        p.scale(s.scale)
        draw_part(R, op.view, s.rect, p)
        p.pop()
        p.done()
    return file.finish()


def _header(R: Runtime, op: Operation, p, title: str, n: int, count: int) -> None:
    """What AppKit puts above and below: the title and the date, and the page's number."""
    import time

    b, font, grey = gui(R), (9.0, False), (0.25, 0.25, 0.25, 1.0)
    left, right = max(18.0, number(R, op.info, "NSLeftMargin")), p.width - max(18.0, number(R, op.info, "NSRightMargin"))
    date, page = time.strftime("%Y-%m-%d %H:%M"), f"Page {n} of {count}"
    top, low = max(18.0, number(R, op.info, "NSTopMargin") / 2), p.height - max(18.0, number(R, op.info, "NSBottomMargin") / 2)
    p.text_on(left, top, title, *font, grey)
    p.text_on(right - b.text_width(date, font), top, date, *font, grey)
    p.text_on(right - b.text_width(page, font), low, page, *font, grey)


# ======================================================================= running it

def run(R: Runtime, obj: int) -> bool:
    op = _op(R, obj)
    before = R.data_cells.get("print-operation", 0)
    R.data_cells["print-operation"] = obj
    try:
        return _go(R, obj, op)
    finally:
        op.page = 0
        R.data_cells["print-operation"] = before


def _go(R: Runtime, obj: int, op: Operation) -> bool:
    how = get(R, op.info, "NSJobDisposition")
    how = py_str(R, how) if how else ""
    if how == "NSPrintCancelJob":
        return False
    saved = _saving_path(R, op) if how == "NSPrintSaveJob" else op.path
    job = None
    if not saved and not op.data:
        for c in _panel(R, op.panel)["controllers"] if op.panel else ():
            R.send(c, "setRepresentedObject:", op.info)
        wanted = {"all": bool(number(R, op.info, "NSPrintAllPages", 1.0)), "first": int(number(R, op.info, "NSFirstPage", 1)),
                  "last": int(number(R, op.info, "NSLastPage", 1)), "copies": int(number(R, op.info, "NSCopies", 1))}
        job = gui(R).choose_printer(title=_title(R, op), paper=paper(R, op.info), panel=op.shows_panel, **wanted)
        if job is None:
            put(R, op.info, "NSJobDisposition", new_string(R, "NSPrintCancelJob"))
            return False
        if not job.all:
            for key, value in (("NSPrintAllPages", False), ("NSFirstPage", job.first), ("NSLastPage", job.last)):
                put(R, op.info, key, new_number(R, value))
    if callable(op.pdf_pages):
        pdf = op.pdf_pages(op)
    elif op.wrap:
        width, height = view(R, op.view).frame[2:]
        room = paper(R, op.info)[0] - number(R, op.info, "NSLeftMargin") - number(R, op.info, "NSRightMargin")
        R.send(op.view, "setFrameSize:", fargs=(max(100.0, room / (number(R, op.info, "NSScalingFactor", 1.0) or 1.0)), height))
        try:
            pdf = make_pages(R, obj)
        finally:
            R.send(op.view, "setFrameSize:", fargs=(width, height))
    else:
        pdf = make_pages(R, obj)
    if op.data:
        cell = R.m.libc.malloc_(len(pdf))
        R.m.write(cell, pdf)
        R.send(op.data, "setLength:", 0)
        R.send(op.data, "appendBytes:length:", cell, len(pdf))
        R.m.libc.free_(cell)
        return True
    if job is not None:
        return job.print(pdf)
    with open(saved, "wb") as f:
        f.write(pdf)
    return True


def _saving_path(R: Runtime, op: Operation) -> str:
    from .foundation_extras import url_path

    url, path = get(R, op.info, "NSJobSavingURL"), get(R, op.info, "NSSavePath")
    if not url and not path:
        return ""
    return R.m.map_path(url_path(R, url) if url else py_str(R, path))


class FileJob:
    """Printing where there is no printer: into a file."""

    def __init__(self, path: str, **wanted):
        self.path, self.all = path, wanted["all"]
        self.first, self.last = wanted["first"], wanted["last"]

    def print(self, pdf: bytes) -> bool:
        with open(self.path, "wb") as f:
            f.write(pdf)
        sys.stderr.write(f"[print] {len(pdf)} bytes -> {self.path}\n")
        return True


# ======================================================================= views

@method("NSView", "knowsPageRange:")
def _knows(R, obj, sel):
    R.ret(0)


@method("NSView", "rectForPage:")
def _rect_for(R, obj, sel):
    R.ret_d(0.0, 0.0, 0.0, 0.0)


@method("NSView", "locationOfPrintRect:")
def _location(R, obj, sel):
    op = R.data_cells.get("print-operation", 0)
    info = _op(R, op).info if op else R.send(R.host("NSPrintInfo").addr, "sharedPrintInfo")
    _pw, ph = paper(R, info)
    h = R.d(3)
    R.ret_d(number(R, info, "NSLeftMargin"), ph - number(R, info, "NSTopMargin") - h)


@method("NSView", "adjustPageHeightNew:top:bottom:limit:")
def _adjust_height(R, obj, sel):
    """A page ends above whatever it would cut, if that is not too far up."""
    cell, bottom, limit = R.x(2), R.d(1), R.d(2)
    for low, high in _solid(R, obj):
        if low < bottom < high and low >= limit:
            bottom = low
    if cell:
        R.m.write(cell, struct.pack("<d", bottom))


def _solid(R: Runtime, obj: int) -> List[Tuple[float, float]]:
    """From where to where the view must not be cut: lines of text, rows."""
    v = view(R, obj)
    if v.kind == "textview":
        from .appkit_textview import printed_lines

        return printed_lines(R, obj)
    if v.kind in ("table", "outline"):
        height = R.send(obj, "rowHeight", float_result=True) + 2.0
        return [(i * height, (i + 1) * height) for i in range(R.send(obj, "numberOfRows"))]
    out = []
    for s in v.subviews:
        sv = view(R, s)
        if not sv.hidden and (not sv.subviews or sv.kind not in ("", "view")):
            out.append((sv.frame[1], sv.frame[1] + sv.frame[3]))
    return out


@method("NSView", "adjustPageWidthNew:left:right:limit:")
def _adjust_width(R, obj, sel):
    if R.x(2):
        R.m.write(R.x(2), struct.pack("<d", R.d(1)))


@method("NSView", "heightAdjustLimit", "widthAdjustLimit")
def _limits(R, obj, sel):
    R.ret_d(0.2)


@method("NSView", "drawPageBorderWithSize:", "drawSheetBorderWithSize:", "beginDocument", "endDocument", "endPage",
        "beginPageInRect:atPlacement:")
def _page_steps(R, obj, sel):
    pass


@method("NSView", "printJobTitle")
def _job_title(R, obj, sel):
    win = view(R, obj).window
    R.ret(R.send(win, "title") if win else 0)


@method("NSView", "pageHeader", "pageFooter")
def _page_lines(R, obj, sel):
    R.ret(R.send(R.send(R.host("NSAttributedString").addr, "alloc"), "initWithString:", new_string(R, "")))


@method("NSView", "print:", "printView:")
def _view_print(R, obj, sel):
    R.send(R.send(R.host("NSPrintOperation").addr, "printOperationWithView:", obj), "runOperation")


@method("NSWindow", "print:")
def _window_print(R, obj, sel):
    if window(R, obj).content:
        R.send(window(R, obj).content, "print:", R.x(2))


@method("NSView", "dataWithPDFInsideRect:")
def _pdf_data(R, obj, sel):
    from .foundation_extras import new_data

    R.ret(new_data(R, as_pdf(R, obj, tuple(R.d(i) for i in range(4)))))


@method("NSWindow", "dataWithPDFInsideRect:")
def _window_pdf_data(R, obj, sel):
    from .foundation_extras import new_data

    content = window(R, obj).content
    R.ret(new_data(R, as_pdf(R, content, tuple(R.d(i) for i in range(4))) if content else b""))


@method("NSView", "writePDFInsideRect:toPasteboard:")
def _pdf_board(R, obj, sel):
    from .foundation_extras import new_data

    board, data = R.x(2), new_data(R, as_pdf(R, obj, tuple(R.d(i) for i in range(4))))
    R.send(board, "setData:forType:", data, new_string(R, "com.adobe.pdf"))


# ======================================================================= the panels

def _panel(R: Runtime, obj: int) -> Dict:
    return R.state.setdefault(("print-panel", obj), {"controllers": [], "options": 3})


@classmethod_("NSPrintPanel", "printPanel")
@classmethod_("NSPageLayout", "pageLayout")
def _new_panel(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init"))


@method("NSPrintPanel", "options", "setOptions:")
def _panel_options(R, obj, sel):
    if sel == "options":
        return R.ret(_panel(R, obj)["options"])
    _panel(R, obj)["options"] = R.x(2)


@method("NSPrintPanel", "addAccessoryController:", "removeAccessoryController:")
@method("NSPageLayout", "addAccessoryController:", "removeAccessoryController:")
def _panel_add(R, obj, sel):
    held, c = _panel(R, obj)["controllers"], R.x(2)
    if sel.startswith("add"):
        R.send(c, "retain")
        held.append(c)
    elif c in held:
        held.remove(c)


@method("NSPrintPanel", "accessoryControllers")
@method("NSPageLayout", "accessoryControllers")
def _panel_controllers(R, obj, sel):
    R.ret(new_array(R, _panel(R, obj)["controllers"]))


@method("NSPrintPanel", "setJobStyleHint:", "setHelpAnchor:", "setDefaultButtonTitle:", "setAccessoryView:", "updateFromPrintInfo",
        "finalWritePrintInfo")
@method("NSPageLayout", "setAccessoryView:")
def _panel_nothing(R, obj, sel):
    pass


@method("NSPrintPanel", "jobStyleHint", "helpAnchor", "defaultButtonTitle", "accessoryView", "printInfo")
@method("NSPageLayout", "accessoryView", "printInfo")
def _panel_nil(R, obj, sel):
    R.ret(0)


def _choose_paper(R: Runtime, info: int) -> bool:
    chosen = gui(R).choose_paper(paper=paper(R, info), margins=tuple(number(R, info, k) for k in (
        "NSLeftMargin", "NSTopMargin", "NSRightMargin", "NSBottomMargin")))
    if chosen is None:
        return False
    (w, h), margins = chosen
    put(R, info, "NSPaperSize", R.send(R.host("NSValue").addr, "valueWithSize:", fargs=(w, h)))
    put(R, info, "NSOrientation", new_number(R, int(w > h)))
    for k, m in zip(("NSLeftMargin", "NSTopMargin", "NSRightMargin", "NSBottomMargin"), margins):
        put(R, info, k, new_number(R, float(m), "d"))
    return True


@method("NSPageLayout", "runModal", "runModalWithPrintInfo:")
def _layout_run(R, obj, sel):
    info = R.x(2) if sel.endswith(":") else R.send(R.host("NSPrintInfo").addr, "sharedPrintInfo")
    R.ret(int(_choose_paper(R, info)))


@method("NSPageLayout", "beginSheetWithPrintInfo:modalForWindow:delegate:didEndSelector:contextInfo:")
def _layout_sheet(R, obj, sel):
    info, delegate, action = R.x(2), R.x(4), R.x(5)
    context = R.x(6)
    ok = _choose_paper(R, info)
    if delegate and action:
        R.send(delegate, R.m.cstr(action).decode(), obj, int(ok), context)


@method("NSApplication", "runPageLayout:")
def _app_layout(R, obj, sel):
    _choose_paper(R, R.send(R.host("NSPrintInfo").addr, "sharedPrintInfo"))


# ======================================================================= documents

@method("NSDocument", "printInfo")
def _doc_info(R, obj, sel):
    key = ("doc-print-info", obj)
    if not R.state.get(key):
        R.state[key] = R.send(R.send(R.host("NSPrintInfo").addr, "sharedPrintInfo"), "copy")
    R.ret(R.state[key])


@method("NSDocument", "setPrintInfo:")
def _doc_set_info(R, obj, sel):
    R.state[("doc-print-info", obj)] = R.send(R.x(2), "copy") if R.x(2) else 0


@method("NSDocument", "runPageLayout:")
def _doc_layout(R, obj, sel):
    info = R.send(R.send(obj, "printInfo"), "copy")
    if _choose_paper(R, info) and R.send(obj, "shouldChangePrintInfo:", info) & 0xFF:
        R.send(obj, "setPrintInfo:", info)


@method("NSDocument", "shouldChangePrintInfo:", "preparePageLayout:")
def _doc_may(R, obj, sel):
    R.ret(1)


@method("NSDocument", "printDocument:")
def _doc_print(R, obj, sel):
    R.send(obj, "printDocumentWithSettings:showPrintPanel:delegate:didPrintSelector:contextInfo:",
           new_dictionary(R, []), 1, 0, 0, 0)


@method("NSDocument", "printDocumentWithSettings:showPrintPanel:delegate:didPrintSelector:contextInfo:")
def _doc_print_with(R, obj, sel):
    settings, panel, delegate, action, context = R.x(2), R.x(3) & 0xFF, R.x(4), R.x(5), R.x(6)
    cell = R.m.libc.malloc_(8)
    R.m.put_u64(cell, 0)
    op = R.send(obj, "printOperationWithSettings:error:", settings, cell)
    error = R.m.u64(cell)
    R.m.libc.free_(cell)
    if op:
        R.send(op, "setShowsPrintPanel:", panel)
        R.send(obj, "runModalPrintOperation:delegate:didRunSelector:contextInfo:", op, delegate, action, context)
        return
    if error:
        R.send(obj, "presentError:", error)
    if delegate and action:
        R.send(delegate, R.m.cstr(action).decode(), obj, 0, context)


@method("NSDocument", "printOperationWithSettings:error:")
def _doc_operation(R, obj, sel):
    R.ret(0)


@method("NSDocument", "runModalPrintOperation:delegate:didRunSelector:contextInfo:")
def _doc_run(R, obj, sel):
    op, delegate, action, context = R.x(2), R.x(3), R.x(4), R.x(5)
    ok = R.send(op, "runOperation") & 0xFF
    if delegate and action:
        R.send(delegate, R.m.cstr(action).decode(), obj, ok, context)


# ======================================================================= CGPDFContext

class PdfContext(ContextData):
    """A program's own PDF. It draws on the page between BeginPage and EndPage."""

    def __init__(self, R: Runtime, consumer: int, path: str, box: Rect, title: str):
        super().__init__(None, None, box)
        self.R, self.consumer, self.path, self.box, self.size = R, consumer, path, box, box
        self.file: Optional[PdfFile] = new_file(R, title)
        self.page: Optional[PdfPainter] = None

    def begin(self, box: Optional[Rect]) -> None:
        self.end()
        if self.file is None:
            return
        self.size = x, y, w, h = box or self.box
        self.page = self.painter = PdfPainter(self.file, w, h)
        self.device = lambda px, py: (px - x, h - (py - y))
        self.gs.__init__()
        self.gs.clip = self.size

    def end(self) -> None:
        if self.page is not None:
            page, self.page = self.page, None
            self.finish()
            page.done()

    def close(self) -> None:
        self.end()
        if self.file is None:
            return
        data, self.file = self.file.finish(), None
        if self.path:
            try:
                with open(self.path, "wb") as f:
                    f.write(data)
            except OSError as e:
                sys.stderr.write(f"maclayer: cannot write {self.path}: {e}\n")
        elif self.consumer:
            feed(self.R, self.consumer, data)


def feed(R: Runtime, consumer: int, data: bytes) -> None:
    """Bytes to a CGDataConsumer: a CFMutableData, a file, or the program's function."""
    st = R.state.get(consumer)
    if not isinstance(st, dict):
        return
    if st["kind"] == "_CGDataConsumerCreateWithURL" or st["kind"].endswith("WithURL"):
        from .foundation_extras import url_path

        with open(R.m.map_path(url_path(R, st["target"])), "wb") as f:
            f.write(data)
        return
    cell = R.m.libc.malloc_(len(data))
    R.m.write(cell, data)
    if st["kind"].endswith("WithCFData"):
        R.send(st["target"], "appendBytes:length:", cell, len(data))
    elif st.get("callbacks"):
        put_bytes, release = R.m.u64(st["callbacks"]), R.m.u64(st["callbacks"] + 8)
        at = 0
        while at < len(data):
            took = R.m.call(put_bytes, st["target"], cell + at, min(65536, len(data) - at)) if put_bytes else 0
            if not took:
                break
            at += took
        if release:
            R.m.call(release, st["target"])
    R.m.libc.free_(cell)


def _box(L, at: int) -> Optional[Rect]:
    return struct.unpack("<4d", L.m.read(at, 32)) if at else None


@libc("CGPDFContextCreate", "CGPDFContextCreateWithURL")
def _pdf_context(L):
    R = L.m.objc
    target, box, about, path = L.arg(0), _box(L, L.arg(1)) or (0.0, 0.0, *LETTER), L.arg(2), ""
    if not target:
        return L.ret(0)
    title = R.send(about, "objectForKey:", new_string(R, "kCGPDFContextTitle")) if about else 0
    if L.stub_kind.endswith("WithURL"):
        from .foundation_extras import url_path

        path, target = R.m.map_path(url_path(R, target)), 0
    obj = R.alloc(R.host("__CGContext"))
    R.state[obj] = PdfContext(R, target, path, box, py_str(R, title) if title else "")
    L.ret(obj)


def _pdf(L) -> Optional[PdfContext]:
    ctx = L.m.objc.state.get(L.arg(0))
    return ctx if isinstance(ctx, PdfContext) else None


@libc("CGPDFContextBeginPage")
def _begin_page(L):
    ctx, about, box, R = _pdf(L), L.arg(1), None, L.m.objc
    if about:
        data = R.send(about, "objectForKey:", new_string(R, "kCGPDFContextMediaBox"))
        if data and R.send(data, "length") >= 32:
            box = _box(L, R.send(data, "bytes"))
    if ctx is not None:
        ctx.begin(box)


@libc("CGContextBeginPage")
def _begin_page_box(L):
    ctx = _pdf(L)
    if ctx is not None:
        ctx.begin(_box(L, L.arg(1)))


@libc("CGPDFContextEndPage", "CGContextEndPage")
def _end_page(L):
    ctx = _pdf(L)
    if ctx is not None:
        ctx.end()


@libc("CGPDFContextClose")
def _close_pdf(L):
    ctx = _pdf(L)
    if ctx is not None:
        ctx.close()


@libc("CGPDFContextSetURLForRect")
def _pdf_link(L):
    from .foundation_extras import url_text
    from .graphics import transformed_rect

    ctx, url = _pdf(L), L.arg(1)
    rect = tuple(L.m.d(i) for i in range(4))
    if ctx is not None and ctx.page is not None and url:
        ctx.page.link(transformed_rect(ctx.full(), rect), url_text(L.m.objc, url))


@libc("CGPDFContextAddDestinationAtPoint", "CGPDFContextSetDestinationForRect", "CGPDFContextAddDocumentMetadata",
      "CGPDFContextSetOutline")
def _pdf_unused(L):
    pass


# ======================================================================= PDFKit: pages that are ready

def on_paper(data: bytes, size: Tuple[float, float], scaling: int, turn: bool) -> bytes:
    """A PDF's pages, each in the middle of a sheet. scaling: 0 as they are, 1 as large as fits, 2 smaller if needed."""
    import io

    import pypdf

    out, source = pypdf.PdfWriter(), pypdf.PdfWriter(clone_from=io.BytesIO(data))
    for page in source.pages:
        page.transfer_rotation_to_content()
        box = page.cropbox
        w, h = float(box.width), float(box.height)
        pw, ph = size
        if turn and (w > h) != (pw > ph):
            pw, ph = ph, pw
        _x, _y, rw, rh = imageable((pw, ph))
        fit = min(rw / w, rh / h) if w and h else 1.0
        k = 1.0 if scaling == 0 or w <= pw + 1 and h <= ph + 1 and scaling == 2 else fit
        sheet = out.add_blank_page(pw, ph)
        move = pypdf.Transformation().translate(-float(box.left), -float(box.bottom)).scale(k).translate(
            (pw - w * k) / 2, (ph - h * k) / 2)
        sheet.merge_transformed_page(page, move)
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()


@method("PDFDocument", "printOperationForPrintInfo:scalingMode:autoRotate:")
def _pdf_operation(R, obj, sel):
    from .foundation_extras import data_bytes

    info, scaling, turn = R.x(2), R.x(3) & 0xFFFFFFFF, bool(R.x(4) & 0xFF)
    made = _make(R, R.host("NSPrintOperation").addr, obj, info)
    op = _op(R, made)

    def pages(op: Operation) -> bytes:
        data = on_paper(data_bytes(R, R.send(obj, "dataRepresentation")), paper(R, op.info), scaling, turn)
        return data if number(R, op.info, "NSPrintAllPages", 1.0) else _some(
            data, int(number(R, op.info, "NSFirstPage", 1.0)), int(number(R, op.info, "NSLastPage", 1e9)))
    op.pdf_pages = pages
    R.ret(made)


def _some(data: bytes, first: int, last: int) -> bytes:
    import io

    import pypdf

    out = pypdf.PdfWriter()
    for page in pypdf.PdfReader(io.BytesIO(data)).pages[max(0, first - 1):last]:
        out.add_page(page)
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()

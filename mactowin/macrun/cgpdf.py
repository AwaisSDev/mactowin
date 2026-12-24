"""CoreGraphics' view of a PDF file: CGPDFDocument, CGPDFPage, and the dictionaries, arrays, strings and
streams a file is made of (read by pypdf)."""

from __future__ import annotations

import struct
import sys

from . import coregraphics as cg
from .graphics import concat
from .libsystem import libc
from .objc import Runtime, call_block, host_class

host_class("__CGPDFDocument", "NSObject")
host_class("__CGPDFPage", "NSObject")
NULL, BOOLEAN, INTEGER, REAL, NAME, STRING, ARRAY, DICTIONARY, STREAM = range(1, 10)       # CGPDFObjectType


def _R(L) -> Runtime:
    return L.m.objc


def document_for(R: Runtime, obj: int) -> int:
    """The CGPDFDocument of a PDFDocument."""
    key = ("cgpdf", obj)
    if key not in R.state:
        ref = R.state[key] = R.alloc(R.host("__CGPDFDocument"))
        R.state[("pdf-of", ref)] = obj
    return R.state[key]


def page_for(R: Runtime, obj: int) -> int:
    key = ("cgpdf", obj)
    if key not in R.state:
        ref = R.state[key] = R.alloc(R.host("__CGPDFPage"))
        R.state[("pdf-of", ref)] = obj
    return R.state[key]


def _doc(R: Runtime, ref: int):
    from .pdfkit import doc

    return doc(R, R.state.get(("pdf-of", ref), 0))


def _page(R: Runtime, ref: int):
    from .pdfkit import page

    obj = R.state.get(("pdf-of", ref), 0)
    return page(R, obj) if obj else None


# ======================================================================= values of the file

def handle(R: Runtime, value) -> int:
    """A pointer that stands for a value of the file; the same one for the same value."""
    value = value.get_object() if hasattr(value, "get_object") else value
    known = R.data_cells.setdefault("cgpdf-handles", {})
    if id(value) not in known:
        cell = R.m.alloc_data(16)
        known[id(value)] = cell
        R.state[("pdf-value", cell)] = value              # (which also keeps its id its own)
    return known[id(value)]


def _value(R: Runtime, ref: int):
    return R.state.get(("pdf-value", ref)) if ref else None


def _kind(v) -> int:
    name = type(v).__name__
    if v is None or name == "NullObject":
        return NULL
    if name == "BooleanObject" or isinstance(v, bool):
        return BOOLEAN
    if name == "NameObject":
        return NAME
    if isinstance(v, (str, bytes)):
        return STRING
    if isinstance(v, int):
        return INTEGER
    if name == "FloatObject" or isinstance(v, float):
        return REAL
    if isinstance(v, list):
        return ARRAY
    if hasattr(v, "get_data"):
        return STREAM
    return DICTIONARY if isinstance(v, dict) else NULL


_WANTED = {"Array": ARRAY, "Boolean": BOOLEAN, "Dictionary": DICTIONARY, "Integer": INTEGER, "Name": NAME, "Number": REAL,
           "Object": 0, "Stream": STREAM, "String": STRING, "Null": NULL}


def _hand_out(L, v, wanted: int, out: int) -> bool:
    """Write a value where the program wants it, if it is of the wanted type."""
    R = _R(L)
    v = v.get_object() if hasattr(v, "get_object") else v
    kind = _kind(v)
    if wanted and kind != wanted and not (wanted == REAL and kind == INTEGER):
        return False
    if not out:
        return True
    if wanted == BOOLEAN:
        L.m.write(out, bytes([int(bool(getattr(v, "value", v)))]))
    elif wanted == REAL:
        L.m.write(out, struct.pack("<d", float(v)))
    else:
        L.m.put_u64(out, int(v) if wanted == INTEGER else _name(R, str(v)[1:]) if wanted == NAME else handle(R, v))
    return True


def _name(R: Runtime, text: str) -> int:
    cells = R.data_cells.setdefault("cgpdf-names", {})
    if text not in cells:
        raw = text.encode() + b"\0"
        cells[text] = R.m.alloc_data(len(raw))
        R.m.write(cells[text], raw)
    return cells[text]


@libc(*[f"CGPDFDictionaryGet{k}" for k in _WANTED if k != "Null"])
def _dictionary_get(L):
    d, key, out = _value(_R(L), L.arg(0)), "/" + L.m.cstr(L.arg(1)).decode("utf-8", "replace"), L.arg(2)
    L.ret(int(isinstance(d, dict) and key in d and _hand_out(L, d[key], _WANTED[L.stub_kind[len("CGPDFDictionaryGet"):]], out)))


@libc(*[f"CGPDFArrayGet{k}" for k in _WANTED])
def _array_get(L):
    a, i, out = _value(_R(L), L.arg(0)), L.arg(1), L.arg(2)
    L.ret(int(isinstance(a, list) and i < len(a) and _hand_out(L, a[i], _WANTED[L.stub_kind[len("CGPDFArrayGet"):]], out)))


@libc("CGPDFArrayGetCount", "CGPDFDictionaryGetCount")
def _count(L):
    v = _value(_R(L), L.arg(0))
    L.ret(len(v) if isinstance(v, (list, dict)) else 0)


@libc("CGPDFDictionaryApplyFunction")
def _apply(L):
    R, d, fn, info = _R(L), _value(_R(L), L.arg(0)), L.arg(1), L.arg(2)
    for k, v in list(d.items()) if isinstance(d, dict) else []:
        L.m.call(fn, _name(R, str(k)[1:]), handle(R, v), info)
    L.ret(0)


@libc("CGPDFDictionaryApplyBlock")
def _apply_block(L):
    R, d, block, info = _R(L), _value(_R(L), L.arg(0)), L.arg(1), L.arg(2)
    for k, v in list(d.items()) if isinstance(d, dict) else []:
        if not call_block(R, block, _name(R, str(k)[1:]), handle(R, v), info) & 0xFF:
            break
    L.ret(0)


@libc("CGPDFObjectGetType")
def _object_type(L):
    L.ret(_kind(_value(_R(L), L.arg(0))))


@libc("CGPDFObjectGetValue")
def _object_value(L):
    L.ret(int(_hand_out(L, _value(_R(L), L.arg(0)), L.arg(1) & 0xFFFFFFFF, L.arg(2))))


def _raw(v) -> bytes:
    if isinstance(v, bytes):
        return bytes(v)
    original = getattr(v, "original_bytes", None)
    return original if isinstance(original, bytes) else str(v or "").encode("latin-1", "replace")


@libc("CGPDFStringGetLength")
def _string_length(L):
    L.ret(len(_raw(_value(_R(L), L.arg(0)))))


@libc("CGPDFStringGetBytePtr")
def _string_bytes(L):
    R, ref = _R(L), L.arg(0)
    if ("pdf-bytes", ref) not in R.state:
        raw = _raw(_value(R, ref)) + b"\0"
        R.state[("pdf-bytes", ref)] = cell = R.m.alloc_data(len(raw))
        R.m.write(cell, raw)
    L.ret(R.state[("pdf-bytes", ref)])


@libc("CGPDFStringCopyTextString")
def _string_text(L):
    from .foundation import new_string

    R, v = _R(L), _value(_R(L), L.arg(0))
    L.ret(new_string(R, v.decode("latin-1") if isinstance(v, bytes) else str(v or "")))


@libc("CGPDFStringCopyDate")
def _string_date(L):
    from .pdfkit import _pdf_date

    v = _value(_R(L), L.arg(0))
    L.ret(_pdf_date(_R(L), v.decode("latin-1") if isinstance(v, bytes) else str(v or "")))


@libc("CGPDFStreamGetDictionary")
def _stream_dictionary(L):
    L.ret(L.arg(0))


@libc("CGPDFStreamCopyData")
def _stream_data(L):
    from .foundation_extras import new_data

    v, out = _value(_R(L), L.arg(0)), L.arg(1)
    if out:
        L.m.write(out, struct.pack("<I", 0))
    try:
        L.ret(new_data(_R(L), v.get_data()))
    except Exception as e:  # noqa: BLE001 - a damaged stream, or a filter pypdf lacks
        sys.stderr.write(f"[pdf] a stream cannot be read: {e}\n")
        L.ret(0)


# ======================================================================= documents

def _open(L, raw: bytes) -> None:
    from .pdfkit import open_document

    R = _R(L)
    obj = R.alloc(R.host("PDFDocument"))
    L.ret(document_for(R, obj) if raw and open_document(R, obj, raw, 0) else 0)


@libc("CGPDFDocumentCreateWithProvider")
def _create_provider(L):
    from .coregraphics_image import _provider_bytes

    _open(L, _provider_bytes(_R(L), L.arg(0)) or b"")


@libc("CGPDFDocumentCreateWithURL")
def _create_url(L):
    from .foundation_extras import data_bytes

    R, url = _R(L), L.arg(0)
    data = R.send(R.host("NSData").addr, "dataWithContentsOfURL:", url) if url else 0
    _open(L, data_bytes(R, data) if data else b"")


@libc("CGPDFDocumentRetain", "CGPDFPageRetain")
def _retain(L):
    L.ret(L.arg(0))


@libc("CGPDFDocumentRelease", "CGPDFPageRelease")
def _release(L):
    L.ret(0)


@libc("CGPDFDocumentGetNumberOfPages")
def _pages(L):
    R = _R(L)
    obj = R.state.get(("pdf-of", L.arg(0)), 0)
    L.ret(R.send(obj, "pageCount") if obj else 0)


@libc("CGPDFDocumentGetPage")
def _get_page(L):
    R, n = _R(L), L.arg(1)
    obj = R.state.get(("pdf-of", L.arg(0)), 0)
    found = R.send(obj, "pageAtIndex:", n - 1) if obj and n else 0         # (they count from 1)
    L.ret(page_for(R, found) if found else 0)


@libc("CGPDFDocumentGetCatalog", "CGPDFDocumentGetInfo", "CGPDFDocumentGetID")
def _catalog(L):
    d = _doc(_R(L), L.arg(0))
    key = {"CGPDFDocumentGetCatalog": "/Root", "CGPDFDocumentGetInfo": "/Info"}.get(L.stub_kind, "/ID")
    held = d.reader.trailer.get(key) if d is not None and d.reader is not None else None
    L.ret(handle(_R(L), held) if held is not None else 0)


@libc("CGPDFDocumentIsEncrypted", "CGPDFDocumentIsUnlocked", "CGPDFDocumentAllowsCopying", "CGPDFDocumentAllowsPrinting")
def _flags(L):
    d = _doc(_R(L), L.arg(0))
    L.ret(int(d is not None and (d.encrypted if L.stub_kind.endswith("Encrypted") else not d.locked)))


@libc("CGPDFDocumentUnlockWithPassword")
def _unlock(L):
    d = _doc(_R(L), L.arg(0))
    L.ret(int(d is not None and d.open(L.m.cstr(L.arg(1)).decode("utf-8", "replace")) and not d.locked))


@libc("CGPDFDocumentGetVersion")
def _version(L):
    d = _doc(_R(L), L.arg(0))
    v = (d.pdf.get_version() if d is not None and d.pdf is not None else None) or 14
    for at, n in ((L.arg(1), v // 10), (L.arg(2), v % 10)):
        if at:
            L.m.write(at, struct.pack("<i", n))
    L.ret(0)


# ======================================================================= pages

@libc("CGPDFPageGetDocument")
def _page_document(L):
    p = _page(_R(L), L.arg(0))
    L.ret(document_for(_R(L), p.doc) if p is not None and p.doc else 0)


@libc("CGPDFPageGetPageNumber")
def _page_number(L):
    p = _page(_R(L), L.arg(0))
    L.ret(p.number + 1 if p is not None else 0)


@libc("CGPDFPageGetRotationAngle")
def _page_rotation(L):
    p = _page(_R(L), L.arg(0))
    L.ret(p.rotation if p is not None else 0)


@libc("CGPDFPageGetBoxRect")
def _page_box(L):
    p = _page(_R(L), L.arg(0))
    _R(L).ret_d(*(p.box(L.arg(1) & 0xFFFFFFFF) if p is not None else (0.0,) * 4))


@libc("CGPDFPageGetDictionary")
def _page_dictionary(L):
    from .pdfkit import doc

    R, p = _R(L), _page(_R(L), L.arg(0))
    d = doc(R, p.doc) if p is not None and p.doc else None
    L.ret(handle(R, d.reader.pages[p.number]) if d is not None and d.reader is not None else 0)


@libc("CGPDFPageGetDrawingTransform")
def _page_transform(L):
    # (page, box, rect in d0-d3, rotate, preserveAspectRatio) -> CGAffineTransform through x8
    R, p = _R(L), _page(_R(L), L.arg(0))
    which, rotate, keep = L.arg(1) & 0xFFFFFFFF, L.arg(2) & 0xFFFFFFFF, L.arg(3) & 0xFF
    x, y, w, h = (R.d(i) for i in range(4))
    before, p.rotation = p.rotation, (p.rotation + rotate) % 360
    m, (pw, ph) = p.matrix(which), p.turned_size(which)
    p.rotation = before
    kx, ky = (min(w / pw, 1.0), min(h / ph, 1.0)) if pw and ph else (1.0, 1.0)          # (it never enlarges)
    if keep:
        kx = ky = min(kx, ky)
    m = concat(m, (kx, 0.0, 0.0, ky, x + (w - pw * kx) / 2, y + (h - ph * ky) / 2))
    R.m.write(R.x(8), struct.pack("<6d", *m))


@libc("CGContextDrawPDFPage")
def _draw_page(L):
    """In the page's own space, whatever its rotation."""
    from .pdfkit import CROP, draw_page

    R, c = _R(L), cg._ctx(_R(L), L.arg(0))
    obj = R.state.get(("pdf-of", L.arg(1)), 0)
    if c is None or not obj:
        return L.ret(0)
    p = _page(R, L.arg(1))
    before, p.rotation = p.rotation, 0
    if p.pdf is not None:
        p.pdf.set_rotation(0)
    c.save()
    x, y, _w, _h = p.box(CROP)
    c.gs.ctm = concat((1.0, 0.0, 0.0, 1.0, x, y), c.gs.ctm)
    try:
        draw_page(R, obj, CROP, c)
    finally:
        c.restore()
        p.rotation = before
        if p.pdf is not None:
            p.pdf.set_rotation(before)
    L.ret(0)

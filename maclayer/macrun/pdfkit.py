"""PDFKit's documents: PDFDocument, PDFPage, PDFSelection, PDFOutline, PDFDestination, the actions, and finding
text. Pages are rendered and their text is read by PDFium (pypdfium2); what the file says about links, notes and
named places is read by pypdf. Both are optional: without them a document does not open.

Points of a page are in its own space (the file's: y up, before the page's rotation); drawing with a box puts
the box, turned as the page is, at the origin."""

from __future__ import annotations

import atexit
import re
import sys
from typing import Dict, List, Optional, Tuple

from . import appkit
from .foundation import new_array, new_notification, new_number, new_string, post_notification, py_str
from .foundation_collections import _items, new_dictionary
from .graphics import concat
from .objc import KNOWN_STRING_CONSTANTS, Runtime, classmethod_, host_class, method

MEDIA, CROP, BLEED, TRIM, ART = range(5)                  # PDFDisplayBox
GRANULARITY_CHARACTER, GRANULARITY_WORD, GRANULARITY_LINE = range(3)
UNSPECIFIED = 3.4028234663852886e38                       # kPDFDestinationUnspecifiedValue
NOT_FOUND = 0x7FFFFFFFFFFFFFFF
NAMED_ACTIONS = {"NextPage": 1, "PrevPage": 2, "FirstPage": 3, "LastPage": 4, "GoBack": 5, "GoForward": 6, "GoToPage": 7,
                 "Find": 8, "Print": 9, "ZoomIn": 10, "ZoomOut": 11}
SELECTED = (0.55, 0.74, 1.0, 0.45)

for _name, _super in (("PDFDocument", "NSObject"), ("PDFPage", "NSObject"), ("PDFSelection", "NSObject"),
                      ("PDFOutline", "NSObject"), ("PDFDestination", "NSObject"), ("PDFAction", "NSObject"),
                      ("PDFActionGoTo", "PDFAction"), ("PDFActionURL", "PDFAction"), ("PDFActionNamed", "PDFAction"),
                      ("PDFActionRemoteGoTo", "PDFAction"), ("PDFActionResetForm", "PDFAction")):
    host_class(_name, _super)

for _n in ("Title", "Author", "Subject", "Creator", "Producer", "CreationDate", "Keywords"):
    KNOWN_STRING_CONSTANTS[f"_PDFDocument{_n}Attribute"] = _n
KNOWN_STRING_CONSTANTS["_PDFDocumentModificationDateAttribute"] = "ModDate"


# ======================================================================= documents

_OPEN: List["Doc"] = []


def _close_all() -> None:
    """At the end, before PDFium complains that they are open."""
    for d in _OPEN:
        try:
            d.pdf.close()
        except Exception:  # noqa: BLE001 - closed already
            pass
    _OPEN.clear()


class Doc:
    def __init__(self, raw: bytes, url: int = 0):
        self.raw, self.url = raw, url
        self.pdf = None                                   # PDFium's document; None: locked
        self.locked = self.encrypted = False
        self.password: Optional[str] = None
        self.pages: List[int] = []
        self.delegate = 0
        self.root: Optional[int] = None
        self.attributes = 0
        self.finding = 0                                  # which search is under way
        self.changed = False
        self._reader = None

    def open(self, password: Optional[str] = None) -> bool:
        import pypdfium2 as pdfium

        try:
            self.pdf = pdfium.PdfDocument(self.raw, password=password)
        except pdfium.PdfiumError as e:
            if "assword" in str(e):
                self.locked = self.encrypted = True
                return True
            return False
        self.locked, self.password = False, password
        _OPEN.append(self)
        if len(_OPEN) == 1:
            atexit.register(_close_all)
        return True

    @property
    def reader(self):
        """The file's own structure (pypdf), or None."""
        if self._reader is None:
            try:
                import io

                import pypdf

                self._reader = pypdf.PdfReader(io.BytesIO(self.raw), strict=False)
                if self._reader.is_encrypted:
                    self._reader.decrypt(self.password or "")
            except Exception as e:  # noqa: BLE001 - not installed, or a file it cannot follow
                sys.stderr.write(f"[pdf] cannot read the document's structure: {e}\n")
                self._reader = False
        return self._reader or None


class Page:
    def __init__(self, doc: int, pdf):
        self.doc, self.pdf = doc, pdf                     # PDFium's page; None: an empty one
        self.rotation = 0
        self.boxes: Dict[int, tuple] = {}
        self.annotations: Optional[List[int]] = None
        self.shows_annotations = True
        self.text_: Optional[Text] = None
        self.label = ""
        self.number = 0                                   # among PDFium's pages
        self.pictures: Dict[tuple, bytes] = {}

    def box(self, which: int):
        if which in self.boxes:
            return self.boxes[which]
        if self.pdf is None:
            return self.boxes.get(MEDIA, (0.0, 0.0, 612.0, 792.0))
        get = {CROP: self.pdf.get_cropbox, BLEED: self.pdf.get_bleedbox, TRIM: self.pdf.get_trimbox,
               ART: self.pdf.get_artbox}.get(which, self.pdf.get_mediabox)
        x0, y0, x1, y1 = get() or (0.0, 0.0, 612.0, 792.0)
        return (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))

    @property
    def text(self) -> "Text":
        if self.text_ is None:
            self.text_ = Text(self.pdf)
        return self.text_

    def matrix(self, which: int):
        """From the page's space to its box, turned, at the origin."""
        x, y, w, h = self.box(which)
        return {0: (1, 0, 0, 1, -x, -y), 90: (0, -1, 1, 0, -y, w + x), 180: (-1, 0, 0, -1, w + x, h + y),
                270: (0, 1, -1, 0, h + y, -x)}[self.rotation]

    def turned_size(self, which: int) -> Tuple[float, float]:
        _x, _y, w, h = self.box(which)
        return (h, w) if self.rotation in (90, 270) else (w, h)

    def picture(self, which: int, width: int, height: int, annotations: bool, white: bool) -> bytes:
        """The page as pixels (RGBA) of a size."""
        key = (which, width, height, annotations, white, self.rotation)
        if key in self.pictures:
            return self.pictures[key]
        from PIL import Image

        fill = (255, 255, 255, 255) if white else (0, 0, 0, 0)
        if self.pdf is None:
            return bytes(fill) * (width * height)
        box, crop = self.box(which), self.box(CROP)
        w, h = self.turned_size(which)
        if box != crop:                                   # PDFium draws the crop box
            self.pdf.set_cropbox(box[0], box[1], box[0] + box[2], box[1] + box[3])
        try:
            im = self.pdf.render(scale=max(width / w, height / h), fill_color=fill, rev_byteorder=True,
                                 draw_annots=annotations, maybe_alpha=not white).to_pil().convert("RGBA")
        finally:
            if box != crop:
                self.pdf.set_cropbox(crop[0], crop[1], crop[0] + crop[2], crop[1] + crop[3])
        if im.size != (width, height):
            im = im.resize((width, height), Image.BILINEAR) if abs(im.width - width) > 1 or abs(im.height - height) > 1 \
                else im.crop((0, 0, width, height))
        data = im.tobytes()
        if width * height <= 8_000_000:
            while len(self.pictures) > 2:
                self.pictures.pop(next(iter(self.pictures)))
            self.pictures[key] = data
        return data


class Text:
    """A page's characters, line ends as one newline, and where each stands."""

    def __init__(self, pdf):
        import pypdfium2.raw as c

        self.tp = pdf.get_textpage() if pdf is not None else None
        self.at: List[int] = []                           # each character's number at PDFium
        chars: List[str] = []
        for i in range(self.tp.count_chars() if self.tp else 0):
            u = c.FPDFText_GetUnicode(self.tp, i)
            if u in (0, 13, 0xFFFE, 0xFFFF):
                continue
            ch = chr(u) if u < 0x10FFFF else "\ufffd"
            for unit in (ch if u < 0x10000 else ("\ud800", "\udc00")):      # an NSString counts UTF-16 units
                chars.append(unit)
                self.at.append(i)
        self.string = "".join(chars)
        self.boxes: Dict[int, tuple] = {}

    def box(self, i: int):
        """(x, y, w, h) of a character, or None."""
        if not 0 <= i < len(self.at):
            return None
        if i not in self.boxes:
            x0, y0, x1, y1 = self.tp.get_charbox(self.at[i], loose=True)
            self.boxes[i] = (x0, min(y0, y1), x1 - x0, abs(y1 - y0))
        return self.boxes[i]

    def index(self, x: float, y: float, reach: float = 8.0) -> int:
        """The character at a point, or near it; -1: none."""
        if self.tp is None:
            return -1
        i = self.tp.get_index(x, y, reach, reach)
        if i is None:
            return -1
        import bisect

        n = bisect.bisect_left(self.at, i)
        return n if n < len(self.at) else -1

    def nearest(self, x: float, y: float) -> int:
        """The place in the text closest to a point (0...its length)."""
        i = self.index(x, y, 12.0)
        if i >= 0:
            b = self.box(i)
            return i + (1 if b and x > b[0] + b[2] / 2 else 0)
        best, found = 1e18, 0
        for a, z in self.lines():
            b = self.bounds(a, z)
            if b is None:
                continue
            dy = max(b[1] - y, 0.0, y - b[1] - b[3])
            dx = max(b[0] - x, 0.0, x - b[0] - b[2])
            if dy * 8 + dx < best:
                best, found = dy * 8 + dx, (a if x < b[0] else z if x > b[0] + b[2] else min(
                    range(a, z), key=lambda n: abs((self.box(n) or (1e9, 0, 0, 0))[0] - x)))
        return found

    def lines(self) -> List[Tuple[int, int]]:
        out, start = [], 0
        for m in re.finditer("\n", self.string):
            out.append((start, m.start()))
            start = m.end()
        out.append((start, len(self.string)))
        return [(a, z) for a, z in out if z > a]

    def split(self, a: int, z: int) -> List[Tuple[int, int]]:
        """A range line by line."""
        return [(max(a, s), min(z, e)) for s, e in self.lines() if s < z and e > a]

    def bounds(self, a: int, z: int):
        boxes = [b for b in (self.box(i) for i in range(a, z) if not self.string[i].isspace()) if b and b[2] > 0 and b[3] > 0]
        if not boxes:
            return None
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        return (x0, y0, max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0)

    def word(self, i: int) -> Tuple[int, int]:
        if not 0 <= i < len(self.string) or self.string[i].isspace():
            return i, i
        same = (lambda ch: ch.isalnum() or ch in "_'’") if self.string[i].isalnum() else (lambda ch: ch == self.string[i])
        a = z = i
        while a > 0 and same(self.string[a - 1]):
            a -= 1
        while z < len(self.string) and same(self.string[z]):
            z += 1
        return a, z


def doc(R: Runtime, obj: int) -> Optional[Doc]:
    d = R.state.get(("pdf", obj))
    return d if isinstance(d, Doc) else None


def page(R: Runtime, obj: int) -> Page:
    p = R.state.get(("pdf", obj))
    if not isinstance(p, Page):                           # one the program made: empty
        p = R.state[("pdf", obj)] = Page(0, None)
    return p


def _page_class(R: Runtime, obj: int) -> int:
    d = doc(R, obj)
    if d.delegate and R.responds(d.delegate, "classForPage"):
        cls = R.send(d.delegate, "classForPage")
        if cls:
            return cls
    return R.send(obj, "pageClass") or R.host("PDFPage").addr


def make_pages(R: Runtime, obj: int) -> None:
    """The document's page objects; each is loaded when first used."""
    d = doc(R, obj)
    if d.pages or d.pdf is None:
        return
    cls = _page_class(R, obj)
    for i in range(len(d.pdf)):
        p = R.alloc(R.by_addr[cls])
        st = R.state[("pdf", p)] = Page(obj, d.pdf[i])
        st.rotation, st.number = st.pdf.get_rotation() % 360, i
        st.label = d.pdf.get_page_label(i) or str(i + 1)
        d.pages.append(p)


def open_document(R: Runtime, obj: int, raw: bytes, url: int) -> bool:
    try:
        __import__("pypdfium2")
    except ImportError:
        sys.stderr.write("[pdf] opening PDF files needs the pypdfium2 package (pip install pypdfium2)\n")
        return False
    d = Doc(raw, url)
    if not d.open():
        return False
    R.state[("pdf", obj)] = d
    return True


@method("PDFDocument", "initWithURL:")
def _init_url(R, obj, sel):
    from .foundation_extras import data_bytes

    url = R.x(2)
    data = R.send(R.host("NSData").addr, "dataWithContentsOfURL:", url) if url else 0
    R.ret(obj if data and open_document(R, obj, data_bytes(R, data), url) else 0)


@method("PDFDocument", "initWithData:")
def _init_data(R, obj, sel):
    from .foundation_extras import data_bytes

    R.ret(obj if R.x(2) and open_document(R, obj, data_bytes(R, R.x(2)), 0) else 0)


@method("PDFDocument", "init")
def _init_empty(R, obj, sel):
    d = R.state[("pdf", obj)] = Doc(b"")
    d.changed = True
    R.ret(obj)


@method("PDFDocument", "pageClass")
def _doc_page_class(R, obj, sel):
    R.ret(R.host("PDFPage").addr)


@method("PDFDocument", "classForAnnotationClass:", "classForAnnotationType:")
def _doc_annotation_class(R, obj, sel):
    R.ret(R.x(2) if sel.endswith("Class:") else R.host("PDFAnnotation").addr)


@method("PDFDocument", "documentURL", "delegate", "isEncrypted", "isLocked", "majorVersion", "minorVersion", "isFinding",
        "allowsPrinting", "allowsCopying", "allowsCommenting", "allowsDocumentChanges", "allowsDocumentAssembly",
        "allowsContentAccessibility", "allowsFormFieldEntry", "permissionsStatus", "accessPermissions")
def _doc_facts(R, obj, sel):
    d = doc(R, obj)
    if sel in ("majorVersion", "minorVersion"):
        v = (d.pdf.get_version() if d.pdf is not None else None) or 14
        return R.ret(v // 10 if sel == "majorVersion" else v % 10)
    R.ret(int({"documentURL": d.url, "delegate": d.delegate, "isEncrypted": d.encrypted, "isLocked": d.locked,
               "isFinding": bool(d.finding > 0), "permissionsStatus": 0 if d.locked else 1 if d.encrypted else 2,
               "accessPermissions": 0xFF}.get(sel, not d.locked)))


@method("PDFDocument", "setDelegate:")
def _doc_set_delegate(R, obj, sel):
    doc(R, obj).delegate = R.x(2)


@method("PDFDocument", "unlockWithPassword:")
def _unlock(R, obj, sel):
    d = doc(R, obj)
    was = d.locked
    ok = d.open(py_str(R, R.x(2)) if R.x(2) else "") and not d.locked
    if ok and was:
        d._reader = None
        note = new_notification(R, "PDFDocumentDidUnlockNotification", obj)
        if d.delegate and R.responds(d.delegate, "documentDidUnlock:"):
            R.send(d.delegate, "documentDidUnlock:", note)
        post_notification(R, "PDFDocumentDidUnlockNotification", obj)
    R.ret(int(ok))


def _pdf_date(R: Runtime, text: str) -> int:
    from .foundation_time import new_date

    m = re.match(r"D?:?(\d{4})(\d\d)?(\d\d)?(\d\d)?(\d\d)?(\d\d)?\s*([-+Z])?(\d\d)?'?(\d\d)?", text or "")
    if not m:
        return 0
    import datetime as dt

    y, mo, day, h, mi, s = (int(g) if g else n for g, n in zip(m.groups()[:6], (0, 1, 1, 0, 0, 0)))
    shift = dt.timedelta(hours=int(m.group(8) or 0), minutes=int(m.group(9) or 0)) * (-1 if m.group(7) == "-" else 1)
    try:
        return new_date(R, (dt.datetime(y, mo, day, h, mi, min(s, 59), tzinfo=dt.timezone.utc) - shift).timestamp())
    except (ValueError, OverflowError):
        return 0


@method("PDFDocument", "documentAttributes")
def _attributes(R, obj, sel):
    d = doc(R, obj)
    if not d.attributes:
        meta = d.pdf.get_metadata_dict(skip_empty=True) if d.pdf is not None else {}
        pairs = []
        for key, value in meta.items():
            if key.endswith("Date"):
                value = _pdf_date(R, value)
            elif key == "Keywords":
                value = new_array(R, [new_string(R, w.strip()) for w in re.split(r"[;,]", value) if w.strip()])
            else:
                value = new_string(R, value)
            if value:
                pairs.append((new_string(R, key), value))
        d.attributes = new_dictionary(R, pairs)
    R.ret(d.attributes)


@method("PDFDocument", "setDocumentAttributes:")
def _set_attributes(R, obj, sel):
    doc(R, obj).attributes, doc(R, obj).changed = R.x(2), True


@method("PDFDocument", "pageCount")
def _page_count(R, obj, sel):
    make_pages(R, obj)
    R.ret(len(doc(R, obj).pages))


@method("PDFDocument", "pageAtIndex:")
def _page_at(R, obj, sel):
    make_pages(R, obj)
    pages = doc(R, obj).pages
    R.ret(pages[R.x(2)] if R.x(2) < len(pages) else 0)


@method("PDFDocument", "indexForPage:")
def _index_for(R, obj, sel):
    make_pages(R, obj)
    pages = doc(R, obj).pages
    R.ret(pages.index(R.x(2)) if R.x(2) in pages else NOT_FOUND)


@method("PDFDocument", "insertPage:atIndex:", "removePageAtIndex:", "exchangePageAtIndex:withPageAtIndex:")
def _edit_pages(R, obj, sel):
    make_pages(R, obj)
    d = doc(R, obj)
    d.changed = True
    if sel.startswith("insert"):
        page(R, R.x(2)).doc = obj
        d.pages.insert(min(R.x(3), len(d.pages)), R.x(2))
    elif sel.startswith("remove"):
        if R.x(2) < len(d.pages):
            page(R, d.pages.pop(R.x(2))).doc = 0
    elif max(R.x(2), R.x(3)) < len(d.pages):
        i, j = R.x(2), R.x(3)
        d.pages[i], d.pages[j] = d.pages[j], d.pages[i]


@method("PDFDocument", "string")
def _doc_string(R, obj, sel):
    make_pages(R, obj)
    R.ret(new_string(R, "\n".join(page(R, p).text.string for p in doc(R, obj).pages)))


@method("PDFDocument", "documentRef")
def _document_ref(R, obj, sel):
    from .cgpdf import document_for

    R.ret(document_for(R, obj))


# ======================================================================= saving

def _written(R: Runtime, obj: int) -> bytes:
    d = doc(R, obj)
    if d.raw and not d.changed and not any(page(R, p).annotations and any(
            R.state[("pdf", a)].own for a in page(R, p).annotations) for p in d.pages):
        return d.raw
    import io

    import pypdfium2 as pdfium

    from .pdfannotation import write_annotations

    out = pdfium.PdfDocument.new()
    for p in d.pages:
        st = page(R, p)
        if st.pdf is None:
            out.new_page(*st.box(MEDIA)[2:])
        else:
            out.import_pages(st.pdf.pdf, [st.number])
            out[len(out) - 1].set_rotation(st.rotation)
    buf = io.BytesIO()
    out.save(buf)
    return write_annotations(R, buf.getvalue(), [page(R, p) for p in d.pages])


@method("PDFDocument", "dataRepresentation", "dataRepresentationWithOptions:")
def _data(R, obj, sel):
    from .foundation_extras import new_data

    make_pages(R, obj)
    R.ret(new_data(R, _written(R, obj)))


@method("PDFDocument", "writeToURL:", "writeToFile:", "writeToURL:withOptions:", "writeToFile:withOptions:")
def _write(R, obj, sel):
    data = R.send(obj, "dataRepresentation")
    R.ret(R.send(data, "writeToURL:atomically:" if "URL" in sel else "writeToFile:atomically:", R.x(2), 1) & 0xFF)


# ======================================================================= pages

@method("PDFPage", "document")
def _p_document(R, obj, sel):
    R.ret(page(R, obj).doc)


@method("PDFPage", "init")
def _p_init(R, obj, sel):
    page(R, obj)
    R.ret(obj)


@method("PDFPage", "copy", "copyWithZone:")
def _p_copy(R, obj, sel):
    new, st = R.alloc(R.class_of(obj)), page(R, obj)
    p = R.state[("pdf", new)] = Page(0, st.pdf)
    p.rotation, p.boxes, p.label, p.number = st.rotation, dict(st.boxes), st.label, st.number
    R.ret(new)


@method("PDFPage", "label")
def _p_label(R, obj, sel):
    R.ret(new_string(R, page(R, obj).label))


@method("PDFPage", "boundsForBox:")
def _p_bounds(R, obj, sel):
    R.ret_d(*page(R, obj).box(R.x(2)))


@method("PDFPage", "setBounds:forBox:")
def _p_set_bounds(R, obj, sel):
    page(R, obj).boxes[R.x(2)] = tuple(R.d(i) for i in range(4))
    page(R, obj).pictures.clear()


@method("PDFPage", "rotation")
def _p_rotation(R, obj, sel):
    R.ret(page(R, obj).rotation)


@method("PDFPage", "setRotation:")
def _p_set_rotation(R, obj, sel):
    p, angle = page(R, obj), R.x(2)
    p.rotation = (angle - (1 << 64) if angle >> 63 else angle) // 90 * 90 % 360
    if p.pdf is not None:
        p.pdf.set_rotation(p.rotation)
    if doc(R, p.doc):
        doc(R, p.doc).changed = True


@method("PDFPage", "displaysAnnotations")
def _p_shows(R, obj, sel):
    R.ret(int(page(R, obj).shows_annotations))


@method("PDFPage", "setDisplaysAnnotations:")
def _p_set_shows(R, obj, sel):
    page(R, obj).shows_annotations = bool(R.x(2) & 0xFF)


@method("PDFPage", "string")
def _p_string(R, obj, sel):
    R.ret(new_string(R, page(R, obj).text.string))


@method("PDFPage", "attributedString")
def _p_attributed(R, obj, sel):
    p = page(R, obj)
    R.ret(attributed(R, [(obj, 0, len(p.text.string))]))


@method("PDFPage", "numberOfCharacters")
def _p_count(R, obj, sel):
    R.ret(len(page(R, obj).text.string))


@method("PDFPage", "characterBoundsAtIndex:")
def _p_char(R, obj, sel):
    R.ret_d(*(page(R, obj).text.box(R.x(2)) or (0.0, 0.0, 0.0, 0.0)))


@method("PDFPage", "characterIndexAtPoint:")
def _p_char_at(R, obj, sel):
    R.ret(page(R, obj).text.index(R.d(0), R.d(1)) & 0xFFFFFFFFFFFFFFFF)


@method("PDFPage", "transformForBox:")
def _p_transform(R, obj, sel):
    import struct

    R.m.write(R.x(8), struct.pack("<6d", *page(R, obj).matrix(R.x(2))))


@method("PDFPage", "transformContextForBox:", "transformContext:forBox:")
def _p_transform_context(R, obj, sel):
    from . import coregraphics as cg

    c = cg._ctx(R, R.x(2)) if sel.startswith("transformContext:") else appkit.app_state(R).drawing.ctx
    which = R.x(3) if sel.startswith("transformContext:") else R.x(2)
    if c is not None:
        c.gs.ctm = concat(page(R, obj).matrix(which), c.gs.ctm)


def draw_page(R: Runtime, obj: int, which: int, c, white: bool = False) -> None:
    """The page's box, turned, with its lower left corner at the origin of a context."""
    p = page(R, obj)
    if c is None or c.painter is None:
        return
    w, h = p.turned_size(which)
    a, b, cc, d, _tx, _ty = c.full()
    width, height = max(1, round(w * (a * a + b * b) ** 0.5)), max(1, round(h * (cc * cc + d * d) ** 0.5))
    if width * height > 40_000_000:
        k = (40_000_000 / (width * height)) ** 0.5
        width, height = int(width * k), int(height * k)
    c.image((0.0, 0.0, w, h), width, height, p.picture(which, width, height, p.shows_annotations, white))
    if p.shows_annotations and p.annotations:
        from .pdfannotation import draw_own

        c.save()
        c.gs.ctm = concat(p.matrix(which), c.gs.ctm)
        for a_ in p.annotations:
            draw_own(R, a_, c, which)
        c.restore()


@method("PDFPage", "drawWithBox:", "drawWithBox:toContext:")
def _p_draw(R, obj, sel):
    from . import coregraphics as cg

    draw_page(R, obj, R.x(2), cg._ctx(R, R.x(3)) if sel.endswith("Context:") else appkit.app_state(R).drawing.ctx,
              bool(R.data_cells.get("pdf-on-white")))


@method("PDFPage", "thumbnailOfSize:forBox:")
def _p_thumbnail(R, obj, sel):
    from .appkit_extras import ImageState, _new_image

    p, which = page(R, obj), R.x(2)
    w, h = p.turned_size(which)
    k = min(R.d(0) / w, R.d(1) / h)
    size = max(1, round(w * k * 2)), max(1, round(h * k * 2))
    st = ImageState("", (w * k, h * k))
    st.rgba, st.loaded = (*size, p.picture(which, *size, True, True)), True
    R.ret(_new_image(R, st))


@method("PDFPage", "dataRepresentation")
def _p_data(R, obj, sel):
    import io

    import pypdfium2 as pdfium

    from .foundation_extras import new_data

    p, out, buf = page(R, obj), pdfium.PdfDocument.new(), io.BytesIO()
    if p.pdf is None:
        out.new_page(*p.box(MEDIA)[2:])
    else:
        out.import_pages(p.pdf.pdf, [p.number])
    out.save(buf)
    R.ret(new_data(R, buf.getvalue()))


@method("PDFPage", "pageRef")
def _p_ref(R, obj, sel):
    from .cgpdf import page_for

    R.ret(page_for(R, obj))


# ======================================================================= selections

class Selection:
    def __init__(self, document: int = 0, parts=()):
        self.doc = document
        self.parts: List[Tuple[int, int, int]] = [p for p in parts if p[2] > p[1]]     # (page, start, end)
        self.color = 0


def selection(R: Runtime, obj: int) -> Selection:
    s = R.state.get(("pdf", obj)) if obj else None
    if not isinstance(s, Selection):
        s = Selection()
        if obj:
            R.state[("pdf", obj)] = s
    return s


def new_selection(R: Runtime, document: int, parts) -> int:
    obj = R.alloc(R.host("PDFSelection"))
    R.state[("pdf", obj)] = Selection(document, parts)
    return obj


def _maybe(R: Runtime, document: int, parts) -> int:
    parts = [p for p in parts if p[2] > p[1]]
    return new_selection(R, document, parts) if parts else 0


@method("PDFSelection", "initWithDocument:")
def _s_init(R, obj, sel):
    selection(R, obj).doc = R.x(2)
    R.ret(obj)


@method("PDFSelection", "copy", "copyWithZone:")
def _s_copy(R, obj, sel):
    s = selection(R, obj)
    new = new_selection(R, s.doc, s.parts)
    selection(R, new).color = s.color
    R.ret(new)


@method("PDFSelection", "pages")
def _s_pages(R, obj, sel):
    R.ret(new_array(R, list(dict.fromkeys(p for p, _a, _z in selection(R, obj).parts))))


def selected_text(R: Runtime, parts) -> str:
    return "\n".join(page(R, p).text.string[a:z] for p, a, z in parts)


@method("PDFSelection", "string")
def _s_string(R, obj, sel):
    parts = selection(R, obj).parts
    R.ret(new_string(R, selected_text(R, parts)) if parts else 0)


def attributed(R: Runtime, parts) -> int:
    """Text in the sizes (and weights) the page has it in."""
    import pypdfium2.raw as c

    from .attributed import new_attributed

    out = R.send(R.send(R.host("NSMutableAttributedString").addr, "alloc"), "init")
    for p, a, z in parts:
        t, start, last = page(R, p).text, a, None
        for i in range(a, z + 1):
            size = round(c.FPDFText_GetFontSize(t.tp, t.at[i]) * 2) / 2 if i < z else None
            if size == last and i < z or i < z and t.string[i].isspace():
                continue
            if i > start:
                font = R.send(R.host("NSFont").addr, "systemFontOfSize:", fargs=(last or 12.0,))
                attrs = new_dictionary(R, [(new_string(R, "NSFont"), font)])
                R.send(out, "appendAttributedString:", new_attributed(R, t.string[start:i], attrs))
            start, last = i, size
    return out


@method("PDFSelection", "attributedString")
def _s_attributed(R, obj, sel):
    R.ret(attributed(R, selection(R, obj).parts))


@method("PDFSelection", "color")
def _s_color(R, obj, sel):
    R.ret(selection(R, obj).color)


@method("PDFSelection", "setColor:")
def _s_set_color(R, obj, sel):
    selection(R, obj).color = R.x(2)


@method("PDFSelection", "boundsForPage:")
def _s_bounds(R, obj, sel):
    boxes = [page(R, p).text.bounds(a, z) for p, a, z in selection(R, obj).parts if p == R.x(2)]
    boxes = [b for b in boxes if b]
    if not boxes:
        return R.ret_d(0.0, 0.0, 0.0, 0.0)
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    R.ret_d(x0, y0, max(b[0] + b[2] for b in boxes) - x0, max(b[1] + b[3] for b in boxes) - y0)


@method("PDFSelection", "selectionsByLine")
def _s_lines(R, obj, sel):
    s = selection(R, obj)
    R.ret(new_array(R, [new_selection(R, s.doc, [(p, *part)]) for p, a, z in s.parts
                        for part in page(R, p).text.split(a, z)]))


def _merge(R: Runtime, parts):
    """Ranges in the document's order, those that touch as one."""
    order, out = {}, []
    for p, _a, _z in parts:
        pages = doc(R, page(R, p).doc).pages if doc(R, page(R, p).doc) else []
        order[p] = pages.index(p) if p in pages else 0
    for p, a, z in sorted(parts, key=lambda x: (order[x[0]], x[1])):
        if out and out[-1][0] == p and a <= out[-1][2]:
            out[-1] = (p, out[-1][1], max(z, out[-1][2]))
        else:
            out.append((p, a, z))
    return out


@method("PDFSelection", "addSelection:", "addSelections:")
def _s_add(R, obj, sel):
    s = selection(R, obj)
    more = [R.x(2)] if sel == "addSelection:" else _items(R, R.x(2))
    s.parts = _merge(R, s.parts + [part for m in more for part in selection(R, m).parts])


@method("PDFSelection", "extendSelectionAtEnd:", "extendSelectionAtStart:", "extendSelectionForLineBoundaries")
def _s_extend(R, obj, sel):
    s, n = selection(R, obj), R.x(2)
    if not s.parts:
        return
    if sel.endswith("Boundaries"):
        s.parts = [(p, min([a] + [x for x, _y in page(R, p).text.lines() if x <= a < _y]),
                    max([z] + [y for _x, y in page(R, p).text.lines() if _x < z <= y])) for p, a, z in s.parts]
        return
    n = n - (1 << 64) if n >> 63 else n
    if sel.endswith("End:"):
        p, a, z = s.parts[-1]
        s.parts[-1] = (p, a, max(a, min(len(page(R, p).text.string), z + n)))
    else:
        p, a, z = s.parts[0]
        s.parts[0] = (p, min(z, max(0, a - n)), z)


@method("PDFSelection", "numberOfTextRangesOnPage:")
def _s_range_count(R, obj, sel):
    R.ret(sum(1 for p, _a, _z in selection(R, obj).parts if p == R.x(2)))


@method("PDFSelection", "rangeAtIndex:onPage:")
def _s_range(R, obj, sel):
    mine = [(a, z) for p, a, z in selection(R, obj).parts if p == R.x(3)]
    a, z = mine[R.x(2)] if R.x(2) < len(mine) else (NOT_FOUND, NOT_FOUND)
    R.ret(a)
    R.m.set_x(1, z - a)


def draw_selection(R: Runtime, obj: int, page_obj: int, which: int, c, active: bool = True) -> None:
    from .graphics import PathData

    s, p = selection(R, obj), page(R, page_obj)
    mine = [(a, z) for q, a, z in s.parts if q == page_obj]
    if not mine or c is None or c.painter is None:
        return
    color = R.state.get(s.color, SELECTED) if s.color else SELECTED if active else (0.75, 0.75, 0.75, 0.5)
    c.save()
    c.gs.ctm = concat(p.matrix(which), c.gs.ctm)
    for a, z in mine:
        for line in p.text.split(a, z):
            b = p.text.bounds(*line)
            if b:
                path = PathData()
                path.rect(*b)
                c.fill_path(path.transformed(c.gs.ctm), rgba=tuple(color[:3]) + (min(color[3], 0.5),))
    c.restore()


@method("PDFSelection", "drawForPage:active:", "drawForPage:withBox:active:")
def _s_draw(R, obj, sel):
    boxed = "withBox" in sel
    draw_selection(R, obj, R.x(2), R.x(3) if boxed else CROP, appkit.app_state(R).drawing.ctx,
                   bool(R.x(4 if boxed else 3) & 0xFF))


@method("PDFPage", "selectionForRect:")
def _sel_rect(R, obj, sel):
    x, y, w, h = (R.d(i) for i in range(4))
    t, parts, start = page(R, obj).text, [], None
    for i in range(len(t.string) + 1):
        b = t.box(i) if i < len(t.string) else None
        cx, cy = (b[0] + b[2] / 2, b[1] + b[3] / 2) if b else (0, 0)
        blank = i < len(t.string) and t.string[i].isspace()
        if b and not blank and x <= cx <= x + w and y <= cy <= y + h:
            start = i if start is None else start
            last = i + 1
        elif start is not None and not blank:
            parts.append((obj, start, last))
            start = None
    if start is not None:
        parts.append((obj, start, last))
    R.ret(new_selection(R, page(R, obj).doc, parts))


@method("PDFPage", "selectionForWordAtPoint:", "selectionForLineAtPoint:")
def _sel_word(R, obj, sel):
    t = page(R, obj).text
    i = t.index(R.d(0), R.d(1), 4.0)
    if i < 0:
        return R.ret(0)
    a, z = t.word(i) if "Word" in sel else next(((a, z) for a, z in t.lines() if a <= i < z), (0, 0))
    R.ret(_maybe(R, page(R, obj).doc, [(obj, a, z)]))


@method("PDFPage", "selectionForRange:")
def _sel_range(R, obj, sel):
    n = len(page(R, obj).text.string)
    R.ret(_maybe(R, page(R, obj).doc, [(obj, min(R.x(2), n), min(R.x(2) + R.x(3), n))]))


@method("PDFPage", "selectionFromPoint:toPoint:")
def _sel_points(R, obj, sel):
    t = page(R, obj).text
    a, z = sorted((t.nearest(R.d(0), R.d(1)), t.nearest(R.d(2), R.d(3))))
    R.ret(_maybe(R, page(R, obj).doc, [(obj, a, z)]))


def between(R: Runtime, document: int, one: int, a: int, other: int, z: int):
    """The parts from a place on one page to a place on another."""
    pages = doc(R, document).pages
    if one not in pages or other not in pages:
        return []
    i, j = pages.index(one), pages.index(other)
    if (i, a) > (j, z):
        i, a, j, z = j, z, i, a
    return [(pages[n], a if n == i else 0, z if n == j else len(page(R, pages[n]).text.string)) for n in range(i, j + 1)]


@method("PDFDocument", "selectionFromPage:atPoint:toPage:atPoint:", "selectionFromPage:atPoint:toPage:atPoint:"
        "withGranularity:")
def _sel_pages(R, obj, sel):
    one, other = R.x(2), R.x(3)
    if not one or not other:
        return R.ret(0)
    a = page(R, one).text.nearest(R.d(0), R.d(1))
    z = page(R, other).text.nearest(R.d(2), R.d(3))
    R.ret(_maybe(R, obj, between(R, obj, one, a, other, z)))


@method("PDFDocument", "selectionFromPage:atCharacterIndex:toPage:atCharacterIndex:")
def _sel_chars(R, obj, sel):
    R.ret(_maybe(R, obj, between(R, obj, R.x(2), R.x(3), R.x(4), R.x(5) + 1)))


@method("PDFDocument", "selectionForEntireDocument")
def _sel_all(R, obj, sel):
    make_pages(R, obj)
    R.ret(_maybe(R, obj, [(p, 0, len(page(R, p).text.string)) for p in doc(R, obj).pages]))


# ======================================================================= finding text

IGNORE_CASE, BACKWARDS, IGNORE_ACCENTS, REGULAR = 1, 4, 128, 1024       # NSStringCompareOptions


def _pattern(text: str, options: int):
    if options & REGULAR:
        words = text
    else:                                                 # words may be on two lines
        words = r"\s+".join(re.escape(w) for w in text.split()) or re.escape(text)
    try:
        return re.compile(words, re.IGNORECASE if options & IGNORE_CASE else 0)
    except re.error:
        return None


def _plain(s: str) -> str:
    """Without accents, character for character."""
    import unicodedata

    return "".join(unicodedata.normalize("NFD", ch)[0] if ord(ch) > 127 and not 0xD800 <= ord(ch) < 0xE000 else ch for ch in s)


def matches_on(R: Runtime, page_obj: int, texts: List[str], options: int):
    string = page(R, page_obj).text.string
    if options & IGNORE_ACCENTS:
        string, texts = _plain(string), [_plain(t) for t in texts]
    found = []
    for text in texts:
        pattern = _pattern(text, options) if text else None
        if pattern:
            found += [(m.start(), m.end()) for m in pattern.finditer(string) if m.end() > m.start()]
    return sorted(found)


@method("PDFDocument", "findString:withOptions:")
def _find(R, obj, sel):
    make_pages(R, obj)
    texts, options = [py_str(R, R.x(2))], R.x(3)
    R.ret(new_array(R, [new_selection(R, obj, [(p, a, z)]) for p in doc(R, obj).pages
                        for a, z in matches_on(R, p, texts, options)]))


@method("PDFDocument", "findString:fromSelection:withOptions:")
def _find_next(R, obj, sel):
    make_pages(R, obj)
    text, start, options = py_str(R, R.x(2)), R.x(3), R.x(4)
    pages, back = doc(R, obj).pages, bool(options & BACKWARDS)
    parts = selection(R, start).parts if start else []
    if parts:
        p, a, z = parts[0] if back else parts[-1]
        at = (pages.index(p) if p in pages else 0, a if back else z)
    else:
        at = (len(pages) - 1, 1 << 60) if back else (0, 0)
    for i in (range(at[0], -1, -1) if back else range(at[0], len(pages))):
        found = matches_on(R, pages[i], [text], options)
        if i == at[0]:
            found = [m for m in found if (m[1] <= at[1] if back else m[0] >= at[1])]
        if found:
            a, z = found[-1] if back else found[0]
            return R.ret(new_selection(R, obj, [(pages[i], a, z)]))
    R.ret(0)


@method("PDFDocument", "beginFindString:withOptions:", "beginFindStrings:withOptions:")
def _begin_find(R, obj, sel):
    from .dispatch import later

    make_pages(R, obj)
    d, options = doc(R, obj), R.x(3)
    texts = [py_str(R, t) for t in ([R.x(2)] if sel.startswith("beginFindString:") else _items(R, R.x(2)))]
    R.data_cells["pdf-finds"] = serial = R.data_cells.get("pdf-finds", 0) + 1
    d.finding = serial

    def tell(name: str, call: str, info=()) -> None:
        details = new_dictionary(R, [(new_string(R, k), v) for k, v in info])
        note = new_notification(R, f"PDFDocument{name}Notification", obj, details)
        if d.delegate and R.responds(d.delegate, call):
            R.send(d.delegate, call, note)
        post_notification(R, f"PDFDocument{name}Notification", obj, details)

    def search(i: int) -> None:
        if d.finding != serial:
            return
        if i >= len(d.pages):
            d.finding = 0
            return tell("DidEndFind", "documentDidEndDocumentFind:")
        info = [("PDFDocumentPageIndex", new_number(R, i))]
        tell("DidBeginPageFind", "documentDidBeginPageFind:", info)
        for a, z in matches_on(R, d.pages[i], texts, options):
            hit = new_selection(R, obj, [(d.pages[i], a, z)])
            if d.delegate and R.responds(d.delegate, "didMatchString:"):
                R.send(d.delegate, "didMatchString:", hit)
            tell("DidFindMatch", "documentDidFindMatch:", [("PDFDocumentFoundSelection", hit)])
        tell("DidEndPageFind", "documentDidEndPageFind:", info)
        later(R, 0.0, lambda: search(i + 1))
    tell("DidBeginFind", "documentDidBeginDocumentFind:")
    later(R, 0.0, lambda: search(0))


@method("PDFDocument", "cancelFindString")
def _cancel_find(R, obj, sel):
    d = doc(R, obj)
    if d.finding:
        d.finding = 0
        note = new_notification(R, "PDFDocumentDidEndFindNotification", obj)
        if d.delegate and R.responds(d.delegate, "documentDidEndDocumentFind:"):
            R.send(d.delegate, "documentDidEndDocumentFind:", note)


# ======================================================================= destinations and actions

class Place:
    def __init__(self, page_obj: int = 0, x: float = UNSPECIFIED, y: float = UNSPECIFIED, zoom: float = UNSPECIFIED):
        self.page, self.x, self.y, self.zoom = page_obj, x, y, zoom


def place(R: Runtime, obj: int) -> Place:
    p = R.state.get(("pdf", obj)) if obj else None
    if not isinstance(p, Place):
        p = Place()
        if obj:
            R.state[("pdf", obj)] = p
    return p


def new_destination(R: Runtime, *where) -> int:
    obj = R.alloc(R.host("PDFDestination"))
    R.state[("pdf", obj)] = Place(*where)
    return obj


@method("PDFDestination", "initWithPage:atPoint:")
def _d_init(R, obj, sel):
    R.state[("pdf", obj)] = Place(R.x(2), R.d(0), R.d(1))
    R.ret(obj)


@method("PDFDestination", "copy", "copyWithZone:")
def _d_copy(R, obj, sel):
    p = place(R, obj)
    R.ret(new_destination(R, p.page, p.x, p.y, p.zoom))


@method("PDFDestination", "page")
def _d_page(R, obj, sel):
    R.ret(place(R, obj).page)


@method("PDFDestination", "point")
def _d_point(R, obj, sel):
    R.ret_d(place(R, obj).x, place(R, obj).y)


@method("PDFDestination", "zoom")
def _d_zoom(R, obj, sel):
    R.ret_d(place(R, obj).zoom)


@method("PDFDestination", "setZoom:")
def _d_set_zoom(R, obj, sel):
    place(R, obj).zoom = R.d(0)


@method("PDFDestination", "compare:")
def _d_compare(R, obj, sel):
    def key(p: Place):
        pages = doc(R, page(R, p.page).doc).pages if p.page and doc(R, page(R, p.page).doc) else []
        return pages.index(p.page) if p.page in pages else 0, -p.y if p.y != UNSPECIFIED else -1e9, p.x
    a, b = key(place(R, obj)), key(place(R, R.x(2)))
    R.ret(((a > b) - (a < b)) & 0xFFFFFFFFFFFFFFFF)


def action_state(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("pdf-action", obj), {"destination": 0, "url": 0, "name": 0, "index": 0})


def new_action(R: Runtime, cls: str, **what) -> int:
    obj = R.alloc(R.host(cls))
    action_state(R, obj).update(what)
    return obj


@method("PDFAction", "type")
def _a_type(R, obj, sel):
    c = R.class_of(obj).name
    R.ret(new_string(R, {"PDFActionURL": "URI", "PDFActionNamed": "Named", "PDFActionRemoteGoTo": "GoToR",
                         "PDFActionResetForm": "ResetForm"}.get(c, "GoTo")))


@method("PDFActionGoTo", "initWithDestination:")
@method("PDFActionURL", "initWithURL:")
@method("PDFActionNamed", "initWithName:")
def _a_init(R, obj, sel):
    action_state(R, obj)[{"initWithDestination:": "destination", "initWithURL:": "url"}.get(sel, "name")] = R.x(2)
    R.ret(obj)


@method("PDFAction", "destination", "URL", "name", "pageIndex")
def _a_get(R, obj, sel):
    R.ret(action_state(R, obj)[{"URL": "url", "pageIndex": "index"}.get(sel, sel)])


@method("PDFAction", "setDestination:", "setURL:", "setName:")
def _a_set(R, obj, sel):
    action_state(R, obj)[{"setDestination:": "destination", "setURL:": "url"}.get(sel, "name")] = R.x(2)


@method("PDFActionRemoteGoTo", "point")
def _a_point(R, obj, sel):
    R.ret_d(UNSPECIFIED, UNSPECIFIED)


def _number(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return UNSPECIFIED


def destination_from(R: Runtime, document: int, what) -> int:
    """A PDFDestination for what a file has: an array [page /XYZ x y zoom], or a name of one."""
    d = doc(R, document)
    reader = d.reader
    if reader is None or what is None:
        return 0
    what = what.get_object() if hasattr(what, "get_object") else what
    if isinstance(what, (str, bytes)):
        named = R.state.setdefault(("pdf-names", document), None)
        if named is None:
            try:
                named = {str(k): v for k, v in reader.named_destinations.items()}
            except Exception:  # noqa: BLE001 - a damaged name tree
                named = {}
            R.state[("pdf-names", document)] = named
        what = named.get(what if isinstance(what, str) else what.decode("latin-1"))
        if what is None:
            return 0
        what = what.dest_array
    if isinstance(what, dict):
        return destination_from(R, document, what.get("/D"))
    try:
        ref = what.raw_get(0) if hasattr(what, "raw_get") else what[0]
        if isinstance(ref, (int, float)) and not hasattr(ref, "idnum"):
            n = int(ref)
        else:
            n = _page_numbers(d).get(getattr(ref, "idnum", None), -1)
    except (IndexError, KeyError, TypeError):
        return 0
    if not 0 <= n < len(d.pages):
        return 0
    kind = str(what[1]) if len(what) > 1 else "/Fit"
    rest = [_number(v) for v in list(what)[2:]] + [UNSPECIFIED] * 4
    if kind == "/XYZ":
        return new_destination(R, d.pages[n], rest[0], rest[1], rest[2] or UNSPECIFIED)
    if kind in ("/FitH", "/FitBH"):
        return new_destination(R, d.pages[n], UNSPECIFIED, rest[0])
    if kind in ("/FitV", "/FitBV"):
        return new_destination(R, d.pages[n], rest[0], UNSPECIFIED)
    if kind == "/FitR":
        return new_destination(R, d.pages[n], rest[0], rest[3])
    return new_destination(R, d.pages[n])


def _page_numbers(d: Doc) -> dict:
    if not hasattr(d, "numbers"):
        d.numbers = {p.indirect_reference.idnum: i for i, p in enumerate(d.reader.pages) if p.indirect_reference}
    return d.numbers


def action_from(R: Runtime, document: int, a) -> int:
    from .foundation_extras import new_url

    a = a.get_object() if hasattr(a, "get_object") else a
    if not isinstance(a, dict):
        return 0
    kind = str(a.get("/S"))
    if kind == "/URI":
        return new_action(R, "PDFActionURL", url=new_url(R, str(a.get("/URI", ""))))
    if kind == "/Named":
        return new_action(R, "PDFActionNamed", name=NAMED_ACTIONS.get(str(a.get("/N", ""))[1:], 0))
    if kind == "/GoTo":
        to = destination_from(R, document, a.get("/D"))
        return new_action(R, "PDFActionGoTo", destination=to) if to else 0
    if kind == "/GoToR":
        spec = a.get("/F")
        name = str(spec.get("/F", "")) if isinstance(spec, dict) else str(spec or "")
        return new_action(R, "PDFActionRemoteGoTo", url=new_url(R, "file:///" + name.lstrip("/")))
    return 0


# ======================================================================= outlines

class Outline:
    def __init__(self, document: int = 0, label: str = ""):
        self.doc, self.label = document, label
        self.parent = 0
        self.children: List[int] = []
        self.open = False
        self.destination = self.action = 0


def outline(R: Runtime, obj: int) -> Outline:
    o = R.state.get(("pdf", obj)) if obj else None
    if not isinstance(o, Outline):
        o = Outline()
        if obj:
            R.state[("pdf", obj)] = o
    return o


def _read_outline(R: Runtime, obj: int) -> int:
    d = doc(R, obj)
    make_pages(R, obj)
    if d.pdf is None:
        return 0
    import pypdfium2.raw as c

    root = R.alloc(R.host("PDFOutline"))
    R.state[("pdf", root)] = Outline(obj)
    path = [root]
    for mark in d.pdf.get_toc():
        new = R.alloc(R.host("PDFOutline"))
        o = R.state[("pdf", new)] = Outline(obj, mark.get_title())
        o.open = mark.get_count() > 0
        path = path[:mark.level + 1]
        o.parent = path[-1]
        outline(R, path[-1]).children.append(new)
        path.append(new)
        dest = mark.get_dest()
        if dest is not None and dest.get_index() is not None and dest.get_index() < len(d.pages):
            mode, at = dest.get_view()
            x, y, zoom = (list(at) + [None] * 3)[:3] if mode == c.PDFDEST_VIEW_XYZ else (
                (None, at[0] if at else None, None) if mode in (c.PDFDEST_VIEW_FITH, c.PDFDEST_VIEW_FITBH) else (None,) * 3)
            o.destination = new_destination(R, d.pages[dest.get_index()], *(
                UNSPECIFIED if v is None else float(v) for v in (x, y, zoom or None)))
    return root if outline(R, root).children else 0


@method("PDFDocument", "outlineRoot")
def _outline_root(R, obj, sel):
    d = doc(R, obj)
    if d.root is None:
        d.root = _read_outline(R, obj)
    R.ret(d.root)


@method("PDFDocument", "setOutlineRoot:")
def _set_outline_root(R, obj, sel):
    doc(R, obj).root = R.x(2)


@method("PDFDocument", "outlineItemForSelection:")
def _outline_for(R, obj, sel):
    parts, pages = selection(R, R.x(2)).parts, doc(R, obj).pages
    best, root = 0, R.send(obj, "outlineRoot")
    if parts and root:
        at = pages.index(parts[0][0])

        def walk(o: int) -> None:
            nonlocal best
            for child in outline(R, o).children:
                to = place(R, outline(R, child).destination) if outline(R, child).destination else None
                if to and to.page in pages and pages.index(to.page) <= at:
                    best = child
                    walk(child)
        walk(root)
    R.ret(best)


@method("PDFOutline", "init")
def _o_init(R, obj, sel):
    outline(R, obj)
    R.ret(obj)


@method("PDFOutline", "document", "parent", "numberOfChildren", "index", "isOpen", "action")
def _o_get(R, obj, sel):
    o = outline(R, obj)
    if sel == "index":
        siblings = outline(R, o.parent).children if o.parent else []
        return R.ret(siblings.index(obj) if obj in siblings else 0)
    if sel == "action":
        return R.ret(o.action or (new_action(R, "PDFActionGoTo", destination=o.destination) if o.destination else 0))
    R.ret(int({"document": o.doc, "parent": o.parent, "numberOfChildren": len(o.children), "isOpen": o.open}[sel]))


@method("PDFOutline", "childAtIndex:")
def _o_child(R, obj, sel):
    c = outline(R, obj).children
    R.ret(c[R.x(2)] if R.x(2) < len(c) else 0)


@method("PDFOutline", "label")
def _o_label(R, obj, sel):
    R.ret(new_string(R, outline(R, obj).label))


@method("PDFOutline", "destination")
def _o_destination(R, obj, sel):
    o = outline(R, obj)
    R.ret(o.destination or (action_state(R, o.action)["destination"] if o.action else 0))


@method("PDFOutline", "setLabel:", "setIsOpen:", "setDestination:", "setAction:")
def _o_set(R, obj, sel):
    o = outline(R, obj)
    if sel == "setLabel:":
        o.label = py_str(R, R.x(2)) if R.x(2) else ""
    elif sel == "setIsOpen:":
        o.open = bool(R.x(2) & 0xFF)
    else:
        setattr(o, "destination" if sel == "setDestination:" else "action", R.x(2))


@method("PDFOutline", "insertChild:atIndex:", "removeFromParent")
def _o_edit(R, obj, sel):
    if sel == "removeFromParent":
        o = outline(R, obj)
        if o.parent and obj in outline(R, o.parent).children:
            outline(R, o.parent).children.remove(obj)
        o.parent = 0
        return
    child = R.x(2)
    outline(R, child).parent, outline(R, child).doc = obj, outline(R, obj).doc
    outline(R, obj).children.insert(min(R.x(3), len(outline(R, obj).children)), child)


@classmethod_("PDFDocument", "supportsSecureCoding")
def _secure(R, cls, sel):
    R.ret(0)

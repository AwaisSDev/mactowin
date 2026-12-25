"""PDFAnnotation and PDFBorder: the notes, links and marks of a page. Those of the file are drawn by PDFium
with the page as long as nothing changes them; those a program makes or changes are drawn here."""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from . import appkit
from .appkit import _color
from .bezier import path_of
from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import _items, new_dictionary
from .graphics import PathData, concat
from .objc import KNOWN_STRING_CONSTANTS, Runtime, host_class, method
from .pdfkit import Page, _pdf_date, action_from, action_state, destination_from, doc, page

host_class("PDFAnnotation", "NSObject")
host_class("PDFBorder", "NSObject")
host_class("PDFAppearanceCharacteristics", "NSObject")

_KEYS = {"AppearanceDictionary": "/AP", "AppearanceState": "/AS", "Border": "/Border", "Color": "/C", "Contents": "/Contents",
         "Flags": "/F", "Date": "/M", "Name": "/NM", "Page": "/P", "Rect": "/Rect", "Subtype": "/Subtype", "Action": "/A",
         "AdditionalActions": "/AA", "BorderStyle": "/BS", "DefaultAppearance": "/DA", "Destination": "/Dest",
         "HighlightingMode": "/H", "Inklist": "/InkList", "InteriorColor": "/IC", "LinePoints": "/L",
         "LineEndingStyles": "/LE", "IconName": "/Name", "Open": "/Open", "Parent": "/Parent", "Popup": "/Popup",
         "Quadding": "/Q", "QuadPoints": "/QuadPoints", "TextLabel": "/T", "WidgetDownCaption": "/AC",
         "WidgetBorderColor": "/BC", "WidgetBackgroundColor": "/BG", "WidgetCaption": "/CA", "WidgetDefaultValue": "/DV",
         "WidgetFieldFlags": "/Ff", "WidgetFieldType": "/FT", "WidgetAppearanceDictionary": "/MK", "WidgetMaxLen": "/MaxLen",
         "WidgetOptions": "/Opt", "WidgetRotation": "/R", "WidgetRolloverCaption": "/RC", "WidgetTextLabelUI": "/TU",
         "WidgetValue": "/V"}
for _n, _v in _KEYS.items():
    KNOWN_STRING_CONSTANTS[f"_PDFAnnotationKey{_n}"] = _v
for _n in ("Text", "Link", "FreeText", "Line", "Square", "Circle", "Highlight", "Underline", "StrikeOut", "Ink", "Stamp",
           "Popup", "Widget"):
    KNOWN_STRING_CONSTANTS[f"_PDFAnnotationSubtype{_n}"] = "/" + _n
for _n, _v in (("Button", "/Btn"), ("Choice", "/Ch"), ("Signature", "/Sig"), ("Text", "/Tx")):
    KNOWN_STRING_CONSTANTS[f"_PDFAnnotationWidgetSubtype{_n}"] = _v

HIDDEN, PRINTS, READ_ONLY = 2, 4, 64                      # annotation flags
NO_LINE_END, SQUARE_END, CIRCLE_END, DIAMOND_END, OPEN_ARROW, CLOSED_ARROW = range(6)     # PDFLineStyle
_ENDS = ["None", "Square", "Circle", "Diamond", "OpenArrow", "ClosedArrow"]
_ICONS = ["Comment", "Key", "Note", "Help", "NewParagraph", "Paragraph", "Insert"]
MARKUPS = {"Highlight": 0, "StrikeOut": 1, "Underline": 2, "Redact": 3}
SOLID, DASHED, BEVELED, INSET, UNDERLINED = range(5)      # PDFBorderStyle


class Border:
    def __init__(self, width: float = 1.0, style: int = SOLID, dash=()):
        self.width, self.style, self.dash = width, style, list(dash)
        self.corners = (0.0, 0.0)


class Annotation:
    def __init__(self, kind: str = "", rect=(0.0, 0.0, 0.0, 0.0)):
        self.kind, self.rect = kind, rect
        self.page = 0
        self.index = -1                                   # its number in the file, while PDFium draws it
        self.own = False                                  # drawn here
        self.flags = PRINTS
        self.contents: Optional[str] = None
        self.color: Optional[tuple] = None
        self.interior: Optional[tuple] = None
        self.border = 0
        self.font = 0
        self.font_color: Optional[tuple] = None
        self.alignment = 0
        self.points = [(0.0, 0.0), (0.0, 0.0)]            # a line's ends, from the rectangle's corner
        self.ends = [NO_LINE_END, NO_LINE_END]
        self.icon = 2
        self.quads: List[Tuple[float, float]] = []        # from the rectangle's corner
        self.paths: List[int] = []
        self.user = self.modified = self.popup = self.action = 0
        self.highlighted = False
        self.open = False
        self.field = {"type": "", "name": "", "value": None, "flags": 0, "on": "", "options": []}
        self.more: Dict[str, int] = {}                    # values for other keys


def annotation(R: Runtime, obj: int) -> Annotation:
    a = R.state.get(("pdf", obj))
    if not isinstance(a, Annotation):
        a = R.state[("pdf", obj)] = Annotation()
        a.own = True
    return a


def _changed(R: Runtime, obj: int) -> Annotation:
    """An annotation of the file that the program changes: PDFium stops drawing it."""
    a = annotation(R, obj)
    if a.index >= 0 and not a.own:
        _hide(R, a)
    a.own = True
    return a


def _hide(R: Runtime, a: Annotation) -> None:
    import pypdfium2.raw as c

    p = page(R, a.page)
    if p.pdf is None:
        return
    held = c.FPDFPage_GetAnnot(p.pdf, a.index)
    if held:
        c.FPDFAnnot_SetFlags(held, HIDDEN)
        c.FPDFPage_CloseAnnot(held)
    p.pictures.clear()


# ======================================================================= reading the file's

def _floats(v) -> List[float]:
    try:
        return [float(x) for x in v]
    except (TypeError, ValueError):
        return []


def _rgba(v) -> Optional[tuple]:
    n = _floats(v) if v is not None else []
    if len(n) == 1:
        return (n[0], n[0], n[0], 1.0)
    if len(n) == 3:
        return (*n, 1.0)
    if len(n) == 4:
        c, m, y, k = n
        return ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k), 1.0)
    return None


def _inherited(d, key):
    """A form field's value may be its parent's."""
    for _ in range(12):
        if d is None:
            return None
        if key in d:
            v = d[key]
            return v.get_object() if hasattr(v, "get_object") else v
        d = d.get("/Parent")
        d = d.get_object() if hasattr(d, "get_object") else d
    return None


def _from_file(R: Runtime, page_obj: int, index: int, d) -> int:
    p = page(R, page_obj)
    document = p.doc
    kind = str(d.get("/Subtype", ""))[1:]
    n = _floats(d.get("/Rect", ())) or [0.0] * 4
    x0, y0, x1, y1 = min(n[0], n[2]), min(n[1], n[3]), max(n[0], n[2]), max(n[1], n[3])
    cls = R.host("PDFAnnotation").addr
    if R.class_of(document).guest:
        cls = R.send(document, "classForAnnotationClass:", cls) or cls
    obj = R.alloc(R.by_addr[cls])
    a = R.state[("pdf", obj)] = Annotation(kind, (x0, y0, x1 - x0, y1 - y0))
    a.page, a.index, a.flags = page_obj, index, int(d.get("/F", 0) or 0)
    a.contents = str(d["/Contents"]) if "/Contents" in d else None
    a.color, a.interior = _rgba(d.get("/C")), _rgba(d.get("/IC"))
    a.user = new_string(R, str(d["/T"])) if "/T" in d and kind != "Widget" else 0
    a.modified = _pdf_date(R, str(d["/M"])) if "/M" in d else 0
    a.icon = _ICONS.index(str(d["/Name"])[1:]) if str(d.get("/Name", ""))[1:] in _ICONS else 2
    a.alignment = {1: 1, 2: 2}.get(int(d.get("/Q", 0) or 0), 0)
    a.open = bool(d.get("/Open", False))
    style = d.get("/BS")
    style = style.get_object() if hasattr(style, "get_object") else style
    old = _floats(list(d.get("/Border", ()))[:3])
    if isinstance(style, dict):
        width = float(style.get("/W", 1) or 0)
        a.border = new_border(R, width, {"/D": DASHED, "/B": BEVELED, "/I": INSET, "/U": UNDERLINED}.get(
            str(style.get("/S")), SOLID), _floats(style.get("/D", ())))
    elif len(old) == 3:
        a.border = new_border(R, old[2]) if old[2] else 0
    quads = _floats(d.get("/QuadPoints", ()))
    a.quads = [(quads[i] - x0, quads[i + 1] - y0) for i in range(0, len(quads) - 1, 2)]
    line = _floats(d.get("/L", ()))
    if len(line) == 4:
        a.points = [(line[0] - x0, line[1] - y0), (line[2] - x0, line[3] - y0)]
        ends = [str(e)[1:] for e in d.get("/LE", ())]
        a.ends = [_ENDS.index(e) if e in _ENDS else NO_LINE_END for e in (ends + ["None", "None"])[:2]]
    for stroke in d.get("/InkList", ()):
        pts = _floats(stroke.get_object() if hasattr(stroke, "get_object") else stroke)
        a.paths.append(_bezier(R, [(pts[i] - x0, pts[i + 1] - y0) for i in range(0, len(pts) - 1, 2)]))
    if kind == "Link":
        a.action = action_from(R, document, d["/A"]) if "/A" in d else 0
        if not a.action and "/Dest" in d:
            from .pdfkit import new_action

            to = destination_from(R, document, d["/Dest"])
            a.action = new_action(R, "PDFActionGoTo", destination=to) if to else 0
    if kind == "Widget":
        value = _inherited(d, "/V")
        states = d.get("/AP", {}).get("/N", {}) if isinstance(d.get("/AP", {}), dict) else {}
        on = [str(k)[1:] for k in states.keys() if str(k) != "/Off"] if hasattr(states, "keys") and "/Length" not in states else []
        a.field.update(type=str(_inherited(d, "/FT") or ""), name=str(_inherited(d, "/T") or ""),
                       value=None if value is None else str(value).lstrip("/"), flags=int(_inherited(d, "/Ff") or 0),
                       on=on[0] if on else "", options=[str(o[1] if isinstance(o, list) else o) for o in
                                                        (_inherited(d, "/Opt") or [])])
        a.field["state"] = str(d.get("/AS", "/Off")) != "/Off"
        a.action = action_from(R, document, d["/A"]) if "/A" in d else 0
    return obj


def _bezier(R: Runtime, pts) -> int:
    path = R.send(R.host("NSBezierPath").addr, "bezierPath")
    for i, pt in enumerate(pts):
        R.send(path, "moveToPoint:" if i == 0 else "lineToPoint:", fargs=pt)
    return path


def annotations(R: Runtime, obj: int) -> List[int]:
    p = page(R, obj)
    if p.annotations is None:
        p.annotations = []
        d = doc(R, p.doc) if p.doc else None
        reader = d.reader if d is not None and d.raw and p.pdf is not None else None
        if reader is not None and p.number < len(reader.pages):
            held = reader.pages[p.number].get("/Annots")
            held = held.get_object() if hasattr(held, "get_object") else held
            made = {}
            for i, ref in enumerate(held or []):
                try:
                    a = ref.get_object()
                    made[i] = _from_file(R, obj, i, a)
                    p.annotations.append(made[i])
                except (KeyError, ValueError, TypeError, AttributeError):
                    continue                              # a damaged one
    return p.annotations


@method("PDFPage", "annotations")
def _p_annotations(R, obj, sel):
    R.ret(new_array(R, list(annotations(R, obj))))


@method("PDFPage", "addAnnotation:")
def _p_add(R, obj, sel):
    a = annotation(R, R.x(2))
    a.page = obj
    if R.x(2) not in annotations(R, obj):
        annotations(R, obj).append(R.x(2))


@method("PDFPage", "removeAnnotation:")
def _p_remove(R, obj, sel):
    held = annotations(R, obj)
    if R.x(2) in held:
        _changed(R, R.x(2))
        held.remove(R.x(2))
        annotation(R, R.x(2)).page = 0
        if doc(R, page(R, obj).doc):
            doc(R, page(R, obj).doc).changed = True


def at_point(R: Runtime, page_obj: int, x: float, y: float) -> int:
    for obj in reversed(annotations(R, page_obj)):
        a = annotation(R, obj)
        ax, ay, w, h = a.rect
        if not a.flags & HIDDEN and a.kind != "Popup" and ax <= x <= ax + w and ay <= y <= ay + h:
            return obj
    return 0


@method("PDFPage", "annotationAtPoint:")
def _p_annotation_at(R, obj, sel):
    R.ret(at_point(R, obj, R.d(0), R.d(1)))


# ======================================================================= PDFBorder

def new_border(R: Runtime, width: float, style: int = SOLID, dash=()) -> int:
    obj = R.alloc(R.host("PDFBorder"))
    R.state[("pdf", obj)] = Border(width, style, dash)
    return obj


def border(R: Runtime, obj: int) -> Border:
    b = R.state.get(("pdf", obj))
    if not isinstance(b, Border):
        b = R.state[("pdf", obj)] = Border()
    return b


@method("PDFBorder", "init")
def _b_init(R, obj, sel):
    border(R, obj)
    R.ret(obj)


@method("PDFBorder", "copy", "copyWithZone:")
def _b_copy(R, obj, sel):
    b = border(R, obj)
    R.ret(new_border(R, b.width, b.style, b.dash))


@method("PDFBorder", "style")
def _b_style(R, obj, sel):
    R.ret(border(R, obj).style)


@method("PDFBorder", "setStyle:")
def _b_set_style(R, obj, sel):
    border(R, obj).style = R.x(2)


@method("PDFBorder", "lineWidth")
def _b_width(R, obj, sel):
    R.ret_d(border(R, obj).width)


@method("PDFBorder", "setLineWidth:")
def _b_set_width(R, obj, sel):
    border(R, obj).width = R.d(0)


@method("PDFBorder", "dashPattern")
def _b_dash(R, obj, sel):
    R.ret(new_array(R, [new_number(R, n, "d") for n in border(R, obj).dash]))


@method("PDFBorder", "setDashPattern:")
def _b_set_dash(R, obj, sel):
    border(R, obj).dash = [R.send(n, "doubleValue", float_result=True) for n in _items(R, R.x(2))] if R.x(2) else []


@method("PDFBorder", "horizontalCornerRadius", "verticalCornerRadius")
def _b_corners(R, obj, sel):
    R.ret_d(border(R, obj).corners[int(sel.startswith("vertical"))])


@method("PDFBorder", "drawInRect:")
def _b_draw(R, obj, sel):
    b, ctx = border(R, obj), appkit.app_state(R).drawing.ctx
    x, y, w, h = (R.d(i) for i in range(4))
    if ctx.painter is None or b.width <= 0:
        return
    path = PathData()
    path.rect(x + b.width / 2, y + b.width / 2, w - b.width, h - b.width)
    _stroke(ctx, path, None, b)


# ======================================================================= PDFAnnotation

@method("PDFAnnotation", "init")
def _init(R, obj, sel):
    annotation(R, obj)
    R.ret(obj)


@method("PDFAnnotation", "initWithBounds:")
def _init_bounds(R, obj, sel):
    annotation(R, obj).rect = tuple(R.d(i) for i in range(4))
    R.ret(obj)


@method("PDFAnnotation", "initWithBounds:forType:withProperties:")
def _init_type(R, obj, sel):
    kind, properties = py_str(R, R.x(2)).lstrip("/"), R.x(3)
    a = annotation(R, obj)
    a.rect, a.kind = tuple(R.d(i) for i in range(4)), kind
    x, y, w, h = a.rect
    a.points = [(0.0, 0.0), (w, h)]
    if kind in ("Highlight", "Underline", "StrikeOut", "Squiggly"):
        a.quads = [(0.0, h), (w, h), (0.0, 0.0), (w, 0.0)]
    if properties:
        for key, value in (R.state.get(properties) or {}).values():
            R.send(obj, "setValue:forAnnotationKey:", value, key)
    R.ret(obj)


@method("PDFAnnotation", "copy", "copyWithZone:")
def _copy(R, obj, sel):
    new = R.alloc(R.class_of(obj))
    a = R.state[("pdf", new)] = Annotation()
    a.__dict__.update(annotation(R, obj).__dict__)
    a.more, a.field, a.paths = dict(a.more), dict(a.field), list(a.paths)
    a.page, a.index, a.own = 0, -1, True
    R.ret(new)


@method("PDFAnnotation", "page", "userName", "modificationDate", "popup", "border", "font", "markupType", "iconType",
        "alignment", "startLineStyle", "endLineStyle", "isHighlighted", "isOpen", "hasAppearanceStream", "shouldDisplay",
        "shouldPrint", "isReadOnly", "isMultiline", "isListChoice", "widgetControlType", "buttonWidgetState")
def _get(R, obj, sel):
    a = annotation(R, obj)
    flags = a.field["flags"]
    control = 1 if flags & 1 << 15 else 0 if flags & 1 << 16 else 2         # push, radio, check box
    R.ret(int({"page": a.page, "userName": a.user, "modificationDate": a.modified, "popup": a.popup, "border": a.border,
               "font": a.font, "markupType": MARKUPS.get(a.kind, 0), "iconType": a.icon, "alignment": a.alignment,
               "startLineStyle": a.ends[0], "endLineStyle": a.ends[1], "isHighlighted": a.highlighted, "isOpen": a.open,
               "hasAppearanceStream": a.index >= 0 and not a.own, "shouldDisplay": not a.flags & HIDDEN,
               "shouldPrint": bool(a.flags & PRINTS), "isReadOnly": bool(flags & 1), "isMultiline": bool(flags & 1 << 12),
               "isListChoice": a.field["type"] == "/Ch" and not flags & 1 << 17,
               "widgetControlType": {1: 0, 0: 1}.get(control, 2), "buttonWidgetState": bool(a.field.get("state"))}[sel]))


@method("PDFAnnotation", "action")
def _get_action(R, obj, sel):
    R.ret(annotation(R, obj).action)


@method("PDFAnnotation", "URL", "destination")
def _get_link(R, obj, sel):
    a = annotation(R, obj)
    R.ret(action_state(R, a.action)["url" if sel == "URL" else "destination"] if a.action else 0)


@method("PDFAnnotation", "setURL:", "setDestination:")
def _set_link(R, obj, sel):
    from .pdfkit import new_action

    a = _changed(R, obj)
    a.action = 0 if not R.x(2) else new_action(R, "PDFActionURL", url=R.x(2)) if sel == "setURL:" else \
        new_action(R, "PDFActionGoTo", destination=R.x(2))


@method("PDFAnnotation", "type")
def _type(R, obj, sel):
    kind = annotation(R, obj).kind
    R.ret(new_string(R, kind) if kind else 0)


@method("PDFAnnotation", "contents", "fieldName", "widgetStringValue", "widgetFieldType", "buttonWidgetStateString", "caption")
def _strings(R, obj, sel):
    a = annotation(R, obj)
    text = {"contents": a.contents, "fieldName": a.field["name"], "widgetStringValue": a.field["value"],
            "widgetFieldType": a.field["type"], "buttonWidgetStateString": a.field["on"]}.get(sel)
    R.ret(0 if text is None else new_string(R, text))


@method("PDFAnnotation", "choices")
def _choices(R, obj, sel):
    R.ret(new_array(R, [new_string(R, o) for o in annotation(R, obj).field["options"]]))


@method("PDFAnnotation", "setContents:", "setFieldName:", "setWidgetStringValue:")
def _set_strings(R, obj, sel):
    a, text = _changed(R, obj), py_str(R, R.x(2)) if R.x(2) else None
    if sel == "setContents:":
        a.contents = text
    else:
        a.field["name" if sel == "setFieldName:" else "value"] = text


_SETTERS = {"setUserName:": "user", "setModificationDate:": "modified", "setPopup:": "popup", "setBorder:": "border",
            "setFont:": "font", "setIconType:": "icon", "setAlignment:": "alignment", "setAction:": "action"}


@method("PDFAnnotation", *_SETTERS)
def _set(R, obj, sel):
    # who wrote it and when is not seen: PDFium may go on drawing it
    a = annotation(R, obj) if sel in ("setUserName:", "setModificationDate:", "setPopup:") else _changed(R, obj)
    setattr(a, _SETTERS[sel], R.x(2))


@method("PDFAnnotation", "setHighlighted:", "setOpen:", "setShouldDisplay:", "setShouldPrint:", "setButtonWidgetState:",
        "setStartLineStyle:", "setEndLineStyle:", "setMarkupType:")
def _set_state(R, obj, sel):
    on, value = bool(R.x(2) & 0xFF), R.x(2)
    if sel == "setHighlighted:":
        annotation(R, obj).highlighted = on
        return
    a = _changed(R, obj)
    if sel in ("setShouldDisplay:", "setShouldPrint:"):
        flag = HIDDEN if "Display" in sel else PRINTS
        a.flags = a.flags & ~flag | (flag if on != (flag == HIDDEN) else 0)
    elif sel == "setOpen:":
        a.open = on
    elif sel == "setButtonWidgetState:":
        a.field["state"] = value & 0xFFFFFFFF == 1
    elif sel == "setMarkupType:":
        a.kind = next((k for k, v in MARKUPS.items() if v == value), a.kind)
    else:
        a.ends[int(sel.startswith("setEnd"))] = value


@method("PDFAnnotation", "color", "interiorColor", "fontColor", "backgroundColor")
def _colors(R, obj, sel):
    a = annotation(R, obj)
    rgba = {"color": a.color, "interiorColor": a.interior, "fontColor": a.font_color}.get(sel)
    if rgba is None and sel == "color":
        rgba = (1.0, 1.0, 0.0, 1.0) if a.kind in ("Highlight", "Text") else (0.0, 0.0, 0.0, 1.0)
    R.ret(_color(R, rgba) if rgba else 0)


@method("PDFAnnotation", "setColor:", "setInteriorColor:", "setFontColor:")
def _set_colors(R, obj, sel):
    a = _changed(R, obj)
    rgba = R.state.get(R.x(2)) if R.x(2) else None
    setattr(a, {"setColor:": "color", "setInteriorColor:": "interior"}.get(sel, "font_color"),
            tuple(rgba) if isinstance(rgba, tuple) else None)


@method("PDFAnnotation", "bounds")
def _bounds(R, obj, sel):
    R.ret_d(*annotation(R, obj).rect)


@method("PDFAnnotation", "setBounds:")
def _set_bounds(R, obj, sel):
    _changed(R, obj).rect = tuple(R.d(i) for i in range(4))


@method("PDFAnnotation", "startPoint", "endPoint")
def _points(R, obj, sel):
    R.ret_d(*annotation(R, obj).points[int(sel == "endPoint")])


@method("PDFAnnotation", "setStartPoint:", "setEndPoint:")
def _set_points(R, obj, sel):
    _changed(R, obj).points[int(sel == "setEndPoint:")] = (R.d(0), R.d(1))


@method("PDFAnnotation", "quadrilateralPoints")
def _quads(R, obj, sel):
    values = [R.send(R.host("NSValue").addr, "valueWithPoint:", fargs=p) for p in annotation(R, obj).quads]
    R.ret(new_array(R, values) if values else 0)


@method("PDFAnnotation", "setQuadrilateralPoints:")
def _set_quads(R, obj, sel):
    _changed(R, obj).quads = [tuple(R.send(v, "pointValue", full=True)[2][:2]) for v in _items(R, R.x(2))] if R.x(2) else []


@method("PDFAnnotation", "paths")
def _paths(R, obj, sel):
    paths = annotation(R, obj).paths
    R.ret(new_array(R, list(paths)) if paths else 0)


@method("PDFAnnotation", "addBezierPath:", "removeBezierPath:")
def _edit_paths(R, obj, sel):
    paths, p = _changed(R, obj).paths, R.x(2)
    if sel.startswith("add"):
        paths.append(p)
    elif p in paths:
        paths.remove(p)


# ----------------------------------------------------------------------- by key

_BY_KEY = {"/Contents": "contents", "/C": "color", "/IC": "interiorColor", "/M": "modificationDate", "/T": "userName",
           "/Popup": "popup", "/A": "action", "/Dest": "destination", "/FT": "widgetFieldType", "/V": "widgetStringValue"}


def _key(R: Runtime, k: int) -> str:
    name = py_str(R, k) if k else ""
    return name if name.startswith("/") else "/" + name


@method("PDFAnnotation", "valueForAnnotationKey:")
def _value(R, obj, sel):
    key, a = _key(R, R.x(2)), annotation(R, obj)
    if key in a.more:
        return R.ret(a.more[key])
    if key == "/Subtype":
        return R.ret(new_string(R, "/" + a.kind) if a.kind else 0)
    if key == "/Rect":
        return R.ret(R.send(R.host("NSValue").addr, "valueWithRect:", fargs=a.rect))
    if key == "/F":
        return R.ret(new_number(R, a.flags))
    if key == "/L" and a.kind == "Line":
        x, y = a.rect[:2]
        return R.ret(new_array(R, [new_number(R, n, "d") for p in a.points for n in (p[0] + x, p[1] + y)]))
    if key == "/Name" and a.kind == "Text":
        return R.ret(new_string(R, "/" + _ICONS[a.icon if a.icon < len(_ICONS) else 2]))
    if key == "/Open":
        return R.ret(new_number(R, a.open))
    if key == "/QuadPoints":
        return R.ret(R.send(obj, "quadrilateralPoints"))
    if key in _BY_KEY:
        if key == "/T" and a.kind == "Widget":
            return R.ret(R.send(obj, "fieldName"))
        if key in ("/FT", "/V") and a.kind != "Widget":
            return R.ret(0)
        if key == "/C" and a.color is None:
            return R.ret(0)
        return R.ret(R.send(obj, _BY_KEY[key]))
    raw = _raw(R, a)
    R.ret(plain(R, raw.get(key)) if raw is not None and key in raw else 0)


def _raw(R: Runtime, a: Annotation):
    """What the file has for an annotation, as pypdf reads it."""
    p = page(R, a.page) if a.page else None
    d = doc(R, p.doc) if p is not None and p.doc else None
    if a.index < 0 or d is None or d.reader is None:
        return None
    held = d.reader.pages[p.number].get("/Annots")
    held = held.get_object() if hasattr(held, "get_object") else held
    return held[a.index].get_object() if held and a.index < len(held) else None


def plain(R: Runtime, v, depth: int = 0) -> int:
    """A value of a PDF file as an object: strings, numbers, arrays, dictionaries."""
    v = v.get_object() if hasattr(v, "get_object") else v
    if v is None or depth > 6:
        return 0
    if isinstance(v, bool) or type(v).__name__ == "BooleanObject":
        return new_number(R, bool(getattr(v, "value", v)))
    if isinstance(v, str):
        return new_string(R, str(v))
    if isinstance(v, int):
        return new_number(R, int(v))
    if isinstance(v, float) or type(v).__name__ == "FloatObject":
        return new_number(R, float(v), "d")
    if isinstance(v, dict):
        pairs = [(new_string(R, str(k)), plain(R, x, depth + 1)) for k, x in v.items() if str(k) not in ("/P", "/Parent")]
        return new_dictionary(R, [(k, x) for k, x in pairs if x])
    if isinstance(v, (list, tuple)):
        return new_array(R, [o for o in (plain(R, x, depth + 1) for x in v) if o])
    if isinstance(v, bytes):
        return new_string(R, v.decode("latin-1"))
    return 0


@method("PDFAnnotation", "setValue:forAnnotationKey:")
def _set_value(R, obj, sel):
    value, key, a = R.x(2), _key(R, R.x(3)), annotation(R, obj)
    if key == "/Subtype":
        a.kind = py_str(R, value).lstrip("/") if value else ""
    elif key == "/Rect" and value and R.is_kind(value, "NSValue"):
        R.send(obj, "setBounds:", fargs=R.send(value, "rectValue", full=True)[2][:4])
    elif key in ("/Contents", "/C", "/IC", "/M", "/T", "/Popup", "/A", "/Dest") and not (
            key in ("/C", "/IC") and value and not R.is_kind(value, "NSColor")):
        name = _BY_KEY[key]
        if key == "/T" and a.kind == "Widget":
            name = "fieldName"
        R.send(obj, f"set{name[0].upper()}{name[1:]}:", value)
    elif key in ("/C", "/IC"):
        n = [R.send(i, "doubleValue", float_result=True) for i in _items(R, value)]
        setattr(_changed(R, obj), "color" if key == "/C" else "interior", _rgba(n))
    elif key == "/Name" and a.kind == "Text" and value:
        name = py_str(R, value).lstrip("/")
        _changed(R, obj).icon = _ICONS.index(name) if name in _ICONS else 2
    elif key == "/L" and value:
        n = [R.send(i, "doubleValue", float_result=True) for i in _items(R, value)]
        if len(n) == 4:
            x, y = a.rect[:2]
            _changed(R, obj).points = [(n[0] - x, n[1] - y), (n[2] - x, n[3] - y)]
    elif key == "/FT" and value:
        a.field["type"] = py_str(R, value)
    elif key == "/V":
        a.field["value"] = py_str(R, value) if value and R.is_kind(value, "NSString") else None
    elif value:
        a.more[key] = value
    else:
        a.more.pop(key, None)
    R.ret(1)


@method("PDFAnnotation", "setBoolean:forAnnotationKey:")
def _set_boolean(R, obj, sel):
    R.ret(R.send(obj, "setValue:forAnnotationKey:", new_number(R, bool(R.x(2) & 0xFF)), R.x(3)))


@method("PDFAnnotation", "removeValueForAnnotationKey:")
def _remove_value(R, obj, sel):
    key = _key(R, R.x(2))
    annotation(R, obj).more.pop(key, None)
    if key in ("/Contents", "/C", "/IC", "/M", "/T", "/Popup", "/A"):
        R.send(obj, "setValue:forAnnotationKey:", 0, R.x(2))


@method("PDFAnnotation", "annotationKeyValues")
def _key_values(R, obj, sel):
    a = annotation(R, obj)
    keys = ["/Subtype", "/Rect", "/F"] + [k for k, on in (("/Contents", a.contents), ("/C", a.color), ("/M", a.modified),
                                                          ("/T", a.user)) if on] + list(a.more)
    R.ret(new_dictionary(R, [(new_string(R, k), v) for k, v in (
        (k, R.send(obj, "valueForAnnotationKey:", new_string(R, k))) for k in keys) if v]))


# ======================================================================= drawing

def _fill(ctx, path: PathData, rgba) -> None:
    ctx.fill_path(path.transformed(ctx.gs.ctm), rgba=rgba)


def _stroke(ctx, path: PathData, rgba, b: Optional[Border]) -> None:
    width = b.width if b is not None else 1.0
    if width <= 0:
        return
    before = ctx.gs.dash if hasattr(ctx.gs, "dash") else None
    if b is not None and b.style == DASHED and b.dash and before is not None:
        ctx.gs.dash = (0.0, list(b.dash))
    try:
        ctx.stroke_path(path.transformed(ctx.gs.ctm), rgba, width)
    finally:
        if before is not None:
            ctx.gs.dash = before


def _line_end(ctx, style: int, at, toward, rgba, fill, b) -> None:
    if style == NO_LINE_END:
        return
    size = 3.0 * max(1.0, b.width if b else 1.0)
    angle = math.atan2(at[1] - toward[1], at[0] - toward[0])
    path = PathData()
    if style == CIRCLE_END:
        path.ellipse(at[0] - size, at[1] - size, 2 * size, 2 * size)
    elif style == SQUARE_END:
        path.rect(at[0] - size, at[1] - size, 2 * size, 2 * size)
    elif style == DIAMOND_END:
        path.polygon([(at[0] + size * 1.4 * math.cos(angle + k * math.pi / 2),
                       at[1] + size * 1.4 * math.sin(angle + k * math.pi / 2)) for k in range(4)])
    else:
        wings = [(at[0] - 3 * size * math.cos(angle + s * 0.52), at[1] - 3 * size * math.sin(angle + s * 0.52)) for s in (1, -1)]
        path.polygon([wings[0], at, wings[1]], closed=style == CLOSED_ARROW)
    if fill and style != OPEN_ARROW:
        _fill(ctx, path, rgba=fill)
    _stroke(ctx, path, rgba, Border(b.width if b else 1.0))


def draw_own(R: Runtime, obj: int, ctx, which: int) -> None:
    """Draw an annotation that is not PDFium's, in a context that is in the page's space."""
    a = annotation(R, obj)
    if not a.own or a.flags & HIDDEN:
        return
    found = R.lookup(R.class_of(obj), "drawWithBox:inContext:")
    if found and found[0] == "guest":
        return                                            # (the program draws its own kind itself)
    paint(R, a, ctx)


def paint(R: Runtime, a: Annotation, ctx) -> None:
    x, y, w, h = a.rect
    rgba = a.color or ((1.0, 1.0, 0.0, 1.0) if a.kind in ("Highlight", "Text") else (0.0, 0.0, 0.0, 1.0))
    b = border(R, a.border) if a.border else None
    if a.kind in ("Highlight", "Underline", "StrikeOut", "Squiggly"):
        for i in range(0, len(a.quads) - 3, 4):
            tl, tr, bl, br = ((x + qx, y + qy) for qx, qy in a.quads[i:i + 4])
            path = PathData()
            if a.kind == "Highlight":
                path.polygon([tl, tr, br, bl])
                _fill(ctx, path, rgba=(*rgba[:3], rgba[3] * 0.4))
                continue
            k = 0.12 if a.kind == "Underline" else 0.45
            path.move((bl[0] + (tl[0] - bl[0]) * k, bl[1] + (tl[1] - bl[1]) * k))
            path.line((br[0] + (tr[0] - br[0]) * k, br[1] + (tr[1] - br[1]) * k))
            ctx.stroke_path(path.transformed(ctx.gs.ctm), rgba, max(0.75, abs(tl[1] - bl[1]) * 0.06))
        return
    if a.kind in ("Square", "Circle"):
        path, inset = PathData(), (b.width if b else 1.0) / 2
        (path.rect if a.kind == "Square" else path.ellipse)(x + inset, y + inset, w - 2 * inset, h - 2 * inset)
        if a.interior:
            _fill(ctx, path, rgba=a.interior)
        _stroke(ctx, path, rgba, b)
    elif a.kind == "Line":
        one, two = ((x + p[0], y + p[1]) for p in a.points)
        path = PathData()
        path.move(one)
        path.line(two)
        _stroke(ctx, path, rgba, b)
        _line_end(ctx, a.ends[0], one, two, rgba, a.interior, b)
        _line_end(ctx, a.ends[1], two, one, rgba, a.interior, b)
    elif a.kind == "Ink":
        ctx.save()
        ctx.gs.ctm = concat((1.0, 0.0, 0.0, 1.0, x, y), ctx.gs.ctm)
        for p in a.paths:
            _stroke(ctx, path_of(R, p).data, rgba, b or Border(2.0))
        ctx.restore()
    elif a.kind == "Text":
        path = PathData()
        path.rounded(x, y, w or 16.0, h or 16.0, 2.0, 2.0)
        _fill(ctx, path, rgba=rgba)
        ctx.stroke_path(path.transformed(ctx.gs.ctm), (0.0, 0.0, 0.0, 0.6), 0.75)
        lines = PathData()
        for k in (0.3, 0.5, 0.7):
            lines.move((x + w * 0.2, y + h * k))
            lines.line((x + w * 0.8, y + h * k))
        ctx.stroke_path(lines.transformed(ctx.gs.ctm), (0.0, 0.0, 0.0, 0.5), 0.75)
    elif a.kind == "FreeText":
        path = PathData()
        path.rect(x, y, w, h)
        if a.color:
            _fill(ctx, path, rgba=a.color)
        if b is not None and b.width > 0:
            _stroke(ctx, path, (0.0, 0.0, 0.0, 1.0), b)
        if a.contents:
            _free_text(R, a, ctx)


def _free_text(R: Runtime, a: Annotation, ctx) -> None:
    from .appkit_drawing import Drawing
    from .attributed import new_attributed

    font = a.font or R.send(R.host("NSFont").addr, "systemFontOfSize:", fargs=(12.0,))
    style = R.send(R.send(R.host("NSMutableParagraphStyle").addr, "alloc"), "init")
    R.send(style, "setAlignment:", a.alignment)
    text = new_attributed(R, a.contents, new_dictionary(R, [
        (new_string(R, "NSFont"), font), (new_string(R, "NSParagraphStyle"), style),
        (new_string(R, "NSColor"), _color(R, a.font_color or (0.0, 0.0, 0.0, 1.0)))]))
    x, y, w, h = a.rect
    with appkit.drawing(R, Drawing(ctx, None, False)):
        R.send(text, "drawInRect:", fargs=(x + 2, y + 2, w - 4, h - 4))


@method("PDFAnnotation", "drawWithBox:", "drawWithBox:inContext:")
def _draw(R, obj, sel):
    from . import coregraphics as cg

    ctx = cg._ctx(R, R.x(3)) if sel.endswith("Context:") else appkit.app_state(R).drawing.ctx
    a = annotation(R, obj)
    if ctx is not None and ctx.painter is not None and a.own and not a.flags & HIDDEN:
        ctx.save()
        if a.page:                                        # (the context is as for drawing the page)
            ctx.gs.ctm = concat(page(R, a.page).matrix(R.x(2)), ctx.gs.ctm)
        paint(R, a, ctx)
        ctx.restore()


# ======================================================================= writing them into a file

def write_annotations(R: Runtime, raw: bytes, pages: List[Page]) -> bytes:
    """The document with the annotations made or changed here put in, and those that went left out."""
    if not any(p.annotations is not None for p in pages):
        return raw
    try:
        import io

        import pypdf
        from pypdf.generic import ArrayObject, BooleanObject, DictionaryObject, FloatObject, NameObject, NumberObject, \
            TextStringObject
    except ImportError:
        return raw
    writer = pypdf.PdfWriter(clone_from=io.BytesIO(raw))

    def numbers(v):
        return ArrayObject([FloatObject(round(n, 4)) for n in v])
    for p, out in zip(pages, writer.pages):
        if p.annotations is None:
            continue
        held = out.get("/Annots")
        held = list(held.get_object()) if held is not None else []
        kept = {annotation(R, o).index for o in p.annotations if not annotation(R, o).own}
        new = ArrayObject([ref for i, ref in enumerate(held) if i in kept])
        for o in p.annotations:
            a = annotation(R, o)
            if not a.own or not a.kind:
                continue
            x, y, w, h = a.rect
            d = DictionaryObject({NameObject("/Type"): NameObject("/Annot"), NameObject("/Subtype"): NameObject("/" + a.kind),
                                  NameObject("/Rect"): numbers((x, y, x + w, y + h)), NameObject("/F"): NumberObject(a.flags)})

            def put(key: str, value) -> None:
                d[NameObject(key)] = value
            if a.contents is not None:
                put("/Contents", TextStringObject(a.contents))
            if a.color:
                put("/C", numbers(a.color[:3]))
            if a.interior:
                put("/IC", numbers(a.interior[:3]))
            if a.user:
                put("/T", TextStringObject(py_str(R, a.user)))
            if a.quads:
                put("/QuadPoints", numbers(n for q in a.quads for n in (q[0] + x, q[1] + y)))
            if a.kind == "Line":
                put("/L", numbers(n for q in a.points for n in (q[0] + x, q[1] + y)))
                put("/LE", ArrayObject([NameObject("/" + _ENDS[e] if e < len(_ENDS) else "/None") for e in a.ends]))
            if a.border:
                b = border(R, a.border)
                put("/BS", DictionaryObject({NameObject("/W"): FloatObject(b.width),
                                             NameObject("/S"): NameObject("/D" if b.style == DASHED else "/S"),
                                             NameObject("/D"): numbers(b.dash or [3.0])}))
            if a.kind == "Text":
                put("/Name", NameObject("/" + _ICONS[a.icon if a.icon < len(_ICONS) else 2]))
                put("/Open", BooleanObject(a.open))
            if a.kind == "FreeText":
                size = R.send(a.font, "pointSize", float_result=True) if a.font else 12.0
                r, g, bl = (a.font_color or (0.0, 0.0, 0.0))[:3]
                put("/DA", TextStringObject(f"/Helv {size:g} Tf {r:g} {g:g} {bl:g} rg"))
                put("/Q", NumberObject(a.alignment))
            if a.kind == "Ink":
                strokes = []
                for path in a.paths:
                    strokes += [numbers(n for q in c[0] for n in (q[0] + x, q[1] + y)) for c in path_of(R, path).data.contours()]
                put("/InkList", ArrayObject(strokes))
            new.append(writer._add_object(d))
        out[NameObject("/Annots")] = new
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()

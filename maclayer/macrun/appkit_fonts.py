"""NSFont, NSFontDescriptor, NSFontManager and the font panel's part in choosing fonts."""

from __future__ import annotations

from . import appkit
from .appkit_extras import APPKIT_MODULES
from . import fontfiles
from .fonts import (FAMILIES, SYSTEM, Face, compact, font, font_face, font_size, make_font, mono_family, named_font,
                    own_face, parse_name)
from .foundation import method, new_array, new_number, new_string, py_str, py_value
from .foundation_collections import _items, _cls_new, _new, new_dictionary
from .objc import KNOWN_STRING_CONSTANTS, Runtime, classmethod_, host_class

APPKIT_MODULES.add("appkit_fonts")
host_class("NSFontDescriptor", "NSObject")

ITALIC, BOLD, EXPANDED, CONDENSED, FIXED = 1, 2, 1 << 5, 1 << 6, 0x400        # NSFontTraitMask
D_ITALIC, D_BOLD, D_MONO = 1, 2, 1 << 10                                       # NSFontDescriptorSymbolicTraits

_STYLES = {"UICTFontTextStyleLargeTitle": 26.0, "UICTFontTextStyleTitle1": 22.0, "UICTFontTextStyleTitle2": 17.0,
           "UICTFontTextStyleTitle3": 15.0, "UICTFontTextStyleHeadline": 13.0, "UICTFontTextStyleSubhead": 11.0,
           "UICTFontTextStyleBody": 13.0, "UICTFontTextStyleCallout": 12.0, "UICTFontTextStyleFootnote": 10.0,
           "UICTFontTextStyleCaption1": 10.0, "UICTFontTextStyleCaption2": 10.0}


# ======================================================================= NSFont

@classmethod_("NSFont", "systemFontOfSize:", "messageFontOfSize:", "labelFontOfSize:", "controlContentFontOfSize:",
              "menuFontOfSize:", "menuBarFontOfSize:", "toolTipsFontOfSize:", "paletteFontOfSize:")
def _font_system(R, cls, sel):
    R.ret(make_font(R, R.d(0) if R.d(0) > 0 else {"labelFontOfSize:": 10.0, "toolTipsFontOfSize:": 11.0}.get(sel, 13.0),
                    False))


@classmethod_("NSFont", "boldSystemFontOfSize:", "titleBarFontOfSize:")
def _font_bold(R, cls, sel):
    R.ret(make_font(R, R.d(0) if R.d(0) > 0 else 13.0, True))


@classmethod_("NSFont", "systemFontOfSize:weight:", "monospacedDigitSystemFontOfSize:weight:",
              "systemFontOfSize:weight:width:")
def _font_weight(R, cls, sel):
    R.ret(make_font(R, R.d(0) if R.d(0) > 0 else 13.0, R.d(1) >= 0.3))


@classmethod_("NSFont", "monospacedSystemFontOfSize:weight:")
def _font_mono(R, cls, sel):
    R.ret(make_font(R, R.d(0) if R.d(0) > 0 else 13.0, Face("SF Mono", R.d(1) >= 0.3)))


@classmethod_("NSFont", "userFixedPitchFontOfSize:", "userFontOfSize:")
def _font_user(R, cls, sel):
    size = R.d(0) if R.d(0) > 0 else 12.0
    R.ret(make_font(R, size, Face("Menlo" if "Fixed" in sel else "Helvetica")))


def known_family(R: Runtime, family: str) -> bool:
    return family in FAMILIES or family == SYSTEM or family.lower() in fontfiles.by_family or family in installed(R)


def installed(R: Runtime) -> list:
    """The families of the machine itself."""
    if "font-families" not in R.data_cells:
        R.data_cells["font-families"] = appkit.gui(R).font_families()
    return R.data_cells["font-families"]


@classmethod_("NSFont", "fontWithName:size:")
def _font_named(R, cls, sel):
    fontfiles.bundled(R)
    f = parse_name(py_str(R, R.x(2))) if R.x(2) else None
    if f is None or not f.family:
        return R.ret(0)
    if not known_family(R, f.family):
        plain = {n.replace(" ", "").lower(): n for n in installed(R)}.get(f.family.replace(" ", "").lower())
        if not plain:
            return R.ret(0)                               # as on a Mac: nil for a font that is not there
        f = Face(plain, f.bold, f.italic, f.weight)
    R.ret(make_font(R, R.d(0) if R.d(0) > 0 else 12.0, f))


@classmethod_("NSFont", "fontWithName:matrix:")
def _font_matrix(R, cls, sel):
    R.ret(named_font(R, py_str(R, R.x(2)), R.m.f64(R.x(3)) if R.x(3) else 12.0))


@classmethod_("NSFont", "systemFontSize", "smallSystemFontSize", "labelFontSize")
def _font_sizes(R, cls, sel):
    R.ret_d({"systemFontSize": 13.0, "smallSystemFontSize": 11.0, "labelFontSize": 10.0}[sel])


@classmethod_("NSFont", "systemFontSizeForControlSize:")
def _font_control_size(R, cls, sel):
    R.ret_d({0: 13.0, 1: 11.0, 2: 9.0, 3: 13.0}.get(R.x(2), 13.0))


@classmethod_("NSFont", "preferredFontForTextStyle:options:")
def _font_text_style(R, cls, sel):
    style = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(make_font(R, _STYLES.get(style, 13.0), "Headline" in style))


@method("NSFont", "pointSize")
def _font_size(R, obj, sel):
    R.ret_d(font_size(R, obj))


@method("NSFont", "fontName", "familyName", "displayName")
def _font_names(R, obj, sel):
    f = font_face(R, obj)
    if sel == "fontName":
        return R.ret(new_string(R, f.name))
    family = "System Font" if f.family == SYSTEM and sel == "displayName" else f.family
    R.ret(new_string(R, family if sel == "familyName" or f.style == "Regular" else f"{family} {f.style}"))


@method("NSFont", "isFixedPitch")
def _font_fixed(R, obj, sel):
    R.ret(1 if font_face(R, obj).mono else 0)


@_new("NSFont", "isVertical")
def _font_vertical(R, obj, sel):
    R.ret(0)


@_new("NSFont", "screenFont", "printerFont", "verticalFont", "screenFontWithRenderingMode:")
def _font_self(R, obj, sel):
    R.ret(obj)


@_new("NSFont", "renderingMode", "mostCompatibleStringEncoding")
def _font_int(R, obj, sel):
    R.ret(4 if sel.startswith("most") else 0)


@_new("NSFont", "fontWithSize:")
def _font_with_size(R, obj, sel):
    R.ret(make_font(R, R.d(0), font(R, obj)[1]))


@_new("NSFont", "ascender", "descender", "capHeight", "xHeight", "leading", "underlinePosition",
      "underlineThickness", "italicAngle")
def _font_metric(R, obj, sel):
    own = font_face(R, obj).own
    if own is not None and sel != "italicAngle":
        n = {"ascender": own.ascent, "descender": -own.descent, "capHeight": own.cap_height, "xHeight": own.x_height, "leading": own.leading,
             "underlinePosition": own.line, "underlineThickness": own.thick}[sel]
        return R.ret_d(n / own.units * font_size(R, obj))
    R.ret_d({"ascender": 0.95, "descender": -0.24, "capHeight": 0.70, "xHeight": 0.52, "leading": 0.0,
             "underlinePosition": -0.12, "underlineThickness": 0.05, "italicAngle": 0.0}[sel] * font_size(R, obj))


@_new("NSFont", "boundingRectForFont")
def _font_bounds(R, obj, sel):
    s = font_size(R, obj)
    R.ret_d(-0.3 * s, -0.3 * s, 1.6 * s, 1.3 * s)


@method("NSFont", "isEqual:")
def _font_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if obj == other or other and isinstance(R.state.get(other), tuple) and R.state.get(obj) ==
          R.state.get(other) else 0)


@method("NSFont", "hash")
def _font_hash(R, obj, sel):
    R.ret(hash(R.state.get(obj)) & 0x7FFFFFFFFFFFFFFF)


# ======================================================================= NSFontDescriptor

def _descriptor(R: Runtime, size: float, f: Face, extra=None) -> int:
    obj = R.alloc(R.host("NSFontDescriptor"))
    R.state[obj] = {"size": size, "face": f, "extra": dict(extra or {})}
    return obj


def _desc(R: Runtime, obj: int) -> dict:
    st = R.state.get(obj)
    return st if isinstance(st, dict) and "face" in st else {"size": 0.0, "face": Face(), "extra": {}}


@method("NSFont", "fontDescriptor")
def _font_descriptor(R, obj, sel):
    R.ret(_descriptor(R, font_size(R, obj), font_face(R, obj)))


@classmethod_("NSFont", "fontWithDescriptor:size:", "fontWithDescriptor:textTransform:")
def _font_from_descriptor(R, cls, sel):
    if not R.x(2):
        return R.ret(0)
    d = _desc(R, R.x(2))
    size = R.d(0) if sel.endswith("size:") else 0.0
    R.ret(make_font(R, size or d["size"] or 12.0, d["face"]))


def _from_attributes(R: Runtime, attrs: int, base=None) -> dict:
    fontfiles.bundled(R)
    d = dict(base or {"size": 0.0, "face": Face(), "extra": {}})
    d["extra"] = dict(d["extra"])
    values = {py_str(R, k): v for k, v in (R.state.get(attrs) or {}).values()} if attrs else {}
    f = d["face"]
    if values.get("NSFontNameAttribute"):
        f = parse_name(py_str(R, values["NSFontNameAttribute"]))
    if values.get("NSFontFamilyAttribute"):
        f = Face(py_str(R, values["NSFontFamilyAttribute"]), f.bold, f.italic)
    if values.get("NSFontFaceAttribute"):
        style = py_str(R, values["NSFontFaceAttribute"]).lower()
        f = Face(f.family, "bold" in style, "italic" in style or "oblique" in style)
    if values.get("NSFontSizeAttribute"):
        d["size"] = R.send(values["NSFontSizeAttribute"], "doubleValue", float_result=True)
    traits = values.get("NSCTFontTraitsAttribute")
    for k, v in (R.state.get(traits) or {}).values() if traits else ():
        if py_str(R, k) == "NSCTFontSymbolicTrait":
            n = R.send(v, "integerValue")
            f = Face(f.family, bool(n & D_BOLD), bool(n & D_ITALIC))
        elif py_str(R, k) == "NSCTFontWeightTrait":
            f = Face(f.family, R.send(v, "doubleValue", float_result=True) >= 0.3, f.italic)
    d["face"] = f
    d["extra"].update(values)
    return d


@classmethod_("NSFontDescriptor", "fontDescriptorWithName:size:")
def _desc_named(R, cls, sel):
    R.ret(_descriptor(R, R.d(0), parse_name(py_str(R, R.x(2)))))


@classmethod_("NSFontDescriptor", "fontDescriptorWithFontAttributes:")
def _desc_attributes(R, cls, sel):
    obj = R.alloc(R.host("NSFontDescriptor"))
    R.state[obj] = _from_attributes(R, R.x(2))
    R.ret(obj)


@classmethod_("NSFontDescriptor", "preferredFontDescriptorForTextStyle:options:")
def _desc_text_style(R, cls, sel):
    style = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(_descriptor(R, _STYLES.get(style, 13.0), Face(bold="Headline" in style)))


@method("NSFontDescriptor", "initWithFontAttributes:")
def _desc_init(R, obj, sel):
    R.state[obj] = _from_attributes(R, R.x(2))
    R.ret(obj)


@method("NSFontDescriptor", "fontDescriptorByAddingAttributes:")
def _desc_adding(R, obj, sel):
    new = R.alloc(R.host("NSFontDescriptor"))
    R.state[new] = _from_attributes(R, R.x(2), _desc(R, obj))
    R.ret(new)


@method("NSFontDescriptor", "fontDescriptorWithSymbolicTraits:", "fontDescriptorWithSize:",
        "fontDescriptorWithFamily:", "fontDescriptorWithFace:", "fontDescriptorWithDesign:")
def _desc_with(R, obj, sel):
    d = _desc(R, obj)
    f, size = d["face"], d["size"]
    if "Traits" in sel:
        n = R.x(2)
        f = Face("SF Mono" if n & D_MONO and not f.mono else f.family, bool(n & D_BOLD), bool(n & D_ITALIC))
    elif sel.endswith("Size:"):
        size = R.d(0)
    elif sel.endswith("Family:"):
        f = Face(py_str(R, R.x(2)), f.bold, f.italic)
    elif sel.endswith("Face:"):
        style = py_str(R, R.x(2)).lower()
        f = Face(f.family, "bold" in style, "italic" in style or "oblique" in style)
    else:
        design = py_str(R, R.x(2)).lower() if R.x(2) else ""
        f = Face("SF Mono" if "mono" in design else "Georgia" if "serif" in design else f.family, f.bold, f.italic)
    R.ret(_descriptor(R, size, f, d["extra"]))


@method("NSFontDescriptor", "pointSize")
def _desc_size(R, obj, sel):
    R.ret_d(_desc(R, obj)["size"])


@method("NSFontDescriptor", "postscriptName")
def _desc_name(R, obj, sel):
    R.ret(new_string(R, _desc(R, obj)["face"].name))


@method("NSFontDescriptor", "symbolicTraits")
def _desc_traits(R, obj, sel):
    f = _desc(R, obj)["face"]
    R.ret((D_BOLD if f.bold else 0) | (D_ITALIC if f.italic else 0) | (D_MONO if f.mono else 0))


def _attribute(R: Runtime, obj: int, key: str) -> int:
    d = _desc(R, obj)
    f = d["face"]
    if key == "NSFontNameAttribute":
        return new_string(R, f.name)
    if key == "NSFontFamilyAttribute":
        return new_string(R, f.family)
    if key == "NSFontFaceAttribute":
        return new_string(R, f.style)
    if key == "NSFontVisibleNameAttribute":
        return new_string(R, f"{f.family} {f.style}")
    if key == "NSFontSizeAttribute":
        return new_number(R, d["size"], "d")
    return d["extra"].get(key, 0)


@method("NSFontDescriptor", "objectForKey:")
def _desc_object(R, obj, sel):
    R.ret(_attribute(R, obj, py_str(R, R.x(2))) if R.x(2) else 0)


@method("NSFontDescriptor", "fontAttributes")
def _desc_all(R, obj, sel):
    keys = dict.fromkeys(["NSFontNameAttribute", "NSFontSizeAttribute"] + list(_desc(R, obj)["extra"]))
    R.ret(new_dictionary(R, [(new_string(R, k), _attribute(R, obj, k)) for k in keys]))


@method("NSFontDescriptor", "matchingFontDescriptorWithMandatoryKeys:", "copy", "copyWithZone:")
def _desc_same(R, obj, sel):
    R.ret(obj)


@method("NSFontDescriptor", "matchingFontDescriptorsWithMandatoryKeys:")
def _desc_matching(R, obj, sel):
    R.ret(new_array(R, [obj]))


# ======================================================================= NSFontManager

def families(R: Runtime) -> list:
    fontfiles.bundled(R)
    return sorted(set(FAMILIES) | set(installed(R)) | {f[0].family for f in fontfiles.by_family.values()}, key=str.lower)


def _faces(family: str):
    if family.lower() in fontfiles.by_family:
        return [own_face(f) for f in fontfiles.by_family[family.lower()]]
    return [Face(family, bold, italic) for italic in (False, True) for bold in (False, True)]


def _traits(f: Face) -> int:
    return (BOLD if f.bold else 0) | (ITALIC if f.italic else 0) | (FIXED if f.mono else 0)


# ---------------------------------------------------------------- NSFontCollection: all fonts, those like some, and named lists of them

for _n, _s in (("NSFontCollection", "NSObject"), ("NSMutableFontCollection", "NSFontCollection")):
    host_class(_n, _s)
NAMED_FONTS = {"_NSFontCollectionAllFonts": "com.apple.AllFonts", "_NSFontCollectionUser": "com.apple.UserFonts",
               "_NSFontCollectionFavorites": "com.apple.Favorites", "_NSFontCollectionRecentlyUsed": "com.apple.Recents"}
KNOWN_STRING_CONSTANTS.update(NAMED_FONTS)


def _collection(R: Runtime, wanted=None, left_out=(), mutable: bool = False) -> int:
    """wanted: descriptors' states, None for all there are."""
    obj = R.alloc(R.host("NSMutableFontCollection" if mutable else "NSFontCollection"))
    R.state[obj] = {"wanted": wanted, "not": list(left_out)}
    return obj


def _described(R: Runtime, array: int) -> list:
    return [_desc(R, o) for o in _items(R, array)] if array else []


def _fits(face: Face, wanted: dict) -> bool:
    """Whether a font is what a descriptor speaks of: it may name the family, the font or only traits."""
    f, said = wanted["face"], wanted["extra"]
    if any(k in said for k in ("NSFontFamilyAttribute", "NSFontNameAttribute")) or not said:
        if face.family != f.family:
            return False
    return ("NSFontNameAttribute" not in said and "NSFontFaceAttribute" not in said or (face.bold, face.italic) == (f.bold, f.italic))


@classmethod_("NSFontCollection", "fontCollectionWithAllAvailableDescriptors", "fontCollectionWithDescriptors:",
              "fontCollectionWithLocale:", "fontCollectionWithName:", "fontCollectionWithName:visibility:")
def _fc_new(R, cls, sel):
    mutable = R.by_addr[cls].name == "NSMutableFontCollection"
    if sel == "fontCollectionWithDescriptors:":
        return R.ret(_collection(R, _described(R, R.x(2)), mutable=mutable))
    if "Name" in sel:
        name, kept = py_str(R, R.x(2)), R.data_cells.setdefault("font-collections", {})
        if name != NAMED_FONTS["_NSFontCollectionAllFonts"]:
            return R.ret(kept.get(name) or (_collection(R, [], mutable=mutable) if name in NAMED_FONTS.values() else 0))
    R.ret(_collection(R, mutable=mutable))


@_cls_new("NSFontCollection", "allFontCollectionNames")
def _fc_names(R, cls, sel):
    names = [*NAMED_FONTS.values(), *R.data_cells.get("font-collections", {})]
    R.ret(new_array(R, [new_string(R, n) for n in dict.fromkeys(names)]))


@_cls_new("NSFontCollection", "showFontCollection:withName:visibility:error:", "hideFontCollectionWithName:visibility:error:",
          "renameFontCollectionWithName:visibility:toName:error:")
def _fc_keep(R, cls, sel):
    kept = R.data_cells.setdefault("font-collections", {})
    if sel.startswith("show"):
        kept[py_str(R, R.x(3))] = R.send(R.x(2), "retain")
    else:
        old = kept.pop(py_str(R, R.x(2)), 0)
        if sel.startswith("rename") and old:
            kept[py_str(R, R.x(4))] = old
    R.ret(1)


@_new("NSFontCollection", "matchingDescriptors", "matchingDescriptorsWithOptions:", "matchingDescriptorsForFamily:",
      "matchingDescriptorsForFamily:options:")
def _fc_matching(R, obj, sel):
    st, family = R.state[obj], py_str(R, R.x(2)) if "Family" in sel else None
    found = [f for name in families(R) if family is None or name == family for f in _faces(name)
             if (st["wanted"] is None or any(_fits(f, w) for w in st["wanted"])) and not any(_fits(f, w) for w in st["not"])]
    R.ret(new_array(R, [_descriptor(R, 0.0, f, {"NSFontFamilyAttribute": new_string(R, f.family), "NSFontNameAttribute": new_string(R, f.name)})
                        for f in found]))


@_new("NSFontCollection", "queryDescriptors", "exclusionDescriptors")
def _fc_query(R, obj, sel):
    st = R.state[obj]["wanted" if sel.startswith("query") else "not"]
    R.ret(new_array(R, [_descriptor(R, d["size"], d["face"], d["extra"]) for d in st]) if st is not None else 0)


@_new("NSFontCollection", "setQueryDescriptors:", "setExclusionDescriptors:", "addQueryForDescriptors:", "removeQueryForDescriptors:")
def _fc_change(R, obj, sel):
    st, new = R.state[obj], _described(R, R.x(2))
    if sel == "setExclusionDescriptors:":
        st["not"] = new
    elif sel.startswith("set"):
        st["wanted"] = new
    elif sel.startswith("add"):
        st["wanted"] = (st["wanted"] or []) + new
    else:
        st["wanted"] = [d for d in st["wanted"] or [] if d["face"] not in [n["face"] for n in new]]


@_new("NSFontCollection", "copy", "copyWithZone:", "mutableCopy", "mutableCopyWithZone:")
def _fc_copy(R, obj, sel):
    st = R.state[obj]
    R.ret(_collection(R, None if st["wanted"] is None else list(st["wanted"]), st["not"], sel.startswith("mutable")))


@_cls_new("NSFontManager", "sharedFontManager")
def _manager(R, cls, sel):
    if "font-manager" not in R.data_cells:
        R.data_cells["font-manager"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["font-manager"])


@_new("NSFontManager", "availableFontFamilies")
def _fm_families(R, obj, sel):
    R.ret(new_array(R, [new_string(R, f) for f in families(R)]))


@_new("NSFontManager", "availableFonts")
def _fm_fonts(R, obj, sel):
    R.ret(new_array(R, [new_string(R, f.name) for name in families(R) for f in _faces(name)]))


@_new("NSFontManager", "availableMembersOfFontFamily:")
def _fm_members(R, obj, sel):
    family = py_str(R, R.x(2)) if R.x(2) else ""
    if not known_family(R, family):
        return R.ret(0)
    R.ret(new_array(R, [new_array(R, [new_string(R, f.name), new_string(R, f.style),
                                      new_number(R, 9 if f.bold else 5, "q"), new_number(R, _traits(f), "q")])
                        for f in _faces(family)]))


@_new("NSFontManager", "availableFontNamesWithTraits:")
def _fm_names_with(R, obj, sel):
    want = R.x(2)
    R.ret(new_array(R, [new_string(R, f.name) for name in families(R) for f in _faces(name)
                        if _traits(f) & want == want]))


@_new("NSFontManager", "fontWithFamily:traits:weight:size:")
def _fm_font(R, obj, sel):
    family = py_str(R, R.x(2)) if R.x(2) else "Helvetica"
    if not known_family(R, family):
        return R.ret(0)
    n, weight = R.x(3), R.x(4) & 0xFFFFFFFF
    R.ret(make_font(R, R.d(0), Face(family, bool(n & BOLD) or weight >= 9, bool(n & ITALIC))))


@_new("NSFontManager", "convertFont:toHaveTrait:", "convertFont:toNotHaveTrait:")
def _fm_trait(R, obj, sel):
    size, _f = font(R, R.x(2))
    f, on, trait = font_face(R, R.x(2)), "NotHave" not in sel, R.x(3)
    bold, italic = on if trait & BOLD else f.bold, on if trait & ITALIC else f.italic
    if on:                                                 # NSUnboldFontMask, NSUnitalicFontMask
        bold, italic = bold and not trait & 0x4, italic and not trait & 0x01000000
    R.ret(make_font(R, size, Face("Menlo" if trait & FIXED and on and not f.mono else f.family, bold, italic)) if R.x(2) else 0)


@_new("NSFontManager", "convertFont:toSize:")
def _fm_size(R, obj, sel):
    R.ret(make_font(R, R.d(0), font(R, R.x(2))[1]) if R.x(2) else 0)


@_new("NSFontManager", "convertFont:toFamily:", "convertFont:toFace:")
def _fm_family(R, obj, sel):
    if not R.x(2):
        return R.ret(0)
    f, name = font_face(R, R.x(2)), py_str(R, R.x(3)) if R.x(3) else "Helvetica"
    new = Face(name, f.bold, f.italic) if sel.endswith("Family:") else parse_name(name)
    R.ret(make_font(R, font_size(R, R.x(2)), new) if known_family(R, new.family) else R.x(2))


@_new("NSFontManager", "convertWeight:ofFont:")
def _fm_heavier(R, obj, sel):
    f = font_face(R, R.x(3))
    R.ret(make_font(R, font_size(R, R.x(3)), Face(f.family, bool(R.x(2) & 0xFF), f.italic)) if R.x(3) else 0)


@_new("NSFontManager", "traitsOfFont:")
def _fm_traits(R, obj, sel):
    R.ret(_traits(font_face(R, R.x(2))) if R.x(2) else 0)


@_new("NSFontManager", "weightOfFont:")
def _fm_weight(R, obj, sel):
    R.ret(9 if R.x(2) and font_face(R, R.x(2)).bold else 5)


@_new("NSFontManager", "fontNamed:hasTraits:")
def _fm_has(R, obj, sel):
    have, want = _traits(parse_name(py_str(R, R.x(2)))) if R.x(2) else 0, R.x(3)
    R.ret(1 if want & have == want else 0)


@_new("NSFontManager", "localizedNameForFamily:face:")
def _fm_localized(R, obj, sel):
    R.ret(R.x(2))


# ---- the selected font, and what the font menu's commands do to it

def _fm(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("font-manager", obj), {"font": 0, "multiple": 0, "change": None, "action": 0,
                                                      "target": 0, "delegate": 0})


@_new("NSFontManager", "setSelectedFont:isMultiple:")
def _fm_select(R, obj, sel):
    st = _fm(R, obj)
    st["font"], st["multiple"] = R.x(2), R.x(3) & 0xFF


@_new("NSFontManager", "selectedFont", "isMultiple", "target", "delegate")
def _fm_get(R, obj, sel):
    R.ret(_fm(R, obj)[{"selectedFont": "font", "isMultiple": "multiple"}.get(sel, sel)])


@_new("NSFontManager", "action")
def _fm_action(R, obj, sel):
    R.ret(_fm(R, obj)["action"] or R.sel("changeFont:"))


@_new("NSFontManager", "setTarget:", "setDelegate:", "setAction:")
def _fm_set(R, obj, sel):
    _fm(R, obj)[sel[3:-1].lower()] = R.x(2)


@_new("NSFontManager", "setEnabled:", "setSelectedAttributes:isMultiple:")
def _fm_nothing(R, obj, sel):
    pass


@_new("NSFontManager", "isEnabled", "sendAction")
def _fm_yes(R, obj, sel):
    if sel == "sendAction":
        _tell(R, obj)
    R.ret(1)


def _tell(R: Runtime, obj: int) -> None:
    st = _fm(R, obj)
    appkit.perform_action(R, R.sel_name(R.send(obj, "action")), st["target"], obj)


def change_font(R: Runtime, change) -> None:
    """The user asks for another font: change is fn(size, Face) -> (size, Face). -convertFont: applies it."""
    obj = R.send(R.host("NSFontManager").addr, "sharedFontManager")
    st = _fm(R, obj)
    st["change"] = change
    if st["font"]:
        st["font"] = R.send(obj, "convertFont:", st["font"])
    _tell(R, obj)


@_new("NSFontManager", "convertFont:")
def _fm_convert(R, obj, sel):
    change = _fm(R, obj)["change"]
    if not change or not R.x(2):
        return R.ret(R.x(2))
    size, f = change(font_size(R, R.x(2)), font_face(R, R.x(2)))
    R.ret(make_font(R, max(1.0, size), compact(f)))


@_new("NSFontManager", "addFontTrait:", "removeFontTrait:", "modifyFont:", "modifyFontViaPanel:")
def _fm_command(R, obj, sel):
    tag = R.send(R.x(2), "tag") if R.x(2) and R.responds(R.x(2), "tag") else 0
    if sel == "modifyFont:":                               # NSFontAction: 3 bigger, 4 smaller, 5 heavier, 6 lighter
        step = {3: 1.0, 4: -1.0}.get(tag)
        if step:
            return change_font(R, lambda size, f: (size + step, f))
        if tag in (5, 6):
            return change_font(R, lambda size, f: (size, Face(f.family, tag == 5, f.italic)))
        if tag != 2:
            return
    on = sel != "removeFontTrait:"
    if sel in ("addFontTrait:", "removeFontTrait:"):
        change_font(R, lambda size, f: (size, Face(f.family, on if tag & BOLD else f.bold and not tag & 4,
                                                   on if tag & ITALIC else f.italic and not tag & 0x01000000)))


# ---- the font panel: Windows' font dialog

@classmethod_("NSFontPanel", "sharedFontPanel")
def _panel(R, cls, sel):
    if "font-panel" not in R.data_cells:
        R.data_cells["font-panel"] = R.send(R.send(cls, "alloc"), "init")
    R.ret(R.data_cells["font-panel"])


@classmethod_("NSFontPanel", "sharedFontPanelExists")
def _panel_exists(R, cls, sel):
    R.ret(int("font-panel" in R.data_cells))


@method("NSFontPanel", "orderFront:", "makeKeyAndOrderFront:", "orderFrontRegardless")
def _panel_shows(R, obj, sel):
    """It starts with the font that is selected; what is chosen goes where every change of the font goes."""
    fm = R.send(R.host("NSFontManager").addr, "sharedFontManager")
    now = _fm(R, fm)["font"]
    size, f = (font_size(R, now), font_face(R, now)) if now else (12.0, Face("Helvetica"))
    new = appkit.gui(R).choose_font(size, f)
    if new is not None:
        change_font(R, lambda _size, _f: new)


@method("NSFontPanel", "setPanelFont:isMultiple:")
def _panel_font(R, obj, sel):
    R.send(R.send(R.host("NSFontManager").addr, "sharedFontManager"), "setSelectedFont:isMultiple:", R.x(2), R.x(3) & 0xFF)


@method("NSFontPanel", "panelConvertFont:")
def _panel_convert(R, obj, sel):
    R.ret(R.send(R.send(R.host("NSFontManager").addr, "sharedFontManager"), "convertFont:", R.x(2)))


@method("NSFontPanel", "isEnabled", "worksWhenModal")
def _panel_yes(R, obj, sel):
    R.ret(1)


@method("NSFontPanel", "setEnabled:", "setWorksWhenModal:", "setAccessoryView:", "reloadDefaultFontFamilies")
def _panel_nothing(R, obj, sel):
    pass


@method("NSFontPanel", "accessoryView")
def _panel_accessory(R, obj, sel):
    R.ret(0)


@method("NSFontManager", "fontPanel:")
def _fm_panel(R, obj, sel):
    R.ret(R.send(R.host("NSFontPanel").addr, "sharedFontPanel") if R.x(2) & 0xFF or "font-panel" in R.data_cells else 0)


@method("NSFontManager", "orderFrontFontPanel:")
@method("NSApplication", "orderFrontFontPanel:")
def _show_panel(R, obj, sel):
    R.send(R.send(R.host("NSFontPanel").addr, "sharedFontPanel"), "orderFront:", obj)


def family_is_mono(family: str) -> bool:
    return mono_family(family)


def attribute_font(R: Runtime, attrs: int) -> int:
    """The NSFont in an attribute dictionary, or 0."""
    hit = (R.state.get(attrs) or {}).get(py_value(R, new_string(R, "NSFont"))) if attrs else None
    return hit[1] if hit else 0

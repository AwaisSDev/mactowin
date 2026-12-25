"""What SwiftUI needs of macOS beside AppKit: new kinds of Core Foundation objects, the system font as SwiftUI asks for it,
colour spaces by name, and small things of the system."""

from __future__ import annotations

import re
import struct
from typing import Dict, List, Tuple

from .appkit_extras import APPKIT_MODULES, FRAME_HOOKS
from .appkit_fonts import D_BOLD, D_ITALIC, D_MONO, Face, _attribute, _desc, _descriptor, _from_attributes, font_face
from .foundation import new_string, py_str
from .foundation_collections import new_dictionary
from .coretext import font_of
from .libsystem import libc
from .objc import Runtime, _R, classmethod_, data_provider, host_class, method
from . import coregraphics as cg

# ======================================================================= new kinds of Core Foundation objects

APPKIT_MODULES.add("swiftui_host")
FIRST_KIND = 1000


@libc("_CFRuntimeRegisterClass")
def _register(L):
    """typedef struct { CFIndex version; const char *className; init; copy; finalize; equal; hash; ... } CFRuntimeClass"""
    R = _R(L)
    kinds: List[tuple] = R.data_cells.setdefault("cf kinds", [])                        # type: ignore[assignment]
    at = L.arg(0)
    fields = struct.unpack("<7Q", L.m.read(at, 56))
    kinds.append((L.m.cstr(fields[1]).decode(), fields))
    L.ret(FIRST_KIND + len(kinds) - 1)


@libc("_CFRuntimeUnregisterClassWithTypeID")
def _unregister(L):
    pass


@libc("_CFRuntimeCreateInstance")
def _create(L):
    """An object with a head of 16 bytes and as many as asked for behind it."""
    R = _R(L)
    kind = L.arg(1)
    obj = R.alloc(R.host("__NSCFType"), 16 + L.arg(2))
    L.m.put_u64(obj + 8, kind << 8)
    R.state[obj] = ("cf", kind)
    _name, fields = R.data_cells["cf kinds"][kind - FIRST_KIND]
    if fields[2]:
        L.m.call(fields[2], obj)
    L.ret(obj)


host_class("__NSCFType", "NSObject")


def _kind_of(R: Runtime, obj: int):
    st = R.state.get(obj)
    return R.data_cells["cf kinds"][st[1] - FIRST_KIND] if isinstance(st, tuple) and st and st[0] == "cf" else None


@method("__NSCFType", "isEqual:")
def _cf_equal(R, obj, sel):
    kind = _kind_of(R, obj)
    R.ret((R.m.call(kind[1][5], obj, R.x(2)) & 0xFF) if kind and kind[1][5] and _kind_of(R, R.x(2)) is kind else int(obj == R.x(2)))


@method("__NSCFType", "hash")
def _cf_hash(R, obj, sel):
    kind = _kind_of(R, obj)
    R.ret(R.m.call(kind[1][6], obj) if kind and kind[1][6] else obj)


@method("__NSCFType", "_cfTypeID")
def _cf_type(R, obj, sel):
    R.ret(R.state[obj][1])


@libc("_CFMZEnabled")
def _mac_catalyst(L):
    L.ret(0)


# ======================================================================= the system

@libc("kdebug_is_enabled", "kdebug_trace", "kdebug_trace_string", "os_variant_allows_internal_security_policies", "os_variant_has_internal_content",
      "os_variant_has_internal_diagnostics", "_AXGetClientForCurrentRequestUntrusted", "_AXSetClientIdentificationOverride",
      "NSUserAccentHasHardwareColor", "NSUserAccentColorGetHardwareAccentColorName", "_AXSPhotosensitiveMitigationEnabled",
      "_AXSIncreaseButtonLegibility", "_AXSFullKeyboardAccessEnabled", "_AXSCommandAndControlEnabled", "_AXSHoverTextEnabled",
      "AXAssistiveAccessEnabled", "CTFontCopySystemUIFontExcessiveLineHeightCharacterSet", "CTFontCopyTallestTextStyleLanguageForString",
      "CGColorSpaceIsHLGBased", "CGColorSpaceUsesITUR_2100TF", "CGColorSpaceIsPQBased", "CTParagraphStyleGetCompositionLanguageForLanguage")
def _no(L):
    L.ret(0)


@libc("abort_report_np")
def _abort_report(L):
    from .runtime import GuestExit

    L.flush_all()
    L.err.write(L.vformat(0) + b"\n")
    raise GuestExit(134)


@libc("CTGlyphInfoGetTypeID")
def _glyph_info(L):
    L.ret(0x4C47)


# ======================================================================= the system font

STYLES: Dict[str, Tuple[float, float]] = {                 # size and weight, as macOS has them
    "UICTFontTextStyleTitle0": (26.0, 0.0), "UICTFontTextStyleTitle1": (22.0, 0.0), "UICTFontTextStyleTitle2": (17.0, 0.0),
    "UICTFontTextStyleTitle3": (15.0, 0.0), "UICTFontTextStyleHeadline": (13.0, 0.4), "UICTFontTextStyleSubhead": (11.0, 0.0),
    "UICTFontTextStyleBody": (13.0, 0.0), "UICTFontTextStyleCallout": (12.0, 0.0), "UICTFontTextStyleFootnote": (10.0, 0.0),
    "UICTFontTextStyleFootnote2": (10.0, 0.0), "UICTFontTextStyleCaption1": (10.0, 0.0), "UICTFontTextStyleCaption2": (10.0, 0.23),
    "UICTFontTextStyleCaption3": (10.0, 0.0), "UICTFontTextStyleExtraLargeTitle": (36.0, 0.56), "UICTFontTextStyleExtraLargeTitle2": (28.0, 0.56)}
for _style in STYLES:
    data_provider("_kCTUIFontTextStyle" + _style[len("UICTFontTextStyle"):])(lambda R, t=_style: cg._string_cell(R, t))
for _size in ("XS", "S", "M", "L", "XL", "XXL", "XXXL", "AccessibilityM", "AccessibilityL", "AccessibilityXL", "AccessibilityXXL", "AccessibilityXXXL"):
    data_provider("_kCTFontContentSizeCategory" + _size)(lambda R, t=_size: cg._string_cell(R, "UICTContentSizeCategory" + t))
for _sym, _text in (("UIFontDesignTrait", "NSCTFontUIFontDesignTrait"), ("GradeTrait", "NSCTFontGradeTrait"), ("WidthTrait", "NSCTFontProportionTrait"),
                    ("LegibilityWeightAttribute", "NSCTFontLegibilityWeightAttribute"), ("DescriptorLanguageAttribute", "CTFontDescriptorLanguageAttribute"),
                    ("LanguageAwareLineHeightRatioAttribute", "CTFontLanguageAwareLineHeightRatioAttribute"),
                    *((f"UIFontDesign{d}", f"NSCTFontUIFontDesign{d}") for d in ("Default", "Serif", "Rounded", "Monospaced", "Compact", "CompactRounded",
                                                                                  "Soft", "CompactSoft"))):
    data_provider("_kCTFont" + _sym)(lambda R, t=_text: cg._string_cell(R, t))


def _number_cell(value: float):
    def cell(R: Runtime) -> int:
        at = R.m.alloc_data(8)
        R.m.write(at, struct.pack("<d", value))
        return at
    return cell


for _sym, _value in (("WeightUltraLight", -0.8), ("WeightThin", -0.6), ("WeightLight", -0.4), ("WeightRegular", 0.0), ("WeightMedium", 0.23),
                     ("WeightSemibold", 0.3), ("WeightBold", 0.4), ("WeightHeavy", 0.56), ("WeightBlack", 0.62),
                     ("WidthCompressed", -0.3), ("WidthCondensed", -0.2), ("WidthStandard", 0.0), ("WidthExpanded", 0.2)):
    data_provider("_kCTFont" + _sym)(_number_cell(_value))


def _weight(f: Face) -> float:
    return 0.4 if f.bold else 0.0


def _with_design(R: Runtime, d: dict) -> dict:
    """The system font in another design: monospaced, with serifs."""
    traits = d["extra"].get("NSCTFontTraitsAttribute")
    for k, v in (R.state.get(traits) or {}).values() if traits else ():
        if py_str(R, k) == "NSCTFontUIFontDesignTrait" and v:
            design, f = py_str(R, v), d["face"]
            family = "SF Mono" if design.endswith("Monospaced") else "Georgia" if design.endswith("Serif") else f.family
            d["face"] = Face(family, f.bold, f.italic)
    return d


def _new_descriptor(R: Runtime, d: dict) -> int:
    obj = R.alloc(R.host("NSFontDescriptor"))
    R.state[obj] = _with_design(R, d)
    return obj


@libc("CTFontDescriptorCreateWithTextStyleAndAttributes", "CTFontDescriptorCreateWithTextStyle")
def _style_descriptor(L):
    R = _R(L)
    size, weight = STYLES.get(py_str(R, L.arg(0)) if L.arg(0) else "", (13.0, 0.0))
    base = {"size": size, "face": Face(bold=weight >= 0.3), "extra": {}}
    L.ret(_new_descriptor(R, _from_attributes(R, L.arg(2), base) if L.stub_kind.endswith("Attributes") else base))


@libc("CTFontDescriptorGetTextStyleSize")
def _style_size(L):
    R = _R(L)
    size, weight = STYLES.get(py_str(R, L.arg(0)) if L.arg(0) else "", (13.0, 0.0))
    for at, value in ((L.arg(3), weight), (L.arg(4), size)):
        if at:
            L.m.write(at, struct.pack("<d", value))
    R.ret_d(size)


@libc("CTFontDescriptorCreateForUIType")
def _ui_descriptor(L):
    R, kind = _R(L), L.arg(0) & 0xFFFFFFFF
    L.ret(_new_descriptor(R, {"size": R.d(0) or 13.0, "face": Face("Menlo") if kind == 1 else Face(bold=kind in (3, 9, 101)), "extra": {}}))


@libc("CTFontDescriptorCreateWithAttributesAndOptions")
def _descriptor_options(L):
    L.ret(_new_descriptor(_R(L), _from_attributes(_R(L), L.arg(0))))


@libc("CTFontDescriptorCreateCopyWithSymbolicTraits")
def _descriptor_traits(L):
    R, value, mask = _R(L), L.arg(1), L.arg(2)
    d = _desc(R, L.arg(0))
    f = d["face"]
    family = "SF Mono" if value & mask & D_MONO and not f.mono else f.family
    L.ret(_descriptor(R, d["size"], Face(family, bool(value & D_BOLD) if mask & D_BOLD else f.bold, bool(value & D_ITALIC) if mask & D_ITALIC else f.italic),
                      d["extra"]))


@libc("CTFontDescriptorCreateCopyWithFeature", "CTFontDescriptorCreateCopyWithVariation")
def _descriptor_same(L):
    d = _desc(_R(L), L.arg(0))
    L.ret(_descriptor(_R(L), d["size"], d["face"], d["extra"]))


@libc("CTFontDescriptorCopyAttributes")
def _descriptor_all(L):
    R = _R(L)
    keys = dict.fromkeys(["NSFontNameAttribute", "NSFontSizeAttribute"] + list(_desc(R, L.arg(0))["extra"]))
    L.ret(new_dictionary(R, [(new_string(R, k), _attribute(R, L.arg(0), k)) for k in keys]))


@libc("CTFontDescriptorGetWeight", "CTFontGetWeight")
def _get_weight(L):
    R = _R(L)
    R.ret_d(_weight(_desc(R, L.arg(0))["face"] if "Descriptor" in L.stub_kind else font_face(R, L.arg(0))))


@libc("CTFontGetAccessibilityBoldWeightOfWeight")
def _bolder(L):
    R = _R(L)
    R.ret_d(min(R.d(0) + 0.23, 0.62))


@libc("CTFontDescriptorGetSymbolicTraits")
def _descriptor_get_traits(L):
    f = _desc(_R(L), L.arg(0))["face"]
    L.ret((D_BOLD if f.bold else 0) | (D_ITALIC if f.italic else 0) | (D_MONO if f.mono else 0))


@libc("CTFontDescriptorIsSystemUIFont", "CTFontIsSystemUIFont")
def _is_system(L):
    R = _R(L)
    f = _desc(R, L.arg(0))["face"] if "Descriptor" in L.stub_kind else font_face(R, L.arg(0))
    L.ret(int(f.family == Face().family))


@libc("CTFontGetClippingMetrics")
def _clipping(L):
    from .coretext import ASCENT, DESCENT

    size = font_of(_R(L), L.arg(0))[0]
    L.m.write(L.arg(1), struct.pack("<d", ASCENT * size))
    L.m.write(L.arg(2), struct.pack("<d", DESCENT * size))
    L.ret(1)


@libc("CTFontGetLanguageAwareOutsets")
def _outsets(L):
    for i in range(1, 5):
        L.m.write(L.arg(i), struct.pack("<d", 0.0))
    L.ret(0)


# ======================================================================= texts cut into pieces

@libc("CFStringTokenizerCreate")
def _tokenizer(L):
    """(allocator, string, CFRange range, options, locale)"""
    R = _R(L)
    text = py_str(R, L.arg(1)).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "surrogatepass")
    start, length, unit = L.arg(2), L.arg(3), L.arg(4) & 0xFF
    rx = {0: r"\w+", 1: r"[^.!?\n]*(?:[.!?]+\s*|\n+|$)", 2: r"[^\n]*(?:\n|$)", 3: r"\S+\s*", 4: r"\w+|\W+"}.get(unit, r"\w+")
    obj = R.alloc(R.host("__NSCFType"), 16)
    R.state[obj] = {"pieces": [(start + m.start(), m.end() - m.start()) for m in re.finditer(rx, text[start:start + length]) if m[0]], "at": -1}
    L.ret(obj)


@libc("CFStringTokenizerAdvanceToNextToken")
def _next_token(L):
    t = _R(L).state[L.arg(0)]
    t["at"] += 1
    L.ret(1 if t["at"] < len(t["pieces"]) else 0)


@libc("CFStringTokenizerGetCurrentTokenRange")
def _token_range(L):
    from .corefoundation import _ret_range

    t = _R(L).state[L.arg(0)]
    _ret_range(L, *(t["pieces"][t["at"]] if 0 <= t["at"] < len(t["pieces"]) else (0xFFFFFFFFFFFFFFFF, 0)))


# ======================================================================= dates

@libc("_CFDateFormatterCreateSkeletonFromTemplate")
def _skeleton(L):
    from .foundation_time import pattern_from_template

    R = _R(L)
    pattern = pattern_from_template(py_str(R, L.arg(0)))
    L.ret(new_string(R, "".join(c for c in re.sub(r"'[^']*'", "", pattern) if c.isalpha())))


@libc("_CFCalendarGetUnitsFromDateFormat")
def _units(L):
    text = re.sub(r"'[^']*'", "", py_str(_R(L), L.arg(0)))
    units = {"G": 2, "y": 4, "Y": 16384, "u": 4, "M": 8, "L": 8, "d": 16, "D": 16, "H": 32, "h": 32, "k": 32, "K": 32, "j": 32, "m": 64, "s": 128, "E": 512, "e": 512,
             "c": 512, "Q": 2048, "q": 2048, "W": 4096, "w": 8192, "S": 32768, "a": 32}
    value = 0
    for c in set(text):
        value |= units.get(c, 0)
    L.ret(value)


# ======================================================================= views, the way SwiftUI drives them

@method("NSView", "setFlipped:")
def _set_flipped(R, obj, sel):
    from .appkit import view

    view(R, obj).flipped = bool(R.x(2) & 0xFF)


@method("NSView", "_updateLayerGeometryFromView", "_updateLayerShadowFromView", "_updateLayerShadowColorFromView")
def _layer_follows(R, obj, sel):
    pass                                                   # (it does so whenever it is drawn: coreanimation.fit)


@method("NSView", "ignoreHitTest", "setIgnoreHitTest:")
def _ignore_hits(R, obj, sel):
    if sel[0] == "s":
        R.state[("ignores-hits", obj)] = bool(R.x(2) & 0xFF)
    else:
        R.ret(int(R.state.get(("ignores-hits", obj), False)))


@method("NSView", "_nextResponderForEvent:")
def _next_for_event(R, obj, sel):
    R.ret(R.send(obj, "nextResponder"))


@method("NSView", "measureMin:max:ideal:", "measureMin:max:ideal:stretchingPriority:")
def _measure(R, obj, sel):
    """How small, how large and how it would like to be: what its constraints and its content say."""
    from .appkit import view
    from .autolayout import fitting_size, intrinsic_size, priority_of

    v = view(R, obj)
    w, h = intrinsic_size(R, v)
    fit = fitting_size(R, obj)
    ideal = (w if w >= 0 else fit[0], h if h >= 0 else fit[1])
    stretch = R.f(0) if sel.endswith("Priority:") else 250.0
    firm, hug = (tuple(priority_of(v, kind, axis) for axis in "hv") for kind in ("resist", "hug"))
    least = tuple((ideal[i] if (w, h)[i] >= 0 and firm[i] > 500 else fit[i] if (w, h)[i] < 0 else 0.0) for i in range(2))
    most = tuple((ideal[i] if (w, h)[i] >= 0 and hug[i] > max(stretch, 250.0) else 1.7976931348623157e308) for i in range(2))
    for at, size in ((R.x(2), least), (R.x(3), most), (R.x(4), ideal)):
        if at:
            R.m.write(at, struct.pack("<2d", *size))


host_class("_NSViewGeometryObserver", "NSObject")


@method("NSView", "_observerForChangesInGeometryInWindow:")
def _observe_geometry(R, obj, sel):
    """The block hears when the view gets another place in its window (until the observer is gone)."""
    token = R.alloc(R.host("_NSViewGeometryObserver"))
    R.data_cells.setdefault("geometry observers", {})[token] = (obj, R.send(R.x(2), "copy"))      # type: ignore[index]
    R.ret(token)


@method("_NSViewGeometryObserver", "dealloc")
def _observer_gone(R, obj, sel):
    R.data_cells.get("geometry observers", {}).pop(obj, None)                                        # type: ignore[union-attr]


def _geometry_changed(R: Runtime, v, _old) -> None:
    watched = R.data_cells.get("geometry observers")
    if not watched:
        return
    from .appkit import within
    from .objc import call_block

    for token, (obj, block) in list(watched.items()):                                               # type: ignore[union-attr]
        if token in watched and within(R, obj, v.obj):                                              # type: ignore[operator]
            call_block(R, block, obj)


FRAME_HOOKS.append(_geometry_changed)


@method("NSApplication", "_shouldLoadMainNibNamed:", "_shouldLoadMainStoryboardNamed:")
def _loads_main(R, obj, sel):
    R.ret(1)


@method("NSApplication", "markAppLaunchComplete", "startedTest:", "finishedTest:extraResults:", "failedTest:withFailure:")
@classmethod_("NSMenu", "_setAlwaysCallDelegateBeforeSidebandUpdaters:", "_setAlwaysInstallWindowTabItems:")
@classmethod_("NSDocumentController", "_setUsingModernDocuments:")
def _noted(R, obj, sel):
    pass


@method("NSAppearance", "appearanceByApplyingTintColor:")
def _tinted(R, obj, sel):
    R.ret(obj)


@method("NSView", "clipsToBounds", "setClipsToBounds:")
def _clips(R, obj, sel):
    from .appkit import view

    v = view(R, obj)
    if sel[0] == "c":
        R.ret(int(v.clips))
    elif v.kind != "clip":
        v.clips = bool(R.x(2) & 0xFF)

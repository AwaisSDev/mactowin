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
      "CTParagraphStyleGetCompositionLanguageForLanguage", "CVDisplayLinkSetPaused")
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


def _priority(R: Runtime, obj: int, kind: str, axis: int) -> float:
    d = R.send(obj, f"content{kind}PriorityForOrientation:", axis, full=True)[2][0]
    return struct.unpack("<f", struct.pack("<d", d)[:4])[0]


@method("NSView", "measureMin:max:ideal:", "measureMin:max:ideal:stretchingPriority:")
def _measure(R, obj, sel):
    """How small, how large and how it would like to be: what its constraints and its content say."""
    from .appkit import view
    from .autolayout import fitting_size, intrinsic_size

    outs = R.x(2), R.x(3), R.x(4)
    stretch = max(250.0, R.f(0)) if sel.endswith("Priority:") else 250.0
    size = intrinsic_size(R, view(R, obj))
    fit = fitting_size(R, R.state.get(("hosted", obj), 0) or obj) if min(size) < 0 else (0.0, 0.0)
    least, ideal, most = [], [], []
    for axis in range(2):
        like = size[axis]
        if like >= 0:
            least.append(like if _priority(R, obj, "CompressionResistance", axis) >= 500 else 0.0)
            ideal.append(like)
            most.append(like if _priority(R, obj, "Hugging", axis) > stretch else 1.7976931348623157e308)
        else:
            least.append(fit[axis])
            ideal.append(fit[axis])
            most.append(1.7976931348623157e308)
    for at, values in zip(outs, (least, most, ideal)):
        if at:
            R.m.write(at, struct.pack("<2d", *values))


# the view around one that a program brings into SwiftUI
host_class("_NSConstraintBasedLayoutHostingView", "NSView")


@method("_NSConstraintBasedLayoutHostingView", "initWithHostedView:")
def _init_hosting(R, obj, sel):
    from .appkit import view

    hosted = R.x(2)
    view(R, obj)                                           # (not through -initWithFrame:, which its subclass does not have)
    if hosted:
        R.send(obj, "setHostedView:", hosted)
    R.ret(obj)


@method("_NSConstraintBasedLayoutHostingView", "hostedView")
def _hosted(R, obj, sel):
    R.ret(R.state.get(("hosted", obj), 0))


@method("_NSConstraintBasedLayoutHostingView", "setHostedView:")
def _set_hosted(R, obj, sel):
    from .appkit import view

    old, new = R.state.get(("hosted", obj), 0), R.x(2)
    if old == new:
        return
    R.state[("hosted", obj)] = new
    if old and view(R, old).superview == obj:
        R.send(old, "removeFromSuperview")
    if new:
        R.send(obj, "addSubview:", new)


@method("_NSConstraintBasedLayoutHostingView", "willRemoveSubview:")
def _hosted_leaves(R, obj, sel):
    if R.state.get(("hosted", obj)) == R.x(2):
        R.state[("hosted", obj)] = 0


@method("_NSConstraintBasedLayoutHostingView", "sizeThatFits:")
@method("_NSConstraintBasedLayoutHostingView", "_layoutSizeThatFits:fixedAxes:")
def _hosting_fits(R, obj, sel):
    from .autolayout import fitting_size

    R.ret_d(*fitting_size(R, R.state.get(("hosted", obj), 0) or obj))


@method("_NSConstraintBasedLayoutHostingView", "_baselineOffsetsAtSize:")
def _hosting_baselines(R, obj, sel):
    hosted = R.state.get(("hosted", obj), 0)
    R.ret_d(*(R.send(hosted, name, float_result=True) if hosted and R.responds(hosted, name) else 0.0
              for name in ("firstBaselineOffsetFromTop", "lastBaselineOffsetFromBottom")))


@method("_NSConstraintBasedLayoutHostingView", "_layoutHeightDependsOnWidth", "_informContainerThatSubviewsNeedUpdateConstraints",
        "_intrinsicContentSizeInvalidatedForChildView:", "_layoutMetricsInvalidatedForHostedView", "constraintsDidChangeInEngine:")
def _hosting_nothing(R, obj, sel):
    R.ret(0)


@method("_NSConstraintBasedLayoutHostingView", "sizeToFit")
def _hosting_to_fit(R, obj, sel):
    w, h = R.send(obj, "fittingSize", full=True)[2][:2]
    R.send(obj, "setFrameSize:", fargs=(w, h))


@method("NSView", "computedSafeAreaInsets")
def _safe_area(R, obj, sel):
    R.ret_d(*R.send(obj, "safeAreaInsets", full=True)[2])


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
    from .appkit import view, within
    from .objc import call_block

    for token, (obj, block) in list(watched.items()):                                               # type: ignore[union-attr]
        if token in watched and (obj == v.obj or within(R, view(R, obj), v.obj)):                   # type: ignore[operator]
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


# ======================================================================= odds and ends

@libc("CALayerGetSuperlayer")
def _superlayer(L):
    L.ret(_R(L).send(L.arg(0), "superlayer") if L.arg(0) else 0)


@libc("CGImageGetHeadroom", "CGImageGetContentHeadroom")
def _headroom(L):
    _R(L).ret_f(1.0)


@libc("$ss15__VaListBuilderC14deallocStorage9wordCount7storageySi_SpySiGtF")
def _va_list_done(L):
    L.free_(L.arg(1))


@method("NSImage", "accessibilityDescription", "_defaultAccessibilityDescription")
def _image_description(R, obj, sel):
    from .appkit_extras import bag_value

    R.ret(bag_value(R, obj, "accessibilityDescription"))


# ======================================================================= paragraph styles' newer half

_MORE = ("compositionLanguage", "fullyJustified", "spansAllLines", "secondaryLineBreakMode", "horizontalAlignment")


@method("NSParagraphStyle", *_MORE)
def _paragraph_more(R, obj, sel):
    R.ret(R.state.get(("props", obj), {}).get(sel, (0, 0.0))[0])


@method("NSMutableParagraphStyle", *(f"set{n[0].upper()}{n[1:]}:" for n in _MORE))
def _paragraph_set(R, obj, sel):
    from .textlayout import CENTER, LEFT, NATURAL, RIGHT

    name = sel[3].lower() + sel[4:-1]
    bag = R.state.setdefault(("props", obj), {})
    bag[name] = (R.x(2) & 0xFF if name in ("fullyJustified", "spansAllLines") else R.x(2), 0.0)
    if name == "horizontalAlignment":
        bag["alignment"] = ({2: LEFT, 3: RIGHT, 4: CENTER}.get(R.x(2), NATURAL), 0.0)


@classmethod_("NSValue", "valueWithCAColorMatrix:")
def _color_matrix(R, cls, sel):
    """(the matrix, twenty floats, is handed over by its address)"""
    obj = R.alloc(R.host("NSValue"))
    R.state[obj] = ("CAColorMatrix", bytes(R.m.read(R.x(2), 80)))
    R.ret(obj)


@method("NSView", "maskView")
def _mask_view(R, obj, sel):
    """The view whose layer is the mask of this one's."""
    layer = R.send(obj, "layer")
    mask = R.send(layer, "mask") if layer else 0
    R.ret(R.send(mask, "delegate") if mask else 0)

"""An Objective-C runtime for emulated macOS programs (Apple's arm64 ABI).

Compiled Objective-C code keeps its classes in Mach-O sections (__objc_classlist, __objc_catlist,
__objc_selrefs...) and calls the runtime: objc_msgSend, ARC entry points (objc_retain,
objc_storeStrong...), property helpers and so on. This module reads those classes, dispatches
messages and implements the runtime functions.

Classes come from two places:
- guest classes, compiled into the program (their methods are ARM code), and
- host classes, implemented in Python (Foundation and AppKit, see foundation.py and appkit.py).
Host classes get real class_t structures in emulated memory, so compiled code can subclass them,
reference them (_OBJC_CLASS_$_NSWindow) and send them messages like any other class.

objc_msgSend is a tail call, as in Apple's runtime: for a guest method the stub jumps straight to
the method's code with every register untouched.
"""

from __future__ import annotations

import os
import re
import struct
import sys
from typing import Callable, Dict, List, Optional, Tuple

from ..util import MacLayerError
from . import containers, garbage
from .containers import Items, Table
from .libsystem import libc

# ---------------------------------------------------------------------------- host class registry
_HOST_CLASSES: Dict[str, dict] = {}          # name -> {"super": name|None, "size": int}
_HOST_METHODS: Dict[Tuple[str, bool], Dict[str, Callable]] = {}   # (class, is_meta) -> sel -> fn


def host_class(name: str, superclass: Optional[str] = "NSObject", size: int = 0) -> None:
    """Declare a class implemented in Python (size: instance bytes beyond the superclass's)."""
    import sys

    module = sys._getframe(1).f_globals.get("__name__", "")   # which framework: for the SDK's .tbd files
    _HOST_CLASSES[name] = {"super": superclass, "size": size, "module": module.rsplit(".", 1)[-1]}


host_class("Protocol", "NSObject")


def method(cls: str, *selectors: str):
    """Decorator: implement instance methods of a host class. fn(R, self, sel_name)."""
    def deco(fn):
        for s in selectors:
            _HOST_METHODS.setdefault((cls, False), {})[s] = fn
        return fn
    return deco


def classmethod_(cls: str, *selectors: str):
    """Decorator: implement class methods of a host class. fn(R, cls_addr, sel_name)."""
    def deco(fn):
        for s in selectors:
            _HOST_METHODS.setdefault((cls, True), {})[s] = fn
        return fn
    return deco


host_class("NSObject", None, 8)   # just isa


_SHARED, _PLAIN, _NOTHING = (Items, Table), (list, dict), object()


class ObjectState(dict):
    """Python state of host objects, by address. A collection object the program made itself (Swift's
    bridged arrays and dictionaries, NSArray subclasses) has none: asking for it reads the collection
    through its own messages, so Foundation and AppKit code reading R.state works on those too."""

    _KINDS = ("NSArray", "NSDictionary", "NSSet")

    def __init__(self, runtime):
        super().__init__()
        self.R = runtime
        self.reading = set()

    def __setitem__(self, obj, value):
        old = dict.get(self, obj)
        if type(old) in _SHARED and old.laid:
            old.take_back()
        if type(value) in _SHARED and value.obj != obj:    # (it knows whose elements it is about: another object needs its own)
            if value.laid:
                value.refresh()
            value = dict(value) if isinstance(value, dict) else list(value)
        if type(value) in _PLAIN and type(obj) is int:
            shared = containers.adopt(self.R, obj, value)
            value = value if shared is None else shared
        dict.__setitem__(self, obj, value)

    def pop(self, obj, *default):
        old = self.known(obj)
        if type(old) in _SHARED and old.laid:
            old.take_back()
        return dict.pop(self, obj, *default)

    def known(self, obj):
        """What there is about an object, without asking the program for the contents of a collection of its own."""
        v = dict.get(self, obj)
        if type(v) in _SHARED and v.laid:
            v.refresh()
        elif v is None and type(obj) is int and obj:
            v = self._foreign(obj, True)
        return v

    def __getitem__(self, key):
        v = dict.get(self, key, _NOTHING)
        if v is _NOTHING:
            return self.__missing__(key)
        if type(v) in _SHARED and v.laid:
            v.refresh()
        return v

    def reload(self) -> None:
        """The program's memory was put back as it had been (see forking): read the elements that are there again."""
        for v in list(self.values()):
            if type(v) in _SHARED and v.laid:
                self.R.m.put_u64(v.obj + 8, containers.LAID | containers.CHANGED)

    def _foreign(self, obj, own_only: bool = False):
        if not isinstance(obj, int) or obj < 0x1000 or obj in self.reading:
            return None
        R = self.R
        try:
            c = R.class_of(obj)
        except Exception:  # noqa: BLE001 - not an object
            return None
        if c.name in containers.SHARED and R.sending is not None and R.sending.kinds:
            v = containers.found(R, obj, c.name)
            dict.__setitem__(self, obj, v)
            return v
        if own_only or not c.guest:
            return None
        kind = next((k for k in self._KINDS if R.is_kind(obj, k)), None)
        if kind is None:
            return None
        self.reading.add(obj)
        try:
            if kind == "NSArray":
                return [R.send(obj, "objectAtIndex:", i) for i in range(R.send(obj, "count"))]
            from .foundation import py_value

            keys = []
            e = R.send(obj, "keyEnumerator" if kind == "NSDictionary" else "objectEnumerator")
            while e:
                k = R.send(e, "nextObject")
                if not k:
                    break
                keys.append(k)
            if kind == "NSSet":
                return {py_value(R, k): k for k in keys}
            return {py_value(R, k): (k, R.send(obj, "objectForKey:", k)) for k in keys}
        except Exception:  # noqa: BLE001 - not readable that way: no state
            return None
        finally:
            self.reading.discard(obj)

    def get(self, key, default=None):
        v = dict.get(self, key, _NOTHING)
        if v is _NOTHING:
            found = self._foreign(key)
            return default if found is None else found
        if type(v) in _SHARED and v.laid:
            v.refresh()
        return v

    def __missing__(self, key):
        found = self._foreign(key)
        if found is None:
            raise KeyError(key)
        return found

    def setdefault(self, key, default=None):
        if dict.__contains__(self, key):
            return self[key]
        found = self._foreign(key)
        if found is not None:
            return found          # a snapshot: the program's collection itself is not changed
        self[key] = default
        return dict.__getitem__(self, key)


# fn(R, obj, cls, sel) -> True when it answered a message no class implements (registers hold the call)
_FALLBACKS: List[Callable] = []


# fn(R, obj, cls, sel) -> whether a fallback would answer this message (for respondsToSelector:)
RESPONDERS: List[Callable] = []


def message_fallback(fn):
    _FALLBACKS.append(fn)
    return fn


# framework NSString constants whose names don't say they are data, or whose values aren't their names
KNOWN_STRING_CONSTANTS = {
    "_kAXTrustedCheckOptionPrompt": "AXTrustedCheckOptionPrompt",
    **{f"_kCAMediaTimingFunction{k}": v for k, v in {
        "Linear": "linear", "EaseIn": "easeIn", "EaseOut": "easeOut", "EaseInEaseOut": "easeInEaseOut",
        "Default": "default"}.items()},
    **{f"_kCAFillMode{k}": k[0].lower() + k[1:] for k in ("Forwards", "Backwards", "Both", "Removed")},
    "_kCFHTTPVersion1_0": "HTTP/1.0", "_kCFHTTPVersion1_1": "HTTP/1.1", "_kCFHTTPVersion2_0": "HTTP/2.0",
    "_kCGImagePropertyPixelHeight": "PixelHeight", "_kCGImagePropertyPixelWidth": "PixelWidth",
    "_kUTTagClassFilenameExtension": "public.filename-extension", "_kUTTagClassMIMEType": "public.mime-type",
    "_kUTTagClassNSPboardType": "com.apple.nspboard-type", "_kUTTagClassOSType": "com.apple.ostype",
    "_NSURLFileResourceTypeNamedPipe": "NSURLFileResourceTypeNamedPipe",
    "_NSURLFileResourceTypeSocket": "NSURLFileResourceTypeSocket",
    "_NSURLFileResourceTypeSymbolicLink": "NSURLFileResourceTypeSymbolicLink",
    "_NSStreamNetworkServiceTypeVoIP": "kCFStreamNetworkServiceTypeVoIP",
    "_NSStreamNetworkServiceTypeVideo": "kCFStreamNetworkServiceTypeVideo",
    "_NSStreamNetworkServiceTypeVoice": "kCFStreamNetworkServiceTypeVoice",
    "_NSStreamNetworkServiceTypeBackground": "kCFStreamNetworkServiceTypeBackground",
    "_NSStreamNetworkServiceTypeCallSignaling": "kCFStreamNetworkServiceTypeCallSignaling",
    "_NSUserActivityTypeBrowsingWeb": "NSUserActivityTypeBrowsingWeb",
    "_NSAppleScriptErrorRange": "NSAppleScriptErrorRange", "_NSPasteboardTypeRuler": "com.apple.cocoa.pasteboard.ruler",
    **{f"_NSCalendarIdentifier{k}": v for k, v in {
        "Gregorian": "gregorian", "ISO8601": "iso8601", "Buddhist": "buddhist", "Chinese": "chinese",
        "Coptic": "coptic", "EthiopicAmeteMihret": "ethiopic", "EthiopicAmeteAlem": "ethiopic-amete-alem",
        "Hebrew": "hebrew", "Indian": "indian", "Islamic": "islamic", "IslamicCivil": "islamic-civil",
        "IslamicTabular": "islamic-tbla", "IslamicUmmAlQura": "islamic-umalqura", "Japanese": "japanese",
        "Persian": "persian", "RepublicOfChina": "roc"}.items()},
    "_NSGregorianCalendar": "gregorian", "_NSISO8601Calendar": "iso8601",
    "_NSLocaleIdentifier": "locale:", "_NSLocaleLanguageCode": "kCFLocaleLanguageCodeKey",
    "_NSLocaleCountryCode": "kCFLocaleCountryCodeKey", "_NSLocaleScriptCode": "kCFLocaleScriptCodeKey",
    "_NSLocaleCalendar": "kCFLocaleCalendarKey", "_NSLocaleDecimalSeparator": "kCFLocaleDecimalSeparatorKey",
    "_NSLocaleGroupingSeparator": "kCFLocaleGroupingSeparatorKey", "_NSLocaleCurrencySymbol": "kCFLocaleCurrencySymbolKey",
    "_NSLocaleCurrencyCode": "kCFLocaleCurrencyCodeKey", "_NSLocaleUsesMetricSystem": "kCFLocaleUsesMetricSystemKey",
    "_NSLocaleMeasurementSystem": "kCFLocaleMeasurementSystemKey", "_NSLocaleVariantCode": "kCFLocaleVariantCodeKey",
    "_NSLocaleExemplarCharacterSet": "kCFLocaleExemplarCharacterSetKey",
    "_NSLocaleCollationIdentifier": "collation", "_NSLocaleCollatorIdentifier": "kCFLocaleCollatorIdentifierKey",
    "_NSLocaleQuotationBeginDelimiterKey": "kCFLocaleQuotationBeginDelimiterKey",
    "_NSLocaleQuotationEndDelimiterKey": "kCFLocaleQuotationEndDelimiterKey",
    "_NSLocaleAlternateQuotationBeginDelimiterKey": "kCFLocaleAlternateQuotationBeginDelimiterKey",
    "_NSLocaleAlternateQuotationEndDelimiterKey": "kCFLocaleAlternateQuotationEndDelimiterKey",
    "_CADynamicRangeAutomatic": "automatic", "_CADynamicRangeStandard": "standard",
    "_CADynamicRangeConstrainedHigh": "constrainedHigh", "_CADynamicRangeHigh": "high",
    "_CAToneMapModeAutomatic": "automatic", "_CAToneMapModeNever": "never", "_CAToneMapModeIfSupported": "ifSupported",
    "_kCACornerCurveContinuous": "continuous", "_kCACornerCurveCircular": "circular",
    **{f"_kCA{group}{k}": k[0].lower() + k[1:] for group, names in {
        "Gravity": "Center Top Bottom Left Right TopLeft TopRight BottomLeft BottomRight Resize ResizeAspect ResizeAspectFill",
        "Filter": "Nearest Linear Trilinear GaussianBlur ColorMatrix ColorHueRotate ColorSaturate ColorBrightness ColorContrast ColorInvert ColorMonochrome "
                  "LuminanceToAlpha AlphaThreshold AverageColor Box Curves LuminanceCurveMap MultiplyColor VariableBlur VibrantColorMatrix InputAlphaValues "
                  "InputAmount InputAngle InputBias InputBlueValues InputColor InputColorMatrix InputDither InputGreenValues InputHardEdges "
                  "InputNormalizeEdges InputPremultipliedValues InputRadius InputRedValues InputValues",
        "ContentsScaling": "Stretch Repeat", "LineCap": "Butt Round Square", "LineJoin": "Miter Round Bevel",
        "Alignment": "Natural Left Right Center Justified", "Truncation": "None Start End Middle",
        "GradientLayer": "Axial Radial Conic", "Transition": "Fade MoveIn Push Reveal FromRight FromLeft FromTop FromBottom",
        "Animation": "Linear Discrete Paced Cubic CubicPaced", "Scroll": "None Vertically Horizontally Both",
        "Transaction": "AnimationDuration DisableActions AnimationTimingFunction CompletionBlock",
        "ValueFunction": "RotateX RotateY RotateZ Scale ScaleX ScaleY ScaleZ Translate TranslateX TranslateY TranslateZ",
        "EmitterLayer": "Point Line Rectangle Cuboid Circle Sphere Points Outline Surface Volume Unordered OldestFirst "
                        "OldestLast BackToFront Additive"}.items() for k in names.split()},
    "_kCAFillRuleNonZero": "non-zero", "_kCAFillRuleEvenOdd": "even-odd", "_kCATransition": "transition",
    "_kCAOnOrderIn": "onOrderIn", "_kCAOnOrderOut": "onOrderOut", "_kCAAnimationRotateAuto": "auto",
    "_kCAAnimationRotateAutoReverse": "auto-reverse", "_kCAContentsFormatRGBA8Uint": "RGBA8",
    "_kCAContentsFormatA8": "A8", "_kCAContentsFormatAutomatic": "Automatic", "_kCALayerContentsSwizzleRGBA": "RGBA", "_kCALayerContentsSwizzleAAAA": "AAAA",
    "_NSTextEncapsulationAttributeName": "NSTextEncapsulation", "_NSLanguageIdentifierAttributeName": "NSLanguage",
    "_kCAContentsFormatRGBA16Float": "RGBAh", "_kCAContentsFormatGray8Uint": "Gray8",
    "_NSGeneralPboard": "Apple CFPasteboard general", "_NSFindPboard": "Apple CFPasteboard find",
    "_NSFontPboard": "Apple CFPasteboard font", "_NSRulerPboard": "Apple CFPasteboard ruler",
    "_NSDragPboard": "Apple CFPasteboard drag",
    "_NSCalibratedRGBColorSpace": "NSCalibratedRGBColorSpace", "_NSDeviceRGBColorSpace": "NSDeviceRGBColorSpace",
    "_NSDeviceWhiteColorSpace": "NSDeviceWhiteColorSpace", "_NSCalibratedWhiteColorSpace": "NSCalibratedWhiteColorSpace",
    "_NSDeviceCMYKColorSpace": "NSDeviceCMYKColorSpace", "_NSNamedColorSpace": "NSNamedColorSpace",
    "_NSPatternColorSpace": "NSPatternColorSpace", "_NSCustomColorSpace": "NSCustomColorSpace",
    "_NSDeviceBlackColorSpace": "NSDeviceBlackColorSpace", "_NSCalibratedBlackColorSpace": "NSCalibratedBlackColorSpace",
    "_NSDeviceResolution": "NSDeviceResolution", "_NSDeviceIsScreen": "NSDeviceIsScreen",
    "_NSDeviceSize": "NSDeviceSize", "_NSDeviceColorSpaceName": "NSDeviceColorSpaceName",
    "_NSDeviceBitsPerSample": "NSDeviceBitsPerSample", "_NSDeviceIsPrinter": "NSDeviceIsPrinter",
    "_NSImageCurrentFrame": "NSImageCurrentFrame", "_NSImageCurrentFrameDuration": "NSImageCurrentFrameDuration",
    "_NSImageFrameCount": "NSImageFrameCount", "_NSImageHintInterpolation": "NSImageHintInterpolation",
    "_NSFileHFSCreatorCode": "NSFileHFSCreatorCode", "_NSFileHFSTypeCode": "NSFileHFSTypeCode",
    "_NSPrintHeaderAndFooter": "NSPrintHeaderAndFooter", "_NSFontTextStyleBody": "UICTFontTextStyleBody",
    "_NSProgressKindFile": "NSProgressKindFile", "_NSProgressFileOperationKindDownloading": "NSProgressFileOperationKindDownloading",
    "_NSURLAuthenticationMethodServerTrust": "NSURLAuthenticationMethodServerTrust",
    "_NSURLAuthenticationMethodHTTPBasic": "NSURLAuthenticationMethodHTTPBasic",
    "_NSURLAuthenticationMethodHTTPDigest": "NSURLAuthenticationMethodHTTPDigest",
    "_NSURLAuthenticationMethodClientCertificate": "NSURLAuthenticationMethodClientCertificate",
    "_NSURLAuthenticationMethodNTLM": "NSURLAuthenticationMethodNTLM",
    "_NSURLAuthenticationMethodNegotiate": "NSURLAuthenticationMethodNegotiate",
    "_NSSharingServiceNameComposeEmail": "com.apple.share.Mail.compose",
    "_NSTouchBarItemIdentifierFlexibleSpace": "NSTouchBarItemIdentifierFlexibleSpace",
    "_NSTouchBarItemIdentifierFixedSpaceSmall": "NSTouchBarItemIdentifierFixedSpaceSmall",
    "_NSTouchBarItemIdentifierFixedSpaceLarge": "NSTouchBarItemIdentifierFixedSpaceLarge",
    "_NSTouchBarItemIdentifierOtherItemsProxy": "NSTouchBarItemIdentifierOtherItemsProxy",
    "_NSTouchBarItemIdentifierCharacterPicker": "NSTouchBarItemIdentifierCharacterPicker",
    "_NSPasteboardNameGeneral": "Apple CFPasteboard general", "_NSPasteboardNameFind": "Apple CFPasteboard find",
    "_NSPasteboardNameDrag": "Apple CFPasteboard drag", "_NSPasteboardNameFont": "Apple CFPasteboard font",
    "_NSPasteboardNameRuler": "Apple CFPasteboard ruler",
    "_NSImageNameStopProgressTemplate": "NSStopProgressTemplate",
    "_NSImageNameStopProgressFreestandingTemplate": "NSStopProgressFreestandingTemplate",
    "_NSImageNameRefreshTemplate": "NSRefreshTemplate", "_NSImageNameAddTemplate": "NSAddTemplate",
    "_NSImageNameRemoveTemplate": "NSRemoveTemplate", "_NSImageNameActionTemplate": "NSActionTemplate",
    "_NSImageNameShareTemplate": "NSShareTemplate", "_NSImageNameRevealFreestandingTemplate": "NSRevealFreestandingTemplate",
    "_NSFileOwnerAccountID": "NSFileOwnerAccountID", "_NSFileGroupOwnerAccountID": "NSFileGroupOwnerAccountID",
    "_NSPasteboardTypeString": "public.utf8-plain-text", "_NSPasteboardTypeURL": "public.url",
    "_NSPasteboardTypeFileURL": "public.file-url", "_NSPasteboardTypePNG": "public.png",
    "_NSPasteboardTypeTIFF": "public.tiff", "_NSPasteboardTypeRTF": "public.rtf", "_NSPasteboardTypeRTFD": "com.apple.flat-rtfd",
    "_NSPasteboardTypeHTML": "public.html", "_NSPasteboardTypePDF": "com.adobe.pdf",
    "_NSPasteboardTypeTabularText": "public.utf8-tab-separated-values-text", "_NSPasteboardTypeColor": "com.apple.cocoa.pasteboard.color",
    "_NSPasteboardTypeFont": "com.apple.cocoa.pasteboard.character-formatting",
    "_NSPasteboardTypeSound": "com.apple.cocoa.pasteboard.sound",
    "_NSPasteboardTypeMultipleTextSelection": "com.apple.cocoa.pasteboard.multiple-text-selection",
    "_NSStringPboardType": "NSStringPboardType", "_NSRTFPboardType": "NeXT Rich Text Format v1.0 pasteboard type",
    "_NSHTMLPboardType": "Apple HTML pasteboard type", "_NSPDFPboardType": "Apple PDF pasteboard type",
    "_NSColorPboardType": "NSColor pasteboard type", "_NSFilenamesPboardType": "NSFilenamesPboardType",
    "_NSURLPboardType": "Apple URL pasteboard type", "_NSTIFFPboardType": "NeXT TIFF v4.0 pasteboard type",
    "_NSFontNameAttribute": "NSFontNameAttribute", "_NSFontFamilyAttribute": "NSFontFamilyAttribute",
    "_NSFontSizeAttribute": "NSFontSizeAttribute", "_NSFontFaceAttribute": "NSFontFaceAttribute",
    "_NSFontVisibleNameAttribute": "NSFontVisibleNameAttribute", "_NSFontTraitsAttribute": "NSCTFontTraitsAttribute",
    "_NSFontSymbolicTrait": "NSCTFontSymbolicTrait", "_NSFontWeightTrait": "NSCTFontWeightTrait",
    "_NSFontCharacterSetAttribute": "NSCTFontCharacterSetAttribute", "_NSFontCascadeListAttribute":
    "NSCTFontCascadeListAttribute", "_NSFontFeatureSettingsAttribute": "NSCTFontFeatureSettingsAttribute",
    "_NSFontFixedAdvanceAttribute": "NSCTFontFixedAdvanceAttribute", "_NSFontMatrixAttribute": "NSCTFontMatrixAttribute",
    "_NSPlainTextDocumentType": "NSPlainText", "_NSRTFTextDocumentType": "NSRTF",
    "_NSRTFDTextDocumentType": "NSRTFD", "_NSHTMLTextDocumentType": "NSHTML",
    "_NSDocumentTypeDocumentAttribute": "DocumentType", "_NSDocumentTypeDocumentOption": "DocumentType",
    "_NSCharacterEncodingDocumentAttribute": "CharacterEncoding",
    "_NSCharacterEncodingDocumentOption": "CharacterEncoding", "_NSBaseURLDocumentOption": "BaseURL",
    "_NSDefaultAttributesDocumentAttribute": "DefaultAttributes",
    "_NSDefaultAttributesDocumentOption": "DefaultAttributes",
    "_NSTextEncodingNameDocumentOption": "TextEncodingName",
    "_NSFontAttributeName": "NSFont", "_NSForegroundColorAttributeName": "NSColor",
    "_NSBackgroundColorAttributeName": "NSBackgroundColor", "_NSParagraphStyleAttributeName": "NSParagraphStyle",
    "_NSKernAttributeName": "NSKern", "_NSUnderlineStyleAttributeName": "NSUnderline",
    "_NSUnderlineColorAttributeName": "NSUnderlineColor", "_NSStrikethroughStyleAttributeName": "NSStrikethrough",
    "_NSStrikethroughColorAttributeName": "NSStrikethroughColor", "_NSLinkAttributeName": "NSLink",
    "_NSBaselineOffsetAttributeName": "NSBaselineOffset", "_NSShadowAttributeName": "NSShadow",
    "_NSToolTipAttributeName": "NSToolTip", "_NSAttachmentAttributeName": "NSAttachment",
    "_NSObliquenessAttributeName": "NSObliqueness", "_NSStrokeWidthAttributeName": "NSStrokeWidth",
    "_NSStrokeColorAttributeName": "NSStrokeColor", "_NSCursorAttributeName": "NSCursor",
    "_NSLigatureAttributeName": "NSLigature", "_NSExpansionAttributeName": "NSExpansion",
    "_NSSuperscriptAttributeName": "NSSuperScript", "_NSLanguageIdentifierAttributeName": "NSLanguage",
    "_NSAppearanceNameAqua": "NSAppearanceNameAqua", "_NSAppearanceNameDarkAqua": "NSAppearanceNameDarkAqua",
    "_NSAppearanceNameVibrantLight": "NSAppearanceNameVibrantLight",
    "_NSAppearanceNameVibrantDark": "NSAppearanceNameVibrantDark",
    "_NSModalPanelRunLoopMode": "NSModalPanelRunLoopMode", "_NSEventTrackingRunLoopMode": "NSEventTrackingRunLoopMode",
    "_NSFileTypeDirectory": "NSFileTypeDirectory", "_NSFileTypeRegular": "NSFileTypeRegular",
    "_NSFileTypeSymbolicLink": "NSFileTypeSymbolicLink", "_NSFileSize": "NSFileSize",
    "_NSFileModificationDate": "NSFileModificationDate", "_NSFileCreationDate": "NSFileCreationDate",
    "_NSFileType": "NSFileType", "_NSFilePosixPermissions": "NSFilePosixPermissions",
    "_NSFileOwnerAccountName": "NSFileOwnerAccountName", "_NSFileSystemFreeSize": "NSFileSystemFreeSize",
    "_NSFileSystemSize": "NSFileSystemSize", "_NSFileExtensionHidden": "NSFileExtensionHidden",
    "_NSFileImmutable": "NSFileImmutable", "_NSFileProtectionKey": "NSFileProtectionKey",
    "_NSUnderlyingErrorKey": "NSUnderlyingError", "_NSFilePathErrorKey": "NSFilePath",
    "_NSURLErrorKey": "NSURL", "_NSHelpAnchorErrorKey": "NSHelpAnchor",
    "_NSLocalizedFailureReasonErrorKey": "NSLocalizedFailureReason",
    "_NSDebugDescriptionErrorKey": "NSDebugDescription", "_NSInlinePresentationIntentAttributeName": "NSInlinePresentationIntent",
    "_NSMarkdownSourcePositionAttributeName": "NSMarkdownSourcePosition", "_NSLocalizedRecoverySuggestionErrorKey": "NSLocalizedRecoverySuggestion",
    "_NSPOSIXErrorDomain": "NSPOSIXErrorDomain", "_NSOSStatusErrorDomain": "NSOSStatusErrorDomain",
    "_NSURLErrorDomain": "NSURLErrorDomain", "_NSMachErrorDomain": "NSMachErrorDomain",
    "_NSKeyValueChangeNewKey": "new", "_NSKeyValueChangeOldKey": "old", "_NSKeyValueChangeKindKey": "kind",
    "_NSKeyValueChangeIndexesKey": "indexes", "_NSKeyValueChangeNotificationIsPriorKey": "notificationIsPrior",
    "_NSAllowsEditingMultipleValuesSelectionBindingOption": "NSAllowsEditingMultipleValuesSelection",
    "_NSValueTransformerNameBindingOption": "NSValueTransformerName",
    "_NSValueTransformerBindingOption": "NSValueTransformer",
    "_NSContinuouslyUpdatesValueBindingOption": "NSContinuouslyUpdatesValue",
    "_NSValueBinding": "value", "_NSEnabledBinding": "enabled", "_NSHiddenBinding": "hidden",
    "_NSTitleBinding": "title", "_NSContentBinding": "content", "_NSSelectedIndexBinding": "selectedIndex",
    "_NSSelectedObjectBinding": "selectedObject", "_NSSelectedValueBinding": "selectedValue",
    "_NSImageBinding": "image", "_NSToolTipBinding": "toolTip", "_NSFontBinding": "font",
    "_NSTextColorBinding": "textColor", "_NSEditableBinding": "editable", "_NSMaxValueBinding": "maxValue",
    "_NSMinValueBinding": "minValue", "_NSObservedObjectKey": "NSObservedObject",
    "_NSObservedKeyPathKey": "NSObservedKeyPath", "_NSOptionsKey": "NSOptions",
    "_NSNegateBooleanTransformerName": "NSNegateBoolean", "_NSIsNilTransformerName": "NSIsNil",
    "_NSIsNotNilTransformerName": "NSIsNotNil", "_NSUnarchiveFromDataTransformerName": "NSUnarchiveFromData",
    "_NSKeyedUnarchiveFromDataTransformerName": "NSKeyedUnarchiveFromData",
    "_NSSecureUnarchiveFromDataTransformerName": "NSSecureUnarchiveFromData",
    "_NSAppleScriptErrorNumber": "NSAppleScriptErrorNumber", "_NSAppleScriptErrorMessage": "NSAppleScriptErrorMessage",
    "_NSAccessibilityTitleAttribute": "AXTitle", "_NSAccessibilityRoleAttribute": "AXRole",
    "_NSAccessibilityButtonRole": "AXButton", "_NSAccessibilityFocusedUIElementAttribute": "AXFocusedUIElement",
}

# functions whose names end the way constants' do (they must stay functions)
_FUNCTIONS_NAMED_LIKE_CONSTANTS = {
    "_NSUserName", "_NSFullUserName", "_NSAccessibilityPostNotification",
    "_NSAccessibilityPostNotificationWithUserInfo", "_NSAccessibilityUnignoredAncestor", "_NSEventMaskFromType",
    "_NSAccessibilityRoleDescriptionForUIElement", "_NSAccessibilityActionDescription",
    "_NSAccessibilityRoleDescription", "_NSRunAlertPanelRelativeToWindow", "_NSFileTypeForHFSTypeCode",
    "_NSHFSTypeOfFile", "_NSHFSTypeCodeFromFileType", "_NSCreateFileContentsPboardType",
    "_NSGetFileType", "_NSGetFileTypes", "_NSCreateFilenamePboardType", "_kSecRandomDefault",
}

# frameworks that name their string constants k..., and nothing else
_FRAMEWORK_CONSTANT = re.compile(r"^_k(Sec|UTT|CFStream(Property|SSL|Socket)|CFStringTransform|CFProxyType|CAMedia|CAFill|"
                                 r"CGWindow[A-Z]|CGImageProperty|MDItem|MIDIProperty|TIS|AB|CFHTTP)")
_STRING_CONSTANT = re.compile(
    r"^_(NS|kCF|kCG|kCT|kUT|kSec|kAX|kLS|kMD|kCA|kDA|kSM|kIO|kMI|kSC|kCV|kCM|kAuthorization|CA|AV|MTL|UT|WK|UN|"
    r"k[A-Z]{2,5}[a-z]|[A-Z]{2,4}(?=[A-Z][a-z]))"
    r"[A-Za-z0-9_]*"
    r"(Key|Name|Names|Notification|Type|Identifier|Attribute|Mode|Domain|Option|Exception|Value|Role|"
    r"Subrole|Action|Orientation|Format|Style|Scheme|Label|Kind|Level|Binding|Event|Appearance|Message|"
    r"Launchd|Right|Environment)$")

# MACLAYER_TRACE_MSG=NSUserDefaults,stringForKey: logs matching messages (class name or selector)
_MSG_TRACE = [t for t in os.environ.get("MACLAYER_TRACE_MSG", "").split(",") if t]


def public_name(name: str) -> str:
    """What programs see of a class's name: macOS shows a Swift class "_TtC6Vienna10MainWindow" as
    "Vienna.MainWindow" (one that is not nested in another type)."""
    m = re.match(r"_TtC(\d+)", name)
    if m is None:
        return name
    n, at = int(m.group(1)), m.end()
    module, rest = name[at:at + n], name[at + n:]
    m = re.match(r"(\d+)", rest)
    if m is None or len(rest) != m.end() + int(m.group(1)):
        return name
    return f"{module}.{rest[m.end():]}"


class ObjCClass:
    def __init__(self, addr: int, name: str, is_meta: bool):
        self.public = public_name(name)
        self.addr = addr
        self.name = name
        self.is_meta = is_meta
        self.superclass: Optional["ObjCClass"] = None
        self.meta: Optional["ObjCClass"] = None       # for a class: its metaclass
        self.methods: Dict[str, Tuple[str, object]] = {}   # sel -> ("guest", imp) | ("host", fn)
        self.instance_size = 8
        self.guest = False
        self.ivars: Dict[str, int] = {}
        self.protocols: List[str] = []

    def __repr__(self):
        return f"<{'meta' if self.is_meta else 'class'} {self.name}>"


class ObjCError(MacLayerError):
    pass


# ARC's entry points, by the name of their machine code in tools/macrun-arc/arc.s
_ARC_ENTRIES = {
    "retain": ("objc_retain", "objc_retainAutorelease", "objc_retainAutoreleasedReturnValue",
               "objc_retainAutoreleaseReturnValue", "objc_claimAutoreleasedReturnValue", "objc_retain_autorelease"),
    "release": ("objc_release", "_Block_release"), "block_copy": ("_Block_copy", "objc_retainBlock"),
    "store_strong": ("objc_storeStrong",), "load_weak": ("objc_loadWeakRetained",),
    "unchanged": ("objc_autorelease", "objc_autoreleaseReturnValue", "objc_unsafeClaimAutoreleasedReturnValue",
                  "objc_autoreleasePoolPop", "objc_opt_self", "_objc_rootAutorelease"),
    "pool_push": ("objc_autoreleasePoolPush",)}
# messages after which an object that is no block's own method has it
_KEEPERS = ("addObject", "insertObject", "setObject", "replaceObject", "arrayWithObject", "arrayByAddingObject", "initWithObject", "setWithObject",
            "setValue:", "dictionaryWithObject", "setRepresentedObject", "addPointer", "setByAddingObject", "orderedSetWithObject")
_KEEPS: Dict[str, bool] = {}
_COPIES = {"copy", "copyWithZone:", "mutableCopy", "mutableCopyWithZone:"}
USES_SWIFT_REFCOUNT = 2                              # in a Swift class's flags


def _arc_code(m) -> Dict[str, int]:
    """Puts the code into the program's memory; returns symbol -> address."""
    from .send_code import ARC

    code, places = ARC[m.ARCH]
    base = m.alloc_data(len(code), 16)
    m.write(base, code)
    out = {"_" + name: base + places[at] for at, names in _ARC_ENTRIES.items() for name in names}
    if m.ARCH != "x86_64":
        for at, name in ((places["retain"], "_objc_retain_x"), (places["release"], "_objc_release_x")):
            for n in range(29):                      # (the argument is in register n: mov x0, xn; b ...)
                here = m.alloc_data(8, 8)
                m.write(here, struct.pack("<II", 0xAA0003E0 | n << 16, 0x14000000 | ((base + at - here - 4) >> 2) & 0x3FFFFFF))
                out[name + str(n)] = here
    out[""] = base
    return out


class MethodCache(dict):
    """(class address, selector) -> the method found, or None. When it is emptied, so is the program's own table."""

    def __init__(self, runtime):
        super().__init__()
        self.R = runtime

    def clear(self) -> None:
        super().clear()
        if self.R.sending is not None:
            self.R.sending.forget()


_ROOM = {"NSString": 24, **{name: containers.EXTRA for name in containers.SHARED}}        # for what is laid out in an object


class Sending:
    """objc_msgSend as machine code (see tools/macrun-arc/send.s): what the host found once is found there next time."""

    ENTRIES = 16384

    def __init__(self, m, R: "Runtime"):
        from .send_code import CODE

        self.m, self.R, self.used = m, R, False
        code, self.places = CODE[m.ARCH]
        self.base = m.alloc_data(len(code), 16)
        self.table = m.alloc_data(32 * self.ENTRIES, 32)
        m.write(self.base, code)
        m.undivided.append((self.base, self.base + len(code)))
        R.arc["_objc_msgSend"] = self.base + self.places["msg_send"]
        R.arc["_object_getClass"] = self.base + self.places["get_class"]
        R.arc["_objc_opt_isKindOfClass"] = self.base + self.places["is_kind_opt"]
        R.arc["_class_isMetaClass"] = self.base + self.places["is_meta"]
        self.replaced = {"_objc_msgSendSuper2": "send_super2", "_objc_alloc": "alloc", "_objc_alloc_init": "alloc_init",
                         "_objc_getProperty": "get_property", "_objc_setProperty_atomic": "set_property",
                         "_objc_setProperty_nonatomic": "set_property"}
        for name, place in self.replaced.items():
            R.arc[name] = self.base + self.places[place]
        self.arena = m.libc.malloc_(16)                    # (not beside the code: writing there would undo its translation)
        m.write(self.arena, bytes(16))
        self.linked = False
        self.imps: Dict[Tuple[object, str], int] = {}
        self.native: Dict[Tuple[str, str], int] = {}       # (class, selector) -> machine code for it

    def link(self) -> None:
        """The addresses of the slow ways, once there are stubs."""
        self.linked = True
        R, m = self.R, self.m
        strings, arrays = ("NSString", "__NSCFConstantString"), ("NSArray", "NSMutableArray")
        slow = [m._make_stub("_objc_msgSend", m.libc.lookup("_objc_msgSend"))]
        self.kinds = 0                                     # (the compiled half's notes about classes)
        for names, sel, place in ((strings, "length", "length"), (strings, "characterAtIndex:", "char_at"),
                                  (strings, "_fastCStringContents:", "fast_cstring"), (arrays, "count", "count"),
                                  (arrays, "objectAtIndex:", "object_at")):
            found = R.lookup(R.host(names[0]), sel)
            slow.append(self.entry(found[1], sel))
            for name in names:
                if R.lookup(R.host(name), sel) == found:
                    self.native[(name, sel)] = self.base + self.places[place]
        self.native[("NSArray", "objectAtIndexedSubscript:")] = self.native[("NSArray", "objectAtIndex:")]
        self.native[("NSMutableArray", "objectAtIndexedSubscript:")] = self.native[("NSMutableArray", "objectAtIndex:")]
        for name in strings:
            for sel in ("copy", "copyWithZone:", "self", "retain", "autorelease"):
                self.native[(name, sel)] = self.base + self.places["same"]
        equal = R.lookup(R.host("NSString"), "isEqualToString:")
        for name in strings:
            for sel in ("isEqualToString:", "isEqual:"):
                if R.lookup(R.host(name), sel) == equal:
                    self.native[(name, sel)] = self.base + self.places["string_equal"]
        ways = ("_class_isMetaClass", "_objc_msgSendSuper2", "_objc_alloc", "_objc_alloc_init")
        slow += [m._make_stub(name, m.libc.lookup(name)) for name in ways]
        slow += [self.entry(equal[1], "isEqualToString:"), R.arc["_objc_storeStrong"], R.sel("init"), R.host("NSString").addr,
                 R.host("__NSCFConstantString").addr, self.entry_for(R.lookup(R.host("NSObject").meta, "alloc")[1]),
                 self.entry_for(R.lookup(R.host("NSObject").meta, "new")[1]), self.arena]
        m.write(R.arc[""] + 16, struct.pack("<4Q", R.host("__NSMallocBlock").addr, R.host("__NSStackBlock").addr,
                                            m._make_stub("__Block_release", m.libc.lookup("__Block_release")),
                                            m._make_stub("__Block_copy", m.libc.lookup("__Block_copy"))))
        del m.stub_index["__Block_release"], m.stub_index["__Block_copy"]
        R.block_class = R.host("__NSMallocBlock").addr
        root = R.host("NSObject")
        self.everywhere = {(R.lookup(root, "class")[1], "class"): "get_class", (R.lookup(root.meta, "class")[1], "class"): "same",
                           (R.lookup(root, "isKindOfClass:")[1], "isKindOfClass:"): "is_kind",
                           (R.lookup(root, "init")[1], "init"): "same", (R.lookup(root.meta, "alloc")[1], "alloc"): "alloc_message",
                           (R.lookup(root.meta, "allocWithZone:")[1], "allocWithZone:"): "alloc_message",
                           (R.lookup(root.meta, "new")[1], "new"): "new"}
        for name in ("_objc_msgSend", *ways):
            del m.stub_index[name]                         # (the program is given the machine code)
        m.write(self.base, struct.pack(f"<{len(slow) + 1}Q", self.table, *slow))
        containers.link(self)

    def entry(self, target, sel: str) -> int:
        """A stub that runs one method written in Python."""
        key = (target, sel)
        if key not in self.imps:
            R = self.R
            self.imps[key] = self.m._make_stub(f"-[{sel}] in {getattr(target, '__name__', '?')}", lambda: R.run_method(target, sel))
        return self.imps[key]

    def entry_for(self, target) -> int:
        """The same for whatever message it was sent."""
        R = self.R
        return self.m._make_stub(f"-[{getattr(target, '__name__', '?')}]", lambda: R.run_method(target, R.sel_name(R.m.x(1))))

    ARENA = 1 << 18

    def remember_size(self, c: "ObjCClass") -> None:
        """Objects of this class can be made without the host, if there is nothing to it but clear memory. (These are never
        freed, like all that do not have Swift's reference counts; those that have need the host to know them.)"""
        R, m = self.R, self.m
        ours = c.name in containers.SHARED and not c.guest
        if not self.linked or not (c.guest or ours) or c.is_meta or not ours and c.addr not in R.initialized or R._is_swift_class(c.addr) \
                or c.meta is not None and c.meta.addr in R.uninitialized or R._cxx_constructors(c) or c.meta is None \
                or any((R.lookup(c.meta, s) or ("host",))[0] == "guest" for s in ("alloc", "allocWithZone:")):
            return
        size = (max(c.instance_size, 8) + (containers.EXTRA if ours else 0) + 15) & ~15
        if size > 4096:
            return
        slot = self.table + ((c.addr >> 4 ^ 1) & self.ENTRIES - 1) * 32
        m.write(slot, struct.pack("<4Q", c.addr, 1, 0, size))
        self.used = True
        here, end = struct.unpack("<QQ", m.read(self.arena, 16))
        if here + size > end:
            here = m.libc.malloc_(self.ARENA)
            m.write(here, bytes(self.ARENA))
            m.write(self.arena, struct.pack("<QQ", here, here + self.ARENA))

    def remember(self, obj: int, c: "ObjCClass", sel: str, found, above: int = 0) -> int:
        """The next message of this kind goes straight to its method. above: one to a superclass's method, as it is looked up.
        Returns the machine code that answers in place of a method written in Python, if there is some, or 0."""
        m = self.m
        if not self.linked or getattr(getattr(m, "v", None), "shift", 0):
            return 0                                       # (a structure comes back in memory: on Intel another function)
        isa, at = above or m.u64(obj) & 0x00007FFFFFFFFFF8, m.x(1)
        kind, target = found
        if kind == "guest":
            imp, native = target, 0
        else:
            place = self.everywhere.get((target, sel))
            native = (place if type(place) is int else self.base + self.places[place]) if place else \
                not above and self.native.get(("+" + c.name if c.is_meta else c.name, sel)) or 0
            imp = native or self.entry(target, sel)
        slot = self.table + ((isa >> 4 ^ at) & self.ENTRIES - 1) * 32
        if not _MSG_TRACE or not any(t in f"{c.name} {sel}" for t in _MSG_TRACE):         # (those are to come by here each time)
            m.write(slot, struct.pack("<3Q", isa, at, imp))
            self.used = True
        return native

    def forget(self) -> None:
        if self.used:
            self.used = False
            self.m.write(self.table, bytes(32 * self.ENTRIES))
            if self.kinds:
                self.m.write(self.kinds, bytes(16 * 256))


class Runtime:
    CLASS_SIZE = 40      # class_t: isa, superclass, cache, vtable, data
    RO_SIZE = 72         # class_ro_t
    sending: Optional[Sending] = None
    block_class = 0                                  # __NSMallocBlock's

    def __init__(self, m):
        self.m = m
        self.by_addr: Dict[int, ObjCClass] = {}
        self.by_name: Dict[str, ObjCClass] = {}
        self.sel_by_name: Dict[str, int] = {}
        self.sel_names: Dict[int, str] = {}
        self.state: Dict[int, object] = ObjectState(self)   # host objects' Python state, by address
        self.assoc: Dict[Tuple[int, int], int] = {}
        self.empty_cache = m.alloc_data(16)
        self.data_cells: Dict[str, int] = {}
        self.initialized: set = set()     # classes that have had +initialize
        self.guest_protocols: Dict[str, int] = {}          # name -> the protocol_t a program compiled
        self.resolved: set = set()        # (class, selector): asked for with +resolveInstanceMethod:
        self.imp_type_ptrs: Dict[int, int] = {}            # guest IMP -> its method's type encoding
        self.ivar_type_ptrs: Dict[Tuple[int, str], int] = {}   # (class, ivar) -> its type encoding
        self.cache = MethodCache(self)
        # metaclass address -> (class address, function): Swift classes whose layout is only known at run time
        self.uninitialized: Dict[int, Tuple[int, int]] = {}
        self.arc = _arc_code(m)
        self.sending: Optional[Sending] = Sending(m, self) if not os.environ.get("MACLAYER_NO_FAST_SEND") else None
        self.swift_retain = 0             # set once libswiftCore is loaded
        self.garbage = garbage.Collector(self)
        self.held: set = set()            # Swift objects kept alive because maclayer has a reference
        self.swift_counted: Dict[int, bool] = {}               # class address -> does it use Swift's counts

    # ------------------------------------------------------------------ Swift's reference counts
    def link_swift(self, exported: Dict[str, int]) -> None:
        if not self.swift_retain and "_swift_retain" in exported:
            self.swift_retain = exported["_swift_retain"]
            self.m.write(self.arc[""], struct.pack("<QQ", self.swift_retain, exported["_swift_release"]))

    def hold(self, obj: int) -> None:
        """Keep a Swift object that maclayer's own code now refers to (in a container, as a target...):
        those references are not counted, so the object gets one that is never given back."""
        if obj not in self.held and (self.count_block(obj) or self.swift_retain and self.count_up(obj)):
            self.held.add(obj)

    def count_block(self, obj: int) -> bool:
        """One more reference to a copied block; False if it is none."""
        if obj not in self.m.libc.alloc_sizes or self.m.u64(obj) != self.block_class:
            return False
        flags = self.m.u32(obj + 8)
        if not flags & BLOCK_COUNT:                  # Gone already: a register nobody uses may still point to it. Were it counted again,
            return False                             # it would end a second time, and what it captured be released twice.
        self.m.write(obj + 8, struct.pack("<I", flags + BLOCK_ONE))
        return True

    def count_up(self, obj: int) -> bool:
        """One more reference to a Swift object, which the program gives back; False if it is none."""
        if obj not in self.m.libc.alloc_sizes or dict.__contains__(self.state, obj):
            return False                 # (a buffer on the stack is no object, whatever its first word holds)
        try:
            isa = self.m.u64(obj) & 0x00007FFFFFFFFFF8
            counted = self.swift_counted.get(isa)
            if counted is None:
                if isa not in self.by_addr:          # C data; Swift registers every class it makes
                    return False
                counted = self.swift_counted[isa] = self._is_swift_class(isa)
        except Exception:  # noqa: BLE001 - not an object: a number, a pointer to something else
            return False
        if counted:
            word = self.m.u64(obj + 8)               # (in its deinit: it goes whatever anybody counts. A table beside it: Swift knows)
            going = self.m.call(self.m.exported["_swift_isDeallocating"], obj) & 0xFF if word >> 63 else word >> 32 & 1
            if going:
                return False
            self.m.call(self.swift_retain, obj)
        return counted

    def kind_of(self, isa: int) -> int:
        """How objects of a class are told from others as keys and elements (see containers): by their text, by address, by
        -hash and -isEqual: of the program's own, or by a value that Python knows. And whether they are counted, or can change."""
        key = ("kind", isa)
        if key not in self.cache:
            c = self.by_addr.get(isa) or self.realize(isa)
            own = [(self.lookup(c, sel) or ("",))[0] == "guest" for sel in ("hash", "isEqual:")]
            names, k = [], c
            while k is not None:
                names.append(k.name)
                k = k.superclass
            if c.name in ("NSString", "__NSCFConstantString"):
                kind = containers.STRING
            elif all(own) and "NSString" not in names and "NSNumber" not in names:
                kind = containers.OWN | containers.CHANGES
            elif c.is_meta or not containers.VALUES.intersection(names):
                kind = containers.ITSELF
            else:
                kind = containers.OTHER | (containers.CHANGES if c.guest or any(n.startswith("NSMutable") for n in names) else 0)
            if c.name == "__NSMallocBlock" or self.swift_retain and not c.is_meta and self._is_swift_class(isa):
                kind |= containers.COUNTED
            self.cache[key] = kind
        return self.cache[key]

    def is_swift_object(self, obj: int) -> bool:
        return self._is_swift_class(self.m.u64(obj) & 0x00007FFFFFFFFFF8)

    def _is_swift_class(self, cls: int) -> bool:
        return bool(self.m.u64(cls + 32) & 2) and bool(self.m.u64(cls + 40) & USES_SWIFT_REFCOUNT)

    def _hold_arguments(self, sel: str) -> None:
        """Before a method implemented here: it may keep any object it is given."""
        keeps = sel.startswith(_KEEPERS)
        for i in range(min(sel.count(":"), 6)):
            v = self.m.x(2 + i)
            if keeps or v not in self.m.libc.alloc_sizes or self.m.u64(v) != self.block_class:
                self.hold(v)                 # (methods that keep a block copy it; Swift checks that others let go of it)
        # (for ... in passes room on the stack, to be filled: what lies there from before is nobody's any more)
        if sel.endswith(("bjects:count:", "bjects:forKeys:count:")) and not sel.startswith("countByEnumerating"):
            count = self.m.x(2 + sel.count(":") - 1)
            for i in range(sel.count(":") - 1):
                for n in range(count):
                    self.hold(self.m.u64(self.m.x(2 + i) + 8 * n))

    # ------------------------------------------------------------------ registers
    def x(self, i: int) -> int:
        return self.m.x(i)

    def d(self, i: int) -> float:
        return self.m.d(i)

    def ret(self, v: int) -> None:
        self.m.set_x(0, v or 0)

    def ret_d(self, *vals: float) -> None:
        for i, v in enumerate(vals):
            self.m.set_d(i, float(v))

    def f(self, i: int) -> float:
        """A C float argument (s registers; self.d reads a double)."""
        return struct.unpack("<f", struct.pack("<d", self.m.d(i))[:4])[0]

    def ret_f(self, v: float) -> None:
        self.m.set_s(0, float(v))

    def result(self, sel: str, v: float) -> None:
        """A floating-point result in the C type the selector's name says: -floatValue, -doubleForKey:..."""
        self.ret_f(v) if "loat" in sel else self.ret_d(v)

    # ------------------------------------------------------------------ selectors
    def sel(self, name: str) -> int:
        """The canonical SEL (a pointer to the selector's name) for name."""
        addr = self.sel_by_name.get(name)
        if addr is None:
            b = name.encode() + b"\0"
            addr = self.m.alloc_data(len(b), 1)
            self.m.write(addr, b)
            self.sel_by_name[name] = addr
            self.sel_names[addr] = name
        return addr

    def sel_name(self, addr: int) -> str:
        name = self.sel_names.get(addr)
        if name is None:
            name = self.m.cstr(addr).decode("utf-8", "replace")
            self.sel_names[addr] = name
            self.sel_by_name.setdefault(name, addr)
        return name

    # ------------------------------------------------------------------ host classes
    def host(self, name: str) -> ObjCClass:
        """The ObjCClass of a host class, creating its structures on first use."""
        c = self.by_name.get(name)
        if c is not None:
            return c
        spec = _HOST_CLASSES.get(name)
        if spec is None:
            # A class the program references that maclayer does not implement: it still exists
            # (so the program links), and any message to it reports exactly what is missing.
            spec = {"super": "NSObject", "size": 0, "missing": True}
            _HOST_CLASSES[name] = spec
        sup = self.host(spec["super"]) if spec["super"] else None
        m = self.m
        cls_addr, meta_addr = m.alloc_data(self.CLASS_SIZE), m.alloc_data(self.CLASS_SIZE)
        name_ptr = self._cstr(name)
        cls, meta = ObjCClass(cls_addr, name, False), ObjCClass(meta_addr, name, True)
        cls.meta = meta
        cls.superclass, meta.superclass = sup, (sup.meta if sup else cls)   # root metaclass -> root class
        cls.instance_size = (sup.instance_size if sup else 0) + spec["size"]
        cls.missing = spec.get("missing", False)
        for c, is_meta in ((cls, False), (meta, True)):
            for sel_name, fn in _HOST_METHODS.get((name, is_meta), {}).items():
                c.methods[sel_name] = ("host", fn)
        root_meta = self.host("NSObject").meta if name != "NSObject" else meta
        for c, isa, super_addr, is_meta in ((cls, meta_addr, sup.addr if sup else 0, False),
                                             (meta, root_meta.addr, (sup.meta.addr if sup else cls_addr), True)):
            ro = m.alloc_data(self.RO_SIZE)
            m.write(ro, struct.pack("<IIII", 0x81 if is_meta else 0x80, c.instance_size, c.instance_size, 0))
            m.put_u64(ro + 24, name_ptr)
            m.write(c.addr, struct.pack("<QQQQQ", isa, super_addr, self.empty_cache, 0, ro))
        self._register(cls)
        self._register(meta)
        return cls

    def _cstr(self, s: str) -> int:
        b = s.encode() + b"\0"
        a = self.m.alloc_data(len(b), 1)
        self.m.write(a, b)
        return a

    def _register(self, c: ObjCClass) -> None:
        self.by_addr[c.addr] = c
        if not c.is_meta:
            self.by_name[c.name] = c
            if c.public != c.name:
                self.by_name.setdefault(c.public, c)

    def data_symbol(self, sym: str) -> Optional[int]:
        if sym.startswith("_OBJC_CLASS_$_"):
            return self.host(sym[len("_OBJC_CLASS_$_"):]).addr
        if sym.startswith("_OBJC_METACLASS_$_"):
            return self.host(sym[len("_OBJC_METACLASS_$_"):]).meta.addr
        if sym in ("__objc_empty_cache",):
            return self.empty_cache
        if sym == "__objc_empty_vtable":
            return self.empty_cache
        if sym == "___CFConstantStringClassReference":
            return self.host("__NSCFConstantString").addr
        if sym in ("__NSConcreteStackBlock", "__NSConcreteGlobalBlock", "__NSConcreteMallocBlock"):
            return self.host({"__NSConcreteStackBlock": "__NSStackBlock", "__NSConcreteGlobalBlock":
                              "__NSGlobalBlock", "__NSConcreteMallocBlock": "__NSMallocBlock"}[sym]).addr
        provider = _DATA_PROVIDERS.get(sym)
        if provider is not None:
            if sym not in self.data_cells:
                self.data_cells[sym] = provider(self)
            return self.data_cells[sym]
        if sym.startswith(("_NSImageName", "_NSSoundName")) and self.m.libc.lookup(sym) is None:
            # NSImageNameActionTemplate = @"NSActionTemplate": "NS" and the rest of the name
            if sym not in self.data_cells:
                from .foundation import new_string

                cell = self.m.alloc_data(8)
                prefix = "_NSImageName" if sym.startswith("_NSImageName") else "_NSSoundName"
                value = KNOWN_STRING_CONSTANTS.get(sym, "NS" + sym[len(prefix):])
                self.m.put_u64(cell, new_string(self, value))
                self.data_cells[sym] = cell
            return self.data_cells[sym]
        if sym in KNOWN_STRING_CONSTANTS or ((_STRING_CONSTANT.match(sym) or _FRAMEWORK_CONSTANT.match(sym))
                                             and sym not in _FUNCTIONS_NAMED_LIKE_CONSTANTS
                                             and not self.m.binding_call
                                             and self.m.libc.lookup(sym) is None):
            # an extern NSString *const of a framework (a notification name, a dictionary key...):
            # most of Apple's have their own name as their value
            if sym not in self.data_cells:
                from .foundation import new_string

                cell = self.m.alloc_data(8)
                self.m.put_u64(cell, new_string(self, KNOWN_STRING_CONSTANTS.get(sym, sym[1:])))
                self.data_cells[sym] = cell
            return self.data_cells[sym]
        return None

    def unknown_constant(self, sym: str) -> Optional[int]:
        """A framework's symbol nothing here knows, which the program never calls: a string constant, as
        nearly all of them are, with its own name for a value (what most programs do is compare or pass
        such a constant)."""
        if not re.match(r"^_k?[A-Z][A-Za-z0-9]*[a-z][A-Za-z0-9_]*$", sym):
            return None
        if sym not in self.data_cells:
            from .foundation import new_string

            self.data_cells[sym] = self.m.alloc_data(8)
            self.m.put_u64(self.data_cells[sym], new_string(self, sym[1:]))
        return self.data_cells[sym]

    # ------------------------------------------------------------------ guest classes
    def load_images(self, images) -> None:
        """Realize the Objective-C classes and categories of newly loaded images."""
        m = self.m
        if self.sending is not None and not self.sending.linked:
            self.sending.link()
        loads = []
        for img in images:
            slide = m.slides[id(img)]
            sections = {sect: (addr + slide, size) for seg in img.segments for sect, addr, size, _o in seg.sections}
            if "__objc_selrefs" in sections:
                addr, size = sections["__objc_selrefs"]
                for i in range(size // 8):
                    ref = addr + 8 * i
                    canonical = self.sel(self.sel_name(m.u64(ref)))
                    m.put_u64(ref, canonical)   # equal selectors compare equal, as with dyld
            if "__objc_classlist" in sections:
                addr, size = sections["__objc_classlist"]
                for i in range(size // 8):
                    c = self.realize(m.u64(addr + 8 * i) & 0x0000FFFFFFFFFFFF)
                    if "load" in c.meta.methods and c.meta.methods["load"][0] == "guest":
                        loads.append((c, c.meta.methods["load"][1]))
            if "__objc_catlist" in sections:
                addr, size = sections["__objc_catlist"]
                for i in range(size // 8):
                    self._attach_category(m.u64(addr + 8 * i))
            if any(k in sections for k in ("__objc_arrayobj", "__objc_dictobj", "__objc_intobj",
                                           "__objc_doubleobj", "__objc_floatobj")):
                from .foundation_collections import load_constant_literals
                load_constant_literals(self, sections)
            if "__objc_nlcatlist" in sections:
                # categories with +load: their +load runs too (after the classes' own)
                addr, size = sections["__objc_nlcatlist"]
                for i in range(size // 8):
                    cat = m.u64(addr + 8 * i)
                    cls_ref = m.u64(cat + 8) & 0x0000FFFFFFFFFFFF
                    cmeths = m.u64(cat + 24)
                    c = self.by_addr.get(cls_ref) or (self.realize(cls_ref) if cls_ref else None)
                    if c is not None and cmeths:
                        imp = self._category_load_imp(cmeths)
                        if imp:
                            loads.append((c, imp))
        for c, imp in loads:
            m.call(imp, c.addr, self.sel("load"))

    def _category_load_imp(self, mlist: int) -> int:
        """The +load implementation in a category's class-method list, if it has one."""
        for name, imp in self._method_list(mlist):
            if name == "load":
                return imp
        return 0

    def realize(self, addr: int) -> ObjCClass:
        c = self.by_addr.get(addr)
        if c is not None:
            return c
        m = self.m
        isa, sup_addr, _cache, _vt, data = struct.unpack("<QQQQQ", m.read(addr, 40))
        if data & 3 == 1 and not m.u32(addr + 40) & 1:
            # a Swift class marked as those of before Swift 5 so that older systems take it: as macOS does,
            # give it the mark it should have (Swift asks for it to tell its own classes)
            data = data & ~1 | 2
            m.put_u64(addr + 32, data)
        ro = data & 0x00007FFFFFFFFFF8
        name = m.cstr(m.u64(ro + 24)).decode("utf-8", "replace")
        sup = self._class_at(sup_addr) if sup_addr else None
        cls = ObjCClass(addr, name, False)
        cls.guest = True
        cls.superclass = sup
        self._register(cls)
        # metaclass
        meta = ObjCClass(isa, name, True)
        meta.guest = True
        m_isa, m_sup, _c, _v, m_data = struct.unpack("<QQQQQ", m.read(isa, 40))
        meta.superclass = self._class_at(m_sup) if m_sup else cls
        cls.meta = meta
        self._register(meta)
        self._read_ro(cls, ro)
        self._read_ro(meta, m_data & 0x00007FFFFFFFFFF8)
        if struct.unpack("<I", m.read(ro, 4))[0] & 0x40:     # RO_HAS_SWIFT_INITIALIZER
            self.uninitialized[isa] = (addr, m.u64(ro + 72))
        return cls

    def initialize_swift(self, meta: Optional[ObjCClass]) -> None:
        """Before a class is first used: let Swift complete it (its superclasses too)."""
        k, todo = meta, []
        while k is not None and k.is_meta:
            if k.addr in self.uninitialized:
                todo.append(self.uninitialized.pop(k.addr))
            k = k.superclass
        for addr, fn in reversed(todo):
            if fn:
                self.m.call(fn, addr, 0)

    def refresh(self, addr: int) -> ObjCClass:
        """Read a class again whose layout the Swift runtime has just worked out."""
        c = self.by_addr.get(addr)
        if c is None or not c.guest:
            return self.realize(addr)
        self.uninitialized.pop(self.m.u64(addr), None)
        added = dict(c.methods)                              # by categories, which the class's own list lacks
        sup = self.m.u64(addr + 8)
        c.superclass = self._class_at(sup) if sup else None
        self._read_ro(c, self.m.u64(addr + 32) & 0x00007FFFFFFFFFF8)
        c.methods.update(added)
        self.cache.clear()
        return c

    def method_at(self, pc: int) -> Optional[Tuple[str, int]]:
        """The program's method that begins last before an address, as (its name, where it begins)."""
        import bisect

        known = self.data_cells.get("method_places")
        if known is None or known[0] != len(self.by_addr):
            places = sorted({(f[1], f"{'+' if c.is_meta else '-'}[{c.name} {sel}]") for c in list(self.by_addr.values())
                             for sel, f in c.methods.items() if f[0] == "guest"})
            known = self.data_cells["method_places"] = (len(self.by_addr), [a for a, _n in places], [n for _a, n in places])
        i = bisect.bisect_right(known[1], pc) - 1
        return (known[2][i], known[1][i]) if i >= 0 else None

    def class_at(self, addr: int) -> ObjCClass:
        return self._class_at(addr)

    def _class_at(self, addr: int) -> ObjCClass:
        c = self.by_addr.get(addr)
        if c is not None:
            return c
        # a guest class referenced before its own turn in the class list (superclass first)
        return self.realize(addr) if self._looks_like_class(addr) else self.host("NSObject")

    def _looks_like_class(self, addr: int) -> bool:
        try:
            data = self.m.u64(addr + 32) & 0x00007FFFFFFFFFF8
            return data != 0
        except Exception:  # noqa: BLE001
            return False

    def _read_ro(self, c: ObjCClass, ro: int) -> None:
        m = self.m
        flags, start, size = struct.unpack("<III", m.read(ro, 12))
        methods, protocols, ivars, props = m.u64(ro + 32), m.u64(ro + 40), m.u64(ro + 48), m.u64(ro + 64)
        del props
        if protocols:
            c.protocols += self._protocol_names(protocols)
        if not c.is_meta:
            # Non-fragile ivars: if the superclass is bigger than the compiler assumed, slide them.
            sup_size = c.superclass.instance_size if c.superclass else 0
            diff = sup_size - start if sup_size > start else 0
            entsize, count = struct.unpack("<II", m.read(ivars, 8)) if ivars else (0, 0)
            if diff:                                                  # (by a multiple of what the strictest of them needs)
                strict = 1
                for i in range(count):
                    e = ivars + 8 + i * entsize
                    power = m.u32(e + 24)
                    if m.u64(e):
                        strict = max(strict, 8 if power == 0xFFFFFFFF else 1 << power)
                diff = (diff + strict - 1) & -strict
            c.instance_size = size + diff
            if ivars:
                for i in range(count):
                    e = ivars + 8 + i * entsize
                    off_ptr, name_ptr, type_ptr = m.u64(e), m.u64(e + 8), m.u64(e + 16)
                    if off_ptr:
                        off = struct.unpack("<I", m.read(off_ptr, 4))[0] + diff
                        if diff:
                            m.write(off_ptr, struct.pack("<I", off))
                        ivar_name = m.cstr(name_ptr).decode()
                        c.ivars[ivar_name] = off
                        if type_ptr:
                            self.ivar_type_ptrs[(c.addr, ivar_name)] = type_ptr
        if methods:
            for name, imp in self._method_list(methods):
                c.methods[name] = ("guest", imp)

    def _protocol_names(self, plist: int) -> List[str]:
        """Names in a protocol_list_t, with the protocols they inherit."""
        m = self.m
        out = []
        try:
            for i in range(min(m.u64(plist), 256)):
                proto = m.u64(plist + 8 + 8 * i)
                name = m.cstr(m.u64(proto + 8)).decode("utf-8", "replace")
                out.append(name)
                self.guest_protocols.setdefault(name, proto)
                if m.u64(proto + 16):
                    out += self._protocol_names(m.u64(proto + 16))
        except Exception:  # noqa: BLE001 - malformed lists are ignored
            pass
        return out

    def _method_list(self, ml: int):
        m = self.m
        entsize_flags, count = struct.unpack("<II", m.read(ml, 8))
        entsize = entsize_flags & 0xFFFC
        relative = bool(entsize_flags & 0x80000000)
        for i in range(count):
            e = ml + 8 + i * entsize
            if relative:   # small method lists: int32 offsets to a selref, types, imp
                n_off, t_off, i_off = struct.unpack("<iii", m.read(e, 12))
                sel_ref = e + n_off
                name = self.sel_name(m.u64(sel_ref)) if not entsize_flags & 0x40000000 else \
                    self.sel_name(sel_ref)
                self.imp_type_ptrs[e + 8 + i_off] = e + 4 + t_off
                yield name, e + 8 + i_off
            else:
                name_ptr, types, imp = struct.unpack("<QQQ", m.read(e, 24))
                self.imp_type_ptrs[imp] = types
                yield self.sel_name(name_ptr), imp

    def _attach_category(self, cat: int) -> None:
        m = self.m
        name_ptr, cls_ptr, inst, klass = struct.unpack("<QQQQ", m.read(cat, 32))
        if not cls_ptr:
            return
        target = self.by_addr.get(cls_ptr) or self.realize(cls_ptr)
        for ml, c in ((inst, target), (klass, target.meta)):
            if ml:
                for name, imp in self._method_list(ml):
                    c.methods[name] = ("guest", imp)
        self.cache.clear()
        del name_ptr

    # ------------------------------------------------------------------ objects and dispatch
    def class_of(self, obj: int) -> ObjCClass:
        isa = self.m.u64(obj) & 0x00007FFFFFFFFFF8   # raw isa pointers (no nonpointer-isa bits)
        c = self.by_addr.get(isa)
        if c is None:
            if self._looks_like_class(isa):
                ro = self.m.u64(isa + 32) & 0x00007FFFFFFFFFF8
                if self.m.u32(ro) & 1:           # RO_META: obj is itself a class nobody has met yet
                    self.realize(obj)
                    return self.by_addr[isa]
                return self.realize(isa)
            where = self.m.describe(obj) if hasattr(self.m, "describe") else "?"
            hint = f" (it is {where}: an imported symbol maclayer does not provide as data)" \
                if where.startswith("stub ") else ""
            if self.garbage.how & 4:                     # MACLAYER_GC=log
                print(f"[garbage] round {self.garbage.rounds}; {obj:#x} was: {self.garbage.graves.get(hex(obj), 'nothing it knew')}", file=sys.stderr)
                for i, where in enumerate(self.m.backtrace(16), 1):
                    print(f"[macrun]   #{i} {where}", file=sys.stderr)
            raise ObjCError(f"message sent to {obj:#x}, which is not an Objective-C object{hint}")
        return c

    def lookup(self, c: ObjCClass, sel: str) -> Optional[Tuple[str, object]]:
        key = (c.addr, sel)
        if key in self.cache:
            return self.cache[key]
        if self.uninitialized and c.is_meta and c.guest:
            self.initialize_swift(c)
        k: Optional[ObjCClass] = c
        found = None
        while k is not None:
            found = k.methods.get(sel)
            if found:
                break
            k = k.superclass
        self.cache[key] = found
        return found

    def program_method(self, c: ObjCClass, sel: str) -> Optional[Tuple[str, object]]:
        """The program's own implementation of a method, seen through key-value observing's wrapper."""
        found = self.lookup(c, sel)
        found = getattr(found[1], "wrapped", found) if found else None
        return found if found and found[0] == "guest" else None

    def method_types(self, c: ObjCClass, sel: str) -> Optional[str]:
        """A method's Objective-C type encoding ("q16@0:8"), when the program compiled it."""
        found = self.program_method(c, sel)
        if found is None:
            return None
        p = self.imp_type_ptrs.get(found[1])
        return self.m.cstr(p).decode("latin-1") if p else None

    def ivar_type(self, c: ObjCClass, name: str) -> Optional[str]:
        k: Optional[ObjCClass] = c
        while k is not None:
            p = self.ivar_type_ptrs.get((k.addr, name))
            if p:
                return self.m.cstr(p).decode("latin-1")
            if name in k.ivars:
                return None
            k = k.superclass
        return None

    def find(self, c: ObjCClass, sel: str) -> Optional[Tuple[str, object]]:
        """lookup(), after asking a class of the program that makes its methods when they are needed
        (+resolveInstanceMethod:, +resolveClassMethod:)."""
        found = self.lookup(c, sel)
        if found is not None or not c.guest or (c.addr, sel) in self.resolved:
            return found
        ask = "resolveClassMethod:" if c.is_meta else "resolveInstanceMethod:"
        cls = next((k for k in self.by_addr.values() if k.meta is c), None) if c.is_meta else c
        if cls is None or cls.meta is None:
            return None
        own = self.lookup(cls.meta, ask)
        if own is None or own[0] != "guest":
            return None
        self.resolved.add((c.addr, sel))
        self.send(cls.addr, ask, self.sel(sel))
        return self.lookup(c, sel)

    def implements(self, obj: int, sel: str) -> bool:
        if obj == 0:
            return False
        c = self.class_of(obj)
        if self.find(c, sel) is not None:
            return True
        from .properties import answers

        return answers(self, c, sel) or any(fn(self, obj, c, sel) for fn in RESPONDERS)

    def responds(self, obj: int, sel: str) -> bool:
        """What the object itself says: a program's class may hide a method, or answer for another object."""
        if obj == 0:
            return False
        own = self.lookup(self.class_of(obj), "respondsToSelector:")
        if own is not None and own[0] == "guest":
            return bool(self.send(obj, "respondsToSelector:", self.sel(sel)) & 0xFF)
        return self.implements(obj, sel)

    def alloc(self, c: ObjCClass, extra: int = 0) -> int:
        if self.uninitialized and c.guest:
            self.initialize_swift(c.meta)
        size = max(c.instance_size, 8) + (extra or _ROOM.get(c.name, 0))     # (see Sending)
        p = self.m.libc.malloc_(size)
        self.m.write(p, bytes(size))
        self.m.put_u64(p, c.addr)
        if c.guest:
            for imp in self._cxx_constructors(c):
                self.m.call(imp, p, self.sel(".cxx_construct"))
        elif c.name in garbage.VALUES:
            self.garbage.born(p)
        return p

    def _cxx_constructors(self, c: ObjCClass) -> List[int]:
        """The .cxx_construct methods building an instance's C++ ivars, superclass first."""
        key = (c.addr, "all .cxx_construct")
        if key not in self.cache:
            imps, k = [], c
            while k is not None:
                found = k.methods.get(".cxx_construct")
                if found and found[0] == "guest":
                    imps.insert(0, found[1])
                k = k.superclass
            self.cache[key] = imps
        return self.cache[key]

    def unrecognized(self, obj: int, c: ObjCClass, sel: str) -> None:
        kind = "+" if c.is_meta else "-"
        cname = c.name
        if os.environ.get("MACLAYER_LENIENT"):     # diagnostics: note it once, answer nil, go on
            key = f"{kind}[{cname} {sel}]"
            seen = self.data_cells.setdefault("lenient_seen", set())
            if key not in seen:
                seen.add(key)
                sys.stderr.write(f"[lenient] missing method {key}\n")
            return
        missing = getattr(self.by_name.get(cname), "missing", False)
        hint = (f"{cname} is not implemented by maclayer's macOS frameworks yet" if missing else
                "maclayer's macOS frameworks do not implement this method yet")
        raise ObjCError(f"{kind}[{cname} {sel}]: unrecognized selector ({hint})")

    def dispatch(self, obj: int, sel: str, start: Optional[ObjCClass] = None) -> None:
        """objc_msgSend's job, inside a stub: registers hold the call."""
        if obj == 0:
            self.ret(0)
            self.ret_d(0.0, 0.0, 0.0, 0.0)
            return
        try:
            c = start or self.class_of(obj)
        except Exception as e:  # noqa: BLE001 - an unreadable receiver: say which message, from where
            caller = self.m.describe(self.m.return_address()) if hasattr(self.m, "uc") else "?"
            raise ObjCError(f"-[? {sel}] sent to {obj:#x}, which is not an Objective-C object "
                            f"(called from {caller}): {e}") from None
        k = self.by_addr.get(obj) if c.is_meta else c
        if k is not None and k.guest and k.addr not in self.initialized:
            self._initialize_in_stub(k)
        if _MSG_TRACE and any(t in f"{c.name} {sel}" for t in _MSG_TRACE):
            arg = self.m.x(2)
            text = ""
            try:
                known = self.by_addr.get(self.m.u64(arg) & 0x00007FFFFFFFFFF8) if arg and arg & 7 == 0 else None
                if known is not None and not known.is_meta and self.is_kind(arg, "NSString"):
                    from .foundation import py_str

                    x0 = self.m.x(0)
                    text = f" {py_str(self, arg)[:60]!r}"
                    self.m.set_x(0, x0)          # (a string of the program's own class runs its code)
            except Exception:  # noqa: BLE001 - tracing only
                pass
            sys.stderr.write(f"[msg] {'+' if c.is_meta else '-'}[{c.name} {sel}] {obj:#x} "
                             f"({arg:#x}, {self.m.x(3):#x}){text}\n")
        found = self.lookup(c, sel) or self._find_in_stub(c, sel)
        if found is None:
            other = 0
            if self.lookup(c, "forwardingTargetForSelector:") and sel != "forwardingTargetForSelector:":
                other = self.send(obj, "forwardingTargetForSelector:", self.sel(sel))
            if other and other != obj:
                self.m.set_x(0, other)
                return self.dispatch(other, sel)
            for fallback in _FALLBACKS:
                if fallback(self, obj, c, sel):
                    return
            self.unrecognized(obj, c, sel)
            self.ret(0)                      # (MACLAYER_LENIENT only: otherwise it raised)
            self.m.set_x(1, 0)
            self.ret_d(0.0, 0.0, 0.0, 0.0)   # nil, a zero NSRange or a zero NSRect
            self.ret_d(0.0, 0.0, 0.0, 0.0)
            return
        if self.sending is not None:
            native = self.sending.remember(obj, c, sel, found, start.addr | 4 if start is not None else 0)
        else:
            native = 0
        kind, target = found
        if native:
            self.m.redirect_pc = native   # (from the first time on: both may answer differently in small things)
        elif kind == "guest":
            self.m.redirect_pc = target   # tail call: arguments stay in place
        else:
            self.run_method(target, sel, obj)

    def run_method(self, target, sel: str, obj: Optional[int] = None) -> None:
        """A method written in Python, the registers holding the message."""
        if obj is None:
            obj = self.m.x(0)                # (before holding the arguments, which runs code of the program's)
        keeps = _KEEPS.get(sel)
        if keeps is None:
            keeps = _KEEPS[sel] = ":" in sel and sel.startswith(_KEEPERS)
        if keeps or self.swift_retain and ":" in sel:
            self._hold_arguments(sel)
        try:
            self.m.host_method(target, sel, obj)
            if sel in _COPIES and self.swift_retain and self.m.x(0) == obj:
                self.count_up(obj)       # a copy is the caller's to release, even when it is the same object
        except Exception as e:       # a bad pointer read here, not by the program: say in which method
            if type(e).__name__ != "UcError":
                raise
            if not self.m.describe(self.m.pc).startswith("stub "):
                raise
            c = self.class_of(obj)
            for i, where in enumerate(self.m.backtrace(12), 1):
                print(f"[macrun]   #{i} {where}", file=sys.stderr)
            raise ObjCError(f"{'+' if c.is_meta else '-'}[{c.name} {sel}]: {e}") from None

    def ensure_initialized(self, c: ObjCClass) -> None:
        """+initialize, as the runtime sends it before a class's first message: superclasses first,
        once per class (an inherited +initialize runs again for a subclass, as on macOS)."""
        chain = []
        k: Optional[ObjCClass] = c
        while k is not None and k.addr not in self.initialized:
            self.initialized.add(k.addr)
            chain.append(k)
            k = k.superclass
        for k in reversed(chain):
            if k.guest:
                self.send(k.addr, "initialize")

    def _find_in_stub(self, c: ObjCClass, sel: str) -> Optional[Tuple[str, object]]:
        m = self.m
        xs, ds = [m.x(i) for i in range(9)], [m.d(i) for i in range(8)]
        found = self.find(c, sel)
        for i, v in enumerate(xs):
            m.set_x(i, v)
        for i, v in enumerate(ds):
            m.set_d(i, v)
        return found

    def _initialize_in_stub(self, c: ObjCClass) -> None:
        m = self.m
        xs, ds = [m.x(i) for i in range(9)], [m.d(i) for i in range(8)]
        try:
            self.ensure_initialized(c)
        finally:
            for i, v in enumerate(xs):
                m.set_x(i, v)
            for i, v in enumerate(ds):
                m.set_d(i, v)

    def send(self, obj: int, sel: str, *args: int, fargs: Tuple[float, ...] = (), cls: Optional[ObjCClass] = None,
             float_result: bool = False, full: bool = False):
        """Send a message from Python (host code calling into the program or other classes). The result is x0, d0
        with float_result, or (x0, x1, (d0, d1, d2, d3)) with full, for methods returning a range or a rectangle."""
        if obj == 0:
            return (0, 0, (0.0,) * 4) if full else 0.0 if float_result else 0
        c = cls or self.class_of(obj)
        k = self.by_addr.get(obj) if c.is_meta else c
        if k is not None and k.guest and k.addr not in self.initialized:
            self._initialize_in_stub(k)
        found = self.find(c, sel)
        if found is None:
            if cls is None and sel != "forwardingTargetForSelector:" and self.lookup(c, "forwardingTargetForSelector:"):
                other = self.send(obj, "forwardingTargetForSelector:", self.sel(sel))
                if other and other != obj:
                    return self.send(other, sel, *args, fargs=fargs, float_result=float_result, full=full)
            for fallback in _FALLBACKS:
                m = self.m
                saved = [m.x(i) for i in range(8)], [m.d(i) for i in range(8)]
                m.set_x(0, obj)
                m.set_x(1, self.sel(sel))
                for i, a in enumerate(args):
                    m.set_x(2 + i, a)
                for i, f in enumerate(fargs):
                    m.set_d(i, f)
                try:
                    if fallback(self, obj, c, sel):
                        return m.d(0) if float_result else m.x(0)
                finally:
                    for i, v in enumerate(saved[0]):
                        m.set_x(i, v)
                    for i, v in enumerate(saved[1]):
                        m.set_d(i, v)
            self.unrecognized(obj, c, sel)             # (goes on with MACLAYER_LENIENT only)
            return (0, 0, (0.0,) * 4) if full else 0.0 if float_result else 0
        kind, target = found
        m = self.m
        if kind == "guest":
            r = m.call_method(target, (obj, self.sel(sel)) + tuple(args), fargs, self.method_types(c, sel) if fargs or full or len(args) > 3 else "")
            if full:
                return r, m.second_result, tuple(m.result_d(i) for i in range(4))
            return m.result_d(0) if float_result else r
        saved = [m.x(i) for i in range(8)], [m.d(i) for i in range(8)]
        try:
            m.set_x(0, obj)
            m.set_x(1, self.sel(sel))
            for i, a in enumerate(args):
                m.set_x(2 + i, a)
            for i, f in enumerate(fargs):
                m.set_d(i, f)
            target(self, obj, sel)
            result = (m.x(0), m.x(1), tuple(m.d(i) for i in range(4))) if full else \
                m.d(0) if float_result else m.x(0)
        finally:
            for i, v in enumerate(saved[0]):
                m.set_x(i, v)
            for i, v in enumerate(saved[1]):
                m.set_d(i, v)
        return result

    def is_kind(self, obj: int, cls_name: str) -> bool:
        if obj == 0:
            return False
        k: Optional[ObjCClass] = self.class_of(obj)
        while k is not None:
            if k.name == cls_name and not k.is_meta:
                return True
            k = k.superclass
        return False


_DATA_PROVIDERS: Dict[str, Callable[[Runtime], int]] = {}
DATA_MODULES: Dict[str, str] = {}


def data_provider(*symbols: str):
    """Decorator: fn(R) -> address of a data symbol (e.g. a cell holding an NSString constant)."""
    def deco(fn):
        for s in symbols:
            _DATA_PROVIDERS[s] = fn
            DATA_MODULES[s] = fn.__module__.rsplit(".", 1)[-1]
        return fn
    return deco


def _R(L) -> Runtime:
    return L.m.objc


# ======================================================================= messaging

@libc("objc_msgSend")
def _objc_msgSend(L):
    R = _R(L)
    R.dispatch(L.arg(0), R.sel_name(L.arg(1)))


def _super_dispatch(L, skip_self: bool) -> None:
    R = _R(L)
    sup = L.arg(0)
    recv, cls_addr = L.m.u64(sup), L.m.u64(sup + 8)
    c = R.by_addr.get(cls_addr) or R.realize(cls_addr)
    start = c.superclass if skip_self else c
    L.m.set_x(0, recv)
    if start is None:
        R.unrecognized(recv, c, R.sel_name(L.arg(1)))
    R.dispatch(recv, R.sel_name(L.arg(1)), start)


@libc("objc_msgSendSuper2", "objc_msgSendSuper2_stret")
def _objc_msgSendSuper2(L):
    _super_dispatch(L, True)


@libc("objc_msgSendSuper", "objc_msgSendSuper_stret")
def _objc_msgSendSuper(L):
    _super_dispatch(L, False)


@libc("objc_msgSend_stret", "objc_msgSend_fpret", "objc_msgSend_fp2ret")
def _objc_msgSend_variants(L):
    _objc_msgSend(L)


@libc("objc_alloc", "objc_allocWithZone")
def _objc_alloc(L):
    R = _R(L)
    cls = L.arg(0)
    L.ret(R.send(cls, "alloc"))
    if R.sending is not None and cls:
        R.sending.remember_size(R.class_at(cls))


@libc("objc_alloc_init")
def _objc_alloc_init(L):
    R = _R(L)
    cls = L.arg(0)
    obj = R.send(cls, "alloc")
    if R.sending is not None and cls:
        R.sending.remember_size(R.class_at(cls))
    L.ret(R.send(obj, "init"))


@libc("objc_opt_new")
def _objc_opt_new(L):
    R = _R(L)
    L.ret(R.send(L.arg(0), "new"))


@libc("objc_opt_class")
def _objc_opt_class(L):
    R = _R(L)
    obj = L.arg(0)
    if obj == 0:
        return L.ret(0)
    c = R.class_of(obj)
    L.ret(obj if c.is_meta else c.addr)


@libc("objc_opt_isKindOfClass")
def _objc_opt_isKindOfClass(L):
    R = _R(L)
    obj, cls = L.arg(0), L.arg(1)
    if obj == 0:
        return L.ret(0)
    k = R.class_of(obj)
    while k is not None:
        if k.addr == cls:
            return L.ret(1)
        k = k.superclass
    L.ret(0)


@libc("objc_opt_respondsToSelector")
def _objc_opt_respondsToSelector(L):
    R = _R(L)
    L.ret(1 if R.responds(L.arg(0), R.sel_name(L.arg(1))) else 0)


@libc("objc_opt_self")
def _objc_opt_self(L):
    L.ret(L.arg(0))


# ======================================================================= memory management (ARC)
# Objects are never freed (a converted app's lifetime is one session), so reference counting
# reduces to returning the object.

@libc("objc_retain", "objc_autorelease", "objc_retainAutorelease", "objc_retainAutoreleasedReturnValue",
      "objc_autoreleaseReturnValue", "objc_retainAutoreleaseReturnValue", "objc_claimAutoreleasedReturnValue",
      "objc_unsafeClaimAutoreleasedReturnValue", "objc_retain_autorelease")
def _objc_retain(L):
    L.ret(L.arg(0))


@libc("objc_release", "objc_autoreleasePoolPop", "objc_sync_exit_noop")
def _objc_release(L):
    pass


@libc("objc_autoreleasePoolPush")
def _objc_pool_push(L):
    L.ret(1)


@libc("objc_storeStrong")
def _objc_storeStrong(L):
    L.m.put_u64(L.arg(0), L.arg(1))


@libc("objc_storeWeak", "objc_initWeak", "objc_storeWeakOrNil", "objc_initWeakOrNil")
def _objc_storeWeak(L):
    if _R(L).swift_retain:
        _R(L).hold(L.arg(1))             # (weak references are not cleared here, so the object has to stay)
    L.m.put_u64(L.arg(0), L.arg(1))
    L.ret(L.arg(1))


@libc("objc_loadWeakRetained", "objc_loadWeak")
def _objc_loadWeak(L):
    L.ret(L.m.u64(L.arg(0)))


@libc("objc_destroyWeak")
def _objc_destroyWeak(L):
    L.m.put_u64(L.arg(0), 0)


@libc("objc_copyWeak")
def _objc_copyWeak(L):
    L.m.put_u64(L.arg(0), L.m.u64(L.arg(1)))


@libc("objc_moveWeak")
def _objc_moveWeak(L):
    L.m.put_u64(L.arg(0), L.m.u64(L.arg(1)))
    L.m.put_u64(L.arg(1), 0)


@libc("objc_getProperty")
def _objc_getProperty(L):
    L.ret(L.m.u64(L.arg(0) + L.sarg(2)))


def _set_property(L, obj: int, offset: int, value: int, copy: bool) -> None:
    R = _R(L)
    if copy and value:
        value = R.send(value, "copy")
    if R.swift_retain:
        R.count_up(value)                # the object gives it back when it goes
    L.m.put_u64(obj + offset, value)


@libc("objc_setProperty_atomic", "objc_setProperty_nonatomic")
def _objc_setProperty_simple(L):
    _set_property(L, L.arg(0), L.sarg(3), L.arg(2), False)


@libc("objc_setProperty_atomic_copy", "objc_setProperty_nonatomic_copy")
def _objc_setProperty_copy(L):
    _set_property(L, L.arg(0), L.sarg(3), L.arg(2), True)


@libc("objc_setProperty")
def _objc_setProperty(L):
    # objc_setProperty(self, _cmd, offset, newValue, atomic, shouldCopy)
    _set_property(L, L.arg(0), L.sarg(2), L.arg(3), bool(L.arg(5) & 0xFF))


@libc("objc_copyStruct", "objc_copyCppObjectAtomic")
def _objc_copyStruct(L):
    L.m.write(L.arg(0), L.m.read(L.arg(1), L.arg(2)))


@libc("objc_sync_enter", "objc_sync_exit")
def _objc_sync(L):
    """@synchronized: a recursive lock for each object."""
    from .threads import _lock, _unlock

    key = L.arg(0) + 1 if L.arg(0) else 0                    # (no pthread mutex has an odd address)
    if key and L.stub_kind == "objc_sync_enter" and not _lock(L, key, False):
        return                                               # another thread has it: this call runs again
    if key and L.stub_kind == "objc_sync_exit":
        _unlock(L, key)
    L.ret(0)


@libc("objc_enumerationMutation")
def _objc_enumerationMutation(L):
    from .exceptions import throw

    R = _R(L)
    throw(R, "NSGenericException", f"*** Collection <{R.class_of(L.arg(0)).name}: {L.arg(0):#x}> was mutated "
                                   "while being enumerated.")


@libc("objc_setAssociatedObject")
def _objc_setAssociatedObject(L):
    """(In programs with frameworks the compiled one in tools/macrun-collections answers.)"""
    value = L.arg(2)
    if value and L.arg(3) & 3 == 3:
        value = _R(L).send(value, "copy")
    else:
        _R(L).hold(value)
    _R(L).assoc[(L.arg(0), L.arg(1))] = value


@libc("objc_getAssociatedObject")
def _objc_getAssociatedObject(L):
    L.ret(_R(L).assoc.get((L.arg(0), L.arg(1)), 0))


@libc("objc_removeAssociatedObjects")
def _objc_removeAssociatedObjects(L):
    R = _R(L)
    for k in [k for k in R.assoc if k[0] == L.arg(0)]:
        del R.assoc[k]


# ======================================================================= blocks

BLOCK_HAS_COPY_DISPOSE = 1 << 25


# A copied block's count of references is in its flags, two to each, as machine code changes it too (tools/macrun-arc/arc.s).
BLOCK_COUNT, BLOCK_ONE, BLOCK_NEEDS_FREE = 0xFFFE, 2, 1 << 24


@libc("_Block_copy", "objc_retainBlock")
def _block_copy(L):
    """Of one on the stack: the machine code sees to the others, except in programs without it."""
    R = _R(L)
    b = L.arg(0)
    if not b:
        return L.ret(0)
    if R.m.u64(b) != R.host("__NSStackBlock").addr:
        if R.m.u64(b) == R.host("__NSMallocBlock").addr:
            R.m.write(b + 8, struct.pack("<I", R.m.u32(b + 8) + BLOCK_ONE))
        return L.ret(b)   # global blocks live forever
    flags = R.m.u32(b + 8)
    desc = R.m.u64(b + 24)
    size = R.m.u64(desc + 8)
    heap = L.malloc_(size)
    L.m.write(heap, L.m.read(b, size))
    L.m.put_u64(heap, R.host("__NSMallocBlock").addr)
    L.m.write(heap + 8, struct.pack("<I", flags & ~0xFFFF | BLOCK_NEEDS_FREE | BLOCK_ONE))
    if flags & BLOCK_HAS_COPY_DISPOSE:
        copy_helper = R.m.u64(desc + 16)
        if copy_helper:
            L.m.call(copy_helper, heap, b)
    L.ret(heap)


@libc("_Block_release")
def _block_release_fn(L):
    block_release(_R(L), L.arg(0))


def block_release(R: Runtime, b: int) -> None:
    """The last release of a copied block runs its dispose helper, which releases what it captured (the
    Swift runtime checks that: a closure still referenced after a non-escaping call aborts the program).
    The block's memory is kept, as all objects' is here."""
    if not b or R.m.u64(b) != R.host("__NSMallocBlock").addr:
        return
    flags = R.m.u32(b + 8)
    if not flags & BLOCK_COUNT:
        return                                             # (gone already)
    R.m.write(b + 8, struct.pack("<I", flags - BLOCK_ONE))
    if flags & BLOCK_COUNT == BLOCK_ONE and flags & BLOCK_HAS_COPY_DISPOSE:
        dispose = R.m.u64(R.m.u64(b + 24) + 24)
        if dispose:
            R.m.call(dispose, b)


# what _Block_object_assign/_dispose are told about a captured variable
BLOCK_FIELD_IS_BLOCK = 7
BLOCK_FIELD_IS_BYREF = 8
BLOCK_BYREF_CALLER = 128
BYREF_NEEDS_FREE = 1 << 24                       # in the box's own flags: it lives on the heap


@libc("_Block_object_assign")
def _block_object_assign(L):
    """A block being copied captures a variable: a block is copied too, a __block variable's box moves
    to the heap (once, shared by every block and the function that declared it); an object is stored
    (objects are not counted here)."""
    dest, value, flags = L.arg(0), L.arg(1), L.arg(2) & 0xFFFFFFFF
    if value and not flags & BLOCK_BYREF_CALLER:
        if flags & 0xF == BLOCK_FIELD_IS_BLOCK:
            value = L.m.call(L.m.stub_for("__Block_copy"), value)
        elif flags & BLOCK_FIELD_IS_BYREF:
            value = _byref_copy(L, value)
        else:
            _R(L).hold(value)
    L.m.put_u64(dest, value)


def _byref_copy(L, src: int) -> int:
    # struct { void *isa; box *forwarding; int32 flags; uint32 size; [keep, destroy;] ... }
    m = L.m
    box = m.u64(src + 8)
    refs = _R(L).data_cells.setdefault("byref-refs", {})
    flags, size = struct.unpack("<iI", m.read(box + 16, 8))
    if flags & BYREF_NEEDS_FREE:
        refs[box] = refs.get(box, 0) + 1
        return box
    heap = L.malloc_(size)
    m.write(heap, m.read(src, size))
    m.write(heap + 16, struct.pack("<i", flags | BYREF_NEEDS_FREE))
    m.put_u64(heap + 8, heap)
    m.put_u64(src + 8, heap)                     # the declaring function goes on with the heap's copy
    refs[heap] = 2                               # that function's reference and the block's
    if flags & BLOCK_HAS_COPY_DISPOSE:
        m.call(m.u64(src + 24), heap, src)
    return heap


@libc("_Block_object_dispose")
def _block_object_dispose(L):
    value, flags = L.arg(0), L.arg(1) & 0xFFFFFFFF
    if not value or flags & BLOCK_BYREF_CALLER:
        return
    if flags & 0xF == BLOCK_FIELD_IS_BLOCK:
        block_release(_R(L), value)
    elif flags & BLOCK_FIELD_IS_BYREF:
        box = L.m.u64(value + 8)
        refs = _R(L).data_cells.setdefault("byref-refs", {})
        if box not in refs:
            return
        refs[box] -= 1
        if refs[box] == 0:
            del refs[box]
            if struct.unpack("<i", L.m.read(box + 16, 4))[0] & BLOCK_HAS_COPY_DISPOSE:
                L.m.call(L.m.u64(box + 32), box)


def call_block(R: Runtime, block: int, *args: int, fargs: Tuple[float, ...] = ()) -> int:
    """Invoke an Objective-C block from Python."""
    if not block:
        return 0
    return R.m.call_method(R.m.u64(block + 16), (block,) + tuple(args), fargs, block_types(R, block) if fargs else "")


def block_types(R: Runtime, block: int) -> str:
    """The type encoding a block carries: "v16@?0@8"."""
    flags = R.m.u32(block + 8)
    if not flags & 1 << 30:                               # BLOCK_HAS_SIGNATURE
        return ""
    at = R.m.u64(block + 24) + 16 + (16 if flags & BLOCK_HAS_COPY_DISPOSE else 0)
    types = R.m.u64(at)
    return R.m.cstr(types).decode("latin-1") if types else ""


# ======================================================================= introspection

@libc("objc_getClass", "objc_lookUpClass", "objc_getRequiredClass")
def _objc_getClass(L):
    R = _R(L)
    name = L.s(0).decode()
    c = R.by_name.get(name)
    if c is None and name in _HOST_CLASSES:
        c = R.host(name)
    L.ret(c.addr if c else 0)


@libc("objc_getMetaClass")
def _objc_getMetaClass(L):
    R = _R(L)
    c = R.by_name.get(L.s(0).decode())
    L.ret(c.meta.addr if c else 0)


@libc("sel_registerName", "sel_getUid")
def _sel_registerName(L):
    L.ret(_R(L).sel(L.s(0).decode()))


@libc("sel_getName")
def _sel_getName(L):
    L.ret(_R(L).sel(_R(L).sel_name(L.arg(0)) if L.arg(0) else "<null selector>"))


@libc("sel_isEqual")
def _sel_isEqual(L):
    R = _R(L)
    L.ret(1 if R.sel_name(L.arg(0)) == R.sel_name(L.arg(1)) else 0)


@libc("object_getClass")
def _object_getClass(L):
    # the isa itself: the Swift runtime asks about classes it is still building, too early to realize
    L.ret(L.m.u64(L.arg(0)) & 0x00007FFFFFFFFFF8 if L.arg(0) else 0)


@libc("object_getClassName", "class_getName")
def _class_getName(L):
    R = _R(L)
    obj = L.arg(0)
    if not obj:
        return L.ret(R._cstr("nil"))
    c = R.by_addr.get(obj) if L.stub_kind == "class_getName" else R.class_of(obj)
    key = "name:" + (c.name if c else "?")
    if key not in R.data_cells:
        R.data_cells[key] = R._cstr(c.public if c else "?")
    L.ret(R.data_cells[key])


@libc("class_getSuperclass")
def _class_getSuperclass(L):
    c = _R(L).by_addr.get(L.arg(0))
    L.ret(c.superclass.addr if c and c.superclass else 0)


@libc("class_isMetaClass")
def _class_isMetaClass(L):
    c = _R(L).by_addr.get(L.arg(0))
    L.ret(1 if c and c.is_meta else 0)


@libc("class_respondsToSelector")
def _class_respondsToSelector(L):
    R = _R(L)
    c = R.by_addr.get(L.arg(0))
    L.ret(1 if c and R.lookup(c, R.sel_name(L.arg(1))) else 0)


@libc("class_getInstanceSize")
def _class_getInstanceSize(L):
    c = _R(L).by_addr.get(L.arg(0))
    L.ret(c.instance_size if c else 0)


@libc("class_createInstance")
def _class_createInstance(L):
    R = _R(L)
    c = R.by_addr.get(L.arg(0))
    L.ret(R.alloc(c, L.arg(1)) if c else 0)


@libc("objc_begin_catch", "objc_end_catch", "objc_terminate")
def _objc_catch(L):
    L.ret(L.arg(0))


__all__ = ["Runtime", "host_class", "method", "classmethod_", "data_provider", "call_block", "ObjCError"]


# ======================================================================= reflection (libobjc)

def _method_record(R: Runtime, c: ObjCClass, sel: str) -> int:
    """A method_t {SEL name, const char *types, IMP imp} for (class, selector), made once."""
    records = R.data_cells.setdefault("method_records", {})
    owner: Optional[ObjCClass] = c
    while owner is not None and sel not in owner.methods:
        owner = owner.superclass                 # a Method belongs to the class that implements it
    if owner is None:
        return 0
    c = owner
    key = (c.addr, sel)
    if key in records:
        return records[key]
    imp = implementation(R, c, sel)
    rec = R.m.alloc_data(24)
    R.m.put_u64(rec, R.sel(sel))
    R.m.put_u64(rec + 8, R.data_cells.get("empty_types") or R.data_cells.setdefault("empty_types", R._cstr("v16@0:8")))
    R.m.put_u64(rec + 16, imp)
    records[key] = rec
    R.data_cells.setdefault("method_owner", {})[rec] = (c, sel)
    return rec


@libc("class_getInstanceMethod", "class_getClassMethod")
def _class_get_method(L):
    R = _R(L)
    if not L.arg(0):
        return L.ret(0)
    c = R.class_at(L.arg(0))
    if L.stub_kind == "class_getClassMethod" and not c.is_meta and c.meta is not None:
        c = c.meta
    L.ret(_method_record(R, c, R.sel_name(L.arg(1))))


def implementation(R: Runtime, c: ObjCClass, sel: str) -> int:
    """The IMP of a method. One of maclayer's gets a stub of its own that runs exactly it, whatever the
    program puts in its place (a swizzled method calls the original through this)."""
    found = R.lookup(c, sel)
    if found is None:
        return R.m.stub_for("_objc_msgSend") or 0    # as _objc_msgForward would: says what is missing
    if found[0] == "guest":
        return found[1]
    fn = found[1]
    known = R.data_cells.setdefault("host_imps", {})
    if (fn, sel) not in known:
        known[(fn, sel)] = R.m._make_stub(f"{fn.__name__}[{sel}]", lambda: R.m.host_method(fn, sel))
    return known[(fn, sel)]


@libc("class_getMethodImplementation", "class_getMethodImplementation_stret")
def _class_get_imp(L):
    R = _R(L)
    L.ret(implementation(R, R.class_at(L.arg(0)), R.sel_name(L.arg(1))) if L.arg(0) else 0)


@libc("method_getImplementation")
def _method_get_imp(L):
    L.ret(L.m.u64(L.arg(0) + 16) if L.arg(0) else 0)


@libc("method_getName")
def _method_get_name(L):
    L.ret(L.m.u64(L.arg(0)) if L.arg(0) else 0)


@libc("method_getTypeEncoding")
def _method_get_types(L):
    L.ret(L.m.u64(L.arg(0) + 8) if L.arg(0) else 0)


@libc("method_setImplementation")
def _method_set_imp(L):
    R = _R(L)
    rec, imp = L.arg(0), L.arg(1)
    if not rec:
        return L.ret(0)
    old = L.m.u64(rec + 16)
    L.m.put_u64(rec + 16, imp)
    owner = R.data_cells.get("method_owner", {}).get(rec)
    if owner:
        owner[0].methods[owner[1]] = ("guest", imp)
        R.cache.clear()
    L.ret(old)


@libc("class_addMethod", "class_replaceMethod")
def _class_add_method(L):
    R = _R(L)
    c = R.class_at(L.arg(0))
    sel = R.sel_name(L.arg(1))
    old = c.methods.get(sel)
    if L.stub_kind == "class_addMethod" and old is not None:
        return L.ret(0)
    previous = implementation(R, c, sel) if old is not None else 0
    c.methods[sel] = ("guest", L.arg(2))
    R.cache.clear()
    if L.arg(3):
        R.imp_type_ptrs.setdefault(L.arg(2), L.arg(3))
    rec = R.data_cells.get("method_records", {}).get((c.addr, sel))
    if rec:
        L.m.put_u64(rec + 16, L.arg(2))          # (a Method the program holds stays the class's method)
    L.ret(1 if L.stub_kind == "class_addMethod" else previous)


# --- protocols: an object per name (guest protocol_t records carry their name at +8)

def _protocol_name(R: Runtime, proto: int) -> str:
    names = R.data_cells.get("protocol_names", {})
    if proto in names:
        return names[proto]
    try:
        return R.m.cstr(R.m.u64(proto + 8)).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""


@libc("objc_getProtocol")
def _objc_get_protocol(L):
    R = _R(L)
    name = L.s(0).decode("utf-8", "replace")
    protos = R.data_cells.setdefault("protocols", {})
    if name not in protos:
        p = R.m.alloc_data(96)
        R.m.put_u64(p, R.host("Protocol").addr)
        R.m.put_u64(p + 8, R._cstr(name))
        protos[name] = p
        R.data_cells.setdefault("protocol_names", {})[p] = name
    L.ret(protos[name])


@libc("protocol_getName")
def _protocol_get_name(L):
    L.ret(L.m.u64(L.arg(0) + 8) if L.arg(0) else 0)   # both kinds keep their name pointer at +8


@libc("protocol_isEqual")
def _protocol_equal(L):
    R = _R(L)
    L.ret(1 if L.arg(0) == L.arg(1) or _protocol_name(R, L.arg(0)) == _protocol_name(R, L.arg(1)) else 0)


@libc("protocol_conformsToProtocol")
def _protocol_conforms(L):
    R = _R(L)
    a, b = L.arg(0), L.arg(1)
    if not a or not b:
        return L.ret(0)
    want = _protocol_name(R, b)
    names = [_protocol_name(R, a)]
    if a not in R.data_cells.get("protocol_names", {}) and L.m.u64(a + 16):
        names += R._protocol_names(L.m.u64(a + 16))
    L.ret(1 if want in names else 0)


# the protocols Foundation's own (host) classes adopt
_HOST_PROTOCOLS = {"NSObject": ["NSObject"], "NSString": ["NSCopying", "NSMutableCopying", "NSSecureCoding", "NSCoding"],
                   "NSArray": ["NSCopying", "NSMutableCopying", "NSSecureCoding", "NSCoding", "NSFastEnumeration"],
                   "NSDictionary": ["NSCopying", "NSMutableCopying", "NSSecureCoding", "NSCoding", "NSFastEnumeration"],
                   "NSSet": ["NSCopying", "NSMutableCopying", "NSSecureCoding", "NSCoding", "NSFastEnumeration"],
                   "NSNumber": ["NSCopying", "NSSecureCoding", "NSCoding"], "NSValue": ["NSCopying", "NSSecureCoding"],
                   "NSData": ["NSCopying", "NSMutableCopying", "NSSecureCoding"], "NSDate": ["NSCopying", "NSSecureCoding"],
                   "NSURL": ["NSCopying", "NSSecureCoding"], "NSError": ["NSCopying", "NSSecureCoding"],
                   "NSEnumerator": ["NSFastEnumeration"]}


def class_conforms(R: Runtime, c: Optional[ObjCClass], name: str) -> bool:
    while c is not None:
        if name in c.protocols or name in _HOST_PROTOCOLS.get(c.name, ()):
            return True
        c = c.superclass
    return False


@libc("class_conformsToProtocol")
def _class_conforms(L):
    R = _R(L)
    if not L.arg(0) or not L.arg(1):
        return L.ret(0)
    L.ret(1 if class_conforms(R, R.class_at(L.arg(0)), _protocol_name(R, L.arg(1))) else 0)


# --- ivars: ivar_t {int32 *offset; const char *name; const char *type; uint32 align, size}

@libc("class_copyIvarList")
def _class_copy_ivars(L):
    R = _R(L)
    c = R.class_at(L.arg(0)) if L.arg(0) else None
    ivars = list(c.ivars.items()) if c is not None else []
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<I", len(ivars)))
    if not ivars:
        return L.ret(0)
    arr = L.malloc_(8 * len(ivars))
    for i, (name, off) in enumerate(ivars):
        rec = L.m.alloc_data(32)
        cell = L.m.alloc_data(4)
        L.m.write(cell, struct.pack("<i", off))
        L.m.put_u64(rec, cell)
        L.m.put_u64(rec + 8, R._cstr(name))
        L.m.put_u64(rec + 16, R._cstr("@"))
        L.m.write(rec + 24, struct.pack("<II", 3, 8))
        L.m.put_u64(arr + 8 * i, rec)
    L.ret(arr)


@libc("ivar_getOffset")
def _ivar_offset(L):
    L.ret(struct.unpack("<i", L.m.read(L.m.u64(L.arg(0)), 4))[0] & 0xFFFFFFFFFFFFFFFF if L.arg(0) else 0)


@libc("ivar_getName")
def _ivar_name(L):
    L.ret(L.m.u64(L.arg(0) + 8) if L.arg(0) else 0)


@libc("ivar_getTypeEncoding")
def _ivar_type(L):
    L.ret(L.m.u64(L.arg(0) + 16) if L.arg(0) else 0)


# ======================================================================= blocks made by maclayer

@libc("maclayer_block_invoke")
def _host_block_invoke(L):
    R = _R(L)
    result = R.data_cells["host_blocks"][L.m.u64(L.arg(0) + 32)](L)
    L.ret(int(result or 0))


def host_block(R: Runtime, fn) -> int:
    """A block to hand to the program that calls fn(L) in Python: its arguments are L.arg(1), L.arg(2)..."""
    blocks = R.data_cells.setdefault("host_blocks", [])
    blocks.append(fn)
    b = R.m.alloc_data(48)
    R.m.write(b, struct.pack("<QiiQQQ", R.host("__NSGlobalBlock").addr, 1 << 28, 0,
                             R.m.stub_for("_maclayer_block_invoke"), b + 40, len(blocks) - 1))
    return b

"""Objective-C headers of macOS frameworks for maclayer's Swift SDK, made from the descriptions the objc2 project publishes
(https://github.com/madsmtm/objc2, "Zlib OR Apache-2.0 OR MIT").

    python tools/macrun-swift/headers.py <folder of unpacked objc2-*-0.3.2 crates>

A framework's own header in sdk/ says what maclayer's overlays were written against, with the names Swift is to see; the generated
<Framework>Generated.h, which it includes last, has everything else: classes, methods, protocols, enumerations, constants, functions."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

HERE = Path(__file__).resolve().parent
FRAMEWORKS = HERE / "sdk" / "System" / "Library" / "Frameworks"
CRATES = {"CoreFoundation": "objc2-core-foundation", "CoreGraphics": "objc2-core-graphics", "Foundation": "objc2-foundation", "Metal": "objc2-metal", "CoreText":
          "objc2-core-text", "QuartzCore": "objc2-quartz-core", "AppKit": "objc2-app-kit"}

SCALARS = {"c_double": "double", "c_float": "float", "c_int": "int", "c_uint": "unsigned int", "c_char": "char", "c_uchar": "unsigned char",
           "c_schar": "signed char", "c_short": "short", "c_ushort": "unsigned short", "c_long": "long", "c_ulong": "unsigned long",
           "c_longlong": "long long", "c_ulonglong": "unsigned long long", "c_void": "void", "bool": "BOOL", "Bool": "BOOL", "u8": "uint8_t",
           "u16": "uint16_t", "u32": "uint32_t", "u64": "uint64_t", "i8": "int8_t", "i16": "int16_t", "i32": "int32_t", "i64": "int64_t",
           "f32": "float", "f64": "double", "usize": "size_t", "isize": "intptr_t", "unichar": "unichar", "FourCharCode": "uint32_t",
           "OSType": "uint32_t", "libc::pid_t": "int", "pid_t": "int", "libc::FILE": "void", "libc::timespec": "void", "libc::dev_t": "int", "libc::boolean_t": "int", "libc::mach_port_t": "unsigned int",
           "libc::uid_t": "unsigned int", "libc::gid_t": "unsigned int", "libc::off_t": "long long", "libc::mode_t": "unsigned short", "c_bool": "bool", "wchar_t": "int", "CFBundleRefNum": "int"}
# the initializers a subclass calls (with none named it takes over its superclass's)
DESIGNATED = {"NSText": ("initWithFrame:", "initWithCoder:"), "NSTextView": ("initWithFrame:textContainer:", "initWithCoder:"),
              "NSRulerView": ("initWithScrollView:orientation:", "initWithCoder:"), "NSPopUpButton": ("initWithFrame:pullsDown:", "initWithCoder:")}
# enumerations whose Swift names do not follow from their own (the others: the class they begin with, a dot, the rest)
NESTED = {
    "NSEventType": "NSEvent.EventType", "NSEventMask": "NSEvent.EventTypeMask", "NSEventSubtype": "NSEvent.EventSubtype",
    "NSAutoresizingMaskOptions": "NSView.AutoresizingMask", "NSBorderType": "NSBorderType", "NSButtonType": "NSButton.ButtonType",
    "NSBezelStyle": "NSButton.BezelStyle", "NSWindowButton": "NSWindow.ButtonType", "NSSliderType": "NSSlider.SliderType",
    "NSTickMarkPosition": "NSSlider.TickMarkPosition", "NSSegmentStyle": "NSSegmentedControl.Style", "NSLayoutAttribute":
    "NSLayoutConstraint.Attribute", "NSLayoutRelation": "NSLayoutConstraint.Relation", "NSLayoutFormatOptions":
    "NSLayoutConstraint.FormatOptions", "NSLayoutConstraintOrientation": "NSLayoutConstraint.Orientation",
    "NSScrollerStyle": "NSScroller.Style", "NSScrollerPart": "NSScroller.Part", "NSUsableScrollerParts": "NSScroller.UsableParts",
    "NSScrollElasticity": "NSScrollView.Elasticity", "NSPopUpArrowPosition": "NSPopUpButton.ArrowPosition",
    "NSControlSize": "NSControl.ControlSize", "NSCellImagePosition": "NSControl.ImagePosition", "NSCellType": "NSCell.CellType",
    "NSCellAttribute": "NSCell.Attribute", "NSCellStyleMask": "NSCell.StyleMask", "NSCellHitResult": "NSCell.HitResult",
    "NSControlTint": "NSControlTint", "NSBitmapImageFileType": "NSBitmapImageRep.FileType", "NSTIFFCompression":
    "NSBitmapImageRep.TIFFCompression", "NSBitmapFormat": "NSBitmapImageRep.Format", "NSTrackingAreaOptions": "NSTrackingArea.Options",
    "NSTabViewType": "NSTabView.TabType", "NSTabPosition": "NSTabView.TabPosition", "NSTabState": "NSTabViewItem.State",
    "NSToolbarDisplayMode": "NSToolbar.DisplayMode", "NSToolbarSizeMode": "NSToolbar.SizeMode", "NSSplitViewDividerStyle":
    "NSSplitView.DividerStyle", "NSStackViewGravity": "NSStackView.Gravity", "NSStackViewDistribution": "NSStackView.Distribution",
    "NSStackViewVisibilityPriority": "NSStackView.VisibilityPriority", "NSMatrixMode": "NSMatrix.Mode",
    "NSRequestUserAttentionType": "NSApplication.RequestUserAttentionType", "NSTouchPhase": "NSTouch.Phase",
    "NSSpringLoadingHighlight": "NSSpringLoadingHighlight", "NSPressureBehavior": "NSEvent.PressureBehavior",
    "NSFontTraitMask": "NSFontTraitMask", "NSFontSymbolicTraits": "NSFontDescriptor.SymbolicTraits",
    "NSBezierPathElement": "NSBezierPath.ElementType", "NSLineCapStyle": "NSBezierPath.LineCapStyle", "NSLineJoinStyle":
    "NSBezierPath.LineJoinStyle", "NSWindingRule": "NSBezierPath.WindingRule", "NSDatePickerElementFlags": "NSDatePicker.ElementFlags",
    "NSDatePickerMode": "NSDatePicker.Mode", "NSDatePickerStyle": "NSDatePicker.Style", "NSColorPanelMode": "NSColorPanel.Mode",
    "NSPopoverBehavior": "NSPopover.Behavior", "NSPopoverAppearance": "NSPopover.Appearance", "NSImageDynamicRange": "NSImage.DynamicRange",
    "NSPrintingPaginationMode": "NSPrintInfo.PaginationMode", "NSPaperOrientation": "NSPrintInfo.PaperOrientation",
    "NSUnderlineStyle": "NSUnderlineStyle", "NSCollectionViewItemHighlightState": "NSCollectionViewItem.HighlightState",
    "NSAlertStyle": "NSAlert.Style", "NSAnimationCurve": "NSAnimation.Curve", "NSAnimationBlockingMode": "NSAnimation.BlockingMode",
    "NSLevelIndicatorStyle": "NSLevelIndicator.Style", "NSRuleEditorNestingMode": "NSRuleEditor.NestingMode",
    "NSBoxType": "NSBox.BoxType", "NSTitlePosition": "NSBox.TitlePosition", "NSProgressIndicatorStyle": "NSProgressIndicator.Style",
    "NSTokenStyle": "NSTokenField.TokenStyle", "NSColorType": "NSColor.ColorType", "NSColorSystemEffect": "NSColor.SystemEffect",
    "NSColorSpaceModel": "NSColorSpace.Model", "NSWorkspaceLaunchOptions": "NSWorkspace.LaunchOptions",
    "NSInlinePresentationIntent": "InlinePresentationIntent", "NSHapticFeedbackPattern": "NSHapticFeedbackManager.FeedbackPattern",
    "NSHapticFeedbackPerformanceTime": "NSHapticFeedbackManager.PerformanceTime", "NSPasteboardType": "NSPasteboard.PasteboardType",  "NSGestureRecognizerState": "NSGestureRecognizer.State", "NSDraggingFormation": "NSDraggingFormation", "NSDraggingContext": "NSDraggingContext",
}
PLAIN = {"NSTextAlignment", "NSTextMovement", "NSImageScaling", "NSUserInterfaceLayoutDirection", "NSWritingDirection", "NSFocusRingPlacement",
         "NSFocusRingType", "NSAccessibilityRole", "NSTextLayoutOrientation", "NSTextInputTraitType", "NSTextBlockValueType",
         "NSTextContentType", "NSDragOperation", "NSStringCompareOptions", "NSUserInterfaceLayoutOrientation", "NSBackgroundStyle",
         "NSTextCursorAccessoryPlacement", "NSTextSelectionAffinity", "NSTextInsertionIndicatorDisplayMode"}
# Core Foundation's objects that are not const where they are declared
CHANGING = {"CFRunLoop", "CFRunLoopSource", "CFRunLoopObserver", "CFRunLoopTimer", "CFMachPort", "CFMessagePort", "CFSocket", "CFBundle", "CFPlugIn",
            "CFReadStream", "CFWriteStream", "CFNotificationCenter", "CFTree", "CFUserNotification", "CFCalendar", "CFDateFormatter",
            "CFNumberFormatter", "CFBinaryHeap", "CFFileDescriptor", "CFFileSecurity", "CFStringTokenizer", "CFURLEnumerator", "CFPlugInInstance",
            "CFXMLParser", "CGColor", "CGColorSpace", "CGContext", "CGImage", "CGImageSource", "CGFont", "CGFunction", "CGGradient", "CGLayer",
            "CGPattern", "CGShading", "CGPDFDocument", "CGPDFPage", "CGDataProvider", "CGDataConsumer", "CGEvent", "CGEventSource", "CGDisplayMode",
            "CGPSConverter", "CGDisplayStream", "CGDisplayStreamUpdate", "CGPDFContentStream", "CGPDFOperatorTable", "CGPDFScanner"}
# Foundation's classes and protocols that lose their NS in Swift
WITHOUT_NS = set("""Bundle ByteCountFormatter CachedURLResponse DateComponentsFormatter DateFormatter DateIntervalFormatter Dimension
DistributedNotificationCenter EnergyFormatter FileHandle FileManager FileManagerDelegate FileWrapper Formatter Host HTTPCookie
HTTPCookieStorage HTTPURLResponse InputStream ISO8601DateFormatter JSONSerialization LengthFormatter ListFormatter MassFormatter
MeasurementFormatter MessagePort NetService NetServiceDelegate NetServiceBrowser NetServiceBrowserDelegate NotificationCenter
NotificationQueue NumberFormatter Operation BlockOperation OperationQueue OutputStream PersonNameComponentsFormatter Pipe Port PortDelegate
PortMessage ProcessInfo Progress ProgressReporting PropertyListSerialization RelativeDateTimeFormatter RunLoop Scanner SocketPort Stream
StreamDelegate Thread Timer UndoManager Unit UnitAcceleration UnitAngle UnitArea UnitConcentrationMass UnitConverter UnitConverterLinear
UnitDispersion UnitDuration UnitElectricCharge UnitElectricCurrent UnitElectricPotentialDifference UnitElectricResistance UnitEnergy
UnitFrequency UnitFuelEfficiency UnitIlluminance UnitInformationStorage UnitLength UnitMass UnitPower UnitPressure UnitSpeed UnitTemperature
UnitVolume URLAuthenticationChallenge URLAuthenticationChallengeSender URLCache URLCredential URLCredentialStorage URLProtectionSpace
URLProtocol URLProtocolClient URLResponse URLSession URLSessionConfiguration URLSessionDataDelegate URLSessionDataTask URLSessionDelegate
URLSessionDownloadDelegate URLSessionDownloadTask URLSessionStreamDelegate URLSessionStreamTask URLSessionTask URLSessionTaskDelegate
URLSessionTaskMetrics URLSessionTaskTransactionMetrics URLSessionUploadTask URLSessionWebSocketDelegate URLSessionWebSocketMessage
URLSessionWebSocketTask UserDefaults ValueTransformer XMLDocument XMLDTD XMLDTDNode XMLElement XMLNode XMLParser XMLParserDelegate
URLDownload URLDownloadDelegate URLConnection URLConnectionDelegate""".split())
# constants and methods whose names in Swift do not follow from their own
CONSTANTS = {"NSDefaultRunLoopMode": "NSRunLoopMode.default", "NSRunLoopCommonModes": "NSRunLoopMode.common",
             "NSModalPanelRunLoopMode": "NSRunLoopMode.modalPanel", "NSEventTrackingRunLoopMode": "NSRunLoopMode.eventTracking",
             "NSConnectionReplyMode": "NSRunLoopMode.connectionReply", "NSViewNoIntrinsicMetric": "NSView.noIntrinsicMetric",
             "NSImageHintCTM": "NSImage.HintKey.ctm", "NSImageHintInterpolation": "NSImage.HintKey.interpolation",
             "NSLanguageIdentifierAttributeName": "NSAttributedString.Key.languageIdentifier", "kCFRunLoopDefaultMode": "CFRunLoopMode.defaultMode", "kCFRunLoopCommonModes": "CFRunLoopMode.commonModes"}
SWIFT_METHODS = {("NSAppearance", "bestMatchFromAppearancesWithNames:"): "bestMatch(from:)", ("NSTask", "launchAndReturnError:"): "run()",
                 ("NSNotificationCenter", "postNotificationName:object:"): "post(name:object:)",
                 ("NSNotificationCenter", "postNotificationName:object:userInfo:"): "post(name:object:userInfo:)"}
DISPATCH = {"DispatchQueue": "dispatch_queue_t", "DispatchData": "dispatch_data_t", "DispatchGroup": "dispatch_group_t",
            "DispatchSemaphore": "dispatch_semaphore_t", "DispatchSource": "dispatch_source_t", "DispatchObject": "dispatch_object_t"}
# which of them are Foundation's (and AppKit's) objects as well
# numbers that are types of their own in Swift: NSControl.StateValue.on
WRAPPED = {"NSModalResponse": "NSApplication.ModalResponse", "NSControlStateValue": "NSControl.StateValue", "NSWindowLevel": "NSWindow.Level",
           "NSFontWeight": "NSFont.Weight", "NSFontWidth": "NSFont.Width", "NSLayoutPriority": "NSLayoutConstraint.Priority",
           "NSToolbarItemVisibilityPriority": "NSToolbarItem.VisibilityPriority", "NSTouchBarItemPriority": "NSTouchBarItem.Priority",
           "NSStackViewVisibilityPriority": "NSStackView.VisibilityPriority", "NSSliderAccessoryWidth": "NSSliderAccessory.Width", "NSAppKitVersion": "", "CFRunLoopMode": ""}
BRIDGED = {f"CF{n}": f"NS{n}" for n in ("String", "MutableString", "Array", "MutableArray", "Dictionary", "MutableDictionary", "Data", "MutableData",
                                        "Date", "Error", "URL", "Locale", "Number", "Set", "MutableSet", "TimeZone", "CharacterSet",
                                        "MutableCharacterSet", "AttributedString", "MutableAttributedString", "Calendar")}
BRIDGED.update(CFRunLoopTimer="NSTimer", CFReadStream="NSInputStream", CFWriteStream="NSOutputStream", CTFont="NSFont",
               CTFontDescriptor="NSFontDescriptor")
METHODS = re.compile(r"^(?!beginTime$|openHandCursor$|clearColor$|displayMode$|displayPriority$|sendsAction|(?:start|end)(?:Line|Column|Date|Time|Value|Point|Angle|Radius)$|selector$)(?:(?:make|copy|mutableCopy|new|init|become|resign|validate|select|perform|begin|end|next|previous|update|layout|display|"
                     r"prepare|commit|flush|lock|unlock|run|start|stop|abort|close|open|load|unload|save|remove|add|insert|replace|create|"
                     r"invalidate|set|get|read|write|send|cancel|resume|suspend|will|did|should|can[A-Z]\w*Draw|accepts\w+Mouse|autoscroll|try|"
                     r"acceptsPreview|encode|decode|finish|dequeue|popFirst|reload|deselect|clear|discard|exit|enter|undo|redo|enumerate|"
                     r"defaultButtonCellForce)(?![a-z])|hash$|description$|self$|class$|superclass$|zone$|retain$|release$|autorelease$|wake|breakLock|currentEditor$|animator$|"
                     r"weakObjects|strong\w*Objects|weakTo|scrollableTextView|scrollable\w+ContentTextView|affineTransform$|"
                     r"(?:is)?[aA]ccessibility[A-Z]\w*$)")
EXTRA = {"NSGestureRecognizer": (["state", "setState:"], ["@property NSGestureRecognizerState state;"])}
NESTED["NSImageSymbolConfiguration"] = "NSImage.SymbolConfiguration"
PROPERTY_LESS = {"CATransaction"}                         # (all of its settings are methods)


def split(text: str, sep: str = ",") -> List[str]:
    """At commas that are not inside brackets."""
    out, depth, at = [], 0, 0
    i = 0
    while i < len(text):
        c = text[i]
        if c in "<([{":
            depth += 1
        elif c in ")]}" or c == ">" and text[i - 1] != "-":
            depth -= 1
        elif c == sep and depth == 0:
            out.append(text[at:i].strip())
            at = i + 1
        i += 1
    out.append(text[at:].strip())
    return [p for p in out if p]


class World:
    """What all the frameworks declare: the kinds of names decide how types are written."""

    def __init__(self) -> None:
        self.classes: Set[str] = set()
        self.protocols: Set[str] = set()
        self.strings: Set[str] = set()                    # typed strings: pointers already
        self.generic: Dict[str, str] = {}
        self.now: Set[str] = set()                        # the type parameters of the class that is being written
        self.later: Set[str] = set()                      # what only the frameworks above this one declare
        self.swift_names: Dict[str, str] = {}             # said by the hand-written headers
        self.opaque: Set[str] = set()                     # Core Foundation's: NameRef
        self.renamed: Dict[str, str] = {}
        self.unknown: Dict[str, int] = {}
        self.aliases: Set[str] = set()
        self.declared: Set[str] = set()                   # every other type there is
        self.constants: Dict[Tuple[str, str], str] = {}   # (enumeration, name in Rust) -> its name

    # ---------------------------------------------------------------- types
    def block(self, sig: str, null: str, name: str = "", arg: bool = False) -> str:
        stays = "__attribute__((noescape)) " if arg and re.search(r"\+ '_\W*$", sig) else ""        # (it is not kept after the call)
        sig = re.sub(r"\s*\+ ('_|'static|Send|Sync)", "", " ".join(sig.split())).rstrip(", ")
        m = re.fullmatch(r"dyn Fn\((.*)\)(?:\s*->\s*(.+))?", sig, re.S)
        if m is None:
            raise ValueError(sig)
        args = [self.type(a) for a in split(m[1])]
        back = self.type(m[2]) if m[2] else "void"
        return f"{back} ({stays}^{null}{' ' + name if name else ''})({', '.join(args) or 'void'})"

    def type(self, t: str, null: Optional[str] = None, owner: str = "") -> str:
        """A Rust type as Objective-C writes it."""
        t = " ".join(t.replace("\n", " ").split()).rstrip(",").strip()
        t = re.sub(r"'\w+ ", "", t)
        t = re.sub(r"\b(ObjectType|KeyType|ValueType|ItemIdentifierType|SectionIdentifierType|ElementType|CellType|AnchorType)\b",
                   lambda m: m[1] if m[1] in self.now else "AnyObject", t)
        t = re.sub(r"\bUnitType\b", "NSUnit", t)
        nonnull, nullable = "_Nonnull", "_Nullable"
        if t.startswith("Option<") and t.endswith(">"):
            return self.type(t[7:-1], nullable, owner)
        if t == "NSRangePointer":
            return "NSRangePointer _Nullable"
        here = null or nonnull
        for lead in ("Retained<", "CFRetained<", "Allocated<"):
            if t.startswith(lead):
                return self.type("&" + t[len(lead):-1], here, owner)
        if t.startswith("NonNull<"):
            return self.pointer(t[8:-1], here, owner)
        if t.startswith("*mut ") or t.startswith("*const "):
            return self.pointer(t.split(" ", 1)[1], null or nullable, owner, const=t.startswith("*const "))
        if t.startswith("&mut "):
            return self.pointer(t[5:], here, owner)
        if t.startswith("&"):
            return self.reference(t[1:].strip(), here, owner)
        if t.startswith("unsafe extern") or t.startswith("extern"):
            m = re.fullmatch(r"(?:unsafe )?extern \"[\w-]+\" fn\((.*)\)(?:\s*->\s*(.+))?", t, re.S)
            if m is None:
                raise ValueError(t)
            args = [self.type(re.sub(r"^\w+: ", "", a)) for a in split(m[1])]
            return f"{self.type(m[2]) if m[2] else 'void'} (*{null or nullable})({', '.join(args) or 'void'})"
        if t == "Sel":
            return "SEL " + here
        if t == "()":
            return "void"
        m = re.fullmatch(r"\[(.+); (\w+)\]", t)
        if m:
            return self.pointer(m[1], here, owner)
        return self.plain(t)

    def plain(self, t: str) -> str:
        t = t.replace("core::ffi::", "").replace("block2::", "")
        if t in SCALARS:
            return SCALARS[t]
        if t == "Self":
            return "instancetype"
        if not re.fullmatch(r"\w+", t):
            raise ValueError(t)
        if t not in self.declared and t not in self.classes and t not in self.protocols:
            raise ValueError(f"type {t}")
        return self.renamed.get(t, t)

    def pointer(self, t: str, null: str, owner: str, const: bool = False) -> str:
        t = t.strip()
        if t in ("AnyObject", "AnyClass") or self.is_object(t) or t.startswith(("ProtocolObject<", "block2::DynBlock<", "DynBlock<")):
            return self.reference(t, null, owner)
        if t.startswith(("Option<", "Retained<", "NonNull<", "*mut", "*const")):
            return f"{self.type(t, '_Nullable' if not t.startswith('NonNull') else None, owner)} * {null}"
        m = re.fullmatch(r"\[(.+); (\w+)\]", t)
        if m:
            t = m[1]
        return f"{'const ' if const else ''}{self.type(t)} * {null}"

    def is_object(self, t: str) -> bool:
        base = t.split("<", 1)[0]
        return base in DISPATCH or base in self.classes or base in self.strings or base in self.opaque

    def reference(self, t: str, null: str, owner: str) -> str:
        t = t.strip()
        if t in ("AnyObject", "NSObject") and t == "AnyObject":
            return f"id {null}"
        if t == "AnyClass":
            return f"Class {null}"
        if t == "Self":
            return f"instancetype {null}" if owner != "arg" else f"id {null}"
        if t.startswith("ProtocolObject<dyn "):
            names = [n.strip() for n in t[len("ProtocolObject<dyn "):-1].split("+")]
            names = [n for n in names if n not in ("Send", "Sync")]
            if any(n in self.later or n not in self.protocols and n not in self.declared and n != "NSObjectProtocol" for n in names):
                raise ValueError(f"protocol {names}")
            names = ["NSObject" if n == "NSObjectProtocol" else n for n in names]
            return f"id{'<' + ', '.join(self.renamed.get(n, n) for n in names) + '>' if names else ''} {null}"
        for lead in ("block2::DynBlock<", "DynBlock<"):
            if t.startswith(lead):
                return self.block(t[len(lead):-1], null, arg=owner == "arg")
        if t.startswith("Block<"):
            raise ValueError(t)
        if t == "NSRangePointer":
            return "NSRangePointer _Nullable"
        base, _, args = t.partition("<")
        if base in self.now:
            return f"{base} {null or nonnull}"
        if base in self.later:
            raise ValueError(f"later {base}")
        if base in DISPATCH:
            return f"{DISPATCH[base]} {null}"
        if base in self.strings:
            return f"{self.renamed.get(base, base)} {null}"
        if base in self.opaque:
            return f"{base}Ref {null}"
        if base in self.classes:
            name = self.renamed.get(base, base)
            if args and base in self.generic:
                inner = [self.type("&" + a).replace(" _Nonnull", "") for a in split(args[:-1])]
                return f"{name}<{', '.join(inner)}> * {null}"
            return f"{name} * {null}"
        if t.startswith("Option<") or t.startswith("Retained<"):
            return f"{self.type(t, None, owner)} * {null}"
        return f"{self.plain(t)} * {null}"


def strip(text: str) -> str:
    """Without comments that are documentation, except the marks that say something about what follows."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("///") and not re.match(r"/// (Methods declared on superclass|Category |Setter for )", s):
            continue
        if s.startswith("//!"):
            continue
        out.append(line)
    return "\n".join(out)


def bracketed(text: str, at: int) -> int:
    """Where the bracket that opens at `at` closes."""
    pairs, depth = {"{": "}", "(": ")", "[": "]"}, 0
    opening = text[at]
    closing = pairs[opening]
    i = at
    while i < len(text):
        c = text[i]
        if c == '"':
            i = text.index('"', i + 1)
        elif c == opening:
            depth += 1
        elif c == closing:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced")


class Framework:
    def __init__(self, name: str, folder: Path, world: World):
        self.name, self.world = name, world
        self.files = {p.stem: strip(p.read_text("utf-8")) for p in sorted((folder / "src" / "generated").rglob("*.rs"))
                      if p.stem != "CFCGTypes"}           # (geometry: with Core Graphics, where Swift looks for its members)
        # the name a struct has in C besides its typedef, which Swift's symbols show ("?": none)
        self.tags = {m[1]: m[2] for p in (folder / "src" / "generated").rglob("*.rs")
                     for m in re.finditer(r'impl Encode for (\w+) \{\s*const ENCODING: Encoding = Encoding::Struct\(\s*"([^"]*)"', p.read_text("utf-8"))}
        self.classes: Dict[str, dict] = {}                # name -> {super, protocols, methods}
        self.protocols: Dict[str, dict] = {}
        self.enums: List[dict] = []
        self.structs: List[tuple] = []
        self.typedefs: List[tuple] = []
        self.constants: List[tuple] = []
        self.numbers: List[tuple] = []
        self.never_nil: Set[str] = set()
        self.functions: List[tuple] = []
        self.categories: Dict[str, List[dict]] = {}
        self.opaque: List[Tuple[str, str]] = []
        for text in self.files.values():
            self.names(text)

    # ---------------------------------------------------------------- first: which names there are
    def names(self, text: str) -> None:
        w = self.world
        for m in re.finditer(r"extern_class!\(", text):
            body = text[m.end():bracketed(text, m.end() - 1)]
            head = re.search(r"pub struct (\w+)(?:<(.*?)>;)?", body.replace("\n", " "))
            name = head[1]
            if head[2]:
                w.generic[name] = ", ".join(g.split(":")[0].strip() for g in split(head[2]))
            real = re.search(r'#\[name = "(\w+)"\]', body)
            above = re.search(r"#\[unsafe\(super\(([^)]*)\)", body)
            w.classes.add(name)
            if real:
                w.renamed[name] = real[1]
            first = split(above[1])[0] if above else ""
            self.classes[name] = {"super": first.split("<")[0], "protocols": [], "methods": []}
        for m in re.finditer(r"\n(?:    )?impl (\w+)(?:: \w+)? \{", text):
            body = text[m.end():bracketed(text, m.end() - 1)]
            for v in re.finditer(r'#\[doc\(alias = "(\w+)"\)\](?:\s*#\[[^\]]*\])*\s*(?:pub )?const (\w+)', body):
                w.constants[(m[1], v[2])] = v[1]
        for m in re.finditer(r"extern_protocol!\(", text):
            body = text[m.end():bracketed(text, m.end() - 1)]
            name = re.search(r"pub unsafe trait (\w+)", body)[1]
            real = re.search(r'#\[name = "(\w+)"\]', body)
            if real:
                w.renamed[name] = real[1]
            w.protocols.add(name)
        for m in re.finditer(r"// NS_(TYPED_\w+)\n(?:#\[.*\n)*pub type (\w+) = NSString;", text):
            w.strings.add(m[2])
            self.typedefs.append(("string", m[2], m[1]))
        for m in re.finditer(r"(?<!ENUM\n)\npub type (\w+) = (?:NS|CF)String;", text):
            if m[1] not in w.strings:
                w.strings.add(m[1])
                self.typedefs.append(("string", m[1], ""))
        for m in re.finditer(r"cf_type!\(\s*unsafe impl(?:<[^>]*>)? (\w+)(?:<[^>]*>)?(?:: (\w+))?", text):
            w.opaque.add(m[1])
            self.opaque.append((m[1], m[2] or ""))

    # ---------------------------------------------------------------- then: what they are
    def read(self) -> None:
        for text in self.files.values():
            self.read_enums(text)
            self.read_structs(text)
            self.read_aliases(text)
            self.read_classes(text)
            self.read_protocols(text)
            self.read_categories(text)
            self.read_externs(text)

    def read_enums(self, text: str) -> None:
        for m in re.finditer(r"// NS_(ENUM|OPTIONS|CLOSED_ENUM|ERROR_ENUM)\n(?:#\[[^\n]*\n)*pub struct (\w+)\(pub (\w+)\);\n", text):
            kind, name, base = m[1], m[2], m[3]
            values = []
            if kind == "OPTIONS":
                b = re.search(r"bitflags::bitflags! \{\n\s*impl " + name + r": \w+ \{", text)
                body = text[b.end():bracketed(text, b.end() - 1)] if b else ""
            else:
                b = re.search(r"\nimpl " + name + r" \{", text)
                body = text[b.end():bracketed(text, b.end() - 1)] if b else ""
            for v in re.finditer(r'#\[doc\(alias = "(\w+)"\)\](?:\s*#\[[^\]]*\])*\s*(?:pub )?const (\w+)(?:: Self)? = ([^;]+);', body):
                value = v[3].strip()
                value = re.sub(r"Self\((.*)\)", r"\1", value, flags=re.S)
                value = re.sub(r"Self::(\w+)(?:\.0|\.bits\(\))?", lambda k, body=body: self.alias(body, k[1]), value)
                value = re.sub(r"(\w+)::(\w+)(?:\.0|\.bits\(\))", lambda k: self.world.constants.get((k[1], k[2]), k[2]), value)
                value = value.replace("(c_uint::MAX)", "UINT_MAX").replace("NSUIntegerMax as _", "NSUIntegerMax").replace(" as _", "")
                value = re.sub(r"\b1\s*<<", "1UL<<", value)
                values.append((v[1], " ".join(value.split())))
            self.enums.append({"kind": kind, "name": name, "base": base, "values": values})

    @staticmethod
    def alias(body: str, name: str) -> str:
        m = re.search(r'#\[doc\(alias = "(\w+)"\)\](?:\s*#\[[^\]]*\])*\s*(?:pub )?const ' + name + r"\b", body)
        return m[1] if m else name

    def read_structs(self, text: str) -> None:
        for m in re.finditer(r"#\[repr\(C(?:, packed\(\d\))?\)\]\n(?:#\[[^\n]*\n)*pub struct (\w+) \{", text):
            body = text[m.end():bracketed(text, m.end() - 1)]
            if "UnsafeCell" in body or "[u8; 0]" in body:
                if m[1] not in self.world.classes and m[1] not in self.world.opaque:
                    self.structs.append((m[1], None))
                continue
            fields = [(f[1], f[2]) for f in re.finditer(r"(?:pub(?:\(crate\))? )?(\w+): ([^\n]+),\n", body)]
            self.structs.append((m[1], fields))

    def read_aliases(self, text: str) -> None:
        for m in re.finditer(r"\npub type (\w+)\s*=\s*([^;]+);", text):
            if m[2].strip() in self.world.opaque:
                self.world.opaque.add(m[1])
                self.typedefs.append(("same", m[1], m[2].strip()))
            elif m[1] not in self.world.strings:
                self.typedefs.append(("alias", m[1], m[2]))
                self.world.aliases.add(m[1])

    def read_methods(self, body: str, protocol: bool = False) -> List[dict]:
        out = []
        for m in re.finditer(r"#\[unsafe\(method\(([^)]*)\)\)\]", body):
            selector = m[1]
            start = body.rfind(";", 0, m.start())
            before = body[start + 1:m.start()]
            after = re.search(r"\bfn (?:r#)?(\w+)(?:<[^>(]*>)?\(", body[m.end():])
            if after is None:
                continue
            opening = m.end() + after.end() - 1
            closing = bracketed(body, opening)
            args = split(body[opening + 1:closing])
            tail = body[closing + 1:body.index(";", closing)].strip()
            tail = tail.split("\n    where")[0]
            back = tail[2:].strip() if tail.startswith("->") else "()"
            args = [" ".join(a.split()) for a in args]
            static = not args or args[0] not in ("&self", "&mut self") and not args[0].startswith("this: ")
            params = args if static else args[1:]
            out.append({"selector": selector, "static": static, "args": [tuple(p.removeprefix("r#").split(": ", 1)) for p in params if ": " in p and
                                                                         not p.endswith(": MainThreadMarker")], "ret": back,
                        "optional": "#[optional]" in before, "init": bool(args) and args[0].startswith("this: "),
                        "deprecated": "#[deprecated" in before})
        return out

    def read_classes(self, text: str) -> None:
        for m in re.finditer(r"extern_conformance!\(\s*(?:#\[[^\n]*\n\s*)*unsafe impl(?:<[^{]*?>)?\s+(\w+)(?:<[^>]*>)? for (\w+)", text):
            if m[2] in self.classes and m[1] not in ("NSObjectProtocol",):
                self.classes[m[2]]["protocols"].append(m[1])
        for m in re.finditer(r"\n((?:\s*///[^\n]*\n)*)(?:#\[cfg\([^\n]*\n|#\[cfg\(all\((?:[^\]]*)\]\n|#\[\w[^\n]*\n)*impl(?:<[^{]*?>)? (\w+)(?:<[^{]*>)? \{\s*extern_methods!\(", text):
            doc, name = m[1], m[2]
            if "Methods declared on superclass" in doc:
                continue
            opening = m.end() - 1
            methods = self.read_methods(text[opening + 1:bracketed(text, opening)])
            if name in self.classes:
                self.classes[name]["methods"] += methods
            else:
                self.categories.setdefault(name, []).extend(methods)

    def read_protocols(self, text: str) -> None:
        for m in re.finditer(r"((?:///[^\n]*\n)*)extern_protocol!\(", text):
            body = text[m.end():bracketed(text, m.end() - 1)]
            head = re.search(r"pub unsafe trait (\w+)(?::\s*([^{]+))?\s*\{", body)
            above = [p.split("<")[0] for p in split((head[2] or "").replace("\n", " "), "+")]
            category = re.search(r'/// Category (?:"\w*" )?on \[?`?(\w+)', body[:head.start()] + m[1])
            methods = self.read_methods(body[head.end():], True)
            if category:
                self.categories.setdefault(category[1], []).extend(methods)
            else:
                self.protocols[head[1]] = {"above": above, "methods": methods}

    def read_categories(self, text: str) -> None:
        """Those on classes of other frameworks: a trait of their own here."""
        for m in re.finditer(r'/// Category(?: "?[^\n]*?"?)? on \[`(\w+)`\]\.?\n(?:(?!///)[^\n]*\n)*?pub unsafe trait \w+[^{]*\{\s*extern_methods!\(', text):
            opening = m.end() - 1
            self.categories.setdefault(m[1], []).extend(self.read_methods(text[opening + 1:bracketed(text, opening)]))

    def read_externs(self, text: str) -> None:
        self.numbers += [x for x in re.findall(r"^pub (?:const|static) (NS\w+): (\w+) = (-?[0-9a-fxA-F.]+)(?: as _)?;", text, re.M)
                         if x[1] in WRAPPED or x[1] in ("NSInteger", "NSUInteger")]
        for m in re.finditer(r'extern "C(?:-unwind)?" \{', text):
            body = text[m.end():bracketed(text, m.end() - 1)]
            for s in re.finditer(r"pub static (?:mut )?(\w+): ([^;]+);", body):
                self.constants.append((s[1], s[2]))
            for f in re.finditer(r"(?:pub )?(?:unsafe )?fn (\w+)\(", body):
                closing = bracketed(body, f.end() - 1)
                tail = body[closing + 1:body.index(";", closing)].strip()
                back = tail[2:].strip() if tail.startswith("->") else "()"
                shell = re.search(r"->\s*([^{}]+?)\s*\{\s*$", text[max(0, m.start() - 300):m.start()])
                if shell and back.startswith("Option<") and not shell[1].startswith("Option<"):       # (the shell knows that it is never nil)
                    self.never_nil.add(f[1])
                self.functions.append((f[1], [tuple(a.removeprefix("r#").split(": ", 1)) for a in split(body[f.end():closing]) if ": " in a or a == "..."], back))
        # functions with a safe or converting shell: the declaration is inside
        for f in re.finditer(r"pub (?:unsafe )?extern \"C-unwind\" fn (\w+)\(", text):
            closing = bracketed(text, f.end() - 1)
            tail = text[closing + 1:text.index("{", closing)].strip()
            self.functions.append((f[1], [tuple(a.removeprefix("r#").split(": ", 1)) for a in split(text[f.end():closing]) if ": " in a],
                                   tail[2:].strip() if tail.startswith("->") else "()"))


# ======================================================================= writing

class Known:
    """What a hand-written header declares already."""

    def __init__(self, text: str):
        self.text = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", " ", text, flags=re.S))
        self.classes: Dict[str, Set[str]] = {}
        self.heads: Dict[str, str] = {}
        for m in re.finditer(r"@(interface|protocol) (\w+)((?:(?!@end)[^\n;])*)(?:\n|(?=@end))(.*?)@end", self.text, re.S):
            if m[1] == "interface" and m[3].strip().startswith("(") and not re.search(rf"@interface {m[2]}\b(?!\s*\()", self.text):
                continue                                  # (only something added to a class that is made here)
            sels = self.classes.setdefault(m[2], set())
            self.heads[m[2]] = self.heads.get(m[2], "") + m[3]
            sels |= self.selectors(m[4])
        self.words = set(re.findall(r"\w+", self.text))
        self.noted: Set[str] = set()                      # what Apple's API notes have a Swift name for
        self.defined = set(re.findall(r"(?:NS|CF)_(?:ENUM|OPTIONS|ERROR_ENUM|CLOSED_ENUM)\(\s*\w+\s*,\s*(\w+)", self.text)) | set(
            re.findall(r"typedef[^;{]*?(\w+)(?:\s+NS_\w+(?:\([^)]*\))?)*\s*;", self.text)) | set(re.findall(r"\}\s*(\w+)[^;]*;", self.text)) | set(
            re.findall(r"typedef[^;{]*\(\s*[\^*]\s*(?:_\w+\s+)?(\w+)\s*\)", self.text))
        self.exported = set(re.findall(r"(?:\w*EXPORT|extern|\w*EXTERN)\b[^;(]*?(\w+)\s*(?:\w+_\w+(?:\([^)]*\))?\s*)*;", self.text)) | set(
            re.findall(r"(?:\w*EXPORT|extern|\w*EXTERN|\w*INLINE|static inline)\b[^;(]*?(\w+)\s*\(", self.text)) | set(
            re.findall(r"\n(?:int|void|BOOL|id|\w+ \*) ?(\w+)\(", self.text))

    @staticmethod
    def selectors(body: str) -> Set[str]:
        out = set()
        for m in re.finditer(r"^\s*[-+]\s*\(", body, re.M):
            start = bracketed(body, m.end() - 1) + 1
            text = re.sub(r"\b(?:NS_NOESCAPE|NS_SWIFT_SENDABLE|NS_RETURNS_\w+|CF_RETURNS_\w+)\b", "", body[start:body.index(";", start)])
            text = re.split(r"\b(?:NS_[A-Z]\w+|API_\w+|CF_[A-Z]\w+|__attribute__|UNAVAILABLE\w*)", text)[0]
            while re.search(r"\([^()]*\)", text):         # the types of the arguments, from the inside
                text = re.sub(r"\([^()]*\)", " ", text)
            parts = re.findall(r"(\w*)\s*:", text)
            out.add("".join(p + ":" for p in parts) if parts else text.split()[0])
        for m in re.finditer(r"@property\s*(\([^)]*\))?([^;]+);", body):
            text = re.sub(r"\b(NS_\w+|API_\w+)\b(\([^)]*\))?", "", m[2])
            block = re.search(r"\(\s*\^\s*(?:_\w+\s+)?(\w+)\s*\)", text)
            name = block[1] if block else re.findall(r"\w+", text)[-1]
            getter = re.search(r"getter\s*=\s*(\w+)", m[1] or "")
            out |= {getter[1] if getter else name, f"set{name[0].upper()}{name[1:]}:", name}
        return out


def declare(world: World, type_: str, name: str) -> str:
    """type and name in one, with the name inside for blocks and functions."""
    type_ = type_.replace("(__attribute__((noescape)) ^", "(^")
    m = re.search(r"\((\^|\*)(_\w+)?\)", type_)
    if m:
        return type_[:m.start()] + f"({m[1]}{m[2] or ''} {name})" + type_[m.end():]
    return f"{type_} {name}"


class Writer:
    def __init__(self, f: Framework, world: World, known: Known):
        self.f, self.w, self.k, self.out, self.skipped = f, world, known, [], 0
        self.lines = self.out.append

    def swift_class(self, name: str) -> str:
        """What a class is called in Swift: "" as in Objective-C."""
        if name in self.w.swift_names:
            return self.w.swift_names[name]
        return "Process" if name == "NSTask" else name[2:] if name[2:] in WITHOUT_NS and name.startswith("NS") else ""

    def named(self, name: str) -> str:
        swift = NESTED.get(name) or self.swift_class(self.w.renamed.get(name, name))
        return f"NS_SWIFT_NAME({swift})\n" if swift and self.enum_macros == "NS" else ""

    @staticmethod
    def tag(name: str) -> str:
        return name if name.startswith("CG") else "__" + name

    def member(self, name: str, t: str) -> str:
        """kCACornerCurveCircular of the type CALayerCornerCurve is .circular; kCGColorSpaceDisplayP3 is CGColorSpace.displayP3."""
        if name.startswith("kCGColorSpace") and name not in self.k.noted:
            rest = name[len("kCGColorSpace"):]
            first = re.match(r"[A-Z]+(?=[A-Z][a-z]|_|$|\d)|ACESCG|[A-Z]", rest)
            return f"CGColorSpace.{first[0].lower()}{rest[first.end():]}" if first else ""
        for kind, said, rx in (("NSAttributedStringKey", "NSAttributedString.Key", r"NS(\w+)AttributeName"),
                               ("NSToolbarItemIdentifier", "NSToolbarItem.Identifier", r"NSToolbar(\w+)ItemIdentifier"),
                               ("NSAccessibilityRole", "NSAccessibilityRole", r"NSAccessibility(\w+)Role"),
                               ("NSAccessibilitySubrole", "NSAccessibilitySubrole", r"NSAccessibility(\w+)Subrole")):
            m = re.fullmatch(rx, name)
            if m and re.search(rf"\b{kind}\b", t) and not name.startswith("NSAccessibilityFont"):
                return ("" if kind == "NSAttributedStringKey" else said + ".") + f"{m[1] if m[1][1:2].isupper() else m[1][0].lower() + m[1][1:]}"
        font = re.fullmatch(r"NSFont(\w+)Attribute", name)
        if font and "NSFontDescriptorAttributeName" in t:
            return f"NSFontDescriptor.AttributeName.{font[1][0].lower()}{font[1][1:]}"
        if not name.startswith("kCA"):
            return ""
        kind = re.sub(r"\W|static|_", "", t.replace("'static", ""))
        words = re.findall(r"[A-Z][a-z]*", kind)
        for i in range(1, len(words)):
            common = "".join(words[i:])
            if name[3:].startswith(common) and len(name) > 3 + len(common):
                rest = name[3 + len(common):]
                return f"{kind}.{rest if rest[1:2].isupper() else rest[0].lower() + rest[1:]}"
        return ""

    def as_member(self, name: str, args: List[tuple], ret: str) -> str:
        """What Swift used to infer for Core Graphics: CGImageGetWidth(image) is image.width."""
        if self.f.name != "CoreGraphics" or name in self.k.noted or not args or args[0] == ("...",):
            return ""
        kind = max((o for o in (*self.w.opaque, "CGPoint", "CGSize", "CGRect", "CGVector") if name.startswith(o) and name[len(o):len(o) + 1].isupper()), key=len, default="")
        if not kind.startswith("CG") or not re.search(rf"\b{kind}\b", args[0][1]):
            return ""
        rest = name[len(kind):]
        m = re.match(r"(Get|Is|Has|Should|Set|Copy)(\w*)$", rest)
        lower = lambda x: re.sub(r"^([A-Z]+)(?=[A-Z][a-z]|$|\d)|^[A-Z]", lambda k: k[0].lower(), x)          # noqa: E731
        labels = "".join(f"{lower(a[0][0].upper() + a[0][1:])}:" for a in args[1:])
        if m and m[1] == "Get" and m[2] and len(args) == 1:
            return f"getter:{kind}.{lower(m[2])}(self:)"
        if m and m[1] in ("Is", "Has", "Should") and len(args) == 1:
            return f"getter:{kind}.{lower(rest)}(self:)"
        if m and m[1] == "Set" and len(args) == 2:
            return f"{kind}.{lower(rest)}(self:_:)"
        if not m and len(args) == 1:
            return f"{kind}.{lower(rest)}(self:)"
        return f"{kind}.{lower(rest)}(self:{labels})" if m and m[1] == "Copy" else ""

    def swift_enum(self, name: str) -> str:
        if name in NESTED:
            return NESTED[name]
        if name in PLAIN or not name.startswith("NS"):
            return ""
        own = self.f.classes if self.enum_macros == "NS" and self.f.name != "Foundation" else self.w.classes        # (Swift finds no other framework's)
        best = max((c for c in own if name.startswith(c) and name != c and name[len(c)].isupper()), key=len, default="")
        return f"{self.swift_class(best) or best}.{name[len(best):]}" if best and best not in ("NSString", "NSObject", "NSText", "NSUserInterface") else ""

    def method(self, m: dict) -> Optional[str]:
        sel, errors = m["selector"], False
        if sel.endswith(":_"):
            sel, errors = sel[:-1], True
        ret = m["ret"]
        r = re.fullmatch(r"Result<(.+), Retained<\w+>>", " ".join(ret.split()))
        if r:
            ret, errors = r[1], True
            ret = "bool" if ret == "()" else f"Option<{ret}>"
        parts = sel.split(":")[:-1] if ":" in sel else []
        args = [self.w.type(t, None, "arg") for _n, t in m["args"]]
        names = [re.sub(r"\W", "", n) or "x" for n, _t in m["args"]]
        if errors:
            args.append("NSError * _Nullable * _Nullable")
            names.append("error")
        if len(parts) != len(args):
            raise ValueError(sel)
        back = self.w.type(ret)
        text = f"{'+' if m['static'] else '-'} ({back})"
        text += " ".join(f"{p}:({a}){self.safe(n)}" for p, a, n in zip(parts, args, names)) if parts else sel
        return text + ("" if not m["init"] else "") + ";"

    @staticmethod
    def safe(name: str) -> str:
        return name + "_" if name in ("default", "in", "out", "inout", "register", "class", "id", "union", "extern", "static", "const", "auto", "switch",
                                      "case", "double", "float", "int", "long", "short", "char", "signed", "unsigned", "volatile", "for", "while",
                                      "do", "if", "else", "return", "break", "continue", "goto", "struct", "enum", "typedef", "sizeof", "void",
                                      "oneway", "bycopy", "byref", "SEL", "BOOL", "YES", "NO", "self", "restrict", "inline", "id_") else name

    def object(self, t: str) -> bool:
        """Is this something that is retained?"""
        t = re.sub(r"^(?:Option<)?(?:Retained<)", "", " ".join(t.split()))
        return t != " ".join(t.split()) or bool(re.match(r"(\w+)", t)) and t.split("<")[0].rstrip(">") in (self.w.classes | self.w.strings | {
            "AnyObject", "ProtocolObject"})

    def body(self, name: str, methods: List[dict], have: Set[str], protocol: bool) -> List[str]:
        lines, by = [], {m["selector"]: m for m in methods}
        skip, more = EXTRA.get(name, ((), ()))
        lines, have = list(more), have | set(skip)
        done: Set[object] = set()
        optional = False
        for m in methods:
            sel = m["selector"]
            if (m["static"], sel) in done or sel in done or sel.rstrip("_") in have or sel in have:
                continue
            done.add((m["static"], sel))
            try:
                if protocol and m["optional"] != optional:
                    optional = m["optional"]
                    lines.append("@optional" if optional else "@required")
                getter = name not in PROPERTY_LESS and not m["args"] and ":" not in sel and m["ret"] != "()" and not m["init"] and not (METHODS.match(sel) and (protocol or not re.match(r"(is)?[aA]ccessibility[A-Z]", sel))) and "Result<" not in m["ret"]
                if getter and m["static"] and "Self" in m["ret"]:              # (+string makes a string: it is no property)
                    getter = bool(re.match(r"(shared|default|standard|current|main|system|general)", sel))
                setter = None
                if getter:
                    prop = sel[2].lower() + sel[3:] if sel.startswith("is") and len(sel) > 2 and sel[2].isupper() else sel
                    if prop != sel and prop[1:2].isupper():
                        prop = sel[2:]
                    prop = sel if prop in ("true", "false") else prop
                    for guess in {f"set{prop[0].upper()}{prop[1:]}:", f"set{sel[0].upper()}{sel[1:]}:"}:
                        if guess in by and by[guess]["static"] == m["static"] and by[guess]["ret"] == "()":
                            setter = guess
                    ret = self.w.type(m["ret"])
                    if ret.startswith("instancetype"):
                        ret = f"id {ret.split()[-1]}" if protocol else f"{self.w.renamed.get(name, name)} * {ret.split()[-1]}"
                    if setter and by[setter]["args"] and self.w.type(by[setter]["args"][0][1]).endswith("_Nullable") and ret.endswith("_Nonnull"):
                        ret = ret[:-len("_Nonnull")] + "_Null_unspecified" if False else ret
                    flags = ["class"] if m["static"] else []
                    flags += ["readonly"] if setter is None else ["strong"] if self.object(m["ret"]) else []
                    flags += [f"getter={sel}"] if prop != sel else []
                    if setter and setter in have:
                        raise ValueError(sel)
                    if setter:
                        done.add(setter)
                    if prop in have or prop in ("description", "hash", "superclass", "debugDescription"):
                        continue
                    lines.append(f"@property ({', '.join(flags) or 'assign'}) {declare(self.w, ret, self.safe(prop))};")
                else:
                    said = SWIFT_METHODS.get((name, sel.replace(":_", ":").rstrip("_") if sel.endswith("_") else sel))
                    anchor = re.match(r"constraint(EqualTo|GreaterThanOrEqualTo|LessThanOrEqualTo)(Anchor|Constant|SystemSpacing(?:After|Below)Anchor):(.*)$", sel)
                    if anchor:
                        said = (f"constraint({anchor[1][0].lower()}{anchor[1][1:]}" + {"Anchor": ""}.get(anchor[2], anchor[2].replace("Anchor", "")) + ":" +
                                anchor[3] + ")")
                    text = self.method(m)
                    if text and re.match(r"[-+] \(\w+Ref _N", text):
                        text = text[:-1] + (" CF_RETURNS_RETAINED;" if re.match(r"new|copy|create|alloc", sel) else " CF_RETURNS_NOT_RETAINED;")
                    lines.append(text[:-1] + (f" NS_SWIFT_NAME({said})" if said else "") + (" NS_DESIGNATED_INITIALIZER" if sel in DESIGNATED.get(name, ()) else "") + ";")
            except (ValueError, KeyError) as e:
                self.skipped += 1
                self.w.unknown[str(e)[:60]] = self.w.unknown.get(str(e)[:60], 0) + 1
        return lines

    def write(self) -> str:
        f, w, k = self.f, self.w, self.k
        real = lambda n: w.renamed.get(n, n)                              # noqa: E731
        self.lines(f"/* Made by tools/macrun-swift/headers.py from the {CRATES[f.name]} crate of the objc2 project (Zlib OR Apache-2.0 OR MIT). */")
        self.lines("#pragma once\n#ifdef __cplusplus\nextern \"C\" {\n#endif\n#pragma clang diagnostic push\n#pragma clang diagnostic ignored \"-Weverything\"\n_Pragma(\"clang assume_nonnull begin\")")
        self.enum_macros = "NS" if f.name in ("Foundation", "AppKit", "QuartzCore", "Metal") else "CF"
        if self.enum_macros == "NS":                          # (objects of Core Foundation are owned as the methods' names say)
            self.lines("#pragma clang arc_cf_code_audited begin")
        classes = [c for c in f.classes if real(c) not in k.classes]
        if classes:
            self.lines("@class " + ", ".join(real(c) + (f"<{w.generic[c]}>" if c in w.generic else "") for c in classes) + ";")
        protocols = [p for p in f.protocols if real(p) not in k.classes]
        if protocols:
            self.lines("@protocol " + ", ".join(real(p) for p in protocols) + ";")
        for o, above in f.opaque:
            if f"{o}Ref" not in k.defined:
                # (a mutable one is the same structure without const)
                if "Mutable" in o:
                    self.lines(f"typedef struct CF_BRIDGED_MUTABLE_TYPE({BRIDGED.get(o, 'id')}) {self.tag(above or o)} * {o}Ref;")
                else:
                    self.lines(f"typedef {'' if o in CHANGING else 'const '}struct CF_BRIDGED_TYPE({BRIDGED.get(o, 'id')}) {self.tag(o)} * {o}Ref;")
        for kind, name, value in f.typedefs:
            if kind == "same" and f"{name}Ref" not in k.defined:
                self.lines(f"typedef {value}Ref {name}Ref;")
            if kind == "string" and name not in k.defined:
                nested = self.swift_enum(name)
                value = value or ("TYPED_EXTENSIBLE_ENUM" if name in WRAPPED else "")
                self.lines(f"typedef {'NSString *' if self.enum_macros == 'NS' else 'CFStringRef'} {name}{f' {self.enum_macros}_' + value if value else ' NS_SWIFT_BRIDGED_TYPEDEF' if self.enum_macros == 'NS' else ''}{f' NS_SWIFT_NAME({nested})' if nested else ''};")
        for e in f.enums:
            if e["name"] in k.defined or real(e["name"]) in k.classes:
                continue
            try:
                base = self.w.plain(e["base"])
            except ValueError:
                continue
            nested = self.swift_enum(e["name"])
            kind = f"{self.enum_macros}_" + e["kind"].replace("ERROR_", "")
            values = [(n, v) for n, v in e["values"] if n not in k.words]
            if not values:
                self.lines(f"typedef {base} {e['name']};")
                continue
            self.lines(f"typedef {kind}({base}, {e['name']}) {{\n" + "".join(f"    {n} = {v},\n" for n, v in values) + "}" +
                       (f" NS_SWIFT_NAME({nested});" if nested else ";"))
        done: Set[str] = set(k.defined)
        waiting = [("struct", n, v) for n, v in f.structs] + [("alias", n, v) for kind, n, v in f.typedefs if kind == "alias"]
        waiting = [x for x in waiting if x[1] not in done and x[1] not in w.classes]
        for name in [n for kind, n, v in waiting if kind == "struct" and v is None]:
            self.lines(f"typedef struct {name} {name};")
            done.add(name)
        waiting = [x for x in waiting if x[0] != "struct" or x[2] is not None]
        own = {x[1] for x in waiting}
        for _round in range(12):
            left = []
            for item in waiting:
                kind, name, value = item
                needs = {t for part in ([v for _n, v in value] if kind == "struct" else [value]) for t in re.findall(r"\w+", part)} & own - {name}
                if needs - done:
                    left.append(item)
                    continue
                try:
                    if kind == "struct":
                        rows = []
                        for n, t in value:
                            m = re.fullmatch(r"\[(.+); (\w+)\]", t)
                            rows.append(f"    {declare(w, w.type(m[1] if m else t), self.safe(n))}{f'[{m[2]}]' if m else ''};\n")
                        tag = f.tags.get(name, "?")
                        self.lines(f"typedef struct {'' if tag == '?' else tag + ' '}{{\n{''.join(rows)}}} {name};")
                    else:
                        t = " ".join(value.split())
                        for lead in ("*mut block2::DynBlock<", "block2::DynBlock<", "&block2::DynBlock<"):
                            if t.startswith(lead):
                                t = "Option<&block2::DynBlock<" + t[len(lead):] + ">" if not lead.startswith("block2") else "&" + t
                        wrap = f" {self.enum_macros}_TYPED_EXTENSIBLE_ENUM{f' NS_SWIFT_NAME({WRAPPED[name]})' if WRAPPED[name] else ''}" if name in WRAPPED else ""
                        self.lines(f"typedef {declare(w, w.type(t).replace('_Nonnull', '').replace('_Nullable', ''), name)}{wrap};")
                    done.add(name)
                except ValueError as e:
                    w.unknown[str(e)[:60]] = w.unknown.get(str(e)[:60], 0) + 1
                    done.add(name)
                    w.declared.discard(name)
            waiting = left
        order: List[str] = []

        def visit(p: str) -> None:
            if p in order or p not in f.protocols:
                return
            for a in f.protocols[p]["above"]:
                visit(a)
            order.append(p)
        for p in f.protocols:
            visit(p)
        for p in order:
            if p not in protocols:
                continue
            above = [real(a) for a in f.protocols[p]["above"] if a not in ("NSObjectProtocol", "MainThreadOnly", "Sized", "Send", "Sync") and (a in w.protocols or a in w.declared)]
            self.lines(f"{self.named(p)}@protocol {real(p)} <{', '.join(above or ['NSObject'])}>")
            self.out.extend(self.body(p, f.protocols[p]["methods"], set(), True))
            self.lines("@end")
        rest = list(classes)
        placed = set(w.classes) - set(rest)
        while rest:
            later = []
            for c in rest:
                spec = f.classes[c]
                if spec["super"] and spec["super"] not in placed:
                    later.append(c)
                    continue
                placed.add(c)
                conform = [real(p) for p in dict.fromkeys(spec["protocols"]) if p in w.protocols]
                above = f" : {real(spec['super'])}" if spec["super"] else " : NSObject"
                self.lines(f"{self.named(c)}@interface {real(c)}{f'<{w.generic[c]}>' if c in w.generic else ''}{above}{' <' + ', '.join(conform) + '>' if conform else ''}")
                w.now = set(re.findall(r"\w+", w.generic.get(c, "")))
                self.out.extend(self.body(c, spec["methods"], set(), False))
                w.now = set()
                self.lines("@end")
            if len(later) == len(rest):
                break
            rest = later
        for c in [c for c in f.classes if real(c) in k.classes]:
            lines = self.body(c, f.classes[c]["methods"], k.classes[real(c)], False)
            conform = [real(p) for p in dict.fromkeys(f.classes[c]["protocols"]) if p in w.protocols and p not in w.later and real(p) not in k.heads.get(real(c), "")]
            if lines or conform:
                self.lines(f"@interface {real(c)} (Generated{f.name}){' <' + ', '.join(conform) + '>' if conform else ''}")
                self.out.extend(lines)
                self.lines("@end")
        for c, methods in f.categories.items():
            if c in ("NSObjectProtocol",) or real(c) not in {real(x) for x in w.classes}:
                continue
            lines = self.body(c, methods, k.classes.get(real(c), set()), False)
            if lines:
                self.lines(f"@interface {real(c)} (Generated{f.name}Additions)")
                self.out.extend(lines)
                self.lines("@end")
        seen: Set[str] = set(k.exported)
        for name, t, value in f.numbers:
            if name not in seen and name not in k.words:
                self.lines(f"static const {t} {name} = {value};" if t in WRAPPED else f"enum : {t} {{ {name} = {value} }};")
        for name, t in f.constants:
            if name in seen:
                continue
            seen.add(name)
            try:
                said = CONSTANTS.get(name, "") or self.member(name, t)
                if "NSNotificationName" in t and name.endswith("Notification"):
                    best = max((c for c in w.classes if name.startswith(c) and name[len(c):len(c) + 1].isupper()), key=len, default="")
                    if best and best != "NSObject":
                        said = f"{self.swift_class(best) or best}.{name[len(best)].lower()}{name[len(best) + 1:]}"
                if self.enum_macros == "CF" and t.startswith("Option<"):              # (a constant is there)
                    t = t[7:-1]
                self.lines(f"extern {declare(w, w.type(t).replace(' _Nonnull', ' _Nonnull const') if '*' in w.type(t) or 'Ref' in w.type(t) or t.lstrip('&').replace('static ', '').strip(chr(39)).split('<')[0] in w.strings or '_Nonnull' in w.type(t) else 'const ' + w.type(t), name)}{f' {self.enum_macros}_SWIFT_NAME({said})' if said else ''};")
            except ValueError as e:
                w.unknown[str(e)[:60]] = w.unknown.get(str(e)[:60], 0) + 1
        if self.enum_macros == "NS":
            self.lines("#pragma clang arc_cf_code_audited end")
        if self.enum_macros == "CF":                          # (their names say whether what they return has to be released)
            self.lines("#pragma clang arc_cf_code_audited begin")
        for name, args, ret in f.functions:
            if name in seen:
                continue
            seen.add(name)
            try:
                lax = self.f.name in ("CoreFoundation", "CoreGraphics")
                text = ", ".join("..." if a == ("...",) else declare(w, w.type(a[1]).replace("Ref _Nonnull", "Ref _Null_unspecified") if lax else w.type(a[1]),
                                                                     self.safe(a[0])) for a in args)
                back = w.type(ret)
                if self.enum_macros == "CF":                  # (Core Foundation's headers mostly do not say)
                    back = back.replace("_Nullable", "_Nonnull" if name in f.never_nil else "_Nullable" if self.f.name == "CoreText" else "_Null_unspecified")
                said = self.as_member(name, args, ret)
                self.lines(f"extern {declare(w, back, f'{name}({text or chr(118) + chr(111) + chr(105) + chr(100)})')}{f' CF_SWIFT_NAME({said})' if said else ''};"
                           if "(^" not in w.type(ret) and "(*" not in w.type(ret) else "")
            except ValueError as e:
                w.unknown[str(e)[:60]] = w.unknown.get(str(e)[:60], 0) + 1
        if self.enum_macros == "CF":
            self.lines("#pragma clang arc_cf_code_audited end")
        self.lines("_Pragma(\"clang assume_nonnull end\")\n#pragma clang diagnostic pop\n#ifdef __cplusplus\n}\n#endif")
        return "\n".join(self.out) + "\n"


def constant(line: str) -> str:
    """The crates do not say which pointers are only read from; the names of the methods do."""
    line = re.sub(r"\b(ObjectType|KeyType|ValueType) \* (_N\w+)", r"\1 \2", line)
    line = re.sub(r"\((ObjectType|KeyType|ValueType) (_N\w+) \*", r"(\1 __unsafe_unretained \2 *" if "getObjects" in line else r"(const \1 \2 *", line)
    if not re.search(r"\b(char|void) \* _N", line) or re.search(r"\bconst (char|void) \*", line) or line[:1] not in "-+@":
        return line
    if not re.search(r"\b(getCString|getFileSystemRepresentation|\w+NoCopy):", line):
        line = re.sub(r"\bchar \* _N", "const char * _N", line)
    if re.search(r"\b(\w+WithBytes|value|encode\w+):", line) and "getValue:" not in line:
        line = re.sub(r"\(void \* _N", "(const void * _N", line)
    return line


def make(crates: Path, names: Tuple[str, ...], notes: Optional[Path] = None) -> None:
    world = World()
    world.classes |= {"NSObject"}
    world.opaque |= {"CFType", "CFAllocator", "CFString", "CFMutableString"}
    found = {n: Framework(n, next(crates.glob(CRATES[n] + "-0.*[0-9]")), world) for n in CRATES}
    for f in found.values():
        f.read()
    everything = (HERE / "sdk/usr/include/objc/NSObject.h").read_text() + (HERE / "sdk/usr/include/objc/objc.h").read_text()
    order = list(CRATES)
    for n in CRATES:                                      # (in the order they build on one another)
        world.later = {x for m in order[order.index(n) + 1:] for x in (*found[m].classes, *found[m].protocols)} - set(re.findall(r"\w+", everything))
        folder = FRAMEWORKS / f"{n}.framework" / "Headers"
        everything += (folder / f"{n}.h").read_text("utf-8")
        if n not in names:
            continue
        world.swift_names.update({m[2]: m[1] for m in re.finditer(r"NS_SWIFT_NAME\((\w+)\)\s*@(?:interface|protocol) (\w+)", everything)})
        world.declared |= set(re.findall(r"\w+", everything)) | {e["name"] for e in found[n].enums} | {s[0] for s in found[n].structs} | {
            t[1] for t in found[n].typedefs}
        SCALARS["bool"] = "BOOL" if n in ("Foundation", "AppKit", "QuartzCore", "Metal") else "bool"
        w = Writer(found[n], world, Known(everything))
        if notes and (notes / f"{n}.apinotes").is_file():
            text = (notes / f"{n}.apinotes").read_text("utf-8")
            text = text.replace("CGGradientCreateWithColorSpace\n  SwiftName: CGGradient.init(colorSpace:", "CGGradientCreateWithColors\n  SwiftName: CGGradient.init(colorsSpace:")
            for old in ("NSRunLoopMode", "NSEdgeInsets"):                # (their names changed after Swift 4.0)
                text = re.sub(rf"^- Name: {old}\n(?:  .*\n)*", "", text, flags=re.M)
            (folder / f"{n}.apinotes").write_text(text, "utf-8")
            w.k.noted = set(re.findall(r"^- Name: (\w+)", text, re.M))
        text = w.write()
        (folder / f"{n}Generated.h").write_text("".join(map(constant, text.splitlines(True))), "utf-8")
        print(f"{n}: {len(text.splitlines())} lines, {w.skipped} methods left out")
    for t, n in sorted(world.unknown.items(), key=lambda x: -x[1])[:20]:
        print(f"  {n:5} {t}")


if __name__ == "__main__":
    make(Path(sys.argv[1]), tuple(CRATES), Path(sys.argv[2]) if len(sys.argv) > 2 else None)

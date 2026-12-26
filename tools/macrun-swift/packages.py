"""Build the frameworks of macOS that open-source projects have written anew: Combine (OpenCombine), and SwiftUI with
what it stands on (OpenSwiftUI, in Darling's version for compiled Mac programs).

    python tools/macrun-swift/packages.py --toolchain ~/swift-6.4.4-ubuntu24.04 --sources ~/src [--arch x86_64] [Combine ...]

The sources are not part of maclayer. --sources names a folder of checkouts, <owner>/<repository> in small letters; what is
missing there is fetched, at the commits below. Nothing in the checkouts is changed: patched copies go to build/packages.
Each project's licence goes next to the library made of it."""

from __future__ import annotations

import argparse
import os
import plistlib
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build as B  # noqa: E402
from build import checkout  # noqa: E402

WORK = B.REPO / "build" / "packages"
FRAMEWORK = "/System/Library/Frameworks/{0}.framework/Versions/A/{0}"


def copy_of(source: Path, name: str) -> Path:
    """A copy to work on."""
    out = WORK / name
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(source, out)
    return out


def swift_object(tools, module: str, sources, flags=(), evolution: bool = True, version: str = "5") -> Path:
    toolchain, res = tools
    obj = B.BUILD / f"{module}.o"
    files = B.BUILD / f"{module}.files"
    files.write_text("\n".join(f'"{s}"' for s in sources))
    compiler = [version if c == "5" else c for c in B.swiftc(toolchain, res)]
    B.run(compiler + B.COMMON + [
        "-module-name", module, "-parse-as-library", *(["-enable-library-evolution"] if evolution else []), "-emit-module",
        "-emit-module-path", B.BUILD / "modules" / f"{module}.swiftmodule", os.environ.get("OPTIMIZE", "-O"), "-wmo", "-c", f"@{files}", "-o", obj, *flags])
    return obj


def library(tools, name: str, objects, install: str = "", link=()) -> Path:
    res = tools[1]
    out = B.OUT / f"{name}.dylib"
    B.run([B.LD, "-dylib", "-install_name", install or FRAMEWORK.format(name), "-o", out, *objects, *B.link_flags(res),
           res / "macosx" / "libswiftCore.dylib", B.OUT / "libswiftObjectiveC.dylib", *link])
    print(f"built {out} ({out.stat().st_size // 1024} KB)")
    return out


def native(tools, source: Path, flags=(), name: str = "") -> Path:
    """C, C++ or Objective-C, with the headers made for maclayer's C++ library (tools/macrun-libcxx, which has to be built)."""
    cxx = HERE.parent / "macrun-libcxx"
    made = cxx / ("build" if B.ARCH == "arm64" else f"build-{B.ARCH}")
    clang = tools[0] / "usr/bin/clang"
    res = subprocess.run([str(clang), "-print-resource-dir"], capture_output=True, text=True).stdout.strip()
    plus = source.suffix in (".cpp", ".cc", ".mm")
    include = ["-nostdinc", *(["-nostdinc++", f"-isystem{made}/config", f"-isystem{next((cxx / 'build').glob('llvm-*'))}/libcxx/include",
                               "-std=c++20"] if plus else []),
               f"-isystem{made}/sysroot/include", f"-isystem{B.SDK}/usr/include", f"-isystem{res}/include", f"-F{B.SDK}/System/Library/Frameworks"]
    out = B.BUILD / "native" / ((name or source.stem) + ".o")
    out.parent.mkdir(exist_ok=True)
    B.run([clang, "-target", B.TARGET, "-O2", "-fvisibility=hidden", "-fblocks", "-D_GNU_SOURCE", f"-isystem{HERE}/cxx-include", *include, *flags, "-c", source, "-o", out])
    return out


def combine(tools, folder: Path) -> None:
    source, extra = checkout(folder, "darlinghq/opencombine"), checkout(folder, "darlinghq/darling-swift") / "overlays/Combine"
    copy = copy_of(source / "Sources" / "OpenCombine", "combine")
    for patch in sorted((extra / "patches").glob("*.patch")):
        subprocess.run(["patch", "-p1", "-s", "-d", str(copy), "-i", str(patch)], check=True)
    helpers = source / "Sources/COpenCombineHelpers/include"
    own = HERE / "packages" / "Combine"                   # (two of Kyle Ye's files from there, and what else is missing from here)
    more = [extra / "Sources" / f"Publishers.{n}.swift" for n in ("Merge", "CombineLatest")] + [own / "Extras.swift", own / "ConduitList.swift"]
    observable = copy / "ObservableObject.swift"
    observable.write_text(observable.read_text("utf-8").replace("private var connections = Set<Conduit>()", "private var connections = ConduitQueue<Conduit>()"), "utf-8")
    here = [p for p in sorted(copy.rglob("*.swift")) if p.name not in {m.name for m in more}]
    library(tools, "Combine", [
        swift_object(tools, "Combine", here + more, ["-Xcc", f"-fmodule-map-file={helpers}/module.modulemap"]),
        native(tools, own / "helpers.c", [f"-I{helpers}"], "combine-helpers")])
    shutil.copy(source / "LICENSE", B.OUT / "LICENSE.opencombine.txt")


# ======================================================================= SwiftUI

BITMAP = ("CGBitmapInfo(rawValue: flags))?.takeRetainedValue()", "flags)")
PATCHES = {                                               # file: (what is written there, what maclayer's headers want)
    "SceneBuilder.swift": [("public enum SceneBuilder {", "public struct SceneBuilder {")],
    "ImageRenderer.swift": [BITMAP],
    # what maclayer's own files (packages/SwiftUI) need of the others
    "PlatformItemList.swift": [("struct SelectionBehavior {}", "struct SelectionBehavior {\n            var onSelect: (() -> Void)?\n        }")],
    "ActionModifiers.swift": [(re.compile(r"    /// Adds a context menu to the view.*?(?=    /// Registers the action that)", re.S), "")],
    "AppGraph.swift": [
        ("    private var rootCommandsList: CommandsList?", "    var rootCommandsList: CommandsList?"),
        ("        // TODO: notifyObservers\n        _openSwiftUIUnimplementedWarning()\n",
         "        for box in observers {\n            guard let observer = box.base as? AppGraphObserver else { continue }\n"
         "            observer.scenesDidChange(phaseChanged: phaseChanged)\n            if commandsChanged { observer.commandsDidChange() }\n        }\n")],
    "Commands.swift": [
        (re.compile(r"    var topLevelCommands: .*?(?=^}$)", re.S | re.M),
         "    var menus: [(placement: CommandGroupPlacement, content: AnyView)] = []\n    var groups: [UUID: CommandAccumulator] = [:]\n"
         "    var flags: Set<CommandFlag> = []\n\n    init() {}\n"),
        ("var commandsOutputs = Content._makeCommands(", "let commandsOutputs = Content._makeCommands("),
        ("if let commandsList = outputs.preferences.commandsList {", "if let commandsList = commandsOutputs.preferences.commandsList {"),
        ("import COpenSwiftUI\n", "import COpenSwiftUI\nimport Foundation\n")],
    "CommandsList.swift": [("                if let resolver = operation.resolver {\n                    resolver(operation, &resolved)\n                }\n",
                            "                operation.resolve(into: &resolved)\n")],
    "Text+View.swift": [("        if requiresTextLayoutManager {\n", "        if requiresTextLayoutManager, false {                 // (it is an empty class here)\n"),
                        ("            var outputs = makeCommonAttributes(view: view, inputs: inputs)\n            let options = representation.representationOptions(inputs: inputs)\n"
                         "            _openSwiftUIUnimplementedWarning()\n",
                         "            var outputs = _ViewOutputs()\n            representation.makeRepresentation(\n                inputs: inputs,\n"
                         "                context: Attribute(MakeRepresentableContext(text: view.value, environment: inputs.environment)),\n                outputs: &outputs\n            )\n"),
                        ("    private struct MakeRepresentableContext {}\n",
                         "    private struct MakeRepresentableContext: Rule {\n        @Attribute var text: Text\n        @Attribute var environment: EnvironmentValues\n\n"
                         "        var value: PlatformTextRepresentableContext {\n            .init(text: NSAttributedString(string: text._resolveText(in: environment)))\n        }\n    }\n")],
    "PresentedSceneValueInputModifier.swift": [("public struct PresentedWindowContent {}\n", "")],
    "DynamicLayoutView.swift": [("                outputs = body(elementInputs)\n            }\n            mutateLayoutMap(",
        "                outputs = body(elementInputs)\n            }\n            if elementInputs.needsGeometry,\n"
        "               let targets = Graph.withoutUpdate({ inputs.environment.value.scrollTargets }) {      // (who scrolls to views asks where they are)\n"
        "                targets.add(item.id.allExplicitIDs, elementInputs)\n            }\n            mutateLayoutMap(")],
    "NavigationPath.swift": [("    private struct Entry {", "    struct Entry {"), ("    private var entries:", "    var entries:")],
    "Slider.swift": [("label.accessibilityLabel()", "label"), ("_minimumValueLabel.accessibilityLabel()", "_minimumValueLabel"), ("_maximumValueLabel.accessibilityLabel()", "_maximumValueLabel")],
    "DisclosureGroup.swift": [(re.compile(r"@available\(OpenSwiftUI_v2_0, \*\)\nstruct DisclosureGroupControl<.*?^}\n", re.S | re.M), "")],
    "TextField.swift": [("        guard axis == .vertical, let width = proposal.width,", "        if axis == .horizontal { size.height = nsView.lineFieldHeight }\n        guard axis == .vertical, let width = proposal.width,"), ("    private init(\n        text: Binding<String>,\n        label: Label,", "    init(\n        text: Binding<String>,\n        label: Label,"), ("        HStack {\n            if #available(OpenSwiftUI_v6_0, *) {\n                TextFieldLabel(label: label)\n            } else {\n                label\n            }\n"
                         "            AppKitTextField(\n                text: $text,\n                prompt: prompt,",
                         "        FieldRow(label: label, prompt: prompt) { prompt in\n            AppKitTextField(\n                text: $text,\n                prompt: prompt,")],
    "SecureField.swift": [("    private init(text: Binding<String>, label: Label, prompt: Text?,", "    init(text: Binding<String>, label: Label, prompt: Text?,"), ("        HStack {\n            if #available(OpenSwiftUI_v6_0, *) {\n                TextFieldLabel(label: label)\n            } else {\n                label\n            }\n",
                           "        FieldRow(label: label, prompt: prompt) { prompt in\n"),
                          ("    static func dismantleNSView(_ view", "    func _overrideSizeThatFits(_ size: inout CGSize, in proposal: _ProposedSize, nsView: FocusSecureTextField) { size.height = nsView.lineFieldHeight }\n\n"
                           "    static func dismantleNSView(_ view")],
    "DisplayListViewPlatform.swift": [("try? ctx.drawLayer(flags: []) { _ in\n            // TODO: Blocked by GraphicsContext\n            _openSwiftUIUnimplementedFailure()\n",
                                       "ctx.withCGContext { layer.render(in: $0) \n")],
    "SymbolEffect.swift": [("        get { _openSwiftUIUnimplementedFailure() }\n        set { _openSwiftUIUnimplementedFailure() }\n", "        get { [] }\n        set {}\n")],
    "Path.swift": [("        default:\n            _openSwiftUIUnimplementedFailure()\n        }\n    }\n\n    public func offsetBy(",
                    "        default:\n            var path = Path()\n            path.addPath(self, transform: transform)\n            return path\n        }\n    }\n\n    public func offsetBy(")],
    "ShapeLayer.swift": [("    mutating func visitPaint<P>(_ paint: P) where P: ResolvedPaint {\n        _openSwiftUIUnimplementedFailure()\n    }\n",
                          """    mutating func visitPaint<P>(_ paint: P) where P: ResolvedPaint {
        let color = paint as? Color.Resolved
        var shadow = shadow
        if let color { shadow.color.opacity *= color.opacity }
        switch ShapeType(path) {
        case .empty:
            platform.setShadow(nil, layer: layer)
            return
        case let .rect(_, radius, style) where color != nil:
            layer.shadowPathIsBounds = true
            layer.shadowPath = nil
            if updateShape {
                layer.cornerRadius = radius
                layer.cornerCurve = style == .continuous ? .continuous : .circular
            }
        default:
            let moved = offset == .zero ? path : path.applying(CGAffineTransform(translationX: -offset.x, y: -offset.y))
            layer.shadowPathIsBounds = false
            layer.shadowPath = color != nil || paint.isOpaque ? moved.cgPath : nil
            if updateShape { layer.cornerRadius = 0 }
        }
        platform.setShadow(shadow, layer: layer)
    }
""")],
    "Drop.swift": [
        ("    case closure(isTargeted: Binding<Bool>?, perform: ([NSItemProvider]) -> Bool)", "    case closure(isTargeted: Binding<Bool>?, perform: ([NSItemProvider], CGPoint) -> Bool)"),
        ("            return action(dropItemProviders(from: sender.pasteboard, for: contentTypes))", "            return action(dropItemProviders(from: sender.pasteboard, for: contentTypes), info(for: sender).location)"),
        ("        perform action: @escaping (_ providers: [NSItemProvider]) -> Bool\n    ) -> some View {\n        overlay {",
         "        perform action: @escaping (_ providers: [NSItemProvider]) -> Bool\n    ) -> some View {\n        onDrop(of: supportedContentTypes, isTargeted: isTargeted) { providers, _ in action(providers) }\n    }\n\n"
         "    nonisolated public func onDrop(\n        of supportedContentTypes: [UTType],\n        isTargeted: Binding<Bool>?,\n"
         "        perform action: @escaping (_ providers: [NSItemProvider], _ location: CGPoint) -> Bool\n    ) -> some View {\n        overlay {")],
    "TableColumn.swift": [("    private init(label: Label, comparator: Sort?,", "    init(label: Label, comparator: Sort?,")],
    "TaskModifier.swift": [("    @inlinable\n    public init(\n        value: Value,", "    @inlinable\n    nonisolated public init(\n        value: Value,")],
    "AutomaticLabeledContentStyle.swift": [(re.compile(r"#if os\(macOS\)\n// TODO\nstruct HStackLabeledContentStyle: .*", re.S), "")],
    "PlatformViewRepresentable.swift": [("            size = result\n        }\n        return size\n",
                                         "            size = result\n            content.overrideSizeThatFits(&size, in: proposedSize, platformView: representedViewProvider)\n        }\n        return size\n")],
    "SwitchToggleStyle.swift": [("            switchView()\n                .fixedSize()\n", "            switchView()\n                .fixedSize()\n                .controlBaseline()\n")],
    "StackLayout.swift": [("                $0.geometry.dimensions[explicit: key]\n",
                           "                let place = $0.geometry.origin\n                return $0.geometry.dimensions[explicit: key].map { $0 + (key.axis == .horizontal ? place.x : place.y) }\n"),
                          ("                by: minorRange.length\n", "                by: childrenPtr.contains { $0.geometry.dimensions.size[minorAxis] == .infinity } ? .infinity : minorRange.length\n")],
    "LabeledContent.swift": [("            content.selectableTextByDefault()\n", "            content\n")],
    "ListStyle.swift": [(re.compile(r"struct ColumnarLabeledContentStyle: .*?^}\n\n", re.S | re.M), "")],
    "FormLayout.swift": [("        VStack(alignment: .leading, spacing: 8) { content }\n            .modifier(FormContentInsets(defaultInset: 0))",
                          "        FormColumns(content: content).modifier(FormContentInsets(defaultInset: 0))")],
    "Grid.swift": [(re.compile(r"    nonisolated public func gridCellColumns.*?(?=    @inlinable\n    nonisolated public func gridColumnAlignment)", re.S), "")],
    "Sheet.swift": [("fileprivate var action:", "var action:"), ("private struct SheetDismissKey", "struct SheetDismissKey")],
    "NSHostingView.swift": [
        ("    private var toolbarRefreshPending = false\n",
         "    private var toolbarRefreshPending = false\n    /// Hears what the content says about its window.\n"
         "    var windowPreferences: ((PreferenceValues) -> Void)? { didSet { scheduleToolbarRefresh() } }\n"
         "    private var shortcuts: [KeyboardShortcutBinding] = []\n    /// Whether its views live although it is in no window (menus are read out of such).\n"
         "    var needsNoWindow = false { didSet { updateRemovedState() } }\n\n"
         "    open override func performKeyEquivalent(with event: NSEvent) -> Bool {\n"
         "        if let binding = shortcuts.first(where: { $0.shortcut.matches(event) }) {\n"
         "            Update.dispatchImmediately(reason: nil) { binding.action() }\n            return true\n        }\n"
         "        return super.performKeyEquivalent(with: event)\n    }\n"),
        ("        if window == nil {\n            removedState.insert(.unattached)", "        if window == nil && !needsNoWindow {\n            removedState.insert(.unattached)"),
        ("                    viewGraph.addPreference(ToolbarPreferenceKey.self)\n",
         "                    viewGraph.addPreference(ToolbarPreferenceKey.self)\n                    WindowPreferenceKeys.add(to: viewGraph)\n"),
        ("                    viewGraph.removePreference(ToolbarPreferenceKey.self)\n",
         "                    viewGraph.removePreference(ToolbarPreferenceKey.self)\n                    WindowPreferenceKeys.remove(from: viewGraph)\n"),
        ("        let preference = Update.ensure {\n            updateGraph()\n            return viewGraph.preferenceValues()[ToolbarPreferenceKey.self]\n        }\n",
         "        let values = Update.ensure {\n            updateGraph()\n            return viewGraph.preferenceValues()\n        }\n"
         "        shortcuts = values[KeyboardShortcutBindingsKey.self].value\n        windowPreferences?(values)\n"
         "        let preference = values[ToolbarPreferenceKey.self]\n"),
        ("        if let environmentOverride {\n            environment.plist", "        configure(&environment)\n        if let environmentOverride {\n            environment.plist")],
    "Text+StringDrawingContext.swift": [("import UIFoundation_Private\n", "import UIFoundation_Private\nimport AppKit\n")],
}


# what OpenSwiftUI stops the program for where it is not done, with something that does no harm instead: file -> (the lines before, what to do)
GAPS = {
    "OpenSwiftUIGlue.swift": [("    override public final func linkURL(_ parameters: LinkURLParameters) -> URL? {\n", """        guard let text = parameters.stringDrawing.storage else { return nil }
        let storage = NSTextStorage(attributedString: text), manager = NSLayoutManager()
        let container = NSTextContainer(size: CGSize(width: parameters.size.width + 1, height: .greatestFiniteMagnitude))
        container.lineFragmentPadding = 0
        manager.addTextContainer(container)
        storage.addLayoutManager(manager)
        let glyph = manager.glyphIndex(for: parameters.point, in: container)
        guard glyph < manager.numberOfGlyphs,
              manager.boundingRect(forGlyphRange: NSRange(location: glyph, length: 1), in: container).insetBy(dx: -1, dy: -1).contains(parameters.point)
        else { return nil }
        let link = storage.attribute(.link, at: manager.characterIndexForGlyph(at: glyph), effectiveRange: nil)
        return link as? URL ?? (link as? String).flatMap { URL(string: $0) }
""")],
    "AccessibilityLargeContentView.swift": [("        transformPreference(AccessibilityLargeContentViewTree.Key.self) { value in\n    ", "")],
    "OffsetEffect.swift": [("        animation: Animation = Animation.default\n    ) -> some View {\n", "        offset(from)\n")],
    "GraphicsImage.swift": [("        default: return nil\n        }\n        #else\n", "        return nil\n")],
    "Path.swift": [
        ("    public func normalized(eoFill: Bool = true) -> Path {\n", "        Path(CGPathCreateCopyByNormalizing(cgPath, eoFill))\n"),
        ("    public func intersection(\n        _ other: Path,\n        eoFill: Bool = false\n    ) -> Path {\n",
         "        Path(CGPathCreateCopyByIntersectingPath(cgPath, other.cgPath, eoFill))\n"),
        ("    public func union(\n        _ other: Path,\n        eoFill: Bool = false\n    ) -> Path {\n",
         "        Path(CGPathCreateCopyByUnioningPath(cgPath, other.cgPath, eoFill))\n"),
        ("    public func subtracting(\n        _ other: Path,\n        eoFill: Bool = false\n    ) -> Path {\n",
         "        Path(CGPathCreateCopyBySubtractingPath(cgPath, other.cgPath, eoFill))\n"),
        ("    public func symmetricDifference(\n        _ other: Path,\n        eoFill: Bool = false\n    ) -> Path {\n",
         "        Path(CGPathCreateCopyBySymmetricDifferenceOfPath(cgPath, other.cgPath, eoFill))\n"),
        ("    public func lineIntersection(\n        _ other: Path,\n        eoFill: Bool = false\n    ) -> Path {\n",
         "        Path(CGPathCreateCopyOfLineByIntersectingPath(cgPath, other.cgPath, eoFill))\n"),
        ("    public func lineSubtraction(\n        _ other: Path,\n        eoFill: Bool = false\n    ) -> Path {\n",
         "        Path(CGPathCreateCopyOfLineBySubtractingPath(cgPath, other.cgPath, eoFill))\n"),
        ("    public func offsetBy(\n        dx: CGFloat,\n        dy: CGFloat\n    ) -> Path {\n", "        applying(CGAffineTransform(translationX: dx, y: dy))\n")],
    "Material.swift": [("    package func _apply(to shape: inout _ShapeStyle_Shape) {\n", "        material._apply(to: &shape)\n")],
    "ContentTransition.swift": [
        ("        layoutDirection: LayoutDirection\n    ) {\n", ""),
        ("        modifier: _GraphValue<_ContentTransitionGroup>,\n        inputs: _ViewInputs,\n        body: @escaping (_Graph, _ViewInputs) -> _ViewOutputs\n    ) -> _ViewOutputs {\n",
         "        body(_Graph(), inputs)\n"),
        ("        modifier: _GraphValue<ContentTransitionEffect>,\n        inputs: _ViewInputs,\n        body: @escaping (_Graph, _ViewInputs) -> _ViewOutputs\n    ) -> _ViewOutputs {\n",
         "        body(_Graph(), inputs)\n")],
    "SymbolEffect.swift": [("        for identifier: Int\n    ) {\n", "")],
    "Image.swift": [("        logicalListener: AnimationListener?\n    ) -> UInt32 {\n", "        0\n")],
    "GraphicsContext.swift": [("        content: (inout GraphicsContext) throws -> Void\n    ) throws {\n", "        var layer = self\n        try content(&layer)\n")],
    "NSViewResponder.swift": [("    var focusItem: FocusItem? {\n", "        nil\n"), ("    var isInVisibleRect: Bool {\n", "        true\n"),
                              ("    var focusRingView: (NSView & FocusRingDelegate)? {\n", "        nil\n")],
    "AttributeGraphAdditions.swift": [("    package func addTraceEvent<T>(_ event: UnsafePointer<Int8>, value: T) {\n", ""),
                                      ("    package static func cancelCurrentUpdateIfDeadlinePassed() -> Bool {\n", "        false\n")],
    "ListStyle.swift": [(f"struct {name}LabeledContentStyle: LabeledContentStyle {{\n    func makeBody(configuration: Configuration) -> some View {{\n",
                         "        LeadingTrailingLabeledContentStyle(spacing: nil).makeBody(configuration: configuration)\n")
                        for name in ("Accessibility", "FormBox", "GroupedFormTextField")],
    "GradientPaint.swift": [("    package func draw(path: Path, style: PathDrawingStyle, in context: GraphicsContext, bounds: CGRect?) {\n", """        let rect = path.boundingRect
        guard !rect.isEmpty, !rect.isNull, !rect.isInfinite else { return }
        let moved = CGAffineTransform(translationX: -rect.minX, y: -rect.minY)
        guard let image = makeImage(path: path.applying(moved).cgPath, bounds: (bounds ?? rect).applying(moved), size: rect.size, scale: 2) else { return }
        context.withCGContext { cg in
            cg.saveGState()
            cg.translateBy(x: rect.minX, y: rect.maxY)
            cg.scaleBy(x: 1, y: -1)
            cg.draw(image, in: CGRect(origin: .zero, size: rect.size))
            cg.restoreGState()
        }
""")],
}


class SwiftUI:
    """OpenSwiftUI as the one module SwiftUI, and what it needs, which is linked into it."""

    def __init__(self, tools, folder: Path):
        self.tools, self.folder = tools, folder
        at = {n: checkout(folder, f"darlinghq/{n}") for n in ("openswiftui", "openattributegraph", "openrenderbox",
                                                               "opencoregraphics", "swift-log", "swift-runtime-headers", "darling-swift")}
        self.at, self.recipe = at, at["darling-swift"] / "overlays" / "OpenSwiftUI"
        self.stage = WORK / "swiftui"
        made = WORK / "generated" / "swift" / "Runtime"
        made.mkdir(parents=True, exist_ok=True)
        text = (at["swift-runtime-headers"] / "include/swift/Runtime/CMakeConfig.h.in").read_text()
        (made / "CMakeConfig.h").write_text(text.replace("@SWIFT_VERSION_MAJOR@", "6").replace("@SWIFT_VERSION_MINOR@", "4"))
        shutil.rmtree(self.stage, ignore_errors=True)
        subprocess.run([sys.executable, str(self.recipe / "stage" / "stage-as-swiftui.py"), str(at["openswiftui"] / "Sources"), str(self.stage / "Sources")], check=True)
        self.apples_way()
        self.compute = copy_of(checkout(folder, "jcmosc/compute") / "Sources", "compute")
        self.graph_includes = [self.compute / m / "include" for m in ("ComputeCxx", "Utilities", "Platform")]
        self.box_include = at["openrenderbox"] / "Sources/OpenRenderBoxCxx/include"
        h = at["swift-runtime-headers"]
        self.runtime_includes = [h / "include", h / "stdlib/include", h / "stdlib/public/SwiftShims", WORK / "generated"]
        self.objects: list = []
        self.made = False                                    # (while going through steps an earlier run did)
        self.shims_ready = None

    def apples_way(self) -> None:
        """Darling's headers are not quite Apple's, and where that matters its sources have both ways; maclayer's are written
        like Apple's. (Its own additions, like ImageRenderer, stay.)"""
        root = self.stage / "Sources"
        for mine in sorted((HERE / "packages/OpenSwiftUI").glob("*.swift")):       # whole files (most from a newer OpenSwiftUI), its own way or missing there
            theirs = list(root.rglob(mine.name))
            if len(theirs) > 1:
                raise SystemExit(f"{mine.name}: replaces {len(theirs)} files")
            shutil.copy(mine, theirs[0] if theirs else root / "OpenSwiftUICore" / mine.name)
        keep = {"NamedColor.swift", "NamedImage.swift", "Drag.swift"}
        for path in root.rglob("*.swift"):
            text = path.read_text("utf-8")
            new = text
            if path.name not in keep:
                new = re.sub(r"^(\s*#if !?)OPENSWIFTUI_DARLING$", r"\1OPENSWIFTUI_DARLING_HEADERS", new, flags=re.M)
            if "OpenObservation" in new:                     # the system's module, which the classes of programs are written with
                new = re.sub(r"(@_spi\(OpenSwiftUI\)\s*)?((?:public |package )?import )OpenObservation", r"@_spi(SwiftUI) \2Observation", new)
                new = new.replace("OpenObservation.", "Observation.")
            for before, instead in GAPS.get(path.name, ()):
                gap = before + "        _openSwiftUIUnimplementedFailure()\n"
                if new.count(gap) != 1:
                    raise SystemExit(f"{path}: {new.count(gap)} gaps after {before!r}")
                new = new.replace(gap, before + instead)
            for old, say in PATCHES.get(path.name, ()):
                found = old.search(new) if isinstance(old, re.Pattern) else old in new
                if not found:
                    raise SystemExit(f"{path}: not found: {old}")
                new = old.sub(lambda _m, say=say: say, new) if isinstance(old, re.Pattern) else new.replace(old, say)
            if new != text:
                path.write_text(new, "utf-8")

    def sources(self, repository: str, *patterns: str):
        root = self.at.get(repository, Path(repository)) / "Sources"
        return sorted({p for pattern in patterns for p in root.glob(pattern)})

    def swift(self, module: str, sources, flags=(), **more) -> None:
        self.objects.append(B.BUILD / f"{module}.o" if self.made or os.environ.get("KEEP") else swift_object(self.tools, module, sources, flags, **more))

    def native(self, group: str, sources, flags, arc: bool = True) -> None:
        def make(p: Path):
            name = "-".join([group, *p.parts[-3:]])
            if self.made:
                return B.BUILD / "native" / f"{name}.o"
            try:
                return native(self.tools, p, [*flags, *(["-fobjc-arc"] if arc and p.suffix in (".m", ".mm") else [])], name)
            except SystemExit as e:
                return e
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            done = list(pool.map(make, sources))
        failed = [str(d) for d in done if isinstance(d, SystemExit)]
        if failed:
            sys.exit("\n".join(failed))
        self.objects += done

    # ---------------------------------------------------------------- the parts
    def common(self):
        return ["-DCF_BRIDGED_TYPE(...)=", "-DCG_BRIDGED_TYPE(...)=", "-DOPENATTRIBUTEGRAPH", "-DOPENATTRIBUTEGRAPH_DARLING", "-DOPENRENDERBOX_CF_CGTYPES=1",
                "-Wno-everything", *[f for h in ("math.h", "stdio.h", "stdlib.h", "string.h", "CoreGraphics/CoreGraphics.h") for f in ("-include", h)], *[f"-I{p}" for p in (*self.graph_includes, self.box_include, *self.runtime_includes,
                                                      self.at["openrenderbox"] / "Sources/OpenRenderBoxShims/include")]]

    def logging(self) -> None:
        self.swift("Logging", self.sources("swift-log", "Logging/**/*.swift"), [
            "-module-abi-name", "MaclayerSwiftLog", "-package-name", "swift_log", "-DSWIFT_PACKAGE", "-enable-upcoming-feature", "ExistentialAny",
            "-enable-upcoming-feature", "MemberImportVisibility"], evolution=False, version="6")

    def attribute_graph(self) -> None:
        """The engine: James Moschou's Compute, behind OpenAttributeGraph's shims."""
        c = self.compute
        maps = ["-Xcc", f"-fmodule-map-file={c}/ComputeCxx/include/module.modulemap", *[f for i in self.graph_includes for f in ("-Xcc", f"-I{i}")]]
        self.swift("ComputeCxxSwiftSupport", sorted((c / "ComputeCxxSwiftSupport").glob("*.swift")), [])
        self.swift("Compute", sorted((c / "Compute").rglob("*.swift")), [*maps, "-enable-experimental-feature", "Extern"], version="6")
        shims = copy_of(self.at["openattributegraph"] / "Sources/OpenAttributeGraphShims", "graph-shims")
        adapter = shims / "Adapter/Compute.swift"             # (it says "none" where the engine knows it; observed objects need it)
        adapter.write_text(adapter.read_text("utf-8").replace("public var subgraph2: Subgraph? { nil }", "public var subgraph2: Subgraph? { subgraph }"), "utf-8")
        self.swift("OpenAttributeGraphShims", sorted(shims.rglob("*.swift")), [
            *maps, "-DSWIFT_PACKAGE", "-package-name", "openattributegraph", "-DOPENATTRIBUTEGRAPH_COMPUTE", "-DOPENATTRIBUTEGRAPH_DARLING",
            "-enable-upcoming-feature", "InternalImportsByDefault"])
        flags = [*self.common(), f"-I{c}/ComputeCxx", f"-I{c}/ComputeCxx/internalInclude", f"-I{c}/Platform",
                 "-DCOMPILED_WITH_SWIFT", "-DPURE_BRIDGING_MODE",
                 "-include", "mach/mach.h"]
        # (without its debugging server, and without what reads libraries' headers)
        files = sorted(p for m in ("ComputeCxx", "Platform", "Utilities") for e in (".c", ".cpp", ".mm") for p in (c / m).rglob("*" + e)
                       if p.parent.name != "Debug" and p.name not in ("MachOFile.cpp", "image.cpp"))
        counted = {p for p in files if p.suffix == ".mm"}     # (Swift's headers want these without automatic counting)
        self.native("graph", [HERE / "packages/Compute/image.c", *(p for p in files if p not in counted)], flags)
        self.native("graph", sorted(counted), flags, arc=False)

    def render_box(self) -> None:
        flags = ["-DSWIFT_PACKAGE", "-package-name", "openrenderbox", "-DOPENRENDERBOX_CF_CGTYPES", "-Xcc", "-DOPENRENDERBOX_CF_CGTYPES=1",
                 "-Xcc", f"-fmodule-map-file={self.box_include}/module.modulemap", "-Xcc", f"-I{self.box_include}"]
        for module in ("OpenRenderBox", "OpenRenderBoxShims"):
            self.swift(module, self.sources("openrenderbox", f"{module}/**/*.swift"), flags)
        self.native("box", self.sources("openrenderbox", *[f"OpenRenderBoxCxx/**/*{e}" for e in (".c", ".cpp", ".m", ".mm")]), self.common())

    def graphics_shims(self) -> None:
        for module in ("OpenCoreGraphicsShims", "OpenQuartzCoreShims"):
            self.swift(module, self.sources("opencoregraphics", f"{module}/**/*.swift"), ["-DSWIFT_PACKAGE", "-DOPENCOREGRAPHICS_COREGRAPHICS"])


    RELEASES = ("v1_0 v1_4 v2_0 macOS_v2_0 v2_1 v2_3 v3_0 v3_2 v3_4 v4_0 v4_1 v4_4 v5_0 v5_1 v5_2 v5_4 v5_5 v6_0 v7_0 v8_0").split()

    def shims(self):
        """(the module maps, the include folders) of OpenSwiftUI's Objective-C side."""
        source, maps = WORK / "shims", WORK / "generated" / "maps"
        if self.shims_ready:
            return self.shims_ready
        shutil.rmtree(source, ignore_errors=True)
        for part in ("OpenSwiftUI_SPI", "COpenSwiftUI"):
            shutil.copytree(self.at["openswiftui"] / "Sources" / part, source / part)
        text = source / "OpenSwiftUI_SPI/Overlay/Foundation/Localization.m"      # (macOS's way: with Markdown)
        text.write_text(text.read_text("utf-8").replace("#if OPENSWIFTUI_DARLING", "#if 0"), "utf-8")
        text = source / "OpenSwiftUI_SPI/Overlay/Foundation/BaseDateProvider.m"          # (its few strings inside: there is no bundle)
        strings = plistlib.loads((source / "OpenSwiftUI_SPI/Resources/CoreDateProvider.strings").read_bytes())
        table = ", ".join(f'@"{k}": @"{v}"' for k, v in strings.items())
        body = text.read_text("utf-8")
        new = re.sub(r"(NSString \*LocalizedString\(NSString \*key, NSLocale \*locale\) \{\n).*?^\}", lambda m: m.group(1) + f"""    static NSDictionary *known;
    static dispatch_once_t once;
    dispatch_once(&once, ^{{ known = @{{{table}}}; }});
    return known[key];
}}""", body, flags=re.S | re.M)
        if new == body or not table:
            raise SystemExit("BaseDateProvider.m: LocalizedString is not what it was")
        text.write_text(new, "utf-8")
        text = source / "COpenSwiftUI/Overlay/CoreVideo/DisplayLink.c"          # (a display's timer stays, paused, when nothing uses it:
        body = text.read_text("utf-8")                                          #  freeing it, one tick more could be on its way)
        for old, new in (("manager->state == 0 && manager->pausedDisplayLinks != 0", "manager->state == 0"),
                         ("    if (manager->pausedDisplayLinks == 0 &&\n        manager->totalDisplayLinks == 0) {", "    if (false) {"),
                         ("(manager->totalDisplayLinks == 0 &&\n                                 manager->state == 0)", "false")):
            if body.count(old) != 1:
                raise SystemExit(f"DisplayLink.c: {old!r} is not there")
            body = body.replace(old, new)
        text.write_text(body, "utf-8")
        own = HERE / "packages" / "SwiftUI" / "shims"        # (instead of headers whose licences do not fit, and of AppKit's own)
        for header in own.glob("*.h"):
            for there in source.rglob(header.name):
                shutil.copy(header, there)
        maps.mkdir(parents=True, exist_ok=True)
        without = "".join(f' exclude header "{h}"\n' for h in sorted((source / "COpenSwiftUI/Shims/UIKit").glob("*.h")))
        (maps / "COpenSwiftUI.modulemap").write_text(f'module COpenSwiftUI {{\n umbrella "{source}/COpenSwiftUI"\n{without} export *\n}}\n')
        helpers = checkout(self.folder, "darlinghq/opencombine") / "Sources/COpenCombineHelpers/include"
        self.shims_ready = ([maps / "COpenSwiftUI.modulemap", source / "OpenSwiftUI_SPI/module.modulemap", helpers / "module.modulemap",
                 *[i / "module.modulemap" for i in self.graph_includes]],
                [*self.graph_includes, self.box_include, helpers,
                 source / "OpenSwiftUI_SPI", source / "COpenSwiftUI"])
        return self.shims_ready

    def c_flags(self):
        maps, includes = self.shims()
        return ["-DOPENSWIFTUI_SWIFTUI_ABI=1", "-DOPENSWIFTUI_CF_CGTYPES=1", "-DOPENRENDERBOX_CF_CGTYPES=1", "-DOPENSWIFTUI_LINK_COREUI=0",
                "-DOPENSWIFTUI_LINK_CORESVG=0", "-DOPENSWIFTUI_NO_ADAPTIVE_IMAGE_GLYPH", "-DOPENSWIFTUI_DARLING=1", "-Wno-undef-prefix",
                *[f"-fmodule-map-file={m}" for m in maps], *[f"-I{i}" for i in includes]]

    def swift_ui(self) -> None:
        own = sorted((HERE / "packages" / "SwiftUI").glob("*.swift"))
        # maclayer's files take the place of those with the same name, and of those they say they replace
        gone = {"PreviewMacro.swift"} | {p.name for p in own}
        for p in own:
            for line in re.findall(r"^//  replaces: (.*)$", p.read_text("utf-8"), re.M):
                gone |= set(line.split())
        theirs = self.sources(str(self.stage), "OpenSwiftUICore/**/*.swift", "OpenSwiftUI/**/*.swift")
        for name in gone - {p.name for p in theirs} - {p.name for p in own}:
            raise SystemExit(f"nothing to replace: {name}")
        sources = [p for p in theirs if p.name not in gone] + own
        on = ("DARLING NO_MORPHOLOGY NO_ADAPTIVE_IMAGE_GLYPH SWIFTUI_ABI RELEASE_2024 SUPPORT_2021_API SUPPORT_2022_API SUPPORT_2023_API "
              "SUPPORT_2024_API CF_CGTYPES SWIFT_LOG ENABLE_PRIVATE_IMPORTS").split()
        old = "iOS 13.0, macOS 10.15, tvOS 13.0, watchOS 6.0, visionOS 1.0"
        available = [f"OpenSwiftUI_{r}:{old}" for r in self.RELEASES] + ["_distantFuture:iOS 99.0, macOS 99.0, tvOS 99.0, watchOS 99.0, visionOS 99.0"]
        self.swift("SwiftUI", sources, [
            "-module-abi-name", "SwiftUI", "-package-name", "private_swiftui", "-DOPENSWIFTUI", *[f"-DOPENSWIFTUI_{f}" for f in on],
            "-DOPENRENDERBOX_CF_CGTYPES", "-DSWIFT_PACKAGE", "-DSWIFT_MODULE_RESOURCE_BUNDLE_UNAVAILABLE",
            "-Xfrontend", "-disable-availability-checking", "-Xfrontend", "-enable-private-imports", "-Xfrontend", "-experimental-spi-only-imports",
            *[f for u in ("BareSlashRegexLiterals", "InternalImportsByDefault", "InferSendableFromCaptures") for f in ("-enable-upcoming-feature", u)],
            "-enable-experimental-feature", "Extern", *[f for a in available for f in ("-enable-experimental-feature", f"AvailabilityMacro={a}")],
            *[f for c in self.c_flags() for f in ("-Xcc", c)]])


    def c_parts(self) -> None:
        root = WORK / "shims"
        self.shims()
        files = sorted(p for part in ("COpenSwiftUI", "OpenSwiftUI_SPI") for p in (root / part).rglob("*.[cm]") if "UIKit" not in p.parts)
        modular = [p for p in files if p.parts[-3:-1] == ("Overlay", "CoreGraphics") and p.suffix == ".m" or p.name == "CUIDefaultDisplayGamut.m"]
        flags = [*self.c_flags(), "-Wno-everything", f"-I{B.BUILD}/modules", *[f for h in ("math.h", "stdio.h", "stdlib.h", "string.h", "Block.h") for f in ("-include", h)]]
        self.native("ui", [p for p in files if p not in modular], flags)
        self.native("ui", modular, [*flags, "-fmodules", f"-fmodules-cache-path={WORK}/cache-{B.ARCH}"])

    def link(self) -> None:
        library(self.tools, "SwiftUI", self.objects, link=[
            "-x", "-dead_strip", "-undefined", "dynamic_lookup", *[f"-lswift{m}" for m in ("AppKit", "CoreFoundation", "CoreGraphics", "CoreText", "Darwin", "Dispatch", "Foundation", "ObjectiveC", "QuartzCore", "os")],
            *[B.OUT / f"{m}.dylib" for m in ("Combine", "Symbols", "DeveloperToolsSupport", "CoreTransferable", "UniformTypeIdentifiers")],
            *[f for m in ("AppKit", "CoreFoundation", "CoreGraphics", "CoreText", "Foundation") for f in ("-framework", m)],
            self.tools[1] / "macosx/libswift_Concurrency.dylib", self.tools[1] / "macosx/libswiftObservation.dylib", self.tools[1] / "macosx/libswiftSynchronization.dylib",
            B.REPO / "maclayer/macrun" / ("libc++.1.dylib" if B.ARCH == "arm64" else f"{B.ARCH}/libc++.1.dylib")])
        (B.BUILD / "swiftui.flags").write_text("\n".join(f for c in self.c_flags() for f in ("-Xcc", c)))       # (for programs that import it)
        for name in ("openswiftui", "openattributegraph", "openrenderbox", "opencoregraphics", "swift-log"):
            shutil.copy(next(self.at[name].glob("LICENSE*")), B.OUT / f"LICENSE.{name}.txt")
        shutil.copy(checkout(self.folder, "jcmosc/compute") / "LICENSE", B.OUT / "LICENSE.compute.txt")


def small_frameworks(tools, folder: Path) -> None:
    """Those SwiftUI and its programs use, maclayer's own but for CoreTransferable (Darling's, Apache-2.0)."""
    transfer = copy_of(checkout(folder, "darlinghq/darling-swift") / "overlays" / "CoreTransferable", "transferable")
    named = transfer / "NSItemProvider+Transferable.swift"                      # (their header has no Swift name for this one)
    named.write_text(named.read_text().replace("NSItemProviderRepresentationVisibility", "NSItemProvider.RepresentationVisibility").replace(
        "hasItemConforming(toTypeIdentifier: ", "hasItemConformingToTypeIdentifier("))
    for name, under in (("DeveloperToolsSupport", False), ("Symbols", False), ("QuartzCore", True), ("CoreText", True), ("CoreTransferable", False)):
        sources = sorted((transfer if name == "CoreTransferable" else HERE / "packages" / name).glob("*.swift"))
        obj = swift_object(tools, name, sources, ["-import-underlying-module", "-module-link-name", f"swift{name}"] if under else [])
        library(tools, f"libswift{name}" if under else name, [obj], f"/usr/lib/swift/libswift{name}.dylib" if under else "", [
            "-lswiftFoundation", "-lswiftDispatch", "-lswiftCoreGraphics", B.OUT / "Combine.dylib", "-framework", "Foundation", "-framework", "CoreGraphics",
            *([B.OUT / "UniformTypeIdentifiers.dylib"] if name == "CoreTransferable" else [])])


def swiftui(tools, folder: Path) -> None:
    s = SwiftUI(tools, folder)
    for i, step in enumerate([s.logging, s.attribute_graph, s.render_box, s.graphics_shims, s.swift_ui, s.c_parts]):
        s.made = i < int(os.environ.get("FROM", "0"))
        step()
    s.link()


PACKAGES = {"Combine": combine, "Small": small_frameworks, "SwiftUI": swiftui}


def main() -> None:
    global WORK
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--toolchain", required=True, type=Path)
    ap.add_argument("--sources", required=True, type=Path)
    ap.add_argument("--arch", default="arm64", choices=("arm64", "x86_64"))
    ap.add_argument("only", nargs="*")
    a = ap.parse_args()
    if a.arch != "arm64":
        WORK = WORK.with_name(f"packages-{a.arch}")       # (its own, so that both can be built at the same time)
        B.for_arch(a.arch)
    B.write_sdk_libraries()
    tools = a.toolchain, B.BUILD / "resource-dir"
    for name, make in PACKAGES.items():
        if not a.only or name in a.only:
            make(tools, a.sources)


if __name__ == "__main__":
    main()

//
//  Menus.swift: menus out of views: Menu, contextMenu, and what buttons, toggles and pickers are in them. (maclayer)
//

import AppKit
public import Foundation
import OpenAttributeGraphShims
#if canImport(DeveloperToolsSupport)
public import DeveloperToolsSupport
#endif

/// Whether a view is made for a menu, to be read and not to be drawn.
struct InMenu: ViewInputPredicate {
    static func evaluate(inputs: _GraphInputs) -> Bool {
        inputs[IsPlatformItemListSourceInput.self]
    }
}

// MARK: - What menus are made of

/// One entry of a menu: its label is read out of a view.
struct MenuLeaf<Label: View>: PrimitiveView, UnaryView {
    enum Kind {
        case action(ButtonRole?, () -> Void)
        case toggle(ToggleState, () -> Void)
    }

    var label: Label
    var kind: Kind

    nonisolated static func _makeView(view: _GraphValue<Self>, inputs: _ViewInputs) -> _ViewOutputs {
        var outputs = _ViewOutputs()
        let label = Attribute(PlatformItemListGenerator(
            content: view.value[offset: { .of(&$0.label) }], inputs: inputs, inputsIncludeGeometry: true))
        outputs.preferences.writePlatformItemList(
            inputs: inputs.preferences,
            value: Attribute(Entry(view: view.value, label: label, isEnabled: inputs.isEnabled, shortcut: inputs.base.keyboardShortcut)))
        return outputs
    }

    private struct Entry: Rule {
        @Attribute var view: MenuLeaf
        @Attribute var label: PlatformItemList
        @Attribute var isEnabled: Bool
        @Attribute var shortcut: KeyboardShortcut?

        var value: PlatformItemList {
            var item = label.items.joined
            item.isEnabled = isEnabled
            item.keyboardShortcut = shortcut
            item.systemItem = .button
            switch view.kind {
            case let .action(role, action):
                item.buttonRole = role
                item.selectionBehavior = .init(onSelect: action)
            case let .toggle(state, action):
                item.toggleState = state
                item.selectionBehavior = .init(onSelect: action)
            }
            return PlatformItemList(items: [item])
        }
    }
}

/// A menu within a menu, or a group with a title.
struct MenuBranch<Label: View, Content: View>: PrimitiveView, UnaryView {
    var label: Label
    var content: Content
    var system: PlatformItemList.Item.SystemItem

    nonisolated static func _makeView(view: _GraphValue<Self>, inputs: _ViewInputs) -> _ViewOutputs {
        var outputs = _ViewOutputs()
        let label = Attribute(PlatformItemListGenerator(
            content: view.value[offset: { .of(&$0.label) }], inputs: inputs, inputsIncludeGeometry: true))
        let content = Attribute(PlatformItemListGenerator(
            content: view.value[offset: { .of(&$0.content) }], inputs: inputs, inputsIncludeGeometry: true))
        outputs.preferences.writePlatformItemList(
            inputs: inputs.preferences,
            value: Attribute(Entry(view: view.value, label: label, content: content, isEnabled: inputs.isEnabled)))
        return outputs
    }

    private struct Entry: Rule {
        @Attribute var view: MenuBranch
        @Attribute var label: PlatformItemList
        @Attribute var content: PlatformItemList
        @Attribute var isEnabled: Bool

        var value: PlatformItemList {
            var item = label.items.joined
            item.isEnabled = isEnabled
            item.systemItem = view.system
            item.children = content
            return PlatformItemList(items: [item])
        }
    }
}

extension [PlatformItemList.Item] {
    /// Several texts and images of one label as one item.
    var joined: PlatformItemList.Item {
        guard var first else { return .init() }
        for other in dropFirst() {
            if first.text == nil {
                first.text = other.text
            } else if let text = other.text {
                let whole = NSMutableAttributedString(attributedString: first.text!)
                whole.append(NSAttributedString(string: " "))
                whole.append(text)
                first.text = whole
            }
            first.resolvedImage = first.resolvedImage ?? other.resolvedImage
        }
        return first
    }

    /// The same as a title and a picture.
    var merged: (title: String, image: NSImage?, isLabel: Bool) {
        let one = joined
        return (one.text?.string ?? "", one.resolvedImage?.menuImage, count > 1)
    }
}

extension Image.Resolved {
    /// The picture for a menu or the menu bar.
    var menuImage: NSImage? {
        if let image = basePlatformItemImage as? NSImage {
            return image
        }
        guard case let .cgImage(picture) = image.contents else { return nil }
        let size = image.size
        let made = NSImage(cgImage: picture, size: NSSize(width: size.width, height: size.height))
        made.isTemplate = image.isTemplate
        return made
    }
}

// MARK: - NSMenu

/// The target of a menu's items.
private final class MenuAction: NSObject {
    let action: () -> Void

    init(_ action: @escaping () -> Void) { self.action = action }

    @objc func activate() {
        Update.dispatchImmediately(reason: nil) { action() }
    }
}

extension NSMenu {
    func fill(with items: [PlatformItemList.Item]) {
        removeAllItems()
        autoenablesItems = false
        append(items)
        while let last = self.items.last, last.isSeparatorItem {
            removeItem(last)
        }
    }

    private func divide() {
        if let last = items.last, !last.isSeparatorItem {
            addItem(.separator())
        }
    }

    func append(_ list: [PlatformItemList.Item]) {
        for entry in list {
            switch entry.systemItem {
            case .divider:
                divide()
            case .spacer:
                continue
            case .section, .controlGroup, .labelGroup:
                let children = entry.children?.items ?? []
                guard !children.isEmpty else { continue }
                divide()
                if let title = entry.text?.string, !title.isEmpty {
                    addItem(.sectionHeader(withTitle: title))
                }
                append(children)
                addItem(.separator())
            default:
                addItem(NSMenuItem(entry))
            }
        }
    }
}

extension NSMenuItem {
    convenience init(_ entry: PlatformItemList.Item) {
        self.init(title: entry.text?.string ?? "", action: nil, keyEquivalent: "")
        image = entry.resolvedImage?.menuImage
        isEnabled = entry.isEnabled
        toolTip = entry.tooltip
        switch entry.toggleState {
        case .on: state = .on
        case .mixed: state = .mixed
        default: state = .off
        }
        if let shortcut = entry.keyboardShortcut {
            keyEquivalent = String(shortcut.key.character).lowercased()
            keyEquivalentModifierMask = NSEvent.ModifierFlags(shortcut.modifiers)
        }
        if let children = entry.children {
            let menu = NSMenu(title: title)
            menu.fill(with: children.items)
            submenu = menu
        } else if let action = entry.selectionBehavior?.onSelect {
            let target = MenuAction(action)
            representedObject = target
            self.target = target
            self.action = #selector(MenuAction.activate)
        } else {
            isEnabled = false                              // (a text says something, and does nothing)
        }
    }
}

extension NSEvent.ModifierFlags {
    init(_ modifiers: EventModifiers) {
        self = []
        if modifiers.contains(.command) { insert(.command) }
        if modifiers.contains(.shift) { insert(.shift) }
        if modifiers.contains(.option) { insert(.option) }
        if modifiers.contains(.control) { insert(.control) }
        if modifiers.contains(.capsLock) { insert(.capsLock) }
        if modifiers.contains(.numericPad) { insert(.numericPad) }
    }
}

// MARK: - Reading a menu out of a view

/// Holds on to the items a view in the graph stands for; they are made when somebody asks.
final class MenuSource {
    /// Set, it hears whenever the items may have changed (they are made at once then).
    var changed: (() -> Void)?
    fileprivate var list = WeakAttribute<PlatformItemList>()
    fileprivate weak var graph: GraphHost?

    var items: [PlatformItemList.Item] {
        Update.ensure {
            graph?.flushTransactions()
            return list.wrappedValue?.items ?? []
        }
    }
}

/// Puts the menu content next to a view, unseen, into `source`.
struct MenuContent<MenuItems: View>: PrimitiveView, UnaryView {
    var source: MenuSource
    var content: MenuItems

    nonisolated static func _makeView(view: _GraphValue<Self>, inputs: _ViewInputs) -> _ViewOutputs {
        let list = Attribute(PlatformItemListGenerator(
            content: view.value[offset: { .of(&$0.content) }], inputs: inputs, inputsIncludeGeometry: true))
        let tie = Attribute(Tie(view: view.value, list: list))
        tie.flags = [.transactional, .removable]
        return _ViewOutputs()
    }

    private struct Tie: StatefulRule, RemovableAttribute {
        @Attribute var view: MenuContent
        var list: Attribute<PlatformItemList>

        typealias Value = Void

        mutating func updateValue() {
            view.source.list = WeakAttribute(list)
            view.source.graph = GraphHost.currentHost
            if let changed = view.source.changed {
                _ = list.value
                onNextMainRunLoop(do: changed)
            }
            value = ()
        }

        static func willRemove(attribute: AnyAttribute) {}
        static func didReinsert(attribute: AnyAttribute) {}
    }
}

/// Menu items of views that stand in no window: for the menu bar.
@MainActor
final class MenuSourceHost {
    private let source = MenuSource()
    private let host = NSHostingView(rootView: AnyView(EmptyView()))
    /// Called when what the views say may have changed.
    var changed: (() -> Void)? {
        get { source.changed }
        set { source.changed = newValue }
    }

    func set(_ content: AnyView, environment: EnvironmentValues) {
        host.needsNoWindow = true
        host.inheritedEnvironment = environment
        host.rootView = AnyView(MenuContent(source: source, content: content).rootEnvironment(scenePhase: .active))
        host.layout()
    }

    var items: [PlatformItemList.Item] {
        host.layout()
        return source.items
    }
}

// MARK: - Menu

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public struct Menu<Label, Content>: View where Label: View, Content: View {
    private let content: Content
    private let label: Label
    private let primaryAction: (() -> Void)?

    nonisolated private init(content: Content, label: Label, primary: (() -> Void)?) {
        self.content = content
        self.label = label
        primaryAction = primary
    }

    nonisolated public init(@ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {
        self.init(content: content(), label: label(), primary: nil)
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public init(@ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label, primaryAction: @escaping () -> Void) {
        self.init(content: content(), label: label(), primary: primaryAction)
    }

    public var body: some View {
        StaticIf(InMenu.self) {
            MenuBranch(label: label, content: content, system: .menu)
        } else: {
            ResolvedMenu(configuration: .init(primaryAction: primaryAction, content: AnyView(content)))
                .viewAlias(MenuStyleConfiguration.Label.self) { label }
                .viewAlias(MenuStyleConfiguration.Content.self) { content }
        }
    }
}

@available(*, unavailable)
extension Menu: Sendable {}

@available(OpenSwiftUI_v2_0, *)
extension Menu where Label == Text {
    /// The next one, under the name by which programs built with newer tools know it.
    @_silgen_name("$s7SwiftUI4MenuV_7contentACyAA4TextVq_GAA18LocalizedStringKeyV_q_yXEtcAFRszrlufC")
    nonisolated public static func _titled(_ titleKey: __owned LocalizedStringKey, content: () -> Content) -> Menu<Text, Content> {
        Menu(titleKey, content: content)
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content) {
        self.init(content: content(), label: Text(titleKey), primary: nil)
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content, primaryAction: @escaping () -> Void) {
        self.init(content: content(), label: Text(titleKey), primary: primaryAction)
    }

    @available(OpenSwiftUI_v3_0, *)
    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, @ViewBuilder content: () -> Content, primaryAction: @escaping () -> Void) where S: StringProtocol {
        self.init(content: content(), label: Text(title), primary: primaryAction)
    }
}

@available(OpenSwiftUI_v2_0, *)
extension Menu where Label == SwiftUI.Label<Text, Image> {
    nonisolated public init(_ titleKey: LocalizedStringKey, systemImage: String, @ViewBuilder content: () -> Content) {
        self.init(content: content(), label: SwiftUI.Label(titleKey, systemImage: systemImage), primary: nil)
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, systemImage: String, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(content: content(), label: SwiftUI.Label(title, systemImage: systemImage), primary: nil)
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, systemImage: String, @ViewBuilder content: () -> Content, primaryAction: @escaping () -> Void) {
        self.init(content: content(), label: SwiftUI.Label(titleKey, systemImage: systemImage), primary: primaryAction)
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, systemImage: String, @ViewBuilder content: () -> Content, primaryAction: @escaping () -> Void) where S: StringProtocol {
        self.init(content: content(), label: SwiftUI.Label(title, systemImage: systemImage), primary: primaryAction)
    }

    #if canImport(DeveloperToolsSupport)
    nonisolated public init(_ titleKey: LocalizedStringKey, image: ImageResource, @ViewBuilder content: () -> Content) {
        self.init(content: content(), label: SwiftUI.Label(titleKey, image: image), primary: nil)
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, image: ImageResource, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(content: content(), label: SwiftUI.Label(title, image: image), primary: nil)
    }
    #endif
}

@available(OpenSwiftUI_v2_0, *)
extension Menu where Label == MenuStyleConfiguration.Label, Content == MenuStyleConfiguration.Content {
    nonisolated public init(_ configuration: MenuStyleConfiguration) {
        self.init(content: configuration.content, label: configuration.label, primary: configuration.primaryAction)
    }
}

// MARK: Styles

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol MenuStyle {
    associatedtype Body: View

    @ViewBuilder
    func makeBody(configuration: Configuration) -> Body

    typealias Configuration = MenuStyleConfiguration
}

@available(OpenSwiftUI_v2_0, *)
public struct MenuStyleConfiguration {
    @MainActor
    @preconcurrency
    public struct Label: ViewAlias {
        public typealias Body = Never
        nonisolated init() {}
    }

    @MainActor
    @preconcurrency
    public struct Content: ViewAlias {
        public typealias Body = Never
        nonisolated init() {}
    }

    let label = Label()
    let content = Content()
    var primaryAction: (() -> Void)?
    var menu: AnyView

    init(primaryAction: (() -> Void)?, content: AnyView) {
        self.primaryAction = primaryAction
        menu = content
    }
}

@available(*, unavailable)
extension MenuStyleConfiguration: Sendable {}

@available(*, unavailable)
extension MenuStyleConfiguration.Label: Sendable {}

@available(*, unavailable)
extension MenuStyleConfiguration.Content: Sendable {}

@available(OpenSwiftUI_v2_0, *)
public struct DefaultMenuStyle: MenuStyle {
    nonisolated public init() {}
    public func makeBody(configuration: Configuration) -> some View { MenuButton(configuration: configuration, bezel: nil) }
}

@available(OpenSwiftUI_v2_0, *)
public struct ButtonMenuStyle: MenuStyle {
    nonisolated public init() {}
    public func makeBody(configuration: Configuration) -> some View { MenuButton(configuration: configuration, bezel: nil) }
}

@available(OpenSwiftUI_v2_0, *)
public struct BorderedButtonMenuStyle: MenuStyle {
    nonisolated public init() {}
    public func makeBody(configuration: Configuration) -> some View { MenuButton(configuration: configuration, bezel: true) }
}

@available(OpenSwiftUI_v2_0, *)
public struct BorderlessButtonMenuStyle: MenuStyle {
    nonisolated public init() {}
    public func makeBody(configuration: Configuration) -> some View { MenuButton(configuration: configuration, bezel: false) }
}

@available(OpenSwiftUI_v2_0, *)
extension MenuStyle where Self == DefaultMenuStyle {
    public static var automatic: DefaultMenuStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
extension MenuStyle where Self == ButtonMenuStyle {
    public static var button: ButtonMenuStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
extension MenuStyle where Self == BorderedButtonMenuStyle {
    public static var borderedButton: BorderedButtonMenuStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
extension MenuStyle where Self == BorderlessButtonMenuStyle {
    public static var borderlessButton: BorderlessButtonMenuStyle { .init() }
}

private struct ResolvedMenu: StyleableView {
    var configuration: MenuStyleConfiguration

    static let defaultStyleModifier = MenuStyleModifier(style: DefaultMenuStyle())
}

private struct MenuStyleModifier<Style>: StyleModifier where Style: MenuStyle {
    var style: Style

    nonisolated init(style: Style) { self.style = style }

    func styleBody(configuration: MenuStyleConfiguration) -> Style.Body {
        style.makeBody(configuration: configuration)
    }
}

private struct MenuIndicatorKey: EnvironmentKey {
    static let defaultValue = Visibility.automatic
}

@available(OpenSwiftUI_v3_0, *)
extension EnvironmentValues {
    public var menuIndicatorVisibility: Visibility {
        get { self[MenuIndicatorKey.self] }
        set { self[MenuIndicatorKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func menuStyle<S>(_ style: S) -> some View where S: MenuStyle {
        modifier(MenuStyleModifier(style: style))
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func menuIndicator(_ visibility: Visibility) -> some View {
        environment(\.menuIndicatorVisibility, visibility)
    }
}

/// What opens a menu: a pull-down button.
struct MenuButton: View {
    var configuration: MenuStyleConfiguration
    /// Whether it has a platter; nil: as buttons have it where it is.
    var bezel: Bool?
    @State private var place = PlaceBox()
    @State private var source = MenuSource()
    @Environment(\.menuIndicatorVisibility) private var indicator
    @Environment(\.controlSize) private var controlSize
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        let measures = ControlMeasures.of(controlSize)
        Pressable(role: nil, action: { configuration.primaryAction?() ?? open() }) { pressed in
            HStack(spacing: 4) {
                configuration.label.controlWidth()
                if indicator != .hidden {
                    MenuChevron().frame(width: 7, height: 4)
                }
            }
            .lineLimit(1)
            .font(measures.font)
            .foregroundColor(isEnabled ? .primary : .primary.opacity(0.3))
            .padding(.horizontal, bezel == false ? 0 : measures.inset - 2)
            .frame(minHeight: bezel == false ? nil : measures.height)
            .background {
                if bezel != false {
                    ControlBezel(pressed: pressed, radius: measures.radius)
                }
            }
            .opacity(bezel == false && pressed ? 0.6 : 1)
            .contentShape(Rectangle())
        }
        .background(PlaceReader(place: place))
        .background(MenuContent(source: source, content: configuration.menu))
        .controlWidth()
    }

    private func open() {
        guard let view = place.view else { return }
        let menu = NSMenu()
        menu.fill(with: source.items)
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: view.isFlipped ? view.bounds.maxY + 4 : view.bounds.minY - 4), in: view)
    }
}

/// The small arrow of pull-down buttons.
struct MenuChevron: Shape {
    nonisolated func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: rect.minX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.midX, y: rect.maxY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
        return path.strokedPath(StrokeStyle(lineWidth: 1.5, lineCap: .round, lineJoin: .round))
    }
}

// MARK: - Where a view is

/// Finds out the NSView that stands where a view does.
final class PlaceBox {
    weak var view: NSView?
}

struct PlaceReader: NSViewRepresentable {
    var place: PlaceBox

    final class Marker: NSView {
        override var isFlipped: Bool { true }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }

    func makeNSView(context: Context) -> Marker {
        let view = Marker()
        place.view = view
        return view
    }

    func updateNSView(_ view: Marker, context: Context) {
        place.view = view
    }
}

// MARK: - Context menus

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func contextMenu<MenuItems>(@ViewBuilder menuItems: () -> MenuItems) -> some View where MenuItems: View {
        modifier(ContextMenuModifier(items: menuItems()))
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func contextMenu<M, P>(@ViewBuilder menuItems: () -> M, @ViewBuilder preview: () -> P) -> some View where M: View, P: View {
        modifier(ContextMenuModifier(items: menuItems()))
    }

    @available(*, deprecated, message: "Use `contextMenu(menuItems:)` instead.")
    nonisolated public func contextMenu<MenuItems>(_ contextMenu: ContextMenu<MenuItems>?) -> some View where MenuItems: View {
        modifier(ContextMenuModifier(items: contextMenu?.items))
    }
}

@available(OpenSwiftUI_v1_0, *)
public struct ContextMenu<MenuItems> where MenuItems: View {
    let items: MenuItems

    nonisolated public init(@ViewBuilder menuItems: () -> MenuItems) {
        items = menuItems()
    }
}

@available(*, unavailable)
extension ContextMenu: Sendable {}

private struct ContextMenuModifier<MenuItems: View>: ViewModifier {
    var items: MenuItems
    @State private var source = MenuSource()

    func body(content: Content) -> some View {
        content
            .background(MenuContent(source: source, content: items))
            .overlay(ContextMenuArea(source: source))
    }
}

/// Takes right clicks (and clicks with the control key), nothing else.
private struct ContextMenuArea: NSViewRepresentable {
    var source: MenuSource

    final class Area: NSView {
        var source: MenuSource?

        override var isFlipped: Bool { true }

        override func hitTest(_ point: NSPoint) -> NSView? {
            guard let event = NSApplication.shared.currentEvent, super.hitTest(point) != nil else { return nil }
            switch event.type {
            case .rightMouseDown, .rightMouseUp: return self
            case .leftMouseDown where event.modifierFlags.contains(.control): return self
            default: return nil
            }
        }

        override func menu(for event: NSEvent) -> NSMenu? {
            guard let source else { return nil }
            let items = source.items
            guard !items.isEmpty else { return nil }
            let menu = NSMenu()
            menu.fill(with: items)
            return menu
        }

        override func mouseDown(with event: NSEvent) {
            if let menu = menu(for: event) {
                NSMenu.popUpContextMenu(menu, with: event, for: self)
            }
        }
    }

    func makeNSView(context: Context) -> Area { Area() }

    func updateNSView(_ view: Area, context: Context) {
        view.source = source
    }
}

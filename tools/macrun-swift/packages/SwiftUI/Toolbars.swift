//
//  Toolbars.swift: what programs put into the toolbar of a window; in sheets it stands at the bottom. (maclayer)
//
//  replaces: ToolbarContent.swift ToolbarModifier.swift ToolbarViewContent.swift AppKitToolbarBridge.swift
//

public import AppKit
import Foundation

// MARK: - Items

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol ToolbarContent {
    associatedtype Body: ToolbarContent

    @ToolbarContentBuilder
    var body: Body { get }

    // (Apple's way to them; maclayer asks for the body. A program's own content has a place for these, so that they must exist.)
    nonisolated static func _makeToolbar(content: _GraphValue<Self>, inputs: _ToolbarInputs) -> _ToolbarOutputs
    nonisolated static func _makeContent(content: _GraphValue<Self>, inputs: _GraphInputs, resolved: inout _ToolbarItemList)
}

@available(OpenSwiftUI_v2_0, *)
public struct _ToolbarInputs {}

@available(OpenSwiftUI_v2_0, *)
public struct _ToolbarOutputs {}

@available(OpenSwiftUI_v2_0, *)
public struct _ToolbarItemList {}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarContent {
    nonisolated public static func _makeToolbar(content: _GraphValue<Self>, inputs: _ToolbarInputs) -> _ToolbarOutputs { _ToolbarOutputs() }
    nonisolated public static func _makeContent(content: _GraphValue<Self>, inputs: _GraphInputs, resolved: inout _ToolbarItemList) {}
}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol CustomizableToolbarContent: ToolbarContent where Body: CustomizableToolbarContent {}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarContent where Body == Never {
    public var body: Never { preconditionFailure("Primitive toolbar content has no body") }
}

@available(OpenSwiftUI_v2_0, *)
extension Never: ToolbarContent, CustomizableToolbarContent {}

@available(OpenSwiftUI_v2_0, *)
public struct ToolbarItemPlacement: Hashable, Sendable {
    enum Kind: Hashable, Sendable {
        case sidebar, navigation, principal, automatic, status, secondaryAction, primaryAction
        case destructiveAction, cancellationAction, confirmationAction, search
    }

    let kind: Kind

    public static let automatic = Self(kind: .automatic)
    public static let principal = Self(kind: .principal)
    public static let navigation = Self(kind: .navigation)
    public static let primaryAction = Self(kind: .primaryAction)
    @available(OpenSwiftUI_v4_0, *)
    public static let secondaryAction = Self(kind: .secondaryAction)
    public static let status = Self(kind: .status)
    public static let confirmationAction = Self(kind: .confirmationAction)
    public static let cancellationAction = Self(kind: .cancellationAction)
    public static let destructiveAction = Self(kind: .destructiveAction)
    public static let keyboard = Self(kind: .automatic)

    @available(OpenSwiftUI_v4_0, *)
    public static func accessoryBar<ID>(id: ID) -> ToolbarItemPlacement where ID: Hashable { Self(kind: .automatic) }

    public static func == (a: ToolbarItemPlacement, b: ToolbarItemPlacement) -> Bool { a.kind == b.kind }
    public func hash(into hasher: inout Hasher) { hasher.combine(kind) }
}

@available(OpenSwiftUI_v2_0, *)
public nonisolated struct ToolbarItem<ID, Content: View> {
    let placement: ToolbarItemPlacement
    let content: Content
    public let id: ID
}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarItem where ID == () {
    public init(placement: ToolbarItemPlacement = .automatic, @ViewBuilder content: () -> Content) {
        self.placement = placement
        self.content = content()
        id = ()
    }
}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarItem: CustomizableToolbarContent where ID == String {
    public init(id: String, placement: ToolbarItemPlacement = .automatic, @ViewBuilder content: () -> Content) {
        self.placement = placement
        self.content = content()
        self.id = id
    }

    public init(id: String, placement: ToolbarItemPlacement = .automatic, showsByDefault: Bool, @ViewBuilder content: () -> Content) {
        self.init(id: id, placement: placement, content: content)
    }
}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarItem: Identifiable where ID: Hashable {}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarItem: ToolbarContent, PrimitiveToolbarContent {
    public typealias Body = Never

    @MainActor
    func elements() -> [ToolbarElement] { [ToolbarElement(placement: placement, view: AnyView(content))] }
}

@available(OpenSwiftUI_v2_0, *)
public nonisolated struct ToolbarItemGroup<Content: View> {
    let placement: ToolbarItemPlacement
    let content: Content
}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarItemGroup {
    public init(placement: ToolbarItemPlacement = .automatic, @ViewBuilder content: () -> Content) {
        self.placement = placement
        self.content = content()
    }
}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarItemGroup: ToolbarContent, PrimitiveToolbarContent {
    public typealias Body = Never

    @MainActor
    func elements() -> [ToolbarElement] { [ToolbarElement(placement: placement, view: AnyView(HStack(spacing: 4) { content }))] }
}

@available(OpenSwiftUI_v7_0, *)
public struct SpacerSizing: Equatable, Sendable {
    let isFixed: Bool
    public static var flexible: SpacerSizing { .init(isFixed: false) }
    public static var fixed: SpacerSizing { .init(isFixed: true) }
}

@available(OpenSwiftUI_v7_0, *)
public struct ToolbarSpacer: ToolbarContent, CustomizableToolbarContent, PrimitiveToolbarContent {
    public typealias Body = Never
    let placement: ToolbarItemPlacement

    nonisolated public init(_ sizing: SpacerSizing = .flexible, placement: ToolbarItemPlacement = .automatic) { self.placement = placement }

    func elements() -> [ToolbarElement] { [ToolbarElement(placement: placement, view: AnyView(Color.clear.frame(width: 8, height: 1)))] }
}

@available(OpenSwiftUI_v2_0, *)
public nonisolated struct TupleToolbarContent<T> {
    private let value: T

    public init(_ value: T) { self.value = value }
}

@available(OpenSwiftUI_v2_0, *)
extension TupleToolbarContent: ToolbarContent, PrimitiveToolbarContent {
    public typealias Body = Never

    @MainActor
    func elements() -> [ToolbarElement] {
        let tuple = Mirror(reflecting: value)
        guard tuple.displayStyle == .tuple else { return (value as? any ToolbarContent).map { toolbarElements($0) } ?? [] }
        return tuple.children.flatMap { child in (child.value as? any ToolbarContent).map { toolbarElements($0) } ?? [] }
    }
}

@available(OpenSwiftUI_v2_0, *)
@resultBuilder
public struct ToolbarContentBuilder {
    public static func buildExpression<Content>(_ content: Content) -> Content where Content: ToolbarContent { content }

    public static func buildBlock() -> some ToolbarContent { TupleToolbarContent(()) }

    public static func buildBlock<Content>(_ content: Content) -> some ToolbarContent where Content: ToolbarContent { content }

    public static func buildBlock<C0, C1>(_ c0: C0, _ c1: C1) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent {
        TupleToolbarContent((c0, c1))
    }

    public static func buildBlock<C0, C1, C2>(_ c0: C0, _ c1: C1, _ c2: C2) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent, C2: ToolbarContent {
        TupleToolbarContent((c0, c1, c2))
    }

    public static func buildBlock<C0, C1, C2, C3>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent, C2: ToolbarContent, C3: ToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3))
    }

    public static func buildBlock<C0, C1, C2, C3, C4>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent, C2: ToolbarContent, C3: ToolbarContent, C4: ToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent, C2: ToolbarContent, C3: ToolbarContent, C4: ToolbarContent, C5: ToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent, C2: ToolbarContent, C3: ToolbarContent, C4: ToolbarContent, C5: ToolbarContent, C6: ToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5, c6))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent, C2: ToolbarContent, C3: ToolbarContent, C4: ToolbarContent, C5: ToolbarContent, C6: ToolbarContent, C7: ToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5, c6, c7))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent, C2: ToolbarContent, C3: ToolbarContent, C4: ToolbarContent, C5: ToolbarContent, C6: ToolbarContent, C7: ToolbarContent, C8: ToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5, c6, c7, c8))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8, C9>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8, _ c9: C9) -> some ToolbarContent
    where C0: ToolbarContent, C1: ToolbarContent, C2: ToolbarContent, C3: ToolbarContent, C4: ToolbarContent, C5: ToolbarContent, C6: ToolbarContent, C7: ToolbarContent, C8: ToolbarContent, C9: ToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5, c6, c7, c8, c9))
    }

    @available(OpenSwiftUI_v4_0, *)
    public static func buildIf<Content>(_ content: Content?) -> Content? where Content: ToolbarContent { content }

    @available(OpenSwiftUI_v4_0, *)
    public static func buildEither<TrueContent, FalseContent>(first: TrueContent) -> _ConditionalContent<TrueContent, FalseContent>
    where TrueContent: ToolbarContent, FalseContent: ToolbarContent {
        _ConditionalContent(storage: .trueContent(first))
    }

    @available(OpenSwiftUI_v4_0, *)
    public static func buildEither<TrueContent, FalseContent>(second: FalseContent) -> _ConditionalContent<TrueContent, FalseContent>
    where TrueContent: ToolbarContent, FalseContent: ToolbarContent {
        _ConditionalContent(storage: .falseContent(second))
    }

    @available(OpenSwiftUI_v4_0, *)
    public static func buildLimitedAvailability(_ content: any ToolbarContent) -> some ToolbarContent { AnyToolbarContent(content: content) }
}

/// Content of a newer system's kind, behind `if #available`. (Frozen: programs know that it is one reference.)
@available(OpenSwiftUI_v2_0, *)
@frozen
public struct LimitedAvailabilityToolbarContent: ToolbarContent, PrimitiveToolbarContent {
    @usableFromInline
    let storage: LimitedAvailabilityToolbarContentStorage
    public typealias Body = Never

    nonisolated public init<Content>(erasing content: Content) where Content: ToolbarContent {
        storage = LimitedAvailabilityToolbarContentStorage(content)
    }

    @MainActor
    func elements() -> [ToolbarElement] { toolbarElements(storage.content) }
}

@usableFromInline
final class LimitedAvailabilityToolbarContentStorage {
    let content: any ToolbarContent
    init(_ content: any ToolbarContent) { self.content = content }
}

private struct AnyToolbarContent: ToolbarContent, PrimitiveToolbarContent {
    typealias Body = Never
    let content: any ToolbarContent

    nonisolated init(content: any ToolbarContent) { self.content = content }

    func elements() -> [ToolbarElement] { toolbarElements(content) }
}

@available(OpenSwiftUI_v4_0, *)
extension _ConditionalContent: ToolbarContent, PrimitiveToolbarContent where TrueContent: ToolbarContent, FalseContent: ToolbarContent {
    @MainActor
    func elements() -> [ToolbarElement] {
        switch storage {
        case let .trueContent(content): toolbarElements(content)
        case let .falseContent(content): toolbarElements(content)
        }
    }
}

@available(OpenSwiftUI_v2_0, *)
extension Optional: ToolbarContent, PrimitiveToolbarContent where Wrapped: ToolbarContent {
    @MainActor
    func elements() -> [ToolbarElement] { map(toolbarElements) ?? [] }
}

@available(OpenSwiftUI_v2_0, *)
extension Group: ToolbarContent, PrimitiveToolbarContent where Content: ToolbarContent {
    @MainActor
    func elements() -> [ToolbarElement] { toolbarElements(content) }
}

@available(OpenSwiftUI_v2_0, *)
extension Group where Content: ToolbarContent {
    nonisolated public init(@ToolbarContentBuilder content: () -> Content) { self = Group(_content: content()) }
}

struct ToolbarElement {
    let placement: ToolbarItemPlacement
    let view: AnyView
}

@MainActor
private protocol PrimitiveToolbarContent {
    func elements() -> [ToolbarElement]
}

@MainActor
func toolbarElements(_ content: any ToolbarContent) -> [ToolbarElement] {
    if let primitive = content as? any PrimitiveToolbarContent { return primitive.elements() }
    return toolbarElements(content.body)
}

@available(OpenSwiftUI_v7_0, *)
extension ToolbarContent {
    nonisolated public func sharedBackgroundVisibility(_ visibility: Visibility) -> some ToolbarContent { self }
    nonisolated public func matchedTransitionSource(id: some Hashable, in namespace: Namespace.ID) -> some ToolbarContent { self }
}

@available(OpenSwiftUI_v4_0, *)
extension ToolbarContent {
    nonisolated public func hidden(_ hidden: Bool = true) -> some ToolbarContent { hidden ? nil : Optional(self) }
}

// MARK: - Putting them there

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func toolbar<Content>(@ToolbarContentBuilder content: () -> Content) -> some View where Content: ToolbarContent {
        modifier(ToolbarPreferenceModifier(items: content()))
    }

    nonisolated public func toolbar<Content>(@ViewBuilder content: () -> Content) -> some View where Content: View {
        modifier(ToolbarPreferenceModifier(items: ToolbarItemGroup(placement: .automatic, content: content)))
    }

    nonisolated public func toolbar<Content>(id: String, @ToolbarContentBuilder content: () -> Content) -> some View where Content: CustomizableToolbarContent {
        modifier(ToolbarPreferenceModifier(items: content()))
    }
}

struct ToolbarPreferenceKey: HostPreferenceKey {
    struct Item {
        let element: ToolbarElement
        let environment: EnvironmentValues
    }

    static var defaultValue: [Item] { [] }

    static func reduce(value: inout [Item], nextValue: () -> [Item]) { value.append(contentsOf: nextValue()) }
}

private nonisolated struct ToolbarPreferenceModifier<Items: ToolbarContent>: ViewModifier {
    @Environment(\.self) private var environment
    let items: Items

    init(items: Items) { self.items = items }

    @MainActor
    func body(content: Content) -> some View {
        let elements = toolbarElements(items)
        let sheet = environment.isPresented
        return Group {
            if sheet {
                VStack(spacing: 0) {
                    content
                    if !elements.isEmpty { SheetBar(elements: elements) }
                }
            } else {
                content.transformPreference(ToolbarPreferenceKey.self) { said in
                    said += elements.map { ToolbarPreferenceKey.Item(element: $0, environment: environment) }
                }
            }
        }
    }
}

/// The buttons at the bottom of a sheet.
private struct SheetBar: View {
    var elements: [ToolbarElement]

    private func views(_ kinds: [ToolbarItemPlacement.Kind]) -> some View {
        let these = kinds.flatMap { kind in elements.filter { $0.placement.kind == kind } }
        return ForEach(these.indices, id: \.self) { i in
            if these[i].placement.kind == .confirmationAction {
                these[i].view.keyboardShortcut(.defaultAction)
            } else if these[i].placement.kind == .cancellationAction {
                these[i].view.keyboardShortcut(.cancelAction)
            } else {
                these[i].view
            }
        }
    }

    var body: some View {
        HStack(spacing: 8) {
            views([.navigation, .destructiveAction, .status, .automatic, .secondaryAction])
            Spacer(minLength: 20)
            views([.principal, .cancellationAction, .primaryAction, .confirmationAction])
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 14)
    }
}

// MARK: - What is said about the toolbar

@available(OpenSwiftUI_v4_0, *)
public struct ToolbarPlacement: Sendable {
    let number: Int
    public static var automatic: ToolbarPlacement { .init(number: 0) }
    public static var windowToolbar: ToolbarPlacement { .init(number: 1) }
    @available(OpenSwiftUI_v4_0, *)
    public static func accessoryBar<ID>(id: ID) -> ToolbarPlacement where ID: Hashable { .init(number: 2) }
}

@available(OpenSwiftUI_v5_0, *)
public struct ToolbarDefaultItemKind: Sendable {
    let number: Int
    public static let sidebarToggle = ToolbarDefaultItemKind(number: 0)
    public static let title = ToolbarDefaultItemKind(number: 1)
    public static let search = ToolbarDefaultItemKind(number: 2)
}

@available(OpenSwiftUI_v4_0, *)
public struct ToolbarRole: Sendable {
    let number: Int
    public static var automatic: ToolbarRole { .init(number: 0) }
    public static var editor: ToolbarRole { .init(number: 1) }
}

/// The parts of the toolbar nobody asked for, and whether they are wanted.
struct ToolbarWishes: Equatable {
    var isHidden = false
    var withoutSidebarToggle = false
    var withoutTitle = false
}

struct ToolbarWishesKey: HostPreferenceKey {
    static var defaultValue: ToolbarWishes { .init() }

    static func reduce(value: inout ToolbarWishes, nextValue: () -> ToolbarWishes) {
        let next = nextValue()
        value.isHidden = value.isHidden || next.isHidden
        value.withoutSidebarToggle = value.withoutSidebarToggle || next.withoutSidebarToggle
        value.withoutTitle = value.withoutTitle || next.withoutTitle
    }
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    nonisolated public func toolbar(_ visibility: Visibility, for bars: ToolbarPlacement...) -> some View {
        transformPreference(ToolbarWishesKey.self) { if visibility == .hidden { $0.isHidden = true } }
    }

    @available(OpenSwiftUI_v6_0, *)
    nonisolated public func toolbarVisibility(_ visibility: Visibility, for bars: ToolbarPlacement...) -> some View {
        transformPreference(ToolbarWishesKey.self) { if visibility == .hidden { $0.isHidden = true } }
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func toolbar(removing defaultItemKind: ToolbarDefaultItemKind?) -> some View {
        transformPreference(ToolbarWishesKey.self) {
            if defaultItemKind?.number == 0 { $0.withoutSidebarToggle = true }
            if defaultItemKind?.number == 1 { $0.withoutTitle = true }
        }
    }

    nonisolated public func toolbarBackground<S>(_ style: S, for bars: ToolbarPlacement...) -> some View where S: ShapeStyle { self }
    nonisolated public func toolbarBackground(_ visibility: Visibility, for bars: ToolbarPlacement...) -> some View { self }
    @available(OpenSwiftUI_v6_0, *)
    nonisolated public func toolbarBackgroundVisibility(_ visibility: Visibility, for bars: ToolbarPlacement...) -> some View { self }
    nonisolated public func toolbarColorScheme(_ colorScheme: ColorScheme?, for bars: ToolbarPlacement...) -> some View { self }
    nonisolated public func toolbarRole(_ role: ToolbarRole) -> some View { self }
    nonisolated public func toolbarTitleMenu<C>(@ViewBuilder content: () -> C) -> some View where C: View { self }
}

// MARK: - The toolbar of a window

@MainActor
final class AppKitToolbarBridge: NSObject, @preconcurrency NSToolbarDelegate {
    private weak var window: NSWindow?
    private var originalToolbar: NSToolbar?
    private var toolbar: NSToolbar?
    private var identifiers: [NSToolbarItem.Identifier] = []
    private var views: [NSToolbarItem.Identifier: (AnyView, EnvironmentValues)] = [:]
    private var nativeItems: [NSToolbarItem.Identifier: NSToolbarItem] = [:]
    private var preferredItemSizes: [NSToolbarItem.Identifier: CGSize] = [:]
    private var appliedPreferenceSeed: VersionSeed?

    private static let order: [ToolbarItemPlacement.Kind] = [
        .sidebar, .navigation, .principal, .status, .automatic, .secondaryAction, .primaryAction, .destructiveAction, .cancellationAction, .confirmationAction, .search,
    ]

    func update(_ items: [ToolbarPreferenceKey.Item], seed: VersionSeed, in window: NSWindow) {
        if self.window !== window { detach() }
        guard !items.isEmpty else { return detach() }
        if let toolbar, window.toolbar === toolbar, let appliedPreferenceSeed, appliedPreferenceSeed.matches(seed) { return }
        // Host preferences notify as a group. Only refresh these hosted roots for a
        // new toolbar publication or when the native toolbar needs to be restored.
        appliedPreferenceSeed = seed

        var new: [NSToolbarItem.Identifier] = [], counts: [ToolbarItemPlacement.Kind: Int] = [:]
        views = [:]
        var spaced = false
        for kind in Self.order {
            for item in items where item.element.placement.kind == kind {
                if !spaced, kind != .sidebar, kind != .navigation {
                    new.append(.flexibleSpace)
                    spaced = true
                }
                let name = NSToolbarItem.Identifier(rawValue: "SwiftUI.\(kind).\(counts[kind, default: 0])")
                counts[kind, default: 0] += 1
                new.append(name)
                views[name] = (AnyView(item.element.view.styleContext(.toolbar).labelStyle(.iconOnly).fixedSize()), item.environment)
            }
            if kind == .principal, counts[.principal] != nil { new.append(.flexibleSpace) }
        }

        if let toolbar, window.toolbar === toolbar, new == identifiers {
            for (identifier, item) in nativeItems { configure(item, identifier: identifier) }
            return
        }
        if let toolbar, window.toolbar === toolbar { toolbar.delegate = nil } else { originalToolbar = window.toolbar }
        nativeItems.removeAll()
        preferredItemSizes.removeAll()
        identifiers = new
        let toolbar = NSToolbar(identifier: UUID().uuidString)
        toolbar.autosavesConfiguration = false
        toolbar.allowsUserCustomization = false
        toolbar.delegate = self
        toolbar.displayMode = .iconOnly
        self.window = window
        self.toolbar = toolbar
        window.toolbar = toolbar
    }

    func detach() {
        let window = window, original = originalToolbar, toolbar = toolbar
        self.window = nil
        originalToolbar = nil
        self.toolbar = nil
        appliedPreferenceSeed = nil
        toolbar?.delegate = nil
        if let window, let toolbar, window.toolbar === toolbar { window.toolbar = original }
        identifiers.removeAll()
        views.removeAll()
        nativeItems.removeAll()
        preferredItemSizes.removeAll()
    }

    func toolbarDefaultItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] { identifiers }
    func toolbarAllowedItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] { identifiers }

    func toolbar(_ toolbar: NSToolbar, itemForItemIdentifier identifier: NSToolbarItem.Identifier, willBeInsertedIntoToolbar flag: Bool) -> NSToolbarItem? {
        guard views[identifier] != nil else { return nil }
        if let item = nativeItems[identifier] { return item }
        let item = NSToolbarItem(itemIdentifier: identifier)
        item.autovalidates = false
        configure(item, identifier: identifier)
        nativeItems[identifier] = item
        return item
    }

    private func configure(_ item: NSToolbarItem, identifier: NSToolbarItem.Identifier) {
        guard let (view, environment) = views[identifier] else { return }
        let host: NSHostingView<AnyView>
        let existing = item.view as? NSHostingView<AnyView>
        if let existing {
            host = existing
            host.rootView = view
        } else {
            host = NSHostingView(rootView: view)
            host.sceneBridgingOptions = []
            item.view = host
        }
        host.inheritedEnvironment = environment
        let size = host.idealSize()
        if existing != nil, preferredItemSizes[identifier] == size { return }
        // Native item setters relayout the attached toolbar synchronously.
        // Record the preferred size before those calls can reenter layout.
        preferredItemSizes[identifier] = size
        host.setFrameSize(size)
        item.minSize = size
        item.maxSize = size
    }
}

// (of content that can be customized: that can be customized too)
@available(OpenSwiftUI_v2_0, *)
extension TupleToolbarContent: CustomizableToolbarContent {}

@available(OpenSwiftUI_v2_0, *)
extension ToolbarContentBuilder {
    public static func buildBlock<Content>(_ content: Content) -> some CustomizableToolbarContent where Content: CustomizableToolbarContent { content }

    public static func buildBlock<C0, C1>(_ c0: C0, _ c1: C1) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1))
    }

    public static func buildBlock<C0, C1, C2>(_ c0: C0, _ c1: C1, _ c2: C2) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent, C2: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1, c2))
    }

    public static func buildBlock<C0, C1, C2, C3>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent, C2: CustomizableToolbarContent, C3: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3))
    }

    public static func buildBlock<C0, C1, C2, C3, C4>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent, C2: CustomizableToolbarContent, C3: CustomizableToolbarContent, C4: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent, C2: CustomizableToolbarContent, C3: CustomizableToolbarContent, C4: CustomizableToolbarContent, C5: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent, C2: CustomizableToolbarContent, C3: CustomizableToolbarContent, C4: CustomizableToolbarContent, C5: CustomizableToolbarContent, C6: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5, c6))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent, C2: CustomizableToolbarContent, C3: CustomizableToolbarContent, C4: CustomizableToolbarContent, C5: CustomizableToolbarContent, C6: CustomizableToolbarContent, C7: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5, c6, c7))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent, C2: CustomizableToolbarContent, C3: CustomizableToolbarContent, C4: CustomizableToolbarContent, C5: CustomizableToolbarContent, C6: CustomizableToolbarContent, C7: CustomizableToolbarContent, C8: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5, c6, c7, c8))
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8, C9>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8, _ c9: C9) -> some CustomizableToolbarContent
    where C0: CustomizableToolbarContent, C1: CustomizableToolbarContent, C2: CustomizableToolbarContent, C3: CustomizableToolbarContent, C4: CustomizableToolbarContent, C5: CustomizableToolbarContent, C6: CustomizableToolbarContent, C7: CustomizableToolbarContent, C8: CustomizableToolbarContent, C9: CustomizableToolbarContent {
        TupleToolbarContent((c0, c1, c2, c3, c4, c5, c6, c7, c8, c9))
    }
}

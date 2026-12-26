// maclayer's SwiftUI: smaller things of recent years. What only concerns how something looks or is read aloud, and cannot be
// shown here, leaves the view as it is. After Apple's public documentation. MIT.
public import CoreGraphics
public import Foundation

// MARK: - Texts, for those who hear them

@available(OpenSwiftUI_v3_0, *)
extension Text {
    public func accessibilityLabel(_ label: Text) -> Text { self }
    public func accessibilityLabel(_ labelKey: LocalizedStringKey) -> Text { self }
    @_disfavoredOverload
    public func accessibilityLabel<S>(_ label: S) -> Text where S: StringProtocol { self }
    public func accessibilityHeading(_ level: AccessibilityHeadingLevel) -> Text { self }
    public func accessibilityTextContentType(_ value: AccessibilityTextContentType) -> Text { self }
    public func speechSpellsOutCharacters(_ value: Bool = true) -> Text { self }
    public func speechAlwaysIncludesPunctuation(_ value: Bool = true) -> Text { self }
    public func speechAnnouncementsQueued(_ value: Bool = true) -> Text { self }
    public func speechAdjustedPitch(_ value: Double) -> Text { self }
}

@available(OpenSwiftUI_v3_0, *)
extension View {
    nonisolated public func accessibilityRotor<EntryModel, ID>(_ label: Text, entries: [EntryModel], entryID: KeyPath<EntryModel, ID>,
                                                               entryLabel: KeyPath<EntryModel, String>) -> some View where ID: Hashable {
        modifier(EmptyModifier())
    }
}

// MARK: - Measures

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func scenePadding(_ edges: Edge.Set = .all) -> some View { padding(edges, 20) }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func containerRelativeFrame(_ axes: Axis.Set, alignment: Alignment = .center) -> some View {
        frame(maxWidth: axes.contains(.horizontal) ? .infinity : nil, maxHeight: axes.contains(.vertical) ? .infinity : nil, alignment: alignment)
    }

    nonisolated public func labelIconToTitleSpacing(_ spacing: CGFloat) -> some View { modifier(EmptyModifier()) }
    nonisolated public func labelReservedIconWidth(_ value: CGFloat) -> some View { modifier(EmptyModifier()) }
    nonisolated public func containerCornerOffset(_ edges: Edge.Set, sizeToFit: Bool = false) -> some View { modifier(EmptyModifier()) }
}

@available(OpenSwiftUI_v6_0, *)
public struct PresentationSizingRoot {
    public func sizeThatFits(_ proposal: ProposedViewSize) -> CGSize { proposal.replacingUnspecifiedDimensions(by: CGSize(width: 400, height: 300)) }
}

@available(OpenSwiftUI_v6_0, *)
public struct PresentationSizingContext {}

@available(OpenSwiftUI_v6_0, *)
public protocol PresentationSizing {
    func proposedSize(for root: PresentationSizingRoot, context: PresentationSizingContext) -> ProposedViewSize
}

@available(OpenSwiftUI_v6_0, *)
extension PresentationSizing {
    public func fitted(horizontal: Bool, vertical: Bool) -> some PresentationSizing { self }
    public func sticky(horizontal: Bool = false, vertical: Bool = false) -> some PresentationSizing { self }
}

@available(OpenSwiftUI_v6_0, *)
public struct AutomaticPresentationSizing: PresentationSizing, Sendable {
    public init() {}
    public func proposedSize(for root: PresentationSizingRoot, context: PresentationSizingContext) -> ProposedViewSize { .unspecified }
}

@available(OpenSwiftUI_v6_0, *)
public struct FittedPresentationSizing: PresentationSizing, Sendable {
    public init() {}
    public func proposedSize(for root: PresentationSizingRoot, context: PresentationSizingContext) -> ProposedViewSize { .unspecified }
}

@available(OpenSwiftUI_v6_0, *)
public struct FormPresentationSizing: PresentationSizing, Sendable {
    public init() {}
    public func proposedSize(for root: PresentationSizingRoot, context: PresentationSizingContext) -> ProposedViewSize { .init(width: 500, height: 600) }
}

@available(OpenSwiftUI_v6_0, *)
public struct PagePresentationSizing: PresentationSizing, Sendable {
    public init() {}
    public func proposedSize(for root: PresentationSizingRoot, context: PresentationSizingContext) -> ProposedViewSize { .init(width: 700, height: 800) }
}

@available(OpenSwiftUI_v6_0, *)
extension PresentationSizing where Self == AutomaticPresentationSizing { public static var automatic: AutomaticPresentationSizing { .init() } }

@available(OpenSwiftUI_v6_0, *)
extension PresentationSizing where Self == FittedPresentationSizing { public static var fitted: FittedPresentationSizing { .init() } }

@available(OpenSwiftUI_v6_0, *)
extension PresentationSizing where Self == FormPresentationSizing { public static var form: FormPresentationSizing { .init() } }

@available(OpenSwiftUI_v6_0, *)
extension PresentationSizing where Self == PagePresentationSizing { public static var page: PagePresentationSizing { .init() } }

@available(OpenSwiftUI_v3_0, *)
extension View {
    /// (Sheets are as large as what is in them.)
    @available(OpenSwiftUI_v6_0, *)
    nonisolated public func presentationSizing<Sizing>(_ sizing: Sizing) -> some View where Sizing: PresentationSizing { modifier(EmptyModifier()) }

    nonisolated public func interactiveDismissDisabled(_ isDisabled: Bool = true) -> some View { modifier(EmptyModifier()) }
}

// MARK: - Menus

@available(OpenSwiftUI_v4_0, *)
public struct MenuOrder: Equatable, Hashable, Sendable {
    let number: Int
    public static let automatic = MenuOrder(number: 0)
    public static let priority = MenuOrder(number: 1)
    public static let fixed = MenuOrder(number: 2)
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    nonisolated public func menuOrder(_ order: MenuOrder) -> some View { modifier(EmptyModifier()) }

    /// (Only what the menu shows without the keys is there.)
    nonisolated public func modifierKeyAlternate<V>(_ modifiers: EventModifiers, @ViewBuilder _ alternate: () -> V) -> some View where V: View {
        modifier(EmptyModifier())
    }
}

// MARK: - Edges of what scrolls, symbols in colour

@available(OpenSwiftUI_v1_0, *)
public struct ScrollEdgeEffectStyle: Hashable, Sendable {
    let number: Int
    public static var automatic: ScrollEdgeEffectStyle { .init(number: 0) }
    public static var hard: ScrollEdgeEffectStyle { .init(number: 1) }
    public static var soft: ScrollEdgeEffectStyle { .init(number: 2) }
}

@available(OpenSwiftUI_v1_0, *)
public struct SymbolColorRenderingMode: Hashable, Sendable {
    let number: Int
    public static let flat = SymbolColorRenderingMode(number: 0)
    public static let gradient = SymbolColorRenderingMode(number: 1)
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func scrollEdgeEffectStyle(_ style: ScrollEdgeEffectStyle?, for edges: Edge.Set) -> some View { modifier(EmptyModifier()) }
    nonisolated public func symbolColorRenderingMode(_ mode: SymbolColorRenderingMode?) -> some View { environment(\.symbolColorRenderingMode, mode) }
}

private struct SymbolColorRenderingModeKey: EnvironmentKey { static let defaultValue: SymbolColorRenderingMode? = nil }
private struct BadgeProminenceKey: EnvironmentKey { static let defaultValue = BadgeProminence.standard }

@available(OpenSwiftUI_v1_0, *)
extension EnvironmentValues {
    public var symbolColorRenderingMode: SymbolColorRenderingMode? {
        get { self[SymbolColorRenderingModeKey.self] }
        set { self[SymbolColorRenderingModeKey.self] = newValue }
    }

    @available(OpenSwiftUI_v5_0, *)
    public var badgeProminence: BadgeProminence {
        get { self[BadgeProminenceKey.self] }
        set { self[BadgeProminenceKey.self] = newValue }
    }

    /// The front window's.
    public var undoManager: UndoManager? { MainActor.assumeIsolated { NSApplication.shared.keyWindow?.undoManager() } }

    @available(OpenSwiftUI_v2_0, *)
    public var resetFocus: ResetFocusAction { ResetFocusAction() }
}

@available(OpenSwiftUI_v2_0, *)
public struct ResetFocusAction {
    public func callAsFunction(in namespace: Namespace.ID) {
        MainActor.assumeIsolated {
            guard let window = NSApplication.shared.keyWindow else { return }
            window.makeFirstResponder(window.initialFirstResponder)
        }
    }
}

// MARK: - Alerts with an error

@available(OpenSwiftUI_v3_0, *)
extension View {
    nonisolated public func alert<E, A, M>(isPresented: Binding<Bool>, error: E?, @ViewBuilder actions: (E) -> A, @ViewBuilder message: (E) -> M) -> some View
    where E: LocalizedError, A: View, M: View {
        alert(Text(error?.errorDescription ?? ""), isPresented: isPresented, presenting: error, actions: actions, message: message)
    }
}

// MARK: - Names that are looked up later (LocalizedStringResource)

@available(OpenSwiftUI_v4_0, *)
extension LabeledContent where Label == Text, Content: View {
    @_disfavoredOverload nonisolated public init(_ titleResource: LocalizedStringResource, @ViewBuilder content: () -> Content) { self.init(content: content) { Text(titleResource) } }
}

@available(OpenSwiftUI_v4_0, *)
extension LabeledContent where Label == Text, Content == Text {
    @_disfavoredOverload nonisolated public init<S>(_ titleResource: LocalizedStringResource, value: S) where S: StringProtocol {
        self.init { Text(value) } label: { Text(titleResource) }
    }

    @_disfavoredOverload nonisolated public init<F>(_ titleResource: LocalizedStringResource, value: F.FormatInput, format: F)
    where F: FormatStyle, F.FormatInput: Equatable, F.FormatOutput == String {
        self.init { Text(value, format: format) } label: { Text(titleResource) }
    }
}

@available(OpenSwiftUI_v4_0, *)
extension TextField where Label == Text {
    @_disfavoredOverload public init(_ titleResource: LocalizedStringResource, text: Binding<String>) { self.init(text: text) { Text(titleResource) } }
}

// MARK: - Buttons by their role

@available(OpenSwiftUI_v3_0, *)
extension ButtonRole {
    public static var close: ButtonRole { .cancel }
    public static var confirm: ButtonRole { .init(rawValue: 8) }
}

@available(OpenSwiftUI_v1_0, *)
public struct DefaultButtonLabel: View {
    let role: ButtonRole?
    public var body: some View {
        Text(role == .cancel ? "Cancel" : role == .destructive ? "Delete" : "OK")
    }
}

@available(OpenSwiftUI_v3_0, *)
extension Button where Label == DefaultButtonLabel {
    @preconcurrency
    nonisolated public init(role: ButtonRole, action: @escaping @MainActor () -> Void) {
        self.init(role: role, action: action) { DefaultButtonLabel(role: role) }
    }
}

// MARK: - Widgets (WidgetKit has the rest; nothing shows them here)

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol WidgetConfiguration {
    associatedtype Body: WidgetConfiguration
    var body: Body { get }
}

@available(OpenSwiftUI_v2_0, *)
extension Never: WidgetConfiguration {}

@available(OpenSwiftUI_v2_0, *)
extension WidgetConfiguration where Body == Never {
    public var body: Never { preconditionFailure("This configuration has no body") }
}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol Widget {
    associatedtype Body: WidgetConfiguration
    init()
    var body: Body { get }
}

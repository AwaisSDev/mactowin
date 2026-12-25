//
//  Sections.swift: sections, which can be folded, and what rows say about themselves. (maclayer)
//
//  replaces: Section.swift ListRowConfiguration.swift
//

public import AppKit
public import OpenCoreGraphicsShims
public import UniformTypeIdentifiers
public import Foundation
import OpenAttributeGraphShims

// MARK: - Section

@available(OpenSwiftUI_v1_0, *)
public struct Section<Parent, Content, Footer> {
    public typealias Body = Never

    private var header: Parent
    private var content: Content
    private var footer: Footer
    private var isExpanded: Binding<Bool>?

    private init(header: Parent, content: Content, footer: Footer, isExpanded: Binding<Bool>? = nil) {
        self.header = header
        self.content = content
        self.footer = footer
        self.isExpanded = isExpanded
    }

    public static func create(isExpanded: Binding<Bool>?, content: Content, header: Parent, footer: Footer) -> Section<Parent, Content, Footer> {
        Section(header: header, content: content, footer: footer, isExpanded: isExpanded)
    }
}

@available(*, unavailable)
extension Section: Sendable {}

/// The header of a section that can be folded says how.
struct SectionExpansionTraitKey: _ViewTraitKey {
    static var defaultValue: Binding<Bool>? { nil }
}

@available(OpenSwiftUI_v1_0, *)
extension Section: View, MultiView, PrimitiveView where Parent: View, Content: View, Footer: View {
    nonisolated public init(header: Parent, footer: Footer, @ViewBuilder content: () -> Content) {
        self.init(header: header, content: content(), footer: footer)
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public init(@ViewBuilder content: () -> Content, @ViewBuilder header: () -> Parent, @ViewBuilder footer: () -> Footer) {
        self.init(header: header(), content: content(), footer: footer())
    }

    nonisolated public static func _makeViewList(view: _GraphValue<Self>, inputs: _ViewListInputs) -> _ViewListOutputs {
        _ViewListOutputs.groupViewList(parent: _GraphValue(Attribute(Head(section: view.value))), footer: view[\.footer].value, inputs: inputs) { _, inputs in
            Content.makeDebuggableViewList(view: view[\.content], inputs: inputs)
        }
    }

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public static func _viewListCount(inputs: _ViewListCountInputs) -> Int? {
        _ViewListOutputs.groupViewListCount(inputs: inputs, contentType: Content.self, headerType: Parent.self, footerType: Footer.self)
    }

    private struct Head: Rule {
        @Attribute var section: Section

        var value: ModifiedContent<Parent, _TraitWritingModifier<SectionExpansionTraitKey>> {
            ModifiedContent(content: section.header, modifier: _TraitWritingModifier(value: section.isExpanded))
        }
    }
}

@available(OpenSwiftUI_v1_0, *)
extension Section where Parent: View, Content: View, Footer == EmptyView {
    nonisolated public init(header: Parent, @ViewBuilder content: () -> Content) {
        self.init(header: header, content: content(), footer: EmptyView())
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public init(@ViewBuilder content: () -> Content, @ViewBuilder header: () -> Parent) {
        self.init(header: header(), content: content(), footer: EmptyView())
    }

    @available(OpenSwiftUI_v5_0, *)
    @_alwaysEmitIntoClient
    nonisolated public init(isExpanded: Binding<Bool>, @ViewBuilder content: () -> Content, @ViewBuilder header: () -> Parent) {
        self = Self.create(isExpanded: isExpanded, content: content(), header: header(), footer: EmptyView())
    }
}

@available(OpenSwiftUI_v1_0, *)
extension Section where Parent == EmptyView, Content: View, Footer: View {
    nonisolated public init(footer: Footer, @ViewBuilder content: () -> Content) {
        self.init(header: EmptyView(), content: content(), footer: footer)
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public init(@ViewBuilder content: () -> Content, @ViewBuilder footer: () -> Footer) {
        self.init(header: EmptyView(), content: content(), footer: footer())
    }
}

@available(OpenSwiftUI_v3_0, *)
extension Section where Parent == EmptyView, Content: View, Footer == EmptyView {
    nonisolated public init(@ViewBuilder content: () -> Content) {
        self.init(header: EmptyView(), content: content(), footer: EmptyView())
    }
}

@available(OpenSwiftUI_v3_0, *)
extension Section where Parent == Text, Content: View, Footer == EmptyView {
    nonisolated public init(_ title: LocalizedStringKey, @ViewBuilder content: () -> Content) {
        self.init(header: Text(title), content: content(), footer: EmptyView())
    }

    @_disfavoredOverload
    nonisolated public init<S: StringProtocol>(_ title: S, @ViewBuilder content: () -> Content) {
        self.init(header: Text(title), content: content(), footer: EmptyView())
    }

    @available(OpenSwiftUI_v5_0, *)
    @_alwaysEmitIntoClient
    nonisolated public init(_ title: LocalizedStringKey, isExpanded: Binding<Bool>, @ViewBuilder content: () -> Content) {
        self = Self.create(isExpanded: isExpanded, content: content(), header: Text(title), footer: EmptyView())
    }

    @available(OpenSwiftUI_v5_0, *)
    @_alwaysEmitIntoClient
    @_disfavoredOverload
    nonisolated public init<S: StringProtocol>(_ title: S, isExpanded: Binding<Bool>, @ViewBuilder content: () -> Content) {
        self = Self.create(isExpanded: isExpanded, content: content(), header: Text(title), footer: EmptyView())
    }
}

// MARK: - What rows say

@available(OpenSwiftUI_v1_0, *)
@usableFromInline
struct ListRowInsetsTraitKey: _ViewTraitKey {
    @usableFromInline
    static var defaultValue: EdgeInsets? { nil }
}

@available(OpenSwiftUI_v1_0, *)
@usableFromInline
struct ListRowBackgroundTraitKey: _ViewTraitKey {
    @usableFromInline
    static var defaultValue: AnyView? { nil }
}

struct ListRowSeparatorTraitKey: _ViewTraitKey {
    struct Separator {
        var top = Visibility.automatic, bottom = Visibility.automatic
        var color: Color?
    }

    static var defaultValue: Separator { .init() }
}

struct BadgeTraitKey: _ViewTraitKey {
    static var defaultValue: Text? { nil }
}

/// What a click on a row does beside selecting it (links in lists).
struct ListRowActionTraitKey: _ViewTraitKey {
    static var defaultValue: (() -> Void)? { nil }
}

@available(OpenSwiftUI_v1_0, *)
@usableFromInline
struct OnDeleteTraitKey: _ViewTraitKey {
    @usableFromInline
    static var defaultValue: ((IndexSet) -> Void)? { nil }
}

@available(OpenSwiftUI_v1_0, *)
@usableFromInline
struct OnMoveTraitKey: _ViewTraitKey {
    @usableFromInline
    static var defaultValue: ((IndexSet, Int) -> Void)? { nil }
}

@available(OpenSwiftUI_v1_0, *)
@usableFromInline
struct IsDeleteDisabledTraitKey: _ViewTraitKey {
    @usableFromInline
    static var defaultValue: Bool { false }
}

@available(OpenSwiftUI_v1_0, *)
@usableFromInline
struct IsMoveDisabledTraitKey: _ViewTraitKey {
    @usableFromInline
    static var defaultValue: Bool { false }
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    @inlinable
    nonisolated public func listRowInsets(_ insets: EdgeInsets?) -> some View {
        modifier(_TraitWritingModifier<ListRowInsetsTraitKey>(value: insets))
    }

    @inlinable
    nonisolated public func listRowBackground<V>(_ view: V?) -> some View where V: View {
        modifier(_TraitWritingModifier<ListRowBackgroundTraitKey>(value: view.map { AnyView($0) }))
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func listRowSeparator(_ visibility: Visibility, edges: VerticalEdge.Set = .all) -> some View {
        modifier(TraitTransformerModifier<ListRowSeparatorTraitKey> {
            if edges.contains(.top) { $0.top = visibility }
            if edges.contains(.bottom) { $0.bottom = visibility }
        })
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func listRowSeparatorTint(_ color: Color?, edges: VerticalEdge.Set = .all) -> some View {
        modifier(TraitTransformerModifier<ListRowSeparatorTraitKey> { $0.color = color })
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func listSectionSeparator(_ visibility: Visibility, edges: VerticalEdge.Set = .all) -> some View { self }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func listSectionSeparatorTint(_ color: Color?, edges: VerticalEdge.Set = .all) -> some View { self }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func listRowHoverEffectDisabled(_ disabled: Bool = true) -> some View { self }

    @inlinable
    nonisolated public func deleteDisabled(_ isDisabled: Bool) -> some View {
        modifier(_TraitWritingModifier<IsDeleteDisabledTraitKey>(value: isDisabled))
    }

    @inlinable
    nonisolated public func moveDisabled(_ isDisabled: Bool) -> some View {
        modifier(_TraitWritingModifier<IsMoveDisabledTraitKey>(value: isDisabled))
    }

    /// (With a trackpad on macOS; here what they offer is in the program's menus or nowhere.)
    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func swipeActions<T>(edge: HorizontalEdge = .trailing, allowsFullSwipe: Bool = true, @ViewBuilder content: () -> T) -> some View where T: View {
        self
    }
}

@available(OpenSwiftUI_v3_0, *)
extension View {
    nonisolated public func badge(_ count: Int) -> some View {
        modifier(_TraitWritingModifier<BadgeTraitKey>(value: count == 0 ? nil : Text(verbatim: String(count))))
    }

    nonisolated public func badge(_ label: Text?) -> some View {
        modifier(_TraitWritingModifier<BadgeTraitKey>(value: label))
    }

    nonisolated public func badge(_ key: LocalizedStringKey?) -> some View {
        badge(key.map { Text($0) })
    }

    @_disfavoredOverload
    nonisolated public func badge<S>(_ label: S?) -> some View where S: StringProtocol {
        badge(label.map { Text($0) })
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func badgeProminence(_ prominence: BadgeProminence) -> some View { self }
}

@available(OpenSwiftUI_v5_0, *)
public struct BadgeProminence: Hashable, Sendable {
    let number: Int
    public static let decreased = BadgeProminence(number: 0)
    public static let standard = BadgeProminence(number: 1)
    public static let increased = BadgeProminence(number: 2)

    public static func == (a: BadgeProminence, b: BadgeProminence) -> Bool { a.number == b.number }
    public func hash(into hasher: inout Hasher) { hasher.combine(number) }
}

@available(OpenSwiftUI_v1_0, *)
extension DynamicViewContent {
    @inlinable
    nonisolated public func onDelete(perform action: ((IndexSet) -> Void)?) -> some DynamicViewContent {
        modifier(_TraitWritingModifier<OnDeleteTraitKey>(value: action))
    }

    @inlinable
    nonisolated public func onMove(perform action: ((IndexSet, Int) -> Void)?) -> some DynamicViewContent {
        modifier(_TraitWritingModifier<OnMoveTraitKey>(value: action))
    }

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public func onInsert(of supportedContentTypes: [UTType], perform action: @escaping (Int, [NSItemProvider]) -> Void) -> some DynamicViewContent {
        modifier(EmptyModifier())
    }
}

// MARK: - What is said for a whole list

private struct MinimumListRowHeightKey: EnvironmentKey {
    static var defaultValue: CGFloat { 24 }
}

private struct MinimumListHeaderHeightKey: EnvironmentKey {
    static var defaultValue: CGFloat? { nil }
}

@available(OpenSwiftUI_v5_0, *)
public struct AlternatingRowBackgroundBehavior: Sendable {
    fileprivate let alternates: Bool?

    public static let automatic = Self(alternates: nil)
    public static let enabled = Self(alternates: true)
    public static let disabled = Self(alternates: false)
}

private struct AlternatingListRowsKey: EnvironmentKey {
    static var defaultValue: Bool? { nil }
}

extension EnvironmentValues {
    @available(OpenSwiftUI_v1_0, *)
    public var defaultMinListRowHeight: CGFloat {
        get { self[MinimumListRowHeightKey.self] }
        set { self[MinimumListRowHeightKey.self] = newValue }
    }

    @available(OpenSwiftUI_v1_0, *)
    public var defaultMinListHeaderHeight: CGFloat? {
        get { self[MinimumListHeaderHeightKey.self] }
        set { self[MinimumListHeaderHeightKey.self] = newValue }
    }

    var listAlternatesRows: Bool? {
        get { self[AlternatingListRowsKey.self] }
        set { self[AlternatingListRowsKey.self] = newValue }
    }
}

extension View {
    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func alternatingRowBackgrounds(_ behavior: AlternatingRowBackgroundBehavior = .enabled) -> some View {
        environment(\.listAlternatesRows, behavior.alternates)
    }
}

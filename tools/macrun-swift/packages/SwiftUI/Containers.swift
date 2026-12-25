//
//  Containers.swift: tabs, boxes with a title, what stands where nothing is, and the columns of a form. (mactowin)
//

public import AppKit
public import OpenCoreGraphicsShims
import Foundation

// MARK: - Forms: labels end where controls begin

private struct FormColumn: AlignmentID {
    static func defaultValue(in context: ViewDimensions) -> CGFloat { context[.leading] }
}

extension HorizontalAlignment {
    fileprivate static let formColumn = HorizontalAlignment(FormColumn.self)
}

struct FormColumns<Content: View>: View {
    var content: Content

    var body: some View {
        _VariadicView.Tree(_LayoutRoot(FormColumnsLayout())) { content.styleContext(ColumnsFormStyleContext()) }
    }
}

/// Rows whose labels end at one line, where their controls begin; rows without a label begin there.
private struct FormColumnsLayout: Layout {
    private let spacing: CGFloat = 10

    private func labels(_ subviews: Subviews) -> [CGFloat] { subviews.map { max(0, $0.dimensions(in: .unspecified)[HorizontalAlignment.formColumn]) } }

    private func offer(_ width: CGFloat?, _ label: CGFloat, _ column: CGFloat) -> ProposedViewSize {
        ProposedViewSize(width: width.map { $0.isFinite ? max(0, $0 - column + label) : $0 }, height: nil)
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let labels = labels(subviews), column = labels.max() ?? 0
        var size = CGSize(width: 0, height: spacing * CGFloat(max(0, subviews.count - 1)))
        for (view, label) in zip(subviews, labels) {
            let row = view.sizeThatFits(offer(proposal.width, label, column))
            size.width = max(size.width, column - label + row.width)
            size.height += row.height
        }
        return size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let labels = labels(subviews), column = labels.max() ?? 0
        var y = bounds.minY
        for (view, label) in zip(subviews, labels) {
            let offered = offer(bounds.width, label, column)
            view.place(at: CGPoint(x: bounds.minX + column - label, y: y), anchor: .topLeading, proposal: offered)
            y += view.sizeThatFits(offered).height + spacing
        }
    }
}

/// Outside of forms the label stands right before what it is for.
struct HStackLabeledContentStyle: LabeledContentStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            configuration.label.layoutPriority(1)
            configuration.content
        }
    }
}

struct ColumnarLabeledContentStyle: LabeledContentStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            configuration.label.layoutPriority(1)
            configuration.content.alignmentGuide(.formColumn) { $0[.leading] }
        }
    }
}

// MARK: - What can be unfolded

struct DisclosureGroupControl<Label: View, Content: View>: View {
    @Binding var isExpanded: Bool
    let label: Label
    let content: Content

    init(isExpanded: Binding<Bool>, label: Label, content: Content) {
        _isExpanded = isExpanded
        self.label = label
        self.content = content
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Pressable(role: nil, action: { withAnimation(.easeInOut(duration: 0.15)) { isExpanded.toggle() } }) { _ in
                HStack(spacing: 4) {
                    Image(systemName: isExpanded ? "chevron.down" : "chevron.right")
                        .font(.system(size: 10, weight: .semibold)).foregroundColor(.secondary).frame(width: 12)
                    label
                }
                .contentShape(Rectangle())
            }
            if isExpanded { content.padding(.leading, 16) }
        }
    }
}

// MARK: - GroupBox

@available(OpenSwiftUI_v1_0, *)
public struct GroupBox<Label, Content>: View where Label: View, Content: View {
    private let label: Label
    private let content: Content

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public init(@ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {
        self.label = label()
        self.content = content()
    }

    nonisolated public init(label: Label, @ViewBuilder content: () -> Content) {
        self.label = label
        self.content = content()
    }

    public var body: some View {
        ResolvedGroupBox()
            .viewAlias(GroupBoxStyleConfiguration.Label.self) { label }
            .viewAlias(GroupBoxStyleConfiguration.Content.self) { content }
    }
}

@available(*, unavailable)
extension GroupBox: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension GroupBox where Label == EmptyView {
    nonisolated public init(@ViewBuilder content: () -> Content) { self.init(label: EmptyView(), content: content) }
}

@available(OpenSwiftUI_v2_0, *)
extension GroupBox where Label == Text {
    nonisolated public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content) { self.init(label: Text(titleKey), content: content) }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, @ViewBuilder content: () -> Content) where S: StringProtocol { self.init(label: Text(title), content: content) }
}

@available(OpenSwiftUI_v2_0, *)
extension GroupBox where Label == GroupBoxStyleConfiguration.Label, Content == GroupBoxStyleConfiguration.Content {
    nonisolated public init(_ configuration: GroupBoxStyleConfiguration) { self.init(label: configuration.label) { configuration.content } }
}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol GroupBoxStyle {
    associatedtype Body: View

    @ViewBuilder
    func makeBody(configuration: Self.Configuration) -> Self.Body

    typealias Configuration = GroupBoxStyleConfiguration
}

@available(OpenSwiftUI_v2_0, *)
public struct GroupBoxStyleConfiguration {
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

    public let label = GroupBoxStyleConfiguration.Label()
    public let content = GroupBoxStyleConfiguration.Content()
}

private struct ResolvedGroupBox: StyleableView {
    var configuration = GroupBoxStyleConfiguration()
    static let defaultStyleModifier = GroupBoxStyleModifier(style: DefaultGroupBoxStyle())
}

private struct GroupBoxStyleModifier<Style>: StyleModifier where Style: GroupBoxStyle {
    var style: Style

    nonisolated init(style: Style) { self.style = style }

    func styleBody(configuration: GroupBoxStyleConfiguration) -> Style.Body { style.makeBody(configuration: configuration) }
}

@available(OpenSwiftUI_v2_0, *)
public struct DefaultGroupBoxStyle: GroupBoxStyle {
    nonisolated public init() {}

    public func makeBody(configuration: DefaultGroupBoxStyle.Configuration) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            configuration.label.font(.system(size: 11, weight: .semibold)).padding(.leading, 6)
            configuration.content
                .padding(8)
                .background {
                    ZStack {
                        RoundedRectangle(cornerRadius: 6).fill(Color.primary.opacity(0.04))
                        RoundedRectangle(cornerRadius: 6).strokeBorder(Color.primary.opacity(0.1), lineWidth: 1)
                    }
                }
        }
    }
}

@available(OpenSwiftUI_v2_0, *)
extension GroupBoxStyle where Self == DefaultGroupBoxStyle {
    public static var automatic: DefaultGroupBoxStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func groupBoxStyle<S>(_ style: S) -> some View where S: GroupBoxStyle { modifier(GroupBoxStyleModifier(style: style)) }
}

// MARK: - ContentUnavailableView

@available(OpenSwiftUI_v5_0, *)
public struct ContentUnavailableView<Label, Description, Actions>: View where Label: View, Description: View, Actions: View {
    private let label: Label
    private let description: Description
    private let actions: Actions

    nonisolated public init(@ViewBuilder label: () -> Label, @ViewBuilder description: () -> Description = { EmptyView() },
                            @ViewBuilder actions: () -> Actions = { EmptyView() }) {
        self.label = label()
        self.description = description()
        self.actions = actions()
    }

    public var body: some View {
        VStack(spacing: 8) {
            label.labelStyle(UnavailableLabelStyle())
            description.font(.system(size: 13)).foregroundColor(.secondary).multilineTextAlignment(.center)
            VStack(spacing: 8) { actions }.padding(.top, 6)
        }
        .padding()
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

@available(*, unavailable)
extension ContentUnavailableView: Sendable {}

private struct UnavailableLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        VStack(spacing: 10) {
            configuration.icon.font(.system(size: 40)).foregroundColor(.secondary)
            configuration.title.font(.system(size: 17, weight: .bold))
        }
    }
}

@available(OpenSwiftUI_v5_0, *)
extension ContentUnavailableView where Label == SwiftUI.Label<Text, Image>, Description == Text?, Actions == EmptyView {
    nonisolated public init(_ title: LocalizedStringKey, image name: String, description: Text? = nil) {
        self.init { SwiftUI.Label(title, image: name) } description: { description }
    }

    nonisolated public init(_ title: LocalizedStringKey, systemImage name: String, description: Text? = nil) {
        self.init { SwiftUI.Label(title, systemImage: name) } description: { description }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, image name: String, description: Text? = nil) where S: StringProtocol {
        self.init { SwiftUI.Label(title, image: name) } description: { description }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, systemImage name: String, description: Text? = nil) where S: StringProtocol {
        self.init { SwiftUI.Label(title, systemImage: name) } description: { description }
    }
}

@available(OpenSwiftUI_v5_0, *)
public struct SearchUnavailableContent {
    public struct Label: View {
        let text: String?

        public var body: some View {
            SwiftUI.Label(text.map { "No Results for “\($0)”" } ?? "No Results", systemImage: "magnifyingglass")
        }
    }

    public struct Description: View {
        public var body: some View { Text(verbatim: "Check the spelling or try a new search.") }
    }

    public struct Actions: View {
        public var body: some View { EmptyView() }
    }
}

@available(OpenSwiftUI_v5_0, *)
extension ContentUnavailableView where Label == SearchUnavailableContent.Label, Description == SearchUnavailableContent.Description, Actions == SearchUnavailableContent.Actions {
    public static var search: ContentUnavailableView<Label, Description, Actions> {
        .init { SearchUnavailableContent.Label(text: nil) } description: { SearchUnavailableContent.Description() } actions: { SearchUnavailableContent.Actions() }
    }

    public static func search(text: String) -> ContentUnavailableView<Label, Description, Actions> {
        .init { SearchUnavailableContent.Label(text: text) } description: { SearchUnavailableContent.Description() } actions: { SearchUnavailableContent.Actions() }
    }
}

// MARK: - TabView

/// The label of a tab, said by the view it shows.
struct TabItemTraitKey: _ViewTraitKey {
    static var defaultValue: AnyView? { nil }
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func tabItem<V>(@ViewBuilder _ label: () -> V) -> some View where V: View {
        modifier(_TraitWritingModifier<TabItemTraitKey>(value: AnyView(label())))
    }
}

@available(OpenSwiftUI_v1_0, *)
public struct TabView<SelectionValue, Content>: View where SelectionValue: Hashable, Content: View {
    private let selection: Binding<SelectionValue>?
    private let content: Content

    nonisolated public init(selection: Binding<SelectionValue>?, @ViewBuilder content: () -> Content) {
        self.selection = selection
        self.content = content()
    }

    public var body: some View { _VariadicView.Tree(TabRoot(selection: selection)) { content } }
}

@available(*, unavailable)
extension TabView: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension TabView where SelectionValue == Int {
    nonisolated public init(@ViewBuilder content: () -> Content) { self.init(selection: nil, content: content) }
}

private struct TabRoot<Selection: Hashable>: _VariadicView.UnaryViewRoot {
    static var _viewListOptions: Int { _ViewListInputs.Options.requiresNonEmptyGroupParent.rawValue }

    var selection: Binding<Selection>?

    func body(children: _VariadicView.Children) -> some View { TabPages(selection: selection, children: children) }
}

private struct IsSettingsKey: EnvironmentKey {
    static var defaultValue: Bool { false }
}

private struct TabStyleKey: EnvironmentKey {
    static var defaultValue: any TabViewStyle { DefaultTabViewStyle() }
}

extension EnvironmentValues {
    /// Whether a view is the content of the settings window.
    var isSettings: Bool {
        get { self[IsSettingsKey.self] }
        set { self[IsSettingsKey.self] = newValue }
    }

    fileprivate var tabStyle: any TabViewStyle {
        get { self[TabStyleKey.self] }
        set { self[TabStyleKey.self] = newValue }
    }
}

private struct TabPages<Selection: Hashable>: View {
    typealias Child = _VariadicView.Children.Element

    var selection: Binding<Selection>?
    var children: _VariadicView.Children
    @State private var own: AnyHashable?
    @State private var seen = Seen()
    @Environment(\.isSettings) private var isSettings
    @Environment(\.tabStyle) private var style

    final class Seen { var ids: Set<AnyHashable> = [] }

    nonisolated init(selection: Binding<Selection>?, children: _VariadicView.Children) {
        self.selection = selection
        self.children = children
    }

    private func value(_ child: Child) -> Selection? {
        if case let .tagged(tag) = child[TagValueTraitKey<Selection>.self] { return tag }
        return child.id(as: Selection.self)
    }

    var body: some View {
        let pages = children.filter { !$0[IsEmptyViewTraitKey.self] && !$0[IsSectionHeaderTraitKey.self] && !$0[IsSectionFooterTraitKey.self] }
        let current = selection.flatMap { wanted in pages.first { value($0) == wanted.wrappedValue } }
            ?? pages.first { $0.id == own } ?? pages.first
        if let current { seen.ids.insert(current.id) }
        let bars = !(style is PageTabViewStyle)
        return VStack(spacing: 0) {
            if bars {
                if style is SidebarAdaptableTabViewStyle {
                    EmptyView()
                } else if isSettings {
                    SettingsTabs(pages: pages, current: current?.id, choose: choose)
                } else {
                    PageTabs(pages: pages, current: current?.id, choose: choose).zIndex(1)
                }
            }
            if style is SidebarAdaptableTabViewStyle {
                SidebarWindow(visibility: nil, sidebar: AnyView(SidebarTabs(pages: pages, current: current?.id, choose: choose)), content: nil, detail: AnyView(shown(pages, current)))
            } else if bars, !isSettings {
                shown(pages, current)
                    .padding(.top, 12)
                    .background {
                        ZStack {
                            RoundedRectangle(cornerRadius: 6).fill(Color.primary.opacity(0.03))
                            RoundedRectangle(cornerRadius: 6).strokeBorder(Color.primary.opacity(0.12), lineWidth: 1)
                        }
                    }
                    .padding(.top, -11)
            } else {
                shown(pages, current)
            }
        }
    }

    private func choose(_ child: Child) {
        own = child.id
        if let value = value(child) { selection?.wrappedValue = value }
    }

    /// The page chosen; those shown before keep what they are at.
    private func shown(_ pages: [Child], _ current: Child?) -> some View {
        _VariadicView.Tree(_LayoutRoot(TopPageLayout())) {
            ForEach(pages.filter { seen.ids.contains($0.id) }) { page in
                let top = page.id == current?.id
                page.opacity(top ? 1 : 0).allowsHitTesting(top)
                    .transformPreference(NavigationTitleKey.self) { if !top { $0 = nil } }
                    .transformPreference(ToolbarPreferenceKey.self) { if !top { $0 = [] } }
                    .layoutValue(key: IsTopPage.self, value: top)
            }
        }
    }
}

private struct IsTopPage: LayoutValueKey {
    static var defaultValue: Bool { true }
}

/// As large as the page on top.
private struct TopPageLayout: Layout {
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let size = subviews.first { $0[IsTopPage.self] }?.sizeThatFits(proposal) ?? .zero
        return CGSize(width: max(size.width, proposal.width.map { $0.isFinite ? $0 : 0 } ?? 0), height: max(size.height, proposal.height.map { $0.isFinite ? $0 : 0 } ?? 0))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for view in subviews { view.place(at: CGPoint(x: bounds.midX, y: bounds.midY), anchor: .center, proposal: ProposedViewSize(bounds.size)) }
    }
}

private struct PageTabs: View {
    typealias Child = _VariadicView.Children.Element
    var pages: [Child]
    var current: AnyHashable?
    var choose: (Child) -> Void

    var body: some View {
        HStack(spacing: 0) {
            ForEach(pages) { page in
                let chosen = page.id == current
                Pressable(role: nil, action: { choose(page) }) { pressed in
                    (page[TabItemTraitKey.self] ?? AnyView(Text(verbatim: "")))
                        .labelStyle(.titleOnly)
                        .lineLimit(1)
                        .font(.system(size: 13))
                        .foregroundColor(chosen ? .white : .primary)
                        .padding(.horizontal, 12)
                        .frame(minHeight: 22)
                        .background(RoundedRectangle(cornerRadius: 5.5).fill(chosen ? Color.accentColor : pressed ? Color.primary.opacity(0.1) : .clear))
                        .contentShape(Rectangle())
                }
                .accessibilityAddTraits(chosen ? [.isButton, .isSelected] : [.isButton])
            }
        }
        .background {
            ZStack {
                RoundedRectangle(cornerRadius: 5.5).fill(Color(nsColor: .windowBackgroundColor))
                RoundedRectangle(cornerRadius: 5.5).fill(Color.primary.opacity(0.08))
            }
        }
        .fixedSize()
    }
}

/// The tabs of a settings window: pictures with names under them.
private struct SettingsTabs: View {
    typealias Child = _VariadicView.Children.Element
    var pages: [Child]
    var current: AnyHashable?
    var choose: (Child) -> Void

    private struct Look: LabelStyle {
        func makeBody(configuration: Configuration) -> some View {
            VStack(spacing: 2) {
                configuration.icon.font(.system(size: 19)).frame(height: 24)
                configuration.title.font(.system(size: 11))
            }
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 2) {
                ForEach(pages) { page in
                    let chosen = page.id == current
                    Pressable(role: nil, action: { choose(page) }) { pressed in
                        (page[TabItemTraitKey.self] ?? AnyView(Text(verbatim: "")))
                            .labelStyle(Look())
                            .foregroundColor(chosen ? .accentColor : .secondary)
                            .padding(.horizontal, 8)
                            .padding(.vertical, 5)
                            .frame(minWidth: 56)
                            .background(RoundedRectangle(cornerRadius: 6).fill(Color.primary.opacity(pressed ? 0.14 : chosen ? 0.08 : 0)))
                            .contentShape(Rectangle())
                    }
                    .accessibilityAddTraits(chosen ? [.isButton, .isSelected] : [.isButton])
                }
            }
            .padding(.vertical, 5)
            .frame(maxWidth: .infinity)
            Divider()
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}

private struct SidebarTabs: View {
    typealias Child = _VariadicView.Children.Element
    var pages: [Child]
    var current: AnyHashable?
    var choose: (Child) -> Void

    var body: some View {
        List(selection: Binding<AnyHashable?>(get: { current }, set: { id in if let page = pages.first(where: { $0.id == id }) { choose(page) } })) {
            ForEach(pages) { page in (page[TabItemTraitKey.self] ?? AnyView(Text(verbatim: ""))).tag(page.id) }
        }
    }
}

// MARK: Tab

@available(OpenSwiftUI_v6_0, *)
@MainActor
@preconcurrency
public protocol TabContent<TabValue> {
    associatedtype TabValue: Hashable where TabValue == Body.TabValue
    associatedtype Body: TabContent

    @TabContentBuilder<TabValue>
    var body: Body { get }

    var _tabs: AnyView { get }
}

@available(OpenSwiftUI_v6_0, *)
extension TabContent {
    public var _tabs: AnyView { body._tabs }
}

@available(OpenSwiftUI_v6_0, *)
extension Never: TabContent {
    public typealias TabValue = Never
}

/// (Tabs are views in the end, with their labels as traits.)
@available(OpenSwiftUI_v6_0, *)
public struct _PrimitiveTabs<Value>: TabContent where Value: Hashable {
    public typealias TabValue = Value
    let views: AnyView
    nonisolated init(_ views: AnyView) { self.views = views }
    public var body: _PrimitiveTabs<Value> { return self }
    public var _tabs: AnyView { views }
}

@available(OpenSwiftUI_v6_0, *)
public struct TabRole: Hashable, Sendable {
    let number: Int
    public static var search: TabRole { .init(number: 0) }

    public static func == (a: TabRole, b: TabRole) -> Bool { a.number == b.number }
    public func hash(into hasher: inout Hasher) { hasher.combine(number) }
}

@available(OpenSwiftUI_v6_0, *)
public struct DefaultTabLabel: View {
    let label: AnyView
    public var body: some View { label }
}

@available(OpenSwiftUI_v6_0, *)
@MainActor
@preconcurrency
public struct Tab<Value, Content, Label> {
    let value: Value?
    let content: Content
    let label: AnyView
}

@available(OpenSwiftUI_v6_0, *)
extension Tab: TabContent where Value: Hashable, Content: View, Label: View {
    public typealias TabValue = Value
    public var body: _PrimitiveTabs<Value> { return _PrimitiveTabs(_tabs) }

    public var _tabs: AnyView {
        let view = content.modifier(_TraitWritingModifier<TabItemTraitKey>(value: label))
        return value.map { AnyView(view.tag($0)) } ?? AnyView(view)
    }
}

@available(OpenSwiftUI_v6_0, *)
extension Tab where Value: Hashable, Content: View, Label: View {
    public init(value: Value, role: TabRole? = nil, @ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {
        self.init(value: value, content: content(), label: AnyView(label()))
    }

    public init(role: TabRole? = nil, @ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) where Value == Never {
        self.init(value: nil, content: content(), label: AnyView(label()))
    }
}

@available(OpenSwiftUI_v6_0, *)
extension Tab where Value: Hashable, Content: View, Label == DefaultTabLabel {
    public init(_ titleKey: LocalizedStringKey, systemImage: String, value: Value, role: TabRole? = nil, @ViewBuilder content: () -> Content) {
        self.init(value: value, content: content(), label: AnyView(SwiftUI.Label(titleKey, systemImage: systemImage)))
    }

    @_disfavoredOverload
    public init<S>(_ title: S, systemImage: String, value: Value, role: TabRole? = nil, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(value: value, content: content(), label: AnyView(SwiftUI.Label(title, systemImage: systemImage)))
    }

    public init(_ titleKey: LocalizedStringKey, image: String, value: Value, role: TabRole? = nil, @ViewBuilder content: () -> Content) {
        self.init(value: value, content: content(), label: AnyView(SwiftUI.Label(titleKey, image: image)))
    }

    public init(_ titleKey: LocalizedStringKey, systemImage: String, role: TabRole? = nil, @ViewBuilder content: () -> Content) where Value == Never {
        self.init(value: nil, content: content(), label: AnyView(SwiftUI.Label(titleKey, systemImage: systemImage)))
    }

    @_disfavoredOverload
    public init<S>(_ title: S, systemImage: String, role: TabRole? = nil, @ViewBuilder content: () -> Content) where Value == Never, S: StringProtocol {
        self.init(value: nil, content: content(), label: AnyView(SwiftUI.Label(title, systemImage: systemImage)))
    }
}

@available(OpenSwiftUI_v6_0, *)
@MainActor
@preconcurrency
public struct TabSection<Header, Content, Footer, SelectionValue> {
    let header: AnyView
    let content: AnyView
}

@available(OpenSwiftUI_v6_0, *)
extension TabSection: TabContent where Header: View, Content: TabContent, Footer: View, SelectionValue: Hashable, SelectionValue == Content.TabValue {
    public typealias TabValue = SelectionValue
    public var body: _PrimitiveTabs<SelectionValue> { return _PrimitiveTabs(content) }
    public var _tabs: AnyView { content }
}

@available(OpenSwiftUI_v6_0, *)
extension TabSection where Header == Text, Content: TabContent, Footer == EmptyView, SelectionValue == Content.TabValue {
    public init(_ titleKey: LocalizedStringKey, @TabContentBuilder<SelectionValue> content: () -> Content) {
        header = AnyView(Text(titleKey))
        self.content = content()._tabs
    }

    @_disfavoredOverload
    public init<S>(_ title: S, @TabContentBuilder<SelectionValue> content: () -> Content) where S: StringProtocol {
        header = AnyView(Text(title))
        self.content = content()._tabs
    }
}

@available(OpenSwiftUI_v6_0, *)
@resultBuilder
@MainActor
@preconcurrency
public struct TabContentBuilder<TabValue> where TabValue: Hashable {
    /// The views the tabs are.
    public struct Content<C>: View where C: TabContent, C.TabValue == TabValue {
        let content: C
        public var body: some View { content._tabs }
    }

    public static func buildExpression(_ content: some TabContent<TabValue>) -> some TabContent<TabValue> { content }
    public static func buildBlock(_ content: some TabContent<TabValue>) -> some TabContent<TabValue> { content }

    nonisolated fileprivate static func joined(_ views: [AnyView]) -> _PrimitiveTabs<TabValue> {
        _PrimitiveTabs(AnyView(ForEach(views.indices, id: \.self) { views[$0] }))
    }

    public static func buildBlock<C0, C1>(_ c0: C0, _ c1: C1) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue {
        joined([c0._tabs, c1._tabs])
    }

    public static func buildBlock<C0, C1, C2>(_ c0: C0, _ c1: C1, _ c2: C2) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue, C2: TabContent, C2.TabValue == TabValue {
        joined([c0._tabs, c1._tabs, c2._tabs])
    }

    public static func buildBlock<C0, C1, C2, C3>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue, C2: TabContent, C2.TabValue == TabValue, C3: TabContent, C3.TabValue == TabValue {
        joined([c0._tabs, c1._tabs, c2._tabs, c3._tabs])
    }

    public static func buildBlock<C0, C1, C2, C3, C4>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue, C2: TabContent, C2.TabValue == TabValue, C3: TabContent, C3.TabValue == TabValue, C4: TabContent, C4.TabValue == TabValue {
        joined([c0._tabs, c1._tabs, c2._tabs, c3._tabs, c4._tabs])
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue, C2: TabContent, C2.TabValue == TabValue, C3: TabContent, C3.TabValue == TabValue, C4: TabContent, C4.TabValue == TabValue, C5: TabContent, C5.TabValue == TabValue {
        joined([c0._tabs, c1._tabs, c2._tabs, c3._tabs, c4._tabs, c5._tabs])
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue, C2: TabContent, C2.TabValue == TabValue, C3: TabContent, C3.TabValue == TabValue, C4: TabContent, C4.TabValue == TabValue, C5: TabContent, C5.TabValue == TabValue, C6: TabContent, C6.TabValue == TabValue {
        joined([c0._tabs, c1._tabs, c2._tabs, c3._tabs, c4._tabs, c5._tabs, c6._tabs])
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue, C2: TabContent, C2.TabValue == TabValue, C3: TabContent, C3.TabValue == TabValue, C4: TabContent, C4.TabValue == TabValue, C5: TabContent, C5.TabValue == TabValue, C6: TabContent, C6.TabValue == TabValue, C7: TabContent, C7.TabValue == TabValue {
        joined([c0._tabs, c1._tabs, c2._tabs, c3._tabs, c4._tabs, c5._tabs, c6._tabs, c7._tabs])
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue, C2: TabContent, C2.TabValue == TabValue, C3: TabContent, C3.TabValue == TabValue, C4: TabContent, C4.TabValue == TabValue, C5: TabContent, C5.TabValue == TabValue, C6: TabContent, C6.TabValue == TabValue, C7: TabContent, C7.TabValue == TabValue, C8: TabContent, C8.TabValue == TabValue {
        joined([c0._tabs, c1._tabs, c2._tabs, c3._tabs, c4._tabs, c5._tabs, c6._tabs, c7._tabs, c8._tabs])
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8, C9>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8, _ c9: C9) -> some TabContent<TabValue>
    where C0: TabContent, C0.TabValue == TabValue, C1: TabContent, C1.TabValue == TabValue, C2: TabContent, C2.TabValue == TabValue, C3: TabContent, C3.TabValue == TabValue, C4: TabContent, C4.TabValue == TabValue, C5: TabContent, C5.TabValue == TabValue, C6: TabContent, C6.TabValue == TabValue, C7: TabContent, C7.TabValue == TabValue, C8: TabContent, C8.TabValue == TabValue, C9: TabContent, C9.TabValue == TabValue {
        joined([c0._tabs, c1._tabs, c2._tabs, c3._tabs, c4._tabs, c5._tabs, c6._tabs, c7._tabs, c8._tabs, c9._tabs])
    }

    public static func buildIf(_ content: (some TabContent<TabValue>)?) -> _PrimitiveTabs<TabValue> { _PrimitiveTabs(content?._tabs ?? AnyView(EmptyView())) }
    public static func buildEither(first: some TabContent<TabValue>) -> _PrimitiveTabs<TabValue> { _PrimitiveTabs(first._tabs) }
    public static func buildEither(second: some TabContent<TabValue>) -> _PrimitiveTabs<TabValue> { _PrimitiveTabs(second._tabs) }
}

@available(OpenSwiftUI_v6_0, *)
extension TabView {
    public init<C>(selection: Binding<SelectionValue>, @TabContentBuilder<SelectionValue> content: () -> C)
    where Content == TabContentBuilder<SelectionValue>.Content<C>, C: TabContent {
        self.init(selection: Optional(selection)) { TabContentBuilder<SelectionValue>.Content(content: content()) }
    }

    public init<C>(@TabContentBuilder<Never> content: () -> C) where SelectionValue == Never, Content == TabContentBuilder<Never>.Content<C>, C: TabContent {
        self.init(selection: Optional<Binding<Never>>.none) { TabContentBuilder<Never>.Content(content: content()) }
    }
}

// MARK: Styles

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol TabViewStyle {}

@available(OpenSwiftUI_v2_0, *)
public struct DefaultTabViewStyle: TabViewStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v6_0, *)
public struct GroupedTabViewStyle: TabViewStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v6_0, *)
public struct TabBarOnlyTabViewStyle: TabViewStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v6_0, *)
public struct SidebarAdaptableTabViewStyle: TabViewStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v2_0, *)
struct PageTabViewStyle: TabViewStyle {}

@available(OpenSwiftUI_v2_0, *)
extension TabViewStyle where Self == DefaultTabViewStyle {
    public static var automatic: DefaultTabViewStyle { .init() }
}

@available(OpenSwiftUI_v6_0, *)
extension TabViewStyle where Self == GroupedTabViewStyle {
    public static var grouped: GroupedTabViewStyle { .init() }
}

@available(OpenSwiftUI_v6_0, *)
extension TabViewStyle where Self == TabBarOnlyTabViewStyle {
    public static var tabBarOnly: TabBarOnlyTabViewStyle { .init() }
}

@available(OpenSwiftUI_v6_0, *)
extension TabViewStyle where Self == SidebarAdaptableTabViewStyle {
    public static var sidebarAdaptable: SidebarAdaptableTabViewStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func tabViewStyle<S>(_ style: S) -> some View where S: TabViewStyle { environment(\.tabStyle, style) }
}

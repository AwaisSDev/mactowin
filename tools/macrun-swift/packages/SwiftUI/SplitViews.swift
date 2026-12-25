//
//  SplitViews.swift: views side by side with lines between them that can be moved, and windows with a sidebar. (maclayer)
//

public import AppKit
public import OpenCoreGraphicsShims

@available(OpenSwiftUI_v1_0, *)
public struct HSplitView<Content>: View where Content: View {
    private let content: Content

    nonisolated public init(@ViewBuilder content: () -> Content) { self.content = content() }

    public var body: some View { _VariadicView.Tree(SplitRoot(axis: .horizontal)) { content } }
}

@available(*, unavailable)
extension HSplitView: Sendable {}

@available(OpenSwiftUI_v1_0, *)
public struct VSplitView<Content>: View where Content: View {
    private let content: Content

    nonisolated public init(@ViewBuilder content: () -> Content) { self.content = content() }

    public var body: some View { _VariadicView.Tree(SplitRoot(axis: .vertical)) { content } }
}

@available(*, unavailable)
extension VSplitView: Sendable {}

// MARK: - Panes

private struct SplitRoot: _VariadicView.UnaryViewRoot {
    var axis: Axis

    func body(children: _VariadicView.Children) -> some View { SplitPanes(axis: axis, children: children) }
}

private struct SplitPanes: View {
    var axis: Axis
    var children: _VariadicView.Children
    @State private var measures = PaneMeasures()
    @State private var turn = 0

    init(axis: Axis, children: _VariadicView.Children) {
        self.axis = axis
        self.children = children
    }

    var body: some View {
        let count = children.count
        _ = turn
        return _VariadicView.Tree(_LayoutRoot(SplitLayout(axis: axis, measures: measures, turn: turn))) {
            ForEach(children) { $0.frame(maxWidth: .infinity, maxHeight: .infinity) }
            ForEach(0..<max(0, count - 1), id: \.self) { i in
                PaneDivider(axis: axis, begin: { measures.begin(i) }, move: {
                    measures.move(i, by: $0)
                    turn += 1
                })
            }
        }
    }
}

/// How long the panes are, as the user left them.
private final class PaneMeasures {
    var lengths: [CGFloat] = []
    var limits: [(least: CGFloat, most: CGFloat)] = []
    private var started: [CGFloat] = []

    func begin(_ line: Int) { started = lengths }

    func move(_ line: Int, by delta: CGFloat) {
        guard started.count == lengths.count, line + 1 < started.count else { return }
        let a = limits[line], b = limits[line + 1], both = started[line] + started[line + 1]
        let low = max(a.least, both - b.most), high = min(a.most, both - b.least)
        let new = max(low, min(max(low, high), started[line] + delta))
        lengths[line] = new
        lengths[line + 1] = both - new
    }
}

private struct SplitLayout: Layout {
    var axis: Axis
    var measures: PaneMeasures
    var turn: Int

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let panes = subviews.prefix((subviews.count + 1) / 2)
        let sizes = panes.map { $0.sizeThatFits(.unspecified) }
        if axis == .horizontal {
            return CGSize(width: proposal.width ?? sizes.reduce(0) { $0 + $1.width } + CGFloat(max(0, panes.count - 1)),
                          height: proposal.height ?? sizes.map(\.height).max() ?? 0)
        }
        return CGSize(width: proposal.width ?? sizes.map(\.width).max() ?? 0,
                      height: proposal.height ?? sizes.reduce(0) { $0 + $1.height } + CGFloat(max(0, panes.count - 1)))
    }

    private func arrange(_ panes: ArraySlice<LayoutSubview>, in length: CGFloat, across: CGFloat) {
        func measure(_ view: LayoutSubview, _ offered: CGFloat?) -> CGFloat {
            let size = view.sizeThatFits(axis == .horizontal ? ProposedViewSize(width: offered, height: across) : ProposedViewSize(width: across, height: offered))
            return axis == .horizontal ? size.width : size.height
        }
        measures.limits = panes.map { (measure($0, 0), max(measure($0, .infinity), 0)) }
        if measures.lengths.count != panes.count { measures.lengths = panes.map { measure($0, nil) } }
        var lengths = zip(measures.lengths, measures.limits).map { min(max($0, $1.least), max($1.most, $1.least)) }
        // the last ones take what is too much or too little, as far as they can
        var rest = length - lengths.reduce(0, +)
        for i in lengths.indices.reversed() where abs(rest) > 0.01 {
            let limit = measures.limits[i], new = min(max(lengths[i] + rest, limit.least), max(limit.most, limit.least))
            rest -= new - lengths[i]
            lengths[i] = new
        }
        if rest > 0.01, let last = lengths.indices.last { lengths[last] += rest }
        measures.lengths = lengths
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let count = (subviews.count + 1) / 2
        guard count > 0 else { return }
        let panes = Array(subviews)[0..<count]
        let across = axis == .horizontal ? bounds.height : bounds.width
        arrange(panes, in: (axis == .horizontal ? bounds.width : bounds.height) - CGFloat(count - 1), across: across)
        var at: CGFloat = 0
        for i in 0..<count {
            let long = measures.lengths[i]
            if axis == .horizontal {
                subviews[i].place(at: CGPoint(x: bounds.minX + at, y: bounds.minY), anchor: .topLeading, proposal: ProposedViewSize(width: long, height: across))
            } else {
                subviews[i].place(at: CGPoint(x: bounds.minX, y: bounds.minY + at), anchor: .topLeading, proposal: ProposedViewSize(width: across, height: long))
            }
            at += long
            guard i < count - 1 else { break }
            if axis == .horizontal {
                subviews[count + i].place(at: CGPoint(x: bounds.minX + at - 4, y: bounds.minY), anchor: .topLeading, proposal: ProposedViewSize(width: 9, height: across))
            } else {
                subviews[count + i].place(at: CGPoint(x: bounds.minX, y: bounds.minY + at - 4), anchor: .topLeading, proposal: ProposedViewSize(width: across, height: 9))
            }
            at += 1
        }
    }
}

/// The line between two panes, and the strip around it where it can be taken.
struct PaneDivider: View {
    var axis: Axis
    var begin: () -> Void
    var move: (CGFloat) -> Void
    @State private var dragging = Dragging()

    final class Dragging { var is_ = false }

    init(axis: Axis, begin: @escaping () -> Void, move: @escaping (CGFloat) -> Void) {
        self.axis = axis
        self.begin = begin
        self.move = move
    }

    var body: some View {
        ZStack {
            Color(nsColor: .separatorColor).frame(width: axis == .horizontal ? 1 : nil, height: axis == .vertical ? 1 : nil)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .contentShape(Rectangle())
        .gesture(
            DragGesture(minimumDistance: 1, coordinateSpace: .global)
                .onChanged { value in
                    if !dragging.is_ {
                        dragging.is_ = true
                        begin()
                    }
                    move(axis == .horizontal ? value.translation.width : value.translation.height)
                }
                .onEnded { _ in dragging.is_ = false }
        )
        .pointerStyle(axis == .horizontal ? .columnResize : .rowResize)
    }
}

// MARK: - Which columns are seen

@available(OpenSwiftUI_v4_0, *)
public struct NavigationSplitViewVisibility: Equatable, Codable, Sendable {
    enum Kind: String, Codable { case automatic, all, doubleColumn, detailOnly }
    var kind: Kind

    public static var detailOnly: NavigationSplitViewVisibility { .init(kind: .detailOnly) }
    public static var doubleColumn: NavigationSplitViewVisibility { .init(kind: .doubleColumn) }
    public static var all: NavigationSplitViewVisibility { .init(kind: .all) }
    public static var automatic: NavigationSplitViewVisibility { .init(kind: .automatic) }

    public static func == (a: NavigationSplitViewVisibility, b: NavigationSplitViewVisibility) -> Bool { a.kind == b.kind }
}

@available(OpenSwiftUI_v5_0, *)
public struct NavigationSplitViewColumn: Hashable, Sendable {
    let number: Int
    public static var sidebar: NavigationSplitViewColumn { .init(number: 0) }
    public static var content: NavigationSplitViewColumn { .init(number: 1) }
    public static var detail: NavigationSplitViewColumn { .init(number: 2) }

    public static func == (a: NavigationSplitViewColumn, b: NavigationSplitViewColumn) -> Bool { a.number == b.number }
    public func hash(into hasher: inout Hasher) { hasher.combine(number) }
}

struct ColumnWidth: Equatable {
    var least: CGFloat?, ideal: CGFloat?, most: CGFloat?
}

private struct ColumnWidthKey: PreferenceKey {
    static var defaultValue: ColumnWidth? { nil }
    static func reduce(value: inout ColumnWidth?, nextValue: () -> ColumnWidth?) { value = value ?? nextValue() }
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    nonisolated public func navigationSplitViewColumnWidth(_ width: CGFloat) -> some View {
        preference(key: ColumnWidthKey.self, value: ColumnWidth(least: width, ideal: width, most: width))
    }

    nonisolated public func navigationSplitViewColumnWidth(min: CGFloat? = nil, ideal: CGFloat, max: CGFloat? = nil) -> some View {
        preference(key: ColumnWidthKey.self, value: ColumnWidth(least: min, ideal: ideal, most: max))
    }

    nonisolated public func navigationSplitViewStyle<S>(_ style: S) -> some View where S: NavigationSplitViewStyle { self }
}

// MARK: - Styles

@available(OpenSwiftUI_v4_0, *)
@MainActor
@preconcurrency
public protocol NavigationSplitViewStyle {
    associatedtype Body: View
    typealias Configuration = NavigationSplitViewStyleConfiguration

    @ViewBuilder
    func makeBody(configuration: Self.Configuration) -> Self.Body
}

@available(OpenSwiftUI_v4_0, *)
public struct NavigationSplitViewStyleConfiguration {}

@available(OpenSwiftUI_v4_0, *)
public struct BalancedNavigationSplitViewStyle: NavigationSplitViewStyle {
    nonisolated public init() {}
    public func makeBody(configuration: BalancedNavigationSplitViewStyle.Configuration) -> some View { EmptyView() }
}

@available(OpenSwiftUI_v4_0, *)
public struct ProminentDetailNavigationSplitViewStyle: NavigationSplitViewStyle {
    nonisolated public init() {}
    public func makeBody(configuration: ProminentDetailNavigationSplitViewStyle.Configuration) -> some View { EmptyView() }
}

@available(OpenSwiftUI_v4_0, *)
public struct AutomaticNavigationSplitViewStyle: NavigationSplitViewStyle {
    nonisolated public init() {}
    public func makeBody(configuration: AutomaticNavigationSplitViewStyle.Configuration) -> some View { EmptyView() }
}

@available(OpenSwiftUI_v4_0, *)
extension NavigationSplitViewStyle where Self == BalancedNavigationSplitViewStyle {
    public static var balanced: BalancedNavigationSplitViewStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
extension NavigationSplitViewStyle where Self == ProminentDetailNavigationSplitViewStyle {
    public static var prominentDetail: ProminentDetailNavigationSplitViewStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
extension NavigationSplitViewStyle where Self == AutomaticNavigationSplitViewStyle {
    public static var automatic: AutomaticNavigationSplitViewStyle { .init() }
}

// MARK: - NavigationSplitView

@available(OpenSwiftUI_v4_0, *)
public struct NavigationSplitView<Sidebar, Content, Detail>: View where Sidebar: View, Content: View, Detail: View {
    private let visibility: Binding<NavigationSplitViewVisibility>?
    private let sidebar: Sidebar
    private let content: Content?
    private let detail: Detail

    nonisolated private init(_ visibility: Binding<NavigationSplitViewVisibility>?, _ sidebar: Sidebar, _ content: Content?, _ detail: Detail) {
        self.visibility = visibility
        self.sidebar = sidebar
        self.content = content
        self.detail = detail
    }

    nonisolated public init(@ViewBuilder sidebar: () -> Sidebar, @ViewBuilder content: () -> Content, @ViewBuilder detail: () -> Detail) {
        self.init(nil, sidebar(), content(), detail())
    }

    nonisolated public init(columnVisibility: Binding<NavigationSplitViewVisibility>, @ViewBuilder sidebar: () -> Sidebar,
                            @ViewBuilder content: () -> Content, @ViewBuilder detail: () -> Detail) {
        self.init(columnVisibility, sidebar(), content(), detail())
    }

    nonisolated public init(@ViewBuilder sidebar: () -> Sidebar, @ViewBuilder detail: () -> Detail) where Content == EmptyView {
        self.init(nil, sidebar(), nil, detail())
    }

    nonisolated public init(columnVisibility: Binding<NavigationSplitViewVisibility>, @ViewBuilder sidebar: () -> Sidebar,
                            @ViewBuilder detail: () -> Detail) where Content == EmptyView {
        self.init(columnVisibility, sidebar(), nil, detail())
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public init(preferredCompactColumn: Binding<NavigationSplitViewColumn>, @ViewBuilder sidebar: () -> Sidebar,
                            @ViewBuilder content: () -> Content, @ViewBuilder detail: () -> Detail) {
        self.init(nil, sidebar(), content(), detail())
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public init(columnVisibility: Binding<NavigationSplitViewVisibility>, preferredCompactColumn: Binding<NavigationSplitViewColumn>,
                            @ViewBuilder sidebar: () -> Sidebar, @ViewBuilder content: () -> Content, @ViewBuilder detail: () -> Detail) {
        self.init(columnVisibility, sidebar(), content(), detail())
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public init(preferredCompactColumn: Binding<NavigationSplitViewColumn>, @ViewBuilder sidebar: () -> Sidebar,
                            @ViewBuilder detail: () -> Detail) where Content == EmptyView {
        self.init(nil, sidebar(), nil, detail())
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public init(columnVisibility: Binding<NavigationSplitViewVisibility>, preferredCompactColumn: Binding<NavigationSplitViewColumn>,
                            @ViewBuilder sidebar: () -> Sidebar, @ViewBuilder detail: () -> Detail) where Content == EmptyView {
        self.init(columnVisibility, sidebar(), nil, detail())
    }

    public var body: some View {
        SidebarWindow(visibility: visibility, sidebar: AnyView(sidebar), content: content.map { AnyView($0) }, detail: AnyView(detail))
    }
}

@available(*, unavailable)
extension NavigationSplitView: Sendable {}

/// A window with a sidebar, perhaps a list beside it, and what is chosen there.
struct SidebarWindow: View {
    var visibility: Binding<NavigationSplitViewVisibility>?
    var sidebar: AnyView
    var content: AnyView?
    var detail: AnyView
    @State private var own = NavigationSplitViewVisibility.automatic
    @State private var widths: [CGFloat?] = [nil, nil]
    @State private var started: CGFloat = 0
    @State private var said: [ColumnWidth?] = [nil, nil]
    @State private var followed: AnyView?
    @State private var followedInContent: AnyView?
    @State private var destinations = SplitDestinations.Value()

    nonisolated init(visibility: Binding<NavigationSplitViewVisibility>?, sidebar: AnyView, content: AnyView?, detail: AnyView) {
        self.visibility = visibility
        self.sidebar = sidebar
        self.content = content
        self.detail = detail
    }

    private var shown: Binding<NavigationSplitViewVisibility> { visibility ?? $own }

    private func width(_ column: Int) -> CGFloat {
        let said = said[column]
        let ideal = widths[column] ?? said?.ideal ?? (column == 0 ? 200 : 240)
        return min(max(ideal, said?.least ?? (column == 0 ? 140 : 160)), max(said?.most ?? 480, said?.least ?? 0))
    }

    private func follow(_ request: NavigationLinkRequest, from column: Int) {
        let view: AnyView? = switch request {
        case let .view(view): view
        case let .value(value): value.flatMap { value in destinations.list.lazy.compactMap { $0.makeView(value) }.first }
        }
        guard let view else { return }
        if column == 0, content != nil { followedInContent = view } else { followed = view }
    }

    private func column(_ view: AnyView, _ number: Int) -> some View {
        view
            .environment(\.navigationLinkActivation) { follow($0, from: number) }
            .onPreferenceChange(ColumnWidthKey.self) { said[number] = $0 }
            .transformPreference(ColumnWidthKey.self) { $0 = nil }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .frame(width: width(number))
            .clipped()
    }

    private func divider(_ number: Int) -> some View {
        Color(nsColor: .separatorColor).frame(width: 1).overlay {
            PaneDivider(axis: .horizontal, begin: { started = width(number) }, move: { widths[number] = started + $0 }).frame(width: 9)
        }
        .zIndex(1)
    }

    var body: some View {
        let kind = shown.wrappedValue.kind
        let showsSidebar = kind == .all || kind == .automatic || kind == .doubleColumn && content == nil
        // (the detail comes first: what it says about the window counts more)
        _VariadicView.Tree(_LayoutRoot(ColumnsLayout())) {
            (followed ?? detail)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .layoutValue(key: ColumnNumber.self, value: 4)
            if let content, kind != .detailOnly {
                column(followedInContent ?? content, 1).layoutValue(key: ColumnNumber.self, value: 2)
                divider(1).layoutValue(key: ColumnNumber.self, value: 3)
            }
            if showsSidebar {
                column(sidebar, 0)
                    .environment(\.appKitListStyle, AppKitListStyle(SidebarListStyle()))
                    .background(Color(nsColor: .windowBackgroundColor))
                    .layoutValue(key: ColumnNumber.self, value: 0)
                divider(0).layoutValue(key: ColumnNumber.self, value: 1)
            }
        }
        .backgroundPreferenceValue(NavigationDestinationsKey.self) { list in Color.clear.preference(key: SplitDestinations.self, value: .init(list: list)) }
        .onPreferenceChange(SplitDestinations.self) { destinations = $0 }
        .transformPreference(SplitDestinations.self) { $0 = .init() }
        .modifier(SidebarToggle { shown.wrappedValue = showsSidebar ? (content == nil ? .detailOnly : .doubleColumn) : .all })
    }
}

private struct SplitDestinations: PreferenceKey {
    struct Value: Equatable {
        var list: [NavigationDestinationRegistration] = []
        static func == (a: Value, b: Value) -> Bool { a.list.map(\.dataType) == b.list.map(\.dataType) }
    }

    static var defaultValue: Value { .init() }
    static func reduce(value: inout Value, nextValue: () -> Value) { value.list += nextValue().list }
}

private struct ColumnNumber: LayoutValueKey {
    static var defaultValue: Int { 9 }
}

/// Columns from left to right by their numbers; the last one takes what the others leave.
private struct ColumnsLayout: Layout {
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let ideal = subviews.map { $0.sizeThatFits(.unspecified) }
        return CGSize(width: proposal.width ?? max(500, ideal.reduce(0) { $0 + $1.width }), height: proposal.height ?? max(300, ideal.map(\.height).max() ?? 0))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let order = subviews.sorted { $0[ColumnNumber.self] < $1[ColumnNumber.self] }
        var at = bounds.minX
        for (i, view) in order.enumerated() {
            let last = i == order.count - 1
            let width = last ? max(0, bounds.maxX - at) : view.sizeThatFits(ProposedViewSize(width: nil, height: bounds.height)).width
            view.place(at: CGPoint(x: at, y: bounds.minY), anchor: .topLeading, proposal: ProposedViewSize(width: width, height: bounds.height))
            at += width
        }
    }
}

// MARK: - The button and the menu item that hide a sidebar

private struct SidebarToggle: ViewModifier {
    var action: () -> Void
    @State private var place = PlaceBox()

    nonisolated init(_ action: @escaping () -> Void) { self.action = action }

    func body(content: Content) -> some View {
        SidebarToggles.shared.set(place, action)
        return content
            .background(PlaceReader(place: place))
            .overlayPreferenceValue(ToolbarWishesKey.self) { wishes in
                Color.clear.frame(width: 0, height: 0).toolbar {
                    if !wishes.withoutSidebarToggle {
                        ToolbarItem(placement: ToolbarItemPlacement(kind: .sidebar)) {
                            Button(action: action) { Image(systemName: "sidebar.left") }.help("Toggle Sidebar")
                        }
                    }
                }
            }
    }
}

/// Which sidebar the menu item of the program is about.
@MainActor
final class SidebarToggles {
    static let shared = SidebarToggles()
    private var list: [(place: () -> PlaceBox?, action: () -> Void)] = []

    fileprivate func set(_ place: PlaceBox, _ action: @escaping () -> Void) {
        list.removeAll { $0.place() == nil || $0.place() === place }
        list.append(({ [weak place] in place }, action))
    }

    /// Hides or shows the sidebar of the main window; false if it has none.
    func toggle() -> Bool {
        let window = NSApplication.shared.keyWindow ?? NSApplication.shared.mainWindow
        guard let window, let one = list.last(where: { $0.place()?.view?.window === window }) else { return false }
        one.action()
        return true
    }
}

// MARK: - NavigationView

@available(OpenSwiftUI_v1_0, *)
public struct NavigationView<Content>: View where Content: View {
    private let content: Content

    nonisolated public init(@ViewBuilder content: () -> Content) { self.content = content() }

    public var body: some View { _VariadicView.Tree(NavigationColumns()) { content } }
}

@available(*, unavailable)
extension NavigationView: Sendable {}

private struct NavigationColumns: _VariadicView.UnaryViewRoot {
    func body(children: _VariadicView.Children) -> some View {
        let all = Array(children)
        return SidebarWindow(visibility: nil, sidebar: all.first.map { AnyView($0) } ?? AnyView(EmptyView()), content: all.count > 2 ? AnyView(all[1]) : nil,
                             detail: all.count > 1 ? AnyView(all[all.count - 1]) : AnyView(Color.clear))
    }
}

@available(OpenSwiftUI_v1_0, *)
@MainActor
@preconcurrency
public protocol NavigationViewStyle {}

@available(OpenSwiftUI_v1_0, *)
public struct DefaultNavigationViewStyle: NavigationViewStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v1_0, *)
public struct DoubleColumnNavigationViewStyle: NavigationViewStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v3_0, *)
public struct ColumnNavigationViewStyle: NavigationViewStyle {}

@available(OpenSwiftUI_v3_0, *)
extension NavigationViewStyle where Self == DefaultNavigationViewStyle {
    public static var automatic: DefaultNavigationViewStyle { .init() }
}

@available(OpenSwiftUI_v3_0, *)
extension NavigationViewStyle where Self == ColumnNavigationViewStyle {
    public static var columns: ColumnNavigationViewStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func navigationViewStyle<S>(_ style: S) -> some View where S: NavigationViewStyle { self }
}

//
//  Scrolling.swift: scroll views, what is seen in them, and scrolling to a view. (mactowin)
//
//  A scroll view is an NSScrollView with a hosting view in it. The content learns from a ScrollTracker which part of it is seen,
//  so that lazy stacks can make only those rows; ScrollTargets knows where the views with an id are.
//
//  replaces: ScrollView.swift ScrollPosition.swift
//

public import AppKit
public import OpenCoreGraphicsShims
import OpenAttributeGraphShims

// MARK: - What is seen

/// The seen part of a scroll view's content.
final class ScrollTracker {
    private(set) var visible: CGRect = .zero
    private(set) var contentSize: CGSize = .zero
    var insets = EdgeInsets()
    weak var scroller: (any ScrollerView)?
    private var followers: [ObjectIdentifier: () -> Void] = [:]

    func follow(_ who: AnyObject, _ action: @escaping () -> Void) { followers[ObjectIdentifier(who)] = action }

    func unfollow(_ who: AnyObject) { followers[ObjectIdentifier(who)] = nil }

    func moved(to visible: CGRect, of contentSize: CGSize) {
        guard visible != self.visible || contentSize != self.contentSize else { return }
        self.visible = visible
        self.contentSize = contentSize
        for action in followers.values { action() }
    }

    var geometry: ScrollGeometry {
        ScrollGeometry(contentOffset: visible.origin, contentSize: contentSize, contentInsets: insets, containerSize: visible.size, visibleRect: visible)
    }
}

/// What others ask of a scroll view.
protocol ScrollerView: NSView {
    func scroll(to rect: CGRect, anchor: UnitPoint?)
    /// The content before what is seen grew.
    func scroll(by distance: CGVector)
}

private struct ScrollTrackerKey: EnvironmentKey {
    static var defaultValue: ScrollTracker? { nil }
}

private struct ScrollTargetsKey: EnvironmentKey {
    static var defaultValue: ScrollTargets? { nil }
}

extension EnvironmentValues {
    /// The scroll view around a view.
    var scrollTracker: ScrollTracker? {
        get { self[ScrollTrackerKey.self] }
        set { self[ScrollTrackerKey.self] = newValue }
    }

    /// Where views with ids say that they are there.
    var scrollTargets: ScrollTargets? {
        get { self[ScrollTargetsKey.self] }
        set { self[ScrollTargetsKey.self] = newValue }
    }
}

// MARK: - Where the views with ids are

/// A stack that knows where its rows are although it did not make them all.
protocol LazyRows: AnyObject {
    /// The place of a row, and the scroll view it is in.
    func place<ID: Hashable>(of id: ID) -> (CGRect, any ScrollerView)?
    /// The id of the row at a point of the content.
    func id<ID: Hashable>(as type: ID.Type, at point: CGPoint) -> ID?
}

final class ScrollTargets {
    /// Where a view is, for as long as it is there.
    struct Entry {
        var size: WeakAttribute<ViewSize>
        var position: WeakAttribute<ViewOrigin>
        var transform: WeakAttribute<ViewTransform>
        weak var host: NSView?

        var isAlive: Bool { size.attribute != nil }

        /// In its hosting view.
        var frame: CGRect {
            Update.ensure {
                guard let size = size.attribute, let position = position.attribute, let transform = transform.attribute else { return .zero }
                var rect = CGRect(origin: .zero, size: size.value.value)
                rect.convert(to: .id(hostingViewCoordinateSpace), transform: transform.value.withPosition(position.value))
                return rect
            }
        }
    }

    private struct Weak {
        weak var rows: (any LazyRows)?
    }

    private var entries: [AnyHashable2: [Entry]] = [:]
    private var lazy: [Weak] = []
    private var count = 0

    /// A view with these ids was made.
    func add(_ ids: [AnyHashable2], _ inputs: _ViewInputs) {
        guard !ids.isEmpty, let host = ViewGraph.current.delegate as? NSView else { return }
        count += 1
        if count > 400 {                                 // (forget those that are gone)
            count = 0
            entries = entries.compactMapValues { list in
                let there = list.filter { $0.isAlive }
                return there.isEmpty ? nil : there
            }
        }
        let entry = Entry(size: WeakAttribute(inputs.size), position: WeakAttribute(inputs.position), transform: WeakAttribute(inputs.transform), host: host)
        for id in ids { entries[id, default: []].append(entry) }
    }

    func add(_ rows: any LazyRows) {
        lazy.removeAll { $0.rows == nil || $0.rows === rows }
        lazy.append(Weak(rows: rows))
    }

    private func find<ID: Hashable>(_ id: ID) -> (CGRect, any ScrollerView)? {
        for entry in (entries[AnyHashable2(id)] ?? []).reversed() where entry.isAlive {
            guard let host = entry.host, let scroller = host.scroller else { continue }
            return (host.convert(entry.frame, to: scroller.document), scroller.view)
        }
        for rows in lazy.reversed() {
            if let found = rows.rows?.place(of: id) { return found }
        }
        return nil
    }

    /// Scroll so that the view with an id is seen. (What just changed is laid out first; rows not made yet are where they are thought to
    /// be, and are looked for again when they are there.)
    func scroll<ID: Hashable>(to id: ID, anchor: UnitPoint?, tries: Int = 6, last: CGRect? = nil) {
        DispatchQueue.main.async { [self] in
            guard let (_, view) = find(id) else {
                if tries > 0 { scroll(to: id, anchor: anchor, tries: tries - 1) }
                return
            }
            view.window?.layoutIfNeeded()
            guard let rect = find(id)?.0 else { return }
            if let last, abs(last.minY - rect.minY) < 0.5, abs(last.minX - rect.minX) < 0.5, abs(last.height - rect.height) < 0.5 { return }
            view.scroll(to: rect, anchor: anchor)
            // (the rows that come into sight now may be of other sizes than was thought)
            if tries > 0 { scroll(to: id, anchor: anchor, tries: tries - 1, last: rect) }
        }
    }

    /// The id of what is at a point of the content.
    func id<ID: Hashable>(as type: ID.Type, at point: CGPoint) -> ID? {
        for rows in lazy.reversed() {
            if let id = rows.rows?.id(as: type, at: point) { return id }
        }
        var best: (ID, CGFloat)?
        for (key, list) in entries {
            guard let id = key.as(type: ID.self), let entry = list.last(where: { $0.isAlive }), let host = entry.host, let scroller = host.scroller else { continue }
            let place = host.convert(entry.frame, to: scroller.document)
            let away = max(place.minY - point.y, point.y - place.maxY, 0) + max(place.minX - point.x, point.x - place.maxX, 0)
            if away < best?.1 ?? .infinity { best = (id, away) }
        }
        return best?.0
    }
}

extension NSView {
    fileprivate var scroller: (view: any ScrollerView, document: NSView)? {
        guard let view = enclosingScrollView as? any ScrollerView, let document = (view as? NSScrollView)?.documentView else { return nil }
        return (view, document)
    }
}

// MARK: - ScrollViewReader

@available(OpenSwiftUI_v2_0, *)
@frozen
public struct ScrollViewReader<Content>: View where Content: View {
    public var content: (ScrollViewProxy) -> Content

    @inlinable
    nonisolated public init(@ViewBuilder content: @escaping (ScrollViewProxy) -> Content) {
        self.content = content
    }

    public var body: some View {
        ScrollReading(content: content)
    }
}

private struct ScrollReading<Content: View>: View {
    var content: (ScrollViewProxy) -> Content
    @State private var targets = ScrollTargets()

    nonisolated init(content: @escaping (ScrollViewProxy) -> Content) { self.content = content }

    var body: some View {
        content(ScrollViewProxy(targets: targets)).environment(\.scrollTargets, targets)
    }
}

@available(*, unavailable)
extension ScrollViewReader: Sendable {}

@available(OpenSwiftUI_v2_0, *)
public struct ScrollViewProxy {
    let targets: ScrollTargets

    public func scrollTo<ID>(_ id: ID, anchor: UnitPoint? = nil) where ID: Hashable {
        targets.scroll(to: id, anchor: anchor)
    }
}

@available(*, unavailable)
extension ScrollViewProxy: Sendable {}

// MARK: - Indicators

@available(OpenSwiftUI_v4_0, *)
public struct ScrollIndicatorVisibility: Hashable, Sendable {
    enum Kind { case automatic, visible, hidden, never }
    let kind: Kind

    public static var automatic: ScrollIndicatorVisibility { .init(kind: .automatic) }
    public static var visible: ScrollIndicatorVisibility { .init(kind: .visible) }
    public static var hidden: ScrollIndicatorVisibility { .init(kind: .hidden) }
    public static var never: ScrollIndicatorVisibility { .init(kind: .never) }

    public static func == (a: ScrollIndicatorVisibility, b: ScrollIndicatorVisibility) -> Bool { a.kind == b.kind }
    public func hash(into hasher: inout Hasher) { hasher.combine(kind) }
}

private struct ScrollIndicatorsFlashOnAppearKey: EnvironmentKey {
    static let defaultValue = false
}

/// What modifiers say about the scroll views in a view.
struct ScrollConfiguration {
    var horizontalIndicators = ScrollIndicatorVisibility.automatic
    var verticalIndicators = ScrollIndicatorVisibility.automatic
    var margins = EdgeInsets()
    var unclipped = false
    var startsAt: UnitPoint?
    var observers: [ScrollObserver] = []
}

/// Something that wants to know what a scroll view shows.
struct ScrollObserver {
    var targets: ScrollTargets?
    var changed: (ScrollTracker) -> Void
}

private struct ScrollConfigurationKey: EnvironmentKey {
    static var defaultValue: ScrollConfiguration { .init() }
}

extension EnvironmentValues {
    fileprivate var flashScrollIndicatorsOnAppear: Bool {
        get { self[ScrollIndicatorsFlashOnAppearKey.self] }
        set { self[ScrollIndicatorsFlashOnAppearKey.self] = newValue }
    }

    var scrollConfiguration: ScrollConfiguration {
        get { self[ScrollConfigurationKey.self] }
        set { self[ScrollConfigurationKey.self] = newValue }
    }

    @available(OpenSwiftUI_v4_0, *)
    public var horizontalScrollIndicatorVisibility: ScrollIndicatorVisibility {
        get { scrollConfiguration.horizontalIndicators }
        set { scrollConfiguration.horizontalIndicators = newValue }
    }

    @available(OpenSwiftUI_v4_0, *)
    public var verticalScrollIndicatorVisibility: ScrollIndicatorVisibility {
        get { scrollConfiguration.verticalIndicators }
        set { scrollConfiguration.verticalIndicators = newValue }
    }
}

extension View {
    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func scrollIndicatorsFlash(onAppear: Bool) -> some View {
        environment(\.flashScrollIndicatorsOnAppear, onAppear)
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func scrollIndicatorsFlash(trigger value: some Equatable) -> some View { self }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func scrollIndicators(_ visibility: ScrollIndicatorVisibility, axes: Axis.Set = [.vertical, .horizontal]) -> some View {
        transformEnvironment(\.scrollConfiguration) {
            if axes.contains(.vertical) { $0.verticalIndicators = visibility }
            if axes.contains(.horizontal) { $0.horizontalIndicators = visibility }
        }
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func scrollClipDisabled(_ disabled: Bool = true) -> some View {
        transformEnvironment(\.scrollConfiguration) { $0.unclipped = disabled }
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func defaultScrollAnchor(_ anchor: UnitPoint?) -> some View {
        transformEnvironment(\.scrollConfiguration) { $0.startsAt = anchor }
    }

    @available(OpenSwiftUI_v6_0, *)
    nonisolated public func defaultScrollAnchor(_ anchor: UnitPoint?, for role: ScrollAnchorRole) -> some View {
        transformEnvironment(\.scrollConfiguration) { if role == .initialOffset { $0.startsAt = anchor } }
    }
}

@available(OpenSwiftUI_v6_0, *)
public struct ScrollAnchorRole: Hashable, Sendable {
    let number: Int
    public static var initialOffset: ScrollAnchorRole { .init(number: 0) }
    public static var sizeChanges: ScrollAnchorRole { .init(number: 1) }
    public static var alignment: ScrollAnchorRole { .init(number: 2) }

    public static func == (a: ScrollAnchorRole, b: ScrollAnchorRole) -> Bool { a.number == b.number }
    public func hash(into hasher: inout Hasher) { hasher.combine(number) }
}

// MARK: - Margins

@available(OpenSwiftUI_v5_0, *)
public struct ContentMarginPlacement: Sendable {
    let number: Int
    public static var automatic: ContentMarginPlacement { .init(number: 0) }
    public static var scrollContent: ContentMarginPlacement { .init(number: 1) }
    public static var scrollIndicators: ContentMarginPlacement { .init(number: 2) }
}

@available(OpenSwiftUI_v5_0, *)
extension View {
    nonisolated public func contentMargins(_ edges: Edge.Set = .all, _ insets: EdgeInsets, for placement: ContentMarginPlacement = .automatic) -> some View {
        transformEnvironment(\.scrollConfiguration) {
            guard placement.number != 2 else { return }
            if edges.contains(.top) { $0.margins.top = insets.top }
            if edges.contains(.leading) { $0.margins.leading = insets.leading }
            if edges.contains(.bottom) { $0.margins.bottom = insets.bottom }
            if edges.contains(.trailing) { $0.margins.trailing = insets.trailing }
        }
    }

    nonisolated public func contentMargins(_ edges: Edge.Set = .all, _ length: CGFloat?, for placement: ContentMarginPlacement = .automatic) -> some View {
        let l = length ?? 16
        return contentMargins(edges, EdgeInsets(top: l, leading: l, bottom: l, trailing: l), for: placement)
    }

    nonisolated public func contentMargins(_ length: CGFloat, for placement: ContentMarginPlacement = .automatic) -> some View {
        contentMargins(.all, length, for: placement)
    }
}

// MARK: - Where a scroll view is

@available(OpenSwiftUI_v6_0, *)
public struct ScrollPosition: Equatable, @unchecked Sendable {
    enum Where: Equatable {
        case automatic
        case id(AnyHashable2, UnitPoint?)
        case edge(Edge)
        case point(x: CGFloat?, y: CGFloat?)
    }

    var place: Where
    /// Counts what the program asked for, so that the same wish twice is two.
    var wish = 0
    var seen: AnyHashable2?
    var byUser = false

    public static func == (a: ScrollPosition, b: ScrollPosition) -> Bool {
        a.place == b.place && a.wish == b.wish && a.seen == b.seen && a.byUser == b.byUser
    }

    public init(idType: (some Hashable & Sendable).Type = Never.self) { place = .automatic }
    public init(id: some Hashable & Sendable, anchor: UnitPoint? = nil) { place = .id(AnyHashable2(id), anchor) }
    public init(idType: (some Hashable & Sendable).Type = Never.self, edge: Edge) { place = .edge(edge) }
    public init(idType: (some Hashable & Sendable).Type = Never.self, point: CGPoint) { place = .point(x: point.x, y: point.y) }
    public init(idType: (some Hashable & Sendable).Type = Never.self, x: CGFloat, y: CGFloat) { place = .point(x: x, y: y) }
    public init(idType: (some Hashable & Sendable).Type = Never.self, x: CGFloat) { place = .point(x: x, y: nil) }
    public init(idType: (some Hashable & Sendable).Type = Never.self, y: CGFloat) { place = .point(x: nil, y: y) }

    public var isPositionedByUser: Bool { byUser }

    public var edge: Edge? { if case let .edge(edge) = place, !byUser { edge } else { nil } }
    public var point: CGPoint? { if case let .point(x, y) = place, !byUser { CGPoint(x: x ?? 0, y: y ?? 0) } else { nil } }
    public var x: CGFloat? { if case let .point(x, _) = place, !byUser { x } else { nil } }
    public var y: CGFloat? { if case let .point(_, y) = place, !byUser { y } else { nil } }

    public var viewID: (any Hashable & Sendable)? {
        if let seen { return unsafeBitCast(seen.anyValue, to: (any Hashable & Sendable).self) }
        if case let .id(id, _) = place { return unsafeBitCast(id.anyValue, to: (any Hashable & Sendable).self) }
        return nil
    }

    public func viewID<T>(type: T.Type) -> T? where T: Hashable, T: Sendable { viewID as? T }

    private mutating func ask(_ place: Where) {
        self.place = place
        wish += 1
        seen = nil
        byUser = false
    }

    public mutating func scrollTo(id: some Hashable & Sendable, anchor: UnitPoint? = nil) { ask(.id(AnyHashable2(id), anchor)) }
    public mutating func scrollTo(edge: Edge) { ask(.edge(edge)) }
    public mutating func scrollTo(point: CGPoint) { ask(.point(x: point.x, y: point.y)) }
    public mutating func scrollTo(x: CGFloat, y: CGFloat) { ask(.point(x: x, y: y)) }
    public mutating func scrollTo(x: CGFloat) { ask(.point(x: x, y: nil)) }
    public mutating func scrollTo(y: CGFloat) { ask(.point(x: nil, y: y)) }
}

extension View {
    /// The id of the view at the start (or the anchor) of the scroll view in here; setting it scrolls there.
    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func scrollPosition(id: Binding<(some Hashable)?>, anchor: UnitPoint? = nil) -> some View {
        modifier(ScrollPositionID(id: id, anchor: anchor))
    }

    @available(OpenSwiftUI_v6_0, *)
    nonisolated public func scrollPosition(_ position: Binding<ScrollPosition>, anchor: UnitPoint? = nil) -> some View {
        modifier(ScrollPositionValue(position: position, anchor: anchor))
    }
}

private struct ScrollPositionID<ID: Hashable>: ViewModifier {
    var id: Binding<ID?>
    var anchor: UnitPoint?
    @State private var targets = ScrollTargets()
    @State private var known = Known()

    final class Known {
        var id: ID?
        var started = false
    }

    nonisolated init(id: Binding<ID?>, anchor: UnitPoint?) {
        self.id = id
        self.anchor = anchor
    }

    func body(content: Content) -> some View {
        let wanted = id.wrappedValue
        if !known.started || wanted != known.id {
            known.started = true
            known.id = wanted
            if let wanted { targets.scroll(to: wanted, anchor: anchor) }
        }
        return content
            .environment(\.scrollTargets, targets)
            .transformEnvironment(\.scrollConfiguration) { [targets, known, id, anchor] in
                $0.observers.append(ScrollObserver(targets: targets) { tracker in
                    let seen = tracker.visible, at = anchor ?? .topLeading
                    let point = CGPoint(x: seen.minX + seen.width * at.x + (at.x == 0 ? 1 : at.x == 1 ? -1 : 0), y: seen.minY + seen.height * at.y + (at.y == 0 ? 1 : at.y == 1 ? -1 : 0))
                    guard let new = targets.id(as: ID.self, at: point), new != known.id else { return }
                    known.id = new
                    id.wrappedValue = new
                })
            }
    }
}

@available(OpenSwiftUI_v6_0, *)
private struct ScrollPositionValue: ViewModifier {
    var position: Binding<ScrollPosition>
    var anchor: UnitPoint?
    @State private var targets = ScrollTargets()
    @State private var known = Known()

    final class Known {
        var wish: (Int, ScrollPosition.Where)?
        weak var tracker: ScrollTracker?
        var pending: ScrollPosition.Where?

        func go(_ place: ScrollPosition.Where) {
            guard let tracker, let scroller = tracker.scroller else { pending = place; return }
            let size = tracker.contentSize, seen = tracker.visible
            var rect = seen
            switch place {
            case let .edge(edge):
                switch edge {
                case .top: rect.origin.y = 0
                case .leading: rect.origin.x = 0
                case .bottom: rect.origin.y = size.height - seen.height
                case .trailing: rect.origin.x = size.width - seen.width
                }
            case let .point(x, y):
                rect.origin.x = x ?? rect.origin.x
                rect.origin.y = y ?? rect.origin.y
            default: return
            }
            scroller.scroll(to: rect, anchor: .topLeading)
        }
    }

    nonisolated init(position: Binding<ScrollPosition>, anchor: UnitPoint?) {
        self.position = position
        self.anchor = anchor
    }

    func body(content: Content) -> some View {
        let now = position.wrappedValue
        if known.wish.map({ $0.0 != now.wish || !now.byUser && $0.1 != now.place }) ?? true {
            known.wish = (now.wish, now.place)
            if case let .id(id, own) = now.place {
                targets.scrollToAny(id, anchor: own ?? anchor)
            } else {
                DispatchQueue.main.async { [known] in known.go(now.place) }
            }
        }
        return content
            .environment(\.scrollTargets, targets)
            .transformEnvironment(\.scrollConfiguration) { [targets, known] in
                $0.observers.append(ScrollObserver(targets: targets) { tracker in
                    known.tracker = tracker
                    if let place = known.pending {
                        known.pending = nil
                        DispatchQueue.main.async { known.go(place) }
                    }
                })
            }
    }
}

extension ScrollTargets {
    func scrollToAny(_ id: AnyHashable2, anchor: UnitPoint?) {
        func go<ID: Hashable>(_ id: ID) { scroll(to: id, anchor: anchor) }
        go(id.anyValue)
    }
}

// MARK: - Hearing of the scrolling

@available(OpenSwiftUI_v6_0, *)
extension View {
    nonisolated public func onScrollGeometryChange<T>(
        for type: T.Type, of transform: @escaping (ScrollGeometry) -> T, action: @escaping (_ oldValue: T, _ newValue: T) -> Void
    ) -> some View where T: Equatable {
        modifier(ScrollGeometryReader(transform: transform, action: action))
    }

    nonisolated public func onScrollPhaseChange(_ action: @escaping (_ oldPhase: ScrollPhase, _ newPhase: ScrollPhase) -> Void) -> some View { self }

    nonisolated public func onScrollPhaseChange(
        _ action: @escaping (_ oldPhase: ScrollPhase, _ newPhase: ScrollPhase, _ context: ScrollPhaseChangeContext) -> Void
    ) -> some View { self }
}

@available(OpenSwiftUI_v6_0, *)
public enum ScrollPhase: Equatable, Sendable {
    case idle, tracking, interacting, decelerating, animating

    public var isScrolling: Bool { self != .idle }
}

@available(OpenSwiftUI_v6_0, *)
public struct ScrollPhaseChangeContext {
    public var geometry: ScrollGeometry
    public var velocity: CGVector?
}

private struct ScrollGeometryReader<T: Equatable>: ViewModifier {
    var transform: (ScrollGeometry) -> T
    var action: (T, T) -> Void
    @State private var last = Last()

    final class Last { var value: T? }

    nonisolated init(transform: @escaping (ScrollGeometry) -> T, action: @escaping (T, T) -> Void) {
        self.transform = transform
        self.action = action
    }

    func body(content: Content) -> some View {
        content.transformEnvironment(\.scrollConfiguration) { [last, transform, action] in
            $0.observers.append(ScrollObserver(targets: nil) { tracker in
                let new = transform(tracker.geometry)
                guard new != last.value else { return }
                let old = last.value ?? new
                last.value = new
                action(old, new)
            })
        }
    }
}

// MARK: - Where scrolling comes to rest (a wheel and a trackpad stop where they stop)

@available(OpenSwiftUI_v5_0, *)
public protocol ScrollTargetBehavior {
    typealias TargetContext = ScrollTargetBehaviorContext
    func updateTarget(_ target: inout ScrollTarget, context: Self.TargetContext)
}

@available(OpenSwiftUI_v5_0, *)
@dynamicMemberLookup
public struct ScrollTargetBehaviorContext {
    public let originalTarget: ScrollTarget
    public let velocity: CGVector
    public let contentSize: CGSize
    public let containerSize: CGSize
    public let axes: Axis.Set
    var environment: EnvironmentValues

    public subscript<T>(dynamicMember keyPath: KeyPath<EnvironmentValues, T>) -> T { environment[keyPath: keyPath] }
}

@available(OpenSwiftUI_v5_0, *)
public struct PagingScrollTargetBehavior: ScrollTargetBehavior {
    public init() {}
    public func updateTarget(_ target: inout ScrollTarget, context: PagingScrollTargetBehavior.TargetContext) {}
}

@available(OpenSwiftUI_v5_0, *)
extension ScrollTargetBehavior where Self == PagingScrollTargetBehavior {
    public static var paging: PagingScrollTargetBehavior { .init() }
}

@available(OpenSwiftUI_v5_0, *)
public struct ViewAlignedScrollTargetBehavior: ScrollTargetBehavior {
    public struct LimitBehavior: Sendable {
        let number: Int
        public static var automatic: LimitBehavior { .init(number: 0) }
        public static var always: LimitBehavior { .init(number: 1) }
        public static var never: LimitBehavior { .init(number: 2) }
        public static var alwaysByFew: LimitBehavior { .init(number: 3) }
        public static var alwaysByOne: LimitBehavior { .init(number: 4) }
    }

    public init(limitBehavior: LimitBehavior = .automatic) {}
    public func updateTarget(_ target: inout ScrollTarget, context: ViewAlignedScrollTargetBehavior.TargetContext) {}
}

@available(OpenSwiftUI_v5_0, *)
extension ScrollTargetBehavior where Self == ViewAlignedScrollTargetBehavior {
    public static var viewAligned: ViewAlignedScrollTargetBehavior { .init() }
    public static func viewAligned(limitBehavior: ViewAlignedScrollTargetBehavior.LimitBehavior) -> Self { .init(limitBehavior: limitBehavior) }
}

@available(OpenSwiftUI_v5_0, *)
extension View {
    nonisolated public func scrollTargetBehavior(_ behavior: some ScrollTargetBehavior) -> some View { self }
    nonisolated public func scrollTargetLayout(isEnabled: Bool = true) -> some View { self }
    nonisolated public func scrollTarget(isEnabled: Bool = true) -> some View { self }
}

// MARK: - ScrollView

@available(OpenSwiftUI_v1_0, *)
public nonisolated struct ScrollView<Content: View>: View {
    public var content: Content
    public var axes: Axis.Set
    public var showsIndicators: Bool

    public init(_ axes: Axis.Set = .vertical, showsIndicators: Bool = true, @ViewBuilder content: () -> Content) {
        self.content = content()
        self.axes = axes
        self.showsIndicators = showsIndicators
    }

    @available(OpenSwiftUI_v4_0, *)
    @_disfavoredOverload
    public init(_ axes: Axis.Set = .vertical, @ViewBuilder content: () -> Content) {
        self.init(axes, showsIndicators: true, content: content)
    }

    @MainActor
    public var body: some View {
        AppKitScrollView(content: content, axes: axes, showsIndicators: showsIndicators)
    }
}

@available(*, unavailable)
extension ScrollView: Sendable {}

@available(OpenSwiftUI_v1_0, *)
private struct AppKitScrollView<Content: View>: NSViewRepresentable {
    var content: Content
    var axes: Axis.Set
    var showsIndicators: Bool

    func makeNSView(context: Context) -> ScrollViewport<Content> {
        let viewport = ScrollViewport(content: content)
        configure(viewport, environment: context.environment)
        return viewport
    }

    func updateNSView(_ viewport: ScrollViewport<Content>, context: Context) {
        viewport.host.rootView = content
        configure(viewport, environment: context.environment)
    }

    private func configure(_ viewport: ScrollViewport<Content>, environment: EnvironmentValues) {
        let configuration = environment.scrollConfiguration
        var inner = environment
        // Scroll views inside this one inherit the behavior only for the axes this one does not scroll.
        if axes.contains(.horizontal) { inner.scrollBounceBehavior.horizontal = .init() }
        if axes.contains(.vertical) { inner.scrollBounceBehavior.vertical = .init() }
        inner.scrollConfiguration = .init()
        inner.scrollTracker = viewport.tracker
        viewport.host.environmentOverride = inner
        viewport.flashesIndicatorsOnAppear = environment.flashScrollIndicatorsOnAppear
        viewport.bounceBehavior = environment.scrollBounceBehavior
        viewport.axes = axes
        viewport.margins = configuration.margins
        viewport.startsAt = configuration.startsAt
        viewport.observers = configuration.observers
        viewport.setClips(!configuration.unclipped)
        func shows(_ said: ScrollIndicatorVisibility) -> Bool { said == .automatic ? showsIndicators : said == .visible }
        viewport.hasHorizontalScroller = axes.contains(.horizontal) && shows(configuration.horizontalIndicators)
        viewport.hasVerticalScroller = axes.contains(.vertical) && shows(configuration.verticalIndicators)
        viewport.allowsScrolling = environment.scrollInputEnabled
        let visible = environment.scrollContentBackgroundVisibility == .visible
        if viewport.drawsBackground != visible { viewport.drawsBackground = visible }
        viewport.needsLayout = true
    }

    @available(OpenSwiftUI_v4_0, *)
    func sizeThatFits(_ proposal: ProposedViewSize, nsView: ScrollViewport<Content>, context: Context) -> CGSize? {
        nsView.viewportSize(width: proposal.width, height: proposal.height)
    }

    func _overrideSizeThatFits(_ size: inout CGSize, in proposal: _ProposedSize, nsView: ScrollViewport<Content>) {
        size = nsView.viewportSize(width: proposal.width, height: proposal.height)
    }
}

@available(OpenSwiftUI_v1_0, *)
private final class ScrollDocumentHost<Content: View>: NSHostingView<Content> {
    weak var viewport: ScrollViewport<Content>?

    override func invalidateIntrinsicContentSize() {
        super.invalidateIntrinsicContentSize()
        viewport?.contentNeedsLayout()
    }
}

@available(OpenSwiftUI_v1_0, *)
private final class ScrollViewport<Content: View>: NSScrollView, ScrollerView {
    let host: ScrollDocumentHost<Content>
    let tracker = ScrollTracker()
    var axes: Axis.Set = .vertical
    var bounceBehavior = ScrollBounceBehaviors()
    var margins = EdgeInsets()
    var startsAt: UnitPoint?
    var observers: [ScrollObserver] = [] {
        didSet { if !observers.isEmpty { tell() } }
    }
    private let clip = ScrollClipView(frame: .zero)
    private let document = ScrollDocumentView(frame: .zero)
    private var didFlashIndicators = false
    private var isLayingOutDocument = false
    private var started = false
    private var telling = false
    var flashesIndicatorsOnAppear = false

    var allowsScrolling: Bool {
        get { clip.allowsScrolling }
        set {
            clip.allowsScrolling = newValue
            reflectScrolledClipView(clip)
        }
    }

    init(content: Content) {
        host = ScrollDocumentHost(rootView: content)
        super.init(frame: .zero)
        borderType = .noBorder
        autohidesScrollers = true
        contentView = clip
        drawsBackground = false
        document.addSubview(host)
        documentView = document
        host.viewport = self
        tracker.scroller = self
        clip.moved = { [weak self] in self?.scrolled() }
    }

    required init?(coder: NSCoder) { return nil }

    func setClips(_ clips: Bool) {
        guard clip.clipsToBounds != clips else { return }
        clip.clipsToBounds = clips
    }

    // MARK: What is seen

    private func scrolled() {
        let size = CGSize(width: host.frame.width, height: host.frame.height)
        tracker.insets = margins
        tracker.moved(to: clip.bounds.offsetBy(dx: -host.frame.minX, dy: -host.frame.minY), of: size)
        tell()
    }

    /// Observers may change the state of the program, which must not happen while views are laid out.
    private func tell() {
        guard !observers.isEmpty, !telling else { return }
        telling = true
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            telling = false
            guard !clip.bounds.isEmpty else { return }
            Update.dispatchImmediately(reason: nil) {
                for observer in self.observers { observer.changed(self.tracker) }
            }
        }
    }

    func scroll(by distance: CGVector) {
        layoutSubtreeIfNeeded()
        let seen = clip.bounds, whole = document.frame.size
        let to = CGPoint(x: max(0, min(seen.minX + distance.dx, whole.width - seen.width)), y: max(0, min(seen.minY + distance.dy, whole.height - seen.height)))
        guard to != seen.origin else { return }
        clip.setBoundsOrigin(to)
        reflectScrolledClipView(clip)
        scrolled()
    }

    func scroll(to rect: CGRect, anchor: UnitPoint?) {
        layoutSubtreeIfNeeded()
        let seen = clip.bounds, whole = document.frame.size
        var to = seen.origin
        if let anchor {
            if axes.contains(.horizontal) { to.x = rect.minX + (rect.width - seen.width) * anchor.x }
            if axes.contains(.vertical) { to.y = rect.minY + (rect.height - seen.height) * anchor.y }
        } else {                                             // as little as shows all of it
            if axes.contains(.horizontal) { to.x = min(max(to.x, rect.maxX - seen.width), rect.minX) }
            if axes.contains(.vertical) { to.y = min(max(to.y, rect.maxY - seen.height), rect.minY) }
        }
        to.x = max(0, min(to.x, whole.width - seen.width))
        to.y = max(0, min(to.y, whole.height - seen.height))
        guard to != seen.origin else { return }
        clip.setBoundsOrigin(to)
        reflectScrolledClipView(clip)
        scrolled()
    }

    // MARK: Layout

    private func measure(width: CGFloat?, height: CGFloat?) -> CGSize {
        let across = margins.leading + margins.trailing, down = margins.top + margins.bottom
        let size = host.sizeThatFits(_ProposedSize(
            width: axes.contains(.horizontal) ? nil : width.map { max(0, $0 - across) },
            height: axes.contains(.vertical) ? nil : height.map { max(0, $0 - down) }
        ))
        return CGSize(width: size.width + across, height: size.height + down)
    }

    func viewportSize(width: CGFloat?, height: CGFloat?) -> CGSize {
        if let width, let height { return CGSize(width: width, height: height) }
        let measured = measure(width: width, height: height)
        return CGSize(width: width ?? measured.width, height: height ?? measured.height)
    }

    override func layout() {
        super.layout()
        let visible = clip.bounds.size
        if layoutDocument(in: visible) {
            // A newly visible scroller takes space from the clip view.
            tile()
            let tiled = clip.bounds.size
            if tiled != visible { _ = layoutDocument(in: tiled) }
        }
        if !started, !clip.bounds.isEmpty {
            started = true
            if let startsAt {
                let whole = document.frame.size, seen = clip.bounds.size
                clip.setBoundsOrigin(CGPoint(x: max(0, whole.width - seen.width) * startsAt.x, y: max(0, whole.height - seen.height) * startsAt.y))
                reflectScrolledClipView(clip)
            }
        }
        scrolled()
        flashIndicatorsAfterLayout()
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        didFlashIndicators = false
        needsLayout = true
    }

    private func flashIndicatorsAfterLayout() {
        guard flashesIndicatorsOnAppear, !didFlashIndicators, window != nil,
              !clip.bounds.isEmpty, hasVerticalScroller || hasHorizontalScroller else { return }
        didFlashIndicators = true
        flashScrollers()
    }

    func contentNeedsLayout() {
        guard !isLayingOutDocument else { return }
        needsLayout = true
    }

    private func layoutDocument(in visible: CGSize) -> Bool {
        isLayingOutDocument = true
        defer { isLayingOutDocument = false }
        let measured = measure(width: visible.width, height: visible.height)
        let content = CGSize(
            width: axes.contains(.horizontal) && measured.width.isFinite ? max(0, measured.width) : visible.width,
            height: axes.contains(.vertical) && measured.height.isFinite ? max(0, measured.height) : visible.height
        )
        let place = CGRect(x: margins.leading, y: margins.top, width: max(0, content.width - margins.leading - margins.trailing),
                           height: max(0, content.height - margins.top - margins.bottom))
        if host.frame != place { host.frame = place }
        horizontalScrollElasticity = !axes.contains(.horizontal) ? .automatic : bounceBehavior.horizontal
            .elasticity(contentLength: content.width, visibleLength: visible.width)
        verticalScrollElasticity = !axes.contains(.vertical) ? .automatic : bounceBehavior.vertical
            .elasticity(contentLength: content.height, visibleLength: visible.height)
        let size = CGSize(width: max(visible.width, content.width), height: max(visible.height, content.height))
        guard document.frame.size != size else { return false }
        document.setFrameSize(size)
        reflectScrolledClipView(clip)
        return true
    }

    override func reflectScrolledClipView(_ clipView: NSClipView) {
        super.reflectScrolledClipView(clipView)
        if !allowsScrolling {
            horizontalScroller?.isEnabled = false
            verticalScroller?.isEnabled = false
        }
    }

    override func scrollWheel(with event: NSEvent) {
        if allowsScrolling {
            super.scrollWheel(with: event)
        } else {
            nextResponder?.scrollWheel(with: event)
        }
    }
}

private final class ScrollDocumentView: NSView {
    override var isFlipped: Bool { true }
}

private final class ScrollClipView: NSClipView {
    var allowsScrolling = true
    var moved: () -> Void = {}

    override func scroll(to point: NSPoint) {
        super.scroll(to: allowsScrolling ? point : bounds.origin)
    }

    override func setBoundsOrigin(_ origin: NSPoint) {
        super.setBoundsOrigin(origin)
        moved()
    }
}

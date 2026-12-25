//
//  LazyStacks.swift: stacks that make only the rows near the seen part of the scroll view around them. (mactowin)
//
//  LazyList holds what is known of the rows: the lengths of those that were made once, and a guess for the others.
//

public import OpenCoreGraphicsShims
import AppKit
import OpenAttributeGraphShims

@available(OpenSwiftUI_v2_0, *)
public struct LazyVStack<Content>: View where Content: View {
    private let alignment: HorizontalAlignment
    private let spacing: CGFloat?
    private let pinnedViews: PinnedScrollableViews
    private let content: Content

    nonisolated public init(
        alignment: HorizontalAlignment = .center, spacing: CGFloat? = nil, pinnedViews: PinnedScrollableViews = .init(),
        @ViewBuilder content: () -> Content
    ) {
        self.alignment = alignment
        self.spacing = spacing
        self.pinnedViews = pinnedViews
        self.content = content()
    }

    public var body: some View {
        let root = LazyStackRoot(axis: .vertical, alignment: Alignment(horizontal: alignment, vertical: .center), spacing: spacing ?? 8, pinned: pinnedViews)
        if pinnedViews.isEmpty {
            _VariadicView.Tree(root) { content }
        } else {
            _VariadicView.Tree(PinnedLazyStackRoot(root: root)) { content }
        }
    }
}

@available(*, unavailable)
extension LazyVStack: Sendable {}

@available(OpenSwiftUI_v2_0, *)
public struct LazyHStack<Content>: View where Content: View {
    private let alignment: VerticalAlignment
    private let spacing: CGFloat?
    private let pinnedViews: PinnedScrollableViews
    private let content: Content

    nonisolated public init(
        alignment: VerticalAlignment = .center, spacing: CGFloat? = nil, pinnedViews: PinnedScrollableViews = .init(),
        @ViewBuilder content: () -> Content
    ) {
        self.alignment = alignment
        self.spacing = spacing
        self.pinnedViews = pinnedViews
        self.content = content()
    }

    public var body: some View {
        let root = LazyStackRoot(axis: .horizontal, alignment: Alignment(horizontal: .center, vertical: alignment), spacing: spacing ?? 8, pinned: pinnedViews)
        if pinnedViews.isEmpty {
            _VariadicView.Tree(root) { content }
        } else {
            _VariadicView.Tree(PinnedLazyStackRoot(root: root)) { content }
        }
    }
}

@available(*, unavailable)
extension LazyHStack: Sendable {}

// MARK: - The rows

struct LazyStackRoot: _VariadicView.UnaryViewRoot {
    var axis: Axis
    var alignment: Alignment
    var spacing: CGFloat
    var pinned: PinnedScrollableViews

    func body(children: _VariadicView.Children) -> some View {
        LazyRowsView(axis: axis, alignment: alignment, spacing: spacing, pinned: pinned, children: children) { row, _ in row }
    }
}

/// With pinned headers: the rows have to say which of them are headers.
struct PinnedLazyStackRoot: _VariadicView.UnaryViewRoot {
    static var _viewListOptions: Int { _ViewListInputs.Options.requiresNonEmptyGroupParent.rawValue }

    var root: LazyStackRoot

    func body(children: _VariadicView.Children) -> some View {
        LazyRowsView(axis: root.axis, alignment: root.alignment, spacing: root.spacing, pinned: root.pinned, children: children,
                     picked: children.indices.filter { !children[$0][IsEmptyViewTraitKey.self] }) { row, _ in row }
    }
}

/// Rows of which only some are there. (Lists show theirs with it too, dressed by `dress`.)
struct LazyRowsView<Row: View>: View {
    typealias Child = _VariadicView.Children.Element

    var axis: Axis
    var alignment: Alignment
    var spacing: CGFloat
    var pinned: PinnedScrollableViews
    var children: _VariadicView.Children
    /// Those of the children that are rows (nil: all).
    var picked: [Int]?
    var dress: (Child, Int) -> Row
    @State private var list = LazyList()
    @State private var turn = 0
    @Environment(\.scrollTracker) private var tracker
    @Environment(\.scrollTargets) private var targets

    init(axis: Axis, alignment: Alignment, spacing: CGFloat, pinned: PinnedScrollableViews, children: _VariadicView.Children, picked: [Int]? = nil,
         @ViewBuilder dress: @escaping (Child, Int) -> Row) {
        self.axis = axis
        self.alignment = alignment
        self.spacing = spacing
        self.pinned = pinned
        self.children = children
        self.picked = picked
        self.dress = dress
    }

    private struct Made: Identifiable {
        struct ID: Hashable { let child: AnyHashable; let nth: Int }
        let id: ID
        let child: Child
        let index: Int
    }

    var body: some View {
        _ = turn
        list.axis = axis
        list.spacing = spacing
        list.pins = pinned.contains(.sectionHeaders)
        list.renew = { turn += 1 }
        list.update(children, picked, tracker: tracker, targets: targets)
        var seen: [AnyHashable: Int] = [:]
        let made = list.choose().map { index -> Made in
            let child = children[picked?[index] ?? index], id = child.id, nth = seen[id, default: 0]
            seen[id] = nth + 1
            return Made(id: .init(child: id, nth: nth), child: child, index: index)
        }
        return _VariadicView.Tree(_LayoutRoot(LazyRowsLayout(list: list, alignment: alignment, made: made.map(\.index), version: list.version))) {
            ForEach(made) { row in
                dress(row.child, row.index).zIndex(list.pins && list.headers.contains(row.index) ? 1 : 0)
            }
        }
        .background(GeometryReader { place in
            Color.clear.onChangeOfPlace(place.rect(CGRect(origin: .zero, size: place.size), in: .id(hostingViewCoordinateSpace))) { list.moved(to: $0) }
        })
    }
}

extension View {
    /// Says where a view is, whenever that changes, outside of the update.
    fileprivate func onChangeOfPlace(_ place: CGRect, _ action: @escaping (CGRect) -> Void) -> some View {
        onAppear { action(place) }.onChange(of: place) { _, new in action(new) }
    }
}

final class LazyList: LazyRows {
    var axis: Axis = .vertical
    var spacing: CGFloat = 0
    var pins = false
    var renew: () -> Void = {}
    private(set) var headers: [Int] = []
    /// Changes when rows are to be placed anew although they are the same.
    private(set) var version = 0
    private var children: _VariadicView.Children?
    private var picked: [Int]?
    private var count = 0
    private var ids: [Int: AnyHashable] = [:]             // of the measured rows
    private var lengths: [CGFloat?] = []
    private var across: CGFloat = -1                      // for which width the lengths are
    private var sum: CGFloat = 0, measured = 0
    private var guessed: CGFloat?
    private var shift: CGFloat = 0                        // by how much rows above what is seen turned out longer
    private var starts: [CGFloat] = []
    private var origin: CGPoint = .zero
    private var chosen: Range<Int> = 0..<0
    private weak var tracker: ScrollTracker?
    private var asked = false

    deinit { tracker?.unfollow(self) }

    // MARK: What there is

    func update(_ children: _VariadicView.Children, _ picked: [Int]?, tracker: ScrollTracker?, targets: ScrollTargets?) {
        if self.tracker !== tracker {
            self.tracker?.unfollow(self)
            self.tracker = tracker
            tracker?.follow(self) { [weak self] in self?.scrolled() }
        }
        targets?.add(self)
        let old = count
        self.children = children
        self.picked = picked
        count = picked?.count ?? children.count
        func child(_ i: Int) -> _VariadicView.Children.Element { children[picked?[i] ?? i] }
        if count != old || ids.contains(where: { $0.key >= count || child($0.key).id != $0.value }) {
            // rows came, went or moved: those measured keep their lengths
            let known = Dictionary(ids.compactMap { at, id in at < lengths.count ? lengths[at].map { (id, $0) } : nil }, uniquingKeysWith: { a, _ in a })
            lengths = Array(repeating: nil, count: count)
            ids = [:]
            sum = 0
            measured = 0
            if !known.isEmpty {
                for i in 0..<count {
                    let id = child(i).id
                    if let length = known[id] { note(i, length, id) }
                }
            }
            starts = []
        }
        headers = pins ? (0..<count).filter { child($0)[IsSectionHeaderTraitKey.self] } : []
    }

    private func note(_ index: Int, _ length: CGFloat, _ id: AnyHashable) {
        if let old = lengths[index] { sum -= old } else { measured += 1 }
        lengths[index] = length
        ids[index] = id
        sum += length
    }

    /// How long a row is thought to be before it is made: what the first ones were. (It stays so: else each row measured would move all
    /// that follow.)
    private var guess: CGFloat { guessed ?? 20 }

    var total: CGFloat {
        count == 0 ? 0 : sum + CGFloat(count - measured) * guess + spacing * CGFloat(count - 1)
    }

    /// Where the rows start, and in the end where the last one ends.
    private func places() -> [CGFloat] {
        if starts.count == count + 1 { return starts }
        var out: [CGFloat] = [], at: CGFloat = 0
        let guess = guess
        out.reserveCapacity(count + 1)
        for length in lengths {
            out.append(at)
            at += (length ?? guess) + spacing
        }
        out.append(max(0, at - spacing))
        starts = out
        return out
    }

    func start(_ index: Int) -> CGFloat { places()[index] }

    // MARK: What is to be there

    /// The seen part, along the axis, as this list counts.
    private var seen: ClosedRange<CGFloat>? {
        guard let tracker else { return nil }
        let part = tracker.visible
        let from = axis == .vertical ? part.minY - origin.y : part.minX - origin.x
        let long = axis == .vertical ? part.height : part.width
        return from...(from + long)
    }

    private func index(at place: CGFloat) -> Int {
        let starts = places()
        var low = 0, high = max(0, count - 1)
        while low < high {
            let middle = (low + high + 1) / 2
            if starts[middle] <= place { low = middle } else { high = middle - 1 }
        }
        return low
    }

    func choose() -> [Int] {
        guard count > 0 else {
            chosen = 0..<0
            return []
        }
        guard let seen else {                                // in no scroll view: all
            chosen = 0..<count
            return Array(chosen)
        }
        let long = max(seen.upperBound - seen.lowerBound, 1)
        if long <= 1 {                                       // not laid out yet
            chosen = 0..<min(count, 24)
        } else if !covers(seen) || chosen.upperBound > count {
            let from = index(at: seen.lowerBound - long / 2), to = index(at: seen.upperBound + long / 2)
            chosen = from..<min(count, to + 1)
        }
        guard pins, let header = headers.last(where: { $0 < chosen.lowerBound }) else { return Array(chosen) }
        return [header] + Array(chosen)
    }

    private func covers(_ seen: ClosedRange<CGFloat>) -> Bool {
        guard !chosen.isEmpty, chosen.upperBound <= count else { return false }
        let starts = places()
        return (chosen.lowerBound == 0 || starts[chosen.lowerBound] <= seen.lowerBound) &&
            (chosen.upperBound == count || starts[chosen.upperBound] >= seen.upperBound)
    }

    private func scrolled() {
        guard let seen, seen.upperBound - seen.lowerBound > 1 else { return }
        if pins { version += 1 }
        if pins || !covers(seen) { askForMore() }
    }

    private func askForMore() {
        guard !asked else { return }
        asked = true
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            asked = false
            Update.dispatchImmediately(reason: nil) { self.renew() }
        }
    }

    func moved(to place: CGRect) {
        guard place.origin != origin else { return }
        origin = place.origin
        scrolled()
    }

    // MARK: Layout

    func measure(_ made: [Int], across width: CGFloat?, _ subviews: LayoutSubviews) {
        let key = width ?? -2
        if abs(key - across) > 0.01 {                        // another width: other lengths (the old ones stay as guesses)
            across = key
            ids = ids.filter { $0.key < count }
        }
        var changed = false
        let before = guessed != nil && lengths.count == count ? places() : [], top = seen?.lowerBound ?? 0
        for (index, view) in zip(made, subviews) where index < count {
            let size = view.sizeThatFits(axis == .vertical ? ProposedViewSize(width: width, height: nil) : ProposedViewSize(width: nil, height: width))
            let length = axis == .vertical ? size.height : size.width
            if lengths[index] != length, let children {
                if !before.isEmpty, top > 0.5, before[index] + (lengths[index] ?? guess) <= top + 0.5 { shift += length - (lengths[index] ?? guess) }
                note(index, length, children[picked?[index] ?? index].id)
                changed = true
            }
        }
        guard changed else { return }
        starts = []
        if guessed == nil { guessed = sum / CGFloat(measured) }
        guard shift != 0 else { return }
        DispatchQueue.main.async { [weak self] in            // what is seen stays where it is
            guard let self, shift != 0 else { return }
            let by = shift
            shift = 0
            tracker?.scroller?.scroll(by: axis == .vertical ? CGVector(dx: 0, dy: by) : CGVector(dx: by, dy: 0))
        }
    }

    func placed() {
        if let seen, seen.upperBound - seen.lowerBound > 1, !covers(seen) { askForMore() }
    }

    /// Where a header stays while its section is seen.
    func pinnedStart(_ index: Int, length: CGFloat) -> CGFloat {
        let own = start(index)
        guard pins, let seen, let at = headers.firstIndex(of: index), seen.lowerBound > own else { return own }
        let end = at + 1 < headers.count ? start(headers[at + 1]) - spacing : total
        return max(own, min(seen.lowerBound, end - length))
    }

    // MARK: Looking for a row

    private func rect(_ index: Int) -> CGRect {
        let starts = places(), from = starts[index], length = lengths[index] ?? guess
        return axis == .vertical ? CGRect(x: origin.x, y: origin.y + from, width: max(across, 0), height: length)
            : CGRect(x: origin.x + from, y: origin.y, width: length, height: max(across, 0))
    }

    func place<ID: Hashable>(of id: ID) -> (CGRect, any ScrollerView)? {
        guard let children, let tracker, let scroller = tracker.scroller else { return nil }
        for i in 0..<count {
            let child = children[picked?[i] ?? i]
            if child.id(as: ID.self) == id || child.id == AnyHashable(id) { return (rect(i), scroller) }
        }
        return nil
    }

    func id<ID: Hashable>(as type: ID.Type, at point: CGPoint) -> ID? {
        guard let children, count > 0 else { return nil }
        let index = index(at: axis == .vertical ? point.y - origin.y : point.x - origin.x)
        return children[picked?[index] ?? index].id(as: type)
    }
}

struct LazyRowsLayout: Layout {
    var list: LazyList
    var alignment: Alignment
    var made: [Int]
    var version: Int

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let vertical = list.axis == .vertical
        var across = vertical ? proposal.width : proposal.height
        if let a = across, !a.isFinite { across = nil }
        list.measure(made, across: across, subviews)
        let width = across ?? subviews.reduce(0) {
            let size = $1.sizeThatFits(.unspecified)
            return max($0, vertical ? size.width : size.height)
        }
        return vertical ? CGSize(width: width, height: list.total) : CGSize(width: list.total, height: width)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let vertical = list.axis == .vertical
        let across = vertical ? bounds.width : bounds.height
        list.measure(made, across: across, subviews)
        let around = ViewDimensions(guideComputer: .defaultValue, size: bounds.size, proposal: _ProposedSize(bounds.size))
        for (index, view) in zip(made, subviews) {
            let offered = vertical ? ProposedViewSize(width: across, height: nil) : ProposedViewSize(width: nil, height: across)
            let size = view.dimensions(in: offered)
            let along = list.pinnedStart(index, length: vertical ? size.height : size.width)
            let point = vertical
                ? CGPoint(x: bounds.minX + around[alignment.horizontal] - size[alignment.horizontal], y: bounds.minY + along)
                : CGPoint(x: bounds.minX + along, y: bounds.minY + around[alignment.vertical] - size[alignment.vertical])
            view.place(at: point, anchor: .topLeading, proposal: offered)
        }
        list.placed()
    }
}

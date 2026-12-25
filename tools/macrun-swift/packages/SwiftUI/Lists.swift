//
//  Lists.swift: lists as macOS shows them. Their rows are made as they come into sight. (mactowin)
//
//  replaces: AppKitList.swift
//

public import AppKit
import Foundation

@available(OpenSwiftUI_v1_0, *)
public nonisolated struct List<SelectionValue: Hashable, Content: View>: View {
    private let selection: ListSelection<SelectionValue>
    private let content: Content

    init(selection: ListSelection<SelectionValue>, content: Content) {
        self.selection = selection
        self.content = content
    }

    init(selection: ListSelection<SelectionValue>, @ViewBuilder content: () -> Content) { self.init(selection: selection, content: content()) }

    public init(selection: Binding<Set<SelectionValue>>?, @ViewBuilder content: () -> Content) {
        self.init(selection: selection.map(ListSelection.set) ?? .unselectable, content: content())
    }

    public init(selection: Binding<SelectionValue?>?, @ViewBuilder content: () -> Content) {
        self.init(selection: selection.map(ListSelection.optional) ?? .unselectable, content: content())
    }

    @available(OpenSwiftUI_v4_0, *)
    @_disfavoredOverload
    public init(selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content) {
        self.init(selection: .required(selection), content: content())
    }

    @MainActor
    public var body: some View {
        ListFrame {
            _VariadicView.Tree(ListRoot(selection: selection)) { content.styleContext(ContentListStyleContext()) }
        }
    }
}

@available(*, unavailable)
extension List: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension List where SelectionValue == Never {
    nonisolated public init(@ViewBuilder content: () -> Content) {
        self.init(selection: .unselectable, content: content())
    }

    nonisolated public init<Data, RowContent>(
        _ data: Data, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == ForEach<Data, Data.Element.ID, RowContent>, Data: RandomAccessCollection, RowContent: View, Data.Element: Identifiable {
        self.init(selection: .unselectable, content: ForEach(data, content: rowContent))
    }

    nonisolated public init<Data, ID, RowContent>(
        _ data: Data, id: KeyPath<Data.Element, ID>, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == ForEach<Data, ID, RowContent>, Data: RandomAccessCollection, ID: Hashable, RowContent: View {
        self.init(selection: .unselectable, content: ForEach(data, id: id, content: rowContent))
    }

    nonisolated public init<RowContent>(
        _ data: Range<Int>, @ViewBuilder rowContent: @escaping (Int) -> RowContent
    ) where Content == ForEach<Range<Int>, Int, HStack<RowContent>>, RowContent: View {
        self.init(selection: .unselectable, content: ForEach(data) { i in HStack { rowContent(i) } })
    }

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public init<Data, RowContent>(
        _ data: Data, children: KeyPath<Data.Element, Data?>, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == OutlineGroup<Data, Data.Element.ID, RowContent, RowContent, DisclosureGroup<RowContent, OutlineSubgroupChildren>>,
        Data: RandomAccessCollection, RowContent: View, Data.Element: Identifiable {
        self.init(selection: .unselectable, content: OutlineGroup(data, children: children, content: rowContent))
    }

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public init<Data, ID, RowContent>(
        _ data: Data, id: KeyPath<Data.Element, ID>, children: KeyPath<Data.Element, Data?>, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == OutlineGroup<Data, ID, RowContent, RowContent, DisclosureGroup<RowContent, OutlineSubgroupChildren>>,
        Data: RandomAccessCollection, ID: Hashable, RowContent: View {
        self.init(selection: .unselectable, content: OutlineGroup(data, id: id, children: children, content: rowContent))
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public init<Data, RowContent>(
        _ data: Binding<Data>, @ViewBuilder rowContent: @escaping (Binding<Data.Element>) -> RowContent
    ) where Content == ForEach<LazyMapSequence<Data.Indices, (Data.Index, Data.Element.ID)>, Data.Element.ID, RowContent>,
        Data: MutableCollection, Data: RandomAccessCollection, RowContent: View, Data.Element: Identifiable, Data.Index: Hashable {
        self.init(selection: .unselectable, content: ForEach(data, content: rowContent))
    }
}

@available(OpenSwiftUI_v1_0, *)
extension List {
    nonisolated public init<Data, RowContent>(
        _ data: Data, selection: Binding<Set<SelectionValue>>?, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == ForEach<Data, Data.Element.ID, RowContent>, Data: RandomAccessCollection, RowContent: View, Data.Element: Identifiable {
        self.init(selection: selection) { ForEach(data, content: rowContent) }
    }

    nonisolated public init<Data, RowContent>(
        _ data: Data, selection: Binding<SelectionValue?>?, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == ForEach<Data, Data.Element.ID, RowContent>, Data: RandomAccessCollection, RowContent: View, Data.Element: Identifiable {
        self.init(selection: selection) { ForEach(data, content: rowContent) }
    }

    nonisolated public init<Data, ID, RowContent>(
        _ data: Data, id: KeyPath<Data.Element, ID>, selection: Binding<Set<SelectionValue>>?, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == ForEach<Data, ID, RowContent>, Data: RandomAccessCollection, ID: Hashable, RowContent: View {
        self.init(selection: selection) { ForEach(data, id: id, content: rowContent) }
    }

    nonisolated public init<Data, ID, RowContent>(
        _ data: Data, id: KeyPath<Data.Element, ID>, selection: Binding<SelectionValue?>?, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == ForEach<Data, ID, RowContent>, Data: RandomAccessCollection, ID: Hashable, RowContent: View {
        self.init(selection: selection) { ForEach(data, id: id, content: rowContent) }
    }

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public init<Data, RowContent>(
        _ data: Data, children: KeyPath<Data.Element, Data?>, selection: Binding<Set<SelectionValue>>?, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == OutlineGroup<Data, Data.Element.ID, RowContent, RowContent, DisclosureGroup<RowContent, OutlineSubgroupChildren>>,
        Data: RandomAccessCollection, RowContent: View, Data.Element: Identifiable {
        self.init(selection: selection) { OutlineGroup(data, children: children, content: rowContent) }
    }

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public init<Data, RowContent>(
        _ data: Data, children: KeyPath<Data.Element, Data?>, selection: Binding<SelectionValue?>?, @ViewBuilder rowContent: @escaping (Data.Element) -> RowContent
    ) where Content == OutlineGroup<Data, Data.Element.ID, RowContent, RowContent, DisclosureGroup<RowContent, OutlineSubgroupChildren>>,
        Data: RandomAccessCollection, RowContent: View, Data.Element: Identifiable {
        self.init(selection: selection) { OutlineGroup(data, children: children, content: rowContent) }
    }
}

// MARK: - The frame around the rows

private struct ListFrame<Rows: View>: View {
    @Environment(\.appKitListStyle) private var style
    @Environment(\.scrollContentBackgroundVisibility) private var background
    var rows: Rows

    nonisolated init(@ViewBuilder rows: () -> Rows) { self.rows = rows() }

    var body: some View {
        let shows = style.appearance != .sidebar && background != .hidden
        if style.appearance == .bordered {
            // The padding keeps the rows and the platform viewport off the border.
            ScrollView { rows }
                .background(shows ? Color(nsColor: .textBackgroundColor) : .clear)
                .padding(1)
                .border(Color(nsColor: .separatorColor), width: 1)
        } else {
            ScrollView { rows }.background(shows ? Color(nsColor: .textBackgroundColor) : .clear)
        }
    }
}

// MARK: - The rows

private struct ListRoot<Value: Hashable>: _VariadicView.UnaryViewRoot {
    static var _viewListOptions: Int { _ViewListInputs.Options.requiresNonEmptyGroupParent.rawValue }

    let selection: ListSelection<Value>

    func body(children: _VariadicView.Children) -> some View {
        ListRows(selection: selection, children: children)
    }
}

/// What the rows of a list share while it is there.
private final class ListState<Value: Hashable> {
    var anchor: Value?
    /// The row whose link was followed last, in a list without a selection.
    var followed: AnyHashable?
    /// The rows that can be chosen, in order, read out when somebody clicks.
    var values: () -> [Value] = { [] }
    weak var keys: ListKeys.Area?
}

private struct ListRows<Value: Hashable>: View {
    typealias Child = _VariadicView.Children.Element

    @Environment(\.appKitListStyle) private var style
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.listContextMenu) private var contextMenu
    @State private var state = ListState<Value>()
    @State private var turn = 0
    let selection: ListSelection<Value>
    let children: _VariadicView.Children

    init(selection: ListSelection<Value>, children: _VariadicView.Children) {
        self.selection = selection
        self.children = children
    }

    /// The rows that are shown: without those of folded sections, and without places kept for headers that are not there.
    private var shown: [Int] {
        var out: [Int] = [], hides = false
        out.reserveCapacity(children.count)
        for i in children.indices {
            let child = children[i]
            if child[IsSectionHeaderTraitKey.self] { hides = child[SectionExpansionTraitKey.self]?.wrappedValue == false }
            else if hides { continue }
            if child[IsEmptyViewTraitKey.self] { continue }
            out.append(i)
        }
        return out
    }

    private static func value(of child: Child) -> Value? {
        if child[IsSectionHeaderTraitKey.self] || child[IsSectionFooterTraitKey.self] { return nil }
        switch child[TagValueTraitKey<Value>.self] {
        case let .tagged(tag): return tag
        case .untagged: return child.id(as: Value.self)
        }
    }

    var body: some View {
        _ = turn
        let shown = shown
        state.values = { shown.compactMap { Self.value(of: children[$0]) } }
        return LazyRowsView(axis: .vertical, alignment: .leading, spacing: 0, pinned: [], children: children, picked: shown) { child, index in
            row(child, index, last: index == shown.count - 1)
        }
        .padding(.vertical, style.appearance == .sidebar || style.appearance == .inset ? 5 : 0)
        .background(ListKeys(state: { state.keys = $0 }, pressed: pressed))
    }

    @ViewBuilder
    private func row(_ child: Child, _ index: Int, last: Bool) -> some View {
        if child[IsSectionHeaderTraitKey.self] {
            ListHeader(content: child, isExpanded: child[SectionExpansionTraitKey.self], first: index == 0, inset: inset)
        } else if child[IsSectionFooterTraitKey.self] {
            child.font(.caption).foregroundColor(.secondary)
                .padding(.horizontal, inset + 4).padding(.vertical, 4)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            let value = Self.value(of: child)
            let chosen = selection.isSelectable ? value.map { selection.contains($0) } ?? false : state.followed == child.id
            let action = child[ListRowActionTraitKey.self]
            let dressed = ListRowDress(content: child, chosen: chosen, index: index, last: last, inset: inset, insets: child[ListRowInsetsTraitKey.self],
                                       background: child[ListRowBackgroundTraitKey.self], separator: child[ListRowSeparatorTraitKey.self], badge: child[BadgeTraitKey.self], follows: action != nil)
            if isEnabled, value != nil && selection.isSelectable || action != nil {
                dressed.contentShape(Rectangle()).gesture(
                    SingleTapGesture<MouseEvent>()
                        .repeatCount(1)
                        .category(.select)
                        .requiredTapCount(1)
                        .onEnded { event in click(value, child.id, action, event) }
                )
                .modifier(ListRowMenu(menu: contextMenu, values: { values(clicked: value) }))
            } else {
                dressed.modifier(ListRowMenu(menu: contextMenu, values: { values(clicked: value) }))
            }
        }
    }

    private var inset: CGFloat {
        switch style.appearance {
        case .sidebar: 10
        case .inset: 10
        default: 0
        }
    }

    // MARK: What the user does

    private func click(_ value: Value?, _ id: AnyHashable, _ action: (() -> Void)?, _ event: MouseEvent) {
        if let keys = state.keys { keys.window?.makeFirstResponder(keys) }
        if let value, selection.isSelectable {
            state.anchor = selection.click(value, rows: state.values(), anchor: state.anchor, extending: event.modifiers.contains(.shift),
                                           toggling: event.modifiers.contains(.command))
        }
        if let action {
            if style.appearance == .sidebar { state.followed = id }
            turn += 1
            action()
        }
        if NSApplication.shared.currentEvent?.clickCount == 2, let primary = contextMenu?.primary { primary(values(clicked: value)) }
    }

    /// What a menu or a double click is about: all that is chosen, if the row is one of it.
    private func values(clicked value: Value?) -> Set<AnyHashable> {
        guard let value else { return [] }
        guard selection.contains(value) else { return [AnyHashable(value)] }
        return Set(state.values().filter { selection.contains($0) }.map { AnyHashable($0) })
    }

    private func pressed(_ key: ListKeys.Key) -> Bool {
        let values = state.values()
        switch key {
        case let .move(by, extending):
            guard selection.isSelectable, isEnabled, !values.isEmpty else { return false }
            let from = state.anchor.flatMap { values.firstIndex(of: $0) } ?? values.firstIndex { selection.contains($0) }
            let to = from.map { min(max($0 + by, 0), values.count - 1) } ?? (by > 0 ? 0 : values.count - 1)
            let start = state.anchor
            _ = selection.click(values[to], rows: values, anchor: start, extending: extending, toggling: false)
            state.anchor = values[to]
            state.keys?.show(CGFloat(to) / CGFloat(max(values.count, 1)))
            return true
        case .delete:
            return delete()
        case .open:
            guard let primary = contextMenu?.primary else { return false }
            primary(Set(values.filter { selection.contains($0) }.map { AnyHashable($0) }))
            return true
        }
    }

    /// The Delete key takes the chosen rows out, where the program lets it.
    private func delete() -> Bool {
        var found: (((IndexSet) -> Void), IndexSet)?
        for i in children.indices {
            let child = children[i]
            guard let value = Self.value(of: child), selection.contains(value), !child[IsDeleteDisabledTraitKey.self],
                  let action = child[OnDeleteTraitKey.self], let offset = child[DynamicViewContentOffsetTraitKey.self] else { continue }
            found = (action, (found?.1 ?? []).union([offset]))
        }
        guard let found else { return false }
        found.0(found.1)
        return true
    }
}

private struct ListHeader: View {
    var content: _VariadicView.Children.Element
    var isExpanded: Binding<Bool>?
    var first: Bool
    var inset: CGFloat
    @Environment(\.appKitListStyle) private var style

    var body: some View {
        HStack(spacing: 4) {
            content.font(.system(size: 11, weight: .semibold)).foregroundColor(.secondary)
            Spacer(minLength: 0)
            if let isExpanded {
                Button { isExpanded.wrappedValue.toggle() } label: {
                    Image(systemName: isExpanded.wrappedValue ? "chevron.down" : "chevron.right").font(.system(size: 9, weight: .semibold))
                }
                .buttonStyle(.plain)
                .foregroundColor(.secondary)
            }
        }
        .padding(.horizontal, inset + (style.appearance == .sidebar ? 6 : 8))
        .padding(.top, first ? 5 : 10)
        .padding(.bottom, 4)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// How a row looks: its inset, its ground, the line under it.
private struct ListRowDress: View {
    var content: _VariadicView.Children.Element
    var chosen: Bool
    var index: Int
    var last: Bool
    var inset: CGFloat
    var insets: EdgeInsets?
    var background: AnyView?
    var separator: ListRowSeparatorTraitKey.Separator
    var badge: Text?
    /// Whether a click on the row follows the link it is.
    var follows: Bool
    @Environment(\.appKitListStyle) private var style
    @Environment(\.defaultMinListRowHeight) private var minimum
    @Environment(\.listAlternatesRows) private var alternatesRows
    @Environment(\.appearsActive) private var active

    var body: some View {
        let ground = chosen ? Color(nsColor: active ? .selectedContentBackgroundColor : .unemphasizedSelectedContentBackgroundColor) : nil
        HStack(spacing: 6) {
            content
            if let badge {
                Spacer(minLength: 4)
                badge.font(.system(size: 11)).foregroundColor(.secondary)
            }
        }
        .styleContext(ContentListStyleContext())
        .environment(\.rowFollowsLink, follows)
        .foregroundStyle(chosen && active ? AnyShapeStyle(Color.white) : AnyShapeStyle(.foreground))
        .environment(\.backgroundProminence, chosen && active ? .increased : .standard)
        .padding(insets ?? EdgeInsets(top: 3, leading: 8, bottom: 3, trailing: 8))
        .frame(maxWidth: .infinity, minHeight: max(0, minimum), alignment: .leading)
        .background {
            ZStack(alignment: .bottom) {
                Color.clear
                if let background, !chosen { background }
                if stripes, index % 2 == 1 { Color(nsColor: NSColor.alternatingContentBackgroundColors.last ?? .clear) }
                if let ground {
                    if inset > 0 { RoundedRectangle(cornerRadius: 5).fill(ground) } else { ground }
                }
                if lines, !chosen, !last {
                    (separator.color ?? Color(nsColor: .separatorColor)).frame(height: 1).padding(.horizontal, 8)
                }
            }
        }
        .padding(.horizontal, inset)
    }

    private var stripes: Bool { (alternatesRows ?? style.alternatesRows) == true }

    private var lines: Bool {
        if separator.bottom != .automatic { return separator.bottom == .visible }
        return !stripes && style.appearance != .sidebar
    }
}

// MARK: - Keys

/// Hears the arrow keys and the like once the user clicked into the list.
private struct ListKeys: NSViewRepresentable {
    enum Key {
        case move(Int, extending: Bool)
        case delete
        case open
    }

    var state: (Area) -> Void
    var pressed: (Key) -> Bool

    final class Area: NSView {
        var pressed: ((Key) -> Bool)?

        override var isFlipped: Bool { true }
        override var acceptsFirstResponder: Bool { true }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func keyDown(with event: NSEvent) {
            let extending = event.modifierFlags.contains(.shift)
            let key: Key? = switch event.keyCode {
            case 126: .move(-1, extending: extending)
            case 125: .move(1, extending: extending)
            case 115: .move(-1_000_000, extending: extending)
            case 119: .move(1_000_000, extending: extending)
            case 51, 117: .delete
            case 36, 76: .open
            default: nil
            }
            guard let key, let pressed, Update.dispatchImmediately(reason: nil, { pressed(key) }) else { return super.keyDown(with: event) }
        }

        /// Scrolls so that the row at this part of the whole is seen.
        func show(_ part: CGFloat) {
            guard let tracker = enclosingScrollView as? any ScrollerView else { return }
            let height = bounds.height, y = part * height
            tracker.scroll(to: CGRect(x: 0, y: max(0, y - 4), width: 1, height: 32), anchor: nil)
        }
    }

    func makeNSView(context: Context) -> Area { Area() }

    func updateNSView(_ view: Area, context: Context) {
        view.pressed = pressed
        state(view)
    }
}

private struct RowFollowsLinkKey: EnvironmentKey {
    static var defaultValue: Bool { false }
}

extension EnvironmentValues {
    /// Whether the list follows the link in a row when the row is clicked; else the link does it itself.
    var rowFollowsLink: Bool {
        get { self[RowFollowsLinkKey.self] }
        set { self[RowFollowsLinkKey.self] = newValue }
    }
}

// MARK: - Menus of what is chosen

struct ListContextMenu {
    var items: (Set<AnyHashable>) -> AnyView
    var primary: ((Set<AnyHashable>) -> Void)?
}

private struct ListContextMenuKey: EnvironmentKey {
    static var defaultValue: ListContextMenu? { nil }
}

extension EnvironmentValues {
    var listContextMenu: ListContextMenu? {
        get { self[ListContextMenuKey.self] }
        set { self[ListContextMenuKey.self] = newValue }
    }
}

private struct ListRowMenu: ViewModifier {
    var menu: ListContextMenu?
    var values: () -> Set<AnyHashable>

    func body(content: Content) -> some View {
        if let menu {
            content.contextMenu { menu.items(values()) }
        } else {
            content
        }
    }
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    nonisolated public func contextMenu<I, M>(
        forSelectionType itemType: I.Type = I.self, @ViewBuilder menu: @escaping (Set<I>) -> M, primaryAction: ((Set<I>) -> Void)? = nil
    ) -> some View where I: Hashable, M: View {
        func of(_ values: Set<AnyHashable>) -> Set<I> { Set(values.compactMap { $0.base as? I }) }
        return environment(\.listContextMenu, ListContextMenu(items: { AnyView(menu(of($0))) }, primary: primaryAction.map { action in { action(of($0)) } }))
    }
}

// MARK: - Outlines

@available(OpenSwiftUI_v2_0, *)
public struct OutlineSubgroupChildren: View {
    let content: AnyView

    public var body: some View { content }
}

@available(*, unavailable)
extension OutlineSubgroupChildren: Sendable {}

@available(OpenSwiftUI_v2_0, *)
public struct OutlineGroup<Data, ID, Parent, Leaf, Subgroup> where Data: RandomAccessCollection, ID: Hashable {
    enum Roots {
        case one(Data.Element)
        case many(Data)
    }

    let roots: Roots
    let id: KeyPath<Data.Element, ID>
    let children: KeyPath<Data.Element, Data?>
    let content: (Data.Element) -> Leaf
}

@available(*, unavailable)
extension OutlineGroup: Sendable {}

@available(OpenSwiftUI_v2_0, *)
extension OutlineGroup: View where Parent: View, Leaf: View, Subgroup: View {
    public var body: some View {
        switch roots {
        case let .one(root): OutlineRow(element: root, id: id, children: children, content: content)
        case let .many(data): ForEach(data, id: id) { OutlineRow(element: $0, id: id, children: children, content: content) }
        }
    }
}

private struct OutlineRow<Data: RandomAccessCollection, ID: Hashable, Leaf: View>: View {
    let element: Data.Element
    let id: KeyPath<Data.Element, ID>
    let children: KeyPath<Data.Element, Data?>
    let content: (Data.Element) -> Leaf

    var body: some View {
        if let inner = element[keyPath: children] {
            DisclosureGroup {
                ForEach(inner, id: id) { child in
                    AnyView(OutlineRow(element: child, id: id, children: children, content: content))
                }
            } label: {
                content(element)
            }
        } else {
            content(element)
        }
    }
}

@available(OpenSwiftUI_v2_0, *)
extension OutlineGroup where ID == Data.Element.ID, Parent: View, Parent == Leaf, Subgroup == DisclosureGroup<Parent, OutlineSubgroupChildren>, Data.Element: Identifiable {
    nonisolated public init<DataElement>(
        _ root: DataElement, children: KeyPath<DataElement, Data?>, @ViewBuilder content: @escaping (DataElement) -> Leaf
    ) where ID == DataElement.ID, DataElement: Identifiable, DataElement == Data.Element {
        self.init(roots: .one(root), id: \.id, children: children, content: content)
    }

    nonisolated public init<DataElement>(
        _ data: Data, children: KeyPath<DataElement, Data?>, @ViewBuilder content: @escaping (DataElement) -> Leaf
    ) where ID == DataElement.ID, DataElement: Identifiable, DataElement == Data.Element {
        self.init(roots: .many(data), id: \.id, children: children, content: content)
    }
}

@available(OpenSwiftUI_v2_0, *)
extension OutlineGroup where Parent: View, Parent == Leaf, Subgroup == DisclosureGroup<Parent, OutlineSubgroupChildren> {
    nonisolated public init<DataElement>(
        _ root: DataElement, id: KeyPath<DataElement, ID>, children: KeyPath<DataElement, Data?>, @ViewBuilder content: @escaping (DataElement) -> Leaf
    ) where DataElement == Data.Element {
        self.init(roots: .one(root), id: id, children: children, content: content)
    }

    nonisolated public init<DataElement>(
        _ data: Data, id: KeyPath<DataElement, ID>, children: KeyPath<DataElement, Data?>, @ViewBuilder content: @escaping (DataElement) -> Leaf
    ) where DataElement == Data.Element {
        self.init(roots: .many(data), id: id, children: children, content: content)
    }
}

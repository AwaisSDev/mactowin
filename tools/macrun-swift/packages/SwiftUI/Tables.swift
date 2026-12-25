//
//  Tables.swift: rows with columns. (mactowin; the sorting and the resizing of columns as OpenSwiftUI has them)
//
//  replaces: Table.swift
//

public import AppKit
public import Foundation
public import OpenCoreGraphicsShims

// MARK: - Rows

@available(OpenSwiftUI_v3_0, *)
@MainActor
@preconcurrency
public protocol TableRowContent<TableRowValue> {
    associatedtype TableRowValue: Identifiable = TableRowBody.TableRowValue
    associatedtype TableRowBody: TableRowContent

    @TableRowBuilder<TableRowValue>
    var tableRowBody: TableRowBody { get }

    func _tableRows() -> [TableRowValue]
}

@available(OpenSwiftUI_v3_0, *)
extension TableRowContent {
    public func _tableRows() -> [TableRowValue] {
        guard let rows = tableRowBody as? any TableRowContent<TableRowValue> else { return [] }
        return rows._tableRows()
    }

    nonisolated public func contextMenu<M>(@ViewBuilder menuItems: () -> M) -> Self where M: View { self }
    nonisolated public func itemProvider(_ action: (() -> NSItemProvider?)?) -> Self { self }
}

@available(OpenSwiftUI_v3_0, *)
extension TableRowContent where TableRowBody == Never {
    public var tableRowBody: Never { preconditionFailure("Primitive table rows have no body") }
}

@available(OpenSwiftUI_v3_0, *)
extension Never: TableRowContent {
    public typealias TableRowBody = Never
}

@available(OpenSwiftUI_v3_0, *)
public nonisolated struct TableRow<Value>: TableRowContent where Value: Identifiable {
    public typealias TableRowBody = Never
    public typealias TableRowValue = Value
    let value: Value

    public init(_ value: Value) { self.value = value }

    public func _tableRows() -> [Value] { [value] }
}

@available(*, unavailable)
extension TableRow: Sendable {}

@available(OpenSwiftUI_v3_0, *)
public nonisolated struct TableForEachContent<Data>: TableRowContent where Data: RandomAccessCollection, Data.Element: Identifiable {
    public typealias TableRowBody = Never
    public typealias TableRowValue = Data.Element
    let data: Data

    public func _tableRows() -> [Data.Element] { Array(data) }
}

@available(*, unavailable)
extension TableForEachContent: Sendable {}

@available(OpenSwiftUI_v3_0, *)
extension ForEach: TableRowContent where Content: TableRowContent {
    public typealias TableRowBody = Never
    public typealias TableRowValue = Content.TableRowValue

    public func _tableRows() -> [Content.TableRowValue] { data.flatMap { content($0)._tableRows() } }
}

@available(OpenSwiftUI_v3_0, *)
extension ForEach where Content: TableRowContent, Data.Element: Identifiable, ID == Data.Element.ID {
    nonisolated public init(_ data: Data, @TableRowBuilder<Content.TableRowValue> content: @escaping (Data.Element) -> Content) {
        self.init(data, idGenerator: .keyPath(\.id), content: content)
    }

    nonisolated public init<V>(_ data: Data) where Data: RandomAccessCollection, Content == TableRow<V>, V == Data.Element {
        self.init(data, idGenerator: .keyPath(\.id)) { TableRow($0) }
    }
}

@available(OpenSwiftUI_v3_0, *)
public nonisolated struct TupleTableRowContent<Value, T>: TableRowContent where Value: Identifiable {
    public typealias TableRowBody = Never
    public typealias TableRowValue = Value
    public var value: T
    let rows: @MainActor () -> [Value]

    @MainActor public func _tableRows() -> [Value] { rows() }
}

@available(*, unavailable)
extension TupleTableRowContent: Sendable {}

@available(OpenSwiftUI_v3_0, *)
extension Optional: TableRowContent where Wrapped: TableRowContent {
    public typealias TableRowBody = Never
    public typealias TableRowValue = Wrapped.TableRowValue

    public func _tableRows() -> [Wrapped.TableRowValue] { map { $0._tableRows() } ?? [] }
}

@available(OpenSwiftUI_v3_0, *)
@resultBuilder
public struct TableRowBuilder<Value> where Value: Identifiable {
    public static func buildExpression<Content>(_ content: Content) -> Content where Value == Content.TableRowValue, Content: TableRowContent { content }
    public static func buildBlock<C>(_ content: C) -> C where Value == C.TableRowValue, C: TableRowContent { content }
    public static func buildIf<C>(_ content: C?) -> C? where Value == C.TableRowValue, C: TableRowContent { content }

    public static func buildBlock<C0, C1>(_ c0: C0, _ c1: C1) -> TupleTableRowContent<Value, (C0, C1)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1)) { c0._tableRows() + c1._tableRows() }
    }

    public static func buildBlock<C0, C1, C2>(_ c0: C0, _ c1: C1, _ c2: C2) -> TupleTableRowContent<Value, (C0, C1, C2)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value, C2: TableRowContent, C2.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1, c2)) { c0._tableRows() + c1._tableRows() + c2._tableRows() }
    }

    public static func buildBlock<C0, C1, C2, C3>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3) -> TupleTableRowContent<Value, (C0, C1, C2, C3)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value, C2: TableRowContent, C2.TableRowValue == Value, C3: TableRowContent, C3.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1, c2, c3)) { c0._tableRows() + c1._tableRows() + c2._tableRows() + c3._tableRows() }
    }

    public static func buildBlock<C0, C1, C2, C3, C4>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4) -> TupleTableRowContent<Value, (C0, C1, C2, C3, C4)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value, C2: TableRowContent, C2.TableRowValue == Value, C3: TableRowContent, C3.TableRowValue == Value, C4: TableRowContent, C4.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1, c2, c3, c4)) { c0._tableRows() + c1._tableRows() + c2._tableRows() + c3._tableRows() + c4._tableRows() }
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5) -> TupleTableRowContent<Value, (C0, C1, C2, C3, C4, C5)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value, C2: TableRowContent, C2.TableRowValue == Value, C3: TableRowContent, C3.TableRowValue == Value, C4: TableRowContent, C4.TableRowValue == Value, C5: TableRowContent, C5.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1, c2, c3, c4, c5)) { c0._tableRows() + c1._tableRows() + c2._tableRows() + c3._tableRows() + c4._tableRows() + c5._tableRows() }
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6) -> TupleTableRowContent<Value, (C0, C1, C2, C3, C4, C5, C6)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value, C2: TableRowContent, C2.TableRowValue == Value, C3: TableRowContent, C3.TableRowValue == Value, C4: TableRowContent, C4.TableRowValue == Value, C5: TableRowContent, C5.TableRowValue == Value, C6: TableRowContent, C6.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1, c2, c3, c4, c5, c6)) { c0._tableRows() + c1._tableRows() + c2._tableRows() + c3._tableRows() + c4._tableRows() + c5._tableRows() + c6._tableRows() }
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7) -> TupleTableRowContent<Value, (C0, C1, C2, C3, C4, C5, C6, C7)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value, C2: TableRowContent, C2.TableRowValue == Value, C3: TableRowContent, C3.TableRowValue == Value, C4: TableRowContent, C4.TableRowValue == Value, C5: TableRowContent, C5.TableRowValue == Value, C6: TableRowContent, C6.TableRowValue == Value, C7: TableRowContent, C7.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1, c2, c3, c4, c5, c6, c7)) { c0._tableRows() + c1._tableRows() + c2._tableRows() + c3._tableRows() + c4._tableRows() + c5._tableRows() + c6._tableRows() + c7._tableRows() }
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8) -> TupleTableRowContent<Value, (C0, C1, C2, C3, C4, C5, C6, C7, C8)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value, C2: TableRowContent, C2.TableRowValue == Value, C3: TableRowContent, C3.TableRowValue == Value, C4: TableRowContent, C4.TableRowValue == Value, C5: TableRowContent, C5.TableRowValue == Value, C6: TableRowContent, C6.TableRowValue == Value, C7: TableRowContent, C7.TableRowValue == Value, C8: TableRowContent, C8.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1, c2, c3, c4, c5, c6, c7, c8)) { c0._tableRows() + c1._tableRows() + c2._tableRows() + c3._tableRows() + c4._tableRows() + c5._tableRows() + c6._tableRows() + c7._tableRows() + c8._tableRows() }
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8, C9>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8, _ c9: C9) -> TupleTableRowContent<Value, (C0, C1, C2, C3, C4, C5, C6, C7, C8, C9)>
    where C0: TableRowContent, C0.TableRowValue == Value, C1: TableRowContent, C1.TableRowValue == Value, C2: TableRowContent, C2.TableRowValue == Value, C3: TableRowContent, C3.TableRowValue == Value, C4: TableRowContent, C4.TableRowValue == Value, C5: TableRowContent, C5.TableRowValue == Value, C6: TableRowContent, C6.TableRowValue == Value, C7: TableRowContent, C7.TableRowValue == Value, C8: TableRowContent, C8.TableRowValue == Value, C9: TableRowContent, C9.TableRowValue == Value {
        TupleTableRowContent(value: (c0, c1, c2, c3, c4, c5, c6, c7, c8, c9)) { c0._tableRows() + c1._tableRows() + c2._tableRows() + c3._tableRows() + c4._tableRows() + c5._tableRows() + c6._tableRows() + c7._tableRows() + c8._tableRows() + c9._tableRows() }
    }
}

// MARK: - Table

@available(OpenSwiftUI_v3_0, *)
public nonisolated struct Table<Value, Rows, Columns>: View
where Value == Rows.TableRowValue, Rows: TableRowContent, Columns: TableColumnContent, Rows.TableRowValue == Columns.TableRowValue {
    private let rows: Rows
    private let columns: Columns
    private let selection: ListSelection<Value.ID>
    private let sorting: TableSorting?

    fileprivate init(_ rows: Rows, _ columns: Columns, _ selection: ListSelection<Value.ID>, _ sorting: TableSorting?) {
        self.rows = rows
        self.columns = columns
        self.selection = selection
        self.sorting = sorting
    }

    @MainActor
    public var body: some View {
        TableContent(values: rows._tableRows(), columns: columns._tableColumns(), selection: selection, sorting: sorting)
    }
}

@available(*, unavailable)
extension Table: Sendable {}

@available(OpenSwiftUI_v3_0, *)
extension Table {
    public init<Data>(_ data: Data, @TableColumnBuilder<Value, Never> columns: () -> Columns)
    where Rows == TableForEachContent<Data>, Data: RandomAccessCollection, Columns.TableRowValue == Data.Element {
        self.init(TableForEachContent(data: data), columns(), .unselectable, nil)
    }

    public init(of valueType: Value.Type, @TableColumnBuilder<Value, Never> columns: () -> Columns, @TableRowBuilder<Value> rows: () -> Rows) {
        self.init(rows(), columns(), .unselectable, nil)
    }

    public init<Data>(_ data: Data, selection: Binding<Value.ID?>, @TableColumnBuilder<Value, Never> columns: () -> Columns)
    where Rows == TableForEachContent<Data>, Data: RandomAccessCollection, Columns.TableRowValue == Data.Element {
        self.init(TableForEachContent(data: data), columns(), .optional(selection), nil)
    }

    public init(of valueType: Value.Type, selection: Binding<Value.ID?>, @TableColumnBuilder<Value, Never> columns: () -> Columns, @TableRowBuilder<Value> rows: () -> Rows) {
        self.init(rows(), columns(), .optional(selection), nil)
    }

    public init<Data>(_ data: Data, selection: Binding<Set<Value.ID>>, @TableColumnBuilder<Value, Never> columns: () -> Columns)
    where Rows == TableForEachContent<Data>, Data: RandomAccessCollection, Columns.TableRowValue == Data.Element {
        self.init(TableForEachContent(data: data), columns(), .set(selection), nil)
    }

    public init(of valueType: Value.Type, selection: Binding<Set<Value.ID>>, @TableColumnBuilder<Value, Never> columns: () -> Columns, @TableRowBuilder<Value> rows: () -> Rows) {
        self.init(rows(), columns(), .set(selection), nil)
    }
}

@available(OpenSwiftUI_v3_0, *)
extension Table {
    public init<Data, Sort>(_ data: Data, sortOrder: Binding<[Sort]>, @TableColumnBuilder<Value, Sort> columns: () -> Columns)
    where Rows == TableForEachContent<Data>, Data: RandomAccessCollection, Columns.TableRowValue == Data.Element, Sort: SortComparator, Data.Element == Sort.Compared {
        self.init(TableForEachContent(data: data), columns(), .unselectable, TableSorting(sortOrder))
    }

    public init<Sort>(of valueType: Value.Type, sortOrder: Binding<[Sort]>, @TableColumnBuilder<Value, Sort> columns: () -> Columns, @TableRowBuilder<Value> rows: () -> Rows) where Sort: SortComparator, Rows.TableRowValue == Sort.Compared {
        self.init(rows(), columns(), .unselectable, TableSorting(sortOrder))
    }

    public init<Data, Sort>(_ data: Data, selection: Binding<Value.ID?>, sortOrder: Binding<[Sort]>, @TableColumnBuilder<Value, Sort> columns: () -> Columns)
    where Rows == TableForEachContent<Data>, Data: RandomAccessCollection, Columns.TableRowValue == Data.Element, Sort: SortComparator, Data.Element == Sort.Compared {
        self.init(TableForEachContent(data: data), columns(), .optional(selection), TableSorting(sortOrder))
    }

    public init<Sort>(of valueType: Value.Type, selection: Binding<Value.ID?>, sortOrder: Binding<[Sort]>, @TableColumnBuilder<Value, Sort> columns: () -> Columns, @TableRowBuilder<Value> rows: () -> Rows) where Sort: SortComparator, Rows.TableRowValue == Sort.Compared {
        self.init(rows(), columns(), .optional(selection), TableSorting(sortOrder))
    }

    public init<Data, Sort>(_ data: Data, selection: Binding<Set<Value.ID>>, sortOrder: Binding<[Sort]>, @TableColumnBuilder<Value, Sort> columns: () -> Columns)
    where Rows == TableForEachContent<Data>, Data: RandomAccessCollection, Columns.TableRowValue == Data.Element, Sort: SortComparator, Data.Element == Sort.Compared {
        self.init(TableForEachContent(data: data), columns(), .set(selection), TableSorting(sortOrder))
    }

    public init<Sort>(of valueType: Value.Type, selection: Binding<Set<Value.ID>>, sortOrder: Binding<[Sort]>, @TableColumnBuilder<Value, Sort> columns: () -> Columns, @TableRowBuilder<Value> rows: () -> Rows) where Sort: SortComparator, Rows.TableRowValue == Sort.Compared {
        self.init(rows(), columns(), .set(selection), TableSorting(sortOrder))
    }
}

struct TableSorting {
    let order: (Any?) -> SortOrder?
    let activate: (Any?) -> Void

    init<Comparator: SortComparator>(_ binding: Binding<[Comparator]>) {
        func sameColumn(_ lhs: Comparator, _ rhs: Comparator) -> Bool {
            var lhs = lhs
            var rhs = rhs
            lhs.order = .forward
            rhs.order = .forward
            return lhs == rhs
        }

        order = { candidate in
            guard let comparator = candidate as? Comparator, let current = binding.wrappedValue.first,
                  sameColumn(comparator, current) else { return nil }
            return current.order
        }
        activate = { candidate in
            guard var comparator = candidate as? Comparator else { return }
            var order = binding.wrappedValue
            if let current = order.first, sameColumn(comparator, current) {
                comparator.order = current.order == .forward ? .reverse : .forward
            }
            order.removeAll { sameColumn(comparator, $0) }
            binding.wrappedValue = [comparator] + order
        }
    }
}


private struct TableContent<Value: Identifiable>: View {
    private struct ColumnDrag {
        let index: Int
        let delta: CGFloat
    }

    let values: [Value]
    let columns: [_TableColumnDescription<Value>]
    let selection: ListSelection<Value.ID>
    let sorting: TableSorting?

    @Environment(\.layoutDirection) private var layoutDirection
    @Environment(\.listAlternatesRows) private var alternatesRows
    @Environment(\.appKitListStyle) private var style
    @Environment(\.showsTableHeaders) private var showsHeaders
    @State private var resizedWidths: [Int: CGFloat] = [:]
    @GestureState private var drag: ColumnDrag? = nil

    init(values: [Value], columns: [_TableColumnDescription<Value>], selection: ListSelection<Value.ID>, sorting: TableSorting?) {
        self.values = values
        self.columns = columns
        self.selection = selection
        self.sorting = sorting
    }

    var body: some View {
        GeometryReader { geometry in
            let inset: CGFloat = 8
            let baseWidths = TableColumnWidth.widths(columns.map(\.width), resized: resizedWidths, available: geometry.size.width - 2 * inset)
            let widths = displayedWidths(baseWidths), whole = widths.reduce(0, +) + 2 * inset
            let rows = VStack(alignment: .leading, spacing: 0) {
                if showsHeaders {
                    HStack(spacing: 0) {
                        ForEach(columns.indices, id: \.self) { index in header(index, width: widths[index], originalWidth: baseWidths[index]) }
                    }
                    .padding(.horizontal, inset)
                    .background(Color(nsColor: .textBackgroundColor))
                    Divider()
                }
                List(selection: selection) {
                    ForEach(values) { row in
                        HStack(spacing: 0) {
                            ForEach(columns.indices, id: \.self) { index in
                                let column = columns[index]
                                column.makeCell(row).lineLimit(1).padding(.horizontal, 4).frame(width: widths[index], alignment: column.alignment).clipped()
                            }
                        }
                        .tag(row.id)
                        .listRowInsets(EdgeInsets(top: 3, leading: inset, bottom: 3, trailing: inset))
                    }
                }
                .environment(\.appKitListStyle, .automatic)
                .environment(\.listAlternatesRows, alternatesRows ?? style.alternatesRows ?? true)
            }
            if whole > geometry.size.width + 0.5 {
                ScrollView(.horizontal) { rows.frame(width: whole, height: geometry.size.height, alignment: .topLeading) }
            } else {
                rows.frame(width: geometry.size.width, height: geometry.size.height, alignment: .topLeading)
            }
        }
        .frame(minHeight: 40)
    }

    private func displayedWidths(_ initial: [CGFloat]) -> [CGFloat] {
        guard let drag, initial.indices.contains(drag.index) else { return initial }
        var result = initial
        result[drag.index] = columns[drag.index].width.clamped(result[drag.index] + drag.delta)
        return result
    }

    private func header(_ index: Int, width: CGFloat, originalWidth: CGFloat) -> some View {
        let column = columns[index], order = column.comparator.flatMap { sorting?.order($0) }
        return HStack(spacing: 4) {
            column.label.font(.system(size: 11, weight: order == nil ? .regular : .semibold)).lineLimit(1)
                .frame(maxWidth: .infinity, alignment: column.alignment)
            if let order {
                Image(systemName: order == .forward ? "chevron.up" : "chevron.down").font(.system(size: 8, weight: .semibold)).foregroundColor(.secondary)
            }
        }
        .padding(.horizontal, 4)
        .frame(width: width, height: 27)
        .contentShape(Rectangle())
        .onTapGesture { if let sorting, let comparator = column.comparator { sorting.activate(comparator) } }
        .overlay(alignment: .trailing) {
            if index < columns.count - 1 { Color(nsColor: .separatorColor).frame(width: 1, height: 16) }
        }
        .overlay(alignment: .trailing) {
            if column.width.isResizable {
                Color.clear.frame(width: 8, height: 27).contentShape(Rectangle())
                    .gesture(
                        DragGesture(minimumDistance: 1, coordinateSpace: .global)
                            .updating($drag) { value, state, _ in state = ColumnDrag(index: index, delta: logicalDelta(value.translation.width)) }
                            .onEnded { value in resizedWidths[index] = column.width.clamped(originalWidth + logicalDelta(value.translation.width)) }
                    )
                    .pointerStyle(.columnResize)
            }
        }
    }

    private func logicalDelta(_ delta: CGFloat) -> CGFloat { layoutDirection == .rightToLeft ? -delta : delta }
}

private struct ShowsTableHeadersKey: EnvironmentKey {
    static var defaultValue: Bool { true }
}

extension EnvironmentValues {
    fileprivate var showsTableHeaders: Bool {
        get { self[ShowsTableHeadersKey.self] }
        set { self[ShowsTableHeadersKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v5_0, *)
extension View {
    nonisolated public func tableColumnHeaders(_ visibility: Visibility) -> some View { environment(\.showsTableHeaders, visibility != .hidden) }
}

@available(OpenSwiftUI_v3_0, *)
@MainActor
@preconcurrency
public protocol TableStyle {}

@available(OpenSwiftUI_v3_0, *)
public struct AutomaticTableStyle: TableStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v3_0, *)
public struct InsetTableStyle: TableStyle {
    nonisolated public init() {}
    nonisolated public init(alternatesRowBackgrounds: Bool) {}
}

@available(OpenSwiftUI_v3_0, *)
public struct BorderedTableStyle: TableStyle {
    nonisolated public init() {}
    nonisolated public init(alternatesRowBackgrounds: Bool) {}
}

@available(OpenSwiftUI_v3_0, *)
extension TableStyle where Self == AutomaticTableStyle {
    public static var automatic: AutomaticTableStyle { .init() }
}

@available(OpenSwiftUI_v3_0, *)
extension TableStyle where Self == InsetTableStyle {
    public static var inset: InsetTableStyle { .init() }
    public static func inset(alternatesRowBackgrounds: Bool) -> InsetTableStyle { .init(alternatesRowBackgrounds: alternatesRowBackgrounds) }
}

@available(OpenSwiftUI_v3_0, *)
extension TableStyle where Self == BorderedTableStyle {
    public static var bordered: BorderedTableStyle { .init() }
    public static func bordered(alternatesRowBackgrounds: Bool) -> BorderedTableStyle { .init(alternatesRowBackgrounds: alternatesRowBackgrounds) }
}

@available(OpenSwiftUI_v3_0, *)
extension View {
    nonisolated public func tableStyle<S>(_ style: S) -> some View where S: TableStyle { self }
}

// MARK: - More columns

@available(OpenSwiftUI_v3_0, *)
extension TableColumnBuilder {
    public static func buildExpression<Content>(_ content: Content) -> Content
    where RowValue == Content.TableRowValue, Sort == Content.TableColumnSortComparator, Content: TableColumnContent { content }

    /// (Columns nobody sorts by may stand between the others.)
    @_disfavoredOverload
    public static func buildExpression<Content>(_ content: Content) -> Content
    where RowValue == Content.TableRowValue, Content: TableColumnContent, Content.TableColumnSortComparator == Never { content }

    public static func buildBlock<C0, C1, C2, C3>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3) -> TupleTableColumnContent<RowValue, Sort, (C0, C1, C2, C3)>
    where C0: TableColumnContent, C0.TableRowValue == RowValue, C1: TableColumnContent, C1.TableRowValue == RowValue, C2: TableColumnContent, C2.TableRowValue == RowValue, C3: TableColumnContent, C3.TableRowValue == RowValue {
        TupleTableColumnContent((c0, c1, c2, c3), valueType: RowValue.self, sortType: Sort.self)
    }

    public static func buildBlock<C0, C1, C2, C3, C4>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4) -> TupleTableColumnContent<RowValue, Sort, (C0, C1, C2, C3, C4)>
    where C0: TableColumnContent, C0.TableRowValue == RowValue, C1: TableColumnContent, C1.TableRowValue == RowValue, C2: TableColumnContent, C2.TableRowValue == RowValue, C3: TableColumnContent, C3.TableRowValue == RowValue, C4: TableColumnContent, C4.TableRowValue == RowValue {
        TupleTableColumnContent((c0, c1, c2, c3, c4), valueType: RowValue.self, sortType: Sort.self)
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5) -> TupleTableColumnContent<RowValue, Sort, (C0, C1, C2, C3, C4, C5)>
    where C0: TableColumnContent, C0.TableRowValue == RowValue, C1: TableColumnContent, C1.TableRowValue == RowValue, C2: TableColumnContent, C2.TableRowValue == RowValue, C3: TableColumnContent, C3.TableRowValue == RowValue, C4: TableColumnContent, C4.TableRowValue == RowValue, C5: TableColumnContent, C5.TableRowValue == RowValue {
        TupleTableColumnContent((c0, c1, c2, c3, c4, c5), valueType: RowValue.self, sortType: Sort.self)
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6) -> TupleTableColumnContent<RowValue, Sort, (C0, C1, C2, C3, C4, C5, C6)>
    where C0: TableColumnContent, C0.TableRowValue == RowValue, C1: TableColumnContent, C1.TableRowValue == RowValue, C2: TableColumnContent, C2.TableRowValue == RowValue, C3: TableColumnContent, C3.TableRowValue == RowValue, C4: TableColumnContent, C4.TableRowValue == RowValue, C5: TableColumnContent, C5.TableRowValue == RowValue, C6: TableColumnContent, C6.TableRowValue == RowValue {
        TupleTableColumnContent((c0, c1, c2, c3, c4, c5, c6), valueType: RowValue.self, sortType: Sort.self)
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7) -> TupleTableColumnContent<RowValue, Sort, (C0, C1, C2, C3, C4, C5, C6, C7)>
    where C0: TableColumnContent, C0.TableRowValue == RowValue, C1: TableColumnContent, C1.TableRowValue == RowValue, C2: TableColumnContent, C2.TableRowValue == RowValue, C3: TableColumnContent, C3.TableRowValue == RowValue, C4: TableColumnContent, C4.TableRowValue == RowValue, C5: TableColumnContent, C5.TableRowValue == RowValue, C6: TableColumnContent, C6.TableRowValue == RowValue, C7: TableColumnContent, C7.TableRowValue == RowValue {
        TupleTableColumnContent((c0, c1, c2, c3, c4, c5, c6, c7), valueType: RowValue.self, sortType: Sort.self)
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8) -> TupleTableColumnContent<RowValue, Sort, (C0, C1, C2, C3, C4, C5, C6, C7, C8)>
    where C0: TableColumnContent, C0.TableRowValue == RowValue, C1: TableColumnContent, C1.TableRowValue == RowValue, C2: TableColumnContent, C2.TableRowValue == RowValue, C3: TableColumnContent, C3.TableRowValue == RowValue, C4: TableColumnContent, C4.TableRowValue == RowValue, C5: TableColumnContent, C5.TableRowValue == RowValue, C6: TableColumnContent, C6.TableRowValue == RowValue, C7: TableColumnContent, C7.TableRowValue == RowValue, C8: TableColumnContent, C8.TableRowValue == RowValue {
        TupleTableColumnContent((c0, c1, c2, c3, c4, c5, c6, c7, c8), valueType: RowValue.self, sortType: Sort.self)
    }

    public static func buildBlock<C0, C1, C2, C3, C4, C5, C6, C7, C8, C9>(_ c0: C0, _ c1: C1, _ c2: C2, _ c3: C3, _ c4: C4, _ c5: C5, _ c6: C6, _ c7: C7, _ c8: C8, _ c9: C9) -> TupleTableColumnContent<RowValue, Sort, (C0, C1, C2, C3, C4, C5, C6, C7, C8, C9)>
    where C0: TableColumnContent, C0.TableRowValue == RowValue, C1: TableColumnContent, C1.TableRowValue == RowValue, C2: TableColumnContent, C2.TableRowValue == RowValue, C3: TableColumnContent, C3.TableRowValue == RowValue, C4: TableColumnContent, C4.TableRowValue == RowValue, C5: TableColumnContent, C5.TableRowValue == RowValue, C6: TableColumnContent, C6.TableRowValue == RowValue, C7: TableColumnContent, C7.TableRowValue == RowValue, C8: TableColumnContent, C8.TableRowValue == RowValue, C9: TableColumnContent, C9.TableRowValue == RowValue {
        TupleTableColumnContent((c0, c1, c2, c3, c4, c5, c6, c7, c8, c9), valueType: RowValue.self, sortType: Sort.self)
    }
}

@available(OpenSwiftUI_v3_0, *)
extension TableColumn where Sort == Never, Label == Text {
    @_disfavoredOverload
    public init<S>(_ text: S, @ViewBuilder content: @escaping (RowValue) -> Content) where S: StringProtocol { self.init(label: Text(text), comparator: nil, content: content) }

    public init(_ text: Text, @ViewBuilder content: @escaping (RowValue) -> Content) { self.init(label: text, comparator: nil, content: content) }

    public init(_ titleKey: LocalizedStringKey, value: KeyPath<RowValue, String>) where Content == Text {
        self.init(label: Text(titleKey), comparator: nil) { Text(verbatim: $0[keyPath: value]) }
    }
}

@available(OpenSwiftUI_v3_0, *)
extension TableColumn where Sort == KeyPathComparator<RowValue>, Label == Text {
    @_disfavoredOverload
    public init<S, V>(_ text: S, value: KeyPath<RowValue, V>, @ViewBuilder content: @escaping (RowValue) -> Content) where S: StringProtocol, V: Comparable {
        self.init(label: Text(text), comparator: KeyPathComparator(value), content: content)
    }

    public init(_ titleKey: LocalizedStringKey, value: KeyPath<RowValue, String>) where Content == Text {
        self.init(label: Text(titleKey), comparator: KeyPathComparator(value)) { Text(verbatim: $0[keyPath: value]) }
    }

    @_disfavoredOverload
    public init<S>(_ text: S, value: KeyPath<RowValue, String>) where Content == Text, S: StringProtocol {
        self.init(label: Text(text), comparator: KeyPathComparator(value)) { Text(verbatim: $0[keyPath: value]) }
    }
}

@available(OpenSwiftUI_v3_0, *)
extension TableColumn where Label == Text {
    public init(_ titleKey: LocalizedStringKey, sortUsing comparator: Sort, @ViewBuilder content: @escaping (RowValue) -> Content) {
        self.init(label: Text(titleKey), comparator: comparator, content: content)
    }

    @_disfavoredOverload
    public init<S>(_ text: S, sortUsing comparator: Sort, @ViewBuilder content: @escaping (RowValue) -> Content) where S: StringProtocol {
        self.init(label: Text(text), comparator: comparator, content: content)
    }
}

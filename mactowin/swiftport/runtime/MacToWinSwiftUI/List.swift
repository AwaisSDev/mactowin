// SwiftUI-shaped List. Data-driven lists with a selection use SwiftCrossUI's native
// list; lists of arbitrary rows become a scrolling stack, and `.tag()`ged rows stay selectable.
// SPDX-License-Identifier: MIT
import SwiftCrossUI
import Foundation

public struct List: View {
    let content: AnyView

    // MARK: data-driven, no selection
    public init<Data: RandomAccessCollection, Row: View>(
        _ data: Data, @ViewBuilder rowContent: @escaping (Data.Element) -> Row
    ) where Data.Element: Identifiable {
        content = AnyView(ScrollView {
            VStack(alignment: .leading, spacing: 4) { ForEach(Array(data)) { rowContent($0) } }
                .padding(4)
        })
    }

    public init<Data: RandomAccessCollection, ID: Hashable, Row: View>(
        _ data: Data, id: KeyPath<Data.Element, ID>, @ViewBuilder rowContent: @escaping (Data.Element) -> Row
    ) {
        let items = Array(data)
        content = AnyView(ScrollView {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(items.indices.map { $0 }, id: \.self) { i in rowContent(items[i]) }
            }
            .padding(4)
        })
    }

    // MARK: data-driven with selection (native list)
    public init<Data: RandomAccessCollection, Row: View>(
        _ data: Data, selection: Binding<Data.Element.ID?>, @ViewBuilder rowContent: @escaping (Data.Element) -> Row
    ) where Data.Element: Identifiable, Data.Index == Int {
        content = AnyView(SwiftCrossUI.List(data, id: \.id, selection: selection, rowContent: rowContent))
    }

    public init<Data: RandomAccessCollection, ID: Hashable, Row: View>(
        _ data: Data, id: KeyPath<Data.Element, ID>, selection: Binding<ID?>,
        @ViewBuilder rowContent: @escaping (Data.Element) -> Row
    ) where Data.Index == Int {
        content = AnyView(SwiftCrossUI.List(data, id: id, selection: selection, rowContent: rowContent))
    }

    // MARK: arbitrary rows
    public init<C: View>(@ViewBuilder content: () -> C) {
        let c = AnyView(content())
        self.content = AnyView(ScrollView {
            VStack(alignment: .leading, spacing: 4) { c }.padding(4)
        })
    }

    public init<S: Hashable, C: View>(selection: Binding<S?>, @ViewBuilder content: () -> C) {
        let c = AnyView(content())
        let ctx = MacToWinPickerContext(selected: selection.wrappedValue.map { AnyHashable($0) }) { tag in
            if let v = tag.base as? S { selection.wrappedValue = v }
        }
        self.content = AnyView(ScrollView {
            VStack(alignment: .leading, spacing: 4) { c }.padding(4)
        }.environment(\.mactowinPicker, ctx))
    }

    public init<S: Hashable, C: View>(selection: Binding<Set<S>>, @ViewBuilder content: () -> C) {
        let c = AnyView(content())
        let ctx = MacToWinPickerContext(selected: nil) { tag in
            if let v = tag.base as? S { selection.wrappedValue = [v] }
        }
        self.content = AnyView(ScrollView {
            VStack(alignment: .leading, spacing: 4) { c }.padding(4)
        }.environment(\.mactowinPicker, ctx))
    }

    public var body: some View { content }
}

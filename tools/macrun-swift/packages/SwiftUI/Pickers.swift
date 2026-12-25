//
//  Pickers.swift: pop-up buttons, segments and radio buttons to choose one of several things. (maclayer)
//
//  replaces: Picker.swift PickerStyle.swift
//

import AppKit
#if canImport(DeveloperToolsSupport)
public import DeveloperToolsSupport
#endif

@available(OpenSwiftUI_v1_0, *)
public struct Picker<Label, SelectionValue, Content>: View where Label: View, SelectionValue: Hashable, Content: View {
    private let selection: Binding<SelectionValue>
    private let content: Content
    private let label: Label
    private let current: AnyView?

    nonisolated private init(_ selection: Binding<SelectionValue>, _ content: Content, _ label: Label, current: AnyView? = nil) {
        self.selection = selection
        self.content = content
        self.label = label
        self.current = current
    }

    nonisolated public init(selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {
        self.init(selection, content(), label())
    }

    @available(*, deprecated, message: "Use init(selection:content:label:) instead.")
    nonisolated public init(selection: Binding<SelectionValue>, label: Label, @ViewBuilder content: () -> Content) {
        self.init(selection, content(), label)
    }

    @available(OpenSwiftUI_v6_0, *)
    nonisolated public init(selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label,
                            @ViewBuilder currentValueLabel: () -> some View) {
        self.init(selection, content(), label(), current: AnyView(currentValueLabel()))
    }

    public var body: some View {
        _VariadicView.Tree(PickerRoot(selection: selection, label: AnyView(label), current: current)) { content }
    }
}

@available(*, unavailable)
extension Picker: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension Picker where Label == Text {
    nonisolated public init(_ titleKey: LocalizedStringKey, selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content) {
        self.init(selection, content(), Text(titleKey))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(selection, content(), Text(title))
    }
}

@available(OpenSwiftUI_v2_0, *)
extension Picker where Label == SwiftUI.Label<Text, Image> {
    nonisolated public init(_ titleKey: LocalizedStringKey, systemImage: String, selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content) {
        self.init(selection, content(), SwiftUI.Label(titleKey, systemImage: systemImage))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, systemImage: String, selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(selection, content(), SwiftUI.Label(title, systemImage: systemImage))
    }

    #if canImport(DeveloperToolsSupport)
    nonisolated public init(_ titleKey: LocalizedStringKey, image: ImageResource, selection: Binding<SelectionValue>, @ViewBuilder content: () -> Content) {
        self.init(selection, content(), SwiftUI.Label(titleKey, image: image))
    }
    #endif
}

private struct PickerRoot<Selection: Hashable>: _VariadicView.UnaryViewRoot {
    var selection: Binding<Selection>
    var label: AnyView
    var current: AnyView?

    func body(children: _VariadicView.Children) -> some View {
        ChosenPickerStyle(selection: selection, label: label, current: current, children: children)
    }
}

private struct ChosenPickerStyle<Selection: Hashable>: View {
    @Environment(\.pickerStyle) private var style
    var selection: Binding<Selection>
    var label: AnyView
    var current: AnyView?
    var children: _VariadicView.Children

    nonisolated init(selection: Binding<Selection>, label: AnyView, current: AnyView?, children: _VariadicView.Children) {
        self.selection = selection
        self.label = label
        self.current = current
        self.children = children
    }

    var body: some View {
        let value = PickerContent(selection: selection, label: label, current: current, children: children)
        StaticIf(InMenu.self) {
            MenuPickerItems(picker: value, inline: style is InlinePickerStyle || style is PalettePickerStyle)
        } else: {
            style.makePicker(value)
        }
    }
}

// MARK: - Styles

@available(OpenSwiftUI_v1_0, *)
public protocol PickerStyle {
    static func _makeView<SelectionValue>(value: _GraphValue<_PickerValue<Self, SelectionValue>>, inputs: _ViewInputs) -> _ViewOutputs where SelectionValue: Hashable
    static func _makeViewList<SelectionValue>(value: _GraphValue<_PickerValue<Self, SelectionValue>>, inputs: _ViewListInputs) -> _ViewListOutputs where SelectionValue: Hashable
}

/// What a picker offers, for its style.
struct PickerContent<Selection: Hashable> {
    var selection: Binding<Selection>
    var label: AnyView
    var current: AnyView?
    var children: _VariadicView.Children

    struct Option: Identifiable {
        let id: AnyHashable
        let view: _VariadicView.Children.Element
        let value: Selection?
    }

    /// Everything in it, with the values for those that can be chosen.
    var options: [Option] {
        children.map { child in
            switch child[TagValueTraitKey<Selection>.self] {
            case let .tagged(value): Option(id: child.id, view: child, value: value)
            case .untagged: Option(id: child.id, view: child, value: child.id(as: Selection.self))
            }
        }
    }

    var choices: [Option] { options.filter { $0.value != nil } }
}

@available(OpenSwiftUI_v1_0, *)
public struct _PickerValue<Style, SelectionValue> where Style: PickerStyle, SelectionValue: Hashable {
    var style: Style
    var content: PickerContent<SelectionValue>
}

private struct StyledPicker<Style: PickerStyle, Selection: Hashable>: PrimitiveView {
    var value: _PickerValue<Style, Selection>

    nonisolated static func _makeView(view: _GraphValue<Self>, inputs: _ViewInputs) -> _ViewOutputs {
        Style._makeView(value: view[\.value], inputs: inputs)
    }

    nonisolated static func _makeViewList(view: _GraphValue<Self>, inputs: _ViewListInputs) -> _ViewListOutputs {
        Style._makeViewList(value: view[\.value], inputs: inputs)
    }
}

extension PickerStyle {
    fileprivate func makePicker<Selection: Hashable>(_ content: PickerContent<Selection>) -> AnyView {
        AnyView(StyledPicker(value: _PickerValue(style: self, content: content)))
    }
}

private struct PickerStyleKey: EnvironmentKey {
    static var defaultValue: any PickerStyle { DefaultPickerStyle() }
}

extension EnvironmentValues {
    var pickerStyle: any PickerStyle {
        get { self[PickerStyleKey.self] }
        set { self[PickerStyleKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func pickerStyle<S>(_ style: S) -> some View where S: PickerStyle { environment(\.pickerStyle, style) }

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public func horizontalRadioGroupLayout() -> some View { environment(\.radioGroupIsHorizontal, true) }
}

private struct RadioGroupAxisKey: EnvironmentKey {
    static var defaultValue: Bool { false }
}

extension EnvironmentValues {
    fileprivate var radioGroupIsHorizontal: Bool {
        get { self[RadioGroupAxisKey.self] }
        set { self[RadioGroupAxisKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v1_0, *)
public struct DefaultPickerStyle: PickerStyle {
    nonisolated public init() {}

    public static func _makeView<SelectionValue>(value: _GraphValue<_PickerValue<DefaultPickerStyle, SelectionValue>>, inputs: _ViewInputs) -> _ViewOutputs where SelectionValue: Hashable {
        MenuPickerView<SelectionValue>.makeDebuggableView(view: value[\.look], inputs: inputs)
    }

    public static func _makeViewList<SelectionValue>(value: _GraphValue<_PickerValue<DefaultPickerStyle, SelectionValue>>, inputs: _ViewListInputs) -> _ViewListOutputs where SelectionValue: Hashable {
        MenuPickerView<SelectionValue>.makeDebuggableViewList(view: value[\.look], inputs: inputs)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension _PickerValue where Style == DefaultPickerStyle {
    fileprivate var look: MenuPickerView<SelectionValue> { MenuPickerView(picker: content) }
}

@available(OpenSwiftUI_v1_0, *)
extension PickerStyle where Self == DefaultPickerStyle {
    public static var automatic: DefaultPickerStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
public struct MenuPickerStyle: PickerStyle {
    nonisolated public init() {}

    public static func _makeView<SelectionValue>(value: _GraphValue<_PickerValue<MenuPickerStyle, SelectionValue>>, inputs: _ViewInputs) -> _ViewOutputs where SelectionValue: Hashable {
        MenuPickerView<SelectionValue>.makeDebuggableView(view: value[\.look], inputs: inputs)
    }

    public static func _makeViewList<SelectionValue>(value: _GraphValue<_PickerValue<MenuPickerStyle, SelectionValue>>, inputs: _ViewListInputs) -> _ViewListOutputs where SelectionValue: Hashable {
        MenuPickerView<SelectionValue>.makeDebuggableViewList(view: value[\.look], inputs: inputs)
    }
}

@available(OpenSwiftUI_v2_0, *)
extension _PickerValue where Style == MenuPickerStyle {
    fileprivate var look: MenuPickerView<SelectionValue> { MenuPickerView(picker: content) }
}

@available(OpenSwiftUI_v2_0, *)
extension PickerStyle where Self == MenuPickerStyle {
    public static var menu: MenuPickerStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct PopUpButtonPickerStyle: PickerStyle {
    nonisolated public init() {}

    public static func _makeView<SelectionValue>(value: _GraphValue<_PickerValue<PopUpButtonPickerStyle, SelectionValue>>, inputs: _ViewInputs) -> _ViewOutputs where SelectionValue: Hashable {
        MenuPickerView<SelectionValue>.makeDebuggableView(view: value[\.look], inputs: inputs)
    }

    public static func _makeViewList<SelectionValue>(value: _GraphValue<_PickerValue<PopUpButtonPickerStyle, SelectionValue>>, inputs: _ViewListInputs) -> _ViewListOutputs where SelectionValue: Hashable {
        MenuPickerView<SelectionValue>.makeDebuggableViewList(view: value[\.look], inputs: inputs)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension _PickerValue where Style == PopUpButtonPickerStyle {
    fileprivate var look: MenuPickerView<SelectionValue> { MenuPickerView(picker: content) }
}

@available(OpenSwiftUI_v1_0, *)
extension PickerStyle where Self == PopUpButtonPickerStyle {
    public static var popUpButton: PopUpButtonPickerStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct SegmentedPickerStyle: PickerStyle {
    nonisolated public init() {}

    public static func _makeView<SelectionValue>(value: _GraphValue<_PickerValue<SegmentedPickerStyle, SelectionValue>>, inputs: _ViewInputs) -> _ViewOutputs where SelectionValue: Hashable {
        SegmentedPickerView<SelectionValue>.makeDebuggableView(view: value[\.look], inputs: inputs)
    }

    public static func _makeViewList<SelectionValue>(value: _GraphValue<_PickerValue<SegmentedPickerStyle, SelectionValue>>, inputs: _ViewListInputs) -> _ViewListOutputs where SelectionValue: Hashable {
        SegmentedPickerView<SelectionValue>.makeDebuggableViewList(view: value[\.look], inputs: inputs)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension _PickerValue where Style == SegmentedPickerStyle {
    fileprivate var look: SegmentedPickerView<SelectionValue> { SegmentedPickerView(picker: content) }
}

@available(OpenSwiftUI_v1_0, *)
extension PickerStyle where Self == SegmentedPickerStyle {
    public static var segmented: SegmentedPickerStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct RadioGroupPickerStyle: PickerStyle {
    nonisolated public init() {}

    public static func _makeView<SelectionValue>(value: _GraphValue<_PickerValue<RadioGroupPickerStyle, SelectionValue>>, inputs: _ViewInputs) -> _ViewOutputs where SelectionValue: Hashable {
        RadioPickerView<SelectionValue>.makeDebuggableView(view: value[\.look], inputs: inputs)
    }

    public static func _makeViewList<SelectionValue>(value: _GraphValue<_PickerValue<RadioGroupPickerStyle, SelectionValue>>, inputs: _ViewListInputs) -> _ViewListOutputs where SelectionValue: Hashable {
        RadioPickerView<SelectionValue>.makeDebuggableViewList(view: value[\.look], inputs: inputs)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension _PickerValue where Style == RadioGroupPickerStyle {
    fileprivate var look: RadioPickerView<SelectionValue> { RadioPickerView(picker: content) }
}

@available(OpenSwiftUI_v1_0, *)
extension PickerStyle where Self == RadioGroupPickerStyle {
    public static var radioGroup: RadioGroupPickerStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
public struct InlinePickerStyle: PickerStyle {
    nonisolated public init() {}

    public static func _makeView<SelectionValue>(value: _GraphValue<_PickerValue<InlinePickerStyle, SelectionValue>>, inputs: _ViewInputs) -> _ViewOutputs where SelectionValue: Hashable {
        RadioPickerView<SelectionValue>.makeDebuggableView(view: value[\.look], inputs: inputs)
    }

    public static func _makeViewList<SelectionValue>(value: _GraphValue<_PickerValue<InlinePickerStyle, SelectionValue>>, inputs: _ViewListInputs) -> _ViewListOutputs where SelectionValue: Hashable {
        RadioPickerView<SelectionValue>.makeDebuggableViewList(view: value[\.look], inputs: inputs)
    }
}

@available(OpenSwiftUI_v2_0, *)
extension _PickerValue where Style == InlinePickerStyle {
    fileprivate var look: RadioPickerView<SelectionValue> { RadioPickerView(picker: content) }
}

@available(OpenSwiftUI_v2_0, *)
extension PickerStyle where Self == InlinePickerStyle {
    public static var inline: InlinePickerStyle { .init() }
}

@available(OpenSwiftUI_v5_0, *)
public struct PalettePickerStyle: PickerStyle {
    nonisolated public init() {}

    public static func _makeView<SelectionValue>(value: _GraphValue<_PickerValue<PalettePickerStyle, SelectionValue>>, inputs: _ViewInputs) -> _ViewOutputs where SelectionValue: Hashable {
        SegmentedPickerView<SelectionValue>.makeDebuggableView(view: value[\.look], inputs: inputs)
    }

    public static func _makeViewList<SelectionValue>(value: _GraphValue<_PickerValue<PalettePickerStyle, SelectionValue>>, inputs: _ViewListInputs) -> _ViewListOutputs where SelectionValue: Hashable {
        SegmentedPickerView<SelectionValue>.makeDebuggableViewList(view: value[\.look], inputs: inputs)
    }
}

@available(OpenSwiftUI_v5_0, *)
extension _PickerValue where Style == PalettePickerStyle {
    fileprivate var look: SegmentedPickerView<SelectionValue> { SegmentedPickerView(picker: content) }
}

@available(OpenSwiftUI_v5_0, *)
extension PickerStyle where Self == PalettePickerStyle {
    public static var palette: PalettePickerStyle { .init() }
}

// MARK: - Looks

/// The label in front of a control, unless it is hidden.
struct ControlRow<Control: View>: View {
    var label: AnyView
    var control: Control
    var alignment: VerticalAlignment

    nonisolated init(label: AnyView, alignment: VerticalAlignment = .firstTextBaseline, @ViewBuilder control: () -> Control) {
        self.label = label
        self.alignment = alignment
        self.control = control()
    }

    var body: some View {
        LabeledContent {
            if alignment == .center { control.controlBaseline() } else { control }
        } label: {
            label
        }
    }
}

private struct MenuPickerView<Selection: Hashable>: View {
    var picker: PickerContent<Selection>
    @State private var place = PlaceBox()
    @State private var source = MenuSource()
    @Environment(\.controlSize) private var controlSize
    @Environment(\.isEnabled) private var isEnabled

    nonisolated init(picker: PickerContent<Selection>) { self.picker = picker }

    var body: some View {
        ControlRow(label: picker.label) {
            StaticIf(StyleContextAcceptsPredicate<GroupedFormStyleContext>.self) { button(flat: true) } else: { button(flat: false) }
        }
    }

    private func button(flat: Bool) -> some View {
        let measures = ControlMeasures.of(controlSize)
        let choices = picker.choices, chosen = choices.first { $0.value == picker.selection.wrappedValue }
        return Pressable(role: nil, action: open) { pressed in
            HStack(spacing: 6) {
                // as wide as the widest, so that it does not jump when something else is chosen
                ZStack(alignment: .leading) {
                    if !flat { ForEach(choices.prefix(60)) { $0.view.hidden() } }
                    if let current = picker.current { current } else if let chosen { chosen.view }
                }
                if !flat { Spacer(minLength: 0) }
                PopUpArrows(accent: !flat).frame(width: flat ? 8 : 16, height: flat ? 11 : 16)
            }
            .labelStyle(.titleAndIcon)
            .lineLimit(1)
            .font(measures.font)
            .foregroundColor(isEnabled ? .primary : .primary.opacity(0.3))
            .padding(.leading, flat ? 4 : measures.inset - 1)
            .padding(.trailing, 3)
            .frame(minHeight: measures.height)
            .background { if !flat { ControlBezel(pressed: pressed, radius: measures.radius) } }
            .contentShape(Rectangle())
        }
        .background(PlaceReader(place: place))
        .background(MenuContent(source: source, content: MenuPickerItems(picker: picker, inline: true)))
        .layoutPriority(0.5)
        .accessibilityLabel(Text(verbatim: ""))
    }

    private func open() {
        guard let view = place.view else { return }
        let menu = NSMenu(), items = source.items
        menu.fill(with: items)
        let chosen = menu.items.first { $0.state == .on }
        menu.popUp(positioning: chosen, at: NSPoint(x: -10, y: view.isFlipped ? 2 : view.bounds.maxY - 2), in: view)
    }
}

/// Up and down: what says that a button opens a menu over itself.
private struct PopUpArrows: View {
    var accent: Bool
    @Environment(\.isEnabled) private var isEnabled

    struct Arrows: Shape {
        nonisolated func path(in r: CGRect) -> Path {
            var p = Path()
            let w: CGFloat = 5, h: CGFloat = 2.8, gap: CGFloat = 2
            p.move(to: CGPoint(x: r.midX - w / 2, y: r.midY - gap))
            p.addLine(to: CGPoint(x: r.midX, y: r.midY - gap - h))
            p.addLine(to: CGPoint(x: r.midX + w / 2, y: r.midY - gap))
            p.move(to: CGPoint(x: r.midX - w / 2, y: r.midY + gap))
            p.addLine(to: CGPoint(x: r.midX, y: r.midY + gap + h))
            p.addLine(to: CGPoint(x: r.midX + w / 2, y: r.midY + gap))
            return p
        }
    }

    var body: some View {
        ZStack {
            if accent { RoundedRectangle(cornerRadius: 4).fill(isEnabled ? Color.accentColor : Color.primary.opacity(0.1)) }
            Arrows().stroke(accent && isEnabled ? Color.white : Color.primary.opacity(isEnabled ? 0.7 : 0.3), style: StrokeStyle(lineWidth: 1.4, lineCap: .round, lineJoin: .round))
        }
    }
}

/// The choices as menu items with a check mark; a picker in a menu is a submenu unless it is inline.
private struct MenuPickerItems<Selection: Hashable>: View {
    var picker: PickerContent<Selection>
    var inline: Bool

    var body: some View {
        if inline {
            items
        } else {
            MenuBranch(label: picker.label, content: items, system: .menu)
        }
    }

    private var items: some View {
        ForEach(picker.options) { option in
            if let value = option.value {
                MenuLeaf(label: option.view, kind: .toggle(value == picker.selection.wrappedValue ? .on : .off, { picker.selection.wrappedValue = value }))
            } else {
                option.view
            }
        }
    }
}

private struct SegmentedPickerView<Selection: Hashable>: View {
    var picker: PickerContent<Selection>
    @Environment(\.controlSize) private var controlSize
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.colorScheme) private var colorScheme

    nonisolated init(picker: PickerContent<Selection>) { self.picker = picker }

    var body: some View {
        ControlRow(label: picker.label) {
            let measures = ControlMeasures.of(controlSize), choices = picker.choices, dark = colorScheme == .dark
            let at = choices.firstIndex { $0.value == picker.selection.wrappedValue }
            _VariadicView.Tree(_LayoutRoot(EvenSegments())) {
                ForEach(Array(choices.enumerated()), id: \.element.id) { i, option in
                    let chosen = i == at
                    Pressable(role: nil, action: { if let value = option.value { picker.selection.wrappedValue = value } }) { pressed in
                        option.view.lineLimit(1)
                            .font(measures.font)
                            .foregroundColor(chosen ? .white : isEnabled ? .primary : .primary.opacity(0.35))
                            .padding(.horizontal, measures.inset)
                            .frame(maxWidth: .infinity, minHeight: measures.height)
                            .background {
                                ZStack(alignment: .trailing) {
                                    if chosen {
                                        RoundedRectangle(cornerRadius: measures.radius).fill(Color.accentColor.opacity(isEnabled ? 1 : 0.45))
                                    } else if pressed {
                                        RoundedRectangle(cornerRadius: measures.radius).fill(Color.primary.opacity(0.1))
                                    } else {
                                        Color.clear
                                    }
                                    if i < choices.count - 1, !chosen, i + 1 != at {
                                        Color.primary.opacity(0.18).frame(width: 1).padding(.vertical, 4)
                                    }
                                }
                            }
                            .contentShape(Rectangle())
                    }
                    .accessibilityAddTraits(chosen ? [.isButton, .isSelected] : [.isButton])
                }
            }
            .background(RoundedRectangle(cornerRadius: measures.radius).fill(dark ? Color.white.opacity(0.14) : Color.black.opacity(0.08)))
        }
    }
}

/// Segments of one width that fill what is offered, but want no more than they need.
private struct EvenSegments: Layout {
    private func widest(_ subviews: Subviews) -> CGSize {
        subviews.reduce(.zero) {
            let size = $1.sizeThatFits(.unspecified)
            return CGSize(width: max($0.width, size.width), height: max($0.height, size.height))
        }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let one = widest(subviews), all = one.width * CGFloat(subviews.count)
        guard let width = proposal.width, width.isFinite else { return CGSize(width: all, height: one.height) }
        return CGSize(width: max(min(all, width), width), height: one.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let width = bounds.width / CGFloat(max(1, subviews.count))
        for (i, view) in subviews.enumerated() {
            view.place(at: CGPoint(x: bounds.minX + width * CGFloat(i), y: bounds.minY), anchor: .topLeading, proposal: ProposedViewSize(width: width, height: bounds.height))
        }
    }
}

private struct RadioPickerView<Selection: Hashable>: View {
    var picker: PickerContent<Selection>
    @Environment(\.radioGroupIsHorizontal) private var horizontal
    @Environment(\.isEnabled) private var isEnabled

    nonisolated init(picker: PickerContent<Selection>) { self.picker = picker }

    var body: some View {
        ControlRow(label: picker.label) {
            if horizontal {
                HStack(spacing: 14) { buttons }
            } else {
                VStack(alignment: .leading, spacing: 6) { buttons }
            }
        }
    }

    private var buttons: some View {
        ForEach(picker.choices) { option in
            let chosen = option.value == picker.selection.wrappedValue
            Pressable(role: nil, action: { if let value = option.value { picker.selection.wrappedValue = value } }) { pressed in
                HStack(spacing: 6) {
                    CheckMark(state: chosen ? .on : .off, pressed: pressed, round: true).frame(width: 14, height: 14)
                    option.view.foregroundColor(isEnabled ? nil : .primary.opacity(0.35))
                }
                .contentShape(Rectangle())
            }
            .accessibilityAddTraits(chosen ? [.isButton, .isSelected] : [.isButton])
        }
    }
}

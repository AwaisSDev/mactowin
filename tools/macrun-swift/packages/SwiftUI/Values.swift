//
//  Values.swift: controls for numbers, dates and colours, and buttons that hand something on. (maclayer)
//
//  replaces: SystemSliderStyle.swift Stepper.swift
//

public import AppKit
public import CoreTransferable
public import Foundation
public import OpenCoreGraphicsShims
public import UniformTypeIdentifiers

/// Whether a control is a row of a form, which has a place for its label.
struct InForm: ViewInputPredicate {
    static func evaluate(inputs: _GraphInputs) -> Bool {
        StyleContextAcceptsPredicate<ColumnsFormStyleContext>.evaluate(inputs: inputs) || StyleContextAcceptsPredicate<GroupedFormStyleContext>.evaluate(inputs: inputs)
    }
}

extension View {
    /// Controls without text stand on the line of the text beside them as if there were text in their middle.
    func controlBaseline() -> some View {
        alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 4.5 }.alignmentGuide(.lastTextBaseline) { $0[VerticalAlignment.center] + 4.5 }
    }
}

extension NSTextField {
    /// How high a field for one line is, with its border if it has one.
    var lineFieldHeight: CGFloat {
        let font = font ?? .systemFont(ofSize: 13)
        let line = ceil(font.ascender - font.descender)
        return isBezeled || isBordered ? max(22, line + 6) : line
    }
}

/// A field to write in: in a form with its label, elsewhere the label stands in it as long as it is empty.
struct FieldRow<Label: View, Field: View>: View {
    var label: Label
    var prompt: Text?
    var field: (Text?) -> Field

    nonisolated init(label: Label, prompt: Text?, @ViewBuilder field: @escaping (Text?) -> Field) {
        self.label = label
        self.prompt = prompt
        self.field = field
    }

    var body: some View {
        StaticIf(InForm.self) {
            LabeledContent { field(prompt).controlBaseline() } label: { TextFieldLabel(label: label) }
        } else: {
            field(prompt ?? label as? Text).controlBaseline()
        }
    }
}

// MARK: - Slider

private struct SystemSliderStyle: SliderStyle {
    func body(configuration: Slider<SliderStyleLabel, SliderStyleValueLabel>) -> some View {
        ControlRow(label: AnyView(configuration.label), alignment: .center) {
            HStack(spacing: 6) {
                if configuration.hasCustomMinMaxValueLabels { configuration._minimumValueLabel }
                PlatformSlider(value: configuration.$value, steps: configuration.discreteValueCount, onEditingChanged: configuration.onEditingChanged)
                if configuration.hasCustomMinMaxValueLabels { configuration._maximumValueLabel }
            }
        }
    }
}

private struct PlatformSlider: NSViewRepresentable {
    @Binding var value: Double
    var steps: Int
    var onEditingChanged: (Bool) -> Void

    final class Coordinator: NSObject {
        var parent: PlatformSlider
        private var editing = false

        init(_ parent: PlatformSlider) { self.parent = parent }

        @objc func valueChanged(_ sender: NSSlider) {
            let up = NSApp.currentEvent?.type == .leftMouseUp
            Update.dispatchImmediately(reason: nil) {
                if !editing {
                    editing = true
                    parent.onEditingChanged(true)
                }
                parent.value = sender.doubleValue
                if up {
                    editing = false
                    parent.onEditingChanged(false)
                }
            }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> NSSlider {
        let slider = NSSlider(value: value, minValue: 0, maxValue: 1, target: context.coordinator, action: #selector(Coordinator.valueChanged(_:)))
        slider.isContinuous = true
        return slider
    }

    func updateNSView(_ slider: NSSlider, context: Context) {
        context.coordinator.parent = self
        slider.isEnabled = context.environment.isEnabled
        let marks = steps > 1 && steps <= 64 ? steps : 0
        if slider.numberOfTickMarks != marks {
            slider.numberOfTickMarks = marks
            slider.allowsTickMarkValuesOnly = marks > 0
        }
        if slider.doubleValue != value { slider.doubleValue = value }
    }
}

extension AnySliderStyle {
    static let `default` = AnySliderStyle(style: SystemSliderStyle())
}

// MARK: - Stepper

@available(OpenSwiftUI_v1_0, *)
public struct Stepper<Label>: View where Label: View {
    private let label: Label
    private let onIncrement: (() -> Void)?
    private let onDecrement: (() -> Void)?
    private let onEditingChanged: (Bool) -> Void
    private let field: AnyView?

    nonisolated private init(_ label: Label, _ up: (() -> Void)?, _ down: (() -> Void)?, _ editing: @escaping (Bool) -> Void, field: AnyView? = nil) {
        self.label = label
        onIncrement = up
        onDecrement = down
        onEditingChanged = editing
        self.field = field
    }

    nonisolated public init(@ViewBuilder label: () -> Label, onIncrement: (() -> Void)?, onDecrement: (() -> Void)?, onEditingChanged: @escaping (Bool) -> Void = { _ in }) {
        self.init(label(), onIncrement, onDecrement, onEditingChanged)
    }

    @available(*, deprecated)
    nonisolated public init(onIncrement: (() -> Void)?, onDecrement: (() -> Void)?, onEditingChanged: @escaping (Bool) -> Void = { _ in },
                            @ViewBuilder label: () -> Label) {
        self.init(label(), onIncrement, onDecrement, onEditingChanged)
    }

    /// (A step that would leave the bounds ends at them; at them there is none.)
    nonisolated private static func steps<V>(_ value: Binding<V>, _ bounds: ClosedRange<V>?, _ step: V.Stride) -> (up: (() -> Void)?, down: (() -> Void)?) where V: Strideable {
        let now = value.wrappedValue
        func to(_ stride: V.Stride) -> (() -> Void)? {
            var new = now.advanced(by: stride)
            if let bounds {
                new = min(max(new, bounds.lowerBound), bounds.upperBound)
                if new == now { return nil }
            }
            return { value.wrappedValue = new }
        }
        return (to(step), to(0 - step))
    }

    nonisolated public init<V>(value: Binding<V>, step: V.Stride = 1, @ViewBuilder label: () -> Label, onEditingChanged: @escaping (Bool) -> Void = { _ in }) where V: Strideable {
        let steps = Self.steps(value, nil, step)
        self.init(label(), steps.up, steps.down, onEditingChanged)
    }

    nonisolated public init<V>(value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1, @ViewBuilder label: () -> Label,
                               onEditingChanged: @escaping (Bool) -> Void = { _ in }) where V: Strideable {
        let steps = Self.steps(value, bounds, step)
        self.init(label(), steps.up, steps.down, onEditingChanged)
    }

    @available(*, deprecated)
    nonisolated public init<V>(value: Binding<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }, @ViewBuilder label: () -> Label) where V: Strideable {
        self.init(value: value, step: step, label: label, onEditingChanged: onEditingChanged)
    }

    @available(*, deprecated)
    nonisolated public init<V>(value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in },
                               @ViewBuilder label: () -> Label) where V: Strideable {
        self.init(value: value, in: bounds, step: step, label: label, onEditingChanged: onEditingChanged)
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public init<F>(value: Binding<F.FormatInput>, step: F.FormatInput.Stride = 1, format: F, @ViewBuilder label: () -> Label,
                               onEditingChanged: @escaping (Bool) -> Void = { _ in })
    where F: ParseableFormatStyle, F.FormatInput: BinaryFloatingPoint, F.FormatOutput == String {
        let steps = Self.steps(value, nil, step)
        self.init(label(), steps.up, steps.down, onEditingChanged, field: AnyView(TextField(value: value, format: format) { EmptyView() }.frame(width: 60)))
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public init<F>(value: Binding<F.FormatInput>, in bounds: ClosedRange<F.FormatInput>, step: F.FormatInput.Stride = 1, format: F,
                               @ViewBuilder label: () -> Label, onEditingChanged: @escaping (Bool) -> Void = { _ in })
    where F: ParseableFormatStyle, F.FormatInput: BinaryFloatingPoint, F.FormatOutput == String {
        let steps = Self.steps(value, bounds, step)
        self.init(label(), steps.up, steps.down, onEditingChanged, field: AnyView(TextField(value: value, format: format) { EmptyView() }.frame(width: 60)))
    }

    public var body: some View {
        ControlRow(label: AnyView(label), alignment: .center) {
            HStack(spacing: 3) {
                field.map { $0.labelsHidden() }
                StepperButtons(up: onIncrement, down: onDecrement, editing: onEditingChanged)
            }
        }
    }
}

@available(*, unavailable)
extension Stepper: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension Stepper where Label == Text {
    nonisolated public init(_ titleKey: LocalizedStringKey, onIncrement: (() -> Void)?, onDecrement: (() -> Void)?, onEditingChanged: @escaping (Bool) -> Void = { _ in }) {
        self.init(Text(titleKey), onIncrement, onDecrement, onEditingChanged)
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, onIncrement: (() -> Void)?, onDecrement: (() -> Void)?, onEditingChanged: @escaping (Bool) -> Void = { _ in }) where S: StringProtocol {
        self.init(Text(title), onIncrement, onDecrement, onEditingChanged)
    }

    nonisolated public init<V>(_ titleKey: LocalizedStringKey, value: Binding<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }) where V: Strideable {
        self.init(value: value, step: step, label: { Text(titleKey) }, onEditingChanged: onEditingChanged)
    }

    @_disfavoredOverload
    nonisolated public init<S, V>(_ title: S, value: Binding<V>, step: V.Stride = 1, onEditingChanged: @escaping (Bool) -> Void = { _ in }) where S: StringProtocol, V: Strideable {
        self.init(value: value, step: step, label: { Text(title) }, onEditingChanged: onEditingChanged)
    }

    nonisolated public init<V>(_ titleKey: LocalizedStringKey, value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1,
                               onEditingChanged: @escaping (Bool) -> Void = { _ in }) where V: Strideable {
        self.init(value: value, in: bounds, step: step, label: { Text(titleKey) }, onEditingChanged: onEditingChanged)
    }

    @_disfavoredOverload
    nonisolated public init<S, V>(_ title: S, value: Binding<V>, in bounds: ClosedRange<V>, step: V.Stride = 1,
                                  onEditingChanged: @escaping (Bool) -> Void = { _ in }) where S: StringProtocol, V: Strideable {
        self.init(value: value, in: bounds, step: step, label: { Text(title) }, onEditingChanged: onEditingChanged)
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public init<F>(_ titleKey: LocalizedStringKey, value: Binding<F.FormatInput>, step: F.FormatInput.Stride = 1, format: F,
                               onEditingChanged: @escaping (Bool) -> Void = { _ in })
    where F: ParseableFormatStyle, F.FormatInput: BinaryFloatingPoint, F.FormatOutput == String {
        self.init(value: value, step: step, format: format, label: { Text(titleKey) }, onEditingChanged: onEditingChanged)
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public init<F>(_ titleKey: LocalizedStringKey, value: Binding<F.FormatInput>, in bounds: ClosedRange<F.FormatInput>, step: F.FormatInput.Stride = 1,
                               format: F, onEditingChanged: @escaping (Bool) -> Void = { _ in })
    where F: ParseableFormatStyle, F.FormatInput: BinaryFloatingPoint, F.FormatOutput == String {
        self.init(value: value, in: bounds, step: step, format: format, label: { Text(titleKey) }, onEditingChanged: onEditingChanged)
    }
}

/// The two small arrows.
struct StepperButtons: View {
    var up: (() -> Void)?
    var down: (() -> Void)?
    var editing: (Bool) -> Void = { _ in }
    @Environment(\.isEnabled) private var isEnabled

    init(up: (() -> Void)?, down: (() -> Void)?, editing: @escaping (Bool) -> Void = { _ in }) {
        self.up = up
        self.down = down
        self.editing = editing
    }

    private struct Arrow: Shape {
        var up: Bool
        nonisolated func path(in r: CGRect) -> Path {
            var p = Path()
            p.move(to: CGPoint(x: r.midX - 2.5, y: r.midY + (up ? 1.4 : -1.4)))
            p.addLine(to: CGPoint(x: r.midX, y: r.midY + (up ? -1.4 : 1.4)))
            p.addLine(to: CGPoint(x: r.midX + 2.5, y: r.midY + (up ? 1.4 : -1.4)))
            return p
        }
    }

    private func half(_ isUp: Bool, _ action: (() -> Void)?) -> some View {
        Pressable(role: nil, action: {
            guard let action else { return }
            editing(true)
            action()
            editing(false)
        }) { pressed in
            Arrow(up: isUp)
                .stroke(Color.primary.opacity(action != nil && isEnabled ? 0.8 : 0.25), style: StrokeStyle(lineWidth: 1.4, lineCap: .round, lineJoin: .round))
                .frame(width: 13, height: 10)
                .background(Color.primary.opacity(pressed && action != nil ? 0.15 : 0))
                .contentShape(Rectangle())
        }
        .disabled(action == nil)
        .accessibilityLabel(Text(verbatim: isUp ? "Increment" : "Decrement"))
    }

    var body: some View {
        VStack(spacing: 0) {
            half(true, up)
            half(false, down)
        }
        .padding(1)
        .background(ControlBezel(radius: 5))
        .fixedSize()
    }
}

// MARK: - ColorPicker

@available(OpenSwiftUI_v2_0, *)
public struct ColorPicker<Label>: View where Label: View {
    private let selection: Binding<CGColor>
    private let supportsOpacity: Bool
    private let label: Label

    nonisolated private init(cg: Binding<CGColor>, _ supportsOpacity: Bool, _ label: Label) {
        selection = cg
        self.supportsOpacity = supportsOpacity
        self.label = label
    }

    nonisolated public init(selection: Binding<Color>, supportsOpacity: Bool = true, @ViewBuilder label: () -> Label) {
        self.init(cg: Binding(get: { NSColor(selection.wrappedValue).cgColor }, set: { selection.wrappedValue = Color(cgColor: $0) }), supportsOpacity, label())
    }

    nonisolated public init(selection: Binding<CGColor>, supportsOpacity: Bool = true, @ViewBuilder label: () -> Label) {
        self.init(cg: selection, supportsOpacity, label())
    }

    public var body: some View {
        ControlRow(label: AnyView(label), alignment: .center) {
            ColorWell(color: selection, supportsOpacity: supportsOpacity).frame(width: 44, height: 24)
        }
    }
}

@available(*, unavailable)
extension ColorPicker: Sendable {}

@available(OpenSwiftUI_v2_0, *)
extension ColorPicker where Label == Text {
    nonisolated public init(_ titleKey: LocalizedStringKey, selection: Binding<Color>, supportsOpacity: Bool = true) {
        self.init(selection: selection, supportsOpacity: supportsOpacity) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, selection: Binding<Color>, supportsOpacity: Bool = true) where S: StringProtocol {
        self.init(selection: selection, supportsOpacity: supportsOpacity) { Text(title) }
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, selection: Binding<CGColor>, supportsOpacity: Bool = true) {
        self.init(selection: selection, supportsOpacity: supportsOpacity) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, selection: Binding<CGColor>, supportsOpacity: Bool = true) where S: StringProtocol {
        self.init(selection: selection, supportsOpacity: supportsOpacity) { Text(title) }
    }
}

private struct ColorWell: NSViewRepresentable {
    var color: Binding<CGColor>
    var supportsOpacity: Bool

    final class Coordinator: NSObject {
        var color: Binding<CGColor>

        init(_ color: Binding<CGColor>) { self.color = color }

        @objc func picked(_ well: NSColorWell) {
            Update.dispatchImmediately(reason: nil) { color.wrappedValue = well.color.cgColor }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator(color) }

    func makeNSView(context: Context) -> NSColorWell {
        let well = NSColorWell(frame: .zero)
        well.target = context.coordinator
        well.action = #selector(Coordinator.picked(_:))
        return well
    }

    func updateNSView(_ well: NSColorWell, context: Context) {
        context.coordinator.color = color
        well.isEnabled = context.environment.isEnabled
        if let new = NSColor(cgColor: color.wrappedValue), well.color.cgColor != color.wrappedValue { well.color = new }
    }
}

// MARK: - DatePicker

@available(OpenSwiftUI_v1_0, *)
public struct DatePickerComponents: OptionSet, Sendable {
    public let rawValue: UInt
    public init(rawValue: UInt) { self.rawValue = rawValue }
    public static let hourAndMinute = DatePickerComponents(rawValue: 0x60)
    public static let date = DatePickerComponents(rawValue: 0x1E)
}

@available(OpenSwiftUI_v1_0, *)
public struct DatePicker<Label>: View where Label: View {
    public typealias Components = DatePickerComponents

    private let selection: Binding<Date>
    private let least: Date?
    private let most: Date?
    private let components: Components
    private let label: Label

    nonisolated private init(_ selection: Binding<Date>, _ least: Date?, _ most: Date?, _ components: Components, _ label: Label) {
        self.selection = selection
        self.least = least
        self.most = most
        self.components = components
        self.label = label
    }

    nonisolated public init(selection: Binding<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date], @ViewBuilder label: () -> Label) {
        self.init(selection, nil, nil, displayedComponents, label())
    }

    nonisolated public init(selection: Binding<Date>, in range: ClosedRange<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date], @ViewBuilder label: () -> Label) {
        self.init(selection, range.lowerBound, range.upperBound, displayedComponents, label())
    }

    nonisolated public init(selection: Binding<Date>, in range: PartialRangeFrom<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date], @ViewBuilder label: () -> Label) {
        self.init(selection, range.lowerBound, nil, displayedComponents, label())
    }

    nonisolated public init(selection: Binding<Date>, in range: PartialRangeThrough<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date], @ViewBuilder label: () -> Label) {
        self.init(selection, nil, range.upperBound, displayedComponents, label())
    }

    @Environment(\.datePickerStyle) private var style

    public var body: some View {
        let limited = Binding<Date>(get: { selection.wrappedValue }, set: { new in
            var new = new
            if let least { new = max(new, least) }
            if let most { new = min(new, most) }
            selection.wrappedValue = new
        })
        ControlRow(label: AnyView(label), alignment: style is GraphicalDatePickerStyle ? .top : .center) {
            if style is GraphicalDatePickerStyle {
                VStack(spacing: 8) {
                    if components.contains(.date) { MonthView(date: limited, least: least, most: most) }
                    if components.contains(.hourAndMinute) { DateField(date: limited, components: .hourAndMinute, steps: true) }
                }
            } else {
                DateField(date: limited, components: components, steps: !(style is FieldDatePickerStyle) )
            }
        }
    }
}

@available(*, unavailable)
extension DatePicker: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension DatePicker where Label == Text {
    nonisolated public init(_ titleKey: LocalizedStringKey, selection: Binding<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date]) {
        self.init(selection: selection, displayedComponents: displayedComponents) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, selection: Binding<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date]) where S: StringProtocol {
        self.init(selection: selection, displayedComponents: displayedComponents) { Text(title) }
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, selection: Binding<Date>, in range: ClosedRange<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date]) {
        self.init(selection: selection, in: range, displayedComponents: displayedComponents) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, selection: Binding<Date>, in range: ClosedRange<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date]) where S: StringProtocol {
        self.init(selection: selection, in: range, displayedComponents: displayedComponents) { Text(title) }
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, selection: Binding<Date>, in range: PartialRangeFrom<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date]) {
        self.init(selection: selection, in: range, displayedComponents: displayedComponents) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, selection: Binding<Date>, in range: PartialRangeFrom<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date]) where S: StringProtocol {
        self.init(selection: selection, in: range, displayedComponents: displayedComponents) { Text(title) }
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, selection: Binding<Date>, in range: PartialRangeThrough<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date]) {
        self.init(selection: selection, in: range, displayedComponents: displayedComponents) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, selection: Binding<Date>, in range: PartialRangeThrough<Date>, displayedComponents: DatePicker<Label>.Components = [.hourAndMinute, .date]) where S: StringProtocol {
        self.init(selection: selection, in: range, displayedComponents: displayedComponents) { Text(title) }
    }
}

/// A date in parts; one of them is chosen, and goes up and down with the arrows.
private struct DateField: View {
    @Binding var date: Date
    var components: DatePickerComponents
    var steps: Bool
    @State private var chosen: Calendar.Component?
    @Environment(\.locale) private var locale
    @Environment(\.calendar) private var calendar
    @Environment(\.timeZone) private var timeZone
    @Environment(\.isEnabled) private var isEnabled
    @State private var typed = ""

    init(date: Binding<Date>, components: DatePickerComponents, steps: Bool) {
        _date = date
        self.components = components
        self.steps = steps
    }

    private struct Part: Identifiable {
        let id: Int
        let text: String
        let component: Calendar.Component?
    }

    private var zoned: Calendar {
        var calendar = calendar
        calendar.timeZone = timeZone
        return calendar
    }

    /// The text of the date as the user's language has it, cut where one number ends and the next begins.
    private var parts: [Part] {
        let formatter = DateFormatter()
        formatter.locale = locale
        formatter.timeZone = timeZone
        var template = ""
        if components.contains(.date) { template += "yMd" }
        if components.contains(.hourAndMinute) { template += "jmm" }
        let pattern = DateFormatter.dateFormat(fromTemplate: template, options: 0, locale: locale) ?? "M/d/y, h:mm a"
        var out: [Part] = [], quoted = false
        func add(_ letters: String) {
            let component: Calendar.Component? = switch letters.first {
            case "y": .year
            case "M", "L": .month
            case "d": .day
            case "h", "H", "K", "k": .hour
            case "m": .minute
            case "a": .era                                     // (stands for morning and afternoon)
            default: nil
            }
            formatter.dateFormat = letters
            out.append(Part(id: out.count, text: component == nil ? letters : formatter.string(from: date), component: component))
        }
        var run = ""
        for c in pattern {
            if c == "'" { quoted.toggle(); continue }
            if let last = run.last, last != c || !c.isLetter {
                add(run)
                run = ""
            }
            run.append(c)
            _ = quoted
        }
        if !run.isEmpty { add(run) }
        return out
    }

    private func step(_ by: Int) {
        let component = chosen ?? parts.first { $0.component != nil }?.component ?? .day
        chosen = component
        typed = ""
        let calendar = zoned
        if component == .era {
            let hour = calendar.component(.hour, from: date)
            date = calendar.date(byAdding: .hour, value: hour < 12 ? 12 : -12, to: date) ?? date
        } else {
            date = calendar.date(byAdding: component, value: by, to: date) ?? date
        }
    }

    private func type(_ digits: String) {
        guard let component = chosen, component != .era else { return }
        typed += digits
        let limit = component == .year ? 4 : 2
        if typed.count > limit { typed = digits }
        guard let number = Int(typed) else { return }
        var fields = zoned.dateComponents([.year, .month, .day, .hour, .minute, .second], from: date)
        switch component {
        case .year: if typed.count < 4 { return } else { fields.year = number }
        case .month: if (1...12).contains(number) { fields.month = number } else { return }
        case .day: if (1...31).contains(number) { fields.day = number } else { return }
        case .hour: if (0...23).contains(number) { fields.hour = number } else { return }
        case .minute: if (0...59).contains(number) { fields.minute = number } else { return }
        default: return
        }
        date = zoned.date(from: fields) ?? date
    }

    var body: some View {
        HStack(spacing: 4) {
            HStack(spacing: 0) {
                ForEach(parts) { part in
                    if let component = part.component {
                        Text(verbatim: part.text)
                            .foregroundColor(chosen == component ? .white : isEnabled ? .primary : .primary.opacity(0.35))
                            .padding(.horizontal, 1)
                            .background(RoundedRectangle(cornerRadius: 2).fill(chosen == component ? Color.accentColor : .clear))
                            .contentShape(Rectangle())
                            .onTapGesture {
                                chosen = component
                                typed = ""
                            }
                    } else {
                        Text(verbatim: part.text).foregroundColor(isEnabled ? .primary : .primary.opacity(0.35))
                    }
                }
            }
            .monospacedDigit()
            .font(.system(size: 13))
            .padding(.horizontal, 6)
            .frame(minHeight: 22)
            .background {
                ZStack {
                    Rectangle().fill(Color(nsColor: .textBackgroundColor))
                    Rectangle().strokeBorder(Color.primary.opacity(0.18), lineWidth: 1)
                }
            }
            .background(DateKeys(active: chosen != nil, step: step, type: type))
            if steps { StepperButtons(up: { step(1) }, down: { step(-1) }) }
        }
        .fixedSize()
    }
}

/// Hears digits and arrow keys once a part of a date is chosen.
private struct DateKeys: NSViewRepresentable {
    var active: Bool
    var step: (Int) -> Void
    var type: (String) -> Void

    final class Area: NSView {
        var step: ((Int) -> Void)?
        var type: ((String) -> Void)?

        override var acceptsFirstResponder: Bool { true }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func keyDown(with event: NSEvent) {
            let text = event.characters ?? ""
            Update.dispatchImmediately(reason: nil) {
                switch event.keyCode {
                case 126: step?(1)
                case 125: step?(-1)
                default: if !text.isEmpty, text.allSatisfy(\.isNumber) { type?(text) } else { super.keyDown(with: event) }
                }
            }
        }
    }

    func makeNSView(context: Context) -> Area { Area() }

    func updateNSView(_ view: Area, context: Context) {
        view.step = step
        view.type = type
        if active, view.window?.firstResponder !== view { DispatchQueue.main.async { view.window?.makeFirstResponder(view) } }
    }
}

/// A month to choose a day of.
private struct MonthView: View {
    @Binding var date: Date
    var least: Date?
    var most: Date?
    @State private var shown: Date?
    @Environment(\.calendar) private var calendar
    @Environment(\.locale) private var locale

    init(date: Binding<Date>, least: Date?, most: Date?) {
        _date = date
        self.least = least
        self.most = most
    }

    var body: some View {
        let month = calendar.dateInterval(of: .month, for: shown ?? date)?.start ?? date
        let days = calendar.range(of: .day, in: .month, for: month)?.count ?? 30
        let lead = (calendar.component(.weekday, from: month) - calendar.firstWeekday + 7) % 7
        let names = calendar.veryShortWeekdaySymbols
        let now = calendar.dateComponents([.year, .month, .day], from: date)
        let title = month.formatted(.dateTime.month(.wide).year().locale(locale))
        VStack(spacing: 6) {
            HStack {
                Text(verbatim: title).font(.system(size: 13, weight: .semibold))
                Spacer()
                Button { shown = calendar.date(byAdding: .month, value: -1, to: month) } label: { Image(systemName: "chevron.left") }.buttonStyle(.borderless)
                Button { shown = calendar.date(byAdding: .month, value: 1, to: month) } label: { Image(systemName: "chevron.right") }.buttonStyle(.borderless)
            }
            HStack(spacing: 0) {
                ForEach(0..<7, id: \.self) { i in
                    Text(verbatim: names[(i + calendar.firstWeekday - 1) % 7]).font(.system(size: 10)).foregroundColor(.secondary).frame(width: 24)
                }
            }
            ForEach(0..<((lead + days + 6) / 7), id: \.self) { week in
                HStack(spacing: 0) {
                    ForEach(0..<7, id: \.self) { i in
                        let day = week * 7 + i - lead + 1
                        if day >= 1, day <= days, let at = calendar.date(byAdding: .day, value: day - 1, to: month) {
                            let parts = calendar.dateComponents([.year, .month, .day], from: at), chosen = parts == now
                            let possible = (least.map { at >= calendar.startOfDay(for: $0) } ?? true) && (most.map { at <= $0 } ?? true)
                            Text(verbatim: String(day))
                                .font(.system(size: 12))
                                .foregroundColor(chosen ? .white : possible ? .primary : .primary.opacity(0.3))
                                .frame(width: 24, height: 20)
                                .background(Circle().fill(chosen ? Color.accentColor : .clear))
                                .contentShape(Rectangle())
                                .onTapGesture {
                                    guard possible else { return }
                                    let time = calendar.dateComponents([.hour, .minute, .second], from: date)
                                    date = calendar.date(byAdding: time, to: at) ?? at
                                }
                        } else {
                            Color.clear.frame(width: 24, height: 20)
                        }
                    }
                }
            }
        }
        .frame(width: 168)
    }
}

@available(OpenSwiftUI_v1_0, *)
@MainActor
@preconcurrency
public protocol DatePickerStyle {}

private struct DatePickerStyleKey: EnvironmentKey {
    static var defaultValue: any DatePickerStyle { DefaultDatePickerStyle() }
}

extension EnvironmentValues {
    var datePickerStyle: any DatePickerStyle {
        get { self[DatePickerStyleKey.self] }
        set { self[DatePickerStyleKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func datePickerStyle<S>(_ style: S) -> some View where S: DatePickerStyle { environment(\.datePickerStyle, style) }
}

@available(OpenSwiftUI_v1_0, *)
public struct DefaultDatePickerStyle: DatePickerStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v1_0, *)
extension DatePickerStyle where Self == DefaultDatePickerStyle {
    public static var automatic: DefaultDatePickerStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
public struct CompactDatePickerStyle: DatePickerStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v2_0, *)
extension DatePickerStyle where Self == CompactDatePickerStyle {
    public static var compact: CompactDatePickerStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct GraphicalDatePickerStyle: DatePickerStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v1_0, *)
extension DatePickerStyle where Self == GraphicalDatePickerStyle {
    public static var graphical: GraphicalDatePickerStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct StepperFieldDatePickerStyle: DatePickerStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v1_0, *)
extension DatePickerStyle where Self == StepperFieldDatePickerStyle {
    public static var stepperField: StepperFieldDatePickerStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct FieldDatePickerStyle: DatePickerStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v1_0, *)
extension DatePickerStyle where Self == FieldDatePickerStyle {
    public static var field: FieldDatePickerStyle { .init() }
}

// MARK: - Gauge

@available(OpenSwiftUI_v4_0, *)
public struct Gauge<Label, CurrentValueLabel, BoundsLabel, MarkedValueLabels>: View
where Label: View, CurrentValueLabel: View, BoundsLabel: View, MarkedValueLabels: View {
    private let value: Double
    private let label: Label
    private let current: CurrentValueLabel?
    private let least: BoundsLabel?
    private let most: BoundsLabel?
    @Environment(\.gaugeStyle) private var style

    nonisolated private init<V>(_ value: V, _ bounds: ClosedRange<V>, _ label: Label, _ current: CurrentValueLabel?, _ least: BoundsLabel?, _ most: BoundsLabel?)
    where V: BinaryFloatingPoint {
        let span = bounds.upperBound - bounds.lowerBound
        self.value = span > 0 ? min(max(Double((value - bounds.lowerBound) / span), 0), 1) : 0
        self.label = label
        self.current = current
        self.least = least
        self.most = most
    }

    nonisolated public init<V>(value: V, in bounds: ClosedRange<V> = 0...1, @ViewBuilder label: () -> Label)
    where CurrentValueLabel == EmptyView, BoundsLabel == EmptyView, MarkedValueLabels == EmptyView, V: BinaryFloatingPoint {
        self.init(value, bounds, label(), nil, nil, nil)
    }

    nonisolated public init<V>(value: V, in bounds: ClosedRange<V> = 0...1, @ViewBuilder label: () -> Label, @ViewBuilder currentValueLabel: () -> CurrentValueLabel)
    where BoundsLabel == EmptyView, MarkedValueLabels == EmptyView, V: BinaryFloatingPoint {
        self.init(value, bounds, label(), currentValueLabel(), nil, nil)
    }

    nonisolated public init<V>(value: V, in bounds: ClosedRange<V> = 0...1, @ViewBuilder label: () -> Label, @ViewBuilder currentValueLabel: () -> CurrentValueLabel,
                               @ViewBuilder minimumValueLabel: () -> BoundsLabel, @ViewBuilder maximumValueLabel: () -> BoundsLabel)
    where MarkedValueLabels == EmptyView, V: BinaryFloatingPoint {
        self.init(value, bounds, label(), currentValueLabel(), minimumValueLabel(), maximumValueLabel())
    }

    public var body: some View {
        AnyView(style.makeAny(GaugeStyleConfiguration(
            value: value, label: .init(view: AnyView(label)), currentValueLabel: current.map { .init(view: AnyView($0)) },
            minimumValueLabel: least.map { .init(view: AnyView($0)) }, maximumValueLabel: most.map { .init(view: AnyView($0)) })))
    }
}

@available(*, unavailable)
extension Gauge: Sendable {}

@available(OpenSwiftUI_v4_0, *)
public struct GaugeStyleConfiguration {
    public struct Label: View { let view: AnyView; public var body: some View { view } }
    public struct CurrentValueLabel: View { let view: AnyView; public var body: some View { view } }
    public struct MinimumValueLabel: View { let view: AnyView; public var body: some View { view } }
    public struct MaximumValueLabel: View { let view: AnyView; public var body: some View { view } }
    public struct MarkedValueLabel: View { let view: AnyView; public var body: some View { view } }

    public var value: Double
    public var label: GaugeStyleConfiguration.Label
    public var currentValueLabel: GaugeStyleConfiguration.CurrentValueLabel?
    public var minimumValueLabel: GaugeStyleConfiguration.MinimumValueLabel?
    public var maximumValueLabel: GaugeStyleConfiguration.MaximumValueLabel?
}

@available(OpenSwiftUI_v4_0, *)
@MainActor
@preconcurrency
public protocol GaugeStyle {
    associatedtype Body: View

    @ViewBuilder
    func makeBody(configuration: Self.Configuration) -> Self.Body

    typealias Configuration = GaugeStyleConfiguration
}

extension GaugeStyle {
    fileprivate func makeAny(_ configuration: GaugeStyleConfiguration) -> any View { makeBody(configuration: configuration) }
}

private struct GaugeStyleKey: EnvironmentKey {
    static var defaultValue: any GaugeStyle { DefaultGaugeStyle() }
}

extension EnvironmentValues {
    fileprivate var gaugeStyle: any GaugeStyle {
        get { self[GaugeStyleKey.self] }
        set { self[GaugeStyleKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    nonisolated public func gaugeStyle<S>(_ style: S) -> some View where S: GaugeStyle { environment(\.gaugeStyle, style) }
}

private struct GaugeBar: View {
    var configuration: GaugeStyleConfiguration
    var height: CGFloat
    var filled: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            configuration.label
            HStack(spacing: 6) {
                configuration.minimumValueLabel
                GeometryReader { place in
                    ZStack(alignment: .leading) {
                        Capsule().fill(filled ? Color.primary.opacity(0.12) : Color.accentColor.opacity(0.35))
                        if filled {
                            Capsule().fill(.tint).frame(width: max(height, place.size.width * configuration.value))
                        } else {
                            Circle().fill(Color.white).overlay(Circle().stroke(Color.black.opacity(0.4), lineWidth: 1)).frame(width: height, height: height)
                                .offset(x: (place.size.width - height) * configuration.value)
                        }
                    }
                }
                .frame(height: height)
                configuration.maximumValueLabel
            }
            configuration.currentValueLabel?.font(.system(size: 11)).foregroundColor(.secondary)
        }
    }
}

private struct GaugeRing: View {
    var configuration: GaugeStyleConfiguration
    var open: Bool
    var filled: Bool

    var body: some View {
        let from = open ? 0.0 : 0.0, sweep = open ? 0.75 : 1.0
        ZStack {
            Circle().trim(from: from, to: sweep).stroke(filled ? Color.primary.opacity(0.15) : Color.accentColor.opacity(0.7), style: StrokeStyle(lineWidth: 6, lineCap: .round))
                .rotationEffect(.degrees(open ? 135 : -90))
            if filled {
                Circle().trim(from: 0, to: max(0.001, sweep * configuration.value)).stroke(.tint, style: StrokeStyle(lineWidth: 6, lineCap: .round))
                    .rotationEffect(.degrees(open ? 135 : -90))
            } else {
                Circle().fill(Color.primary).frame(width: 7, height: 7).offset(y: -26)
                    .rotationEffect(.degrees((open ? 225 : 0) + 360 * sweep * configuration.value))
            }
            configuration.currentValueLabel?.font(.system(size: 15, weight: .medium))
            if open {
                HStack(spacing: 4) {
                    if let least = configuration.minimumValueLabel, let most = configuration.maximumValueLabel {
                        least
                        most
                    } else {
                        configuration.label
                    }
                }
                .font(.system(size: 9))
                .offset(y: 24)
            }
        }
        .frame(width: 58, height: 58)
    }
}

@available(OpenSwiftUI_v4_0, *)
public struct DefaultGaugeStyle: GaugeStyle {
    nonisolated public init() {}
    public func makeBody(configuration: DefaultGaugeStyle.Configuration) -> some View { GaugeBar(configuration: configuration, height: 6, filled: true) }
}

@available(OpenSwiftUI_v4_0, *)
extension GaugeStyle where Self == DefaultGaugeStyle {
    public static var automatic: DefaultGaugeStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
public struct LinearCapacityGaugeStyle: GaugeStyle {
    nonisolated public init() {}
    public func makeBody(configuration: LinearCapacityGaugeStyle.Configuration) -> some View { GaugeBar(configuration: configuration, height: 6, filled: true) }
}

@available(OpenSwiftUI_v4_0, *)
extension GaugeStyle where Self == LinearCapacityGaugeStyle {
    public static var linearCapacity: LinearCapacityGaugeStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
public struct AccessoryLinearGaugeStyle: GaugeStyle {
    nonisolated public init() {}
    public func makeBody(configuration: AccessoryLinearGaugeStyle.Configuration) -> some View { GaugeBar(configuration: configuration, height: 7, filled: false) }
}

@available(OpenSwiftUI_v4_0, *)
extension GaugeStyle where Self == AccessoryLinearGaugeStyle {
    public static var accessoryLinear: AccessoryLinearGaugeStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
public struct AccessoryLinearCapacityGaugeStyle: GaugeStyle {
    nonisolated public init() {}
    public func makeBody(configuration: AccessoryLinearCapacityGaugeStyle.Configuration) -> some View { GaugeBar(configuration: configuration, height: 7, filled: true) }
}

@available(OpenSwiftUI_v4_0, *)
extension GaugeStyle where Self == AccessoryLinearCapacityGaugeStyle {
    public static var accessoryLinearCapacity: AccessoryLinearCapacityGaugeStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
public struct AccessoryCircularGaugeStyle: GaugeStyle {
    nonisolated public init() {}
    public func makeBody(configuration: AccessoryCircularGaugeStyle.Configuration) -> some View { GaugeRing(configuration: configuration, open: true, filled: false) }
}

@available(OpenSwiftUI_v4_0, *)
extension GaugeStyle where Self == AccessoryCircularGaugeStyle {
    public static var accessoryCircular: AccessoryCircularGaugeStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
public struct AccessoryCircularCapacityGaugeStyle: GaugeStyle {
    nonisolated public init() {}
    public func makeBody(configuration: AccessoryCircularCapacityGaugeStyle.Configuration) -> some View { GaugeRing(configuration: configuration, open: false, filled: true) }
}

@available(OpenSwiftUI_v4_0, *)
extension GaugeStyle where Self == AccessoryCircularCapacityGaugeStyle {
    public static var accessoryCircularCapacity: AccessoryCircularCapacityGaugeStyle { .init() }
}

// MARK: - Handing things on

@available(OpenSwiftUI_v4_0, *)
public struct SharePreview<Image, Icon> {
    let title: String
}

@available(OpenSwiftUI_v4_0, *)
extension SharePreview where Image == Never, Icon == Never {
    public init(_ titleKey: LocalizedStringKey) { title = titleKey.key }
    @_disfavoredOverload
    public init<S>(_ title: S) where S: StringProtocol { self.title = String(title) }
}

@available(OpenSwiftUI_v4_0, *)
extension SharePreview where Image: Transferable, Icon == Never {
    public init(_ titleKey: LocalizedStringKey, image: Image) { title = titleKey.key }
    @_disfavoredOverload
    public init<S>(_ title: S, image: Image) where S: StringProtocol { self.title = String(title) }
}

/// Offers its items to other programs; here they are put on the clipboard, or a link is opened.
@available(OpenSwiftUI_v4_0, *)
public struct ShareLink<Data, PreviewImage, PreviewIcon, Label>: View where Data: RandomAccessCollection, Data.Element: Transferable, Label: View {
    private let items: Data
    private let label: Label

    nonisolated fileprivate init(_ items: Data, _ label: Label) {
        self.items = items
        self.label = label
    }

    public var body: some View {
        Button { ShareSheet.show(Array(items)) } label: { label }
    }
}

@available(*, unavailable)
extension ShareLink: Sendable {}

@MainActor
private enum ShareSheet {
    static func show<Item: Transferable>(_ items: [Item]) {
        let board = NSPasteboard.general
        board.clearContents()
        var texts: [String] = []
        for item in items {
            if let url = item as? URL { texts.append(url.absoluteString) } else if let text = item as? String { texts.append(text) }
        }
        if !texts.isEmpty { return _ = board.setString(texts.joined(separator: "\n"), forType: .string) }
        for item in items {
            let provider = NSItemProvider()
            provider.register(item)
            for type in provider.registeredTypeIdentifiers {
                _ = provider.loadDataRepresentation(forTypeIdentifier: type) { data, _ in
                    guard let data else { return }
                    DispatchQueue.main.async { board.setData(data, forType: NSPasteboard.PasteboardType(type)) }
                }
            }
        }
    }
}

@available(OpenSwiftUI_v4_0, *)
public struct DefaultShareLinkLabel: View {
    let title: Text?
    public var body: some View { SwiftUI.Label { title ?? Text(verbatim: "Share…") } icon: { Image(systemName: "square.and.arrow.up") } }
}

@available(OpenSwiftUI_v4_0, *)
extension ShareLink where PreviewImage == Never, PreviewIcon == Never {
    nonisolated public init(items: Data, subject: Text? = nil, message: Text? = nil, @ViewBuilder label: () -> Label) { self.init(items, label()) }

    nonisolated public init(item: URL, subject: Text? = nil, message: Text? = nil, @ViewBuilder label: () -> Label) where Data == CollectionOfOne<URL> {
        self.init(CollectionOfOne(item), label())
    }

    nonisolated public init(item: URL, subject: Text? = nil, message: Text? = nil) where Data == CollectionOfOne<URL>, Label == DefaultShareLinkLabel {
        self.init(CollectionOfOne(item), DefaultShareLinkLabel(title: nil))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, item: URL, subject: Text? = nil, message: Text? = nil) where Data == CollectionOfOne<URL>, Label == DefaultShareLinkLabel {
        self.init(CollectionOfOne(item), DefaultShareLinkLabel(title: Text(titleKey)))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, item: URL, subject: Text? = nil, message: Text? = nil) where Data == CollectionOfOne<URL>, Label == DefaultShareLinkLabel, S: StringProtocol {
        self.init(CollectionOfOne(item), DefaultShareLinkLabel(title: Text(title)))
    }

    nonisolated public init(item: String, subject: Text? = nil, message: Text? = nil, @ViewBuilder label: () -> Label) where Data == CollectionOfOne<String> {
        self.init(CollectionOfOne(item), label())
    }

    nonisolated public init(item: String, subject: Text? = nil, message: Text? = nil) where Data == CollectionOfOne<String>, Label == DefaultShareLinkLabel {
        self.init(CollectionOfOne(item), DefaultShareLinkLabel(title: nil))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, item: String, subject: Text? = nil, message: Text? = nil) where Data == CollectionOfOne<String>, Label == DefaultShareLinkLabel {
        self.init(CollectionOfOne(item), DefaultShareLinkLabel(title: Text(titleKey)))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, item: String, subject: Text? = nil, message: Text? = nil) where Data == CollectionOfOne<String>, Label == DefaultShareLinkLabel, S: StringProtocol {
        self.init(CollectionOfOne(item), DefaultShareLinkLabel(title: Text(title)))
    }
}

@available(OpenSwiftUI_v4_0, *)
extension ShareLink {
    nonisolated public init<I>(item: I, subject: Text? = nil, message: Text? = nil, preview: SharePreview<PreviewImage, PreviewIcon>, @ViewBuilder label: () -> Label)
    where Data == CollectionOfOne<I>, I: Transferable {
        self.init(CollectionOfOne(item), label())
    }

    nonisolated public init<I>(item: I, subject: Text? = nil, message: Text? = nil, preview: SharePreview<PreviewImage, PreviewIcon>)
    where Data == CollectionOfOne<I>, I: Transferable, Label == DefaultShareLinkLabel {
        self.init(CollectionOfOne(item), DefaultShareLinkLabel(title: nil))
    }
}

@available(OpenSwiftUI_v2_0, *)
public struct PasteButton: View {
    private let types: [String]
    private let action: ([NSItemProvider]) -> Void

    nonisolated public init(supportedContentTypes: [UTType], payloadAction: @escaping ([NSItemProvider]) -> Void) {
        types = supportedContentTypes.map(\.identifier)
        action = payloadAction
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public init<T>(payloadType: T.Type, onPaste: @escaping ([T]) -> Void) where T: Transferable {
        types = []
        action = { providers in
            let group = DispatchGroup(), lock = NSLock()
            var found: [T] = []
            for provider in providers {
                group.enter()
                _ = provider.loadTransferable(type: T.self) { result in
                    if case let .success(value) = result {
                        lock.lock()
                        found.append(value)
                        lock.unlock()
                    }
                    group.leave()
                }
            }
            group.notify(queue: .main) { if !found.isEmpty { onPaste(found) } }
        }
    }

    public var body: some View {
        Button {
            let providers = (NSPasteboard.general.pasteboardItems ?? []).map { item -> NSItemProvider in
                let provider = NSItemProvider()
                for type in item.types where types.isEmpty || types.contains(where: { UTType(type.rawValue)?.conforms(to: UTType($0) ?? .data) ?? (type.rawValue == $0) }) {
                    guard let data = item.data(forType: type) else { continue }
                    provider.registerDataRepresentation(forTypeIdentifier: type.rawValue, visibility: .all) { done in
                        done(data, nil)
                        return nil
                    }
                }
                return provider
            }
            action(providers)
        } label: {
            Text(verbatim: "Paste")
        }
    }
}

private struct RenameActionKey: EnvironmentKey {
    static var defaultValue: RenameAction? { nil }
}

@available(OpenSwiftUI_v4_0, *)
public struct RenameAction {
    let action: () -> Void
    public func callAsFunction() { action() }
}

@available(OpenSwiftUI_v4_0, *)
extension EnvironmentValues {
    public var rename: RenameAction? {
        get { self[RenameActionKey.self] }
        set { self[RenameActionKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    nonisolated public func renameAction(_ action: @escaping () -> Void) -> some View { environment(\.rename, RenameAction(action: action)) }
    nonisolated public func renameAction(_ isFocused: FocusState<Bool>.Binding) -> some View { environment(\.rename, RenameAction { isFocused.wrappedValue = true }) }
}

@available(OpenSwiftUI_v4_0, *)
public struct RenameButton<Label>: View where Label: View {
    let label: Label
    @Environment(\.rename) private var rename

    public var body: some View { Button { rename?() } label: { label }.disabled(rename == nil) }
}

@available(OpenSwiftUI_v4_0, *)
extension RenameButton where Label == SwiftUI.Label<Text, Image> {
    nonisolated public init() { self.init(label: SwiftUI.Label("Rename", systemImage: "pencil")) }
}

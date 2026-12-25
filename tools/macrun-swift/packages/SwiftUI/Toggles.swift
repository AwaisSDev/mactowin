//
//  Toggles.swift: checkboxes, switches and buttons that stay down; in menus, items with a check mark. (maclayer)
//
//  replaces: Toggle.swift ToggleStyle.swift CheckboxToggleStyle.swift
//

public import AppKit
#if canImport(DeveloperToolsSupport)
public import DeveloperToolsSupport
#endif

@available(OpenSwiftUI_v1_0, *)
public struct Toggle<Label>: View where Label: View {
    @Binding var toggleState: ToggleState
    var label: Label

    nonisolated init(toggleState: Binding<ToggleState>, label: Label) {
        _toggleState = toggleState
        self.label = label
    }

    nonisolated private init<C>(toggledOn sources: C, label: Label) where C: Collection, C.Element == Binding<Bool> {
        self.init(toggleState: Binding(get: { ToggleState.stateFor(item: true, in: sources) }, set: { value in
            for source in sources { source.wrappedValue = value == .on }
        }), label: label)
    }

    nonisolated public init(isOn: Binding<Bool>, @ViewBuilder label: () -> Label) {
        self.init(toggleState: isOn.projecting(BoolToggleState()), label: label())
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public init<C>(sources: C, isOn: KeyPath<C.Element, Binding<Bool>>, @ViewBuilder label: () -> Label) where C: RandomAccessCollection {
        self.init(toggledOn: sources.map { $0[keyPath: isOn] }, label: label())
    }

    public var body: some View {
        StaticIf(InMenu.self) {
            MenuLeaf(label: label, kind: .toggle(toggleState, { toggleState.toggle() }))
        } else: {
            ResolvedToggleStyle(configuration: ToggleStyleConfiguration(
                label: .init(), isOn: $toggleState.projecting(ToggleStateBool()), toggleState: $toggleState, isMixed: toggleState == .mixed
            )).viewAlias(ToggleStyleConfiguration.Label.self) { label }
        }
    }
}

@available(*, unavailable)
extension Toggle: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension Toggle where Label == ToggleStyleConfiguration.Label {
    nonisolated public init(_ configuration: ToggleStyleConfiguration) {
        self.init(toggleState: configuration.stateBinding, label: configuration.label)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension Toggle where Label == Text {
    nonisolated public init(_ titleKey: LocalizedStringKey, isOn: Binding<Bool>) {
        self.init(isOn: isOn) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, isOn: Binding<Bool>) where S: StringProtocol {
        self.init(isOn: isOn) { Text(title) }
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public init<C>(_ titleKey: LocalizedStringKey, sources: C, isOn: KeyPath<C.Element, Binding<Bool>>) where C: RandomAccessCollection {
        self.init(sources: sources, isOn: isOn) { Text(titleKey) }
    }

    @available(OpenSwiftUI_v3_0, *)
    @_disfavoredOverload
    nonisolated public init<S, C>(_ title: S, sources: C, isOn: KeyPath<C.Element, Binding<Bool>>) where S: StringProtocol, C: RandomAccessCollection {
        self.init(sources: sources, isOn: isOn) { Text(title) }
    }
}

@available(OpenSwiftUI_v2_0, *)
extension Toggle where Label == SwiftUI.Label<Text, Image> {
    nonisolated public init(_ titleKey: LocalizedStringKey, systemImage: String, isOn: Binding<Bool>) {
        self.init(isOn: isOn) { SwiftUI.Label(titleKey, systemImage: systemImage) }
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, systemImage: String, isOn: Binding<Bool>) where S: StringProtocol {
        self.init(isOn: isOn) { SwiftUI.Label(title, systemImage: systemImage) }
    }

    #if canImport(DeveloperToolsSupport)
    nonisolated public init(_ titleKey: LocalizedStringKey, image: ImageResource, isOn: Binding<Bool>) {
        self.init(isOn: isOn) { SwiftUI.Label(titleKey, image: image) }
    }
    #endif
}

private struct BoolToggleState: Projection {
    func get(base: Bool) -> ToggleState { base ? .on : .off }
    func set(base: inout Bool, newValue: ToggleState) { base = newValue == .on }
}

struct ToggleStateBool: Projection {
    func get(base: ToggleState) -> Bool { base == .on }
    func set(base: inout ToggleState, newValue: Bool) { base = newValue ? .on : .off }
}

// MARK: - Styles

@available(OpenSwiftUI_v1_0, *)
@MainActor
@preconcurrency
public protocol ToggleStyle {
    associatedtype Body: View

    @ViewBuilder
    func makeBody(configuration: Configuration) -> Self.Body

    typealias Configuration = ToggleStyleConfiguration
}

@available(OpenSwiftUI_v1_0, *)
public struct ToggleStyleConfiguration {
    @MainActor
    @preconcurrency
    public struct Label: ViewAlias {
        public typealias Body = Never
        nonisolated init() {}
    }

    public let label: ToggleStyleConfiguration.Label

    @Binding public var isOn: Bool
    @Binding private var toggleState: ToggleState

    var stateBinding: Binding<ToggleState> { $toggleState }

    @available(OpenSwiftUI_v4_0, *)
    public var isMixed: Bool

    nonisolated init(label: ToggleStyleConfiguration.Label, isOn: Binding<Bool>, toggleState: Binding<ToggleState>, isMixed: Bool) {
        self.label = label
        _isOn = isOn
        _toggleState = toggleState
        self.isMixed = isMixed
    }
}

@available(*, unavailable)
extension ToggleStyleConfiguration: Sendable {}

@available(*, unavailable)
extension ToggleStyleConfiguration.Label: Sendable {}

struct ResolvedToggleStyle: StyleableView {
    var configuration: ToggleStyleConfiguration

    static let defaultStyleModifier = ToggleStyleModifier(style: DefaultToggleStyle())
}

struct ToggleStyleModifier<Style>: StyleModifier where Style: ToggleStyle {
    var style: Style

    nonisolated init(style: Style) { self.style = style }

    func styleBody(configuration: ToggleStyleConfiguration) -> Style.Body { style.makeBody(configuration: configuration) }
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func toggleStyle<S>(_ style: S) -> some View where S: ToggleStyle { modifier(ToggleStyleModifier(style: style)) }
}

/// A checkbox; in a grouped form a switch, in a toolbar a button.
@available(OpenSwiftUI_v1_0, *)
public struct DefaultToggleStyle: ToggleStyle {
    nonisolated public init() {}

    public func makeBody(configuration: DefaultToggleStyle.Configuration) -> some View {
        StaticIf(StyleContextAcceptsPredicate<GroupedFormStyleContext>.self) {
            Toggle(configuration).toggleStyle(SwitchToggleStyle())
        } else: {
            StaticIf(StyleContextAcceptsPredicate<ToolbarStyleContext>.self) {
                Toggle(configuration).toggleStyle(ButtonToggleStyle())
            } else: {
                Checkbox(state: configuration.stateBinding, label: configuration.label)
            }
        }
    }
}

@available(OpenSwiftUI_v1_0, *)
extension ToggleStyle where Self == DefaultToggleStyle {
    @_alwaysEmitIntoClient
    public static var automatic: DefaultToggleStyle { .init() }
}

@available(OpenSwiftUI_v3_0, *)
public struct ButtonToggleStyle: ToggleStyle {
    nonisolated public init() {}

    public func makeBody(configuration: ButtonToggleStyle.Configuration) -> some View {
        ToggleButton(state: configuration.stateBinding, label: configuration.label)
    }
}

@available(OpenSwiftUI_v3_0, *)
extension ToggleStyle where Self == ButtonToggleStyle {
    @_alwaysEmitIntoClient
    public static var button: ButtonToggleStyle { .init() }
}

private struct ToggleButton<Label: View>: View {
    @Binding var state: ToggleState
    var label: Label

    var body: some View {
        StaticIf(StyleContextAcceptsPredicate<ToolbarStyleContext>.self) {
            Button { state.toggle() } label: { label.foregroundColor(state == .on ? .accentColor : nil) }
        } else: {
            Pressable(role: nil, action: { state.toggle() }) { pressed in
                PushedLabel(on: state == .on, pressed: pressed, label: label)
            }
        }
    }
}

private struct PushedLabel<Label: View>: View {
    var on: Bool
    var pressed: Bool
    var label: Label
    @Environment(\.controlSize) private var controlSize
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        let measures = ControlMeasures.of(controlSize)
        label.lineLimit(1)
            .font(measures.font)
            .foregroundColor(on ? .white : isEnabled ? .primary : .primary.opacity(0.3))
            .padding(.horizontal, measures.inset)
            .frame(minHeight: measures.height)
            .background(ControlBezel(pressed: pressed, fill: on ? Color.accentColor.opacity(isEnabled ? 1 : 0.4) : nil, radius: measures.radius))
            .contentShape(Rectangle())
            .controlWidth()
    }
}

// MARK: Checkbox

@available(OpenSwiftUI_v1_0, *)
public struct CheckboxToggleStyle: ToggleStyle {
    nonisolated public init() {}

    public func makeBody(configuration: CheckboxToggleStyle.Configuration) -> some View {
        Checkbox(state: configuration.stateBinding, label: configuration.label)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension ToggleStyle where Self == CheckboxToggleStyle {
    @_alwaysEmitIntoClient
    public static var checkbox: CheckboxToggleStyle { .init() }
}

private struct Checkbox<Label: View>: View {
    @Binding var state: ToggleState
    var label: Label
    @Environment(\.controlSize) private var controlSize
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.labelsVisibility) private var labelsVisibility

    var body: some View {
        let side: CGFloat = controlSize == .mini ? 10 : controlSize == .small ? 12 : 14
        Pressable(role: nil, action: { state.toggle() }) { pressed in
            HStack(alignment: .center, spacing: 6) {
                CheckMark(state: state, pressed: pressed, round: false).frame(width: side, height: side)
                if labelsVisibility != .hidden {
                    label.foregroundColor(isEnabled ? nil : .primary.opacity(0.35))
                }
            }
            .contentShape(Rectangle())
        }
        .accessibilityAddTraits(state == .on ? .isSelected : [])
        .controlWidth()
    }
}

/// The box of a checkbox or the circle of a radio button.
struct CheckMark: View {
    var state: ToggleState
    var pressed: Bool
    var round: Bool
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.accentColor) private var tint

    struct Mark: Shape {
        var mixed: Bool

        nonisolated func path(in r: CGRect) -> Path {
            var p = Path()
            if mixed {
                p.move(to: CGPoint(x: r.minX + r.width * 0.25, y: r.midY))
                p.addLine(to: CGPoint(x: r.maxX - r.width * 0.25, y: r.midY))
            } else {
                p.move(to: CGPoint(x: r.minX + r.width * 0.24, y: r.minY + r.height * 0.52))
                p.addLine(to: CGPoint(x: r.minX + r.width * 0.43, y: r.minY + r.height * 0.72))
                p.addLine(to: CGPoint(x: r.minX + r.width * 0.77, y: r.minY + r.height * 0.27))
            }
            return p
        }
    }

    var body: some View {
        let on = state != .off, dark = colorScheme == .dark
        let ground: Color = on ? (tint ?? .accentColor).opacity(isEnabled ? 1 : 0.4) : dark ? Color(white: 0.3) : .white
        ZStack {
            if round {
                Circle().fill(ground)
                Circle().strokeBorder(Color.black.opacity(on ? 0.12 : isEnabled ? 0.3 : 0.15), lineWidth: 1)
                if on { Circle().fill(Color.white).padding(4) }
                if pressed { Circle().fill(Color.black.opacity(0.12)) }
            } else {
                RoundedRectangle(cornerRadius: 3.5).fill(ground)
                RoundedRectangle(cornerRadius: 3.5).strokeBorder(Color.black.opacity(on ? 0.12 : isEnabled ? 0.3 : 0.15), lineWidth: 1)
                if on { Mark(mixed: state == .mixed).stroke(Color.white, style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round)) }
                if pressed { RoundedRectangle(cornerRadius: 3.5).fill(Color.black.opacity(0.12)) }
            }
        }
    }
}

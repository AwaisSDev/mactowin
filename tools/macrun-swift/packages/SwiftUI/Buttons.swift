//
//  Buttons.swift: buttons, their styles, and how they look on a Mac. (mactowin)
//
//  replaces: Button.swift ButtonStyle.swift PrimitiveButtonStyle.swift ButtonStyleConfiguration.swift
//  replaces: PrimitiveButtonStyleConfiguration.swift ButtonStyleConvertible.swift BorderedButtonStyle.swift
//  replaces: BorderedProminentButtonStyle.swift PlainButtonStyle.swift BorderlessButtonStyle.swift GlassButtonStyle.swift
//  replaces: ButtonDefaultRenderingModeModifier.swift
//

import AppKit
public import Foundation
#if canImport(DeveloperToolsSupport)
public import DeveloperToolsSupport
#endif

// MARK: - Button

@available(OpenSwiftUI_v1_0, *)
@MainActor
@preconcurrency
public struct Button<Label>: View where Label: View {
    let role: ButtonRole?
    let action: () -> Void
    let label: Label
    @Environment(\.collectsAlertActions) private var collectsAlertActions

    @preconcurrency
    nonisolated public init(action: @escaping @MainActor () -> Void, @ViewBuilder label: () -> Label) {
        self.init(made: nil, action: action, label: label())
    }

    @available(OpenSwiftUI_v3_0, *)
    @preconcurrency
    nonisolated public init(role: ButtonRole?, action: @escaping @MainActor () -> Void, @ViewBuilder label: () -> Label) {
        self.init(made: role, action: action, label: label())
    }

    nonisolated private init(made role: ButtonRole?, action: @escaping @MainActor () -> Void, label: Label) {
        self.role = role
        self.action = { MainActor.assumeIsolated { action() } }
        self.label = label
    }

    nonisolated fileprivate init(again role: ButtonRole?, action: @escaping () -> Void, label: Label) {
        self.role = role
        self.action = action
        self.label = label
    }

    public var body: some View {
        StaticIf(InMenu.self) {
            MenuLeaf(label: label, kind: .action(role, action))
        } else: {
            onScreen
        }
    }

    @ViewBuilder private var onScreen: some View {
        if collectsAlertActions {
            AlertActionPreference(label: label, role: role, action: action)
        } else {
            ResolvedButton(configuration: .init(role: role, action: action))
                .viewAlias(PrimitiveButtonStyleConfiguration.Label.self) { label }
        }
    }
}

@available(*, unavailable)
extension Button: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension Button where Label == Text {
    @preconcurrency
    nonisolated public init(_ titleKey: LocalizedStringKey, action: @escaping @MainActor () -> Void) {
        self.init(made: nil, action: action, label: Text(titleKey))
    }

    @_disfavoredOverload
    @preconcurrency
    nonisolated public init<S>(_ title: S, action: @escaping @MainActor () -> Void) where S: StringProtocol {
        self.init(made: nil, action: action, label: Text(title))
    }

    @available(OpenSwiftUI_v3_0, *)
    @preconcurrency
    nonisolated public init(_ titleKey: LocalizedStringKey, role: ButtonRole?, action: @escaping @MainActor () -> Void) {
        self.init(made: role, action: action, label: Text(titleKey))
    }

    @available(OpenSwiftUI_v3_0, *)
    @_disfavoredOverload
    @preconcurrency
    nonisolated public init<S>(_ title: S, role: ButtonRole?, action: @escaping @MainActor () -> Void) where S: StringProtocol {
        self.init(made: role, action: action, label: Text(title))
    }
}

@available(OpenSwiftUI_v2_0, *)
extension Button where Label == SwiftUI.Label<Text, Image> {
    @preconcurrency
    nonisolated public init(_ titleKey: LocalizedStringKey, systemImage: String, action: @escaping @MainActor () -> Void) {
        self.init(made: nil, action: action, label: SwiftUI.Label(titleKey, systemImage: systemImage))
    }

    @_disfavoredOverload
    @preconcurrency
    nonisolated public init<S>(_ title: S, systemImage: String, action: @escaping @MainActor () -> Void) where S: StringProtocol {
        self.init(made: nil, action: action, label: SwiftUI.Label(title, systemImage: systemImage))
    }

    @preconcurrency
    nonisolated public init(_ titleKey: LocalizedStringKey, systemImage: String, role: ButtonRole?, action: @escaping @MainActor () -> Void) {
        self.init(made: role, action: action, label: SwiftUI.Label(titleKey, systemImage: systemImage))
    }

    @_disfavoredOverload
    @preconcurrency
    nonisolated public init<S>(_ title: S, systemImage: String, role: ButtonRole?, action: @escaping @MainActor () -> Void) where S: StringProtocol {
        self.init(made: role, action: action, label: SwiftUI.Label(title, systemImage: systemImage))
    }

    #if canImport(DeveloperToolsSupport)
    @preconcurrency
    nonisolated public init(_ titleKey: LocalizedStringKey, image: ImageResource, action: @escaping @MainActor () -> Void) {
        self.init(made: nil, action: action, label: SwiftUI.Label(titleKey, image: image))
    }

    @_disfavoredOverload
    @preconcurrency
    nonisolated public init<S>(_ title: S, image: ImageResource, action: @escaping @MainActor () -> Void) where S: StringProtocol {
        self.init(made: nil, action: action, label: SwiftUI.Label(title, image: image))
    }

    @preconcurrency
    nonisolated public init(_ titleKey: LocalizedStringKey, image: ImageResource, role: ButtonRole?, action: @escaping @MainActor () -> Void) {
        self.init(made: role, action: action, label: SwiftUI.Label(titleKey, image: image))
    }

    @_disfavoredOverload
    @preconcurrency
    nonisolated public init<S>(_ title: S, image: ImageResource, role: ButtonRole?, action: @escaping @MainActor () -> Void) where S: StringProtocol {
        self.init(made: role, action: action, label: SwiftUI.Label(title, image: image))
    }
    #endif
}

@available(OpenSwiftUI_v1_0, *)
extension Button where Label == PrimitiveButtonStyleConfiguration.Label {
    nonisolated public init(_ configuration: PrimitiveButtonStyleConfiguration) {
        self.init(again: configuration.role, action: configuration.action, label: configuration.label)
    }
}

// MARK: - The two kinds of styles

/// How a button looks; pressing it stays the standard thing.
@available(OpenSwiftUI_v1_0, *)
@MainActor
@preconcurrency
public protocol ButtonStyle {
    associatedtype Body: View

    @ViewBuilder
    func makeBody(configuration: Configuration) -> Body

    typealias Configuration = ButtonStyleConfiguration
}

/// How a button looks and what makes it act.
@available(OpenSwiftUI_v1_0, *)
@MainActor
@preconcurrency
public protocol PrimitiveButtonStyle {
    associatedtype Body: View

    @ViewBuilder
    func makeBody(configuration: Configuration) -> Body

    typealias Configuration = PrimitiveButtonStyleConfiguration
}

@available(OpenSwiftUI_v1_0, *)
public struct ButtonStyleConfiguration {
    @MainActor
    @preconcurrency
    public struct Label: ViewAlias {
        public typealias Body = Never
        nonisolated init() {}
    }

    @available(OpenSwiftUI_v3_0, *)
    public let role: ButtonRole?
    public let label: ButtonStyleConfiguration.Label
    public let isPressed: Bool

    init(isPressed: Bool, role: ButtonRole?) {
        label = Label()
        self.isPressed = isPressed
        self.role = role
    }
}

@available(*, unavailable)
extension ButtonStyleConfiguration: Sendable {}

@available(*, unavailable)
extension ButtonStyleConfiguration.Label: Sendable {}

@available(OpenSwiftUI_v1_0, *)
public struct PrimitiveButtonStyleConfiguration {
    @MainActor
    @preconcurrency
    public struct Label: ViewAlias {
        public typealias Body = Never
        nonisolated init() {}
    }

    @available(OpenSwiftUI_v3_0, *)
    public let role: ButtonRole?
    public let label: PrimitiveButtonStyleConfiguration.Label
    let action: () -> Void

    public func trigger() {
        action()
    }

    init(role: ButtonRole?, action: @escaping () -> Void) {
        label = Label()
        self.role = role
        self.action = action
    }
}

@available(*, unavailable)
extension PrimitiveButtonStyleConfiguration: Sendable {}

@available(*, unavailable)
extension PrimitiveButtonStyleConfiguration.Label: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func buttonStyle<S>(_ style: S) -> some View where S: ButtonStyle {
        modifier(ButtonStyleModifier(style: style)).modifier(PrimitiveButtonStyleModifier(style: PressedStyle()))
    }

    nonisolated public func buttonStyle<S>(_ style: S) -> some View where S: PrimitiveButtonStyle {
        modifier(PrimitiveButtonStyleModifier(style: style))
    }
}

struct PrimitiveButtonStyleModifier<Style>: StyleModifier where Style: PrimitiveButtonStyle {
    var style: Style

    nonisolated init(style: Style) { self.style = style }

    func styleBody(configuration: PrimitiveButtonStyleConfiguration) -> Style.Body {
        style.makeBody(configuration: configuration)
    }
}

struct ButtonStyleModifier<Style>: StyleModifier where Style: ButtonStyle {
    var style: Style

    nonisolated init(style: Style) { self.style = style }

    func styleBody(configuration: ButtonStyleConfiguration) -> Style.Body {
        style.makeBody(configuration: configuration)
    }
}

struct ResolvedButton: StyleableView {
    var configuration: PrimitiveButtonStyleConfiguration

    static let defaultStyleModifier = PrimitiveButtonStyleModifier(style: DefaultButtonStyle())
}

/// A button whose look comes from a ButtonStyle.
private struct ResolvedPressedButton: StyleableView {
    var configuration: ButtonStyleConfiguration

    static let defaultStyleModifier = ButtonStyleModifier(style: BareStyle())
}

private struct BareStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View { configuration.label }
}

/// What buttons with a ButtonStyle do: act when the mouse is let go over them.
private struct PressedStyle: PrimitiveButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        Pressable(role: configuration.role, action: configuration.action) { pressed in
            ResolvedPressedButton(configuration: .init(isPressed: pressed, role: configuration.role))
                .viewAlias(ButtonStyleConfiguration.Label.self) { configuration.label }
        }
    }
}

// MARK: - Pressing

/// Content that is pressed like a button: it knows whether it is held down, and acts when let go inside.
struct Pressable<Content: View>: View {
    var role: ButtonRole?
    var action: () -> Void
    var repeats = false
    @ViewBuilder var content: (Bool) -> Content
    @State private var pressed = false
    @State private var size = SizeBox()
    @Environment(\.isEnabled) private var isEnabled

    final class SizeBox {
        var size = CGSize.zero
    }

    var body: some View {
        content(pressed && isEnabled)
            .background(GeometryReader { proxy -> Color in
                size.size = proxy.size
                return Color.clear
            }.allowsHitTesting(false))
            .gesture(
                DragGesture(minimumDistance: 0, coordinateSpace: .local)
                    .onChanged { value in
                        let inside = CGRect(origin: .zero, size: size.size).insetBy(dx: -1, dy: -1).contains(value.location)
                        if inside != pressed { pressed = inside }
                    }
                    .onEnded { value in
                        let inside = CGRect(origin: .zero, size: size.size).insetBy(dx: -1, dy: -1).contains(value.location)
                        pressed = false
                        if inside { action() }
                    },
                including: isEnabled ? .all : .none)
            .keyboardShortcutBindingBehavior(action: { if isEnabled { action() } }, label: { EmptyView() })
    }
}

// MARK: - The styles that come with SwiftUI

@available(OpenSwiftUI_v1_0, *)
public struct DefaultButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        StaticIf(ToolbarButtons.self) {
            ToolbarButton(configuration: configuration)
        } else: {
            StaticIf(ListRowButtons.self) {
                BorderlessButton(configuration: configuration)
            } else: {
                BezelButton(configuration: configuration, prominent: false)
            }
        }
    }
}

@available(OpenSwiftUI_v1_0, *)
extension PrimitiveButtonStyle where Self == DefaultButtonStyle {
    public static var automatic: DefaultButtonStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct BorderedButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        BezelButton(configuration: configuration, prominent: false)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension PrimitiveButtonStyle where Self == BorderedButtonStyle {
    public static var bordered: BorderedButtonStyle { .init() }
}

@available(OpenSwiftUI_v3_0, *)
public struct BorderedProminentButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        BezelButton(configuration: configuration, prominent: true)
    }
}

@available(OpenSwiftUI_v3_0, *)
extension PrimitiveButtonStyle where Self == BorderedProminentButtonStyle {
    public static var borderedProminent: BorderedProminentButtonStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct BorderlessButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        BorderlessButton(configuration: configuration)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension PrimitiveButtonStyle where Self == BorderlessButtonStyle {
    public static var borderless: BorderlessButtonStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct PlainButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        PlainButton(configuration: configuration)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension PrimitiveButtonStyle where Self == PlainButtonStyle {
    public static var plain: PlainButtonStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct LinkButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        LinkButton(configuration: configuration)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension PrimitiveButtonStyle where Self == LinkButtonStyle {
    public static var link: LinkButtonStyle { .init() }
}

@available(OpenSwiftUI_v5_0, *)
public struct AccessoryBarButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        ToolbarButton(configuration: configuration)
    }
}

@available(OpenSwiftUI_v5_0, *)
extension PrimitiveButtonStyle where Self == AccessoryBarButtonStyle {
    public static var accessoryBar: AccessoryBarButtonStyle { .init() }
}

@available(OpenSwiftUI_v5_0, *)
public struct AccessoryBarActionButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        BezelButton(configuration: configuration, prominent: false).controlSize(.small)
    }
}

@available(OpenSwiftUI_v5_0, *)
extension PrimitiveButtonStyle where Self == AccessoryBarActionButtonStyle {
    public static var accessoryBarAction: AccessoryBarActionButtonStyle { .init() }
}

@available(OpenSwiftUI_v7_0, *)
public struct GlassButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        BezelButton(configuration: configuration, prominent: false).buttonBorderShape(.capsule)
    }
}

@available(OpenSwiftUI_v7_0, *)
public struct GlassProminentButtonStyle: PrimitiveButtonStyle {
    nonisolated public init() {}

    public func makeBody(configuration: Configuration) -> some View {
        BezelButton(configuration: configuration, prominent: true).buttonBorderShape(.capsule)
    }
}

@available(OpenSwiftUI_v7_0, *)
extension PrimitiveButtonStyle where Self == GlassButtonStyle {
    public static var glass: GlassButtonStyle { .init() }
}

@available(OpenSwiftUI_v7_0, *)
extension PrimitiveButtonStyle where Self == GlassProminentButtonStyle {
    public static var glassProminent: GlassProminentButtonStyle { .init() }
}

// MARK: - Where a button is

private struct ToolbarButtons: ViewInputPredicate {
    static func evaluate(inputs: _GraphInputs) -> Bool {
        StyleContextAcceptsPredicate<ToolbarStyleContext>.evaluate(inputs: inputs)
    }
}

private struct ListRowButtons: ViewInputPredicate {
    static func evaluate(inputs: _GraphInputs) -> Bool {
        StyleContextAcceptsPredicate<ContentListStyleContext>.evaluate(inputs: inputs) ||
            StyleContextAcceptsPredicate<TableStyleContext>.evaluate(inputs: inputs)
    }
}

// MARK: - Looks

/// The measures of controls, by their size.
struct ControlMeasures {
    var height: CGFloat
    var inset: CGFloat
    var radius: CGFloat
    var font: Font

    static func of(_ size: ControlSize) -> ControlMeasures {
        switch size {
        case .mini: .init(height: 16, inset: 6, radius: 3.5, font: .system(size: 9))
        case .small: .init(height: 19, inset: 7, radius: 4.5, font: .system(size: 11))
        case .large: .init(height: 30, inset: 14, radius: 7, font: .system(size: 13))
        case .extraLarge: .init(height: 36, inset: 18, radius: 9, font: .system(size: 15))
        default: .init(height: 22, inset: 10, radius: 5.5, font: .system(size: 13))
        }
    }
}

extension View {
    /// Controls get the width they need before flexible views share what is left; without that, a stack cuts titles off that would fit.
    func controlWidth() -> some View { layoutPriority(0.5) }
}

/// The platter behind buttons, pop-up buttons and the like.
struct ControlBezel: View {
    var pressed = false
    var fill: Color?
    var radius: CGFloat
    @Environment(\._buttonBorderShape) private var borderShape
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.isEnabled) private var isEnabled

    struct Platter: Shape {
        let shape: ButtonBorderShape
        let radius: CGFloat
        let inset: CGFloat
        nonisolated func path(in rect: CGRect) -> Path {
            shape.platterPath(in: rect.insetBy(dx: inset, dy: inset), defaultRadius: max(0, radius - inset))
        }
    }

    var body: some View {
        let dark = colorScheme == .dark
        ZStack {
            Platter(shape: borderShape, radius: radius, inset: 0)
                .fill(Color.black.opacity(fill == nil ? (dark ? 0.35 : isEnabled ? 0.2 : 0.12) : 0.12))
            Platter(shape: borderShape, radius: radius, inset: 0.5)
                .fill(fill ?? (dark ? Color(white: 0.36) : isEnabled ? .white : Color(white: 0.97)))
            if pressed {
                Platter(shape: borderShape, radius: radius, inset: 0.5)
                    .fill(dark ? Color.white.opacity(0.18) : Color.black.opacity(0.1))
            }
        }
    }
}

struct BezelButton: View {
    var configuration: PrimitiveButtonStyleConfiguration
    var prominent: Bool
    @Environment(\.controlSize) private var controlSize
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.groupedButtonMetrics) private var grouped
    @Environment(\.accentColor) private var tint
    @Environment(\.keyboardShortcut) private var shortcut

    var body: some View {
        let measures = ControlMeasures.of(controlSize)
        let filled = prominent || shortcut == .defaultAction
        Pressable(role: configuration.role, action: configuration.action) { pressed in
            configuration.label.lineLimit(1)
                .font(measures.font)
                .foregroundColor(ink(filled))
                .padding(.horizontal, grouped?.horizontalInset ?? measures.inset)
                .frame(minHeight: grouped?.height ?? measures.height)
                .background(ControlBezel(pressed: pressed, fill: filled ? (configuration.role == .destructive ? .red : tint ?? .accentColor)
                                            .opacity(isEnabled ? 1 : 0.4) : nil, radius: measures.radius))
                .contentShape(Rectangle())
        }
        .controlWidth()
    }

    private func ink(_ filled: Bool) -> Color {
        if filled { return .white.opacity(isEnabled ? 1 : 0.7) }
        if !isEnabled { return .primary.opacity(0.3) }
        return configuration.role == .destructive ? .red : .primary
    }
}

struct BorderlessButton: View {
    var configuration: PrimitiveButtonStyleConfiguration
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accentColor) private var tint

    var body: some View {
        Pressable(role: configuration.role, action: configuration.action) { pressed in
            configuration.label
                .foregroundColor(configuration.role == .destructive ? .red : tint ?? .secondary)
                .opacity(isEnabled ? pressed ? 0.6 : 1 : 0.4)
                .contentShape(Rectangle())
        }
    }
}

private struct PlainButton: View {
    var configuration: PrimitiveButtonStyleConfiguration
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        Pressable(role: configuration.role, action: configuration.action) { pressed in
            configuration.label.opacity(isEnabled ? pressed ? 0.75 : 1 : 0.5)
        }
    }
}

private struct LinkButton: View {
    var configuration: PrimitiveButtonStyleConfiguration
    @Environment(\.isEnabled) private var isEnabled

    var body: some View {
        Pressable(role: configuration.role, action: configuration.action) { pressed in
            configuration.label
                .foregroundColor(Color(nsColor: .linkColor))
                .opacity(isEnabled ? pressed ? 0.6 : 1 : 0.4)
                .contentShape(Rectangle())
        }
    }
}

struct ToolbarButton: View {
    var configuration: PrimitiveButtonStyleConfiguration
    @Environment(\.isEnabled) private var isEnabled
    @State private var hovers = false

    var body: some View {
        Pressable(role: configuration.role, action: configuration.action) { pressed in
            configuration.label
                .font(.system(size: 13))
                .foregroundColor(.primary.opacity(isEnabled ? 0.75 : 0.3))
                .padding(.horizontal, 6)
                .frame(minWidth: 28, minHeight: 28)
                .background(RoundedRectangle(cornerRadius: 6).fill(Color.primary.opacity(pressed ? 0.14 : hovers && isEnabled ? 0.07 : 0)))
                .contentShape(Rectangle())
        }
        .onHover { hovers = $0 }
    }
}

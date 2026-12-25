// View modifiers that exist in SwiftUI but not (or differently) in SwiftCrossUI.
// Purely cosmetic macOS modifiers are accepted and ignored so the app still builds.
// SPDX-License-Identifier: MIT
import SwiftCrossUI
import Foundation

// MARK: - Style placeholders (accepted for source compatibility)

public struct ListStyleShim: Sendable {
    public static let sidebar = Self(), inset = Self(), insetGrouped = Self(), plain = Self(),
        grouped = Self(), automatic = Self(), bordered = Self()
    public static func bordered(alternatesRowBackgrounds: Bool) -> Self { Self() }
}
public struct TextFieldStyleShim: Sendable {
    public static let roundedBorder = Self(), plain = Self(), squareBorder = Self(), automatic = Self()
}
public struct FormStyleShim: Sendable { public static let grouped = Self(), columns = Self(), automatic = Self() }
public struct ControlSizeShim: Sendable {
    public static let mini = Self(), small = Self(), regular = Self(), large = Self(), extraLarge = Self()
}
public struct LabelStyleShim: Sendable {
    public static let iconOnly = Self(), titleOnly = Self(), titleAndIcon = Self(), automatic = Self()
}

extension View {
    public func navigationTitle(_ title: String) -> some View { self }
    public func navigationTitle(_ title: Text) -> some View { self }
    public func navigationSubtitle(_ title: String) -> some View { self }
    public func listStyle(_ style: ListStyleShim) -> some View { self }
    public func textFieldStyle(_ style: TextFieldStyleShim) -> some View { self }
    public func formStyle(_ style: FormStyleShim) -> some View { self }
    public func controlSize(_ size: ControlSizeShim) -> some View { self }
    public func labelStyle(_ style: LabelStyleShim) -> some View { self }
    /// Column widths become the column's minimum width (WinUI otherwise uses a narrow sidebar).
    public func navigationSplitViewColumnWidth(_ width: Double) -> some View {
        frame(minWidth: width)
    }
    public func navigationSplitViewColumnWidth(min: Double? = nil, ideal: Double, max: Double? = nil) -> some View {
        frame(minWidth: Swift.max(min ?? 0, ideal))
    }
    public func ignoresSafeArea(_ regions: Any? = nil, edges: Any? = nil) -> some View { self }
    public func edgesIgnoringSafeArea(_ edges: Any?) -> some View { self }
    public func tint(_ color: Color?) -> some View { self }
    public func accentColor(_ color: Color?) -> some View { self }
    public func shadow(color: Color = .black, radius: Double, x: Double = 0, y: Double = 0) -> some View { self }
    public func animation<V: Equatable>(_ animation: Animation?, value: V) -> some View { self }
    public func animation(_ animation: Animation?) -> some View { self }
    public func transition(_ t: AnyTransitionShim) -> some View { self }
    public func keyboardShortcut(_ key: KeyEquivalentShim, modifiers: EventModifiersShim = .command) -> some View { self }
    public func keyboardShortcut(_ shortcut: KeyboardShortcutShim) -> some View { self }
    public func searchable(text: Binding<String>, placement: Any? = nil, prompt: String? = nil) -> some View { self }
    public func scrollContentBackground(_ visibility: Any) -> some View { self }
    public func textSelection(_ selectability: Any) -> some View { self }
    public func symbolRenderingMode(_ mode: Any?) -> some View { self }
    public func imageScale(_ scale: Any) -> some View { self }
    public func buttonBorderShape(_ shape: Any) -> some View { self }
    public func presentedWindowStyle(_ style: Any) -> some View { self }
    public func toolbarBackground(_ visibility: Any, for bars: Any...) -> some View { self }
    public func clipShape<S>(_ shape: S) -> some View { self }
    public func contentShape<S>(_ shape: S) -> some View { self }
    public func accessibilityLabel(_ label: String) -> some View { self }
    public func accessibilityHint(_ hint: String) -> some View { self }
    public func accessibilityIdentifier(_ id: String) -> some View { self }

    /// SwiftUI's hierarchical styles map onto plain colors here.
    public func foregroundStyle(_ color: Color) -> some View { foregroundColor(color) }

    /// Context menus are not available in the Windows backend; the view is kept unchanged.
    public func contextMenu<M: View>(@ViewBuilder menuItems: () -> M) -> some View { self }

    /// SwiftUI 17 two-value onChange.
    public func onChange<V: Equatable>(of value: V, initial: Bool = false,
                                      _ action: @escaping (_ oldValue: V, _ newValue: V) -> Void) -> some View {
        OnChangeShim(content: self, value: value, initial: initial, action: action)
    }

    /// Legacy one-value onChange.
    public func onChange<V: Equatable>(of value: V, perform action: @escaping (_ newValue: V) -> Void) -> some View {
        OnChangeShim(content: self, value: value, initial: false) { _, new in action(new) }
    }

    /// `.onReceive(publisher)` - Combine publishers are not bridged yet; the view is unchanged.
    public func onReceive<P>(_ publisher: P, perform action: @escaping (Any) -> Void) -> some View { self }
}

final class PreviousValueBox<V>: @unchecked Sendable { var value: V?; var fired = false }

struct OnChangeShim<Content: View, V: Equatable>: View {
    var content: Content
    var value: V
    var initial: Bool
    var action: (V, V) -> Void
    @State var box = PreviousValueBox<V>()

    var body: some View {
        content
            .onAppear {
                if box.value == nil {
                    box.value = value
                    if initial { action(value, value) }
                }
            }
            .onChange(of: value, perform: { () -> Void in
                let old = box.value ?? value
                box.value = value
                action(old, value)
            })
    }
}

extension Color {
    public static var primary: Color { .black }
    public static var secondary: Color { .gray }
    public static var tertiary: Color { .gray }
    public static var quaternary: Color { .gray }
    public static var accentColor: Color { .blue }
}

// MARK: - Keyboard shortcuts (accepted, not yet wired to WinUI accelerators)

public struct KeyEquivalentShim: ExpressibleByExtendedGraphemeClusterLiteral, Sendable {
    public init(extendedGraphemeClusterLiteral value: Character) {}
    public init(_ c: Character) {}
    public static let `return` = Self("\r"), escape = Self("e"), delete = Self("d"), space = Self(" "),
        tab = Self("\t"), upArrow = Self("u"), downArrow = Self("d"), leftArrow = Self("l"), rightArrow = Self("r")
}
public struct EventModifiersShim: OptionSet, Sendable {
    public let rawValue: Int
    public init(rawValue: Int) { self.rawValue = rawValue }
    public static let command = Self(rawValue: 1), shift = Self(rawValue: 2), option = Self(rawValue: 4),
        control = Self(rawValue: 8)
}
public struct KeyboardShortcutShim: Sendable {
    public static let defaultAction = Self(), cancelAction = Self()
    public init() {}
    public init(_ key: KeyEquivalentShim, modifiers: EventModifiersShim = .command) {}
}
public typealias KeyEquivalent = KeyEquivalentShim
public typealias EventModifiers = EventModifiersShim
public typealias KeyboardShortcut = KeyboardShortcutShim

// MARK: - Animation (state changes apply immediately)

public struct Animation: Sendable {
    public static let `default` = Self(), linear = Self(), easeIn = Self(), easeOut = Self(), easeInOut = Self(),
        spring = Self(), bouncy = Self(), smooth = Self(), snappy = Self()
    public static func easeInOut(duration: Double) -> Self { Self() }
    public static func linear(duration: Double) -> Self { Self() }
    public static func spring(response: Double = 0.5, dampingFraction: Double = 0.8, blendDuration: Double = 0) -> Self { Self() }
    public func delay(_ d: Double) -> Self { self }
    public func speed(_ s: Double) -> Self { self }
}

public struct AnyTransitionShim: Sendable {
    public static let opacity = Self(), slide = Self(), scale = Self(), identity = Self()
    public static func move(edge: Any) -> Self { Self() }
    public func combined(with other: Self) -> Self { self }
}
public typealias AnyTransition = AnyTransitionShim

@discardableResult
public func withAnimation<Result>(_ animation: Animation? = .default, _ body: () throws -> Result) rethrows -> Result {
    try body()
}

public struct ButtonStyleShim: Sendable {
    let scui: SwiftCrossUI.ButtonStyle?
    public static let borderedProminent = Self(scui: .bordered)
    public static let bordered = Self(scui: .bordered)
    public static let borderless = Self(scui: .borderless)
    public static let plain = Self(scui: .plain)
    public static let link = Self(scui: .borderless)
    public static let automatic = Self(scui: nil)
    public static let accessoryBar = Self(scui: .borderless)
    public static let accessoryBarAction = Self(scui: .borderless)
}

extension View {
    /// Buttons are always sized to their label (SwiftUI behaviour), hence fixedSize().
    @ViewBuilder
    public func buttonStyle(_ style: ButtonStyleShim) -> some View {
        if let scui = style.scui {
            buttonStyle(scui).fixedSize()
        } else {
            fixedSize()
        }
    }
}

// MARK: - .id(_:) - explicit view identity (resets @State when the id changes)

final class IdentityBox: @unchecked Sendable {
    var last: AnyHashable?
    var flip = false
    func branch(for id: AnyHashable) -> Bool {
        if let last, last != id { flip.toggle() }
        last = id
        return flip
    }
}

struct IdentityView<Content: View>: View {
    var content: Content
    var identity: AnyHashable
    @State var box = IdentityBox()

    var body: some View {
        // Switching between the two branches makes SwiftCrossUI build a fresh view subtree.
        if box.branch(for: identity) {
            content
        } else {
            content
        }
    }
}

extension View {
    public func id<ID: Hashable>(_ id: ID) -> some View {
        IdentityView(content: self, identity: AnyHashable(id))
    }
}

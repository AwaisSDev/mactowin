//
//  HostingView+Mac.swift: what a hosting view has to do with its window, beside showing its views. (mactowin)
//
//  replaces: HoverRegionModifier.swift HelpText.swift
//

public import AppKit
import OpenAttributeGraphShims

/// What the content of a window says about the window itself.
enum WindowPreferenceKeys {
    static func add(to graph: ViewGraph) {
        graph.addPreference(NavigationTitleKey.self)
        graph.addPreference(NavigationSubtitleKey.self)
        graph.addPreference(PreferredColorSchemeKey.self)
        graph.addPreference(ToolbarWishesKey.self)
        graph.addPreference(KeyboardShortcutBindingsKey.self)
        graph.addPreference(SceneBridge.UserActivityPreferenceKey.self)
        graph.addPreference(SceneBridge.ActivationConditionsPreferenceKey.self)
    }

    static func remove(from graph: ViewGraph) {
        graph.removePreference(NavigationTitleKey.self)
        graph.removePreference(NavigationSubtitleKey.self)
        graph.removePreference(PreferredColorSchemeKey.self)
        graph.removePreference(KeyboardShortcutBindingsKey.self)
        graph.removePreference(SceneBridge.UserActivityPreferenceKey.self)
        graph.removePreference(SceneBridge.ActivationConditionsPreferenceKey.self)
    }
}

extension NSView {
    /// The environment of views in this one, by the window it is in.
    func configure(_ environment: inout EnvironmentValues) {
        environment.configureForPlatform(traitCollection: nil)
        environment.colorScheme = effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? .dark : .light
        environment.displayScale = window?.backingScaleFactor ?? NSScreen.main?.backingScaleFactor ?? 1
        environment.appearsActive = window?.isKeyWindow ?? true || NSApplication.shared.isActive
    }
}

extension KeyboardShortcut {
    /// Whether the user pressed this.
    func matches(_ event: NSEvent) -> Bool {
        guard let pressed = event.charactersIgnoringModifiers?.lowercased().first else { return false }
        let wanted = NSEvent.ModifierFlags(modifiers), held = event.modifierFlags.intersection([.command, .shift, .option, .control])
        let character = String(key.character).lowercased().first
        if pressed == character {
            return wanted == held || !(character?.isLetter ?? false) && wanted == held.subtracting(.shift)
        }
        // (Return and Enter, backspace as programs and as keyboards say it)
        return wanted == held && (character == "\r" && pressed == "\u{3}" || character == "\u{8}" && pressed == "\u{7F}")
    }
}

// MARK: - The mouse over a view

@available(OpenSwiftUI_v1_0, *)
extension View {
    @inlinable
    nonisolated public func onHover(perform action: @escaping (Bool) -> Void) -> some View {
        modifier(_HoverRegionModifier(action))
    }

    nonisolated public func help(_ textKey: LocalizedStringKey) -> some View {
        help(Text(textKey))
    }

    @_disfavoredOverload
    nonisolated public func help<S>(_ text: S) -> some View where S: StringProtocol {
        help(Text(text))
    }

    nonisolated public func help(_ text: Text) -> some View {
        background(HoverArea(tip: text, action: nil))
    }
}

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _HoverRegionModifier: ViewModifier {
    public let callback: (Bool) -> Void

    @inlinable
    nonisolated public init(_ callback: @escaping (Bool) -> Void) { self.callback = callback }

    public func body(content: Content) -> some View { content.background(HoverArea(tip: nil, action: callback)) }
}

@available(*, unavailable)
extension _HoverRegionModifier: Sendable {}

/// Hears of the mouse, and shows tool tips; clicks go through it.
private struct HoverArea: NSViewRepresentable {
    var tip: Text?
    var action: ((Bool) -> Void)?

    final class Area: NSView {
        var action: ((Bool) -> Void)?
        private var area: NSTrackingArea?

        override var isFlipped: Bool { true }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func updateTrackingAreas() {
            super.updateTrackingAreas()
            if let area { removeTrackingArea(area) }
            guard action != nil else { return }
            let area = NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInActiveApp, .inVisibleRect], owner: self, userInfo: nil)
            addTrackingArea(area)
            self.area = area
        }

        override func mouseEntered(with event: NSEvent) {
            Update.dispatchImmediately(reason: nil) { action?(true) }
        }

        override func mouseExited(with event: NSEvent) {
            Update.dispatchImmediately(reason: nil) { action?(false) }
        }
    }

    func makeNSView(context: Context) -> Area { Area() }

    func updateNSView(_ view: Area, context: Context) {
        let first = view.action == nil
        view.action = action
        if first { view.updateTrackingAreas() }
        view.toolTip = tip?._resolveText(in: context.environment)
    }
}

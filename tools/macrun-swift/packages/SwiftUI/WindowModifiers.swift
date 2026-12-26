//
//  WindowModifiers.swift: what a scene says about its windows, and the actions that open and close them. (maclayer)
//

public import Foundation

extension Scene {
    nonisolated func windows(_ change: @escaping (inout SceneList.Item) -> Void) -> some Scene {
        transformPreference(SceneList.Key.self) { list in
            var items: [SceneList.Item] = []
            for var item in list.items {
                change(&item)
                items.append(item)
            }
            list.items = items
        }
    }
}

// MARK: - Size and place

@available(OpenSwiftUI_v4_0, *)
extension Scene {
    nonisolated public func defaultSize(_ size: CGSize) -> some Scene {
        windows { $0.defaultSize = $0.defaultSize ?? size }
    }

    nonisolated public func defaultSize(width: CGFloat, height: CGFloat) -> some Scene {
        defaultSize(CGSize(width: width, height: height))
    }

    nonisolated public func defaultPosition(_ position: UnitPoint) -> some Scene {
        windows { $0.defaultPosition = $0.defaultPosition ?? position }
    }

    nonisolated public func windowResizability(_ resizability: WindowResizability) -> some Scene {
        windows { $0.window.resizability = $0.window.resizability ?? resizability }
    }
}

@available(OpenSwiftUI_v4_0, *)
public struct WindowResizability: Sendable {
    enum Role { case automatic, contentSize, contentMinSize }
    var role: Role

    public static var automatic: WindowResizability { .init(role: .automatic) }
    public static var contentSize: WindowResizability { .init(role: .contentSize) }
    public static var contentMinSize: WindowResizability { .init(role: .contentMinSize) }
}

@available(OpenSwiftUI_v6_0, *)
public struct SceneLaunchBehavior: Sendable {
    enum Role { case automatic, presented, suppressed }
    var role: Role

    public static let automatic = SceneLaunchBehavior(role: .automatic)
    public static let presented = SceneLaunchBehavior(role: .presented)
    public static let suppressed = SceneLaunchBehavior(role: .suppressed)
}

@available(OpenSwiftUI_v6_0, *)
public struct SceneRestorationBehavior: Sendable {
    var restores: Bool

    public static let automatic = SceneRestorationBehavior(restores: true)
    public static let disabled = SceneRestorationBehavior(restores: false)
}

@available(OpenSwiftUI_v6_0, *)
public struct WindowLevel: Sendable, Hashable {
    enum Role { case automatic, normal, floating, desktop }
    var role: Role

    public static let automatic = WindowLevel(role: .automatic)
    public static let normal = WindowLevel(role: .normal)
    public static let floating = WindowLevel(role: .floating)
    public static let desktop = WindowLevel(role: .desktop)
}

@available(OpenSwiftUI_v6_0, *)
public struct WindowManagerRole: Sendable, Hashable {
    enum Role { case automatic, principal, associated }
    var role: Role

    public static let automatic = WindowManagerRole(role: .automatic)
    public static let principal = WindowManagerRole(role: .principal)
    public static let associated = WindowManagerRole(role: .associated)
}

@available(OpenSwiftUI_v6_0, *)
public struct WindowInteractionBehavior: Sendable, Hashable {
    enum Role { case automatic, enabled, disabled }
    var role: Role

    public static let automatic = WindowInteractionBehavior(role: .automatic)
    public static let enabled = WindowInteractionBehavior(role: .enabled)
    public static let disabled = WindowInteractionBehavior(role: .disabled)
}

@available(OpenSwiftUI_v6_0, *)
extension Scene {
    nonisolated public func defaultLaunchBehavior(_ behavior: SceneLaunchBehavior) -> some Scene {
        windows { $0.window.launch = $0.window.launch ?? behavior }
    }

    nonisolated public func restorationBehavior(_ behavior: SceneRestorationBehavior) -> some Scene {
        windows { $0.window.restores = $0.window.restores && behavior.restores }
    }

    nonisolated public func windowLevel(_ level: WindowLevel) -> some Scene {
        windows { $0.window.level = $0.window.level ?? level }
    }

    nonisolated public func windowManagerRole(_ role: WindowManagerRole) -> some Scene {
        self
    }

    nonisolated public func windowBackgroundDragBehavior(_ behavior: WindowInteractionBehavior) -> some Scene {
        windows { $0.window.movableByBackground = $0.window.movableByBackground || behavior.role == .enabled }
    }
}

// MARK: - Styles

/// How a window looks; maclayer knows the ones that come with SwiftUI.
@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol WindowStyle {
    nonisolated func _settings(_ settings: inout _WindowStyleSettings)
}

@available(OpenSwiftUI_v2_0, *)
public struct _WindowStyleSettings {
    var window: WindowSettings
}

@available(*, unavailable)
extension _WindowStyleSettings: Sendable {}

@available(OpenSwiftUI_v2_0, *)
public struct DefaultWindowStyle: WindowStyle {
    nonisolated public init() {}
    nonisolated public func _settings(_ settings: inout _WindowStyleSettings) {}
}

@available(OpenSwiftUI_v2_0, *)
public struct TitleBarWindowStyle: WindowStyle {
    nonisolated public init() {}
    nonisolated public func _settings(_ settings: inout _WindowStyleSettings) { settings.window.style = .titleBar }
}

@available(OpenSwiftUI_v2_0, *)
public struct HiddenTitleBarWindowStyle: WindowStyle {
    nonisolated public init() {}
    nonisolated public func _settings(_ settings: inout _WindowStyleSettings) { settings.window.style = .hiddenTitleBar }
}

@available(OpenSwiftUI_v5_0, *)
public struct PlainWindowStyle: WindowStyle {
    nonisolated public init() {}
    nonisolated public func _settings(_ settings: inout _WindowStyleSettings) { settings.window.style = .plain }
}

@available(OpenSwiftUI_v2_0, *)
extension WindowStyle where Self == DefaultWindowStyle {
    @_alwaysEmitIntoClient public static var automatic: DefaultWindowStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
extension WindowStyle where Self == TitleBarWindowStyle {
    @_alwaysEmitIntoClient public static var titleBar: TitleBarWindowStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
extension WindowStyle where Self == HiddenTitleBarWindowStyle {
    @_alwaysEmitIntoClient public static var hiddenTitleBar: HiddenTitleBarWindowStyle { .init() }
}

@available(OpenSwiftUI_v5_0, *)
extension WindowStyle where Self == PlainWindowStyle {
    @_alwaysEmitIntoClient public static var plain: PlainWindowStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public protocol WindowToolbarStyle {
    nonisolated func _settings(_ settings: inout _WindowStyleSettings)
}

@available(OpenSwiftUI_v2_0, *)
public struct DefaultWindowToolbarStyle: WindowToolbarStyle {
    nonisolated public init() {}
    nonisolated public func _settings(_ settings: inout _WindowStyleSettings) {}
}

@available(OpenSwiftUI_v2_0, *)
public struct ExpandedWindowToolbarStyle: WindowToolbarStyle {
    nonisolated public init() {}
    nonisolated public func _settings(_ settings: inout _WindowStyleSettings) { settings.window.toolbarStyle = .expanded }
}

@available(OpenSwiftUI_v2_0, *)
public struct UnifiedWindowToolbarStyle: WindowToolbarStyle {
    private let showsTitle: Bool
    nonisolated public init() { showsTitle = true }
    nonisolated public init(showsTitle: Bool) { self.showsTitle = showsTitle }
    nonisolated public func _settings(_ settings: inout _WindowStyleSettings) {
        settings.window.toolbarStyle = .unified
        settings.window.showsToolbarTitle = showsTitle
    }
}

@available(OpenSwiftUI_v2_0, *)
public struct UnifiedCompactWindowToolbarStyle: WindowToolbarStyle {
    private let showsTitle: Bool
    nonisolated public init() { showsTitle = true }
    nonisolated public init(showsTitle: Bool) { self.showsTitle = showsTitle }
    nonisolated public func _settings(_ settings: inout _WindowStyleSettings) {
        settings.window.toolbarStyle = .unifiedCompact
        settings.window.showsToolbarTitle = showsTitle
    }
}

@available(OpenSwiftUI_v2_0, *)
extension WindowToolbarStyle where Self == DefaultWindowToolbarStyle {
    @_alwaysEmitIntoClient public static var automatic: DefaultWindowToolbarStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
extension WindowToolbarStyle where Self == ExpandedWindowToolbarStyle {
    @_alwaysEmitIntoClient public static var expanded: ExpandedWindowToolbarStyle { .init() }
}

@available(OpenSwiftUI_v2_0, *)
extension WindowToolbarStyle where Self == UnifiedWindowToolbarStyle {
    @_alwaysEmitIntoClient public static var unified: UnifiedWindowToolbarStyle { .init() }
    @_alwaysEmitIntoClient public static func unified(showsTitle: Bool) -> UnifiedWindowToolbarStyle { .init(showsTitle: showsTitle) }
}

@available(OpenSwiftUI_v2_0, *)
extension WindowToolbarStyle where Self == UnifiedCompactWindowToolbarStyle {
    @_alwaysEmitIntoClient public static var unifiedCompact: UnifiedCompactWindowToolbarStyle { .init() }
    @_alwaysEmitIntoClient public static func unifiedCompact(showsTitle: Bool) -> UnifiedCompactWindowToolbarStyle { .init(showsTitle: showsTitle) }
}

@available(OpenSwiftUI_v2_0, *)
extension Scene {
    nonisolated public func windowStyle<S>(_ style: S) -> some Scene where S: WindowStyle {
        windows { item in
            var settings = _WindowStyleSettings(window: item.window)
            style._settings(&settings)
            item.window = settings.window
        }
    }

    nonisolated public func windowToolbarStyle<S>(_ style: S) -> some Scene where S: WindowToolbarStyle {
        windows { item in
            var settings = _WindowStyleSettings(window: item.window)
            style._settings(&settings)
            item.window = settings.window
        }
    }
}

// MARK: - Opening and closing windows

@available(OpenSwiftUI_v4_0, *)
@MainActor
@preconcurrency
public struct OpenWindowAction {
    public func callAsFunction<D>(value: D) where D: Decodable, D: Encodable, D: Hashable {
        ScenesController.shared?.open(id: nil, value: AnyHashable(value), type: D.self)
    }

    public func callAsFunction(id: String) {
        ScenesController.shared?.open(id: id, value: nil, type: nil)
    }

    public func callAsFunction<D>(id: String, value: D) where D: Decodable, D: Encodable, D: Hashable {
        ScenesController.shared?.open(id: id, value: AnyHashable(value), type: D.self)
    }
}

@available(OpenSwiftUI_v5_0, *)
@MainActor
@preconcurrency
public struct DismissWindowAction {
    weak var window: SceneWindowController?

    public func callAsFunction() {
        window?.window?.performClose(nil)
    }

    public func callAsFunction(id: String) {
        ScenesController.shared?.close(id: id, value: nil)
    }

    public func callAsFunction<D>(value: D) where D: Decodable, D: Encodable, D: Hashable {
        ScenesController.shared?.close(id: nil, value: AnyHashable(value))
    }

    public func callAsFunction<D>(id: String, value: D) where D: Decodable, D: Encodable, D: Hashable {
        ScenesController.shared?.close(id: id, value: AnyHashable(value))
    }
}

@available(OpenSwiftUI_v6_0, *)
@MainActor
@preconcurrency
public struct OpenSettingsAction {
    public func callAsFunction() {
        ScenesController.shared?.openSettings()
    }
}

private struct OpenWindowKey: EnvironmentKey {
    static let defaultValue = OpenWindowAction()
}

struct DismissWindowKey: EnvironmentKey {
    static let defaultValue = DismissWindowAction()
}

private struct OpenSettingsKey: EnvironmentKey {
    static let defaultValue = OpenSettingsAction()
}

extension EnvironmentValues {
    /// What closes the window, the sheet or the popover a view is in.
    var dismissal: DismissAction {
        get { self[SheetDismissKey.self] }
        set { self[SheetDismissKey.self] = newValue }
    }

    var windowDismissal: DismissWindowAction {
        get { self[DismissWindowKey.self] }
        set { self[DismissWindowKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v4_0, *)
extension EnvironmentValues {
    public var openWindow: OpenWindowAction { self[OpenWindowKey.self] }

    public var supportsMultipleWindows: Bool { true }
}

@available(OpenSwiftUI_v5_0, *)
extension EnvironmentValues {
    public var dismissWindow: DismissWindowAction { self[DismissWindowKey.self] }
}

@available(OpenSwiftUI_v6_0, *)
extension EnvironmentValues {
    public var openSettings: OpenSettingsAction { self[OpenSettingsKey.self] }
}

/// A button that opens the settings.
@available(OpenSwiftUI_v6_0, *)
@MainActor
@preconcurrency
public struct SettingsLink<Label>: View where Label: View {
    private let label: Label

    nonisolated public init(@ViewBuilder label: () -> Label) {
        self.label = label()
    }

    nonisolated public init() where Label == DefaultSettingsLinkLabel {
        label = DefaultSettingsLinkLabel()
    }

    public var body: some View {
        Button { ScenesController.shared?.openSettings() } label: { label }
    }
}

@available(*, unavailable)
extension SettingsLink: Sendable {}

@available(OpenSwiftUI_v6_0, *)
@MainActor
@preconcurrency
public struct DefaultSettingsLinkLabel: View {
    nonisolated init() {}

    public var body: some View {
        Text(verbatim: "Settings…")
    }
}

@available(*, unavailable)
extension DefaultSettingsLinkLabel: Sendable {}

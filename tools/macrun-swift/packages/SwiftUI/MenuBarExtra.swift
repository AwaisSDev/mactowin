//
//  MenuBarExtra.swift: a scene in the menu bar (on Windows: in the notification area). (maclayer)
//

#if canImport(DeveloperToolsSupport)
public import DeveloperToolsSupport
#endif

@available(OpenSwiftUI_v4_0, *)
@available(iOS, unavailable)
@available(tvOS, unavailable)
@available(watchOS, unavailable)
@MainActor
@preconcurrency
public struct MenuBarExtra<Label, Content>: Scene where Label: View, Content: View {
    private let isInserted: Binding<Bool>?
    private let label: Label
    private let content: Content

    nonisolated private init(inserted: Binding<Bool>?, content: Content, label: Label) {
        isInserted = inserted
        self.content = content
        self.label = label
    }

    nonisolated public init(@ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {
        self.init(inserted: nil, content: content(), label: label())
    }

    nonisolated public init(isInserted: Binding<Bool>, @ViewBuilder content: () -> Content, @ViewBuilder label: () -> Label) {
        self.init(inserted: isInserted, content: content(), label: label())
    }

    public var body: some Scene {
        ListedScene(
            value: .menuBarExtra(.init(label: AnyView(label), content: AnyView(content), isInserted: isInserted)),
            id: nil, contentType: Content.self)
    }
}

@available(*, unavailable)
extension MenuBarExtra: Sendable {}

@available(OpenSwiftUI_v4_0, *)
extension MenuBarExtra where Label == Text {
    nonisolated public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content) {
        self.init(inserted: nil, content: content(), label: Text(titleKey))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(inserted: nil, content: content(), label: Text(title))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, isInserted: Binding<Bool>, @ViewBuilder content: () -> Content) {
        self.init(inserted: isInserted, content: content(), label: Text(titleKey))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, isInserted: Binding<Bool>, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(inserted: isInserted, content: content(), label: Text(title))
    }
}

@available(OpenSwiftUI_v4_0, *)
extension MenuBarExtra where Label == SwiftUI.Label<Text, Image> {
    nonisolated public init(_ titleKey: LocalizedStringKey, systemImage: String, @ViewBuilder content: () -> Content) {
        self.init(inserted: nil, content: content(), label: SwiftUI.Label(titleKey, systemImage: systemImage))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, systemImage: String, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(inserted: nil, content: content(), label: SwiftUI.Label(title, systemImage: systemImage))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, image: String, @ViewBuilder content: () -> Content) {
        self.init(inserted: nil, content: content(), label: SwiftUI.Label(titleKey, image: image))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, image: String, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(inserted: nil, content: content(), label: SwiftUI.Label(title, image: image))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, systemImage: String, isInserted: Binding<Bool>, @ViewBuilder content: () -> Content) {
        self.init(inserted: isInserted, content: content(), label: SwiftUI.Label(titleKey, systemImage: systemImage))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, systemImage: String, isInserted: Binding<Bool>, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(inserted: isInserted, content: content(), label: SwiftUI.Label(title, systemImage: systemImage))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, image: String, isInserted: Binding<Bool>, @ViewBuilder content: () -> Content) {
        self.init(inserted: isInserted, content: content(), label: SwiftUI.Label(titleKey, image: image))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, image: String, isInserted: Binding<Bool>, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(inserted: isInserted, content: content(), label: SwiftUI.Label(title, image: image))
    }

    #if canImport(DeveloperToolsSupport)
    nonisolated public init(_ titleKey: LocalizedStringKey, image: ImageResource, @ViewBuilder content: () -> Content) {
        self.init(inserted: nil, content: content(), label: SwiftUI.Label(titleKey, image: image))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, image: ImageResource, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(inserted: nil, content: content(), label: SwiftUI.Label(title, image: image))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, image: ImageResource, isInserted: Binding<Bool>, @ViewBuilder content: () -> Content) {
        self.init(inserted: isInserted, content: content(), label: SwiftUI.Label(titleKey, image: image))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, image: ImageResource, isInserted: Binding<Bool>, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(inserted: isInserted, content: content(), label: SwiftUI.Label(title, image: image))
    }
    #endif
}

// MARK: - Styles

@available(OpenSwiftUI_v4_0, *)
@MainActor
@preconcurrency
public protocol MenuBarExtraStyle {
    nonisolated var _showsWindow: Bool { get }
}

@available(OpenSwiftUI_v4_0, *)
public struct AutomaticMenuBarExtraStyle: MenuBarExtraStyle {
    nonisolated public init() {}
    nonisolated public var _showsWindow: Bool { false }
}

@available(OpenSwiftUI_v4_0, *)
public struct PullDownMenuBarExtraStyle: MenuBarExtraStyle {
    nonisolated public init() {}
    nonisolated public var _showsWindow: Bool { false }
}

@available(OpenSwiftUI_v4_0, *)
public struct WindowMenuBarExtraStyle: MenuBarExtraStyle {
    nonisolated public init() {}
    nonisolated public var _showsWindow: Bool { true }
}

@available(OpenSwiftUI_v4_0, *)
extension MenuBarExtraStyle where Self == AutomaticMenuBarExtraStyle {
    @_alwaysEmitIntoClient public static var automatic: AutomaticMenuBarExtraStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
extension MenuBarExtraStyle where Self == PullDownMenuBarExtraStyle {
    @_alwaysEmitIntoClient public static var menu: PullDownMenuBarExtraStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
extension MenuBarExtraStyle where Self == WindowMenuBarExtraStyle {
    @_alwaysEmitIntoClient public static var window: WindowMenuBarExtraStyle { .init() }
}

@available(OpenSwiftUI_v4_0, *)
extension Scene {
    nonisolated public func menuBarExtraStyle<S>(_ style: S) -> some Scene where S: MenuBarExtraStyle {
        let showsWindow = style._showsWindow
        return windows { item in
            if case var .menuBarExtra(extra) = item.value {
                extra.showsWindow = showsWindow
                item.value = .menuBarExtra(extra)
            }
        }
    }
}

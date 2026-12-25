//
//  WindowGroup.swift, after OpenSwiftUI's file of that name (MIT, see LICENSE.openswiftui.txt): with all its initializers, and Window.
//

public import Foundation
import OpenAttributeGraphShims

/// A scene of as many windows alike as the user opens.
@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public struct WindowGroup<Content>: Scene where Content: View {
    var title: Text?
    var content: WindowGroupRootContent<Content>
    var id: String?
    var presentationDataType: (Any.Type)?
    var decoder: ((Data) -> AnyHashable?)?
    var presented: ((AnyHashable?) -> AnyView)?

    nonisolated init(title: Text?, id: String?, _ content: WindowGroupRootContent<Content>) {
        self.title = title
        self.id = id
        self.content = content
    }

    public var body: some Scene {
        WindowSceneList(
            configuration: WindowSceneConfiguration(
                attributes: WindowGroupConfigurationAttributes(presented: presented),
                mainContent: content.makeContent(),
                title: title,
                presentationDataType: presentationDataType,
                decoder: decoder
            ),
            id: id,
            contentType: Content.self
        )
    }
}

@available(*, unavailable)
extension WindowGroup: Sendable {}

@available(OpenSwiftUI_v2_0, *)
extension WindowGroup {
    nonisolated public init(id: String?, title: Text?, @ViewBuilder lazyContent: @escaping () -> Content) {
        self.init(title: title, id: id, .lazy(lazyContent))
    }

    nonisolated public init(id: String, @ViewBuilder makeContent: @escaping () -> Content) {
        self.init(title: nil, id: id, .lazy(makeContent))
    }

    nonisolated public init(_ title: Text, id: String, @ViewBuilder makeContent: @escaping () -> Content) {
        self.init(title: title, id: id, .lazy(makeContent))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, id: String, @ViewBuilder makeContent: @escaping () -> Content) {
        self.init(title: Text(titleKey), id: id, .lazy(makeContent))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, id: String, @ViewBuilder makeContent: @escaping () -> Content) where S: StringProtocol {
        self.init(title: Text(title), id: id, .lazy(makeContent))
    }

    nonisolated public init(@ViewBuilder makeContent: @escaping () -> Content) {
        self.init(title: nil, id: nil, .lazy(makeContent))
    }

    nonisolated public init(_ title: Text, @ViewBuilder makeContent: @escaping () -> Content) {
        self.init(title: title, id: nil, .lazy(makeContent))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, @ViewBuilder makeContent: @escaping () -> Content) {
        self.init(title: Text(titleKey), id: nil, .lazy(makeContent))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, @ViewBuilder makeContent: @escaping () -> Content) where S: StringProtocol {
        self.init(title: Text(title), id: nil, .lazy(makeContent))
    }

    // These are what programs built for macOS before 13 call.

    nonisolated public init(id: String, @ViewBuilder content: () -> Content) {
        self.init(title: nil, id: id, .eager(content()))
    }

    nonisolated public init(_ title: Text, id: String, @ViewBuilder content: () -> Content) {
        self.init(title: title, id: id, .eager(content()))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, id: String, @ViewBuilder content: () -> Content) {
        self.init(title: Text(titleKey), id: id, .eager(content()))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, id: String, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(title: Text(title), id: id, .eager(content()))
    }

    nonisolated public init(@ViewBuilder content: () -> Content) {
        self.init(title: nil, id: nil, .eager(content()))
    }

    nonisolated public init(_ title: Text, @ViewBuilder content: () -> Content) {
        self.init(title: title, id: nil, .eager(content()))
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content) {
        self.init(title: Text(titleKey), id: nil, .eager(content()))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(title: Text(title), id: nil, .eager(content()))
    }
}

// MARK: - Windows that present a value

/// The content of a window that presents a value.
@available(OpenSwiftUI_v4_0, *)
@MainActor
@preconcurrency
public struct PresentedWindowContent<Data, Content>: View where Data: Decodable, Data: Encodable, Data: Hashable, Content: View {
    @State private var data: Data?
    private let content: (Binding<Data?>) -> Content

    nonisolated init(_ data: Data?, content: @escaping (Binding<Data?>) -> Content) {
        _data = State(initialValue: data)
        self.content = content
    }

    public var body: some View {
        content($data)
    }
}

@available(*, unavailable)
extension PresentedWindowContent: Sendable {}

@available(OpenSwiftUI_v4_0, *)
extension WindowGroup {
    nonisolated private init<D, C>(title: Text?, id: String?, presenting type: D.Type, standard: (() -> D)?, content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: title, id: id, .lazy { PresentedWindowContent(standard?(), content: content) })
        presentationDataType = type
        decoder = { data in (try? JSONDecoder().decode(D.self, from: data)).map(AnyHashable.init) }
        presented = { value in AnyView(PresentedWindowContent(value?.base as? D ?? standard?(), content: content)) }
    }

    nonisolated private init<D, C>(title: Text?, id: String?, presenting type: D.Type, always standard: @escaping () -> D, content: @escaping (Binding<D>) -> C)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: title, id: id, presenting: type, standard: standard) { (value: Binding<D?>) -> C in
            content(Binding(get: { value.wrappedValue ?? standard() }, set: { value.wrappedValue = $0 }))
        }
    }

    nonisolated public init<D, C>(id: String, for type: D.Type, @ViewBuilder content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: nil, id: id, presenting: type, standard: nil, content: content)
    }

    nonisolated public init<D, C>(_ title: Text, id: String, for type: D.Type, @ViewBuilder content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: title, id: id, presenting: type, standard: nil, content: content)
    }

    nonisolated public init<D, C>(_ titleKey: LocalizedStringKey, id: String, for type: D.Type, @ViewBuilder content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: Text(titleKey), id: id, presenting: type, standard: nil, content: content)
    }

    @_disfavoredOverload
    nonisolated public init<S, D, C>(_ title: S, id: String, for type: D.Type, @ViewBuilder content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, S: StringProtocol, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: Text(title), id: id, presenting: type, standard: nil, content: content)
    }

    nonisolated public init<D, C>(for type: D.Type, @ViewBuilder content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: nil, id: nil, presenting: type, standard: nil, content: content)
    }

    nonisolated public init<D, C>(_ title: Text, for type: D.Type, @ViewBuilder content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: title, id: nil, presenting: type, standard: nil, content: content)
    }

    nonisolated public init<D, C>(_ titleKey: LocalizedStringKey, for type: D.Type, @ViewBuilder content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: Text(titleKey), id: nil, presenting: type, standard: nil, content: content)
    }

    @_disfavoredOverload
    nonisolated public init<S, D, C>(_ title: S, for type: D.Type, @ViewBuilder content: @escaping (Binding<D?>) -> C)
        where Content == PresentedWindowContent<D, C>, S: StringProtocol, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: Text(title), id: nil, presenting: type, standard: nil, content: content)
    }

    nonisolated public init<D, C>(id: String, for type: D.Type = D.self, @ViewBuilder content: @escaping (Binding<D>) -> C, defaultValue: @escaping () -> D)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: nil, id: id, presenting: type, always: defaultValue, content: content)
    }

    nonisolated public init<D, C>(_ title: Text, id: String, for type: D.Type = D.self, @ViewBuilder content: @escaping (Binding<D>) -> C, defaultValue: @escaping () -> D)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: title, id: id, presenting: type, always: defaultValue, content: content)
    }

    nonisolated public init<D, C>(_ titleKey: LocalizedStringKey, id: String, for type: D.Type = D.self, @ViewBuilder content: @escaping (Binding<D>) -> C, defaultValue: @escaping () -> D)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: Text(titleKey), id: id, presenting: type, always: defaultValue, content: content)
    }

    @_disfavoredOverload
    nonisolated public init<S, D, C>(_ title: S, id: String, for type: D.Type = D.self, @ViewBuilder content: @escaping (Binding<D>) -> C, defaultValue: @escaping () -> D)
        where Content == PresentedWindowContent<D, C>, S: StringProtocol, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: Text(title), id: id, presenting: type, always: defaultValue, content: content)
    }

    nonisolated public init<D, C>(for type: D.Type = D.self, @ViewBuilder content: @escaping (Binding<D>) -> C, defaultValue: @escaping () -> D)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: nil, id: nil, presenting: type, always: defaultValue, content: content)
    }

    nonisolated public init<D, C>(_ title: Text, for type: D.Type = D.self, @ViewBuilder content: @escaping (Binding<D>) -> C, defaultValue: @escaping () -> D)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: title, id: nil, presenting: type, always: defaultValue, content: content)
    }

    nonisolated public init<D, C>(_ titleKey: LocalizedStringKey, for type: D.Type = D.self, @ViewBuilder content: @escaping (Binding<D>) -> C, defaultValue: @escaping () -> D)
        where Content == PresentedWindowContent<D, C>, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: Text(titleKey), id: nil, presenting: type, always: defaultValue, content: content)
    }

    @_disfavoredOverload
    nonisolated public init<S, D, C>(_ title: S, for type: D.Type = D.self, @ViewBuilder content: @escaping (Binding<D>) -> C, defaultValue: @escaping () -> D)
        where Content == PresentedWindowContent<D, C>, S: StringProtocol, D: Decodable, D: Encodable, D: Hashable, C: View {
        self.init(title: Text(title), id: nil, presenting: type, always: defaultValue, content: content)
    }
}

// MARK: - The scene list's part

struct WindowGroupConfigurationAttributes: WindowSceneConfigurationAttributes {
    /// The content for a value, in groups that present one.
    var presented: ((AnyHashable?) -> AnyView)?

    func sceneListValue(_ configuration: WindowSceneConfiguration<Self>) -> SceneList.Item.Value {
        .windowGroup(configuration)
    }
}

struct WindowSceneList<Attributes>: PrimitiveScene where Attributes: WindowSceneConfigurationAttributes {
    var configuration: WindowSceneConfiguration<Attributes>
    var id: String?
    var contentType: Any.Type

    nonisolated static func _makeScene(scene: _GraphValue<Self>, inputs: _SceneInputs) -> _SceneOutputs {
        var outputs = _SceneOutputs()
        outputs.preferences.makePreferenceWriter(
            inputs: inputs.preferences,
            key: SceneList.Key.self,
            value: Attribute(MakeList(scene: scene.value, environment: inputs.base.environment, resolvedID: nil)))
        return outputs
    }

    private struct MakeList: StatefulRule {
        @Attribute var scene: WindowSceneList
        @Attribute var environment: EnvironmentValues
        var resolvedID: SceneID?

        typealias Value = SceneList

        mutating func updateValue() {
            let id = resolvedID ?? scene.id.map(SceneID.string) ?? .type(scene.contentType, SceneCounter.next())
            resolvedID = id
            value = SceneList(items: [.init(value: scene.configuration.sceneListValue(), id: id, version: .init(forUpdate: ()), environment: environment)])
        }
    }
}

enum WindowGroupRootContent<Content> where Content: View {
    case eager(Content)
    case lazy(() -> Content)

    func makeContent() -> AnyView {
        switch self {
        case let .eager(content): AnyView(content)
        case let .lazy(content): AnyView(LazyView(content: content))
        }
    }
}

// MARK: - Window, Settings

/// A scene of one window.
@available(OpenSwiftUI_v4_0, *)
@available(iOS, unavailable)
@available(tvOS, unavailable)
@available(watchOS, unavailable)
@MainActor
@preconcurrency
public struct Window<Content>: Scene where Content: View {
    private let title: Text
    private let id: String
    private let content: Content

    nonisolated public init(_ title: Text, id: String, @ViewBuilder content: () -> Content) {
        self.title = title
        self.id = id
        self.content = content()
    }

    nonisolated public init(_ titleKey: LocalizedStringKey, id: String, @ViewBuilder content: () -> Content) {
        self.init(Text(titleKey), id: id, content: content)
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, id: String, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(Text(title), id: id, content: content)
    }

    public var body: some Scene {
        ListedScene(value: .singleWindow(.init(title: title, content: AnyView(content))), id: id, contentType: Content.self)
    }
}

@available(*, unavailable)
extension Window: Sendable {}

/// The scene behind "Settings…" in the application's menu.
@available(OpenSwiftUI_v2_0, *)
@available(iOS, unavailable)
@available(tvOS, unavailable)
@available(watchOS, unavailable)
@MainActor
@preconcurrency
public struct Settings<Content>: Scene where Content: View {
    private let content: Content

    nonisolated public init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    public var body: some Scene {
        ListedScene(value: .settings(AnyView(content)), id: "com_apple_SwiftUI_Settings_window", contentType: Content.self)
    }
}

@available(*, unavailable)
extension Settings: Sendable {}

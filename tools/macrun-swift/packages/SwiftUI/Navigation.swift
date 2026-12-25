//
//  Navigation.swift: stacks of views, windows with a sidebar, split views, and the links that lead through them. (mactowin)
//
//  replaces: NavigationLink.swift NavigationModifiers.swift
//

public import AppKit
public import OpenCoreGraphicsShims
import Foundation

// MARK: - Titles

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func navigationTitle(_ titleKey: LocalizedStringKey) -> some View { navigationTitle(Text(titleKey)) }

    @_disfavoredOverload
    nonisolated public func navigationTitle<S>(_ title: S) -> some View where S: StringProtocol { navigationTitle(Text(title)) }

    nonisolated public func navigationTitle(_ title: Text) -> some View {
        preference(key: NavigationTitleKey.self, value: NavigationTitleStorage(title: title))
    }

    nonisolated public func navigationTitle(_ title: Binding<String>) -> some View { navigationTitle(Text(title.wrappedValue)) }

    nonisolated public func navigationSubtitle(_ subtitleKey: LocalizedStringKey) -> some View { navigationSubtitle(Text(subtitleKey)) }

    @_disfavoredOverload
    nonisolated public func navigationSubtitle<S>(_ subtitle: S) -> some View where S: StringProtocol { navigationSubtitle(Text(subtitle)) }

    nonisolated public func navigationSubtitle(_ subtitle: Text) -> some View { preference(key: NavigationSubtitleKey.self, value: subtitle) }

    @available(OpenSwiftUI_v1_0, *)
    nonisolated public func navigationBarBackButtonHidden(_ hidesBackButton: Bool = true) -> some View {
        preference(key: HidesBackButtonKey.self, value: hidesBackButton)
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func navigationDocument(_ url: URL) -> some View { self }
}

private struct HidesBackButtonKey: PreferenceKey {
    static var defaultValue: Bool { false }
    static func reduce(value: inout Bool, nextValue: () -> Bool) { value = value || nextValue() }
}

// MARK: - Destinations

struct NavigationDestinationRegistration {
    let dataType: ObjectIdentifier
    let makeView: (AnyHashable) -> AnyView?
}

struct NavigationDestinationsKey: HostPreferenceKey {
    static var defaultValue: [NavigationDestinationRegistration] { [] }

    static func reduce(value: inout [NavigationDestinationRegistration], nextValue: () -> [NavigationDestinationRegistration]) {
        value.append(contentsOf: nextValue())
    }
}

/// A view that is on top of the others as long as the program says so.
struct PresentedDestination {
    let id: AnyHashable
    let view: AnyView
    let dismiss: () -> Void
}

struct PresentedDestinationsKey: PreferenceKey {
    static var defaultValue: [PresentedDestination] { [] }
    static func reduce(value: inout [PresentedDestination], nextValue: () -> [PresentedDestination]) { value.append(contentsOf: nextValue()) }
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    nonisolated public func navigationDestination<D, C>(for data: D.Type, @ViewBuilder destination: @escaping (D) -> C) -> some View where D: Hashable, C: View {
        let registration = NavigationDestinationRegistration(dataType: ObjectIdentifier(data)) { value in
            (value.base as? D).map { AnyView(destination($0)) }
        }
        return transformPreference(NavigationDestinationsKey.self) { $0.append(registration) }
    }

    nonisolated public func navigationDestination<V>(isPresented: Binding<Bool>, @ViewBuilder destination: () -> V) -> some View where V: View {
        modifier(PresentsDestination(destination: isPresented.wrappedValue ? AnyView(destination()) : nil, tag: AnyHashable(0)) { isPresented.wrappedValue = false })
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func navigationDestination<D, C>(
        item: Binding<D?>, @ViewBuilder destination: @escaping (D) -> C
    ) -> some View where D: Hashable, C: View {
        modifier(PresentsDestination(destination: item.wrappedValue.map { AnyView(destination($0)) }, tag: item.wrappedValue.map { AnyHashable($0) } ?? AnyHashable(0)) { item.wrappedValue = nil })
    }
}

private struct PresentsDestination: ViewModifier {
    var destination: AnyView?
    var tag: AnyHashable
    var dismiss: () -> Void
    @Namespace private var place

    nonisolated init(destination: AnyView?, tag: AnyHashable, dismiss: @escaping () -> Void) {
        self.destination = destination
        self.tag = tag
        self.dismiss = dismiss
    }

    struct Name: Hashable { let place: Namespace.ID; let tag: AnyHashable }

    func body(content: Content) -> some View {
        content.transformPreference(PresentedDestinationsKey.self) {
            if let destination { $0.append(PresentedDestination(id: AnyHashable(Name(place: place, tag: tag)), view: destination, dismiss: dismiss)) }
        }
    }
}

// MARK: - Links

enum NavigationLinkRequest {
    case view(AnyView)
    case value(AnyHashable?)
}

private struct NavigationLinkActivationKey: EnvironmentKey {
    static var defaultValue: ((NavigationLinkRequest) -> Void)? { nil }
}

extension EnvironmentValues {
    var navigationLinkActivation: ((NavigationLinkRequest) -> Void)? {
        get { self[NavigationLinkActivationKey.self] }
        set { self[NavigationLinkActivationKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v1_0, *)
public struct NavigationLink<Label, Destination>: View where Label: View, Destination: View {
    enum Target {
        case destination(Destination)
        case value(AnyHashable?)
    }

    private let target: Target
    private let label: Label
    private let isActive: Binding<Bool>?

    @Environment(\.navigationLinkActivation) private var activation

    nonisolated init(target: Target, label: Label, isActive: Binding<Bool>? = nil) {
        self.target = target
        self.label = label
        self.isActive = isActive
    }

    nonisolated public init(destination: Destination, @ViewBuilder label: () -> Label) {
        self.init(target: .destination(destination), label: label())
    }

    @_alwaysEmitIntoClient
    nonisolated public init(@ViewBuilder destination: () -> Destination, @ViewBuilder label: () -> Label) {
        self.init(destination: destination(), label: label)
    }

    @available(*, deprecated, message: "use NavigationLink(value:label:), or navigationDestination(isPresented:destination:), inside a NavigationStack or NavigationSplitView")
    nonisolated public init(destination: Destination, isActive: Binding<Bool>, @ViewBuilder label: () -> Label) {
        self.init(target: .destination(destination), label: label(), isActive: isActive)
    }

    @available(*, deprecated, message: "use NavigationLink(value:label:) inside a List within a NavigationStack or NavigationSplitView")
    nonisolated public init<V>(destination: Destination, tag: V, selection: Binding<V?>, @ViewBuilder label: () -> Label) where V: Hashable {
        self.init(target: .destination(destination), label: label(), isActive: Binding(
            get: { selection.wrappedValue == tag }, set: { selection.wrappedValue = $0 ? tag : nil }))
    }

    private func go() {
        isActive?.wrappedValue = true
        switch target {
        case let .destination(view): activation?(.view(AnyView(view)))
        case let .value(value): activation?(.value(value))
        }
    }

    @MainActor
    public var body: some View {
        StaticIf(StyleContextAcceptsPredicate<ContentListStyleContext>.self) {
            RowLink(label: label, value: value, action: go)
        } else: {
            Button(action: go) { label }
        }
    }

    private var value: AnyHashable? {
        if case let .value(value) = target { value } else { nil }
    }
}

/// In a list a link is the row: a click anywhere in it follows it.
private struct RowLink<Label: View>: View {
    var label: Label
    var value: AnyHashable?
    var action: () -> Void

    var body: some View {
        let link = InnerLink(label: label, action: action)
        func tagged<V: Hashable>(_ value: V) -> AnyView { AnyView(link.tag(value)) }
        return ((value?.base as? any Hashable).map { tagged($0) } ?? AnyView(link))._trait(ListRowActionTraitKey.self, action)
    }
}

/// (Deeper in a row the list does not see the link.)
private struct InnerLink<Label: View>: View {
    var label: Label
    var action: () -> Void
    @Environment(\.rowFollowsLink) private var rowFollows

    var body: some View {
        if rowFollows {
            label.frame(maxWidth: .infinity, alignment: .leading)
        } else {
            Pressable(role: nil, action: action) { _ in label.frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle()) }
        }
    }
}

@available(*, unavailable)
extension NavigationLink: Sendable {}

@available(OpenSwiftUI_v4_0, *)
extension NavigationLink where Destination == Never {
    nonisolated public init<P>(value: P?, @ViewBuilder label: () -> Label) where P: Hashable {
        self.init(target: .value(value.map { AnyHashable($0) }), label: label())
    }

    nonisolated public init<P>(value: P?, @ViewBuilder label: () -> Label) where P: Decodable, P: Encodable, P: Hashable {
        self.init(target: .value(value.map { AnyHashable($0) }), label: label())
    }
}

@available(OpenSwiftUI_v1_0, *)
extension NavigationLink where Label == Text {
    nonisolated public init(_ titleKey: LocalizedStringKey, destination: Destination) { self.init(destination: destination) { Text(titleKey) } }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, destination: Destination) where S: StringProtocol { self.init(destination: destination) { Text(title) } }

    @_alwaysEmitIntoClient
    nonisolated public init(_ titleKey: LocalizedStringKey, @ViewBuilder destination: () -> Destination) {
        self.init(destination: destination()) { Text(titleKey) }
    }

    @_alwaysEmitIntoClient
    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, @ViewBuilder destination: () -> Destination) where S: StringProtocol {
        self.init(destination: destination()) { Text(title) }
    }

    @available(*, deprecated)
    nonisolated public init(_ titleKey: LocalizedStringKey, destination: Destination, isActive: Binding<Bool>) {
        self.init(target: .destination(destination), label: Text(titleKey), isActive: isActive)
    }

    @available(*, deprecated)
    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, destination: Destination, isActive: Binding<Bool>) where S: StringProtocol {
        self.init(target: .destination(destination), label: Text(title), isActive: isActive)
    }

    @available(*, deprecated)
    nonisolated public init<V>(_ titleKey: LocalizedStringKey, destination: Destination, tag: V, selection: Binding<V?>) where V: Hashable {
        self.init(destination: destination, tag: tag, selection: selection) { Text(titleKey) }
    }

    @available(*, deprecated)
    @_disfavoredOverload
    nonisolated public init<S, V>(_ title: S, destination: Destination, tag: V, selection: Binding<V?>) where S: StringProtocol, V: Hashable {
        self.init(destination: destination, tag: tag, selection: selection) { Text(title) }
    }
}

@available(OpenSwiftUI_v4_0, *)
extension NavigationLink where Label == Text, Destination == Never {
    nonisolated public init<P>(_ titleKey: LocalizedStringKey, value: P?) where P: Hashable { self.init(value: value) { Text(titleKey) } }

    @_disfavoredOverload
    nonisolated public init<S, P>(_ title: S, value: P?) where S: StringProtocol, P: Hashable { self.init(value: value) { Text(title) } }

    nonisolated public init<P>(_ titleKey: LocalizedStringKey, value: P?) where P: Decodable, P: Encodable, P: Hashable {
        self.init(value: value) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S, P>(_ title: S, value: P?) where S: StringProtocol, P: Decodable, P: Encodable, P: Hashable {
        self.init(value: value) { Text(title) }
    }
}

// MARK: - Stacks

/// The path of a stack, whatever the program keeps it in.
struct StackPath {
    var values: () -> [AnyHashable]
    var append: (AnyHashable) -> Void
    var cut: (Int) -> Void
}

@available(OpenSwiftUI_v4_0, *)
extension StackPath {
    init(_ path: Binding<NavigationPath>) {
        values = { path.wrappedValue.entries.map(\.value) }
        append = { value in
            func add<V: Hashable>(_ value: V) { path.wrappedValue.append(value) }
            if let value = value.base as? any Hashable { add(value) }
        }
        cut = { path.wrappedValue.removeLast(max(0, path.wrappedValue.count - $0)) }
    }

    init<Data>(_ path: Binding<Data>) where Data: MutableCollection, Data: RandomAccessCollection, Data: RangeReplaceableCollection, Data.Element: Hashable {
        values = { path.wrappedValue.map { AnyHashable($0) } }
        append = { value in if let value = value.base as? Data.Element { path.wrappedValue.append(value) } }
        cut = { path.wrappedValue.removeLast(max(0, path.wrappedValue.count - $0)) }
    }
}

@available(OpenSwiftUI_v4_0, *)
@MainActor
@preconcurrency
public struct NavigationStack<Data, Root>: View where Root: View {
    private let root: Root
    private let path: StackPath?
    @State private var own = NavigationPath()

    nonisolated public init(@ViewBuilder root: () -> Root) where Data == NavigationPath {
        self.root = root()
        path = nil
    }

    nonisolated public init(path: Binding<NavigationPath>, @ViewBuilder root: () -> Root) where Data == NavigationPath {
        self.root = root()
        self.path = StackPath(path)
    }

    nonisolated public init(path: Binding<Data>, @ViewBuilder root: () -> Root)
    where Data: MutableCollection, Data: RandomAccessCollection, Data: RangeReplaceableCollection, Data.Element: Hashable {
        self.root = root()
        self.path = StackPath(path)
    }

    public var body: some View {
        StackLevels(root: root, path: path ?? StackPath($own))
    }
}

@available(OpenSwiftUI_v4_0, *)
extension NavigationStack: @unchecked Sendable {}

/// The root and what was put on it; only the top is seen, the others wait as they are.
private struct StackLevels<Root: View>: View {
    var root: Root
    var path: StackPath
    @State private var views: [(id: UUID, at: Int, view: AnyView)] = []           // those that links brought along themselves
    @State private var destinations: [NavigationDestinationRegistration] = []
    @State private var presented: [PresentedDestination] = []
    @State private var hidesBack = false

    nonisolated init(root: Root, path: StackPath) {
        self.root = root
        self.path = path
    }

    struct Level: Identifiable {
        enum ID: Hashable { case value(Int, AnyHashable), view(UUID), presented(AnyHashable) }
        let id: ID
        let view: AnyView
        let back: () -> Void
    }

    private var levels: [Level] {
        let values = path.values()
        var out: [Level] = []
        for at in 0...values.count {
            for own in views where min(own.at, values.count) == at {
                out.append(Level(id: .view(own.id), view: own.view, back: { views.removeAll { $0.id == own.id } }))
            }
            guard at < values.count else { break }
            let value = values[at]
            let made = destinations.lazy.compactMap { $0.makeView(value) }.first
            out.append(Level(id: .value(at, value), view: made ?? AnyView(EmptyView()), back: { path.cut(at) }))
        }
        for one in presented { out.append(Level(id: .presented(one.id), view: one.view, back: one.dismiss)) }
        return out
    }

    var body: some View {
        let levels = levels
        ZStack(alignment: .topLeading) {
            level(AnyView(root), top: levels.isEmpty, back: nil)
            ForEach(levels) { one in
                level(one.view, top: one.id == levels.last?.id, back: one.back)
            }
        }
        .environment(\.navigationLinkActivation) { request in
            switch request {
            case let .view(view): views.append((UUID(), path.values().count, view))
            case let .value(value): if let value { path.append(value) }
            }
        }
        .onPreferenceChange(DestinationTypes.self) { destinations = $0.list }
        .onPreferenceChange(PresentedList.self) { presented = $0.list }
        .onPreferenceChange(HidesBackButtonKey.self) { hidesBack = $0 }
        .toolbar {
            ToolbarItem(placement: .navigation) {
                if let top = levels.last, !hidesBack {
                    Button(action: top.back) { Image(systemName: "chevron.left") }
                }
            }
        }
        .transformPreference(DestinationTypes.self) { $0 = .init() }
        .transformPreference(PresentedList.self) { $0 = .init() }
        .transformPreference(HidesBackButtonKey.self) { $0 = false }
    }

    /// (What the hidden ones say about the window does not count.)
    private func level(_ view: AnyView, top: Bool, back: (() -> Void)?) -> some View {
        view
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .transformEnvironment(\.dismissal) { if let back { $0 = DismissAction(action: back) } }
            .opacity(top ? 1 : 0)
            .allowsHitTesting(top)
            .modifier(ReadsDestinations())
            .transformPreference(NavigationTitleKey.self) { if !top { $0 = nil } }
            .transformPreference(NavigationSubtitleKey.self) { if !top { $0 = nil } }
            .transformPreference(ToolbarPreferenceKey.self) { if !top { $0 = [] } }
            .transformPreference(HidesBackButtonKey.self) { if !top { $0 = false } }
    }
}

/// The registrations in a form that can be compared, so that a change is noticed.
private struct DestinationTypes: PreferenceKey {
    struct Value: Equatable {
        var list: [NavigationDestinationRegistration] = []
        static func == (a: Value, b: Value) -> Bool { a.list.map(\.dataType) == b.list.map(\.dataType) }
    }

    static var defaultValue: Value { .init() }
    static func reduce(value: inout Value, nextValue: () -> Value) { value.list += nextValue().list }
}

private struct PresentedList: PreferenceKey {
    struct Value: Equatable {
        var list: [PresentedDestination] = []
        static func == (a: Value, b: Value) -> Bool { a.list.map(\.id) == b.list.map(\.id) }
    }

    static var defaultValue: Value { .init() }
    static func reduce(value: inout Value, nextValue: () -> Value) { value.list += nextValue().list }
}

private struct ReadsDestinations: ViewModifier {
    func body(content: Content) -> some View {
        content
            .backgroundPreferenceValue(NavigationDestinationsKey.self) { list in Color.clear.preference(key: DestinationTypes.self, value: .init(list: list)) }
            .backgroundPreferenceValue(PresentedDestinationsKey.self) { list in Color.clear.preference(key: PresentedList.self, value: .init(list: list)) }
            .transformPreference(NavigationDestinationsKey.self) { $0 = [] }
            .transformPreference(PresentedDestinationsKey.self) { $0 = [] }
    }
}

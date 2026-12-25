//
//  FocusedValues.swift: what the views of the window in front hand to the menus. (mactowin)
//
//  replaces: FocusedValueKey.swift
//

public import Combine
public import Observation
import AppKit
import OpenAttributeGraphShims

@available(OpenSwiftUI_v2_0, *)
public protocol FocusedValueKey {
    associatedtype Value
}

@available(OpenSwiftUI_v2_0, *)
public struct FocusedValues {
    fileprivate var values: [ObjectIdentifier: Any] = [:]
    fileprivate var number = 0

    @usableFromInline
    internal init() {}

    public subscript<Key>(key: Key.Type) -> Key.Value? where Key: FocusedValueKey {
        get { values[ObjectIdentifier(key)] as? Key.Value }
        set { values[ObjectIdentifier(key)] = newValue }
    }

    fileprivate struct ObjectKey<T>: FocusedValueKey, Hashable { typealias Value = T }

    fileprivate subscript<T>(object key: ObjectKey<T>) -> T? {
        get { self[ObjectKey<T>.self] }
        set { self[ObjectKey<T>.self] = newValue }
    }
}

@available(*, unavailable)
extension FocusedValues: Sendable {}

@available(OpenSwiftUI_v3_0, *)
extension FocusedValues: Equatable {
    public static func == (lhs: FocusedValues, rhs: FocusedValues) -> Bool { lhs.number == rhs.number }
}

struct FocusedValuesInputKey: ViewInput {
    static var defaultValue: OptionalAttribute<FocusedValues> { .init() }
}

extension _ViewInputs {
    var focusedValues: Attribute<FocusedValues>? {
        get { base.focusedValues }
        set { base.focusedValues = newValue }
    }
}

extension _GraphInputs {
    var focusedValues: Attribute<FocusedValues>? {
        get { self[FocusedValuesInputKey.self].attribute }
        set { self[FocusedValuesInputKey.self] = .init(newValue) }
    }
}

// MARK: - Who says what

final class FocusedValueStore: @unchecked Sendable {
    static let shared = FocusedValueStore()

    final class Entry {
        let place = PlaceBox()
        var isScene = false
        var apply: (inout FocusedValues) -> Void = { _ in }
        /// To notice that something else is said now.
        var said: Any?

        deinit { FocusedValueStore.shared.changed() }
    }

    private struct Weak { weak var entry: Entry? }
    private struct Reader { weak var host: GraphHost?; let signal: WeakAttribute<Void> }

    private var entries: [Weak] = []
    private var readers: [Reader] = []
    private var number = 0
    private var telling = false
    private var tokens: [any NSObjectProtocol] = []

    private init() {
        for name in [NSWindow.didBecomeKeyNotification, NSWindow.didResignKeyNotification] {
            tokens.append(NotificationCenter.default.addObserver(forName: name, object: nil, queue: nil) { [weak self] _ in self?.changed() })
        }
    }

    func add(_ entry: Entry) {
        entries.removeAll { $0.entry == nil }
        if !entries.contains(where: { $0.entry === entry }) { entries.append(Weak(entry: entry)) }
    }

    fileprivate func read(by host: GraphHost, _ signal: WeakAttribute<Void>) {
        readers.removeAll { $0.host == nil || $0.signal.attribute == nil }
        readers.append(Reader(host: host, signal: signal))
    }

    /// Those that read values look again, soon.
    func changed() {
        number += 1
        guard !telling, !readers.isEmpty else { return }
        telling = true
        DispatchQueue.main.async { [self] in
            telling = false
            readers.removeAll { $0.host == nil || $0.signal.attribute == nil }
            for reader in readers { reader.host?.asyncTransaction(.current, invalidating: reader.signal) }
        }
    }

    /// The values of the window in front: those of views around what has the focus count more than others.
    var current: FocusedValues {
        MainActor.assumeIsolated {
            var values = FocusedValues()
            values.number = number
            guard let window = NSApplication.shared.keyWindow ?? NSApplication.shared.mainWindow else { return values }
            let there = entries.compactMap(\.entry).filter { $0.place.view?.window === window }
            let focus = (window.firstResponder as? NSView).map { $0.convert(CGPoint(x: $0.bounds.midX, y: $0.bounds.midY), to: nil) }
            func around(_ entry: Entry) -> Bool {
                guard let view = entry.place.view, let focus else { return false }
                return view.convert(view.bounds, to: nil).contains(focus)
            }
            for entry in there where !entry.isScene && !around(entry) { entry.apply(&values) }
            for entry in there where entry.isScene { entry.apply(&values) }
            for entry in there where !entry.isScene && around(entry) { entry.apply(&values) }
            return values
        }
    }
}

private struct FocusedValueWriter<Value>: ViewModifier {
    var keyPath: WritableKeyPath<FocusedValues, Value?>
    var value: Value?
    var isScene: Bool
    @State private var entry = FocusedValueStore.Entry()

    nonisolated init(_ keyPath: WritableKeyPath<FocusedValues, Value?>, _ value: Value?, isScene: Bool) {
        self.keyPath = keyPath
        self.value = value
        self.isScene = isScene
    }

    private func isSame(_ old: Any?) -> Bool {
        guard let value = value as? any Equatable else { return false }
        func same<T: Equatable>(_ value: T) -> Bool { old as? T == value }
        return same(value)
    }

    func body(content: Content) -> some View {
        entry.isScene = isScene
        entry.apply = { [keyPath, value] in if let value { $0[keyPath: keyPath] = value } }
        if !isSame(entry.said) {
            entry.said = value
            FocusedValueStore.shared.changed()
        }
        FocusedValueStore.shared.add(entry)
        return content.background(PlaceReader(place: entry.place))
    }
}

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func focusedValue<Value>(_ keyPath: WritableKeyPath<FocusedValues, Value?>, _ value: Value) -> some View {
        modifier(FocusedValueWriter(keyPath, value, isScene: false))
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func focusedValue<Value>(_ keyPath: WritableKeyPath<FocusedValues, Value?>, _ value: Value?) -> some View {
        modifier(FocusedValueWriter(keyPath, value, isScene: false))
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func focusedSceneValue<Value>(_ keyPath: WritableKeyPath<FocusedValues, Value?>, _ value: Value) -> some View {
        modifier(FocusedValueWriter(keyPath, value, isScene: true))
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func focusedSceneValue<Value>(_ keyPath: WritableKeyPath<FocusedValues, Value?>, _ value: Value?) -> some View {
        modifier(FocusedValueWriter(keyPath, value, isScene: true))
    }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func focusedObject<T>(_ object: T) -> some View where T: ObservableObject { modifier(FocusedValueWriter(\.[object: FocusedValues.ObjectKey<T>()], object, isScene: false)) }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func focusedObject<T>(_ object: T?) -> some View where T: ObservableObject { modifier(FocusedValueWriter(\.[object: FocusedValues.ObjectKey<T>()], object, isScene: false)) }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func focusedSceneObject<T>(_ object: T) -> some View where T: ObservableObject { modifier(FocusedValueWriter(\.[object: FocusedValues.ObjectKey<T>()], object, isScene: true)) }

    @available(OpenSwiftUI_v3_0, *)
    nonisolated public func focusedSceneObject<T>(_ object: T?) -> some View where T: ObservableObject { modifier(FocusedValueWriter(\.[object: FocusedValues.ObjectKey<T>()], object, isScene: true)) }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func focusedValue<T>(_ object: T?) -> some View where T: AnyObject, T: Observable { modifier(FocusedValueWriter(\.[object: FocusedValues.ObjectKey<T>()], object, isScene: false)) }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func focusedSceneValue<T>(_ object: T?) -> some View where T: AnyObject, T: Observable { modifier(FocusedValueWriter(\.[object: FocusedValues.ObjectKey<T>()], object, isScene: true)) }
}

// MARK: - Reading

@available(OpenSwiftUI_v2_0, *)
@propertyWrapper
public struct FocusedValue<Value>: DynamicProperty {
    @usableFromInline
    @frozen
    internal enum Content {
        case keyPath(KeyPath<FocusedValues, Value?>)
        case value(Value?)
    }

    @usableFromInline
    internal var content: FocusedValue<Value>.Content

    public init(_ keyPath: KeyPath<FocusedValues, Value?>) { content = .keyPath(keyPath) }

    @available(OpenSwiftUI_v5_0, *)
    public init(_ objectType: Value.Type) where Value: AnyObject, Value: Observable { content = .keyPath(\.[object: FocusedValues.ObjectKey<Value>()]) }

    @inlinable
    public var wrappedValue: Value? { if case .value(let value) = content { value } else { nil } }

    public static func _makeProperty<V>(in buffer: inout _DynamicPropertyBuffer, container: _GraphValue<V>, fieldOffset: Int, inputs: inout _GraphInputs) {
        let signal = Attribute(value: ())
        FocusedValueStore.shared.read(by: .currentHost, WeakAttribute(signal))
        buffer.append(Box(signal: signal), fieldOffset: fieldOffset)
        addTreeValue(signal, as: Value.self, at: fieldOffset, in: V.self, flags: .appStorageSignal)
    }

    private struct Box: DynamicPropertyBox {
        typealias Property = FocusedValue<Value>
        @Attribute var signal: Void

        mutating func update(property: inout FocusedValue<Value>, phase: _GraphInputs.Phase) -> Bool {
            let (_, changed) = $signal.changedValue()
            if case let .keyPath(path) = property.content { property.content = .value(FocusedValueStore.shared.current[keyPath: path]) }
            return changed
        }
    }
}

@available(*, unavailable)
extension FocusedValue: Sendable {}

@available(*, unavailable)
extension FocusedValue.Content: Sendable {}

@available(OpenSwiftUI_v2_0, *)
@propertyWrapper
public struct FocusedBinding<Value>: DynamicProperty {
    @FocusedValue private var binding: Binding<Value>?

    public init(_ keyPath: KeyPath<FocusedValues, Binding<Value>?>) { _binding = FocusedValue(keyPath) }

    public var wrappedValue: Value? {
        get { binding?.wrappedValue }
        nonmutating set { if let newValue { binding?.wrappedValue = newValue } }
    }

    public var projectedValue: Binding<Value?> { Binding(get: { wrappedValue }, set: { wrappedValue = $0 }) }
}

@available(*, unavailable)
extension FocusedBinding: Sendable {}

@available(OpenSwiftUI_v3_0, *)
@propertyWrapper
public struct FocusedObject<ObjectType>: DynamicProperty where ObjectType: ObservableObject {
    @FocusedValue private var object: ObjectType?

    @dynamicMemberLookup
    public struct Wrapper {
        let object: ObjectType

        public subscript<T>(dynamicMember keyPath: ReferenceWritableKeyPath<ObjectType, T>) -> Binding<T> {
            Binding(get: { object[keyPath: keyPath] }, set: { object[keyPath: keyPath] = $0 })
        }
    }

    public init() { _object = FocusedValue(\.[object: FocusedValues.ObjectKey<ObjectType>()]) }

    public var wrappedValue: ObjectType? { object }
    public var projectedValue: FocusedObject<ObjectType>.Wrapper? { object.map { Wrapper(object: $0) } }
}

@available(*, unavailable)
extension FocusedObject: Sendable {}

//
//  Storage+Accessibility.swift: more kinds of stored settings, and what views say to assistive programs. (maclayer)
//
//  replaces: AccessibilityActionKind.swift AccessibilityAttachmentAdditions.swift
//

public import Foundation
public import OpenCoreGraphicsShims

// MARK: - AppStorage

extension UserDefaultLocation {
    /// A value that UserDefaults keeps as it is.
    fileprivate convenience init(_ key: String, _ store: UserDefaults?, or standard: Value, _ read: @escaping @Sendable (UserDefaults, String) -> Value?) {
        nonisolated(unsafe) let standard = standard
        self.init(key: key, explicitStore: store, read: { defaults, key in read(defaults, key) ?? standard }, encode: { $0 })
    }
}

@available(OpenSwiftUI_v2_0, *)
extension AppStorage {
    public init(wrappedValue: Int, _ key: String, store: UserDefaults? = nil) where Value == Int {
        self.init(location: .init(key, store, or: wrappedValue) { $0.object(forKey: $1) == nil ? nil : $0.integer(forKey: $1) })
    }

    public init(wrappedValue: Double, _ key: String, store: UserDefaults? = nil) where Value == Double {
        self.init(location: .init(key, store, or: wrappedValue) { $0.object(forKey: $1) == nil ? nil : $0.double(forKey: $1) })
    }

    public init(wrappedValue: String, _ key: String, store: UserDefaults? = nil) where Value == String {
        self.init(location: .init(key, store, or: wrappedValue) { $0.string(forKey: $1) })
    }

    public init(wrappedValue: URL, _ key: String, store: UserDefaults? = nil) where Value == URL {
        self.init(location: .init(key: key, explicitStore: store, read: { $0.url(forKey: $1) ?? wrappedValue }, encode: StoredURL.encode))
    }

    public init(wrappedValue: Data, _ key: String, store: UserDefaults? = nil) where Value == Data {
        self.init(location: .init(key, store, or: wrappedValue) { $0.data(forKey: $1) })
    }

    public init(wrappedValue: Date, _ key: String, store: UserDefaults? = nil) where Value == Date {
        self.init(location: .init(key, store, or: wrappedValue) { $0.object(forKey: $1) as? Date })
    }

    public init(wrappedValue: Value, _ key: String, store: UserDefaults? = nil) where Value: RawRepresentable, Value.RawValue == Int {
        nonisolated(unsafe) let standard = wrappedValue
        self.init(location: .init(key: key, explicitStore: store, read: { ($0.object(forKey: $1) as? Int).flatMap(Value.init(rawValue:)) ?? standard }, encode: { $0.rawValue }))
    }

    public init(wrappedValue: Value, _ key: String, store: UserDefaults? = nil) where Value: RawRepresentable, Value.RawValue == String {
        nonisolated(unsafe) let standard = wrappedValue
        self.init(location: .init(key: key, explicitStore: store, read: { $0.string(forKey: $1).flatMap(Value.init(rawValue:)) ?? standard }, encode: { $0.rawValue }))
    }
}

private enum StoredURL {
    static func encode(_ url: URL) -> Any? { url.isFileURL ? url.path : try? NSKeyedArchiver.archivedData(withRootObject: url as NSURL, requiringSecureCoding: false) }
}

@available(OpenSwiftUI_v2_0, *)
extension AppStorage where Value: ExpressibleByNilLiteral {
    public init(_ key: String, store: UserDefaults? = nil) where Value == Bool? {
        self.init(location: .init(key: key, explicitStore: store, read: { $0.object(forKey: $1) == nil ? nil : $0.bool(forKey: $1) }, encode: { $0 }))
    }

    public init(_ key: String, store: UserDefaults? = nil) where Value == Double? {
        self.init(location: .init(key: key, explicitStore: store, read: { $0.object(forKey: $1) == nil ? nil : $0.double(forKey: $1) }, encode: { $0 }))
    }

    public init(_ key: String, store: UserDefaults? = nil) where Value == String? {
        self.init(location: .init(key: key, explicitStore: store, read: { $0.string(forKey: $1) }, encode: { $0 }))
    }

    public init(_ key: String, store: UserDefaults? = nil) where Value == URL? {
        self.init(location: .init(key: key, explicitStore: store, read: { $0.url(forKey: $1) }, encode: { $0.flatMap(StoredURL.encode) }))
    }

    public init(_ key: String, store: UserDefaults? = nil) where Value == Data? {
        self.init(location: .init(key: key, explicitStore: store, read: { $0.data(forKey: $1) }, encode: { $0 }))
    }

    public init(_ key: String, store: UserDefaults? = nil) where Value == Date? {
        self.init(location: .init(key: key, explicitStore: store, read: { $0.object(forKey: $1) as? Date }, encode: { $0 }))
    }
}

@available(OpenSwiftUI_v2_0, *)
extension AppStorage {
    public init<R>(_ key: String, store: UserDefaults? = nil) where Value == R?, R: RawRepresentable, R.RawValue == String {
        self.init(location: .init(key: key, explicitStore: store, read: { $0.string(forKey: $1).flatMap(R.init(rawValue:)) }, encode: { $0?.rawValue }))
    }

    public init<R>(_ key: String, store: UserDefaults? = nil) where Value == R?, R: RawRepresentable, R.RawValue == Int {
        self.init(location: .init(key: key, explicitStore: store, read: { ($0.object(forKey: $1) as? Int).flatMap(R.init(rawValue:)) }, encode: { $0?.rawValue }))
    }
}

// MARK: SceneStorage: here it lives as long as the window does

@available(OpenSwiftUI_v2_0, *)
@frozen
@propertyWrapper
public struct SceneStorage<Value>: DynamicProperty {
    @usableFromInline
    var state: State<Value>

    nonisolated init(state: State<Value>) { self.state = state }

    public var wrappedValue: Value {
        get { state.wrappedValue }
        nonmutating set { state.wrappedValue = newValue }
    }

    public var projectedValue: Binding<Value> { state.projectedValue }
}

@available(*, unavailable)
extension SceneStorage: Sendable {}

@available(OpenSwiftUI_v2_0, *)
extension SceneStorage {
    public init(wrappedValue: Bool, _ key: String) where Value == Bool { self.init(state: State(wrappedValue: wrappedValue)) }
    public init(wrappedValue: Int, _ key: String) where Value == Int { self.init(state: State(wrappedValue: wrappedValue)) }
    public init(wrappedValue: Double, _ key: String) where Value == Double { self.init(state: State(wrappedValue: wrappedValue)) }
    public init(wrappedValue: String, _ key: String) where Value == String { self.init(state: State(wrappedValue: wrappedValue)) }
    public init(wrappedValue: URL, _ key: String) where Value == URL { self.init(state: State(wrappedValue: wrappedValue)) }
    public init(wrappedValue: Data, _ key: String) where Value == Data { self.init(state: State(wrappedValue: wrappedValue)) }
    public init(wrappedValue: Value, _ key: String) where Value: RawRepresentable, Value.RawValue == Int { self.init(state: State(wrappedValue: wrappedValue)) }
    public init(wrappedValue: Value, _ key: String) where Value: RawRepresentable, Value.RawValue == String { self.init(state: State(wrappedValue: wrappedValue)) }
}

@available(OpenSwiftUI_v2_0, *)
extension SceneStorage where Value: ExpressibleByNilLiteral {
    public init(_ key: String) where Value == Bool? { self.init(state: State(wrappedValue: nil)) }
    public init(_ key: String) where Value == Int? { self.init(state: State(wrappedValue: nil)) }
    public init(_ key: String) where Value == Double? { self.init(state: State(wrappedValue: nil)) }
    public init(_ key: String) where Value == String? { self.init(state: State(wrappedValue: nil)) }
    public init(_ key: String) where Value == URL? { self.init(state: State(wrappedValue: nil)) }
    public init(_ key: String) where Value == Data? { self.init(state: State(wrappedValue: nil)) }
}

// MARK: - Accessibility

@available(OpenSwiftUI_v1_0, *)
public struct AccessibilityActionKind: Equatable, Sendable {
    let name: String

    public static let `default` = AccessibilityActionKind(name: "")
    public static let escape = AccessibilityActionKind(name: "Escape")
    public static let magicTap = AccessibilityActionKind(name: "Magic Tap")
    public static let delete = AccessibilityActionKind(name: "Delete")
    public static let showMenu = AccessibilityActionKind(name: "Show Menu")

    init(name: String) { self.name = name }

    public init(named name: Text) { self.name = name._resolveText(in: EnvironmentValues()) }

    public static func == (a: AccessibilityActionKind, b: AccessibilityActionKind) -> Bool { a.name == b.name }

    fileprivate func action(_ handler: @escaping () -> Void) -> AccessibilityAttachment.Action { .init(name: name.isEmpty ? nil : .verbatim(name), handler: handler) }
}

@available(OpenSwiftUI_v1_0, *)
public enum AccessibilityAdjustmentDirection: Sendable, Equatable, Hashable {
    case increment
    case decrement
}

@available(OpenSwiftUI_v4_0, *)
public struct AccessibilityCustomContentKey {
    let label: Text
    public init(_ label: Text, id: String) { self.label = label }
    public init(_ labelKey: LocalizedStringKey, id: String) { label = Text(labelKey) }
    public init(_ labelKey: LocalizedStringKey) { label = Text(labelKey) }
}

// The helpers carry no availability so that every modifier can call them.
extension View {
    nonisolated func attaching(_ attachment: AccessibilityAttachment) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        ModifiedContent(content: self, modifier: AccessibilityAttachmentModifier(storage: MutableBox(attachment), behavior: nil))
    }
}

extension ModifiedContent where Modifier == AccessibilityAttachmentModifier {
    nonisolated func updatingAttachment(_ update: (inout AccessibilityAttachment) -> Void) -> Self {
        var attachment = modifier.storage.value
        update(&attachment)
        return Self(content: content, modifier: AccessibilityAttachmentModifier(storage: MutableBox(attachment), behavior: modifier.behavior))
    }
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func accessibilityLabel(_ label: Text) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.label = .text(label) }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityLabel<S>(_ label: S) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where S: StringProtocol {
        attaching(AccessibilityAttachment(label: .verbatim(String(label))))
    }

    nonisolated public func accessibilityLabel(_ label: Text, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.label = .text(label) } }
    }

    nonisolated public func accessibilityLabel(_ labelKey: LocalizedStringKey, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.label = .localized(labelKey) } }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityLabel<S>(_ label: S, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where S: StringProtocol {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.label = .verbatim(String(label)) } }
    }

    nonisolated public func accessibilityHint(_ hint: Text) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.hint = .text(hint) }
    }

    nonisolated public func accessibilityHint(_ hintKey: LocalizedStringKey) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.hint = .localized(hintKey) }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityHint<S>(_ hint: S) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where S: StringProtocol {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.hint = .verbatim(String(hint)) }
    }

    nonisolated public func accessibilityHint(_ hint: Text, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.hint = .text(hint) } }
    }

    nonisolated public func accessibilityHint(_ hintKey: LocalizedStringKey, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.hint = .localized(hintKey) } }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityHint<S>(_ hint: S, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where S: StringProtocol {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.hint = .verbatim(String(hint)) } }
    }

    nonisolated public func accessibilityValue(_ valueDescription: Text) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.value = .text(valueDescription) }
    }

    nonisolated public func accessibilityValue(_ valueKey: LocalizedStringKey) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.value = .localized(valueKey) }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityValue<S>(_ value: S) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where S: StringProtocol {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.value = .verbatim(String(value)) }
    }

    nonisolated public func accessibilityValue(_ valueDescription: Text, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.value = .text(valueDescription) } }
    }

    nonisolated public func accessibilityValue(_ valueKey: LocalizedStringKey, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.value = .localized(valueKey) } }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityValue<S>(_ value: S, isEnabled: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where S: StringProtocol {
        attaching(AccessibilityAttachment()).updatingAttachment { if isEnabled { $0.value = .verbatim(String(value)) } }
    }

    nonisolated public func accessibilityAction(_ actionKind: AccessibilityActionKind = .default, _ handler: @escaping () -> Void) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.actions.append(actionKind.action(handler)) }
    }

    nonisolated public func accessibilityAction(named name: Text, _ handler: @escaping () -> Void) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.actions.append(.init(name: .text(name), handler: handler)) }
    }

    nonisolated public func accessibilityAction(named nameKey: LocalizedStringKey, _ handler: @escaping () -> Void) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.actions.append(.init(name: .localized(nameKey), handler: handler)) }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityAction<S>(named name: S, _ handler: @escaping () -> Void) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where S: StringProtocol {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.actions.append(.init(name: .verbatim(String(name)), handler: handler)) }
    }

    nonisolated public func accessibilityAdjustableAction(_ handler: @escaping (AccessibilityAdjustmentDirection) -> Void) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.actions += [.init(name: .verbatim("Increment"), handler: { handler(.increment) }), .init(name: .verbatim("Decrement"), handler: { handler(.decrement) })] }
    }

    nonisolated public func accessibilityScrollAction(_ handler: @escaping (Edge) -> Void) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilitySortPriority(_ sortPriority: Double) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityRespondsToUserInteraction(_ respondsToUserInteraction: Bool = true) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityActivationPoint(_ activationPoint: CGPoint) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityActivationPoint(_ activationPoint: UnitPoint) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityInputLabels(_ inputLabels: [Text]) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityInputLabels(_ inputLabelKeys: [LocalizedStringKey]) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityInputLabels<S>(_ inputLabels: [S]) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where S: StringProtocol {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityTextContentType(_ value: AccessibilityTextContentType) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityHeading(_ level: AccessibilityHeadingLevel) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityCustomContent(_ key: AccessibilityCustomContentKey, _ value: Text?) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityCustomContent(_ labelKey: LocalizedStringKey, _ value: Text) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityCustomContent<V>(_ labelKey: LocalizedStringKey, _ value: V) -> ModifiedContent<Self, AccessibilityAttachmentModifier> where V: StringProtocol {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibility(label: Text) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.label = .text(label) }
    }

    nonisolated public func accessibility(value: Text) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.value = .text(value) }
    }

    nonisolated public func accessibility(hint: Text) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.hint = .text(hint) }
    }

    nonisolated public func accessibility(identifier: String) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.identifier = identifier }
    }

    nonisolated public func accessibility(hidden: Bool) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.isHidden = hidden }
    }

    nonisolated public func accessibility(addTraits traits: AccessibilityTraits) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.traits.formUnion(traits) }
    }

    nonisolated public func accessibility(removeTraits traits: AccessibilityTraits) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { $0.removedTraits.formUnion(traits) }
    }

    nonisolated public func accessibility(sortPriority: Double) -> ModifiedContent<Self, AccessibilityAttachmentModifier> {
        attaching(AccessibilityAttachment()).updatingAttachment { _ = $0 }
    }
}

@available(OpenSwiftUI_v1_0, *)
extension ModifiedContent where Modifier == AccessibilityAttachmentModifier {
    nonisolated public func accessibilityLabel(_ label: Text) -> Self {
        updatingAttachment { $0.label = .text(label) }
    }

    nonisolated public func accessibilityLabel(_ labelKey: LocalizedStringKey) -> Self {
        updatingAttachment { $0.label = .localized(labelKey) }
    }

    nonisolated public func accessibilityLabel(_ label: Text, isEnabled: Bool) -> Self {
        updatingAttachment { if isEnabled { $0.label = .text(label) } }
    }

    nonisolated public func accessibilityLabel(_ labelKey: LocalizedStringKey, isEnabled: Bool) -> Self {
        updatingAttachment { if isEnabled { $0.label = .localized(labelKey) } }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityLabel<S>(_ label: S, isEnabled: Bool) -> Self where S: StringProtocol {
        updatingAttachment { if isEnabled { $0.label = .verbatim(String(label)) } }
    }

    nonisolated public func accessibilityHint(_ hint: Text) -> Self {
        updatingAttachment { $0.hint = .text(hint) }
    }

    nonisolated public func accessibilityHint(_ hintKey: LocalizedStringKey) -> Self {
        updatingAttachment { $0.hint = .localized(hintKey) }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityHint<S>(_ hint: S) -> Self where S: StringProtocol {
        updatingAttachment { $0.hint = .verbatim(String(hint)) }
    }

    nonisolated public func accessibilityHint(_ hint: Text, isEnabled: Bool) -> Self {
        updatingAttachment { if isEnabled { $0.hint = .text(hint) } }
    }

    nonisolated public func accessibilityHint(_ hintKey: LocalizedStringKey, isEnabled: Bool) -> Self {
        updatingAttachment { if isEnabled { $0.hint = .localized(hintKey) } }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityHint<S>(_ hint: S, isEnabled: Bool) -> Self where S: StringProtocol {
        updatingAttachment { if isEnabled { $0.hint = .verbatim(String(hint)) } }
    }

    nonisolated public func accessibilityValue(_ valueDescription: Text) -> Self {
        updatingAttachment { $0.value = .text(valueDescription) }
    }

    nonisolated public func accessibilityValue(_ valueKey: LocalizedStringKey) -> Self {
        updatingAttachment { $0.value = .localized(valueKey) }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityValue<S>(_ value: S) -> Self where S: StringProtocol {
        updatingAttachment { $0.value = .verbatim(String(value)) }
    }

    nonisolated public func accessibilityValue(_ valueDescription: Text, isEnabled: Bool) -> Self {
        updatingAttachment { if isEnabled { $0.value = .text(valueDescription) } }
    }

    nonisolated public func accessibilityValue(_ valueKey: LocalizedStringKey, isEnabled: Bool) -> Self {
        updatingAttachment { if isEnabled { $0.value = .localized(valueKey) } }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityValue<S>(_ value: S, isEnabled: Bool) -> Self where S: StringProtocol {
        updatingAttachment { if isEnabled { $0.value = .verbatim(String(value)) } }
    }

    nonisolated public func accessibilityAction(_ actionKind: AccessibilityActionKind = .default, _ handler: @escaping () -> Void) -> Self {
        updatingAttachment { $0.actions.append(actionKind.action(handler)) }
    }

    nonisolated public func accessibilityAction(named name: Text, _ handler: @escaping () -> Void) -> Self {
        updatingAttachment { $0.actions.append(.init(name: .text(name), handler: handler)) }
    }

    nonisolated public func accessibilityAction(named nameKey: LocalizedStringKey, _ handler: @escaping () -> Void) -> Self {
        updatingAttachment { $0.actions.append(.init(name: .localized(nameKey), handler: handler)) }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityAction<S>(named name: S, _ handler: @escaping () -> Void) -> Self where S: StringProtocol {
        updatingAttachment { $0.actions.append(.init(name: .verbatim(String(name)), handler: handler)) }
    }

    nonisolated public func accessibilityAdjustableAction(_ handler: @escaping (AccessibilityAdjustmentDirection) -> Void) -> Self {
        updatingAttachment { $0.actions += [.init(name: .verbatim("Increment"), handler: { handler(.increment) }), .init(name: .verbatim("Decrement"), handler: { handler(.decrement) })] }
    }

    nonisolated public func accessibilityScrollAction(_ handler: @escaping (Edge) -> Void) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilitySortPriority(_ sortPriority: Double) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityRespondsToUserInteraction(_ respondsToUserInteraction: Bool = true) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityActivationPoint(_ activationPoint: CGPoint) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityActivationPoint(_ activationPoint: UnitPoint) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityInputLabels(_ inputLabels: [Text]) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityInputLabels(_ inputLabelKeys: [LocalizedStringKey]) -> Self {
        updatingAttachment { _ = $0 }
    }

    @_disfavoredOverload
    nonisolated public func accessibilityInputLabels<S>(_ inputLabels: [S]) -> Self where S: StringProtocol {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityTextContentType(_ value: AccessibilityTextContentType) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityHeading(_ level: AccessibilityHeadingLevel) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityCustomContent(_ key: AccessibilityCustomContentKey, _ value: Text?) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityCustomContent(_ labelKey: LocalizedStringKey, _ value: Text) -> Self {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityCustomContent<V>(_ labelKey: LocalizedStringKey, _ value: V) -> Self where V: StringProtocol {
        updatingAttachment { _ = $0 }
    }

    nonisolated public func accessibilityIdentifier(_ identifier: String) -> Self {
        updatingAttachment { $0.identifier = identifier }
    }

    nonisolated public func accessibilityHidden(_ hidden: Bool) -> Self {
        updatingAttachment { $0.isHidden = hidden }
    }

    nonisolated public func accessibility(label: Text) -> Self {
        updatingAttachment { $0.label = .text(label) }
    }

    nonisolated public func accessibility(value: Text) -> Self {
        updatingAttachment { $0.value = .text(value) }
    }

    nonisolated public func accessibility(hint: Text) -> Self {
        updatingAttachment { $0.hint = .text(hint) }
    }

    nonisolated public func accessibility(identifier: String) -> Self {
        updatingAttachment { $0.identifier = identifier }
    }

    nonisolated public func accessibility(hidden: Bool) -> Self {
        updatingAttachment { $0.isHidden = hidden }
    }

    nonisolated public func accessibility(addTraits traits: AccessibilityTraits) -> Self {
        updatingAttachment { $0.traits.formUnion(traits) }
    }

    nonisolated public func accessibility(removeTraits traits: AccessibilityTraits) -> Self {
        updatingAttachment { $0.removedTraits.formUnion(traits) }
    }

    nonisolated public func accessibility(sortPriority: Double) -> Self {
        updatingAttachment { _ = $0 }
    }
}

@available(OpenSwiftUI_v3_0, *)
extension View {
    nonisolated public func accessibilityActions<Content>(@ViewBuilder _ content: () -> Content) -> some View where Content: View { self }
    nonisolated public func accessibilityChildren<V>(@ViewBuilder children: () -> V) -> some View where V: View { self }
    nonisolated public func accessibilityFocused(_ condition: FocusState<Bool>.Binding) -> some View { self }
    nonisolated public func accessibilityIgnoresInvertColors(_ active: Bool = true) -> some View { self }
    nonisolated public func accessibilityLinkedGroup<ID>(id: ID, in namespace: Namespace.ID) -> some View where ID: Hashable { self }
    nonisolated public func accessibilityLabeledPair<ID>(role: AccessibilityLabeledPairRole, id: ID, in namespace: Namespace.ID) -> some View where ID: Hashable { self }
    nonisolated public func accessibilityRotorEntry<ID>(id: ID, in namespace: Namespace.ID) -> some View where ID: Hashable { self }
}

@available(OpenSwiftUI_v2_0, *)
public enum AccessibilityLabeledPairRole: Sendable { case label, content }

@available(OpenSwiftUI_v2_0, *)
@frozen
@propertyWrapper
public struct AccessibilityFocusState<Value>: DynamicProperty where Value: Hashable {
    @usableFromInline
    var state: State<Value>

    @frozen
    @propertyWrapper
    public struct Binding {
        @usableFromInline
        var binding: SwiftUI.Binding<Value>

        public var wrappedValue: Value {
            get { binding.wrappedValue }
            nonmutating set { binding.wrappedValue = newValue }
        }

        public var projectedValue: AccessibilityFocusState<Value>.Binding { self }
    }

    public var wrappedValue: Value {
        get { state.wrappedValue }
        nonmutating set { state.wrappedValue = newValue }
    }

    public var projectedValue: AccessibilityFocusState<Value>.Binding { Binding(binding: state.projectedValue) }

    public init() where Value == Bool { state = State(wrappedValue: false) }
    public init<T>() where Value == T?, T: Hashable { state = State(wrappedValue: nil) }
}

@available(*, unavailable)
extension AccessibilityFocusState: Sendable {}

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func accessibilityFocused(_ condition: AccessibilityFocusState<Bool>.Binding) -> some View { self }
    nonisolated public func accessibilityFocused<Value>(_ binding: AccessibilityFocusState<Value>.Binding, equals value: Value) -> some View where Value: Hashable { self }
}

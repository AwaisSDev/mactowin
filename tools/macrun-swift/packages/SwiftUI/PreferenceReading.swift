//
//  PreferenceReading.swift: anchors as preferences, and views made from what the views under them say. (mactowin)
//
//  The frozen structs are laid out as compiled programs fill them.
//

import OpenAttributeGraphShims
public import OpenCoreGraphicsShims

// MARK: - Writing anchors

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _AnchorWritingModifier<AnchorValue, Key>: ViewModifier, MultiViewModifier, PrimitiveViewModifier where Key: PreferenceKey {
    public typealias Body = Never

    public var anchor: Anchor<AnchorValue>.Source
    public var transform: (Anchor<AnchorValue>) -> Key.Value

    @inlinable
    public init(anchor: Anchor<AnchorValue>.Source, transform: @escaping (Anchor<AnchorValue>) -> Key.Value) {
        self.anchor = anchor
        self.transform = transform
    }

    nonisolated public static func _makeView(
        modifier: _GraphValue<Self>, inputs: _ViewInputs, body: @escaping (_Graph, _ViewInputs) -> _ViewOutputs
    ) -> _ViewOutputs {
        var inner = inputs
        inner.preferences.remove(Key.self)
        var outputs = body(_Graph(), inner)
        outputs.preferences.makePreferenceWriter(inputs: inputs.preferences, key: Key.self, value: Attribute(AnchoredValue(
            modifier: modifier.value, position: inputs.animatedPosition(), size: inputs.animatedCGSize(), transform: inputs.transform)))
        return outputs
    }

    private struct AnchoredValue: Rule {
        @Attribute var modifier: _AnchorWritingModifier
        @Attribute var position: ViewOrigin
        @Attribute var size: CGSize
        @Attribute var transform: ViewTransform

        var value: Key.Value {
            modifier.transform(modifier.anchor.prepare(geometry: AnchorGeometry(position: $position, size: $size, transform: $transform)))
        }
    }
}

@available(*, unavailable)
extension _AnchorWritingModifier: Sendable {}

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _AnchorTransformModifier<AnchorValue, Key>: ViewModifier, MultiViewModifier, PrimitiveViewModifier where Key: PreferenceKey {
    public typealias Body = Never

    public var anchor: Anchor<AnchorValue>.Source
    public var transform: (inout Key.Value, Anchor<AnchorValue>) -> Void

    @inlinable
    public init(anchor: Anchor<AnchorValue>.Source, transform: @escaping (inout Key.Value, Anchor<AnchorValue>) -> Void) {
        self.anchor = anchor
        self.transform = transform
    }

    nonisolated public static func _makeView(
        modifier: _GraphValue<Self>, inputs: _ViewInputs, body: @escaping (_Graph, _ViewInputs) -> _ViewOutputs
    ) -> _ViewOutputs {
        var outputs = body(_Graph(), inputs)
        outputs.preferences.makePreferenceTransformer(inputs: inputs.preferences, key: Key.self, transform: Attribute(AnchoredTransform(
            modifier: modifier.value, position: inputs.animatedPosition(), size: inputs.animatedCGSize(), transform: inputs.transform)))
        return outputs
    }

    private struct AnchoredTransform: Rule {
        @Attribute var modifier: _AnchorTransformModifier
        @Attribute var position: ViewOrigin
        @Attribute var size: CGSize
        @Attribute var transform: ViewTransform

        var value: (inout Key.Value) -> Void {
            let anchor = modifier.anchor.prepare(geometry: AnchorGeometry(position: $position, size: $size, transform: $transform)), change = modifier.transform
            return { change(&$0, anchor) }
        }
    }
}

@available(*, unavailable)
extension _AnchorTransformModifier: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension View {
    @inlinable
    nonisolated public func anchorPreference<A, K>(
        key _: K.Type = K.self, value: Anchor<A>.Source, transform: @escaping (Anchor<A>) -> K.Value
    ) -> some View where K: PreferenceKey {
        modifier(_AnchorWritingModifier<A, K>(anchor: value, transform: transform))
    }

    @inlinable
    nonisolated public func transformAnchorPreference<A, K>(
        key _: K.Type = K.self, value: Anchor<A>.Source, transform: @escaping (inout K.Value, Anchor<A>) -> Void
    ) -> some View where K: PreferenceKey {
        modifier(_AnchorTransformModifier<A, K>(anchor: value, transform: transform))
    }
}

// MARK: - Reading

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _PreferenceValue<Key> where Key: PreferenceKey {
    internal var number: UInt32                            // (the attribute's)

    internal init(attribute: Attribute<Key.Value>) { number = attribute.identifier.rawValue }

    fileprivate var attribute: Attribute<Key.Value> { Attribute(identifier: AnyAttribute(rawValue: number)) }
}

@available(*, unavailable)
extension _PreferenceValue: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension _PreferenceValue {
    @inlinable
    public func _force<T>(@ViewBuilder _ transform: @escaping (Key.Value) -> T) -> _PreferenceReadingView<Key, T> where T: View {
        _PreferenceReadingView(value: self, transform: transform)
    }
}

/// Shows what `transform` makes of the value; what that says itself for the key is not heard (it would never come to an end).
@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _PreferenceReadingView<Key, Content>: View, UnaryView, PrimitiveView where Key: PreferenceKey, Content: View {
    public typealias Body = Never

    public var value: _PreferenceValue<Key>
    public var transform: (Key.Value) -> Content

    @inlinable
    public init(value: _PreferenceValue<Key>, transform: @escaping (Key.Value) -> Content) {
        self.value = value
        self.transform = transform
    }

    nonisolated public static func _makeView(view: _GraphValue<Self>, inputs: _ViewInputs) -> _ViewOutputs {
        var inputs = inputs
        inputs.preferences.remove(Key.self)
        return Content.makeDebuggableView(view: _GraphValue(Attribute(Child(view: view.value))), inputs: inputs)
    }

    private struct Child: Rule {
        @Attribute var view: _PreferenceReadingView

        var value: Content {
            let said = view.value.attribute.value
            return withObservation { view.transform(said) }
        }
    }
}

@available(*, unavailable)
extension _PreferenceReadingView: Sendable {}

/// Gives a view what is said for a key inside of that same view.
@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _DelayedPreferenceView<Key, Content>: View, UnaryView, PrimitiveView where Key: PreferenceKey, Content: View {
    public typealias Body = Never

    public var transform: (_PreferenceValue<Key>) -> Content

    @inlinable
    public init(transform: @escaping (_PreferenceValue<Key>) -> Content) {
        self.transform = transform
    }

    nonisolated public static func _makeView(view: _GraphValue<Self>, inputs: _ViewInputs) -> _ViewOutputs {
        let said = Attribute(Source())
        var inner = inputs
        inner.preferences.add(Key.self)
        var outputs = Content.makeDebuggableView(view: _GraphValue(Attribute(Child(view: view.value, said: said))), inputs: inner)
        said.mutateBody(as: Source.self, invalidating: true) { [value = outputs.preferences[Key.self]] in $0.$source = value }
        if !inputs.preferences.contains(Key.self) { outputs.preferences[Key.self] = nil }
        return outputs
    }

    private struct Source: Rule {
        @OptionalAttribute var source: Key.Value?
        var value: Key.Value { source ?? Key.defaultValue }
    }

    private struct Child: Rule {
        @Attribute var view: _DelayedPreferenceView
        let said: Attribute<Key.Value>

        var value: Content { view.transform(_PreferenceValue(attribute: said)) }
    }
}

@available(*, unavailable)
extension _DelayedPreferenceView: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension PreferenceKey {
    @inlinable
    public static func _delay<T>(_ transform: @escaping (_PreferenceValue<Self>) -> T) -> _DelayedPreferenceView<Self, T> where T: View {
        _DelayedPreferenceView(transform: transform)
    }
}

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _OverlayPreferenceModifier<Key, Content>: ViewModifier where Key: PreferenceKey, Content: View {
    public let transform: (Key.Value) -> Content
    public let alignment: Alignment

    @inlinable
    nonisolated public init(alignment: Alignment = .center, @ViewBuilder transform: @escaping (Key.Value) -> Content) {
        self.transform = transform
        self.alignment = alignment
    }

    public func body(content: _ViewModifier_Content<_OverlayPreferenceModifier<Key, Content>>) -> some View {
        Key._delay { said in content.overlay(said._force(transform), alignment: alignment) }
    }
}

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _BackgroundPreferenceModifier<Key, Content>: ViewModifier where Key: PreferenceKey, Content: View {
    public let transform: (Key.Value) -> Content
    public let alignment: Alignment

    @inlinable
    nonisolated public init(alignment: Alignment = .center, @ViewBuilder transform: @escaping (Key.Value) -> Content) {
        self.transform = transform
        self.alignment = alignment
    }

    public func body(content: _ViewModifier_Content<_BackgroundPreferenceModifier<Key, Content>>) -> some View {
        Key._delay { said in content.background(said._force(transform), alignment: alignment) }
    }
}

@available(*, unavailable)
extension _OverlayPreferenceModifier: Sendable {}

@available(*, unavailable)
extension _BackgroundPreferenceModifier: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension View {
    @inlinable
    nonisolated public func overlayPreferenceValue<Key, T>(
        _: Key.Type = Key.self, @ViewBuilder _ transform: @escaping (Key.Value) -> T
    ) -> some View where Key: PreferenceKey, T: View {
        modifier(_OverlayPreferenceModifier<Key, T>(transform: transform))
    }

    @inlinable
    nonisolated public func overlayPreferenceValue<K, V>(
        _: K.Type, alignment: Alignment = .center, @ViewBuilder _ transform: @escaping (K.Value) -> V
    ) -> some View where K: PreferenceKey, V: View {
        modifier(_OverlayPreferenceModifier<K, V>(alignment: alignment, transform: transform))
    }

    @inlinable
    nonisolated public func backgroundPreferenceValue<Key, T>(
        _: Key.Type = Key.self, @ViewBuilder _ transform: @escaping (Key.Value) -> T
    ) -> some View where Key: PreferenceKey, T: View {
        modifier(_BackgroundPreferenceModifier<Key, T>(transform: transform))
    }

    @inlinable
    nonisolated public func backgroundPreferenceValue<K, V>(
        _: K.Type, alignment: Alignment = .center, @ViewBuilder _ transform: @escaping (K.Value) -> V
    ) -> some View where K: PreferenceKey, V: View {
        modifier(_BackgroundPreferenceModifier<K, V>(alignment: alignment, transform: transform))
    }
}

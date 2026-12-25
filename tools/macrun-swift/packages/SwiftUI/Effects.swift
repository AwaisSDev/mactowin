//
//  Effects.swift: the colour effects, and what programs of newer systems put on views: symbol effects, glass, pointers. (maclayer)
//

public import AppKit
public import OpenCoreGraphicsShims
public import Symbols

// MARK: - Colours of a view and all in it

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _SaturationEffect: RendererEffect, Equatable {
    public var amount: Double

    @inlinable
    nonisolated public init(amount: Double) { self.amount = amount }

    public var animatableData: Double {
        get { amount }
        set { amount = newValue }
    }

    package func effectValue(size: CGSize) -> DisplayList.Effect { .filter(.saturation(amount)) }

    nonisolated public static func == (a: _SaturationEffect, b: _SaturationEffect) -> Bool { a.amount == b.amount }
}

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _BrightnessEffect: RendererEffect, Equatable {
    public var amount: Double

    @inlinable
    nonisolated public init(amount: Double) { self.amount = amount }

    public var animatableData: Double {
        get { amount }
        set { amount = newValue }
    }

    package func effectValue(size: CGSize) -> DisplayList.Effect { .filter(.brightness(amount)) }

    nonisolated public static func == (a: _BrightnessEffect, b: _BrightnessEffect) -> Bool { a.amount == b.amount }
}

@available(OpenSwiftUI_v1_0, *)
@frozen
public struct _GrayscaleEffect: RendererEffect, Equatable {
    public var amount: Double

    @inlinable
    nonisolated public init(amount: Double) { self.amount = amount }

    public var animatableData: Double {
        get { amount }
        set { amount = newValue }
    }

    package func effectValue(size: CGSize) -> DisplayList.Effect { .filter(.grayscale(amount)) }

    nonisolated public static func == (a: _GrayscaleEffect, b: _GrayscaleEffect) -> Bool { a.amount == b.amount }
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    @inlinable
    nonisolated public func saturation(_ amount: Double) -> some View { modifier(_SaturationEffect(amount: amount)) }

    @inlinable
    nonisolated public func brightness(_ amount: Double) -> some View { modifier(_BrightnessEffect(amount: amount)) }

    @inlinable
    nonisolated public func grayscale(_ amount: Double) -> some View { modifier(_GrayscaleEffect(amount: amount)) }
}

// MARK: - Cells of a grid

@available(OpenSwiftUI_v4_0, *)
@frozen
public struct _GridCellSizeModifier: ViewModifier {
    @usableFromInline
    internal var columns: Int?

    @inlinable
    nonisolated internal init(columns: Int?) { self.columns = columns }

    nonisolated public func body(content: Content) -> some View {
        content.layoutValue(key: GridCellColumns.self, value: max(1, columns ?? 1))
    }
}

@available(OpenSwiftUI_v4_0, *)
@frozen
public struct _GridUnsizedAxesModifier: ViewModifier {
    @usableFromInline
    internal var axes: Axis.Set

    @inlinable
    nonisolated internal init(axes: Axis.Set) { self.axes = axes }

    nonisolated public func body(content: Content) -> some View { content.layoutValue(key: GridCellUnsizedAxes.self, value: axes) }
}

@available(OpenSwiftUI_v4_0, *)
@frozen
public struct _GridAnchorModifier: ViewModifier {
    @usableFromInline
    internal var anchor: UnitPoint

    @inlinable
    nonisolated internal init(anchor: UnitPoint) { self.anchor = anchor }

    nonisolated public func body(content: Content) -> some View { content.layoutValue(key: GridCellAnchor.self, value: anchor) }
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    @inlinable
    nonisolated public func gridCellColumns(_ count: Int) -> some View { modifier(_GridCellSizeModifier(columns: count)) }

    @inlinable
    nonisolated public func gridCellAnchor(_ anchor: UnitPoint) -> some View { modifier(_GridAnchorModifier(anchor: anchor)) }

    @inlinable
    nonisolated public func gridCellUnsizedAxes(_ axes: Axis.Set) -> some View { modifier(_GridUnsizedAxesModifier(axes: axes)) }
}

// MARK: - Moving symbols

@available(OpenSwiftUI_v5_0, *)
@frozen
public struct _IndefiniteSymbolEffectModifier: ViewModifier {
    @usableFromInline
    var effect: SymbolEffectConfiguration
    @usableFromInline
    var options: SymbolEffectOptions
    @usableFromInline
    var isActive: Bool

    @inlinable
    nonisolated init(effect: SymbolEffectConfiguration, options: SymbolEffectOptions, isActive: Bool) {
        self.effect = effect
        self.options = options
        self.isActive = isActive
    }

    public func body(content: Content) -> some View { content }
}

@available(OpenSwiftUI_v5_0, *)
public struct _DiscreteSymbolEffectModifier<Value>: ViewModifier where Value: Equatable {
    var effect: SymbolEffectConfiguration
    var options: SymbolEffectOptions
    var value: Value

    public func body(content: Content) -> some View { content }
}

@available(OpenSwiftUI_v5_0, *)
extension View {
    nonisolated public func symbolEffect<T>(
        _ effect: T, options: SymbolEffectOptions = .default, isActive: Bool = true
    ) -> some View where T: IndefiniteSymbolEffect, T: SymbolEffect {
        modifier(_IndefiniteSymbolEffectModifier(effect: effect.configuration, options: options, isActive: isActive))
    }

    nonisolated public func symbolEffect<T, U>(
        _ effect: T, options: SymbolEffectOptions = .default, value: U
    ) -> some View where T: DiscreteSymbolEffect, T: SymbolEffect, U: Equatable {
        modifier(_DiscreteSymbolEffectModifier(effect: effect.configuration, options: options, value: value))
    }

    nonisolated public func symbolEffectsRemoved(_ isEnabled: Bool = true) -> some View { self }
}

// MARK: - Glass: a bright, seen-through platter

@available(OpenSwiftUI_v7_0, *)
public struct Glass: Equatable, Sendable {
    enum Kind { case regular, clear, identity }
    var kind: Kind
    var color: Color?
    var isInteractive = false

    public static var regular: Glass { .init(kind: .regular) }
    public static var clear: Glass { .init(kind: .clear) }
    public static var identity: Glass { .init(kind: .identity) }

    public func tint(_ color: Color?) -> Glass {
        var glass = self
        glass.color = color
        return glass
    }

    public func interactive(_ isEnabled: Bool = true) -> Glass {
        var glass = self
        glass.isInteractive = isEnabled
        return glass
    }

    public static func == (a: Glass, b: Glass) -> Bool { a.kind == b.kind && a.color == b.color && a.isInteractive == b.isInteractive }
}

@available(OpenSwiftUI_v7_0, *)
public struct DefaultGlassEffectShape: Shape {
    public init() {}
    nonisolated public func path(in rect: CGRect) -> Path { Capsule().path(in: rect) }
}

@available(OpenSwiftUI_v7_0, *)
@MainActor
@preconcurrency
public struct GlassEffectContainer<Content>: View, Sendable where Content: View {
    private let content: Content

    nonisolated public init(spacing: CGFloat? = nil, @ViewBuilder content: () -> Content) { self.content = content() }

    public var body: some View { content }
}

@available(OpenSwiftUI_v7_0, *)
public struct GlassEffectTransition: Sendable {
    let number: Int
    public static var matchedGeometry: GlassEffectTransition { .init(number: 0) }
    public static var materialize: GlassEffectTransition { .init(number: 1) }
    public static var identity: GlassEffectTransition { .init(number: 2) }
}

@available(OpenSwiftUI_v7_0, *)
extension View {
    nonisolated public func glassEffect(_ glass: Glass = .regular, in shape: some Shape = DefaultGlassEffectShape()) -> some View {
        modifier(GlassModifier(glass: glass, shape: shape))
    }

    nonisolated public func glassEffectID(_ id: (some Hashable & Sendable)?, in namespace: Namespace.ID) -> some View { self }
    nonisolated public func glassEffectUnion(id: (some Hashable & Sendable)?, namespace: Namespace.ID) -> some View { self }
    nonisolated public func glassEffectTransition(_ transition: GlassEffectTransition) -> some View { self }
}

@available(OpenSwiftUI_v7_0, *)
private struct GlassModifier<S: Shape>: ViewModifier {
    var glass: Glass
    var shape: S
    @Environment(\.colorScheme) private var colorScheme

    nonisolated init(glass: Glass, shape: S) {
        self.glass = glass
        self.shape = shape
    }

    func body(content: Content) -> some View {
        content.background {
            if glass.kind != .identity {
                let dark = colorScheme == .dark
                ZStack {
                    shape.fill(dark ? Color(white: 0.24).opacity(0.85) : Color.white.opacity(glass.kind == .clear ? 0.4 : 0.72))
                    if let color = glass.color { shape.fill(color.opacity(0.75)) }
                    shape.stroke(Color.primary.opacity(dark ? 0.2 : 0.12), lineWidth: 1)
                }
            }
        }
    }
}

// MARK: - The pointer over a view

@available(OpenSwiftUI_v6_0, *)
public struct PointerStyle: Hashable, Sendable {
    enum Kind: Hashable {
        case `default`, text, verticalText, choose, link, grabIdle, grabActive, zoomIn, zoomOut, columnResize, rowResize, frameResize
    }
    let kind: Kind

    public static var `default`: PointerStyle { .init(kind: .default) }
    public static var horizontalText: PointerStyle { .init(kind: .text) }
    public static var verticalText: PointerStyle { .init(kind: .verticalText) }
    public static var rectSelection: PointerStyle { .init(kind: .choose) }
    public static var link: PointerStyle { .init(kind: .link) }
    public static var grabIdle: PointerStyle { .init(kind: .grabIdle) }
    public static var grabActive: PointerStyle { .init(kind: .grabActive) }
    public static var zoomIn: PointerStyle { .init(kind: .zoomIn) }
    public static var zoomOut: PointerStyle { .init(kind: .zoomOut) }
    public static var columnResize: PointerStyle { .init(kind: .columnResize) }
    public static var rowResize: PointerStyle { .init(kind: .rowResize) }
    public static func columnResize(directions: HorizontalDirection.Set) -> PointerStyle { .init(kind: .columnResize) }
    public static func rowResize(directions: VerticalDirection.Set) -> PointerStyle { .init(kind: .rowResize) }

    public static func == (a: PointerStyle, b: PointerStyle) -> Bool { a.kind == b.kind }
    public func hash(into hasher: inout Hasher) { hasher.combine(kind) }

    fileprivate var cursor: NSCursor {
        switch kind {
        case .default, .zoomIn, .zoomOut, .frameResize: .arrow
        case .text: .iBeam
        case .verticalText: .iBeam
        case .choose: .crosshair
        case .link: .pointingHand
        case .grabIdle: .openHand
        case .grabActive: .closedHand
        case .columnResize: .resizeLeftRight
        case .rowResize: .resizeUpDown
        }
    }
}

@available(OpenSwiftUI_v6_0, *)
extension View {
    nonisolated public func pointerStyle(_ style: PointerStyle?) -> some View {
        modifier(PointerModifier(style: style))
    }

    nonisolated public func pointerVisibility(_ visibility: Visibility) -> some View { self }
}

@available(OpenSwiftUI_v6_0, *)
private struct PointerModifier: ViewModifier {
    var style: PointerStyle?
    @State private var pushed = Pushed()

    final class Pushed { var is_ = false }

    nonisolated init(style: PointerStyle?) { self.style = style }

    func body(content: Content) -> some View {
        content.onHover { over in
            if over, let style, !pushed.is_ {
                style.cursor.push()
                pushed.is_ = true
            } else if !over, pushed.is_ {
                NSCursor.pop()
                pushed.is_ = false
            }
        }
    }
}

// (Apple's are compiled into the programs that use them, too.)
@available(macOS 12.0, *)
extension ShapeStyle where Self == Material {
  @_alwaysEmitIntoClient public static var regularMaterial: Material { .regular }
  @_alwaysEmitIntoClient public static var thickMaterial: Material { .thick }
  @_alwaysEmitIntoClient public static var thinMaterial: Material { .thin }
  @_alwaysEmitIntoClient public static var ultraThinMaterial: Material { .ultraThin }
  @_alwaysEmitIntoClient public static var ultraThickMaterial: Material { .ultraThick }
  @_alwaysEmitIntoClient public static var bar: Material { .bar }
}

@available(macOS 12.0, *)
extension ShapeStyle where Self == LinearGradient {
  public static func linearGradient(_ gradient: Gradient, startPoint: UnitPoint, endPoint: UnitPoint) -> LinearGradient {
    LinearGradient(gradient: gradient, startPoint: startPoint, endPoint: endPoint)
  }
  public static func linearGradient(colors: [Color], startPoint: UnitPoint, endPoint: UnitPoint) -> LinearGradient {
    LinearGradient(gradient: Gradient(colors: colors), startPoint: startPoint, endPoint: endPoint)
  }
  public static func linearGradient(stops: [Gradient.Stop], startPoint: UnitPoint, endPoint: UnitPoint) -> LinearGradient {
    LinearGradient(gradient: Gradient(stops: stops), startPoint: startPoint, endPoint: endPoint)
  }
}

@available(macOS 12.0, *)
extension ShapeStyle where Self == RadialGradient {
  public static func radialGradient(_ gradient: Gradient, center: UnitPoint, startRadius: CGFloat, endRadius: CGFloat) -> RadialGradient {
    RadialGradient(gradient: gradient, center: center, startRadius: startRadius, endRadius: endRadius)
  }
  public static func radialGradient(colors: [Color], center: UnitPoint, startRadius: CGFloat, endRadius: CGFloat) -> RadialGradient {
    RadialGradient(gradient: Gradient(colors: colors), center: center, startRadius: startRadius, endRadius: endRadius)
  }
}

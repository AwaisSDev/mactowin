// maclayer's Symbols: the movements a symbol picture can make, as values. They are remembered and not shown. After Apple's
// public documentation. MIT.

public struct SymbolEffectConfiguration: Hashable, Sendable {
  let name: String
}

public protocol SymbolEffect { var configuration: SymbolEffectConfiguration { get } }
extension SymbolEffect { public var configuration: SymbolEffectConfiguration { return .init(name: String(describing: self)) } }

public protocol ContentTransitionSymbolEffect {}
public protocol DiscreteSymbolEffect {}
public protocol IndefiniteSymbolEffect {}
public protocol TransitionSymbolEffect {}

/// How a movement was asked for: up or down, by layer or as one, and so on.
struct Manner: OptionSet, Hashable, Sendable {
  let rawValue: UInt16
  static let up = Manner(rawValue: 1), down = Manner(rawValue: 2), layers = Manner(rawValue: 4), whole = Manner(rawValue: 8)
  static let off = Manner(rawValue: 16), gathering = Manner(rawValue: 32), one = Manner(rawValue: 64), back = Manner(rawValue: 128)
  static let dim = Manner(rawValue: 256), hide = Manner(rawValue: 512), left = Manner(rawValue: 1024), right = Manner(rawValue: 2048)
  func with(_ more: Manner) -> Manner { return union(more) }
}

public struct AutomaticSymbolEffect: SymbolEffect, ContentTransitionSymbolEffect, TransitionSymbolEffect, Hashable, Sendable {
  public init() {}
}

public struct BounceSymbolEffect: SymbolEffect, DiscreteSymbolEffect, IndefiniteSymbolEffect, Hashable, Sendable {
  var manner: Manner = []
  public init() {}
  init(_ m: Manner) { manner = m }
  public var up: Self { return .init(manner.with(.up)) }
  public var down: Self { return .init(manner.with(.down)) }
  public var byLayer: Self { return .init(manner.with(.layers)) }
  public var wholeSymbol: Self { return .init(manner.with(.whole)) }
}

public struct PulseSymbolEffect: SymbolEffect, DiscreteSymbolEffect, IndefiniteSymbolEffect, Hashable, Sendable {
  var manner: Manner = []
  public init() {}
  init(_ m: Manner) { manner = m }
  public var byLayer: Self { return .init(manner.with(.layers)) }
  public var wholeSymbol: Self { return .init(manner.with(.whole)) }
}

public struct ScaleSymbolEffect: SymbolEffect, IndefiniteSymbolEffect, Hashable, Sendable {
  var manner: Manner = []
  public init() {}
  init(_ m: Manner) { manner = m }
  public var up: Self { return .init(manner.with(.up)) }
  public var down: Self { return .init(manner.with(.down)) }
  public var byLayer: Self { return .init(manner.with(.layers)) }
  public var wholeSymbol: Self { return .init(manner.with(.whole)) }
}

public struct AppearSymbolEffect: SymbolEffect, IndefiniteSymbolEffect, TransitionSymbolEffect, Hashable, Sendable {
  var manner: Manner = []
  public init() {}
  init(_ m: Manner) { manner = m }
  public var up: Self { return .init(manner.with(.up)) }
  public var down: Self { return .init(manner.with(.down)) }
  public var byLayer: Self { return .init(manner.with(.layers)) }
  public var wholeSymbol: Self { return .init(manner.with(.whole)) }
}

public struct DisappearSymbolEffect: SymbolEffect, IndefiniteSymbolEffect, TransitionSymbolEffect, Hashable, Sendable {
  var manner: Manner = []
  public init() {}
  init(_ m: Manner) { manner = m }
  public var up: Self { return .init(manner.with(.up)) }
  public var down: Self { return .init(manner.with(.down)) }
  public var byLayer: Self { return .init(manner.with(.layers)) }
  public var wholeSymbol: Self { return .init(manner.with(.whole)) }
}

public struct ReplaceSymbolEffect: SymbolEffect, ContentTransitionSymbolEffect, Hashable, Sendable {
  public struct MagicReplace: SymbolEffect, ContentTransitionSymbolEffect, Hashable, Sendable { let fallback: ReplaceSymbolEffect }
  var manner: Manner = []
  public init() {}
  init(_ m: Manner) { manner = m }
  public var downUp: Self { return .init(manner.with([.down, .up])) }
  public var upUp: Self { return .init(manner.with(.up)) }
  public var offUp: Self { return .init(manner.with([.off, .up])) }
  public var byLayer: Self { return .init(manner.with(.layers)) }
  public var wholeSymbol: Self { return .init(manner.with(.whole)) }
  public static var downUp: Self { return .init([.down, .up]) }
  public static var upUp: Self { return .init(.up) }
  public static var offUp: Self { return .init([.off, .up]) }
  public func magic(fallback: ReplaceSymbolEffect) -> MagicReplace { return .init(fallback: fallback) }
}

public struct VariableColorSymbolEffect: SymbolEffect, DiscreteSymbolEffect, IndefiniteSymbolEffect, Hashable, Sendable {
  var manner: Manner = []
  public init() {}
  init(_ m: Manner) { manner = m }
  public var cumulative: Self { return .init(manner.with(.gathering)) }
  public var iterative: Self { return .init(manner.with(.one)) }
  public var reversing: Self { return .init(manner.with(.back)) }
  public var nonReversing: Self { return .init(manner.subtracting(.back)) }
  public var dimInactiveLayers: Self { return .init(manner.with(.dim)) }
  public var hideInactiveLayers: Self { return .init(manner.with(.hide)) }
}

public struct BreatheSymbolEffect: SymbolEffect, DiscreteSymbolEffect, IndefiniteSymbolEffect, Hashable, Sendable { public init() {} }
public struct RotateSymbolEffect: SymbolEffect, DiscreteSymbolEffect, IndefiniteSymbolEffect, Hashable, Sendable { public init() {} }
public struct WiggleSymbolEffect: SymbolEffect, DiscreteSymbolEffect, IndefiniteSymbolEffect, Hashable, Sendable { public init() {} }

extension SymbolEffect where Self == AutomaticSymbolEffect { public static var automatic: Self { return .init() } }
extension SymbolEffect where Self == BounceSymbolEffect { public static var bounce: Self { return .init() } }
extension SymbolEffect where Self == PulseSymbolEffect { public static var pulse: Self { return .init() } }
extension SymbolEffect where Self == ScaleSymbolEffect { public static var scale: Self { return .init() } }
extension SymbolEffect where Self == AppearSymbolEffect { public static var appear: Self { return .init() } }
extension SymbolEffect where Self == DisappearSymbolEffect { public static var disappear: Self { return .init() } }
extension SymbolEffect where Self == ReplaceSymbolEffect { public static var replace: Self { return .init() } }
extension SymbolEffect where Self == VariableColorSymbolEffect { public static var variableColor: Self { return .init() } }
extension SymbolEffect where Self == BreatheSymbolEffect { public static var breathe: Self { return .init() } }
extension SymbolEffect where Self == RotateSymbolEffect { public static var rotate: Self { return .init() } }
extension SymbolEffect where Self == WiggleSymbolEffect { public static var wiggle: Self { return .init() } }

public struct SymbolEffectOptions: Hashable, Sendable {
  var pace = 1.0, times: Int? = nil, forever = false
  public static var `default`: Self { return .init() }
  public static var repeating: Self { return Self.default.repeating }
  public static var nonRepeating: Self { return Self.default.nonRepeating }
  public static func speed(_ speed: Double) -> Self { return Self.default.speed(speed) }
  public static func `repeat`(_ count: Int?) -> Self { return Self.default.repeat(count) }
  public var repeating: Self { var o = self; o.forever = true; return o }
  public var nonRepeating: Self { var o = self; (o.forever, o.times) = (false, 1); return o }
  public func speed(_ speed: Double) -> Self { var o = self; o.pace = speed; return o }
  public func `repeat`(_ count: Int?) -> Self { var o = self; o.times = count; return o }
}

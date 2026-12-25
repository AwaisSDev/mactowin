// maclayer's Swift overlay of CoreMedia: CMTime's arithmetic, done here (a value over a scale, or a special one).
@_exported import CoreMedia

extension CMTime {
  private init(flags: CMTimeFlags) { self.init(value: 0, timescale: 0, flags: flags, epoch: 0) }
  public init(value: CMTimeValue, timescale: CMTimeScale) { self.init(value: value, timescale: timescale, flags: .valid, epoch: 0) }
  public init(seconds: Double, preferredTimescale: CMTimeScale) {
    guard seconds.isFinite, preferredTimescale > 0 else {
      self.init(flags: seconds == .infinity ? [.valid, .positiveInfinity] : seconds == -.infinity ? [.valid, .negativeInfinity] : [])
      return
    }
    let v = (seconds * Double(preferredTimescale)).rounded(.toNearestOrAwayFromZero)
    let flags: CMTimeFlags = v / Double(preferredTimescale) == seconds ? .valid : [.valid, .hasBeenRounded]
    self.init(value: CMTimeValue(v), timescale: preferredTimescale, flags: flags, epoch: 0)
  }
  public static let invalid = CMTime(flags: [])
  public static let zero = CMTime(value: 0, timescale: 1)
  public static let positiveInfinity = CMTime(flags: [.valid, .positiveInfinity])
  public static let negativeInfinity = CMTime(flags: [.valid, .negativeInfinity])
  public static let indefinite = CMTime(flags: [.valid, .indefinite])

  public var isValid: Bool { return flags.contains(.valid) }
  public var isPositiveInfinity: Bool { return isValid && flags.contains(.positiveInfinity) }
  public var isNegativeInfinity: Bool { return isValid && flags.contains(.negativeInfinity) }
  public var isIndefinite: Bool { return isValid && flags.contains(.indefinite) }
  public var isNumeric: Bool { return isValid && flags.isDisjoint(with: [.positiveInfinity, .negativeInfinity, .indefinite]) }
  public var hasBeenRounded: Bool { return isNumeric && flags.contains(.hasBeenRounded) }
  public var seconds: Double {
    if isNumeric { return timescale == 0 ? .nan : Double(value) / Double(timescale) }
    return isPositiveInfinity ? .infinity : isNegativeInfinity ? -.infinity : .nan
  }
  private static func combined(_ a: CMTime, _ b: CMTime, _ sign: CMTimeValue) -> CMTime {
    guard a.isNumeric, b.isNumeric, a.timescale > 0, b.timescale > 0 else {
      return !a.isValid || !b.isValid ? invalid : !a.isNumeric ? a : sign > 0 || b.isIndefinite ? b : b.isPositiveInfinity ? negativeInfinity : positiveInfinity
    }
    if a.timescale == b.timescale { return CMTime(value: a.value + sign * b.value, timescale: a.timescale) }
    var x = Int64(a.timescale), y = Int64(b.timescale)
    while y != 0 { (x, y) = (y, x % y) }
    let scale = Int64(a.timescale) / x * Int64(b.timescale)
    guard scale <= Int64(CMTimeScale.max) else { return CMTime(seconds: a.seconds + Double(sign) * b.seconds, preferredTimescale: 1_000_000_000) }
    return CMTime(value: a.value * (scale / Int64(a.timescale)) + sign * b.value * (scale / Int64(b.timescale)), timescale: CMTimeScale(scale))
  }
  public static func + (addend1: CMTime, addend2: CMTime) -> CMTime { return combined(addend1, addend2, 1) }
  public static func - (minuend: CMTime, subtrahend: CMTime) -> CMTime { return combined(minuend, subtrahend, -1) }
  /// Invalid times come before all others, indefinite ones after.
  private var place: (Int, Double) {
    return !isValid ? (0, 0) : isNegativeInfinity ? (1, 0) : isNumeric ? (2, seconds) : isPositiveInfinity ? (3, 0) : (4, 0)
  }
}

extension CMTime: Equatable, Comparable {
  public static func < (time1: CMTime, time2: CMTime) -> Bool { return time1.place < time2.place }
  public static func <= (time1: CMTime, time2: CMTime) -> Bool { return time1.place <= time2.place }
  public static func > (time1: CMTime, time2: CMTime) -> Bool { return time1.place > time2.place }
  public static func >= (time1: CMTime, time2: CMTime) -> Bool { return time1.place >= time2.place }
  public static func == (time1: CMTime, time2: CMTime) -> Bool { return time1.place == time2.place }
  public static func != (time1: CMTime, time2: CMTime) -> Bool { return time1.place != time2.place }
}

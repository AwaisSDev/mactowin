// Between maclayer's Foundation overlay (the Objective-C classes as Swift values) and the newer files of Swift's own
// Foundation, which expect their own Locale, Calendar and String underneath. maclayer's own, MIT.
internal import _FoundationICU
internal import os

extension Locale {
  /// Nothing the user set by hand is kept beside the identifier.
  var identifierCapturingPreferences: String { return identifier }
  func forceFirstWeekday(_ calendar: Calendar.Identifier) -> Locale.Weekday? { return nil }

  private func keyword(_ key: ICULegacyKey) -> String? {
    return _withFixedCharBuffer { uloc_getKeywordValue(identifier, key.key, $0, $1, &$2) }
  }

  /// Whether hours go to 12 or to 24: what the identifier says, or what the language does.
  public var hourCycle: HourCycle {
    if let said = keyword(HourCycle.legacyKeywordKey), let cycle = HourCycle(rawValue: said) { return cycle }
    var place = identifier
    if let other = keyword(Region.legacyKeywordKey), other.count > 2 { place = "und_" + other.prefix(2).uppercased() }
    return ICUPatternGenerator.cachedPatternGenerator(localeIdentifier: place, calendarIdentifier: calendar.identifier)?.defaultHourCycle
      ?? .zeroToTwentyThree
  }
}

extension Calendar {
  static func localeIdentifierWithCalendar(localeIdentifier: String, calendarIdentifier: Calendar.Identifier) -> String? {
    var text = [CChar](repeating: 0, count: 256)
    var status = U_ZERO_ERROR
    guard uloc_canonicalize(localeIdentifier, &text, 256, &status) < 256, status.isSuccess else { return nil }
    guard uloc_setKeywordValue("calendar", calendarIdentifier.cldrIdentifier, &text, 256, &status) > 0, status.isSuccess else { return nil }
    return String(cString: text)
  }

  func _dateComponents(_ wanted: ComponentSet, from date: Date) -> DateComponents { return dateComponents(wanted.set, from: date) }

  static let _allIdentifiers: [Identifier] = [
    .gregorian, .buddhist, .chinese, .coptic, .ethiopicAmeteMihret, .ethiopicAmeteAlem, .hebrew, .iso8601, .indian, .islamic, .islamicCivil,
    .japanese, .persian, .republicOfChina, .islamicTabular, .islamicUmmAlQura, .bangla, .gujarati, .kannada, .malayalam, .marathi, .odia, .tamil, .telugu, .vikram, .dangi, .vietnamese]
  static func _names(_ identifier: Identifier) -> (apple: String, cldr: String) {
    return (Calendar._toNSCalendarIdentifier(identifier).rawValue, identifier.cldrIdentifier)
  }

  func _isLeapMonth(_ date: Date) -> Bool { return hasRepeatingMonths && dateComponents([.month], from: date).isLeapMonth == true }
}

extension Calendar.Identifier: Codable {
  package static let legacyKeywordKey = ICULegacyKey("calendar")
  public init(from decoder: Decoder) throws {
    let name = try decoder.singleValueContainer().decode(String.self)
    guard let found = Calendar._allIdentifiers.first(where: { $0.cldrIdentifier == name || Calendar._names($0).apple == name }) else {
      throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "There is no calendar \(name)."))
    }
    self = found
  }
  public func encode(to encoder: Encoder) throws {
    var container = encoder.singleValueContainer()
    try container.encode(cldrIdentifier)
  }
}

extension TimeZone {
  package static let legacyKeywordKey = ICULegacyKey("timezone")
  public static var gmt: TimeZone { return TimeZone(secondsFromGMT: 0)! }
  /// The offset of a zone that is only an offset.
  var fixedOffsetFromGMT: Int? { return identifier == "GMT" || identifier.hasPrefix("GMT+") || identifier.hasPrefix("GMT-") ? secondsFromGMT() : nil }
}

extension DateComponents {
  init(calendar: Calendar?, timeZone: TimeZone?, rawEra: Int?, rawYear: Int?, rawMonth: Int?, rawDay: Int?, rawHour: Int?, rawMinute: Int?,
       rawSecond: Int?, rawNanosecond: Int?, rawWeekday: Int?, rawWeekdayOrdinal: Int?, rawQuarter: Int?, rawWeekOfMonth: Int?,
       rawWeekOfYear: Int?, rawYearForWeekOfYear: Int?, rawDayOfYear: Int?) {
    self.init(calendar: calendar, timeZone: timeZone, era: rawEra, year: rawYear, month: rawMonth, day: rawDay, hour: rawHour, minute: rawMinute,
              second: rawSecond, nanosecond: rawNanosecond, weekday: rawWeekday, weekdayOrdinal: rawWeekdayOrdinal, quarter: rawQuarter,
              weekOfMonth: rawWeekOfMonth, weekOfYear: rawWeekOfYear, yearForWeekOfYear: rawYearForWeekOfYear)
    dayOfYear = rawDayOfYear
  }
}

extension Date {
  public static var now: Date { return Date() }
  public func formatted<F: Foundation.FormatStyle>(_ format: F) -> F.FormatOutput where F.FormatInput == Date { return format.format(self) }
  public init<T: Foundation.ParseStrategy>(_ value: T.ParseInput, strategy: T) throws where T.ParseOutput == Self { self = try strategy.parse(value) }
  @_disfavoredOverload
  public init<T: Foundation.ParseStrategy, Value: StringProtocol>(_ value: Value, strategy: T) throws where T.ParseOutput == Self, T.ParseInput == String {
    self = try strategy.parse(String(value))
  }
}

extension ComparisonResult {
  init<T: Comparable>(_ a: T, _ b: T) { self = a < b ? .orderedAscending : b < a ? .orderedDescending : .orderedSame }
}

extension UTF8.CodeUnit {
  static let newline: UInt8 = 10
  static let carriageReturn: UInt8 = 13
}

extension Logger {
  func error(_ message: String) { NSLog("%@", message as NSString) }
}

extension DateComponents {
  /// Every field that counts something, times value.
  func scaled(by value: Int) -> DateComponents {
    var out = self
    for field in [\DateComponents.era, \.year, \.month, \.day, \.hour, \.minute, \.second, \.nanosecond, \.quarter, \.weekOfMonth, \.weekOfYear,
                  \.yearForWeekOfYear] as [WritableKeyPath<DateComponents, Int?>] {
      out[keyPath: field] = self[keyPath: field].map { $0 * value }
    }
    return out
  }
}

extension KeyPath {
  /// Key paths can go to other threads; the compiler wants to be told.
  package var _unsafeAssumeSendable: KeyPath<Root, Value> & Sendable {
    func same<A, B>(_ a: A) -> B { return a as! B }
    return same(self) as KeyPath<Root, Value> & Sendable
  }
}

/// The text for a key in a bundle's .strings files.
public func NSLocalizedString(_ key: String, tableName: String? = nil, bundle: Bundle = Bundle.main, value: String = "", comment: String) -> String {
  return bundle.localizedString(forKey: key, value: value, table: tableName)
}

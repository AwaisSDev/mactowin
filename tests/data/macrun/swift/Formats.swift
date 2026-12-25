// Foundation's newer half: attributed strings, Markdown, and the styles that write dates, numbers, spans of time and lists.
import Foundation

let us = Locale(identifier: "en_US"), utc = TimeZone(identifier: "UTC")!
var calendar = Calendar(identifier: .gregorian)
calendar.timeZone = utc
let when = Date(timeIntervalSince1970: 1_700_000_000)              // Tuesday, November 14, 2023 22:13:20

func say(_ name: String, _ text: Any) { print("\(name): \(text)") }

// --- attributed strings
var hello = AttributedString("Hello, brave new world")
if let range = hello.range(of: "brave") { hello[range].link = URL(string: "https://example.com") }
for run in hello.runs { say("run", "\(String(hello[run.range].characters))|\(run.link?.absoluteString ?? "-")") }
hello.characters.removeLast(6)
say("shorter", String(hello.characters))
var tag = AttributeContainer()
tag.languageIdentifier = "en"
say("merged", hello.mergingAttributes(tag).runs.count)
let old = NSAttributedString(hello)
say("as NSAttributedString", "\(old.length) \(old.string)")
say("and back", AttributedString(old) == hello)
do {
  let text = try AttributedString(markdown: "Some **bold**, *thin* and `code` with a [link](https://swift.org).")
  for run in text.runs {
    say("markdown", "\(String(text[run.range].characters))|\(run.inlinePresentationIntent?.rawValue ?? 0)|\(run.link?.host ?? "-")")
  }
  let coded = try JSONEncoder().encode(hello)
  say("coded", try JSONDecoder().decode(AttributedString.self, from: coded) == hello)
} catch { say("error", error) }

// --- numbers
say("integer", 1234567.formatted(.number.locale(us)))
say("no groups", 1234567.formatted(.number.grouping(.never).locale(us)))
say("signs", [5, -5, 0].map { $0.formatted(.number.sign(strategy: .always()).locale(us)) })
say("double", 1234.5678.formatted(.number.precision(.fractionLength(2)).locale(us)))
say("significant", 0.00123456.formatted(.number.precision(.significantDigits(3)).locale(us)))
say("scientific", 123456.0.formatted(.number.notation(.scientific).locale(us)))
say("compact", [999, 1500, 25_300, 7_800_000].map { $0.formatted(.number.notation(.compactName).locale(us)) })
say("percent", 0.256.formatted(.percent.locale(us)))
say("dollars", 1234.5.formatted(.currency(code: "USD").locale(us)))
say("euros", 1234.5.formatted(.currency(code: "EUR").locale(Locale(identifier: "de_DE"))))
say("yen", 1234.5.formatted(.currency(code: "JPY").locale(us)))
say("rounded", 12.5.formatted(.number.rounded(rule: .toNearestOrEven, increment: 1).locale(us)))
say("decimal", Decimal(string: "98765.4321")!.formatted(.number.locale(us)))
say("parsed", (try? Int("1,234", format: .number.locale(us))) as Any)
say("parsed double", (try? Double("1,234.5", format: .number.locale(us))) as Any)
say("bytes", (1_500_000 as Int64).formatted(.byteCount(style: .file).locale(us)))

// --- dates
var style = Date.FormatStyle(date: .long, time: .standard, locale: us, calendar: calendar, timeZone: utc)
say("long", when.formatted(style))
style = Date.FormatStyle(locale: us, calendar: calendar, timeZone: utc)
say("fields", when.formatted(style.weekday(.wide).month(.abbreviated).day()))
say("numbers", when.formatted(style.year().month(.twoDigits).day(.twoDigits)))
say("hour", when.formatted(style.hour().minute()))
say("iso", when.formatted(.iso8601))
say("iso day", when.formatted(Date.ISO8601FormatStyle(timeZone: utc).year().month().day()))
let plain = Date.VerbatimFormatStyle(format: "\(year: .defaultDigits)/\(month: .twoDigits)", locale: us, timeZone: utc, calendar: calendar)
say("verbatim", when.formatted(plain))
say("read", (try? Date("2023-11-14T22:13:20Z", strategy: .iso8601)) == when)
let ago = Date.RelativeFormatStyle(presentation: .named, unitsStyle: .wide, locale: us)
say("relative", ago.format(Date(timeIntervalSinceNow: -3 * 86400 - 60)))
say("tomorrow", ago.format(Date(timeIntervalSinceNow: 86400 + 60)))
let span = Date.IntervalFormatStyle(date: .abbreviated, time: .shortened, locale: us, calendar: calendar, timeZone: utc)
say("interval", (when..<when.addingTimeInterval(3600)).formatted(span))

// --- spans of time, lists
let ride = Duration.seconds(3725)
say("clock", ride.formatted(.time(pattern: .hourMinuteSecond).locale(us)))
say("units", ride.formatted(.units(allowed: [.hours, .minutes, .seconds], width: .wide).locale(us)))
say("narrow", ride.formatted(.units(allowed: [.hours, .minutes], width: .narrow).locale(us)))
say("list", ["apples", "pears", "plums"].formatted(.list(type: .and).locale(us)))
say("or", [1, 2].formatted(.list(memberStyle: .number, type: .or).locale(us)))

// --- locales, sorting
say("locale", "\(Locale(identifier: "zh_TW").language.script?.identifier ?? "-") \(us.region?.identifier ?? "-") \(us.hourCycle)")
struct Person { let name: String, age: Int }
let people = [Person(name: "Zoe", age: 30), Person(name: "Adam", age: 41), Person(name: "Eve", age: 30)]
say("sorted", people.sorted(using: [KeyPathComparator(\.age), KeyPathComparator(\.name, order: .reverse)]).map(\.name))
say("localized", String(localized: "Found \(3) files"))

// Swift's Foundation value types on top of macrun's Foundation: UUID, index sets, calendars, URL requests
// and components, resource values, property lists, errors, and observing key paths.
import Foundation

func section(_ name: String, _ body: () throws -> String) {
    do { print("\(name): \(try body())") } catch { print("\(name): threw \(error)") }
}

section("uuid") {
    let u = UUID(uuidString: "e621e1f8-c36c-495a-93fc-0c247a3e6e5f")!
    return "\(u) \(u.uuid.0) \(UUID() != UUID()) \(UUID(uuidString: "nope") == nil) \((u as NSUUID).uuidString == u.uuidString) \(Set([u, u]).count)"
}
section("indexset") {
    var s = IndexSet(integersIn: 2..<6)
    s.insert(9); s.remove(3)
    let ranges = s.rangeView.map { "\($0.lowerBound)-\($0.upperBound)" }.joined(separator: ",")
    let o = NSIndexSet(indexesIn: NSRange(location: 4, length: 3)) as IndexSet
    return "\(Array(s)) \(ranges) \(s.contains(4)) \(Array(s.union(o))) \(Array(s.intersection(o))) \(s.integerGreaterThan(5)!) \(s.count) \(Array(s.filteredIndexSet { $0 % 2 == 0 }))"
}
section("indexpath") {
    let p: IndexPath = [1, 2, 3]
    return "\(p) \(p.dropLast()) \(p.appending(4).count) \(p < [1, 3]) \((p as NSIndexPath).length)"
}
var cal = Calendar(identifier: .gregorian)
cal.timeZone = TimeZone(identifier: "America/New_York")!
cal.locale = Locale(identifier: "en_US")
section("calendar") {
    let d = cal.date(from: DateComponents(year: 2024, month: 3, day: 9, hour: 2, minute: 30))!
    let next = cal.date(byAdding: .day, value: 1, to: d)!          // 2:30 does not exist on March 10
    let c = cal.dateComponents([.year, .month, .day, .hour, .minute, .weekday, .weekOfYear], from: next)
    let gap = cal.dateComponents([.month, .day], from: d, to: cal.date(from: DateComponents(year: 2024, month: 12, day: 25))!)
    return "\(Int(d.timeIntervalSince1970)) \(c.month!)/\(c.day!) \(c.hour!):\(c.minute!) weekday \(c.weekday!) week \(c.weekOfYear!) | \(gap.month!) months \(gap.day!) days | \(cal.range(of: .day, in: .month, for: DateComponents(calendar: cal, year: 2024, month: 2).date!)!) \(cal.isDate(d, inSameDayAs: next)) \(cal.component(.weekday, from: d)) \(cal.startOfDay(for: next).timeIntervalSince1970)"
}
section("matching") {
    let start = cal.date(from: DateComponents(year: 2024, month: 1, day: 1))!
    let friday13 = cal.nextDate(after: start, matching: DateComponents(day: 13, weekday: 6), matchingPolicy: .nextTime)!
    var n = 0, last = start
    cal.enumerateDates(startingAfter: start, matching: DateComponents(day: 1, hour: 0), matchingPolicy: .nextTime) { date, _, stop in
        n += 1; last = date!; if n == 3 { stop = true }
    }
    let week = cal.dateInterval(of: .weekOfYear, for: start)!
    return "\(cal.dateComponents([.month, .day], from: friday13)) | \(n) \(cal.component(.month, from: last)) | \(Int(week.duration)) \(week.contains(start))"
}
section("timezone") {
    let z = TimeZone(identifier: "Europe/Paris")!, summer = Date(timeIntervalSince1970: 1_720_000_000)
    return "\(z.identifier) \(z.secondsFromGMT(for: summer)) \(z.isDaylightSavingTime(for: summer)) \(TimeZone(secondsFromGMT: 3600)!.secondsFromGMT()) \(TimeZone(identifier: "Nowhere/Land") == nil) \(Int(z.nextDaylightSavingTimeTransition(after: summer)!.timeIntervalSince1970))"
}
section("components") {
    var c = URLComponents(string: "https://bob@example.com:8080/a%20b?q=1&r=x%26y#top")!
    let items = c.queryItems!.map { "\($0.name)=\($0.value ?? "nil")" }.joined(separator: ";")
    let range = c.string![c.rangeOfHost!]
    c.queryItems = [URLQueryItem(name: "a", value: "b c"), URLQueryItem(name: "z", value: nil)]
    c.port = nil; c.user = nil
    return "\(items) \(c.path) \(c.host!) \(range) \(c.url!) \(c.fragment!)"
}
section("request") {
    var r = URLRequest(url: URL(string: "https://example.com/api")!, timeoutInterval: 12)
    r.httpMethod = "POST"; r.httpBody = Data("hi".utf8)
    r.setValue("text/plain", forHTTPHeaderField: "Content-Type")
    var copy = r; copy.httpMethod = "PUT"
    return "\(r.httpMethod!) \(copy.httpMethod!) \(r.timeoutInterval) \(r.httpBody!.count) \(r.value(forHTTPHeaderField: "content-type")!) \(r) \(r == r) \(r == copy)"
}
section("files") {
    let fm = FileManager.default
    let dir = fm.temporaryDirectory.appendingPathComponent("macrun-types-\(UUID().uuidString)", isDirectory: true)
    try fm.createDirectory(at: dir.appendingPathComponent("sub/deep"), withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: dir) }
    var file = dir.appendingPathComponent("a.txt")
    try "hello".write(to: file, atomically: true, encoding: .utf8)
    try Data(count: 3).write(to: dir.appendingPathComponent("sub/.hidden"))
    try Data(count: 3).write(to: dir.appendingPathComponent("sub/deep/z"))
    let v = try file.resourceValues(forKeys: [.fileSizeKey, .isDirectoryKey, .nameKey, .isRegularFileKey])
    var set = URLResourceValues(); set.contentModificationDate = Date(timeIntervalSince1970: 1_000_000_000)
    try file.setResourceValues(set)
    let m = try file.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate!
    var names: [String] = []
    let walk = fm.enumerator(at: dir, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])!
    for case let u as URL in walk {
        names.append("\(u.lastPathComponent)@\(walk.level)")
        if u.lastPathComponent == "deep" { walk.skipDescendants() }
    }
    var missing = ""
    do { _ = try dir.appendingPathComponent("none").resourceValues(forKeys: [.fileSizeKey]) }
    catch let e as CocoaError where e.code == .fileReadNoSuchFile { missing = "fileReadNoSuchFile" }
    let mark = try file.bookmarkData(); var stale = true
    let back = try URL(resolvingBookmarkData: mark, bookmarkDataIsStale: &stale)
    return "\(v.fileSize!) \(v.isDirectory!) \(v.name!) \(v.isRegularFile!) \(Int(m.timeIntervalSince1970)) \(names) \(missing) \(back == file) \(stale)"
}
section("errors") {
    do { _ = try Data(contentsOf: URL(fileURLWithPath: "/no/such/file")) }
    catch let e as CocoaError { return "\(e.code == .fileReadNoSuchFile) \(e.errorCode) \(URLError(.timedOut).code.rawValue) \(POSIXError(.ENOENT).code == .ENOENT) \((URLError(.cancelled) as NSError).domain) \(CocoaError.error(.fileWriteNoPermission, userInfo: ["k": 1]).localizedDescription.isEmpty)" }
    return "none"
}
struct Settings: Codable, Equatable { var name: String; var sizes: [Double]; var on: Bool; var when: Date; var blob: Data; var nested: [String: Int] }
section("plist") {
    let s = Settings(name: "x & y", sizes: [1, 2.5], on: true, when: Date(timeIntervalSince1970: 86400), blob: Data([1, 2]), nested: ["a": 1])
    let e = PropertyListEncoder(); e.outputFormat = .xml
    let xml = try e.encode(s); e.outputFormat = .binary
    let bin = try e.encode(s), d = PropertyListDecoder()
    return "\(try d.decode(Settings.self, from: xml) == s) \(try d.decode(Settings.self, from: bin) == s) \(String(decoding: xml, as: UTF8.self).contains("<string>x &amp; y</string>")) \(String(decoding: bin.prefix(8), as: UTF8.self))"
}
final class Model: NSObject {
    @objc dynamic var title = "old"
    @objc dynamic var count = 1
}
section("observing") {
    let m = Model(); var log: [String] = []
    var a: NSKeyValueObservation? = m.observe(\.title, options: [.old, .new]) { _, c in log.append("\(c.oldValue!)->\(c.newValue!)") }
    let b = m.observe(\.count, options: [.initial, .new]) { o, c in log.append("\(o.count) \(c.newValue!)") }
    m.title = "new"; m.count = 2
    a?.invalidate(); a = nil
    m.title = "newer"; m.count += 1
    b.invalidate()
    return "\(log)"
}
section("archive") {
    let data = try NSKeyedArchiver.archivedData(withRootObject: ["k": [1, 2]] as NSDictionary, requiringSecureCoding: false)
    let u = try NSKeyedUnarchiver(forReadingFrom: data); u.requiresSecureCoding = false
    let d = u.decodeObject(forKey: NSKeyedArchiveRootObjectKey) as! [String: [Int]]
    let s = try NSKeyedUnarchiver.unarchivedObject(ofClass: NSDictionary.self, from: data)!
    return "\(d) \(s.count)"
}
section("scanner") {
    let s = Scanner(string: "width: 12.5, 0x1F left")
    let w = s.scanUpToString(":")!, c = s.scanString(":")!, d = s.scanDouble()!, comma = s.scanCharacter()!
    let h = s.scanInt(representation: .hexadecimal)!, rest = s.scanUpToCharacters(from: .newlines)!
    return "\(w)\(c)\(d)\(comma)\(h) \(rest) \(s.isAtEnd)"
}
section("affine") {
    var t = AffineTransform(translationByX: 10, byY: 20); t.scale(2); t.rotate(byDegrees: 90)
    let p = t.transform(NSPoint(x: 1, y: 0)), q = t.inverted()!.transform(p)
    let n = t as NSAffineTransform, r = n.transform(NSPoint(x: 1, y: 0))
    return "\(p.x.rounded()) \(p.y.rounded()) \(q.x.rounded()) \(r.y.rounded()) \((n as AffineTransform) == t)"
}
section("names") {
    var c = PersonNameComponents(); c.givenName = "Ada"; c.familyName = "Lovelace"
    var d = c; d.givenName = "A."
    return "\(c.givenName!) \(c.familyName!) \(c.middleName == nil) \(c == d) \((c as NSPersonNameComponents).givenName!)"
}
section("interval") {
    let a = DateInterval(start: Date(timeIntervalSince1970: 0), duration: 100), b = DateInterval(start: Date(timeIntervalSince1970: 50), duration: 100)
    return "\(a.intersection(with: b)!.duration) \(a.intersects(b)) \(a < b) \(a.end.timeIntervalSince1970)"
}

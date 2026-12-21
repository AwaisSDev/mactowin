// The value types and APIs of mactowin's Swift Foundation, Dispatch and Darwin overlays, checked against
// the answers macOS gives.
import Foundation
import Dispatch
import Darwin

func section(_ name: String, _ body: () throws -> String) {
    do { print("\(name): \(try body())") } catch { print("\(name): threw \(error)") }
}

section("search") {
    let s = "Größe: 42 bananas, 7 Bananas"
    let r = s.range(of: "bananas")!
    let ci = s.range(of: "BANANAS", options: [.caseInsensitive, .backwards])!
    return "\(s[r]) \(s.distance(from: s.startIndex, to: r.lowerBound)) \(s[ci]) \(s.contains("42")) \(s.contains("43")) "
        + "\(s.localizedCaseInsensitiveContains("GRÖSSE:")) \(s.localizedCaseInsensitiveContains("größe:"))"
}
section("replace") {
    "a-b-c".replacingOccurrences(of: "-", with: "+") + " " + "x,y;z".components(separatedBy: CharacterSet(charactersIn: ",;")).joined(separator: "|")
        + " [" + "  pad ".trimmingCharacters(in: .whitespaces) + "] " + "7".padding(toLength: 3, withPad: "0", startingAt: 0)
}
section("url") {
    let u = URL(string: "https://user@example.com:8080/a/b.txt?q=1#frag")!
    let f = URL(fileURLWithPath: "/tmp/dir", isDirectory: true).appendingPathComponent("x y.tar").appendingPathExtension("gz")
    return "\(u.host!) \(u.port!) \(u.path) \(u.query!) \(u.fragment!) \(u.pathExtension) | \(f.path) \(f.absoluteString) \(f.deletingPathExtension().lastPathComponent) \(u == URL(string: u.absoluteString)!)"
}
section("data") {
    var d = Data("hello".utf8)
    let copy = d
    d.append(contentsOf: [0x21, 0x00, 0xFF])
    d[0] = 0x4A
    let big = Data(repeating: 7, count: 100_000)
    let slice = big[50_000..<50_010]
    return "\(d.count) \(d.base64EncodedString()) \(String(data: copy, encoding: .utf8)!) \(slice.startIndex) \(slice.reduce(0) { $0 + Int($1) }) \(Data(base64Encoded: "aGk=")! == Data("hi".utf8)) \(String(data: Data([0xFF, 0xFE, 0xFF]), encoding: .utf8) == nil)"
}
section("file") {
    let u = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("mactowin-values.bin")
    try Data([1, 2, 3, 4]).write(to: u, options: .atomic)
    let back = try Data(contentsOf: u)
    let fd = open(u.path, O_RDONLY)
    var b = [UInt8](repeating: 0, count: 4)
    let n = read(fd, &b, 4)
    close(fd)
    let missing = open("/no/such/file", O_RDONLY)
    let e = errno
    unlink(u.path)
    return "\(back.map { $0 }) \(n) \(b) \(missing) \(e == POSIXErrorCode.ENOENT.rawValue)"
}
struct Point: Codable, Equatable { var x: Int; var y: Double; var name: String?; var tags: [String]; var on: Bool }
section("json") {
    let e = JSONEncoder()
    e.outputFormatting = .sortedKeys
    let p = Point(x: 3, y: 2.5, name: "p/q", tags: ["a", "é"], on: true)
    let d = try e.encode(p)
    return "\(String(data: d, encoding: .utf8)!) \(try JSONDecoder().decode(Point.self, from: d) == p)"
}
section("json error") {
    do { _ = try JSONDecoder().decode(Point.self, from: Data("{\"x\": true}".utf8)); return "no error" }
    catch DecodingError.typeMismatch(let t, _) { return "typeMismatch \(t)" }
}
section("decimal") {
    let a = Decimal(string: "0.1")!, b = Decimal(string: "0.2")!
    return "\(a + b) \(a + b == Decimal(string: "0.3")!) \(Decimal(10) / Decimal(4)) \(-a * 3) \(a < b)"
}
section("date") {
    let d = Date(timeIntervalSince1970: 1_000_000_000)
    return "\(d.timeIntervalSinceReferenceDate) \(d) \(d.addingTimeInterval(60) > d)"
}
enum Failure: Error, LocalizedError { case broken; var errorDescription: String? { "it broke" } }
section("error") { "\(Failure.broken.localizedDescription) | \((Failure.broken as NSError).code)" }
section("sets") {
    let v = CharacterSet(charactersIn: "aeiou")
    return "\(v.contains("e")) \(v.inverted.contains("e")) \("programming".unicodeScalars.filter { v.contains($0) }.count) \(CharacterSet.decimalDigits.contains("7"))"
}
section("localized") {
    let n = 3
    return String(localized: "\(n) files in \("Docs")") + " " + NSLocalizedString("Hello", comment: "")
}
section("collections") {
    let d: NSMutableDictionary = ["k": 1]
    d["k2"] = "v"
    var total = 0
    for x in [1, 2, 3] as NSArray { total += x as! Int }
    return "\(d.count) \(d["k2"]!) \(total) \(NSRange("{4, 9}")!) \(Range(NSRange(location: 1, length: 2), in: "héy")!.lowerBound > "héy".startIndex)"
}
section("dispatch") {
    let q = DispatchQueue(label: "work", attributes: .concurrent), g = DispatchGroup(), lock = NSLock()
    var sum = 0
    for i in 1...10 { q.async(group: g) { lock.lock(); sum += i; lock.unlock() } }
    let r = g.wait(timeout: .now() + 20)
    let item = DispatchWorkItem { sum += 100 }
    q.sync(execute: item)
    let sem = DispatchSemaphore(value: 0)
    DispatchQueue.global().async { sem.signal() }
    return "\(sum) \(r == .success) \(q.label) \(sem.wait(timeout: .now() + 20) == .success) \(DispatchQueue(label: "s").sync { 6 * 7 })"
}

// Swift's own layers over os, UniformTypeIdentifiers, CoreMedia, CoreGraphics and Foundation's units,
// files, and (with the address of a server as argument) URL loading with async and web sockets.
import CoreGraphics
import CoreMedia
import Foundation
import UniformTypeIdentifiers
import os

func types() {
  print("types:", UTType.png.identifier, UTType.png.conforms(to: .image), UTType.png.conforms(to: .text), UTType.pdf.preferredFilenameExtension ?? "-",
        UTType.html.preferredMIMEType ?? "-")
  print("found:", UTType(filenameExtension: "txt")?.identifier ?? "-", UTType(mimeType: "image/jpeg")?.identifier ?? "-",
        UTType("public.nothing-known") == nil, UTType(filenameExtension: "qqzz")?.isDynamic ?? false)
  print("sets:", Set([UTType.png, .jpeg, .png]).count, UTType.swiftSource.isSubtype(of: .sourceCode), UTType.data.isSupertype(of: .image))
}

func times() {
  let a = CMTime(value: 3, timescale: 2), b = CMTime(seconds: 0.25, preferredTimescale: 600)
  let sum = a + b
  print("times:", sum.value, sum.timescale, sum.seconds, (a - b).seconds, a > b, CMTime.zero < b, CMTime.invalid.isValid,
        CMTime.positiveInfinity > a, a == CMTime(value: 6, timescale: 4))
}

func measures() {
  let run = Measurement(value: 5, unit: UnitLength.kilometers), mile = Measurement(value: 1, unit: UnitLength.miles)
  print("lengths:", run.converted(to: .meters), run > mile, (run + mile).unit.symbol, (run * 2).value, String(format: "%.3f", mile.converted(to: .feet).value))
  let warm = Measurement(value: 100, unit: UnitTemperature.celsius).converted(to: .fahrenheit)
  print("heat:", String(format: "%.2f", warm.value), warm.unit.symbol, Measurement(value: 2, unit: UnitDuration.hours).converted(to: .minutes).value,
        Measurement(value: 90, unit: UnitAngle.degrees) == Measurement(value: 0.25, unit: UnitAngle.revolutions))
}

func files() throws {
  let url = FileManager.default.temporaryDirectory.appendingPathComponent("macrun-systems-\(UUID().uuidString)")
  try Data("first line\nsecond line\n".utf8).write(to: url)
  defer { try? FileManager.default.removeItem(at: url) }
  let h = try FileHandle(forUpdating: url)
  let five = try h.read(upToCount: 5) ?? Data()
  let end = try h.seekToEnd()
  try h.write(contentsOf: Data("third\n".utf8))
  try h.seek(toOffset: 11)
  let rest = try h.readToEnd() ?? Data()
  print("files:", String(decoding: five, as: UTF8.self), end, String(decoding: rest, as: UTF8.self).split(separator: "\n"), try h.offset())
  try h.close()
}

func drawing() {
  let path = CGMutablePath()
  path.addLines(between: [CGPoint(x: 0, y: 0), CGPoint(x: 10, y: 0), CGPoint(x: 10, y: 5)])
  let both = CGMutablePath()
  both.addPath(path, transform: CGAffineTransform(translationX: 5, y: 5))
  both.addRects([CGRect(x: 0, y: 0, width: 2, height: 2)])
  let space = CGColorSpaceCreateDeviceRGB()
  let c = CGContext(data: nil, width: 8, height: 8, bitsPerComponent: 8, bytesPerRow: 32, space: space,
                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
  c.addRect(CGRect(x: 0, y: 0, width: 8, height: 8))
  c.addRect(CGRect(x: 2, y: 2, width: 4, height: 4))
  c.clip(using: .evenOdd)
  c.setFillColor(CGColor.white)
  c.fill(CGRect(x: 0, y: 0, width: 8, height: 8))
  let bytes = c.data!.assumingMemoryBound(to: UInt8.self)
  print("drawing:", both.boundingBox, bytes[0], bytes[4 * 32 + 4 * 4 + 3], CGColor.clear.alpha)
}

func boxes() {
  let v: Any = NSValue(rect: CGRect(x: 1, y: 2, width: 3, height: 4))
  let d = NSData(data: Data([1, 2, 3]))
  print("boxes:", (v as? CGRect) ?? .zero, d.endIndex, d[1])
}

nonisolated let lock = OSAllocatedUnfairLock(initialState: 0)
nonisolated(unsafe) let log = OSLog(subsystem: "org.example.systems", category: "test")

actor Counter {
  var n = 0
  func add(_ k: Int) -> Int { n += k; return n }
}

@MainActor final class Notes {
  static let shared = Notes()
  var steps: [String] = []
  func note(_ s: String) { steps.append(s + (Thread.isMainThread ? "" : " (elsewhere)")) }
}

func jobs() async {
  let counter = Counter()
  let total = await withTaskGroup(of: Int.self) { group in
    for i in 1...20 {
      group.addTask {
        lock.withLock { $0 += i }
        return await counter.add(i)
      }
    }
    return await group.reduce(0) { max($0, $1) }
  }
  await Notes.shared.note("main")
  let away = await Task.detached { !Thread.isMainThread }.value
  try? await Task.sleep(nanoseconds: 2_000_000)
  let steps = await Notes.shared.steps
  print("jobs:", total, lock.withLock { $0 }, steps, away)
  os_log(.info, log: log, "only for the log")
}

func network(_ server: String) async throws {
  let (data, response) = try await URLSession.shared.data(from: URL(string: "http://\(server)/hello")!)
  print("loaded:", String(decoding: data, as: UTF8.self), (response as! HTTPURLResponse).statusCode)
  var r = URLRequest(url: URL(string: "http://\(server)/echo")!)
  r.httpMethod = "POST"
  print("sent:", String(decoding: try await URLSession.shared.upload(for: r, from: Data("up".utf8)).0, as: UTF8.self))
  let (file, _) = try await URLSession.shared.download(from: URL(string: "http://\(server)/hello")!)
  print("downloaded:", try String(contentsOf: file, encoding: .utf8))
  do { _ = try await URLSession.shared.data(from: URL(string: "http://127.0.0.1:1/")!) } catch {
    print("refused:", (error as? URLError)?.code == .cannotConnectToHost)
  }
  let socket = URLSession.shared.webSocketTask(with: URL(string: "ws://\(server)/socket")!)
  socket.resume()
  try await socket.send(.string("grüße"))
  if case .string(let s) = try await socket.receive() { print("socket text:", s) }
  try await socket.send(.data(Data(repeating: 7, count: 70_000)))
  if case .data(let d) = try await socket.receive() { print("socket data:", d.count, d.allSatisfy { $0 == 7 }) }
  socket.cancel(with: .normalClosure, reason: nil)
}

types()
times()
measures()
try files()
drawing()
boxes()
await jobs()
if CommandLine.arguments.count > 1 { try await network(CommandLine.arguments[1]) }

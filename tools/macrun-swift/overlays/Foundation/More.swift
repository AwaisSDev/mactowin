// mactowin's Swift Foundation overlay: geometry as values of NSValue, file handles that throw, URL loading with async and
// await, web socket messages, measurements, coding with a configuration. (This file is mactowin's own.)
@_exported import Foundation
import _Concurrency

// ---------------------------------------------------------------------------- NSValue

private func unbox<T>(_ source: NSValue, _ type: String, _ get: (NSValue) -> T) -> T? { return get(source) }

extension CGRect: _ObjectiveCBridgeable {
  public func _bridgeToObjectiveC() -> NSValue { return NSValue(rect: self) }
  public static func _forceBridgeFromObjectiveC(_ source: NSValue, result: inout CGRect?) { result = source.rectValue }
  public static func _conditionallyBridgeFromObjectiveC(_ source: NSValue, result: inout CGRect?) -> Bool {
    result = source.rectValue
    return true
  }
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSValue?) -> CGRect { return source?.rectValue ?? .zero }
}

extension CGPoint: _ObjectiveCBridgeable {
  public func _bridgeToObjectiveC() -> NSValue { return NSValue(point: self) }
  public static func _forceBridgeFromObjectiveC(_ source: NSValue, result: inout CGPoint?) { result = source.pointValue }
  public static func _conditionallyBridgeFromObjectiveC(_ source: NSValue, result: inout CGPoint?) -> Bool {
    result = source.pointValue
    return true
  }
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSValue?) -> CGPoint { return source?.pointValue ?? .zero }
}

extension CGSize: _ObjectiveCBridgeable {
  public func _bridgeToObjectiveC() -> NSValue { return NSValue(size: self) }
  public static func _forceBridgeFromObjectiveC(_ source: NSValue, result: inout CGSize?) { result = source.sizeValue }
  public static func _conditionallyBridgeFromObjectiveC(_ source: NSValue, result: inout CGSize?) -> Bool {
    result = source.sizeValue
    return true
  }
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSValue?) -> CGSize { return source?.sizeValue ?? .zero }
}

// ---------------------------------------------------------------------------- strings, data and files

extension NSData: DataProtocol {
  @nonobjc public var startIndex: Int { return 0 }
  @nonobjc public var endIndex: Int { return length }
  @nonobjc public var regions: [Data] { return [self as Data] }
  @nonobjc public subscript(position: Int) -> UInt8 {
    var byte: UInt8 = 0
    getBytes(&byte, range: NSRange(location: position, length: 1))
    return byte
  }
}

extension NSString {
  public required convenience init(stringLiteral value: StaticString) { self.init(string: "\(value)") }
}

extension FileHandle {
  public func readToEnd() throws -> Data? {
    let data = try __readDataToEndOfFile()
    return data.isEmpty ? nil : data
  }
  public func read(upToCount count: Int) throws -> Data? {
    let data = try __readDataUp(toLength: count)
    return data.isEmpty && count > 0 ? nil : data
  }
  public func write<T: DataProtocol>(contentsOf data: T) throws {
    for region in data.regions { try __write(Data(region)) }
  }
  public func offset() throws -> UInt64 {
    var n: UInt64 = 0
    try __getOffset(&n)
    return n
  }
  @discardableResult
  public func seekToEnd() throws -> UInt64 {
    var n: UInt64 = 0
    try __seek(toEndReturningOffset: &n)
    return n
  }
}

// ---------------------------------------------------------------------------- loading

/// The task to cancel when whoever waits for it is.
private final class Running: @unchecked Sendable {
  var task: URLSessionTask?
  func start(_ task: URLSessionTask, _ delegate: URLSessionTaskDelegate?) {
    self.task = task
    if let delegate = delegate { task.delegate = delegate }
    task.resume()
  }
}

extension URLSession {
  private func waited<T>(_ delegate: URLSessionTaskDelegate?, _ make: (@escaping (T?, URLResponse?, Error?) -> Void) -> URLSessionTask) async throws
    -> (T, URLResponse) {
    let running = Running()
    return try await withTaskCancellationHandler {
      try await withUnsafeThrowingContinuation { (done: UnsafeContinuation<(T, URLResponse), Error>) in
        running.start(make { value, response, error in
          if let value = value, let response = response, error == nil {
            done.resume(returning: (value, response))
          } else {
            done.resume(throwing: error ?? URLError(.unknown))
          }
        }, delegate)
      }
    } onCancel: {
      running.task?.cancel()
    }
  }
  public func data(for request: URLRequest, delegate: URLSessionTaskDelegate? = nil) async throws -> (Data, URLResponse) {
    return try await waited(delegate) { self.dataTask(with: request, completionHandler: $0) }
  }
  public func data(from url: URL, delegate: URLSessionTaskDelegate? = nil) async throws -> (Data, URLResponse) {
    return try await data(for: URLRequest(url: url), delegate: delegate)
  }
  public func upload(for request: URLRequest, from bodyData: Data, delegate: URLSessionTaskDelegate? = nil) async throws -> (Data, URLResponse) {
    return try await waited(delegate) { self.uploadTask(with: request, from: bodyData, completionHandler: $0) }
  }
  public func download(for request: URLRequest, delegate: URLSessionTaskDelegate? = nil) async throws -> (URL, URLResponse) {
    return try await waited(delegate) { done in
      self.downloadTask(with: request) { url, response, error in
        // the file is removed when this returns: keep it under a name of its own
        var kept: URL?
        if let url = url {
          let name = FileManager.default.temporaryDirectory.appendingPathComponent("CFNetworkDownload_\(UUID().uuidString).tmp")
          kept = (try? FileManager.default.moveItem(at: url, to: name)).map { name }
        }
        done(kept, response, error)
      }
    }
  }
  public func download(from url: URL, delegate: URLSessionTaskDelegate? = nil) async throws -> (URL, URLResponse) {
    return try await download(for: URLRequest(url: url), delegate: delegate)
  }
}

extension URLSessionWebSocketTask {
  public enum Message {
    case data(Data)
    case string(String)
    fileprivate var object: NSURLSessionWebSocketMessage {
      switch self {
      case .data(let d): return NSURLSessionWebSocketMessage(data: d)
      case .string(let s): return NSURLSessionWebSocketMessage(string: s)
      }
    }
    fileprivate init(_ object: NSURLSessionWebSocketMessage) {
      if let s = object.string { self = .string(s) } else { self = .data(object.data ?? Data()) }
    }
  }
  public func send(_ message: Message, completionHandler: @escaping (Error?) -> Void) {
    __send(message.object, completionHandler: completionHandler)
  }
  public func receive(completionHandler: @escaping (Result<Message, Error>) -> Void) {
    __receiveMessage { message, error in
      completionHandler(message.map { .success(Message($0)) } ?? .failure(error ?? URLError(.unknown)))
    }
  }
  public func send(_ message: Message) async throws {
    try await withUnsafeThrowingContinuation { (done: UnsafeContinuation<Void, Error>) in
      send(message) { error in if let error = error { done.resume(throwing: error) } else { done.resume() } }
    }
  }
  public func receive() async throws -> Message {
    return try await withUnsafeThrowingContinuation { (done: UnsafeContinuation<Message, Error>) in receive { done.resume(with: $0) } }
  }
}

// ---------------------------------------------------------------------------- measurements

public struct Measurement<UnitType: Unit>: ReferenceConvertible, Comparable, Equatable {
  public typealias ReferenceType = NSMeasurement
  public let unit: UnitType
  public var value: Double
  public init(value: Double, unit: UnitType) {
    self.value = value
    self.unit = unit
  }
  private var base: Double {
    guard let d = unit as? Dimension else { return value }
    return d.converter.baseUnitValue(fromValue: value)
  }
  public func hash(into hasher: inout Hasher) { hasher.combine(base) }
  public static func == <L, R>(lhs: Measurement<L>, rhs: Measurement<R>) -> Bool {
    return lhs.unit == rhs.unit ? lhs.value == rhs.value : lhs.unit is Dimension && rhs.unit is Dimension && lhs.base == rhs.base
  }
  public static func < <L, R>(lhs: Measurement<L>, rhs: Measurement<R>) -> Bool {
    return lhs.unit == rhs.unit ? lhs.value < rhs.value : lhs.base < rhs.base
  }
  public var description: String { return "\(value) \(unit.symbol)" }
  public var debugDescription: String { return description }
}

extension Measurement where UnitType: Dimension {
  public func converted(to otherUnit: UnitType) -> Measurement<UnitType> {
    if unit.isEqual(otherUnit) { return Measurement(value: value, unit: otherUnit) }
    return Measurement(value: otherUnit.converter.value(fromBaseUnitValue: unit.converter.baseUnitValue(fromValue: value)), unit: otherUnit)
  }
  public mutating func convert(to otherUnit: UnitType) { self = converted(to: otherUnit) }
  public static func + (lhs: Measurement, rhs: Measurement) -> Measurement {
    return Measurement(value: lhs.value + rhs.converted(to: lhs.unit).value, unit: lhs.unit)
  }
  public static func - (lhs: Measurement, rhs: Measurement) -> Measurement {
    return Measurement(value: lhs.value - rhs.converted(to: lhs.unit).value, unit: lhs.unit)
  }
}

extension Measurement {
  public static func * (lhs: Measurement, rhs: Double) -> Measurement { return Measurement(value: lhs.value * rhs, unit: lhs.unit) }
  public static func / (lhs: Measurement, rhs: Double) -> Measurement { return Measurement(value: lhs.value / rhs, unit: lhs.unit) }
}

extension Measurement: _ObjectiveCBridgeable {
  public func _bridgeToObjectiveC() -> NSMeasurement { return NSMeasurement(doubleValue: value, unit: unit) }
  public static func _forceBridgeFromObjectiveC(_ source: NSMeasurement, result: inout Measurement?) {
    result = Measurement(value: source.doubleValue, unit: source.unit as! UnitType)
  }
  public static func _conditionallyBridgeFromObjectiveC(_ source: NSMeasurement, result: inout Measurement?) -> Bool {
    guard let unit = source.unit as? UnitType else { return false }
    result = Measurement(value: source.doubleValue, unit: unit)
    return true
  }
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSMeasurement?) -> Measurement {
    return Measurement(value: source!.doubleValue, unit: source!.unit as! UnitType)
  }
}

// ---------------------------------------------------------------------------- coding with a configuration

public protocol EncodableWithConfiguration {
  associatedtype EncodingConfiguration
  func encode(to encoder: Encoder, configuration: EncodingConfiguration) throws
}
public protocol DecodableWithConfiguration {
  associatedtype DecodingConfiguration
  init(from decoder: Decoder, configuration: DecodingConfiguration) throws
}
public typealias CodableWithConfiguration = EncodableWithConfiguration & DecodableWithConfiguration
public protocol EncodingConfigurationProviding {
  associatedtype EncodingConfiguration
  static var encodingConfiguration: EncodingConfiguration { get }
}
public protocol DecodingConfigurationProviding {
  associatedtype DecodingConfiguration
  static var decodingConfiguration: DecodingConfiguration { get }
}

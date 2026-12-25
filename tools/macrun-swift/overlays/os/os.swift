// maclayer's Swift overlay of the os module: log objects, Logger and the unfair lock. What programs log is shown on request
// (MACLAYER_LOG, see maclayer/macrun/unified_log.py). Logger's messages go through os_log's C functions: programs have those parts inside.
@_exported import os
@_exported import Darwin

@_silgen_name("maclayer_os_log")
private func maclayer_os_log(_ subsystem: UnsafePointer<CChar>, _ category: UnsafePointer<CChar>) -> UnsafeRawPointer

@_silgen_name("maclayer_os_log_named")
private func maclayer_os_log_named(_ log: UnsafeRawPointer, _ subsystem: UnsafePointer<CChar>, _ category: UnsafePointer<CChar>)

@_silgen_name("os_log_type_enabled")
private func wanted(_ log: UnsafeRawPointer, _ type: UInt8) -> Bool

private func log(_ subsystem: String, _ category: String) -> OSLog {
  return Unmanaged<OSLog>.fromOpaque(maclayer_os_log(subsystem, category)).takeUnretainedValue()
}

extension OSLog {
  public static var `default`: OSLog { return log("", "") }
  public static var disabled: OSLog { return log("", "disabled") }
  public convenience init(subsystem: String, category: String) {
    self.init()
    maclayer_os_log_named(Unmanaged.passUnretained(self).toOpaque(), subsystem, category)
  }
  public struct Category {
    public let rawValue: String
    public init(rawValue: String) { self.rawValue = rawValue }
    public static let pointsOfInterest = Category(rawValue: "PointsOfInterest")
    public static let dynamicTracing = Category(rawValue: "DynamicTracing")
    public static let dynamicStackTracing = Category(rawValue: "DynamicStackTracing")
  }
  public convenience init(subsystem: String, category: Category) { self.init(subsystem: subsystem, category: category.rawValue) }
  public func isEnabled(type: OSLogType) -> Bool { return wanted(Unmanaged.passUnretained(self).toOpaque(), type.rawValue) }
  public var signpostsEnabled: Bool { return false }
}

extension OSLogType {
  public static var `default`: OSLogType { return OSLogType(0) }
  public static var info: OSLogType { return OSLogType(1) }
  public static var debug: OSLogType { return OSLogType(2) }
  public static var error: OSLogType { return OSLogType(16) }
  public static var fault: OSLogType { return OSLogType(17) }
}

public func os_log(_ message: StaticString, dso: UnsafeRawPointer? = #dsohandle, log: OSLog = .default, type: OSLogType = .default,
                   _ args: CVarArg...) { say(message, log, type, args) }
public func os_log(_ type: OSLogType, dso: UnsafeRawPointer = #dsohandle, log: OSLog = .default, _ message: StaticString,
                   _ args: CVarArg...) { say(message, log, type, args) }

@_silgen_name("maclayer_os_logv")
private func maclayer_os_logv(_ log: UnsafeRawPointer, _ type: UInt8, _ format: UnsafePointer<UInt8>, _ arguments: CVaListPointer)

private func say(_ message: StaticString, _ log: OSLog, _ type: OSLogType, _ args: [CVarArg]) {
  guard log.isEnabled(type: type) else { return }
  withVaList(args) { maclayer_os_logv(Unmanaged.passUnretained(log).toOpaque(), type.rawValue, message.utf8Start, $0) }
}

public struct Logger: @unchecked Sendable {
  public let logObject: OSLog
  public init(subsystem: String, category: String) { logObject = log(subsystem, category) }
  public init(_ logObj: OSLog) { logObject = logObj }
  public init() { logObject = .default }
}

@frozen
public struct OSAllocatedUnfairLock<State>: @unchecked Sendable {
  @usableFromInline
  internal let __lock: ManagedBuffer<State, os_unfair_lock>
  public init(uncheckedState initialState: State) {
    __lock = ManagedBuffer<State, os_unfair_lock>.create(minimumCapacity: 1) { buffer in
      buffer.withUnsafeMutablePointerToElements { $0.initialize(to: os_unfair_lock()) }
      return initialState
    }
  }
  public func withLockUnchecked<R>(_ body: (inout State) throws -> R) rethrows -> R {
    return try __lock.withUnsafeMutablePointers { header, lock in
      os_unfair_lock_lock(lock)
      defer { os_unfair_lock_unlock(lock) }
      return try body(&header.pointee)
    }
  }
  public func withLock<R: Sendable>(_ body: @Sendable (inout State) throws -> R) rethrows -> R { return try withLockUnchecked(body) }
}
extension OSAllocatedUnfairLock where State == () {
  public init() { self.init(uncheckedState: ()) }
  public func lock() { __lock.withUnsafeMutablePointerToElements { os_unfair_lock_lock($0) } }
  public func unlock() { __lock.withUnsafeMutablePointerToElements { os_unfair_lock_unlock($0) } }
  public func lockIfAvailable() -> Bool { return __lock.withUnsafeMutablePointerToElements { os_unfair_lock_trylock($0) } }
}
extension OSAllocatedUnfairLock where State: Sendable {
  public init(initialState: State) { self.init(uncheckedState: initialState) }
}

// MARK: - Signposts: marks for the profiler, which there is none of

extension OSSignpostType {
  public static var event: OSSignpostType { return OSSignpostType(0) }
  public static var begin: OSSignpostType { return OSSignpostType(1) }
  public static var end: OSSignpostType { return OSSignpostType(2) }
}

public struct OSSignpostID: Sendable, Comparable {
  public let rawValue: UInt64
  public init(_ value: UInt64) { rawValue = value }
  private static let lock = OSAllocatedUnfairLock(initialState: UInt64(1))
  public init(log: OSLog) { rawValue = OSSignpostID.lock.withLock { $0 += 1; return $0 } }
  public init(log: OSLog, object: AnyObject) { rawValue = UInt64(UInt(bitPattern: ObjectIdentifier(object))) }
  public static let exclusive = OSSignpostID(0xEEEE_B0B5_B2B2_EEEE)
  public static let invalid = OSSignpostID(~0)
  public static let null = OSSignpostID(0)
  public static func < (a: OSSignpostID, b: OSSignpostID) -> Bool { return a.rawValue < b.rawValue }
}

public final class OSSignpostIntervalState: Codable, @unchecked Sendable {
  public let signpostID: OSSignpostID
  fileprivate let isOpen: OSAllocatedUnfairLock<Bool>
  public init(id: OSSignpostID, isOpen: Bool) {
    signpostID = id
    self.isOpen = OSAllocatedUnfairLock(initialState: isOpen)
  }
  public static func beginState(id: OSSignpostID) -> OSSignpostIntervalState { return OSSignpostIntervalState(id: id, isOpen: true) }

  private enum CodingKeys: CodingKey { case id, isOpen }
  public convenience init(from decoder: Decoder) throws {
    let from = try decoder.container(keyedBy: CodingKeys.self)
    self.init(id: OSSignpostID(try from.decode(UInt64.self, forKey: .id)), isOpen: try from.decode(Bool.self, forKey: .isOpen))
  }
  public func encode(to encoder: Encoder) throws {
    var to = encoder.container(keyedBy: CodingKeys.self)
    try to.encode(signpostID.rawValue, forKey: .id)
    try to.encode(isOpen.withLock { $0 }, forKey: .isOpen)
  }
}

public enum OSSignpostError: Error { case none, doubleEnd }

/// An interval ends once.
public func checkForErrorAndConsumeState(state: OSSignpostIntervalState) -> OSSignpostError {
  return state.isOpen.withLock { open in
    defer { open = false }
    return open ? .none : .doubleEnd
  }
}

public struct OSSignposter: @unchecked Sendable {
  public let logHandle: OSLog
  public init(logHandle: OSLog) { self.logHandle = logHandle }
  public init(logger: Logger) { logHandle = logger.logObject }
  public init(subsystem: String, category: String) { logHandle = log(subsystem, category) }
  public init(subsystem: String, category: OSLog.Category) { logHandle = log(subsystem, category.rawValue) }
  public init() { logHandle = .default }
  public static let disabled = OSSignposter(logHandle: .disabled)
  public var isEnabled: Bool { return false }
  public func makeSignpostID() -> OSSignpostID { return OSSignpostID(log: logHandle) }
  public func makeSignpostID(from object: AnyObject) -> OSSignpostID { return OSSignpostID(log: logHandle, object: object) }
  public func beginInterval(_ name: StaticString, id: OSSignpostID = .exclusive) -> OSSignpostIntervalState { return .beginState(id: id) }
  public func endInterval(_ name: StaticString, _ state: OSSignpostIntervalState) { _ = checkForErrorAndConsumeState(state: state) }
  public func emitEvent(_ name: StaticString, id: OSSignpostID = .exclusive) {}
}

public func os_signpost(_ type: OSSignpostType, dso: UnsafeRawPointer = #dsohandle, log: OSLog, name: StaticString,
                        signpostID: OSSignpostID = .exclusive) {}
public func os_signpost(_ type: OSSignpostType, dso: UnsafeRawPointer = #dsohandle, log: OSLog, name: StaticString,
                        signpostID: OSSignpostID = .exclusive, _ format: StaticString, _ arguments: CVarArg...) {}

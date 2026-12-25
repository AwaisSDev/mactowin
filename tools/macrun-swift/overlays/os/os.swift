// mactowin's Swift overlay of the os module: log objects, Logger and the unfair lock. What programs log ends here: macOS
// puts it into its log store, which nothing reads. (The messages themselves go through os_log's C functions.)
@_exported import os
@_exported import Darwin

@_silgen_name("mactowin_os_log")
private func mactowin_os_log(_ subsystem: UnsafePointer<CChar>, _ category: UnsafePointer<CChar>) -> UnsafeRawPointer

private func log(_ subsystem: String, _ category: String) -> OSLog {
  return Unmanaged<OSLog>.fromOpaque(mactowin_os_log(subsystem, category)).takeUnretainedValue()
}

extension OSLog {
  public static var `default`: OSLog { return log("", "") }
  public static var disabled: OSLog { return log("", "disabled") }
  public convenience init(subsystem: String, category: String) {
    self.init(name: log(subsystem, category))
  }
  /// The same names give the same object.
  private convenience init(name: OSLog) { self.init() }
  public struct Category {
    public let rawValue: String
    public init(rawValue: String) { self.rawValue = rawValue }
    public static let pointsOfInterest = Category(rawValue: "PointsOfInterest")
    public static let dynamicTracing = Category(rawValue: "DynamicTracing")
    public static let dynamicStackTracing = Category(rawValue: "DynamicStackTracing")
  }
  public convenience init(subsystem: String, category: Category) { self.init(subsystem: subsystem, category: category.rawValue) }
  public func isEnabled(type: OSLogType) -> Bool { return false }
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
                   _ args: CVarArg...) {}
public func os_log(_ type: OSLogType, dso: UnsafeRawPointer = #dsohandle, log: OSLog = .default, _ message: StaticString,
                   _ args: CVarArg...) {}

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

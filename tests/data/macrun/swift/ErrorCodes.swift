// Compiled programs have the size of these types in them, and expect them in registers: @objc enumerations are plain 32-bit numbers.
import Darwin
import Foundation
import Network

func show<T>(_ name: String, _: T.Type) { print(name, MemoryLayout<T>.size, MemoryLayout<T?>.size) }
show("POSIXErrorCode", POSIXErrorCode.self)
show("MachErrorCode", MachErrorCode.self)
print(unsafeBitCast(POSIXErrorCode.EPIPE, to: Int32.self), unsafeBitCast(POSIXErrorCode.EWOULDBLOCK, to: Int32.self))
print(write(-1, "x", 1), POSIXErrorCode(rawValue: errno).map { "\($0.rawValue)" } ?? "none", POSIXErrorCode(rawValue: 4000) == nil)
let error = POSIXError(.ENOSPC)
print(error.code == .ENOSPC, (error as NSError).code, (error as NSError).domain)
if case .posix(let code) = NWError.posix(.ECONNREFUSED) { print("refused", code.rawValue) }

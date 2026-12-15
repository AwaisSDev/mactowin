// mactowin compatibility runtime: Apple's unified logging (`import os` / `import OSLog`).
// Messages go to stderr with a level prefix, which shows up in the console or a log file.
// SPDX-License-Identifier: MIT
import Foundation

public struct Logger: Sendable {
    public let subsystem: String
    public let category: String

    public init(subsystem: String, category: String) {
        self.subsystem = subsystem
        self.category = category
    }
    public init() { self.init(subsystem: "app", category: "default") }

    func write(_ level: String, _ message: String) {
        MacToWinLog.write("[\(level)] \(subsystem)/\(category): \(message)\n")
    }

    public func debug(_ message: String) { write("debug", message) }
    public func info(_ message: String) { write("info", message) }
    public func notice(_ message: String) { write("notice", message) }
    public func log(_ message: String) { write("log", message) }
    public func log(level: OSLogType, _ message: String) { write("log", message) }
    public func warning(_ message: String) { write("warning", message) }
    public func error(_ message: String) { write("error", message) }
    public func critical(_ message: String) { write("critical", message) }
    public func fault(_ message: String) { write("fault", message) }
    public func trace(_ message: String) { write("trace", message) }
}

public struct OSLogType: Sendable {
    public static let `default` = Self(), info = Self(), debug = Self(), error = Self(), fault = Self()
}

public struct OSLog: Sendable {
    public static let `default` = OSLog(subsystem: "app", category: "default")
    public let subsystem: String
    public let category: String
    public init(subsystem: String, category: String) {
        self.subsystem = subsystem
        self.category = category
    }
}

public func os_log(_ message: String, log: OSLog = .default, type: OSLogType = .default, _ args: CVarArg...) {
    MacToWinLog.write("[log] \(String(format: message, arguments: args))\n")
}

public func os_log(_ type: OSLogType, log: OSLog = .default, _ message: String, _ args: CVarArg...) {
    MacToWinLog.write("[log] \(String(format: message, arguments: args))\n")
}

/// Writes log lines to stderr without ever crashing: GUI apps on Windows often have no
/// valid stderr handle, and FileHandle.write(_:) traps on failure.
enum MacToWinLog {
    static func write(_ line: String) {
        try? FileHandle.standardError.write(contentsOf: Data(line.utf8))
    }
}

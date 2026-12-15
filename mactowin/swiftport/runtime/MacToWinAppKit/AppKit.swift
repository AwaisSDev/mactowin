// mactowin compatibility runtime: the commonly used parts of AppKit, implemented with
// Windows APIs (clipboard, shell open, beep, quit). Window/view classes are not provided.
// SPDX-License-Identifier: MIT
@_exported import MacToWinSwiftUI
import Foundation
import MacToWinSupport

public final class NSPasteboard: @unchecked Sendable {
    public struct PasteboardType: Hashable, Sendable {
        public let rawValue: String
        public init(_ raw: String) { rawValue = raw }
        public init(rawValue: String) { self.rawValue = rawValue }
        public static let string = Self("public.utf8-plain-text")
        public static let URL = Self("public.url")
        public static let fileURL = Self("public.file-url")
        public static let html = Self("public.html")
        public static let png = Self("public.png")
    }
    public static let general = NSPasteboard()

    @discardableResult public func clearContents() -> Int {
        MacToWinPlatform.clearClipboard()
        return 0
    }
    @discardableResult public func setString(_ string: String, forType type: PasteboardType) -> Bool {
        MacToWinPlatform.setClipboard(string)
        return true
    }
    public func string(forType type: PasteboardType) -> String? { MacToWinPlatform.clipboard() }
    @discardableResult public func declareTypes(_ types: [PasteboardType], owner: Any?) -> Int { 0 }
}

public final class NSWorkspace: @unchecked Sendable {
    public static let shared = NSWorkspace()
    @discardableResult public func open(_ url: URL) -> Bool { MacToWinPlatform.open(url) }
    public func activateFileViewerSelecting(_ urls: [URL]) {
        if let first = urls.first { MacToWinPlatform.open(first.deletingLastPathComponent()) }
    }
    public func selectFile(_ path: String?, inFileViewerRootedAtPath root: String) -> Bool {
        MacToWinPlatform.open(URL(fileURLWithPath: path ?? root).deletingLastPathComponent())
    }
}

public final class NSApplication: @unchecked Sendable {
    public static let shared = NSApplication()
    public func terminate(_ sender: Any?) { MacToWinPlatform.terminate() }
    public func activate(ignoringOtherApps: Bool = true) {}
    public func activate() {}
    public func hide(_ sender: Any?) {}
    public var isActive: Bool { true }
    public func orderFrontStandardAboutPanel(_ sender: Any? = nil) {}
}

public let NSApp = NSApplication.shared

public enum NSSound {
    public static func beep() { MacToWinPlatform.beep() }
}

public func NSSound_beep() { MacToWinPlatform.beep() }

public typealias NSColor = Color

// AppKit types commonly used next to SwiftUI. On macOS, `import SwiftUI` also exposes
// AppKit, so these live in the SwiftUI module and are re-exported by the AppKit module.
// SPDX-License-Identifier: MIT
import SwiftCrossUI
import Foundation
import MacLayerSupport
#if os(Windows)
import WinSDK
#endif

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
        MacLayerPlatform.clearClipboard()
        return 0
    }
    @discardableResult public func setString(_ string: String, forType type: PasteboardType) -> Bool {
        MacLayerPlatform.setClipboard(string)
        return true
    }
    public func string(forType type: PasteboardType) -> String? { MacLayerPlatform.clipboard() }
    @discardableResult public func declareTypes(_ types: [PasteboardType], owner: Any?) -> Int { 0 }
}

public final class NSWorkspace: @unchecked Sendable {
    public static let shared = NSWorkspace()
    @discardableResult public func open(_ url: URL) -> Bool { MacLayerPlatform.open(url) }
    public func activateFileViewerSelecting(_ urls: [URL]) {
        if let first = urls.first { MacLayerPlatform.open(first.deletingLastPathComponent()) }
    }
    public func selectFile(_ path: String?, inFileViewerRootedAtPath root: String) -> Bool {
        MacLayerPlatform.open(URL(fileURLWithPath: path ?? root).deletingLastPathComponent())
    }
}

public final class NSApplication: @unchecked Sendable {
    public static let shared = NSApplication()
    public func terminate(_ sender: Any?) { MacLayerPlatform.terminate() }
    public func activate(ignoringOtherApps: Bool = true) {}
    public func activate() {}
    public func hide(_ sender: Any?) {}
    public var isActive: Bool { true }
    public func orderFrontStandardAboutPanel(_ sender: Any? = nil) {}
}

public let NSApp = NSApplication.shared

public enum NSSound {
    public static func beep() { MacLayerPlatform.beep() }
}

public func NSSound_beep() { MacLayerPlatform.beep() }


extension NSApplication {
    public struct ModalResponse: Hashable, Sendable {
        public let rawValue: Int
        public init(rawValue: Int) { self.rawValue = rawValue }
        public static let OK = Self(rawValue: 1), cancel = Self(rawValue: 0), stop = Self(rawValue: -1000),
            alertFirstButtonReturn = Self(rawValue: 1000), alertSecondButtonReturn = Self(rawValue: 1001),
            alertThirdButtonReturn = Self(rawValue: 1002)
    }
    public struct AboutPanelOptionKey: Hashable, Sendable {
        public let rawValue: String
        public init(rawValue: String) { self.rawValue = rawValue }
        public static let applicationIcon = Self(rawValue: "ApplicationIcon"),
            applicationName = Self(rawValue: "ApplicationName"), version = Self(rawValue: "Version"),
            applicationVersion = Self(rawValue: "ApplicationVersion"), credits = Self(rawValue: "Credits")
    }
    public func orderFrontStandardAboutPanel(options: [AboutPanelOptionKey: Any]) {}
    public func orderFrontStandardAboutPanel(_ options: [AboutPanelOptionKey: Any]) {}
}

/// NSAlert shown as a native Windows message box.
open class NSAlert: @unchecked Sendable {
    public enum Style: Sendable { case warning, informational, critical }
    public var messageText = ""
    public var informativeText = ""
    public var alertStyle: Style = .warning
    public var showsSuppressionButton = false
    public private(set) var buttonTitles: [String] = []
    public init() {}
    @discardableResult public func addButton(withTitle title: String) -> Any? {
        buttonTitles.append(title)
        return nil
    }
    @discardableResult
    public func runModal() -> NSApplication.ModalResponse {
        #if os(Windows)
        let type: Int32 = buttonTitles.count >= 2 ? MB_OKCANCEL : MB_OK
        let icon: Int32 = alertStyle == .critical ? MB_ICONERROR : (alertStyle == .warning ? MB_ICONWARNING : MB_ICONINFORMATION)
        let text = informativeText.isEmpty ? messageText : "\(messageText)\n\n\(informativeText)"
        let result = text.withCString(encodedAs: UTF16.self) { t in
            messageText.withCString(encodedAs: UTF16.self) { c in
                MessageBoxW(nil, t, c, UINT(type | icon))
            }
        }
        return result == IDOK ? .alertFirstButtonReturn : .alertSecondButtonReturn
        #else
        try? FileHandle.standardError.write(contentsOf: Data("[alert] \(messageText): \(informativeText)\n".utf8))
        return .alertFirstButtonReturn
        #endif
    }
}

/// NSColor maps onto SwiftUI's Color; the semantic system colors get sensible Windows values.
public typealias NSColor = Color

extension Color {
    public init(nsColor: Color) { self = nsColor }
    public static var windowBackgroundColor: Color { Color(red: 0.95, green: 0.95, blue: 0.95) }
    public static var controlBackgroundColor: Color { .white }
    public static var textBackgroundColor: Color { .white }
    public static var underPageBackgroundColor: Color { Color(red: 0.9, green: 0.9, blue: 0.9) }
    public static var textColor: Color { .black }
    public static var labelColor: Color { .black }
    public static var secondaryLabelColor: Color { .gray }
    public static var tertiaryLabelColor: Color { .gray }
    public static var placeholderTextColor: Color { .gray }
    public static var separatorColor: Color { Color(red: 0.85, green: 0.85, blue: 0.85) }
    public static var gridColor: Color { Color(red: 0.85, green: 0.85, blue: 0.85) }
    public static var controlAccentColor: Color { .blue }
    public static var selectedContentBackgroundColor: Color { .blue }
    public static var controlColor: Color { .white }
    public static var systemBlue: Color { .blue }
    public static var systemRed: Color { .red }
    public static var systemGreen: Color { .green }
    public static var systemOrange: Color { .orange }
    public static var systemYellow: Color { .yellow }
    public static var systemPurple: Color { .purple }
    public static var systemGray: Color { .gray }
}

extension Color {
    public init(_ nsColor: NSColor, opacity: Double = 1) { self = nsColor }
}

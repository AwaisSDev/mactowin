// maclayer compatibility runtime - platform services used by the Apple API shims.
// SPDX-License-Identifier: MIT
import Foundation

#if os(Windows)
import WinSDK
#endif

public enum MacLayerPlatform {
    /// Opens a URL with the system's default handler (browser, mail client, Explorer...).
    @discardableResult
    public static func open(_ url: URL) -> Bool {
        #if os(Windows)
        let target = url.isFileURL ? url.path : url.absoluteString
        let result = target.withCString(encodedAs: UTF16.self) { wide in
            "open".withCString(encodedAs: UTF16.self) { verb in
                ShellExecuteW(nil, verb, wide, nil, nil, Int32(SW_SHOWNORMAL))
            }
        }
        return Int(bitPattern: result) > 32
        #elseif os(macOS)
        return run("/usr/bin/open", [url.absoluteString])
        #else
        return run("/usr/bin/env", ["xdg-open", url.absoluteString])
        #endif
    }

    private nonisolated(unsafe) static var fallbackClipboard: String?

    public static func setClipboard(_ string: String) {
        #if os(Windows)
        guard OpenClipboard(nil) else { fallbackClipboard = string; return }
        defer { CloseClipboard() }
        EmptyClipboard()
        let utf16 = Array(string.utf16) + [0]
        let bytes = utf16.count * MemoryLayout<UInt16>.size
        guard let handle = GlobalAlloc(UINT(GMEM_MOVEABLE), SIZE_T(bytes)) else { return }
        if let ptr = GlobalLock(handle) {
            utf16.withUnsafeBytes { buffer in
                ptr.copyMemory(from: buffer.baseAddress!, byteCount: bytes)
            }
            GlobalUnlock(handle)
            SetClipboardData(UINT(CF_UNICODETEXT), handle)
        }
        #else
        fallbackClipboard = string
        for (tool, args) in [("wl-copy", [String]()), ("xclip", ["-selection", "clipboard"]), ("pbcopy", [])] {
            if pipe(string, into: tool, args) { return }
        }
        #endif
    }

    public static func clipboard() -> String? {
        #if os(Windows)
        guard IsClipboardFormatAvailable(UINT(CF_UNICODETEXT)), OpenClipboard(nil) else { return fallbackClipboard }
        defer { CloseClipboard() }
        guard let handle = GetClipboardData(UINT(CF_UNICODETEXT)), let ptr = GlobalLock(handle) else {
            return fallbackClipboard
        }
        defer { GlobalUnlock(handle) }
        return String(decodingCString: ptr.assumingMemoryBound(to: UInt16.self), as: UTF16.self)
        #else
        return fallbackClipboard
        #endif
    }

    public static func clearClipboard() {
        #if os(Windows)
        if OpenClipboard(nil) {
            EmptyClipboard()
            CloseClipboard()
        }
        #endif
        fallbackClipboard = nil
    }

    public static func beep() {
        #if os(Windows)
        MessageBeep(UINT(MB_OK))
        #else
        print("\u{7}", terminator: "")
        #endif
    }

    public static func terminate(_ code: Int32 = 0) -> Never {
        exit(code)
    }

    /// The per-user application data folder (%APPDATA% on Windows).
    public static var applicationSupportDirectory: URL {
        #if os(Windows)
        if let appData = ProcessInfo.processInfo.environment["APPDATA"] {
            return URL(fileURLWithPath: appData, isDirectory: true)
        }
        #endif
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".local/share", isDirectory: true)
    }

    #if !os(Windows)
    @discardableResult
    static func run(_ exe: String, _ args: [String]) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: exe)
        p.arguments = args
        do { try p.run() } catch { return false }
        return true
    }

    static func pipe(_ text: String, into tool: String, _ args: [String]) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        p.arguments = [tool] + args
        let input = Pipe()
        p.standardInput = input
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch { return false }
        input.fileHandleForWriting.write(Data(text.utf8))
        try? input.fileHandleForWriting.close()
        p.waitUntilExit()
        return p.terminationStatus == 0
    }
    #endif
}

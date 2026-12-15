// Sound playback and desktop notifications for the AVFoundation / UserNotifications shims.
// SPDX-License-Identifier: MIT
import Foundation

#if os(Windows)
import WinSDK
#endif

public final class MacToWinSound: @unchecked Sendable {
    let url: URL
    let alias: String
    nonisolated(unsafe) static var counter = 0

    public init(url: URL) {
        self.url = url
        MacToWinSound.counter += 1
        alias = "mactowin\(MacToWinSound.counter)"
    }

    @discardableResult
    public func play(volume: Float = 1, loop: Bool = false) -> Bool {
        #if os(Windows)
        _ = mci("close \(alias)")
        guard mci("open \"\(url.path)\" type mpegvideo alias \(alias)") == 0 else { return false }
        _ = mci("setaudio \(alias) volume to \(Int(max(0, min(1, volume)) * 1000))")
        return mci("play \(alias)\(loop ? " repeat" : "")") == 0
        #else
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        p.arguments = ["paplay", url.path]
        p.standardError = FileHandle.nullDevice
        do { try p.run(); process = p; return true } catch { return false }
        #endif
    }

    public func stop() {
        #if os(Windows)
        _ = mci("stop \(alias)")
        _ = mci("close \(alias)")
        #else
        process?.terminate()
        #endif
    }

    public func pause() {
        #if os(Windows)
        _ = mci("pause \(alias)")
        #endif
    }

    #if os(Windows)
    private func mci(_ command: String) -> UInt32 {
        command.withCString(encodedAs: UTF16.self) { mciSendStringW($0, nil, 0, nil) }
    }
    #else
    private var process: Process?
    #endif

    deinit { stop() }
}

public enum MacToWinNotifications {
    /// Shows a desktop notification (a toast on Windows 10/11).
    public static func show(title: String, body: String) {
        #if os(Windows)
        WindowsTray.shared.balloon(title: title, body: body)
        #else
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        p.arguments = ["notify-send", title, body]
        p.standardError = FileHandle.nullDevice
        try? p.run()
        #endif
    }
}

#if os(Windows)
/// A hidden message-only window owning a notification-area icon used for balloon/toast notifications.
final class WindowsTray: @unchecked Sendable {
    static let shared = WindowsTray()
    private var hwnd: HWND?
    private var added = false

    private init() {
        let className = "MacToWinTrayWindow"
        className.withCString(encodedAs: UTF16.self) { name in
            var wc = WNDCLASSW()
            wc.lpfnWndProc = { hwnd, msg, wParam, lParam in DefWindowProcW(hwnd, msg, wParam, lParam) }
            wc.hInstance = GetModuleHandleW(nil)
            wc.lpszClassName = name
            RegisterClassW(&wc)
            // HWND_MESSAGE ((HWND)-3): a message-only window, never shown.
            hwnd = CreateWindowExW(0, name, name, 0, 0, 0, 0, 0,
                                   HWND(bitPattern: -3), nil, GetModuleHandleW(nil), nil)
        }
    }

    func balloon(title: String, body: String) {
        guard let hwnd else { MessageBeep(UINT(MB_ICONINFORMATION)); return }
        var data = NOTIFYICONDATAW()
        data.cbSize = DWORD(MemoryLayout<NOTIFYICONDATAW>.size)
        data.hWnd = hwnd
        data.uID = 1
        data.uFlags = UINT(NIF_ICON | NIF_TIP | NIF_INFO)
        data.hIcon = LoadIconW(nil, UnsafePointer<WCHAR>(bitPattern: 32516))  // IDI_INFORMATION
        data.dwInfoFlags = DWORD(NIIF_INFO)
        Self.copy(title, into: &data.szInfoTitle)
        Self.copy(body, into: &data.szInfo)
        Self.copy(title, into: &data.szTip)
        Shell_NotifyIconW(DWORD(added ? NIM_MODIFY : NIM_ADD), &data)
        added = true
    }

    private static func copy<T>(_ string: String, into field: inout T) {
        withUnsafeMutableBytes(of: &field) { raw in
            let buffer = raw.bindMemory(to: UInt16.self)
            let units = Array(string.utf16.prefix(buffer.count - 1))
            for (i, u) in units.enumerated() { buffer[i] = u }
            buffer[units.count] = 0
        }
    }
}
#endif

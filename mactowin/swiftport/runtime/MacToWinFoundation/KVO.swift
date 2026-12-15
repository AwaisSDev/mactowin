// mactowin compatibility runtime: Foundation APIs that only exist on Apple platforms.
// Key-value observing (Objective-C runtime) is emulated by polling the key path.
// SPDX-License-Identifier: MIT
@_exported import Foundation

public struct NSKeyValueObservingOptions: OptionSet, Sendable {
    public let rawValue: UInt
    public init(rawValue: UInt) { self.rawValue = rawValue }
    public static let new = Self(rawValue: 1), old = Self(rawValue: 2), initial = Self(rawValue: 4),
        prior = Self(rawValue: 8)
}

public struct NSKeyValueObservedChange<Value> {
    public let newValue: Value?
    public let oldValue: Value?
    public let isPrior = false
}

public final class NSKeyValueObservation: @unchecked Sendable {
    private var timer: DispatchSourceTimer?
    init(timer: DispatchSourceTimer) { self.timer = timer }
    public func invalidate() {
        timer?.cancel()
        timer = nil
    }
    deinit { invalidate() }
}

public protocol MacToWinKeyValueObservable: AnyObject {}
extension NSObject: MacToWinKeyValueObservable {}

extension MacToWinKeyValueObservable {
    /// Calls `changeHandler` whenever the value at `keyPath` changes (checked every 100 ms).
    public func observe<Value>(_ keyPath: KeyPath<Self, Value>, options: NSKeyValueObservingOptions = [],
                               changeHandler: @escaping (Self, NSKeyValueObservedChange<Value>) -> Void)
        -> NSKeyValueObservation {
        var last = self[keyPath: keyPath]
        if options.contains(.initial) {
            changeHandler(self, NSKeyValueObservedChange(newValue: last, oldValue: nil))
        }
        let timer = DispatchSource.makeTimerSource(queue: .main)
        timer.schedule(deadline: .now() + 0.1, repeating: 0.1)
        timer.setEventHandler { [weak self] in
            guard let self else { return }
            let now = self[keyPath: keyPath]
            if "\(now)" != "\(last)" {
                let change = NSKeyValueObservedChange(newValue: now, oldValue: last)
                last = now
                changeHandler(self, change)
            }
        }
        timer.resume()
        return NSKeyValueObservation(timer: timer)
    }
}

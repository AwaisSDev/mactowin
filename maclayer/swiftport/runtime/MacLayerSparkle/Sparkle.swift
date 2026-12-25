// maclayer compatibility runtime: Sparkle (macOS-only auto-updater) stand-in.
// Update checks are no-ops on Windows; ship updates with a Windows installer instead.
// SPDX-License-Identifier: MIT
import Foundation

public final class SPUUpdater: @unchecked Sendable {
    public var automaticallyChecksForUpdates = false
    public var automaticallyDownloadsUpdates = false
    public var canCheckForUpdates: Bool { false }
    public var feedURL: URL?
    public var updateCheckInterval: TimeInterval = 86_400
    public func checkForUpdates() {}
    public func checkForUpdatesInBackground() {}
    public func setFeedURL(_ url: URL?) { feedURL = url }
    public func resetUpdateCycle() {}
}

public final class SPUStandardUpdaterController: @unchecked Sendable {
    public let updater = SPUUpdater()
    public init(startingUpdater: Bool = true, updaterDelegate: Any? = nil, userDriverDelegate: Any? = nil) {}
    public func checkForUpdates(_ sender: Any?) {}
    public func startUpdater() {}
}

public protocol SPUUpdaterDelegate: AnyObject {}
public protocol SPUStandardUserDriverDelegate: AnyObject {}
public typealias SUUpdater = SPUUpdater

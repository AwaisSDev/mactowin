// maclayer compatibility runtime: local notifications (Windows notification area / toast).
// SPDX-License-Identifier: MIT
@_exported import Foundation
import MacLayerSupport

public struct UNAuthorizationOptions: OptionSet, Sendable {
    public let rawValue: Int
    public init(rawValue: Int) { self.rawValue = rawValue }
    public static let badge = Self(rawValue: 1), sound = Self(rawValue: 2), alert = Self(rawValue: 4),
        provisional = Self(rawValue: 8), criticalAlert = Self(rawValue: 16)
}

public enum UNAuthorizationStatus: Int, Sendable { case notDetermined, denied, authorized, provisional, ephemeral }

public final class UNNotificationSettings: @unchecked Sendable {
    public let authorizationStatus: UNAuthorizationStatus = .authorized
}

public struct UNNotificationSound: Sendable {
    public static let `default` = UNNotificationSound()
    public static func named(_ name: String) -> UNNotificationSound { UNNotificationSound() }
}

open class UNNotificationContent: @unchecked Sendable {
    public internal(set) var title = ""
    public internal(set) var subtitle = ""
    public internal(set) var body = ""
    public internal(set) var userInfo: [AnyHashable: Any] = [:]
    public init() {}
}

open class UNMutableNotificationContent: UNNotificationContent, @unchecked Sendable {
    public override var title: String { get { super.title } set { super.title = newValue } }
    public override var subtitle: String { get { super.subtitle } set { super.subtitle = newValue } }
    public override var body: String { get { super.body } set { super.body = newValue } }
    public override var userInfo: [AnyHashable: Any] { get { super.userInfo } set { super.userInfo = newValue } }
    public var sound: UNNotificationSound?
    public var badge: NSNumber?
    public var categoryIdentifier = ""
    public var threadIdentifier = ""
    public override init() { super.init() }
}

open class UNNotificationTrigger: @unchecked Sendable {
    public let repeats: Bool
    var delay: TimeInterval { 0 }
    init(repeats: Bool) { self.repeats = repeats }
}

public final class UNTimeIntervalNotificationTrigger: UNNotificationTrigger, @unchecked Sendable {
    public let timeInterval: TimeInterval
    public init(timeInterval: TimeInterval, repeats: Bool) {
        self.timeInterval = timeInterval
        super.init(repeats: repeats)
    }
    override var delay: TimeInterval { timeInterval }
}

public final class UNCalendarNotificationTrigger: UNNotificationTrigger, @unchecked Sendable {
    public let dateComponents: DateComponents
    public init(dateMatching dateComponents: DateComponents, repeats: Bool) {
        self.dateComponents = dateComponents
        super.init(repeats: repeats)
    }
    override var delay: TimeInterval {
        guard let next = Calendar.current.nextDate(after: Date(), matching: dateComponents,
                                                   matchingPolicy: .nextTime) else { return 0 }
        return max(0, next.timeIntervalSinceNow)
    }
}

public final class UNNotificationRequest: @unchecked Sendable {
    public let identifier: String
    public let content: UNNotificationContent
    public let trigger: UNNotificationTrigger?
    public init(identifier: String, content: UNNotificationContent, trigger: UNNotificationTrigger?) {
        self.identifier = identifier
        self.content = content
        self.trigger = trigger
    }
}

public protocol UNUserNotificationCenterDelegate: AnyObject {}

public final class UNUserNotificationCenter: @unchecked Sendable {
    private static let shared = UNUserNotificationCenter()
    public static func current() -> UNUserNotificationCenter { shared }
    public weak var delegate: UNUserNotificationCenterDelegate?
    private var cancelled = Set<String>()
    private let lock = NSLock()

    public func requestAuthorization(options: UNAuthorizationOptions = [],
                                     completionHandler: @escaping @Sendable (Bool, Error?) -> Void) {
        completionHandler(true, nil)
    }
    public func requestAuthorization(options: UNAuthorizationOptions = []) async throws -> Bool { true }

    public func getNotificationSettings(completionHandler: @escaping @Sendable (UNNotificationSettings) -> Void) {
        completionHandler(UNNotificationSettings())
    }
    public func notificationSettings() async -> UNNotificationSettings { UNNotificationSettings() }

    public func add(_ request: UNNotificationRequest, withCompletionHandler completion: (@Sendable (Error?) -> Void)? = nil) {
        lock.lock(); cancelled.remove(request.identifier); lock.unlock()
        schedule(request)
        completion?(nil)
    }
    public func add(_ request: UNNotificationRequest) async throws { add(request, withCompletionHandler: nil) }

    private func schedule(_ request: UNNotificationRequest) {
        let delay = request.trigger?.delay ?? 0
        DispatchQueue.global().asyncAfter(deadline: .now() + delay) { [self] in
            lock.lock(); let skip = cancelled.contains(request.identifier); lock.unlock()
            guard !skip else { return }
            let c = request.content
            MacLayerNotifications.show(title: c.title, body: c.subtitle.isEmpty ? c.body : "\(c.subtitle)\n\(c.body)")
            if let t = request.trigger, t.repeats, t.delay > 0 { schedule(request) }
        }
    }

    public func removePendingNotificationRequests(withIdentifiers ids: [String]) {
        lock.lock(); cancelled.formUnion(ids); lock.unlock()
    }
    public func removeAllPendingNotificationRequests() {}
    public func removeDeliveredNotifications(withIdentifiers ids: [String]) {}
    public func removeAllDeliveredNotifications() {}
    public func setBadgeCount(_ count: Int) async throws {}
}

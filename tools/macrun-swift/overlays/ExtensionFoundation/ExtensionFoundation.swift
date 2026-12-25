// Parts of other programs that a program shows or runs (macOS's app extensions). There are none here: every list of them is empty.
@_exported import Foundation

public protocol AppExtensionConfiguration {
  func accept(connection: NSXPCConnection) -> Bool
}

public protocol AppExtension {
  associatedtype Configuration: AppExtensionConfiguration
  var configuration: Configuration { get }
  init()
}

public struct AppExtensionIdentity: Hashable, Identifiable, Sendable {
  public let bundleIdentifier: String
  public let localizedName: String
  public let extensionPointIdentifier: String
  public var id: String { return bundleIdentifier }

  public struct Availability: Sendable, CustomDebugStringConvertible {
    public let enabledCount: Int
    public let disabledCount: Int
    public let unapprovedCount: Int
    public var debugDescription: String { return "enabled: \(enabledCount), disabled: \(disabledCount), unapproved: \(unapprovedCount)" }
  }

  /// The extensions there are: once, that there are none; then nothing changes.
  public struct Identities: AsyncSequence, Sendable {
    public typealias Element = [AppExtensionIdentity]
    public struct AsyncIterator: AsyncIteratorProtocol {
      var stream: AsyncStream<[AppExtensionIdentity]>.Iterator
      public mutating func next() async -> [AppExtensionIdentity]? { return await stream.next() }
    }
    public func makeAsyncIterator() -> AsyncIterator {
      return AsyncIterator(stream: AsyncStream { $0.yield([]) }.makeAsyncIterator())
    }
  }
  public static func matching(appExtensionPointIDs: String...) throws -> Identities { return Identities() }
  public static var availabilityUpdates: AsyncStream<Availability> {
    return AsyncStream { $0.yield(Availability(enabledCount: 0, disabledCount: 0, unapprovedCount: 0)) }
  }
}

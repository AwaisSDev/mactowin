// maclayer's WidgetKit: apps tell their widgets that something changed. There is no Notification Centre with widgets here: none is
// installed, and nothing shows them. After Apple's public documentation. MIT.
import Foundation
import SwiftUI

public enum WidgetFamily: Int, Hashable, Sendable, CustomStringConvertible, CustomDebugStringConvertible {
  case systemSmall, systemMedium, systemLarge, systemExtraLarge, systemExtraLargePortrait
  case accessoryCorner, accessoryCircular, accessoryRectangular, accessoryInline
  public var description: String { return "\(rawValue)" }
  public var debugDescription: String { return description }
}

public struct WidgetInfo: Identifiable, Hashable {
  public let kind: String
  public let family: WidgetFamily
  public var id: WidgetInfo { return self }
}

open class WidgetCenter {
  public static let shared = WidgetCenter()
  init() {}
  open func reloadTimelines(ofKind kind: String) {}
  open func reloadAllTimelines() {}
  open func invalidateConfigurationRecommendations() {}
  open func getCurrentConfigurations(_ completion: @escaping (Result<[WidgetInfo], Error>) -> Void) { completion(.success([])) }
}

public struct TimelineEntryRelevance: Hashable, Codable, Sendable {
  public var score: Float
  public var duration: TimeInterval
  public init(score: Float, duration: TimeInterval = 0) { (self.score, self.duration) = (score, duration) }
}

public protocol TimelineEntry {
  var date: Date { get }
  var relevance: TimelineEntryRelevance? { get }
}

extension TimelineEntry {
  public var relevance: TimelineEntryRelevance? { return nil }
}

public struct TimelineReloadPolicy: Equatable, Sendable {
  let after: Date?
  public static let atEnd = TimelineReloadPolicy(after: nil)
  public static let never = TimelineReloadPolicy(after: .distantFuture)
  public static func after(_ date: Date) -> TimelineReloadPolicy { return TimelineReloadPolicy(after: date) }
}

public struct Timeline<EntryType> where EntryType: TimelineEntry {
  public let entries: [EntryType]
  public let policy: TimelineReloadPolicy
  public init(entries: [EntryType], policy: TimelineReloadPolicy) { (self.entries, self.policy) = (entries, policy) }
}

public struct TimelineProviderContext {
  public let family: WidgetFamily
  public let isPreview: Bool
  public let displaySize: CGSize
}

public protocol TimelineProvider {
  associatedtype Entry: TimelineEntry
  typealias Context = TimelineProviderContext
  func placeholder(in context: Context) -> Entry
  func getSnapshot(in context: Context, completion: @escaping @Sendable (Entry) -> Void)
  func getTimeline(in context: Context, completion: @escaping @Sendable (Timeline<Entry>) -> Void)
}

@MainActor
@preconcurrency
public struct StaticConfiguration<Content>: WidgetConfiguration where Content: View {
  public typealias Body = Never
  nonisolated public init<Provider>(kind: String, provider: Provider, @ViewBuilder content: @escaping (Provider.Entry) -> Content) where Provider: TimelineProvider {}
}

@MainActor
@preconcurrency
struct SameConfiguration<Content>: WidgetConfiguration where Content: WidgetConfiguration {
  let content: Content
  var body: Content { return content }
}

extension WidgetConfiguration {
  @MainActor @preconcurrency public func configurationDisplayName(_ displayNameKey: LocalizedStringKey) -> some WidgetConfiguration { return SameConfiguration(content: self) }
  @MainActor @preconcurrency @_disfavoredOverload public func configurationDisplayName<S>(_ displayName: S) -> some WidgetConfiguration where S: StringProtocol { return SameConfiguration(content: self) }
  @MainActor @preconcurrency public func description(_ descriptionKey: LocalizedStringKey) -> some WidgetConfiguration { return SameConfiguration(content: self) }
  @MainActor @preconcurrency @_disfavoredOverload public func description<S>(_ description: S) -> some WidgetConfiguration where S: StringProtocol { return SameConfiguration(content: self) }
  @MainActor @preconcurrency public func supportedFamilies(_ families: [WidgetFamily]) -> some WidgetConfiguration { return SameConfiguration(content: self) }
}

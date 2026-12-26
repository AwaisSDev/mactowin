// maclayer's DeveloperToolsSupport: names of colours and pictures in an app's asset catalogue, and what Xcode's previews are
// declared with (nothing shows them here). After Apple's public documentation. MIT.
import AppKit
import CoreGraphics
import Foundation

public struct ColorResource: Hashable, @unchecked Sendable {
  @_spi(Darling) public let name: String           // (SwiftUI's code asks for these under that name)
  @_spi(Darling) public let bundle: Bundle
  public init(name: String, bundle: Bundle) { (self.name, self.bundle) = (name, bundle) }
}

public struct ImageResource: Hashable, @unchecked Sendable {
  let name: String
  let bundle: Bundle
  public init(name: String, bundle: Bundle) { (self.name, self.bundle) = (name, bundle) }
  @_spi(Darling) public var _darlingName: String { return name }
  @_spi(Darling) public var _darlingBundle: Bundle { return bundle }
}

@_originallyDefinedIn(module: "SwiftUI", macOS 14.0)
@available(macOS 10.15, *)
public enum PreviewLayout: Sendable {
  case device
  case sizeThatFits
  case fixed(width: CGFloat, height: CGFloat)
}

public struct PreviewUnavailable: Error { public init() {} }

public struct Preview {
  public struct ViewTraits {}
  public init() {}
}

public struct PreviewTrait<T> {
  let layout: PreviewLayout?
  public static var defaultLayout: PreviewTrait<T> { return .init(layout: nil) }
  public static var sizeThatFitsLayout: PreviewTrait<T> { return .init(layout: .sizeThatFits) }
  public static func fixedLayout(width: CGFloat, height: CGFloat) -> PreviewTrait<T> { return .init(layout: .fixed(width: width, height: height)) }
}

public protocol PreviewRegistry {
  static var fileID: String { get }
  static var line: Int { get }
  static var column: Int { get }
  @MainActor static func makePreview() throws -> Preview
}

// NSImage(resource:) and NSColor(resource:) are AppKit's, which maclayer builds before there are resources: under AppKit's names, here.
extension NSImage {
  @_silgen_name("$sSo7NSImageC6AppKitE8resourceAB21DeveloperToolsSupport13ImageResourceV_tcfC")
  public static func _made(resource: __owned ImageResource) -> NSImage {
    return resource.bundle.image(forResource: resource.name) ?? NSImage(size: .zero)
  }
}

extension NSColor {
  @_silgen_name("$sSo7NSColorC6AppKitE8resourceAB21DeveloperToolsSupport13ColorResourceV_tcfC")
  public static func _made(resource: __owned ColorResource) -> NSColor {
    return NSColor(named: resource.name, bundle: resource.bundle) ?? .clear
  }
}

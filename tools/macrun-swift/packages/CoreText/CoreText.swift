// mactowin's Swift overlay of CoreText: the C interface (there is little more that programs bind to). MIT.
@_exported import CoreText
import Foundation

extension AttributedString {
  /// A picture that stands in a line of text like a letter (Genmoji).
  public struct AdaptiveImageGlyph: Hashable, Codable, Sendable {
    public let imageContent: Data
    public let contentIdentifier: String
    public let contentDescription: String
    public init(imageContent: Data) { (self.imageContent, contentIdentifier, contentDescription) = (imageContent, "", "") }
  }
}

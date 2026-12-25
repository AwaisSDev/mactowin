// maclayer compatibility runtime: a minimal UTType for file pickers and drag & drop.
// SPDX-License-Identifier: MIT
import Foundation

public struct UTType: Hashable, Sendable {
    public let identifier: String
    public let preferredFilenameExtension: String?

    public init(_ identifier: String) { self.init(identifier: identifier, ext: nil) }
    init(identifier: String, ext: String?) {
        self.identifier = identifier
        self.preferredFilenameExtension = ext
    }
    public init?(filenameExtension: String) {
        self.init(identifier: "public.\(filenameExtension)", ext: filenameExtension)
    }
    public static let plainText = UTType(identifier: "public.plain-text", ext: "txt")
    public static let utf8PlainText = UTType(identifier: "public.utf8-plain-text", ext: "txt")
    public static let text = UTType(identifier: "public.text", ext: "txt")
    public static let json = UTType(identifier: "public.json", ext: "json")
    public static let png = UTType(identifier: "public.png", ext: "png")
    public static let jpeg = UTType(identifier: "public.jpeg", ext: "jpg")
    public static let image = UTType(identifier: "public.image", ext: nil)
    public static let pdf = UTType(identifier: "com.adobe.pdf", ext: "pdf")
    public static let data = UTType(identifier: "public.data", ext: nil)
    public static let item = UTType(identifier: "public.item", ext: nil)
    public static let folder = UTType(identifier: "public.folder", ext: nil)
    public static let url = UTType(identifier: "public.url", ext: nil)
    public static let fileURL = UTType(identifier: "public.file-url", ext: nil)
    public static let commaSeparatedText = UTType(identifier: "public.comma-separated-values-text", ext: "csv")
}

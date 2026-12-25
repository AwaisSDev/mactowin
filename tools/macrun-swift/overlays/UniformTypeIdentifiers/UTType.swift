// maclayer's Swift overlay of UniformTypeIdentifiers: UTType as a value, over the Objective-C class.
@_exported import UniformTypeIdentifiers
import Foundation

public struct UTTagClass: Hashable, RawRepresentable, CustomStringConvertible, Sendable {
  public let rawValue: String
  public init(rawValue: String) { self.rawValue = rawValue }
  public static let filenameExtension = UTTagClass(rawValue: "public.filename-extension")
  public static let mimeType = UTTagClass(rawValue: "public.mime-type")
  public var description: String { return rawValue }
}

public struct UTType: @unchecked Sendable {
  internal let reference: UTTypeReference
  internal init(reference: UTTypeReference) { self.reference = reference }
  private init?(_ reference: UTTypeReference?) {
    guard let r = reference else { return nil }
    self.reference = r
  }
  internal init(known identifier: String) { reference = UTTypeReference(identifier)! }

  public init?(_ identifier: String) { self.init(UTTypeReference(identifier)) }
  public init?(filenameExtension: String, conformingTo supertype: UTType = .data) {
    self.init(UTTypeReference(filenameExtension: filenameExtension, conformingTo: supertype.reference))
  }
  public init?(mimeType: String, conformingTo supertype: UTType = .data) {
    self.init(UTTypeReference(mimeType: mimeType, conformingTo: supertype.reference))
  }
  public init?(tag: String, tagClass: UTTagClass, conformingTo supertype: UTType?) {
    self.init(UTTypeReference(tag: tag, tagClass: tagClass.rawValue, conformingTo: supertype?.reference))
  }
  public static func types(tag: String, tagClass: UTTagClass, conformingTo supertype: UTType?) -> [UTType] {
    return UTTypeReference.types(withTag: tag, tagClass: tagClass.rawValue, conformingTo: supertype?.reference).map { UTType(reference: $0) }
  }
  public init(exportedAs identifier: String, conformingTo parentType: UTType? = nil) { reference = UTTypeReference.exportedType(withIdentifier: identifier) }
  public init(importedAs identifier: String, conformingTo parentType: UTType? = nil) { reference = UTTypeReference.importedType(withIdentifier: identifier) }

  public var identifier: String { return reference.identifier }
  public var preferredFilenameExtension: String? { return reference.preferredFilenameExtension }
  public var preferredMIMEType: String? { return reference.preferredMIMEType }
  public var localizedDescription: String? { return reference.localizedDescription }
  public var version: Int? { return nil }
  public var referenceURL: URL? { return nil }
  public var isDynamic: Bool { return reference.isDynamic }
  public var isDeclared: Bool { return reference.isDeclared }
  public var isPublic: Bool { return reference.isPublicType }
  public var tags: [UTTagClass: [String]] {
    var out: [UTTagClass: [String]] = [:]
    for (k, v) in reference.tags { out[UTTagClass(rawValue: k)] = v }
    return out
  }
  public func conforms(to type: UTType) -> Bool { return reference.conforms(to: type.reference) }
  public func isSupertype(of type: UTType) -> Bool { return reference.isSupertype(of: type.reference) }
  public func isSubtype(of type: UTType) -> Bool { return reference.isSubtype(of: type.reference) }
}

extension UTType: Hashable, Equatable, CustomStringConvertible, CustomDebugStringConvertible {
  public static func == (a: UTType, b: UTType) -> Bool { return a.identifier == b.identifier }
  public func hash(into hasher: inout Hasher) { hasher.combine(identifier) }
  public var description: String { return identifier }
  public var debugDescription: String { return "UTType(\"\(identifier)\")" }
}

extension UTType: Codable {
  public init(from decoder: Decoder) throws {
    let text = try decoder.singleValueContainer().decode(String.self)
    guard let type = UTType(text) else {
      throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "No type named \(text)"))
    }
    self = type
  }
  public func encode(to encoder: Encoder) throws {
    var c = encoder.singleValueContainer()
    try c.encode(identifier)
  }
}

extension UTType: _ObjectiveCBridgeable {
  public func _bridgeToObjectiveC() -> UTTypeReference { return reference }
  public static func _forceBridgeFromObjectiveC(_ source: UTTypeReference, result: inout UTType?) { result = UTType(reference: source) }
  public static func _conditionallyBridgeFromObjectiveC(_ source: UTTypeReference, result: inout UTType?) -> Bool {
    result = UTType(reference: source)
    return true
  }
  public static func _unconditionallyBridgeFromObjectiveC(_ source: UTTypeReference?) -> UTType { return UTType(reference: source!) }
}

extension URLResourceValues {
  public var contentType: UTType? {
    return (allValues[URLResourceKey(rawValue: "NSURLContentTypeKey")] as? UTTypeReference).map { UTType(reference: $0) }
  }
}

extension NSString {
  public func appendingPathComponent(_ partialName: String, conformingTo contentType: UTType) -> String {
    return (appendingPathComponent(partialName) as NSString).appendingPathExtension(for: contentType)
  }
  public func appendingPathExtension(for contentType: UTType) -> String {
    guard let e = contentType.preferredFilenameExtension, pathExtension != e else { return self as String }
    return (self as String) + "." + e
  }
}

extension UTType {
  public static var threeDContent: UTType { return UTType(known: "public.3d-content") }
  public static var aiff: UTType { return UTType(known: "public.aiff-audio") }
  public static var avi: UTType { return UTType(known: "public.avi") }
  public static var aliasFile: UTType { return UTType(known: "com.apple.alias-file") }
  public static var appleArchive: UTType { return UTType(known: "com.apple.archive") }
  public static var appleProtectedMPEG4Audio: UTType { return UTType(known: "com.apple.m4a-audio") }
  public static var appleScript: UTType { return UTType(known: "com.apple.applescript.text") }
  public static var application: UTType { return UTType(known: "com.apple.application") }
  public static var applicationBundle: UTType { return UTType(known: "com.apple.application-bundle") }
  public static var archive: UTType { return UTType(known: "public.archive") }
  public static var assemblyLanguageSource: UTType { return UTType(known: "public.assembly-source") }
  public static var audio: UTType { return UTType(known: "public.audio") }
  public static var audiovisualContent: UTType { return UTType(known: "public.audiovisual-content") }
  public static var bmp: UTType { return UTType(known: "com.microsoft.bmp") }
  public static var bz2: UTType { return UTType(known: "public.bzip2-archive") }
  public static var binaryPropertyList: UTType { return UTType(known: "com.apple.binary-property-list") }
  public static var bundle: UTType { return UTType(known: "com.apple.bundle") }
  public static var cHeader: UTType { return UTType(known: "public.c-header") }
  public static var cPlusPlusHeader: UTType { return UTType(known: "public.c-plus-plus-header") }
  public static var cPlusPlusSource: UTType { return UTType(known: "public.c-plus-plus-source") }
  public static var cSource: UTType { return UTType(known: "public.c-source") }
  public static var commaSeparatedText: UTType { return UTType(known: "public.comma-separated-values-text") }
  public static var compositeContent: UTType { return UTType(known: "public.composite-content") }
  public static var contact: UTType { return UTType(known: "public.contact") }
  public static var content: UTType { return UTType(known: "public.content") }
  public static var data: UTType { return UTType(known: "public.data") }
  public static var database: UTType { return UTType(known: "public.database") }
  public static var delimitedText: UTType { return UTType(known: "public.delimited-values-text") }
  public static var directory: UTType { return UTType(known: "public.directory") }
  public static var diskImage: UTType { return UTType(known: "public.disk-image") }
  public static var epub: UTType { return UTType(known: "org.idpf.epub-container") }
  public static var exe: UTType { return UTType(known: "com.microsoft.windows-executable") }
  public static var emailMessage: UTType { return UTType(known: "public.email-message") }
  public static var executable: UTType { return UTType(known: "public.executable") }
  public static var fileURL: UTType { return UTType(known: "public.file-url") }
  public static var flatRTFD: UTType { return UTType(known: "com.apple.flat-rtfd") }
  public static var folder: UTType { return UTType(known: "public.folder") }
  public static var font: UTType { return UTType(known: "public.font") }
  public static var framework: UTType { return UTType(known: "com.apple.framework") }
  public static var gif: UTType { return UTType(known: "com.compuserve.gif") }
  public static var gzip: UTType { return UTType(known: "org.gnu.gnu-zip-archive") }
  public static var heic: UTType { return UTType(known: "public.heic") }
  public static var heif: UTType { return UTType(known: "public.heif") }
  public static var html: UTType { return UTType(known: "public.html") }
  public static var icns: UTType { return UTType(known: "com.apple.icns") }
  public static var ico: UTType { return UTType(known: "com.microsoft.ico") }
  public static var image: UTType { return UTType(known: "public.image") }
  public static var internetLocation: UTType { return UTType(known: "com.apple.web-internet-location") }
  public static var item: UTType { return UTType(known: "public.item") }
  public static var jpeg: UTType { return UTType(known: "public.jpeg") }
  public static var json: UTType { return UTType(known: "public.json") }
  public static var javaScript: UTType { return UTType(known: "com.netscape.javascript-source") }
  public static var log: UTType { return UTType(known: "public.log") }
  public static var m3uPlaylist: UTType { return UTType(known: "public.m3u-playlist") }
  public static var midi: UTType { return UTType(known: "public.midi-audio") }
  public static var mp3: UTType { return UTType(known: "public.mp3") }
  public static var mpeg: UTType { return UTType(known: "public.mpeg") }
  public static var mpeg4Audio: UTType { return UTType(known: "public.mpeg-4-audio") }
  public static var mpeg4Movie: UTType { return UTType(known: "public.mpeg-4") }
  public static var message: UTType { return UTType(known: "public.message") }
  public static var movie: UTType { return UTType(known: "public.movie") }
  public static var osaScript: UTType { return UTType(known: "com.apple.applescript.script") }
  public static var osaScriptBundle: UTType { return UTType(known: "com.apple.applescript.script-bundle") }
  public static var objectiveCPlusPlusSource: UTType { return UTType(known: "public.objective-c-plus-plus-source") }
  public static var objectiveCSource: UTType { return UTType(known: "public.objective-c-source") }
  public static var pdf: UTType { return UTType(known: "com.adobe.pdf") }
  public static var phpScript: UTType { return UTType(known: "public.php-script") }
  public static var pkcs12: UTType { return UTType(known: "com.rsa.pkcs-12") }
  public static var png: UTType { return UTType(known: "public.png") }
  public static var package: UTType { return UTType(known: "com.apple.package") }
  public static var perlScript: UTType { return UTType(known: "public.perl-script") }
  public static var plainText: UTType { return UTType(known: "public.plain-text") }
  public static var playlist: UTType { return UTType(known: "public.playlist") }
  public static var pluginBundle: UTType { return UTType(known: "com.apple.plugin") }
  public static var presentation: UTType { return UTType(known: "public.presentation") }
  public static var propertyList: UTType { return UTType(known: "com.apple.property-list") }
  public static var pythonScript: UTType { return UTType(known: "public.python-script") }
  public static var quickLookGenerator: UTType { return UTType(known: "com.apple.quicklook-generator") }
  public static var quickTimeMovie: UTType { return UTType(known: "com.apple.quicktime-movie") }
  public static var rAWImage: UTType { return UTType(known: "public.camera-raw-image") }
  public static var rtf: UTType { return UTType(known: "public.rtf") }
  public static var rtfd: UTType { return UTType(known: "com.apple.rtfd") }
  public static var resolvable: UTType { return UTType(known: "com.apple.resolvable") }
  public static var rubyScript: UTType { return UTType(known: "public.ruby-script") }
  public static var svg: UTType { return UTType(known: "public.svg-image") }
  public static var script: UTType { return UTType(known: "public.script") }
  public static var shellScript: UTType { return UTType(known: "public.shell-script") }
  public static var sourceCode: UTType { return UTType(known: "public.source-code") }
  public static var spotlightImporter: UTType { return UTType(known: "com.apple.spotlight-importer") }
  public static var spreadsheet: UTType { return UTType(known: "public.spreadsheet") }
  public static var swiftSource: UTType { return UTType(known: "public.swift-source") }
  public static var symbolicLink: UTType { return UTType(known: "public.symlink") }
  public static var systemPreferencesPane: UTType { return UTType(known: "com.apple.systempreference.prefpane") }
  public static var tAR: UTType { return UTType(known: "public.tar-archive") }
  public static var tiff: UTType { return UTType(known: "public.tiff") }
  public static var tabSeparatedText: UTType { return UTType(known: "public.tab-separated-values-text") }
  public static var text: UTType { return UTType(known: "public.text") }
  public static var url: UTType { return UTType(known: "public.url") }
  public static var utf16ExternalPlainText: UTType { return UTType(known: "public.utf16-external-plain-text") }
  public static var utf16PlainText: UTType { return UTType(known: "public.utf16-plain-text") }
  public static var utf8PlainText: UTType { return UTType(known: "public.utf8-plain-text") }
  public static var unixExecutable: UTType { return UTType(known: "public.unix-executable") }
  public static var vCard: UTType { return UTType(known: "public.vcard") }
  public static var video: UTType { return UTType(known: "public.video") }
  public static var volume: UTType { return UTType(known: "public.volume") }
  public static var wav: UTType { return UTType(known: "com.microsoft.waveform-audio") }
  public static var webArchive: UTType { return UTType(known: "com.apple.webarchive") }
  public static var webP: UTType { return UTType(known: "org.webmproject.webp") }
  public static var x509Certificate: UTType { return UTType(known: "public.x509-certificate") }
  public static var xml: UTType { return UTType(known: "public.xml") }
  public static var xmlPropertyList: UTType { return UTType(known: "com.apple.xml-property-list") }
  public static var xPCService: UTType { return UTType(known: "com.apple.xpc-service") }
  public static var yaml: UTType { return UTType(known: "public.yaml") }
  public static var zip: UTType { return UTType(known: "public.zip-archive") }
}

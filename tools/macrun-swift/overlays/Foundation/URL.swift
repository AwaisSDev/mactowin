// mactowin's Swift Foundation overlay: URL, a value type over NSURL.
//
// The declarations follow Apple's Foundation overlay (Swift 5.3, Apache-2.0 with the runtime library
// exception) so that the mangled names match what compiled macOS programs call.

@_exported import Foundation

public protocol ReferenceConvertible : _ObjectiveCBridgeable, CustomStringConvertible, CustomDebugStringConvertible, Hashable {
    associatedtype ReferenceType : NSObject, NSCopying
}

public struct URL : ReferenceConvertible, Equatable {
    public typealias ReferenceType = NSURL
    private var _url: NSURL

    public init?(string: __shared String) {
        guard !string.isEmpty, let inner = NSURL(string: string) else { return nil }
        _url = inner
    }

    public init?(string: __shared String, relativeTo url: __shared URL?) {
        guard !string.isEmpty, let inner = NSURL(string: string, relativeTo: url) else { return nil }
        _url = inner
    }

    @available(macOS 10.11, iOS 9.0, *)
    public init(fileURLWithPath path: __shared String, isDirectory: Bool, relativeTo base: __shared URL?) {
        _url = NSURL(fileURLWithPath: path.isEmpty ? "." : path, isDirectory: isDirectory, relativeTo: base)
    }

    @available(macOS 10.11, iOS 9.0, *)
    public init(fileURLWithPath path: __shared String, relativeTo base: __shared URL?) {
        _url = NSURL(fileURLWithPath: path.isEmpty ? "." : path, relativeTo: base)
    }

    public init(fileURLWithPath path: __shared String, isDirectory: Bool) {
        _url = NSURL(fileURLWithPath: path.isEmpty ? "." : path, isDirectory: isDirectory)
    }

    public init(fileURLWithPath path: __shared String) {
        _url = NSURL(fileURLWithPath: path.isEmpty ? "." : path)
    }

    public init(fileURLWithFileSystemRepresentation path: UnsafePointer<Int8>, isDirectory: Bool, relativeTo baseURL: __shared URL?) {
        _url = NSURL(fileURLWithPath: String(cString: path), isDirectory: isDirectory, relativeTo: baseURL)
    }

    public func hash(into hasher: inout Hasher) {
        hasher.combine(_url)
    }

    public var absoluteString: String {
        return _url.absoluteString ?? ""
    }

    public var relativeString: String {
        return _url.relativeString
    }

    public var baseURL: URL? {
        return _url.base
    }

    public var absoluteURL: URL {
        return _url.absolute ?? self
    }

    public var scheme: String? {
        return _url.scheme
    }

    public var isFileURL: Bool {
        return _url.isFileURL
    }

    public var host: String? {
        return _url.host
    }

    public var port: Int? {
        return _url.port?.intValue
    }

    public var user: String? {
        return _url.user
    }

    public var password: String? {
        return _url.password
    }

    public var path: String {
        return _url.path ?? ""
    }

    public var relativePath: String {
        return _url.relativePath ?? ""
    }

    public var fragment: String? {
        return _url.fragment
    }

    public var query: String? {
        return _url.query
    }

    @available(macOS 10.11, iOS 9.0, *)
    public var hasDirectoryPath: Bool {
        return _url.hasDirectoryPath
    }

    @available(macOS 10.9, iOS 7.0, *)
    public func withUnsafeFileSystemRepresentation<ResultType>(_ block: (UnsafePointer<Int8>?) throws -> ResultType) rethrows -> ResultType {
        return try block(_url.fileSystemRepresentation)
    }

    public var pathComponents: [String] {
        return _url.pathComponents ?? []
    }

    public var lastPathComponent: String {
        return _url.lastPathComponent ?? ""
    }

    public var pathExtension: String {
        return _url.pathExtension ?? ""
    }

    public func appendingPathComponent(_ pathComponent: String, isDirectory: Bool) -> URL {
        return _url.appendingPathComponent(pathComponent, isDirectory: isDirectory) ?? self
    }

    public func appendingPathComponent(_ pathComponent: String) -> URL {
        return _url.appendingPathComponent(pathComponent) ?? self
    }

    public func deletingLastPathComponent() -> URL {
        guard !path.isEmpty, let result = _url.deletingLastPathComponent.map({ URL(reference: $0 as NSURL) }) else { return self }
        return result
    }

    public func appendingPathExtension(_ pathExtension: String) -> URL {
        guard !path.isEmpty, let result = _url.appendingPathExtension(pathExtension) else { return self }
        return result
    }

    public func deletingPathExtension() -> URL {
        guard !path.isEmpty, let result = _url.deletingPathExtension.map({ URL(reference: $0 as NSURL) }) else { return self }
        return result
    }

    public mutating func appendPathComponent(_ pathComponent: String, isDirectory: Bool) {
        self = appendingPathComponent(pathComponent, isDirectory: isDirectory)
    }

    public mutating func appendPathComponent(_ pathComponent: String) {
        self = appendingPathComponent(pathComponent)
    }

    public mutating func appendPathExtension(_ pathExtension: String) {
        self = appendingPathExtension(pathExtension)
    }

    public mutating func deleteLastPathComponent() {
        self = deletingLastPathComponent()
    }

    public mutating func deletePathExtension() {
        self = deletingPathExtension()
    }

    public var standardized : URL {
        guard let result = _url.standardized.map({ URL(reference: $0 as NSURL) }) else { return self }
        return result
    }

    public mutating func standardize() {
        self = self.standardized
    }

    public var standardizedFileURL : URL {
        guard let result = _url.standardizingPath.map({ URL(reference: $0 as NSURL) }) else { return self }
        return result
    }

    public func resolvingSymlinksInPath() -> URL {
        guard let result = _url.resolvingSymlinksInPath.map({ URL(reference: $0 as NSURL) }) else { return self }
        return result
    }

    public mutating func resolveSymlinksInPath() {
        self = self.resolvingSymlinksInPath()
    }

    public func checkResourceIsReachable() throws -> Bool {
        var error : NSError?
        let result = _url.checkResourceIsReachableAndReturnError(&error)
        if let e = error {
            throw e
        } else {
            return result
        }
    }

    private init(reference: __shared NSURL) {
        _url = reference.copy() as! NSURL
    }

    private var reference: NSURL {
        return _url
    }

    public static func ==(lhs: URL, rhs: URL) -> Bool {
        return lhs.reference.isEqual(rhs.reference)
    }
}

extension URL : _ObjectiveCBridgeable {
    @_semantics("convertToObjectiveC")
    public func _bridgeToObjectiveC() -> NSURL {
        return _url
    }

    public static func _forceBridgeFromObjectiveC(_ source: NSURL, result: inout URL?) {
        if !_conditionallyBridgeFromObjectiveC(source, result: &result) {
            fatalError("Unable to bridge \(_ObjectiveCType.self) to \(self)")
        }
    }

    public static func _conditionallyBridgeFromObjectiveC(_ source: NSURL, result: inout URL?) -> Bool {
        result = URL(reference: source)
        return true
    }

    @_effects(readonly)
    public static func _unconditionallyBridgeFromObjectiveC(_ source: NSURL?) -> URL {
        var result: URL?
        _forceBridgeFromObjectiveC(source!, result: &result)
        return result!
    }
}

extension URL : CustomStringConvertible, CustomDebugStringConvertible {
    public var description: String {
        return _url.description
    }

    public var debugDescription: String {
        return _url.debugDescription
    }
}

extension NSURL : _HasCustomAnyHashableRepresentation {
    @nonobjc
    public func _toCustomAnyHashable() -> AnyHashable? {
        return AnyHashable(self as URL)
    }
}

extension URL : Codable {
    private enum CodingKeys : Int, CodingKey {
        case base
        case relative
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let relative = try container.decode(String.self, forKey: .relative)
        let base = try container.decodeIfPresent(URL.self, forKey: .base)

        guard let url = URL(string: relative, relativeTo: base) else {
            throw DecodingError.dataCorrupted(DecodingError.Context(codingPath: decoder.codingPath,
                                                                    debugDescription: "Invalid URL string."))
        }

        self = url
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(self.relativeString, forKey: .relative)
        if let base = self.baseURL {
            try container.encode(base, forKey: .base)
        }
    }
}

extension URL : _ExpressibleByFileReferenceLiteral {
  public init(fileReferenceLiteralResourceName name: String) {
    self = Bundle.main.url(forResource: name, withExtension: nil)!
  }
}

public typealias _FileReferenceLiteralType = URL

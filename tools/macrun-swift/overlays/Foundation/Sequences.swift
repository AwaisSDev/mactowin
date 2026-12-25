// Bytes, lines and notifications that come one after another (`for await`), and the newer spellings of paths in URLs.
// mactowin's own, from Apple's documentation of the API.
import Darwin
import Dispatch

// MARK: - Bytes

/// Where bytes come from. Nothing at the end.
protocol ByteSource: AnyObject, Sendable {
  func more() async throws -> Data
}

private final class ByteStore: @unchecked Sendable {
  let source: ByteSource
  var bytes: UnsafeMutableRawBufferPointer
  init(_ source: ByteSource) {
    self.source = source
    bytes = .allocate(byteCount: 1, alignment: 1)
  }
  deinit { bytes.deallocate() }
}

/// What programs step through themselves; only an empty buffer comes back here.
@frozen @usableFromInline
internal struct _AsyncBytesBuffer: @unchecked Sendable {
  internal var storage: AnyObject
  @usableFromInline internal var nextPointer: UnsafeMutableRawPointer
  @usableFromInline internal var endPointer: UnsafeMutableRawPointer

  init(_ source: ByteSource) {
    let store = ByteStore(source)
    storage = store
    nextPointer = store.bytes.baseAddress!
    endPointer = nextPointer
  }

  @usableFromInline @inline(never)
  internal mutating func reloadBufferAndNext() async throws -> UInt8? {
    let store = storage as! ByteStore
    try Task.checkCancellation()
    let data = try await store.source.more()
    guard !data.isEmpty else { return nil }
    if data.count > store.bytes.count {
      store.bytes.deallocate()
      store.bytes = .allocate(byteCount: max(data.count, 4096), alignment: 1)
    }
    data.copyBytes(to: store.bytes)
    nextPointer = store.bytes.baseAddress! + 1
    endPointer = store.bytes.baseAddress! + data.count
    return store.bytes[0]
  }

  @inlinable @inline(__always)
  internal mutating func next() async throws -> UInt8? {
    if _fastPath(nextPointer != endPointer) {
      let byte = nextPointer.load(fromByteOffset: 0, as: UInt8.self)
      nextPointer = nextPointer + 1
      return byte
    }
    return try await reloadBufferAndNext()
  }
}

private final class HandleSource: ByteSource, @unchecked Sendable {
  let handle: () throws -> FileHandle
  private var opened: FileHandle?
  init(_ handle: @escaping () throws -> FileHandle) { self.handle = handle }

  func more() async throws -> Data {
    let from = try opened ?? handle()
    opened = from
    return try await withUnsafeThrowingContinuation { (done: UnsafeContinuation<Data, Error>) in
      DispatchQueue.global().async {
        // what there is, not a full buffer: a pipe may give no more for long
        var bytes = [UInt8](repeating: 0, count: 16384)
        var count = 0
        repeat { count = Darwin.read(from.fileDescriptor, &bytes, bytes.count) } while count < 0 && errno == 4 /* interrupted */
        if count < 0 { return done.resume(throwing: POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)) }
        done.resume(returning: Data(bytes[0..<count]))
      }
    }
  }
}

extension FileHandle {
  public struct AsyncBytes: AsyncSequence, @unchecked Sendable {
    public typealias Element = UInt8
    public typealias AsyncIterator = Iterator
    let handle: FileHandle

    @frozen public struct Iterator: AsyncIteratorProtocol, Sendable {
      @usableFromInline internal var buffer: _AsyncBytesBuffer
      init(_ source: ByteSource) { buffer = _AsyncBytesBuffer(source) }
      @inlinable @inline(__always)
      public mutating func next() async throws -> UInt8? { return try await buffer.next() }
    }
    public func makeAsyncIterator() -> Iterator {
      let handle = self.handle
      return Iterator(HandleSource { handle })
    }
  }
  public var bytes: AsyncBytes { return AsyncBytes(handle: self) }
}

/// Hears of a data task piece by piece, and tells the program's own delegate too.
private final class TaskSource: NSObject, ByteSource, URLSessionDataDelegate, @unchecked Sendable {
  private let lock = NSLock()
  private var data = Data(), response: URLResponse?, error: Error?, ended = false
  private var waitsForData: UnsafeContinuation<Data, Error>?, waitsForAnswer: UnsafeContinuation<URLResponse, Error>?
  private let other: URLSessionTaskDelegate?
  init(_ other: URLSessionTaskDelegate?) { self.other = other }

  /// Changes something, then wakes who can go on.
  private func change(_ body: () -> Void) {
    lock.lock()
    body()
    var wake: [() -> Void] = []
    if let waiting = waitsForAnswer, let response = response {
      waitsForAnswer = nil
      wake.append { waiting.resume(returning: response) }
    } else if let waiting = waitsForAnswer, ended {
      waitsForAnswer = nil
      let error = self.error ?? URLError(.badServerResponse)
      wake.append { waiting.resume(throwing: error) }
    }
    if let waiting = waitsForData, !data.isEmpty || ended {
      waitsForData = nil
      let piece = data
      data = Data()
      if piece.isEmpty, let error = error { wake.append { waiting.resume(throwing: error) } } else { wake.append { waiting.resume(returning: piece) } }
    }
    lock.unlock()
    for go in wake { go() }
  }
  func answer() async throws -> URLResponse {
    return try await withUnsafeThrowingContinuation { waiting in change { waitsForAnswer = waiting } }
  }
  func more() async throws -> Data {
    return try await withUnsafeThrowingContinuation { waiting in change { waitsForData = waiting } }
  }

  func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                  completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
    change { self.response = response }
    completionHandler(.allow)
  }
  func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) { change { self.data.append(data) } }
  @objc(URLSession:task:didCompleteWithError:)
  func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
    change { (self.error, ended) = (error, true) }
  }
  override func responds(to selector: Selector!) -> Bool { return super.responds(to: selector) || other?.responds(to: selector) == true }
  override func forwardingTarget(for selector: Selector!) -> Any? { return other }
}

extension URLSession {
  public struct AsyncBytes: AsyncSequence, @unchecked Sendable {
    public typealias Element = UInt8
    public typealias AsyncIterator = Iterator
    public let task: URLSessionDataTask
    let source: ByteSource

    @frozen public struct Iterator: AsyncIteratorProtocol, Sendable {
      @usableFromInline internal var buffer: _AsyncBytesBuffer
      init(_ source: ByteSource) { buffer = _AsyncBytesBuffer(source) }
      @inlinable @inline(__always)
      public mutating func next() async throws -> UInt8? { return try await buffer.next() }
    }
    public func makeAsyncIterator() -> Iterator { return Iterator(source) }
  }
  public func bytes(for request: URLRequest, delegate: URLSessionTaskDelegate? = nil) async throws -> (AsyncBytes, URLResponse) {
    let source = TaskSource(delegate)
    let task = dataTask(with: request)
    task.delegate = source
    return try await withTaskCancellationHandler {
      task.resume()
      return (AsyncBytes(task: task, source: source), try await source.answer())
    } onCancel: {
      task.cancel()
    }
  }
  public func bytes(from url: URL, delegate: URLSessionTaskDelegate? = nil) async throws -> (AsyncBytes, URLResponse) {
    return try await bytes(for: URLRequest(url: url), delegate: delegate)
  }
}

private final class PlaceSource: ByteSource, @unchecked Sendable {
  let url: URL
  private var source: ByteSource?
  init(_ url: URL) { self.url = url }
  func more() async throws -> Data {
    if source == nil {
      let url = self.url
      source = url.isFileURL ? HandleSource { try FileHandle(forReadingFrom: url) } : try await URLSession.shared.bytes(from: url).0.source
    }
    return try await source!.more()
  }
}

extension URL {
  public struct AsyncBytes: AsyncSequence, Sendable {
    public typealias Element = UInt8
    public typealias AsyncIterator = Iterator
    let url: URL

    @frozen public struct Iterator: AsyncIteratorProtocol, Sendable {
      @usableFromInline internal var buffer: _AsyncBytesBuffer
      init(_ source: ByteSource) { buffer = _AsyncBytesBuffer(source) }
      @inlinable @inline(__always)
      public mutating func next() async throws -> UInt8? { return try await buffer.next() }
    }
    public func makeAsyncIterator() -> Iterator { return Iterator(PlaceSource(url)) }
  }
  public var resourceBytes: AsyncBytes { return AsyncBytes(url: self) }
  public var lines: AsyncLineSequence<AsyncBytes> { return resourceBytes.lines }
}

// MARK: - Letters and lines out of bytes

@frozen
public struct AsyncUnicodeScalarSequence<Base: AsyncSequence>: AsyncSequence where Base.Element == UInt8 {
  public typealias Element = UnicodeScalar
  @usableFromInline var base: Base

  @frozen public struct AsyncIterator: AsyncIteratorProtocol {
    public typealias Element = UnicodeScalar
    @usableFromInline var remainingGenerator: Base.AsyncIterator
    /// The byte after a letter cut short.
    @usableFromInline var kept: UInt8?
    init(_ base: Base.AsyncIterator) { remainingGenerator = base }

    public mutating func next() async rethrows -> UnicodeScalar? {
      var first = kept
      kept = nil
      if first == nil { first = try await remainingGenerator.next() }
      guard let byte = first else { return nil }
      if byte < 0x80 { return UnicodeScalar(byte) }
      let more = byte >= 0xC2 && byte < 0xE0 ? 1 : byte >= 0xE0 && byte < 0xF0 ? 2 : byte >= 0xF0 && byte < 0xF5 ? 3 : 0
      var bytes = [byte]
      while bytes.count <= more {
        guard let another = try await remainingGenerator.next() else { break }
        guard another & 0xC0 == 0x80 else {
          kept = another
          break
        }
        bytes.append(another)
      }
      return String(decoding: bytes, as: UTF8.self).unicodeScalars.first
    }
  }
  public func makeAsyncIterator() -> AsyncIterator { return AsyncIterator(base.makeAsyncIterator()) }
  init(_ base: Base) { self.base = base }
}

@frozen
public struct AsyncCharacterSequence<Base: AsyncSequence>: AsyncSequence where Base.Element == UInt8 {
  public typealias Element = Character
  @usableFromInline var base: AsyncUnicodeScalarSequence<Base>

  @frozen public struct AsyncIterator: AsyncIteratorProtocol {
    public typealias Element = Character
    @usableFromInline var remaining: AsyncUnicodeScalarSequence<Base>.AsyncIterator
    @usableFromInline var held = ""

    public mutating func next() async rethrows -> Character? {
      while let scalar = try await remaining.next() {
        held.unicodeScalars.append(scalar)
        if held.count > 1 {                                   // the first one is whole when another has begun
          let done = held.removeFirst()
          return done
        }
      }
      return held.isEmpty ? nil : held.removeFirst()
    }
    init(_ remaining: AsyncUnicodeScalarSequence<Base>.AsyncIterator) { self.remaining = remaining }
  }
  public func makeAsyncIterator() -> AsyncIterator { return AsyncIterator(base.makeAsyncIterator()) }
  init(_ base: Base) { self.base = AsyncUnicodeScalarSequence(base) }
}

/// Lines without what ends them. Empty lines are left out, as on macOS.
public struct AsyncLineSequence<Base: AsyncSequence>: AsyncSequence where Base.Element == UInt8 {
  public typealias Element = String
  var base: Base

  public struct AsyncIterator: AsyncIteratorProtocol {
    public typealias Element = String
    var source: Base.AsyncIterator
    var bytes: [UInt8] = []

    init(_ source: Base.AsyncIterator) { self.source = source }

    private mutating func take() -> String? {
      defer { bytes.removeAll(keepingCapacity: true) }
      return bytes.isEmpty ? nil : String(decoding: bytes, as: UTF8.self)
    }
    public mutating func next() async rethrows -> String? {
      while let byte = try await source.next() {
        switch byte {
        case 0x0A...0x0D: if let line = take() { return line }
        case 0x85 where bytes.last == 0xC2:                   // next line
          bytes.removeLast()
          if let line = take() { return line }
        case 0xA8 where bytes.suffix(2) == [0xE2, 0x80], 0xA9 where bytes.suffix(2) == [0xE2, 0x80]:   // line, paragraph separator
          bytes.removeLast(2)
          if let line = take() { return line }
        default: bytes.append(byte)
        }
      }
      return take()
    }
  }
  public func makeAsyncIterator() -> AsyncIterator { return AsyncIterator(base.makeAsyncIterator()) }
}

extension AsyncSequence where Element == UInt8 {
  public var unicodeScalars: AsyncUnicodeScalarSequence<Self> { return AsyncUnicodeScalarSequence(self) }
  public var characters: AsyncCharacterSequence<Self> { return AsyncCharacterSequence(self) }
  public var lines: AsyncLineSequence<Self> { return AsyncLineSequence(base: self) }
}

// MARK: - Notifications

extension NotificationCenter {
  public final class Notifications: AsyncSequence, @unchecked Sendable {
    public typealias Element = Notification
    public typealias AsyncIterator = Iterator
    let center: NotificationCenter, name: Notification.Name, object: AnyObject?

    init(_ center: NotificationCenter, _ name: Notification.Name, _ object: AnyObject?) { (self.center, self.name, self.object) = (center, name, object) }

    /// Listens for as long as the loop goes.
    final class Listener: @unchecked Sendable {
      let center: NotificationCenter
      var token: NSObjectProtocol?
      init(_ center: NotificationCenter) { self.center = center }
      deinit { if let token = token { center.removeObserver(token) } }
    }
    public struct Iterator: AsyncIteratorProtocol {
      let listener: Listener
      var stream: AsyncStream<Box>.Iterator
      public mutating func next() async -> Notification? { return await stream.next()?.value }
      public mutating func next(isolation actor: isolated (any Actor)?) async -> Notification? { return await stream.next(isolation: actor)?.value }
    }
    struct Box: @unchecked Sendable { let value: Notification }

    public func makeAsyncIterator() -> Iterator {
      let listener = Listener(center)
      let (stream, input) = AsyncStream<Box>.makeStream(bufferingPolicy: .bufferingNewest(8))
      listener.token = center.addObserver(forName: name, object: object, queue: nil) { input.yield(Box(value: $0)) }
      return Iterator(listener: listener, stream: stream.makeAsyncIterator())
    }
  }
  public func notifications(named name: Notification.Name, object: AnyObject? = nil) -> Notifications { return Notifications(self, name, object) }
}

// MARK: - URL

extension URL {
  public enum DirectoryHint: Sendable { case isDirectory, notDirectory, checkFileSystem, inferFromPath }

  private func adding(_ path: String, _ hint: DirectoryHint) -> URL {
    switch hint {
    case .isDirectory: return appendingPathComponent(path, isDirectory: true)
    case .notDirectory: return appendingPathComponent(path, isDirectory: false)
    case .inferFromPath: return appendingPathComponent(path, isDirectory: path.hasSuffix("/"))
    case .checkFileSystem: return isFileURL ? appendingPathComponent(path) : appendingPathComponent(path, isDirectory: path.hasSuffix("/"))
    }
  }
  public func appending<S: StringProtocol>(path: S, directoryHint: DirectoryHint = .inferFromPath) -> URL { return adding(String(path), directoryHint) }
  public mutating func append<S: StringProtocol>(path: S, directoryHint: DirectoryHint = .inferFromPath) { self = adding(String(path), directoryHint) }
  public func appending<S: StringProtocol>(component: S, directoryHint: DirectoryHint = .inferFromPath) -> URL {
    // a slash inside a component is part of the name
    let name = component.split(separator: "/", omittingEmptySubsequences: true).joined(separator: "%2F")
    guard component.dropLast().contains("/"), var parts = URLComponents(url: self, resolvingAgainstBaseURL: false) else { return adding(String(component), directoryHint) }
    parts.percentEncodedPath += (parts.percentEncodedPath.hasSuffix("/") ? "" : "/") + name + (component.hasSuffix("/") ? "/" : "")
    return parts.url ?? adding(String(component), directoryHint)
  }
  public mutating func append<S: StringProtocol>(component: S, directoryHint: DirectoryHint = .inferFromPath) {
    self = appending(component: component, directoryHint: directoryHint)
  }
  public func appending<S: StringProtocol>(components: S..., directoryHint: DirectoryHint = .inferFromPath) -> URL {
    var url = self
    for (i, one) in components.enumerated() { url.append(component: one, directoryHint: i == components.count - 1 ? directoryHint : .isDirectory) }
    return url
  }
  public mutating func append<S: StringProtocol>(components: S..., directoryHint: DirectoryHint = .inferFromPath) {
    for (i, one) in components.enumerated() { append(component: one, directoryHint: i == components.count - 1 ? directoryHint : .isDirectory) }
  }
  public func appending(queryItems: [URLQueryItem]) -> URL {
    guard var parts = URLComponents(url: self, resolvingAgainstBaseURL: true) else { return self }
    parts.queryItems = (parts.queryItems ?? []) + queryItems
    return parts.url ?? self
  }
  public mutating func append(queryItems: [URLQueryItem]) { self = appending(queryItems: queryItems) }

  public init(filePath path: String, directoryHint: DirectoryHint = .inferFromPath, relativeTo base: URL? = nil) {
    switch directoryHint {
    case .isDirectory: self.init(fileURLWithPath: path, isDirectory: true, relativeTo: base)
    case .notDirectory: self.init(fileURLWithPath: path, isDirectory: false, relativeTo: base)
    case .inferFromPath: self.init(fileURLWithPath: path, isDirectory: path.hasSuffix("/"), relativeTo: base)
    case .checkFileSystem: self.init(fileURLWithPath: path, relativeTo: base)
    }
  }

  private func part(_ encoded: Bool, _ get: (URLComponents) -> String?) -> String? {
    guard let parts = URLComponents(url: self, resolvingAgainstBaseURL: true), let text = get(parts) else { return nil }
    return encoded ? text : text.removingPercentEncoding ?? text
  }
  public func user(percentEncoded: Bool = true) -> String? { return part(percentEncoded) { $0.percentEncodedUser } }
  public func password(percentEncoded: Bool = true) -> String? { return part(percentEncoded) { $0.percentEncodedPassword } }
  public func host(percentEncoded: Bool = true) -> String? { return part(percentEncoded) { $0.percentEncodedHost } }
  public func path(percentEncoded: Bool = true) -> String { return part(percentEncoded) { $0.percentEncodedPath } ?? "" }
  public func query(percentEncoded: Bool = true) -> String? { return part(percentEncoded) { $0.percentEncodedQuery } }
  public func fragment(percentEncoded: Bool = true) -> String? { return part(percentEncoded) { $0.percentEncodedFragment } }

  private static func place(_ directory: FileManager.SearchPathDirectory, _ domain: FileManager.SearchPathDomainMask = .userDomainMask) -> URL {
    return FileManager.default.urls(for: directory, in: domain).first ?? homeDirectory
  }
  public static var homeDirectory: URL { return FileManager.default.homeDirectoryForCurrentUser }
  public static var temporaryDirectory: URL { return FileManager.default.temporaryDirectory }
  public static var applicationDirectory: URL { return place(.applicationDirectory, .localDomainMask) }
  public static var libraryDirectory: URL { return place(.libraryDirectory) }
  public static var userDirectory: URL { return place(.userDirectory, .localDomainMask) }
  public static var documentsDirectory: URL { return place(.documentDirectory) }
  public static var desktopDirectory: URL { return place(.desktopDirectory) }
  public static var applicationSupportDirectory: URL { return place(.applicationSupportDirectory) }
  public static var downloadsDirectory: URL { return place(.downloadsDirectory) }
  public static var moviesDirectory: URL { return place(.moviesDirectory) }
  public static var musicDirectory: URL { return place(.musicDirectory) }
  public static var picturesDirectory: URL { return place(.picturesDirectory) }
  public static var sharedPublicDirectory: URL { return place(.sharedPublicDirectory) }
  public static var trashDirectory: URL { return place(.trashDirectory) }
  public static var cachesDirectory: URL { return place(.cachesDirectory) }
  public static func currentDirectory() -> URL { return URL(filePath: FileManager.default.currentDirectoryPath, directoryHint: .isDirectory) }
  public static func homeDirectory(forUser user: String) -> URL? { return FileManager.default.homeDirectory(forUser: user) }
}

extension UUID: Comparable {
  public static func < (a: UUID, b: UUID) -> Bool {
    return withUnsafeBytes(of: a.uuid) { x in withUnsafeBytes(of: b.uuid) { y in memcmp(x.baseAddress!, y.baseAddress!, 16) < 0 } }
  }
}

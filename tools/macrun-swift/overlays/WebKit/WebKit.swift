// mactowin's Swift overlay of WebKit: scripts whose results arrive as Swift results, or are waited for.
@_exported import WebKit
import Foundation
import Network

private func result(_ handler: ((Result<Any, Error>) -> Void)?) -> ((Any?, Error?) -> Void)? {
  guard let handler = handler else { return nil }
  return { value, error in handler(error.map { .failure($0) } ?? .success(value as Any)) }
}

extension WKWebView {
  public func evaluateJavaScript(_ javaScript: String, in frame: WKFrameInfo? = nil, in contentWorld: WKContentWorld,
                                 completionHandler: ((Result<Any, Error>) -> Void)? = nil) {
    __evaluateJavaScript(javaScript, inFrame: frame, in: contentWorld, completionHandler: result(completionHandler))
  }
  public func callAsyncJavaScript(_ functionBody: String, arguments: [String: Any] = [:], in frame: WKFrameInfo? = nil,
                                  in contentWorld: WKContentWorld, completionHandler: ((Result<Any, Error>) -> Void)? = nil) {
    __callAsyncJavaScript(functionBody, arguments: arguments, inFrame: frame, in: contentWorld, completionHandler: result(completionHandler))
  }
  public func evaluateJavaScript(_ javaScript: String, in frame: WKFrameInfo? = nil, contentWorld: WKContentWorld) async throws -> Any? {
    return try await withUnsafeThrowingContinuation { (done: UnsafeContinuation<Any?, Error>) in
      __evaluateJavaScript(javaScript, inFrame: frame, in: contentWorld) { value, error in
        if let error = error { done.resume(throwing: error) } else { done.resume(returning: value) }
      }
    }
  }
  public func callAsyncJavaScript(_ functionBody: String, arguments: [String: Any] = [:], in frame: WKFrameInfo? = nil,
                                  contentWorld: WKContentWorld) async throws -> Any? {
    return try await withUnsafeThrowingContinuation { (done: UnsafeContinuation<Any?, Error>) in
      __callAsyncJavaScript(functionBody, arguments: arguments, inFrame: frame, in: contentWorld) { value, error in
        if let error = error { done.resume(throwing: error) } else { done.resume(returning: value) }
      }
    }
  }
}

private nonisolated(unsafe) var proxies: [ObjectIdentifier: [ProxyConfiguration]] = [:]
extension WKWebsiteDataStore {
  public var proxyConfigurations: [ProxyConfiguration] {
    get { return proxies[ObjectIdentifier(self)] ?? [] }
    set { proxies[ObjectIdentifier(self)] = newValue }
  }
}

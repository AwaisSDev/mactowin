// mactowin's Swift overlay of AVFoundation: what is to be known of a recording, loaded when asked for.
@_exported import AVFoundation
import CoreMedia
import Foundation

open class AVAnyAsyncProperty: CustomStringConvertible, @unchecked Sendable {
  let key: String
  init(key: String) { self.key = key }
  open var description: String { return key }
}

open class AVPartialAsyncProperty<Root>: AVAnyAsyncProperty, @unchecked Sendable {
  public var backDeployedKey: String { return key }
}

public final class AVAsyncProperty<Root, Value>: AVPartialAsyncProperty<Root>, @unchecked Sendable {
  @frozen public enum Status: CustomStringConvertible {
    case notYetLoaded, loading, loaded(Value), failed(NSError)
    public var description: String {
      switch self {
      case .notYetLoaded: return "notYetLoaded"
      case .loading: return "loading"
      case .loaded(let value): return "loaded(\(value))"
      case .failed(let error): return "failed(\(error))"
      }
    }
  }
}

extension AVAsynchronousKeyValueLoading {
  private func known<T>(_ property: AVAsyncProperty<Self, T>) throws -> T {
    let object = self as! NSObject
    let value = object.value(forKey: property.key)
    if let value = value as? T { return value }
    if T.self == CMTime.self, let value = value as? NSValue {
      var time = CMTime()
      value.getValue(&time)
      return time as! T
    }
    throw NSError(domain: "AVFoundationErrorDomain", code: -11800, userInfo: [NSLocalizedDescriptionKey: "The operation could not be completed"])
  }
  public func status<T>(of property: AVAsyncProperty<Self, T>) -> AVAsyncProperty<Self, T>.Status {
    var error: NSError?
    switch statusOfValue(forKey: property.key, error: &error) {
    case .loaded:
      do { return .loaded(try known(property)) } catch { return .failed(error as NSError) }
    case .loading: return .loading
    case .failed, .cancelled: return .failed(error ?? NSError(domain: "AVFoundationErrorDomain", code: -11800))
    default: return .notYetLoaded
    }
  }
  public func value<T>(of property: AVAsyncProperty<Self, T>) throws -> T { return try known(property) }
  public func load<T>(_ property: AVAsyncProperty<Self, T>, isolation: isolated (any Actor)? = #isolation) async throws -> T {
    await withUnsafeContinuation { (done: UnsafeContinuation<Void, Never>) in
      loadValuesAsynchronously(forKeys: [property.key]) { done.resume() }
    }
    var error: NSError?
    if statusOfValue(forKey: property.key, error: &error) == .failed, let error = error { throw error }
    return try known(property)
  }
}

extension AVPartialAsyncProperty where Root: AVAsset {
  public static var duration: AVAsyncProperty<Root, CMTime> { return AVAsyncProperty(key: "duration") }
  public static var isPlayable: AVAsyncProperty<Root, Bool> { return AVAsyncProperty(key: "playable") }
  public static var isExportable: AVAsyncProperty<Root, Bool> { return AVAsyncProperty(key: "exportable") }
  public static var isReadable: AVAsyncProperty<Root, Bool> { return AVAsyncProperty(key: "readable") }
  public static var hasProtectedContent: AVAsyncProperty<Root, Bool> { return AVAsyncProperty(key: "hasProtectedContent") }
  public static var preferredRate: AVAsyncProperty<Root, Float> { return AVAsyncProperty(key: "preferredRate") }
  public static var preferredVolume: AVAsyncProperty<Root, Float> { return AVAsyncProperty(key: "preferredVolume") }
  public static var tracks: AVAsyncProperty<Root, [AVAssetTrack]> { return AVAsyncProperty(key: "tracks") }
  public static var metadata: AVAsyncProperty<Root, [AVMetadataItem]> { return AVAsyncProperty(key: "metadata") }
  public static var commonMetadata: AVAsyncProperty<Root, [AVMetadataItem]> { return AVAsyncProperty(key: "commonMetadata") }
  public static var availableMediaCharacteristicsWithMediaSelectionOptions: AVAsyncProperty<Root, [AVMediaCharacteristic]> {
    return AVAsyncProperty(key: "availableMediaCharacteristicsWithMediaSelectionOptions")
  }
}

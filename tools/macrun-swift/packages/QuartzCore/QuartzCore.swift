// maclayer's Swift overlay of QuartzCore: a transform as an object, and ranges of frame rates. MIT.
@_exported import QuartzCore
import Foundation

extension CATransform3D: _ObjectiveCBridgeable {
  public func _bridgeToObjectiveC() -> NSValue {
    var copy = self
    return NSValue(bytes: &copy, objCType: _getObjCTypeEncoding(CATransform3D.self))
  }
  public static func _forceBridgeFromObjectiveC(_ source: NSValue, result: inout CATransform3D?) {
    guard _conditionallyBridgeFromObjectiveC(source, result: &result) else { preconditionFailure("this NSValue holds no CATransform3D") }
  }
  @discardableResult
  public static func _conditionallyBridgeFromObjectiveC(_ source: NSValue, result: inout CATransform3D?) -> Bool {
    guard String(cString: source.objCType) == String(cString: _getObjCTypeEncoding(CATransform3D.self)) else {
      result = nil
      return false
    }
    var value = CATransform3D()
    source.getValue(&value)
    result = value
    return true
  }
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSValue?) -> CATransform3D {
    var result: CATransform3D?
    _forceBridgeFromObjectiveC(source!, result: &result)
    return result!
  }
}

extension CAFrameRateRange {
  public init(minimum: Float, maximum: Float, preferred: Float? = nil) {
    self = CAFrameRateRangeMake(minimum, maximum, preferred ?? 0)
  }
}

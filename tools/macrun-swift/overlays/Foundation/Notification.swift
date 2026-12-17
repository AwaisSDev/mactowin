// mactowin's Swift Foundation overlay: Notification, the value type Swift code sees for NSNotification.

@_exported import Foundation

public struct Notification: Hashable, CustomStringConvertible {
  public typealias Name = NSNotification.Name

  public var name: Name
  public var object: Any?
  public var userInfo: [AnyHashable: Any]?

  public init(name: Name, object: Any? = nil, userInfo: [AnyHashable: Any]? = nil) {
    self.name = name
    self.object = object
    self.userInfo = userInfo
  }

  public var description: String {
    return "name = \(name.rawValue), object = \(String(describing: object)), userInfo = \(String(describing: userInfo))"
  }

  public static func == (lhs: Notification, rhs: Notification) -> Bool {
    guard lhs.name == rhs.name else { return false }
    switch (lhs.object, rhs.object) {
    case (nil, nil): return true
    case let (a?, b?): return (a as AnyObject) === (b as AnyObject)
    default: return false
    }
  }

  public func hash(into hasher: inout Hasher) {
    hasher.combine(name)
  }
}

extension Notification: _ObjectiveCBridgeable {
  @_semantics("convertToObjectiveC")
  public func _bridgeToObjectiveC() -> NSNotification {
    return NSNotification(name: name, object: object, userInfo: userInfo)
  }

  public static func _forceBridgeFromObjectiveC(_ x: NSNotification, result: inout Notification?) {
    result = Notification(name: x.name, object: x.object, userInfo: x.userInfo)
  }

  public static func _conditionallyBridgeFromObjectiveC(_ x: NSNotification, result: inout Notification?) -> Bool {
    _forceBridgeFromObjectiveC(x, result: &result)
    return true
  }

  @_effects(readonly)
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSNotification?) -> Notification {
    var result: Notification?
    _forceBridgeFromObjectiveC(source!, result: &result)
    return result!
  }
}

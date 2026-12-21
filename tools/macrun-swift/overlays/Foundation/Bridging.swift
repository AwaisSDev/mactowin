// mactowin's Swift Foundation overlay: bridging between Swift and Objective-C values.
//
// macOS's Foundation framework includes a Swift layer that programs call by mangled name
// (String._bridgeToObjectiveC(), Dictionary._unconditionallyBridgeFromObjectiveC(_:), ...). This
// module, compiled as "Foundation" for arm64 macOS, provides that layer on top of mactowin's
// Objective-C Foundation. The public declarations follow Apple's, so the symbols are the same.
//
// The approach follows the Swift project's open-source Foundation overlay (Swift 5.3).

@_exported import Foundation   // the Clang module
@_spi(Foundation) import Swift

// MARK: - String

extension String {
  public init(_ cocoaString: NSString) {
    self = String(_cocoaString: cocoaString)
  }
}

extension String: _ObjectiveCBridgeable {
  @_semantics("convertToObjectiveC")
  public func _bridgeToObjectiveC() -> NSString {
    return unsafeBitCast(_bridgeToObjectiveCImpl(), to: NSString.self)
  }

  public static func _forceBridgeFromObjectiveC(_ x: NSString, result: inout String?) {
    result = String(x)
  }

  public static func _conditionallyBridgeFromObjectiveC(_ x: NSString, result: inout String?) -> Bool {
    self._forceBridgeFromObjectiveC(x, result: &result)
    return result != nil
  }

  @_effects(readonly)
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSString?) -> String {
    if _slowPath(source == nil) { return String() }
    return String(source!)
  }
}

extension Substring: _ObjectiveCBridgeable {
  @_semantics("convertToObjectiveC")
  public func _bridgeToObjectiveC() -> NSString {
    return String(self)._bridgeToObjectiveC()
  }

  public static func _forceBridgeFromObjectiveC(_ x: NSString, result: inout Substring?) {
    result = String(x)[...]
  }

  public static func _conditionallyBridgeFromObjectiveC(_ x: NSString, result: inout Substring?) -> Bool {
    self._forceBridgeFromObjectiveC(x, result: &result)
    return result != nil
  }

  @_effects(readonly)
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSString?) -> Substring {
    if _slowPath(source == nil) { return Substring() }
    return String(source!)[...]
  }
}

// NSObject's own conformances, which need String bridging.
extension NSObject: CustomStringConvertible {}
extension NSObject: CustomDebugStringConvertible {}

// Bridged types as format arguments: the Objective-C object (kept alive for the call, as autorelease would).
extension CVarArg where Self: _ObjectiveCBridgeable {
  /// Default implementation for bridgeable types.
  public var _cVarArgEncoding: [Int] {
    let object = self._bridgeToObjectiveC()
    _autorelease(object)
    return _encodeBitsAsWords(object)
  }
}

extension String: CVarArg {}
extension Array: CVarArg {}
extension Dictionary: CVarArg {}
extension Set: CVarArg {}

// MARK: - Array

extension Array: _ObjectiveCBridgeable {
  internal init(_cocoaArray: __shared NSArray) {
    self = Array(_immutableCocoaArray: _cocoaArray.copy() as AnyObject)
  }

  @_semantics("convertToObjectiveC")
  public func _bridgeToObjectiveC() -> NSArray {
    return unsafeBitCast(self._bridgeToObjectiveCImpl(), to: NSArray.self)
  }

  public static func _forceBridgeFromObjectiveC(_ source: NSArray, result: inout Array?) {
    if let native = Array._bridgeFromObjectiveCAdoptingNativeStorageOf(source) {
      result = native
      return
    }
    if _fastPath(_isBridgedVerbatimToObjectiveC(Element.self)) {
      result = Array(_cocoaArray: source)
      return
    }
    result = _arrayForceCast([AnyObject](_cocoaArray: source))
  }

  public static func _conditionallyBridgeFromObjectiveC(_ source: NSArray, result: inout Array?) -> Bool {
    result = _arrayConditionalCast([AnyObject](_cocoaArray: source))
    return result != nil
  }

  @_effects(readonly)
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSArray?) -> Array {
    if _slowPath(source == nil) { return Array() }
    if let native = Array._bridgeFromObjectiveCAdoptingNativeStorageOf(source!) {
      return native
    }
    if _fastPath(_isBridgedVerbatimToObjectiveC(Element.self)) {
      return Array(_cocoaArray: source!)
    }
    return _arrayForceCast([AnyObject](_cocoaArray: source!))
  }
}

// MARK: - Dictionary

extension Dictionary: _ObjectiveCBridgeable {
  @_semantics("convertToObjectiveC")
  public func _bridgeToObjectiveC() -> NSDictionary {
    return unsafeBitCast(_bridgeToObjectiveCImpl(), to: NSDictionary.self)
  }

  // An NSDictionary's entries, element by element, bridged with the runtime's dynamic casts.
  internal static func _entries(of d: NSDictionary) -> [(AnyObject, AnyObject)] {
    let keys = d.allKeys as NSArray
    var out: [(AnyObject, AnyObject)] = []
    out.reserveCapacity(keys.count)
    for i in 0..<keys.count {
      let k = keys.object(at: i) as AnyObject
      if let v = d.object(forKey: k) {
        out.append((k, v as AnyObject))
      }
    }
    return out
  }

  public static func _forceBridgeFromObjectiveC(_ d: NSDictionary, result: inout Dictionary?) {
    if let native = [Key: Value]._bridgeFromObjectiveCAdoptingNativeStorageOf(d as AnyObject) {
      result = native
      return
    }
    var built = [Key: Value](minimumCapacity: d.count)
    for (k, v) in _entries(of: d) {
      built[k as! Key] = (v as! Value)
    }
    result = built
  }

  public static func _conditionallyBridgeFromObjectiveC(_ d: NSDictionary, result: inout Dictionary?) -> Bool {
    if let native = [Key: Value]._bridgeFromObjectiveCAdoptingNativeStorageOf(d as AnyObject) {
      result = native
      return true
    }
    var built = [Key: Value](minimumCapacity: d.count)
    for (k, v) in _entries(of: d) {
      guard let key = k as? Key, let value = v as? Value else {
        result = nil
        return false
      }
      built[key] = value
    }
    result = built
    return true
  }

  @_effects(readonly)
  public static func _unconditionallyBridgeFromObjectiveC(_ d: NSDictionary?) -> Dictionary {
    guard let d = d else { return [:] }
    var result: Dictionary? = nil
    _forceBridgeFromObjectiveC(d, result: &result)
    return result!
  }
}

// MARK: - Set

extension Set: _ObjectiveCBridgeable {
  @_semantics("convertToObjectiveC")
  public func _bridgeToObjectiveC() -> NSSet {
    return unsafeBitCast(_bridgeToObjectiveCImpl(), to: NSSet.self)
  }

  public static func _forceBridgeFromObjectiveC(_ s: NSSet, result: inout Set?) {
    if let native = Set<Element>._bridgeFromObjectiveCAdoptingNativeStorageOf(s as AnyObject) {
      result = native
      return
    }
    let all = s.allObjects as NSArray
    var built = Set<Element>(minimumCapacity: all.count)
    for i in 0..<all.count {
      built.insert(all.object(at: i) as AnyObject as! Element)
    }
    result = built
  }

  public static func _conditionallyBridgeFromObjectiveC(_ s: NSSet, result: inout Set?) -> Bool {
    let all = s.allObjects as NSArray
    var built = Set<Element>(minimumCapacity: all.count)
    for i in 0..<all.count {
      guard let e = all.object(at: i) as AnyObject as? Element else {
        result = nil
        return false
      }
      built.insert(e)
    }
    result = built
    return true
  }

  @_effects(readonly)
  public static func _unconditionallyBridgeFromObjectiveC(_ s: NSSet?) -> Set {
    guard let s = s else { return Set() }
    var result: Set? = nil
    _forceBridgeFromObjectiveC(s, result: &result)
    return result!
  }
}

// MARK: - Errors

extension NSError: Error {
  @nonobjc public var _domain: String { return domain as String }
  @nonobjc public var _code: Int { return code }
  @nonobjc public var _userInfo: AnyObject? { return userInfo as NSDictionary }
  @nonobjc public func _getEmbeddedNSError() -> AnyObject? { return self }
}

// The Swift runtime looks this conformance up by name to treat an NSError as an Error.
extension CFError: Error {
  public var _domain: String { return unsafeBitCast(self, to: NSError.self).domain }
  public var _code: Int { return unsafeBitCast(self, to: NSError.self).code }
  public var _userInfo: AnyObject? { return unsafeBitCast(self, to: NSError.self).userInfo as NSDictionary }
  public func _getEmbeddedNSError() -> AnyObject? { return self }
}

internal enum _GenericObjCError: Error {
  case nilError
}

public func _convertNSErrorToError(_ error: NSError?) -> Error {
  if let error = error {
    return error
  }
  return _GenericObjCError.nilError
}

public func _convertErrorToNSError(_ error: Error) -> NSError {
  return unsafeDowncast(_bridgeErrorToNSError(error), to: NSError.self)
}

// MARK: - AnyHashable (dictionary keys and set elements of unknown type)

extension AnyHashable: _ObjectiveCBridgeable {
  public func _bridgeToObjectiveC() -> NSObject {
    return unsafeBitCast(_bridgeAnythingToObjectiveC(base), to: NSObject.self)
  }

  public static func _forceBridgeFromObjectiveC(_ x: NSObject, result: inout AnyHashable?) {
    result = AnyHashable(x)
  }

  public static func _conditionallyBridgeFromObjectiveC(_ x: NSObject, result: inout AnyHashable?) -> Bool {
    self._forceBridgeFromObjectiveC(x, result: &result)
    return result != nil
  }

  @_effects(readonly)
  public static func _unconditionallyBridgeFromObjectiveC(_ source: NSObject?) -> AnyHashable {
    var result: AnyHashable?
    _forceBridgeFromObjectiveC(source!, result: &result)
    return result!
  }
}

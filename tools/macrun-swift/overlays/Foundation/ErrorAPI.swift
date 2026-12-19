// mactowin's Swift Foundation overlay: the error protocols (LocalizedError, RecoverableError,
// CustomNSError), Error.localizedDescription and the user info the Swift runtime asks for when it
// turns a Swift error into an NSError.
//
// From the Swift project's Foundation overlay (Swift 5.3), NSError.swift:
// Copyright (c) 2014 - 2020 Apple Inc. and the Swift project authors
// Licensed under Apache License v2.0 with Runtime Library Exception (https://swift.org/LICENSE.txt).
// Changes for mactowin are marked "mactowin:".

@_exported import Foundation

public typealias NSErrorPointer = AutoreleasingUnsafeMutablePointer<NSError?>?

public typealias ErrorPointer = NSErrorPointer

/// Describes an error that provides localized messages describing why
/// an error occurred and provides more information about the error.
public protocol LocalizedError : Error {
  var errorDescription: String? { get }
  var failureReason: String? { get }
  var recoverySuggestion: String? { get }
  var helpAnchor: String? { get }
}

public extension LocalizedError {
  var errorDescription: String? { return nil }
  var failureReason: String? { return nil }
  var recoverySuggestion: String? { return nil }
  var helpAnchor: String? { return nil }
}

/// Describes an error that may be recoverable by presenting several
/// potential recovery options to the user.
public protocol RecoverableError : Error {
  var recoveryOptions: [String] { get }

  func attemptRecovery(optionIndex recoveryOptionIndex: Int,
                       resultHandler handler: @escaping (_ recovered: Bool) -> Void)

  func attemptRecovery(optionIndex recoveryOptionIndex: Int) -> Bool
}

public extension RecoverableError {
  func attemptRecovery(optionIndex recoveryOptionIndex: Int,
                       resultHandler handler: @escaping (_ recovered: Bool) -> Void) {
    handler(attemptRecovery(optionIndex: recoveryOptionIndex))
  }
}

/// Describes an error type that specifically provides a domain, code,
/// and user-info dictionary.
public protocol CustomNSError : Error {
  static var errorDomain: String { get }
  var errorCode: Int { get }
  var errorUserInfo: [String : Any] { get }
}

public extension CustomNSError {
  static var errorDomain: String {
    return String(reflecting: self)
  }

  var errorCode: Int {
    return _getDefaultErrorCode(self)
  }

  var errorUserInfo: [String : Any] {
    return [:]
  }
}

func unsafeBinaryIntegerToInt<T: BinaryInteger>(_ value: T) -> Int {
  if T.isSigned {
    return numericCast(value)
  }
  let uintValue: UInt = numericCast(value)
  return Int(bitPattern: uintValue)
}

func unsafeBinaryIntegerFromInt<T: BinaryInteger>(_ value: Int) -> T {
  if T.isSigned {
    return numericCast(value)
  }
  let uintValue = UInt(bitPattern: value)
  return numericCast(uintValue)
}

extension CustomNSError
    where Self: RawRepresentable, Self.RawValue: FixedWidthInteger {
  public var errorCode: Int {
    return unsafeBinaryIntegerToInt(self.rawValue)
  }
}

public extension Error where Self : CustomNSError {
  var _domain: String { return Self.errorDomain }
  var _code: Int { return self.errorCode }
}

public extension Error where Self: CustomNSError, Self: RawRepresentable,
    Self.RawValue: FixedWidthInteger {
  var _code: Int { return self.errorCode }
}

public extension Error {
  var localizedDescription: String {
    return (self as NSError).localizedDescription
  }
}

// mactowin: macOS fills these in lazily through NSError's user-info value providers; mactowin
// computes them when the error is bridged (Apple's fallback for systems without providers).
public func _getErrorDefaultUserInfo<T: Error>(_ error: T)
  -> AnyObject? {
  var result: [String : Any]

  if let customNSError = error as? CustomNSError {
    result = customNSError.errorUserInfo
  } else {
    result = [:]
  }

  if let localizedError = error as? LocalizedError {
    if let description = localizedError.errorDescription {
      result[NSLocalizedDescriptionKey] = description
    }
    if let reason = localizedError.failureReason {
      result[NSLocalizedFailureReasonErrorKey] = reason
    }
    if let suggestion = localizedError.recoverySuggestion {
      result[NSLocalizedRecoverySuggestionErrorKey] = suggestion
    }
    if let helpAnchor = localizedError.helpAnchor {
      result[NSHelpAnchorErrorKey] = helpAnchor
    }
  }

  if let recoverableError = error as? RecoverableError {
    result[NSLocalizedRecoveryOptionsErrorKey] = recoverableError.recoveryOptions
  }

  return result as AnyObject
}

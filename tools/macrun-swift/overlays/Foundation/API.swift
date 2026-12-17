// mactowin's Swift Foundation overlay: Swift-only API that Apple's Foundation overlay adds.

@_exported import Foundation

// MARK: - Formatting

public func NSLog(_ format: String, _ args: CVarArg...) {
  withVaList(args) { NSLogv(format, $0) }
}

extension String {
  public init(format: String, _ arguments: CVarArg...) {
    self = withVaList(arguments) { String(NSString(format: format, arguments: $0)) }
  }

  public init(format: String, arguments: [CVarArg]) {
    self = withVaList(arguments) { String(NSString(format: format, arguments: $0)) }
  }
}

// MARK: - Subscripts on Objective-C collections

extension NSDictionary {
  @objc
  public subscript(key: Any) -> Any? {
    @objc(__swift_objectForKeyedSubscript:)
    get { return self.object(forKey: key) }
  }
}

extension NSArray {
  @nonobjc
  public subscript(index: Int) -> Any {
    return self.object(at: index)
  }
}

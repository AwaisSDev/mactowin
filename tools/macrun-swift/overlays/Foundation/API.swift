// mactowin's Swift Foundation overlay: Swift-only API that Apple's Foundation overlay adds.

@_exported import Foundation

// MARK: - Formatting

public func NSLog(_ format: String, _ args: CVarArg...) {
  withVaList(args) { NSLogv(format, $0) }
}

// MARK: - Subscripts on Objective-C collections

extension NSArray {
  @nonobjc
  public subscript(index: Int) -> Any {
    return self.object(at: index)
  }
}

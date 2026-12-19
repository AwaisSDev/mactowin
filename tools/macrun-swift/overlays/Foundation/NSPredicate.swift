// mactowin's Swift Foundation overlay: NSPredicate(format:).
//
// From the Swift project's Foundation overlay (Swift 5.3):
// Copyright (c) 2014 - 2020 Apple Inc. and the Swift project authors
// Licensed under Apache License v2.0 with Runtime Library Exception (https://swift.org/LICENSE.txt).
// Changes for mactowin are marked "mactowin:".

@_exported import Foundation // Clang module

extension NSPredicate {
  // + (NSPredicate *)predicateWithFormat:(NSString *)predicateFormat, ...;
  public
  convenience init(format predicateFormat: __shared String, _ args: CVarArg...) {
    let va_args = getVaList(args)
    self.init(format: predicateFormat, arguments: va_args)
  }
}

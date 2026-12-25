// maclayer's Swift Foundation overlay: FileManager, UndoManager and Progress.
//
// From the Swift project's Foundation overlay (Swift 5.3):
// Copyright (c) 2014 - 2020 Apple Inc. and the Swift project authors
// Licensed under Apache License v2.0 with Runtime Library Exception (https://swift.org/LICENSE.txt).
// Changes for maclayer are marked "maclayer:".

@_exported import Foundation // Clang module
@_implementationOnly import _SwiftFoundationOverlayShims

extension FileManager {
    /*
     renamed syntax should be:
     public func replaceItem(at originalItemURL: URL, withItemAt newItemURL: URL, backupItemName: String? = nil, options : FileManager.ItemReplacementOptions = []) throws -> URL?
    */
    
    @available(*, deprecated, renamed:"replaceItemAt(_:withItemAt:backupItemName:options:)")
    public func replaceItemAtURL(originalItemURL: NSURL, withItemAtURL newItemURL: NSURL, backupItemName: String? = nil, options: FileManager.ItemReplacementOptions = []) throws -> NSURL? {
        var error: NSError? = nil
        guard let result = __NSFileManagerReplaceItemAtURL(self, originalItemURL as URL, newItemURL as URL, backupItemName, options, &error) else { throw error! }
        return result as NSURL
    }

    @available(swift, obsoleted: 4)
    @available(macOS 10.6, iOS 4.0, *)
    public func replaceItemAt(_ originalItemURL: URL, withItemAt newItemURL: URL, backupItemName: String? = nil, options: FileManager.ItemReplacementOptions = []) throws -> NSURL? {
        var error: NSError?
        guard let result = __NSFileManagerReplaceItemAtURL(self, originalItemURL, newItemURL , backupItemName, options, &error) else { throw error! }
        return result as NSURL
    }
    
    @available(swift, introduced: 4)
    @available(macOS 10.6, iOS 4.0, *)
    public func replaceItemAt(_ originalItemURL: URL, withItemAt newItemURL: URL, backupItemName: String? = nil, options: FileManager.ItemReplacementOptions = []) throws -> URL? {
        var error: NSError?
        guard let result = __NSFileManagerReplaceItemAtURL(self, originalItemURL, newItemURL , backupItemName, options, &error) else { throw error! }
        return result
    }

    @available(macOS 10.6, iOS 4.0, *)
    @nonobjc
    public func enumerator(at url: URL, includingPropertiesForKeys keys: [URLResourceKey]?, options mask: FileManager.DirectoryEnumerationOptions = [], errorHandler handler: ((URL, Error) -> Bool)? = nil) -> FileManager.DirectoryEnumerator? {
        return __NSFileManagerEnumeratorAtURL(self, url, keys, mask, { (url, error) in
            var errorResult = true
            if let h = handler {
                errorResult = h(url, error)
            }
            return errorResult
        })
    }
}

@_implementationOnly import _SwiftFoundationOverlayShims

extension UndoManager {
  @available(*, unavailable, renamed: "registerUndo(withTarget:handler:)")
  public func registerUndoWithTarget<TargetType : AnyObject>(_ target: TargetType, handler: (TargetType) -> Void) {
    fatalError("This API has been renamed")
  }

  @available(macOS 10.11, iOS 9.0, *)
  public func registerUndo<TargetType : AnyObject>(withTarget target: TargetType, handler: @escaping (TargetType) -> Void) {
    __NSUndoManagerRegisterWithTargetHandler( self, target) { internalTarget in
      handler(internalTarget as! TargetType)
    }
  }
}


extension Progress {
    @available(macOS 10.13, iOS 11.0, watchOS 4.0, tvOS 11.0, *)
    public var estimatedTimeRemaining: TimeInterval? {
        get {
            guard let v = self.__estimatedTimeRemaining else { return nil }
            return v.doubleValue
        }
        set {
            guard let nv = newValue else {
                self.__estimatedTimeRemaining = nil
                return
            }
            let v = NSNumber(value: nv)
            self.__estimatedTimeRemaining = v
        }
    }
    
    @available(macOS 10.13, iOS 11.0, watchOS 4.0, tvOS 11.0, *)
    public var throughput: Int? {
        get {
            guard let v = self.__throughput else { return nil }
            return v.intValue
        }
        set {
            guard let nv = newValue else {
                self.__throughput = nil
                return
            }
            let v = NSNumber(value: nv)
            self.__throughput = v
        }
    }
    
    @available(macOS 10.13, iOS 11.0, watchOS 4.0, tvOS 11.0, *)
    public var fileTotalCount: Int? {
        get {
            guard let v = self.__fileTotalCount else { return nil }
            return v.intValue
        }
        set {
            guard let nv = newValue else {
                self.__fileTotalCount = nil
                return
            }
            let v = NSNumber(value: nv)
            self.__fileTotalCount = v
        }
    }
    
    @available(macOS 10.13, iOS 11.0, watchOS 4.0, tvOS 11.0, *)
    public var fileCompletedCount: Int? {
        get {
            guard let v = self.__fileCompletedCount else { return nil }
            return v.intValue
        }
        set {
            guard let nv = newValue else {
                self.__fileCompletedCount = nil
                return
            }
            let v = NSNumber(value: nv)
            self.__fileCompletedCount = v
        }
    }
    
    public func performAsCurrent<ReturnType>(withPendingUnitCount unitCount: Int64, using work: () throws -> ReturnType) rethrows -> ReturnType {
        becomeCurrent(withPendingUnitCount: unitCount)
        defer { resignCurrent() }
        return try work()
    }
}

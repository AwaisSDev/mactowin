// maclayer's Swift Foundation overlay: DispatchData's DataProtocol conformance.
//
// From the Swift project's Foundation overlay (Swift 5.3):
// Copyright (c) 2014 - 2020 Apple Inc. and the Swift project authors
// Licensed under Apache License v2.0 with Runtime Library Exception (https://swift.org/LICENSE.txt).
// Changes for maclayer are marked "maclayer:".

@_exported import Foundation
import Dispatch

extension DispatchData : DataProtocol {
    public struct Region : DataProtocol, ContiguousBytes {
        internal let bytes: UnsafeBufferPointer<UInt8>
        internal let index: DispatchData.Index
        internal let owner: DispatchData
        internal init(bytes: UnsafeBufferPointer<UInt8>, index: DispatchData.Index, owner: DispatchData) {
            self.bytes = bytes
            self.index = index
            self.owner = owner
        }

        public var regions: CollectionOfOne<Region> {
            return CollectionOfOne(self)
        }

        public subscript(position: DispatchData.Index) -> UInt8 {
            precondition(index <= position && position <= index + bytes.count)
            return bytes[position - index]
        }

        public var startIndex: DispatchData.Index {
            return index
        }

        public var endIndex: DispatchData.Index {
            return index + bytes.count
        }

        public func withUnsafeBytes<ResultType>(_ body: (UnsafeRawBufferPointer) throws -> ResultType) rethrows -> ResultType {
            return try body(UnsafeRawBufferPointer(bytes))
        }
    }

    public var regions: [Region] {
        var regions = [Region]()
        enumerateBytes { (bytes, index, stop) in
            regions.append(Region(bytes: bytes, index: index, owner: self))
        }
        return regions
    }
}

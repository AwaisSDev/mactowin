// mactowin's Swift overlay of CoreFoundation: its objects compare and hash as CoreFoundation says.
@_exported import CoreFoundation
@_exported import Darwin

@_silgen_name("CFEqual")
private func CFEqual(_ a: UnsafeRawPointer, _ b: UnsafeRawPointer) -> UInt8
@_silgen_name("CFHash")
private func CFHash(_ a: UnsafeRawPointer) -> UInt

public protocol _CFObject: AnyObject, Hashable {}

private func pointer<T: AnyObject>(_ object: T) -> UnsafeRawPointer { return UnsafeRawPointer(Unmanaged.passUnretained(object).toOpaque()) }

extension _CFObject {
  public var hashValue: Int { return Int(bitPattern: CFHash(pointer(self))) }
  public func hash(into hasher: inout Hasher) { hasher.combine(hashValue) }
  public static func == (left: Self, right: Self) -> Bool { return CFEqual(pointer(left), pointer(right)) != 0 }
}

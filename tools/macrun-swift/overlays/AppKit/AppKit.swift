// mactowin's Swift overlay of AppKit: what Apple's adds in Swift to the Objective-C classes.
@_exported import AppKit
import Dispatch
import Foundation

extension IndexPath {
  public init(item: Int, section: Int) { self.init(indexes: [section, item]) }
  public var item: Int {
    get { return self[1] }
    set { self[1] = newValue }
  }
  public var section: Int {
    get { return self[0] }
    set { self[0] = newValue }
  }
}

extension CGRect {
  public func fill(using operation: NSCompositingOperation = .sourceOver) { __NSRectFillUsingOperation(self, operation) }
  public func frame(withWidth width: CGFloat = 1, using operation: NSCompositingOperation = .sourceOver) {
    __NSFrameRectWithWidthUsingOperation(self, width, operation)
  }
  public func clip() { __NSRectClip(self) }
}

extension NSAnimationEffect {
  private final class Completion {
    let run: () -> Void
    init(_ run: @escaping () -> Void) { self.run = run }
  }
  /// The puff of smoke is not shown; what follows it happens.
  public func show(centeredAt centerLocation: NSPoint, size: NSSize, completionHandler: @escaping () -> Void = {}) {
    DispatchQueue.main.async(execute: completionHandler)
  }
}

extension NSSound {
  public static func beep() { __NSBeep() }
}

extension NSEvent {
  public struct SpecialKey: RawRepresentable, Equatable, Hashable {
    public let rawValue: Int
    public init(rawValue: Int) { self.rawValue = rawValue }
    public var unicodeScalar: Unicode.Scalar { return Unicode.Scalar(UInt32(rawValue))! }

    public static let upArrow = SpecialKey(rawValue: 0xF700)
    public static let downArrow = SpecialKey(rawValue: 0xF701)
    public static let leftArrow = SpecialKey(rawValue: 0xF702)
    public static let rightArrow = SpecialKey(rawValue: 0xF703)
    public static let f1 = SpecialKey(rawValue: 0xF704)
    public static let f2 = SpecialKey(rawValue: 0xF705)
    public static let f3 = SpecialKey(rawValue: 0xF706)
    public static let f4 = SpecialKey(rawValue: 0xF707)
    public static let f5 = SpecialKey(rawValue: 0xF708)
    public static let f6 = SpecialKey(rawValue: 0xF709)
    public static let f7 = SpecialKey(rawValue: 0xF70A)
    public static let f8 = SpecialKey(rawValue: 0xF70B)
    public static let f9 = SpecialKey(rawValue: 0xF70C)
    public static let f10 = SpecialKey(rawValue: 0xF70D)
    public static let f11 = SpecialKey(rawValue: 0xF70E)
    public static let f12 = SpecialKey(rawValue: 0xF70F)
    public static let insert = SpecialKey(rawValue: 0xF727)
    public static let deleteForward = SpecialKey(rawValue: 0xF728)
    public static let home = SpecialKey(rawValue: 0xF729)
    public static let begin = SpecialKey(rawValue: 0xF72A)
    public static let end = SpecialKey(rawValue: 0xF72B)
    public static let pageUp = SpecialKey(rawValue: 0xF72C)
    public static let pageDown = SpecialKey(rawValue: 0xF72D)
    public static let printScreen = SpecialKey(rawValue: 0xF72E)
    public static let scrollLock = SpecialKey(rawValue: 0xF72F)
    public static let pause = SpecialKey(rawValue: 0xF730)
    public static let help = SpecialKey(rawValue: 0xF746)
    public static let enter = SpecialKey(rawValue: 0x03)
    public static let backspace = SpecialKey(rawValue: 0x08)
    public static let tab = SpecialKey(rawValue: 0x09)
    public static let newline = SpecialKey(rawValue: 0x0A)
    public static let formFeed = SpecialKey(rawValue: 0x0C)
    public static let carriageReturn = SpecialKey(rawValue: 0x0D)
    public static let backTab = SpecialKey(rawValue: 0x19)
    public static let delete = SpecialKey(rawValue: 0x7F)
    public static let lineSeparator = SpecialKey(rawValue: 0x2028)
    public static let paragraphSeparator = SpecialKey(rawValue: 0x2029)
  }

  /// The key, when it is one without a character of its own.
  open var specialKey: SpecialKey? {
    guard let text = charactersIgnoringModifiers, let c = text.unicodeScalars.first, text.unicodeScalars.count == 1 else { return nil }
    switch c.value {
    case 0xF700...0xF747, 0x03, 0x08, 0x09, 0x0A, 0x0C, 0x0D, 0x19, 0x7F, 0x2028, 0x2029: return SpecialKey(rawValue: Int(c.value))
    default: return nil
    }
  }
}

// ---- names inside Foundation's classes

extension NSString { public typealias DrawingOptions = NSStringDrawingOptions }

extension NSAttributedString {
  public typealias DocumentType = NSAttributedStringDocumentType
  public typealias DocumentAttributeKey = NSAttributedStringDocumentAttributeKey
  public typealias DocumentReadingOptionKey = NSAttributedStringDocumentReadingOptionKey
}

public func NSApplicationMain(_ argc: Int32, _ argv: UnsafeMutablePointer<UnsafeMutablePointer<CChar>?>) -> Int32 {
  return argv.withMemoryRebound(to: UnsafePointer<CChar>.self, capacity: Int(argc) + 1) { __NSApplicationMain(argc, $0) }
}

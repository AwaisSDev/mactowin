// mactowin's CoreGraphics overlay: the Swift-only API Apple's CoreGraphics overlay adds (names as
// Apple's, so compiled programs bind to the same symbols).

@_exported import CoreGraphics

// MARK: - Geometry

extension CGPoint {
  @_transparent public init(x: Int, y: Int) { self.init(x: CGFloat(x), y: CGFloat(y)) }
  @_transparent public init(x: Double, y: Double) { self.init(x: CGFloat(x), y: CGFloat(y)) }
}

extension CGPoint: Equatable {
  @_transparent public static func == (lhs: CGPoint, rhs: CGPoint) -> Bool {
    return lhs.x == rhs.x && lhs.y == rhs.y
  }
}

extension CGPoint: CustomDebugStringConvertible {
  public var debugDescription: String { return "(\(x), \(y))" }
}

extension CGSize {
  @_transparent public init(width: Int, height: Int) { self.init(width: CGFloat(width), height: CGFloat(height)) }
  @_transparent public init(width: Double, height: Double) { self.init(width: CGFloat(width), height: CGFloat(height)) }
}

extension CGSize: Equatable {
  @_transparent public static func == (lhs: CGSize, rhs: CGSize) -> Bool {
    return lhs.width == rhs.width && lhs.height == rhs.height
  }
}

extension CGSize: CustomDebugStringConvertible {
  public var debugDescription: String { return "(\(width), \(height))" }
}

extension CGVector {
  @_transparent public init(dx: Int, dy: Int) { self.init(dx: CGFloat(dx), dy: CGFloat(dy)) }
}

extension CGRect {
  @_transparent public init(x: CGFloat, y: CGFloat, width: CGFloat, height: CGFloat) {
    self.init(origin: CGPoint(x: x, y: y), size: CGSize(width: width, height: height))
  }
  @_transparent public init(x: Double, y: Double, width: Double, height: Double) {
    self.init(x: CGFloat(x), y: CGFloat(y), width: CGFloat(width), height: CGFloat(height))
  }
  @_transparent public init(x: Int, y: Int, width: Int, height: Int) {
    self.init(x: CGFloat(x), y: CGFloat(y), width: CGFloat(width), height: CGFloat(height))
  }
}

extension CGRect: Equatable {
  @_transparent public static func == (lhs: CGRect, rhs: CGRect) -> Bool {
    return lhs.origin == rhs.origin && lhs.size == rhs.size
  }
}

extension CGRect: CustomDebugStringConvertible {
  public var debugDescription: String { return "(\(origin.x), \(origin.y), \(size.width), \(size.height))" }
}

extension CGAffineTransform: Equatable {
  public static func == (lhs: CGAffineTransform, rhs: CGAffineTransform) -> Bool {
    return lhs.a == rhs.a && lhs.b == rhs.b && lhs.c == rhs.c && lhs.d == rhs.d && lhs.tx == rhs.tx && lhs.ty == rhs.ty
  }
}

// MARK: - Paths

public enum CGPathFillRule: Int {
  case winding, evenOdd
}

extension CGMutablePath {
  public func move(to point: CGPoint, transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathMoveToPoint(self, &t, point.x, point.y)
  }

  public func addLine(to point: CGPoint, transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathAddLineToPoint(self, &t, point.x, point.y)
  }

  public func addRect(_ rect: CGRect, transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathAddRect(self, &t, rect)
  }

  public func addEllipse(in rect: CGRect, transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathAddEllipseInRect(self, &t, rect)
  }
}

// MARK: - Contexts

extension CGContext {
  public func move(to point: CGPoint) {
    __CGContextMoveToPoint(self, point.x, point.y)
  }

  public func addLine(to point: CGPoint) {
    __CGContextAddLineToPoint(self, point.x, point.y)
  }

  public func addCurve(to end: CGPoint, control1: CGPoint, control2: CGPoint) {
    __CGContextAddCurveToPoint(self, control1.x, control1.y, control2.x, control2.y, end.x, end.y)
  }

  public func addArc(center: CGPoint, radius: CGFloat, startAngle: CGFloat, endAngle: CGFloat, clockwise: Bool) {
    __CGContextAddArc(self, center.x, center.y, radius, startAngle, endAngle, clockwise ? 1 : 0)
  }

  public func fillPath(using rule: CGPathFillRule = .winding) {
    __CGContextFillPath(self)
  }

  public var textPosition: CGPoint {
    get { return __CGContextGetTextPosition(self) }
    set { __CGContextSetTextPosition(self, newValue.x, newValue.y) }
  }
}

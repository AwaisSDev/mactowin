// mactowin's CoreGraphics overlay: the Swift-only API Apple's CoreGraphics overlay adds (names as
// Apple's, so compiled programs bind to the same symbols).

@_exported import CoreGraphics
@_exported import CoreFoundation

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

  public func addPath(_ path: CGPath, transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathAddPath(self, &t, path)
  }

  public func addLines(between points: [CGPoint], transform: CGAffineTransform = .identity) {
    for (i, p) in points.enumerated() {
      if i == 0 { move(to: p, transform: transform) } else { addLine(to: p, transform: transform) }
    }
  }

  public func addRects(_ rects: [CGRect], transform: CGAffineTransform = .identity) {
    for r in rects { addRect(r, transform: transform) }
  }

  public func addArc(tangent1End: CGPoint, tangent2End: CGPoint, radius: CGFloat, transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathAddArcToPoint(self, &t, tangent1End.x, tangent1End.y, tangent2End.x, tangent2End.y, radius)
  }

  public func addArc(center: CGPoint, radius: CGFloat, startAngle: CGFloat, endAngle: CGFloat, clockwise: Bool,
                     transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathAddArc(self, &t, center.x, center.y, radius, startAngle, endAngle, clockwise)
  }

  public func addCurve(to end: CGPoint, control1: CGPoint, control2: CGPoint, transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathAddCurveToPoint(self, &t, control1.x, control1.y, control2.x, control2.y, end.x, end.y)
  }

  public func addQuadCurve(to end: CGPoint, control: CGPoint, transform: CGAffineTransform = .identity) {
    var t = transform
    __CGPathAddQuadCurveToPoint(self, &t, control.x, control.y, end.x, end.y)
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
    if rule == .evenOdd { __CGContextEOFillPath(self) } else { __CGContextFillPath(self) }
  }

  public func clip(using rule: CGPathFillRule = .winding) {
    if rule == .evenOdd { __CGContextEOClip(self) } else { __CGContextClip(self) }
  }

  public func setLineDash(phase: CGFloat, lengths: [CGFloat]) {
    __CGContextSetLineDash(self, phase, lengths, lengths.count)
  }

  public func draw(_ image: CGImage, in rect: CGRect, byTiling: Bool = false) {
    if byTiling { __CGContextDrawTiledImage(self, rect, image) } else { __CGContextDrawImage(self, rect, image) }
  }

  public func addArc(tangent1End: CGPoint, tangent2End: CGPoint, radius: CGFloat) {
    __CGContextAddArcToPoint(self, tangent1End.x, tangent1End.y, tangent2End.x, tangent2End.y, radius)
  }

  public func addQuadCurve(to end: CGPoint, control: CGPoint) {
    __CGContextAddQuadCurveToPoint(self, control.x, control.y, end.x, end.y)
  }

  public func addLines(between points: [CGPoint]) {
    for (i, p) in points.enumerated() {
      if i == 0 { move(to: p) } else { addLine(to: p) }
    }
  }

  public var textPosition: CGPoint {
    get { return __CGContextGetTextPosition(self) }
    set { __CGContextSetTextPosition(self, newValue.x, newValue.y) }
  }
}

// MARK: - Colors

extension CGColor {
  public class var white: CGColor { return CGColor(gray: 1, alpha: 1) }
  public class var black: CGColor { return CGColor(gray: 0, alpha: 1) }
  public class var clear: CGColor { return CGColor(gray: 0, alpha: 0) }
}

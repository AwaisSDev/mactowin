// Shape and layering APIs in SwiftUI's spelling.
// SPDX-License-Identifier: MIT
import SwiftCrossUI
import Foundation

public enum RoundedCornerStyle: Sendable { case circular, continuous }

extension RoundedRectangle {
    public init(cornerRadius: Double, style: RoundedCornerStyle) {
        self.init(cornerRadius: cornerRadius)
    }
    public init(cornerSize: CGSize, style: RoundedCornerStyle = .continuous) {
        self.init(cornerRadius: Double(cornerSize.width))
    }
}

public typealias LineCap = StrokeCap

extension StrokeStyle {
    /// SwiftUI spelling: StrokeStyle(lineWidth:lineCap:lineJoin:dash:)
    public init(lineWidth: Double = 1, lineCap: StrokeCap = .butt, lineJoin: Any? = nil, miterLimit: Double = 10,
                dash: [Double] = [], dashPhase: Double = 0) {
        self.init(width: lineWidth, cap: lineCap)
    }
}

extension Shape {
    /// Partial shapes (progress rings) are drawn complete on Windows for now.
    public func trim(from start: Double = 0, to end: Double = 1) -> Self { self }
    public func stroke(_ color: Color, lineWidth: Double, antialiased: Bool) -> some StyledShape {
        stroke(color, style: StrokeStyle(width: lineWidth))
    }
    public func strokeBorder(_ color: Color, lineWidth: Double = 1) -> some StyledShape {
        stroke(color, style: StrokeStyle(width: lineWidth))
    }
}

extension View {
    /// SwiftUI's non-builder overlay: `.overlay(RoundedRectangle(...).stroke(...))`.
    public func overlay<V: View>(_ overlay: V, alignment: Alignment = .center) -> some View {
        self.overlay(alignment: alignment) { overlay }
    }

    public func border(_ color: Color, width: Double = 1) -> some View {
        self.overlay(alignment: .center) { Rectangle().stroke(color, style: StrokeStyle(width: width)) }
    }

    public func mask<M: View>(_ mask: M) -> some View { self }
    public func mask<M: View>(alignment: Alignment = .center, @ViewBuilder _ mask: () -> M) -> some View { self }
    public func compositingGroup() -> some View { self }
    public func drawingGroup() -> some View { self }
    public func brightness(_ amount: Double) -> some View { self }
    public func saturation(_ amount: Double) -> some View { self }
    public func grayscale(_ amount: Double) -> some View { self }
    public func hueRotation(_ angle: Angle) -> some View { self }
    public func zIndex(_ value: Double) -> some View { self }
}

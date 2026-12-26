// maclayer's SwiftUI: what programs of other years use: replaced since (PresentationMode, builders with other labels), or new.
// After Apple's public documentation. MIT.
public import CoreGraphics

// MARK: - PresentationMode, before there was DismissAction

@available(OpenSwiftUI_v1_0, *)
public struct PresentationMode {
    public internal(set) var isPresented: Bool

    public mutating func dismiss() { isPresented = false }
}

@available(*, unavailable)
extension PresentationMode: Sendable {}

@available(OpenSwiftUI_v1_0, *)
extension EnvironmentValues {
    public var presentationMode: Binding<PresentationMode> {
        let shown = isPresented, leave = dismiss
        return Binding(get: { PresentationMode(isPresented: shown) }, set: { mode in
            guard !mode.isPresented else { return }
            MainActor.assumeIsolated { leave() }
        })
    }
}

// MARK: - The size of rows in sidebars (System Settings, Appearance)

@available(OpenSwiftUI_v2_0, *)
public enum SidebarRowSize: Hashable, Sendable {
    case small
    case medium
    case large
}

private struct SidebarRowSizeKey: EnvironmentKey {
    static let defaultValue = SidebarRowSize.medium
}

@available(OpenSwiftUI_v2_0, *)
extension EnvironmentValues {
    public var sidebarRowSize: SidebarRowSize {
        get { self[SidebarRowSizeKey.self] }
        set { self[SidebarRowSizeKey.self] = newValue }
    }
}

// MARK: - Styles

@available(OpenSwiftUI_v5_0, *)
public struct LinkShapeStyle: ShapeStyle {
    public init() {}

    public func _apply(to shape: inout _ShapeStyle_Shape) {
        Color(red: 0, green: 0.408, blue: 0.855)._apply(to: &shape)
    }

    public static func _apply(to type: inout _ShapeStyle_ShapeType) { Color._apply(to: &type) }
}

@available(OpenSwiftUI_v5_0, *)
extension ShapeStyle where Self == LinkShapeStyle {
    public static var link: LinkShapeStyle { .init() }
}

// MARK: - Views

@available(OpenSwiftUI_v1_0, *)
extension View {
    /// (Everything is drawn into one picture here anyway.)
    nonisolated public func drawingGroup(opaque: Bool = false, colorMode: ColorRenderingMode = .nonLinear) -> some View { modifier(EmptyModifier()) }
}

@available(OpenSwiftUI_v1_0, *)
extension Section where Parent: View, Content: View, Footer: View {
    nonisolated public func collapsible(_ collapsible: Bool) -> some View { self }
}

@available(OpenSwiftUI_v3_0, *)
extension Image {
    /// A picture that is drawn once, now.
    public init(size: CGSize, label: Text? = nil, opaque: Bool = false, colorMode: ColorRenderingMode = .nonLinear,
                renderer: @escaping (inout GraphicsContext) -> Void) {
        let scale: CGFloat = 2, width = max(1, Int((size.width * scale).rounded(.up))), height = max(1, Int((size.height * scale).rounded(.up)))
        guard let bitmap = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                     bitmapInfo: (opaque ? CGImageAlphaInfo.noneSkipLast : .premultipliedLast).rawValue) else {
            self.init(systemName: "photo")
            return
        }
        bitmap.translateBy(x: 0, y: CGFloat(height))
        bitmap.scaleBy(x: scale, y: -scale)
        var context = GraphicsContext(storage: .init(cgContext: bitmap, environment: EnvironmentValues()))
        renderer(&context)
        guard let picture = bitmap.makeImage() else {
            self.init(systemName: "photo")
            return
        }
        if let label { self.init(picture, scale: scale, label: label) } else { self.init(decorative: picture, scale: scale) }
    }
}

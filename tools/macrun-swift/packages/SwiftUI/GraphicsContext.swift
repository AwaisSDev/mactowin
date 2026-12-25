//
//  GraphicsContext.swift: drawing in a canvas. (mactowin; the blend modes and options as OpenSwiftUI has them)
//
//  The struct is frozen in SwiftUI and holds one reference: everything else is in the storage, which is copied before it is changed.
//
//  replaces: GraphicsContextImage.swift Canvas.swift
//

public import AppKit
public import CoreGraphics
import CoreImage
package import OpenRenderBoxShims

package enum PathDrawingStyle {
    case fill(FillStyle)
    case stroke(StrokeStyle)
}

@available(OpenSwiftUI_v3_0, *)
@frozen
public struct GraphicsContext {
    @usableFromInline
    final class Storage {
        let cgContext: CGContext
        var environment: EnvironmentValues
        /// From here to the context's own coordinates, as they were at the start.
        var base = CGAffineTransform.identity
        var transform = CGAffineTransform.identity
        var opacity = 1.0
        var blendMode = BlendMode.normal
        var filters: [(Filter, CGAffineTransform)] = []
        var clips: [(path: Path, style: FillStyle, inverse: Bool)] = []
        var symbols: _VariadicView.Children?

        init(cgContext: CGContext, environment: EnvironmentValues) {
            self.cgContext = cgContext
            self.environment = environment
        }

        init(copying other: Storage, onto context: CGContext? = nil) {
            cgContext = context ?? other.cgContext
            environment = other.environment
            base = other.base
            transform = other.transform
            opacity = other.opacity
            blendMode = other.blendMode
            filters = other.filters
            clips = other.clips
            symbols = other.symbols
        }
    }

    @usableFromInline
    var storage: Storage

    init(storage: Storage) { self.storage = storage }

    private mutating func change(_ body: (Storage) -> Void) {
        if !isKnownUniquelyReferenced(&storage) { storage = Storage(copying: storage) }
        body(storage)
    }

    public var opacity: Double {
        get { storage.opacity }
        set { change { $0.opacity = newValue } }
    }

    public var blendMode: BlendMode {
        get { storage.blendMode }
        set { change { $0.blendMode = newValue } }
    }

    public var environment: EnvironmentValues { storage.environment }

    public var transform: CGAffineTransform {
        get { storage.transform }
        set { change { $0.transform = newValue } }
    }

    public mutating func scaleBy(x: CGFloat, y: CGFloat) { concatenateFirst(CGAffineTransform(scaleX: x, y: y)) }
    public mutating func translateBy(x: CGFloat, y: CGFloat) { concatenateFirst(CGAffineTransform(translationX: x, y: y)) }
    public mutating func rotate(by angle: Angle) { concatenateFirst(CGAffineTransform(rotationAngle: CGFloat(angle.radians))) }
    public mutating func concatenate(_ matrix: CGAffineTransform) { concatenateFirst(matrix) }

    private mutating func concatenateFirst(_ matrix: CGAffineTransform) {
        guard !matrix.isIdentity else { return }
        change { $0.transform = matrix.concatenating($0.transform) }
    }

    @frozen
    public struct BlendMode: RawRepresentable, Equatable {
        public let rawValue: Int32

        @inlinable
        public init(rawValue: Int32) { self.rawValue = rawValue }

        @inlinable
        public static var normal: BlendMode { self.init(rawValue: CGBlendMode.normal.rawValue) }

        @inlinable
        public static var multiply: BlendMode { self.init(rawValue: CGBlendMode.multiply.rawValue) }

        @inlinable
        public static var screen: BlendMode { self.init(rawValue: CGBlendMode.screen.rawValue) }

        @inlinable
        public static var overlay: BlendMode { self.init(rawValue: CGBlendMode.overlay.rawValue) }

        @inlinable
        public static var darken: BlendMode { self.init(rawValue: CGBlendMode.darken.rawValue) }

        @inlinable
        public static var lighten: BlendMode { self.init(rawValue: CGBlendMode.lighten.rawValue) }

        @inlinable
        public static var colorDodge: BlendMode { self.init(rawValue: CGBlendMode.colorDodge.rawValue) }

        @inlinable
        public static var colorBurn: BlendMode { self.init(rawValue: CGBlendMode.colorBurn.rawValue) }

        @inlinable
        public static var softLight: BlendMode { self.init(rawValue: CGBlendMode.softLight.rawValue) }

        @inlinable
        public static var hardLight: BlendMode { self.init(rawValue: CGBlendMode.hardLight.rawValue) }

        @inlinable
        public static var difference: BlendMode { self.init(rawValue: CGBlendMode.difference.rawValue) }

        @inlinable
        public static var exclusion: BlendMode { self.init(rawValue: CGBlendMode.exclusion.rawValue) }

        @inlinable
        public static var hue: BlendMode { self.init(rawValue: CGBlendMode.hue.rawValue) }

        @inlinable
        public static var saturation: BlendMode { self.init(rawValue: CGBlendMode.saturation.rawValue) }

        @inlinable
        public static var color: BlendMode { self.init(rawValue: CGBlendMode.color.rawValue) }

        @inlinable
        public static var luminosity: BlendMode { self.init(rawValue: CGBlendMode.luminosity.rawValue) }

        @inlinable
        public static var clear: BlendMode { self.init(rawValue: CGBlendMode.clear.rawValue) }

        @inlinable
        public static var copy: BlendMode { self.init(rawValue: CGBlendMode.copy.rawValue) }

        @inlinable
        public static var sourceIn: BlendMode { self.init(rawValue: CGBlendMode.sourceIn.rawValue) }

        @inlinable
        public static var sourceOut: BlendMode { self.init(rawValue: CGBlendMode.sourceOut.rawValue) }

        @inlinable
        public static var sourceAtop: BlendMode { self.init(rawValue: CGBlendMode.sourceAtop.rawValue) }

        @inlinable
        public static var destinationOver: BlendMode { self.init(rawValue: CGBlendMode.destinationOver.rawValue) }

        @inlinable
        public static var destinationIn: BlendMode { self.init(rawValue: CGBlendMode.destinationIn.rawValue) }

        @inlinable
        public static var destinationOut: BlendMode { self.init(rawValue: CGBlendMode.destinationOut.rawValue) }

        @inlinable
        public static var destinationAtop: BlendMode { self.init(rawValue: CGBlendMode.destinationAtop.rawValue) }

        @inlinable
        public static var xor: BlendMode { self.init(rawValue: CGBlendMode.xor.rawValue) }

        @inlinable
        public static var plusDarker: BlendMode { self.init(rawValue: CGBlendMode.plusDarker.rawValue) }

        @inlinable
        public static var plusLighter: BlendMode { self.init(rawValue: CGBlendMode.plusLighter.rawValue) }
    }

    @frozen
    public struct ClipOptions: OptionSet {
        public let rawValue: UInt32

        @inlinable
        public init(rawValue: UInt32) { self.rawValue = rawValue }

        @inlinable
        public static var inverse: ClipOptions { Self(rawValue: 1 << 0) }
    }

    // MARK: Clipping

    public var clipBoundingRect: CGRect {
        let all = CGRect.infinite
        return storage.clips.filter { !$0.inverse }.reduce(all) { $0.intersection($1.path.boundingRect) }.applying(storage.transform.inverted())
    }

    public mutating func clip(to path: Path, style: FillStyle = FillStyle(), options: ClipOptions = ClipOptions()) {
        change { $0.clips.append((path.applying($0.transform), style, options.contains(.inverse))) }
    }

    /// (By the outline of what the layer draws: its box.)
    public mutating func clipToLayer(opacity: Double = 1, options: ClipOptions = ClipOptions(), content: (inout GraphicsContext) throws -> Void) rethrows {
        try drawLayer(content: content)
    }

    // MARK: Filters

    public struct Filter: Sendable {
        enum Kind {
            case shadow(Color, CGFloat, CGFloat, CGFloat)
            case blur(CGFloat)
            case color(@Sendable (CIImage) -> CIImage)
        }

        let kind: Kind

        public static func projectionTransform(_ matrix: ProjectionTransform) -> Filter { .init(kind: .color { $0 }) }

        public static func shadow(color: Color = Color(.sRGBLinear, white: 0, opacity: 0.33), radius: CGFloat, x: CGFloat = 0, y: CGFloat = 0,
                                  blendMode: BlendMode = .normal, options: ShadowOptions = ShadowOptions()) -> Filter {
            .init(kind: .shadow(color, radius, x, y))
        }

        public static func colorMultiply(_ color: Color) -> Filter { .init(kind: .color { $0 }) }
        public static func colorMatrix(_ matrix: ColorMatrix) -> Filter { .init(kind: .color { $0 }) }

        private static func controls(_ values: [String: Double]) -> Filter {
            .init(kind: .color { image in
                var image = image
                let filter = CIFilter(name: "CIColorControls")
                filter?.setValue(image, forKey: "inputImage")
                for (key, value) in values { filter?.setValue(NSNumber(value: value), forKey: key) }
                image = filter?.outputImage ?? image
                return image
            })
        }

        public static func hueRotation(_ angle: Angle) -> Filter {
            let radians = angle.radians
            return .init(kind: .color { image in
                let filter = CIFilter(name: "CIHueAdjust")
                filter?.setValue(image, forKey: "inputImage")
                filter?.setValue(NSNumber(value: radians), forKey: "inputAngle")
                return filter?.outputImage ?? image
            })
        }

        public static func saturation(_ amount: Double) -> Filter { controls(["inputSaturation": amount]) }
        public static func brightness(_ amount: Double) -> Filter { controls(["inputBrightness": amount]) }
        public static func contrast(_ amount: Double) -> Filter { controls(["inputContrast": amount]) }
        public static func colorInvert(_ amount: Double = 1) -> Filter {
            .init(kind: .color { image in
                let filter = CIFilter(name: "CIColorInvert")
                filter?.setValue(image, forKey: "inputImage")
                return filter?.outputImage ?? image
            })
        }
        public static func grayscale(_ amount: Double) -> Filter { controls(["inputSaturation": 1 - amount]) }
        public static var luminanceToAlpha: Filter { .init(kind: .color { $0 }) }
        public static func blur(radius: CGFloat, options: BlurOptions = BlurOptions()) -> Filter { .init(kind: .blur(radius)) }
        public static func alphaThreshold(min: Double, max: Double = 1, color: Color = Color.black) -> Filter { .init(kind: .color { $0 }) }
    }

    @frozen
    public struct ShadowOptions: OptionSet {
        public let rawValue: UInt32
        @inlinable
        public init(rawValue: UInt32) { self.rawValue = rawValue }
        @inlinable
        public static var shadowAbove: ShadowOptions { Self(rawValue: 1 << 0) }
        @inlinable
        public static var shadowOnly: ShadowOptions { Self(rawValue: 1 << 1) }
        @inlinable
        public static var invertsAlpha: ShadowOptions { Self(rawValue: 1 << 2) }
        @inlinable
        public static var disablesGroup: ShadowOptions { Self(rawValue: 1 << 3) }
    }

    @frozen
    public struct BlurOptions: OptionSet {
        public let rawValue: UInt32
        @inlinable
        public init(rawValue: UInt32) { self.rawValue = rawValue }
        @inlinable
        public static var opaque: BlurOptions { Self(rawValue: 1 << 0) }
        @inlinable
        public static var dithersResult: BlurOptions { Self(rawValue: 1 << 1) }
    }

    @frozen
    public struct FilterOptions: OptionSet {
        public let rawValue: UInt32
        @inlinable
        public init(rawValue: UInt32) { self.rawValue = rawValue }
        @inlinable
        public static var linearColor: FilterOptions { Self(rawValue: 1 << 0) }
    }

    @frozen
    public struct GradientOptions: OptionSet {
        public let rawValue: UInt32
        @inlinable
        public init(rawValue: UInt32) { self.rawValue = rawValue }
        @inlinable
        public static var `repeat`: GradientOptions { Self(rawValue: 1 << 0) }
        @inlinable
        public static var mirror: GradientOptions { Self(rawValue: 1 << 1) }
        @inlinable
        public static var linearColor: GradientOptions { Self(rawValue: 1 << 2) }
    }

    public mutating func addFilter(_ filter: Filter, options: FilterOptions = FilterOptions()) {
        change { $0.filters.append((filter, $0.transform)) }
    }

    // MARK: What paths are filled with

    public struct Shading: Sendable {
        enum Kind {
            case color(Color)
            case style(AnyShapeStyle)
            case linear(Gradient, CGPoint, CGPoint)
            case radial(Gradient, CGPoint, CGFloat, CGFloat)
            case conic(Gradient, CGPoint, Angle)
            case image(Image, CGRect, CGFloat)
            case palette([Shading])
            case foreground
        }

        let kind: Kind

        /// One colour for it, where only one can be used.
        var color: Color {
            switch kind {
            case let .color(color): color
            case let .linear(gradient, _, _), let .radial(gradient, _, _, _), let .conic(gradient, _, _): gradient.stops.first?.color ?? .clear
            case let .palette(list): list.first?.color ?? .primary
            default: .primary
            }
        }

        public static var backdrop: Shading { .init(kind: .color(.clear)) }
        public static var foreground: Shading { .init(kind: .foreground) }
        public static func palette(_ array: [Shading]) -> Shading { .init(kind: .palette(array)) }
        public static func color(_ color: Color) -> Shading { .init(kind: .color(color)) }

        public static func color(_ colorSpace: Color.RGBColorSpace = .sRGB, red: Double, green: Double, blue: Double, opacity: Double = 1) -> Shading {
            color(Color(colorSpace, red: red, green: green, blue: blue, opacity: opacity))
        }

        public static func color(_ colorSpace: Color.RGBColorSpace = .sRGB, white: Double, opacity: Double = 1) -> Shading {
            color(Color(colorSpace, white: white, opacity: opacity))
        }

        public static func style<S>(_ style: S) -> Shading where S: ShapeStyle {
            if let color = style as? Color { return .color(color) }
            return .init(kind: .style(AnyShapeStyle(style)))
        }

        public static func linearGradient(_ gradient: Gradient, startPoint: CGPoint, endPoint: CGPoint, options: GradientOptions = GradientOptions()) -> Shading {
            .init(kind: .linear(gradient, startPoint, endPoint))
        }

        public static func radialGradient(_ gradient: Gradient, center: CGPoint, startRadius: CGFloat, endRadius: CGFloat, options: GradientOptions = GradientOptions()) -> Shading {
            .init(kind: .radial(gradient, center, startRadius, endRadius))
        }

        public static func conicGradient(_ gradient: Gradient, center: CGPoint, angle: Angle = Angle(), options: GradientOptions = GradientOptions()) -> Shading {
            .init(kind: .conic(gradient, center, angle))
        }

        public static func tiledImage(_ image: Image, origin: CGPoint = .zero, sourceRect: CGRect = CGRect(x: 0, y: 0, width: 1, height: 1), scale: CGFloat = 1) -> Shading {
            .init(kind: .image(image, CGRect(origin: origin, size: sourceRect.size), scale))
        }
    }

    package enum ResolvedShading: Sendable {
        case backdrop(Color.Resolved)
        case color(Color.Resolved)
        case sRGBColor(ORBColor)
        case style(_ShapeStyle_Pack.Style)
        case levels([GraphicsContext.ResolvedShading])
    }

    public func resolve(_ shading: Shading) -> Shading { shading }

    // MARK: Drawing

    /// The context as this one is set up; with filters, a layer over which they go at the end.
    public func withCGContext(content: (CGContext) throws -> Void) rethrows {
        let context = storage.cgContext
        context.saveGState()
        defer { context.restoreGState() }
        for clip in storage.clips {
            context.beginPath()
            if clip.inverse { context.addRect(context.boundingBoxOfClipPath.insetBy(dx: -10, dy: -10)) }
            context.addPath(clip.path.cgPath)
            context.clip(using: clip.inverse || clip.style.isEOFilled ? .evenOdd : .winding)
        }
        if storage.blendMode != .normal, let mode = CGBlendMode(rawValue: storage.blendMode.rawValue) { context.setBlendMode(mode) }
        if storage.opacity != 1 { context.setAlpha(CGFloat(storage.opacity)) }
        guard !storage.filters.isEmpty else {
            context.concatenate(storage.transform)
            return try content(context)
        }
        try filtered(context, content)
    }

    private func filtered(_ context: CGContext, _ content: (CGContext) throws -> Void) rethrows {
        var others: [(Filter, CGAffineTransform)] = [], shadows = 0
        for (filter, transform) in storage.filters {
            if case let .shadow(color, radius, x, y) = filter.kind {
                let offset = CGSize(width: x, height: y).applying(CGAffineTransform(a: transform.a, b: transform.b, c: transform.c, d: transform.d, tx: 0, ty: 0))
                let device = offset.applying(CGAffineTransform(a: context.ctm.a, b: context.ctm.b, c: context.ctm.c, d: context.ctm.d, tx: 0, ty: 0))
                context.setShadow(offset: device, blur: radius * 2 * max(abs(context.ctm.a), abs(context.ctm.b)), color: color.provider.resolve(in: storage.environment).cgColor)
                shadows += 1
            } else {
                others.append((filter, transform))
            }
        }
        if shadows > 0 { context.beginTransparencyLayer(auxiliaryInfo: nil) }
        defer { if shadows > 0 { context.endTransparencyLayer() } }
        let box = context.boundingBoxOfClipPath, scale = max(1, abs(context.ctm.a), abs(context.ctm.b))
        guard !others.isEmpty, box.width > 0, box.height > 0, box.width < 8000, box.height < 8000,
              let bitmap = CGContext(data: nil, width: Int(box.width * scale), height: Int(box.height * scale), bitsPerComponent: 8, bytesPerRow: 0,
                                     space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else {
            context.concatenate(storage.transform)
            return try content(context)
        }
        bitmap.translateBy(x: 0, y: CGFloat(bitmap.height))
        bitmap.scaleBy(x: scale, y: -scale)
        bitmap.translateBy(x: -box.minX, y: -box.minY)
        bitmap.concatenate(storage.transform)
        try content(bitmap)
        guard let drawn = bitmap.makeImage() else { return }
        var image = CIImage(cgImage: drawn)
        for (filter, _) in others {
            switch filter.kind {
            case let .blur(radius):
                let blur = CIFilter(name: "CIGaussianBlur")
                blur?.setValue(image, forKey: "inputImage")
                blur?.setValue(NSNumber(value: Double(radius * scale)), forKey: "inputRadius")
                image = blur?.outputImage ?? image
            case let .color(change): image = change(image)
            case .shadow: break
            }
        }
        guard let made = CIContext().createCGImage(image, from: CGRect(x: 0, y: 0, width: bitmap.width, height: bitmap.height)) else { return }
        context.translateBy(x: box.minX, y: box.maxY)
        context.scaleBy(x: 1, y: -1)
        context.draw(made, in: CGRect(origin: .zero, size: box.size))
    }

    public func drawLayer(content: (inout GraphicsContext) throws -> Void) rethrows {
        try withCGContext { context in
            context.beginTransparencyLayer(auxiliaryInfo: nil)
            defer { context.endTransparencyLayer() }
            let inner = Storage(copying: storage, onto: context)
            inner.transform = .identity
            inner.opacity = 1
            inner.blendMode = .normal
            inner.filters = []
            inner.clips = []
            var layer = GraphicsContext(storage: inner)
            try content(&layer)
        }
    }

    public func fill(_ path: Path, with shading: Shading, style: FillStyle = FillStyle()) {
        withCGContext { context in
            context.setShouldAntialias(style.isAntialiased)
            context.beginPath()
            context.addPath(path.cgPath)
            paint(shading, in: path.boundingRect, context, rule: style.isEOFilled ? .evenOdd : .winding)
        }
    }

    public func stroke(_ path: Path, with shading: Shading, style: StrokeStyle) {
        withCGContext { context in
            context.setLineWidth(style.lineWidth)
            context.setLineCap(style.lineCap)
            context.setLineJoin(style.lineJoin)
            context.setMiterLimit(style.miterLimit)
            context.setLineDash(phase: style.dashPhase, lengths: style.dash)
            context.beginPath()
            context.addPath(path.cgPath)
            if case .color = shading.kind {
                context.setStrokeColor(shading.color.provider.resolve(in: storage.environment).cgColor)
                context.strokePath()
            } else {
                context.replacePathWithStrokedPath()
                paint(shading, in: path.boundingRect.insetBy(dx: -style.lineWidth / 2, dy: -style.lineWidth / 2), context, rule: .winding)
            }
        }
    }

    public func stroke(_ path: Path, with shading: Shading, lineWidth: CGFloat = 1) { stroke(path, with: shading, style: StrokeStyle(lineWidth: lineWidth)) }

    /// Fills the current path.
    private func paint(_ shading: Shading, in bounds: CGRect, _ context: CGContext, rule: CGPathFillRule) {
        func resolved(_ gradient: Gradient) -> CGGradient? {
            let stops = gradient.stops
            return CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: stops.map { $0.color.provider.resolve(in: storage.environment).cgColor } as CFArray,
                              locations: stops.map(\.location))
        }
        switch shading.kind {
        case let .color(color):
            context.setFillColor(color.provider.resolve(in: storage.environment).cgColor)
            context.fillPath(using: rule)
        case .foreground:
            context.setFillColor((storage.environment.foregroundColor ?? .primary).provider.resolve(in: storage.environment).cgColor)
            context.fillPath(using: rule)
        case let .palette(list):
            if let first = list.first { paint(first, in: bounds, context, rule: rule) }
        case let .linear(gradient, from, to):
            guard let gradient = resolved(gradient) else { return }
            context.clip(using: rule)
            context.drawLinearGradient(gradient, start: from, end: to, options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
        case let .radial(gradient, center, least, most):
            guard let gradient = resolved(gradient) else { return }
            context.clip(using: rule)
            context.drawRadialGradient(gradient, startCenter: center, startRadius: least, endCenter: center, endRadius: most, options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
        case .conic, .style:
            // a view of that size in that style, drawn through the path
            context.clip(using: rule)
            guard bounds.width > 0, bounds.height > 0 else { return }
            let view: AnyView
            switch shading.kind {
            case let .conic(gradient, center, angle):
                view = AnyView(AngularGradient(gradient: gradient, center: UnitPoint(x: (center.x - bounds.minX) / bounds.width, y: (center.y - bounds.minY) / bounds.height), angle: angle))
            case let .style(style): view = AnyView(Rectangle().fill(style))
            default: return
            }
            Self.draw(AnyView(view.frame(width: bounds.width, height: bounds.height)), storage.environment, in: bounds, context)
        case let .image(image, place, scale):
            context.clip(using: rule)
            let tile = resolve(image)
            guard case let .cgImage(picture) = tile.image.contents else { return }
            let size = CGSize(width: tile.size.width * place.width * scale, height: tile.size.height * place.height * scale)
            guard size.width > 0.5, size.height > 0.5 else { return }
            var y = place.minY + ((bounds.minY - place.minY) / size.height).rounded(.down) * size.height
            while y < bounds.maxY {
                var x = place.minX + ((bounds.minX - place.minX) / size.width).rounded(.down) * size.width
                while x < bounds.maxX {
                    Self.draw(picture, in: CGRect(x: x, y: y, width: size.width, height: size.height), context)
                    x += size.width
                }
                y += size.height
            }
        }
    }

    /// (y grows downwards here, and upwards in pictures)
    private static func draw(_ picture: CGImage, in rect: CGRect, _ context: CGContext) {
        context.saveGState()
        context.translateBy(x: rect.minX, y: rect.maxY)
        context.scaleBy(x: 1, y: -1)
        context.draw(picture, in: CGRect(origin: .zero, size: rect.size))
        context.restoreGState()
    }

    private static func draw(_ view: AnyView, _ environment: EnvironmentValues, in rect: CGRect, _ context: CGContext) {
        MainActor.assumeIsolated {
            let renderer = ImageRenderer(content: view.environment(\.colorScheme, environment.colorScheme))
            renderer.scale = max(1, environment.displayScale)
            if let picture = renderer.cgImage { draw(picture, in: rect, context) }
        }
    }

    // MARK: Pictures

    public struct ResolvedImage {
        var image: GraphicsImage
        public var size: CGSize { image.size }
        public let baseline: CGFloat
        public var shading: GraphicsContext.Shading?
    }

    public func resolve(_ image: Image) -> ResolvedImage {
        let resolved = image.resolve(in: ImageResolutionContext(environment: storage.environment))
        return ResolvedImage(image: resolved.image, baseline: resolved.size.height - resolved.baselineOffset)
    }

    public func draw(_ image: ResolvedImage, in rect: CGRect, style: FillStyle = FillStyle()) {
        let graphics = image.image
        let tint = image.shading?.color.provider.resolve(in: storage.environment) ?? graphics.maskColor
        withCGContext { context in
            context.setShouldAntialias(style.isAntialiased)
            switch graphics.contents {
            case let .color(color):
                context.setFillColor(color.cgColor)
                context.fill(rect)
            default:
                var picture: CGImage?
                if case let .cgImage(one) = graphics.contents { picture = one } else { picture = graphics.render(at: rect.size, prefersMask: false) }
                guard let picture else { return }
                if graphics.isTemplate, let tint {
                    context.beginTransparencyLayer(auxiliaryInfo: nil)
                    Self.draw(picture, in: rect, context)
                    context.setBlendMode(.sourceIn)
                    context.setFillColor(tint.cgColor)
                    context.fill(rect)
                    context.endTransparencyLayer()
                } else {
                    Self.draw(picture, in: rect, context)
                }
            }
        }
    }

    public func draw(_ image: ResolvedImage, at point: CGPoint, anchor: UnitPoint = .center) {
        draw(image, in: CGRect(x: point.x - image.size.width * anchor.x, y: point.y - image.size.height * anchor.y, width: image.size.width, height: image.size.height))
    }

    public func draw(_ image: Image, in rect: CGRect, style: FillStyle = FillStyle()) { draw(resolve(image), in: rect, style: style) }
    public func draw(_ image: Image, at point: CGPoint, anchor: UnitPoint = .center) { draw(resolve(image), at: point, anchor: anchor) }

    // MARK: Text

    public struct ResolvedText {
        let text: NSAttributedString
        let color: NSColor
        public var shading: GraphicsContext.Shading

        fileprivate func shown(in environment: EnvironmentValues) -> NSAttributedString {
            let out = NSMutableAttributedString(attributedString: text)
            let color = if case .foreground = shading.kind { color } else { NSColor(cgColor: shading.color.provider.resolve(in: environment).cgColor) ?? color }
            let all = NSRange(location: 0, length: out.length)
            out.enumerateAttribute(.foregroundColor, in: all, options: []) { value, range, _ in
                if value == nil { out.addAttribute(.foregroundColor, value: color, range: range) }
            }
            return out
        }

        public func measure(in size: CGSize) -> CGSize {
            let box = text.boundingRect(with: size, options: [.usesLineFragmentOrigin, .usesFontLeading])
            return CGSize(width: ceil(box.width), height: ceil(box.height))
        }

        public func firstBaseline(in size: CGSize) -> CGFloat { (font?.ascender ?? 10).rounded() }
        public func lastBaseline(in size: CGSize) -> CGFloat { measure(in: size).height + (font?.descender ?? -3) }

        private var font: NSFont? { text.length > 0 ? text.attribute(.font, at: 0, effectiveRange: nil) as? NSFont : nil }
    }

    public func resolve(_ text: Text) -> ResolvedText {
        let color = (storage.environment.foregroundColor ?? .primary).provider.resolve(in: storage.environment).cgColor
        return ResolvedText(text: text.resolveAttributedString(in: storage.environment, options: []) ?? NSAttributedString(), color: NSColor(cgColor: color) ?? .textColor, shading: .foreground)
    }

    public func draw(_ text: ResolvedText, in rect: CGRect) {
        withCGContext { context in
            let before = NSGraphicsContext.current
            NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
            text.shown(in: storage.environment).draw(with: rect, options: [.usesLineFragmentOrigin, .usesFontLeading])
            NSGraphicsContext.current = before
        }
    }

    public func draw(_ text: ResolvedText, at point: CGPoint, anchor: UnitPoint = .center) {
        let size = text.measure(in: CGSize(width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude))
        draw(text, in: CGRect(x: point.x - size.width * anchor.x, y: point.y - size.height * anchor.y, width: size.width + 1, height: size.height))
    }

    public func draw(_ text: Text, in rect: CGRect) { draw(resolve(text), in: rect) }
    public func draw(_ text: Text, at point: CGPoint, anchor: UnitPoint = .center) { draw(resolve(text), at: point, anchor: anchor) }

    // MARK: Views as symbols

    public struct ResolvedSymbol {
        let picture: CGImage?
        public let size: CGSize
    }

    public func resolveSymbol<ID>(id: ID) -> ResolvedSymbol? where ID: Hashable {
        guard let view = storage.symbols?.first(where: { child in
            if case let .tagged(tag) = child[TagValueTraitKey<ID>.self] { return tag == id }
            return child.id(as: ID.self) == id
        }) else { return nil }
        return MainActor.assumeIsolated {
            let renderer = ImageRenderer(content: view)
            renderer.scale = max(1, storage.environment.displayScale)
            let picture = renderer.cgImage
            return ResolvedSymbol(picture: picture, size: picture.map { CGSize(width: CGFloat($0.width) / renderer.scale, height: CGFloat($0.height) / renderer.scale) } ?? .zero)
        }
    }

    public func draw(_ symbol: ResolvedSymbol, in rect: CGRect) {
        guard let picture = symbol.picture else { return }
        withCGContext { Self.draw(picture, in: rect, $0) }
    }

    public func draw(_ symbol: ResolvedSymbol, at point: CGPoint, anchor: UnitPoint = .center) {
        draw(symbol, in: CGRect(x: point.x - symbol.size.width * anchor.x, y: point.y - symbol.size.height * anchor.y, width: symbol.size.width, height: symbol.size.height))
    }

    // MARK: For the library

    package func draw(_ image: GraphicsImage, in rect: CGRect, style: FillStyle, shading: Shading?) {
        draw(ResolvedImage(image: image, baseline: 0, shading: shading), in: rect, style: style)
    }

    package func draw(_ path: Path, with shading: GraphicsContext.ResolvedShading, style: PathDrawingStyle) {
        guard case let .color(color) = shading else { return }
        switch style {
        case let .fill(style): fill(path, with: .color(Color(color)), style: style)
        case let .stroke(style): stroke(path, with: .color(Color(color)), style: style)
        }
    }

    package func renderMissingPlatformView(size: CGSize) {}

    package static func renderingTo(cgContext: CGContext, environment: EnvironmentValues, deviceScale: CGFloat?, content: (inout GraphicsContext) -> ()) {
        var context = GraphicsContext(storage: Storage(cgContext: cgContext, environment: environment))
        content(&context)
    }
}

// MARK: - Canvas

@available(OpenSwiftUI_v3_0, *)
public struct Canvas<Symbols>: View where Symbols: View {
    public var symbols: Symbols
    public var renderer: (inout GraphicsContext, CGSize) -> Void
    public var isOpaque: Bool
    public var colorMode: ColorRenderingMode
    public var rendersAsynchronously: Bool

    nonisolated public init(opaque: Bool = false, colorMode: ColorRenderingMode = .nonLinear, rendersAsynchronously: Bool = false,
                            renderer: @escaping (inout GraphicsContext, CGSize) -> Void, @ViewBuilder symbols: () -> Symbols) {
        self.symbols = symbols()
        self.renderer = renderer
        isOpaque = opaque
        self.colorMode = colorMode
        self.rendersAsynchronously = rendersAsynchronously
    }

    public var body: some View {
        _VariadicView.Tree(CanvasRoot(renderer: renderer, isOpaque: isOpaque, colorMode: colorMode)) { symbols }
            .frame(idealWidth: 10, maxWidth: .infinity, idealHeight: 10, maxHeight: .infinity)
    }
}

@available(OpenSwiftUI_v3_0, *)
extension Canvas where Symbols == EmptyView {
    nonisolated public init(opaque: Bool = false, colorMode: ColorRenderingMode = .nonLinear, rendersAsynchronously: Bool = false,
                            renderer: @escaping (inout GraphicsContext, CGSize) -> Void) {
        self.init(opaque: opaque, colorMode: colorMode, rendersAsynchronously: rendersAsynchronously, renderer: renderer) { EmptyView() }
    }
}

@available(*, unavailable)
extension Canvas: Sendable {}

private struct CanvasRoot: _VariadicView.UnaryViewRoot {
    var renderer: (inout GraphicsContext, CGSize) -> Void
    var isOpaque: Bool
    var colorMode: ColorRenderingMode

    func body(children: _VariadicView.Children) -> some View {
        CanvasSurface(renderer: renderer, isOpaque: isOpaque, colorMode: colorMode, symbols: children)
    }
}

private struct CanvasSurface: NSViewRepresentable {
    var renderer: (inout GraphicsContext, CGSize) -> Void
    var isOpaque: Bool
    var colorMode: ColorRenderingMode
    var symbols: _VariadicView.Children

    final class Surface: NSView {
        var canvas: CanvasSurface?
        var environment = EnvironmentValues()

        override var isFlipped: Bool { true }
        override var isOpaque: Bool {
            get { canvas?.isOpaque ?? false }
            set { _ = newValue }
        }
        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func setFrameSize(_ newSize: NSSize) {
            super.setFrameSize(newSize)
            needsDisplay = true
        }

        override func draw(_ dirtyRect: NSRect) {
            guard let canvas, let destination = NSGraphicsContext.current?.cgContext, bounds.width > 0, bounds.height > 0 else { return }
            if canvas.isOpaque {
                destination.setFillColor(NSColor.black.cgColor)
                destination.fill(bounds)
            }
            let storage = GraphicsContext.Storage(cgContext: destination, environment: environment)
            storage.symbols = canvas.symbols
            var context = GraphicsContext(storage: storage)
            canvas.renderer(&context, bounds.size)
        }
    }

    func makeNSView(context: Context) -> Surface { Surface() }

    func updateNSView(_ view: Surface, context: Context) {
        view.canvas = self
        view.environment = context.environment
        view.needsDisplay = true
    }
}

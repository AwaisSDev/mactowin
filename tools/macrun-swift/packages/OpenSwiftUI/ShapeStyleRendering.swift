//  This file is OpenSwiftUI's (MIT, see LICENSE.OpenSwiftUI.txt), in Darling's version, with parts of a newer version of OpenSwiftUI and of maclayer.
//
//  ShapeStyleRendering.swift
//  OpenSwiftUICore
//
//  Audited for 6.5.4
//  Status: WIP
//  ID: 3890C65F12EA82A4BC5FBD33046B67FA (SwiftUICore)

package import OpenAttributeGraphShims
package import OpenCoreGraphicsShims

extension ShapeStyle {
    package typealias RenderedShape = _ShapeStyle_RenderedShape
    package typealias RenderedLayers = _ShapeStyle_RenderedLayers
    package typealias LayerID = _ShapeStyle_LayerID
    package typealias InterpolatorGroup = _ShapeStyle_InterpolatorGroup
}

package struct _ShapeStyle_RenderedShape {
    package enum Shape {
        case empty
        case path(Path, FillStyle)
        case text(StyledTextContentView)
        case image(GraphicsImage)
        case alphaMask(DisplayList.Item)
    }

    var shape: ShapeStyle.RenderedShape.Shape

    var contentSeed: DisplayList.Seed

    var frame: CGRect

    var interpolatorData: (group: DisplayList.InterpolatorGroup, serial: UInt32)?

    var item: DisplayList.Item

    var options: DisplayList.Options

    @Attribute var environment: EnvironmentValues

    var blendMode: GraphicsBlendMode = .normal

    var opacity: Float

    private struct LayerNeeds: OptionSet {
        let rawValue: UInt8

        static let drawingGroup: LayerNeeds = .init(rawValue: 1 << 0)
    }

    private var layerNeedes: LayerNeeds

    package init(
        _ shape: ShapeStyle.RenderedShape.Shape,
        frame: CGRect,
        identity: DisplayList.Identity,
        version: DisplayList.Version,
        contentSeed: DisplayList.Seed,
        options: DisplayList.Options,
        environment: Attribute<EnvironmentValues>
    ) {
        self.shape = shape
        self.contentSeed = contentSeed
        self.frame = frame
        self.interpolatorData = nil
        self.item = .init(
            .empty,
            frame: frame,
            identity: identity,
            version: version
        )
        self.options = options
        self._environment = environment
        self.blendMode = .normal
        self.opacity = 1.0
        self.layerNeedes = []
    }

    package mutating func renderItem(
        name: ShapeStyle.Name,
        styles: Attribute<ShapeStyle.Pack>,
        layers: inout ShapeStyle.RenderedLayers
    ) {
        switch shape {
        case let .text(contentView):
            if contentView.text.needsStyledRendering {
                renderKeyedText(
                    contentView,
                    style: styles.value[name, 0],
                    name: name,
                    layers: &layers
                )
            } else {
                renderUnstyledText(contentView, layers: &layers)
            }
        case let .image(graphicsImage):
            if graphicsImage.isTemplate {
                if case let .vectorGlyph(glyph) = graphicsImage.contents {
                    renderVectorGlyph(
                        glyph,
                        size: graphicsImage.size,
                        orientation: graphicsImage.orientation,
                        name: name,
                        styles: styles.value,
                        layers: &layers
                    )
                } else {
                    let style = styles.value[name, 0]
                    layers.beginLayer(
                        id: .styled(name, 0),
                        style: style,
                        shape: &self
                    )
                    render(style: style)
                    layers.endLayer(shape: &self)
                }
            } else {
                renderUnstyledImage(graphicsImage, layers: &layers)
            }
        case .path, .alphaMask:
            let style = styles.value[name, 0]
            layers.beginLayer(
                id: .styled(name, 0),
                style: style,
                shape: &self
            )
            render(style: style)
            layers.endLayer(shape: &self)
        case .empty:
            break
        }
    }

    package mutating func commitItem() -> DisplayList.Item {
        defer {
            blendMode = .normal
            opacity = 1.0
            layerNeedes = []
            item.value = .empty
        }
        guard opacity != .zero, !frame.isEmpty else {
            item.value = .empty
            if let data = interpolatorData {
                addEffect(.interpolatorLayer(data.group, serial: data.serial))
                interpolatorData = nil
            }
            return item
        }
        item.canonicalize(options: options)
        if let data = interpolatorData {
            addEffect(.interpolatorLayer(data.group, serial: data.serial))
            interpolatorData = nil
        }
        if layerNeedes.contains(.drawingGroup) {
            item.addDrawingGroup(contentSeed: contentSeed)
        }
        if blendMode != .blendMode(.normal) {
            addEffect(.blendMode(blendMode))
        }
        if opacity != 1.0 {
            addEffect(.opacity(opacity))
        }
        return item
    }

    package mutating func background(_ other: inout ShapeStyle.RenderedShape) {
        var other = other
        item = commitItem()
        item.composite(other.commitItem(), above: false)
    }

    private mutating func addEffect(_ effect: DisplayList.Effect) {
        let effectItem = DisplayList.Item(
            item.value,
            frame: CGRect(origin: .zero, size: item.size),
            identity: .none,
            version: item.version
        )
        item.value = .effect(effect, DisplayList(effectItem))
        item.canonicalize(options: options)
    }

    private mutating func render(style: ShapeStyle.Pack.Style) {
        blendMode = style.blend
        opacity = opacity * style.opacity
        switch style.fill {
        case let .color(resolved):
            var resolved  = resolved
            if style.effects.isEmpty {
                resolved.opacity =  opacity * resolved.opacity
                opacity = 1.0
            }
            render(color: resolved)
        case let .paint(paint):
            // Darling: only a gradient is a paint that becomes a display list shape. The opacity in scope goes into the stops,
            // because a paint has no opacity of its own for the display list to apply.
            guard let gradient = paint.as(type: GradientPaint.self) else {
                render(paint: paint)
                break
            }
            if style.effects.isEmpty {
                let folded = _AnyResolvedPaint(GradientPaint(gradient.gradient.multiplyingOpacity(by: opacity)))
                opacity = 1.0
                render(paint: folded)
            } else {
                render(paint: paint)
            }
        case let .backgroundMaterial(material) where material.id == .systemBars:
            render(barMaterial: material)
        case let .backgroundMaterial(material):
            // maclayer: nothing blurs what is behind a view, so more of the material's own color is needed to read what is on it
            var color = material.barBackground
            color.opacity = [.ultraThin: 0.72, .thin: 0.8, .regular: 0.87, .thick: 0.93, .ultraThick: 0.97][material.id] ?? 0.9
            render(color: color)
        case let .foregroundMaterial(color, _):
            render(color: color)
        case .vibrantColor, .vibrantMatrix:
            render(color: environment.colorScheme == .dark
                ? Color.Resolved(linearWhite: 1, opacity: 0.6) : Color.Resolved(linearWhite: 0, opacity: 0.55))
        case .multicolor:
            break
        }
        // FIXME
        for effect in style.effects {
            guard case let .shadow(shadow) = effect.kind else {
                continue
            }
            addEffect(.filter(.shadow(shadow)))
        }
        _openSwiftUIUnimplementedWarning()
    }

    private mutating func render(barMaterial material: Material.ResolvedMaterial) {
        let background = material.barBackground
        #if canImport(QuartzCore)
        if !material.flags.contains(.reduceTransparency),
           !material.flags.contains(.noBlur),
           case let .path(path, _) = shape,
           let rect = path.rect() {
            let tint = background.multiplyingOpacity(by: material.colorScheme == .dark ? 0.55 : 0.28)
            let effect = BackdropEffect(color: tint, filters: [.blur(BlurStyle(radius: 18))])
            item.value = .content(DisplayList.Content(.backdrop(effect), seed: contentSeed))
            item.frame.origin.x += rect.origin.x
            item.frame.origin.y += rect.origin.y
            item.frame.size = rect.size
            return
        }
        #endif
        render(color: background)
    }

    private mutating func render(color: Color.Resolved) {
        defer {
            if let data = interpolatorData {
                addEffect(.interpolatorLayer(data.group, serial: data.serial))
                interpolatorData = nil
            }
        }
        guard !color.isClear else { return }
        switch shape {
        case let .path(path, fillStyle):
            if let rect = path.rect() {
                item.value = .content(DisplayList.Content(
                    .color(color),
                    seed: contentSeed
                ))
                item.frame.origin.x += rect.origin.x
                item.frame.origin.y += rect.origin.y
                item.frame.size = rect.size
            } else {
                item.value = .content(DisplayList.Content(
                    .shape(path, _AnyResolvedPaint(color), fillStyle),
                    seed: contentSeed
                ))
            }
        case .text:
            item.value = .content(DisplayList.Content(
                .color(.clear),
                seed: contentSeed
            ))
        case let .image(graphicsImage):
            var image = graphicsImage
            image.maskColor = color
            item.value = .content(DisplayList.Content(
                .image(image),
                seed: contentSeed
            ))
        case let .alphaMask(maskItem):
            let offset = item.frame.origin
            item.frame = maskItem.frame.offsetBy(dx: offset.x, dy: offset.y)
            item.value = maskItem.value
            if color != .white {
                addEffect(.filter(.colorMultiply(color)))
            }
        case .empty:
            break
        }
    }

    private mutating func render(paint: AnyResolvedPaint) {
        defer {
            if let data = interpolatorData {
                addEffect(.interpolatorLayer(data.group, serial: data.serial))
                interpolatorData = nil
            }
        }
        guard !paint.isClear else { return }
        if case let .path(path, fillStyle) = shape {
            // always a shape, never the rect fast path of render(color:), which fills with one color
            item.value = .content(DisplayList.Content(.shape(path, paint, fillStyle), seed: contentSeed))
            return
        }
        render(color: .white)
        let frame = CGRect(origin: .zero, size: item.size)
        let mask = DisplayList.Item(item.value, frame: frame, identity: .none, version: item.version)
        let fill = DisplayList.Item(
            .content(DisplayList.Content(.shape(Path(frame), paint, FillStyle()), seed: contentSeed)),
            frame: frame,
            identity: .none,
            version: item.version
        )
        item.value = .effect(.mask(DisplayList(mask)), DisplayList(fill))
    }

    private mutating func renderVectorGlyph(
        _ glyph: ResolvedVectorGlyph,
        size: CGSize,
        orientation: Image.Orientation,
        name: ShapeStyle.Name,
        styles: ShapeStyle.Pack,
        layers: inout ShapeStyle.RenderedLayers
    ) {
        // TODO: RBSymbolAnimator/RBSymbolUpdate
        // We use a plain implementation for now
        _openSwiftUIUnimplementedWarning()
        let style = styles[name, 0]
        layers.beginLayer(
            id: .styled(name, 0),
            style: style,
            shape: &self
        )
        render(style: style)
        layers.endLayer(shape: &self)
    }

    private mutating func renderUnstyledImage(
        _ graphicsImage: GraphicsImage,
        layers: inout ShapeStyle.RenderedLayers
    ) {
        layers.beginLayer(
            id: .unstyled,
            style: nil,
            shape: &self
        )
        item.value = .content(DisplayList.Content(
            .image(graphicsImage),
            seed: contentSeed
        ))
        layers.endLayer(shape: &self)
    }

    private mutating func renderKeyedText(
        _ text: StyledTextContentView,
        style: ShapeStyle.Pack.Style,
        name: ShapeStyle.Name,
        layers: inout ShapeStyle.RenderedLayers
    ) {
        // (several styles of their own in one text: all of it takes the first)
        let custom = text.text.styles.first
        let style = custom ?? style, id = custom == nil ? ShapeStyle.LayerID.styled(name, 0) : .customStyle(0)
        let paint: AnyResolvedPaint
        switch style.fill {
        case let .paint(of): paint = of
        case let .color(color): paint = _AnyResolvedPaint(color)
        default:
            renderUnstyledText(text, layers: &layers)
            return
        }
        // the text is what the paint is seen through
        layers.beginLayer(id: id, style: style, shape: &self)
        blendMode = style.blend
        opacity = opacity * style.opacity
        let size = frame.size
        item.frame = text.text.frame(in: size, renderer: text.renderer).offset(by: CGSize(frame.origin))
        let box = CGRect(origin: .zero, size: item.size)
        let mask = DisplayList.Item(
            .content(DisplayList.Content(.text(text, size), seed: contentSeed)),
            frame: box, identity: .none, version: item.version
        )
        let fill = DisplayList.Item(
            .content(DisplayList.Content(.shape(Path(box), paint, FillStyle()), seed: contentSeed)),
            frame: box, identity: .none, version: item.version
        )
        item.value = .effect(.mask(DisplayList(mask)), DisplayList(fill))
        layers.endLayer(shape: &self)
    }

    private mutating func renderUnstyledText(
        _ text: StyledTextContentView,
        layers: inout ShapeStyle.RenderedLayers
    ) {
        let resolved = text.text
        let renderer = text.renderer
        layers.beginLayer(
            id: .unstyled,
            style: nil,
            shape: &self
        )
        item.frame = resolved.frame(in: frame.size, renderer: renderer)
            .offset(by: CGSize(frame.origin))
        item.value = .content(DisplayList.Content(
            .text(text, frame.size),
            seed: contentSeed
        ))
        layers.endLayer(shape: &self)
    }
}

package struct _ShapeStyle_RenderedLayers {
    var group: ShapeStyle.InterpolatorGroup?

    private enum Layers {
        case empty
        case item(DisplayList.Item)
        case items([DisplayList.Item])
    }

    private var layers: Layers = .empty

    init(group: ShapeStyle.InterpolatorGroup?) {
        self.group = group
    }

    mutating func commit(
        shape: inout ShapeStyle.RenderedShape,
        options: DisplayList.Options
    ) -> DisplayList {
        if let group {
            _openSwiftUIUnimplementedWarning()
        }
        switch layers {
        case .empty:
            return .init()
        case let .item(item):
            let displayList = DisplayList(item)
            layers = .empty
            return displayList
        case let .items(items):
            var item = DisplayList.Item(
                .effect(.identity, DisplayList(items)),
                frame: shape.frame,
                identity: shape.item.identity,
                version: shape.item.version
            )
            item.canonicalize(options: options)
            layers = .empty
            return DisplayList(item)
        }
    }

    mutating func beginLayer(
        id: ShapeStyle.LayerID,
        style: ShapeStyle.Pack.Style?,
        shape: inout ShapeStyle.RenderedShape
    ) {
        guard let group else {
            return
        }
        // FIXME
        guard case let .interpolatorData(group: group, serial: serial) = group.addLayer(id: id, style: style) else {
            _openSwiftUIUnimplementedWarning()
            return
        }
//        shape.interpolatorData = (group, serial)
        _openSwiftUIUnimplementedWarning()
    }

    mutating func endLayer(shape: inout ShapeStyle.RenderedShape) {
        let newItem = shape.commitItem()
        switch layers {
        case .empty:
            layers = .item(newItem)
        case let .item(item):
            var oldItem = item
            let offset = CGSize(shape.frame.origin)
            oldItem.frame.origin -= offset
            layers = .items([
                oldItem,
                newItem,
            ])
        case let .items(items):
            var items = items
            // TODO
            let offset = CGSize(shape.frame.origin)
            items[0].frame.origin -= offset
            items.append(newItem)
            layers = .items(items)
        }
    }
}

// MARK: - _ShapeStyle_LayerID

package enum _ShapeStyle_LayerID: Equatable {
    case unstyled
    case styled(ShapeStyle.Name, UInt16)
    case customStyle(UInt32)
    case named(String?)
}

final package class _ShapeStyle_InterpolatorGroup: DisplayList.InterpolatorGroup {
    private struct Layer {
        let id: ShapeStyle.LayerID
        let serial: UInt32
        var style: ShapeStyle.Pack.Style
        var state: DisplayList.InterpolatorLayer
        var isRemoved:Bool
    }

    private var layers: [Layer] = []

    var contentsScale: Float = .zero

    // FIXME
    var rasterizationOptions: RasterizationOptions = .init()

    var serial: UInt32 = .zero

    var cursor: Int32 = .zero

    fileprivate enum AddLayerResult {
        case interpolatorData(group: DisplayList.InterpolatorGroup, serial: UInt32)
        case none // FIXME
    }

    fileprivate func addLayer(
        id: ShapeStyle.LayerID,
        style: ShapeStyle.Pack.Style?
    ) -> AddLayerResult {
        _openSwiftUIUnimplementedWarning()
        return .interpolatorData(group: .init(), serial: 0)
    }

    override func nextUpdate(after time: Time) -> Time {
        var nextUpdate = Time.infinity
        for layer in layers {
            nextUpdate.formMin(layer.state.nextUpdate(after: time))
        }
        return nextUpdate
    }
}


extension ShapeStyle.Pack.Style {
    package func draw(
        _ path: Path,
        style: PathDrawingStyle,
        in ctx: GraphicsContext,
        bounds: CGRect?
    ) {
        switch fill {
        case let .color(color):
            _AnyResolvedPaint(color).draw(path: path, style: style, in: ctx, bounds: bounds)
        case let .paint(paint):
            paint.draw(path: path, style: style, in: ctx, bounds: bounds)
        case let .foregroundMaterial(color, _):
            _AnyResolvedPaint(color).draw(path: path, style: style, in: ctx, bounds: bounds)
        case let .backgroundMaterial(material):
            _AnyResolvedPaint(material.barBackground).draw(path: path, style: style, in: ctx, bounds: bounds)
        default:
            break
        }
    }
}

extension DisplayList.Item {
    /// Another item over or under this one, both as one.
    mutating func composite(_ other: DisplayList.Item, above: Bool) {
        if case .empty = other.value { return }
        if case .empty = value {
            self = other
            return
        }
        var other = other
        other.frame.origin -= CGSize(frame.origin)
        other.identity = .none
        var items: [DisplayList.Item] = []
        if case let .effect(.identity, list) = value {
            items = list.items
        } else {
            var copy = self
            copy.frame.origin = .zero
            copy.identity = .none
            items = [copy]
        }
        value = .effect(.identity, DisplayList(above ? items + [other] : [other] + items))
    }
}

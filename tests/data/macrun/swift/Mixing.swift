// How paint meets what is there: compositing operations and blend modes in a bitmap, transparency layers, and a view that uses them.
import AppKit

func bitmap(_ draw: (CGContext) -> Void) -> NSBitmapImageRep {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 40, pixelsHigh: 40, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                               isPlanar: false, colorSpaceName: NSColorSpaceName(rawValue: "NSDeviceRGBColorSpace"), bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    draw(NSGraphicsContext.current!.cgContext)
    NSGraphicsContext.restoreGraphicsState()
    return rep
}

/// The pixel in the middle of three places: only the first paint, both, only the second.
func places(_ rep: NSBitmapImageRep) -> String {
    [(5, 20), (20, 20), (35, 20)].map { x, y in
        let c = rep.colorAt(x: x, y: y)!
        return [c.redComponent, c.greenComponent, c.blueComponent, c.alphaComponent].map { String(Int(($0 * 10).rounded())) }.joined(separator: ",")
    }.joined(separator: " ")
}

let first = NSRect(x: 0, y: 0, width: 30, height: 40), second = NSRect(x: 10, y: 0, width: 30, height: 40)
let operations: [(String, NSCompositingOperation)] = [
    ("clear", .clear), ("copy", .copy), ("over", .sourceOver), ("in", .sourceIn), ("out", .sourceOut), ("atop", .sourceAtop),
    ("under", .destinationOver), ("masked", .destinationIn), ("cut", .destinationOut), ("xor", .XOR), ("lighter", .plusLighter)]
for (name, operation) in operations {
    print(name, places(bitmap { _ in
        NSColor(deviceRed: 0, green: 0, blue: 1, alpha: 1).setFill()
        first.fill()
        NSColor(deviceRed: 1, green: 0, blue: 0, alpha: 0.5).setFill()
        second.fill(using: operation)
    }))
}
let modes: [(String, CGBlendMode)] = [
    ("multiply", .multiply), ("screen", .screen), ("overlay", .overlay), ("darken", .darken), ("lighten", .lighten), ("dodge", .colorDodge),
    ("burn", .colorBurn), ("hard", .hardLight), ("difference", .difference), ("exclusion", .exclusion), ("color", .color), ("luminosity", .luminosity)]
for (name, mode) in modes {
    print(name, places(bitmap { c in
        c.setFillColor(red: 0.8, green: 0.4, blue: 0.2, alpha: 1)
        c.fill(first)
        c.setBlendMode(mode)
        c.setFillColor(red: 0.5, green: 0.5, blue: 1, alpha: 1)
        c.addEllipse(in: NSRect(x: 5, y: -20, width: 60, height: 80))
        c.fillPath()
    }))
}
print("layer", places(bitmap { c in                       // two things on each other, half to be seen as one
    c.setAlpha(0.5)
    c.beginTransparencyLayer(auxiliaryInfo: nil)
    c.setFillColor(red: 0, green: 0, blue: 1, alpha: 1)
    c.fill(first)
    c.setFillColor(red: 1, green: 0, blue: 0, alpha: 1)
    c.fill(second)
    c.endTransparencyLayer()
}))
let mark = NSImage(size: NSSize(width: 40, height: 40), flipped: false) { _ in
    NSColor.black.setFill()
    first.fill()
    NSColor(deviceRed: 0, green: 1, blue: 0, alpha: 1).set()
    NSRect(x: 0, y: 0, width: 40, height: 40).fill(using: .sourceAtop)
    return true
}
print("tinted", places(bitmap { _ in mark.draw(in: NSRect(x: 0, y: 0, width: 40, height: 40), from: .zero, operation: .sourceOver, fraction: 1) }))

/// Colors only what it has drawn itself: what lies behind it stays.
final class Mark: NSView {
    override func draw(_ dirtyRect: NSRect) {
        NSColor.black.setFill()
        NSRect(x: 0, y: 0, width: 50, height: 100).fill()
        NSColor(deviceRed: 1, green: 0, blue: 0, alpha: 1).setFill()
        bounds.fill(using: .sourceAtop)
        NSColor.clear.setFill()
        NSRect(x: 0, y: 0, width: 50, height: 20).fill(using: .copy)
    }
}
final class Delegate: NSObject, NSApplicationDelegate {
    var window: NSWindow!
    func applicationDidFinishLaunching(_ notification: Notification) {
        window = NSWindow(contentRect: NSRect(x: 100, y: 100, width: 200, height: 100), styleMask: [.titled], backing: .buffered, defer: false)
        let back = NSBox(frame: NSRect(x: 0, y: 0, width: 200, height: 100))
        back.boxType = .custom
        back.fillColor = NSColor(deviceRed: 1, green: 1, blue: 0, alpha: 1)
        back.borderWidth = 0
        window.contentView!.addSubview(back)
        window.contentView!.addSubview(Mark(frame: NSRect(x: 50, y: 0, width: 100, height: 100)))
        window.makeKeyAndOrderFront(nil)
    }
}
if CommandLine.arguments.last == "window" {
    let app = NSApplication.shared, delegate = Delegate()
    app.delegate = delegate
    app.run()
}

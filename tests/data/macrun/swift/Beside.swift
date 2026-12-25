// Views beside a window's content, in the view that holds it; a font the program brings along; the unified log.
import AppKit
import CoreText
import os

final class Block: NSView {
    let color: NSColor
    init(_ frame: NSRect, _ color: NSColor) { self.color = color; super.init(frame: frame) }
    required init?(coder: NSCoder) { fatalError() }
    override func draw(_ dirtyRect: NSRect) { color.setFill(); bounds.fill() }
    override func mouseDown(with event: NSEvent) { Swift.print("clicked", color == .red ? "red" : "blue") }
}

func numbers(_ r: NSRect) -> String { "\(Int(r.minX)),\(Int(r.minY)) \(Int(r.width))x\(Int(r.height))" }

final class Delegate: NSObject, NSApplicationDelegate {
    var window: NSWindow!
    func applicationDidFinishLaunching(_ notification: Notification) {
        window = NSWindow(contentRect: NSRect(x: 100, y: 100, width: 400, height: 300), styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        let content = window.contentView!, holder = content.superview!
        let red = Block(NSRect(x: 200, y: 0, width: 200, height: 300), .red)
        red.autoresizingMask = NSView.AutoresizingMask(rawValue: 18)
        content.addSubview(Block(NSRect(x: 0, y: 0, width: 400, height: 300), .blue))
        holder.addSubview(red, positioned: .above, relativeTo: content)
        print("order", holder.subviews.firstIndex(of: content)! < holder.subviews.firstIndex(of: red)!, red.window === window, holder.superview == nil)
        print("places", numbers(red.convert(red.bounds, to: nil)), numbers(content.convert(content.bounds, to: nil)))
        window.setContentSize(NSSize(width: 500, height: 350))
        print("larger", numbers(red.frame), numbers(content.frame))
        let other = Block(.zero, .blue)
        window.contentView = other
        print("exchanged", other.superview === holder, content.superview == nil, numbers(other.frame), holder.subviews.count)
        window.makeKeyAndOrderFront(nil)

        let file = URL(fileURLWithPath: CommandLine.arguments[1])
        print("before", NSFont(name: "Aileron-Regular", size: 20) == nil)
        print("registered", CTFontManagerRegisterFontsForURL(file as CFURL, .process, nil))
        let font = NSFont(name: "Aileron-Regular", size: 20)!
        print("font", font.familyName ?? "-", font.fontName, NSFontManager.shared.availableFontFamilies.contains("Aileron"))
        var glyphs = [CGGlyph](repeating: 0, count: 2)
        var known = Array("Ab".utf16), unknown = Array("漢字".utf16)
        print("has", CTFontGetGlyphsForCharacters(font, &known, &glyphs, 2), CTFontGetGlyphsForCharacters(font, &unknown, &glyphs, 2))
        let system = ("Wide words" as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 20)]).width
        print("measures", ("Wide words" as NSString).size(withAttributes: [.font: font]).width != system, font.ascender > 10, CTFontGetUnitsPerEm(font))
        let made = CTFontManagerCreateFontDescriptorFromData(try! Data(contentsOf: file) as CFData)!
        print("from data", CTFontCopyPostScriptName(CTFontCreateWithFontDescriptor(made, 12, nil)))
        var error: Unmanaged<CFError>?
        print("no font", CTFontManagerRegisterFontsForURL(URL(fileURLWithPath: "/nowhere.ttf") as CFURL, .process, &error), CFErrorGetCode(error!.takeRetainedValue()))

        let log = OSLog(subsystem: "org.example.beside", category: "test")
        os_log("seven is %d, a word: %{public}@, %.2f", log: log, type: .error, 7, "word" as NSString, 2.5)
        fflush(stdout)
    }
}

let app = NSApplication.shared
let delegate = Delegate()
app.delegate = delegate
app.run()

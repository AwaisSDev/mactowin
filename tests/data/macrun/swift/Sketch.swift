// A Swift AppKit app: an NSView subclass drawing with CoreGraphics and CoreText, an
// NSApplicationDelegate, buttons with #selector actions, Swift strings and arrays bridged into
// AppKit, and Auto Layout anchors. Compiled for arm64 macOS.
import AppKit
import CoreText

final class Board: NSView {
    var marks: [CGPoint] = []

    override func draw(_ dirtyRect: NSRect) {
        guard let ctx = NSGraphicsContext.current?.cgContext else { return }
        ctx.setFillColor(red: 0.08, green: 0.10, blue: 0.16, alpha: 1)
        ctx.fill(bounds)

        ctx.setStrokeColor(red: 1, green: 0.8, blue: 0.1, alpha: 1)       // a polyline through the marks
        ctx.setLineWidth(4)
        ctx.beginPath()
        ctx.move(to: CGPoint(x: 20, y: 20))
        for p in marks { ctx.addLine(to: p) }
        ctx.strokePath()

        for (i, p) in marks.enumerated() {                                // a dot per mark
            let t = CGFloat(i) / CGFloat(max(marks.count - 1, 1))
            ctx.setFillColor(red: 0.2 + 0.7 * t, green: 0.8 - 0.5 * t, blue: 0.4, alpha: 1)
            ctx.fillEllipse(in: CGRect(x: p.x - 14, y: p.y - 14, width: 28, height: 28))
        }

        let title = NSAttributedString(string: "Swift + CoreText", attributes: [
            .font: NSFont.boldSystemFont(ofSize: 18), .foregroundColor: NSColor.white])
        let line = CTLineCreateWithAttributedString(title as CFAttributedString)
        ctx.textPosition = CGPoint(x: 16, y: bounds.height - 30)
        CTLineDraw(line, ctx)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    var window: NSWindow!
    let board = Board(frame: NSRect(x: 0, y: 0, width: 420, height: 230))
    let status = NSTextField(labelWithString: "No marks yet")

    func applicationDidFinishLaunching(_ notification: Notification) {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 420, height: 300),
                          styleMask: [.titled, .closable], backing: .buffered, defer: false)
        window.title = "Sketch (Swift)"
        let content = NSView(frame: NSRect(x: 0, y: 0, width: 420, height: 300))
        let add = NSButton(title: "Add mark", target: self, action: #selector(addMark(_:)))
        let clear = NSButton(title: "Clear", target: self, action: #selector(clear(_:)))
        for v in [board, status, add, clear] as [NSView] {
            v.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(v)
        }
        NSLayoutConstraint.activate([
            board.leadingAnchor.constraint(equalTo: content.leadingAnchor),
            board.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            board.topAnchor.constraint(equalTo: content.topAnchor),
            board.heightAnchor.constraint(equalToConstant: 230),
            add.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 16),
            add.topAnchor.constraint(equalTo: board.bottomAnchor, constant: 18),
            clear.leadingAnchor.constraint(equalTo: add.trailingAnchor, constant: 10),
            clear.topAnchor.constraint(equalTo: add.topAnchor),
            status.leadingAnchor.constraint(equalTo: clear.trailingAnchor, constant: 16),
            status.topAnchor.constraint(equalTo: add.topAnchor, constant: 6),
        ])
        window.contentView = content
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSLog("%@ is running with %d subviews", window.title, content.subviews.count)
    }

    @objc func addMark(_ sender: Any?) {
        let n = board.marks.count
        board.marks.append(CGPoint(x: 70 + 70 * n, y: n % 2 == 0 ? 60 : 150))
        status.stringValue = board.marks.count == 1 ? "1 mark" : "\(board.marks.count) marks"
        board.needsDisplay = true
    }

    @objc func clear(_ sender: Any?) {
        board.marks.removeAll()
        status.stringValue = "Cleared"
        board.needsDisplay = true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }
}

let delegate = AppDelegate()
NSApplication.shared.delegate = delegate
NSApplication.shared.run()

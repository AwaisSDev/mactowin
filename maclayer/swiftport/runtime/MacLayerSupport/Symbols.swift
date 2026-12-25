// A small procedural stand-in for Apple's SF Symbols (which are Apple-licensed and
// unavailable on Windows). Common symbol names are drawn as simple vector icons.
// SPDX-License-Identifier: MIT
import Foundation

public struct SymbolCanvas {
    public let size: Int
    public var pixels: [UInt8]  // RGBA
    var color: (UInt8, UInt8, UInt8)

    public init(size: Int = 32, color: (UInt8, UInt8, UInt8) = (60, 60, 67)) {
        self.size = size
        self.pixels = [UInt8](repeating: 0, count: size * size * 4)
        self.color = color
    }

    mutating func plot(_ x: Int, _ y: Int, _ coverage: Double) {
        guard x >= 0, y >= 0, x < size, y < size, coverage > 0 else { return }
        let i = (y * size + x) * 4
        let a = UInt8(min(255, max(Double(pixels[i + 3]), coverage * 255)))
        pixels[i] = color.0
        pixels[i + 1] = color.1
        pixels[i + 2] = color.2
        pixels[i + 3] = a
    }

    /// Shade every pixel whose centre is within the shape, using a signed distance function.
    mutating func shape(_ sdf: (Double, Double) -> Double) {
        let s = Double(size) / 32.0
        for y in 0..<size {
            for x in 0..<size {
                let d = sdf((Double(x) + 0.5) / s, (Double(y) + 0.5) / s) * s
                plot(x, y, min(1, max(0, 0.5 - d)))
            }
        }
    }

    public mutating func line(_ x0: Double, _ y0: Double, _ x1: Double, _ y1: Double, width w: Double = 2.4) {
        shape { px, py in
            let dx = x1 - x0, dy = y1 - y0
            let t = max(0, min(1, ((px - x0) * dx + (py - y0) * dy) / max(dx * dx + dy * dy, 0.0001)))
            let cx = x0 + t * dx, cy = y0 + t * dy
            return ((px - cx) * (px - cx) + (py - cy) * (py - cy)).squareRoot() - w / 2
        }
    }

    public mutating func circle(_ cx: Double, _ cy: Double, _ r: Double, fill: Bool = false, width w: Double = 2.4) {
        shape { px, py in
            let d = ((px - cx) * (px - cx) + (py - cy) * (py - cy)).squareRoot()
            return fill ? d - r : abs(d - r) - w / 2
        }
    }

    public mutating func rect(_ x: Double, _ y: Double, _ w: Double, _ h: Double, radius r: Double = 2,
                              fill: Bool = false, width lw: Double = 2.4) {
        shape { px, py in
            let cx = x + w / 2, cy = y + h / 2
            let qx = abs(px - cx) - (w / 2 - r), qy = abs(py - cy) - (h / 2 - r)
            let outside = (max(qx, 0) * max(qx, 0) + max(qy, 0) * max(qy, 0)).squareRoot()
            let d = outside + min(max(qx, qy), 0) - r
            return fill ? d : abs(d) - lw / 2
        }
    }

    public mutating func polyline(_ pts: [(Double, Double)], width w: Double = 2.4) {
        for i in 0..<(pts.count - 1) {
            line(pts[i].0, pts[i].1, pts[i + 1].0, pts[i + 1].1, width: w)
        }
    }

    public mutating func polygon(_ pts: [(Double, Double)]) {
        shape { px, py in
            // even-odd fill, distance approximated by edge distance
            var inside = false
            var best = Double.greatestFiniteMagnitude
            var j = pts.count - 1
            for i in 0..<pts.count {
                let (xi, yi) = pts[i], (xj, yj) = pts[j]
                if (yi > py) != (yj > py), px < (xj - xi) * (py - yi) / (yj - yi) + xi { inside.toggle() }
                let dx = xj - xi, dy = yj - yi
                let t = max(0, min(1, ((px - xi) * dx + (py - yi) * dy) / max(dx * dx + dy * dy, 0.0001)))
                let ex = xi + t * dx - px, ey = yi + t * dy - py
                best = min(best, (ex * ex + ey * ey).squareRoot())
                j = i
            }
            return inside ? -best : best
        }
    }
}

public enum SFSymbolStandIn {
    /// Draws an approximation of an SF Symbol. Unknown names get a neutral dot.
    public static func render(_ name: String, size: Int = 32) -> SymbolCanvas {
        var c = SymbolCanvas(size: size)
        let filled = name.contains(".fill")
        let base = name
            .replacingOccurrences(of: ".fill", with: "")
            .replacingOccurrences(of: ".circle", with: "")
            .replacingOccurrences(of: ".square", with: "")
        if name.hasSuffix(".circle") || name.contains(".circle.") {
            c.circle(16, 16, 13, fill: false, width: 2)
        }
        switch base {
        case "plus": c.line(16, 7, 16, 25); c.line(7, 16, 25, 16)
        case "minus": c.line(7, 16, 25, 16)
        case "xmark", "multiply": c.line(9, 9, 23, 23); c.line(23, 9, 9, 23)
        case "checkmark": c.polyline([(7, 17), (13, 23), (25, 9)])
        case "trash":
            c.line(7, 9, 25, 9); c.line(13, 6, 19, 6)
            c.polyline([(9, 9), (10.5, 26), (21.5, 26), (23, 9)])
            if filled { c.polygon([(9, 9), (10.5, 26), (21.5, 26), (23, 9)]) }
        case "gear", "gearshape", "gearshape.2":
            for k in 0..<8 {
                let a = Double(k) * Double.pi / 4
                c.line(16 + 9 * cos(a), 16 + 9 * sin(a), 16 + 13 * cos(a), 16 + 13 * sin(a), width: 3.4)
            }
            c.circle(16, 16, 8.5, fill: filled, width: 2.6); c.circle(16, 16, 3.5, fill: false, width: 2)
        case "star":
            var pts: [(Double, Double)] = []
            for k in 0..<10 {
                let r = k % 2 == 0 ? 12.5 : 5.5
                let a = -Double.pi / 2 + Double(k) * Double.pi / 5
                pts.append((16 + r * cos(a), 17 + r * sin(a)))
            }
            if filled { c.polygon(pts) } else { c.polyline(pts + [pts[0]], width: 2) }
        case "heart":
            c.circle(11.5, 12.5, 5, fill: filled, width: 2); c.circle(20.5, 12.5, 5, fill: filled, width: 2)
            c.polyline([(6.8, 14.5), (16, 25), (25.2, 14.5)], width: 2)
            if filled { c.polygon([(6.6, 13), (16, 25), (25.4, 13)]) }
        case "folder":
            c.polyline([(5, 9), (12, 9), (14, 11.5)], width: 2)
            c.rect(5, 11, 22, 14, radius: 2, fill: filled, width: 2)
        case "doc", "doc.text", "note.text", "note", "doc.plaintext", "list.bullet.rectangle":
            c.polyline([(8, 5), (19, 5), (25, 11), (25, 27), (8, 27), (8, 5)], width: 2)
            if base != "doc" { c.line(12, 15, 21, 15, width: 1.8); c.line(12, 19.5, 21, 19.5, width: 1.8); c.line(12, 24, 18, 24, width: 1.8) }
        case "pencil", "square.and.pencil", "pencil.line":
            if base == "square.and.pencil" { c.polyline([(15, 6), (6, 6), (6, 26), (26, 26), (26, 17)], width: 2) }
            c.line(12, 20, 25, 7, width: 3.2); c.line(10, 22, 12, 20, width: 2)
        case "magnifyingglass": c.circle(13.5, 13.5, 7.5, width: 2.4); c.line(19, 19, 26, 26, width: 3)
        case "chevron.left": c.polyline([(19, 7), (11, 16), (19, 25)])
        case "chevron.right": c.polyline([(13, 7), (21, 16), (13, 25)])
        case "chevron.up": c.polyline([(7, 19), (16, 11), (25, 19)])
        case "chevron.down": c.polyline([(7, 13), (16, 21), (25, 13)])
        case "arrow.left": c.line(7, 16, 25, 16); c.polyline([(14, 9), (7, 16), (14, 23)])
        case "arrow.right": c.line(7, 16, 25, 16); c.polyline([(18, 9), (25, 16), (18, 23)])
        case "arrow.up": c.line(16, 7, 16, 25); c.polyline([(9, 14), (16, 7), (23, 14)])
        case "arrow.down": c.line(16, 7, 16, 25); c.polyline([(9, 18), (16, 25), (23, 18)])
        case "arrow.clockwise", "arrow.counterclockwise", "arrow.triangle.2", "arrow.2":
            for k in 0..<14 {
                let a0 = Double(k) * 0.4 + 0.6, a1 = a0 + 0.42
                c.line(16 + 9 * cos(a0), 16 + 9 * sin(a0), 16 + 9 * cos(a1), 16 + 9 * sin(a1), width: 2.4)
            }
            c.polyline([(22, 5), (25, 10), (20, 12)])
        case "square.and.arrow.up":
            c.polyline([(11, 12), (7, 12), (7, 27), (25, 27), (25, 12), (21, 12)], width: 2)
            c.line(16, 4, 16, 19); c.polyline([(11, 9), (16, 4), (21, 9)])
        case "square.and.arrow.down":
            c.polyline([(11, 12), (7, 12), (7, 27), (25, 27), (25, 12), (21, 12)], width: 2)
            c.line(16, 4, 16, 19); c.polyline([(11, 14), (16, 19), (21, 14)])
        case "pin":
            c.circle(16, 10, 5, fill: filled, width: 2); c.line(16, 15, 16, 27, width: 2.2)
        case "house":
            c.polyline([(5, 16), (16, 6), (27, 16)]); c.polyline([(9, 13), (9, 26), (23, 26), (23, 13)], width: 2)
        case "person", "person.crop", "person.2":
            c.circle(16, 11, 5, fill: filled, width: 2); c.polyline([(7, 27), (8, 21), (16, 18), (24, 21), (25, 27)], width: 2)
        case "bell":
            c.polyline([(8, 22), (10, 19), (10, 13), (13, 8), (19, 8), (22, 13), (22, 19), (24, 22), (8, 22)], width: 2)
            c.circle(16, 25, 2, fill: true)
        case "info": c.circle(16, 9, 1.8, fill: true); c.line(16, 14, 16, 24, width: 2.6)
        case "exclamationmark", "exclamationmark.triangle":
            if base.hasSuffix("triangle") { c.polyline([(16, 5), (28, 26), (4, 26), (16, 5)], width: 2) }
            c.line(16, 11, 16, 19, width: 2.6); c.circle(16, 22.5, 1.6, fill: true)
        case "questionmark": c.polyline([(11, 11), (12, 7), (16, 6), (20, 7), (21, 11), (16, 15), (16, 19)]); c.circle(16, 24, 1.6, fill: true)
        case "play": c.polygon([(10, 6), (25, 16), (10, 26)])
        case "pause": c.rect(9, 7, 5, 18, radius: 1, fill: true); c.rect(18, 7, 5, 18, radius: 1, fill: true)
        case "stop": c.rect(8, 8, 16, 16, radius: 2, fill: true)
        case "clock": c.circle(16, 16, 11, width: 2.2); c.polyline([(16, 9), (16, 16), (21, 19)], width: 2.2)
        case "calendar": c.rect(5, 7, 22, 20, radius: 3, width: 2); c.line(5, 13, 27, 13, width: 2); c.line(11, 4, 11, 9); c.line(21, 4, 21, 9)
        case "envelope": c.rect(4, 8, 24, 17, radius: 2, width: 2); c.polyline([(5, 9), (16, 18), (27, 9)], width: 2)
        case "link": c.rect(5, 12, 13, 8, radius: 4, width: 2.2); c.rect(14, 12, 13, 8, radius: 4, width: 2.2)
        case "globe": c.circle(16, 16, 11, width: 2); c.line(5, 16, 27, 16, width: 1.6); c.line(16, 5, 16, 27, width: 1.6)
        case "lock": c.rect(8, 14, 16, 13, radius: 2, fill: filled, width: 2); c.polyline([(11, 14), (11, 9), (16, 5), (21, 9), (21, 14)], width: 2.2)
        case "cloud": c.circle(12, 18, 5.5, fill: filled, width: 2); c.circle(19, 15, 7, fill: filled, width: 2); c.line(9, 23.5, 24, 23.5, width: 2)
        case "sidebar.left", "sidebar.leading": c.rect(4, 6, 24, 20, radius: 3, width: 2); c.line(12, 6, 12, 26, width: 2)
        case "list.bullet", "list.dash", "line.3.horizontal", "line.horizontal.3":
            for (i, y) in [9.0, 16.0, 23.0].enumerated() {
                if base == "list.bullet" { c.circle(7, y, 1.8, fill: true); c.line(12, y, 26, y, width: 2) }
                else { c.line(6, y, 26, y, width: 2); _ = i }
            }
        case "photo": c.rect(4, 7, 24, 18, radius: 2, width: 2); c.polyline([(6, 23), (13, 15), (18, 20), (21, 17), (26, 23)], width: 2); c.circle(21, 12, 2, fill: true)
        case "bookmark": c.polyline([(9, 5), (23, 5), (23, 27), (16, 21), (9, 27), (9, 5)], width: 2)
        case "tag": c.polyline([(5, 5), (15, 5), (27, 17), (17, 27), (5, 15), (5, 5)], width: 2); c.circle(10, 10, 1.8, fill: true)
        case "terminal", "apple.terminal": c.rect(4, 6, 24, 20, radius: 3, width: 2); c.polyline([(9, 12), (13, 16), (9, 20)], width: 2); c.line(15, 21, 21, 21, width: 2)
        case "ellipsis": c.circle(8, 16, 2.2, fill: true); c.circle(16, 16, 2.2, fill: true); c.circle(24, 16, 2.2, fill: true)
        case "bolt": c.polygon([(18, 3), (8, 18), (15, 18), (13, 29), (24, 13), (17, 13)])
        case "flag": c.line(8, 5, 8, 28, width: 2.2); c.polyline([(8, 6), (24, 6), (20, 11), (24, 16), (8, 16)], width: 2)
        case "eye": c.circle(16, 16, 4, fill: true); c.polyline([(4, 16), (10, 10), (16, 8.5), (22, 10), (28, 16), (22, 22), (16, 23.5), (10, 22), (4, 16)], width: 2)
        case "square": c.rect(6, 6, 20, 20, radius: 3, fill: filled, width: 2)
        case "circle": c.circle(16, 16, 11, fill: filled, width: 2)
        case "": break
        default:
            c.circle(16, 16, 5, fill: true)
        }
        return c
    }
}

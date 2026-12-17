"""Check a Quartz.app screenshot: each shape its color at its place, text drawn.
python tests/check_quartz.py shot.png   (works for the offscreen and the Win32 screenshots alike)"""
import sys

from PIL import Image

W, H = 420, 300                 # the view, in AppKit points (origin bottom left)
BG = (26, 31, 51)               # the background Quartz.m paints


def close(a, b, tol=40):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def check(path):
    img = Image.open(path).convert("RGB")
    px = img.load()
    xs, ys = [], []
    for y in range(0, img.height, 2):
        for x in range(0, img.width, 2):
            if close(px[x, y], BG, 6):
                xs.append(x)
                ys.append(y)
    if not xs:
        return {"background found": False}
    x0, y0, x1, y1 = min(xs), min(ys), max(xs) + 1, max(ys) + 1
    sx, sy = (x1 - x0) / W, (y1 - y0) / H

    def at(x, y):     # the pixel at view point (x, y)
        return px[int(x0 + x * sx), int(y0 + (H - y) * sy)]

    def any_near(x, y, color, r=3):
        return any(close(at(x + dx, y + dy), color) for dx in range(-r, r + 1) for dy in range(-r, r + 1))

    white = sum(1 for x in range(30, 280, 2) for y in range(92, 110, 2) if close(at(x, y), (255, 255, 255), 60))
    para = sum(1 for x in range(30, 400, 2) for y in range(20, 60, 2) if close(at(x, y), (255, 255, 255), 80))
    return {
        "background found": True,
        "red circle (CGContextFillEllipseInRect)": any_near(80, 200, (230, 51, 51)),
        "green triangle (path)": any_near(210, 180, (51, 204, 77)),
        "blue square rotated by the CTM": any_near(335, 200, (64, 115, 242)) and any_near(335, 240, (64, 115, 242))
                                          and not any_near(300, 235, (64, 115, 242), 1),
        "yellow arc (CGContextAddArc)": any_near(80, 264, (255, 204, 26)),
        "white outline (CGPath)": any_near(8, 150, (255, 255, 255), 2),
        "headline (CTLine)": white > 40,
        "paragraph (CTFramesetter)": para > 40,
    }


if __name__ == "__main__":
    results = check(sys.argv[1])
    for k, ok in results.items():
        print(("ok   " if ok else "FAIL ") + k)
    sys.exit(0 if all(results.values()) else 1)

"""Check a run of the Swift app Sketch.app: python tests/check_sketch.py run.log shot.png
The log is the GUI script's output (with "dump"); the screenshot shows the window after 3 clicks."""
import sys

BOARD = (20, 26, 41)          # Board's background (0.08, 0.10, 0.16)
DOTS = [(51, 204, 102), (140, 140, 102), (230, 77, 102)]   # the three marks' colors

from alignment import aligned


def close(a, b, tol=40):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def check(log_path, shot_path):
    log = open(log_path, encoding="utf-8", errors="replace").read()
    rows = {line.split("'")[1]: line for line in log.splitlines()
            if line.startswith(("  label", "  button")) and "'" in line}

    def frame(text):
        return tuple(float(n) for n in rows[text].split("(")[1].split(")")[0].split(","))

    def near(a, b):
        return abs(a - b) < 0.02

    checks = {
        "applicationDidFinishLaunching(_:) ran": "Sketch (Swift) is running with 4 subviews" in log,
        "#selector actions update the label": "3 marks" in rows,
    }
    if "3 marks" in rows and "Add mark" in rows and "Clear" in rows:
        add, clear, label = (aligned(rows[t]) for t in ("Add mark", "Clear", "3 marks"))
        checks["anchors: button below the board"] = add[:2] == (16.0, 248.0)
        checks["anchors: buttons side by side"] = near(clear[0], add[0] + add[2] + 10) and clear[1] == add[1]
        checks["anchors: label after the buttons"] = near(label[0], clear[0] + clear[2] + 16)
        for text, line in rows.items():   # Win32: the native controls where the solver put them
            if " native=(" in line:
                nx, ny = (int(n) for n in line.split("native=(")[1].split(")")[0].split(","))
                fx, fy = frame(text)[:2]
                dx, dy = (5, 4) if "button" in line else (0, 0)          # (a push button's face is inside its frame)
                checks[f"native {text!r} placed"] = abs(nx - fx - dx) <= 1 and abs(ny - fy - dy) <= 1
    from PIL import Image

    img = Image.open(shot_path).convert("RGB")
    px = img.load()
    pts = [(x, y) for y in range(0, img.height, 2) for x in range(0, img.width, 2) if close(px[x, y], BOARD, 8)]
    checks["Board drew its background (draw(_:))"] = bool(pts)
    if pts:
        x0, y0 = min(p[0] for p in pts), min(p[1] for p in pts)

        def near(x, y, color, r=4):   # board coordinates (origin bottom left, 230 high)
            return any(close(px[int(x0 + x + dx), int(y0 + 230 - y + dy)], color)
                       for dx in range(-r, r + 1) for dy in range(-r, r + 1))
        for i, (mx, my) in enumerate([(70, 60), (140, 150), (210, 60)]):
            checks[f"dot {i + 1} (CGContext.fillEllipse)"] = near(mx, my, DOTS[i])
        checks["polyline (CGContext.addLine/strokePath)"] = near(105, 105, (255, 204, 26), 3)
        white = sum(1 for x in range(16, 190, 2) for y in range(200, 222, 2)
                    if close(px[int(x0 + x), int(y0 + 230 - y)], (255, 255, 255), 70))
        checks["CoreText title (CTLineDraw)"] = white > 30
    return checks


if __name__ == "__main__":
    results = check(sys.argv[1], sys.argv[2])
    for k, ok in results.items():
        print(("ok   " if ok else "FAIL ") + k)
    sys.exit(0 if all(results.values()) else 1)

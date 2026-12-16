"""CI helper: check how many orange dots Counter.app's -drawRect: painted in a screenshot.

    python tests/check_dots.py screenshot.png <expected count>
"""
import sys

from PIL import Image


def dots(path: str) -> int:
    img = Image.open(path).convert("RGB")
    best = 0
    for y in range(img.height):
        runs, inside = 0, False
        for x in range(img.width):
            r, g, b = img.getpixel((x, y))
            orange = r > 230 and 120 < g < 175 and b < 60
            if orange and not inside:
                runs += 1
            inside = orange
        best = max(best, runs)
    return best


if __name__ == "__main__":
    found, want = dots(sys.argv[1]), int(sys.argv[2])
    print(f"{sys.argv[1]}: {found} orange dots (expected {want})")
    sys.exit(0 if found == want else 1)

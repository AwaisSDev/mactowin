"""What Auto Layout places: the alignment rectangle inside a view's frame. The insets (left, top, right,
bottom) are what the nibs of shipped macOS programs show, where frames and constraints are both archived."""

INSETS = {"label": (2.0, 0.0, 2.0, 0.0), "button": (6.0, 5.0, 6.0, 7.0), "popup": (3.0, 1.0, 4.0, 4.0)}


def aligned(line: str):
    """(left, top, width, height) of the alignment rectangle, from a line of a window's dump."""
    x, y, w, h = (float(n) for n in line.split("(")[1].split(")")[0].split(","))
    left, top, right, bottom = INSETS[line.split()[0]]
    return tuple(round(n, 2) for n in (x + left, y + top, w - left - right, h - top - bottom))

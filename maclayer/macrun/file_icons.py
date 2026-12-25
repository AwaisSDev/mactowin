"""Icons of files: a folder, a page with its corner folded and the kind of file written on it, a program's own
icon, or the picture the running program declares for its kinds of documents."""

from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

from .appkit_extras import ImageState, _from_file, _new_image, _resources_dirs
from .foundation import info_plist, py_str
from .objc import Runtime, method

SIDE = 256
Pixels = Tuple[int, int, bytes]


# ======================================================================= pictures

def _canvas():
    from PIL import Image, ImageDraw

    im = Image.new("RGBA", (2 * SIDE, 2 * SIDE), (0, 0, 0, 0))
    return im, ImageDraw.Draw(im)


def _done(im) -> Pixels:
    im = im.resize((SIDE, SIDE), 1)                       # (drawn twice as large: smooth edges)
    return SIDE, SIDE, im.tobytes()


def _shade(im, top, bottom):
    """Paint what is drawn from one colour above to another below."""
    from PIL import Image

    box = im.getbbox()
    ramp = Image.new("RGBA", (1, im.height))
    for y in range(im.height):
        t = min(1.0, max(0.0, (y - box[1]) / max(1, box[3] - box[1])))
        ramp.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.paste(ramp.resize(im.size), (0, 0), im)
    return out


def folder() -> Pixels:
    from PIL import Image

    back, draw = _canvas()
    draw.rounded_rectangle((26, 74, 250, 200), 26, fill=(255,) * 4)
    draw.rounded_rectangle((26, 108, 486, 420), 26, fill=(255,) * 4)
    back = _shade(back, (62, 158, 214), (52, 146, 204))
    front, draw = _canvas()
    draw.rounded_rectangle((26, 150, 486, 440), 26, fill=(255,) * 4)
    return _done(Image.alpha_composite(back, _shade(front, (124, 205, 245), (86, 178, 228))))


def _font(size: int):
    from PIL import ImageFont

    try:
        return ImageFont.load_default(size)
    except (TypeError, OSError):                          # (an old Pillow: letters of one size only)
        return None


def page(label: str = "", lines: bool = False, picture: bool = False) -> Pixels:
    """A sheet of paper; `label` stands at its foot."""
    im, draw = _canvas()
    edge, fold = (168, 172, 178, 255), 104
    outline = [(84, 20), (428 - fold, 20), (428, 20 + fold), (428, 492), (84, 492)]
    draw.polygon(outline, fill=(252, 252, 253, 255))
    draw.line(outline + outline[:1], fill=edge, width=6, joint="curve")
    draw.polygon([(428 - fold, 20), (428 - fold, 20 + fold), (428, 20 + fold)], fill=(226, 229, 233, 255))
    draw.line([(428 - fold, 20), (428 - fold, 20 + fold), (428, 20 + fold)], fill=edge, width=6, joint="curve")
    if lines:
        for i in range(6):
            draw.rectangle((128, 160 + 38 * i, 384 if i % 3 != 2 else 300, 170 + 38 * i), fill=(196, 200, 206, 255))
    if picture:
        draw.rectangle((124, 156, 388, 376), fill=(158, 208, 242, 255))
        draw.ellipse((310, 180, 356, 226), fill=(255, 226, 120, 255))
        draw.polygon([(124, 376), (212, 250), (286, 340), (326, 296), (388, 376)], fill=(98, 170, 104, 255))
    font = _font(76 if len(label) <= 4 else 54) if label else None
    if font is not None:
        draw.text((256, 440), label[:8].upper(), font=font, fill=(118, 122, 130, 255), anchor="mm")
    return _done(im)


def program() -> Pixels:
    im, draw = _canvas()
    draw.rounded_rectangle((52, 52, 460, 460), 92, fill=(255,) * 4)
    im = _shade(im, (250, 250, 252), (206, 210, 218))
    from PIL import ImageDraw

    draw = ImageDraw.Draw(im)
    grid = (150, 158, 172, 255)
    draw.rounded_rectangle((52, 52, 460, 460), 92, outline=grid, width=6)
    draw.ellipse((136, 136, 376, 376), outline=grid, width=8)
    for a, b in (((136, 256), (376, 256)), ((256, 136), (256, 376)), ((171, 171), (341, 341)), ((171, 341), (341, 171))):
        draw.line((a, b), fill=grid, width=6)
    return _done(im)


def command() -> Pixels:
    im, draw = _canvas()
    draw.rounded_rectangle((52, 84, 460, 428), 40, fill=(44, 46, 52, 255), outline=(150, 154, 162, 255), width=8)
    draw.line([(110, 160), (170, 206), (110, 252)], fill=(120, 232, 130, 255), width=20, joint="curve")
    draw.rectangle((196, 244, 290, 260), fill=(236, 238, 240, 255))
    return _done(im)


def drive() -> Pixels:
    im, draw = _canvas()
    draw.rounded_rectangle((60, 130, 452, 400), 34, fill=(255,) * 4)
    im = _shade(im, (226, 229, 234), (164, 170, 180))
    from PIL import ImageDraw

    draw = ImageDraw.Draw(im)
    draw.line((60, 330, 452, 330), fill=(130, 136, 146, 255), width=6)
    draw.ellipse((394, 354, 416, 376), fill=(110, 214, 110, 255))
    return _done(im)


PICTURES = {"png", "jpg", "jpeg", "gif", "tif", "tiff", "bmp", "heic", "webp", "icns", "svg", "psd", "ico"}
TEXTS = {"txt", "md", "rtf", "log", "c", "h", "m", "mm", "cpp", "swift", "py", "js", "ts", "json", "xml", "html", "css", "sh",
         "rb", "plist", "yml", "yaml", "csv", "tex", "strings", "nfo", "srt", "doc", "docx", "pages", "odt", "rtfd"}


# ======================================================================= which one

def _declared(R: Runtime, extension: str) -> Optional[ImageState]:
    """The icon the running program names for documents of its own."""
    for t in info_plist(R).get("CFBundleDocumentTypes", []):
        if not isinstance(t, dict) or extension not in [str(e).lower() for e in t.get("CFBundleTypeExtensions", [])]:
            continue
        name = t.get("CFBundleTypeIconFile")
        for folder_ in _resources_dirs(R) if name else []:
            for file in (name, f"{name}.icns"):
                st = _from_file(R, os.path.join(folder_, file), "")
                if st is not None:
                    return st
    return None


def _programs_own(host: str) -> Optional[ImageState]:
    import plistlib

    try:
        with open(os.path.join(host, "Contents", "Info.plist"), "rb") as f:
            name = plistlib.load(f).get("CFBundleIconFile") or "AppIcon"
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    for file in (name, f"{name}.icns"):
        st = _from_file(None, os.path.join(host, "Contents", "Resources", str(file)), "")
        if st is not None:
            return st
    return None


def _icon(R: Runtime, key, make) -> int:
    kept: Dict = R.data_cells.setdefault("file-icons", {})
    if key not in kept:
        made = make()
        if not isinstance(made, ImageState):
            st = ImageState()
            st.rgba, st.loaded, made = made, True, st
        made.name, made.template = "", False
        kept[key] = made
    from copy import copy

    st = copy(kept[key])                                  # (programs change the size of the image they get)
    st.size = (32.0, 32.0)
    return _new_image(R, st)


def for_extension(R: Runtime, extension: str) -> int:
    e = extension.lower().lstrip(".")
    if e == "app":
        return _icon(R, "program", program)
    return _icon(R, ("page", e), lambda: _declared(R, e) or page(e, e in TEXTS, e in PICTURES))


def for_file(R: Runtime, path: str) -> int:
    host, name = R.m.map_path(path), path.rstrip("/").rsplit("/", 1)[-1]
    extension = name.rsplit(".", 1)[-1] if "." in name[1:] else ""
    if name.endswith(".app") and os.path.isdir(host):
        return _icon(R, ("program", host), lambda: _programs_own(host) or program())
    if os.path.isdir(host) and (not extension or extension.lower() not in ("rtfd", "bundle", "plugin", "framework", "pkg")):
        return _icon(R, "drive", drive) if path in ("/", "") else _icon(R, "folder", folder)
    if os.path.isfile(host) and not extension and os.name != "nt" and os.access(host, os.X_OK):
        return _icon(R, "command", command)
    return for_extension(R, extension)


def for_type(R: Runtime, name: str) -> int:
    """A file name extension, a uniform type identifier, or four letters in quotes as Mac OS 9 had them."""
    plain = name.strip("'")
    if plain in ("fldr", "ofld", "public.folder", "public.directory"):
        return _icon(R, "folder", folder)
    if plain in ("APPL", "com.apple.application-bundle", "com.apple.application"):
        return _icon(R, "program", program)
    if plain in ("public.unix-executable", "public.executable"):
        return _icon(R, "command", command)
    if plain in ("hdsk", "public.volume"):
        return _icon(R, "drive", drive)
    if name.startswith("'"):
        return for_extension(R, "")
    if "." in name.strip("."):
        from .uniform_types import extensions

        return for_extension(R, (extensions(R, name) or [""])[0])
    return for_extension(R, name)


# ======================================================================= NSWorkspace

@method("NSWorkspace", "iconForFile:", "iconForFiles:")
def _icon_for_file(R, obj, sel):
    from .foundation_collections import _items

    if sel == "iconForFile:":
        return R.ret(for_file(R, py_str(R, R.x(2))) if R.x(2) else 0)
    paths = [py_str(R, p) for p in _items(R, R.x(2))] if R.x(2) else []
    icons = {p.rsplit(".", 1)[-1] if "." in p.rsplit("/", 1)[-1] else "" for p in paths}
    R.ret(for_file(R, paths[0]) if len(paths) == 1 or paths and len(icons) == 1 else for_extension(R, ""))


@method("NSWorkspace", "iconForFileType:")
def _icon_for_type(R, obj, sel):
    R.ret(for_type(R, py_str(R, R.x(2)) if R.x(2) else ""))


@method("NSWorkspace", "iconForContentType:")
def _icon_for_content(R, obj, sel):
    R.ret(for_type(R, py_str(R, R.send(R.x(2), "identifier")) if R.x(2) else ""))

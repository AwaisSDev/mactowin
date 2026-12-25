"""CGColorSpace: colours are kept as sRGB here; those given in another space are converted when they are made."""

from __future__ import annotations

from typing import Tuple

from .foundation import new_string, py_str
from .libsystem import libc
from .objc import Runtime, _R, host_class, method


class Space(int):
    """The number of components, and the name of the space (macOS's, without kCGColorSpace)."""
    name = ""

    @staticmethod
    def of(components: int, name: str) -> "Space":
        s = Space(components)
        s.name = name
        return s


def space(R: Runtime, name: str) -> int:
    """The space of a name; there is one object for each."""
    known = R.data_cells.setdefault("color spaces", {})                               # type: ignore[assignment]
    if name not in known:                                                             # type: ignore[operator]
        obj = known[name] = R.alloc(R.host("__CGColorSpace"))                         # type: ignore[index]
        R.state[obj] = Space.of(1 if "Gray" in name or "Grey" in name else 4 if "CMYK" in name else 3, name)
    return known[name]                                                                # type: ignore[index]


def space_name(R: Runtime, obj: int) -> str:
    return getattr(R.state.get(obj), "name", "")


# ----------------------------------------------------------------------- numbers

def curved(v: float) -> float:
    """From light to the numbers sRGB has for it (negative ones and those above 1 go on alike)."""
    a = abs(v)
    out = 12.92 * a if a <= 0.0031308 else 1.055 * a ** (1 / 2.4) - 0.055
    return out if v >= 0 else -out


def linear(v: float) -> float:
    a = abs(v)
    out = a / 12.92 if a <= 0.04045 else ((a + 0.055) / 1.055) ** 2.4
    return out if v >= 0 else -out


_FROM_P3 = ((1.2249401763, -0.2249401763, 0.0), (-0.0420569547, 1.0420569547, 0.0), (-0.0196375546, -0.0786360456, 1.0982736002))
_TO_P3 = ((0.8224619688, 0.1775380312, 0.0), (0.0331941989, 0.9668058011, 0.0), (0.0170826307, 0.0723974407, 0.9105199286))


def _through(m, rgb) -> Tuple[float, float, float]:
    light = [linear(v) for v in rgb]
    out = [sum(k * v for k, v in zip(row, light)) for row in m]
    return curved(out[0]), curved(out[1]), curved(out[2])


def to_srgb(rgba: tuple, name: str) -> tuple:
    """A colour given in a space, in sRGB."""
    if "Linear" in name:
        rgba = tuple(curved(v) for v in rgba[:3]) + (rgba[3],)
    if "DisplayP3" in name:
        out = _through(_FROM_P3, rgba[:3])
        # (what sRGB does not have is cut off, as a screen without the wider range does)
        rgba = tuple(round(min(1.0, max(0.0, v)), 6) for v in out) + (rgba[3],) if "Extended" not in name else out + (rgba[3],)
    return rgba


def from_srgb(rgba: tuple, name: str) -> tuple:
    if "DisplayP3" in name:
        rgba = _through(_TO_P3, rgba[:3]) + (rgba[3],)
    if "Linear" in name:
        rgba = tuple(linear(v) for v in rgba[:3]) + (rgba[3],)
    return rgba


# ----------------------------------------------------------------------- the functions

_MADE = {"CGColorSpaceCreateDeviceRGB": "SRGB", "CGColorSpaceCreateDeviceGray": "GenericGrayGamma2_2", "CGColorSpaceCreateDeviceCMYK": "GenericCMYK",
         "CGColorGetColorSpace": "SRGB", "CGColorSpaceCreatePattern": "SRGB", "CGColorSpaceCreateCalibratedRGB": "SRGB", "CGColorSpaceCreateLab": "SRGB",
         "CGColorSpaceCreateCalibratedGray": "GenericGrayGamma2_2"}


@libc(*_MADE)
def _made(L):
    R = _R(L)
    if L.stub_kind == "CGColorGetColorSpace":
        return L.ret(space(R, getattr(R.state.get(L.arg(0)), "space", "SRGB")) if L.arg(0) else 0)
    L.ret(space(R, _MADE[L.stub_kind]))


@libc("CGColorSpaceCreateWithName")
def _named(L):
    R = _R(L)
    name = py_str(R, L.arg(0)) if L.arg(0) and R.is_kind(L.arg(0), "NSString") else "SRGB"
    L.ret(space(R, name.replace("kCGColorSpace", "") or "SRGB"))


@libc("CGColorSpaceGetName", "CGColorSpaceCopyName")
def _name(L):
    R = _R(L)
    name = space_name(R, L.arg(0))
    if not name:
        return L.ret(0)
    texts = R.data_cells.setdefault("color space names", {})                          # type: ignore[assignment]
    if name not in texts:                                                             # type: ignore[operator]
        texts[name] = new_string(R, "kCGColorSpace" + name)                           # type: ignore[index]
    L.ret(texts[name])                                                                # type: ignore[index]


@libc("CGColorSpaceCreateExtended", "CGColorSpaceCreateLinearized", "CGColorSpaceCreateExtendedLinearized")
def _like(L):
    R = _R(L)
    name = space_name(R, L.arg(0)) or "SRGB"
    plain = name.replace("Extended", "").replace("Linear", "")
    L.ret(space(R, L.stub_kind[len("CGColorSpaceCreate"):].replace("ized", "") + plain))


@libc("CGColorSpaceGetModel")
def _model(L):
    L.ret({1: 0, 3: 1, 4: 2}.get(_R(L).state.get(L.arg(0)), 1))            # monochrome, RGB, CMYK


@libc("CGColorSpaceGetNumberOfComponents")
def _components(L):
    L.ret(int(_R(L).state.get(L.arg(0)) or 3))


@libc("CGColorSpaceIsWideGamutRGB", "CGColorSpaceUsesExtendedRange")
def _wide(L):
    name = space_name(_R(L), L.arg(0))
    L.ret(int("Extended" in name or L.stub_kind.endswith("RGB") and "DisplayP3" in name))


@libc("CGColorSpaceIsHLGBased", "CGColorSpaceUsesITUR_2100TF", "CGColorSpaceIsPQBased", "CGColorSpaceIsHDR")
def _no(L):
    L.ret(0)


@method("__CGColorSpace", "isEqual:")
def _same(R, obj, sel):
    other = R.x(2)
    R.ret(int(obj == other or bool(space_name(R, obj)) and space_name(R, obj) == space_name(R, other)))


@method("__CGColorSpace", "hash")
def _hash(R, obj, sel):
    R.ret(hash(space_name(R, obj)) & 0x7FFFFFFFFFFFFFFF)


class Tinted(tuple):
    """A colour's sRGB numbers, where its components are asked for in another space."""
    space = "SRGB"


@libc("CGColorCreateCopyByMatchingToColorSpace")
def _matching(L):
    """(space, intent, color, options)"""
    from .coregraphics import new_cgcolor

    R = _R(L)
    rgba = R.state.get(L.arg(2))
    if not isinstance(rgba, tuple):
        return L.ret(0)
    new = new_cgcolor(R, tuple(rgba))
    name = space_name(R, L.arg(0)) or "SRGB"
    if name not in ("SRGB", "ExtendedSRGB"):
        t = R.state[new] = Tinted(rgba)
        t.space = name
    else:
        t = R.state[new] = Tinted(rgba)
        t.space = name
    L.ret(new)


host_class("__CGColorSpace", "NSObject")

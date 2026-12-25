"""IOSurface: a picture in memory that several parts of a program share. A Metal texture made of one draws into it, a layer shows it."""

from __future__ import annotations

from typing import List, Optional, Tuple

from .foundation import py_str, to_python
from .foundation_collections import _cls_new, _new
from .libsystem import libc
from .objc import KNOWN_STRING_CONSTANTS, Runtime, _R, host_class

host_class("IOSurface", "NSObject")

KEYS = ("AllocSize", "Width", "Height", "BytesPerRow", "BytesPerElement", "ElementWidth", "ElementHeight", "Offset", "PlaneInfo", "PlaneWidth",
        "PlaneHeight", "PlaneBytesPerRow", "PlaneOffset", "PlaneSize", "PlaneBase", "PlaneBytesPerElement", "PlaneElementWidth",
        "PlaneElementHeight", "CacheMode", "IsGlobal", "PixelFormat", "PixelSizeCastingAllowed", "Name", "ColorSpace")
for _key in KEYS:
    KNOWN_STRING_CONSTANTS[f"_kIOSurface{_key}"] = KNOWN_STRING_CONSTANTS[f"_IOSurfacePropertyKey{_key}"] = f"IOSurface{_key}"

BGRA = 0x42475241
BYTES = {BGRA: 4, 0x52474241: 4, 0x52476841: 8, 0x6C313072: 4, 0x4C303038: 1}          # 'BGRA' 'RGBA' 'RGhA' 'l10r' 'L008'


class Surface:
    def __init__(self, width: int, height: int, fmt: int, element: int, row: int):
        self.width, self.height, self.format = width, height, fmt or BGRA
        self.element = element or BYTES.get(self.format, 4)
        self.row = row or (width * self.element + 15) // 16 * 16
        self.memory = 0                                   # in the program, once it looks
        self.textures: List[int] = []
        self.values: dict = {}
        self.locks = self.seed = 0
        self.R: Optional[Runtime] = None

    def base(self) -> int:
        if not self.memory:
            self.memory = self.R.m.alloc_data(self.row * self.height)
            drawn = self.drawn()
            if drawn:
                self.R.m.write(self.memory, drawn)
        return self.memory

    def drawn(self) -> Optional[bytes]:
        """What Metal drew into it."""
        from .metal import texture_bytes

        if not self.textures:
            return None
        st = self.R.state[self.textures[-1]]
        return texture_bytes(self.R, st, (0, 0, 0, self.width, self.height, 1), 0, 0, self.row, 0)

    def picture(self) -> Optional[Tuple[int, int, bytes]]:
        from PIL import Image

        data = self.drawn() or (self.R.m.read(self.memory, self.row * self.height) if self.memory else None)
        if data is None:
            return None
        size = (self.width, self.height)
        if self.element == 1:
            img = Image.frombytes("L", size, data, "raw", "L", self.row).convert("RGBA")
        elif self.element == 4:
            img = Image.frombytes("RGBA", size, data, "raw", "RGBA" if self.format == 0x52474241 else "BGRA", self.row)
        else:
            return None
        return self.width, self.height, img.tobytes()


def surface(R: Runtime, obj: int) -> Optional[Surface]:
    return R.state.get(("surface", obj)) if obj else None


def new_surface(R: Runtime, properties: int, obj: int = 0) -> int:
    said = to_python(R, properties) or {}

    def number(key: str) -> int:
        v = said.get("IOSurface" + key, 0)
        return int(v) if isinstance(v, (int, float)) else 0
    if number("Width") <= 0 or number("Height") <= 0:
        return 0
    s = Surface(number("Width"), number("Height"), number("PixelFormat"), number("BytesPerElement"), number("BytesPerRow"))
    s.R = R
    obj = obj or R.alloc(R.host("IOSurface"))
    R.state[("surface", obj)] = s
    return obj


@libc("IOSurfaceCreate")
def _create(L):
    L.ret(new_surface(_R(L), L.arg(0)))


@_new("IOSurface", "initWithProperties:")
def _init(R, obj, sel):
    R.ret(new_surface(R, R.x(2), obj))


@libc("IOSurfaceGetTypeID")
def _type(L):
    L.ret(0x105F)


NUMBERS = {"GetWidth": lambda s: s.width, "GetHeight": lambda s: s.height, "GetBytesPerRow": lambda s: s.row, "GetPixelFormat": lambda s: s.format,
           "GetBytesPerElement": lambda s: s.element, "GetElementWidth": lambda s: 1, "GetElementHeight": lambda s: 1,
           "GetAllocSize": lambda s: s.row * s.height, "GetPlaneCount": lambda s: 0, "GetSeed": lambda s: s.seed, "GetUseCount": lambda s: 1,
           "IsInUse": lambda s: 0, "GetBaseAddress": lambda s: s.base(), "GetWidthOfPlane": lambda s: s.width, "GetHeightOfPlane": lambda s: s.height,
           "GetBytesPerRowOfPlane": lambda s: s.row, "GetBytesPerElementOfPlane": lambda s: s.element, "GetBaseAddressOfPlane": lambda s: s.base()}
for _name, _number in NUMBERS.items():
    @libc(f"IOSurface{_name}")
    def _get(L, f=_number):
        s = surface(_R(L), L.arg(0))
        L.ret(f(s) if s else 0)

for _sel, _name in {"width": "GetWidth", "height": "GetHeight", "bytesPerRow": "GetBytesPerRow", "pixelFormat": "GetPixelFormat",
                    "bytesPerElement": "GetBytesPerElement", "elementWidth": "GetElementWidth", "elementHeight": "GetElementHeight",
                    "allocationSize": "GetAllocSize", "planeCount": "GetPlaneCount", "seed": "GetSeed", "isInUse": "IsInUse",
                    "baseAddress": "GetBaseAddress", "localUseCount": "GetUseCount"}.items():
    @_new("IOSurface", _sel)
    def _property(R, obj, sel, f=NUMBERS[_name]):
        s = surface(R, obj)
        R.ret(f(s) if s else 0)


def _lock(s: Optional[Surface], on: bool) -> None:
    if s is not None:
        s.locks += 1 if on else -1
        if not on:
            s.seed += 1


@libc("IOSurfaceLock", "IOSurfaceUnlock")
def _lock_function(L):
    _lock(surface(_R(L), L.arg(0)), L.stub_kind == "IOSurfaceLock")
    L.ret(0)


@_new("IOSurface", "lockWithOptions:seed:", "unlockWithOptions:seed:")
def _lock_method(R, obj, sel):
    _lock(surface(R, obj), sel.startswith("lock"))
    R.ret(0)


@libc("IOSurfaceSetPurgeable", "IOSurfaceIncrementUseCount", "IOSurfaceDecrementUseCount", "IOSurfaceAllowsPixelSizeCasting")
def _nothing(L):
    if L.stub_kind == "IOSurfaceSetPurgeable" and L.arg(2):
        L.m.write(L.arg(2), bytes(4))
    L.ret(0)


@_new("IOSurface", "setPurgeable:oldState:", "incrementUseCount", "decrementUseCount", "allowsPixelSizeCasting", "setAllAttachments:",
      "removeAllAttachments")
def _nothing_method(R, obj, sel):
    R.ret(0)


@libc("IOSurfaceSetValue")
def _set_value(L):
    R = _R(L)
    s = surface(R, L.arg(0))
    if s is not None:
        s.values[py_str(R, L.arg(1))] = R.send(L.arg(2), "retain") if L.arg(2) else 0


@libc("IOSurfaceCopyValue")
def _copy_value(L):
    R = _R(L)
    s = surface(R, L.arg(0))
    L.ret(s.values.get(py_str(R, L.arg(1)), 0) if s is not None else 0)


@_new("IOSurface", "setAttachment:forKey:")
def _attach(R, obj, sel):
    s = surface(R, obj)
    if s is not None:
        s.values[py_str(R, R.x(3))] = R.x(2)


@_new("IOSurface", "attachmentForKey:")
def _attachment(R, obj, sel):
    s = surface(R, obj)
    R.ret(s.values.get(py_str(R, R.x(2)), 0) if s is not None else 0)


@libc("IOSurfaceGetID")
def _id(L):
    known = _R(L).data_cells.setdefault("surface-ids", {})
    L.ret(known.setdefault(L.arg(0), len(known) + 1))


@libc("IOSurfaceLookup")
def _lookup(L):
    L.ret(next((obj for obj, n in _R(L).data_cells.get("surface-ids", {}).items() if n == L.arg(0) & 0xFFFFFFFF), 0))


@_cls_new("IOSurface", "supportsSecureCoding")
def _secure(R, cls, sel):
    R.ret(1)


@_new("_MTLDevice", "newTextureWithDescriptor:iosurface:plane:")
def _texture(R, obj, sel):
    from .metal import new_texture, props

    s, at = surface(R, R.x(3)), R.x(3)
    t = new_texture(R, obj, props(R, R.x(2))) if s is not None and R.x(2) else 0
    if t:
        R.state[t].surface = at
        s.textures = [t]
        if s.memory:
            _upload(R, t, s)
    R.ret(t)


def _upload(R: Runtime, texture: int, s: Surface) -> None:
    region = R.m.libc.malloc_(48)
    for i, v in enumerate((0, 0, 0, s.width, s.height, 1)):
        R.m.put_u64(region + 8 * i, v)
    R.send(texture, "replaceRegion:mipmapLevel:withBytes:bytesPerRow:", region, 0, s.memory, s.row)
    R.m.libc.free_(region)

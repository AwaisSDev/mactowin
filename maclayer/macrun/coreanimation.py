"""Core Animation: layers, what they show, and animations.

A layer is drawn by draw_layer() into a graphics context (graphics.ContextData), sublayers and all. A view with a
layer of its own is drawn between begin_view() and end_view(): the layer's background, shadow and pictures under the
view's own drawing, its border above the subviews (see Backend.compose).

An animation runs in the event loop's time: what a layer shows is its model values with the running animations'
values in their place. Layers with rotations in depth are drawn as seen straight from the front.
"""

from __future__ import annotations

import math
import struct
from typing import Dict, Iterator, List, Optional, Tuple

from . import appkit
from .appkit import Drawing, _changed, app_state, drawing, gui, view
from .coregraphics import new_cgcolor
from .foundation import new_array, new_number, new_string, py_str
from .graphics import IDENTITY, ContextData, Matrix, PathData, apply, concat, dashed
from .launch_services import moving, multiply, scaling, turning
from .libsystem import libc
from .objc import _HOST_CLASSES, Runtime, call_block, classmethod_, host_class, message_fallback, method

for _name, _super in (("CALayer", "NSObject"), ("CAShapeLayer", "CALayer"), ("CATextLayer", "CALayer"),
                      ("CAGradientLayer", "CALayer"), ("CAReplicatorLayer", "CALayer"), ("CAScrollLayer", "CALayer"),
                      ("CATiledLayer", "CALayer"), ("CATransformLayer", "CALayer"), ("CAEmitterLayer", "CALayer"),
                      ("CAEmitterCell", "NSObject"), ("CAConstraintLayoutManager", "NSObject"),
                      ("CATransaction", "NSObject"), ("CAAnimation", "NSObject"),
                      ("CAPropertyAnimation", "CAAnimation"), ("CABasicAnimation", "CAPropertyAnimation"),
                      ("CAKeyframeAnimation", "CAPropertyAnimation"), ("CASpringAnimation", "CABasicAnimation"),
                      ("CAAnimationGroup", "CAAnimation"), ("CATransition", "CAAnimation"),
                      ("CAMediaTimingFunction", "NSObject"), ("CAValueFunction", "NSObject")):
    if _name not in _HOST_CLASSES:
        host_class(_name, _super)

T3 = Tuple[float, ...]
IDENTITY3: T3 = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
BLACK, CLEAR = (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0, 0.0)

# property -> (kind, default). Kinds: @ object, C colour (kept as rgba), P path, S string, i integer, b boolean, f float,
# d CGFloat, p point, s size, r rectangle, T CATransform3D
LAYER = {
    "bounds": ("r", (0.0, 0.0, 0.0, 0.0)), "position": ("p", (0.0, 0.0)), "zPosition": ("d", 0.0),
    "anchorPoint": ("p", (0.5, 0.5)), "anchorPointZ": ("d", 0.0), "transform": ("T", IDENTITY3),
    "sublayerTransform": ("T", IDENTITY3), "hidden": ("b", False), "doubleSided": ("b", True), "geometryFlipped": ("b", False),
    "mask": ("@", 0), "masksToBounds": ("b", False), "contents": ("@", 0), "contentsRect": ("r", (0.0, 0.0, 1.0, 1.0)),
    "contentsGravity": ("S", "resize"), "contentsScale": ("d", 1.0), "contentsCenter": ("r", (0.0, 0.0, 1.0, 1.0)),
    "contentsFormat": ("S", "RGBA8"), "minificationFilter": ("S", "linear"), "magnificationFilter": ("S", "linear"),
    "minificationFilterBias": ("f", 0.0), "opaque": ("b", False), "needsDisplayOnBoundsChange": ("b", False),
    "drawsAsynchronously": ("b", False), "edgeAntialiasingMask": ("i", 15), "allowsEdgeAntialiasing": ("b", False),
    "backgroundColor": ("C", None), "cornerRadius": ("d", 0.0), "maskedCorners": ("i", 15), "cornerCurve": ("S", "circular"),
    "borderWidth": ("d", 0.0), "borderColor": ("C", BLACK), "opacity": ("f", 1.0), "allowsGroupOpacity": ("b", True),
    "compositingFilter": ("@", 0), "filters": ("@", 0), "backgroundFilters": ("@", 0), "shouldRasterize": ("b", False),
    "rasterizationScale": ("d", 1.0), "shadowColor": ("C", BLACK), "shadowOpacity": ("f", 0.0), "shadowOffset": ("s", (0.0, -3.0)),
    "shadowRadius": ("d", 3.0), "shadowPath": ("P", 0), "autoresizingMask": ("i", 0), "layoutManager": ("@", 0),
    "constraints": ("@", 0), "actions": ("@", 0), "name": ("@", 0), "delegate": ("@", 0), "style": ("@", 0),
    "wantsExtendedDynamicRangeContent": ("b", False), "toneMapMode": ("S", "automatic"),
    "contentsMultiplyColor": ("C", None), "contentsSwizzle": ("S", "RGBA"), "contentsScaling": ("S", "stretch"), "contentsMaximumDesiredEDR": ("d", 1.0),
    "allowsGroupBlending": ("b", True), "allowsInPlaceFiltering": ("b", False), "updatesAsynchronously": ("b", False),
    # CAMediaTiming
    "beginTime": ("d", 0.0), "duration": ("d", 0.0), "speed": ("f", 1.0), "timeOffset": ("d", 0.0), "repeatCount": ("f", 0.0),
    "repeatDuration": ("d", 0.0), "autoreverses": ("b", False), "fillMode": ("S", "removed"),
}
KINDS = {
    "CAShapeLayer": {
        "path": ("P", 0), "fillColor": ("C", BLACK), "fillRule": ("S", "non-zero"), "strokeColor": ("C", None),
        "strokeStart": ("d", 0.0), "strokeEnd": ("d", 1.0), "lineWidth": ("d", 1.0), "miterLimit": ("d", 10.0),
        "lineCap": ("S", "butt"), "lineJoin": ("S", "miter"), "lineDashPhase": ("d", 0.0), "lineDashPattern": ("@", 0)},
    "CATextLayer": {
        "string": ("@", 0), "font": ("@", 0), "fontSize": ("d", 36.0), "foregroundColor": ("C", (1.0, 1.0, 1.0, 1.0)),
        "wrapped": ("b", False), "truncationMode": ("S", "none"), "alignmentMode": ("S", "natural"),
        "allowsFontSubpixelQuantization": ("b", False)},
    "CAGradientLayer": {
        "colors": ("@", 0), "locations": ("@", 0), "startPoint": ("p", (0.5, 0.0)), "endPoint": ("p", (0.5, 1.0)),
        "type": ("S", "axial")},
    "CAReplicatorLayer": {
        "instanceCount": ("i", 1), "preservesDepth": ("b", False), "instanceDelay": ("d", 0.0),
        "instanceTransform": ("T", IDENTITY3), "instanceColor": ("C", (1.0, 1.0, 1.0, 1.0)), "instanceRedOffset": ("f", 0.0),
        "instanceGreenOffset": ("f", 0.0), "instanceBlueOffset": ("f", 0.0), "instanceAlphaOffset": ("f", 0.0)},
    "CAScrollLayer": {"scrollMode": ("S", "both")},
    "CATiledLayer": {"levelsOfDetail": ("i", 1), "levelsOfDetailBias": ("i", 0), "tileSize": ("s", (256.0, 256.0))},
    # kept, and nothing of it drawn
    "CAEmitterLayer": {
        "emitterCells": ("@", 0), "birthRate": ("f", 1.0), "lifetime": ("f", 1.0), "emitterPosition": ("p", (0.0, 0.0)),
        "emitterZPosition": ("d", 0.0), "emitterSize": ("s", (0.0, 0.0)), "emitterDepth": ("d", 0.0),
        "emitterShape": ("S", "point"), "emitterMode": ("S", "volume"), "renderMode": ("S", "unordered"),
        "velocity": ("f", 1.0), "scale": ("f", 1.0), "spin": ("f", 1.0), "seed": ("i", 0)},
}
TIMING = {k: LAYER[k] for k in ("beginTime", "speed", "timeOffset", "repeatCount", "repeatDuration", "autoreverses", "fillMode")}
ANIMATION = {
    **TIMING, "duration": ("d", 0.0), "delegate": ("@", 0), "removedOnCompletion": ("b", True), "timingFunction": ("@", 0),
    "keyPath": ("@", 0), "additive": ("b", False), "cumulative": ("b", False), "valueFunction": ("@", 0),
    "fromValue": ("@", 0), "toValue": ("@", 0), "byValue": ("@", 0),
    "values": ("@", 0), "path": ("P", 0), "keyTimes": ("@", 0), "timingFunctions": ("@", 0), "calculationMode": ("S", "linear"),
    "tensionValues": ("@", 0), "continuityValues": ("@", 0), "biasValues": ("@", 0), "rotationMode": ("S", ""),
    "mass": ("d", 1.0), "stiffness": ("d", 100.0), "damping": ("d", 10.0), "initialVelocity": ("d", 0.0),
    "allowsOverdamping": ("b", False),
    "animations": ("@", 0), "type": ("S", "fade"), "subtype": ("S", ""), "startProgress": ("f", 0.0), "endProgress": ("f", 1.0),
    "filter": ("@", 0),
}
# What changes over a moment by itself in a layer that shows, and is not a view's own.
IMPLICIT = {"bounds", "position", "zPosition", "anchorPoint", "transform", "sublayerTransform", "opacity", "backgroundColor",
            "cornerRadius", "borderWidth", "borderColor", "shadowColor", "shadowOpacity", "shadowOffset", "shadowRadius",
            "fillColor", "strokeColor", "strokeStart", "strokeEnd", "lineWidth", "hidden", "contentsRect"}
REDRAWN_WHEN = 1 / 60


class Running:
    """An animation at work on a layer."""

    def __init__(self, obj: int, begin: float, props: dict, parts: List["Running"], cls: str):
        self.obj, self.begin, self.props, self.parts, self.cls = obj, begin, props, parts, cls
        self.values: List = []
        self.times: List[float] = []
        self.curves: List[Tuple[float, float, float, float]] = []
        self.started = False
        self.group: Optional["Transaction"] = None

    @property
    def once(self) -> float:
        return self.props.get("duration") or 0.25

    @property
    def total(self) -> float:
        p = self.props
        lasts = self.once * (2 if p.get("autoreverses") else 1)
        lasts = p["repeatDuration"] if p.get("repeatDuration") else lasts * (p.get("repeatCount") or 1.0)
        return lasts / (abs(p.get("speed", 1.0)) or 1e-9)


class Layer:
    def __init__(self, obj: int, table: dict):
        self.obj, self.table = obj, table
        self.props: dict = {}
        self.sublayers: List[int] = []
        self.superlayer = 0
        self.view = 0                                      # the view whose layer it is
        self.dirty = False                                 # -display is due
        self.unlaid = False                                # -layoutSublayers is due
        self.backing: Optional[Tuple[int, int, bytes]] = None  # what the program drew: pixels
        self.running: Dict[str, Running] = {}
        self.extra: Dict[str, int] = {}                    # setValue:forKey: of any key
        self.model = 0                                     # a presentation layer's
        self.shown = False                                 # it has been drawn: changes are seen
        self.texts: List[list] = []                        # what is written in it, if a script may ask: [text, x, y, width, height]
        self.picture = None                                # a function that answers (width, height, rgba): Metal's

    def __getitem__(self, name: str):
        if name in self.props:
            return self.props[name]
        return self.table[name][1]


def overridden(R: Runtime, obj: int, sel: str) -> bool:
    """Whether the program's own class answers this message."""
    found = R.lookup(R.class_of(obj), sel)
    return bool(found and found[0] == "guest")


def table_of(R: Runtime, obj: int) -> dict:
    c = R.class_of(obj)
    while c is not None:
        if c.name in KINDS:
            return {**LAYER, **KINDS[c.name]}
        c = c.superclass
    return LAYER


def layer(R: Runtime, obj: int) -> Layer:
    st = R.state.get(obj)
    if not isinstance(st, Layer):
        st = R.state[obj] = Layer(obj, table_of(R, obj))
    return st


def layer_of(R: Runtime, v) -> Optional[Layer]:
    """The layer of a view, once it has one."""
    obj = R.state.get(("layer", v.obj), 0)
    return layer(R, obj) if obj else None


# ======================================================================= properties

def rgba_of(R: Runtime, color: int) -> Optional[tuple]:
    st = R.state.get(color) if color else None
    if isinstance(st, tuple) and len(st) == 4:
        return st
    return None


def argument(R: Runtime, kind: str):
    if kind == "d":
        return R.d(0)
    if kind == "f":
        return struct.unpack("<f", struct.pack("<d", R.d(0))[:4])[0]
    if kind in "ps":
        return R.d(0), R.d(1)
    if kind == "r":
        return R.d(0), R.d(1), R.d(2), R.d(3)
    if kind == "T":
        return struct.unpack("<16d", R.m.read(R.x(2), 128))
    if kind == "b":
        return bool(R.x(2) & 0xFF)
    if kind == "C":
        return rgba_of(R, R.x(2))
    if kind == "S":
        return py_str(R, R.x(2)) if R.x(2) else ""
    if kind == "i":
        return R.x(2) & 0xFFFFFFFF
    if kind == "P" and R.x(2):                             # (the program may go on with a mutable one)
        copy = R.alloc(R.host("__CGPath"))
        R.state[copy] = R.state[R.x(2)].copy()
        return copy
    return R.x(2)


def answer(R: Runtime, kind: str, value) -> None:
    if kind == "d":
        R.ret_d(value)
    elif kind == "f":
        R.ret_f(value)
    elif kind in "psr":
        R.ret_d(*value)
    elif kind == "T":
        R.m.write(R.x(8), struct.pack("<16d", *value))
    elif kind == "C":
        R.ret(new_cgcolor(R, value) if value is not None else 0)
    elif kind == "S":
        R.ret(new_string(R, value) if value else 0)
    else:
        R.ret(int(value))


def boxed(R: Runtime, kind: str, value) -> int:
    """A property's value as an object, for key-value coding."""
    if kind in "df":
        return new_number(R, value, "d")
    if kind in "ib":
        return new_number(R, value)
    if kind == "C":
        return new_cgcolor(R, value) if value is not None else 0
    if kind == "S":
        return new_string(R, value) if value else 0
    if kind in "psr":
        what = {"p": "valueWithPoint:", "s": "valueWithSize:", "r": "valueWithRect:"}[kind]
        return R.send(R.host("NSValue").addr, what, fargs=value)
    if kind == "T":
        obj = R.alloc(R.host("NSValue"))
        R.state[obj] = ("CATransform3D", tuple(value))
        return obj
    return int(value)


def unboxed(R: Runtime, kind: str, obj: int):
    """The value in an object given for a property (None: not one)."""
    if kind == "C":
        return rgba_of(R, obj)
    if not obj:
        return None
    if kind == "S":
        return py_str(R, obj)
    if kind in "@P":
        return obj
    st = R.state.get(obj)
    if kind == "T":
        return st[1] if isinstance(st, tuple) and len(st) == 2 and st[0] == "CATransform3D" else None
    if kind in "psr":
        n = 4 if kind == "r" else 2
        fits = isinstance(st, tuple) and len(st) == 2 and isinstance(st[1], tuple) and len(st[1]) == n
        return st[1] if fits else None
    if not R.responds(obj, "doubleValue"):
        return None
    number = R.send(obj, "doubleValue", float_result=True)
    return bool(number) if kind == "b" else int(number) if kind == "i" else number


def host_view(R: Runtime, st: Layer):
    """The view a layer shows in, or None."""
    seen = 0
    while st is not None and seen < 1000:
        if st.view:
            return view(R, st.view)
        st, seen = layer(R, st.superlayer) if st.superlayer else None, seen + 1
    return None


def touched(R: Runtime, st: Layer) -> None:
    v = host_view(R, st)
    if v is not None:
        _changed(R, v)


def now(R: Runtime) -> float:
    """CACurrentMediaTime(), which passes as the event loop's timers do."""
    import time

    backend = app_state(R).backend
    if backend is None:
        return time.monotonic()
    return R.data_cells["media-time"] + backend.clock()


@libc("CACurrentMediaTime")
def _media_time(L):
    L.m.objc.ret_d(now(L.m.objc))


def put(R: Runtime, st: Layer, name: str, value) -> None:
    old = st[name]
    st.props[name] = value
    if name == "bounds" and tuple(old[2:]) != tuple(value[2:]):
        resized(R, st, old, value)
    if name in ("contents", "sublayerTransform") and st.picture is None:
        st.backing = None if name == "contents" else st.backing
    if old != value:
        if name in IMPLICIT and st.shown and not st.view and not st.model and host_view(R, st) is not None:
            implicit(R, st, name, old, value)
        touched(R, st)


def resized(R: Runtime, st: Layer, old, new) -> None:
    st.unlaid = True
    if st["needsDisplayOnBoundsChange"]:
        st.dirty = True
    for child in st.sublayers:                             # the springs and struts of autoresizingMask
        c = layer(R, child)
        mask = c["autoresizingMask"]
        if mask:
            x, y, w, h = frame(c)
            put_frame(R, c, _stretched(x, w, old[2], new[2], mask) + _stretched(y, h, old[3], new[3], mask >> 3))


def _stretched(at: float, size: float, old: float, new: float, mask: int) -> Tuple[float, float]:
    """One axis: bit 0 the space before may grow, bit 1 the size, bit 2 the space after."""
    parts = [at if mask & 1 else 0.0, size if mask & 2 else 0.0, old - at - size if mask & 4 else 0.0]
    n, more = sum(1 for bit in (1, 2, 4) if mask & bit), new - old
    if not n:
        return at, size
    total = sum(parts)
    share = [more * p / total if total > 0 else more / n * bool(mask & bit) for p, bit in zip(parts, (1, 2, 4))]
    return at + share[0], max(0.0, size + share[1])


def _define(classes, table) -> None:
    for name, (kind, _default) in table.items():
        cap = name[0].upper() + name[1:]
        getters = [name] + (["is" + cap] if kind == "b" else [])

        def get(R, obj, sel, name=name, kind=kind):
            answer(R, kind, layer(R, obj)[name])

        def set_(R, obj, sel, name=name, kind=kind):
            put(R, layer(R, obj), name, argument(R, kind))
        method(classes, *getters)(get)
        method(classes, f"set{cap}:")(set_)


_define("CALayer", LAYER)
for _name, _table in KINDS.items():
    _define(_name, _table)


@message_fallback
def _own_property(R: Runtime, obj: int, c, sel: str) -> bool:
    """The properties a program adds to a layer or an animation class with @dynamic: they have accessors without code."""
    if c.is_meta or not c.guest or not (R.is_kind(obj, "CALayer") or R.is_kind(obj, "CAAnimation")):
        return False
    setter = sel.startswith("set") and sel.endswith(":") and sel.count(":") == 1
    name = sel[3].lower() + sel[4:-1] if setter else sel
    k, attributes = c, None
    while k is not None and k.guest and attributes is None:
        attributes = property_types(R, k).get(name)
        k = k.superclass
    if attributes is None:
        return False
    kind = {"d": "d", "f": "f", "@": "@", "B": "b", "c": "b", "{CGPoint": "p", "{CGSize": "s", "{CGRect": "r",
            "{CATransform3D": "T"}.get(attributes.split("=")[0] if attributes[0] == "{" else attributes[0], "i")
    own = R.state.setdefault(("own-properties", obj), {})
    if setter:
        own[name] = argument(R, kind)
        if R.is_kind(obj, "CALayer") and R.send(R.class_of(obj).addr, "needsDisplayForKey:", new_string(R, name)) & 0xFF:
            R.send(obj, "setNeedsDisplay")
        R.ret(0)
        return True
    zero = {"p": (0.0, 0.0), "s": (0.0, 0.0), "r": (0.0,) * 4, "T": IDENTITY3, "d": 0.0, "f": 0.0}
    answer(R, kind, own.get(name, zero.get(kind, 0)))
    return True


def property_types(R: Runtime, c) -> Dict[str, str]:
    """name -> type of the properties a class of the program declares."""
    cells = R.data_cells.setdefault("property-types", {})
    if c.addr not in cells:
        found = cells[c.addr] = {}
        count = R.m.alloc_data(8)
        stub = R.m.stub_for("_class_copyPropertyList")
        table = R.m.call(stub, c.addr, count)
        for i in range(R.m.u32(count)):
            entry = R.m.u64(table + 8 * i)
            attributes = R.m.cstr(R.m.u64(entry + 8)).decode("utf-8", "replace")
            found[R.m.cstr(R.m.u64(entry)).decode("utf-8", "replace")] = attributes[1:].split(",")[0]
    return cells[c.addr]


# ======================================================================= geometry

def matrix3(st: Layer, size=None) -> T3:
    """From the coordinates of a layer's box (its lower left corner, or upper left, at 0,0) to its superlayer's."""
    _x, _y, w, h = st["bounds"]
    (ax, ay), (px, py) = st["anchorPoint"], st["position"]
    return multiply(multiply(moving(-ax * w, -ay * h, -st["anchorPointZ"]), st["transform"]), moving(px, py, st["zPosition"]))


def flat(m: T3) -> Matrix:
    """What a transform does to a plane seen from the front."""
    w = m[15] or 1.0
    return m[0] / w, m[1] / w, m[4] / w, m[5] / w, m[12] / w, m[13] / w


def matrix(st: Layer) -> Matrix:
    return flat(matrix3(st))


def frame(st: Layer):
    from .graphics import transformed_rect

    _x, _y, w, h = st["bounds"]
    return transformed_rect(matrix(st), (0.0, 0.0, w, h))


def put_frame(R: Runtime, st: Layer, r) -> None:
    x, y, w, h = r
    ax, ay = st["anchorPoint"]
    a, b, c, d = matrix(st)[:4]
    if abs(b) < 1e-9 and abs(c) < 1e-9:                    # (with a rotation the frame is undefined to set)
        if a and d:
            w, h = w / abs(a), h / abs(d)
    bx, by = st["bounds"][:2]
    if (bx, by, w, h) != tuple(st["bounds"]):
        put(R, st, "bounds", (bx, by, w, h))
    m = flat(st["transform"])
    # where the anchor point lies: the new box's lower left corner has to come out at x, y
    corners = [apply(m[:4] + (0.0, 0.0), cx, cy) for cx in (-ax * w, (1 - ax) * w) for cy in (-ay * h, (1 - ay) * h)]
    put(R, st, "position", (x - min(p[0] for p in corners), y - min(p[1] for p in corners)))


def inner(st: Layer) -> Matrix:
    """From the coordinates sublayers have (the bounds') to those of the layer's box."""
    x, y, w, h = st["bounds"]
    m = (1.0, 0.0, 0.0, 1.0, -x, -y)
    if st["geometryFlipped"]:
        m = concat(m, (1.0, 0.0, 0.0, -1.0, 0.0, h))
    if st["sublayerTransform"] != IDENTITY3:
        ax, ay = st["anchorPoint"]
        m = concat(m, flat(multiply(multiply(moving(-ax * w, -ay * h, 0.0), st["sublayerTransform"]), moving(ax * w, ay * h, 0.0))))
    return m


def to_root(R: Runtime, st: Layer) -> Matrix:
    """From a layer's coordinates to those of the outermost layer over it."""
    m = concat(inner(st), matrix(st)) if st.superlayer else inner(st)
    while st.superlayer:
        st = layer(R, st.superlayer)
        m = concat(m, concat(inner(st), matrix(st)) if st.superlayer else inner(st))
    return m


@method("CALayer", "frame")
def _layer_frame(R, obj, sel):
    R.ret_d(*frame(layer(R, obj)))


@method("CALayer", "setFrame:")
def _layer_set_frame(R, obj, sel):
    put_frame(R, layer(R, obj), (R.d(0), R.d(1), R.d(2), R.d(3)))


@method("CALayer", "affineTransform")
def _layer_affine(R, obj, sel):
    R.m.write(R.x(8), struct.pack("<6d", *flat(layer(R, obj)["transform"])))


@method("CALayer", "setAffineTransform:")
def _layer_set_affine(R, obj, sel):
    a, b, c, d, x, y = struct.unpack("<6d", R.m.read(R.x(2), 48))
    put(R, layer(R, obj), "transform", (a, b, 0.0, 0.0, c, d, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, x, y, 0.0, 1.0))


@method("CALayer", "convertPoint:fromLayer:", "convertPoint:toLayer:", "convertRect:fromLayer:", "convertRect:toLayer:")
def _layer_convert(R, obj, sel):
    from .graphics import invert, transformed_rect

    here = to_root(R, layer(R, obj))
    there = to_root(R, layer(R, R.x(2))) if R.x(2) else IDENTITY
    m = concat(there, invert(here)) if "from" in sel else concat(here, invert(there))
    if "Point" in sel:
        return R.ret_d(*apply(m, R.d(0), R.d(1)))
    R.ret_d(*transformed_rect(m, (R.d(0), R.d(1), R.d(2), R.d(3))))


@method("CALayer", "convertTime:fromLayer:", "convertTime:toLayer:")
def _layer_convert_time(R, obj, sel):
    def local(st, t):
        while st is not None:
            speed = st["speed"] or 1.0
            t = (t - st["beginTime"]) * speed + st["timeOffset"]
            st = layer(R, st.superlayer) if st.superlayer else None
        return t

    def back(st, t):
        while st is not None:
            t = (t - st["timeOffset"]) / (st["speed"] or 1.0) + st["beginTime"]
            st = layer(R, st.superlayer) if st.superlayer else None
        return t
    here, other = layer(R, obj), layer(R, R.x(2)) if R.x(2) else None
    R.ret_d(local(here, back(other, R.d(0))) if "from" in sel else local(other, back(here, R.d(0))))


@method("CALayer", "containsPoint:")
def _layer_contains(R, obj, sel):
    x, y, w, h = layer(R, obj)["bounds"]
    R.ret(int(x <= R.d(0) < x + w and y <= R.d(1) < y + h))


@method("CALayer", "hitTest:")
def _layer_hit(R, obj, sel):
    from .graphics import invert

    def hit(st: Layer, px: float, py: float) -> int:
        """px, py: in the superlayer's coordinates."""
        if st["hidden"] or st["opacity"] <= 0:
            return 0
        bx, by = apply(invert(matrix(st)), px, py)
        w, h = st["bounds"][2:]
        inside = 0 <= bx < w and 0 <= by < h
        if inside or not st["masksToBounds"]:
            x, y = apply(invert(inner(st)), bx, by)
            for child in reversed(ordered(R, st)):
                found = hit(child, x, y)
                if found:
                    return found
        return st.obj if inside else 0
    R.ret(hit(layer(R, obj), R.d(0), R.d(1)))


@method("CALayer", "preferredFrameSize")
def _layer_preferred(R, obj, sel):
    R.ret_d(*frame(layer(R, obj))[2:])


@method("CATextLayer", "preferredFrameSize")
def _text_preferred(R, obj, sel):
    text = _attributed(R, layer(R, obj))
    if not text:
        return R.ret_d(0.0, 0.0)
    w, h = R.send(text, "size", full=True)[2][:2]
    R.ret_d(math.ceil(w), math.ceil(h))


# ======================================================================= the tree

@classmethod_("CALayer", "layer")
def _layer_new(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init"))


@method("CALayer", "init")
def _layer_init(R, obj, sel):
    layer(R, obj)
    R.ret(obj)


@method("CALayer", "initWithLayer:")
def _layer_init_copy(R, obj, sel):
    st, other = layer(R, obj), layer(R, R.x(2))
    st.props, st.extra, st.backing, st.picture = dict(other.props), dict(other.extra), other.backing, other.picture
    R.ret(obj)


@method("CALayer", "initWithCoder:")
def _layer_from_nib(R, obj, sel):
    layer(R, obj)
    R.ret(obj)


def detach(R: Runtime, st: Layer) -> None:
    if st.superlayer:
        parent = layer(R, st.superlayer)
        if st.obj in parent.sublayers:
            parent.sublayers.remove(st.obj)
        touched(R, parent)
        st.superlayer = 0
        parent.unlaid = True


def insert(R: Runtime, parent: Layer, child: int, at: Optional[int] = None) -> None:
    if not child:
        return
    st = layer(R, child)
    if at is not None and st.superlayer == parent.obj and parent.sublayers.index(child) < at:
        at -= 1
    detach(R, st)
    parent.sublayers.insert(len(parent.sublayers) if at is None else max(0, at), child)
    st.superlayer = parent.obj
    st.shown = False
    parent.unlaid = True
    touched(R, parent)


@method("CALayer", "addSublayer:")
def _layer_add(R, obj, sel):
    insert(R, layer(R, obj), R.x(2))


@method("CALayer", "insertSublayer:atIndex:")
def _layer_insert(R, obj, sel):
    insert(R, layer(R, obj), R.x(2), R.x(3) & 0xFFFFFFFF)


@method("CALayer", "insertSublayer:above:", "insertSublayer:below:")
def _layer_insert_by(R, obj, sel):
    st = layer(R, obj)
    above = sel.endswith("above:")
    if R.x(3) in st.sublayers:
        at = st.sublayers.index(R.x(3)) + above
    else:
        at = len(st.sublayers) if above else 0
    insert(R, st, R.x(2), at)


@method("CALayer", "replaceSublayer:with:")
def _layer_replace(R, obj, sel):
    st, old, new = layer(R, obj), R.x(2), R.x(3)
    if old in st.sublayers:
        at = st.sublayers.index(old)
        detach(R, layer(R, old))
        insert(R, st, new, at)


@method("CALayer", "removeFromSuperlayer")
def _layer_remove(R, obj, sel):
    detach(R, layer(R, obj))


@method("CALayer", "setSublayers:")
def _layer_set_sublayers(R, obj, sel):
    st, new = layer(R, obj), list(R.state.get(R.x(2)) or []) if R.x(2) else []
    for child in list(st.sublayers):
        detach(R, layer(R, child))
    for child in new:
        insert(R, st, child)


@method("CALayer", "sublayers")
def _layer_sublayers(R, obj, sel):
    st = layer(R, obj)
    R.ret(new_array(R, list(st.sublayers)) if st.sublayers else 0)


@method("CALayer", "superlayer")
def _layer_superlayer(R, obj, sel):
    R.ret(layer(R, obj).superlayer)


@method("CALayer", "modelLayer")
def _layer_model(R, obj, sel):
    R.ret(layer(R, obj).model or obj)


@method("CALayer", "presentationLayer")
def _layer_presentation(R, obj, sel):
    st = layer(R, obj)
    if st.model:
        return R.ret(obj)
    copy = R.send(R.send(R.class_of(obj).addr, "alloc"), "initWithLayer:", obj)
    c = layer(R, copy)
    c.model, c.props = obj, dict(shown_values(R, st).props)
    c.superlayer, c.sublayers = st.superlayer, list(st.sublayers)
    R.ret(copy)


def ordered(R: Runtime, st: Layer) -> List[Layer]:
    """The sublayers from back to front, without those that are views' (these are drawn as views)."""
    found = [layer(R, c) for c in st.sublayers]
    return sorted((c for c in found if not c.view), key=lambda c: c["zPosition"])


# ======================================================================= key-value coding: any key, and parts of values

PARTS = {"p": ("x", "y"), "s": ("width", "height"), "r": ("origin", "size")}


def _turns(m: T3) -> Dict[str, float]:
    return {"x": math.atan2(m[6], m[10]), "y": math.atan2(-m[2], math.hypot(m[0], m[1])), "z": math.atan2(m[1], m[0])}


def part_of(kind: str, value, path: List[str]) -> Tuple[str, object]:
    """(kind, value) of a part: bounds.size.width, transform.rotation.z."""
    if not path:
        return kind, value
    if kind == "T":
        what, axis = path[0], path[1] if len(path) > 1 else ""
        if what == "rotation":
            return "d", _turns(value)[axis or "z"]
        if what == "translation":
            return ("d", value[12 + "xyz".index(axis)]) if axis else ("s", (value[12], value[13]))
        if what == "scale":
            sizes = [math.sqrt(sum(value[4 * i + j] ** 2 for j in range(3))) for i in range(3)]
            return "d", sizes["xyz".index(axis)] if axis else sum(sizes) / 3
    if kind == "r":
        half = value[:2] if path[0] == "origin" else value[2:]
        return part_of("p" if path[0] == "origin" else "s", half, path[1:])
    if kind in "ps" and path[0] in PARTS[kind]:
        return "d", value[PARTS[kind].index(path[0])]
    raise KeyError(".".join(path))


def with_part(kind: str, value, path: List[str], new) -> object:
    if not path:
        return new
    if kind == "T":
        what, axis = path[0], path[1] if len(path) > 1 else ""
        if what == "translation":
            m = list(value)
            if axis:
                m[12 + "xyz".index(axis)] = new
            else:
                m[12], m[13] = new
            return tuple(m)
        sizes = [part_of("T", value, ["scale", a])[1] or 1e-9 for a in "xyz"]
        turns = _turns(tuple(v / sizes[i // 4] if i < 12 and i % 4 < 3 else v for i, v in enumerate(value)))
        if what == "scale":
            sizes = [new if not axis or a == axis else s for a, s in zip("xyz", sizes)]
        elif what == "rotation":
            turns[axis or "z"] = new
        m = scaling(*sizes)
        for axis_, vector in (("x", (1, 0, 0)), ("y", (0, 1, 0)), ("z", (0, 0, 1))):
            if turns[axis_]:
                m = multiply(m, turning(turns[axis_], *vector))
        return multiply(m, moving(value[12], value[13], value[14]))
    if kind == "r":
        half = with_part("p" if path[0] == "origin" else "s", value[:2] if path[0] == "origin" else value[2:], path[1:], new)
        return tuple(half) + tuple(value[2:]) if path[0] == "origin" else tuple(value[:2]) + tuple(half)
    at = PARTS[kind].index(path[0])
    return tuple(new if i == at else v for i, v in enumerate(value))


@method("CALayer", "valueForKeyPath:", "valueForKey:")
def _layer_value(R, obj, sel):
    st, path = layer(R, obj), py_str(R, R.x(2)).split(".")
    if path[0] == "frame":
        return R.ret(boxed(R, *part_of("r", frame(st), path[1:])))
    if path[0] in st.table:
        kind = st.table[path[0]][0]
        if len(path) == 1 or kind in "psrT":
            return R.ret(boxed(R, *part_of(kind, st[path[0]], path[1:])))
    if path[0] in st.extra:
        value = st.extra[path[0]]
        return R.ret(R.send(value, "valueForKeyPath:", new_string(R, ".".join(path[1:]))) if value and path[1:] else value)
    if path[0] == "sublayers" and len(path) > 1 and path[1] not in ("@count",):       # sublayers.name.property
        child = next((c for c in st.sublayers if layer(R, c)["name"] and py_str(R, layer(R, c)["name"]) == path[1]), 0)
        return R.ret(R.send(child, "valueForKeyPath:", new_string(R, ".".join(path[2:]))) if child and path[2:] else child)
    if not R.responds(obj, path[0]):
        return R.ret(0)                                    # a layer takes any key; nothing was set
    R.ret(R.send(obj, sel, R.x(2), cls=R.host("NSObject")))


@method("CALayer", "setValue:forKeyPath:", "setValue:forKey:")
def _layer_set_value(R, obj, sel):
    st, value, path = layer(R, obj), R.x(2), py_str(R, R.x(3)).split(".")
    if path[0] in st.table or path[0] == "frame":
        kind, old = ("r", frame(st)) if path[0] == "frame" else (st.table[path[0]][0], st[path[0]])
        want = part_of(kind, old, path[1:])[0] if path[1:] else kind
        new = unboxed(R, want, value)
        if new is None:
            new = (LAYER.get(path[0]) or ("", 0))[1] if not path[1:] else 0.0
        new = with_part(kind, old, path[1:], new)
        return put_frame(R, st, new) if path[0] == "frame" else put(R, st, path[0], new)
    if len(path) == 1 and not R.responds(obj, "set" + path[0][:1].upper() + path[0][1:] + ":"):
        st.extra[path[0]] = value
        return
    if len(path) > 1 and path[0] == "sublayers":
        for c in st.sublayers:
            if layer(R, c)["name"] and py_str(R, layer(R, c)["name"]) == path[1]:
                R.send(c, "setValue:forKeyPath:", value, new_string(R, ".".join(path[2:])))
        return
    R.send(obj, sel, value, R.x(3), cls=R.host("NSObject"))


@classmethod_("CALayer", "needsDisplayForKey:")
def _layer_needs_display_for(R, cls, sel):
    R.ret(0)


@classmethod_("CALayer", "defaultValueForKey:")
def _layer_default_value(R, cls, sel):
    known = LAYER.get(py_str(R, R.x(2)))
    R.ret(boxed(R, *known) if known else 0)


@classmethod_("CALayer", "defaultActionForKey:")
def _layer_default_action(R, cls, sel):
    R.ret(0)


@method("CALayer", "actionForKey:")
def _layer_action(R, obj, sel):
    """The delegate's, the layer's own, the class's."""
    st, key = layer(R, obj), R.x(2)
    if st["delegate"] and R.responds(st["delegate"], "actionForLayer:forKey:"):
        found = R.send(st["delegate"], "actionForLayer:forKey:", obj, key)
        if found:
            return R.ret(found)
    if st["actions"]:
        found = R.send(st["actions"], "objectForKey:", key)
        if found:
            return R.ret(found)
    R.ret(R.send(R.class_of(obj).addr, "defaultActionForKey:", key))


# ======================================================================= displaying and laying out

@method("CALayer", "setNeedsDisplay", "setNeedsDisplayInRect:")
def _layer_set_dirty(R, obj, sel):
    st = layer(R, obj)
    st.dirty = True
    touched(R, st)


@method("CALayer", "needsDisplay")
def _layer_needs_display(R, obj, sel):
    R.ret(int(layer(R, obj).dirty))


@method("CALayer", "displayIfNeeded")
def _layer_display_if(R, obj, sel):
    if layer(R, obj).dirty:
        display(R, layer(R, obj))


def contents_flipped(R: Runtime, st: Layer) -> bool:
    """Whether y goes down in what a layer draws: by its view, or by itself and the layers it lies in."""
    flipped = False
    while True:
        flipped ^= bool(st["geometryFlipped"])
        if st.view:
            return flipped != in_flipped_view(R, view(R, st.view))
        if not st.superlayer:
            return flipped
        st = layer(R, st.superlayer)


@method("CALayer", "contentsAreFlipped")
def _layer_contents_flipped(R, obj, sel):
    R.ret(int(contents_flipped(R, layer(R, obj))))


def display(R: Runtime, st: Layer) -> None:
    st.dirty = False
    R.send(st.obj, "display")


@method("CALayer", "display")
def _layer_display(R, obj, sel):
    from .appkit_drawing import bitmap_drawing, cg_context, graphics_context

    st = layer(R, obj)
    st.dirty = False
    delegate = st["delegate"]
    if delegate and R.responds(delegate, "displayLayer:"):
        R.send(delegate, "displayLayer:", obj)
        return
    draws = overridden(R, obj, "drawInContext:")
    if not draws and not (delegate and R.responds(delegate, "drawLayer:inContext:")):
        return
    x, y, w, h = st["bounds"]
    scale = max(0.1, st["contentsScale"])
    n, k = int(math.ceil(w * scale)), int(math.ceil(h * scale))
    if n <= 0 or k <= 0 or n * k > 1 << 26:
        return
    d = bitmap_drawing(R, n, k)
    gs = d.ctx.gs
    d.flipped = contents_flipped(R, st)
    gs.ctm = concat((scale, 0.0, 0.0, -scale, -x * scale, (y + h) * scale) if d.flipped else (scale, 0.0, 0.0, scale, -x * scale, -y * scale), gs.ctm)
    img, reader = d.ctx.bitmap.img, None
    if gui(R).script and hasattr(d.ctx.painter, "d"):      # a script may want to know what is written here
        from .gui.image import Reader

        d.ctx.painter = reader = Reader(d.ctx.painter.d, gui(R).text_width)
    with drawing(R, d):
        graphics_context(R, d)
        R.send(obj, "drawInContext:", cg_context(R, d))
    st.backing = (img.width, img.height, img.tobytes())
    st.texts = [[t, *(v / scale for v in place)] for t, *place in reader.found] if reader else []
    st.props.pop("contents", None)
    touched(R, st)


@method("CALayer", "drawInContext:")
def _layer_draw(R, obj, sel):
    st = layer(R, obj)
    if st["delegate"] and R.responds(st["delegate"], "drawLayer:inContext:"):
        R.send(st["delegate"], "drawLayer:inContext:", obj, R.x(2))


@method("CALayer", "renderInContext:")
def _layer_render(R, obj, sel):
    c = R.state.get(R.x(2))
    if isinstance(c, ContextData):
        st = layer(R, obj)
        settle(R, st)
        c.save()
        try:
            draw_box(R, c, st, False)
        finally:
            c.restore()


@method("CALayer", "setNeedsLayout")
def _layer_set_needs_layout(R, obj, sel):
    st = layer(R, obj)
    st.unlaid = True
    touched(R, st)


@method("CALayer", "needsLayout")
def _layer_needs_layout(R, obj, sel):
    R.ret(int(layer(R, obj).unlaid))


@method("CALayer", "layoutIfNeeded")
def _layer_layout_if(R, obj, sel):
    lay_out(R, layer(R, obj))


def lay_out(R: Runtime, st: Layer) -> None:
    if st.unlaid:
        st.unlaid = False
        R.send(st.obj, "layoutSublayers")
    for child in list(st.sublayers):
        lay_out(R, layer(R, child))


@method("CALayer", "layoutSublayers")
def _layer_layout(R, obj, sel):
    st = layer(R, obj)
    if st["delegate"] and R.responds(st["delegate"], "layoutSublayersOfLayer:"):
        R.send(st["delegate"], "layoutSublayersOfLayer:", obj)
    elif st["layoutManager"] and R.responds(st["layoutManager"], "layoutSublayersOfLayer:"):
        R.send(st["layoutManager"], "layoutSublayersOfLayer:", obj)


def settle(R: Runtime, st: Layer) -> None:
    """Lay out and display whatever is due, before drawing."""
    lay_out(R, st)

    def show(one: Layer) -> None:
        if one.dirty:
            display(R, one)
        for child in list(one.sublayers):
            show(layer(R, child))
        if one["mask"]:
            show(layer(R, one["mask"]))
    show(st)


@method("CAScrollLayer", "scrollToPoint:")
def _scroll_to_point(R, obj, sel):
    st = layer(R, obj)
    put(R, st, "bounds", (R.d(0), R.d(1)) + tuple(st["bounds"][2:]))


@method("CAScrollLayer", "scrollToRect:")
def _scroll_to_rect(R, obj, sel):
    st = layer(R, obj)
    x, y, w, h = st["bounds"]
    rx, ry, rw, rh = (R.d(i) for i in range(4))
    x = min(max(x, rx + rw - w), rx) if rw <= w else rx
    y = min(max(y, ry + rh - h), ry) if rh <= h else ry
    put(R, st, "bounds", (x, y, w, h))


# ======================================================================= views' layers

def make_layer(R: Runtime, v) -> Layer:
    """The view's layer, made as the view wants it."""
    st = layer_of(R, v)
    if st is None:
        obj = R.send(v.obj, "makeBackingLayer")
        R.state[("layer", v.obj)] = obj
        st = layer(R, obj)
        st.view = v.obj
        if not st["delegate"]:
            st.props["delegate"] = v.obj
        fit(R, v, st)
        if overridden(R, obj, "drawInContext:"):
            st.dirty = True
    return st


def fit(R: Runtime, v, st: Layer) -> None:
    """The layer where its view is."""
    x, y, w, h = v.frame
    ax, ay = st["anchorPoint"]
    if not R.state.get(("hosted-layer", v.obj)):           # (the program's own tree is as it made it)
        st.props["geometryFlipped"] = bool(v.flipped)
    if tuple(st["bounds"]) != (*v.origin, w, h):
        put(R, st, "bounds", (*v.origin, w, h))
    st.props["position"] = (x + ax * w, y + ay * h)


@method("NSView", "makeBackingLayer")
def _view_make_layer(R, obj, sel):
    R.ret(R.send(R.send(R.host("CALayer").addr, "alloc"), "init"))


@method("NSView", "setWantsLayer:")
def _view_wants_layer(R, obj, sel):
    v = view(R, obj)
    if R.x(2) & 0xFF:
        R.state[("wants-layer", obj)] = True
        make_layer(R, v)
    else:
        R.state.pop(("wants-layer", obj), None)
        st = layer_of(R, v)
        if st is not None and not R.state.get(("hosted-layer", obj)):
            st.view = 0
            del R.state[("layer", obj)]
    _changed(R, v)


@method("NSView", "wantsLayer")
def _view_does_want(R, obj, sel):
    R.ret(int(("wants-layer", obj) in R.state))


@method("NSView", "setLayer:")
def _view_set_layer(R, obj, sel):
    v, new = view(R, obj), R.x(2)
    old = layer_of(R, v)
    if old is not None:
        old.view = 0
    if not new:
        R.state.pop(("layer", obj), None)
        R.state.pop(("hosted-layer", obj), None)
    else:
        st = layer(R, new)
        detach(R, st)
        R.state[("layer", obj)] = new
        R.state[("hosted-layer", obj)] = ("wants-layer", obj) not in R.state      # set first: the program's own tree
        st.view = obj
        fit(R, v, st)
    _changed(R, v)


@method("NSView", "layer")
def _view_layer(R, obj, sel):
    """A view under one with a layer has one too."""
    v = view(R, obj)
    st = layer_of(R, v)
    cur = v
    while st is None and cur is not None:
        if ("wants-layer", cur.obj) in R.state:
            st = make_layer(R, v)
        cur = view(R, cur.superview) if cur.superview else None
    if st is None:
        return R.ret(0)
    fit(R, v, st)
    R.ret(st.obj)


@method("NSView", "wantsUpdateLayer", "layerUsesCoreImageFilters", "canDrawSubviewsIntoLayer")
def _view_no(R, obj, sel):
    R.ret(0)


@method("NSView", "layerContentsRedrawPolicy", "setLayerContentsRedrawPolicy:", "layerContentsPlacement", "setLayerContentsPlacement:")
def _view_layer_policy(R, obj, sel):
    from .appkit_extras import bag_value

    if sel.startswith("set"):
        R.state.setdefault(("props", obj), {})[sel[3].lower() + sel[4:-1]] = (R.x(2), 0.0)
        return
    R.ret(bag_value(R, obj, sel, 1 if sel.endswith("Policy") else 0))


def in_flipped_view(R: Runtime, v) -> bool:
    """Whether a view has a layer of the program's own in a view whose y goes down: it goes down in that layer too."""
    return bool(R.state.get(("hosted-layer", v.obj)) and v.superview and view(R, v.superview).flipped)


def shown_in_view(R: Runtime, v, st: Layer) -> Layer:
    now_ = shown_values(R, st)
    if in_flipped_view(R, v):
        turned = Layer(st.obj, st.table)
        turned.props = {**now_.props, "geometryFlipped": not now_["geometryFlipped"]}
        return turned
    return now_


def begin_view(R: Runtime, v, p) -> Optional[Layer]:
    """Before a view is drawn, the painter's origin at its top left corner: its layer's background, shadow and contents.
    Answers the layer when there is more to come after its subviews."""
    st = layer_of(R, v)
    if st is None:
        return None
    fit(R, v, st)
    if ("layer-updated", v.obj) not in R.state and overridden(R, v.obj, "wantsUpdateLayer"):
        R.state[("layer-updated", v.obj)] = True           # (until the view needs display again)
        R.state[("update-layer", v.obj)] = bool(R.send(v.obj, "wantsUpdateLayer") & 0xFF)     # (no -drawRect: then)
        if R.state[("update-layer", v.obj)]:
            R.send(v.obj, "updateLayer")
    settle(R, st)
    st.shown = True
    with context(R, v, p) as c:
        now_ = shown_in_view(R, v, st)
        c.gs.alpha = now_["opacity"]
        draw_back(R, c, st, now_, False)
        if R.state.get(("hosted-layer", v.obj)):           # nothing else will be drawn over it
            draw_sublayers(R, c, st, now_, v.flipped)
    return st


def clip_view(R: Runtime, v, st: Layer, rect, p) -> bool:
    """Whether the subviews are cut off at the layer's (round) corners; the painter then clips there."""
    now_ = shown_values(R, st)
    if not now_["masksToBounds"]:
        return False
    x, y, _w, h = rect
    p.save()
    c = ContextData(None, lambda a, b: (x + a, y + h - b))
    path = box_path(c, now_)
    r = path.as_rect(_device(c))
    if r is not None:
        p.clip_rect(r)
    else:
        p.clip_path([pts for pts, _c in path.contours(_device(c)) if len(pts) > 2])
    return True


def end_view(R: Runtime, v, st: Layer, p) -> None:
    """After its subviews: the sublayers the program put in, the border."""
    with context(R, v, p) as c:
        now_ = shown_in_view(R, v, st)
        c.gs.alpha = now_["opacity"]
        if not R.state.get(("hosted-layer", v.obj)):
            draw_sublayers(R, c, st, now_, v.flipped)
        draw_border(c, now_)


def context(R: Runtime, v, p):
    """Drawing in a view's box: 0,0 is its lower left corner."""
    from contextlib import contextmanager

    @contextmanager
    def opened():
        _x, _y, w, h = v.frame
        c = ContextData(p, lambda x, y: (x, h - y), (0.0, 0.0, w, h))
        try:
            yield c
        finally:
            c.finish()
    return opened()


# ======================================================================= drawing

GRAVITY = {  # name -> (horizontal place, vertical place): 0 the smaller end, 0.5 the middle, 1 the larger end
    "center": (0.5, 0.5), "top": (0.5, 1.0), "bottom": (0.5, 0.0), "left": (0.0, 0.5), "right": (1.0, 0.5),
    "topLeft": (0.0, 1.0), "topRight": (1.0, 1.0), "bottomLeft": (0.0, 0.0), "bottomRight": (1.0, 0.0)}


def box_path(c: ContextData, now_: Layer, inset: float = 0.0) -> PathData:
    """The outline of a layer's box, its corners as round as they are, in the context's device space."""
    _x, _y, w, h = now_["bounds"]
    r = max(0.0, min(now_["cornerRadius"], w / 2, h / 2) - inset)
    path, corners = PathData(), now_["maskedCorners"]
    x0, y0, x1, y1 = inset, inset, w - inset, h - inset
    if r <= 0 or not corners:
        return c.user_rect(x0, y0, x1 - x0, y1 - y0)
    if corners & 15 == 15:
        path.rounded(x0, y0, x1 - x0, y1 - y0, r, r)
        return path.transformed(c.gs.ctm)
    k = r * 0.5522847
    path.move((x0 + (r if corners & 1 else 0), y0))        # 1: smaller x and y, 2: larger x, 4: larger y, 8: both
    path.line((x1 - (r if corners & 2 else 0), y0))
    if corners & 2:
        path.curve((x1 - r + k, y0), (x1, y0 + r - k), (x1, y0 + r))
    path.line((x1, y1 - (r if corners & 8 else 0)))
    if corners & 8:
        path.curve((x1, y1 - r + k), (x1 - r + k, y1), (x1 - r, y1))
    path.line((x0 + (r if corners & 4 else 0), y1))
    if corners & 4:
        path.curve((x0 + r - k, y1), (x0, y1 - r + k), (x0, y1 - r))
    path.line((x0, y0 + (r if corners & 1 else 0)))
    if corners & 1:
        path.curve((x0, y0 + r - k), (x0 + r - k, y0), (x0 + r, y0))
    path.close()
    return path.transformed(c.gs.ctm)


def draw_layer(R: Runtime, c: ContextData, st: Layer, flipped: bool) -> None:
    """A layer and its sublayers, in its superlayer's coordinates. flipped: these have y going down."""
    now_ = shown_values(R, st)
    st.shown = True
    if now_["hidden"] or now_["opacity"] <= 0.002:
        return
    m = matrix(now_)
    if abs(m[0] * m[3] - m[1] * m[2]) < 1e-9:
        return
    if not now_["doubleSided"] and matrix3(now_)[10] < 0:   # turned away
        return
    c.save()
    try:
        c.gs.ctm = concat(m, c.gs.ctm)
        c.gs.alpha *= now_["opacity"]
        draw_box(R, c, st, flipped, now_)
    finally:
        c.restore()


def draw_box(R: Runtime, c: ContextData, st: Layer, flipped: bool, now_: Optional[Layer] = None) -> None:
    now_ = now_ or shown_values(R, st)
    if now_["mask"] and c.painter is not None:
        return draw_masked(R, c, st, now_, flipped)
    draw_back(R, c, st, now_, flipped)
    draw_sublayers(R, c, st, now_, flipped)
    draw_border(c, now_)


def view_picture(R: Runtime, st: Layer, n: int, k: int, dx: float = 0.0, dy: float = 0.0):
    """What the view of a layer shows, with all in it, in n by k points of the layer it masks (y down), which begins at dx, dy."""
    from PIL import Image

    from .appkit_bitmaps import picture_of

    (x, y), (_bx, _by, w, h), (ax, ay) = st["position"], st["bounds"], st["anchorPoint"]
    left, top = x - ax * w + dx, y - ay * h + dy
    wide, high, rgba = picture_of(R, st.view, (-left, -top, float(n), float(k)))
    return Image.frombytes("RGBA", (wide, high), rgba)


def draw_masked(R: Runtime, c: ContextData, st: Layer, now_: Layer, flipped: bool) -> None:
    """Through another layer: only where that one shows something."""
    from PIL import Image, ImageChops

    from .appkit_drawing import bitmap_drawing

    _x, _y, w, h = now_["bounds"]
    n, k = int(math.ceil(w)), int(math.ceil(h))
    if n <= 0 or k <= 0 or n * k > 1 << 25:
        return
    pictures = []
    for what in ("layer", "mask"):
        d = bitmap_drawing(R, n, k)
        img = d.ctx.bitmap.img
        if what == "layer":
            draw_back(R, d.ctx, st, now_, flipped)
            draw_sublayers(R, d.ctx, st, now_, flipped)
            draw_border(d.ctx, now_)
        else:
            shape = layer(R, now_["mask"])
            if shape.view:                                 # a view's: what shows is in its subviews too
                img = view_picture(R, shape, n, k)
            else:
                d.ctx.gs.ctm = concat(inner(now_), d.ctx.gs.ctm)
                draw_layer(R, d.ctx, shape, flipped != bool(now_["geometryFlipped"]))
        d.ctx.finish()
        pictures.append(img)
    out = pictures[0].convert("RGBA")
    out.putalpha(ImageChops.multiply(out.getchannel("A"), pictures[1].getchannel("A")))
    c.image((0.0, 0.0, float(n), float(k)), n, k, Image.Image.tobytes(out), upside_down=False)


def draw_back(R: Runtime, c: ContextData, st: Layer, now_: Layer, flipped: bool) -> None:
    """Shadow, background, contents."""
    w, h = now_["bounds"][2:]
    if now_["shadowOpacity"] > 0 and not now_["masksToBounds"]:
        r, g, b, a = now_["shadowColor"] or CLEAR
        dx, dy = now_["shadowOffset"]
        c.save()
        c.gs.shadow = (dx, -dy if flipped else dy, now_["shadowRadius"] * 2, (r, g, b, a * now_["shadowOpacity"]))
        path = R.state.get(now_["shadowPath"]) if now_["shadowPath"] else None
        ink = now_["backgroundColor"] or (CLEAR if path is None else (r, g, b, 1.0))
        if path is not None:
            c._shadow([pts for pts, _c in path.contours(c.full()) if len(pts) > 2], False, c.gs.alpha)
        elif ink[3] > 0:
            c._shadow([pts for pts, _c in box_path(c, now_).contours(_device(c)) if len(pts) > 2], False, ink[3] * c.gs.alpha)
        c.restore()
    if now_["backgroundColor"] and now_["backgroundColor"][3] > 0:
        c.fill_path(box_path(c, now_), False, now_["backgroundColor"])
    c.save()
    try:
        clip_corners(c, now_)
        kind = R.class_of(st.obj)
        while kind is not None and kind.name not in PAINT:
            kind = kind.superclass
        picture = st.picture() if st.picture else picture_of(R, now_["contents"]) if now_["contents"] else st.backing
        if picture is not None and w > 0 and h > 0:
            draw_contents(c, now_, picture, flipped)
            if st.texts and picture is st.backing and hasattr(c.painter, "found"):
                for text, x, y, tw, th in st.texts:
                    px, py = c.device(*apply(c.gs.ctm, x, y if flipped else h - y))
                    c.painter.found.append([text, c.painter.ox + px, c.painter.oy + py, tw, th])
        if kind is not None:
            PAINT[kind.name](R, c, st, now_, flipped)
    finally:
        c.restore()


def _device(c: ContextData) -> Matrix:
    from .graphics import matrix_of

    return matrix_of(c.device)


def clip_corners(c: ContextData, now_: Layer) -> None:
    if now_["masksToBounds"]:
        c.clip_path(box_path(c, now_))


def draw_border(c: ContextData, now_: Layer) -> None:
    width, color = now_["borderWidth"], now_["borderColor"]
    if width > 0 and color and color[3] > 0:
        w, h = now_["bounds"][2:]
        if 2 * width >= min(w, h):
            return c.fill_path(box_path(c, now_), False, color)
        ring = box_path(c, now_)
        ring.add(box_path(c, now_, width))
        c.fill_path(ring, True, color)


def picture_of(R: Runtime, obj: int) -> Optional[Tuple[int, int, bytes]]:
    from .coregraphics_image import pixels

    got = pixels(R, obj)
    if got is None and ("surface", obj) in R.state:        # an IOSurface
        got = R.state[("surface", obj)].picture()
    return got


def tinted(w: int, h: int, rgba, color: tuple, only_alpha: bool) -> bytes:
    """A picture times a colour; only_alpha: its shape in the colour."""
    from PIL import Image

    img = Image.frombytes("RGBA", (w, h), bytes(rgba))
    r, g, b, a = img.split()
    if only_alpha:
        flat_ = [Image.new("L", (w, h), max(0, min(255, round(255 * v)))) for v in color[:3]]
    else:
        flat_ = [band.point(lambda v, k=k: min(255, round(v * k))) for band, k in zip((r, g, b), color[:3])]
    alpha = a if color[3] >= 0.999 else a.point(lambda v: min(255, round(v * color[3])))
    return Image.merge("RGBA", (*flat_, alpha)).tobytes()


def draw_contents(c: ContextData, now_: Layer, picture, flipped: bool) -> None:
    from PIL import Image

    iw, ih, rgba = picture
    if now_["contentsMultiplyColor"]:
        rgba = tinted(iw, ih, rgba, now_["contentsMultiplyColor"], now_["contentsSwizzle"] == "AAAA")
    _x, _y, w, h = now_["bounds"]
    cx, cy, cw, ch = now_["contentsRect"]
    if (cx, cy, cw, ch) != (0.0, 0.0, 1.0, 1.0):           # a part (its origin at the lower left)
        img = Image.frombytes("RGBA", (iw, ih), bytes(rgba))
        box = (round(cx * iw), round((1 - cy - ch) * ih), round((cx + cw) * iw), round((1 - cy) * ih))
        if box[2] <= box[0] or box[3] <= box[1]:
            return
        img = img.crop(box)
        (iw, ih), rgba = img.size, img.tobytes()
    gravity, scale = now_["contentsGravity"], now_["contentsScale"] or 1.0
    pw, ph = iw / scale, ih / scale
    if gravity in GRAVITY:
        gx, gy = GRAVITY[gravity]
        r = ((w - pw) * gx, (h - ph) * (1 - gy if flipped else gy), pw, ph)
    elif gravity in ("resizeAspect", "resizeAspectFill"):
        k = (min if gravity == "resizeAspect" else max)(w / pw, h / ph)
        r = ((w - pw * k) / 2, (h - ph * k) / 2, pw * k, ph * k)
    else:
        r = (0.0, 0.0, w, h)
        nx, ny, nw, nh = now_["contentsCenter"]
        if (nx, ny, nw, nh) != (0.0, 0.0, 1.0, 1.0):       # its corners keep their size
            iw, ih, rgba = nine_parts(rgba, iw, ih, (nx, ny, nw, nh), max(1, round(w * scale)), max(1, round(h * scale)))
        elif now_["contentsScaling"] == "repeat" and iw * ih:
            tile, size = Image.frombytes("RGBA", (iw, ih), bytes(rgba)), (max(1, round(w * scale)), max(1, round(h * scale)))
            whole = Image.new("RGBA", size)
            for top in range(0, size[1], ih):
                for left in range(0, size[0], iw):
                    whole.paste(tile, (left, top))
            (iw, ih), rgba = size, whole.tobytes()
    c.image(r, iw, ih, rgba, upside_down=flipped)


def nine_parts(rgba: bytes, iw: int, ih: int, center, w: int, h: int) -> Tuple[int, int, bytes]:
    from PIL import Image

    img, (nx, ny, nw, nh) = Image.frombytes("RGBA", (iw, ih), bytes(rgba)), center
    xs = [0, round(nx * iw), max(round(nx * iw) + 1, round((nx + nw) * iw)), iw]
    ys = [0, round((1 - ny - nh) * ih), max(round((1 - ny - nh) * ih) + 1, round((1 - ny) * ih)), ih]

    def places(cuts, size):
        first, last = cuts[1], cuts[3] - cuts[2]
        if first + last > size:
            k = size / (first + last)
            first, last = int(first * k), size - int(first * k)
        return [0, first, size - last, size]
    tx, ty, out = places(xs, w), places(ys, h), Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for i in range(3):
        for j in range(3):
            source, target = (xs[i], ys[j], xs[i + 1], ys[j + 1]), (tx[i + 1] - tx[i], ty[j + 1] - ty[j])
            if source[2] > source[0] and source[3] > source[1] and target[0] > 0 and target[1] > 0:
                out.paste(img.crop(source).resize(target, Image.BILINEAR), (tx[i], ty[j]))
    return w, h, out.tobytes()


def draw_sublayers(R: Runtime, c: ContextData, st: Layer, now_: Layer, flipped: bool) -> None:
    children = ordered(R, st)
    if not children:
        return
    copies = max(0, now_["instanceCount"]) if "instanceCount" in st.table else 1
    c.save()
    try:
        clip_corners(c, now_)
        for i in range(copies):
            c.save()
            c.gs.ctm = concat(inner(now_), c.gs.ctm)
            if i:
                _x, _y, w, h = now_["bounds"]
                t = IDENTITY3
                for _ in range(i):
                    t = multiply(t, now_["instanceTransform"])
                c.gs.ctm = concat(flat(multiply(multiply(moving(-w / 2, -h / 2, 0), t), moving(w / 2, h / 2, 0))), c.gs.ctm)
                c.gs.alpha *= max(0.0, min(1.0, 1.0 + i * now_["instanceAlphaOffset"]))
            for child in children:
                draw_layer(R, c, child, flipped != bool(now_["geometryFlipped"]))
            c.restore()
    finally:
        c.restore()


# ---- shapes

def _trimmed(contours, start: float, end: float):
    """The part of the lines between two fractions of their length."""
    if start <= 0 and end >= 1:
        return contours
    lines = [list(pts) + [pts[0]] if closed else list(pts) for pts, closed in contours if len(pts) > 1]
    whole = sum(math.dist(a, b) for pts in lines for a, b in zip(pts, pts[1:]))
    lo, hi, at, out = start * whole, end * whole, 0.0, []
    for pts in lines:
        cur: List = []
        for a, b in zip(pts, pts[1:]):
            n = math.dist(a, b)
            if n > 0 and at + n > lo and at < hi:
                f, t = max(0.0, (lo - at) / n), min(1.0, (hi - at) / n)
                p, q = ((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u) for u in (f, t))
                cur = cur or [p]
                cur.append(q)
            at += n
        if len(cur) > 1:
            out.append((cur, False))
    return out


def paint_shape(R: Runtime, c: ContextData, st: Layer, now_: Layer, flipped: bool) -> None:
    from .graphics import scale_of

    path = R.state.get(now_["path"]) if now_["path"] else None
    if path is None or c.painter is None:
        return
    x, y, _w, h = now_["bounds"]
    c.gs.ctm = concat((1.0, 0.0, 0.0, 1.0, -x, -y), c.gs.ctm)
    if now_["geometryFlipped"]:
        c.gs.ctm = concat((1.0, 0.0, 0.0, -1.0, 0.0, h), c.gs.ctm)
    if now_["fillColor"] and now_["fillColor"][3] > 0:
        c.fill_path(path.transformed(c.gs.ctm), now_["fillRule"] == "even-odd", now_["fillColor"])
    if now_["strokeColor"] and now_["strokeColor"][3] > 0 and now_["lineWidth"] > 0:
        scale = scale_of(c.full())
        contours = _trimmed(path.contours(c.full()), now_["strokeStart"], now_["strokeEnd"])
        pattern = [R.send(n, "doubleValue", float_result=True) for n in R.state.get(now_["lineDashPattern"]) or []] \
            if now_["lineDashPattern"] else []
        if pattern and any(pattern):
            contours = dashed(contours, [v * scale for v in pattern], now_["lineDashPhase"] * scale)
        if contours:
            c.painter.stroke_path(contours, c.color(now_["strokeColor"]), max(0.5, now_["lineWidth"] * scale),
                                  {"butt": 0, "round": 1, "square": 2}.get(now_["lineCap"], 0),
                                  {"miter": 0, "round": 1, "bevel": 2}.get(now_["lineJoin"], 0), now_["miterLimit"])


# ---- text

def _attributed(R: Runtime, now_: Layer) -> int:
    """What a text layer shows, as an attributed string."""
    from .attributed import new_attributed
    from .fonts import Face, make_font

    text = now_["string"]
    if not text:
        return 0
    if R.is_kind(text, "NSAttributedString"):
        return text
    font, size = now_["font"], now_["fontSize"]
    if font and R.is_kind(font, "NSFont"):
        font = R.send(R.host("NSFont").addr, "fontWithDescriptor:size:", R.send(font, "fontDescriptor"), fargs=(size,)) or font
    elif font and R.is_kind(font, "NSString"):
        font = R.send(R.host("NSFont").addr, "fontWithName:size:", font, fargs=(size,))
    font = font or make_font(R, size, Face("Helvetica", False, False))
    style = R.send(R.send(R.host("NSMutableParagraphStyle").addr, "alloc"), "init")
    R.send(style, "setAlignment:", {"left": 0, "center": 1, "right": 2, "justified": 3}.get(now_["alignmentMode"], 4))
    if not now_["wrapped"]:
        R.send(style, "setLineBreakMode:", {"start": 3, "end": 4, "middle": 5}.get(now_["truncationMode"], 2))
    attrs = R.send(R.send(R.host("NSMutableDictionary").addr, "alloc"), "init")
    for key, value in (("NSFont", font), ("NSParagraphStyle", style),
                       ("NSColor", appkit._color(R, now_["foregroundColor"] or CLEAR))):
        R.send(attrs, "setObject:forKey:", value, new_string(R, key))
    return new_attributed(R, py_str(R, text), attrs)


def paint_text(R: Runtime, c: ContextData, st: Layer, now_: Layer, flipped: bool) -> None:
    text = _attributed(R, now_)
    if not text or c.painter is None:
        return
    _x, _y, w, h = now_["bounds"]
    before = c.gs.ctm
    c.save()
    # the text's own coordinates have y going down from the top of the box
    c.gs.ctm = concat((1.0, 0.0, 0.0, 1.0, 0.0, 0.0) if flipped else (1.0, 0.0, 0.0, -1.0, 0.0, h), before)
    st_ = app_state(R)
    kept, st_.drawing = st_.drawing, Drawing(c, None, True)
    try:
        R.send(text, "drawInRect:", fargs=(0.0, 0.0, w, h))
    finally:
        st_.drawing = kept
        c.restore()


# ---- gradients

def paint_gradient(R: Runtime, c: ContextData, st: Layer, now_: Layer, flipped: bool) -> None:
    from PIL import Image

    colors = [rgba_of(R, o) or CLEAR for o in R.state.get(now_["colors"]) or []] if now_["colors"] else []
    w, h = now_["bounds"][2:]
    if not colors or w <= 0 or h <= 0:
        return
    given = R.state.get(now_["locations"]) if now_["locations"] else None
    stops = [R.send(n, "doubleValue", float_result=True) for n in given] if given else \
        [i / max(1, len(colors) - 1) for i in range(len(colors))]
    stops = (stops + [1.0] * len(colors))[:len(colors)]

    def color(t: float):
        if t <= stops[0]:
            return colors[0]
        for (a, ca), (b, cb) in zip(zip(stops, colors), zip(stops[1:], colors[1:])):
            if t <= b:
                k = (t - a) / (b - a) if b > a else 1.0
                return tuple(u + (v - u) * k for u, v in zip(ca, cb))
        return colors[-1]
    (sx, sy), (ex, ey) = now_["startPoint"], now_["endPoint"]
    kind = now_["type"]
    straight = kind == "axial" and (abs(sx - ex) < 1e-6 or abs(sy - ey) < 1e-6)
    n = 1 if straight and abs(sx - ex) < 1e-6 else min(256, max(2, round(w)))
    k = 1 if straight and n > 1 else min(256, max(2, round(h)))
    out = bytearray()
    table = [bytes(int(max(0.0, min(1.0, v)) * 255 + 0.5) for v in color(i / 255)) for i in range(256)]
    dx, dy = ex - sx, ey - sy
    length = dx * dx + dy * dy or 1e-9
    for row in range(k):
        y = (row + 0.5) / k if flipped else 1 - (row + 0.5) / k
        for column in range(n):
            x = (column + 0.5) / n
            if kind == "radial":
                t = math.hypot((x - sx) / (abs(dx) or 1e-9), (y - sy) / (abs(dy) or 1e-9))
            elif kind == "conic":
                t = ((math.atan2(y - sy, x - sx) - math.atan2(dy, dx)) / (2 * math.pi)) % 1.0
            else:
                t = ((x - sx) * dx + (y - sy) * dy) / length
            out += table[int(max(0.0, min(1.0, t)) * 255)]
    c.save()
    if now_["cornerRadius"] > 0:
        c.clip_path(box_path(c, now_))
    size = (max(n, 2), max(k, 2))
    if (n, k) != size:                                     # one row or column of colours
        out = Image.frombytes("RGBA", (n, k), bytes(out)).resize(size, Image.NEAREST).tobytes()
    c.image((0.0, 0.0, w, h), *size, bytes(out), upside_down=flipped)
    c.restore()


PAINT = {"CAShapeLayer": paint_shape, "CATextLayer": paint_text, "CAGradientLayer": paint_gradient}


# ======================================================================= timing

CURVES = {"linear": (0.0, 0.0, 1.0, 1.0), "easeIn": (0.42, 0.0, 1.0, 1.0), "easeOut": (0.0, 0.0, 0.58, 1.0),
          "easeInEaseOut": (0.42, 0.0, 0.58, 1.0), "default": (0.25, 0.1, 0.25, 1.0)}


@classmethod_("CAMediaTimingFunction", "functionWithName:")
def _timing_named(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = CURVES.get(py_str(R, R.x(2)) if R.x(2) else "", CURVES["default"])
    R.ret(obj)


def _control_points(R: Runtime) -> tuple:
    return tuple(struct.unpack("<f", struct.pack("<d", R.d(i))[:4])[0] for i in range(4))


@classmethod_("CAMediaTimingFunction", "functionWithControlPoints::::")
def _timing_points(R, cls, sel):
    points = _control_points(R)
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = points
    R.ret(obj)


@method("CAMediaTimingFunction", "initWithControlPoints::::")
def _timing_init(R, obj, sel):
    R.state[obj] = _control_points(R)
    R.ret(obj)


@method("CAMediaTimingFunction", "getControlPointAtIndex:values:")
def _timing_get(R, obj, sel):
    x1, y1, x2, y2 = R.state.get(obj, CURVES["default"])
    point = ((0.0, 0.0), (x1, y1), (x2, y2), (1.0, 1.0))[min(3, R.x(2))]
    R.m.write(R.x(3), struct.pack("<2f", *point))


def eased(curve, t: float) -> float:
    """How far along a value is after a fraction of the time: a Bézier curve from 0,0 to 1,1."""
    if t <= 0 or t >= 1 or curve == CURVES["linear"]:
        return max(0.0, min(1.0, t))
    x1, y1, x2, y2 = curve

    def at(a, b, s):
        return ((1 - 3 * b + 3 * a) * s + (3 * b - 6 * a)) * s * s + 3 * a * s
    lo, hi = 0.0, 1.0
    for _ in range(24):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if at(x1, x2, mid) < t else (lo, mid)
    return at(y1, y2, (lo + hi) / 2)


def sprung(p: dict, t: float) -> float:
    """A spring's way from 0 to 1, t seconds after it was let go."""
    mass, k, d, v = p.get("mass", 1.0), p.get("stiffness", 100.0), p.get("damping", 10.0), -p.get("initialVelocity", 0.0)
    w0, z = math.sqrt(k / mass), d / (2 * math.sqrt(k * mass))
    if z < 1:
        wd = w0 * math.sqrt(1 - z * z)
        return 1 - math.exp(-z * w0 * t) * (math.cos(wd * t) + (z * w0 + v) / wd * math.sin(wd * t))
    return 1 - math.exp(-w0 * t) * (1 + (w0 + v) * t)


def settling(p: dict) -> float:
    """How long until a spring rests."""
    mass, k, d = p.get("mass", 1.0), p.get("stiffness", 100.0), p.get("damping", 10.0)
    slowest = d / (2 * mass)
    if d * d > 4 * mass * k:
        slowest -= math.sqrt(d * d / (4 * mass * mass) - k / mass)
    return min(60.0, 6.91 / slowest) if slowest > 0 else 60.0


# ======================================================================= animations

def _animation(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("animation", obj), {})


def _define_animations() -> None:
    for name, (kind, default) in ANIMATION.items():
        cap = name[0].upper() + name[1:]
        getters = [name] + (["is" + cap] if kind == "b" else [])

        def get(R, obj, sel, name=name, kind=kind, default=default):
            answer(R, kind, _animation(R, obj).get(name, default))

        def set_(R, obj, sel, name=name, kind=kind):
            _animation(R, obj)[name] = argument(R, kind)
        method("CAAnimation", *getters)(get)
        method("CAAnimation", f"set{cap}:")(set_)


_define_animations()


@classmethod_("CAAnimation", "animation")
def _animation_new(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init"))


@classmethod_("CAPropertyAnimation", "animationWithKeyPath:")
def _animation_with_key_path(R, cls, sel):
    path = R.x(2)
    obj = R.send(R.send(cls, "alloc"), "init")
    if path:
        _animation(R, obj)["keyPath"] = R.send(path, "copy")
    R.ret(obj)


@classmethod_("CAAnimation", "defaultValueForKey:")
def _animation_default(R, cls, sel):
    known = ANIMATION.get(py_str(R, R.x(2)))
    R.ret(boxed(R, *known) if known else 0)


@method("CAAnimation", "copy", "copyWithZone:", "mutableCopy")
def _animation_copy(R, obj, sel):
    new = R.send(R.send(R.class_of(obj).addr, "alloc"), "init")
    R.state[("animation", new)] = dict(_animation(R, obj))
    for key in (("own-properties", obj), ("animation-extra", obj)):
        if key in R.state:
            R.state[(key[0], new)] = dict(R.state[key])
    R.ret(new)


@method("CAAnimation", "setValue:forKey:")
def _animation_set_value(R, obj, sel):
    key, value = py_str(R, R.x(3)), R.x(2)
    if key in ANIMATION:
        new = unboxed(R, ANIMATION[key][0], value)
        _animation(R, obj)[key] = ANIMATION[key][1] if new is None else new
    else:
        R.state.setdefault(("animation-extra", obj), {})[key] = value


@method("CAAnimation", "valueForKey:")
def _animation_value(R, obj, sel):
    key = py_str(R, R.x(2))
    if key in ANIMATION:
        return R.ret(boxed(R, ANIMATION[key][0], _animation(R, obj).get(key, ANIMATION[key][1])))
    R.ret(R.state.get(("animation-extra", obj), {}).get(key, 0))


@method("CAAnimation", "shouldArchiveValueForKey:")
def _animation_archives(R, obj, sel):
    R.ret(0)


@method("CASpringAnimation", "settlingDuration")
def _spring_settles(R, obj, sel):
    R.ret_d(settling(_animation(R, obj)))


@method("CASpringAnimation", "initWithPerceptualDuration:bounce:")
def _spring_perceptual(R, obj, sel):
    lasts, bounce = max(0.01, R.d(0)), R.d(1)
    _animation(R, obj).update(stiffness=(2 * math.pi / lasts) ** 2, mass=1.0,
                              damping=4 * math.pi * (1 - bounce) / lasts if bounce >= 0 else 4 * math.pi / (lasts * (1 + bounce)))
    R.ret(obj)


@method("CAAnimation", "runActionForKey:object:arguments:")
def _animation_run(R, obj, sel):
    R.send(R.x(3), "addAnimation:forKey:", obj, R.x(2))


def _list(R: Runtime, array: int) -> list:
    return list(R.state.get(array) or []) if array else []


def _numbers(R: Runtime, array: int) -> List[float]:
    return [R.send(n, "doubleValue", float_result=True) for n in _list(R, array)]


def _curve(R: Runtime, obj: int):
    return R.state.get(obj, CURVES["default"]) if obj else CURVES["linear"]


def prepared(R: Runtime, st: Layer, obj: int, begin: float) -> Running:
    """The animation as it will run: what it goes through is fixed when it is added."""
    p = dict(_animation(R, obj))
    if not p.get("delegate") and overridden(R, obj, "delegate"):
        p["delegate"] = R.send(obj, "delegate")
    c = R.class_of(obj)
    while c is not None and c.guest:
        c = c.superclass
    cls = c.name if c else "CAAnimation"
    begin = p["beginTime"] if p.get("beginTime") else begin
    if cls == "CAAnimationGroup":
        parts = []
        for child in _list(R, p.get("animations", 0)):
            part = prepared(R, st, child, 0.0)
            part.begin = part.props.get("beginTime", 0.0)
            part.props.setdefault("duration", p.get("duration") or 0.25)
            parts.append(part)
        run = Running(obj, begin, p, parts, cls)
        return run
    run = Running(obj, begin, p, [], cls)
    path = py_str(R, p["keyPath"]).split(".") if p.get("keyPath") else []
    if not path or cls == "CATransition":
        return run
    if path[0] == "frame" or path[0] not in st.table:
        return run
    try:
        kind, current = part_of(st.table[path[0]][0], st[path[0]], path[1:])
    except (KeyError, IndexError):
        return run
    run.props["path-parts"] = path
    if kind == "@" and path[0] == "contents":              # one picture after another
        run.values = _list(R, p.get("values", 0)) or [p.get("fromValue") or st["contents"], p.get("toValue") or st["contents"]]
        run.props["discrete"] = True
    elif cls == "CAKeyframeAnimation":
        if p.get("path"):
            along = R.state.get(p["path"])
            run.values = [pt for pts, closed in along.contours(IDENTITY, True) for pt in list(pts) + ([pts[0]] if closed else [])]
            if p.get("calculationMode") in ("paced", "cubicPaced", None) or len(run.values) > 1:
                run.times = _paced(run.values)
        else:
            run.values = [unboxed(R, kind, o) for o in _list(R, p.get("values", 0))]
        given = _numbers(R, p.get("keyTimes", 0))
        if given and len(given) >= len(run.values) and not p.get("path"):
            run.times = given[:len(run.values)]
        run.curves = [_curve(R, o) for o in _list(R, p.get("timingFunctions", 0))]
        run.props["discrete"] = p.get("calculationMode", "").startswith("discrete")
    else:
        lo, hi, by = (unboxed(R, kind, p.get(k, 0)) for k in ("fromValue", "toValue", "byValue"))
        if by is not None:
            lo, hi = lo if lo is not None else (summed(hi, by, -1) if hi is not None else current), hi
            hi = hi if hi is not None else summed(lo, by, 1)
        run.values = [current if lo is None else lo, current if hi is None else hi]
        if kind in "b@SP" and lo is None and hi is None:
            run.values = []
    if any(v is None for v in run.values):
        run.values = [CLEAR if v is None and kind == "C" else v for v in run.values]
        if any(v is None for v in run.values):
            run.values = []
    if not run.times and len(run.values) > 1:
        n = len(run.values) - (0 if run.props.get("discrete") else 1)
        run.times = [i / n for i in range(len(run.values))]
    return run


def _paced(points) -> List[float]:
    at, out = 0.0, [0.0]
    for a, b in zip(points, points[1:]):
        at += math.dist(a, b)
        out.append(at)
    return [t / at for t in out] if at > 0 else [i / max(1, len(out) - 1) for i in range(len(out))]


def summed(a, b, sign: float):
    if isinstance(a, tuple):
        return tuple(x + sign * y for x, y in zip(a, b))
    return a + sign * b


def mixed(a, b, t: float):
    """Between two values."""
    if isinstance(a, tuple) and isinstance(b, tuple) and len(a) == len(b):
        return tuple(x + (y - x) * t for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return a + (b - a) * t
    return b if t >= 1 else a


def value_at(run: Running, local: float):
    """(there is a value, the value) local seconds into the animation's own time."""
    p, once = run.props, run.once
    if not run.values:
        return False, None
    back = p.get("autoreverses")
    cycle = once * (2 if back else 1)
    whole = p["repeatDuration"] if p.get("repeatDuration") else cycle * (p.get("repeatCount") or 1.0)
    fill = p.get("fillMode", "removed")
    if local < 0:
        if fill not in ("backwards", "both"):
            return False, None
        local = 0.0
    turn = 0
    if local >= whole:
        if fill not in ("forwards", "both") and run.started:
            return False, None
        local = whole
        turns = whole / cycle
        turn = int(math.ceil(turns - 1e-9)) - 1
        local = whole - turn * cycle
    elif local >= cycle:
        turn = int(local // cycle)
        local -= turn * cycle
    if back and local > once:
        local = cycle - local
    if run.cls == "CASpringAnimation":
        t = sprung(p, local)
        value = mixed(run.values[0], run.values[-1], t) if not isinstance(run.values[0], bool) else run.values[-1]
    else:
        t = eased(_run_curve(run), local / once if once else 1.0)
        if len(run.values) == 1:
            value = run.values[0]
        else:
            i = 0
            while i < len(run.times) - 2 and t >= run.times[i + 1]:
                i += 1
            if p.get("discrete"):
                i = max((j for j, at in enumerate(run.times) if at <= t + 1e-9), default=0)
                value = run.values[min(i, len(run.values) - 1)]
            else:
                a, b = run.times[i], run.times[i + 1]
                k = max(0.0, min(1.0, (t - a) / (b - a))) if b > a else 1.0
                value = mixed(run.values[i], run.values[i + 1], eased(run.curves[i], k) if i < len(run.curves) else k)
    if p.get("cumulative") and turn and isinstance(value, (float, tuple)):
        for _ in range(turn):
            value = summed(value, run.values[-1], 1)
    return True, value


def _run_curve(run: Running):
    return run.props.get("curve") or CURVES["linear"]


def apply_running(st: Layer, now_: Layer, run: Running, t: float) -> None:
    local = (t - run.begin) * (run.props.get("speed", 1.0)) + run.props.get("timeOffset", 0.0)
    if run.parts:
        fill = run.props.get("fillMode", "removed")
        if local > run.total and fill not in ("forwards", "both") or local < 0 and fill not in ("backwards", "both"):
            return
        local = max(0.0, min(local, run.total))
        cycle = run.once * (2 if run.props.get("autoreverses") else 1)
        if local < run.total or run.total % cycle:
            local %= cycle
        elif local:
            local = cycle
        local = cycle - local if run.props.get("autoreverses") and local > run.once else local
        local = eased(_run_curve(run), local / run.once) * run.once if run.once else local
        for part in run.parts:
            apply_running(st, now_, part, local)
        return
    path = run.props.get("path-parts")
    if not path:
        return
    there, value = value_at(run, local)
    if there:
        kind = st.table[path[0]][0]
        if run.props.get("additive") and not isinstance(value, bool):
            old = part_of(kind, now_[path[0]], path[1:])[1]
            value = multiply(value, old) if len(path) == 1 and kind == "T" else summed(old, value, 1)
        now_.props[path[0]] = with_part(kind, now_[path[0]], path[1:], value)


def shown_values(R: Runtime, st: Layer) -> Layer:
    """The layer as it is on the screen at this moment."""
    if not st.running:
        return st
    out = Layer(st.obj, st.table)
    out.props = dict(st.props)
    t = now(R)
    for run in list(st.running.values()):
        apply_running(st, out, run, t)
    return out


@method("CALayer", "addAnimation:forKey:")
def _layer_add_animation(R, obj, sel):
    anim, key = R.x(2), py_str(R, R.x(3)) if R.x(3) else ""
    if anim:
        start(R, layer(R, obj), prepared(R, layer(R, obj), anim, now(R)), key)


def _lasting(R: Runtime, run: Running) -> None:
    """Durations and curves left out are the transaction's."""
    t = current(R)
    p = run.props
    if not p.get("duration"):
        p["duration"] = t.duration if t.duration is not None else 0.25
    if run.cls == "CATransition" and "timingFunction" not in p:
        p["curve"] = CURVES["easeInEaseOut"]
    elif p.get("timingFunction"):
        p["curve"] = _curve(R, p["timingFunction"])
    elif t.curve is not None and run.cls != "CAAnimationGroup":
        p["curve"] = t.curve
    for part in run.parts:
        if part.props.get("timingFunction"):
            part.props["curve"] = _curve(R, part.props["timingFunction"])


def start(R: Runtime, st: Layer, run: Running, key: str = "") -> None:
    _lasting(R, run)
    if not key:
        key = f"#{R.data_cells.setdefault('animation-count', 0)}"
        R.data_cells["animation-count"] += 1
    old = st.running.pop(key, None)
    if old is not None:
        finish(R, st, old, False)
    st.running[key] = run
    group = run.group = current(R)
    if group.outer is not None or group.completion:
        group.waiting += 1
    if run.props.get("delegate"):
        from .dispatch import later

        def tell():
            if R.responds(run.props["delegate"], "animationDidStart:"):
                R.send(run.props["delegate"], "animationDidStart:", run.obj)
        later(R, 0.0, tell)
    schedule(R, st, key, run)
    touched(R, st)


def schedule(R: Runtime, st: Layer, key: str, run: Running) -> None:
    """Look again at the end, and on a screen for every picture on the way."""
    from .dispatch import later

    left = run.begin + run.total - now(R)
    screen = app_state(R).backend is not None and gui(R).waits()

    def turn():
        if st.running.get(key) is not run:
            return
        touched(R, st)
        if now(R) >= run.begin + run.total - 1e-4:
            run.started = True
            fill = run.props.get("fillMode", "removed")
            if run.props.get("removedOnCompletion", True) or fill not in ("forwards", "both"):
                del st.running[key]
            finish(R, st, run, True)
        else:
            schedule(R, st, key, run)
    if left < 1e8 or screen:
        later(R, min(REDRAWN_WHEN, max(0.0, left)) if screen else max(0.0, left), turn)


def finish(R: Runtime, st: Layer, run: Running, whole: bool) -> None:
    delegate = run.props.get("delegate")
    if delegate and R.responds(delegate, "animationDidStop:finished:"):
        R.send(delegate, "animationDidStop:finished:", run.obj, int(whole))
    if run.group is not None:
        run.group.done(R)
        run.group = None


@method("CALayer", "removeAllAnimations")
def _layer_remove_animations(R, obj, sel):
    st = layer(R, obj)
    ended, st.running = list(st.running.values()), {}
    for run in ended:
        finish(R, st, run, False)
    touched(R, st)


@method("CALayer", "removeAnimationForKey:")
def _layer_remove_animation(R, obj, sel):
    st = layer(R, obj)
    run = st.running.pop(py_str(R, R.x(2)), None) if R.x(2) else None
    if run is not None:
        finish(R, st, run, False)
        touched(R, st)


@method("CALayer", "animationKeys")
def _layer_animation_keys(R, obj, sel):
    keys = [k for k in layer(R, obj).running if k[:1] != "#"]
    R.ret(new_array(R, [new_string(R, k) for k in keys]) if keys else 0)


@method("CALayer", "animationForKey:")
def _layer_animation(R, obj, sel):
    run = layer(R, obj).running.get(py_str(R, R.x(2))) if R.x(2) else None
    R.ret(run.obj if run else 0)


def implicit(R: Runtime, st: Layer, name: str, old, new) -> None:
    """A change of a layer that shows takes a quarter of a second, unless someone says otherwise."""
    t = current(R)
    if t.disabled or t.duration == 0 or (old is None) != (new is None) and name not in ("backgroundColor",):
        return
    action = R.send(st.obj, "actionForKey:", new_string(R, name))
    if action:
        if R.class_of(action).name == "NSNull":
            return
        if R.is_kind(action, "CAPropertyAnimation"):
            p = _animation(R, action)
            if not p.get("fromValue") and not p.get("values"):
                p = dict(p, fromValue=boxed(R, st.table[name][0], old))
                R.state[("animation", action)] = p
        R.send(action, "runActionForKey:object:arguments:", new_string(R, name), st.obj, 0)
        return
    kind = st.table[name][0]
    if kind not in "dfpsrTC":
        return
    if kind == "C":
        old, new = old or (new[:3] + (0.0,) if new else CLEAR), new or old[:3] + (0.0,)
    run = Running(0, now(R), {"path-parts": [name], "duration": t.duration if t.duration is not None else 0.25,
                              "curve": t.curve or CURVES["default"]}, [], "CABasicAnimation")
    run.values, run.times = [old, new], [0.0, 1.0]
    was = st.running.get(name)
    if was is not None:
        there, value = value_at(was, now(R) - was.begin)
        run.values[0] = value if there else old
    start(R, st, run, name)


# ======================================================================= transactions

class Transaction:
    def __init__(self, outer: Optional["Transaction"] = None):
        self.outer = outer
        self.disabled = outer.disabled if outer else False
        self.duration: Optional[float] = outer.duration if outer else None
        self.curve = outer.curve if outer else None
        self.completion = 0
        self.waiting = 0
        self.closed = outer is None
        self.values: Dict[str, int] = {}

    def done(self, R: Runtime) -> None:
        self.waiting = max(0, self.waiting - 1)
        self.maybe(R)

    def maybe(self, R: Runtime) -> None:
        if self.closed and not self.waiting and self.completion:
            from .dispatch import later

            block, self.completion = self.completion, 0
            later(R, 0.0, lambda: call_block(R, block))


def current(R: Runtime) -> Transaction:
    if "transaction" not in R.data_cells:
        R.data_cells["transaction"] = Transaction()
    return R.data_cells["transaction"]


@classmethod_("CATransaction", "begin")
def _transaction_begin(R, cls, sel):
    R.data_cells["transaction"] = Transaction(current(R))


@classmethod_("CATransaction", "commit")
def _transaction_commit(R, cls, sel):
    t = current(R)
    if t.outer is not None:
        R.data_cells["transaction"] = t.outer
        t.closed = True
        t.maybe(R)


@classmethod_("CATransaction", "flush", "lock", "unlock")
def _transaction_flush(R, cls, sel):
    pass


@classmethod_("CATransaction", "setDisableActions:")
def _transaction_disable(R, cls, sel):
    current(R).disabled = bool(R.x(2) & 0xFF)
    _until_next_event(R)


@classmethod_("CATransaction", "setAnimationDuration:")
def _transaction_duration(R, cls, sel):
    current(R).duration = R.d(0)
    _until_next_event(R)


@classmethod_("CATransaction", "setAnimationTimingFunction:")
def _transaction_curve(R, cls, sel):
    current(R).curve = _curve(R, R.x(2)) if R.x(2) else None
    _until_next_event(R)


def _until_next_event(R: Runtime) -> None:
    """Outside begin and commit, settings hold until the event is over."""
    t = current(R)
    if t.outer is None and not R.data_cells.get("transaction-ends"):
        from .dispatch import later

        def over():
            R.data_cells.pop("transaction-ends", None)
            t.disabled, t.duration, t.curve = False, None, None
        R.data_cells["transaction-ends"] = True
        later(R, 0.0, over)


@classmethod_("CATransaction", "setCompletionBlock:")
def _transaction_completion(R, cls, sel):
    t = current(R)
    t.completion = R.m.call(R.m.stub_for("__Block_copy"), R.x(2)) if R.x(2) else 0
    if t.outer is None and t.completion:                   # (there is no commit to come)
        t.maybe(R)


@classmethod_("CATransaction", "completionBlock")
def _transaction_get_completion(R, cls, sel):
    R.ret(current(R).completion)


@classmethod_("CATransaction", "disableActions")
def _transaction_disabled(R, cls, sel):
    R.ret(int(current(R).disabled))


@classmethod_("CATransaction", "animationDuration")
def _transaction_get_duration(R, cls, sel):
    t = current(R)
    R.ret_d(0.25 if t.duration is None else t.duration)


@classmethod_("CATransaction", "animationTimingFunction")
def _transaction_get_curve(R, cls, sel):
    t = current(R)
    if t.curve is None:
        return R.ret(0)
    obj = R.alloc(R.host("CAMediaTimingFunction"))
    R.state[obj] = t.curve
    R.ret(obj)


@classmethod_("CATransaction", "setValue:forKey:")
def _transaction_set_value(R, cls, sel):
    t, key, value = current(R), py_str(R, R.x(3)), R.x(2)
    if key == "disableActions":
        t.disabled = bool(value and R.send(value, "boolValue") & 0xFF)
    elif key == "animationDuration":
        t.duration = R.send(value, "doubleValue", float_result=True) if value else None
    elif key == "animationTimingFunction":
        t.curve = _curve(R, value) if value else None
    elif key == "completionBlock":
        return R.send(cls, "setCompletionBlock:", value)
    else:
        t.values[key] = value
    _until_next_event(R)


@classmethod_("CATransaction", "valueForKey:")
def _transaction_value(R, cls, sel):
    t, key = current(R), py_str(R, R.x(2))
    if key == "disableActions":
        return R.ret(new_number(R, t.disabled))
    if key == "animationDuration":
        return R.ret(new_number(R, 0.25 if t.duration is None else t.duration, "d"))
    while t is not None:
        if key in t.values:
            return R.ret(t.values[key])
        t = t.outer
    R.ret(0)


def any_layers(R: Runtime) -> Iterator[Layer]:
    return (st for st in list(R.state.values()) if isinstance(st, Layer))

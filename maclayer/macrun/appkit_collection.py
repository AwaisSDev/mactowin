"""NSCollectionView: items in a grid, in rows that flow, or wherever a layout of the program's own puts them.

The layout is always asked through its methods (prepareLayout, collectionViewContentSize, layoutAttributesForElementsInRect:...), so a
program's subclass can change any of them. Only what shows has views; those that scroll away are used again.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .appkit import _changed, gui, view, window
from .appkit_extras import APPKIT_MODULES, _color_rgba, _new, from_window
from .foundation import method, new_array, new_set, new_string, py_str
from .foundation_collections import _indexes, _items, new_index_set
from .foundation_objects import _ip, new_index_path
from .objc import KNOWN_STRING_CONSTANTS, Runtime, call_block, classmethod_, host_class

APPKIT_MODULES.add("appkit_collection")
for _n, _s in (("NSCollectionViewItem", "NSViewController"), ("NSCollectionViewLayout", "NSObject"),
               ("NSCollectionViewFlowLayout", "NSCollectionViewLayout"), ("NSCollectionViewGridLayout", "NSCollectionViewLayout"),
               ("NSCollectionViewLayoutAttributes", "NSObject"), ("NSCollectionViewLayoutInvalidationContext", "NSObject"),
               ("NSCollectionViewFlowLayoutInvalidationContext", "NSCollectionViewLayoutInvalidationContext"),
               ("NSCollectionViewUpdateItem", "NSObject"), ("_NSCollectionViewCore", "NSObject")):
    host_class(_n, _s)

ITEM, SUPPLEMENTARY, DECORATION = 0, 1, 2
HEADER, FOOTER = "UICollectionElementKindSectionHeader", "UICollectionElementKindSectionFooter"
KNOWN_STRING_CONSTANTS["_NSCollectionElementKindSectionHeader"], KNOWN_STRING_CONSTANTS["_NSCollectionElementKindSectionFooter"] = HEADER, FOOTER
Rect = Tuple[float, float, float, float]


class Collection:
    def __init__(self):
        self.source = self.delegate = self.layout = 0
        self.classes: Dict[tuple, int] = {}             # (kind or "", identifier): a class
        self.nibs: Dict[tuple, int] = {}
        self.pool: Dict[tuple, List[int]] = {}
        self.shown: Dict[tuple, int] = {}               # (category, kind, index path): an item, or a view
        self.names: Dict[int, tuple] = {}               # what an item or view was made as
        self.counts: Optional[List[int]] = None
        self.selection: List[tuple] = []
        self.anchor: Optional[tuple] = None
        self.selectable = self.multiple = False
        self.empty = True
        self.dirty = self.prepared = False
        self.busy = False
        self.drop: Optional[tuple] = None               # where something dragged would go: (index path, on or before)
        self.size = (0.0, 0.0)                          # the view's own, for which the layout was prepared
        self.background = 0
        self.colors = 0
        # the older way: objects shown with copies of a prototype
        self.content: List[int] = []
        self.array = 0
        self.prototype = 0
        self.least, self.most = (0.0, 0.0), (0.0, 0.0)
        self.rows = self.columns = 0


def collection(R: Runtime, obj: int) -> Collection:
    c = R.state.get(("collection", obj))
    if c is None:
        c = R.state[("collection", obj)] = Collection()
        v = view(R, obj)
        v.kind, v.flipped = "collection", True
        R.data_cells.setdefault("collections", []).append(obj)
    return c


def _has(R: Runtime, target: int, sel: str) -> bool:
    return bool(target) and bool(R.responds(target, sel))


def _path(R: Runtime, at: tuple) -> int:
    return new_index_path(R, *at)


def _sizes(R: Runtime, obj: int, sel: str, *args) -> tuple:
    """A size, rectangle or insets that a method answers."""
    return tuple(R.send(obj, sel, *args, full=True)[2])


# ======================================================================= how many there are

def counts(R: Runtime, obj: int) -> List[int]:
    c = collection(R, obj)
    if c.counts is None:
        if c.source:
            n = R.send(c.source, "numberOfSectionsInCollectionView:", obj) if _has(R, c.source, "numberOfSectionsInCollectionView:") else 1
            c.counts = [R.send(c.source, "collectionView:numberOfItemsInSection:", obj, s) for s in range(min(n, 1 << 20))]
        else:
            c.counts = [len(c.content)]
    return c.counts


def _all_paths(R: Runtime, obj: int) -> List[tuple]:
    return [(s, i) for s, n in enumerate(counts(R, obj)) for i in range(n)]


# ======================================================================= layout attributes

class Attributes:
    __slots__ = ("path", "category", "kind", "frame", "alpha", "z", "hidden")

    def __init__(self, path: tuple = (0, 0), category: int = ITEM, kind: str = "", frame: Rect = (0.0, 0.0, 0.0, 0.0)):
        self.path, self.category, self.kind, self.frame = path, category, kind, frame
        self.alpha, self.z, self.hidden = 1.0, 0, False


def new_attributes(R: Runtime, layout: int, path: tuple, category: int, kind: str = "", frame: Rect = (0.0, 0.0, 0.0, 0.0)) -> int:
    cls = R.send(R.class_of(layout).addr, "layoutAttributesClass") if layout else R.host("NSCollectionViewLayoutAttributes").addr
    obj = R.send(R.send(cls or R.host("NSCollectionViewLayoutAttributes").addr, "alloc"), "init")
    R.state[obj] = Attributes(path, category, kind, frame)
    return obj


def _a(R: Runtime, obj: int) -> Attributes:
    a = R.state.get(obj)
    if not isinstance(a, Attributes):
        a = R.state[obj] = Attributes()
    return a


@classmethod_("NSCollectionViewLayoutAttributes", "layoutAttributesForItemWithIndexPath:",
              "layoutAttributesForSupplementaryViewOfKind:withIndexPath:", "layoutAttributesForDecorationViewOfKind:withIndexPath:",
              "layoutAttributesForInterItemGapBeforeIndexPath:")
def _attributes_for(R, cls, sel):
    path = _ip(R, R.x(3) if "OfKind" in sel else R.x(2))
    kind = py_str(R, R.x(2)) if "OfKind" in sel else ""
    obj = R.send(R.send(cls, "alloc"), "init")
    R.state[obj] = Attributes(path, SUPPLEMENTARY if "Supplementary" in sel else DECORATION if "Decoration" in sel else
                              3 if "Gap" in sel else ITEM, kind)
    R.ret(obj)


@method("NSCollectionViewLayoutAttributes", "copy", "copyWithZone:")
def _attributes_copy(R, obj, sel):
    a, new = _a(R, obj), R.send(R.send(R.class_of(obj).addr, "alloc"), "init")
    b = R.state[new] = Attributes(a.path, a.category, a.kind, a.frame)
    b.alpha, b.z, b.hidden = a.alpha, a.z, a.hidden
    R.ret(new)


@method("NSCollectionViewLayoutAttributes", "isEqual:")
def _attributes_equal(R, obj, sel):
    a, b = _a(R, obj), R.state.get(R.x(2))
    R.ret(int(isinstance(b, Attributes) and all(getattr(a, s) == getattr(b, s) for s in Attributes.__slots__)))


@method("NSCollectionViewLayoutAttributes", "frame", "size")
def _attributes_frame(R, obj, sel):
    R.ret_d(*(_a(R, obj).frame if sel == "frame" else _a(R, obj).frame[2:]))


@method("NSCollectionViewLayoutAttributes", "setFrame:", "setSize:")
def _attributes_set_frame(R, obj, sel):
    a = _a(R, obj)
    if sel == "setFrame:":
        a.frame = (R.d(0), R.d(1), R.d(2), R.d(3))
    else:
        x, y, w, h = a.frame                               # (it grows around its center)
        a.frame = (x + (w - R.d(0)) / 2, y + (h - R.d(1)) / 2, R.d(0), R.d(1))


@method("NSCollectionViewLayoutAttributes", "alpha")
def _attributes_alpha(R, obj, sel):
    R.ret_d(_a(R, obj).alpha)


@method("NSCollectionViewLayoutAttributes", "setAlpha:")
def _attributes_set_alpha(R, obj, sel):
    _a(R, obj).alpha = R.d(0)


@method("NSCollectionViewLayoutAttributes", "zIndex", "isHidden", "representedElementCategory", "representedElementKind", "indexPath")
def _attributes_get(R, obj, sel):
    a = _a(R, obj)
    if sel == "representedElementKind":
        return R.ret(new_string(R, a.kind) if a.kind else 0)
    if sel == "indexPath":
        return R.ret(_path(R, a.path))
    R.ret({"zIndex": a.z, "isHidden": int(a.hidden), "representedElementCategory": a.category}[sel])


@method("NSCollectionViewLayoutAttributes", "setZIndex:", "setHidden:", "setIndexPath:")
def _attributes_set(R, obj, sel):
    a = _a(R, obj)
    if sel == "setZIndex:":
        a.z = R.x(2) - (1 << 64) if R.x(2) >> 63 else R.x(2)
    elif sel == "setHidden:":
        a.hidden = bool(R.x(2) & 0xFF)
    else:
        a.path = _ip(R, R.x(2))


# ======================================================================= the layouts

@classmethod_("NSCollectionViewLayout", "layoutAttributesClass", "invalidationContextClass")
def _layout_class(R, cls, sel):
    R.ret(R.host("NSCollectionViewLayoutAttributes" if "Attributes" in sel else "NSCollectionViewLayoutInvalidationContext").addr)


@method("NSCollectionViewLayout", "collectionView")
def _layout_view(R, obj, sel):
    R.ret(R.state.get(("layout-of", obj), 0))


@method("NSCollectionViewLayout", "prepareLayout", "finalizeCollectionViewUpdates", "prepareForCollectionViewUpdates:",
        "prepareForAnimatedBoundsChange:", "finalizeAnimatedBoundsChange", "prepareForTransitionToLayout:",
        "prepareForTransitionFromLayout:", "finalizeLayoutTransition", "registerClass:forDecorationViewOfKind:",
        "registerNib:forDecorationViewOfKind:")
def _layout_nothing(R, obj, sel):
    if sel == "registerClass:forDecorationViewOfKind:" and R.x(2):
        R.state.setdefault(("decorations", obj), {})[py_str(R, R.x(3))] = R.x(2)


@method("NSCollectionViewLayout", "collectionViewContentSize")
def _layout_no_size(R, obj, sel):
    R.ret_d(0.0, 0.0)


@method("NSCollectionViewLayout", "layoutAttributesForElementsInRect:")
def _layout_none(R, obj, sel):
    R.ret(new_array(R, []))


@method("NSCollectionViewLayout", "layoutAttributesForItemAtIndexPath:", "layoutAttributesForSupplementaryViewOfKind:atIndexPath:",
        "layoutAttributesForDecorationViewOfKind:atIndexPath:", "initialLayoutAttributesForAppearingItemAtIndexPath:",
        "finalLayoutAttributesForDisappearingItemAtIndexPath:", "layoutAttributesForDropTargetAtPoint:",
        "layoutAttributesForInterItemGapBeforeIndexPath:")
def _layout_nil(R, obj, sel):
    R.ret(0)


@method("NSCollectionViewLayout", "shouldInvalidateLayoutForBoundsChange:")
def _layout_bounds(R, obj, sel):
    R.ret(0)


@method("NSCollectionViewLayout", "targetContentOffsetForProposedContentOffset:withScrollingVelocity:",
        "targetContentOffsetForProposedContentOffset:")
def _layout_target(R, obj, sel):
    R.ret_d(R.d(0), R.d(1))


@method("NSCollectionViewLayout", "invalidationContextForBoundsChange:")
def _layout_context(R, obj, sel):
    R.ret(R.send(R.send(R.send(R.class_of(obj).addr, "invalidationContextClass"), "alloc"), "init"))


@method("NSCollectionViewLayout", "invalidateLayout")
def _layout_invalidate(R, obj, sel):
    of = R.state.get(("layout-of", obj), 0)
    R.state.pop(("flow", obj), None)
    if of:
        c = collection(R, of)
        c.prepared = False
        changed(R, of)


@method("NSCollectionViewLayout", "invalidateLayoutWithContext:")
def _layout_invalidate_with(R, obj, sel):
    R.send(obj, "invalidateLayout")


@method("NSCollectionViewLayoutInvalidationContext", "invalidateEverything", "invalidateDataSourceCounts")
def _context_all(R, obj, sel):
    R.ret(1)


@method("NSCollectionViewLayoutInvalidationContext", "invalidateItemsAtIndexPaths:",
        "invalidateSupplementaryElementsOfKind:atIndexPaths:", "invalidateDecorationElementsOfKind:atIndexPaths:",
        "setContentOffsetAdjustment:", "setContentSizeAdjustment:")
def _context_nothing(R, obj, sel):
    pass


# ---------------------------------------------------------------- properties of the layouts of maclayer's own

def _numbers(cls: str, **defaults) -> None:
    for name, value in defaults.items():
        single = isinstance(value, float)

        def get(R, obj, sel, n=name, d=value, one=single):
            got = R.state.get(("layout", obj), {}).get(n, d)
            R.ret_d(*((got,) if one else got))

        def put(R, obj, sel, n=name, many=1 if single else len(value)):
            got = tuple(R.d(i) for i in range(many))
            R.state.setdefault(("layout", obj), {})[n] = got[0] if many == 1 else got
            R.send(obj, "invalidateLayout")
        _new(cls, name)(get)
        _new(cls, f"set{name[0].upper()}{name[1:]}:")(put)


def _whole(cls: str, **defaults) -> None:
    for name, value in defaults.items():
        def get(R, obj, sel, n=name, d=value):
            R.ret(R.state.get(("layout", obj), {}).get(n, d))

        def put(R, obj, sel, n=name):
            R.state.setdefault(("layout", obj), {})[n] = R.x(2) & (0xFF if n.startswith("section") else (1 << 64) - 1)
            R.send(obj, "invalidateLayout")
        _new(cls, name)(get)
        _new(cls, f"set{name[0].upper()}{name[1:]}:")(put)


_numbers("NSCollectionViewFlowLayout", itemSize=(50.0, 50.0), estimatedItemSize=(0.0, 0.0), minimumLineSpacing=10.0,
         minimumInteritemSpacing=10.0, sectionInset=(0.0,) * 4, headerReferenceSize=(0.0, 0.0), footerReferenceSize=(0.0, 0.0))
_whole("NSCollectionViewFlowLayout", scrollDirection=0, sectionHeadersPinToVisibleBounds=0, sectionFootersPinToVisibleBounds=0)
_numbers("NSCollectionViewGridLayout", margins=(0.0,) * 4, minimumInteritemSpacing=0.0, minimumLineSpacing=0.0,
         minimumItemSize=(0.0, 0.0), maximumItemSize=(0.0, 0.0))
_whole("NSCollectionViewGridLayout", maximumNumberOfRows=0, maximumNumberOfColumns=0, backgroundColors=0)


@method("NSCollectionViewFlowLayout", "sectionAtIndexIsCollapsed:")
def _flow_collapsed(R, obj, sel):
    R.ret(int(R.x(2) in R.state.get(("collapsed", obj), ())))


@method("NSCollectionViewFlowLayout", "collapseSectionAtIndex:", "expandSectionAtIndex:")
def _flow_collapse(R, obj, sel):
    done = R.state.setdefault(("collapsed", obj), set())
    (done.add if sel.startswith("coll") else done.discard)(R.x(2))
    R.send(obj, "invalidateLayout")


@method("NSCollectionViewLayout", "initWithCoder:")
def _layout_coder(R, obj, sel):
    coder, bag = R.x(2), {}
    for key, name in (("NSItemSize", "itemSize"), ("NSSectionInset", "sectionInset"), ("NSHeaderReferenceSize", "headerReferenceSize"),
                      ("NSFooterReferenceSize", "footerReferenceSize"), ("NSMinimumItemSize", "minimumItemSize"),
                      ("NSMaximumItemSize", "maximumItemSize"), ("NSMargins", "margins")):
        value = R.send(coder, "decodeObjectForKey:", new_string(R, key))
        if value and R.is_kind(value, "NSValue"):
            bag[name] = _sizes(R, value, "edgeInsetsValue" if name in ("sectionInset", "margins") else "sizeValue")[
                :4 if name in ("sectionInset", "margins") else 2]
    for key, name in (("NSMinimumLineSpacing", "minimumLineSpacing"), ("NSMinimumInteritemSpacing", "minimumInteritemSpacing")):
        if R.send(coder, "containsValueForKey:", new_string(R, key)) & 0xFF:
            bag[name] = R.send(coder, "decodeDoubleForKey:", new_string(R, key), float_result=True)
    if R.send(coder, "containsValueForKey:", new_string(R, "NSScrollDirection")) & 0xFF:
        bag["scrollDirection"] = R.send(coder, "decodeIntegerForKey:", new_string(R, "NSScrollDirection"))
    R.state[("layout", obj)] = bag
    R.ret(obj)


class Placed:
    """Where a layout put everything: attributes by their key, and all in one list."""

    def __init__(self):
        self.items: Dict[tuple, Rect] = {}
        self.extras: Dict[tuple, Rect] = {}                 # (kind, section): headers and footers
        self.size = (0.0, 0.0)


def _ways(R: Runtime, layout: int, of: int, section: int) -> dict:
    """The flow layout's numbers for a section: its delegate's, if that has any."""
    c, bag = collection(R, of), R.state.get(("layout", layout), {})
    out = {"itemSize": (50.0, 50.0), "minimumLineSpacing": 10.0, "minimumInteritemSpacing": 10.0, "sectionInset": (0.0,) * 4,
           "headerReferenceSize": (0.0, 0.0), "footerReferenceSize": (0.0, 0.0), **bag}
    for sel, name, n in (("collectionView:layout:insetForSectionAtIndex:", "sectionInset", 4),
                         ("collectionView:layout:minimumLineSpacingForSectionAtIndex:", "minimumLineSpacing", 1),
                         ("collectionView:layout:minimumInteritemSpacingForSectionAtIndex:", "minimumInteritemSpacing", 1),
                         ("collectionView:layout:referenceSizeForHeaderInSection:", "headerReferenceSize", 2),
                         ("collectionView:layout:referenceSizeForFooterInSection:", "footerReferenceSize", 2)):
        if _has(R, c.delegate, sel):
            got = _sizes(R, c.delegate, sel, of, layout, section)[:n]
            out[name] = got[0] if n == 1 else got
    return out


def flow(R: Runtime, layout: int) -> Placed:
    """Items beside each other, as many as fit in a line; the lines below each other. (Or turned round, if it scrolls sideways.)"""
    done = R.state.get(("flow", layout))
    if done is not None:
        return done
    of = R.state.get(("layout-of", layout), 0)
    done = R.state[("flow", layout)] = Placed()
    if not of:
        return done
    c, sideways = collection(R, of), bool(R.state.get(("layout", layout), {}).get("scrollDirection", 0))
    wide, high = _room(R, of)
    across = high if sideways else wide                                      # how long a line may be
    sized = _has(R, c.delegate, "collectionView:layout:sizeForItemAtIndexPath:")
    at = 0.0
    for section, n in enumerate(counts(R, of)):
        way = _ways(R, layout, of, section)
        top, left, bottom, right = way["sectionInset"]
        line_gap, item_gap = way["minimumLineSpacing"], way["minimumInteritemSpacing"]
        before, after, start, end = (left, right, top, bottom) if sideways else (top, bottom, left, right)

        def put(along: float, cross: float, length: float, thick: float) -> Rect:
            return (along, cross, length, thick) if sideways else (cross, along, thick, length)
        head = way["headerReferenceSize"][0 if sideways else 1]
        if head > 0:
            done.extras[(HEADER, section)] = put(at, 0.0, head, across)
            at += head
        if section in R.state.get(("collapsed", layout), ()):
            n = 0
        at += before
        room, line, used = max(0.0, across - start - end), [], 0.0
        lines: List[list] = []
        for i in range(n):
            w, h = _sizes(R, c.delegate, "collectionView:layout:sizeForItemAtIndexPath:", of, layout, _path(R, (section, i)))[:2] \
                if sized else way["itemSize"]
            length, thick = (w, h) if sideways else (h, w)                   # along the way it scrolls, and across
            if line and used + item_gap + thick > room + 0.01:
                lines.append(line)
                line, used = [], 0.0
            used += thick + (item_gap if line else 0.0)
            line.append((i, length, thick))
        if line:
            lines.append(line)
        for k, line in enumerate(lines):
            last, spare = k == len(lines) - 1, room - sum(t for _i, _l, t in line)
            if last and not sized:                                           # the last line stands below the others' columns
                thick = line[0][2]
                fits = max(1, int((room + item_gap + 0.01) // (thick + item_gap))) if thick + item_gap > 0 else 1
                gap = (room - fits * thick) / (fits - 1) if fits > 1 and (len(lines) > 1 or len(line) == fits) else item_gap
            elif last:
                gap = item_gap
            else:
                gap = spare / (len(line) - 1) if len(line) > 1 else 0.0
            tall, cross = max(length for _i, length, _t in line), start
            if len(line) == 1 and not last:
                cross += spare / 2
            for i, length, thick in line:
                done.items[(section, i)] = put(at + (tall - length) / 2, cross, length, thick)
                cross += thick + gap
            at += tall + (0.0 if last else line_gap)
        at += after
        foot = way["footerReferenceSize"][0 if sideways else 1]
        if foot > 0:
            done.extras[(FOOTER, section)] = put(at, 0.0, foot, across)
            at += foot
    done.size = (at, high) if sideways else (wide, at)
    return done


def grid(R: Runtime, layout: int) -> Placed:
    """All items equally large, in as many columns as fit."""
    done = R.state.get(("flow", layout))
    if done is not None:
        return done
    of = R.state.get(("layout-of", layout), 0)
    done = R.state[("flow", layout)] = Placed()
    if not of:
        return done
    c, bag = collection(R, of), R.state.get(("layout", layout), {})
    top, left, bottom, right = bag.get("margins", (0.0,) * 4)
    gap, line = bag.get("minimumInteritemSpacing", 0.0), bag.get("minimumLineSpacing", 0.0)
    least, most = bag.get("minimumItemSize", c.least), bag.get("maximumItemSize", c.most)
    most_columns, paths = bag.get("maximumNumberOfColumns", c.columns), _all_paths(R, of)
    if least[0] <= 0 and c.prototype:
        least = view(R, R.send(c.prototype, "view")).frame[2:]
    least = max(1.0, least[0] or 50.0), max(1.0, least[1] or 50.0)
    wide, high = _room(R, of)
    room = max(least[0], wide - left - right)
    columns = max(1, int((room + gap + 0.01) // (least[0] + gap)))
    if most_columns:
        columns = min(columns, most_columns)
    w = (room - gap * (columns - 1)) / columns if most[0] > least[0] or not most[0] and most_columns else least[0]
    w = min(w, most[0]) if most[0] > 0 else w
    for k, path in enumerate(paths):
        done.items[path] = (left + (k % columns) * (w + gap), top + (k // columns) * (least[1] + line), w, least[1])
    lines = -(-len(paths) // columns)
    done.size = (wide, top + bottom + lines * least[1] + max(0, lines - 1) * line)
    return done


def _placed(R: Runtime, layout: int) -> Placed:
    return flow(R, layout) if R.is_kind(layout, "NSCollectionViewFlowLayout") else grid(R, layout)


def _meets(a: Rect, b: Rect) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


for _c in ("NSCollectionViewFlowLayout", "NSCollectionViewGridLayout"):
    @method(_c, "collectionViewContentSize")
    def _own_size(R, obj, sel):
        R.ret_d(*_placed(R, obj).size)

    @method(_c, "layoutAttributesForElementsInRect:")
    def _own_in_rect(R, obj, sel):
        rect, p = (R.d(0), R.d(1), R.d(2), R.d(3)), _placed(R, obj)
        out = [R.send(obj, "layoutAttributesForItemAtIndexPath:", _path(R, at)) for at, r in p.items.items() if _meets(r, rect)]
        out += [R.send(obj, "layoutAttributesForSupplementaryViewOfKind:atIndexPath:", new_string(R, kind), _path(R, (s, 0)))
                for (kind, s), r in p.extras.items() if _meets(r, rect)]
        R.ret(new_array(R, [a for a in out if a]))

    @method(_c, "layoutAttributesForItemAtIndexPath:")
    def _own_item(R, obj, sel):
        at = _ip(R, R.x(2))
        r = _placed(R, obj).items.get(at)
        R.ret(new_attributes(R, obj, at, ITEM, "", r) if r is not None else 0)

    @method(_c, "layoutAttributesForSupplementaryViewOfKind:atIndexPath:")
    def _own_extra(R, obj, sel):
        kind, at = py_str(R, R.x(2)), _ip(R, R.x(3))
        r = _placed(R, obj).extras.get((kind, at[0] if at else 0))
        R.ret(new_attributes(R, obj, at, SUPPLEMENTARY, kind, r) if r is not None else 0)

    @method(_c, "shouldInvalidateLayoutForBoundsChange:")
    def _own_bounds(R, obj, sel):
        of = R.state.get(("layout-of", obj), 0)
        old = collection(R, of).size if of else (0.0, 0.0)
        R.ret(int((R.d(2), R.d(3)) != old))


# ======================================================================= filling the view

def _clip(R: Runtime, obj: int):
    parent = view(R, obj).superview
    return view(R, parent) if parent and view(R, parent).clips else None


def _room(R: Runtime, obj: int) -> Tuple[float, float]:
    clip = _clip(R, obj)
    return (clip or view(R, obj)).frame[2:]


def changed(R: Runtime, obj: int) -> None:
    c, v = collection(R, obj), view(R, obj)
    c.dirty = True
    if v.window and window(R, v.window).visible:
        gui(R).rows_soon()
        _changed(R, v)


def _layout_of(R: Runtime, obj: int) -> int:
    c = collection(R, obj)
    if not c.layout:                                         # (an older program: a grid)
        set_layout(R, obj, R.send(R.send(R.host("NSCollectionViewGridLayout").addr, "alloc"), "init"))
    return c.layout


def prepare(R: Runtime, obj: int) -> None:
    """The layout knows where everything goes, and the view is as large as that."""
    c, layout = collection(R, obj), _layout_of(R, obj)
    room = _room(R, obj)
    if c.prepared and room != c.size and R.send(layout, "shouldInvalidateLayoutForBoundsChange:", fargs=(0.0, 0.0, *room)) & 0xFF:
        R.send(layout, "invalidateLayout")
    if not c.prepared:
        c.prepared, c.size = True, room
        there = counts(R, obj)
        c.selection = [p for p in c.selection if p[0] < len(there) and p[1] < there[p[0]]]
        R.send(layout, "prepareLayout")
        R.state.setdefault(("prepared", obj), True)
    w, h = _sizes(R, layout, "collectionViewContentSize")[:2]
    clip = _clip(R, obj)
    if clip is not None:
        size = max(w, clip.frame[2]), max(h, clip.frame[3])
        if any(abs(a - b) > 0.01 for a, b in zip(size, view(R, obj).frame[2:])):
            R.send(obj, "setFrameSize:", fargs=size)
            from .appkit_scroll import _content_changed

            _content_changed(R, clip.obj)


def _from_nib_or_class(R: Runtime, obj: int, kind: str, name: str) -> int:
    """A new item (kind "") or supplementary view."""
    c, key = collection(R, obj), (kind, name)
    nib = c.nibs.get(key)
    if nib:
        out = R.m.libc.malloc_(8)
        R.m.put_u64(out, 0)
        R.send(nib, "instantiateWithOwner:topLevelObjects:", 0, out)
        array = R.m.u64(out)
        R.m.libc.free_(out)
        wanted = "NSView" if kind else "NSCollectionViewItem"
        return next((o for o in (_items(R, array) if array else []) if R.is_kind(o, wanted)), 0)
    cls = c.classes.get(key, 0)
    if not cls and not kind:                                 # one that nobody told of: named after its class, or its nib
        known = R.by_name.get(name)
        cls = known.addr if known is not None else 0
        if not cls:
            for full, k in R.by_name.items():
                if full.endswith("." + name) and _descends(k, "NSCollectionViewItem"):
                    cls = k.addr
                    break
    if not cls:
        return 0
    new = R.send(cls, "alloc")
    return R.send(new, "initWithFrame:", fargs=(0.0, 0.0, 10.0, 10.0)) if kind else R.send(new, "initWithNibName:bundle:", 0, 0)


def _descends(k, name: str) -> bool:
    while k is not None and k.name != name:
        k = k.superclass
    return k is not None


def make(R: Runtime, obj: int, kind: str, name: str, at: tuple) -> int:
    c, key = collection(R, obj), (kind, name)
    spare = c.pool.get(key)
    if spare:
        new = spare.pop()
        if R.responds(new, "prepareForReuse"):
            R.send(new, "prepareForReuse")
    else:
        new = _from_nib_or_class(R, obj, kind, name)
        if not new:
            from .exceptions import throw

            throw(R, "NSInternalInconsistencyException", f"must register a nib or a class for the identifier {name}"
                  + (f" of kind {kind}" if kind else "") + " or connect a prototype")
            return 0
        R.send(new, "retain")
        R.send(new, "setIdentifier:", new_string(R, name))
        c.names[new] = key
        if not kind:
            R.send(new, "view")              # (loaded: programs fill in its text field right away)
    if not kind:
        R.state[("item-of", new)] = (obj, at)
    return new


def _view_for(R: Runtime, what: int, category: int) -> int:
    return R.send(what, "view") if category == ITEM else what


def _retire(R: Runtime, obj: int, key: tuple) -> None:
    c = collection(R, obj)
    what = c.shown.pop(key)
    category, kind, at = key
    v = _view_for(R, what, category)
    if category == ITEM:
        if _has(R, c.delegate, "collectionView:didEndDisplayingItem:forRepresentedObjectAtIndexPath:"):
            R.send(c.delegate, "collectionView:didEndDisplayingItem:forRepresentedObjectAtIndexPath:", obj, what, _path(R, at))
        R.state.pop(("item-of", what), None)
    elif _has(R, c.delegate, "collectionView:didEndDisplayingSupplementaryView:forElementOfKind:atIndexPath:"):
        R.send(c.delegate, "collectionView:didEndDisplayingSupplementaryView:forElementOfKind:atIndexPath:", obj, what,
               new_string(R, kind), _path(R, at))
    if v and view(R, v).superview == obj:
        R.send(v, "removeFromSuperview")
    if what in c.names:
        c.pool.setdefault(c.names[what], []).append(what)


def _ask_for(R: Runtime, obj: int, a: Attributes) -> int:
    """The item or view for a place, from the program."""
    c, path = collection(R, obj), _path(R, a.path)
    if a.category == ITEM:
        if c.source:
            what = R.send(c.source, "collectionView:itemForRepresentedObjectAtIndexPath:", obj, path)
        else:
            what = R.send(obj, "newItemForRepresentedObject:", c.content[a.path[1]]) if a.path[1] < len(c.content) else 0
        if what:
            R.state[("item-of", what)] = (obj, a.path)
            chosen = a.path in c.selection
            if (R.send(what, "isSelected") & 0xFF != 0) != chosen:
                R.send(what, "setSelected:", int(chosen))
        return what
    if a.category == SUPPLEMENTARY:
        sel = "collectionView:viewForSupplementaryElementOfKind:atIndexPath:"
        return R.send(c.source, sel, obj, new_string(R, a.kind), path) if _has(R, c.source, sel) else 0
    cls = R.state.get(("decorations", c.layout), {}).get(a.kind, 0)
    return R.send(R.send(cls, "alloc"), "initWithFrame:", fargs=a.frame) if cls else 0


def _apply(R: Runtime, obj: int, what: int, attributes: int, a: Attributes) -> None:
    v = _view_for(R, what, a.category)
    if not v:
        return
    if tuple(view(R, v).frame) != a.frame:
        R.send(v, "setFrame:", fargs=a.frame)
    if view(R, v).superview != obj:
        view(R, v).translates = True
        R.send(obj, "addSubview:", v)
    if view(R, v).hidden != a.hidden:
        R.send(v, "setHidden:", int(a.hidden))
    if a.alpha < 1.0 or ("alpha-by-layout", v) in R.state:
        R.state[("alpha-by-layout", v)] = True
        R.send(v, "setAlphaValue:", fargs=(a.alpha,))
    if R.responds(what, "applyLayoutAttributes:"):
        R.send(what, "applyLayoutAttributes:", attributes)


def fill(R: Runtime, obj: int) -> bool:
    """Views for what shows. True if there are new ones."""
    from .appkit import visible_rect

    c, v = collection(R, obj), view(R, obj)
    if not c.dirty and (not c.prepared or _room(R, obj) == c.size) or c.busy or not (c.source or c.content or c.shown):
        return False
    c.busy, c.dirty, new = True, False, False
    try:
        prepare(R, obj)
        x, y, w, h = visible_rect(R, v) if v.window else (0.0, 0.0, *_room(R, obj))
        if w <= 0 or h <= 0:
            x, y, w, h = 0.0, 0.0, 0.0, 0.0
        seen = (x - 2.0, y - h / 2, w + 4.0, h * 2)                         # (some more than shows, for scrolling)
        found = R.send(c.layout, "layoutAttributesForElementsInRect:", fargs=seen) if w else 0
        wanted: Dict[tuple, int] = {}
        for attributes in _items(R, found) if found else []:
            a = _a(R, attributes)
            wanted[(a.category, a.kind, a.path)] = attributes
        for key in [k for k in c.shown if k not in wanted]:
            _retire(R, obj, key)
        for key, attributes in sorted(wanted.items(), key=lambda kv: _a(R, kv[1]).z):
            a, what = _a(R, attributes), c.shown.get(key)
            if what is None:
                what = _ask_for(R, obj, a)
                if not what:
                    continue
                c.shown[key], new = what, True
                R.send(what, "retain") if what not in c.names else None
                if a.category == ITEM and _has(R, c.delegate, "collectionView:willDisplayItem:forRepresentedObjectAtIndexPath:"):
                    R.send(c.delegate, "collectionView:willDisplayItem:forRepresentedObjectAtIndexPath:", obj, what, _path(R, a.path))
                elif a.category == SUPPLEMENTARY and \
                        _has(R, c.delegate, "collectionView:willDisplaySupplementaryView:forElementKind:atIndexPath:"):
                    R.send(c.delegate, "collectionView:willDisplaySupplementaryView:forElementKind:atIndexPath:", obj, what,
                           new_string(R, a.kind), _path(R, a.path))
            _apply(R, obj, what, attributes, a)
    finally:
        c.busy = False
    return new


def fill_all(R: Runtime, win: int = 0) -> bool:
    """Before a window is drawn: every collection in it has its views."""
    any_new = False
    for obj in list(R.data_cells.get("collections", [])):
        v = view(R, obj)
        if v.window and (not win or v.window == win) and fill(R, obj):
            any_new = True
            from .autolayout import layout_window

            layout_window(R, window(R, v.window))
    return any_new


def scrolled(R: Runtime, obj: int) -> None:
    collection(R, obj).dirty = True
    gui(R).rows_soon()


def reload(R: Runtime, obj: int) -> None:
    c = collection(R, obj)
    for key in list(c.shown):
        _retire(R, obj, key)
    c.counts, c.prepared = None, False
    if c.layout:
        R.state.pop(("flow", c.layout), None)
        R.send(c.layout, "invalidateLayout")
    changed(R, obj)                        # (how many there are is asked when it is laid out: the program may not know them yet)


# ======================================================================= NSCollectionView

@method("NSCollectionView", "initWithFrame:")
def _init(R, obj, sel):
    obj = R.send(obj, "initWithFrame:", fargs=tuple(R.d(i) for i in range(4)), cls=R.host("NSView")) or obj
    collection(R, obj)
    R.ret(obj)


@method("NSCollectionView", "initWithCoder:")
def _init_coder(R, obj, sel):
    coder = R.x(2)
    obj = R.send(obj, "initWithCoder:", coder, cls=R.host("NSView")) or obj
    c = collection(R, obj)

    def part(key):
        return R.send(coder, "decodeObjectForKey:", new_string(R, key))
    core = part("NSCollectionViewCore")
    held = R.state.get(("core", core), {}) if core else {}
    c.selectable = bool(held.get("select", R.send(coder, "decodeBoolForKey:", new_string(R, "NSSelectable")) & 0xFF))
    c.multiple = bool(held.get("several", R.send(coder, "decodeBoolForKey:", new_string(R, "NSAllowsMultipleSelection")) & 0xFF))
    if held.get("layout"):
        set_layout(R, obj, held["layout"])
    from .nib import parse_rect

    for key, name in (("NSMinGridSize", "least"), ("NSMaxGridSize", "most")):
        size = part(key)
        if size and R.is_kind(size, "NSString"):
            setattr(c, name, tuple(parse_rect(py_str(R, size))[:2]))
    c.rows = R.send(coder, "decodeIntegerForKey:", new_string(R, "NSMaxNumberOfGridRows"))
    c.columns = R.send(coder, "decodeIntegerForKey:", new_string(R, "NSMaxNumberOfGridColumns"))
    c.colors = R.send(part("NSBackgroundColors") or 0, "retain")
    _show_color(R, obj)
    R.ret(obj)


@method("_NSCollectionViewCore", "initWithCoder:")
def _core_coder(R, obj, sel):
    coder = R.x(2)

    def flag(key, default):
        return R.send(coder, "decodeBoolForKey:", new_string(R, key)) & 0xFF if \
            R.send(coder, "containsValueForKey:", new_string(R, key)) & 0xFF else default
    R.state[("core", obj)] = {"layout": R.send(coder, "decodeObjectForKey:", new_string(R, "UICollectionLayout")),
                              "select": flag("UIAllowsSelection", 1), "several": flag("UIAllowsMultipleSelection", 0)}
    R.ret(obj)


@method("NSCollectionView", "isFlipped", "acceptsFirstResponder")
def _yes(R, obj, sel):
    R.ret(1)


@method("NSCollectionView", "setDataSource:", "setDelegate:")
def _set_source(R, obj, sel):
    c = collection(R, obj)
    if sel == "setDelegate:":
        c.delegate = R.x(2)
        if c.layout:
            R.state.pop(("flow", c.layout), None)
    else:
        c.source = R.x(2)
    reload(R, obj)


@method("NSCollectionView", "dataSource", "delegate", "collectionViewLayout", "backgroundColors", "backgroundView", "itemPrototype")
def _get(R, obj, sel):
    c = collection(R, obj)
    R.ret({"dataSource": c.source, "delegate": c.delegate, "backgroundColors": c.colors, "backgroundView": c.background,
           "itemPrototype": c.prototype}[sel] if sel != "collectionViewLayout" else c.layout)


def set_layout(R: Runtime, obj: int, layout: int) -> None:
    c = collection(R, obj)
    if c.layout == layout:
        return
    if c.layout:
        R.state.pop(("layout-of", c.layout), None)
    c.layout = R.send(layout, "retain") if layout else 0
    if layout:
        R.state[("layout-of", layout)] = obj
        R.state.pop(("flow", layout), None)
    c.prepared = False
    changed(R, obj)


@method("NSCollectionView", "setCollectionViewLayout:")
def _set_layout(R, obj, sel):
    set_layout(R, obj, R.x(2))


@method("NSCollectionView", "setBackgroundColors:", "setBackgroundView:")
def _set_background(R, obj, sel):
    c, new = collection(R, obj), R.send(R.x(2), "retain") if R.x(2) else 0
    if sel == "setBackgroundView:":
        c.background = new
    else:
        c.colors = new
        _show_color(R, obj)
    _changed(R, view(R, obj))


def _show_color(R: Runtime, obj: int) -> None:
    c = collection(R, obj)
    colors = _items(R, c.colors) if c.colors else []
    view(R, obj).background = _color_rgba(R, colors[0]) if colors else None


@method("NSCollectionView", "registerClass:forItemWithIdentifier:", "registerNib:forItemWithIdentifier:")
def _register(R, obj, sel):
    where = collection(R, obj).classes if "Class" in sel else collection(R, obj).nibs
    key = ("", py_str(R, R.x(3)))
    if R.x(2):
        where[key] = R.send(R.x(2), "retain") if "Nib" in sel else R.x(2)
    else:
        where.pop(key, None)


@method("NSCollectionView", "registerClass:forSupplementaryViewOfKind:withIdentifier:",
        "registerNib:forSupplementaryViewOfKind:withIdentifier:")
def _register_extra(R, obj, sel):
    where = collection(R, obj).classes if "Class" in sel else collection(R, obj).nibs
    key = (py_str(R, R.x(3)), py_str(R, R.x(4)))
    if R.x(2):
        where[key] = R.send(R.x(2), "retain") if "Nib" in sel else R.x(2)
    else:
        where.pop(key, None)


@method("NSCollectionView", "makeItemWithIdentifier:forIndexPath:")
def _make_item(R, obj, sel):
    R.ret(make(R, obj, "", py_str(R, R.x(2)), _ip(R, R.x(3))))


@method("NSCollectionView", "makeSupplementaryViewOfKind:withIdentifier:forIndexPath:")
def _make_extra(R, obj, sel):
    R.ret(make(R, obj, py_str(R, R.x(2)), py_str(R, R.x(3)), _ip(R, R.x(4))))


@method("NSCollectionView", "reloadData")
def _reload(R, obj, sel):
    reload(R, obj)


@method("NSCollectionView", "numberOfSections")
def _sections(R, obj, sel):
    R.ret(len(counts(R, obj)))


@method("NSCollectionView", "numberOfItemsInSection:")
def _in_section(R, obj, sel):
    n = counts(R, obj)
    R.ret(n[R.x(2)] if R.x(2) < len(n) else 0)


# ---------------------------------------------------------------- changes

def _moved(R: Runtime, obj: int, new_place) -> None:
    """The contents changed: what stays keeps its view. new_place(path) -> its new path, None: gone."""
    c = collection(R, obj)
    kept = {}
    for key in list(c.shown):
        category, kind, at = key
        to = new_place(at) if category == ITEM else None
        if to is None:
            _retire(R, obj, key)
        else:
            what = c.shown.pop(key)
            kept[(category, kind, to)] = what
            R.state[("item-of", what)] = (obj, to)
    c.shown.update(kept)
    c.selection = [p for p in map(new_place, c.selection) if p is not None]
    c.counts, c.prepared = None, False
    if c.layout:
        R.state.pop(("flow", c.layout), None)
        R.send(c.layout, "invalidateLayout")
    changed(R, obj)


@method("NSCollectionView", "insertItemsAtIndexPaths:", "deleteItemsAtIndexPaths:", "reloadItemsAtIndexPaths:")
def _change_items(R, obj, sel):
    paths = sorted(_ip(R, p) for p in _all(R, R.x(2)))
    pending = R.state.get(("batch", obj))
    if pending is not None:
        pending.append((sel[:6], paths))
        return
    _changes(R, obj, [(sel[:6], paths)])


@method("NSCollectionView", "moveItemAtIndexPath:toIndexPath:")
def _move_item(R, obj, sel):
    change = ("move", [(_ip(R, R.x(2)), _ip(R, R.x(3)))])
    pending = R.state.get(("batch", obj))
    if pending is not None:
        pending.append(change)
    else:
        _changes(R, obj, [change])


@method("NSCollectionView", "insertSections:", "deleteSections:", "reloadSections:", "moveSection:toSection:")
def _change_sections(R, obj, sel):
    change = ("section-move", [(R.x(2), R.x(3))]) if sel.startswith("move") else ("section-" + sel[:6], sorted(_indexes(R, R.x(2))))
    pending = R.state.get(("batch", obj))
    if pending is not None:
        pending.append(change)
    else:
        _changes(R, obj, [change])


def _changes(R: Runtime, obj: int, changes: List[tuple]) -> None:
    """Deletions and reloads speak of the places before, insertions of those after."""
    gone = {p for what, ps in changes if what in ("delete", "reload") for p in ps}
    gone_sections = {s for what, ss in changes if what in ("section-delete", "section-reload") for s in ss}
    really_gone = {p for what, ps in changes if what == "delete" for p in ps}
    closed = {s for what, ss in changes if what == "section-delete" for s in ss}
    new = sorted(p for what, ps in changes if what == "insert" for p in ps)
    opened = sorted(s for what, ss in changes if what == "section-insert" for s in ss)
    moves = dict(m for what, ms in changes if what == "move" for m in ms)
    taken = sorted([*new, *moves.values()])
    if any(what == "section-move" for what, _ in changes):
        return reload(R, obj)

    def place(at):
        if at in gone or at[0] in gone_sections:
            return None
        if at in moves:
            return moves[at]
        section = at[0] - sum(1 for s in closed if s < at[0])
        for s in opened:
            section += s <= section
        left = [p for p in (*really_gone, *moves) if p[0] == at[0] and p[1] < at[1]]
        index = at[1] - len(left)
        for p in taken:
            if p[0] == section and p[1] <= index:
                index += 1
        return (section, index)
    _moved(R, obj, place)


@method("NSCollectionView", "performBatchUpdates:completionHandler:")
def _batch(R, obj, sel):
    updates, done = R.x(2), R.x(3)
    if done:
        done = R.m.call(R.m.stub_for("__Block_copy"), done)
    if updates:
        R.state[("batch", obj)] = []
        try:
            call_block(R, updates)
        finally:
            changes = R.state.pop(("batch", obj))
        _changes(R, obj, changes)
    if done:
        gui(R).after(0.0, lambda: call_block(R, done, 1))


# ---------------------------------------------------------------- items

def _all(R: Runtime, container: int) -> List[int]:
    if not container:
        return []
    return _items(R, R.send(container, "allObjects") if R.is_kind(container, "NSSet") else container)


@method("NSCollectionView", "itemAtIndexPath:", "itemAtIndex:")
def _item_at(R, obj, sel):
    c = collection(R, obj)
    at = _ip(R, R.x(2)) if sel.endswith("Path:") else (0, R.x(2))
    if c.dirty:
        fill(R, obj)
    R.ret(c.shown.get((ITEM, "", at), 0))


@method("NSCollectionView", "supplementaryViewForElementKind:atIndexPath:")
def _extra_at(R, obj, sel):
    R.ret(collection(R, obj).shown.get((SUPPLEMENTARY, py_str(R, R.x(2)), _ip(R, R.x(3))), 0))


@method("NSCollectionView", "indexPathForItem:")
def _path_of(R, obj, sel):
    found = R.state.get(("item-of", R.x(2)))
    R.ret(_path(R, found[1]) if found and found[0] == obj else 0)


@method("NSCollectionView", "visibleItems", "indexPathsForVisibleItems")
def _visible_items(R, obj, sel):
    if collection(R, obj).dirty:
        fill(R, obj)
    found = sorted((at, what) for (category, _k, at), what in collection(R, obj).shown.items() if category == ITEM)
    R.ret(new_array(R, [w for _at, w in found]) if sel == "visibleItems" else new_set(R, [_path(R, at) for at, _w in found]))


@method("NSCollectionView", "visibleSupplementaryViewsOfKind:", "indexPathsForVisibleSupplementaryElementsOfKind:")
def _visible_extras(R, obj, sel):
    kind = py_str(R, R.x(2))
    found = sorted((at, what) for (category, k, at), what in collection(R, obj).shown.items() if category == SUPPLEMENTARY and k == kind)
    R.ret(new_array(R, [w for _at, w in found]) if sel.startswith("visible") else new_set(R, [_path(R, at) for at, _w in found]))


def item_at(R: Runtime, obj: int, x: float, y: float) -> Optional[tuple]:
    c = collection(R, obj)
    prepare(R, obj)
    found = R.send(c.layout, "layoutAttributesForElementsInRect:", fargs=(x, y, 0.1, 0.1))
    for attributes in reversed(_items(R, found) if found else []):
        a = _a(R, attributes)
        ax, ay, w, h = a.frame
        if a.category == ITEM and ax <= x < ax + w and ay <= y < ay + h:
            return a.path
    return None


@method("NSCollectionView", "indexPathForItemAtPoint:")
def _path_at(R, obj, sel):
    at = item_at(R, obj, R.d(0), R.d(1))
    R.ret(_path(R, at) if at is not None else 0)


@method("NSCollectionView", "layoutAttributesForItemAtIndexPath:")
def _attributes_at(R, obj, sel):
    path = R.x(2)
    prepare(R, obj)
    R.ret(R.send(collection(R, obj).layout, "layoutAttributesForItemAtIndexPath:", path))


@method("NSCollectionView", "layoutAttributesForSupplementaryElementOfKind:atIndexPath:")
def _extra_attributes_at(R, obj, sel):
    kind, path = R.x(2), R.x(3)
    prepare(R, obj)
    R.ret(R.send(collection(R, obj).layout, "layoutAttributesForSupplementaryViewOfKind:atIndexPath:", kind, path))


@method("NSCollectionView", "frameForItemAtIndex:", "frameForItemAtIndex:withNumberOfItems:")
def _frame_for(R, obj, sel):
    at = R.x(2)
    prepare(R, obj)
    found = R.send(collection(R, obj).layout, "layoutAttributesForItemAtIndexPath:", _path(R, (0, at)))
    R.ret_d(*(_a(R, found).frame if found else (0.0,) * 4))


# ======================================================================= selection

_FLAGS = {"isSelectable": "selectable", "allowsMultipleSelection": "multiple", "allowsEmptySelection": "empty"}


@method("NSCollectionView", *_FLAGS)
def _flag(R, obj, sel):
    R.ret(int(getattr(collection(R, obj), _FLAGS[sel])))


@method("NSCollectionView", "setSelectable:", "setAllowsMultipleSelection:", "setAllowsEmptySelection:")
def _set_flag(R, obj, sel):
    setattr(collection(R, obj), {"setS": "selectable", "setAllowsM": "multiple", "setAllowsE": "empty"}[sel[:4] if sel[3] == "S" else sel[:10]],
            bool(R.x(2) & 0xFF))


def select(R: Runtime, obj: int, paths) -> None:
    c = collection(R, obj)
    old, c.selection = set(c.selection), sorted(paths)
    for at in old ^ set(c.selection):
        what = c.shown.get((ITEM, "", at))
        if what:
            R.send(what, "setSelected:", int(at in c.selection))
    _changed(R, view(R, obj))


def _user_select(R: Runtime, obj: int, paths) -> None:
    """The user chose: the delegate may refuse, and is told."""
    c = collection(R, obj)
    old, new = set(c.selection), set(paths)
    for verb, which in (("Deselect", old - new), ("Select", new - old)):
        sel = f"collectionView:should{verb}ItemsAtIndexPaths:"
        if which and _has(R, c.delegate, sel):
            allowed = {_ip(R, p) for p in _all(R, R.send(c.delegate, sel, obj, new_set(R, [_path(R, p) for p in sorted(which)])))}
            if verb == "Select":
                new = new - which | allowed
            else:
                new = new | which - allowed
    if not new and old and not c.empty:
        return
    if new == old:
        return
    select(R, obj, new)
    for verb, which in (("Deselect", old - new), ("Select", new - old)):
        sel = f"collectionView:did{verb}ItemsAtIndexPaths:"
        if which and _has(R, c.delegate, sel):
            R.send(c.delegate, sel, obj, new_set(R, [_path(R, p) for p in sorted(which)]))


@method("NSCollectionView", "selectionIndexPaths")
def _selection(R, obj, sel):
    R.ret(new_set(R, [_path(R, p) for p in collection(R, obj).selection]))


@method("NSCollectionView", "selectionIndexes")
def _selection_indexes(R, obj, sel):
    R.ret(new_index_set(R, [p[1] for p in collection(R, obj).selection if p[0] == 0]))


@method("NSCollectionView", "setSelectionIndexPaths:")
def _set_selection(R, obj, sel):
    select(R, obj, [_ip(R, p) for p in _all(R, R.x(2))])


@method("NSCollectionView", "setSelectionIndexes:")
def _set_selection_indexes(R, obj, sel):
    select(R, obj, [(0, i) for i in _indexes(R, R.x(2))])


@method("NSCollectionView", "selectItemsAtIndexPaths:scrollPosition:")
def _select_paths(R, obj, sel):
    c, paths, where = collection(R, obj), [_ip(R, p) for p in _all(R, R.x(2))], R.x(3)
    select(R, obj, set(c.selection) | set(paths) if c.multiple else paths[:1])
    if where and paths:
        scroll_to(R, obj, paths[0], where)


@method("NSCollectionView", "deselectItemsAtIndexPaths:")
def _deselect_paths(R, obj, sel):
    select(R, obj, set(collection(R, obj).selection) - {_ip(R, p) for p in _all(R, R.x(2))})


@method("NSCollectionView", "selectAll:", "deselectAll:")
def _select_all(R, obj, sel):
    c = collection(R, obj)
    if sel == "deselectAll:":
        _user_select(R, obj, [])
    elif c.selectable and c.multiple:
        _user_select(R, obj, _all_paths(R, obj))


@method("NSCollectionView", "scrollToItemsAtIndexPaths:scrollPosition:")
def _scroll_to_paths(R, obj, sel):
    paths = sorted(_ip(R, p) for p in _all(R, R.x(2)))
    if paths:
        scroll_to(R, obj, paths[0], R.x(3))


def scroll_to(R: Runtime, obj: int, at: tuple, where: int) -> None:
    """where: NSCollectionViewScrollPosition (top 1, center 2, bottom 4, left 8, middle 16, right 32); 0: only as far as needed."""
    c = collection(R, obj)
    prepare(R, obj)
    found = R.send(c.layout, "layoutAttributesForItemAtIndexPath:", _path(R, at))
    clip = _clip(R, obj)
    if not found or clip is None:
        return
    x, y, w, h = _a(R, found).frame
    if not where & 0x3F:
        R.send(obj, "scrollRectToVisible:", fargs=(x, y, w, h))
        return
    cw, ch = clip.frame[2:]
    ox, oy = clip.origin
    if where & 7:
        oy = y if where & 1 else y - (ch - h) / 2 if where & 2 else y + h - ch
    if where & 0x38:
        ox = x if where & 8 else x - (cw - w) / 2 if where & 16 else x + w - cw
    _x, _y, vw, vh = view(R, obj).frame
    R.send(obj, "scrollPoint:", fargs=(max(0.0, min(ox, vw - cw)), max(0.0, min(oy, vh - ch))))


@method("NSCollectionView", "mouseDown:")
def _mouse(R, obj, sel):
    from .appkit_events import COMMAND, SHIFT, _info

    c, event = collection(R, obj), R.x(2)
    e = _info(R, event)
    if not c.selectable:
        return R.send(obj, "mouseDown:", event, cls=R.host("NSView"))
    at, flags = item_at(R, obj, *from_window(R, obj, *e.get("location", (0.0, 0.0)))), e.get("flags", 0)
    if at is None:
        if not flags & (COMMAND | SHIFT):
            _user_select(R, obj, [])
        return
    if flags & COMMAND and c.multiple:
        _user_select(R, obj, set(c.selection) ^ {at})
        c.anchor = at
    elif flags & SHIFT and c.multiple and c.anchor is not None:
        lo, hi = sorted((c.anchor, at))
        _user_select(R, obj, [p for p in _all_paths(R, obj) if lo <= p <= hi])
    else:
        from .appkit_collection_drag import item_drag

        if at in c.selection and not flags & COMMAND and item_drag(R, obj, at, event):
            return
        if flags & COMMAND and at in c.selection:
            _user_select(R, obj, [])
        elif c.selection != [at]:
            fresh = at not in c.selection
            _user_select(R, obj, [at])
            if fresh:
                item_drag(R, obj, at, event)
        c.anchor = at


@method("NSCollectionView", "keyDown:")
def _key(R, obj, sel):
    from .appkit_events import SHIFT, _info

    c, e = collection(R, obj), _info(R, R.x(2))
    key, paths = e.get("plain", ""), _all_paths(R, obj)
    way = {"\uf700": (0, -1), "\uf701": (0, 1), "\uf702": (-1, 0), "\uf703": (1, 0)}.get(key)
    if way is None or not c.selectable or not paths:
        return R.send(obj, "keyDown:", R.x(2), cls=R.host("NSView"))
    now = c.selection[-1] if c.selection and way > (0, 0) else c.selection[0] if c.selection else None
    if now is None:
        to = paths[0] if way > (0, 0) else paths[-1]
    elif way[0]:
        k = paths.index(now) + way[0]
        to = paths[k] if 0 <= k < len(paths) else now
    else:
        to = _beside(R, obj, now, way[1]) or now
    if e.get("flags", 0) & SHIFT and c.multiple and c.selection:
        _user_select(R, obj, set(c.selection) | {to})
    else:
        _user_select(R, obj, [to])
        c.anchor = to
    scroll_to(R, obj, to, 0)


def _beside(R: Runtime, obj: int, at: tuple, down: int) -> Optional[tuple]:
    """The nearest item in the next line above or below."""
    layout = collection(R, obj).layout
    found = R.send(layout, "layoutAttributesForItemAtIndexPath:", _path(R, at))
    if not found:
        return None
    x, y, w, h = _a(R, found).frame
    wide, high = view(R, obj).frame[2:]
    zone = (0.0, y + h, wide, high - y - h) if down > 0 else (0.0, 0.0, wide, y)
    others = [_a(R, o) for o in _items(R, R.send(layout, "layoutAttributesForElementsInRect:", fargs=zone))]
    best = None
    for a in others:
        ax, ay, aw, ah = a.frame
        if a.category != ITEM or (ay < y + h - 0.5 if down > 0 else ay + ah > y + 0.5):
            continue
        far = (abs((ay - y) if down > 0 else (y - ay)), abs(ax + aw / 2 - x - w / 2))
        if best is None or far < best[0]:
            best = far, a.path
    return best[1] if best else None


# ======================================================================= the older way: content and a prototype

@method("NSCollectionView", "setContent:")
def _set_content(R, obj, sel):
    c = collection(R, obj)
    c.array = R.send(R.x(2), "retain") if R.x(2) else 0
    c.content = list(_items(R, c.array)) if c.array else []
    reload(R, obj)


@method("NSCollectionView", "content")
def _content(R, obj, sel):
    c = collection(R, obj)
    R.ret(c.array or new_array(R, []))


@method("NSCollectionView", "setItemPrototype:")
def _set_prototype(R, obj, sel):
    collection(R, obj).prototype = R.send(R.x(2), "retain") if R.x(2) else 0
    reload(R, obj)


@method("NSCollectionView", "newItemForRepresentedObject:")
def _new_item(R, obj, sel):
    c, value = collection(R, obj), R.x(2)
    if not c.prototype:
        return R.ret(0)
    new = R.send(c.prototype, "copy")
    R.send(new, "setRepresentedObject:", value)
    R.ret(new)


@method("NSCollectionView", "minItemSize", "maxItemSize")
def _item_size(R, obj, sel):
    c = collection(R, obj)
    R.ret_d(*(c.least if sel[1] == "i" else c.most))


@method("NSCollectionView", "setMinItemSize:", "setMaxItemSize:")
def _set_item_size(R, obj, sel):
    setattr(collection(R, obj), "least" if sel[4] == "i" else "most", (R.d(0), R.d(1)))
    reload(R, obj)


@method("NSCollectionView", "maxNumberOfRows", "maxNumberOfColumns")
def _most(R, obj, sel):
    c = collection(R, obj)
    R.ret(c.rows if sel.endswith("Rows") else c.columns)


@method("NSCollectionView", "setMaxNumberOfRows:", "setMaxNumberOfColumns:")
def _set_most(R, obj, sel):
    setattr(collection(R, obj), "rows" if "Rows" in sel else "columns", R.x(2))
    reload(R, obj)


@method("NSCollectionView", "setBackgroundViewScrollsWithContent:",
        "draggingImageForItemsAtIndexPaths:withEvent:offset:", "toggleSectionCollapse:")
def _nothing(R, obj, sel):
    R.ret(0)


# ======================================================================= NSCollectionViewItem

@method("NSCollectionViewItem", "collectionView")
def _of(R, obj, sel):
    R.ret(R.state.get(("item-of", obj), (0,))[0])


@method("NSCollectionViewItem", "isSelected", "highlightState")
def _item_state(R, obj, sel):
    R.ret(R.state.get(("item-" + sel, obj), 0))


@method("NSCollectionViewItem", "setSelected:", "setHighlightState:")
def _set_item_state(R, obj, sel):
    key = "isSelected" if sel == "setSelected:" else "highlightState"
    if key == "isSelected":
        R.send(obj, "willChangeValueForKey:", new_string(R, "selected"))
    R.state[("item-" + key, obj)] = R.x(2) & 0xFF
    if key == "isSelected":
        R.send(obj, "didChangeValueForKey:", new_string(R, "selected"))


@method("NSCollectionViewItem", "imageView", "textField")
def _item_part(R, obj, sel):
    R.ret(R.state.get(("item-" + sel, obj), 0))


@method("NSCollectionViewItem", "setImageView:", "setTextField:")
def _set_item_part(R, obj, sel):
    R.state[("item-" + sel[3].lower() + sel[4:-1], obj)] = R.x(2)


@method("NSCollectionViewItem", "prepareForReuse", "applyLayoutAttributes:", "willTransitionFromLayout:toLayout:",
        "didTransitionFromLayout:toLayout:")
def _item_nothing(R, obj, sel):
    pass


@method("NSCollectionViewItem", "preferredLayoutAttributesFittingAttributes:")
def _item_fitting(R, obj, sel):
    R.ret(R.x(2))


@method("NSCollectionViewItem", "copy", "copyWithZone:")
def _item_copy(R, obj, sel):
    """A prototype's copy: with a copy of its view."""
    new = R.send(R.send(R.class_of(obj).addr, "alloc"), "init")
    v = R.send(obj, "view")
    if v:
        data = R.send(R.host("NSKeyedArchiver").addr, "archivedDataWithRootObject:", v)
        R.send(new, "setView:", R.send(R.host("NSKeyedUnarchiver").addr, "unarchiveObjectWithData:", data))
    R.ret(new)


def natural_size(R: Runtime, obj: int) -> Tuple[float, float]:
    """How much room the items take (the view itself fills its clip view)."""
    c = collection(R, obj)
    return tuple(_sizes(R, c.layout, "collectionViewContentSize")[:2]) if c.layout and c.prepared else (0.0, 0.0)      # type: ignore

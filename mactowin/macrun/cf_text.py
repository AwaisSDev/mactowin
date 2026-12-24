"""CFCharacterSet (an NSCharacterSet), CFStringNormalize and CFStringTransform, Pascal strings."""

from __future__ import annotations

import struct
import unicodedata

from .foundation import new_string, py_str
from .libsystem import libc
from .objc import Runtime


def _R(L) -> Runtime:
    return L.m.objc


_PREDEFINED = {1: "controlCharacterSet", 2: "whitespaceCharacterSet", 3: "whitespaceAndNewlineCharacterSet",
               4: "decimalDigitCharacterSet", 5: "letterCharacterSet", 6: "lowercaseLetterCharacterSet",
               7: "uppercaseLetterCharacterSet", 8: "nonBaseCharacterSet", 9: "decomposableCharacterSet",
               10: "alphanumericCharacterSet", 11: "punctuationCharacterSet", 12: "illegalCharacterSet",
               13: "capitalizedLetterCharacterSet", 14: "symbolCharacterSet", 15: "newlineCharacterSet"}


@libc("CFCharacterSetGetPredefined")
def _predefined(L):
    R, name = _R(L), _PREDEFINED.get(L.arg(0))
    cls = R.host("NSCharacterSet").addr
    kept = R.data_cells.setdefault("cf-character-sets", {})
    if name and name not in kept and R.responds(cls, name):
        kept[name] = R.send(cls, name)
    L.ret(kept.get(name, 0))


@libc("CFCharacterSetCreateWithCharactersInRange")
def _with_range(L):
    L.ret(_R(L).send(_R(L).host("NSCharacterSet").addr, "characterSetWithRange:", L.arg(1), L.arg(2)))


@libc("CFCharacterSetCreateWithCharactersInString", "CFCharacterSetCreateWithBitmapRepresentation")
def _with_string(L):
    sel = "characterSetWithCharactersInString:" if L.stub_kind.endswith("String") else "characterSetWithBitmapRepresentation:"
    L.ret(_R(L).send(_R(L).host("NSCharacterSet").addr, sel, L.arg(1)))


@libc("CFCharacterSetCreateMutable")
def _mutable(L):
    R = _R(L)
    L.ret(R.send(R.send(R.host("NSMutableCharacterSet").addr, "alloc"), "init"))


@libc("CFCharacterSetCreateCopy", "CFCharacterSetCreateMutableCopy", "CFCharacterSetCreateInvertedSet",
      "CFCharacterSetCreateBitmapRepresentation")
def _derived(L):
    L.ret(_R(L).send(L.arg(1), {"CFCharacterSetCreateCopy": "copy", "CFCharacterSetCreateMutableCopy": "mutableCopy",
                                "CFCharacterSetCreateInvertedSet": "invertedSet"}.get(L.stub_kind, "bitmapRepresentation")))


@libc("CFCharacterSetIsCharacterMember", "CFCharacterSetIsLongCharacterMember")
def _is_member(L):
    char = L.arg(1) & (0xFFFFFFFF if "Long" in L.stub_kind else 0xFFFF)
    L.ret(_R(L).send(L.arg(0), "longCharacterIsMember:", char) & 0xFF)


@libc("CFCharacterSetIsSupersetOfSet", "CFCharacterSetHasMemberInPlane")
def _compare(L):
    L.ret(_R(L).send(L.arg(0), "isSupersetOfSet:" if "Superset" in L.stub_kind else "hasMemberInPlane:", L.arg(1)) & 0xFF)


@libc("CFCharacterSetAddCharactersInRange", "CFCharacterSetRemoveCharactersInRange")
def _change_range(L):
    _R(L).send(L.arg(0), "addCharactersInRange:" if "Add" in L.stub_kind else "removeCharactersInRange:", L.arg(1), L.arg(2))
    L.ret(0)


@libc("CFCharacterSetAddCharactersInString", "CFCharacterSetRemoveCharactersInString", "CFCharacterSetUnion",
      "CFCharacterSetIntersect")
def _change(L):
    _R(L).send(L.arg(0), {"CFCharacterSetAddCharactersInString": "addCharactersInString:",
                          "CFCharacterSetRemoveCharactersInString": "removeCharactersInString:",
                          "CFCharacterSetUnion": "formUnionWithCharacterSet:"}.get(L.stub_kind, "formIntersectionWithCharacterSet:"),
               L.arg(1))
    L.ret(0)


@libc("CFCharacterSetInvert")
def _invert(L):
    _R(L).send(L.arg(0), "invert")
    L.ret(0)


@libc("CFCharacterSetGetTypeID")
def _type_id(L):
    L.ret(24)


# ======================================================================= strings

@libc("CFStringNormalize")
def _normalize(L):
    R, s = _R(L), L.arg(0)
    form = ("NFD", "NFKD", "NFC", "NFKC")[L.arg(1) & 3]
    R.send(s, "setString:", new_string(R, unicodedata.normalize(form, py_str(R, s))))
    L.ret(0)


@libc("CFStringTransform")
def _transform(L):
    """(CFMutableStringRef, CFRange *, transform, reverse) -> whether it could."""
    R, s, at, name, reverse = _R(L), L.arg(0), L.arg(1), L.arg(2), L.arg(3) & 0xFF
    text = py_str(R, s)
    start, n = struct.unpack("<qq", L.m.read(at, 16)) if at else (0, len(text))
    done = R.send(new_string(R, text[start:start + n]), "stringByApplyingTransform:reverse:", name, reverse)
    if not done:
        return L.ret(0)
    new = py_str(R, done)
    R.send(s, "setString:", new_string(R, text[:start] + new + text[start + n:]))
    if at:
        L.m.write(at, struct.pack("<qq", start, len(new)))
    L.ret(1)


@libc("CFStringCreateWithPascalString")
def _from_pascal(L):
    raw = L.m.read(L.arg(1) + 1, L.m.u8(L.arg(1))) if L.arg(1) else b""
    L.ret(new_string(_R(L), bytes(raw).decode("mac_roman")))


@libc("CFStringGetPascalString")
def _to_pascal(L):
    raw = py_str(_R(L), L.arg(0)).encode("mac_roman", "replace")
    if len(raw) > 255 or len(raw) + 1 > L.arg(2):
        return L.ret(0)
    L.m.write(L.arg(1), bytes([len(raw)]) + raw)
    L.ret(1)


@libc("CFStringCreateMutableWithExternalCharactersNoCopy")
def _external(L):
    """Holds the characters given; the program's buffer itself is not written to."""
    R, chars, n = _R(L), L.arg(1), L.arg(2)
    text = bytes(L.m.read(chars, 2 * n)).decode("utf-16-le", "surrogatepass") if chars and n else ""
    L.ret(R.send(R.host("NSMutableString").addr, "stringWithString:", new_string(R, text)))


@libc("CFStringSetExternalCharactersNoCopy")
def _set_external(L):
    R, chars, n = _R(L), L.arg(1), L.arg(2)
    text = bytes(L.m.read(chars, 2 * n)).decode("utf-16-le", "surrogatepass") if chars and n else ""
    R.send(L.arg(0), "setString:", new_string(R, text))
    L.ret(0)


@libc("CFGetAllocator")
def _allocator(L):
    L.ret(0)                                              # kCFAllocatorDefault

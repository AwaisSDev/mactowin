"""The keychain: passwords and other secrets that programs keep (SecItemAdd and its kin, and the older SecKeychain functions).

Each program has a keychain of its own. On Windows it is a file only this user of this PC can read (DPAPI). Elsewhere there is nothing
like that to be had without a password, so what is in it is forgotten when the program ends; MACTOWIN_KEYCHAIN=<file> keeps it in that
file, unprotected (for tests)."""

from __future__ import annotations

import base64
import json
import os
import re
import time
from typing import Dict, List, Optional

from .libsystem import libc
from .objc import KNOWN_STRING_CONSTANTS, host_class

OK, NOT_FOUND, DUPLICATE, BAD_PARAMETER = 0, -25300, -25299, -50
MESSAGES = {OK: "No error.", NOT_FOUND: "The specified item could not be found in the keychain.",
            DUPLICATE: "The specified item already exists in the keychain.",
            BAD_PARAMETER: "One or more parameters passed to a function were not valid.", -128: "User canceled the operation.",
            -25293: "The user name or passphrase you entered is not correct.", -25308: "User interaction is not allowed.",
            -34018: "A required entitlement isn't present."}

KNOWN_STRING_CONSTANTS.update({f"_kSec{name}": value for name, value in (pair.split("=") for pair in (
    "Class=class ClassGenericPassword=genp ClassInternetPassword=inet ClassCertificate=cert ClassKey=keys ClassIdentity=idnt "
    "AttrAccessible=pdmn AttrAccessGroup=agrp AttrSynchronizable=sync AttrSynchronizableAny=syna AttrCreationDate=cdat "
    "AttrModificationDate=mdat AttrDescription=desc AttrComment=icmt AttrCreator=crtr AttrType=type AttrLabel=labl AttrIsInvisible=invi "
    "AttrIsNegative=nega AttrAccount=acct AttrService=svce AttrGeneric=gena AttrSecurityDomain=sdmn AttrServer=srvr AttrProtocol=ptcl "
    "AttrAuthenticationType=atyp AttrPort=port AttrPath=path AttrApplicationLabel=klbl AttrApplicationTag=atag AttrKeyClass=kcls "
    "ReturnData=r_Data ReturnAttributes=r_Attributes ReturnRef=r_Ref ReturnPersistentRef=r_PersistentRef "
    "ValueData=v_Data ValueRef=v_Ref ValuePersistentRef=v_PersistentRef "
    "MatchLimit=m_Limit MatchLimitOne=m_LimitOne MatchLimitAll=m_LimitAll MatchItemList=m_ItemList "
    "AttrAccessibleWhenUnlocked=ak AttrAccessibleAfterFirstUnlock=ck AttrAccessibleAlways=dk AttrAccessibleWhenUnlockedThisDeviceOnly=aku "
    "AttrAccessibleAfterFirstUnlockThisDeviceOnly=cku AttrAccessibleWhenPasscodeSetThisDeviceOnly=akpu").split())})

# what tells two items of a class apart
PRIMARY = {"genp": ("acct", "svce", "agrp", "sync"), "inet": ("acct", "sdmn", "srvr", "ptcl", "atyp", "port", "path", "agrp", "sync")}
host_class("SecKeychainItem", "NSObject")


# ======================================================================= the file

def _dpapi(data: bytes, protect: bool) -> bytes:
    """Windows' protection of a user's secrets."""
    import ctypes
    from ctypes import wintypes as W

    class Blob(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)       # type: ignore[attr-defined]
    kernel = ctypes.WinDLL("kernel32")                         # type: ignore[attr-defined]
    fn = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, W.DWORD, ctypes.POINTER(Blob)]
    fn.restype = W.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    text = ctypes.create_string_buffer(data, len(data))
    given, made = Blob(len(data), ctypes.cast(text, ctypes.POINTER(ctypes.c_char))), Blob()
    if not fn(ctypes.byref(given), None, None, None, None, 1, ctypes.byref(made)):          # CRYPTPROTECT_UI_FORBIDDEN
        raise OSError(ctypes.get_last_error(), "Windows does not open this keychain")       # type: ignore[attr-defined]
    try:
        return ctypes.string_at(made.data, made.size)
    finally:
        kernel.LocalFree(ctypes.cast(made.data, ctypes.c_void_p))


def _place(R) -> str:
    """The file of this program's keychain; "" when there is none."""
    if os.environ.get("MACTOWIN_KEYCHAIN"):
        return os.environ["MACTOWIN_KEYCHAIN"]
    if os.name != "nt":
        return ""
    from .foundation import info_plist

    name = info_plist(R).get("CFBundleIdentifier") or os.path.basename(str(R.m.exe_path))
    return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "mactowin", "keychains", re.sub(r"[^\w.-]", "_", str(name)))


def _plain(value):
    return {"base64": base64.b64encode(value).decode()} if isinstance(value, bytes) else value


def _back(value):
    return base64.b64decode(value["base64"]) if isinstance(value, dict) else value


class Keychain:
    def __init__(self, R):
        self.R, self.items = R, []                         # type: ignore[var-annotated]
        self.file, self.next, self.broken = _place(R), 1, False
        self.protected = os.name == "nt" and not os.environ.get("MACTOWIN_KEYCHAIN")
        if self.file and os.path.exists(self.file):
            try:
                with open(self.file, "rb") as f:
                    data = f.read()
                known = json.loads(_dpapi(data, False) if self.protected else data)
                self.items = [{k: _back(v) for k, v in item.items()} for item in known]
                self.next = 1 + max((i["number"] for i in self.items), default=0)
            except (OSError, ValueError, KeyError, TypeError):
                self.broken = True                         # (another user's, or damaged: it is not written over)

    def save(self) -> None:
        if not self.file or self.broken:
            return
        data = json.dumps([{k: _plain(v) for k, v in item.items() if k != "v_Ref"} for item in self.items
                           if "v_Ref" not in item or "v_Data" in item]).encode()
        os.makedirs(os.path.dirname(self.file) or ".", exist_ok=True)
        new = f"{self.file}.{os.getpid()}"
        fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(_dpapi(data, True) if self.protected else data)
        os.replace(new, self.file)

    # ------------------------------------------------------------------ what programs do
    def add(self, attributes: dict) -> Optional[dict]:
        """The new item, or None if there is one like it."""
        kind = attributes.get("class")
        item = {k: v for k, v in attributes.items() if k in ("class", "v_Data", "v_Ref") or not k.startswith(("r_", "m_", "u_", "v_", "nleg", "kSecUse"))}
        for k in PRIMARY.get(kind, ()):
            if k in ("acct", "svce", "srvr") and kind in ("genp", "inet") and (k != "svce" or kind == "genp") and (k != "srvr" or kind == "inet"):
                item.setdefault(k, "")
        keys = PRIMARY.get(kind)
        for other in self.items:
            if other["class"] == kind and (all(other.get(k) == item.get(k) for k in keys) if keys else
                                           item.get("v_Data") is not None and other.get("v_Data") == item["v_Data"] or
                                           item.get("v_Ref") is not None and other.get("v_Ref") == item["v_Ref"]):
                return None
        item.setdefault("labl", item.get("svce") or item.get("srvr") or "")
        item["cdat"] = item["mdat"] = time.time()
        item["number"], self.next = self.next, self.next + 1
        self.items.append(item)
        self.save()
        return item

    def find(self, query: dict) -> List[dict]:
        number = query.get("v_PersistentRef")
        wanted = {k: v for k, v in query.items() if not k.startswith(("r_", "m_", "u_", "v_", "kSecUse", "nleg")) and k not in ("agrp", "pdmn", "accc") and
                  v != "syna"}
        if isinstance(number, bytes):
            return [i for i in self.items if i["number"] == int.from_bytes(number[4:], "big")]
        ref = query.get("v_Ref")
        return [i for i in self.items if all(i.get(k) == v or k == "sync" and not v and not i.get(k) for k, v in wanted.items()) and
                (ref is None or i.get("v_Ref") == ref or self.R.state.get(ref) is i)]


def keychain(R) -> Keychain:
    k = R.data_cells.get("keychain")
    if k is None:
        k = R.data_cells["keychain"] = Keychain(R)
    return k


# ======================================================================= SecItem...

def _query(R, obj: int) -> dict:
    """A dictionary of attributes as Python has them."""
    from .foundation import py_str, to_python
    from .foundation_collections import _entries
    from .foundation_extras import data_bytes

    out = {}
    for k, v in _entries(R, obj).values():
        key = py_str(R, k)
        if key in ("v_Ref", "accc", "m_ItemList"):
            out[key] = v
        elif R.is_kind(v, "NSData"):
            out[key] = data_bytes(R, v)
        elif R.is_kind(v, "NSDate"):
            from .foundation_time import date_value

            out[key] = date_value(R, v)
        else:
            out[key] = to_python(R, v)
    return out


def _object(R, key: str, value) -> int:
    from .foundation import from_python
    from .foundation_extras import new_data
    from .foundation_time import new_date

    if isinstance(value, bytes):
        return new_data(R, value)
    return value if key == "v_Ref" else new_date(R, value) if key in ("cdat", "mdat") else from_python(R, value)


def reference(R, item: dict) -> int:
    """A SecKeychainItemRef; the key or certificate itself, if it is one."""
    if "v_Ref" in item:
        return item["v_Ref"]
    known: Dict[int, int] = R.data_cells.setdefault("keychain items", {})
    if item["number"] not in known:
        known[item["number"]] = ref = R.alloc(R.host("SecKeychainItem"))
        R.state[ref] = item
    return known[item["number"]]


def _persistent(item: dict) -> bytes:
    return item["class"].encode() + item["number"].to_bytes(8, "big")


def _answer(R, item: dict, query: dict) -> int:
    from .foundation import new_string
    from .foundation_collections import new_dictionary
    from .foundation_extras import new_data

    parts = {}
    if query.get("r_Attributes"):
        parts = {k: _object(R, k, v) for k, v in item.items() if k not in ("number", "v_Data", "v_Ref")}
    if query.get("r_Data") and "v_Data" in item:
        parts["v_Data"] = new_data(R, item["v_Data"])
    if query.get("r_Ref"):
        parts["v_Ref"] = reference(R, item)
    if query.get("r_PersistentRef"):
        parts["v_PersistentRef"] = new_data(R, _persistent(item))
    asked = sum(bool(query.get(k)) for k in ("r_Attributes", "r_Data", "r_Ref", "r_PersistentRef"))
    if asked == 1 and not query.get("r_Attributes"):
        return next(iter(parts.values()), 0)
    return new_dictionary(R, [(new_string(R, k), v) for k, v in parts.items() if v])


def _status(L, code: int) -> None:
    L.ret(code & 0xFFFFFFFF)


def _out(L, at: int, value: int) -> None:
    if at:
        L.m.put_u64(at, value)


@libc("SecItemAdd")
def _item_add(L):
    R = L.m.objc
    q = _query(R, L.arg(0))
    if "class" not in q and "v_Ref" not in q:
        return _status(L, BAD_PARAMETER)
    q.setdefault("class", "keys")
    item = keychain(R).add(q)
    if item is None:
        return _status(L, DUPLICATE)
    asked = any(q.get(k) for k in ("r_Attributes", "r_Data", "r_Ref", "r_PersistentRef"))
    _out(L, L.arg(1), _answer(R, item, q) if asked and L.arg(1) else 0)
    _status(L, OK)


@libc("SecItemCopyMatching")
def _item_copy(L):
    from .foundation import new_array

    R = L.m.objc
    q = _query(R, L.arg(0))
    _out(L, L.arg(1), 0)
    if not any(k in q for k in ("class", "v_Ref", "v_PersistentRef", "m_ItemList")):
        return _status(L, BAD_PARAMETER)
    found = keychain(R).find(q)
    if not found:
        return _status(L, NOT_FOUND)
    limit = q.get("m_Limit", "m_LimitOne")
    most = len(found) if limit == "m_LimitAll" else int(limit) if isinstance(limit, (int, float)) else 1
    if L.arg(1) and any(q.get(k) for k in ("r_Attributes", "r_Data", "r_Ref", "r_PersistentRef")):
        answers = [_answer(R, item, q) for item in found[:most]]
        _out(L, L.arg(1), answers[0] if limit == "m_LimitOne" else new_array(R, answers))
    _status(L, OK)


@libc("SecItemUpdate")
def _item_update(L):
    R = L.m.objc
    k, changes = keychain(R), _query(R, L.arg(1))
    found = k.find(_query(R, L.arg(0)))
    for item in found:
        keys = PRIMARY.get(item["class"], ())
        new = {**item, **changes}
        if keys and any(o is not item and o["class"] == item["class"] and all(o.get(n) == new.get(n) for n in keys) for o in k.items):
            return _status(L, DUPLICATE)
        item.update(changes)
        item["mdat"] = time.time()
    if found:
        k.save()
    _status(L, OK if found else NOT_FOUND)


@libc("SecItemDelete")
def _item_delete(L):
    R = L.m.objc
    k = keychain(R)
    found = k.find(_query(R, L.arg(0)))
    k.items = [i for i in k.items if not any(i is f for f in found)]
    if found:
        k.save()
    _status(L, OK if found else NOT_FOUND)


# ======================================================================= the functions from before those

def _text(L, count: int, at: int) -> str:
    return L.m.read(at, count & 0xFFFFFFFF).decode("utf-8", "replace") if at and count & 0xFFFFFFFF else ""


def _give_password(L, item: dict, length: int, data: int) -> None:
    secret = item.get("v_Data", b"")
    if length:
        L.m.write(length, len(secret).to_bytes(4, "little"))
    if data:
        at = L.m.libc.malloc_(max(len(secret), 1))
        L.m.write(at, secret)
        L.m.put_u64(data, at)


@libc("SecKeychainAddGenericPassword")
def _add_generic(L):
    # (keychain, service length, service, account length, account, password length, password, item *)
    R = L.m.objc
    item = keychain(R).add({"class": "genp", "svce": _text(L, L.arg(1), L.arg(2)), "acct": _text(L, L.arg(3), L.arg(4)),
                            "v_Data": bytes(L.m.read(L.arg(6), L.arg(5) & 0xFFFFFFFF)) if L.arg(5) & 0xFFFFFFFF else b""})
    if item is None:
        return _status(L, DUPLICATE)
    if L.arg(7):
        L.m.put_u64(L.arg(7), reference(R, item))
    _status(L, OK)


@libc("SecKeychainFindGenericPassword")
def _find_generic(L):
    # (keychain, service length, service, account length, account, password length *, password **, item *)
    R = L.m.objc
    q = {"class": "genp", "svce": _text(L, L.arg(1), L.arg(2)), "acct": _text(L, L.arg(3), L.arg(4))}
    found = keychain(R).find({k: v for k, v in q.items() if v})
    if not found:
        return _status(L, NOT_FOUND)
    _give_password(L, found[0], L.arg(5), L.arg(6))
    if L.arg(7):
        L.m.put_u64(L.arg(7), reference(R, found[0]))
    _status(L, OK)


@libc("SecKeychainItemFreeContent")
def _free_content(L):
    if L.arg(1):
        L.m.libc.free_(L.arg(1))
    _status(L, OK)


@libc("SecKeychainItemModifyContent", "SecKeychainItemModifyAttributesAndData")
def _modify_content(L):
    # (item, attributes, length, data)
    R = L.m.objc
    item = R.state.get(L.arg(0))
    if not isinstance(item, dict):
        return _status(L, NOT_FOUND)
    if L.arg(3):
        item["v_Data"], item["mdat"] = bytes(L.m.read(L.arg(3), L.arg(2) & 0xFFFFFFFF)), time.time()
        keychain(R).save()
    _status(L, OK)


@libc("SecKeychainItemDelete")
def _delete_item(L):
    R = L.m.objc
    k, item = keychain(R), R.state.get(L.arg(0))
    k.items = [i for i in k.items if i is not item]
    k.save()
    _status(L, OK)


@libc("SecKeychainCopyDefault", "SecKeychainOpen", "SecKeychainCopySearchList", "SecKeychainCopyDomainDefault")
def _default_keychain(L):
    R = L.m.objc
    one = R.data_cells.setdefault("the keychain", 0) or R.alloc(R.host("NSObject"))
    R.data_cells["the keychain"] = one
    at = L.arg(1) if L.stub_kind in ("SecKeychainOpen", "SecKeychainCopyDomainDefault") else L.arg(0)
    if L.stub_kind == "SecKeychainCopySearchList":
        from .foundation import new_array

        one = new_array(R, [one])
    _out(L, at, one)
    _status(L, OK)


@libc("SecKeychainUnlock", "SecKeychainLock", "SecKeychainSetUserInteractionAllowed", "SecKeychainLockAll")
def _keychain_open(L):
    _status(L, OK)


@libc("SecKeychainGetStatus")
def _keychain_status(L):
    if L.arg(1):
        L.m.write(L.arg(1), (7).to_bytes(4, "little"))      # unlocked, readable, writable
    _status(L, OK)


@libc("SecCopyErrorMessageString")
def _message(L):
    from .foundation import new_string

    code = L.arg(0) & 0xFFFFFFFF
    code = code - (1 << 32) if code >> 31 else code
    L.ret(new_string(L.m.objc, MESSAGES.get(code, f"OSStatus {code}")))

"""What is left of Carbon's memory and file managers in programs of today: handles, FSRefs (a file named by
eighty bytes), aliases (kept as the path they led to), FindFolder, copying and moving."""

from __future__ import annotations

import os
import shutil
import struct
from typing import Dict, Optional

from .foundation import new_string, py_str
from .libsystem import guest_path_str, libc
from .objc import Runtime

NO_ERR, PARAM_ERR, NOT_FOUND, MEMORY, DUPLICATE, IO_ERR = 0, -50, -43, -108, -48, -36
REF_SIZE = 80
MARK = b"mtw!"


def _R(L) -> Runtime:
    return L.m.objc


def _err(L, code: int) -> None:
    L.ret(code & 0xFFFFFFFF)


# ======================================================================= handles: a pointer to a pointer

def _handles(L) -> Dict[int, int]:
    return L.m.objc.data_cells.setdefault("handles", {})


def new_handle(L, data: bytes) -> int:
    block = L.m.libc.malloc_(max(16, len(data)))
    if data:
        L.m.write(block, data)
    h = L.m.libc.malloc_(16)
    L.m.put_u64(h, block)
    _handles(L)[h] = len(data)
    return h


def handle_bytes(L, h: int) -> bytes:
    n = _handles(L).get(h, 0)
    return bytes(L.m.read(L.m.u64(h), n)) if n else b""


@libc("NewHandle", "NewHandleClear", "TempNewHandle")
def _new_handle(L):
    L.ret(new_handle(L, bytes(L.arg(0))))


@libc("NewEmptyHandle")
def _new_empty(L):
    L.ret(new_handle(L, b""))


@libc("DisposeHandle", "ReleaseResource")
def _dispose_handle(L):
    h = L.arg(0)
    if h in _handles(L):
        L.m.libc.free_(L.m.u64(h))
        L.m.libc.free_(h)
        del _handles(L)[h]
    L.ret(0)


@libc("GetHandleSize")
def _handle_size(L):
    L.ret(_handles(L).get(L.arg(0), 0))


def _resize(L, h: int, data: bytes) -> None:
    block = L.m.libc.malloc_(max(16, len(data)))
    if data:
        L.m.write(block, data)
    L.m.libc.free_(L.m.u64(h))
    L.m.put_u64(h, block)
    _handles(L)[h] = len(data)


@libc("SetHandleSize")
def _set_handle_size(L):
    h, n = L.arg(0), L.arg(1)
    if h in _handles(L):
        _resize(L, h, handle_bytes(L, h)[:n].ljust(n, b"\0"))
    L.ret(0)


@libc("HLock", "HUnlock", "HLockHi", "HSetState", "MoveHHi")
def _lock(L):
    L.ret(0)


@libc("HGetState", "MemError")
def _state(L):
    L.ret(0)


@libc("PtrToHand")
def _ptr_to_hand(L):
    L.m.put_u64(L.arg(1), new_handle(L, bytes(L.m.read(L.arg(0), L.arg(2))) if L.arg(2) else b""))
    _err(L, NO_ERR)


@libc("PtrAndHand")
def _ptr_and_hand(L):
    p, h, n = L.arg(0), L.arg(1), L.arg(2)
    _resize(L, h, handle_bytes(L, h) + (bytes(L.m.read(p, n)) if n else b""))
    _err(L, NO_ERR)


@libc("NewPtr", "NewPtrClear")
def _new_ptr(L):
    p = L.m.libc.malloc_(max(16, L.arg(0)))
    L.m.write(p, bytes(max(16, L.arg(0))))
    L.ret(p)


@libc("DisposePtr")
def _dispose_ptr(L):
    if L.arg(0):
        L.m.libc.free_(L.arg(0))
    L.ret(0)


# ======================================================================= FSRef

def make_ref(R: Runtime, path: str) -> bytes:
    """The eighty bytes that name a file: a number this run gave its path."""
    known = R.data_cells.setdefault("fs-refs", [])
    path = path.rstrip("/") or "/"
    if path not in known:
        known.append(path)
    return (MARK + struct.pack("<I", known.index(path))).ljust(REF_SIZE, b"\0")


def ref_path(R: Runtime, at: int) -> Optional[str]:
    if not at:
        return None
    raw, known = bytes(R.m.read(at, 8)), R.data_cells.get("fs-refs", [])
    n = struct.unpack("<I", raw[4:])[0]
    return known[n] if raw[:4] == MARK and n < len(known) else None


def _host(R: Runtime, path: str) -> str:
    return R.m.map_path(path)


@libc("FSPathMakeRef", "FSPathMakeRefWithOptions")
def _path_ref(L):
    # (path, ref, *isDirectory) or (path, options, ref, *isDirectory)
    R, path = _R(L), L.path(0)
    guest = L.m.cstr(L.arg(0)).decode("utf-8", "replace")
    ref, is_dir = (L.arg(2), L.arg(3)) if L.stub_kind.endswith("Options") else (L.arg(1), L.arg(2))
    if not os.path.lexists(path):
        return _err(L, NOT_FOUND)
    if ref:
        L.m.write(ref, make_ref(R, guest))
    if is_dir:
        L.m.write(is_dir, bytes([int(os.path.isdir(path))]))
    _err(L, NO_ERR)


@libc("FSRefMakePath")
def _ref_to_path(L):
    path = ref_path(_R(L), L.arg(0))
    if path is None:
        return _err(L, PARAM_ERR)
    raw = path.encode() + b"\0"
    if len(raw) > (L.arg(2) & 0xFFFFFFFF):
        return _err(L, -2110)                             # pathTooLongErr
    L.m.write(L.arg(1), raw)
    _err(L, NO_ERR)


@libc("CFURLGetFSRef")
def _url_ref(L):
    from .foundation_extras import url_path

    path = url_path(_R(L), L.arg(0)) if L.arg(0) else ""
    ok = bool(path) and os.path.lexists(_host(_R(L), path))
    if ok:
        L.m.write(L.arg(1), make_ref(_R(L), path))
    L.ret(int(ok))


@libc("CFURLCreateFromFSRef")
def _ref_url(L):
    from .foundation_extras import file_url, new_url

    R, path = _R(L), ref_path(_R(L), L.arg(1))
    L.ret(new_url(R, file_url(path, os.path.isdir(_host(R, path)))) if path else 0)


@libc("FSCompareFSRefs")
def _compare(L):
    a, b = ref_path(_R(L), L.arg(0)), ref_path(_R(L), L.arg(1))
    _err(L, NO_ERR if a and a == b else -1420)            # diffVolErr's neighbour: errFSRefsDifferent


_FOLDERS = {"desk": "Desktop", "docs": "Documents", "down": "Downloads", "pref": "Library/Preferences", "asup":
            "Library/Application Support", "cach": "Library/Caches", "trsh": ".Trash", "sdat": "Shared", "pdoc": "Movies",
            "\u00b5doc": "Music", "mdoc": "Movies", "cusr": "", "font": "Library/Fonts", "dlib": "Library", "apps": "/Applications",
            "macs": "/System", "temp": "Library/Caches/TemporaryItems", "strt": "Library/StartupItems", "scr\u0192": "Library/Scripts",
            "ulib": "Library", "srvr": "Library/Servers", "site": "Sites", "prfb": "Library/Preferences/ByHost",
            "logs": "Library/Logs", "amnu": "Library/Apple Menu Items", "utl\u0192": "/Applications/Utilities"}


@libc("FSFindFolder")
def _find_folder(L):
    # (volume or domain, type, create, ref)
    R = _R(L)
    kind = (L.arg(1) & 0xFFFFFFFF).to_bytes(4, "big").decode("mac_roman")
    if kind not in _FOLDERS:
        return _err(L, NOT_FOUND)
    path = _FOLDERS[kind]
    if not path.startswith("/"):
        path = f"{L.m.env.get('HOME', '/Users/user')}/{path}".rstrip("/")
    host = _host(R, path)
    if not os.path.isdir(host):
        if not L.arg(2) & 0xFF or path.startswith("/Applications"):
            return _err(L, NOT_FOUND)
        os.makedirs(host, exist_ok=True)
    L.m.write(L.arg(3), make_ref(R, path))
    _err(L, NO_ERR)


EPOCH = 2082844800                                        # seconds from 1904 to 1970


def _utc(t: float) -> bytes:
    """A UTCDateTime: seconds since 1904 as 16 + 32 bits, and 65536ths."""
    n = int(t) + EPOCH
    return struct.pack("<HIH", n >> 32 & 0xFFFF, n & 0xFFFFFFFF, 0)


@libc("FSGetCatalogInfo")
def _catalog(L):
    from .modes import seen

    # (ref, whichInfo, catalogInfo, HFSUniStr255 *name, FSSpec *, FSRef *parent)
    R, path = _R(L), ref_path(_R(L), L.arg(0))
    if path is None:
        return _err(L, PARAM_ERR)
    try:
        st = os.lstat(_host(R, path))
    except OSError:
        return _err(L, NOT_FOUND)
    is_dir, info = os.path.isdir(_host(R, path)), L.arg(2)
    if info:
        out = bytearray(144)
        struct.pack_into("<H", out, 0, 0x0010 if is_dir else 0)                        # nodeFlags
        mode, user, group = seen(st, _host(R, path))
        for at, t in ((18, st.st_ctime), (26, st.st_mtime), (34, st.st_ctime), (42, st.st_atime), (50, st.st_mtime)):
            out[at:at + 8] = _utc(t)
        struct.pack_into("<I", out, 12, st.st_ino & 0xFFFFFFFF)
        struct.pack_into("<IIHH", out, 58, user, group, mode, 0)
        if not is_dir:
            struct.pack_into("<QQ", out, 106, st.st_size, (st.st_size + 4095) // 4096 * 4096)
        L.m.write(info, bytes(out))
    if L.arg(3):
        name = os.path.basename(path).encode("utf-16-le")[:510]
        L.m.write(L.arg(3), struct.pack("<H", len(name) // 2) + name)
    if L.arg(5):
        L.m.write(L.arg(5), make_ref(R, os.path.dirname(path)))
    _err(L, NO_ERR)


@libc("FSSetCatalogInfo", "FSCatalogSearch")
def _set_catalog(L):
    _err(L, NO_ERR)


@libc("FSCreateStringFromHFSUniStr")
def _uni_string(L):
    n = struct.unpack("<H", L.m.read(L.arg(1), 2))[0]
    L.ret(new_string(_R(L), bytes(L.m.read(L.arg(1) + 2, 2 * n)).decode("utf-16-le", "replace") if n else ""))


@libc("FSCopyObjectSync", "FSMoveObjectSync")
def _copy_object(L):
    # (source, destination directory, new name or NULL, target, options)
    R, source, folder = _R(L), ref_path(_R(L), L.arg(0)), ref_path(_R(L), L.arg(1))
    if not source or not folder:
        return _err(L, PARAM_ERR)
    name = py_str(R, L.arg(2)) if L.arg(2) else os.path.basename(source)
    target = f"{folder.rstrip('/')}/{name}"
    here, there = _host(R, source), _host(R, target)
    try:
        if os.path.lexists(there):
            if not L.arg(4) & 1:                          # kFSFileOperationOverwrite
                return _err(L, DUPLICATE)
            shutil.rmtree(there) if os.path.isdir(there) and not os.path.islink(there) else os.remove(there)
        if L.stub_kind == "FSMoveObjectSync":
            shutil.move(here, there)
        elif os.path.isdir(here):
            shutil.copytree(here, there, symlinks=True)
        else:
            shutil.copy2(here, there)
    except OSError:
        return _err(L, IO_ERR)
    if L.arg(3):
        L.m.write(L.arg(3), make_ref(R, target))
    _err(L, NO_ERR)


@libc("FSDeleteObject", "FSMoveObjectToTrashSync")
def _delete(L):
    path = ref_path(_R(L), L.arg(0))
    if not path:
        return _err(L, PARAM_ERR)
    if L.stub_kind == "FSDeleteObject":
        host = _host(_R(L), path)
        try:
            os.rmdir(host) if os.path.isdir(host) else os.remove(host)
        except OSError:
            return _err(L, IO_ERR)
        return _err(L, NO_ERR)
    from .foundation_extras import file_url, new_url

    R = _R(L)
    manager = R.send(R.host("NSFileManager").addr, "defaultManager")
    ok = R.send(manager, "trashItemAtURL:resultingItemURL:error:", new_url(R, file_url(path)), 0, 0) & 0xFF
    _err(L, NO_ERR if ok else IO_ERR)


# ======================================================================= aliases

@libc("FSIsAliasFile")
def _is_alias(L):
    path = ref_path(_R(L), L.arg(0))
    if path is None:
        return _err(L, PARAM_ERR)
    host = _host(_R(L), path)
    for at, v in ((L.arg(1), os.path.islink(host)), (L.arg(2), os.path.isdir(host))):
        if at:
            L.m.write(at, bytes([int(v)]))
    _err(L, NO_ERR)


@libc("FSResolveAliasFile", "FSResolveAliasFileWithMountFlags")
def _resolve_file(L):
    R, path = _R(L), ref_path(_R(L), L.arg(0))
    if path is None:
        return _err(L, PARAM_ERR)
    host = _host(R, path)
    link = os.path.islink(host)
    if link:
        path = guest_path_str(os.path.realpath(host))
        L.m.write(L.arg(0), make_ref(R, path))
    if not os.path.lexists(_host(R, path)):
        return _err(L, NOT_FOUND)
    for at, v in ((L.arg(2), os.path.isdir(host)), (L.arg(3), link)):
        if at:
            L.m.write(at, bytes([int(v)]))
    _err(L, NO_ERR)


@libc("FSNewAlias", "FSNewAliasMinimal")
def _new_alias(L):
    # (from, target, *alias) or (target, *alias)
    ref, out = (L.arg(0), L.arg(1)) if L.stub_kind.endswith("Minimal") else (L.arg(1), L.arg(2))
    path = ref_path(_R(L), ref)
    if path is None:
        return _err(L, PARAM_ERR)
    L.m.put_u64(out, new_handle(L, alias_record(path)))
    _err(L, NO_ERR)


def alias_record(path: str) -> bytes:
    raw = path.encode()
    return struct.pack(">IH", 0, len(raw) + 10) + MARK + raw


def alias_target(raw: bytes) -> Optional[str]:
    """Where an alias leads: one of ours, or a real one of the Mac's, which keeps its path as a field."""
    if raw[6:10] == MARK:
        return raw[10:].decode("utf-8", "replace")
    at = 150
    while at + 4 <= len(raw):
        tag, n = struct.unpack(">hH", raw[at:at + 4])
        if tag == -1:
            break
        if tag == 18:                                     # the POSIX path, from the volume's root
            return "/" + raw[at + 4:at + 4 + n].decode("utf-8", "replace").lstrip("/")
        at += 4 + n + (n & 1)
    return None


@libc("FSResolveAlias", "FSResolveAliasWithMountFlags")
def _resolve_alias(L):
    # (from, alias, target, *wasChanged[, flags])
    R = _R(L)
    path = alias_target(handle_bytes(L, L.arg(1)))
    if not path or not os.path.lexists(_host(R, path)):
        return _err(L, NOT_FOUND)
    L.m.write(L.arg(2), make_ref(R, path))
    if L.arg(3):
        L.m.write(L.arg(3), b"\0")
    _err(L, NO_ERR)


@libc("FSCopyAliasInfo")
def _alias_info(L):
    # (alias, *targetName, *volumeName, *path, *which, *info)
    R, path = _R(L), alias_target(handle_bytes(L, L.arg(0)))
    if path is None:
        return _err(L, PARAM_ERR)
    if L.arg(1):
        name = os.path.basename(path).encode("utf-16-le")[:510]
        L.m.write(L.arg(1), struct.pack("<H", len(name) // 2) + name)
    if L.arg(2):
        L.m.write(L.arg(2), struct.pack("<H", 0))
    if L.arg(3):
        L.m.put_u64(L.arg(3), new_string(R, path))
    if L.arg(4):
        L.m.write(L.arg(4), struct.pack("<I", 0x11))
    _err(L, NO_ERR)


@libc("FSUpdateAlias")
def _update_alias(L):
    if L.arg(3):
        L.m.write(L.arg(3), b"\0")
    _err(L, NO_ERR)


@libc("CFURLCreateBookmarkDataFromAliasRecord")
def _bookmark_from_alias(L):
    from .foundation_extras import data_bytes, file_url, new_url

    R = _R(L)
    path = alias_target(data_bytes(R, L.arg(1))) if L.arg(1) else None
    url = new_url(R, file_url(path)) if path else 0
    L.ret(R.send(url, "bookmarkDataWithOptions:includingResourceValuesForKeys:relativeToURL:error:", 0, 0, 0, 0) if url else 0)


@libc("Microseconds")
def _microseconds(L):
    import time

    L.m.write(L.arg(0), struct.pack("<Q", time.monotonic_ns() // 1000))
    L.ret(0)

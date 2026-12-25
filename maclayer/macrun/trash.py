"""The Trash. On Windows it is the Recycle Bin; elsewhere ~/.Trash, as on a Mac. A program that moves a file to
the Trash never deletes it for good: where that cannot be done, it is told so and the file stays."""

from __future__ import annotations

import os
import shutil
from typing import Optional

from .foundation import py_str, set_error
from .objc import KNOWN_STRING_CONSTANTS, Runtime, call_block, method

KNOWN_STRING_CONSTANTS.update({"_NSWorkspaceRecycleOperation": "recycle", "_NSWorkspaceMoveOperation": "move",
                               "_NSWorkspaceCopyOperation": "copy", "_NSWorkspaceLinkOperation": "link",
                               "_NSWorkspaceDestroyOperation": "destroy", "_NSWorkspaceDuplicateOperation": "duplicate"})


def _recycle(path: str) -> None:
    """Windows' own: the user can get the file back from the Recycle Bin."""
    import ctypes
    from ctypes import wintypes

    class Operation(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", ctypes.c_void_p), ("pTo", ctypes.c_void_p),
                    ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR)]
    names = ctypes.create_unicode_buffer(os.path.abspath(path) + "\0")     # (a list: it ends with two)
    allow_undo, no_confirmation, silent, no_errors, warn_if_gone = 0x40, 0x10, 0x4, 0x400, 0x4000
    op = Operation(None, 3, ctypes.cast(names, ctypes.c_void_p), None,
                   allow_undo | no_confirmation | silent | no_errors | warn_if_gone, False, None, None)
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))        # type: ignore[attr-defined]
    if code or op.fAnyOperationsAborted or os.path.lexists(path):
        raise OSError(f"{path} could not be moved to the Recycle Bin ({code:#x})")


def free_name(folder: str, name: str) -> str:
    """`name`, or "name 2", "name 3"... where that is taken."""
    base, extension = os.path.splitext(name)
    path, n = os.path.join(folder, name), 2
    while os.path.lexists(path):
        path, n = os.path.join(folder, f"{base} {n}{extension}"), n + 1
    return path


def to_trash(R: Runtime, host: str) -> Optional[str]:
    """Move a file of the host's to the Trash; where it is now, if that is known."""
    if not os.path.lexists(host):
        raise FileNotFoundError(f"{host} does not exist")
    if os.name == "nt":
        _recycle(host)
        return None
    trash = R.m.map_path(R.m.env.get("HOME", "/Users/user").rstrip("/") + "/.Trash")
    os.makedirs(trash, exist_ok=True)
    target = free_name(trash, os.path.basename(host.rstrip("/")))
    shutil.move(host, target)
    return target


def _path(R: Runtime, value: int) -> str:
    from .foundation_extras import url_path

    return url_path(R, value) if R.is_kind(value, "NSURL") else py_str(R, value)


def _url(R: Runtime, host: str) -> int:
    from .foundation_extras import file_url, new_url
    from .libsystem import guest_path_str

    return new_url(R, file_url(guest_path_str(host)))


@method("NSFileManager", "trashItemAtURL:resultingItemURL:error:")
def _trash_item(R, obj, sel):
    where, error = R.x(3), R.x(4)
    try:
        now = to_trash(R, R.m.map_path(_path(R, R.x(2))))
    except OSError as e:
        set_error(R, error, "NSCocoaErrorDomain", 4 if isinstance(e, FileNotFoundError) else 3328, str(e))
        return R.ret(0)
    if where:
        R.m.put_u64(where, _url(R, now) if now else 0)
    R.ret(1)


@method("NSWorkspace", "recycleURLs:completionHandler:")
def _recycle_urls(R, obj, sel):
    from .foundation_collections import _items, new_dictionary

    done, block, cell, failed = [], R.x(3), R.m.alloc_data(8), 0
    for url in _items(R, R.x(2)):
        try:
            now = to_trash(R, R.m.map_path(_path(R, url)))
            done.append((url, _url(R, now) if now else url))
        except OSError as e:
            set_error(R, cell, "NSCocoaErrorDomain", 4 if isinstance(e, FileNotFoundError) else 3328, str(e))
            failed = R.m.u64(cell)
    if block:
        call_block(R, block, new_dictionary(R, done), failed)


@method("NSWorkspace", "performFileOperation:source:destination:files:tag:")
def _operation(R, obj, sel):
    from .foundation_collections import _items

    what, source, target = (py_str(R, R.x(i)) if R.x(i) else "" for i in (2, 3, 4))
    names, tag = [py_str(R, n) for n in _items(R, R.x(5))] if R.x(5) else [], R.x(6)
    ok = bool(names)
    for name in names:
        host = R.m.map_path(f"{source.rstrip('/')}/{name}" if source else name)
        there = os.path.join(R.m.map_path(target), os.path.basename(host)) if target else ""
        try:
            if what == "recycle":
                to_trash(R, host)
            elif what == "destroy":
                shutil.rmtree(host) if os.path.isdir(host) and not os.path.islink(host) else os.remove(host)
            elif what in ("copy", "duplicate", "move", "link"):
                there = free_name(os.path.dirname(host), os.path.basename(host)) if what == "duplicate" else there
                if not there or os.path.lexists(there):
                    raise FileExistsError(there)
                if what == "move":
                    shutil.move(host, there)
                elif what == "link":
                    os.symlink(host, there)
                else:
                    shutil.copytree(host, there, symlinks=True) if os.path.isdir(host) else shutil.copy2(host, there)
            else:
                ok = False
        except OSError:
            ok = False
    if tag:
        R.m.write(tag, (0 if ok else 0xFFFFFFFF).to_bytes(4, "little"))
    R.ret(int(ok))


# ======================================================================= volumes

def volumes() -> list:
    """Where the volumes of this computer are, as Mac paths: the root, and on Windows each drive."""
    drives = []
    if os.name == "nt":
        import ctypes

        there = ctypes.windll.kernel32.GetLogicalDrives()          # type: ignore[attr-defined]
        drives = [f"/{chr(97 + i)}" for i in range(26) if there >> i & 1]
    return ["/"] + drives


def _removable(path: str) -> bool:
    if os.name != "nt" or len(path) < 2:
        return False
    import ctypes

    return ctypes.windll.kernel32.GetDriveTypeW(f"{path[1].upper()}:\\") in (2, 5)     # type: ignore[attr-defined]


@method("NSWorkspace", "mountedLocalVolumePaths", "mountedRemovableMedia", "mountNewRemovableMedia")
def _volumes(R, obj, sel):
    from .foundation import new_array, new_string

    paths = [] if sel.startswith("mountNew") else [p for p in volumes() if sel == "mountedLocalVolumePaths" or _removable(p)]
    R.ret(new_array(R, [new_string(R, p) for p in paths]))


@method("NSWorkspace", "getFileSystemInfoForPath:isRemovable:isWritable:isUnmountable:description:type:")
def _file_system(R, obj, sel):
    from .foundation import new_string

    path = py_str(R, R.x(2)) if R.x(2) else ""
    host = R.m.map_path(path)
    removable, there = _removable(path), os.path.isdir(host)
    for at, on in ((R.x(3), removable), (R.x(4), os.access(host, os.W_OK)), (R.x(5), removable)):
        if at:
            R.m.write(at, bytes([int(on)]))
    description, kind = R.x(6), R.x(7)
    for at, text in ((description, "local"), (kind, "apfs")):
        if at:
            R.m.put_u64(at, new_string(R, text))
    R.ret(int(there))

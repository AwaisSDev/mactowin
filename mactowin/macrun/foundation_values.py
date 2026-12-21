"""Foundation's value-like classes and the methods Swift's Foundation overlay builds its value types from:
URL resource values and bookmarks, directory enumerators, NSAffineTransform, NSPersonNameComponents, the
NSCoder base class, index set ranges, and the parts of URL components, requests and scanners it needs."""

from __future__ import annotations

import math
import os
import re
import shutil
import stat
import struct
from typing import Iterator, Optional

from . import foundation_decimal
from .foundation import from_python, new_array, new_number, new_string, py_str, to_python
from .foundation_collections import (NOT_FOUND, _cls_new, _indexes, _iset, _new, _raise, _ranges, _stop_cell, _stopped,
                                     new_dictionary, new_index_set)
from .foundation_extras import (_guest, _mstate, _set_error, _store, data_bytes, file_url, new_data, new_url, url_path,
                                url_text)
from .foundation_misc import _FLOAT_RE, _sc, _skip
from .foundation_net import _req
from .foundation_objects import _BOOKMARK, _comps, _progress
from .foundation_time import date_value, new_date
from .objc import Runtime, call_block, host_class, method

for _n in ("NSAffineTransform", "NSPersonNameComponents", "NSFileSecurity"):
    host_class(_n, "NSObject")

MASK = 0xFFFFFFFFFFFFFFFF


def _text(R: Runtime, obj: int) -> str:
    return py_str(R, obj) if obj else ""


def _keys(R: Runtime, array: int) -> list:
    return [py_str(R, k) for k in R.state.get(array, [])] if array else []


def _ret_range(R: Runtime, location: int, length: int) -> None:
    R.ret(location)
    R.m.set_x(1, length)


# ======================================================================= URL resource values

_PACKAGES = (".app", ".bundle", ".framework", ".plugin", ".kext", ".xpc", ".appex", ".prefpane", ".qlgenerator", ".rtfd")
_VOLUME_YES = {"SupportsPersistentIDs", "SupportsSymbolicLinks", "SupportsHardLinks", "SupportsSparseFiles",
               "SupportsCasePreservedNames", "SupportsVolumeSizes", "SupportsRenaming", "SupportsAdvisoryFileLocking",
               "IsBrowsable", "IsInternal", "IsLocal", "IsRootFileSystem", "SupportsJournaling", "IsJournaling"}
_VOLUME_NO = {"SupportsZeroRuns", "SupportsCaseSensitiveNames", "SupportsRootDirectoryDates", "SupportsExtendedSecurity",
              "SupportsCompression", "SupportsFileCloning", "SupportsSwapRenaming", "SupportsExclusiveRenaming",
              "SupportsImmutableFiles", "SupportsAccessPermissions", "IsAutomounted", "IsEjectable", "IsRemovable",
              "IsReadOnly", "IsEncrypted"}
_NO = {"IsUserImmutable", "IsSystemImmutable", "IsUbiquitousItem", "IsMountTrigger", "IsAliasFile",
       "HasHiddenExtension", "ApplicationIsScriptable", "IsExcludedFromBackup"}


def _set_values(R: Runtime) -> dict:
    """Values a program set that the host's file system has no place for: (host path, key) -> object."""
    return R.data_cells.setdefault("url_resource_values", {})


def is_package(host: str) -> bool:
    return os.path.isdir(host) and host.rstrip("/\\").lower().endswith(_PACKAGES)


def _birth_time(st: os.stat_result) -> float:
    return getattr(st, "st_birthtime", None) or (st.st_ctime if os.name == "nt" else min(st.st_ctime, st.st_mtime))


def resource_value(R: Runtime, url: int, key: str) -> int:
    """The value of an NSURL...Key for a file that exists; 0 when the file has none (or the key is unknown)."""
    host = R.m.map_path(url_path(R, url))
    kept = _set_values(R).get((os.path.normcase(host), key))
    if kept is not None:
        return kept
    st = os.lstat(host)
    is_link = stat.S_ISLNK(st.st_mode)
    is_dir = stat.S_ISDIR(st.st_mode)
    name = os.path.basename(host.rstrip("/\\"))
    short = key[len("NSURL"):-len("Key")] if key.startswith("NSURL") and key.endswith("Key") else key

    def flag(v) -> int:
        return new_number(R, 1 if v else 0, "c")

    if short in _NO:
        return flag(False)
    if short == "IsVolume":                          # the root, and a drive's on Windows
        return flag(not url_path(R, url).strip("/") or os.name == "nt" and len(os.path.abspath(host)) <= 3)
    if short.startswith("Volume"):
        return _volume_value(R, host, short[len("Volume"):], flag)
    if short in ("Name", "LocalizedName"):
        return new_string(R, name or "/")
    if short == "IsDirectory":
        return flag(is_dir)
    if short == "IsRegularFile":
        return flag(stat.S_ISREG(st.st_mode))
    if short == "IsSymbolicLink":
        return flag(is_link)
    if short == "IsPackage":
        return flag(is_package(host))
    if short == "IsApplication":
        return flag(is_dir and name.lower().endswith(".app"))
    if short == "IsHidden":
        return flag(name.startswith(".") or getattr(st, "st_file_attributes", 0) & 2)
    if short in ("IsReadable", "IsWritable", "IsExecutable"):
        return flag(os.access(host, {"R": os.R_OK, "W": os.W_OK, "E": os.X_OK}[short[2]]))
    if short in ("ContentModificationDate", "ContentAccessDate", "CreationDate", "AttributeModificationDate",
                 "AddedToDirectoryDate"):
        return new_date(R, {"ContentM": st.st_mtime, "ContentA": st.st_atime, "Attribut": st.st_ctime}.get(
            short[:8], _birth_time(st)))
    if short == "LinkCount":
        return new_number(R, st.st_nlink)
    if short in ("FileSize", "TotalFileSize"):
        return 0 if is_dir else new_number(R, st.st_size)
    if short in ("FileAllocatedSize", "TotalFileAllocatedSize"):
        blocks = getattr(st, "st_blocks", None)
        return 0 if is_dir else new_number(R, blocks * 512 if blocks is not None else (st.st_size + 4095) // 4096 * 4096)
    if short == "PreferredIOBlockSize":
        return new_number(R, getattr(st, "st_blksize", 0) or 4096)
    if short == "ParentDirectoryURL":
        path = url_path(R, url).rstrip("/")
        return new_url(R, file_url(path.rsplit("/", 1)[0] or "/", True)) if path else 0
    if short in ("Path", "CanonicalPath"):
        return new_string(R, _guest(os.path.realpath(host)) if short[0] == "C" else url_path(R, url).rstrip("/") or "/")
    if short == "FileResourceType":
        return new_string(R, "NSURLFileResourceType" + (
            "Directory" if is_dir else "SymbolicLink" if is_link else "Regular" if stat.S_ISREG(st.st_mode) else
            "NamedPipe" if stat.S_ISFIFO(st.st_mode) else "Socket" if stat.S_ISSOCK(st.st_mode) else
            "CharacterSpecial" if stat.S_ISCHR(st.st_mode) else "BlockSpecial" if stat.S_ISBLK(st.st_mode) else "Unknown"))
    if short in ("FileResourceIdentifier", "GenerationIdentifier"):
        which = (st.st_dev, st.st_ino) if short[0] == "F" else (st.st_mtime_ns, st.st_size)
        return new_data(R, struct.pack("<QQ", which[0] & MASK, which[1] & MASK))
    if short == "TypeIdentifier":
        workspace = R.send(R.host("NSWorkspace").addr, "sharedWorkspace")
        return R.send(workspace, "typeOfFile:error:", new_string(R, _guest(host)), 0)
    if short == "LocalizedTypeDescription":
        ext = os.path.splitext(name)[1][1:]
        return new_string(R, "Folder" if is_dir and not is_package(host) else f"{ext.upper()} file" if ext else "Document")
    if short == "LabelNumber":
        return new_number(R, 0)
    return 0


def _volume_value(R: Runtime, host: str, short: str, flag) -> int:
    if short in _VOLUME_YES or short in _VOLUME_NO:
        return flag(short in _VOLUME_YES)
    root = os.path.splitdrive(os.path.abspath(host))[0] + os.sep
    if short in ("AvailableCapacity", "AvailableCapacityForImportantUsage", "AvailableCapacityForOpportunisticUsage"):
        return new_number(R, shutil.disk_usage(root).free)
    if short == "TotalCapacity":
        return new_number(R, shutil.disk_usage(root).total)
    if short in ("Name", "LocalizedName"):
        return new_string(R, root.rstrip("\\") if os.name == "nt" else "Macintosh HD")
    if short == "LocalizedFormatDescription":
        return new_string(R, "NTFS" if os.name == "nt" else "APFS")
    if short == "Identifier":
        return new_data(R, struct.pack("<Q", os.stat(root).st_dev & MASK))
    if short == "":
        return new_url(R, file_url(_guest(root), True))
    if short == "MaximumFileSize":
        return new_number(R, (1 << 63) - 1)
    return 0


def _values(R: Runtime, url: int, keys, err: int) -> Optional[dict]:
    """The values that exist for these keys (key -> object), or None with an error when the file is missing."""
    out = {}
    temporary = R.state.get(("url-temporary", url), {})
    if url_text(R, url).startswith("file:"):
        try:
            os.lstat(R.m.map_path(url_path(R, url)))
        except OSError as e:
            if not all(k in temporary for k in keys):
                _set_error(R, err, f"The file “{os.path.basename(url_path(R, url).rstrip('/'))}” couldn’t be opened "
                                   "because there is no such file.", 260 if isinstance(e, FileNotFoundError) else 257)
                return None
        for k in keys:
            v = temporary.get(k)
            if v is None:
                try:
                    v = resource_value(R, url, k)
                except OSError:
                    v = 0
            if v:
                out[k] = v
    else:
        out = {k: temporary[k] for k in keys if k in temporary}
    return out


def _value_dictionary(R: Runtime, values: dict) -> int:
    return new_dictionary(R, [(new_string(R, k), v) for k, v in values.items()])


@method("NSURL", "getResourceValue:forKey:error:", "getPromisedItemResourceValue:forKey:error:")
def _url_get(R, obj, sel):
    key = _text(R, R.x(3))
    got = _values(R, obj, [key], R.x(4))
    if R.x(2):
        R.m.put_u64(R.x(2), (got or {}).get(key, 0))
    R.ret(1 if got is not None else 0)


@_new("NSURL", "resourceValuesForKeys:error:", "promisedItemResourceValuesForKeys:error:")
def _url_values(R, obj, sel):
    got = _values(R, obj, _keys(R, R.x(2)), R.x(3))
    R.ret(_value_dictionary(R, got) if got is not None else 0)


@_new("NSURL", "removeCachedResourceValueForKey:", "removeAllCachedResourceValues")
def _url_forget(R, obj, sel):
    kept = R.state.get(("url-temporary", obj))
    if kept is None:                                 # (nothing else is cached: values are read each time)
        return
    if sel.endswith(":"):
        kept.pop(_text(R, R.x(2)), None)
    else:
        kept.clear()


@_new("NSURL", "setTemporaryResourceValue:forKey:")
def _url_set_temporary(R, obj, sel):
    R.state.setdefault(("url-temporary", obj), {})[_text(R, R.x(3))] = R.x(2)


def set_resource_value(R: Runtime, url: int, key: str, value: int) -> None:
    """Raises OSError when the file system refuses."""
    host = R.m.map_path(url_path(R, url))
    st = os.stat(host)
    if key == "NSURLNameKey":
        new = os.path.join(os.path.dirname(host.rstrip("/\\")), _text(R, value))
        if os.path.exists(new) and os.path.normcase(new) != os.path.normcase(host):
            raise FileExistsError(17, "File exists", new)
        os.rename(host, new)
        # (as on macOS, this NSURL now names the file's new place)
        path = url_path(R, url).rstrip("/").rsplit("/", 1)[0] + "/" + _text(R, value)
        R.state[url] = ("url", file_url(path, os.path.isdir(new)))
    elif key == "NSURLContentModificationDateKey":
        os.utime(host, (st.st_atime, date_value(R, value)))
    elif key == "NSURLContentAccessDateKey":
        os.utime(host, (date_value(R, value), st.st_mtime))
    elif value:
        _set_values(R)[(os.path.normcase(host), key)] = value
    else:
        _set_values(R).pop((os.path.normcase(host), key), None)


@method("NSURL", "setResourceValue:forKey:error:", "setResourceValues:error:")
def _url_set(R, obj, sel):
    if "forKey" in sel:
        pairs, err = [(_text(R, R.x(3)), R.x(2))], R.x(4)
    else:
        pairs, err = [(py_str(R, k), v) for k, v in R.state.get(R.x(2), {}).values()], R.x(3)
    null = R.send(R.host("NSNull").addr, "null")
    try:
        for key, value in pairs:
            set_resource_value(R, obj, key, 0 if value == null else value)
    except OSError as e:
        _set_error(R, err, str(e), 4 if isinstance(e, FileNotFoundError) else 516 if isinstance(e, FileExistsError) else 513)
        return R.ret(0)
    R.ret(1)


# ======================================================================= more NSURL

@_new("NSURL", "initFileURLWithFileSystemRepresentation:isDirectory:relativeToURL:")
def _url_init_rep(R, obj, sel):
    path = R.m.cstr(R.x(2)).decode("utf-8", "replace")
    if not path.startswith("/"):
        base = url_path(R, R.x(4)) if R.x(4) else _guest(os.getcwd())
        path = base.rstrip("/") + "/" + path
    R.state[obj] = ("url", file_url(path, bool(R.x(3) & 0xFF)))
    R.ret(obj)


@_new("NSURL", "initWithDataRepresentation:relativeToURL:", "initAbsoluteURLWithDataRepresentation:relativeToURL:")
def _url_init_data(R, obj, sel):
    text = data_bytes(R, R.x(2)).decode("utf-8", "replace") if R.x(2) else ""
    R.ret(R.send(obj, "initWithString:relativeToURL:", new_string(R, text), R.x(3)))


@_cls_new("NSURL", "URLWithDataRepresentation:relativeToURL:", "absoluteURLWithDataRepresentation:relativeToURL:")
def _url_from_data(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "initWithDataRepresentation:relativeToURL:", R.x(2), R.x(3)))


@_new("NSURL", "dataRepresentation")
def _url_data(R, obj, sel):
    R.ret(new_data(R, url_text(R, obj).encode()))


@_new("NSURL", "parameterString", "isFileReferenceURL")
def _url_none(R, obj, sel):
    R.ret(0)


def _resolve_bookmark(R: Runtime, data: bytes, stale: int, err: int) -> Optional[str]:
    if stale:
        R.m.write(stale, b"\0")
    if not data.startswith(_BOOKMARK):
        _set_error(R, err, "The file couldn’t be opened because it isn’t in the correct format.", 259)
        return None
    return data[len(_BOOKMARK):].decode("utf-8", "replace")


@_new("NSURL", "initByResolvingBookmarkData:options:relativeToURL:bookmarkDataIsStale:error:")
def _url_init_bookmark(R, obj, sel):
    text = _resolve_bookmark(R, data_bytes(R, R.x(2)) if R.x(2) else b"", R.x(5), R.x(6))
    if text is None:
        return R.ret(0)
    R.state[obj] = ("url", text)
    R.ret(obj)


@_cls_new("NSURL", "resourceValuesForKeys:fromBookmarkData:")
def _url_bookmark_values(R, cls, sel):
    text = _resolve_bookmark(R, data_bytes(R, R.x(3)) if R.x(3) else b"", 0, 0)
    got = _values(R, new_url(R, text), _keys(R, R.x(2)), 0) if text else None
    R.ret(_value_dictionary(R, got) if got is not None else 0)


@_cls_new("NSURL", "writeBookmarkData:toURL:options:error:")
def _url_write_bookmark(R, cls, sel):
    try:
        with open(R.m.map_path(url_path(R, R.x(3))), "wb") as f:
            f.write(data_bytes(R, R.x(2)))
    except OSError as e:
        _set_error(R, R.x(5), str(e), 512)
        return R.ret(0)
    R.ret(1)


def _alias_target(R: Runtime, url: int) -> Optional[bytes]:
    """The bookmark in an alias file (one written by writeBookmarkData:toURL:...)."""
    try:
        with open(R.m.map_path(url_path(R, url)), "rb") as f:
            data = f.read(1 << 16)
    except OSError:
        return None
    return data if data.startswith(_BOOKMARK) else None


@_cls_new("NSURL", "bookmarkDataWithContentsOfURL:error:")
def _url_read_bookmark(R, cls, sel):
    data = _alias_target(R, R.x(2))
    if data is None:
        _set_error(R, R.x(3), "The file couldn’t be opened because it isn’t in the correct format.", 259)
    R.ret(new_data(R, data) if data is not None else 0)


@_cls_new("NSURL", "URLByResolvingAliasFileAtURL:options:error:")
def _url_resolve_alias(R, cls, sel):
    url = R.x(2)
    host = R.m.map_path(url_path(R, url))
    if not os.path.lexists(host):
        _set_error(R, R.x(4), "The file doesn’t exist.", 260)
        return R.ret(0)
    data = _alias_target(R, url)
    if data is not None:
        return R.ret(new_url(R, data[len(_BOOKMARK):].decode("utf-8", "replace")))
    R.ret(new_url(R, file_url(_guest(os.path.realpath(host)), os.path.isdir(host))) if os.path.islink(host) else url)


# ======================================================================= NSDirectoryEnumerator

SKIP_SUBDIRECTORIES, SKIP_PACKAGES, SKIP_HIDDEN = 1, 2, 4


class DirectoryWalk:
    """The items under a directory, each folder before what is in it; folders are read when they are reached,
    so a program can leave one out with -skipDescendants."""

    def __init__(self, R: Runtime, guest: str, urls: bool, options: int = 0, handler: int = 0):
        self.R, self.guest, self.urls = R, guest.rstrip("/"), urls
        self.options, self.handler = options, handler
        self.level, self.skip, self.current = 0, False, ""
        self.stopped = False
        self.items = self._folder("", 1)

    def _folder(self, rel: str, level: int) -> Iterator[int]:
        R = self.R
        try:
            names = sorted(os.listdir(R.m.map_path(self.guest + "/" + rel)))
        except OSError as e:
            if self.handler:
                cell = R.m.alloc_data(8)
                _set_error(R, cell, str(e), 257 if isinstance(e, PermissionError) else 260)
                url = new_url(R, file_url(self.guest + "/" + rel, True))
                self.stopped = not call_block(R, self.handler, url, R.m.u64(cell)) & 0xFF
            return
        for name in names:
            if self.options & SKIP_HIDDEN and name.startswith("."):
                continue
            path = f"{rel}/{name}" if rel else name
            host = R.m.map_path(self.guest + "/" + path)
            is_dir = os.path.isdir(host)
            self.level, self.skip, self.current = level, False, path
            yield new_url(R, file_url(self.guest + "/" + path, is_dir)) if self.urls else new_string(R, path)
            if is_dir and not os.path.islink(host) and not self.skip and not self.options & SKIP_SUBDIRECTORIES and \
                    not (self.options & SKIP_PACKAGES and is_package(host)):
                yield from self._folder(path, level + 1)
                if self.stopped:
                    return


def _walk(R: Runtime, obj: int) -> Optional[DirectoryWalk]:
    st = R.state.get(obj)
    return st if isinstance(st, DirectoryWalk) else None


def _next(R: Runtime, obj: int) -> int:
    walk = _walk(R, obj)
    return next(walk.items, 0) if walk else 0


@method("NSFileManager", "enumeratorAtPath:")
def _fm_enum(R, obj, sel):
    path = _text(R, R.x(2))
    if not os.path.isdir(R.m.map_path(path)):
        return R.ret(0)
    e = R.alloc(R.host("NSDirectoryEnumerator"))
    R.state[e] = DirectoryWalk(R, path, False)
    R.ret(e)


@method("NSFileManager", "enumeratorAtURL:includingPropertiesForKeys:options:errorHandler:")
def _fm_enum_url(R, obj, sel):
    handler = R.x(5) and R.m.call(R.m.stub_for("__Block_copy"), R.x(5))
    e = R.alloc(R.host("NSDirectoryEnumerator"))
    R.state[e] = DirectoryWalk(R, url_path(R, R.x(2)), True, R.x(4), handler)
    R.ret(e)


@method("NSDirectoryEnumerator", "nextObject")
def _de_next(R, obj, sel):
    R.ret(_next(R, obj))


@method("NSDirectoryEnumerator", "allObjects")
def _de_all(R, obj, sel):
    walk = _walk(R, obj)
    R.ret(new_array(R, list(walk.items) if walk else []))


@method("NSDirectoryEnumerator", "countByEnumeratingWithState:objects:count:")
def _de_fast(R, obj, sel):                           # one at a time, for a loop that calls skipDescendants
    state, buf = R.x(2), R.x(3)
    item = _next(R, obj)
    if not item:
        return R.ret(0)
    R.m.put_u64(buf, item)
    mutations = R.data_cells.get("mutations") or R.data_cells.setdefault("mutations", R.m.alloc_data(8))
    for i, v in enumerate((R.m.u64(state) + 1, buf, mutations)):
        R.m.put_u64(state + 8 * i, v)
    R.ret(1)


@method("NSDirectoryEnumerator", "skipDescendants", "skipDescendents")
def _de_skip(R, obj, sel):
    if _walk(R, obj):
        _walk(R, obj).skip = True


@method("NSDirectoryEnumerator", "level")
def _de_level(R, obj, sel):
    R.ret(_walk(R, obj).level if _walk(R, obj) else 0)


@method("NSDirectoryEnumerator", "fileAttributes", "directoryAttributes")
def _de_attributes(R, obj, sel):
    walk = _walk(R, obj)
    if walk is None:
        return R.ret(0)
    path = walk.guest + ("/" + walk.current if sel[0] == "f" else "")
    manager = R.send(R.host("NSFileManager").addr, "defaultManager")
    R.ret(R.send(manager, "attributesOfItemAtPath:error:", new_string(R, path), 0))


@method("NSDirectoryEnumerator", "isEnumeratingDirectoryPostOrder")
def _de_post(R, obj, sel):
    R.ret(0)


# ======================================================================= NSIndexSet

@_new("NSIndexSet", "rangeCount")
def _iset_range_count(R, obj, sel):
    R.ret(len(_ranges(_indexes(R, obj))))


@_new("NSIndexSet", "rangeAtIndex:")
def _iset_range_at(R, obj, sel):
    ranges = _ranges(_indexes(R, obj))
    _ret_range(R, *(ranges[R.x(2)] if R.x(2) < len(ranges) else (NOT_FOUND, 0)))


@_new("NSIndexSet", "_indexOfRangeContainingIndex:")
def _iset_range_of(R, obj, sel):
    want = R.x(2)
    R.ret(next((i for i, (lo, n) in enumerate(_ranges(_indexes(R, obj))) if lo <= want < lo + n), NOT_FOUND))


@_new("NSIndexSet", "indexInRange:options:passingTest:", "indexesInRange:options:passingTest:",
      "indexWithOptions:passingTest:", "indexesWithOptions:passingTest:")
def _iset_passing(R, obj, sel):
    if "InRange" in sel:
        lo, n, options, block = R.x(2), R.x(3), R.x(4), R.x(5)
        idx = [i for i in _indexes(R, obj) if lo <= i < lo + n]
    else:
        options, block, idx = R.x(2), R.x(3), _indexes(R, obj)
    if options & 2:                                  # NSEnumerationReverse
        idx.reverse()
    one = sel.startswith("indexIn") or sel.startswith("indexWith")
    stop, hits = _stop_cell(R), []
    for i in idx:
        if call_block(R, block, i, stop) & 0xFF:
            hits.append(i)
            if one:
                break
        if _stopped(R, stop):
            break
    R.ret((hits[0] if hits else NOT_FOUND) if one else new_index_set(R, hits))


@_new("NSIndexSet", "hash")
def _iset_hash(R, obj, sel):
    R.ret(hash(frozenset(_iset(R, obj))) & NOT_FOUND)


# ======================================================================= NSURLComponents, NSURLRequest

def _component_ranges(c) -> dict:
    """Where each part stands in the URL's text (location, length); the text is ASCII."""
    out, at = {}, 0
    if c.scheme is not None:
        out["scheme"] = (0, len(c.scheme))
        at = len(c.scheme) + 1
    if c.host is not None or c.user is not None or c.port is not None:
        at += 2
        if c.user is not None:
            out["user"] = (at, len(c.user))
            at += len(c.user)
            if c.password is not None:
                out["password"] = (at + 1, len(c.password))
                at += 1 + len(c.password)
            at += 1
        out["host"] = (at, len(c.host or ""))
        at += len(c.host or "")
        if c.port is not None:
            out["port"] = (at + 1, len(str(c.port)))
            at += 1 + len(str(c.port))
    out["path"] = (at, len(c.path or ""))
    at += len(c.path or "")
    if c.query is not None:
        out["query"] = (at + 1, len(c.query))
        at += 1 + len(c.query)
    if c.fragment is not None:
        out["fragment"] = (at + 1, len(c.fragment))
    return out


@_new("NSURLComponents", *("rangeOf" + p for p in ("Scheme", "User", "Password", "Host", "Port", "Path", "Query", "Fragment")))
def _uc_range(R, obj, sel):
    _ret_range(R, *_component_ranges(_comps(R, obj)).get(sel[len("rangeOf"):].lower(), (NOT_FOUND, 0)))


@_new("NSURLRequest", "allowsExpensiveNetworkAccess", "allowsConstrainedNetworkAccess")
def _request_allows(R, obj, sel):
    R.ret(1)


@_new("NSMutableURLRequest", "setAllowsExpensiveNetworkAccess:", "setAllowsConstrainedNetworkAccess:")
def _request_set_allows(R, obj, sel):
    pass                                             # (the PC's network is neither)


@_new("NSMutableURLRequest", "setHTTPBodyStream:")
def _request_set_stream(R, obj, sel):
    """Reads the stream now: a request is sent from memory here."""
    stream = R.x(2)
    if not stream:
        _req(R, obj).body = None
        return
    R.send(stream, "open")
    size, chunks = 1 << 16, []
    buf = R.m.libc.malloc_(size)
    while True:
        n = R.send(stream, "read:maxLength:", buf, size)
        if n == 0 or n >> 63:
            break
        chunks.append(R.m.read(buf, n))
    R.send(stream, "close")
    R.m.libc.free_(buf)
    _req(R, obj).body = b"".join(chunks)


@_new("NSURLRequest", "isEqual:")
def _request_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSURLRequest") and vars(_req(R, obj)) == vars(_req(R, other)) else 0)


@_new("NSURLRequest", "hash")
def _request_hash(R, obj, sel):
    R.ret(hash(_req(R, obj).url) & NOT_FOUND)


# ======================================================================= NSCoder

@_new("NSCoder", "allowsKeyedCoding", "requiresSecureCoding", "error", "systemVersion", "allowedClasses")
def _coder_no(R, obj, sel):
    R.ret(0)


@_new("NSCoder", "decodingFailurePolicy")
def _coder_policy(R, obj, sel):
    R.ret(0)                                         # NSDecodingFailurePolicyRaiseException


def _abstract(R, obj, sel):
    name = R.class_of(obj).name
    return _raise(R, "NSInvalidArgumentException",
                  f"-[{name} {sel}]: method only defined for abstract class.  Define -[{name} {sel}]!")


for _sel in ("encodeValueOfObjCType:at:", "decodeValueOfObjCType:at:", "decodeValueOfObjCType:at:size:",
             "encodeDataObject:", "decodeDataObject", "encodeObject:forKey:", "encodeConditionalObject:forKey:",
             "encodeBool:forKey:", "encodeInt:forKey:", "encodeInt32:forKey:", "encodeInt64:forKey:",
             "encodeInteger:forKey:", "encodeFloat:forKey:", "encodeDouble:forKey:", "encodeBytes:length:forKey:",
             "containsValueForKey:", "decodeObjectForKey:", "decodeBoolForKey:", "decodeIntForKey:",
             "decodeInt32ForKey:", "decodeInt64ForKey:", "decodeIntegerForKey:", "decodeFloatForKey:",
             "decodeDoubleForKey:", "decodeBytesForKey:returnedLength:", "versionForClassName:"):
    _new("NSCoder", _sel)(_abstract)


def _with_cell(R: Runtime, coder: int, sel: str, value: int = 0) -> int:
    """encode/decodeValueOfObjCType: with an object ("@")."""
    kind, cell = R.m.alloc_data(2), R.m.alloc_data(8)
    R.m.write(kind, b"@\0")
    R.m.put_u64(cell, value)
    R.send(coder, sel, kind, cell)
    return R.m.u64(cell)


@_new("NSCoder", "encodeObject:", "encodeRootObject:", "encodeConditionalObject:", "encodeBycopyObject:", "encodeByrefObject:")
def _coder_encode(R, obj, sel):
    if sel == "encodeObject:":
        _with_cell(R, obj, "encodeValueOfObjCType:at:", R.x(2))
    else:
        R.send(obj, "encodeObject:", R.x(2))


@_new("NSCoder", "decodeObject")
def _coder_decode(R, obj, sel):
    R.ret(_with_cell(R, obj, "decodeValueOfObjCType:at:"))


# The variants every coder derives from the plain ones (a keyed archive's own come first).
@_new("NSCoder", "decodeObjectOfClass:forKey:", "decodeObjectOfClasses:forKey:")
def _coder_decode_class(R, obj, sel):
    R.ret(R.send(obj, "decodeObjectForKey:", R.x(3)))


_TOP_LEVEL = {"decodeTopLevelObjectAndReturnError:": ("decodeObject", 0),
              "decodeTopLevelObjectForKey:error:": ("decodeObjectForKey:", 1),
              "decodeTopLevelObjectOfClass:forKey:error:": ("decodeObjectOfClass:forKey:", 2),
              "decodeTopLevelObjectOfClasses:forKey:error:": ("decodeObjectOfClasses:forKey:", 2)}


@_new("NSCoder", *_TOP_LEVEL)
def _coder_top_level(R, obj, sel):
    plain, count = _TOP_LEVEL[sel]
    err = R.x(2 + count)
    value = R.send(obj, plain, *(R.x(2 + i) for i in range(count)))
    failure = R.send(obj, "error") if R.responds(obj, "error") else 0
    if err and failure:
        R.m.put_u64(err, failure)
    R.ret(0 if failure else value)


@_new("NSCoder", "failWithError:")
def _coder_fail(R, obj, sel):
    text = _text(R, R.send(R.x(2), "localizedDescription")) if R.x(2) else ""
    return _raise(R, "NSInvalidUnarchiveOperationException", text or "The data couldn’t be read.")


# ======================================================================= NSScanner

_HEX_FLOAT_RE = re.compile(r"[+-]?0[xX](?:[0-9a-fA-F]+\.?[0-9a-fA-F]*|\.[0-9a-fA-F]+)(?:[pP][+-]?\d+)?")


@_new("NSScanner", "locale")
def _sc_locale(R, obj, sel):
    R.ret(R.state.get(("scanner-locale", obj), 0))


@method("NSScanner", "setLocale:")
def _sc_set_locale(R, obj, sel):
    R.state[("scanner-locale", obj)] = R.x(2)


def _scan(R: Runtime, obj: int, rx) -> str:
    """The text rx matches at the scanner's place (then moves past it), or ""."""
    st = _sc(R, obj)
    start = st.pos
    _skip(R, st)
    m = rx.match(st.text, st.pos)
    st.pos = m.end() if m else start
    return m.group(0) if m else ""


@_new("NSScanner", "scanDecimal:")
def _sc_decimal(R, obj, sel):
    text = _scan(R, obj, _FLOAT_RE)
    if not text:
        return R.ret(0)
    if R.x(2):
        foundation_decimal.write(R.m, R.x(2), foundation_decimal.to_decimal(text))
    R.ret(1)


@_new("NSScanner", "scanHexFloat:", "scanHexDouble:")
def _sc_hex_float(R, obj, sel):
    text = _scan(R, obj, _HEX_FLOAT_RE)
    if not text:
        return R.ret(0)
    if R.x(2):
        kind = "<f" if sel == "scanHexFloat:" else "<d"
        try:
            raw = struct.pack(kind, float.fromhex(text))
        except OverflowError:
            raw = struct.pack(kind, -math.inf if text.startswith("-") else math.inf)
        R.m.write(R.x(2), raw)
    R.ret(1)


# ======================================================================= NSAffineTransform

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def matrix(R: Runtime, obj: int) -> tuple:
    st = R.state.get(obj)
    return st if isinstance(st, tuple) and len(st) == 6 else IDENTITY


def new_transform(R: Runtime, m: tuple) -> int:
    obj = R.alloc(R.host("NSAffineTransform"))
    R.state[obj] = tuple(float(v) for v in m)
    return obj


@_cls_new("NSAffineTransform", "transform")
def _at_new(R, cls, sel):
    R.ret(new_transform(R, IDENTITY))


@_new("NSAffineTransform", "init", "initWithTransform:")
def _at_init(R, obj, sel):
    R.state[obj] = matrix(R, R.x(2)) if sel.endswith(":") else IDENTITY
    R.ret(obj)


@_new("NSAffineTransform", "copy", "copyWithZone:")
def _at_copy(R, obj, sel):
    R.ret(new_transform(R, matrix(R, obj)))


@_new("NSAffineTransform", "isEqual:")
def _at_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSAffineTransform") and matrix(R, obj) == matrix(R, other) else 0)


@_new("NSAffineTransform", "hash")
def _at_hash(R, obj, sel):
    R.ret(hash(matrix(R, obj)) & NOT_FOUND)


@_new("NSAffineTransform", "transformStruct")
def _at_struct(R, obj, sel):
    R.m.write(R.x(8), struct.pack("<6d", *matrix(R, obj)))


@_new("NSAffineTransform", "setTransformStruct:")
def _at_set_struct(R, obj, sel):
    R.state[obj] = struct.unpack("<6d", R.m.read(R.x(2), 48))


def _prepend(R: Runtime, obj: int, m: tuple) -> None:
    from .coregraphics import concat

    R.state[obj] = concat(m, matrix(R, obj))


@_new("NSAffineTransform", "translateXBy:yBy:")
def _at_translate(R, obj, sel):
    _prepend(R, obj, (1.0, 0.0, 0.0, 1.0, R.d(0), R.d(1)))


@_new("NSAffineTransform", "scaleBy:", "scaleXBy:yBy:")
def _at_scale(R, obj, sel):
    _prepend(R, obj, (R.d(0), 0.0, 0.0, R.d(0) if sel == "scaleBy:" else R.d(1), 0.0, 0.0))


@_new("NSAffineTransform", "rotateByDegrees:", "rotateByRadians:")
def _at_rotate(R, obj, sel):
    a = math.radians(R.d(0)) if "Degrees" in sel else R.d(0)
    _prepend(R, obj, (math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0.0, 0.0))


@_new("NSAffineTransform", "prependTransform:")
def _at_prepend(R, obj, sel):
    _prepend(R, obj, matrix(R, R.x(2)))


@_new("NSAffineTransform", "appendTransform:")
def _at_append(R, obj, sel):
    from .coregraphics import concat

    R.state[obj] = concat(matrix(R, obj), matrix(R, R.x(2)))


@_new("NSAffineTransform", "invert")
def _at_invert(R, obj, sel):
    from .coregraphics import invert

    a, b, c, d = matrix(R, obj)[:4]
    if a * d - b * c == 0:
        return _raise(R, "NSAffineTransformException", "The transform has no inverse.")
    R.state[obj] = invert(matrix(R, obj))


@_new("NSAffineTransform", "transformPoint:", "transformSize:")
def _at_apply(R, obj, sel):
    a, b, c, d, tx, ty = matrix(R, obj)
    x, y = R.d(0), R.d(1)
    if sel == "transformSize:":
        tx = ty = 0.0
    R.ret_d(a * x + c * y + tx, b * x + d * y + ty)


# ======================================================================= NSPersonNameComponents

_NAME_PARTS = ("namePrefix", "givenName", "middleName", "familyName", "nameSuffix", "nickname", "phoneticRepresentation")


def _name_parts(R: Runtime, obj: int) -> dict:
    st = R.state.get(obj)
    if not isinstance(st, dict):
        st = R.state[obj] = {}
    return st


@_new("NSPersonNameComponents", *_NAME_PARTS)
def _pn_get(R, obj, sel):
    v = _name_parts(R, obj).get(sel)
    R.ret(v if sel == "phoneticRepresentation" and v else new_string(R, v) if v is not None else 0)


@_new("NSPersonNameComponents", *(f"set{p[0].upper()}{p[1:]}:" for p in _NAME_PARTS))
def _pn_set(R, obj, sel):
    key, v = sel[3].lower() + sel[4:-1], R.x(2)
    _name_parts(R, obj)[key] = None if not v else R.send(v, "copy") if key == "phoneticRepresentation" else py_str(R, v)


@_new("NSPersonNameComponents", "copy", "copyWithZone:")
def _pn_copy(R, obj, sel):
    new = R.alloc(R.host("NSPersonNameComponents"))
    R.state[new] = dict(_name_parts(R, obj))
    R.ret(new)


def _name_key(R: Runtime, obj: int):
    parts = _name_parts(R, obj)
    phonetic = parts.get("phoneticRepresentation")
    return tuple(parts.get(p) for p in _NAME_PARTS[:-1]) + (_name_key(R, phonetic) if phonetic else None,)


@_new("NSPersonNameComponents", "isEqual:")
def _pn_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSPersonNameComponents") and _name_key(R, obj) == _name_key(R, other) else 0)


@_new("NSPersonNameComponents", "hash")
def _pn_hash(R, obj, sel):
    R.ret(hash(_name_key(R, obj)) & NOT_FOUND)


# ======================================================================= other classes

@_new("NSMutableData", "replaceBytesInRange:withBytes:length:")
def _mdata_replace(R, obj, sel):
    loc, n, src, count = R.x(2), R.x(3), R.x(4), R.x(5)
    st = _mstate(R, obj)
    if loc + n > st.length:
        return _raise(R, "NSRangeException",
                      f"-[NSConcreteMutableData {sel}]: range {{{loc}, {n}}} exceeds data length {st.length}")
    new = R.m.read(src, count) if src and count else bytes(count)
    old = R.m.read(st.ptr, st.length) if st.length else b""
    _store(R, obj, old[:loc] + new + old[loc + n:])


@_new("NSDictionary", "getObjects:andKeys:count:", "getObjects:andKeys:")
def _dict_get_objects(R, obj, sel):
    pairs = list(R.state.get(obj, {}).values())
    for i, (k, v) in enumerate(pairs[:R.x(4)] if sel.endswith("count:") else pairs):
        if R.x(2):
            R.m.put_u64(R.x(2) + 8 * i, v)
        if R.x(3):
            R.m.put_u64(R.x(3) + 8 * i, k)


@_new("NSDate", "descriptionWithLocale:")
def _date_description(R, obj, sel):
    R.ret(R.send(obj, "description"))


@_new("NSProcessInfo", "setProcessName:")
def _process_set_name(R, obj, sel):
    R.data_cells["process_name"] = _text(R, R.x(2))


@method("NSProcessInfo", "processName")
def _process_name(R, obj, sel):
    R.ret(new_string(R, R.data_cells.get("process_name") or R.m.argv[0].replace("\\", "/").rsplit("/", 1)[-1]))


@_new("NSProgress", "fileTotalCount", "fileCompletedCount", "estimatedTimeRemaining", "throughput", "fileOperationKind",
      "fileURL")
def _pg_info(R, obj, sel):
    R.ret(_progress(R, obj).props.get(sel, 0))


@_new("NSProgress", *(f"set{k[0].upper()}{k[1:]}:" for k in ("fileTotalCount", "fileCompletedCount",
                                                             "estimatedTimeRemaining", "throughput", "fileOperationKind", "fileURL")))
def _pg_set_info(R, obj, sel):
    _progress(R, obj).props[sel[3].lower() + sel[4:-1]] = R.x(2)


@_new("NSString", "localizedCaseInsensitiveContainsString:")
def _string_contains(R, obj, sel):
    R.ret(1 if _text(R, R.x(2)).casefold() in py_str(R, obj).casefold() else 0)


@_new("NSString", "completePathIntoString:caseSensitive:matchesIntoArray:filterTypes:")
def _string_complete_path(R, obj, sel):
    path, exact = py_str(R, obj), bool(R.x(3) & 0xFF)
    types = {t.lower() for t in to_python(R, R.x(5)) or []} if R.x(5) else None
    folder, slash, start = path.rpartition("/")
    try:
        names = sorted(os.listdir(R.m.map_path(folder + slash or ".")))
    except OSError:
        names = []
    hits = [n for n in names if (n.startswith(start) if exact else n.lower().startswith(start.lower())) and
            (types is None or os.path.splitext(n)[1][1:].lower() in types)]
    if hits:
        common = os.path.commonprefix([h if exact else h.lower() for h in hits])
        longest = folder + slash + hits[0][:len(common)]
        if len(hits) == 1 and os.path.isdir(R.m.map_path(longest)):
            longest += "/"
        if R.x(2):
            R.m.put_u64(R.x(2), new_string(R, longest))
    if R.x(4):
        R.m.put_u64(R.x(4), from_python(R, [folder + slash + h for h in hits]))
    R.ret(len(hits))

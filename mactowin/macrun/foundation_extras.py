"""More of Foundation, for real apps: bundles (frameworks too), URLs, data, the file manager,
character sets, values, map and hash tables, key-value coding and observing, threads and operation
queues on libdispatch.
"""

from __future__ import annotations

import base64
import os
import plistlib
import re
import shutil
import stat
import struct
import sys
import time
import unicodedata
import urllib.parse
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .foundation import (_dict, bundle_dir, fast_enumerate, from_python, info_plist, new_array, new_enumerator,
                         new_number, new_string, py_str, py_value)
from .libsystem import guest_path_str, libc
from .objc import Runtime, call_block, classmethod_, host_class, method

for _n in ("NSURL", "NSCharacterSet", "NSMapTable", "NSHashTable", "NSOperationQueue", "NSOperation",
           "NSAssertionHandler", "NSFileManager", "NSDirectoryEnumerator"):
    if _n not in ("NSURL", "NSFileManager"):
        host_class(_n, "NSObject")
host_class("NSMutableCharacterSet", "NSCharacterSet")
host_class("NSBlockOperation", "NSOperation")
host_class("NSDirectoryEnumerator", "NSEnumerator")

NSNotFound = 0x7FFFFFFFFFFFFFFF


def _guest(host_path: str) -> str:
    return guest_path_str(host_path)


def _host(R: Runtime, guest: str) -> str:
    return R.m.map_path(guest)


def _ret_range(R: Runtime, loc: int, length: int) -> None:
    R.ret(loc & 0xFFFFFFFFFFFFFFFF)
    R.m.set_x(1, length)


def _set_error(R: Runtime, ptr: int, message: str, code: int = 4) -> None:
    if ptr:
        err = R.alloc(R.host("NSError"))
        info = from_python(R, {"NSLocalizedDescription": message})
        R.state[err] = (new_string(R, "NSCocoaErrorDomain"), code, info)
        R.m.put_u64(ptr, err)


# ======================================================================= NSBundle (any bundle)

def bundle_root(R: Runtime, obj: int) -> str:
    """The host directory of a bundle object: its own, or the main bundle's."""
    d = R.state.get(("bundle-dir", obj))
    if d:
        return d
    return bundle_dir(R) or os.path.dirname(str(R.m.exe_path))


def _is_framework(root: str) -> bool:
    return root.endswith(".framework")


def _resources(root: str) -> str:
    if _is_framework(root):
        for r in (os.path.join(root, "Resources"), os.path.join(root, "Versions", "Current", "Resources"),
                  os.path.join(root, "Versions", "A", "Resources")):
            if os.path.isdir(r):
                return r
        return root
    c = os.path.join(root, "Contents", "Resources")
    return c if os.path.isdir(c) else root


def _bundle_info(R: Runtime, obj: int) -> dict:
    root = bundle_root(R, obj)
    if not R.state.get(("bundle-dir", obj)):
        return info_plist(R)
    cache = R.data_cells.setdefault("bundle_info", {})
    if root not in cache:
        candidates = [os.path.join(_resources(root), "Info.plist"), os.path.join(root, "Contents", "Info.plist")]
        info = {}
        for c in candidates:
            try:
                with open(c, "rb") as f:
                    info = plistlib.load(f)
                break
            except (OSError, ValueError):
                continue
        cache[root] = info
    return cache[root]


def bundle_object(R: Runtime, root: str) -> int:
    """The NSBundle for a host directory (one object per bundle)."""
    main = bundle_dir(R) or os.path.dirname(str(R.m.exe_path))
    if os.path.normcase(os.path.abspath(root)) == os.path.normcase(os.path.abspath(main)):
        return R.send(R.host("NSBundle").addr, "mainBundle")
    bundles = R.data_cells.setdefault("bundles", {})
    if root not in bundles:
        obj = R.alloc(R.host("NSBundle"))
        R.state[("bundle-dir", obj)] = root
        bundles[root] = obj
    return bundles[root]


def _image_bundle_root(R: Runtime, addr: int) -> Optional[str]:
    """The bundle containing the image that holds addr (a framework's directory, or None)."""
    m = R.m
    for img in m.images:
        slide = m.slides[id(img)]
        if img.base + slide <= addr < img.vm_end + slide:
            p = os.path.abspath(str(img.path))
            parts = p.split(os.sep)
            for i in range(len(parts) - 1, 0, -1):
                if parts[i].endswith(".framework") or parts[i].endswith(".bundle"):
                    return os.sep.join(parts[: i + 1])
            return None
    return None


@classmethod_("NSBundle", "bundleForClass:")
def _bundle_for_class(R, cls, sel):
    root = _image_bundle_root(R, R.x(2)) if R.x(2) else None
    R.ret(bundle_object(R, root) if root else R.send(cls, "mainBundle"))


@classmethod_("NSBundle", "bundleWithPath:", "bundleWithURL:")
def _bundle_with_path(R, cls, sel):
    path = py_str(R, R.send(R.x(2), "path") if sel.endswith("URL:") else R.x(2)) if R.x(2) else ""
    host = _host(R, path)
    R.ret(bundle_object(R, host) if path and os.path.isdir(host) else 0)


@method("NSBundle", "initWithPath:", "initWithURL:")
def _bundle_init_path(R, obj, sel):
    path = py_str(R, R.send(R.x(2), "path") if sel.endswith("URL:") else R.x(2)) if R.x(2) else ""
    host = _host(R, path)
    R.ret(bundle_object(R, host) if path and os.path.isdir(host) else 0)


@classmethod_("NSBundle", "bundleWithIdentifier:")
def _bundle_with_id(R, cls, sel):
    want = py_str(R, R.x(2))
    main = R.send(cls, "mainBundle")
    if _bundle_info(R, main).get("CFBundleIdentifier") == want:
        return R.ret(main)
    for img in R.m.images:
        root = _image_bundle_root(R, img.base + R.m.slides[id(img)])
        if root:
            b = bundle_object(R, root)
            if _bundle_info(R, b).get("CFBundleIdentifier") == want:
                return R.ret(b)
    R.ret(0)


@classmethod_("NSBundle", "allFrameworks", "allBundles")
def _all_bundles(R, cls, sel):
    out, seen = [R.send(cls, "mainBundle")], set()
    for img in R.m.images:
        root = _image_bundle_root(R, img.base + R.m.slides[id(img)])
        if root and root not in seen:
            seen.add(root)
            out.append(bundle_object(R, root))
    R.ret(new_array(R, out if sel == "allBundles" else out[1:]))


@method("NSBundle", "bundlePath")
def _bp(R, obj, sel):
    R.ret(new_string(R, _guest(bundle_root(R, obj))))


@method("NSBundle", "bundleURL")
def _bu(R, obj, sel):
    R.ret(new_url(R, file_url(_guest(bundle_root(R, obj)), True)))


@method("NSBundle", "resourcePath")
def _rp(R, obj, sel):
    R.ret(new_string(R, _guest(_resources(bundle_root(R, obj)))))


@method("NSBundle", "resourceURL")
def _ru(R, obj, sel):
    R.ret(new_url(R, file_url(_guest(_resources(bundle_root(R, obj))), True)))


@method("NSBundle", "privateFrameworksPath", "sharedFrameworksPath", "builtInPlugInsPath")
def _bundle_subdir(R, obj, sel):
    sub = {"privateFrameworksPath": "Frameworks", "sharedFrameworksPath": "SharedFrameworks",
           "builtInPlugInsPath": "PlugIns"}[sel]
    root = bundle_root(R, obj)
    base = root if _is_framework(root) else os.path.join(root, "Contents")
    R.ret(new_string(R, _guest(os.path.join(base, sub))))


@method("NSBundle", "privateFrameworksURL", "builtInPlugInsURL")
def _bundle_subdir_url(R, obj, sel):
    root = bundle_root(R, obj)
    base = root if _is_framework(root) else os.path.join(root, "Contents")
    R.ret(new_url(R, file_url(_guest(os.path.join(base, "Frameworks" if "Frameworks" in sel else "PlugIns")), True)))


@method("NSBundle", "executablePath")
def _bundle_exe(R, obj, sel):
    root = bundle_root(R, obj)
    if not R.state.get(("bundle-dir", obj)):
        return R.ret(new_string(R, _guest(str(R.m.exe_path))))
    name = _bundle_info(R, obj).get("CFBundleExecutable") or Path(root).stem
    path = os.path.join(root, name) if _is_framework(root) else os.path.join(root, "Contents", "MacOS", name)
    R.ret(new_string(R, _guest(path)))


@method("NSBundle", "bundleIdentifier")
def _bundle_id(R, obj, sel):
    v = _bundle_info(R, obj).get("CFBundleIdentifier")
    R.ret(new_string(R, v) if v else 0)


@method("NSBundle", "infoDictionary", "localizedInfoDictionary")
def _bundle_info_dict(R, obj, sel):
    R.ret(from_python(R, {k: v for k, v in _bundle_info(R, obj).items()
                          if isinstance(v, (str, int, float, bool, list, dict))}))


@method("NSBundle", "objectForInfoDictionaryKey:")
def _bundle_info_key(R, obj, sel):
    v = _bundle_info(R, obj).get(py_str(R, R.x(2)))
    R.ret(from_python(R, v) if isinstance(v, (str, int, float, bool, list, dict)) else 0)


def _preferred_lprojs(root: str) -> List[str]:
    res = _resources(root)
    lang = (os.environ.get("LANG") or "en").split(".")[0].split("_")[0]
    out = []
    for name in (lang, "Base", "en", "English"):
        d = os.path.join(res, name + ".lproj")
        if os.path.isdir(d) and d not in out:
            out.append(d)
    return out


def find_resource(R: Runtime, obj: int, name: str, ext: str, subdir: str = "") -> Optional[str]:
    root = bundle_root(R, obj)
    if ext and not name.endswith("." + ext):
        name = f"{name}.{ext}"
    res = _resources(root)
    bases = [os.path.join(res, subdir) if subdir else res] + [os.path.join(d, subdir) if subdir else d
                                                              for d in _preferred_lprojs(root)]
    for b in bases:
        p = os.path.join(b, name)
        if os.path.exists(p):
            return p
    return None


@method("NSBundle", "pathForResource:ofType:", "pathForResource:ofType:inDirectory:")
def _bundle_resource_path(R, obj, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    ext = py_str(R, R.x(3)) if R.x(3) else ""
    sub = py_str(R, R.x(4)) if sel.endswith("inDirectory:") and R.x(4) else ""
    p = find_resource(R, obj, name, ext, sub)
    R.ret(new_string(R, _guest(p)) if p else 0)


@method("NSBundle", "URLForResource:withExtension:", "URLForResource:withExtension:subdirectory:")
def _bundle_resource_url(R, obj, sel):
    name = py_str(R, R.x(2)) if R.x(2) else ""
    ext = py_str(R, R.x(3)) if R.x(3) else ""
    sub = py_str(R, R.x(4)) if sel.endswith("subdirectory:") and R.x(4) else ""
    p = find_resource(R, obj, name, ext, sub)
    R.ret(new_url(R, file_url(_guest(p), os.path.isdir(p))) if p else 0)


@method("NSBundle", "pathsForResourcesOfType:inDirectory:")
def _bundle_paths_of_type(R, obj, sel):
    ext = py_str(R, R.x(2)) if R.x(2) else ""
    sub = py_str(R, R.x(3)) if R.x(3) else ""
    d = os.path.join(_resources(bundle_root(R, obj)), sub)
    names = sorted(os.listdir(d)) if os.path.isdir(d) else []
    R.ret(new_array(R, [new_string(R, _guest(os.path.join(d, n))) for n in names if not ext or n.endswith("." + ext)]))


def _strings_table(R: Runtime, obj: int, table: str) -> Dict[str, str]:
    cache = R.data_cells.setdefault("strings_tables", {})
    root = bundle_root(R, obj)
    key = (root, table)
    if key not in cache:
        strings: Dict[str, str] = {}
        for d in reversed(_preferred_lprojs(root)):
            p = os.path.join(d, table + ".strings")
            if os.path.isfile(p):
                strings.update(parse_strings_file(p))
        cache[key] = strings
    return cache[key]


def parse_strings_file(path: str) -> Dict[str, str]:
    """A .strings file: a binary or XML property list, or the "key" = "value"; text format."""
    data = open(path, "rb").read()
    try:
        v = plistlib.loads(data)
        if isinstance(v, dict):
            return {str(k): str(val) for k, val in v.items()}
    except Exception:  # noqa: BLE001 - not a property list: text
        pass
    for enc in ("utf-16", "utf-8"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return {}
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    out = {}
    for m in re.finditer(r'"((?:[^"\\]|\\.)*)"\s*=\s*"((?:[^"\\]|\\.)*)"\s*;', text):
        unescape = lambda s: s.encode("latin-1", "backslashreplace").decode("unicode_escape")  # noqa: E731
        try:
            out[unescape(m.group(1))] = unescape(m.group(2))
        except UnicodeError:
            out[m.group(1)] = m.group(2)
    return out


@method("NSBundle", "localizedStringForKey:value:table:")
def _bundle_localized(R, obj, sel):
    key = py_str(R, R.x(2)) if R.x(2) else ""
    table = py_str(R, R.x(4)) if R.x(4) else "Localizable"
    hit = _strings_table(R, obj, table).get(key)
    if hit is not None:
        return R.ret(new_string(R, hit))
    value = py_str(R, R.x(3)) if R.x(3) else ""
    R.ret(new_string(R, value) if value else (R.x(2) or new_string(R, "")))


@method("NSBundle", "preferredLocalizations", "localizations")
def _bundle_localizations(R, obj, sel):
    root = bundle_root(R, obj)
    names = [os.path.basename(d)[:-6] for d in _preferred_lprojs(root)] or ["en"]
    R.ret(new_array(R, [new_string(R, n) for n in names]))


@method("NSBundle", "developmentLocalization")
def _bundle_dev_loc(R, obj, sel):
    R.ret(new_string(R, _bundle_info(R, obj).get("CFBundleDevelopmentRegion", "en")))


@method("NSBundle", "load", "isLoaded", "loadAndReturnError:", "preflightAndReturnError:")
def _bundle_load(R, obj, sel):
    R.ret(1)


@method("NSBundle", "principalClass")
def _bundle_principal(R, obj, sel):
    name = _bundle_info(R, obj).get("NSPrincipalClass")
    c = R.by_name.get(name) if name else None
    R.ret(c.addr if c else 0)


@method("NSBundle", "classNamed:")
def _bundle_class_named(R, obj, sel):
    c = R.by_name.get(py_str(R, R.x(2)))
    R.ret(c.addr if c else 0)


@method("NSBundle", "appStoreReceiptURL")
def _bundle_receipt(R, obj, sel):
    R.ret(0)


# ======================================================================= NSURL

def file_url(guest_path: str, is_dir: bool = False) -> str:
    p = guest_path if guest_path.startswith("/") else "/" + guest_path
    if is_dir and not p.endswith("/"):
        p += "/"
    return "file://" + urllib.parse.quote(p, safe="/:@!$&'()*+,;=~-._")


def new_url(R: Runtime, text: str) -> int:
    obj = R.alloc(R.host("NSURL"))
    R.state[obj] = ("url", text)
    return obj


def url_text(R: Runtime, obj: int) -> str:
    st = R.state.get(obj)
    if isinstance(st, tuple) and st and st[0] == "url":
        return st[1]
    if obj and R.responds(obj, "absoluteString") and R.class_of(obj).guest:
        return py_str(R, R.send(obj, "absoluteString"))
    return ""


def url_path(R: Runtime, obj: int) -> str:
    u = urllib.parse.urlsplit(url_text(R, obj))
    return urllib.parse.unquote(u.path)


@classmethod_("NSURL", "fileURLWithPath:", "fileURLWithPath:isDirectory:")
def _url_file(R, cls, sel):
    path = py_str(R, R.x(2))
    if not path.startswith("/"):
        path = os.path.join(_guest(os.getcwd()), path)
    is_dir = bool(R.x(3) & 0xFF) if sel.endswith("isDirectory:") else os.path.isdir(_host(R, path))
    R.ret(new_url(R, file_url(path, is_dir)))


@method("NSURL", "initFileURLWithPath:", "initFileURLWithPath:isDirectory:")
def _url_init_file(R, obj, sel):
    path = py_str(R, R.x(2))
    if not path.startswith("/"):
        path = os.path.join(_guest(os.getcwd()), path)
    is_dir = bool(R.x(3) & 0xFF) if sel.endswith("isDirectory:") else os.path.isdir(_host(R, path))
    R.state[obj] = ("url", file_url(path, is_dir))
    R.ret(obj)


@classmethod_("NSURL", "fileURLWithPathComponents:")
def _url_components(R, cls, sel):
    parts = [py_str(R, p) for p in R.state.get(R.x(2), [])]
    R.ret(new_url(R, file_url("/".join(parts).replace("//", "/"))) if parts else 0)


def _valid_url(text: str) -> bool:
    return bool(text) and not any(c in text for c in ' "<>\\^`{|}') or text.startswith("file:")


@classmethod_("NSURL", "URLWithString:")
def _url_string(R, cls, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    R.ret(new_url(R, text) if _valid_url(text) else 0)


@classmethod_("NSURL", "URLWithString:relativeToURL:")
def _url_relative(R, cls, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    base = url_text(R, R.x(3)) if R.x(3) else ""
    R.ret(new_url(R, urllib.parse.urljoin(base, text) if base else text) if _valid_url(text) else 0)


@method("NSURL", "initWithString:", "initWithString:relativeToURL:")
def _url_init_string(R, obj, sel):
    text = py_str(R, R.x(2)) if R.x(2) else ""
    if not _valid_url(text):
        return R.ret(0)
    base = url_text(R, R.x(3)) if sel.endswith("ToURL:") and R.x(3) else ""
    R.state[obj] = ("url", urllib.parse.urljoin(base, text) if base else text)
    R.ret(obj)


@method("NSURL", "absoluteString", "relativeString", "description")
def _url_string_get(R, obj, sel):
    R.ret(new_string(R, url_text(R, obj)))


@method("NSURL", "absoluteURL", "standardizedURL", "URLByStandardizingPath", "URLByResolvingSymlinksInPath",
        "filePathURL", "fileReferenceURL", "copy", "copyWithZone:", "self")
def _url_same(R, obj, sel):
    R.ret(obj)


@method("NSURL", "path", "relativePath")
def _url_path(R, obj, sel):
    p = url_path(R, obj)
    if len(p) > 1 and p.endswith("/"):
        p = p[:-1]
    R.ret(new_string(R, p))


@method("NSURL", "fileSystemRepresentation")
def _url_fsrep(R, obj, sel):
    p = url_path(R, obj).rstrip("/") or "/"
    buf = R.m.libc.malloc_(len(p.encode()) + 1)
    R.m.write(buf, p.encode() + b"\0")
    R.ret(buf)


@method("NSURL", "isFileURL")
def _url_is_file(R, obj, sel):
    R.ret(1 if url_text(R, obj).startswith("file:") else 0)


@method("NSURL", "hasDirectoryPath")
def _url_has_dir(R, obj, sel):
    R.ret(1 if url_path(R, obj).endswith("/") else 0)


def _url_part(R: Runtime, obj: int, sel: str):
    u = urllib.parse.urlsplit(url_text(R, obj))
    return {"scheme": u.scheme, "host": u.hostname, "query": u.query or None, "fragment": u.fragment or None,
            "user": u.username, "password": u.password, "resourceSpecifier": url_text(R, obj).split(":", 1)[-1]
            }.get(sel)


@method("NSURL", "scheme", "host", "query", "fragment", "user", "password", "resourceSpecifier")
def _url_component(R, obj, sel):
    v = _url_part(R, obj, sel)
    R.ret(new_string(R, v) if v else 0)


@method("NSURL", "port")
def _url_port(R, obj, sel):
    p = urllib.parse.urlsplit(url_text(R, obj)).port
    R.ret(new_number(R, p) if p else 0)


@method("NSURL", "lastPathComponent")
def _url_last(R, obj, sel):
    p = url_path(R, obj).rstrip("/")
    R.ret(new_string(R, p.rsplit("/", 1)[-1] if p else "/"))


@method("NSURL", "pathExtension")
def _url_ext(R, obj, sel):
    last = url_path(R, obj).rstrip("/").rsplit("/", 1)[-1]
    R.ret(new_string(R, last.rsplit(".", 1)[1] if "." in last.strip(".") else ""))


@method("NSURL", "pathComponents")
def _url_path_components(R, obj, sel):
    p = url_path(R, obj)
    parts = ["/"] + [c for c in p.split("/") if c] if p.startswith("/") else [c for c in p.split("/") if c]
    R.ret(new_array(R, [new_string(R, c) for c in parts]))


def _with_path(R: Runtime, obj: int, path: str) -> int:
    u = urllib.parse.urlsplit(url_text(R, obj))
    return new_url(R, urllib.parse.urlunsplit((u.scheme, u.netloc, urllib.parse.quote(path, safe="/:@!$&'()*+,;=~-._"),
                                               u.query, u.fragment)))


@method("NSURL", "URLByAppendingPathComponent:", "URLByAppendingPathComponent:isDirectory:")
def _url_append(R, obj, sel):
    comp = py_str(R, R.x(2))
    base = url_path(R, obj)
    p = base.rstrip("/") + "/" + comp.lstrip("/")
    is_dir = bool(R.x(3) & 0xFF) if sel.endswith("isDirectory:") else False
    if is_dir and not p.endswith("/"):
        p += "/"
    R.ret(_with_path(R, obj, p))


@method("NSURL", "URLByDeletingLastPathComponent")
def _url_parent(R, obj, sel):
    p = url_path(R, obj).rstrip("/")
    parent = p.rsplit("/", 1)[0] + "/" if "/" in p else "./"
    R.ret(_with_path(R, obj, parent or "/"))


@method("NSURL", "URLByAppendingPathExtension:")
def _url_add_ext(R, obj, sel):
    p = url_path(R, obj).rstrip("/")
    R.ret(_with_path(R, obj, p + "." + py_str(R, R.x(2))))


@method("NSURL", "URLByDeletingPathExtension")
def _url_drop_ext(R, obj, sel):
    p = url_path(R, obj).rstrip("/")
    head, _, last = p.rpartition("/")
    if "." in last.strip("."):
        last = last.rsplit(".", 1)[0]
    R.ret(_with_path(R, obj, (head + "/" if head or p.startswith("/") else "") + last))


@method("NSURL", "isEqual:")
def _url_equal(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSURL") and url_text(R, obj) == url_text(R, other) else 0)


@method("NSURL", "hash")
def _url_hash(R, obj, sel):
    R.ret(hash(url_text(R, obj)) & 0x7FFFFFFFFFFFFFFF)


@method("NSURL", "checkResourceIsReachableAndReturnError:", "checkPromisedItemIsReachableAndReturnError:")
def _url_reachable(R, obj, sel):
    ok = url_text(R, obj).startswith("file:") and os.path.exists(_host(R, url_path(R, obj)))
    if not ok:
        _set_error(R, R.x(2), "The file doesn't exist.", 260)
    R.ret(1 if ok else 0)


@method("NSURL", "getResourceValue:forKey:error:")
def _url_resource_value(R, obj, sel):
    key = py_str(R, R.x(3))
    host = _host(R, url_path(R, obj))
    value = 0
    if os.path.exists(host):
        st = os.stat(host)
        if key == "NSURLIsDirectoryKey":
            value = new_number(R, 1 if os.path.isdir(host) else 0, "c")
        elif key == "NSURLIsRegularFileKey":
            value = new_number(R, 1 if os.path.isfile(host) else 0, "c")
        elif key == "NSURLIsPackageKey":
            value = new_number(R, 1 if os.path.isdir(host) and host.endswith((".app", ".bundle", ".framework")) else 0, "c")
        elif key == "NSURLFileSizeKey":
            value = new_number(R, st.st_size)
        elif key in ("NSURLNameKey", "NSURLLocalizedNameKey"):
            value = new_string(R, os.path.basename(host.rstrip(os.sep)))
        elif key == "NSURLIsHiddenKey":
            value = new_number(R, 1 if os.path.basename(host).startswith(".") else 0, "c")
        elif key in ("NSURLContentModificationDateKey", "NSURLCreationDateKey"):
            value = _date(R, st.st_mtime)
    if R.x(2):
        R.m.put_u64(R.x(2), value)
    R.ret(1)


@method("NSURL", "startAccessingSecurityScopedResource")
def _url_scoped(R, obj, sel):
    R.ret(1)


@method("NSURL", "stopAccessingSecurityScopedResource")
def _url_scoped_stop(R, obj, sel):
    pass


def _date(R: Runtime, unix_time: float) -> int:
    return R.send(R.host("NSDate").addr, "dateWithTimeIntervalSince1970:", fargs=(float(unix_time),))


# ======================================================================= NSData (bytes kept in guest memory)

class DataState:
    def __init__(self, ptr: int, length: int, capacity: int):
        self.ptr, self.length, self.capacity = ptr, length, capacity


def data_bytes(R: Runtime, obj: int) -> bytes:
    st = R.state.get(obj)
    found = R.lookup(R.class_of(obj), "length") if obj else None
    if found is not None and found[0] == "guest":
        # a program's NSData subclass (Swift's __NSSwiftData, ...) keeps its own bytes
        n = R.send(obj, "length")
        return R.m.read(R.send(obj, "bytes"), n) if n else b""
    if isinstance(st, DataState):
        return R.m.read(st.ptr, st.length) if st.length else b""
    if isinstance(st, (bytes, bytearray)):
        return bytes(st)
    if obj and R.responds(obj, "bytes") and R.responds(obj, "length"):
        n = R.send(obj, "length")
        return R.m.read(R.send(obj, "bytes"), n) if n else b""
    return b""


def _store(R: Runtime, obj: int, data: bytes) -> DataState:
    cap = max(len(data), 16)
    ptr = R.m.libc.malloc_(cap)
    if data:
        R.m.write(ptr, data)
    st = DataState(ptr, len(data), cap)
    R.state[obj] = st
    return st


def new_data(R: Runtime, data: bytes, mutable: bool = False) -> int:
    obj = R.alloc(R.host("NSMutableData" if mutable else "NSData"))
    _store(R, obj, data)
    return obj


def _mutable_cls(R: Runtime, cls: int) -> bool:
    return R.by_addr[cls].name == "NSMutableData"


@classmethod_("NSData", "data", "new")
def _data_empty(R, cls, sel):
    R.ret(new_data(R, b"", _mutable_cls(R, cls)))


@classmethod_("NSData", "dataWithBytes:length:", "dataWithBytesNoCopy:length:", "dataWithBytesNoCopy:length:freeWhenDone:")
def _data_bytes_ctor(R, cls, sel):
    R.ret(new_data(R, R.m.read(R.x(2), R.x(3)) if R.x(3) else b"", _mutable_cls(R, cls)))


@method("NSData", "initWithBytes:length:", "initWithBytesNoCopy:length:", "initWithBytesNoCopy:length:freeWhenDone:",
        "initWithBytesNoCopy:length:deallocator:")
def _data_init_bytes(R, obj, sel):
    _store(R, obj, R.m.read(R.x(2), R.x(3)) if R.x(3) else b"")
    R.ret(obj)


@method("NSData", "init")
def _data_init(R, obj, sel):
    _store(R, obj, b"")
    R.ret(obj)


@classmethod_("NSData", "dataWithData:")
def _data_with_data(R, cls, sel):
    R.ret(new_data(R, data_bytes(R, R.x(2)), _mutable_cls(R, cls)))


@method("NSData", "initWithData:")
def _data_init_data(R, obj, sel):
    _store(R, obj, data_bytes(R, R.x(2)))
    R.ret(obj)


def _read_file(R: Runtime, guest: str) -> Optional[bytes]:
    try:
        with open(_host(R, guest), "rb") as f:
            return f.read()
    except OSError:
        return None


@classmethod_("NSData", "dataWithContentsOfFile:", "dataWithContentsOfFile:options:error:", "dataWithContentsOfURL:",
              "dataWithContentsOfURL:options:error:")
def _data_from_file(R, cls, sel):
    path = url_path(R, R.x(2)) if "URL" in sel else py_str(R, R.x(2))
    data = _read_file(R, path) if path else None
    if data is None:
        if sel.endswith("error:"):
            _set_error(R, R.x(4), "The file couldn't be opened because there is no such file.", 260)
        return R.ret(0)
    R.ret(new_data(R, data, _mutable_cls(R, cls)))


@method("NSData", "initWithContentsOfFile:", "initWithContentsOfURL:", "initWithContentsOfFile:options:error:",
        "initWithContentsOfURL:options:error:")
def _data_init_file(R, obj, sel):
    path = url_path(R, R.x(2)) if "URL" in sel else py_str(R, R.x(2))
    data = _read_file(R, path) if path else None
    if data is None:
        if sel.endswith("error:"):
            _set_error(R, R.x(4), "The file couldn't be opened because there is no such file.", 260)
        return R.ret(0)
    _store(R, obj, data)
    R.ret(obj)


@method("NSData", "length")
def _data_length(R, obj, sel):
    st = R.state.get(obj)
    R.ret(st.length if isinstance(st, DataState) else len(data_bytes(R, obj)))


@method("NSData", "bytes", "mutableBytes")
def _data_ptr(R, obj, sel):
    st = R.state.get(obj)
    if not isinstance(st, DataState):
        st = _store(R, obj, data_bytes(R, obj))
    R.ret(st.ptr)


@method("NSData", "getBytes:length:")
def _data_get_bytes(R, obj, sel):
    d = data_bytes(R, obj)[: R.x(3)]
    R.m.write(R.x(2), d)


@method("NSData", "getBytes:range:")
def _data_get_range(R, obj, sel):
    loc, n = R.x(3), R.x(4)
    R.m.write(R.x(2), data_bytes(R, obj)[loc: loc + n])


@method("NSData", "subdataWithRange:")
def _data_sub(R, obj, sel):
    loc, n = R.x(2), R.x(3)
    R.ret(new_data(R, data_bytes(R, obj)[loc: loc + n]))


@method("NSData", "isEqualToData:", "isEqual:")
def _data_eq(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other and R.is_kind(other, "NSData") and data_bytes(R, obj) == data_bytes(R, other) else 0)


@method("NSData", "hash")
def _data_hash(R, obj, sel):
    R.ret(hash(data_bytes(R, obj)[:80]) & 0x7FFFFFFFFFFFFFFF)


@method("NSData", "copy", "copyWithZone:")
def _data_copy(R, obj, sel):
    R.ret(new_data(R, data_bytes(R, obj)))


@method("NSData", "mutableCopy", "mutableCopyWithZone:")
def _data_mutable_copy(R, obj, sel):
    R.ret(new_data(R, data_bytes(R, obj), True))


@method("NSData", "writeToFile:atomically:", "writeToURL:atomically:", "writeToFile:options:error:",
        "writeToURL:options:error:")
def _data_write(R, obj, sel):
    path = url_path(R, R.x(2)) if "URL" in sel else py_str(R, R.x(2))
    try:
        host = _host(R, path)
        tmp = host + ".mactowin-tmp"
        with open(tmp, "wb") as f:
            f.write(data_bytes(R, obj))
        os.replace(tmp, host)
        R.ret(1)
    except OSError as e:
        if sel.endswith("error:"):
            _set_error(R, R.x(4), str(e), 512)
        R.ret(0)


@method("NSData", "base64EncodedStringWithOptions:")
def _data_b64(R, obj, sel):
    R.ret(new_string(R, base64.b64encode(data_bytes(R, obj)).decode()))


@method("NSData", "base64EncodedDataWithOptions:")
def _data_b64_data(R, obj, sel):
    R.ret(new_data(R, base64.b64encode(data_bytes(R, obj))))


@method("NSData", "initWithBase64EncodedString:options:", "initWithBase64EncodedData:options:")
def _data_from_b64(R, obj, sel):
    src = py_str(R, R.x(2)) if "String" in sel else data_bytes(R, R.x(2)).decode("ascii", "ignore")
    try:
        _store(R, obj, base64.b64decode(re.sub(r"\s", "", src) + "==="[: (4 - len(src) % 4) % 4]))
    except ValueError:
        return R.ret(0)
    R.ret(obj)


@method("NSData", "description", "debugDescription")
def _data_description(R, obj, sel):
    d = data_bytes(R, obj)
    R.ret(new_string(R, "{length = %d, bytes = 0x%s}" % (len(d), d[:32].hex())))


@method("NSData", "enumerateByteRangesUsingBlock:")
def _data_enumerate(R, obj, sel):
    st = R.state.get(obj)
    if not isinstance(st, DataState):
        st = _store(R, obj, data_bytes(R, obj))
    stop = R.m.libc.malloc_(8)
    R.m.write(stop, b"\0")
    call_block(R, R.x(2), st.ptr, 0, st.length, stop)


# --- NSMutableData
def _grow(R: Runtime, st: DataState, need: int) -> None:
    if need <= st.capacity:
        return
    cap = max(need, st.capacity * 2)
    ptr = R.m.libc.malloc_(cap)
    if st.length:
        R.m.write(ptr, R.m.read(st.ptr, st.length))
    st.ptr, st.capacity = ptr, cap      # (the old block is kept: pointers to it may still be read)


def _mstate(R: Runtime, obj: int) -> DataState:
    st = R.state.get(obj)
    if not isinstance(st, DataState):
        st = _store(R, obj, data_bytes(R, obj))
    return st


@classmethod_("NSMutableData", "dataWithCapacity:", "dataWithLength:")
def _mdata_ctor(R, cls, sel):
    R.ret(new_data(R, b"\0" * R.x(2) if sel == "dataWithLength:" else b"", True))


@method("NSMutableData", "initWithCapacity:", "initWithLength:")
def _mdata_init(R, obj, sel):
    _store(R, obj, b"\0" * R.x(2) if sel == "initWithLength:" else b"")
    R.ret(obj)


@method("NSMutableData", "appendBytes:length:")
def _mdata_append(R, obj, sel):
    st = _mstate(R, obj)
    n = R.x(3)
    _grow(R, st, st.length + n)
    if n:
        R.m.write(st.ptr + st.length, R.m.read(R.x(2), n))
    st.length += n


@method("NSMutableData", "appendData:")
def _mdata_append_data(R, obj, sel):
    st = _mstate(R, obj)
    d = data_bytes(R, R.x(2))
    _grow(R, st, st.length + len(d))
    if d:
        R.m.write(st.ptr + st.length, d)
    st.length += len(d)


@method("NSMutableData", "setLength:", "increaseLengthBy:")
def _mdata_set_length(R, obj, sel):
    st = _mstate(R, obj)
    n = R.x(2) if sel == "setLength:" else st.length + R.x(2)
    _grow(R, st, n)
    if n > st.length:
        R.m.write(st.ptr + st.length, b"\0" * (n - st.length))
    st.length = n


@method("NSMutableData", "replaceBytesInRange:withBytes:")
def _mdata_replace(R, obj, sel):
    st = _mstate(R, obj)
    loc, n = R.x(2), R.x(3)
    _grow(R, st, max(st.length, loc + n))
    R.m.write(st.ptr + loc, R.m.read(R.x(4), n))
    st.length = max(st.length, loc + n)


@method("NSMutableData", "setData:")
def _mdata_set(R, obj, sel):
    _store(R, obj, data_bytes(R, R.x(2)))


@method("NSMutableData", "resetBytesInRange:")
def _mdata_reset(R, obj, sel):
    st = _mstate(R, obj)
    R.m.write(st.ptr + R.x(2), b"\0" * R.x(3))


@method("NSString", "dataUsingEncoding:", "dataUsingEncoding:allowLossyConversion:")
def _string_data(R, obj, sel):
    from .foundation import _PY_ENCODINGS

    codec = _PY_ENCODINGS.get(R.x(2) & 0xFFFFFFFF, "utf-8")
    try:
        data = py_str(R, obj).encode(codec, "replace" if sel.endswith("Conversion:") else "strict")
    except UnicodeEncodeError:
        return R.ret(0)
    R.ret(new_data(R, data))


@method("NSString", "initWithData:encoding:")
def _string_from_data(R, obj, sel):
    from .foundation import _PY_ENCODINGS

    codec = _PY_ENCODINGS.get(R.x(3) & 0xFFFFFFFF, "utf-8")
    try:
        R.state[obj] = data_bytes(R, R.x(2)).decode(codec)
    except UnicodeDecodeError:
        return R.ret(0)
    R.ret(obj)


@classmethod_("NSString", "stringWithContentsOfFile:encoding:error:", "stringWithContentsOfFile:usedEncoding:error:",
              "stringWithContentsOfURL:encoding:error:", "stringWithContentsOfFile:")
def _string_from_file(R, cls, sel):
    path = url_path(R, R.x(2)) if "URL" in sel else py_str(R, R.x(2))
    data = _read_file(R, path)
    if data is None:
        if sel.endswith("error:"):
            _set_error(R, R.x(4), "The file couldn't be opened.", 260)
        return R.ret(0)
    R.ret(new_string(R, data.decode("utf-8", "replace")))


@method("NSString", "initWithContentsOfFile:encoding:error:", "initWithContentsOfURL:encoding:error:")
def _string_init_file(R, obj, sel):
    path = url_path(R, R.x(2)) if "URL" in sel else py_str(R, R.x(2))
    data = _read_file(R, path)
    if data is None:
        _set_error(R, R.x(4), "The file couldn't be opened.", 260)
        return R.ret(0)
    R.state[obj] = data.decode("utf-8", "replace")
    R.ret(obj)


@method("NSString", "writeToFile:atomically:encoding:error:", "writeToURL:atomically:encoding:error:",
        "writeToFile:atomically:")
def _string_write(R, obj, sel):
    path = url_path(R, R.x(2)) if "URL" in sel else py_str(R, R.x(2))
    try:
        with open(_host(R, path), "w", encoding="utf-8", newline="") as f:
            f.write(py_str(R, obj))
        R.ret(1)
    except OSError as e:
        if sel.endswith("error:"):
            _set_error(R, R.x(5), str(e), 512)
        R.ret(0)


# ======================================================================= NSFileManager

DIRECTORIES = {1: "Applications", 5: "Library", 9: "Documents", 12: "Desktop", 13: "Library/Caches",
               14: "Library/Application Support", 15: "Downloads", 17: "Movies", 18: "Music", 19: "Pictures",
               99: "Library/Caches/TemporaryItems"}


def home(R: Runtime) -> str:
    return R.m.env.get("HOME", "/Users/user")


@classmethod_("NSFileManager", "defaultManager")
def _fm_default(R, cls, sel):
    R.ret(R.data_cells.get("file_manager") or R.data_cells.setdefault("file_manager", R.alloc(R.by_addr[cls])))


def _path_arg(R: Runtime, obj: int) -> str:
    return url_path(R, obj) if obj and R.is_kind(obj, "NSURL") else py_str(R, obj)


@method("NSFileManager", "fileExistsAtPath:")
def _fm_exists(R, obj, sel):
    R.ret(1 if R.x(2) and os.path.exists(_host(R, py_str(R, R.x(2)))) else 0)


@method("NSFileManager", "fileExistsAtPath:isDirectory:")
def _fm_exists_dir(R, obj, sel):
    host = _host(R, py_str(R, R.x(2))) if R.x(2) else ""
    exists = bool(host) and os.path.exists(host)
    if R.x(3):
        R.m.write(R.x(3), b"\1" if exists and os.path.isdir(host) else b"\0")
    R.ret(1 if exists else 0)


@method("NSFileManager", "isReadableFileAtPath:", "isWritableFileAtPath:", "isExecutableFileAtPath:",
        "isDeletableFileAtPath:")
def _fm_access(R, obj, sel):
    host = _host(R, py_str(R, R.x(2)))
    mode = {"isReadableFileAtPath:": os.R_OK, "isWritableFileAtPath:": os.W_OK,
            "isExecutableFileAtPath:": os.X_OK, "isDeletableFileAtPath:": os.W_OK}[sel]
    R.ret(1 if os.path.exists(host) and os.access(host, mode) else 0)


def _listing(R: Runtime, guest: str):
    host = _host(R, guest)
    return sorted(os.listdir(host)) if os.path.isdir(host) else None


@method("NSFileManager", "contentsOfDirectoryAtPath:error:")
def _fm_list(R, obj, sel):
    names = _listing(R, py_str(R, R.x(2)))
    if names is None:
        _set_error(R, R.x(3), "The folder doesn't exist.", 260)
        return R.ret(0)
    R.ret(new_array(R, [new_string(R, n) for n in names]))


@method("NSFileManager", "contentsOfDirectoryAtURL:includingPropertiesForKeys:options:error:")
def _fm_list_url(R, obj, sel):
    base = url_path(R, R.x(2)).rstrip("/")
    names = _listing(R, base)
    if names is None:
        _set_error(R, R.x(5), "The folder doesn't exist.", 260)
        return R.ret(0)
    skip_hidden = bool(R.x(4) & 4)
    out = []
    for n in names:
        if skip_hidden and n.startswith("."):
            continue
        p = base + "/" + n
        out.append(new_url(R, file_url(p, os.path.isdir(_host(R, p)))))
    R.ret(new_array(R, out))


def _walk(R: Runtime, guest: str) -> List[str]:
    host = _host(R, guest)
    out = []
    for root, dirs, files in os.walk(host):
        dirs.sort()
        rel = os.path.relpath(root, host)
        for n in sorted(dirs) + sorted(files):
            out.append((n if rel == "." else os.path.join(rel, n)).replace(os.sep, "/"))
    return out


@method("NSFileManager", "subpathsOfDirectoryAtPath:error:", "subpathsAtPath:")
def _fm_subpaths(R, obj, sel):
    R.ret(new_array(R, [new_string(R, p) for p in _walk(R, py_str(R, R.x(2)))]))


@method("NSFileManager", "enumeratorAtPath:")
def _fm_enum(R, obj, sel):
    R.ret(new_enumerator(R, [new_string(R, p) for p in _walk(R, py_str(R, R.x(2)))]))


@method("NSFileManager", "enumeratorAtURL:includingPropertiesForKeys:options:errorHandler:")
def _fm_enum_url(R, obj, sel):
    base = url_path(R, R.x(2)).rstrip("/")
    R.ret(new_enumerator(R, [new_url(R, file_url(base + "/" + p, os.path.isdir(_host(R, base + "/" + p))))
                             for p in _walk(R, base)]))


@method("NSFileManager", "createDirectoryAtPath:withIntermediateDirectories:attributes:error:",
        "createDirectoryAtURL:withIntermediateDirectories:attributes:error:")
def _fm_mkdir(R, obj, sel):
    host = _host(R, _path_arg(R, R.x(2)))
    try:
        if R.x(3) & 0xFF:
            os.makedirs(host, exist_ok=True)
        else:
            os.mkdir(host)
        R.ret(1)
    except OSError as e:
        _set_error(R, R.x(5), str(e), 516 if isinstance(e, FileExistsError) else 512)
        R.ret(0)


@method("NSFileManager", "createFileAtPath:contents:attributes:")
def _fm_create_file(R, obj, sel):
    try:
        with open(_host(R, py_str(R, R.x(2))), "wb") as f:
            f.write(data_bytes(R, R.x(3)) if R.x(3) else b"")
        R.ret(1)
    except OSError:
        R.ret(0)


@method("NSFileManager", "contentsAtPath:")
def _fm_contents(R, obj, sel):
    data = _read_file(R, py_str(R, R.x(2)))
    R.ret(new_data(R, data) if data is not None else 0)


@method("NSFileManager", "removeItemAtPath:error:", "removeItemAtURL:error:", "trashItemAtURL:resultingItemURL:error:")
def _fm_remove(R, obj, sel):
    host = _host(R, _path_arg(R, R.x(2)))
    err_ptr = R.x(4) if sel.startswith("trash") else R.x(3)
    try:
        if os.path.isdir(host) and not os.path.islink(host):
            shutil.rmtree(host)
        else:
            os.remove(host)
        R.ret(1)
    except OSError as e:
        _set_error(R, err_ptr, str(e), 4)
        R.ret(0)


@method("NSFileManager", "moveItemAtPath:toPath:error:", "moveItemAtURL:toURL:error:",
        "copyItemAtPath:toPath:error:", "copyItemAtURL:toURL:error:")
def _fm_move_copy(R, obj, sel):
    src, dst = _host(R, _path_arg(R, R.x(2))), _host(R, _path_arg(R, R.x(3)))
    try:
        if os.path.exists(dst):
            raise FileExistsError(f"{dst} exists")
        if sel.startswith("move"):
            shutil.move(src, dst)
        elif os.path.isdir(src):
            shutil.copytree(src, dst, symlinks=True)
        else:
            shutil.copy2(src, dst)
        R.ret(1)
    except OSError as e:
        _set_error(R, R.x(4), str(e), 516 if isinstance(e, FileExistsError) else 4)
        R.ret(0)


@method("NSFileManager", "attributesOfItemAtPath:error:")
def _fm_attributes(R, obj, sel):
    host = _host(R, py_str(R, R.x(2)))
    try:
        st = os.lstat(host)
    except OSError as e:
        _set_error(R, R.x(3), str(e), 260)
        return R.ret(0)
    kind = ("NSFileTypeDirectory" if stat.S_ISDIR(st.st_mode) else "NSFileTypeSymbolicLink"
            if stat.S_ISLNK(st.st_mode) else "NSFileTypeRegular")
    d = R.alloc(R.host("NSDictionary"))
    entries = {"NSFileSize": new_number(R, st.st_size), "NSFileType": new_string(R, kind),
               "NSFileModificationDate": _date(R, st.st_mtime), "NSFileCreationDate": _date(R, st.st_ctime),
               "NSFilePosixPermissions": new_number(R, st.st_mode & 0o7777)}
    R.state[d] = {}
    for k, v in entries.items():
        key = new_string(R, k)
        R.state[d][py_value(R, key)] = (key, v)
    R.ret(d)


@method("NSFileManager", "setAttributes:ofItemAtPath:error:")
def _fm_set_attributes(R, obj, sel):
    R.ret(1)


@method("NSFileManager", "currentDirectoryPath")
def _fm_cwd(R, obj, sel):
    R.ret(new_string(R, _guest(os.getcwd())))


@method("NSFileManager", "changeCurrentDirectoryPath:")
def _fm_chdir(R, obj, sel):
    try:
        os.chdir(_host(R, py_str(R, R.x(2))))
        R.ret(1)
    except OSError:
        R.ret(0)


@method("NSFileManager", "homeDirectoryForCurrentUser")
def _fm_home(R, obj, sel):
    R.ret(new_url(R, file_url(home(R), True)))


@method("NSFileManager", "temporaryDirectory")
def _fm_tmp(R, obj, sel):
    R.ret(new_url(R, file_url(R.m.env.get("TMPDIR", "/tmp"), True)))


def _known_dir(R: Runtime, which: int, create: bool = False) -> str:
    sub = DIRECTORIES.get(which, "")
    path = home(R) + ("/" + sub if sub else "")
    if create:
        os.makedirs(_host(R, path), exist_ok=True)
    return path


@method("NSFileManager", "URLsForDirectory:inDomains:")
def _fm_urls_for(R, obj, sel):
    from .foundation import search_paths

    paths = search_paths(R, R.x(2) & 0xFFFFFFFF, R.x(3) & 0xFFFF)
    R.ret(new_array(R, [new_url(R, file_url(p, True)) for p in paths]))


@method("NSFileManager", "URLForDirectory:inDomain:appropriateForURL:create:error:")
def _fm_url_for(R, obj, sel):
    R.ret(new_url(R, file_url(_known_dir(R, R.x(2) & 0xFFFFFFFF, bool(R.x(5) & 0xFF)), True)))


@method("NSFileManager", "displayNameAtPath:")
def _fm_display_name(R, obj, sel):
    name = py_str(R, R.x(2)).rstrip("/").rsplit("/", 1)[-1]
    R.ret(new_string(R, name[:-4] if name.endswith(".app") else name))


@method("NSFileManager", "fileSystemRepresentationWithPath:")
def _fm_fsrep(R, obj, sel):
    p = py_str(R, R.x(2)).encode()
    buf = R.m.libc.malloc_(len(p) + 1)
    R.m.write(buf, p + b"\0")
    R.ret(buf)


@method("NSFileManager", "contentsEqualAtPath:andPath:")
def _fm_equal(R, obj, sel):
    a, b = _read_file(R, py_str(R, R.x(2))), _read_file(R, py_str(R, R.x(3)))
    R.ret(1 if a is not None and a == b else 0)


@method("NSFileManager", "ubiquityIdentityToken", "URLForUbiquityContainerIdentifier:", "delegate")
def _fm_none(R, obj, sel):
    R.ret(0)


@method("NSFileManager", "setDelegate:")
def _fm_set_delegate(R, obj, sel):
    pass


@method("NSFileManager", "createSymbolicLinkAtPath:withDestinationPath:error:")
def _fm_symlink(R, obj, sel):
    try:
        os.symlink(py_str(R, R.x(3)), _host(R, py_str(R, R.x(2))))
        R.ret(1)
    except OSError as e:
        _set_error(R, R.x(4), str(e))
        R.ret(0)


@method("NSString", "stringByResolvingSymlinksInPath", "stringByStandardizingPath")
def _string_resolve(R, obj, sel):
    p = py_str(R, obj)
    parts = []
    for c in p.split("/"):
        if c == "..":
            if parts and parts[-1]:
                parts.pop()
        elif c != ".":
            parts.append(c)
    R.ret(new_string(R, "/".join(parts) or "/"))


@method("NSString", "pathComponents")
def _string_path_components(R, obj, sel):
    p = py_str(R, obj)
    parts = (["/"] if p.startswith("/") else []) + [c for c in p.split("/") if c]
    if p.endswith("/") and len(p) > 1:
        parts.append("/")
    R.ret(new_array(R, [new_string(R, c) for c in parts]))


@classmethod_("NSString", "pathWithComponents:")
def _string_with_components(R, cls, sel):
    parts = [py_str(R, c) for c in R.state.get(R.x(2), [])]
    p = "/".join(parts)
    R.ret(new_string(R, p.replace("//", "/")))


@method("NSString", "stringByDeletingPathExtension")
def _string_drop_ext(R, obj, sel):
    p = py_str(R, obj)
    head, _, last = p.rpartition("/")
    if "." in last.strip("."):
        last = last.rsplit(".", 1)[0]
    R.ret(new_string(R, (head + "/" if head or p.startswith("/") else "") + last))


@method("NSString", "stringByAppendingPathExtension:")
def _string_add_ext(R, obj, sel):
    R.ret(new_string(R, py_str(R, obj).rstrip("/") + "." + py_str(R, R.x(2))))


@method("NSString", "stringByAbbreviatingWithTildeInPath")
def _string_tilde(R, obj, sel):
    p, h = py_str(R, obj), home(R)
    R.ret(new_string(R, "~" + p[len(h):] if p.startswith(h) else p))


@method("NSString", "isAbsolutePath")
def _string_abs(R, obj, sel):
    R.ret(1 if py_str(R, obj).startswith(("/", "~")) else 0)


@method("NSString", "fileSystemRepresentation")
def _string_fsrep(R, obj, sel):
    p = py_str(R, obj).encode()
    buf = R.m.libc.malloc_(len(p) + 1)
    R.m.write(buf, p + b"\0")
    R.ret(buf)


# ======================================================================= NSCharacterSet

Pred = Callable[[str], bool]

_URL_ALLOWED = {
    "URLQueryAllowedCharacterSet": "!$&'()*+,-./0123456789:;=?@ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz~",
    "URLPathAllowedCharacterSet": "!$&'()*+,-./0123456789:=@ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz~",
    "URLHostAllowedCharacterSet": "!$&'()*+,-.0123456789:;=ABCDEFGHIJKLMNOPQRSTUVWXYZ[]_abcdefghijklmnopqrstuvwxyz~",
    "URLFragmentAllowedCharacterSet": "!$&'()*+,-./0123456789:;=?@ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz~",
    "URLUserAllowedCharacterSet": "!$&'()*+,-.0123456789;=ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz~",
    "URLPasswordAllowedCharacterSet": "!$&'()*+,-.0123456789;=ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijklmnopqrstuvwxyz~",
}

_STANDARD: Dict[str, Pred] = {
    "whitespaceCharacterSet": lambda c: c in " \t" or unicodedata.category(c) == "Zs",
    "whitespaceAndNewlineCharacterSet": lambda c: c.isspace() or unicodedata.category(c) in ("Zs", "Zl", "Zp"),
    "newlineCharacterSet": lambda c: c in "\n\r\x0b\x0c\x85\u2028\u2029",
    "alphanumericCharacterSet": lambda c: unicodedata.category(c)[0] in "LMN",
    "letterCharacterSet": lambda c: unicodedata.category(c)[0] in "LM",
    "lowercaseLetterCharacterSet": lambda c: unicodedata.category(c) == "Ll",
    "uppercaseLetterCharacterSet": lambda c: unicodedata.category(c) in ("Lu", "Lt"),
    "capitalizedLetterCharacterSet": lambda c: unicodedata.category(c) == "Lt",
    "decimalDigitCharacterSet": lambda c: unicodedata.category(c) == "Nd",
    "punctuationCharacterSet": lambda c: unicodedata.category(c)[0] == "P",
    "symbolCharacterSet": lambda c: unicodedata.category(c)[0] == "S",
    "controlCharacterSet": lambda c: unicodedata.category(c) in ("Cc", "Cf"),
    "nonBaseCharacterSet": lambda c: unicodedata.category(c)[0] == "M",
    "illegalCharacterSet": lambda c: unicodedata.category(c) == "Cn",
}
for _k, _chars in _URL_ALLOWED.items():
    _STANDARD[_k] = (lambda s: (lambda c: c in s))(frozenset(_chars))


def new_charset(R: Runtime, pred: Pred, mutable: bool = False) -> int:
    obj = R.alloc(R.host("NSMutableCharacterSet" if mutable else "NSCharacterSet"))
    R.state[obj] = pred
    return obj


def charset(R: Runtime, obj: int) -> Pred:
    p = R.state.get(obj)
    if callable(p):
        return p
    if obj and R.class_of(obj).guest and R.responds(obj, "characterIsMember:"):
        return lambda c: bool(ord(c) < 0x10000 and R.send(obj, "characterIsMember:", ord(c)) & 0xFF)
    return lambda c: False


for _name in _STANDARD:
    def _std_set(R, cls, sel, name=_name):
        mutable = R.by_addr[cls].name == "NSMutableCharacterSet"
        if not mutable:
            cache = R.data_cells.setdefault("charsets", {})
            if name not in cache:
                cache[name] = new_charset(R, _STANDARD[name])
            return R.ret(cache[name])
        R.ret(new_charset(R, _STANDARD[name], True))
    classmethod_("NSCharacterSet", _name)(_std_set)


@classmethod_("NSCharacterSet", "characterSetWithCharactersInString:")
def _cs_with_string(R, cls, sel):
    chars = frozenset(py_str(R, R.x(2)))
    R.ret(new_charset(R, lambda c: c in chars, R.by_addr[cls].name == "NSMutableCharacterSet"))


@classmethod_("NSCharacterSet", "characterSetWithRange:")
def _cs_with_range(R, cls, sel):
    lo, n = R.x(2), R.x(3)
    R.ret(new_charset(R, lambda c: lo <= ord(c) < lo + n, R.by_addr[cls].name == "NSMutableCharacterSet"))


@method("NSCharacterSet", "init")
def _cs_init(R, obj, sel):
    R.state[obj] = lambda c: False
    R.ret(obj)


@method("NSCharacterSet", "characterIsMember:", "longCharacterIsMember:")
def _cs_member(R, obj, sel):
    v = R.x(2) & (0xFFFF if sel == "characterIsMember:" else 0x1FFFFF)
    try:
        R.ret(1 if charset(R, obj)(chr(v)) else 0)
    except ValueError:
        R.ret(0)


@method("NSCharacterSet", "invertedSet")
def _cs_inverted(R, obj, sel):
    p = charset(R, obj)
    R.ret(new_charset(R, lambda c: not p(c)))


@method("NSCharacterSet", "copy", "copyWithZone:")
def _cs_copy(R, obj, sel):
    R.ret(new_charset(R, charset(R, obj)))


@method("NSCharacterSet", "mutableCopy", "mutableCopyWithZone:")
def _cs_mutable_copy(R, obj, sel):
    R.ret(new_charset(R, charset(R, obj), True))


@method("NSMutableCharacterSet", "addCharactersInString:", "removeCharactersInString:")
def _mcs_chars(R, obj, sel):
    p, chars = charset(R, obj), frozenset(py_str(R, R.x(2)))
    R.state[obj] = (lambda c: p(c) or c in chars) if sel.startswith("add") else (lambda c: p(c) and c not in chars)


@method("NSMutableCharacterSet", "addCharactersInRange:", "removeCharactersInRange:")
def _mcs_range(R, obj, sel):
    p, lo, n = charset(R, obj), R.x(2), R.x(3)
    inside = lambda c: lo <= ord(c) < lo + n  # noqa: E731
    R.state[obj] = (lambda c: p(c) or inside(c)) if sel.startswith("add") else (lambda c: p(c) and not inside(c))


@method("NSMutableCharacterSet", "formUnionWithCharacterSet:", "formIntersectionWithCharacterSet:")
def _mcs_combine(R, obj, sel):
    p, q = charset(R, obj), charset(R, R.x(2))
    R.state[obj] = (lambda c: p(c) or q(c)) if "Union" in sel else (lambda c: p(c) and q(c))


@method("NSMutableCharacterSet", "invert")
def _mcs_invert(R, obj, sel):
    p = charset(R, obj)
    R.state[obj] = lambda c: not p(c)


def _bmp_bits(p) -> bytes:
    """The 8192-byte bitmap of a set's Basic Multilingual Plane members (bitmapRepresentation's first plane)."""
    out = bytearray(8192)
    for cp in range(0x10000):
        if 0xD800 <= cp <= 0xDFFF:
            continue
        if p(chr(cp)):
            out[cp >> 3] |= 1 << (cp & 7)
    return bytes(out)


@method("NSCharacterSet", "isSupersetOfSet:")
def _cs_superset(R, obj, sel):
    p, q = charset(R, obj), charset(R, R.x(2))
    for cp in range(0x10000):
        if 0xD800 <= cp <= 0xDFFF:
            continue
        c = chr(cp)
        if q(c) and not p(c):
            return R.ret(0)
    R.ret(1)


@method("NSCharacterSet", "hasMemberInPlane:")
def _cs_has_plane(R, obj, sel):
    p, plane = charset(R, obj), R.x(2) & 0xFF
    base = plane << 16
    step = 1 if plane == 0 else 7
    R.ret(1 if any(p(chr(base + i)) for i in range(0, 0x10000, step)
                   if not 0xD800 <= base + i <= 0xDFFF and base + i < 0x110000) else 0)


@method("NSCharacterSet", "bitmapRepresentation")
def _cs_bitmap(R, obj, sel):
    R.ret(new_data(R, _bmp_bits(charset(R, obj))))


@classmethod_("NSCharacterSet", "characterSetWithBitmapRepresentation:")
def _cs_from_bitmap(R, cls, sel):
    bits = data_bytes(R, R.x(2))[:8192]
    R.ret(new_charset(R, lambda c: ord(c) < len(bits) * 8 and bool(bits[ord(c) >> 3] & (1 << (ord(c) & 7))),
                      R.by_addr[cls].name == "NSMutableCharacterSet"))


@method("NSCharacterSet", "isEqual:")
def _cs_equal(R, obj, sel):
    other = R.x(2)
    if other == obj:
        return R.ret(1)
    if not other or not R.is_kind(other, "NSCharacterSet"):
        return R.ret(0)
    R.ret(1 if _bmp_bits(charset(R, obj)) == _bmp_bits(charset(R, other)) else 0)


@method("NSCharacterSet", "hash")
def _cs_hash(R, obj, sel):
    R.ret(0x4353)


def _u16_index(s: str, i: int) -> int:
    """The UTF-16 index of character index i."""
    return len(s[:i].encode("utf-16-le")) // 2


@method("NSString", "rangeOfCharacterFromSet:", "rangeOfCharacterFromSet:options:",
        "rangeOfCharacterFromSet:options:range:")
def _string_range_of_set(R, obj, sel):
    s, p = py_str(R, obj), charset(R, R.x(2))
    backwards = sel != "rangeOfCharacterFromSet:" and bool(R.x(3) & 4)
    idx = range(len(s) - 1, -1, -1) if backwards else range(len(s))
    for i in idx:
        if p(s[i]):
            return _ret_range(R, _u16_index(s, i), len(s[i].encode("utf-16-le")) // 2)
    _ret_range(R, NSNotFound, 0)


@method("NSString", "componentsSeparatedByCharactersInSet:")
def _string_split_set(R, obj, sel):
    s, p = py_str(R, obj), charset(R, R.x(2))
    parts, cur = [], []
    for c in s:
        if p(c):
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
    parts.append("".join(cur))
    R.ret(new_array(R, [new_string(R, x) for x in parts]))


@method("NSString", "stringByTrimmingCharactersInSet:")
def _string_trim_set(R, obj, sel):
    s, p = py_str(R, obj), charset(R, R.x(2))
    a, b = 0, len(s)
    while a < b and p(s[a]):
        a += 1
    while b > a and p(s[b - 1]):
        b -= 1
    R.ret(new_string(R, s[a:b]))


@method("NSString", "stringByAddingPercentEncodingWithAllowedCharacters:")
def _string_percent_encode(R, obj, sel):
    s, p = py_str(R, obj), charset(R, R.x(2))
    out = []
    for c in s:
        if p(c):
            out.append(c)
        else:
            out.extend("%%%02X" % b for b in c.encode("utf-8"))
    R.ret(new_string(R, "".join(out)))


@method("NSString", "stringByRemovingPercentEncoding")
def _string_percent_decode(R, obj, sel):
    try:
        R.ret(new_string(R, urllib.parse.unquote(py_str(R, obj), errors="strict")))
    except UnicodeDecodeError:
        R.ret(0)


@method("NSString", "stringByAddingPercentEscapesUsingEncoding:")
def _string_percent_escapes(R, obj, sel):
    R.ret(new_string(R, urllib.parse.quote(py_str(R, obj), safe="!$&'()*+,-./:;=?@_~#")))


# ======================================================================= NSValue

@classmethod_("NSValue", "valueWithNonretainedObject:", "valueWithPointer:")
def _value_ptr(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = ("ptr", R.x(2))
    R.ret(obj)


@method("NSValue", "nonretainedObjectValue", "pointerValue")
def _value_get_ptr(R, obj, sel):
    st = R.state.get(obj)
    R.ret(st[1] if isinstance(st, tuple) and st and st[0] == "ptr" else 0)


_GEOMETRY = {"Rect": 4, "Point": 2, "Size": 2, "Range": 2, "EdgeInsets": 4, "CGRect": 4, "CGPoint": 2, "CGSize": 2}


def _value_geometry(kind: str):
    n = _GEOMETRY[kind]

    def ctor(R, cls, sel):
        obj = R.alloc(R.by_addr[cls])
        vals = (tuple(R.x(2 + i) for i in range(n)) if kind == "Range"
                else tuple(R.d(i) for i in range(n)))
        R.state[obj] = (kind, vals)
        R.ret(obj)

    def getter(R, obj, sel):
        st = R.state.get(obj)
        vals = st[1] if isinstance(st, tuple) and len(st) == 2 and st[0] == kind else (0,) * n
        if kind == "Range":
            _ret_range(R, vals[0], vals[1])
        else:
            R.ret_d(*vals)
    return ctor, getter


for _kind in ("Rect", "Point", "Size", "Range", "EdgeInsets"):
    _ctor, _getter = _value_geometry(_kind)
    classmethod_("NSValue", f"valueWith{_kind}:")(_ctor)
    method("NSValue", f"{_kind[0].lower()}{_kind[1:]}Value")(_getter)
for _kind in ("CGRect", "CGPoint", "CGSize"):
    _ctor, _getter = _value_geometry(_kind)
    classmethod_("NSValue", f"valueWith{_kind}:")(_ctor)
    method("NSValue", f"{_kind}Value")(_getter)


@method("NSValue", "isEqual:", "isEqualToValue:")
def _value_eq(R, obj, sel):
    other = R.x(2)
    R.ret(1 if other == obj or (other and R.state.get(obj) is not None and R.state.get(obj) == R.state.get(other)) else 0)


@method("NSValue", "hash")
def _value_hash(R, obj, sel):
    R.ret(hash(R.state.get(obj)) & 0x7FFFFFFFFFFFFFFF)


# ======================================================================= NSMapTable, NSHashTable

def _table_new(R: Runtime, cls) -> int:
    obj = R.alloc(cls)
    R.state[obj] = {}
    return obj


@classmethod_("NSMapTable", "strongToStrongObjectsMapTable", "weakToStrongObjectsMapTable",
              "strongToWeakObjectsMapTable", "weakToWeakObjectsMapTable", "mapTableWithKeyOptions:valueOptions:",
              "mapTableWithStrongToStrongObjects", "mapTableWithWeakToStrongObjects", "mapTableWithStrongToWeakObjects")
def _map_new(R, cls, sel):
    R.ret(_table_new(R, R.by_addr[cls]))


@method("NSMapTable", "initWithKeyOptions:valueOptions:capacity:", "init")
def _map_init(R, obj, sel):
    R.state[obj] = {}
    R.ret(obj)


@method("NSMapTable", "objectForKey:")
def _map_get(R, obj, sel):
    hit = _dict(R, obj).get(py_value(R, R.x(2)))
    R.ret(hit[1] if hit else 0)


@method("NSMapTable", "setObject:forKey:")
def _map_set(R, obj, sel):
    if R.x(3):
        if R.x(2):
            _dict(R, obj)[py_value(R, R.x(3))] = (R.x(3), R.x(2))
        else:
            _dict(R, obj).pop(py_value(R, R.x(3)), None)


@method("NSMapTable", "removeObjectForKey:")
def _map_remove(R, obj, sel):
    _dict(R, obj).pop(py_value(R, R.x(2)), None)


@method("NSMapTable", "removeAllObjects")
def _map_clear(R, obj, sel):
    _dict(R, obj).clear()


@method("NSMapTable", "count")
def _map_count(R, obj, sel):
    R.ret(len(_dict(R, obj)))


@method("NSMapTable", "keyEnumerator")
def _map_keys(R, obj, sel):
    R.ret(new_enumerator(R, [k for k, _v in _dict(R, obj).values()]))


@method("NSMapTable", "objectEnumerator")
def _map_values(R, obj, sel):
    R.ret(new_enumerator(R, [v for _k, v in _dict(R, obj).values()]))


@method("NSMapTable", "dictionaryRepresentation")
def _map_dict(R, obj, sel):
    d = R.alloc(R.host("NSDictionary"))
    R.state[d] = dict(_dict(R, obj))
    R.ret(d)


@method("NSMapTable", "countByEnumeratingWithState:objects:count:")
def _map_fast(R, obj, sel):
    fast_enumerate(R, [k for k, _v in _dict(R, obj).values()], R.x(2), R.x(3), R.x(4))


@classmethod_("NSHashTable", "weakObjectsHashTable", "hashTableWithOptions:", "hashTableWithWeakObjects")
def _hash_new(R, cls, sel):
    R.ret(_table_new(R, R.by_addr[cls]))


@method("NSHashTable", "initWithOptions:capacity:", "init")
def _hash_init(R, obj, sel):
    R.state[obj] = {}
    R.ret(obj)


@method("NSHashTable", "addObject:")
def _hash_add(R, obj, sel):
    if R.x(2):
        _dict(R, obj)[py_value(R, R.x(2))] = (R.x(2), R.x(2))


@method("NSHashTable", "removeObject:")
def _hash_remove(R, obj, sel):
    _dict(R, obj).pop(py_value(R, R.x(2)), None)


@method("NSHashTable", "containsObject:", "member:")
def _hash_contains(R, obj, sel):
    hit = _dict(R, obj).get(py_value(R, R.x(2)))
    R.ret((1 if sel == "containsObject:" else hit[0]) if hit else 0)


@method("NSHashTable", "allObjects")
def _hash_all(R, obj, sel):
    R.ret(new_array(R, [k for k, _v in _dict(R, obj).values()]))


@method("NSHashTable", "anyObject")
def _hash_any(R, obj, sel):
    R.ret(next((k for k, _v in _dict(R, obj).values()), 0))


@method("NSHashTable", "count")
def _hash_count(R, obj, sel):
    R.ret(len(_dict(R, obj)))


@method("NSHashTable", "removeAllObjects")
def _hash_clear(R, obj, sel):
    _dict(R, obj).clear()


@method("NSHashTable", "countByEnumeratingWithState:objects:count:", "objectEnumerator")
def _hash_fast(R, obj, sel):
    items = [k for k, _v in _dict(R, obj).values()]
    if sel == "objectEnumerator":
        return R.ret(new_enumerator(R, items))
    fast_enumerate(R, items, R.x(2), R.x(3), R.x(4))


# ======================================================================= key-value coding and observing

def split_types(enc: str) -> List[str]:
    """An Objective-C type encoding's types: "v24@0:8q16" -> ["v", "@", ":", "q"]."""
    out, i = [], 0
    while i < len(enc):
        j = i
        while j < len(enc) and enc[j] in "rnNoORVA":
            j += 1                                   # qualifiers (const, in, out, ...)
        start = j
        if j < len(enc) and enc[j] in "{([":
            close = {"{": "}", "(": ")", "[": "]"}[enc[j]]
            depth = 0
            while j < len(enc):
                depth += enc[j] == enc[start]
                depth -= enc[j] == close
                j += 1
                if depth == 0:
                    break
        elif j < len(enc) and enc[j] == "^":
            j += 1
            while j < len(enc) and enc[j] == "^":
                j += 1
            if j < len(enc) and enc[j] in "{([":
                rest = split_types(enc[j:])
                j += len(rest[0]) if rest else 1
            else:
                j += 1
        elif j < len(enc) and enc[j] == "@":
            j += 1
            if j < len(enc) and enc[j] == '"':
                j = enc.index('"', j + 1) + 1
            elif j < len(enc) and enc[j] == "?":
                j += 1
        else:
            j += 1
        out.append(enc[start:j])
        while j < len(enc) and (enc[j].isdigit() or enc[j] == "-"):
            j += 1
        i = j
    return out


_INT_KINDS = {"c": (1, True), "C": (1, False), "B": (1, False), "s": (2, True), "S": (2, False), "i": (4, True),
              "I": (4, False), "l": (8, True), "L": (8, False), "q": (8, True), "Q": (8, False)}


def box_scalar(R: Runtime, t: str, raw: int, fraw: float = 0.0) -> int:
    """An NSNumber for a scalar of type t (raw: x0, fraw: d0), as key-value coding boxes it."""
    if t in ("d", "f"):
        if t == "f":
            fraw = struct.unpack("<f", struct.pack("<d", fraw)[:4])[0]
        return new_number(R, fraw, t)
    size, signed_ = _INT_KINDS[t]
    v = raw & ((1 << (8 * size)) - 1)
    if signed_ and v >> (8 * size - 1):
        v -= 1 << (8 * size)
    return new_number(R, v, "c" if t == "B" else t)


def _is_scalar(t: Optional[str]) -> bool:
    return bool(t) and (t in _INT_KINDS or t in ("d", "f"))


def _kvc_get(R: Runtime, obj: int, key: str) -> int:
    if not obj or not key:
        return 0
    c = R.class_of(obj)
    for sel in (key, "get" + key[:1].upper() + key[1:], "is" + key[:1].upper() + key[1:]):
        if R.responds(obj, sel):
            types = R.method_types(c, sel)
            t = split_types(types)[0] if types else None
            if _is_scalar(t):
                if t in ("d", "f"):
                    return box_scalar(R, t, 0, R.send(obj, sel, float_result=True))
                return box_scalar(R, t, R.send(obj, sel))
            return R.send(obj, sel)
    k = c
    while k is not None:
        for ivar in ("_" + key, key, "_is" + key[:1].upper() + key[1:], "is" + key[:1].upper() + key[1:]):
            if ivar in k.ivars:
                t = R.ivar_type(k, ivar)
                raw = R.m.u64(obj + k.ivars[ivar])
                if _is_scalar(t):
                    return box_scalar(R, t, raw, struct.unpack("<d", struct.pack("<Q", raw))[0] if t == "d" else
                                      struct.unpack("<f", struct.pack("<Q", raw)[:4])[0])
                return raw
        k = k.superclass
    return R.state.get(("outlets", obj), {}).get(key, 0)      # (host objects keep outlets here)


def _kvc_set_scalar(R: Runtime, obj: int, key: str, value: int) -> bool:
    """setValue:forKey: for a scalar property: unbox the NSNumber into the setter or ivar."""
    c = R.class_of(obj)
    setter = "set" + key[:1].upper() + key[1:] + ":"
    if R.responds(obj, setter):
        types = R.method_types(c, setter)
        parts = split_types(types) if types else []
        t = parts[3] if len(parts) > 3 else None
        if not _is_scalar(t):
            return False
        if t in ("d", "f"):
            R.send(obj, setter, fargs=(R.send(value, "doubleValue", float_result=True) if value else 0.0,))
        else:
            R.send(obj, setter, (R.send(value, "longLongValue") if value else 0) & 0xFFFFFFFFFFFFFFFF)
        return True
    k = c
    while k is not None:
        for ivar in (key, "_" + key, "is" + key[:1].upper() + key[1:], "_is" + key[:1].upper() + key[1:]):
            if ivar in k.ivars:
                t = R.ivar_type(k, ivar)
                if not _is_scalar(t):
                    return False
                addr = obj + k.ivars[ivar]
                if t in ("d", "f"):
                    f = R.send(value, "doubleValue", float_result=True) if value else 0.0
                    R.m.write(addr, struct.pack("<d" if t == "d" else "<f", f))
                else:
                    v = R.send(value, "longLongValue") if value else 0
                    size = _INT_KINDS[t][0]
                    R.m.write(addr, (v & ((1 << (8 * size)) - 1)).to_bytes(size, "little"))
                return True
        k = k.superclass
    return False


@method("NSObject", "valueForKey:")
def _nsobject_value_for_key(R, obj, sel):
    R.ret(_kvc_get(R, obj, py_str(R, R.x(2))))


@method("NSObject", "valueForKeyPath:")
def _nsobject_value_for_key_path(R, obj, sel):
    cur = obj
    for part in py_str(R, R.x(2)).split("."):
        if not cur:
            break
        cur = R.send(cur, "valueForKey:", new_string(R, part))
    R.ret(cur)


@method("NSObject", "setValue:forKey:")
def _nsobject_set_value(R, obj, sel):
    from .nib import set_outlet

    key = py_str(R, R.x(3))
    keyobj, value = R.x(3), R.x(2)
    R.send(obj, "willChangeValueForKey:", keyobj)
    if not _kvc_set_scalar(R, obj, key, value):
        set_outlet(R, obj, key, value)
    R.send(obj, "didChangeValueForKey:", keyobj)


@method("NSObject", "setValue:forKeyPath:")
def _nsobject_set_value_path(R, obj, sel):
    parts = py_str(R, R.x(3)).split(".")
    cur = obj
    for part in parts[:-1]:
        cur = R.send(cur, "valueForKey:", new_string(R, part)) if cur else 0
    if cur:
        R.send(cur, "setValue:forKey:", R.x(2), new_string(R, parts[-1]))


@method("NSObject", "setValuesForKeysWithDictionary:")
def _nsobject_set_values(R, obj, sel):
    for key, value in list(_dict(R, R.x(2)).values()):
        R.send(obj, "setValue:forKey:", value, key)


@method("NSObject", "dictionaryWithValuesForKeys:")
def _nsobject_values_for_keys(R, obj, sel):
    d = R.alloc(R.host("NSMutableDictionary"))
    R.state[d] = {}
    for key in R.state.get(R.x(2), []):
        R.state[d][py_value(R, key)] = (key, R.send(obj, "valueForKey:", key))
    R.ret(d)


def _observers(R: Runtime) -> dict:
    return R.data_cells.setdefault("kvo", {})


def _kvo_wrap_setter(R: Runtime, obj: int, key: str) -> None:
    """Automatic notification: an observed key's setter (the program's own, usually synthesized) is
    wrapped so a plain `obj.key = v` sends will/didChangeValueForKey: as Foundation's isa-swizzled
    subclass would. Unobserved instances pass straight through."""
    setter = "set" + key[:1].upper() + key[1:] + ":"
    c = R.class_of(obj)
    orig = R.lookup(c, setter)
    if orig is None or getattr(orig[1], "kvo_wrapper", False):
        return
    if not R.send(c.addr, "automaticallyNotifiesObserversForKey:", new_string(R, key)):
        return

    def wrapper(R, obj, sel, orig=orig, key=key):
        m = R.m
        xs, ds = tuple(m.x(i) for i in range(8)), tuple(m.d(i) for i in range(8))
        observed = bool(_observers(R).get((obj, key)))
        if observed:
            R.send(obj, "willChangeValueForKey:", new_string(R, key))
        if orig[0] == "guest":
            m.call_with_floats(orig[1], xs, ds)
        else:
            orig[1](R, obj, sel)
        if observed:
            R.send(obj, "didChangeValueForKey:", new_string(R, key))

    wrapper.kvo_wrapper = True
    c.methods[setter] = ("host", wrapper)
    R.cache.clear()


@method("NSObject", "addObserver:forKeyPath:options:context:")
def _kvo_add(R, obj, sel):
    key = py_str(R, R.x(3))
    _observers(R).setdefault((obj, key), []).append((R.x(2), R.x(4), R.x(5)))
    if "." not in key:
        _kvo_wrap_setter(R, obj, key)
    if R.x(4) & 4:                                    # NSKeyValueObservingOptionInitial
        _kvo_notify(R, obj, key, [(R.x(2), R.x(4), R.x(5))])


@method("NSObject", "removeObserver:forKeyPath:", "removeObserver:forKeyPath:context:")
def _kvo_remove(R, obj, sel):
    key = py_str(R, R.x(3))
    lst = _observers(R).get((obj, key), [])
    _observers(R)[(obj, key)] = [o for o in lst if o[0] != R.x(2)]


def _kvo_notify(R: Runtime, obj: int, key: str, observers, old: int = 0) -> None:
    keyobj = new_string(R, key)
    for observer, options, context in observers:
        if not R.responds(observer, "observeValueForKeyPath:ofObject:change:context:"):
            continue
        change = R.alloc(R.host("NSDictionary"))
        R.state[change] = {}
        kind_key = new_string(R, "kind")
        R.state[change][py_value(R, kind_key)] = (kind_key, new_number(R, 1))
        if options & 2:                               # NSKeyValueObservingOptionOld
            old_key = new_string(R, "old")
            R.state[change][py_value(R, old_key)] = (old_key, old or R.send(R.host("NSNull").addr, "null"))
        if options & 1:                               # NSKeyValueObservingOptionNew
            new_key = new_string(R, "new")
            value = R.send(obj, "valueForKey:", keyobj) or R.send(R.host("NSNull").addr, "null")
            R.state[change][py_value(R, new_key)] = (new_key, value)
        R.send(observer, "observeValueForKeyPath:ofObject:change:context:", keyobj, obj, change, context)


def _kvo_pending(R: Runtime) -> dict:
    return R.data_cells.setdefault("kvo_pending", {})     # (obj, key) -> [depth, old value]


@method("NSObject", "willChangeValueForKey:", "willChange:valuesAtIndexes:forKey:")
def _kvo_will(R, obj, sel):
    key = py_str(R, R.x(2) if sel == "willChangeValueForKey:" else R.x(4))
    lst = _observers(R).get((obj, key))
    if not lst:
        return
    pending = _kvo_pending(R)
    entry = pending.get((obj, key))
    if entry:
        entry[0] += 1                                 # nested (setValue:forKey: calling the setter)
    else:
        old = _kvc_get(R, obj, key) if any(o[1] & 2 for o in lst) else 0
        pending[(obj, key)] = [1, old]


@method("NSObject", "didChangeValueForKey:", "didChange:valuesAtIndexes:forKey:")
def _kvo_did(R, obj, sel):
    key = py_str(R, R.x(2) if sel == "didChangeValueForKey:" else R.x(4))
    lst = _observers(R).get((obj, key))
    pending = _kvo_pending(R)
    entry = pending.get((obj, key))
    if entry:
        entry[0] -= 1
        if entry[0] > 0:
            return
        del pending[(obj, key)]
    if lst:
        _kvo_notify(R, obj, key, list(lst), entry[1] if entry else 0)


@method("NSObject", "observeValueForKeyPath:ofObject:change:context:")
def _kvo_default_observe(R, obj, sel):
    pass


@classmethod_("NSObject", "automaticallyNotifiesObserversForKey:")
def _kvo_auto(R, cls, sel):
    R.ret(1)


@classmethod_("NSObject", "keyPathsForValuesAffectingValueForKey:")
def _kvo_affecting(R, cls, sel):
    R.ret(R.send(R.host("NSSet").addr, "set"))


@method("NSObject", "mutableArrayValueForKey:", "mutableSetValueForKey:")
def _kvc_mutable_collection(R, obj, sel):
    R.ret(R.send(obj, "valueForKey:", R.x(2)))


# ======================================================================= threads and performing selectors

PERFORM = "_mactowin_perform"


def _perform_item(R: Runtime, target: int, sel: int, arg: int):
    """A dispatch work item that sends [target sel:arg] (through objc_msgSend, as guest code)."""
    table = R.data_cells.setdefault("perform_table", {})
    key = R.data_cells.get("perform_next", 1)
    R.data_cells["perform_next"] = key + 1
    table[key] = (target, sel, arg)
    return (R.m.stub_for(PERFORM), key, 0, False)


@libc(PERFORM.lstrip("_"))
def _perform_trampoline(L):
    R = L.m.objc
    target, sel, arg = R.data_cells["perform_table"].pop(L.arg(0))
    L.m.set_x(0, target)
    L.m.set_x(1, sel)
    L.m.set_x(2, arg)
    L.m.redirect_pc = L.m.stub_for("_objc_msgSend")


def _background(R: Runtime, target: int, sel: int, arg: int, label: str = "com.apple.NSThread") -> None:
    from .dispatch import enqueue, new_queue

    enqueue(R, new_queue(R, label, False), _perform_item(R, target, sel, arg))


@classmethod_("NSThread", "detachNewThreadSelector:toTarget:withObject:")
def _thread_detach(R, cls, sel):
    _background(R, R.x(3), R.x(2), R.x(4))


@classmethod_("NSThread", "detachNewThreadWithBlock:")
def _thread_detach_block(R, cls, sel):
    from .dispatch import _block_item, enqueue, new_queue

    enqueue(R, new_queue(R, "com.apple.NSThread", False), _block_item(R, R.x(2)))


@method("NSThread", "initWithTarget:selector:object:")
def _thread_init(R, obj, sel):
    R.state[("thread", obj)] = ("sel", R.x(2), R.x(3), R.x(4))
    R.ret(obj)


@method("NSThread", "initWithBlock:")
def _thread_init_block(R, obj, sel):
    R.state[("thread", obj)] = ("block", R.send(R.x(2), "copy") or R.x(2))
    R.ret(obj)


@method("NSThread", "start")
def _thread_start(R, obj, sel):
    from .dispatch import _block_item, enqueue, new_queue

    st = R.state.get(("thread", obj))
    if st is None:                                    # an NSThread subclass: run its -main
        return _background(R, obj, R.sel("main"), 0)
    if st[0] == "sel":
        _background(R, st[1], st[2], st[3])
    else:
        enqueue(R, new_queue(R, "com.apple.NSThread", False), _block_item(R, st[1]))


@method("NSThread", "main", "cancel", "setName:", "setStackSize:", "setQualityOfService:", "setThreadPriority:")
def _thread_noop(R, obj, sel):
    pass


@method("NSThread", "isCancelled", "isExecuting", "isFinished")
def _thread_flags(R, obj, sel):
    R.ret(0)


@method("NSObject", "performSelectorInBackground:withObject:")
def _perform_background(R, obj, sel):
    _background(R, obj, R.x(2), R.x(3))


@method("NSObject", "performSelectorOnMainThread:withObject:waitUntilDone:",
        "performSelectorOnMainThread:withObject:waitUntilDone:modes:")
def _perform_main(R, obj, sel):
    from .dispatch import enqueue, main_queue

    if R.x(4) & 0xFF and R.m.sched.current is R.m.sched.main:
        name = R.sel_name(R.x(2))
        R.send(obj, name, *([R.x(3)] if name.endswith(":") else []))
        return
    enqueue(R, main_queue(R), _perform_item(R, obj, R.x(2), R.x(3)))


@method("NSObject", "performSelector:withObject:afterDelay:", "performSelector:withObject:afterDelay:inModes:")
def _perform_delay(R, obj, sel):
    from .dispatch import _enqueue_later, main_queue

    _enqueue_later(R, max(0.0, R.d(0)), main_queue(R), _perform_item(R, obj, R.x(2), R.x(3)))


@method("NSObject", "performSelector:onThread:withObject:waitUntilDone:")
def _perform_on_thread(R, obj, sel):
    from .dispatch import enqueue, main_queue

    if R.x(5) & 0xFF:
        name = R.sel_name(R.x(2))
        R.send(obj, name, *([R.x(4)] if name.endswith(":") else []))
    else:
        enqueue(R, main_queue(R), _perform_item(R, obj, R.x(2), R.x(4)))


@classmethod_("NSObject", "cancelPreviousPerformRequestsWithTarget:", "cancelPreviousPerformRequestsWithTarget:selector:object:")
def _perform_cancel(R, cls, sel):
    pass


# ======================================================================= NSOperationQueue

class OpQueue:
    def __init__(self, queue: int):
        self.queue = queue
        self.name = ""
        self.max = -1
        self.suspended = False


def _opq(R: Runtime, obj: int) -> OpQueue:
    st = R.state.get(obj)
    if not isinstance(st, OpQueue):
        from .dispatch import new_queue

        st = R.state[obj] = OpQueue(new_queue(R, "NSOperationQueue", True))
    return st


@classmethod_("NSOperationQueue", "mainQueue")
def _opq_main(R, cls, sel):
    if "op_main" not in R.data_cells:
        from .dispatch import main_queue

        obj = R.alloc(R.by_addr[cls])
        R.state[obj] = OpQueue(main_queue(R))
        R.data_cells["op_main"] = obj
    R.ret(R.data_cells["op_main"])


@classmethod_("NSOperationQueue", "currentQueue")
def _opq_current(R, cls, sel):
    if R.m.sched.current is R.m.sched.main:
        return R.ret(R.send(cls, "mainQueue"))
    R.ret(0)


@method("NSOperationQueue", "init")
def _opq_init(R, obj, sel):
    _opq(R, obj)
    R.ret(obj)


@method("NSOperationQueue", "setMaxConcurrentOperationCount:")
def _opq_max(R, obj, sel):
    from .dispatch import new_queue

    q = _opq(R, obj)
    q.max = R.x(2)
    if q.max == 1:
        q.queue = new_queue(R, q.name or "NSOperationQueue", False)


@method("NSOperationQueue", "maxConcurrentOperationCount")
def _opq_get_max(R, obj, sel):
    R.ret(_opq(R, obj).max & 0xFFFFFFFFFFFFFFFF)


@method("NSOperationQueue", "setName:")
def _opq_set_name(R, obj, sel):
    _opq(R, obj).name = py_str(R, R.x(2))


@method("NSOperationQueue", "name")
def _opq_name(R, obj, sel):
    R.ret(new_string(R, _opq(R, obj).name))


@method("NSOperationQueue", "addOperationWithBlock:", "addBarrierBlock:")
def _opq_add_block(R, obj, sel):
    from .dispatch import _block_item, enqueue

    enqueue(R, _opq(R, obj).queue, _block_item(R, R.x(2)))


@method("NSOperationQueue", "addOperation:")
def _opq_add(R, obj, sel):
    from .dispatch import enqueue

    enqueue(R, _opq(R, obj).queue, _perform_item(R, R.x(2), R.sel("start"), 0))


@method("NSOperationQueue", "addOperations:waitUntilFinished:")
def _opq_add_many(R, obj, sel):
    for op in R.state.get(R.x(2), []):
        R.send(obj, "addOperation:", op)


@method("NSOperationQueue", "operationCount")
def _opq_count(R, obj, sel):
    from .dispatch import _queue

    q = _queue(R, _opq(R, obj).queue)
    R.ret(len(q.items) if q else 0)


@method("NSOperationQueue", "operations")
def _opq_operations(R, obj, sel):
    R.ret(new_array(R, []))


@method("NSOperationQueue", "cancelAllOperations", "setQualityOfService:", "setUnderlyingQueue:")
def _opq_noop(R, obj, sel):
    pass


@method("NSOperationQueue", "setSuspended:")
def _opq_suspend(R, obj, sel):
    _opq(R, obj).suspended = bool(R.x(2) & 0xFF)


@method("NSOperationQueue", "isSuspended")
def _opq_is_suspended(R, obj, sel):
    R.ret(1 if _opq(R, obj).suspended else 0)


@method("NSOperationQueue", "waitUntilAllOperationsAreFinished")
def _opq_wait(R, obj, sel):
    from .dispatch import _queue, drain_main

    q = _queue(R, _opq(R, obj).queue)
    if q is None:
        return
    if q.main:
        drain_main(R)
    elif q.items or q.workers:
        R.m.sched.block(time.time() + 0.01)


# --- operations
def _op(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("op", obj), {"blocks": [], "done": False, "cancelled": False, "completion": 0})


@classmethod_("NSBlockOperation", "blockOperationWithBlock:")
def _blockop_new(R, cls, sel):
    obj = R.send(R.send(cls, "alloc"), "init")
    _op(R, obj)["blocks"].append(R.send(R.x(2), "copy") or R.x(2))
    R.ret(obj)


@method("NSBlockOperation", "addExecutionBlock:")
def _blockop_add(R, obj, sel):
    _op(R, obj)["blocks"].append(R.send(R.x(2), "copy") or R.x(2))


@method("NSOperation", "init")
def _op_init(R, obj, sel):
    _op(R, obj)
    R.ret(obj)


@method("NSOperation", "start")
def _op_start(R, obj, sel):
    st = _op(R, obj)
    if not st["cancelled"]:
        R.send(obj, "main")
    st["done"] = True
    if st["completion"]:
        call_block(R, st["completion"])


@method("NSOperation", "main")
def _op_main(R, obj, sel):
    for block in _op(R, obj)["blocks"]:
        call_block(R, block)


@method("NSOperation", "cancel")
def _op_cancel(R, obj, sel):
    _op(R, obj)["cancelled"] = True


@method("NSOperation", "isCancelled", "isFinished", "isExecuting", "isReady", "isConcurrent", "isAsynchronous")
def _op_flags(R, obj, sel):
    st = _op(R, obj)
    R.ret(1 if (sel == "isCancelled" and st["cancelled"]) or (sel == "isFinished" and st["done"])
          or sel == "isReady" else 0)


@method("NSOperation", "setCompletionBlock:")
def _op_completion(R, obj, sel):
    _op(R, obj)["completion"] = R.send(R.x(2), "copy") or R.x(2) if R.x(2) else 0


@method("NSOperation", "addDependency:", "setQueuePriority:", "setQualityOfService:", "setName:", "waitUntilFinished")
def _op_noop(R, obj, sel):
    pass


# ======================================================================= assertions

@classmethod_("NSAssertionHandler", "currentHandler")
def _assert_handler(R, cls, sel):
    R.ret(R.data_cells.get("assert_handler") or R.data_cells.setdefault("assert_handler", R.alloc(R.by_addr[cls])))


@method("NSAssertionHandler", "handleFailureInMethod:object:file:lineNumber:description:",
        "handleFailureInFunction:file:lineNumber:description:")
def _assert_fail(R, obj, sel):
    from .foundation import ns_format
    from .objc import ObjCError

    desc_reg = 6 if sel.startswith("handleFailureInMethod") else 5
    fmt = py_str(R, R.x(desc_reg)) if R.x(desc_reg) else "assertion failed"
    try:
        text = ns_format(R, fmt, R.m.sp)
    except Exception:  # noqa: BLE001
        text = fmt
    raise ObjCError(f"NSInternalInconsistencyException: {text}")


__all__ = ["bundle_object", "new_url", "url_text", "url_path", "new_data", "data_bytes", "new_charset",
           "charset", "file_url", "struct", "sys"]

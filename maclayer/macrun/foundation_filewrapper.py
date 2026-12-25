"""NSFileWrapper: a file, a folder of wrappers, or a link, held in memory until it is written."""

from __future__ import annotations

import os
import shutil
from typing import Dict, Optional

from .foundation import fill_error, new_number, new_string, py_str
from .foundation_collections import new_dictionary
from .objc import Runtime, host_class, method

host_class("NSFileWrapper", "NSObject")
REGULAR, DIRECTORY, LINK = "NSFileTypeRegular", "NSFileTypeDirectory", "NSFileTypeSymbolicLink"
ATOMIC, UPDATE_NAMES = 1, 2                               # NSFileWrapperWritingOptions


class Wrapper:
    def __init__(self, kind: str = REGULAR):
        self.kind = kind
        self.data = 0
        self.children: Dict[str, int] = {}
        self.link = ""
        self.name = self.preferred = ""
        self.path: Optional[str] = None                   # read from here, when asked
        self.attributes = 0


def wrapper(R: Runtime, obj: int) -> Wrapper:
    w = R.state.get(("wrapper", obj))
    if w is None:
        w = R.state[("wrapper", obj)] = Wrapper()
    return w


def _make(R: Runtime, w: Wrapper) -> int:
    obj = R.alloc(R.host("NSFileWrapper"))
    R.state[("wrapper", obj)] = w
    return obj


def from_path(R: Runtime, host: str) -> Optional[Wrapper]:
    if os.path.islink(host):
        w = Wrapper(LINK)
        w.link = os.readlink(host)
    elif os.path.isdir(host):
        w = Wrapper(DIRECTORY)
        for name in sorted(os.listdir(host)):
            child = from_path(R, os.path.join(host, name))
            if child is not None:
                w.children[name] = _make(R, child)
    elif os.path.isfile(host):
        w = Wrapper()
        w.path = host
    else:
        return None
    w.name = w.preferred = os.path.basename(host)
    return w


@method("NSFileWrapper", "initWithURL:options:error:", "initWithPath:")
def _init_url(R, obj, sel):
    from .foundation_extras import url_path

    path = (url_path(R, R.x(2)) if sel.startswith("initWithURL") else py_str(R, R.x(2))) if R.x(2) else ""
    w = from_path(R, R.m.map_path(path)) if path else None
    if w is None:
        if sel.startswith("initWithURL") and R.x(4):
            fill_error(R, R.x(4), "NSCocoaErrorDomain", 260, f"The file “{os.path.basename(path)}” doesn’t exist.")
        return R.ret(0)
    R.state[("wrapper", obj)] = w
    R.ret(obj)


@method("NSFileWrapper", "initRegularFileWithContents:")
def _init_data(R, obj, sel):
    wrapper(R, obj).data = R.x(2)
    R.ret(obj)


@method("NSFileWrapper", "initDirectoryWithFileWrappers:")
def _init_folder(R, obj, sel):
    w = R.state[("wrapper", obj)] = Wrapper(DIRECTORY)
    for key, child in (R.state.get(R.x(2)) or {}).values() if R.x(2) else []:
        w.children[py_str(R, key)] = child
    R.ret(obj)


@method("NSFileWrapper", "initSymbolicLinkWithDestination:", "initSymbolicLinkWithDestinationURL:")
def _init_link(R, obj, sel):
    from .foundation_extras import url_path

    w = R.state[("wrapper", obj)] = Wrapper(LINK)
    w.link = url_path(R, R.x(2)) if sel.endswith("URL:") else py_str(R, R.x(2))
    R.ret(obj)


@method("NSFileWrapper", "isDirectory", "isRegularFile", "isSymbolicLink")
def _kind(R, obj, sel):
    R.ret(int(wrapper(R, obj).kind == {"isDirectory": DIRECTORY, "isRegularFile": REGULAR}.get(sel, LINK)))


@method("NSFileWrapper", "regularFileContents")
def _contents(R, obj, sel):
    from .foundation_extras import new_data

    w = wrapper(R, obj)
    if not w.data and w.path:
        try:
            with open(w.path, "rb") as f:
                w.data = new_data(R, f.read())
        except OSError:
            pass
    R.ret(w.data)


@method("NSFileWrapper", "fileWrappers")
def _children(R, obj, sel):
    w = wrapper(R, obj)
    R.ret(new_dictionary(R, [(new_string(R, k), v) for k, v in w.children.items()]) if w.kind == DIRECTORY else 0)


@method("NSFileWrapper", "filename", "preferredFilename", "symbolicLinkDestination")
def _names(R, obj, sel):
    w = wrapper(R, obj)
    text = {"filename": w.name, "preferredFilename": w.preferred}.get(sel, w.link)
    R.ret(new_string(R, text) if text else 0)


@method("NSFileWrapper", "setFilename:", "setPreferredFilename:")
def _set_names(R, obj, sel):
    setattr(wrapper(R, obj), "name" if sel == "setFilename:" else "preferred", py_str(R, R.x(2)) if R.x(2) else "")


@method("NSFileWrapper", "fileAttributes")
def _attributes(R, obj, sel):
    w = wrapper(R, obj)
    R.ret(w.attributes or new_dictionary(R, [(new_string(R, "NSFileType"), new_string(R, w.kind)), (
        new_string(R, "NSFilePosixPermissions"), new_number(R, 0o755 if w.kind == DIRECTORY else 0o644))]))


@method("NSFileWrapper", "setFileAttributes:")
def _set_attributes(R, obj, sel):
    wrapper(R, obj).attributes = R.x(2)


def _free_name(w: Wrapper, name: str) -> str:
    """The name, or one made from it that the folder does not have yet, as AppKit does ("1__#$!@%!#__x")."""
    n, wanted = 0, name
    while wanted in w.children:
        n += 1
        wanted = f"{n}__#$!@%!#__{name}"
    return wanted


@method("NSFileWrapper", "addFileWrapper:")
def _add(R, obj, sel):
    w, child = wrapper(R, obj), R.x(2)
    name = _free_name(w, wrapper(R, child).preferred or wrapper(R, child).name or "Untitled")
    w.children[name] = child
    R.ret(new_string(R, name))


@method("NSFileWrapper", "addRegularFileWithContents:preferredFilename:")
def _add_data(R, obj, sel):
    data, name = R.x(2), R.x(3)
    child = Wrapper()
    child.data, child.preferred = data, py_str(R, name)
    R.ret(R.send(obj, "addFileWrapper:", _make(R, child)))


@method("NSFileWrapper", "removeFileWrapper:")
def _remove(R, obj, sel):
    w = wrapper(R, obj)
    w.children = {k: v for k, v in w.children.items() if v != R.x(2)}


@method("NSFileWrapper", "keyForFileWrapper:")
def _key(R, obj, sel):
    key = next((k for k, v in wrapper(R, obj).children.items() if v == R.x(2)), None)
    R.ret(new_string(R, key) if key is not None else 0)


@method("NSFileWrapper", "readFromURL:options:error:", "matchesContentsOfURL:", "needsToBeUpdatedFromPath:")
def _read(R, obj, sel):
    from .foundation_extras import url_path

    if sel != "readFromURL:options:error:":
        return R.ret(int(sel.startswith("matches")))
    w = from_path(R, R.m.map_path(url_path(R, R.x(2))))
    if w is not None:
        R.state[("wrapper", obj)] = w
    R.ret(int(w is not None))


def write(R: Runtime, obj: int, host: str) -> None:
    from .foundation_extras import data_bytes

    w = wrapper(R, obj)
    if w.kind == DIRECTORY:
        os.makedirs(host, exist_ok=True)
        for name, child in w.children.items():
            write(R, child, os.path.join(host, name))
    elif w.kind == LINK:
        os.symlink(w.link, host)
    elif not w.data and w.path:
        if os.path.abspath(w.path) != os.path.abspath(host):
            shutil.copyfile(w.path, host)
    else:
        with open(host, "wb") as f:
            f.write(data_bytes(R, w.data) if w.data else b"")


@method("NSFileWrapper", "writeToURL:options:originalContentsURL:error:", "writeToFile:atomically:updateFilenames:")
def _write(R, obj, sel):
    from .foundation_extras import url_path

    by_url = sel.startswith("writeToURL")
    path, names = url_path(R, R.x(2)) if by_url else py_str(R, R.x(2)), R.x(3) & UPDATE_NAMES if by_url else R.x(4) & 0xFF
    error, host = R.x(5) if by_url else 0, R.m.map_path(path).rstrip("/")
    aside = f"{host}.sb-{os.getpid():x}"
    try:                                                  # beside it first: what is there stays until all is written
        write(R, obj, aside)
        if os.path.isdir(host) and not os.path.islink(host):
            shutil.rmtree(host)
        os.replace(aside, host)
    except OSError as e:
        shutil.rmtree(aside, ignore_errors=True) if os.path.isdir(aside) else os.path.lexists(aside) and os.remove(aside)
        if error:
            fill_error(R, error, "NSCocoaErrorDomain", 512, f"The file couldn’t be saved: {e.strerror or e}")
        return R.ret(0)
    if names:
        wrapper(R, obj).name = os.path.basename(host)
    R.ret(1)


@method("NSFileWrapper", "serializedRepresentation", "icon")
def _none(R, obj, sel):
    R.ret(0)

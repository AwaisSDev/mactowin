"""AppKit's document architecture: NSDocument and NSDocumentController, as document-based apps use
them. At launch (before applicationDidFinishLaunching:) an untitled document is opened the way AppKit
does it, unless the delegate declines; files given on the command line are opened as documents.
Document types and their classes come from the app's CFBundleDocumentTypes."""

from __future__ import annotations

import os
import sys
from typing import List, Optional

from . import appkit
from .foundation import info_plist, new_array, new_string, py_str
from .foundation_collections import _cls_new, _new
from .objc import Runtime, call_block, host_class, method

host_class("NSDocument", "NSObject")


# ======================================================================= document types (Info.plist)

def document_types(R: Runtime) -> List[dict]:
    return [t for t in info_plist(R).get("CFBundleDocumentTypes", []) if isinstance(t, dict)]


def _type_name(t: dict) -> str:
    """A document type's name: the first content type it declares, or for programs of old its label."""
    return (t.get("LSItemContentTypes") or [""])[0] or t.get("CFBundleTypeName") or ""


def default_type(R: Runtime) -> Optional[str]:
    types = document_types(R)
    for t in types:
        if t.get("CFBundleTypeRole", "Editor") == "Editor" and t.get("NSDocumentClass"):
            return _type_name(t)
    return _type_name(types[0]) if types else None


def declared(R: Runtime, name: str) -> Optional[dict]:
    """The document type of a name: the one that has it, else the closest one its content type conforms to."""
    from .uniform_types import conforms

    best, found = "", None
    for t in document_types(R):
        kinds = t.get("LSItemContentTypes") or []
        if name in kinds or name == t.get("CFBundleTypeName"):
            return t
        for kind in kinds:
            if conforms(name, kind) and (not best or conforms(kind, best)):
                best, found = kind, t
    return found


def class_for_type(R: Runtime, type_name: str) -> int:
    t = declared(R, type_name)
    c = R.by_name.get(t.get("NSDocumentClass", "")) if t else None
    return c.addr if c is not None else 0


def type_for_path(R: Runtime, path: str) -> Optional[str]:
    from .uniform_types import for_extension

    ext = os.path.splitext(path)[1].lstrip(".").lower()
    fallback = None
    for t in document_types(R):
        exts = [e.lower() for e in (t.get("CFBundleTypeExtensions") or [])]
        if ext and ext in exts and not t.get("LSItemContentTypes"):
            return _type_name(t)
        if "*" in exts or "public.data" in (t.get("LSItemContentTypes") or []) or \
                "public.item" in (t.get("LSItemContentTypes") or []):
            fallback = fallback or _type_name(t)
    kind = for_extension(R, ext) if ext else ""
    if kind and declared(R, kind) is not None:
        return _type_name(declared(R, kind)) if kind.startswith("dyn.") else kind
    return fallback or default_type(R)


# ======================================================================= NSDocumentController

def _controller(R: Runtime) -> int:
    return R.send(R.host("NSDocumentController").addr, "sharedDocumentController")


def _docs(R: Runtime) -> list:
    return R.data_cells.setdefault("open_documents", [])


@_new("NSDocumentController", "defaultType")
def _dc_default_type(R, obj, sel):
    t = default_type(R)
    R.ret(new_string(R, t) if t else 0)


@_new("NSDocumentController", "documentClassForType:")
def _dc_class_for(R, obj, sel):
    R.ret(class_for_type(R, py_str(R, R.x(2))) if R.x(2) else 0)


@_new("NSDocumentController", "documentClassNames")
def _dc_class_names(R, obj, sel):
    names = []
    for t in document_types(R):
        n = t.get("NSDocumentClass")
        if n and n not in names:
            names.append(n)
    R.ret(new_array(R, [new_string(R, n) for n in names]))


@_new("NSDocumentController", "displayNameForType:")
def _dc_display_name(R, obj, sel):
    t = declared(R, py_str(R, R.x(2))) if R.x(2) else None
    label = t.get("CFBundleTypeName") if t else None
    R.ret(new_string(R, label) if label else R.x(2))


@_new("NSDocumentController", "typeForContentsOfURL:error:")
def _dc_type_for_url(R, obj, sel):
    from .foundation_extras import url_path

    t = type_for_path(R, url_path(R, R.x(2))) if R.x(2) else default_type(R)
    R.ret(new_string(R, t) if t else 0)


@_new("NSDocumentController", "makeUntitledDocumentOfType:error:")
def _dc_make_untitled(R, obj, sel):
    cls = R.send(obj, "documentClassForType:", R.x(2)) if R.x(2) else 0
    if not cls:
        return R.ret(0)
    R.ret(R.send(R.send(cls, "alloc"), "initWithType:error:", R.x(2), R.x(3)))


@_new("NSDocumentController", "makeDocumentWithContentsOfURL:ofType:error:")
def _dc_make_with_url(R, obj, sel):
    cls = R.send(obj, "documentClassForType:", R.x(3)) if R.x(3) else 0
    if not cls:
        return R.ret(0)
    R.ret(R.send(R.send(cls, "alloc"), "initWithContentsOfURL:ofType:error:", R.x(2), R.x(3), R.x(4)))


def show_document(R: Runtime, doc: int, display: bool) -> None:
    R.send(_controller(R), "addDocument:", doc)
    if display:
        R.send(doc, "makeWindowControllers")
        R.send(doc, "showWindows")


@_new("NSDocumentController", "openUntitledDocumentAndDisplay:error:")
def _dc_open_untitled(R, obj, sel):
    t = R.send(obj, "defaultType")
    doc = R.send(obj, "makeUntitledDocumentOfType:error:", t, R.x(3)) if t else 0
    if doc:
        show_document(R, doc, bool(R.x(2) & 0xFF))
    R.ret(doc)


@_new("NSDocumentController", "newDocument:")
def _dc_new_document(R, obj, sel):
    R.send(obj, "openUntitledDocumentAndDisplay:error:", 1, 0)


def open_url(R: Runtime, url: int, display: bool = True) -> int:
    dc = _controller(R)
    for d in _docs(R):
        u = R.send(d, "fileURL")
        if u and url and R.send(u, "isEqual:", url) & 0xFF:
            if display:
                R.send(d, "showWindows")
            return d
    t = R.send(dc, "typeForContentsOfURL:error:", url, 0)
    doc = R.send(dc, "makeDocumentWithContentsOfURL:ofType:error:", url, t, 0) if t else 0
    if doc:
        show_document(R, doc, display)
        R.send(dc, "noteNewRecentDocumentURL:", url)
    return doc


@_new("NSDocumentController", "openDocumentWithContentsOfURL:display:completionHandler:")
def _dc_open_url(R, obj, sel):
    doc = open_url(R, R.x(2), bool(R.x(3) & 0xFF))
    if R.x(4):
        call_block(R, R.x(4), doc, 0, 0)


@_new("NSDocumentController", "openDocumentWithContentsOfURL:display:error:")
def _dc_open_url_sync(R, obj, sel):
    R.ret(open_url(R, R.x(2), bool(R.x(3) & 0xFF)))


@_new("NSDocumentController", "openDocument:")
def _dc_open_panel(R, obj, sel):
    path = appkit.gui(R).choose_file() if hasattr(appkit.gui(R), "choose_file") else None
    if path:
        from .foundation_extras import _guest, file_url, new_url

        open_url(R, new_url(R, file_url(_guest(path))))


@_new("NSDocumentController", "documentForURL:")
def _dc_doc_for_url(R, obj, sel):
    for d in _docs(R):
        u = R.send(d, "fileURL")
        if u and R.x(2) and R.send(u, "isEqual:", R.x(2)) & 0xFF:
            return R.ret(d)
    R.ret(0)


@_new("NSDocumentController", "documentForWindow:")
def _dc_doc_for_window(R, obj, sel):
    for d in _docs(R):
        for wc in _doc(R, d)["controllers"]:
            if R.send(wc, "window") == R.x(2):
                return R.ret(d)
    R.ret(0)


@method("NSDocumentController", "documents")
def _dc_documents(R, obj, sel):
    R.ret(new_array(R, list(_docs(R))))


@method("NSDocumentController", "currentDocument")
def _dc_current(R, obj, sel):
    docs = _docs(R)
    R.ret(docs[-1] if docs else 0)


@method("NSDocumentController", "addDocument:")
def _dc_add(R, obj, sel):
    if R.x(2) and R.x(2) not in _docs(R):
        _docs(R).append(R.x(2))


@method("NSDocumentController", "removeDocument:")
def _dc_remove(R, obj, sel):
    if R.x(2) in _docs(R):
        _docs(R).remove(R.x(2))


@_new("NSDocumentController", "hasEditedDocuments")
def _dc_edited(R, obj, sel):
    R.ret(1 if any(R.send(d, "isDocumentEdited") & 0xFF for d in _docs(R)) else 0)


@_new("NSDocumentController", "closeAllDocumentsWithDelegate:didCloseAllSelector:contextInfo:")
def _dc_close_all(R, obj, sel):
    for d in list(_docs(R)):
        R.send(d, "close")
    if R.x(2) and R.x(3):
        R.send(R.x(2), R.sel_name(R.x(3)), obj, 1, R.x(4))


@_new("NSDocumentController", "reviewUnsavedDocumentsWithAlertTitle:cancellable:delegate:didReviewAllSelector:"
      "contextInfo:")
def _dc_review(R, obj, sel):
    if R.x(4) and R.x(5):
        R.send(R.x(4), R.sel_name(R.x(5)), obj, 1, R.x(6))


# ======================================================================= NSDocument

def _doc(R: Runtime, obj: int) -> dict:
    st = R.state.get(("document", obj))
    if st is None:
        st = R.state[("document", obj)] = {"url": 0, "type": 0, "controllers": [], "changes": 0, "undo": 0,
                                            "has_undo": True, "loading": None, "number": 0}
    return st


@method("NSDocument", "init")
def _doc_init(R, obj, sel):
    _doc(R, obj)
    R.ret(obj)


@method("NSDocument", "initWithType:error:")
def _doc_init_type(R, obj, sel):
    obj = R.send(obj, "init") or obj
    R.send(obj, "setFileType:", R.x(2))
    counter = R.data_cells.setdefault("untitled_counter", [0])
    counter[0] += 1
    _doc(R, obj)["number"] = counter[0]
    R.ret(obj)


def _read_into(R: Runtime, obj: int, url: int, type_: int, error: int) -> bool:
    from .foundation_extras import new_data, url_path

    cls_lookup = R.lookup(R.class_of(obj), "readFromURL:ofType:error:")
    if cls_lookup and cls_lookup[0] == "guest":
        return bool(R.send(obj, "readFromURL:ofType:error:", url, type_, error) & 0xFF)
    for sel in ("readFromData:ofType:error:", "loadDataRepresentation:ofType:"):
        found = R.lookup(R.class_of(obj), sel)
        if found and found[0] == "guest":
            try:
                with open(R.m.map_path(url_path(R, url)), "rb") as f:
                    data = new_data(R, f.read())
            except OSError:
                return False
            return bool(R.send(obj, sel, data, type_, error) & 0xFF)
    found = R.lookup(R.class_of(obj), "readFromFile:ofType:")
    if found and found[0] == "guest":
        return bool(R.send(obj, "readFromFile:ofType:", new_string(R, url_path(R, url)), type_) & 0xFF)
    return True


@method("NSDocument", "initWithContentsOfURL:ofType:error:", "initForURL:withContentsOfURL:ofType:error:")
def _doc_init_url(R, obj, sel):
    url, type_, err = (R.x(2), R.x(3), R.x(4)) if sel.startswith("initWithContents") else (R.x(3), R.x(4), R.x(5))
    obj = R.send(obj, "init") or obj
    R.send(obj, "setFileURL:", url)
    R.send(obj, "setFileType:", type_)
    if not _read_into(R, obj, url, type_, err):
        return R.ret(0)
    R.ret(obj)


@method("NSDocument", "readFromURL:ofType:error:")
def _doc_read_url(R, obj, sel):
    R.ret(1)


@method("NSDocument", "fileURL")
def _doc_url(R, obj, sel):
    R.ret(_doc(R, obj)["url"])


@method("NSDocument", "setFileURL:")
def _doc_set_url(R, obj, sel):
    _doc(R, obj)["url"] = R.x(2)
    _sync_titles(R, obj)


@method("NSDocument", "fileName")
def _doc_file_name(R, obj, sel):
    from .foundation_extras import url_path

    u = _doc(R, obj)["url"]
    R.ret(new_string(R, url_path(R, u)) if u else 0)


@method("NSDocument", "fileType")
def _doc_type(R, obj, sel):
    R.ret(_doc(R, obj)["type"])


@method("NSDocument", "setFileType:")
def _doc_set_type(R, obj, sel):
    _doc(R, obj)["type"] = R.x(2)


def display_name(R: Runtime, obj: int) -> str:
    from .foundation_extras import url_path

    st = _doc(R, obj)
    if st["url"]:
        return os.path.basename(url_path(R, st["url"]).rstrip("/"))
    n = st["number"]
    return "Untitled" if n <= 1 else f"Untitled {n}"


@method("NSDocument", "displayName")
def _doc_display_name(R, obj, sel):
    R.ret(new_string(R, display_name(R, obj)))


@method("NSDocument", "lastComponentOfFileName")
def _doc_last_component(R, obj, sel):
    R.ret(new_string(R, display_name(R, obj)))


def _sync_titles(R: Runtime, obj: int) -> None:
    for wc in _doc(R, obj)["controllers"]:
        from .nib import _wc

        w = _wc(R, wc)["window"]
        if w:
            name = display_name(R, obj)
            if R.responds(wc, "windowTitleForDocumentDisplayName:"):
                t = R.send(wc, "windowTitleForDocumentDisplayName:", new_string(R, name))
                name = py_str(R, t) if t else name
            R.send(w, "setTitle:", new_string(R, name))


@method("NSDocument", "windowNibName")
def _doc_nib_name(R, obj, sel):
    R.ret(0)


@method("NSDocument", "makeWindowControllers")
def _doc_make_controllers(R, obj, sel):
    name = R.send(obj, "windowNibName")
    if not name:
        return
    wc = R.send(R.send(R.host("NSWindowController").addr, "alloc"), "initWithWindowNibName:owner:", name, obj)
    R.send(obj, "addWindowController:", wc)


@method("NSDocument", "addWindowController:")
def _doc_add_controller(R, obj, sel):
    st = _doc(R, obj)
    wc = R.x(2)
    if wc and wc not in st["controllers"]:
        st["controllers"].append(wc)
        R.state[("wc-document", wc)] = obj


@method("NSDocument", "removeWindowController:")
def _doc_remove_controller(R, obj, sel):
    st = _doc(R, obj)
    if R.x(2) in st["controllers"]:
        st["controllers"].remove(R.x(2))


@method("NSDocument", "windowControllers")
def _doc_controllers(R, obj, sel):
    R.ret(new_array(R, list(_doc(R, obj)["controllers"])))


@method("NSDocument", "showWindows")
def _doc_show(R, obj, sel):
    for wc in list(_doc(R, obj)["controllers"]):
        R.send(wc, "showWindow:", obj)
    _sync_titles(R, obj)


@method("NSDocument", "setWindow:")
def _doc_set_window(R, obj, sel):
    """The window outlet of a document nib: it belongs to the window controller loading it."""
    from .nib import _wc

    st = _doc(R, obj)
    wc = st["loading"] or (st["controllers"][0] if st["controllers"] else 0)
    if wc:
        _wc(R, wc)["window"] = R.x(2)


@method("NSDocument", "windowForSheet")
def _doc_window_for_sheet(R, obj, sel):
    for wc in _doc(R, obj)["controllers"]:
        w = R.send(wc, "window")
        if w:
            return R.ret(w)
    R.ret(0)


@method("NSDocument", "windowControllerWillLoadNib:", "windowControllerDidLoadNib:", "setHasUndoManager:",
        "setAutosavedContentsFileURL:", "setFileModificationDate:", "setDraft:", "invalidateRestorableState",
        "setPrintInfo:", "setLastComponentOfFileName:")
def _doc_noop(R, obj, sel):
    if sel == "setHasUndoManager:":
        _doc(R, obj)["has_undo"] = bool(R.x(2) & 0xFF)


@method("NSDocument", "undoManager")
def _doc_undo(R, obj, sel):
    st = _doc(R, obj)
    if not st["undo"] and st["has_undo"]:
        st["undo"] = R.send(R.send(R.host("NSUndoManager").addr, "alloc"), "init")
    R.ret(st["undo"])


@method("NSDocument", "setUndoManager:")
def _doc_set_undo(R, obj, sel):
    _doc(R, obj)["undo"] = R.x(2)


@method("NSDocument", "hasUndoManager")
def _doc_has_undo(R, obj, sel):
    R.ret(1 if _doc(R, obj)["has_undo"] else 0)


@method("NSDocument", "updateChangeCount:")
def _doc_update_count(R, obj, sel):
    st = _doc(R, obj)
    kind = R.x(2)
    if kind == 0:                                    # NSChangeDone
        st["changes"] += 1
    elif kind == 1:                                  # NSChangeUndone
        st["changes"] -= 1
    elif kind == 2:                                  # NSChangeCleared
        st["changes"] = 0
    elif kind == 5:                                  # NSChangeRedone
        st["changes"] += 1


@method("NSDocument", "isDocumentEdited", "hasUnautosavedChanges")
def _doc_edited(R, obj, sel):
    R.ret(1 if _doc(R, obj)["changes"] else 0)


@method("NSDocument", "fileModificationDate")
def _doc_mod_date(R, obj, sel):
    from .foundation_extras import url_path
    from .foundation_time import new_date

    u = _doc(R, obj)["url"]
    try:
        R.ret(new_date(R, os.path.getmtime(R.m.map_path(url_path(R, u)))) if u else 0)
    except OSError:
        R.ret(0)


@method("NSDocument", "isEntireFileLoaded", "isDraft", "isLocked", "isInViewingMode", "isBrowsingVersions")
def _doc_flags(R, obj, sel):
    R.ret(1 if sel == "isEntireFileLoaded" else 0)


@method("NSDocument", "close")
def _doc_close(R, obj, sel):
    st = _doc(R, obj)
    for wc in list(st["controllers"]):
        R.send(wc, "close")
    st["controllers"].clear()
    R.send(_controller(R), "removeDocument:", obj)


def save_to(R: Runtime, obj: int, url: int) -> bool:
    from .foundation_extras import data_bytes, url_path

    type_ = _doc(R, obj)["type"]
    found = R.lookup(R.class_of(obj), "writeToURL:ofType:error:")
    if found and found[0] == "guest":
        return bool(R.send(obj, "writeToURL:ofType:error:", url, type_, 0) & 0xFF)
    data = R.send(obj, "dataOfType:error:", type_, 0) if R.responds(obj, "dataOfType:error:") else 0
    if not data and R.responds(obj, "dataRepresentationOfType:"):
        data = R.send(obj, "dataRepresentationOfType:", type_)
    if not data:
        return False
    try:
        with open(R.m.map_path(url_path(R, url)), "wb") as f:
            f.write(data_bytes(R, data))
    except OSError:
        return False
    return True


@method("NSDocument", "saveDocument:")
def _doc_save(R, obj, sel):
    st = _doc(R, obj)
    if not st["url"]:
        return R.send(obj, "saveDocumentAs:", R.x(2))
    if save_to(R, obj, st["url"]):
        st["changes"] = 0


@method("NSDocument", "saveDocumentAs:", "saveDocumentTo:")
def _doc_save_as(R, obj, sel):
    backend = appkit.gui(R)
    path = backend.choose_save_file(display_name(R, obj)) if hasattr(backend, "choose_save_file") else None
    if not path:
        return
    from .foundation_extras import _guest, file_url, new_url

    url = new_url(R, file_url(_guest(path)))
    if save_to(R, obj, url) and sel == "saveDocumentAs:":
        R.send(obj, "setFileURL:", url)
        _doc(R, obj)["changes"] = 0


@method("NSDocument", "writeToURL:ofType:error:")
def _doc_write_url(R, obj, sel):
    R.ret(1 if save_to(R, obj, R.x(2)) else 0)


@method("NSDocument", "revertDocumentToSaved:", "runPageLayout:", "printDocument:", "duplicateDocument:",
        "browseDocumentVersions:", "renameDocument:", "moveDocument:", "lockDocument:", "unlockDocument:")
def _doc_menu_noop(R, obj, sel):
    pass


@method("NSDocument", "performClose:")
def _doc_perform_close(R, obj, sel):
    R.send(obj, "close")


@method("NSDocument", "canCloseDocumentWithDelegate:shouldCloseSelector:contextInfo:")
def _doc_can_close(R, obj, sel):
    if R.x(2) and R.x(3):
        R.send(R.x(2), R.sel_name(R.x(3)), obj, 1, R.x(4))


@method("NSDocument", "printInfo")
def _doc_print_info(R, obj, sel):
    R.ret(R.alloc(R.host("NSPrintInfo")))


def _doc_class_bool(value: int):
    def fn(R, cls, sel):
        R.ret(value)
    return fn


for _sel, _v in (("autosavesInPlace", 0), ("autosavesDrafts", 0), ("preservesVersions", 0),
                 ("usesUbiquitousStorage", 0), ("canConcurrentlyReadDocumentsOfType:", 0),
                 ("isNativeType:", 1)):
    _cls_new("NSDocument", _sel)(_doc_class_bool(_v))


@_cls_new("NSDocument", "readableTypes", "writableTypes")
def _doc_types(R, cls, sel):
    R.ret(new_array(R, [new_string(R, n) for t in document_types(R) for n in t.get("LSItemContentTypes") or [_type_name(t)]]))


# ======================================================================= window controllers of documents

@_new("NSWindowController", "document")
def _wc_document(R, obj, sel):
    R.ret(R.state.get(("wc-document", obj), 0))


@_new("NSWindowController", "setDocument:")
def _wc_set_document(R, obj, sel):
    R.state[("wc-document", obj)] = R.x(2)


@_new("NSWindowController", "windowTitleForDocumentDisplayName:")
def _wc_title_for(R, obj, sel):
    R.ret(R.x(2))


def before_window_nib(R: Runtime, wc: int, owner: int) -> None:
    """Called by NSWindowController before it loads its nib: a document owner hears about it."""
    if owner != wc and R.is_kind(owner, "NSDocument"):
        _doc(R, owner)["loading"] = wc
        R.send(owner, "windowControllerWillLoadNib:", wc)


def after_window_nib(R: Runtime, wc: int, owner: int) -> None:
    if owner != wc and R.is_kind(owner, "NSDocument"):
        _doc(R, owner)["loading"] = None
        R.send(owner, "windowControllerDidLoadNib:", wc)
        _sync_titles(R, owner)


# ======================================================================= at launch

def open_at_launch(R: Runtime) -> None:
    """What AppKit does just before it says the app finished launching: open the files it was given, or else an
    untitled document (unless the delegate says otherwise or the app has no document types)."""
    st = appkit.app_state(R)
    delegate = st.delegate
    files = [a for a in R.m.argv[1:] if not a.startswith("-") and os.path.exists(R.m.map_path(a))]
    if files:
        for f in files:
            if delegate and R.responds(delegate, "application:openFile:"):
                R.send(delegate, "application:openFile:", st.app, new_string(R, f))
            elif document_types(R):
                from .foundation_extras import file_url, new_url

                open_url(R, new_url(R, file_url(f)))
        return
    if not document_types(R) and not (delegate and R.responds(delegate, "applicationOpenUntitledFile:")):
        return
    if delegate and R.responds(delegate, "applicationShouldOpenUntitledFile:"):
        if not R.send(delegate, "applicationShouldOpenUntitledFile:", st.app) & 0xFF:
            return
    if delegate and R.responds(delegate, "applicationOpenUntitledFile:"):
        R.send(delegate, "applicationOpenUntitledFile:", st.app)
        return
    if os.environ.get("MACTOWIN_TRACE"):
        sys.stderr.write("[appkit] opening an untitled document\n")
    R.send(_controller(R), "openUntitledDocumentAndDisplay:error:", 1, 0)


@_new("NSDocument", "validateUserInterfaceItem:", "validateMenuItem:")
def _doc_validate(R, obj, sel):
    action = R.send(R.x(2), "action") if R.x(2) else 0
    name = R.sel_name(action) if action else ""
    if name in ("revertDocumentToSaved:", "browseDocumentVersions:"):
        return R.ret(int(bool(R.send(obj, "fileURL")) and bool(R.send(obj, "isDocumentEdited") & 0xFF)))
    if name in ("moveDocument:", "renameDocument:", "duplicateDocument:"):
        return R.ret(int(bool(R.send(obj, "fileURL"))))
    R.ret(1)

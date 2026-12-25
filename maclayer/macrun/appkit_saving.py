"""How documents are saved, reverted and closed: AppKit's chain of messages, each of which a program may
override, from -saveDocument: down to -dataOfType:error:; what is unsaved, as the undo manager tells it; the
question before unsaved work is lost."""

from __future__ import annotations

import os
import shutil
from typing import Optional

from . import appkit
from .appkit_document import _controller, _doc, _sync_titles, declared, display_name
from .foundation import fill_error, new_array, new_string, py_str
from .foundation_collections import _items
from .objc import Runtime, call_block, host_block, host_class, method

SAVE, SAVE_AS, SAVE_TO = 0, 1, 2                          # NSSaveOperationType
DONE, UNDONE, CLEARED, REDONE = 0, 1, 2, 5                # NSDocumentChangeType

host_class("NSDocumentAnswer", "NSObject")                # who hears a program's answer to the questions below


# ======================================================================= what is unsaved

def undo_event(R: Runtime, manager: int, kind: int) -> None:
    """Something was done, undone or redone: the document of the undo manager has changed."""
    for d in R.data_cells.get("open_documents", []):
        if ("document", d) in R.state and _doc(R, d)["undo"] == manager:
            R.send(d, "updateChangeCount:", kind)


@method("NSDocument", "updateChangeCount:")
def _count(R, obj, sel):
    st, kind = _doc(R, obj), R.x(2) & 0xFF
    st["changes"] = 0 if kind == CLEARED else st["changes"] + {DONE: 1, UNDONE: -1, REDONE: 1}.get(kind, 0)
    edited = R.send(obj, "isDocumentEdited") & 0xFF
    if edited != st.get("told", 0):
        st["told"] = edited
        for wc in st["controllers"]:
            R.send(wc, "setDocumentEdited:", edited)


@method("NSDocument", "isDocumentEdited", "hasUnautosavedChanges")
def _edited(R, obj, sel):
    R.ret(1 if _doc(R, obj)["changes"] else 0)


@method("NSDocument", "changeCountTokenForSaveOperation:")
def _token(R, obj, sel):
    from .foundation import new_number

    R.ret(new_number(R, _doc(R, obj)["changes"]))


@method("NSDocument", "updateChangeCountWithToken:forSaveOperation:")
def _with_token(R, obj, sel):
    if R.x(3) in (SAVE, SAVE_AS):
        R.send(obj, "updateChangeCount:", CLEARED)


@method("NSWindowController", "setDocumentEdited:")
def _wc_edited(R, obj, sel):
    w = R.send(obj, "window") if R.send(obj, "isWindowLoaded") & 0xFF else 0
    if w:
        R.send(w, "setDocumentEdited:", R.x(2) & 0xFF)


# ======================================================================= saving

def _tell(R: Runtime, target: int, action: int, *args: int) -> None:
    if target and action:
        R.send(target, R.sel_name(action), *args)


@method("NSDocument", "saveDocument:")
def _save(R, obj, sel):
    R.send(obj, "saveDocumentWithDelegate:didSaveSelector:contextInfo:", 0, 0, 0)


@method("NSDocument", "saveDocumentAs:", "saveDocumentTo:")
def _save_as(R, obj, sel):
    R.send(obj, "runModalSavePanelForSaveOperation:delegate:didSaveSelector:contextInfo:",
           SAVE_AS if sel == "saveDocumentAs:" else SAVE_TO, 0, 0, 0)


@method("NSDocument", "saveDocumentWithDelegate:didSaveSelector:contextInfo:")
def _save_told(R, obj, sel):
    target, action, info = R.x(2), R.x(3), R.x(4)
    url, kind = R.send(obj, "fileURL"), R.send(obj, "fileType")
    writable = kind and any(py_str(R, t) == py_str(R, kind) for t in _items(
        R, R.send(obj, "writableTypesForSaveOperation:", SAVE)))
    if url and writable:
        return R.send(obj, "saveToURL:ofType:forSaveOperation:delegate:didSaveSelector:contextInfo:", url, kind, SAVE,
                      target, action, info)
    R.send(obj, "runModalSavePanelForSaveOperation:delegate:didSaveSelector:contextInfo:",
           SAVE if not url else SAVE_AS, target, action, info)


@method("NSDocument", "writableTypesForSaveOperation:")
def _writable(R, obj, sel):
    cls = R.class_of(obj).addr
    R.ret(R.send(cls, "writableTypes"))


@method("NSDocument", "fileNameExtensionForType:saveOperation:")
def _extension(R, obj, sel):
    from .uniform_types import extensions

    name = py_str(R, R.x(2)) if R.x(2) else ""
    t = declared(R, name)
    known = extensions(R, name) or (t.get("CFBundleTypeExtensions") if t else None) or []
    known = [e for e in known if e != "*"]
    R.ret(new_string(R, known[0]) if known else 0)


@method("NSDocument", "prepareSavePanel:", "shouldRunSavePanelWithAccessoryView", "fileNameExtensionWasHiddenInLastRunSavePanel",
        "keepBackupFile")
def _panel_defaults(R, obj, sel):
    R.ret(int(sel not in ("keepBackupFile", "fileNameExtensionWasHiddenInLastRunSavePanel")))


@method("NSDocument", "fileTypeFromLastRunSavePanel")
def _last_type(R, obj, sel):
    R.ret(_doc(R, obj).get("panel_type", 0) or _doc(R, obj)["type"])


@method("NSDocument", "runModalSavePanelForSaveOperation:delegate:didSaveSelector:contextInfo:")
def _run_panel(R, obj, sel):
    from .foundation_extras import url_path

    operation, target, action, info = R.x(2), R.x(3), R.x(4), R.x(5)
    st = _doc(R, obj)
    panel = R.send(R.host("NSSavePanel").addr, "savePanel")
    kinds = _items(R, R.send(obj, "writableTypesForSaveOperation:", operation))
    now = py_str(R, st["type"]) if st["type"] else ""
    kinds.sort(key=lambda t: py_str(R, t) != now)         # its own type first
    endings = {}
    for t in kinds:
        e = R.send(obj, "fileNameExtensionForType:saveOperation:", t, operation)
        if e:
            endings.setdefault(py_str(R, e).lower(), t)
    if endings:
        R.send(panel, "setAllowedFileTypes:", new_array(R, [new_string(R, e) for e in endings]))
    name = display_name(R, obj)
    if endings and not os.path.splitext(name)[1]:
        name = f"{name}.{next(iter(endings))}"
    R.send(panel, "setNameFieldStringValue:", new_string(R, name))
    if st["url"]:
        R.send(panel, "setDirectoryURL:", R.send(st["url"], "URLByDeletingLastPathComponent"))
    url = R.send(panel, "URL") if R.send(obj, "prepareSavePanel:", panel) & 0xFF and R.send(panel, "runModal") == 1 else 0
    if not url:
        return _tell(R, target, action, obj, 0, info)
    ending = os.path.splitext(url_path(R, url))[1].lstrip(".").lower()
    st["panel_type"] = endings.get(ending) or (kinds[0] if kinds else st["type"])
    kind = R.send(obj, "fileTypeFromLastRunSavePanel") or st["type"]
    R.send(obj, "saveToURL:ofType:forSaveOperation:delegate:didSaveSelector:contextInfo:", url, kind,
           SAVE_AS if operation == SAVE and not st["url"] else operation, target, action, info)


def _guest(R: Runtime, obj: int, sel: str) -> bool:
    """Whether the program overrides a step."""
    found = R.lookup(R.class_of(obj), sel)
    return bool(found) and found[0] == "guest"


def _save_to(R: Runtime, obj: int, url: int, kind: int, operation: int) -> int:
    """Go through with saving. The error, or 0 when it worked (-1: failed without one)."""
    cell = R.m.libc.malloc_(16)
    R.m.put_u64(cell, 0)
    ok = R.send(obj, "saveToURL:ofType:forSaveOperation:error:", url, kind, operation, cell) & 0xFF
    error = R.m.u64(cell)
    R.m.libc.free_(cell)
    return 0 if ok else error or -1


@method("NSDocument", "saveToURL:ofType:forSaveOperation:delegate:didSaveSelector:contextInfo:")
def _save_delegate(R, obj, sel):
    url, kind, operation, target, action, info = (R.x(i) for i in range(2, 8))
    if _guest(R, obj, "saveToURL:ofType:forSaveOperation:completionHandler:"):
        # a program of today overrides the one with a block: it is what gets called
        done = host_block(R, lambda L: _told(R, obj, L.arg(1), target, action, info))
        return R.send(obj, "saveToURL:ofType:forSaveOperation:completionHandler:", url, kind, operation, done)
    _told(R, obj, _save_to(R, obj, url, kind, operation), target, action, info)


def _told(R: Runtime, obj: int, error: int, target: int, action: int, info: int) -> None:
    if error not in (0, -1):
        R.send(obj, "presentError:", error)
    _tell(R, target, action, obj, int(not error), info)


@method("NSDocument", "saveToURL:ofType:forSaveOperation:completionHandler:")
def _save_block(R, obj, sel):
    url, kind, operation, block = R.x(2), R.x(3), R.x(4), R.x(5)
    block = R.m.call(R.m.stub_for("__Block_copy"), block) if block else 0
    error = _save_to(R, obj, url, kind, operation)
    if error == -1:
        error = R.send(R.host("NSError").addr, "errorWithDomain:code:userInfo:", new_string(R, "NSCocoaErrorDomain"), 512, 0)
    if block:
        call_block(R, block, error)


@method("NSDocument", "saveToURL:ofType:forSaveOperation:error:")
def _save_error(R, obj, sel):
    url, kind, operation, error = R.x(2), R.x(3), R.x(4), R.x(5)
    if not R.send(obj, "writeSafelyToURL:ofType:forSaveOperation:error:", url, kind, operation, error) & 0xFF:
        return R.ret(0)
    if operation in (SAVE, SAVE_AS):
        if operation == SAVE_AS or not _doc(R, obj)["url"]:
            R.send(obj, "setFileURL:", url)
            R.send(obj, "setFileType:", kind)
            R.send(_controller(R), "noteNewRecentDocumentURL:", url)
        R.send(obj, "setFileModificationDate:", R.send(R.host("NSDate").addr, "date"))
        R.send(obj, "updateChangeCount:", CLEARED)
        _sync_titles(R, obj)
    R.ret(1)


@method("NSDocument", "writeSafelyToURL:ofType:forSaveOperation:error:")
def _write_safely(R, obj, sel):
    """Write beside the file, then put it in its place: a failure leaves what was there."""
    from .file_attributes import carry_over
    from .foundation_extras import file_url, new_url, url_path

    url, kind, operation, error = R.x(2), R.x(3), R.x(4), R.x(5)
    path = url_path(R, url).rstrip("/")
    host = R.m.map_path(path)
    folder, name = os.path.split(path)
    stem, ending = os.path.splitext(name)
    aside = f"{folder}/.{stem}.saving{ending}"
    aside_host = R.m.map_path(aside)
    old = _doc(R, obj)["url"] if operation == SAVE else 0
    ok = R.send(obj, "writeToURL:ofType:forSaveOperation:originalContentsURL:error:", new_url(R, file_url(aside)), kind,
                operation, old, error) & 0xFF
    try:
        if ok and os.path.lexists(aside_host):
            if os.path.lexists(host):
                carry_over(host, aside_host)
                if os.path.isdir(host) and not os.path.islink(host):
                    shutil.rmtree(host)
            os.replace(aside_host, host)
    except OSError as e:
        ok = 0
        if error:
            fill_error(R, error, "NSCocoaErrorDomain", 512,
                       f"The document “{stem}” could not be saved as “{name}”: {e.strerror or e}")
    if not ok and os.path.lexists(aside_host):
        shutil.rmtree(aside_host) if os.path.isdir(aside_host) else os.remove(aside_host)
    R.ret(int(ok))


@method("NSDocument", "writeToURL:ofType:forSaveOperation:originalContentsURL:error:")
def _write_original(R, obj, sel):
    R.ret(R.send(obj, "writeToURL:ofType:error:", R.x(2), R.x(3), R.x(6)) & 0xFF)


@method("NSDocument", "writeToURL:ofType:error:")
def _write(R, obj, sel):
    from .foundation_extras import url_path

    url, kind, error = R.x(2), R.x(3), R.x(4)
    if _guest(R, obj, "writeToFile:ofType:"):             # from before there were URLs
        return R.ret(R.send(obj, "writeToFile:ofType:", new_string(R, url_path(R, url)), kind) & 0xFF)
    wrapper = R.send(obj, "fileWrapperOfType:error:", kind, error)
    R.ret(R.send(wrapper, "writeToURL:options:originalContentsURL:error:", url, 0, 0, error) & 0xFF if wrapper else 0)


@method("NSDocument", "fileWrapperOfType:error:")
def _file_wrapper(R, obj, sel):
    kind, error = R.x(2), R.x(3)
    if _guest(R, obj, "fileWrapperRepresentationOfType:"):
        return R.ret(R.send(obj, "fileWrapperRepresentationOfType:", kind))
    data = R.send(obj, "dataOfType:error:", kind, error)
    R.ret(R.send(R.send(R.host("NSFileWrapper").addr, "alloc"), "initRegularFileWithContents:", data) if data else 0)


@method("NSDocument", "dataOfType:error:")
def _data(R, obj, sel):
    if _guest(R, obj, "dataRepresentationOfType:"):
        return R.ret(R.send(obj, "dataRepresentationOfType:", R.x(2)))
    if R.x(3):
        fill_error(R, R.x(3), "NSCocoaErrorDomain", 512, "The document could not be saved.")
    R.ret(0)


@method("NSDocument", "fileAttributesToWriteToURL:ofType:forSaveOperation:originalContentsURL:error:")
def _attributes(R, obj, sel):
    from .foundation_collections import new_dictionary

    R.ret(new_dictionary(R, []))


# ======================================================================= reverting

@method("NSDocument", "revertDocumentToSaved:")
def _revert(R, obj, sel):
    url, kind = R.send(obj, "fileURL"), R.send(obj, "fileType")
    if not url:
        return
    if R.send(obj, "isDocumentEdited") & 0xFF and appkit.gui(R).message_box(
            f"Do you want to revert to the last saved version of the document “{display_name(R, obj)}”?",
            "Your current changes will be lost.", ["Revert", "Cancel"]) != 0:
        return
    cell = R.m.libc.malloc_(16)
    R.m.put_u64(cell, 0)
    ok, error = R.send(obj, "revertToContentsOfURL:ofType:error:", url, kind, cell) & 0xFF, R.m.u64(cell)
    R.m.libc.free_(cell)
    if not ok and error:
        R.send(obj, "presentError:", error)


@method("NSDocument", "revertToContentsOfURL:ofType:error:")
def _revert_to(R, obj, sel):
    from .appkit_document import _read_into

    if not _read_into(R, obj, R.x(2), R.x(3), R.x(4)):
        return R.ret(0)
    st = _doc(R, obj)
    if st["undo"]:
        R.send(st["undo"], "removeAllActions")
    R.send(obj, "updateChangeCount:", CLEARED)
    R.ret(1)


# ======================================================================= closing

def ask_to_save(R: Runtime, obj: int) -> Optional[bool]:
    """Before unsaved changes are lost. True: save, False: lose them, None: stay."""
    name = display_name(R, obj)
    chosen = appkit.gui(R).message_box(f"Do you want to save the changes you made in the document “{name}”?",
                                       "Your changes will be lost if you don’t save them.", ["Save", "Cancel", "Don’t Save"])
    return {0: True, 2: False}.get(chosen)


@method("NSDocument", "canCloseDocumentWithDelegate:shouldCloseSelector:contextInfo:")
def _can_close(R, obj, sel):
    target, action, info = R.x(2), R.x(3), R.x(4)
    if not R.send(obj, "isDocumentEdited") & 0xFF:
        return _tell(R, target, action, obj, 1, info)
    answer = ask_to_save(R, obj)
    if answer:
        return R.send(obj, "saveDocumentWithDelegate:didSaveSelector:contextInfo:", target, action, info)
    _tell(R, target, action, obj, int(answer is False), info)


@method("NSDocument", "shouldCloseWindowController:delegate:shouldCloseSelector:contextInfo:")
def _should_close_window(R, obj, sel):
    wc, target, action, info = R.x(2), R.x(3), R.x(4), R.x(5)
    others = [c for c in _doc(R, obj)["controllers"] if c != wc]
    if others and not R.send(wc, "shouldCloseDocument") & 0xFF:
        return _tell(R, target, action, obj, 1, info)
    R.send(obj, "canCloseDocumentWithDelegate:shouldCloseSelector:contextInfo:", target, action, info)


@method("NSWindowController", "shouldCloseDocument")
def _wc_closes(R, obj, sel):
    R.ret(R.state.get(("props", obj), {}).get("shouldCloseDocument", (0, 0.0))[0] & 0xFF)


@method("NSWindowController", "setShouldCloseDocument:")
def _wc_set_closes(R, obj, sel):
    R.state.setdefault(("props", obj), {})["shouldCloseDocument"] = (R.x(2) & 0xFF, 0.0)


def document_of(R: Runtime, win: int) -> int:
    controller = R.state.get(("window-controller", win), 0)
    d = R.send(controller, "document") if controller and R.responds(controller, "document") else 0
    return d if d and R.is_kind(d, "NSDocument") else 0


@method("NSDocumentAnswer", "document:shouldClose:contextInfo:")
def _answer(R, obj, sel):
    st, d, yes = R.state[("answer", obj)], R.x(2), R.x(3) & 0xFF
    st["yes"] = bool(yes)
    if yes and st["then"] is not None:
        st["then"](d)


def ask_document(R: Runtime, win: int) -> bool:
    """A window of a document is to close: the document says whether it may, now or later. True: it has none."""
    d = document_of(R, win)
    if not d:
        return True
    wc = R.state[("window-controller", win)]

    def close(doc: int) -> None:
        others = [c for c in _doc(R, doc)["controllers"] if c != wc]
        if others and not R.send(wc, "shouldCloseDocument") & 0xFF:
            _doc(R, doc)["controllers"] = others
            return appkit.close_window(R, win)
        R.send(doc, "close")
        if not appkit.window(R, win).closed:
            appkit.close_window(R, win)
    helper = R.alloc(R.host("NSDocumentAnswer"))
    R.state[("answer", helper)] = {"then": close, "yes": False}
    R.send(d, "shouldCloseWindowController:delegate:shouldCloseSelector:contextInfo:", wc, helper,
           R.sel("document:shouldClose:contextInfo:"), 0)
    return False                                          # (close() has done it, or will)


def review_all(R: Runtime) -> bool:
    """Before the program quits: every document with unsaved changes is asked. False: stay."""
    for d in list(R.data_cells.get("open_documents", [])):
        if ("document", d) not in R.state or not R.send(d, "isDocumentEdited") & 0xFF:
            continue
        helper = R.alloc(R.host("NSDocumentAnswer"))
        st = R.state[("answer", helper)] = {"then": None, "yes": False}
        R.send(d, "canCloseDocumentWithDelegate:shouldCloseSelector:contextInfo:", helper,
               R.sel("document:shouldClose:contextInfo:"), 0)
        if not st["yes"]:
            return False
    return True

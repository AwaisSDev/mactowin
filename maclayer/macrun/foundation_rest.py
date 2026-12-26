"""What was still missing here and there: NSFileCoordinator and NSMetadataQuery, lists and "3 hours ago" in words, hard links, NSURLCache's
sizes, radio buttons made in one call, opening files with a certain program."""

from __future__ import annotations

import os

from . import appkit
from .foundation import new_array, new_string, post_notification, py_str
from .foundation_collections import _cls_new, _items, _new
from .foundation_extras import _path_arg, _set_error, url_path
from .icu_formats import SPANS, listed, relative
from .objc import _HOST_CLASSES, Runtime, call_block, classmethod_, host_block, host_class, method

for _name, _super in (("NSFileCoordinator", "NSObject"), ("NSFileAccessIntent", "NSObject"), ("NSMetadataQuery", "NSObject"),
                      ("NSMetadataItem", "NSObject"), ("NSAccessibilityCustomAction", "NSObject")):
    host_class(_name, _super)


def _state(R: Runtime, obj: int) -> dict:
    st = R.state.get(obj)
    if not isinstance(st, dict):
        st = R.state[obj] = {}
    return st


# ======================================================================= NSFileCoordinator
# It lets programs that show the same file take turns. Nobody else here takes part: each may at once.
@method("NSFileCoordinator", "initWithFilePresenter:")
def _coordinator(R, obj, sel):
    _state(R, obj)["presenter"] = R.x(2)
    R.ret(obj)


def _presenters(R: Runtime) -> list:
    return R.data_cells.setdefault("file-presenters", [])


@_cls_new("NSFileCoordinator", "addFilePresenter:", "removeFilePresenter:")
def _present(R, cls, sel):
    known, p = _presenters(R), R.x(2)
    if sel[0] == "a" and p not in known:
        R.send(p, "retain")
        known.append(p)
    elif sel[0] == "r" and p in known:
        known.remove(p)
        R.send(p, "release")


@_cls_new("NSFileCoordinator", "filePresenters")
def _all_presenters(R, cls, sel):
    R.ret(new_array(R, _presenters(R)))


@method("NSFileCoordinator", "coordinateReadingItemAtURL:options:error:byAccessor:", "coordinateWritingItemAtURL:options:error:byAccessor:")
def _coordinate(R, obj, sel):
    if not _state(R, obj).get("over") and R.x(5):
        call_block(R, R.x(5), R.x(2))


@method("NSFileCoordinator", "coordinateReadingItemAtURL:options:writingItemAtURL:options:error:byAccessor:",
        "coordinateWritingItemAtURL:options:writingItemAtURL:options:error:byAccessor:")
def _coordinate_two(R, obj, sel):
    if not _state(R, obj).get("over") and R.x(7):
        call_block(R, R.x(7), R.x(2), R.x(4))


@method("NSFileCoordinator", "prepareForReadingItemsAtURLs:options:writingItemsAtURLs:options:error:byAccessor:")
def _prepare(R, obj, sel):
    if R.x(7):
        call_block(R, R.x(7), host_block(R, lambda *a: None))


@method("NSFileCoordinator", "coordinateAccessWithIntents:queue:byAccessor:")
def _coordinate_later(R, obj, sel):
    queue, block = R.x(3), R.send(R.x(4), "copy")
    R.send(queue, "addOperationWithBlock:", host_block(R, lambda *a: call_block(R, block, 0)))


@method("NSFileCoordinator", "cancel")
def _cancel(R, obj, sel):
    _state(R, obj)["over"] = True


@method("NSFileCoordinator", "itemAtURL:willMoveToURL:", "itemAtURL:didMoveToURL:", "itemAtURL:didChangeUbiquityAttributes:")
def _told(R, obj, sel):
    pass


@method("NSFileCoordinator", "setPurposeIdentifier:")
def _set_purpose(R, obj, sel):
    _state(R, obj)["purpose"] = py_str(R, R.x(2)) if R.x(2) else ""


@method("NSFileCoordinator", "purposeIdentifier")
def _purpose(R, obj, sel):
    R.ret(new_string(R, _state(R, obj).get("purpose", "")))


@_cls_new("NSFileAccessIntent", "readingIntentWithURL:options:", "writingIntentWithURL:options:")
def _intent(R, cls, sel):
    obj = R.alloc(R.by_addr[cls])
    R.state[obj] = {"url": R.send(R.x(2), "retain")}
    R.ret(obj)


@method("NSFileAccessIntent", "URL")
def _intent_url(R, obj, sel):
    R.ret(_state(R, obj).get("url", 0))


# ======================================================================= NSMetadataQuery: Spotlight, which knows of nothing here
@method("NSMetadataQuery", "setPredicate:", "setSearchScopes:", "setSortDescriptors:", "setValueListAttributes:", "setGroupingAttributes:",
        "setSearchItems:", "setDelegate:", "setOperationQueue:", "setNotificationBatchingInterval:")
def _query_set(R, obj, sel):
    if sel != "setNotificationBatchingInterval:":
        _state(R, obj)[sel] = R.send(R.x(2), "retain") if R.x(2) and sel != "setDelegate:" else R.x(2)


@method("NSMetadataQuery", "predicate", "searchScopes", "sortDescriptors", "valueListAttributes", "groupingAttributes", "searchItems",
        "delegate", "operationQueue")
def _query_get(R, obj, sel):
    R.ret(_state(R, obj).get(f"set{sel[0].upper()}{sel[1:]}:", 0))


@method("NSMetadataQuery", "startQuery")
def _query_start(R, obj, sel):
    from .dispatch import later

    st = _state(R, obj)
    if st.get("started") or not st.get("setPredicate:"):
        return R.ret(0)
    st["started"] = True
    R.send(obj, "retain")

    def gathered() -> None:
        post_notification(R, "NSMetadataQueryDidStartGatheringNotification", obj)
        st["done"] = True
        post_notification(R, "NSMetadataQueryDidFinishGatheringNotification", obj)
        R.send(obj, "release")
    later(R, 0.0, gathered)
    R.ret(1)


@method("NSMetadataQuery", "stopQuery", "enableUpdates", "disableUpdates")
def _query_stop(R, obj, sel):
    if sel == "stopQuery":
        _state(R, obj)["stopped"] = True


@method("NSMetadataQuery", "isStarted", "isStopped", "isGathering", "resultCount", "indexOfResult:")
def _query_flag(R, obj, sel):
    st = _state(R, obj)
    R.ret({"isStarted": int(bool(st.get("started"))), "isStopped": int(bool(st.get("stopped"))), "resultCount": 0,
           "isGathering": int(bool(st.get("started") and not st.get("done"))), "indexOfResult:": 0x7FFFFFFFFFFFFFFF}[sel])


@method("NSMetadataQuery", "results", "groupedResults")
def _query_results(R, obj, sel):
    R.ret(new_array(R, []))


# ======================================================================= NSListFormatter
@_cls_new("NSListFormatter", "localizedStringByJoiningStrings:")
def _join(R, cls, sel):
    R.ret(new_string(R, listed([py_str(R, s) for s in _items(R, R.x(2))], 0, 0)))


@method("NSListFormatter", "setItemFormatter:")
def _set_item_formatter(R, obj, sel):
    _state(R, obj)["formatter"] = R.send(R.x(2), "retain") if R.x(2) else 0


@method("NSListFormatter", "itemFormatter")
def _item_formatter(R, obj, sel):
    R.ret(_state(R, obj).get("formatter", 0))


@method("NSListFormatter", "stringFromItems:", "stringForObjectValue:")
def _list(R, obj, sel):
    if not R.x(2) or not R.is_kind(R.x(2), "NSArray"):
        return R.ret(0)
    f, texts = _state(R, obj).get("formatter", 0), []
    for item in _items(R, R.x(2)):
        text = R.send(f, "stringForObjectValue:", item) if f else 0
        texts.append(py_str(R, text or (item if R.is_kind(item, "NSString") else R.send(item, "description"))))
    R.ret(new_string(R, listed(texts, 0, 0)))


# ======================================================================= NSRelativeDateTimeFormatter (in English)
SIZES = (("year", 31557600), ("month", 2629800), ("week", 604800), ("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1))
FULL, SPELLED, SHORT, ABBREVIATED = range(4)              # NSRelativeDateTimeFormatterUnitsStyle


def _in_words(unit: str, n: float, named: bool, style: int) -> str:
    return relative(float(n), SPANS.index(unit), {SHORT: 1, ABBREVIATED: 2}.get(style, 0), named, style == SPELLED)


def _seconds_in_words(seconds: float, named: bool, style: int) -> str:
    for unit, size in SIZES:
        n = int(abs(seconds) / size + 1e-9)
        if n or unit == "second":
            return _in_words(unit, -n if n and seconds < 0 else -0.0 if seconds < 0 else n, named, style)
    return ""


@method("NSRelativeDateTimeFormatter", "setDateTimeStyle:", "setUnitsStyle:", "setFormattingContext:", "setLocale:", "setCalendar:")
def _relative_set(R, obj, sel):
    _state(R, obj)[sel] = R.x(2)


@method("NSRelativeDateTimeFormatter", "dateTimeStyle", "unitsStyle", "formattingContext")
def _relative_get(R, obj, sel):
    R.ret(_state(R, obj).get(f"set{sel[0].upper()}{sel[1:]}:", 0))


def _style(R: Runtime, obj: int) -> tuple:
    st = _state(R, obj)
    return bool(st.get("setDateTimeStyle:")), st.get("setUnitsStyle:", FULL)


@method("NSRelativeDateTimeFormatter", "localizedStringForDate:relativeToDate:")
def _relative(R, obj, sel):
    from .foundation_time import date_value

    R.ret(new_string(R, _seconds_in_words(date_value(R, R.x(2)) - date_value(R, R.x(3)), *_style(R, obj))))


@method("NSRelativeDateTimeFormatter", "localizedStringFromTimeInterval:")
def _relative_interval(R, obj, sel):
    R.ret(new_string(R, _seconds_in_words(R.d(0), *_style(R, obj))))


@method("NSRelativeDateTimeFormatter", "stringForObjectValue:")
def _relative_object(R, obj, sel):
    import time

    from .foundation_time import date_value

    R.ret(new_string(R, _seconds_in_words(date_value(R, R.x(2)) - time.time(), *_style(R, obj))) if R.x(2) and R.is_kind(R.x(2), "NSDate") else 0)


@method("NSRelativeDateTimeFormatter", "localizedStringFromDateComponents:")
def _relative_components(R, obj, sel):
    c, text = R.x(2), ""
    for unit, _size in SIZES:
        n = R.send(c, "weekOfYear" if unit == "week" else unit)
        n -= (n >> 63) << 64
        if n != 0x7FFFFFFFFFFFFFFF and (n or unit == "second" and not text):
            text = _in_words(unit, n, *_style(R, obj))
            break
    R.ret(new_string(R, text))


# ======================================================================= files, caches, buttons
@method("NSFileManager", "linkItemAtURL:toURL:error:", "linkItemAtPath:toPath:error:")
def _link(R, obj, sel):
    here, there = (R.m.map_path(_path_arg(R, R.x(i))) for i in (2, 3))
    try:
        if os.path.isdir(here):                            # (a folder: a new one, with links to what is in it)
            os.makedirs(there)
            for folder, _folders, files in os.walk(here):
                to = os.path.join(there, os.path.relpath(folder, here))
                os.makedirs(to, exist_ok=True)
                for f in files:
                    os.link(os.path.join(folder, f), os.path.join(to, f))
        else:
            os.link(here, there)
        R.ret(1)
    except OSError as e:
        _set_error(R, R.x(4), str(e), 516 if isinstance(e, FileExistsError) else 4 if isinstance(e, FileNotFoundError) else 512)
        R.ret(0)


@method("NSURLCache", "initWithMemoryCapacity:diskCapacity:diskPath:", "initWithMemoryCapacity:diskCapacity:directoryURL:")
def _cache_init(R, obj, sel):
    _state(R, obj).update(memory=R.x(2), disk=R.x(3))
    R.ret(obj)


@method("NSURLCache", "memoryCapacity", "diskCapacity")
def _cache_size(R, obj, sel):
    R.ret(_state(R, obj).get("memory" if sel[0] == "m" else "disk", 512_000 if sel[0] == "m" else 10_000_000))


@method("NSURLCache", "setMemoryCapacity:", "setDiskCapacity:")
def _cache_set_size(R, obj, sel):
    _state(R, obj)["memory" if sel[3] == "M" else "disk"] = R.x(2)


@_cls_new("NSURLCache", "setSharedURLCache:")
def _set_shared_cache(R, cls, sel):
    R.data_cells["url-cache"] = R.send(R.x(2), "retain")


@classmethod_("NSButton", "radioButtonWithTitle:target:action:")
def _radio(R, cls, sel):
    v = appkit._make_control(R, cls, "radio", py_str(R, R.x(2)), (0.0, 0.0, 30.0 + 8 * len(py_str(R, R.x(2))), 18.0))
    v.target, v.action = R.x(3), R.sel_name(R.x(4)) if R.x(4) else None
    R.ret(v.obj)


@_new("NSWorkspace", "openURLs:withApplicationAtURL:configuration:completionHandler:")
def _open_with(R, obj, sel):
    from .appkit_extras import _host_open

    for u in _items(R, R.x(2)):                            # (with what this computer opens such a file with: the Mac program is not there)
        _host_open(R.m.map_path(url_path(R, u)) if R.send(u, "isFileURL") & 0xFF else py_str(R, R.send(u, "absoluteString")))
    if R.x(5):
        call_block(R, R.x(5), 0, 0)


# ======================================================================= what VoiceOver would offer
@method("NSAccessibilityCustomAction", "initWithName:handler:", "initWithName:target:selector:")
def _action_init(R, obj, sel):
    _state(R, obj).update(name=py_str(R, R.x(2)), handler=R.send(R.x(3), "copy") if sel.endswith("handler:") and R.x(3) else 0)
    R.ret(obj)


@method("NSAccessibilityCustomAction", "name")
def _action_name(R, obj, sel):
    R.ret(new_string(R, _state(R, obj).get("name", "")))


@method("NSAccessibilityCustomAction", "setName:", "setHandler:")
def _action_set(R, obj, sel):
    _state(R, obj)[sel[3:-1].lower()] = (R.send(R.x(2), "copy") if R.x(2) else 0) if "Handler" in sel else py_str(R, R.x(2)) if R.x(2) else ""


@method("NSAccessibilityCustomAction", "handler")
def _action_handler(R, obj, sel):
    R.ret(_state(R, obj).get("handler", 0))


@_new("NSWorkspace", "URLsForApplicationsWithBundleIdentifier:", "URLsForApplicationsToOpenURL:", "URLsForApplicationsToOpenContentType:")
def _apps_with(R, obj, sel):
    R.ret(new_array(R, []))                                # (there is no list of installed Mac programs)


# ======================================================================= the Finder's extensions: there is no Finder
host_class("FIFinderSyncController", "NSExtensionContext" if "NSExtensionContext" in _HOST_CLASSES else "NSObject")


@_cls_new("FIFinderSyncController", "defaultController")
def _finder(R, cls, sel):
    R.ret(R.data_cells.get("finder-sync") or R.data_cells.setdefault("finder-sync", R.alloc(R.by_addr[cls])))


@_cls_new("FIFinderSyncController", "isExtensionEnabled", "showExtensionManagementInterface")
def _finder_extension(R, cls, sel):
    R.ret(0)


@method("FIFinderSyncController", "directoryURLs", "selectedItemURLs", "targetedURL")
def _finder_get(R, obj, sel):
    R.ret(_state(R, obj).get(sel, 0))


@method("FIFinderSyncController", "setDirectoryURLs:", "setBadgeImage:label:forBadgeIdentifier:", "setBadgeIdentifier:forURL:")
def _finder_set(R, obj, sel):
    if sel == "setDirectoryURLs:":
        _state(R, obj)["directoryURLs"] = R.send(R.x(2), "retain") if R.x(2) else 0

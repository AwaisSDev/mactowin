"""Launch Services and what stands near it: which program opens what, the kinds of files, the Process Manager's
numbers, Core Foundation's and AppKit's plain alerts, system sounds, bookmarks, and 3D transforms.

There are no other Mac programs here: files and addresses are opened by Windows, with the program it has for
them, so nothing is ever found when a program asks which application that is."""

from __future__ import annotations

import math
import os
import struct

from .foundation import new_array, new_string, py_str, set_error
from .libsystem import libc
from .objc import Runtime

NOT_FOUND, NO_PERMISSION = -10814, -54


def _R(L) -> Runtime:
    return L.m.objc


def _err(L, code: int) -> None:
    L.ret(code & 0xFFFFFFFF)


# ======================================================================= Launch Services

@libc("LSCopyDefaultApplicationURLForURL", "LSCopyDefaultApplicationURLForContentType")
def _default_application(L):
    set_error(_R(L), L.arg(2), "NSOSStatusErrorDomain", NOT_FOUND, "No application knows how to open it.")
    L.ret(0)


@libc("LSCopyApplicationURLsForURL", "LSCopyApplicationURLsForBundleIdentifier", "LSCopyDefaultHandlerForURLScheme",
      "LSCopyDefaultRoleHandlerForContentType", "LSCopyAllHandlersForURLScheme", "LSCopyAllRoleHandlersForContentType")
def _no_applications(L):
    L.ret(0)


@libc("LSSetDefaultHandlerForURLScheme", "LSSetDefaultRoleHandlerForContentType")
def _set_handler(L):
    _err(L, NO_PERMISSION)                                # (that is for the user to choose, in Windows' settings)


@libc("LSFindApplicationForInfo", "LSGetApplicationForURL", "LSGetApplicationForInfo")
def _find(L):
    _err(L, NOT_FOUND)


@libc("LSRegisterURL", "LSRegisterFSRef", "LSSetExtensionHiddenForURL")
def _register(L):
    _err(L, 0)


@libc("LSOpenCFURLRef")
def _open(L):
    R = _R(L)
    ok = R.send(R.send(R.host("NSWorkspace").addr, "sharedWorkspace"), "openURL:", L.arg(0)) & 0xFF if L.arg(0) else 0
    if L.arg(1):
        L.m.put_u64(L.arg(1), 0)
    _err(L, 0 if ok else NOT_FOUND)


@libc("LSOpenURLsWithRole", "LSOpenFromURLSpec")
def _open_all(L):
    # (urls, role, ...) or ({application, urls, ...} *, *application)
    from .foundation_collections import _items

    R = _R(L)
    urls = L.arg(0) if L.stub_kind.endswith("Role") else L.m.u64(L.arg(0) + 8)
    shared = R.send(R.host("NSWorkspace").addr, "sharedWorkspace")
    ok = [R.send(shared, "openURL:", u) & 0xFF for u in (_items(R, urls) if urls else [])]
    _err(L, 0 if ok and all(ok) else NOT_FOUND)


@libc("_LSCopyAllApplicationURLs")
def _all(L):
    R = _R(L)
    if L.arg(0):
        L.m.put_u64(L.arg(0), new_array(R, [R.send(R.send(R.host("NSBundle").addr, "mainBundle"), "bundleURL")]))
    _err(L, 0)


def _path(R: Runtime, url: int) -> str:
    from .foundation_extras import url_path

    return url_path(R, url)


PACKAGES = (".app", ".bundle", ".framework", ".plugin", ".rtfd", ".pkg", ".mpkg", ".prefPane", ".qlgenerator", ".xcodeproj")


@libc("LSCopyItemInfoForURL")
def _item_info(L):
    # (url, wanted, {flags, type, creator, extension} *)
    R = _R(L)
    path = _path(R, L.arg(0)).rstrip("/")
    host, name = R.m.map_path(path), path.rsplit("/", 1)[-1]
    if not os.path.lexists(host):
        return _err(L, -43)                               # fnfErr
    dot = name.rfind(".")
    extension = name[dot + 1:] if dot > 0 else ""
    if os.path.isdir(host):
        package = name.endswith(PACKAGES)
        flags = 8 | 2 * package | 4 * name.endswith(".app")
    else:
        flags = 1 | 4 * os.access(host, os.X_OK)
    flags |= 0x20 * os.path.islink(host) | 0x40 * name.startswith(".")
    L.m.write(L.arg(2), struct.pack("<III4xQ", flags, 0, 0, new_string(R, extension) if extension and L.arg(1) & 1 else 0))
    _err(L, 0)


def kind_string(name: str, folder: bool) -> str:
    """What the Finder's Kind column says."""
    if folder:
        return "Application" if name.endswith(".app") else "Package" if name.endswith(PACKAGES) else "Folder"
    extension = name.rsplit(".", 1)[-1].lower() if "." in name[1:] else ""
    known = {"txt": "Plain Text Document", "rtf": "Rich Text Document", "html": "HTML text", "htm": "HTML text",
             "pdf": "PDF document", "png": "PNG image", "jpg": "JPEG image", "jpeg": "JPEG image", "gif": "GIF image",
             "tiff": "TIFF image", "tif": "TIFF image", "zip": "ZIP archive", "dmg": "Disk Image", "md": "Markdown Document",
             "xml": "XML text", "json": "JSON", "csv": "comma-separated values", "mp3": "MP3 audio", "mov": "QuickTime movie",
             "mp4": "MPEG-4 movie", "plist": "property list", "swift": "Swift Source", "py": "Python Source",
             "c": "C Source", "h": "C Header Source", "m": "Objective-C Source", "sh": "shell script", "log": "Log File"}
    return known.get(extension) or (f"{extension.upper()} file" if extension else "Document")


@libc("LSCopyKindStringForURL")
def _kind(L):
    R = _R(L)
    path = _path(R, L.arg(0)).rstrip("/")
    L.m.put_u64(L.arg(1), new_string(R, kind_string(path.rsplit("/", 1)[-1], os.path.isdir(R.m.map_path(path)))))
    _err(L, 0)


@libc("LSCopyKindStringForTypeInfo", "LSCopyKindStringForMIMEType")
def _kind_of_type(L):
    # (type, creator, extension, *kind) or (MIME type, *kind)
    R, info = _R(L), L.stub_kind.endswith("Info")
    text = py_str(R, L.arg(2)) if info and L.arg(2) else ""
    L.m.put_u64(L.arg(3 if info else 1), new_string(R, kind_string("x." + text if text else "x", False)))
    _err(L, 0)


@libc("UTCreateStringForOSType")
def _os_type(L):
    n = L.arg(0) & 0xFFFFFFFF
    L.ret(new_string(_R(L), n.to_bytes(4, "big").decode("mac_roman") if n else ""))


@libc("UTGetOSTypeFromString")
def _os_type_from(L):
    raw = py_str(_R(L), L.arg(0)).encode("mac_roman", "replace") if L.arg(0) else b""
    L.ret(int.from_bytes(raw, "big") if len(raw) == 4 else 0)


# ======================================================================= the Process Manager

OURS = struct.pack("<II", 0, 2)                           # kCurrentProcess


@libc("GetCurrentProcess", "GetFrontProcess", "MacGetCurrentProcess")
def _current(L):
    L.m.write(L.arg(0), OURS)
    _err(L, 0)


@libc("GetProcessPID")
def _process_pid(L):
    L.m.write(L.arg(1), struct.pack("<I", os.getpid() & 0xFFFFFFFF))
    _err(L, 0)


@libc("GetProcessForPID")
def _process_for(L):
    if L.arg(0) & 0xFFFFFFFF != os.getpid() & 0xFFFFFFFF:
        return _err(L, -600)
    L.m.write(L.arg(1), OURS)
    _err(L, 0)


@libc("SameProcess")
def _same(L):
    a, b = (bytes(L.m.read(L.arg(i), 8)) for i in (0, 1))
    L.m.write(L.arg(2), bytes([int(a == b)]))
    _err(L, 0)


@libc("SetFrontProcess", "SetFrontProcessWithOptions", "TransformProcessType", "ShowHideProcess", "WakeUpProcess")
def _process_done(L):
    _err(L, 0)


# ======================================================================= alerts without an object

def _ask(R: Runtime, title: str, text: str, buttons) -> int:
    from .appkit import gui

    return gui(R).message_box(title, text, [b for b in buttons if b] or ["OK"])


@libc("NSRunAlertPanel", "NSRunInformationalAlertPanel", "NSRunCriticalAlertPanel")
def _run_alert(L):
    # (title, format, default, alternate, other, ...) -> 1, 0, -1
    from .foundation import ns_format

    R = _R(L)
    title, form, *names = (py_str(R, L.arg(i)) if L.arg(i) else "" for i in range(5))
    names[0] = names[0] or "OK"
    values = [v for v, n in zip((1, 0, -1), names) if n]
    text = ns_format(R, form, R.m.sp) if form else ""
    L.ret(values[_ask(R, title, text, names)])


def _notification_text(R: Runtime, value: int) -> str:
    return py_str(R, value) if value else ""


@libc("CFUserNotificationDisplayAlert")
def _cf_alert(L):
    # (timeout, flags, icon, sound, localization, header, message, default, alternate, other, *response)
    R = _R(L)
    header, message, default, alternate = (_notification_text(R, L.arg(i)) for i in (4, 5, 6, 7))
    other, response = L.m.u64(L.m.sp), L.m.u64(L.m.sp + 8)
    names = [default or "OK", alternate, _notification_text(R, other)]
    chosen = [i for i, n in enumerate(names) if n][_ask(R, header, message, names)]
    if response:
        L.m.write(response, struct.pack("<Q", chosen))
    L.ret(0)


@libc("CFUserNotificationDisplayNotice")
def _cf_notice(L):
    R = _R(L)
    header, message, default = (_notification_text(R, L.arg(i)) for i in (4, 5, 6))
    _ask(R, header, message, [default or "OK"])
    L.ret(0)


# ======================================================================= system sounds

@libc("AudioServicesCreateSystemSoundID")
def _sound_create(L):
    R = _R(L)
    sound = R.send(R.send(R.host("NSSound").addr, "alloc"), "initWithContentsOfURL:byReference:", L.arg(0), 0)
    if not sound:
        return _err(L, -1500)                             # kAudioServicesUnsupportedPropertyError
    sounds = R.data_cells.setdefault("system-sounds", {})
    number = 0x2000 + len(sounds)
    sounds[number] = sound
    L.m.write(L.arg(1), struct.pack("<I", number))
    _err(L, 0)


@libc("AudioServicesPlaySystemSound", "AudioServicesPlayAlertSound", "AudioServicesPlaySystemSoundWithCompletion",
      "AudioServicesPlayAlertSoundWithCompletion")
def _sound_play(L):
    R, after = _R(L), L.arg(1)
    sound = R.data_cells.get("system-sounds", {}).get(L.arg(0) & 0xFFFFFFFF)
    if sound:
        R.state[("sound", sound)].stop()                  # (from its beginning again)
        R.send(sound, "play")
    else:
        L.m.call(L.m.stub_for("_NSBeep"))
    if L.stub_kind.endswith("Completion") and after:
        L.m.call(L.m.u64(after + 16), after)


# ======================================================================= bookmarks and addresses

@libc("CFURLCreateBookmarkData", "CFURLCreateBookmarkDataFromFile")
def _bookmark(L):
    # (allocator, url, options, properties, relative to, *error) or (allocator, file, *error): what the file holds
    R = _R(L)
    if L.stub_kind.endswith("File"):
        return L.ret(R.send(R.host("NSData").addr, "dataWithContentsOfURL:", L.arg(1)))
    L.ret(R.send(L.arg(1), "bookmarkDataWithOptions:includingResourceValuesForKeys:relativeToURL:error:",
                 L.arg(2), L.arg(3), L.arg(4), L.arg(5)))


@libc("CFURLCreateByResolvingBookmarkData")
def _resolve(L):
    # (allocator, bookmark, options, relative to, properties, *stale, *error)
    R = _R(L)
    L.ret(R.send(R.host("NSURL").addr, "URLByResolvingBookmarkData:options:relativeToURL:bookmarkDataIsStale:error:",
                 L.arg(1), L.arg(2), L.arg(3), L.arg(5), L.arg(6)))


@libc("CFURLCreateWithBytes")
def _url_bytes(L):
    # (allocator, bytes, length, encoding, base)
    R = _R(L)
    text = bytes(L.m.read(L.arg(1), L.arg(2))).decode("utf-8", "replace") if L.arg(2) else ""
    L.ret(R.send(R.host("NSURL").addr, "URLWithString:relativeToURL:", new_string(R, text), L.arg(4)) if text else 0)


# ======================================================================= small things of AppKit

@libc("NSSetFocusRingStyle")
def _focus_ring_style(L):
    pass


@libc("NSAccessibilityFrameInView")
def _frame_in_view(L):
    R, view, frame = _R(L), L.arg(0), tuple(L.m.d(i) for i in range(4))
    inside = R.send(view, "convertRect:toView:", 0, fargs=frame, full=True)[2][:4]
    window = R.send(view, "window")
    on_screen = R.send(window, "convertRectToScreen:", fargs=tuple(inside), full=True)[2][:4] if window else inside
    for i, v in enumerate(on_screen):
        L.m.set_d(i, v)


# ======================================================================= CATransform3D: 4 x 4, by rows

def _t3(L, at: int):
    return struct.unpack("<16d", L.m.read(at, 128))


def _give_t3(L, at: int, values) -> None:
    L.m.write(at, struct.pack("<16d", *values))


def multiply(a, b):
    return tuple(sum(a[4 * r + k] * b[4 * k + c] for k in range(4)) for r in range(4) for c in range(4))


def scaling(x: float, y: float, z: float):
    return (x, 0, 0, 0, 0, y, 0, 0, 0, 0, z, 0, 0, 0, 0, 1)


def moving(x: float, y: float, z: float):
    return (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1)


def turning(angle: float, x: float, y: float, z: float):
    n = math.sqrt(x * x + y * y + z * z)
    if n == 0:
        return scaling(1, 1, 1)
    x, y, z, c, s = x / n, y / n, z / n, math.cos(angle), math.sin(angle)
    t = 1 - c
    return (c + x * x * t, x * y * t + z * s, x * z * t - y * s, 0, x * y * t - z * s, c + y * y * t, y * z * t + x * s, 0,
            x * z * t + y * s, y * z * t - x * s, c + z * z * t, 0, 0, 0, 0, 1)


def inverted(m):
    """By elimination; the matrix itself if it has no inverse, as Core Animation answers."""
    rows = [list(m[4 * r:4 * r + 4]) + [float(r == c) for c in range(4)] for r in range(4)]
    for c in range(4):
        pivot = max(range(c, 4), key=lambda r: abs(rows[r][c]))
        if abs(rows[pivot][c]) < 1e-300:
            return tuple(m)
        rows[c], rows[pivot] = rows[pivot], rows[c]
        rows[c] = [v / rows[c][c] for v in rows[c]]
        for r in range(4):
            if r != c:
                rows[r] = [v - rows[r][c] * p for v, p in zip(rows[r], rows[c])]
    return tuple(v for row in rows for v in row[4:])


@libc("CATransform3DMakeScale", "CATransform3DMakeTranslation", "CATransform3DMakeRotation", "CATransform3DScale",
      "CATransform3DTranslate", "CATransform3DRotate")
def _t3_make(L):
    out, d = L.m.x(8), [L.m.d(i) for i in range(4)]
    name = L.stub_kind[len("CATransform3D"):]
    made = scaling(*d[:3]) if "Scale" in name else moving(*d[:3]) if "Transl" in name else turning(*d)
    _give_t3(L, out, made if name.startswith("Make") else multiply(made, _t3(L, L.arg(0))))


@libc("CATransform3DConcat")
def _t3_concat(L):
    _give_t3(L, L.m.x(8), multiply(_t3(L, L.arg(0)), _t3(L, L.arg(1))))


@libc("CATransform3DInvert")
def _t3_invert(L):
    _give_t3(L, L.m.x(8), inverted(_t3(L, L.arg(0))))


@libc("CATransform3DIsIdentity")
def _t3_identity(L):
    L.ret(int(_t3(L, L.arg(0)) == scaling(1, 1, 1)))


@libc("CATransform3DEqualToTransform")
def _t3_equal(L):
    L.ret(int(_t3(L, L.arg(0)) == _t3(L, L.arg(1))))


@libc("CATransform3DMakeAffineTransform")
def _t3_from_affine(L):
    a, b, c, d, x, y = struct.unpack("<6d", L.m.read(L.arg(0), 48))
    _give_t3(L, L.m.x(8), (a, b, 0, 0, c, d, 0, 0, 0, 0, 1, 0, x, y, 0, 1))


@libc("CATransform3DIsAffine")
def _t3_is_affine(L):
    m = _t3(L, L.arg(0))
    L.ret(int((m[2], m[3], m[6], m[7], m[8], m[9], m[10], m[11], m[14], m[15]) == (0, 0, 0, 0, 0, 0, 1, 0, 0, 1)))


@libc("CATransform3DGetAffineTransform")
def _t3_affine(L):
    m = _t3(L, L.arg(0))
    L.m.write(L.m.x(8), struct.pack("<6d", m[0], m[1], m[4], m[5], m[12], m[13]))


# ======================================================================= older programs: other processes

@libc("GetNextProcess")
def _next_process(L):
    """After kNoProcess comes the program itself, then no other: the others are Windows programs."""
    if L.m.read(L.arg(0), 8) == bytes(8):
        L.m.write(L.arg(0), OURS)
        return _err(L, 0)
    L.m.write(L.arg(0), bytes(8))
    _err(L, -600)                                         # procNotFound


@libc("CopyProcessName")
def _process_name(L):
    R = _R(L)
    L.m.put_u64(L.arg(1), R.send(R.send(R.host("NSProcessInfo").addr, "processInfo"), "processName"))
    _err(L, 0)


@libc("GetProcessBundleLocation")
def _process_place(L):
    from .carbon_files import make_ref

    R = _R(L)
    path = R.send(R.send(R.host("NSBundle").addr, "mainBundle"), "bundlePath")
    if not path:
        return _err(L, -600)
    L.m.write(L.arg(1), make_ref(R, py_str(R, path)))
    _err(L, 0)


@libc("GetProcessInformation")
def _process_information(L):
    _err(L, -600)


@libc("FNNotify", "FNNotifyByPath")
def _folder_changed(L):
    _err(L, 0)                                            # (whoever watches the folder sees it anyway)


@libc("GetMacOSStatusCommentString", "GetMacOSStatusErrorString")
def _status_text(L):
    known = _R(L).data_cells.setdefault("status-texts", {})
    if "" not in known:
        known[""] = L.new_cstr(b"")
    L.ret(known[""])


# ======================================================================= CFDateFormatter: an NSDateFormatter

@libc("CFDateFormatterCreate")
def _cf_formatter(L):
    R = _R(L)
    locale, date, clock = L.arg(1), L.iarg(2), L.iarg(3)
    f = R.send(R.send(R.host("NSDateFormatter").addr, "alloc"), "init")
    if locale:
        R.send(f, "setLocale:", locale)
    R.send(f, "setDateStyle:", date)
    R.send(f, "setTimeStyle:", clock)
    L.ret(f)


@libc("CFDateFormatterSetFormat")
def _cf_formatter_format(L):
    _R(L).send(L.arg(0), "setDateFormat:", L.arg(1))


@libc("CFDateFormatterCreateStringWithDate")
def _cf_formatter_string(L):
    L.ret(_R(L).send(L.arg(1), "stringFromDate:", L.arg(2)))


@libc("CFDateFormatterCreateDateFromString")
def _cf_formatter_date(L):
    L.ret(_R(L).send(L.arg(1), "dateFromString:", L.arg(2)))

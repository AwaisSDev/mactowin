"""Open and save panels, shown as Windows' own file dialogs."""

from __future__ import annotations

import os
from typing import List, Optional

from .appkit import _color, gui
from .foundation import new_array, new_string, py_str
from .foundation_collections import _cls_new, _new
from .foundation_extras import file_url, new_url, url_path
from .libsystem import guest_path_str
from .objc import Runtime, call_block, classmethod_, method
from .appkit_extras import bag_value

OK, CANCEL = 1, 0

# what the panels answer before the program sets it
_DEFAULTS = {"canChooseFiles": 1, "canChooseDirectories": 0, "allowsMultipleSelection": 0, "resolvesAliases": 1,
             "canCreateDirectories": 1, "canSelectHiddenExtension": 0, "isExtensionHidden": 0, "showsHiddenFiles": 0,
             "treatsFilePackagesAsDirectories": 0, "allowsOtherFileTypes": 0, "showsTagField": 0, "accessoryView": 0,
             "isAccessoryViewDisclosed": 0, "allowedFileTypes": 0, "allowedContentTypes": 0, "message": 0,
             "canDownloadUbiquitousContents": 0, "canResolveUbiquitousConflicts": 0, "currentContentType": 0,
             "showsContentTypes": 0}
for _sel, _value in _DEFAULTS.items():
    def _getter(R, obj, sel, _d=_value):
        key = sel[2].lower() + sel[3:] if sel.startswith("is") else sel
        R.ret(bag_value(R, obj, key, _d))
    _new("NSSavePanel", _sel)(_getter)


@_new("NSSavePanel", "prompt", "nameFieldLabel", "nameFieldStringValue")
def _panel_text(R, obj, sel):
    fallback = {"prompt": "Open" if _opens(R, obj) else "Save", "nameFieldLabel": "Save As:"}.get(sel, "")
    R.ret(bag_value(R, obj, sel) or new_string(R, fallback))


@classmethod_("NSSavePanel", "savePanel", "openPanel")
def _new_panel(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init"))


@_new("NSSavePanel", "validateVisibleColumns", "ok:", "cancel:")
def _panel_nothing(R, obj, sel):
    pass


def _opens(R: Runtime, obj: int) -> bool:
    return R.is_kind(obj, "NSOpenPanel")


def _extensions(R: Runtime, obj: int) -> Optional[List[str]]:
    """The file name extensions the panel is limited to; None: any file."""
    from . import uniform_types

    out: List[str] = []
    for t in R.state.get(bag_value(R, obj, "allowedContentTypes"), []) or []:
        exts = uniform_types.matching_extensions(R, uniform_types.identifier(R, t))
        if exts is None:
            return None
        out += exts
    for t in R.state.get(bag_value(R, obj, "allowedFileTypes"), []) or []:
        name = py_str(R, t)                                  # an extension, a type identifier or an 'HFS type'
        if name in ("", "*"):
            return None
        if "." in name.lstrip("."):
            exts = uniform_types.matching_extensions(R, name)
            if exts is None:
                return None
            out += exts
        elif not name.startswith("'"):
            out.append(name.lstrip("."))
    return list(dict.fromkeys(out)) or None


def _directory(R: Runtime, obj: int) -> str:
    url = bag_value(R, obj, "directoryURL")
    return R.m.map_path(url_path(R, url)) if url else ""


def run_panel(R: Runtime, obj: int) -> int:
    """Show the dialog; the panel's answer is in its URLs afterwards."""
    save = not _opens(R, obj)
    exts = _extensions(R, obj)
    name = bag_value(R, obj, "nameFieldStringValue")
    name = py_str(R, name) if name else ""
    title = bag_value(R, obj, "message") or bag_value(R, obj, "title")
    folders = not save and bool(bag_value(R, obj, "canChooseDirectories") & 0xFF)
    files = bool(bag_value(R, obj, "canChooseFiles", 1) & 0xFF)
    delegate = R.send(obj, "delegate")
    while True:
        paths = gui(R).choose_files(save=save, title=py_str(R, title) if title else "", directory=_directory(R, obj),
                                    name=name, extensions=exts, folders=folders and not files, either=folders and files,
                                    multiple=bool(bag_value(R, obj, "allowsMultipleSelection") & 0xFF))
        if save and paths and exts and not bag_value(R, obj, "allowsOtherFileTypes") & 0xFF and \
                os.path.splitext(paths[0])[1].lstrip(".").lower() not in exts:
            paths = [paths[0] + "." + exts[0]]
        R.state[("panel", obj)] = [guest_path_str(p) for p in paths]
        if not paths or not delegate or not R.responds(delegate, "panel:validateURL:error:"):
            break
        error = R.m.alloc_data(8)
        R.m.put_u64(error, 0)
        if all(R.send(delegate, "panel:validateURL:error:", obj, _url(R, p), error) & 0xFF
               for p in R.state[("panel", obj)]):
            break
        if gui(R).answers == [] and gui(R).script:
            R.state[("panel", obj)] = []                     # a script has nothing else to choose
            break
        if R.m.u64(error):
            R.send(R.send(R.host("NSAlert").addr, "alertWithError:", R.m.u64(error)), "runModal")
    chosen = R.state[("panel", obj)]
    if chosen:
        R.state.setdefault(("props", obj), {})["directoryURL"] = (_url(R, os.path.dirname(chosen[0]) or "/"), 0.0)
        R.state[("props", obj)]["nameFieldStringValue"] = (new_string(R, os.path.basename(chosen[0])), 0.0)
    return OK if chosen else CANCEL


def _url(R: Runtime, path: str) -> int:
    return new_url(R, file_url(path, os.path.isdir(R.m.map_path(path))))


@method("NSSavePanel", "runModal")
def _panel_run(R, obj, sel):
    R.ret(run_panel(R, obj))


@_new("NSSavePanel", "runModalForDirectory:file:", "runModalForDirectory:file:types:", "runModalForTypes:")
def _panel_run_old(R, obj, sel):
    from .appkit_textkit import _set_bag

    if "Directory" in sel:
        if R.x(2):
            _set_bag(R, obj, "directoryURL", _url(R, py_str(R, R.x(2))))
        if R.x(3):
            _set_bag(R, obj, "nameFieldStringValue", R.x(3))
    types = R.x(2) if sel == "runModalForTypes:" else R.x(4) if "types:" in sel else 0
    if types:
        _set_bag(R, obj, "allowedFileTypes", types)
    R.ret(run_panel(R, obj))


@method("NSSavePanel", "beginSheetModalForWindow:completionHandler:", "beginWithCompletionHandler:")
def _panel_begin(R, obj, sel):
    from .dispatch import later

    block = R.x(3) if "Window" in sel else R.x(2)
    block = R.m.call(R.m.stub_for("__Block_copy"), block) if block else 0

    def run():
        code = run_panel(R, obj)
        if block:
            call_block(R, block, code)
    later(R, 0.0, run)


@_new("NSSavePanel", "beginSheetForDirectory:file:modalForWindow:modalDelegate:didEndSelector:contextInfo:",
      "beginSheetForDirectory:file:types:modalForWindow:modalDelegate:didEndSelector:contextInfo:")
def _panel_begin_old(R, obj, sel):
    from .appkit_textkit import _set_bag
    from .dispatch import later

    typed = "types:" in sel
    if typed:
        rest = [R.x(6), R.x(7), R.m.u64(R.m.sp)]
    else:
        rest = [R.x(5), R.x(6), R.x(7)]
    if R.x(2):
        _set_bag(R, obj, "directoryURL", _url(R, py_str(R, R.x(2))))
    if R.x(3):
        _set_bag(R, obj, "nameFieldStringValue", R.x(3))
    if typed and R.x(4):
        _set_bag(R, obj, "allowedFileTypes", R.x(4))
    target, action, info = rest

    def run():
        code = run_panel(R, obj)
        if target and action:
            R.send(target, R.sel_name(action), obj, code, info)
    later(R, 0.0, run)


@method("NSSavePanel", "URL", "URLs", "filename", "filenames")
def _panel_answer(R, obj, sel):
    paths = R.state.get(("panel", obj), [])
    if sel == "URL":
        R.ret(_url(R, paths[0]) if paths else 0)
    elif sel == "URLs":
        R.ret(new_array(R, [_url(R, p) for p in paths]))
    elif sel == "filename":
        R.ret(new_string(R, paths[0]) if paths else 0)
    else:
        R.ret(new_array(R, [new_string(R, p) for p in paths]))


@_new("NSSavePanel", "directory", "directoryURL")
def _panel_directory(R, obj, sel):
    url = bag_value(R, obj, "directoryURL") or _url(R, guest_path_str(os.path.join(os.path.expanduser("~"), "Documents")))
    R.ret(url if sel == "directoryURL" else new_string(R, url_path(R, url).rstrip("/")))


@_new("NSSavePanel", "setDirectory:")
def _panel_set_directory(R, obj, sel):
    from .appkit_textkit import _set_bag

    if R.x(2):
        _set_bag(R, obj, "directoryURL", _url(R, py_str(R, R.x(2))))


@_new("NSSavePanel", "requiredFileType")
def _panel_type(R, obj, sel):
    types = R.state.get(bag_value(R, obj, "allowedFileTypes"), [])
    R.ret(types[0] if types else 0)


@_new("NSSavePanel", "setRequiredFileType:")
def _panel_set_type(R, obj, sel):
    from .appkit_textkit import _set_bag

    _set_bag(R, obj, "allowedFileTypes", new_array(R, [R.x(2)]) if R.x(2) else 0)


# ======================================================================= small AppKit pieces

@_cls_new("NSColor", "ignoresAlpha")
def _ignores_alpha(R, cls, sel):
    R.ret(R.data_cells.get("ignores_alpha", 1))


@_cls_new("NSColor", "setIgnoresAlpha:")
def _set_ignores_alpha(R, cls, sel):
    R.data_cells["ignores_alpha"] = R.x(2) & 1


@_new("NSView", "addSubview:positioned:relativeTo:")
def _add_positioned(R, obj, sel):
    from .appkit import view

    child, place, other = R.x(2), R.x(3), R.x(4)
    R.send(obj, "addSubview:", child)
    order = view(R, obj).subviews
    if child not in order:
        return
    order.remove(child)
    above = place != 0xFFFFFFFFFFFFFFFF                      # NSWindowAbove 1, NSWindowBelow -1
    if other in order:
        order.insert(order.index(other) + (1 if above else 0), child)
    else:
        order.insert(len(order) if above else 0, child)
    R.send(obj, "setNeedsDisplay:", 1)


@_new("NSBundle", "imageForResource:", "pathForImageResource:", "URLForImageResource:", "pathForSoundResource:")
def _bundle_image(R, obj, sel):
    from .appkit_extras import _from_file, _new_image, named_image
    from .foundation_extras import find_resource

    name = py_str(R, R.x(2)) if R.x(2) else ""
    base, ext = os.path.splitext(name)
    kinds = ("aiff", "aif", "wav", "caf", "m4a", "mp3") if "Sound" in sel else \
        ("icns", "pdf", "tiff", "tif", "png", "jpg", "jpeg", "gif", "svg", "heic")
    tries = [(base, ext[1:])] if ext[1:].lower() in kinds else [(name, k) for k in kinds]
    tries += [(b + "@2x", e) for b, e in tries]
    path = next((p for p in (find_resource(R, obj, b, e) for b, e in tries) if p), None)
    if sel == "imageForResource:":
        st = _from_file(R, path, name) if path else None
        return R.ret(_new_image(R, st) if st else named_image(R, name))
    if not path:
        return R.ret(0)
    guest = guest_path_str(path)
    R.ret(new_url(R, file_url(guest)) if sel.startswith("URL") else new_string(R, guest))


@_cls_new("NSColor", "colorWithCalibratedHue:saturation:brightness:alpha:", "colorWithHue:saturation:brightness:alpha:",
          "colorWithDeviceHue:saturation:brightness:alpha:")
def _color_hsb(R, cls, sel):
    import colorsys

    h, s, b = (max(0.0, min(1.0, R.d(i))) for i in range(3))
    R.ret(_color(R, (*colorsys.hsv_to_rgb(h, s, b), R.d(3))))


@_cls_new("NSColor", "colorWithCGColor:")
def _color_from_cg(R, cls, sel):
    st = R.state.get(R.x(2))
    R.ret(_color(R, st) if isinstance(st, tuple) and len(st) == 4 else 0)


@_cls_new("NSColor", "alternateSelectedControlColor", "selectedMenuItemColor", "selectedKnobColor", "knobColor",
          "headerColor", "controlShadowColor", "controlDarkShadowColor", "controlHighlightColor",
          "controlLightHighlightColor", "scrollBarColor", "windowFrameColor", "secondarySelectedControlColor",
          "controlAlternatingRowBackgroundColors", "alternatingContentBackgroundColors", "currentControlTint")
def _color_old_names(R, cls, sel):
    grays = {"knobColor": 1, "headerColor": 1, "controlShadowColor": .6, "controlDarkShadowColor": .3,
             "controlHighlightColor": .95, "controlLightHighlightColor": 1, "scrollBarColor": .87,
             "windowFrameColor": .67, "secondarySelectedControlColor": .86}
    if sel == "currentControlTint":
        return R.ret(1)
    if sel.endswith("Colors"):
        return R.ret(new_array(R, [_color(R, (1, 1, 1, 1)), _color(R, (.957, .961, .961, 1))]))
    g = grays.get(sel)
    R.ret(_color(R, (0, .39, .88, 1) if g is None else (g, g, g, 1)))


@_cls_new("NSColor", "colorFromPasteboard:")
def _color_pasteboard(R, cls, sel):
    R.ret(0)


@_new("NSText", "scrollToBeginningOfDocument:", "scrollToEndOfDocument:", "scrollPageUp:", "scrollPageDown:",
      "scrollLineUp:", "scrollLineDown:")
def _text_scroll(R, obj, sel):
    scroll = R.send(obj, "enclosingScrollView")
    if scroll:
        R.send(scroll, sel, R.x(2))

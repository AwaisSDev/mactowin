"""NSSharingService and its picker: e-mail through the user's mail program, services a program brings itself;
the Mac's own ones (Messages, AirDrop) do not exist here."""

from __future__ import annotations

import urllib.parse
from typing import List

from .appkit_extras import APPKIT_MODULES
from .foundation import new_array, new_string, py_str
from .foundation_collections import _items
from .objc import Runtime, call_block, classmethod_, host_class, method

APPKIT_MODULES.add("appkit_sharing")
MAIL = "com.apple.share.Mail.compose"

for _name in ("NSSharingService", "NSSharingServicePicker"):
    host_class(_name, "NSObject")


def service(R: Runtime, obj: int) -> dict:
    return R.state.setdefault(("sharing", obj), {"title": 0, "image": 0, "handler": 0, "name": "", "delegate": 0,
                                                 "recipients": 0, "subject": 0})


@method("NSSharingService", "initWithTitle:image:alternateImage:handler:")
def _init(R, obj, sel):
    handler = R.x(5)
    service(R, obj).update(title=R.x(2), image=R.x(3), handler=R.m.call(R.m.stub_for("__Block_copy"), handler) if handler else 0)
    R.ret(obj)


def _named(R: Runtime, name: str) -> int:
    known = R.data_cells.setdefault("sharing-services", {})
    if name not in known:
        known[name] = R.alloc(R.host("NSSharingService"))
        service(R, known[name]).update(name=name, title=new_string(R, "Mail"))
    return known[name]


@classmethod_("NSSharingService", "sharingServiceNamed:")
def _service_named(R, cls, sel):
    R.ret(_named(R, MAIL) if R.x(2) and py_str(R, R.x(2)) == MAIL else 0)


@classmethod_("NSSharingService", "sharingServicesForItems:")
def _for_items(R, cls, sel):
    R.ret(new_array(R, [_named(R, MAIL)] if R.x(2) and _items(R, R.x(2)) else []))


@method("NSSharingService", "title", "image", "alternateImage", "delegate", "menuItemTitle", "recipients", "subject")
def _get(R, obj, sel):
    R.ret(service(R, obj)[{"menuItemTitle": "title", "alternateImage": "image"}.get(sel, sel)])


@method("NSSharingService", "setDelegate:", "setRecipients:", "setSubject:", "setMenuItemTitle:")
def _set(R, obj, sel):
    service(R, obj)[{"setMenuItemTitle:": "title"}.get(sel, sel[3].lower() + sel[4:-1])] = R.x(2)


@method("NSSharingService", "canPerformWithItems:")
def _can(R, obj, sel):
    R.ret(1)


def _texts(R: Runtime, items: List[int]) -> List[str]:
    out = []
    for i in items:
        if R.is_kind(i, "NSAttributedString"):
            i = R.send(i, "string")
        elif R.is_kind(i, "NSURL"):
            i = R.send(i, "path" if R.send(i, "isFileURL") & 0xFF else "absoluteString")
        if i and R.is_kind(i, "NSString"):
            out.append(py_str(R, i))
    return out


@method("NSSharingService", "performWithItems:")
def _perform(R, obj, sel):
    s, items = service(R, obj), R.x(2)

    def tell(call: str) -> None:
        if s["delegate"] and R.responds(s["delegate"], call):
            R.send(s["delegate"], call, obj, items)
    tell("sharingService:willShareItems:")
    if s["handler"]:
        call_block(R, s["handler"])
    else:
        to = ",".join(py_str(R, i) for i in _items(R, s["recipients"])) if s["recipients"] else ""
        query = {"body": "\r\n".join(_texts(R, _items(R, items)))}
        if s["subject"]:
            query["subject"] = py_str(R, s["subject"])
        link = f"mailto:{urllib.parse.quote(to, safe='@,')}?{urllib.parse.urlencode(query, quote_via=urllib.parse.quote)}"
        url = R.send(R.host("NSURL").addr, "URLWithString:", new_string(R, link))
        R.send(R.send(R.host("NSWorkspace").addr, "sharedWorkspace"), "openURL:", url)
    tell("sharingService:didShareItems:")


# ======================================================================= the picker: a menu of them

@method("NSSharingServicePicker", "initWithItems:")
def _p_init(R, obj, sel):
    R.state[("picker", obj)] = {"items": R.x(2), "delegate": 0}
    R.ret(obj)


@method("NSSharingServicePicker", "delegate")
def _p_delegate(R, obj, sel):
    R.ret(R.state.setdefault(("picker", obj), {"items": 0, "delegate": 0})["delegate"])


@method("NSSharingServicePicker", "setDelegate:")
def _p_set_delegate(R, obj, sel):
    R.state.setdefault(("picker", obj), {"items": 0, "delegate": 0})["delegate"] = R.x(2)


def _menu(R: Runtime, obj: int) -> int:
    p = R.state.get(("picker", obj), {"items": 0, "delegate": 0})
    items = p["items"] or new_array(R, [])
    offered = R.send(R.host("NSSharingService").addr, "sharingServicesForItems:", items)
    ask = "sharingServicePicker:sharingServicesForItems:proposedSharingServices:"
    if p["delegate"] and R.responds(p["delegate"], ask):
        offered = R.send(p["delegate"], ask, obj, items, offered) or offered
    menu = R.send(R.send(R.host("NSMenu").addr, "alloc"), "initWithTitle:", new_string(R, "Share"))
    for one in _items(R, offered):
        entry = R.send(menu, "addItemWithTitle:action:keyEquivalent:", R.send(one, "title") or new_string(R, ""),
                       R.sel("performWithItems:"), new_string(R, ""))
        R.send(entry, "setTarget:", obj)
        R.send(entry, "setAction:", R.sel("shareWith:"))
        R.send(entry, "setRepresentedObject:", one)
    return menu


@method("NSSharingServicePicker", "shareWith:")
def _p_share(R, obj, sel):
    p, chosen = R.state.get(("picker", obj), {}), R.send(R.x(2), "representedObject")
    told = p.get("delegate", 0)
    if told and R.responds(told, "sharingServicePicker:didChooseSharingService:"):
        R.send(told, "sharingServicePicker:didChooseSharingService:", obj, chosen)
    if chosen:
        R.send(chosen, "performWithItems:", p.get("items", 0))


@method("NSSharingServicePicker", "showRelativeToRect:ofView:preferredEdge:")
def _p_show(R, obj, sel):
    x, y, of = R.d(0), R.d(1), R.x(2)
    R.send(_menu(R, obj), "popUpMenuPositioningItem:atLocation:inView:", 0, of, fargs=(x, y))


@method("NSSharingServicePicker", "standardShareMenuItem")
def _p_item(R, obj, sel):
    item = R.send(R.send(R.host("NSMenuItem").addr, "alloc"), "initWithTitle:action:keyEquivalent:",
                  new_string(R, "Share"), 0, new_string(R, ""))
    R.send(item, "setSubmenu:", _menu(R, obj))
    R.ret(item)


@method("NSSharingServicePicker", "close")
def _p_close(R, obj, sel):
    pass

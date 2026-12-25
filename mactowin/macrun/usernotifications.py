"""UserNotifications: banners with a title and text. The program is asked first while it is in front; what was shown is listed until the
program takes it away. (The buttons a category names, and answers typed into a banner, have no place in Windows's own banners here.)"""

from __future__ import annotations

import time
from typing import Dict, List

from .appkit_extras import bag_value, gui
from .dispatch import later
from .foundation import new_array, py_str
from .foundation_collections import _cls_new, _new, new_dictionary
from .objc import KNOWN_STRING_CONSTANTS, Runtime, call_block, host_block, host_class

for _name, _super in (("UNUserNotificationCenter", "NSObject"), ("UNNotificationAction", "NSObject"), ("UNTextInputNotificationAction", "UNNotificationAction"),
                      ("UNNotificationCategory", "NSObject"), ("UNNotificationContent", "NSObject"), ("UNMutableNotificationContent", "UNNotificationContent"),
                      ("UNNotificationRequest", "NSObject"), ("UNNotification", "NSObject"), ("UNNotificationResponse", "NSObject"),
                      ("UNTextInputNotificationResponse", "UNNotificationResponse"), ("UNNotificationTrigger", "NSObject"),
                      ("UNTimeIntervalNotificationTrigger", "UNNotificationTrigger"), ("UNCalendarNotificationTrigger", "UNNotificationTrigger"),
                      ("UNPushNotificationTrigger", "UNNotificationTrigger"), ("UNNotificationSettings", "NSObject"), ("UNNotificationSound", "NSObject"),
                      ("UNNotificationAttachment", "NSObject"), ("UNNotificationActionIcon", "NSObject")):
    host_class(_name, _super)
KNOWN_STRING_CONSTANTS.update({"_UNNotificationDefaultActionIdentifier": "com.apple.UNNotificationDefaultActionIdentifier",
                               "_UNNotificationDismissActionIdentifier": "com.apple.UNNotificationDismissActionIdentifier",
                               "_UNErrorDomain": "UNErrorDomain"})
BANNER, LIST, ALERT = 1 << 4, 1 << 3, 1 << 2              # UNNotificationPresentationOptions


def _keep(R: Runtime, obj: int, **values) -> int:
    bag = R.state.setdefault(("props", obj), {})
    for k, v in values.items():
        bag[k] = (R.send(v, "retain") if v and R.m.libc.alloc_sizes.get(v) else v, 0.0)
    return obj


def _made(R: Runtime, cls: int, **values) -> int:
    return _keep(R, R.alloc(R.by_addr[cls]), **values)


def _items(R: Runtime, obj: int) -> List[int]:
    return [R.send(obj, "objectAtIndex:", i) for i in range(R.send(obj, "count"))] if obj else []


# --------------------------------------------------------------------------- what a notification is made of

_OBJECTS = {"UNNotificationContent": "title subtitle body badge sound launchImageName userInfo attachments categoryIdentifier threadIdentifier "
                                     "targetContentIdentifier filterCriteria summaryArgument",
            "UNNotificationAction": "identifier title icon textInputButtonTitle textInputPlaceholder",
            "UNNotificationCategory": "identifier actions intentIdentifiers hiddenPreviewsBodyPlaceholder categorySummaryFormat",
            "UNNotificationRequest": "identifier content trigger", "UNNotification": "date request",
            "UNNotificationResponse": "notification actionIdentifier userText", "UNNotificationTrigger": "dateComponents",
            "UNNotificationAttachment": "identifier URL type"}
_EMPTY_TEXTS = {"title", "subtitle", "body", "categoryIdentifier", "threadIdentifier", "launchImageName", "identifier", "actionIdentifier"}


def _read(R, obj, sel):
    v = bag_value(R, obj, sel)
    if not v and sel in _EMPTY_TEXTS:
        from .foundation import new_string

        v = new_string(R, "")
    elif not v and sel in ("attachments", "actions", "intentIdentifiers"):
        v = new_array(R, [])
    elif not v and sel == "userInfo":
        v = new_dictionary(R, [])
    R.ret(v)


def _write(R, obj, sel):
    _keep(R, obj, **{sel[3].lower() + sel[4:-1]: R.x(2)})


for _cls, _names in _OBJECTS.items():
    _new(_cls, *_names.split())(_read)
_new("UNMutableNotificationContent", *(f"set{n[0].upper()}{n[1:]}:" for n in _OBJECTS["UNNotificationContent"].split()),
     "setInterruptionLevel:")(_write)


@_new("UNNotificationContent", "interruptionLevel", "relevanceScore")
def _level(R, obj, sel):
    R.ret(bag_value(R, obj, sel, 1))


@_new("UNNotificationContent", "copy", "copyWithZone:", "mutableCopy", "mutableCopyWithZone:")
def _copy(R, obj, sel):
    new = R.alloc(R.host("UNMutableNotificationContent" if sel.startswith("mutable") else "UNNotificationContent"))
    R.state[("props", new)] = dict(R.state.get(("props", obj), {}))
    R.ret(new)


@_cls_new("UNNotificationAction", "actionWithIdentifier:title:options:", "actionWithIdentifier:title:options:icon:")
def _action(R, cls, sel):
    R.ret(_made(R, cls, identifier=R.x(2), title=R.x(3), options=R.x(4), icon=R.x(5) if sel.endswith("icon:") else 0))


@_cls_new("UNTextInputNotificationAction", "actionWithIdentifier:title:options:textInputButtonTitle:textInputPlaceholder:",
          "actionWithIdentifier:title:options:icon:textInputButtonTitle:textInputPlaceholder:")
def _text_action(R, cls, sel):
    at = 6 if "icon:" in sel else 5
    R.ret(_made(R, cls, identifier=R.x(2), title=R.x(3), options=R.x(4), textInputButtonTitle=R.x(at), textInputPlaceholder=R.x(at + 1)))


@_new("UNNotificationAction", "options")
@_new("UNNotificationCategory", "options")
def _options(R, obj, sel):
    R.ret(bag_value(R, obj, "options"))


@_cls_new("UNNotificationCategory", "categoryWithIdentifier:actions:intentIdentifiers:options:",
          "categoryWithIdentifier:actions:intentIdentifiers:hiddenPreviewsBodyPlaceholder:options:",
          "categoryWithIdentifier:actions:intentIdentifiers:hiddenPreviewsBodyPlaceholder:categorySummaryFormat:options:")
def _category(R, cls, sel):
    R.ret(_made(R, cls, identifier=R.x(2), actions=R.x(3), intentIdentifiers=R.x(4), options=R.x(sel.count(":") + 1)))


@_cls_new("UNNotificationRequest", "requestWithIdentifier:content:trigger:")
def _request(R, cls, sel):
    R.ret(_made(R, cls, identifier=R.x(2), content=R.send(R.x(3), "copy") if R.x(3) else 0, trigger=R.x(4)))


@_cls_new("UNTimeIntervalNotificationTrigger", "triggerWithTimeInterval:repeats:")
def _after(R, cls, sel):
    seconds, repeats = R.d(0), R.x(2) & 0xFF
    obj = _made(R, cls, repeats=repeats)
    R.state[obj] = ("after", seconds)
    R.ret(obj)


@_new("UNTimeIntervalNotificationTrigger", "timeInterval")
def _interval(R, obj, sel):
    R.ret_d(R.state[obj][1])


@_cls_new("UNCalendarNotificationTrigger", "triggerWithDateMatchingComponents:repeats:")
def _at_date(R, cls, sel):
    R.ret(_made(R, cls, dateComponents=R.x(2), repeats=R.x(3) & 0xFF))


@_new("UNNotificationTrigger", "repeats")
def _repeats(R, obj, sel):
    R.ret(bag_value(R, obj, "repeats"))


@_cls_new("UNNotificationSound", "defaultSound", "defaultCriticalSound", "soundNamed:", "criticalSoundNamed:", "defaultRingtoneSound")
def _sound(R, cls, sel):
    R.ret(_made(R, cls, name=R.x(2) if ":" in sel else 0))


@_cls_new("UNNotificationAttachment", "attachmentWithIdentifier:URL:options:error:")
def _attachment(R, cls, sel):
    R.ret(_made(R, cls, identifier=R.x(2), URL=R.x(3)))


# --------------------------------------------------------------------------- the center

class Center:
    def __init__(self):
        self.delegate = self.categories = 0
        self.waiting: Dict[str, int] = {}
        self.shown: Dict[str, int] = {}


def center(R: Runtime) -> Center:
    return R.data_cells.setdefault("notifications", Center())


@_cls_new("UNUserNotificationCenter", "currentNotificationCenter")
def _current(R, cls, sel):
    R.ret(R.data_cells.get("un_center") or R.data_cells.setdefault("un_center", R.alloc(R.by_addr[cls])))


@_new("UNUserNotificationCenter", "delegate", "setDelegate:")
def _delegate(R, obj, sel):
    if sel == "delegate":
        return R.ret(center(R).delegate)
    center(R).delegate = R.x(2)


@_new("UNUserNotificationCenter", "supportsContentExtensions")
def _extensions(R, obj, sel):
    R.ret(0)


@_new("UNUserNotificationCenter", "requestAuthorizationWithOptions:completionHandler:")
def _ask(R, obj, sel):
    if R.x(3):
        block = R.send(R.x(3), "copy")
        later(R, 0.0, lambda: call_block(R, block, 1, 0))


@_new("UNUserNotificationCenter", "getNotificationSettingsWithCompletionHandler:")
def _settings(R, obj, sel):
    block = R.send(R.x(2), "copy")
    later(R, 0.0, lambda: call_block(R, block, R.alloc(R.host("UNNotificationSettings"))))


@_new("UNNotificationSettings", "authorizationStatus", "notificationCenterSetting", "lockScreenSetting", "alertSetting", "badgeSetting", "soundSetting",
      "alertStyle", "showPreviewsSetting", "criticalAlertSetting", "timeSensitiveSetting", "providesAppNotificationSettings", "scheduledDeliverySetting",
      "directMessagesSetting", "announcementSetting", "carPlaySetting")
def _setting(R, obj, sel):
    R.ret({"authorizationStatus": 2, "alertStyle": 1, "showPreviewsSetting": 0, "criticalAlertSetting": 1, "providesAppNotificationSettings": 0,
           "scheduledDeliverySetting": 1, "directMessagesSetting": 1, "announcementSetting": 0, "carPlaySetting": 0}.get(sel, 2))


@_new("UNUserNotificationCenter", "setNotificationCategories:")
def _set_categories(R, obj, sel):
    center(R).categories = R.send(R.x(2), "copy") if R.x(2) else 0


@_new("UNUserNotificationCenter", "getNotificationCategoriesWithCompletionHandler:")
def _get_categories(R, obj, sel):
    block = R.send(R.x(2), "copy")
    later(R, 0.0, lambda: call_block(R, block, center(R).categories or R.send(R.host("NSSet").addr, "set")))


@_new("UNUserNotificationCenter", "getDeliveredNotificationsWithCompletionHandler:", "getPendingNotificationRequestsWithCompletionHandler:")
def _get(R, obj, sel):
    block, c = R.send(R.x(2), "copy"), center(R)
    later(R, 0.0, lambda: call_block(R, block, new_array(R, list((c.shown if "Delivered" in sel else c.waiting).values()))))


@_new("UNUserNotificationCenter", "removeAllDeliveredNotifications", "removeAllPendingNotificationRequests")
def _remove_all(R, obj, sel):
    (center(R).shown if "Delivered" in sel else center(R).waiting).clear()


@_new("UNUserNotificationCenter", "removeDeliveredNotificationsWithIdentifiers:", "removePendingNotificationRequestsWithIdentifiers:")
def _remove(R, obj, sel):
    for name in _items(R, R.x(2)):
        (center(R).shown if "Delivered" in sel else center(R).waiting).pop(py_str(R, name), None)


@_new("UNUserNotificationCenter", "setBadgeCount:withCompletionHandler:")
def _badge(R, obj, sel):
    if R.x(3):
        call_block(R, R.x(3), 0)


@_new("UNUserNotificationCenter", "addNotificationRequest:withCompletionHandler:")
def _add(R, obj, sel):
    request, c = R.send(R.x(2), "retain"), center(R)
    if R.x(3):
        block = R.send(R.x(3), "copy")
        later(R, 0.0, lambda: call_block(R, block, 0))
    name, trigger = py_str(R, R.send(request, "identifier")), bag_value(R, request, "trigger")
    st = R.state.get(trigger) if trigger else None
    if trigger and not isinstance(st, tuple):
        c.waiting[name] = request                         # (at a date: only listed)
        return
    if st:
        c.waiting[name] = request

    def due():
        if st and c.waiting.get(name) != request:
            return
        c.waiting.pop(name, None)
        deliver(R, obj, name, request)
        if st and bag_value(R, trigger, "repeats"):
            c.waiting[name] = request
            later(R, max(60.0, st[1]), due)
    later(R, st[1] if st else 0.0, due)


def deliver(R: Runtime, obj: int, name: str, request: int) -> None:
    c, content = center(R), bag_value(R, request, "content")
    note = _keep(R, R.alloc(R.host("UNNotification")), request=request,
                 date=R.send(R.host("NSDate").addr, "dateWithTimeIntervalSince1970:", fargs=(time.time(),)))
    words = [py_str(R, v) for v in (bag_value(R, content, k) for k in ("title", "subtitle", "body")) if v] if content else []

    def show(options: int) -> None:
        if options & (BANNER | ALERT | LIST):
            c.shown[name] = note
        if options & (BANNER | ALERT):
            gui(R).notify(words[0] if words else "", "\n".join(w for w in words[1:] if w))
    ask = "userNotificationCenter:willPresentNotification:withCompletionHandler:"
    if R.send(R.send(R.host("NSApplication").addr, "sharedApplication"), "isActive") & 0xFF and c.delegate and R.responds(c.delegate, ask):
        return R.send(c.delegate, ask, obj, note, host_block(R, lambda L: show(L.arg(1))))
    show(BANNER | LIST)

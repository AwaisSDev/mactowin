"""EventKit: an event store with access granted and no calendars of its own yet.

Programs ask for access, then list calendars and events; maclayer answers "allowed" (macOS would ask the
user) with an empty store, so calendar apps run and show their own UI around no events. The completion
handlers run on the main thread a moment later, as EventKit calls them asynchronously.
"""

from __future__ import annotations

from .foundation import new_array
from .foundation_collections import _cls_new, _new
from .objc import Runtime, call_block, host_class

for _n in ("EKEventStore", "EKCalendar", "EKEvent", "EKReminder", "EKSource", "EKCalendarItem"):
    host_class(_n, "NSObject")

AUTHORIZED = 3           # EKAuthorizationStatusFullAccess (EKAuthorizationStatusAuthorized before macOS 14)


def _later(R: Runtime, fn) -> None:
    from .appkit import app_state
    backend = app_state(R).backend
    if backend is not None:
        backend.after(0.0, fn)
    else:
        fn()


@_cls_new("EKEventStore", "authorizationStatusForEntityType:")
def _status(R, cls, sel):
    R.ret(AUTHORIZED)


@_new("EKEventStore", "init", "initWithAccessToEntityTypes:")
def _init(R, obj, sel):
    R.ret(obj)


def _grant(R: Runtime, block: int) -> None:
    if block:
        b = R.send(block, "copy") or block
        _later(R, lambda: call_block(R, b, 1, 0))


@_new("EKEventStore", "requestAccessToEntityType:completion:")
def _request_access(R, obj, sel):
    _grant(R, R.x(3))


@_new("EKEventStore", "requestFullAccessToEventsWithCompletion:", "requestWriteOnlyAccessToEventsWithCompletion:",
      "requestFullAccessToRemindersWithCompletion:")
def _request_full(R, obj, sel):
    _grant(R, R.x(2))


@_new("EKEventStore", "calendarsForEntityType:", "sources", "delegateSources")
def _empty_list(R, obj, sel):
    R.ret(new_array(R, []))


@_new("EKEventStore", "defaultCalendarForNewEvents", "defaultCalendarForNewReminders", "calendarWithIdentifier:",
      "eventWithIdentifier:", "calendarItemWithIdentifier:", "sourceWithIdentifier:")
def _none(R, obj, sel):
    R.ret(0)


@_new("EKEventStore", "predicateForEventsWithStartDate:endDate:calendars:",
      "predicateForRemindersInCalendars:", "predicateForIncompleteRemindersWithDueDateStarting:ending:calendars:",
      "predicateForCompletedRemindersWithCompletionDateStarting:ending:calendars:")
def _predicate(R, obj, sel):
    R.ret(R.alloc(R.host("NSPredicate")))


@_new("EKEventStore", "eventsMatchingPredicate:")
def _events(R, obj, sel):
    R.ret(new_array(R, []))


@_new("EKEventStore", "enumerateEventsMatchingPredicate:usingBlock:")
def _enumerate(R, obj, sel):
    pass


@_new("EKEventStore", "fetchRemindersMatchingPredicate:completion:")
def _fetch_reminders(R, obj, sel):
    block = R.send(R.x(3), "copy") or R.x(3)
    _later(R, lambda: call_block(R, block, new_array(R, [])))
    R.ret(obj)


@_new("EKEventStore", "refreshSourcesIfNecessary", "reset", "cancelFetchRequest:")
def _noop(R, obj, sel):
    pass


@_new("EKEventStore", "saveEvent:span:error:", "removeEvent:span:error:", "saveEvent:span:commit:error:",
      "removeEvent:span:commit:error:", "commit:", "saveCalendar:commit:error:", "saveReminder:commit:error:")
def _save(R, obj, sel):
    R.ret(1)


@_new("EKEventStore", "eventStoreIdentifier")
def _store_id(R, obj, sel):
    from .foundation import new_string
    R.ret(new_string(R, "maclayer-event-store"))

"""IOKit: the registry of hardware, seen from a machine with no Mac devices in it.

Lookups succeed and find nothing, which is how IOKit answers for hardware that isn't there; power-source
queries describe a machine on AC power; a power assertion ("don't sleep") reaches Windows through
SetThreadExecutionState.
"""

from __future__ import annotations

import os

from .foundation import from_python, new_array, new_string
from .libsystem import libc
from .objc import data_provider

KERN_SUCCESS = 0
UNSUPPORTED = 0xE00002C7                  # kIOReturnUnsupported
NOT_FOUND = 0xE00002F0                    # kIOReturnNotFound
MASTER_PORT = 0x503


@data_provider("_kIOMainPortDefault", "_kIOMasterPortDefault")
def _default_port(R):
    return R.m.alloc_data(8)


@libc("IOMasterPort", "IOMainPort")
def _master_port(L):
    if L.arg(1):
        L.m.write(L.arg(1), MASTER_PORT.to_bytes(4, "little"))
    L.ret(KERN_SUCCESS)


@libc("IOServiceMatching", "IOServiceNameMatching")
def _matching(L):
    key = "IOProviderClass" if L.stub_kind == "IOServiceMatching" else "IONameMatch"
    L.ret(from_python(L.m.objc, {key: L.s(0).decode("utf-8", "replace")}))


@libc("IOBSDNameMatching")
def _bsd_matching(L):
    L.ret(from_python(L.m.objc, {"BSD Name": L.s(2).decode("utf-8", "replace")}))


def _none_at(L, index: int) -> None:
    """Store "no object" (0, a 32-bit mach port) through the pointer argument at index."""
    if L.arg(index):
        L.m.write(L.arg(index), bytes(4))
    L.ret(KERN_SUCCESS)


@libc("IOServiceGetMatchingServices")
def _matching_services(L):
    _none_at(L, 2)


@libc("IOServiceAddMatchingNotification")
def _matching_notification(L):
    _none_at(L, 5)


@libc("IOServiceGetMatchingService", "IOIteratorNext", "IORegistryEntryFromPath", "IORegistryGetRootEntry",
      "IORegistryEntryCreateCFProperty", "IORegistryEntrySearchCFProperty", "IOIteratorIsValid")
def _no_service(L):
    L.ret(0)


@libc("IOObjectRelease", "IOObjectRetain", "IOServiceClose", "IODestroyPlugInInterface", "IOIteratorReset",
      "IONotificationPortDestroy", "IONotificationPortSetDispatchQueue")
def _ok(L):
    L.ret(KERN_SUCCESS)


@libc("IORegistryEntryGetParentEntry", "IORegistryEntryGetChildIterator", "IORegistryEntrySetCFProperty",
      "IOServiceAddInterestNotification", "IOServiceOpen", "IORegistryEntryCreateCFProperties",
      "IOObjectGetClass", "IORegistryEntryGetName")
def _not_found(L):
    L.ret(NOT_FOUND)


@libc("IOCreatePlugInInterfaceForService")
def _plugin(L):
    L.ret(UNSUPPORTED)


@libc("IONotificationPortCreate")
def _port_create(L):
    R = L.m.objc
    L.ret(R.alloc(R.host("NSObject")))


@libc("IONotificationPortGetRunLoopSource", "IOPSNotificationCreateRunLoopSource",
      "IOPSCreateLimitedPowerNotification")
def _port_source(L):
    # a run loop source that never fires: nothing is ever plugged in
    L.ret(L.m.call(L.m.stub_for("_CFRunLoopSourceCreate"), 0, 0, 0))


# ---------------------------------------------------------------- power

@libc("IOPSCopyPowerSourcesInfo")
def _power_info(L):
    L.ret(from_python(L.m.objc, {}))


@libc("IOPSCopyPowerSourcesList")
def _power_list(L):
    L.ret(new_array(L.m.objc, []))


@libc("IOPSGetPowerSourceDescription")
def _power_description(L):
    L.ret(0)


@libc("IOPSGetProvidingPowerSourceType")
def _power_type(L):
    L.ret(new_string(L.m.objc, "AC Power"))


def _keep_awake(on: bool) -> None:
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x3 if on else 0))


@libc("IOPMAssertionCreateWithName", "IOPMAssertionCreateWithDescription", "IOPMAssertionCreate")
def _assert_awake(L):
    out = {"IOPMAssertionCreateWithName": 3, "IOPMAssertionCreateWithDescription": 7,
           "IOPMAssertionCreate": 2}[L.stub_kind]
    held = L.m.objc.data_cells.setdefault("power-assertions", {"next": 1, "held": set()})
    n, held["next"] = held["next"], held["next"] + 1
    held["held"].add(n)
    _keep_awake(True)
    if L.arg(out):
        L.m.write(L.arg(out), n.to_bytes(4, "little"))
    L.ret(KERN_SUCCESS)


@libc("IOPMAssertionRelease")
def _release_awake(L):
    held = L.m.objc.data_cells.setdefault("power-assertions", {"next": 1, "held": set()})["held"]
    held.discard(L.arg(0) & 0xFFFFFFFF)
    if not held:
        _keep_awake(False)
    L.ret(KERN_SUCCESS)

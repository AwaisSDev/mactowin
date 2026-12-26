"""Functions a few programs call: some answered in full, most about hardware and private services of the window server that are not here.
The answers are those of a Mac without the thing in question."""

from __future__ import annotations

import struct
from typing import Optional

from .corefoundation import _R, _codec
from .foundation import new_array, new_number, new_string, py_str
from .foundation_collections import new_dictionary
from .foundation_extras import data_bytes, new_data
from .libsystem import libc
from .unavailable import _answers

NOT_FOUND = 0xE00002F0                                    # kIOReturnNotFound
UNSUPPORTED = 0xE00002C7                                  # kIOReturnUnsupported
KERN_FAILURE = 5


def _things(*names: str) -> None:
    """They give an object of their own kind, which nothing can be learned from."""
    def fn(L):
        R = L.m.objc
        L.ret(R.alloc(R.host("NSObject")))
    libc(*names)(fn)


def _empty(*names: str) -> None:
    libc(*names)(lambda L: L.ret(new_array(L.m.objc, [])))


# ======================================================================= mice, keyboards and other devices themselves (IOHIDManager)
_things("IOHIDManagerCreate", "IOHIDEventSystemClientCreate", "IOHIDEventSystemClientCreateSimpleClient", "IOHIDEventSystemClientCreateWithType")
_empty("IOHIDEventSystemClientCopyServices")
_answers(0, "IOHIDManagerOpen", "IOHIDManagerClose", "IOHIDManagerCopyDevices", "IOHIDManagerSetDeviceMatching", "IOHIDManagerSetDeviceMatchingMultiple",
         "IOHIDManagerRegisterDeviceMatchingCallback", "IOHIDManagerRegisterDeviceRemovalCallback", "IOHIDManagerRegisterInputValueCallback",
         "IOHIDManagerRegisterInputReportCallback", "IOHIDManagerScheduleWithRunLoop", "IOHIDManagerUnscheduleFromRunLoop",
         "IOHIDManagerSetDispatchQueue", "IOHIDManagerActivate", "IOHIDManagerCancel", "IOHIDManagerGetProperty", "IOHIDManagerSetProperty",
         "IOHIDEventSystemClientSetMatching", "IOHIDEventSystemClientSetMatchingMultiple", "IOHIDEventSystemClientScheduleWithDispatchQueue",
         "IOHIDEventSystemClientUnscheduleFromDispatchQueue", "IOHIDEventSystemClientScheduleWithRunLoop", "IOHIDEventSystemClientUnscheduleWithRunLoop",
         "IOHIDEventSystemClientRegisterEventBlock", "IOHIDEventSystemClientRegisterEventCallback", "IOHIDEventSystemClientUnregisterEventCallback",
         "IOHIDEventSystemClientRegisterDeviceMatchingBlock", "IOHIDEventSystemClientUnregisterDeviceMatchingBlock",
         "IOHIDEventSystemClientRegisterPropertyChangedCallback", "IOHIDEventSystemClientCopyServiceForRegistryID", "IOHIDEventSystemClientCopyProperty",
         "IOHIDEventSystemClientSetProperty", "IOHIDEventSystemClientActivate", "IOHIDEventSystemClientCancel",
         "IOHIDServiceClientCopyProperty", "IOHIDServiceClientSetProperty", "IOHIDServiceClientConformsTo", "IOHIDServiceClientGetRegistryID",
         "IOHIDServiceClientRegisterRemovalBlock", "IOHIDServiceClientCopyEvent",
         "IOHIDDeviceCreate", "IOHIDDeviceGetProperty", "IOHIDDeviceSetProperty", "IOHIDDeviceScheduleWithRunLoop", "IOHIDDeviceUnscheduleFromRunLoop",
         "IOHIDDeviceRegisterInputValueCallback", "IOHIDDeviceRegisterInputReportCallback", "IOHIDDeviceRegisterRemovalCallback",
         "IOHIDDeviceSetInputValueMatching", "IOHIDDeviceSetInputValueMatchingMultiple", "IOHIDDeviceSetDispatchQueue", "IOHIDDeviceSetCancelHandler",
         "IOHIDDeviceActivate", "IOHIDDeviceCancel", "IOHIDDeviceClose", "IOHIDDeviceConformsTo", "IOHIDDeviceCopyMatchingElements", "IOHIDDeviceGetService",
         "IOHIDElementGetUsage", "IOHIDElementGetUsagePage", "IOHIDElementGetType", "IOHIDElementGetCookie", "IOHIDElementGetLogicalMin",
         "IOHIDElementGetLogicalMax", "IOHIDElementGetReportID", "IOHIDElementGetDevice", "IOHIDElementGetName",
         "IOHIDValueGetIntegerValue", "IOHIDValueGetLength", "IOHIDValueGetBytePtr", "IOHIDValueGetElement", "IOHIDValueGetTimeStamp",
         "IOHIDEventGetType", "IOHIDEventGetSenderID", "IOHIDEventGetIntegerValue", "IOHIDEventSetIntegerValue", "IOHIDEventSetFloatValue",
         "IOHIDEventGetChildren", "IOHIDEventGetTimeStamp", "CGEventCopyIOHIDEvent", "IOHIDRequestAccess")
_answers(UNSUPPORTED, "IOHIDDeviceOpen", "IOHIDDeviceSetReport", "IOHIDDeviceGetReport", "IOHIDDeviceSetValue", "IOHIDDeviceGetValue",
         "IOHIDPostEvent", "IOHIDCopyCFTypeParameter", "IOHIDSetCFTypeParameter", "IOHIDGetParameter", "IOHIDSetParameter",
         "IOHIDGetModifierLockState", "IOHIDSetModifierLockState")
_answers(1, "IOHIDCheckAccess")                           # kIOHIDAccessTypeDenied


@libc("IOHIDEventGetFloatValue")
def _event_value(L):
    _R(L).ret_d(0.0)


# ======================================================================= what hangs on a screen's cable, and how bright it is
_answers(NOT_FOUND, "IOI2CInterfaceOpen", "IOI2CInterfaceClose", "IOI2CSendRequest", "IOFBGetI2CInterfaceCount", "IOFBCopyI2CInterfaceForBus",
         "IOAVServiceReadI2C", "IOAVServiceWriteI2C", "IOAVServiceCopyEDID", "DisplayServicesGetBrightness", "DisplayServicesSetBrightness",
         "DisplayServicesGetLinearBrightness", "DisplayServicesSetLinearBrightness")
_answers(0, "IOAVServiceCreate", "IOAVServiceCreateWithService", "CoreDisplay_DisplayCreateInfoDictionary", "CoreDisplay_Display_GetUserBrightness",
         "CoreDisplay_Display_SetUserBrightness", "DisplayServicesCanChangeBrightness", "DisplayServicesBrightnessChanged",
         "DisplayServicesIsSmartDisplay", "DisplayServicesRegisterForBrightnessChangeNotifications", "CGSServiceForDisplayNumber",
         "CGSIsHDRSupported", "CGSIsHDREnabled", "CGDisplayIsInHWMirrorSet")
_answers(1000, "CGBeginDisplayConfiguration", "CGCompleteDisplayConfiguration", "CGConfigureDisplayMirrorOfDisplay",          # kCGErrorFailure
         "CGConfigureDisplayOrigin", "CGConfigureDisplayWithDisplayMode", "CGCancelDisplayConfiguration", "CGDisplaySetDisplayMode")

# ======================================================================= what the processor's parts use (IOReport)
_answers(0, "IOReportCopyChannelsInGroup", "IOReportCopyAllChannels", "IOReportMergeChannels", "IOReportCreateSubscription", "IOReportCreateSamples",
         "IOReportCreateSamplesDelta", "IOReportChannelGetGroup", "IOReportChannelGetSubGroup", "IOReportChannelGetChannelName",
         "IOReportChannelGetUnitLabel", "IOReportChannelGetFormat", "IOReportSimpleGetIntegerValue", "IOReportStateGetCount",
         "IOReportStateGetNameForIndex", "IOReportStateGetResidency", "IOReportGetChannelCount", "IOReportIterate")

# ======================================================================= the registry of devices
_answers(0, "IOObjectConformsTo", "IORegistryEntryIDMatching", "IORegistryEntryGetChildEntry", "IORegistryEntryInPlane")
_answers(NOT_FOUND, "IOConnectCallStructMethod", "IOConnectCallMethod", "IOConnectCallScalarMethod", "IORegistryEntryGetRegistryEntryID",
         "IORegistryEntryGetPath", "IORegistryEntryCreateIterator", "IORegistryEntryGetParentIterator", "IORegistryEntryGetLocationInPlane")

# ======================================================================= windows and spaces of all programs (the window server's private side)
_answers(0, "CGSGetWindowList", "CGSGetOnScreenWindowList", "CGSGetProcessMenuBarWindowList", "CGSGetWindowCount", "CGSGetOnScreenWindowCount",
         "CGSGetScreenRectForWindow", "CGSCopyWindowProperty", "CGSSetConnectionProperty", "CGSCopyConnectionProperty", "CGSSpaceGetType",
         "CGSSetSymbolicHotKeyEnabled", "CGSIsSymbolicHotKeyEnabled", "CGSGetSymbolicHotKeyValue", "CGSManagedDisplayGetCurrentSpace",
         "CGSCopyActiveMenuBarDisplayIdentifier", "SLSSpaceSetFrontPSN", "SLSRequestNotificationsForWindows", "SLSRegisterConnectionNotifyProc",
         "SLSRegisterNotifyProc", "SLSWindowIteratorAdvance", "SLSWindowIteratorGetWindowID", "SLSWindowIteratorGetTags",
         "SLSWindowIteratorGetSpaceTypeMask", "SLSWindowIteratorGetParentID", "SLSWindowIteratorGetPID", "SLSWindowIteratorGetLevel",
         "SLSWindowIteratorGetAttributes", "SLSWindowIteratorCopyTitle", "SLPSPostEventRecordTo", "_SLPSSetFrontProcessWithOptions",
         "_SLPSGetFrontProcess", "_AXUIElementCreateWithRemoteToken", "CoreDockSendNotification", "CGSMoveWindowsToManagedSpace", "CGSAddWindowsToSpaces",
         "CGSRemoveWindowsFromSpaces", "CGSManagedDisplaySetCurrentSpace", "CGSShowSpaces", "CGSHideSpaces", "CGSSpaceCreate", "CGSSpaceDestroy",
         "CGSSetWindowLevel", "CGSOrderWindow", "CGSGetWindowLevel", "CGSGetWindowOwner")
_things("SLSWindowQueryWindows", "SLSWindowQueryResultCopyWindows")
_empty("CGSCopySpacesForWindows", "CGSCopyManagedDisplaySpaces", "CGSCopyWindowsWithOptionsAndTags", "CGSCopySpaces", "CGSHWCaptureWindowList")
_answers(1, "CGSGetActiveSpace")


@libc("SLSWindowIteratorGetAlpha")
def _window_alpha(L):
    _R(L).ret_d(0.0)


_answers(2147483628, "CGShieldingWindowLevel")
_answers(40, "CGEventSourceGetKeyboardType")              # an American keyboard

# ======================================================================= cameras, routers, services
_answers(0x77686F3F, "CMIOObjectGetPropertyData", "CMIOObjectSetPropertyData")            # 'who?'
_answers(0, "CMIOObjectGetPropertyDataSize", "CMIOObjectAddPropertyListener", "CMIOObjectRemovePropertyListener", "CMIOObjectHasProperty",
         "CMIOObjectAddPropertyListenerBlock", "CMIOObjectRemovePropertyListenerBlock", "AudioHardwareDestroyAggregateDevice")
_answers(-65537, "DNSServiceNATPortMappingCreate")
_answers(0, "DADiskCopyIOMedia", "CSDiskSpaceGetRecoveryEstimate", "SCNetworkInterfaceCopyMediaOptions", "SCNetworkServiceGetInterface",
         "SCNetworkServiceGetServiceID", "SCNetworkServiceGetName", "SCPreferencesCreate", "IOPSCopyExternalPowerAdapterDetails",
         "SecKeychainItemGetTypeID")
_empty("SCNetworkServiceCopyAll")
_answers(-25291, "SecKeychainItemCopyAccess", "SecAccessCopyMatchingACLList", "SecACLCopyContents")          # errSecNotAvailable
_empty("SMCopyAllJobDictionaries")
_answers(0, "LSSharedFileListItemCopyDisplayName", "MDItemCopyAttribute", "MDItemCopyAttributes", "MDItemCopyAttributeNames", "CKDownloadDirectory",
         "_CFBundleFlushBundleCaches", "os_trace_debug_enabled", "_os_trace_with_buffer", "CFRunLoopTimerSetTolerance")
_answers(-1700, "AECoercePtr", "AEBuildAppleEvent")       # errAECoercionFail
_answers(KERN_FAILURE, "thread_get_exception_ports", "exception_raise", "exception_raise_state", "exception_raise_state_identity",
         "mach_exception_raise", "mach_exception_raise_state", "mach_exception_raise_state_identity", "mach_make_memory_entry_64")
_answers(1, "CFMachPortIsValid")


@libc("setattrlist", "fsetattrlist", "setattrlistat")
def _set_attributes(L):
    L.set_errno(45)                                       # ENOTSUP
    L.ret(-1)


# ======================================================================= memory, sections
@libc("mach_vm_read_overwrite", "vm_read_overwrite")
def _read_memory(L):
    """(task, address, size, where to, how much it was): a program looks into its own memory, in a way that cannot fail."""
    try:
        L.m.write(L.arg(3), bytes(L.m.read(L.arg(1), L.arg(2))))
    except Exception:  # noqa: BLE001 - nothing is there
        return L.ret(1)                                   # KERN_INVALID_ADDRESS
    if L.arg(4):
        L.m.put_u64(L.arg(4), L.arg(2))
    L.ret(0)


@libc("mach_vm_map", "vm_map")
def _map_memory(L):
    """(task, &address, size, mask, flags, object...): new memory; what others share cannot be mapped."""
    if L.arg(5) & 0xFFFFFFFF or not L.arg(4) & 1:
        return L.ret(KERN_FAILURE)
    L.m.put_u64(L.arg(1), L.m.map_anon(L.arg(2)))
    L.ret(0)


@libc("getsectdatafromheader_64", "getsectdatafromheader")
def _section_data(L):
    from .swift import _find_section

    found = _find_section(L.m, L.arg(0), L.s(1), L.s(2))
    if L.arg(3):
        L.m.write(L.arg(3), struct.pack("<Q" if L.stub_kind.endswith("64") else "<I", found[1] if found else 0))
    L.ret(found[0] if found else 0)


@libc("ether_ntoa")
def _ether_text(L):
    R = L.m.objc
    at = R.data_cells.get("ether-text") or R.data_cells.setdefault("ether-text", L.m.alloc_data(24))
    L.m.write(at, ":".join(f"{b:x}" for b in L.m.read(L.arg(0), 6)).encode() + b"\0")
    L.ret(at)


# ======================================================================= Core Foundation, Core Text, colour
@libc("CFStringCreateExternalRepresentation")
def _to_bytes(L):
    R, lossy = _R(L), L.arg(3) & 0xFF
    try:
        L.ret(new_data(R, py_str(R, L.arg(1)).encode(_codec(L.arg(2)), "replace" if lossy else "strict")))
    except (UnicodeEncodeError, LookupError):
        L.ret(0)


@libc("CFStringCreateFromExternalRepresentation")
def _from_bytes(L):
    R = _R(L)
    try:
        L.ret(new_string(R, data_bytes(R, L.arg(1)).decode(_codec(L.arg(2)))))
    except (UnicodeDecodeError, LookupError):
        L.ret(0)


@libc("CFLocaleCreateCanonicalLanguageIdentifierFromString", "CFLocaleCreateCanonicalLocaleIdentifierFromString")
def _canonical(L):
    R, dash = _R(L), "Language" in L.stub_kind
    parts = py_str(R, L.arg(1)).replace("-", "_").split("_")
    parts = [p.lower() if i == 0 else p.title() if len(p) == 4 else p.upper() for i, p in enumerate(parts)]
    L.ret(new_string(R, ("-" if dash else "_").join(parts)))


@libc("CFMessagePortSendRequest")
def _no_message(L):
    L.ret(-1)                                             # kCFMessagePortSendTimeout


@libc("CTFontCopyTraits")
def _traits(L):
    R = _R(L)
    symbolic = R.send(R.send(L.arg(0), "fontDescriptor"), "symbolicTraits") & 0xFFFFFFFF
    said = {"NSCTFontSymbolicTrait": symbolic, "NSCTFontWeightTrait": 0.4 if symbolic & 2 else 0.0,
            "NSCTFontSlantTrait": 0.07 if symbolic & 1 else 0.0, "NSCTFontProportionTrait": 0.0}
    L.ret(new_dictionary(R, [(new_string(R, k), new_number(R, v)) for k, v in said.items()]))


def _srgb_profile() -> Optional[bytes]:
    try:
        from PIL import ImageCms

        return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    except (ImportError, OSError):
        return None


@libc("CGColorSpaceCopyICCData", "CGColorSpaceCopyICCProfile")
def _profile(L):
    data = _srgb_profile()
    L.ret(new_data(_R(L), data) if data else 0)


@libc("CGColorSpaceCreateWithICCData", "CGColorSpaceCreateWithICCProfile")
def _space_of_profile(L):
    """(Colours are taken as sRGB's.)"""
    from .colorspaces import space

    L.ret(space(_R(L), "SRGB") if L.arg(0) else 0)

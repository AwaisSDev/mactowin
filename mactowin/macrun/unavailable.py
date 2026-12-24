"""Services of the Mac that Windows has no counterpart for, or that mactowin does not have yet. Each call gives
the answer it gives on a Mac where the thing is missing (no MIDI devices, no such property, nobody to send
an event to), so that programs carry on without it instead of stopping."""

from __future__ import annotations

import struct

from .foundation import new_array
from .libsystem import libc


def _answers(code: int, *names: str) -> None:
    def fn(L):
        L.ret(code & 0xFFFFFFFF if code < 0 else code)
    libc(*names)(fn)


NO_OBJECT = 0

# ---------------------------------------------------------------- sound: Core Audio, Audio Units, music, MIDI
_answers(0x77686F3F, "AudioObjectGetPropertyData", "AudioObjectSetPropertyData", "AudioObjectGetPropertyDataSize",     # 'who?'
         "AudioDeviceCreateIOProcID", "AudioDeviceStart", "AudioDeviceStop", "AudioHardwareCreateAggregateDevice")
_answers(0, "AudioObjectHasProperty", "AudioObjectIsPropertySettable", "AudioObjectAddPropertyListener",
         "AudioObjectRemovePropertyListener", "AudioObjectAddPropertyListenerBlock", "AudioObjectRemovePropertyListenerBlock",
         "AudioComponentFindNext", "AudioComponentCount", "AudioServicesDisposeSystemSoundID")
_answers(-10879, "AudioComponentInstanceNew", "AudioUnitInitialize", "AudioUnitUninitialize", "AudioUnitGetProperty",
         "AudioUnitSetProperty", "AudioUnitSetParameter", "AudioUnitGetParameter", "AudioUnitRender", "AudioUnitReset",
         "AudioUnitAddRenderNotify", "AudioUnitRemoveRenderNotify", "AudioOutputUnitStart", "AudioOutputUnitStop",
         "MusicDeviceMIDIEvent")
_answers(-10867, "NewAUGraph", "DisposeAUGraph", "AUGraphAddNode", "AUGraphConnectNodeInput", "AUGraphInitialize",
         "AUGraphNodeInfo", "AUGraphOpen", "AUGraphStart", "AUGraphStop", "AUGraphUpdate", "AUGraphIsRunning")
_answers(-10843, "MIDIClientCreate", "MIDIClientCreateWithBlock", "MIDIClientDispose", "MIDIDestinationCreate",
         "MIDISourceCreate", "MIDIInputPortCreate", "MIDIOutputPortCreate", "MIDIPortConnectSource",
         "MIDIPortDisconnectSource", "MIDIPortDispose", "MIDIEndpointDispose", "MIDIReceived", "MIDISend",
         "MIDIFlushOutput", "MIDIObjectFindByUniqueID", "MIDIObjectGetIntegerProperty", "MIDIObjectSetIntegerProperty",
         "MIDIObjectGetStringProperty", "MIDIObjectSetStringProperty", "MIDIObjectGetProperties", "MIDIRestart",
         "NewMusicPlayer", "DisposeMusicPlayer", "MusicPlayerSetSequence", "MusicPlayerStart", "MusicPlayerStop",
         "MusicPlayerPreroll", "MusicPlayerSetTime", "MusicPlayerGetTime", "MusicPlayerIsPlaying",
         "NewMusicSequence", "DisposeMusicSequence", "MusicSequenceFileLoad", "MusicSequenceGetTrackCount",
         "MusicSequenceGetIndTrack", "NewMusicEventIterator", "DisposeMusicEventIterator", "MusicEventIteratorNextEvent",
         "MusicEventIteratorHasCurrentEvent", "MusicEventIteratorHasNextEvent", "MusicEventIteratorHasPreviousEvent",
         "MusicEventIteratorGetEventInfo", "MusicEventIteratorDeleteEvent", "MusicEventIteratorSeek")
_answers(0, "MIDIGetNumberOfDevices", "MIDIGetNumberOfDestinations", "MIDIGetNumberOfSources", "MIDIGetDevice",
         "MIDIGetDestination", "MIDIGetSource", "MIDIDeviceGetNumberOfEntities", "MIDIDeviceGetEntity",
         "MIDIEntityGetNumberOfDestinations", "MIDIEntityGetNumberOfSources", "MIDIEntityGetDestination",
         "MIDIEntityGetSource", "MIDIPacketListInit", "MIDIPacketListAdd")

# ---------------------------------------------------------------- AppleScript's component, the component and resource managers
_answers(-1750, "OSACompile", "OSAExecute", "OSAExecuteEvent", "OSALoad", "OSAStore", "OSADispose", "OSAGetSource",      # errOSASystemError
         "OSADisplay", "OSACoerceFromDesc", "OSACoerceToDesc", "OSACopyID", "OSAGetHandler", "OSASetHandler",
         "OSAGetHandlerNames", "OSAGetProperty", "OSASetProperty", "OSAGetPropertyNames", "OSAMakeContext",
         "OSAScriptError", "OSAScriptingComponentName", "OSAGetScriptInfo", "OSASetScriptInfo", "OSAGetActiveProc",
         "OSASetActiveProc", "OSAGetSendProc", "OSASetSendProc", "OSAGetResumeDispatchProc", "OSASetResumeDispatchProc",
         "OSASetDefaultTarget", "OSAStoreFile", "OSALoadFile")
_answers(0, "OpenDefaultComponent", "OpenComponent", "FindNextComponent", "CloseComponent", "GetComponentInfo",
         "CurResFile", "Count1Resources", "Count1Types", "Get1Resource", "Get1NamedResource", "Get1IndResource", "Unique1ID",
         "GetMaxResourceSize", "GetResourceSizeOnDisk", "UseResFile", "CloseResFile", "SetResLoad", "ChangedResource",
         "AddResource", "RemoveResource", "SetResAttrs", "GetResAttrs", "GetResInfo", "Get1IndType")
_answers(-1, "FSOpenResFile")
_answers(-192, "ResError")                                # resNotFound
_answers(-1409, "FSCreateResFile", "FSGetForkSize", "FSReadFork", "FSWriteFork", "FSOpenFork")         # errFSForkNotFound

# ---------------------------------------------------------------- keys, archives, events between programs
_answers(-25300, "SecItemImport", "SecKeychainFindInternetPassword", "SecKeychainItemCopyAttributesAndData",
         "SecKeychainItemFreeAttributesAndData", "SecKeychainItemFreeContent")             # errSecItemNotFound
_answers(-61, "SecKeychainAddInternetPassword", "SecKeychainItemModifyContent")            # wrPermErr
_answers(0, "SecKeyCreateDecryptedData", "SecKeyCreateEncryptedData", "SecAccessControlCreateWithFlags")
_answers(0, "xar_open", "xar_file_first", "xar_file_next", "xar_iter_new", "xar_get_path", "xar_get_safe_path",
         "xar_subdoc_first", "xar_subdoc_next", "xar_subdoc_name", "xar_prop_next", "xar_prop_first")
_answers(-1, "xar_close", "xar_extract_tofile", "xar_extract", "xar_prop_get", "xar_subdoc_prop_get", "xar_verify")
_answers(-600, "AESendMessage", "AESend", "GetProcessForPID", "LSOpenFromURLSpec")        # procNotFound: no Mac program there
_answers(-1700, "CreateObjSpecifier", "CreateRangeDescriptor", "CreateCompDescriptor")    # errAECoercionFail
_answers(0, "AESetInteractionAllowed", "PushSymbolicHotKeyMode", "PopSymbolicHotKeyMode", "CGSMainConnectionID",
         "CGSEventIsAppUnresponsive", "CSBackupSetItemExcluded", "ReleaseIconRef", "GetIconRefFromFileInfo", "GetIconRef",
         "IconRefToIconFamily", "IODisplayCreateInfoDictionary", "MDItemCreate", "QLThumbnailImageCreate",
         "CGDisplayStreamCreate", "CGDisplayStreamCreateWithDispatchQueue", "CGContextCopyWindowCaptureContentsToRect",
         "IOObjectIsEqualTo", "ProcessInformationCopyDictionary", "asl_send", "asl_open", "asl_close", "asl_free")
_answers(1, "CGDisplayStreamStart", "CGDisplayStreamStop")

# ---------------------------------------------------------------- items of the login window and the Finder's sidebar


@libc("LSSharedFileListCreate", "LSSharedFileListInsertItemURL", "LSSharedFileListItemCopyResolvedURL")
def _no_list(L):
    L.ret(NO_OBJECT)                                      # (no such list: programs then offer no "at login")


@libc("LSSharedFileListCopySnapshot")
def _no_snapshot(L):
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<I", 0))
    L.ret(new_array(L.m.objc, []))


@libc("LSSharedFileListItemRemove", "LSSharedFileListItemResolve", "LSSharedFileListAddObserver",
      "LSSharedFileListRemoveObserver", "LSSharedFileListRemoveAllItems")
def _list_error(L):
    L.ret(-50 & 0xFFFFFFFF)


@libc("CopySymbolicHotKeys")
def _hot_keys(L):
    if L.arg(0):
        L.m.put_u64(L.arg(0), new_array(L.m.objc, []))
    L.ret(0)

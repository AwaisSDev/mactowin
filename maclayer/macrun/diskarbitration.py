"""DiskArbitration: there is one disk, the one programs see as "/". What it is called, how large it is and where it lies."""

from __future__ import annotations

import os
import shutil

from .corefoundation import _cell
from .foundation import from_python, new_string
from .foundation_collections import new_dictionary
from .foundation_extras import new_url, url_path
from .libsystem import libc
from .objc import data_provider

BSD_NAME = "disk3s1"                                       # (as statfs says)
_KEYS = {**{f"Volume{k}": f"DAVolume{k}" for k in ("Kind", "Mountable", "Name", "Network", "Path", "Type", "UUID")},
         **{f"Media{k}": f"DAMedia{k}" for k in ("BlockSize", "BSDMajor", "BSDMinor", "BSDName", "BSDUnit", "Content", "Ejectable", "Encrypted", "Icon",
                                                "Kind", "Leaf", "Name", "Path", "Removable", "Size", "Type", "UUID", "Whole", "Writable")},
         **{f"Device{k}": f"DADevice{k}" for k in ("GUID", "Internal", "Model", "Path", "Protocol", "Revision", "Unit", "Vendor")},
         "BusName": "DABusName", "BusPath": "DABusPath"}
for _name, _text in _KEYS.items():
    data_provider(f"_kDADiskDescription{_name}Key")(lambda R, t=_text: _cell(R, new_string(R, t)))


@libc("DASessionCreate", "DAApprovalSessionCreate")
def _session(L):
    R = L.m.objc
    L.ret(R.alloc(R.host("NSObject")))


@libc("DARegisterDiskAppearedCallback", "DARegisterDiskDisappearedCallback", "DARegisterDiskDescriptionChangedCallback",
      "DARegisterDiskMountApprovalCallback", "DARegisterDiskUnmountApprovalCallback", "DASessionScheduleWithRunLoop",
      "DASessionUnscheduleFromRunLoop", "DASessionSetDispatchQueue", "DAUnregisterCallback", "DAUnregisterApprovalCallback",
      "DADiskUnmount", "DADiskMount", "DADiskEject", "DADiskRename", "DADiskClaim", "DADiskUnclaim")
def _nothing_happens(L):
    L.ret(0)


def _disk(L) -> int:
    R = L.m.objc
    held = R.data_cells.get("disk")
    if held is None:
        held = R.data_cells["disk"] = R.alloc(R.host("NSObject"))
    return held


@libc("DADiskCreateFromBSDName")
def _from_name(L):
    name = L.s(2).decode("utf-8", "replace").rsplit("/", 1)[-1]
    L.ret(_disk(L) if name in (BSD_NAME, BSD_NAME[:-2]) else 0)


@libc("DADiskCreateFromVolumePath")
def _from_path(L):
    R = L.m.objc
    L.ret(_disk(L) if L.arg(2) and url_path(R, L.arg(2)).rstrip("/") == "" else 0)


@libc("DADiskCopyWholeDisk")
def _whole(L):
    L.ret(L.arg(0))


@libc("DADiskGetBSDName")
def _bsd_name(L):
    if not L.arg(0):
        return L.ret(0)
    at = L.data.get("bsd-name")
    if at is None:
        at = L.data["bsd-name"] = L.malloc_(16)
        L.m.write(at, BSD_NAME.encode() + b"\0")
    L.ret(at)


@libc("DADiskCopyDescription")
def _description(L):
    R = L.m.objc
    if not L.arg(0):
        return L.ret(0)
    root = os.path.splitdrive(os.path.abspath(os.sep))[0]
    about = {"DAVolumeKind": "apfs", "DAVolumeName": root or "Macintosh HD", "DAVolumeMountable": True, "DAVolumeNetwork": False,
             "DAMediaBSDName": BSD_NAME, "DAMediaName": root or "Macintosh HD", "DAMediaSize": shutil.disk_usage(os.path.abspath(os.sep)).total,
             "DAMediaBlockSize": 4096, "DAMediaWritable": True, "DAMediaRemovable": False, "DAMediaEjectable": False, "DAMediaWhole": False,
             "DAMediaLeaf": True, "DADeviceInternal": True, "DADeviceModel": "Disk", "DADeviceProtocol": "Apple Fabric"}
    pairs = [(new_string(R, k), from_python(R, v)) for k, v in about.items()]
    pairs.append((new_string(R, "DAVolumePath"), new_url(R, "file:///")))
    L.ret(new_dictionary(R, pairs))


__all__ = ["BSD_NAME"]

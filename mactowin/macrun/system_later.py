"""Functions of the system that newer programs use: more of the file calls, the network's settings, collections of fonts, pictures
scaled in memory. What macOS alone has (Bonjour's service, clocks that ring, the video encoder) answers that it is not there."""

from __future__ import annotations

import os
import platform
import struct
import tempfile
import uuid

from .foundation import new_array, new_string, py_str
from .libsystem import libc
from .objc import Runtime, _R, data_provider, host_class
from .posix import _at_path, _fd, _iovecs, _oserr, _statfs_blob

EINVAL = 22


# ======================================================================= files

@libc("preadv")
def _preadv(L):
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    total, at = 0, L.sarg(3)
    try:
        pos = f.fh.tell()
        f.fh.seek(at)
        for base, n in _iovecs(L, L.arg(1), L.iarg(2)):
            data = f.fh.read(n)
            L.m.write(base, data)
            total += len(data)
            if len(data) < n:
                break
        f.fh.seek(pos)
    except (OSError, ValueError) as e:
        return _oserr(L, e if isinstance(e, OSError) else OSError(EINVAL, ""))
    L.ret(total)


@libc("pwritev")
def _pwritev(L):
    f = _fd(L)
    if f is None:
        return L.ret(-1)
    data = b"".join(L.m.read(b, n) for b, n in _iovecs(L, L.arg(1), L.iarg(2)) if n)
    try:
        pos = f.fh.tell()
        f.fh.seek(L.sarg(3))
        f.fh.write(data)
        f.fh.seek(pos)
    except OSError as e:
        return _oserr(L, e)
    L.ret(len(data))


@libc("linkat")
def _linkat(L):
    try:
        os.link(_at_path(L, 0, 1), _at_path(L, 2, 3))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("symlinkat")
def _symlinkat(L):
    try:
        os.symlink(L.s(0).decode("utf-8", "replace"), _at_path(L, 1, 2))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("fchmodat")
def _fchmodat(L):
    try:
        os.chmod(_at_path(L, 0, 1), L.arg(2) & 0o7777)
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


def _shared_path(L) -> str:
    folder = os.path.join(tempfile.gettempdir(), "mactowin-shm")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "".join(c if c.isalnum() or c in "._-" else "_" for c in L.s(0).decode("utf-8", "replace")))


@libc("shm_open")
def _shm_open(L):
    """Shared memory with a name: a file in a folder of its own."""
    from .libsystem import _open

    tmp = L.new_cstr(_shared_path(L).encode())
    L.m.set_x(0, tmp)
    _open(L)
    L.free_(tmp)


@libc("shm_unlink")
def _shm_unlink(L):
    try:
        os.remove(_shared_path(L))
        L.ret(0)
    except OSError as e:
        _oserr(L, e)


@libc("getmntinfo_r_np")
def _mounts(L):
    buf = L.malloc_(2168)
    L.m.write(buf, _statfs_blob())
    L.m.put_u64(L.arg(0), buf)
    L.ret(1)


@libc("clock_getres")
def _resolution(L):
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<qq", 0, 1000 if L.iarg(0) in (0, 6) else 42))
    L.ret(0)


@libc("posix_spawn_file_actions_addfchdir_np", "posix_spawn_file_actions_addfchdir")
def _spawn_folder(L):
    from .process import _actions

    fd = L.iarg(1)
    path = L.data.get("dirfds", {}).get(fd) or (L.fds[fd].name if fd in L.fds else "")
    if not path:
        return L.ret(9)                                   # EBADF
    _actions(L).setdefault(L.m.u64(L.arg(0)), []).append(("chdir", path))
    L.ret(0)


@libc("pthread_getschedparam")
def _schedule(L):
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<i", 1))
    if L.arg(2):
        L.m.write(L.arg(2), struct.pack("<ii", 31, 0))
    L.ret(0)


@libc("pthread_attr_getschedparam")
def _attr_schedule(L):
    L.m.write(L.arg(1), struct.pack("<ii", 31, 0))
    L.ret(0)


@libc("class_getImageName")
def _class_image(L):
    c = _R(L).by_addr.get(L.arg(0))
    if c is None:
        return L.ret(0)
    names = _R(L).data_cells.setdefault("class-images", {})
    path = L.m.images[0].path if c.guest and L.m.images else "/usr/lib/libobjc.A.dylib"
    if path not in names:
        from .libsystem import guest_path

        names[path] = L.new_cstr(guest_path(path) if c.guest else path.encode())
    L.ret(names[path])


@libc("backtrace_async")
def _backtrace_async(L):
    if L.arg(2):
        L.m.write(L.arg(2), bytes(4))
    L.ret(0)


@libc("host_get_clock_service", "clock_alarm", "mach_port_set_attributes", "mach_port_destroy")
def _no_clock(L):
    L.ret(5 if L.stub_kind in ("host_get_clock_service", "clock_alarm") else 0)      # KERN_FAILURE


# ======================================================================= the network's settings (SystemConfiguration)

for _type, _text in (("Ethernet", "Ethernet"), ("IEEE80211", "IEEE80211"), ("Bluetooth", "Bluetooth")):
    data_provider(f"_kSCNetworkInterfaceType{_type}")(lambda R, t=_text: _text_cell(R, t))


def _text_cell(R: Runtime, text: str) -> int:
    cell = R.m.alloc_data(8)
    R.m.put_u64(cell, new_string(R, text))
    return cell


@libc("SCDynamicStoreCreate", "SCDynamicStoreCreateWithOptions")
def _store(L):
    R = _R(L)
    obj = R.alloc(R.host("NSObject"))
    R.state[obj] = {"store": True}
    L.ret(obj)


@libc("SCDynamicStoreCopyComputerName")
def _computer_name(L):
    if L.arg(1):
        L.m.write(L.arg(1), struct.pack("<I", 0x08000100))
    L.ret(new_string(_R(L), platform.node().split(".")[0] or "Computer"))


@libc("SCDynamicStoreKeyCreateProxies", "SCDynamicStoreKeyCreateComputerName", "SCDynamicStoreKeyCreateHostNames")
def _store_key(L):
    L.ret(new_string(_R(L), {"Proxies": "State:/Network/Global/Proxies", "ComputerName": "Setup:/System",
                             "HostNames": "Setup:/Network/HostNames"}[L.stub_kind[len("SCDynamicStoreKeyCreate"):]]))


@libc("SCDynamicStoreSetNotificationKeys", "SCDynamicStoreSetDispatchQueue")
def _store_watch(L):
    L.ret(1)                                              # (nothing in it changes)


@libc("SCError")
def _sc_error(L):
    L.ret(0)


@libc("SCNetworkInterfaceCopyAll")
def _interfaces(L):
    R = _R(L)
    if "interfaces" not in R.data_cells:
        number = uuid.getnode()
        address = ":".join(f"{number >> shift & 0xFF:02x}" for shift in range(40, -8, -8))
        obj = R.alloc(R.host("NSObject"))
        R.state[obj] = {"BSDName": "en0", "HardwareAddressString": address, "InterfaceType": "Ethernet", "LocalizedDisplayName": "Ethernet"}
        R.data_cells["interfaces"] = [obj]
    L.ret(new_array(R, R.data_cells["interfaces"]))


@libc("SCNetworkInterfaceGetBSDName", "SCNetworkInterfaceGetHardwareAddressString", "SCNetworkInterfaceGetInterfaceType",
      "SCNetworkInterfaceGetLocalizedDisplayName")
def _interface(L):
    R = _R(L)
    st, key = R.state.get(L.arg(0)), L.stub_kind[len("SCNetworkInterfaceGet"):]
    if not isinstance(st, dict) or key not in st:
        return L.ret(0)
    if isinstance(st[key], str):
        st[key] = new_string(R, st[key])
    L.ret(st[key])


NOT_RUNNING = -65563                                      # kDNSServiceErr_ServiceNotRunning


@libc("DNSServiceBrowse", "DNSServiceCreateConnection", "DNSServiceRegister", "DNSServiceRegisterRecord", "DNSServiceResolve",
      "DNSServiceSetDispatchQueue", "DNSServiceProcessResult", "DNSServiceGetAddrInfo", "DNSServiceQueryRecord")
def _bonjour(L):
    L.ret(NOT_RUNNING)


@libc("DNSServiceRefDeallocate")
def _bonjour_end(L):
    pass


@libc("DNSServiceRefSockFD")
def _bonjour_fd(L):
    L.ret(-1)


# ======================================================================= collections of fonts

host_class("__CTFontCollection", "NSObject")


@libc("CTFontCollectionCreateFromAvailableFonts", "CTFontCollectionCreateWithFontDescriptors", "CTFontCollectionCreateCopyWithFontDescriptors")
def _collection(L):
    R = _R(L)
    given = L.arg(1) if "Copy" in L.stub_kind else L.arg(0)
    obj = R.alloc(R.host("__CTFontCollection"))
    wanted = None if "Available" in L.stub_kind else [R.send(given, "objectAtIndex:", i) for i in range(R.send(given, "count"))] if given else []
    R.state[obj] = ("fonts", wanted)
    L.ret(obj)


@libc("CTFontCollectionCreateMatchingFontDescriptors", "CTFontDescriptorCreateMatchingFontDescriptors",
      "CTFontCollectionCreateMatchingFontDescriptorsWithOptions")
def _matching(L):
    from .appkit_fonts import _faces, families
    from .coretext import _desc, _descriptor

    R, st = _R(L), _R(L).state.get(L.arg(0))
    if isinstance(st, tuple) and st and st[0] == "fonts":
        wanted = st[1]
    else:
        wanted = [L.arg(0)] if L.arg(0) else []
    names = [f for f in families(R) if isinstance(f, str)]
    found = []
    if wanted is None:
        found = [f for name in names for f in _faces(name)]
    else:
        lower = {n.lower() for n in names}
        for w in wanted:
            d = _desc(R, w)
            if d["face"].family.lower() in lower:
                found += [f for f in _faces(d["face"].family) if (f.bold, f.italic) == (d["face"].bold, d["face"].italic)] or _faces(d["face"].family)
    L.ret(new_array(R, [_descriptor(R, 0.0, f) for f in found]))


@libc("CTFontCopyName")
def _font_name(L):
    from .coretext import _name, font_face

    R = _R(L)
    kind = py_str(R, L.arg(1)) if L.arg(1) else ""
    L.ret(new_string(R, _name(font_face(R, L.arg(0)), "Family" if "Family" in kind else "PostScript" if "PostScript" in kind else "Full")))


# ======================================================================= pictures and data

@libc("CGColorSpaceCopyPropertyList")
def _space_list(L):
    L.ret(0)


@libc("CGDataProviderCreateDirect")
def _provider_direct(L):
    """Bytes a program makes as they are asked for: all of them, now."""
    from .coregraphics_image import new_provider

    info, size, table = L.arg(0), L.arg(1), L.arg(2)
    # {version, getBytePointer, releaseBytePointer, getBytesAtPosition, releaseInfo}
    pointer, give_back, copy, release = struct.unpack("<4Q", L.m.read(table + 8, 32))
    data = b""
    if pointer:
        at = L.m.call(pointer, info)
        if at:
            data = L.m.read(at, size)
            if give_back:
                L.m.call(give_back, info, at)
    if not data and copy and size:
        buf = L.malloc_(size)
        n = L.m.call(copy, info, buf, 0, size)
        data = L.m.read(buf, min(n, size)) if n else b""
        L.free_(buf)
    if release:
        L.m.call(release, info)
    L.ret(new_provider(_R(L), data))


def _image_buffer(L, at: int):
    """vImage_Buffer: data, height, width, bytes in a row."""
    return struct.unpack("<4Q", L.m.read(at, 32))


@libc("vImageScale_ARGB8888")
def _scale(L):
    from PIL import Image

    data, h, w, row = _image_buffer(L, L.arg(0))
    to, th, tw, trow = _image_buffer(L, L.arg(1))
    if not (w and h and tw and th):
        return L.ret(-21766)                              # kvImageInvalidParameter
    img = Image.frombytes("RGBA", (w, h), L.m.read(data, row * h), "raw", "RGBA", row).resize((tw, th), Image.LANCZOS)
    flat = img.tobytes()
    for y in range(th):
        L.m.write(to + trow * y, flat[4 * tw * y:4 * tw * (y + 1)])
    L.ret(0)


@libc("CMSampleBufferCreateReady", "CMSampleBufferCreate", "VTCompressionSessionEncodeFrameWithOutputHandler", "VTCompressionSessionCreate",
      "VTCompressionSessionEncodeFrame", "VTDecompressionSessionCreate")
def _no_encoder(L):
    L.ret(-12903)                                         # kVTInvalidSessionErr: there is no encoder to give the pictures to


@libc("CGSSetWindowBackgroundBlurRadius")
def _blur(L):
    L.ret(0)


@libc("CGWarpMouseCursorPosition")
def _warp(L):
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.SetCursorPos(int(L.m.d(0)), int(L.m.d(1)))
    L.ret(0)


@libc("_AXUIElementGetWindow")
def _ax_window(L):
    L.ret(-25205)                                         # kAXErrorAttributeUnsupported

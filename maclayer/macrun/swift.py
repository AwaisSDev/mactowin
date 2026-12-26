"""Swift programs: the Swift runtime, its hooks into the Objective-C runtime, and the SDK overlays.

The Swift runtime and standard library (libswiftCore, libswift_Concurrency, ...) are the real ones,
built by the open-source Swift project for Apple's arm64 ABI (see tools/macrun-swift): they run in
the emulator like any other library. What macOS adds around them is answered here:

- the parts of libobjc and dyld the Swift runtime calls into (realizing Swift classes, image
  callbacks, getsectiondata),
- the "overlays" that macOS ships in /usr/lib/swift but the open-source toolchain does not
  (libswiftDarwin, libswiftDispatch, libswiftObjectiveC, ...): small Swift wrappers around C APIs,
  implemented here by their mangled names.

Swift's calling convention is the C one for these, except that a method's `self` arrives in x20.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Optional

from ..util import MacLayerError
from .libsystem import _FUNCS, libc

SWIFT_VERSION = "6.4.4"


# The Swift runtime (built by swift.org, Apache-2.0 with Runtime Library Exception): shipped with maclayer
# as an archive, unpacked into the cache on first use, every file checked against these hashes.
_HERE = Path(__file__).resolve().parent
OVERLAY_DIRS = {"arm64": _HERE / "swift", "x86_64": _HERE / "x86_64" / "swift"}   # maclayer's own overlays too
RUNTIME_SHA256 = {
    "libswiftCore.dylib": "bd0fba9eb1ff82e4c90ee9b79f748be465bee50d9f444ff844e456a5fbf19cc6",
    "libswiftDistributed.dylib": "7125101ba562825c93cc59bff01ea0f6c7ab912b478fdd3e7258a33baed48d06",
    "libswiftObservation.dylib": "c36778f197c0a53867185b0a3e93978f81dc6a748bacb690cc1bc08538c35b2c",
    "libswiftRegexBuilder.dylib": "0185f5684bc8a0cd6d27dd84f040a643d628c5371166b715bb8bbdb5ec266434",
    "libswiftSwiftOnoneSupport.dylib": "81536076083cf6f2b1373c21c3241f08e3bbc7128219353f539305aa3ccd59f7",
    "libswiftSynchronization.dylib": "408af6ea0eaeded87c846a4da68e83e5835d73063afcb27f4925c1f51d355f38",
    "libswift_Builtin_float.dylib": "07e424ff8f3a7ce9b02f6a0936a19eaf76560c6945169a12c76beabd33dc774e",
    "libswift_Concurrency.dylib": "a476ad1fdc6af9d9644b5248dde693d34deaa0bbb422a32cf0d4afdfc2fec8d6",
    "libswift_Differentiation.dylib": "11b422c7019e2dfa46488bc3fd3bad356269e38a119b9e7b9c59d8a17a73f0ef",
    "libswift_RegexParser.dylib": "bd115a22ce509c8501d3a5f966c8f9917f22c732b27d5f823f85742644d3735a",
    "libswift_StringProcessing.dylib": "b50af768e6844595b51c0c2bdaf60c57864fa075d96b32e44087f1f9a4a922e1",
    "libswift_Volatile.dylib": "b23995dae7c3d4c5002178249981e1b7ca307713d38d3ebac12f2ec334a5f9a8",
}
RUNTIME_SHA256_INTEL = {
    "libswiftCore.dylib": "c4bde1c3c81db2ba272540dc747cb6054a9b9c0a103266c732343e0596b28001",
    "libswiftDistributed.dylib": "ffc774bed7c1222991e16963d0796b070440637ea73feb6323d70f5129add902",
    "libswiftObservation.dylib": "0fbb609787587f8da93f127799aa3f1f2dea8a2bea121b40eeedbfa3e911c244",
    "libswiftRegexBuilder.dylib": "4b5d35a8b0ac7977c9e788d61852212d002c6fd34ec78bc85386a5075ddad587",
    "libswiftSwiftOnoneSupport.dylib": "63f4c8f5254f61a8d7bcee96a63b118e58118b9e1dccc54bd22f864bff211a52",
    "libswiftSynchronization.dylib": "0c58a0b3d456981c076f981bb989b569690260f9b582bab77b710c8ead65cab1",
    "libswift_Builtin_float.dylib": "0573862285f31884cf98e6f825aeed3db91d0e8939b36e01f9f8975cec63f43b",
    "libswift_Concurrency.dylib": "77b3ead52bb18803f379c46b744c912a0a37ab9dd5a840f622959904b94274e5",
    "libswift_Differentiation.dylib": "8b011bb2afddd3b782158044add52fc3c6984e818efafdffb84463bc652a3bb3",
    "libswift_RegexParser.dylib": "74038066f62755b12b30649de767a47d98c2862bb62d102b05f347c7ee4cd8bb",
    "libswift_StringProcessing.dylib": "668dae8d853f0218fbb6121becefa94d01c7b322036ae38f85df720f7fb5eba9",
    "libswift_Volatile.dylib": "e41b46aee881b44306a1c46b10477a30f14d263fa0125d6678b45cfd15ad6bb7",
}
ALIASES = {"libswiftCompatibilitySpan.dylib": "libswiftCore.dylib"}   # symlinks in Apple's /usr/lib/swift


def _verified(d: Path, sums: dict) -> bool:
    import hashlib

    try:
        return all(hashlib.sha256((d / f).read_bytes()).hexdigest() == h for f, h in sums.items())
    except OSError:
        return False


def runtime_dir(arch: str = "arm64") -> Optional[Path]:
    """Where the Swift runtime libraries are (MACLAYER_SWIFT_RUNTIME, else unpacked into the cache)."""
    env = os.environ.get("MACLAYER_SWIFT_RUNTIME")
    if env:
        return Path(env)
    from ..download import cache_dir

    sums = RUNTIME_SHA256 if arch == "arm64" else RUNTIME_SHA256_INTEL
    archive = OVERLAY_DIRS[arch] / f"swift-runtime-{SWIFT_VERSION}-{arch}.tar.xz"
    d = cache_dir() / "swift-runtime" / (SWIFT_VERSION if arch == "arm64" else f"{SWIFT_VERSION}-{arch}")
    if (d / ".verified").is_file():
        return d
    if not archive.is_file():
        return None
    import shutil
    import tarfile
    import tempfile

    d.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="unpack-", dir=d.parent))
    try:
        with tarfile.open(archive) as t:
            for member in t.getmembers():
                name = Path(member.name).name
                if member.isfile() and (name in sums or name in ("LICENSE.txt", "README.txt")):
                    with t.extractfile(member) as src:
                        (tmp / name).write_bytes(src.read())
        if not _verified(tmp, sums):
            raise MacLayerError("the bundled Swift runtime archive is damaged (checksum mismatch)")
        (tmp / ".verified").write_text(SWIFT_VERSION)
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        try:
            tmp.rename(d)
        except OSError:   # another process unpacked it at the same time
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return d if (d / ".verified").is_file() else None


OVERLAY_DIR = OVERLAY_DIRS["arm64"]                       # (made by tools/macrun-swift)
FOUNDATION_FRAMEWORK = "/System/Library/Frameworks/Foundation.framework/Versions/C/Foundation"


def runtime_library(install_name: str, arch: str = "arm64") -> Optional[Path]:
    """/usr/lib/swift/libswiftX.dylib -> maclayer's overlay or the Swift project's build of it."""
    if install_name.startswith("/System/Library/Frameworks/"):      # a framework written in Swift
        own = OVERLAY_DIRS[arch] / (Path(install_name).name + ".dylib")
        return own if own.is_file() and not own.name.startswith("lib") else None
    if not install_name.startswith("/usr/lib/swift/"):
        return None
    own = OVERLAY_DIRS[arch] / Path(install_name).name
    if own.is_file():
        return own
    framework = OVERLAY_DIRS[arch] / Path(install_name).name.replace("libswift", "", 1)     # (libswiftNetwork: Network's part
    if framework.is_file():                                                          # written in Swift, once apart)
        return framework
    d = runtime_dir(arch)
    if d is None:
        return None
    name = Path(install_name).name
    p = d / ALIASES.get(name, name)
    return p if p.is_file() else None


# ======================================================================= dyld: sections by header

def _image_at(m, header: int):
    for img in m.images:
        if img.base + m.slides[id(img)] == header:
            return img
    return None


def _find_section(m, header: int, segname: bytes, sectname: bytes):
    img = _image_at(m, header)
    if img is None:
        return None
    slide = m.slides[id(img)]
    seg_name, sect_name = segname.decode(), sectname.decode()
    for seg in img.segments:
        if seg.name != seg_name:
            continue
        for sect, addr, size, _off in seg.sections:
            if sect == sect_name:
                return addr + slide, size
    return None


@libc("getsectiondata")
def _getsectiondata(L):
    found = _find_section(L.m, L.arg(0), L.s(1), L.s(2))
    if L.arg(3):
        L.m.put_u64(L.arg(3), found[1] if found else 0)
    L.ret(found[0] if found else 0)


@libc("getsectbynamefromheader_64", "getsegbyname", "getsectbyname")
def _getsect(L):
    """The section (or segment) command itself, in the mapped header; its addresses are the unslid ones."""
    m, by_header = L.m, L.stub_kind.startswith("getsectbynamefrom")
    header = L.arg(0) if by_header else m.image_handle(m.images[0])
    segment = L.s(1 if by_header else 0)
    section = None if L.stub_kind == "getsegbyname" else L.s(2 if by_header else 1)
    at = header + 32
    for _ in range(struct.unpack("<I", m.read(header + 16, 4))[0]):
        cmd, size = struct.unpack("<II", m.read(at, 8))
        if cmd == 0x19:                                      # LC_SEGMENT_64
            if section is None:
                if m.read(at + 8, 16).rstrip(b"\0") == segment:
                    return L.ret(at)
            else:
                for i in range(struct.unpack("<I", m.read(at + 64, 4))[0]):
                    s = at + 72 + 80 * i
                    if m.read(s, 16).rstrip(b"\0") == section and m.read(s + 16, 16).rstrip(b"\0") == segment:
                        return L.ret(s)
        at += size
    L.ret(0)


@libc("getsegmentdata")
def _getsegmentdata(L):
    img = _image_at(L.m, L.arg(0))
    name = L.s(1).decode()
    for seg in (img.segments if img is not None else []):
        if seg.name == name:
            if L.arg(2):
                L.m.put_u64(L.arg(2), seg.vmsize)
            return L.ret(seg.vmaddr + L.m.slides[id(img)])
    if L.arg(2):
        L.m.put_u64(L.arg(2), 0)
    L.ret(0)


# ======================================================================= libobjc's Swift hooks

@libc("objc_addLoadImageFunc")
def _objc_add_load_image(L):
    fn = L.arg(0)
    L.m.objc.data_cells.setdefault("load_image_funcs", []).append(fn)
    for img in list(L.m.images):
        L.m.call(fn, img.base + L.m.slides[id(img)])


@libc("objc_setHook_getClass", "objc_setHook_getImageName", "objc_setHook_lazyClassNamer")
def _objc_set_hook(L):
    # maclayer's runtime finds classes itself; report "no previous hook" where one is asked for
    if L.stub_kind != "objc_setHook_lazyClassNamer" and L.arg(1):
        L.m.put_u64(L.arg(1), L.m.stub_for("_" + {"objc_setHook_getClass": "_maclayer_default_getClass",
                                                    "objc_setHook_getImageName": "_maclayer_default_getImageName"}
                                           [L.stub_kind]) or 0)


@libc("_maclayer_default_getClass")
def _default_get_class(L):
    c = L.m.objc.by_name.get(L.s(0).decode("utf-8", "replace"))
    if L.arg(1):
        L.m.put_u64(L.arg(1), c.addr if c else 0)
    L.ret(1 if c else 0)


@libc("_maclayer_default_getImageName")
def _default_get_image_name(L):
    L.ret(0)


@libc("_objc_realizeClassFromSwift", "objc_readClassPair")
def _objc_realize_from_swift(L):
    cls = L.arg(0)
    L.m.objc.refresh(cls)         # the Swift runtime may have rewritten it since we last looked
    L.ret(cls)


@libc("class_setSuperclass")
def _class_set_superclass(L):
    R = L.m.objc
    c = R.class_at(L.arg(0))
    old = c.superclass.addr if c.superclass else 0
    c.superclass = R.class_at(L.arg(1)) if L.arg(1) else None
    L.m.put_u64(L.arg(0) + 8, L.arg(1))
    R.cache.clear()
    L.ret(old)


@libc("object_setClass")
def _object_set_class(L):
    obj = L.arg(0)
    if not obj:
        return L.ret(0)
    old = L.m.u64(obj)
    L.m.put_u64(obj, L.arg(1))
    L.ret(old)


@libc("objc_constructInstance")
def _objc_construct(L):
    if L.arg(1):
        L.m.put_u64(L.arg(1), L.arg(0))
    L.ret(L.arg(1))


@libc("objc_destructInstance")
def _objc_destruct(L):
    L.ret(L.arg(0))


@libc("object_dispose")
def _object_dispose(L):
    if L.arg(0):
        L.free_(L.arg(0))
    L.ret(0)


@libc("_objc_rootAutorelease")
def _root_autorelease(L):
    L.ret(L.arg(0))


# ======================================================================= the SDK overlays

def _call_c(L, name: str, *args: int) -> int:
    """Run the C implementation of name with these arguments; returns x0."""
    for i, a in enumerate(args):
        L.m.set_x(i, a & 0xFFFFFFFFFFFFFFFF)
    _FUNCS[name](L)
    return L.m.x(0)


# --- libswiftDarwin
@libc("$s6Darwin6stderrSpySo7__sFILEVGvg", "$s6Darwin6stdoutSpySo7__sFILEVGvg", "$s6Darwin5stdinSpySo7__sFILEVGvg")
def _darwin_std_streams(L):
    name = {"$s6Darwin6stderrSpySo7__sFILEVGvg": "___stderrp", "$s6Darwin6stdoutSpySo7__sFILEVGvg": "___stdoutp",
            "$s6Darwin5stdinSpySo7__sFILEVGvg": "___stdinp"}[L.stub_kind]
    L.ret(L.m.u64(L.data[name]))


@libc("$s6Darwin10TIOCGWINSZSuvg")
def _darwin_tiocgwinsz(L):
    L.ret(0x40087468)


@libc("$s6Darwin5ioctlys5Int32VAD_SuSvtF", "$s6Darwin5ioctlys5Int32VAD_SutF")
def _darwin_ioctl(L):
    from .terminal import do_ioctl

    do_ioctl(L, L.iarg(0), L.arg(1) & 0xFFFFFFFF, L.arg(2) if L.stub_kind.endswith("SvtF") else 0)


@libc("$s6Darwin5errnos5Int32Vvg")
def _darwin_errno_get(L):
    L.ret(struct.unpack("<i", L.m.read(L.errno_addr, 4))[0] & 0xFFFFFFFF)


@libc("$s6Darwin5errnos5Int32Vvs")
def _darwin_errno_set(L):
    L.set_errno(L.iarg(0))


# --- libswiftDispatch: DispatchSemaphore.wait() / .signal() (self in x20)
@libc("$sSo21OS_dispatch_semaphoreC8DispatchE4waityyF")
def _sema_wait(L):
    _call_c(L, "dispatch_semaphore_wait", L.m.x(20), 0xFFFFFFFFFFFFFFFF)


@libc("$sSo21OS_dispatch_semaphoreC8DispatchE6signalSiyF")
def _sema_signal(L):
    _call_c(L, "dispatch_semaphore_signal", L.m.x(20))


# --- libswiftObjectiveC: NSObject == (isEqual:)
@libc("$sSo8NSObjectC10ObjectiveCE2eeoiySbAB_ABtFZ")
def _nsobject_eq(L):
    a, b = L.arg(0), L.arg(1)
    if a == b:
        return L.ret(1)
    if not a or not b:
        return L.ret(0)
    R = L.m.objc
    L.ret(1 if R.send(a, "isEqual:", b) & 0xFF else 0)


# ======================================================================= misc system calls the runtime makes

@libc("csops", "csops_audittoken")
def _csops(L):
    # code-signing status: report an unsigned, unrestricted process (all flags clear)
    buf, size = L.arg(2), L.arg(3)
    if buf and size:
        L.m.write(buf, b"\0" * min(size, 4096))
    L.ret(0)


@libc("asl_log", "asl_log_message")
def _asl_log(L):
    # Swift's fatalError() reports through Apple System Log: write the message to stderr
    msg = L.s(3 if L.stub_kind == "asl_log" else 1)
    if msg == b"%s":                                      # (Swift's runtime, which has written it to stderr already)
        return L.ret(0)
    L.err.write(msg.rstrip(b"\n") + b"\n")
    L.err.flush()
    L.ret(0)


@libc("asl_open", "asl_new", "asl_set")
def _asl_handle(L):
    L.ret(0)


# ======================================================================= Foundation hooks the stdlib calls

from .objc import classmethod_, method  # noqa: E402


@method("NSObject", "newTaggedNSStringWithASCIIBytes_:length_:")
@classmethod_("NSObject", "newTaggedNSStringWithASCIIBytes_:length_:")
def _new_tagged_string(R, obj, sel):
    # Apple's Foundation overlay answers this for Swift's small strings (a tagged-pointer NSString);
    # an ordinary NSString works the same for the caller
    from .foundation import new_string

    R.ret(new_string(R, R.m.read(R.x(2), R.x(3)).decode("ascii", "replace")))

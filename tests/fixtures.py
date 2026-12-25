"""Builders for synthetic macOS app bundles used in the test-suite."""

from __future__ import annotations

import plistlib
import struct
import zipfile
from pathlib import Path
from typing import Dict, Iterable, Optional

from maclayer import asar
from maclayer.icons import Image, png_encode

CPU = {"x86_64": 0x01000007, "arm64": 0x0100000C}


def macho_bytes(dylibs: Iterable[str] = ("/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit",),
                arch: str = "x86_64", filetype: int = 2, min_os=(11, 0, 0), extra: bytes = b"") -> bytes:
    cmds = b""
    n = 0
    for d in dylibs:
        name = d.encode() + b"\0"
        size = (24 + len(name) + 7) // 8 * 8
        cmds += struct.pack("<IIIIII", 0xC, size, 24, 2, 0x10000, 0x10000) + name.ljust(size - 24, b"\0")
        n += 1
    ver = (min_os[0] << 16) | (min_os[1] << 8) | min_os[2]
    cmds += struct.pack("<IIIIII", 0x32, 24, 1, ver, ver, 0)
    n += 1
    hdr = struct.pack("<IiiIIIII", 0xFEEDFACF, CPU[arch], 3, filetype, n, len(cmds), 0x85, 0)
    return hdr + cmds + extra + b"\0" * 64


def fat_macho(slices: Dict[str, bytes]) -> bytes:
    out = struct.pack(">II", 0xCAFEBABE, len(slices))
    offset = 4096
    body = b""
    for arch, data in slices.items():
        out += struct.pack(">iiIII", CPU[arch], 3, offset + len(body), len(data), 12)
        body += data
        body += b"\0" * ((-len(body)) % 4096)
    return out.ljust(4096, b"\0") + body


def make_icns(path: Path, color=(30, 120, 220)) -> Path:
    entries = b""
    for typ, size in ((b"ic07", 128), (b"ic08", 256), (b"icp4", 16)):
        px = bytearray()
        for y in range(size):
            for x in range(size):
                inside = (x - size / 2) ** 2 + (y - size / 2) ** 2 < (size / 2.2) ** 2
                px += bytes((*color, 255)) if inside else b"\0\0\0\0"
        png = png_encode(Image(size, size, bytes(px)))
        entries += typ + struct.pack(">I", len(png) + 8) + png
    path.write_bytes(b"icns" + struct.pack(">I", len(entries) + 8) + entries)
    return path


def make_bundle(root: Path, name: str, *, bundle_id: str = "com.example.app", version: str = "1.2.3",
                executable: Optional[bytes] = None, info: Optional[dict] = None, icon: bool = True) -> Path:
    app = root / f"{name}.app"
    (app / "Contents" / "MacOS").mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "Resources").mkdir(parents=True, exist_ok=True)
    plist = {"CFBundleName": name, "CFBundleIdentifier": bundle_id, "CFBundleShortVersionString": version,
             "CFBundleExecutable": name, "CFBundlePackageType": "APPL",
             "NSHumanReadableCopyright": "Copyright 2026 Example"}
    if icon:
        make_icns(app / "Contents" / "Resources" / "AppIcon.icns")
        plist["CFBundleIconFile"] = "AppIcon"
    plist.update(info or {})
    with open(app / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump(plist, f)
    exe = app / "Contents" / "MacOS" / name
    exe.write_bytes(executable if executable is not None else macho_bytes())
    exe.chmod(0o755)
    return app


def add_framework(app: Path, fw_name: str, version: str, key: str = "CFBundleVersion") -> Path:
    fw = app / "Contents" / "Frameworks" / fw_name
    res = fw / "Versions" / "A" / "Resources"
    res.mkdir(parents=True, exist_ok=True)
    with open(res / "Info.plist", "wb") as f:
        plistlib.dump({key: version, "CFBundleIdentifier": f"test.{fw_name}"}, f)
    stem = fw_name.rsplit(".", 1)[0]
    (fw / "Versions" / "A" / stem).write_bytes(macho_bytes((), filetype=6))
    return fw


def electron_app(root: Path, name: str = "Hello Electron", electron: str = "33.2.0",
                 files: Optional[Dict[str, str]] = None, unpack=lambda rel: False) -> Path:
    app = make_bundle(root, name, bundle_id="com.example.helloelectron")
    add_framework(app, "Electron Framework.framework", electron)
    src = root / "_electron_src"
    files = files or {
        "package.json": '{"name":"hello-electron","productName":"Hello Electron","version":"1.2.3","main":"main.js"}',
        "main.js": "const {app}=require('electron');app.whenReady().then(()=>{console.log('hi');app.quit()});",
    }
    for rel, content in files.items():
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
    asar.create(src, app / "Contents" / "Resources" / "app.asar", unpack=unpack)
    # mac-only resources that must not be copied
    (app / "Contents" / "Resources" / "en.lproj").mkdir()
    (app / "Contents" / "Resources" / "app-update.yml").write_text("provider: github\n")
    return app


def love_app(root: Path, name: str = "Hello Love", love_version: str = "11.5", main_lua: Optional[str] = None) -> Path:
    app = make_bundle(root, name, bundle_id="com.example.hellolove",
                      executable=macho_bytes(("@rpath/love.framework/Versions/A/love",)))
    add_framework(app, "love.framework", love_version, key="CFBundleShortVersionString")
    with zipfile.ZipFile(app / "Contents" / "Resources" / "Hello.love", "w") as zf:
        zf.writestr("main.lua", main_lua or "function love.load() love.event.quit() end\n")
        zf.writestr("conf.lua", f'function love.conf(t) t.version = "{love_version}" end\n')
    return app


def godot_app(root: Path, pck_bytes: bytes, name: str = "Hello Godot", version_string: bytes = b"4.3.stable.official",
              pck_name: Optional[str] = None) -> Path:
    exe = macho_bytes(("/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit",),
                      extra=b"Godot Engine v" + version_string + b".77dcf97d8\0")
    app = make_bundle(root, name, bundle_id="com.example.hellogodot", executable=exe)
    (app / "Contents" / "Resources" / (pck_name or f"{name}.pck")).write_bytes(pck_bytes)
    return app


def fake_pck(major=4, minor=3, patch=0, fmt=2, flags=0) -> bytes:
    hdr = b"GDPC" + struct.pack("<IIII", fmt, major, minor, patch)
    if fmt >= 2:
        hdr += struct.pack("<IQ", flags, 0)
    return hdr + b"\0" * 64 + struct.pack("<I", 0)


def java_jpackage_app(root: Path, jar: Path, main_class: str, name: str = "Hello Java",
                      java_version: str = "17.0.9") -> Path:
    app = make_bundle(root, name, bundle_id="com.example.hellojava",
                      executable=macho_bytes(("@rpath/libjli.dylib",)))
    appdir = app / "Contents" / "app"
    appdir.mkdir(parents=True)
    (appdir / jar.name).write_bytes(jar.read_bytes())
    (appdir / f"{name}.cfg").write_text(
        "[Application]\n"
        f"app.classpath=$APPDIR/{jar.name}\n"
        f"app.mainclass={main_class}\n\n"
        "[JavaOptions]\n"
        "java-options=-Djpackage.app-version=1.2.3\n"
        "java-options=-XstartOnFirstThread\n"
        "java-options=-Dhello.greeting=Hi\n\n"
        "[ArgOptions]\narguments=fromcfg\n")
    home = app / "Contents" / "runtime" / "Contents" / "Home"
    (home / "lib").mkdir(parents=True)
    (home / "release").write_text(f'JAVA_VERSION="{java_version}"\nMODULES="java.base java.desktop"\n')
    (home / "lib" / "libjvm.dylib").write_bytes(macho_bytes((), filetype=6))
    return app


def native_swift_app(root: Path, name: str = "Swifty") -> Path:
    exe = fat_macho({"x86_64": macho_bytes(("/usr/lib/swift/libswiftCore.dylib",
                                             "/System/Library/Frameworks/SwiftUI.framework/Versions/A/SwiftUI",
                                             "/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit")),
                     "arm64": macho_bytes(("/usr/lib/swift/libswiftCore.dylib",), arch="arm64")})
    return make_bundle(root, name, bundle_id="com.example.swifty", executable=exe)


# --------------------------------------------------------------------------- PyInstaller archives

def build_pyz(modules: Dict[str, str], packages=()) -> bytes:
    """PYZ archive with the running interpreter's bytecode."""
    import importlib.util
    import marshal
    import zlib

    body = b""
    toc = []
    header_len = 12
    for name, src in modules.items():
        code = compile(src, f"<{name}>", "exec")
        blob = zlib.compress(marshal.dumps(code))
        toc.append((name, (1 if name in packages else 0, header_len + len(body), len(blob))))
        body += blob
    toc_pos = header_len + len(body)
    return b"PYZ\0" + importlib.util.MAGIC_NUMBER + struct.pack("!I", toc_pos) + body + marshal.dumps(toc)


def build_carchive(scripts: Dict[str, str], pyz: bytes, pyvers: int, prefix: bytes = b"") -> bytes:
    """A PyInstaller CArchive (PKG) appended to `prefix` (the 'bootloader')."""
    import marshal
    import zlib

    entries = []
    data = b""
    for name, src in scripts.items():
        blob = zlib.compress(marshal.dumps(compile(src, name, "exec")))
        entries.append((len(data), len(blob), len(marshal.dumps(compile(src, name, "exec"))), 1, b"s", name))
        data += blob
    entries.append((len(data), len(pyz), len(pyz), 0, b"z", "PYZ-00.pyz"))
    data += pyz
    toc = b""
    for pos, clen, ulen, cflag, kind, name in entries:
        nm = name.encode() + b"\0"
        size = 18 + len(nm)
        size += (-size) % 16
        toc += struct.pack("!IIIIBc", size, pos, clen, ulen, cflag, kind) + nm.ljust(size - 18, b"\0")
    toc_off = len(data)
    pkg_len = len(data) + len(toc) + 88
    cookie = struct.pack("!8sIIII64s", b"MEI\014\013\012\013\016", pkg_len, toc_off, len(toc), pyvers,
                         b"Python")
    return prefix + data + toc + cookie


def pyinstaller_app(root: Path, name: str = "PyDemo", main_src: Optional[str] = None,
                    modules: Optional[Dict[str, str]] = None, natives: Iterable[str] = ()) -> Path:
    import sys

    pyvers = sys.version_info[0] * 100 + sys.version_info[1]
    modules = modules or {"helpermod": "def greet():\n    return 'hello-from-pyz'\n"}
    main_src = main_src or "import helpermod\nprint(helpermod.greet())\n"
    pyz = build_pyz(modules, packages={m for m in modules if "." not in m and any(k.startswith(m + ".") for k in modules)})
    exe = build_carchive({"pyiboot01_bootstrap": "pass\n", "pyi_rth_inspect": "pass\n", "main": main_src}, pyz,
                         pyvers, prefix=macho_bytes(("/usr/lib/libSystem.B.dylib",)))
    app = make_bundle(root, name, bundle_id="com.example.pydemo", executable=exe)
    fw = app / "Contents" / "Frameworks"
    fw.mkdir(exist_ok=True)
    (fw / "base_library.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    for so in natives:
        p = fw / so
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(macho_bytes((), filetype=8))
    return app


# --------------------------------------------------------------------------- disk images

def udif_wrap(raw: bytes, dest: Path, compress: bool = True, method: str = "zlib") -> Path:
    """Wrap a raw HFS volume into a UDIF .dmg (zlib-compressed like UDZO, or raw)."""
    import zlib

    assert len(raw) % 512 == 0
    sectors = len(raw) // 512
    chunk_sectors = 2048
    chunks = b""
    data = b""
    n = 0
    for start in range(0, sectors, chunk_sectors):
        count = min(chunk_sectors, sectors - start)
        piece = raw[start * 512:(start + count) * 512]
        if not compress:
            blob, kind = piece, 0x00000001
        elif method == "lzma":
            import lzma

            blob, kind = lzma.compress(piece), 0x80000008
        elif piece.count(0) == len(piece):
            blob, kind = b"", 0x00000002
        else:
            blob, kind = zlib.compress(piece), 0x80000005
        chunks += struct.pack(">IIQQQQ", kind, 0, start, count, len(data), len(blob))
        data += blob
        n += 1
    chunks += struct.pack(">IIQQQQ", 0xFFFFFFFF, 0, sectors, 0, len(data), 0)
    n += 1
    mish = struct.pack(">IIQQQII", 0x6D697368, 1, 0, sectors, 0, 0, 0) + b"\0" * 24 + \
        struct.pack(">II", 2, 0) + b"\0" * 128 + struct.pack(">I", n) + chunks
    xml = plistlib.dumps({"resource-fork": {"blkx": [{"Attributes": "0x0050", "CFName": "disk image (Apple_HFS : 0)",
                                                      "Data": mish, "ID": "0",
                                                      "Name": "disk image (Apple_HFS : 0)"}]}})
    koly = struct.pack(">4sIIIQQQQQII", b"koly", 4, 512, 1, 0, 0, len(data), 0, 0, 1, 1) + b"\0" * 16
    koly += struct.pack(">II", 0, 0) + b"\0" * 128
    koly += struct.pack(">QQ", len(data), len(xml)) + b"\0" * 120
    koly += struct.pack(">II", 0, 0) + b"\0" * 128
    koly += struct.pack(">IQ", 1, sectors) + b"\0" * 12
    assert len(koly) == 512
    dest.write_bytes(data + xml + koly)
    return dest


def make_dmg(src_app: Path, dest: Path) -> Path:
    """Build a real UDIF .dmg holding src_app on an ISO 9660/Rock Ridge volume (needs genisoimage).

    Shipping DMGs use HFS+ or APFS, which cannot be created without mounting; the UDIF container
    and the 7-Zip extraction path exercised here are the same.
    """
    import subprocess
    import tempfile

    tmp = Path(tempfile.mkdtemp())
    iso = tmp / "vol.iso"
    subprocess.run(["genisoimage", "-quiet", "-R", "-J", "-V", "Installer", "-o", str(iso), str(src_app.parent)],
                   check=True)
    raw = iso.read_bytes()
    raw += b"\0" * ((-len(raw)) % 512)
    udif_wrap(raw, dest)
    import shutil as _sh

    _sh.rmtree(tmp, ignore_errors=True)
    return dest

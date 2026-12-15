"""Unit tests for the low-level format readers/writers (no network)."""

import gzip
import struct
import tarfile
import zipfile
import zlib

import pytest

import fixtures as fx
from mactowin import asar, icons, pe
from mactowin.inputs import InputWorkspace, _cpio_extract
from mactowin.launcher_build import LAUNCHER_DIR, launch_config, make_launcher
from mactowin.macho import is_macho, is_macho_magic, parse_macho, scan_strings
from mactowin.pyinstaller import PYZ, CArchive


# --------------------------------------------------------------------------- Mach-O

def test_thin_macho(tmp_path):
    p = tmp_path / "bin"
    p.write_bytes(fx.macho_bytes(("/usr/lib/libSystem.B.dylib", "@rpath/Foo.framework/Foo"), min_os=(12, 3, 0)))
    info = parse_macho(p)
    assert info.archs == ["x86_64"]
    assert info.filetype == "executable"
    assert info.dylibs == ["/usr/lib/libSystem.B.dylib", "@rpath/Foo.framework/Foo"]
    assert info.min_os == "12.3"


def test_fat_macho(tmp_path):
    p = tmp_path / "fat"
    p.write_bytes(fx.fat_macho({"x86_64": fx.macho_bytes(("/a",)), "arm64": fx.macho_bytes(("/b",), arch="arm64")}))
    info = parse_macho(p)
    assert sorted(info.archs) == ["arm64", "x86_64"]
    assert info.dylibs == ["/a", "/b"]


def test_java_class_is_not_macho(tmp_path):
    cls = b"\xca\xfe\xba\xbe\x00\x00\x00\x3d" + b"\0" * 32  # class file, Java 17
    assert not is_macho_magic(cls)
    p = tmp_path / "A.class"
    p.write_bytes(cls)
    assert not is_macho(p)
    assert parse_macho(p) is None


def test_scan_strings_across_chunks(tmp_path):
    p = tmp_path / "big"
    p.write_bytes(b"x" * 100 + b"Electron/33.2.0 " + b"y" * 100)
    found = scan_strings(p, [rb"Electron/(\d+\.\d+\.\d+)"], chunk_size=64)
    assert next(iter(found.values())).group(1) == b"33.2.0"


# --------------------------------------------------------------------------- icons

def test_png_roundtrip():
    img = icons.Image(3, 2, bytes(range(24)))
    back = icons.png_decode(icons.png_encode(img))
    assert (back.w, back.h, back.rgba) == (3, 2, img.rgba)


def test_icns_to_ico(tmp_path):
    icns = fx.make_icns(tmp_path / "a.icns")
    images = icons.read_icns(icns)
    assert {128, 256, 16} <= set(images)
    entries = icons.icns_to_ico(icns, tmp_path / "a.ico")
    assert [s for s, _ in entries] == list(icons.ICO_SIZES)
    data = (tmp_path / "a.ico").read_bytes()
    assert struct.unpack("<HHH", data[:6]) == (0, 1, len(icons.ICO_SIZES))
    assert icons.read_ico(tmp_path / "a.ico")[-1][1][:8] == icons.PNG_SIG  # 256px stored as PNG
    # resized pixels keep the circle colour in the middle and transparency in the corner
    small = icons.resize(images[256], 16)
    mid = (8 * 16 + 8) * 4
    assert small.rgba[mid:mid + 4] == bytes((30, 120, 220, 255))
    assert small.rgba[3] == 0


def test_legacy_rle_icns(tmp_path):
    size = 16
    # RLE: one run of 256 repeated bytes per channel = two runs of 128 (0xFD -> 128 repeats)
    plane = bytes([0xFF + 0 - 2, 200]) * 2  # 0xFD = 125 + 128
    rle = plane * 3
    mask = b"\xff" * size * size
    entries = b"is32" + struct.pack(">I", len(rle) + 8) + rle + b"s8mk" + struct.pack(">I", len(mask) + 8) + mask
    path = tmp_path / "old.icns"
    path.write_bytes(b"icns" + struct.pack(">I", len(entries) + 8) + entries)
    img = icons.read_icns(path)[16]
    assert img.rgba[:4] == bytes((200, 200, 200, 255))


# --------------------------------------------------------------------------- PE resources

@pytest.fixture
def stub():
    p = LAUNCHER_DIR / "launcher-gui.exe"
    if not p.exists():
        pytest.skip("launcher stub not built")
    return p


def _pe_checksum(data: bytes, cks_off: int) -> int:
    d = bytearray(data)
    struct.pack_into("<I", d, cks_off, 0)
    if len(d) % 2:
        d += b"\0"
    total = 0
    for (w,) in struct.iter_unpack("<H", bytes(d)):
        total += w
        total = (total & 0xFFFF) + (total >> 16)
    total = (total & 0xFFFF) + (total >> 16)
    return (total + len(data)) & 0xFFFFFFFF


def test_pe_resource_edit_roundtrip(tmp_path, stub):
    out = tmp_path / "x.exe"
    entries = icons.build_ico_images({64: icons.Image(64, 64, b"\x10\x20\x30\xff" * 4096)}, sizes=(16, 32, 256))
    pe.edit_executable(stub, icon_entries=entries,
                       version=dict(product_name="Ünïcode App", file_description="Desc", version="2.5.1",
                                    copyright="(c) 2026", original_filename="x.exe"),
                       rcdata={"MACTOWIN": b"exe=a.exe\n"}, out=out)
    f = pe.PEFile(out.read_bytes())
    tree = f.read_resources()
    assert tree[pe.RT_RCDATA]["MACTOWIN"][pe.LANG_EN_US].data == b"exe=a.exe\n"
    group = next(iter(tree[pe.RT_GROUP_ICON].values()))
    ids = pe._group_ids(next(iter(group.values())).data)
    assert len(ids) == 3 and all(i in tree[pe.RT_ICON] for i in ids)
    strings = pe.read_version_strings(tree)
    assert strings["ProductName"] == "Ünïcode App"
    assert strings["FileVersion"] == "2.5.1"
    assert pe.RT_MANIFEST in tree  # untouched resources survive
    data = out.read_bytes()
    assert struct.unpack_from("<I", data, f.opt_off + 64)[0] == _pe_checksum(data, f.opt_off + 64)
    assert f.data_dir(4) == (0, 0)


def test_pe_edit_twice_in_place(tmp_path, stub):
    a, b = tmp_path / "a.exe", tmp_path / "b.exe"
    pe.edit_executable(stub, rcdata={"MACTOWIN": b"1"}, out=a)
    n1 = pe.PEFile(a.read_bytes()).nsections
    pe.edit_executable(a, rcdata={"MACTOWIN": b"22"}, out=b)
    f = pe.PEFile(b.read_bytes())
    assert f.nsections == n1  # second edit reused the (now last) resource section
    assert f.read_resources()[pe.RT_RCDATA]["MACTOWIN"][pe.LANG_EN_US].data == b"22"


def test_pe_preserves_overlay(tmp_path, stub):
    src = tmp_path / "s.exe"
    src.write_bytes(stub.read_bytes() + b"OVERLAY-DATA")
    out = tmp_path / "o.exe"
    pe.edit_executable(src, rcdata={"X": b"y"}, out=out)
    assert out.read_bytes().endswith(b"OVERLAY-DATA")


def test_pe_with_pefile_if_available(tmp_path, stub):
    pefile = pytest.importorskip("pefile")
    out = tmp_path / "x.exe"
    pe.edit_executable(stub, version=dict(product_name="Check", file_description="Check", version="1.2.3.4"),
                       rcdata={"MACTOWIN": b"cfg"}, out=out)
    p = pefile.PE(str(out))
    assert p.verify_checksum()
    p.parse_data_directories()
    info = {k.decode(): v.decode() for fi in p.FileInfo[0] if hasattr(fi, "StringTable")
            for st in fi.StringTable for k, v in st.entries.items()}
    assert info["ProductName"] == "Check"
    assert p.VS_FIXEDFILEINFO[0].FileVersionMS == (1 << 16) | 2


def test_make_launcher(tmp_path, stub):
    cfg = launch_config("runtime\\bin\\javaw.exe", ["-cp", "{app}\\app\\a.jar", "Main"], cwd="{app}\\app")
    assert cfg.splitlines() == ["exe=runtime\\bin\\javaw.exe", "arg=-cp", "arg={app}\\app\\a.jar", "arg=Main",
                                "cwd={app}\\app", "wait=1"]
    exe = make_launcher(tmp_path / "L.exe", cfg)
    tree = pe.PEFile(exe.read_bytes()).read_resources()
    assert tree[pe.RT_RCDATA]["MACTOWIN"][pe.LANG_EN_US].data.decode() == cfg


# --------------------------------------------------------------------------- asar

def test_asar_roundtrip_and_unpacked(tmp_path):
    src = tmp_path / "src"
    (src / "lib").mkdir(parents=True)
    (src / "package.json").write_text('{"name":"x"}')
    (src / "lib" / "a.js").write_text("module.exports=1")
    (src / "lib" / "native.node").write_bytes(b"\xcf\xfa\xed\xfe" + b"\0" * 60)
    arc = asar.create(src, tmp_path / "app.asar", unpack=lambda r: r.endswith(".node"))
    a = asar.Asar(arc)
    assert set(a.files()) == {"package.json", "lib/a.js", "lib/native.node"}
    assert a.read("lib/a.js") == b"module.exports=1"
    assert a.get_entry("lib/native.node")["unpacked"] is True
    newfile = tmp_path / "w.node"
    newfile.write_bytes(b"MZwindows")
    a.add_unpacked_file("lib/prebuilds/win32-x64/w.node", newfile)
    a.save()
    b = asar.Asar(arc)
    assert b.read("lib/prebuilds/win32-x64/w.node") == b"MZwindows"
    assert b.read("package.json") == b'{"name":"x"}'
    out = tmp_path / "ex"
    b.extract_all(out)
    assert (out / "lib" / "a.js").read_text() == "module.exports=1"


# --------------------------------------------------------------------------- PyInstaller

def test_carchive_and_pyz(tmp_path):
    pyz = fx.build_pyz({"pkg": "", "pkg.mod": "X = 1\n"}, packages={"pkg"})
    exe = tmp_path / "exe"
    exe.write_bytes(fx.build_carchive({"main": "print(1)\n"}, pyz, 313, prefix=b"\x7fELF" + b"\0" * 100))
    ca = CArchive(exe)
    assert ca.python_version == "3.13"
    assert [e.name for e in ca.scripts()] == ["main"]
    z = PYZ(ca.read(ca.pyz()))
    assert z.is_package("pkg") and not z.is_package("pkg.mod")
    import marshal

    ns = {}
    exec(marshal.loads(z.code_bytes("pkg.mod")), ns)
    assert ns["X"] == 1


# --------------------------------------------------------------------------- inputs

def test_input_zip_with_symlink(tmp_path):
    app = fx.make_bundle(tmp_path / "src", "Zipped")
    z = tmp_path / "Zipped.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for p in sorted(app.parent.rglob("*")):
            zf.write(p, p.relative_to(app.parent).as_posix())
        info = zipfile.ZipInfo("Zipped.app/Contents/Resources/link")
        info.external_attr = (0o120777 << 16)
        zf.writestr(info, "AppIcon.icns")
    with InputWorkspace(z) as apps:
        assert [a.name for a in apps] == ["Zipped.app"]
        assert (apps[0] / "Contents" / "Info.plist").exists()


def test_input_rejects_traversal(tmp_path):
    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../evil.txt", "x")
    from mactowin.util import MacToWinError

    with pytest.raises(MacToWinError):
        with InputWorkspace(z):
            pass


def test_input_tar_gz(tmp_path):
    app = fx.make_bundle(tmp_path / "src", "Tarred")
    t = tmp_path / "t.tar.gz"
    with tarfile.open(t, "w:gz") as tf:
        tf.add(app, arcname="Tarred.app")
    with InputWorkspace(t) as apps:
        assert apps[0].name == "Tarred.app"


def _cpio_odc(files):
    out = b""
    for i, (name, data, mode) in enumerate(files + [("TRAILER!!!", b"", 0)]):
        nm = name.encode() + b"\0"
        out += b"070707" + b"%06o" % 0 + b"%06o" % i + b"%06o" % mode + b"%06o" % 0 + b"%06o" % 0 + \
            b"%06o" % 1 + b"%06o" % 0 + b"%011o" % 0 + b"%06o" % len(nm) + b"%011o" % len(data) + nm + data
    return out


def _xar(files):
    heap = b""
    toc_files = ""
    for i, (name, data) in enumerate(files, 1):
        comp = zlib.compress(data)
        toc_files += (f'<file id="{i}"><name>{name}</name><type>file</type><data><offset>{len(heap)}</offset>'
                      f'<length>{len(comp)}</length><size>{len(data)}</size>'
                      f'<encoding style="application/x-gzip"/></data></file>')
        heap += comp
    toc = f'<?xml version="1.0"?><xar><toc>{toc_files}</toc></xar>'.encode()
    ctoc = zlib.compress(toc)
    return b"xar!" + struct.pack(">HHQQI", 28, 1, len(ctoc), len(toc), 0) + ctoc + heap


def test_input_pkg(tmp_path):
    cpio = _cpio_odc([("./Applications", b"", 0o040755), ("./Applications/Pkg.app", b"", 0o040755),
                      ("./Applications/Pkg.app/Contents", b"", 0o040755),
                      ("./Applications/Pkg.app/Contents/Info.plist",
                       b'<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleName</key>'
                       b'<string>Pkg</string></dict></plist>', 0o100644)])
    pkg = tmp_path / "x.pkg"
    pkg.write_bytes(_xar([("Payload", gzip.compress(cpio)), ("Distribution", b"<x/>")]))
    with InputWorkspace(pkg) as apps:
        assert apps[0].name == "Pkg.app"
        assert b"Pkg" in (apps[0] / "Contents" / "Info.plist").read_bytes()


def test_cpio_newc(tmp_path):
    def entry(name, data, mode):
        nm = name.encode() + b"\0"
        h = b"070701" + b"".join(b"%08x" % v for v in (0, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(nm), 0))
        blob = h + nm
        blob += b"\0" * ((-len(blob)) % 4) + data
        return blob + b"\0" * ((-len(blob)) % 4)

    data = entry("a/b.txt", b"hello", 0o100644) + entry("TRAILER!!!", b"", 0)
    _cpio_extract(data, tmp_path)
    assert (tmp_path / "a" / "b.txt").read_bytes() == b"hello"


@pytest.mark.skipif(not __import__("shutil").which("genisoimage") or not __import__("mactowin.inputs").inputs.find_7zip(),
                    reason="needs genisoimage and 7-Zip")
def test_input_dmg(tmp_path):
    app = fx.love_app(tmp_path / "src", name="DmgGame")
    dmg = fx.make_dmg(app, tmp_path / "DmgGame.dmg")
    assert dmg.read_bytes()[-512:-508] == b"koly"
    from mactowin.core import analyze_path

    [an] = analyze_path(dmg)
    assert an.best.framework == "love"
    assert an.to_dict()["app"]["executable"] == "DmgGame"


@pytest.mark.parametrize("method", ["zlib", "lzma"])
def test_udif_decoder(tmp_path, method):
    from mactowin.udif import is_udif, udif_to_raw

    raw = (b"APFS-or-HFS-volume" * 1000).ljust(2048 * 512 * 2 + 1024, b"\0")  # spans several chunks + zero tail
    dmg = fx.udif_wrap(raw, tmp_path / "x.dmg", method=method)
    assert is_udif(dmg)
    out = udif_to_raw(dmg, tmp_path / "x.img")
    assert out.read_bytes() == raw


def test_adc_decompress():
    from mactowin.udif import adc_decompress

    # literal "abc" then a 2-byte copy (length 3, offset 2 -> distance 3) -> "abcabc"
    assert adc_decompress(bytes([0x82]) + b"abc" + bytes([0x00, 0x02]), 6) == b"abcabc"

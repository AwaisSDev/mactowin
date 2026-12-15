"""End-to-end: build a macOS-style app, convert it, then run the Windows result.

These download real runtimes (Electron, NW.js, Godot templates, LÖVE, JREs, Python, Ren'Py)
and execute the converted programs natively on Windows or under Wine on Linux.
Enable with `pytest --e2e` (or MACTOWIN_E2E=1).
"""

import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

import fixtures as fx
from conftest import run_windows
from mactowin.bundle import MacBundle
from mactowin.core import convert_bundle
from mactowin.download import download

pytestmark = pytest.mark.network
DATA = Path(__file__).parent / "data"
SANDBOX = ["--no-sandbox"] if os.name != "nt" else []  # Chromium's sandbox does not work under Wine


def convert(app: Path, out: Path, **kw):
    res = convert_bundle(MacBundle.open(app), out, make_zip=False, **kw)
    assert res.main_exe.exists()
    return res


def read_result(res, name: str) -> str:
    for cand in (res.app_dir / name, res.app_dir / "app" / name):
        if cand.exists():
            return cand.read_text("utf-8")
    pytest.fail(f"{name} was not written by the converted app")


ELECTRON_MAIN = """const {app}=require("electron");const fs=require("fs");const path=require("path");
app.disableHardwareAcceleration();
app.whenReady().then(()=>{let extra="";try{extra=require("./extra.js")()}catch(e){extra="ERR "+e.message}
fs.writeFileSync(path.join(path.dirname(process.execPath),"result.txt"),
"platform="+process.platform+" electron="+process.versions.electron+" name="+app.getName()+" extra="+extra);app.quit();});"""


def test_electron(tmp_path):
    app = fx.electron_app(tmp_path, files={
        "package.json": '{"name":"hello","productName":"Hello Electron","version":"1.0.0","main":"main.js"}',
        "main.js": ELECTRON_MAIN,
        "extra.js": "module.exports=()=>'none'"})
    res = convert(app, tmp_path / "out")
    run_windows(res.main_exe, SANDBOX, gui=True)
    assert read_result(res, "result.txt") == "platform=win32 electron=33.2.0 name=Hello Electron extra=none"


def _npm_tree(name, version, dest_prefix):
    tgz = download(f"https://registry.npmjs.org/{name}/-/{name}-{version}.tgz", subdir="test-npm")
    files = {}
    with tarfile.open(tgz) as tf:
        for m in tf.getmembers():
            if m.isfile() and m.name.startswith("package/") and "/deps/" not in m.name and "/src/" not in m.name:
                files[f"{dest_prefix}/{m.name[8:]}"] = tf.extractfile(m).read()
    return files


def test_electron_native_addon_swap(tmp_path):
    """Real Mach-O better-sqlite3 addon must be replaced by the Windows build automatically."""
    files = {"package.json": '{"name":"sq","productName":"SQLite Demo","version":"1.0.0","main":"main.js"}',
             "main.js": ELECTRON_MAIN,
             "extra.js": "module.exports=()=>{const D=require('better-sqlite3');const db=new D(':memory:');"
                         "return db.prepare('select 40+2 v').get().v}"}
    files.update(_npm_tree("better-sqlite3", "11.7.0", "node_modules/better-sqlite3"))
    files.update(_npm_tree("bindings", "1.5.0", "node_modules/bindings"))
    files.update(_npm_tree("file-uri-to-path", "1.0.0", "node_modules/file-uri-to-path"))
    mac = download("https://github.com/WiseLibs/better-sqlite3/releases/download/v11.7.0/"
                   "better-sqlite3-v11.7.0-electron-v130-darwin-x64.tar.gz", subdir="test-npm")
    with tarfile.open(mac) as tf:
        node = tf.extractfile("build/Release/better_sqlite3.node").read()
    assert node[:4] == b"\xcf\xfa\xed\xfe"  # genuinely a macOS binary
    files["node_modules/better-sqlite3/build/Release/better_sqlite3.node"] = node
    app = fx.electron_app(tmp_path, name="SQLite Demo", files=files, unpack=lambda r: r.endswith(".node"))
    res = convert(app, tmp_path / "out")
    assert any("better-sqlite3" in n for n in res.notes)
    swapped = res.app_dir / "resources/app.asar.unpacked/node_modules/better-sqlite3/build/Release/better_sqlite3.node"
    assert swapped.read_bytes()[:2] == b"MZ"
    run_windows(res.main_exe, SANDBOX, gui=True)
    assert read_result(res, "result.txt").endswith("extra=42")


def test_nwjs(tmp_path):
    app = fx.make_bundle(tmp_path, "Hello NW", bundle_id="com.example.hellonw")
    fw = app / "Contents/Frameworks/nwjs Framework.framework/Versions/131.0.6778.70/Resources"
    fw.mkdir(parents=True)
    nw = app / "Contents/Resources/app.nw"
    nw.mkdir()
    (nw / "package.json").write_text('{"name":"hello-nw","main":"main.js"}')
    (nw / "main.js").write_text('require("fs").writeFileSync(require("path").join(require("path").dirname('
                                'process.execPath),"result.txt"),"nw="+process.versions.nw+" "+process.platform);'
                                "nw.App.quit();")
    res = convert(app, tmp_path / "out")
    run_windows(res.main_exe, SANDBOX + ["--disable-gpu"], gui=True)
    assert read_result(res, "result.txt") == "nw=0.94.0 win32"


def test_love(tmp_path):
    app = fx.love_app(tmp_path, main_lua=(
        'local f = io.open(love.filesystem.getSourceBaseDirectory() .. "/result.txt", "w")\n'
        'local a, b, c = love.getVersion()\n'
        'f:write(a .. "." .. b .. " " .. love.system.getOS() .. " fused=" .. tostring(love.filesystem.isFused()))\n'
        "f:close()\nlove.event.quit()\n"))
    love = app / "Contents/Resources/Hello.love"
    with zipfile.ZipFile(love) as zf:
        files = {n: zf.read(n) for n in zf.namelist()}
    files["conf.lua"] = b'function love.conf(t) t.version="11.5" t.window=false t.modules.audio=false end\n'
    with zipfile.ZipFile(love, "w") as zf:
        for n, d in files.items():
            zf.writestr(n, d)
    res = convert(app, tmp_path / "out")
    run_windows(res.main_exe, gui=True)
    assert read_result(res, "result.txt") == "11.5 Windows fused=true"


def test_godot(tmp_path):
    app = fx.godot_app(tmp_path, (DATA / "hello_godot43.pck").read_bytes())
    res = convert(app, tmp_path / "out")
    assert (res.app_dir / "Hello Godot.pck").exists()
    run_windows(res.main_exe, ["--headless"])
    assert read_result(res, "godot-ok.txt") == "godot=4.3-stable (official) os=Windows"


@pytest.mark.skipif(not shutil.which("javac") or not shutil.which("jar"), reason="needs a JDK to build the test jar")
def test_java(tmp_path):
    src = tmp_path / "src" / "demo"
    src.mkdir(parents=True)
    (src / "Hello.java").write_text(
        "package demo;\npublic class Hello { public static void main(String[] a) throws Exception {\n"
        "java.nio.file.Files.write(java.nio.file.Paths.get(System.getProperty(\"user.dir\"), \"result.txt\"),\n"
        "(System.getProperty(\"os.name\").startsWith(\"Windows\") + \" \" + System.getProperty(\"hello.greeting\")"
        " + \" \" + String.join(\",\", a)).getBytes()); } }\n")
    classes = tmp_path / "classes"
    subprocess.run(["javac", "--release", "17", "-d", str(classes), str(src / "Hello.java")], check=True)
    subprocess.run(["jar", "cf", str(tmp_path / "hello.jar"), "-C", str(classes), "demo"], check=True)
    app = fx.java_jpackage_app(tmp_path, tmp_path / "hello.jar", "demo.Hello")
    res = convert(app, tmp_path / "out", console=True)
    run_windows(res.main_exe, ["cli"])
    assert read_result(res, "result.txt") == "true Hi fromcfg,cli"


PY_MAIN = """import os, sys, platform, helpermod
try:
    import msgpack
    mp = "%s/%s" % (msgpack.version, msgpack.Packer.__module__)
except Exception as e:
    mp = "ERR %r" % e
with open(os.path.join(os.environ["MACTOWIN_APP_DIR"], "result.txt"), "w") as f:
    f.write("%s %s %s %s" % (platform.system(), helpermod.greet(), mp, getattr(sys, "frozen", False)))
"""


def test_python_pyinstaller(tmp_path):
    app = fx.pyinstaller_app(tmp_path, main_src=PY_MAIN, modules={
        "helpermod": "def greet():\n    return 'hi'\n",
        "msgpack": "__version__ = '1.1.0'\nversion = (1, 1, 0)\n"},
        natives=["msgpack/_cmsgpack.cpython-3xx-darwin.so"])
    res = convert(app, tmp_path / "out", console=True)
    run_windows(res.main_exe)
    assert read_result(res, "result.txt") == "Windows hi (1, 1, 0)/msgpack._cmsgpack True"


def test_python_py2app(tmp_path):
    import importlib.util
    import marshal

    minor = f"{sys.version_info[0]}.{sys.version_info[1]}"
    app = fx.make_bundle(tmp_path, "Py2Demo", bundle_id="com.example.py2demo")
    res_dir = app / "Contents" / "Resources"
    (res_dir / "__boot__.py").write_text("DEFAULT_SCRIPT='main.py'\nSCRIPT_MAP={}\n")
    (res_dir / "main.py").write_text(
        "import os, platform, applib\n"
        "open(os.path.join(os.environ['RESOURCEPATH'], 'result.txt'), 'w').write(platform.system() + ' ' + "
        "applib.VALUE + ' ' + open(os.path.join(os.environ['RESOURCEPATH'], 'data.txt')).read())\n")
    (res_dir / "data.txt").write_text("data")
    lib = res_dir / "lib"
    (lib / f"python{minor}").mkdir(parents=True)
    with zipfile.ZipFile(lib / f"python{minor.replace('.', '')}.zip", "w") as zf:
        code = compile("VALUE = 'zipped'\n", "applib/__init__.py", "exec")
        zf.writestr("applib/__init__.pyc", importlib.util.MAGIC_NUMBER + b"\0" * 12 + marshal.dumps(code))
    res = convert(app, tmp_path / "out", console=True)
    run_windows(res.main_exe)
    assert read_result(res, "result.txt") == "Windows zipped data"


def test_renpy(tmp_path):
    sdk_zip = download("https://www.renpy.org/dl/8.3.4/renpy-8.3.4-sdk.zip", subdir="test-renpy")
    sdk_dir = tmp_path / "sdk"
    with zipfile.ZipFile(sdk_zip) as zf:
        names = [n for n in zf.namelist() if n.split("/", 2)[1] in ("renpy", "the_question", "renpy.py")
                 or "/lib/python3.9/" in n or "/lib/py3-mac-universal/" in n]
        zf.extractall(sdk_dir, names)
    sdk = sdk_dir / "renpy-8.3.4-sdk"
    app = fx.make_bundle(tmp_path, "TheQuestion", bundle_id="com.example.thequestion")
    auto = app / "Contents/Resources/autorun"
    auto.mkdir()
    shutil.copytree(sdk / "renpy", auto / "renpy")
    shutil.copytree(sdk / "the_question" / "game", auto / "game")
    shutil.copytree(sdk / "lib", auto / "lib")
    shutil.copy(sdk / "renpy.py", auto / "TheQuestion.py")
    res = convert(app, tmp_path / "out")
    for rpyc in (res.app_dir / "game").glob("*.rpyc"):
        rpyc.unlink()
    run_windows(res.main_exe, [".", "compile"], gui=True, timeout=400)
    assert (res.app_dir / "game" / "script.rpyc").exists()
    assert "Windows" in (res.app_dir / "log.txt").read_text("utf-8", "replace")

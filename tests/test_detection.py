"""Framework detection and analysis on synthetic bundles (no network)."""

import json
import zipfile
from pathlib import Path

import pytest

import fixtures as fx
from maclayer.bundle import MacBundle
from maclayer.cli import main
from maclayer.converters import FULL, NONE
from maclayer.converters.godot import list_pck_files
from maclayer.core import analyze_bundle, convert_bundle
from maclayer.npm import _win_platform_names, find_package_root
from maclayer.util import MacLayerError, windows_safe_name

DATA = Path(__file__).parent / "data"


def best(app):
    return analyze_bundle(MacBundle.open(app)).best


def test_bundle_metadata(tmp_path):
    app = fx.make_bundle(tmp_path, "My App", info={"CFBundleDisplayName": "My: App?"})
    b = MacBundle.open(app)
    assert b.name == "My: App?"
    assert b.safe_name == "My App"
    assert b.version == "1.2.3"
    assert b.icon_file.name == "AppIcon.icns"
    assert b.executable.name == "My App"


def test_windows_safe_name():
    assert windows_safe_name("CON") == "CON_"
    assert windows_safe_name('a<b>c:"d') == "abcd"
    assert windows_safe_name("...") == "App"


def test_electron(tmp_path):
    d = best(fx.electron_app(tmp_path))
    assert (d.framework, d.version, d.support) == ("electron", "33.2.0", FULL)


def test_electron_native_addon_count(tmp_path):
    files = {"package.json": "{}", "node_modules/x/build/Release/x.node": b"\xcf\xfa\xed\xfe" + b"\0" * 60}
    d = best(fx.electron_app(tmp_path, files=files, unpack=lambda r: r.endswith(".node")))
    assert d.data["native_count"] == 1


def test_love(tmp_path):
    d = best(fx.love_app(tmp_path))
    assert (d.framework, d.version, d.support) == ("love", "11.5", FULL)


def test_godot_real_pack(tmp_path):
    d = best(fx.godot_app(tmp_path, (DATA / "hello_godot43.pck").read_bytes()))
    assert (d.framework, d.version, d.support) == ("godot", "4.3", FULL)
    assert d.data["status"] == "stable"
    assert "res://project.binary" in list_pck_files(DATA / "hello_godot43.pck")


def test_godot_patch_and_status(tmp_path):
    d = best(fx.godot_app(tmp_path, fx.fake_pck(4, 2, 2), version_string=b"4.2.2.rc3.official"))
    assert d.version == "4.2.2" and d.data["status"] == "rc3"


def test_godot_encrypted_is_not_convertible(tmp_path):
    d = best(fx.godot_app(tmp_path, fx.fake_pck(flags=1)))
    assert d.framework == "godot" and d.support == NONE
    with pytest.raises(MacLayerError, match="encrypted"):
        convert_bundle(MacBundle.open(tmp_path / "Hello Godot.app"), tmp_path / "out")


def test_godot_dotnet_not_convertible(tmp_path):
    app = fx.godot_app(tmp_path, fx.fake_pck())
    (app / "Contents" / "Resources" / "data_Hello_macos_arm64").mkdir()
    assert best(app).support == NONE


def test_java_jpackage(tmp_path):
    jar = tmp_path / "a.jar"
    with zipfile.ZipFile(jar, "w") as zf:
        zf.writestr("demo/Main.class", b"\xca\xfe\xba\xbe\x00\x00\x00\x37" + b"\0" * 20)  # Java 11 class
    d = best(fx.java_jpackage_app(tmp_path, jar, "demo.Main", java_version="17.0.9"))
    assert d.framework == "java" and d.support == FULL
    assert d.data["kind"] == "jpackage" and d.data["feature"] == 17
    assert d.data["main_class"] == "demo.Main"
    assert "-XstartOnFirstThread" in d.data["jvm_options"]


def test_java_appbundler_and_class_version(tmp_path):
    app = fx.make_bundle(tmp_path, "Bundler", info={"JVMMainClassName": "x.Main", "JVMOptions": ["-Xmx1g"]})
    (app / "Contents" / "Java").mkdir()
    with zipfile.ZipFile(app / "Contents" / "Java" / "app.jar", "w") as zf:
        zf.writestr("x/Main.class", b"\xca\xfe\xba\xbe\x00\x00\x00\x41" + b"\0" * 20)  # Java 21 class
    d = best(app)
    assert d.data["kind"] == "appbundler"
    assert d.data["feature"] == 21
    assert d.data["jvm_options"] == ["-Xmx1g"]


def test_java_apple_stub(tmp_path):
    app = fx.make_bundle(tmp_path, "Legacy", info={"Java": {"MainClass": "a.B", "ClassPath": "$JAVAROOT/l.jar",
                                                            "Properties": {"apple.laf.useScreenMenuBar": "true"}}})
    jroot = app / "Contents" / "Resources" / "Java"
    jroot.mkdir()
    with zipfile.ZipFile(jroot / "l.jar", "w") as zf:
        zf.writestr("a/B.class", b"\xca\xfe\xba\xbe\x00\x00\x00\x34" + b"\0" * 20)
    d = best(app)
    assert d.data["kind"] == "apple-stub" and d.data["feature"] >= 8
    assert "-Dapple.laf.useScreenMenuBar=true" in d.data["jvm_options"]


def test_java_packr_and_native_jars(tmp_path):
    app = fx.make_bundle(tmp_path, "Gdx")
    res = app / "Contents" / "Resources"
    (res / "config.json").write_text(json.dumps({"classPath": ["game.jar", "lwjgl-glfw-3.3.3-natives-macos.jar"],
                                                 "mainClass": "g.Main", "vmArgs": ["-Xmx1G"]}))
    for name in ("game.jar", "lwjgl-glfw-3.3.3-natives-macos.jar"):
        with zipfile.ZipFile(res / name, "w") as zf:
            zf.writestr("g/Main.class", b"\xca\xfe\xba\xbe\x00\x00\x00\x34" + b"\0" * 20)
    d = best(app)
    assert d.data["kind"] == "packr"
    assert any("swapped" in n for n in d.notes)


def test_python_pyinstaller(tmp_path):
    app = fx.pyinstaller_app(tmp_path, natives=["msgpack/_cmsgpack.cpython-313-darwin.so",
                                                "lib-dynload/_ssl.cpython-313-darwin.so"])
    d = best(app)
    assert d.framework == "python" and d.support == FULL
    assert d.data["kind"] == "pyinstaller" and d.data["main"] == "main"
    assert d.data["native_third_party"] == ["msgpack"]  # _ssl is stdlib


def test_python_pyobjc_not_convertible(tmp_path):
    app = fx.pyinstaller_app(tmp_path, modules={"AppKit": "", "helpermod": ""})
    d = best(app)
    assert d.support == NONE and any("macOS-only" in n for n in d.notes)


def test_native_swift(tmp_path):
    d = best(fx.native_swift_app(tmp_path))
    assert d.framework == "native" and d.support == NONE
    assert "Swift" in d.title
    with pytest.raises(MacLayerError, match="cannot be converted"):
        convert_bundle(MacBundle.open(tmp_path / "Swifty.app"), tmp_path / "out")


@pytest.mark.parametrize("fw, expected", [("FlutterMacOS.framework", "flutter"), ("QtCore.framework", "qt")])
def test_compiled_frameworks(tmp_path, fw, expected):
    app = fx.make_bundle(tmp_path, "X")
    (app / "Contents" / "Frameworks" / fw).mkdir(parents=True)
    d = best(app)
    assert d.framework == expected and d.support == NONE


def test_unity_il2cpp(tmp_path):
    app = fx.make_bundle(tmp_path, "Game")
    fw = app / "Contents" / "Frameworks"
    fw.mkdir()
    (fw / "UnityPlayer.dylib").write_bytes(b"")
    (fw / "GameAssembly.dylib").write_bytes(b"")
    data = app / "Contents" / "Resources" / "Data"
    data.mkdir()
    (data / "globalgamemanagers").write_bytes(b"\0\0 2022.3.10f1 \0")
    d = best(app)
    assert d.framework == "unity" and d.version == "2022.3.10f1" and "IL2CPP" in d.notes[0]


def test_applescript(tmp_path):
    app = fx.make_bundle(tmp_path, "Script")
    (app / "Contents" / "Resources" / "Scripts").mkdir()
    (app / "Contents" / "Resources" / "Scripts" / "main.scpt").write_bytes(b"x")
    assert best(app).framework == "applescript"


def test_npm_helpers():
    assert find_package_root("node_modules/@scope/pkg/build/Release/a.node") == ("node_modules/@scope/pkg", "@scope/pkg")
    assert find_package_root("node_modules/a/node_modules/b/x.node") == ("node_modules/a/node_modules/b", "b")
    assert find_package_root("lib/x.node") is None
    assert _win_platform_names("@napi-rs/canvas", "x64")[0] == "@napi-rs/canvas-win32-x64-msvc"


# --------------------------------------------------------------------------- CLI

def test_cli_analyze_exit_codes(tmp_path, capsys):
    assert main(["analyze", str(fx.love_app(tmp_path / "a"))]) == 0
    assert "CONVERTIBLE" in capsys.readouterr().out
    assert main(["analyze", str(fx.native_swift_app(tmp_path / "b"))]) == 2
    assert "NOT CONVERTIBLE" in capsys.readouterr().out


def test_cli_analyze_json(tmp_path, capsys):
    main(["analyze", "--json", str(fx.electron_app(tmp_path))])
    data = json.loads(capsys.readouterr().out)
    assert data[0]["framework"]["framework"] == "electron"
    assert data[0]["app"]["bundle_id"] == "com.example.helloelectron"


def test_cli_errors_are_friendly(tmp_path, capsys):
    assert main(["convert", str(tmp_path / "missing.app")]) == 1
    assert "Input not found" in capsys.readouterr().err


def test_cli_frameworks(capsys):
    assert main(["frameworks"]) == 0
    out = capsys.readouterr().out
    for name in ("electron", "godot", "love", "renpy", "java", "python", "nwjs"):
        assert name in out


def test_offline_conversion_fails_cleanly(tmp_path, monkeypatch):
    monkeypatch.setenv("MACLAYER_OFFLINE", "1")
    monkeypatch.setenv("MACLAYER_CACHE", str(tmp_path / "cache"))
    app = fx.love_app(tmp_path)
    with pytest.raises(MacLayerError, match="Offline"):
        convert_bundle(MacBundle.open(app), tmp_path / "out")
    assert not (tmp_path / "out" / "Hello Love-win-x64").exists()  # partial output removed


def test_output_exists_requires_force(tmp_path):
    out = tmp_path / "out" / "Hello Love-win-x64"
    out.mkdir(parents=True)
    (out / "x").write_text("x")
    with pytest.raises(MacLayerError, match="--force"):
        convert_bundle(MacBundle.open(fx.love_app(tmp_path)), tmp_path / "out")


def test_a_program_alone_is_run(tmp_path, monkeypatch):
    """`maclayer Some.app` and `maclayer cask:x`: as when a file is dropped on maclayer.exe."""
    import maclayer.macrun.cli as run

    seen = []
    monkeypatch.setattr(run, "run_program", lambda program, args, **_: seen.append((str(program), args)) or 0)
    app = tmp_path / "Some.app"
    app.mkdir()
    assert main([str(app)]) == 0 and main(["cask:x", "-a"]) == 0
    assert seen == [(str(app), []), ("cask:x", ["-a"])]


def test_a_download_that_breaks_off_is_an_error():
    import socket
    import threading

    from maclayer.macrun.foundation_net import Request, _load

    server = socket.create_server(("127.0.0.1", 0))

    def serve():
        for _ in range(2):
            c = server.accept()[0]
            c.recv(4096)
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\nhalf of it")
            c.close()
    threading.Thread(target=serve, daemon=True).start()
    req, pieces = Request(f"http://127.0.0.1:{server.getsockname()[1]}/"), []
    for piece in (None, lambda x: pieces.append(x) or True):
        body, answer, err = _load(req, piece)
        assert answer is None and err[0] == -1005, "NSURLErrorNetworkConnectionLost"
    assert pieces[1:] == [b"half of it"]

"""maclayer run: arm64 macOS programs executed under emulation (tests/data/macrun, built by build.sh)."""

import importlib.util
import os
import plistlib
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from maclayer.macrun.libsystem import guest_path_str
from maclayer.macrun.loader import load_macho

DATA = Path(__file__).parent / "data" / "macrun"
ROOT = Path(__file__).parent.parent

HAVE_UNICORN = importlib.util.find_spec("unicorn") is not None

needs_unicorn = pytest.mark.skipif(not HAVE_UNICORN, reason="needs the unicorn package (pip install unicorn)")


def run_mac(*args, env=None, stdin=None, timeout=600, cwd=None):
    e = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", **(env or {}))
    r = subprocess.run([sys.executable, "-m", "maclayer.macrun", *map(str, args)], capture_output=True,
                       input=stdin, env=e, timeout=timeout, cwd=cwd)
    r.stderr = r.stderr.replace(b"\r\n", b"\n")               # (Windows' line ends, in what maclayer itself says)
    return r


# ---------------------------------------------------------------------------- loader (no emulator needed)

def test_loader_dyld_info():
    img = load_macho(str(DATA / "suite"))
    names = {i.symbol for i in img.imports}
    assert {"_printf", "_qsort", "_getopt"} <= names
    assert img.entry_offset is not None
    assert "/usr/lib/libSystem.B.dylib" in img.dylibs


def test_loader_chained_fixups():
    plain, chained = load_macho(str(DATA / "suite")), load_macho(str(DATA / "suite_chained"))
    # only the classic format binds dyld_stub_binder (for lazy binding)
    assert {i.symbol for i in chained.imports} == {i.symbol for i in plain.imports} - {"dyld_stub_binder"}
    # pointers to the program's own data (libctest's option table) are rebased
    assert load_macho(str(DATA / "libctest")).rebases
    assert {i.symbol for i in load_macho(str(DATA / "threadtest")).imports} >= {"_pthread_create", "__tlv_bootstrap"}


def test_homebrew_placeholders(tmp_path):
    from maclayer.macrun.homebrew import Homebrew, keg_path_map

    keg = tmp_path / "oniguruma" / "6.9.10"
    (keg / "lib").mkdir(parents=True)
    (keg / "lib" / "libonig.5.dylib").write_bytes(b"x")
    hb = Homebrew(allow_fetch=False, extra_kegs=[keg])
    assert hb.library("@@HOMEBREW_PREFIX@@/opt/oniguruma/lib/libonig.5.dylib") == keg / "lib" / "libonig.5.dylib"
    assert hb.library("/opt/homebrew/Cellar/oniguruma/6.9.10/lib/libonig.5.dylib") is not None
    assert hb.library("/usr/lib/libSystem.B.dylib") is None
    assert keg_path_map(keg)["@@HOMEBREW_CELLAR@@/oniguruma/6.9.10"] == str(keg)


def test_fnmatch_fallback():
    from maclayer.macrun.posix import fnmatch_bytes

    assert fnmatch_bytes(b"*.c", b"a/b.c", 0)
    assert not fnmatch_bytes(b"*.c", b"a/b.c", 2)  # FNM_PATHNAME
    assert fnmatch_bytes(b"[!x]?", b"ab", 0)


def test_errno_translation():
    import errno

    from maclayer.macrun.errnos import from_host, strerror

    assert from_host(errno.ENOENT) == 2
    assert from_host(errno.ENOTEMPTY) == 66   # 39 on Linux, 41 on Windows
    assert from_host(errno.ENAMETOOLONG) == 63
    assert strerror(45) == "Operation not supported"
    assert strerror(0) == "Undefined error: 0"


def test_libc_dylib_is_shipped():
    lib = ROOT / "maclayer" / "macrun" / "libc.dylib"
    img = load_macho(str(lib))
    assert {"_regcomp", "_vsnprintf", "_strptime", "_iconv", "_qsort_r"} <= set(img.symbols)


# ---------------------------------------------------------------------------- running programs

@needs_unicorn
def test_hello_exit_code_and_args():
    r = run_mac(DATA / "hello", "one", "two")
    assert r.returncode == 7
    assert b"argv[2] = two" in r.stdout


@needs_unicorn
@pytest.mark.parametrize("binary", ["suite", "suite_chained"])
def test_suite(binary, tmp_path):
    out = tmp_path / "out.txt"
    r = run_mac(DATA / binary, "-v", "-o", out, "extra")
    assert r.returncode == 0, r.stderr
    text = r.stdout.decode()
    assert "verbose=1" in text and "rest=1" in text
    assert "fib(20) = 6765" in text
    assert "sorted: dave(23) alice(29) bob(35) carol(41)" in text
    assert "errno for missing file: 2" in text
    assert "snprintf: [ff|42   |+7|Z|ok] strtol=-31" in text
    assert out.read_text().count("line") == 3


@needs_unicorn
def test_threads():
    r = run_mac(DATA / "threadtest")
    assert r.returncode == 0, r.stdout + r.stderr
    assert b"THREADS OK" in r.stdout


@needs_unicorn
@pytest.mark.parametrize("slice_", ["997", "50000"])
def test_threads_any_time_slice(slice_):
    r = run_mac(DATA / "threadtest", env={"MACRUN_SLICE": slice_})
    assert b"THREADS OK" in r.stdout, r.stdout + r.stderr


@needs_unicorn
def test_libc_through_darwin_abi():
    r = run_mac(DATA / "libctest")
    assert b"0 failure(s)" in r.stdout, r.stdout.decode()
    assert r.returncode == 0


@needs_unicorn
def test_posix_spawn_pipe_and_waitpid():
    # the child is another macOS program, run by its own emulator process
    r = run_mac(DATA / "spawntest", DATA / "hello")
    assert b"SPAWN OK" in r.stdout, r.stdout + r.stderr
    assert r.returncode == 0


@needs_unicorn
@pytest.mark.parametrize("slice_", ["200000", "1500"])
def test_kqueue(slice_):
    r = run_mac(DATA / "kqtest", env={"MACRUN_SLICE": slice_})
    assert b"KQUEUE OK" in r.stdout, r.stdout + r.stderr


@needs_unicorn
def test_cxx_exceptions_and_standard_library():
    # libc++, libc++abi and libunwind built from LLVM for arm64 macOS: real unwinding
    r = run_mac(DATA / "cxxtest")
    assert b"0 failure(s)" in r.stdout, r.stdout.decode() + r.stderr.decode()
    assert r.returncode == 0


@needs_unicorn
def test_missing_function_is_reported(tmp_path):
    from maclayer.macrun.runtime import Machine
    from maclayer.util import MacLayerError

    m = Machine(DATA / "hello", ["hello"])
    m.load()
    with pytest.raises(MacLayerError, match="does not implement"):
        m._missing_stub("_definitely_not_a_function")
        m.stubs[-1]()


# ---------------------------------------------------------------------------- real Homebrew bottles

@needs_unicorn
@pytest.mark.network
def test_homebrew_figlet():
    r = run_mac("brew:figlet", "-f", "slant", "ok")
    assert r.returncode == 0, r.stderr
    assert b"/ __ \\/ //_/" in r.stdout


@needs_unicorn
@pytest.mark.network
def test_homebrew_jq_with_dependency():
    r = run_mac("brew:jq", "-c", '[.a, (.b|test("x.z")), ("a-b"|split("-"))]', stdin=b'{"a":1,"b":"xyz"}')
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == b'[1,true,["a","b"]]'


@needs_unicorn
@pytest.mark.network
def test_homebrew_rust_multithreaded():
    r = run_mac("brew:tokei", str(ROOT / "maclayer" / "macrun"))
    assert r.returncode == 0, r.stderr
    assert b"Python" in r.stdout and b"Total" in r.stdout


@needs_unicorn
@pytest.mark.network
def test_homebrew_ncurses_program():
    # sl links Apple's /usr/lib/libncurses, which is replaced by Homebrew's ncurses
    r = run_mac("brew:sl", env={"TERM": "xterm-256color", "COLUMNS": "80", "LINES": "24"}, stdin=b"")
    assert r.returncode == 0, r.stderr
    assert b"\x1b[?1049h" in r.stdout and b"(@@)" in r.stdout


@needs_unicorn
@pytest.mark.network
def test_homebrew_go_program():
    # Go's runtime reads its thread-specific slot straight from TPIDRRO_EL0
    r = run_mac("brew:fzf", "--filter=an", stdin=b"apple\nbanana\ncherry\n")
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == [b"banana"]


@needs_unicorn
@pytest.mark.network
def test_homebrew_python_interpreter():
    # bin/python3.13 re-spawns Python.app with POSIX_SPAWN_SETEXEC; math is loaded with dlopen
    code = "import sys, math, json; print(sys.platform, math.factorial(10), json.dumps([1]))"
    r = run_mac("brew:python@3.13/python3.13", "-c", code)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == [b"darwin", b"3628800", b"[1]"]


# ---------------------------------------------------------------------------- AppKit apps

COUNTER = DATA / "appkit" / "Counter.app"
TALLY = DATA / "appkit" / "Tally.app"
HAVE_PIL = importlib.util.find_spec("PIL") is not None
HAVE_PDF = importlib.util.find_spec("pypdfium2") is not None
HAVE_KIWI = importlib.util.find_spec("kiwisolver") is not None


def _orange_dots(png) -> int:
    """How many orange dots (the app's own -drawRect:) are in the screenshot's busiest row."""
    from PIL import Image

    img = Image.open(png).convert("RGB")
    best = 0
    for y in range(img.height):
        runs, inside = 0, False
        for x in range(img.width):
            r, g, b = img.getpixel((x, y))
            orange = r > 230 and 120 < g < 175 and b < 60   # systemOrangeColor, not the title bar
            if orange and not inside:
                runs += 1
            inside = orange
        best = max(best, runs)
    return best


def test_objc_class_metadata():
    from maclayer.macrun.cli import resolve_program
    from maclayer.macrun.runtime import Machine

    exe, _ = resolve_program(COUNTER)
    assert exe.name == "Counter" and exe.parent.name == "MacOS"
    img = load_macho(str(exe))
    names = {i.symbol for i in img.imports}
    assert {"_objc_msgSend", "_OBJC_CLASS_$_NSWindow", "_OBJC_CLASS_$_NSButton", "_NSApp"} <= names
    if HAVE_UNICORN:
        m = Machine(exe, ["Counter"])
        m.load()
        m.objc.load_images(m.images)
        delegate = m.objc.by_name["AppDelegate"]
        assert {"applicationDidFinishLaunching:", "clicked:", "reset:", "setClicks:"} <= set(delegate.methods)
        dots = m.objc.by_name["DotsView"]
        assert dots.superclass.name == "NSView" and "drawRect:" in dots.methods


@needs_unicorn
@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow for the offscreen GUI backend")
@pytest.mark.parametrize("clicks", [0, 3])
def test_appkit_app_runs_and_draws(tmp_path, clicks):
    shot = tmp_path / "counter.png"
    script = ";".join(["click:Click me"] * clicks + [f"shot:{shot}", "close"])
    r = run_mac(COUNTER, env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": script})
    assert r.returncode == 0, r.stderr.decode()
    assert b"Counter launched with 4 subviews" in r.stderr      # NSLog with %@ and %ld
    assert shot.exists()
    assert _orange_dots(shot) == clicks                            # drawn by the app's -drawRect:


def test_nibarchive_round_trip(tmp_path):
    """The NIBArchive encoder writes what the parser reads (and what Tally's storyboard uses)."""
    from maclayer.macrun.nibarchive import NibBuilder, load_nib_file, parse_nibarchive, write_nibarchive

    b = NibBuilder()
    owner = b.add("NSCustomObject", NSClassName="NSObject")
    label = b.add("NSTextField", NSFrame="{{20, 20}, {100, 22}}", NSEnabled=True, NSvFlags=268, Big=1 << 40,
                  Neg=-70000, Ratio=0.5, Nothing=None, Data=b"\x00\xff")
    data = b.finish(owner, [label], [b.add("NSNibOutletConnector", NSSource=owner, NSDestination=label,
                                           NSLabel="field")])
    (tmp_path / "x.nib").write_bytes(data)
    a = load_nib_file(tmp_path / "x.nib")
    field = a.objects[label.index]
    assert field.class_name == "NSTextField"
    assert a.objects[field.get("NSFrame").index].get("NS.bytes") == b"{{20, 20}, {100, 22}}"
    assert (field.get("NSEnabled"), field.get("NSvFlags"), field.get("Big"), field.get("Neg")) == (True, 268, 1 << 40, -70000)
    assert (field.get("Ratio"), field.get("Nothing"), field.get("Data")) == (0.5, None, b"\x00\xff")
    again = parse_nibarchive(write_nibarchive(a.objects))
    assert [(o.class_name, o.values) for o in again.objects] == [(o.class_name, o.values) for o in a.objects]


def test_storyboard_fixture_is_current(tmp_path):
    """Tally.app's Main.storyboardc matches what make_storyboard.py writes."""
    built = TALLY / "Contents" / "Resources" / "Base.lproj" / "Main.storyboardc"
    subprocess.run([sys.executable, str(DATA / "appkit" / "make_storyboard.py"), str(tmp_path / "sb")], check=True)
    for f in built.iterdir():
        assert (tmp_path / "sb" / f.name).read_bytes() == f.read_bytes(), f.name


@needs_unicorn
@pytest.mark.skipif(not (HAVE_PIL and HAVE_KIWI), reason="needs Pillow and kiwisolver")
def test_storyboard_app_with_auto_layout(tmp_path):
    """NSApplicationMain -> Main.storyboard: menu bar, app delegate, window controller, the program's
    ViewController with nib outlets/actions/constraints, then NSStackView, anchors and VFL in code."""
    shot = tmp_path / "tally.png"
    script = ";".join(["click:Add item", "select:Newest first", "click:Add item", "menu:Add Item", f"shot:{shot}",
                       "dump", "menu:Quit Tally"])
    r = run_mac(TALLY, env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": script})
    err = r.stderr.decode()
    assert r.returncode == 0, err
    assert "view loaded: heading=No items yet" in err             # outlet connected before viewDidLoad
    assert "Tally launched from its storyboard" in err            # the delegate from MainMenu.nib
    assert "stand-ins" not in err
    assert "order: Newest first (1)" in err                       # NSPopUpButton action and selection
    rows = {line.split("'")[1]: line for line in err.splitlines() if line.startswith(("  label", "  popup", "  button"))}
    assert "3 items" in rows                                      # button action + nil-targeted menu action

    sys.path.insert(0, str(Path(__file__).parent))
    from alignment import aligned

    def frame(text):
        return aligned(rows[text])
    near = pytest.approx
    heading, item1, item3, footer = frame("3 items"), frame("Item number 1"), frame("Item number 3"), frame(
        "Laid out by a storyboard and Auto Layout")
    button, popup = frame("Add item"), frame("Newest first")
    assert heading[:2] == (24.0, 20.0)                            # nib constraints: top 20, leading 24
    assert popup[0] == near(button[0] + button[2] + 12, abs=0.02)                 # popup.leading = button.trailing + 12
    assert popup[1] + popup[3] / 2 == near(button[1] + button[3] / 2, abs=0.02)   # centerY aligned
    assert item3[0] == 24.0 and item3[1] == near(heading[1] + heading[3] + 56, abs=0.02)    # anchors; newest first
    assert item1[1] > item3[1]                                    # stacked vertically, inserted at the top
    assert footer[0] == 24.0 and footer[1] + footer[3] == near(300 - 16, abs=0.02)          # VFL "V:[footer]-16-|"
    assert shot.exists()


@needs_unicorn
@pytest.mark.network
def test_homebrew_curl_over_sockets(tmp_path):
    import http.server
    import threading

    (tmp_path / "hello.txt").write_text("served by the host")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(tmp_path), **kw)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/hello.txt"
        r = run_mac("brew:curl", "-s", "-w", "|%{http_code}", url,
                    env={"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})
    finally:
        server.shutdown()
    assert r.returncode == 0, r.stderr
    assert r.stdout == b"served by the host|200"


@needs_unicorn
@pytest.mark.network
def test_homebrew_cxx_programs(tmp_path):
    # built by Apple's clang against Apple's libc++ headers: our libc++ must match its ABI
    r = run_mac("brew:cmake", "--version")
    assert r.returncode == 0 and b"cmake version" in r.stdout, r.stderr
    (tmp_path / "build.ninja").write_text("rule cp\n  command = cp $in $out\nbuild out.txt: cp in.txt\n")
    (tmp_path / "in.txt").write_text("data")
    e = dict(os.environ, PYTHONPATH=str(ROOT))
    r = subprocess.run([sys.executable, "-m", "maclayer.macrun", "brew:ninja"], cwd=tmp_path, capture_output=True,
                       env=e, timeout=600)
    if os.name != "nt":   # the rule runs /bin/sh, which Windows does not have
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "out.txt").read_text() == "data"


SWIFT = DATA / "swift"


@needs_unicorn
def test_swift_runtime_basics():
    """A Swift program compiled for arm64 macOS on swift.org's runtime: generics, protocols, classes,
    closures, dictionaries, string interpolation and errors."""
    r = run_mac(SWIFT / "Basics")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "Hello from Swift on macOS ABI: [(1, 1), (2, 4), (3, 9)]",
        "end=1,lazy=1,quick=1,the=3",
        '["...", "Woof"]',
        "caught bad(42)",
    ]


@needs_unicorn
def test_swift_foundation_bridging():
    """String/Array/Dictionary/NSNumber/NSError bridging through maclayer's Swift Foundation overlay."""
    r = run_mac(SWIFT / "Bridging")
    assert r.returncode == 0, r.stderr.decode()
    out = r.stdout.decode().splitlines()
    assert out == ["HOME set: true count>0: true", "5 HELLO", "NSArray count 3", "[10, 20, 30]", "dict 2 2",
                   '[(key: "a", value: 1), (key: "b", value: 2)]', "number 3.5 3.5", "NSError demo 7"]
    assert b"hi there 42" in r.stderr                       # NSLog(_:_:) with Swift arguments


def test_swift_foundation_values():
    """Foundation's Swift API on real values: string searching and replacing, URL, Data, FileManager,
    JSONEncoder/Decoder, Decimal, Date, errors as NSError, character sets and collections."""
    r = run_mac(SWIFT / "Values", env={"TZ": "UTC"})
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        'search: bananas 10 Bananas true false true true',
        'replace: a+b+c x|y|z [pad] 700',
        'url: example.com 8080 /a/b.txt q=1 frag txt | /tmp/dir/x y.tar.gz file:///tmp/dir/x%20y.tar.gz x y.tar true',
        'data: 8 SmVsbG8hAP8= hello 50000 70 true true',
        'file: [1, 2, 3, 4] 4 [1, 2, 3, 4] -1 true',
        'json: {"name":"p\\/q","on":true,"tags":["a","é"],"x":3,"y":2.5} true',
        'json error: typeMismatch Int',
        'decimal: 0.3 true 2.5 -0.3 true',
        'date: 21692800.0 2001-09-09 01:46:40 +0000 true',
        'error: it broke | 0',
        'sets: true false 3 true',
        'localized: 3 files in Docs Hello',
        'collections: 2 v 6 {4, 9} true',
        'dispatch: 155 true work true 42',
    ]


def test_swift_foundation_types():
    """The rest of Foundation's Swift value types: UUID, IndexSet, IndexPath, Calendar, TimeZone, URLComponents,
    URLRequest, URLResourceValues, property lists, bridged errors, key-path observing, archives, Scanner."""
    r = run_mac(SWIFT / "Types")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        'uuid: E621E1F8-C36C-495A-93FC-0C247A3E6E5F 230 true true true 1',
        'indexset: [2, 4, 5, 9] 2-3,4-6,9-10 true [2, 4, 5, 6, 9] [4, 5] 9 4 [2, 4]',
        'indexpath: [1, 2, 3] [1, 2] 4 true 3',
        'calendar: 1709969400 3/10 3:30 weekday 1 week 11 | 9 months 15 days | 1..<30 false 7 1710046800.0',
        'matching: month: 9 day: 13 isLeapMonth: false  | 3 4 | 604800 true',
        'timezone: Europe/Paris 7200 true 3600 true 1729990800',
        'components: q=1;r=x&y /a b example.com example.com https://example.com/a%20b?a=b%20c&z#top top',
        'request: POST PUT 12.0 2 text/plain https://example.com/api true false',
        'files: 5 false a.txt true 1000000000 ["a.txt@1", "sub@1", "deep@2"] fileReadNoSuchFile true false',
        'errors: true 260 -1001 true NSURLErrorDomain false',
        'plist: true true true bplist00',
        'observing: ["1 1", "old->new", "2 2", "3 3"]',
        'archive: ["k": [1, 2]] 1',
        'scanner: width:12.5,31 left true',
        'affine: 10.0 22.0 1.0 22.0 true',
        'names: Ada Lovelace true false Ada',
        'interval: 50.0 true true 100.0',
    ]


def test_swift_dispatch_queues():
    """Dispatch from Swift: closures' captured values, groups, barriers, sync's place in the queue, work
    items (waited for, cancelled, followed by others), suspension, delays, and captures released."""
    r = run_mac(SWIFT / "Queues")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        'group true [1, 2, 3]',
        'barrier [1, 2, 3, 11, 12, 13, 0]',
        'items [100, 200, 201, 400] true',
        'suspended []',
        'resumed [1, 2, 3, 4]',
        'early [] true',
        'delayed [1, 2]',
        'ran',
        'released',
        'end',
    ]


def test_swift_runtime_archive_matches_pins(tmp_path, monkeypatch):
    """The bundled Swift runtime unpacks and every library matches its pinned checksum."""
    from maclayer.macrun import swift

    monkeypatch.delenv("MACLAYER_SWIFT_RUNTIME", raising=False)
    monkeypatch.setattr("maclayer.download.cache_dir", lambda: tmp_path)
    d = swift.runtime_dir()
    assert d is not None and (d / "libswiftCore.dylib").is_file() and (d / "LICENSE.txt").is_file()
    assert swift.runtime_library("/usr/lib/swift/libswiftCompatibilitySpan.dylib").name == "libswiftCore.dylib"
    assert swift.runtime_library("/usr/lib/swift/libswiftObjectiveC.dylib").parent == swift.OVERLAY_DIR


@needs_unicorn
@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow for the offscreen GUI backend")
def test_coregraphics_and_coretext_drawing(tmp_path):
    """-drawRect: through a CGContext (paths, arcs, CTM, save/restore) and CoreText (CTLine, CTFramesetter)."""
    sys.path.insert(0, str(Path(__file__).parent))
    from check_quartz import check

    shot = tmp_path / "quartz.png"
    r = run_mac(DATA / "appkit" / "Quartz.app", env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": f"shot:{shot};close"})
    assert r.returncode == 0, r.stderr.decode()
    assert b"title width" in r.stderr and b"ascent 20" in r.stderr    # CTLineGetTypographicBounds, 22 pt
    results = check(shot)
    assert all(results.values()), results


@needs_unicorn
@pytest.mark.skipif(not (HAVE_PIL and HAVE_KIWI), reason="needs Pillow and kiwisolver")
def test_swift_appkit_app(tmp_path):
    """A Swift AppKit app: NSView subclass drawing with CoreGraphics/CoreText, NSApplicationDelegate,
    #selector actions, bridged strings/arrays/dictionaries, Auto Layout anchors."""
    sys.path.insert(0, str(Path(__file__).parent))
    from check_sketch import check

    shot, log = tmp_path / "sketch.png", tmp_path / "sketch.log"
    script = ";".join(["click:Add mark"] * 3 + [f"shot:{shot}", "dump", "close"])
    r = run_mac(SWIFT / "Sketch.app", env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": script})
    log.write_bytes(r.stderr)
    assert r.returncode == 0, r.stderr.decode()
    results = check(log, shot)
    assert all(results.values()), results


@needs_unicorn
def test_metal_compute_through_metal2vulkan():
    """A program's Metal compute work (default device, default.metallib, pipeline, buffers, dispatch,
    completed handler) runs on Vulkan through metal2vulkan; skipped where no Vulkan device exists."""
    r = run_mac(DATA / "metal" / "MetalAdd")
    out = r.stdout.decode()
    if r.returncode == 2 and "no Metal device" in out:
        pytest.skip("no Vulkan device (install Mesa's lavapipe: mesa-vulkan-drivers)")
    assert r.returncode == 0, r.stderr.decode() + out
    assert "functions: 1, kernel: add_arrays" in out
    assert "status 4, handler saw 4, out[1]=1.50 out[4095]=4098.50, wrong: 0" in out


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_metal_draws(tmp_path):
    """Render passes into textures (depth, blending, textures, indices, a scissor rectangle), copies, and an MTKView."""
    shot = tmp_path / "metal.png"
    env = {"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": f"wait:300;shot:{shot};quit"}
    r = run_mac(DATA / "metal" / "MetalDraw", str(DATA / "metal" / "draw.metallib"), env=env)
    if r.returncode == 2 and b"no Metal device" in r.stdout:
        pytest.skip("no Vulkan device here")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "status 4, handlers 1", "depth and blending", "bbbbggggggg", "....ggggggg", "rrrrrrrgggg", "rrrrrrrgggg", "rrrrrrr....",
        "rrrrrrr....", "rrrrrrr....", "picture", "rrrggrrrg..", "rrrggrrrg..", "rrrggrrrg..", "bbbwwbbbw..", "bbbwwbbbw..",
        "...........", "...........", "private: 1", "copied 7 9 0; 3 levels, the last 150", "size 160x80", "three frames"]
    from PIL import Image

    img = Image.open(shot).convert("RGB")
    assert img.getpixel((30, 60)) == (0, 0, 128) and img.getpixel((100, 90)) == (255, 128, 0)


@needs_unicorn
def test_libdispatch_queues_groups_and_main():
    """GCD on green threads: serial/concurrent/global queues, dispatch_sync with queue-specific data,
    dispatch_apply, groups (wait and notify), semaphores, dispatch_after and dispatch_main."""
    r = run_mac(DATA / "dispatchtest", timeout=300)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "serial queue 'com.example.serial' ran 6 items",
        "specific: set",
        "apply: 45",
        "group wait: done, squares[99]=9801",
        "group notify on main: sum of squares 328350",
        "after: main queue ran the delayed work",
    ]


@needs_unicorn
def test_foundation_breadth(tmp_path):
    """Foundation that real apps lean on: NSDate arithmetic, time zones, NSDateFormatter patterns (both
    ways), NSCalendar components and arithmetic, NSURL, NSData, NSFileManager, character sets, KVC with
    key paths, automatic KVO for synthesized setters, NSOperationQueue and delayed performSelector; the
    collections (sorting by selector, block and descriptor, collection operators, index sets, counted
    sets) and property-list serialization."""
    r = run_mac(DATA / "foundation" / "foundationtest", env={"TZ": "UTC"}, timeout=300)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "interval 90, compare -1, later is later: 1",
        "zones GMT+0200 7200",
        "iso 2026-12-25T17:05:09Z",
        "parsed equal: 1",
        "long Friday, Dec 25, 2026 5:05 PM",
        "short 12/25/26, 7:05 PM",
        "components 2026-12-25 17:5 weekday 6",
        "calendar 3/1, 300 days apart",
        "url https example.com /a/b.txt b.txt",
        "files exist 1, listed 1, read 12 bytes, text 'hello, files', data 6 'abcdef'",
        "removed 1",
        "percent a%20b&c, digit at 3",
        "kvc Direct 7 Inner, kvo changes 2",
        "bundle found: 1",
        "operations sum 55",
        "delayed perform ran: 1",
        "sorted apple,banana,fig,pear | fig,pear,apple,banana | fig at 2 | sub apple,fig",
        "descriptors cba, @sum 6, @max 3, titles c+a+b",
        "mutable 0 20 40 50",
        "indexes count 3 first 2 next 3 picked fig,banana",
        "dict 3 entries, by age dee,bob,ann, total 75",
        "sets 3 2 subset 1 contains 1 bag x=2",
        "plist format 200, cy=40",
        "bytes 'Zero KB' '999 bytes' '1.5 MB' '3 GB'",
        "numbers 1,234,567 9876 200%",
        'json {"a":["x\\/y"],"b":1}',
        "json back 4 items",
        "regex 2 matches, host example, mail example:ann and test:bo",
        "scanner 1 42 3.5 end 1",
        "defaults data 4, bool 1, int 12",
        "lock relocked 0, after unlock 1",
    ]


@needs_unicorn
def test_bundled_sqlite_zlib_bzip2(tmp_path):
    """The libraries of /usr/lib that programs share, and that other programs can use the files they write."""
    import bz2
    import gzip
    import sqlite3

    db = tmp_path / "x.db"
    r = run_mac(DATA / "libstest", str(db), str(tmp_path))
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "open 0 version 3: 1",
        "sum c=500 s=31187.5 m=1000",
        "rollback c=500",
        "fts body=the quick fox",
        "json j=2 q=1.414 d=2025-03-01",
        "bad: error 1 no such table: nowhere",
        "other: error 5 database is locked",
        "wal journal_mode=wal",
        "wal reader c=500",
        "wal reader c=501",
        "threads n=30",
        "close 0 journal_mode=delete",
        "check integrity_check=ok",
        "close 0",
        "zlib 0 smaller 1 back 0 1, crc cbf43926",
        "gzip 200000 0 200000 1",
        "bzip2 0 smaller 1 back 0 1",
    ]
    data = gzip.open(tmp_path / "x.gz").read()
    assert len(data) == 200000 and data == bz2.open(tmp_path / "x.bz2").read()
    mine = sqlite3.connect(db, isolation_level=None)
    assert mine.execute("SELECT count(*), sum(v) FROM t").fetchall() == [(501, 31187.5)]
    mine.execute("BEGIN IMMEDIATE")                      # this process writes: the program must not
    again = run_mac(DATA / "libstest", str(db), str(tmp_path), "write").stdout.decode().splitlines()
    assert again == ["open 0", "write: error 5 database is locked"]
    mine.execute("COMMIT")
    assert run_mac(DATA / "libstest", str(db), str(tmp_path), "write").stdout.decode().splitlines() == ["open 0"]
    assert mine.execute("SELECT n FROM counter").fetchall() == [(1000,)]


@needs_unicorn
def test_system_monitor():
    r = run_mac(DATA / "monitortest")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "load 0 4", "each 0 all there 1, 4 each", "they ran 1, given back 0", "time goes on 1", "basic 0 12 cpus 1 memory 1",
        "vm 0 38 fits 1 free 1", "small room 0 2 1", "boot 0 16 1", "swap 0 32 1", "average 3 1", "unknown 4"]


@needs_unicorn
def test_objc_exceptions():
    """@throw/@catch/@finally/@synchronized, NSExceptions of Foundation's, exceptions crossing Foundation's frames,
    C++ destructors and exceptions among them, and what an uncaught one does."""
    r = run_mac(DATA / "foundation" / "exceptiontest")
    assert r.returncode == 0, r.stderr.decode()
    lines = r.stdout.decode().splitlines()
    assert [s for s in lines if not s.startswith("  ")] == [
        "0: NSException Zero: kind 0 v",
        "1: CustomError 42 kind 1",
        "2: id Plain",
        "3: something else",
        "4: NSException Raised: 4 of five -",
        "5: NSException NSRangeException: *** -[__NSArrayM objectAtIndex:]: index 7 beyond bounds [0 .. 1] -",
        "across: 4 of five, d=1.25, first=3",
        "inner Zero", "outer Zero",
        "C++ caught from a comparator",
        "catch (...)",
        "nested: 4 of five",
        "sum 19900",
        "lock released",
        "NSGenericException",
    ]
    assert lines[:3] == ["  ~Guard thrower", "  finally", "0: NSException Zero: kind 0 v"]
    assert [s for s in lines if "unwinding" in s] == [f"  unwinding {i}" for i in range(4)]
    r = run_mac(DATA / "foundation" / "exceptiontest", "0")
    assert r.returncode == 134 and r.stdout.decode().endswith("handler: Zero\n")
    assert "uncaught exception 'Zero', reason: 'kind 0'" in r.stderr.decode()


@needs_unicorn
def test_objcxx_ivars_and_searching():
    """Objective-C++ objects with C++ ivars (constructed by +alloc, superclass first) and NSString searches."""
    r = run_mac(DATA / "foundation" / "objcxxtest")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        'ivars 41 41, order 1 2, linked 1',
        'first 0+3',
        'two 4+3',
        'last 8+3',
        'within 8+3',
        'missing none 1',
    ]


def test_blocks_operations_and_predicates():
    """Blocks that outlive the function that made them (__block variables, captured blocks); NSOperation
    with dependencies, priorities, cancellation, barriers and asynchronous subclasses; NSPredicate."""
    r = run_mac(DATA / "foundation" / "operationtest")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        'counters 12 22 111, wrapped 7',
        'suspended: 4 waiting, a ready 0, b ready 1',
        'order: high b a',
        'finished 1, gone finished 1 cancelled 1, left 0',
        'slow finished yet 0',
        'slow: after slow barrier last',
        'predicate 0: Grace,linus',
        'predicate 1: Ada,linus',
        'predicate 2: Ada',
        'predicate 3: Grace',
        'predicate 4: Ada,linus',
        'predicate 5: Ada,Grace',
        'predicate 6: Ada',
        'predicate 7: Grace,linus',
        'predicate 8: Grace,linus',
        'format: name BEGINSWITH[c] "L" OR age == 36',
        'self: 1 0',
    ]


def test_attributed_strings():
    """Runs, UTF-16 ranges, editing through mutableString, and a subclass that keeps its text itself."""
    r = run_mac(DATA / "foundation" / "attributedtest")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        'add: 0+3{A} 3+4{A,B} 7+5{A} "Hello, world"', 'joined: 0+3{A} 3+6{A,B} 9+3{A} "Hello, world"',
        'replaced: 0+3{A} 3+4{A,B} 7+3{A} "HeL, world"', 'removed: 0+5{} 5+1{B} 6+3{A,B} 9+3{A} "--HeL, world"',
        'deleted: 0+3{} 3+1{B} 4+3{A,B} 7+3{A} "HeL, world"',
        '1 mutable string: 0+3{} 3+1{B} 4+4{A,B} 8+4{A} "HeL, w00rld!"', 'attribute found 3+5', 'longest found 7+3',
        'reverse A 4+8', 'reverse - 0+4', 'emoji: 0+3{} 3+1{A} "a\U0001F600b"', 'sub: 0+2{} 2+1{A} "\U0001F600b"',
        'equal 1 0, still 4', 'own: 0+3{C} 3+1{B,C} 4+1{A,B,C} 5+3{A,B} 8+4{A} 12+3{} 15+1{A} '
        '"HeL, w00rld!a\U0001F600b"', 'own: 2 replaced, 9 set', 'length 16, equal 1']


def test_invocations_tasks_and_value_objects():
    """NSInvocation and forwarding (NSProxy, undo), swizzled framework methods, NSTask with pipes, file
    handles, streams, NSUUID, NSURLComponents, NSProgress, and value objects as dictionary keys."""
    sh = [] if sys.platform != "win32" else ["no-shell"]
    r = run_mac(DATA / "foundation" / "objecttest", *sh)
    assert r.returncode == 0, r.stderr.decode()
    want = [
        'signature d 5 f',
        'invoked 11.0',
        'forwarded 9.0, 1..5, 7+2, 106, 4 messages',
        'undo 12 5 0, redo 5',
        'swizzled HEY!, back HEY',
        'task: got mail in here',
        'status 3 running 0',
        'missing tool: 0 error',
        'handle 10 89a',
        'streams stre 4 4 status 5',
        'uuid E621E1F8-C36C-495A-93FC-0C247A3E6E5F 5f 0 1',
        'components example.com /a b 8080 a&b',
        'built https://me@example.com/new%20path?q=1%262%20%C3%A9#top',
        'progress 0.45 0.70',
        'mutable 2 ro é 2 2',
        'keys key url date array path uuid',
        'class name Calc',
    ]
    if sh:
        want = [w for w in want if not w.startswith(("task:", "status 3"))]
    assert r.stdout.decode().splitlines() == want


def test_corefoundation():
    """CoreFoundation's C API over Foundation's objects: strings, arrays and dictionaries with and
    without object callbacks, numbers, booleans, data, URLs, UUIDs, preferences, property lists, the
    local notification center, run-loop blocks and timers."""
    r = run_mac(DATA / "cftest", timeout=300)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "format: cart has 3 items, 42.5%",
        "mutable: caf\u00e9 #7",
        "length 7, compare -1 0, numeric 1",
        "find 6+5, prefix 1, parts 3",
        "substring: world",
        "objects 2, index of y 1, raw 10 20 30, index of 20 1",
        "dict 3: seven 7 pi 3.25 yes 1, types 1 1 1",
        "raw dict 2: 2 -> 200",
        "data 6 'bytes!'",
        "last component: notes.txt",
        "extension: txt",
        "sibling /Users/ann/todo list.md",
        "host: example.org",
        "uuid: 68753A44-4D6F-1226-9C60-0050E4C00067",
        "uuid bytes 68 75 .. 67",
        "prefs 7, plist format 100 equal 1",
        "notification: Ping",
        "observer watcher, value 42",
        "block ran",
        "timer tick 1 (ctx)",
        "timer tick 2 (ctx)",
        "run loop done after 2 ticks",
    ]


def test_system_services(tmp_path):
    """Uniform types, file-system events, processor and loader information, plug-in bundles, and threads that want
    the same queue from inside Foundation's calls."""
    here = DATA / "foundation"
    r = run_mac(here / "systemtest", str(tmp_path), str(here / "plug.bundle"))
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "png: public.png image 1 text 0 dynamic 0 ext png",
        "MD: net.daringfireball.markdown image 0 text 1 dynamic 0 ext md",
        "swift: public.swift-source image 0 text 1 dynamic 0 ext swift",
        "nobody: - image 0 text 0 dynamic 1 ext nobody",
        "image/jpeg 1",
        "arm64 100000c x86_64",
        "dyld 0 images 1 magic feedfacf",
        "<null selector>",
        "event: new.txt 10100",
        "loaded 0",
        "hello from PlugMain, loaded 1, its bundle 1",
        "sorted 1",
    ]


# ---------------------------------------------------------------------------- GUI behaviour

def gui_test(name: str, script: str, shot=None, cwd=None) -> list:
    """Run one of guitest's windows with a GUI script; the lines the program printed."""
    if shot is not None:
        script += f";shot:{shot}"
    r = run_mac(DATA / "gui" / "guitest", name, env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": script + ";quit"}, cwd=cwd)
    assert r.returncode == 0, r.stderr.decode()
    return r.stdout.decode().splitlines()


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_text_fields():
    """The field editor, delegates, Return, Tab, the default button, menu shortcuts and bindings."""
    out = gui_test("fields", "keys:Hey you;key:alt+delete;key:tab;key:up;key:return;keys:x;key:tab;keys:new name;"
                             "click:On;key:cmd+i;clickat:60,224;key:return")
    assert out[:3] == ["bound bound state 1", "editor 1 is text 1 delegate chain 1 selected 0+5", "begin H"]
    assert out[10:] == ["change Hey ", "end Hey  movement 17", "up in second at 0", "begin history", "change history",
                       "end history movement 16", "entered history", "begin x", "change x", "end x movement 17",
                       "about", "ok, model bound 0", "ok, model new name 0"]


@needs_unicorn
def test_gui_menubar():
    """What a program draws itself in the menu bar becomes the icon; a view there that is clicked is told."""
    pytest.importorskip("PIL")
    said = gui_test("menubar", "status:2")
    assert said == ["button 40 wide", "the gauge was clicked"]
    r = run_mac(DATA / "gui" / "guitest", "menubar", env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": "dump;wait:9000;dump;quit"})
    assert re.findall(r"^status item .*(drawn \d+x\d+)", r.stderr.decode() + r.stdout.decode(), re.M) == [
        "drawn 8x10", "drawn 20x10", "drawn 30x10", "drawn 20x10"]


@needs_unicorn
@pytest.mark.skipif(os.name != "nt", reason="needs Windows' windows")
@pytest.mark.parametrize("window", ["menubar", "fields", "shares"])
def test_gui_real_windows(window):
    r = run_mac(DATA / "gui" / "guitest", window, env={"MACLAYER_GUI_SCRIPT": "wait:500;dump;quit"})
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_shares():
    """Panes keep the least width their constraints give them, a row in a stack is as high as what it holds; classes get other names in archives;
    the computer does not say where it is. What is not there at all does not end an app, unless one asks for that."""
    assert gui_test("shares", "wait:900") == [
        "left 150 right 249", "row 34 high, box at 4 8", "unknown: 1", "a Boskoop is a Pear now", "location: 2", "kCLErrorDomain 1",
        "missing: 1 0"]
    how = {"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": "wait:900;quit"}
    said = run_mac(DATA / "gui" / "guitest", "shares", env=how).stderr.decode()
    assert "missing: -[NSView methodThatIsNotThere]" in said and "missing: functionThatIsNotThere()" in said
    strict = run_mac(DATA / "gui" / "guitest", "shares", env={**how, "MACLAYER_LENIENT": "0"})
    assert strict.returncode != 0 and b"methodThatIsNotThere" in strict.stderr and b"missing: 1 0" not in strict.stdout


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_mouse_and_keys():
    out = gui_test("mouse", "clickat:60,160;dblclickat:70,170;drag:60,160,100,180;wheel:70,170,3;keys:aB;clickat:5,5")
    assert out == ["down 10,10 clicks 1", "up 10,10", "down 20,20 clicks 1", "up 20,20", "down 20,20 clicks 2",
                   "up 20,20", "down 10,10 clicks 1", "drag 18,14", "drag 26,18", "drag 34,22", "drag 42,26",
                   "drag 50,30", "up 50,30", "wheel", "key a code 0 shift 0", "key B code 11 shift 1"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_fonts():
    """Font families and styles by name, converted by the font manager; nil for one that does not exist."""
    assert gui_test("fonts", "wait:50;answer:Courier-Bold 18;key:cmd+i;key:cmd+i") == [
        "Menlo-Regular / Menlo / Menlo 13 fixed 1 traits 1024",
        "Menlo-BoldItalic / Menlo / Menlo Bold Italic 13 fixed 1 traits 1027",
        "TimesNewRomanPSMT / Times New Roman / Times New Roman 18 fixed 0 traits 0",
        "Helvetica-Oblique / Helvetica / Helvetica Oblique 15 fixed 0 traits 1",
        ".AppleSystemUIFont / .AppleSystemUIFont / System Font 13 fixed 0 traits 0",
        ".AppleSystemUIFontItalic / .AppleSystemUIFont / System Font Italic 13 fixed 0 traits 1",
        "Monaco / Monaco / Monaco 16 fixed 1 traits 1024", " /  /  0 fixed 0 traits 0", "families 1",
        "chosen Courier-Bold 18, selected Courier-Bold"]                      # (the second time it was cancelled)


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_bindings():
    """Observing (dependent keys, key paths, collections), an array controller with a table, a field and a
    checkbox bound to it, the user defaults, and a stack view's equal sizes."""
    assert gui_test("bound", "wait:200;clickat:100,149;keys:Bo;clickat:28,211;key:cmd+i;clickat:80,33;wait:50;key:cmd+i;"
                             "clickat:80,33;wait:50;key:cmd+i;clickat:80,80;wait:50;key:cmd+i") == [
        "full kind 1 Zed, Ann -> Zed, Anna",
        "boss.last kind 1 <null> -> Zed",
        "boss.last kind 1 Zed -> Zeta",
        "boss.last kind 1 Zeta -> Young",
        "boss.last kind 1 Young -> Yo",
        "people kind 2 at 2",
        "people kind 3 at 1",
        "people 2, last Xi, Cat",
        "start: rows 2 selected 0 name 'Ann' () whole 'Zed, Ann' check 1 1",
        "two: rows 2 selected 1 name '' (Multiple Values) whole 'Multiple Values' check 1 1",
        "added: rows 3 selected 2 name 'Bob' () whole 'Yo, Bob' check 0 1",
        "filtered: rows 1 selected 0 name 'Cat' () whole 'Xi, Cat' check 1 1",
        "removed: rows 2 selected 1 name 'Bob' () whole 'Yo, Bob' check 0 1",
        "pref '' none",
        "pref 'set'",
        "stack 100 110 220",
        "stack 155 165",
        "now: rows 2 selected 1 name 'BobBo' () whole 'Yo, Bob' check 1 1",
        "model Zed, Ann 1",
        "now: rows 2 selected 1 name 'BobBo' () whole 'Yo, BobBo' check 1 1",
        "model Zed, Ann 1",
        "now: rows 2 selected 0 name 'BobBo' () whole 'Yo, BobBo' check 1 1",
        "model Zed, Ann 1",
        "now: rows 2 selected 1 name 'Ann' () whole 'Zed, Ann' check 1 1",
        "model Zed, Ann 1"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_containers(tmp_path):
    """A split view (resizing, dragging the divider, collapsing), tabs and boxes."""
    from PIL import Image

    shot = tmp_path / "panes.png"
    assert gui_test("panes", "wait:200;drag:150,60,200,60;key:cmd+i;drag:200,60,20,60;key:cmd+i;drag:1,60,120,60;"
                             "clickat:125,146;clickat:160,146", shot) == [
        "start: left 100 right 101+299 collapsed 0",
        "resized: left 100 right 101+199 collapsed 0",
        "resized: left 150 right 151+149 collapsed 0",
        "resized: left 150 right 151+249 collapsed 0",
        "tab One, view in it 1",
        "content 10,33 220x124",
        "box holds 1",
        "resized: left 160 right 161+239 collapsed 0",
        "resized: left 170 right 171+229 collapsed 0",
        "resized: left 180 right 181+219 collapsed 0",
        "resized: left 190 right 191+209 collapsed 0",
        "resized: left 200 right 201+199 collapsed 0",
        "now: left 200 right 201+199 collapsed 0",
        "resized: left 164 right 165+235 collapsed 0",
        "resized: left 128 right 129+271 collapsed 0",
        "resized: left 92 right 93+307 collapsed 0",
        "resized: left 80 right 81+319 collapsed 0",
        "resized: left 80 right 1+399 collapsed 1",
        "now: left 80 right 1+399 collapsed 1",
        "resized: left 80 right 1+399 collapsed 1",
        "resized: left 80 right 81+319 collapsed 0",
        "resized: left 80 right 81+319 collapsed 0",
        "resized: left 95.2 right 96.2+303.8 collapsed 0",
        "resized: left 119 right 120+280 collapsed 0",
        "tab Two, view in it 1"]
    im = Image.open(shot).convert("RGB")
    assert im.getpixel((119, 80))[0] < 225 < im.getpixel((110, 80))[0]             # the divider
    assert im.getpixel((105, 178))[2] > 200 > im.getpixel((105, 178))[0]           # the chosen tab is blue
    assert im.getpixel((300, 305))[0] < 225                                        # the separator line


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_toolbar(tmp_path):
    """A toolbar above the content: its delegate's items, clicks, validation, a field in it, hiding it."""
    from PIL import Image

    shot = tmp_path / "tools.png"
    script = "wait:200;clickat:26,-36;clickat:68,-36;clickat:70,24;clickat:330,-36;keys:hey"
    out = ["pressed add", "below: content 300 items 4 field 120 at 272"]       # (trash is not valid after add)
    assert gui_test("tools", script, shot) == out
    im = Image.open(shot).convert("L")
    assert im.size == (400, 28 + 54 + 300)
    assert im.getpixel((26, 46)) < 90 < im.getpixel((20, 52))                  # the plus is drawn
    assert gui_test("tools", script + ";key:cmd+i", shot) == out + ["visible 0 first trash"]
    assert Image.open(shot).size == (400, 28 + 300)


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_drag_and_drop():
    """Pasteboards with several items, promises and old names; dragging a view's item, files from outside and
    a table's row."""
    assert gui_test("drops", "wait:200;drag:40,60,160,60;wait:200;drag:40,60,300,60;wait:200;"
                             "dropfiles:150,60,/etc/hosts|/etc/passwd;drag:60,170,60,218;wait:200") == [
        "items 2 string one url /tmp/two.txt",
        "available 1 0",
        "promise promised",
        "entered, mask 17, mine 1", "dropped 'a card'", "ended with 1",
        "entered, mask 17, mine 1", "exited", "ended with 0",
        "entered, mask 23, mine 0", "dropped 2 files, first hosts, old names 2",
        "row 0 to 3: green blue red"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_views_popovers_animations():
    """What views and their controllers hear when they come and go, in AppKit's order; a popover that is placed
    beside its view and closes with Escape; a view animation."""
    assert gui_test("tree", "wait:900;key:escape;wait:200") == [
        "will move into a view", "moved into a view", "will move to Tree", "moved to Tree",
        "will move to no window", "moved to no window", "will move into nothing", "moved into nothing",
        "loaded", "-- showing", "will appear", "appeared", "will disappear", "disappeared",
        "-- popover", "will appear", "appeared", "popover shown", "popover at 220,226 120x60 shown 1",
        "animated to 250, hidden 1", "popover asked", "will disappear", "disappeared", "popover closed"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_printing(tmp_path):
    """A text over several pages, a view with pages of its own, a cancelled job, CGPDFContext, a part of a view."""
    pypdf = pytest.importorskip("pypdf")
    r = run_mac(DATA / "gui" / "guitest", "printing", str(tmp_path), env={
        "MACLAYER_GUI": "image",
        "MACLAYER_GUI_SCRIPT": f"answer:{tmp_path}/text.pdf;answer:{tmp_path}/pages.pdf;wait:3000;quit"})
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == ["text 1", "turned 842 595", "pages 1", "cancelled 0"]

    def pages(name):
        doc = pypdf.PdfReader(tmp_path / name, strict=True)
        return [(tuple(int(v) for v in p.mediabox[2:]), p.extract_text().split("\n")) for p in doc.pages]
    text = pages("text.pdf")
    assert len(text) == 3 and all(size == (595, 842) and lines[0].startswith("A text") and lines[1] == f"Page {n} of 3"
                                  for n, (size, lines) in enumerate(text, 1))
    assert [t for _s, lines in text for t in lines[2:] if t.strip()] == [f"line {i}." for i in range(1, 101)]
    assert pages("pages.pdf") == [((842, 595), ["border", f"own {n} at {100 * n - 100}"]) for n in (1, 2, 3)]
    assert [size for size, _l in pages("cg.pdf")] == [(300, 200)] * 2
    assert pages("part.pdf")[0][1][:2] == ["line 1.", "line 2."]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_layers(tmp_path):
    """Views with layers, a layer tree of the program's own; the label under the view with one has a layer too."""
    shot = tmp_path / "layers.png"
    assert gui_test("layers", f"wait:100;shot:{shot};click:Press;wait:600;shot:{shot}") == [
        "layer 0", "label's 1", "updateLayer", "drawn 100x30", "moved to 330"]
    from PIL import Image

    img = Image.open(shot).convert("RGB")
    for at, want in (((100, 100), (230, 242, 255)), ((212, 60), (236, 236, 236)), ((292, 147), (255, 247, 224)),
                     ((330, 285), (0, 153, 76)), ((50, 285), (236, 236, 236)), ((280, 238), (255, 255, 0))):
        assert max(abs(a - b) for a, b in zip(img.getpixel(at), want)) < 4, (at, img.getpixel(at))


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_alerts():
    """An alert with a view of the program's and a checkbox is a panel; one as a sheet; one of text alone is the host's dialog."""
    assert gui_test("alerts", "wait:800;keys:Second;click:Always do this;click:Rename;wait:300;answer:No;click:Cancel;wait:300") == [
        "answered 1000 name Second always 1", "sheet 1001", "plain 1001"]


def test_gui_sounds():
    assert gui_test("sounds", "wait:15000") == [
        "found 1 same 1 none 1", "play 1 again 0 playing 1 volume 0.5", "in the middle 1", "finished 1 playing 0",
        "still 1", "finished 0 playing 0"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_scroll_view_as_wide_as_its_contents():
    """TextMate's margin of line numbers: the clip view follows its scroll view, a new intrinsic size is laid out."""
    pytest.importorskip("kiwisolver")
    assert gui_test("margin", "wait:900") == ["margin 42 clip 42 left 42 right 43+357", "margin 60 clip 60 left 60 right 61+339"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_predicate_editor():
    """Rows from a predicate, menus merged from several templates, typing a number, adding and removing."""
    assert gui_test("predicates", "wait:200;select:genre;wait:100;select:jazz;wait:100;select:is not;wait:100;"
                                  "dblclickat:290,87;keys:2005;key:return;wait:100;select:Any;wait:100;"
                                  "clickat:382,38;wait:100;clickat:358,112") == [
        '5 rows: name CONTAINS[c] "love" AND (year > 1990 OR genre == "jazz")',
        'now genre == "rock" AND (year > 1990 OR genre == "jazz")',
        'now genre == "jazz" AND (year > 1990 OR genre == "jazz")',
        'now genre != "jazz" AND (year > 1990 OR genre == "jazz")',
        'now genre != "jazz" AND (year > 2005 OR genre == "jazz")',
        'now genre != "jazz" OR (year > 2005 OR genre == "jazz")',
        'now genre != "jazz" OR name CONTAINS[c] "" OR (year > 2005 OR genre == "jazz")',
        'now genre != "jazz" OR name CONTAINS[c] "" OR (genre == "jazz")']


@pytest.mark.skipif(not HAVE_PIL or not HAVE_PDF, reason="needs Pillow and pypdfium2")
def test_gui_bitmaps():
    """NSBitmapImageRep over memory the program writes, drawing into one, PNG and TIFF, a view's picture, PDF."""
    assert gui_test("bitmaps", "wait:200") == [
        "20 x 10, row 80, pixel 32, samples 4, alpha 1",
        "by hand 200 100 50 255, set 0 0 255 255, empty 0 0 0 0, blue byte 255",
        "drawn below 255 0 0 255, above 0 0 0 0, kept 200 100 50 255, in the buffer 255",
        "png 1, again 20 x 10, 255 0 0 255",
        "image has 1, as tiff 255 0 0 255",
        "view 20 x 20: 0 255 0 255 and 0 0 0 0",
        "pdf 20 x 20, green on the left 1"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_documents(tmp_path):
    """NSDocument: the undo manager marks it as edited, AppKit's chain of messages saves it, attributes of the
    file stay, and closing asks about unsaved changes."""
    out = gui_test("letters", "answer:Cancel;answer:Save;wait:1500", cwd=tmp_path)
    kept = "4 'kept'" if sys.platform.startswith(("linux", "win")) else out[7].split("attribute ")[1].split(",")[0]
    assert out == [
        "opened: 'one' edited 0", "changed: 'two' edited 1", "undone: 'one' edited 0", "redone: 'two' edited 1",
        "data of public.plain-text", "written letter.txt 1", "saved: 'two' edited 0",
        f"file has 'two', attribute {kept}, missing -1", "changed again: 'three' edited 1",
        "visible 1",                                       # Cancel
        "data of public.plain-text", "written letter.txt 1", "visible 0, file has 'three'"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_drawing(tmp_path):
    """Bezier paths, clips, gradients, shadows, transforms, bitmaps, images and CoreText."""
    from PIL import Image

    shot = tmp_path / "drawing.png"
    assert [re.sub("^(frame lines 3 all) 1", r"\1 0", line) for line in gui_test("drawing", "wait:300", shot)] == [   # (up to the font)
        "path 2 of 3 at 30,50 control 70,50",
        "bounds 50 40 control 60 40",
        "inside 1 0",
        "reversed from 30,50",
        "corner 15,0,0,15 clipped 0,0,15,15 empty 0,0,0,0",
        "color back 15,0,0,15",
        "appkit 0,15,0,15 context 0",
        "turned over 15,0,0,15 15,0,0,15",
        "runs 3 glyphs 4 at 6 last 9",
        "index 6 16 in order 1",
        "break 6",
        "flipped 0 ctm 1 clip 400,300",
        "drawn 1",
        "frame lines 3 all 0",
        "flipped 0 ctm 1 clip 400,300",
        "drawn 1",
        "frame lines 3 all 0"]
    im = Image.open(shot).convert("RGB")

    def at(x, y, want):
        got = im.getpixel((x, y))
        assert all(abs(a - b) < 12 for a, b in zip(got, want)), (x, y, got, want)
    white, blue = (255, 255, 255), (26, 128, 230)
    at(60, 90, (230, 51, 77))                                        # inside the heart
    at(130, 95, blue), at(155, 95, white)                            # the ring and its hole
    at(212, 60, white), at(250, 65, (175, 22, 121)), at(250, 120, (255, 223, 0))      # clipped, yellow at the bottom
    at(335, 80, (246, 249, 251)), at(312, 60, white)                 # the ball: lit from the upper left
    at(82, 190, (197, 197, 197)), at(140, 193, (230, 153, 26))       # the shadow; the turned square
    at(220, 200, (51, 51, 204)), at(220, 178, (204, 204, 51)), at(270, 190, (153, 153, 230))      # the images
    at(320, 190, (204, 26, 128)), at(302, 170, white)
    at(205, 308, (229, 0, 26)), at(245, 268, (25, 0, 230)), at(290, 288, white)
    at(333, 290, (18, 237, 128)), at(377, 290, (242, 13, 128)), at(323, 290, white)


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_text_view():
    """Typing, undo and redo, what a delegate refuses, moving by words and lines, cut and paste, the mouse."""
    out = gui_test("editor", "keys:Hi;key:cmd+i;key:cmd+z;key:cmd+i;key:cmd+shift+z;key:cmd+z;keys:#;key:escape;"
                             "key:down;key:end;key:alt+shift+left;key:cmd+i;key:cmd+x;key:cmd+v;key:cmd+v;key:cmd+i;"
                             "dblclickat:60,40;key:cmd+i;drag:30,30,120,50;key:cmd+i")
    assert out[:6] == ["font kept, length 89, container 345", "line 0 at 0+40", "line 1 at 40+32", "line 2 at 72+12",
                       "line 3 at 84+5", "begin"]
    first = "The quick brown fox jumps over the lazy dog, and then it does so again."
    more = first.replace("lazy", "lazy lazy")
    assert out[6:] == [x for a, b in (("2+0 changes 2", "Hi" + first), ("0+0 changes 3", first), (0, "escape"),
                                      ("35+5 changes 5", first), ("45+0 changes 8", more), ("44+1 changes 8", more),
                                      ("1+51 changes 8", more))
                       for x in ([f'{a} "{b}', "Second line", 'Third"'] if a else [b])]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_rich_text():
    """Text from HTML in a text storage with a delegate, to RTF and back, a link, and measured and drawn strings."""
    out = gui_test("rich", "wait:100;clicktext:link")
    out[-1] = re.sub("at (46|47|48|49|50)$", "at 46", out[-1])          # (which of its letters: up to the font)
    assert out == [
        "edited 3 0+83 by 83", "edited 3 0+17 by 2", "A title", "Some bold, italic and red text with a link.",
        "\t•\tFirst thing", "\t•\tSecond thing()", "", "rtf same text 1", "one line 1, wrapped 1",
        "link https://example.org/ at 46"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_scroll_views():
    """Scrolling by program, wheel and scroller; clicks land where the scrolled document says."""
    out = gui_test("scroll", "clickat:50,100;wheel:100,150,-3;clickat:50,100;drag:312,110,312,150")
    assert out[:7] == ["content 283x183 knob 0.183", "at 0,367 283x183 bar 0.45", "at 40,817 283x183 bar 1.00",
                       "at 0,0 283x183 bar 0.00", "hit 29,19", "at 0,48 283x183 bar 0.06", "hit 29,67"]
    assert out[-1] == "at 0,267 283x183 bar 0.33"


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_view_based_table(tmp_path):
    out = gui_test("table", "wait:200;clickat:60,100;clickat:60,140;key:down;key:shift+down;clickat:60,60;"
                            "dblclickat:260,200;wheel:100,150,-30;menu:About;clickat:300,50;clickat:300,50",
                   shot=tmp_path / "table.png")
    assert out == ["selected 1: 1-1", "selected 1: 2-2", "sort name 1 first Person 00 of 1", "selected 1: 6-6",
                   "open Person 06 column 1", "rows 21+11, few cells made: 1", "sort age 1 first Person 00 of 2",
                   "sort age 0 first Person 27 of 2"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_cell_based_table(tmp_path):
    """Checkbox cells, a program's own cell class drawing in green, and editing in place."""
    from PIL import Image

    shot = tmp_path / "cells.png"
    out = gui_test("cells", "wait:200;clickat:35,75;clickat:80,75;dblclickat:80,95;keys:gamma;key:return", shot)
    assert out == ["selected 0", "set on 0 to 0", "selected 1", "set name 1 to gamma"]
    assert Image.open(shot).convert("RGB").getpixel((290, 139)) == (102, 204, 102)


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_outline_view():
    out = gui_test("outline", "wait:200;clickat:60,50;key:down;key:down;key:right;key:down;clickat:46,87;"
                              "clickat:31,49;key:down")
    assert out == ["expanded fruit rows 5", "rows 5 level 1", "selected 0 fruit", "selected 1 apple",
                   "selected 2 berry", "expanded berry rows 7", "selected 3 blue", "selected -1 -",
                   "collapsed berry rows 5", "collapsed fruit rows 3", "selected 0 fruit"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_collection_view():
    """NSCollectionView: items that flow in sections with headers, chosen by mouse and keys (one refuses), changed in a batch, 200 of
    them scrolled through with few views, and then a layout of the program's own."""
    out = gui_test("grid", "wait:300;clickat:20,40;key:right;clickat:120,85;key:shift+right;click:Change;wait:100;click:End;wait:200;"
                           "click:Ring;wait:200")
    flows, changed = out[0].split("; "), out[9].split("; ")
    assert flows[:9] == ["flows: a 10,25", "b 105,25", "c 200,25", "no 295,25", "e 10,75", "f 105,75", "g 200,75", "m0 10,145", "m1 105,145"]
    assert re.fullmatch("content 2640 of 38[0-9] wide", out[1])
    assert out[2:9] == ["at 200,30: 0.2, between: 0", "chosen 0.0", "let go 0.0", "chosen 0.1", "let go 0.1", "chosen 0.5", "chosen 0.6"]
    assert changed[:7] == ["changed 1: a 10,25", "c 105,25", "no 200,25", "new 295,25", "e 10,75", "f* 105,75", "g* 200,75"]
    assert out[10:] == ["still chosen 0.5 0.6", "the end: m199, few tiles made: 1, a at the top: 0",
                        "ring: a 0,0; c 20,10; no 40,20; m0 0,100; m1 20,110; m2 40,120"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_file_panels(tmp_path):
    """NSOpenPanel and NSSavePanel: cancelled, several files, the extension added, and as a sheet."""
    a, b, notes = tmp_path / "a.txt", tmp_path / "b.png", tmp_path / "notes"
    out = gui_test("panels", f"click:Open;answer:{a}|{b};click:Open;answer:{notes};click:Save;"
                             f"answer:{tmp_path};click:Sheet;wait:200")
    out = [s for s in out if not s.startswith("[")]
    a, b, notes, folder = (guest_path_str(p) for p in (a, b, notes, tmp_path))
    assert out == ["defaults 0 0", "open 0: ", "defaults 0 0", f"open 1: {a} {b} ", f"save 1: {notes}.md notes.md",
                   "sheet begun", f"sheet 1: {folder}"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_web_view():
    """A WKWebView: HTML text, its delegate, a link, back, and the error JavaScript answers with."""
    out = gui_test("web", "wait:300;clickat:27,83;wait:300;click:Back;wait:300")
    assert out == ["decide https://exam type -1", "finished One back 0", "script  WKErrorDomain 4",
                   "decide data:text/ht type 0", "finished Two back 1",
                   "decide https://exam type 2", "finished One back 0", "script  WKErrorDomain 4"]


@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_gui_web_site(tmp_path):
    """What observers of a web view hear, its history, a scheme of the program's own, a server's answers, a download, cookies."""
    import http.server
    import threading

    class Server(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            page = self.path == "/"
            body = b"<title>Served</title><p>From a server</p>" if page else b"\0\1\2"
            self.send_response(200)
            self.send_header("content-type", "text/html" if page else "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            if page:
                self.send_header("Set-Cookie", "taste=sweet")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        r = run_mac(DATA / "gui" / "guitest", "site", f"http://127.0.0.1:{server.server_port}/", str(tmp_path),
                    env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": "wait:3000;quit"})
    finally:
        server.shutdown()
    assert r.returncode == 0, r.stderr.decode()
    mine = ["loading is 1", "asked for mine://home/start", "answer text/html can show 1", "canGoBack is 0", "title is Mine", "loading is 0"]
    assert r.stdout.decode().splitlines() == [
        *mine, "at Mine back 0  forward 0 ", "loading is 1", "answer text/html can show 1", "canGoBack is 1", "title is Served", "loading is 0",
        "at Served back 1 Mine forward 0 ", *mine, "at Mine back 0  forward 1 Served", "loading is 1",
        "answer application/octet-stream can show 0", "loading is 0", "failed WebKitErrorDomain 102", "file file.bin", "cookie taste is sweet"]
    assert (tmp_path / "file.bin").read_bytes() == b"\0\1\2"


@needs_unicorn
def test_directory_walks_and_names(tmp_path):
    for folder in ("a/deep", "skipped", "empty"):
        (tmp_path / folder).mkdir(parents=True)
    for name in ("a/one", "a/deep/two", "skipped/no", "z"):
        (tmp_path / name).write_text("x")
    r = run_mac(DATA / "filetest", str(tmp_path))
    assert r.returncode == 0, r.stderr.decode()
    # info (1 a folder, 6 leaving it, 8 a file), level, name, what the program noted when it came in
    assert r.stdout.decode().splitlines() == [
        "1 0 root 0", "1 1 a 0", "1 2 deep 0", "8 3 two 0", "6 2 deep 9", "8 2 one 0", "6 1 a 8", "1 1 empty 0",
        "6 1 empty 8", "1 1 skipped 0", "6 1 skipped 8", "8 1 z 0", "6 0 root 7",
        "sorted: z skipped no empty a one deep two", "children: a empty skipped z", "tcp TCP 6", "http 80 tcp", "9 1",
        "124-1-29 13:5:9 [ rest]", "a448017aaf21d8525fc10ae87aa6729d 1152921504606846976", "0 lo0 loopback"]


@needs_unicorn
def test_streams_messages_events_and_launch_services(tmp_path):
    r = run_mac(DATA / "servicestest", str(tmp_path))
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "open 1 wrote 13", "5 hello, then 8, then 0", "client one event 1", "client one read 13", "client one event 16",
        "complete 0 1 206 7 [HTTP/1.1 206 Partial Content]", "list 2: 0 1 17 4, missing -1701, coerced 0 1",
        "2 3 4 5 6 7 1", "info 0 1 txt, Plain Text Document"]
    assert (tmp_path / "note.txt").read_bytes() == b"hello streams"


@needs_unicorn
def test_javascriptcore():
    """Scripts, values both ways, blocks and JSExport objects as functions, exceptions, the C interface."""
    r = run_mac(DATA / "foundation" / "jstest")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "é 1,4,9 0.25", "1 two <null> 1 2.5, {", "    a = 1;", "}", "v3 hey!3 (3)", "42 Rex wuff",
        "a point; 4; 9; hello you, x now 4, same 1", "exception: ReferenceError: nothing is not defined",
        "handler: RangeError: too far", "undefined 1, still works 2",
        '{"sum":6.5,"re":"a<1>b<22>","big":"1180591620717411303424"} 0']


@needs_unicorn
@pytest.mark.parametrize("compiled", [True, False])
def test_shared_collections(compiled):
    """Random changes to collections by compiled code and by Python in turn, against a model; and the same with Python alone."""
    r = run_mac(DATA / "foundation" / "sharedtest", *([] if compiled else ["short"]), env={} if compiled else {"MACLAYER_NO_FAST_SEND": "1"})
    assert r.returncode == 0, r.stderr.decode()
    first = ["array: 1342, 30 50 40 90 30 0 50 40", "tables: 153 67 139"] if compiled else ["array: 1225, 30 30 50 30 50 0 50 40", "tables: 122 10 74"]
    assert r.stdout.decode().splitlines() == first + ["keys are copied: 1 0", "containers as elements: 2 1 0", "0 wrong"]


@needs_unicorn
@pytest.mark.skipif(not HAVE_PIL, reason="needs Pillow")
def test_core_image():
    """Colours, pictures (cropped, moved, over one another, without end) and filters, by the pixels they give."""
    r = run_mac(DATA / "foundation" / "citest")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == (DATA / "foundation" / "citest.txt").read_text().splitlines()


def test_qr_code():
    """Version 1, level M, as another encoder gives it (compared for 32 codes of all levels and sizes when this was written)."""
    from maclayer.macrun.qrcode import encode

    rows = ["".join("#" if d else "." for d in row) for row in encode(b"HELLO", "M")]
    assert len(rows) == 21 and rows[0][:7] == rows[6][:7] == rows[0][-7:] == "#######" and rows[3][:7] == "#.###.#"
    assert len(encode(b"x" * 900, "L")) == 101


@needs_unicorn
@pytest.mark.skipif(os.name == "nt", reason="the host's pseudo-terminals")
def test_terminals(tmp_path):
    """Pseudo-terminals with a child in a session of its own, their settings and sizes; files sent through sockets; locks; stops."""
    r = run_mac(DATA / "ptytest", cwd=tmp_path)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "openpty: 0 1 1 same name", "size: 100x30", "through it: 5 13", "by name: 1 1", "closed: 0", "ptmx: 1 0 0 1",
        "child: tty 111 leader 1 front 1 name 1 size 80x24", "hello", "child: read 6: hello",
        "child: canonical 1 echo 1 signals 1 eof 4 intr 3 erase 127", "child: raw 0 0 min 1", "child: key 1 113", "child: now 132x24",
        "child's status: 3", "sent: 1 got: 1 x, a new descriptor 1", "the pipe says: by another way",
        "a child sent: y, from the child 4", "locks: 1 -1 35 0 -1 35 0",
        "stopped: 127 17, then ended: 5"]


@needs_unicorn
def test_a_thousand_threads(tmp_path):
    """Threads that are over give their place to new ones, and let go of what they kept."""
    r = run_mac(DATA / "manythreads")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode() == "1000 5000\n"


@needs_unicorn
@pytest.mark.parametrize("blocks", ["", "61", "997"])
def test_turns_of_threads(blocks):
    """Threads that call nothing, instructions that must not run twice, code changed while it is used, the allocator, locks."""
    r = run_mac(DATA / "turntest", env={"MACRUN_SLICE": blocks} if blocks else None)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "chased: 0 bad, all had turns", "added: 3600000", "guarded: 80000, free again: 0", "made code: 19983",
        "allocator: 0 wrong, posix_memalign 22 22"]


@needs_unicorn
def test_mach_ports():
    r = run_mac(DATA / "porttest")
    assert r.returncode == 0, r.stderr.decode()
    lines = r.stdout.decode().splitlines()
    assert lines[0] == "made 0, different 1" and lines[1] == "worker 0: 1 one from a"
    assert sorted(lines[2:4]) == ["worker 0: 2 two from b", "worker 0: 3 three from a"]
    assert lines[4:] == ["nothing 10004003, nobody 10000003", "full 0 10000004", "small 10004004", "quiet 0",
                         "queue 1: 9 for the queue, 64 bytes, mine 77", "gone 10000003"]


@needs_unicorn
@pytest.mark.parametrize("how", ["read", "write"])
def test_a_fault_far_away(how):
    """Memory that is not there, where no hook looks: still told with its address and the callers."""
    r = run_mac(DATA / "turntest", how)
    assert r.returncode != 0 and r.stdout == b"about to\n"
    assert b"invalid memory access at 0x5550000000" in r.stderr and b"_main" in r.stderr, r.stderr.decode()


@needs_unicorn
def test_what_a_shell_does(tmp_path):
    """Children with signal handlers of their own, news of their ends, device files, names of locales."""
    r = run_mac(DATA / "shelltest", cwd=tmp_path)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == ["told 1, status 5", "told 2, status 6", "devices: 3 2 00 1 0", "locale: C de_DE.UTF-8 C/"
                                              "de_DE.UTF-8/C/C/C/C UTF-8 4"]


@needs_unicorn
def test_event_sources(tmp_path):
    """Dispatch sources of every kind, poll's waiting, Core Foundation's file descriptors and sockets."""
    r = run_mac(DATA / "foundation" / "sourcetest", cwd=tmp_path)
    assert r.returncode == 0, r.stderr.decode()
    lines = r.stdout.decode().splitlines()
    assert [n.strip() for n in lines] == [
        "read: 3 3 one", "read: 5 5 three", "read: 0 0", "cancelled", "process: 80000000 7 1", "signal: 1", "file: written longer",
        "file: deleted", "sum: 60", "poll: 0 after its time 1", "poll: 1 1", "descriptor: 1 first with its info",
        "descriptor: 1 second with its info", "the loop was stopped: 1", "accepted: 1, address of 16 bytes", "data: hello",
        "data: (the end)"]


@needs_unicorn
def test_odds_and_ends(tmp_path):
    """Copies through -copyWithZone:, containers of containers, terminfo, processes, glob, media times, pixel buffers."""
    for name in ("glob-a1.txt", "glob-b.txt"):
        (tmp_path / name).touch()
    r = run_mac(DATA / "foundation" / "oddstest", cwd=tmp_path)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "copies: 1 1 2", "sets: 1 1 0", "lists: 1 0", "json: 2", "plist: 1 A", "subclasses: 1 2 two 6",
        "terminfo: 0 1 colors 256 am 1 up ESCOA none 1 nothing 1", "unknown terminal: -1 0", "processes: 136 1 1 oddstest 1",
        "sysctl: 0 648 1 1 oddstest", "glob: 0 2 glob-b.txt glob-a1.txt 1", "no match: -3", "sorted: 9 7 5 3 1",
        "times: 7/12 -0.9167 21/1000 1 1", "invalid: 0 583", "pixels: 1 2 5", "block: 11 0 data", "clusters: 1+2 3+5",
        "disk: disk3s1 apfs 1 1", "entities: <b> AB &none;"]


@needs_unicorn
def test_swift_combine():
    """Combine in a compiled Swift program: subjects, operators, @Published, schedulers, and Foundation's publishers."""
    r = run_mac(DATA / "swift" / "Streams")
    assert r.returncode == 0, r.stderr.decode()
    out = r.stdout.decode().splitlines()
    assert out[:16] == ["scan n2", "scan n2n4", "scan n2n4n6", "scan n2n4n6n10", "latest 30", "latest 40", "ended failure(Streams.Trouble.some)",
                        'names ["a", "b", "c"]', "changes 5", "sorted [1, 2, 3]", 'zip ["a1", "b2"]', "notified 7", "size 1", "size 9",
                        'json ["a": [1, 2]]', "caught 1"]
    assert sorted(out[16:]) == ["calm 2", "done", "future true", "later 5", "ticks 3 true"]


@needs_unicorn
def test_swift_formats():
    """Foundation's newer half: attributed strings, Markdown, and the styles for numbers, dates, spans of time and lists."""
    r = run_mac(DATA / "swift" / "Formats")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode() == (DATA / "swift" / "Formats.txt").read_text("utf-8")


@needs_unicorn
def test_swiftui_program():
    """A compiled SwiftUI program: its views are laid out and drawn, and a button changes its state."""
    r = run_mac(DATA / "swift" / "Hello", env={"MACLAYER_GUI": "image",
                "MACLAYER_GUI_SCRIPT": "texts;clicktext:More;clicktext:More;clicktext:Less;clicktext:More;wait:100;texts;quit"})
    assert r.returncode == 0, r.stderr.decode()
    before, after = [re.findall(r"^  .* '(.*)'$", part, re.M) for part in r.stderr.decode().split("[gui] texts")[1:]]
    assert before == ["Hello from SwiftUI", "Pressed 0 times", "More", "Less"]
    assert after == ["Hello from SwiftUI", "Pressed 2 times", "More", "Less"]


@needs_unicorn
def test_swiftui_scenes():
    """Windows, menus, shortcuts and the settings of a SwiftUI program."""
    script = ("wait:300;clicktext:Actions;menu:First;clicktext:Actions;menu:Second;clicktext:Actions;menu:Deep;rightclickat:150,100;menu:Context;"
              "key:cmd+k;key:cmd+shift+k;key:return;menu:Open Something…;key:cmd+n;key:cmd+,;texts;key:cmd+w;key:cmd+w;key:cmd+w;quit")
    r = run_mac(DATA / "swift" / "Scenes", env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": script})
    assert r.returncode == 0, r.stderr.decode()
    said = [line for line in (r.stdout + r.stderr).decode().splitlines() if re.fullmatch("[a-z]+", line)]
    assert said == ["first", "second", "deep", "context", "shout", "whisper", "enter", "open"]
    assert "'The settings'" in r.stderr.decode()


def gallery(page, script, tmp_path):
    """The texts a page of the gallery of SwiftUI's controls shows at each "texts", and its picture."""
    picture = tmp_path / "page.png"
    r = run_mac(DATA / "swift" / "Gallery", page, env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": f"wait:300;{script};shot:{picture};quit"})
    assert r.returncode == 0, r.stderr.decode()
    shown = [re.findall(r"^ .*? '(.*)'$", part, re.M) for part in r.stderr.decode().split("[gui] texts")[1:]]
    return shown, picture


@needs_unicorn
def test_swiftui_lists_and_navigation(tmp_path):
    (letter, other), _picture = gallery("sidebar", "clicktext:Letter 2;wait:200;texts;clicktext:Drafts;wait:200;texts", tmp_path)
    assert letter == ["Reading letter 2", "Mail", "Inbox", "3", "Drafts", "Sent", "Search"]
    assert "Drafts" in other
    (rows,), _picture = gallery("table", "clicktext:Ada;wait:100;clicktext:Name;wait:200;texts", tmp_path)
    assert rows == ["Name", "Age", "Grace", "85", "Alan", "41", "Ada", "36", "Chosen: 2"]           # sorted by a click, still chosen
    (lines,), _picture = gallery("reading", "clicktext:Far;wait:400;texts", tmp_path)
    assert "Line number 900" in lines and "Line number 0" not in lines and len(lines) < 20          # only the rows in sight exist


@needs_unicorn
def test_swiftui_controls(tmp_path):
    (texts,), _picture = gallery("controls", "clicktext:Checkbox;clicktext:cherry;wait:200;texts", tmp_path)
    assert texts[-1] == "false false cherry 3 Ada" and "40%" in texts
    (second, first), _picture = gallery("tabs", "clicktext:Other;wait:200;texts;clicktext:General;wait:200;texts", tmp_path)
    assert second == ["Second page", "General", "Other"] and {"Remember", "Red", "1.0"} <= set(first)
    (count,), _picture = gallery("watching", "clicktext:Add;clicktext:Add;wait:100;texts", tmp_path)
    assert count[0] == "Count 2"
    (days,), _picture = gallery("values", "clicktext:20;wait:200;texts", tmp_path)
    assert "11/20/2023" in "".join(days) and "November 2023" in days


@needs_unicorn
def test_swiftui_drawing(tmp_path):
    from PIL import Image

    _texts, picture = gallery("canvas", "texts", tmp_path)
    img = Image.open(picture).convert("RGB")
    colors = {c for _n, c in img.getcolors(1 << 20)}
    assert (0, 122, 255) in colors and (52, 199, 89) in colors                                       # the line, the diamond
    (texts,), _picture = gallery("drawing", "texts", tmp_path)
    assert "Bold italic code link" in texts and "scaled" in texts


@needs_unicorn
def test_swift_services():
    """What programs of today use of Foundation, Network, CryptoKit and os."""
    r = run_mac(DATA / "swift" / "Services")
    assert r.returncode == 0, r.stderr.decode()
    said = r.stdout.decode().splitlines()
    assert said[:11] == ['lines ["one", "two", "thrée", "last"]', "bytes 1956 19", "url /a b/c example.com q=1 /a%20b/c/d/e q=1&x=y",
                         "keys typed number typed", "order true true", "notes 6", "sealed secret", "marks false", "cookies theme=dark; id=7 0",
                         "guide (0.0, 90.0, 120.0, 10.0) (120.0, 0.0, 180.0, 90.0)", "client preparing"]
    assert sorted(said[11:]) == sorted(["client ready", "sent true", "client got echo hello", "server sees the end", "client cancelled"])


@needs_unicorn
def test_swiftui_masks(tmp_path):
    """Seen through a column of clear, a gradient and black: drawn views, one of AppKit's; and through a circle."""
    from PIL import Image

    _texts, picture = gallery("masks", "texts", tmp_path)
    img = Image.open(picture).convert("RGB")
    top = img.height - 200
    for x, color in ((50, (255, 59, 48)), (150, (0, 0, 255)), (380, (255, 149, 0))):
        assert img.getpixel((x, top + 10)) == (255, 255, 255) and img.getpixel((x, top + 100)) == color
        half = img.getpixel((x, top + 40))
        assert all(min(c, 255) - 6 <= h <= 255 for c, h in zip(color, half)) and half not in (color, (255, 255, 255))
    assert img.getpixel((205, top + 5)) == (255, 255, 255) and img.getpixel((250, top + 100)) == (52, 199, 89)


@needs_unicorn
def test_swiftui_styles(tmp_path):
    """Shadows of shapes and of fills, materials, text and a picture in gradients, dates and ranges of dates."""
    from PIL import Image

    (texts,), picture = gallery("styles", "texts", tmp_path)
    for words in ("March 8, 2023", "8:26 PM", "8:26\N{EN DASH}9:56 PM", "2 hr, 0 min", "+1 day"):
        assert words in texts, texts
    assert any(f"1:01:0{n}" in texts for n in range(1, 10)) and any(f"2:0{n}" in texts for n in range(6)), texts
    img = Image.open(picture).convert("RGB")
    ground = img.getpixel((5, img.height - 5))
    top = img.height - 520
    assert img.getpixel((84, top + 74)) == (255, 255, 255)
    assert all(sum(img.getpixel(at)) < sum(ground) - 60 for at in ((84, top + 107), (252, top + 106)))       # below two of them
    word = [img.getpixel((x, y)) for x in range(160, 260) for y in range(top + 205, top + 240)]
    left, right = word[:35 * 20], word[-35 * 20:]
    assert any(r > 200 and b < 110 for r, _g, b in left) and any(b > 200 and r < 90 for r, _g, b in right)
    assert not any(b > 200 and r < 90 for r, _g, b in left) and not any(r > 200 and b < 110 for r, _g, b in right)


@needs_unicorn
def test_swiftui_shapes_and_links(tmp_path):
    """Paths joined, cut and subtracted; a link in text opens where the program says."""
    from PIL import Image

    (texts,), picture = gallery("shapes", "clicktext:the manual;wait:200;texts", tmp_path)
    assert "opened https://example.com/manual" in texts
    img = Image.open(picture).convert("RGB")
    white, top = (255, 255, 255), img.height - 320
    joined, common, without = ([img.getpixel((x0 + x, top + y)) for x, y in ((25, 45), (65, 75), (95, 100), (95, 45))] for x0 in (10, 120, 230))
    assert joined[3] == common[0] == common[2] == without[1] == without[2] == white
    assert white not in joined[:3] and common[1] != white and without[0] != white


def test_shapes_put_together():
    """The outlines of random shapes hold the points they should, for each way of putting two together."""
    import math
    import random

    from maclayer.macrun.pathops import KEEP, combined, components, of_line

    def turns(loops, x, y):
        return sum((1 if by > ay else -1) for pts in loops for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1])
                   if (ay <= y) != (by <= y) and ax + (y - ay) * (bx - ax) / (by - ay) > x)
    rnd = random.Random(7)
    for i in range(12):
        if i % 2:                                              # corners on whole numbers: many lie on the other's lines
            a, b = ([(rnd.randint(0, 8), rnd.randint(0, 8)) for _ in range(6)] for _ in range(2))
        else:
            a = [(rnd.uniform(0, 20), rnd.uniform(0, 20)) for _ in range(rnd.randint(3, 9))]
            b = [(10 + 6 * math.cos(t * math.tau / 40), 10 + 6 * math.sin(t * math.tau / 40)) for t in range(40)]
        for even_odd in (False, True):
            for keep in KEEP.values():
                out = combined([(a, True)], [(b, True)], keep, even_odd)
                for _ in range(20):
                    x, y = rnd.uniform(0, 20), rnd.uniform(0, 20)
                    inside = [bool(n & 1 if even_odd else n) for n in (turns([a], x, y), turns([b], x, y))]
                    assert turns(out, x, y) == int(keep(*inside)), (a, b, x, y)
    box = [([(0, 0), (10, 0), (10, 10), (0, 10)], True)]
    assert of_line([([(-5, 5), (15, 5)], False)], box, True) == [[(0, 5), (10, 5)]]
    ring = combined(box, [([(2, 2), (5, 2), (5, 5), (2, 5)], True)], KEEP["Subtracting"])
    assert [len(shape) for shape in components(ring + [[(20.0, 0.0), (30.0, 0.0), (30.0, 9.0)]])] in ([1, 2], [2, 1])


@needs_unicorn
def test_a_plain_field_in_swiftui(tmp_path):
    """It is one line high, and stays without frame and ground while it is edited."""
    from PIL import Image

    (texts,), picture = gallery("hosted", "clickat:80,15;wait:200;keys:ab;wait:200;texts", tmp_path)
    assert "queryab" in texts
    img = Image.open(picture).convert("RGB")
    top = img.height - 400
    ground = img.getpixel((3, top + 3))
    assert all(img.getpixel((200, top + y)) == ground for y in range(32)) and img.getpixel((200, top + 32)) != ground


def test_seasons_of_systems():
    """What a program asks when it wants to know whether it was built for macOS 14 "or the like"."""
    from maclayer.macrun.darwin import season

    assert season(0x0A0E00) == 0 and season(0x0D0500) < 0x07E70901 <= season(0x0E0000) < 0x07E80000 == season(0x0F0000)
    assert season(0x1A0500) == 0x07E90500 and season(0x1B0200) == 0x07EA0200


@needs_unicorn
def test_paint_mixes_with_what_is_there(tmp_path):
    """Compositing operations and blend modes, transparency layers, pictures over clear pixels; and in a window only a view's own drawing."""
    from PIL import Image

    program = DATA / "swift" / "Mixing"
    r = run_mac(program)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == (DATA / "swift" / "Mixing.txt").read_text().splitlines()
    picture = tmp_path / "window.png"
    r = run_mac(program, "window", env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT": f"wait:200;shot:{picture};quit"})
    assert r.returncode == 0, r.stderr.decode()
    img = Image.open(picture).convert("RGB")
    top, yellow = img.height - 100, (255, 255, 0)
    assert [img.getpixel((x, top + y)) for x, y in ((20, 40), (75, 40), (75, 90), (130, 40))] == [yellow, (255, 0, 0), yellow, yellow]


@needs_unicorn
def test_apps_by_name_and_from_archives(tmp_path, monkeypatch):
    """cask:<name>: looked up in Homebrew's catalogue, downloaded (its checksum compared), unpacked; and an app in a .zip."""
    import hashlib
    import json
    import shutil

    import maclayer.download as download
    from maclayer.macrun.cli import resolve_program
    from maclayer.util import MacLayerError

    monkeypatch.setenv("MACLAYER_CACHE", str(tmp_path / "cache"))
    monkeypatch.delenv("MACLAYER_ARCH", raising=False)
    shutil.copytree(DATA / "appkit" / "Counter.app", tmp_path / "x" / "Counter.app")
    archive = Path(shutil.make_archive(str(tmp_path / "Counter-1.0"), "zip", tmp_path / "x"))
    exe, _ = resolve_program(archive)
    assert exe.name == "Counter" and "Counter.app" in str(exe) and str(exe).startswith(str(tmp_path / "cache"))
    catalogue = {"version": "1.0,7", "url": archive.as_uri(), "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                 "artifacts": [{"uninstall": []}, {"app": ["Counter.app"]}], "variations": {"sequoia": {"sha256": "1" * 64}}}
    asked = []
    monkeypatch.setattr(download, "fetch_json", lambda url, **k: (asked.append(url), json.loads(json.dumps(catalogue)))[1])
    exe, _ = resolve_program(Path("cask:counter"))
    assert exe.name == "Counter" and asked == ["https://formulae.brew.sh/api/cask/counter.json"]
    catalogue["sha256"], catalogue["version"] = "0" * 64, "1.1"
    with pytest.raises(MacLayerError, match="Checksum"):
        resolve_program(Path("cask:counter"))
    with pytest.raises(MacLayerError, match="not a name"):
        resolve_program(Path("cask:../counter"))
    catalogue["sha256"], catalogue["version"] = hashlib.sha256(archive.read_bytes()).hexdigest(), "1.2"
    monkeypatch.setenv("MACLAYER_ARCH", "x86_64")
    with pytest.raises(MacLayerError, match="Checksum"):    # (the one for Intel is another)
        resolve_program(Path("cask:counter"))


@needs_unicorn
def test_the_keychain_is_remembered(tmp_path):
    """Items added, found, changed and deleted; the older functions; and what the next run finds. On Windows, under its protection."""
    env = {"APPDATA": str(tmp_path)} if os.name == "nt" else {"MACLAYER_KEYCHAIN": str(tmp_path / "keychain")}
    program = DATA / "foundation" / "keychaintest"
    r = run_mac(program, "write", env=env)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "add 0 again -25299", "found first other (none)", "reference 0 0 b\u00f6b", "all 0 2", "  ada first label tests dated 1 class genp",
        "  bob b\u00f6b label tests dated 1 class genp", "update 0 second; taken name -25299", "internet 0 delete 0 -25300",
        "older add 0 find 0 abc change 0 abcd delete 0 find -25300", "The specified item could not be found in the keychain."]
    r = run_mac(program, "read", env=env)
    assert r.stdout.decode().splitlines() == ["again: second b\u00f6b"], r.stderr.decode()
    if os.name == "nt":
        (kept,) = (tmp_path / "maclayer" / "keychains").iterdir()
        assert b"second" not in kept.read_bytes() and b"genp" not in kept.read_bytes()


@needs_unicorn
def test_geometry():
    """The compiled arithmetic with rectangles and transforms, and the one in Python: the same results in thousands of cases."""
    fast, slow = (run_mac(DATA / "gui" / "geometrytest", env=env) for env in ({}, {"MACLAYER_NO_GEOMETRY": "1"}))
    assert fast.returncode == slow.returncode == 0, slow.stderr.decode()
    assert fast.stdout == slow.stdout and len(fast.stdout.splitlines()) == 42


@needs_unicorn
def test_a_busy_main_queue_leaves_room_for_others():
    r = run_mac(DATA / "foundation" / "fairtest")
    assert (r.returncode, r.stdout.decode().splitlines()) == (0, ["the thread worked, the timer ticked, hundreds of blocks"]), r.stderr.decode()


def _runs(pid: int) -> bool:
    if os.name == "nt":
        return str(pid) in subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/nh"], capture_output=True, text=True).stdout
    try:
        os.kill(pid, 0)
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


@needs_unicorn
def test_gui_companions_end_with_the_app(monkeypatch):
    monkeypatch.setenv("MACLAYER_UNIX", "own")
    pid = int(gui_test("company", "wait:1500")[0].split()[1])
    for _ in range(100):
        if not _runs(pid):
            return
        time.sleep(0.1)
    os.kill(pid, 9)
    raise AssertionError("it is still there")


@needs_unicorn
def test_gui_pointers_and_tool_tips():
    """Rectangles with a shape of their own, text, the divider of a split view, what the program sets itself; and what is said there."""
    r = run_mac(DATA / "gui" / "guitest", "pointers", env={"MACLAYER_GUI": "image", "MACLAYER_GUI_SCRIPT":
                "hover:25,75;wait:1200;hover:75,75;hover:120,75;hover:175,75;hover:120,30;hover:60,139;hover:60,169;hover:300,250;hover:250,250;quit"})
    assert r.stdout.decode().splitlines() == ["mine 3,4", "shown 1, then 1", "asked 1"], r.stderr.decode()
    told = [line[6:] for line in r.stderr.decode().splitlines() if line.startswith(("[gui] pointer", "[gui] tip"))]
    assert told == ["pointer hand 'tip 1 at 25,25 for 7'", "tip 'tip 1 at 25,25 for 7'", "pointer cross ''", "pointer arrow ''",
                    "pointer grab ''", "pointer grab ''", "pointer text ''", "pointer arrow 'only a label'", "pointer sides 'two halves'",
                    "pointer arrow 'two halves'"]


@needs_unicorn
def test_gui_views_placed_early():
    """A view that is placed before its container has a size keeps its distance from the bottom; properties that act on what they are set to."""
    assert gui_test("grown", "wait:900") == ["main 0 60 400 240", "page 0 0 400 240", "2 views, in order 1, b left 1",
                                             "2 Mä March 12 morning / 1 Jä January 8 evening / 3 Sun"]


@needs_unicorn
def test_gui_layouts_come_to_rest():
    """A view as large as no rounded number says, and a text that is made before the program runs, in a place of fixed width."""
    assert gui_test("settled", "wait:900") == ["laid out a few times; around 180.047 x 14.375, text 300 x 30"]


@needs_unicorn
def test_core_data(tmp_path):
    """A model, objects and their relationships, fetching, saving, child contexts, rules; and the file read by another run."""
    program, store = DATA / "foundation" / "coredatatest", tmp_path / "library.sqlite"
    r = run_mac(program, str(store))
    assert r.returncode == 0, r.stderr.decode()
    expected = (DATA / "foundation" / "coredatatest.txt").read_text(encoding="utf-8").splitlines()
    assert r.stdout.decode().splitlines()[:len(expected)] == expected
    r = run_mac(program, str(store))
    assert r.stdout.decode().splitlines() == ["store 1, 3 books in it", "Austen: Emma, Mansfield Park, Persuasion",
                                              "Emma 7.25 101 1 by Austen, tags 0, p2", "added 1000.0"], r.stderr.decode()
    db = sqlite3.connect(store)                                         # as Apple's Core Data lays it out
    assert db.execute("SELECT ZTITLE, ZPRICE, ZAUTHOR FROM ZBOOK ORDER BY Z_PK").fetchall() == [
        ("Persuasion", 5.0, 1), ("Emma", 7.25, 1), ("Mansfield Park", 14.0, 1)]
    db.close()


@needs_unicorn
def test_variables_move_when_a_superclass_has_grown():
    r = run_mac(DATA / "foundation" / "layouttest")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == ["sum 10, flag 7, thing 5, 2.5", "aligned 0 0, small at 24"]


@needs_unicorn
def test_what_lies_on_the_stack_is_not_counted():
    """for ... in gives room on the stack for objects: the addresses there from before are not those of objects somebody has."""
    r = run_mac(DATA / "foundation" / "loopstest")
    assert (r.returncode, r.stdout.decode()) == (0, "counted 2, gone 0, letters 14 14, still 0\n"), r.stderr.decode()


@needs_unicorn
def test_writes_beyond_the_end():
    """Mutable data has room behind it; where another block has lost its size to such a write, nothing that is needed goes."""
    r = run_mac(DATA / "foundation" / "beyondtest", env={"MACLAYER_GC": "test"})
    assert (r.returncode, r.stdout.decode()) == (0, "lines 40 of 40\nchurned 173780\nstill there 300 of 300\n"), r.stderr.decode()


@needs_unicorn
def test_objects_nobody_has_any_more():
    """540,000 objects are made, some are kept in various ways: these stay whole, and the others go."""
    r = run_mac(DATA / "swift" / "Garbage", env={"MACLAYER_GC": "log"})
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == (DATA / "swift" / "Garbage.txt").read_text().splitlines()
    rounds = [[int(n) for n in re.findall(r"\d+", line)] for line in r.stderr.decode().splitlines() if line.startswith("[garbage]")]
    assert len(rounds) >= 5 and all(gone > 50_000 and of < 120_000 and swift > 30_000 for gone, of, swift, _ms in rounds[1:]), rounds


@needs_unicorn
def test_permissions_owners_and_times(tmp_path):
    """Also where the system itself (Windows) knows neither permissions nor owners."""
    r = run_mac(DATA / "modetest", str(tmp_path))
    assert r.returncode == 0, r.stderr.decode()
    got, wanted = r.stdout.decode(), (DATA / "modetest.txt").read_text()
    if os.name == "nt":                                    # (the time of the last look at a file is its own affair)
        got, wanted = (re.sub(r"\bread \d+", "read", t) for t in (got, wanted))
    assert got.splitlines() == wanted.splitlines()


@needs_unicorn
@pytest.mark.skipif(os.name == "nt" and not os.environ.get("CI"), reason="writes to the user's list of programs that start at login")
def test_smaller_things(tmp_path):
    """File coordination, Spotlight, hard links, lists and times in words, start at login, Touch ID."""
    app, files, home = tmp_path / "Rest.app" / "Contents", tmp_path / "files", tmp_path / "home"
    for folder in (app / "MacOS", files, home):
        folder.mkdir(parents=True)
    (app / "MacOS" / "Rest").write_bytes((DATA / "foundation" / "resttest").read_bytes())
    (app / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "org.maclayer.rest-test", "CFBundleExecutable": "Rest"}))
    r = run_mac(app / "MacOS" / "Rest", str(files), env={"HOME": str(home), "XDG_CONFIG_HOME": str(home)})
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "read one.txt", "write one.txt and two.txt", "linked 1, 2 names, mine 501", "again 0: 516", "set 1: 600, 1000000000",
        "read 40 of 40", "one; one and two; one, 2, and three", "2 hours ago, in 1 minute, 2 weeks ago", "yesterday, 3h ago", "login 0 1 1 1 0",
        "touch 0: com.apple.LocalAuthentication -6", "query 1", "password 0: -5", "gathered 0, busy 0"]


@needs_unicorn
def test_error_codes():
    """Darwin's error codes are plain 32-bit numbers, which compiled programs count on."""
    r = run_mac(DATA / "swift" / "ErrorCodes")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == ["POSIXErrorCode 4 5", "MachErrorCode 4 5", "32 35", "-1 9 true",
                                              "true 28 NSPOSIXErrorDomain", "refused 61"]


@needs_unicorn
def test_clocks_and_centers():
    r = run_mac(DATA / "swift" / "Sleeps")
    assert r.returncode == 0, r.stderr.decode()
    base = "1 1" if os.environ.get("MACLAYER_ARCH") == "x86_64" else "125 3"
    assert r.stdout.decode().splitlines() == ["sleep right", "sleep ns right", "clock right", "after right", "semaphore true right",
                                              f"ticks {base} true", 'mine ["a", "b", "a"] main ["a", "b"]']


@needs_unicorn
def test_beside_the_content(tmp_path):
    """The view that holds a window's content, and what a program puts there; a font it brings along; its log."""
    from PIL import ImageFont

    font = tmp_path / "aileron.ttf"
    font.write_bytes(ImageFont.load_default(12).font_bytes)
    r = run_mac(DATA / "swift" / "Beside", str(font), env={"MACLAYER_GUI": "image", "MACLAYER_LOG": "beside",
                                                          "MACLAYER_GUI_SCRIPT": "wait:100;clickat:300,100;clickat:50,100;quit"})
    assert r.returncode == 0, r.stderr.decode()
    assert [line for line in r.stdout.decode().splitlines() if not line.startswith("[gui]")] == [
        "order true true true", "places 200,0 200x300 0,0 400x300", "larger 200,0 300x350 0,0 500x350", "exchanged true true 0,0 500x350 2",
        "before true", "registered true", "font Aileron Aileron-Regular true", "has true false", "measures true true 1000",
        "from data Aileron-Regular", "no font false 101", "clicked red", "clicked blue"]
    assert "[log] error org.example.beside/test: seven is 7, a word: word, 2.50" in r.stderr.decode()


def test_login_starts_the_command():
    """Terminals start shells by /usr/bin/login, which asks nobody anything."""
    from maclayer.macrun.process import login, user_shell

    assert login(["-flp", "me", "/bin/bash", "-c", "exec -l /bin/sh"]) == ["/bin/bash", "-c", "exec -l /bin/sh"]
    assert login(["-fp", "me"]) == [user_shell(), "-l"] and login(["-p", "-h", "host", "me", "ls"]) == ["ls"]


def test_ciphers_and_cookies():
    from maclayer.macrun.commoncrypto import Cryptor
    from maclayer.macrun.cookies import parse

    key, text = bytes(range(16)), b"a secret of some length, not whole blocks"
    for options in (1, 3):                                 # CBC and ECB, filled up
        seal, back = Cryptor(0, options, key, b""), Cryptor(1, options, key, b"")
        sealed = seal.update(text[:7]) + seal.update(text[7:]) + seal.final()
        assert len(sealed) == 48 and back.update(sealed[:20]) + back.update(sealed[20:]) + back.final() == text
    aes = Cryptor(0, 2, bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c"), b"")         # the example of FIPS 197's sister, SP 800-38A
    assert aes.update(bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")).hex() == "3ad77bb40d7a3660a89ecaf32466ef97"
    one, two = parse("a=1; Expires=Wed, 09 Jun 2100 10:18:14 GMT; Path=/x, b=2; Domain=.example.com; Secure", "https://www.example.com/x/y")
    assert (one.name, one.domain, one.path, one.expires) == ("a", "www.example.com", "/x", 4116219494.0)
    assert two.domain == ".example.com" and two.secure and two.suits("https://example.com/x/z") and not two.suits("http://example.com/x")
    assert parse("c=3; Domain=other.com", "https://www.example.com/") == []


def test_certificates():
    """What a certificate says (a small one made for this)."""
    from maclayer.macrun.certificates import Certificate

    def der(tag, *parts):
        body = b"".join(parts)
        return bytes([tag]) + (bytes([len(body)]) if len(body) < 128 else bytes([0x82]) + len(body).to_bytes(2, "big")) + body

    def name(cn):
        return der(0x30, der(0x31, der(0x30, der(6, bytes.fromhex("550403")), der(12, cn.encode()))))
    dates = der(0x30, der(23, b"250101000000Z"), der(23, b"350101000000Z"))
    body = der(0x30, der(0xA0, der(2, b"\x02")), der(2, b"\x12\x34"), der(0x30, der(6, b"\x2a")), name("Issuer"), dates, name("maclayer test"), der(0x30, b"\x05\0"))
    c = Certificate(der(0x30, body, der(0x30, der(6, b"\x2a")), der(3, b"\0\1")))
    assert (c.summary, c.issuer["common name"], c.serial.hex(), c.dates[0]) == ("maclayer test", "Issuer", "1234", "250101000000Z")


def test_view_filters():
    """What colour filters on a view do to its pixels."""
    from PIL import Image

    from maclayer.macrun import view_effects as V

    def after(kind=None, matrix=None):
        img = Image.new("RGBA", (2, 2), (200, 100, 50, 255))
        return (V._matrix(img, matrix) if matrix else V.filtered(None, img, kind, {})).getpixel((0, 0))
    assert after(matrix=V._saturate(1)) == after(matrix=V._hue(0)) == (200, 100, 50, 255)
    assert after(matrix=V._saturate(0)) == (118, 118, 118, 255)
    assert after("colorInvert") == (55, 155, 205, 255)
    assert after("luminanceToAlpha") == (0, 0, 0, 124)


def test_plural_texts():
    """Texts of .stringsdict files, whose form depends on the numbers in them."""
    from maclayer.macrun.foundation import Plural, plural

    entry = {"NSStringLocalizedFormatKey": "%#@files@ in %#@folders@ of %@",
             "files": {"NSStringFormatSpecTypeKey": "NSStringPluralRuleType", "NSStringFormatValueTypeKey": "lld",
                       "zero": "Nothing", "one": "One file", "other": "%lld files"},
             "folders": {"NSStringFormatSpecTypeKey": "NSStringPluralRuleType", "NSStringFormatValueTypeKey": "d",
                         "one": "%arg folder", "other": "%arg folders"}}

    def shown(*numbers):
        return Plural.of(entry, "en").expand(lambda place, kind: numbers[place - 1])
    assert shown(0, 1) == "Nothing in %2$d folder of %3$@"
    assert shown(1, 5) == "One file in %2$d folders of %3$@"
    assert shown(7, 2) == "%1$lld files in %2$d folders of %3$@"
    assert [plural(n, "ru") for n in (1, 3, 5, 11, 21, 22)] == ["one", "few", "many", "many", "one", "few"]
    assert [plural(n, "pl") for n in (1, 3, 5, 21, 22)] == ["one", "few", "many", "many", "few"]
    assert plural(1, "ja") == "other" and plural(0, "fr") == "one"


def test_markdown_in_a_line():
    from maclayer.macrun.markdown import inline

    assert inline("**Bold**, *not* `co*de`") == [("Bold", 2, None), (", ", 0, None), ("not", 1, None), (" ", 0, None), ("co*de", 4, None)]
    assert inline("a [li*n*k](https://x.org/a_(b)).") == [
        ("a ", 0, None), ("li", 0, "https://x.org/a_(b)"), ("n", 1, "https://x.org/a_(b)"), ("k", 0, "https://x.org/a_(b)"), (".", 0, None)]
    assert inline("snake_case 2 * 3 \\*x\\* ***all*** ~~no~~") == [("snake_case 2 * 3 *x* ", 0, None), ("all", 3, None), (" ", 0, None), ("no", 32, None)]
    assert inline("at https://x.org/a.") == [("at ", 0, None), ("https://x.org/a", 0, "https://x.org/a"), (".", 0, None)]


@needs_unicorn
def test_swift_system_layers():
    """Swift's layers over os, UniformTypeIdentifiers, CoreMedia, CoreGraphics and Foundation (units, files, jobs, URL loading with
    async, web sockets) in a compiled Swift program, against a server here."""
    import base64
    import hashlib
    import http.server
    import struct
    import threading

    class Server(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def answer(self, body):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.answer(b"got " + self.rfile.read(int(self.headers["Content-Length"])))

        def do_GET(self):
            if self.path != "/socket":
                return self.answer(b"hello there")
            key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode()).digest()).decode())
            self.end_headers()
            self.close_connection = True
            first = 0
            while first & 15 != 8:                                  # each message goes back as it came, unmasked
                head = self.rfile.read(2)
                if len(head) < 2:
                    return
                first, n = head[0], head[1] & 127
                if n > 125:
                    n = int.from_bytes(self.rfile.read(2 if n == 126 else 8), "big")
                mask = self.rfile.read(4)
                data = bytes(c ^ mask[i % 4] for i, c in enumerate(self.rfile.read(n)))
                size = bytes([n]) if n < 126 else struct.pack(">BH", 126, n) if n < 65536 else struct.pack(">BQ", 127, n)
                self.wfile.write(bytes([first]) + size + data)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        r = run_mac(DATA / "swift" / "Systems", f"127.0.0.1:{server.server_port}", timeout=120)
    finally:
        server.shutdown()
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == (DATA / "swift" / "Systems.txt").read_text(encoding="utf-8").splitlines()


@needs_unicorn
def test_cryptokit_and_network():
    """CryptoKit (hashes, sealing, signatures, key agreement, PEM) and Network's addresses in a compiled Swift program."""
    r = run_mac(DATA / "swift" / "Crypto", timeout=300)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == (DATA / "swift" / "Crypto.txt").read_text().splitlines()


@needs_unicorn
def test_core_animation():
    """Layers: geometry, key paths, the tree, what they draw (rows of pixels as letters), animations, transactions."""
    r = run_mac(DATA / "foundation" / "layertest")
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == (DATA / "foundation" / "layertest.txt").read_text().splitlines()


@needs_unicorn
def test_older_programs(tmp_path):
    """+resolveInstanceMethod:, NSURLConnection and NSURLDownload with delegates, ICU's uregex, freopen, write barriers."""
    r = run_mac(DATA / "foundation" / "oldtest", str(tmp_path))
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "asked for theme", "made theme", "asked for nothing", "made theme, other 0", "response", "data 14", "loaded",
        "failed -1100", "begins", "named note.txt", "downloaded into the file",
        "groups 2: 3-5 10-12, 12 v1:k1; v2:k2, bad 1 U_REGEX_RULE_SYNTAX", "stored 1 1"]
    assert (tmp_path / "note.txt").read_bytes() == b"into the file\n" == (tmp_path / "copy.txt").read_bytes()


@needs_unicorn
def test_unix_sockets(tmp_path):
    r = run_mac(DATA / "unixtest", str(tmp_path / "s"), timeout=60)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "connect: errno 2", "bind 0 listen 0 a socket: 1 name 0 again -1", "peer 0 76: 0 1 1, 0 1 1, 0 1 type 1", "nothing came: -1 35", "server got hello", "client got Hello, then 0",
        "server got world", "client got World, then 0", "connect: errno 61", "unlink 0"]


def test_unix_sockets_need_their_file(tmp_path):
    import os
    import socket
    import struct
    import threading

    from maclayer.macrun.unix_sockets import MARK, UnixSocket

    path = str(tmp_path / "service")
    server = UnixSocket()
    server.bind(path)
    server.listen(4)
    raw = open(path, "rb").read()
    port = struct.unpack("<H", raw[len(MARK):len(MARK) + 2])[0]
    if os.name != "nt":
        assert os.stat(path).st_mode & 0o777 == 0o600
    got = []
    t = threading.Thread(target=lambda: got.append(server.accept()[0]), daemon=True)
    t.start()
    with socket.create_connection(("127.0.0.1", port)) as stranger:     # knows the port, but not the secret
        stranger.sendall(b"x" * 16)
        assert stranger.recv(1) == b""
    assert not got
    client = UnixSocket()
    assert client.connect_ex(path) == 0
    t.join(5)
    client.sendall(b"hi")
    assert got[0].recv(2) == b"hi"
    for s in (client, got[0], server):
        s.close()
    assert UnixSocket().connect_ex(path) != 0 and UnixSocket().connect_ex(str(tmp_path / "none")) != 0


@needs_unicorn
def test_fork_and_exec():
    r = run_mac(DATA / "forktest", str(DATA / "forktest"), timeout=120)      # (it is also the program it starts)
    assert r.returncode == 0, r.stderr.decode()
    assert r.stdout.decode().splitlines() == [
        "vfork: [one][two words]/", "same pid 1 status 5 env kept", "fork: [three][four]/",
        "same pid 1 status 5 env kept", "no exec: child sees 100", "parent has 1 10 20, status 3, folder kept", "dirty 0",
        "missing 127, again -1"]


@needs_unicorn
def test_signals():
    import shutil

    sleeper = shutil.which("sleep") or shutil.which("timeout")
    r = run_mac(DATA / "signaltest", sleeper, timeout=120)
    lines = r.stdout.decode().splitlines()
    assert lines[:6] == ["raised 3030", "kept 1 0", "member 1 0", "blocked 0 pending 1, suspended -1 errno 4 seen 3030",
                         "sleep ended -1 errno 4, rang 1"] + lines[5:6]
    assert r.returncode == 128 + 31, r.stderr.decode()     # ended by the signal, as its default is
    if os.name != "nt":
        assert lines[5:] == ["there 0 ended 0 told 20 wait 1 status 15", "gone -1"]


@needs_unicorn
@pytest.mark.network
def test_homebrew_bash(tmp_path):
    script = tmp_path / "t.sh"
    script.write_text("""echo hello $(echo sub | cat); (cd /; pwd)
f() { return 3; }; f; echo rc=$?
cat <<X
here $((6 * 7)) $(echo deep $(echo deeper))
X
arr=(x y z); echo ${#arr[@]} ${arr[1]}
read -r l < <(echo procsub); echo "got $l"
exec 7<<<seven; cat <&7
{ echo one; echo two; } | while read -r w; do echo "w=$w"; done
trap 'echo bye' EXIT
bash -c 'echo "$0 $1"' me arg
""", newline="\n")
    r = run_mac("brew:bash", str(script), timeout=300)
    assert r.stdout.decode().splitlines() == [
        "hello sub", "/", "rc=3", "here 42 deep deeper", "3 y", "got procsub", "seven", "w=one", "w=two", "me arg", "bye"], \
        r.stderr.decode()


@needs_unicorn
@pytest.mark.network
def test_scripts_without_a_unix(tmp_path):
    """Nothing of the host's: the shell is a Mac's, the tools are maclayer's (as it is on Windows)."""
    script = tmp_path / "job.sh"
    script.write_text("""#!/bin/sh
set -e
echo "on $(uname) $(sw_vers -productVersion)"
printf 'pear 3\\napple 10\\n' > list.txt
sort -k2n list.txt | sed 's/ /:/' | tr a-z A-Z
tar -czf x.tgz list.txt; mkdir out; tar -xzf x.tgz -C out
find out -type f | while read -r f; do basename "$f"; done
command -v defaults >/dev/null && [ -x /usr/bin/open ] && echo "a Mac's"
""", newline="\n")
    r = run_mac("brew:bash", str(script), timeout=300, cwd=str(tmp_path), env={"MACLAYER_UNIX": "own"})
    assert r.stdout.decode().splitlines() == ["on Darwin 15.0", "PEAR:3", "APPLE:10", "list.txt", "a Mac's"], r.stderr.decode()


@needs_unicorn
def test_threads_that_wait_inside_callbacks():
    """A round of the scheduler inside another one must not end that: the thread it ran would lose its place."""
    r = run_mac(DATA / "nestedwait", timeout=120)
    assert (r.returncode, r.stdout) == (0, b"steps 40 wrong 0\n"), r.stderr.decode()

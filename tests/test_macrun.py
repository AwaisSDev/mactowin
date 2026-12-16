"""mactowin run: arm64 macOS programs executed under emulation (tests/data/macrun, built by build.sh)."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mactowin.macrun.loader import load_macho

DATA = Path(__file__).parent / "data" / "macrun"
ROOT = Path(__file__).parent.parent

HAVE_UNICORN = importlib.util.find_spec("unicorn") is not None

needs_unicorn = pytest.mark.skipif(not HAVE_UNICORN, reason="needs the unicorn package (pip install unicorn)")


def run_mac(*args, env=None, stdin=None, timeout=600):
    e = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", **(env or {}))
    return subprocess.run([sys.executable, "-m", "mactowin.macrun", *map(str, args)], capture_output=True,
                          input=stdin, env=e, timeout=timeout)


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
    from mactowin.macrun.homebrew import Homebrew, keg_path_map

    keg = tmp_path / "oniguruma" / "6.9.10"
    (keg / "lib").mkdir(parents=True)
    (keg / "lib" / "libonig.5.dylib").write_bytes(b"x")
    hb = Homebrew(allow_fetch=False, extra_kegs=[keg])
    assert hb.library("@@HOMEBREW_PREFIX@@/opt/oniguruma/lib/libonig.5.dylib") == keg / "lib" / "libonig.5.dylib"
    assert hb.library("/opt/homebrew/Cellar/oniguruma/6.9.10/lib/libonig.5.dylib") is not None
    assert hb.library("/usr/lib/libSystem.B.dylib") is None
    assert keg_path_map(keg)["@@HOMEBREW_CELLAR@@/oniguruma/6.9.10"] == str(keg)


def test_fnmatch_fallback():
    from mactowin.macrun.posix import fnmatch_bytes

    assert fnmatch_bytes(b"*.c", b"a/b.c", 0)
    assert not fnmatch_bytes(b"*.c", b"a/b.c", 2)  # FNM_PATHNAME
    assert fnmatch_bytes(b"[!x]?", b"ab", 0)


def test_errno_translation():
    import errno

    from mactowin.macrun.errnos import from_host, strerror

    assert from_host(errno.ENOENT) == 2
    assert from_host(errno.ENOTEMPTY) == 66   # 39 on Linux, 41 on Windows
    assert from_host(errno.ENAMETOOLONG) == 63
    assert strerror(45) == "Operation not supported"
    assert strerror(0) == "Undefined error: 0"


def test_libc_dylib_is_shipped():
    lib = ROOT / "mactowin" / "macrun" / "libc.dylib"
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
    from mactowin.macrun.runtime import Machine
    from mactowin.util import MacToWinError

    m = Machine(DATA / "hello", ["hello"])
    m.load()
    with pytest.raises(MacToWinError, match="does not implement"):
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
    r = run_mac("brew:tokei", str(ROOT / "mactowin" / "macrun"))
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
HAVE_PIL = importlib.util.find_spec("PIL") is not None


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
    from mactowin.macrun.cli import resolve_program
    from mactowin.macrun.runtime import Machine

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
    r = run_mac(COUNTER, env={"MACTOWIN_GUI": "image", "MACTOWIN_GUI_SCRIPT": script})
    assert r.returncode == 0, r.stderr.decode()
    assert b"Counter launched with 4 subviews" in r.stderr      # NSLog with %@ and %ld
    assert shot.exists()
    assert _orange_dots(shot) == clicks                            # drawn by the app's -drawRect:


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
    r = subprocess.run([sys.executable, "-m", "mactowin.macrun", "brew:ninja"], cwd=tmp_path, capture_output=True,
                       env=e, timeout=600)
    if os.name != "nt":   # the rule runs /bin/sh, which Windows does not have
        assert r.returncode == 0, r.stderr
        assert (tmp_path / "out.txt").read_text() == "data"

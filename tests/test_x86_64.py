"""Intel programs. The test programs are universal: whatever one does on Apple silicon it must do as an Intel program.

(The other tests do the same with MACLAYER_ARCH=x86_64 in the environment.)"""

import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("unicorn")
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "tests" / "data" / "macrun"


def both(program, *args, cwd=None, **env):
    out = []
    for arch in ("arm64", "x86_64"):
        e = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", MACLAYER_ARCH=arch, **env)
        r = subprocess.run([sys.executable, "-m", "maclayer.macrun", str(DATA / program), *args], capture_output=True, env=e,
                           timeout=600, cwd=cwd)
        out.append((r.returncode, r.stdout.decode(errors="replace").splitlines()))
    return out


@pytest.mark.parametrize("program", ["hello", "suite", "threadtest", "libctest", "suite_chained", "cftest", "cxxtest", "forktest",
                                     "libstest", "monitortest", "foundation/foundationtest", "foundation/exceptiontest", "foundation/objecttest", "nestedwait",
                                     "swift/Basics", "swift/Values", "swift/Types"])
def test_same_as_on_apple_silicon(program, tmp_path):
    arm, intel = both(program, cwd=tmp_path)
    assert intel == arm and arm[1]


@pytest.mark.parametrize("window,script", [("mouse", "clickat:60,160;drag:60,160,100,180;wheel:70,170,3;keys:aB"), ("fonts", "wait:50"),
                                           ("margin", "wait:900"), ("drawing", "wait:50")])
def test_windows(window, script, tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("kiwisolver")
    arm, intel = both("gui/guitest", window, cwd=tmp_path, MACLAYER_GUI="image", MACLAYER_GUI_SCRIPT=script + ";quit")
    assert intel == arm


def test_where_arguments_go():
    from maclayer.macrun.x86_64 import layout, plan

    rect, transform = "{CGRect={CGPoint=dd}{CGSize=dd}}", "{CGAffineTransform=dddddd}"
    assert layout("{a=cid}") == ([(0, "c"), (4, "i"), (8, "d")], 16, 8)
    for types in ("v@:@", "@@:@@@@@@", "{CGPoint=dd}@:{CGPoint=dd}d", "{_NSRange=QQ}@:@", "v24@0:8q16"):
        assert plan(types).plain, types
    for types in (f"v@:{rect}", f"{rect}@:", f"v@:{transform}", "@@:@@Q{_NSRange=QQ}", "{x=fff}@:"):
        assert not plan(types).plain, types
    p = plan(f"v@:{rect}@")
    assert p.pieces[2][0] == [("m", 0, 32)] and p.pieces[2][1] == [("v", i, 8) for i in range(4)] and p.pieces[3][0] == [("g", 2, 8)]
    # a range that does not fit into the one register left lies on the stack as a whole
    assert [h for h, *_r in plan("@@:@@Q{_NSRange=QQ}^v").pieces][-2:] == [[("m", 0, 16)], [("g", 5, 8)]]
    # a structure of a number and an integer: one register of each kind
    assert plan("v{x=dq}").pieces[0][0] == [("x", 0, 8), ("g", 0, 8)]


def test_what_a_format_asks_for():
    from maclayer.macrun.x86_64 import format_kinds

    assert format_kinds("%d %.2f %@ %% %5.*f%lld") == "qdqqdq"
    assert format_kinds("%2$f %1$@") == "qd" and format_kinds("none") == ""


def test_which_processor(tmp_path, monkeypatch):
    from maclayer.macrun.loader import architecture, slices
    from maclayer.util import MacLayerError

    monkeypatch.delenv("MACLAYER_ARCH", raising=False)
    data = (DATA / "hello").read_bytes()
    assert architecture(str(DATA / "hello")) == "arm64"
    assert set(slices(data)) == {0x0100000C, 0x01000007}
    for cpu, one in slices(data).items():
        f = tmp_path / hex(cpu)
        f.write_bytes(one)
        assert architecture(str(f)) == {0x0100000C: "arm64", 0x01000007: "x86_64"}[cpu]
    with pytest.raises(MacLayerError):
        slices(struct.pack("<I", 0x464C457F) + bytes(64))


def test_what_the_system_says():
    from maclayer.macrun.posix import _sysctl_value

    assert _sysctl_value("hw.machine", "x86_64")[0] == b"x86_64\0" and _sysctl_value("hw.machine")[0] == b"arm64\0"
    assert _sysctl_value("hw.pagesize", "x86_64")[0] == 4096 and _sysctl_value("hw.optional.avx1_0", "x86_64")[0] == 0


@pytest.mark.skipif(sys.version_info < (3, 10), reason="needs sys.stdlib_module_names")
def test_packages_have_every_library():
    """`maclayer wrap` bundles whatever the runtime imports that is not Python's own."""
    import ast
    import sys

    from maclayer.macrun.cli import WHEELS

    names = {"PIL": "pillow", "pypdfium2_raw": "pypdfium2"}
    used = set()
    for f in (Path(__file__).parent.parent / "maclayer" / "macrun").rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                used |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                used.add(node.module.split(".")[0])
    third = {names.get(n, n) for n in used if n not in sys.stdlib_module_names and n != "maclayer"}
    assert third <= {w[0] for w in WHEELS}, third


@pytest.mark.parametrize("arch,first", [("arm64", "arm64 arm64 16384 16384"), ("x86_64", "x86_64 x86_64 4096 4096")])
def test_which_mac_a_program_sees(arch, first, tmp_path):
    """The processor's name, the size of memory pages, and Intel's older names of functions."""
    pytest.importorskip("unicorn")
    (tmp_path / "file").write_text("12345")
    try:
        (tmp_path / "link").symlink_to("file")
    except OSError:
        pytest.skip("no symbolic links here")
    r = subprocess.run([sys.executable, "-m", "maclayer", "run", "--mac-arch", arch, str(DATA / "intelnames"), str(tmp_path / "link")],
                       capture_output=True, text=True, timeout=120, cwd=Path(__file__).parent.parent)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [first, "0 0 file 1 link 1 size 5"] + (["mounts 1 1"] if arch == "x86_64" else [])

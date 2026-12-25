"""Intel programs. The test programs are universal: whatever one does on Apple silicon it must do as an Intel program.

(The other tests do the same with MACTOWIN_ARCH=x86_64 in the environment.)"""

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
        e = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", MACTOWIN_ARCH=arch, **env)
        r = subprocess.run([sys.executable, "-m", "mactowin.macrun", str(DATA / program), *args], capture_output=True, env=e,
                           timeout=600, cwd=cwd)
        out.append((r.returncode, r.stdout.decode(errors="replace").splitlines()))
    return out


@pytest.mark.parametrize("program", ["hello", "suite", "threadtest", "libctest", "suite_chained", "cftest", "cxxtest", "forktest",
                                     "libstest", "foundation/foundationtest", "foundation/exceptiontest", "foundation/objecttest", "nestedwait",
                                     "swift/Basics", "swift/Values", "swift/Types"])
def test_same_as_on_apple_silicon(program, tmp_path):
    arm, intel = both(program, cwd=tmp_path)
    assert intel == arm and arm[1]


@pytest.mark.parametrize("window,script", [("mouse", "clickat:60,160;drag:60,160,100,180;wheel:70,170,3;keys:aB"), ("fonts", "wait:50"),
                                           ("margin", "wait:900"), ("drawing", "wait:50")])
def test_windows(window, script, tmp_path):
    pytest.importorskip("PIL")
    pytest.importorskip("kiwisolver")
    arm, intel = both("gui/guitest", window, cwd=tmp_path, MACTOWIN_GUI="image", MACTOWIN_GUI_SCRIPT=script + ";quit")
    assert intel == arm


def test_where_arguments_go():
    from mactowin.macrun.x86_64 import layout, plan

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
    from mactowin.macrun.x86_64 import format_kinds

    assert format_kinds("%d %.2f %@ %% %5.*f%lld") == "qdqqdq"
    assert format_kinds("%2$f %1$@") == "qd" and format_kinds("none") == ""


def test_which_processor(tmp_path, monkeypatch):
    from mactowin.macrun.loader import architecture, slices
    from mactowin.util import MacToWinError

    monkeypatch.delenv("MACTOWIN_ARCH", raising=False)
    data = (DATA / "hello").read_bytes()
    assert architecture(str(DATA / "hello")) == "arm64"
    assert set(slices(data)) == {0x0100000C, 0x01000007}
    for cpu, one in slices(data).items():
        f = tmp_path / hex(cpu)
        f.write_bytes(one)
        assert architecture(str(f)) == {0x0100000C: "arm64", 0x01000007: "x86_64"}[cpu]
    with pytest.raises(MacToWinError):
        slices(struct.pack("<I", 0x464C457F) + bytes(64))


def test_what_the_system_says():
    from mactowin.macrun.posix import _sysctl_value

    assert _sysctl_value("hw.machine", "x86_64")[0] == b"x86_64\0" and _sysctl_value("hw.machine")[0] == b"arm64\0"
    assert _sysctl_value("hw.pagesize", "x86_64")[0] == 4096 and _sysctl_value("hw.optional.avx1_0", "x86_64")[0] == 0

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))


def pytest_addoption(parser):
    parser.addoption("--e2e", action="store_true", default=False,
                     help="run end-to-end conversions (downloads real runtimes; runs results on Windows or Wine)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--e2e") or os.environ.get("MACTOWIN_E2E") == "1":
        return
    skip = pytest.mark.skip(reason="end-to-end test: run with --e2e or MACTOWIN_E2E=1")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_swiftcrossui_clone(request, monkeypatch, tmp_path_factory):
    """Unit tests generate Swift packages without fetching SwiftCrossUI."""
    if "network" not in request.keywords and not os.environ.get("MACTOWIN_SCUI_PATH"):
        monkeypatch.setenv("MACTOWIN_SCUI_PATH", str(tmp_path_factory.mktemp("scui") / "swift-cross-ui"))


@pytest.fixture(autouse=True)
def _quiet_logs():
    from mactowin.util import Log

    Log.verbosity = 0
    yield
    Log.verbosity = 1


def wine_cmd():
    """Command prefix to execute a Windows program, or None if impossible here."""
    if os.name == "nt":
        return []
    wine = shutil.which("wine64") or shutil.which("wine")
    for cand in ("/usr/lib/wine/wine64", wine):
        if cand and os.path.exists(cand):
            return [cand]
    return None


def run_windows(exe: Path, args=(), cwd=None, timeout=240, gui=False):
    """Run a Windows executable natively (on Windows) or under Wine with a clean environment."""
    prefix = wine_cmd()
    if prefix is None:
        pytest.skip("cannot run Windows programs here (no Wine)")
    cmd = prefix + [str(exe), *args]
    env = None
    if os.name != "nt":
        env = {"HOME": os.environ.get("HOME", "/root"), "PATH": "/usr/bin:/bin", "WINEDEBUG": "-all",
               "WINEPREFIX": os.environ.get("WINEPREFIX", str(Path.home() / ".wine"))}
        if gui:
            xvfb = shutil.which("xvfb-run")
            if not xvfb:
                pytest.skip("GUI app under Wine needs xvfb-run")
            cmd = [xvfb, "-a"] + cmd
    return subprocess.run(cmd, cwd=cwd or exe.parent, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout)

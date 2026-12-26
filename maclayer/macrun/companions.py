"""Programs that an app starts in the background end when it does.

On a Mac they may stay: a terminal's server keeps the shells for the next start, helpers wait to be asked again. Here they would remain on
somebody's Windows PC with nothing to show for themselves, each an emulator of its own. So every Mac program that an app with windows
starts, or that such a one starts in turn, watches for the end of the app. (Apps it opens are not among them, nor are updaters, whose work
only begins then.) MACLAYER_KEEP=1: they stay, as on a Mac."""

from __future__ import annotations

import os
import threading
import time
from typing import Dict

VARIABLE = "MACLAYER_APP"                                  # the process of the app
STAY = ("autoupdate", "updater", "shipit", "relaunch", "finish_installation")
GRACE = 1.5                                                # seconds: what listens to the app may end in its own way
_followed = [""]


def lead() -> None:
    """This program has windows: what it starts follows it, and it follows nobody."""
    _followed[0] = ""
    if not os.environ.get("MACLAYER_KEEP"):
        os.environ[VARIABLE] = str(os.getpid())


def told(env: Dict[str, str]) -> None:
    """For the environment of a program that is started."""
    if VARIABLE in os.environ:
        env[VARIABLE] = os.environ[VARIABLE]


def follow(program: str) -> None:
    pid = os.environ.get(VARIABLE, "")
    if not pid.isdigit() or any(word in os.path.basename(program).lower() for word in STAY):
        return
    _followed[0] = pid
    threading.Thread(target=_watch, args=(int(pid),), daemon=True, name="companion").start()


def _watch(pid: int) -> None:
    _until_it_ends(pid)
    time.sleep(GRACE)
    if _followed[0] == str(pid):
        os._exit(129)                                      # (as if hung up on)


def _until_it_ends(pid: int) -> None:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes as W

        k = ctypes.WinDLL("kernel32")                      # type: ignore[attr-defined]
        k.OpenProcess.restype, k.OpenProcess.argtypes = W.HANDLE, (W.DWORD, W.BOOL, W.DWORD)
        k.WaitForSingleObject.argtypes = (W.HANDLE, W.DWORD)
        app = k.OpenProcess(0x100000, False, pid)          # SYNCHRONIZE
        if app:
            k.WaitForSingleObject(app, 0xFFFFFFFF)
        return
    while True:
        try:
            os.kill(pid, 0)
            with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
                if f.read().rpartition(")")[2].split()[0] == "Z":       # (it has ended, and nobody asked how)
                    return
        except ProcessLookupError:
            return
        except OSError:
            pass                                           # (no /proc, or somebody else's)
        time.sleep(1.0)

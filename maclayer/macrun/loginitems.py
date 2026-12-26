"""Programs that start when the user logs in. Windows has a list of them in the registry, for each user (the Task Manager shows it, and
can turn them off); Linux desktops have a folder. What the program hears is what is so there."""

from __future__ import annotations

import os
import plistlib
import re
import sys
from pathlib import Path
from typing import List, Optional

from .foundation import bundle_dir, info_plist, py_str, set_error
from .foundation_collections import _cls_new
from .libsystem import libc
from .objc import Runtime, call_block, host_class, method

host_class("SMAppService", "NSObject")
NOT_REGISTERED, ENABLED, NOT_FOUND = 0, 1, 3              # SMAppServiceStatus
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _command(app: str) -> List[str]:
    python = Path(sys.executable)
    quiet = python.with_name("pythonw.exe")                # (without a console window)
    return [str(quiet if os.name == "nt" and quiet.is_file() else python), "-m", "maclayer.macrun", app]


def _line(app: str) -> str:
    import shlex
    import subprocess

    return subprocess.list2cmdline(_command(app)) if os.name == "nt" else shlex.join(_command(app))


def _name(identifier: str) -> str:
    return "MacLayer " + re.sub(r"[^\w.-]", "_", identifier)


def _entry(identifier: str) -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "autostart" / (_name(identifier).replace(" ", "-") + ".desktop")


def starts(identifier: str) -> bool:
    if os.name != "nt":
        return _entry(identifier).is_file()
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:           # type: ignore[attr-defined]
            winreg.QueryValueEx(key, _name(identifier))                        # type: ignore[attr-defined]
            return True
    except OSError:
        return False


def start_at_login(identifier: str, app: Optional[str]) -> None:
    """app: where it is; None: not any more. Raises OSError."""
    if os.name != "nt":
        entry = _entry(identifier)
        if app is None:
            return entry.unlink(missing_ok=True)
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(f"[Desktop Entry]\nType=Application\nName={Path(app).stem}\nExec={_line(app)}\n", encoding="utf-8")
        return
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:              # type: ignore[attr-defined]
        if app is not None:
            winreg.SetValueEx(key, _name(identifier), 0, winreg.REG_SZ, _line(app))                        # type: ignore[attr-defined]
        elif starts(identifier):
            winreg.DeleteValue(key, _name(identifier))                         # type: ignore[attr-defined]


def _helper(R: Runtime, identifier: str) -> Optional[str]:
    """The program inside the app that is meant by a login item's identifier."""
    folder = bundle_dir(R)
    for p in sorted((Path(folder) / "Contents/Library/LoginItems").glob("*.app")) if folder else ():
        try:
            if plistlib.loads((p / "Contents/Info.plist").read_bytes()).get("CFBundleIdentifier") == identifier:
                return str(p)
        except (OSError, ValueError):
            pass
    return None


def _itself(R: Runtime) -> tuple:
    folder = bundle_dir(R)
    return str(info_plist(R).get("CFBundleIdentifier") or ""), str(Path(folder)) if folder else None


# ======================================================================= SMAppService: (identifier, where the program is)
def _service(R: Runtime, cls: int, identifier: str, app: Optional[str]) -> int:
    known = R.data_cells.setdefault("login-services", {})
    if identifier not in known:
        known[identifier] = R.alloc(R.by_addr[cls])
        R.state[known[identifier]] = (identifier, app)
    return known[identifier]


@_cls_new("SMAppService", "mainAppService")
def _main(R, cls, sel):
    R.ret(_service(R, cls, *_itself(R)))


@_cls_new("SMAppService", "loginItemServiceWithIdentifier:")
def _item(R, cls, sel):
    identifier = py_str(R, R.x(2))
    R.ret(_service(R, cls, identifier, _helper(R, identifier)))


@_cls_new("SMAppService", "agentServiceWithPlistName:", "daemonServiceWithPlistName:")
def _agent(R, cls, sel):
    R.ret(_service(R, cls, py_str(R, R.x(2)), None))       # (launchd's: there is none)


@_cls_new("SMAppService", "openSystemSettingsLoginItems")
def _settings(R, cls, sel):
    from .appkit_extras import _host_open

    _host_open("ms-settings:startupapps")


@_cls_new("SMAppService", "statusForLegacyURL:")
def _legacy(R, cls, sel):
    R.ret(NOT_FOUND)


@method("SMAppService", "status")
def _status(R, obj, sel):
    identifier, app = R.state[obj]
    R.ret(NOT_FOUND if app is None else ENABLED if starts(identifier) else NOT_REGISTERED)


def _change(R: Runtime, obj: int, on: bool, cell: int) -> bool:
    identifier, app = R.state[obj]
    try:
        if app is None:
            raise OSError("Operation not permitted")
        start_at_login(identifier, app if on else None)
        return True
    except OSError as e:
        set_error(R, cell, "SMAppServiceErrorDomain", 1, str(e))
        return False


@method("SMAppService", "registerAndReturnError:", "unregisterAndReturnError:")
def _register(R, obj, sel):
    R.ret(int(_change(R, obj, sel[0] == "r", R.x(2))))


@method("SMAppService", "unregisterWithCompletionHandler:")
def _unregister(R, obj, sel):
    block, cell = R.x(2), R.m.libc.malloc_(8)
    R.m.put_u64(cell, 0)
    _change(R, obj, False, cell)
    error = R.m.u64(cell)
    R.m.libc.free_(cell)
    if block:
        call_block(R, block, error)


@libc("SMLoginItemSetEnabled")
def _set_enabled(L):
    """(identifier, on): did it work?"""
    R = L.m.objc
    identifier, on = py_str(R, L.arg(0)) if L.arg(0) else "", bool(L.arg(1) & 0xFF)
    app = _helper(R, identifier)
    try:
        if app is not None or not on:
            start_at_login(identifier, app if on else None)
        L.ret(int(app is not None))
    except OSError:
        L.ret(0)

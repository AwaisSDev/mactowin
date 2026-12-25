"""The command-line tools of macOS, for the scripts and programs that start them: those only a Mac has (open,
ditto, defaults, sw_vers, its tar...) and, where the host has none (Windows), the usual Unix ones.

A tool is a function of a Context and its arguments. `python -m mactowin.macrun.tools NAME ARGUMENTS` runs one."""

from __future__ import annotations

import os
import posixpath
import sys
import tempfile
from typing import Callable, Dict, List, Optional, Tuple

TOOLS: Dict[str, Callable] = {}
MAC_ONLY = {"tar", "bsdtar", "ditto", "hdiutil", "open", "defaults", "sw_vers", "plutil", "xattr", "pbcopy", "pbpaste",
            "osascript", "launchctl", "killall", "arch", "uname", "installer", "softwareupdate", "xcode-select", "gktool",
            "spctl", "codesign", "dscacheutil", "say", "sysctl", "mdfind", "mdls", "caffeinate", "screencapture", "lsregister",
            "scutil", "networksetup", "system_profiler", "ioreg", "xed", "SetFile", "GetFileInfo", "diskutil", "tccutil",
            "aa", "yaa", "pkgutil", "xcrun", "nvram", "pmset", "qlmanage", "sips", "textutil", "automator", "login"}
FOLDERS = ("/bin", "/usr/bin", "/usr/sbin", "/sbin", "/usr/local/bin", "/usr/libexec")


class ToolError(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def tool(*names: str):
    def register(fn):
        for n in names:
            TOOLS[n] = fn
        return fn
    return register


def default_map() -> Dict[str, str]:
    """Where a Mac's own folders are on this computer (Windows has no /tmp)."""
    from ..process import shared_paths

    if os.name != "nt":
        return shared_paths()
    tmp = tempfile.gettempdir()
    return {**{p: tmp for p in ("/tmp", "/private/tmp", "/var/tmp")}, **shared_paths()}


class Context:
    """What a tool works with: its name, its three streams, its environment, and paths as a Mac writes them."""

    def __init__(self, name: str, stdin=None, stdout=None, stderr=None, env: Optional[Dict[str, str]] = None,
                 path_map: Optional[Dict[str, str]] = None):
        self.name = name
        self.stdin = stdin or sys.stdin.buffer
        self.stdout = stdout or sys.stdout.buffer
        self.stderr = stderr or sys.stderr.buffer
        self.env = dict(os.environ) if env is None else env
        self.path_map = default_map() if path_map is None else path_map

    # ---------------------------------------------------------------- output
    def out(self, text) -> None:
        self.stdout.write(text if isinstance(text, bytes) else text.encode("utf-8", "surrogateescape"))

    def line(self, text) -> None:
        self.out(text)
        self.out(b"\n")

    def complain(self, text: str) -> None:
        self.stdout.flush()
        self.stderr.write(f"{self.name}: {text}\n".encode("utf-8", "surrogateescape"))
        self.stderr.flush()

    # ---------------------------------------------------------------- paths
    def host(self, path: str) -> str:
        """A path the way this computer writes it."""
        from ..libsystem import host_path_str

        for mac, here in sorted(self.path_map.items(), key=lambda kv: -len(kv[0])):
            if path == mac or path.startswith(mac.rstrip("/") + "/"):
                return here + path[len(mac):]
        return host_path_str(path)

    def guest(self, path: str) -> str:
        from ..libsystem import guest_path_str

        return guest_path_str(path)

    def open(self, path: str, mode: str = "rb"):
        """A file named on the command line; "-" is standard input or output."""
        if path == "-":
            return self.stdin if "r" in mode else self.stdout
        return open(self.host(path), mode)


def options(argv: List[str], short: str = "", long: Tuple[str, ...] = (), anywhere: bool = False):
    """(options as a list of (name, value), the other arguments). BSD tools stop at the first other argument."""
    import getopt

    try:
        return (getopt.gnu_getopt if anywhere else getopt.getopt)(argv, short, list(long))
    except getopt.GetoptError as e:
        raise ToolError(str(e), 64) from None


def reason(e: BaseException) -> str:
    """An error as Unix tools word it."""
    text = getattr(e, "strerror", None) or str(e)
    if isinstance(e, FileNotFoundError):
        text = "No such file or directory"
    elif isinstance(e, FileExistsError):
        text = "File exists"
    elif isinstance(e, PermissionError):
        text = "Permission denied"
    elif isinstance(e, IsADirectoryError):
        text = "Is a directory"
    elif isinstance(e, NotADirectoryError):
        text = "Not a directory"
    return text


def load() -> Dict[str, Callable]:
    from . import archives, files, system, text  # noqa: F401 - they register their tools

    return TOOLS


def run(name: str, argv: List[str], context: Optional[Context] = None) -> int:
    fn = load().get(name)
    c = context or Context(name)
    c.name = name
    if fn is None:
        c.complain("command not found")
        return 127
    try:
        code = fn(c, argv)
    except ToolError as e:
        if str(e):
            c.complain(str(e))
        code = e.code
    except BrokenPipeError:
        try:                                              # whoever read this has enough
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 141
    except OSError as e:
        c.complain(f"{c.guest(e.filename)}: {reason(e)}" if isinstance(e.filename, str) else reason(e))
        code = 1
    try:
        c.stdout.flush()
    except (OSError, ValueError):
        return 141
    return int(code or 0)


def provided(path: str, host_has: bool) -> Optional[str]:
    """The name of our tool for a program at a Mac path (or a bare name); None: there is none, or the host's own
    does as well. host_has: this computer has a program of that name, and it is a Unix system."""
    folder, name = posixpath.split(path)
    if folder and folder not in FOLDERS:
        return None
    if name in MAC_ONLY or not host_has:
        return name if name in load() else None
    return None

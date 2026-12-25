"""Open files a started program gets besides its standard three: which ones (all that are not marked
close-on-exec), and how their numbers reach the new process."""

from __future__ import annotations

import os
import stat
import sys
from typing import Dict, List, Tuple

VARIABLE = "MACLAYER_FDS"
SOCKETS = "MACLAYER_SOCKETS"                              # Windows: a pipe that tells of the sockets


def inherited(L, fds: Dict[int, object], named=()) -> Dict[int, object]:
    def goes(n: int, f) -> bool:
        if f is None or getattr(f, "fh", None) is None:
            return False
        if n <= 2:                                        # (Windows gives a program only plain files as its standard three)
            return os.name == "nt" and (hasattr(f.fh, "sock") or hasattr(f.fh, "handles"))
        return n not in L.cloexec or n in named
    return {n: f for n, f in fds.items() if goes(n, f)}


def _way(f) -> str:
    return ("r" if f.readable else "") + ("w" if f.writable else "")


def hand_over(files: Dict[int, object], emulated: bool, cmd: List[str], settings: str = "") -> Tuple[List[str], dict, Dict[str, str]]:
    """(command, more arguments for Popen, more environment) that take the files along. settings: the session, group and terminal
    of the new process, for ttys.start_as."""
    from .ttys import SETTINGS

    more: dict = {}
    said = {SETTINGS: settings} if settings and emulated else {}
    if settings and not emulated and os.name != "nt":
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        cmd = [sys.executable, "-c", f"import sys,os\nsys.path.insert(0,{root!r})\nfrom maclayer.macrun.ttys import start_as\n"
               "sys.path.pop(0)\nstart_as(sys.argv[1])\nos.execvp(sys.argv[2],sys.argv[2:])", settings] + cmd
    if os.name == "nt":
        import subprocess

        from . import winfiles

        told = {n: d for n, f in files.items() if (d := winfiles.describe(f)) is not None} if emulated else {}
        if not told:                                      # (Windows programs know nothing of such numbers)
            return cmd, {}, said
        sockets = {n: told.pop(n) for n in list(told) if told[n]["kind"] in ("unix", "socket")}
        all_handles = sorted({h for d in told.values() for h in winfiles.handles(d)})
        after = None
        if sockets:                                       # these are given to a process that exists: it reads what it needs for them
            import msvcrt

            theirs, ours = os.pipe()
            all_handles.append(msvcrt.get_osfhandle(theirs))                         # type: ignore[attr-defined]
            said[SOCKETS] = str(all_handles[-1])

            def tell(pid: int) -> None:
                os.close(theirs)
                with os.fdopen(ours, "wb") as pipe:
                    if pid:
                        pipe.write(",".join(f"{n}:{winfiles.pack(winfiles.for_process(d, pid))}" for n, d in sockets.items()).encode())
            after = tell
        for h in all_handles:
            os.set_handle_inheritable(h, True)            # type: ignore[attr-defined]
        info = subprocess.STARTUPINFO()                   # type: ignore[attr-defined]
        info.lpAttributeList = {"handle_list": all_handles}
        return cmd, {"startupinfo": info, "after": after}, {VARIABLE: ",".join(f"{n}:{winfiles.pack(d)}" for n, d in told.items()), **said}
    host = {}
    for n, f in files.items():
        try:
            f.fh.flush()
            host[n] = f.fh.fileno()
        except (OSError, ValueError, AttributeError):
            pass
    if not host:
        return cmd, {}, said
    more = {"pass_fds": sorted(set(host.values()))}
    if emulated:
        return cmd, more, {VARIABLE: ",".join(f"{n}:{fd}:{_way(files[n])}" for n, fd in host.items()), **said}
    if all(n == fd for n, fd in host.items()):
        return cmd, more, {}
    # a native program expects the numbers themselves: a step in between puts the files there
    step = ("import os,sys\nm=eval(sys.argv[1]);t={n:os.dup(f) if f in m else f for n,f in m.items()}\n"
            "h=1+max([255]+list(t.values())+list(m))\n"
            "import fcntl\nt={n:fcntl.fcntl(f,fcntl.F_DUPFD,h) for n,f in t.items()}\n"
            "for f in m.values():\n try: os.close(f)\n except OSError: pass\n"
            "for n,f in t.items(): os.dup2(f,n,True); os.close(f)\n"
            "os.execvp(sys.argv[2],sys.argv[2:])")
    return [sys.executable, "-I", "-S", "-c", step, repr(host)] + cmd, more, {}


def take_over(L) -> None:
    """In the new process: its session and terminal, and the files where the program expects them."""
    from .ttys import SETTINGS, UNIX, adopted, start_as

    settings = L.m.env.pop(SETTINGS, "")
    if settings:
        start_as(settings)
    if UNIX:
        for n in (0, 1, 2):                               # (a socket may be any of the standard three, too)
            try:
                if stat.S_ISSOCK(os.fstat(n).st_mode):
                    f = adopted(os.dup(n), "<socket>", True, True)
                    f.fd = n
                    L.fds[n] = f
            except OSError:
                pass
    parts, pipe = L.m.env.pop(VARIABLE, "").split(","), L.m.env.pop(SOCKETS, "")
    if pipe:
        import msvcrt

        with os.fdopen(msvcrt.open_osfhandle(int(pipe), os.O_RDONLY), "rb") as f:    # type: ignore[attr-defined]
            parts += f.read().decode().split(",")
    for part in filter(None, parts):
        n, said = part.split(":", 1)
        try:
            if UNIX:
                number, way = said.split(":")
                f = adopted(int(number), f"/dev/fd/{n}", "r" in way, "w" in way)
            else:
                from . import winfiles

                f = winfiles.together(winfiles.unpack(said))
        except OSError as e:
            from .cli import _log

            _log(L.m.argv, f"open file {n} did not arrive: {e}")
            continue
        f.fd = int(n)
        L.fds[int(n)] = f


def own_descriptor(L, path: str):
    """The open file a name like /dev/fd/5 or /dev/stdin stands for; None: it is another kind of name."""
    names = {"/dev/stdin": 0, "/dev/stdout": 1, "/dev/stderr": 2}
    if path in names:
        return L.fds.get(names[path])
    if path.startswith("/dev/fd/") and path[8:].isdigit():
        return L.fds.get(int(path[8:]))
    return None

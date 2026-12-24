"""Open files a started program gets besides its standard three: which ones (all that are not marked
close-on-exec), and how their numbers reach the new process."""

from __future__ import annotations

import os
import stat
from typing import Dict, List, Tuple

VARIABLE = "MACTOWIN_FDS"


def inherited(L, fds: Dict[int, object]) -> Dict[int, object]:
    return {n: f for n, f in fds.items() if n > 2 and f is not None and n not in L.cloexec and
            getattr(f, "fh", None) is not None and not hasattr(f.fh, "sock")}


def _way(f) -> str:
    return ("r" if f.readable else "") + ("w" if f.writable else "")


def hand_over(files: Dict[int, object], emulated: bool, cmd: List[str]) -> Tuple[List[str], dict, Dict[str, str]]:
    """(command, more arguments for Popen, more environment) that take the files along."""
    host = {}
    for n, f in files.items():
        try:
            f.fh.flush()
            host[n] = f.fh.fileno()
        except (OSError, ValueError, AttributeError):
            pass
    if not host:
        return cmd, {}, {}
    if os.name == "nt":
        if not emulated:
            return cmd, {}, {}                            # Windows programs know nothing of such numbers
        import msvcrt
        import subprocess

        handles = {n: msvcrt.get_osfhandle(fd) for n, fd in host.items()}
        for h in handles.values():
            os.set_handle_inheritable(h, True)            # type: ignore[attr-defined]
        info = subprocess.STARTUPINFO()                   # type: ignore[attr-defined]
        info.lpAttributeList = {"handle_list": sorted(set(handles.values()))}
        return cmd, {"startupinfo": info}, {VARIABLE: ",".join(f"{n}:{h}:{_way(files[n])}" for n, h in handles.items())}
    more = {"pass_fds": sorted(set(host.values()))}
    if emulated:
        return cmd, more, {VARIABLE: ",".join(f"{n}:{fd}:{_way(files[n])}" for n, fd in host.items())}
    if all(n == fd for n, fd in host.items()):
        return cmd, more, {}
    # a native program expects the numbers themselves: a step in between puts the files there
    import sys

    step = ("import os,sys\nm=eval(sys.argv[1]);t={n:os.dup(f) if f in m else f for n,f in m.items()}\n"
            "h=1+max([255]+list(t.values())+list(m))\n"
            "import fcntl\nt={n:fcntl.fcntl(f,fcntl.F_DUPFD,h) for n,f in t.items()}\n"
            "for f in m.values():\n try: os.close(f)\n except OSError: pass\n"
            "for n,f in t.items(): os.dup2(f,n,True); os.close(f)\n"
            "os.execvp(sys.argv[2],sys.argv[2:])")
    return [sys.executable, "-I", "-S", "-c", step, repr(host)] + cmd, more, {}


def take_over(L) -> None:
    """In the new process: put the files where the program expects them."""
    from .libsystem import GuestFile

    for part in filter(None, L.m.env.pop(VARIABLE, "").split(",")):
        n, number, way = part.split(":")
        fd = int(number)
        try:
            if os.name == "nt":
                import msvcrt

                fd = msvcrt.open_osfhandle(fd, os.O_RDONLY if way == "r" else os.O_WRONLY if way == "w" else os.O_RDWR)
            fh = os.fdopen(fd, {"r": "rb", "w": "wb"}.get(way, "r+b"), 0)
        except OSError:
            continue
        f = GuestFile(fh, f"/dev/fd/{n}", "r" in way, "w" in way, int(n))
        try:
            f.stream = not stat.S_ISREG(os.fstat(fd).st_mode)
        except OSError:
            f.stream = True
        L.fds[int(n)] = f


def own_descriptor(L, path: str):
    """The open file a name like /dev/fd/5 or /dev/stdin stands for; None: it is another kind of name."""
    names = {"/dev/stdin": 0, "/dev/stdout": 1, "/dev/stderr": 2}
    if path in names:
        return L.fds.get(names[path])
    if path.startswith("/dev/fd/") and path[8:].isdigit():
        return L.fds.get(int(path[8:]))
    return None

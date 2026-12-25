"""The processes there are, as macOS tells of them: proc_listpids and its kin, and sysctl's KERN_PROC and KERN_PROCARGS2."""

from __future__ import annotations

import os
import struct
import sys
import time
from typing import Dict, List, NamedTuple, Optional

from .libsystem import guest_path_str, libc

ESRCH, EINVAL, ENOMEM = 3, 22, 12
UID, GID = 501, 20


class Process(NamedTuple):
    pid: int
    parent: int
    group: int
    path: str
    argv: List[str]
    started: float
    terminal: int = 0                         # the device's number, 0 for none
    front: int = 0                            # the process group the terminal belongs to
    stopped: bool = False
    zombie: bool = False

    @property
    def name(self) -> str:
        return os.path.basename(self.path)


def as_mac_program(path: str, argv: List[str]) -> tuple:
    """A Mac program runs in an emulator of ours: say what that runs."""
    for i, word in enumerate(argv[:-1]):
        if word == "-m" and argv[i + 1].startswith("mactowin"):
            rest = argv[i + 2:]
            if argv[i + 1] == "mactowin.macrun.tools" and rest:
                return "/bin/" + rest[0] if rest[0] in ("sh", "ls", "cat", "rm", "cp", "mv", "echo", "ps") else "/usr/bin/" + rest[0], rest
            while rest and (rest[0] == "run" or rest[0].startswith("-")):
                rest = rest[1:]
            if rest:
                return guest_path_str(rest[0]), [os.path.basename(rest[0])] + rest[1:]
    return guest_path_str(path), argv


_seen: Dict[str, object] = {"at": 0.0, "table": {}}


def table() -> Dict[int, Process]:
    """Every process this one may know of. (Asked for in bursts: kept for a moment.)"""
    now = time.monotonic()
    if now - _seen["at"] > 0.2 or not _seen["table"]:            # type: ignore[operator]
        _seen["at"], _seen["table"] = now, _windows() if os.name == "nt" else _linux() if sys.platform == "linux" else _own()
    return _seen["table"]                                        # type: ignore[return-value]


def _own_words() -> List[str]:
    """What this Python was started with (sys.orig_argv, which came with 3.10)."""
    if os.name == "nt":
        import ctypes

        n, shell, kernel = ctypes.c_int(), ctypes.windll.shell32, ctypes.windll.kernel32          # type: ignore[attr-defined]
        shell.CommandLineToArgvW.restype, shell.CommandLineToArgvW.argtypes = ctypes.POINTER(ctypes.c_wchar_p), (ctypes.c_wchar_p, ctypes.c_void_p)
        kernel.GetCommandLineW.restype = ctypes.c_wchar_p
        words = shell.CommandLineToArgvW(kernel.GetCommandLineW(), ctypes.byref(n))
        return [str(words[i]) for i in range(n.value)] if words else list(sys.argv)
    try:
        with open("/proc/self/cmdline", "rb") as f:
            return [os.fsdecode(word) for word in f.read().split(b"\0")[:-1]]
    except OSError:
        return list(sys.argv)


def _own() -> Dict[int, Process]:
    path, argv = as_mac_program(sys.executable, getattr(sys, "orig_argv", None) or _own_words())
    from .posix import parent_pid

    parent = parent_pid()
    return {os.getpid(): Process(os.getpid(), parent, os.getpid(), path, argv, time.time() - time.process_time()),
            parent: Process(parent, 1, parent, "/sbin/launchd", ["launchd"], 0.0)}


def _linux() -> Dict[int, Process]:
    out, tick = {}, os.sysconf("SC_CLK_TCK")
    try:
        with open("/proc/stat") as f:
            boot = next(float(line.split()[1]) for line in f if line.startswith("btime"))
    except (OSError, StopIteration):
        boot = 0.0
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", "rb") as f:
                stat = f.read().decode("utf-8", "replace")
            if os.stat(f"/proc/{entry}").st_uid != os.getuid():
                continue
            with open(f"/proc/{entry}/cmdline", "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0")[:-1]]
        except OSError:
            continue
        name, fields = stat[stat.index("(") + 1:stat.rindex(")")], stat[stat.rindex(")") + 2:].split()
        try:
            path = os.readlink(f"/proc/{entry}/exe")
        except OSError:
            path = argv[0] if argv else name
        path, argv = as_mac_program(path, argv or [name])
        out[int(entry)] = Process(int(entry), int(fields[1]), int(fields[2]), path, argv, boot + int(fields[19]) / tick, int(fields[4]),
                                  max(0, int(fields[5])), fields[0] == "T", fields[0] == "Z")
    return out


def _command_line(pid: int) -> List[str]:
    """Another process's arguments, if Windows tells them."""
    import ctypes

    kernel, nt = ctypes.windll.kernel32, ctypes.windll.ntdll     # type: ignore[attr-defined]
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return []
    try:
        room, size = ctypes.create_string_buffer(70000), ctypes.c_uint32()
        if nt.NtQueryInformationProcess(ctypes.c_void_p(handle), 60, room, len(room), ctypes.byref(size)):
            return []                                            # ProcessCommandLineInformation: a UNICODE_STRING, then its text
        length = int.from_bytes(room.raw[:2], "little")
        at = int.from_bytes(room.raw[8:16], "little") - ctypes.addressof(room)
        text = room.raw[at:at + length].decode("utf-16-le", "replace")
        count = ctypes.c_int()
        split = ctypes.windll.shell32.CommandLineToArgvW         # type: ignore[attr-defined]
        split.restype, split.argtypes = ctypes.POINTER(ctypes.c_wchar_p), (ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int))
        words = split(text, ctypes.byref(count))
        out = [words[i] for i in range(count.value)]
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree(words)
        return out
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


def _windows() -> Dict[int, Process]:
    import ctypes
    from ctypes import wintypes as W

    class Entry(ctypes.Structure):
        _fields_ = [("size", W.DWORD), ("usage", W.DWORD), ("pid", W.DWORD), ("heap", ctypes.c_void_p), ("module", W.DWORD),
                    ("threads", W.DWORD), ("parent", W.DWORD), ("priority", W.LONG), ("flags", W.DWORD), ("exe", W.WCHAR * 260)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = W.HANDLE
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = [W.HANDLE, ctypes.POINTER(Entry)]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    snapshot, out = kernel.CreateToolhelp32Snapshot(2, 0), _own()
    entry = Entry(size=ctypes.sizeof(Entry))
    more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        if entry.pid not in out:
            path, argv = entry.exe, [entry.exe]
            if entry.exe.lower().startswith("python"):           # (it may be one of ours that runs a Mac program)
                argv = _command_line(entry.pid) or argv
                path, argv = as_mac_program(path, argv)
            out[entry.pid] = Process(entry.pid, entry.parent, entry.pid, path, argv, 0.0)
        elif entry.pid != os.getpid():
            out[entry.pid] = out[entry.pid]._replace(parent=entry.parent, path=entry.exe, argv=[entry.exe])
        more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    kernel.CloseHandle(snapshot)
    return as_tree(out)


def as_tree(found: Dict[int, Process]) -> Dict[int, Process]:
    """Windows does not say when a parent has ended, and gives its number to another process: whoever has no parent any more, or is
    its own ancestor, belongs to launchd."""
    out = {pid: p for pid, p in found.items() if pid > 1}
    out[1] = Process(1, 0, 1, "/sbin/launchd", ["launchd"], 0.0)
    for pid in list(out):
        seen = {pid}
        at = out[pid].parent
        while at in out and at != 1 and at not in seen:
            seen.add(at)
            at = out[at].parent
        if at != 1 and pid != 1:
            if out[pid].parent not in out or at == pid:
                out[pid] = out[pid]._replace(parent=1)
    return out


def folder(pid: int) -> str:
    if pid == os.getpid():
        return guest_path_str(os.getcwd())
    try:
        return guest_path_str(os.readlink(f"/proc/{pid}/cwd"))
    except (OSError, AttributeError):
        return ""


def _of(L, i: int) -> Optional[Process]:
    p = table().get(L.iarg(i))
    if p is not None and L.iarg(i) == os.getpid():
        p = p._replace(path=guest_path_str(str(L.m.exe_path)))
    return p


# ======================================================================= libproc

def _give(L, pids: List[int], buffer: int, size: int) -> None:
    if not buffer:
        return L.ret(4 * (len(pids) + 20))                       # (room for some more)
    pids = pids[:max(0, size) // 4]
    L.m.write(buffer, struct.pack(f"<{len(pids)}i", *pids))
    L.ret(4 * len(pids))


@libc("proc_listpids")
def _listpids(L):
    """(type, which, buffer, size) -> bytes. PROC_ALL_PIDS 1, PGRP_ONLY 2, TTY_ONLY 3, UID_ONLY 4, RUID_ONLY 5, PPID_ONLY 6."""
    kind, which = L.iarg(0), L.arg(1) & 0xFFFFFFFF
    chosen = {2: lambda p: p.group == which, 3: lambda p: p.terminal == which, 4: lambda p: which == UID, 5: lambda p: which == UID,
              6: lambda p: p.parent == which}.get(kind, lambda p: True)
    _give(L, [p.pid for p in table().values() if chosen(p)], L.arg(2), L.iarg(3))


@libc("proc_listallpids")
def _listall(L):
    _give(L, list(table()), L.arg(0), L.iarg(1))
    if L.arg(0):
        L.ret(L.m.x(0) // 4)                                     # (this one gives how many)


@libc("proc_listchildpids", "proc_listpgrppids")
def _listchildren(L):
    children = L.stub_kind == "proc_listchildpids"
    _give(L, [p.pid for p in table().values() if (p.parent if children else p.group) == L.iarg(0)], L.arg(1), L.iarg(2))
    if L.arg(1):
        L.ret(L.m.x(0) // 4)


@libc("proc_pidpath")
def _pidpath(L):
    p = _of(L, 0)
    if p is None:
        L.set_errno(ESRCH)
        return L.ret(0)
    path = p.path.encode("utf-8", "surrogateescape")[:max(0, L.iarg(2) - 1)]
    L.m.write(L.arg(1), path + b"\0")
    L.ret(len(path))


@libc("proc_name")
def _name(L):
    p = _of(L, 0)
    name = p.name.encode()[:max(0, L.iarg(2) - 1)] if p else b""
    L.m.write(L.arg(1), name + b"\0")
    L.ret(len(name))


def _status(p: Process) -> int:
    return 5 if p.zombie else 4 if p.stopped else 2              # SZOMB, SSTOP, SRUN


def _bsd_info(p: Process) -> bytes:
    """struct proc_bsdinfo"""
    name = p.name.encode()
    return struct.pack("<12I16s32s5IiQQ", 0x10 | (2 if p.terminal else 0), _status(p), 0, p.pid, p.parent, UID, GID, UID, GID, UID, GID, 0,
                       name[:15], name[:31], 8, p.group, 1, p.terminal, p.front, 0, int(p.started), int(p.started % 1 * 1e6))


def _task_info() -> bytes:
    """struct proc_taskinfo"""
    return struct.pack("<6Q12i", 1 << 32, 64 << 20, 0, 0, 0, 0, 1, *[0] * 8, 1, 1, 31)


def info(p: Process, flavor: int) -> Optional[bytes]:
    if flavor == 3:                                              # PROC_PIDTBSDINFO
        return _bsd_info(p)
    if flavor == 2:                                              # PROC_PIDTASKALLINFO
        return _bsd_info(p) + _task_info()
    if flavor == 4:                                              # PROC_PIDTASKINFO
        return _task_info()
    if flavor == 13:                                             # PROC_PIDT_SHORTBSDINFO
        return struct.pack("<4I16s8I", p.pid, p.parent, p.group, _status(p), p.name.encode()[:15], 0x10, UID, GID, UID, GID, UID, GID, 0)
    if flavor == 9:                                              # PROC_PIDVNODEPATHINFO: its folder, its root
        path = folder(p.pid).encode("utf-8", "surrogateescape")
        return (bytes(152) + path[:1023].ljust(1024, b"\0") + bytes(1176)) if path else None
    if flavor == 11:                                             # PROC_PIDPATHINFO
        return p.path.encode("utf-8", "surrogateescape")[:4095] + b"\0"
    if flavor == 1:                                              # PROC_PIDLISTFDS: none that can be told
        return b""
    return None


@libc("proc_pidinfo")
def _pidinfo(L):
    """(pid, flavor, arg, buffer, size) -> bytes written, 0 for an error"""
    p = _of(L, 0)
    data = info(p, L.iarg(1)) if p is not None else None
    if data is None:
        L.set_errno(ESRCH if p is None else EINVAL)
        return L.ret(0)
    if L.arg(3) and L.iarg(1) == 1 and L.iarg(0) == os.getpid():
        kinds = [struct.pack("<iI", fd, 1) for fd in sorted(L.fds)]                       # struct proc_fdinfo, all as files
        data = b"".join(kinds[:max(0, L.iarg(4)) // 8])
    if L.arg(3):
        if len(data) > L.iarg(4):
            L.set_errno(ENOMEM)
            return L.ret(0)
        L.m.write(L.arg(3), data)
    L.ret(len(data))


@libc("proc_pidfdinfo")
def _pidfdinfo(L):
    L.set_errno(EINVAL)
    L.ret(0)


# ======================================================================= sysctl

def kinfo(p: Process) -> bytes:
    """struct kinfo_proc"""
    out = bytearray(648)

    def put(at, fmt, *values):
        struct.pack_into("<" + fmt, out, at, *values)

    put(0, "qi", int(p.started), int(p.started % 1 * 1e6))
    put(32, "ib", 0x4004 | (2 if p.terminal else 0), _status(p))             # P_LP64, P_CONTROLT
    put(40, "i", p.pid)
    put(243, "17s", p.name.encode()[:16])
    put(392, "IIII", UID, UID, GID, GID)                                    # the real ones
    put(420, "Ih", UID, 1)                                                  # the effective ones
    put(428, "I", GID)
    put(560, "iihxxiixxxx", p.parent, p.group, 1, p.terminal or -1, p.front)
    return bytes(out)


def list_processes(L, key: tuple, out: int, size: int) -> None:
    """KERN_PROC: all of them (0), or by PID (1), PGRP (2), SESSION (3), TTY (4), UID (5), RUID (6)."""
    kind, which = key[2] if len(key) > 2 else 0, key[3] if len(key) > 3 else 0
    if kind == 1:
        chosen = [p for p in [table().get(which)] if p is not None]
        if not chosen and which == os.getpid():
            chosen = [_own()[which]]
    else:
        chosen = [p for p in table().values() if {2: p.group == which, 4: p.terminal == which & 0xFFFFFFFF, 5: which == UID,
                                                  6: which == UID}.get(kind, True)]
    data = b"".join(kinfo(p) for p in chosen)
    have = L.m.u64(size) if size else 0
    if out:
        data = data[:have // 648 * 648]
        L.m.write(out, data)
    if size:
        L.m.put_u64(size, len(data) if out else len(data) + (648 * 8 if kind != 1 else 0))
    L.ret(0)


def arguments(L, pid: int, out: int, size: int) -> None:
    """KERN_PROCARGS2: the number of arguments, the program's path, the arguments, the environment (its own only)."""
    p = table().get(pid)
    if p is None:
        L.set_errno(EINVAL)
        return L.ret(-1)
    env = [f"{k}={v}" for k, v in L.m.env.items()] if pid == os.getpid() else []
    words = [p.path, ""] + p.argv + env
    data = struct.pack("<i", len(p.argv)) + b"".join(w.encode("utf-8", "surrogateescape") + b"\0" for w in words) + b"\0"
    data = data[:L.m.u64(size)] if out else data
    if out:
        L.m.write(out, data)
    L.m.put_u64(size, len(data))
    L.ret(0)

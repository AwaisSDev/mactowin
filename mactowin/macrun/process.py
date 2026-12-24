"""Starting other programs: posix_spawn, waitpid and friends.

A spawned macOS program runs in a new emulator process (python -m mactowin.macrun ...); any other
program runs natively. The child's stdin/stdout/stderr follow the spawn's file actions, and since
pipe() makes real host pipes, a parent can talk to its child through them as on macOS.
"""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

from .libsystem import EBADF, ENOENT, GuestFile, libc

ECHILD = 10
WNOHANG = 1


def _env_list(L, envp: int) -> Dict[str, str]:
    if not envp:
        return dict(L.m.env)
    env, i = {}, 0
    while True:
        p = L.m.u64(envp + 8 * i)
        if not p:
            return env
        k, _, v = L.m.cstr(p).decode("utf-8", "replace").partition("=")
        env[k] = v
        i += 1


def _argv(L, argv: int) -> List[str]:
    out, i = [], 0
    while argv:
        p = L.m.u64(argv + 8 * i)
        if not p:
            break
        out.append(L.m.cstr(p).decode("utf-8", "replace"))
        i += 1
    return out


def find_program(L, name: str, search: bool, env: Dict[str, str]) -> Optional[str]:
    """A macOS path or PATH lookup -> a host file (mapped through mactowin's path map)."""
    if "/" in name or not search:
        host = L.m.map_path(name)
        if os.path.isfile(host):
            return host
        if name.rsplit("/", 1)[0] in ("/bin", "/usr/bin", "/usr/sbin", "/sbin"):
            # a tool macOS always has: the host's own of that name, when there is one (git, tar, python3...)
            return shutil.which(name.rsplit("/", 1)[1])
        return None
    for d in env.get("PATH", "/usr/bin:/bin").split(":"):
        if not d:
            continue
        cand = L.m.map_path(d.rstrip("/") + "/" + name)
        if os.path.isfile(cand):
            return cand
    # last resort: a native program of the host with that name (git, python...)
    return shutil.which(name)


def host_command(path: str, args: List[str]) -> List[str]:
    from ..macho import is_macho

    if is_macho(path):
        return [sys.executable, "-m", "mactowin.macrun", path] + args[1:]
    return [path] + args[1:]


def host_environment(env: Dict[str, str]) -> Dict[str, str]:
    """The program's environment as a host process needs it: every variable the program did not
    change gets its original host value back (Windows needs SYSTEMROOT, LOCALAPPDATA... as
    Windows paths, not the /c/... form the program saw)."""
    from .cli import guest_environment

    original = dict(os.environ)
    shown = guest_environment(dict(original))
    out = {}
    for k, v in env.items():
        out[k] = original[k] if k in original and shown.get(k) == v else v
    for k in ("PYTHONPATH", "PYTHONHOME"):
        if k in original:
            out.setdefault(k, original[k])
    return out


def _actions(L) -> Dict[int, list]:
    return L.data.setdefault("spawn_actions", {})


def _children(L) -> Dict[int, subprocess.Popen]:
    return L.data.setdefault("children", {})


@libc("posix_spawn_file_actions_init")
def _fa_init(L):
    key = L.malloc_(16)
    _actions(L)[key] = []
    L.m.put_u64(L.arg(0), key)
    L.ret(0)


@libc("posix_spawn_file_actions_destroy")
def _fa_destroy(L):
    _actions(L).pop(L.m.u64(L.arg(0)), None)
    L.ret(0)


@libc("posix_spawn_file_actions_adddup2")
def _fa_dup2(L):
    _actions(L).setdefault(L.m.u64(L.arg(0)), []).append(("dup2", L.iarg(1), L.iarg(2)))
    L.ret(0)


@libc("posix_spawn_file_actions_addclose")
def _fa_close(L):
    _actions(L).setdefault(L.m.u64(L.arg(0)), []).append(("close", L.iarg(1)))
    L.ret(0)


@libc("posix_spawn_file_actions_addopen")
def _fa_open(L):
    path = L.m.map_path(L.s(2).decode("utf-8", "replace"))
    _actions(L).setdefault(L.m.u64(L.arg(0)), []).append(("open", L.iarg(1), path, L.iarg(3)))
    L.ret(0)


@libc("posix_spawn_file_actions_addchdir_np")
def _fa_chdir(L):
    _actions(L).setdefault(L.m.u64(L.arg(0)), []).append(("chdir", L.m.map_path(L.s(1).decode())))
    L.ret(0)


# posix_spawnattr_t: a pointer-sized handle -> {"flags": short}
POSIX_SPAWN_SETEXEC = 0x40


def _attrs(L) -> Dict[int, dict]:
    return L.data.setdefault("spawn_attrs", {})


@libc("posix_spawnattr_init")
def _sa_init(L):
    key = L.malloc_(16)
    _attrs(L)[key] = {"flags": 0}
    L.m.put_u64(L.arg(0), key)
    L.ret(0)


@libc("posix_spawnattr_destroy")
def _sa_destroy(L):
    _attrs(L).pop(L.m.u64(L.arg(0)), None)
    L.ret(0)


@libc("posix_spawnattr_setflags")
def _sa_setflags(L):
    _attrs(L).setdefault(L.m.u64(L.arg(0)), {})["flags"] = L.iarg(1) & 0xFFFF
    L.ret(0)


@libc("posix_spawnattr_getflags")
def _sa_getflags(L):
    L.m.write(L.arg(1), struct.pack("<H", _attrs(L).get(L.m.u64(L.arg(0)), {}).get("flags", 0)))
    L.ret(0)


@libc("posix_spawnattr_setbinpref_np", "posix_spawnattr_setarchpref_np")
def _sa_binpref(L):
    # (attr, count, cpu types[, subtypes], *ocount): every preference is "copied"
    out = L.arg(3) if L.stub_kind == "posix_spawnattr_setbinpref_np" else L.arg(4)
    if out:
        L.m.put_u64(out, L.arg(1))
    L.ret(0)


@libc("posix_spawnattr_setpgroup", "posix_spawnattr_setsigdefault", "posix_spawnattr_setsigmask",
      "posix_spawnattr_setqos_class_np", "posix_spawnattr_set_qos_class_np")
def _sa_ok(L):
    L.ret(0)


def spawn(L, path_arg: str, argv: List[str], env: Dict[str, str], actions: list, search: bool, more_files: bool = True):
    host = find_program(L, path_arg, search, env)
    if host is None:
        return None, ENOENT
    fds = {0: None, 1: None, 2: None, **L.fds}
    cwd = None
    opened = []
    for act in actions:
        if act[0] == "dup2":
            src = fds.get(act[1], L.fds.get(act[1]))
            if src is None:
                return None, EBADF
            fds[act[2]] = src
        elif act[0] == "close":
            fds[act[1]] = None
        elif act[0] == "open":
            flags = act[3]
            mode = "rb" if flags & 3 == 0 else ("ab" if flags & 8 else "wb")
            fh = open(act[2], mode)
            opened.append(fh)
            fds[act[1]] = GuestFile(fh, act[2], True, True, act[1])
        elif act[0] == "chdir":
            cwd = act[1]

    def stream(i):
        f = fds.get(i)
        if f is None or f.fh is None:
            return subprocess.DEVNULL
        try:
            f.fh.flush()
        except (OSError, ValueError, AttributeError):
            pass
        try:
            return f.fh.fileno()
        except (OSError, ValueError, AttributeError):
            return None

    L.flush_all()
    cmd = host_command(host, argv)
    host_env = host_environment(env)
    if cmd[0] == sys.executable:
        if argv and argv[0] != Path(host).name:
            host_env["MACTOWIN_ARGV0"] = argv[0]
        # the child emulator is a host Python process: it needs mactowin itself
        root = str(Path(__file__).resolve().parent.parent.parent)
        host_env["PYTHONPATH"] = os.pathsep.join(p for p in (root, os.environ.get("PYTHONPATH")) if p)
    from .inherit import hand_over, inherited

    cmd, extra, more_env = hand_over(inherited(L, fds) if more_files else {}, cmd[0] == sys.executable, cmd)
    host_env.update(more_env)
    try:
        proc = subprocess.Popen(cmd, stdin=stream(0), stdout=stream(1), stderr=stream(2), env=host_env, cwd=cwd, **extra)
    except OSError as e:
        return None, L.errno_from(e)
    finally:
        for fh in opened:
            fh.close()
    _children(L)[proc.pid] = proc
    if L.m.__dict__.get("signals") is not None:
        L.m.signals.watch(proc)
    return proc.pid, 0


@libc("posix_spawn", "posix_spawnp")
def _posix_spawn(L):
    path = L.s(1).decode("utf-8", "replace")
    acts = _actions(L).get(L.m.u64(L.arg(2)), []) if L.arg(2) else []
    flags = _attrs(L).get(L.m.u64(L.arg(3)), {}).get("flags", 0) if L.arg(3) else 0
    # (0x4000: POSIX_SPAWN_CLOEXEC_DEFAULT, only what the actions name is passed on)
    pid, err = spawn(L, path, _argv(L, L.arg(4)), _env_list(L, L.arg(5)), acts,
                     search=L.stub_kind == "posix_spawnp", more_files=not flags & 0x4000)
    if pid is None:
        return L.ret(err)
    if flags & POSIX_SPAWN_SETEXEC:
        # replaces this program: run the new one to completion and exit with its status
        from .runtime import GuestExit

        code = _children(L).pop(pid).wait()
        raise GuestExit(code & 0xFF if code >= 0 else 128 - code)
    if L.arg(0):
        L.m.write(L.arg(0), struct.pack("<i", pid))
    L.ret(0)


def _status(code: int) -> int:
    if code < 0:  # killed by a signal
        return (-code) & 0x7F
    return (code & 0xFF) << 8


@libc("waitpid", "wait4", "wait", "wait3")
def _waitpid(L):
    kids = _children(L)
    if L.stub_kind == "wait":
        pid, status_ptr, options = -1, L.arg(0), 0
    elif L.stub_kind == "wait3":
        pid, status_ptr, options = -1, L.arg(0), L.iarg(1)
    else:
        pid, status_ptr, options = L.iarg(0), L.arg(1), L.iarg(2)
    candidates = list(kids.items()) if pid <= 0 else [(pid, kids.get(pid))]
    candidates = [(p, c) for p, c in candidates if c is not None]
    if not candidates:
        L.set_errno(ECHILD)
        return L.ret(-1)
    others = L.m.sched.alive > 1 and L.forked is None
    while True:
        for p, proc in candidates:
            code = proc.poll()
            if code is not None or (not options & WNOHANG and len(candidates) == 1 and not others):
                if code is None:
                    code = proc.wait()
                kids.pop(p, None)
                if status_ptr:
                    L.m.write(status_ptr, struct.pack("<i", _status(code)))
                return L.ret(p)
        if options & WNOHANG:
            return L.ret(0)
        import time

        if others:
            return L.m.sched.block(time.time() + 0.01)    # (they go on meanwhile; this call is made again)
        time.sleep(0.01)


@libc("waitid")
def _waitid(L):
    """waitid(idtype, id, siginfo_t *, options): P_ALL 0, P_PID 1; WNOHANG 1, WNOWAIT 0x20."""
    kids = _children(L)
    idtype, ident, info, options = L.iarg(0), L.iarg(1), L.arg(2), L.iarg(3)
    candidates = [(p, c) for p, c in kids.items() if idtype != 1 or p == ident]
    if not candidates:
        L.set_errno(ECHILD)
        return L.ret(-1)
    import time

    others = L.m.sched.alive > 1 and L.forked is None
    while True:
        for p, proc in candidates:
            code = proc.poll()
            if code is None and not options & WNOHANG and len(candidates) == 1 and not others:
                code = proc.wait()
            if code is not None:
                if not options & 0x20:
                    kids.pop(p, None)
                if info:
                    exited = code >= 0
                    # siginfo_t: signo, errno, code, pid, uid, status
                    L.m.write(info, struct.pack("<iiiiIi", 20, 0, 1 if exited else 2, p, 501,
                                                code & 0xFF if exited else -code))
                return L.ret(0)
        if options & WNOHANG:
            if info:
                L.m.write(info, bytes(24))
            return L.ret(0)
        if others:
            return L.m.sched.block(time.time() + 0.01)
        time.sleep(0.01)


# struct rusage_info_v<N> sizes; times are reported as zero (not measured for children)
_RUSAGE_SIZES = {0: 96, 1: 192, 2: 208, 3: 280, 4: 328, 5: 336, 6: 464}


@libc("proc_pid_rusage")
def _proc_pid_rusage(L):
    L.m.write(L.arg(2), bytes(_RUSAGE_SIZES.get(L.iarg(1), 96)))
    L.ret(0)


def _exec_program(L, path: str, argv: List[str], env: Dict[str, str], search: bool) -> None:
    """exec: after a fork, the child becomes the program; without one, run it, then exit with its status
    (which is what whoever started this program sees)."""
    from .runtime import GuestExit

    if L.forked is not None:
        from .forking import exec_child

        exec_child(L, path, argv, env, search)
        return
    pid, err = spawn(L, path, argv, env, [], search)
    if pid is None:
        L.set_errno(err)
        return L.ret(-1)
    code = _children(L).pop(pid).wait()
    raise GuestExit(code & 0xFF if code >= 0 else 128 - code)


@libc("execvp", "execv", "execve", "execvP")
def _exec(L):
    path = L.s(0).decode("utf-8", "replace")
    argv, env = _argv(L, L.arg(2 if L.stub_kind == "execvP" else 1)), dict(L.m.env)
    if L.stub_kind == "execve":
        env = _env_list(L, L.arg(2))
    _exec_program(L, path, argv, env, L.stub_kind in ("execvp", "execvP"))

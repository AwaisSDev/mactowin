"""Starting other programs: posix_spawn, waitpid and friends.

A spawned macOS program runs in a new emulator process (python -m maclayer.macrun ...); any other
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

from .companions import told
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


# Unix programs that are neither ours nor on a Windows computer: Homebrew's builds of them run instead
FORMULAS = {"bash": ("bash", "bin/bash"), "sh": ("bash", "bin/bash"), "zsh": ("zsh", "bin/zsh"), "dash": ("dash", "bin/dash"),
            "perl": ("perl", "bin/perl"), "ruby": ("ruby", "bin/ruby"), "awk": ("gawk", "bin/gawk"), "make": ("make", "bin/gmake"),
            "curl": ("curl", "bin/curl"), "rsync": ("rsync", "bin/rsync"), "git": ("git", "bin/git"), "less": ("less", "bin/less"),
            "ssh": ("openssh", "bin/ssh"), "python3": ("python@3.13", "bin/python3.13"), "tclsh": ("tcl-tk@8", "bin/tclsh8.6"),
            "svn": ("subversion", "bin/svn"), "jq": ("jq", "bin/jq"), "nano": ("nano", "bin/nano"), "vim": ("vim", "bin/vim"),
            "bc": ("bc", "bin/bc"), "patch": ("gpatch", "bin/patch"), "lua": ("lua", "bin/lua")}
TOOL_MARK = b"#!/usr/libexec/maclayer-tool "


def own_unix() -> bool:
    """Is there no Unix around, so that /bin and /usr/bin have to come from maclayer?"""
    return os.name == "nt" or os.environ.get("MACLAYER_UNIX") == "own"


def unix_folder() -> str:
    """A folder with a file for each Unix program there is here: scripts look for them before they run them."""
    from ..download import cache_dir
    from .tools import load

    folder = cache_dir() / "unix"
    names = sorted(set(load()) | set(FORMULAS) - {"["})
    stamp = folder / ".names"
    if not stamp.is_file() or stamp.read_text("utf-8") != " ".join(names):
        folder.mkdir(parents=True, exist_ok=True)
        for n in names:
            if n not in ("[", ":"):
                (folder / n).write_bytes(TOOL_MARK + n.encode() + b"\n")
                os.chmod(folder / n, 0o755)
        stamp.write_text(" ".join(names), "utf-8")
    return str(folder)


def unix_map() -> Dict[str, str]:
    if not own_unix():
        return {}
    folder = unix_folder()
    return {d: folder for d in ("/bin", "/usr/bin", "/sbin", "/usr/sbin")}


def _found(map_path, name: str, search: bool, env: Dict[str, str]) -> Optional[str]:
    """The host's file for a path, or for a name in the folders of PATH."""
    if "/" in name or not search:
        host = map_path(name)
        return host if os.path.isfile(host) else None
    for d in env.get("PATH", "/usr/bin:/bin").split(":"):
        if d and os.path.isfile(map_path(d.rstrip("/") + "/" + name)):
            return map_path(d.rstrip("/") + "/" + name)
    return None


def _tool(name: str, args: List[str]) -> List[str]:
    return [sys.executable, "-m", "maclayer.macrun.tools", name] + args


def login(args: List[str]) -> List[str]:
    """What /usr/bin/login of a Mac starts ("login -flp user command..."; terminals do): nobody is asked for a password here."""
    at = 0
    while at < len(args) and args[at].startswith("-") and args[at] != "-":
        at += 2 if args[at] in ("-h", "-P") else 1
        if args[at - 1] == "--":
            break
    command = args[at + 1:]                                # (after the user's name)
    return command or [user_shell(), "-l"]


def resolve(map_path, name: str, argv: List[str], search: bool, env: Dict[str, str], depth: int = 0) -> Optional[List[str]]:
    """The command of the host that runs a program a Mac program asked for: a Mac's own tool (see tools), a
    script's interpreter, a Mac program in a new emulator, or a native one. None: there is no such program."""
    from ..macho import is_macho
    from .tools import MAC_ONLY, provided

    folder, base = name.rpartition("/")[::2]
    system = folder in ("/bin", "/usr/bin", "/usr/sbin", "/sbin")
    args = argv[1:]
    if base == "login" and (system or not folder) and depth < 4:
        command = login(args)
        return resolve(map_path, command[0], command, True, env, depth + 1)
    host = _found(map_path, name, search, env)
    if base in MAC_ONLY and (system or host is None or os.path.dirname(host) in ("/bin", "/usr/bin", "/usr/sbin", "/sbin")):
        if provided(base, False):
            return _tool(base, args)
    if host is None and (system or not folder):           # a tool macOS always has, or something anybody has
        native = shutil.which(base) if not own_unix() or base not in FORMULAS and provided(base, False) is None else None
        if native is None:
            return _from_elsewhere(base, args)
        host = native
    if host is None:
        return None
    try:
        with open(host, "rb") as f:
            head = f.read(256)
    except OSError:
        head = b""
    if head.startswith(TOOL_MARK):
        return _from_elsewhere(head[len(TOOL_MARK):].split(b"\n")[0].decode(), args)
    if is_macho(host):
        return [sys.executable, "-m", "maclayer.macrun", host] + args
    if head.startswith(b"#!") and (own_unix() or b"/usr/bin/env" not in head and depth < 4 and not os.path.isfile(
            head[2:].split(b"\n")[0].strip().split(b" ")[0].decode("utf-8", "replace") or "/")):
        words = head[2:].split(b"\n")[0].decode("utf-8", "replace").strip().split(None, 1)
        if words and words[0].endswith("/env") and len(words) > 1:
            words = words[1].split()
            words = words[1:] if words[0] == "-S" else words
        if words and depth < 4:
            script = name if "/" in name else _guest(host)
            return resolve(map_path, words[0], words + [script] + args, True, env, depth + 1)
    if os.name == "nt":                                   # a Windows program does not know a Mac's paths
        args = [map_path(a) if a.startswith("/") and map_path(a) != a else a for a in args]
        if not head.startswith(b"MZ") and not host.lower().endswith((".bat", ".cmd")):
            return _from_elsewhere("sh", [_guest(host)] + args) if head and b"\0" not in head else None
    return [host] + args


def _guest(path: str) -> str:
    from .libsystem import guest_path_str

    return guest_path_str(path)


def _from_elsewhere(name: str, args: List[str]) -> Optional[List[str]]:
    """Our own tool of a name, or Homebrew's build of the program."""
    from .tools import provided

    if name not in FORMULAS and provided(name, False):
        return _tool(name, args)
    if name in FORMULAS and own_unix():
        from .homebrew import Homebrew

        keg = Homebrew().keg(FORMULAS[name][0])
        if keg is not None and (keg / FORMULAS[name][1]).is_file():
            return [sys.executable, "-m", "maclayer.macrun", str(keg / FORMULAS[name][1])] + args
    return None


PATHS = "MACLAYER_PATHS"                                  # where programs further down find an app that is "in /Applications"


def user_shell() -> str:
    """The user's login shell as the password database has it: a Mac's, or on another Unix one that is there."""
    if own_unix() or os.path.isfile("/bin/zsh"):
        return "/bin/zsh"
    mine = os.environ.get("SHELL", "")
    return mine if os.path.isfile(mine) else "/bin/bash" if os.path.isfile("/bin/bash") else "/bin/sh"


def shared_paths() -> Dict[str, str]:
    """The apps of the programs that started this one: their place on a Mac, and here."""
    import json

    try:
        return {str(k): str(v) for k, v in json.loads(os.environ.get(PATHS, "{}")).items()}
    except (ValueError, AttributeError):
        return {}


def share_path(guest: str, host: str) -> None:
    import json

    os.environ[PATHS] = json.dumps({**shared_paths(), guest: host})


def child_environment(cmd: List[str], argv: List[str], env: Dict[str, str]) -> Dict[str, str]:
    host_env = host_environment(env)
    if cmd[0] == sys.executable:
        if PATHS in os.environ:
            host_env[PATHS] = os.environ[PATHS]
        if argv and cmd[2] == "maclayer.macrun" and argv[0] != Path(cmd[3]).name:
            host_env["MACLAYER_ARGV0"] = argv[0]
        # the child emulator is a host Python process: it needs maclayer itself
        root = str(Path(__file__).resolve().parent.parent.parent)
        host_env["MACLAYER_CHILD"] = "1"
        told(host_env)
        host_env["PYTHONPATH"] = os.pathsep.join(p for p in (root, os.environ.get("PYTHONPATH")) if p)
    return host_env


def start_command(command: List[str], env: Dict[str, str], path_map: Dict[str, str]) -> int:
    """Run a command to its end, for our own tools (env, xargs...)."""
    from .tools import Context

    context = Context(command[0], env=env, path_map={**path_map, **unix_map()})
    cmd = resolve(context.host, command[0], command, True, env)
    if cmd is None:
        sys.stderr.write(f"{command[0]}: No such file or directory\n")
        return 127
    return subprocess.call(cmd, env=child_environment(cmd, command, env))


def shell_command(L, text: str) -> tuple:
    """(command, environment) that runs a line as /bin/sh does."""
    argv = ["sh", "-c", text]
    cmd = resolve(L.m.map_path, "/bin/sh", argv, False, L.m.env)
    if cmd is None:
        raise FileNotFoundError(2, "there is no shell")
    return cmd, child_environment(cmd, argv, dict(L.m.env))


# a program may start another with nothing but its own variables; on Windows hardly anything starts then
_WINDOWS_NEEDS = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
                  "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "USERNAME", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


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
    for k in ("PYTHONPATH", "PYTHONHOME") + (_WINDOWS_NEEDS if os.name == "nt" else ()):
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


@libc("posix_spawn_file_actions_addinherit_np")
def _fa_inherit(L):
    _actions(L).setdefault(L.m.u64(L.arg(0)), []).append(("dup2", L.iarg(1), L.iarg(1)))
    L.ret(0)


@libc("posix_spawn_file_actions_addclose")
def _fa_close(L):
    _actions(L).setdefault(L.m.u64(L.arg(0)), []).append(("close", L.iarg(1)))
    L.ret(0)


@libc("posix_spawn_file_actions_addopen")
def _fa_open(L):
    path = L.m.map_path(L.s(2).decode("utf-8", "replace"))
    _actions(L).setdefault(L.m.u64(L.arg(0)), []).append(("open", L.iarg(1), path, L.iarg(3), L.iarg(4)))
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


@libc("posix_spawnattr_setpgroup")
def _sa_group(L):
    _attrs(L).setdefault(L.m.u64(L.arg(0)), {})["group"] = L.iarg(1)
    L.ret(0)


@libc("posix_spawnattr_setsigdefault", "posix_spawnattr_setsigmask",
      "posix_spawnattr_setqos_class_np", "posix_spawnattr_set_qos_class_np", "responsibility_spawnattrs_setdisclaim")
def _sa_ok(L):
    L.ret(0)


def spawn(L, path_arg: str, argv: List[str], env: Dict[str, str], actions: list, search: bool, more_files: bool = True,
          wishes: Optional[Dict[str, object]] = None):
    """Starts a program: (its process id, 0) or (None, the error). wishes: its session, group and terminal (see ttys)."""
    from . import ttys
    from .filelocks import open_file
    from .inherit import hand_over, inherited

    cmd = resolve(L.m.map_path, path_arg, argv or [path_arg], search, env)
    if cmd is None:
        return None, ENOENT
    fds = {0: None, 1: None, 2: None, **L.fds}
    cwd = None
    opened, named = [], set()                             # (named: what the actions give the program, whatever else it gets)
    for act in actions:
        if act[0] == "dup2":
            src = fds.get(act[1], L.fds.get(act[1]))
            if src is None:
                return None, EBADF
            fds[act[2]] = src
            named.add(act[2])
        elif act[0] == "close":
            fds[act[1]] = None
        elif act[0] == "open":
            flags = act[3]
            try:
                fh, _waits = open_file(ttys.host_name(act[2]), flags, act[4])
            except OSError as e:
                return None, L.errno_from(e)
            opened.append(fh)
            fds[act[1]] = GuestFile(fh, act[2], flags & 3 != 1, flags & 3 != 0, act[1])
            named.add(act[1])
        elif act[0] == "chdir":
            cwd = act[1]

    def stream(i):
        f = fds.get(i)
        if f is None or f.fh is None or os.name == "nt" and (hasattr(f.fh, "sock") or hasattr(f.fh, "handles")):
            return subprocess.DEVNULL                     # (what those are goes along with the other files)
        try:
            f.fh.flush()
        except (OSError, ValueError, AttributeError):
            pass
        try:
            return f.fh.fileno()
        except (OSError, ValueError, AttributeError):
            return None

    L.flush_all()
    host_env = child_environment(cmd, argv, env)
    files = {n: f for n, f in inherited(L, fds, named).items() if more_files or n in named}
    cmd, extra, more_env = hand_over(files, cmd[0] == sys.executable, cmd, ttys.as_text(wishes))
    host_env.update(more_env)
    after = extra.pop("after", None)
    ends = [f.fh for f in (fds.get(0), fds.get(1), fds.get(2)) if hasattr(getattr(f, "fh", None), "master")]
    try:
        if ends:                                          # (Windows: in a pseudo-terminal, see conpty)
            from .conpty import ATTACH

            host_env[ATTACH] = ends[0].tty
            passed = extra["startupinfo"].lpAttributeList["handle_list"] if "startupinfo" in extra else []
            proc = ends[0].console.start(cmd, host_env, cwd, passed)
        else:
            proc = subprocess.Popen(cmd, stdin=stream(0), stdout=stream(1), stderr=stream(2), env=host_env, cwd=cwd, **extra)
        if after is not None:
            after(proc.pid)
    except OSError as e:
        if after is not None:
            after(0)
        return None, L.errno_from(e)
    finally:
        for fh in opened:
            fh.close()
    _children(L)[proc.pid] = proc
    if L.m.__dict__.get("signals") is not None and L.forked is None:
        L.m.signals.watch(proc)
    return proc.pid, 0


@libc("posix_spawn", "posix_spawnp")
def _posix_spawn(L):
    path = L.s(1).decode("utf-8", "replace")
    acts = _actions(L).get(L.m.u64(L.arg(2)), []) if L.arg(2) else []
    flags = _attrs(L).get(L.m.u64(L.arg(3)), {}).get("flags", 0) if L.arg(3) else 0
    # (0x4000: POSIX_SPAWN_CLOEXEC_DEFAULT, only what the actions name is passed on)
    wishes = {"session": bool(flags & 0x400), "group": _attrs(L).get(L.m.u64(L.arg(3)), {}).get("group", 0) if flags & 2 else None}
    pid, err = spawn(L, path, _argv(L, L.arg(4)), _env_list(L, L.arg(5)), acts,
                     search=L.stub_kind == "posix_spawnp", more_files=not flags & 0x4000, wishes=wishes if flags & 0x402 else None)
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
        from .signals import from_host_signal

        return from_host_signal(-code) & 0x7F
    return (code & 0xFF) << 8


def _stopped(proc) -> int:
    """The status of a child that a signal has stopped (told once), or 0. One that has ended is noted as such."""
    if getattr(proc, "returncode", 0) is not None:
        return 0
    try:
        pid, status = os.waitpid(proc.pid, os.WNOHANG | os.WUNTRACED)
    except ChildProcessError:
        return 0
    if pid and os.WIFSTOPPED(status):
        from .signals import from_host_signal

        return from_host_signal(os.WSTOPSIG(status)) << 8 | 0x7F
    if pid:
        proc.returncode = -os.WTERMSIG(status) if os.WIFSIGNALED(status) else os.WEXITSTATUS(status)
    return 0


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
    stops = bool(options & 2) and os.name != "nt"          # WUNTRACED
    while True:
        for p, proc in candidates:
            stopped = _stopped(proc) if stops else 0
            if stopped:
                if status_ptr:
                    L.m.write(status_ptr, struct.pack("<i", stopped))
                return L.ret(p)
            code = proc.poll()
            if code is not None or (not options & WNOHANG and len(candidates) == 1 and not others and not stops):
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


def _become(L, path: str, argv: List[str], env: Dict[str, str], search: bool) -> Optional[int]:
    """This process turns into another program: it keeps its number, and its place in the terminal's session (a shell that is not the
    first there is stopped by the system). Where that can be done; else None, or the error."""
    if os.name == "nt":
        return None
    import fcntl
    import signal

    from .inherit import hand_over, inherited

    cmd = resolve(L.m.map_path, path, argv or [path], search, env)
    if cmd is None:
        return ENOENT
    fds = {0: None, 1: None, 2: None, **L.fds}
    L.flush_all()
    cmd, extra, more_env = hand_over(inherited(L, fds, set()), cmd[0] == sys.executable, cmd)
    passed = extra.pop("pass_fds", ())
    if extra or any(fd < 3 for fd in passed):
        return None
    ends = []
    for n in (0, 1, 2):
        try:
            fds[n].fh.flush()
        except (OSError, ValueError, AttributeError):
            pass
        try:
            ends.append(fcntl.fcntl(fds[n].fh.fileno(), fcntl.F_DUPFD_CLOEXEC, 64))
        except (OSError, ValueError, AttributeError):
            ends.append(os.open(os.devnull, os.O_RDWR | os.O_CLOEXEC))
    host_env = {**child_environment(cmd, argv, env), **more_env}
    sys.stdout.flush()
    sys.stderr.flush()
    for n, fd in enumerate(ends):
        os.dup2(fd, n)
    for fd in passed:
        os.set_inheritable(fd, True)
    for name in ("SIGPIPE", "SIGXFSZ"):                    # (Python ignores them, and that would be passed on)
        if hasattr(signal, name) and signal.getsignal(getattr(signal, name)) == signal.SIG_IGN and not _ignored(L, getattr(signal, name)):
            signal.signal(getattr(signal, name), signal.SIG_DFL)
    try:
        os.execvpe(cmd[0], cmd, host_env)
    except OSError as e:
        return L.errno_from(e)


def _ignored(L, sig: int) -> bool:
    s = L.m.__dict__.get("signals")
    return s is not None and s.handlers.get(sig, (0,))[0] == 1


def _exec_program(L, path: str, argv: List[str], env: Dict[str, str], search: bool) -> None:
    """exec: after a fork, the child becomes the program; without one, run it, then exit with its status
    (which is what whoever started this program sees)."""
    from .runtime import GuestExit

    if L.forked is not None:
        from .forking import exec_child

        exec_child(L, path, argv, env, search)
        return
    err = _become(L, path, argv, env, search)
    if err:
        L.set_errno(err)
        return L.ret(-1)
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

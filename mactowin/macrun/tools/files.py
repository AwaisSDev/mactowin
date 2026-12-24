"""Tools that work on files and folders."""

from __future__ import annotations

import fnmatch
import os
import posixpath
import re
import shutil
import stat
import subprocess
import time
from typing import List

from . import ToolError, options, reason, tool


def _names(flags) -> str:
    return "".join(o.lstrip("-") for o, _v in flags if not o.startswith("--"))


def _need(c, args: List[str], n: int, usage: str) -> None:
    if len(args) < n:
        raise ToolError(f"usage: {c.name} {usage}", 64)


def _writable(path: str) -> None:
    """Windows does not remove what is read-only."""
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def remove(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        def again(fn, p, _e):
            _writable(p)
            fn(p)
        shutil.rmtree(path, onerror=again)
        return
    try:
        os.remove(path)
    except PermissionError:
        _writable(path)
        os.remove(path)


def copy(source: str, target: str, keep: bool = True) -> None:
    """A file, folder or link; into a folder that is there already."""
    if os.path.islink(source):
        if os.path.lexists(target):
            os.remove(target)
        os.symlink(os.readlink(source), target)
    elif os.path.isdir(source):
        os.makedirs(target, exist_ok=True)
        for name in os.listdir(source):
            copy(os.path.join(source, name), os.path.join(target, name), keep)
        if keep:
            shutil.copystat(source, target)
    else:
        if os.path.islink(target):
            target = os.path.realpath(target)
        (shutil.copy2 if keep else shutil.copy)(source, target)


@tool("cp")
def cp(c, argv):
    flags, args = options(argv, "RrafinpPLHXcv")
    f = _names(flags)
    _need(c, args, 2, "[-Rafinpv] source ... target")
    recursive, keep = any(x in f for x in "Rra"), "p" in f or "a" in f
    return _each_into(c, args, lambda s, t: _cp_one(c, s, t, recursive, keep, f))


def _cp_one(c, source, target, recursive, keep, f) -> None:
    if not os.path.lexists(source):
        raise FileNotFoundError(2, "", source)
    if os.path.isdir(source) and not recursive:
        raise ToolError(f"{c.guest(source)} is a directory (not copied).")
    if "n" in f and os.path.lexists(target):
        return
    if os.path.exists(target) and os.path.exists(source) and os.path.samefile(source, target):
        raise ToolError(f"{c.guest(source)} and {c.guest(target)} are identical (not copied).")
    if "a" not in f and "P" not in f and os.path.islink(source) and not recursive:
        source = os.path.realpath(source)
    copy(source, target, keep)


def _each_into(c, args, work) -> int:
    """For cp, mv and ln: each file to the target, or into it if it is a folder."""
    *sources, last = args
    into, code = c.host(last), 0
    folder = os.path.isdir(into)
    if len(sources) > 1 and not folder:
        raise ToolError(f"{last} is not a directory", 64)
    for s in sources:
        here = c.host(s.rstrip("/") or "/") if not s.endswith("/.") else c.host(s)
        name = posixpath.basename(s.rstrip("/"))
        target = os.path.join(into, name) if folder and name not in (".", "..") else into
        try:
            work(here, target)
        except ToolError as e:
            c.complain(str(e))
            code = 1
        except OSError as e:
            c.complain(f"{s}: {reason(e)}")
            code = 1
    return code


@tool("mv")
def mv(c, argv):
    flags, args = options(argv, "finv")
    f = _names(flags)
    _need(c, args, 2, "[-finv] source ... target")

    def move(source, target):
        if not os.path.lexists(source):
            raise FileNotFoundError(2, "", source)
        if os.path.lexists(target):
            if "n" in f:
                return
            if not os.path.samefile(source, target) and not os.path.isdir(source) and not os.path.isdir(target):
                os.replace(source, target)
                return
            if os.path.isdir(target) and os.listdir(target):
                raise ToolError(f"rename {c.guest(source)} to {c.guest(target)}: Directory not empty")
            remove(target)
        shutil.move(source, target)
    return _each_into(c, args, move)


@tool("ln")
def ln(c, argv):
    flags, args = options(argv, "sfhinvFPL")
    f = _names(flags)
    _need(c, args, 1, "[-sfhinv] source ... target")
    if len(args) == 1:
        args = args + ["."]

    *sources, last = args
    into, folder = c.host(last), os.path.isdir(c.host(last)) and not ("h" in f or "n" in f) or last == "."
    for s in sources:
        target = os.path.join(into, posixpath.basename(s.rstrip("/"))) if folder else into
        if "f" in f and os.path.lexists(target) and not os.path.isdir(target):
            os.remove(target)
        if "s" in f:
            what = c.host(s) if s.startswith("/") else s
            try:
                os.symlink(what, target, target_is_directory=os.path.isdir(os.path.join(os.path.dirname(target), what)))
            except OSError:
                if os.name != "nt":
                    raise
                there = os.path.join(os.path.dirname(target), what)    # Windows lets only some users make links
                if not os.path.exists(there):
                    raise
                copy(there, target)
        else:
            os.link(c.host(s), target)
    return 0


@tool("rm", "unlink")
def rm(c, argv):
    flags, args = options(argv, "dfiPRrvWx")
    f, code = _names(flags), 0
    for a in args:
        path = c.host(a)
        if posixpath.basename(a.rstrip("/")) in (".", "..") or not a.strip("/"):
            c.complain('"." and ".." may not be removed' if a.strip("/") else '"/" may not be removed')
            code = 1
            continue
        if not os.path.lexists(path):
            if "f" not in f:
                c.complain(f"{a}: No such file or directory")
                code = 1
            continue
        if os.path.isdir(path) and not os.path.islink(path) and not ("r" in f or "R" in f):
            c.complain(f"{a}: is a directory")
            code = 1
            continue
        try:
            remove(path)
            if "v" in f:
                c.line(a)
        except OSError as e:
            c.complain(f"{a}: {reason(e)}")
            code = 1
    return code


@tool("mkdir")
def mkdir(c, argv):
    flags, args = options(argv, "pvm:")
    f, code = _names(flags), 0
    _need(c, args, 1, "[-pv] [-m mode] directory_name ...")
    for a in args:
        try:
            os.makedirs(c.host(a), exist_ok=True) if "p" in f else os.mkdir(c.host(a))
        except OSError as e:
            c.complain(f"{a}: {reason(e)}")
            code = 1
    return code


@tool("rmdir")
def rmdir(c, argv):
    _flags, args = options(argv, "pv")
    code = 0
    for a in args:
        try:
            os.rmdir(c.host(a))
        except OSError as e:
            c.complain(f"{a}: {'Directory not empty' if os.path.isdir(c.host(a)) else reason(e)}")
            code = 1
    return code


@tool("touch")
def touch(c, argv):
    flags, args = options(argv, "acfhmr:t:d:A:")
    when = None
    for o, v in flags:
        if o == "-r":
            st = os.stat(c.host(v))
            when = (st.st_atime, st.st_mtime)
        elif o == "-t":                                   # [[CC]YY]MMDDhhmm[.SS]
            digits, _, seconds = v.partition(".")
            form = {12: "%Y%m%d%H%M", 10: "%y%m%d%H%M", 8: "%m%d%H%M"}.get(len(digits))
            if form is None:
                raise ToolError("out of range or illegal time specification: [[CC]YY]MMDDhhmm[.SS]")
            t = time.strptime(digits, form)
            t = (time.localtime().tm_year if len(digits) == 8 else t.tm_year,) + tuple(t)[1:5] + (int(seconds or 0),) + \
                tuple(t)[6:8] + (-1,)
            when = (time.mktime(t),) * 2
    for a in args:
        path = c.host(a)
        if not os.path.exists(path):
            if ("-c", "") in flags:
                continue
            open(path, "ab").close()
        os.utime(path, when)
    return 0


@tool("chmod")
def chmod(c, argv):
    args = [a for a in argv if a not in ("-R", "-f", "-v", "-h")]
    _need(c, args, 2, "[-R] mode file ...")
    mode, code = args[0], 0
    for a in args[1:]:
        top = c.host(a)
        every = [top] + ([os.path.join(d, n) for d, ds, fs in os.walk(top) for n in ds + fs] if "-R" in argv else [])
        for path in every:
            try:
                os.chmod(path, new_mode(mode, os.stat(path).st_mode))
            except OSError as e:
                if "-f" not in argv:
                    c.complain(f"{a}: {reason(e)}")
                    code = 1
    return code


def new_mode(text: str, now: int) -> int:
    """755, u+x, a-w, go=r..."""
    if re.fullmatch(r"[0-7]+", text):
        return int(text, 8)
    mode = stat.S_IMODE(now)
    for part in text.split(","):
        m = re.fullmatch(r"([ugoa]*)([-+=])([rwxXst]*)", part)
        if m is None:
            raise ToolError(f"Invalid file mode: {text}")
        who, how, what = m.groups()
        bits = sum({"r": 4, "w": 2, "x": 1}.get(x, 0) for x in set(what))
        if "X" in what and (stat.S_ISDIR(now) or mode & 0o111):
            bits |= 1
        for person, shift in (("u", 6), ("g", 3), ("o", 0)):
            if not who or "a" in who or person in who:
                mode = mode | bits << shift if how == "+" else mode & ~(bits << shift) if how == "-" else \
                    mode & ~(7 << shift) | bits << shift
    return mode


@tool("chown", "chgrp", "chflags", "SetFile")
def chown(_c, _argv):
    return 0                                              # one user, no Finder flags


def _mode_text(st) -> str:
    return stat.filemode(st.st_mode)


@tool("ls")
def ls(c, argv):
    flags, args = options(argv, "1AaBCcdeFfGghiklmnOoPpqRrSsTtuvWwx@")
    f, code = _names(flags), 0

    def order(names, folder):
        if "f" in f:
            return names
        def newest_or_largest(n):
            st = os.lstat(os.path.join(folder, n))
            return -(st.st_size if "S" in f else st.st_mtime), n
        return sorted(names, key=newest_or_largest if "t" in f or "S" in f else None, reverse="r" in f)

    def show(folder, names):
        rows = []
        for n in names:
            path = os.path.join(folder, n) if folder else c.host(n)
            st = os.lstat(path)
            mark = ("/" if stat.S_ISDIR(st.st_mode) else "@" if stat.S_ISLNK(st.st_mode) else
                    "*" if st.st_mode & 0o111 else "") if "F" in f else "/" if "p" in f and stat.S_ISDIR(st.st_mode) else ""
            if "l" in f or "n" in f or "o" in f or "g" in f:
                recent = abs(time.time() - st.st_mtime) < 182 * 86400
                when = time.strftime("%b %e %H:%M" if recent and os.name != "nt" else "%b %d %H:%M" if recent else "%b %d  %Y",
                                     time.localtime(st.st_mtime))
                size = _human(st.st_size) if "h" in f else str(st.st_size)
                user = c.env.get("USER") or c.env.get("USERNAME") or "user"
                link = f" -> {c.guest(os.readlink(path))}" if stat.S_ISLNK(st.st_mode) else ""
                rows.append((_mode_text(st), str(st.st_nlink), user, "staff", size, when, n + mark + link))
            else:
                rows.append((n + mark,))
        if rows and len(rows[0]) > 1:
            wide = [max(len(r[i]) for r in rows) for i in range(6)]
            for r in rows:
                c.line(f"{r[0]}  {r[1]:>{wide[1]}} {r[2]:<{wide[2]}}  {r[3]:<{wide[3]}}  {r[4]:>{wide[4]}} {r[5]:>{wide[5]}} {r[6]}")
        else:
            for r in rows:
                c.line(r[0])

    def inside(folder):
        names = os.listdir(folder)
        if "a" in f:
            names += [".", ".."]
        return order([n for n in names if not n.startswith(".") or "a" in f or "A" in f], folder)

    plain, folders = [], []
    for a in args or ["."]:
        path = c.host(a)
        if not os.path.lexists(path):
            c.complain(f"{a}: No such file or directory")
            code = 1
        elif os.path.isdir(path) and "d" not in f:
            folders.append(a)
        else:
            plain.append(a)
    show("", plain)
    first = not plain
    while folders:
        a = folders.pop(0)
        if len(args) > 1 or "R" in f:
            c.out(("" if first else "\n") + f"{a}:\n")
        first = False
        names = inside(c.host(a))
        show(c.host(a), names)
        if "R" in f:
            folders[:0] = [posixpath.join(a, n) for n in names if n not in (".", "..") and
                           os.path.isdir(os.path.join(c.host(a), n)) and not os.path.islink(os.path.join(c.host(a), n))]
    return code


def _human(n: float) -> str:
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024 or unit == "T":
            return f"{n:.0f}{unit}" if unit == "B" or n >= 10 else f"{n:.1f}{unit}"
        n /= 1024
    return ""


@tool("du")
def du(c, argv):
    flags, args = options(argv, "HLPacd:ghkmnrstxI:")
    f = _names(flags)
    deepest = next((int(v) for o, v in flags if o == "-d"), 0 if "s" in f else 1 << 30)

    def text(n):
        return _human(n) if "h" in f else str(-(-n // (1024 if "k" in f else 1 << 20 if "m" in f else 512)))

    def measure(path, shown, depth):
        try:
            st = os.lstat(path)
        except OSError:
            return 0
        total = -(-st.st_size // 4096) * 4096
        folder = stat.S_ISDIR(st.st_mode)
        if folder:
            total = sum(measure(os.path.join(path, n), posixpath.join(shown, n), depth + 1) for n in sorted(os.listdir(path)))
        if depth <= deepest and (folder or "a" in f or depth == 0):
            c.line(f"{text(total)}\t{shown}")
        return total
    for a in args or ["."]:
        measure(c.host(a), a, 0)
    return 0


@tool("df")
def df(c, argv):
    unit = 1024 if any("k" in a for a in argv if a.startswith("-")) else 512
    human = any("h" in a for a in argv if a.startswith("-"))
    total, used, free = shutil.disk_usage(c.host(next((a for a in argv if not a.startswith("-")), ".")))
    show = _human if human else lambda n: str(n // unit)
    c.line(f"Filesystem  {'Size' if human else f'{unit}-blocks'}  Used  Available Capacity  Mounted on")
    c.line(f"/dev/disk1s1  {show(total)}  {show(used)}  {show(free)}  {100 * used // max(1, total)}%  /")
    return 0


@tool("basename")
def basename(c, argv):
    _need(c, argv, 1, "string [suffix]")
    if argv[0] == "-a":
        names, suffix = argv[1:], ""
    else:
        names, suffix = argv[:1], argv[1] if len(argv) > 1 else ""
    for n in names:
        base = posixpath.basename(n.rstrip("/")) or ("/" if n else "")
        c.line(base[:-len(suffix)] if suffix and base.endswith(suffix) and base != suffix else base)
    return 0


@tool("dirname")
def dirname(c, argv):
    _need(c, argv, 1, "string [...]")
    for n in argv:
        c.line(posixpath.dirname(n.rstrip("/")) or ("/" if n.startswith("/") else "."))
    return 0


@tool("readlink", "realpath")
def readlink(c, argv):
    flags, args = options(argv, "fnq")
    f, code = _names(flags), 0
    for a in args or ["."]:
        path = c.host(a)
        if c.name == "readlink" and "f" not in f:
            if not os.path.islink(path):
                return 1
            c.out(c.guest(os.readlink(path)) + ("" if "n" in f else "\n"))
        elif not os.path.exists(path):
            c.complain(f"{a}: No such file or directory")
            code = 1
        else:
            c.out(c.guest(os.path.realpath(path)) + ("" if "n" in f else "\n"))
    return code


@tool("pwd")
def pwd(c, _argv):
    c.line(c.guest(os.getcwd()))
    return 0


@tool("mktemp")
def mktemp(c, argv):
    import secrets

    flags, args = options(argv, "dqt:up:", ("directory", "tmpdir="))
    f = _names(flags)
    base = c.env.get("TMPDIR", "/tmp").rstrip("/")
    prefix = next((v for o, v in flags if o == "-t"), "tmp")
    for template in args or [f"{base}/{prefix}.XXXXXXXX"]:
        run_of_x = re.search(r"X+$", template)
        for _ in range(100):
            path = template[:run_of_x.start()] + secrets.token_hex(16)[:len(run_of_x.group(0))] if run_of_x else template
            try:
                if "d" in f or ("--directory", "") in flags:
                    os.mkdir(c.host(path), 0o700)
                elif "u" not in f:
                    os.close(os.open(c.host(path), os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
                c.line(path)
                break
            except FileExistsError:
                if run_of_x is None:
                    raise
    return 0


@tool("xattr")
def xattr(c, argv):
    """-l, -p name, -w name value, -d name, -c, with -r for all in a folder."""
    from .. import file_attributes as at

    flags, args = options(argv, "lpwdcrsvxhz")
    f, code = _names(flags), 0
    names = args[:2] if "w" in f else args[:1] if "p" in f or "d" in f else []
    files = args[len(names):]
    for a in files:
        top = c.host(a)
        every = [top] + ([os.path.join(d, n) for d, ds, fs in os.walk(top) for n in ds + fs] if "r" in f else [])
        for path in every:
            if not os.path.lexists(path):
                c.complain(f"No such file: {a}")
                return 1
            have = at.names(path)
            label = f"{c.guest(path)}: " if len(files) > 1 or "r" in f else ""
            if "w" in f:
                at.put(path, names[0], names[1].encode())
            elif "p" in f or "d" in f:
                if names[0] not in have:
                    if "r" not in f:
                        c.complain(f"{a}: No such xattr: {names[0]}")
                        code = 1
                elif "d" in f:
                    at.remove(path, names[0])
                else:
                    c.line(label + _attribute_text(at.get(path, names[0])))
            elif "c" in f:
                for n in have:
                    at.remove(path, n)
            else:
                for n in have:
                    c.line(label + (f"{n}: {_attribute_text(at.get(path, n))}" if "l" in f else n))
    return code


def _attribute_text(value: bytes) -> str:
    try:
        text = value.decode("utf-8")
        if "\0" not in text:
            return text
    except UnicodeDecodeError:
        pass
    return value.hex(" ").upper()


# ======================================================================= find and xargs

@tool("find")
def find(c, argv):
    """The common tests: -name -iname -path -type -size -mtime -newer -empty -maxdepth -mindepth -not -o ( ), and
    -print -print0 -delete -exec -prune."""
    tops = []
    while argv and argv[0][:1] not in ("-", "(", "!"):
        tops.append(argv.pop(0))
    limits = {"-maxdepth": 1 << 30, "-mindepth": 0}
    words, i = [], 0
    while i < len(argv):
        if argv[i] in limits:
            limits[argv[i]] = int(argv[i + 1])
            i += 2
        else:
            if argv[i] != "-depth":
                words.append(argv[i])
            i += 1
    acts = [w for w in words if w in ("-print", "-print0", "-delete", "-exec", "-execdir", "-quit", "-ls")]
    state = {"code": 0, "stop": False, "prune": False}
    batches = {}
    test = _expression(c, words, state, batches) if words else (lambda *_: True)

    def visit(path, shown, depth):
        if state["stop"]:
            return
        try:
            st = os.lstat(path)
        except OSError as e:
            c.complain(f"{shown}: {reason(e)}")
            state["code"] = 1
            return
        state["prune"] = False
        last = "-delete" in acts                          # (the inside first)
        if not last and depth >= limits["-mindepth"] and test(path, shown, st, depth) and not acts:
            c.line(shown)
        pruned = state["prune"]
        if stat.S_ISDIR(st.st_mode) and depth < limits["-maxdepth"] and not pruned:
            for n in sorted(os.listdir(path)):
                visit(os.path.join(path, n), shown.rstrip("/") + "/" + n if shown != "/" else "/" + n, depth + 1)
        if last and depth >= limits["-mindepth"]:
            test(path, shown, st, depth)
    for t in tops or ["."]:
        visit(c.host(t), t, 0)
    for command, files in batches.items():
        if files:
            _start(c, [w for w in command if w != "{}"] + files)
    return state["code"]


def _start(c, command: List[str]) -> int:
    """Run a program for find and xargs, ours or another."""
    import shutil as sh

    from . import TOOLS, run

    c.stdout.flush()
    name = posixpath.basename(command[0])
    if name in TOOLS and (os.name == "nt" or sh.which(command[0]) is None):
        return run(name, command[1:], type(c)(name, stdout=c.stdout, stderr=c.stderr, env=c.env, path_map=c.path_map))
    call = [c.host(command[0]) if "/" in command[0] else command[0]] + command[1:]
    try:
        if _fd(c.stdout) is not None and _fd(c.stderr) is not None:
            return subprocess.call(call, stdout=c.stdout, stderr=c.stderr)
        done = subprocess.run(call, capture_output=True)
        c.stdout.write(done.stdout)
        c.stderr.write(done.stderr)
        return done.returncode
    except OSError:
        c.complain(f"{command[0]}: No such file or directory")
        return 127


def _fd(stream):
    try:
        return stream.fileno()
    except (OSError, ValueError, AttributeError):
        return None


def _number(text: str, value: float) -> bool:
    n = float(text.lstrip("+-"))
    return value > n if text[0] == "+" else value < n if text[0] == "-" else value == n


def _expression(c, words: List[str], state, batches):
    at = [0]

    def peek():
        return words[at[0]] if at[0] < len(words) else None

    def take():
        at[0] += 1
        if at[0] > len(words):
            raise ToolError("requires additional arguments", 1)
        return words[at[0] - 1]

    def any_of():
        parts = [all_of()]
        while peek() in ("-o", "-or"):
            take()
            parts.append(all_of())
        return lambda *a: any(p(*a) for p in parts)

    def all_of():
        parts = [one()]
        while peek() not in (None, ")", "-o", "-or"):
            if peek() in ("-a", "-and"):
                take()
            parts.append(one())
        return lambda *a: all(p(*a) for p in parts)

    def one():
        w = take()
        if w in ("!", "-not"):
            inner = one()
            return lambda *a: not inner(*a)
        if w == "(":
            inner = any_of()
            take()
            return inner
        if w in ("-name", "-iname", "-path", "-ipath", "-wholename"):
            pattern, whole, fold = take(), "path" in w or w == "-wholename", w.startswith("-i")
            rx = re.compile(fnmatch.translate(pattern), re.I if fold else 0)
            return lambda p, s, st, d: bool(rx.match(s if whole else posixpath.basename(s.rstrip("/")) or s))
        if w in ("-regex", "-iregex"):
            rx = re.compile(take(), re.I if w == "-iregex" else 0)
            return lambda p, s, st, d: bool(rx.fullmatch(s))
        if w == "-type":
            check = {"f": stat.S_ISREG, "d": stat.S_ISDIR, "l": stat.S_ISLNK, "s": stat.S_ISSOCK, "p": stat.S_ISFIFO}[take()]
            return lambda p, s, st, d: check(st.st_mode)
        if w == "-empty":
            return lambda p, s, st, d: not os.listdir(p) if stat.S_ISDIR(st.st_mode) else st.st_size == 0
        if w == "-size":
            text = take()
            unit = {"c": 1, "k": 1024, "M": 1 << 20, "G": 1 << 30}.get(text[-1], 512)
            amount = text[:-1] if text[-1].isalpha() else text
            return lambda p, s, st, d: _number(amount, -(-st.st_size // unit))
        if w in ("-mtime", "-mmin", "-ctime", "-atime", "-cmin", "-amin"):
            amount, unit = take(), 60 if w.endswith("min") else 86400
            field = "st_" + w[1] + "time"
            return lambda p, s, st, d: _number(amount, (time.time() - getattr(st, field)) // unit)
        if w == "-newer":
            when = os.stat(c.host(take())).st_mtime
            return lambda p, s, st, d: st.st_mtime > when
        if w == "-perm":
            wanted = take()
            bits = int(wanted.lstrip("+-/"), 8)
            return lambda p, s, st, d: (st.st_mode & bits == bits if wanted[0] == "-" else bool(st.st_mode & bits)
                                        if wanted[0] in "+/" else stat.S_IMODE(st.st_mode) == bits)
        if w in ("-print", "-print0"):
            end = b"\0" if w.endswith("0") else b"\n"

            def show(p, s, st, d):
                c.out(s)
                c.out(end)
                return True
            return show
        if w == "-prune":
            def prune(*_a):
                state["prune"] = True
                return True
            return prune
        if w == "-quit":
            def stop(*_a):
                state["stop"] = True
                return True
            return stop
        if w == "-delete":
            def delete(p, s, st, d):
                if s != ".":
                    remove(p) if not stat.S_ISDIR(st.st_mode) else os.rmdir(p)
                return True
            return delete
        if w in ("-exec", "-execdir", "-ok"):
            command = []
            while (x := take()) not in (";", "+"):
                command.append(x)
            if x == "+":
                batches[tuple(command)] = []

                def gather(p, s, st, d):
                    batches[tuple(command)].append(s)
                    return True
                return gather
            return lambda p, s, st, d: _start(c, [y.replace("{}", s) for y in command]) == 0
        if w in ("-true", "-follow", "-xdev", "-mount", "-x"):
            return lambda *_a: True
        raise ToolError(f"{w}: unknown primary or operator")
    return any_of()


@tool("xargs")
def xargs(c, argv):
    import shlex

    flags, command = options(argv, "0oprtE:I:J:L:n:P:R:S:s:")
    have = dict(flags)
    data = c.stdin.read().decode("utf-8", "surrogateescape")
    if "-0" in have:
        words = [w for w in data.split("\0") if w]
    elif "-I" in have:
        words = [ln.strip() for ln in data.split("\n") if ln.strip()]
    else:
        words = shlex.split(data)
    command = command or ["echo"]
    if "-I" in have:
        calls = [[w.replace(have["-I"], x) for w in command] for x in words]
    elif not words:
        calls = []
    else:
        n = int(have.get("-n") or have.get("-L") or 5000)
        calls = [command + words[i:i + n] for i in range(0, len(words), n)]
    codes = []
    for call in calls:
        if "-t" in have:
            c.stderr.write((" ".join(call) + "\n").encode())
        codes.append(_start(c, call))
    return 127 if 127 in codes else 1 if any(codes) else 0

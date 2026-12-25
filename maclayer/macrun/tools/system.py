"""Tools about the system: opening things, preferences, versions, programs that run."""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import plistlib
import posixpath
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

from . import TOOLS, ToolError, options, tool

VERSION, BUILD, DARWIN = "15.0", "24A335", "24.0.0"        # as the C library reports them (see posix)


# ======================================================================= open

def _quiet() -> bool:
    return bool(os.environ.get("MACLAYER_NO_OPEN")) or os.environ.get("MACLAYER_GUI") == "image"


def _start(command: List[str], env: Dict[str, str], wait: bool) -> int:
    root = str(Path(__file__).resolve().parents[3])
    env = dict(env, PYTHONPATH=os.pathsep.join(p for p in (root, env.get("PYTHONPATH")) if p))
    proc = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL)
    return proc.wait() if wait else 0


def program_named(c, name: str) -> Optional[str]:
    """The .app of a name or path, where programs are kept."""
    if "/" in name:
        return name if os.path.isdir(c.host(name)) else None
    app = name if name.endswith(".app") else name + ".app"
    for folder in ("/Applications", "/Applications/Utilities", c.env.get("HOME", "") + "/Applications"):
        if os.path.isdir(c.host(f"{folder}/{app}")):
            return f"{folder}/{app}"
    return None


@tool("open", "xed")
def open_(c, argv):
    """open file ..., open address, -a program, -R (show it), -e and -t (text), -W (wait), --args ..."""
    after = []
    if "--args" in argv:
        after = argv[argv.index("--args") + 1:]
        argv = argv[:argv.index("--args")]
    flags, args = options(argv, "a:b:etfFWRnghjs:u:i:o:", ("stdin=", "stdout=", "stderr=", "env=", "background", "hide", "new",
                                                          "wait-apps", "reveal", "fresh", "arch="), anywhere=True)
    have = dict(flags)
    env = dict(c.env)
    for o, v in flags:
        if o == "--env":
            k, _, x = v.partition("=")
            env[k] = x
    wait = "-W" in have or "--wait-apps" in have
    if "-u" in have:
        args.append(have["-u"])
    if "-f" in have:
        import tempfile

        with tempfile.NamedTemporaryFile("wb", suffix=".txt", delete=False) as f:
            f.write(c.stdin.read())
        args.append(c.guest(f.name))
    apps = [a for a in args if a.rstrip("/").endswith(".app") and os.path.isdir(c.host(a))]
    if "-a" in have:
        app = program_named(c, have["-a"])
        if app is None:
            if have["-a"] in ("Finder", "Safari", "TextEdit", "Preview", "Terminal", "Google Chrome", "Firefox"):
                app = ""                                  # the host has its own for that
            else:
                raise ToolError(f"Unable to find application named '{have['-a']}'")
        if app:
            if _quiet():
                c.stderr.write(f"[open] {app} {' '.join(args + after)}\n".encode())
                return 0
            return _start([sys.executable, "-m", "maclayer", "run", c.host(app)] + [c.host(a) for a in args] + after, env, wait)
    if not args and "-b" not in have:
        raise ToolError("usage: open [-a program] [-R] [file or address ...]")
    code = 0
    for a in args:
        address = re.match(r"[A-Za-z][A-Za-z0-9+.-]+:", a) is not None and not os.path.exists(c.host(a))
        if a.startswith("file://"):
            from urllib.parse import unquote

            a, address = unquote(a[7:]), False
        if not address and not os.path.lexists(c.host(a)):
            c.complain(f"The file {a} does not exist.")
            code = 1
            continue
        target = a if address else os.path.abspath(c.host(a))
        if _quiet():
            c.stderr.write(f"[open] {'show ' if '-R' in have else ''}{a}\n".encode())
        elif a in apps:
            code |= _start([sys.executable, "-m", "maclayer", "run", target] + after, env, wait)
        else:
            code |= _with_host(target, "-R" in have or "--reveal" in have, "-e" in have or "-t" in have)
    return code


def _with_host(target: str, reveal: bool, as_text: bool) -> int:
    try:
        if os.name == "nt":
            if reveal:
                subprocess.Popen(["explorer", "/select,", target])
            elif as_text:
                subprocess.Popen(["notepad", target])
            else:
                os.startfile(target)                      # type: ignore[attr-defined]
        else:
            opener = shutil.which("xdg-open") or shutil.which("open")
            if opener is None:
                return 1
            subprocess.Popen([opener, os.path.dirname(target) if reveal else target], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        return 0
    except OSError:
        return 1


# ======================================================================= preferences

def _store() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    return os.path.join(base, "maclayer", "defaults")


def load_plist(data: bytes):
    from ..foundation_plist import load_plist as load

    value, form = load(data)
    if not form:
        raise ValueError("Unexpected character at line 1")
    return value


class Domain:
    """The preferences of a program (as maclayer's NSUserDefaults keeps them), or a property list file."""

    def __init__(self, c, name: str):
        self.name = {"-g": "NSGlobalDomain", "-globalDomain": "NSGlobalDomain", "Apple Global Domain": "NSGlobalDomain"}.get(name, name)
        self.file = None
        if "/" in name:
            path = c.host(name)
            self.file = path if path.endswith(".plist") or os.path.exists(path) else path + ".plist"
            folder, base = posixpath.split(name)
            if folder.endswith("/Library/Preferences") and not os.path.exists(self.file):
                self.name, self.file = base[:-6] if base.endswith(".plist") else base, None
        self.path = os.path.join(_store(), re.sub(r"[^\w.-]", "_", self.name) + ".json")

    def read(self) -> Optional[dict]:
        from ..foundation_misc import _decode

        try:
            if self.file:
                with open(self.file, "rb") as f:
                    return load_plist(f.read())
            with open(self.path, encoding="utf-8") as f:
                return _decode(json.load(f))
        except (OSError, ValueError, plistlib.InvalidFileException):
            return None

    def write(self, values: Optional[dict]) -> None:
        from ..foundation_misc import _encode

        if self.file:
            with open(self.file, "wb") as f:
                plistlib.dump(values or {}, f, fmt=plistlib.FMT_BINARY)
        elif values is None:
            if os.path.exists(self.path):
                os.remove(self.path)
        else:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(_encode(values), f, indent=1)


def old_style(value, depth: int = 0) -> str:
    """A value as `defaults read` prints it."""
    pad = "    " * (depth + 1)
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, dict):
        return "{\n" + "".join(f"{pad}{_quoted(str(k))} = {old_style(v, depth + 1)};\n" for k, v in sorted(value.items())) + \
            "    " * depth + "}"
    if isinstance(value, (list, tuple)):
        return "(\n" + ",\n".join(pad + old_style(v, depth + 1) for v in value) + ("\n" if value else "") + "    " * depth + ")"
    if isinstance(value, bytes):
        return f"{{length = {len(value)}, bytes = 0x{value.hex()}}}"
    if isinstance(value, dt.datetime):
        return f'"{value:%Y-%m-%d %H:%M:%S} +0000"'
    if isinstance(value, float):
        return _quoted(f"{value:g}") if value != int(value) else str(int(value))
    return _quoted(str(value))


def _quoted(s: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_$/:.]+", s) and not s.startswith("//"):
        return f'"{s}"' if ("." in s or ":" in s or "$" in s) and not re.fullmatch(r"[\d]+", s) else s
    return '"' + "".join("\\" + ch if ch in '"\\' else "\\n" if ch == "\n" else ch if ord(ch) < 128 else f"\\\\U{ord(ch):04x}"
                         for ch in s) + '"'


def _typed(words: List[str]):
    """The value of `defaults write domain key [-type] value...`."""
    if not words:
        raise ToolError("Unexpected argument")
    kind, rest = (words[0].lstrip("-"), words[1:]) if words[0].startswith("-") and not re.match(r"-[\d.]", words[0]) else ("", words)
    first = rest[0] if rest else ""
    if kind in ("int", "integer"):
        return int(float(first))
    if kind == "float":
        return float(first)
    if kind in ("bool", "boolean"):
        return first.lower() in ("yes", "true", "1", "y")
    if kind == "data":
        return bytes.fromhex(first)
    if kind == "date":
        return dt.datetime.fromisoformat(first.replace(" +0000", "").replace("Z", ""))
    if kind in ("array", "array-add"):
        out, i = [], 0
        while i < len(rest):
            n = 2 if rest[i].startswith("-") and not re.match(r"-[\d.]", rest[i]) else 1
            out.append(_typed(rest[i:i + n]))
            i += n
        return out
    if kind in ("dict", "dict-add"):
        out, i = {}, 0
        while i + 1 < len(rest):
            n = 2 if rest[i + 1].startswith("-") and not re.match(r"-[\d.]", rest[i + 1]) else 1
            out[rest[i]] = _typed(rest[i + 1:i + 1 + n])
            i += 1 + n
        return out
    if kind == "string":
        return first
    if first[:1] in ("{", "(", "<"):
        from ..foundation_plist import parse_openstep

        try:
            return load_plist(first.encode()) if first[0] == "<" else parse_openstep(first)
        except (ValueError, plistlib.InvalidFileException):
            pass
    return first


@tool("defaults")
def defaults(c, argv):
    argv = [a for a in argv if a not in ("-currentHost",)]
    if argv[:1] == ["-host"]:
        argv = argv[2:]
    if not argv:
        raise ToolError("usage: defaults read|write|delete|domains|find|export|import ...", 255)
    verb, args = argv[0], argv[1:]
    if args[:1] == ["-app"]:
        app = program_named(c, args[1])
        with open(os.path.join(c.host(app or ""), "Contents", "Info.plist"), "rb") as f:
            args = [plistlib.load(f)["CFBundleIdentifier"]] + args[2:]
    if verb == "domains":
        names = sorted(n[:-5] for n in os.listdir(_store()) if n.endswith(".json")) if os.path.isdir(_store()) else []
        c.line(", ".join(names))
        return 0
    if not args:
        if verb == "read":
            return 0
        raise ToolError("Unexpected argument", 255)
    d = Domain(c, args[0])
    now = d.read()
    key = args[1] if len(args) > 1 else None
    if verb in ("read", "read-type"):
        if now is None or key is not None and key not in now:
            c.stderr.write((f"The domain/default pair of ({d.name}, {key}) does not exist\n" if key is not None else
                            f"Domain {d.name} does not exist\n").encode())
            return 1
        value = now if key is None else now[key]
        if verb == "read-type":
            kinds = {bool: "boolean", int: "integer", float: "float", str: "string", bytes: "data", dict: "dictionary", list: "array"}
            c.line(f"Type is {kinds.get(type(value), 'date')}")
        else:
            c.line(value if isinstance(value, str) else old_style(value))
        return 0
    if verb == "write":
        if key is None:
            raise ToolError("Unexpected argument", 255)
        values, new = dict(now or {}), _typed(args[2:]) if len(args) > 2 else None
        if new is None:
            new = _typed([key])
            if not isinstance(new, dict):
                raise ToolError("Rep argument is not a dictionary", 255)
            values = new
        elif args[2] == "-array-add":
            values[key] = list(values.get(key, [])) + new
        elif args[2] == "-dict-add":
            values[key] = dict(values.get(key, {}), **new)
        else:
            values[key] = new
        d.write(values)
        return 0
    if verb in ("delete", "remove"):
        if now is None or key is not None and key not in now:
            c.stderr.write(f"Domain ({d.name}) not found.\nDefaults have not been changed.\n".encode())
            return 1
        if key is None:
            d.write(None)
        else:
            d.write({k: v for k, v in now.items() if k != key})
        return 0
    if verb == "export":
        data = plistlib.dumps(now or {})
        if key in (None, "-"):
            c.out(data)
        else:
            with c.open(key, "wb") as f:
                f.write(data)
        return 0
    if verb == "import":
        d.write(load_plist(c.open(key or "-").read()))
        return 0
    if verb == "rename" and len(args) == 3 and now and key in now:
        d.write({args[2] if k == key else k: v for k, v in now.items()})
        return 0
    raise ToolError("Unexpected argument", 255)


@tool("plutil")
def plutil(c, argv):
    raw, flags, files, i = False, {}, [], 0
    takes = {"-convert": 1, "-o": 1, "-e": 1, "-extract": 2, "-remove": 1, "-replace": 3, "-insert": 3, "-expect": 1}
    while i < len(argv):
        a = argv[i]
        if a in takes:
            flags[a] = argv[i + 1:i + 1 + takes[a]]
            i += 1 + takes[a]
        elif a in ("-lint", "-p", "-s", "-r", "-n", "--", "-help"):
            flags[a] = []
            i += 1
        else:
            files.append(a)
            i += 1
    if not files:
        raise ToolError("No files specified.", 1)
    code = 0

    def at(value, path):
        for part in path.split("."):
            value = value[int(part)] if isinstance(value, list) else value[part]
        return value

    def change(value, path, new, insert=False, delete=False):
        *front, last = path.split(".")
        holder = at(value, ".".join(front)) if front else value
        if isinstance(holder, list):
            if delete:
                del holder[int(last)]
            elif insert:
                holder.insert(int(last), new)
            else:
                holder[int(last)] = new
        elif delete:
            del holder[last]
        else:
            holder[last] = new

    def typed(kind, text):
        kind = kind.lstrip("-")
        return {"bool": lambda: text.lower() in ("yes", "true", "1"), "integer": lambda: int(text), "float": lambda: float(text),
                "json": lambda: json.loads(text), "xml": lambda: plistlib.loads(text.encode()), "data": lambda: __import__(
                    "base64").b64decode(text)}.get(kind, lambda: text)()
    for name in files:
        try:
            data = c.open(name).read()
            value = json.loads(data) if data.lstrip()[:1] in (b"{", b"[") and b'"' in data and b"=" not in data[:80] else load_plist(data)
        except OSError:
            c.line(f"{name}: file does not exist or is not readable or is not a regular file")
            code = 1
            continue
        except (ValueError, plistlib.InvalidFileException, IndexError, KeyError) as e:
            c.line(f"{name}: Property List error: {e}")
            code = 1
            continue
        if "-p" in flags:
            c.line(_pretty(value))
            continue
        form = "same"
        if "-extract" in flags:
            path, form = flags["-extract"]
            raw = form == "raw"
            try:
                value = at(value, path)
            except (KeyError, IndexError, ValueError, TypeError):
                c.line(f"{name}: Could not extract value, error: No value at that key path or invalid key path: {path}")
                code = 1
                continue
            if raw:
                c.line(str(value).lower() if isinstance(value, bool) else str(len(value)) if isinstance(value, list) else
                       "\n".join(value) if isinstance(value, dict) else str(value))
                continue
        for verb in ("-remove", "-replace", "-insert"):
            if verb in flags:
                f = flags[verb]
                change(value, f[0], typed(*f[1:]) if len(f) > 1 else None, verb == "-insert", verb == "-remove")
        if "-convert" in flags:
            form = flags["-convert"][0]
        elif not set(flags) & {"-remove", "-replace", "-insert", "-extract"}:
            c.line(f"{name}: OK")
            continue
        if form == "json":
            try:
                out = json.dumps(value, ensure_ascii=False, separators=(",", ":"), indent=2 if "-r" in flags else None,
                                 sort_keys="-r" in flags).encode()
            except TypeError:
                c.line(f"{name}: invalid object in plist for destination format")
                code = 1
                continue
        else:
            binary = form == "binary1" or form == "same" and data[:6] == b"bplist"
            out = plistlib.dumps(value, fmt=plistlib.FMT_BINARY if binary else plistlib.FMT_XML)
        target = flags["-o"][0] if "-o" in flags else name if "-e" not in flags else posixpath.splitext(name)[0] + "." + flags["-e"][0]
        if target == "-":
            c.out(out)
        else:
            with c.open(target, "wb") as f:
                f.write(out)
    return code


def _pretty(v, depth: int = 0) -> str:
    pad = "  " * (depth + 1)
    if isinstance(v, dict):
        return "{\n" + "".join(f'{pad}"{k}" => {_pretty(x, depth + 1)}\n' for k, x in sorted(v.items())) + "  " * depth + "}"
    if isinstance(v, list):
        return "[\n" + "".join(f"{pad}{i} => {_pretty(x, depth + 1)}\n" for i, x in enumerate(v)) + "  " * depth + "]"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, bytes):
        return f"{{length = {len(v)}, bytes = 0x{v.hex()}}}"
    if isinstance(v, dt.datetime):
        return f"{v:%Y-%m-%d %H:%M:%S} +0000"
    return f"{v:.6f}" if isinstance(v, float) else str(v) if isinstance(v, int) else f'"{v}"'


# ======================================================================= what this is

@tool("sw_vers")
def sw_vers(c, argv):
    values = {"-productName": "macOS", "-productVersion": VERSION, "-buildVersion": BUILD}
    asked = [a.replace("--", "-") for a in argv]
    if asked and asked[0] in values:
        c.line(values[asked[0]])
    else:
        c.line(f"ProductName:\t\tmacOS\nProductVersion:\t\t{VERSION}\nBuildVersion:\t\t{BUILD}")
    return 0


@tool("uname")
def uname(c, argv):
    f = "".join(a[1:] for a in argv if a.startswith("-")) or "s"
    node = platform.node() or "localhost"
    parts = [("s", "Darwin"), ("n", node), ("r", DARWIN), ("v", f"Darwin Kernel Version {DARWIN}: root:xnu-11215.1.10~2/RELEASE_ARM64"),
             ("m", "arm64"), ("p", "arm")]
    c.line(" ".join(v for k, v in parts if k in f or "a" in f and k != "p"))
    return 0


@tool("arch")
def arch(c, argv):
    rest = list(argv)
    while rest and rest[0].startswith("-"):
        if rest.pop(0) in ("-arch", "-e", "-d") and rest:
            rest.pop(0)
    if rest:
        return _run(c, rest)
    c.line("arm64")
    return 0


@tool("sysctl")
def sysctl(c, argv):
    memory = 16 << 30
    try:
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, ValueError, OSError):
        pass
    n = os.cpu_count() or 1
    values = {"kern.ostype": "Darwin", "kern.osrelease": DARWIN, "kern.osversion": BUILD, "kern.osproductversion": VERSION,
              "kern.hostname": platform.node() or "localhost", "hw.model": "Mac14,2", "hw.machine": "arm64", "hw.ncpu": n,
              "hw.logicalcpu": n, "hw.physicalcpu": n, "hw.activecpu": n, "hw.memsize": memory, "hw.pagesize": 16384,
              "hw.optional.arm64": 1, "machdep.cpu.brand_string": "Apple M2", "machdep.cpu.core_count": n,
              "sysctl.proc_translated": 0, "hw.cpufamily": 3660830781}
    f = "".join(a[1:] for a in argv if a.startswith("-"))
    code = 0
    for name in list(values) if "a" in f else [a for a in argv if not a.startswith("-")]:
        if name not in values:
            if "q" not in f:
                c.complain(f"unknown oid '{name}'")
                code = 1
        else:
            c.line(str(values[name]) if "n" in f else f"{name}: {values[name]}")
    return code


@tool("hostname")
def hostname(c, argv):
    name = platform.node() or "localhost"
    c.line(name.split(".")[0] if "-s" in argv else name)
    return 0


@tool("scutil")
def scutil(c, argv):
    if argv[:1] == ["--get"]:
        c.line((platform.node() or "localhost").split(".")[0])
        return 0
    if argv[:1] == ["--proxy"]:
        c.line("<dictionary> {\n}")
        return 0
    return 1


def _user(c) -> str:
    return c.env.get("USER") or c.env.get("USERNAME") or "user"


@tool("whoami", "logname", "who", "users")
def whoami(c, _argv):
    c.line(_user(c))
    return 0


@tool("id")
def id_(c, argv):
    f = "".join(a[1:] for a in argv if a.startswith("-"))
    uid, gid = os.getuid() if hasattr(os, "getuid") else 501, os.getgid() if hasattr(os, "getgid") else 20
    if "u" in f:
        c.line(_user(c) if "n" in f else str(uid))
    elif "g" in f or "G" in f:
        c.line("staff" if "n" in f else str(gid))
    else:
        c.line(f"uid={uid}({_user(c)}) gid={gid}(staff) groups={gid}(staff)")
    return 0


@tool("date")
def date(c, argv):
    flags, args = options(argv, "ujnRr:v:f:d:I")
    have = dict(flags)
    utc = "-u" in have
    when = time.time()
    if "-r" in have:
        when = float(have["-r"]) if re.fullmatch(r"\d+", have["-r"]) else os.path.getmtime(c.host(have["-r"]))
    form = next((a[1:] for a in args if a.startswith("+")), None)
    if "-f" in have and args and not args[0].startswith("+"):
        try:
            t = time.strptime(args[0], have["-f"])
        except ValueError:
            c.complain(f"Failed conversion of ``{args[0]}'' using format ``{have['-f']}''")
            return 1
        import calendar

        when = calendar.timegm(t) if utc else time.mktime(t)
    t = dt.datetime.fromtimestamp(when, dt.timezone.utc if utc else None)
    for o, v in flags:
        if o == "-v":
            t = _moved(t, v)
    t = t if utc else t.astimezone()
    if "-I" in have:
        form = "%Y-%m-%d"
    if "-R" in have:
        form = "%a, %d %b %Y %H:%M:%S %z"
    if form is None:
        form = "%a %b %e %H:%M:%S %Z %Y"
    form = form.replace("%s", str(int(t.timestamp()))).replace("%e", f"{t.day:>2}").replace("%T", "%H:%M:%S").replace(
        "%F", "%Y-%m-%d").replace("%D", "%m/%d/%y").replace("%R", "%H:%M").replace("%k", f"{t.hour:>2}").replace(
        "%l", f"{(t.hour - 1) % 12 + 1:>2}").replace("%h", "%b").replace("%n", "\n").replace("%t", "\t").replace("%C", f"{t.year // 100}")
    if os.name == "nt" and "%Z" in form:                  # Windows' names of time zones are sentences
        form = form.replace("%Z", "UTC" if utc else "".join(w[0] for w in (t.tzname() or "UTC").split()) if " " in (t.tzname() or "")
                            else t.tzname() or "UTC")
    c.line(t.strftime(form))
    return 0


def _moved(t: dt.datetime, how: str) -> dt.datetime:
    m = re.fullmatch(r"([-+]?)(\d+)([ymwdHMS])", how)
    if m is None:
        raise ToolError(f"{how}: Cannot apply date adjustment")
    sign, n, unit = m.group(1), int(m.group(2)), m.group(3)
    if not sign:
        return t.replace(**{{"y": "year", "m": "month", "d": "day", "H": "hour", "M": "minute", "S": "second"}[unit]: n})
    n = -n if sign == "-" else n
    if unit in "ym":
        import calendar

        months = t.year * 12 + t.month - 1 + n * (12 if unit == "y" else 1)
        year, month = divmod(months, 12)
        return t.replace(year=year, month=month + 1, day=min(t.day, calendar.monthrange(year, month + 1)[1]))
    return t + dt.timedelta(**{{"w": "weeks", "d": "days", "H": "hours", "M": "minutes", "S": "seconds"}[unit]: n})


# ======================================================================= running programs

def _run(c, command: List[str], env: Optional[Dict[str, str]] = None) -> int:
    """Start a program as a shell would, ours, the host's or a Mac's."""
    from ..process import start_command

    c.stdout.flush()
    return start_command(command, dict(c.env if env is None else env), c.path_map)


@tool("login")
def login(c, argv):
    """As terminals start it: login -f[lpq] user [program arguments]. This computer has let the user in already."""
    from ..process import child_environment, resolve, unix_map, user_shell

    flags, words = options(argv, "fh:lpq")
    have = {o for o, _v in flags}
    shell, home = user_shell(), c.env.get("HOME") or c.guest(os.path.expanduser("~"))
    user = words[0] if words else c.env.get("USER", "user")
    command = words[1:] or [shell]
    values = dict(c.env) if "-p" in have else {"TERM": c.env.get("TERM", "xterm-256color"), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
    values.update(HOME=home, SHELL=shell, USER=user, LOGNAME=user)
    c.path_map = {**c.path_map, **unix_map()}
    cmd = resolve(c.host, command[0], command, False, values)
    if cmd is None:
        c.complain(f"{command[0]}: No such file or directory")
        return 1
    called = command[0]
    if "-l" not in have:                                  # a login shell: at home, and told so by its name
        called = "-" + called.rpartition("/")[2]
        try:
            os.chdir(c.host(home))
        except OSError:
            pass
    c.stdout.flush()
    env = child_environment(cmd, [called] + command[1:], values)
    if os.name == "nt":
        return subprocess.call(cmd, env=env)
    os.execve(cmd[0], ([called] if cmd[0] != sys.executable else cmd[:1]) + cmd[1:], env)


# language and countries, as macOS has them (each also without an encoding, and in older ones)
_LOCALES = """af_ZA am_ET ar_AE ar_EG ar_JO ar_MA ar_QA ar_SA be_BY bg_BG ca_AD ca_ES ca_FR ca_IT cs_CZ da_DK de_AT de_CH de_DE el_GR en_AU
en_CA en_GB en_HK en_IE en_NZ en_PH en_SG en_US en_ZA es_AR es_CR es_ES es_MX et_EE eu_ES fa_AF fa_IR fi_FI fr_BE fr_CA fr_CH fr_FR ga_IE
he_IL hi_IN hr_HR hu_HU hy_AM is_IS it_CH it_IT ja_JP kk_KZ ko_KR lt_LT lv_LV mn_MN nb_NO nl_BE nl_NL nn_NO no_NO pl_PL pt_BR pt_PT ro_RO
ru_RU sk_SK sl_SI sr_RS sr_YU sv_FI sv_SE tr_TR uk_UA zh_CN zh_HK zh_TW""".split()


@tool("locale")
def locale(c, argv):
    """locale [-a | -m | name...]"""
    if argv[:1] == ["-a"]:
        for name in (*_LOCALES, "C"):
            c.line(name)
            c.line(name + ".UTF-8")
        c.line("POSIX")
        return 0
    if argv[:1] == ["-m"]:
        c.line("US-ASCII\nUTF-8\nISO8859-1\nISO8859-15")
        return 0
    env, all_ = c.env, c.env.get("LC_ALL", "")
    lang = env.get("LANG", "")
    c.line(f'LANG="{lang}"')
    for name in ("COLLATE", "CTYPE", "MESSAGES", "MONETARY", "NUMERIC", "TIME"):
        own = env.get("LC_" + name, "")
        c.line(f'LC_{name}="{all_ or own or lang or "C"}"')
    c.line(f'LC_ALL="{all_}"' if all_ else "LC_ALL=")
    return 0


@tool("env", "printenv")
def env(c, argv):
    if c.name == "printenv" and argv:
        if argv[0] not in c.env:
            return 1
        c.line(c.env[argv[0]])
        return 0
    values, rest = dict(c.env), list(argv)
    while rest and (rest[0].startswith("-") or "=" in rest[0]):
        w = rest.pop(0)
        if w in ("-i", "-"):
            values = {}
        elif w == "-u":
            values.pop(rest.pop(0), None)
        elif w == "-S":
            import shlex

            rest = shlex.split(rest.pop(0)) + rest
        elif w == "--":
            break
        elif "=" in w:
            k, _, v = w.partition("=")
            values[k] = v
    if rest:
        return _run(c, rest, values)
    for k, v in values.items():
        c.line(f"{k}={v}")
    return 0


@tool("nohup", "nice", "time", "caffeinate", "command", "exec", "sudo")
def passing(c, argv):
    rest = list(argv)
    while rest and rest[0].startswith("-"):
        if rest.pop(0) in ("-n", "-t", "-w", "-u") and rest:
            rest.pop(0)
    if not rest:
        if c.name == "caffeinate":
            while True:
                time.sleep(3600)
        return 0
    began = time.time()
    code = _run(c, rest)
    if c.name == "time":
        c.stderr.write(f"        {time.time() - began:.2f} real\n".encode())
    return code


@tool("which", "type")
def which(c, argv):
    code = 0
    for name in [a for a in argv if not a.startswith("-")]:
        found = next((f"{d.rstrip('/')}/{name}" for d in c.env.get("PATH", "/usr/bin:/bin").split(":") if d and
                      os.path.isfile(c.host(f"{d.rstrip('/')}/{name}"))), None)
        if found is None and name in TOOLS:
            found = f"/usr/bin/{name}"
        if found is None:
            code = 1
        elif "-s" not in argv:
            c.line(found)
    return code


def processes() -> List[tuple]:
    """(pid, parent, command) of every process that can be seen."""
    out = []
    if os.name == "nt":
        text = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout
        import csv

        for row in csv.reader(text.splitlines()):
            if len(row) > 1 and row[1].isdigit():
                out.append((int(row[1]), 0, row[0]))
        return out
    for n in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if n.isdigit():
            try:
                with open(f"/proc/{n}/cmdline", "rb") as f:
                    command = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
                with open(f"/proc/{n}/stat", encoding="utf-8", errors="replace") as f:
                    fields = f.read().rpartition(")")[2].split()
                out.append((int(n), int(fields[1]), command or "?"))
            except (OSError, IndexError, ValueError):
                pass
    return sorted(out)


@tool("ps")
def ps(c, argv):
    from ..posix import parent_pid

    asked = [int(x) for a in argv for x in re.findall(r"\d+", a)]
    everything = any(set("AaexX") & set(a.lstrip("-")) for a in argv if not re.search(r"\d", a))
    rows = [p for p in processes() if p[0] in asked or not asked and (everything or p[1] == parent_pid())]
    plain = any("comm=" in a or "command=" in a for a in argv)
    if not plain:
        c.line("  PID TTY           TIME CMD")
    for pid, _parent, command in rows:
        c.line(command if plain else f"{pid:>5} ??         0:00.00 {command}")
    return 0 if rows else 1


@tool("pgrep")
def pgrep(c, argv):
    flags, args = options(argv, "xfilnu:P:")
    exact = ("-x", "") in flags
    hits = [p for p in processes() if p[0] != os.getpid() and args and (
        posixpath.basename(p[2].split(" ")[0]) == args[0] if exact else re.search(args[0], p[2]))]
    for pid, _parent, _command in hits:
        c.line(str(pid))
    return 0 if hits else 1


@tool("killall", "pkill")
def killall(c, argv):
    """Only programs maclayer runs are Mac programs: others of that name are not this tool's to end."""
    names = [a for a in argv if not a.startswith("-")]
    if any(a in ("-0", "-s") for a in argv):
        return 1
    for n in names:
        if "-q" not in argv:
            c.stderr.write(b"No matching processes belonging to you were found\n")
    return 1 if names else 0


@tool("kill")
def kill(c, argv):
    import signal

    number, pids = signal.SIGTERM, []
    if argv[:1] == ["-l"]:
        c.line("HUP INT QUIT ILL TRAP ABRT EMT FPE KILL BUS SEGV SYS PIPE ALRM TERM URG STOP TSTP CONT CHLD")
        return 0
    rest = list(argv)
    while rest:
        a = rest.pop(0)
        if a.startswith("-") and not pids and a != "--":
            name = rest.pop(0) if a == "-s" else a[1:]
            number = int(name) if name.isdigit() else getattr(signal, "SIG" + name.upper().replace("SIG", ""), signal.SIGTERM)
        elif a != "--":
            pids.append(int(a))
    code = 0
    for pid in pids:
        try:
            os.kill(pid, number)
        except (OSError, SystemError):
            c.complain(f"{pid}: No such process")
            code = 1
    return code


# ======================================================================= the clipboard, files' kinds

@tool("pbcopy")
def pbcopy(c, _argv):
    data = c.stdin.read()
    if os.name == "nt":
        from ..gui import clipboard

        clipboard.write({"text": data.decode("utf-8", "replace")})
        return 0
    os.makedirs(os.path.dirname(_store()), exist_ok=True)
    with open(os.path.join(os.path.dirname(_store()), "clipboard.txt"), "wb") as f:
        f.write(data)
    return 0


@tool("pbpaste")
def pbpaste(c, _argv):
    if os.name == "nt":
        from ..gui import clipboard

        c.out(str(clipboard.read().get("text", "")))
        return 0
    try:
        with open(os.path.join(os.path.dirname(_store()), "clipboard.txt"), "rb") as f:
            c.out(f.read())
    except OSError:
        pass
    return 0


@tool("file")
def file(c, argv):
    flags, args = options(argv, "bIiLhkm:", ("mime-type", "mime", "brief", "mime-encoding"), anywhere=True)
    have = {o for o, _v in flags}
    mime = bool(have & {"-I", "-i", "--mime", "--mime-type"})
    for a in args:
        path = c.host(a)
        if not os.path.exists(path):
            text, kind = f"cannot open `{a}' (No such file or directory)", "cannot open"
        elif os.path.isdir(path):
            text, kind = "directory", "inode/directory"
        else:
            with open(path, "rb") as f:
                text, kind = describe(f.read(4096))
        if mime and "--mime-type" not in have:
            kind += "; charset=" + ("binary" if not kind.startswith("text") else "us-ascii" if "ASCII" in text else "utf-8")
        c.line(("" if have & {"-b", "--brief"} else f"{a}: ") + (kind if mime else text))
    return 0


def describe(head: bytes):
    known = [(b"\x89PNG", "PNG image data", "image/png"), (b"\xff\xd8\xff", "JPEG image data", "image/jpeg"),
             (b"GIF8", "GIF image data", "image/gif"), (b"%PDF-", "PDF document", "application/pdf"),
             (b"PK\x03\x04", "Zip archive data", "application/zip"), (b"\x1f\x8b", "gzip compressed data", "application/gzip"),
             (b"BZh", "bzip2 compressed data", "application/x-bzip2"), (b"\xfd7zXZ", "XZ compressed data", "application/x-xz"),
             (b"bplist00", "Apple binary property list", "application/octet-stream"), (b"SQLite format 3", "SQLite 3.x database",
                                                                                       "application/vnd.sqlite3"),
             (b"xar!", "xar archive", "application/x-xar"), (b"\xcf\xfa\xed\xfe", "Mach-O 64-bit executable arm64", "application/x-mach-binary"),
             (b"\xca\xfe\xba\xbe", "Mach-O universal binary", "application/x-mach-binary"), (b"\x7fELF", "ELF executable", "application/x-executable"),
             (b"MZ", "PE32 executable (Windows)", "application/x-dosexec"), (b"II*\0", "TIFF image data", "image/tiff"),
             (b"MM\0*", "TIFF image data", "image/tiff"), (b"icns", "Mac OS X icon", "image/x-icns")]
    for magic, text, kind in known:
        if head.startswith(magic):
            return text, kind
    if not head:
        return "empty", "inode/x-empty"
    if head.startswith(b"#!"):
        what = head.split(b"\n")[0][2:].decode("latin-1").strip()
        return f"{what} script text executable, ASCII text", "text/x-shellscript"
    if head.lstrip().startswith(b"<?xml"):
        return "XML 1.0 document text, ASCII text", "text/xml"
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start < len(head) - 4:
            return "data", "application/octet-stream"
        text = head[:e.start].decode("utf-8")
    if "\0" in text:
        return "data", "application/octet-stream"
    if text.lstrip()[:14].lower().startswith(("<!doctype html", "<html")):
        return "HTML document text, ASCII text", "text/html"
    return ("ASCII text" if text.isascii() else "UTF-8 Unicode text"), "text/plain"


# ======================================================================= what has no counterpart here

@tool("launchctl")
def launchctl(c, argv):
    if argv[:1] == ["list"]:
        if len(argv) > 1:
            c.stderr.write(f'Could not find service "{argv[1]}" in domain for port\n'.encode())
            return 113
        c.line("PID\tStatus\tLabel")
        return 0
    if argv[:1] == ["getenv"]:
        if len(argv) > 1 and argv[1] in c.env:
            c.line(c.env[argv[1]])
        return 0
    if argv[:1] in (["setenv"], ["unsetenv"], ["managername"]):
        if argv[0] == "managername":
            c.line("Aqua")
        return 0
    c.complain("Windows has no launchd: this service is not started")
    return 78


@tool("osascript")
def osascript(c, argv):
    """AppleScript itself is not here; what scripts mostly use it for is: display notification, alert and dialog, quit."""
    flags, args = options(argv, "e:l:s:io")
    text = "\n".join(v for o, v in flags if o == "-e")
    if not text:
        text = c.open(args[0] if args else "-").read().decode("utf-8", "replace")
    m = re.search(r'display\s+(notification|alert|dialog)\s+"((?:[^"\\]|\\.)*)"(.*)', text, re.S)
    if m:
        kind, message, rest = m.group(1), re.sub(r"\\(.)", r"\1", m.group(2)), m.group(3)
        title = re.search(r'(?:with title|message)\s+"((?:[^"\\]|\\.)*)"', rest)
        return _say(c, kind, message, title.group(1) if title else "", re.findall(r'"([^"]*)"', (
            re.search(r"buttons\s*\{([^}]*)\}", rest) or [None, ""])[1]))
    if re.fullmatch(r'\s*(tell\s+(application|app)\s+"[^"]*"\s+to\s+(activate|quit)|quit\s+app\s+"[^"]*"|beep)\s*', text):
        return 0
    c.stderr.write(b"execution error: AppleScript is not available on this computer. (-1750)\n")
    return 1


def _say(c, kind: str, message: str, title: str, buttons: List[str]) -> int:
    if _quiet() or os.name != "nt":
        c.stderr.write(f"[{kind}] {title + ': ' if title else ''}{message}\n".encode())
        answer = (buttons or ["OK"])[-1]
    else:
        from ..gui.win32 import _task_dialog

        buttons = buttons or (["OK"] if kind == "alert" else ["Cancel", "OK"])
        if kind == "notification":
            return 0
        chosen = _task_dialog(None, title or message, message if title else "", list(reversed(buttons)))
        answer = list(reversed(buttons))[chosen or 0]
        if answer == "Cancel":
            c.stderr.write(b"execution error: User canceled. (-128)\n")
            return 1
    if kind != "notification":
        c.line(f"button returned:{answer}")
    return 0


@tool("say")
def say(c, argv):
    _flags, args = options(argv, "v:r:o:f:i")
    if os.name == "nt" and not _quiet() and args:
        words = " ".join(args).replace("'", "''")
        subprocess.call(["powershell", "-NoProfile", "-Command",
                         f"Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{words}')"])
    return 0


@tool("xcode-select", "xcrun")
def xcode(c, argv):
    c.stderr.write(b"xcode-select: error: Unable to get active developer directory: there are no Apple developer tools here\n")
    return 2


@tool("installer")
def installer(c, argv):
    """A package's files, unpacked into the target folder."""
    flags, _args = options([a.replace("-pkg", "-p").replace("-target", "-t") if a in ("-pkg", "-target") else a for a in argv], "p:t:vR")
    have = dict(flags)
    if "-p" not in have:
        raise ToolError("usage: installer -pkg package -target folder")
    import tempfile

    from ...inputs import extract_pkg
    from .files import copy

    target = "/" if have.get("-t", "/") in ("/", "LocalSystem", "CurrentUserHomeDirectory") else have["-t"]
    if target == "/":
        c.complain("Error - this package needs a folder to install in (-target folder)")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        extract_pkg(Path(c.host(have["-p"])), Path(tmp))
        for payload in sorted(Path(tmp).glob("payload*")):
            copy(str(payload), c.host(target))
    c.line("installer: The install was successful.")
    return 0


@tool("spctl", "codesign", "gktool", "tccutil", "SetFile", "lsregister", "dscacheutil", "diskutil", "networksetup", "pmset", "nvram",
      "mdfind", "mdls", "softwareupdate", "system_profiler", "ioreg", "screencapture", "pkgutil", "sips", "textutil", "qlmanage",
      "automator", "aa", "yaa", "GetFileInfo")
def missing(c, argv):
    if c.name in ("tccutil", "SetFile", "lsregister", "dscacheutil", "mdfind"):
        return 0                                          # nothing to reset, register or find
    if c.name in ("spctl", "gktool"):
        c.complain("programs cannot be checked against Apple's rules on this computer")
        return 3
    if c.name == "codesign":
        if any(a.startswith("-") and "v" in a for a in argv) and not any(a in ("-s", "--sign") for a in argv):
            c.complain("signatures cannot be checked on this computer")
            return 3
        return 0
    c.complain("not available on this computer")
    return 1

"""Tools that work on text, and the small ones scripts are held together with."""

from __future__ import annotations

import base64 as b64
import hashlib
import os
import posixpath
import re
import time
from typing import List

from . import ToolError, options, reason, tool

E = "surrogateescape"


def _read(c, names: List[str]):
    """(name, contents) of each file, or of standard input."""
    for n in names or ["-"]:
        try:
            f = c.open(n)
            data = f.read()
            if n != "-":
                f.close()
            yield n, data
        except OSError as e:
            c.complain(f"{n}: {reason(e)}")
            c.failed = 1


def _lines(data: bytes) -> List[bytes]:
    out = data.split(b"\n")
    if out and out[-1] == b"":
        out.pop()
    return out


def _done(c) -> int:
    return getattr(c, "failed", 0)


ESCAPES = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "e": "\x1b", '"': '"', "'": "'"}


def unescape(text: str, octal_needs_zero: bool = False) -> str:
    def one(m):
        w = m.group(1)
        if w[0] == "x":
            return chr(int(w[1:], 16))
        if w[0].isdigit():
            return chr(int(w, 8) & 255)
        return ESCAPES.get(w, "\\" + w)
    return re.sub(r"\\(0[0-7]{1,3}|x[0-9a-fA-F]{1,2}|.)" if octal_needs_zero else r"\\([0-7]{1,3}|x[0-9a-fA-F]{1,2}|.)", one,
                  text, flags=re.S)


@tool("echo")
def echo(c, argv):
    end = "\n"
    if argv and argv[0] == "-n":
        argv, end = argv[1:], ""
    c.out(" ".join(argv) + end)
    return 0


@tool("printf")
def printf(c, argv):
    if not argv:
        raise ToolError("usage: printf format [arguments ...]")
    form, args, first = argv[0], list(argv[1:]), True
    parts = re.split(r"(%[-+ 0#]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[diouxXeEfFgGaAcsb%])", unescape(form))
    needs = sum(1 for p in parts[1::2] if p != "%%")
    while first or args and needs:
        first = False
        for i, p in enumerate(parts):
            if not i % 2:
                c.out(p.encode("latin-1") if all(ord(ch) < 256 for ch in p) and re.search(r"\\(x|\d)", form) else p)
                continue
            if p == "%%":
                c.out("%")
                continue
            while "*" in p:
                p = p.replace("*", args.pop(0) if args else "0", 1)
            v, kind = args.pop(0) if args else "", p[-1]
            if kind in "diouxX":
                try:
                    n = ord(v[1]) if v[:1] in "\"'" and len(v) > 1 else int(v or "0", 0)
                except ValueError:
                    c.complain(f"{v}: expected numeric value")
                    c.failed, n = 1, 0
                c.out((p[:-1] + ("d" if kind in "diu" else kind)) % n)
            elif kind in "eEfFgGaA":
                c.out((p[:-1] + ("f" if kind in "aA" else kind)) % float(v or 0))
            elif kind == "c":
                c.out(v[:1])
            else:
                c.out((p[:-1] + "s") % (unescape(v, True) if kind == "b" else v))
    return _done(c)


@tool("cat")
def cat(c, argv):
    flags, args = options(argv, "belnstuv")
    f, n = "".join(o[1:] for o, _v in flags), 0
    if not f.strip("u"):
        import shutil

        for a in args or ["-"]:
            try:
                src = c.open(a)
                shutil.copyfileobj(src, c.stdout)
                if a != "-":
                    src.close()
            except BrokenPipeError:
                raise
            except OSError as e:
                c.complain(f"{a}: {reason(e)}")
                c.failed = 1
        return _done(c)
    for _name, data in _read(c, args):
        blank = False
        for ln in data.splitlines(keepends=True):
            empty = ln in (b"\n", b"\r\n")
            if "s" in f and empty and blank:
                continue
            blank = empty
            if "n" in f and "b" not in f or "b" in f and not empty:
                n += 1
                c.out(f"{n:>6}\t")
            if "e" in f:
                ln = ln.replace(b"\n", b"$\n")
            if "t" in f:
                ln = ln.replace(b"\t", b"^I")
            c.out(ln)
    return _done(c)


@tool("head")
def head(c, argv):
    if argv and re.fullmatch(r"-\d+", argv[0]):
        argv = ["-n", argv[0][1:]] + argv[1:]
    flags, args = options(argv, "n:c:", ("lines=", "bytes="))
    count = next((v for o, v in flags if o in ("-n", "--lines")), "10")
    size = next((v for o, v in flags if o in ("-c", "--bytes")), None)
    for i, a in enumerate(args or ["-"]):
        try:
            f = c.open(a)
        except OSError as e:
            c.complain(f"{a}: {reason(e)}")
            c.failed = 1
            continue
        if len(args) > 1:
            c.out(("\n" if i else "") + f"==> {a} <==\n")
        if size is not None:
            c.out(f.read(int(size)))
        elif count.startswith("-"):
            c.out(b"".join(f.readlines()[:int(count)]))
        else:
            for _ in range(int(count)):                   # (reads no further than it must)
                ln = f.readline()
                if not ln:
                    break
                c.out(ln)
    return _done(c)


@tool("tail")
def tail(c, argv):
    if argv and re.fullmatch(r"[-+]\d+", argv[0]):
        argv = ["-n", argv[0]] + argv[1:]
    flags, args = options(argv, "n:c:fFqrb:", ("lines=", "bytes="))
    count = next((v for o, v in flags if o in ("-n", "--lines")), "10")
    size = next((v for o, v in flags if o in ("-c", "--bytes")), None)
    names = {o for o, _v in flags}
    for i, (name, data) in enumerate(_read(c, args)):
        if len(args) > 1 and "-q" not in names:
            c.out(("\n" if i else "") + f"==> {name} <==\n")
        amount = size if size is not None else count
        n = int(amount.lstrip("+-") or 0)
        if size is not None:
            c.out(data[n - 1 if n else 0:] if amount.startswith("+") else data[len(data) - min(n, len(data)):])
            continue
        lines = data.splitlines(keepends=True)
        part = lines[max(0, n - 1):] if amount.startswith("+") else lines[len(lines) - min(n, len(lines)):]
        c.out(b"".join(reversed(part) if "-r" in names else part))
    if names & {"-f", "-F"} and args:
        c.stdout.flush()
        with c.open(args[-1]) as f:
            f.seek(0, 2)
            while True:
                more = f.read()
                if more:
                    c.out(more)
                    c.stdout.flush()
                time.sleep(0.2)
    return _done(c)


@tool("wc")
def wc(c, argv):
    flags, args = options(argv, "clmwL")
    f = "".join(o[1:] for o, _v in flags) or "lwc"
    total = [0, 0, 0]

    def show(counts, name):
        c.line("".join(f"{n:>8}" for n, k in zip(counts, "lwc") if k in f or k == "c" and "m" in f) + (f" {name}" if name else ""))
    for name, data in _read(c, args):
        counts = [data.count(b"\n"), len(data.split()), len(data.decode("utf-8", E)) if "m" in f else len(data)]
        total = [a + b for a, b in zip(total, counts)]
        show(counts, name if args else "")
    if len(args) > 1:
        show(total, "total")
    return _done(c)


def _sort_key(spec_flags: str):
    def number(s: str) -> float:
        m = re.match(r"\s*(-?[\d,]*\.?\d+(?:[eE][-+]?\d+)?)" if "g" in spec_flags else r"\s*(-?[\d,]*\.?\d*)", s)
        try:
            return float(m.group(1).replace(",", "")) if m else 0.0
        except ValueError:
            return 0.0
    if "h" in spec_flags:
        return lambda s: (number(s) * 1024 ** "BKMGTP".find((re.sub(r"[\s\d.,-]", "", s) or "B")[0].upper()), s)
    if "n" in spec_flags or "g" in spec_flags:
        return lambda s: (number(s),)
    if "V" in spec_flags:
        return lambda s: [(0, int(x)) if x.isdigit() else (1, x) for x in re.split(r"(\d+)", s) if x]
    if "f" in spec_flags:
        return lambda s: (s.lstrip() if "b" in spec_flags else s).upper()
    return lambda s: s.lstrip() if "b" in spec_flags else s


@tool("sort")
def sort(c, argv):
    flags, args = options(argv, "bcCdfghik:Mmno:RrsS:T:t:uVz", ("unique", "reverse", "numeric-sort", "version-sort"), anywhere=True)
    given = {"--unique": "-u", "--reverse": "-r", "--numeric-sort": "-n", "--version-sort": "-V"}
    f = "".join(given.get(o, o)[1:] for o, _v in flags if o not in ("-k", "-t", "-o", "-S", "-T"))
    keys = [v for o, v in flags if o == "-k"]
    sep = next((v for o, v in flags if o == "-t"), None)
    end = "\0" if "z" in f else "\n"
    lines = []
    for _n, data in _read(c, args):
        text = data.decode("utf-8", E)
        lines += text[:-1].split(end) if text.endswith(end) else text.split(end) if text else []

    def field(line: str, spec: str):
        m = re.fullmatch(r"(\d+)(?:\.(\d+))?([a-zA-Z]*)(?:,(\d+)(?:\.(\d+))?([a-zA-Z]*))?", spec)
        if m is None:
            raise ToolError(f"invalid field specification: {spec}", 2)
        parts = line.split(sep) if sep else re.findall(r"\s*\S+", line)
        a, b = int(m.group(1)) - 1, int(m.group(4)) if m.group(4) else None
        chosen = parts[a:b]
        text = (sep or "").join(chosen)
        return text[int(m.group(2)) - 1:] if m.group(2) else text

    def letters(spec: str) -> str:
        return "".join(ch for ch in spec if ch.isalpha()) or f

    import functools

    def compare(a: str, b: str) -> int:
        for spec in keys or [""]:
            how = letters(spec) if spec else f
            key = _sort_key(how)
            x, y = (key(field(a, spec)), key(field(b, spec))) if spec else (key(a), key(b))
            if x != y:
                return (1 if x > y else -1) * (-1 if "r" in how else 1)
        if "s" in f or "u" in f:
            return 0
        return ((a > b) - (a < b)) * (-1 if "r" in f else 1)
    if "c" in f or "C" in f:
        bad = next((i for i in range(1, len(lines)) if compare(lines[i - 1], lines[i]) > 0), None)
        if bad is not None and "c" in f:
            c.complain(f"{args[0] if args else '-'}:{bad + 1}: disorder: {lines[bad]}")
        return int(bad is not None)
    lines.sort(key=functools.cmp_to_key(compare) if keys or f.strip("urzms") else None, reverse="r" in f and not (
        keys or f.strip("urzms")))
    if "u" in f:
        kept = []
        for ln in lines:
            if not kept or compare(kept[-1], ln) != 0 if keys or f.strip("urzms") else not kept or kept[-1] != ln:
                kept.append(ln)
        lines = kept
    out = "".join(ln + end for ln in lines)
    target = next((v for o, v in flags if o == "-o"), None)
    if target:
        with c.open(target, "wb") as t:
            t.write(out.encode("utf-8", E))
    else:
        c.out(out)
    return _done(c)


@tool("uniq")
def uniq(c, argv):
    flags, args = options(argv, "cdiuf:s:")
    f = "".join(o[1:] for o, _v in flags)
    skip, chars = (int(dict(flags).get(o, 0)) for o in ("-f", "-s"))
    data = c.open(args[0] if args else "-").read()

    def key(ln):
        text = ln.decode("utf-8", E)
        text = re.sub(rf"^(?:\s*\S+){{0,{skip}}}", "", text)[chars:] if skip else text[chars:]
        return text.lower() if "i" in f else text
    groups: List[list] = []
    for ln in _lines(data):
        if groups and key(groups[-1][0]) == key(ln):
            groups[-1][1] += 1
        else:
            groups.append([ln, 1])
    for ln, n in groups:
        if "d" in f and n < 2 or "u" in f and n > 1:
            continue
        c.out((f"{n:>4} " if "c" in f else "").encode() + ln + b"\n")
    return 0


@tool("cut")
def cut(c, argv):
    flags, args = options(argv, "b:c:f:d:snw")
    have = dict(flags)
    spec = have.get("-f") or have.get("-c") or have.get("-b")
    if not spec:
        raise ToolError("usage: cut -b list | -c list | -f list [-d delim] [file ...]")
    ranges = []
    for part in spec.split(","):
        a, dash, b = part.partition("-")
        ranges.append((int(a or 1), int(b) if b else (1 << 30 if dash else int(a))))

    def chosen(i):
        return any(a <= i <= b for a, b in ranges)
    sep = have.get("-d", "\t")
    for _n, data in _read(c, args):
        for raw in _lines(data):
            ln = raw.decode("utf-8", E)
            if "-f" in have:
                if sep not in ln:
                    if "-s" not in have:
                        c.line(ln)
                    continue
                c.line(sep.join(x for i, x in enumerate(ln.split(sep), 1) if chosen(i)))
            else:
                c.line("".join(x for i, x in enumerate(ln, 1) if chosen(i)))
    return _done(c)


CLASSES = {"alpha": str.isalpha, "digit": str.isdigit, "alnum": str.isalnum, "upper": str.isupper, "lower": str.islower,
           "space": str.isspace, "punct": lambda ch: 33 <= ord(ch) < 127 and not ch.isalnum(),
           "print": lambda ch: 32 <= ord(ch) < 127, "graph": lambda ch: 33 <= ord(ch) < 127, "blank": lambda ch: ch in " \t",
           "cntrl": lambda ch: ord(ch) < 32 or ord(ch) == 127, "xdigit": lambda ch: ch in "0123456789abcdefABCDEF"}


def _set(spec: str) -> List[str]:
    out, i = [], 0
    spec = re.sub(r"\[:(\w+):\]", lambda m: "".join(chr(n) for n in range(256) if CLASSES[m.group(1)](chr(n))).replace("\\", "\\\\"), spec) \
        if "[:" in spec else spec
    text = unescape(spec)
    while i < len(text):
        if i + 2 < len(text) and text[i + 1] == "-" and text[i] <= text[i + 2]:
            out += [chr(n) for n in range(ord(text[i]), ord(text[i + 2]) + 1)]
            i += 3
        else:
            out.append(text[i])
            i += 1
    return out


@tool("tr")
def tr(c, argv):
    flags, args = options(argv, "cCdsu")
    f = "".join(o[1:].lower() for o, _v in flags)
    if not args:
        raise ToolError("usage: tr [-Ccsu] string1 string2")
    text = c.stdin.read().decode("utf-8", E)
    first = _set(args[0])
    second = _set(args[1]) if len(args) > 1 else []
    inside, outside = set(first), "c" in f

    def hit(ch):
        return (ch in inside) != outside
    if "d" in f:
        text = "".join(ch for ch in text if not hit(ch))
        squeeze = set(second)
    elif second:
        if outside:
            text = "".join(second[-1] if hit(ch) else ch for ch in text)
        else:
            table = {ord(a): second[min(i, len(second) - 1)] for i, a in reversed(list(enumerate(first)))}
            text = text.translate(table)
        squeeze = set(second)
    else:
        squeeze = inside
    if "s" in f:
        out = []
        for ch in text:
            same = ch in squeeze if second or not outside else hit(ch)
            if not (same and out and out[-1] == ch):
                out.append(ch)
        text = "".join(out)
    c.out(text)
    return 0


@tool("tee")
def tee(c, argv):
    flags, args = options(argv, "ai")
    files = [c.open(a, "ab" if ("-a", "") in flags else "wb") for a in args]
    while True:
        data = c.stdin.read1(65536) if hasattr(c.stdin, "read1") else c.stdin.read(65536)
        if not data:
            break
        for f in files + [c.stdout]:
            f.write(data)
            f.flush()
    for f in files:
        f.close()
    return 0


# ======================================================================= regular expressions

def regex(pattern: str, extended: bool) -> str:
    """A POSIX expression as Python writes it."""
    out, i, n = [], 0, len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "[":                                     # up to its end, as it is
            j = i + 1
            j += pattern[j:j + 1] == "^"
            j += pattern[j:j + 1] == "]"
            while j < n and pattern[j] != "]":
                j = pattern.index(":]", j) + 2 if pattern.startswith("[:", j) and ":]" in pattern[j:] else j + 1
            body = pattern[i + 1:j]
            for name, chars in (("alpha", "a-zA-Z"), ("digit", "0-9"), ("alnum", "a-zA-Z0-9"), ("upper", "A-Z"), ("lower", "a-z"),
                                ("space", r"\s"), ("blank", r" \t"), ("punct", r"!-/:-@\[-`{-~"), ("xdigit", "0-9a-fA-F"),
                                ("print", " -~"), ("graph", "!-~"), ("cntrl", r"\x00-\x1f\x7f")):
                body = body.replace(f"[:{name}:]", f"\0{chars}\0")
            pieces = body.split("\0")
            body = "".join(p if k % 2 else p.replace("\\", "\\\\").replace("[", "\\[") for k, p in enumerate(pieces))
            if body.startswith("]") or body.startswith("^]"):
                body = body.replace("]", "\\]", 1)
            out.append(f"[{body}]")
            i = j + 1
            continue
        if ch == "\\" and i + 1 < n:
            nxt = pattern[i + 1]
            i += 2
            if not extended and nxt in "(){}|+?":
                out.append(nxt)
            elif nxt == "<":
                out.append(r"\b(?=\w)")
            elif nxt == ">":
                out.append(r"\b(?<=\w)")
            elif nxt in "nt":
                out.append({"n": "\n", "t": "\t"}[nxt])
            elif nxt in "wWsSbB123456789":
                out.append("\\" + nxt)
            else:
                out.append(re.escape(nxt))
            continue
        if not extended and ch in "(){}|+?":
            out.append("\\" + ch)
        elif not extended and ch == "*" and (not out or out[-1] in ("(", "|", "^")):
            out.append("\\*")
        elif not extended and ch == "^" and out and out[-1] not in ("(", "|"):
            out.append("\\^")
        elif not extended and ch == "$" and i + 1 < n and not pattern.startswith(("\\)", "\\|"), i + 1):
            out.append("\\$")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


@tool("grep", "egrep", "fgrep")
def grep(c, argv):
    if argv and re.fullmatch(r"-\d+", argv[0]):
        argv = ["-C", argv[0][1:]] + argv[1:]
    flags, args = options(argv, "EFGPHILRacbhilnoqrsvwxzZUe:f:m:A:B:C:", (
        "color", "color=", "colour=", "include=", "exclude=", "exclude-dir=", "ignore-case", "invert-match", "line-number", "quiet",
        "recursive", "extended-regexp", "fixed-strings", "count", "only-matching", "files-with-matches", "max-count=",
        "word-regexp", "no-filename", "regexp=", "text", "null"), anywhere=True)
    shorter = {"--ignore-case": "-i", "--invert-match": "-v", "--line-number": "-n", "--quiet": "-q", "--recursive": "-r",
               "--extended-regexp": "-E", "--fixed-strings": "-F", "--count": "-c", "--only-matching": "-o", "--regexp": "-e",
               "--files-with-matches": "-l", "--max-count": "-m", "--word-regexp": "-w", "--no-filename": "-h", "--text": "-a"}
    flags = [(shorter.get(o, o), v) for o, v in flags]
    f = "".join(o[1:] for o, _v in flags if not o.startswith("--") and o[1:] not in "efmABC")
    have = dict(flags)
    patterns = [v for o, v in flags if o == "-e"]
    for o, v in flags:
        if o == "-f":
            patterns += [ln.decode("utf-8", E) for ln in _lines(c.open(v).read())]
    if not patterns and "-f" not in have:
        if not args:
            raise ToolError("usage: grep [-EFGHhIiLlnoqRSsUVvwxz] [-e pattern] [file ...]", 2)
        patterns = [args.pop(0)]
    patterns = [q for p in patterns for q in p.split("\n")]
    fixed, extended = "F" in f or c.name == "fgrep", "E" in f or "P" in f or c.name == "egrep"
    if fixed:
        source = "|".join(re.escape(p) for p in patterns)
    else:
        source = "|".join(f"(?:{p if 'P' in f else regex(p, extended)})" for p in patterns)
    if "x" in f:
        source = rf"^(?:{source})$"
    elif "w" in f:
        source = rf"(?<!\w)(?:{source})(?!\w)"
    try:
        rx = re.compile(source, re.I if "i" in f else 0)
    except re.error as e:
        raise ToolError(str(e), 2) from None
    before = int(have.get("-B") or have.get("-C") or 0)
    after = int(have.get("-A") or have.get("-C") or 0)
    most = int(have.get("-m") or 1 << 60)
    import fnmatch

    def named(path, option):
        return any(fnmatch.fnmatchcase(posixpath.basename(path), v) for o, v in flags if o == option)
    names = []
    recursive = "r" in f or "R" in f
    for a in args or (["."] if recursive else ["-"]):
        if a != "-" and os.path.isdir(c.host(a)):
            if not recursive:
                c.complain(f"{a}: Is a directory")
                continue
            for d, ds, fs in os.walk(c.host(a)):
                ds[:] = sorted(x for x in ds if not named(x, "--exclude-dir"))
                rel = os.path.relpath(d, c.host(a)).replace("\\", "/")
                for n in sorted(fs):
                    names.append(posixpath.join(a, n) if rel == "." else posixpath.join(a, rel, n))
        else:
            names.append(a)
    if "--include" in have:
        names = [n for n in names if named(n, "--include")]
    names = [n for n in names if not named(n, "--exclude")]
    label = ("H" in f or len(names) > 1 or recursive) and "h" not in f
    any_hit, failed = False, False
    for n in names:
        try:
            data = c.open(n).read()
        except OSError as e:
            if "s" not in f:
                c.complain(f"{n}: {reason(e)}")
            failed = True
            continue
        shown = "(standard input)" if n == "-" else n
        head_ = f"{shown}:" if label else ""
        binary = b"\0" in data[:8192] and "a" not in f and "z" not in f
        if binary and "I" in f:
            continue
        lines = [x.decode("utf-8", E) for x in (data.split(b"\0") if "z" in f else _lines(data))]
        hits, last, due = 0, -1, 0
        for i, ln in enumerate(lines):
            m = rx.search(ln)
            if bool(m) != ("v" in f):
                hits += 1
                any_hit = True
                if "q" in f:
                    return 0
                if "l" in f or "L" in f or binary:
                    break
                if "c" not in f:
                    if "o" in f and "v" not in f:
                        for x in rx.finditer(ln):
                            if x.group(0):
                                c.line(head_ + (f"{i + 1}:" if "n" in f else "") + x.group(0))
                    else:
                        if before or after:
                            start = max(last + 1, i - before)
                            if last >= 0 and start > last + 1:
                                c.line("--")
                            for j in range(start, i):
                                c.line(head_.replace(":", "-") + (f"{j + 1}-" if "n" in f else "") + lines[j])
                        c.line(head_ + (f"{i + 1}:" if "n" in f else "") + ln)
                        last, due = i, after
                if hits >= most:
                    break
            elif due > 0:
                due -= 1
                last = i
                c.line(head_.replace(":", "-") + (f"{i + 1}-" if "n" in f else "") + ln)
        if "c" in f:
            c.line(head_ + str(hits))
        elif "l" in f and hits or "L" in f and not hits:
            c.line(shown)
        elif binary and hits:
            c.line(f"Binary file {shown} matches")
    return 0 if any_hit else 2 if failed else 1


# ======================================================================= sed

@tool("sed")
def sed(c, argv):
    flags, args = options(argv, "Eralnue:f:i:I:s", (), anywhere=False)
    scripts = []
    for o, v in flags:
        if o == "-e":
            scripts.append(v)
        elif o == "-f":
            scripts.append(c.open(v).read().decode("utf-8", E))
    have = {o for o, _v in flags}
    if not scripts:
        if not args:
            raise ToolError("usage: sed script [-Ealnru] [-i extension] [file ...]")
        scripts = [args.pop(0)]
    program = _Sed("\n".join(scripts), bool(have & {"-E", "-r"}), "-n" in have)
    in_place = next((v for o, v in flags if o in ("-i", "-I")), None)
    if in_place is None:
        data = b"".join(d for _n, d in _read(c, args))
        out, code = program.run(data.decode("utf-8", E), c)
        c.out(out)
        return code or _done(c)
    for a in args:
        path = c.host(a)
        with open(path, "rb") as f:
            data = f.read()
        if in_place:
            with open(path + in_place, "wb") as f:
                f.write(data)
        out, _code = program.run(data.decode("utf-8", E), c)
        with open(path, "wb") as f:
            f.write(out.encode("utf-8", E))
    return 0


class _Sed:
    """The commands s y p P d D n N g G h H x q a i c = b t : { } r w l, with their addresses."""

    def __init__(self, text: str, extended: bool, quiet: bool):
        self.text, self.at, self.extended, self.quiet = text, 0, extended, quiet
        if text.startswith("#n\n"):
            self.quiet = True
        self.commands = self.block(False)
        self.labels = {a[2]: i for i, a in enumerate(self.commands) if a[1] == ":"}

    def fail(self, what: str):
        raise ToolError(f'1: "{self.text[:60]}": {what}')

    def peek(self) -> str:
        return self.text[self.at:self.at + 1]

    def space(self, more: str = "") -> None:
        while self.peek() and self.peek() in " \t" + more:
            self.at += 1

    def until(self, mark: str, keep_escaped: bool = True) -> str:
        out = []
        while True:
            ch = self.peek()
            if not ch:
                self.fail("unterminated regular expression")
            self.at += 1
            if ch == "\\":
                nxt = self.peek()
                self.at += 1
                out.append(nxt if nxt == mark and mark not in "()|{}+?" else "\\" + nxt)
            elif ch == "[" and keep_escaped and mark != "[":
                end = self.at
                end += self.text[end:end + 1] == "^"
                end += self.text[end:end + 1] == "]"
                close = self.text.find("]", end)
                if close < 0 or "\n" in self.text[self.at:close]:
                    out.append(ch)
                else:
                    out.append(self.text[self.at - 1:close + 1])
                    self.at = close + 1
            elif ch == mark:
                return "".join(out)
            else:
                out.append(ch)

    def address(self):
        ch = self.peek()
        if ch.isdigit():
            m = re.match(r"\d+", self.text[self.at:])
            self.at += m.end()
            first = int(m.group(0))
            if self.peek() == "~":
                self.at += 1
                m = re.match(r"\d+", self.text[self.at:])
                self.at += m.end()
                return "step", first, int(m.group(0))
            return first
        if ch == "$":
            self.at += 1
            return "$"
        if ch in ("/", "\\") and ch:
            self.at += 1
            if ch == "\\":
                ch = self.peek()
                self.at += 1
            source = self.until(ch)
            flag = 0
            if self.peek() == "I":
                self.at += 1
                flag = re.I
            return re.compile(regex(source, self.extended), flag) if source else "last"
        return None

    def block(self, inner: bool) -> list:
        """A flat list of [addresses, command, argument, ...]; { } become jumps."""
        out: list = []
        while True:
            self.space("\n;")
            ch = self.peek()
            if not ch:
                if inner:
                    self.fail("unexpected EOF (pending }'s)")
                return out
            if ch == "}":
                if not inner:
                    self.fail("unexpected }")
                self.at += 1
                return out
            if ch == "#":
                self.at = self.text.find("\n", self.at)
                if self.at < 0:
                    self.at = len(self.text)
                continue
            a = self.address()
            b = None
            if a is not None:
                self.space()
                if self.peek() == ",":
                    self.at += 1
                    self.space()
                    if self.peek() == "+":
                        self.at += 1
                        m = re.match(r"\d+", self.text[self.at:])
                        self.at += m.end()
                        b = ("+", int(m.group(0)))
                    else:
                        b = self.address()
                self.space()
            negate = False
            while self.peek() == "!":
                negate = True
                self.at += 1
                self.space()
            where = {"a": a, "b": b, "not": negate, "on": False, "end": 0}
            cmd = self.peek()
            self.at += 1
            if cmd == "{":
                body = self.block(True)
                base = [[where, "{", len(body)]]
                out += base + body
                continue
            out.append([where, cmd, self.argument(cmd)])

    def argument(self, cmd: str):
        if cmd == "s":
            mark = self.peek()
            self.at += 1
            source, new = self.until(mark), self.replacement(mark)
            m = re.match(r"[gpiImMe\d]*", self.text[self.at:])
            self.at += m.end()
            f, target = m.group(0), None
            if self.peek() == "w":
                target = self.rest()[1:].strip()
            which = re.sub(r"\D", "", f)
            return (re.compile(regex(source, self.extended), (re.I if "i" in f.lower() else 0) | (re.M if "m" in f.lower() else 0))
                    if source else None, new, "g" in f, int(which or 1), "p" in f, target)
        if cmd == "y":
            mark = self.peek()
            self.at += 1
            a, b = unescape(self.until(mark, False)), unescape(self.until(mark, False))
            if len(a) != len(b):
                self.fail("transform strings are not the same length")
            return str.maketrans(a, b)
        if cmd in ("a", "i", "c"):
            self.space()
            if self.peek() == "\\":
                self.at += 1
                self.space()
                if self.peek() == "\n":
                    self.at += 1
            lines = []
            while True:
                end = self.text.find("\n", self.at)
                ln = self.text[self.at:end if end >= 0 else len(self.text)]
                self.at = end + 1 if end >= 0 else len(self.text)
                if ln.endswith("\\") and end >= 0:
                    lines.append(ln[:-1])
                    continue
                lines.append(ln)
                break
            return re.sub(r"\\(.)", r"\1", "\n".join(lines)) + "\n"
        if cmd in ("b", "t", "T", ":", "r", "w"):
            return self.rest(stop=";}" if cmd in ("b", "t", "T") else ";" if cmd == ":" else "").strip()
        if cmd in ("q", "Q", "l"):
            m = re.match(r"\s*(\d*)", self.text[self.at:])
            self.at += m.end()
            return int(m.group(1) or 0)
        if cmd in "pPdDnNgGhHx=z":
            return None
        self.fail(f"invalid command code {cmd}")

    def rest(self, stop: str = "") -> str:
        start = self.at
        while self.peek() and self.peek() != "\n" and self.peek() not in stop:
            self.at += 1
        return self.text[start:self.at]

    def replacement(self, mark: str):
        """A list of text, group numbers, and case changes."""
        out, text = [], ""
        while True:
            ch = self.peek()
            if not ch:
                self.fail("unterminated substitute in regular expression")
            self.at += 1
            if ch == mark:
                return out + [text]
            if ch == "&":
                out += [text, 0]
                text = ""
            elif ch == "\\":
                nxt = self.peek()
                self.at += 1
                if nxt.isdigit():
                    out += [text, int(nxt)]
                    text = ""
                elif nxt in "ULEul" and nxt:
                    out += [text, ("case", nxt)]
                    text = ""
                else:
                    text += {"n": "\n", "t": "\t", "r": "\r"}.get(nxt, nxt)
            else:
                text += ch

    def matches(self, where, state) -> bool:
        def hit(a):
            if a is None:
                return True
            if a == "$":
                return state["n"] >= state["total"]
            if isinstance(a, int):
                return state["n"] == a
            if isinstance(a, tuple) and a[0] == "step":
                return state["n"] >= a[1] and (state["n"] - a[1]) % max(1, a[2]) == 0
            rx = state["last"] if a == "last" else a
            state["last"] = rx
            return bool(rx.search(state["space"]))
        a, b = where["a"], where["b"]
        if b is None:
            result = hit(a)
        elif where["on"]:
            result = True
            if isinstance(b, int) and state["n"] >= b or isinstance(b, tuple) and state["n"] >= where["end"] or \
                    not isinstance(b, (int, tuple)) and hit(b):
                where["on"] = False
                if isinstance(b, int) and state["n"] > b:
                    result = hit(a)
        else:
            result = hit(a)
            if result:
                where["on"] = not (isinstance(b, int) and b <= state["n"])
                if isinstance(b, tuple):
                    where["end"] = state["n"] + b[1]
                    where["on"] = b[1] > 0
        return result != where["not"]

    def substitute(self, how, state) -> bool:
        rx, new, every, which, show, _target = how
        rx = rx or state["last"]
        state["last"] = rx
        count = [0]

        def one(m):
            count[0] += 1
            if count[0] < which or count[0] > which and not every:
                return m.group(0)
            done[0] = True
            out, case, once = [], "", ""
            for part in new:
                if isinstance(part, tuple):
                    if part[1] in "UL":
                        case = part[1]
                    elif part[1] == "E":
                        case = ""
                    else:
                        once = part[1]
                    continue
                text = (m.group(part) or "") if isinstance(part, int) else part
                text = text.upper() if case == "U" else text.lower() if case == "L" else text
                if once and text:
                    text = (text[0].upper() if once == "u" else text[0].lower()) + text[1:]
                    once = ""
                out.append(text)
            return "".join(out)
        done = [False]
        state["space"] = rx.sub(one, state["space"])
        return done[0]

    def run(self, text: str, c):
        ends = text.endswith("\n") or not text
        lines = text.split("\n")
        if ends:
            lines.pop()
        out: List[str] = []
        state = {"n": 0, "total": len(lines), "space": "", "last": None}
        hold, code, written = "", 0, {}
        for where, *_x in self.commands:
            where["on"] = False
        stop, keep = False, None
        while (state["n"] < len(lines) or keep is not None) and not stop:
            if keep is None:
                state["space"] = lines[state["n"]]
                state["n"] += 1
            else:
                state["space"], keep = keep, None
            after, i, flag, deleted, steps = [], 0, False, False, 0
            while i < len(self.commands):
                steps += 1
                if steps > 1_000_000:
                    raise ToolError("the script does not end")
                where, cmd, arg = self.commands[i]
                i += 1
                if cmd == ":":
                    continue
                if not self.matches(where, state):
                    if cmd == "{":
                        i += arg
                    continue
                if cmd == "s":
                    if self.substitute(arg, state):
                        flag = True
                        if arg[4]:
                            out.append(state["space"] + "\n")
                        if arg[5]:
                            written.setdefault(arg[5], []).append(state["space"] + "\n")
                elif cmd == "y":
                    state["space"] = state["space"].translate(arg)
                elif cmd == "p":
                    out.append(state["space"] + "\n")
                elif cmd == "P":
                    out.append(state["space"].split("\n", 1)[0] + "\n")
                elif cmd == "d":
                    deleted = True
                    break
                elif cmd == "D":
                    deleted = True
                    if "\n" in state["space"]:
                        keep = state["space"].split("\n", 1)[1]
                    break
                elif cmd in "nN":
                    if state["n"] >= len(lines):
                        stop = True
                        break
                    if cmd == "n":
                        if not self.quiet:
                            out.append(state["space"] + "\n")
                        state["space"] = lines[state["n"]]
                    else:
                        state["space"] += "\n" + lines[state["n"]]
                    state["n"] += 1
                elif cmd == "g":
                    state["space"] = hold
                elif cmd == "G":
                    state["space"] += "\n" + hold
                elif cmd == "h":
                    hold = state["space"]
                elif cmd == "H":
                    hold += "\n" + state["space"]
                elif cmd == "x":
                    state["space"], hold = hold, state["space"]
                elif cmd == "=":
                    out.append(f"{state['n']}\n")
                elif cmd == "l":
                    out.append(state["space"].encode("unicode_escape").decode() + "$\n")
                elif cmd == "z":
                    state["space"] = ""
                elif cmd == "a":
                    after.append(arg)
                elif cmd == "i":
                    out.append(arg)
                elif cmd == "c":
                    if not where["on"]:
                        out.append(arg)
                    deleted = True
                    break
                elif cmd == "r":
                    try:
                        after.append(c.open(arg).read().decode("utf-8", E))
                    except OSError:
                        pass
                elif cmd == "w":
                    written.setdefault(arg, []).append(state["space"] + "\n")
                elif cmd in ("q", "Q"):
                    stop, code = True, arg
                    deleted = cmd == "Q"
                    break
                elif cmd in ("b", "t", "T"):
                    if cmd == "b" or flag == (cmd == "t"):
                        flag = False
                        if not arg:
                            break
                        if arg not in self.labels:
                            raise ToolError(f"undefined label '{arg}'")
                        i = self.labels[arg]
                    elif cmd == "T":
                        flag = False
            if not deleted and not self.quiet:
                last = state["n"] >= len(lines) and not ends and keep is None
                out.append(state["space"] + ("" if last and not after else "\n"))
            out += after
        for name, parts in written.items():
            if name == "/dev/stdout":
                out += parts
            else:
                with c.open(name, "wb") as f:
                    f.write("".join(parts).encode("utf-8", E))
        return "".join(out), code


# ======================================================================= the small ones

@tool("seq")
def seq(c, argv):
    flags, args = options([("\0" + a if re.fullmatch(r"-[\d.]+", a) else a) for a in argv], "f:s:t:w")
    n = [float(a.lstrip("\0")) for a in args]
    first, step, last = (1.0, 1.0, n[0]) if len(n) == 1 else (n[0], 1.0, n[1]) if len(n) == 2 else n[:3]
    if len(n) == 2 and last < first:
        step = -1.0
    if step == 0:
        raise ToolError("zero increment")
    form, sep = dict(flags).get("-f"), unescape(dict(flags).get("-s", "\n"))
    places = max([len(a.partition(".")[2]) for a in args] or [0])
    out, i = [], 0
    while (last - (first + i * step)) * (1 if step > 0 else -1) >= -1e-9:
        v = first + i * step
        out.append(form % v if form else f"{v:.{places}f}")
        i += 1
    if ("-w", "") in flags and out:
        wide = max(len(x) for x in out)
        out = [x.zfill(wide) for x in out]
    c.out("".join(x + sep for x in out) if sep == "\n" else sep.join(out) + (sep if out else "") + "\n")
    return 0


@tool("yes")
def yes(c, argv):
    text = (" ".join(argv) or "y") + "\n"
    try:
        while True:
            c.out(text * 512)
            c.stdout.flush()
    except OSError:
        raise BrokenPipeError from None


@tool("rev")
def rev(c, argv):
    for _n, data in _read(c, argv):
        for ln in _lines(data):
            c.line(ln.decode("utf-8", E)[::-1])
    return _done(c)


@tool("nl")
def nl(c, argv):
    flags, args = options(argv, "b:w:s:n:")
    have, n = dict(flags), 0
    for _n, data in _read(c, args):
        for ln in _lines(data):
            if ln or have.get("-b") == "a":
                n += 1
                c.out(f"{n:>{int(have.get('-w', 6))}}{have.get('-s', chr(9))}".encode() + ln + b"\n")
            else:
                c.out(b"\n")
    return _done(c)


@tool("base64")
def base64(c, argv):
    flags, args = options(argv, "dDi:o:b:w:h", ("decode", "input=", "output=", "break="), anywhere=True)
    have = dict(flags)
    data = c.open(have.get("-i") or have.get("--input") or (args[0] if args else "-")).read()
    if set(have) & {"-d", "-D", "--decode"}:
        try:
            out = b64.b64decode(bytes(x for x in data if x > 32))
        except ValueError:
            raise ToolError("(stdin): error decoding base64 input stream") from None
    else:
        text, wide = b64.b64encode(data), int(have.get("-b") or have.get("--break") or have.get("-w") or 0)
        out = b"".join(text[i:i + wide] + b"\n" for i in range(0, len(text), wide)) if wide else text + b"\n"
    target = have.get("-o") or have.get("--output")
    if target and target != "-":
        with c.open(target, "wb") as f:
            f.write(out)
    else:
        c.out(out)
    return 0


@tool("md5", "md5sum", "shasum", "sha1sum", "sha256sum", "sha512sum")
def digests(c, argv):
    flags, args = options(argv, "qrps:a:bct", ("check", "algorithm="), anywhere=True)
    have = dict(flags)
    if c.name.startswith("md5"):
        kind = "md5"
    else:
        kind = "sha" + (have.get("-a") or have.get("--algorithm") or re.sub(r"\D", "", c.name[2:]) or "1")
    if c.name == "md5" and "-s" in have:
        c.line(f'MD5 ("{have["-s"]}") = {hashlib.md5(have["-s"].encode()).hexdigest()}')
        return 0
    if "-c" in have or "--check" in have:
        bad = 0
        for _n, data in _read(c, args):
            for ln in _lines(data):
                want, _s, name = ln.decode("utf-8", E).partition(" ")
                name = name.lstrip(" *")
                got = hashlib.new(kind, c.open(name).read()).hexdigest()
                c.line(f"{name}: {'OK' if got == want.lower() else 'FAILED'}")
                bad |= got != want.lower()
        return int(bad)
    for name, data in _read(c, args):
        h = hashlib.new(kind, data).hexdigest()
        if c.name == "md5":
            c.line(h if not args or "-q" in have else f"{h} {name}" if "-r" in have else f"MD5 ({name}) = {h}")
        else:
            c.line(f"{h}  {name}")
    return _done(c)


@tool("cmp")
def cmp(c, argv):
    flags, args = options(argv, "lsxz")
    if len(args) < 2:
        raise ToolError("usage: cmp [-ls] file1 file2", 2)
    a, b = (c.open(n).read() for n in args[:2])
    if a == b:
        return 0
    at = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), None)
    if ("-s", "") not in flags:
        if at is None:
            c.complain(f"EOF on {args[0] if len(a) < len(b) else args[1]}")
        else:
            c.line(f"{args[0]} {args[1]} differ: char {at + 1}, line {a[:at].count(10) + 1}")
    return 1


@tool("diff")
def diff(c, argv):
    import difflib

    flags, args = options(argv, "abBcdilNpqrstuwTU:C:x:", ("brief", "unified=", "unified", "strip-trailing-cr"), anywhere=True)
    f = "".join(o.lstrip("-")[:1] for o, _v in flags)
    if len(args) < 2:
        raise ToolError("usage: diff [-u] file1 file2", 2)
    pairs = [(args[0], args[1])]
    if os.path.isdir(c.host(args[0])) and os.path.isdir(c.host(args[1])):
        left, right = (set(os.listdir(c.host(a))) for a in args[:2])
        pairs, code = [], 0
        for n in sorted(left | right):
            if n not in left or n not in right:
                c.line(f"Only in {args[0] if n in left else args[1]}: {n}")
                code = 1
            else:
                pairs.append((posixpath.join(args[0], n), posixpath.join(args[1], n)))
        return max([code] + [diff(c, [o + v for o, v in flags] + list(p)) for p in pairs if
                             "r" in f or not os.path.isdir(c.host(p[0]))])
    a, b = (c.open(n).read().decode("utf-8", E) for n in pairs[0])
    x, y = a.splitlines(), b.splitlines()
    if "w" in f or "b" in f or "i" in f:
        def plain(s):
            s = re.sub(r"\s+", "" if "w" in f else " ", s.rstrip()) if "w" in f or "b" in f else s
            return s.lower() if "i" in f else s
        same = [plain(s) for s in x] == [plain(s) for s in y]
    else:
        same = a == b
    if same:
        return 0
    if "q" in f or "--brief" in dict(flags):
        c.line(f"Files {args[0]} and {args[1]} differ")
        return 1
    if "u" in f or "U" in f:
        n = int(dict(flags).get("-U") or dict(flags).get("--unified") or 3)
        stamp = [time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(c.host(p)) if p != "-" else 0)) for p in args[:2]]
        for ln in difflib.unified_diff(x, y, args[0], args[1], stamp[0], stamp[1], n, lineterm=""):
            c.line(ln)
        return 1
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, False).get_opcodes():
        if tag == "equal":
            continue

        def span(p, q):
            return str(q) if q - p <= 1 else f"{p + 1},{q}"
        left = span(i1, i2) if i2 > i1 else str(i1)
        right = span(j1, j2) if j2 > j1 else str(j1)
        c.line(f"{left}{ {'replace': 'c', 'delete': 'd', 'insert': 'a'}[tag]}{right}")
        for ln in x[i1:i2]:
            c.line("< " + ln)
        if tag == "replace":
            c.line("---")
        for ln in y[j1:j2]:
            c.line("> " + ln)
    return 1


@tool("true", ":")
def true(_c, _argv):
    return 0


@tool("false")
def false(_c, _argv):
    return 1


@tool("sleep")
def sleep(_c, argv):
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    time.sleep(sum(float(a.rstrip("smhd")) * units.get(a[-1], 1) for a in argv))
    return 0


@tool("test", "[")
def test(c, argv):
    if c.name == "[":
        if not argv or argv[-1] != "]":
            raise ToolError("missing ]", 2)
        argv = argv[:-1]
    words = list(argv)

    def number(x):
        try:
            return int(x)
        except ValueError:
            raise ToolError(f"{x}: integer expression expected", 2) from None

    def one(w):
        if not w:
            return False
        if len(w) == 1:
            return w[0] != ""
        if w[0] == "!":
            return not one(w[1:])
        if len(w) == 3 and w[1] in ("=", "==", "!=", "<", ">"):
            return {"=": w[0] == w[2], "==": w[0] == w[2], "!=": w[0] != w[2], "<": w[0] < w[2], ">": w[0] > w[2]}[w[1]]
        if len(w) == 3 and w[1] in ("-eq", "-ne", "-lt", "-le", "-gt", "-ge"):
            a, b = number(w[0]), number(w[2])
            return {"-eq": a == b, "-ne": a != b, "-lt": a < b, "-le": a <= b, "-gt": a > b, "-ge": a >= b}[w[1]]
        if len(w) == 3 and w[1] in ("-nt", "-ot", "-ef"):
            a, b = c.host(w[0]), c.host(w[2])
            if w[1] == "-ef":
                return os.path.exists(a) and os.path.exists(b) and os.path.samefile(a, b)
            ta, tb = (os.path.getmtime(p) if os.path.exists(p) else -1 for p in (a, b))
            return ta > tb if w[1] == "-nt" else ta < tb
        if len(w) == 2:
            p = c.host(w[1])
            checks = {"-n": lambda: w[1] != "", "-z": lambda: w[1] == "", "-e": lambda: os.path.exists(p), "-f": lambda: os.path.isfile(p),
                      "-d": lambda: os.path.isdir(p), "-s": lambda: os.path.exists(p) and os.path.getsize(p) > 0,
                      "-r": lambda: os.access(p, os.R_OK), "-w": lambda: os.access(p, os.W_OK), "-x": lambda: os.access(p, os.X_OK),
                      "-L": lambda: os.path.islink(p), "-h": lambda: os.path.islink(p), "-t": lambda: os.isatty(int(w[1]))}
            if w[0] in checks:
                return checks[w[0]]()
        for op, join in (("-o", any), ("-a", all)):
            if op in w:
                i = w.index(op)
                return join((one(w[:i]), one(w[i + 1:])))
        raise ToolError("syntax error", 2)
    return 0 if one(words) else 1


@tool("expr")
def expr(c, argv):
    words = list(argv)

    def number(x):
        try:
            return int(x)
        except ValueError:
            raise ToolError("non-integer argument", 2) from None

    def level(n):
        ops = (("|",), ("&",), ("=", "==", "!=", "<", ">", "<=", ">="), ("+", "-"), ("*", "/", "%"), (":",))
        if n == len(ops):
            if not words:
                raise ToolError("syntax error", 2)
            w = words.pop(0)
            if w == "(":
                v = level(0)
                words.pop(0)
                return v
            return w
        a = level(n + 1)
        while words and words[0] in ops[n]:
            op, b = words.pop(0), level(n + 1)
            if op == "|":
                a = a if a not in ("", "0") else b
            elif op == "&":
                a = a if a not in ("", "0") and b not in ("", "0") else "0"
            elif op == ":":
                m = re.match(regex(b, False), a)
                a = (m.group(1) or "" if m.re.groups else str(m.end())) if m else ("" if r"\(" in b else "0")
            elif n == 2:
                x, y = (int(a), int(b)) if re.fullmatch(r"-?\d+", a) and re.fullmatch(r"-?\d+", b) else (a, b)
                a = str(int({"=": x == y, "==": x == y, "!=": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]))
            else:
                x, y = number(a), number(b)
                if op in "/%" and y == 0:
                    raise ToolError("division by zero", 2)
                a = str(x + y if op == "+" else x - y if op == "-" else x * y if op == "*" else int(x / y) if op == "/" else
                        x - y * int(x / y))
        return a
    v = level(0)
    c.line(v)
    return int(v in ("", "0"))

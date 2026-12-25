"""tar, ditto, zip, gzip and disk images, as macOS's own take their arguments."""

from __future__ import annotations

import bz2
import fnmatch
import gzip
import io
import lzma
import os
import posixpath
import shutil
import stat
import struct
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path
from typing import List, Optional

from . import ToolError, options, reason, tool
from .files import copy, remove


def _inside(root: str, name: str) -> Optional[str]:
    """Where a member of an archive goes; None: outside of the folder it is unpacked in."""
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if ".." in parts or not parts:
        return None
    if os.name == "nt":                                   # names Windows does not take
        parts = ["".join("_" if ch in '<>:"|?*\\' or ord(ch) < 32 else ch for ch in p).rstrip(" .") or "_" for p in parts]
    path = os.path.join(root, *parts)
    real, top = os.path.realpath(os.path.dirname(path)), os.path.realpath(root)
    return path if real == top or real.startswith(top.rstrip(os.sep) + os.sep) else None      # (no way out by a link)


def _link(target: str, path: str, root: str) -> None:
    """A link inside what is unpacked. Where Windows does not let the user make one: a copy, later (see _settle)."""
    if os.path.lexists(path):
        remove(path)
    try:
        os.symlink(target, path)
    except OSError:
        if os.name != "nt":
            raise
        _later.append((target, path, root))


_later: List[tuple] = []


def _settle() -> None:
    for _ in range(3):
        for item in list(_later):
            target, path, root = item
            there = os.path.normpath(os.path.join(os.path.dirname(path), target))
            if os.path.exists(there) and os.path.realpath(there).startswith(os.path.realpath(root)):
                copy(there, path)
                _later.remove(item)
    _later.clear()


# ======================================================================= tar

LONG = ("strip-components=", "disable-copyfile", "exclude=", "include=", "file=", "directory=", "gzip", "bzip2", "xz",
        "extract", "create", "list", "verbose", "no-same-owner", "no-same-permissions", "no-xattrs", "no-mac-metadata",
        "numeric-owner", "uid=", "gid=", "uname=", "gname=", "keep-old-files", "format=", "null", "files-from=", "zstd",
        "no-recursion", "same-permissions", "preserve-permissions", "totals", "options=", "overwrite", "auto-compress",
        "no-acls", "no-fflags", "fflags", "acls", "xattrs", "mac-metadata", "to-stdout", "cd=", "newer-mtime=", "posix", "append")


@tool("tar", "bsdtar")
def tar(c, argv):
    if argv and not argv[0].startswith("-"):              # "tar xzf a.tgz": the letters, then their arguments in order
        letters, rest = argv[0], list(argv[1:])
        argv = []
        for x in letters:
            argv += ["-" + x] + ([rest.pop(0)] if x in "fCbXTsI" and rest else [])
        argv += rest
    flags, args = options(argv, "xctruzjJyvkmopPf:C:X:T:O:wqhLHnb:s:lBSUaZ".replace("O:", "O"), LONG, anywhere=False)
    # -C among the names changes the folder for those that follow
    mode, archive, folder, strip, left_out, only, pack, keep, verbose, to_stdout, names_from = "", "-", ".", 0, [], [], "", False, False, False, ""
    for o, v in flags:
        if o in ("-x", "-c", "-t", "-r", "-u") or o in ("--extract", "--create", "--list", "--append"):
            mode = {"--extract": "x", "--create": "c", "--list": "t", "--append": "r"}.get(o, o[1:])
        elif o in ("-f", "--file"):
            archive = v
        elif o in ("-C", "--cd", "--directory"):
            folder = v if v.startswith("/") else posixpath.join(folder, v)
        elif o == "--strip-components":
            strip = int(v)
        elif o == "--exclude":
            left_out.append(v)
        elif o == "-X":
            left_out += c.open(v).read().decode().split("\n")
        elif o == "--include":
            only.append(v)
        elif o in ("-z", "--gzip", "-Z"):
            pack = "gz"
        elif o in ("-j", "-y", "--bzip2"):
            pack = "bz2"
        elif o in ("-J", "--xz"):
            pack = "xz"
        elif o in ("-a", "--auto-compress"):
            pack = "auto"
        elif o in ("-k", "--keep-old-files"):
            keep = True
        elif o in ("-v", "--verbose"):
            verbose = True
        elif o in ("-O", "--to-stdout"):
            to_stdout = True
        elif o in ("-T", "--files-from"):
            names_from = v
    if not mode:
        raise ToolError("Must specify one of -c, -r, -t, -u, -x", 1)
    left_out = [p for p in left_out if p]

    def wanted(name: str) -> bool:
        plain = name.rstrip("/")
        parts = plain.split("/")

        def match(p):
            return any(fnmatch.fnmatchcase("/".join(parts[i:j]), p.rstrip("/"))
                       for i in range(len(parts)) for j in range(i + 1, len(parts) + 1))
        return not any(match(p) for p in left_out) and (not only or any(match(p) for p in only))
    if mode in "cru":
        if mode != "c":
            raise ToolError("adding to an archive is not supported", 1)
        if names_from:
            args = args + [n for n in c.open(names_from).read().decode().replace("\0", "\n").split("\n") if n]
        return _pack(c, archive, folder, args, pack, wanted, verbose)
    stream = c.open(archive)
    try:
        with tarfile.open(fileobj=_unpacked(stream), mode="r|") as t:
            return _unpack(c, t, c.host(folder), args, mode, strip, wanted, keep, verbose, to_stdout)
    except (tarfile.TarError, EOFError, lzma.LZMAError, OSError) as e:
        if isinstance(e, OSError) and e.filename:
            raise
        raise ToolError(f"Error opening archive: {e}", 1) from None
    finally:
        if archive != "-":
            stream.close()


def _unpacked(stream):
    """What is in a compressed stream (which may have several parts, as parallel compressors write them)."""
    stream = stream if hasattr(stream, "peek") else io.BufferedReader(stream)
    head = stream.peek(6)[:6]
    if head[:2] == b"\x1f\x8b":
        return gzip.GzipFile(fileobj=stream)
    if head[:3] == b"BZh":
        return bz2.BZ2File(stream)
    if head == b"\xfd7zXZ\0" or head[:3] == b"]\0\0":
        return lzma.LZMAFile(stream)
    return stream


def _pack(c, archive, folder, args, pack, wanted, verbose) -> int:
    if pack == "auto":
        pack = {".tgz": "gz", ".gz": "gz", ".tbz": "bz2", ".bz2": "bz2", ".txz": "xz", ".xz": "xz"}.get(
            posixpath.splitext(archive)[1], "")
    out, code = c.open(archive, "wb"), 0
    with tarfile.open(fileobj=out, mode="w|" + pack, format=tarfile.PAX_FORMAT) as t:
        i = 0
        while i < len(args):
            if args[i] == "-C":
                folder = args[i + 1] if args[i + 1].startswith("/") else posixpath.join(folder, args[i + 1])
                i += 2
                continue
            name = args[i]
            i += 1
            top = c.host(posixpath.join(folder, name))
            if not os.path.lexists(top):
                c.complain(f"{name}: Cannot stat: No such file or directory")
                code = 1
                continue

            def add(path, shown):
                if not wanted(shown):
                    return
                info = t.gettarinfo(path, shown.lstrip("/"))
                if info is None:
                    return
                info.uid, info.gid, info.uname, info.gname = 501, 20, c.env.get("USER", "user"), "staff"
                if verbose:
                    c.stderr.write(f"a {shown}\n".encode())
                if info.isreg():
                    with open(path, "rb") as f:
                        t.addfile(info, f)
                else:
                    t.addfile(info)
                if info.isdir():
                    for n in sorted(os.listdir(path)):
                        add(os.path.join(path, n), shown.rstrip("/") + "/" + n)
            add(top, name)
    if archive != "-":
        out.close()
    return code


def _unpack(c, t, root, args, mode, strip, wanted, keep, verbose, to_stdout) -> int:
    found, folders = set(), []
    for info in t:
        name = info.name
        if args:
            hit = next((a for a in args if fnmatch.fnmatchcase(name, a.rstrip("/")) or name.startswith(a.rstrip("/") + "/")), None)
            if hit is None:
                continue
            found.add(hit)
        if not wanted(name):
            continue
        if mode == "t":
            shown = name + ("/" if info.isdir() else "")
            if verbose:
                when = time.strftime("%b %d %H:%M %Y", time.localtime(info.mtime))
                kind = "d" if info.isdir() else "l" if info.issym() else "-"
                shown = f"{kind}{stat.filemode(info.mode)[1:]}  0 {info.uname or info.uid} {info.gname or info.gid} " \
                        f"{info.size:>10} {when} {shown}" + (f" -> {info.linkname}" if info.issym() else "")
            c.line(shown)
            continue
        parts = [p for p in name.split("/") if p not in ("", ".")][strip:]
        if not parts:
            continue
        if to_stdout:
            if info.isreg():
                shutil.copyfileobj(t.extractfile(info), c.stdout)
            continue
        path = _inside(root, "/".join(parts))
        if path is None:
            c.complain(f"{name}: Path contains '..' or leaves the folder")
            continue
        if keep and os.path.lexists(path) and not info.isdir():
            continue
        if verbose:
            c.stderr.write(f"x {'/'.join(parts)}\n".encode("utf-8", "surrogateescape"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if info.isdir():
            os.makedirs(path, exist_ok=True)
            folders.append((path, info))
            continue
        if info.issym():
            _link(info.linkname, path, root)
            continue
        if info.islnk():
            source = _inside(root, "/".join([p for p in info.linkname.split("/") if p not in ("", ".")][strip:]))
            if source and os.path.exists(source):
                copy(source, path)
            continue
        if not info.isreg():
            continue
        if os.path.lexists(path):
            remove(path)
        with open(path, "wb") as f:
            shutil.copyfileobj(t.extractfile(info), f)
        _finish(path, info.mode, info.mtime)
    for path, info in reversed(folders):
        _finish(path, info.mode | 0o700, info.mtime)
    _settle()
    missing = [a for a in args if a not in found]
    for a in missing:
        c.complain(f"{a}: Not found in archive")
    return 1 if missing else 0


def _finish(path: str, mode: int, mtime: float) -> None:
    try:
        os.utime(path, (mtime, mtime))
        if os.name != "nt":
            os.chmod(path, mode & 0o777)
    except OSError:
        pass


# ======================================================================= zip

def _zip_names(z: zipfile.ZipFile):
    """(entry, its name): names without the UTF-8 mark are often UTF-8 all the same (macOS writes them so)."""
    for info in z.infolist():
        name = info.filename
        if not info.flag_bits & 0x800:
            try:
                name = name.encode("cp437").decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
        yield info, name


def unzip_to(c, archive: str, root: str, patterns=(), overwrite=True, verbose=None, flat=False, left_out=()) -> int:
    found = 0
    with zipfile.ZipFile(c.host(archive)) as z:
        for info, name in _zip_names(z):
            if patterns and not any(fnmatch.fnmatchcase(name, p) for p in patterns) or \
                    any(fnmatch.fnmatchcase(name, p) for p in left_out):
                continue
            found += 1
            if name.startswith("__MACOSX/") or posixpath.basename(name).startswith("._") and "__MACOSX" in name:
                continue
            path = _inside(root, posixpath.basename(name) if flat else name)
            mode = info.external_attr >> 16
            if path is None:
                continue
            if name.endswith("/"):
                if not flat:
                    os.makedirs(path, exist_ok=True)
                continue
            if os.path.lexists(path) and not overwrite:
                continue
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if verbose:
                verbose(name, info)
            if stat.S_ISLNK(mode):
                _link(z.read(info).decode("utf-8"), path, root)
                continue
            if os.path.lexists(path):
                remove(path)
            with z.open(info) as src, open(path, "wb") as dst:
                shutil.copyfileobj(src, dst)
            _finish(path, mode & 0o777 or 0o644, time.mktime(info.date_time + (0, 0, -1)))
    _settle()
    return found


@tool("unzip", "zipinfo")
def unzip(c, argv):
    archive_first = [a for a in argv if not a.startswith("-")]
    flags, args = options(argv, "ablnopqtuvzZ1jUCLKXd:x:", anywhere=True)
    f = "".join(o[1:] for o, _v in flags)
    if not archive_first or not args:
        raise ToolError("usage: unzip [-lnopqtv] [-d folder] archive [names]", 10)
    archive, patterns = args[0], args[1:]
    if not os.path.exists(c.host(archive)) and os.path.exists(c.host(archive + ".zip")):
        archive += ".zip"
    if not zipfile.is_zipfile(c.host(archive)):
        raise ToolError(f"cannot find or open {archive}, or it is not a zip archive.", 9)
    if c.name == "zipinfo" or "Z" in f or "l" in f or "v" in f:
        with zipfile.ZipFile(c.host(archive)) as z:
            entries = [(i, n) for i, n in _zip_names(z) if not patterns or any(fnmatch.fnmatchcase(n, p) for p in patterns)]
            if "1" in f or c.name == "zipinfo" and "l" not in f:
                for _i, n in entries:
                    c.line(n)
                return 0
            c.line(f"Archive:  {archive}\n  Length      Date    Time    Name\n---------  ---------- -----   ----")
            for i, n in entries:
                c.line(f"{i.file_size:>9}  {i.date_time[1]:02}-{i.date_time[2]:02}-{i.date_time[0]} "
                       f"{i.date_time[3]:02}:{i.date_time[4]:02}   {n}")
            c.line(f"---------                     -------\n{sum(i.file_size for i, _n in entries):>9}                     "
                   f"{len(entries)} file{'' if len(entries) == 1 else 's'}")
        return 0
    if "p" in f or "c" in f:
        with zipfile.ZipFile(c.host(archive)) as z:
            for i, n in _zip_names(z):
                if (not patterns or any(fnmatch.fnmatchcase(n, p) for p in patterns)) and not n.endswith("/"):
                    c.out(z.read(i))
        return 0
    if "t" in f:
        with zipfile.ZipFile(c.host(archive)) as z:
            bad = z.testzip()
        c.line(f"At least one error was detected in {archive}." if bad else f"No errors detected in compressed data of {archive}.")
        return 2 if bad else 0
    quiet = "q" in f

    def say(name, _info):
        c.line(f"  inflating: {name}")
    if not quiet:
        c.line(f"Archive:  {archive}")
    n = unzip_to(c, archive, c.host(next((v for o, v in flags if o == "-d"), ".")), patterns, "n" not in f,
                 None if quiet else say, "j" in f, [v for o, v in flags if o == "-x"])
    return 0 if n or not patterns else 11


def _zip_add(z: zipfile.ZipFile, path: str, name: str) -> None:
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        info = zipfile.ZipInfo(name, time.localtime(st.st_mtime)[:6])
        info.external_attr, info.create_system = (stat.S_IFLNK | 0o755) << 16, 3
        z.writestr(info, os.readlink(path).replace("\\", "/"))
        return
    info = zipfile.ZipInfo.from_file(path, name, strict_timestamps=False)
    info.create_system = 3
    if os.path.isdir(path):
        z.writestr(info, b"")
        return
    info.compress_type = zipfile.ZIP_DEFLATED
    with open(path, "rb") as src, z.open(info, "w", force_zip64=st.st_size > 1 << 31) as dst:
        shutil.copyfileobj(src, dst)


@tool("zip")
def make_zip(c, argv):
    flags, args = options(argv, "0123456789rjqyXuvmdoTx:i:FD", ("symlinks", "recurse-paths", "quiet"), anywhere=True)
    f = "".join(o.lstrip("-") for o, _v in flags)
    left_out = [v for o, v in flags if o == "-x"]
    if len(args) < 2:
        raise ToolError("usage: zip [-rjqyX] archive.zip file ...", 16)
    archive = args[0] if posixpath.splitext(args[0])[1] else args[0] + ".zip"
    target, code = c.host(archive), 0
    old = []
    if os.path.exists(target):
        with zipfile.ZipFile(target) as z:
            old = [(i, z.read(i)) for i in z.infolist()]
    part = target + ".part"
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
        new = {}

        def add(path, name):
            if any(fnmatch.fnmatchcase(name, p) for p in left_out):
                return
            folder = os.path.isdir(path) and not os.path.islink(path)
            shown = posixpath.basename(name) if "j" in f else name.lstrip("/")
            while shown.startswith("./"):
                shown = shown[2:]
            if shown and shown != "." and not (folder and ("j" in f or "D" in f)):
                new[shown + ("/" if folder else "")] = path
            if folder and ("r" in f or "recurse" in f):
                for n in sorted(os.listdir(path)):
                    add(os.path.join(path, n), posixpath.join(name, n))
        for a in args[1:]:
            if not os.path.lexists(c.host(a)):
                c.complain(f"warning: name not matched: {a}")
                code = 18
                continue
            add(c.host(a), a.rstrip("/"))
        for info, data in old:
            if info.filename not in new:
                z.writestr(info, data)
        for shown, path in new.items():
            follow = os.path.realpath(path) if os.path.islink(path) and "y" not in f and "symlinks" not in f else path
            _zip_add(z, follow, shown)
            if "q" not in f and "quiet" not in f:
                c.line(f"  adding: {shown}")
    os.replace(part, target)
    return code


@tool("ditto")
def ditto(c, argv):
    """ditto a b; ditto -c -k a archive.zip; ditto -x -k archive.zip folder (and cpio archives, unpacked)."""
    known = ("rsrc", "norsrc", "noextattr", "extattr", "noqtn", "qtn", "noacl", "acl", "sequesterRsrc", "keepParent", "arch=",
             "hfsCompression", "nohfsCompression", "preserveHFSCompression", "zlibCompressionLevel=", "password", "bom=",
             "nocache", "noclone", "clone", "nonAtomicCopies", "nopersistRootless", "persistRootless", "rsrcFork")
    flags, args = options(argv, "cxkzjvVX", known)
    names = {o for o, _v in flags}
    if len(args) < 2:
        raise ToolError("usage: ditto [-x|-c] [-k] source ... target", 64)
    *sources, last = args
    if "-x" in names:
        for s in sources:
            if s != "-" and zipfile.is_zipfile(c.host(s)):
                os.makedirs(c.host(last), exist_ok=True)
                unzip_to(c, s, c.host(last))
            else:
                from ...inputs import _cpio_extract

                data = c.open(s).read()
                if data[:2] == b"\x1f\x8b":
                    data = gzip.decompress(data)
                elif data[:3] == b"BZh":
                    data = bz2.decompress(data)
                if data[:6] != b"070707" and data[:6] != b"070701":
                    raise ToolError(f"{s}: Couldn't read PKZip signature", 1)
                _cpio_extract(data, Path(c.host(last)))
        return 0
    if "-c" in names:
        if "-k" not in names:
            raise ToolError("writing cpio archives is not supported; use -k for a zip archive", 1)
        with zipfile.ZipFile(c.host(last), "w", zipfile.ZIP_DEFLATED) as z:
            for s in sources:
                top = c.host(s.rstrip("/"))
                base = posixpath.basename(s.rstrip("/")) if "--keepParent" in names or not os.path.isdir(top) else ""

                def add(path, name):
                    if name:
                        _zip_add(z, path, name + ("/" if os.path.isdir(path) and not os.path.islink(path) else ""))
                    if os.path.isdir(path) and not os.path.islink(path):
                        for n in sorted(os.listdir(path)):
                            add(os.path.join(path, n), posixpath.join(name, n))
                add(top, base)
        return 0
    into = c.host(last)
    for s in sources:
        here = c.host(s)
        if not os.path.lexists(here):
            raise ToolError(f"can't get real path for source '{s}'", 1)
        if os.path.isdir(here):                           # what is in it, into the target
            copy(here, into)
        else:
            os.makedirs(os.path.dirname(os.path.abspath(into)), exist_ok=True)
            copy(here, os.path.join(into, os.path.basename(here)) if os.path.isdir(into) else into)
    return 0


# ======================================================================= gzip and its kin

@tool("gzip", "gunzip", "zcat", "gzcat", "bzip2", "bunzip2", "bzcat", "xz", "unxz", "xzcat")
def compress(c, argv):
    kind = "bz2" if "bz" in c.name or c.name.startswith("bun") else "xz" if "xz" in c.name else "gz"
    opened = {"gz": gzip.open, "bz2": bz2.open, "xz": lzma.open}[kind]
    flags, args = options(argv, "123456789cdfhklnNqrtvzS:", ("stdout", "decompress", "force", "keep", "best", "fast", "quiet",
                                                             "uncompress", "to-stdout", "test"), anywhere=True)
    f = {o.lstrip("-") for o, _v in flags}
    back = bool(f & {"d", "decompress", "uncompress", "t", "test"}) or c.name.startswith(("gun", "bun", "un")) or "cat" in c.name
    shown = bool(f & {"c", "stdout", "to-stdout"}) or "cat" in c.name
    level = max([int(x) for x in f if x.isdigit()] or [6])
    ends = {"gz": (".gz", ".tgz", ".Z", ".z"), "bz2": (".bz2", ".tbz", ".bz", ".tbz2"), "xz": (".xz", ".txz")}[kind]
    code = 0

    def write_packed(src, dst):
        more = {} if kind == "xz" else {"compresslevel": max(1, level)}
        with opened(dst, "wb", **more) as z:
            shutil.copyfileobj(src, z)
    try:
        if not args or args == ["-"]:
            if back:
                with opened(c.stdin, "rb") as z:
                    shutil.copyfileobj(z, c.stdout)
            else:
                write_packed(c.stdin, c.stdout)
            return 0
        for a in args:
            path = c.host(a)
            if not os.path.isfile(path):
                c.complain(f"{a}: No such file or directory" if not os.path.exists(path) else f"{a} is a directory")
                code = 1
                continue
            if back:
                end = next((e for e in ends if path.endswith(e)), "")
                if not end and not shown:
                    c.complain(f"{a}: unknown suffix -- ignored")
                    code = 1
                    continue
                target = path[:-len(end)] + (".tar" if end.startswith(".t") else "") if end else path
                with opened(path, "rb") as z:
                    if f & {"t", "test"}:
                        while z.read(1 << 20):
                            pass
                        continue
                    if shown:
                        shutil.copyfileobj(z, c.stdout)
                        continue
                    with open(target, "wb") as out:
                        shutil.copyfileobj(z, out)
            else:
                target = path + ends[0]
                with open(path, "rb") as src:
                    if shown:
                        write_packed(src, c.stdout)
                        continue
                    with open(target, "wb") as out:
                        write_packed(src, out)
            shutil.copystat(path, target)
            if not f & {"k", "keep"}:
                os.remove(path)
    except (EOFError, zipfile.BadZipFile, lzma.LZMAError, gzip.BadGzipFile, OSError, struct.error) as e:
        if isinstance(e, OSError) and e.errno:
            raise
        raise ToolError(f"data stream error ({reason(e)})", 1) from None
    return code


# ======================================================================= disk images

def _images(c) -> Path:
    from ...download import cache_dir

    d = cache_dir() / "volumes"
    d.mkdir(parents=True, exist_ok=True)
    return d


@tool("hdiutil")
def hdiutil(c, argv):
    """attach (what is on the image is unpacked where it would be mounted), detach, info, verify, imageinfo."""
    import json
    import plistlib

    if not argv:
        raise ToolError("usage: hdiutil <verb> <options>", 1)
    verb, rest = argv[0], argv[1:]
    listed = _images(c) / "mounted.json"
    try:
        mounted = json.loads(listed.read_text("utf-8"))
    except (OSError, ValueError):
        mounted = {}
    as_plist = "-plist" in rest
    if verb in ("attach", "mount"):
        values = {o: rest[rest.index(o) + 1] for o in ("-mountpoint", "-mountroot", "-mountrandom") if o in rest[:-1]}
        taken = set(values.values())
        image = next((a for a in rest if not a.startswith("-") and a not in taken), None)
        if image is None or not os.path.isfile(c.host(image)):
            raise ToolError(f"attach failed - No such file or directory ({image})", 1)
        name = Path(image).stem
        if "-mountpoint" in values:
            point = values["-mountpoint"]
        else:
            root = values.get("-mountroot") or values.get("-mountrandom") or "/Volumes"
            if root == "/Volumes" and not os.path.isdir("/Volumes"):
                root = c.guest(str(_images(c)))
            point = posixpath.join(root, name)
        os.makedirs(c.host(point), exist_ok=True)
        unpack_image(c.host(image), c.host(point))
        device = f"/dev/disk{4 + len(mounted)}"
        mounted[device] = {"image": image, "point": point}
        listed.write_text(json.dumps(mounted), "utf-8")
        if as_plist:
            c.out(plistlib.dumps({"system-entities": [{"content-hint": "Apple_APFS", "dev-entry": device, "mount-point": point,
                                                       "potentially-mountable": True, "volume-kind": "apfs"}]}))
        elif "-quiet" not in rest:
            c.line(f"{device}          \tApple_APFS                     \t{point}")
        return 0
    if verb in ("detach", "eject", "unmount"):
        what = next((a for a in rest if not a.startswith("-")), "")
        for device, m in list(mounted.items()):
            if what.rstrip("/") in (device, m["point"].rstrip("/"), posixpath.basename(device)):
                remove(c.host(m["point"]))
                del mounted[device]
                listed.write_text(json.dumps(mounted), "utf-8")
                if "-quiet" not in rest:
                    c.line(f'"{posixpath.basename(device)}" ejected.')
                return 0
        raise ToolError(f"{verb} failed - No such file or directory", 1)
    if verb == "info":
        if as_plist:
            c.out(plistlib.dumps({"framework": "1", "images": [
                {"image-path": m["image"], "system-entities": [{"dev-entry": d, "mount-point": m["point"]}]}
                for d, m in mounted.items()]}))
        for d, m in [] if as_plist else mounted.items():
            c.line(f"image-path      : {m['image']}\n{d}\t{m['point']}")
        return 0
    if verb in ("verify", "imageinfo", "isencrypted"):
        from ...udif import is_udif

        image = next((a for a in rest if not a.startswith("-")), "")
        if not os.path.isfile(c.host(image)):
            raise ToolError(f"{verb} failed - No such file or directory", 1)
        if verb == "isencrypted":
            c.line("encrypted: NO")
        elif verb == "imageinfo":
            c.line(f"Format: {'UDZO' if is_udif(Path(c.host(image))) else 'UDRW'}")
        else:
            c.line(f'hdiutil: verify: checksum of "{image}" is VALID')
        return 0
    raise ToolError(f"{verb}: not supported on this computer", 1)


def unpack_image(image: str, target: str) -> None:
    from ...inputs import _extract_disk_image

    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(target))) as tmp:
        out = Path(tmp) / "x"
        out.mkdir()
        _extract_disk_image(Path(image), out)
        top = sorted(out.glob("_stage*"))[-1]
        while True:                                       # 7-Zip puts the volume's name around what is on it
            entries = [e for e in top.iterdir() if not e.name.startswith("[")]
            if len(entries) != 1 or not entries[0].is_dir() or entries[0].is_symlink() or \
                    entries[0].suffix in (".app", ".pkg", ".mpkg", ".bundle"):
                break
            top = entries[0]
        for e in entries:
            copy(str(e), os.path.join(target, e.name))

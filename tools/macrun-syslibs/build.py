#!/usr/bin/env python3
"""Build the libraries macOS has in /usr/lib that programs share: libsqlite3, libz and libbz2.

SQLite (public domain), zlib and bzip2 (their own permissive licences) compiled for arm64 macOS; they run in the
emulator like the program itself. SQLite uses the file layer in sqlite_vfs.c. The C headers are the ones
tools/macrun-libcxx/build.py prepares (musl's, with Darwin's types): run that first.

    python tools/macrun-syslibs/build.py [--cc clang-18] [--ld ld64.lld-18]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / "maclayer" / "macrun"
SOURCES = {
    "sqlite-amalgamation-3500400": ("https://www.sqlite.org/2025/sqlite-amalgamation-3500400.zip",
                                    "1d3049dd0f830a025a53105fc79fd2ab9431aea99e137809d064d8ee8356b032"),
    "zlib-1.3.1": ("https://github.com/madler/zlib/releases/download/v1.3.1/zlib-1.3.1.tar.gz",
                   "9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23"),
    "bzip2-1.0.8": ("https://sourceware.org/pub/bzip2/bzip2-1.0.8.tar.gz",
                    "ab5a03176ee106d3f0fa90e381da478ddae405918153cca248e682cd0c4a2269"),
}
SQLITE_OPTIONS = """OS_OTHER=1 THREADSAFE=1 ENABLE_FTS3 ENABLE_FTS3_PARENTHESIS ENABLE_FTS4 ENABLE_FTS5
ENABLE_RTREE ENABLE_COLUMN_METADATA ENABLE_MATH_FUNCTIONS ENABLE_DBSTAT_VTAB ENABLE_STAT4 ENABLE_PREUPDATE_HOOK
ENABLE_SESSION ENABLE_UNLOCK_NOTIFY ENABLE_BYTECODE_VTAB DEFAULT_MEMSTATUS=0 TEMP_STORE=1""".split()
ZLIB = "adler32 crc32 deflate infback inffast inflate inftrees trees zutil compress uncompr gzclose gzlib gzread gzwrite"
BZIP2 = "blocksort huffman crctable randtable compress decompress bzlib"
FCNTL = """/* Darwin's values */
#pragma once
#define O_RDONLY 0
#define O_WRONLY 1
#define O_RDWR 2
#define O_APPEND 0x8
#define O_CREAT 0x200
#define O_TRUNC 0x400
#define O_EXCL 0x800
#define O_CLOEXEC 0x1000000
int open(const char *, int, ...);
"""


def run(cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write(" ".join(map(str, cmd))[:800] + "\n" + r.stdout[-4000:] + r.stderr[-6000:])
        raise SystemExit("failed")
    return r.stdout


def fetch(build: Path, name: str) -> Path:
    url, digest = SOURCES[name]
    if (build / name).is_dir():
        return build / name
    file = build / url.rsplit("/", 1)[1]
    if not file.exists():
        print(f"downloading {url}")
        with urllib.request.urlopen(url) as r:
            file.write_bytes(r.read())
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise SystemExit(f"{file.name}: checksum mismatch")
    if file.suffix == ".zip":
        zipfile.ZipFile(io.BytesIO(data)).extractall(build)
    else:
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            tf.extractall(build)
    return build / name


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default=shutil.which("clang-18") or "clang")
    ap.add_argument("--ld", default=shutil.which("ld64.lld-18") or "ld64.lld")
    ap.add_argument("--nm", default=shutil.which("llvm-nm-18") or "llvm-nm")
    ap.add_argument("--arch", default="arm64", choices=("arm64", "x86_64"))
    ap.add_argument("--build", default="")
    a = ap.parse_args()
    build = Path(a.build or HERE / ("build" if a.arch == "arm64" else f"build-{a.arch}"))
    out = OUT if a.arch == "arm64" else OUT / a.arch
    inc = build / "include"
    inc.mkdir(parents=True, exist_ok=True)
    (inc / "fcntl.h").write_text(FCNTL)
    headers = ROOT / "tools" / "macrun-libcxx" / ("build" if a.arch == "arm64" else f"build-{a.arch}") / "sysroot" / "include"
    if not headers.is_dir():
        raise SystemExit("run tools/macrun-libcxx/build.py first (it prepares the C headers)")
    res = run([a.cc, "-print-resource-dir"]).strip()
    sqlite, zlib, bzip2 = (fetch(build, n) for n in SOURCES)
    # SQLite takes "another system" to mean one without threads
    text = (sqlite / "sqlite3.c").read_text()
    text, n = re.subn(r"(# *)define SQLITE_MUTEX_NOOP\n", r"\1define SQLITE_MUTEX_PTHREADS\n", text)
    if n != 1:
        raise SystemExit("sqlite3.c: could not choose its mutexes")
    (build / "sqlite3.c").write_text(text)
    common = [a.cc, "-target", f"{a.arch}-apple-macos11", "-O2", "-fPIC", "-nostdinc", "-fno-stack-protector", "-w",
              "-D_GNU_SOURCE", f"-isystem{inc}", f"-isystem{headers}", f"-isystem{res}/include"]
    libs = {
        "libsqlite3.dylib": ("/usr/lib/libsqlite3.dylib", [
            (build / "sqlite3.c", [f"-DSQLITE_{o}" for o in SQLITE_OPTIONS] + ["-U__APPLE__", f"-I{sqlite}"]),
            (HERE / "sqlite_vfs.c", [f"-I{sqlite}", "-fvisibility=hidden"])]),
        "libz.1.dylib": ("/usr/lib/libz.1.dylib", [(zlib / f"{n}.c", ["-DHAVE_UNISTD_H", "-DHAVE_HIDDEN"])
                                                   for n in ZLIB.split()]),
        "libbz2.1.0.dylib": ("/usr/lib/libbz2.1.0.dylib", [(bzip2 / f"{n}.c", []) for n in BZIP2.split()]),
    }
    jobs = {}
    for lib, (_name, files) in libs.items():
        for src, flags in files:
            jobs[(lib, src)] = build / f"{lib}-{src.stem}.o"
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as ex:
        list(ex.map(lambda j: run([*common, *dict(libs[j[0][0]][1])[j[0][1]], "-c", j[0][1], "-o", j[1]]), jobs.items()))
    for lib, (name, files) in libs.items():
        run([a.ld, "-dylib", "-arch", a.arch, "-platform_version", "macos", "11.0", "11.0", "-undefined",
             "dynamic_lookup", "-dead_strip", "-install_name", name, "-o", out / lib,
             *[jobs[(lib, s)] for s, _f in files]])
    shutil.copy(zlib / "LICENSE", OUT / "LICENSE.zlib")
    shutil.copy(bzip2 / "LICENSE", OUT / "LICENSE.bzip2")

    sys.path.insert(0, str(ROOT))
    from maclayer.macrun.libsystem import _FUNCS  # noqa: E402

    known = set(run([a.nm, "-gU", "-j", out / "libc.dylib"]).split()) | {"___stdinp", "___stdoutp", "___stderrp"}
    for lib in libs:
        wanted = set(run([a.nm, "-u", "-j", out / lib]).split())
        missing = sorted(u for u in wanted if u not in known and u[1:].split("$")[0] not in _FUNCS)
        print(f"{lib}: {(out / lib).stat().st_size // 1024} KB" +
              (f"; not answered yet: {' '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()

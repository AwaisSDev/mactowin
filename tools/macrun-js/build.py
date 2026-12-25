#!/usr/bin/env python3
"""Build JavaScriptCore.dylib for emulated macOS programs: QuickJS-ng (MIT) with JavaScriptCore's C interface
(jsc.c). It runs inside the emulator like the program itself; JSContext and JSValue are in
mactowin/macrun/javascriptcore.py. Needs clang, ld64.lld and the headers tools/macrun-libcxx/build.py prepares.

    python tools/macrun-js/build.py [--arch x86_64]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import io
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT = ROOT / "mactowin" / "macrun"
VERSION = "0.11.0"
URL = f"https://github.com/quickjs-ng/quickjs/archive/refs/tags/v{VERSION}.tar.gz"
SHA256 = "b456e6aa05522eed9cbf9dec1e947ba1ba6578fd09386391e581339ddabaa641"
FILES = ("quickjs", "libregexp", "libunicode", "cutils", "dtoa")


def run(cmd) -> str:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write(" ".join(map(str, cmd))[:600] + "\n" + r.stdout[-3000:] + r.stderr[-6000:])
        raise SystemExit("failed")
    return r.stdout


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default=shutil.which("clang-18") or "clang")
    ap.add_argument("--ld", default=shutil.which("ld64.lld-18") or "ld64.lld")
    ap.add_argument("--nm", default=shutil.which("llvm-nm-18") or "llvm-nm")
    ap.add_argument("--arch", default="arm64", choices=("arm64", "x86_64"))
    a = ap.parse_args()
    suffix = "" if a.arch == "arm64" else f"-{a.arch}"
    build, out = HERE / f"build{suffix}", (OUT if a.arch == "arm64" else OUT / a.arch) / "JavaScriptCore.dylib"
    build.mkdir(exist_ok=True)
    src = HERE / "build" / f"quickjs-{VERSION}"
    if not src.is_dir():
        with urllib.request.urlopen(URL) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise SystemExit("QuickJS: checksum mismatch")
        (HERE / "build").mkdir(exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            tf.extractall(HERE / "build")
    headers = ROOT / "tools" / "macrun-libcxx" / f"build{suffix}" / "sysroot" / "include"
    if not headers.is_dir():
        raise SystemExit("run tools/macrun-libcxx/build.py first (it prepares the C headers)")
    res = run([a.cc, "-print-resource-dir"]).strip()
    common = [a.cc, "-target", f"{a.arch}-apple-macos11", "-Os", "-fPIC", "-nostdinc", "-fno-stack-protector", "-w", "-std=gnu11",
              "-U__APPLE__", "-D_GNU_SOURCE", "-D__STDC_NO_ATOMICS__=1", "-DQUICKJS_NG_BUILD", "-fvisibility=hidden", "-funsigned-char",
              f"-I{src}", f"-isystem{headers}", f"-isystem{res}/include"]
    jobs = [(src / f"{n}.c", build / f"{n}.o") for n in FILES] + [(HERE / "jsc.c", build / "jsc.o")]
    with concurrent.futures.ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda j: run([*common, "-c", j[0], "-o", j[1]]), jobs))
    run([a.ld, "-dylib", "-arch", a.arch, "-platform_version", "macos", "11.0", "11.0", "-undefined", "dynamic_lookup", "-dead_strip", "-x",
         "-install_name", "/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/JavaScriptCore", "-o", out, *[o for _s, o in jobs]])
    shutil.copy(src / "LICENSE", OUT / "LICENSE.quickjs")
    sys.path.insert(0, str(ROOT))
    from mactowin.macrun.libsystem import _FUNCS  # noqa: E402

    known = set(run([a.nm, "-gU", "-j", out.parent / "libc.dylib"]).split()) | {"___stdinp", "___stdoutp", "___stderrp"}
    missing = sorted(u for u in set(run([a.nm, "-u", "-j", out]).split()) if u not in known and u[1:].split("$")[0] not in _FUNCS)
    print(f"{out.name} ({a.arch}): {out.stat().st_size // 1024} KB" + (f"; not answered yet: {' '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()

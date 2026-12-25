#!/usr/bin/env python3
"""Build collections.dylib, the compiled half of maclayer's Foundation collections, for both processors (needs clang and ld64.lld).

    python3 tools/macrun-collections/build.py
"""

import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "maclayer" / "macrun"

for arch, folder in (("arm64", OUT), ("x86_64", OUT / "x86_64")):
    obj, out = HERE / f"collections-{arch}.o", folder / "collections.dylib"
    subprocess.run([shutil.which("clang-18") or "clang", "-target", f"{arch}-apple-macos11", "-O2", "-fPIC", "-ffreestanding", "-fno-builtin",
                    "-fno-stack-protector", "-fexceptions", "-funwind-tables", "-fvisibility=hidden", "-Wall", "-Wno-parentheses", "-c", str(HERE / "collections.c"), "-o", str(obj)], check=True)
    subprocess.run([shutil.which("ld64.lld-18") or "ld64.lld", "-dylib", "-arch", arch, "-platform_version", "macos", "11.0", "11.0", "-undefined",
                    "dynamic_lookup", "-dead_strip", "-x", "-install_name", "/usr/lib/maclayer/collections.dylib", "-o", str(out), str(obj)], check=True)
    obj.unlink()
    print(f"{out}: {out.stat().st_size // 1024} KB")

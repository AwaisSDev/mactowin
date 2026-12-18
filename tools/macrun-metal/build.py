"""Build mactowin_metal for Linux and Windows (x86-64) and package it into mactowin/macrun/metal/.

    python tools/macrun-metal/build.py [--metal2vulkan /path/to/checkout]

Cross-compiles the Windows DLL with MinGW (x86_64-pc-windows-gnu; needs gcc-mingw-w64-x86-64).
--metal2vulkan builds against a local checkout (at the pinned revision) instead of fetching it.
Writes <name>.xz and MANIFEST.json (each library's SHA-256) for macrun to unpack and check.
"""

import argparse
import hashlib
import json
import lzma
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "mactowin" / "macrun" / "metal-lib"
TARGETS = [
    ("x86_64-unknown-linux-gnu", "libmactowin_metal.so", "linux-x86_64"),
    ("x86_64-pc-windows-gnu", "mactowin_metal.dll", "windows-x86_64"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--metal2vulkan", type=Path, help="a local metal2vulkan checkout to build against")
    a = ap.parse_args()
    config = []
    if a.metal2vulkan:
        crates = a.metal2vulkan.resolve() / "crates"
        for c in ("metal2vulkan", "metal2vulkan-runtime", "metal2vulkan-air"):
            config += ["--config", f"patch.'https://github.com/steelbrain/metal2vulkan'.{c}.path='{crates / c}'"]
    env = dict(os.environ, CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER="x86_64-w64-mingw32-gcc")
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for target, name, platform in TARGETS:
        subprocess.run(["cargo", "build", "--release", "--target", target, *config], cwd=HERE, env=env, check=True)
        data = (HERE / "target" / target / "release" / name).read_bytes()
        (OUT / f"{platform}-{name}.xz").write_bytes(lzma.compress(data, preset=9 | lzma.PRESET_EXTREME))
        manifest[platform] = {"file": name, "sha256": hashlib.sha256(data).hexdigest()}
        print(f"{platform}: {len(data) // 1024} KB")
    (OUT / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n")


if __name__ == "__main__":
    sys.exit(main())

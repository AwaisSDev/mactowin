"""Build maclayer_metal for Linux and Windows (x86-64) and package it into maclayer/macrun/metal/.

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
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "maclayer" / "macrun" / "metal-lib"
TARGETS = [
    ("x86_64-unknown-linux-gnu", "libmaclayer_metal.so", "linux-x86_64"),
    ("x86_64-pc-windows-gnu", "maclayer_metal.dll", "windows-x86_64"),
]


def without_wrong_relocations(dll: bytes) -> bytes:
    """MinGW's linker (binutils 2.42) lists the 32-bit offsets of thread-local variables as addresses to be moved with the library, and
    Windows spoils them when it loads the library elsewhere. A 64-bit library has no 32-bit addresses: those entries become padding."""
    out = bytearray(dll)
    pe = struct.unpack_from("<I", out, 60)[0]
    sections, optional = struct.unpack_from("<H", out, pe + 6)[0], struct.unpack_from("<H", out, pe + 20)[0]
    assert struct.unpack_from("<H", out, pe + 24)[0] == 0x20B, "a 64-bit library is expected"
    rva, size = struct.unpack_from("<II", out, pe + 24 + 112 + 5 * 8)
    for i in range(sections):
        length, start, _raw, at = struct.unpack_from("<4I", out, pe + 24 + optional + 40 * i + 8)
        if start <= rva < start + length:
            at += rva - start
            break
    else:
        return dll
    end, removed = at + size, 0
    while at < end:
        block = struct.unpack_from("<I", out, at + 4)[0]
        for entry in range(at + 8, at + block, 2):
            if struct.unpack_from("<H", out, entry)[0] >> 12 == 3:           # IMAGE_REL_BASED_HIGHLOW
                struct.pack_into("<H", out, entry, 0)                        # IMAGE_REL_BASED_ABSOLUTE: nothing
                removed += 1
        at += block
    print(f"{removed} wrong relocations removed")
    return bytes(out)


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
        if name.endswith(".dll"):
            data = without_wrong_relocations(data)
        (OUT / f"{platform}-{name}.xz").write_bytes(lzma.compress(data, preset=9 | lzma.PRESET_EXTREME))
        manifest[platform] = {"file": name, "sha256": hashlib.sha256(data).hexdigest()}
        print(f"{platform}: {len(data) // 1024} KB")
    (OUT / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n")


if __name__ == "__main__":
    sys.exit(main())

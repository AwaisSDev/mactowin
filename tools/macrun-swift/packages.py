"""Build the frameworks of macOS that open-source projects have written anew: Combine (OpenCombine), and SwiftUI with
what it stands on (OpenSwiftUI, in Darling's version for compiled Mac programs).

    python tools/macrun-swift/packages.py --toolchain ~/swift-6.4.4-ubuntu24.04 --sources ~/src [--arch x86_64] [Combine ...]

The sources are not part of mactowin. --sources names a folder of checkouts, <owner>/<repository> in small letters; what is
missing there is fetched, at the commits below. Nothing in the checkouts is changed: patched copies go to build/packages.
Each project's licence goes next to the library made of it."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build as B  # noqa: E402

SOURCES = {                                               # repository: the commit that is built
    "darlinghq/opencombine": "1c6f02c7ed8140c0ba7a783aaddb6e0685a0037b",
    "darlinghq/darling-swift": "b0c0bf5",
}
WORK = B.REPO / "build" / "packages"
FRAMEWORK = "/System/Library/Frameworks/{0}.framework/Versions/A/{0}"


def checkout(folder: Path, name: str) -> Path:
    path = folder / name
    if not path.is_dir():
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", f"https://github.com/{name}", str(path)], check=True)
        subprocess.run(["git", "-C", str(path), "checkout", SOURCES[name]], check=True)
    return path


def copy_of(source: Path, name: str) -> Path:
    """A copy to work on."""
    out = WORK / name
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(source, out)
    return out


def swift_module(tools, module: str, sources, flags=(), install: str = "", link=(), objects=(), abi: str = "") -> Path:
    toolchain, res = tools
    obj = B.BUILD / f"{module}.o"
    files = B.BUILD / f"{module}.files"
    files.write_text("\n".join(f'"{s}"' for s in sources))
    B.run(B.swiftc(toolchain, res) + B.COMMON + [
        "-module-name", module, "-parse-as-library", "-enable-library-evolution", "-emit-module",
        "-emit-module-path", B.BUILD / "modules" / f"{module}.swiftmodule", "-O", "-wmo", "-c", f"@{files}", "-o", obj, *flags])
    out = B.OUT / f"{module}.dylib"
    B.run([B.LD, "-dylib", "-install_name", install or FRAMEWORK.format(module), "-o", out, obj, *objects, *B.link_flags(res),
           res / "macosx" / "libswiftCore.dylib", B.OUT / "libswiftObjectiveC.dylib", *link])
    print(f"built {out} ({out.stat().st_size // 1024} KB)")
    return out


def native(tools, source: Path, flags=(), name: str = "") -> Path:
    """C, C++ or Objective-C, with the headers made for mactowin's C++ library (tools/macrun-libcxx, which has to be built)."""
    cxx = HERE.parent / "macrun-libcxx"
    made = cxx / ("build" if B.ARCH == "arm64" else f"build-{B.ARCH}")
    clang = tools[0] / "usr/bin/clang"
    res = subprocess.run([str(clang), "-print-resource-dir"], capture_output=True, text=True).stdout.strip()
    plus = source.suffix in (".cpp", ".cc", ".mm")
    include = ["-nostdinc", *(["-nostdinc++", f"-isystem{made}/config", f"-isystem{next((cxx / 'build').glob('llvm-*'))}/libcxx/include",
                               "-std=c++20"] if plus else []),
               f"-isystem{made}/sysroot/include", f"-isystem{B.SDK}/usr/include", f"-isystem{res}/include", f"-F{B.SDK}/System/Library/Frameworks"]
    out = B.BUILD / "native" / ((name or source.stem) + ".o")
    out.parent.mkdir(exist_ok=True)
    B.run([clang, "-target", B.TARGET, "-O2", "-fvisibility=hidden", "-fblocks", *include, *flags, "-c", source, "-o", out])
    return out


def combine(tools, folder: Path) -> None:
    source, extra = checkout(folder, "darlinghq/opencombine"), checkout(folder, "darlinghq/darling-swift") / "overlays/Combine"
    copy = copy_of(source / "Sources" / "OpenCombine", "combine")
    for patch in sorted((extra / "patches").glob("*.patch")):
        subprocess.run(["patch", "-p1", "-s", "-d", str(copy), "-i", str(patch)], check=True)
    helpers = source / "Sources/COpenCombineHelpers/include"
    here = [p for p in sorted(copy.rglob("*.swift")) if not (extra / "Sources" / p.name).exists()]
    swift_module(tools, "Combine", here + sorted((extra / "Sources").glob("*.swift")),
                 ["-Xcc", f"-fmodule-map-file={helpers}/module.modulemap"], objects=[native(tools, extra / "helpers.c", [f"-I{helpers}"], "combine-helpers")])
    shutil.copy(source / "LICENSE", B.OUT / "LICENSE.opencombine.txt")


PACKAGES = {"Combine": combine}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--toolchain", required=True, type=Path)
    ap.add_argument("--sources", required=True, type=Path)
    ap.add_argument("--arch", default="arm64", choices=("arm64", "x86_64"))
    ap.add_argument("only", nargs="*")
    a = ap.parse_args()
    if a.arch != "arm64":
        B.for_arch(a.arch)
    B.write_sdk_libraries()
    tools = a.toolchain, B.BUILD / "resource-dir"
    for name, make in PACKAGES.items():
        if not a.only or name in a.only:
            make(tools, a.sources)


if __name__ == "__main__":
    main()

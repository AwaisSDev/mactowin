"""Build mactowin's Swift overlays for arm64 macOS, and compile Swift test programs.

macOS ships Swift "overlays" next to the Swift runtime (/usr/lib/swift/libswiftObjectiveC.dylib, the
Swift layer of Foundation, ...). The open-source Swift toolchain does not include them, so mactowin
builds its own from Swift source with a Linux Swift toolchain cross-compiling to arm64-apple-macos:

    python tools/macrun-swift/build.py --toolchain ~/swift-6.4.4-ubuntu24.04 \\
        --macos-pkg swift-6.4.4-RELEASE-osx.pkg

needs: the Linux Swift toolchain (swift.org), the macOS toolchain package (for the macOS standard
library modules), and ld64.lld (LLVM). Output: mactowin/macrun/swift/*.dylib, and the compiled
.swiftmodule files in build/swift-sdk (to compile Swift programs against mactowin's SDK:
`build.py --compile main.swift -o prog`).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SDK = HERE / "sdk"
OUT = REPO / "mactowin" / "macrun" / "swift"
BUILD = REPO / "build" / "swift-sdk"
ARCH = "arm64"                                           # (--arch x86_64: the overlays for Intel programs)
TARGET = "arm64-apple-macos13"
LD = os.environ.get("LD64", shutil.which("ld64.lld-18") or shutil.which("ld64.lld") or "ld64.lld")

COMMON = ["-I", str(SDK / "usr/include/Darwin"), "-I", str(SDK / "usr/include"), "-Xcc", "-DSWIFT_SDK_OVERLAY_DISPATCH_EPOCH=2"]

# (module, sources, install name, extra swiftc flags)
OVERLAYS = [
    ("Darwin", ["overlays/Darwin/Darwin.swift"], "/usr/lib/swift/libswiftDarwin.dylib",
     ["-I", str(SDK / "usr/include/Darwin")]),
    ("ObjectiveC", ["overlays/ObjectiveC/ObjectiveC.swift"], "/usr/lib/swift/libswiftObjectiveC.dylib",
     ["-I", str(SDK / "usr/include/objc")]),
    ("Dispatch", ["overlays/Dispatch/Block.swift", "overlays/Dispatch/Data.swift",
                  "overlays/Dispatch/Dispatch.swift", "overlays/Dispatch/IO.swift", "overlays/Dispatch/Private.swift",
                  "overlays/Dispatch/Queue.swift", "overlays/Dispatch/Schedulers+DispatchQueue.swift", "overlays/Dispatch/Source.swift", "overlays/Dispatch/Time.swift"],
     "/usr/lib/swift/libswiftDispatch.dylib",
     ["-I", str(SDK / "usr/include"), "-Xcc", "-DSWIFT_SDK_OVERLAY_DISPATCH_EPOCH=2"]),
    ("CoreFoundation", ["overlays/CoreFoundation/CoreFoundation.swift"], "/usr/lib/swift/libswiftCoreFoundation.dylib", COMMON),
    ("CoreGraphics", ["overlays/CoreGraphics/CGFloat.swift", "overlays/CoreGraphics/CoreGraphics.swift"],
     "/usr/lib/swift/libswiftCoreGraphics.dylib", ["-I", str(SDK / "usr/include/Darwin")]),
    ("Foundation", ["overlays/Foundation/Bridging.swift", "overlays/Foundation/Numbers.swift",
                    "overlays/Foundation/API.swift", "overlays/Foundation/Notification.swift",
                    "overlays/Foundation/URL.swift", "overlays/Foundation/Data.swift",
                    "overlays/Foundation/DataProtocol.swift",
                    "overlays/Foundation/NSStringEncodings.swift", "overlays/Foundation/NSStringAPI.swift",
                    "overlays/Foundation/NSPredicate.swift", "overlays/Foundation/Locale.swift",
                    "overlays/Foundation/CharacterSet.swift", "overlays/Foundation/NSRange.swift",
                    "overlays/Foundation/Date.swift", "overlays/Foundation/JSONEncoder.swift",
                    "overlays/Foundation/Collections.swift",
                    "overlays/Foundation/ErrorAPI.swift", "overlays/Foundation/Decimal.swift",
                    "overlays/Foundation/LocalizedString.swift",
                    "overlays/Foundation/DispatchDataProtocol.swift",
                    *[f"overlays/Foundation/{f}.swift" for f in (
                        "Boxing", "Errors", "UUID", "IndexSet", "IndexPath", "URLResourceValues", "URLRequest",
                        "URLComponents", "DateComponents", "Calendar", "TimeZone", "PersonNameComponents",
                        "AffineTransform", "PlistEncoder", "Observation", "Coding", "Scanner", "Files", "More")],
                    *[f"overlays/Foundation/Combine/{f}.swift" for f in (
                        "Codable", "CombineTypealiases", "Publishers+Locking", "Publishers+KeyValueObserving", "Publishers+NotificationCenter", "Publishers+Timer",
                        "Publishers+URLSession", "Schedulers+OperationQueue", "Schedulers+RunLoop")]],
     "/usr/lib/swift/libswiftFoundation.dylib", ["-I", str(SDK / "usr/include/Darwin"), "-I", str(SDK / "usr/include"),
                                                 "-Xcc", "-DSWIFT_SDK_OVERLAY_DISPATCH_EPOCH=2"]),
    *[(m, [f"overlays/{m}/{f}.swift"], f"/usr/lib/swift/libswift{m}.dylib", COMMON) for m, f in (
        ("os", "os"), ("CoreMedia", "Time"), ("AppKit", "AppKit"))],
    ("UniformTypeIdentifiers", ["overlays/UniformTypeIdentifiers/UTType.swift"],
     "/System/Library/Frameworks/UniformTypeIdentifiers.framework/Versions/A/UniformTypeIdentifiers", COMMON),
    # frameworks written in Swift alone
    ("Network", ["overlays/Network/Path.swift", "overlays/Network/Endpoint.swift"], "/System/Library/Frameworks/Network.framework/Versions/A/Network",
     ["-I", str(SDK / "usr/include/Darwin"), "-I", str(SDK / "usr/include"),
      "-Xcc", "-DSWIFT_SDK_OVERLAY_DISPATCH_EPOCH=2"]),
    ("CryptoKit", sorted(f"overlays/CryptoKit/{f.name}" for f in (HERE / "overlays/CryptoKit").glob("*.swift")),
     "/System/Library/Frameworks/CryptoKit.framework/Versions/A/CryptoKit",
     ["-I", str(SDK / "usr/include/Darwin"), "-I", str(SDK / "usr/include"), "-Xcc", "-DSWIFT_SDK_OVERLAY_DISPATCH_EPOCH=2",
      "-Xfrontend", "-disable-availability-checking", "-enable-experimental-feature", "Lifetimes"]),
    ("WebKit", ["overlays/WebKit/WebKit.swift"], "/usr/lib/swift/libswiftWebKit.dylib", COMMON),
]
SWIFT_ONLY = {"Network", "CryptoKit"}


# which Python modules of macrun answer which macOS library (for the generated .tbd stubs)
LIBRARIES = {
    "libSystem": ("/usr/lib/libSystem.B.dylib", {"posix", "signals", "forking", "ttys", "watchers", "posix_more", "system_functions", "processes",
                                                 "libsystem", "darwin", "threads", "net", "process",
                                                 "terminal", "events", "swift", "dispatch", "cryptokit", "swift_os:mactowin", "*:OS_os"}),
    "libobjc": ("/usr/lib/libobjc.A.dylib", {"objc", "objc_dynamic"}),
    "Foundation": ("/System/Library/Frameworks/Foundation.framework/Versions/C/Foundation",
                   {"foundation", "foundation_extras", "foundation_time", "foundation_plist", "foundation_collections", "foundation_geometry", "foundation_misc", "foundation_archive", "foundation_decimal", "foundation_net", "websockets", "foundation_units", "foundation_more", "foundation_strings", "foundation_predicate", "foundation_operation", "foundation_task", "foundation_invocation", "foundation_objects", "foundation_calendar", "foundation_values", "attributed:NS", "nib:NSCoder", "nib:NSKeyedUnarchiver", "*:NS"}),
    "AppKit": ("/System/Library/Frameworks/AppKit.framework/Versions/C/AppKit",
               {"appkit", "nib", "autolayout", "storyboard"}),
    "CoreGraphics": ("/System/Library/Frameworks/CoreGraphics.framework/Versions/A/CoreGraphics", {"*:CG"}),
    "CoreText": ("/System/Library/Frameworks/CoreText.framework/Versions/A/CoreText", {"*:CT", "coregraphics:kCT"}),
    "CoreFoundation": ("/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation",
                       {"*:CF", "corefoundation"}),
}


def _in(modules, module: str, name: str) -> bool:
    """module "m" takes everything from m; "m:Prefix" only names starting with Prefix; "*" is every module."""
    for spec in modules:
        mod, _, prefix = spec.partition(":")
        if mod in (module, "*") and name.lstrip("_").startswith(prefix):
            return True
    return False
LIBSYSTEM_DATA = ["___stack_chk_guard", "___stdinp", "___stdoutp", "___stderrp", "_optind", "_opterr", "_optopt",
                  "_optreset", "_optarg", "_environ", "___progname", "_mach_task_self_", "__dispatch_main_q",
                  "__dispatch_queue_attr_concurrent", "__dispatch_source_type_timer", "__dispatch_source_type_read", "dyld_stub_binder",
                  "__NSConcreteStackBlock", "__NSConcreteGlobalBlock", "__NSConcreteMallocBlock",
                  *[f"__dispatch_source_type_{k}" for k in ("write", "signal", "proc", "vnode", "data_add", "data_or",
                                                            "data_replace", "mach_recv", "mach_send", "memorypressure")],
                  *[f"__dispatch_data_destructor_{k}" for k in ("free", "munmap", "default")], "__dispatch_data_empty"]


def _tbd(path: Path, install: str, symbols, classes=()) -> None:
    def wrap(items):
        return ", ".join(sorted(set(items)))
    lines = ["--- !tapi-tbd", "tbd-version:     4", "targets:         [ arm64-macos, x86_64-macos ]", f"install-name:    '{install}'",
             "exports:", "  - targets:         [ arm64-macos, x86_64-macos ]", f"    symbols:         [ {wrap(symbols)} ]"]
    if classes:
        lines.append(f"    objc-classes:    [ {wrap(classes)} ]")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines + ["..."]) + "\n")


def write_sdk_libraries() -> None:
    """Link stubs (.tbd) listing exactly what mactowin's macOS layer implements."""
    sys.path.insert(0, str(REPO))
    import mactowin.macrun  # noqa: F401  (registers everything)
    from mactowin.macrun.libsystem import FUNC_MODULES
    from mactowin.macrun.loader import load_macho
    from mactowin.macrun.objc import _HOST_CLASSES, DATA_MODULES
    from mactowin.macrun.runtime import Machine

    for lib, (install, modules) in LIBRARIES.items():
        syms = ["_" + n for n, m in FUNC_MODULES.items() if _in(modules, m, n) and not n.startswith("$")]
        syms += [d for d, m in DATA_MODULES.items() if _in(modules, m, d)]
        classes = [c for c, spec in _HOST_CLASSES.items() if _in(modules, spec.get("module"), c) and not spec.get("missing")]
        if lib == "libSystem":
            for dylib in (Machine.LIBRARIES / "libc.dylib", Machine.LIBRARIES / "libunwind.dylib"):
                syms += [n for n in load_macho(str(dylib)).symbols if n.startswith("_")] + ["___bzero"]
            syms += LIBSYSTEM_DATA
        if lib == "Foundation":
            # string constants the SDK header declares (provided at run time by the constant fallback)
            header = (SDK / "System/Library/Frameworks/Foundation.framework/Headers/Foundation.h").read_text()
            syms += ["_" + m for m in re.findall(r"^FOUNDATION_EXPORT [^(;]*\bconst (\w+)", header, re.M)]
        if lib == "libobjc":
            syms += ["__objc_empty_cache", "__objc_empty_vtable", "__objc_realizeClassFromSwift"]
            classes += ["NSObject", "Protocol"]
        if lib in ("libSystem", "libobjc"):
            _tbd(BUILD / "lib" / f"{lib}.tbd", install, syms, classes)
        else:
            _tbd(BUILD / "Frameworks" / f"{lib}.framework" / f"{lib}.tbd", install, syms, classes)


def run(cmd):
    print("+", " ".join(str(c) for c in cmd)[:300], flush=True)
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True)
    out = "\n".join(line for line in (r.stdout + r.stderr).splitlines() if "SDKSettings" not in line)
    if r.returncode:
        sys.exit(out + f"\nfailed: exit {r.returncode}")
    if "error" in out:
        print(out)


def resource_dir(toolchain: Path, pkg: Path) -> Path:
    """usr/lib/swift of the macOS toolchain (standard library modules), with the Linux clang headers."""
    res = BUILD / "resource-dir"
    if not (res / "macosx" / "Swift.swiftmodule").is_dir():
        sys.path.insert(0, str(HERE))
        import extract

        extract.extract_tree(str(pkg), "usr/lib/swift/", str(res))
    clang = res / "clang"
    if clang.is_symlink() or clang.exists():
        clang.unlink()
    clang.symlink_to((toolchain / "usr" / "lib" / "clang").resolve() / os.listdir(toolchain / "usr" / "lib" / "clang")[0])
    return res


def swiftc(toolchain: Path, res: Path):
    return [toolchain / "usr" / "bin" / "swiftc", "-swift-version", "5", "-target", TARGET, "-resource-dir", res,
            "-sdk", SDK, "-I", BUILD / "modules", "-I", SDK / "usr/include/swift-shims",
            "-F", SDK / "System/Library/Frameworks", "-L", res / "macosx", "-L", OUT]


def link_flags(res: Path):
    return ["-arch", ARCH, "-platform_version", "macos", "13.0", "13.0", "-L", res / "macosx", "-L", OUT,
            "-L", BUILD / "lib", "-F", BUILD / "Frameworks", "-lSystem", "-lobjc"]



def build_overlays(toolchain: Path, res: Path, only=()) -> None:
    (BUILD / "modules").mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for module, sources, install, flags in OVERLAYS:
        if only and module not in only:
            continue
        obj = BUILD / f"{module}.o"
        run(swiftc(toolchain, res) + flags + [
            "-module-name", module, "-parse-as-library", "-enable-library-evolution",
            *([] if module in SWIFT_ONLY else ["-module-link-name", "swift" + module, "-import-underlying-module"]),
            "-emit-module", "-emit-module-path", BUILD / "modules" / f"{module}.swiftmodule",
            "-Xfrontend", "-disable-objc-attr-requires-foundation-module", "-O", "-wmo", "-c",
            *[HERE / s for s in sources], "-o", obj])
        dylib = OUT / (Path(install).name + ("" if install.endswith(".dylib") else ".dylib"))
        deps = [OUT / "libswiftObjectiveC.dylib"] if module not in ("ObjectiveC", "Darwin") else []
        deps += [OUT / "Network.dylib"] if module == "WebKit" else []
        deps += [OUT / "Combine.dylib"] if module in ("Dispatch", "Foundation") else []             # (see packages.py: built before)
        deps += ["-U", "_OBJC_CLASS_$_UTType"] if module == "UniformTypeIdentifiers" else []       # (the host's)
        if module == "Foundation":
            deps += ["-framework", "Foundation"]      # the Objective-C classes it bridges to
        if module == "CoreGraphics":
            deps += ["-framework", "CoreGraphics"]
        if module in ("CoreFoundation", "AppKit"):
            deps += ["-framework", module]
        run([LD, "-dylib", "-install_name", install, "-o", dylib, obj, *link_flags(res),
             res / "macosx" / "libswiftCore.dylib", *deps])
        print(f"built {dylib} ({dylib.stat().st_size // 1024} KB)")


def compile_program(toolchain: Path, res: Path, sources, output: Path, extra_libs=()) -> None:
    obj = output.with_suffix(".o")
    run(swiftc(toolchain, res) + ["-module-name", output.stem.replace("-", "_"), "-O", "-wmo", "-c",
                                  *sources, "-o", obj])
    run([LD, "-o", output, obj, *link_flags(res), "-rpath", "/usr/lib/swift", *extra_libs])
    obj.unlink()


def for_arch(arch: str) -> None:
    global ARCH, TARGET, OUT, BUILD
    shared = BUILD / "resource-dir"
    ARCH, TARGET = arch, f"{arch}-apple-macos13"
    OUT, BUILD = REPO / "mactowin" / "macrun" / arch / "swift", REPO / "build" / f"swift-sdk-{arch}"
    BUILD.mkdir(parents=True, exist_ok=True)
    if shared.is_dir() and not (BUILD / "resource-dir").exists():       # (the modules are for both processors)
        (BUILD / "resource-dir").symlink_to(shared)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--toolchain", required=True, type=Path, help="Linux Swift toolchain (has usr/bin/swiftc)")
    ap.add_argument("--macos-pkg", type=Path, help="swift.org macOS toolchain .pkg (for the stdlib modules)")
    ap.add_argument("--compile", nargs="*", type=Path, help="compile these Swift files into a program")
    ap.add_argument("-o", type=Path, help="program to write (with --compile)")
    ap.add_argument("--lib", action="append", default=[], help="extra .tbd/.dylib to link (with --compile)")
    ap.add_argument("--only", nargs="*", default=[], help="build only these overlays")
    ap.add_argument("--arch", default="arm64", choices=("arm64", "x86_64"))
    a = ap.parse_args()
    if a.arch != "arm64":
        for_arch(a.arch)
    res = BUILD / "resource-dir"
    if a.macos_pkg:
        res = resource_dir(a.toolchain, a.macos_pkg)
    if not (res / "macosx").is_dir():
        sys.exit("needs --macos-pkg once (to extract the macOS standard library modules)")
    write_sdk_libraries()
    if a.compile:
        compile_program(a.toolchain, res, a.compile, a.o, a.lib)
    else:
        build_overlays(a.toolchain, res, a.only)


if __name__ == "__main__":
    main()

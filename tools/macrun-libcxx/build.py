#!/usr/bin/env python3
"""Build libc++.1.dylib and libunwind.dylib for emulated macOS programs.

LLVM's libc++, libc++abi and libunwind (Apache-2.0 WITH LLVM-exception) compiled for arm64 macOS:
- libc++.1.dylib (libc++ and libc++abi) stands in for /usr/lib/libc++.1.dylib and libc++abi.dylib,
  with Apple's arm64 ABI choices (alternate string layout, NonUniqueARMRTTIBit type_info),
- libunwind.dylib gives every program real exception unwinding (C++ exceptions, Rust panics); it
  finds unwind tables through _dyld_find_unwind_sections, which mactowin implements.

The C headers are musl's from tools/macrun-libc (Darwin errno values, 64-bit long double), with the
types that cross the C++ ABI given their Darwin sizes (mbstate_t is part of std::streampos;
pthread types are members of std::mutex and friends).

    python tools/macrun-libcxx/build.py [--llvm llvm-toolchain-18_18.1.8.orig.tar.xz]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
OUT_DIR = ROOT / "mactowin" / "macrun"
LLVM_VERSION = "18.1.8"
LLVM_URL = f"https://deb.debian.org/debian/pool/main/l/llvm-toolchain-18/llvm-toolchain-18_{LLVM_VERSION}.orig.tar.xz"
LLVM_SHA256 = "260836e9aefe43fa0f3065c5cc5d502a52e1c4cf03396c1982ddc886f912cbc7"

CXX_SOURCES = """algorithm any bind call_once charconv chrono error_category exception filesystem/filesystem_clock
filesystem/filesystem_error filesystem/path functional hash legacy_pointer_safety memory memory_resource
new_handler new_helpers optional print random_shuffle ryu/d2fixed ryu/d2s ryu/f2s stdexcept string
system_error typeinfo valarray variant vector verbose_abort atomic barrier condition_variable_destructor
condition_variable future mutex_destructor mutex shared_mutex thread random fstream ios ios.instantiations
iostream locale ostream regex strstream""".split()
ABI_SOURCES = """cxa_aux_runtime cxa_default_handlers cxa_demangle cxa_exception_storage cxa_guard cxa_handlers
cxa_vector cxa_virtual stdlib_exception stdlib_stdexcept stdlib_typeinfo abort_message fallback_malloc
private_typeinfo stdlib_new_delete cxa_exception cxa_personality cxa_thread_atexit""".split()
UNWIND_SOURCES = ["libunwind.cpp", "UnwindLevel1.c", "UnwindLevel1-gcc-ext.c", "UnwindRegistersRestore.S",
                  "UnwindRegistersSave.S"]

CONFIG_SITE = """\
#ifndef _LIBCPP___CONFIG_SITE
#define _LIBCPP___CONFIG_SITE
#define _LIBCPP_ABI_VERSION 1
#define _LIBCPP_ABI_NAMESPACE __1
#define _LIBCPP_HAS_MUSL_LIBC
#define _LIBCPP_HAS_THREAD_API_PTHREAD
#define _LIBCPP_HAS_NO_VENDOR_AVAILABILITY_ANNOTATIONS
#define _LIBCPP_HAS_NO_TIME_ZONE_DATABASE
#define _LIBCPP_HAS_NO_STD_MODULES
#define _LIBCPP_PSTL_CPU_BACKEND_SERIAL
#define _LIBCPP_HARDENING_MODE_DEFAULT _LIBCPP_HARDENING_MODE_NONE
/* Apple's ABIs (what programs built with Apple's SDK expect): arm64's differs from Intel's */
#ifdef __x86_64__
#define _LIBCPP_TYPEINFO_COMPARISON_IMPLEMENTATION 1
#else
#define _LIBCPP_ABI_ALTERNATE_STRING_LAYOUT
#define _LIBCPP_TYPEINFO_COMPARISON_IMPLEMENTATION 3
#endif
#define _LIBCPP_USING_ARC4_RANDOM
#endif
"""

# Darwin layouts for C types that appear inside C++ library types
DARWIN_TYPES = {
    "mbstate_t": "typedef union { char __mbstate8[128]; long long _mbstateL; } mbstate_t;",
    "pthread_mutex_t": "typedef struct { long __sig; char __opaque[56]; } pthread_mutex_t;",
    "pthread_cond_t": "typedef struct { long __sig; char __opaque[40]; } pthread_cond_t;",
    "pthread_rwlock_t": "typedef struct { long __sig; char __opaque[192]; } pthread_rwlock_t;",
    "pthread_mutexattr_t": "typedef struct { long __sig; char __opaque[8]; } pthread_mutexattr_t;",
    "pthread_condattr_t": "typedef struct { long __sig; char __opaque[8]; } pthread_condattr_t;",
    "pthread_attr_t": "typedef struct { long __sig; char __opaque[56]; } pthread_attr_t;",
    "pthread_once_t": "typedef struct { long __sig; char __opaque[8]; } pthread_once_t;",
    "pthread_key_t": "typedef unsigned long pthread_key_t;",
}
DARWIN_INITIALIZERS = {
    "PTHREAD_MUTEX_INITIALIZER": "{0x32AAABA7, {0}}",
    "PTHREAD_COND_INITIALIZER": "{0x3CB0B1BB, {0}}",
    "PTHREAD_RWLOCK_INITIALIZER": "{0x2DA8B3B4, {0}}",
    "PTHREAD_ONCE_INIT": "{0x30B1BCBA, {0}}",
}


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.stderr.write(" ".join(map(str, cmd))[:600] + "\n" + r.stdout[-4000:] + r.stderr[-6000:])
        raise SystemExit(f"failed: {Path(str(cmd[-3] if len(cmd) > 3 else cmd[0])).name}")
    return r.stdout


def fetch_llvm(build: Path, tarball: str) -> Path:
    src = build / f"llvm-toolchain-18_{LLVM_VERSION}"
    if (src / "libcxx").is_dir():
        return src
    tgz = Path(tarball) if tarball else build / Path(LLVM_URL).name
    if not tgz.exists():
        print(f"downloading {LLVM_URL}")
        with urllib.request.urlopen(LLVM_URL) as r, open(tgz, "wb") as fh:
            shutil.copyfileobj(r, fh)
    h = hashlib.sha256()
    with open(tgz, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != LLVM_SHA256:
        raise SystemExit("LLVM tarball checksum mismatch")
    with tarfile.open(tgz) as tf:
        members = [m for m in tf.getmembers() if re.search(r"/(libcxx|libcxxabi|libunwind)/|/LICENSE\.TXT$", m.name)]
        tf.extractall(build, members=members)
    return src


def musl_sysroot(build: Path, arch: str) -> Path:
    """musl's headers as installed, with Darwin errno/long double (macrun-libc) and Darwin C++-ABI types."""
    spec = importlib.util.spec_from_file_location("libcbuild", ROOT / "tools" / "macrun-libc" / "build.py")
    libc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(libc)
    machine = "aarch64" if arch == "arm64" else arch
    libc_build = ROOT / "tools" / "macrun-libc" / ("build" if arch == "arm64" else f"build-{arch}")
    libc_build.mkdir(parents=True, exist_ok=True)
    musl = libc.fetch_musl(libc_build)
    gen = libc_build / "gen"
    if not (gen / "include" / "bits" / "alltypes.h").exists():
        libc.patch_musl(musl, gen, machine)
    root = build / "sysroot"
    if root.exists():
        shutil.rmtree(root)
    inc = root / "include"
    shutil.copytree(musl / "include", inc)
    (inc / "bits").mkdir(exist_ok=True)
    for d in (musl / "arch" / "generic" / "bits", musl / "arch" / machine / "bits", gen / "include" / "bits"):
        for f in d.glob("*.h"):
            shutil.copy(f, inc / "bits" / f.name)
    at = (inc / "bits" / "alltypes.h").read_text()
    for name, decl in DARWIN_TYPES.items():
        # each musl typedef is one line: replace it whole
        at, n = re.subn(r"(?m)^typedef .*\b" + re.escape(name) + r";$", lambda _m, d=decl: d, at)
        if n == 0:
            raise SystemExit(f"could not patch {name}")
    (inc / "bits" / "alltypes.h").write_text(at)
    pt = (inc / "pthread.h").read_text()
    for macro, value in DARWIN_INITIALIZERS.items():
        pt = re.sub(r"#define " + macro + r" .*", f"#define {macro} {value}", pt)
    (inc / "pthread.h").write_text(pt)
    # stdio streams and errno under their Darwin names
    st = (inc / "stdio.h").read_text()
    st = re.sub(r"extern FILE \*const stdin;\nextern FILE \*const stdout;\nextern FILE \*const stderr;",
                "extern FILE *__stdinp;\nextern FILE *__stdoutp;\nextern FILE *__stderrp;", st)
    st = st.replace("#define stdin  (stdin)", "#define stdin __stdinp").replace(
        "#define stdout (stdout)", "#define stdout __stdoutp").replace("#define stderr (stderr)", "#define stderr __stderrp")
    (inc / "stdio.h").write_text(st)
    sl = (inc / "stdlib.h").read_text()
    head, _sep, tail = sl.rpartition("#endif")
    (inc / "stdlib.h").write_text(head + """#ifdef __cplusplus
extern "C" {
#endif
/* Darwin's libc has these; mactowin's libSystem implements them */
unsigned int arc4random(void);
void arc4random_buf(void *, size_t);
unsigned int arc4random_uniform(unsigned int);
#ifdef __cplusplus
}
#endif
#endif""" + tail)
    er = (inc / "errno.h").read_text()
    er = er.replace("int *__errno_location(void);\n#define errno (*__errno_location())",
                    "int *__error(void);\n#define errno (*__error())")
    (inc / "errno.h").write_text(er)
    return inc


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default=shutil.which("clang-18") or "clang")
    ap.add_argument("--cxx", default=shutil.which("clang++-18") or "clang++")
    ap.add_argument("--ld", default=shutil.which("ld64.lld-18") or "ld64.lld")
    ap.add_argument("--nm", default=shutil.which("llvm-nm-18") or "llvm-nm")
    ap.add_argument("--llvm", default="", help="LLVM source tarball (downloaded if omitted)")
    ap.add_argument("--arch", default="arm64", choices=("arm64", "x86_64"))
    ap.add_argument("--build", default="")
    a = ap.parse_args()
    out_dir = OUT_DIR if a.arch == "arm64" else OUT_DIR / a.arch

    build = Path(a.build or HERE / ("build" if a.arch == "arm64" else f"build-{a.arch}"))
    build.mkdir(parents=True, exist_ok=True)
    src = fetch_llvm(build if a.arch == "arm64" else HERE / "build", a.llvm)        # (one copy of the sources)
    sysinc = musl_sysroot(build, a.arch)
    site = build / "config"
    site.mkdir(exist_ok=True)
    (site / "__config_site").write_text(CONFIG_SITE)
    (site / "__assertion_handler").write_text(
        (src / "libcxx" / "vendor" / "llvm" / "default_assertion_handler.in").read_text())
    res = run([a.cc, "-print-resource-dir"]).strip()
    stubs = build / "apple-stubs"   # the one SDK macro libunwind's Apple configuration asks for
    stubs.mkdir(exist_ok=True)
    (stubs / "AvailabilityMacros.h").write_text("#define AVAILABLE_MAC_OS_X_VERSION_10_6_AND_LATER\n")
    (stubs / "mach-o").mkdir(exist_ok=True)
    (stubs / "mach-o" / "dyld.h").write_text(
        "#include <stdint.h>\nstruct mach_header;\n#ifdef __cplusplus\nextern \"C\" {\n#endif\n"
        "void _dyld_register_func_for_remove_image(void (*)(const struct mach_header *, intptr_t));\n"
        "#ifdef __cplusplus\n}\n#endif\n")

    common = ["-target", f"{a.arch}-apple-macos11", "-O2", "-fPIC", "-nostdinc", "-fno-stack-protector", "-w", "-D_GNU_SOURCE",
              "-ffunction-sections"]
    cxx_inc = ["-nostdinc++", f"-isystem{site}", f"-isystem{src / 'libcxx' / 'include'}", f"-isystem{sysinc}",
               f"-isystem{res}/include"]
    jobs = []
    objs = build / "obj"
    objs.mkdir(exist_ok=True)
    for name in CXX_SOURCES:
        f = src / "libcxx" / "src" / f"{name}.cpp"
        jobs.append(([a.cxx, *common, "-std=c++23", "-U__APPLE__", "-U__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__", *cxx_inc, f"-I{src / 'libcxx' / 'src'}",
                      f"-I{src / 'libcxxabi' / 'include'}", "-D_LIBCPP_BUILDING_LIBRARY", "-DLIBCXX_BUILDING_LIBCXXABI",
                      "-D_LIBCPP_REMOVE_TRANSITIVE_INCLUDES", "-c", str(f), "-o",
                      str(objs / f"cxx_{name.replace('/', '_')}.o")], "cxx"))
    for name in ABI_SOURCES:
        f = src / "libcxxabi" / "src" / f"{name}.cpp"
        jobs.append(([a.cxx, *common, "-std=c++23", "-U__APPLE__", "-U__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__", *cxx_inc, f"-I{src / 'libcxxabi' / 'include'}",
                      f"-I{src / 'libcxx' / 'src'}", "-D_LIBCXXABI_BUILDING_LIBRARY", "-D_LIBCPP_BUILDING_LIBRARY",
                      "-DLIBCXXABI_USE_LLVM_UNWINDER", "-c", str(f), "-o", str(objs / f"abi_{name}.o")], "cxx"))
    for name in UNWIND_SOURCES:
        f = src / "libunwind" / "src" / name
        lang = ["-std=c99"] if name.endswith(".c") else (["-std=c++17", "-fno-exceptions", "-fno-rtti", *cxx_inc[:1],
                                                          *cxx_inc[2:]] if name.endswith(".cpp") else [])
        cc = a.cxx if name.endswith(".cpp") else a.cc
        inc = [f"-I{src / 'libunwind' / 'include'}", f"-isystem{stubs}", f"-isystem{sysinc}", f"-isystem{res}/include"]
        if name.endswith(".cpp"):
            inc = ["-nostdinc++", f"-isystem{site}", f"-isystem{src / 'libcxx' / 'include'}"] + inc
        jobs.append(([cc, *common, *lang, *inc, "-D_LIBUNWIND_IS_NATIVE_ONLY", "-funwind-tables", "-c", str(f), "-o",
                      str(objs / f"unw_{Path(name).stem}.o")], "unwind"))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as ex:
        list(ex.map(lambda j: run(j[0]), jobs))
    cxx_objs = [j[0][-1] for j in jobs if j[1] == "cxx"]
    unw_objs = [j[0][-1] for j in jobs if j[1] == "unwind"]
    print(f"compiled {len(cxx_objs)} libc++/libc++abi and {len(unw_objs)} libunwind files")

    base = [a.ld, "-dylib", "-arch", a.arch, "-platform_version", "macos", "11.0", "11.0", "-undefined",
            "dynamic_lookup", "-dead_strip"]
    run(base + ["-install_name", "/usr/lib/system/libunwind.dylib", "-o", str(out_dir / "libunwind.dylib"), *unw_objs])
    run(base + ["-install_name", "/usr/lib/libc++.1.dylib", "-o", str(out_dir / "libc++.1.dylib"), *cxx_objs])

    sys.path.insert(0, str(ROOT))
    from mactowin.macrun.libsystem import _FUNCS  # noqa: E402

    libc_exports = set(run([a.nm, "-gU", "-j", str(out_dir / "libc.dylib")]).split())
    unw_exports = set(run([a.nm, "-gU", "-j", str(out_dir / "libunwind.dylib")]).split())
    data = {"___stack_chk_guard", "__DefaultRuneLocale", "___stdinp", "___stdoutp", "___stderrp", "__NSConcreteStackBlock"}
    for lib in ("libunwind.dylib", "libc++.1.dylib"):
        path = out_dir / lib
        undefined = set(run([a.nm, "-u", "-j", str(path)]).split())
        missing = sorted(u for u in undefined if u not in libc_exports and u not in unw_exports and u not in data
                         and u[1:].split("$")[0] not in _FUNCS)
        print(f"{lib}: {path.stat().st_size // 1024} KB, {len(undefined)} imports" +
              (f"; not answered yet: {' '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()

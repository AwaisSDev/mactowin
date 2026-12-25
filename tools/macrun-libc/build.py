#!/usr/bin/env python3
"""Build mactowin/macrun/libc.dylib: musl's portable C library code as an arm64 (or Intel) macOS library.

mactowin runs arm64 macOS programs under emulation and answers their calls into libSystem.
Calls that need the operating system (files, memory, threads, time) are answered in Python;
everything else (strings, wide characters, number parsing and formatting, regex, sorting,
search trees, time conversion, iconv, libm...) comes from this library, which is musl compiled
with Apple's arm64 ABI and runs inside the emulator like the program itself.

Requirements: clang and ld64.lld (LLVM 15 or newer), Python 3.9+.

    python tools/macrun-libc/build.py [--cc clang-18] [--ld ld64.lld-18] [--musl musl.tar.gz] [--arch x86_64]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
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
OUT = ROOT / "mactowin" / "macrun" / "libc.dylib"

MUSL_VERSION = "1.2.6"
MUSL_URL = f"https://deb.debian.org/debian/pool/main/m/musl/musl_{MUSL_VERSION}.orig.tar.gz"
MUSL_SHA256 = "d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a"

# --------------------------------------------------------------------------- what to build

WHOLE_DIRS = ["string", "multibyte", "ctype", "math", "complex", "search", "stdlib", "prng"]
EXCLUDE = {"string/strsignal.c"}           # Linux signal numbers
PICK = {
    "regex": ["regcomp", "regexec", "regerror", "tre-mem", "fnmatch"],
    "stdio": ["snprintf", "sprintf", "vsnprintf", "vsprintf", "asprintf", "vasprintf", "sscanf", "vsscanf",
              "swprintf", "vswprintf", "vfprintf", "vfscanf", "vfwprintf",
              "__toread", "__towrite", "__uflow", "fwrite", "__lockfile", "fputwc", "fwide", "__overflow"],
    "time": ["strptime", "strftime", "timegm", "mktime", "gmtime", "gmtime_r", "localtime", "localtime_r",
             "asctime", "asctime_r", "ctime", "ctime_r", "difftime", "__tz", "__secs_to_tm", "__tm_to_secs",
             "__year_to_secs", "__month_to_secs", "wcsftime", "__utc"],
    "misc": ["ffs", "ffsl", "ffsll", "getsubopt", "a64l"],
    "locale": ["c_locale", "__lctrans", "__mo_lookup", "iconv", "iconv_close", "strcoll", "strxfrm", "wcscoll",
               "wcsxfrm", "langinfo", "strfmon", "duplocale", "freelocale", "newlocale", "uselocale",
               "localeconv", "locale_map", "setlocale", "strtod_l"],
    "errno": ["strerror"],
    "internal": ["libc", "floatscan", "intscan", "shgetc", "syscall_ret", "defsysinfo"],
    "thread": ["__lock", "__wait"],
}
# Renamed so that compat.c can offer Darwin-compatible versions under the public names.
RENAMES = {"regcomp": "__musl_regcomp", "regexec": "__musl_regexec", "regfree": "__musl_regfree",
           "regerror": "__musl_regerror", "fnmatch": "__musl_fnmatch", "wctrans": "__musl_wctrans",
           "towctrans": "__musl_towctrans",
           # Darwin numbers FP_* classes differently; compat.c defines the Darwin versions
           "__fpclassify": "__musl_fpclassify", "__fpclassifyf": "__musl_fpclassifyf",
           "__fpclassifyl": "__musl_fpclassifyl", "__signbit": "__musl_signbit", "__signbitf": "__musl_signbitf",
           "__signbitl": "__musl_signbitl"}
# Defined here but answered by the Python layer (operating-system state or Darwin layouts).
NOT_EXPORTED = {
    "vfprintf", "vfscanf", "vfwprintf", "vfwscanf", "fwrite", "fputwc", "fwide", "fgetwc", "ungetwc", "getc",
    "getc_unlocked", "_IO_getc", "__overflow", "__uflow", "__toread", "__towrite", "__lockfile", "__unlockfile",
    "strerror", "strerror_r", "strerror_l", "__xpg_strerror_r", "__errno_location", "___errno_location",
    "__progname", "__progname_full", "program_invocation_name", "program_invocation_short_name", "__libc",
    "__hwcap", "__environ", "environ", "___environ", "_environ", "__sysinfo", "setlocale", "localeconv",
    "newlocale", "duplocale", "freelocale", "uselocale", "nl_langinfo", "nl_langinfo_l", "catopen", "catclose",
    "catgets", "textdomain", "bindtextdomain", "bind_textdomain_codeset", "gettext", "dgettext", "dcgettext",
    "ngettext", "dngettext", "dcngettext", "__musl_getenv", "secure_getenv", "__stack_chk_guard",
    "__stack_chk_fail", "abort", "exit", "_Exit", "atexit", "at_quick_exit", "quick_exit", "system",
}


# --------------------------------------------------------------------------- helpers

def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode:
        sys.stderr.write(" ".join(map(str, cmd)) + "\n" + r.stdout + r.stderr)
        raise SystemExit(f"command failed: {cmd[0]}")
    return r.stdout


def fetch_musl(dest: Path, tarball: str = "") -> Path:
    src = dest / f"musl-{MUSL_VERSION}"
    if src.is_dir():
        return src
    tgz = Path(tarball) if tarball else dest / f"musl-{MUSL_VERSION}.tar.gz"
    if not tgz.exists():
        print(f"downloading {MUSL_URL}")
        with urllib.request.urlopen(MUSL_URL) as r:
            tgz.write_bytes(r.read())
    digest = hashlib.sha256(tgz.read_bytes()).hexdigest()
    if digest != MUSL_SHA256:
        raise SystemExit(f"musl tarball checksum mismatch: {digest}")
    with tarfile.open(tgz) as tf:
        tf.extractall(dest)
    return src


DARWIN_ERRNO = """\
#define EPERM 1
#define ENOENT 2
#define ESRCH 3
#define EINTR 4
#define EIO 5
#define ENXIO 6
#define E2BIG 7
#define ENOEXEC 8
#define EBADF 9
#define ECHILD 10
#define EDEADLK 11
#define ENOMEM 12
#define EACCES 13
#define EFAULT 14
#define ENOTBLK 15
#define EBUSY 16
#define EEXIST 17
#define EXDEV 18
#define ENODEV 19
#define ENOTDIR 20
#define EISDIR 21
#define EINVAL 22
#define ENFILE 23
#define EMFILE 24
#define ENOTTY 25
#define ETXTBSY 26
#define EFBIG 27
#define ENOSPC 28
#define ESPIPE 29
#define EROFS 30
#define EMLINK 31
#define EPIPE 32
#define EDOM 33
#define ERANGE 34
#define EAGAIN 35
#define EWOULDBLOCK EAGAIN
#define EINPROGRESS 36
#define EALREADY 37
#define ENOTSOCK 38
#define EDESTADDRREQ 39
#define EMSGSIZE 40
#define EPROTOTYPE 41
#define ENOPROTOOPT 42
#define EPROTONOSUPPORT 43
#define ESOCKTNOSUPPORT 44
#define ENOTSUP 45
#define EPFNOSUPPORT 46
#define EAFNOSUPPORT 47
#define EADDRINUSE 48
#define EADDRNOTAVAIL 49
#define ENETDOWN 50
#define ENETUNREACH 51
#define ENETRESET 52
#define ECONNABORTED 53
#define ECONNRESET 54
#define ENOBUFS 55
#define EISCONN 56
#define ENOTCONN 57
#define ESHUTDOWN 58
#define ETOOMANYREFS 59
#define ETIMEDOUT 60
#define ECONNREFUSED 61
#define ELOOP 62
#define ENAMETOOLONG 63
#define EHOSTDOWN 64
#define EHOSTUNREACH 65
#define ENOTEMPTY 66
#define EUSERS 68
#define EDQUOT 69
#define ESTALE 70
#define EREMOTE 71
#define ENOLCK 77
#define ENOSYS 78
#define EOVERFLOW 84
#define ECANCELED 89
#define EIDRM 90
#define ENOMSG 91
#define EILSEQ 92
#define EBADMSG 94
#define EMULTIHOP 95
#define ENODATA 96
#define ENOLINK 97
#define ENOSR 98
#define ENOSTR 99
#define EPROTO 100
#define ETIME 101
#define EOPNOTSUPP 102
#define ENOTRECOVERABLE 104
#define EOWNERDEAD 105
/* Linux-only codes musl mentions: numbers macOS does not use */
#define ECHRNG 200
#define EL2NSYNC 201
#define EL3HLT 202
#define EL3RST 203
#define ELNRNG 204
#define EUNATCH 205
#define ENOCSI 206
#define EL2HLT 207
#define EBADE 208
#define EBADR 209
#define EXFULL 210
#define ENOANO 211
#define EBADRQC 212
#define EBADSLT 213
#define EDEADLOCK EDEADLK
#define EBFONT 214
#define ENONET 215
#define ENOPKG 216
#define EADV 217
#define ESRMNT 218
#define ECOMM 219
#define EDOTDOT 220
#define ENOTUNIQ 221
#define EBADFD 222
#define EREMCHG 223
#define ELIBACC 224
#define ELIBBAD 225
#define ELIBSCN 226
#define ELIBMAX 227
#define ELIBEXEC 228
#define ERESTART 229
#define ESTRPIPE 230
#define EUCLEAN 231
#define ENOTNAM 232
#define ENAVAIL 233
#define EISNAM 234
#define EREMOTEIO 235
#define ENOMEDIUM 236
#define EMEDIUMTYPE 237
#define ENOKEY 238
#define EKEYEXPIRED 239
#define EKEYREVOKED 240
#define EKEYREJECTED 241
#define ERFKILL 242
#define EHWPOISON 243
"""

PTHREAD_ARCH = """\
/* mactowin: musl's thread pointer is a fixed descriptor (see compat.c), not TPIDR_EL0 */
extern hidden uintptr_t __mactowin_tp;
static inline uintptr_t __get_tp() { return __mactowin_tp; }

#define TLS_ABOVE_TP
#define GAP_ABOVE_TP 16

#define MC_PC pc
"""

SYSCALL_ARCH = """\
/* mactowin: system calls go to the Python layer (Linux numbering), never to an SVC instruction */
#define __SYSCALL_LL_E(x) (x)
#define __SYSCALL_LL_O(x) (x)

long __mactowin_syscall(long, long, long, long, long, long, long);

static inline long __syscall0(long n) { return __mactowin_syscall(n, 0, 0, 0, 0, 0, 0); }
static inline long __syscall1(long n, long a) { return __mactowin_syscall(n, a, 0, 0, 0, 0, 0); }
static inline long __syscall2(long n, long a, long b) { return __mactowin_syscall(n, a, b, 0, 0, 0, 0); }
static inline long __syscall3(long n, long a, long b, long c) { return __mactowin_syscall(n, a, b, c, 0, 0, 0); }
static inline long __syscall4(long n, long a, long b, long c, long d)
{ return __mactowin_syscall(n, a, b, c, d, 0, 0); }
static inline long __syscall5(long n, long a, long b, long c, long d, long e)
{ return __mactowin_syscall(n, a, b, c, d, e, 0); }
static inline long __syscall6(long n, long a, long b, long c, long d, long e, long f)
{ return __mactowin_syscall(n, a, b, c, d, e, f); }

#define VDSO_USEFUL
#define VDSO_CGT_SYM "__kernel_clock_gettime"
#define VDSO_CGT_VER "LINUX_2.6.39"

#define IPC_64 0
"""


def patch_musl(src: Path, gen: Path, machine: str) -> None:
    """Make musl's arch layer describe macOS on arm64 (or Intel) instead of Linux on aarch64 (or x86_64)."""
    arch = src / "arch" / machine
    (arch / "pthread_arch.h").write_text(PTHREAD_ARCH)
    (arch / "syscall_arch.h").write_text(SYSCALL_ARCH)
    if machine == "aarch64":                 # long double is double there; an Intel one has 80 bits, as on Linux
        shutil.copy(src / "arch" / "arm" / "bits" / "float.h", arch / "bits" / "float.h")
    (src / "arch" / "generic" / "bits" / "errno.h").write_text(DARWIN_ERRNO)
    alltypes_in = (arch / "bits" / "alltypes.h.in").read_text()
    alltypes_in = alltypes_in.replace("TYPEDEF unsigned wchar_t;", "TYPEDEF int wchar_t;")
    alltypes_in = alltypes_in.replace("TYPEDEF unsigned wint_t;", "TYPEDEF int wint_t;")
    (arch / "bits" / "alltypes.h.in").write_text(alltypes_in)
    # Mach-O has no symbol aliases: weak_alias() only declares, and the linker makes the alias.
    feat = src / "src" / "include" / "features.h"
    text = feat.read_text()
    text = re.sub(r"#define weak_alias\(old, new\) \\\n\t.*\n",
                  "#define weak_alias(old, new) extern __typeof(old) new\n", text)
    feat.write_text(text)
    (gen / "include" / "bits").mkdir(parents=True, exist_ok=True)
    (gen / "src" / "internal").mkdir(parents=True, exist_ok=True)
    alltypes = run(["sed", "-f", str(src / "tools" / "mkalltypes.sed"), str(arch / "bits" / "alltypes.h.in"),
                    str(src / "include" / "alltypes.h.in")])
    (gen / "include" / "bits" / "alltypes.h").write_text(alltypes)
    sc_in = (arch / "bits" / "syscall.h.in").read_text()
    (gen / "include" / "bits" / "syscall.h").write_text(sc_in + sc_in.replace("__NR_", "SYS_"))
    (gen / "src" / "internal" / "version.h").write_text(f'#define VERSION "{MUSL_VERSION}"\n')


def sources(src: Path, machine: str):
    base = src / "src"
    picked = []
    for d in WHOLE_DIRS:
        picked += sorted((base / d).glob("*.c"))
    for d, names in PICK.items():
        for n in names:
            f = base / d / f"{n}.c"
            if f.exists():
                picked.append(f)
            else:
                print(f"note: {d}/{n}.c not in this musl version")
    out = []
    for f in picked:
        rel = f"{f.parent.name}/{f.name}"
        if rel in EXCLUDE:
            continue
        arch_c = f.parent / machine / f.name
        out.append(arch_c if arch_c.exists() else f)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cc", default=shutil.which("clang-18") or "clang")
    ap.add_argument("--ld", default=shutil.which("ld64.lld-18") or "ld64.lld")
    ap.add_argument("--nm", default=shutil.which("llvm-nm-18") or "llvm-nm")
    ap.add_argument("--objdump", default=shutil.which("llvm-objdump-18") or "llvm-objdump")
    ap.add_argument("--musl", default="", help="musl source tarball (downloaded if omitted)")
    ap.add_argument("--arch", default="arm64", choices=("arm64", "x86_64"))
    ap.add_argument("--build", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    machine = "aarch64" if a.arch == "arm64" else a.arch
    a.out = a.out or str(OUT if a.arch == "arm64" else OUT.parent / a.arch / OUT.name)

    build = Path(a.build or HERE / ("build" if a.arch == "arm64" else f"build-{a.arch}"))
    build.mkdir(parents=True, exist_ok=True)
    src = fetch_musl(build, a.musl)
    gen = build / "gen"
    if not (gen / "include" / "bits" / "alltypes.h").exists():
        patch_musl(src, gen, machine)

    inc = [HERE, src / "arch" / machine, src / "arch" / "generic", gen / "src" / "internal", src / "src" / "include",
           src / "src" / "internal", gen / "include", src / "include"]
    cflags = ["-target", f"{a.arch}-apple-macos11", "-std=c99", "-O2", "-ffreestanding", "-nostdinc", "-fno-common",
              "-fno-stack-protector", "-fomit-frame-pointer", "-D_XOPEN_SOURCE=700", "-w",
              "-fno-math-errno", "-ffp-contract=off"]
    cflags += [f"-I{p}" for p in inc]
    rename = [f"-D{k}={v}" for k, v in RENAMES.items()]

    objs = build / "obj"
    objs.mkdir(exist_ok=True)
    files = sources(src, machine)
    jobs = []
    for f in files:
        o = objs / (f"{f.parent.name}__{f.stem}.o" if f.parent.name != machine
                    else f"{f.parent.parent.name}__{machine}__{f.stem}.o")
        jobs.append(([a.cc, *cflags, *rename, "-c", str(f), "-o", str(o)], o))
    compat_o = objs / "compat.o"
    jobs.append(([a.cc, *cflags, "-D_GNU_SOURCE", "-c", str(HERE / "compat.c"), "-o", str(compat_o)], compat_o))
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as ex:
        list(ex.map(lambda j: run(j[0]), jobs))
    obj_files = [o for _c, o in jobs]
    print(f"compiled {len(obj_files)} files")

    # global symbols each object defines (T/D/B/S...) and which are static (lowercase)
    defined, hidden = set(), set()
    for line in run([a.nm, "-m", "--defined-only", *map(str, obj_files)]).splitlines():
        if " external " in line:
            name = line.split()[-1]
            (hidden if "private external" in line else defined).add(name)

    # weak_alias(old, new) pairs from the compiled sources become linker aliases
    aliases = {}
    for f in files:
        for old, new in re.findall(r"weak_alias\s*\(\s*(\w+)\s*,\s*(\w+)\s*\)", f.read_text(errors="replace")):
            old, new = RENAMES.get(old, old), RENAMES.get(new, new)
            if "_" + new in defined or "_" + new in aliases:
                continue
            if "_" + old in defined or "_" + old in hidden:
                aliases["_" + new] = "_" + old
    exports = sorted(s for s in defined | set(aliases) if s[1:] not in NOT_EXPORTED and not s.startswith("l"))
    exp_file = build / "exports.txt"
    exp_file.write_text("\n".join(exports) + "\n")

    link = [a.ld, "-dylib", "-arch", a.arch, "-platform_version", "macos", "11.0", "11.0",
            "-install_name", "/usr/lib/system/libmactowin_c.dylib", "-o", a.out, *map(str, obj_files),
            "-undefined", "dynamic_lookup", "-exported_symbols_list", str(exp_file), "-dead_strip", "-x"]
    for new, old in sorted(aliases.items()):
        link += ["-alias", old, new]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    run(link)

    # Everything the library imports must be answered by the Python layer.
    sys.path.insert(0, str(ROOT))
    from mactowin.macrun.libsystem import _FUNCS  # noqa: E402

    data_syms = {"___stack_chk_guard", "__DefaultRuneLocale", "___stdinp", "___stdoutp", "___stderrp"}
    undefined = {line.split()[-1] for line in run([a.nm, "-u", a.out]).splitlines() if line.strip()}
    missing = sorted(u for u in undefined if u not in data_syms and u[1:] not in _FUNCS)
    disasm = run([a.objdump, "-d", a.out])
    svc = disasm.count("\tsvc\t") + disasm.count("\tsyscall")
    size = Path(a.out).stat().st_size
    print(f"{a.out}: {size // 1024} KB, {len(exports)} exports, {len(undefined)} imports")
    if missing:
        print("imports the Python layer does not answer yet:", " ".join(missing))
    if svc:
        raise SystemExit(f"{svc} system call instructions in the library: a system call escaped the bridge")


if __name__ == "__main__":
    main()

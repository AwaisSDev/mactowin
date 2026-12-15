# macrun libc

`mactowin/macrun/libc.dylib` is [musl](https://musl.libc.org) 1.2.6 (MIT license, see
`mactowin/macrun/LICENSE.musl`) compiled for arm64 macOS with Apple's calling convention.
`mactowin run` loads it into every emulated program, where it answers most of libSystem:
strings, wide characters and multibyte conversion, number parsing and printf/scanf
formatting, regex, sorting and search trees, time conversion, iconv and libm.
Calls that need the operating system are answered by the Python layer.

`compat.c` adds what macOS programs expect on top of musl: fortified `_chk` functions,
xlocale `_l` variants, Darwin's ctype and math internals, BSD `qsort_r`, and `regex_t`/`fnmatch`
with Darwin's layout and flag values.

Rebuild (needs clang and ld64.lld from LLVM 15+; downloads and verifies the musl source):

    python tools/macrun-libc/build.py

The build patches musl's arch headers for macOS (Darwin errno numbers, 64-bit `long double`,
signed 32-bit `wchar_t`, no `svc` system calls) and fails if any system-call instruction remains.

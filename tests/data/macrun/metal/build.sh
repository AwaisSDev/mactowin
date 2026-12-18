#!/bin/sh
# Build the Metal test program for arm64 macOS (clang and ld64.lld, no Apple SDK) and its shader:
# vecadd.ll (AIR written by hand) assembled with llvm-as into default.metallib, which Metal's
# newDefaultLibrary finds next to a command-line program.
set -e
cd "$(dirname "$0")"
CC=${CC:-clang-18}
LD=${LD:-ld64.lld-18}
RES=$($CC -print-resource-dir)
$CC -target arm64-apple-macos13 -O2 -fobjc-arc -fobjc-runtime=macosx-13.0 -fblocks -nostdinc -isystem ../sdk \
    -isystem "$RES/include" -c MetalAdd.m -o MetalAdd.o
$LD -arch arm64 -platform_version macos 13.0 13.0 -o MetalAdd MetalAdd.o ../appkit/Foundation.tbd \
    ../appkit/libobjc.tbd ../libSystem.tbd Metal.tbd -undefined dynamic_lookup
rm -f MetalAdd.o
${LLVM_AS:-llvm-as-18} vecadd.ll -o default.metallib

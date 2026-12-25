#!/bin/sh
# Build the Metal test program for macOS (clang and ld64.lld, no Apple SDK) and its shader:
# vecadd.ll (AIR written by hand) assembled with llvm-as into default.metallib, which Metal's
# newDefaultLibrary finds next to a command-line program.
set -e
cd "$(dirname "$0")"
CC=${CC:-$PWD/../universal/cc}                     # (for both processors; CC=clang-18 LD=ld64.lld-18: Apple's only)
LD=${LD:-$PWD/../universal/ld}
RES=$($CC -print-resource-dir)
$CC -target arm64-apple-macos13 -O2 -fobjc-arc -fobjc-runtime=macosx-13.0 -fblocks -nostdinc -isystem ../sdk \
    -isystem "$RES/include" -c MetalAdd.m -o MetalAdd.o
$LD -arch arm64 -platform_version macos 13.0 13.0 -o MetalAdd MetalAdd.o ../appkit/Foundation.tbd \
    ../appkit/libobjc.tbd ../libSystem.tbd Metal.tbd -undefined dynamic_lookup
rm -f MetalAdd.o
${LLVM_AS:-llvm-as-18} vecadd.ll -o default.metallib
# drawing, and shaders for it
$CC -target arm64-apple-macos13 -O2 -fobjc-arc -fobjc-runtime=macosx-13.0 -fblocks -nostdinc -isystem ../sdk \
    -isystem "$RES/include" -Wno-objc-property-no-attribute -c MetalDraw.m -o MetalDraw.o
$LD -arch arm64 -platform_version macos 13.0 13.0 -o MetalDraw MetalDraw.o ../appkit/AppKit.tbd ../appkit/Foundation.tbd \
    ../appkit/libobjc.tbd ../libSystem.tbd Metal.tbd -undefined dynamic_lookup
rm -f MetalDraw.o
${LLVM_AS:-llvm-as-18} draw.ll -o draw.metallib

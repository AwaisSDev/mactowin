#!/bin/sh
# Build the GUI test program for macOS (needs clang and ld64.lld, no Apple SDK).
set -e
cd "$(dirname "$0")"
CC=${CC:-$PWD/../universal/cc}                     # (for both processors; CC=clang-18 LD=ld64.lld-18: Apple's only)
LD=${LD:-$PWD/../universal/ld}
$CC -target arm64-apple-macos13 -O1 -fobjc-arc -fobjc-runtime=macosx-13.0 -nostdinc -isystem ../sdk \
    -isystem "$($CC -print-resource-dir)/include" -Wno-objc-property-no-attribute -Wno-undeclared-selector \
    -c guitest.m -o guitest.o
$LD -arch arm64 -platform_version macos 13.0 13.0 -undefined dynamic_lookup -o guitest guitest.o \
    ../appkit/AppKit.tbd ../appkit/Foundation.tbd ../appkit/libobjc.tbd ../libSystem.tbd
rm -f guitest.o
$CC -target arm64-apple-macos13 -O1 -nostdinc -isystem ../sdk -isystem "$($CC -print-resource-dir)/include" -ffp-contract=off \
    -c geometrytest.c -o geometrytest.o
$LD -arch arm64 -platform_version macos 13.0 13.0 -undefined dynamic_lookup -o geometrytest geometrytest.o \
    ../appkit/CoreGraphics.tbd ../appkit/Foundation.tbd ../libSystem.tbd
rm -f geometrytest.o

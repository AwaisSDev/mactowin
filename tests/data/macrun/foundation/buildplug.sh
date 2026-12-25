#!/bin/sh
# Build the plug-in bundle systemtest loads (needs clang and ld64.lld, no Apple SDK).
set -e
cd "$(dirname "$0")"
CC=${CC:-$PWD/../universal/cc}                     # (for both processors; CC=clang-18 LD=ld64.lld-18: Apple's only)
LD=${LD:-$PWD/../universal/ld}
mkdir -p plug.bundle/Contents/MacOS
$CC -target arm64-apple-macos13 -O2 -fobjc-arc -fobjc-runtime=macosx-13.0 -nostdinc -isystem ../sdk \
    -isystem "$($CC -print-resource-dir)/include" -c plug.m -o plug.o
$LD -arch arm64 -platform_version macos 13.0 13.0 -bundle -undefined dynamic_lookup \
    -o plug.bundle/Contents/MacOS/plug plug.o ../appkit/Foundation.tbd ../appkit/libobjc.tbd ../libSystem.tbd
rm -f plug.o

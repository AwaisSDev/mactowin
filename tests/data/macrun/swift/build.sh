#!/bin/sh
# Build the Swift test programs for arm64 macOS on Linux (needs the Swift toolchains; see
# tools/macrun-swift/build.py): SWIFT_TOOLCHAIN=/path/to/swift-6.4.4-RELEASE-ubuntu24.04 ./build.sh
set -e
cd "$(dirname "$0")"
B="python3 ../../../../tools/macrun-swift/build.py --toolchain ${SWIFT_TOOLCHAIN:?set SWIFT_TOOLCHAIN}"
for p in Basics Bridging; do
    mkdir -p "tmp-$p" && cp "$p.swift" "tmp-$p/main.swift"
    $B --compile "tmp-$p/main.swift" -o "$p"
    rm -r "tmp-$p"
done

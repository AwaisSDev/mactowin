#!/bin/sh
# Build the Swift test programs for macOS (both processors) on Linux (needs the Swift toolchains; see
# tools/macrun-swift/build.py): SWIFT_TOOLCHAIN=/path/to/swift-6.4.4-RELEASE-ubuntu24.04 ./build.sh
set -e
cd "$(dirname "$0")"
B="python3 ../../../../tools/macrun-swift/build.py --toolchain ${SWIFT_TOOLCHAIN:?set SWIFT_TOOLCHAIN}"
L=$PWD/../../../../maclayer/macrun
build() {   # build <source name> <output> [frameworks written in Swift, of maclayer's own]
    mkdir -p "tmp-$1" && cp "$1.swift" "tmp-$1/main.swift"
    arm= intel=
    for f in $3; do arm="$arm --lib $L/swift/$f.dylib"; intel="$intel --lib $L/x86_64/swift/$f.dylib"; done
    $B $arm --compile "tmp-$1/main.swift" -o "$2"
    $B --arch x86_64 $intel --compile "tmp-$1/main.swift" -o "$2.x86_64"
    ${LIPO:-llvm-lipo-18} -create "$2" "$2.x86_64" -output "$2.both" && mv "$2.both" "$2"
    rm -r "tmp-$1" "$2.x86_64"
}
build Basics Basics
build Bridging Bridging
build Values Values
build Types Types
build Queues Queues
build Garbage Garbage
build ErrorCodes ErrorCodes "Network"
build Crypto Crypto "CryptoKit Network"
build Systems Systems "UniformTypeIdentifiers"
mkdir -p Sketch.app/Contents/MacOS
build Sketch Sketch.app/Contents/MacOS/Sketch
cat > Sketch.app/Contents/Info.plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>Sketch</string>
<key>CFBundleIdentifier</key><string>com.example.Sketch</string>
<key>CFBundleName</key><string>Sketch</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSPrincipalClass</key><string>NSApplication</string>
</dict></plist>
PLIST

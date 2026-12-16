#!/bin/sh
# Build the AppKit test apps as arm64 macOS .app bundles (needs clang and ld64.lld, no Apple SDK).
set -e
cd "$(dirname "$0")"
CC=${CC:-clang-18}
LD=${LD:-ld64.lld-18}
RES=$($CC -print-resource-dir)
app() {
    name=$1
    $CC -target arm64-apple-macos13 -O2 -fobjc-arc -fobjc-runtime=macosx-13.0 -nostdinc -isystem ../sdk \
        -isystem "$RES/include" -c "$name.m" -o "$name.o"
    mkdir -p "$name.app/Contents/MacOS"
    $LD -arch arm64 -platform_version macos 13.0 13.0 -o "$name.app/Contents/MacOS/$name" "$name.o" \
        AppKit.tbd Foundation.tbd libobjc.tbd ../libSystem.tbd -undefined dynamic_lookup
    rm -f "$name.o"
    cat > "$name.app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>$name</string>
<key>CFBundleIdentifier</key><string>com.example.$name</string>
<key>CFBundleName</key><string>$name</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSPrincipalClass</key><string>NSApplication</string>
</dict></plist>
PLIST
}
app Counter

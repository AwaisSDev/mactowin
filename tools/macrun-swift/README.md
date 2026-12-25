# macrun-swift: Swift on MacLayer's macOS layer

macrun runs Swift programs compiled for arm64 macOS on the real Swift runtime:

- **The Swift runtime** (`libswiftCore`, `libswift_Concurrency`, ...) is the one the Swift project
  builds for macOS. `extract.py` takes the arm64 slices out of swift.org's macOS toolchain package
  without unpacking its multi-gigabyte payload; MacLayer ships them as
  `maclayer/macrun/swift/swift-runtime-<version>-arm64.tar.xz` and unpacks them into its cache,
  checking each file's SHA-256.
- **The overlays** macOS adds in `/usr/lib/swift` (ObjectiveC, the Swift layer of Foundation) are
  not in the open-source toolchain, so `build.py` compiles MacLayer's own from Swift source with a
  Linux Swift toolchain cross-compiling to `arm64-apple-macos`, against the headers in `sdk/`
  (the parts of Apple's API that MacLayer implements). Their public declarations follow Apple's,
  so programs bind to them by the same mangled names.

```bash
# once: the macOS toolchain package (stdlib modules) and the Linux toolchain of the same version
python tools/macrun-swift/extract.py swift-6.4.4-RELEASE-osx.pkg runtime/       # runtime dylibs
python tools/macrun-swift/build.py --toolchain swift-6.4.4-RELEASE-ubuntu24.04 --macos-pkg swift-6.4.4-RELEASE-osx.pkg
# compile a Swift program for macOS (on Linux), then run it
python tools/macrun-swift/build.py --toolchain ... --compile main.swift -o prog
maclayer run prog
```

`overlays/ObjectiveC/ObjectiveC.swift` and `sdk/usr/include/swift-shims` come from the Swift
project (Apache License v2.0 with Runtime Library Exception, `LICENSE.swift.txt`); the rest is
MacLayer's (MIT).

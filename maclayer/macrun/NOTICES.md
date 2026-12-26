# Other people's work in MacLayer

MacLayer itself is under the [MIT licence](../../LICENSE). It contains, or is built from, the following projects. Their licence
texts are in this folder, `swift/` and `metal-lib/`.

## In the repository and the Python package

| Project | Where | Licence | Text |
|---|---|---|---|
| [musl](https://musl.libc.org) 1.2.6 | `libc.dylib` | MIT | `LICENSE.musl` |
| [LLVM](https://llvm.org) libc++, libc++abi, libunwind | `libc++.1.dylib`, `libunwind.dylib` | Apache 2.0 with LLVM exception | `LICENSE.llvm` |
| [zlib](https://zlib.net) 1.3.1 | `libz.1.dylib` | zlib | `LICENSE.zlib` |
| [bzip2](https://sourceware.org/bzip2/) | `libbz2.1.0.dylib` | bzip2 (BSD-like) | `LICENSE.bzip2` |
| [SQLite](https://sqlite.org) | `libsqlite3.dylib` | public domain | |
| [QuickJS-ng](https://github.com/quickjs-ng/quickjs) 0.11.0 | `JavaScriptCore.dylib` | MIT | `LICENSE.quickjs` |
| [LZFSE](https://github.com/lzfse/lzfse) (the decoder was written after it) | `lzfse.py` | BSD 3-clause | `LICENSE.lzfse` |
| [ncurses](https://invisible-island.net/ncurses/) (descriptions of terminals) | `terminfo.txt` | MIT/X11 | `LICENSE.ncurses` |
| [Swift](https://www.swift.org) runtime and standard library, swift.org's build | `swift/swift-runtime-*.tar.xz` | Apache 2.0 with Runtime Library Exception | `swift/LICENSE.swift.txt` |
| [Swift's overlays, swift-foundation](https://github.com/swiftlang/swift-foundation), [swift-collections](https://github.com/apple/swift-collections), [libdispatch](https://github.com/swiftlang/swift-corelibs-libdispatch) (headers), [darling-swift](https://github.com/darlinghq/darling-swift) (only files under this licence), swift-runtime-headers | `swift/libswift*.dylib`, `tools/macrun-swift` | Apache 2.0 with Runtime Library Exception | `swift/LICENSE.swift.txt` |
| [swift-cmark](https://github.com/swiftlang/swift-cmark) | `swift/libswiftFoundation.dylib` | BSD 2-clause, MIT parts | `swift/LICENSE.swift-cmark.txt` |
| [swift-crypto](https://github.com/apple/swift-crypto) | `swift/CryptoKit.dylib`, `tools/macrun-swift/overlays/CryptoKit` | Apache 2.0 | `swift/LICENSE.swift-crypto.txt`, `swift/NOTICE.swift-crypto.txt` |
| [swift-log](https://github.com/apple/swift-log) | `swift/SwiftUI.dylib` | Apache 2.0 | `swift/LICENSE.swift-log.txt`, `swift/NOTICE.swift-log.txt` |
| [OpenSwiftUI](https://github.com/OpenSwiftUIProject/OpenSwiftUI) | `swift/SwiftUI.dylib`, `tools/macrun-swift/packages/OpenSwiftUI` | MIT | `swift/LICENSE.openswiftui.txt` |
| [OpenAttributeGraph](https://github.com/OpenSwiftUIProject/OpenAttributeGraph), [OpenRenderBox](https://github.com/OpenSwiftUIProject/OpenRenderBox), [OpenCoreGraphics](https://github.com/OpenSwiftUIProject/OpenCoreGraphics) | `swift/SwiftUI.dylib` | MIT | `swift/LICENSE.open*.txt` |
| [Compute](https://github.com/jcmosc/Compute) | `swift/SwiftUI.dylib` | MIT | `swift/LICENSE.compute.txt` |
| [OpenCombine](https://github.com/OpenCombine/OpenCombine) | `swift/Combine.dylib` | MIT | `swift/LICENSE.opencombine.txt` |
| [objc2](https://github.com/madsmtm/objc2) (descriptions of macOS's frameworks, from which headers and `properties.txt` are made) | `tools/macrun-swift/sdk`, `properties.txt` | Zlib, Apache 2.0 or MIT, at choice | MIT |
| [metal2vulkan](https://github.com/steelbrain/metal2vulkan) | `metal-lib/*.xz`, a separate library that is loaded only when a program uses Metal | **LGPL 3.0 or later**, or GPL 2.0 or later | `metal-lib/NOTICE.txt`, `metal-lib/LICENSE*` |
| Rust libraries inside that one | `metal-lib/*.xz` | MIT, ISC | `metal-lib/LICENSE.rust-crates.txt` |

## Installed separately, not part of MacLayer

`maclayer run` needs the **[Unicorn](https://www.unicorn-engine.org) CPU emulator, which is under the GNU GPL version 2**. It is not in
this repository and not in MacLayer's package: `pip install "maclayer[run]"` gets it from PyPI, from its own authors. MacLayer's own code
stays under the MIT licence. The download for Windows on the releases page contains it, with its source code and
licence next to it. A folder made by `maclayer wrap` contains Unicorn, too: whoever passes such a folder on has to follow the
GPL 2 for it (its source is at https://github.com/unicorn-engine/unicorn), as well as the licence of the Mac program inside.

The same extra installs kiwisolver (BSD), Pillow (MIT-CMU), pypdfium2 (BSD and Apache 2.0), pypdf (BSD), and on Windows tzdata (Apache 2.0)
and tzlocal (MIT).

Runtimes that `maclayer convert` downloads (Electron, Godot, OpenJDK, Python...) and Homebrew's programs come from their publishers, under
their own licences. Nothing in MacLayer was taken from macOS itself: no system libraries, frameworks, SDK headers, fonts
or icons. (What Apple wrote and is here was published by Apple as open source: see the table.)

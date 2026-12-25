# mactowin

**Turn macOS apps into real Windows apps.**

mactowin takes a Mac application (`.app`, `.dmg`, `.zip`, `.pkg`), works out which
runtime it was built with, and rebuilds it for Windows. The app's own code and assets are
reused unchanged; only the macOS runtime is swapped for the official Windows build of the same
runtime and version. You get a normal Windows folder with a branded `.exe`, a portable `.zip` and
an installer script.

```text
$ mactowin convert "Some Game.dmg"
[mactowin] Converting Some Game (Godot Engine 4.3) -> Windows x64
[mactowin] Fetching only the Windows template from the Godot 4.3-stable templates archive

  Converted Some Game  (Godot Engine 4.3 -> Godot 4.3-stable Windows template (x64))
    app folder : mactowin-out/Some Game-win-x64
    start with : mactowin-out/Some Game-win-x64/Some Game.exe
    portable   : mactowin-out/Some Game-win-x64.zip
    installer  : build with Inno Setup: iscc "mactowin-out/Some Game-win-x64.iss"
```

> **What this is not.** No tool can turn an arbitrary compiled Mac *GUI* program (Swift,
> Objective‑C, C++ against AppKit and Metal) into a Windows program. The Wine equivalent for macOS
> ([Darling](https://www.darlinghq.org/)) runs only on Linux/WSL2, and its support for graphical
> apps is still experimental. mactowin targets the large share of Mac apps that are built
> on **cross‑platform runtimes**, ports **SwiftUI source code**, and runs **compiled macOS
> command-line programs** under emulation. For everything else, it explains why the app can't be
> converted and what you can do instead. See [docs/RESEARCH.md](docs/RESEARCH.md) for the
> background.

## What can be converted

| Framework | What mactowin does | Status |
|---|---|---|
| **Electron** (VS Code-style apps, most "desktop web apps") | Reuses `app.asar`/`app/` with the official `electron-vX-win32` runtime. **Native Node addons** (`.node`) are swapped for Windows builds from npm prebuilds, napi‑rs platform packages, prebuild‑install or node‑pre‑gyp releases | ✅ tested end-to-end |
| **NW.js** | Reuses `app.nw` with the matching `nwjs-vX-win` runtime (the version is resolved from the bundled Chromium version) | ✅ tested end-to-end |
| **Godot 3 / 4** | Reuses the `.pck` with the official Windows export template of the same version. It fetches only that ~30 MB file out of the 1 GB templates archive using HTTP range requests | ✅ tested end-to-end |
| **LÖVE (love2d)** | Fuses the `.love` with the official Windows `love.exe` | ✅ tested end-to-end |
| **Ren'Py** | Reuses `game/` and `renpy/` with the Windows runtime pulled from the matching SDK (about 16 MB, fetched with range requests) | ✅ tested end-to-end |
| **Java** (jpackage, appbundler, Apple's JavaApplicationStub, libGDX packr, plain jars) | Copies the jars and bundles a Windows JRE (Eclipse Temurin, or Azul Zulu FX for JavaFX apps) plus a native launcher `.exe`. Drops macOS-only JVM flags. Swaps LWJGL/JavaFX `natives-macos` jars for their Windows versions from Maven Central | ✅ tested end-to-end |
| **Python** (py2app, PyInstaller) | Reuses the app's bytecode with the official Windows *embeddable* Python of the same minor version. Compiled extension modules are replaced with Windows wheels from PyPI, using the app's own package version where it can be found | ✅ tested end-to-end |
| Unity, Flutter, Qt, Tauri, .NET/Xamarin, wxWidgets, SDL | Detected and explained. These ship machine code compiled for macOS, so the app has to be rebuilt from source (the report says how) | ℹ️ analysis only |
| Native Swift / Objective‑C / C++ (AppKit, SwiftUI, Catalyst) | The binary can't be converted. **With the Swift source, `mactowin port` builds a native Windows app** (see below) | 🛠️ source port |
| Compiled macOS **command-line** programs (Apple silicon and Intel), e.g. Homebrew bottles | **`mactowin run` / `mactowin wrap` run the original binary**, no source needed: a CPU emulator plus a stand-in for macOS's system library (see below) | 🧪 experimental |

"Tested end-to-end" means the test suite builds a Mac-style bundle, converts it, then **runs the
resulting `.exe` on Windows** (or Wine) and checks the program's output. For example, an
Electron app with a real macOS `better-sqlite3` binary comes out running SQLite on Windows.

## Native Swift apps: port the source with `mactowin port`

A compiled Swift/SwiftUI app can't be turned into a Windows program, because the binary
contains macOS machine code linked against Apple's frameworks. But **Swift itself compiles
for Windows**. What Windows lacks is Apple's frameworks. If you have the app's **source code**
(your own app, or an open-source one), `mactowin port` builds it as a native Windows app:

```bash
mactowin port ./MyMacApp --build                     # Xcode project folder
mactowin port https://github.com/someone/app --build  # or a git URL
```

How it works:

1. It finds the app target (the `@main … : App` type), skips tests, extensions and Xcode
   previews, and picks up Swift Package dependencies from the `.xcodeproj`.
2. It rewrites only the Apple framework imports (`SwiftUI`, `AppKit`, `Combine`, `os`,
   `UniformTypeIdentifiers`) to point at mactowin's **compatibility runtime**. The app's own
   code is otherwise untouched.
3. The runtime implements those APIs on top of
   [SwiftCrossUI](https://github.com/moreSwift/swift-cross-ui) (MIT). It renders with
   **native WinUI 3 controls on Windows** (GTK on Linux). On top of SwiftCrossUI it adds:
   - `@StateObject` and `@EnvironmentObject`
   - tag-based `Picker`, `List`, `Form`/`Section`
   - `Label`, `Stepper`, `Link`
   - `.toolbar`, alerts with actions
   - the `Settings` scene and `CommandGroup`s
   - `.id()`, two-value `onChange`
   - button roles and styles
   - SF Symbol look-alike icons
   - clipboard, URL opening, `Logger` and more, implemented with Win32 APIs
4. It builds with the Swift toolchain and collects the `.exe` with the Swift runtime DLLs.

If some code can't be ported automatically, typically custom AppKit views (`NSTextView`
subclasses, `NSViewRepresentable`) or macOS system services, the report says exactly which
files and APIs need hand-porting and what to replace them with:

```text
  Build FAILED   : 133 error(s) in 10 of 19 files (9 files compiled as-is)
  Needs manual porting (Apple-only APIs with no automatic Windows mapping):
    Medio/CustomTextView.swift
        - AppKit text engine: rewrite with SwiftUI TextEditor/TextField (or a native Windows RichEdit control)
    Medio/AppearanceManager.swift
        - macOS system services: use Windows equivalents (registry/AppData for preferences, ...)
```

**Proof on Windows.** These screenshots come from a Windows machine in CI (the `Swift port (Windows)`
workflow). Each app was built from macOS SwiftUI source with `mactowin port --build`, and each is a
native WinUI 3 window with the app's own icon. Both open by double-click or from a terminal. On first
start the bundled installer adds Microsoft's Windows App Runtime if it's missing.

| Sample app `tests/swift_fixtures/MacNotes` | Real open-source app [CapyTimer](https://github.com/andev0x/CapyTimer), unchanged source |
|---|---|
| ![MacNotes on Windows](docs/images/macnotes-on-windows.png) | ![CapyTimer on Windows](docs/images/capytimer-on-windows.png) |

Download the Windows builds from the
[swift-port-preview release](https://github.com/AwaisSDev/mactowin/releases/tag/swift-port-preview),
unzip, and run the `.exe`.

Tested on real apps:
- **[CapyTimer](https://github.com/andev0x/CapyTimer)** (Pomodoro timer, todos, notes, sounds,
  notifications, Sparkle updater) compiles with **zero source changes** and runs on Windows.
- **[Medio](https://github.com/nuance-dev/Medio)** (a diff tool built on custom `NSTextView`s)
  gets the per-file report shown above.

Requirements: the [Swift toolchain for Windows](https://www.swift.org/install/windows/)
(`winget install Swift.Toolchain`) with the Visual Studio C++ build tools. The bundled sample
(`tests/swift_fixtures/MacNotes`) is a typical macOS SwiftUI notes app. It ports with zero
source changes, and the `Swift port (Windows)` workflow builds it into a Windows `.exe` on
every change.

## Compiled macOS command-line programs: `mactowin run` and `mactowin wrap`

No source code? For command-line programs, mactowin can run the **original macOS
binary**, for Apple silicon or Intel, on Windows (or Linux). It loads the Mach-O file itself, executes its code with the
[Unicorn](https://www.unicorn-engine.org) CPU emulator, and answers its calls into macOS:

- a **C library compiled from [musl](https://musl.libc.org)** for macOS (both processors) runs inside the
  emulator and handles strings, formatting, regex, wide characters, time conversion, iconv and libm.
  See `tools/macrun-libc`.
- a **Python layer** handles everything that needs the operating system: files, directories,
  pipes, memory mapping, environment, time, `sysctl`, terminals, `kqueue`, starting programs
  (`posix_spawn`, `waitpid`) and loading libraries at run time (`dlopen`). It also provides **threads**, run as
  green threads with their own stacks and time slices, with mutexes, condition variables,
  dispatch semaphores, futexes and thread-local variables.
- **libraries** the program links against are loaded too. Homebrew dependencies are downloaded
  on demand. Apple's own non-libSystem libraries (zlib, ncurses, libedit, sqlite...) are
  replaced by the matching Homebrew build.

```bash
pip install "mactowin[run] @ git+https://github.com/AwaisSDev/mactowin"

mactowin run brew:figlet -f slant Hello      # any Homebrew formula: fetches the arm64 bottle
mactowin run --mac-arch x86_64 brew:jq .    # the Intel build instead (also for universal programs)
mactowin run ./some-mac-tool --help          # a Mach-O file, .app, bottle .tar.gz or keg
mactowin wrap brew:jq -o out                 # out/jq-win-x64/jq.exe + everything it needs
```

### Compiled AppKit apps

Compiled Objective-C AppKit apps run too, on native Windows windows. mactowin includes an
Objective-C runtime for Apple's arm64 and x86-64 ABIs and a growing part of Foundation and AppKit (windows,
views, controls, tables and outlines, scroll and text views, menus, documents, printing, sound, drag and drop).
Windows and controls become real Win32 windows and controls. A custom view's `drawRect:` runs the
app's own code and paints with GDI.

- **Nibs and storyboards**: the compiled `.nib` (NIBArchive and older keyed-archive) and
  `.storyboardc` files Xcode puts in the app are read directly. `NSApplicationMain` loads the main
  nib or storyboard: menu bar, app delegate, window and view controllers (including the app's own
  subclasses), outlets, target/action connections and `awakeFromNib`. `NSStoryboard`,
  `NSWindowController`, `NSViewController` and `loadNibNamed:owner:topLevelObjects:` work as on a Mac.
  Tested against the real nibs and storyboards of Hex Fiend and Rectangle.
- **Auto Layout**: constraints from nibs, layout anchors, `NSLayoutConstraint` (including the visual
  format language), content hugging and compression resistance, intrinsic sizes and `NSStackView`,
  solved with the Cassowary algorithm ([kiwisolver](https://github.com/nucleic/kiwi), BSD).
- **C++**: LLVM's libc++, libc++abi and libunwind, built for Apple's ABIs (see
  `tools/macrun-libcxx`), so C++ programs compiled by Apple's toolchain run, exceptions included.
- **Swift**: programs run on the real Swift runtime and standard library (swift.org's own build for
  macOS, shipped with mactowin). The pieces macOS adds around it (the ObjectiveC overlay, the Swift
  layer of Foundation with String/Array/Dictionary/Set/number/NSError bridging, the CoreGraphics overlay
  with `CGFloat`) are mactowin's own, compiled from Swift source with Apple's symbol names (see
  `tools/macrun-swift`). Swift AppKit apps work: `NSView` subclasses, `NSApplicationDelegate`,
  `#selector` actions, Auto Layout anchors.
  CryptoKit (built from Apple's open swift-crypto, Apache 2.0) and Network's basic types are there too.
- **CoreGraphics and CoreText**: `CGContext` drawing (paths, curves, arcs, transforms, colors,
  save/restore), `CGPath`, geometry, and text layout with `CTFont`, `CTLine` and `CTFramesetter`.
- **Core Animation**: layers of every kind in windows, layer trees of views, animations with their timing, transactions.
- **Metal**: a program's Metal calls run on Vulkan through
  [metal2vulkan](https://github.com/steelbrain/metal2vulkan), which compiles the program's own
  `.metallib` shaders (Apple's AIR) to Vulkan pipelines, on any Vulkan 1.3 GPU or Mesa's CPU driver.
  Buffers, textures, compute, render passes (depth, stencil, blending, multisampling), copies, `CAMetalLayer`,
  `MTKView` and display links work; compiling Metal source at run time, ray tracing and mesh shaders do not. The Metal library (`tools/macrun-metal`) is
  LGPL-3.0, from metal2vulkan's licence; mactowin loads it separately and runs without it.

![A compiled macOS AppKit app on Windows](docs/images/appkit-counter-on-windows.png)

*`Counter.app`, an arm64 macOS AppKit binary (window, label, buttons with target/action, a custom
`NSView`), running on the Windows desktop of a GitHub runner after three clicks. The
`macOS programs on Windows` workflow clicks it and checks the screenshot on every change. A second
test app, `Tally.app`, starts from a storyboard and lays out its window with Auto Layout and an
`NSStackView`; `Quartz.app` draws with CoreGraphics and CoreText; `Sketch.app` is written in Swift.
Download them: release `macrun-preview`.*

![A storyboard app with Auto Layout on Windows](docs/images/appkit-tally-on-windows.png)

*`Tally.app` wrapped as `Tally.exe` on a GitHub Windows runner: its window, menu bar, view
controller and constraints come from its compiled storyboard; the list is an `NSStackView`. The pop-up
button set "Newest first", so new rows go on top. CI checks that every native control sits where the
constraint solver put it.*

| ![A Swift AppKit app on Windows](docs/images/swift-sketch-on-windows.png) | ![CoreGraphics and CoreText on Windows](docs/images/quartz-on-windows.png) |
|---|---|
| *`Sketch.app`, written in Swift, as `Sketch.exe` on Windows: its `NSView` subclass draws with `CGContext` and CoreText on the real Swift runtime.* | *`Quartz.app`: paths, arcs, a rotated CTM, `CTLine` and a wrapped `CTFramesetter` paragraph, painted with GDI.* |

```bash
mactowin run MyApp.app            # opens its windows
mactowin wrap MyApp.app -o out    # out/MyApp-win-x64/MyApp.exe, a windowed Windows app
```

#### Real apps

These are the unmodified apps as their makers publish them. Each one is used for what it is for, not only
opened:

| App | What was done with it |
|---|---|
| [Transmission](https://transmissionbt.com) | adds a torrent, downloads it completely (checksum compared) and seeds it |
| [TextMate](https://macromates.com) | opens source files with its own bundles: colours, line numbers, folding; prints them; changes the font |
| [Skim](https://skim-app.sourceforge.io) | reads PDFs, thumbnails, notes; prints |
| [Vienna](https://www.vienna-rss.com) | subscribes to feeds, shows and prints articles |
| [Quicksilver](https://qsapp.com) | its setup assistant, its global key, searching |
| [Hammerspoon](https://www.hammerspoon.org) | runs Lua scripts and global hot keys |
| [Hex Fiend](https://hexfiend.com) | edits and saves files, binary templates |
| [Itsycal](https://www.mowglii.com/itsycal/) | its calendar and settings |
| SelfControl, KeepingYouAwake, Mounty | their windows, menus and settings |
| [MacDown](https://macdown.uranusjr.com) (Intel only) | edits Markdown with colours and a live preview |
| [Gas Mask](https://github.com/2ndalpha/gasmask) (Intel only) | shows and colours the hosts file |

Programs for Intel processors run the same way. Universal apps use their Apple silicon code unless `--mac-arch x86_64`
says otherwise. The emulated Intel processor has SSE4.2 but no AVX.

They were tested with mactowin's own off-screen display on Linux, and the Windows parts (dialogs, hot keys, the
tray, fonts, printing) under Wine. **They have not been tried on a real Windows PC yet**, only the test apps above
have. Expect rough edges, and please report them.

What does not work yet: SwiftUI apps, 32-bit (i386) apps, video, microphone and MIDI, AppleScript beyond
dialogs and notifications, and Core Image. A program that needs something mactowin lacks stops with a message that
names it.

`mactowin wrap` makes a folder you can copy to any PC. It holds the program and its libraries,
the embeddable Python, Unicorn and a small native `.exe` launcher. Nothing needs to be installed.

Verified on Windows by the `macOS programs on Windows` workflow (real Homebrew `arm64_sequoia` bottles):

| Program | Kind | Result |
|---|---|---|
| GNU hello, figlet, tree, bc, GNU grep, GNU sed, gawk | C | ✅ |
| jq (+ oniguruma), sqlite (+ readline, zlib), zstd (+ zlib, xz, lz4) | C with Homebrew dependencies | ✅ |
| Lua 5.5 (+ libedit, ncurses) | interpreter | ✅ |
| xz, lz4, zstd | compressors | ✅ compress and decompress |
| fd, tokei, ripgrep (+ pcre2), bat, eza, dust | **Rust**, several multi-threaded | ✅ |
| fzf, yq, hugo, glow | **Go** | ✅ |
| sl, cmatrix | full-screen **ncurses** | ✅ draws (keyboard input is wired to the console) |
| hyperfine, `fd -x` | programs that **start other programs** | ✅ |
| curl (+ OpenSSL, nghttp2, brotli...) | **networking**: sockets, DNS, TLS | ✅ HTTP and HTTPS |
| **Python 3.13** (Homebrew's macOS build) | an interpreter with compiled extension modules: sqlite3, hashlib/OpenSSL, decimal, threading | ✅ |
| cmake, ninja, pzstd | **C++** (Apple's libc++ ABI, exceptions, threads) | ✅ |
| `Counter.app`, `Tally.app`, `Quartz.app` (test apps) | **AppKit** GUI: Win32 windows; nibs, storyboard, Auto Layout, CoreGraphics, CoreText | ✅ clicked and screenshot-checked |
| `Sketch.app` (test app) | **Swift** AppKit app on the real Swift runtime | ✅ clicked and screenshot-checked |

Limits: Programs can start others with `posix_spawn` and with `fork` followed by `exec` (each macOS child gets its
own emulator); a forked child that goes on running beside its parent is not supported. Emulation is slower
than native code: a Rust tool that is instant on a Mac takes about a second. Unicorn is GPLv2;
`mactowin wrap` bundles it, and its license applies to the folders it makes. The Swift runtime
mactowin ships is swift.org's (Apache License 2.0 with Runtime Library Exception).

## Roadmap for running compiled apps

| Milestone | Scope | Status |
|---|---|---|
| v0.1 | Mach-O loader, libSystem, threads, sockets, Objective-C runtime, first AppKit app on Windows | ✅ |
| v0.2 | nibs and storyboards, libc++/libc++abi/libunwind, Auto Layout | ✅ |
| v0.3 | Swift runtime, CoreGraphics and CoreText | ✅ |
| v0.4 | ten real, unmodified third-party macOS GUI apps | ✅ eleven (off-screen and under Wine) |
| v0.5 | Intel (x86-64) binaries | ✅ command-line programs, Swift, and GUI apps (off-screen and under Wine) |
| v1.0 | Metal (via metal2vulkan) and audio ✅, SwiftUI, broader system services | in progress |

## Install

mactowin needs Python 3.9+ and has **no required dependencies**.

```bash
pip install git+https://github.com/AwaisSDev/mactowin
```

Optional extras:
- **7‑Zip** is needed for `.dmg` input. It handles HFS+ and APFS images. Get it from [7-zip.org](https://www.7-zip.org/), or install `p7zip`/`7zip` on Linux.
- **Inno Setup** lets `--installer` compile a `setup.exe` ([jrsoftware.org](https://jrsoftware.org/isinfo.php)).
- **Pillow** (`pip install mactowin[icons]`) decodes JPEG‑2000 icons and resizes icons faster.
- **Unicorn** (`pip install mactowin[run]`) is needed for `mactowin run`, which executes compiled macOS programs.
  The same extra brings Pillow (images), kiwisolver (Auto Layout) and pypdfium2 (PDF pages and icons).

Run `mactowin doctor` to see what's available. mactowin itself runs on Windows, macOS and
Linux. The converted apps are Windows programs.

## Usage

```bash
# Will it convert? Which framework, which version, which problems?
mactowin analyze MyApp.dmg
mactowin analyze /Applications/MyApp.app --json

# Convert (default output folder: ./mactowin-out)
mactowin convert MyApp.dmg
mactowin convert MyApp.app -o dist --arch arm64        # Windows on ARM
mactowin convert MyApp.zip --installer                 # also build setup.exe (Inno Setup)
mactowin convert MyApp.app --verify                    # launch the result briefly as a smoke test

# Port a SwiftUI app's source code to a native Windows app (needs the Swift toolchain)
mactowin port ./MySwiftUIApp --build

# Other commands
mactowin frameworks       # supported frameworks and methods
mactowin cache            # where downloaded runtimes are cached (mactowin cache clear)
mactowin-gui              # simple graphical front-end
```

Useful `convert` options:

| Option | Meaning |
|---|---|
| `--arch x64\|arm64\|ia32` | Target Windows architecture (default `x64`) |
| `--runtime-version V` | Override the detected runtime version (e.g. `33.2.0`, `4.2.2-stable`, `17`, `3.12`) |
| `--framework NAME` | Force a converter (`electron`, `nwjs`, `godot`, `love`, `renpy`, `java`, `python`) |
| `--name NAME` / `--company NAME` | Windows app name and company written into the `.exe` |
| `--console` | Use console launchers so you can see stdout/stderr (debugging Java/Python apps) |
| `--installer` / `--no-zip` | Build the installer / skip the portable zip |
| `--offline` | Use cached runtimes only |

### Output

```text
mactowin-out/
├── MyApp-win-x64/                 # the Windows app: copy anywhere and run MyApp.exe
│   ├── MyApp.exe                  # branded: icon from the .icns, version info from Info.plist
│   ├── ...runtime files...
│   └── MACTOWIN.txt               # what was done, warnings, notes
├── MyApp-win-x64.zip              # portable zip
├── MyApp-win-x64.iss              # Inno Setup script (Start menu entry, desktop icon, uninstaller)
├── MyApp.ico
└── MyApp-mactowin-report.json     # full analysis + conversion log
```

## How it works

```text
  .dmg/.zip/.pkg ──► extract (7-Zip / zip / xar+cpio+pbzx) ──► Something.app
                                                                     │
           Info.plist, Mach-O load commands, frameworks, payload files│
                                                                     ▼
                                     detectors (Electron, NW.js, Godot, LÖVE, Ren'Py, Java,
                                     Python, + analysis-only: Unity, Flutter, Qt, Tauri, .NET, native)
                                                                     │ best match + exact runtime version
                                                                     ▼
  cross-platform payload  ─────────┐            ┌──── official Windows runtime, same version
  (app.asar, .pck, .love, jars,    │            │     (downloaded once, checksum-verified, cached)
   bytecode, game/ folders)        ▼            ▼
                              Windows app folder ──► macOS native pieces swapped for Windows ones
                                                     (Node addons, LWJGL/JavaFX natives, Python wheels)
                                                 ──► icon + version info written into the .exe
                                                 ──► zip, Inno Setup script, report
```

A few implementation details:

- **No Wine, rcedit or Resource Hacker needed.** mactowin has a pure-Python PE resource editor
  (`mactowin/pe.py`). It rewrites the icon group, `VS_VERSIONINFO` and custom data of Windows
  executables on any OS, removes the now-invalid Authenticode signature and recomputes the PE
  checksum. The test suite cross-checks its output with `pefile`.
- **Launcher.** Java and Python apps get a 21 KB native launcher
  (`mactowin/launcher/launcher.c`, MIT). It reads its command line from an embedded resource, so
  the app starts from a real `.exe` with the app's icon instead of a `.bat` file.
- **Range downloads.** For Godot templates (1 GB archive) and the Ren'Py SDK (150 MB),
  mactowin reads the remote zip's central directory and downloads only the files it needs.
- **Verified downloads.** It uses SHA‑256 lists for Electron and NW.js, the Adoptium/Azul API
  checksums for JREs, npm `integrity` for npm packages and PyPI digests for wheels.
- **Input formats.** `.app` folders, `.zip`, `.tar.*`, `.dmg` and flat `.pkg` installers
  (built-in xar + cpio + pbzx reader). For DMGs, mactowin decodes the UDIF container itself
  (zlib, bzip2, LZMA, ADC blocks) and uses 7‑Zip only to read the APFS/HFS+ volume inside, so
  modern LZMA-compressed APFS images work even with older 7‑Zip builds. If a DMG contains a
  `.pkg`, mactowin unpacks that too.

## Limitations

- **Compiled macOS GUI code can't be converted.** That covers native Cocoa/Swift apps, Unity IL2CPP,
  Flutter, Qt, Tauri and so on. (Compiled *command-line* programs can run under `mactowin run`.) `mactowin analyze` tells you which kind of app you have. On
  Windows it also searches `winget` for an official Windows version.
- **macOS-only features stop working.** If the app's own code calls macOS-only things
  (AppleScript, the `osascript` CLI, PyObjC, Mac paths like `~/Library`, mac-only Node
  modules), those calls fail on Windows. mactowin lists the mac-only binaries it finds.
- **Some native addons need manual rebuilding.** If mactowin finds no prebuilt Windows binary
  for an Electron or Node addon, it tells you which one to rebuild (`npx @electron/rebuild`).
- **Godot.** C# (.NET) exports and encrypted packs are detected and refused. Packs whose
  textures were imported only for Apple Silicon (ETC2/ASTC) are flagged.
- **Python.** The embeddable Python doesn't include tkinter. On Windows, mactowin adds Tcl/Tk
  from python.org automatically. On other hosts it warns instead.
- **Auto-updaters** (Sparkle, Squirrel, electron-updater) in the original app won't update the
  converted copy.
- **Code signing.** The output is unsigned. Sign it with `signtool` if you distribute it.

## Legal

mactowin only repackages what's already in the app and downloads official runtimes from their
publishers. Converting an app doesn't change its license. Only convert and redistribute
software you're allowed to (your own apps, open-source apps under their license terms, or with
the publisher's permission). The bundled runtimes keep their own licenses (Electron/Chromium,
Godot (MIT), LÖVE (zlib), Ren'Py (MIT), OpenJDK (GPLv2+CE), Python (PSF)).

## Development

```bash
git clone https://github.com/AwaisSDev/mactowin && cd mactowin
pip install -e ".[dev]" pefile
pytest                      # fast unit tests (~1 s)
pytest --e2e                # real conversions; runs the .exe natively on Windows or under Wine on Linux
make -C mactowin/launcher   # rebuild the launcher stubs (needs mingw-w64)
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for adding a framework, and
[docs/RESEARCH.md](docs/RESEARCH.md) for the research behind the design.

## License

[MIT](LICENSE) © mactowin contributors

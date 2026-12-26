# MacLayer

**Run macOS apps on Windows, without their source code.**

> **What to expect.** Many Mac apps open and work, but not every one, and all of them are slower than on a Mac: the processor is emulated.
> Every change is tested on real Windows: programs for the terminal, test programs for Apple silicon and Intel made with AppKit, Swift,
> SwiftUI and Metal, and 27 well-known Mac apps, which are downloaded, opened and closed there. **What the apps do beyond that was mostly
> tried on Linux** with an off-screen display, and in part under Wine; sound has not been tried on Windows yet. Reports are welcome.
>
> MacLayer was called *mactowin* until December 2026.

MacLayer does three things:

1. **Runs compiled Mac programs as they are** (`maclayer run`, `maclayer wrap`): command-line tools, and apps made with AppKit or SwiftUI,
   for Apple silicon or Intel. It emulates the processor and answers the program's calls into macOS with its own implementation.
   No virtual machine, no WSL, no macOS files. The idea is that of [Wine](https://www.winehq.org), in the other direction.
2. **Converts apps built on cross-platform runtimes** (`maclayer convert`): Electron, NW.js, Godot, LÖVE, Ren'Py, Java, Python. The app's
   own code and assets are kept, and the macOS runtime is exchanged for the official Windows build of the same version. The result is a
   normal Windows app at full speed.
3. **Ports SwiftUI source code** (`maclayer port`): builds a native Windows app from the source of a Mac app.

**On Windows, without installing anything:** download `maclayer-...-win-x64.zip` from the
[releases](https://github.com/AwaisSDev/MacLayer/releases), unpack it, and drop a Mac app on `maclayer.exe`, or double-click it and type the
name of an app. For `.dmg` files, [7-Zip](https://www.7-zip.org) has to be there. In a terminal, or with Python:

```bash
pip install "maclayer[run] @ git+https://github.com/AwaisSDev/MacLayer"

maclayer run brew:figlet -f slant Hello      # a Mac program from Homebrew
maclayer run SomeApp.app                     # an app: opens its windows (or its .dmg, .zip or .pkg as downloaded)
maclayer run cask:hex-fiend                  # an app by its name in Homebrew's catalogue: downloaded from its maker and opened
maclayer wrap SomeApp.app -o out             # out/SomeApp-win-x64/SomeApp.exe, to copy to any PC
maclayer analyze SomeApp.dmg                 # what kind of app is it, and what can be done with it?
maclayer convert "Some Game.dmg"             # an Electron, Godot, Java... app as a native Windows app
```

## What can be converted

| Framework | What MacLayer does | Status |
|---|---|---|
| **Electron** (VS Code-style apps, most "desktop web apps") | Reuses `app.asar`/`app/` with the official `electron-vX-win32` runtime. **Native Node addons** (`.node`) are swapped for Windows builds from npm prebuilds, napi‑rs platform packages, prebuild‑install or node‑pre‑gyp releases | ✅ tested end-to-end |
| **NW.js** | Reuses `app.nw` with the matching `nwjs-vX-win` runtime (the version is resolved from the bundled Chromium version) | ✅ tested end-to-end |
| **Godot 3 / 4** | Reuses the `.pck` with the official Windows export template of the same version. It fetches only that ~30 MB file out of the 1 GB templates archive using HTTP range requests | ✅ tested end-to-end |
| **LÖVE (love2d)** | Fuses the `.love` with the official Windows `love.exe` | ✅ tested end-to-end |
| **Ren'Py** | Reuses `game/` and `renpy/` with the Windows runtime pulled from the matching SDK (about 16 MB, fetched with range requests) | ✅ tested end-to-end |
| **Java** (jpackage, appbundler, Apple's JavaApplicationStub, libGDX packr, plain jars) | Copies the jars and bundles a Windows JRE (Eclipse Temurin, or Azul Zulu FX for JavaFX apps) plus a native launcher `.exe`. Drops macOS-only JVM flags. Swaps LWJGL/JavaFX `natives-macos` jars for their Windows versions from Maven Central | ✅ tested end-to-end |
| **Python** (py2app, PyInstaller) | Reuses the app's bytecode with the official Windows *embeddable* Python of the same minor version. Compiled extension modules are replaced with Windows wheels from PyPI, using the app's own package version where it can be found | ✅ tested end-to-end |
| Unity, Flutter, Qt, Tauri, .NET/Xamarin, wxWidgets, SDL | Detected and explained. These ship machine code compiled for macOS. They can be tried with `maclayer run`, but none has been tested | ℹ️ analysis only |
| Native Swift / Objective‑C / C++ apps (AppKit, SwiftUI) | **`maclayer run` / `maclayer wrap` run the compiled app** under emulation (see below). With the source of a SwiftUI app, `maclayer port` builds a native one | 🧪 in development |
| Compiled macOS **command-line** programs (Apple silicon and Intel), e.g. Homebrew bottles | **`maclayer run` / `maclayer wrap` run the original binary**, no source needed: a CPU emulator plus a stand-in for macOS's system library (see below) | 🧪 experimental |

"Tested end-to-end" means the test suite builds a Mac-style bundle, converts it, then **runs the
resulting `.exe` on Windows** (or Wine) and checks the program's output. For example, an
Electron app with a real macOS `better-sqlite3` binary comes out running SQLite on Windows.

## Compiled macOS programs: `maclayer run` and `maclayer wrap`

MacLayer runs the **original macOS binary**, for Apple silicon or Intel, on Windows (or Linux). It loads the Mach-O file itself, executes its code with the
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
pip install "maclayer[run] @ git+https://github.com/AwaisSDev/MacLayer"

maclayer run brew:figlet -f slant Hello      # any Homebrew formula: fetches the arm64 bottle
maclayer run --mac-arch x86_64 brew:jq .    # the Intel build instead (also for universal programs)
maclayer run ./some-mac-tool --help          # a Mach-O file, .app, bottle .tar.gz or keg
maclayer wrap brew:jq -o out                 # out/jq-win-x64/jq.exe + everything it needs
```

### Compiled AppKit apps

Compiled Objective-C AppKit apps run too, on native Windows windows. MacLayer includes an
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
  macOS, shipped with MacLayer). The pieces macOS adds around it (the ObjectiveC overlay, the Swift
  layer of Foundation with String/Array/Dictionary/Set/number/NSError bridging, the CoreGraphics overlay
  with `CGFloat`) are MacLayer's own, compiled from Swift source with Apple's symbol names (see
  `tools/macrun-swift`). Swift AppKit apps work: `NSView` subclasses, `NSApplicationDelegate`,
  `#selector` actions, Auto Layout anchors.
  CryptoKit (built from Apple's open swift-crypto, Apache 2.0) and Network's basic types are there too.
- **SwiftUI**: programs built with it run on MacLayer's own build of [OpenSwiftUI](https://github.com/OpenSwiftUIProject/OpenSwiftUI) (MIT)
  with many additions: controls, lists, tables, split views, sheets, menus, toolbars, animation, drawing. Combine is there too.
- **CoreGraphics and CoreText**: `CGContext` drawing (paths, curves, arcs, transforms, colors,
  save/restore), `CGPath`, geometry, and text layout with `CTFont`, `CTLine` and `CTFramesetter`.
- **Core Data**: models (`.momd` or made in code), contexts, relationships, fetching, stores in SQLite as Apple lays them out.
- **Core Animation**: layers of every kind in windows, layer trees of views, animations with their timing, transactions.
- **Sound, web views, services**: audio playback, `WKWebView` for simple pages (HTML text without scripts: there is no browser engine),
  notifications, preferences, the keychain (protected by Windows; elsewhere it is forgotten when the program ends), undo, services between threads and programs.
- **At home on Windows**: status items go into the notification area, "Start at login" works for real, the pointer and tool tips are Windows' own,
  files have owners, permissions and times as Unix programs expect them, and dialogs for files are those of Windows.
- **Metal**: a program's Metal calls run on Vulkan through
  [metal2vulkan](https://github.com/steelbrain/metal2vulkan), which compiles the program's own
  `.metallib` shaders (Apple's AIR) to Vulkan pipelines, on any Vulkan 1.3 GPU or Mesa's CPU driver.
  Buffers, textures, compute, render passes (depth, stencil, blending, multisampling), copies, `CAMetalLayer`,
  `MTKView` and display links work; compiling Metal source at run time, ray tracing and mesh shaders do not. The Metal library (`tools/macrun-metal`) is
  LGPL-3.0, from metal2vulkan's licence; MacLayer loads it separately and runs without it.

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
maclayer run MyApp.app            # opens its windows
maclayer run cask:itsycal         # https://formulae.brew.sh/cask/ has the names; .dmg files need 7-Zip
maclayer wrap MyApp.app -o out    # out/MyApp-win-x64/MyApp.exe, a windowed Windows app
```

#### Real apps

These are the unmodified apps as their makers publish them. Each one was used for what it is for, not only
opened (on Linux, off-screen: see the note below):

| App | What was done with it |
|---|---|
| [cmux](https://github.com/manaflow-ai/cmux) (SwiftUI, Metal) | a terminal with a shell, workspaces, tabs, splits, its command palette, settings and browser pane |
| [iTerm2](https://iterm2.com) (Metal) | a terminal session with a shell |
| [Rectangle](https://rectangleapp.com) 2 (SwiftUI) | its settings windows |
| [Sequel Ace](https://sequel-ace.com) | its connection window and settings; no database was connected yet |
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
| [SwiftBar](https://swiftbar.app) | runs a plugin and shows what it says in the menu bar |

These are newer here. They open and show their first windows or settings correctly; most were not used beyond that:
[AltTab](https://alt-tab.app), [Pearcleaner](https://itsalin.com/appInfo/?id=pearcleaner), [Ice](https://icemenubar.app),
[Stats](https://github.com/exelban/stats), [Hidden Bar](https://github.com/consolelabs/hidden), [LinearMouse](https://linearmouse.org),
[MonitorControl](https://github.com/MonitorControl/MonitorControl), [The Unarchiver](https://theunarchiver.com),
[Latest](https://max.codes/latest). What an app wants to do to macOS itself (hide the menu bar's icons, switch between other apps' windows,
dim a display) mostly has nothing to act on here.

Programs for Intel processors run the same way. Universal apps use their Apple silicon code unless `--mac-arch x86_64`
says otherwise. The emulated Intel processor has SSE4.2 but no AVX.

They were used with MacLayer's own off-screen display on Linux, and part of the Windows side (dialogs, hot keys, the
tray, fonts, printing) under Wine. On real Windows the [Real Mac apps on Windows](.github/workflows/real-apps.yml) workflow downloads each
of them, opens it, looks for its windows or its icon in the notification area, and quits it. More than that has not been tried there yet:
please report what you find.

#### What does not work yet

- Emulation is slow: a large app like cmux needs about 40 seconds to start, and everything takes longer than on a Mac.
- Memory: strings, arrays and other plain values are given back, and so are Swift's own objects. Objects of an app's own
  Objective-C classes are not, so an app that is open for days grows, and what it does in `dealloc` does not happen.
- Web pages with scripts or elaborate layout, video, microphone and camera, MIDI, AppleScript beyond dialogs and notifications.
- Metal: compiling shader source at run time, ray tracing, mesh shaders.
- SwiftUI: documents (`DocumentGroup`), some effects of symbols, and other rarely used parts.
- iCloud, Apple's app store and purchases, sign-in with Apple, system extensions, kernel extensions. 32-bit (i386) programs.

When an app with windows asks for something MacLayer lacks, it goes on without it, and a message says what it was: something in the app may
then not work. A command-line tool stops instead, since a wrong result is worse than none. `MACLAYER_LENIENT=1` or `=0` decides for both.
All settings: [docs/SETTINGS.md](docs/SETTINGS.md).
`MACLAYER_LOG=1` shows what the program writes to the system log. Programs that an app starts in the background end with it
(`MACLAYER_KEEP=1`: they stay, as on a Mac).

Metal needs a graphics driver with Vulkan 1.3 (those of the last years by AMD, Intel and NVIDIA have it). `MACLAYER_METAL=0` tells an app
that there is no Metal: most then draw in another way.

`maclayer wrap` makes a folder you can copy to any PC. It holds the program and its libraries,
the embeddable Python, Unicorn and a small native `.exe` launcher. Nothing needs to be installed.

Verified on Windows by the `macOS programs on Windows` workflow (real Homebrew bottles for Apple silicon, on every change):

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
than native code: a Rust tool that is instant on a Mac takes about a second. Unicorn is under the GPL version 2;
`maclayer wrap` bundles it, and its licence applies to the folders it makes (see [License](#license)).

## Native Swift apps: port the source with `maclayer port`

Emulation costs speed. **Swift itself compiles for Windows**; what Windows lacks is Apple's frameworks. If you have the app's **source code**
(your own app, or an open-source one), `maclayer port` builds it as a native Windows app:

```bash
maclayer port ./MyMacApp --build                     # Xcode project folder
maclayer port https://github.com/someone/app --build  # or a git URL
```

How it works:

1. It finds the app target (the `@main … : App` type), skips tests, extensions and Xcode
   previews, and picks up Swift Package dependencies from the `.xcodeproj`.
2. It rewrites only the Apple framework imports (`SwiftUI`, `AppKit`, `Combine`, `os`,
   `UniformTypeIdentifiers`) to point at MacLayer's **compatibility runtime**. The app's own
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
workflow). Each app was built from macOS SwiftUI source with `maclayer port --build`, and each is a
native WinUI 3 window with the app's own icon. Both open by double-click or from a terminal. On first
start the bundled installer adds Microsoft's Windows App Runtime if it's missing.

| Sample app `tests/swift_fixtures/MacNotes` | Real open-source app [CapyTimer](https://github.com/andev0x/CapyTimer), unchanged source |
|---|---|
| ![MacNotes on Windows](docs/images/macnotes-on-windows.png) | ![CapyTimer on Windows](docs/images/capytimer-on-windows.png) |

Download the Windows builds from the
[swift-port-preview release](https://github.com/AwaisSDev/MacLayer/releases/tag/swift-port-preview),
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

## Roadmap

| Milestone | Scope | Status | On real Windows |
|---|---|---|---|
| v0.1 | Mach-O loader, libSystem, threads, sockets, Objective-C runtime, first AppKit app | ✅ | ✅ |
| v0.2 | nibs and storyboards, libc++/libc++abi/libunwind, Auto Layout | ✅ | ✅ |
| v0.3 | Swift runtime, CoreGraphics and CoreText | ✅ | ✅ |
| v0.4 | ten real, unmodified third-party macOS GUI apps | ✅ now 27 | ✅ opened and closed |
| v0.5 | Intel (x86-64) binaries: command-line programs, Swift, GUI apps | ✅ | ✅ test programs |
| v1.0 | Metal, audio, SwiftUI, memory that is given back, more system services | ✅ | ✅ test programs (Metal on Mesa's CPU driver) and 27 real apps; sound: not tried yet |

Next: apps made with SwiftData and App Intents, functions that are new in macOS 26, a faster start of large apps, web pages with scripts.
What changed is in the [CHANGELOG](CHANGELOG.md).

## Install

**Windows:** the `.zip` from the [releases](https://github.com/AwaisSDev/MacLayer/releases) has everything in it, Python too. Unpack it anywhere.
It is not signed, so Windows may warn at the first start: "More info", then "Run anyway".

Otherwise, MacLayer needs Python 3.9+ and has **no required dependencies**.

```bash
pip install git+https://github.com/AwaisSDev/MacLayer                     # convert, port, analyze
pip install "maclayer[run] @ git+https://github.com/AwaisSDev/MacLayer"   # and run, wrap (installs Unicorn, GPL-2.0)
```

On Windows, install Python from [python.org](https://www.python.org/downloads/windows/) (64-bit) first.

Optional extras:
- **7‑Zip** is needed for `.dmg` input. It handles HFS+ and APFS images. Get it from [7-zip.org](https://www.7-zip.org/), or install `p7zip`/`7zip` on Linux.
- **Inno Setup** lets `--installer` compile a `setup.exe` ([jrsoftware.org](https://jrsoftware.org/isinfo.php)).
- **Pillow** (`pip install maclayer[icons]`) decodes JPEG‑2000 icons and resizes icons faster.
- **Unicorn** (`pip install maclayer[run]`) is needed for `maclayer run`, which executes compiled macOS programs.
  The same extra brings Pillow (images), kiwisolver (Auto Layout) and pypdfium2 (PDF pages and icons).

Run `maclayer doctor` to see what's available. MacLayer itself runs on Windows, macOS and
Linux. The converted apps are Windows programs.

## Usage

```bash
# Will it convert? Which framework, which version, which problems?
maclayer analyze MyApp.dmg
maclayer analyze /Applications/MyApp.app --json

# Convert (default output folder: ./maclayer-out)
maclayer convert MyApp.dmg
maclayer convert MyApp.app -o dist --arch arm64        # Windows on ARM
maclayer convert MyApp.zip --installer                 # also build setup.exe (Inno Setup)
maclayer convert MyApp.app --verify                    # launch the result briefly as a smoke test

# Port a SwiftUI app's source code to a native Windows app (needs the Swift toolchain)
maclayer port ./MySwiftUIApp --build

# Other commands
maclayer frameworks       # supported frameworks and methods
maclayer cache            # where downloaded runtimes are cached (maclayer cache clear)
maclayer-gui              # simple graphical front-end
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
maclayer-out/
├── MyApp-win-x64/                 # the Windows app: copy anywhere and run MyApp.exe
│   ├── MyApp.exe                  # branded: icon from the .icns, version info from Info.plist
│   ├── ...runtime files...
│   └── MACLAYER.txt               # what was done, warnings, notes
├── MyApp-win-x64.zip              # portable zip
├── MyApp-win-x64.iss              # Inno Setup script (Start menu entry, desktop icon, uninstaller)
├── MyApp.ico
└── MyApp-maclayer-report.json     # full analysis + conversion log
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

- **No Wine, rcedit or Resource Hacker needed.** MacLayer has a pure-Python PE resource editor
  (`maclayer/pe.py`). It rewrites the icon group, `VS_VERSIONINFO` and custom data of Windows
  executables on any OS, removes the now-invalid Authenticode signature and recomputes the PE
  checksum. The test suite cross-checks its output with `pefile`.
- **Launcher.** Java and Python apps get a 21 KB native launcher
  (`maclayer/launcher/launcher.c`, MIT). It reads its command line from an embedded resource, so
  the app starts from a real `.exe` with the app's icon instead of a `.bat` file.
- **Range downloads.** For Godot templates (1 GB archive) and the Ren'Py SDK (150 MB),
  MacLayer reads the remote zip's central directory and downloads only the files it needs.
- **Verified downloads.** It uses SHA‑256 lists for Electron and NW.js, the Adoptium/Azul API
  checksums for JREs, npm `integrity` for npm packages and PyPI digests for wheels.
- **Input formats.** `.app` folders, `.zip`, `.tar.*`, `.dmg` and flat `.pkg` installers
  (built-in xar + cpio + pbzx reader). For DMGs, MacLayer decodes the UDIF container itself
  (zlib, bzip2, LZMA, ADC blocks) and uses 7‑Zip only to read the APFS/HFS+ volume inside, so
  modern LZMA-compressed APFS images work even with older 7‑Zip builds. If a DMG contains a
  `.pkg`, MacLayer unpacks that too.

## Limitations

- **Compiled macOS code can't be converted, only emulated.** That covers native Cocoa/Swift apps, Unity IL2CPP,
  Flutter, Qt, Tauri and so on: see `maclayer run`. `maclayer analyze` tells you which kind of app you have. On
  Windows it also searches `winget` for an official Windows version.
- **macOS-only features stop working.** If the app's own code calls macOS-only things
  (AppleScript, the `osascript` CLI, PyObjC, Mac paths like `~/Library`, mac-only Node
  modules), those calls fail on Windows. MacLayer lists the mac-only binaries it finds.
- **Some native addons need manual rebuilding.** If MacLayer finds no prebuilt Windows binary
  for an Electron or Node addon, it tells you which one to rebuild (`npx @electron/rebuild`).
- **Godot.** C# (.NET) exports and encrypted packs are detected and refused. Packs whose
  textures were imported only for Apple Silicon (ETC2/ASTC) are flagged.
- **Python.** The embeddable Python doesn't include tkinter. On Windows, MacLayer adds Tcl/Tk
  from python.org automatically. On other hosts it warns instead.
- **Auto-updaters** (Sparkle, Squirrel, electron-updater) in the original app won't update the
  converted copy.
- **Code signing.** The output is unsigned. Sign it with `signtool` if you distribute it.

## Legal

MacLayer only repackages what's already in the app and downloads official runtimes from their
publishers. Converting an app doesn't change its license. Only convert and redistribute
software you're allowed to (your own apps, open-source apps under their license terms, or with
the publisher's permission). The bundled runtimes keep their own licenses (Electron/Chromium,
Godot (MIT), LÖVE (zlib), Ren'Py (MIT), OpenJDK (GPLv2+CE), Python (PSF)).

## Development

```bash
git clone https://github.com/AwaisSDev/MacLayer && cd maclayer
pip install -e ".[dev]" pefile
pytest                      # fast unit tests (~1 s)
pytest --e2e                # real conversions; runs the .exe natively on Windows or under Wine on Linux
make -C maclayer/launcher   # rebuild the launcher stubs (needs mingw-w64)
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for adding a framework, and
[docs/RESEARCH.md](docs/RESEARCH.md) for the research behind the design.

## License

[MIT](LICENSE) © MacLayer contributors

MacLayer contains and builds on other people's open-source work, each under its own licence: see
[maclayer/macrun/NOTICES.md](maclayer/macrun/NOTICES.md). Two to know about:

- **[Unicorn](https://www.unicorn-engine.org), the CPU emulator behind `maclayer run`, is under the GNU GPL version 2.** It is not part of
  this repository or package; `pip install "maclayer[run]"` installs it separately. The download for Windows contains it with its
  source code. Folders made by `maclayer wrap` contain it, too, so passing those on is subject to the GPL 2.
- The Metal library is under the LGPL 3.0, from [metal2vulkan](https://github.com/steelbrain/metal2vulkan). It is a separate file that
  is only loaded when a program uses Metal; everything else works without it.

MacLayer is not connected with Apple. macOS, AppKit, SwiftUI and Metal are Apple's trademarks.

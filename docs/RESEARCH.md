# Research: how can a Mac app become a Windows app?

> This is the survey from before mactowin was written. It has not been kept up to date: mactowin has since become able to run compiled
> AppKit and SwiftUI apps under emulation, which the survey sets aside. The [README](../README.md) says what works now.

This is the survey behind mactowin's design: what exists today, what people do, and why
mactowin uses *runtime transplanting*.

## 1. The problem

A macOS `.app` is a folder. `Contents/MacOS/<exe>` is a Mach‑O binary that links against
Apple frameworks (AppKit, Foundation, Metal, CoreAudio, ...) and the Objective‑C/Swift runtimes.
Windows can't load Mach‑O files, and none of those frameworks exist on Windows. Converting the
*binary* would mean re-implementing a large part of macOS on Windows.

What an app actually contains varies a lot, though:

| Kind of app | What's inside `Contents/` | Portable part |
|---|---|---|
| Electron | Electron runtime + `Resources/app.asar` | JavaScript/HTML/CSS in the asar |
| NW.js | NW.js runtime + `Resources/app.nw` | JavaScript/HTML in app.nw |
| Godot game | Godot engine binary + `Resources/<game>.pck` | the .pck data pack (scenes, scripts, assets) |
| LÖVE game | love.framework + `Resources/<game>.love` | the .love zip (Lua + assets) |
| Ren'Py game | Python runtime + `Resources/autorun/{game,renpy}` | game scripts, the Ren'Py engine (pure Python) |
| Java app | JVM runtime + jars | the jars (bytecode) |
| Python app | Python.framework + bytecode | .pyc bytecode (same minor version) |
| Unity (Mono) | UnityPlayer + `Data/Managed/*.dll` + assets | C# IL, *but* the player is version-locked and not freely downloadable |
| Unity (IL2CPP), Flutter, Qt, Tauri, Swift, ObjC, C++ | Mach‑O machine code | none |

For every row with a portable part, the publisher of the runtime also ships an **official
Windows build of the same runtime version**. Putting the two together gives a working Windows
app with no emulation at all.

## 2. Approaches people use today

### 2.1 Compatibility layers (the "reverse Wine")
- **Darling** is the main open-source macOS compatibility layer. It runs on **Linux**, and its
  site lists WSL2 as a supported host. Command-line programs work best. Support for graphical
  apps is described as *"basic and experimental"*. In 2026 the project started using AI-assisted
  development to speed up compatibility work.
  ([darlinghq.org](https://www.darlinghq.org/),
  [Wikipedia](https://en.wikipedia.org/wiki/Darling_(software)),
  [Linuxiac](https://linuxiac.com/darling-turns-to-ai-to-accelerate-macos-compatibility-on-linux/))
- There is **no native-Windows equivalent**. On Windows the only path is Darling inside WSL2,
  shown through WSLg. Microsoft notes that WSLg is not meant to provide a full desktop
  experience. ([Microsoft Learn](https://learn.microsoft.com/en-us/windows/wsl/tutorials/gui-apps))
- **Verdict:** useful for CLI tools on Linux. Not a way to give Windows users a normal app today.

### 2.2 Virtual machines
Running macOS in a VM on non-Apple hardware (OSX-KVM, "Hackintosh" VMs) breaks Apple's
software licence and needs a full macOS install. That isn't conversion. **Rejected.**

### 2.3 Binary translation / recompilation
Translating Mach‑O x86_64/arm64 code to PE is the easy part. The hard part is the API surface
(AppKit, Core Animation, Metal, ...). Earlier attempts at re-implementing Cocoa, such as GNUstep,
Cocotron and Apportable, all needed the **source code** and still covered only part of the API.
**Rejected** for binary conversion.

### 2.4 Existing "Mac → Windows" converters
- **toexe** is the closest existing tool. It's a macOS-only terminal tool that checks whether a
  `.app` can be ported. It repackages **Electron** apps and wraps simple **Java** apps (the
  user has to install Java), and it refuses Swift, Qt, Flutter and Tauri apps. Its README says
  the Windows output hasn't been tested on Windows. It doesn't handle native Node addons, Godot,
  LÖVE, Ren'Py, NW.js or Python, and doesn't bundle a JRE.
  ([github.com/tommfr38/toexe](https://github.com/tommfr38/toexe))
- **Nativefier** and similar tools turn a *website* into an Electron app. That's a different
  problem. ([github.com/nativefier/nativefier](https://github.com/nativefier/nativefier))
- "Single exe" packers (Appacker, Single-Exe) bundle Windows files and don't read Mac bundles.

### 2.5 Manual framework-specific porting (what developers do by hand)
- **Electron:** unpack `app.asar` and repackage it with Electron Forge/Packager for `win32`.
  Write-ups warn that *"there may be additional fiddling with native binaries"*.
  ([dev.to](https://dev.to/jswhisperer/cross-compile-a-distributed-electron-app-3nfk))
  Native modules have to be rebuilt or fetched for Windows.
- **Godot:** the `.pck` is a resource pack with no executable, and the same pack can be run by
  different Godot executables. Each platform needs the export template for the engine version.
  ([Godot docs: Exporting projects](https://docs.godotengine.org/en/stable/tutorials/export/exporting_projects.html))
- **LÖVE:** a `.love` file is a zip. A Windows build is made by concatenating the official
  `love.exe` with the `.love` (`copy /b love.exe+game.love game.exe`).
  ([love2d wiki: Game Distribution](https://love2d.org/wiki/Game_Distribution))
- **Unity:** players are built per platform. A Windows player for a Mac build has to come from the
  same Unity editor version with the Windows build module, which isn't available as a
  standalone download. ([Unity manual](https://docs.unity3d.com/Manual/macos-building.html))

## 3. Brainstorm: options considered for mactowin

| Option | Coverage | Result quality for Windows users | Feasibility | Decision |
|---|---|---|---|---|
| Bundle Darling + WSL2 launcher | in theory every app | poor (needs WSL2, Linux GUI, experimental) | high effort, fragile | ✗ documented as an alternative only |
| macOS VM wrapper | every app | poor, licence violation | – | ✗ |
| Binary translation | every app | – | not realistic | ✗ |
| **Runtime transplanting** | apps built on cross-platform runtimes (a large share of indie games and "desktop web" apps) | **native Windows apps, same performance as an official port** | high | ✅ **chosen** |
| Analysis + guidance for the rest | everything else | explains why, gives the realistic next step | easy | ✅ included |

Runtime transplanting needs, per framework:
1. **Detection** that is reliable and cheap: Info.plist, framework folders, Mach‑O load
   commands (`LC_LOAD_DYLIB`), magic numbers (`GDPC`, `MEI\014\013\012\013\016`), `release` files.
2. **The exact runtime version**: Electron Framework's `CFBundleVersion`, the Godot PCK header
   (major.minor.patch) plus the engine's version string, the LÖVE framework version, the
   Ren'Py `vc_version.py`, the Java `release` file or class-file major versions, the
   PyInstaller cookie (`pyvers`), and for NW.js the Chromium version mapped to the NW.js
   version through `nwjs.io/versions.json`.
3. **The official Windows runtime** for that version, verified and cached.
4. **Replacement of macOS-only pieces** inside the payload:
   - Node addons (`.node`). In order, mactowin tries: prebuilds already in the package, napi-rs
     style `pkg-darwin-arm64` → `pkg-win32-x64-msvc` platform packages, `prebuilds/win32-x64`
     inside the npm tarball, node-pre-gyp `binary` templates, and prebuild-install GitHub assets
     (`<name>-v<ver>-electron-v<ABI>-win32-x64.tar.gz`, with the ABI from the `node-abi`
     registry).
   - Java natives: `*-natives-macos*.jar` → `*-natives-windows.jar` and OpenJFX `mac` →
     `win` classifiers, from Maven Central.
   - Python extension modules: a Windows wheel from PyPI, preferring the version recorded in
     `*.dist-info`, then a version string found in the package's bytecode, then the latest
     release.
   - macOS-only JVM flags (`-XstartOnFirstThread`, `-Xdock:*`) are dropped.
5. **Windows polish**: an `.exe` with the converted icon and version info, a portable zip, and
   an installer.

## 4. Things learned while building it

- **Icons and version info can be set without Windows tools.** Rebuilding `.rsrc` in Python
  (adding a section, or replacing it in place when it is last) is enough to brand Electron,
  Godot, LÖVE and Ren'Py executables from Linux or macOS.
- **Only part of a large archive is needed.** GitHub release assets support HTTP range
  requests, so a Godot conversion downloads about 29 MB of a 1,073 MB archive.
- **Bytecode is portable for the same minor version.** PyInstaller's PYZ table of contents can
  be read without running app code. The code objects are written out as `.pyc` files for the
  Windows interpreter of the same version.
- **Electron's ASAR format** keeps file offsets relative to the data block, so the header can
  be rewritten to register new unpacked native binaries without repacking the data.
- **Godot packs exported only for Apple Silicon** may contain ETC2/ASTC textures that Windows
  GPUs can't use. mactowin reads the pack's file table and warns about this.

## 5. Validation

The end-to-end suite (`pytest --e2e`) builds Mac-style bundles, converts them with real
downloaded runtimes, and **runs the resulting Windows programs**. It runs them natively on the
Windows CI runner, and under Wine on Linux during development. The checks:

| Test | The converted Windows app reported |
|---|---|
| Electron 33 | `platform=win32 electron=33.2.0 name=Hello Electron` |
| Electron + real macOS `better-sqlite3` binary | ran SQLite queries after the addon was swapped automatically |
| NW.js 0.94 | `nw=0.94.0 win32` |
| LÖVE 11.5 | `11.5 Windows fused=true` |
| Godot 4.3 (real .pck) | `godot=4.3-stable (official) os=Windows` |
| Java (jpackage layout, Temurin 17 JRE) | JVM options and arguments carried over, `-XstartOnFirstThread` removed |
| PyInstaller app with a C extension | the msgpack C extension came from a Windows wheel at the app's own version (1.1.0) |
| py2app app | ran bytecode from the app's zip on Windows embeddable Python |
| Ren'Py 8.3.4 ("The Question") | the game compiled on the Windows runtime, and the log shows Windows |

## 6. Part 2: native Swift apps

Runtime transplanting can't help apps that are compiled Swift/Objective-C. We tested that
against a real case, **cmux** (`cmux-macos-arm64.dmg`):

- **It's native.** mactowin's own analysis shows a SwiftUI/AppKit app built only for
  arm64. It links Metal, AppKit, SwiftUI and about 30 other Apple frameworks.
- **Binary routes are closed.** Darling (the macOS compatibility layer) has only
  experimental AppKit support, and its work on running arm64 apps on x86-64 machines is
  still a "long shot" ([Darling Q4 2026 update](https://blog.darlinghq.org/2026/11/08/development-update-q4-2026/)).
- **Running macOS in a VM doesn't solve it either.** WSM, the new "Windows Subsystem for
  macOS", runs real macOS in a hidden VM. But on PCs it can only run x86_64 or Universal apps,
  because nothing translates arm64-only binaries on x86. It also needs a macOS image from
  Apple's servers ([The Register](https://www.theregister.com/a/5315676),
  [akitaonrails](https://akitaonrails.com/en/2026/12/03/running-macos-apps-on-windows-and-linux/)).

**Key insight: the language isn't the obstacle.** Swift has an official Windows toolchain. The
missing piece is Apple's frameworks, so a new language or compiler would not help. Re-hosting
those frameworks does. Options we looked at:

| Option | Status (Dec 2026) |
|---|---|
| OpenSwiftUI (API-compatible SwiftUI) | early, "Windows: not supported yet" |
| SwiftCrossUI (SwiftUI-like, MIT) | v0.11, native **WinUI 3** backend, plus GTK, AppKit, UIKit, Android |
| swift-winrt / WinUI 3 directly | works (The Browser Company), but means a full UI rewrite |

`mactowin port` builds on SwiftCrossUI and adds a compatibility runtime. Its modules play
the roles of SwiftUI, AppKit, Combine and os, so unchanged sources compile. Things we learned:

- **Shim modules must not reuse Apple's names.** A module literally named `SwiftUI` or `os`
  gets picked up by third-party packages that test `canImport(os)` and expect Apple's API.
  The runtime uses unique module names, and the porter rewrites imports, `canImport()` checks
  and qualified names.
- **API gaps are mostly mechanical.** SwiftUI's tag-based `Picker` became a selectable option
  that reports back to the picker through the environment. `@EnvironmentObject` became a
  `DynamicProperty` reading SwiftCrossUI's type-keyed environment. `.id()` switches between two
  branches of a conditional, which forces fresh view state.
- **A real app ported with zero source changes.** [CapyTimer](https://github.com/andev0x/CapyTimer)
  (MIT) is a menu-bar Pomodoro app with a todo list, notes, sound alerts, local notifications
  and a Sparkle updater. It needed new runtime pieces:
  - `AVAudioPlayer`, played through Windows MCI
  - `UserNotifications`, shown as Windows toasts through the notification area
  - a no-op Sparkle stand-in
  - polling key-value observing
  - `MenuBarExtra` as a window, `CommandGroup`, `NSAlert` as a message box
  - shape APIs, and `TextField(onCommit:)` rewritten to `.onSubmit`

  With those, it compiles unchanged, and its timer, buttons and editors run.
- **Real apps split cleanly.** The SwiftUI layer ports. Custom AppKit views and macOS system
  services don't. On the open-source diff tool Medio (19 files), 9 files compiled unchanged.
  The rest were `NSTextView` subclasses, `NSViewRepresentable` bridges and `CFPreferences`
  code, which the porter now lists file by file with replacement advice.

### Windows validation of `mactowin port`

The `Swift port (Windows)` workflow builds both apps with Swift 6.4.3 on `windows-latest`. Each run
installs the Windows App Runtime the way an end user's first launch would, and passes only if the
app opens a window. Problems found and fixed on the way:

| Problem on Windows | Fix |
|---|---|
| SwiftPM's new build engine compiled SwiftCrossUI's GTK helpers despite `.when(platforms: [.linux])` | The manifest names only the host's backend, and the build sets `SCUI_DEFAULT_BACKEND` |
| WinUI 3 needs Microsoft's Windows App Runtime; without it the app waited on an install prompt | The matching `WindowsAppRuntimeInstaller.exe` is bundled. SwiftCrossUI's bootstrap runs it on first launch |
| Launching from a terminal crashed with `0xC0000409` | The `Logger` stand-in used `FileHandle.write(_:)`, which traps when a GUI app has no valid stderr. It now uses `write(contentsOf:)` with `try?` |
| `swift-java` (SwiftCrossUI's Android backend) uses symlinks that Git on Windows doesn't create | mactowin builds against a pinned SwiftCrossUI checkout with the Android backend disabled |
| WinUI's default sidebar was so narrow that labels wrapped letter by letter | `navigationSplitViewColumnWidth` now sets the column's minimum width |

A fast `Windows startup debug` workflow reuses the released build to test launches in about 2 minutes
instead of about 40 for a rebuild. It covers four cases: a first launch with no runtime, double-click,
a terminal launch without output redirection, and a console launch.

## 7. Part 3: running compiled macOS programs without source

The question "can a compiled Mac binary run on Windows?" splits by what the binary needs. A GUI
app needs AppKit, Metal, CoreText and the Objective‑C runtime. Rebuilding those is what Darling
has worked on for over a decade. A **command-line program** needs much less: a CPU that runs its
arm64 code, a loader for its Mach-O file and libraries, and the C-level system interface
(libSystem). That much is buildable, so `mactowin run` does it.

### Design

| Piece | Choice | Why |
|---|---|---|
| CPU | [Unicorn](https://www.unicorn-engine.org) (QEMU's TCG as a library), "max" CPU model | Has a pip wheel for every OS. The max model adds the ARMv8.1+ instructions (LSE atomics such as `CAS`/`LDADD`) that Apple Silicon code uses freely |
| Loader | Own Mach-O loader: segments, `LC_DYLD_INFO` bind/rebase opcodes, `LC_DYLD_CHAINED_FIXUPS` (pointer formats 2 and 6), exports trie, TLV descriptors | dyld's job, in about 400 lines of Python |
| libSystem | Two layers. **musl** (MIT) compiled for arm64 macOS with Apple's ABI runs inside the emulator. A **Python** layer answers what needs the OS | Most of libc is portable code; only its edges touch the OS. Real C beats a reimplementation in correctness, and it is faster: a Python call costs microseconds, which is thousands of emulated instructions |
| Calls into Python | Each import resolves to a 4-byte stub (`RET`) with a Unicorn code hook | Lets the host read arguments in x0–x7/d0–d7. Apple's ABI puts variadic arguments on the stack in 8-byte slots, so an Apple `va_list` is just a pointer, and Python can pass one straight to musl's `vsnprintf` |
| Threads | Green threads: own stacks and Unicorn CPU contexts. A blocking call parks the thread and *re-runs the same stub* when woken. Preemption every 200k instructions | Unicorn has one CPU. Retry semantics keep every lock, condition variable, dispatch semaphore and `__ulock` futex a few lines of Python |
| Libraries | Install names (also raw bottles' `@@HOMEBREW_PREFIX@@` placeholders) name the Homebrew formula to fetch. Apple's non-libSystem libraries are replaced by Homebrew builds | No dependency metadata needed; the binary says what it needs |

### Things learned

- **Preemption must never cut a call in half.** Unicorn's wall-clock timeout fired while a Python
  hook was running. The CPU then stopped *before* the stub's `RET`, so the resumed thread ran the
  call a second time with its own return value as the argument (`memcmp(-63, ...)`). It also
  shares one timer between nested `emu_start` calls. Fix: slices are counted in instructions
  (deterministic, no extra cost), and while slicing is armed a hook completes the return itself
  (`PC = LR`). Then a stopped CPU is never inside a call.
- **musl needs adapting to be a macOS libc.** The build changes four things: errno numbers to
  Darwin's (`EILSEQ` is 92, not 84), `long double` to 64-bit, `wchar_t` to signed, and system
  calls to a bridge function. Mach-O has no symbol aliases, so `weak_alias()` becomes linker
  `-alias` options. `compat.c` adds what only macOS has: `_chk` functions, xlocale `_l`
  functions, `__maskrune`, `__sincos_stret`, Darwin's `regex_t` layout, BSD `qsort_r`, and the
  `fnmatch` and `regcomp` flag values that differ from Linux.
- **Effect of the C library:** tokei (Rust, multi-threaded) went from 16.4 s to 1.3 s on a
  58-file tree, Lua from 6.2 s to 3.5 s. jq's regex and string builtins started working.

### Validated programs

Real Homebrew `arm64_sequoia` bottles, run on `windows-latest` by the `macOS programs on
Windows` workflow (directly, and as `.exe` folders made by `mactowin wrap`):

- **C:** GNU hello, figlet, tree, bc, GNU grep/sed, gawk, jq (+ oniguruma), sqlite (+ readline,
  zlib), Lua (+ libedit, ncurses), xz, lz4, zstd.
- **Rust:** fd, tokei, ripgrep (+ pcre2), bat, eza, dust. Several have thread pools.
- **Go:** fzf, yq, hugo, glow. Go's runtime reads its thread-specific slot straight from
  `TPIDRRO_EL0 + 8*key`, so thread-specific data has to live in emulated memory exactly where macOS keeps it.
- **Full-screen terminal programs:** sl, cmatrix. Apple's ncurses is replaced by Homebrew's.
  Darwin's `struct termios` is translated to POSIX termios or Windows console modes, and
  `select`/`poll` report real console readiness.

- **Programs that start programs:** hyperfine, `fd -x` and Python's own launcher, which re-spawns
  `Python.app` with `POSIX_SPAWN_SETEXEC`. A macOS child runs in its own emulator process, and
  pipes are real host pipes.
- **An interpreter:** Homebrew's Python 3.13 for macOS. Its extension modules (`math`, `_sqlite3`,
  `_hashlib` with OpenSSL, `_decimal`...) are loaded with `dlopen` while it runs.

Bugs these real programs found: gnulib's `close_stdout` calls `exit()` from an atexit
handler; sqlite calls through a malloc zone's function pointers; gettext's libintl asks
CoreFoundation for preferred languages; `lseek` on a pipe must set `ESPIPE`, or grep reports a
stale errno; and host errno values must be translated by name. `tests/data/macrun` has small test programs, cross-compiled
on Linux with clang and ld64.lld. They cover threads under any time slice, both fixup formats, and
the Darwin ABI details listed above.

### Not done yet

`fork`, sockets, C++ programs that need Apple's `libc++` (Homebrew's comes only with the whole LLVM bottle), and
exception unwinding (a Rust panic aborts instead of unwinding).


## 8. Part 4: compiled AppKit apps

Running an arbitrary Mac GUI app means rebuilding macOS's userspace on Windows:

| Layer | Needed for | Status in mactowin |
|---|---|---|
| CPU and loader | any binary | ✅ arm64 and x86-64 Mach-O, dyld fixups, `dlopen` |
| libSystem | any binary | ✅ musl plus the Python layer: files, threads, processes, kqueue, terminals, sockets |
| Objective-C runtime | every Cocoa app | ✅ Apple's arm64 and x86-64 ABIs: classes, categories, `objc_msgSend` tail calls, ARC, blocks |
| Foundation | every Cocoa app | 🟡 strings, numbers, collections, notifications, timers, bundles, defaults |
| AppKit | GUI apps | 🟡 windows, views, controls, drawing, menus, alerts → native Win32 |
| nib/storyboard loading | most Xcode-made apps | ❌ next: NSKeyedUnarchiver plus the object graph |
| libc++ and Swift runtime | C++ and Swift apps | ❌ |
| Core Graphics, Core Text, Core Animation, Metal | rich drawing, games | ❌ (Metal would need translation to Direct3D or Vulkan) |
| Core Audio, XPC, launchd, Keychain | services | ❌ |

Reusing existing work is limited by licences. Darling (the macOS compatibility layer for Linux) is
GPL-3.0, Apple's open-source components are APSL, and GNUstep is LGPL, so none of them can go into
MIT-licensed mactowin. Cocotron is MIT, but it is an Objective-C codebase for a different runtime ABI.
mactowin's runtime and frameworks are written from the public API and ABI documentation.

How it works:

- **Classes from both sides.** Compiled classes are read from `__objc_classlist` (class_t,
  class_ro_t, method lists, ivars). Classes implemented in Python get real `class_t` structures in
  emulated memory, so compiled code links against `_OBJC_CLASS_$_NSView`, subclasses it, and
  calls `super`.
- **`objc_msgSend` is a tail call.** The stub finds the method and, for compiled methods, moves the
  program counter straight to it with every argument register untouched, exactly like Apple's assembly.
- **Non-fragile ivars.** If a Python-implemented superclass is larger than the compiler assumed,
  the subclass's ivar offset variables are slid, as Apple's runtime does.
- **The GUI backend** turns the AppKit model into Win32: windows (style mask to caption buttons),
  BUTTON/STATIC/EDIT controls, menus, and child windows for custom views. Their `WM_PAINT` runs
  the app's `drawRect:` with a GDI painter (`NSRectFill`, `NSBezierPath`, text). Clicks arrive as
  `WM_COMMAND` and go to target/action or the responder chain. An offscreen Pillow backend renders
  the same model for tests.

Test app: `tests/data/macrun/appkit/Counter.app`, an ordinary programmatic AppKit app built for
arm64 macOS with clang and ld64.lld. On `windows-latest` CI it is run, clicked through its real
Win32 buttons (`BM_CLICK`), screenshotted, and checked: the dots its `drawRect:` paints must match
the clicks. The same check runs again through the `.exe` made by `mactowin wrap`.

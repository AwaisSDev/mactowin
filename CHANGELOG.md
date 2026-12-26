# Changes

## 1.0 (not released yet)

The first version that is meant for others to use. In short: many Mac apps open and work on Windows without their source code. They are
slow, and not every one works.

**Running compiled Mac programs** (`maclayer run`, `maclayer wrap`)

- Programs for Apple silicon and for Intel: command-line tools (C, C++, Rust, Go, Python) and apps (AppKit, Swift, SwiftUI).
- Windows, controls, menus, dialogs, documents, printing, drag and drop, hot keys, the notification area.
- Nibs, storyboards, Auto Layout, asset catalogs, SF Symbols (drawn anew), Core Graphics, Core Text, Core Animation.
- Metal on Vulkan, with the app's own compiled shaders. Audio playback.
- SwiftUI on a build of OpenSwiftUI, Combine, CryptoKit, parts of Network.
- Core Data, the keychain (protected by Windows), preferences, notifications, simple web pages, PDF.
- Apps by name from Homebrew's catalogue: `maclayer run cask:iterm2`; tools: `maclayer run brew:jq`.
- 17 well-known apps are opened on real Windows for every change.

**Converting apps built on cross-platform runtimes** (`maclayer convert`): Electron, NW.js, Godot, LÖVE, Ren'Py, Java, Python.

**Porting SwiftUI source code** (`maclayer port`): a native Windows app from the source of a Mac app.

What does not work yet is in the [README](README.md#what-does-not-work-yet).

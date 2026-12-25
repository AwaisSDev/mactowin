// Scene-level SwiftUI APIs: menu command groups and macOS window styling.
// SPDX-License-Identifier: MIT
import SwiftCrossUI
import Foundation

/// Where a SwiftUI `CommandGroup` goes; mapped to the matching top-level menu.
public struct CommandGroupPlacement: Sendable {
    let menu: String
    public static let appInfo = Self(menu: "App"), appSettings = Self(menu: "App"),
        appTermination = Self(menu: "App"), appVisibility = Self(menu: "App"), systemServices = Self(menu: "App")
    public static let newItem = Self(menu: "File"), saveItem = Self(menu: "File"), importExport = Self(menu: "File"),
        printItem = Self(menu: "File")
    public static let undoRedo = Self(menu: "Edit"), pasteboard = Self(menu: "Edit"), textEditing = Self(menu: "Edit"),
        textFormatting = Self(menu: "Edit")
    public static let toolbar = Self(menu: "View"), sidebar = Self(menu: "View")
    public static let windowSize = Self(menu: "Window"), windowList = Self(menu: "Window"),
        singleWindowList = Self(menu: "Window"), windowArrangement = Self(menu: "Window")
    public static let help = Self(menu: "Help")
}

@MainActor
public func CommandGroup<C: View>(replacing placement: CommandGroupPlacement,
                                  @ViewBuilder addition: () -> C) -> CommandMenu {
    CommandMenu(placement.menu, content: addition)
}

@MainActor
public func CommandGroup<C: View>(before placement: CommandGroupPlacement,
                                  @ViewBuilder addition: () -> C) -> CommandMenu {
    CommandMenu(placement.menu, content: addition)
}

@MainActor
public func CommandGroup<C: View>(after placement: CommandGroupPlacement,
                                  @ViewBuilder addition: () -> C) -> CommandMenu {
    CommandMenu(placement.menu, content: addition)
}

// MARK: - Window styles (macOS chrome; Windows keeps its native title bar)

public struct WindowStyleShim: Sendable {
    public static let hiddenTitleBar = Self(), titleBar = Self(), automatic = Self(), plain = Self()
}
public func HiddenTitleBarWindowStyle() -> WindowStyleShim { .hiddenTitleBar }
public func TitleBarWindowStyle() -> WindowStyleShim { .titleBar }
public func DefaultWindowStyle() -> WindowStyleShim { .automatic }

public struct WindowToolbarStyleShim: Sendable {
    public static let unified = Self(), unifiedCompact = Self(), expanded = Self(), automatic = Self()
    public static func unified(showsTitle: Bool) -> Self { Self() }
}
public func UnifiedWindowToolbarStyle(showsTitle: Bool = true) -> WindowToolbarStyleShim { .unified }
public func UnifiedCompactWindowToolbarStyle() -> WindowToolbarStyleShim { .unifiedCompact }

extension Scene {
    public func windowStyle(_ style: WindowStyleShim) -> some Scene { self }
    public func windowToolbarStyle(_ style: WindowToolbarStyleShim) -> some Scene { self }
    public func defaultSize(_ size: CGSize) -> some Scene {
        defaultSize(width: Int(size.width), height: Int(size.height))
    }
    public func defaultPosition(_ position: Any) -> some Scene { self }
    public func handlesExternalEvents(matching conditions: Set<String>) -> some Scene { self }
}

// MARK: - Button style constructors used as values: .buttonStyle(PlainButtonStyle())

public func PlainButtonStyle() -> ButtonStyleShim { .plain }
public func BorderlessButtonStyle() -> ButtonStyleShim { .borderless }
public func BorderedButtonStyle() -> ButtonStyleShim { .bordered }
public func BorderedProminentButtonStyle() -> ButtonStyleShim { .borderedProminent }
public func DefaultButtonStyle() -> ButtonStyleShim { .automatic }
public func LinkButtonStyle() -> ButtonStyleShim { .link }

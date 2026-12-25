//
//  MainMenu.swift: the menu bar of a SwiftUI application: the standard menus, with what its commands make of them. (mactowin)
//

import AppKit
import Foundation
import OpenAttributeGraphShims

@MainActor
final class MainMenuController: NSObject, NSMenuDelegate {
    private unowned let scenes: ScenesController
    private let main = NSMenu()
    private var resolved = _ResolvedCommands()
    /// What the menus are made of, by the menu.
    private var recipes: [ObjectIdentifier: [CommandGroupPlacement]] = [:]
    private var own: [ObjectIdentifier: MenuSourceHost] = [:]
    private var sources: [UUID: (before: [MenuSourceHost], instead: MenuSourceHost?, after: [MenuSourceHost])] = [:]

    init(scenes: ScenesController) {
        self.scenes = scenes
        super.init()
    }

    func install() {
        rebuild()
        NSApplication.shared.mainMenu = main
    }

    func commandsChanged() {
        rebuild()
    }

    // MARK: The menus

    private func rebuild() {
        resolved = .init()
        Update.ensure { scenes.graph.rootCommandsList }?.resolveOperations(into: &resolved)
        recipes.removeAll()
        own.removeAll()
        sources = resolved.groups.mapValues { group in
            (group.before.map(host), group.instead.map(host), group.after.map(host))
        }
        main.removeAllItems()
        let bare = resolved.flags.contains(.none)
        menu(currentAppName(), [.appInfo, .appSettings, .systemServices, .appVisibility, .appTermination])
        menu("File", [.newItem, .saveItem, .importExport, .printItem])
        if !bare || touches([.undoRedo, .pasteboard, .textEditing]) {
            menu("Edit", [.undoRedo, .pasteboard, .textEditing])
        }
        if resolved.flags.contains(.textFormatting) || touches([.textFormatting]) {
            menu("Format", [.textFormatting])
        }
        if !bare || touches([.toolbar, .sidebar]) {
            menu("View", [.toolbar, .sidebar])
        }
        var named: [String: NSMenu] = [:]
        for (placement, content) in resolved.menus {
            let source = host(content)
            if let there = named[placement.name] {                      // (the same menu again: it goes on)
                there.append(source.items)
                continue
            }
            let menu = menu(placement.name, [])
            own[ObjectIdentifier(menu)] = source
            named[placement.name] = menu
            fill(menu)
        }
        let window = menu("Window", [.windowSize, .singleWindowList, .windowArrangement, .windowList])
        NSApplication.shared.windowsMenu = window
        let help = menu("Help", [.help])
        NSApplication.shared.helpMenu = help
    }

    private func touches(_ placements: [CommandGroupPlacement]) -> Bool {
        placements.contains { resolved.groups[$0.id] != nil }
    }

    private func host(_ content: AnyView) -> MenuSourceHost {
        let host = MenuSourceHost()
        host.set(content, environment: {
            var environment = EnvironmentValues()
            environment.configureForRoot()
            return environment
        }())
        return host
    }

    @discardableResult
    private func menu(_ title: String, _ placements: [CommandGroupPlacement]) -> NSMenu {
        let menu = NSMenu(title: title)
        menu.autoenablesItems = true
        recipes[ObjectIdentifier(menu)] = placements
        fill(menu)
        menu.delegate = self
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        item.submenu = menu
        main.addItem(item)
        return menu
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        fill(menu)
    }

    private func fill(_ menu: NSMenu) {
        let id = ObjectIdentifier(menu)
        if let source = own[id] {
            menu.fill(with: source.items)
            menu.autoenablesItems = true
            return
        }
        guard let placements = recipes[id] else { return }
        menu.removeAllItems()
        for placement in placements {
            let group = sources[placement.id]
            var items = group?.before.flatMap { made($0) } ?? []
            if let instead = group?.instead {
                items += made(instead)
            } else {
                items += standard(placement)
            }
            items += group?.after.flatMap { made($0) } ?? []
            guard !items.isEmpty else { continue }
            if let last = menu.items.last, !last.isSeparatorItem {
                menu.addItem(.separator())
            }
            for item in items {
                menu.addItem(item)
            }
        }
        while let last = menu.items.last, last.isSeparatorItem {
            menu.removeItem(last)
        }
    }

    private func made(_ source: MenuSourceHost) -> [NSMenuItem] {
        let menu = NSMenu()
        menu.fill(with: source.items)
        let items = menu.items
        menu.removeAllItems()
        return items
    }

    // MARK: The standard items

    private func item(_ title: String, _ action: Selector?, _ key: String = "", _ modifiers: NSEvent.ModifierFlags = .command,
                      target: AnyObject? = nil, tag: Int = 0) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
        item.keyEquivalentModifierMask = modifiers
        item.target = target
        item.tag = tag
        return item
    }

    private func standard(_ placement: CommandGroupPlacement) -> [NSMenuItem] {
        let name = currentAppName(), flags = resolved.flags
        switch placement.id {
        case CommandGroupPlacement.appInfo.id:
            return [item("About \(name)", #selector(NSApplication.orderFrontStandardAboutPanel(_:)))]
        case CommandGroupPlacement.appSettings.id:
            return scenes.settingsItem == nil ? [] : [item("Settings…", #selector(openSettings), ",", target: self)]
        case CommandGroupPlacement.systemServices.id:
            let services = NSMenuItem(title: "Services", action: nil, keyEquivalent: "")
            services.submenu = NSApplication.shared.servicesMenu ?? {
                let menu = NSMenu(title: "Services")
                NSApplication.shared.servicesMenu = menu
                return menu
            }()
            return [services]
        case CommandGroupPlacement.appVisibility.id:
            return [item("Hide \(name)", #selector(NSApplication.hide(_:)), "h"),
                    item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
                    item("Show All", #selector(NSApplication.unhideAllApplications(_:)))]
        case CommandGroupPlacement.appTermination.id:
            return [item("Quit \(name)", #selector(NSApplication.terminate(_:)), "q")]
        case CommandGroupPlacement.newItem.id:
            var groups: [NSMenuItem] = []
            for scene in scenes.items {
                guard case let .windowGroup(config) = scene.value, config.attributes.presented == nil else { continue }
                let title = config.title.map { "New \($0._resolveText(in: scene.environment)) Window" } ?? "New Window"
                let new = item(title, #selector(newWindow(_:)), groups.isEmpty ? "n" : "", target: self)
                new.representedObject = scene.id.description
                groups.append(new)
            }
            return groups
        case CommandGroupPlacement.saveItem.id:
            return [item("Close", #selector(NSWindow.performClose(_:)), "w")]
        case CommandGroupPlacement.printItem.id:
            guard flags.contains(.printing) else { return [] }
            return [item("Page Setup…", #selector(NSApplication.runPageLayout(_:)), "p", [.command, .shift]),
                    item("Print…", Selector(("print:")), "p")]
        case CommandGroupPlacement.undoRedo.id:
            return [item("Undo", Selector(("undo:")), "z"), item("Redo", Selector(("redo:")), "z", [.command, .shift])]
        case CommandGroupPlacement.pasteboard.id:
            return [item("Cut", #selector(NSText.cut(_:)), "x"), item("Copy", #selector(NSText.copy(_:)), "c"),
                    item("Paste", #selector(NSText.paste(_:)), "v"), item("Delete", #selector(NSText.delete(_:))),
                    item("Select All", #selector(NSText.selectAll(_:)), "a")]
        case CommandGroupPlacement.textEditing.id:
            guard flags.contains(.textEditing) else { return [] }
            let find = NSMenuItem(title: "Find", action: nil, keyEquivalent: "")
            let menu = NSMenu(title: "Find")
            let perform = #selector(NSTextView.performFindPanelAction(_:))
            for entry in [item("Find…", perform, "f", tag: 1), item("Find Next", perform, "g", tag: 2),
                          item("Find Previous", perform, "g", [.command, .shift], tag: 3), item("Use Selection for Find", perform, "e", tag: 7),
                          item("Jump to Selection", #selector(NSResponder.centerSelectionInVisibleArea(_:)), "j")] {
                menu.addItem(entry)
            }
            find.submenu = menu
            return [find]
        case CommandGroupPlacement.textFormatting.id:
            guard flags.contains(.textFormatting) else { return [] }
            let font = NSMenuItem(title: "Font", action: nil, keyEquivalent: "")
            let menu = NSMenu(title: "Font")
            let manager = NSFontManager.shared
            for entry in [item("Show Fonts", #selector(NSFontManager.orderFrontFontPanel(_:)), "t", target: manager),
                          item("Bold", #selector(NSFontManager.addFontTrait(_:)), "b", target: manager, tag: 2),
                          item("Italic", #selector(NSFontManager.addFontTrait(_:)), "i", target: manager, tag: 1),
                          item("Underline", #selector(NSText.underline(_:)), "u"),
                          item("Bigger", #selector(NSFontManager.modifyFont(_:)), "+", target: manager, tag: 3),
                          item("Smaller", #selector(NSFontManager.modifyFont(_:)), "-", target: manager, tag: 4)] {
                menu.addItem(entry)
            }
            font.submenu = menu
            return [font]
        case CommandGroupPlacement.toolbar.id:
            guard flags.contains(.toolbar) else { return [] }
            return [item("Show Toolbar", #selector(NSWindow.toggleToolbarShown(_:)), "t", [.command, .option]),
                    item("Customize Toolbar…", #selector(NSWindow.runToolbarCustomizationPalette(_:)))]
        case CommandGroupPlacement.sidebar.id:
            var items: [NSMenuItem] = []
            if flags.contains(.sidebar) {
                items.append(item("Toggle Sidebar", #selector(NSSplitViewController.toggleSidebar(_:)), "s", [.command, .control]))
            }
            items.append(item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]))
            return items
        case CommandGroupPlacement.windowSize.id:
            return [item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"), item("Zoom", #selector(NSWindow.performZoom(_:)))]
        case CommandGroupPlacement.singleWindowList.id:
            return scenes.items.enumerated().compactMap { index, scene in
                guard case let .singleWindow(config) = scene.value else { return nil }
                let shortcut = scene.keyboardShortcut
                let entry = item(config.title?._resolveText(in: scene.environment) ?? scene.id.description, #selector(newWindow(_:)),
                                 shortcut.map { String($0.key.character).lowercased() } ?? "",
                                 shortcut.map { NSEvent.ModifierFlags($0.modifiers) } ?? .command, target: self)
                entry.representedObject = scene.id.description
                return entry
            }
        case CommandGroupPlacement.windowArrangement.id:
            return [item("Bring All to Front", #selector(NSApplication.arrangeInFront(_:)))]
        case CommandGroupPlacement.help.id:
            return [item("\(name) Help", #selector(NSApplication.showHelp(_:)), "?")]
        default:
            return []
        }
    }

    @objc private func openSettings() {
        scenes.openSettings()
    }

    @objc private func newWindow(_ sender: NSMenuItem) {
        guard let id = sender.representedObject as? String, let item = scenes.items.first(where: { $0.id.description == id }) else { return }
        scenes.show(item, value: nil)
    }
}

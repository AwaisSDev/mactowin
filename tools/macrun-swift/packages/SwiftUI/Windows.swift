//
//  Windows.swift: a SwiftUI application's windows, made from its scenes. (mactowin)
//
//  replaces: AppKitAppDelegate.swift
//

import AppKit
import Combine
import Foundation
import OpenAttributeGraphShims

// MARK: - The application's delegate

/// What NSApplication's delegate is in a SwiftUI application: it answers for the scenes, and passes everything on to the delegate the
/// program may have of its own.
@MainActor
class AppDelegate: NSResponder, NSApplicationDelegate {
    var graph: AppGraph
    private var appDelegate: NSApplicationDelegate?
    let scenes: ScenesController

    nonisolated init(appGraph: AppGraph) {
        graph = appGraph
        appDelegate = AppGraph.delegateBox?.delegate as? NSApplicationDelegate
        scenes = MainActor.assumeIsolated { ScenesController(graph: appGraph) }
        super.init()
        ScenesController.shared = scenes
    }

    required init?(coder: NSCoder) {
        preconditionFailure("Decoding not supported")
    }

    override func responds(to aSelector: Selector!) -> Bool {
        appDelegate?.responds(to: aSelector) ?? false || AppDelegate.instancesRespond(to: aSelector)
    }

    override func forwardingTarget(for aSelector: Selector!) -> Any? {
        appDelegate
    }

    /// "Toggle Sidebar" in the menu bar.
    @objc func toggleSidebar(_ sender: Any?) { _ = Update.dispatchImmediately(reason: nil) { SidebarToggles.shared.toggle() } }

    func applicationWillFinishLaunching(_ notification: Notification) {
        scenes.launch()
        appDelegate?.applicationWillFinishLaunching?(notification)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        scenes.openFirstWindows()
        appDelegate?.applicationDidFinishLaunching?(notification)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if let answer = appDelegate?.applicationShouldHandleReopen?(sender, hasVisibleWindows: flag), !answer {
            return false
        }
        if !flag {
            scenes.openFirstWindows()
        }
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        if let answer = appDelegate?.applicationShouldTerminateAfterLastWindowClosed?(sender) {
            return answer
        }
        return scenes.livesInOneWindow
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        if let method = appDelegate?.application(_:open:) as ((NSApplication, [URL]) -> Void)? {
            method(application, urls)
        } else {
            scenes.open(urls)
        }
    }
}

// MARK: - Scenes

@MainActor
final class ScenesController: NSObject, @preconcurrency AppGraphObserver {
    nonisolated(unsafe) static var shared: ScenesController?

    let graph: AppGraph
    private(set) var windows: [SceneWindowController] = []
    private var extras: [SceneID: MenuBarExtraController] = [:]
    private(set) lazy var menu = MainMenuController(scenes: self)

    init(graph: AppGraph) {
        self.graph = graph
        super.init()
    }

    var items: [SceneList.Item] {
        Update.ensure { graph.rootSceneList?.items ?? [] }
    }

    func launch() {
        graph.addObserver(self)
        menu.install()
        updateExtras()
    }

    /// The first scene of windows opens by itself, and others that ask for it.
    func openFirstWindows() {
        guard !windows.contains(where: { !$0.isSettings }) else { return }
        var opened = false
        for item in items {
            switch item.value {
            case .windowGroup, .singleWindow:
                switch item.window.launch?.role {
                case .suppressed: continue
                case .presented: break
                default: if opened { continue }
                }
                show(item, value: nil)
                opened = true
            default:
                continue
            }
        }
    }

    /// An application whose first scene is a Window ends with it.
    var livesInOneWindow: Bool {
        for item in items {
            switch item.value {
            case .singleWindow: return true
            case .windowGroup, .document, .menuBarExtra: return false
            case .settings: continue
            }
        }
        return false
    }

    var newWindowItem: SceneList.Item? {
        items.first { if case .windowGroup = $0.value { true } else { false } }
    }

    var settingsItem: SceneList.Item? {
        items.first { if case .settings = $0.value { true } else { false } }
    }

    func openSettings() {
        guard let item = settingsItem else { return }
        NSApplication.shared.activate(ignoringOtherApps: true)
        show(item, value: nil)
    }

    func open(id: String?, value: AnyHashable?, type: Any.Type?) {
        let found = items.first { item in
            if let id {
                guard item.id == .string(id) else { return false }
                guard let type else { return true }
                if case let .windowGroup(config) = item.value { return config.presentationDataType == type }
                return false
            }
            if case let .windowGroup(config) = item.value, let type { return config.presentationDataType == type }
            return false
        }
        guard let found else {
            Log.runtimeIssues("No scene with the identifier or for the value given to openWindow.")
            return
        }
        show(found, value: value)
    }

    func close(id: String?, value: AnyHashable?) {
        for window in windows where (id == nil || window.id == .string(id!)) && (value == nil || window.value == value) {
            window.window?.performClose(nil)
        }
    }

    /// URLs go to the frontmost window, or to a new one.
    func open(_ urls: [URL]) {
        if windows.allSatisfy(\.isSettings), let item = newWindowItem ?? items.first(where: { if case .singleWindow = $0.value { true } else { false } }) {
            show(item, value: nil)
        }
        guard let window = windows.last(where: { !$0.isSettings }) else { return }
        for url in urls {
            window.bridge.publishOpenURLContext(.init(url: url))
        }
        window.window?.makeKeyAndOrderFront(nil)
    }

    @discardableResult
    func show(_ item: SceneList.Item, value: AnyHashable?) -> SceneWindowController {
        let one: Bool = if case .windowGroup = item.value { value != nil } else { true }
        if one, let there = windows.first(where: { $0.id == item.id && $0.value == value }) {
            there.window?.makeKeyAndOrderFront(nil)
            return there
        }
        let controller = SceneWindowController(item: item, value: value, number: windows.filter { $0.id == item.id }.count)
        windows.append(controller)
        controller.showWindow(nil)
        return controller
    }

    func closed(_ controller: SceneWindowController) {
        windows.removeAll { $0 === controller }
        phaseChanged()
    }

    /// The application is as active as the most active of its windows.
    func phaseChanged() {
        let phase = windows.map(\.phase).max() ?? .background
        Update.ensure {
            if graph.$rootScenePhase.setValue(phase) {
                graph.graphDidChange()
            }
        }
    }

    private func updateExtras() {
        var left = Set(extras.keys)
        for item in items {
            guard case let .menuBarExtra(extra) = item.value else { continue }
            left.remove(item.id)
            if let there = extras[item.id] {
                there.update(extra, environment: item.environment)
            } else {
                extras[item.id] = MenuBarExtraController(extra, environment: item.environment)
            }
        }
        for id in left {
            extras.removeValue(forKey: id)?.remove()
        }
    }

    func scenesDidChange(phaseChanged: Bool) {
        let items = items
        for window in windows {
            if let item = items.first(where: { $0.id == window.id }) {
                window.update(item)
            }
        }
        updateExtras()
    }

    func commandsDidChange() {
        menu.commandsChanged()
    }
}

// MARK: - A window

/// The window of a scene.
class SceneWindow: NSWindow {
    var isPlain = false

    override var canBecomeKey: Bool { isPlain || super.canBecomeKey }
    override var canBecomeMain: Bool { isPlain || super.canBecomeMain }
}

@MainActor
final class SceneWindowController: NSWindowController, NSWindowDelegate {
    private var item: SceneList.Item
    let value: AnyHashable?
    let bridge = SceneBridge()
    private let storage = SceneStorageValues([:])
    private let host: NSHostingController<AnyView>
    private(set) var phase = ScenePhase.inactive
    /// The content's own title (navigationTitle), once it has one.
    private var contentTitle: String?

    var id: SceneID { item.id }

    var isSettings: Bool {
        if case .settings = item.value { true } else { false }
    }

    init(item: SceneList.Item, value: AnyHashable?, number: Int) {
        self.item = item
        self.value = value
        host = NSHostingController(rootView: AnyView(EmptyView()))
        super.init(window: nil)
        let settings = item.window
        var style: NSWindow.StyleMask = [.titled, .closable, .miniaturizable, .resizable]
        switch settings.style {
        case .titleBar: break
        case .hiddenTitleBar: style.insert(.fullSizeContentView)
        case .plain: style = [.borderless, .fullSizeContentView]
        }
        if isSettings {
            style.remove(.miniaturizable)
        }
        let window = SceneWindow(contentRect: .zero, styleMask: style, backing: .buffered, defer: true)
        window.isPlain = settings.style == .plain
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.isRestorable = settings.restores
        if settings.style == .hiddenTitleBar {
            window.titlebarAppearsTransparent = true
            window.titleVisibility = .hidden
        }
        switch settings.toolbarStyle {
        case .automatic: window.toolbarStyle = isSettings ? .preference : .automatic
        case .expanded: window.toolbarStyle = .expanded
        case .unified: window.toolbarStyle = .unified
        case .unifiedCompact: window.toolbarStyle = .unifiedCompact
        }
        switch settings.level?.role {
        case .floating: window.level = .floating
        case .desktop: window.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopIconWindow)))
        default: break
        }
        window.isMovableByWindowBackground = settings.movableByBackground
        self.window = window
        bridge.window = window
        host.host.windowPreferences = { [weak self] in self?.apply($0) }
        updateRoot()
        updateTitle()
        window.contentViewController = host
        fit(window, number: number)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    private var resizability: WindowResizability.Role {
        switch item.window.resizability?.role ?? .automatic {
        case .automatic: isSettings ? .contentSize : .contentMinSize
        case let role: role
        }
    }

    /// The first size: the scene's, or SwiftUI's usual one, as far as the content agrees with it.
    private func fit(_ window: NSWindow, number: Int) {
        let least = host.host.sizeThatFits(.zero), most = host.host.sizeThatFits(.infinity)
        var size = item.defaultSize ?? (isSettings ? host.host.idealSize() : CGSize(width: 900, height: 450))
        size.width = max(min(size.width, most.width), least.width, 1).rounded(.up)
        // (at no width at all a text would be as high as it has letters)
        let low = host.host.sizeThatFits(_ProposedSize(width: size.width, height: 0)).height
        size.height = max(min(size.height, most.height), low, 1).rounded(.up)
        let grows = most.width > least.width + 0.5 || most.height > least.height + 0.5
        host.sizingOptions = resizability == .contentSize ? [.minSize, .maxSize] : [.minSize]
        if resizability == .contentSize && !grows {
            window.styleMask.remove(.resizable)
        }
        window.setContentSize(size)
        if let place = item.defaultPosition, let screen = window.screen ?? NSScreen.main {
            let area = screen.visibleFrame, frame = window.frame
            window.setFrameOrigin(NSPoint(
                x: (area.minX + (area.width - frame.width) * place.x).rounded(),
                y: (area.maxY - frame.height - (area.height - frame.height) * place.y).rounded()))
        } else {
            window.center()
            if number > 0 {
                let step = CGFloat(20 * number)
                window.setFrameOrigin(NSPoint(x: window.frame.minX + step, y: window.frame.minY - step))
            }
        }
    }

    private func updateRoot() {
        var content = item.value.view
        if case let .windowGroup(config) = item.value, let presented = config.attributes.presented {
            content = presented(value)
        }
        let root = applyAppRootModifier(content)
            .rootEnvironment(sceneBridge: bridge, sceneStorageValues: storage, scenePhase: phase, sceneID: item.id)
            .environment(\.isSettings, isSettings)
            .environment(\.windowDismissal, DismissWindowAction(window: self))
            .environment(\.dismissal, DismissAction { [weak self] in self?.window?.performClose(nil) })
        host.host.inheritedEnvironment = item.environment
        host.rootView = AnyView(root)
    }

    func update(_ new: SceneList.Item) {
        guard new.version != item.version else { return }
        item = new
        updateRoot()
        updateTitle()
    }

    private func updateTitle() {
        let title: Text?
        switch item.value {
        case let .windowGroup(config): title = config.title
        case let .singleWindow(config): title = config.title
        case .settings: title = Text(verbatim: currentAppName() + " Settings")
        default: title = nil
        }
        window?.title = contentTitle ?? title?._resolveText(in: item.environment) ?? currentAppName()
    }

    /// What the content says about its window.
    private func apply(_ preferences: PreferenceValues) {
        let title = preferences[NavigationTitleKey.self].value?.title?._resolveText(in: item.environment)
        if title != contentTitle {
            contentTitle = title
            updateTitle()
        }
        let subtitle = preferences[NavigationSubtitleKey.self].value?._resolveText(in: item.environment) ?? ""
        if window?.subtitle != subtitle {
            window?.subtitle = subtitle
        }
        let wishes = preferences[ToolbarWishesKey.self].value
        if let window, item.window.style == .titleBar, (window.titleVisibility == .hidden) != wishes.withoutTitle {
            window.titleVisibility = wishes.withoutTitle ? .hidden : .visible
        }
        if let toolbar = window?.toolbar, toolbar.isVisible == wishes.isHidden {
            toolbar.isVisible = !wishes.isHidden
        }
        let appearance: NSAppearance.Name? = switch preferences[PreferredColorSchemeKey.self].value {
        case .dark: .darkAqua
        case .light: .aqua
        default: nil
        }
        if window?.appearance?.name != appearance {
            window?.appearance = appearance.flatMap { NSAppearance(named: $0) }
        }
        bridge.userActivityPreferencesDidChange(preferences)
        bridge.activationConditionsPreferencesDidChange(preferences)
    }

    private func setPhase(_ new: ScenePhase) {
        guard new != phase else { return }
        phase = new
        updateRoot()
        ScenesController.shared?.phaseChanged()
    }

    func windowDidBecomeKey(_ notification: Notification) {
        setPhase(.active)
    }

    func windowDidResignKey(_ notification: Notification) {
        setPhase(NSApplication.shared.isActive ? .active : .inactive)
    }

    func windowDidMiniaturize(_ notification: Notification) {
        setPhase(.background)
    }

    func windowDidDeminiaturize(_ notification: Notification) {
        setPhase(.active)
    }

    func windowWillClose(_ notification: Notification) {
        phase = .background
        host.rootView = AnyView(EmptyView())               // (its views disappear)
        ScenesController.shared?.closed(self)
    }
}

func currentAppName() -> String {
    for info in [Bundle.main.localizedInfoDictionary, Bundle.main.infoDictionary] {
        for key in ["CFBundleDisplayName", "CFBundleName"] {
            if let name = info?[key] as? String, !name.isEmpty {
                return name
            }
        }
    }
    return ProcessInfo.processInfo.processName
}

// MARK: - The menu bar's extras

@MainActor
final class MenuBarExtraController: NSObject, NSMenuDelegate {
    private var extra: MenuBarExtraConfiguration
    private var environment: EnvironmentValues
    private var item: NSStatusItem?
    private var panel: NSPanel?
    private var monitor: Any?
    private let label = MenuSourceHost()
    private let content = MenuSourceHost()

    init(_ extra: MenuBarExtraConfiguration, environment: EnvironmentValues) {
        self.extra = extra
        self.environment = environment
        super.init()
        label.changed = { [weak self] in self?.updateLabel() }
        update(extra, environment: environment)
    }

    func update(_ extra: MenuBarExtraConfiguration, environment: EnvironmentValues) {
        self.extra = extra
        self.environment = environment
        label.set(extra.label, environment: environment)
        guard extra.isInserted?.wrappedValue ?? true else { return remove() }
        if item == nil {
            let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
            self.item = item
            if extra.showsWindow {
                item.button?.target = self
                item.button?.action = #selector(toggle)
            } else {
                let menu = NSMenu()
                menu.autoenablesItems = false
                menu.delegate = self
                item.menu = menu
            }
        }
        if !extra.showsWindow {
            content.set(extra.content, environment: environment)
        } else if let host = panel?.contentViewController as? NSHostingController<AnyView> {
            host.rootView = root
        }
        updateLabel()
    }

    func remove() {
        hide()
        if let item {
            NSStatusBar.system.removeStatusItem(item)
        }
        item = nil
    }

    private func updateLabel() {
        let shown = label.items.merged
        item?.button?.image = shown.image
        item?.button?.title = shown.image == nil ? shown.title : label.items.contains { $0.text != nil } && !shown.isLabel ? shown.title : ""
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.fill(with: content.items)
    }

    private var root: AnyView {
        AnyView(extra.content
            .rootEnvironment(scenePhase: .active)
            .environment(\.dismissal, DismissAction { [weak self] in self?.hide() }))
    }

    @objc private func toggle() {
        if panel?.isVisible == true {
            return hide()
        }
        let panel = self.panel ?? {
            let panel = MenuBarPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel, .fullSizeContentView], backing: .buffered, defer: true)
            panel.isReleasedWhenClosed = false
            panel.level = .statusBar
            panel.hasShadow = true
            let host = NSHostingController(rootView: root)
            host.host.inheritedEnvironment = environment
            panel.contentViewController = host
            self.panel = panel
            return panel
        }()
        guard let host = panel.contentViewController as? NSHostingController<AnyView> else { return }
        let size = host.host.idealSize()
        panel.setContentSize(size)
        if let button = item?.button, let window = button.window {
            let place = window.convertToScreen(button.convert(button.bounds, to: nil))
            let area = (window.screen ?? NSScreen.main)?.visibleFrame ?? place
            let x = min(max(place.midX - size.width / 2, area.minX + 4), area.maxX - size.width - 4)
            // (below the item, or above it where the bar is at the bottom of the screen, as on Windows)
            let y = place.minY - size.height - 4 >= area.minY ? place.minY - size.height - 4 : place.maxY + 4
            panel.setFrameOrigin(NSPoint(x: x.rounded(), y: y.rounded()))
        }
        panel.makeKeyAndOrderFront(nil)
        monitor = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in self?.hide() }
    }

    private func hide() {
        panel?.orderOut(nil)
        if let monitor {
            NSEvent.removeMonitor(monitor)
        }
        monitor = nil
    }
}

private final class MenuBarPanel: NSPanel {
    override var canBecomeKey: Bool { true }
}

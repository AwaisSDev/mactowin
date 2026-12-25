//
//  Commands+Groups.swift: what commands { } can hold: groups at places of the standard menus, menus of their own, and the sets that
//  come with SwiftUI. (mactowin)
//
//  replaces: CommandGroup.swift CommandOperation.swift MainMenuItem.swift
//

public import Foundation
import OpenAttributeGraphShims

/// One thing commands ask for: something at a place, or a menu.
struct CommandOperation {
    enum Mutation {
        case append
        case prepend
        case replace
        case topLevel
    }

    var mutation: Mutation
    var placement: CommandGroupPlacement
    var content: AnyView

    func resolve(into resolved: inout _ResolvedCommands) {
        switch mutation {
        case .topLevel:
            resolved.menus.append((placement, content))
        case .append:
            resolved.groups[placement.id, default: .init()].after.append(content)
        case .prepend:
            resolved.groups[placement.id, default: .init()].before.insert(content, at: 0)
        case .replace:
            resolved.groups[placement.id, default: .init()].instead = content
        }
    }
}

/// What all commands of an application come to.
struct CommandAccumulator {
    var before: [AnyView] = []
    var instead: AnyView?
    var after: [AnyView] = []
}

@available(OpenSwiftUI_v2_0, *)
public struct CommandGroupPlacement {
    let id = UUID()
    let name: String

    init(_ name: String) { self.name = name }

    public static let appInfo = CommandGroupPlacement("App Info")
    public static let appSettings = CommandGroupPlacement("App Settings")
    public static let systemServices = CommandGroupPlacement("System Services")
    public static let appVisibility = CommandGroupPlacement("App Visibility")
    public static let appTermination = CommandGroupPlacement("App Termination")
    public static let newItem = CommandGroupPlacement("New Item")
    public static let saveItem = CommandGroupPlacement("Save Item")
    public static let importExport = CommandGroupPlacement("Import/Export Item")
    public static let printItem = CommandGroupPlacement("Print Item")
    public static let undoRedo = CommandGroupPlacement("Undo/Redo")
    public static let pasteboard = CommandGroupPlacement("Pasteboard")
    public static let textEditing = CommandGroupPlacement("Text Editing")
    public static let textFormatting = CommandGroupPlacement("Text Formatting")
    public static let toolbar = CommandGroupPlacement("Toolbar")
    public static let sidebar = CommandGroupPlacement("Sidebar")
    public static let windowSize = CommandGroupPlacement("Window Size")
    public static let windowList = CommandGroupPlacement("Window List")
    public static let singleWindowList = CommandGroupPlacement("Singleton Window List")
    public static let windowArrangement = CommandGroupPlacement("Window Arrangement")
    public static let help = CommandGroupPlacement("Help")
}

@available(*, unavailable)
extension CommandGroupPlacement: Sendable {}

/// Commands that are one operation.
private struct ListedCommand: PrimitiveCommands {
    var operation: CommandOperation

    nonisolated static func _makeCommands(content: _GraphValue<Self>, inputs: _CommandsInputs) -> _CommandsOutputs {
        var outputs = PreferencesOutputs()
        outputs.makePreferenceWriter(
            inputs: inputs.preferences,
            key: CommandsList.Key.self,
            value: Attribute(MakeList(command: content.value)))
        return .init(preferences: outputs)
    }

    func _resolve(into resolved: inout _ResolvedCommands) {
        operation.resolve(into: &resolved)
    }

    private struct MakeList: Rule {
        @Attribute var command: ListedCommand

        var value: CommandsList {
            CommandsList(items: [.init(value: .operation(command.operation), version: DisplayList.Version(forUpdate: ()))])
        }
    }
}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public struct CommandGroup<Content>: Commands where Content: View {
    private var operation: CommandOperation

    nonisolated private init(_ mutation: CommandOperation.Mutation, _ placement: CommandGroupPlacement, _ content: Content) {
        operation = .init(mutation: mutation, placement: placement, content: AnyView(content))
    }

    nonisolated public init(before group: CommandGroupPlacement, @ViewBuilder addition: () -> Content) {
        self.init(.prepend, group, addition())
    }

    nonisolated public init(after group: CommandGroupPlacement, @ViewBuilder addition: () -> Content) {
        self.init(.append, group, addition())
    }

    nonisolated public init(replacing group: CommandGroupPlacement, @ViewBuilder addition: () -> Content) {
        self.init(.replace, group, addition())
    }

    public var body: some Commands {
        ListedCommand(operation: operation)
    }
}

@available(*, unavailable)
extension CommandGroup: Sendable {}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public struct CommandMenu<Content>: Commands where Content: View {
    private var operation: CommandOperation

    nonisolated public init(_ nameKey: LocalizedStringKey, @ViewBuilder content: () -> Content) {
        self.init(Text(nameKey), content: content)
    }

    nonisolated public init(_ name: Text, @ViewBuilder content: () -> Content) {
        operation = .init(
            mutation: .topLevel, placement: CommandGroupPlacement(name._resolveText(in: EnvironmentValues())), content: AnyView(content()))
    }

    @_disfavoredOverload
    nonisolated public init<S>(_ name: S, @ViewBuilder content: () -> Content) where S: StringProtocol {
        self.init(Text(name), content: content)
    }

    public var body: some Commands {
        ListedCommand(operation: operation)
    }
}

@available(*, unavailable)
extension CommandMenu: Sendable {}

// MARK: - The sets that come with SwiftUI

extension CommandFlag {
    static let sidebar = CommandFlag()
    static let textEditing = CommandFlag()
    static let textFormatting = CommandFlag()
    static let toolbar = CommandFlag()
    static let inspector = CommandFlag()
    static let importing = CommandFlag()
    static let none = CommandFlag()
}

private struct FlagCommands: Commands {
    var flag: CommandFlag

    var body: some Commands {
        WithCommandFlag(flag: flag, content: EmptyCommands())
    }
}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public struct SidebarCommands: Commands {
    nonisolated public init() {}
    public var body: some Commands { FlagCommands(flag: .sidebar) }
}

@available(*, unavailable)
extension SidebarCommands: Sendable {}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public struct TextEditingCommands: Commands {
    nonisolated public init() {}
    public var body: some Commands { FlagCommands(flag: .textEditing) }
}

@available(*, unavailable)
extension TextEditingCommands: Sendable {}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public struct TextFormattingCommands: Commands {
    nonisolated public init() {}
    public var body: some Commands { FlagCommands(flag: .textFormatting) }
}

@available(*, unavailable)
extension TextFormattingCommands: Sendable {}

@available(OpenSwiftUI_v2_0, *)
@MainActor
@preconcurrency
public struct ToolbarCommands: Commands {
    nonisolated public init() {}
    public var body: some Commands { FlagCommands(flag: .toolbar) }
}

@available(*, unavailable)
extension ToolbarCommands: Sendable {}

@available(OpenSwiftUI_v5_0, *)
@MainActor
@preconcurrency
public struct InspectorCommands: Commands {
    nonisolated public init() {}
    public var body: some Commands { FlagCommands(flag: .inspector) }
}

@available(*, unavailable)
extension InspectorCommands: Sendable {}

@available(OpenSwiftUI_v3_0, *)
@MainActor
@preconcurrency
public struct ImportFromDevicesCommands: Commands {
    nonisolated public init() {}
    public var body: some Commands { FlagCommands(flag: .importing) }
}

@available(*, unavailable)
extension ImportFromDevicesCommands: Sendable {}

@available(OpenSwiftUI_v4_0, *)
extension Scene {
    /// Without the commands a scene brings.
    nonisolated public func commandsRemoved() -> some Scene {
        transformPreference(CommandsList.Key.self) { list in
            list.items = [.init(value: .flag(.none), version: DisplayList.Version(forUpdate: ()))]
        }
    }

    nonisolated public func commandsReplaced<Content>(@CommandsBuilder content: () -> Content) -> some Scene where Content: Commands {
        commandsRemoved().commands(content: content)
    }
}

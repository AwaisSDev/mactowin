//
//  SceneList.swift, after OpenSwiftUI's file of that name (MIT, see LICENSE.openswiftui.txt): with the scenes macOS has.
//

import Foundation
import OpenAttributeGraphShims

struct SceneList {
    var items: [SceneList.Item]
}

/// What the modifiers of a scene say about its windows.
struct WindowSettings {
    enum Style { case titleBar, hiddenTitleBar, plain }
    enum ToolbarStyle { case automatic, expanded, unified, unifiedCompact }
    var style = Style.titleBar
    var toolbarStyle = ToolbarStyle.automatic
    var showsToolbarTitle = true
    var resizability: WindowResizability?
    var launch: SceneLaunchBehavior?
    var level: WindowLevel?
    var movableByBackground = false
    var restores = true
}

extension SceneList {
    struct Item: Identifiable {
        var value: SceneList.Item.Value
        var id: SceneID
        var version: DisplayList.Version
        var environment: EnvironmentValues
        var options: SceneList.Item.Options = []
        var accessibilityProperties: AccessibilityProperties?
        var activationConditions: Set<String>?
        var defaultPosition: UnitPoint?
        var defaultSize: CGSize?
        var keyboardShortcut: KeyboardShortcut?
        var window = WindowSettings()

        struct Summary: Identifiable {
            var id: SceneID
            var kind: SceneList.Item.Kind
            var value: SceneList.Item.Value
            var isPrimaryItem: Bool
            var options: SceneList.Item.Options
        }

        enum Value {
            case windowGroup(WindowSceneConfiguration<WindowGroupConfigurationAttributes>)
            case settings(AnyView)
            case singleWindow(SingleWindowConfiguration)
            case menuBarExtra(MenuBarExtraConfiguration)
            case document(DocumentGroupConfiguration)

            var view: AnyView {
                switch self {
                case let .windowGroup(config): config.mainContent
                case let .settings(view): view
                case let .singleWindow(config): config.content
                case let .menuBarExtra(config): config.content
                case .document: AnyView(EmptyView())
                }
            }
        }

        enum Kind {
            case windowGroup
            case singleWindow
            case custom
            case documentGroup
            case documentIntroduction
            case settings
            case stage
            case carPlay
            case clarityUI
            case externalDisplay
            case alertDialog
        }

        struct Options: OptionSet {
            let rawValue: UInt8
        }
    }
}

extension SceneList {
    struct Key: PreferenceKey {
        static let defaultValue: SceneList = .init(items: [])

        static func reduce(value: inout SceneList, nextValue: () -> SceneList) {
            value.items.append(contentsOf: nextValue().items)
        }
    }
}

extension PreferencesInputs {
    @inline(__always)
    var requiresSceneList: Bool {
        get { contains(SceneList.Key.self) }
        set {
            if newValue {
                add(SceneList.Key.self)
            } else {
                remove(SceneList.Key.self)
            }
        }
    }
}

extension PreferencesOutputs {
    @inline(__always)
    var sceneList: Attribute<SceneList>? {
        get { self[SceneList.Key.self] }
        set { self[SceneList.Key.self] = newValue }
    }
}

struct SingleWindowConfiguration {
    var title: Text?
    var content: AnyView
}

struct MenuBarExtraConfiguration {
    var label: AnyView
    var content: AnyView
    var isInserted: Binding<Bool>?
    var showsWindow = false
}

/// Any scene that says itself what its part of the scene list is.
struct ListedScene: PrimitiveScene {
    var value: SceneList.Item.Value
    var id: String?
    var contentType: Any.Type

    nonisolated static func _makeScene(scene: _GraphValue<Self>, inputs: _SceneInputs) -> _SceneOutputs {
        var outputs = _SceneOutputs()
        outputs.preferences.makePreferenceWriter(
            inputs: inputs.preferences,
            key: SceneList.Key.self,
            value: Attribute(MakeList(scene: scene.value, environment: inputs.base.environment, resolvedID: nil)))
        return outputs
    }

    private struct MakeList: StatefulRule {
        @Attribute var scene: ListedScene
        @Attribute var environment: EnvironmentValues
        var resolvedID: SceneID?

        typealias Value = SceneList

        mutating func updateValue() {
            let id = resolvedID ?? scene.id.map(SceneID.string) ?? .type(scene.contentType, SceneCounter.next())
            resolvedID = id
            value = SceneList(items: [.init(value: scene.value, id: id, version: .init(forUpdate: ()), environment: environment)])
        }
    }
}

enum SceneCounter {
    nonisolated(unsafe) private static var count: UInt8 = 0

    static func next() -> UInt8 {
        count &+= 1
        return count
    }
}

struct DocumentGroupConfiguration {
    var title: Text?
}

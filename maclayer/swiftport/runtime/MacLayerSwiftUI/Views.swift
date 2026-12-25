// SwiftUI views and scenes missing from SwiftCrossUI, built from its primitives.
// SPDX-License-Identifier: MIT
import SwiftCrossUI
import Foundation
import ImageFormats
import MacLayerSupport

// MARK: - Label

public struct Label: View {
    let title: AnyView
    let icon: AnyView
    public init<T: View, I: View>(@ViewBuilder title: () -> T, @ViewBuilder icon: () -> I) {
        self.title = AnyView(title())
        self.icon = AnyView(icon())
    }
    public init(_ title: String, systemImage: String) {
        self.init(title: { Text(title) }, icon: { Image(systemName: systemImage, pointSize: 16) })
    }
    public init(_ title: String, image: String) {
        self.init(title: { Text(title) }, icon: { Image(image) })
    }
    public var body: some View {
        HStack(spacing: 6) { icon; title }
    }
}

// MARK: - Images

extension SwiftCrossUI.Image {
    /// SF Symbols are Apple-only; maclayer draws a matching stand-in icon.
    public init(systemName: String) {
        self.init(systemName: systemName, pointSize: 22)
    }

    public init(systemName: String, pointSize: Int) {
        let canvas = SFSymbolStandIn.render(systemName, size: pointSize)
        self.init(ImageFormats.Image<ImageFormats.RGBA>(width: pointSize, height: pointSize, bytes: canvas.pixels))
    }

    /// Asset-catalog images: maclayer exports them as PNG files into the app's Assets folder.
    public init(_ name: String, bundle: Bundle? = nil) {
        self.init(MacLayerAssets.url(for: name) ?? URL(fileURLWithPath: name))
    }
}

public enum MacLayerAssets {
    public static func url(for name: String) -> URL? {
        let exeDir = URL(fileURLWithPath: CommandLine.arguments[0]).deletingLastPathComponent()
        for dir in [exeDir.appendingPathComponent("Assets"), URL(fileURLWithPath: "Assets")] {
            for ext in ["png", "jpg", "jpeg"] {
                let u = dir.appendingPathComponent("\(name).\(ext)")
                if FileManager.default.fileExists(atPath: u.path) { return u }
            }
        }
        return nil
    }
}

// MARK: - Containers

public struct Section: View {
    let header: AnyView?
    let footer: AnyView?
    let content: AnyView

    public init<C: View>(_ title: String, @ViewBuilder content: () -> C) {
        header = AnyView(Text(title).font(.headline))
        footer = nil
        self.content = AnyView(content())
    }
    public init<C: View>(@ViewBuilder content: () -> C) {
        header = nil
        footer = nil
        self.content = AnyView(content())
    }
    public init<C: View, H: View>(@ViewBuilder content: () -> C, @ViewBuilder header: () -> H) {
        self.header = AnyView(header())
        footer = nil
        self.content = AnyView(content())
    }
    public init<C: View, H: View, F: View>(@ViewBuilder content: () -> C, @ViewBuilder header: () -> H,
                                           @ViewBuilder footer: () -> F) {
        self.header = AnyView(header())
        self.footer = AnyView(footer())
        self.content = AnyView(content())
    }
    public init<C: View, H: View>(header: H, @ViewBuilder content: () -> C) {
        self.header = AnyView(header)
        footer = nil
        self.content = AnyView(content())
    }
    public var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let header { header }
            content
            if let footer { footer.foregroundColor(.gray) }
        }
        .padding(.bottom, 8)
    }
}

public struct Form: View {
    let content: AnyView
    public init<C: View>(@ViewBuilder content: () -> C) { self.content = AnyView(content()) }
    public var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) { content }
                .padding(4)
        }
    }
}

public struct GroupBox: View {
    let label: AnyView?
    let content: AnyView
    public init<C: View>(@ViewBuilder content: () -> C) { label = nil; self.content = AnyView(content()) }
    public init<C: View>(_ title: String, @ViewBuilder content: () -> C) {
        label = AnyView(Text(title).font(.headline))
        self.content = AnyView(content())
    }
    public init<C: View, L: View>(@ViewBuilder content: () -> C, @ViewBuilder label: () -> L) {
        self.label = AnyView(label())
        self.content = AnyView(content())
    }
    public var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let label { label }
            content
        }
        .padding(10)
    }
}

public struct LabeledContent: View {
    let label: AnyView
    let content: AnyView
    public init(_ title: String, value: String) {
        label = AnyView(Text(title))
        content = AnyView(Text(value).foregroundColor(.gray))
    }
    public init<C: View>(_ title: String, @ViewBuilder content: () -> C) {
        label = AnyView(Text(title))
        self.content = AnyView(content())
    }
    public init<C: View, L: View>(@ViewBuilder content: () -> C, @ViewBuilder label: () -> L) {
        self.label = AnyView(label())
        self.content = AnyView(content())
    }
    public var body: some View {
        HStack { label; Spacer(); content }
    }
}

public struct LazyVStack: View {
    let content: AnyView
    let alignment: HorizontalAlignment
    let spacing: Int?
    public init<C: View>(alignment: HorizontalAlignment = .center, spacing: Int? = nil, pinnedViews: Any? = nil,
                         @ViewBuilder content: () -> C) {
        self.content = AnyView(content())
        self.alignment = alignment
        self.spacing = spacing
    }
    public var body: some View { VStack(alignment: alignment, spacing: spacing) { content } }
}

public struct LazyHStack: View {
    let content: AnyView
    let spacing: Int?
    public init<C: View>(alignment: VerticalAlignment = .center, spacing: Int? = nil, pinnedViews: Any? = nil,
                         @ViewBuilder content: () -> C) {
        self.content = AnyView(content())
        self.spacing = spacing
    }
    public var body: some View { HStack(spacing: spacing) { content } }
}

// MARK: - Controls

public struct Stepper: View {
    let label: AnyView
    let increment: () -> Void
    let decrement: () -> Void

    public init<V: Strideable>(_ title: String, value: Binding<V>, in range: ClosedRange<V>, step: V.Stride = 1) {
        self.init(value: value, in: range, step: step) { Text(title) }
    }
    public init<V: Strideable>(_ title: String, value: Binding<V>, step: V.Stride = 1) {
        label = AnyView(Text(title))
        increment = { value.wrappedValue = value.wrappedValue.advanced(by: step) }
        decrement = { value.wrappedValue = value.wrappedValue.advanced(by: -step) }
    }
    public init<V: Strideable, L: View>(value: Binding<V>, in range: ClosedRange<V>, step: V.Stride = 1,
                                        @ViewBuilder label: () -> L) {
        self.label = AnyView(label())
        increment = { value.wrappedValue = min(range.upperBound, value.wrappedValue.advanced(by: step)) }
        decrement = { value.wrappedValue = max(range.lowerBound, value.wrappedValue.advanced(by: -step)) }
    }
    public init(_ title: String, onIncrement: (() -> Void)?, onDecrement: (() -> Void)?) {
        label = AnyView(Text(title))
        increment = onIncrement ?? {}
        decrement = onDecrement ?? {}
    }
    public var body: some View {
        HStack(spacing: 6) {
            label
            Spacer()
            Button("−") { decrement() }
            Button("+") { increment() }
        }
    }
}

public struct Link: View {
    let label: AnyView
    let destination: URL
    public init(_ title: String, destination: URL) {
        label = AnyView(Text(title).foregroundColor(.blue))
        self.destination = destination
    }
    public init<L: View>(destination: URL, @ViewBuilder label: () -> L) {
        self.label = AnyView(label())
        self.destination = destination
    }
    public var body: some View {
        Button(action: { [destination] in MacLayerPlatform.open(destination) }) { HStack { label } }
    }
}

public enum ButtonRole: Sendable { case destructive, cancel }

extension Button where Label == TupleView1<Text> {
    public init(_ title: String, role: ButtonRole?, action: @escaping @MainActor @Sendable () -> Void) {
        self.init(title) {
            action()
            if role != nil { MacLayerAlerts.dismissTop() }
        }
    }
}

extension Button {
    @MainActor
    public init(role: ButtonRole?, action: @escaping @MainActor @Sendable () -> Void,
                @ViewBuilder label: @escaping @MainActor @Sendable () -> Label) {
        self.init(action: {
            action()
            if role != nil { MacLayerAlerts.dismissTop() }
        }, label: label)
    }
}

// MARK: - Picker (SwiftUI's tag-based API)

public struct MacLayerPickerContext: @unchecked Sendable {
    var selected: AnyHashable?
    var select: (AnyHashable) -> Void
}

extension EnvironmentValues {
    @Entry public var maclayerPicker: MacLayerPickerContext? = nil
}

public struct Picker<SelectionValue: Hashable>: View {
    let title: AnyView
    let selection: Binding<SelectionValue>
    let content: AnyView

    public init<C: View>(_ title: String, selection: Binding<SelectionValue>, @ViewBuilder content: () -> C) {
        self.title = AnyView(Text(title))
        self.selection = selection
        self.content = AnyView(content())
    }
    public init<C: View, L: View>(selection: Binding<SelectionValue>, @ViewBuilder content: () -> C,
                                  @ViewBuilder label: () -> L) {
        self.title = AnyView(label())
        self.selection = selection
        self.content = AnyView(content())
    }

    var context: MacLayerPickerContext {
        let binding = selection
        return MacLayerPickerContext(selected: AnyHashable(binding.wrappedValue)) { tag in
            if let v = tag.base as? SelectionValue {
                binding.wrappedValue = v
            }
        }
    }

    public var body: some View {
        HStack(spacing: 8) {
            title
            HStack(spacing: 4) { content }
        }
        .environment(\.maclayerPicker, context)
    }
}

public struct PickerStyleShim: Sendable {
    public static let segmented = Self(), menu = Self(), radioGroup = Self(), inline = Self(), automatic = Self(),
        wheel = Self(), palette = Self()
}

extension View {
    public func pickerStyle(_ style: PickerStyleShim) -> some View { self }

    /// Marks a view as a selectable option of an enclosing `Picker`.
    public func tag<V: Hashable>(_ value: V) -> some View {
        TaggedOption(content: self, tag: AnyHashable(value))
    }
}

struct TaggedOption<Content: View>: View {
    var content: Content
    var tag: AnyHashable
    @Environment(\.maclayerPicker) var picker

    var body: some View {
        if let picker {
            let isSelected = picker.selected == tag || (picker.selected?.base as? AnyHashable) == tag
            let select = picker.select
            let t = tag
            Button(action: { select(t) }) {
                HStack(spacing: 4) {
                    if isSelected { Image(systemName: "checkmark", pointSize: 12) }
                    content
                }
                .fixedSize()
            }
        } else {
            content
        }
    }
}

// MARK: - TabView (tabs are shown as titled sections)

public struct TabView: View {
    let content: AnyView
    public init<C: View>(@ViewBuilder content: () -> C) { self.content = AnyView(content()) }
    public init<S: Hashable, C: View>(selection: Binding<S>, @ViewBuilder content: () -> C) {
        self.content = AnyView(content())
    }
    public var body: some View { VStack(alignment: .leading, spacing: 16) { content } }
}

extension View {
    public func tabItem<L: View>(@ViewBuilder _ label: () -> L) -> some View {
        let l = AnyView(label())
        return VStack(alignment: .leading, spacing: 6) {
            l.font(.headline)
            self
        }
    }
}

// MARK: - Toolbar (rendered as a bar above the view)

public struct ToolbarItemPlacement: Sendable {
    public static let automatic = Self(), primaryAction = Self(), navigation = Self(), principal = Self(),
        confirmationAction = Self(), cancellationAction = Self(), destructiveAction = Self(), status = Self(),
        secondaryAction = Self(), bottomBar = Self(), topBarTrailing = Self(), topBarLeading = Self(),
        navigationBarTrailing = Self(), navigationBarLeading = Self()
}

public struct ToolbarItem: View {
    let content: AnyView
    public init<C: View>(id: String = "", placement: ToolbarItemPlacement = .automatic, @ViewBuilder content: () -> C) {
        self.content = AnyView(content())
    }
    public var body: some View { content }
}

public struct ToolbarItemGroup: View {
    let content: AnyView
    public init<C: View>(placement: ToolbarItemPlacement = .automatic, @ViewBuilder content: () -> C) {
        self.content = AnyView(content())
    }
    public var body: some View { HStack(spacing: 6) { content } }
}

public struct ToolbarSpacer: View {
    public init(_ sizing: Any? = nil, placement: ToolbarItemPlacement = .automatic) {}
    public var body: some View { Spacer() }
}

extension View {
    public func toolbar<C: View>(@ViewBuilder content: () -> C) -> some View {
        let items = AnyView(content())
        return VStack(spacing: 0) {
            HStack(spacing: 8) {
                Spacer()
                items
            }
            .padding(6)
            self
        }
    }
    public func toolbar(_ visibility: Any, for bars: Any...) -> some View { self }
}

// MARK: - Alerts with SwiftUI's view-based actions and message

public enum MacLayerAlerts {
    nonisolated(unsafe) static var stack: [Binding<Bool>] = []
    public static func dismissTop() {
        if let top = stack.popLast() { top.wrappedValue = false }
    }
}

extension View {
    public func alert<A: View, M: View>(_ title: String, isPresented: Binding<Bool>,
                                         @ViewBuilder actions: () -> A,
                                         @ViewBuilder message: () -> M) -> some View {
        let a = AnyView(actions()), m = AnyView(message())
        return sheet(isPresented: isPresented) {
            AlertSheet(title: title, isPresented: isPresented, actions: a, message: m)
        }
    }

    public func alert<A: View>(_ title: String, isPresented: Binding<Bool>,
                               @ViewBuilder actions: () -> A) -> some View {
        let a = AnyView(actions())
        return sheet(isPresented: isPresented) {
            AlertSheet(title: title, isPresented: isPresented, actions: a, message: AnyView(EmptyView()))
        }
    }

    public func confirmationDialog<A: View>(_ title: String, isPresented: Binding<Bool>,
                                            titleVisibility: Any? = nil, @ViewBuilder actions: () -> A) -> some View {
        alert(title, isPresented: isPresented, actions: actions)
    }
}

struct AlertSheet: View {
    var title: String
    var isPresented: Binding<Bool>
    var actions: AnyView
    var message: AnyView

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title).font(.headline)
            message
            HStack(spacing: 8) {
                Spacer()
                actions
            }
        }
        .padding(20)
        .onAppear { MacLayerAlerts.stack.append(isPresented) }
    }
}

// MARK: - Scenes

/// macOS Settings scene: becomes a separate window that is not opened at launch.
public func Settings<C: View>(@ViewBuilder content: @escaping () -> C) -> some Scene {
    MacLayerSettings.registered = true
    return Window("Settings", id: MacLayerSettings.windowID, content).defaultLaunchBehavior(.suppressed)
}

public enum MacLayerSettings {
    public static let windowID = "maclayer.settings"
    nonisolated(unsafe) public static var registered = false
}

// MARK: - Xcode previews (ignored)

@MainActor public protocol PreviewProvider {
    associatedtype Previews: View
    static var previews: Previews { get }
}

// MARK: - Slider with SwiftUI's label / step / editing-callback parameters

extension Slider {
    public init<V: BinaryFloatingPoint, L: View>(value: Binding<V>, in range: ClosedRange<V>, step: V.Stride? = nil,
                                                 @ViewBuilder label: () -> L,
                                                 onEditingChanged: @escaping (Bool) -> Void = { _ in })
    where V.Stride: BinaryFloatingPoint {
        self.init(value: value, in: range)
    }
    public init<V: BinaryFloatingPoint>(value: Binding<V>, in range: ClosedRange<V>, step: V.Stride,
                                        onEditingChanged: @escaping (Bool) -> Void = { _ in })
    where V.Stride: BinaryFloatingPoint {
        self.init(value: value, in: range)
    }
}

// MARK: - More SwiftUI views and styles

public struct NavigationView: View {
    let content: AnyView
    public init<C: View>(@ViewBuilder content: () -> C) { self.content = AnyView(content()) }
    public var body: some View { HStack(spacing: 0) { content } }
}

public func SwitchToggleStyle() -> SwiftCrossUI.ToggleStyle { .switch }
public func CheckboxToggleStyle() -> SwiftCrossUI.ToggleStyle { .checkbox }
public func ButtonToggleStyle() -> SwiftCrossUI.ToggleStyle { .button }
public func DefaultToggleStyle() -> SwiftCrossUI.ToggleStyle { .switch }

public struct ProgressViewStyleShim: Sendable {
    public static let linear = Self(), circular = Self(), automatic = Self()
}
public func LinearProgressViewStyle() -> ProgressViewStyleShim { .linear }
public func CircularProgressViewStyle() -> ProgressViewStyleShim { .circular }
public func DefaultProgressViewStyle() -> ProgressViewStyleShim { .automatic }

/// Custom text field styles can't be expressed on the WinUI backend; they are accepted and ignored.
@MainActor public protocol TextFieldStyle {}

extension View {
    public func progressViewStyle(_ style: ProgressViewStyleShim) -> some View { self }
    public func textFieldStyle<S: TextFieldStyle>(_ style: S) -> some View { self }
    public func scaleEffect(_ scale: Double, anchor: Any? = nil) -> some View { self }
    public func scaleEffect(x: Double = 1, y: Double = 1, anchor: Any? = nil) -> some View { self }
    public func rotationEffect(_ angle: Angle, anchor: Any? = nil) -> some View { self }
    public func blur(radius: Double, opaque: Bool = false) -> some View { self }
    public func strikethrough(_ active: Bool = true, color: Color? = nil) -> some View { self }
    public func underline(_ active: Bool = true, color: Color? = nil) -> some View { self }
    public func kerning(_ kerning: Double) -> some View { self }
    public func tracking(_ tracking: Double) -> some View { self }
    public func baselineOffset(_ offset: Double) -> some View { self }
    public func menuStyle(_ style: Any) -> some View { self }
    public func menuIndicator(_ visibility: Any) -> some View { self }
    public func scrollIndicators(_ visibility: Any, axes: Any? = nil) -> some View { self }
    public func dynamicTypeSize(_ size: Any) -> some View { self }
}

extension Shape {
    public func stroke(_ color: Color, lineWidth: Double) -> some StyledShape {
        stroke(color, style: StrokeStyle(width: lineWidth))
    }
}

// MARK: - MenuBarExtra (a menu-bar app becomes a small window on Windows)

/// The app's name as Windows shows it (executable name without .exe).
public enum MacLayerAppInfo {
    public static var name: String {
        let n = ProcessInfo.processInfo.processName
        return n.lowercased().hasSuffix(".exe") ? String(n.dropLast(4)) : n
    }
    static func title(_ t: String) -> String { t.isEmpty ? name : t }
}

public func MenuBarExtra<C: View>(_ title: String, systemImage: String, isInserted: Binding<Bool>? = nil,
                                  @ViewBuilder content: @escaping () -> C) -> some Scene {
    WindowGroup(MacLayerAppInfo.title(title), content)
}

public func MenuBarExtra<C: View>(_ title: String, image: String, isInserted: Binding<Bool>? = nil,
                                  @ViewBuilder content: @escaping () -> C) -> some Scene {
    WindowGroup(MacLayerAppInfo.title(title), content)
}

public func MenuBarExtra<C: View, L: View>(isInserted: Binding<Bool>? = nil, @ViewBuilder content: @escaping () -> C,
                                           @ViewBuilder label: () -> L) -> some Scene {
    WindowGroup(MacLayerAppInfo.name, content)
}

public struct MenuBarExtraStyleShim: Sendable { public static let window = Self(), menu = Self(), automatic = Self() }

extension Scene {
    public func menuBarExtraStyle(_ style: MenuBarExtraStyleShim) -> some Scene { self }
}

// MARK: - Custom style protocols (SwiftUI's protocol form; custom looks are not applied on Windows)

public struct ButtonStyleConfiguration {
    public let label: AnyView
    public let isPressed: Bool
    public let role: ButtonRole?
}

public protocol ButtonStyle {
    associatedtype Body: View
    typealias Configuration = ButtonStyleConfiguration
    func makeBody(configuration: Configuration) -> Body
}

public protocol PrimitiveButtonStyle {
    associatedtype Body: View
    typealias Configuration = ButtonStyleConfiguration
    func makeBody(configuration: Configuration) -> Body
}


public protocol LabelStyle {
    associatedtype Body: View
    func makeBody(configuration: LabelStyleConfiguration) -> Body
}

public struct LabelStyleConfiguration {
    public let title: AnyView
    public let icon: AnyView
}

extension View {
    public func buttonStyle<S: ButtonStyle>(_ style: S) -> some View { self }
    public func buttonStyle<S: PrimitiveButtonStyle>(_ style: S) -> some View { self }
    public func labelStyle<S: LabelStyle>(_ style: S) -> some View { self }
}

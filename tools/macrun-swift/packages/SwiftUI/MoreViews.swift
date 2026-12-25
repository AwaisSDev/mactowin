//
//  MoreViews.swift: dragging and dropping, commands of the keyboard, values of what has the focus, and what is left. (maclayer)
//
//  replaces: Draggable.swift
//

public import AppKit
public import CoreTransferable
public import Foundation
public import Observation
public import OpenCoreGraphicsShims
public import UniformTypeIdentifiers

// MARK: - Dragging

@available(OpenSwiftUI_v1_4, *)
extension View {
    nonisolated public func onDrag(_ data: @escaping () -> NSItemProvider) -> some View { onDrag(data, preview: { self }) }
}

@available(OpenSwiftUI_v4_0, *)
extension View {
    nonisolated public func draggable<T>(_ payload: @autoclosure @escaping () -> T) -> some View where T: Transferable {
        draggable(payload(), preview: { self })
    }

    nonisolated public func draggable<V, T>(_ payload: @autoclosure @escaping () -> T, @ViewBuilder preview: () -> V) -> some View where V: View, T: Transferable {
        onDrag({
            let provider = NSItemProvider()
            provider.register(payload())
            return provider
        }, preview: preview)
    }

    nonisolated public func dropDestination<T>(for payloadType: T.Type = T.self, action: @escaping (_ items: [T], _ location: CGPoint) -> Bool,
                                               isTargeted: @escaping (Bool) -> Void = { _ in }) -> some View where T: Transferable {
        let targeted = TargetedBox(isTargeted)
        return onDrop(of: PayloadTypes.of(T.self) as [UTType], isTargeted: Binding(get: { targeted.is_ }, set: { targeted.set($0) })) { (providers: [NSItemProvider], location: CGPoint) in
            PayloadTypes.load(T.self, providers) { items in if !items.isEmpty { _ = action(items, location) } }
            return !providers.isEmpty
        }
    }
}

private final class TargetedBox: @unchecked Sendable {
    var is_ = false
    let tell: (Bool) -> Void
    init(_ tell: @escaping (Bool) -> Void) { self.tell = tell }

    func set(_ new: Bool) {
        guard new != is_ else { return }
        is_ = new
        tell(new)
    }
}

/// The kinds of data a Transferable type can be made of.
private enum PayloadTypes {
    static func of<T: Transferable>(_ type: T.Type) -> [UTType] {
        if type == String.self { return [.utf8PlainText, .plainText, .text] }
        if type == URL.self { return [.fileURL, .url] }
        if type == Data.self { return [.data] }
        let known = T.importedContentTypes()
        return known.isEmpty ? [.data, .item] : known
    }

    static func load<T: Transferable>(_ type: T.Type, _ providers: [NSItemProvider], _ done: @escaping ([T]) -> Void) {
        let group = DispatchGroup(), lock = NSLock()
        nonisolated(unsafe) var found: [(Int, T)] = []
        for (i, provider) in providers.enumerated() {
            group.enter()
            _ = provider.loadTransferable(type: T.self) { result in
                if case let .success(value) = result {
                    lock.lock()
                    found.append((i, value))
                    lock.unlock()
                }
                group.leave()
            }
        }
        group.notify(queue: .main) { Update.dispatchImmediately(reason: nil) { done(found.sorted { $0.0 < $1.0 }.map(\.1)) } }
    }
}

@available(OpenSwiftUI_v1_4, *)
extension View {
    @available(*, deprecated)
    nonisolated public func onDrop(of supportedTypes: [String], isTargeted: Binding<Bool>?, perform action: @escaping (_ providers: [NSItemProvider]) -> Bool) -> some View {
        onDrop(of: supportedTypes.compactMap { UTType($0) }, isTargeted: isTargeted, perform: action)
    }

    @available(*, deprecated)
    nonisolated public func onDrop(of supportedTypes: [String], isTargeted: Binding<Bool>?, perform action: @escaping (_ providers: [NSItemProvider], _ location: CGPoint) -> Bool) -> some View {
        onDrop(of: supportedTypes.compactMap { UTType($0) }, isTargeted: isTargeted, perform: action)
    }

    @available(*, deprecated)
    nonisolated public func onDrop(of supportedTypes: [String], delegate: any DropDelegate) -> some View {
        onDrop(of: supportedTypes.compactMap { UTType($0) }, delegate: delegate)
    }
}

@available(OpenSwiftUI_v1_4, *)
extension DropInfo {
    @available(*, deprecated)
    public func hasItemsConforming(to types: [String]) -> Bool { hasItemsConforming(to: types.compactMap { UTType($0) }) }

    @available(*, deprecated)
    public func itemProviders(for types: [String]) -> [NSItemProvider] { itemProviders(for: types.compactMap { UTType($0) }) }
}

@available(OpenSwiftUI_v7_0, *)
public struct DragConfiguration: Sendable {
    public struct OperationsWithinApp: Sendable {
        public var allowCopy: Bool
        public var allowMove: Bool
        public var allowDelete: Bool

        public init(allowCopy: Bool = true, allowMove: Bool = false, allowDelete: Bool = false) {
            self.allowCopy = allowCopy
            self.allowMove = allowMove
            self.allowDelete = allowDelete
        }
    }

    public struct OperationsOutsideApp: Sendable {
        public var allowCopy: Bool
        public var allowMove: Bool
        public var allowDelete: Bool

        public init(allowCopy: Bool = true, allowMove: Bool = false, allowDelete: Bool = false) {
            self.allowCopy = allowCopy
            self.allowMove = allowMove
            self.allowDelete = allowDelete
        }
    }

    public var operationsWithinApp: OperationsWithinApp
    public var operationsOutsideApp: OperationsOutsideApp

    public init(operationsWithinApp: OperationsWithinApp = .init(), operationsOutsideApp: OperationsOutsideApp = .init()) {
        self.operationsWithinApp = operationsWithinApp
        self.operationsOutsideApp = operationsOutsideApp
    }

    public init(allowMove: Bool, allowDelete: Bool = false) {
        self.init(operationsWithinApp: .init(allowMove: allowMove, allowDelete: allowDelete), operationsOutsideApp: .init(allowMove: allowMove, allowDelete: allowDelete))
    }
}

@available(OpenSwiftUI_v7_0, *)
extension View {
    nonisolated public func dragConfiguration(_ configuration: DragConfiguration) -> some View { self }
}

// MARK: - Copying and pasting, moving

@available(OpenSwiftUI_v1_0, *)
public enum MoveCommandDirection: Sendable, Equatable, Hashable {
    case up, down, left, right
}

@available(OpenSwiftUI_v1_0, *)
extension View {
    nonisolated public func onMoveCommand(perform action: ((MoveCommandDirection) -> Void)?) -> some View {
        onKeyPress(keys: [.upArrow, .downArrow, .leftArrow, .rightArrow], phases: [.down, .repeat]) { press in
            guard let action else { return .ignored }
            switch press.key {
            case .upArrow: action(.up)
            case .downArrow: action(.down)
            case .leftArrow: action(.left)
            default: action(.right)
            }
            return .handled
        }
    }

    /// What a menu item or a key asks of whatever has the focus.
    nonisolated public func onCommand(_ selector: Selector, perform action: (() -> Void)?) -> some View {
        background(CommandCatcher(commands: action.map { action in [selector: { action() }] } ?? [:]))
    }

    nonisolated public func onCopyCommand(perform payloadAction: (() -> [NSItemProvider])?) -> some View {
        background(CommandCatcher(commands: payloadAction.map { payload in [#selector(NSText.copy(_:)): { Clipboard.write(payload()) }] } ?? [:]))
    }

    nonisolated public func onCutCommand(perform payloadAction: (() -> [NSItemProvider])?) -> some View {
        background(CommandCatcher(commands: payloadAction.map { payload in [#selector(NSText.cut(_:)): { Clipboard.write(payload()) }] } ?? [:]))
    }

    @available(OpenSwiftUI_v2_0, *)
    nonisolated public func onPasteCommand(of supportedContentTypes: [UTType], perform payloadAction: @escaping ([NSItemProvider]) -> Void) -> some View {
        background(CommandCatcher(commands: [#selector(NSText.paste(_:)): { payloadAction(Clipboard.read(supportedContentTypes)) }]))
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func copyable<T>(_ payload: @autoclosure @escaping () -> [T]) -> some View where T: Transferable {
        onCopyCommand { providers(payload()) }
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func cuttable<T>(for payloadType: T.Type = T.self, action: @escaping () -> [T]) -> some View where T: Transferable {
        onCutCommand { providers(action()) }
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func pasteDestination<T>(for payloadType: T.Type = T.self, action: @escaping ([T]) -> Void, validator: @escaping ([T]) -> [T] = { $0 }) -> some View where T: Transferable {
        onPasteCommand(of: PayloadTypes.of(T.self)) { found in PayloadTypes.load(T.self, found) { action(validator($0)) } }
    }
}

private func providers<T: Transferable>(_ items: [T]) -> [NSItemProvider] {
    items.map { item in
        let provider = NSItemProvider()
        provider.register(item)
        return provider
    }
}

private enum Clipboard {
    static func write(_ providers: [NSItemProvider]) {
        let board = NSPasteboard.general
        board.clearContents()
        for provider in providers {
            for type in provider.registeredTypeIdentifiers {
                _ = provider.loadDataRepresentation(forTypeIdentifier: type) { data, _ in
                    guard let data else { return }
                    DispatchQueue.main.async {
                        board.setData(data, forType: NSPasteboard.PasteboardType(type))
                        if UTType(type)?.conforms(to: .plainText) == true { board.setString(String(decoding: data, as: UTF8.self), forType: .string) }
                    }
                }
            }
        }
    }

    static func read(_ types: [UTType]) -> [NSItemProvider] {
        (NSPasteboard.general.pasteboardItems ?? []).compactMap { item in
            let provider = NSItemProvider()
            var any = false
            for type in item.types {
                guard let kind = UTType(type.rawValue), types.contains(where: { kind.conforms(to: $0) }), let data = item.data(forType: type) else { continue }
                provider.registerDataRepresentation(forTypeIdentifier: type.rawValue, visibility: .all) { done in
                    done(data, nil)
                    return nil
                }
                any = true
            }
            return any ? provider : nil
        }
    }
}

/// Stands in the responder chain of its window for commands nobody else takes.
private struct CommandCatcher: NSViewRepresentable {
    var commands: [Selector: () -> Void]

    final class Area: NSView {
        var commands: [Selector: () -> Void] = [:]

        override func hitTest(_ point: NSPoint) -> NSView? { nil }

        override func responds(to selector: Selector!) -> Bool { commands[selector] != nil || super.responds(to: selector) }

        @objc func copy(_ sender: Any?) { run(#selector(NSText.copy(_:))) }
        @objc func cut(_ sender: Any?) { run(#selector(NSText.cut(_:))) }
        @objc func paste(_ sender: Any?) { run(#selector(NSText.paste(_:))) }

        func run(_ selector: Selector) { if let action = commands[selector] { Update.dispatchImmediately(reason: nil) { action() } } }
    }

    func makeNSView(context: Context) -> Area { Area() }

    func updateNSView(_ view: Area, context: Context) { view.commands = commands }
}

// MARK: - Gestures of a trackpad, which never come from a mouse

@available(OpenSwiftUI_v5_0, *)
public struct MagnifyGesture: Gesture {
    public struct Value: Equatable, Sendable {
        public var time: Date
        public var magnification: CGFloat
        public var velocity: CGFloat
        public var startAnchor: UnitPoint
        public var startLocation: CGPoint
    }

    public var minimumScaleDelta: CGFloat

    nonisolated public init(minimumScaleDelta: CGFloat = 0.01) { self.minimumScaleDelta = minimumScaleDelta }

    public var body: some Gesture<Value> {
        DragGesture(minimumDistance: .infinity).map { Value(time: $0.time, magnification: 1, velocity: 0, startAnchor: .center, startLocation: $0.startLocation) }
    }
}

@available(OpenSwiftUI_v1_0, *)
public struct MagnificationGesture: Gesture {
    public typealias Value = CGFloat

    public var minimumScaleDelta: CGFloat

    nonisolated public init(minimumScaleDelta: CGFloat = 0.01) { self.minimumScaleDelta = minimumScaleDelta }

    public var body: some Gesture<CGFloat> { DragGesture(minimumDistance: .infinity).map { _ in 1 } }
}

@available(OpenSwiftUI_v5_0, *)
public struct RotateGesture: Gesture {
    public struct Value: Equatable, Sendable {
        public var time: Date
        public var rotation: Angle
        public var velocity: Angle
        public var startAnchor: UnitPoint
        public var startLocation: CGPoint
    }

    public var minimumAngleDelta: Angle

    nonisolated public init(minimumAngleDelta: Angle = .degrees(1)) { self.minimumAngleDelta = minimumAngleDelta }

    public var body: some Gesture<Value> {
        DragGesture(minimumDistance: .infinity).map { Value(time: $0.time, rotation: .zero, velocity: .zero, startAnchor: .center, startLocation: $0.startLocation) }
    }
}

@available(OpenSwiftUI_v1_0, *)
public struct RotationGesture: Gesture {
    public typealias Value = Angle

    public var minimumAngleDelta: Angle

    nonisolated public init(minimumAngleDelta: Angle = .degrees(1)) { self.minimumAngleDelta = minimumAngleDelta }

    public var body: some Gesture<Angle> { DragGesture(minimumDistance: .infinity).map { _ in .zero } }
}

// MARK: - Inspector

private struct InspectorWidthKey: PreferenceKey {
    static var defaultValue: CGFloat? { nil }
    static func reduce(value: inout CGFloat?, nextValue: () -> CGFloat?) { value = value ?? nextValue() }
}

@available(OpenSwiftUI_v5_0, *)
extension View {
    nonisolated public func inspector<V>(isPresented: Binding<Bool>, @ViewBuilder content: () -> V) -> some View where V: View {
        modifier(InspectorModifier(isPresented: isPresented, inspector: content()))
    }

    nonisolated public func inspectorColumnWidth(_ width: CGFloat) -> some View { preference(key: InspectorWidthKey.self, value: width) }
    nonisolated public func inspectorColumnWidth(min: CGFloat? = nil, ideal: CGFloat, max: CGFloat? = nil) -> some View { preference(key: InspectorWidthKey.self, value: ideal) }
}

private struct InspectorModifier<Inspector: View>: ViewModifier {
    @Binding var isPresented: Bool
    var inspector: Inspector
    @State private var width: CGFloat?

    nonisolated init(isPresented: Binding<Bool>, inspector: Inspector) {
        _isPresented = isPresented
        self.inspector = inspector
    }

    func body(content: Content) -> some View {
        HStack(spacing: 0) {
            content.frame(maxWidth: .infinity, maxHeight: .infinity)
            if isPresented {
                Divider()
                inspector
                    .onPreferenceChange(InspectorWidthKey.self) { width = $0 }
                    .frame(maxHeight: .infinity, alignment: .top)
                    .frame(width: width ?? 260)
            }
        }
    }
}

// MARK: - The rest

@available(OpenSwiftUI_v3_0, *)
extension View {
    nonisolated public func alert<A, M, T>(_ title: Text, isPresented: Binding<Bool>, presenting data: T?, @ViewBuilder actions: (T) -> A, @ViewBuilder message: (T) -> M) -> some View
    where A: View, M: View {
        alert(title, isPresented: isPresented) { data.map { actions($0) } } message: { data.map { message($0) } }
    }

    nonisolated public func alert<A, M, T>(_ titleKey: LocalizedStringKey, isPresented: Binding<Bool>, presenting data: T?, @ViewBuilder actions: (T) -> A, @ViewBuilder message: (T) -> M) -> some View
    where A: View, M: View {
        alert(Text(titleKey), isPresented: isPresented, presenting: data, actions: actions, message: message)
    }

    nonisolated public func alert<A>(_ titleKey: LocalizedStringKey, isPresented: Binding<Bool>, @ViewBuilder actions: () -> A) -> some View where A: View {
        alert(Text(titleKey), isPresented: isPresented, actions: actions) { EmptyView() }
    }

    @_disfavoredOverload
    nonisolated public func alert<S, A>(_ title: S, isPresented: Binding<Bool>, @ViewBuilder actions: () -> A) -> some View where S: StringProtocol, A: View {
        alert(Text(title), isPresented: isPresented, actions: actions) { EmptyView() }
    }

    nonisolated public func alert<A>(_ title: Text, isPresented: Binding<Bool>, @ViewBuilder actions: () -> A) -> some View where A: View {
        alert(title, isPresented: isPresented, actions: actions) { EmptyView() }
    }

    nonisolated public func alert<A, T>(_ titleKey: LocalizedStringKey, isPresented: Binding<Bool>, presenting data: T?, @ViewBuilder actions: (T) -> A) -> some View where A: View {
        alert(Text(titleKey), isPresented: isPresented) { data.map { actions($0) } } message: { EmptyView() }
    }

    @_disfavoredOverload
    nonisolated public func alert<S, A, T>(_ title: S, isPresented: Binding<Bool>, presenting data: T?, @ViewBuilder actions: (T) -> A) -> some View where S: StringProtocol, A: View {
        alert(Text(title), isPresented: isPresented) { data.map { actions($0) } } message: { EmptyView() }
    }
}

@available(OpenSwiftUI_v2_0, *)
extension Menu {
    @available(OpenSwiftUI_v2_0, *)
    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, @ViewBuilder content: () -> Content) where Label == Text, S: StringProtocol {
        self.init(content: content) { Text(title) }
    }
}

@available(OpenSwiftUI_v4_0, *)
extension ImageRenderer {
    public var nsImage: NSImage? {
        guard let picture = cgImage else { return nil }
        return NSImage(cgImage: picture, size: NSSize(width: CGFloat(picture.width) / scale, height: CGFloat(picture.height) / scale))
    }
}

@available(OpenSwiftUI_v4_0, *)
extension LabeledContent where Label == Text, Content: View {
    nonisolated public init(_ titleKey: LocalizedStringKey, @ViewBuilder content: () -> Content) { self.init(content: content) { Text(titleKey) } }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, @ViewBuilder content: () -> Content) where S: StringProtocol { self.init(content: content) { Text(title) } }
}

@available(OpenSwiftUI_v4_0, *)
extension LabeledContent where Label == Text, Content == Text {
    nonisolated public init<F>(_ titleKey: LocalizedStringKey, value: F.FormatInput, format: F) where F: FormatStyle, F.FormatInput: Equatable, F.FormatOutput == String {
        self.init { Text(value, format: format) } label: { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S, F>(_ title: S, value: F.FormatInput, format: F) where S: StringProtocol, F: FormatStyle, F.FormatInput: Equatable, F.FormatOutput == String {
        self.init { Text(value, format: format) } label: { Text(title) }
    }
}

@available(OpenSwiftUI_v4_0, *)
extension LinearGradient {
    nonisolated public init(colors: [Color], startPoint: UnitPoint, endPoint: UnitPoint) { self.init(gradient: Gradient(colors: colors), startPoint: startPoint, endPoint: endPoint) }
    nonisolated public init(stops: [Gradient.Stop], startPoint: UnitPoint, endPoint: UnitPoint) { self.init(gradient: Gradient(stops: stops), startPoint: startPoint, endPoint: endPoint) }
}

@available(OpenSwiftUI_v1_0, *)
extension RadialGradient {
    nonisolated public init(colors: [Color], center: UnitPoint, startRadius: CGFloat, endRadius: CGFloat) {
        self.init(gradient: Gradient(colors: colors), center: center, startRadius: startRadius, endRadius: endRadius)
    }

    nonisolated public init(stops: [Gradient.Stop], center: UnitPoint, startRadius: CGFloat, endRadius: CGFloat) {
        self.init(gradient: Gradient(stops: stops), center: center, startRadius: startRadius, endRadius: endRadius)
    }
}

@available(OpenSwiftUI_v1_0, *)
extension AngularGradient {
    nonisolated public init(colors: [Color], center: UnitPoint, startAngle: Angle, endAngle: Angle) {
        self.init(gradient: Gradient(colors: colors), center: center, startAngle: startAngle, endAngle: endAngle)
    }

    nonisolated public init(stops: [Gradient.Stop], center: UnitPoint, startAngle: Angle, endAngle: Angle) {
        self.init(gradient: Gradient(stops: stops), center: center, startAngle: startAngle, endAngle: endAngle)
    }

    nonisolated public init(colors: [Color], center: UnitPoint, angle: Angle = .zero) { self.init(gradient: Gradient(colors: colors), center: center, angle: angle) }
    nonisolated public init(stops: [Gradient.Stop], center: UnitPoint, angle: Angle = .zero) { self.init(gradient: Gradient(stops: stops), center: center, angle: angle) }
}

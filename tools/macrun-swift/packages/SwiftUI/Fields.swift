//
//  Fields.swift: the other ways to make a text field, searching, and dialogs for files. (mactowin)
//

public import AppKit
public import Foundation
public import UniformTypeIdentifiers

/// A value as text; text that is no value is not taken.
private struct ParsedText<F: ParseableFormatStyle>: Projection where F.FormatOutput == String {
    let format: F

    func get(base: F.FormatInput) -> String { format.format(base) }
    func set(base: inout F.FormatInput, newValue: String) { if let value = try? format.parseStrategy.parse(newValue) { base = value } }

    static func == (a: Self, b: Self) -> Bool { a.format == b.format }
    func hash(into hasher: inout Hasher) { hasher.combine(format) }
}

private struct ParsedOptionalText<F: ParseableFormatStyle>: Projection where F.FormatOutput == String {
    let format: F

    func get(base: F.FormatInput?) -> String { base.map { format.format($0) } ?? "" }
    func set(base: inout F.FormatInput?, newValue: String) { base = newValue.isEmpty ? nil : (try? format.parseStrategy.parse(newValue)) ?? base }

    static func == (a: Self, b: Self) -> Bool { a.format == b.format }
    func hash(into hasher: inout Hasher) { hasher.combine(format) }
}

@available(OpenSwiftUI_v3_0, *)
extension TextField {
    nonisolated public init<F>(value: Binding<F.FormatInput>, format: F, prompt: Text? = nil, @ViewBuilder label: () -> Label)
    where F: ParseableFormatStyle, F.FormatOutput == String {
        self.init(text: value.projecting(ParsedText(format: format)), label: label(), prompt: prompt, parses: { (try? format.parseStrategy.parse($0)) != nil })
    }

    nonisolated public init<F>(value: Binding<F.FormatInput?>, format: F, prompt: Text? = nil, @ViewBuilder label: () -> Label)
    where F: ParseableFormatStyle, F.FormatOutput == String {
        self.init(text: value.projecting(ParsedOptionalText(format: format)), label: label(), prompt: prompt, parses: { $0.isEmpty || (try? format.parseStrategy.parse($0)) != nil })
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public init(text: Binding<String>, prompt: Text? = nil, axis: Axis, @ViewBuilder label: () -> Label) {
        self.init(text: text, label: label(), prompt: prompt, axis: axis)
    }
}

@available(OpenSwiftUI_v3_0, *)
extension TextField where Label == Text {
    @_disfavoredOverload
    nonisolated public init<S, F>(_ title: S, value: Binding<F.FormatInput>, format: F, prompt: Text? = nil)
    where S: StringProtocol, F: ParseableFormatStyle, F.FormatOutput == String {
        self.init(value: value, format: format, prompt: prompt) { Text(title) }
    }

    nonisolated public init<F>(_ titleKey: LocalizedStringKey, value: Binding<F.FormatInput?>, format: F, prompt: Text? = nil)
    where F: ParseableFormatStyle, F.FormatOutput == String {
        self.init(value: value, format: format, prompt: prompt) { Text(titleKey) }
    }

    @_disfavoredOverload
    nonisolated public init<S, F>(_ title: S, value: Binding<F.FormatInput?>, format: F, prompt: Text? = nil)
    where S: StringProtocol, F: ParseableFormatStyle, F.FormatOutput == String {
        self.init(value: value, format: format, prompt: prompt) { Text(title) }
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public init(_ titleKey: LocalizedStringKey, text: Binding<String>, axis: Axis) { self.init(text: text, axis: axis) { Text(titleKey) } }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public init(_ titleKey: LocalizedStringKey, text: Binding<String>, prompt: Text?, axis: Axis) {
        self.init(text: text, prompt: prompt, axis: axis) { Text(titleKey) }
    }

    @available(OpenSwiftUI_v4_0, *)
    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, text: Binding<String>, prompt: Text?, axis: Axis) where S: StringProtocol {
        self.init(text: text, prompt: prompt, axis: axis) { Text(title) }
    }
}

@available(OpenSwiftUI_v1_0, *)
extension SecureField where Label == Text {
    @available(OpenSwiftUI_v3_0, *)
    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, text: Binding<String>, prompt: Text?) where S: StringProtocol { self.init(text: text, prompt: prompt) { Text(title) } }

    @_disfavoredOverload
    nonisolated public init<S>(_ title: S, text: Binding<String>, onCommit: @escaping () -> Void) where S: StringProtocol {
        self.init(text: text, label: Text(title), prompt: nil, onCommit: onCommit)
    }

    @_disfavoredOverload
    @_alwaysEmitIntoClient
    nonisolated public init<S>(_ title: S, text: Binding<String>) where S: StringProtocol { self.init(title, text: text, prompt: nil) }

    @_alwaysEmitIntoClient
    nonisolated public init(_ titleKey: LocalizedStringKey, text: Binding<String>) { self.init(titleKey, text: text, prompt: nil) }
}

@available(OpenSwiftUI_v1_0, *)
extension TextFieldStyle where Self == RoundedBorderTextFieldStyle {
    public static var roundedBorder: RoundedBorderTextFieldStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
extension TextFieldStyle where Self == PlainTextFieldStyle {
    public static var plain: PlainTextFieldStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
extension TextFieldStyle where Self == SquareBorderTextFieldStyle {
    public static var squareBorder: SquareBorderTextFieldStyle { .init() }
}

@available(OpenSwiftUI_v1_0, *)
public struct DefaultTextFieldStyle: TextFieldStyle { nonisolated public init() {} }

@available(OpenSwiftUI_v1_0, *)
extension TextFieldStyle where Self == DefaultTextFieldStyle {
    public static var automatic: DefaultTextFieldStyle { .init() }
}

// MARK: - Searching

@available(OpenSwiftUI_v3_0, *)
public struct SearchFieldPlacement: Sendable {
    let number: Int
    public static let automatic = SearchFieldPlacement(number: 0)
    public static let toolbar = SearchFieldPlacement(number: 1)
    public static let sidebar = SearchFieldPlacement(number: 2)
    @available(OpenSwiftUI_v7_0, *)
    public static let toolbarPrincipal = SearchFieldPlacement(number: 3)
}

@available(OpenSwiftUI_v3_0, *)
public struct DismissSearchAction {
    let action: () -> Void
    public func callAsFunction() { action() }
}

private struct IsSearchingKey: EnvironmentKey {
    static var defaultValue: Bool { false }
}

private struct DismissSearchKey: EnvironmentKey {
    static var defaultValue: DismissSearchAction { .init(action: {}) }
}

@available(OpenSwiftUI_v3_0, *)
extension EnvironmentValues {
    public internal(set) var isSearching: Bool {
        get { self[IsSearchingKey.self] }
        set { self[IsSearchingKey.self] = newValue }
    }

    public internal(set) var dismissSearch: DismissSearchAction {
        get { self[DismissSearchKey.self] }
        set { self[DismissSearchKey.self] = newValue }
    }
}

@available(OpenSwiftUI_v3_0, *)
extension View {
    nonisolated public func searchable(text: Binding<String>, placement: SearchFieldPlacement = .automatic, prompt: Text? = nil) -> some View {
        modifier(SearchModifier(text: text, isPresented: nil, placement: placement, prompt: prompt))
    }

    nonisolated public func searchable(text: Binding<String>, placement: SearchFieldPlacement = .automatic, prompt: LocalizedStringKey) -> some View {
        modifier(SearchModifier(text: text, isPresented: nil, placement: placement, prompt: Text(prompt)))
    }

    @_disfavoredOverload
    nonisolated public func searchable<S>(text: Binding<String>, placement: SearchFieldPlacement = .automatic, prompt: S) -> some View where S: StringProtocol {
        modifier(SearchModifier(text: text, isPresented: nil, placement: placement, prompt: Text(prompt)))
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func searchable(text: Binding<String>, isPresented: Binding<Bool>, placement: SearchFieldPlacement = .automatic, prompt: Text? = nil) -> some View {
        modifier(SearchModifier(text: text, isPresented: isPresented, placement: placement, prompt: prompt))
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func searchable(text: Binding<String>, isPresented: Binding<Bool>, placement: SearchFieldPlacement = .automatic, prompt: LocalizedStringKey) -> some View {
        modifier(SearchModifier(text: text, isPresented: isPresented, placement: placement, prompt: Text(prompt)))
    }

    /// (Suggestions show in a menu under the field on macOS; the field works without.)
    nonisolated public func searchable<S>(text: Binding<String>, placement: SearchFieldPlacement = .automatic, prompt: Text? = nil,
                                          @ViewBuilder suggestions: () -> S) -> some View where S: View {
        modifier(SearchModifier(text: text, isPresented: nil, placement: placement, prompt: prompt))
    }

    @available(OpenSwiftUI_v4_0, *)
    nonisolated public func searchSuggestions<S>(@ViewBuilder _ suggestions: () -> S) -> some View where S: View { self }

    nonisolated public func searchCompletion(_ completion: String) -> some View { self }

    @available(OpenSwiftUI_v6_0, *)
    nonisolated public func searchFocused(_ binding: FocusState<Bool>.Binding) -> some View { environment(\.searchFocus, { binding.wrappedValue }) }
}

private struct SearchFocusKey: EnvironmentKey {
    static var defaultValue: (() -> Bool)? { nil }
}

extension EnvironmentValues {
    fileprivate var searchFocus: (() -> Bool)? {
        get { self[SearchFocusKey.self] }
        set { self[SearchFocusKey.self] = newValue }
    }
}

private struct SearchModifier: ViewModifier {
    @Binding var text: String
    var isPresented: Binding<Bool>?
    var placement: SearchFieldPlacement
    var prompt: Text?
    @State private var field = FieldBox()

    final class FieldBox { weak var view: NSSearchField? }

    nonisolated init(text: Binding<String>, isPresented: Binding<Bool>?, placement: SearchFieldPlacement, prompt: Text?) {
        _text = text
        self.isPresented = isPresented
        self.placement = placement
        self.prompt = prompt
    }

    func body(content: Content) -> some View {
        let field = SearchField(text: $text, prompt: prompt, box: field)
        let inside = content
            .environment(\.isSearching, !text.isEmpty)
            .environment(\.dismissSearch, DismissSearchAction {
                text = ""
                isPresented?.wrappedValue = false
            })
        return Group {
            if placement.number == 2 {
                VStack(spacing: 0) {
                    field.frame(height: 24).padding(.horizontal, 10).padding(.vertical, 6)
                    inside
                }
            } else {
                inside.toolbar {
                    ToolbarItem(placement: ToolbarItemPlacement(kind: placement.number == 3 ? .principal : .search)) { field.frame(width: 180, height: 26) }
                }
            }
        }
        .onChange(of: isPresented?.wrappedValue ?? false) { _, wanted in
            guard wanted else { return }
            DispatchQueue.main.async { [box = self.field] in _ = box.view.map { $0.window?.makeFirstResponder($0) } }
        }
    }
}

private struct SearchField: NSViewRepresentable {
    @Binding var text: String
    var prompt: Text?
    var box: SearchModifier.FieldBox

    final class Coordinator: NSObject, NSSearchFieldDelegate {
        var text: Binding<String>

        init(_ text: Binding<String>) { self.text = text }

        func controlTextDidChange(_ notification: Notification) {
            guard let field = notification.object as? NSSearchField else { return }
            Update.dispatchImmediately(reason: nil) { text.wrappedValue = field.stringValue }
        }

        @objc func searched(_ field: NSSearchField) {
            guard text.wrappedValue != field.stringValue else { return }
            Update.dispatchImmediately(reason: nil) { text.wrappedValue = field.stringValue }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator($text) }

    func makeNSView(context: Context) -> NSSearchField {
        let field = NSSearchField(frame: .zero)
        field.delegate = context.coordinator
        field.target = context.coordinator
        field.action = #selector(Coordinator.searched(_:))
        box.view = field
        return field
    }

    func updateNSView(_ field: NSSearchField, context: Context) {
        context.coordinator.text = $text
        box.view = field
        if field.stringValue != text { field.stringValue = text }
        field.placeholderString = prompt?._resolveText(in: context.environment) ?? "Search"
    }
}

// MARK: - Dialogs for files

@available(OpenSwiftUI_v2_0, *)
extension View {
    nonisolated public func fileImporter(isPresented: Binding<Bool>, allowedContentTypes: [UTType], onCompletion: @escaping (Result<URL, any Error>) -> Void) -> some View {
        modifier(FileDialog(isPresented: isPresented, onCancel: nil) { dialog in
            dialog.open(allowedContentTypes, several: false) { result in
                if case let .success(urls) = result, let url = urls.first { onCompletion(.success(url)) }
            }
        })
    }

    nonisolated public func fileImporter(isPresented: Binding<Bool>, allowedContentTypes: [UTType], allowsMultipleSelection: Bool,
                                         onCompletion: @escaping (Result<[URL], any Error>) -> Void) -> some View {
        modifier(FileDialog(isPresented: isPresented, onCancel: nil) { $0.open(allowedContentTypes, several: allowsMultipleSelection, onCompletion) })
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func fileImporter(isPresented: Binding<Bool>, allowedContentTypes: [UTType], allowsMultipleSelection: Bool,
                                         onCompletion: @escaping (Result<[URL], any Error>) -> Void, onCancellation: @escaping () -> Void) -> some View {
        modifier(FileDialog(isPresented: isPresented, onCancel: onCancellation) { $0.open(allowedContentTypes, several: allowsMultipleSelection, onCompletion) })
    }

    nonisolated public func fileExporter<D>(isPresented: Binding<Bool>, document: D?, contentType: UTType, defaultFilename: String? = nil,
                                            onCompletion: @escaping (Result<URL, any Error>) -> Void) -> some View where D: FileDocument {
        modifier(FileDialog(isPresented: isPresented, onCancel: nil) { dialog in
            dialog.save(contentType, defaultFilename, onCompletion) { url in
                guard let document else { return }
                try document.fileWrapper(configuration: FileDocumentWriteConfiguration(contentType: contentType, existingFile: nil)).write(to: url, options: .atomic, originalContentsURL: nil)
            }
        })
    }

    nonisolated public func fileMover(isPresented: Binding<Bool>, file: URL?, onCompletion: @escaping (Result<URL, any Error>) -> Void) -> some View {
        modifier(FileDialog(isPresented: isPresented, onCancel: nil) { dialog in
            dialog.save(nil, file?.lastPathComponent, onCompletion) { url in if let file { try FileManager.default.moveItem(at: file, to: url) } }
        })
    }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func fileDialogDefaultDirectory(_ defaultDirectory: URL?) -> some View { environment(\.fileDialogDirectory, defaultDirectory) }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func fileDialogMessage(_ message: Text?) -> some View { self }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func fileDialogConfirmationLabel(_ label: Text?) -> some View { self }

    @available(OpenSwiftUI_v5_0, *)
    nonisolated public func fileDialogCustomizationID(_ id: String) -> some View { self }
}

private struct FileDialogDirectoryKey: EnvironmentKey {
    static var defaultValue: URL? { nil }
}

extension EnvironmentValues {
    fileprivate var fileDialogDirectory: URL? {
        get { self[FileDialogDirectoryKey.self] }
        set { self[FileDialogDirectoryKey.self] = newValue }
    }
}

private struct FileDialog: ViewModifier {
    @Binding var isPresented: Bool
    var onCancel: (() -> Void)?
    var show: (Shown) -> Void
    @Environment(\.fileDialogDirectory) private var directory

    nonisolated init(isPresented: Binding<Bool>, onCancel: (() -> Void)?, show: @escaping (Shown) -> Void) {
        _isPresented = isPresented
        self.onCancel = onCancel
        self.show = show
    }

    /// One dialog; it says when it is over.
    struct Shown {
        var directory: URL?
        var over: (Bool) -> Void

        func open(_ types: [UTType], several: Bool, _ done: @escaping (Result<[URL], any Error>) -> Void) {
            let panel = NSOpenPanel()
            panel.allowsMultipleSelection = several
            panel.canChooseDirectories = types.contains { $0 == .folder || $0 == .directory || $0.conforms(to: .directory) }
            panel.canChooseFiles = types.contains { !$0.conforms(to: .directory) }
            panel.allowedFileTypes = types.filter { !$0.conforms(to: .directory) }.map(\.identifier)
            panel.directoryURL = directory
            let ok = panel.runModal() == .OK
            over(ok)
            if ok { done(.success(panel.urls)) }
        }

        func save(_ type: UTType?, _ name: String?, _ done: @escaping (Result<URL, any Error>) -> Void, _ write: (URL) throws -> Void) {
            let panel = NSSavePanel()
            if let type { panel.allowedFileTypes = [type.identifier] }
            panel.nameFieldStringValue = name ?? "Untitled"
            panel.directoryURL = directory
            let ok = panel.runModal() == .OK
            over(ok)
            guard ok, let url = panel.url else { return }
            done(Result { try write(url); return url })
        }
    }

    func body(content: Content) -> some View {
        content.onChange(of: isPresented, initial: true) { _, wanted in
            guard wanted else { return }
            DispatchQueue.main.async {
                show(Shown(directory: directory) { ok in
                    Update.dispatchImmediately(reason: nil) {
                        isPresented = false
                        if !ok { onCancel?() }
                    }
                })
            }
        }
    }
}

// MARK: - Documents

@available(OpenSwiftUI_v2_0, *)
public struct FileDocumentReadConfiguration {
    public let contentType: UTType
    public let file: FileWrapper
}

@available(OpenSwiftUI_v2_0, *)
public struct FileDocumentWriteConfiguration {
    public let contentType: UTType
    public let existingFile: FileWrapper?
}

@available(OpenSwiftUI_v2_0, *)
@preconcurrency
public protocol FileDocument: Sendable {
    static var readableContentTypes: [UTType] { get }
    static var writableContentTypes: [UTType] { get }

    init(configuration: Self.ReadConfiguration) throws

    typealias ReadConfiguration = FileDocumentReadConfiguration

    func fileWrapper(configuration: Self.WriteConfiguration) throws -> FileWrapper

    typealias WriteConfiguration = FileDocumentWriteConfiguration
}

@available(OpenSwiftUI_v2_0, *)
extension FileDocument {
    public static var writableContentTypes: [UTType] { readableContentTypes }
}

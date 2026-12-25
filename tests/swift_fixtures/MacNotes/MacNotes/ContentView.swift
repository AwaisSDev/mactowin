import SwiftUI
import AppKit

struct ContentView: View {
    @EnvironmentObject var store: NoteStore
    @State private var search = ""
    @State private var showingAbout = false
    @AppStorage("showDates") private var showDates = true

    var filtered: [Note] {
        search.isEmpty ? store.notes : store.notes.filter { $0.title.localizedCaseInsensitiveContains(search) }
    }

    var body: some View {
        NavigationSplitView {
            VStack(alignment: .leading, spacing: 8) {
                TextField("Search", text: $search)
                    .textFieldStyle(.roundedBorder)
                List(filtered) { note in
                    Button {
                        withAnimation { store.selection = note.id }
                    } label: {
                        Label(note.title, systemImage: note.pinned ? "pin.fill" : "note.text")
                    }
                    .contextMenu {
                        Button("Delete", role: .destructive) { store.delete(note.id) }
                    }
                }
                .listStyle(.sidebar)
                Text("\(store.pinnedCount) pinned")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .padding(8)
            .navigationSplitViewColumnWidth(min: 180, ideal: 220)
        } detail: {
            if let id = store.selection, let note = store.binding(for: id) {
                NoteEditor(note: note, showDates: showDates)
                    .id(id)
            } else {
                VStack(spacing: 12) {
                    Image("Logo")
                    Image(systemName: "square.and.pencil")
                        .font(.largeTitle)
                    Text("Select a note")
                        .foregroundColor(.secondary)
                }
            }
        }
        .navigationTitle("MacNotes")
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button {
                    store.add()
                } label: {
                    Label("New", systemImage: "plus")
                }
                .help("Create a note")
            }
            ToolbarItem {
                Button("About") { showingAbout = true }
            }
        }
        .alert("About MacNotes", isPresented: $showingAbout) {
            Button("OK", role: .cancel) {}
        } message: {
            Text("A sample macOS app ported with maclayer.")
        }
        .onAppear { logger.debug("ContentView appeared") }
    }
}

struct NoteEditor: View {
    @EnvironmentObject var store: NoteStore
    @State var note: Note
    let showDates: Bool

    var body: some View {
        Form {
            Section("Details") {
                TextField("Title", text: $note.title)
                Toggle("Pinned", isOn: $note.pinned)
                Picker("Priority", selection: $note.priority) {
                    ForEach(Priority.allCases) { p in
                        Text(p.title).tag(p)
                    }
                }
                .pickerStyle(.segmented)
                if showDates {
                    LabeledContent("Created", value: note.created.formatted(date: .abbreviated, time: .shortened))
                }
            }
            Section("Body") {
                TextEditor(text: $note.body)
                    .frame(minHeight: 120)
            }
            HStack {
                Button("Save") { store.update(note) }
                    .keyboardShortcut(.defaultAction)
                    .buttonStyle(.borderedProminent)
                Button("Copy Text") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(note.body, forType: .string)
                }
                Spacer()
                Link("Help", destination: URL(string: "https://example.com/help")!)
            }
        }
        .formStyle(.grouped)
        .padding()
        .onChange(of: note) { _, newValue in store.update(newValue) }
    }
}

#Preview {
    ContentView().environmentObject(NoteStore())
}

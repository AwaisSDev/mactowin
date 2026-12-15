import Foundation
import Combine

enum Priority: String, CaseIterable, Identifiable {
    case low, normal, high
    var id: String { rawValue }
    var title: String { rawValue.capitalized }
}

struct Note: Identifiable, Hashable {
    let id: UUID
    var title: String
    var body: String
    var priority: Priority
    var pinned: Bool
    var created: Date

    init(title: String, body: String = "", priority: Priority = .normal, pinned: Bool = false) {
        self.id = UUID()
        self.title = title
        self.body = body
        self.priority = priority
        self.pinned = pinned
        self.created = Date()
    }
}

final class NoteStore: ObservableObject {
    @Published var notes: [Note] = [
        Note(title: "Welcome", body: "This note app was written for macOS in SwiftUI.", pinned: true),
        Note(title: "Groceries", body: "Milk, eggs, coffee", priority: .high),
        Note(title: "Ideas", body: "Port Swift apps to Windows"),
    ]
    @Published var selection: UUID?

    var pinnedCount: Int { notes.filter(\.pinned).count }

    func add() {
        let note = Note(title: "Untitled \(notes.count + 1)")
        notes.append(note)
        selection = note.id
        logger.info("Added note \(note.title)")
    }

    func delete(_ id: UUID) {
        notes.removeAll { $0.id == id }
        if selection == id { selection = notes.first?.id }
    }

    func binding(for id: UUID) -> Note? {
        notes.first { $0.id == id }
    }

    func update(_ note: Note) {
        if let index = notes.firstIndex(where: { $0.id == note.id }) {
            notes[index] = note
        }
    }
}

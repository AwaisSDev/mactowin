import SwiftUI
import os

let logger = Logger(subsystem: "com.example.MacNotes", category: "app")

@main
struct MacNotesApp: App {
    @StateObject private var store = NoteStore()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(store)
                .frame(minWidth: 700, minHeight: 450)
        }
        .commands {
            CommandMenu("Notes") {
                Button("New Note") { store.add() }
                    .keyboardShortcut("n", modifiers: [.command, .shift])
            }
        }

        Settings {
            SettingsView()
        }
    }
}

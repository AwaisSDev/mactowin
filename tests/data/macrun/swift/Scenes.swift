// A SwiftUI application of several scenes: windows, settings, commands, menus, button styles.
import SwiftUI

struct LoudStyle: ButtonStyle {
  @Environment(\.isEnabled) var isEnabled
  func makeBody(configuration: Configuration) -> some View {
    configuration.label
      .padding(6)
      .background(configuration.isPressed ? Color.red : isEnabled ? Color.yellow : Color.gray)
      .clipShape(Capsule())
  }
}

final class Model: ObservableObject {
  @Published var log: [String] = []
  func say(_ text: String) { log.append(text); print(text) }
}

struct Buttons: View {
  @EnvironmentObject var model: Model
  @Environment(\.openWindow) var openWindow
  @Environment(\.dismiss) var dismiss
  @State private var wraps = true

  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      HStack {
        Button("Default") { model.say("default") }
        Button("Prominent") { model.say("prominent") }.buttonStyle(.borderedProminent)
        Button("Plain") { model.say("plain") }.buttonStyle(.plain)
        Button("Link") { model.say("link") }.buttonStyle(.link)
      }
      HStack {
        Button("Loud") { model.say("loud") }.buttonStyle(LoudStyle())
        Button("Off") { model.say("off") }.disabled(true)
        Button("Delete", role: .destructive) { model.say("delete") }
        Button("Small") { model.say("small") }.controlSize(.small)
        Button("Large") { model.say("large") }.controlSize(.large)
      }
      HStack {
        Menu("Actions") {
          Button("First") { model.say("first") }
          Button { model.say("second") } label: { Label("Second", systemImage: "star") }
          Divider()
          Menu("More") { Button("Deep") { model.say("deep") } }
        }
        Text("Right-click me").contextMenu { Button("Context") { model.say("context") } }
        Button("Other window") { openWindow(id: "other") }
        Button("Enter") { model.say("enter") }.keyboardShortcut(.defaultAction)
      }
      Text(model.log.joined(separator: ", "))
    }
    .padding()
    .navigationTitle("Buttons (\(model.log.count))")
  }
}

@main
struct ScenesApp: App {
  @StateObject private var model = Model()

  var body: some Scene {
    WindowGroup("Scenes") { Buttons().environmentObject(model) }
      .commands {
        CommandMenu("Special") {
          Button("Shout") { model.say("shout") }.keyboardShortcut("k")
          Button("Whisper") { model.say("whisper") }.keyboardShortcut("k", modifiers: [.command, .shift])
        }
        CommandGroup(after: .newItem) { Button("Open Something…") { model.say("open") } }
        CommandGroup(replacing: .help) { }
      }
    Window("Other", id: "other") { Text("The other window").padding(30) }
    Settings { Text("The settings").frame(width: 300, height: 120) }
  }
}

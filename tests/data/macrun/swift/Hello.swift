// A SwiftUI program: text, stacks, a button that counts.
import SwiftUI

struct Counter: View {
  @State private var count = 0
  var body: some View {
    VStack(spacing: 12) {
      Text("Hello from SwiftUI").font(.title).foregroundColor(.blue)
      Text("Pressed \(count) times")
      HStack {
        Button("More") { count += 1 }
        Button("Less") { count -= 1 }
      }
      RoundedRectangle(cornerRadius: 8).fill(Color.orange).frame(width: 200, height: 24)
    }
    .padding(20)
  }
}

@main
struct HelloApp: App {
  var body: some Scene { WindowGroup { Counter() } }
}

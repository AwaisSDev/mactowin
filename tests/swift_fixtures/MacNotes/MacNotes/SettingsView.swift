import SwiftUI

struct SettingsView: View {
    @AppStorage("showDates") private var showDates = true
    @AppStorage("fontSize") private var fontSize = 13.0
    @State private var count = 3

    var body: some View {
        TabView {
            Form {
                Toggle("Show creation dates", isOn: $showDates)
                Slider(value: $fontSize, in: 10...24) { Text("Font size") }
                Stepper("Recent notes: \(count)", value: $count, in: 1...10)
            }
            .tabItem { Label("General", systemImage: "gear") }
        }
        .frame(width: 380, height: 200)
        .padding()
    }
}

struct SettingsView_Previews: PreviewProvider {
    static var previews: some View {
        SettingsView()
    }
}

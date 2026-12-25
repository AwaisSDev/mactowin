// The controls of SwiftUI, one page each.
import SwiftUI

enum Fruit: String, CaseIterable, Identifiable { case apple, banana, cherry; var id: Self { self } }

struct Controls: View {
  @State private var on = true
  @State private var off = false
  @State private var fruit = Fruit.banana
  @State private var level = 0.4
  @State private var count = 3
  @State private var name = "Ada"
  @State private var secret = "abc"
  @State private var notes = "Several\nlines"

  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      HStack {
        Toggle("Checkbox", isOn: $on)
        Toggle("Switch", isOn: $off).toggleStyle(.switch)
        Toggle("Button", isOn: $on).toggleStyle(.button)
      }
      Picker("Fruit", selection: $fruit) { ForEach(Fruit.allCases) { Text($0.rawValue.capitalized) } }
      Picker("Segments", selection: $fruit) { ForEach(Fruit.allCases) { Text($0.rawValue) } }.pickerStyle(.segmented)
      Picker("Radio", selection: $fruit) { ForEach(Fruit.allCases) { Text($0.rawValue) } }.pickerStyle(.radioGroup)
      HStack {
        Slider(value: $level) { Text("Level") }
        Text(level, format: .percent)
      }
      Stepper("Count: \(count)", value: $count, in: 0...5)
      TextField("Name", text: $name)
      SecureField("Secret", text: $secret)
      TextEditor(text: $notes).frame(height: 40)
      HStack { ProgressView(value: level); ProgressView().controlSize(.small) }
      Text("\(String(on)) \(String(off)) \(fruit.rawValue) \(count) \(name)")
    }
    .padding()
    .frame(width: 420)
  }
}

struct Drawing: View {
  @State private var turned = false
  var body: some View {
    VStack(spacing: 12) {
      HStack(spacing: 12) {
        Circle().fill(.red).frame(width: 40, height: 40)
        Circle().stroke(.green, lineWidth: 4).frame(width: 40, height: 40)
        Capsule().fill(LinearGradient(colors: [.blue, .purple], startPoint: .leading, endPoint: .trailing)).frame(width: 80, height: 40)
        Rectangle().fill(.orange).frame(width: 40, height: 40).rotationEffect(.degrees(30))
        Ellipse().fill(.teal).frame(width: 60, height: 40).opacity(0.4)
      }
      HStack(spacing: 12) {
        Image(systemName: "star.fill").foregroundColor(.yellow).font(.largeTitle)
        Text("Shadow").padding(8).background(.white).shadow(radius: 4)
        Text("**Bold** *italic* `code` [link](https://example.com)")
      }
      Text("A longer text that has to be broken into several lines because the frame around it is not wide enough for it.")
        .multilineTextAlignment(.center).frame(width: 220)
      ZStack { Color.gray.opacity(0.2); Text("In front").bold() }.frame(width: 200, height: 40).cornerRadius(8)
      Text("clip me please").padding(6).background(Color.mint).clipShape(RoundedRectangle(cornerRadius: 10)).overlay(RoundedRectangle(cornerRadius: 10).stroke(.black))
      Path { p in p.move(to: .zero); p.addLine(to: CGPoint(x: 60, y: 30)); p.addLine(to: CGPoint(x: 0, y: 30)); p.closeSubpath() }.fill(.pink).frame(width: 60, height: 30)
      Text("scaled").scaleEffect(1.5)
      Divider()
      Label("A label", systemImage: "folder")
    }
    .padding()
  }
}

struct Lists: View {
  @State private var chosen: Int? = 2
  @State private var expanded = true
  var body: some View {
    HStack(alignment: .top) {
      List(selection: $chosen) {
        Section("First") { ForEach(1..<4) { Text("Row \($0)").tag($0) } }
        Section("Second") { ForEach(4..<30) { Label("Row \($0)", systemImage: "doc") } }
      }
      .frame(width: 180, height: 240)
      ScrollView { VStack(alignment: .leading) { ForEach(0..<40) { Text("Line \($0)") } } }.frame(width: 100, height: 240)
      VStack(alignment: .leading) {
        DisclosureGroup("Details", isExpanded: $expanded) { Text("Inside") }
        Form {
          TextField("Mail", text: .constant("a@b.c"))
          Toggle("News", isOn: .constant(true))
        }
        Grid { GridRow { Text("a"); Text("b") }; GridRow { Text("cc"); Text("dd") } }
        Text("Chosen: \(chosen.map(String.init) ?? "-")")
      }
      .frame(width: 200)
    }
    .padding()
  }
}

struct Sidebar: View {
  enum Place: String, CaseIterable, Identifiable { case inbox, drafts, sent; var id: Self { self } }
  @State private var place: Place? = .inbox
  @State private var search = ""
  var body: some View {
    NavigationSplitView {
      List(selection: $place) {
        Section("Mail") { ForEach(Place.allCases) { p in NavigationLink(value: p) { Label(p.rawValue.capitalized, systemImage: "tray") }.badge(p == .inbox ? 3 : 0) } }
      }
      .navigationSplitViewColumnWidth(min: 150, ideal: 180)
    } detail: {
      NavigationStack {
        List(1..<4) { i in NavigationLink("Letter \(i)", value: i) }
          .navigationDestination(for: Int.self) { i in Text("Reading letter \(i)").navigationTitle("Letter \(i)") }
          .navigationTitle(place?.rawValue.capitalized ?? "Nothing")
      }
      .searchable(text: $search)
      .toolbar { ToolbarItem(placement: .primaryAction) { Button("Compose", systemImage: "square.and.pencil") { print("compose") } } }
    }
  }
}

struct Tabs: View {
  @State private var tab = "one"
  var body: some View {
    TabView(selection: $tab) {
      Form { TextField("Name", text: .constant("Ada")); Toggle("Remember", isOn: .constant(true)); Picker("Colour", selection: .constant(1)) { Text("Red").tag(1); Text("Blue").tag(2) }; LabeledContent("Version", value: "1.0") }
        .padding().tabItem { Text("General") }.tag("one")
      Text("Second page").padding(40).tabItem { Label("Other", systemImage: "star") }.tag("two")
    }
    .padding()
  }
}

struct Person: Identifiable { let id: Int; let name: String; let age: Int }

struct Tabular: View {
  @State private var people = [Person(id: 1, name: "Grace", age: 85), Person(id: 2, name: "Ada", age: 36), Person(id: 3, name: "Alan", age: 41)]
  @State private var chosen: Person.ID?
  @State private var order = [KeyPathComparator(\Person.name)]
  var body: some View {
    VStack {
      Table(people, selection: $chosen, sortOrder: $order) {
        TableColumn("Name", value: \.name)
        TableColumn("Age", value: \.age) { Text("\($0.age)") }.width(60)
      }
      .onChange(of: order) { people.sort(using: order) }
      Text("Chosen: \(chosen.map(String.init) ?? "-")")
    }
    .frame(width: 320, height: 200)
  }
}

struct Values: View {
  @State private var date = Date(timeIntervalSince1970: 1_700_000_000)
  @State private var color = Color.orange
  @State private var count = 2
  var body: some View {
    Form {
      DatePicker("Day", selection: $date, displayedComponents: .date)
      DatePicker("When", selection: $date)
      ColorPicker("Colour", selection: $color)
      Stepper("Count: \(count)", value: $count, in: 0...5)
      Gauge(value: 0.6) { Text("Gauge") }
      GroupBox("Box") { Text("In a box") }
      DatePicker("Month", selection: $date, displayedComponents: .date).datePickerStyle(.graphical)
    }
    .padding()
    .environment(\.timeZone, TimeZone(identifier: "UTC")!)
    .environment(\.locale, Locale(identifier: "en_US"))
  }
}

struct Painting: View {
  var body: some View {
    Canvas { context, size in
      context.fill(Path(ellipseIn: CGRect(x: 10, y: 10, width: 80, height: 80)), with: .linearGradient(Gradient(colors: [.yellow, .red]), startPoint: .zero, endPoint: CGPoint(x: 90, y: 90)))
      context.stroke(Path { p in p.move(to: CGPoint(x: 100, y: 90)); p.addLine(to: CGPoint(x: 180, y: 10)) }, with: .color(.blue), lineWidth: 4)
      context.draw(Text("Canvas").font(.title), at: CGPoint(x: 150, y: 110))
      var turned = context
      turned.translateBy(x: 220, y: 50)
      turned.rotate(by: .degrees(45))
      turned.addFilter(.shadow(radius: 4))
      turned.fill(Path(CGRect(x: -20, y: -20, width: 40, height: 40)), with: .color(.green))
      if let symbol = context.resolveSymbol(id: 7) { context.draw(symbol, at: CGPoint(x: 40, y: 115)) }
    } symbols: { Label("Symbol", systemImage: "star.fill").tag(7) }
    .frame(width: 280, height: 140)
  }
}

struct Reading: View {
  var body: some View {
    ScrollViewReader { proxy in
      VStack {
        HStack { Button("Top") { proxy.scrollTo(0, anchor: .top) }; Button("Far") { proxy.scrollTo(900, anchor: .center) } }
        ScrollView {
          LazyVStack(alignment: .leading, spacing: 4) { ForEach(0..<1000) { i in Text("Line number \(i)").frame(height: i % 3 == 0 ? 30 : 18).id(i) } }.padding(8)
        }
        .frame(width: 240, height: 200)
        .background(Color.white)
      }
      .padding()
    }
  }
}

@Observable final class Counter { var count = 0; var other = 0 }

struct Watching: View {
  @State private var counter = Counter()
  var body: some View {
    VStack(spacing: 10) {
      Text("Count \(counter.count)")
      Inner().environment(counter)
    }
    .padding(30)
  }
  struct Inner: View {
    @Environment(Counter.self) private var counter
    var body: some View {
      @Bindable var counter = counter
      Stepper("More", value: $counter.count)
      Button("Add") { counter.count += 1 }
    }
  }
}

/// Things shown through others: a column of clear, a gradient and black, over drawn views and over one of AppKit's.
struct Masks: View {
  struct Fade: View {
    var body: some View {
      VStack(spacing: 0) {
        Color.clear.frame(height: 20)
        LinearGradient(colors: [.black.opacity(0), .black], startPoint: .top, endPoint: .bottom).frame(height: 40)
        Rectangle().fill(Color.black)
      }
    }
  }
  struct Field: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
      let v = NSView(), inner = NSTextField(labelWithString: "inside")
      v.wantsLayer = true
      v.layer?.backgroundColor = NSColor.blue.cgColor
      inner.frame = NSRect(x: 10, y: 10, width: 80, height: 20)
      v.addSubview(inner)
      return v
    }
    func updateNSView(_ v: NSView, context: Context) {}
  }
  var body: some View {
    HStack(spacing: 0) {
      Color.red.frame(width: 100, height: 200).mask(Fade())
      Field().frame(width: 100, height: 200).mask(Fade())
      Color.green.frame(width: 100, height: 200).mask(Circle())
      VStack { Text("row") }.frame(width: 100, height: 200).background(Color.orange).mask { Fade() }
    }
    .background(Color.white)
  }
}

/// Fills with shadows, materials, gradients as the color of text and pictures, and dates.
struct Styles: View {
  let day = Date(timeIntervalSinceReferenceDate: 700_000_000)     // 8 March 2023, 20:26:40 UTC
  var body: some View {
    VStack(spacing: 14) {
      HStack(spacing: 24) {
        RoundedRectangle(cornerRadius: 10).fill(.white).frame(width: 60, height: 60).shadow(color: .black.opacity(0.6), radius: 6, x: 0, y: 4)
        Circle().fill(LinearGradient(colors: [.red, .orange], startPoint: .top, endPoint: .bottom)).frame(width: 60, height: 60)
          .shadow(radius: 8)
        RoundedRectangle(cornerRadius: 10).fill(.yellow.shadow(.drop(color: .black, radius: 4, y: 3))).frame(width: 60, height: 60)
        Capsule().fill(Color.blue).frame(width: 60, height: 30).background(Color.green.opacity(0.4), in: RoundedRectangle(cornerRadius: 4))
      }
      Text("on glass").padding(10).background(Material.regular, in: RoundedRectangle(cornerRadius: 8))
      Text("thin").padding(6).background(Material.ultraThin)
      Text("rainbow").font(.title).foregroundStyle(LinearGradient(colors: [.red, .blue], startPoint: .leading, endPoint: .trailing))
      Image(systemName: "star.fill").foregroundStyle(LinearGradient(colors: [.yellow, .red], startPoint: .top, endPoint: .bottom))
      Text(day, style: .date)
      Text(day, style: .time)
      Text(Date.now.addingTimeInterval(-3661), style: .timer)
      Text(Date.now.addingTimeInterval(-7200), style: .relative)
      Text(Date.now.addingTimeInterval(-90000), style: .offset)
      Text(day...day.addingTimeInterval(5400))
      Text(timerInterval: Date.now...Date.now.addingTimeInterval(125), countsDown: true)
    }
    .environment(\.timeZone, TimeZone(identifier: "UTC")!)
    .environment(\.locale, Locale(identifier: "en_US"))
    .frame(width: 420, height: 520)
    .background(Color(white: 0.92))
  }
}

/// Shapes put together, and links in text.
struct Shapes: View {
  @State var opened = "nothing"
  let square = Path(CGRect(x: 10, y: 10, width: 60, height: 60)), circle = Path(ellipseIn: CGRect(x: 40, y: 40, width: 60, height: 60))
  var body: some View {
    VStack(spacing: 10) {
      HStack(spacing: 0) {
        square.union(circle).fill(.red).frame(width: 110, height: 110)
        square.intersection(circle).fill(.blue).frame(width: 110, height: 110)
        square.subtracting(circle).fill(.green).frame(width: 110, height: 110)
        square.symmetricDifference(circle).stroke(.black, lineWidth: 2).frame(width: 110, height: 110)
      }
      square.offsetBy(dx: 5, dy: -5).lineSubtraction(circle).stroke(.purple, lineWidth: 4).frame(width: 110, height: 110)
      Text("Read [the manual](https://example.com/manual) first").environment(\.openURL, OpenURLAction { opened = $0.absoluteString; return .handled })
      Text("opened \(opened)")
    }
    .frame(width: 460, height: 320).background(Color.white)
  }
}

/// One of AppKit's text fields, without its frame, above a list that takes all the rest.
struct PlainField: NSViewRepresentable {
  @Binding var text: String
  func makeNSView(context: Context) -> NSTextField {
    let field = NSTextField(frame: .zero)
    field.isBordered = false
    field.isBezeled = false
    field.drawsBackground = false
    field.focusRingType = .none
    field.usesSingleLineMode = true
    field.font = .systemFont(ofSize: 13)
    return field
  }
  func updateNSView(_ field: NSTextField, context: Context) { field.stringValue = text }
}

struct Hosted: View {
  @State var text = "query"
  var body: some View {
    VStack(spacing: 0) {
      HStack { PlainField(text: $text).frame(maxWidth: .infinity) }.padding(.horizontal, 9).padding(.vertical, 7)
      Divider()
      ScrollView { VStack(alignment: .leading) { ForEach(0..<30) { Text("row \($0)") } } }
    }
    .frame(width: 300, height: 400).background(Color.yellow)
  }
}

@main
struct GalleryApp: App {
  var body: some Scene {
    WindowGroup {
      switch CommandLine.arguments.last {
      case "drawing": Drawing()
      case "lists": Lists()
      case "sidebar": Sidebar()
      case "tabs": Tabs()
      case "table": Tabular()
      case "values": Values()
      case "canvas": Painting()
      case "reading": Reading()
      case "watching": Watching()
      case "masks": Masks()
      case "hosted": Hosted()
      case "shapes": Shapes()
      case "styles": Styles()
      default: Controls()
      }
    }
  }
}

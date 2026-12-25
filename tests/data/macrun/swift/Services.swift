// The newer half of Foundation's API, connections, sealed messages, marks for the profiler: what programs of today use.
import AppKit
import CryptoKit
import Foundation
import Network
import os

func files() async throws {
  let url = URL.temporaryDirectory.appending(path: "maclayer-\(UUID().uuidString)", directoryHint: .notDirectory)
  try Data("one\n\ntwo\r\nthrée\nlast".utf8).write(to: url)
  var lines: [String] = []
  for try await line in url.lines { lines.append(line) }
  print("lines", lines)
  let handle = try FileHandle(forReadingFrom: url)
  var sum = 0
  for try await byte in handle.bytes { sum += Int(byte) }
  var letters = 0
  for try await _ in url.resourceBytes.characters { letters += 1 }
  print("bytes", sum, letters)
  try FileManager.default.removeItem(at: url)
  let web = URL(string: "https://user@example.com:8080/a%20b/c?q=1#top")!
  print("url", web.path(percentEncoded: false), web.host() ?? "", web.query() ?? "", web.appending(path: "d/e").path(), web.appending(queryItems: [URLQueryItem(name: "x", value: "y")]).query() ?? "")
}

func keys() {
  let mixed: [AnyHashable: Any] = [NSAttributedString.Key("k"): "typed", 5: "number"]
  let objects = mixed as NSDictionary
  print("keys", objects.object(forKey: "k") as? String ?? "-", objects.object(forKey: 5) as? String ?? "-", (objects as! [AnyHashable: Any])["k" as NSString] as? String ?? "-")
  let a = UUID(uuidString: "00000000-0000-0000-0000-000000000001")!, b = UUID(uuidString: "00000000-0000-0000-0000-0000000000FF")!
  print("order", a < b, [b, a].sorted() == [a, b])
}

func notes() async {
  let name = Notification.Name("ping")
  let heard = Task { () -> Int in
    var sum = 0
    for await note in NotificationCenter.default.notifications(named: name) {
      sum += note.userInfo!["n"] as! Int
      if sum == 6 { break }
    }
    return sum
  }
  try? await Task.sleep(nanoseconds: 50_000_000)
  for n in 1...3 { NotificationCenter.default.post(name: name, object: nil, userInfo: ["n": n]) }
  print("notes", await heard.value)
}

func sealed() throws {
  let key = Curve25519.KeyAgreement.PrivateKey(), info = Data("info".utf8)
  var sender = try HPKE.Sender(recipientKey: key.publicKey, ciphersuite: .Curve25519_SHA256_ChachaPoly, info: info)
  let box = try sender.seal(Data("secret".utf8), authenticating: Data("open".utf8))
  var recipient = try HPKE.Recipient(privateKey: key, ciphersuite: .Curve25519_SHA256_ChachaPoly, info: info, encapsulatedKey: sender.encapsulatedKey)
  print("sealed", String(decoding: try recipient.open(box, authenticating: Data("open".utf8)), as: UTF8.self))
  let marks = OSSignposter(subsystem: "test", category: "x"), state = marks.beginInterval("work")
  marks.endInterval("work", state)
  print("marks", marks.isEnabled)
}

func cookies() {
  let url = URL(string: "https://shop.example.com/a/b")!
  let set = HTTPCookie.cookies(withResponseHeaderFields: ["Set-Cookie": "id=7; Path=/; Secure; HttpOnly, theme=dark; Domain=example.com; Path=/a; Max-Age=60"], for: url)
  for cookie in set { HTTPCookieStorage.shared.setCookie(cookie) }
  print("cookies", HTTPCookie.requestHeaderFields(with: HTTPCookieStorage.shared.cookies(for: url)!)["Cookie"] ?? "", HTTPCookieStorage.shared.cookies(for: URL(string: "http://example.com/")!)!.count)
}

func layout() {
  let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 300, height: 100), styleMask: [.titled], backing: .buffered, defer: false)
  let box = NSView(), guide = NSLayoutGuide(), root = window.contentView!
  box.translatesAutoresizingMaskIntoConstraints = false
  root.addSubview(box)
  root.addLayoutGuide(guide)
  NSLayoutConstraint.activate([
    guide.leadingAnchor.constraint(equalTo: root.leadingAnchor), guide.widthAnchor.constraint(equalToConstant: 120), guide.topAnchor.constraint(equalTo: root.topAnchor),
    guide.heightAnchor.constraint(equalToConstant: 10), box.leadingAnchor.constraint(equalTo: guide.trailingAnchor), box.trailingAnchor.constraint(equalTo: root.trailingAnchor),
    box.topAnchor.constraint(equalTo: guide.bottomAnchor), box.bottomAnchor.constraint(equalTo: root.bottomAnchor),
  ])
  window.layoutIfNeeded()
  print("guide", guide.frame, box.frame)
}

nonisolated(unsafe) let queue = DispatchQueue(label: "net")
nonisolated(unsafe) var held: [NWConnection] = []

func network() async {
  await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
    let listener = try! NWListener(using: .tcp)
    func echo(_ c: NWConnection) {
      c.receive(minimumIncompleteLength: 1, maximumLength: 1000) { data, _, end, error in
        if let data { c.send(content: Data("echo ".utf8) + data, completion: .contentProcessed { _ in }) }
        if !end, error == nil { echo(c) } else { print("server sees the end") }
      }
    }
    listener.newConnectionHandler = { c in held.append(c); c.start(queue: queue); echo(c) }
    listener.stateUpdateHandler = { state in
      guard state == .ready, let port = listener.port else { return }
      let c = NWConnection(host: "127.0.0.1", port: port, using: .tcp)
      held.append(c)
      c.stateUpdateHandler = { print("client", $0) }
      c.start(queue: queue)
      c.send(content: Data("hello".utf8), completion: .contentProcessed { print("sent", $0 == nil) })
      c.receive(minimumIncompleteLength: 10, maximumLength: 100) { data, _, _, _ in
        print("client got", String(decoding: data ?? Data(), as: UTF8.self))
        c.send(content: nil, contentContext: .finalMessage, isComplete: true, completion: .contentProcessed { _ in })
        queue.asyncAfter(deadline: .now() + 0.3) {
          c.cancel()
          listener.cancel()
          done.resume()
        }
      }
    }
    listener.start(queue: queue)
  }
}

try await files()
keys()
await notes()
try sealed()
cookies()
layout()
await network()

// Clocks and sleeping tasks; notification centers of one's own.
import Dispatch
import Foundation

func took(_ what: () async throws -> Void) async rethrows -> Double {
  let clock = ContinuousClock(), from = clock.now
  try await what()
  let d = (clock.now - from).components
  return Double(d.seconds) + Double(d.attoseconds) / 1e18
}
func about(_ s: Double, _ want: Double) -> String { s >= want * 0.95 && s < want + 1.5 ? "right" : "wrong: \(s)" }

final class Listener: NSObject {
  var heard: [String] = []
  @objc func hear(_ n: Notification) { heard.append(n.name.rawValue) }
}

enum Main {
  static func main() async throws {
    print("sleep", about(try await took { try await Task.sleep(for: .milliseconds(300)) }, 0.3))
    print("sleep ns", about(try await took { try await Task.sleep(nanoseconds: 200_000_000) }, 0.2))
    print("clock", about(try await took { try await SuspendingClock().sleep(until: .now + .milliseconds(250), tolerance: nil) }, 0.25))
    print("after", about(await took {
      await withCheckedContinuation { c in DispatchQueue.global().asyncAfter(deadline: .now() + 0.25) { c.resume() } }
    }, 0.25))
    let done = DispatchSemaphore(value: 0)
    let from = DispatchTime.now(), timed = done.wait(timeout: .now() + .milliseconds(200))
    let ns = DispatchTime.now().uptimeNanoseconds - from.uptimeNanoseconds
    print("semaphore", timed == .timedOut, about(Double(ns) / 1e9, 0.2))
    var base = mach_timebase_info_data_t()
    mach_timebase_info(&base)
    let ticks = Double(mach_absolute_time()) * Double(base.numer) / Double(base.denom), now = Double(DispatchTime.now().uptimeNanoseconds)
    print("ticks", base.numer, base.denom, abs(ticks - now) < 1e9)

    let mine = NotificationCenter(), main = NotificationCenter.default, a = Notification.Name("a"), b = Notification.Name("b")
    let l = Listener(), m = Listener()
    mine.addObserver(l, selector: #selector(Listener.hear), name: nil, object: nil)
    main.addObserver(m, selector: #selector(Listener.hear), name: a, object: nil)
    main.addObserver(m, selector: #selector(Listener.hear), name: b, object: nil)
    let relay = main.addObserver(forName: a, object: nil, queue: nil) { mine.post(name: $0.name, object: $0.object) }
    main.post(name: a, object: nil)
    mine.post(name: b, object: nil)
    main.removeObserver(m, name: a, object: nil)
    main.post(name: a, object: nil)
    main.post(name: b, object: nil)
    main.removeObserver(relay)
    main.post(name: a, object: nil)
    print("mine", l.heard, "main", m.heard)
  }
}

try await Main.main()

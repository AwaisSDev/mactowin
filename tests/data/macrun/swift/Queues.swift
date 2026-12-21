// Dispatch from Swift: captured values, groups, barriers, sync's place in the queue, work items
// (waited for, cancelled, performed, followed by another), suspension and delays.
import Dispatch

let q = DispatchQueue(label: "work", attributes: .concurrent), g = DispatchGroup()
var log: [Int] = []
for i in 1...3 { q.async(group: g) { log.append(i) } }
print("group", g.wait(timeout: .now() + 5) == .success, log)
for i in 11...13 { q.async { log.append(i) } }
q.sync(flags: .barrier) { log.append(0) }
print("barrier", log)

log = []
let one = DispatchWorkItem { log.append(100) }
q.sync(execute: one)
let two = DispatchWorkItem { log.append(200) }
two.notify(queue: q) { log.append(201) }
q.async(execute: two)
two.wait()
q.sync(flags: .barrier) { }
let three = DispatchWorkItem { log.append(300) }
three.cancel()
q.sync(execute: three)
let four = DispatchWorkItem { log.append(400) }
four.perform()
print("items", log, three.isCancelled)

log = []
let serial = DispatchQueue(label: "serial")
serial.suspend()
for i in 1...3 { serial.async { log.append(i) } }
print("suspended", log)
serial.resume()
serial.sync { log.append(4) }
print("resumed", log)

log = []
let done = DispatchSemaphore(value: 0)
q.asyncAfter(deadline: .now() + 0.15) { log.append(2); done.signal() }
q.asyncAfter(deadline: .now() + 0.05) { log.append(1); done.signal() }
print("early", log, done.wait(timeout: .now() + 0.01) == .timedOut)
done.wait(); done.wait()
print("delayed", log)

final class Token { deinit { print("released") } }
func capture() { let t = Token(); q.async { _ = t; print("ran") } }
capture()
q.sync(flags: .barrier) { }
print("end")

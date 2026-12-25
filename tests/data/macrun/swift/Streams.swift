// Combine: subjects, operators, @Published, timers, notifications, schedulers, futures, URL sessions' and key-value publishers.
import Combine
import Foundation

final class Model: ObservableObject {
  @Published var count = 0
  @Published var name = "a"
}
final class Watched: NSObject { @objc dynamic var size = 1 }
enum Trouble: Error { case some }

var bag = Set<AnyCancellable>()
let numbers = PassthroughSubject<Int, Never>()
numbers.filter { $0 % 2 == 0 }.map { "n\($0)" }.scan("") { $0 + $1 }.sink { print("scan", $0) }.store(in: &bag)
for i in 1...6 { numbers.send(i) }

let current = CurrentValueSubject<Int, Trouble>(3)
current.combineLatest(numbers.setFailureType(to: Trouble.self)).map { $0 * $1 }.sink(receiveCompletion: { print("ended", $0) }, receiveValue: { print("latest", $0) }).store(in: &bag)
numbers.send(10)
current.send(4)
current.send(completion: .failure(.some))

let model = Model()
var changes = 0
model.objectWillChange.sink { changes += 1 }.store(in: &bag)
model.$name.removeDuplicates().collect(3).sink { print("names", $0) }.store(in: &bag)
for n in ["a", "b", "b", "c"] { model.name = n }
model.count += 1
print("changes", changes)

[3, 1, 2].publisher.sort().sink { print("sorted", $0) }.store(in: &bag)
extension Publisher { func sort() -> AnyPublisher<[Output], Failure> where Output: Comparable { collect().map { $0.sorted() }.eraseToAnyPublisher() } }
Just(5).delay(for: .milliseconds(20), scheduler: DispatchQueue.main).sink { print("later", $0) }.store(in: &bag)
Future<String, Trouble> { done in DispatchQueue.global().async { done(.success("future")) } }.replaceError(with: "x").receive(on: RunLoop.main)
  .sink { print($0, Thread.isMainThread) }.store(in: &bag)
let zipped = Publishers.Zip(["a", "b", "c"].publisher, (1...2).publisher)
zipped.map { $0 + String($1) }.collect().sink { print("zip", $0) }.store(in: &bag)

NotificationCenter.default.publisher(for: .init("Hello")).compactMap { $0.userInfo?["n"] as? Int }.sink { print("notified", $0) }.store(in: &bag)
NotificationCenter.default.post(name: .init("Hello"), object: nil, userInfo: ["n": 7])

let watched = Watched()
watched.publisher(for: \.size).sink { print("size", $0) }.store(in: &bag)
watched.size = 9

Just(Data(#"{"a": [1, 2]}"#.utf8)).decode(type: [String: [Int]].self, decoder: JSONDecoder()).sink(receiveCompletion: { _ in }, receiveValue: { print("json", $0) }).store(in: &bag)
Fail<Int, Trouble>(error: .some).catch { _ in Just(1) }.sink { print("caught", $0) }.store(in: &bag)
let start = Date()
Timer.publish(every: 0.03, on: .main, in: .common).autoconnect().prefix(3).collect().sink { print("ticks", $0.count, Date().timeIntervalSince(start) > 0.08); CFRunLoopStop(CFRunLoopGetMain()) }.store(in: &bag)
let busy = PassthroughSubject<Int, Never>()
busy.debounce(for: .milliseconds(10), scheduler: RunLoop.main).sink { print("calm", $0) }.store(in: &bag)
busy.send(1); busy.send(2)
CFRunLoopRun()
let cancel = numbers.sink { print("never", $0) }
cancel.cancel()
numbers.send(1)
print("done")

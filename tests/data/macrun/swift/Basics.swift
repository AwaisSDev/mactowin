struct Point: CustomStringConvertible {
    var x: Int, y: Int
    var description: String { "(\(x), \(y))" }
}
class Animal { func speak() -> String { "..." } }
final class Dog: Animal { override func speak() -> String { "Woof" } }
let pts = (1...3).map { Point(x: $0, y: $0 * $0) }
print("Hello from Swift on macOS ABI:", pts)
var counts: [String: Int] = [:]
for w in "the quick the lazy the end".split(separator: " ") { counts[String(w), default: 0] += 1 }
print(counts.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: ","))
let animals: [Animal] = [Animal(), Dog()]
print(animals.map { $0.speak() })
enum E: Error { case bad(Int) }
do { throw E.bad(42) } catch { print("caught", error) }

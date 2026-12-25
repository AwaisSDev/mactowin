// Objects that are made and forgotten, and some that are kept: in variables, arrays, dictionaries, threads.
import Foundation

final class Holder: NSObject { var text = NSString(string: ""); var list: NSArray = []; var table: NSMutableDictionary = [:] }

let holder = Holder()
var kept: [NSString] = []
let shared = NSMutableArray()
func churn(_ n: Int) -> Int {
    var total = 0
    for i in 0..<n {
        let s = NSString(string: "number \(i) of many")
        let a = NSArray(array: [s, NSNumber(value: i), NSURL(string: "https://example.com/\(i)")!])
        let d = NSDictionary(objects: [a, s], forKeys: ["list" as NSString, "text" as NSString])
        total += (d["list"] as! NSArray).count + (d["text"] as! NSString).length
        if i % 5000 == 0 {
            kept.append(s)
            shared.add(d)
            holder.text = NSString(string: "held \(i)")
            holder.list = a
            holder.table.setObject(a, forKey: s)
        }
    }
    return total
}
print("sum", churn(60_000))
print("kept", kept.map { $0 as String }.joined(separator: ", "))
print("held", holder.text, holder.list, holder.table.count)
for d in shared { print("shared", (d as! NSDictionary)["text"]!, ((d as! NSDictionary)["list"] as! NSArray)[2]) }

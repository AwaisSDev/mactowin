import Foundation

let env = ProcessInfo.processInfo.environment
print("HOME set:", env["HOME"] != nil, "count>0:", !env.isEmpty)
let s: NSString = "hello" as NSString
print(s.length, (s as String).uppercased())
let arr: NSArray = [1, 2, 3] as NSArray
print("NSArray count", arr.count)
let nums = arr as! [Int]
print(nums.map { $0 * 10 })
let d = ["a": 1, "b": 2] as NSDictionary
print("dict", d.count, d["b"] as! Int)
let back = d as! [String: Int]
print(back.sorted { $0.key < $1.key })
let n = NSNumber(value: 3.5)
print("number", n.doubleValue, n as! Double)
NSLog("hi %@ %d", "there", 42)
let e = NSError(domain: "demo", code: 7, userInfo: nil)
do { throw e } catch let err as NSError { print("NSError", err.domain, err.code) }

// Property wrappers whose behaviour SwiftCrossUI's @State already covers.
// SPDX-License-Identifier: MIT
import SwiftCrossUI

/// SwiftCrossUI's @State observes ObservableObject and @Observable classes.
public typealias StateObject<Value> = State<Value>
public typealias ObservedObject<Value> = State<Value>

/// SwiftUI's `@EnvironmentObject var store: Store`, backed by SwiftCrossUI's
/// type-keyed environment objects (`.environmentObject(store)` / `.environment(store)`).
@propertyWrapper
public struct EnvironmentObject<ObjectType: ObservableObject>: DynamicProperty {
    final class Storage: @unchecked Sendable { var object: ObjectType? }
    let storage = Storage()

    public init() {}

    public var wrappedValue: ObjectType {
        guard let object = storage.object else {
            fatalError("No \(ObjectType.self) found in the environment. Add .environmentObject(...) to an ancestor view.")
        }
        return object
    }

    public var projectedValue: Bindable<ObjectType> { Bindable(wrappedValue) }

    public func update(with environment: EnvironmentValues, previousValue: Self?) {
        storage.object = environment[observable: ObjectType.self]
    }
}

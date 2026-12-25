// ConduitList.swift: a subject's subscribers, told in the order they came. (maclayer; it takes the place of OpenCombine's file, which
// has them in a Set, whose order is another one in every run)

/// Objects in the order they were added; adding and removing take no time however many there are.
internal struct ConduitQueue<Element: AnyObject>: Sequence {
    private var slots: [Element?] = []
    private var places: [ObjectIdentifier: Int] = [:]

    internal mutating func insert(_ element: Element) {
        guard places.updateValue(slots.count, forKey: ObjectIdentifier(element)) == nil else {
            return remakePlaces()                                    // (it was there already, and stays where it was)
        }
        slots.append(element)
    }

    internal mutating func remove(_ element: Element) {
        guard let place = places.removeValue(forKey: ObjectIdentifier(element)) else { return }
        slots[place] = nil
        if slots.count > 16, places.count * 2 < slots.count {
            slots.removeAll { $0 == nil }
            remakePlaces()
        }
    }

    private mutating func remakePlaces() {
        places.removeAll(keepingCapacity: true)
        for (place, element) in slots.enumerated() {
            if let element { places[ObjectIdentifier(element)] = place }
        }
    }

    internal func makeIterator() -> some IteratorProtocol<Element> {
        slots.lazy.compactMap { $0 }.makeIterator()
    }
}

internal enum ConduitList<Output, Failure: Error> {
    case empty
    case single(ConduitBase<Output, Failure>)
    case many(ConduitQueue<ConduitBase<Output, Failure>>)
}

extension ConduitList: HasDefaultValue {
    init() { self = .empty }
}

extension ConduitList {
    internal mutating func insert(_ conduit: ConduitBase<Output, Failure>) {
        switch self {
        case .empty:
            self = .single(conduit)
        case .single(let first):
            guard first !== conduit else { return }
            var queue = ConduitQueue<ConduitBase<Output, Failure>>()
            queue.insert(first)
            queue.insert(conduit)
            self = .many(queue)
        case .many(var queue):
            self = .empty                                            // (so that there is one owner, and no copy)
            queue.insert(conduit)
            self = .many(queue)
        }
    }

    internal func forEach(_ body: (ConduitBase<Output, Failure>) throws -> Void) rethrows {
        switch self {
        case .empty: break
        case .single(let conduit): try body(conduit)
        case .many(let queue): try queue.forEach(body)
        }
    }

    internal mutating func remove(_ conduit: ConduitBase<Output, Failure>) {
        switch self {
        case .single(let only):
            if only === conduit { self = .empty }
        case .empty:
            break
        case .many(var queue):
            self = .empty
            queue.remove(conduit)
            self = .many(queue)
        }
    }
}

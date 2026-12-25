// mactowin's Swift Foundation overlay: CharacterSet.
//
// The public declarations follow Apple's Foundation overlay (Swift 5.3, Apache-2.0 with the runtime
// library exception) so the mangled names match. Apple's implementation sits on private
// CoreFoundation calls; this one keeps an NSCharacterSet, and a mutable copy of it from the first change on.

@_exported import Foundation

private final class __CharacterSetBox {
    let set: NSCharacterSet
    let own: NSMutableCharacterSet?                     // the same, if it is ours to change
    init(_ set: NSCharacterSet) { self.set = set; own = nil }
    init(own set: NSMutableCharacterSet) { self.set = set; own = set }
}

private func _mutable(_ set: NSCharacterSet) -> NSMutableCharacterSet {
    return set.mutableCopy() as! NSMutableCharacterSet
}

private func _nsRange(_ lower: Unicode.Scalar, _ upperExclusive: UInt32) -> NSRange {
    return NSRange(location: Int(lower.value), length: Int(upperExclusive) - Int(lower.value))
}

public struct CharacterSet : ReferenceConvertible, Equatable, Hashable, SetAlgebra {
    public typealias ReferenceType = NSCharacterSet

    private var _box: __CharacterSetBox

    private init(_reference reference: NSCharacterSet) {
        _box = __CharacterSetBox(reference.copy() as! NSCharacterSet)
    }

    /// One nobody else can change.
    private init(_constant set: NSCharacterSet) { _box = __CharacterSetBox(set) }

    private var _set: NSCharacterSet { return _box.set }

    private mutating func _unique() -> NSMutableCharacterSet {
        if isKnownUniquelyReferenced(&_box), let own = _box.own { return own }
        let own = _mutable(_box.set)
        _box = __CharacterSetBox(own: own)
        return own
    }

    public init() {
        _box = __CharacterSetBox(own: NSMutableCharacterSet())
    }

    public init(charactersIn range: Range<Unicode.Scalar>) {
        self.init(_reference: NSCharacterSet(range: _nsRange(range.lowerBound, range.upperBound.value)))
    }

    public init(charactersIn range: ClosedRange<Unicode.Scalar>) {
        self.init(_reference: NSCharacterSet(range: _nsRange(range.lowerBound, range.upperBound.value + 1)))
    }

    public init(charactersIn string: __shared String) {
        self.init(_reference: NSCharacterSet(charactersIn: string))
    }

    public init(bitmapRepresentation data: __shared Data) {
        self.init(_reference: NSCharacterSet(bitmapRepresentation: data))
    }

    public init?(contentsOfFile file: __shared String) {
        guard let data = try? Data(contentsOf: URL(fileURLWithPath: file)) else { return nil }
        self.init(bitmapRepresentation: data)
    }

    public static var controlCharacters : CharacterSet { return CharacterSet(_constant: NSCharacterSet.controlCharacters as NSCharacterSet) }
    public static var whitespaces : CharacterSet { return CharacterSet(_constant: NSCharacterSet.whitespaces as NSCharacterSet) }
    public static var whitespacesAndNewlines : CharacterSet { return CharacterSet(_constant: NSCharacterSet.whitespacesAndNewlines as NSCharacterSet) }
    public static var decimalDigits : CharacterSet { return CharacterSet(_constant: NSCharacterSet.decimalDigits as NSCharacterSet) }
    public static var letters : CharacterSet { return CharacterSet(_constant: NSCharacterSet.letters as NSCharacterSet) }
    public static var lowercaseLetters : CharacterSet { return CharacterSet(_constant: NSCharacterSet.lowercaseLetters as NSCharacterSet) }
    public static var uppercaseLetters : CharacterSet { return CharacterSet(_constant: NSCharacterSet.uppercaseLetters as NSCharacterSet) }
    public static var nonBaseCharacters : CharacterSet { return CharacterSet(_constant: NSCharacterSet.nonBaseCharacters as NSCharacterSet) }
    public static var alphanumerics : CharacterSet { return CharacterSet(_constant: NSCharacterSet.alphanumerics as NSCharacterSet) }
    public static var decomposables : CharacterSet { return CharacterSet(_constant: NSCharacterSet.decomposables as NSCharacterSet) }
    public static var illegalCharacters : CharacterSet { return CharacterSet(_constant: NSCharacterSet.illegalCharacters as NSCharacterSet) }
    @available(*, unavailable, renamed: "punctuationCharacters")
    public static var punctuation : CharacterSet { return punctuationCharacters }
    public static var punctuationCharacters : CharacterSet { return CharacterSet(_constant: NSCharacterSet.punctuationCharacters as NSCharacterSet) }
    public static var capitalizedLetters : CharacterSet { return CharacterSet(_constant: NSCharacterSet.capitalizedLetters as NSCharacterSet) }
    public static var symbols : CharacterSet { return CharacterSet(_constant: NSCharacterSet.symbols as NSCharacterSet) }
    public static var newlines : CharacterSet { return CharacterSet(_constant: NSCharacterSet.newlines as NSCharacterSet) }
    public static var urlUserAllowed : CharacterSet { return CharacterSet(_constant: NSCharacterSet.urlUserAllowed as NSCharacterSet) }
    public static var urlPasswordAllowed : CharacterSet { return CharacterSet(_constant: NSCharacterSet.urlPasswordAllowed as NSCharacterSet) }
    public static var urlHostAllowed : CharacterSet { return CharacterSet(_constant: NSCharacterSet.urlHostAllowed as NSCharacterSet) }
    public static var urlPathAllowed : CharacterSet { return CharacterSet(_constant: NSCharacterSet.urlPathAllowed as NSCharacterSet) }
    public static var urlQueryAllowed : CharacterSet { return CharacterSet(_constant: NSCharacterSet.urlQueryAllowed as NSCharacterSet) }
    public static var urlFragmentAllowed : CharacterSet { return CharacterSet(_constant: NSCharacterSet.urlFragmentAllowed as NSCharacterSet) }

    public var bitmapRepresentation: Data {
        return _set.bitmapRepresentation
    }

    public var inverted : CharacterSet {
        return CharacterSet(_reference: _set.inverted as NSCharacterSet)
    }

    public func hasMember(inPlane plane: UInt8) -> Bool {
        return _set.hasMemberInPlane(plane)
    }

    public mutating func insert(charactersIn range: Range<Unicode.Scalar>) {
        _unique().addCharacters(in: _nsRange(range.lowerBound, range.upperBound.value))
    }

    public mutating func insert(charactersIn range: ClosedRange<Unicode.Scalar>) {
        _unique().addCharacters(in: _nsRange(range.lowerBound, range.upperBound.value + 1))
    }

    public mutating func remove(charactersIn range: Range<Unicode.Scalar>) {
        _unique().removeCharacters(in: _nsRange(range.lowerBound, range.upperBound.value))
    }

    public mutating func remove(charactersIn range: ClosedRange<Unicode.Scalar>) {
        _unique().removeCharacters(in: _nsRange(range.lowerBound, range.upperBound.value + 1))
    }

    public mutating func insert(charactersIn string: String) {
        _unique().addCharacters(in: string)
    }

    public mutating func remove(charactersIn string: String) {
        _unique().removeCharacters(in: string)
    }

    public mutating func invert() {
        _unique().invert()
    }

    @discardableResult
    public mutating func insert(_ character: Unicode.Scalar) -> (inserted: Bool, memberAfterInsert: Unicode.Scalar) {
        let present = contains(character)
        _unique().addCharacters(in: _nsRange(character, character.value + 1))
        return (!present, character)
    }

    @discardableResult
    public mutating func update(with character: Unicode.Scalar) -> Unicode.Scalar? {
        let present = contains(character)
        _unique().addCharacters(in: _nsRange(character, character.value + 1))
        return present ? character : nil
    }

    @discardableResult
    public mutating func remove(_ character: Unicode.Scalar) -> Unicode.Scalar? {
        guard contains(character) else { return nil }
        _unique().removeCharacters(in: _nsRange(character, character.value + 1))
        return character
    }

    public func contains(_ member: Unicode.Scalar) -> Bool {
        return _set.longCharacterIsMember(member.value)
    }

    public func union(_ other: CharacterSet) -> CharacterSet {
        var result = self
        result.formUnion(other)
        return result
    }

    public mutating func formUnion(_ other: CharacterSet) {
        _unique().formUnion(with: other)
    }

    public func intersection(_ other: CharacterSet) -> CharacterSet {
        var result = self
        result.formIntersection(other)
        return result
    }

    public mutating func formIntersection(_ other: CharacterSet) {
        _unique().formIntersection(with: other)
    }

    public func subtracting(_ other: CharacterSet) -> CharacterSet {
        return intersection(other.inverted)
    }

    public mutating func subtract(_ other: CharacterSet) {
        self = subtracting(other)
    }

    public func symmetricDifference(_ other: CharacterSet) -> CharacterSet {
        return union(other).subtracting(intersection(other))
    }

    public mutating func formSymmetricDifference(_ other: CharacterSet) {
        self = symmetricDifference(other)
    }

    public func isSuperset(of other: CharacterSet) -> Bool {
        return _set.isSuperset(of: other)
    }

    public func hash(into hasher: inout Hasher) {
        hasher.combine(bitmapRepresentation)
    }

    public static func ==(lhs : CharacterSet, rhs: CharacterSet) -> Bool {
        return lhs._set === rhs._set || lhs.bitmapRepresentation == rhs.bitmapRepresentation
    }
}

extension CharacterSet : _ObjectiveCBridgeable {
    public static func _getObjectiveCType() -> Any.Type {
        return NSCharacterSet.self
    }

    @_semantics("convertToObjectiveC")
    public func _bridgeToObjectiveC() -> NSCharacterSet {
        return _set.copy() as! NSCharacterSet
    }

    public static func _forceBridgeFromObjectiveC(_ input: NSCharacterSet, result: inout CharacterSet?) {
        result = CharacterSet(_reference: input)
    }

    public static func _conditionallyBridgeFromObjectiveC(_ input: NSCharacterSet, result: inout CharacterSet?) -> Bool {
        result = CharacterSet(_reference: input)
        return true
    }

    @_effects(readonly)
    public static func _unconditionallyBridgeFromObjectiveC(_ source: NSCharacterSet?) -> CharacterSet {
        guard let src = source else { return CharacterSet() }
        return CharacterSet(_reference: src)
    }
}

extension CharacterSet : CustomStringConvertible, CustomDebugStringConvertible {
    public var description: String {
        return _set.description
    }

    public var debugDescription: String {
        return _set.debugDescription
    }
}

extension NSCharacterSet : _HasCustomAnyHashableRepresentation {
    @nonobjc
    public func _toCustomAnyHashable() -> AnyHashable? {
        return AnyHashable(self as CharacterSet)
    }
}

extension CharacterSet : Codable {
    private enum CodingKeys : Int, CodingKey {
        case bitmap
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let bitmap = try container.decode(Data.self, forKey: .bitmap)
        self.init(bitmapRepresentation: bitmap)
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(self.bitmapRepresentation, forKey: .bitmap)
    }
}

// mactowin's Swift Foundation overlay: NSLocalizedString, String(localized:) and String.LocalizationValue.
//
// The declarations follow Apple's Foundation interface (macOS 12 for String.LocalizationValue), so the
// mangled names match what compiled programs call.

@_exported import Foundation

public func NSLocalizedString(_ key: String, tableName: String? = nil, bundle: Bundle = Bundle.main,
                              value: String = "", comment: String) -> String {
    return bundle.localizedString(forKey: key, value: value, table: tableName)
}

/// A type a localized string's interpolation can format with a printf specifier.
public protocol _FormatSpecifiable : Equatable {
    associatedtype _Arg : CVarArg
    var _arg: _Arg { get }
    var _specifier: String { get }
}

extension Int : _FormatSpecifiable {
    public var _arg: Int { return self }
    public var _specifier: String { return "%lld" }
}

extension Int32 : _FormatSpecifiable {
    public var _arg: Int32 { return self }
    public var _specifier: String { return "%d" }
}

extension Int64 : _FormatSpecifiable {
    public var _arg: Int64 { return self }
    public var _specifier: String { return "%lld" }
}

extension UInt : _FormatSpecifiable {
    public var _arg: UInt { return self }
    public var _specifier: String { return "%llu" }
}

extension UInt32 : _FormatSpecifiable {
    public var _arg: UInt32 { return self }
    public var _specifier: String { return "%u" }
}

extension UInt64 : _FormatSpecifiable {
    public var _arg: UInt64 { return self }
    public var _specifier: String { return "%llu" }
}

extension Double : _FormatSpecifiable {
    public var _arg: Double { return self }
    public var _specifier: String { return "%lf" }
}

extension Float : _FormatSpecifiable {
    public var _arg: Float { return self }
    public var _specifier: String { return "%f" }
}

@available(macOS 12, iOS 15, tvOS 15, watchOS 8, *)
extension String {
    public struct LocalizationValue : Equatable, ExpressibleByStringInterpolation {
        internal var key: String
        internal var arguments: [String]          // the interpolated values, already formatted

        public init(_ value: String) {
            self.key = value
            self.arguments = []
        }

        public init(stringLiteral value: String) {
            self.init(value)
        }

        public init(stringInterpolation: StringInterpolation) {
            self.key = stringInterpolation.key
            self.arguments = stringInterpolation.arguments
        }

        public struct StringInterpolation : StringInterpolationProtocol {
            internal var key: String = ""
            internal var arguments: [String] = []

            public init(literalCapacity: Int, interpolationCount: Int) {
                key.reserveCapacity(literalCapacity + 2 * interpolationCount)
            }

            public mutating func appendLiteral(_ literal: String) {
                key += literal.replacingOccurrences(of: "%", with: "%%")
            }

            public mutating func appendInterpolation(_ string: String) {
                key += "%@"
                arguments.append(string)
            }

            public mutating func appendInterpolation<T : _FormatSpecifiable>(_ value: T) {
                key += value._specifier
                arguments.append(String(format: value._specifier, value._arg))
            }

            public mutating func appendInterpolation<T : _FormatSpecifiable>(_ value: T, specifier: String) {
                key += specifier
                arguments.append(String(format: specifier, value._arg))
            }

            public mutating func appendInterpolation<T : ReferenceConvertible>(_ value: T) {
                key += "%@"
                arguments.append(value.description)
            }
        }

        /// The key's format with each interpolation's text filled in (the localized format comes first).
        internal func resolve(_ format: String) -> String {
            var out = ""
            var args = arguments.makeIterator()
            var chars = Substring(format)
            while let i = chars.firstIndex(of: "%") {
                out += chars[..<i]
                chars = chars[chars.index(after: i)...]
                guard let c = chars.first else { break }
                if c == "%" {
                    out += "%"
                    chars = chars.dropFirst()
                    continue
                }
                // skip the specifier: flags, width, precision, length, then the conversion letter
                var j = chars.startIndex
                while j < chars.endIndex, !chars[j].isLetter || "hlqLzjt".contains(chars[j]) {
                    if chars[j] == "@" { break }
                    j = chars.index(after: j)
                }
                if j < chars.endIndex { j = chars.index(after: j) }
                out += args.next() ?? ""
                chars = chars[j...]
            }
            out += chars
            return out
        }
    }

    public init(localized keyAndValue: LocalizationValue, table: String? = nil, bundle: Bundle? = nil,
                locale: Locale = .current, comment: StaticString? = nil) {
        let b = bundle ?? Bundle.main
        let format = b.localizedString(forKey: keyAndValue.key, value: keyAndValue.key, table: table)
        self = keyAndValue.resolve(format)
    }

    public init(localized key: StaticString, defaultValue: LocalizationValue, table: String? = nil,
                bundle: Bundle? = nil, locale: Locale = .current, comment: StaticString? = nil) {
        let b = bundle ?? Bundle.main
        let k = key.withUTF8Buffer { String(decoding: $0, as: UTF8.self) }
        let format = b.localizedString(forKey: k, value: defaultValue.key, table: table)
        self = defaultValue.resolve(format)
    }
}

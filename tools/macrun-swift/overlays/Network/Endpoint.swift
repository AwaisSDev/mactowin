// Network.framework's names for the other side: addresses, hosts, ports, endpoints; errors, parameters and the
// browser for services on the local network (which finds none here).
import Darwin
import Dispatch
import Foundation
@_exported import Security

// ---------------------------------------------------------------------------- addresses

public protocol IPAddress {
    var rawValue: Data { get }
    init?(_ rawValue: Data, _ interface: NWInterface?)
    init?(_ string: String)
    var interface: NWInterface? { get }
    var isLoopback: Bool { get }
    var isLinkLocal: Bool { get }
    var isMulticast: Bool { get }
}

private func number(_ s: Substring, _ radix: Int, _ most: Int) -> Int? {
    guard !s.isEmpty, s.count <= 5, let n = Int(s, radix: radix), n >= 0, n <= most else { return nil }
    return n
}

private func fourBytes(_ s: Substring) -> [UInt8]? {
    let parts = s.split(separator: ".", omittingEmptySubsequences: false)
    guard parts.count == 4 else { return nil }
    var out: [UInt8] = []
    for p in parts {
        guard let n = number(p, 10, 255) else { return nil }
        out.append(UInt8(n))
    }
    return out
}

public struct IPv4Address: IPAddress, Hashable, CustomDebugStringConvertible {
    internal let bytes: [UInt8]
    public let interface: NWInterface?
    internal init(bytes: [UInt8]) {
        self.bytes = bytes
        interface = nil
    }
    public init?(_ rawValue: Data, _ interface: NWInterface? = nil) {
        guard rawValue.count == 4 else { return nil }
        bytes = [UInt8](rawValue)
        self.interface = interface
    }
    public init?(_ string: String) {
        guard let b = fourBytes(Substring(string)) else { return nil }
        bytes = b
        interface = nil
    }
    public var rawValue: Data { return Data(bytes) }
    public static let any = IPv4Address(bytes: [0, 0, 0, 0])
    public static let broadcast = IPv4Address(bytes: [255, 255, 255, 255])
    public static let loopback = IPv4Address(bytes: [127, 0, 0, 1])
    public static let allHostsGroup = IPv4Address(bytes: [224, 0, 0, 1])
    public static let allRoutersGroup = IPv4Address(bytes: [224, 0, 0, 2])
    public static let allReportsGroup = IPv4Address(bytes: [224, 0, 0, 22])
    public static let mdnsGroup = IPv4Address(bytes: [224, 0, 0, 251])
    public var isLoopback: Bool { return bytes[0] == 127 }
    public var isLinkLocal: Bool { return bytes[0] == 169 && bytes[1] == 254 }
    public var isMulticast: Bool { return bytes[0] & 0xF0 == 224 }
    public var debugDescription: String { return bytes.map { String($0) }.joined(separator: ".") }
    public static func == (a: IPv4Address, b: IPv4Address) -> Bool { return a.bytes == b.bytes && a.interface == b.interface }
    public func hash(into hasher: inout Hasher) { hasher.combine(bytes) }
}

public struct IPv6Address: IPAddress, Hashable, CustomDebugStringConvertible {
    public enum Scope: UInt8 {
        case nodeLocal = 1
        case linkLocal = 2
        case siteLocal = 5
        case organizationLocal = 8
        case global = 14
    }
    internal let bytes: [UInt8]
    public let interface: NWInterface?
    internal init(bytes: [UInt8]) {
        self.bytes = bytes
        interface = nil
    }
    public init?(_ rawValue: Data, _ interface: NWInterface? = nil) {
        guard rawValue.count == 16 else { return nil }
        bytes = [UInt8](rawValue)
        self.interface = interface
    }
    public init?(_ string: String) {
        let text = string.split(separator: "%", omittingEmptySubsequences: false)[0]
        // at most one "::", which stands for as many zeros as are missing
        var halves: [Substring] = [text]
        if let gap = text.range(of: "::") {
            halves = [text[..<gap.lowerBound], text[gap.upperBound...]]
        }
        var out: [[UInt8]] = []
        for half in halves {
            var b: [UInt8] = []
            let groups = half.isEmpty ? [] : half.split(separator: ":", omittingEmptySubsequences: false)
            for (i, g) in groups.enumerated() {
                if i == groups.count - 1, let four = fourBytes(g) {
                    b += four
                } else if g.count <= 4, let n = number(g, 16, 0xFFFF) {
                    b += [UInt8(n >> 8), UInt8(n & 255)]
                } else {
                    return nil
                }
            }
            out.append(b)
        }
        let n = out.reduce(0) { $0 + $1.count }
        if out.count == 1 {
            guard n == 16 else { return nil }
            bytes = out[0]
        } else {
            guard n <= 14 else { return nil }
            bytes = out[0] + [UInt8](repeating: 0, count: 16 - n) + out[1]
        }
        interface = nil
    }
    public var rawValue: Data { return Data(bytes) }
    private static func ending(_ last: UInt8, _ first: [UInt8] = [0, 0]) -> IPv6Address {
        return IPv6Address(bytes: first + [UInt8](repeating: 0, count: 13) + [last])
    }
    public static let any = ending(0)
    public static let broadcast = ending(0)
    public static let loopback = ending(1)
    public static let nodeLocalNodes = ending(1, [0xFF, 1])
    public static let linkLocalNodes = ending(1, [0xFF, 2])
    public static let linkLocalRouters = ending(2, [0xFF, 2])
    public static let mdnsGroup = ending(0xFB, [0xFF, 2])
    public var isAny: Bool { return bytes.allSatisfy { $0 == 0 } }
    public var isLoopback: Bool { return self.bytes == IPv6Address.loopback.bytes }
    public var isIPv4Compatabile: Bool { return bytes[..<12].allSatisfy { $0 == 0 } && !isAny && !isLoopback }
    public var isIPv4Mapped: Bool { return bytes[..<10].allSatisfy { $0 == 0 } && bytes[10] == 255 && bytes[11] == 255 }
    public var asIPv4: IPv4Address? {
        return isIPv4Mapped || isIPv4Compatabile ? IPv4Address(bytes: [UInt8](bytes[12...])) : nil
    }
    public var is6to4: Bool { return bytes[0] == 0x20 && bytes[1] == 2 }
    public var isLinkLocal: Bool { return bytes[0] == 0xFE && bytes[1] & 0xC0 == 0x80 }
    public var isMulticast: Bool { return bytes[0] == 0xFF }
    public var multicastScope: Scope? { return isMulticast ? Scope(rawValue: bytes[1] & 15) : nil }
    public var isUniqueLocal: Bool { return bytes[0] & 0xFE == 0xFC }
    public var debugDescription: String {
        let groups = (0..<8).map { Int(bytes[2 * $0]) << 8 | Int(bytes[2 * $0 + 1]) }
        var best = 0..<0, i = 0                             // the longest run of zeros is left out
        while i < 8 {
            var j = i
            while j < 8 && groups[j] == 0 { j += 1 }
            if j - i > max(1, best.count) { best = i..<j }
            i = max(j, i + 1)
        }
        func written(_ r: Range<Int>) -> String { return groups[r].map { String($0, radix: 16) }.joined(separator: ":") }
        return best.isEmpty ? written(0..<8) : written(0..<best.lowerBound) + "::" + written(best.upperBound..<8)
    }
    public static func == (a: IPv6Address, b: IPv6Address) -> Bool { return a.bytes == b.bytes && a.interface == b.interface }
    public func hash(into hasher: inout Hasher) { hasher.combine(bytes) }
}

// ---------------------------------------------------------------------------- endpoints

public enum NWEndpoint: Hashable, CustomDebugStringConvertible {
    public enum Host: Hashable, CustomDebugStringConvertible, ExpressibleByStringLiteral {
        public typealias StringLiteralType = String
        case name(String, NWInterface?)
        case ipv4(IPv4Address)
        case ipv6(IPv6Address)
        public init(stringLiteral: StringLiteralType) { self.init(stringLiteral) }
        public init(_ string: String) {
            if let a = IPv4Address(string) {
                self = .ipv4(a)
            } else if let a = IPv6Address(string) {
                self = .ipv6(a)
            } else {
                self = .name(string, nil)
            }
        }
        public var interface: NWInterface? {
            switch self {
            case .name(_, let i): return i
            case .ipv4(let a): return a.interface
            case .ipv6(let a): return a.interface
            }
        }
        public var debugDescription: String {
            switch self {
            case .name(let s, _): return s
            case .ipv4(let a): return a.debugDescription
            case .ipv6(let a): return a.debugDescription
            }
        }
    }
    public struct Port: Hashable, CustomDebugStringConvertible, ExpressibleByIntegerLiteral, RawRepresentable {
        public typealias IntegerLiteralType = UInt16
        public let rawValue: UInt16
        public init?(rawValue: UInt16) { self.rawValue = rawValue }
        public init(integerLiteral value: UInt16) { rawValue = value }
        public init?(_ service: String) {
            let known: [String: UInt16] = ["ssh": 22, "smtp": 25, "http": 80, "pop": 110, "imap": 143, "https": 443, "imaps": 993, "socks": 1080]
            guard let n = UInt16(service) ?? known[service] else { return nil }
            rawValue = n
        }
        public static let any: Port = 0
        public static let ssh: Port = 22
        public static let smtp: Port = 25
        public static let http: Port = 80
        public static let pop: Port = 110
        public static let imap: Port = 143
        public static let https: Port = 443
        public static let imaps: Port = 993
        public static let socks: Port = 1080
        public var debugDescription: String { return String(rawValue) }
    }
    case hostPort(host: Host, port: Port)
    case service(name: String, type: String, domain: String, interface: NWInterface?)
    case unix(path: String)
    case url(URL)
    public var interface: NWInterface? {
        switch self {
        case .hostPort(let host, _): return host.interface
        case .service(_, _, _, let i): return i
        default: return nil
        }
    }
    public var debugDescription: String {
        switch self {
        case .hostPort(let host, let port): return "\(host.debugDescription):\(port.debugDescription)"
        case .service(let name, let type, let domain, _): return "\(name).\(type).\(domain)"
        case .unix(let path): return path
        case .url(let url): return url.absoluteString
        }
    }
}

// ---------------------------------------------------------------------------- errors

public enum NWError: Error, Equatable, CustomDebugStringConvertible, CustomStringConvertible, CustomNSError {
    case posix(POSIXErrorCode)
    case dns(Int32)
    case tls(Int32)
    case wifiAware(Int32)
    public static var errorDomain: String { return "Network.NWError" }
    public var errorCode: Int {
        switch self {
        case .posix(let code): return Int(code.rawValue)
        case .dns(let n), .tls(let n), .wifiAware(let n): return Int(n)
        }
    }
    public var description: String { return debugDescription }
    public var debugDescription: String {
        switch self {
        case .posix(let code): return "POSIXErrorCode(rawValue: \(code.rawValue))"
        case .dns(let n): return "DNSError(\(n))"
        case .tls(let n): return "TLSError(\(n))"
        case .wifiAware(let n): return "WiFiAwareError(\(n))"
        }
    }
}

// ---------------------------------------------------------------------------- parameters

open class NWProtocolOptions {
    internal init() {}
}

public class NWProtocolDefinition: Equatable, CustomDebugStringConvertible {
    public let name: String
    internal init(name: String) { self.name = name }
    public static func == (a: NWProtocolDefinition, b: NWProtocolDefinition) -> Bool { return a === b }
    public var debugDescription: String { return name }
}

public class NWProtocolTLS {
    public static let definition = NWProtocolDefinition(name: "tls")
    public class Options: NWProtocolOptions {
        /// What the C functions of Security (sec_protocol_options_...) set.
        public let securityProtocolOptions: sec_protocol_options_t = OS_sec_protocol_options()
        public override init() { super.init() }

        /// The name the certificate is to have, when it is not the host's.
        internal var serverName: String? { return maclayer_tls_options(securityProtocolOptions, 0).map { String(cString: $0) } }
        /// Whether the program looks at the certificate itself.
        internal var anyCertificate: Bool { return maclayer_tls_options(securityProtocolOptions, 1) != nil }
    }
}

@_silgen_name("maclayer_tls_options")
private func maclayer_tls_options(_ options: sec_protocol_options_t, _ what: Int) -> UnsafePointer<CChar>?

public class NWProtocolTCP {
    public static let definition = NWProtocolDefinition(name: "tcp")
    public class Options: NWProtocolOptions {
        public var noDelay = false
        public var noPush = false
        public var noOptions = false
        public var enableKeepalive = false
        public var keepaliveCount = 0
        public var keepaliveIdle = 0
        public var keepaliveInterval = 0
        public var maximumSegmentSize = 0
        public var connectionTimeout = 0
        public var persistTimeout = 0
        public var connectionDropTime = 0
        public var retransmitFinDrop = false
        public var disableAckStretching = false
        public var enableFastOpen = false
        public var disableECN = false
        public override init() { super.init() }
    }
}

public class NWProtocolUDP {
    public static let definition = NWProtocolDefinition(name: "udp")
    public class Options: NWProtocolOptions {
        public var preferNoChecksum = false
        public override init() { super.init() }
    }
}

public final class NWParameters: CustomDebugStringConvertible {
    public final class ProtocolStack {
        public var applicationProtocols: [NWProtocolOptions] = []
        public var transportProtocol: NWProtocolOptions?
        public var internetProtocol: NWProtocolOptions?
    }
    public let defaultProtocolStack = ProtocolStack()
    public var requiredInterfaceType: NWInterface.InterfaceType = .other
    public var requiredInterface: NWInterface?
    public var requiredLocalEndpoint: NWEndpoint?
    public var prohibitConstrainedPaths = false
    public var prohibitExpensivePaths = false
    public var prohibitedInterfaceTypes: [NWInterface.InterfaceType]?
    public var prohibitedInterfaces: [NWInterface]?
    public var preferNoProxies = false
    public var allowLocalEndpointReuse = false
    public var acceptLocalOnly = false
    public var includePeerToPeer = false
    public var allowFastOpen = false
    public init() {}
    public init(tls: NWProtocolTLS.Options?, tcp: NWProtocolTCP.Options = NWProtocolTCP.Options()) {
        defaultProtocolStack.applicationProtocols = tls.map { [$0] } ?? []
        defaultProtocolStack.transportProtocol = tcp
    }
    public init(dtls: NWProtocolTLS.Options?, udp: NWProtocolUDP.Options = NWProtocolUDP.Options()) {
        defaultProtocolStack.applicationProtocols = dtls.map { [$0] } ?? []
        defaultProtocolStack.transportProtocol = udp
    }
    public static var tls: NWParameters { return NWParameters(tls: NWProtocolTLS.Options()) }
    public static var dtls: NWParameters { return NWParameters(dtls: NWProtocolTLS.Options()) }
    public static var tcp: NWParameters { return NWParameters(tls: nil) }
    public static var udp: NWParameters { return NWParameters(dtls: nil) }
    public func copy() -> NWParameters {
        let p = NWParameters()
        p.defaultProtocolStack.applicationProtocols = defaultProtocolStack.applicationProtocols
        p.defaultProtocolStack.transportProtocol = defaultProtocolStack.transportProtocol
        p.requiredLocalEndpoint = requiredLocalEndpoint
        p.includePeerToPeer = includePeerToPeer
        p.acceptLocalOnly = acceptLocalOnly
        p.preferNoProxies = preferNoProxies
        return p
    }
    public var debugDescription: String { return "NWParameters" }
}

public struct ProxyConfiguration: Hashable {
    internal let endpoint: NWEndpoint
    internal let kind: String
    internal let secure: Bool
    public var allowFailover = false
    public var excludedDomains: [String] = []
    public var matchDomains: [String] = []
    public init(httpCONNECTProxy proxyEndpoint: NWEndpoint, tlsOptions: NWProtocolTLS.Options? = nil) {
        (endpoint, kind, secure) = (proxyEndpoint, "http", tlsOptions != nil)
    }
    public init(socksv5Proxy proxyEndpoint: NWEndpoint) { (endpoint, kind, secure) = (proxyEndpoint, "socks", false) }
    public mutating func applyCredential(username: String, password: String) {}
}

// ---------------------------------------------------------------------------- services nearby

public struct NWTXTRecord: Hashable {
    internal var values: [String: String]
    public init(_ dictionary: [String: String]) { values = dictionary }
    public init() { values = [:] }
    public var dictionary: [String: String] { return values }
    public subscript(key: String) -> String? {
        get { return values[key] }
        set { values[key] = newValue }
    }
}

public final class NWBrowser: CustomDebugStringConvertible {
    public enum State: Equatable {
        case setup
        case ready
        case failed(NWError)
        case cancelled
        case waiting(NWError)
    }
    public enum Descriptor {
        case bonjour(type: String, domain: String?)
        case bonjourWithTXTRecord(type: String, domain: String?)
        case applicationService(name: String)
    }
    public struct Result: Hashable {
        public enum Metadata: Hashable {
            case none
            case bonjour(NWTXTRecord)
        }
        public enum Change: Hashable {
            public struct Flags: OptionSet, Hashable {
                public let rawValue: UInt
                public init(rawValue: UInt) { self.rawValue = rawValue }
                public static let identical = Flags([])
                public static let interfaceAdded = Flags(rawValue: 1)
                public static let interfaceRemoved = Flags(rawValue: 2)
                public static let metadataChanged = Flags(rawValue: 4)
            }
            case identical
            case added(Result)
            case removed(Result)
            case changed(old: Result, new: Result, flags: Flags)
        }
        public let endpoint: NWEndpoint
        public let interfaces: [NWInterface]
        public let metadata: Metadata
    }
    public let descriptor: Descriptor
    public let parameters: NWParameters
    public private(set) var state: State = .setup
    public private(set) var queue: DispatchQueue?
    public var stateUpdateHandler: ((_ newState: State) -> Void)?
    public var browseResultsChangedHandler: ((_ newResults: Set<Result>, _ changes: Set<Result.Change>) -> Void)?
    public var browseResults: Set<Result> { return [] }
    public init(for descriptor: Descriptor, using parameters: NWParameters) {
        self.descriptor = descriptor
        self.parameters = parameters
    }
    private func become(_ new: State) {
        guard let queue = queue else { return }
        queue.async { [self] in
            guard state != .cancelled else { return }
            state = new
            stateUpdateHandler?(new)
        }
    }
    public func start(queue: DispatchQueue) {
        guard self.queue == nil else { return }
        self.queue = queue
        become(.ready)
    }
    public func cancel() { become(.cancelled) }
    public var debugDescription: String { return "NWBrowser" }
}

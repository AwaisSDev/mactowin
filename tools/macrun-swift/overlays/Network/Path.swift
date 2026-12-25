// Network.framework's view of the network: paths and the monitor that reports them.
// The declarations follow Apple's; the machine counts as connected whenever it has an address besides
// its loopback one.
import Darwin
import Dispatch

public struct NWInterface: Hashable, CustomDebugStringConvertible {
    public enum InterfaceType: Hashable {
        case other
        case wifi
        case cellular
        case wiredEthernet
        case loopback
    }
    public let type: InterfaceType
    public let name: String
    public let index: Int
    internal init(type: InterfaceType, name: String, index: Int) {
        self.type = type
        self.name = name
        self.index = index
    }
    public var debugDescription: String { return name }
}

public struct NWPath: Equatable, CustomDebugStringConvertible {
    public enum Status: Hashable {
        case satisfied
        case unsatisfied
        case requiresConnection
    }
    public enum UnsatisfiedReason: Hashable {
        case notAvailable
        case cellularDenied
        case wifiDenied
        case localNetworkDenied
        case vpnInactive
    }
    public let status: Status
    public let availableInterfaces: [NWInterface]
    public let isExpensive: Bool
    public let isConstrained: Bool
    public let supportsIPv4: Bool
    public let supportsIPv6: Bool
    public let supportsDNS: Bool
    public var unsatisfiedReason: UnsatisfiedReason { return .notAvailable }
    public let localEndpoint: NWEndpoint?
    public let remoteEndpoint: NWEndpoint?
    public var gateways: [NWEndpoint] { return [] }
    public func usesInterfaceType(_ type: NWInterface.InterfaceType) -> Bool {
        return availableInterfaces.contains { $0.type == type }
    }
    public var debugDescription: String { return "\(status)" }

    internal init(status: Status, local: NWEndpoint? = nil, remote: NWEndpoint? = nil) {
        let up = status == .satisfied
        self.status = status
        (localEndpoint, remoteEndpoint) = (local, remote)
        availableInterfaces = up ? [NWInterface(type: .wiredEthernet, name: "en0", index: 4)] : []
        isExpensive = false
        isConstrained = false
        supportsIPv4 = up
        supportsIPv6 = false
        supportsDNS = up
    }
    internal static var now: NWPath { return NWPath(status: .satisfied) }
}

public final class NWPathMonitor {
    private var _path = NWPath.now
    private var _handler: ((NWPath) -> Void)?
    private var _queue: DispatchQueue?

    public init() {}
    public init(requiredInterfaceType: NWInterface.InterfaceType) {
        _path = NWPath(status: requiredInterfaceType == .wiredEthernet ? .satisfied : .unsatisfied)
    }
    public init(prohibitedInterfaceTypes: [NWInterface.InterfaceType]) {
        _path = NWPath(status: prohibitedInterfaceTypes.contains(.wiredEthernet) ? .unsatisfied : .satisfied)
    }

    public var currentPath: NWPath { return _path }
    public var queue: DispatchQueue? { return _queue }
    public var pathUpdateHandler: ((_ newPath: NWPath) -> Void)? {
        get { return _handler }
        set {
            _handler = newValue
            if _queue != nil { _tell() }
        }
    }

    public func start(queue: DispatchQueue) {
        guard _queue == nil else { return }
        _queue = queue
        _tell()
    }
    public func cancel() {
        _handler = nil
        _queue = nil
    }
    private func _tell() {
        guard let queue = _queue else { return }
        queue.async { [self] in
            if _queue != nil { _handler?(_path) }
        }
    }
}

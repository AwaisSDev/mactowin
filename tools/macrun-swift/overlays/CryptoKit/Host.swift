// What swift-crypto does with BoringSSL, done by maclayer's host (maclayer/macrun/cryptokit.py). The names of the types
// are the ones swift-crypto's own files use for its implementation. This file is maclayer's.
import Darwin
import Foundation

/// The host's answer to an operation on some byte strings: how many bytes it wrote to `out`, or a negative number.
@_silgen_name("maclayer_crypto")
private func maclayer_crypto(_ operation: UnsafePointer<CChar>, _ parts: UnsafePointer<Int>, _ count: Int,
                             _ out: UnsafeMutableRawPointer?, _ capacity: Int) -> Int

@_silgen_name("arc4random_buf")
private func arc4random_buf(_ out: UnsafeMutableRawPointer, _ count: Int)

@discardableResult
func memset_s(_ s: UnsafeMutableRawPointer!, _ room: Int, _ byte: Int32, _ n: Int) -> Int32 {
    if n > 0 { s.initializeMemory(as: UInt8.self, repeating: UInt8(truncatingIfNeeded: byte), count: min(n, room)) }
    return 0
}

func host(_ operation: String, _ parts: [[UInt8]] = [], capacity: Int = 256) -> [UInt8]? {
    var words: [Int] = []
    var all: [UInt8] = []                                  // one after another, so that one pointer is enough
    var starts: [Int] = []
    for p in parts {
        starts.append(all.count)
        all += p
    }
    all.append(0)
    var out = [UInt8](repeating: 0, count: max(1, capacity))
    let n: Int = all.withUnsafeBytes { bytes in
        let base = Int(bitPattern: bytes.baseAddress!)
        for (start, p) in zip(starts, parts) { words += [base + start, p.count] }
        words.append(0)
        return operation.withCString { name in
            words.withUnsafeBufferPointer { w in
                out.withUnsafeMutableBytes { maclayer_crypto(name, w.baseAddress!, parts.count, $0.baseAddress, capacity) }
            }
        }
    }
    return n < 0 ? nil : [UInt8](out[..<n])
}

private func bytes<T: ContiguousBytes>(_ value: T) -> [UInt8] {
    return value.withUnsafeBytes { [UInt8]($0) }
}

private func digits(_ value: Int) -> [UInt8] { return [UInt8](String(value).utf8) }

// ---------------------------------------------------------------------------- hashes

protocol HashFunctionImplementationDetails: HashFunction where Digest: DigestPrivate {
    static var hostName: String { get }
}

extension Insecure.MD5 { static var hostName: String { return "md5" } }
extension Insecure.SHA1 { static var hostName: String { return "sha1" } }
extension SHA256 { static var hostName: String { return "sha256" } }
extension SHA384 { static var hostName: String { return "sha384" } }
extension SHA512 { static var hostName: String { return "sha512" } }

/// A hash the host is working on, by its number.
private final class HostHash {
    let number: [UInt8]
    init(_ name: String) { number = host("hash.new", [[UInt8](name.utf8)])! }
    init(copying other: HostHash) { number = host("hash.copy", [other.number])! }
    func update(_ data: UnsafeRawBufferPointer) {
        guard let base = data.baseAddress, data.count > 0 else { return }
        number.withUnsafeBytes { n in
            let parts = [Int(bitPattern: n.baseAddress!), n.count, Int(bitPattern: base), data.count]
            _ = "hash.update".withCString { maclayer_crypto($0, parts, 2, nil, 0) }
        }
    }
    func finalize() -> [UInt8] { return host("hash.final", [number])! }
    deinit { _ = host("hash.free", [number]) }
}

struct OpenSSLDigestImpl<H: HashFunctionImplementationDetails>: @unchecked Sendable {
    private var hash = HostHash(H.hostName)
    init() {}
    mutating func update(data: UnsafeRawBufferPointer) {
        if !isKnownUniquelyReferenced(&hash) { hash = HostHash(copying: hash) }
        hash.update(data)
    }
    func finalize() -> H.Digest {
        return hash.finalize().withUnsafeBytes { H.Digest(copying: $0.bytes)! }
    }
}

// ---------------------------------------------------------------------------- comparing, random numbers, errors

func openSSLSafeCompare<LHS: ContiguousBytes, RHS: ContiguousBytes>(_ lhs: LHS, _ rhs: RHS) -> Bool {
    return lhs.withUnsafeBytes { a in
        rhs.withUnsafeBytes { b in
            guard a.count == b.count else { return false }
            var differs: UInt8 = 0
            for i in 0..<a.count { differs |= a[i] ^ b[i] }
            return differs == 0
        }
    }
}

extension UnsafeMutableRawBufferPointer {
    func initializeWithRandomBytes(count: Int) {
        guard count > 0 else { return }
        precondition(count <= self.count)
        arc4random_buf(baseAddress!, count)
    }
}

extension MutableRawSpan {
    mutating func initializeWithRandomBytes(count: Int) {
        withUnsafeMutableBytes { $0.initializeWithRandomBytes(count: count) }
    }
}

extension OutputRawSpan {
    mutating func appendingRandomBytes(count: Int) {
        withUnsafeMutableBytes { buffer, initialized in
            UnsafeMutableRawBufferPointer(rebasing: buffer[initialized..<initialized + count]).initializeWithRandomBytes(count: count)
            initialized += count
        }
    }
}

extension InlineArray where Element == UInt8 {
    func withUnsafeBytes<R, E>(_ body: (UnsafeRawBufferPointer) throws(E) -> R) throws(E) -> R {
        return try span.bytes.withUnsafeBytes(body)
    }
    func withBytes<R, E>(_ body: (RawSpan) throws(E) -> R) throws(E) -> R where R: ~Copyable {
        return try body(span.bytes)
    }
}

// ---------------------------------------------------------------------------- sealing

private func sealed(_ kind: String, _ key: SymmetricKey, _ nonce: [UInt8], _ message: [UInt8], _ extra: [UInt8]) throws -> [UInt8] {
    guard let out = host(kind + ".seal", [bytes(key), nonce, message, extra], capacity: message.count + 16) else {
        throw CryptoKitError.incorrectKeySize
    }
    return out
}

private func opened(_ kind: String, _ key: SymmetricKey, _ nonce: [UInt8], _ message: [UInt8], _ extra: [UInt8]) throws -> [UInt8] {
    guard let out = host(kind + ".open", [bytes(key), nonce, message, extra], capacity: message.count) else {
        throw CryptoKitError.authenticationFailure
    }
    return out
}

private func seal(_ kind: String, _ key: SymmetricKey, _ message: inout MutableRawSpan, _ nonce: RawSpan, _ extra: RawSpan?,
                  _ tag: inout OutputRawSpan) throws {
    let plain = message.withUnsafeBytes { [UInt8]($0) }
    var more: [UInt8] = []
    if let extra { more = extra.withUnsafeBytes { [UInt8]($0) } }
    let out = try sealed(kind, key, nonce.withUnsafeBytes { [UInt8]($0) }, plain, more)
    message.withUnsafeMutableBytes { $0.copyBytes(from: out[..<plain.count]) }
    for b in out[plain.count...] { tag.append(b) }
}

private func open(_ kind: String, _ key: SymmetricKey, _ message: inout MutableRawSpan, _ nonce: RawSpan, _ tag: RawSpan,
                  _ extra: RawSpan?) throws {
    var more: [UInt8] = []
    if let extra { more = extra.withUnsafeBytes { [UInt8]($0) } }
    let text = message.withUnsafeBytes { [UInt8]($0) } + tag.withUnsafeBytes { [UInt8]($0) }
    let out = try opened(kind, key, nonce.withUnsafeBytes { [UInt8]($0) }, text, more)
    message.withUnsafeMutableBytes { $0.copyBytes(from: out) }
}

private func check(_ key: SymmetricKey, _ sizes: Set<Int>) throws {
    guard sizes.contains(key.byteCount) else { throw CryptoKitError.incorrectKeySize }
}

enum OpenSSLAESGCMImpl {
    static func seal<Plaintext: DataProtocol, AuthenticatedData: DataProtocol>(
        key: SymmetricKey, message: Plaintext, nonce: AES.GCM.Nonce?, authenticatedData: AuthenticatedData? = nil
    ) throws -> AES.GCM.SealedBox {
        try check(key, [16, 24, 32])
        let nonce = nonce ?? AES.GCM.Nonce()
        let out = try sealed("gcm", key, bytes(nonce), [UInt8](message), authenticatedData.map { [UInt8]($0) } ?? [])
        return AES.GCM.SealedBox(combined: Data(bytes(nonce) + out), nonceByteCount: bytes(nonce).count)
    }
    static func open<AuthenticatedData: DataProtocol>(
        key: SymmetricKey, sealedBox: AES.GCM.SealedBox, authenticatedData: AuthenticatedData? = nil
    ) throws -> Data {
        try check(key, [16, 24, 32])
        return Data(try opened("gcm", key, bytes(sealedBox.nonce), [UInt8](sealedBox.ciphertext) + [UInt8](sealedBox.tag),
                               authenticatedData.map { [UInt8]($0) } ?? []))
    }
    static func seal(key: SymmetricKey, message: inout MutableRawSpan, nonce: RawSpan, authenticatedData: RawSpan?,
                     tag: inout OutputRawSpan) throws {
        try check(key, [16, 24, 32])
        try CryptoKit.seal("gcm", key, &message, nonce, authenticatedData, &tag)
    }
    static func open(key: SymmetricKey, message: inout MutableRawSpan, nonce: RawSpan, authenticatedData: RawSpan?, tag: RawSpan) throws {
        try check(key, [16, 24, 32])
        try CryptoKit.open("gcm", key, &message, nonce, tag, authenticatedData)
    }
}

enum OpenSSLChaChaPolyImpl {
    static func encrypt<M: DataProtocol, AD: DataProtocol>(
        key: SymmetricKey, message: M, nonce: ChaChaPoly.Nonce?, authenticatedData: AD?
    ) throws -> ChaChaPoly.SealedBox {
        try check(key, [32])
        let nonce = nonce ?? ChaChaPoly.Nonce()
        let out = try sealed("chacha", key, bytes(nonce), [UInt8](message), authenticatedData.map { [UInt8]($0) } ?? [])
        return try ChaChaPoly.SealedBox(combined: Data(bytes(nonce) + out))
    }
    static func decrypt<AD: DataProtocol>(key: SymmetricKey, ciphertext: ChaChaPoly.SealedBox, authenticatedData: AD?) throws -> Data {
        try check(key, [32])
        return Data(try opened("chacha", key, bytes(ciphertext.nonce), [UInt8](ciphertext.ciphertext) + [UInt8](ciphertext.tag),
                               authenticatedData.map { [UInt8]($0) } ?? []))
    }
    static func encrypt(key: SymmetricKey, inPlace message: inout MutableRawSpan, nonce: RawSpan, authenticatedData: RawSpan?,
                        tag: inout OutputRawSpan) throws {
        try check(key, [32])
        try CryptoKit.seal("chacha", key, &message, nonce, authenticatedData, &tag)
    }
    static func decrypt(key: SymmetricKey, inPlace message: inout MutableRawSpan, nonce: RawSpan, tag: RawSpan,
                        authenticatedData: RawSpan?) throws {
        try check(key, [32])
        try CryptoKit.open("chacha", key, &message, nonce, tag, authenticatedData)
    }
}

enum BoringSSLAESWRAPImpl {
    static func wrap(key: SymmetricKey, keyToWrap: SymmetricKey) throws -> Data {
        guard let out = host("wrap", [bytes(key), bytes(keyToWrap)], capacity: keyToWrap.byteCount + 8) else {
            throw CryptoKitError.incorrectParameterSize
        }
        return Data(out)
    }
    static func unwrap<WrappedKey: DataProtocol>(key: SymmetricKey, wrappedKey: WrappedKey) throws -> SymmetricKey {
        guard let out = host("unwrap", [bytes(key), [UInt8](wrappedKey)], capacity: wrappedKey.count) else {
            throw CryptoKitError.unwrapFailure
        }
        return SymmetricKey(data: out)
    }
}

// ---------------------------------------------------------------------------- Curve25519

private func random(_ count: Int) -> [UInt8] {
    var out = [UInt8](repeating: 0, count: count)
    arc4random_buf(&out, count)
    return out
}

extension Curve25519.Signing {
    struct OpenSSLCurve25519PrivateKeyImpl: Sendable {
        let seed: SecureBytes
        let publicBytes: [UInt8]
        init(seed bytes: [UInt8]) {
            seed = SecureBytes(bytes: bytes)
            publicBytes = host("ed25519.public", [bytes])!
        }
        init() { self.init(seed: random(32)) }
        init<D: ContiguousBytes>(rawRepresentation data: D) throws {
            let b = bytes(data)
            guard b.count == 32 else { throw CryptoKitError.incorrectKeySize }
            self.init(seed: b)
        }
        var publicKey: OpenSSLCurve25519PublicKeyImpl { return OpenSSLCurve25519PublicKeyImpl(publicBytes) }
        var key: SecureBytes { return seed }
        var rawRepresentation: Data { return Data(seed) }
    }
    struct OpenSSLCurve25519PublicKeyImpl: Sendable {
        let keyBytes: [UInt8]
        init(_ keyBytes: [UInt8]) { self.keyBytes = keyBytes }
        init<D: ContiguousBytes>(rawRepresentation: D) throws {
            keyBytes = bytes(rawRepresentation)
            guard keyBytes.count == 32 else { throw CryptoKitError.incorrectKeySize }
        }
        var rawRepresentation: Data { return Data(keyBytes) }
    }
}

extension Curve25519.Signing.PublicKey {
    func openSSLIsValidSignature<S: DataProtocol, D: DataProtocol>(_ signature: S, for data: D) -> Bool {
        return host("ed25519.verify", [[UInt8](rawRepresentation), [UInt8](data), [UInt8](signature)]) != nil
    }
}

extension Curve25519.Signing.PrivateKey {
    func openSSLSignature<D: DataProtocol>(for data: D) throws -> Data {
        return Data(host("ed25519.sign", [[UInt8](rawRepresentation), [UInt8](data)])!)
    }
}

extension Curve25519.KeyAgreement {
    struct OpenSSLCurve25519PublicKeyImpl: Sendable {
        let keyBytes: [UInt8]
        init(_ keyBytes: [UInt8]) { self.keyBytes = keyBytes }
        init<D: ContiguousBytes>(rawRepresentation: D) throws {
            keyBytes = bytes(rawRepresentation)
            guard keyBytes.count == 32 else { throw CryptoKitError.incorrectKeySize }
        }
        var rawRepresentation: Data { return Data(keyBytes) }
    }
    struct OpenSSLCurve25519PrivateKeyImpl: Sendable {
        let key: SecureBytes
        let publicKey: OpenSSLCurve25519PublicKeyImpl
        init(key bytes: [UInt8]) {
            key = SecureBytes(bytes: bytes)
            publicKey = OpenSSLCurve25519PublicKeyImpl(host("x25519.public", [bytes])!)
        }
        init() { self.init(key: random(32)) }
        init<D: ContiguousBytes>(rawRepresentation: D) throws {
            let b = bytes(rawRepresentation)
            guard b.count == 32 else { throw CryptoKitError.incorrectKeySize }
            self.init(key: b)
        }
        func sharedSecretFromKeyAgreement(with publicKeyShare: OpenSSLCurve25519PublicKeyImpl) throws -> SharedSecret {
            guard let out = host("x25519.shared", [[UInt8](key), publicKeyShare.keyBytes]) else {
                throw CryptoKitError.authenticationFailure
            }
            return SharedSecret(ss: SecureBytes(bytes: out))
        }
        var rawRepresentation: Data { return Data(key) }
    }
}

// ---------------------------------------------------------------------------- the NIST curves

protocol OpenSSLSupportedNISTCurve {
    static var hostName: String { get }
    static var coordinateByteCount: Int { get }
}

extension P256: OpenSSLSupportedNISTCurve {
    static var hostName: String { return "P256" }
    static var coordinateByteCount: Int { return 32 }
}
extension P384: OpenSSLSupportedNISTCurve {
    static var hostName: String { return "P384" }
    static var coordinateByteCount: Int { return 48 }
}
extension P521: OpenSSLSupportedNISTCurve {
    static var hostName: String { return "P521" }
    static var coordinateByteCount: Int { return 66 }
}

struct OpenSSLNISTCurvePublicKeyImpl<Curve: OpenSSLSupportedNISTCurve>: Sendable {
    let raw: [UInt8]                                       // x, then y
    private static var size: Int { return Curve.coordinateByteCount }
    fileprivate init(point: [UInt8]) { raw = point }

    private static func checked(_ point: [UInt8]) throws -> [UInt8] {
        guard host(Curve.hostName + ".check", [point]) != nil else { throw CryptoKitError.invalidParameter }
        return point
    }
    init<Bytes: ContiguousBytes>(rawRepresentation: Bytes) throws {
        let b = bytes(rawRepresentation)
        guard b.count == 2 * Self.size else { throw CryptoKitError.incorrectParameterSize }
        raw = try Self.checked(b)
    }
    init<Bytes: ContiguousBytes>(x963Representation: Bytes) throws {
        let b = bytes(x963Representation)
        guard b.count == 1 + 2 * Self.size, b[0] == 4 else { throw CryptoKitError.incorrectParameterSize }
        raw = try Self.checked([UInt8](b[1...]))
    }
    init<Bytes: ContiguousBytes>(compactRepresentation: Bytes) throws {
        let b = bytes(compactRepresentation)
        guard b.count == Self.size else { throw CryptoKitError.incorrectParameterSize }
        guard let point = host(Curve.hostName + ".lift", [b]) else { throw CryptoKitError.invalidParameter }
        raw = point
    }
    init<Bytes: ContiguousBytes>(compressedRepresentation: Bytes) throws {
        let b = bytes(compressedRepresentation)
        guard b.count == 1 + Self.size, b[0] == 2 || b[0] == 3 else { throw CryptoKitError.incorrectParameterSize }
        guard let point = host(Curve.hostName + ".lift", [[UInt8](b[1...]), [b[0] & 1]]) else { throw CryptoKitError.invalidParameter }
        raw = point
    }
    private var x: [UInt8] { return [UInt8](raw[..<Self.size]) }
    var compactRepresentation: Data? {
        // possible only where y is the smaller of the two there are
        return host(Curve.hostName + ".lift", [x]) == raw ? Data(x) : nil
    }
    var rawRepresentation: Data { return Data(raw) }
    var x963Representation: Data { return Data([4] + raw) }
    var compressedRepresentation: Data { return Data([2 | raw.last! & 1] + x) }
}

struct OpenSSLNISTCurvePrivateKeyImpl<Curve: OpenSSLSupportedNISTCurve>: Sendable {
    let secret: SecureBytes
    let point: [UInt8]
    private init(secret bytes: [UInt8]) throws {
        guard bytes.count == Curve.coordinateByteCount else { throw CryptoKitError.incorrectKeySize }
        guard let p = host(Curve.hostName + ".public", [bytes]) else { throw CryptoKitError.invalidParameter }
        secret = SecureBytes(bytes: bytes)
        point = p
    }
    init(compactRepresentable: Bool = true) {
        while true {
            let new = try! Self(secret: host(Curve.hostName + ".new")!)
            if !compactRepresentable || new.publicKey().compactRepresentation != nil {
                self = new
                return
            }
        }
    }
    init<Bytes: ContiguousBytes>(x963: Bytes) throws {
        let b = bytes(x963), n = Curve.coordinateByteCount
        guard b.count == 1 + 3 * n, b[0] == 4 else { throw CryptoKitError.incorrectParameterSize }
        try self.init(secret: [UInt8](b[(1 + 2 * n)...]))
        guard point == [UInt8](b[1..<(1 + 2 * n)]) else { throw CryptoKitError.invalidParameter }
    }
    init<Bytes: ContiguousBytes>(data: Bytes) throws { try self.init(secret: bytes(data)) }
    func publicKey() -> OpenSSLNISTCurvePublicKeyImpl<Curve> { return OpenSSLNISTCurvePublicKeyImpl(point: point) }
    var rawRepresentation: Data { return Data(secret) }
    var x963Representation: Data { return Data([4] + point + [UInt8](secret)) }

    func sign<D: Digest>(_ digest: D) -> Data {
        return Data(host(Curve.hostName + ".sign", [[UInt8](secret), bytes(digest)])!)
    }
    func agree(_ other: OpenSSLNISTCurvePublicKeyImpl<Curve>) throws -> SharedSecret {
        guard let out = host(Curve.hostName + ".shared", [[UInt8](secret), other.raw]) else { throw CryptoKitError.invalidParameter }
        return SharedSecret(ss: SecureBytes(bytes: out))
    }
}

extension OpenSSLNISTCurvePublicKeyImpl {
    func verify<D: Digest>(_ signature: Data, _ digest: D) -> Bool {
        return host(Curve.hostName + ".verify", [raw, bytes(digest), [UInt8](signature)]) != nil
    }
}

extension P256.Signing.PrivateKey {
    func openSSLSignature<D: Digest>(for digest: D) throws -> P256.Signing.ECDSASignature { return try .init(rawRepresentation: impl.sign(digest)) }
}
extension P384.Signing.PrivateKey {
    func openSSLSignature<D: Digest>(for digest: D) throws -> P384.Signing.ECDSASignature { return try .init(rawRepresentation: impl.sign(digest)) }
}
extension P521.Signing.PrivateKey {
    func openSSLSignature<D: Digest>(for digest: D) throws -> P521.Signing.ECDSASignature { return try .init(rawRepresentation: impl.sign(digest)) }
}
extension P256.Signing.PublicKey {
    func openSSLIsValidSignature<D: Digest>(_ signature: P256.Signing.ECDSASignature, for digest: D) -> Bool {
        return impl.verify(signature.rawRepresentation, digest)
    }
}
extension P384.Signing.PublicKey {
    func openSSLIsValidSignature<D: Digest>(_ signature: P384.Signing.ECDSASignature, for digest: D) -> Bool {
        return impl.verify(signature.rawRepresentation, digest)
    }
}
extension P521.Signing.PublicKey {
    func openSSLIsValidSignature<D: Digest>(_ signature: P521.Signing.ECDSASignature, for digest: D) -> Bool {
        return impl.verify(signature.rawRepresentation, digest)
    }
}
extension P256.KeyAgreement.PrivateKey {
    func openSSLSharedSecretFromKeyAgreement(with other: P256.KeyAgreement.PublicKey) throws -> SharedSecret { return try impl.agree(other.impl) }
}
extension P384.KeyAgreement.PrivateKey {
    func openSSLSharedSecretFromKeyAgreement(with other: P384.KeyAgreement.PublicKey) throws -> SharedSecret { return try impl.agree(other.impl) }
}
extension P521.KeyAgreement.PrivateKey {
    func openSSLSharedSecretFromKeyAgreement(with other: P521.KeyAgreement.PublicKey) throws -> SharedSecret { return try impl.agree(other.impl) }
}

extension Digest {
    func withBytes<R>(_ body: (RawSpan) throws -> R) rethrows -> R {
        return try withUnsafeBytes { try body($0.bytes) }
    }
}

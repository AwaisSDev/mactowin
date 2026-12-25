// CryptoKit and Network's addresses, as a compiled program uses them.
import CryptoKit
import Foundation
import Network

func hex<S: Sequence>(_ bytes: S) -> String where S.Element == UInt8 {
    return bytes.map { String($0 >> 4, radix: 16) + String($0 & 15, radix: 16) }.joined()
}
let text = Data("abc".utf8)
print(SHA256.hash(data: text))
print(hex(SHA512.hash(data: text)).prefix(32), hex(Insecure.MD5.hash(data: text)))
var parts = SHA256()
parts.update(data: Data("a".utf8))
let before = parts
parts.update(data: Data("bc".utf8))
print(parts.finalize() == SHA256.hash(data: text), before.finalize() == SHA256.hash(data: text))
let key = SymmetricKey(data: Data(repeating: 7, count: 32))
print(hex(HMAC<SHA256>.authenticationCode(for: text, using: key)).prefix(16))
print(HMAC<SHA256>.isValidAuthenticationCode(HMAC<SHA256>.authenticationCode(for: text, using: key), authenticating: text, using: key))
let nonce = try AES.GCM.Nonce(data: Data(repeating: 1, count: 12))
let box = try AES.GCM.seal(text, using: key, nonce: nonce, authenticating: Data("extra".utf8))
print(hex(box.combined!))
print(String(decoding: try AES.GCM.open(box, using: key, authenticating: Data("extra".utf8)), as: UTF8.self))
do {
    _ = try AES.GCM.open(box, using: key)
} catch {
    print("refused: \(error)")
}
let other = try ChaChaPoly.seal(text, using: key)
print(try ChaChaPoly.open(ChaChaPoly.SealedBox(combined: other.combined), using: key) == text, other.combined.count)
let signer = try Curve25519.Signing.PrivateKey(rawRepresentation: Data(repeating: 9, count: 32))
let signature = try signer.signature(for: text)
print(hex(signer.publicKey.rawRepresentation).prefix(16), signer.publicKey.isValidSignature(signature, for: text),
      signer.publicKey.isValidSignature(signature, for: Data("abd".utf8)))
let a = Curve25519.KeyAgreement.PrivateKey(), b = Curve25519.KeyAgreement.PrivateKey()
let one = try a.sharedSecretFromKeyAgreement(with: b.publicKey), two = try b.sharedSecretFromKeyAgreement(with: a.publicKey)
print(one == two, one.hkdfDerivedSymmetricKey(using: SHA256.self, salt: Data(), sharedInfo: Data(), outputByteCount: 16).bitCount)
let p = P256.Signing.PrivateKey()
let again = try P256.Signing.PublicKey(x963Representation: p.publicKey.x963Representation)
let der = try p.signature(for: text).derRepresentation
print(again.isValidSignature(try P256.Signing.ECDSASignature(derRepresentation: der), for: text), p.publicKey.pemRepresentation.prefix(26))
print(try P256.Signing.PrivateKey(pemRepresentation: p.pemRepresentation).rawRepresentation == p.rawRepresentation)

print(IPv4Address("192.168.1.20")!, IPv4Address("1.2.3")?.debugDescription ?? "no", IPv6Address("2001:db8::1:0:0:1")!, IPv6Address("::ffff:1.2.3.4")!.asIPv4!)
let endpoint = NWEndpoint.hostPort(host: "example.com", port: 443)
if case .hostPort(let host, let port) = endpoint { print(host, port, NWEndpoint.Host("::1") == .ipv6(.loopback)) }

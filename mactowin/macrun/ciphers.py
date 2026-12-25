"""The arithmetic behind CryptoKit and CommonCrypto that Python's standard library leaves out: AES (GCM and key wrapping),
ChaCha20-Poly1305, Ed25519, X25519, and signatures and key agreement on the NIST curves.

Written for correct results, not to withstand someone who measures the time it takes.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import struct
from typing import List, Optional, Tuple

# ======================================================================= AES


def _tables():
    exp, log, x = [0] * 512, [0] * 256, 1
    for i in range(255):
        exp[i], log[x] = x, i
        x ^= x << 1 ^ (0x11B if x & 0x80 else 0)
        x &= 0xFF
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    box = [0] * 256
    for i in range(256):
        v = exp[255 - log[i]] if i else 0
        s = v
        for _ in range(4):
            v = (v << 1 | v >> 7) & 0xFF
            s ^= v
        box[i] = s ^ 0x63

    def times(a, b):
        return exp[log[a] + log[b]] if a and b else 0
    back = [0] * 256
    for i, v in enumerate(box):
        back[v] = i
    enc = [[(times(s, 2) << 24 | s << 16 | s << 8 | times(s, 3)) >> 8 * r | (times(s, 2) << 24 | s << 16 | s << 8 | times(s, 3)) << 32 - 8 * r & 0xFFFFFFFF
            for s in box] for r in range(4)]
    dec = [[(times(s, 14) << 24 | times(s, 9) << 16 | times(s, 13) << 8 | times(s, 11)) >> 8 * r
            | (times(s, 14) << 24 | times(s, 9) << 16 | times(s, 13) << 8 | times(s, 11)) << 32 - 8 * r & 0xFFFFFFFF
            for s in back] for r in range(4)]
    return bytes(box), bytes(back), enc, dec


SBOX, INVERSE, _ENC, _DEC = _tables()


class AES:
    def __init__(self, key: bytes):
        n = len(key) // 4
        if len(key) not in (16, 24, 32):
            raise ValueError("a key of 16, 24 or 32 bytes")
        w, rcon = list(struct.unpack(f">{n}I", key)), 1
        for i in range(n, 4 * (n + 7)):
            t = w[-1]
            if i % n == 0:
                t = (t << 8 | t >> 24) & 0xFFFFFFFF
                t = int.from_bytes(bytes(SBOX[b] for b in t.to_bytes(4, "big")), "big") ^ rcon << 24
                rcon = rcon << 1 ^ (0x11B if rcon & 0x80 else 0)
            elif n > 6 and i % n == 4:
                t = int.from_bytes(bytes(SBOX[b] for b in t.to_bytes(4, "big")), "big")
            w.append(w[i - n] ^ t)
        self.w = w
        self.rounds = n + 6
        self._d: Optional[List[int]] = None

    def encrypt(self, block: bytes) -> bytes:
        w, (e0, e1, e2, e3) = self.w, _ENC
        a, b, c, d = struct.unpack(">4I", block)
        a, b, c, d = a ^ w[0], b ^ w[1], c ^ w[2], d ^ w[3]
        for i in range(4, 4 * self.rounds, 4):
            a, b, c, d = (e0[a >> 24] ^ e1[b >> 16 & 255] ^ e2[c >> 8 & 255] ^ e3[d & 255] ^ w[i],
                          e0[b >> 24] ^ e1[c >> 16 & 255] ^ e2[d >> 8 & 255] ^ e3[a & 255] ^ w[i + 1],
                          e0[c >> 24] ^ e1[d >> 16 & 255] ^ e2[a >> 8 & 255] ^ e3[b & 255] ^ w[i + 2],
                          e0[d >> 24] ^ e1[a >> 16 & 255] ^ e2[b >> 8 & 255] ^ e3[c & 255] ^ w[i + 3])
        i, s = 4 * self.rounds, SBOX
        return struct.pack(">4I", (s[a >> 24] << 24 | s[b >> 16 & 255] << 16 | s[c >> 8 & 255] << 8 | s[d & 255]) ^ w[i],
                           (s[b >> 24] << 24 | s[c >> 16 & 255] << 16 | s[d >> 8 & 255] << 8 | s[a & 255]) ^ w[i + 1],
                           (s[c >> 24] << 24 | s[d >> 16 & 255] << 16 | s[a >> 8 & 255] << 8 | s[b & 255]) ^ w[i + 2],
                           (s[d >> 24] << 24 | s[a >> 16 & 255] << 16 | s[b >> 8 & 255] << 8 | s[c & 255]) ^ w[i + 3])

    def decrypt(self, block: bytes) -> bytes:
        (d0, d1, d2, d3), s = _DEC, INVERSE
        if self._d is None:                                # the equivalent inverse cipher's keys
            out = []
            for r in range(self.rounds, -1, -1):
                for v in self.w[4 * r:4 * r + 4]:
                    if 0 < r < self.rounds:
                        v = d0[SBOX[v >> 24]] ^ d1[SBOX[v >> 16 & 255]] ^ d2[SBOX[v >> 8 & 255]] ^ d3[SBOX[v & 255]]
                    out.append(v)
            self._d = out
        w = self._d
        a, b, c, d = struct.unpack(">4I", block)
        a, b, c, d = a ^ w[0], b ^ w[1], c ^ w[2], d ^ w[3]
        for i in range(4, 4 * self.rounds, 4):
            a, b, c, d = (d0[a >> 24] ^ d1[d >> 16 & 255] ^ d2[c >> 8 & 255] ^ d3[b & 255] ^ w[i],
                          d0[b >> 24] ^ d1[a >> 16 & 255] ^ d2[d >> 8 & 255] ^ d3[c & 255] ^ w[i + 1],
                          d0[c >> 24] ^ d1[b >> 16 & 255] ^ d2[a >> 8 & 255] ^ d3[d & 255] ^ w[i + 2],
                          d0[d >> 24] ^ d1[c >> 16 & 255] ^ d2[b >> 8 & 255] ^ d3[a & 255] ^ w[i + 3])
        i = 4 * self.rounds
        return struct.pack(">4I", (s[a >> 24] << 24 | s[d >> 16 & 255] << 16 | s[c >> 8 & 255] << 8 | s[b & 255]) ^ w[i],
                           (s[b >> 24] << 24 | s[a >> 16 & 255] << 16 | s[d >> 8 & 255] << 8 | s[c & 255]) ^ w[i + 1],
                           (s[c >> 24] << 24 | s[b >> 16 & 255] << 16 | s[a >> 8 & 255] << 8 | s[d & 255]) ^ w[i + 2],
                           (s[d >> 24] << 24 | s[c >> 16 & 255] << 16 | s[b >> 8 & 255] << 8 | s[a & 255]) ^ w[i + 3])


def _xor(a: bytes, b: bytes) -> bytes:
    n = min(len(a), len(b))
    return (int.from_bytes(a[:n], "big") ^ int.from_bytes(b[:n], "big")).to_bytes(n, "big")


def _ghash_table(h: int) -> List[List[int]]:
    """h times every byte at every place."""
    one, v = [], h
    for _ in range(128):
        one.append(v)
        v = v >> 1 ^ (0xE1 << 120 if v & 1 else 0)
    out = []
    for place in range(16):
        row = [0] * 256
        for bit in range(8):
            row[128 >> bit] = one[8 * place + bit]
        for i in range(256):
            low = i & -i
            if i != low:
                row[i] = row[low] ^ row[i ^ low]
        out.append(row)
    return out


def _gcm(key: bytes, nonce: bytes, data: bytes, extra: bytes, encrypting: bool) -> Tuple[bytes, bytes]:
    aes = AES(key)
    table = _ghash_table(int.from_bytes(aes.encrypt(bytes(16)), "big"))

    def ghash(*parts: bytes) -> bytes:
        y = 0
        for p in parts:
            for i in range(0, len(p), 16):
                b = (y ^ int.from_bytes(p[i:i + 16].ljust(16, b"\0"), "big")).to_bytes(16, "big")
                y = 0
                for row, v in zip(table, b):
                    y ^= row[v]
        return y.to_bytes(16, "big")
    first = nonce + b"\0\0\0\1" if len(nonce) == 12 else ghash(nonce, struct.pack(">QQ", 0, 8 * len(nonce)))
    head, count = first[:12], struct.unpack(">I", first[12:])[0]
    blocks = (len(data) + 15) // 16
    stream = b"".join(aes.encrypt(head + struct.pack(">I", count + 1 + i & 0xFFFFFFFF)) for i in range(blocks))
    out = _xor(data, stream) if data else b""
    tag = ghash(extra, out if encrypting else data, struct.pack(">QQ", 8 * len(extra), 8 * len(data)))
    return out, _xor(tag, aes.encrypt(first))


def gcm_seal(key: bytes, nonce: bytes, data: bytes, extra: bytes = b"") -> bytes:
    out, tag = _gcm(key, nonce, data, extra, True)
    return out + tag


def gcm_open(key: bytes, nonce: bytes, sealed: bytes, extra: bytes = b"") -> Optional[bytes]:
    if len(sealed) < 16 or not nonce:
        return None
    out, tag = _gcm(key, nonce, sealed[:-16], extra, False)
    return out if hmac.compare_digest(tag, sealed[-16:]) else None


def key_wrap(key: bytes, data: bytes) -> Optional[bytes]:
    """RFC 3394."""
    if len(data) < 16 or len(data) % 8:
        return None
    aes, a, n = AES(key), b"\xA6" * 8, len(data) // 8
    r = [data[8 * i:8 * i + 8] for i in range(n)]
    for j in range(6):
        for i in range(n):
            b = aes.encrypt(a + r[i])
            a, r[i] = _xor(b[:8], struct.pack(">Q", n * j + i + 1)), b[8:]
    return a + b"".join(r)


def key_unwrap(key: bytes, data: bytes) -> Optional[bytes]:
    if len(data) < 24 or len(data) % 8:
        return None
    aes, a, n = AES(key), data[:8], len(data) // 8 - 1
    r = [data[8 * i:8 * i + 8] for i in range(1, n + 1)]
    for j in range(5, -1, -1):
        for i in range(n - 1, -1, -1):
            b = aes.decrypt(_xor(a, struct.pack(">Q", n * j + i + 1)) + r[i])
            a, r[i] = b[:8], b[8:]
    return b"".join(r) if hmac.compare_digest(a, b"\xA6" * 8) else None


# ======================================================================= ChaCha20-Poly1305 (RFC 8439)

def _chacha_block(key: Tuple[int, ...], counter: int, nonce: Tuple[int, ...]) -> bytes:
    start = [0x61707865, 0x3320646E, 0x79622D32, 0x6B206574, *key, counter, *nonce]
    x = list(start)
    for _ in range(10):
        for a, b, c, d in ((0, 4, 8, 12), (1, 5, 9, 13), (2, 6, 10, 14), (3, 7, 11, 15),
                           (0, 5, 10, 15), (1, 6, 11, 12), (2, 7, 8, 13), (3, 4, 9, 14)):
            x[a] = x[a] + x[b] & 0xFFFFFFFF
            v = x[d] ^ x[a]
            x[d] = (v << 16 | v >> 16) & 0xFFFFFFFF
            x[c] = x[c] + x[d] & 0xFFFFFFFF
            v = x[b] ^ x[c]
            x[b] = (v << 12 | v >> 20) & 0xFFFFFFFF
            x[a] = x[a] + x[b] & 0xFFFFFFFF
            v = x[d] ^ x[a]
            x[d] = (v << 8 | v >> 24) & 0xFFFFFFFF
            x[c] = x[c] + x[d] & 0xFFFFFFFF
            v = x[b] ^ x[c]
            x[b] = (v << 7 | v >> 25) & 0xFFFFFFFF
    return struct.pack("<16I", *(a + b & 0xFFFFFFFF for a, b in zip(x, start)))


def _chacha(key: bytes, nonce: bytes, data: bytes, counter: int = 1) -> bytes:
    k, n = struct.unpack("<8I", key), struct.unpack("<3I", nonce)
    stream = b"".join(_chacha_block(k, counter + i, n) for i in range((len(data) + 63) // 64))
    return _xor(data, stream) if data else b""


def _poly_tag(key: bytes, nonce: bytes, extra: bytes, sealed: bytes) -> bytes:
    once = _chacha_block(struct.unpack("<8I", key), 0, struct.unpack("<3I", nonce))
    r = int.from_bytes(once[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s, p, a = int.from_bytes(once[16:32], "little"), (1 << 130) - 5, 0
    text = extra + bytes(-len(extra) % 16) + sealed + bytes(-len(sealed) % 16) + struct.pack("<QQ", len(extra), len(sealed))
    for i in range(0, len(text), 16):
        a = (a + int.from_bytes(text[i:i + 16] + b"\1", "little")) * r % p
    return (a + s & (1 << 128) - 1).to_bytes(16, "little")


def chacha_seal(key: bytes, nonce: bytes, data: bytes, extra: bytes = b"") -> bytes:
    out = _chacha(key, nonce, data)
    return out + _poly_tag(key, nonce, extra, out)


def chacha_open(key: bytes, nonce: bytes, sealed: bytes, extra: bytes = b"") -> Optional[bytes]:
    if len(sealed) < 16 or not hmac.compare_digest(_poly_tag(key, nonce, extra, sealed[:-16]), sealed[-16:]):
        return None
    return _chacha(key, nonce, sealed[:-16])


# ======================================================================= Curve25519 (RFC 7748, RFC 8032)

P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
ROOT = pow(2, (P - 1) // 4, P)                             # a square root of -1
Point = Tuple[int, int, int, int]                          # x, y, z, t with x/z, y/z and t = xy/z


def x25519(scalar: bytes, u: bytes) -> bytes:
    k = int.from_bytes(scalar, "little") & ~(7 | 1 << 255) | 1 << 254
    x1 = int.from_bytes(u, "little") & (1 << 255) - 1
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in range(254, -1, -1):
        bit = k >> t & 1
        if swap ^ bit:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = bit
        a, b, c, d = x2 + z2, x2 - z2, x3 + z3, x3 - z3
        aa, bb, da, cb = a * a % P, b * b % P, d * a % P, c * b % P
        e = aa - bb
        x3, z3 = (da + cb) ** 2 % P, x1 * (da - cb) ** 2 % P
        x2, z2 = aa * bb % P, e * (aa + 121665 * e) % P
    if swap:
        x2, z2 = x3, z3
    return (x2 * pow(z2, P - 2, P) % P).to_bytes(32, "little")


def x25519_public(scalar: bytes) -> bytes:
    return x25519(scalar, (9).to_bytes(32, "little"))


def _add(p: Point, q: Point) -> Point:
    a, b = (p[1] - p[0]) * (q[1] - q[0]) % P, (p[1] + p[0]) * (q[1] + q[0]) % P
    c, d = 2 * p[3] * q[3] * D % P, 2 * p[2] * q[2] % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return e * f % P, g * h % P, f * g % P, e * h % P


def _times(n: int, p: Point) -> Point:
    q = (0, 1, 1, 0)
    while n:
        if n & 1:
            q = _add(q, p)
        p, n = _add(p, p), n >> 1
    return q


def _unpacked(data: bytes) -> Optional[Point]:
    y = int.from_bytes(data, "little")
    sign, y = y >> 255, y & (1 << 255) - 1
    if y >= P:
        return None
    xx = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P:
        x = x * ROOT % P
    if (x * x - xx) % P or not x and sign:
        return None
    if x & 1 != sign:
        x = P - x
    return x, y, 1, x * y % P


def _packed(p: Point) -> bytes:
    z = pow(p[2], P - 2, P)
    x, y = p[0] * z % P, p[1] * z % P
    return (y | (x & 1) << 255).to_bytes(32, "little")


BASE = _unpacked((4 * pow(5, P - 2, P) % P).to_bytes(32, "little"))


def _secret(seed: bytes) -> Tuple[int, bytes]:
    h = hashlib.sha512(seed).digest()
    return int.from_bytes(h[:32], "little") & ~(7 | 1 << 255) | 1 << 254, h[32:]


def ed25519_public(seed: bytes) -> bytes:
    return _packed(_times(_secret(seed)[0], BASE))          # type: ignore[arg-type]


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    a, prefix = _secret(seed)
    public = _packed(_times(a, BASE))                       # type: ignore[arg-type]
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % L
    big = _packed(_times(r, BASE))                          # type: ignore[arg-type]
    k = int.from_bytes(hashlib.sha512(big + public + message).digest(), "little") % L
    return big + ((r + k * a) % L).to_bytes(32, "little")


def ed25519_verify(public: bytes, message: bytes, signature: bytes) -> bool:
    if len(signature) != 64 or len(public) != 32:
        return False
    a, r, s = _unpacked(public), _unpacked(signature[:32]), int.from_bytes(signature[32:], "little")
    if a is None or r is None or s >= L:
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % L
    left, right = _times(s, BASE), _add(r, _times(k, a))    # type: ignore[arg-type]
    return (left[0] * right[2] - right[0] * left[2]) % P == 0 and (left[1] * right[2] - right[1] * left[2]) % P == 0


# ======================================================================= the NIST curves

class Curve:
    """y² = x³ - 3x + b over the integers modulo p, a base point g of order n."""

    def __init__(self, p: int, b: int, n: int, x: int, y: int, bits: int):
        self.p, self.b, self.n, self.g, self.size, self.bits = p, b, n, (x, y), (bits + 7) // 8, bits

    def has(self, x: int, y: int) -> bool:
        return 0 <= x < self.p and 0 <= y < self.p and (y * y - x * x * x + 3 * x - self.b) % self.p == 0

    def _double(self, q):
        x, y, z = q
        p = self.p
        if not y or not z:
            return 0, 1, 0
        d, g = z * z % p, y * y % p
        beta, alpha = x * g % p, 3 * (x - d) * (x + d) % p
        x3 = (alpha * alpha - 8 * beta) % p
        return x3, (alpha * (4 * beta - x3) - 8 * g * g) % p, ((y + z) ** 2 - g - d) % p

    def _plus(self, q, r):
        if not q[2]:
            return r
        if not r[2]:
            return q
        p, (x1, y1, z1), (x2, y2, z2) = self.p, q, r
        a, b = z1 * z1 % p, z2 * z2 % p
        u1, u2, s1, s2 = x1 * b % p, x2 * a % p, y1 * z2 * b % p, y2 * z1 * a % p
        h, t = (u2 - u1) % p, (s2 - s1) % p
        if not h:
            return self._double(q) if not t else (0, 1, 0)
        hh = h * h % p
        hhh, v = h * hh % p, u1 * hh % p
        x3 = (t * t - hhh - 2 * v) % p
        return x3, (t * (v - x3) - s1 * hhh) % p, z1 * z2 * h % p

    def times(self, k: int, q: Tuple[int, int], *more) -> Optional[Tuple[int, int]]:
        """k times a point (plus k2 times another)."""
        out = (0, 1, 0)
        terms = [(k, (*q, 1))] + [(more[i], (*more[i + 1], 1)) for i in range(0, len(more), 2)]
        for bit in range(max(n.bit_length() for n, _q in terms) - 1, -1, -1):
            out = self._double(out)
            for n, point in terms:
                if n >> bit & 1:
                    out = self._plus(out, point)
        if not out[2]:
            return None
        z = pow(out[2], -1, self.p)
        return out[0] * z * z % self.p, out[1] * z * z * z % self.p

    # keys: a private one is its number, a public one x and y
    def private(self) -> bytes:
        while True:
            k = int.from_bytes(os.urandom(self.size), "big") & (1 << self.bits) - 1
            if 0 < k < self.n:
                return k.to_bytes(self.size, "big")

    def public(self, key: bytes) -> Optional[bytes]:
        k = int.from_bytes(key, "big")
        if len(key) != self.size or not 0 < k < self.n:
            return None
        return self._raw(self.times(k, self.g))

    def _raw(self, point) -> bytes:
        return point[0].to_bytes(self.size, "big") + point[1].to_bytes(self.size, "big")

    def point(self, raw: bytes) -> Optional[Tuple[int, int]]:
        if len(raw) != 2 * self.size:
            return None
        x, y = int.from_bytes(raw[:self.size], "big"), int.from_bytes(raw[self.size:], "big")
        return (x, y) if self.has(x, y) else None

    def lifted(self, x_bytes: bytes, odd: Optional[int]) -> Optional[bytes]:
        """The point of an x and whether y is odd (None: the smaller y), as a compressed or compact key has it."""
        x = int.from_bytes(x_bytes, "big")
        if x >= self.p:
            return None
        yy = (x * x * x - 3 * x + self.b) % self.p
        y = pow(yy, (self.p + 1) // 4, self.p)             # (p is 3 modulo 4 on all three)
        if y * y % self.p != yy:
            return None
        if y & 1 != odd if odd is not None else y > self.p - y:
            y = self.p - y
        return self._raw((x, y))

    def shared(self, key: bytes, raw: bytes) -> Optional[bytes]:
        point = self.point(raw)
        found = self.times(int.from_bytes(key, "big"), point) if point else None
        return found[0].to_bytes(self.size, "big") if found else None

    def _number(self, digest: bytes) -> int:
        e = int.from_bytes(digest, "big")
        return e >> max(0, 8 * len(digest) - self.n.bit_length())

    def sign(self, key: bytes, digest: bytes) -> bytes:
        d, e = int.from_bytes(key, "big"), self._number(digest) % self.n
        while True:
            k = int.from_bytes(self.private(), "big")
            r = self.times(k, self.g)[0] % self.n           # type: ignore[index]
            s = pow(k, -1, self.n) * (e + r * d) % self.n
            if r and s:
                return self._raw((r, s))

    def verify(self, raw: bytes, digest: bytes, signature: bytes) -> bool:
        point = self.point(raw)
        if point is None or len(signature) != 2 * self.size:
            return False
        r, s = int.from_bytes(signature[:self.size], "big"), int.from_bytes(signature[self.size:], "big")
        if not 0 < r < self.n or not 0 < s < self.n:
            return False
        w = pow(s, -1, self.n)
        found = self.times(self._number(digest) * w % self.n, self.g, r * w % self.n, point)
        return found is not None and found[0] % self.n == r


CURVES = {
    "P256": Curve(2 ** 256 - 2 ** 224 + 2 ** 192 + 2 ** 96 - 1,
                  0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B,
                  0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551,
                  0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
                  0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5, 256),
    "P384": Curve(2 ** 384 - 2 ** 128 - 2 ** 96 + 2 ** 32 - 1,
                  0xB3312FA7E23EE7E4988E056BE3F82D19181D9C6EFE8141120314088F5013875AC656398D8A2ED19D2A85C8EDD3EC2AEF,
                  0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFC7634D81F4372DDF581A0DB248B0A77AECEC196ACCC52973,
                  0xAA87CA22BE8B05378EB1C71EF320AD746E1D3B628BA79B9859F741E082542A385502F25DBF55296C3A545E3872760AB7,
                  0x3617DE4A96262C6F5D9E98BF9292DC29F8F41DBD289A147CE9DA3113B5F0B8C00A60B1CE1D7E819D7A431D7C90EA0E5F, 384),
    "P521": Curve(2 ** 521 - 1,
                  0x0051953EB9618E1C9A1F929A21A0B68540EEA2DA725B99B315F3B8B489918EF109E156193951EC7E937B1652C0BD3BB1BF073573DF883D2C34F1EF451FD46B503F00,
                  2 ** 521 - 6 * 2 ** 256 + 0x51868783BF2F966B7FCC0148F709A5D03BB5C9B8899C47AEBB6FB71E91386409,
                  0x00C6858E06B70404E9CD9E3ECB662395B4429C648139053FB521F828AF606B4D3DBAA14B5E77EFE75928FE1DC127A2FFA8DE3348B3C1856A429BF97E7E31C2E5BD66,
                  0x011839296A789A3BC0045C8A5FB42C7D1BD998F54449579B446817AFBD17273E662C97EE72995EF42640C550B9013FAD0761353C7086A272C24088BE94769FD16650, 521),
}

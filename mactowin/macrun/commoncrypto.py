"""CommonCrypto's digests, HMAC and key derivation (CC_SHA1, CC_SHA256, CC_MD5..., CCHmac,
CCKeyDerivationPBKDF), on Python's hashlib. Contexts live in the program's memory; their state is
kept here by address."""

from __future__ import annotations

import hashlib
import hmac
from typing import Optional

from .libsystem import libc

_ALGOS = {"MD2": None, "MD4": "md4", "MD5": "md5", "SHA1": "sha1", "SHA224": "sha224", "SHA256": "sha256",
          "SHA384": "sha384", "SHA512": "sha512"}
_HMAC = {0: "sha1", 1: "md5", 2: "sha256", 3: "sha384", 4: "sha512", 5: "sha224"}    # kCCHmacAlg...
_PRF = {1: "sha1", 2: "sha224", 3: "sha256", 4: "sha384", 5: "sha512"}                # kCCPRFHmacAlg...


def _ctxs(L) -> dict:
    if not hasattr(L, "cc_contexts"):
        L.cc_contexts = {}
    return L.cc_contexts


def _register(alg: str, name: str) -> None:
    @libc(f"CC_{alg}")
    def one_shot(L):
        data = L.m.read(L.arg(0), L.arg(1) & 0xFFFFFFFF) if L.arg(1) & 0xFFFFFFFF else b""
        digest = hashlib.new(name, data).digest()
        if L.arg(2):
            L.m.write(L.arg(2), digest)
        L.ret(L.arg(2))

    @libc(f"CC_{alg}_Init")
    def init(L):
        _ctxs(L)[L.arg(0)] = hashlib.new(name)
        L.ret(1)

    @libc(f"CC_{alg}_Update")
    def update(L):
        h = _ctxs(L).setdefault(L.arg(0), hashlib.new(name))
        n = L.arg(2) & 0xFFFFFFFF
        if n:
            h.update(L.m.read(L.arg(1), n))
        L.ret(1)

    @libc(f"CC_{alg}_Final")
    def final(L):
        h = _ctxs(L).pop(L.arg(1), None) or hashlib.new(name)
        if L.arg(0):
            L.m.write(L.arg(0), h.digest())
        L.ret(1)


for _alg, _name in _ALGOS.items():
    if _name and _name in hashlib.algorithms_available:
        _register(_alg, _name)


@libc("CCHmac")
def _cc_hmac(L):
    # (algorithm, key, keyLength, data, dataLength, macOut)
    name = _HMAC.get(L.arg(0) & 0xFFFFFFFF, "sha256")
    key = L.m.read(L.arg(1), L.arg(2)) if L.arg(2) else b""
    data = L.m.read(L.arg(3), L.arg(4)) if L.arg(4) else b""
    L.m.write(L.arg(5), hmac.new(key, data, name).digest())


@libc("CCHmacInit")
def _cc_hmac_init(L):
    name = _HMAC.get(L.arg(1) & 0xFFFFFFFF, "sha256")
    key = L.m.read(L.arg(2), L.arg(3)) if L.arg(3) else b""
    _ctxs(L)[L.arg(0)] = hmac.new(key, b"", name)


@libc("CCHmacUpdate")
def _cc_hmac_update(L):
    h = _ctxs(L).get(L.arg(0))
    if h is not None and L.arg(2):
        h.update(L.m.read(L.arg(1), L.arg(2)))


@libc("CCHmacFinal")
def _cc_hmac_final(L):
    h = _ctxs(L).pop(L.arg(0), None)
    if h is not None:
        L.m.write(L.arg(1), h.digest())


@libc("CCKeyDerivationPBKDF")
def _cc_pbkdf(L):
    # (algorithm, password, passwordLen, salt, saltLen, prf, rounds, derivedKey, derivedKeyLen)
    password = L.m.read(L.arg(1), L.arg(2)) if L.arg(2) else b""
    salt = L.m.read(L.arg(3), L.arg(4)) if L.arg(4) else b""
    out_ptr, out_len = L.arg(7), L.m.u64(L.m.sp)        # the 9th argument is on the stack
    key = hashlib.pbkdf2_hmac(_PRF.get(L.arg(5) & 0xFFFFFFFF, "sha1"), password, salt, L.arg(6) & 0xFFFFFFFF,
                              out_len)
    L.m.write(out_ptr, key)
    L.ret(0)


# ======================================================================= CCCrypt: AES

PARAMETER, TOO_SMALL, DECODE, UNIMPLEMENTED = -4300, -4301, -4304, -4305


class Cryptor:
    """AES in blocks, chained to the one before (CBC) or not (ECB), its end filled up (PKCS 7) or not."""

    def __init__(self, op: int, options: int, key: bytes, iv: bytes):
        from .ciphers import AES

        self.aes, self.sealing, self.pads, self.chained = AES(key), op == 0, bool(options & 1), not options & 2
        self.last, self.held = iv or bytes(16), b""

    def _blocks(self, data: bytes) -> bytes:
        out = bytearray()
        for i in range(0, len(data), 16):
            block = data[i:i + 16]
            if self.sealing:
                if self.chained:
                    block = bytes(a ^ b for a, b in zip(block, self.last))
                self.last = self.aes.encrypt(block)
                out += self.last
            else:
                plain = self.aes.decrypt(block)
                out += bytes(a ^ b for a, b in zip(plain, self.last)) if self.chained else plain
                self.last = block
        return bytes(out)

    def update(self, data: bytes) -> bytes:
        self.held += data
        n = len(self.held) // 16 * 16
        if self.pads and not self.sealing and n == len(self.held) and n:
            n -= 16                                       # the last one says how much of it is filling
        now, self.held = self.held[:n], self.held[n:]
        return self._blocks(now)

    def final(self) -> Optional[bytes]:
        """None if what came is not whole blocks."""
        if self.sealing and self.pads:
            n = 16 - len(self.held) % 16
            return self._blocks(self.held + bytes([n]) * n)
        if len(self.held) % 16:
            return None
        out = self._blocks(self.held)
        if self.pads and out:
            n = out[-1]
            return out[:-n] if 0 < n <= 16 and out.endswith(bytes([n]) * n) else out
        return out


def _cryptor(L):
    op, algorithm, options, key, length, iv = (L.arg(i) for i in range(6))
    if algorithm & 0xFFFFFFFF:                            # DES and what else there was before AES
        return UNIMPLEMENTED
    if length not in (16, 24, 32):
        return PARAMETER
    return Cryptor(op & 0xFFFFFFFF, options & 0xFFFFFFFF, L.m.read(key, length), L.m.read(iv, 16) if iv and not options & 2 else b"")


@libc("CCCrypt")
def _cc_crypt(L):
    # (op, algorithm, options, key, keyLength, iv, data, dataLength | out, room, how many)
    c = _cryptor(L)
    if isinstance(c, int):
        return L.ret(c)
    data = L.m.read(L.arg(6), L.arg(7)) if L.arg(7) else b""
    first = c.update(data)
    end = c.final()
    if end is None:
        return L.ret(-4303)                               # kCCAlignmentError
    out, (where, room, count) = first + end, (L.m.u64(L.m.sp + 8 * i) for i in range(3))
    if count:
        L.m.put_u64(count, len(out))
    if len(out) > room:
        return L.ret(TOO_SMALL)
    if out:
        L.m.write(where, out)
    L.ret(0)


@libc("CCCryptorCreate")
def _cc_create(L):
    c = _cryptor(L)
    if isinstance(c, int):
        return L.ret(c)
    ref = L.malloc_(16)
    _ctxs(L)[ref] = c
    L.m.put_u64(L.arg(6), ref)
    L.ret(0)


@libc("CCCryptorUpdate", "CCCryptorFinal")
def _cc_update(L):
    c = _ctxs(L).get(L.arg(0))
    if not isinstance(c, Cryptor):
        return L.ret(PARAMETER)
    if L.stub_kind == "CCCryptorUpdate":
        out, (where, room, count) = c.update(L.m.read(L.arg(1), L.arg(2)) if L.arg(2) else b""), (L.arg(i) for i in (3, 4, 5))
    else:
        out, (where, room, count) = c.final(), (L.arg(i) for i in (1, 2, 3))
        if out is None:
            return L.ret(-4303)
    if count:
        L.m.put_u64(count, len(out))
    if len(out) > room:
        return L.ret(TOO_SMALL)
    if out:
        L.m.write(where, out)
    L.ret(0)


@libc("CCCryptorGetOutputLength")
def _cc_length(L):
    c = _ctxs(L).get(L.arg(0))
    n = L.arg(1) + (len(c.held) if isinstance(c, Cryptor) else 0)
    L.ret(n // 16 * 16 + (16 if isinstance(c, Cryptor) and c.pads and L.arg(2) & 0xFF else 0))


@libc("CCCryptorRelease")
def _cc_release(L):
    _ctxs(L).pop(L.arg(0), None)
    L.ret(0)


@libc("CCRandomGenerateBytes", "SecRandomCopyBytes")
def _cc_random(L):
    import os

    ptr, n = (L.arg(0), L.arg(1)) if L.stub_kind == "CCRandomGenerateBytes" else (L.arg(2), L.arg(1))
    if n:
        L.m.write(ptr, os.urandom(n))
    L.ret(0)


# ======================================================================= the keychain (SecItem*), kept in memory
# Items added while the program runs are found again until it exits; nothing is written to disk.

errSecSuccess, errSecItemNotFound, errSecDuplicateItem, errSecParam = 0, -25300, -25299, -50


def _query(L, obj: int) -> dict:
    from .foundation import py_str
    from .foundation_collections import _entries

    R = L.m.objc
    out = {}
    for k, v in _entries(R, obj).values():
        out[py_str(R, k)] = v
    return out


def _keychain(L) -> list:
    R = L.m.objc
    return R.data_cells.setdefault("keychain", [])


_MATCH_KEYS = ("_kSecClass", "kSecClass", "_kSecAttrService", "kSecAttrService", "_kSecAttrAccount", "kSecAttrAccount",
               "_kSecAttrServer", "kSecAttrServer", "_kSecAttrLabel", "kSecAttrLabel")


def _attr_text(L, v: int):
    from .foundation import py_value

    R = L.m.objc
    return py_value(R, v) if v else None


def _matches(L, item: dict, query: dict) -> bool:
    for key in _MATCH_KEYS:
        if key in query and _attr_text(L, item.get(key, 0)) != _attr_text(L, query[key]):
            return False
    return True


def _status(L, code: int) -> None:
    L.ret(code & 0xFFFFFFFF)


@libc("SecItemAdd")
def _sec_add(L):
    q = _query(L, L.arg(0))
    if any(_matches(L, it, q) for it in _keychain(L)):
        return _status(L, errSecDuplicateItem)
    _keychain(L).append(q)
    if L.arg(1):
        L.m.put_u64(L.arg(1), 0)
    _status(L, errSecSuccess)


@libc("SecItemCopyMatching")
def _sec_copy(L):
    from .foundation import new_array, new_string
    from .foundation_collections import new_dictionary

    R = L.m.objc
    q = _query(L, L.arg(0))
    hits = [it for it in _keychain(L) if _matches(L, it, q)]
    if L.arg(1):
        L.m.put_u64(L.arg(1), 0)
    if not hits:
        return _status(L, errSecItemNotFound)
    wants_data = "kSecReturnData" in q
    wants_attrs = "kSecReturnAttributes" in q
    limit_all = "kSecMatchLimit" in q and _attr_text(L, q["kSecMatchLimit"]) == ("s", "kSecMatchLimitAll")

    def result(it):
        if wants_attrs:
            return new_dictionary(R, [(new_string(R, k), v) for k, v in it.items() if v])
        if wants_data:
            return it.get("kSecValueData", 0)
        return 0

    out = new_array(R, [result(it) for it in hits]) if limit_all else result(hits[0])
    if L.arg(1):
        L.m.put_u64(L.arg(1), out)
    _status(L, errSecSuccess)


@libc("SecItemUpdate")
def _sec_update(L):
    q = _query(L, L.arg(0))
    changes = _query(L, L.arg(1))
    hits = [it for it in _keychain(L) if _matches(L, it, q)]
    for it in hits:
        it.update(changes)
    _status(L, errSecSuccess if hits else errSecItemNotFound)


@libc("SecItemDelete")
def _sec_delete(L):
    q = _query(L, L.arg(0))
    kept = [it for it in _keychain(L) if not _matches(L, it, q)]
    found = len(kept) != len(_keychain(L))
    _keychain(L)[:] = kept
    _status(L, errSecSuccess if found else errSecItemNotFound)


@libc("SecCopyErrorMessageString")
def _sec_message(L):
    from .foundation import new_string

    msgs = {0: "No error.", -25300: "The specified item could not be found in the keychain.",
            -25299: "The specified item already exists in the keychain.", -50: "One or more parameters passed to a "
            "function were not valid."}
    code = L.arg(0) & 0xFFFFFFFF
    code = code - (1 << 32) if code >> 31 else code
    L.ret(new_string(L.m.objc, msgs.get(code, f"OSStatus {code}")))

"""The host's part of CryptoKit (tools/macrun-swift/overlays/CryptoKit/Host.swift): one function for every operation."""

from __future__ import annotations

import hashlib
import struct
from typing import Callable, Dict, List, Optional

from . import ciphers
from .libsystem import libc

OPERATIONS: Dict[str, Callable[..., Optional[bytes]]] = {
    "gcm.seal": ciphers.gcm_seal, "gcm.open": ciphers.gcm_open, "chacha.seal": ciphers.chacha_seal, "chacha.open": ciphers.chacha_open,
    "wrap": ciphers.key_wrap, "unwrap": ciphers.key_unwrap,
    "ed25519.public": ciphers.ed25519_public, "ed25519.sign": ciphers.ed25519_sign,
    "ed25519.verify": lambda *a: b"" if ciphers.ed25519_verify(*a) else None,
    "x25519.public": ciphers.x25519_public,
    "x25519.shared": lambda key, other: _unless_zero(ciphers.x25519(key, other)),
}


def _unless_zero(shared: bytes) -> Optional[bytes]:
    return shared if any(shared) else None


for _name, _curve in ciphers.CURVES.items():
    OPERATIONS.update({
        f"{_name}.new": _curve.private, f"{_name}.public": _curve.public, f"{_name}.sign": _curve.sign, f"{_name}.shared": _curve.shared,
        f"{_name}.check": lambda raw, c=_curve: b"" if c.point(raw) else None,
        f"{_name}.lift": lambda x, odd=b"", c=_curve: c.lifted(x, odd[0] if odd else None),
        f"{_name}.verify": lambda raw, digest, signature, c=_curve: b"" if c.verify(raw, digest, signature) else None})


def _hashes(L) -> dict:
    return L.m.objc.data_cells.setdefault("crypto-hashes", {})


def _hash(L, what: str, parts: List[bytes]) -> Optional[bytes]:
    held = _hashes(L)
    if what in ("new", "copy"):
        n = L.m.objc.data_cells["crypto-hash"] = L.m.objc.data_cells.get("crypto-hash", 0) + 1
        held[n] = hashlib.new(parts[0].decode()) if what == "new" else held[struct.unpack("<Q", parts[0])[0]].copy()
        return struct.pack("<Q", n)
    n = struct.unpack("<Q", parts[0])[0]
    if what == "update":
        held[n].update(parts[1])
    elif what == "final":
        return held[n].digest()
    else:
        held.pop(n, None)
    return b""


@libc("maclayer_crypto")
def _crypto(L):
    m = L.m
    name, at, count, out, room = m.cstr(L.arg(0)).decode(), L.arg(1), L.arg(2), L.arg(3), L.arg(4)
    where = struct.unpack(f"<{2 * count}Q", m.read(at, 16 * count)) if count else ()
    parts = [m.read(where[2 * i], where[2 * i + 1]) if where[2 * i + 1] else b"" for i in range(count)]
    try:
        got = _hash(L, name[5:], parts) if name.startswith("hash.") else OPERATIONS[name](*parts)
    except ValueError:                                     # a key of a size there is not
        got = None
    if got is None or len(got) > room and got:
        return L.ret(0xFFFFFFFFFFFFFFFF)
    if got:
        m.write(out, got)
    L.ret(len(got))

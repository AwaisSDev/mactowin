"""Security's transforms: base64, base32, zlib and digests of data, alone or joined into a group that is fed
from a stream. (Programs also hand SecEncodeTransformCreate around as a function pointer.)"""

from __future__ import annotations

import base64
import hashlib
import hmac
import zlib
from typing import Dict, List, Optional

from .foundation import fill_error, new_string, py_str
from .libsystem import libc
from .objc import KNOWN_STRING_CONSTANTS, Runtime, host_class

host_class("__SecTransform", "NSObject")
INPUT = "INPUT"
KNOWN_STRING_CONSTANTS.update({
    "_kSecTransformInputAttributeName": INPUT, "_kSecTransformOutputAttributeName": "OUTPUT",
    "_kSecTransformDebugAttributeName": "DEBUG", "_kSecTransformTransformName": "NAME",
    "_kSecBase64Encoding": "base64", "_kSecBase32Encoding": "base32", "_kSecZLibEncoding": "zlib",
    "_kSecDigestMD5": "MD5 Digest", "_kSecDigestSHA1": "SHA1 Digest", "_kSecDigestSHA2": "SHA2 Digest",
    "_kSecDigestHMACMD5": "HMAC-MD5", "_kSecDigestHMACSHA1": "HMAC-SHA1", "_kSecDigestHMACSHA2": "HMAC-SHA2",
    "_kSecDigestTypeAttribute": "Digest Type", "_kSecDigestLengthAttribute": "Digest Length",
    "_kSecDigestHMACKeyAttribute": "HMAC Key"})


class Transform:
    def __init__(self, kind: str, **what):
        self.kind, self.what = kind, what
        self.attributes: Dict[str, int] = {}
        self.sources: Dict[str, "Transform"] = {}         # attribute -> the transform that gives it
        self.members: List["Transform"] = []
        self.last: Optional["Transform"] = None


def _R(L) -> Runtime:
    return L.m.objc


def _new(R: Runtime, t: Transform) -> int:
    obj = R.alloc(R.host("__SecTransform"))
    R.state[("transform", obj)] = t
    return obj


def _get(R: Runtime, obj: int) -> Optional[Transform]:
    return R.state.get(("transform", obj)) if obj else None


@libc("SecEncodeTransformCreate", "SecDecodeTransformCreate")
def _coding(L):
    # (type, *error)
    R = _R(L)
    kind = py_str(R, L.arg(0)) if L.arg(0) else ""
    if kind not in ("base64", "base32", "zlib"):
        if L.arg(1):
            fill_error(R, L.arg(1), "Internal CSSM error", 1, "Unknown encoding")
        return L.ret(0)
    L.ret(_new(R, Transform("encode" if "Encode" in L.stub_kind else "decode", coding=kind)))


@libc("SecDigestTransformCreate")
def _digest(L):
    # (type, length in bits, *error)
    R = _R(L)
    L.ret(_new(R, Transform("digest", type=py_str(R, L.arg(0)) if L.arg(0) else "SHA1 Digest", bits=L.arg(1))))


@libc("SecSignTransformCreate", "SecVerifyTransformCreate")
def _signature(L):
    # (key, *error) or (key, signature, *error)
    R, verify = _R(L), "Verify" in L.stub_kind
    L.ret(_new(R, Transform("verify" if verify else "sign", key=L.arg(0), signature=L.arg(1) if verify else 0)))


@libc("SecTransformCreateReadTransformWithReadStream")
def _reading(L):
    L.ret(_new(_R(L), Transform("read", stream=L.arg(0))))


@libc("SecTransformCreateGroupTransform")
def _group(L):
    L.ret(_new(_R(L), Transform("group")))


@libc("SecTransformConnectTransforms")
def _connect(L):
    # (source, its attribute, destination, its attribute, group, *error) -> the group
    R = _R(L)
    a, b, g = _get(R, L.arg(0)), _get(R, L.arg(2)), _get(R, L.arg(4))
    if a is None or b is None or g is None:
        return L.ret(0)
    b.sources[py_str(R, L.arg(3))] = a
    for t in (a, b):
        if t not in g.members:
            g.members.append(t)
    L.ret(L.arg(4))


@libc("SecTransformSetAttribute")
def _set(L):
    # (transform, key, value, *error)
    R, t = _R(L), _get(_R(L), L.arg(0))
    if t is not None:
        t.attributes[py_str(R, L.arg(1))] = L.arg(2)
    L.ret(int(t is not None))


@libc("SecTransformGetAttribute")
def _attribute(L):
    t = _get(_R(L), L.arg(0))
    L.ret(t.attributes.get(py_str(_R(L), L.arg(1)), 0) if t is not None else 0)


@libc("SecTransformGetTypeID")
def _type_id(L):
    L.ret(0x5EC)


def _stream_bytes(R: Runtime, stream: int) -> bytes:
    if R.send(stream, "streamStatus") == 0:
        R.send(stream, "open")
    buffer, out = R.m.libc.malloc_(65536), bytearray()
    while True:
        n = R.send(stream, "read:maxLength:", buffer, 65536)
        if not 0 < n <= 65536:
            break
        out += R.m.read(buffer, n)
    R.m.libc.free_(buffer)
    return bytes(out)


def _input(R: Runtime, t: Transform, key: str = INPUT) -> bytes:
    from .foundation_extras import data_bytes

    if key in t.sources:
        return run(R, t.sources[key])
    value = t.attributes.get(key, 0)
    if not value:
        return b""
    if R.is_kind(value, "NSInputStream"):
        return _stream_bytes(R, value)
    return py_str(R, value).encode() if R.is_kind(value, "NSString") else data_bytes(R, value)


def _hash_name(kind: str, bits: int) -> str:
    return "md5" if "MD5" in kind else "sha1" if "SHA1" in kind else {224: "sha224", 384: "sha384", 512: "sha512"}.get(
        bits if bits > 64 else bits * 8, "sha256")


def run(R: Runtime, t: Transform) -> bytes:
    if t.kind == "read":
        return _stream_bytes(R, t.what["stream"])
    if t.kind == "group":
        inner = [m for m in t.members if not any(m in o.sources.values() for o in t.members)]
        return run(R, inner[-1]) if inner else b""
    data = _input(R, t)
    if t.kind == "digest":
        name = _hash_name(t.what["type"], t.what["bits"])
        if t.what["type"].startswith("HMAC"):
            return hmac.new(_input(R, t, "HMAC Key"), data, name).digest()
        return hashlib.new(name, data).digest()
    coding = t.what.get("coding")
    if t.kind == "encode":
        return {"base64": base64.b64encode, "base32": base64.b32encode}.get(coding, zlib.compress)(data)
    if t.kind == "decode":
        if coding == "zlib":
            return zlib.decompress(data)
        plain = bytes(b for b in data if b > 32)
        plain += b"=" * (-len(plain) % (4 if coding == "base64" else 8))
        return base64.b64decode(plain) if coding == "base64" else base64.b32decode(plain, casefold=True)
    raise ValueError(t.kind)


@libc("SecTransformExecute")
def _execute(L):
    from .foundation import new_number
    from .foundation_extras import new_data

    R, t = _R(L), _get(_R(L), L.arg(0))
    if t is None:
        return L.ret(0)
    last = t
    if t.kind == "group":
        ends = [m for m in t.members if not any(m in o.sources.values() for o in t.members)]
        last = ends[-1] if ends else t
    try:
        if last.kind in ("sign", "verify"):
            # no public key cryptography here: nothing counts as signed, so nothing is trusted that is not
            return L.ret(new_number(R, False) if last.kind == "verify" else 0)
        L.ret(new_data(R, run(R, t)))
    except (ValueError, zlib.error, OSError) as e:
        if L.arg(1):
            fill_error(R, L.arg(1), "com.apple.security.transforms.error", 1, str(e))
        L.ret(0)


@libc("SecTransformCopyExternalRepresentation")
def _representation(L):
    from .foundation_collections import new_dictionary

    t = _get(_R(L), L.arg(0))
    L.ret(new_dictionary(_R(L), [(new_string(_R(L), k), v) for k, v in t.attributes.items()]) if t is not None else 0)

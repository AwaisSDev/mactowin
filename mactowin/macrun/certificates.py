"""Certificates and trust (SecCertificate, SecPolicy, SecTrust).

A certificate says what is in it. Whether to trust one is a question for the PC's own store, which nothing here asks about
certificates a program brings along: the answer is no unless the certificate itself is among the anchors the program named.
"""

from __future__ import annotations

from typing import Iterator, List, Optional, Tuple

from .foundation import new_array, new_string, py_str
from .libsystem import libc
from .objc import Runtime, host_class

for _name in ("__SecCertificate", "__SecPolicy", "__SecTrust", "__SecKeyPublic"):
    host_class(_name, "NSObject")

NOT_TRUSTED = -67843                                      # errSecNotTrusted
OIDS = {"550403": "common name", "55040a": "organization", "55040b": "unit", "2a864886f70d010901": "email"}


def _parts(data: bytes, at: int = 0, end: Optional[int] = None) -> Iterator[Tuple[int, int, int, int]]:
    """The DER values in a stretch of bytes: (tag, where it starts, where its content starts, where it ends)."""
    end = len(data) if end is None else end
    while at + 2 <= end:
        tag, n, body = data[at], data[at + 1], at + 2
        if n & 0x80:
            k = n & 0x7F
            n, body = int.from_bytes(data[body:body + k], "big"), body + k
        if body + n > end:
            return
        yield tag, at, body, body + n
        at = body + n


class Certificate:
    def __init__(self, der: bytes):
        outer = next(_parts(der), None)
        if outer is None or outer[0] != 0x30:
            raise ValueError("not a certificate")
        self.der = der
        body = next(_parts(der, outer[2], outer[3]))
        fields = list(_parts(der, body[2], body[3]))
        if fields and fields[0][0] == 0xA0:               # the version
            fields = fields[1:]
        if len(fields) < 6:
            raise ValueError("not a certificate")
        serial, _algorithm, issuer, dates, subject, key = fields[:6]
        self.serial = der[serial[2]:serial[3]]
        self.issuer, self.subject = self._name(issuer), self._name(subject)
        self.issuer_der, self.subject_der, self.key_der = (der[f[1]:f[3]] for f in (issuer, subject, key))
        self.dates = [der[p[2]:p[3]].decode("ascii", "replace") for p in _parts(der, dates[2], dates[3])]

    def _name(self, field) -> dict:
        out = {}
        for _t, _s, a, b in _parts(self.der, field[2], field[3]):
            for _t2, _s2, a2, b2 in _parts(self.der, a, b):
                pair = list(_parts(self.der, a2, b2))
                if len(pair) == 2:
                    kind = OIDS.get(self.der[pair[0][2]:pair[0][3]].hex())
                    if kind:
                        out[kind] = self.der[pair[1][2]:pair[1][3]].decode("utf-16-be" if pair[1][0] == 0x1E else "utf-8", "replace")
        return out

    @property
    def summary(self) -> str:
        return next((self.subject[k] for k in ("common name", "unit", "organization", "email") if k in self.subject), "")


def _R(L) -> Runtime:
    return L.m.objc


def _data(R: Runtime, obj: int) -> bytes:
    from .foundation_extras import data_bytes

    return data_bytes(R, obj) if obj else b""


def _new_data(R: Runtime, data: bytes) -> int:
    from .foundation_extras import new_data

    return new_data(R, data)


def new_certificate(R: Runtime, der: bytes) -> int:
    try:
        cert = Certificate(der)
    except (ValueError, StopIteration):
        return 0
    obj = R.alloc(R.host("__SecCertificate"))
    R.state[obj] = cert
    return obj


@libc("SecCertificateCreateWithData")
def _create(L):
    R = _R(L)
    L.ret(new_certificate(R, _data(R, L.arg(1))))


@libc("SecCertificateCopyData", "SecCertificateCopySerialNumberData", "SecCertificateCopyNormalizedIssuerSequence",
      "SecCertificateCopyNormalizedSubjectSequence", "SecCertificateCopySerialNumber")
def _copy_data(L):
    R = _R(L)
    c = R.state.get(L.arg(0))
    if not isinstance(c, Certificate):
        return L.ret(0)
    kind = L.stub_kind
    L.ret(_new_data(R, c.der if kind.endswith("CopyData") else c.serial if "Serial" in kind else c.issuer_der if "Issuer" in kind else c.subject_der))


@libc("SecCertificateCopySubjectSummary")
def _copy_summary(L):
    R = _R(L)
    c = R.state.get(L.arg(0))
    L.ret(new_string(R, c.summary) if isinstance(c, Certificate) else 0)


@libc("SecCertificateCopyCommonName")
def _copy_common_name(L):
    R = _R(L)
    c = R.state.get(L.arg(0))
    if L.arg(1):
        L.m.put_u64(L.arg(1), new_string(R, c.subject["common name"]) if isinstance(c, Certificate) and "common name" in c.subject else 0)
    L.ret(0)


@libc("SecCertificateCopyKey", "SecTrustCopyKey", "SecTrustCopyPublicKey")
def _copy_key(L):
    R = _R(L)
    c = R.state.get(L.arg(0))
    if isinstance(c, Trust):
        c = R.state.get(c.chain[0]) if c.chain else None
    if not isinstance(c, Certificate):
        return L.ret(0)
    obj = R.alloc(R.host("__SecKeyPublic"))
    R.state[obj] = ("public key", c.key_der)
    L.ret(obj)


@libc("SecCertificateCopyValues")
def _copy_values(L):
    from .foundation_collections import new_dictionary

    L.ret(new_dictionary(_R(L), []))


for _i, _fn in enumerate(("SecCertificateGetTypeID", "SecTrustGetTypeID", "SecPolicyGetTypeID", "SecIdentityGetTypeID")):
    libc(_fn)(lambda L, t=0x5EC0 + _i: L.ret(t))


# ======================================================================= policies and trust

class Trust:
    def __init__(self, chain: List[int]):
        self.chain, self.anchors, self.anchors_only = chain, [], False


@libc("SecPolicyCreateBasicX509", "SecPolicyCreateSSL", "SecPolicyCreateRevocation", "SecPolicyCreateWithProperties")
def _policy(L):
    R = _R(L)
    obj = R.alloc(R.host("__SecPolicy"))
    named = L.stub_kind == "SecPolicyCreateSSL" and L.arg(1)
    R.state[obj] = ("policy", L.stub_kind, py_str(R, L.arg(1)) if named else "")
    L.ret(obj)


def _array(R: Runtime, obj: int) -> List[int]:
    if not obj:
        return []
    if not R.is_kind(obj, "NSArray"):
        return [obj]
    return [R.send(obj, "objectAtIndex:", i) for i in range(R.send(obj, "count"))]


@libc("SecTrustCreateWithCertificates")
def _trust_create(L):
    R = _R(L)
    obj = R.alloc(R.host("__SecTrust"))
    R.state[obj] = Trust(_array(R, L.arg(0)))
    L.m.put_u64(L.arg(2), obj)
    L.ret(0)


def _trust(L) -> Trust:
    t = _R(L).state.get(L.arg(0))
    return t if isinstance(t, Trust) else Trust([])


@libc("SecTrustSetAnchorCertificates")
def _trust_anchors(L):
    _trust(L).anchors = _array(_R(L), L.arg(1))
    _trust(L).anchors_only = True
    L.ret(0)


@libc("SecTrustSetAnchorCertificatesOnly")
def _trust_only(L):
    _trust(L).anchors_only = bool(L.arg(1) & 0xFF)
    L.ret(0)


@libc("SecTrustSetPolicies", "SecTrustSetVerifyDate", "SecTrustSetOCSPResponse", "SecTrustSetNetworkFetchAllowed", "SecTrustSetExceptions")
def _trust_set(L):
    L.ret(0)


def trusted(R: Runtime, t: Trust) -> bool:
    ders = {R.state[a].der for a in t.anchors if isinstance(R.state.get(a), Certificate)}
    first = R.state.get(t.chain[0]) if t.chain else None
    return isinstance(first, Certificate) and first.der in ders


@libc("SecTrustEvaluate", "SecTrustGetTrustResult")
def _trust_evaluate(L):
    if L.arg(1):
        L.m.write(L.arg(1), (1 if trusted(_R(L), _trust(L)) else 5).to_bytes(4, "little"))    # proceed; a failure the user may overrule
    L.ret(0)


@libc("SecTrustEvaluateWithError")
def _trust_evaluate_error(L):
    from .foundation import fill_error, from_python

    R = _R(L)
    fine = trusted(R, _trust(L))
    if not fine and L.arg(1):
        err = R.alloc(R.host("NSError"))
        fill_error(R, err, new_string(R, "NSOSStatusErrorDomain"), NOT_TRUSTED,
                   from_python(R, {"NSLocalizedDescription": "The certificate is not trusted."}))
        L.m.put_u64(L.arg(1), err)
    L.ret(int(fine))


@libc("SecTrustGetCertificateCount")
def _trust_count(L):
    L.ret(len(_trust(L).chain))


@libc("SecTrustGetCertificateAtIndex")
def _trust_at(L):
    chain, i = _trust(L).chain, L.arg(1)
    L.ret(chain[i] if i < len(chain) else 0)


@libc("SecTrustCopyCertificateChain", "SecTrustCopyAnchorCertificates")
def _trust_chain(L):
    t = _trust(L)
    L.ret(new_array(_R(L), t.chain if L.stub_kind.endswith("Chain") else t.anchors))


@libc("SecIdentityCopyCertificate")
def _identity_certificate(L):
    L.ret(-25300)

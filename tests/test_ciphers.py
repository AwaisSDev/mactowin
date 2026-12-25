"""The arithmetic of CryptoKit against published test vectors."""

import hashlib

import pytest

from mactowin.macrun import ciphers as c

h = bytes.fromhex


def test_aes_blocks():                                     # FIPS 197, appendix C
    text = h("00112233445566778899aabbccddeeff")
    for size, want in ((16, "69c4e0d86a7b0430d8cdb78070b4c55a"), (24, "dda97ca4864cdfe06eaf70a0ec0d7191"),
                       (32, "8ea2b7ca516745bfeafc49904b496089")):
        aes = c.AES(bytes(range(size)))
        assert aes.encrypt(text) == h(want) and aes.decrypt(h(want)) == text


def test_gcm():                                            # the GCM specification's test cases 2, 4 and 5
    assert c.gcm_seal(bytes(16), bytes(12), bytes(16)) == h("0388dace60b6a392f328c2b971b2fe78ab6e47d42cec13bdf53a67b21257bddf")
    key = h("feffe9928665731c6d6a8f9467308308")
    text = h("d9313225f88406e5a55909c5aff5269a86a7a9531534f7da2e4c303d8a318a721c3c0c95956809532fcf0e2449a6b525b16aedf5aa0de657ba637b39")
    extra = h("feedfacedeadbeeffeedfacedeadbeefabaddad2")
    sealed = c.gcm_seal(key, h("cafebabefacedbaddecaf888"), text, extra)
    assert sealed[-16:] == h("5bc94fbc3221a5db94fae95ae7121a47") and sealed[:4] == h("42831ec2")
    assert c.gcm_seal(key, h("cafebabefacedbad"), text, extra)[-16:] == h("3612d2e79e3b0785561be14aaca2fccb")
    assert c.gcm_open(key, h("cafebabefacedbaddecaf888"), sealed, extra) == text
    assert c.gcm_open(key, h("cafebabefacedbaddecaf888"), sealed, extra[1:]) is None


def test_key_wrap():                                       # RFC 3394, 4.1 and 4.6
    data = h("00112233445566778899aabbccddeeff")
    wrapped = c.key_wrap(bytes(range(16)), data)
    assert wrapped == h("1fa68b0a8112b447aef34bd8fb5a7b829d3e862371d2cfe5")
    assert c.key_unwrap(bytes(range(16)), wrapped) == data and c.key_unwrap(bytes(16), wrapped) is None


def test_chacha():                                         # RFC 8439, 2.8.2
    key, nonce, extra = bytes(range(0x80, 0xA0)), h("070000004041424344454647"), h("50515253c0c1c2c3c4c5c6c7")
    text = (b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it.")
    sealed = c.chacha_seal(key, nonce, text, extra)
    assert sealed[:8] == h("d31a8d34648e60db") and sealed[-16:] == h("1ae10b594f09e26a7e902ecbd0600691")
    assert c.chacha_open(key, nonce, sealed, extra) == text and c.chacha_open(key, nonce, sealed) is None


def test_curve25519():                                     # RFC 7748, 5.2; RFC 8032, 7.1 (test 3)
    scalar = h("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4")
    assert c.x25519(scalar, h("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c")) == \
        h("c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552")
    other = bytes(range(32))
    assert c.x25519(scalar, c.x25519_public(other)) == c.x25519(other, c.x25519_public(scalar))
    seed = h("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7")
    public = c.ed25519_public(seed)
    assert public == h("fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025")
    signature = c.ed25519_sign(seed, h("af82"))
    assert signature == h("6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a")
    assert c.ed25519_verify(public, h("af82"), signature)
    assert not c.ed25519_verify(public, h("af83"), signature) and not c.ed25519_verify(public, h("af82"), signature[:63] + b"\0")


@pytest.mark.parametrize("name", ["P256", "P384", "P521"])
def test_nist_curves(name):
    curve = c.CURVES[name]
    assert curve.has(*curve.g) and curve.times(curve.n - 1, curve.g) == (curve.g[0], curve.p - curve.g[1])
    a, b = curve.private(), curve.private()
    pa, pb = curve.public(a), curve.public(b)
    assert curve.shared(a, pb) == curve.shared(b, pa)
    digest = hashlib.sha256(b"sample").digest()
    signature = curve.sign(a, digest)
    assert curve.verify(pa, digest, signature) and not curve.verify(pb, digest, signature)
    assert not curve.verify(pa, hashlib.sha256(b"test").digest(), signature)
    assert curve.lifted(pa[:curve.size], pa[-1] & 1) == pa


def test_ecdsa_vector():                                   # RFC 6979, A.2.5: P-256, SHA-256, "sample"
    public = h("60fed4ba255a9d31c961eb74c6356d68c049b8923b61fa6ce669622e60f29fb67903fe1008b8bc99a41ae9e95628bc64f2f1b20c2d7e9f5177a3c294d4462299")
    signature = h("efd48b2aacb6a8fd1140dd9cd45e81d69d2c877b56aaf991c34d0ea84eaf3716f7cb1c942d657c41d436c7a1b6e29f65f3e900dbb9aff4064dc4ab2f843acda8")
    assert c.CURVES["P256"].public(h("c9afa9d845ba75166b5c215767b1d6934e50c3db36e89b127b8a622b120f6721")) == public
    assert c.CURVES["P256"].verify(public, hashlib.sha256(b"sample").digest(), signature)

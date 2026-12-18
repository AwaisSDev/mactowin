"""Unit tests for the LZFSE decoder and the asset-catalog reader's error handling (no real apps needed)."""

import struct

import pytest

from mactowin.macrun import lzfse
from mactowin.macrun.assets_car import AssetCatalog


def test_lzfse_uncompressed_block():
    payload = b"hello, asset catalogs"
    stream = b"bvx-" + struct.pack("<I", len(payload)) + payload + b"bvx$"
    assert lzfse.decompress(stream) == payload


def test_lzfse_concatenated_blocks():
    a, b = b"first ", b"second"
    stream = b"bvx-" + struct.pack("<I", len(a)) + a + b"bvx-" + struct.pack("<I", len(b)) + b + b"bvx$"
    assert lzfse.decompress(stream) == a + b


def test_lzfse_rejects_garbage():
    with pytest.raises(ValueError):
        lzfse.decompress(b"not an lzfse stream")


def test_asset_catalog_rejects_non_bom(tmp_path):
    p = tmp_path / "Assets.car"
    p.write_bytes(b"\0" * 64)
    with pytest.raises(ValueError):
        AssetCatalog(str(p))

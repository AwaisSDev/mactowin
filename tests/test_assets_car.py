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


def test_deepmap2_select_goes_by_brightness():
    """Row 2 takes each pixel from the left or from above, as the first channel says, for all three channels."""
    from mactowin.macrun.assets_car import _deepmap2_unfilter

    def residuals(*values):
        coded = [(-v << 1) | 1 if v < 0 else v << 1 for v in values]
        return bytes(c >> 8 for c in coded), bytes(c & 255 for c in coded)
    first = residuals(10, 1, 1, 10, 90, 90, 50, 5, 5)
    second = residuals(0, 0, 0, 0, 0, 0, 0, 0, 0)
    second_moved = residuals(40, 0, 0, 0, 0, 0, 0, 0, 0)
    rows = _deepmap2_unfilter(bytes([0, 1]), first[0] + second[0], first[1] + second[1], 3, 2, 3)
    # pixel 2: above and left are as bright as the corner: a tie, and the left wins, whatever the colours say;
    # pixel 3: above differs from its corner, left does not: from above
    assert rows[1] == [10, 1, 1, 10, 1, 1, 50, 5, 5]
    rows = _deepmap2_unfilter(bytes([0, 1]), first[0] + second_moved[0], first[1] + second_moved[1], 3, 2, 3)
    assert rows[1] == [50, 1, 1, 50, 1, 1, 50, 1, 1]

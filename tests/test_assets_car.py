"""Unit tests for the LZFSE decoder and the asset-catalog reader's error handling (no real apps needed)."""

import struct

import pytest

from maclayer.macrun import lzfse
from maclayer.macrun.assets_car import AssetCatalog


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
    from maclayer.macrun.assets_car import _deepmap2_unfilter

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


def _plain(data: bytes) -> bytes:
    """An LZFSE stream that is not compressed."""
    return b"bvx-" + struct.pack("<I", len(data)) + data + b"bvx$"


def test_deepmap2_average_begins_with_the_pixel_above():
    from maclayer.macrun.assets_car import _deepmap2_unfilter

    low = bytes([200, 0, 0]) + bytes([0, 0, 2 * 5])       # (the sign is in bit 0)
    assert _deepmap2_unfilter(bytes([2, 4]), bytes(6), low, 3, 2, 1) == [[100, 100, 100], [100, 100, 105]]


def test_deepmap_tiles():
    """The older deepmap: tiles of 256 pixels; alpha has a plane of its own beside the numbers of the colours."""
    from maclayer.macrun.assets_car import CARError, decode_deepmap

    def band(encoding, channels, *parts):
        return struct.pack("<IIQ", 5, channels, 0) + b"dmap" + bytes([encoding, 1, 10, channels]) + b"".join(parts)

    def tile(data):
        packed = _plain(data)
        return struct.pack("<I", len(packed)) + packed

    colors = struct.pack("<I", 2) + bytes([1, 2, 3, 9, 4, 5, 6, 9])
    left, right = bytes([255] * 512 + [0] * 256 + [1] * 256), bytes([7, 8, 0, 1])
    out = decode_deepmap(band(4, 4, colors, tile(left), tile(right)), 257, 2, 4)
    assert out == bytes([1, 2, 3, 255]) * 256 + bytes([1, 2, 3, 7]) + bytes([4, 5, 6, 255]) * 256 + bytes([4, 5, 6, 8])
    assert decode_deepmap(band(3, 2, tile(bytes(range(8)))), 2, 2, 2) == bytes(range(8))
    # gray: alpha, a rule for each row (left, up), the high and the low halves of what differs
    assert decode_deepmap(band(2, 2, tile(bytes([255] * 4 + [2, 3] + [0] * 4 + [20, 0, 2, 0]) + bytes(2))), 2, 2, 2) == \
        bytes([10, 255, 10, 255, 11, 255, 10, 255])
    with pytest.raises(CARError):
        decode_deepmap(band(4, 4, colors, tile(left)), 257, 2, 4)


@pytest.mark.parametrize("count", [2, 300])
def test_picture_with_a_table_of_colors(count):
    from maclayer.macrun.assets_car import _decode_palette

    table = b"".join(bytes([200, i & 127, i >> 7, 3]) for i in range(count))           # alpha, red, green, blue
    numbers = [0, 1, count - 1, 1]
    data = struct.pack("<IIH", 0xCAFEF00D, 1, count) + table + struct.pack("<4H" if count > 256 else "<4B", *numbers)
    assert _decode_palette(data, 2, 2, 4) == b"".join(bytes([3, i >> 7, i & 127, 200]) for i in numbers)

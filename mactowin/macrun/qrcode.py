"""QR codes (ISO/IEC 18004) of bytes, for Core Image's CIQRCodeGenerator."""

from __future__ import annotations

from typing import List, Tuple

LEVELS = {"L": (1, 0), "M": (0, 1), "Q": (3, 2), "H": (2, 3)}   # the bits in the format information; the column in the tables
# by level, then version 1 to 40: error correction bytes in a block, and the number of blocks
EC_BYTES = (
    (7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    (10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
    (13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26, 30, 28, 30, 30, 30, 30, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    (17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26, 28, 30, 24, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30))
BLOCKS = (
    (1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25),
    (1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49),
    (1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21, 20, 23, 23, 25, 27, 29, 34, 34, 35, 38, 40, 43, 45, 48, 51, 53, 56, 59, 62, 65, 68),
    (1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25, 25, 25, 34, 30, 32, 35, 37, 40, 42, 45, 48, 51, 54, 57, 60, 63, 66, 70, 74, 77, 81))

EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i], LOG[_x] = _x, _i
    _x = _x << 1 ^ (0x11D if _x & 0x80 else 0)
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def correction(data: List[int], n: int) -> List[int]:
    """n Reed-Solomon bytes for a block."""
    generator = [1]
    for i in range(n):
        generator = [a ^ (EXP[LOG[b] + i] if b else 0) for a, b in zip(generator + [0], [0] + generator)]
    rest = list(data) + [0] * n
    for i in range(len(data)):
        lead = rest[i]
        if lead:
            for j, g in enumerate(generator):
                rest[i + j] ^= EXP[LOG[g] + LOG[lead]] if g else 0
    return rest[-n:]


def alignment(version: int) -> List[int]:
    if version == 1:
        return []
    count, size = version // 7 + 2, 17 + 4 * version
    step = 26 if version == 32 else (version * 4 + count * 2 + 1) // (count * 2 - 2) * 2
    return [6] + sorted(size - 7 - i * step for i in range(count - 1))


def raw_modules(version: int) -> int:
    """How many modules are left for data and correction."""
    out = (16 * version + 128) * version + 64
    if version >= 2:
        n = version // 7 + 2
        out -= (25 * n - 10) * n - 55
        if version >= 7:
            out -= 36
    return out


def _capacity(version: int, column: int) -> int:
    return raw_modules(version) // 8 - EC_BYTES[column][version - 1] * BLOCKS[column][version - 1]


def encode(message: bytes, level: str = "M") -> List[List[bool]]:
    """Rows of modules, True for dark ones. A message too long for a QR code: ValueError."""
    bits_of_level, column = LEVELS.get(level.upper()[:1], LEVELS["M"])
    for version in range(1, 41):
        wide = 8 if version < 10 else 16
        if 4 + wide + 8 * len(message) <= 8 * _capacity(version, column):
            break
    else:
        raise ValueError("too long for a QR code")
    room = _capacity(version, column)
    bits = f"0100{len(message):0{wide}b}" + "".join(f"{b:08b}" for b in message)
    bits += "0" * min(4, 8 * room - len(bits))
    bits += "0" * (-len(bits) % 8)
    data = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    data += [(0xEC, 0x11)[i % 2] for i in range(room - len(data))]
    blocks, n = BLOCKS[column][version - 1], EC_BYTES[column][version - 1]
    short = room // blocks
    parts, at = [], 0
    for i in range(blocks):
        size = short + (i >= blocks - room % blocks)
        parts.append(data[at:at + size])
        at += size
    checks = [correction(p, n) for p in parts]
    stream = [p[i] for i in range(short + 1) for p in parts if i < len(p)] + [c[i] for i in range(n) for c in checks]
    fixed, dark = _patterns(version)
    _place(dark, fixed, stream)
    best = min(range(8), key=lambda m: _penalty(_masked(dark, fixed, m, bits_of_level)))
    return _masked(dark, fixed, best, bits_of_level)


def _patterns(version: int) -> Tuple[List[List[bool]], List[List[bool]]]:
    size = 17 + 4 * version
    fixed, dark = [[False] * size for _ in range(size)], [[False] * size for _ in range(size)]

    def put(x, y, on):
        if 0 <= x < size and 0 <= y < size:
            fixed[y][x], dark[y][x] = True, on

    for i in range(size):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                put(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))
    centers = alignment(version)
    for cy in centers:
        for cx in centers:
            if (cx, cy) not in ((6, 6), (6, size - 7), (size - 7, 6)):
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        put(cx + dx, cy + dy, max(abs(dx), abs(dy)) != 1)
    for i in range(9):                                       # room for the format
        put(8, i, dark[i][8] and fixed[i][8])
        put(i, 8, dark[8][i] and fixed[8][i])
    for i in range(8):
        put(size - 1 - i, 8, False)
        put(8, size - 1 - i, i == 7)
    if version >= 7:
        rest = version
        for _ in range(12):
            rest = rest << 1 ^ (rest >> 11) * 0x1F25
        word = version << 12 | rest
        for i in range(18):
            a, b = size - 11 + i % 3, i // 3
            put(a, b, bool(word >> i & 1))
            put(b, a, bool(word >> i & 1))
    return fixed, dark


def _place(dark, fixed, stream: List[int]) -> None:
    size, i = len(dark), 0
    for right in range(size - 1, 0, -2):
        right -= right <= 6
        for step in range(size):
            for x in (right, right - 1):
                y = size - 1 - step if (right + 1) & 2 == 0 else step
                if not fixed[y][x] and i < 8 * len(stream):
                    dark[y][x] = bool(stream[i >> 3] >> 7 - (i & 7) & 1)
                    i += 1


MASKS = (lambda x, y: (x + y) % 2, lambda x, y: y % 2, lambda x, y: x % 3, lambda x, y: (x + y) % 3, lambda x, y: (x // 3 + y // 2) % 2,
         lambda x, y: x * y % 2 + x * y % 3, lambda x, y: (x * y % 2 + x * y % 3) % 2, lambda x, y: ((x + y) % 2 + x * y % 3) % 2)


def _masked(dark, fixed, mask: int, level: int) -> List[List[bool]]:
    size = len(dark)
    out = [[d != (not f and MASKS[mask](x, y) == 0) for x, (d, f) in enumerate(zip(*rows))] for y, rows in enumerate(zip(dark, fixed))]
    rest = level << 3 | mask
    for _ in range(10):
        rest = rest << 1 ^ (rest >> 9) * 0x537
    word = ((level << 3 | mask) << 10 | rest) ^ 0x5412
    on = [bool(word >> i & 1) for i in range(15)]
    for i in range(6):
        out[i][8] = on[i]
    out[7][8], out[8][8], out[8][7] = on[6], on[7], on[8]
    for i in range(9, 15):
        out[8][14 - i] = on[i]
    for i in range(8):
        out[8][size - 1 - i] = on[i]
    for i in range(8, 15):
        out[size - 15 + i][8] = on[i]
    out[size - 8][8] = True
    return out


def _penalty(m) -> int:
    size, score = len(m), 0
    finder = [True, False, True, True, True, False, True]
    for lines in (m, list(zip(*m))):
        for line in lines:
            run = 1
            for a, b in zip(line, line[1:]):
                run = run + 1 if a == b else 1
                score += 3 if run == 5 else run > 5
            line = [False] * 4 + list(line) + [False] * 4
            for i in range(len(line) - 10):
                part = line[i:i + 11]
                score += 40 * (part == finder + [False] * 4) + 40 * (part == [False] * 4 + finder)
    score += 3 * sum(m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1] for y in range(size - 1) for x in range(size - 1))
    share = sum(map(sum, m)) * 20 - size * size * 10
    return score + 10 * ((abs(share) + size * size - 1) // (size * size) - 1)

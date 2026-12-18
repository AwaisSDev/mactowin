"""Pure-Python LZFSE / LZVN decompressor.

The decoder follows the stream format of Apple's reference implementation (https://github.com/lzfse/lzfse),
which is distributed under the BSD-3-Clause license:

    Copyright (c) 2015-2016, Apple Inc. All rights reserved.

An LZFSE stream is a sequence of blocks, each starting with a four-byte magic:

    bvx-  uncompressed block            bvx1  LZFSE block with uncompressed frequency tables
    bvxn  LZVN-compressed block         bvx2  LZFSE block with compressed frequency tables
    bvx$  end of stream

`decompress()` decodes a whole stream; `lzvn_decompress()` decodes a bare LZVN payload (no block header), which is
how some containers (e.g. compiled asset catalogs) embed LZVN data. Malformed input raises ValueError.
"""

from __future__ import annotations

import struct
from typing import List, Optional, Tuple

__all__ = ['decompress', 'lzvn_decompress', 'LZFSEError']


class LZFSEError(ValueError):
    """Raised for malformed or truncated LZFSE/LZVN data."""


_MAGIC_END = b'bvx$'
_MAGIC_RAW = b'bvx-'
_MAGIC_V1 = b'bvx1'
_MAGIC_V2 = b'bvx2'
_MAGIC_LZVN = b'bvxn'

# Symbol/state counts of the LZFSE entropy coder.
_L_SYMBOLS, _M_SYMBOLS, _D_SYMBOLS, _LIT_SYMBOLS = 20, 20, 64, 256
_L_STATES, _M_STATES, _D_STATES, _LIT_STATES = 64, 64, 256, 1024
_MATCHES_PER_BLOCK = 10000
_LITERALS_PER_BLOCK = 4 * _MATCHES_PER_BLOCK
_V1_HEADER_SIZE = 772  # sizeof(lzfse_compressed_block_header_v1), including its trailing alignment padding

_L_EXTRA_BITS = (0,) * 16 + (2, 3, 5, 8)
_L_BASE = tuple(range(16)) + (16, 20, 28, 60)
_M_EXTRA_BITS = (0,) * 16 + (3, 5, 8, 11)
_M_BASE = tuple(range(16)) + (16, 24, 56, 312)
_D_EXTRA_BITS = tuple(i // 4 for i in range(64))
_D_BASE = (
    0, 1, 2, 3, 4, 6, 8, 10, 12, 16, 20, 24, 28, 36, 44, 52, 60, 76, 92, 108, 124, 156, 188, 220, 252, 316, 380, 444,
    508, 636, 764, 892, 1020, 1276, 1532, 1788, 2044, 2556, 3068, 3580, 4092, 5116, 6140, 7164, 8188, 10236, 12284,
    14332, 16380, 20476, 24572, 28668, 32764, 40956, 49148, 57340, 65532, 81916, 98300, 114684, 131068, 163836,
    196604, 229372,
)

_MASKS = [(1 << n) - 1 for n in range(65)]

# Variable-length code used for the frequency tables of bvx2 headers, indexed by the low 5 bits of the accumulator.
_FREQ_NBITS = (2, 3, 2, 5, 2, 3, 2, 8, 2, 3, 2, 5, 2, 3, 2, 14, 2, 3, 2, 5, 2, 3, 2, 8, 2, 3, 2, 5, 2, 3, 2, 14)
_FREQ_VALUE = (0, 2, 1, 4, 0, 3, 1, -1, 0, 2, 1, 5, 0, 3, 1, -1, 0, 2, 1, 6, 0, 3, 1, -1, 0, 2, 1, 7, 0, 3, 1, -1)


def _check_freq(freq, nstates: int, what: str) -> None:
    if sum(freq) > nstates:
        raise LZFSEError(f'LZFSE: {what} frequency table overflows {nstates} states')


def _clz32(x: int) -> int:
    return 32 - x.bit_length()


def _literal_table(freq) -> Tuple[List[int], List[int], List[int]]:
    """Decoder table for the literal stream: per state, (bits to read, symbol, next-state base)."""
    nstates = _LIT_STATES
    n_clz = _clz32(nstates)
    ks: List[int] = []
    syms: List[int] = []
    deltas: List[int] = []
    for sym, f in enumerate(freq):
        if not f:
            continue
        k = _clz32(f) - n_clz
        j0 = ((2 * nstates) >> k) - f
        for j in range(f):
            if j < j0:
                ks.append(k)
                deltas.append(((f + j) << k) - nstates)
            else:
                ks.append(k - 1)
                deltas.append((j - j0) << (k - 1))
            syms.append(sym)
    if len(ks) < nstates:  # unused states (sum of freq < nstates): never reached by a valid stream
        pad = nstates - len(ks)
        ks += [0] * pad
        syms += [0] * pad
        deltas += [0] * pad
    return ks, syms, deltas


def _value_table(nstates: int, freq, vbits, vbase) -> List[Tuple[int, int, int, int]]:
    """Decoder table for an L/M/D stream: per state, (total bits, value bits, next-state base, value base)."""
    n_clz = _clz32(nstates)
    table: List[Tuple[int, int, int, int]] = []
    for sym, f in enumerate(freq):
        if not f:
            continue
        k = _clz32(f) - n_clz
        j0 = ((2 * nstates) >> k) - f
        vb, base = vbits[sym], vbase[sym]
        for j in range(f):
            if j < j0:
                table.append((k + vb, vb, ((f + j) << k) - nstates, base))
            else:
                table.append((k - 1 + vb, vb, (j - j0) << (k - 1), base))
    table += [(0, 0, 0, 0)] * (nstates - len(table))
    return table


def _init_backward_bits(buf: bytes, start: int, end: int, n: int) -> Tuple[int, int, int]:
    """Start an FSE input stream, whose bits are consumed from the end of buf[start:end] towards its start.

    Returns (accumulator, number of valid bits, byte position of the unread part).
    """
    if not -7 <= n <= 0:
        raise LZFSEError('LZFSE: bad bit-stream padding')
    nbytes = 8 if n else 7
    if end - nbytes < start:
        raise LZFSEError('LZFSE: bit stream too short')
    pos = end - nbytes
    accum = int.from_bytes(buf[pos:end], 'little')
    nbits = n + nbytes * 8
    if accum >> nbits:
        raise LZFSEError('LZFSE: bad bit-stream padding')
    return accum, nbits, pos


def _parse_v2_header(data: bytes, pos: int, end: int) -> Tuple[dict, int]:
    if pos + 32 > end:
        raise LZFSEError('LZFSE: truncated bvx2 header')
    n_raw, v0, v1, v2 = struct.unpack_from('<IQQQ', data, pos + 4)
    header_size = v2 & 0xffffffff
    if header_size < 32 or pos + header_size > end:
        raise LZFSEError('LZFSE: bad bvx2 header size')
    h = {
        'n_raw': n_raw,
        'n_literals': v0 & 0xfffff,
        'n_literal_payload': (v0 >> 20) & 0xfffff,
        'n_matches': (v0 >> 40) & 0xfffff,
        'literal_bits': ((v0 >> 60) & 7) - 7,
        'literal_state': [(v1 >> s) & 0x3ff for s in (0, 10, 20, 30)],
        'n_lmd_payload': (v1 >> 40) & 0xfffff,
        'lmd_bits': ((v1 >> 60) & 7) - 7,
        'l_state': (v2 >> 32) & 0x3ff,
        'm_state': (v2 >> 42) & 0x3ff,
        'd_state': (v2 >> 52) & 0x3ff,
    }
    # Variable-length coded frequency tables, LSB first.
    src = pos + 32
    src_end = pos + header_size
    freqs = [0] * (_L_SYMBOLS + _M_SYMBOLS + _D_SYMBOLS + _LIT_SYMBOLS)
    if src != src_end:
        accum = 0
        accum_nbits = 0
        for i in range(len(freqs)):
            while src < src_end and accum_nbits + 8 <= 32:
                accum |= data[src] << accum_nbits
                accum_nbits += 8
                src += 1
            b = accum & 31
            nbits = _FREQ_NBITS[b]
            if nbits == 8:
                value = 8 + ((accum >> 4) & 0xf)
            elif nbits == 14:
                value = 24 + ((accum >> 4) & 0x3ff)
            else:
                value = _FREQ_VALUE[b]
            if nbits > accum_nbits:
                raise LZFSEError('LZFSE: truncated frequency tables')
            freqs[i] = value
            accum >>= nbits
            accum_nbits -= nbits
        if accum_nbits >= 8 or src != src_end:
            raise LZFSEError('LZFSE: bad frequency table length')
    _split_freqs(h, freqs)
    return h, header_size


def _split_freqs(h: dict, freqs: List[int]) -> None:
    a = _L_SYMBOLS
    b = a + _M_SYMBOLS
    c = b + _D_SYMBOLS
    h['l_freq'], h['m_freq'], h['d_freq'], h['lit_freq'] = freqs[:a], freqs[a:b], freqs[b:c], freqs[c:]


def _parse_v1_header(data: bytes, pos: int, end: int) -> Tuple[dict, int]:
    if pos + _V1_HEADER_SIZE > end:
        raise LZFSEError('LZFSE: truncated bvx1 header')
    (n_raw, _n_payload, n_literals, n_matches, n_lit_payload, n_lmd_payload, literal_bits, s0, s1, s2, s3,
     lmd_bits, l_state, m_state, d_state) = struct.unpack_from('<6Ii4HiHHH', data, pos + 4)
    h = {
        'n_raw': n_raw, 'n_literals': n_literals, 'n_literal_payload': n_lit_payload, 'n_matches': n_matches,
        'literal_bits': literal_bits, 'literal_state': [s0, s1, s2, s3], 'n_lmd_payload': n_lmd_payload,
        'lmd_bits': lmd_bits, 'l_state': l_state, 'm_state': m_state, 'd_state': d_state,
    }
    _split_freqs(h, list(struct.unpack_from('<360H', data, pos + 50)))
    return h, _V1_HEADER_SIZE


def _decode_lzfse_block(data: bytes, pos: int, end: int, out: bytearray, v2: bool) -> int:
    """Decode one bvx1/bvx2 block at `pos`, appending to `out`. Returns the position after the block."""
    h, header_size = (_parse_v2_header if v2 else _parse_v1_header)(data, pos, end)
    n_literals = h['n_literals']
    n_matches = h['n_matches']
    if n_literals > _LITERALS_PER_BLOCK or n_matches > _MATCHES_PER_BLOCK or n_literals % 4:
        raise LZFSEError('LZFSE: bad block header counts')
    if any(s >= _LIT_STATES for s in h['literal_state']) or h['l_state'] >= _L_STATES \
            or h['m_state'] >= _M_STATES or h['d_state'] >= _D_STATES:
        raise LZFSEError('LZFSE: bad initial FSE state')
    _check_freq(h['l_freq'], _L_STATES, 'L')
    _check_freq(h['m_freq'], _M_STATES, 'M')
    _check_freq(h['d_freq'], _D_STATES, 'D')
    _check_freq(h['lit_freq'], _LIT_STATES, 'literal')
    lit_start = pos + header_size
    lmd_start = lit_start + h['n_literal_payload']
    lmd_end = lmd_start + h['n_lmd_payload']
    if lmd_end > end:
        raise LZFSEError('LZFSE: truncated block payload')

    # Literals: four interleaved FSE states over one backward bit stream.
    ks, syms, deltas = _literal_table(h['lit_freq'])
    # Like the reference decoder, the bit readers may load (but never use) bytes preceding their payload.
    accum, nbits, bpos = _init_backward_bits(data, 0, lmd_start, h['literal_bits'])
    st0, st1, st2, st3 = h['literal_state']
    literals = bytearray(n_literals)
    masks = _MASKS
    for i in range(0, n_literals, 4):
        if nbits < 40:  # refill whole bytes (4 literals need at most 40 bits)
            take = min((63 - nbits) >> 3, bpos)
            p = bpos - take
            accum = ((accum & masks[nbits]) << (take << 3)) | int.from_bytes(data[p:bpos], 'little')
            nbits += take << 3
            bpos = p
        k = ks[st0]
        nbits -= k
        literals[i] = syms[st0]
        st0 = deltas[st0] + ((accum >> nbits) & masks[k])
        k = ks[st1]
        nbits -= k
        literals[i + 1] = syms[st1]
        st1 = deltas[st1] + ((accum >> nbits) & masks[k])
        k = ks[st2]
        nbits -= k
        literals[i + 2] = syms[st2]
        st2 = deltas[st2] + ((accum >> nbits) & masks[k])
        k = ks[st3]
        nbits -= k
        literals[i + 3] = syms[st3]
        st3 = deltas[st3] + ((accum >> nbits) & masks[k])
        if nbits < 0:
            raise LZFSEError('LZFSE: literal stream overrun')

    # L, M, D triples.
    l_tab = _value_table(_L_STATES, h['l_freq'], _L_EXTRA_BITS, _L_BASE)
    m_tab = _value_table(_M_STATES, h['m_freq'], _M_EXTRA_BITS, _M_BASE)
    d_tab = _value_table(_D_STATES, h['d_freq'], _D_EXTRA_BITS, _D_BASE)
    accum, nbits, bpos = _init_backward_bits(data, 0, lmd_end, h['lmd_bits'])
    l_state, m_state, d_state = h['l_state'], h['m_state'], h['d_state']
    D = -1
    lit_pos = 0
    out_start = len(out)
    for _ in range(n_matches):
        if nbits < 56:  # one L, M, D triple needs at most 14 + 17 + 23 bits
            take = min((63 - nbits) >> 3, bpos)
            p = bpos - take
            accum = ((accum & masks[nbits]) << (take << 3)) | int.from_bytes(data[p:bpos], 'little')
            nbits += take << 3
            bpos = p
        tb, vb, delta, base = l_tab[l_state]
        nbits -= tb
        v = (accum >> nbits) & masks[tb]
        l_state = delta + (v >> vb)
        L = base + (v & masks[vb])
        tb, vb, delta, base = m_tab[m_state]
        nbits -= tb
        v = (accum >> nbits) & masks[tb]
        m_state = delta + (v >> vb)
        M = base + (v & masks[vb])
        tb, vb, delta, base = d_tab[d_state]
        nbits -= tb
        v = (accum >> nbits) & masks[tb]
        d_state = delta + (v >> vb)
        new_d = base + (v & masks[vb])
        if nbits < 0:
            raise LZFSEError('LZFSE: L/M/D stream overrun')
        if new_d:
            D = new_d
        if L:
            if lit_pos + L > n_literals:
                raise LZFSEError('LZFSE: literal run past end of literals')
            out += literals[lit_pos:lit_pos + L]
            lit_pos += L
        if M:
            n = len(out)
            if D <= 0 or D > n:
                raise LZFSEError('LZFSE: match distance out of range')
            s = n - D
            if D >= M:
                out += out[s:s + M]
            else:
                chunk = out[s:n]
                out += (chunk * (M // D + 1))[:M]
    if len(out) - out_start != h['n_raw']:
        raise LZFSEError('LZFSE: block size mismatch')
    return lmd_end


# LZVN opcode kinds.
_SML_D, _MED_D, _LRG_D, _PRE_D, _SML_M, _LRG_M, _SML_L, _LRG_L, _NOP, _EOS, _UDEF = range(11)


def _build_lzvn_table() -> bytes:
    t = bytearray(256)
    for opc in range(256):
        row, low = opc >> 3, opc & 7
        if 0x70 <= opc < 0x80 or 0xd0 <= opc < 0xe0:
            kind = _UDEF
        elif 0xa0 <= opc < 0xc0:
            kind = _MED_D
        elif opc == 0xe0:
            kind = _LRG_L
        elif 0xe0 < opc < 0xf0:
            kind = _SML_L
        elif opc == 0xf0:
            kind = _LRG_M
        elif opc > 0xf0:
            kind = _SML_M
        elif low == 7:
            kind = _LRG_D
        elif low == 6:
            if opc == 0x06:
                kind = _EOS
            elif opc in (0x0e, 0x16):
                kind = _NOP
            elif row < 8:
                kind = _UDEF
            else:
                kind = _PRE_D
        else:
            kind = _SML_D
        t[opc] = kind
    return bytes(t)


_LZVN_KIND = _build_lzvn_table()


def _lzvn_decode(data: bytes, pos: int, end: int, out: bytearray, max_out: Optional[int]) -> Tuple[int, bool]:
    """Decode LZVN opcodes from data[pos:end] into `out`. Returns (position after the stream, saw end-of-stream)."""
    kinds = _LZVN_KIND
    D = 0
    limit = max_out if max_out is not None else -1
    while pos < end:
        opc = data[pos]
        kind = kinds[opc]
        if kind == _SML_D:
            if pos + 2 > end:
                break
            L = opc >> 6
            M = ((opc >> 3) & 7) + 3
            D = ((opc & 7) << 8) | data[pos + 1]
            pos += 2
        elif kind == _MED_D:
            if pos + 3 > end:
                break
            L = (opc >> 3) & 3
            opc23 = data[pos + 1] | (data[pos + 2] << 8)
            M = (((opc & 7) << 2) | (opc23 & 3)) + 3
            D = opc23 >> 2
            pos += 3
        elif kind == _LRG_D:
            if pos + 3 > end:
                break
            L = opc >> 6
            M = ((opc >> 3) & 7) + 3
            D = data[pos + 1] | (data[pos + 2] << 8)
            pos += 3
        elif kind == _PRE_D:
            L = opc >> 6
            M = ((opc >> 3) & 7) + 3
            pos += 1
        elif kind == _SML_M:
            L = 0
            M = opc & 0xf
            pos += 1
        elif kind == _LRG_M:
            if pos + 2 > end:
                break
            L = 0
            M = data[pos + 1] + 16
            pos += 2
        elif kind == _SML_L:
            L = opc & 0xf
            M = 0
            pos += 1
        elif kind == _LRG_L:
            if pos + 2 > end:
                break
            L = data[pos + 1] + 16
            M = 0
            pos += 2
        elif kind == _NOP:
            pos += 1
            continue
        elif kind == _EOS:
            if pos + 8 > end:
                break
            return pos + 8, True
        else:
            raise LZFSEError(f'LZVN: undefined opcode 0x{opc:02x}')
        if L:
            if pos + L > end:
                raise LZFSEError('LZVN: truncated literal')
            out += data[pos:pos + L]
            pos += L
        if M:
            n = len(out)
            if D <= 0 or D > n:
                raise LZFSEError('LZVN: match distance out of range')
            s = n - D
            if D >= M:
                out += out[s:s + M]
            else:
                chunk = out[s:n]
                out += (chunk * (M // D + 1))[:M]
        if 0 <= limit < len(out):
            raise LZFSEError('LZVN: output larger than expected')
    if pos > end:
        raise LZFSEError('LZVN: truncated stream')
    return pos, False


def lzvn_decompress(data: bytes, size: Optional[int] = None) -> bytes:
    """Decode a bare LZVN stream (no bvxn block header). `size`, when known, is the expected output size."""
    data = bytes(data)
    out = bytearray()
    _pos, _eos = _lzvn_decode(data, 0, len(data), out, size)
    if size is not None and len(out) != size:
        raise LZFSEError(f'LZVN: decoded {len(out)} bytes, expected {size}')
    return bytes(out)


def decompress(data: bytes, max_size: Optional[int] = None) -> bytes:
    """Decompress a complete LZFSE stream (any mix of bvx-/bvx1/bvx2/bvxn blocks, ending with bvx$).

    `max_size` optionally bounds the output size (ValueError when exceeded).
    """
    data = bytes(data)
    out = bytearray()
    pos = 0
    end = len(data)
    while True:
        if pos + 4 > end:
            raise LZFSEError('LZFSE: truncated stream (no end-of-stream block)')
        magic = data[pos:pos + 4]
        if magic == _MAGIC_END:
            break
        if magic == _MAGIC_RAW:
            if pos + 8 > end:
                raise LZFSEError('LZFSE: truncated block header')
            n = struct.unpack_from('<I', data, pos + 4)[0]
            if pos + 8 + n > end:
                raise LZFSEError('LZFSE: truncated uncompressed block')
            out += data[pos + 8:pos + 8 + n]
            pos += 8 + n
        elif magic == _MAGIC_LZVN:
            if pos + 12 > end:
                raise LZFSEError('LZFSE: truncated block header')
            n_raw, n_payload = struct.unpack_from('<II', data, pos + 4)
            start = pos + 12
            if start + n_payload > end:
                raise LZFSEError('LZFSE: truncated LZVN block')
            before = len(out)
            # Matches may reach back into earlier blocks, so decode straight into the shared output buffer.
            stop, eos = _lzvn_decode(data, start, start + n_payload, out, before + n_raw)
            if not eos or len(out) - before != n_raw or stop != start + n_payload:
                raise LZFSEError('LZFSE: bad LZVN block')
            pos = start + n_payload
        elif magic in (_MAGIC_V1, _MAGIC_V2):
            pos = _decode_lzfse_block(data, pos, end, out, magic == _MAGIC_V2)
        else:
            raise LZFSEError(f'LZFSE: bad block magic {magic!r} at offset {pos}')
        if max_size is not None and len(out) > max_size:
            raise LZFSEError('LZFSE: output larger than allowed')
    return bytes(out)

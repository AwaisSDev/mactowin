"""Sound files: how they are read, how long they last, and playing them."""

import io
import struct
import wave

import pytest

from maclayer.macrun import audio

RATE80 = struct.pack(">HQ", 16383 + 14, 22050 << (63 - 14))          # 22050 as an 80 bit number


def aiff(samples: bytes, bits: int, kind: bytes = b"", channels: int = 1) -> bytes:
    frames = len(samples) * 8 // bits // channels
    comm = struct.pack(">hIh", channels, frames, bits) + RATE80 + (kind + b"\0\0" if kind else b"")
    body = b"COMM" + struct.pack(">I", len(comm)) + comm + b"SSND" + struct.pack(">III", len(samples) + 8, 0, 0) + samples
    return b"FORM" + struct.pack(">I", len(body) + 4) + (b"AIFC" if kind else b"AIFF") + body


def heard(data: bytes):
    s = audio.read_sound(data)
    with wave.open(io.BytesIO(s.data)) as w:
        return w.getframerate(), w.getsampwidth(), w.readframes(w.getnframes())


def test_apples_formats_become_wav():
    values = (0, 1000, -1000, 32767, -32768)
    wanted = struct.pack("<5h", *values)
    assert heard(aiff(struct.pack(">5h", *values), 16)) == (22050, 2, wanted)
    assert heard(aiff(wanted, 16, b"sowt"))[2] == wanted                                  # the little end first
    assert heard(aiff(b"\0\x7f\x80", 8)) == (22050, 1, b"\x80\xff\0")
    assert heard(aiff(b"\x01\x02\x03", 24)) == (22050, 3, b"\x03\x02\x01")
    assert heard(aiff(struct.pack(">3f", 0, 1, -2), 32, b"fl32"))[2] == struct.pack("<3h", 0, 32767, -32767)
    desc = struct.pack(">d4sIIIII", 8000.0, b"lpcm", 2, 2, 1, 1, 16)                     # little end first
    caf = b"caff\0\1\0\0desc" + struct.pack(">q", 32) + desc + b"data" + struct.pack(">qI", -1, 0) + wanted
    assert heard(caf) == (8000, 2, wanted)
    assert heard(b".snd" + struct.pack(">5I", 24, 10, 3, 8000, 1) + struct.pack(">5h", *values)) == (8000, 2, wanted)


def test_how_long():
    assert audio.read_sound(aiff(bytes(22050), 8)).seconds == 1.0
    frame = b"\xff\xfb\x90\x00" + bytes(413)                                             # 128 kbit/s, 44100 Hz
    assert abs(audio.read_sound(frame * 10).seconds - 10 * 1152 / 44100) < 1e-9
    about = frame[:36] + b"Info" + frame[40:]                                            # says how many follow
    assert abs(audio.read_sound(about + frame * 10).seconds - 10 * 1152 / 44100) < 1e-9


@pytest.mark.parametrize("data", [b"", b"hello", b"RIFF\0\0\0\0WAVE", b"FORM\0\0\0\0AIFFCOMM\0\0\0\x12\0", b"caff", b"\xff\xfb"])
def test_what_is_no_sound(data):
    with pytest.raises(ValueError):
        audio.read_sound(data)


def test_the_systems_own():
    assert 0.2 < audio.alert("Glass").seconds < 3 and audio.alert("Glas") is None

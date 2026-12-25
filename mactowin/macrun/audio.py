"""Sounds: what kind of file they are, how long they last, NSSound and AVAudioPlayer.

Windows plays WAV, MP3 and AAC itself (gui/win32_sound.py); Apple's own formats are turned into WAV first. Without
a display nothing is heard, but time passes and the delegates hear about the end."""

from __future__ import annotations

import io
import math
import struct
import sys
import wave
from typing import Dict, List, Optional, Tuple

from . import appkit
from .foundation import new_array, new_string, py_str, set_error
from .libsystem import libc
from .objc import Runtime, classmethod_, host_class, method

for _name in ("NSSound", "AVAudioPlayer"):
    host_class(_name, "NSObject")


# ======================================================================= files

class Pcm:
    """Samples as numbers, little end first."""

    def __init__(self, channels: int, rate: float, bits: int, data: bytes):
        self.channels, self.rate, self.bits, self.data = channels, rate, bits, data

    @property
    def seconds(self) -> float:
        frame = self.channels * self.bits // 8
        return len(self.data) / frame / self.rate if frame and self.rate else 0.0

    def wav(self) -> bytes:
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(self.channels)
            w.setsampwidth(self.bits // 8)
            w.setframerate(int(round(self.rate)))
            w.writeframes(self.data)
        return out.getvalue()


def _swapped(data: bytes, size: int) -> bytes:
    """Numbers of size bytes, the other end first."""
    if size == 1:
        return bytes(data)
    data = bytearray(data[:len(data) // size * size])
    out = bytearray(len(data))
    for i in range(size):
        out[i::size] = data[size - 1 - i::size]
    return bytes(out)


def _from_floats(data: bytes, size: int, little: bool) -> bytes:
    n = len(data) // size
    values = struct.unpack(f"{'<' if little else '>'}{n}{'f' if size == 4 else 'd'}", data[:n * size])
    return struct.pack(f"<{n}h", *(int(max(-1.0, min(1.0, v)) * 32767) for v in values))


def _law(data: bytes, a_law: bool) -> bytes:
    """8 bit telephone samples as 16 bit ones."""
    table = []
    for b in range(256):
        if a_law:
            b ^= 0x55
            e, m = b >> 4 & 7, b & 15
            v = (m << 4) + 8 if e == 0 else (m << 4) + 0x108 << e - 1
            table.append(v if b & 0x80 else -v)
        else:
            b = ~b & 0xFF
            v = ((b & 15) << 3) + 0x84 << (b >> 4 & 7)
            table.append(0x84 - v if b & 0x80 else v - 0x84)
    return struct.pack(f"<{len(data)}h", *(table[b] for b in data))


def _ima4(data: bytes, channels: int) -> bytes:
    """Apple's IMA 4:1: packets of 34 bytes, 64 samples each, one after another for each channel."""
    steps = [7]
    for v in (8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118,
              130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060,
              1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484,
              7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767):
        steps.append(v)
    move = (-1, -1, -1, -1, 2, 4, 6, 8)
    lanes: List[List[int]] = [[] for _ in range(channels)]
    last = [(1 << 20, -1)] * channels
    for p in range(len(data) // 34):
        lane, one = lanes[p % channels], data[34 * p:34 * p + 34]
        head = struct.unpack(">H", one[:2])[0]
        value, index = head & 0xFF80, min(88, head & 0x7F)
        value -= 0x10000 if value & 0x8000 else 0
        before = last[p % channels]                       # (the head has only the upper bits of the last sample)
        if before[1] == index and abs(before[0] - value) <= 0x7F:
            value = before[0]
        for b in one[2:]:
            for n in (b & 15, b >> 4):
                step = steps[index]
                d = (step >> 3) + (step if n & 4 else 0) + (step >> 1 if n & 2 else 0) + (step >> 2 if n & 1 else 0)
                value = max(-32768, min(32767, value - d if n & 8 else value + d))
                index = max(0, min(88, index + move[n & 7]))
                lane.append(value)
        last[p % channels] = value, index
    n = min(map(len, lanes))
    return struct.pack(f"<{n * channels}h", *(lanes[c][i] for i in range(n) for c in range(channels)))


def _samples(kind: bytes, data: bytes, bits: int, little: bool = False, signed8: bool = True) -> Tuple[int, bytes]:
    """(bits, samples as a WAV has them) of a sound in one of the formats AIFF-C and CAF name."""
    if kind in (b"fl32", b"FL32", b"fl64", b"FL64"):
        return 16, _from_floats(data, 4 if kind[2:] == b"32" else 8, little)
    if kind in (b"ulaw", b"ULAW", b"alaw", b"ALAW"):
        return 16, _law(data, kind.lower() == b"alaw")
    size = (bits + 7) // 8
    if size == 1:                                         # a WAV's single bytes have no sign
        return 8, bytes(b ^ 0x80 for b in data) if signed8 else bytes(data)
    return size * 8, bytes(data) if little else _swapped(data, size)


def _aiff(d: bytes) -> Pcm:
    at, common, sound = 12, None, b""
    while at + 8 <= len(d):
        name, size = struct.unpack(">4sI", d[at:at + 8])
        body = d[at + 8:at + 8 + size]
        if name == b"COMM":
            channels, _frames, bits = struct.unpack(">hIh", body[:8])
            power, fraction = struct.unpack(">HQ", body[8:18])          # an 80 bit number
            rate = math.ldexp(fraction, (power & 0x7FFF) - 16383 - 63)
            common = channels, bits, rate, body[18:22] if d[8:12] == b"AIFC" else b"NONE"
        elif name == b"SSND":
            sound = body[8 + struct.unpack(">I", body[:4])[0]:]
        at += 8 + size + (size & 1)
    if common is None:
        raise ValueError("an AIFF without a description")
    channels, bits, rate, kind = common
    if kind == b"ima4":
        return Pcm(channels, rate, 16, _ima4(sound, channels))
    if kind not in (b"NONE", b"twos", b"sowt", b"in24", b"in32", b"fl32", b"FL32", b"fl64", b"FL64", b"ulaw", b"ULAW", b"alaw", b"ALAW"):
        raise ValueError(f"the sound format {kind!r} is not supported")
    return Pcm(channels, rate, *_samples(kind, sound, bits, little=kind == b"sowt"))


def _caf(d: bytes) -> Pcm:
    at, about, sound = 8, None, b""
    while at + 12 <= len(d):
        name, size = struct.unpack(">4sq", d[at:at + 12])
        body = d[at + 12:at + 12 + size] if size >= 0 else d[at + 12:]
        if name == b"desc":
            about = struct.unpack(">d4sIIIII", body[:32])
        elif name == b"data":
            sound = body[4:]                              # (after the number of edits)
        if size < 0:
            break
        at += 12 + size
    if about is None:
        raise ValueError("a CAF without a description")
    rate, kind, flags, _packet, _frames, channels, bits = about
    if kind == b"lpcm":
        if flags & 1:
            return Pcm(channels, rate, 16, _from_floats(sound, bits // 8, bool(flags & 2)))
        return Pcm(channels, rate, *_samples(b"NONE", sound, bits, little=bool(flags & 2)))
    if kind == b"ima4":
        return Pcm(channels, rate, 16, _ima4(sound, channels))
    if kind in (b"ulaw", b"alaw"):
        return Pcm(channels, rate, *_samples(kind, sound, 8))
    raise ValueError(f"the sound format {kind!r} is not supported")


def _au(d: bytes) -> Pcm:
    start, size, kind, rate, channels = struct.unpack(">5I", d[4:24])
    sound = d[start:start + size] if size != 0xFFFFFFFF else d[start:]
    if kind in (1, 27):
        return Pcm(channels, rate, 16, _law(sound, kind == 27))
    if kind in (6, 7):
        return Pcm(channels, rate, 16, _from_floats(sound, 4 if kind == 6 else 8, False))
    if kind not in (2, 3, 4, 5):
        raise ValueError(f"the sound format {kind} is not supported")
    return Pcm(channels, rate, *_samples(b"NONE", sound, 8 * (kind - 1)))


_MP3_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}
_MP3_BITS = {1: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320), 2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}


def _mp3_seconds(d: bytes) -> float:
    """Frame by frame, whatever each one's rate."""
    at, total = 0, 0.0
    if d[:3] == b"ID3" and len(d) > 10:
        at = 10 + (d[6] << 21 | d[7] << 14 | d[8] << 7 | d[9])
    while at + 4 <= len(d):
        h = struct.unpack(">I", d[at:at + 4])[0]
        version, layer, bits, rate = h >> 19 & 3, h >> 17 & 3, h >> 12 & 15, h >> 10 & 3
        if h >> 21 != 0x7FF or version == 1 or layer != 1 or bits in (0, 15) or rate == 3:
            at += 1
            continue
        hz, kbit = _MP3_RATES[version][rate], _MP3_BITS[1 if version == 3 else 2][bits]
        samples = 1152 if version == 3 else 576
        size = samples // 8 * kbit * 1000 // hz + (h >> 9 & 1)
        if total or not any(mark in d[at:at + min(size, 60)] for mark in (b"Xing", b"Info", b"VBRI")):    # (about the file)
            total += samples / hz
        at += size
    return total


def _mp4_seconds(d: bytes) -> float:
    """The longest track's length."""
    longest, at = 0.0, d.find(b"mdhd")
    while at >= 0 and at + 36 <= len(d):
        scale, length = struct.unpack(">IQ", d[at + 24:at + 36]) if d[at + 4] == 1 else struct.unpack(">II", d[at + 16:at + 24])
        if scale:
            longest = max(longest, length / scale)
        at = d.find(b"mdhd", at + 4)
    return longest


class Sound:
    """A sound Windows can play: its bytes, what a file with them would be called, how long it lasts."""

    def __init__(self, data: bytes, extension: str, seconds: float, channels: int = 2, rate: float = 44100.0):
        self.data, self.extension, self.seconds, self.channels, self.rate = data, extension, seconds, channels, rate


def read_sound(d: bytes) -> Sound:
    """ValueError when it is no sound, or one nobody here can play."""
    try:
        if d[:4] == b"FORM" and d[8:12] in (b"AIFF", b"AIFC"):
            p = _aiff(d)
        elif d[:4] == b"caff":
            p = _caf(d)
        elif d[:4] == b".snd":
            p = _au(d)
        elif d[:4] == b"RIFF" and d[8:12] == b"WAVE":
            at, rate, channels = 12, 0, 0
            while at + 8 <= len(d):
                name, size = struct.unpack("<4sI", d[at:at + 8])
                if name == b"fmt ":
                    _kind, channels, hz, rate = struct.unpack("<HHII", d[at + 8:at + 20])
                elif name == b"data":
                    if not rate:
                        break
                    return Sound(d, "wav", min(size, len(d) - at - 8) / rate, channels, hz)
                at += 8 + size + (size & 1)
            raise ValueError("a WAV without samples")
        elif d[4:8] == b"ftyp":
            return Sound(d, "m4a", _mp4_seconds(d))
        elif d[:3] == b"ID3" or len(d) > 2 and d[0] == 0xFF and d[1] & 0xE0 == 0xE0:
            seconds = _mp3_seconds(d)
            if seconds:
                return Sound(d, "mp3", seconds)
            raise ValueError("no sound in it")
        else:
            raise ValueError("not a sound file")
    except (struct.error, IndexError, OverflowError) as e:
        raise ValueError(f"a damaged sound: {e}") from e
    return Sound(p.wav(), "wav", p.seconds, p.channels, p.rate)


# the alert sounds every Mac has, as a few tones of our own: (pitch in Hz, after how many seconds, how fast it fades)
_ALERTS: Dict[str, tuple] = {
    "Basso": ((110, 0, 6), (92, .02, 6)), "Blow": ((220, 0, 9), (331, 0, 12)), "Bottle": ((392, 0, 14), (784, 0, 20)),
    "Frog": ((180, 0, 18), (240, .08, 18)), "Funk": ((147, 0, 8), (196, .09, 8)), "Glass": ((1319, 0, 4), (2637, 0, 7)),
    "Hero": ((523, 0, 5), (659, .1, 5), (784, .2, 4)), "Morse": ((880, 0, 30), (880, .12, 30)),
    "Ping": ((1047, 0, 5), (2094, 0, 9)), "Pop": ((440, 0, 40), (660, 0, 50)), "Purr": ((330, 0, 9), (349, .05, 9)),
    "Sosumi": ((698, 0, 7), (880, .06, 6)), "Submarine": ((587, 0, 3), (590, 0, 3)), "Tink": ((2093, 0, 30), (3136, 0, 40))}


def alert(name: str) -> Optional[Sound]:
    tones = _ALERTS.get(name)
    if tones is None:
        return None
    rate, length = 22050, 0.2 + max(at + 3.5 / fade for _hz, at, fade in tones)
    out = []
    for i in range(int(rate * length)):
        t = i / rate
        v = sum(math.sin(2 * math.pi * hz * (t - at)) * math.exp(-fade * (t - at)) for hz, at, fade in tones if t >= at)
        out.append(int(9000 * v / len(tones) * min(1.0, t * 400)))
    p = Pcm(1, rate, 16, struct.pack(f"<{len(out)}h", *out))
    return Sound(p.wav(), "wav", p.seconds, 1, rate)


# ======================================================================= playing

class Silent:
    """The output where there is none: only time passes."""

    def __init__(self, sound: Sound):
        self.sound = sound

    def play(self, start: float) -> None:
        pass

    def stop(self) -> None:
        pass

    def volume(self, v: float) -> None:
        pass

    def close(self) -> None:
        pass


class Player:
    """One sound object: where it is, and when it ends."""

    def __init__(self, R: Runtime, sound: Sound, ended):
        self.R, self.sound, self.ended = R, sound, ended
        self.out = None
        self.place = 0.0                                  # where it stands while it does not play
        self.since: Optional[float] = None                # when it began, by the backend's clock
        self.level, self.loops, self.turn = 1.0, 0, 0
        self.delegate, self.name = 0, ""

    def _now(self) -> float:
        return appkit.gui(self.R).clock()

    @property
    def playing(self) -> bool:
        return self.since is not None

    @property
    def time(self) -> float:
        if self.since is None:
            return self.place
        gone = self.place + self._now() - self.since
        return gone % self.sound.seconds if self.loops and self.sound.seconds else min(gone, self.sound.seconds)

    def play(self) -> bool:
        if self.playing:
            return False
        b = appkit.gui(self.R)
        if self.out is None:
            self.out = b.sound_output(self.sound)
            self.out.volume(self.level)
        if self.place >= self.sound.seconds:
            self.place = 0.0
        self.out.play(self.place)
        self.since = self._now()
        self._wait()
        return True

    def _wait(self) -> None:
        self.turn += 1
        turn = self.turn
        appkit.gui(self.R).after(max(0.0, self.sound.seconds - self.place), lambda: self._end(turn))

    def _end(self, turn: int) -> None:
        if turn != self.turn or not self.playing:
            return
        self.place = 0.0
        if self.loops:
            self.loops -= 1 if self.loops > 0 else 0
            self.out.stop()
            self.out.play(0.0)
            self.since = self._now()
            return self._wait()
        self._halt(0.0)
        self.ended()

    def _halt(self, place: float) -> None:
        self.turn += 1
        self.since, self.place = None, place
        if self.out is not None:
            self.out.stop()

    def pause(self) -> bool:
        if not self.playing:
            return False
        self._halt(self.time)
        return True

    def stop(self) -> bool:
        was = self.playing
        self._halt(0.0)
        return was

    def seek(self, t: float) -> None:
        was = self.playing
        self._halt(max(0.0, min(t, self.sound.seconds)))
        if was:
            self.play()

    def set_level(self, v: float) -> None:
        self.level = max(0.0, min(1.0, v))
        if self.out is not None:
            self.out.volume(self.level)

    def close(self) -> None:
        self._halt(0.0)
        if self.out is not None:
            self.out.close()
            self.out = None


def _bytes_at(R: Runtime, url: int, is_path: bool) -> Optional[bytes]:
    from .foundation_extras import url_path

    try:
        with open(R.m.map_path(py_str(R, url) if is_path else url_path(R, url)), "rb") as f:
            return f.read()
    except OSError:
        return None


# ======================================================================= NSSound

def _ns(R: Runtime, obj: int) -> Player:
    return R.state[("sound", obj)]


def _begin(R: Runtime, obj: int, sound: Sound, name: str = "") -> int:
    def ended():
        p = _ns(R, obj)
        if p.delegate and R.responds(p.delegate, "sound:didFinishPlaying:"):
            R.send(p.delegate, "sound:didFinishPlaying:", obj, 1)
    p = R.state[("sound", obj)] = Player(R, sound, ended)
    p.name = name
    return obj


def _tried(R: Runtime, data: Optional[bytes], what: str) -> Optional[Sound]:
    if data is None:
        return None
    try:
        return read_sound(data)
    except ValueError as e:
        sys.stderr.write(f"mactowin: cannot play {what}: {e}\n")
        return None


@classmethod_("NSSound", "soundNamed:")
def _named(R, cls, sel):
    """One the program named, a file of the program, or one of the system's; nil when there is none."""
    name = py_str(R, R.x(2)) if R.x(2) else ""
    known = R.data_cells.setdefault("sounds", {})
    if name in known or not name:
        return R.ret(known.get(name, 0))
    sound = None
    bundle = R.send(R.host("NSBundle").addr, "mainBundle")
    stem, dot, own = name.rpartition(".")
    tries = [(stem, own)] if dot and own.lower() in ("aiff", "aif", "aifc", "wav", "mp3", "m4a", "caf", "au", "snd") else [
        (name, e) for e in ("aiff", "aif", "aifc", "caf", "wav", "mp3", "m4a", "au", "snd")]
    for base, ext in tries:
        path = R.send(bundle, "pathForResource:ofType:", new_string(R, base), new_string(R, ext))
        if path:
            sound = _tried(R, _bytes_at(R, path, True), f"{base}.{ext}")
            break
    sound = sound or alert(name)
    if sound is None:
        return R.ret(0)
    known[name] = _begin(R, R.alloc(R.by_addr[cls]), sound, name)
    R.ret(known[name])


@method("NSSound", "initWithContentsOfFile:byReference:", "initWithContentsOfURL:byReference:", "initWithData:")
def _init_sound(R, obj, sel):
    from .foundation_extras import data_bytes

    what = R.x(2)
    data = None if not what else data_bytes(R, what) if sel == "initWithData:" else _bytes_at(R, what, "File" in sel)
    sound = _tried(R, data, "a sound")
    R.ret(_begin(R, obj, sound) if sound else 0)


@classmethod_("NSSound", "canInitWithPasteboard:")
def _can_board(R, cls, sel):
    R.ret(0)


@classmethod_("NSSound", "soundUnfilteredTypes", "soundUnfilteredFileTypes")
def _sound_types(R, cls, sel):
    R.ret(new_array(R, [new_string(R, t) for t in (
        ("aiff", "aif", "aifc", "caf", "wav", "mp3", "m4a", "au", "snd") if sel.endswith("FileTypes") else
        ("public.aiff-audio", "public.mp3", "com.apple.coreaudio-format", "com.microsoft.waveform-audio", "public.mpeg-4-audio"))]))


@method("NSSound", "play", "resume")
def _play(R, obj, sel):
    R.ret(int(_ns(R, obj).play()))


@method("NSSound", "pause")
def _pause(R, obj, sel):
    R.ret(int(_ns(R, obj).pause()))


@method("NSSound", "stop")
def _stop(R, obj, sel):
    """The delegate hears that it did not reach its end."""
    p = _ns(R, obj)
    was = p.stop()
    if was and p.delegate and R.responds(p.delegate, "sound:didFinishPlaying:"):
        R.send(p.delegate, "sound:didFinishPlaying:", obj, 0)
    R.ret(int(was))


@method("NSSound", "isPlaying")
@method("AVAudioPlayer", "isPlaying")
def _is_playing(R, obj, sel):
    R.ret(int(_ns(R, obj).playing))


@method("NSSound", "name")
def _sound_name(R, obj, sel):
    name = _ns(R, obj).name
    R.ret(new_string(R, name) if name else 0)


@method("NSSound", "setName:")
def _set_sound_name(R, obj, sel):
    known, p = R.data_cells.setdefault("sounds", {}), _ns(R, obj)
    name = py_str(R, R.x(2)) if R.x(2) else ""
    if name and known.get(name, obj) != obj:
        return R.ret(0)
    known.pop(p.name, None)
    p.name = name
    if name:
        known[name] = R.send(obj, "retain")
    R.ret(1)


@method("NSSound", "volume")
@method("AVAudioPlayer", "volume")
def _volume(R, obj, sel):
    R.ret_f(_ns(R, obj).level)


@method("NSSound", "setVolume:")
@method("AVAudioPlayer", "setVolume:", "setVolume:fadeDuration:")
def _set_volume(R, obj, sel):
    _ns(R, obj).set_level(R.f(0))


@method("NSSound", "duration", "currentTime")
@method("AVAudioPlayer", "duration", "currentTime", "deviceCurrentTime")
def _times(R, obj, sel):
    p = _ns(R, obj)
    R.ret_d(p.sound.seconds if sel == "duration" else p.time if sel == "currentTime" else appkit.gui(R).clock())


@method("NSSound", "setCurrentTime:")
@method("AVAudioPlayer", "setCurrentTime:")
def _set_time(R, obj, sel):
    _ns(R, obj).seek(R.d(0))


@method("NSSound", "loops")
def _loops(R, obj, sel):
    R.ret(int(_ns(R, obj).loops != 0))


@method("NSSound", "setLoops:")
def _set_loops(R, obj, sel):
    _ns(R, obj).loops = -1 if R.x(2) & 0xFF else 0


@method("NSSound", "delegate")
@method("AVAudioPlayer", "delegate")
def _delegate(R, obj, sel):
    R.ret(_ns(R, obj).delegate)


@method("NSSound", "setDelegate:")
@method("AVAudioPlayer", "setDelegate:")
def _set_delegate(R, obj, sel):
    _ns(R, obj).delegate = R.x(2)


@method("NSSound", "playbackDeviceIdentifier")
def _device(R, obj, sel):
    R.ret(0)


@method("NSSound", "setPlaybackDeviceIdentifier:")
def _set_device(R, obj, sel):
    pass


@method("NSSound", "copy", "copyWithZone:")
def _copy_sound(R, obj, sel):
    R.ret(_begin(R, R.alloc(R.class_of(obj)), _ns(R, obj).sound))


@method("NSSound", "dealloc")
@method("AVAudioPlayer", "dealloc")
def _gone(R, obj, sel):
    p = R.state.pop(("sound", obj), None)
    if p is not None:
        p.close()
    R.send(obj, "dealloc", cls=R.host("NSObject"))


# ======================================================================= AVAudioPlayer

@method("AVAudioPlayer", "initWithContentsOfURL:error:", "initWithContentsOfURL:fileTypeHint:error:", "initWithData:error:",
        "initWithData:fileTypeHint:error:")
def _init_player(R, obj, sel):
    from .foundation_extras import data_bytes

    what, cell = R.x(2), R.x(4) if "Hint" in sel else R.x(3)
    data = None if not what else data_bytes(R, what) if "Data" in sel else _bytes_at(R, what, False)
    sound = _tried(R, data, "a sound")
    if sound is None:
        set_error(R, cell, "NSOSStatusErrorDomain", 2003334207 if data is None else 1954115647, "")       # 'wht?', 'typ?'
        return R.ret(0)

    def ended():
        d = _ns(R, obj).delegate
        if d and R.responds(d, "audioPlayerDidFinishPlaying:successfully:"):
            R.send(d, "audioPlayerDidFinishPlaying:successfully:", obj, 1)
    R.state[("sound", obj)] = Player(R, sound, ended)
    R.ret(obj)


@method("AVAudioPlayer", "play", "prepareToPlay")
def _player_play(R, obj, sel):
    if sel == "play":
        _ns(R, obj).play()
    R.ret(1)


@method("AVAudioPlayer", "playAtTime:")
def _player_later(R, obj, sel):
    p = _ns(R, obj)
    appkit.gui(R).after(max(0.0, R.d(0) - appkit.gui(R).clock()), p.play)
    R.ret(1)


@method("AVAudioPlayer", "pause", "stop")
def _player_pause(R, obj, sel):
    _ns(R, obj).pause()                                   # (stopping keeps its place too)


@method("AVAudioPlayer", "numberOfLoops")
def _player_loops(R, obj, sel):
    R.ret(_ns(R, obj).loops & 0xFFFFFFFFFFFFFFFF)


@method("AVAudioPlayer", "setNumberOfLoops:")
def _player_set_loops(R, obj, sel):
    n = R.x(2)
    _ns(R, obj).loops = n - (1 << 64) if n >> 63 else n


@method("AVAudioPlayer", "numberOfChannels")
def _player_channels(R, obj, sel):
    R.ret(_ns(R, obj).sound.channels)


@method("AVAudioPlayer", "rate", "pan")
def _player_rate(R, obj, sel):
    R.ret_f(1.0 if sel == "rate" else 0.0)


@method("AVAudioPlayer", "enableRate", "isMeteringEnabled")
def _player_off(R, obj, sel):
    R.ret(0)


@method("AVAudioPlayer", "setRate:", "setPan:", "setEnableRate:", "setMeteringEnabled:", "updateMeters")
def _player_nothing(R, obj, sel):
    pass


@method("AVAudioPlayer", "averagePowerForChannel:", "peakPowerForChannel:")
def _player_power(R, obj, sel):
    R.ret_f(-160.0)


# ======================================================================= the alert

@libc("NSBeep")
def _beep(L):
    appkit.gui(L.m.objc).beep()
    L.ret(0)

"""Sounds through Windows' media control interface, which plays WAV, MP3 and AAC."""

from __future__ import annotations

import ctypes
import itertools
import os
import sys
import tempfile
from ctypes import wintypes as W

winmm = ctypes.WinDLL("winmm")                                        # type: ignore[attr-defined]
winmm.mciSendStringW.argtypes = (W.LPCWSTR, W.LPWSTR, W.UINT, W.HWND)
winmm.mciGetErrorStringW.argtypes = (W.DWORD, W.LPWSTR, W.UINT)
_numbers = itertools.count(1)


def _mci(command: str) -> int:
    return winmm.mciSendStringW(command, None, 0, None)


class Output:
    def __init__(self, sound):
        self.name = f"maclayer{next(_numbers)}"
        fd, self.path = tempfile.mkstemp("." + sound.extension, "maclayer-")
        with os.fdopen(fd, "wb") as f:
            f.write(sound.data)
        # (the "mpegvideo" device plays WAV too, and unlike "waveaudio" it has a volume)
        error = _mci(f'open "{self.path}" type mpegvideo alias {self.name}')
        if error:
            error = _mci(f'open "{self.path}" alias {self.name}')
        self.open = not error
        if error:
            text = ctypes.create_unicode_buffer(256)
            winmm.mciGetErrorStringW(error, text, 256)
            sys.stderr.write(f"maclayer: Windows cannot play this sound: {text.value}\n")
        else:
            _mci(f"set {self.name} time format milliseconds")

    def play(self, start: float) -> None:
        if self.open:
            _mci(f"play {self.name} from {int(start * 1000)}")

    def stop(self) -> None:
        if self.open:
            _mci(f"stop {self.name}")

    def volume(self, v: float) -> None:
        if self.open:
            _mci(f"setaudio {self.name} volume to {int(v * 1000)}")

    def close(self) -> None:
        if self.open:
            _mci(f"close {self.name}")
            self.open = False
        try:
            os.unlink(self.path)
        except OSError:
            pass

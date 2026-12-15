"""Run compiled arm64 macOS command-line programs on Windows (or Linux) without their source.

Proof of concept: the program's ARM code is executed by the Unicorn CPU emulator
(https://www.unicorn-engine.org, GPLv2, installed separately), and calls into Apple's
libSystem are answered by Python implementations in libsystem.py.
"""

from .runtime import Machine

__all__ = ["Machine"]

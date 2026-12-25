"""Diagnostics: create a Metal device through the packaged shim directly, without the emulator.

    python tools/macrun-metal/probe.py [repeat]

Prints what the shim saw (set MACLAYER_METAL_DEBUG=1 for the device list); used by CI to tell a
Vulkan driver problem from an emulator one."""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from maclayer.macrun.metal import Backend, library_path, vulkan_loader_present  # noqa: E402


def main() -> int:
    os.environ.setdefault("MACLAYER_METAL", "1")
    repeat = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    print(f"Vulkan loader present: {vulkan_loader_present()}", flush=True)
    path = library_path()
    print(f"shim: {path}", flush=True)
    if path is None:
        return 2
    b = Backend(path)
    for i in range(repeat):
        name = ctypes.create_string_buffer(256)
        handle = b.lib.m2v_create_device(name, 256)
        print(f"try {i}: handle {handle} device {name.value.decode()!r} error {b.error()!r}", flush=True)
        if not handle:
            return 1
    return 0


if __name__ == "__main__":
    if os.environ.get("MACLAYER_PROBE_THREAD_STACK_MB"):
        # the same work on a thread with a large stack: tells a stack-depth crash from another
        import threading

        threading.stack_size(int(os.environ["MACLAYER_PROBE_THREAD_STACK_MB"]) * 1024 * 1024)
        result = []
        worker = threading.Thread(target=lambda: result.append(main()))
        worker.start()
        worker.join()
        sys.exit(result[0] if result else 3)
    sys.exit(main())

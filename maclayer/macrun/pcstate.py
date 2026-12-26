"""How busy the computer is: processors, memory, swap, when it was started. For system monitors (mach's host_* calls, sysctl)."""

from __future__ import annotations

import ctypes
import os
import struct
import time
from typing import List, NamedTuple, Tuple

from .libsystem import libc

KERN_SUCCESS, KERN_INVALID_ARGUMENT, KERN_FAILURE = 0, 4, 5
WINDOWS = os.name == "nt"


class Memory(NamedTuple):
    """In bytes."""
    total: int
    free: int         # nobody uses it
    cached: int       # files that were read; given back when needed
    kernel: int
    swap: int
    swap_used: int


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (n, ctypes.c_uint64) for n in ("total", "available", "page_total", "page_available", "virtual", "virtual_available", "extended")]


class _PERFORMANCE_INFORMATION(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32)] + [
        (n, ctypes.c_size_t) for n in ("commit", "commit_limit", "commit_peak", "physical", "available", "cache", "kernel", "kernel_paged",
                                       "kernel_nonpaged", "page")] + [(n, ctypes.c_uint32) for n in ("handles", "processes", "threads")]


def memory() -> Memory:
    try:
        return _windows_memory() if WINDOWS else _linux_memory()
    except (OSError, ValueError, KeyError, AttributeError):
        return Memory(8 << 30, 4 << 30, 1 << 30, 1 << 30, 0, 0)


def _windows_memory() -> Memory:
    st = _MEMORYSTATUSEX(size=ctypes.sizeof(_MEMORYSTATUSEX))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        raise OSError("GlobalMemoryStatusEx")
    pi = _PERFORMANCE_INFORMATION(size=ctypes.sizeof(_PERFORMANCE_INFORMATION))
    ask = ctypes.windll.kernel32.K32GetPerformanceInfo
    ask.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    cached = kernel = 0
    if ask(ctypes.byref(pi), pi.size):
        cached, kernel = min(pi.cache * pi.page, st.available), pi.kernel_nonpaged * pi.page
    swap = max(st.page_total - st.total, 0)
    beyond = max((st.page_total - st.page_available) - (st.total - st.available), 0)     # promised, and not in memory
    return Memory(st.total, st.available - cached, cached, kernel, swap, min(beyond, swap))


def _linux_memory() -> Memory:
    with open("/proc/meminfo") as f:
        kb = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in f}
    return Memory(kb["MemTotal"], kb["MemFree"], kb.get("Cached", 0) + kb.get("Buffers", 0), kb.get("Slab", 0) + kb.get("KernelStack", 0),
                  kb.get("SwapTotal", 0), kb.get("SwapTotal", 0) - kb.get("SwapFree", 0))


def processors() -> List[Tuple[int, int, int, int]]:
    """For each processor, the hundredths of a second it spent on: programs, the system, nothing, low priority."""
    try:
        found = _windows_processors() if WINDOWS else _linux_processors()
    except (OSError, ValueError, AttributeError):
        found = []
    return found or [(0, 0, int(time.monotonic() * 100), 0)] * (os.cpu_count() or 1)


def _windows_processors() -> List[Tuple[int, int, int, int]]:
    n = os.cpu_count() or 1
    room = ctypes.create_string_buffer(48 * n)                          # SYSTEM_PROCESSOR_PERFORMANCE_INFORMATION
    got = ctypes.c_uint32()
    ask = ctypes.windll.ntdll.NtQuerySystemInformation
    ask.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
    if ask(8, room, len(room), ctypes.byref(got)):
        return []
    out = []
    for i in range(got.value // 48):
        idle, kernel, user = struct.unpack_from("<3q", room, 48 * i)    # (in 100 ns; the kernel's time includes the idle time)
        out.append((user // 100000, max(kernel - idle, 0) // 100000, idle // 100000, 0))
    return out


def _linux_processors() -> List[Tuple[int, int, int, int]]:
    out = []
    with open("/proc/stat") as f:
        for line in f:
            if line.startswith("cpu") and line[3].isdigit():
                user, nice, system, idle, *more = map(int, line.split()[1:])
                out.append((user, system + sum(more[1:3]), idle + (more[0] if more else 0), nice))
    return out


def booted() -> float:
    """When the computer was started, in seconds since 1970."""
    if WINDOWS:
        ask = ctypes.windll.kernel32.GetTickCount64
        ask.restype = ctypes.c_uint64
        return time.time() - ask() / 1000
    try:
        with open("/proc/uptime") as f:
            return time.time() - float(f.read().split()[0])
    except (OSError, ValueError):
        return time.time() - time.monotonic()


def load() -> Tuple[float, float, float]:
    try:
        return os.getloadavg()
    except (OSError, AttributeError):                                   # (Windows has no such thing)
        return 0.5, 0.5, 0.5


def _u32(n: float) -> int:
    return int(n) & 0xFFFFFFFF


def _answer(L, data: bytes, out: int, count: int) -> None:
    """The figures, as many (of 4 bytes each) as there is room for."""
    n = min(struct.unpack("<I", L.m.read(count, 4))[0], len(data) // 4)
    L.m.write(out, data[:4 * n])
    L.m.write(count, struct.pack("<I", n))
    L.ret(KERN_SUCCESS)


def _kind(L) -> Tuple[int, int]:
    return (7, 4) if L.m.ARCH == "x86_64" else (0x0100000C, 2)


def _pages(L) -> Tuple[int, int, int, int, Memory]:
    """free, active, inactive, wired; in pages. What a Mac calls "inactive" is mostly files."""
    m, page = memory(), L.m.PAGE
    active = max(m.total - m.free - m.cached - m.kernel, 0)
    return m.free // page, active // page, m.cached // page, m.kernel // page, m


@libc("host_info")
def _host_info(L):
    if L.arg(1) != 1:                                                   # HOST_BASIC_INFO
        return L.ret(KERN_INVALID_ARGUMENT)
    n, total = os.cpu_count() or 1, memory().total
    _answer(L, struct.pack("<iiIiiiiiiiQ", n, n, min(total, 0x7FFFFFFF), *_kind(L), 0, n, n, n, n, total), L.arg(2), L.arg(3))


@libc("host_statistics", "host_statistics64")
def _host_statistics(L):
    what = L.arg(1)
    if what == 1:                                                       # HOST_LOAD_INFO
        of = load()
        n = os.cpu_count() or 1
        data = struct.pack("<6I", *(_u32(v * 1000) for v in of), *(_u32(max(n - v, 0) * 1000) for v in of))
    elif what == 3:                                                     # HOST_CPU_LOAD_INFO
        data = struct.pack("<4I", *(_u32(sum(c)) for c in zip(*processors())))
    elif what == 2:                                                     # HOST_VM_INFO
        free, active, inactive, wired, _m = _pages(L)
        data = struct.pack("<15I", *map(_u32, (free, active, inactive, wired)), *([0] * 11))
    elif what == 4:                                                     # HOST_VM_INFO64
        free, active, inactive, wired, _m = _pages(L)
        data = struct.pack("<4I9Q2I4Q4IQ", *map(_u32, (free, active, inactive, wired)), *([0] * 9), 0, 0, *([0] * 4),
                           0, 0, _u32(inactive), _u32(active), 0)
    else:
        return L.ret(KERN_INVALID_ARGUMENT)
    _answer(L, data, L.arg(2), L.arg(3))


@libc("host_processor_info")
def _host_processor_info(L):
    what, count, info, info_count = L.arg(1), L.arg(2), L.arg(3), L.arg(4)
    if what == 2:                                                       # PROCESSOR_CPU_LOAD_INFO
        rows = [struct.pack("<4I", *map(_u32, c)) for c in processors()]
    elif what == 1:                                                     # PROCESSOR_BASIC_INFO
        rows = [struct.pack("<5i", *_kind(L), 1, i, i == 0) for i in range(os.cpu_count() or 1)]
    else:
        return L.ret(KERN_INVALID_ARGUMENT)
    data = b"".join(rows)
    at = L.m.map_anon(len(data))                                        # (the program gives it back with vm_deallocate)
    L.m.write(at, data)
    L.m.write(count, struct.pack("<I", len(rows)))
    L.m.put_u64(info, at)
    L.m.write(info_count, struct.pack("<I", len(data) // 4))
    L.ret(KERN_SUCCESS)


def sysctl(name: str, page: int):
    """kern.boottime and vm.swapusage as bytes, or None."""
    if name == "kern.boottime":
        t = booted()
        return struct.pack("<qq", int(t), int(t % 1 * 1e6))
    if name == "vm.swapusage":
        m = memory()
        return struct.pack("<QQQIi", m.swap, m.swap - m.swap_used, m.swap_used, page, 0)
    if name == "vm.loadavg":
        return struct.pack("<3I4xq", *(_u32(v * 2048) for v in load()), 2048)
    return None

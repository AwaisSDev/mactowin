"""Windows' clock, as Python before 3.13 reads it, goes on in steps of 16 milliseconds: too coarse for programs that sleep, wait and
measure. This is the same time in small steps."""

import os
import sys
import time


def install() -> None:
    if os.name != "nt" or sys.version_info >= (3, 13):
        return
    coarse, fine = time.time, time.perf_counter
    ahead = [coarse() - fine()]

    def now() -> float:
        t = fine() + ahead[0]
        off = coarse() - t
        if off > 0.001 or off < -0.05:                      # (behind the clock: never; it was set, or the PC slept)
            ahead[0] += off
            t += off
        return t
    time.time = now
    time.time_ns = lambda: int(now() * 1e9)
    time.monotonic, time.monotonic_ns = time.perf_counter, time.perf_counter_ns      # (both count from when the PC was started)

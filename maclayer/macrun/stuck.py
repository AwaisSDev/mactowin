"""MACLAYER_STUCK=<seconds>: every so often, say on stderr what the program is doing (for one that hangs, or runs in circles)."""

from __future__ import annotations

import collections
import os
import sys
import threading
import time


def watch(machine, seconds: float) -> None:
    program = threading.get_ident()

    def report() -> None:
        calls: collections.Counter = collections.Counter()
        places: collections.Counter = collections.Counter()
        threads: collections.Counter = collections.Counter()
        for _ in range(200):
            time.sleep(0.005)
            frame, names = sys._current_frames().get(program), []
            while frame is not None and len(names) < 12:
                names.append(f"{os.path.basename(frame.f_code.co_filename)}:{frame.f_lineno} {frame.f_code.co_name}")
                frame = frame.f_back
            places[" < ".join(names)] += 1
            if machine.current_stub is not None:
                calls[machine.describe(machine.current_stub)] += 1
            now = machine.sched.current
            threads[now.tid if now is not None else 0] += 1
        out = [f"[stuck] calls: {calls.most_common(5)}", f"[stuck] threads: {threads.most_common(4)}"]
        out += [f"[stuck]   {t.tid}: {'done' if t.done else 'waits' if t.blocked else 'runs'} {t.wait if t.blocked else ''}"
                for t in list(machine.sched.threads)[:20]]
        out += [f"[stuck] {n} x {place}" for place, n in places.most_common(3)]
        print("\n".join(out) + f"\n[stuck] a fork is under way: {machine.libc.forked is not None}", file=sys.stderr, flush=True)

    def run() -> None:
        while True:
            time.sleep(seconds)
            try:
                report()
            except Exception as e:  # noqa: BLE001 - (looked at while it changes)
                print(f"[stuck] {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    threading.Thread(target=run, daemon=True, name="stuck").start()

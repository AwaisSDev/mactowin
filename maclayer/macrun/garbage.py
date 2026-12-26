"""Objects nobody has any more.

The methods written in Python do not count references, so what they make has no count to go by. Every now and then this looks which of
these objects are still wanted, and gives the others' memory back.

It is about plain values only (VALUES: strings, arrays, colors...), which nothing happens to when they go. One stays if something that
looks like its address, or that of a place inside it, is
- in a register or on the stack of a thread, in the program's data or in any block of its memory (tools/macrun-memory/collect.c), or
- anywhere in Python: in any container there is, but for what Runtime.state says about these objects themselves, which counts only
  for those that stay. An array keeps its elements while something keeps the array.

Swift's objects do count. Those that Python was ever given have one reference more (Runtime.held), which is given back in the same way.

It happens where no method written in Python is under way, so that none has an object in hand which is written down nowhere yet.

MACLAYER_GC=0 turns it off; =test collects all the time, and fills the memory with nonsense instead of reusing it; =often collects ten
times as often as usual; =log tells of it, and what was where when somebody uses it still; =check looks through all memory for what
is about to go, in the simplest way there is, and tells where it was found, and who wrote beyond the end of a block (slow); =writes
watches what is written from Python for that (very slow).
(Several, with commas between.)"""

from __future__ import annotations

import gc
import os
import struct
import sys
import time
import weakref
from types import BuiltinFunctionType, FunctionType, ModuleType
from typing import Dict, List

from . import containers
from .libsystem import MAGIC
from .loader import Import, Segment

VALUES = frozenset((
    "NSString NSMutableString NSNumber NSArray NSMutableArray NSDictionary NSMutableDictionary NSSet NSMutableSet NSURL NSColor NSDate "
    "NSLocale NSScanner NSData NSMutableData NSAttributedString NSMutableAttributedString NSNotification NSValue NSIndexSet "
    "NSMutableIndexSet NSIndexPath NSError NSTimeZone NSDateComponents NSURLComponents NSURLQueryItem NSUUID NSDecimalNumber "
    "NSParagraphStyle NSMutableParagraphStyle NSFont NSFontDescriptor NSShadow NSGradient NSBezierPath NSAffineTransform "
    "NSLayoutXAxisAnchor NSLayoutYAxisAnchor NSLayoutDimension NSURLRequest NSMutableURLRequest NSHTTPURLResponse NSURLResponse "
    "NSOrderedSet NSMutableOrderedSet NSCountedSet NSPersonNameComponents NSDateInterval NSRegularExpression NSTextCheckingResult").split())
AT_LEAST = 60_000                                          # so many new ones before it is worth looking
NONE, TEST, LOG, OFTEN, CHECK, WRITES = 1, 2, 4, 8, 16, 32
_PLAIN = frozenset((str, int, float, bool, bytes, type(None)))
_STILL = frozenset((Import, Segment, FunctionType, BuiltinFunctionType, ModuleType, type, weakref.ref))      # no object's address is in these
_INNER = frozenset((list, tuple, dict, set, frozenset, containers.Items, containers.Table))


def _fresh(value):
    """A collection that the program changed in its own memory: as it is there."""
    if type(value) in (containers.Items, containers.Table) and value.laid:
        value.refresh()
    return value


class Collector:
    def __init__(self, R):
        self.R, self.due, self.next = R, False, AT_LEAST
        self.values: List[int] = []                        # the addresses of those made since the last time;
        self.known: List[int] = []                         # of those that were needed then;
        self.old: List[int] = []                           # and before, too: these are only looked at when they have become many
        self.old_held: set = set()                         # the same for Swift's
        self.held_before: set = set()
        self.enough = 2 * AT_LEAST
        self.input = 0.0                                   # when somebody last used the mouse or the keyboard
        self.how = sum({"0": NONE, "test": TEST, "log": LOG, "often": OFTEN, "check": CHECK, "writes": WRITES}.get(word, 0) for word in os.environ.get("MACLAYER_GC", "").split(","))
        self.room = (0, 0)                                 # memory for the notes, and how much
        self.own_types = set(_INNER)
        self.graves: Dict[str, str] = {}                   # (with =log: what was where, by address as text: a number would keep it)
        self.rounds = 0
        if self.how & WRITES:
            self._watch_writes()
        if self.how & TEST:
            self.next = 200
        elif self.how & OFTEN:
            self.next = AT_LEAST // 10

    def born(self, obj: int) -> None:
        """A new object of one of these classes."""
        self.values.append(obj)
        if len(self.values) >= self.next:
            self.due = True

    # ------------------------------------------------------------------ when
    def here(self) -> None:
        """Between two things the program does, if it is time."""
        m = self.R.m
        self.due = False
        if self.how & NONE or "_maclayer_gc" not in m.exported or m.call_depth or m.sched.parked or m.libc.forked is not None or m.resume_pc is not None or m.redirect_pc is not None:
            self.next = len(self.values) + 500             # (soon again)
            return
        saved = m.uc.context_save()
        begun = time.perf_counter()
        if begun - self.input < 2 and len(self.values) < 3 * AT_LEAST and not self.how & TEST:
            self.next = len(self.values) + 2000            # (not while somebody types)
            return
        whole = len(self.old) + len(self.old_held) > self.enough or bool(self.how & TEST)
        if whole:
            self.known += self.old
            self.old, self.old_held = [], set()
        before = len(self.values) + len(self.known)
        try:
            gone = self.collect()
        finally:
            m.uc.context_restore(saved)
        if whole:
            self.enough = max(2 * AT_LEAST, 3 * (len(self.known) + len(self.old) + len(self.R.held)) // 2)
        self.next = max(200, len(self.known) // 4) if self.how & TEST else AT_LEAST // 10 if self.how & OFTEN else AT_LEAST
        if self.how & LOG:
            print(f"[garbage] {gone} of {before} objects and {self.let_go} references to Swift's, {(time.perf_counter() - begun) * 1000:.0f} ms", file=sys.stderr)

    # ------------------------------------------------------------------ what is needed
    def _registers(self) -> List[int]:
        """Of all threads; and in self.stacks what is in use of their stacks."""
        m = self.R.m
        words, self.stacks = [], []
        for t in m.sched.threads:
            if t.done:
                continue
            now = t is m.sched.current
            if not now and t.ctx is None:
                continue
            read = m.uc.reg_read if now else t.ctx.reg_read
            for r in m.ALL_WORDS:
                words.append(read(r) & 0xFFFFFFFFFFFFFFFF)
            for r in m.ALL_FLOATS:
                v = read(r)
                words += (v & 0xFFFFFFFFFFFFFFFF, v >> 64 & 0xFFFFFFFFFFFFFFFF)
            self.stacks.append(((read(m.STACK_POINTER) & ~7) - 128, t))
        return words

    def _ranges(self, skip) -> List[tuple]:
        """The program's memory besides the heap: its variables, stacks as far as they are used, what it mapped."""
        m = self.R.m
        out = []
        images = []
        for img in m.images:
            slide = m.slides[id(img)]
            images.append((img.base + slide, img.vm_end + slide))
            out += [(s.vmaddr + slide, s.vmaddr + slide + s.vmsize) for s in img.segments
                    if s.prot & 2 and s.name not in ("__TEXT", "__LINKEDIT", "__DATA_CONST")]
        images.sort()
        cut = [(lo, hi) for lo, hi in images] + [skip] + [m.STUBS]
        for sp, t in self.stacks:
            low = t.stack_top - t.stack_size
            cut.append((low, sp))
        cut += [(t.stack_top - t.stack_size, t.stack_top) for t in m.sched.threads if t.done and t.stack_size]
        regions = sorted({(r[0], r[1]) for r in m.memory.pages.values()})
        cut.sort()
        for lo, hi in regions:
            if m.HEAP[0] <= lo < m.HEAP[1]:
                continue
            at = lo
            for a, b in cut:
                if b <= at or a >= hi:
                    continue
                if a > at:
                    out.append((at, a))
                at = max(at, b)
            if at < hi:
                out.append((at, hi))
        return out

    def _used(self, ranges) -> List[tuple]:
        """The parts of them with something in it: much is zeros throughout."""
        read, out = self.R.m.read, []
        for lo, hi in ranges:
            lo, hi, begun = lo + 7 & ~7, hi & ~7, None
            at = lo
            while at < hi:
                to = min((at | 0x3FFF) + 1, hi)
                if read(at, to - at).count(0) == to - at:
                    if begun is not None:
                        out.append((begun, at))
                        begun = None
                elif begun is None:
                    begun = at
                at = to
            if begun is not None:
                out.append((begun, hi))
        return out

    def _inside(self, value, ids: set) -> None:
        """Notes the containers a value consists of."""
        ids.add(id(value))
        for part in gc.get_referents(value):
            if type(part) in self.own_types and id(part) not in ids:
                self._inside(part, ids)

    def _python(self, candidates: set, held: set, before: set, own: tuple, lo: int, hi: int) -> List[int]:
        """The addresses that Python has; and in self.about what Runtime.state says of these objects, by object."""
        state = self.R.state
        self.about: Dict[int, list] = {}
        self.pairs: List[tuple] = []                       # the state's keys that name such an object among others
        words: List[int] = []
        ids = {id(state), id(held), id(self.R.held), id(self.values), id(self.known), id(self.old), id(self.old_held), id(self.held_before), id(before), id(own), id(candidates), id(self.about), id(self.pairs), id(words)}
        mine = set(ids)                                    # (never looked into, whoever names them)
        about, inside = self.about, self._inside

        def note(obj: int, value) -> None:
            if obj in about:
                about[obj].append(value)
            else:
                about[obj] = [value]
                ids.add(id(about[obj]))
        plain, items, note_id = _PLAIN, containers.Items, ids.add
        for key, value in dict.items(state):
            kind = type(value)
            if type(key) is int:
                if kind is str:
                    if key in held:
                        words.append(key)
                    continue
                if key in candidates:
                    if kind not in plain:
                        note(key, value)
                        if kind is items or kind is tuple and len(value) == 2 and type(value[0]) in plain and type(value[1]) in plain:
                            note_id(id(value))             # (an array, a number, an address: nothing inside)
                        else:
                            inside(value, ids)
                    continue
                if key in held:                            # (what is known of a Swift object is no secret: it stays)
                    words.append(key)
                if type(value) is int:
                    words.append(value)
                elif type(value) in _INNER and not gc.is_tracked(value):
                    words += self._names([value])
            elif type(key) is tuple:
                of = [k for k in key if type(k) is int and k in candidates]
                if of:
                    self.pairs.append(key)
                    ids.add(id(key))
                    if type(value) is int:
                        value = (value,)
                    if type(value) not in _PLAIN:
                        for k in of:
                            note(k, value)
                        inside(value, ids)
                    continue
                words += [k for k in key if type(k) is int]
                if type(value) is int:
                    words.append(value)
                elif type(value) in _INNER and not gc.is_tracked(value):
                    words += self._names([value])
            elif type(value) is int:
                words.append(value)
        for o in (ids, mine):
            ids.add(id(o))
            mine.add(id(o))
        for img in self.R.m.images:                        # (what the program's files say, tables of a hundred thousand entries)
            for table in (img, img.imports, img.rebases, img.symbols, img.segments, img.__dict__):
                ids.add(id(table))
                mine.add(id(table))
        every = [o for o in gc.get_objects() if type(o) not in _STILL and id(o) not in ids]
        every += [f.__defaults__ for f in gc.get_objects() if type(f) is FunctionType and f.__defaults__]
        seen = set()
        while every:
            refs = gc.get_referents(*every)
            words += [r for r in refs if type(r) is int and lo <= r < hi]
            # what the garbage collector of Python leaves out, or what was left out above and yet has another owner
            every = [r for r in refs if type(r) in _INNER and (not gc.is_tracked(r) or id(r) in ids) and id(r) not in seen
                     and id(r) not in mine]
            seen.update(map(id, every))
        return words

    def _names(self, values) -> List[int]:
        """The addresses in these values, however deep."""
        out, seen = [], set()
        while values:
            refs = gc.get_referents(*values)
            out += [r for r in refs if type(r) is int]
            values = [r for r in refs if type(r) in self.own_types and id(r) not in seen]
            seen.update(map(id, values))
        return out

    # ------------------------------------------------------------------
    def collect(self) -> int:
        R, m = self.R, self.R.m
        call, at = m.call, m.exported
        words = self._registers()
        if self.how & CHECK:
            self._walk()
        lo, hi = m.libc.heap_start, m.libc.heap_next
        lo &= ~0xF
        count = (hi - lo >> 4) + 1
        # (what Swift does when the last reference goes is for the main thread)
        old = self.old_held
        held = [o for o in R.held if lo < o < hi and o not in old] if R.swift_retain and m.sched.current is m.sched.main else []
        before = set(self.known)
        every = self.known + self.values + held
        n = len(every)
        part = (count + 63 >> 6) * 8
        need = 4 * part + 8 * n + 8 * (3 * n + 16) + 32768
        if self.room[1] < need:
            if self.room[1]:
                m.unmap(*self.room)
            size = need + need // 2
            self.room = (m.map_anon(size), size)
        notes = self.room[0]
        m.write(notes, bytes(4 * part))
        objects, out = notes + 4 * part, notes + 4 * part + 8 * n
        m.write(objects, struct.pack(f"<{n}Q", *every))
        del every                                          # (nothing here may name them all when Python's containers are looked at)
        kinds = [(R.host("NSString").addr, 1)] + [(R.host(name).addr, 2 if name in containers.ARRAYS else 3) for name in sorted(containers.SHARED)]
        here = at["_maclayer_gc"]
        m.write(here, struct.pack("<11Q", lo, count, notes, notes + part, notes + 2 * part, notes + 3 * part, out, 0, 0,
                                  m.u64(at["_maclayer_arenas"]) if "_maclayer_arenas" in at else 0, at.get("_maclayer_give", 0)))
        table = [(0, 0)] * 256
        for isa, kind in kinds:
            i = (isa >> 4 ^ isa >> 12) & 255
            while table[i][0]:
                i = i + 1 & 255
            table[i] = (isa, kind)
        m.write(here + 88, b"".join(struct.pack("<2Q", *k) for k in table))
        n = call(at["_maclayer_gc_begin"], objects, n)
        kept = struct.unpack(f"<{n}Q", m.read(objects, 8 * n))
        held = set(held).intersection(kept)
        values = n - len(held)
        candidates = set(kept[:values])
        call(at["_maclayer_gc_roots"])
        call(at["_maclayer_gc_blocks"], objects + 8 * values, len(held))
        ranges = self._used(self._ranges((notes, notes + self.room[1])))
        for i in range(0, len(ranges), 2048):
            some = ranges[i:i + 2048]
            m.write(notes + self.room[1] - 32768, struct.pack(f"<{2 * len(some)}Q", *(x for pair in some for x in pair)))
            call(at["_maclayer_gc_ranges"], notes + self.room[1] - 32768, len(some))
        words += self._python(candidates, held, before, kept, lo, hi)
        done = 0
        while True:
            self._see(words, lo, hi)
            call(at["_maclayer_gc_follow"])
            found = m.u64(here + 56)
            if found == done:
                break
            new = struct.unpack(f"<{found - done}Q", m.read(out + 8 * done, 8 * (found - done)))
            done = found
            about = self.about
            words = self._names([v for obj in new if obj in about for v in map(_fresh, about.pop(obj))])
        gone = call(at["_maclayer_gc_end"], objects, n)
        dead = struct.unpack(f"<{gone}Q", m.read(objects, 8 * gone))
        stay = struct.unpack(f"<{n - gone}Q", m.read(objects + 8 * gone, 8 * (n - gone)))
        self.old += [o for o in stay if o in before]
        self.known = [o for o in stay if o not in before and o not in held]
        self.values = []
        self.old_held &= R.held                            # (others may have let go of some)
        self.old_held |= {o for o in stay if o in held and o in self.held_before}
        self.held_before = {o for o in stay if o in held}
        let_go = [o for o in dead if o in held]
        dead = [o for o in dead if o not in held]
        gone = len(dead)
        self.rounds += 1
        if self.how & CHECK:
            self._check(set(dead), (notes, notes + self.room[1]))
        if self.how & LOG:
            for obj in dead + let_go:
                c = R.by_addr.get(m.u64(obj) & 0x7FFFFFFFFFF8)
                self.graves[hex(obj)] = f"{c.name if c else '?'} {repr(R.state.get(obj))[:120]}, let go in round {self.rounds}, thread {m.sched.current.tid}"
        m.write(objects, struct.pack(f"<{gone}Q", *dead))
        lost = set(dead)
        forget = dict.pop
        for obj in dead:
            forget(R.state, obj, None)
        for key in self.pairs:
            for k in key:
                if type(k) is int and k in lost:
                    forget(R.state, key, None)
                    break
        self.about, self.pairs = {}, []
        call(at["_maclayer_gc_free"], objects, gone, self.how & TEST)
        if let_go:
            R.held.difference_update(let_go)
            m.write(objects, struct.pack(f"<{len(let_go)}Q", *let_go))
            call(at["_maclayer_gc_release"], objects, len(let_go), at["_swift_release"], R.block_class, m.stub_for("__Block_release"))
        self.let_go = len(let_go)
        return gone

    def _check(self, dead: set, skip: tuple) -> None:
        """Is the address of one that goes still written somewhere? (In others that go, or in freed blocks, it may be.)"""
        from array import array
        from bisect import bisect_right

        R, m = self.R, self.R.m
        starts, end = self._walk(), m.libc.heap_next
        if not starts:
            return
        # (what belongs to one goes, too: a string's characters, a collection's elements, eight bytes behind their block's beginning)
        told, theirs = 0, dead | {at for o in dead for own in (m.u64(o + 16),) for at in (own, own - 8)}
        fixed = [(s.vmaddr + m.slides[id(img)], s.vmaddr + m.slides[id(img)] + s.vmsize) for img in m.images for s in img.segments
                 if not s.prot & 2 or s.name in ("__TEXT", "__LINKEDIT", "__DATA_CONST")]
        for lo, hi in sorted({(r[0], r[1]) for r in m.memory.pages.values()}):
            while lo < hi:
                to = min(lo + (1 << 22), hi)
                if not skip[0] <= lo < skip[1]:
                    words = array("Q", m.read(lo, to - lo))
                    for i, word in enumerate(words):
                        if word not in dead:
                            continue
                        place, what = lo + 8 * i, ""
                        if m.libc.heap_start <= place < end:
                            block = starts[bisect_right(starts, place) - 1]
                            c = R.by_addr.get(m.u64(block) & 0x7FFFFFFFFFF8)
                            if block in theirs or not self._is_block(block):
                                continue
                            what = f"{c.name if c else 'a block'} {block:#x} of {m.u32(block - 16)} bytes, at {place - block}"
                        elif any(a <= place < b for a, b in fixed):
                            continue
                        told += 1
                        if told <= 40:
                            print(f"[garbage] {word:#x} {R.class_of(word).name} is still at {place:#x}: {what or m.describe(place)}", file=sys.stderr)
                lo = to
        print(f"[garbage] checked: {told} places", file=sys.stderr)

    def _watch_writes(self) -> None:
        """Python writes to the program's memory: always within one block?"""
        import traceback

        m, told = self.R.m, set()
        write, put, u64, u32 = m.write, m.put_u64, m.u64, m.u32

        def look(at: int, size: int) -> None:
            if not m.HEAP[0] <= at < m.HEAP[1]:
                return
            p = at & ~15
            for _ in range(1 << 16):
                if p <= m.HEAP[0]:
                    return
                if u64(p - 8) == MAGIC ^ p:
                    break
                p -= 16
            room = u32(p - 16)
            if at < p + room < at + size:
                stack = [f"{f.name}:{f.lineno}" for f in traceback.extract_stack()[:-2] if "unicorn" not in f.filename][-6:]
                if str(stack) not in told:
                    told.add(str(stack))
                    print(f"[garbage] {size} bytes written at {at:#x}, {at - p} into a block of {room}: {stack} {m.backtrace(5)}", file=sys.stderr)

        def watched_write(at: int, data) -> None:
            look(at, len(data))
            write(at, data)

        def watched_put(at: int, v: int) -> None:
            look(at, 8)
            put(at, v)
        m.write, m.put_u64 = watched_write, watched_put

    def watch_heap(self, symbols: Dict[str, int], slide: int) -> None:
        """Notes who asked for each block (Apple's processors only), and goes through the heap every now and then: is it whole?"""
        m = self.R.m
        if not self.how & CHECK or m.ARCH != "arm64":
            return
        import time
        import traceback
        from collections import deque

        from unicorn import UC_HOOK_CODE
        from unicorn import arm64_const as A

        reg, mem, libc = m.uc.reg_read, m.uc.mem_read, m.libc
        self.asked: Dict[int, tuple] = {}

        def callers(depth: int) -> tuple:
            frame, calls = reg(A.UC_ARM64_REG_X29), [reg(A.UC_ARM64_REG_LR)]
            try:
                for _ in range(depth):
                    frame, back = struct.unpack("<QQ", mem(frame, 16))
                    calls.append(back)
            except Exception:  # noqa: BLE001 - the first frame
                pass
            return tuple(calls)

        def watch(name: str, wanted) -> None:
            def note(_uc, _address, _size, _user) -> None:
                n = wanted(reg(A.UC_ARM64_REG_X0), reg(A.UC_ARM64_REG_X1), reg(A.UC_ARM64_REG_X2))
                k = max(n + 15 >> 4, 1)
                p = (m.u64(libc.heap + 32 + 8 * k) if k <= 2048 else 0) or m.u64(libc.heap) + 16
                self.asked[p ^ MAGIC] = (f"{name} {n}", callers(10))      # (not the address itself: _check would find it here)
            at = symbols[name] + slide
            m.uc.hook_add(UC_HOOK_CODE, note, None, at, at)

        watch("_malloc", lambda a, b, c: a)
        watch("_calloc", lambda a, b, c: a * b)
        watch("_realloc", lambda a, b, c: b)
        watch("_posix_memalign", lambda a, b, c: b + c + 16 if b > 16 else c)
        watch("_aligned_alloc", lambda a, b, c: a + b + 16 if a > 16 else b)
        malloc_, call_host = libc.malloc_, m._call_host

        def python_malloc(size: int) -> int:
            p = malloc_(size)
            self.asked[p ^ MAGIC] = (f"{size}, from " + " ".join(
                f"{f.name}:{f.lineno}" for f in traceback.extract_stack(limit=7)[:-1] if "unicorn" not in f.filename), callers(6))
            return p

        last, due = deque(maxlen=40), [0.0]

        def checked_host(fn, name: str) -> None:
            now = time.time()
            if now >= due[0]:
                if not self._walk():
                    print(f"[garbage] the calls before that: {' '.join(last)}", file=sys.stderr)
                    for where in m.backtrace(12):
                        print(f"[garbage]      {where}", file=sys.stderr)
                    due[0] = float("inf")
                else:
                    due[0] = time.time() + 12 * (time.time() - now)
            last.append(name)
            call_host(fn, name)
        libc.malloc_, m._call_host = python_malloc, checked_host

    def _walk(self) -> List[int]:
        """All blocks of the heap; none if it is damaged."""
        m = self.R.m
        starts, at, end = [], m.libc.heap_start, m.libc.heap_next
        while at < end:
            size = m.u32(at)
            if not size or size & 15 or at + size > end:
                self._broken(starts, at)
                return []
            starts.append(at + 16)
            at += 16 + size
        return starts

    def _broken(self, starts: List[int], at: int) -> None:
        """Somebody wrote beyond the end of the block in front: which one is it?"""
        R, m = self.R, self.R.m
        print(f"[garbage] the block at {at + 16:#x} has no size: {m.read(at, 48).hex(' ', 8)}", file=sys.stderr)
        for p in starts[-3:]:
            c = R.by_addr.get(m.u64(p) & 0x7FFFFFFFFFF8)
            size = m.u32(p - 16)
            asked, calls = getattr(self, "asked", {}).get(p ^ MAGIC, ("?", ()))
            print(f"[garbage]   before it: {p:#x} of {size} bytes (asked for: {asked}), {'in use' if self._is_block(p) else 'free'}, "
                  f"{c.name if c else ''} {m.read(p, min(size, 64))!r} ... {m.read(p + max(0, size - 32), 32)!r}", file=sys.stderr)
            for at_ in calls:
                print(f"[garbage]      by {m.describe(at_)}", file=sys.stderr)

    def _is_block(self, p: int) -> bool:
        return self.R.m.u64(p - 8) == MAGIC ^ p

    def _see(self, words: List[int], lo: int, hi: int) -> None:
        m = self.R.m
        found = [w for w in {w & 0xFFFFFFFFFFFF for w in words if w > 0} if lo <= w < hi]
        room = self.room[0] + self.room[1]
        # (the room's end is free: the notes need a good deal less than all of it)
        for i in range(0, len(found), 4096):
            some = found[i:i + 4096]
            m.write(room - 32768, struct.pack(f"<{len(some)}Q", *some))
            m.call(m.exported["_maclayer_gc_scan"], room - 32768, room - 32768 + 8 * len(some))

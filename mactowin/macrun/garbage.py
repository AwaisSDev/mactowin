"""Objects nobody has any more.

The methods written in Python do not count references, so what they make has no count to go by. Every now and then this looks which of
these objects are still wanted, and gives the others' memory back.

It is about plain values only (VALUES: strings, arrays, colors...), which nothing happens to when they go. One stays if something that
looks like its address, or that of a place inside it, is
- in a register or on the stack of a thread, in the program's data or in any block of its memory (tools/macrun-memory/collect.c), or
- anywhere in Python: in any container there is, but for what Runtime.state says about these objects themselves, which counts only
  for those that stay. An array keeps its elements while something keeps the array.

It happens where no method written in Python is under way, so that none has an object in hand which is written down nowhere yet.

MACTOWIN_GC=0 turns it off; =test collects all the time, and fills the memory with nonsense instead of reusing it; =log tells of it.
(Several, with commas between.)"""

from __future__ import annotations

import gc
import os
import struct
import sys
import time
from types import FunctionType
from typing import Dict, List

from . import containers

VALUES = frozenset((
    "NSString NSMutableString NSNumber NSArray NSMutableArray NSDictionary NSMutableDictionary NSSet NSMutableSet NSURL NSColor NSDate "
    "NSLocale NSScanner NSData NSMutableData NSAttributedString NSMutableAttributedString NSNotification NSValue NSIndexSet "
    "NSMutableIndexSet NSIndexPath NSError NSTimeZone NSDateComponents NSURLComponents NSURLQueryItem NSUUID NSDecimalNumber "
    "NSParagraphStyle NSMutableParagraphStyle NSFont NSFontDescriptor NSShadow NSGradient NSBezierPath NSAffineTransform "
    "NSLayoutXAxisAnchor NSLayoutYAxisAnchor NSLayoutDimension NSURLRequest NSMutableURLRequest NSHTTPURLResponse NSURLResponse "
    "NSOrderedSet NSMutableOrderedSet NSCountedSet NSPersonNameComponents NSDateInterval NSRegularExpression NSTextCheckingResult").split())
AT_LEAST = 60_000                                          # so many new ones before it is worth looking
NONE, TEST, LOG = 1, 2, 4
_PLAIN = frozenset((str, int, float, bool, bytes, type(None)))
_INNER = frozenset((list, tuple, dict, set, frozenset, containers.Items, containers.Table))


class Collector:
    def __init__(self, R):
        self.R, self.values, self.due, self.next = R, [], False, AT_LEAST          # (values: the addresses of all there are)
        self.how = sum({"0": NONE, "test": TEST, "log": LOG}.get(word, 0) for word in os.environ.get("MACTOWIN_GC", "0").split(","))
        self.room = (0, 0)                                 # memory for the notes, and how much
        self.own_types = set(_INNER)
        if self.how & TEST:
            self.next = 200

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
        if self.how & NONE or "_mactowin_gc" not in m.exported or m.call_depth or m.sched.parked or m.libc.forked is not None or m.resume_pc is not None or m.redirect_pc is not None:
            self.next = len(self.values) + 500             # (soon again)
            return
        saved = m.uc.context_save()
        begun = time.perf_counter()
        before = len(self.values)
        try:
            gone = self.collect()
        finally:
            m.uc.context_restore(saved)
        self.next = len(self.values) + (200 if self.how & TEST else max(AT_LEAST, len(self.values) // 2))
        if self.how & LOG:
            print(f"[garbage] {gone} of {before} objects, {(time.perf_counter() - begun) * 1000:.0f} ms", file=sys.stderr)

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

    def _inside(self, value, ids: set) -> None:
        """Notes the containers a value consists of."""
        ids.add(id(value))
        for part in gc.get_referents(value):
            if type(part) in self.own_types and id(part) not in ids:
                self._inside(part, ids)

    def _python(self, candidates: set, own: tuple, lo: int, hi: int) -> List[int]:
        """The addresses that Python has; and in self.about what Runtime.state says of these objects, by object."""
        state = self.R.state
        self.about: Dict[int, list] = {}
        self.pairs: List[tuple] = []                       # the state's keys that name such an object among others
        words: List[int] = []
        ids = {id(state), id(self.values), id(own), id(candidates), id(self.about), id(self.pairs), id(words)}
        mine = set(ids)                                    # (never looked into, whoever names them)
        about, inside = self.about, self._inside

        def note(obj: int, value) -> None:
            if obj in about:
                about[obj].append(value)
            else:
                about[obj] = [value]
                ids.add(id(about[obj]))
        for key, value in dict.items(state):
            if type(key) is int:
                if key in candidates:
                    if type(value) not in _PLAIN:
                        note(key, value)
                        inside(value, ids)
                elif type(value) is int:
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
        every = [o for o in gc.get_objects() if id(o) not in ids]
        every += [f.__defaults__ for f in every if type(f) is FunctionType and f.__defaults__]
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
        lo, hi = m.libc.heap_start, m.libc.heap_next
        lo &= ~0xF
        count = (hi - lo >> 4) + 1
        n = len(self.values)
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
        m.write(objects, struct.pack(f"<{n}Q", *self.values))
        kinds = [(R.host("NSString").addr, 1)] + [(R.host(name).addr, 2 if name in containers.ARRAYS else 3) for name in sorted(containers.SHARED)]
        here = at["_mactowin_gc"]
        m.write(here, struct.pack("<11Q", lo, count, notes, notes + part, notes + 2 * part, notes + 3 * part, out, 0, 0,
                                  m.u64(at["_mactowin_arenas"]) if "_mactowin_arenas" in at else 0, at.get("_mactowin_give", 0)))
        m.write(here + 88, struct.pack("<Q", len(kinds)) + b"".join(struct.pack("<2Q", *k) for k in kinds))
        n = call(at["_mactowin_gc_begin"], objects, n)
        kept = struct.unpack(f"<{n}Q", m.read(objects, 8 * n))
        candidates = set(kept)
        call(at["_mactowin_gc_roots"])
        for a, b in self._ranges((notes, notes + self.room[1])):
            call(at["_mactowin_gc_scan"], a + 7 & ~7, b & ~7)
        words += self._python(candidates, kept, lo, hi)
        done = 0
        while True:
            self._see(words, lo, hi)
            call(at["_mactowin_gc_follow"])
            found = m.u64(here + 56)
            if found == done:
                break
            new = struct.unpack(f"<{found - done}Q", m.read(out + 8 * done, 8 * (found - done)))
            done = found
            about = self.about
            words = self._names([v for obj in new if obj in about for v in about.pop(obj)])
        gone = call(at["_mactowin_gc_end"], objects, n)
        dead = struct.unpack(f"<{gone}Q", m.read(objects, 8 * gone))
        self.values = list(struct.unpack(f"<{n - gone}Q", m.read(objects + 8 * gone, 8 * (n - gone))))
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
        call(at["_mactowin_gc_free"], objects, gone, self.how & TEST)
        return gone

    def _see(self, words: List[int], lo: int, hi: int) -> None:
        m = self.R.m
        found = [w for w in {w & 0xFFFFFFFFFFFF for w in words if w > 0} if lo <= w < hi]
        room = self.room[0] + self.room[1]
        # (the room's end is free: the notes need a good deal less than all of it)
        for i in range(0, len(found), 4096):
            some = found[i:i + 4096]
            m.write(room - 32768, struct.pack(f"<{len(some)}Q", *some))
            m.call(m.exported["_mactowin_gc_scan"], room - 32768, room - 32768 + 8 * len(some))

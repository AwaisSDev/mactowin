"""Intel (x86-64) macOS programs.

mactowin's macOS functions, all of them Python, take their arguments the way arm64 programs pass them: integers in
x0 to x7, floating-point numbers in d0 to d7, results in x0 and d0. This module lets them stay that way. While a
function runs, x(i) and d(i) read what an Intel program passed in rdi, rsi, ..., xmm0, ... or on the stack, and what
the function sets is put where an Intel program expects it when the function returns.

For most functions that needs no knowledge of their types. It does where the two processors differ:

- structures of more than 16 bytes (NSRect, CGAffineTransform) lie on the stack here, in d registers or behind a
  pointer there; as results they are written to memory the caller names, which moves the other arguments by one;
- a value that does not fit into the six integer registers as a whole lies on the stack;
- the arguments after "..." are in registers first.

Such functions and methods are listed with their types in signatures.py."""

from __future__ import annotations

import re
import struct
from typing import Callable, Dict, List, Optional, Tuple

from .fastcpu import RegisterSet, uclib
from .loader import MachOImage
from .runtime import Machine

try:
    from unicorn import UC_ARCH_X86, UC_HOOK_INSN, UC_HOOK_INSN_INVALID, UC_MODE_64, Uc, UcError
    import unicorn.x86_const as X
except ImportError:  # pragma: no cover - reported at run time
    Uc = None

MASK = 0xFFFFFFFFFFFFFFFF
if Uc is not None:
    GP = [X.UC_X86_REG_RDI, X.UC_X86_REG_RSI, X.UC_X86_REG_RDX, X.UC_X86_REG_RCX, X.UC_X86_REG_R8, X.UC_X86_REG_R9]
    RAX, RDX, RSP, RBP, RIP = X.UC_X86_REG_RAX, X.UC_X86_REG_RDX, X.UC_X86_REG_RSP, X.UC_X86_REG_RBP, X.UC_X86_REG_RIP
    XMM = [X.UC_X86_REG_XMM0 + i for i in range(8)]
    ALL = [RAX, X.UC_X86_REG_RBX, X.UC_X86_REG_RCX, RDX, X.UC_X86_REG_RDI, X.UC_X86_REG_RSI, RBP, RSP,
           *[getattr(X, f"UC_X86_REG_R{i}") for i in range(8, 16)]]
    KEPT = [X.UC_X86_REG_RBX, RBP, RSP, *[getattr(X, f"UC_X86_REG_R{i}") for i in range(12, 16)]]
    # what else the names of arm64's registers stand for: Swift's self and error, the frame pointer
    OTHERS = {20: X.UC_X86_REG_R13, 21: X.UC_X86_REG_R12, 29: RBP}

ARC_CODE = bytes.fromhex(
    "000000000000000000000000000000004885ff7e2f40f6c701752948b8f8ffffffff7f0000482307741af64020027414"
    "f6402802740e488b05c3ffffff4885c07402ffe04889f8c34885ff7e2f40f6c701752948b8f8ffffffff7f0000482307"
    "741af64020027414f6402802740e488b0593ffffff4885c07402ffe04889f8c3534156504889fb4989f64889f7e87eff"
    "ffff488b3b4c89334883c408415e5beba7488b3fe967ffffff4889f8c3b801000000c3")
ARC_ENTRIES = (0x10, 0x48, 0x80, 0xA1, 0xA9, 0xAD)       # retain, release, storeStrong, loadWeak, same, poolPush

# C functions that take "...": how many arguments come before that. (Methods: all that have a name.)
VARIADIC = {"_NSLog": 1, "_printf": 1, "_fprintf": 2, "_dprintf": 2, "_syslog": 2, "_syslog$DARWIN_EXTSN": 2, "_err": 2, "_errx": 2,
            "_warn": 1, "_warnx": 1, "_verr": 2, "_open": 2, "_openat": 3, "_fcntl": 2, "_ioctl": 2, "_execl": 2, "_execlp": 2,
            "_execle": 2, "_sem_open": 2, "_semctl": 3, "_shm_open": 2, "_scanf": 1, "_fscanf": 2, "_sscanf": 2, "_snprintf": 3,
            "_sprintf": 2, "_asprintf": 2, "_wprintf": 1, "_fwprintf": 2, "_swprintf": 3, "_setproctitle": 1,
            "_CFStringCreateWithFormat": 3, "_CFStringAppendFormat": 3, "_CFLog": 2, "_CFShow": 1, "_NSBeginAlertSheet": 9,
            "_NSRunAlertPanel": 5, "_NSRunCriticalAlertPanel": 5, "_NSRunInformationalAlertPanel": 5, "_NSGetAlertPanel": 5,
            "_NSBeginCriticalAlertSheet": 9, "_NSBeginInformationalAlertSheet": 9, "__NSDictionaryOfVariableBindings": 2,
            "_CGEventCreateScrollWheelEvent": 4, "_AEBuildDesc": 4, "_AEBuildAppleEvent": 10, "_AEBuildParameters": 3,
            "_asl_log": 4, "_os_log_with_args": 4, "_sentinel": 0, "_ulimit": 1, "___sprintf_chk": 4, "___snprintf_chk": 5,
            "_simple_asl_log": 2, "_simple_dprintf": 2, "_curl_easy_setopt": 2, "_sysctlbyname": 5,
            "_CFBundleCopyLocalizedStringForLocalizationTableURLAndFormat": 5, "_CFMessagePortCreateLocal": 5}
VARIADIC_METHODS = {
    "stringWithFormat:", "initWithFormat:", "initWithFormat:locale:", "localizedStringWithFormat:", "appendFormat:",
    "stringByAppendingFormat:", "arrayWithObjects:", "initWithObjects:", "setWithObjects:", "orderedSetWithObjects:",
    "dictionaryWithObjectsAndKeys:", "initWithObjectsAndKeys:", "predicateWithFormat:", "expressionWithFormat:",
    "raise:format:", "alertWithMessageText:defaultButton:alternateButton:otherButton:informativeTextWithFormat:",
    "handleFailureInMethod:object:file:lineNumber:description:", "handleFailureInFunction:file:lineNumber:description:",
    "initWithColorsAndLocations:", "decodeValuesOfObjCTypes:", "encodeValuesOfObjCTypes:", "initWithButtonTitle:arguments:",
    "initWithTitle:delegate:cancelButtonTitle:otherButtonTitles:", "initWithObjects:count:x:", "appendLocalizedFormat:",
    "stringWithValidatedFormat:validFormatSpecifiers:error:", "initWithFormat:options:locale:", "localizedAttributedStringWithFormat:",
    "filterWithName:keysAndValues:", "performSelector:withObjects:", "arrayWithObjectsAndLocations:"}


# ======================================================================= types

_SIZE = {"c": 1, "C": 1, "B": 1, "s": 2, "S": 2, "i": 4, "I": 4, "f": 4, "v": 0}


def layout(t: str, at: int = 0) -> Tuple[List[Tuple[int, str]], int, int]:
    """The numbers in a value of an Objective-C type: ([(offset, type letter)], size, alignment)."""
    from .foundation_extras import split_types

    t = t.lstrip("rnNoORVA")
    kind = t[:1]
    if kind == "{":
        out, size, align = [], 0, 1
        for part in split_types(t[1:-1].partition("=")[2]):
            members, n, a = layout(part)
            size = (size + a - 1) // a * a
            out += [(at + size + o, letter) for o, letter in members]
            size, align = size + n, max(align, a)
        return out, (size + align - 1) // align * align, align
    if kind == "[":
        m = re.match(r"\[(\d*)(.*)\]$", t)
        members, n, a = layout(m.group(2)) if m and m.group(2) else ([], 0, 1)
        count = int(m.group(1) or 0) if m else 0
        return [(at + i * n + o, letter) for i in range(count) for o, letter in members], n * count, a
    if kind == "(":
        parts = [layout(p, at) for p in split_types(t[1:-1].partition("=")[2])]
        return max(parts, key=lambda p: p[1], default=([], 0, 1))
    n = _SIZE.get(kind, 8)
    return ([(at, kind)] if n else []), n, max(n, 1)


class Places:
    """Where System V's calling convention puts arguments: ("g" | "x", register, size) or ("m", offset, size), the
    offset from the first argument on the stack."""

    def __init__(self, hidden: int = 0):
        self.g, self.v, self.stack = hidden, 0, 0

    def place(self, t: str) -> List[Tuple[str, int, int]]:
        members, size, _align = layout(t)
        if 0 < size <= 16 and "D" not in {m for _o, m in members}:
            words = [[m for o, m in members if o // 8 == w] for w in range((size + 7) // 8)]
            kinds = ["x" if w and all(m in "fd" for m in w) else "g" for w in words]
            g, x = kinds.count("g"), kinds.count("x")
            if self.g + g <= 6 and self.v + x <= 8:
                out = []
                for i, k in enumerate(kinds):
                    out.append((k, self.g if k == "g" else self.v, min(8, size - 8 * i)))
                    if k == "g":
                        self.g += 1
                    else:
                        self.v += 1
                return out
        self.stack += (size + 7) // 8 * 8
        return [("m", self.stack - (size + 7) // 8 * 8, size)] if size else []


class Plan:
    """How the arguments and the result of one type of function translate."""

    def __init__(self, types: str):
        from .foundation_extras import split_types
        from .foundation_invocation import Call, _floats, flatten, type_size

        parts = split_types(types) or ["v"]
        self.ret, self.args = parts[0], parts[1:]
        self.ret_size, self.ret_floats = type_size(self.ret), _floats(self.ret)
        self.ret_letter = flatten(self.ret)[0] if self.ret_floats else ""
        self.in_memory = self.ret_size > 16
        here, there = Places(1 if self.in_memory else 0), Call(0)
        self.pieces = [(here.place(t), there.place(t), type_size(t), _floats(t)) for t in self.args]
        self.stack_here, self.stack_there = here.stack, there.stack
        self.plain = not self.in_memory and not (self.ret_floats > 1 and self.ret_letter == "f") and all(
            self._same(a, b) for a, b, _s, _f in self.pieces)

    @staticmethod
    def _same(here, there) -> bool:
        """Whether reading an argument needs no knowledge of its type."""
        if len(here) != len(there):
            return False
        for (k, i, _n), (kind, j, _m) in zip(here, there):
            if not (k == "g" and kind == "x" and i == j or k == "x" and kind == "v" and i == j
                    or k == "m" and kind == "x" and j >= 6 and i == 8 * (j - 6)):
                return False
        return True


_plans: Dict[str, Plan] = {}


def plan(types: str) -> Plan:
    known = _plans.get(types)
    if known is None:
        known = _plans[types] = Plan(types)
    return known


# ======================================================================= the machine

class Frame:
    """What one of mactowin's functions has been told and says, in arm64's terms."""
    __slots__ = ("x", "d", "shift", "sret", "named", "sp", "plan", "hosted")

    def __init__(self):
        self.x: Dict[int, int] = {}
        self.d: Dict[int, int] = {}                       # as 64 bits
        self.shift = 0                                    # 1: the first register names the place for the result
        self.sret = 0
        self.named: Optional[int] = None                  # arguments before "..."
        self.sp: Optional[int] = None
        self.plan: Optional[Plan] = None
        self.hosted = False


# NSTextAlignment: an Intel Mac counts right as 1 and center as 2, one with Apple silicon the other way round
ALIGNMENT = {"alignment", "setAlignment:", "setAlignment:range:", "initWithTextAlignment:location:options:"}
ALIGNED = ("NSControl", "NSCell", "NSText", "NSParagraphStyle", "NSTextTab", "NSMutableAttributedString")
ALIGNMENT_HERE = {1: 2, 2: 1}


def _quad(data: bytes, i: int) -> int:
    return struct.unpack_from("<Q", data, 8 * i)[0]


def _low_halves(uc) -> Callable[[int], int]:
    """What reads the lower 64 bits of an xmm register."""
    if uclib is None:
        return lambda i: uc.reg_read(XMM[i]) & MASK
    import ctypes

    buffer = (ctypes.c_uint64 * 2)()
    place, get, handle = ctypes.byref(buffer), uclib.uc_reg_read, uc._uch

    def read(i: int) -> int:
        get(handle, XMM[i], place)
        return buffer[0]

    return read


class MachineX86(Machine):
    ARCH = "x86_64"
    PAGE = 0x1000
    RETURN = b"\xC3\x90\x90\x90"
    LIBRARIES = Machine.LIBRARIES / "x86_64"
    CONTEXT_SIZE = 712
    SCRATCH = 0x4_0000

    # ------------------------------------------------------------------ the processor
    def _make_cpu(self) -> None:
        self.uc = Uc(UC_ARCH_X86, UC_MODE_64)
        self.uc.ctl_set_cpu_model(X.UC_CPU_X86_NEHALEM)   # what every 64 bit Mac since 10.14 has: SSE 4.2, no AVX
        self._fast_registers(X.UC_X86_REG_RBX)
        self.xmm_set, self.all_set = RegisterSet(self.uc, XMM, 16), RegisterSet(self.uc, ALL)
        self._xmm = _low_halves(self.uc)
        self._reg_write(X.UC_X86_REG_CR0, self._reg_read(X.UC_X86_REG_CR0) & ~4 | 2)      # SSE is allowed
        self._reg_write(X.UC_X86_REG_CR4, self._reg_read(X.UC_X86_REG_CR4) | 0x600)
        self.v = Frame()
        self.scratch = self.scratch_at = 0
        self.known: Dict[str, tuple] = {}
        self.result: Dict[int, int] = {}                  # what the last call() gave in xmm registers
        self.kept_xmm: Optional[bytes] = None             # what they held before arguments were put there
        self.uc.hook_add(UC_HOOK_INSN_INVALID, self._on_invalid)
        self.uc.hook_add(UC_HOOK_INSN, self._on_syscall, None, 1, 0, X.UC_X86_INS_SYSCALL)

    def set_tls(self, addr: int) -> None:
        self.uc.reg_write(X.UC_X86_REG_GS_BASE, addr)

    @staticmethod
    def called_slots(img: MachOImage) -> set:
        """The import slots an image calls through: its stubs are "jmp *slot(%rip)"."""
        slots = set()
        for seg in img.segments:
            for name, addr, size, offset in seg.sections:
                if name == "__la_symbol_ptr":
                    slots.update(range(addr, addr + size, 8))
                if name == "__stubs":
                    code = img.data[offset:offset + size]
                    for i in range(0, len(code) - 5, 6):
                        if code[i:i + 2] == b"\xFF\x25":
                            slots.add(addr + i + 6 + struct.unpack("<i", code[i + 2:i + 6])[0])
        return slots

    def room(self, size: int) -> int:
        """Memory for the moment: it is used again after a while."""
        if not self.scratch:
            self.scratch = self.scratch_at = self.map_anon(self.SCRATCH)
        size = size + 31 & ~15
        if size > self.SCRATCH:
            return self.libc.malloc_(size)
        if self.scratch_at + size > self.scratch + self.SCRATCH:
            self.scratch_at = self.scratch
        self.scratch_at += size
        return self.scratch_at - size

    # ------------------------------------------------------------------ registers, as arm64 names them
    def x(self, i: int) -> int:
        v = self.v
        known = v.x.get(i)
        if known is not None:
            return known
        j = i + v.shift
        if j < 6:
            return self._reg_read(GP[j])
        if i < 8:
            return self._stacked(j - 5)
        if i == 8:
            return v.sret or self._reg_read(RAX)
        if i == 30:
            return self.return_address()
        return self._reg_read(OTHERS[i]) if i in OTHERS else 0

    def _stacked(self, i: int) -> int:
        try:
            return self.u64(self._reg_read(RSP) + 8 * i)
        except UcError:                                   # (above the first frame of a thread there is nothing)
            return 0

    def set_x(self, i: int, v: int) -> None:
        self.v.x[i] = v & MASK

    def _bits(self, i: int) -> int:
        known = self.v.d.get(i)
        return known if known is not None else self._xmm(i)

    def d(self, i: int) -> float:
        return struct.unpack("<d", struct.pack("<Q", self._bits(i)))[0]

    def set_d(self, i: int, v: float) -> None:
        self.v.d[i] = struct.unpack("<Q", struct.pack("<d", v))[0]

    def s(self, i: int) -> float:
        return struct.unpack("<f", struct.pack("<I", self._bits(i) & 0xFFFFFFFF))[0]

    def set_s(self, i: int, v: float) -> None:
        self.v.d[i] = struct.unpack("<I", struct.pack("<f", v))[0]

    @property
    def sp(self) -> int:
        """Where the arguments are that arm64 passes on the stack: behind the eighth, or all after "..."."""
        v = self.v
        if v.sp is None:
            v.sp = self._reg_read(RSP) + 24 + 8 * v.shift if v.named is None else self._objects(v.named + v.shift)
        return v.sp

    @sp.setter
    def sp(self, at: int) -> None:
        self.v.sp = at

    @property
    def stack(self) -> int:
        return self._reg_read(RSP)

    @stack.setter
    def stack(self, at: int) -> None:
        self._reg_write(RSP, at)

    @property
    def pc(self) -> int:
        return self._reg_read(RIP)

    @pc.setter
    def pc(self, v: int) -> None:
        self._reg_write(RIP, v)

    @property
    def fp(self) -> int:
        return self._reg_read(RBP)

    def result_d(self, i: int) -> float:
        return struct.unpack("<d", struct.pack("<Q", self.result.get(i, 0)))[0]

    # ------------------------------------------------------------------ what follows "..."
    def _objects(self, named: int) -> int:
        """Arguments of eight bytes each, up to a zero and a little beyond."""
        out = b"".join(struct.pack("<Q", self._reg_read(GP[i])) for i in range(named, 6))
        at = self._reg_read(RSP) + 8 + 8 * max(0, named - 6)
        for _ in range(256):
            chunk = self._readable(at, 512)
            out += chunk
            at += len(chunk)
            if len(chunk) < 512 or any(chunk[i:i + 8] == bytes(8) for i in range(0, 512, 8)):
                break
        place = self.room(len(out) + 64)
        self.write(place, out + bytes(64))
        return place

    def _readable(self, at: int, size: int) -> bytes:
        try:
            return self.read(at, size)
        except UcError:
            return self.read(at, -at % 0x1000)            # (up to the end of the stack)

    def variadic(self, va: int, kinds: str) -> int:
        v = self.v
        if va == v.sp and v.named is not None:            # the function's own
            named = v.named + v.shift
            ints = [self._reg_read(GP[i]) for i in range(min(named, 6), 6)]
            floats = [self.uc.reg_read(r) & MASK for r in XMM]
            more = self._reg_read(RSP) + 8 + 8 * max(0, named - 6)
        else:                                             # a va_list
            g, f, more, saved = struct.unpack("<IIQQ", self.read(va, 24))
            ints = [self.u64(saved + i) for i in range(g, 48, 8)] if g < 48 else []
            floats = [self.u64(saved + i) for i in range(f, 176, 16)] if f < 176 else []
        out = []
        for k in kinds:
            regs = floats if k == "d" else ints
            if regs:
                out.append(regs.pop(0))
            else:
                out.append(self.u64(more))
                more += 8
        place = self.room(8 * len(out) + 64)
        self.write(place, struct.pack(f"<{len(out)}Q", *out) + bytes(64))
        return place

    def va_list(self) -> int:
        """The function's own "..." as a va_list for the C library."""
        v = self.v
        named = (v.named or 0) + v.shift
        saved = self.room(176 + 24)
        regs = struct.pack("<6Q", *(self._reg_read(r) for r in GP))
        regs += b"".join((self.uc.reg_read(r) & (1 << 128) - 1).to_bytes(16, "little") for r in XMM)
        self.write(saved, regs)
        self.write(saved + 176, struct.pack("<IIQQ", 8 * min(named, 6), 48, self._reg_read(RSP) + 8 + 8 * max(0, named - 6), saved))
        return saved + 176

    # ------------------------------------------------------------------ into and out of mactowin's functions
    def _call_host(self, fn: Callable, name: str) -> None:
        known = self.known.get(name)
        if known is None:
            from .signatures import FUNCTIONS

            types = FUNCTIONS.get(name.lstrip("_"))
            p = plan(types) if types else None
            known = self.known[name] = (p if p is not None and not p.plain else None, VARIADIC.get(name), name.endswith("_stret"))
        outer, self.v = self.v, Frame()
        try:
            p, self.v.named, stret = known
            if p is not None:
                self._enter(p)
            elif stret:
                self.v.shift, self.v.sret = 1, self._reg_read(RDI)
            fn()
            self._leave()
        finally:
            self.v = outer

    def host_method(self, fn: Callable, sel: str, obj: Optional[int] = None) -> None:
        from .signatures import METHODS

        p, stret = None, bool(self.v.shift)
        for types in METHODS.get(sel, "").split("|"):
            if types and (plan(types).in_memory == stret or obj is None):
                p = plan(types)
                break
        if p is not None and not p.plain:
            self.v.x.clear()
            self.v.d.clear()
            self._enter(p)
            if obj is not None:
                self.v.x[0] = obj                         # (a message to super names it elsewhere)
        elif sel in VARIADIC_METHODS:
            self.v.named = 2 + sel.count(":")
        self.v.hosted = True
        obj = self.x(0) if obj is None else obj
        if sel in ALIGNMENT and any(self.objc.is_kind(obj, k) for k in ALIGNED):
            if ":" in sel:
                self.v.x[2] = ALIGNMENT_HERE.get(self.x(2), self.x(2))
                return fn(self.objc, obj, sel)
            fn(self.objc, obj, sel)
            self.v.x[0] = ALIGNMENT_HERE.get(self.v.x.get(0), self.v.x.get(0, 0))
            return None
        fn(self.objc, obj, sel)

    def _enter(self, p: Plan) -> None:
        """Reads the arguments where this processor has them and remembers them where arm64 would."""
        v = self.v
        v.plan = p
        sp = self._reg_read(RSP) + 8
        if p.in_memory:
            v.shift, v.sret = 1, self._reg_read(RDI)
            v.x[8] = v.sret
        stack = bytearray(p.stack_there)
        for here, there, size, floats in p.pieces:
            if there and there[0][0].startswith("ref"):   # a pointer there, the thing itself here
                if there[0][0] == "ref":
                    v.x[there[0][1]] = sp + here[0][1]
                else:
                    stack[there[0][1]:there[0][1] + 8] = struct.pack("<Q", sp + here[0][1])
                continue
            data = b"".join(self.read(sp + i, n) if k == "m" else
                            struct.pack("<Q", self._reg_read(GP[i]) if k == "g" else self._xmm(i))[:n]
                            for k, i, n in here)
            at = 0
            for kind, i, n in there:
                piece = data[at:at + n]
                at += n
                if kind == "x":
                    v.x[i] = int.from_bytes(piece, "little")
                elif kind == "v":
                    v.d[i] = int.from_bytes(piece, "little")
                else:
                    stack[i:i + n] = piece
        if stack:
            v.sp = self.room(len(stack))
            self.write(v.sp, bytes(stack))

    def _leave(self) -> None:
        """The function is done: its result, or the arguments for the code it goes on with."""
        if self.resume_pc is not None:                    # (another thread's registers are in place)
            return
        v = self.v
        if self.redirect_pc is None:
            return self._results()
        for i, n in v.x.items():
            j = i + v.shift
            if j < 6:
                self._reg_write(GP[j], n)
            elif i < 8 and n != self._stacked(j - 5):
                self.put_u64(self._reg_read(RSP) + 8 * (j - 5), n)
        for i, n in v.d.items():
            if i < 8 and self._xmm(i) != n:
                self.uc.reg_write(XMM[i], n)

    def _results(self) -> None:
        v, p = self.v, self.v.plan
        if v.shift:
            if p is not None and p.ret_floats:            # {CGRect}: in d0 to d3 there
                self.write(v.sret, b"".join(struct.pack("<Q", v.d.get(i, 0))[:p.ret_size // p.ret_floats]
                                            for i in range(p.ret_floats)))
            elif p is None and v.hosted and 2 in v.d:
                self.write(v.sret, struct.pack("<4Q", *(v.d.get(i, 0) for i in range(4))))
            self._reg_write(RAX, v.sret)
            return
        if 0 in v.x:
            self._reg_write(RAX, v.x[0])
        if 1 in v.x:
            self._reg_write(RDX, v.x[1])
        if p is not None and p.ret_floats > 1 and p.ret_letter == "f":
            raw = b"".join(struct.pack("<Q", v.d.get(i, 0))[:4] for i in range(p.ret_floats)).ljust(16, b"\0")
            v.d = dict(enumerate(struct.unpack("<2Q", raw)))
        for i in (0, 1):
            if i in v.d:
                self.uc.reg_write(XMM[i], v.d[i])

    # ------------------------------------------------------------------ returning
    def take_return(self) -> int:
        self._results()
        return self._pop_return()

    def _pop_return(self) -> int:
        sp = self._reg_read(RSP)
        self._reg_write(RSP, sp + 8)
        return self.u64(sp)

    def return_to(self, addr: int) -> None:
        sp = self._reg_read(RSP) - 8
        self.put_u64(sp, addr)
        self._reg_write(RSP, sp)

    def return_address(self) -> int:
        try:
            return self.u64(self._reg_read(RSP))
        except UcError:
            return 0

    @property
    def returned(self) -> int:
        return self._reg_read(RAX)

    def set_arguments(self, *values: int) -> None:
        for r, n in zip(GP, values):
            self._reg_write(r, n & MASK)

    def kept_registers(self) -> list:
        return [(r, self._reg_read(r)) for r in KEPT]

    def restore_registers(self, kept: list) -> None:
        for r, n in kept:
            self._reg_write(r, n)

    def begin_thread(self, arg: int, stack_top: int, returns_to: int, tls: int) -> None:
        for r in ALL:
            self._reg_write(r, 0)
        self._reg_write(GP[0], arg)
        self._reg_write(RSP, stack_top - 0x100)
        self.return_to(returns_to)
        self.set_tls(tls)

    def save_jump(self, buf: int) -> None:
        kept = [self._reg_read(r) for r in KEPT]
        kept[2] += 8                                      # (as it is once this call has returned)
        self.write(buf, struct.pack("<8Q", *kept, self.return_address()))

    def jump(self, buf: int) -> None:
        *kept, back = struct.unpack("<8Q", self.read(buf, 64))
        for r, n in zip(KEPT, kept):
            self._reg_write(r, n)
        self.return_to(back)

    # an mcontext64: the fault (none), rax rbx rcx rdx rdi rsi rbp rsp r8 to r15 rip rflags cs fs gs
    _CONTEXT = [*ALL[:1], ALL[1], ALL[2], ALL[3], *ALL[4:]] if Uc is not None else []

    def context_state(self, pc: int) -> bytes:
        flags = self._reg_read(X.UC_X86_REG_EFLAGS)
        return (bytes(16) + struct.pack("<21Q", *(self._reg_read(r) for r in self._CONTEXT), pc, flags, 0x2B, 0, 0)).ljust(
            self.CONTEXT_SIZE, b"\0")

    def set_context_state(self, state: bytes) -> int:
        values = struct.unpack("<21Q", state[16:184])
        for r, n in zip(self._CONTEXT, values):
            self._reg_write(r, n)
        self._reg_write(X.UC_X86_REG_EFLAGS, values[17])
        return values[16]

    def block_method(self, block: int) -> int:
        flags = self.u32(block + 8)
        load = struct.pack("<Q", block)
        if flags & 1 << 29:                               # its result goes where rdi says: self is in rsi
            code = b"\x48\x89\xF2\x48\xBE" + load + b"\xFF\x66\x10"       # mov rdx,rsi; mov rsi,block; jmp [rsi+16]
        else:
            code = b"\x48\x89\xFE\x48\xBF" + load + b"\xFF\x67\x10"       # mov rsi,rdi; mov rdi,block; jmp [rdi+16]
        at = self.alloc_data(24, 16)
        self.write(at, code)
        return at

    # ------------------------------------------------------------------ calling the program
    def call(self, addr: int, *args: int) -> int:
        return self._call(addr, args)

    def call_with_floats(self, addr: int, args, fargs=()) -> int:
        if fargs:
            self.kept_xmm = self.xmm_set.read()
        for i, f in enumerate(fargs):
            self.uc.reg_write(XMM[i], struct.unpack("<Q", struct.pack("<d", f))[0])
        return self._call(addr, args)

    def _call(self, addr: int, args, stack: bytes = b"", sret: int = 0) -> int:
        from ..util import MacToWinError
        from .runtime import MAX_CALL_DEPTH, GuestExit, Thrown

        if self.call_depth >= MAX_CALL_DEPTH:
            raise MacToWinError(f"calls between the program and mactowin's macOS layer nest endlessly "
                                f"(in {self.describe(addr)})")
        saved = self.all_set.read()
        saved_xmm = self.kept_xmm if self.kept_xmm is not None else self.xmm_set.read()
        self.kept_xmm = None
        saved_resume, saved_stub, saved_pc = self.resume_pc, self.current_stub, self.pc
        regs = ((sret,) if sret else ()) + tuple(args)
        if len(regs) > 6:
            stack = struct.pack(f"<{len(regs) - 6}Q", *(a & MASK for a in regs[6:])) + stack
        sp = (_quad(saved, ALL.index(RSP)) - 256 - len(stack)) & ~15       # (below what a leaf function may keep there)
        if stack:
            self.write(sp, stack)
        self.put_u64(sp - 8, self.return_trap)
        for r, a in zip(GP, regs):
            self._reg_write(r, a & MASK)
        self._reg_write(RAX, 8)                           # (how many xmm registers a variadic function saves)
        self._reg_write(RSP, sp - 8)
        self.nested_calls += 1
        self.call_depth += 1
        outer_fp, self.boundary_fp = self.boundary_fp, _quad(saved, ALL.index(RBP))
        outer_v, self.v = self.v, Frame()
        try:
            self._run_until_return(addr)
        except Thrown:
            self.all_set.write(saved)
            self.xmm_set.write(saved_xmm)
            self.pc = saved_pc
            self.resume_pc, self.current_stub = saved_resume, saved_stub
            raise
        finally:
            self.call_depth -= 1
            self.boundary_fp = outer_fp
            self.v = outer_v
        result, self.second_result = self._reg_read(RAX), self._reg_read(RDX)
        # (kept apart: the arguments of the function that calls stay what they were)
        self.result = {i: self._xmm(i) for i in (0, 1)}
        self.xmm_set.write(saved_xmm)
        self.all_set.write(saved)
        self.pc = saved_pc
        self.resume_pc, self.current_stub = saved_resume, saved_stub
        if self.exit_code is not None:
            raise GuestExit(self.exit_code)
        return result

    def call_method(self, addr: int, args, fargs=(), types: Optional[str] = "") -> int:
        p = plan(types) if types else None
        if p is None or p.plain:
            return self.call_with_floats(addr, args, fargs)
        ints, floats, values = list(args), list(fargs), []
        for _here, _there, size, n in p.pieces:
            if n:
                each = size // n
                values.append(b"".join(struct.pack("<d", floats.pop(0) if floats else 0.0) if each == 8 else
                                       struct.pack("<f", floats.pop(0) if floats else 0.0) for _ in range(n)))
            elif size > 16:
                values.append(self.read(ints.pop(0), size))
            else:
                values.append(b"".join(struct.pack("<Q", (ints.pop(0) if ints else 0) & MASK)
                                       for _ in range(max(1, (size + 7) // 8)))[:max(size, 1)])
        return self.call_typed(addr, p, values)

    def call_typed(self, addr: int, p: Plan, values: List[bytes]) -> int:
        """Calls code of the program with the values of its arguments; a result in memory stays there (big_result)."""
        stack, regs = bytearray(p.stack_here), [0] * 6
        self.kept_xmm = self.xmm_set.read()
        for (here, _there, _size, _n), data in zip(p.pieces, values):
            at = 0
            for k, i, n in here:
                piece = data[at:at + n]
                at += n
                if k == "m":
                    stack[i:i + n] = piece
                elif k == "g":
                    regs[i] = int.from_bytes(piece, "little")
                else:
                    self.uc.reg_write(XMM[i], int.from_bytes(piece, "little"))
        self.big_result = regs[0] = self.libc.malloc_(p.ret_size) if p.in_memory else regs[0]
        result = self._call(addr, regs, bytes(stack))
        if p.in_memory:
            if p.ret_floats:
                raw, each = self.read(self.big_result, p.ret_size), p.ret_size // p.ret_floats
                for i in range(p.ret_floats):
                    self.result[i] = int.from_bytes(raw[i * each:(i + 1) * each], "little")
                self.libc.free_(self.big_result)
        elif p.ret_floats > 1 and p.ret_letter == "f":
            raw = struct.pack("<2Q", self.result[0], self.result[1])
            for i in range(p.ret_floats):
                self.result[i] = int.from_bytes(raw[4 * i:4 * i + 4], "little")
        return result

    # NSInvocation: a message as the bytes of its arguments
    def capture_message(self, p: Plan) -> List[bytes]:
        sp = self._reg_read(RSP) + 8
        return [b"".join(self.read(sp + i, n) if k == "m" else
                         struct.pack("<Q", self._reg_read(GP[i]) if k == "g" else self._xmm(i))[:n]
                         for k, i, n in here) for here, _there, _size, _n in p.pieces]

    def send_message(self, p: Plan, values: List[bytes]) -> bytes:
        stub = self.stub_for("_objc_msgSend_stret" if p.in_memory else "_objc_msgSend")
        return self.result_bytes(p, self.call_typed(stub, p, values))

    def answer_message(self, p: Plan, data: bytes) -> None:
        if p.in_memory:
            self.write(self._reg_read(RDI), data[:p.ret_size])
            return
        words = struct.unpack("<2Q", data.ljust(16, b"\0")[:16])
        g = x = 0
        for (k, _i, _n), word in zip(Places().place(p.ret), words):
            if k == "g":
                self.v.x[g] = word
                g += 1
            else:
                self.v.d[x] = word
                x += 1

    def result_bytes(self, p: Plan, result: int) -> bytes:
        """The value a function called by call_typed gave."""
        if p.in_memory and not p.ret_floats:
            data = self.read(self.big_result, p.ret_size)
            self.libc.free_(self.big_result)
            return data
        if p.ret_floats:
            each = p.ret_size // p.ret_floats
            return b"".join(struct.pack("<Q", self.result.get(i, 0))[:each] for i in range(p.ret_floats))
        _m, size, _a = layout(p.ret)
        kinds = Places().place(p.ret)
        words = {"g": [result, self.second_result], "x": [self.result.get(0, 0), self.result.get(1, 0)]}
        return b"".join(struct.pack("<Q", words[k].pop(0)) for k, _i, _n in kinds)[:size]

    def _run_main(self, entry: int, args) -> int:
        self._reg_write(RSP, self._reg_read(RSP) & ~15)
        self.return_to(self.return_trap)
        self.set_arguments(*args)
        self._run_until_return(entry)
        return self._reg_read(RAX)

    # ------------------------------------------------------------------ trouble
    def _on_invalid(self, uc, _user) -> bool:
        pc = self.pc
        try:
            what = "ud2: a trap (__builtin_trap, a Swift runtime failure or an assertion)" \
                if self.read(pc, 2) == b"\x0F\x0B" else f"an instruction this processor does not have ({self.read(pc, 8).hex(' ')})"
        except UcError:
            what = "code where there is none"
        self._trapped(what, pc)
        return False

    def _on_syscall(self, uc, _user) -> None:
        self._trapped(f"a system call of its own ({self._reg_read(RAX):#x}), past the system's library", self.pc)

    def _trap_kind(self, uc, intno) -> tuple:
        return {3: "int3: a breakpoint or a trap", 0: "a division by zero"}.get(intno, f"CPU exception {intno}"), self.pc


RDI = GP[0] if Uc is not None else 0


def format_kinds(fmt: str) -> str:
    """The kinds of the arguments a format string asks for: "d" for a floating-point number, "q" for anything else."""
    kinds: Dict[int, str] = {}
    at = 0
    for m in re.finditer(r"%(?:(\d+)\$)?[-+ #0']*(\*(?:\d+\$)?|\d*)(?:\.(\*(?:\d+\$)?|-?\d*))?(?:hh|h|ll|l|q|L|j|z|t)?(.)", fmt, re.S):
        number, width, precision, letter = m.groups()
        if letter == "%":
            continue
        for star in (width, precision):
            if star and star[0] == "*":
                if len(star) > 1:
                    kinds[int(star[1:-1]) - 1] = "q"
                else:
                    kinds[at] = "q"
                    at += 1
        kind = "d" if letter in "eEfFgGaA" else "q"
        if number:
            kinds[int(number) - 1] = kind
        else:
            kinds[at] = kind
            at += 1
    return "".join(kinds.get(i, "q") for i in range(max(kinds, default=-1) + 1))

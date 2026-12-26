"""Darwin runtime pieces beyond libc: crt globals, dyld image queries, dlsym, the unwinder, mach."""

from __future__ import annotations

import os
import struct
import time

from .libsystem import guest_path, libc

KERN_SUCCESS, KERN_FAILURE = 0, 5
_URC_END_OF_STACK = 5


# ======================================================================= crt globals

def _cell(L, key: str, size: int = 8) -> int:
    if key not in L.data:
        L.data[key] = L.m.alloc_data(size)
    return L.data[key]


@libc("_NSGetArgc")
def _ns_argc(L):
    cell = _cell(L, "ns:argc")
    L.m.write(cell, struct.pack("<i", len(L.m.argv)))
    L.ret(cell)


@libc("_NSGetArgv")
def _ns_argv(L):
    cell = _cell(L, "ns:argv")
    L.m.put_u64(cell, L.data.get("argv_addr", 0))
    L.ret(cell)


@libc("_NSGetEnviron")
def _ns_environ(L):
    L.ret(L.data["_environ"])


@libc("_NSGetProgname")
def _ns_progname(L):
    L.ret(L.data["___progname"])


@libc("_NSGetMachExecuteHeader")
def _ns_header(L):
    img = L.m.images[0]
    L.ret(img.base + L.m.slides[id(img)])


# ======================================================================= dyld

def _image(L, i: int):
    return L.m.images[i] if 0 <= i < len(L.m.images) else None


@libc("_dyld_image_count")
def _dyld_image_count(L):
    L.ret(len(L.m.images))


@libc("_dyld_get_image_header")
def _dyld_get_image_header(L):
    img = _image(L, L.iarg(0))
    L.ret(img.base + L.m.slides[id(img)] if img else 0)


@libc("_dyld_get_image_vmaddr_slide")
def _dyld_get_image_slide(L):
    img = _image(L, L.iarg(0))
    L.ret(L.m.slides[id(img)] if img else 0)


@libc("_dyld_get_image_name")
def _dyld_get_image_name(L):
    img = _image(L, L.iarg(0))
    if img is None:
        return L.ret(0)
    key = "dyld:name:%d" % L.iarg(0)
    if key not in L.data:
        L.data[key] = L.new_cstr(guest_path(img.path))
    L.ret(L.data[key])


@libc("_dyld_register_func_for_add_image", "_dyld_register_func_for_remove_image")
def _dyld_register(L):
    if L.stub_kind == "_dyld_register_func_for_add_image":
        fn = L.arg(0)
        for img in list(L.m.images):
            L.m.call(fn, img.base + L.m.slides[id(img)], L.m.slides[id(img)])


@libc("_dyld_get_shared_cache_range", "_dyld_get_shared_cache_uuid", "dyld_shared_cache_some_image_overridden")
def _dyld_shared_cache(L):
    L.ret(0)


@libc("_dyld_is_memory_immutable")
def _dyld_immutable(L):
    L.ret(0)


@libc("dyld_get_active_platform", "dyld_get_base_platform")
def _dyld_platform(L):
    L.ret(1)  # PLATFORM_MACOS


def _built_for(L, name: str) -> int:
    """The SDK the program was built with, or (min_os, minos) the oldest macOS it runs on: 0x000F0100 is 15.1."""
    oldest, sdk = L.m.images[0].built_for
    return oldest if "min" in name else sdk or oldest


def _dyld_version(name):
    libc(name)(lambda L: L.ret(_built_for(L, name)))


for _name in ("dyld_get_program_sdk_version", "dyld_get_sdk_version", "dyld_get_program_min_os_version", "dyld_get_min_os_version"):
    _dyld_version(_name)

# Apple names the systems of one season together (iOS 17, macOS 14...) by a date; when each macOS came
SEASONS = [(0x0A0F00, 0x07E30901), (0x0A0F01, 0x07E31201), (0x0A0F04, 0x07E40301), (0x0B0000, 0x07E40901), (0x0B0300, 0x07E50301),
           (0x0C0000, 0x07E50901), (0x0C0100, 0x07E51201), (0x0C0300, 0x07E60301), (0x0D0000, 0x07E60901), (0x0D0300, 0x07E62300),
           (0x0E0000, 0x07E70901), (0x0E0200, 0x07E70D01)]


def season(version: int) -> int:
    major, minor = version >> 16, version >> 8 & 0xFF
    if major >= 15:                                       # from here on a year and which of its releases
        return (2024 + (major - 15 if major < 26 else major - 25) << 16) + (minor << 8)
    return max((date for since, date in SEASONS if since <= version), default=0)


def _dyld_at_least(name):
    @libc(name)
    def ask(L):
        platform, wanted = L.arg(0) & 0xFFFFFFFF, L.arg(0) >> 32 & 0xFFFFFFFF
        mine = _built_for(L, name)
        if platform == 0xFFFFFFFF:                        # only Apple's frameworks ask by season, here SwiftUI: what it does for
            L.ret(int(season(max(mine, 0x1A0000)) >= wanted))                        # older programs is not all there
        else:
            L.ret(int(platform == 1 and mine >= wanted))


for _name in ("dyld_program_sdk_at_least", "dyld_program_minos_at_least", "_dyld_program_sdk_at_least"):
    _dyld_at_least(_name)


RTLD_NEXT, RTLD_DEFAULT, RTLD_SELF, RTLD_MAIN_ONLY = -1, -2, -3, -5


@libc("dlopen", "dlopen_preflight")
def _dlopen(L):
    m = L.m
    if not L.arg(0):
        return L.ret(m.image_handle(m.images[0]))  # dlopen(NULL): the main program
    path = L.s(0).decode("utf-8", "replace")
    try:
        # Homebrew's zsh begins with a questionnaire for whoever has no .zshrc; a Mac's own does not
        handle = m.dlopen(path) if "/zsh/newuser." not in path else None
    except Exception as e:  # noqa: BLE001 - a bad file must not kill the program
        handle = None
        L.data["dl:error"] = f"dlopen({path}): {e}".encode()
    if handle is None:
        L.data.setdefault("dl:error", f"dlopen({path}): image not found".encode())
        return L.ret(0)
    if L.stub_kind == "dlopen_preflight":
        return L.ret(1)
    L.ret(handle)


@libc("dlclose")
def _dlclose(L):
    L.ret(0)


@libc("dlerror")
def _dlerror(L):
    msg = L.data.pop("dl:error", None)
    L.ret(L.new_cstr(msg) if msg else 0)


@libc("dlsym")
def _dlsym(L):
    m = L.m
    handle = L.sarg(0)
    name = L.s(1).decode("utf-8", "replace")
    sym = "_" + name
    addr = None
    if handle not in (RTLD_NEXT, RTLD_DEFAULT, RTLD_SELF, RTLD_MAIN_ONLY):
        for img in m.images:
            if m.image_handle(img) == handle:
                if sym in img.symbols:
                    addr = img.symbols[sym] + m.slides[id(img)]
                break
    if addr is None and sym in m.several:
        having, here = m.several[sym], m.return_address()
        caller = next((i for i, img in enumerate(m.images) if img.base + m.slides[id(img)] <= here < img.vm_end + m.slides[id(img)]), -1)
        if handle in (RTLD_NEXT, RTLD_SELF):               # (a library that puts itself before another asks for what comes after it)
            having = [i for i in having if m.images.index(i) >= caller + (handle == RTLD_NEXT)]
        if having:
            addr = having[0].symbols[sym] + m.slides[id(having[0])]
    if addr is None:
        addr = m.exported.get(sym)
    if addr is None:
        addr = L.data_symbol(sym)
    if addr is None:
        addr = m.stub_for(sym) if L.lookup(sym) is not None else 0      # (what there is not is for the program to know)
    if not addr:
        L.data["dl:error"] = b"dlsym(" + name.encode() + b"): symbol not found"
    L.ret(addr)


@libc("dladdr")
def _dladdr(L):
    addr, info = L.arg(0), L.arg(1)
    m = L.m
    for i, img in enumerate(m.images):
        slide = m.slides[id(img)]
        if img.base + slide <= addr < img.vm_end + slide:
            best = (None, 0)
            for name, a in img.symbols.items():
                a += slide
                if a <= addr and a > best[1]:
                    best = (name, a)
            key = "dyld:name:%d" % i
            if key not in L.data:
                L.data[key] = L.new_cstr(guest_path(img.path))
            sname = L.new_cstr(best[0][1:].encode()) if best[0] else 0
            m.write(info, struct.pack("<QQQQ", L.data[key], img.base + slide, sname, best[1]))
            return L.ret(1)
    L.ret(0)


# ======================================================================= unwinder (panics and C++ exceptions)

@libc("_Unwind_RaiseException", "_Unwind_ForcedUnwind", "_Unwind_Resume_or_Rethrow")
def _unwind_raise(L):
    # No unwinder: report "no handler", which makes Rust abort cleanly with its panic message.
    L.ret(_URC_END_OF_STACK)


@libc("_Unwind_Resume")
def _unwind_resume(L):
    from .runtime import GuestExit

    L.flush_all()
    L.err.write(b"maclayer: the program raised an exception, which needs stack unwinding (not supported)\n")
    raise GuestExit(134)


@libc("_Unwind_Backtrace")
def _unwind_backtrace(L):
    L.ret(_URC_END_OF_STACK)


@libc("_Unwind_GetIP", "_Unwind_GetIPInfo", "_Unwind_GetCFA", "_Unwind_GetGR", "_Unwind_GetDataRelBase",
      "_Unwind_GetTextRelBase", "_Unwind_GetRegionStart", "_Unwind_GetLanguageSpecificData",
      "_Unwind_FindEnclosingFunction")
def _unwind_get(L):
    L.ret(0)


@libc("_Unwind_SetGR", "_Unwind_SetIP", "_Unwind_DeleteException", "__register_frame", "__deregister_frame")
def _unwind_set(L):
    pass


# ======================================================================= libc.dylib's system calls

LINUX_FUTEX, LINUX_GETTID, LINUX_GETPID, LINUX_SCHED_YIELD = 98, 178, 172, 124


@libc("__maclayer_syscall")
def _maclayer_syscall(L):
    """System calls made by the bundled C library (Linux aarch64 numbering)."""
    n = L.sarg(0)
    if n == LINUX_FUTEX:
        # Only reached when a lock is contended: let other threads run, then the caller retries.
        L.ret(0)
        L.m.sched.yield_()
        return
    if n in (LINUX_GETTID, LINUX_GETPID):
        return L.ret(L.m.sched.current.tid)
    if n == LINUX_SCHED_YIELD:
        L.ret(0)
        L.m.sched.yield_()
        return
    if L.m.trace:
        import sys

        print(f"[macrun] libc system call {n} is not supported", file=sys.stderr)
    L.ret(-78)  # -ENOSYS


# ======================================================================= mach

@libc("mach_task_self", "mach_host_self", "mach_thread_self", "task_self_trap")
def _mach_self(L):
    L.ret(0x103)


@libc("thread_policy_set", "task_policy_set")
def _mach_ok(L):
    L.ret(KERN_SUCCESS)


@libc("task_info", "thread_info", "host_statistics", "host_statistics64", "host_info", "task_threads",
      "task_get_exception_ports", "task_set_exception_ports", "task_swap_exception_ports", "thread_swap_exception_ports", "thread_get_state")
def _mach_fail(L):
    L.ret(KERN_FAILURE)


@libc("task_get_special_port", "task_get_bootstrap_port")
def _special_port(L):
    L.m.write(L.arg(2 if "special" in L.stub_kind else 1), struct.pack("<I", 0x707))
    L.ret(KERN_SUCCESS)


@libc("task_set_special_port")
def _set_special_port(L):
    L.ret(KERN_SUCCESS)


@libc("host_page_size")
def _host_page_size(L):
    L.m.put_u64(L.arg(1), 0x4000)
    L.ret(KERN_SUCCESS)


@libc("vm_allocate", "mach_vm_allocate")
def _vm_allocate(L):
    L.m.put_u64(L.arg(1), L.m.map_anon(L.arg(2)))
    L.ret(KERN_SUCCESS)


@libc("vm_remap", "mach_vm_remap")
def _vm_remap(L):
    """The same memory at a second address (or a copy of it)."""
    m, size, source, copy = L.m, L.arg(2), L.arg(6), L.arg(7) & 0xFF
    fixed = not L.arg(4) & 1                               # (not VM_FLAGS_ANYWHERE)
    at = struct.unpack("<Q", m.read(L.arg(1), 8))[0] if fixed else m.map_anon(size)
    size = (size + m.PAGE - 1) // m.PAGE * m.PAGE
    if copy:
        m.write(at, m.read(source, size))
    else:
        m.unmap(at, size)
        m.mmap_free = [r for r in m.mmap_free if r != (at, size)]
        m.memory.mirror(at, size, source)
    m.put_u64(L.arg(1), at)
    for i in range(2):
        if m.u64(m.sp + 8 * i):
            m.write(m.u64(m.sp + 8 * i), struct.pack("<i", 3))                  # (readable, writable)
    L.ret(KERN_SUCCESS)


@libc("vm_deallocate", "mach_vm_deallocate")
def _vm_deallocate(L):
    L.m.unmap(L.arg(1), L.arg(2))
    L.ret(KERN_SUCCESS)


@libc("mach_continuous_time", "mach_approximate_time", "mach_continuous_approximate_time")
def _mach_continuous_time(L):
    L.ret(L.m.ticks())


@libc("clock_gettime_nsec_np")
def _clock_gettime_nsec(L):
    L.ret(time.time_ns() if L.iarg(0) == 0 else time.monotonic_ns())


# ======================================================================= malloc zones

def zone(L) -> int:
    """One malloc_zone_t whose function pointers lead back into the Python allocator."""
    z = L.data.get("malloc_zone")
    if z is None:
        m = L.m

        def z_size():
            L.ret(L.alloc_sizes.get(L.arg(1), 0))

        def z_malloc():
            L.ret(L.malloc_(L.arg(1)))

        def z_calloc():
            n = L.arg(1) * L.arg(2)
            p = L.malloc_(n)
            if p:
                m.write(p, bytes(n))
            L.ret(p)

        def z_valloc():
            p = L.malloc_(L.arg(1) + 0x4000)
            L.ret((p + 0x3FFF) & ~0x3FFF)

        def z_free():
            if L.arg(1):
                L.free_(L.arg(1))

        def z_realloc():
            old, size = L.arg(1), L.arg(2)
            p = L.malloc_(size)
            if old and p:
                m.write(p, m.read(old, min(L.alloc_sizes.get(old, 0), size)))
                L.free_(old)
            L.ret(p)

        def z_noop():
            L.ret(0)

        fns = [0, 0] + [m._make_stub(f"<zone {n}>", f) for n, f in (
            ("size", z_size), ("malloc", z_malloc), ("calloc", z_calloc), ("valloc", z_valloc),
            ("free", z_free), ("realloc", z_realloc), ("destroy", z_noop))]
        z = m.alloc_data(8 * 16)
        name = L.new_cstr(b"DefaultMallocZone")
        for i, v in enumerate(fns + [name]):
            m.put_u64(z + 8 * i, v)
        L.data["malloc_zone"] = z
    return z


@libc("malloc_default_zone", "malloc_create_zone", "malloc_zone_from_ptr", "malloc_default_purgeable_zone")
def _malloc_default_zone(L):
    L.ret(zone(L))


@libc("malloc_zone_malloc")
def _malloc_zone_malloc(L):
    L.ret(L.malloc_(L.arg(1)))


@libc("malloc_zone_calloc")
def _malloc_zone_calloc(L):
    n = L.arg(1) * L.arg(2)
    p = L.malloc_(n)
    if p:
        L.m.write(p, bytes(n))
    L.ret(p)


@libc("malloc_zone_realloc")
def _malloc_zone_realloc(L):
    old, size = L.arg(1), L.arg(2)
    p = L.malloc_(size)
    if old and p:
        L.m.write(p, L.m.read(old, min(L.alloc_sizes.get(old, 0), size)))
        L.free_(old)
    L.ret(p)


@libc("malloc_zone_memalign")
def _malloc_zone_memalign(L):
    align, size = L.arg(1), L.arg(2)
    p = L.malloc_(size + align)
    L.ret((p + align - 1) & ~(align - 1))


@libc("malloc_zone_free")
def _malloc_zone_free(L):
    if L.arg(1):
        L.free_(L.arg(1))


@libc("malloc_good_size")
def _malloc_good_size(L):
    L.ret((max(L.arg(0), 1) + 15) & ~15)


@libc("malloc_set_zone_name", "malloc_destroy_zone", "malloc_zone_unregister")
def _malloc_zone_noop(L):
    pass


# ======================================================================= CoreFoundation (the little CLI tools use)
# gettext's libintl asks CoreFoundation for the user's preferred languages; answering "none"
# makes it fall back to the environment (LANG, LC_ALL), as it does on other systems.

@libc("CFPreferencesCopyAppValue", "CFLocaleCopyPreferredLanguages", "CFLocaleCopyCurrent",
      "CFLocaleGetIdentifier", "CFArrayGetValueAtIndex", "CFGetTypeID", "CFStringGetCString",
      "CFArrayGetCount", "CFStringGetLength", "CFBundleGetMainBundle", "CFBundleCopyBundleURL",
      "CFLocaleCopyPreferredLanguages")
def _cf_none(L):
    L.ret(0)


@libc("SCDynamicStoreCopyProxies", "SCDynamicStoreCopyValue",
      "CFNetworkCopySystemProxySettings")
def _sc_none(L):
    L.ret(0)   # no system proxy settings: programs fall back to their environment (http_proxy...)


@libc("CFRelease")
def _cf_release(L):
    pass


@libc("CFRetain")
def _cf_retain(L):
    L.ret(L.arg(0))


@libc("CFStringGetTypeID")
def _cf_string_type(L):
    L.ret(7)


@libc("vm_region_64", "vm_region", "mach_vm_region")
def _vm_region(L):
    L.ret(1)  # KERN_INVALID_ADDRESS: callers fall back to other ways of finding the stack


# ======================================================================= notify(3): system change notifications
# Nothing changes for an emulated command-line run: every check reports "no change".

@libc("notify_register_check", "notify_register_dispatch", "notify_register_signal")
def _notify_register(L):
    L.m.write(L.arg(1 if L.stub_kind == "notify_register_check" else 3 if L.stub_kind ==
                    "notify_register_dispatch" else 2), b"\1\0\0\0")
    L.ret(0)


@libc("notify_check")
def _notify_check(L):
    if L.arg(1):
        L.m.write(L.arg(1), b"\0\0\0\0")
    L.ret(0)


@libc("notify_is_valid_token")
def _notify_valid(L):
    L.ret(1)


@libc("notify_cancel", "notify_post", "notify_set_state", "notify_suspend", "notify_resume")
def _notify_ok(L):
    L.ret(0)


@libc("notify_get_state")
def _notify_get_state(L):
    L.m.put_u64(L.arg(1), 0)
    L.ret(0)


# ======================================================================= logging and misc

@libc("os_signpost_enabled", "os_trace_info_enabled")
def _os_log_enabled(L):
    L.ret(0)


@libc("_os_signpost_emit_with_name_impl",
      "os_release", "os_retain", "_os_activity_initiate", "os_activity_scope_enter", "os_activity_scope_leave",
      "voucher_mach_msg_set")
def _os_log_noop(L):
    pass


@libc("os_signpost_id_generate", "os_signpost_id_make_with_pointer")
def _os_signpost_id(L):
    L.ret(1)


@libc("__cxa_guard_acquire")
def _cxa_guard_acquire(L):
    guard = L.arg(0)
    L.ret(0 if L.m.read(guard, 1) != b"\0" else 1)


@libc("__cxa_guard_release")
def _cxa_guard_release(L):
    L.m.write(L.arg(0), b"\1")


@libc("__cxa_guard_abort", "__cxa_pure_virtual")
def _cxa_guard_abort(L):
    pass


# ======================================================================= C++ runtime support

@libc("_dyld_find_unwind_sections")
def _dyld_find_unwind_sections(L):
    """libunwind asks where the unwind tables of the image containing an address are."""
    m = L.m
    addr, info = L.arg(0), L.arg(1)
    for img in m.images:
        slide = m.slides[id(img)]
        if img.base + slide <= addr < img.vm_end + slide:
            secs = {sect: (a + slide, size) for seg in img.segments for sect, a, size, _o in seg.sections}
            eh, ui = secs.get("__eh_frame", (0, 0)), secs.get("__unwind_info", (0, 0))
            m.write(info, struct.pack("<QQQQQ", img.base + slide, eh[0], eh[1], ui[0], ui[1]))
            return L.ret(1)
    from .exceptions import unwind_section

    found = unwind_section(m, addr)
    if found:
        m.write(info, found)
    L.ret(1 if found else 0)


@libc("__assert_fail")
def _assert_fail(L):
    from .runtime import GuestExit

    L.flush_all()
    L.err.write(b"Assertion failed: %s (%s: %s: %d)\n" % (L.s(0), L.s(1), L.s(3), L.iarg(2)))
    raise GuestExit(134)


@libc("syscall")
def _syscall(L):
    """syscall(n, ...) from code built against musl (Linux numbers); arguments are variadic."""
    n = L.sarg(0)
    if n == 178:   # gettid
        return L.ret(L.m.sched.current.tid)
    if n == 98:    # futex: let other threads run; callers re-check their condition
        L.ret(0)
        L.m.sched.yield_()
        return
    if n == 278:   # getrandom(buf, len, flags)
        buf, size = L.m.u64(L.m.sp), L.m.u64(L.m.sp + 8)
        L.m.write(buf, os.urandom(size))
        return L.ret(size)
    L.set_errno(78)
    L.ret(-1)


@libc("strftime_l")
def _strftime_l(L):
    fn = L.m.exported.get("_strftime")
    L.ret(L.m.call(fn, L.arg(0), L.arg(1), L.arg(2), L.arg(3)) if fn else 0)


def _file(L, fp):
    return L.files.get(fp)


@libc("fputwc", "putwc")
def _fputwc(L):
    ch = L.iarg(0)
    f = _file(L, L.arg(1))
    if f is None or L.write_file(f, chr(ch & 0x1FFFFF).encode("utf-8", "replace")) < 0:
        return L.ret(0xFFFFFFFF)
    L.ret(ch)


@libc("fgetwc", "getwc")
def _fgetwc(L):
    from .libsystem import _read_bytes

    f = _file(L, L.arg(0))
    if f is None:
        return L.ret(0xFFFFFFFF)
    first = _read_bytes(L, f, 1)
    if not first:
        return L.ret(0xFFFFFFFF)
    need = 0 if first[0] < 0x80 else 1 if first[0] < 0xE0 else 2 if first[0] < 0xF0 else 3
    raw = first + (_read_bytes(L, f, need) if need else b"")
    L.ret(ord(raw.decode("utf-8", "replace")[0]))


@libc("ungetwc")
def _ungetwc(L):
    ch = L.iarg(0)
    f = _file(L, L.arg(1))
    if f is None or ch == -1:
        return L.ret(0xFFFFFFFF)
    for b in reversed(chr(ch).encode("utf-8")):
        f.unget.append(b)
    f.eof = False
    L.ret(ch)


# ======================================================================= <libkern/OSAtomic.h>
# Green threads switch only at calls into the host, so a read-modify-write here is atomic.

def _atomic(L, size: int, op) -> None:
    fmt = "<i" if size == 4 else "<q"
    addr = L.arg(1) if op[0] in ("add", "or", "and", "xor") else L.arg(0)
    old = struct.unpack(fmt, L.m.read(addr, size))[0]
    kind = op[0]
    if kind == "inc":
        new = old + 1
    elif kind == "dec":
        new = old - 1
    elif kind == "add":
        amount = L.arg(0) & ((1 << (8 * size)) - 1)
        amount = amount - (1 << (8 * size)) if amount >> (8 * size - 1) else amount
        new = old + amount
    else:
        mask = L.arg(0) & 0xFFFFFFFF
        new = {"or": old | mask, "and": old & mask, "xor": old ^ mask}[kind] if size == 4 else old
    lo = -(1 << (8 * size - 1))
    new = (new - lo) % (1 << (8 * size)) + lo          # wrap around like the hardware
    L.m.write(addr, struct.pack(fmt, new))
    result = old if op[1] else new
    L.ret(result & ((1 << (8 * size)) - 1))


for _bits, _size in (("32", 4), ("64", 8)):
    for _op, _orig in (("Increment", False), ("Decrement", False), ("Add", False)):
        for _barrier in ("", "Barrier"):
            libc(f"OSAtomic{_op}{_bits}{_barrier}")(
                lambda L, s=_size, k=_op.lower()[:3]: _atomic(L, s, (k, False)))
for _op in ("Or", "And", "Xor"):
    for _orig in ("", "Orig"):
        for _barrier in ("", "Barrier"):
            libc(f"OSAtomic{_op}32{_orig}{_barrier}")(lambda L, k=_op.lower(), o=bool(_orig): _atomic(L, 4, (k, o)))


@libc("OSAtomicCompareAndSwap32", "OSAtomicCompareAndSwap32Barrier", "OSAtomicCompareAndSwapInt",
      "OSAtomicCompareAndSwapIntBarrier", "OSAtomicCompareAndSwap64", "OSAtomicCompareAndSwap64Barrier",
      "OSAtomicCompareAndSwapPtr", "OSAtomicCompareAndSwapPtrBarrier", "OSAtomicCompareAndSwapLong",
      "OSAtomicCompareAndSwapLongBarrier")
def _atomic_cas(L):
    size = 4 if ("32" in L.stub_kind or "Int" in L.stub_kind) else 8
    mask = (1 << (8 * size)) - 1
    addr = L.arg(2)
    cur = int.from_bytes(L.m.read(addr, size), "little")
    if cur == L.arg(0) & mask:
        L.m.write(addr, (L.arg(1) & mask).to_bytes(size, "little"))
        return L.ret(1)
    L.ret(0)


@libc("OSAtomicTestAndSet", "OSAtomicTestAndSetBarrier", "OSAtomicTestAndClear", "OSAtomicTestAndClearBarrier")
def _atomic_test_bit(L):
    n, addr = L.arg(0) & 0xFFFFFFFF, L.arg(1)
    byte_addr = addr + (n >> 3)
    bit = 0x80 >> (n & 7)
    b = L.m.read(byte_addr, 1)[0]
    old = 1 if b & bit else 0
    b = (b | bit) if "Set" in L.stub_kind else (b & ~bit & 0xFF)
    L.m.write(byte_addr, bytes([b]))
    L.ret(old)


@libc("OSMemoryBarrier")
def _memory_barrier(L):
    pass


@libc("OSSpinLockLock")
def _spin_lock(L):
    L.m.write(L.arg(0), struct.pack("<i", 1))


@libc("OSSpinLockUnlock")
def _spin_unlock(L):
    L.m.write(L.arg(0), struct.pack("<i", 0))


@libc("OSSpinLockTry")
def _spin_try(L):
    held = struct.unpack("<i", L.m.read(L.arg(0), 4))[0]
    if held:
        return L.ret(0)
    L.m.write(L.arg(0), struct.pack("<i", 1))
    L.ret(1)


# OSAtomicEnqueue / OSAtomicDequeue: a lock-free LIFO list. The OSQueueHead's first word points at
# the newest element; each element links to the next through the pointer at `offset` within it.
@libc("OSAtomicEnqueue")
def _os_enqueue(L):
    head, new, offset = L.arg(0), L.arg(1), L.arg(2)
    L.m.put_u64(new + offset, L.m.u64(head))
    L.m.put_u64(head, new)


@libc("OSAtomicDequeue")
def _os_dequeue(L):
    head, offset = L.arg(0), L.arg(1)
    first = L.m.u64(head)
    if first:
        L.m.put_u64(head, L.m.u64(first + offset))
    L.ret(first)


@libc("mach_error_string")
def _mach_error_string(L):
    code = L.arg(0) & 0xFFFFFFFF
    text = {0: "(os/kern) successful", 1: "(os/kern) invalid address", 2: "(os/kern) protection failure",
            3: "(os/kern) no space available", 4: "(os/kern) invalid argument", 5: "(os/kern) failure"}.get(
        code, f"(os/kern) error {code:#x}")
    cells = L.m.objc.data_cells.setdefault("mach-error-strings", {})
    if text not in cells:
        cells[text] = L.m.objc._cstr(text)
    L.ret(cells[text])

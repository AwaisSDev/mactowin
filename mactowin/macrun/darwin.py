"""Darwin runtime pieces beyond libc: crt globals, dyld image queries, dlsym, the unwinder, mach."""

from __future__ import annotations

import struct
import time
from pathlib import Path

from .libsystem import libc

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
        L.data[key] = L.new_cstr(str(img.path).encode())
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


@libc("dyld_get_program_sdk_version", "dyld_get_sdk_version", "dyld_get_program_min_os_version",
      "dyld_get_min_os_version")
def _dyld_sdk(L):
    L.ret(0x000F0000)  # 15.0


@libc("dyld_program_sdk_at_least", "dyld_program_minos_at_least", "_dyld_program_sdk_at_least")
def _dyld_at_least(L):
    L.ret(1)


@libc("dlopen")
def _dlopen(L):
    L.ret(L.data.setdefault("dl:handle", L.m.alloc_data(16)))


@libc("dlclose")
def _dlclose(L):
    L.ret(0)


@libc("dlerror")
def _dlerror(L):
    msg = L.data.pop("dl:error", None)
    L.ret(L.new_cstr(msg) if msg else 0)


@libc("dlsym")
def _dlsym(L):
    name = L.s(1).decode("utf-8", "replace")
    sym = "_" + name
    m = L.m
    addr = m.exported.get(sym)
    if addr is None:
        addr = L.data_symbol(sym)
    if addr is None:
        addr = m.stub_for(sym) or 0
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
                L.data[key] = L.new_cstr(str(img.path).encode())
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
    L.err.write(b"mactowin: the program raised an exception, which needs stack unwinding (not supported)\n")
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


@libc("__mactowin_syscall")
def _mactowin_syscall(L):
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


@libc("mach_port_deallocate", "mach_port_mod_refs", "thread_policy_set", "task_policy_set")
def _mach_ok(L):
    L.ret(KERN_SUCCESS)


@libc("task_info", "thread_info", "host_statistics", "host_statistics64", "host_info", "task_threads",
      "mach_port_allocate", "task_get_exception_ports", "task_set_exception_ports", "thread_get_state")
def _mach_fail(L):
    L.ret(KERN_FAILURE)


@libc("host_page_size")
def _host_page_size(L):
    L.m.put_u64(L.arg(1), 0x4000)
    L.ret(KERN_SUCCESS)


@libc("vm_allocate", "mach_vm_allocate")
def _vm_allocate(L):
    L.m.put_u64(L.arg(1), L.m.map_anon(L.arg(2)))
    L.ret(KERN_SUCCESS)


@libc("vm_deallocate", "mach_vm_deallocate")
def _vm_deallocate(L):
    L.m.unmap(L.arg(1), L.arg(2))
    L.ret(KERN_SUCCESS)


@libc("mach_continuous_time", "mach_approximate_time", "mach_continuous_approximate_time")
def _mach_continuous_time(L):
    L.ret(time.monotonic_ns())


@libc("clock_gettime_nsec_np")
def _clock_gettime_nsec(L):
    L.ret(time.time_ns() if L.iarg(0) == 0 else time.monotonic_ns())


# ======================================================================= logging and misc

@libc("os_log_type_enabled", "os_signpost_enabled", "os_trace_info_enabled")
def _os_log_enabled(L):
    L.ret(0)


@libc("_os_log_error_impl", "_os_log_debug_impl", "_os_log_fault_impl", "_os_signpost_emit_with_name_impl",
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


@libc("proc_pidpath")
def _proc_pidpath(L):
    p = str(Path(L.m.exe_path).resolve()).encode()[:L.arg(2) - 1]
    L.m.write(L.arg(1), p + b"\0")
    L.ret(len(p))

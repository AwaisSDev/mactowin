"""Metal: a program's GPU calls, run on Vulkan by metal2vulkan.

The Metal objects a program talks to (MTLDevice, MTLBuffer, MTLLibrary, MTLFunction,
MTLComputePipelineState, MTLCommandQueue, MTLCommandBuffer, MTLComputeCommandEncoder) are host
objects here, backed by metal2vulkan's Metal-on-Vulkan runtime through the mactowin_metal library
(tools/macrun-metal). metal2vulkan compiles the program's own shaders (its .metallib: Apple's AIR)
to Vulkan pipelines, on a GPU or on a CPU Vulkan driver.

A buffer's bytes live in the emulator, where the program reads and writes them through -contents.
A commit uploads the bytes of the buffers its encoders bound, runs the work and copies them back:
to the program the GPU has finished when commit returns (waitUntilCompleted returns at once,
completed handlers run during the commit).

Without the library, or without a Vulkan device, MTLCreateSystemDefaultDevice() answers nil, as it
does on a Mac without Metal; programs then take their fallback.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
from pathlib import Path
from typing import Dict, List, Optional

from .foundation import fill_error, new_array, new_string, py_str
from .libsystem import libc
from .objc import Runtime, call_block, host_class, method

for _n in ("_MTLDevice", "_MTLBuffer", "_MTLLibrary", "_MTLFunction", "_MTLComputePipelineState",
           "_MTLCommandQueue", "_MTLCommandBuffer", "_MTLComputeCommandEncoder"):
    host_class(_n, "NSObject")

LIB_NAME = {"win32": "mactowin_metal.dll", "darwin": "libmactowin_metal.dylib"}.get(sys.platform, "libmactowin_metal.so")
_U64, _U32 = ctypes.c_uint64, ctypes.c_uint32


PACKAGED = Path(__file__).resolve().parent / "metal-lib"   # <platform>-<library>.xz and MANIFEST.json


def _platform() -> Optional[str]:
    import platform

    machine = platform.machine().lower()
    if machine not in ("x86_64", "amd64"):
        return None
    return {"win32": "windows-x86_64", "linux": "linux-x86_64"}.get(sys.platform)


def library_path() -> Optional[Path]:
    """MACTOWIN_METAL_LIB, else the packaged library for this platform, unpacked into the cache."""
    env = os.environ.get("MACTOWIN_METAL_LIB")
    if env:
        return Path(env)
    if sys.platform == "win32" and os.environ.get("MACTOWIN_METAL") != "1":
        return None        # the Windows build is still being validated: opt in with MACTOWIN_METAL=1
    plat = _platform()
    manifest_file = PACKAGED / "MANIFEST.json"
    if plat is None or not manifest_file.is_file():
        return None
    import hashlib
    import json
    import lzma

    from ..download import cache_dir

    entry = json.loads(manifest_file.read_text()).get(plat)
    if not entry:
        return None
    target = cache_dir() / "metal" / entry["sha256"][:16] / entry["file"]
    if target.is_file():
        return target
    packed = PACKAGED / f"{plat}-{entry['file']}.xz"
    if not packed.is_file():
        return None
    data = lzma.decompress(packed.read_bytes())
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        sys.stderr.write("[metal] the packaged Metal library is damaged (checksum mismatch)\n")
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".part")
    tmp.write_bytes(data)
    os.replace(tmp, target)
    return target


class Backend:
    """The mactowin_metal library, its functions typed."""

    def __init__(self, path: Path):
        self.lib = ctypes.CDLL(str(path))
        for name in ("m2v_create_device", "m2v_new_buffer", "m2v_new_library", "m2v_new_function",
                     "m2v_new_compute_pipeline", "m2v_new_command_queue", "m2v_command_buffer",
                     "m2v_compute_encoder"):
            getattr(self.lib, name).restype = _U64
        for name in ("m2v_buffer_write", "m2v_buffer_read", "m2v_encoder_set_pipeline", "m2v_encoder_set_buffer",
                     "m2v_encoder_set_bytes", "m2v_encoder_dispatch", "m2v_encoder_end", "m2v_commit", "m2v_wait",
                     "m2v_release", "m2v_library_function_name"):
            getattr(self.lib, name).restype = _U32

    def error(self) -> str:
        buf = ctypes.create_string_buffer(2048)
        self.lib.m2v_last_error(buf, 2048)
        return buf.value.decode("utf-8", "replace")


def vulkan_loader_present() -> bool:
    """Whether the system has a Vulkan loader (GPU drivers install it). Without one, Metal is
    absent, as on a Mac without it; metal2vulkan is not asked."""
    names = {"win32": ["vulkan-1.dll"], "darwin": ["libvulkan.dylib", "libvulkan.1.dylib"]}.get(
        sys.platform, ["libvulkan.so.1", "libvulkan.so"])
    for name in names:
        try:
            ctypes.CDLL(name)
            return True
        except OSError:
            continue
    return False


def backend(R: Runtime) -> Optional[Backend]:
    if "metal_backend" not in R.data_cells:
        path = library_path() if vulkan_loader_present() else None
        b = None
        if path is not None:
            try:
                b = Backend(path)
            except OSError as e:
                sys.stderr.write(f"[metal] cannot load {path}: {e}\n")
        R.data_cells["metal_backend"] = b
    return R.data_cells["metal_backend"]


class DeviceState:
    def __init__(self, handle: int, name: str):
        self.handle, self.name = handle, name


class BufferState:
    def __init__(self, handle: int, guest: int, length: int):
        self.handle, self.guest, self.length = handle, guest, length


class EncoderState:
    def __init__(self, handle: int, command_buffer: int):
        self.handle, self.command_buffer = handle, command_buffer


class CommandBufferState:
    def __init__(self, handle: int):
        self.handle = handle
        self.buffers: Dict[int, BufferState] = {}     # bound by its encoders: synced at commit
        self.handlers: List[int] = []
        self.status = 0                               # MTLCommandBufferStatusNotEnqueued
        self.error = 0


def _check(R: Runtime, ok, what: str) -> bool:
    if not ok:
        sys.stderr.write(f"[metal] {what}: {backend(R).error()}\n")
    return bool(ok)


def _error_out(R: Runtime, ptr: int, message: str) -> None:
    if ptr:
        err = R.alloc(R.host("NSError"))
        fill_error(R, err, new_string(R, "MTLLibraryErrorDomain"), 1, 0)
        R.state.setdefault(("error-message", err), message)
        R.m.put_u64(ptr, err)


# ======================================================================= devices

def default_device(R: Runtime) -> int:
    if "metal_device" in R.data_cells:
        return R.data_cells["metal_device"]
    obj = 0
    b = backend(R)
    if b is not None:
        name = ctypes.create_string_buffer(256)
        handle = b.lib.m2v_create_device(name, 256)
        if handle:
            obj = R.alloc(R.host("_MTLDevice"))
            R.state[obj] = DeviceState(handle, name.value.decode())
        else:
            sys.stderr.write(f"[metal] no Metal device: {b.error()}\n")
    R.data_cells["metal_device"] = obj
    return obj


@libc("MTLCreateSystemDefaultDevice")
def _mtl_default_device(L):
    L.ret(default_device(L.m.objc))


@libc("MTLCopyAllDevices")
def _mtl_all_devices(L):
    R = L.m.objc
    d = default_device(R)
    L.ret(new_array(R, [d] if d else []))


def _dev(R: Runtime, obj: int) -> DeviceState:
    return R.state[obj]


@method("_MTLDevice", "name")
def _device_name(R, obj, sel):
    R.ret(new_string(R, _dev(R, obj).name))


@method("_MTLDevice", "hasUnifiedMemory", "supportsShaderBarycentricCoordinates")
def _device_true(R, obj, sel):
    R.ret(1 if sel == "hasUnifiedMemory" else 0)


@method("_MTLDevice", "supportsFamily:")
def _device_family(R, obj, sel):
    family = R.x(2) & 0xFFFFFFFF
    # Apple 1-7, Common 1-3, Mac 1-2, Metal 3 (5001)
    R.ret(1 if family in (1001, 1002, 1003, 1004, 1005, 1006, 1007, 3001, 3002, 3003, 2001, 2002, 5001) else 0)


@method("_MTLDevice", "recommendedMaxWorkingSetSize", "maxBufferLength")
def _device_sizes(R, obj, sel):
    R.ret(4 << 30 if sel == "recommendedMaxWorkingSetSize" else 1 << 30)


@method("_MTLDevice", "registryID")
def _device_registry(R, obj, sel):
    R.ret(0x100000001)


@method("_MTLDevice", "maxThreadsPerThreadgroup")
def _device_max_threads(R, obj, sel):
    R.m.write(R.x(8), struct.pack("<3Q", 1024, 1024, 1024))   # an MTLSize, returned indirectly


@method("_MTLDevice", "newCommandQueue", "newCommandQueueWithMaxCommandBufferCount:")
def _device_queue(R, obj, sel):
    handle = backend(R).lib.m2v_new_command_queue(_U64(_dev(R, obj).handle))
    if not _check(R, handle, "newCommandQueue"):
        return R.ret(0)
    q = R.alloc(R.host("_MTLCommandQueue"))
    R.state[q] = handle
    R.ret(q)


def _new_buffer(R: Runtime, device: int, length: int, initial: Optional[bytes]) -> int:
    b = backend(R)
    handle = b.lib.m2v_new_buffer(_U64(_dev(R, device).handle), _U64(max(length, 1)))
    if not _check(R, handle, "newBuffer"):
        return 0
    guest = R.m.libc.malloc_(max(length, 16))
    R.m.write(guest, initial if initial is not None else b"\0" * length)
    obj = R.alloc(R.host("_MTLBuffer"))
    R.state[obj] = BufferState(handle, guest, length)
    return obj


@method("_MTLDevice", "newBufferWithLength:options:")
def _device_buffer(R, obj, sel):
    R.ret(_new_buffer(R, obj, R.x(2), None))


@method("_MTLDevice", "newBufferWithBytes:length:options:")
def _device_buffer_bytes(R, obj, sel):
    R.ret(_new_buffer(R, obj, R.x(3), R.m.read(R.x(2), R.x(3))))


def _library_from_bytes(R: Runtime, device: int, data: bytes, error_ptr: int) -> int:
    b = backend(R)
    handle = b.lib.m2v_new_library(_U64(_dev(R, device).handle), data, len(data))
    if not handle:
        message = b.error()
        sys.stderr.write(f"[metal] library: {message}\n")
        _error_out(R, error_ptr, message)
        return 0
    lib = R.alloc(R.host("_MTLLibrary"))
    R.state[lib] = (handle, device)
    return lib


def _data_bytes(R: Runtime, obj: int) -> bytes:
    """The bytes of an NSData or a dispatch_data_t (mactowin keeps both as NSData)."""
    st = R.state.get(obj)
    if isinstance(st, (bytes, bytearray)):
        return bytes(st)
    if R.responds(obj, "bytes") and R.responds(obj, "length"):
        n = R.send(obj, "length")
        return R.m.read(R.send(obj, "bytes"), n) if n else b""
    return b""


@method("_MTLDevice", "newLibraryWithData:error:")
def _device_library_data(R, obj, sel):
    R.ret(_library_from_bytes(R, obj, _data_bytes(R, R.x(2)), R.x(3)))


def _read_host_file(R: Runtime, guest_path: str) -> Optional[bytes]:
    try:
        with open(R.m.map_path(guest_path), "rb") as f:
            return f.read()
    except OSError:
        return None


@method("_MTLDevice", "newLibraryWithFile:error:")
def _device_library_file(R, obj, sel):
    data = _read_host_file(R, py_str(R, R.x(2)))
    if data is None:
        _error_out(R, R.x(3), "file not found")
        return R.ret(0)
    R.ret(_library_from_bytes(R, obj, data, R.x(3)))


@method("_MTLDevice", "newLibraryWithURL:error:")
def _device_library_url(R, obj, sel):
    path = py_str(R, R.send(R.x(2), "path")) if R.x(2) else ""
    data = _read_host_file(R, path)
    if data is None:
        _error_out(R, R.x(3), "file not found")
        return R.ret(0)
    R.ret(_library_from_bytes(R, obj, data, R.x(3)))


@method("_MTLDevice", "newDefaultLibrary", "newDefaultLibraryWithBundle:error:")
def _device_default_library(R, obj, sel):
    from .foundation import bundle_dir

    candidates = []
    b = bundle_dir(R)
    if b:
        candidates.append(Path(b) / "Contents" / "Resources" / "default.metallib")
    candidates.append(Path(str(R.m.exe_path)).parent / "default.metallib")
    for c in candidates:
        if c.is_file():
            return R.ret(_library_from_bytes(R, obj, c.read_bytes(), R.x(3) if sel.endswith("error:") else 0))
    R.ret(0)


@method("_MTLDevice", "newComputePipelineStateWithFunction:error:")
def _device_compute_pipeline(R, obj, sel):
    fn = R.state.get(R.x(2))
    b = backend(R)
    mt, width = ctypes.c_uint32(), ctypes.c_uint32()
    handle = b.lib.m2v_new_compute_pipeline(_U64(_dev(R, obj).handle), _U64(fn[0] if fn else 0),
                                            ctypes.byref(mt), ctypes.byref(width)) if fn else 0
    if not handle:
        message = b.error()
        sys.stderr.write(f"[metal] compute pipeline: {message}\n")
        _error_out(R, R.x(3), message)
        return R.ret(0)
    pso = R.alloc(R.host("_MTLComputePipelineState"))
    R.state[pso] = (handle, mt.value, width.value)
    R.ret(pso)


# ======================================================================= buffers, libraries, functions

@method("_MTLBuffer", "contents")
def _buffer_contents(R, obj, sel):
    R.ret(R.state[obj].guest)


@method("_MTLBuffer", "length", "allocatedSize")
def _buffer_length(R, obj, sel):
    R.ret(R.state[obj].length)


@method("_MTLBuffer", "didModifyRange:", "setLabel:", "setPurgeableState:")
def _buffer_noop(R, obj, sel):
    R.ret(0)


@method("_MTLBuffer", "storageMode")
def _buffer_storage(R, obj, sel):
    R.ret(0)   # MTLStorageModeShared


@method("_MTLLibrary", "newFunctionWithName:")
def _library_function(R, obj, sel):
    handle, _device = R.state[obj]
    name = py_str(R, R.x(2))
    fn = backend(R).lib.m2v_new_function(_U64(handle), name.encode())
    if not fn:
        return R.ret(0)                       # Metal answers nil for a name the library lacks
    f = R.alloc(R.host("_MTLFunction"))
    R.state[f] = (fn, name)
    R.ret(f)


@method("_MTLLibrary", "functionNames")
def _library_names(R, obj, sel):
    handle, _device = R.state[obj]
    lib = backend(R).lib
    buf = ctypes.create_string_buffer(512)
    n = lib.m2v_library_function_name(_U64(handle), 0, buf, 512)
    names = []
    for i in range(n):
        lib.m2v_library_function_name(_U64(handle), i, buf, 512)
        names.append(new_string(R, buf.value.decode()))
    R.ret(new_array(R, names))


@method("_MTLLibrary", "device")
def _library_device(R, obj, sel):
    R.ret(R.state[obj][1])


@method("_MTLFunction", "name")
def _function_name(R, obj, sel):
    R.ret(new_string(R, R.state[obj][1]))


@method("_MTLComputePipelineState", "maxTotalThreadsPerThreadgroup")
def _pso_max(R, obj, sel):
    R.ret(R.state[obj][1])


@method("_MTLComputePipelineState", "threadExecutionWidth")
def _pso_width(R, obj, sel):
    R.ret(R.state[obj][2])


# ======================================================================= queues, command buffers, encoders

@method("_MTLCommandQueue", "commandBuffer", "commandBufferWithUnretainedReferences")
def _queue_command_buffer(R, obj, sel):
    handle = backend(R).lib.m2v_command_buffer(_U64(R.state[obj]))
    if not _check(R, handle, "commandBuffer"):
        return R.ret(0)
    cb = R.alloc(R.host("_MTLCommandBuffer"))
    R.state[cb] = CommandBufferState(handle)
    R.ret(cb)


@method("_MTLCommandBuffer", "computeCommandEncoder", "computeCommandEncoderWithDispatchType:")
def _cb_compute_encoder(R, obj, sel):
    st: CommandBufferState = R.state[obj]
    concurrent = 1 if sel.endswith("Type:") and R.x(2) == 1 else 0
    handle = backend(R).lib.m2v_compute_encoder(_U64(st.handle), concurrent)
    if not _check(R, handle, "computeCommandEncoder"):
        return R.ret(0)
    enc = R.alloc(R.host("_MTLComputeCommandEncoder"))
    R.state[enc] = EncoderState(handle, obj)
    R.ret(enc)


@method("_MTLCommandBuffer", "commit")
def _cb_commit(R, obj, sel):
    st: CommandBufferState = R.state[obj]
    lib = backend(R).lib
    for b in st.buffers.values():                         # the program's bytes to the GPU
        data = R.m.read(b.guest, b.length)
        lib.m2v_buffer_write(_U64(b.handle), _U64(0), data, _U64(b.length))
    st.status = 2                                          # committed
    ok = lib.m2v_commit(_U64(st.handle)) and lib.m2v_wait(_U64(st.handle))
    if not ok:
        sys.stderr.write(f"[metal] command buffer failed: {backend(R).error()}\n")
        st.status = 5                                      # MTLCommandBufferStatusError
    else:
        for b in st.buffers.values():                     # and the GPU's results back
            out = ctypes.create_string_buffer(b.length)
            lib.m2v_buffer_read(_U64(b.handle), _U64(0), out, _U64(b.length))
            R.m.write(b.guest, out.raw)
        st.status = 4                                      # MTLCommandBufferStatusCompleted
    for block in st.handlers:
        call_block(R, block, obj)


@method("_MTLCommandBuffer", "waitUntilCompleted", "waitUntilScheduled", "enqueue", "setLabel:",
        "presentDrawable:", "encodeSignalEvent:value:", "encodeWaitForEvent:value:")
def _cb_noop(R, obj, sel):
    R.ret(0)


@method("_MTLCommandBuffer", "addCompletedHandler:", "addScheduledHandler:")
def _cb_handler(R, obj, sel):
    st: CommandBufferState = R.state[obj]
    if sel == "addCompletedHandler:" and R.x(2):
        if st.status in (4, 5):
            call_block(R, R.x(2), obj)
        else:
            st.handlers.append(R.send(R.x(2), "copy") or R.x(2))


@method("_MTLCommandBuffer", "status")
def _cb_status(R, obj, sel):
    R.ret(R.state[obj].status)


@method("_MTLCommandBuffer", "error")
def _cb_error(R, obj, sel):
    R.ret(R.state[obj].error)


def _enc(R: Runtime, obj: int) -> EncoderState:
    return R.state[obj]


@method("_MTLComputeCommandEncoder", "setComputePipelineState:")
def _enc_set_pso(R, obj, sel):
    pso = R.state.get(R.x(2))
    if pso:
        _check(R, backend(R).lib.m2v_encoder_set_pipeline(_U64(_enc(R, obj).handle), _U64(pso[0])), "setComputePipelineState")


@method("_MTLComputeCommandEncoder", "setBuffer:offset:atIndex:")
def _enc_set_buffer(R, obj, sel):
    e = _enc(R, obj)
    buf = R.state.get(R.x(2)) if R.x(2) else None
    if buf is not None:
        R.state[e.command_buffer].buffers[R.x(2)] = buf
    _check(R, backend(R).lib.m2v_encoder_set_buffer(_U64(e.handle), _U64(buf.handle if buf else 0), _U64(R.x(3)),
                                                    _U32(R.x(4) & 0xFFFFFFFF)), "setBuffer")


@method("_MTLComputeCommandEncoder", "setBuffers:offsets:withRange:")
def _enc_set_buffers(R, obj, sel):
    loc, n = R.x(4), R.x(5)
    for i in range(n):
        buf = R.m.u64(R.x(2) + 8 * i)
        off = R.m.u64(R.x(3) + 8 * i)
        R.send(obj, "setBuffer:offset:atIndex:", buf, off, loc + i)


@method("_MTLComputeCommandEncoder", "setBytes:length:atIndex:")
def _enc_set_bytes(R, obj, sel):
    data = R.m.read(R.x(2), R.x(3))
    _check(R, backend(R).lib.m2v_encoder_set_bytes(_U64(_enc(R, obj).handle), data, len(data),
                                                   _U32(R.x(4) & 0xFFFFFFFF)), "setBytes")


def _size(R: Runtime, ptr: int):
    return [min(v, 0xFFFFFFFF) for v in struct.unpack("<3Q", R.m.read(ptr, 24))]


@method("_MTLComputeCommandEncoder", "dispatchThreads:threadsPerThreadgroup:",
        "dispatchThreadgroups:threadsPerThreadgroup:")
def _enc_dispatch(R, obj, sel):
    # two MTLSize arguments (24 bytes each: passed by reference)
    grid, group = _size(R, R.x(2)), _size(R, R.x(3))
    threads = 1 if sel.startswith("dispatchThreads:") else 0
    _check(R, backend(R).lib.m2v_encoder_dispatch(_U64(_enc(R, obj).handle), threads, *grid, *group), sel)


@method("_MTLComputeCommandEncoder", "endEncoding")
def _enc_end(R, obj, sel):
    backend(R).lib.m2v_encoder_end(_U64(_enc(R, obj).handle))


@method("_MTLComputeCommandEncoder", "setLabel:", "pushDebugGroup:", "popDebugGroup", "insertDebugSignpost:",
        "memoryBarrierWithScope:", "useResource:usage:", "useResources:count:usage:")
def _enc_noop(R, obj, sel):
    pass

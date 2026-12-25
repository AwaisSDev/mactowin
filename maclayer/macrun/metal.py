"""Metal: a program's GPU calls, run on Vulkan by metal2vulkan.

The Metal objects a program talks to (MTLDevice, MTLBuffer, MTLTexture, MTLLibrary, MTLFunction, the pipeline
states, MTLCommandQueue, MTLCommandBuffer and its encoders) are host objects here, backed by metal2vulkan's
Metal-on-Vulkan runtime through the maclayer_metal library (tools/macrun-metal). metal2vulkan compiles the
program's own shaders (its .metallib: Apple's AIR) to Vulkan pipelines, on a GPU or on a CPU Vulkan driver.
This module has the device, resources, compute and copies; metal_draw.py drawing; metalkit.py what shows it.

A shared buffer's bytes live in the emulator, where the program reads and writes them through -contents.
A commit uploads the bytes of the buffers its encoders bound, runs the work and copies back those it may have
written: to the program the GPU has finished when commit returns. Completed handlers run on another thread, or
during waitUntilCompleted. A private buffer's bytes are the GPU's alone.

Without the library, or without a Vulkan device, MTLCreateSystemDefaultDevice() answers nil, as it
does on a Mac without Metal; programs then take their fallback.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .foundation import fill_error, new_array, new_string, py_str
from .libsystem import libc
from .objc import Runtime, call_block, classmethod_, host_class, method

for _n in ("_MTLDevice", "_MTLBuffer", "_MTLLibrary", "_MTLFunction", "_MTLComputePipelineState",
           "_MTLCommandQueue", "_MTLCommandBuffer", "_MTLComputeCommandEncoder", "_MTLTexture", "_MTLBlitCommandEncoder",
           "_MTLSamplerState", "_MTLDepthStencilState", "_MTLRenderPipelineState", "_MTLRenderCommandEncoder", "_MTLHeap",
           "_MTLFence", "_MTLSharedEvent", "MTLTextureDescriptor", "MTLSamplerDescriptor", "MTLFunctionConstantValues",
           "MTLCompileOptions", "MTLHeapDescriptor", "MTLSharedEventListener", "MTLCaptureManager", "MTLCaptureDescriptor",
           "_MTLCaptureScope", "MTLComputePipelineDescriptor", "MTLCommandBufferDescriptor", "MTLCommandQueueDescriptor",
           "MTLFunctionDescriptor", "_MTLFunctionConstant", "MTLResourceStatePassDescriptor", "MTLBlitPassDescriptor",
           "MTLComputePassDescriptor", "MTLPipelineBufferDescriptor"):
    host_class(_n, "NSObject")

LIB_NAME = {"win32": "maclayer_metal.dll", "darwin": "libmaclayer_metal.dylib"}.get(sys.platform, "libmaclayer_metal.so")
_U64, _U32 = ctypes.c_uint64, ctypes.c_uint32


PACKAGED = Path(__file__).resolve().parent / "metal-lib"   # <platform>-<library>.xz and MANIFEST.json


def _platform() -> Optional[str]:
    import platform

    machine = platform.machine().lower()
    if machine not in ("x86_64", "amd64"):
        return None
    return {"win32": "windows-x86_64", "linux": "linux-x86_64"}.get(sys.platform)


def library_path() -> Optional[Path]:
    """MACLAYER_METAL_LIB, else the packaged library for this platform, unpacked into the cache."""
    env = os.environ.get("MACLAYER_METAL_LIB")
    if env:
        return Path(env)
    if os.environ.get("MACLAYER_METAL") == "0":
        return None
    if sys.platform == "win32" and os.environ.get("MACLAYER_METAL") != "1":
        return None        # the Windows build is still being validated: opt in with MACLAYER_METAL=1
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
    """The maclayer_metal library, its functions typed."""

    def __init__(self, path: Path):
        self.lib = ctypes.CDLL(str(path))
        for name in ("m2v_create_device", "m2v_new_buffer", "m2v_new_library", "m2v_new_function",
                     "m2v_new_compute_pipeline", "m2v_new_command_queue", "m2v_command_buffer",
                     "m2v_compute_encoder", "m2v_new_texture", "m2v_buffer_texture", "m2v_texture_view", "m2v_resource_id",
                     "m2v_new_sampler", "m2v_new_depth_stencil", "m2v_new_render_pipeline", "m2v_render_encoder",
                     "m2v_blit_encoder", "m2v_specialize_function", "m2v_buffer_address"):
            getattr(self.lib, name).restype = _U64
        for name in ("m2v_buffer_write", "m2v_buffer_read", "m2v_encoder_set_pipeline", "m2v_encoder_set_buffer",
                     "m2v_encoder_set_bytes", "m2v_encoder_dispatch", "m2v_encoder_end", "m2v_commit", "m2v_wait",
                     "m2v_release", "m2v_library_function_name", "m2v_texture_write", "m2v_texture_read", "m2v_render_op",
                     "m2v_draw_end", "m2v_blit_op", "m2v_compute_op", "m2v_writes_buffer"):
            getattr(self.lib, name).restype = _U32

    def words(self, fn: str, handles, args, *rest):
        """Calls a function with handles, then an array of 64-bit words (floating-point ones as an f64's bits)."""
        packed = [struct.unpack("<Q", struct.pack("<d", a))[0] if isinstance(a, float) else int(a) & 0xFFFFFFFFFFFFFFFF for a in args]
        return getattr(self.lib, fn)(*(_U64(h) if isinstance(h, int) else h for h in handles),
                                     (_U64 * len(packed))(*packed), ctypes.c_size_t(len(packed)), *rest)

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
    def __init__(self, handle: int, guest: int, length: int, private: bool = False):
        self.handle, self.guest, self.length, self.private = handle, guest, length, private


class TextureState:
    def __init__(self, handle: int, props: dict, device: int, parent: int = 0, buffer: int = 0):
        self.handle, self.props, self.device, self.parent, self.buffer = handle, props, device, parent, buffer
        self.surface = 0                                   # the IOSurface it was made of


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
        self.queue = 0
        self.present: List = []                       # what shows a drawable once the work is done
        self.scheduled: List[int] = []
        self.signals: List = []                       # (shared event, value)
        self.start = self.end = 0.0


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


_LIMITS = {"maxThreadgroupMemoryLength": 32768, "maxArgumentBufferSamplerCount": 1024, "argumentBuffersSupport": 1,
           "readWriteTextureSupport": 2, "currentAllocatedSize": 0, "location": 0, "locationNumber": 0, "maxTransferRate": 0,
           "peerGroupID": 0, "peerIndex": 0, "peerCount": 0, "maximumConcurrentCompilationTaskCount": 2, "sparseTileSizeInBytes": 16384,
           "isLowPower": 0, "isHeadless": 0, "isRemovable": 0, "isDepth24Stencil8PixelFormatSupported": 0,
           "areRasterOrderGroupsSupported": 0, "areProgrammableSamplePositionsSupported": 0, "areBarycentricCoordsSupported": 0,
           "supports32BitFloatFiltering": 1, "supports32BitMSAA": 1, "supportsQueryTextureLOD": 0, "supportsBCTextureCompression": 1,
           "supportsPullModelInterpolation": 0, "supportsDynamicLibraries": 0, "supportsRenderDynamicLibraries": 0,
           "supportsRaytracing": 0, "supportsRaytracingFromRender": 0, "supportsFunctionPointers": 0,
           "supportsFunctionPointersFromRender": 0, "supportsPrimitiveMotionBlur": 0, "shouldMaximizeConcurrentCompilation": 0,
           "supportsShaderBarycentricCoordinates": 0, "counterSets": 0}


@method("_MTLDevice", *_LIMITS)
def _device_limit(R, obj, sel):
    R.ret(_LIMITS[sel])


@method("_MTLDevice", "supportsTextureSampleCount:", "supportsFeatureSet:", "supportsRasterizationRateMapWithLayerCount:",
        "supportsVertexAmplificationCount:", "supportsCounterSampling:", "setShouldMaximizeConcurrentCompilation:")
def _device_supports(R, obj, sel):
    if sel == "supportsTextureSampleCount:":
        return R.ret(int(R.x(2) in (1, 2, 4)))
    # macOS_GPUFamily1_v1 to v4, ReadWriteTextureTier2, macOS_GPUFamily2_v1
    R.ret(int(sel == "supportsFeatureSet:" and R.x(2) in (10000, 10001, 10002, 10003, 10004, 10005)))


@method("_MTLDevice", "minimumLinearTextureAlignmentForPixelFormat:", "minimumTextureBufferAlignmentForPixelFormat:")
def _device_alignment(R, obj, sel):
    R.ret(256)


@method("_MTLDevice", "heapBufferSizeAndAlignWithLength:options:", "heapTextureSizeAndAlignWithDescriptor:")
def _device_heap_size(R, obj, sel):
    n = R.x(2)
    if sel.startswith("heapTexture"):
        d = props(R, n)
        n = size_of(d["pixelFormat"], d["width"], d["height"]) * max(1, d["depth"]) * max(1, d["arrayLength"]) * 4 // 3
    R.ret((n + 255) & ~255)
    R.m.set_x(1, 256)


@method("_MTLDevice", "sampleTimestamps:gpuTimestamp:")
def _device_timestamps(R, obj, sel):
    import time

    for at in (R.x(2), R.x(3)):
        if at:
            R.m.put_u64(at, time.monotonic_ns())


@method("_MTLDevice", "newCommandQueue", "newCommandQueueWithMaxCommandBufferCount:")
def _device_queue(R, obj, sel):
    handle = backend(R).lib.m2v_new_command_queue(_U64(_dev(R, obj).handle))
    if not _check(R, handle, "newCommandQueue"):
        return R.ret(0)
    q = R.alloc(R.host("_MTLCommandQueue"))
    R.state[q] = handle
    R.state[("device", q)] = obj
    R.ret(q)


def _new_buffer(R: Runtime, device: int, length: int, initial: Optional[bytes], options: int = 0, guest: int = 0) -> int:
    b = backend(R)
    handle = b.lib.m2v_new_buffer(_U64(_dev(R, device).handle), _U64(max(length, 1)))
    if not _check(R, handle, "newBuffer"):
        return 0
    private = options >> 4 & 15 in (2, 3)                  # MTLResourceStorageModePrivate, ...Memoryless
    if not guest:
        guest = 0 if private and initial is None else R.m.libc.malloc_(max(length, 16))
        if guest:
            R.m.write(guest, initial if initial is not None else b"\0" * length)
    obj = R.alloc(R.host("_MTLBuffer"))
    R.state[obj] = BufferState(handle, guest, length, private)
    R.state[("device", obj)] = device
    return obj


@method("_MTLDevice", "newBufferWithLength:options:")
def _device_buffer(R, obj, sel):
    R.ret(_new_buffer(R, obj, R.x(2), None, R.x(3)))


@method("_MTLDevice", "newBufferWithBytesNoCopy:length:options:deallocator:")
def _device_buffer_over(R, obj, sel):
    R.ret(_new_buffer(R, obj, R.x(3), None, R.x(4), R.x(2)))


@method("_MTLDevice", "newBufferWithBytes:length:options:")
def _device_buffer_bytes(R, obj, sel):
    R.ret(_new_buffer(R, obj, R.x(3), R.m.read(R.x(2), R.x(3)), R.x(4)))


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
    """The bytes of an NSData or a dispatch_data_t (maclayer keeps both as NSData)."""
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


def answer_made(R: Runtime, sel: str, made: Callable[[int], int]) -> None:
    """new...error: and new...completionHandler:. made(error cell) makes the object."""
    if not sel.endswith("completionHandler:"):
        return R.ret(made(R.x(1 + sel.count(":"))))
    cell, block = R.m.alloc_data(8), R.x(1 + sel.count(":"))
    R.m.put_u64(cell, 0)
    obj = made(cell)
    fields = (0, R.m.u64(cell)) if "WithFunction:options" in sel or "Descriptor:options" in sel else (R.m.u64(cell),)
    call_block(R, block, obj, *fields)                     # (object, reflection, error) or (object, error)


@method("_MTLDevice", "newComputePipelineStateWithFunction:error:", "newComputePipelineStateWithFunction:completionHandler:",
        "newComputePipelineStateWithFunction:options:completionHandler:",
        "newComputePipelineStateWithFunction:options:reflection:error:",
        "newComputePipelineStateWithDescriptor:options:completionHandler:",
        "newComputePipelineStateWithDescriptor:options:reflection:error:")
def _device_compute_pipeline(R, obj, sel):
    function = props(R, R.x(2)).get("computeFunction", 0) if "Descriptor" in sel else R.x(2)

    def made(error):
        fn = R.state.get(function)
        b = backend(R)
        mt, width = ctypes.c_uint32(), ctypes.c_uint32()
        handle = b.lib.m2v_new_compute_pipeline(_U64(_dev(R, obj).handle), _U64(fn[0] if fn else 0),
                                                ctypes.byref(mt), ctypes.byref(width)) if fn else 0
        if not handle:
            message = b.error() if fn else "no function"
            sys.stderr.write(f"[metal] compute pipeline: {message}\n")
            _error_out(R, error, message)
            return 0
        pso = R.alloc(R.host("_MTLComputePipelineState"))
        R.state[pso] = (handle, mt.value, width.value)
        R.state[("device", pso)] = obj
        return pso
    answer_made(R, sel, made)


@method("_MTLDevice", "newLibraryWithSource:options:error:", "newLibraryWithSource:options:completionHandler:")
def _device_library_source(R, obj, sel):
    def made(error):
        message = "maclayer has no compiler for Metal's language: only compiled shaders (.metallib) run"
        sys.stderr.write(f"[metal] newLibraryWithSource: {message}\n")
        _error_out(R, error, message)
        return 0
    answer_made(R, sel, made)


# ======================================================================= buffers, libraries, functions

@method("_MTLBuffer", "contents")
def _buffer_contents(R, obj, sel):
    R.ret(R.state[obj].guest)


@method("_MTLBuffer", "length", "allocatedSize")
def _buffer_length(R, obj, sel):
    R.ret(R.state[obj].length)


@method("_MTLBuffer", "didModifyRange:", "addDebugMarker:range:", "removeAllDebugMarkers")
def _buffer_noop(R, obj, sel):
    R.ret(0)


@method("_MTLBuffer", "storageMode")
def _buffer_storage(R, obj, sel):
    R.ret(2 if R.state[obj].private else 0)               # MTLStorageModePrivate, ...Shared


@method("_MTLBuffer", "gpuAddress")
def _buffer_address(R, obj, sel):
    R.ret(backend(R).lib.m2v_buffer_address(_U64(R.state[obj].handle)))


for _n in ("_MTLBuffer", "_MTLTexture", "_MTLHeap"):
    @method(_n, "setPurgeableState:")
    def _resource_purgeable(R, obj, sel):
        R.ret(2)                                           # MTLPurgeableStateNonVolatile, before and after

    @method(_n, "makeAliasable", "isAliasable", "heap", "heapOffset", "cpuCacheMode", "hazardTrackingMode", "resourceOptions")
    def _resource_zero(R, obj, sel):
        R.ret(1 if sel == "hazardTrackingMode" else 0)


@method("_MTLLibrary", "newFunctionWithName:")
def _library_function(R, obj, sel):
    handle, _device = R.state[obj]
    name = py_str(R, R.x(2))
    fn = backend(R).lib.m2v_new_function(_U64(handle), name.encode())
    if not fn:
        return R.ret(0)                       # Metal answers nil for a name the library lacks
    f = R.alloc(R.host("_MTLFunction"))
    R.state[f] = (fn, name)
    R.state[("device", f)] = _device
    R.ret(f)


@method("_MTLLibrary", "newFunctionWithName:constantValues:error:", "newFunctionWithName:constantValues:completionHandler:",
        "newFunctionWithDescriptor:error:", "newFunctionWithDescriptor:completionHandler:")
def _library_function_with(R, obj, sel):
    handle, device = R.state[obj]
    name, values = R.x(2), R.x(3)
    if "Descriptor" in sel:
        d = props(R, R.x(2))
        name, values = d["name"], d["constantValues"]
    name = py_str(R, name)

    def made(error):
        lib = backend(R).lib
        plain = lib.m2v_new_function(_U64(handle), name.encode())
        if not plain:
            _error_out(R, error, f"no function named {name}")
            return 0
        packed = b"".join(struct.pack("<4I", kind, index, len(data), len(key)) + data + key
                          for (index, key), (kind, data) in (R.state.get(("constants", values), {}) if values else {}).items())
        fn = lib.m2v_specialize_function(_U64(plain), packed, ctypes.c_size_t(len(packed)))
        lib.m2v_release(_U64(plain))
        if not fn:
            _error_out(R, error, backend(R).error())
            return 0
        f = R.alloc(R.host("_MTLFunction"))
        R.state[f] = (fn, name)
        R.state[("device", f)] = device
        return f
    answer_made(R, sel, made)


# MTLDataType -> bytes: a scalar's size and how many there are in a vector (what constants can be)
_SCALARS = {**{3 + i: (4, i + 1) for i in range(4)}, **{16 + i: (2, i + 1) for i in range(4)},       # float, half
            **{29 + i: (4, i + 1) for i in range(4)}, **{33 + i: (4, i + 1) for i in range(4)},      # int, uint
            **{37 + i: (2, i + 1) for i in range(4)}, **{41 + i: (2, i + 1) for i in range(4)},      # short, ushort
            **{45 + i: (1, i + 1) for i in range(4)}, **{49 + i: (1, i + 1) for i in range(4)},      # char, uchar
            **{53 + i: (1, i + 1) for i in range(4)}, **{81 + i: (8, i + 1) for i in range(4)},      # bool, long
            **{85 + i: (8, i + 1) for i in range(4)}}


@method("MTLFunctionConstantValues", "setConstantValue:type:atIndex:", "setConstantValue:type:withName:",
        "setConstantValues:type:withRange:")
def _constants_set(R, obj, sel):
    known, kind = R.state.setdefault(("constants", obj), {}), R.x(3)
    size, n = _SCALARS.get(kind, (4, 1))
    whole = size * (4 if n == 3 else n)
    if sel.endswith("Name:"):
        known[(0xFFFFFFFF, py_str(R, R.x(4)).encode())] = (kind, R.m.read(R.x(2), size * n))
        return
    for i in range(R.x(5) if sel.endswith("Range:") else 1):
        known[(R.x(4) + i, b"")] = (kind, R.m.read(R.x(2) + whole * i, size * n))


@method("MTLFunctionConstantValues", "reset")
def _constants_reset(R, obj, sel):
    R.state.pop(("constants", obj), None)


@method("MTLFunctionConstantValues", "copy", "copyWithZone:")
def _constants_copy(R, obj, sel):
    new = R.alloc(R.by_name["MTLFunctionConstantValues"])
    R.state[("constants", new)] = dict(R.state.get(("constants", obj), {}))
    R.ret(new)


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


@method("_MTLLibrary", "type", "installName")
def _library_zero(R, obj, sel):
    R.ret(0)


@method("_MTLFunction", "functionConstantsDictionary", "vertexAttributes", "stageInputAttributes")
def _function_no_reflection(R, obj, sel):
    R.ret(R.send(R.host("NSDictionary").addr, "dictionary") if sel.startswith("function") else 0)


@method("_MTLFunction", "name")
def _function_name(R, obj, sel):
    R.ret(new_string(R, R.state[obj][1]))


@method("_MTLComputePipelineState", "maxTotalThreadsPerThreadgroup")
def _pso_max(R, obj, sel):
    R.ret(R.state[obj][1])


@method("_MTLComputePipelineState", "threadExecutionWidth")
def _pso_width(R, obj, sel):
    R.ret(R.state[obj][2])


# ======================================================================= properties of descriptors

DESCRIPTORS: Dict[str, dict] = {}                          # class -> {property: (kind, default)} (see coreanimation.LAYER)


def props(R: Runtime, obj: int) -> dict:
    """What a descriptor says, the defaults where it says nothing."""
    st = R.state.get(("descriptor", obj))
    if st is None:
        c = R.class_of(obj)
        while c is not None and c.name not in DESCRIPTORS:
            c = c.superclass
        table = DESCRIPTORS[c.name] if c else {}
        st = R.state[("descriptor", obj)] = {k: v for k, (_kind, v) in table.items()}
    return st


def describe(cls: str, **table) -> None:
    """A class whose objects just hold values. A kind of "+Name" is an object of that class, there from the start;
    "[Name" an array of them, each there once asked for."""
    from .coreanimation import answer, argument

    DESCRIPTORS[cls] = table
    for name, (kind, _default) in table.items():
        cap = name[0].upper() + name[1:]

        def get(R, obj, sel, name=name, kind=kind):
            st = props(R, obj)
            if kind[0] in "+[" and not st[name]:
                st[name] = new_array_of(R, kind[1:]) if kind[0] == "[" else R.send(R.send(R.host(kind[1:]).addr, "alloc"), "init")
            if kind == "I":
                return R.ret(st[name])
            answer(R, "@" if kind[0] in "+[" else kind, st[name])

        def set_(R, obj, sel, name=name, kind=kind):
            props(R, obj)[name] = R.x(2) if kind[0] in "+[I" else argument(R, kind)
        method(cls, name, *(["is" + cap] if kind == "b" else []))(get)
        method(cls, f"set{cap}:")(set_)

    @method(cls, "copy", "copyWithZone:", "mutableCopy")
    def _copy(R, obj, sel):
        new = R.send(R.send(R.class_of(obj).addr, "alloc"), "init")
        R.state[("descriptor", new)] = copied(R, props(R, obj), table)
        R.ret(new)

    @method(cls, "reset")
    def _reset(R, obj, sel):
        R.state.pop(("descriptor", obj), None)

    @method(cls, "isEqual:")
    def _equal(R, obj, sel):
        R.ret(int(obj == R.x(2) or bool(R.x(2)) and R.class_of(R.x(2)) is R.class_of(obj) and props(R, obj) == props(R, R.x(2))))


def copied(R: Runtime, st: dict, table: dict) -> dict:
    out = dict(st)
    for name, (kind, _default) in table.items():
        if kind[0] == "+" and out.get(name):
            out[name] = R.send(out[name], "copy")
        elif kind[0] == "[" and out.get(name):
            new = new_array_of(R, kind[1:])
            R.state[("items", new)] = {i: R.send(o, "copy") for i, o in items(R, out[name]).items()}
            out[name] = new
    return out


host_class("_MTLDescriptorArray", "NSObject")


def new_array_of(R: Runtime, cls: str) -> int:
    obj = R.alloc(R.host("_MTLDescriptorArray"))
    R.state[("items-class", obj)] = cls
    return obj


def items(R: Runtime, array: int) -> Dict[int, int]:
    """The objects of such an array that someone asked for or set, by index."""
    return R.state.setdefault(("items", array), {}) if array else {}


@method("_MTLDescriptorArray", "objectAtIndexedSubscript:")
def _array_get(R, obj, sel):
    held, i = items(R, obj), R.x(2)
    if i not in held:
        held[i] = R.send(R.send(R.host(R.state[("items-class", obj)]).addr, "alloc"), "init")
    R.ret(held[i])


@method("_MTLDescriptorArray", "setObject:atIndexedSubscript:")
def _array_set(R, obj, sel):
    if R.x(2):
        items(R, obj)[R.x(3)] = R.send(R.x(2), "copy")
    else:
        items(R, obj).pop(R.x(3), None)


describe("MTLTextureDescriptor", textureType=("I", 2), pixelFormat=("I", 70), width=("I", 1), height=("I", 1), depth=("I", 1),
         mipmapLevelCount=("I", 1), sampleCount=("I", 1), arrayLength=("I", 1), resourceOptions=("I", 0), cpuCacheMode=("I", 0),
         storageMode=("I", 0), hazardTrackingMode=("I", 0), usage=("I", 1), allowGPUOptimizedContents=("b", True),
         compressionType=("I", 0), swizzle=("i", 0x05040302))
describe("MTLSamplerDescriptor", minFilter=("I", 0), magFilter=("I", 0), mipFilter=("I", 0), maxAnisotropy=("I", 1),
         sAddressMode=("I", 0), tAddressMode=("I", 0), rAddressMode=("I", 0), borderColor=("I", 0), normalizedCoordinates=("b", True),
         lodMinClamp=("f", 0.0), lodMaxClamp=("f", 3.4028234663852886e38), lodAverage=("b", False), lodBias=("f", 0.0),
         compareFunction=("I", 0), reductionMode=("I", 0), supportArgumentBuffers=("b", False), label=("@", 0))
describe("MTLCompileOptions", preprocessorMacros=("@", 0), fastMathEnabled=("b", True), languageVersion=("I", 0),
         libraryType=("I", 0), installName=("@", 0), libraries=("@", 0), preserveInvariance=("b", False), optimizationLevel=("I", 0),
         mathMode=("I", 2))
describe("MTLHeapDescriptor", size=("I", 0), storageMode=("I", 2), cpuCacheMode=("I", 0), hazardTrackingMode=("I", 0),
         resourceOptions=("I", 0), type=("I", 0))
describe("MTLCaptureDescriptor", captureObject=("@", 0), destination=("I", 1), outputURL=("@", 0))
describe("MTLComputePipelineDescriptor", label=("@", 0), computeFunction=("@", 0), threadGroupSizeIsMultipleOfThreadExecutionWidth=("b", False),
         maxTotalThreadsPerThreadgroup=("I", 0), supportIndirectCommandBuffers=("b", False), buffers=("[MTLPipelineBufferDescriptor", 0))
describe("MTLPipelineBufferDescriptor", mutability=("I", 0))
describe("MTLCommandBufferDescriptor", retainedReferences=("b", True), errorOptions=("I", 0), logState=("@", 0))
describe("MTLCommandQueueDescriptor", maxCommandBufferCount=("I", 64), logState=("@", 0))
describe("MTLFunctionDescriptor", name=("@", 0), specializedName=("@", 0), constantValues=("@", 0), options=("I", 0))
describe("MTLComputePassDescriptor", dispatchType=("I", 0))
describe("MTLBlitPassDescriptor")


@classmethod_("MTLFunctionDescriptor", "functionDescriptor")
@classmethod_("MTLComputePassDescriptor", "computePassDescriptor")
@classmethod_("MTLBlitPassDescriptor", "blitPassDescriptor")
def _new_descriptor(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init"))


# ======================================================================= textures

DEFAULT_SWIZZLE = 0x05040302                               # red, green, blue, alpha of MTLTextureSwizzleChannels, a byte each
_WORDS = {1: 1, 10: 1, 11: 1, 12: 1, 13: 1, 14: 1, 20: 2, 22: 2, 23: 2, 24: 2, 25: 2, 30: 2, 31: 2, 32: 2, 33: 2, 34: 2, 40: 2, 41: 2,
          42: 2, 43: 2, 103: 8, 104: 8, 105: 8, 110: 8, 112: 8, 113: 8, 114: 8, 115: 8, 123: 16, 124: 16, 125: 16, 250: 2, 253: 1,
          260: 8, 552: 8, 553: 8}
_BLOCKS = {**{f: 8 for f in (130, 131, 140, 141)}, **{f: 16 for f in (132, 133, 134, 135, 142, 143, 150, 151, 152, 153)}}


def size_of(fmt: int, w: int, h: int) -> int:
    """The bytes of a picture without padding."""
    return row_of(fmt, w) * (max(1, (h + 3) // 4) if fmt in _BLOCKS else h)


def row_of(fmt: int, w: int) -> int:
    if fmt in _BLOCKS:
        return max(1, (w + 3) // 4) * _BLOCKS[fmt]
    return w * _WORDS.get(fmt, 4)


@classmethod_("MTLTextureDescriptor", "texture2DDescriptorWithPixelFormat:width:height:mipmapped:",
              "textureCubeDescriptorWithPixelFormat:size:mipmapped:",
              "textureBufferDescriptorWithPixelFormat:width:resourceOptions:usage:")
def _texture_descriptor(R, cls, sel):
    a = [R.x(i) for i in range(2, 6)]
    obj = R.send(R.send(cls, "alloc"), "init")
    d = props(R, obj)
    d["pixelFormat"] = a[0]
    if sel.startswith("textureBuffer"):
        d.update(textureType=9, width=a[1], usage=a[3], storageMode=a[2] >> 4 & 15)
        return R.ret(obj)
    w, h, mips = (a[1], a[2], a[3]) if sel.startswith("texture2D") else (a[1], a[1], a[2])
    d.update(textureType=2 if sel.startswith("texture2D") else 5, width=w, height=h,
             mipmapLevelCount=max(w, h, 1).bit_length() if mips & 0xFF else 1)
    R.ret(obj)


@method("MTLTextureDescriptor", "setResourceOptions:")
def _texture_options(R, obj, sel):
    d, options = props(R, obj), R.x(2)
    d.update(resourceOptions=options, cpuCacheMode=options & 15, storageMode=options >> 4 & 15, hazardTrackingMode=options >> 8 & 3)


def _channels(d: dict) -> List[int]:
    packed = d["swizzle"]
    return [packed >> 8 * i & 0xFF for i in range(4)]


def texture_words(d: dict) -> List[int]:
    return [d["textureType"], d["pixelFormat"], d["width"], d["height"], d["depth"], d["mipmapLevelCount"], d["sampleCount"],
            d["arrayLength"], d["usage"], d["storageMode"], *_channels(d)]


def keep_texture(R: Runtime, device: int, handle: int, d: dict, parent: int = 0, buffer: int = 0) -> int:
    obj = R.alloc(R.host("_MTLTexture"))
    R.state[obj] = TextureState(handle, d, device, parent, buffer)
    R.state[("device", obj)] = device
    return obj


def new_texture(R: Runtime, device: int, d: dict) -> int:
    handle = backend(R).words("m2v_new_texture", [_dev(R, device).handle], texture_words(d))
    return keep_texture(R, device, handle, dict(d)) if _check(R, handle, f"newTextureWithDescriptor: {d}") else 0


@method("_MTLDevice", "newTextureWithDescriptor:", "newSharedTextureWithDescriptor:")
def _device_texture(R, obj, sel):
    R.ret(new_texture(R, obj, props(R, R.x(2))) if R.x(2) else 0)


@method("_MTLBuffer", "newTextureWithDescriptor:offset:bytesPerRow:")
def _buffer_texture(R, obj, sel):
    st, d, device = R.state[obj], props(R, R.x(2)), R.state[("device", obj)]
    handle = backend(R).words("m2v_buffer_texture", [_dev(R, device).handle, st.handle], texture_words(d) + [R.x(3), R.x(4)])
    R.ret(keep_texture(R, device, handle, dict(d), buffer=obj) if _check(R, handle, "newTextureWithDescriptor:offset:") else 0)


@method("_MTLTexture", "newTextureViewWithPixelFormat:", "newTextureViewWithPixelFormat:textureType:levels:slices:",
        "newTextureViewWithPixelFormat:textureType:levels:slices:swizzle:")
def _texture_view(R, obj, sel):
    st: TextureState = R.state[obj]
    d = dict(st.props, pixelFormat=R.x(2))
    levels, slices = (0, d["mipmapLevelCount"]), (0, d["arrayLength"] * (6 if d["textureType"] in (5, 6) else 1))
    if "levels" in sel:
        d["textureType"], levels, slices = R.x(3), (R.x(4), R.x(5)), (R.x(6), R.x(7))
        if sel.endswith("swizzle:"):
            d["swizzle"] = R.m.u32(R.m.sp)
    kind = d["textureType"]
    words = [d["pixelFormat"], kind, *levels, *slices, *_channels(d if "swizzle" in sel else {"swizzle": DEFAULT_SWIZZLE})]
    handle = backend(R).words("m2v_texture_view", [_dev(R, st.device).handle, st.handle], words)
    if not _check(R, handle, "newTextureView"):
        return R.ret(0)
    d.update(width=max(1, d["width"] >> levels[0]), height=max(1, d["height"] >> levels[0]), mipmapLevelCount=levels[1],
             arrayLength=slices[1] // 6 if kind in (5, 6) else slices[1])
    R.ret(keep_texture(R, st.device, handle, d, obj))


@method("_MTLTexture", "textureType", "pixelFormat", "width", "height", "depth", "mipmapLevelCount", "sampleCount", "arrayLength",
        "usage", "storageMode", "compressionType")
def _texture_property(R, obj, sel):
    R.ret(R.state[obj].props[sel])


@method("_MTLTexture", "swizzle")
def _texture_swizzle(R, obj, sel):
    R.ret(R.state[obj].props["swizzle"])


@method("_MTLTexture", "parentTexture", "buffer", "rootResource", "iosurface")
def _texture_parent(R, obj, sel):
    st = R.state[obj]
    R.ret({"buffer": st.buffer, "iosurface": st.surface}.get(sel, st.parent or (st.buffer if sel == "rootResource" else 0)))


@method("_MTLTexture", "parentRelativeLevel", "parentRelativeSlice", "bufferOffset", "bufferBytesPerRow", "iosurfacePlane",
        "firstMipmapInTail", "tailSizeInBytes", "isSparse", "isShareable", "isFramebufferOnly", "sparseTextureTier")
def _texture_zero(R, obj, sel):
    R.ret(0)


@method("_MTLTexture", "allowGPUOptimizedContents")
def _texture_optimized(R, obj, sel):
    R.ret(1)


@method("_MTLTexture", "allocatedSize")
def _texture_size(R, obj, sel):
    d = R.state[obj].props
    R.ret(size_of(d["pixelFormat"], d["width"], d["height"]) * max(1, d["depth"]) * max(1, d["arrayLength"]))


@method("_MTLTexture", "gpuResourceID")
@method("_MTLSamplerState", "gpuResourceID")
def _resource_id(R, obj, sel):
    st = R.state[obj]
    R.ret(backend(R).lib.m2v_resource_id(_U64(st.handle if isinstance(st, TextureState) else st)))


def _region(R: Runtime, at: int) -> List[int]:
    """An MTLRegion: origin and size."""
    return list(struct.unpack("<6Q", R.m.read(at, 48)))


def _picture_bytes(fmt: int, region: List[int], row: int, image: int) -> int:
    """How many bytes of memory a region of a texture covers."""
    w, h, d = region[3:]
    rows = max(1, (h + 3) // 4) if fmt in _BLOCKS else h
    one = (rows - 1) * (row or row_of(fmt, w)) + row_of(fmt, w)
    return one + (max(1, d) - 1) * image


@method("_MTLTexture", "replaceRegion:mipmapLevel:withBytes:bytesPerRow:",
        "replaceRegion:mipmapLevel:slice:withBytes:bytesPerRow:bytesPerImage:")
def _texture_replace(R, obj, sel):
    st, area, level = R.state[obj], _region(R, R.x(2)), R.x(3)
    piece, at, row, image = (R.x(4), R.x(5), R.x(6), R.x(7)) if "slice" in sel else (0, R.x(4), R.x(5), 0)
    if not at or 0 in area[3:]:
        return
    row = row or row_of(st.props["pixelFormat"], area[3])
    n = _picture_bytes(st.props["pixelFormat"], area, row, image)
    _check(R, backend(R).words("m2v_texture_write", [st.handle], area + [level, piece, row, image], R.m.read(at, n), ctypes.c_size_t(n)),
           "replaceRegion")


def texture_bytes(R: Runtime, st: TextureState, area: List[int], level: int, piece: int, row: int, image: int = 0) -> Optional[bytes]:
    n = _picture_bytes(st.props["pixelFormat"], area, row, image)
    out = ctypes.create_string_buffer(n)
    if not _check(R, backend(R).words("m2v_texture_read", [st.handle], [*area, level, piece, row, image], out, ctypes.c_size_t(n)), "getBytes"):
        return None
    return out.raw


@method("_MTLTexture", "getBytes:bytesPerRow:fromRegion:mipmapLevel:", "getBytes:bytesPerRow:bytesPerImage:fromRegion:mipmapLevel:slice:")
def _texture_get(R, obj, sel):
    st, at, row = R.state[obj], R.x(2), R.x(3)
    image, area, level, piece = (R.x(4), _region(R, R.x(5)), R.x(6), R.x(7)) if "Image" in sel else (0, _region(R, R.x(4)), R.x(5), 0)
    whole = row_of(st.props["pixelFormat"], area[3])
    data = texture_bytes(R, st, area, level, piece, row or whole, image)
    if data is None:
        return
    if not row or row == whole or area[5] > 1:
        return R.m.write(at, data)
    for i in range(0, len(data), row):                     # (what lies between the rows stays as it was)
        R.m.write(at + i, data[i:i + whole])


@method("_MTLDevice", "newSamplerStateWithDescriptor:")
def _device_sampler(R, obj, sel):
    d = props(R, R.x(2))
    handle = backend(R).words("m2v_new_sampler", [_dev(R, obj).handle], [
        d["minFilter"], d["magFilter"], d["mipFilter"], d["sAddressMode"], d["tAddressMode"], d["rAddressMode"], d["borderColor"],
        d["normalizedCoordinates"], float(d["lodMinClamp"]), float(d["lodMaxClamp"]), d["lodAverage"], d["maxAnisotropy"], d["compareFunction"]])
    if not _check(R, handle, "newSamplerState"):
        return R.ret(0)
    s = R.alloc(R.host("_MTLSamplerState"))
    R.state[s] = handle
    R.state[("device", s)] = obj
    R.ret(s)


# ======================================================================= heaps, fences, events, captures

@method("_MTLDevice", "newHeapWithDescriptor:")
def _device_heap(R, obj, sel):
    heap = R.alloc(R.host("_MTLHeap"))
    R.state[heap] = dict(props(R, R.x(2)))
    R.state[("device", heap)] = obj
    R.ret(heap)


@method("_MTLHeap", "newBufferWithLength:options:", "newBufferWithLength:options:offset:")
def _heap_buffer(R, obj, sel):
    R.ret(_new_buffer(R, R.state[("device", obj)], R.x(2), None, R.state[obj]["storageMode"] << 4))


@method("_MTLHeap", "newTextureWithDescriptor:", "newTextureWithDescriptor:offset:")
def _heap_texture(R, obj, sel):
    R.ret(new_texture(R, R.state[("device", obj)], props(R, R.x(2))))


@method("_MTLHeap", "size", "usedSize", "currentAllocatedSize", "maxAvailableSizeWithAlignment:", "storageMode", "type")
def _heap_property(R, obj, sel):
    st = R.state[obj]
    R.ret(0 if sel == "usedSize" else st.get(sel, st["size"]))


@method("_MTLDevice", "newFence", "newEvent", "newSharedEvent")
def _device_fence(R, obj, sel):
    new = R.alloc(R.host("_MTLFence" if sel == "newFence" else "_MTLSharedEvent"))
    R.state[("device", new)] = obj
    R.state[new] = [0, []]                                 # the value, [(value, block)] waiting
    R.ret(new)


@method("_MTLSharedEvent", "signaledValue")
def _event_value(R, obj, sel):
    R.ret(R.state[obj][0])


def signal(R: Runtime, event: int, value: int) -> None:
    st = R.state[event]
    st[0] = value
    due, st[1] = [b for v, b in st[1] if v <= value], [(v, b) for v, b in st[1] if v > value]
    for block in due:
        call_later(R, block, event, value)


def call_later(R: Runtime, block: int, *args) -> None:
    """Calls a block on another thread, as Metal does."""
    from .dispatch import _get_global, enqueue, Item

    if not args:
        from .dispatch import _block_item

        return enqueue(R, _get_global(R), _block_item(R, block))
    table = R.data_cells.setdefault("metal-calls", {})
    key = R.data_cells["metal-call"] = R.data_cells.get("metal-call", 0) + 1
    table[key] = (block, args)
    enqueue(R, _get_global(R), Item(R.m.stub_for("__maclayer_metal_call"), key))


@libc("_maclayer_metal_call")
def _metal_call(L):
    found = L.m.objc.data_cells.get("metal-calls", {}).pop(L.arg(0), None)
    if found:
        call_block(L.m.objc, found[0], *found[1])


@method("_MTLSharedEvent", "setSignaledValue:")
def _event_set(R, obj, sel):
    signal(R, obj, R.x(2))


@method("_MTLSharedEvent", "notifyListener:atValue:block:")
def _event_notify(R, obj, sel):
    st, block = R.state[obj], R.m.call(R.m.stub_for("__Block_copy"), R.x(4))
    if st[0] >= R.x(3):
        return call_later(R, block, obj, st[0])
    st[1].append((R.x(3), block))


@method("_MTLSharedEvent", "waitUntilSignaledValue:timeoutMS:")
def _event_wait(R, obj, sel):
    R.ret(int(R.state[obj][0] >= R.x(2)))


@method("MTLSharedEventListener", "initWithDispatchQueue:")
def _listener_init(R, obj, sel):
    R.state[("listener-queue", obj)] = R.x(2)
    R.ret(obj)


@method("MTLSharedEventListener", "dispatchQueue")
def _listener_queue(R, obj, sel):
    R.ret(R.state.get(("listener-queue", obj), 0))


@classmethod_("MTLCaptureManager", "sharedCaptureManager")
def _capture_manager(R, cls, sel):
    if "capture-manager" not in R.data_cells:
        R.data_cells["capture-manager"] = R.alloc(R.by_addr[cls])
    R.ret(R.data_cells["capture-manager"])


@method("MTLCaptureManager", "supportsDestination:", "isCapturing", "defaultCaptureScope", "startCaptureWithDescriptor:error:",
        "setDefaultCaptureScope:", "stopCapture", "startCaptureWithDevice:", "startCaptureWithCommandQueue:", "startCaptureWithScope:")
def _capture_none(R, obj, sel):
    R.ret(0)


@method("MTLCaptureManager", "newCaptureScopeWithDevice:", "newCaptureScopeWithCommandQueue:")
def _capture_scope(R, obj, sel):
    R.ret(R.alloc(R.host("_MTLCaptureScope")))


@method("_MTLCaptureScope", "beginScope", "endScope", "setLabel:", "label", "device", "commandQueue")
def _capture_scope_noop(R, obj, sel):
    R.ret(0)


# ======================================================================= queues, command buffers, encoders

@method("_MTLDevice", "newCommandQueueWithDescriptor:")
def _device_queue_described(R, obj, sel):
    R.ret(R.send(obj, "newCommandQueue"))


@method("_MTLCommandQueue", "insertDebugCaptureBoundary", "addResidencySet:", "removeResidencySet:")
def _queue_noop(R, obj, sel):
    pass


@method("_MTLCommandQueue", "commandBuffer", "commandBufferWithUnretainedReferences", "commandBufferWithDescriptor:")
def _queue_command_buffer(R, obj, sel):
    handle = backend(R).lib.m2v_command_buffer(_U64(R.state[obj]))
    if not _check(R, handle, "commandBuffer"):
        return R.ret(0)
    cb = R.alloc(R.host("_MTLCommandBuffer"))
    st = R.state[cb] = CommandBufferState(handle)
    st.queue = obj
    R.state[("device", cb)] = R.state.get(("device", obj), 0)
    R.ret(cb)


for _n in ("_MTLCommandQueue", "_MTLCommandBuffer", "_MTLBuffer", "_MTLTexture", "_MTLLibrary", "_MTLFunction", "_MTLHeap", "_MTLFence",
           "_MTLSharedEvent", "_MTLSamplerState", "_MTLDepthStencilState", "_MTLRenderPipelineState", "_MTLComputePipelineState",
           "_MTLComputeCommandEncoder", "_MTLRenderCommandEncoder", "_MTLBlitCommandEncoder"):
    @method(_n, "label")
    def _get_label(R, obj, sel):
        R.ret(R.state.get(("label", obj), 0))

    @method(_n, "setLabel:")
    def _set_label(R, obj, sel):
        R.state[("label", obj)] = R.x(2) and R.send(R.x(2), "copy")
    if _n != "_MTLLibrary":
        @method(_n, "device")
        def _get_device(R, obj, sel):
            R.ret(R.state.get(("device", obj), 0) or default_device(R))


@method("_MTLCommandBuffer", "commandQueue", "retainedReferences", "errorOptions", "logs")
def _cb_property(R, obj, sel):
    R.ret({"commandQueue": R.state[obj].queue, "retainedReferences": 1}.get(sel, 0))


def new_encoder(R: Runtime, cb: int, cls: str, handle: int) -> int:
    enc = R.alloc(R.host(cls))
    R.state[enc] = EncoderState(handle, cb)
    R.state[("device", enc)] = R.state.get(("device", cb), 0)
    return enc


@method("_MTLCommandBuffer", "computeCommandEncoder", "computeCommandEncoderWithDispatchType:", "computeCommandEncoderWithDescriptor:")
def _cb_compute_encoder(R, obj, sel):
    st: CommandBufferState = R.state[obj]
    kind = props(R, R.x(2))["dispatchType"] if sel.endswith("Descriptor:") else R.x(2) if sel.endswith("Type:") else 0
    handle = backend(R).lib.m2v_compute_encoder(_U64(st.handle), int(kind == 1))
    R.ret(new_encoder(R, obj, "_MTLComputeCommandEncoder", handle) if _check(R, handle, "computeCommandEncoder") else 0)


@method("_MTLCommandBuffer", "commit")
def _cb_commit(R, obj, sel):
    import time

    st: CommandBufferState = R.state[obj]
    if st.status >= 2:
        return
    lib = backend(R).lib
    st.start = time.monotonic()
    shared = [b for b in st.buffers.values() if b.guest and not b.private]
    written = [b for b in shared if lib.m2v_writes_buffer(_U64(st.handle), _U64(b.handle))]
    for b in shared:                                       # the program's bytes to the GPU
        lib.m2v_buffer_write(_U64(b.handle), _U64(0), R.m.read(b.guest, b.length), _U64(b.length))
    for block in st.scheduled:
        call_later(R, block, obj)
    st.status = 2                                          # committed
    ok = lib.m2v_commit(_U64(st.handle)) and lib.m2v_wait(_U64(st.handle))
    st.end = time.monotonic()
    if not ok:
        message = backend(R).error()
        sys.stderr.write(f"[metal] command buffer failed: {message}\n")
        cell = R.m.alloc_data(8)
        _error_out(R, cell, message)
        st.status, st.error = 5, R.m.u64(cell)             # MTLCommandBufferStatusError
    else:
        for b in written:                                  # and the GPU's results back
            out = ctypes.create_string_buffer(b.length)
            lib.m2v_buffer_read(_U64(b.handle), _U64(0), out, _U64(b.length))
            R.m.write(b.guest, out.raw)
        st.status = 4                                      # MTLCommandBufferStatusCompleted
    lib.m2v_release(_U64(st.handle))
    st.buffers.clear()
    for show in st.present:
        show()
    for event, value in st.signals:
        signal(R, event, value)
    if st.handlers:
        _finish_later(R, obj)


def _finish_later(R: Runtime, cb: int) -> None:
    from .dispatch import _get_global, enqueue, Item

    enqueue(R, _get_global(R), Item(R.m.stub_for("__maclayer_metal_done"), cb))


@libc("_maclayer_metal_done")
def _metal_done(L):
    _run_handlers(L.m.objc, L.arg(0))


def _run_handlers(R: Runtime, cb: int) -> None:
    st = R.state[cb]
    while st.handlers:
        call_block(R, st.handlers.pop(0), cb)


@method("_MTLCommandBuffer", "waitUntilCompleted")
def _cb_wait(R, obj, sel):
    _run_handlers(R, obj)                                  # (they have run when it returns)


@method("_MTLCommandBuffer", "waitUntilScheduled", "enqueue", "pushDebugGroup:", "popDebugGroup", "encodeWaitForEvent:value:",
        "useResidencySet:")
def _cb_noop(R, obj, sel):
    if sel == "enqueue" and not R.state[obj].status:
        R.state[obj].status = 1


@method("_MTLCommandBuffer", "encodeSignalEvent:value:")
def _cb_signal(R, obj, sel):
    R.state[obj].signals.append((R.x(2), R.x(3)))


@method("_MTLCommandBuffer", "addCompletedHandler:", "addScheduledHandler:")
def _cb_handler(R, obj, sel):
    st: CommandBufferState = R.state[obj]
    if not R.x(2):
        return
    block = R.m.call(R.m.stub_for("__Block_copy"), R.x(2))
    if sel == "addScheduledHandler:":
        call_later(R, block, obj) if st.status >= 2 else st.scheduled.append(block)
    else:
        st.handlers.append(block)
        if st.status in (4, 5):
            _finish_later(R, obj)


@method("_MTLCommandBuffer", "status")
def _cb_status(R, obj, sel):
    R.ret(R.state[obj].status)


@method("_MTLCommandBuffer", "error")
def _cb_error(R, obj, sel):
    R.ret(R.state[obj].error)


@method("_MTLCommandBuffer", "GPUStartTime", "GPUEndTime", "kernelStartTime", "kernelEndTime")
def _cb_times(R, obj, sel):
    st = R.state[obj]
    R.ret_d(st.start if "Start" in sel else st.end)


def _enc(R: Runtime, obj: int) -> EncoderState:
    return R.state[obj]


def use_buffer(R: Runtime, e: EncoderState, obj: int) -> int:
    """A buffer this command buffer reads or writes; its handle."""
    st = R.state.get(obj) if obj else None
    if isinstance(st, TextureState):                       # made over a buffer
        return use_buffer(R, e, st.buffer) if st.buffer else 0
    if not isinstance(st, BufferState):
        return 0
    R.state[e.command_buffer].buffers[obj] = st
    return st.handle


def use_texture(R: Runtime, e: EncoderState, obj: int) -> int:
    st = R.state.get(obj) if obj else None
    if not isinstance(st, TextureState):
        return 0
    if st.buffer:
        use_buffer(R, e, st.buffer)
    if st.parent:
        use_texture(R, e, st.parent)
    return st.handle


@method("_MTLComputeCommandEncoder", "setComputePipelineState:")
def _enc_set_pso(R, obj, sel):
    pso = R.state.get(R.x(2))
    if pso:
        _check(R, backend(R).lib.m2v_encoder_set_pipeline(_U64(_enc(R, obj).handle), _U64(pso[0])), "setComputePipelineState")


@method("_MTLComputeCommandEncoder", "setBuffer:offset:atIndex:")
def _enc_set_buffer(R, obj, sel):
    e = _enc(R, obj)
    _check(R, backend(R).lib.m2v_encoder_set_buffer(_U64(e.handle), _U64(use_buffer(R, e, R.x(2))), _U64(R.x(3)),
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


def compute(R: Runtime, obj: int, op: int, args, what: str) -> None:
    _check(R, backend(R).words("m2v_compute_op", [_enc(R, obj).handle, _U32(op)], args), what)


@method("_MTLComputeCommandEncoder", "setTexture:atIndex:")
def _enc_set_texture(R, obj, sel):
    compute(R, obj, 0, [use_texture(R, _enc(R, obj), R.x(2)), R.x(3)], sel)


@method("_MTLComputeCommandEncoder", "setTextures:withRange:")
def _enc_set_textures(R, obj, sel):
    at, first, n = R.x(2), R.x(3), R.x(4)
    for i in range(n):
        compute(R, obj, 0, [use_texture(R, _enc(R, obj), R.m.u64(at + 8 * i)), first + i], sel)


@method("_MTLComputeCommandEncoder", "setSamplerState:atIndex:")
def _enc_set_sampler(R, obj, sel):
    compute(R, obj, 1, [R.state[R.x(2)] if R.x(2) else 0, R.x(3)], sel)


@method("_MTLComputeCommandEncoder", "setBufferOffset:atIndex:")
def _enc_set_offset(R, obj, sel):
    compute(R, obj, 2, [R.x(2), R.x(3)], sel)


@method("_MTLComputeCommandEncoder", "setThreadgroupMemoryLength:atIndex:")
def _enc_set_group_memory(R, obj, sel):
    compute(R, obj, 3, [R.x(2), R.x(3)], sel)


def resource_handle(R: Runtime, e: EncoderState, obj: int) -> int:
    return use_texture(R, e, obj) or use_buffer(R, e, obj)


@method("_MTLComputeCommandEncoder", "useResource:usage:")
def _enc_use(R, obj, sel):
    handle = resource_handle(R, _enc(R, obj), R.x(2))
    if handle:
        compute(R, obj, 4, [handle, R.x(3)], sel)


@method("_MTLComputeCommandEncoder", "useResources:count:usage:")
def _enc_use_many(R, obj, sel):
    at, n, usage = R.x(2), R.x(3), R.x(4)
    for i in range(n):
        handle = resource_handle(R, _enc(R, obj), R.m.u64(at + 8 * i))
        if handle:
            compute(R, obj, 4, [handle, usage], sel)


@method("_MTLComputeCommandEncoder", "memoryBarrierWithScope:", "memoryBarrierWithResources:count:")
def _enc_barrier(R, obj, sel):
    compute(R, obj, 5, [], sel)


def _size(R: Runtime, ptr: int):
    return [min(v, 0xFFFFFFFF) for v in struct.unpack("<3Q", R.m.read(ptr, 24))]


@method("_MTLComputeCommandEncoder", "dispatchThreadgroupsWithIndirectBuffer:indirectBufferOffset:threadsPerThreadgroup:")
def _enc_dispatch_indirect(R, obj, sel):
    compute(R, obj, 6, [use_buffer(R, _enc(R, obj), R.x(2)), R.x(3), *_size(R, R.x(4))], sel)


@method("_MTLComputeCommandEncoder", "dispatchThreads:threadsPerThreadgroup:",
        "dispatchThreadgroups:threadsPerThreadgroup:")
def _enc_dispatch(R, obj, sel):
    # two MTLSize arguments (24 bytes each: passed by reference)
    grid, group = _size(R, R.x(2)), _size(R, R.x(3))
    threads = 1 if sel.startswith("dispatchThreads:") else 0
    _check(R, backend(R).lib.m2v_encoder_dispatch(_U64(_enc(R, obj).handle), threads, *grid, *group), sel)


@method("_MTLComputeCommandEncoder", "endEncoding")
def _enc_end(R, obj, sel):
    e = _enc(R, obj)
    backend(R).lib.m2v_encoder_end(_U64(e.handle))
    backend(R).lib.m2v_release(_U64(e.handle))


for _n in ("_MTLComputeCommandEncoder", "_MTLRenderCommandEncoder", "_MTLBlitCommandEncoder"):
    @method(_n, "pushDebugGroup:", "popDebugGroup", "insertDebugSignpost:", "updateFence:", "waitForFence:", "useHeap:",
            "useHeaps:count:")
    def _enc_noop(R, obj, sel):
        pass


# ======================================================================= copies

@method("_MTLCommandBuffer", "blitCommandEncoder", "blitCommandEncoderWithDescriptor:")
def _cb_blit_encoder(R, obj, sel):
    handle = backend(R).lib.m2v_blit_encoder(_U64(R.state[obj].handle))
    R.ret(new_encoder(R, obj, "_MTLBlitCommandEncoder", handle) if _check(R, handle, "blitCommandEncoder") else 0)


def blit(R: Runtime, obj: int, op: int, args, what: str) -> None:
    _check(R, backend(R).words("m2v_blit_op", [_enc(R, obj).handle, _U32(op)], args), what)


def _three(R: Runtime, at: int) -> List[int]:
    return list(struct.unpack("<3Q", R.m.read(at, 24)))


def _more(R: Runtime, n: int) -> List[int]:
    """Whole words of arguments past the registers."""
    return [R.m.u64(R.m.sp + 8 * i) for i in range(n)]


@method("_MTLBlitCommandEncoder", "copyFromBuffer:sourceOffset:toBuffer:destinationOffset:size:")
def _blit_buffer(R, obj, sel):
    e = _enc(R, obj)
    blit(R, obj, 0, [use_buffer(R, e, R.x(2)), R.x(3), use_buffer(R, e, R.x(4)), R.x(5), R.x(6)], sel)


@method("_MTLBlitCommandEncoder",
        "copyFromBuffer:sourceOffset:sourceBytesPerRow:sourceBytesPerImage:sourceSize:toTexture:destinationSlice:destinationLevel:"
        "destinationOrigin:",
        "copyFromBuffer:sourceOffset:sourceBytesPerRow:sourceBytesPerImage:sourceSize:toTexture:destinationSlice:destinationLevel:"
        "destinationOrigin:options:")
def _blit_buffer_texture(R, obj, sel):
    e, more = _enc(R, obj), _more(R, 3)
    options = more[2] if sel.endswith("options:") else 0
    blit(R, obj, 1, [use_buffer(R, e, R.x(2)), R.x(3), R.x(4), R.x(5), *_three(R, R.x(6)), use_texture(R, e, R.x(7)),
                     R.m.u64(R.m.sp), more[1], *_three(R, more[2]), options and _more(R, 4)[3]], sel)


@method("_MTLBlitCommandEncoder",
        "copyFromTexture:sourceSlice:sourceLevel:sourceOrigin:sourceSize:toBuffer:destinationOffset:destinationBytesPerRow:"
        "destinationBytesPerImage:",
        "copyFromTexture:sourceSlice:sourceLevel:sourceOrigin:sourceSize:toBuffer:destinationOffset:destinationBytesPerRow:"
        "destinationBytesPerImage:options:")
def _blit_texture_buffer(R, obj, sel):
    e, more = _enc(R, obj), _more(R, 4)
    blit(R, obj, 2, [use_texture(R, e, R.x(2)), R.x(3), R.x(4), *_three(R, R.x(5)), *_three(R, R.x(6)), use_buffer(R, e, R.x(7)),
                     *more[:3], more[3] if sel.endswith("options:") else 0], sel)


@method("_MTLBlitCommandEncoder",
        "copyFromTexture:sourceSlice:sourceLevel:sourceOrigin:sourceSize:toTexture:destinationSlice:destinationLevel:destinationOrigin:")
def _blit_texture(R, obj, sel):
    e, more = _enc(R, obj), _more(R, 3)
    blit(R, obj, 3, [use_texture(R, e, R.x(2)), R.x(3), R.x(4), *_three(R, R.x(5)), *_three(R, R.x(6)), use_texture(R, e, R.x(7)),
                     more[0], more[1], *_three(R, more[2])], sel)


@method("_MTLBlitCommandEncoder", "copyFromTexture:toTexture:")
def _blit_whole(R, obj, sel):
    e, a, b = _enc(R, obj), R.x(2), R.x(3)
    d = R.state[a].props
    faces = d["arrayLength"] * (6 if d["textureType"] in (5, 6) else 1)
    for level in range(min(d["mipmapLevelCount"], R.state[b].props["mipmapLevelCount"])):
        size = [max(1, d[k] >> level) for k in ("width", "height", "depth")]
        for piece in range(faces):
            blit(R, obj, 3, [use_texture(R, e, a), piece, level, 0, 0, 0, *size, use_texture(R, e, b), piece, level, 0, 0, 0], sel)


@method("_MTLBlitCommandEncoder", "copyFromTexture:sourceSlice:sourceLevel:toTexture:destinationSlice:destinationLevel:sliceCount:levelCount:")
def _blit_slices(R, obj, sel):
    e, a, b, more = _enc(R, obj), R.x(2), R.x(5), _more(R, 2)
    piece, level, to_piece, to_level = R.x(3), R.x(4), R.x(6), R.x(7)
    d = R.state[a].props
    for i in range(more[0]):
        for j in range(more[1]):
            size = [max(1, d[k] >> level + j) for k in ("width", "height", "depth")]
            blit(R, obj, 3, [use_texture(R, e, a), piece + i, level + j, 0, 0, 0, *size,
                             use_texture(R, e, b), to_piece + i, to_level + j, 0, 0, 0], sel)


@method("_MTLBlitCommandEncoder", "fillBuffer:range:value:")
def _blit_fill(R, obj, sel):
    blit(R, obj, 4, [use_buffer(R, _enc(R, obj), R.x(2)), R.x(3), R.x(4), R.x(5) & 0xFF], sel)


@method("_MTLBlitCommandEncoder", "generateMipmapsForTexture:")
def _blit_mipmaps(R, obj, sel):
    blit(R, obj, 5, [use_texture(R, _enc(R, obj), R.x(2))], sel)


@method("_MTLBlitCommandEncoder", "synchronizeResource:", "synchronizeTexture:slice:level:")
def _blit_synchronize(R, obj, sel):
    st = R.state.get(R.x(2))
    if isinstance(st, TextureState) and st.props["storageMode"] == 1:
        blit(R, obj, 6, [st.handle], sel)
    else:
        use_buffer(R, _enc(R, obj), R.x(2))


@method("_MTLBlitCommandEncoder", "optimizeContentsForGPUAccess:", "optimizeContentsForGPUAccess:slice:level:",
        "optimizeContentsForCPUAccess:", "optimizeContentsForCPUAccess:slice:level:")
def _blit_optimize(R, obj, sel):
    pass


@method("_MTLBlitCommandEncoder", "endEncoding")
@method("_MTLRenderCommandEncoder", "endEncoding")
def _draw_end(R, obj, sel):
    e = _enc(R, obj)
    if e.handle:
        _check(R, backend(R).lib.m2v_draw_end(_U64(e.handle)), sel)
        e.handle = 0

"""Core Video's pixel buffers and Core Media's times, blocks and samples: the data types video is handled with. (Video itself
is neither compressed nor played: VideoToolbox answers that it has no coder.)"""

from __future__ import annotations

import struct
from typing import Dict, List, NamedTuple

from .corefoundation import _str
from .foundation import new_array, new_string
from .foundation_collections import new_dictionary
from .libsystem import libc
from .objc import Runtime, _R, data_provider, host_class

for _n in ("CVPixelBuffer", "CVPixelBufferPool", "CMBlockBuffer", "CMSampleBuffer", "CMFormatDescription"):
    host_class(_n, "NSObject")

BGRA, ARGB, RGBA = 0x42475241, 0x20, 0x52474241
PLANES = {0x34323076: 1, 0x34323066: 1}                            # '420v', '420f': brightness, then colour at half the size
BYTES = {BGRA: 4, ARGB: 4, RGBA: 4, 0x4C303038: 1, 0x18: 3, 0x52476841: 8, 0x32433038: 2, 0x32767579: 2}


# ======================================================================= CMTime

VALID, ROUNDED, POSITIVE, NEGATIVE, INDEFINITE = 1, 2, 4, 8, 16


class Time(NamedTuple):
    value: int = 0
    scale: int = 0
    flags: int = 0
    epoch: int = 0

    @property
    def numeric(self) -> bool:
        return self.flags & VALID and not self.flags & (POSITIVE | NEGATIVE | INDEFINITE)

    @property
    def seconds(self) -> float:
        if self.numeric:
            return self.value / self.scale if self.scale else 0.0
        return float("inf") if self.flags & POSITIVE else float("-inf") if self.flags & NEGATIVE else float("nan")


def read_time(L, at: int) -> Time:
    return Time(*struct.unpack("<qiIq", L.m.read(at, 24)))


def give_time(L, t: Time) -> None:
    L.m.write(L.m.x(8), struct.pack("<qiIq", *t))


def rescaled(t: Time, scale: int) -> Time:
    n = t.value * scale
    value = (abs(n) + t.scale // 2) // t.scale * (1 if n >= 0 else -1)          # kCMTimeRoundingMethod_RoundHalfAwayFromZero
    return Time(value, scale, t.flags | (ROUNDED if value * t.scale != n else 0), t.epoch)


def combined(a: Time, b: Time, sign: int) -> Time:
    if not (a.flags & VALID and b.flags & VALID):
        return Time()
    for flag, other in ((INDEFINITE, INDEFINITE), (POSITIVE, POSITIVE if sign > 0 else NEGATIVE), (NEGATIVE, NEGATIVE if sign > 0 else POSITIVE)):
        if a.flags & flag or b.flags & other:
            return Time(0, 0, VALID | flag, 0)
    import math

    scale = math.lcm(a.scale, b.scale)
    if scale > 0x7FFFFFFF:
        scale = max(a.scale, b.scale)
        a, b = rescaled(a, scale), rescaled(b, scale)
    return Time(a.value * (scale // a.scale) + sign * b.value * (scale // b.scale), scale, VALID | (a.flags | b.flags) & ROUNDED, a.epoch)


def _constant(t: Time):
    def provide(R: Runtime) -> int:
        cell = R.m.alloc_data(24)
        R.m.write(cell, struct.pack("<qiIq", *t))
        return cell
    return provide


for _n, _t in (("Invalid", Time()), ("Zero", Time(0, 1, VALID)), ("PositiveInfinity", Time(0, 0, VALID | POSITIVE)),
               ("NegativeInfinity", Time(0, 0, VALID | NEGATIVE)), ("Indefinite", Time(0, 0, VALID | INDEFINITE))):
    data_provider(f"_kCMTime{_n}")(_constant(_t))


@libc("CMTimeMake", "CMTimeMakeWithEpoch")
def _make(L):
    give_time(L, Time(L.sarg(0), L.iarg(1), VALID, L.sarg(2) if L.stub_kind.endswith("Epoch") else 0))


@libc("CMTimeMakeWithSeconds")
def _make_seconds(L):
    seconds, scale = L.m.d(0), L.iarg(0)
    if seconds != seconds or scale <= 0:
        return give_time(L, Time())
    if abs(seconds) == float("inf"):
        return give_time(L, Time(0, 0, VALID | (POSITIVE if seconds > 0 else NEGATIVE)))
    value = round(seconds * scale)
    give_time(L, Time(value, scale, VALID | (ROUNDED if value / scale != seconds else 0)))


@libc("CMTimeGetSeconds")
def _seconds(L):
    L.m.set_d(0, read_time(L, L.arg(0)).seconds)


@libc("CMTimeAdd", "CMTimeSubtract")
def _add(L):
    give_time(L, combined(read_time(L, L.arg(0)), read_time(L, L.arg(1)), 1 if L.stub_kind == "CMTimeAdd" else -1))


@libc("CMTimeCompare")
def _compare(L):
    a, b = read_time(L, L.arg(0)), read_time(L, L.arg(1))
    if a.numeric and b.numeric:
        x, y = a.value * b.scale, b.value * a.scale
    else:
        def place(t):
            return -2 if t.flags & NEGATIVE else 2 if t.flags & POSITIVE else 3 if t.flags & INDEFINITE else 0 if t.numeric else 4
        x, y = place(a), place(b)
    L.ret((x > y) - (x < y))


@libc("CMTimeConvertScale")
def _convert(L):
    t = read_time(L, L.arg(0))
    give_time(L, rescaled(t, L.iarg(1)) if t.numeric and t.scale else t)


@libc("CMTimeMultiply", "CMTimeMultiplyByFloat64")
def _multiply(L):
    t = read_time(L, L.arg(0))
    if t.numeric:
        t = t._replace(value=round(t.value * (L.m.d(0) if L.stub_kind.endswith("64") else L.iarg(1))))
    give_time(L, t)


@libc("CMClockGetHostTimeClock", "CMTimebaseGetTime")
def _clock(L):
    L.ret(0)


# ======================================================================= pixel buffers

class Pixels(NamedTuple):
    width: int
    height: int
    format: int
    address: int
    row: int
    planes: List[tuple]                                             # (address, width, height, bytes in a row)
    release: tuple = ()


def new_pixels(R: Runtime, width: int, height: int, kind: int) -> int:
    m, planes = R.m, []
    if kind in PLANES:
        row = (width + 63) & ~63
        address = m.libc.malloc_(row * height + row * ((height + 1) // 2))
        planes = [(address, width, height, row), (address + row * height, (width + 1) // 2, (height + 1) // 2, row)]
        size = row * height + row * ((height + 1) // 2)
    else:
        row = (width * BYTES.get(kind, 4) + 63) & ~63
        size = row * height
        address = m.libc.malloc_(max(16, size))
    m.write(address, bytes(size))
    obj = R.alloc(R.host("CVPixelBuffer"))
    R.state[obj] = Pixels(width, height, kind, address, row, planes)
    return obj


def pixels(L, i: int = 0):
    st = _R(L).state.get(L.arg(i))
    return st if isinstance(st, Pixels) else Pixels(0, 0, 0, 0, 0, [])


@libc("CVPixelBufferCreate")
def _create(L):
    """(allocator, width, height, format, attributes, CVPixelBufferRef *) -> CVReturn"""
    if not L.arg(5) or not L.arg(1) or not L.arg(2):
        return L.ret(-6661)                                         # kCVReturnInvalidArgument
    L.m.put_u64(L.arg(5), new_pixels(_R(L), L.arg(1), L.arg(2), L.arg(3) & 0xFFFFFFFF))
    L.ret(0)


@libc("CVPixelBufferCreateWithBytes")
def _create_bytes(L):
    """(allocator, width, height, format, address, bytes in a row, release, its argument, attributes, CVPixelBufferRef *)"""
    R = _R(L)
    obj = R.alloc(R.host("CVPixelBuffer"))
    R.state[obj] = Pixels(L.arg(1), L.arg(2), L.arg(3) & 0xFFFFFFFF, L.arg(4), L.arg(5), [], (L.arg(6), L.arg(7)))
    L.m.put_u64(L.m.u64(L.m.sp + 8), obj)
    L.ret(0)


for _names, _get in ((("CVPixelBufferGetWidth",), lambda p: p.width), (("CVPixelBufferGetHeight",), lambda p: p.height),
                     (("CVPixelBufferGetPixelFormatType",), lambda p: p.format), (("CVPixelBufferGetBaseAddress",), lambda p: p.address),
                     (("CVPixelBufferGetBytesPerRow",), lambda p: p.row), (("CVPixelBufferGetPlaneCount",), lambda p: len(p.planes)),
                     (("CVPixelBufferIsPlanar",), lambda p: int(bool(p.planes))),
                     (("CVPixelBufferGetDataSize",), lambda p: sum(q[3] * q[2] for q in p.planes) or p.row * p.height)):
    libc(*_names)(lambda L, get=_get: L.ret(get(pixels(L))))

for _i, _n in enumerate(("CVPixelBufferGetBaseAddressOfPlane", "CVPixelBufferGetWidthOfPlane", "CVPixelBufferGetHeightOfPlane",
                         "CVPixelBufferGetBytesPerRowOfPlane")):
    libc(_n)(lambda L, i=_i: L.ret(pixels(L).planes[L.arg(1)][i] if L.arg(1) < len(pixels(L).planes) else 0))


@libc("CVPixelBufferLockBaseAddress", "CVPixelBufferUnlockBaseAddress", "CVPixelBufferFillExtendedPixels", "CVPixelBufferPoolFlush")
def _lock(L):
    L.ret(0)


@libc("CVPixelBufferRetain", "CVPixelBufferRelease", "CVBufferRetain", "CVBufferRelease", "CVPixelBufferPoolRetain", "CVPixelBufferPoolRelease",
      "CVPixelBufferGetIOSurface")
def _kept(L):
    if L.stub_kind.endswith("IOSurface"):
        L.ret(0)


@libc("CVPixelBufferPoolCreate")
def _pool(L):
    """(allocator, pool attributes, buffer attributes, CVPixelBufferPoolRef *)"""
    R = _R(L)
    pool = R.alloc(R.host("CVPixelBufferPool"))
    wanted = {_str(R, k): R.send(v, "longLongValue") for k, v in R.state.get(L.arg(2), {}).values()
              if R.responds(v, "longLongValue")} if L.arg(2) else {}
    R.state[pool] = (wanted.get("Width", 0), wanted.get("Height", 0), wanted.get("PixelFormatType", BGRA) & 0xFFFFFFFF)
    L.m.put_u64(L.arg(3), pool)
    L.ret(0)


@libc("CVPixelBufferPoolCreatePixelBuffer", "CVPixelBufferPoolCreatePixelBufferWithAuxAttributes")
def _from_pool(L):
    R = _R(L)
    width, height, kind = R.state.get(L.arg(1), (0, 0, 0))
    if not width or not height:
        return L.ret(-6661)
    L.m.put_u64(L.arg(2 if L.stub_kind.endswith("PixelBuffer") else 3), new_pixels(R, width, height, kind))
    L.ret(0)


@libc("CVBufferGetAttachment", "CVBufferCopyAttachment", "CVBufferGetAttachments", "CVBufferSetAttachment", "CVBufferRemoveAttachment",
      "CVBufferPropagateAttachments")
def _attachments(L):
    st: Dict[tuple, int] = _R(L).data_cells.setdefault("cvattachments", {})
    if L.stub_kind == "CVBufferSetAttachment":
        st[(L.arg(0), _str(_R(L), L.arg(1)))] = L.arg(2)
    elif L.stub_kind.endswith("Attachment") and "Remove" not in L.stub_kind:
        L.ret(st.get((L.arg(0), _str(_R(L), L.arg(1))), 0))
    else:
        L.ret(0)


# ======================================================================= blocks and samples

class Sample(NamedTuple):
    block: int = 0
    image: int = 0
    format: int = 0
    count: int = 1
    duration: Time = Time()
    start: Time = Time()
    decoded: Time = Time()


def _block_bytes(R: Runtime, obj: int) -> bytes:
    at, size = R.state.get(obj, (0, 0))
    return R.m.read(at, size) if size else b""


@libc("CMBlockBufferCreateWithMemoryBlock")
def _new_block(L):
    """(allocator, memory, its size, its allocator, custom source, offset, size, flags, CMBlockBufferRef *)"""
    R = _R(L)
    at = L.arg(1) or L.malloc_(max(16, L.arg(2)))
    obj = R.alloc(R.host("CMBlockBuffer"))
    R.state[obj] = (at + L.arg(5), L.arg(6))
    L.m.put_u64(L.m.u64(L.m.sp), obj)
    L.ret(0)


@libc("CMBlockBufferGetDataLength")
def _block_size(L):
    L.ret(_R(L).state.get(L.arg(0), (0, 0))[1])


@libc("CMBlockBufferCopyDataBytes")
def _block_copy(L):
    """(block, offset, size, destination)"""
    data = _block_bytes(_R(L), L.arg(0))[L.arg(1): L.arg(1) + L.arg(2)]
    if len(data) < L.arg(2):
        return L.ret(-12702)                                        # kCMBlockBufferBadOffsetParameterErr
    L.m.write(L.arg(3), data)
    L.ret(0)


@libc("CMBlockBufferReplaceDataBytes")
def _block_replace(L):
    at, size = _R(L).state.get(L.arg(1), (0, 0))
    if L.arg(2) + L.arg(3) > size:
        return L.ret(-12702)
    L.m.write(at + L.arg(2), L.m.read(L.arg(0), L.arg(3)))
    L.ret(0)


@libc("CMBlockBufferGetDataPointer")
def _block_pointer(L):
    """(block, offset, *size there, *size, char **)"""
    at, size = _R(L).state.get(L.arg(0), (0, 0))
    for out, value in ((L.arg(2), size - L.arg(1)), (L.arg(3), size), (L.arg(4), at + L.arg(1))):
        if out:
            L.m.put_u64(out, value)
    L.ret(0)


def _sample(L) -> Sample:
    st = _R(L).state.get(L.arg(0))
    return st if isinstance(st, Sample) else Sample()


for _n, _get in (("CMSampleBufferGetDataBuffer", lambda s: s.block), ("CMSampleBufferGetImageBuffer", lambda s: s.image),
                 ("CMSampleBufferGetFormatDescription", lambda s: s.format), ("CMSampleBufferGetNumSamples", lambda s: s.count),
                 ("CMSampleBufferDataIsReady", lambda s: 1), ("CMSampleBufferIsValid", lambda s: 1)):
    libc(_n)(lambda L, get=_get: L.ret(get(_sample(L))))

for _n, _get in (("CMSampleBufferGetDuration", lambda s: s.duration), ("CMSampleBufferGetPresentationTimeStamp", lambda s: s.start),
                 ("CMSampleBufferGetDecodeTimeStamp", lambda s: s.decoded)):
    libc(_n)(lambda L, get=_get: give_time(L, get(_sample(L))))


@libc("CMSampleBufferCreateReadyWithImageBuffer")
def _sample_of_image(L):
    """(allocator, image, format, timing, CMSampleBufferRef *): the timing is how long, when shown, when decoded."""
    R = _R(L)
    obj = R.alloc(R.host("CMSampleBuffer"))
    times = [read_time(L, L.arg(3) + 24 * i) for i in range(3)] if L.arg(3) else [Time()] * 3
    R.state[obj] = Sample(0, L.arg(1), L.arg(2), 1, *times)
    L.m.put_u64(L.arg(4), obj)
    L.ret(0)


@libc("CMSampleBufferGetSampleAttachmentsArray")
def _sample_attachments(L):
    R = _R(L)
    known = R.data_cells.setdefault("sample_attachments", {})
    if L.arg(0) not in known and L.arg(1):
        known[L.arg(0)] = new_array(R, [new_dictionary(R, [], True) for _ in range(_sample(L).count)])
    L.ret(known.get(L.arg(0), 0))


@libc("CMVideoFormatDescriptionCreateForImageBuffer")
def _format_of(L):
    R = _R(L)
    obj = R.alloc(R.host("CMFormatDescription"))
    p = pixels(L, 1)
    R.state[obj] = (p.width, p.height, p.format)
    L.m.put_u64(L.arg(2), obj)
    L.ret(0)


@libc("CMVideoFormatDescriptionGetDimensions")
def _format_size(L):
    width, height, _kind = _R(L).state.get(L.arg(0), (0, 0, 0))
    L.ret(height << 32 | width)


@libc("CMFormatDescriptionGetMediaSubType")
def _format_kind(L):
    L.ret(_R(L).state.get(L.arg(0), (0, 0, 0))[2])


@libc("CMVideoFormatDescriptionGetHEVCParameterSetAtIndex", "CMVideoFormatDescriptionGetH264ParameterSetAtIndex",
      "CMVideoFormatDescriptionCreateFromHEVCParameterSets", "CMVideoFormatDescriptionCreateFromH264ParameterSets")
def _no_parameters(L):
    L.ret(-12712)                                                   # kCMFormatDescriptionError_InvalidParameter


# ======================================================================= VideoToolbox: no coders

@libc("VTCompressionSessionCreate", "VTDecompressionSessionCreate")
def _no_coder(L):
    out = L.m.u64(L.m.sp + 8) if L.stub_kind.startswith("VTC") else L.arg(5)
    if out:
        L.m.put_u64(out, 0)
    L.ret(-12908 if L.stub_kind.startswith("VTC") else -12906)      # kVTCouldNotFindVideoEncoderErr, ...DecoderErr


@libc("VTCompressionSessionCompleteFrames", "VTCompressionSessionEncodeFrame", "VTCompressionSessionPrepareToEncodeFrames",
      "VTDecompressionSessionDecodeFrame", "VTSessionSetProperty", "VTDecompressionSessionWaitForAsynchronousFrames", "VTSessionCopyProperty")
def _no_session(L):
    L.ret(-12903)                                                   # kVTInvalidSessionErr


@libc("VTCompressionSessionInvalidate", "VTDecompressionSessionInvalidate")
def _end_session(L):
    pass


for _n, _text in (("kCVPixelBufferPixelFormatTypeKey", "PixelFormatType"), ("kCVPixelBufferWidthKey", "Width"),
                  ("kCVPixelBufferHeightKey", "Height"), ("kCVPixelBufferIOSurfacePropertiesKey", "IOSurfaceProperties"),
                  ("kCVPixelBufferMetalCompatibilityKey", "MetalCompatibility"), ("kCVPixelBufferCGImageCompatibilityKey", "CGImageCompatibility"),
                  ("kCVPixelBufferCGBitmapContextCompatibilityKey", "CGBitmapContextCompatibility"),
                  ("kCVPixelBufferBytesPerRowAlignmentKey", "BytesPerRowAlignment"), ("kCVPixelBufferPoolMinimumBufferCountKey", "MinimumBufferCount"),
                  ("kCMSampleAttachmentKey_NotSync", "NotSync"), ("kCMSampleAttachmentKey_DependsOnOthers", "DependsOnOthers")):
    def _provide(R: Runtime, text=_text) -> int:
        cell = R.m.alloc_data(8)
        R.m.put_u64(cell, new_string(R, text))
        return cell
    data_provider("_" + _n)(_provide)

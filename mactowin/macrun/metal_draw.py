"""Metal's drawing: descriptors of pipelines and passes, depth and stencil states, the render command encoder.

See metal.py, and tools/macrun-metal/src/draw.rs for the order of the numbers each call hands over.
"""

from __future__ import annotations

import ctypes
import struct
import sys
from typing import List

from .metal import (_U32, _dev, _enc, _error_out, _more, _check, answer_made, backend, describe, items, new_encoder, props,
                    resource_handle, use_buffer, use_texture)
from .objc import Runtime, classmethod_, host_class, method

for _n in ("MTLRenderPipelineDescriptor", "MTLRenderPipelineColorAttachmentDescriptor", "MTLVertexDescriptor",
           "MTLVertexAttributeDescriptor", "MTLVertexBufferLayoutDescriptor", "MTLRenderPassDescriptor",
           "MTLRenderPassAttachmentDescriptor", "MTLDepthStencilDescriptor", "MTLStencilDescriptor",
           "MTLRenderPassSampleBufferAttachmentDescriptor", "MTLStageInputOutputDescriptor"):
    host_class(_n, "NSObject")
for _n in ("Color", "Depth", "Stencil"):
    host_class(f"MTLRenderPass{_n}AttachmentDescriptor", "MTLRenderPassAttachmentDescriptor")

DYNAMIC = 0xFFFFFFFFFFFFFFFF                               # MTLBufferLayoutStrideDynamic

describe("MTLRenderPipelineColorAttachmentDescriptor", pixelFormat=("I", 0), blendingEnabled=("b", False),
         sourceRGBBlendFactor=("I", 1), destinationRGBBlendFactor=("I", 0), rgbBlendOperation=("I", 0), sourceAlphaBlendFactor=("I", 1),
         destinationAlphaBlendFactor=("I", 0), alphaBlendOperation=("I", 0), writeMask=("I", 15))
describe("MTLVertexAttributeDescriptor", format=("I", 0), offset=("I", 0), bufferIndex=("I", 0))
describe("MTLVertexBufferLayoutDescriptor", stride=("I", 0), stepFunction=("I", 1), stepRate=("I", 1))
describe("MTLVertexDescriptor", layouts=("[MTLVertexBufferLayoutDescriptor", 0), attributes=("[MTLVertexAttributeDescriptor", 0))
describe("MTLStageInputOutputDescriptor", layouts=("[MTLVertexBufferLayoutDescriptor", 0), attributes=("[MTLVertexAttributeDescriptor", 0),
         indexType=("I", 0), indexBufferIndex=("I", 0))
describe("MTLRenderPipelineDescriptor", label=("@", 0), vertexFunction=("@", 0), fragmentFunction=("@", 0),
         vertexDescriptor=("+MTLVertexDescriptor", 0), sampleCount=("I", 1), rasterSampleCount=("I", 1),
         alphaToCoverageEnabled=("b", False), alphaToOneEnabled=("b", False), rasterizationEnabled=("b", True),
         maxVertexAmplificationCount=("I", 1), colorAttachments=("[MTLRenderPipelineColorAttachmentDescriptor", 0),
         depthAttachmentPixelFormat=("I", 0), stencilAttachmentPixelFormat=("I", 0), inputPrimitiveTopology=("I", 0),
         tessellationPartitionMode=("I", 0), maxTessellationFactor=("I", 16), tessellationFactorScaleEnabled=("b", False),
         tessellationFactorFormat=("I", 0), tessellationControlPointIndexType=("I", 0), tessellationFactorStepFunction=("I", 0),
         tessellationOutputWindingOrder=("I", 0), vertexBuffers=("[MTLPipelineBufferDescriptor", 0),
         fragmentBuffers=("[MTLPipelineBufferDescriptor", 0), supportIndirectCommandBuffers=("b", False), binaryArchives=("@", 0),
         vertexPreloadedLibraries=("@", 0), fragmentPreloadedLibraries=("@", 0), vertexLinkedFunctions=("@", 0),
         fragmentLinkedFunctions=("@", 0), supportAddingVertexBinaryFunctions=("b", False), shaderValidation=("I", 0),
         supportAddingFragmentBinaryFunctions=("b", False), maxVertexCallStackDepth=("I", 1), maxFragmentCallStackDepth=("I", 1))
_ATTACHMENT = dict(texture=("@", 0), level=("I", 0), slice=("I", 0), depthPlane=("I", 0), resolveTexture=("@", 0),
                   resolveLevel=("I", 0), resolveSlice=("I", 0), resolveDepthPlane=("I", 0), storeActionOptions=("I", 0))
describe("MTLRenderPassColorAttachmentDescriptor", **_ATTACHMENT, loadAction=("I", 0), storeAction=("I", 1),
         clearColor=("r", (0.0, 0.0, 0.0, 1.0)))
describe("MTLRenderPassDepthAttachmentDescriptor", **_ATTACHMENT, loadAction=("I", 2), storeAction=("I", 0),
         clearDepth=("d", 1.0), depthResolveFilter=("I", 0))
describe("MTLRenderPassStencilAttachmentDescriptor", **_ATTACHMENT, loadAction=("I", 2), storeAction=("I", 0),
         clearStencil=("i", 0), stencilResolveFilter=("I", 0))
describe("MTLRenderPassSampleBufferAttachmentDescriptor", sampleBuffer=("@", 0), startOfVertexSampleIndex=("I", 0),
         endOfVertexSampleIndex=("I", 0), startOfFragmentSampleIndex=("I", 0), endOfFragmentSampleIndex=("I", 0))
describe("MTLRenderPassDescriptor", colorAttachments=("[MTLRenderPassColorAttachmentDescriptor", 0),
         depthAttachment=("+MTLRenderPassDepthAttachmentDescriptor", 0), stencilAttachment=("+MTLRenderPassStencilAttachmentDescriptor", 0),
         visibilityResultBuffer=("@", 0), renderTargetArrayLength=("I", 0), imageblockSampleLength=("I", 0),
         threadgroupMemoryLength=("I", 0), tileWidth=("I", 0), tileHeight=("I", 0), defaultRasterSampleCount=("I", 0),
         renderTargetWidth=("I", 0), renderTargetHeight=("I", 0), rasterizationRateMap=("@", 0), visibilityResultType=("I", 0),
         sampleBufferAttachments=("[MTLRenderPassSampleBufferAttachmentDescriptor", 0))
describe("MTLStencilDescriptor", stencilCompareFunction=("I", 7), stencilFailureOperation=("I", 0), depthFailureOperation=("I", 0),
         depthStencilPassOperation=("I", 0), readMask=("i", 0xFFFFFFFF), writeMask=("i", 0xFFFFFFFF))
describe("MTLDepthStencilDescriptor", label=("@", 0), depthCompareFunction=("I", 7), depthWriteEnabled=("b", False),
         frontFaceStencil=("+MTLStencilDescriptor", 0), backFaceStencil=("+MTLStencilDescriptor", 0))


@classmethod_("MTLVertexDescriptor", "vertexDescriptor")
@classmethod_("MTLRenderPassDescriptor", "renderPassDescriptor")
def _new_descriptor(R, cls, sel):
    R.ret(R.send(R.send(cls, "alloc"), "init"))


@method("MTLRenderPipelineDescriptor", "setSampleCount:", "setRasterSampleCount:")
def _set_samples(R, obj, sel):
    props(R, obj).update(sampleCount=R.x(2), rasterSampleCount=R.x(2))


# ======================================================================= states

def pipeline_words(R: Runtime, d: dict) -> List[int]:
    def function(obj):
        st = R.state.get(obj) if obj else None
        return st[0] if st else 0
    out = [function(d["vertexFunction"]), function(d["fragmentFunction"]), d["rasterSampleCount"], d["alphaToCoverageEnabled"],
           d["alphaToOneEnabled"], d["rasterizationEnabled"], d["inputPrimitiveTopology"], d["depthAttachmentPixelFormat"],
           d["stencilAttachmentPixelFormat"]]
    colors = [(i, props(R, c)) for i, c in sorted(items(R, d["colorAttachments"]).items()) if props(R, c)["pixelFormat"]]
    out.append(len(colors))
    for i, c in colors:
        out += [i, c["pixelFormat"], c["blendingEnabled"], c["sourceRGBBlendFactor"], c["destinationRGBBlendFactor"], c["rgbBlendOperation"],
                c["sourceAlphaBlendFactor"], c["destinationAlphaBlendFactor"], c["alphaBlendOperation"], c["writeMask"]]
    v = props(R, d["vertexDescriptor"]) if d["vertexDescriptor"] else None
    attributes = [(i, a) for i, a in ((i, props(R, a)) for i, a in sorted(items(R, v["attributes"]).items())) if a["format"]] if v else []
    used = {a["bufferIndex"] for _i, a in attributes}
    layouts = [(i, props(R, la)) for i, la in sorted(items(R, v["layouts"]).items()) if i in used] if v else []
    out.append(len(layouts))
    for i, la in layouts:
        out += [i, la["stride"] if la["stride"] == DYNAMIC else la["stride"] & 0xFFFFFFFF, la["stepFunction"], la["stepRate"]]
    out.append(len(attributes))
    for i, a in attributes:
        out += [i, a["format"], a["offset"], a["bufferIndex"]]
    return out


@method("_MTLDevice", "newRenderPipelineStateWithDescriptor:error:", "newRenderPipelineStateWithDescriptor:completionHandler:",
        "newRenderPipelineStateWithDescriptor:options:completionHandler:",
        "newRenderPipelineStateWithDescriptor:options:reflection:error:")
def _device_render_pipeline(R, obj, sel):
    d = props(R, R.x(2))
    if sel.endswith("reflection:error:") and R.x(4):
        R.m.put_u64(R.x(4), 0)

    def made(error):
        handle = backend(R).words("m2v_new_render_pipeline", [_dev(R, obj).handle], pipeline_words(R, d))
        if not handle:
            message = backend(R).error()
            sys.stderr.write(f"[metal] render pipeline: {message}\n")
            _error_out(R, error, message)
            return 0
        pso = R.alloc(R.host("_MTLRenderPipelineState"))
        R.state[pso] = handle
        R.state[("device", pso)] = obj
        return pso
    answer_made(R, sel, made)


@method("_MTLRenderPipelineState", "supportIndirectCommandBuffers", "maxTotalThreadsPerThreadgroup", "imageblockSampleLength",
        "threadgroupSizeMatchesTileSize")
def _pipeline_zero(R, obj, sel):
    R.ret(0)


@method("_MTLDevice", "newDepthStencilStateWithDescriptor:")
def _device_depth_stencil(R, obj, sel):
    d = props(R, R.x(2))
    words = [d["depthCompareFunction"], d["depthWriteEnabled"]]
    for face in ("frontFaceStencil", "backFaceStencil"):
        s = props(R, d[face]) if d[face] else {"stencilCompareFunction": 7, "stencilFailureOperation": 0, "depthFailureOperation": 0,
                                               "depthStencilPassOperation": 0, "readMask": 0xFFFFFFFF, "writeMask": 0xFFFFFFFF}
        words += [s["stencilCompareFunction"], s["stencilFailureOperation"], s["depthFailureOperation"], s["depthStencilPassOperation"],
                  s["readMask"], s["writeMask"]]
    handle = backend(R).words("m2v_new_depth_stencil", [_dev(R, obj).handle], words)
    if not _check(R, handle, "newDepthStencilState"):
        return R.ret(0)
    st = R.alloc(R.host("_MTLDepthStencilState"))
    R.state[st] = handle
    R.state[("device", st)] = obj
    R.ret(st)


# ======================================================================= the render command encoder

@method("_MTLCommandBuffer", "renderCommandEncoderWithDescriptor:")
def _cb_render_encoder(R, obj, sel):
    d = props(R, R.x(2))
    enc = new_encoder(R, obj, "_MTLRenderCommandEncoder", 0)
    e, parts = _enc(R, enc), []
    if d["colorAttachments"]:
        parts += [(i, props(R, c)) for i, c in sorted(items(R, d["colorAttachments"]).items())]
    parts += [(which, props(R, d[name])) for which, name in ((8, "depthAttachment"), (9, "stencilAttachment")) if d[name]]
    parts = [(which, a) for which, a in parts if a["texture"]]
    words = [d["renderTargetWidth"], d["renderTargetHeight"], d["renderTargetArrayLength"], d["defaultRasterSampleCount"],
             use_buffer(R, e, d["visibilityResultBuffer"]), len(parts)]
    for which, a in parts:
        clear = a["clearColor"] if which < 8 else (float(a["clearDepth"] if which == 8 else a["clearStencil"]), 0.0, 0.0, 0.0)
        words += [which, use_texture(R, e, a["texture"]), a["level"], a["slice"], a["depthPlane"], a["loadAction"], a["storeAction"],
                  use_texture(R, e, a["resolveTexture"]), a["resolveLevel"], a["resolveSlice"], a["resolveDepthPlane"],
                  *(float(v) for v in clear), a.get("depthResolveFilter", a.get("stencilResolveFilter", 0))]
    e.handle = backend(R).words("m2v_render_encoder", [R.state[obj].handle], words)
    R.ret(enc if _check(R, e.handle, "renderCommandEncoder") else 0)


def draw(R: Runtime, obj: int, op: int, args, what: str, data: bytes = b"") -> None:
    e = _enc(R, obj)
    if e.handle:
        _check(R, backend(R).words("m2v_render_op", [e.handle, _U32(op)], args, data, ctypes.c_size_t(len(data))), what)


@method("_MTLRenderCommandEncoder", "setRenderPipelineState:")
def _render_pipeline(R, obj, sel):
    if R.x(2):
        draw(R, obj, 0, [R.state[R.x(2)]], sel)


def _single(R: Runtime, i: int) -> float:
    return struct.unpack("<f", struct.pack("<d", R.d(i))[:4])[0]


def _stage(number: int, name: str) -> None:
    @method("_MTLRenderCommandEncoder", f"set{name}Buffer:offset:atIndex:")
    def _buffer(R, obj, sel):
        draw(R, obj, 1, [number, use_buffer(R, _enc(R, obj), R.x(2)), R.x(3), R.x(4)], sel)

    @method("_MTLRenderCommandEncoder", f"set{name}Buffers:offsets:withRange:")
    def _buffers(R, obj, sel):
        at, offsets, first, n = R.x(2), R.x(3), R.x(4), R.x(5)
        for i in range(n):
            draw(R, obj, 1, [number, use_buffer(R, _enc(R, obj), R.m.u64(at + 8 * i)), R.m.u64(offsets + 8 * i), first + i], sel)

    @method("_MTLRenderCommandEncoder", f"set{name}BufferOffset:atIndex:")
    def _offset(R, obj, sel):
        draw(R, obj, 2, [number, R.x(2), R.x(3)], sel)

    @method("_MTLRenderCommandEncoder", f"set{name}Bytes:length:atIndex:")
    def _bytes(R, obj, sel):
        draw(R, obj, 3, [number, R.x(4)], sel, R.m.read(R.x(2), R.x(3)))

    @method("_MTLRenderCommandEncoder", f"set{name}Texture:atIndex:")
    def _texture(R, obj, sel):
        draw(R, obj, 4, [number, use_texture(R, _enc(R, obj), R.x(2)), R.x(3)], sel)

    @method("_MTLRenderCommandEncoder", f"set{name}Textures:withRange:")
    def _textures(R, obj, sel):
        at, first, n = R.x(2), R.x(3), R.x(4)
        for i in range(n):
            draw(R, obj, 4, [number, use_texture(R, _enc(R, obj), R.m.u64(at + 8 * i)), first + i], sel)

    @method("_MTLRenderCommandEncoder", f"set{name}SamplerState:atIndex:")
    def _sampler(R, obj, sel):
        draw(R, obj, 5, [number, R.state[R.x(2)] if R.x(2) else 0, R.x(3)], sel)

    @method("_MTLRenderCommandEncoder", f"set{name}SamplerStates:withRange:")
    def _samplers(R, obj, sel):
        at, first, n = R.x(2), R.x(3), R.x(4)
        for i in range(n):
            s = R.m.u64(at + 8 * i)
            draw(R, obj, 5, [number, R.state[s] if s else 0, first + i], sel)

    @method("_MTLRenderCommandEncoder", f"set{name}SamplerState:lodMinClamp:lodMaxClamp:atIndex:")
    def _sampler_clamped(R, obj, sel):
        draw(R, obj, 6, [number, R.state[R.x(2)] if R.x(2) else 0, R.x(3), _single(R, 0), _single(R, 1)], sel)


_stage(0, "Vertex")
_stage(1, "Fragment")


@method("_MTLRenderCommandEncoder", "setViewport:", "setViewports:count:")
def _render_viewport(R, obj, sel):
    n = R.x(3) if sel.endswith("count:") else 1
    draw(R, obj, 7, struct.unpack(f"<{6 * n}d", R.m.read(R.x(2), 48 * n)), sel)


@method("_MTLRenderCommandEncoder", "setScissorRect:", "setScissorRects:count:")
def _render_scissor(R, obj, sel):
    n = R.x(3) if sel.endswith("count:") else 1
    draw(R, obj, 8, struct.unpack(f"<{4 * n}Q", R.m.read(R.x(2), 32 * n)), sel)


@method("_MTLRenderCommandEncoder", "setCullMode:", "setFrontFacingWinding:", "setTriangleFillMode:", "setDepthClipMode:")
def _render_mode(R, obj, sel):
    draw(R, obj, {"setCullMode:": 9, "setFrontFacingWinding:": 10, "setTriangleFillMode:": 15, "setDepthClipMode:": 16}[sel], [R.x(2)], sel)


@method("_MTLRenderCommandEncoder", "setDepthStencilState:")
def _render_depth_stencil(R, obj, sel):
    draw(R, obj, 11, [R.state[R.x(2)] if R.x(2) else 0], sel)


@method("_MTLRenderCommandEncoder", "setStencilReferenceValue:", "setStencilFrontReferenceValue:backReferenceValue:")
def _render_stencil_reference(R, obj, sel):
    front = R.x(2) & 0xFFFFFFFF
    draw(R, obj, 12, [front, R.x(3) & 0xFFFFFFFF if "Front" in sel else front], sel)


@method("_MTLRenderCommandEncoder", "setBlendColorRed:green:blue:alpha:")
def _render_blend_color(R, obj, sel):
    draw(R, obj, 13, [_single(R, i) for i in range(4)], sel)


@method("_MTLRenderCommandEncoder", "setDepthBias:slopeScale:clamp:")
def _render_depth_bias(R, obj, sel):
    draw(R, obj, 14, [_single(R, i) for i in range(3)], sel)


@method("_MTLRenderCommandEncoder", "setVisibilityResultMode:offset:")
def _render_visibility(R, obj, sel):
    draw(R, obj, 17, [R.x(2), R.x(3)], sel)


@method("_MTLRenderCommandEncoder", "drawPrimitives:vertexStart:vertexCount:", "drawPrimitives:vertexStart:vertexCount:instanceCount:",
        "drawPrimitives:vertexStart:vertexCount:instanceCount:baseInstance:")
def _render_draw(R, obj, sel):
    n = sel.count(":")
    draw(R, obj, 18, [R.x(2), R.x(3), R.x(4), R.x(5) if n > 3 else 1, R.x(6) if n > 4 else 0], sel)


@method("_MTLRenderCommandEncoder", "drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferOffset:",
        "drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferOffset:instanceCount:",
        "drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferOffset:instanceCount:baseVertex:baseInstance:")
def _render_draw_indexed(R, obj, sel):
    more = _more(R, 2) if sel.endswith("baseInstance:") else [0, 0]
    draw(R, obj, 19, [R.x(2), R.x(3), R.x(4), use_buffer(R, _enc(R, obj), R.x(5)), R.x(6), R.x(7) if "instance" in sel else 1, *more], sel)


@method("_MTLRenderCommandEncoder", "drawPrimitives:indirectBuffer:indirectBufferOffset:")
def _render_draw_indirect(R, obj, sel):
    draw(R, obj, 20, [R.x(2), use_buffer(R, _enc(R, obj), R.x(3)), R.x(4)], sel)


@method("_MTLRenderCommandEncoder",
        "drawIndexedPrimitives:indexType:indexBuffer:indexBufferOffset:indirectBuffer:indirectBufferOffset:")
def _render_draw_indexed_indirect(R, obj, sel):
    e = _enc(R, obj)
    draw(R, obj, 21, [R.x(2), R.x(3), use_buffer(R, e, R.x(4)), R.x(5), use_buffer(R, e, R.x(6)), R.x(7)], sel)


@method("_MTLRenderCommandEncoder", "useResource:usage:", "useResource:usage:stages:")
def _render_use(R, obj, sel):
    handle = resource_handle(R, _enc(R, obj), R.x(2))
    if handle:
        draw(R, obj, 22, [handle, R.x(3)], sel)


@method("_MTLRenderCommandEncoder", "useResources:count:usage:", "useResources:count:usage:stages:")
def _render_use_many(R, obj, sel):
    at, n, usage = R.x(2), R.x(3), R.x(4)
    for i in range(n):
        handle = resource_handle(R, _enc(R, obj), R.m.u64(at + 8 * i))
        if handle:
            draw(R, obj, 22, [handle, usage], sel)


@method("_MTLRenderCommandEncoder", "memoryBarrierWithScope:afterStages:beforeStages:", "memoryBarrierWithResources:count:afterStages:beforeStages:",
        "textureBarrier")
def _render_barrier(R, obj, sel):
    draw(R, obj, 23, [], sel)


@method("_MTLRenderCommandEncoder", "setColorStoreAction:atIndex:", "setDepthStoreAction:", "setStencilStoreAction:")
def _render_store(R, obj, sel):
    draw(R, obj, 24, [R.x(3) if sel.startswith("setColor") else 8 if "Depth" in sel else 9, R.x(2)], sel)


@method("_MTLRenderCommandEncoder", "useHeap:stages:", "useHeaps:count:stages:", "updateFence:afterStages:", "waitForFence:beforeStages:",
        "setColorStoreActionOptions:atIndex:", "setDepthStoreActionOptions:", "setStencilStoreActionOptions:", "setTessellationFactorScale:")
def _render_noop(R, obj, sel):
    pass


@method("_MTLRenderCommandEncoder", "tileWidth", "tileHeight")
def _render_tile(R, obj, sel):
    R.ret(32)

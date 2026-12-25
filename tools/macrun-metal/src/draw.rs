//! Drawing: textures, samplers, render pipelines, render passes and copies.
//!
//! Numbers are Metal's own (the raw values of its enumerations). A call with many arguments takes
//! them as an array of u64 words, floating-point ones as the bits of an f64.

use crate::{get, guarded, keep, Obj, Table};
use metal2vulkan::metal::{BlendFactor, BlendOperation, ColorWriteMask, PrimitiveTopologyClass, VertexFormat, VertexStepFunction};
use metal2vulkan::pipeline::{VertexAttributeDescriptor, VertexBufferLayoutDescriptor};
use metal2vulkan_runtime::{
    BlitOption, Buffer, BufferLayout, ClearColor, ColorAttachmentDescriptor, CullMode, DepthClipMode, DepthStencilDescriptor,
    DepthStencilState, Device, Error, HostBytes, IndexBuffer, IndexType, LoadAction, MultisampleDepthResolveFilter,
    NumberedSampler, PixelFormat, PrimitiveType, Region, RenderCommandEncoder, RenderPassDescriptor, RenderPipelineDescriptor,
    RenderPipelineState, Resource, ResourceUsage, SamplerDescriptor, SamplerState, ScissorRect, StageSource, StencilDescriptor,
    StorageMode, StoreAction, Texture, TextureDescriptor, TexturePlace, TextureSwizzle, TextureSwizzleChannels, TriangleFillMode,
    VertexDescriptor, Viewport, VisibilityResultMode, VisibilityResultType, Winding,
};
use std::cell::RefCell;
use std::collections::HashMap;

type Objects = HashMap<u64, Obj>;

fn said(e: Error) -> String {
    format!("{e}")
}

/// An enumeration's value from Metal's number.
fn raw<T: TryFrom<u32>>(n: u64) -> Result<T, String>
where
    T::Error: std::fmt::Display,
{
    T::try_from(n as u32).map_err(|e| format!("{e}"))
}

fn words<'a>(at: *const u64, count: usize) -> &'a [u64] {
    if count == 0 {
        return &[];
    }
    // SAFETY: the caller gives `count` words, which live through the call.
    unsafe { std::slice::from_raw_parts(at, count) }
}

/// Words read one after another.
struct Reader<'a>(&'a [u64], usize);

impl Reader<'_> {
    fn next(&mut self) -> Result<u64, String> {
        let value = *self.0.get(self.1).ok_or("too few arguments")?;
        self.1 += 1;
        Ok(value)
    }

    fn int(&mut self) -> Result<u32, String> {
        Ok(self.next()?.min(u32::MAX as u64) as u32)
    }

    fn flag(&mut self) -> Result<bool, String> {
        Ok(self.next()? != 0)
    }

    fn float(&mut self) -> Result<f64, String> {
        Ok(f64::from_bits(self.next()?))
    }

    fn enumeration<T: TryFrom<u32>>(&mut self) -> Result<T, String>
    where
        T::Error: std::fmt::Display,
    {
        raw(self.next()?)
    }

    fn triple(&mut self) -> Result<[u32; 3], String> {
        Ok([self.int()?, self.int()?, self.int()?])
    }

    fn rest(&self) -> usize {
        self.0.len() - self.1
    }
}

macro_rules! find {
    ($name:ident, $variant:ident, $ty:ty) => {
        fn $name(objects: &Objects, handle: u64) -> Result<Option<&$ty>, String> {
            match objects.get(&handle) {
                Some(Obj::$variant(v, ..)) => Ok(Some(v)),
                _ if handle == 0 => Ok(None),
                _ => Err(format!("handle {handle} is not a {}", stringify!($variant))),
            }
        }
    };
}
find!(buffer_of, Buffer, Buffer);
find!(texture_of, Texture, Texture);
find!(sampler_of, Sampler, SamplerState);
find!(depth_stencil_of, DepthStencil, DepthStencilState);
find!(render_pipeline_of, RenderPipeline, RenderPipelineState);

/// Indices for the samplers written in the shaders themselves, which a pipeline asks for as it is made.
pub struct SamplerIds {
    ready: RefCell<Vec<u32>>,
}

impl SamplerIds {
    pub fn of(t: &mut Table, device: &Device) -> Result<SamplerIds, String> {
        let mut ready = Vec::new();
        for _ in 0..32 {
            // Metal has 16 samplers a stage
            ready.push(t.samplers.take(device)?);
        }
        Ok(SamplerIds { ready: RefCell::new(ready) })
    }

    pub fn take(&self, wanted: &[NumberedSampler]) -> Result<Vec<u32>, Error> {
        let mut ready = self.ready.borrow_mut();
        Ok((0..wanted.len()).filter_map(|_| ready.pop()).collect())
    }

    /// The indices nobody asked for, back.
    pub fn done(self, t: &mut Table) {
        t.samplers.free.extend(self.ready.into_inner());
    }
}

// ------------------------------------------------------------------ textures

fn storage(n: u64) -> StorageMode {
    match n {
        1 => StorageMode::Managed,
        2 => StorageMode::Private,
        3 => StorageMode::Memoryless,
        _ => StorageMode::Shared,
    }
}

fn swizzle(r: &mut Reader) -> Result<TextureSwizzleChannels, String> {
    let (red, green, blue, alpha): (TextureSwizzle, TextureSwizzle, TextureSwizzle, TextureSwizzle) =
        (r.enumeration()?, r.enumeration()?, r.enumeration()?, r.enumeration()?);
    let mut s = TextureSwizzleChannels::DEFAULT;
    (s.red, s.green, s.blue, s.alpha) = (red, green, blue, alpha);
    Ok(s)
}

/// type, pixelFormat, width, height, depth, mipmapLevelCount, sampleCount, arrayLength, usage, storageMode, swizzle (4)
fn texture_descriptor(r: &mut Reader) -> Result<TextureDescriptor, String> {
    let mut d = TextureDescriptor::new(r.enumeration()?, r.enumeration()?, r.int()?, r.int()?);
    d.depth = r.int()?.max(1);
    d.mipmap_level_count = r.int()?.max(1);
    d.sample_count = r.int()?.max(1);
    d.array_length = r.int()?.max(1);
    d.usage = r.enumeration()?;
    d.storage_mode = storage(r.next()?);
    d.swizzle = swizzle(r)?;
    Ok(d)
}

fn made(t: &mut Table, index: u32, texture: Result<Texture, Error>) -> Result<u64, String> {
    match texture {
        Ok(texture) => Ok(keep(t, Obj::Texture(texture, Some(index)))),
        Err(e) => {
            t.textures.free.push(index);
            Err(said(e))
        }
    }
}

/// `newTextureWithDescriptor:`.
#[no_mangle]
pub extern "C" fn m2v_new_texture(device: u64, args: *const u64, count: usize) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let descriptor = texture_descriptor(&mut Reader(words(args, count), 0))?;
        let index = t.textures.take(&d)?;
        let texture = d.new_texture(&descriptor, Some(index));
        made(t, index, texture)
    })
}

/// `newTextureWithDescriptor:offset:bytesPerRow:` of a buffer: the descriptor's words, the offset, the bytes a row.
#[no_mangle]
pub extern "C" fn m2v_buffer_texture(device: u64, buffer: u64, args: *const u64, count: usize) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let b = buffer_of(&t.objects, buffer)?.ok_or("no buffer")?.clone();
        let mut r = Reader(words(args, count), 0);
        let descriptor = texture_descriptor(&mut r)?;
        let (offset, row) = (r.next()?, r.next()?);
        let index = t.textures.take(&d)?;
        let texture = b.new_texture(&descriptor, Some(index), offset, row);
        made(t, index, texture)
    })
}

/// `newTextureViewWithPixelFormat:textureType:levels:slices:swizzle:`:
/// pixelFormat, type, first level, levels, first slice, slices, swizzle (4)
#[no_mangle]
pub extern "C" fn m2v_texture_view(device: u64, texture: u64, args: *const u64, count: usize) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let source = texture_of(&t.objects, texture)?.ok_or("no texture")?.clone();
        let mut r = Reader(words(args, count), 0);
        let (format, kind) = (r.enumeration()?, r.enumeration()?);
        let (level, levels, slice, slices) = (r.int()?, r.int()?, r.int()?, r.int()?);
        let channels = swizzle(&mut r)?;
        let index = t.textures.take(&d)?;
        let view = source.new_texture_view_with_swizzle(format, kind, level..level + levels, slice..slice + slices, channels, Some(index));
        made(t, index, view)
    })
}

/// x, y, z, width, height, depth, level, slice, bytes a row, bytes an image
fn region(r: &mut Reader) -> Result<(Region, u32, u32, u64, u64), String> {
    Ok((Region { origin: r.triple()?, size: r.triple()? }, r.int()?, r.int()?, r.next()?, r.next()?))
}

/// `replaceRegion:mipmapLevel:slice:withBytes:bytesPerRow:bytesPerImage:`.
#[no_mangle]
pub extern "C" fn m2v_texture_write(texture: u64, args: *const u64, count: usize, bytes: *const u8, len: usize) -> u32 {
    guarded(|t| {
        let (area, level, slice, row, image) = region(&mut Reader(words(args, count), 0))?;
        let texture = texture_of(&t.objects, texture)?.ok_or("no texture")?;
        // SAFETY: the caller gives `len` bytes, which live through the call.
        let data = unsafe { HostBytes::from_raw(bytes, len) };
        texture.replace_region(area, level, slice, data, row, image).map_err(said).map(|()| 1)
    })
}

/// `getBytes:bytesPerRow:bytesPerImage:fromRegion:mipmapLevel:slice:`.
#[no_mangle]
pub extern "C" fn m2v_texture_read(texture: u64, args: *const u64, count: usize, bytes: *mut u8, len: usize) -> u32 {
    guarded(|t| {
        let (area, level, slice, row, image) = region(&mut Reader(words(args, count), 0))?;
        let texture = texture_of(&t.objects, texture)?.ok_or("no texture")?;
        // SAFETY: the caller gives `len` bytes to write.
        let data = unsafe { std::slice::from_raw_parts_mut(bytes, len) };
        texture.get_bytes(data, row, image, area, level, slice).map_err(said).map(|()| 1)
    })
}

/// The index in a texture's or a sampler's `gpuResourceID`, and the word above it.
#[no_mangle]
pub extern "C" fn m2v_resource_id(handle: u64) -> u64 {
    guarded(|t| {
        let id = match t.objects.get(&handle) {
            Some(Obj::Texture(texture, _)) => texture.gpu_resource_id(),
            Some(Obj::Sampler(sampler, _)) => sampler.gpu_resource_id(),
            _ => return Err(format!("handle {handle} has no resource ID")),
        };
        Ok(id.index as u64 | (id.word as u64) << 32)
    })
}

// ------------------------------------------------------------------ states

/// `newSamplerStateWithDescriptor:`: min, mag, mip filter, s, t, r address mode, border colour, normalized coordinates,
/// lod min, lod max (floats), lod average, anisotropy, compare function
#[no_mangle]
pub extern "C" fn m2v_new_sampler(device: u64, args: *const u64, count: usize) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let mut r = Reader(words(args, count), 0);
        let mut s = SamplerDescriptor::new();
        (s.min_filter, s.mag_filter, s.mip_filter) = (r.enumeration()?, r.enumeration()?, r.enumeration()?);
        (s.s_address_mode, s.t_address_mode, s.r_address_mode) = (r.enumeration()?, r.enumeration()?, r.enumeration()?);
        s.border_color = r.enumeration()?;
        s.normalized_coordinates = r.flag()?;
        (s.lod_min_clamp, s.lod_max_clamp) = (r.float()? as f32, r.float()? as f32);
        s.lod_average = r.flag()?;
        s.max_anisotropy = r.int()?.max(1);
        s.compare_function = r.enumeration()?;
        let index = t.samplers.take(&d)?;
        match d.new_sampler_state(&s, index) {
            Ok(state) => Ok(keep(t, Obj::Sampler(state, index))),
            Err(e) => {
                t.samplers.free.push(index);
                Err(said(e))
            }
        }
    })
}

/// `newDepthStencilStateWithDescriptor:`: depth compare function, depth writes, then for the front and the back face:
/// compare function, stencil failure, depth failure, pass operation, read mask, write mask
#[no_mangle]
pub extern "C" fn m2v_new_depth_stencil(device: u64, args: *const u64, count: usize) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let mut r = Reader(words(args, count), 0);
        let face = |r: &mut Reader| -> Result<StencilDescriptor, String> {
            let mut s = StencilDescriptor::default();
            s.stencil_compare_function = r.enumeration()?;
            s.stencil_failure_operation = r.enumeration()?;
            s.depth_failure_operation = r.enumeration()?;
            s.depth_stencil_pass_operation = r.enumeration()?;
            s.read_mask = r.int()?;
            s.write_mask = r.int()?;
            Ok(s)
        };
        let mut s = DepthStencilDescriptor::default();
        s.depth_compare_function = r.enumeration()?;
        s.depth_write_enabled = r.flag()?;
        s.front_face_stencil = face(&mut r)?;
        s.back_face_stencil = face(&mut r)?;
        Ok(keep(t, Obj::DepthStencil(d.new_depth_stencil_state(&s))))
    })
}

fn format(n: u64) -> Result<Option<PixelFormat>, String> {
    if n == 0 {
        Ok(None)
    } else {
        raw(n).map(Some)
    }
}

/// `newRenderPipelineStateWithDescriptor:error:`: the vertex and the fragment function, sample count, alpha to coverage,
/// alpha to one, rasterization, topology class, depth and stencil format; how many colour attachments, each: index, format,
/// blending, source and destination colour factor, colour operation, the same three of alpha, write mask; how many vertex
/// buffer layouts, each: index, stride, step function, step rate; how many attributes, each: index, format, offset, buffer
#[no_mangle]
pub extern "C" fn m2v_new_render_pipeline(device: u64, args: *const u64, count: usize) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let mut r = Reader(words(args, count), 0);
        let vertex = r.next()?;
        let mut p = RenderPipelineDescriptor::new(StageSource::Function(get!(t, vertex, Function).clone()));
        let fragment = r.next()?;
        if fragment != 0 {
            p.fragment = Some(StageSource::Function(get!(t, fragment, Function).clone()));
        }
        p.raster_sample_count = r.int()?.max(1);
        p.alpha_to_coverage = r.flag()?;
        p.alpha_to_one = r.flag()?;
        p.rasterization_enabled = r.flag()?;
        p.input_primitive_topology = r.enumeration::<PrimitiveTopologyClass>()?;
        p.depth_format = format(r.next()?)?;
        p.stencil_format = format(r.next()?)?;
        for _ in 0..r.int()? {
            let index = r.next()? as usize;
            let mut c = ColorAttachmentDescriptor::new(r.enumeration()?);
            c.blending_enabled = r.flag()?;
            c.source_rgb_blend_factor = r.enumeration::<BlendFactor>()?;
            c.destination_rgb_blend_factor = r.enumeration()?;
            c.rgb_blend_operation = r.enumeration::<BlendOperation>()?;
            c.source_alpha_blend_factor = r.enumeration()?;
            c.destination_alpha_blend_factor = r.enumeration()?;
            c.alpha_blend_operation = r.enumeration()?;
            c.write_mask = r.enumeration::<ColorWriteMask>()?;
            *p.color_attachments.get_mut(index).ok_or("too many colour attachments")? = Some(c);
        }
        let mut v = VertexDescriptor::new();
        for _ in 0..r.int()? {
            let (index, stride) = (r.int()?, r.next()?);
            // (MTLBufferLayoutStrideDynamic is the largest number there is)
            let mut layout = VertexBufferLayoutDescriptor::new(if stride == u64::MAX { None } else { Some(stride as u32) });
            layout.step_function = r.enumeration::<VertexStepFunction>()?;
            layout.step_rate = r.int()?;
            v.layouts.insert(index, layout);
        }
        for _ in 0..r.int()? {
            let index = r.int()?;
            let format = r.enumeration::<VertexFormat>()?;
            v.attributes.insert(index, VertexAttributeDescriptor::new(format, r.int()?, r.int()?));
        }
        if !v.attributes.is_empty() {
            p.vertex_descriptor = Some(v);
        }
        let ids = SamplerIds::of(t, &d)?;
        let state = d.new_render_pipeline_state(&p, |wanted| ids.take(wanted)).map_err(said);
        ids.done(t);
        Ok(keep(t, Obj::RenderPipeline(state?)))
    })
}

// ------------------------------------------------------------------ render passes

fn load(n: u64) -> LoadAction {
    match n {
        1 => LoadAction::Load,
        2 => LoadAction::Clear,
        _ => LoadAction::DontCare,
    }
}

fn store(n: u64) -> StoreAction {
    match n {
        1 => StoreAction::Store,
        2 => StoreAction::MultisampleResolve,
        3 => StoreAction::StoreAndMultisampleResolve,
        4 => StoreAction::Unknown,
        5 => StoreAction::CustomSampleDepthStore,
        _ => StoreAction::DontCare,
    }
}

/// `renderCommandEncoderWithDescriptor:`: render target width, height, array length, default sample count, visibility
/// buffer; how many attachments, each: which (0 to 7, 8 depth, 9 stencil), texture, level, slice, depth plane, load action,
/// store action, resolve texture, its level, slice and depth plane, clear value (4 floats), resolve filter
#[no_mangle]
pub extern "C" fn m2v_render_encoder(command_buffer: u64, args: *const u64, count: usize) -> u64 {
    guarded(|t| {
        let mut r = Reader(words(args, count), 0);
        let mut p = RenderPassDescriptor::default();
        p.render_target_width = r.int()?;
        p.render_target_height = r.int()?;
        p.render_target_array_length = r.int()?;
        p.default_raster_sample_count = r.int()?;
        p.visibility_result_buffer = buffer_of(&t.objects, r.next()?)?.cloned();
        p.visibility_result_type = VisibilityResultType::Reset;
        for _ in 0..r.int()? {
            let which = r.next()? as usize;
            let texture = texture_of(&t.objects, r.next()?)?.cloned();
            let (level, slice, plane) = (r.int()?, r.int()?, r.int()?);
            let (load_action, store_action) = (load(r.next()?), store(r.next()?));
            let resolve = texture_of(&t.objects, r.next()?)?.cloned();
            let (resolve_level, resolve_slice, resolve_plane) = (r.int()?, r.int()?, r.int()?);
            let clear = [r.float()?, r.float()?, r.float()?, r.float()?];
            let filter = r.next()?;
            match which {
                8 => {
                    let a = &mut p.depth_attachment;
                    (a.texture, a.level, a.slice) = (texture, level, slice);
                    (a.load_action, a.store_action, a.clear_depth) = (load_action, store_action, clear[0]);
                    (a.resolve_texture, a.resolve_level, a.resolve_slice) = (resolve, resolve_level, resolve_slice);
                    a.resolve_depth_plane = resolve_plane;
                    a.depth_resolve_filter = match filter {
                        1 => MultisampleDepthResolveFilter::Min,
                        2 => MultisampleDepthResolveFilter::Max,
                        _ => MultisampleDepthResolveFilter::Sample0,
                    };
                }
                9 => {
                    let a = &mut p.stencil_attachment;
                    (a.texture, a.level, a.slice) = (texture, level, slice);
                    (a.load_action, a.store_action, a.clear_stencil) = (load_action, store_action, clear[0] as u32);
                    (a.resolve_texture, a.resolve_level, a.resolve_slice) = (resolve, resolve_level, resolve_slice);
                    a.resolve_depth_plane = resolve_plane;
                }
                _ => {
                    let a = p.color_attachments.get_mut(which).ok_or("too many colour attachments")?;
                    (a.texture, a.level, a.slice, a.depth_plane) = (texture, level, slice, plane);
                    (a.load_action, a.store_action) = (load_action, store_action);
                    a.clear_color = ClearColor::new(clear[0], clear[1], clear[2], clear[3]);
                    (a.resolve_texture, a.resolve_level, a.resolve_slice) = (resolve, resolve_level, resolve_slice);
                    a.resolve_depth_plane = resolve_plane;
                }
            }
        }
        let cb = get!(t, command_buffer, CommandBuffer);
        let e = cb.render_command_encoder(&p).map_err(said)?;
        Ok(keep(t, Obj::Render(Some(e))))
    })
}

fn usage(n: u64) -> ResourceUsage {
    let all = [(1, ResourceUsage::READ), (2, ResourceUsage::WRITE), (4, ResourceUsage::SAMPLE)];
    let mut asked = all.into_iter().filter(|(bit, _)| n & bit != 0).map(|(_, u)| u);
    let first = asked.next().unwrap_or(ResourceUsage::READ);
    asked.fold(first, |a, b| a | b)
}

fn resource(objects: &Objects, handle: u64) -> Result<Resource<'_>, String> {
    match objects.get(&handle) {
        Some(Obj::Buffer(b, _)) => Ok(Resource::Buffer(b)),
        Some(Obj::Texture(t, _)) => Ok(Resource::Texture(t)),
        _ => Err(format!("handle {handle} is not a resource")),
    }
}

fn render(e: &mut RenderCommandEncoder, objects: &Objects, op: u32, r: &mut Reader, bytes: &[u8]) -> Result<(), String> {
    let done = match op {
        0 => e.set_render_pipeline_state(render_pipeline_of(objects, r.next()?)?.ok_or("no render pipeline state")?),
        1 => {
            // stage (0 vertex, 1 fragment), buffer, offset, index
            let (stage, b, offset, index) = (r.next()?, buffer_of(objects, r.next()?)?, r.next()?, r.int()?);
            if stage == 0 { e.set_vertex_buffer(b, offset, index) } else { e.set_fragment_buffer(b, offset, index) }
        }
        2 => {
            let (stage, offset, index) = (r.next()?, r.next()?, r.int()?);
            if stage == 0 { e.set_vertex_buffer_offset(offset, index) } else { e.set_fragment_buffer_offset(offset, index) }
        }
        3 => {
            let (stage, index) = (r.next()?, r.int()?);
            if stage == 0 { e.set_vertex_bytes(bytes, index) } else { e.set_fragment_bytes(bytes, index) }
        }
        4 => {
            let (stage, texture, index) = (r.next()?, texture_of(objects, r.next()?)?, r.int()?);
            if stage == 0 { e.set_vertex_texture(texture, index) } else { e.set_fragment_texture(texture, index) }
        }
        5 => {
            let (stage, s, index) = (r.next()?, sampler_of(objects, r.next()?)?, r.int()?);
            if stage == 0 { e.set_vertex_sampler_state(s, index) } else { e.set_fragment_sampler_state(s, index) }
        }
        6 => {
            let (stage, s, index) = (r.next()?, sampler_of(objects, r.next()?)?, r.int()?);
            let (low, high) = (r.float()? as f32, r.float()? as f32);
            if stage == 0 {
                e.set_vertex_sampler_state_with_lod_clamps(s, low, high, index)
            } else {
                e.set_fragment_sampler_state_with_lod_clamps(s, low, high, index)
            }
        }
        7 => {
            let mut all = Vec::new();
            while r.rest() >= 6 {
                all.push(Viewport {
                    origin_x: r.float()?,
                    origin_y: r.float()?,
                    width: r.float()?,
                    height: r.float()?,
                    znear: r.float()?,
                    zfar: r.float()?,
                });
            }
            if let [one] = all[..] { e.set_viewport(one) } else { e.set_viewports(&all) }
        }
        8 => {
            let mut all = Vec::new();
            while r.rest() >= 4 {
                all.push(ScissorRect { x: r.next()?, y: r.next()?, width: r.next()?, height: r.next()? });
            }
            if let [one] = all[..] {
                e.set_scissor_rect(one);
                Ok(())
            } else {
                e.set_scissor_rects(&all)
            }
        }
        9 => {
            e.set_cull_mode(r.enumeration::<CullMode>()?);
            Ok(())
        }
        10 => {
            e.set_front_facing_winding(r.enumeration::<Winding>()?);
            Ok(())
        }
        11 => e.set_depth_stencil_state(depth_stencil_of(objects, r.next()?)?),
        12 => {
            e.set_stencil_front_back_reference_value(r.int()?, r.int()?);
            Ok(())
        }
        13 => {
            e.set_blend_color(r.float()? as f32, r.float()? as f32, r.float()? as f32, r.float()? as f32);
            Ok(())
        }
        14 => {
            e.set_depth_bias(r.float()? as f32, r.float()? as f32, r.float()? as f32);
            Ok(())
        }
        15 => e.set_triangle_fill_mode(r.enumeration::<TriangleFillMode>()?),
        16 => e.set_depth_clip_mode(r.enumeration::<DepthClipMode>()?),
        17 => {
            let mode = match r.next()? {
                1 => VisibilityResultMode::Boolean,
                2 => VisibilityResultMode::Counting,
                _ => VisibilityResultMode::Disabled,
            };
            e.set_visibility_result_mode(mode, r.next()?)
        }
        18 => {
            // primitive type, start, count, instances, first instance
            e.draw_primitives(r.enumeration::<PrimitiveType>()?, r.int()?, r.int()?, r.int()?, r.int()?)
        }
        19 => {
            // primitive type, count, index type, buffer, offset, instances, base vertex, first instance
            let (primitive, count) = (r.enumeration::<PrimitiveType>()?, r.int()?);
            let index_type = r.enumeration::<IndexType>()?;
            let buffer = buffer_of(objects, r.next()?)?.ok_or("no index buffer")?;
            let indices = IndexBuffer { buffer, offset: r.next()?, index_type };
            e.draw_indexed_primitives(primitive, count, indices, r.int()?, r.next()? as i64 as i32, r.int()?)
        }
        20 => {
            let primitive = r.enumeration::<PrimitiveType>()?;
            let buffer = buffer_of(objects, r.next()?)?.ok_or("no indirect buffer")?;
            e.draw_primitives_indirect(primitive, buffer, r.next()?)
        }
        21 => {
            let (primitive, index_type) = (r.enumeration::<PrimitiveType>()?, r.enumeration::<IndexType>()?);
            let buffer = buffer_of(objects, r.next()?)?.ok_or("no index buffer")?;
            let indices = IndexBuffer { buffer, offset: r.next()?, index_type };
            let indirect = buffer_of(objects, r.next()?)?.ok_or("no indirect buffer")?;
            e.draw_indexed_primitives_indirect(primitive, indices, indirect, r.next()?)
        }
        22 => e.use_resource(resource(objects, r.next()?)?, usage(r.next()?)),
        23 => e.memory_barrier(),
        24 => {
            // which attachment, store action
            let (which, action) = (r.next()? as usize, store(r.next()?));
            match which {
                8 => e.set_depth_store_action(action),
                9 => e.set_stencil_store_action(action),
                _ => e.set_color_store_action(action, which),
            }
        }
        _ => return Err(format!("render operation {op}")),
    };
    done.map_err(said)
}

/// One call of a render command encoder: `op`, its arguments, and for setBytes the bytes.
#[no_mangle]
pub extern "C" fn m2v_render_op(encoder: u64, op: u32, args: *const u64, count: usize, bytes: *const u8, len: usize) -> u32 {
    guarded(|t| {
        let Some(Obj::Render(slot)) = t.objects.get_mut(&encoder) else {
            return Err(format!("handle {encoder} is not a render encoder"));
        };
        let mut e = slot.take().ok_or("the encoder has ended")?;
        // SAFETY: the caller gives `len` bytes, which live through the call.
        let data = if len == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(bytes, len) } };
        let result = render(&mut e, &t.objects, op, &mut Reader(words(args, count), 0), data);
        t.objects.insert(encoder, Obj::Render(Some(e)));
        result.map(|()| 1)
    })
}

/// `endEncoding` of a render or a blit encoder.
#[no_mangle]
pub extern "C" fn m2v_draw_end(encoder: u64) -> u32 {
    guarded(|t| match t.objects.remove(&encoder) {
        Some(Obj::Render(Some(e))) => {
            e.end_encoding();
            Ok(1)
        }
        Some(Obj::Blit(Some(e))) => {
            e.end_encoding();
            Ok(1)
        }
        _ => Err("the encoder has ended".into()),
    })
}

// ------------------------------------------------------------------ copies

/// `blitCommandEncoder`.
#[no_mangle]
pub extern "C" fn m2v_blit_encoder(command_buffer: u64) -> u64 {
    guarded(|t| {
        let e = get!(t, command_buffer, CommandBuffer).blit_command_encoder().map_err(said)?;
        Ok(keep(t, Obj::Blit(Some(e))))
    })
}

fn place(r: &mut Reader) -> Result<TexturePlace, String> {
    Ok(TexturePlace { slice: r.int()?, level: r.int()?, origin: r.triple()? })
}

fn layout(r: &mut Reader) -> Result<BufferLayout, String> {
    Ok(BufferLayout { offset: r.next()?, bytes_per_row: r.next()?, bytes_per_image: r.next()? })
}

fn option(n: u64) -> BlitOption {
    match n & 3 {
        1 => BlitOption::DepthFromDepthStencil,
        2 => BlitOption::StencilFromDepthStencil,
        _ => BlitOption::None,
    }
}

/// One call of a blit command encoder.
#[no_mangle]
pub extern "C" fn m2v_blit_op(encoder: u64, op: u32, args: *const u64, count: usize) -> u32 {
    guarded(|t| {
        let Some(Obj::Blit(slot)) = t.objects.get_mut(&encoder) else {
            return Err(format!("handle {encoder} is not a blit encoder"));
        };
        let mut e = slot.take().ok_or("the encoder has ended")?;
        let mut run = || -> Result<(), String> {
            let r = &mut Reader(words(args, count), 0);
            let texture = |h: u64| texture_of(&t.objects, h)?.ok_or_else(|| "no texture".to_string());
            let buffer = |h: u64| buffer_of(&t.objects, h)?.ok_or_else(|| "no buffer".to_string());
            match op {
                // buffer, offset, buffer, offset, size
                0 => e.copy_from_buffer_to_buffer(buffer(r.next()?)?, r.next()?, buffer(r.next()?)?, r.next()?, r.next()?),
                // buffer, layout, size, texture, place, options
                1 => e.copy_from_buffer_with_options(
                    buffer(r.next()?)?,
                    layout(r)?,
                    r.triple()?,
                    texture(r.next()?)?,
                    place(r)?,
                    option(r.next()?),
                ),
                // texture, place, size, buffer, layout, options
                2 => e.copy_from_texture_to_buffer_with_options(
                    texture(r.next()?)?,
                    place(r)?,
                    r.triple()?,
                    buffer(r.next()?)?,
                    layout(r)?,
                    option(r.next()?),
                ),
                // texture, place, size, texture, place
                3 => e.copy_from_texture(texture(r.next()?)?, place(r)?, r.triple()?, texture(r.next()?)?, place(r)?),
                // buffer, offset, length, value
                4 => {
                    let (b, start, length) = (buffer(r.next()?)?, r.next()?, r.next()?);
                    e.fill_buffer(b, start..start + length, r.next()? as u8)
                }
                5 => e.generate_mipmaps(texture(r.next()?)?),
                6 => e.synchronize_resource(resource(&t.objects, r.next()?)?),
                _ => return Err(format!("blit operation {op}")),
            }
            .map_err(said)
        };
        let result = run();
        t.objects.insert(encoder, Obj::Blit(Some(e)));
        result.map(|()| 1)
    })
}

// ------------------------------------------------------------------ compute encoders, the rest

/// More calls of a compute command encoder: 0 texture (handle, index), 1 sampler (handle, index), 2 buffer offset (offset,
/// index), 3 threadgroup memory (length, index), 4 useResource (handle, usage), 5 memory barrier, 6 indirect dispatch
/// (buffer, offset, threads a threadgroup)
#[no_mangle]
pub extern "C" fn m2v_compute_op(encoder: u64, op: u32, args: *const u64, count: usize) -> u32 {
    guarded(|t| {
        crate::with_encoder(t, encoder, |e, objects| {
            let r = &mut Reader(words(args, count), 0);
            match op {
                0 => e.set_texture(texture_of(objects, r.next()?)?, r.int()?),
                1 => e.set_sampler_state(sampler_of(objects, r.next()?)?, r.int()?),
                2 => e.set_buffer_offset(r.next()?, r.int()?),
                3 => e.set_threadgroup_memory_length(r.int()?, r.int()?),
                4 => e.use_resource(resource(objects, r.next()?)?, usage(r.next()?)),
                5 => {
                    e.memory_barrier();
                    Ok(())
                }
                6 => {
                    let buffer = buffer_of(objects, r.next()?)?.ok_or("no indirect buffer")?;
                    e.dispatch_threadgroups_with_indirect_buffer(buffer, r.next()?, r.triple()?)
                }
                _ => return Err(format!("compute operation {op}")),
            }
            .map_err(said)
        })
    })
}

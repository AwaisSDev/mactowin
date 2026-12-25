//! A C interface over metal2vulkan's Metal runtime, for maclayer's macrun (Python, through ctypes).
//!
//! Every Metal object lives in a table and is named by a handle (a nonzero u64). Calls return 0
//! (or a null handle) on failure; `m2v_last_error` then has the message. The emulated program's
//! buffer bytes live in the emulator: macrun copies them into a buffer before each commit
//! (`m2v_buffer_write`) and back after completion (`m2v_buffer_read`).

mod draw;

use metal2vulkan::library::{FunctionConstantValue, FunctionConstantValues};
use metal2vulkan_runtime::{
    BlitCommandEncoder, Block, Buffer, CommandBuffer, CommandQueue, ComputeCommandEncoder, ComputePipelineDescriptor,
    ComputePipelineState, DepthStencilState, Device, DeviceOptions, DispatchType, FunctionDescriptor, IndexClass, Instance,
    Library, MemoryClass, RenderCommandEncoder, RenderPipelineState, SamplerState, StageSource, Texture,
};
use std::cell::RefCell;
use std::collections::HashMap;
use std::ffi::{c_char, CStr};
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::{LazyLock, Mutex};

enum Obj {
    Device(Device),
    Buffer(Buffer, Block),
    Library(Library),
    Function(FunctionDescriptor),
    Pipeline(ComputePipelineState),
    Queue(CommandQueue),
    CommandBuffer(CommandBuffer),
    Encoder(Option<ComputeCommandEncoder>),
    Texture(Texture, Option<u32>),
    Sampler(SamplerState, u32),
    DepthStencil(DepthStencilState),
    RenderPipeline(RenderPipelineState),
    Render(Option<RenderCommandEncoder>),
    Blit(Option<BlitCommandEncoder>),
}

/// The indices of one class (textures or samplers): granted by the device all at once, given out here.
struct Indices {
    class: IndexClass,
    granted: bool,
    next: u32,
    free: Vec<u32>,
}

impl Indices {
    const fn new(class: IndexClass) -> Indices {
        Indices { class, granted: false, next: 1, free: Vec::new() }
    }

    fn take(&mut self, device: &Device) -> Result<u32, String> {
        let range = self.class.range();
        if !self.granted {
            device.grant_indices(self.class, range.start, range.end - range.start).map_err(|e| format!("{e}"))?;
            self.granted = true;
            self.next = range.start;
        }
        if let Some(index) = self.free.pop() {
            return Ok(index);
        }
        if self.next >= range.end {
            return Err("too many textures or samplers".into());
        }
        self.next += 1;
        Ok(self.next - 1)
    }
}

struct Table {
    next: u64,
    objects: HashMap<u64, Obj>,
    instance: Option<Instance>,
    textures: Indices,
    samplers: Indices,
}

static TABLE: LazyLock<Mutex<Table>> =
    LazyLock::new(|| {
        Mutex::new(Table {
            next: 1,
            objects: HashMap::new(),
            instance: None,
            textures: Indices::new(IndexClass::Texture),
            samplers: Indices::new(IndexClass::Sampler),
        })
    });

thread_local! {
    static LAST_ERROR: RefCell<String> = const { RefCell::new(String::new()) };
}

fn fail<T: Default>(message: impl Into<String>) -> T {
    LAST_ERROR.with(|e| *e.borrow_mut() = message.into());
    T::default()
}

fn guarded<T: Default>(f: impl FnOnce(&mut Table) -> Result<T, String>) -> T {
    let mut table = match TABLE.lock() {
        Ok(t) => t,
        Err(poisoned) => poisoned.into_inner(),
    };
    match catch_unwind(AssertUnwindSafe(|| f(&mut table))) {
        Ok(Ok(v)) => v,
        Ok(Err(message)) => fail(message),
        Err(_) => fail("metal2vulkan panicked"),
    }
}

fn keep(table: &mut Table, obj: Obj) -> u64 {
    let h = table.next;
    table.next += 1;
    table.objects.insert(h, obj);
    h
}

#[macro_export]
macro_rules! get {
    ($table:expr, $h:expr, $variant:ident) => {
        match $table.objects.get(&$h) {
            Some(Obj::$variant(v)) => v,
            _ => return Err(format!("handle {} is not a {}", $h, stringify!($variant))),
        }
    };
}

/// The last error's message into `buf` (NUL-terminated, cut to `len`); its full length.
#[no_mangle]
pub extern "C" fn m2v_last_error(buf: *mut c_char, len: usize) -> usize {
    LAST_ERROR.with(|e| {
        let e = e.borrow();
        if !buf.is_null() && len > 0 {
            let n = e.len().min(len - 1);
            // SAFETY: the caller gives a buffer of `len` bytes.
            unsafe {
                std::ptr::copy_nonoverlapping(e.as_ptr(), buf as *mut u8, n);
                *buf.add(n) = 0;
            }
        }
        e.len()
    })
}

/// The system default device (`MTLCreateSystemDefaultDevice`): the first Vulkan device the floor
/// accepts. Its name into `name` (NUL-terminated, cut to `name_len`).
#[no_mangle]
pub extern "C" fn m2v_create_device(name: *mut c_char, name_len: usize) -> u64 {
    let debug = std::env::var_os("MACLAYER_METAL_DEBUG").is_some();
    let step = |what: &str| {
        if debug {
            eprintln!("[metal] {what}");
        }
    };
    step("creating the device");
    guarded(|t| {
        if t.instance.is_none() {
            step("creating the Vulkan instance");
            t.instance = Some(Instance::new(&[]).map_err(|e| format!("Vulkan: {e}"))?);
            step("Vulkan instance created");
        }
        let instance = t.instance.as_ref().unwrap();
        step("enumerating physical devices");
        let allow_dozen = std::env::var_os("MACLAYER_METAL_ALLOW_DOZEN").is_some();
        let mut last = String::from("no Vulkan device");
        for (i, physical) in instance.physical_devices().map_err(|e| format!("{e}"))?.into_iter().enumerate() {
            let (device_name, driver) = describe(instance, &physical);
            if debug {
                eprintln!("[metal] Vulkan device {i}: {device_name} (driver id {})", driver.as_raw());
            }
            // Microsoft's Vulkan-on-Direct3D 12 driver ("Dozen"), on many Windows PCs without a GPU
            // driver of their own, has crashed metal2vulkan's device creation: use another device.
            if driver == ash::vk::DriverId::MESA_DOZEN && !allow_dozen {
                last = format!("{device_name}: skipped (Dozen)");
                continue;
            }
            step("creating the logical device");
            match Device::new(&physical, DeviceOptions::default()) {
                Ok(device) => {
                    let n = device_name.clone();
                    if !name.is_null() && name_len > 0 {
                        let k = n.len().min(name_len - 1);
                        // SAFETY: the caller gives a buffer of `name_len` bytes.
                        unsafe {
                            std::ptr::copy_nonoverlapping(n.as_ptr(), name as *mut u8, k);
                            *name.add(k) = 0;
                        }
                    }
                    return Ok(keep(t, Obj::Device(device)));
                }
                Err(e) => last = format!("Vulkan device {i}: {e}"),
            }
        }
        Err(last)
    })
}

/// A physical device's name and driver (Vulkan 1.2 driver properties).
fn describe(instance: &Instance, physical: &metal2vulkan_runtime::PhysicalDevice) -> (String, ash::vk::DriverId) {
    let (_entry, raw) = instance.raw();
    let mut driver = ash::vk::PhysicalDeviceDriverProperties::default();
    let mut props = ash::vk::PhysicalDeviceProperties2::default().push_next(&mut driver);
    // SAFETY: a live instance and one of its physical devices.
    unsafe { raw.get_physical_device_properties2(physical.raw(), &mut props) };
    let name = props
        .properties
        .device_name_as_c_str()
        .map(|c| c.to_string_lossy().into_owned())
        .unwrap_or_else(|_| "Vulkan device".into());
    (name, driver.driver_id)
}

/// A Shared buffer of `len` bytes (a block of its own), zeroed.
#[no_mangle]
pub extern "C" fn m2v_new_buffer(device: u64, len: u64) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let block = d.take_block(MemoryClass::Shared, len.max(1)).map_err(|e| format!("{e}"))?;
        let buffer = d.new_buffer(block.id, 0, len.max(1), Some(0)).map_err(|e| format!("{e}"))?;
        Ok(keep(t, Obj::Buffer(buffer, block)))
    })
}

fn buffer_bytes(t: &Table, buffer: u64) -> Result<(*mut u8, u64), String> {
    let (b, _block) = match t.objects.get(&buffer) {
        Some(Obj::Buffer(b, block)) => (b, block),
        _ => return Err(format!("handle {buffer} is not a Buffer")),
    };
    let ptr = b.contents().ok_or("a buffer without contents")?;
    Ok((ptr.as_ptr(), b.length()))
}

/// Copies `len` bytes from `src` into the buffer at `offset` (the program's writes, before a commit).
#[no_mangle]
pub extern "C" fn m2v_buffer_write(buffer: u64, offset: u64, src: *const u8, len: u64) -> u32 {
    guarded(|t| {
        let (ptr, size) = buffer_bytes(t, buffer)?;
        let n = len.min(size.saturating_sub(offset));
        // SAFETY: the range is inside the buffer's mapping; `src` holds `len` bytes.
        unsafe { std::ptr::copy_nonoverlapping(src, ptr.add(offset as usize), n as usize) };
        if let Some(Obj::Buffer(b, _)) = t.objects.get(&buffer) {
            b.did_modify_range(offset, n).ok();
        }
        Ok(1)
    })
}

/// Copies `len` bytes of the buffer at `offset` into `dst` (the GPU's writes, after completion).
#[no_mangle]
pub extern "C" fn m2v_buffer_read(buffer: u64, offset: u64, dst: *mut u8, len: u64) -> u32 {
    guarded(|t| {
        let (ptr, size) = buffer_bytes(t, buffer)?;
        let n = len.min(size.saturating_sub(offset));
        // SAFETY: as m2v_buffer_write's.
        unsafe { std::ptr::copy_nonoverlapping(ptr.add(offset as usize), dst, n as usize) };
        Ok(1)
    })
}

/// `newLibraryWithData:error:` (a metallib) or, for bare AIR bitcode, the translator's parse.
#[no_mangle]
pub extern "C" fn m2v_new_library(device: u64, bytes: *const u8, len: usize) -> u64 {
    guarded(|t| {
        let _ = get!(t, device, Device);
        // SAFETY: the caller gives `len` bytes.
        let data = unsafe { std::slice::from_raw_parts(bytes, len) };
        let library = Library::parse(data).map_err(|e| format!("{e}"))?;
        Ok(keep(t, Obj::Library(library)))
    })
}

/// The number of functions of a library, and the name of the one at `index` into `name`.
#[no_mangle]
pub extern "C" fn m2v_library_function_name(library: u64, index: u32, name: *mut c_char, name_len: usize) -> u32 {
    guarded(|t| {
        let lib = get!(t, library, Library);
        let names: Vec<String> = lib.functions().map(|f| f.name.to_string()).collect();
        if let Some(n) = names.get(index as usize) {
            if !name.is_null() && name_len > 0 {
                let k = n.len().min(name_len - 1);
                // SAFETY: the caller gives a buffer of `name_len` bytes.
                unsafe {
                    std::ptr::copy_nonoverlapping(n.as_ptr(), name as *mut u8, k);
                    *name.add(k) = 0;
                }
            }
        }
        Ok(names.len() as u32)
    })
}

/// `newFunctionWithName:`.
#[no_mangle]
pub extern "C" fn m2v_new_function(library: u64, name: *const c_char) -> u64 {
    guarded(|t| {
        let lib = get!(t, library, Library);
        // SAFETY: a NUL-terminated name.
        let name = unsafe { CStr::from_ptr(name) }.to_string_lossy().into_owned();
        let function = lib.function(&name).map_err(|e| format!("{e}"))?;
        Ok(keep(t, Obj::Function(FunctionDescriptor::new(function))))
    })
}

/// `newFunctionWithName:constantValues:error:`. `values` holds, for each constant, its MTLDataType, its
/// index (or 0xFFFFFFFF, for one given by name), its size in bytes and its name's (u32 each), its bytes and its name.
#[no_mangle]
pub extern "C" fn m2v_specialize_function(function: u64, values: *const u8, len: usize) -> u64 {
    guarded(|t| {
        let mut descriptor = get!(t, function, Function).clone();
        // SAFETY: the caller gives `len` bytes.
        let mut data = if len == 0 { &[][..] } else { unsafe { std::slice::from_raw_parts(values, len) } };
        let mut constants = FunctionConstantValues::defaults();
        while data.len() >= 16 {
            let word = |i: usize| u32::from_le_bytes([data[4 * i], data[4 * i + 1], data[4 * i + 2], data[4 * i + 3]]);
            let (ty, index, size, name) = (word(0), word(1), word(2) as usize, word(3) as usize);
            if data.len() < 16 + size + name {
                return Err("function constants cut short".into());
            }
            let ty = ty.try_into().map_err(|e| format!("{e}"))?;
            let value = FunctionConstantValue::new(ty, data[16..16 + size].to_vec());
            constants = if index != u32::MAX {
                constants.with_index(index, value)
            } else {
                constants.with_name(String::from_utf8_lossy(&data[16 + size..16 + size + name]), value)
            };
            data = &data[16 + size + name..];
        }
        descriptor.constants = constants;
        descriptor.specialized = true;
        Ok(keep(t, Obj::Function(descriptor)))
    })
}

/// `newComputePipelineStateWithFunction:error:`; its limits into `max_threads` and `width`.
#[no_mangle]
pub extern "C" fn m2v_new_compute_pipeline(device: u64, function: u64, max_threads: *mut u32, width: *mut u32) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let f = get!(t, function, Function).clone();
        let descriptor = ComputePipelineDescriptor::new(StageSource::Function(f));
        let ids = draw::SamplerIds::of(t, &d)?;
        let state = d.new_compute_pipeline_state(&descriptor, |wanted| ids.take(wanted)).map_err(|e| format!("{e}"))?;
        ids.done(t);
        // SAFETY: optional out-pointers.
        unsafe {
            if !max_threads.is_null() {
                *max_threads = state.max_total_threads_per_threadgroup();
            }
            if !width.is_null() {
                *width = state.thread_execution_width();
            }
        }
        Ok(keep(t, Obj::Pipeline(state)))
    })
}

/// `newCommandQueue`.
#[no_mangle]
pub extern "C" fn m2v_new_command_queue(device: u64) -> u64 {
    guarded(|t| {
        let d = get!(t, device, Device).clone();
        let q = d.new_command_queue(64).map_err(|e| format!("{e}"))?;
        Ok(keep(t, Obj::Queue(q)))
    })
}

/// `commandBuffer`.
#[no_mangle]
pub extern "C" fn m2v_command_buffer(queue: u64) -> u64 {
    guarded(|t| {
        let q = get!(t, queue, Queue);
        let cb = q.command_buffer().map_err(|e| format!("{e}"))?;
        Ok(keep(t, Obj::CommandBuffer(cb)))
    })
}

/// `computeCommandEncoder` (`concurrent`: `computeCommandEncoderWithDispatchType:` concurrent).
#[no_mangle]
pub extern "C" fn m2v_compute_encoder(command_buffer: u64, concurrent: u32) -> u64 {
    guarded(|t| {
        let cb = get!(t, command_buffer, CommandBuffer);
        let kind = if concurrent != 0 { DispatchType::Concurrent } else { DispatchType::Serial };
        let e = cb.compute_command_encoder(kind).map_err(|e| format!("{e}"))?;
        Ok(keep(t, Obj::Encoder(Some(e))))
    })
}

fn with_encoder(t: &mut Table, encoder: u64, f: impl FnOnce(&mut ComputeCommandEncoder, &HashMap<u64, Obj>) -> Result<(), String>) -> Result<u32, String> {
    let mut taken = match t.objects.remove(&encoder) {
        Some(Obj::Encoder(Some(e))) => e,
        other => {
            if let Some(o) = other {
                t.objects.insert(encoder, o);
            }
            return Err(format!("handle {encoder} is not an open encoder"));
        }
    };
    let result = f(&mut taken, &t.objects);
    t.objects.insert(encoder, Obj::Encoder(Some(taken)));
    result.map(|()| 1)
}

/// `setComputePipelineState:`.
#[no_mangle]
pub extern "C" fn m2v_encoder_set_pipeline(encoder: u64, pipeline: u64) -> u32 {
    guarded(|t| {
        with_encoder(t, encoder, |e, objects| match objects.get(&pipeline) {
            Some(Obj::Pipeline(p)) => e.set_compute_pipeline_state(p).map_err(|e| format!("{e}")),
            _ => Err(format!("handle {pipeline} is not a pipeline state")),
        })
    })
}

/// `setBuffer:offset:atIndex:` (buffer 0 unbinds).
#[no_mangle]
pub extern "C" fn m2v_encoder_set_buffer(encoder: u64, buffer: u64, offset: u64, index: u32) -> u32 {
    guarded(|t| {
        with_encoder(t, encoder, |e, objects| {
            let b = match objects.get(&buffer) {
                Some(Obj::Buffer(b, _)) => Some(b),
                _ if buffer == 0 => None,
                _ => return Err(format!("handle {buffer} is not a buffer")),
            };
            e.set_buffer(b, offset, index).map_err(|e| format!("{e}"))
        })
    })
}

/// `setBytes:length:atIndex:`.
#[no_mangle]
pub extern "C" fn m2v_encoder_set_bytes(encoder: u64, bytes: *const u8, len: usize, index: u32) -> u32 {
    guarded(|t| {
        // SAFETY: the caller gives `len` bytes.
        let data = unsafe { std::slice::from_raw_parts(bytes, len) }.to_vec();
        with_encoder(t, encoder, |e, _| e.set_bytes(&data, index).map_err(|e| format!("{e}")))
    })
}

/// `dispatchThreads:threadsPerThreadgroup:` (`threads` nonzero) or
/// `dispatchThreadgroups:threadsPerThreadgroup:`.
#[no_mangle]
pub extern "C" fn m2v_encoder_dispatch(encoder: u64, threads: u32, gx: u32, gy: u32, gz: u32, tx: u32, ty: u32, tz: u32) -> u32 {
    guarded(|t| {
        with_encoder(t, encoder, |e, _| {
            if threads != 0 {
                e.dispatch_threads([gx, gy, gz], [tx, ty, tz]).map_err(|e| format!("{e}"))
            } else {
                e.dispatch_threadgroups([gx, gy, gz], [tx, ty, tz]).map_err(|e| format!("{e}"))
            }
        })
    })
}

/// `endEncoding`.
#[no_mangle]
pub extern "C" fn m2v_encoder_end(encoder: u64) -> u32 {
    guarded(|t| match t.objects.remove(&encoder) {
        Some(Obj::Encoder(Some(e))) => {
            e.end_encoding();
            t.objects.insert(encoder, Obj::Encoder(None));
            Ok(1)
        }
        Some(o) => {
            t.objects.insert(encoder, o);
            Err("the encoder has ended".into())
        }
        None => Err(format!("no encoder {encoder}")),
    })
}

/// `commit`.
#[no_mangle]
pub extern "C" fn m2v_commit(command_buffer: u64) -> u32 {
    guarded(|t| {
        let cb = get!(t, command_buffer, CommandBuffer);
        cb.commit().map_err(|e| format!("{e}")).map(|()| 1)
    })
}

/// `waitUntilCompleted`. The lock is not held while waiting.
#[no_mangle]
pub extern "C" fn m2v_wait(command_buffer: u64) -> u32 {
    let cb = {
        let t = match TABLE.lock() {
            Ok(t) => t,
            Err(p) => p.into_inner(),
        };
        match t.objects.get(&command_buffer) {
            Some(Obj::CommandBuffer(cb)) => cb.clone(),
            _ => return fail(format!("handle {command_buffer} is not a command buffer")),
        }
    };
    match catch_unwind(AssertUnwindSafe(|| cb.wait_until_completed())) {
        Ok(Ok(())) => 1,
        Ok(Err(e)) => fail(format!("{e}")),
        Err(_) => fail("metal2vulkan panicked"),
    }
}

/// Whether the command buffer's commands may write the buffer (asked before the commit).
#[no_mangle]
pub extern "C" fn m2v_writes_buffer(command_buffer: u64, buffer: u64) -> u32 {
    guarded(|t| {
        let cb = get!(t, command_buffer, CommandBuffer);
        match t.objects.get(&buffer) {
            Some(Obj::Buffer(_, block)) => Ok(cb.wrote_block(block.id) as u32),
            _ => Err(format!("handle {buffer} is not a Buffer")),
        }
    })
}

/// The buffer's `gpuAddress`.
#[no_mangle]
pub extern "C" fn m2v_buffer_address(buffer: u64) -> u64 {
    guarded(|t| match t.objects.get(&buffer) {
        Some(Obj::Buffer(b, _)) => Ok(b.gpu_address()),
        _ => Err(format!("handle {buffer} is not a Buffer")),
    })
}

/// Releases an object (the program's last release). Nothing runs on the GPU then: macrun waits for each commit.
#[no_mangle]
pub extern "C" fn m2v_release(handle: u64) -> u32 {
    guarded(|t| match t.objects.remove(&handle) {
        Some(Obj::Texture(texture, index)) => {
            drop(texture);
            t.textures.free.extend(index);
            Ok(1)
        }
        Some(Obj::Sampler(sampler, index)) => {
            drop(sampler);
            t.samplers.free.push(index);
            Ok(1)
        }
        Some(Obj::Buffer(buffer, _block)) => {
            drop(buffer);
            Ok(1)
        }
        found => Ok(found.is_some() as u32),
    })
}

# macrun-metal: Metal for macrun, on metal2vulkan

macrun answers a program's Metal calls (`MTLCreateSystemDefaultDevice`, buffers, libraries,
compute pipelines, command queues and encoders) in `mactowin/macrun/metal.py`, which drives
[metal2vulkan](https://github.com/steelbrain/metal2vulkan)'s Metal-on-Vulkan runtime through this
small C interface (`src/lib.rs`). metal2vulkan reads the program's compiled shaders (a `.metallib`,
Apple's AIR) and runs them on any Vulkan 1.3 device, a CPU one (Mesa's lavapipe) included.

```bash
cargo build --release          # the pinned nightly toolchain (rust-toolchain.toml) installs itself
# target/release/libmactowin_metal.so (Linux) / mactowin_metal.dll (Windows)
MACTOWIN_METAL_LIB=target/release/libmactowin_metal.so mactowin run some-metal-program
```

Licensing: this shim's own source is MIT, like mactowin. metal2vulkan is licensed
`GPL-2.0-or-later OR LGPL-3.0-or-later`; a built `mactowin_metal` library contains it and is
distributed under LGPL-3.0-or-later (the corresponding source: this directory plus metal2vulkan at
the revision `Cargo.toml` pins). mactowin loads it as a separate shared library, which the LGPL
permits for MIT-licensed mactowin.

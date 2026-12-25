// Reference counting entry points: Objective-C's functions for ARC, so that a program's countless calls stay inside the emulator.
// Objective-C objects are never freed here, so they are not counted. Objects of classes that use Swift's own counts (a flag in the
// class) go to swift_retain and swift_release, whose addresses are filled in once libswiftCore is there. A copied block is counted
// in its own flags as Apple's runtime does (bits 1 to 15); the host is asked when the last reference goes.
// Build: python3 tools/macrun-arc/build.py
.arch armv8.1-a
swift_retain_at:  .quad 0
swift_release_at: .quad 0
block_class:  .quad 0
stack_class:  .quad 0
block_gone:   .quad 0
copy_slowly:  .quad 0
retain:
    tbnz x0, #63, 1f
    cbz  x0, 1f
    ldr  x16, [x0]
    and  x16, x16, #0x7ffffffffff8
    cbz  x16, 1f
    ldr  x17, block_class
    cmp  x16, x17
    b.eq retain_block
    ldr  x17, [x16, #32]
    tbz  w17, #1, 1f
    ldr  w17, [x16, #40]
    tbz  w17, #1, 1f
    ldr  x17, swift_retain_at
    cbz  x17, 1f
    br   x17
1:  ret
retain_block:
    add  x17, x0, #8
    mov  w16, #2
    ldadd w16, w16, [x17]
    ret
release:
    tbnz x0, #63, 1f
    cbz  x0, 1f
    ldr  x16, [x0]
    and  x16, x16, #0x7ffffffffff8
    cbz  x16, 1f
    ldr  x17, block_class
    cmp  x16, x17
    b.eq 2f
    ldr  x17, [x16, #32]
    tbz  w17, #1, 1f
    ldr  w17, [x16, #40]
    tbz  w17, #1, 1f
    ldr  x17, swift_release_at
    cbz  x17, 1f
    br   x17
1:  ret
2:  ldr  w17, [x0, #8]
    and  w17, w17, #0xfffe
    cmp  w17, #2
    b.ls 3f
    add  x17, x0, #8
    mov  w16, #-2
    ldadd w16, w16, [x17]
    ret
3:  ldr  x17, block_gone
    br   x17
block_copy:
    cbz  x0, 1f
    ldr  x16, [x0]
    ldr  x17, block_class
    cmp  x16, x17
    b.eq retain_block
    ldr  x17, stack_class
    cmp  x16, x17
    b.ne 1f
    ldr  x17, copy_slowly
    br   x17
1:  ret
store_strong:
    stp  x29, x30, [sp, #-32]!
    stp  x19, x20, [sp, #16]
    mov  x19, x0
    mov  x20, x1
    mov  x0, x1
    bl   retain
    ldr  x0, [x19]
    str  x20, [x19]
    ldp  x19, x20, [sp, #16]
    ldp  x29, x30, [sp], #32
    b    release
load_weak:
    ldr  x0, [x0]
    b    retain
unchanged:
    ret
pool_push:
    mov  x0, #1
    ret

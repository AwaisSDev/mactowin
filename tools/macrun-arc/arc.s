; Reference counting entry points for macrun (the bytes of _ARC_CODE in mactowin/macrun/objc.py).
; Build: llvm-mc -triple=arm64-apple-macos -filetype=obj arc.s -o arc.o, then take the __text section.
.macro count name, literal
\name:
    tbnz x0, #63, 1f
    cbz  x0, 1f
    ldr  x16, [x0]
    and  x16, x16, #0x7ffffffffff8
    cbz  x16, 1f
    ldr  x17, [x16, #32]
    tbz  w17, #1, 1f
    ldr  w17, [x16, #40]
    tbz  w17, #1, 1f
    ldr  x17, \literal
    cbz  x17, 1f
    br   x17
1:  ret
.endm
swift_retain_at:  .quad 0
swift_release_at: .quad 0
count retain, swift_retain_at
count release, swift_release_at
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
same:
    ret
pool_push:
    mov  x0, #1
    ret

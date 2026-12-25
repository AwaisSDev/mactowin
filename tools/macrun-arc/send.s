.arch armv8.1-a
// Sending messages without leaving the emulated processor (the bytes of SEND_CODE in maclayer/macrun/send_code.py).
// Build: python3 tools/macrun-arc/build.py
//
// objc_msgSend looks (class, selector) up in a table of 16384 entries of four words: class, selector, implementation,
// unused. The host fills an entry the first time a message takes the slow way, and empties the table when methods change.
// objc_alloc finds an object's size there too, as the fourth word of (class, 1), for classes of the program's own that need
// nothing else done; objects come from an arena the host has cleared.
// Arrays the host has laid out have a 1 at 8, the elements' address at 16, their number at 24.
// length and characterAtIndex: read strings laid out as the compiler lays out constant ones: flags at 8 (0x08: a byte a
// character, 0x10: two), the characters' address at 16, their number at 24// without flags they ask the host.
table:      .quad 0
slow_send:  .quad 0
slow_length: .quad 0
slow_char:  .quad 0
slow_fast_cstring: .quad 0
slow_count: .quad 0
slow_at:    .quad 0
slow_meta:  .quad 0
slow_super: .quad 0
slow_alloc: .quad 0
slow_alloc_init: .quad 0
slow_equal: .quad 0
store_strong: .quad 0
sel_init:   .quad 0
string_class: .quad 0
constant_class: .quad 0
slow_alloc_message: .quad 0
slow_new: .quad 0
arena:      .quad 0                             // where the arena's next address and its end are
msg_send:                                       // at 152
    cbz  x0, 2f
    ldr  x16, [x0]
    and  x16, x16, #0x7ffffffffff8
    eor  x17, x1, x16, lsr #4
    and  x17, x17, #0x3fff
    ldr  x15, table
    add  x17, x15, x17, lsl #5
    ldp  x14, x15, [x17]
    cmp  x14, x16
    ccmp x15, x1, #0, eq
    b.ne 1f
    ldr  x17, [x17, #16]
    br   x17
1:  ldr  x17, slow_send
    br   x17
2:  mov  x1, #0
    movi d0, #0
    movi d1, #0
    movi d2, #0
    movi d3, #0
    ret
length:
    ldr  w16, [x0, #8]
    tst  w16, #0x18
    b.eq 1f
    ldr  x0, [x0, #24]
    ret
1:  ldr  x17, slow_length
    br   x17
char_at:
    ldr  w16, [x0, #8]
    ldp  x15, x17, [x0, #16]
    and  w16, w16, #0x18
    cbz  w16, 1f
    cmp  x2, x17
    b.hs 1f
    cmp  w16, #0x10
    b.eq 2f
    ldrb w0, [x15, x2]
    ret
2:  ldrh w0, [x15, x2, lsl #1]
    ret
1:  ldr  x17, slow_char
    br   x17
get_class:
    cbz  x0, 1f
    ldr  x0, [x0]
    and  x0, x0, #0x7ffffffffff8
1:  ret
same:                                           // -self, -copy of what cannot change
    ret
fast_cstring:                                   // an ASCII string's characters; NULL for one of two bytes a character
    ldr  w16, [x0, #8]
    ands w16, w16, #0x18
    b.eq 1f
    cmp  w16, #0x08
    ldr  x0, [x0, #16]
    csel x0, x0, xzr, eq
    ret
1:  ldr  x17, slow_fast_cstring
    br   x17
count:
    ldr  w16, [x0, #8]
    tbz  w16, #0, 1f
    ldr  x0, [x0, #24]
    ret
1:  ldr  x17, slow_count
    br   x17
object_at:
    ldr  w16, [x0, #8]
    ldp  x15, x17, [x0, #16]
    tbz  w16, #0, 1f
    cmp  x2, x17
    b.hs 1f
    ldr  x0, [x15, x2, lsl #3]
    ret
1:  ldr  x17, slow_at
    br   x17
is_kind_opt:                                    // objc_opt_isKindOfClass(object, class)
    mov  x2, x1
    cbz  x0, 3f
is_kind:                                        // [x0 isKindOfClass:x2]
    ldr  x16, [x0]
    and  x16, x16, #0x7ffffffffff8
1:  cmp  x16, x2
    b.eq 2f
    ldr  x16, [x16, #8]
    cbnz x16, 1b
    mov  x0, #0
    ret
2:  mov  x0, #1
3:  ret
is_meta:                                        // class_isMetaClass: a flag in the class's read-only data
    cbz  x0, 1f
    ldr  x16, [x0, #32]
    and  x16, x16, #0x7ffffffffff8
    cbz  x16, 2f
    ldr  w0, [x16]
    and  w0, w0, #1
1:  ret
2:  ldr  x17, slow_meta
    br   x17
send_super2:                                    // x0: { receiver, class }; the method is the superclass's
    ldr  x16, [x0, #8]
    ldr  x16, [x16, #8]
    orr  x16, x16, #4                           // (entries of their own: a receiver is not just of the class the method is of)
    eor  x17, x1, x16, lsr #4
    and  x17, x17, #0x3fff
    ldr  x15, table
    add  x17, x15, x17, lsl #5
    ldp  x14, x15, [x17]
    cmp  x14, x16
    ccmp x15, x1, #0, eq
    b.ne 1f
    ldr  x0, [x0]
    ldr  x17, [x17, #16]
    br   x17
1:  ldr  x17, slow_super
    br   x17
alloc:
    mov  x16, #1
    eor  x17, x16, x0, lsr #4
    and  x17, x17, #0x3fff
    ldr  x15, table
    add  x17, x15, x17, lsl #5
    ldp  x14, x15, [x17]
    cmp  x14, x0
    ccmp x15, x16, #0, eq
    b.ne 1f
    ldr  x13, [x17, #24]
    ldr  x12, arena
    ldadd x13, x14, [x12]
    add  x13, x13, x14
    ldr  x15, [x12, #8]
    cmp  x13, x15
    b.hi 1f
    str  x0, [x14]
    mov  x0, x14
    ret
1:  ldr  x17, slow_alloc
    br   x17
alloc_init:
    mov  x16, #1
    eor  x17, x16, x0, lsr #4
    and  x17, x17, #0x3fff
    ldr  x15, table
    add  x17, x15, x17, lsl #5
    ldp  x14, x15, [x17]
    cmp  x14, x0
    ccmp x15, x16, #0, eq
    b.ne 1f
    ldr  x13, [x17, #24]
    ldr  x12, arena
    ldadd x13, x14, [x12]
    add  x13, x13, x14
    ldr  x15, [x12, #8]
    cmp  x13, x15
    b.hi 1f
    str  x0, [x14]
    mov  x0, x14
    ldr  x1, sel_init
    b    msg_send
1:  ldr  x17, slow_alloc_init
    br   x17
alloc_message:                                  // +alloc, +allocWithZone:
    mov  x16, #1
    eor  x17, x16, x0, lsr #4
    and  x17, x17, #0x3fff
    ldr  x15, table
    add  x17, x15, x17, lsl #5
    ldp  x14, x15, [x17]
    cmp  x14, x0
    ccmp x15, x16, #0, eq
    b.ne 1f
    ldr  x13, [x17, #24]
    ldr  x12, arena
    ldadd x13, x14, [x12]
    add  x13, x13, x14
    ldr  x15, [x12, #8]
    cmp  x13, x15
    b.hi 1f
    str  x0, [x14]
    mov  x0, x14
    ret
1:  ldr  x17, slow_alloc_message
    br   x17
new:
    mov  x16, #1
    eor  x17, x16, x0, lsr #4
    and  x17, x17, #0x3fff
    ldr  x15, table
    add  x17, x15, x17, lsl #5
    ldp  x14, x15, [x17]
    cmp  x14, x0
    ccmp x15, x16, #0, eq
    b.ne 1f
    ldr  x13, [x17, #24]
    ldr  x12, arena
    ldadd x13, x14, [x12]
    add  x13, x13, x14
    ldr  x15, [x12, #8]
    cmp  x13, x15
    b.hi 1f
    str  x0, [x14]
    mov  x0, x14
    ldr  x1, sel_init
    b    msg_send
1:  ldr  x17, slow_new
    br   x17
get_property:                                   // (self, _cmd, offset, atomic)
    ldr  x0, [x0, x2]
    ret
set_property:                                   // (self, _cmd, value, offset)
    add  x0, x0, x3
    mov  x1, x2
    ldr  x17, store_strong
    br   x17
string_equal:                                   // [x0 isEqualToString:x2] of two strings that are laid out as ASCII
    cmp  x0, x2
    b.eq 6f
    cbz  x2, 7f
    ldr  x16, [x2]
    and  x16, x16, #0x7ffffffffff8
    ldr  x17, string_class
    ldr  x15, constant_class
    cmp  x16, x17
    ccmp x16, x15, #4, ne
    b.ne 8f
    ldr  w16, [x0, #8]
    ldr  w17, [x2, #8]
    and  w16, w16, w17
    tbz  w16, #3, 8f
    ldp  x14, x15, [x0, #16]
    ldp  x16, x17, [x2, #16]
    cmp  x15, x17
    b.ne 7f
1:  subs x15, x15, #8
    b.lt 2f
    ldr  x17, [x14], #8
    ldr  x13, [x16], #8
    cmp  x17, x13
    b.eq 1b
    b    7f
2:  adds x15, x15, #8
    b.eq 6f
3:  ldrb w17, [x14], #1
    ldrb w13, [x16], #1
    cmp  w17, w13
    b.ne 7f
    subs x15, x15, #1
    b.ne 3b
6:  mov  x0, #1
    ret
7:  mov  x0, #0
    ret
8:  ldr  x17, slow_equal
    br   x17

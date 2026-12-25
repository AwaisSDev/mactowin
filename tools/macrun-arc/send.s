// Sending messages without leaving the emulated processor (the bytes of SEND_CODE in mactowin/macrun/send_code.py).
// Build: python3 tools/macrun-arc/build.py
//
// objc_msgSend looks (class, selector) up in a table of 16384 entries of four words: class, selector, implementation,
// unused. The host fills an entry the first time a message takes the slow way, and empties the table when methods change.
// length and characterAtIndex: read strings laid out as the compiler lays out constant ones: flags at 8 (0x08: a byte a
// character, 0x10: two), the characters' address at 16, their number at 24// without flags they ask the host.
table:      .quad 0
slow_send:  .quad 0
slow_length: .quad 0
slow_char:  .quad 0
msg_send:                                       // at 32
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

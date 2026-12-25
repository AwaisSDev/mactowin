 str x1, [x3]
 ldr x5, [x4, #8]
 subs x5, x5, #1
 str x5, [x4, #8]
 b.ne 0f
 ldr x6, [x4, #16]
 mov x5, #1
 str x5, [x6]
0: mov w5, #5
 cmp w2, #18
 b.eq 3f
 mov w5, #3
 ldr x6, [x4]
1: cbz x6, 3f
 add x4, x4, #16
 sub x6, x6, #1
 ldp x7, x9, [x4, #16]
 cmp x1, x7
 b.lo 1b
 cmp x1, x9
 b.hs 1b
 mov w5, #7
3: str w5, [x3, #8]
 mov w0, #1
 ret

# The same for Intel programs: see send.s.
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
arena:      .quad 0
msg_send:                                       # at 152
    testq %rdi, %rdi
    je    2f
    movabsq $0x7ffffffffff8, %r11
    andq  (%rdi), %r11
    movq  %r11, %r10
    shrq  $4, %r10
    xorq  %rsi, %r10
    andl  $0x3fff, %r10d
    shlq  $5, %r10
    addq  table(%rip), %r10
    cmpq  %r11, (%r10)
    jne   1f
    cmpq  %rsi, 8(%r10)
    jne   1f
    jmpq  *16(%r10)
1:  jmpq  *slow_send(%rip)
2:  xorl  %eax, %eax
    xorl  %edx, %edx
    xorps %xmm0, %xmm0
    xorps %xmm1, %xmm1
    retq
length:
    testb $0x18, 8(%rdi)
    je    1f
    movq  24(%rdi), %rax
    retq
1:  jmpq  *slow_length(%rip)
char_at:
    movl  8(%rdi), %eax
    andl  $0x18, %eax
    je    1f
    cmpq  24(%rdi), %rdx
    jae   1f
    movq  16(%rdi), %r11
    cmpl  $0x10, %eax
    je    2f
    movzbl (%r11,%rdx), %eax
    retq
2:  movzwl (%r11,%rdx,2), %eax
    retq
1:  jmpq  *slow_char(%rip)
get_class:
    xorl  %eax, %eax
    testq %rdi, %rdi
    je    1f
    movabsq $0x7ffffffffff8, %rax
    andq  (%rdi), %rax
1:  retq
same:
    movq  %rdi, %rax
    retq
fast_cstring:
    movl  8(%rdi), %eax
    andl  $0x18, %eax
    je    1f
    cmpl  $0x08, %eax
    movl  $0, %eax
    cmoveq 16(%rdi), %rax
    retq
1:  jmpq  *slow_fast_cstring(%rip)
count:
    testb $1, 8(%rdi)
    je    1f
    movq  24(%rdi), %rax
    retq
1:  jmpq  *slow_count(%rip)
object_at:
    testb $1, 8(%rdi)
    je    1f
    cmpq  24(%rdi), %rdx
    jae   1f
    movq  16(%rdi), %rax
    movq  (%rax,%rdx,8), %rax
    retq
1:  jmpq  *slow_at(%rip)
is_kind_opt:
    movq  %rsi, %rdx
    xorl  %eax, %eax
    testq %rdi, %rdi
    je    3f
is_kind:
    movabsq $0x7ffffffffff8, %r11
    andq  (%rdi), %r11
1:  cmpq  %rdx, %r11
    je    2f
    movq  8(%r11), %r11
    testq %r11, %r11
    jne   1b
    xorl  %eax, %eax
    retq
2:  movl  $1, %eax
3:  retq
is_meta:
    xorl  %eax, %eax
    testq %rdi, %rdi
    je    1f
    movabsq $0x7ffffffffff8, %r11
    andq  32(%rdi), %r11
    je    2f
    movl  (%r11), %eax
    andl  $1, %eax
1:  retq
2:  jmpq  *slow_meta(%rip)
send_super2:
    movq  8(%rdi), %r11
    movq  8(%r11), %r11
    orq   $4, %r11
    movq  %r11, %r10
    shrq  $4, %r10
    xorq  %rsi, %r10
    andl  $0x3fff, %r10d
    shlq  $5, %r10
    addq  table(%rip), %r10
    cmpq  %r11, (%r10)
    jne   1f
    cmpq  %rsi, 8(%r10)
    jne   1f
    movq  (%rdi), %rdi
    jmpq  *16(%r10)
1:  jmpq  *slow_super(%rip)
alloc:
    movl  $1, %r10d
    movq  %rdi, %r11
    shrq  $4, %r11
    xorq  %r10, %r11
    andl  $0x3fff, %r11d
    shlq  $5, %r11
    addq  table(%rip), %r11
    cmpq  %rdi, (%r11)
    jne   1f
    cmpq  %r10, 8(%r11)
    jne   1f
    movq  24(%r11), %r11
    movq  %r11, %rax
    movq  arena(%rip), %r10
    lock xaddq %rax, (%r10)
    addq  %rax, %r11
    cmpq  8(%r10), %r11
    ja    1f
    movq  %rdi, (%rax)
    retq
1:  jmpq  *slow_alloc(%rip)
alloc_init:
    movl  $1, %r10d
    movq  %rdi, %r11
    shrq  $4, %r11
    xorq  %r10, %r11
    andl  $0x3fff, %r11d
    shlq  $5, %r11
    addq  table(%rip), %r11
    cmpq  %rdi, (%r11)
    jne   1f
    cmpq  %r10, 8(%r11)
    jne   1f
    movq  24(%r11), %r11
    movq  %r11, %rax
    movq  arena(%rip), %r10
    lock xaddq %rax, (%r10)
    addq  %rax, %r11
    cmpq  8(%r10), %r11
    ja    1f
    movq  %rdi, (%rax)
    movq  %rax, %rdi
    movq  sel_init(%rip), %rsi
    jmp   msg_send
1:  jmpq  *slow_alloc_init(%rip)
alloc_message:
    movl  $1, %r10d
    movq  %rdi, %r11
    shrq  $4, %r11
    xorq  %r10, %r11
    andl  $0x3fff, %r11d
    shlq  $5, %r11
    addq  table(%rip), %r11
    cmpq  %rdi, (%r11)
    jne   1f
    cmpq  %r10, 8(%r11)
    jne   1f
    movq  24(%r11), %r11
    movq  %r11, %rax
    movq  arena(%rip), %r10
    lock xaddq %rax, (%r10)
    addq  %rax, %r11
    cmpq  8(%r10), %r11
    ja    1f
    movq  %rdi, (%rax)
    retq
1:  jmpq  *slow_alloc_message(%rip)
new:
    movl  $1, %r10d
    movq  %rdi, %r11
    shrq  $4, %r11
    xorq  %r10, %r11
    andl  $0x3fff, %r11d
    shlq  $5, %r11
    addq  table(%rip), %r11
    cmpq  %rdi, (%r11)
    jne   1f
    cmpq  %r10, 8(%r11)
    jne   1f
    movq  24(%r11), %r11
    movq  %r11, %rax
    movq  arena(%rip), %r10
    lock xaddq %rax, (%r10)
    addq  %rax, %r11
    cmpq  8(%r10), %r11
    ja    1f
    movq  %rdi, (%rax)
    movq  %rax, %rdi
    movq  sel_init(%rip), %rsi
    jmp   msg_send
1:  jmpq  *slow_new(%rip)
get_property:
    movq  (%rdi,%rdx), %rax
    retq
set_property:
    addq  %rcx, %rdi
    movq  %rdx, %rsi
    jmpq  *store_strong(%rip)
string_equal:
    cmpq  %rdi, %rdx
    je    6f
    testq %rdx, %rdx
    je    7f
    movabsq $0x7ffffffffff8, %r11
    andq  (%rdx), %r11
    cmpq  string_class(%rip), %r11
    je    1f
    cmpq  constant_class(%rip), %r11
    jne   8f
1:  movl  8(%rdi), %eax
    andl  8(%rdx), %eax
    testb $8, %al
    je    8f
    movq  24(%rdi), %rcx
    cmpq  24(%rdx), %rcx
    jne   7f
    movq  16(%rdi), %r10
    movq  16(%rdx), %r11
2:  subq  $8, %rcx
    jl    3f
    movq  (%r10,%rcx), %rax
    cmpq  (%r11,%rcx), %rax
    je    2b
    jmp   7f
3:  addq  $8, %rcx
    je    6f
4:  movzbl -1(%r10,%rcx), %eax
    cmpb  -1(%r11,%rcx), %al
    jne   7f
    decq  %rcx
    jne   4b
6:  movl  $1, %eax
    retq
7:  xorl  %eax, %eax
    retq
8:  jmpq  *slow_equal(%rip)

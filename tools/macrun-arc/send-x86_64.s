# The same for Intel programs: see send.s.
table:      .quad 0
slow_send:  .quad 0
slow_length: .quad 0
slow_char:  .quad 0
msg_send:                                       # at 32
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

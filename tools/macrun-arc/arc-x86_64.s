# The same for Intel programs: see arc.s.
swift_retain_at:  .quad 0
swift_release_at: .quad 0
block_class:  .quad 0
stack_class:  .quad 0
block_gone:   .quad 0
copy_slowly:  .quad 0
retain:
    testq  %rdi, %rdi
    jle    1f
    testb  $1, %dil
    jne    1f
    movabsq $0x7ffffffffff8, %rax
    andq   (%rdi), %rax
    je     1f
    cmpq   block_class(%rip), %rax
    je     retain_block
    testb  $2, 32(%rax)
    je     1f
    testb  $2, 40(%rax)
    je     1f
    movq   swift_retain_at(%rip), %rax
    testq  %rax, %rax
    je     1f
    jmpq   *%rax
1:  movq   %rdi, %rax
    retq
retain_block:
    lock addl $2, 8(%rdi)
    movq   %rdi, %rax
    retq
release:
    testq  %rdi, %rdi
    jle    1f
    testb  $1, %dil
    jne    1f
    movabsq $0x7ffffffffff8, %rax
    andq   (%rdi), %rax
    je     1f
    cmpq   block_class(%rip), %rax
    je     2f
    testb  $2, 32(%rax)
    je     1f
    testb  $2, 40(%rax)
    je     1f
    movq   swift_release_at(%rip), %rax
    testq  %rax, %rax
    je     1f
    jmpq   *%rax
1:  movq   %rdi, %rax
    retq
2:  movl   8(%rdi), %eax
    andl   $0xfffe, %eax
    cmpl   $2, %eax
    jbe    3f
    lock subl $2, 8(%rdi)
    retq
3:  jmpq   *block_gone(%rip)
block_copy:
    movq   %rdi, %rax
    testq  %rdi, %rdi
    je     1f
    movq   (%rdi), %r11
    cmpq   block_class(%rip), %r11
    je     retain_block
    cmpq   stack_class(%rip), %r11
    jne    1f
    jmpq   *copy_slowly(%rip)
1:  retq
store_strong:
    pushq  %rbx
    pushq  %r14
    pushq  %rax
    movq   %rdi, %rbx
    movq   %rsi, %r14
    movq   %rsi, %rdi
    callq  retain
    movq   (%rbx), %rdi
    movq   %r14, (%rbx)
    addq   $8, %rsp
    popq   %r14
    popq   %rbx
    jmp    release
load_weak:
    movq   (%rdi), %rdi
    jmp    retain
unchanged:
    movq   %rdi, %rax
    retq
pool_push:
    movl   $1, %eax
    retq

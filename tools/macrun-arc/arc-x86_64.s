# Reference counting entry points for Intel programs (the bytes of ARC_CODE in mactowin/macrun/x86_64.py).
# Build: llvm-mc -triple=x86_64-apple-macos -filetype=obj arc-x86_64.s -o arc.o, then take the __text section.
.macro count name, literal
L\name:
    testq  %rdi, %rdi
    jle    1f
    testb  $1, %dil
    jne    1f
    movabsq $0x7ffffffffff8, %rax
    andq   (%rdi), %rax
    je     1f
    testb  $2, 32(%rax)
    je     1f
    testb  $2, 40(%rax)
    je     1f
    movq   L\literal(%rip), %rax
    testq  %rax, %rax
    je     1f
    jmpq   *%rax
1:  movq   %rdi, %rax
    retq
.endm
Lswift_retain_at:  .quad 0
Lswift_release_at: .quad 0
count retain, swift_retain_at
count release, swift_release_at
Lstore_strong:
    pushq  %rbx
    pushq  %r14
    pushq  %rax
    movq   %rdi, %rbx
    movq   %rsi, %r14
    movq   %rsi, %rdi
    callq  Lretain
    movq   (%rbx), %rdi
    movq   %r14, (%rbx)
    addq   $8, %rsp
    popq   %r14
    popq   %rbx
    jmp    Lrelease
Lload_weak:
    movq   (%rdi), %rdi
    jmp    Lretain
Lsame:
    movq   %rdi, %rax
    retq
Lpool_push:
    movl   $1, %eax
    retq

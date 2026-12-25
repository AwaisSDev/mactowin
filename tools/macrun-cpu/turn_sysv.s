.intel_syntax noprefix
 dec qword ptr [rcx]
 je 1f
 ret
1: jmp qword ptr [rcx+8]

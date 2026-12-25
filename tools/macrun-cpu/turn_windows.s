.intel_syntax noprefix
 dec qword ptr [r9]
 je 1f
 ret
1: jmp qword ptr [r9+8]

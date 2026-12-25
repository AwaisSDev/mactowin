.intel_syntax noprefix
 mov [r9], rdx
 mov eax, 5
 cmp r8d, 18
 je 3f
 mov eax, 3
 mov r8, [rsp+40]
 mov r10, [r8]
1: test r10, r10
 je 3f
 add r8, 16
 dec r10
 cmp rdx, [r8]
 jb 1b
 cmp rdx, [r8+8]
 jae 1b
 mov eax, 7
3: mov [r9+8], eax
 mov eax, 1
 ret

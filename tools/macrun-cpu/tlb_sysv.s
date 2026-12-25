.intel_syntax noprefix
 mov [rcx], rsi
 dec qword ptr [r8+8]
 jne 0f
 mov rax, [r8+16]
 mov qword ptr [rax], 1
0: mov eax, 5
 cmp edx, 18
 je 3f
 mov eax, 3
 mov rdx, [r8]
1: test rdx, rdx
 je 3f
 add r8, 16
 dec rdx
 cmp rsi, [r8+16]
 jb 1b
 cmp rsi, [r8+24]
 jae 1b
 mov eax, 7
3: mov [rcx+8], eax
 mov eax, 1
 ret

.intel_syntax noprefix
 mov [r9], rdx
 mov r11, [rsp+40]
 dec qword ptr [r11+8]
 jne 0f
 mov rax, [r11+16]
 mov qword ptr [rax], 1
0: mov eax, 5
 cmp r8d, 18
 je 3f
 mov eax, 3
 mov r10, [r11]
1: test r10, r10
 je 3f
 add r11, 16
 dec r10
 cmp rdx, [r11+16]
 jb 1b
 cmp rdx, [r11+24]
 jae 1b
 mov eax, 7
3: mov [r9+8], eax
 mov eax, 1
 ret

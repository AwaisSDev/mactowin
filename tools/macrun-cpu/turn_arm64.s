 ldr x4, [x3]
 subs x4, x4, #1
 str x4, [x3]
 b.eq 1f
 ret
1: ldr x5, [x3, #8]
 br x5

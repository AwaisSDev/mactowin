# Fast stores in the emulated processor

Unicorn sends every store through a slow way (about 45 ns) as long as the page could hold code, and it takes every page for one that
could. Its "virtual" TLB asks a callback what a page may be used for; `tlb_*.s` are that callback for the processors mactowin runs on:

```c
bool fill(uc_engine *uc, uint64_t address, int type, uc_tlb_entry *result, const uint64_t *table)
{
    result->paddr = address;
    result->perms = type == UC_MEM_FETCH ? READ|EXEC : READ|WRITE;
    // table: how many ranges, 0, then {from, to} each: memory a program both writes and runs (its own compiler's)
    for (each range) if (from <= address && address < to && type != UC_MEM_FETCH) result->perms = READ|WRITE|EXEC;
    return true;
}
```

`mactowin/macrun/fastcpu.py` holds the machine code. To make it again:

```
llvm-mc -arch=x86-64 -filetype=obj tlb_sysv.s -o t.o && llvm-objcopy -O binary --only-section=.text t.o t.bin   # tlb_windows.s
llvm-mc -arch=aarch64 -filetype=obj tlb_arm64.s -o t.o && llvm-objcopy -O binary --only-section=.text t.o t.bin
```

# Turns of threads

The program's threads run one after another in one emulated processor. `turn_*.s` is called at the beginning of every block of code, counts
down, and stops the processor when it reaches nothing (2.4 ns a block):

```c
void turn(uc_engine *uc, uint64_t address, uint32_t size, struct { int64_t left; uc_err (*stop)(uc_engine *); } *cell)
{
    if (--cell->left == 0) cell->stop(uc);
}
```

Why not Unicorn's own ways: its count of instructions makes a call for each of them (five times as slow), and a stop from another thread
(its timeout too) is noticed after a memory access, whose instruction then runs a second time: `ldr x0, [x0]` ends up elsewhere.
A stop at the beginning of a block is exact, and comes at the same place every time.

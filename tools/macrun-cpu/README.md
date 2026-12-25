# Fast stores in the emulated processor

Unicorn sends every store through a slow way (about 45 ns) as long as the page could hold code, and it takes every page for one that
could. Its "virtual" TLB asks a callback what a page may be used for; `tlb_*.s` are that callback for the processors mactowin runs on:

```c
struct table { uint64_t ranges, misses_left; int64_t *blocks_left; uint64_t unused; struct { uint64_t from, to; } range[]; };

bool fill(uc_engine *uc, uint64_t address, int type, uc_tlb_entry *result, struct table *table)
{
    result->paddr = address;
    if (--table->misses_left == 0) *table->blocks_left = 1;      // stop at the next block, see below: the table of pages is too small
    result->perms = type == UC_MEM_FETCH ? READ|EXEC : READ|WRITE;
    // memory a program both writes and runs (its own compiler's)
    for (each range) if (from <= address && address < to && type != UC_MEM_FETCH) result->perms = READ|WRITE|EXEC;
    return true;
}
```

The processor's table of pages begins with 256 places, which is 1 MB; an address elsewhere takes 80 ns instead of 10. It grows (to twice its
size) only when it is emptied, which nobody does; so the callback counts, and `FastStores.grow` empties it when it was called often.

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

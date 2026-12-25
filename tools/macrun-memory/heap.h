/* The heap as memory.c, collect.c and Python see it. */
#pragma once
typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned char u8;

#define EXPORT __attribute__((visibility("default")))
#define LIKELY(x) __builtin_expect(!!(x), 1)

/* ------------------------------------------------------------------------------------------------ the heap
 * A block has 16 bytes in front: its size, and its address mixed with a number, by which one tells a block from any other
 * address. Freed blocks of a size are in a list, each naming the next. One with a wider alignment lies inside a larger block and names
 * that instead of a size. */
#define MAGIC 0x6d61632d746f2d77UL
#define ALIGNED 0x616c69676e65642dUL
#define SMALL 32768UL                                  /* larger ones: Python */

struct heap {
    u64 next, end;                                     /* what was never used */
    u64 forked;                                        /* a child runs in the parent's place: nothing is given back */
    u64 start;
    void *free[SMALL / 16 + 1];
};

extern struct heap *maclayer_heap;

extern void *maclayer_malloc(u64 size);
extern void maclayer_free(void *block);
extern u64 maclayer_malloc_size(const void *block);

#define SIZE(p) (((u64 *)(p))[-2])
#define MARK(p) (((u64 *)(p))[-1])

static inline int is_block(const void *p) { return MARK(p) == (MAGIC ^ (u64)p); }
static inline int in_heap(const void *p) {
    struct heap *h = maclayer_heap;
    return !((u64)p & 15) && (u64)p > h->start && (u64)p < h->next;
}

EXPORT void free(void *p);

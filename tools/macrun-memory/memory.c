/* The parts of libSystem that programs call most of all, compiled: the allocator, thread-specific values, locks nobody else holds, and
 * dispatch_once when it is done. Everything unusual (large blocks, a heap that is full, a lock that is taken) goes to the Python layer
 * (mactowin/macrun/libsystem.py, threads.py), which works on the same memory.
 *
 * No thread is switched while one is in here (Machine.undivided), so nothing needs atomic instructions.
 */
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

EXPORT struct heap *mactowin_heap;                     /* (Python makes it before the program starts) */

extern void *mactowin_malloc(u64 size);
extern void mactowin_free(void *block);
extern u64 mactowin_malloc_size(const void *block);

#define SIZE(p) (((u64 *)(p))[-2])
#define MARK(p) (((u64 *)(p))[-1])

static inline int is_block(const void *p) { return MARK(p) == (MAGIC ^ (u64)p); }
static inline int in_heap(const void *p) {
    struct heap *h = mactowin_heap;
    return !((u64)p & 15) && (u64)p > h->start && (u64)p < h->next;
}

static inline void *take(u64 n, int *fresh) {
    struct heap *h = mactowin_heap;
    u64 size = n ? (n + 15) & ~15UL : 16;
    void **list = &h->free[size >> 4], *p = *list;
    if (LIKELY(p != 0)) {
        *list = *(void **)p;
        *fresh = 0;
    } else {
        p = (void *)(h->next + 16);
        if (h->next + 16 + size > h->end) return 0;
        h->next += 16 + size;
        SIZE(p) = size;
        *fresh = 1;
    }
    MARK(p) = MAGIC ^ (u64)p;
    return p;
}

EXPORT void *malloc(u64 n) {
    int fresh;
    if (LIKELY(n <= SMALL)) {
        void *p = take(n, &fresh);
        if (LIKELY(p != 0)) return p;
    }
    return mactowin_malloc(n);
}

EXPORT void free(void *p) {
    struct heap *h = mactowin_heap;
    if (!p || h->forked) return;
    if (LIKELY(in_heap(p))) {
        if (MARK(p) == (ALIGNED ^ (u64)p)) {
            void *whole = (void *)SIZE(p);
            MARK(p) = 0;
            p = whole;
        }
        if (is_block(p) && SIZE(p) <= SMALL) {
            void **list = &h->free[SIZE(p) >> 4];
            MARK(p) = 0;
            *(void **)p = *list;
            *list = p;
            return;
        }
    }
    mactowin_free(p);
}

static void clear(void *p, u64 n) {
    u64 *w = p, *e = (u64 *)((u8 *)p + n);
    while (w < e) { w[0] = 0; w[1] = 0; w += 2; }      /* (blocks are whole sixteens) */
}

EXPORT void *calloc(u64 n, u64 size) {
    u64 all;
    int fresh = 0;
    if (__builtin_mul_overflow(n, size, &all)) return 0;
    if (LIKELY(all <= SMALL)) {
        void *p = take(all, &fresh);
        if (LIKELY(p != 0)) {
            if (!fresh) clear(p, SIZE(p));
            return p;
        }
    }
    {
        void *p = mactowin_malloc(all);
        if (p) clear(p, (all + 15) & ~15UL);
        return p;
    }
}

EXPORT u64 malloc_size(const void *p) {
    if (!p) return 0;
    if (LIKELY(in_heap(p))) {
        if (is_block(p)) return SIZE(p);
        if (MARK(p) == (ALIGNED ^ (u64)p)) return SIZE(p) + SIZE((void *)SIZE(p)) - (u64)p;
    }
    return mactowin_malloc_size(p);
}
EXPORT u64 malloc_usable_size(const void *p) { return malloc_size(p); }
EXPORT u64 malloc_good_size(u64 n) { return n ? (n + 15) & ~15UL : 16; }

static void copy(void *to, const void *from, u64 n) {
    u64 *a = to;
    const u64 *b = from;
    for (n = (n + 7) / 8; n; n--) *a++ = *b++;
}

EXPORT void *realloc(void *p, u64 n) {
    u64 old;
    void *q;
    if (!p) return malloc(n);
    old = malloc_size(p);
    if (n <= old && n + 64 > old / 2) return p;
    q = malloc(n);
    if (!q) return 0;
    copy(q, p, old < n ? old : n);
    free(p);
    return q;
}
EXPORT void *reallocf(void *p, u64 n) {
    void *q = realloc(p, n);
    if (!q) free(p);
    return q;
}

static void *aligned(u64 align, u64 n) {
    void *whole, *p;
    if (align <= 16) return malloc(n);
    whole = malloc(n + align + 16);
    if (!whole) return 0;
    if (!in_heap(whole) || SIZE(whole) > SMALL) return (void *)(((u64)whole + align - 1) & ~(align - 1));      /* (never given back) */
    p = (void *)(((u64)whole + 16 + align - 1) & ~(align - 1));
    SIZE(p) = (u64)whole;
    MARK(p) = ALIGNED ^ (u64)p;
    return p;
}
EXPORT int posix_memalign(void **out, u64 align, u64 n) {
    void *p;
    if (align < 8 || align & (align - 1)) return 22;
    p = aligned(align, n);
    if (!p) return 12;
    *out = p;
    return 0;
}
EXPORT void *aligned_alloc(u64 align, u64 n) { return aligned(align, n); }
EXPORT void *valloc(u64 n) { return aligned(16384, n); }

EXPORT void *malloc_zone_malloc(void *zone, u64 n) { return malloc(n); }
EXPORT void *malloc_zone_calloc(void *zone, u64 n, u64 size) { return calloc(n, size); }
EXPORT void *malloc_zone_realloc(void *zone, void *p, u64 n) { return realloc(p, n); }
EXPORT void *malloc_zone_memalign(void *zone, u64 align, u64 n) { return aligned(align, n); }
EXPORT void *malloc_zone_valloc(void *zone, u64 n) { return aligned(16384, n); }
EXPORT void malloc_zone_free(void *zone, void *p) { free(p); }

/* what clang calls instead since macOS 14, with a number that says what is to be stored */
EXPORT void *malloc_type_malloc(u64 n, u64 type) { return malloc(n); }
EXPORT void *malloc_type_calloc(u64 n, u64 size, u64 type) { return calloc(n, size); }
EXPORT void *malloc_type_realloc(void *p, u64 n, u64 type) { return realloc(p, n); }
EXPORT void *malloc_type_valloc(u64 n, u64 type) { return aligned(16384, n); }
EXPORT void malloc_type_free(void *p, u64 type) { free(p); }
EXPORT int malloc_type_posix_memalign(void **out, u64 align, u64 n, u64 type) { return posix_memalign(out, align, n); }
EXPORT void *malloc_type_aligned_alloc(u64 align, u64 n, u64 type) { return aligned(align, n); }
EXPORT void *malloc_type_zone_malloc(void *zone, u64 n, u64 type) { return malloc(n); }
EXPORT void *malloc_type_zone_calloc(void *zone, u64 n, u64 size, u64 type) { return calloc(n, size); }
EXPORT void *malloc_type_zone_realloc(void *zone, void *p, u64 n, u64 type) { return realloc(p, n); }
EXPORT void malloc_type_zone_free(void *zone, void *p, u64 type) { free(p); }

/* ------------------------------------------------------------------------------------------------ threads
 * Each thread has a page of 512 values: 0 is its pthread_t, 3 its number, 256 and on what programs keep there. */
#define KEYS 512
#define SELF 0
#define NUMBER 3

#if defined(__aarch64__)
static inline u64 *values(void) {
    u64 v;
    __asm__("mrs %0, TPIDRRO_EL0" : "=r"(v));
    return (u64 *)(v & ~7UL);
}
#define VALUE(k) (values()[k])
#else
#define VALUE(k) (((u64 __seg_gs *)0)[k])
#endif

EXPORT void *pthread_getspecific(u64 key) { return key < KEYS ? (void *)VALUE(key) : 0; }
EXPORT int pthread_setspecific(u64 key, const void *value) {
    if (key >= KEYS) return 22;
    VALUE(key) = (u64)value;
    return 0;
}
EXPORT void *pthread_self(void) { return (void *)VALUE(SELF); }

/* A lock is a number: whose it is, 0 for nobody's. The highest bit says that Python has to look when it is let go: somebody waits, or
 * its owner took it more than once. */
extern void mactowin_lock(u32 *word);
extern void mactowin_unlock(u32 *word);
extern int mactowin_trylock(u32 *word);

static inline int lock(u32 *word) {
    if (LIKELY(*word == 0)) {
        *word = (u32)VALUE(NUMBER);
        return 1;
    }
    return 0;
}
static inline int unlock(u32 *word) {
    if (LIKELY(*word == (u32)VALUE(NUMBER))) {
        *word = 0;
        return 1;
    }
    return 0;
}

EXPORT void os_unfair_lock_lock(u32 *word) {
    if (!lock(word)) __attribute__((musttail)) return mactowin_lock(word);
}
EXPORT void os_unfair_lock_lock_with_options(u32 *word) {
    if (!lock(word)) __attribute__((musttail)) return mactowin_lock(word);
}
EXPORT void os_unfair_recursive_lock_lock_with_options(u32 *word) {
    if (!lock(word)) __attribute__((musttail)) return mactowin_lock(word);
}
EXPORT _Bool os_unfair_lock_trylock(u32 *word) { return lock(word) || mactowin_trylock(word); }
EXPORT _Bool os_unfair_recursive_lock_trylock(u32 *word) { return lock(word) || mactowin_trylock(word); }
EXPORT void os_unfair_lock_unlock(u32 *word) {
    if (!unlock(word)) __attribute__((musttail)) return mactowin_unlock(word);
}
EXPORT void os_unfair_recursive_lock_unlock(u32 *word) {
    if (!unlock(word)) __attribute__((musttail)) return mactowin_unlock(word);
}

/* pthread_mutex_t: 8 bytes that say what it is, then the lock */
struct mutex { u64 kind; u32 word; u32 rest[13]; };
extern int mactowin_mutex_lock(struct mutex *m);
extern int mactowin_mutex_unlock(struct mutex *m);

EXPORT int pthread_mutex_init(struct mutex *m, const void *attributes) {
    int i;
    m->kind = 0x4d555458;
    m->word = 0;
    for (i = 0; i < 13; i++) m->rest[i] = 0;
    return 0;
}
EXPORT int pthread_mutex_destroy(struct mutex *m) {
    m->word = 0;
    return 0;
}
EXPORT int pthread_mutex_lock(struct mutex *m) {
    if (LIKELY(lock(&m->word))) return 0;
    __attribute__((musttail)) return mactowin_mutex_lock(m);
}
EXPORT int pthread_mutex_trylock(struct mutex *m) { return lock(&m->word) || mactowin_trylock(&m->word) ? 0 : 16; }
EXPORT int pthread_mutex_unlock(struct mutex *m) {
    if (LIKELY(unlock(&m->word))) return 0;
    __attribute__((musttail)) return mactowin_mutex_unlock(m);
}

/* ------------------------------------------------------------------------------------------------ dispatch_once */
extern void mactowin_dispatch_once(long *done, void *block);
extern void mactowin_dispatch_once_f(long *done, void *context, void (*f)(void *));

EXPORT void dispatch_once(long *done, void *block) {
    if (LIKELY(*done == ~0L)) return;
    __attribute__((musttail)) return mactowin_dispatch_once(done, block);
}
EXPORT void dispatch_once_f(long *done, void *context, void (*f)(void *)) {
    if (LIKELY(*done == ~0L)) return;
    __attribute__((musttail)) return mactowin_dispatch_once_f(done, context, f);
}

/* Called where a function takes a lot of stack, to touch it (all registers as they were). It is all there. */
#if defined(__aarch64__)
__asm__(".globl ___chkstk_darwin\n.p2align 2\n___chkstk_darwin: ret\n");
#else
__asm__(".globl ___chkstk_darwin\n___chkstk_darwin: ret\n");
#endif

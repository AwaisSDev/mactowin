/* Finding the objects nobody has any more: the half that reads the program's memory (maclayer/macrun/garbage.py is the other one, and
 * says how it works). Python names the objects that may go; whatever looks like the address of one, or of a place inside one, in a
 * block, a register or on a stack keeps it. */
#include "heap.h"

/* one bit for each 16 bytes of the heap */
EXPORT struct {
    u64 base, count;                                   /* the heap's part that is looked at: from here, so many times 16 bytes */
    u8 *cover, *start, *mark, *piece;                  /* belongs to such an object; is its beginning; is needed; is a collection's block */
    u64 *out, found, done;                             /* the needed ones, in the order they were found */
    u64 *arenas;                                       /* the blocks that hold the blocks of collections (collections.c) */
    void (*give)(void *);
    struct { u64 isa, kind; } kind[256];               /* classes, each at its place (see kind) or behind it */
} maclayer_gc;
#define gc maclayer_gc

enum { STRING = 1, ARRAY = 2, TABLE = 3, LAID = 1, FREED = 0x80 };
#define BIT(map, i) (gc.map[(i) >> 3] >> ((i) & 7) & 1)
#define SET(map, i) (gc.map[(i) >> 3] |= 1 << ((i) & 7))
#define PLACE(p) (((u64)(p) - gc.base) >> 4)
#define ROOM(p) ((u64)(u32)SIZE(p))                    /* (above it, while collecting, whose block it is) */

static inline void need(u64 g) {
    if (BIT(mark, g)) return;
    SET(mark, g);
    gc.out[gc.found++] = gc.base + (g << 4);
}

static inline void see(u64 word) {                     /* (Swift keeps notes in the highest and lowest bits of addresses) */
    u64 g = ((word & 0xffffffffffffUL) - gc.base) >> 4;
    if (LIKELY(g >= gc.count) || !BIT(cover, g)) return;
    while (!BIT(start, g)) g--;
    need(g);
}

EXPORT void maclayer_gc_scan(const u64 *p, const u64 *end) {
    for (; p + 4 <= end; p += 4) {
        u64 a = p[0], b = p[1], c = p[2], d = p[3];
        if (!(a | b | c | d)) continue;
        see(a), see(b), see(c), see(d);
    }
    for (; p < end; p++) see(*p);
}

/* Pairs of addresses: from, to. */
EXPORT void maclayer_gc_ranges(const u64 **pairs, u64 n) {
    for (; n--; pairs += 2) maclayer_gc_scan(pairs[0], pairs[1]);
}

static void covers(const void *p, u64 size) {
    u64 g = PLACE(p), n = g + (size + 15 >> 4);
    SET(start, g);
    for (; g < n; g++) SET(cover, g);
}

static u64 kind(const u64 *object) {
    u64 isa = object[0] & 0x7ffffffffff8UL, i = (isa >> 4 ^ isa >> 12) & 255;
    for (; gc.kind[i].isa; i = i + 1 & 255) if (gc.kind[i].isa == isa) return gc.kind[i].kind;
    return 0;
}

static inline int inside(const void *p) { return !((u64)p & 15) && (u64)p > gc.base && PLACE(p) < gc.count && is_block(p); }

/* the block an object has besides itself: a string's characters, a collection's elements. Its owner is noted in front of it. */
static u64 *own(const u64 *object, u64 k, int *piece) {
    u64 *b = (u64 *)object[2];
    *piece = 0;
    if (!k || !b) return 0;
    if (k != STRING) {
        b--;
        if ((u64)b - gc.base >= gc.count << 4) return 0;
        if ((u8)*b) {
            *piece = 1;
            return b;
        }
    }
    return inside(b) ? b : 0;
}

/* A program that writes beyond the end of a block destroys the size of the one behind it. */
static inline int sound(const u64 *p) {
    u64 size = ROOM(p);
    return size && !(size & 15) && (u64)p + size <= maclayer_heap->next;
}

/* Of the addresses given only those that are blocks stay; returns how many. */
EXPORT u64 maclayer_gc_begin(u64 **objects, u64 n) {
    u64 i, kept = 0, *a;
    gc.found = gc.done = 0;
    for (i = 0; i < n; i++)
        if (inside(objects[i]) && sound(objects[i])) {
            covers(objects[i], ROOM(objects[i]));
            objects[kept++] = objects[i];
        }
    for (i = 0; i < kept; i++) {
        int piece;
        u64 *b = own(objects[i], kind(objects[i]), &piece), owner = PLACE(objects[i]) + 1;
        if (!b || BIT(start, PLACE(b))) continue;
        if (piece) {
            covers(b, 32UL << (*b & 0x7f) - 1);
            SET(piece, PLACE(b));
            *b |= owner << 8;
        } else {
            covers(b, ROOM(b));
            SIZE(b) |= owner << 32;
        }
    }
    for (a = gc.arenas; a; a = (u64 *)a[0]) SET(piece, PLACE(a));                  /* (without the bit in start) */
    return kept;
}

/* Everything in the heap but those objects: what it names is needed. */
EXPORT void maclayer_gc_roots(void) {
    struct heap *h = maclayer_heap;
    u64 at, size;
    for (at = h->start; at < h->next; at += 16 + size) {
        u64 *p = (u64 *)(at + 16), g = PLACE(p), *end;
        if (__builtin_expect(!sound(p), 0)) {              /* up to the next block in use: whatever it is, what it names is needed */
            for (end = p + 2; (u64)end < h->next && !(is_block(end) && sound(end)); end += 2) {}
            size = (u64)end < h->next ? (u64)end - (u64)p - 16 : h->next - at - 16;
            maclayer_gc_scan(p, p + size / 8);
            continue;
        }
        size = ROOM(p);
        if (!is_block(p) || BIT(start, g)) continue;
        end = p + size / 8;
        if (LIKELY(!BIT(piece, g))) {
            maclayer_gc_scan(p, end);
            continue;
        }
        for (p += 4; p < end && *p; p += 4UL << (*p & 0x7f) - 1)                   /* collections' blocks nobody of ours owns */
            if (!(*p & FREED) && !BIT(piece, PLACE(p))) maclayer_gc_scan(p + 1, p + (4UL << (*p & 0x7f) - 1));
    }
}

/* What the needed ones name is needed too. */
EXPORT void maclayer_gc_follow(void) {
    while (gc.done < gc.found) {
        u64 *p = (u64 *)gc.out[gc.done++], g = PLACE(p), k;
        if (BIT(piece, g)) {
            need((*p >> 8) - 1);
            continue;
        }
        if (SIZE(p) >> 32) {
            need((SIZE(p) >> 32) - 1);
            continue;
        }
        maclayer_gc_scan(p, p + ROOM(p) / 8);
        k = kind(p);
        if (k >= ARRAY && p[1] & LAID && p[2]) {
            u64 *items = (u64 *)p[2], n = p[3];
            if (k == TABLE) n = (u8)items[-1] ? (4UL << (items[-1] & 0x7f) - 1) - 1 : ROOM(items - 1) / 8 - 1;
            maclayer_gc_scan(items, items + n);
        }
    }
}

/* Takes the notes away again; those of the objects that are not needed come first now: returns how many. */
EXPORT u64 maclayer_gc_end(u64 **objects, u64 n) {
    u64 i, gone = 0;
    for (i = 0; i < n; i++) {
        int piece;
        u64 *p = objects[i], *b = own(p, kind(p), &piece);
        if (b && piece) *b = (u8)*b;
        else if (b) SIZE(b) = ROOM(b);
    }
    for (i = 0; i < n; i++)
        if (!BIT(mark, PLACE(objects[i]))) {
            u64 *p = objects[i];
            objects[i] = objects[gone];
            objects[gone++] = p;
        }
    return gone;
}

/* Gives their memory back. (spoil: for tests, it is filled and kept instead, so that whoever still uses it is found out) */
EXPORT void maclayer_gc_free(u64 **objects, u64 n, int spoil) {
    u64 i, j;
    for (i = 0; i < n; i++) {
        int piece;
        u64 *p = objects[i], *b = own(p, kind(p), &piece);
        if (spoil) {
            if (b && !piece) for (j = 0; j < ROOM(b) / 8; j++) b[j] = 0xdead0000beef0000UL;
            for (j = 0; j < ROOM(p) / 8; j++) p[j] = 0xdead0000dead0000UL;
            continue;
        }
        if (b && piece) gc.give(b + 1);
        else if (b) free(b);
        free(p);
    }
}

/* The memory of objects that others count: it is looked at like any other block. */
EXPORT void maclayer_gc_blocks(u64 **objects, u64 n) {
    for (u64 i = 0; i < n; i++) maclayer_gc_scan(objects[i], objects[i] + ROOM(objects[i]) / 8);
}

/* One reference less to each. */
EXPORT void maclayer_gc_release(u64 **objects, u64 n, void (*release)(void *), u64 block_class, void (*release_block)(void *)) {
    for (u64 i = 0; i < n; i++) (objects[i][0] == block_class ? release_block : release)(objects[i]);
}

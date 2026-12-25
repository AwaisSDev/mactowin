/* NSArray, NSSet, NSDictionary and their mutable kinds as code that runs with the program: what maclayer's Python side does for
 * these classes too, without leaving the emulated processor (maclayer/macrun/collections.py is the other half, and says how the
 * two share an object). Each method here is called like the Objective-C method it answers; what it cannot do it passes on, with
 * the same arguments, to the one written in Python.
 *
 * Build: python3 tools/macrun-collections/build.py */

typedef unsigned long u64;
typedef unsigned int u32;
typedef unsigned char u8;
typedef u64 id, SEL;

enum { LAID = 1, CHANGED = 2 };                         /* the elements are here; and differ from what Python knows */

typedef struct {
    u64 isa, flags;
    id *items;                                          /* an array's elements; a table's keys, then hashes, index and values */
    u64 count, room, changes;
} Object;

enum { COUNT, AT, FIRST, LAST, ADD, INSERT, REMOVE_AT, REMOVE_LAST, CLEAR, REPLACE, SET_AT, CONTAINS, INDEX_OF, SAME_AS, NEXT, EACH,
       SET_COUNT, SET_CONTAINS, MEMBER, SET_ADD, SET_REMOVE, SET_CLEAR, SET_NEXT, SET_EACH, SET_EQUAL,
       DICT_COUNT, GET, PUT, DROP, DICT_CLEAR, DICT_NEXT, DICT_EACH, STRING_HASH,
       ARRAY_NEW, ARRAY_MAKE, ARRAY_WITH, ARRAY_COPY, ARRAY_MUTABLE, ARRAY_PLUS, ARRAY_PART, ARRAY_EXTEND, ARRAY_EQUAL, ARRAY_INIT,
       SORTED, SORT, SORTED_BY, SORT_BY,
       SET_NEW, SET_MAKE, SET_WITH, SET_COPY, SET_MUTABLE, SET_PLUS, UNION, MINUS, INTERSECT, ALL, PASSING, SET_INIT,
       DICT_NEW, DICT_MAKE, DICT_COPY, DICT_MUTABLE, KEYS, VALUES, DICT_EXTEND, DICT_INIT,
       STRING_BYTES, STRING_LENGTH, STRING_EQUAL, CHARACTER_MEMBER, WAYS };
enum { ARRAY, MUTABLE_ARRAY, SET, MUTABLE_SET, DICTIONARY, MUTABLE_DICTIONARY };

/* What Python fills in: the methods to pass on to, the classes of strings, selectors. */
__attribute__((visibility("default"))) struct {
    void *slow[WAYS];
    u64 string_class, constant_class;
    SEL hash, is_equal, copy, copy_with_zone;
    u64 classes[6];
} maclayer_ways;

/* How objects of a class are compared, by class: asked for once. Python clears it when methods change. */
enum { STRING = 1, ITSELF = 2, OWN = 3, OTHER = 4, COUNTED = 8, CHANGES = 16 };
__attribute__((visibility("default"))) struct { u64 isa, kind; } maclayer_kinds[256];

extern id objc_msgSend(id, SEL, ...);
extern id objc_retain(id);
extern id objc_alloc(u64);
extern void objc_release(id);
extern void *malloc(u64);
extern void free(void *);
/* answered by Python */
extern int maclayer_lay(void *collection);              /* puts the elements here, if that is worth it */
extern u64 maclayer_kind(u64 isa);
extern u64 maclayer_hash(id object);                    /* of an object that is neither STRING nor ITSELF nor OWN */
extern int maclayer_equal(id a, id b);
extern void maclayer_hold(id object);                   /* one more reference to an object that is counted */

#define SLOW(way, type, ...) return ((type)maclayer_ways.slow[way])(o, cmd, ##__VA_ARGS__)
#define API __attribute__((visibility("default")))

static inline u64 isa(id x) { return *(u64 *)x & 0x7ffffffffff8UL; }

static u64 kind(id x) {
    u64 c = isa(x), i = (c >> 4 ^ c >> 12) & 255;
    if (maclayer_kinds[i].isa != c) {
        u64 k = maclayer_kind(c);
        maclayer_kinds[i].kind = k;
        maclayer_kinds[i].isa = c;
        return k;
    }
    return maclayer_kinds[i].kind;
}

/* ------------------------------------------------------------------ memory
 *
 * For elements: a word before a block says which list it goes back to. 0: it is the system's (Python makes such, too). */

/* The word before a block: 1 + the list it goes back to; with FREE it is there, and the bits from the ninth on are the next one. So the
 * collector of unused objects (tools/macrun-memory/collect.c) can go through an arena from its start; its first words name the last arena. */
enum { FREE = 0x80 };
static u64 *lists[12];                                                         /* of blocks of 4, 8, 16... words */
static u64 *arena, *arena_end;
__attribute__((visibility("default"))) u64 *maclayer_arenas;

static void *take(u64 words) {
    u64 n = 0, size = 4;
    while (size < words + 1) size *= 2, n++;
    u64 *b;
    if (n >= 12) {
        b = malloc((words + 1) * 8);
        n = ~0UL;
    } else if (lists[n]) {
        b = lists[n];
        lists[n] = (u64 *)(b[0] >> 8);
    } else {
        if (arena_end - arena < (long)size) {
            arena = malloc(1 << 18);
            arena_end = arena + (1 << 15);
            for (u64 *w = arena; w < arena_end; w++) *w = 0;                   /* (0: nothing was made from here on) */
            arena[0] = (u64)maclayer_arenas;
            maclayer_arenas = arena;
            arena += 4;
        }
        b = arena;
        arena += size;
    }
    b[0] = n + 1;
    return b + 1;
}

API void maclayer_give(void *p) {
    u64 *b = (u64 *)p - 1, n = b[0];
    if (!n) return free(b);
    b[0] = n | FREE | (u64)lists[n - 1] << 8;
    lists[n - 1] = b;
}
#define give maclayer_give

/* ------------------------------------------------------------------ hashes: the same as collections.py computes */

static inline u64 mixed(u64 h) {
    h *= 0x9E3779B97F4A7C15UL;
    return h ^ h >> 32;
}

typedef struct { u64 isa, flags; const u8 *text; u64 length, hash; } String;

static inline int readable(const String *s) { return s->flags & 0x18; }
static inline u64 bytes_of(const String *s) { return s->flags & 8 ? s->length : 2 * s->length; }

static u64 text_hash(const String *s) {
    u64 n = bytes_of(s), h = n;
    const u8 *p = s->text;
    for (; n >= 8; n -= 8, p += 8) h = mixed(h ^ *(const u64 *)p);
    if (n) {
        u64 last = 0;
        for (u64 i = 0; i < n; i++) last |= (u64)p[i] << 8 * i;
        h = mixed(h ^ last);
    }
    return mixed(h);
}

static u64 hash_of(id x, u64 k) {
    switch (k & 7) {
    case STRING: {
        String *s = (String *)x;
        if (!readable(s)) return maclayer_hash(x);      /* (which lays it out for the next time) */
        return text_hash(s);
    }
    case ITSELF: return mixed(x >> 4);
    case OWN: return mixed(objc_msgSend(x, maclayer_ways.hash));
    }
    return maclayer_hash(x);
}

static int equal(id a, u64 k, id b) {
    if (a == b) return 1;
    switch (k & 7) {
    case STRING:
        if ((kind(b) & 7) == STRING && readable((String *)a) && readable((String *)b)) {
            const String *s = (String *)a, *t = (String *)b;
            if (s->length != t->length || (s->flags ^ t->flags) & 0x18) return 0;
            u64 n = bytes_of(s);
            const u8 *p = s->text, *q = t->text;
            for (; n >= 8; n -= 8, p += 8, q += 8) if (*(const u64 *)p != *(const u64 *)q) return 0;
            while (n--) if (p[n] != q[n]) return 0;
            return 1;
        }
        return maclayer_equal(a, b);
    case ITSELF: return 0;
    case OWN: return objc_msgSend(a, maclayer_ways.is_equal, b) & 0xff;
    }
    return maclayer_equal(a, b);
}

/* ------------------------------------------------------------------ arrays */

static inline int laid(Object *o) { return o->flags & LAID || maclayer_lay(o); }

static inline void changed(Object *o) {
    o->flags |= CHANGED;
    o->changes++;
}

static inline void hold(id x) { if (kind(x) & COUNTED) maclayer_hold(x); }

static void widen(Object *o) {                          /* room for one more */
    if (o->count < o->room) return;
    u64 room = o->room ? 2 * o->room : 4;
    id *items = take(room);
    for (u64 i = 0; i < o->count; i++) items[i] = o->items[i];
    if (o->items) give(o->items);
    o->items = items;
    o->room = room;
}

API u64 maclayer_array_count(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(COUNT, u64 (*)(Object *, SEL));
    return o->count;
}

API id maclayer_array_at(Object *o, SEL cmd, u64 i) {
    if (!laid(o) || i >= o->count) SLOW(AT, id (*)(Object *, SEL, u64), i);
    return o->items[i];
}

API id maclayer_array_first(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(FIRST, id (*)(Object *, SEL));
    return o->count ? o->items[0] : 0;
}

API id maclayer_array_last(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(LAST, id (*)(Object *, SEL));
    return o->count ? o->items[o->count - 1] : 0;
}

API void maclayer_array_add(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(ADD, void (*)(Object *, SEL, id), x);
    hold(x);
    widen(o);
    o->items[o->count++] = x;
    changed(o);
}

API void maclayer_array_insert(Object *o, SEL cmd, id x, u64 at) {
    if (!x || !laid(o) || at > o->count) SLOW(INSERT, void (*)(Object *, SEL, id, u64), x, at);
    hold(x);
    widen(o);
    for (u64 i = o->count; i > at; i--) o->items[i] = o->items[i - 1];
    o->items[at] = x;
    o->count++;
    changed(o);
}

API void maclayer_array_remove_at(Object *o, SEL cmd, u64 at) {
    if (!laid(o) || at >= o->count) SLOW(REMOVE_AT, void (*)(Object *, SEL, u64), at);
    o->count--;
    for (u64 i = at; i < o->count; i++) o->items[i] = o->items[i + 1];
    changed(o);
}

API void maclayer_array_remove_last(Object *o, SEL cmd) {
    if (!laid(o) || !o->count) SLOW(REMOVE_LAST, void (*)(Object *, SEL));
    o->count--;
    changed(o);
}

API void maclayer_array_clear(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(CLEAR, void (*)(Object *, SEL));
    o->count = 0;
    changed(o);
}

API void maclayer_array_replace(Object *o, SEL cmd, u64 at, id x) {
    if (!x || !laid(o) || at >= o->count) SLOW(REPLACE, void (*)(Object *, SEL, u64, id), at, x);
    hold(x);
    o->items[at] = x;
    changed(o);
}

API void maclayer_array_set_at(Object *o, SEL cmd, id x, u64 at) {
    if (!x || !laid(o) || at >= o->count) SLOW(SET_AT, void (*)(Object *, SEL, id, u64), x, at);
    hold(x);
    o->items[at] = x;
    changed(o);
}

static u64 place(Object *o, id x) {
    for (u64 i = 0; i < o->count; i++) if (o->items[i] == x) return i;
    u64 k = kind(x);
    if ((k & 7) == ITSELF) return ~0UL >> 1;
    for (u64 i = 0; i < o->count; i++) if (equal(x, k, o->items[i])) return i;
    return ~0UL >> 1;                                   /* NSNotFound */
}

/* An equal element may come before the same one: only where identity decides is the quick look the whole answer. */
static u64 first_place(Object *o, id x) {
    u64 k = kind(x);
    for (u64 i = 0; i < o->count; i++) if (o->items[i] == x || (k & 7) != ITSELF && equal(x, k, o->items[i])) return i;
    return ~0UL >> 1;
}

/* Comparing with sets, arrays, numbers... is Python's: it does a whole array at once. */
API u8 maclayer_array_contains(Object *o, SEL cmd, id x) {
    if (!x || !laid(o) || (kind(x) & 7) == OTHER) SLOW(CONTAINS, u8 (*)(Object *, SEL, id), x);
    return place(o, x) != ~0UL >> 1;
}

API u64 maclayer_array_index_of(Object *o, SEL cmd, id x) {
    if (!x || !laid(o) || (kind(x) & 7) == OTHER) SLOW(INDEX_OF, u64 (*)(Object *, SEL, id), x);
    return first_place(o, x);
}

API u64 maclayer_array_same_as(Object *o, SEL cmd, id x) {
    if (!laid(o)) SLOW(SAME_AS, u64 (*)(Object *, SEL, id), x);
    for (u64 i = 0; i < o->count; i++) if (o->items[i] == x) return i;
    return ~0UL >> 1;
}

typedef struct { u64 state; id *items; u64 *changes; u64 extra[5]; } Loop;

static u64 next(Object *o, Loop *l) {                   /* for ... in: everything at once */
    if (l->state || !o->count) return 0;
    l->state = o->count;                                /* (how many were given out: so Python's half can go on with it) */
    l->items = o->items;
    l->changes = &o->changes;
    return o->count;
}

API u64 maclayer_array_next(Object *o, SEL cmd, Loop *l, id *buffer, u64 n) {
    if (!(l->state ? o->flags & LAID && l->changes == &o->changes : laid(o))) SLOW(NEXT, u64 (*)(Object *, SEL, Loop *, id *, u64), l, buffer, n);
    return next(o, l);
}

typedef struct { u64 head[2]; void *call; } Block;

API void maclayer_array_each(Object *o, SEL cmd, Block *b) {
    if (!b || !laid(o)) SLOW(EACH, void (*)(Object *, SEL, Block *), b);
    u8 stop = 0;
    for (u64 i = 0; i < o->count && !stop; i++) ((void (*)(Block *, id, u64, u8 *))b->call)(b, o->items[i], i, &stop);
}

/* ------------------------------------------------------------------ tables: sets and dictionaries
 *
 * The keys lie one after another; an index of twice as many places says where one with a certain hash is (0: nowhere). */

static inline u64 *hashes(Object *o) { return o->items + o->room; }
static inline u32 *places(Object *o) { return (u32 *)(o->items + 2 * o->room); }
static inline id *values(Object *o) { return o->items + 3 * o->room; }

static u64 find(Object *o, id x, u64 k, u64 h) {        /* where the key is, or ~0 */
    if (!o->count) return ~0UL;
    for (u64 mask = 2 * o->room - 1, i = h & mask;; i = i + 1 & mask) {
        u32 at = places(o)[i];
        if (!at) return ~0UL;
        if (hashes(o)[at - 1] == h && equal(x, k, o->items[at - 1])) return at - 1;
    }
}

static void note(Object *o, u64 h, u64 at) {
    u64 mask = 2 * o->room - 1, i = h & mask;
    while (places(o)[i]) i = i + 1 & mask;
    places(o)[i] = at + 1;
}

static void insert(Object *o, id key, u64 h, id value, int with_values) {
    if (o->count == o->room) {
        Object old = *o;
        o->room = old.room ? 2 * old.room : 8;
        o->items = take(o->room * (with_values ? 4 : 3));
        for (u64 i = 0; i < o->room; i++) ((u64 *)places(o))[i] = 0;
        for (u64 i = 0; i < old.count; i++) {
            o->items[i] = old.items[i];
            hashes(o)[i] = hashes(&old)[i];
            if (with_values) values(o)[i] = values(&old)[i];
            note(o, hashes(o)[i], i);
        }
        if (old.items) give(old.items);
    }
    u64 at = o->count++;
    o->items[at] = key;
    hashes(o)[at] = h;
    if (with_values) values(o)[at] = value;
    note(o, h, at);
    changed(o);
}

static u64 slot_of(Object *o, u64 at) {
    u64 mask = 2 * o->room - 1, i = hashes(o)[at] & mask;
    while (places(o)[i] != at + 1) i = i + 1 & mask;
    return i;
}

static void drop(Object *o, u64 at, int with_values) {
    u64 mask = 2 * o->room - 1, hole = slot_of(o, at), last = o->count - 1;
    for (u64 i = hole;;) {                              /* what lies behind it in the index moves up */
        i = i + 1 & mask;
        u32 p = places(o)[i];
        if (!p) break;
        u64 home = hashes(o)[p - 1] & mask;
        if ((i - home & mask) >= (i - hole & mask)) {
            places(o)[hole] = p;
            hole = i;
        }
    }
    places(o)[hole] = 0;
    if (at != last) {                                   /* the last key takes its place */
        places(o)[slot_of(o, last)] = at + 1;
        o->items[at] = o->items[last];
        hashes(o)[at] = hashes(o)[last];
        if (with_values) values(o)[at] = values(o)[last];
    }
    o->count = last;
    changed(o);
}

static void empty(Object *o) {
    o->count = 0;
    for (u64 i = 0; i < o->room; i++) ((u64 *)places(o))[i] = 0;
    changed(o);
}

API u64 maclayer_set_count(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(SET_COUNT, u64 (*)(Object *, SEL));
    return o->count;
}

API u8 maclayer_set_contains(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(SET_CONTAINS, u8 (*)(Object *, SEL, id), x);
    u64 k = kind(x);
    return o->count && find(o, x, k, hash_of(x, k)) != ~0UL;
}

API id maclayer_set_member(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(MEMBER, id (*)(Object *, SEL, id), x);
    u64 k = kind(x), at = find(o, x, k, hash_of(x, k));
    return at == ~0UL ? 0 : o->items[at];
}

API void maclayer_set_add(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(SET_ADD, void (*)(Object *, SEL, id), x);
    u64 k = kind(x), h = hash_of(x, k);
    if (find(o, x, k, h) != ~0UL) return;
    hold(x);
    insert(o, x, h, 0, 0);
}

API void maclayer_set_remove(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(SET_REMOVE, void (*)(Object *, SEL, id), x);
    u64 k = kind(x), at = find(o, x, k, hash_of(x, k));
    if (at != ~0UL) drop(o, at, 0);
}

API void maclayer_set_clear(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(SET_CLEAR, void (*)(Object *, SEL));
    empty(o);
}

API u64 maclayer_set_next(Object *o, SEL cmd, Loop *l, id *buffer, u64 n) {
    if (!(l->state ? o->flags & LAID && l->changes == &o->changes : laid(o))) SLOW(SET_NEXT, u64 (*)(Object *, SEL, Loop *, id *, u64), l, buffer, n);
    return next(o, l);
}

API void maclayer_set_each(Object *o, SEL cmd, Block *b) {
    if (!b || !laid(o)) SLOW(SET_EACH, void (*)(Object *, SEL, Block *), b);
    u8 stop = 0;
    for (u64 i = 0; i < o->count && !stop; i++) ((void (*)(Block *, id, u8 *))b->call)(b, o->items[i], &stop);
}

API u8 maclayer_set_equal(Object *o, SEL cmd, Object *p) {
    if (o == p) return 1;
    if (!p || isa((id)p) != isa((id)o) || !laid(o) || !laid(p)) SLOW(SET_EQUAL, u8 (*)(Object *, SEL, Object *), p);
    if (o->count != p->count) return 0;
    for (u64 i = 0; i < o->count; i++) if (find(p, o->items[i], kind(o->items[i]), hashes(o)[i]) == ~0UL) return 0;
    return 1;
}

API u64 maclayer_dict_count(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(DICT_COUNT, u64 (*)(Object *, SEL));
    return o->count;
}

API id maclayer_dict_get(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(GET, id (*)(Object *, SEL, id), x);
    if (!o->count) return 0;
    u64 k = kind(x), at = find(o, x, k, hash_of(x, k));
    return at == ~0UL ? 0 : values(o)[at];
}

API void maclayer_dict_put(Object *o, SEL cmd, id value, id key) {
    if (!value || !key || !laid(o)) SLOW(PUT, void (*)(Object *, SEL, id, id), value, key);
    u64 k = kind(key), h = hash_of(key, k), at = find(o, key, k, h);
    hold(value);
    if (at != ~0UL) {
        values(o)[at] = value;
        changed(o);
        return;
    }
    if (k & CHANGES) key = objc_msgSend(key, maclayer_ways.copy);             /* (a string that can change, say) */
    hold(key);
    insert(o, key, h, value, 1);
}

API void maclayer_dict_drop(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(DROP, void (*)(Object *, SEL, id), x);
    u64 k = kind(x), at = find(o, x, k, hash_of(x, k));
    if (at != ~0UL) drop(o, at, 1);
}

API void maclayer_dict_clear(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(DICT_CLEAR, void (*)(Object *, SEL));
    empty(o);
}

API u64 maclayer_dict_next(Object *o, SEL cmd, Loop *l, id *buffer, u64 n) {
    if (!(l->state ? o->flags & LAID && l->changes == &o->changes : laid(o))) SLOW(DICT_NEXT, u64 (*)(Object *, SEL, Loop *, id *, u64), l, buffer, n);
    return next(o, l);
}

API void maclayer_dict_each(Object *o, SEL cmd, Block *b) {
    if (!b || !laid(o)) SLOW(DICT_EACH, void (*)(Object *, SEL, Block *), b);
    u8 stop = 0;
    for (u64 i = 0; i < o->count && !stop; i++) ((void (*)(Block *, id, id, u8 *))b->call)(b, o->items[i], values(o)[i], &stop);
}

/* ------------------------------------------------------------------ strings and associated objects */

API u64 maclayer_string_hash(Object *o, SEL cmd) {
    if (!readable((String *)o)) SLOW(STRING_HASH, u64 (*)(Object *, SEL));
    return text_hash((String *)o);
}

/* where the characters are, if they are ASCII */
API const u8 *maclayer_string_bytes(Object *o, SEL cmd, u64 flag) {
    const String *s = (const String *)o;
    if (!readable(s)) SLOW(STRING_BYTES, const u8 *(*)(Object *, SEL, u64), flag);
    return s->flags & 8 ? s->text : 0;
}

API u64 maclayer_string_length(Object *o, SEL cmd) {
    if (!readable((String *)o)) SLOW(STRING_LENGTH, u64 (*)(Object *, SEL));
    return ((String *)o)->length;
}

API int maclayer_string_equal(Object *o, SEL cmd, id other) {
    if ((id)o == other) return 1;
    if (!other || !readable((String *)o) || other >> 63 || other & 7 || (kind(other) & 7) != STRING || !readable((String *)other))
        SLOW(STRING_EQUAL, int (*)(Object *, SEL, id), other);
    return equal((id)o, STRING, other);
}

/* -[NSCharacterSet longCharacterIsMember:]: Python makes the bits for 256 characters at a time, when one of them is asked for */
API int maclayer_character_member(Object *o, SEL cmd, u32 c) {
    const u8 **pages = (const u8 **)o->flags, *page;
    if (!pages || c > 0xffff || !(page = pages[c >> 8])) SLOW(CHARACTER_MEMBER, int (*)(Object *, SEL, u32), c);
    return page[c >> 3 & 31] >> (c & 7) & 1;
}

typedef struct { id object; u64 key; id value; u64 policy; } Link;
static struct { Link *links; u64 used, room; } linked;     /* used counts the places of links taken away, too */
enum { GONE = 1 };

static Link *link_of(id object, u64 key) {               /* the link, or where it would go */
    Link *free_place = 0;
    for (u64 mask = linked.room - 1, i = mixed(object >> 4 ^ key) & mask;; i = i + 1 & mask) {
        Link *l = &linked.links[i];
        if (l->object == object && l->key == key) return l;
        if (l->object == GONE && !free_place) free_place = l;
        if (!l->object) return free_place ? free_place : l;
    }
}

API id objc_getAssociatedObject(id object, u64 key) {
    if (!object || !linked.room) return 0;
    Link *l = link_of(object, key);
    return l->object == object ? l->value : 0;
}

API void objc_setAssociatedObject(id object, u64 key, id value, u64 policy) {
    if (!object) return;
    policy &= 3;                                        /* 0 assign, 1 retain, 3 copy (with or without "nonatomic") */
    if (value && policy == 3) value = objc_msgSend(value, maclayer_ways.copy);
    else if (value && policy == 1) objc_retain(value);
    if (2 * (linked.used + 1) > linked.room) {
        Link *old = linked.links;
        u64 n = linked.room, live = 0;
        for (u64 i = 0; i < n; i++) live += old[i].object > GONE;
        for (linked.room = 64; linked.room < 4 * (live + 1); linked.room *= 2) {}
        linked.links = malloc(linked.room * sizeof(Link));
        for (u64 i = 0; i < linked.room; i++) linked.links[i].object = 0;
        linked.used = live;
        for (u64 i = 0; i < n; i++) if (old[i].object > GONE) *link_of(old[i].object, old[i].key) = old[i];
        if (old) free(old);
    }
    Link *l = link_of(object, key), was = *l;
    if (l->object == object) l->object = GONE;
    else was.value = 0;
    if (value) {
        if (!was.object) linked.used++;
        *l = (Link){ object, key, value, policy };
    }
    if (was.value && was.policy) objc_release(was.value);
}

API void objc_removeAssociatedObjects(id object) {
    for (u64 i = 0; i < linked.room; i++) if (linked.links[i].object == object) {
        linked.links[i].object = GONE;
        if (linked.links[i].policy) objc_release(linked.links[i].value);
    }
}

/* ------------------------------------------------------------------ making collections
 *
 * Python hears of an object made here when it first looks for it. (What a collection holds was held when it first went into one:
 * such references are never given back.) */

static Object *made(u64 class) {
    Object *o = (Object *)objc_alloc(class);
    o->flags = LAID | CHANGED;
    return o;
}

static inline int is_array(id x) { return x && (isa(x) == maclayer_ways.classes[ARRAY] || isa(x) == maclayer_ways.classes[MUTABLE_ARRAY]); }
static inline int is_set(id x) { return x && (isa(x) == maclayer_ways.classes[SET] || isa(x) == maclayer_ways.classes[MUTABLE_SET]); }
static inline int is_dictionary(id x) { return x && (isa(x) == maclayer_ways.classes[DICTIONARY] || isa(x) == maclayer_ways.classes[MUTABLE_DICTIONARY]); }

static Object *array_of(u64 class, const id *items, u64 n, u64 spare) {
    Object *o = made(class);
    if (n + spare) {
        o->room = n + spare < 4 ? 4 : n + spare;
        o->items = take(o->room);
        for (u64 i = 0; i < n; i++) o->items[i] = items[i];
    }
    o->count = n;
    return o;
}

static int whole(const id *items, u64 n) {              /* no nil among them, and all held */
    for (u64 i = 0; i < n; i++) if (!items[i]) return 0;
    for (u64 i = 0; i < n; i++) hold(items[i]);
    return 1;
}

API Object *maclayer_array_new(u64 class, SEL cmd) { return made(class); }

API Object *maclayer_array_init(Object *o, SEL cmd) {
    if (o->flags & LAID || o->items) SLOW(ARRAY_INIT, Object *(*)(Object *, SEL));
    o->flags = LAID | CHANGED;
    return o;
}

API Object *maclayer_array_make(u64 o, SEL cmd, const id *items, u64 n) {
    if (!whole(items, n)) SLOW(ARRAY_MAKE, Object *(*)(u64, SEL, const id *, u64), items, n);
    return array_of(o, items, n, 0);
}

API Object *maclayer_array_with(u64 o, SEL cmd, id x) {
    if (!whole(&x, 1)) SLOW(ARRAY_WITH, Object *(*)(u64, SEL, id), x);
    return array_of(o, &x, 1, 0);
}

API Object *maclayer_array_copy(Object *o, SEL cmd) {
    if (isa((id)o) == maclayer_ways.classes[ARRAY]) return o;                  /* one that cannot change is its own copy */
    if (!laid(o)) SLOW(ARRAY_COPY, Object *(*)(Object *, SEL));
    return array_of(maclayer_ways.classes[ARRAY], o->items, o->count, 0);
}

API Object *maclayer_array_mutable(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(ARRAY_MUTABLE, Object *(*)(Object *, SEL));
    return array_of(maclayer_ways.classes[MUTABLE_ARRAY], o->items, o->count, 4);
}

API Object *maclayer_array_plus(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(ARRAY_PLUS, Object *(*)(Object *, SEL, id), x);
    hold(x);
    Object *p = array_of(maclayer_ways.classes[ARRAY], o->items, o->count, 1);
    p->items[p->count++] = x;
    return p;
}

API Object *maclayer_array_part(Object *o, SEL cmd, u64 from, u64 n) {
    if (!laid(o) || from > o->count || n > o->count - from) SLOW(ARRAY_PART, Object *(*)(Object *, SEL, u64, u64), from, n);
    return array_of(maclayer_ways.classes[ARRAY], o->items + from, n, 0);
}

API void maclayer_array_extend(Object *o, SEL cmd, Object *p) {
    if (!is_array((id)p) || !laid(o) || !laid(p)) SLOW(ARRAY_EXTEND, void (*)(Object *, SEL, Object *), p);
    for (u64 i = 0, n = p->count; i < n; i++) {
        widen(o);
        o->items[o->count++] = p->items[i];
    }
    changed(o);
}

API u8 maclayer_array_equal(Object *o, SEL cmd, Object *p) {
    if (o == p) return 1;
    if (!is_array((id)p) || !laid(o) || !laid(p)) SLOW(ARRAY_EQUAL, u8 (*)(Object *, SEL, Object *), p);
    if (o->count != p->count) return 0;
    for (u64 i = 0; i < o->count; i++) if (!equal(o->items[i], kind(o->items[i]), p->items[i])) return 0;
    return 1;
}

/* Sorting: a merge sort, as equal elements keep their order. */
typedef struct { Block *block; SEL sel; } Order;

static int after(const Order *by, id a, id b) {
    long c = by->block ? ((long (*)(Block *, id, id))by->block->call)(by->block, a, b) : (long)objc_msgSend(a, by->sel, b);
    return c > 0;
}

static void sort(id *items, id *spare, u64 n, const Order *by) {
    if (n < 2) return;
    u64 half = n / 2, i = 0, j = half, k = 0;
    sort(items, spare, half, by);
    sort(items + half, spare, n - half, by);
    for (u64 at = 0; at < half; at++) spare[at] = items[at];
    while (i < half && j < n) items[k++] = after(by, spare[i], items[j]) ? items[j++] : spare[i++];
    while (i < half) items[k++] = spare[i++];
}

static Object *sorted(Object *o, Block *b, SEL sel) {
    Object *p = array_of(maclayer_ways.classes[ARRAY], o->items, o->count, 0);
    if (p->count > 1) {
        id *spare = take(p->count);
        sort(p->items, spare, p->count, &(Order){ b, sel });
        give(spare);
    }
    return p;
}

static void sort_in_place(Object *o, Block *b, SEL sel) {                      /* (the comparing code may look at the array) */
    Object *p = sorted(o, b, sel);
    for (u64 i = 0; i < p->count && i < o->count; i++) o->items[i] = p->items[i];
    changed(o);
}

API Object *maclayer_array_sorted(Object *o, SEL cmd, Block *b) {
    if (!b || !laid(o)) SLOW(SORTED, Object *(*)(Object *, SEL, Block *), b);
    return sorted(o, b, 0);
}

API void maclayer_array_sort(Object *o, SEL cmd, Block *b) {
    if (!b || !laid(o)) SLOW(SORT, void (*)(Object *, SEL, Block *), b);
    sort_in_place(o, b, 0);
}

API Object *maclayer_array_sorted_by(Object *o, SEL cmd, SEL by) {
    if (!by || !laid(o)) SLOW(SORTED_BY, Object *(*)(Object *, SEL, SEL), by);
    return sorted(o, 0, by);
}

API void maclayer_array_sort_by(Object *o, SEL cmd, SEL by) {
    if (!by || !laid(o)) SLOW(SORT_BY, void (*)(Object *, SEL, SEL), by);
    sort_in_place(o, 0, by);
}

static Object *table_like(u64 class, Object *o, int with_values) {             /* the same entries */
    Object *p = made(class);
    if (o->count) {
        u64 words = o->room * (with_values ? 4 : 3);
        p->items = take(words);
        for (u64 i = 0; i < words; i++) p->items[i] = o->items[i];
        p->room = o->room;
        p->count = o->count;
    }
    return p;
}

static void put_in(Object *o, id x, u64 k, u64 h) { if (find(o, x, k, h) == ~0UL) insert(o, x, h, 0, 0); }

static Object *set_of(u64 class, const id *items, u64 n) {
    Object *o = made(class);
    for (u64 i = 0; i < n; i++) {
        u64 k = kind(items[i]);
        put_in(o, items[i], k, hash_of(items[i], k));
    }
    return o;
}

API Object *maclayer_set_new(u64 class, SEL cmd) { return made(class); }

API Object *maclayer_set_init(Object *o, SEL cmd) {
    if (o->flags & LAID || o->items) SLOW(SET_INIT, Object *(*)(Object *, SEL));
    o->flags = LAID | CHANGED;
    return o;
}

API Object *maclayer_set_make(u64 o, SEL cmd, const id *items, u64 n) {
    if (!whole(items, n)) SLOW(SET_MAKE, Object *(*)(u64, SEL, const id *, u64), items, n);
    return set_of(o, items, n);
}

API Object *maclayer_set_with(u64 o, SEL cmd, id x) {
    if (!whole(&x, 1)) SLOW(SET_WITH, Object *(*)(u64, SEL, id), x);
    return set_of(o, &x, 1);
}

API Object *maclayer_set_copy(Object *o, SEL cmd) {
    if (isa((id)o) == maclayer_ways.classes[SET]) return o;
    if (!laid(o)) SLOW(SET_COPY, Object *(*)(Object *, SEL));
    return table_like(maclayer_ways.classes[SET], o, 0);
}

API Object *maclayer_set_mutable(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(SET_MUTABLE, Object *(*)(Object *, SEL));
    return table_like(maclayer_ways.classes[MUTABLE_SET], o, 0);
}

API Object *maclayer_set_plus(Object *o, SEL cmd, id x) {
    if (!x || !laid(o)) SLOW(SET_PLUS, Object *(*)(Object *, SEL, id), x);
    hold(x);
    Object *p = table_like(maclayer_ways.classes[SET], o, 0);
    u64 k = kind(x);
    put_in(p, x, k, hash_of(x, k));
    return p;
}

API void maclayer_set_union(Object *o, SEL cmd, Object *p) {                   /* with a set, or with an array's elements */
    if (!(is_set((id)p) || is_array((id)p)) || !laid(o) || !laid(p)) SLOW(UNION, void (*)(Object *, SEL, Object *), p);
    int set = is_set((id)p);
    for (u64 i = 0; i < p->count; i++) {
        u64 k = kind(p->items[i]);
        put_in(o, p->items[i], k, set ? hashes(p)[i] : hash_of(p->items[i], k));
    }
}

API void maclayer_set_minus(Object *o, SEL cmd, Object *p) {
    if (!is_set((id)p) || !laid(o) || !laid(p)) SLOW(MINUS, void (*)(Object *, SEL, Object *), p);
    if (o == p) return empty(o);
    for (u64 i = 0; i < p->count; i++) {
        u64 at = find(o, p->items[i], kind(p->items[i]), hashes(p)[i]);
        if (at != ~0UL) drop(o, at, 0);
    }
}

API void maclayer_set_intersect(Object *o, SEL cmd, Object *p) {
    if (!is_set((id)p) || !laid(o) || !laid(p)) SLOW(INTERSECT, void (*)(Object *, SEL, Object *), p);
    if (o == p) return;
    for (u64 i = o->count; i--;) if (find(p, o->items[i], kind(o->items[i]), hashes(o)[i]) == ~0UL) drop(o, i, 0);
}

API Object *maclayer_set_all(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(ALL, Object *(*)(Object *, SEL));
    return array_of(maclayer_ways.classes[ARRAY], o->items, o->count, 0);
}

API Object *maclayer_set_passing(Object *o, SEL cmd, Block *b) {
    if (!b || !laid(o)) SLOW(PASSING, Object *(*)(Object *, SEL, Block *), b);
    Object *p = made(maclayer_ways.classes[SET]);
    u8 stop = 0;
    for (u64 i = 0; i < o->count && !stop; i++) {
        id x = o->items[i];
        u64 h = hashes(o)[i];
        if (((u8 (*)(Block *, id, u8 *))b->call)(b, x, &stop)) insert(p, x, h, 0, 0);
    }
    return p;
}

API Object *maclayer_dict_new(u64 class, SEL cmd) { return made(class); }

API Object *maclayer_dict_init(Object *o, SEL cmd) {
    if (o->flags & LAID || o->items) SLOW(DICT_INIT, Object *(*)(Object *, SEL));
    o->flags = LAID | CHANGED;
    return o;
}

API Object *maclayer_dict_make(u64 o, SEL cmd, const id *objects, const id *keys, u64 n) {
    if (!whole(objects, n) || !whole(keys, n)) SLOW(DICT_MAKE, Object *(*)(u64, SEL, const id *, const id *, u64), objects, keys, n);
    Object *p = made(o);
    for (u64 i = 0; i < n; i++) maclayer_dict_put(p, 0, objects[i], keys[i]);
    return p;
}

API Object *maclayer_dict_copy(Object *o, SEL cmd) {
    if (isa((id)o) == maclayer_ways.classes[DICTIONARY]) return o;
    if (!laid(o)) SLOW(DICT_COPY, Object *(*)(Object *, SEL));
    return table_like(maclayer_ways.classes[DICTIONARY], o, 1);
}

API Object *maclayer_dict_mutable(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(DICT_MUTABLE, Object *(*)(Object *, SEL));
    return table_like(maclayer_ways.classes[MUTABLE_DICTIONARY], o, 1);
}

API Object *maclayer_dict_keys(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(KEYS, Object *(*)(Object *, SEL));
    return array_of(maclayer_ways.classes[ARRAY], o->items, o->count, 0);
}

API Object *maclayer_dict_values(Object *o, SEL cmd) {
    if (!laid(o)) SLOW(VALUES, Object *(*)(Object *, SEL));
    return array_of(maclayer_ways.classes[ARRAY], values(o), o->count, 0);
}

API void maclayer_dict_extend(Object *o, SEL cmd, Object *p) {
    if (!is_dictionary((id)p) || !laid(o) || !laid(p)) SLOW(DICT_EXTEND, void (*)(Object *, SEL, Object *), p);
    if (o == p) return;
    for (u64 i = 0; i < p->count; i++) {
        id key = p->items[i];
        u64 h = hashes(p)[i], at = find(o, key, kind(key), h);
        if (at == ~0UL) insert(o, key, h, values(p)[i], 1);
        else {
            values(o)[at] = values(p)[i];
            changed(o);
        }
    }
}

/* ------------------------------------------------------------------ objects */

API id maclayer_object_copy(id o, SEL cmd) { return objc_msgSend(o, maclayer_ways.copy_with_zone, 0); }

API void objc_setProperty_atomic_copy(id o, SEL cmd, id value, long offset) {
    id *at = (id *)(o + offset), old = *at;
    if (value == old) return;
    *at = value ? objc_msgSend(value, maclayer_ways.copy) : 0;
    objc_release(old);
}

API void objc_setProperty_nonatomic_copy(id o, SEL cmd, id value, long offset) { objc_setProperty_atomic_copy(o, cmd, value, offset); }

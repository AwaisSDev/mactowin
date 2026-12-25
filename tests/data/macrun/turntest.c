/* Threads that take turns without calling anything, code made and changed at run time, the allocator's odd cases, locks,
 * and (with an argument) a fault far away. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

typedef struct { long sig; char opaque[56]; } pthread_mutex_t;
typedef struct { long sig; char opaque[8]; } pthread_mutexattr_t;
typedef struct _opaque_pthread_t *pthread_t;
int pthread_create(pthread_t *, const void *, void *(*)(void *), void *);
int pthread_join(pthread_t, void **);
int pthread_mutexattr_init(pthread_mutexattr_t *);
int pthread_mutexattr_settype(pthread_mutexattr_t *, int);
int pthread_mutex_init(pthread_mutex_t *, const pthread_mutexattr_t *);
int pthread_mutex_lock(pthread_mutex_t *);
int pthread_mutex_trylock(pthread_mutex_t *);
int pthread_mutex_unlock(pthread_mutex_t *);
int posix_memalign(void **, size_t, size_t);
void *mmap(void *, size_t, int, int, int, long);
int mprotect(void *, size_t, int);
#define PTHREAD_MUTEX_RECURSIVE 2
#define PROT_READ 1
#define PROT_WRITE 2
#define PROT_EXEC 4
#define MAP_PRIVATE 2
#define MAP_ANON 0x1000

struct node { struct node *next; uint64_t value; };

static struct node ring[1000];
static volatile int stop, spun;
static uint64_t bad;

/* follows pointers: a load into the register it loads from must not happen twice */
static void *chase(void *arg) {
    struct node *n = &ring[(uintptr_t)arg];
    uint64_t steps = 0;
    while (!stop) {
        struct node *was = n;
        n = n->next;
        steps++;
        if (n->value != (was->value + 7) % 1000) { bad++; break; }
    }
    __sync_fetch_and_add(&spun, 1);
    return (void *)steps;
}

static uint64_t shared;
static void *add(void *arg) {
    for (int i = 0; i < 300000; i++) __sync_fetch_and_add(&shared, 3);       /* (each exactly once) */
    return 0;
}

static pthread_mutex_t lock;
static uint64_t guarded;
static void *with_lock(void *arg) {
    for (int i = 0; i < 20000; i++) {
        pthread_mutex_lock(&lock);
        pthread_mutex_lock(&lock);
        uint64_t v = guarded;
        for (volatile int k = 0; k < 5; k++) ;
        guarded = v + 1;
        pthread_mutex_unlock(&lock);
        pthread_mutex_unlock(&lock);
    }
    return 0;
}

static void code(void *at, int answer) {
#if defined(__aarch64__)
    uint32_t c[2] = {0x52800000u | (uint32_t)answer << 5, 0xD65F03C0u};      /* mov w0, #answer; ret */
#else
    unsigned char c[6] = {0xB8, (unsigned char)answer, (unsigned char)(answer >> 8), 0, 0, 0xC3};
#endif
    memcpy(at, c, sizeof c);
}

static void allocator(void) {
    unsigned char *kept[400];
    int wrong = 0, i, k;
    for (i = 0; i < 400; i++) {
        size_t n = (size_t)(i * i * 7 % 70000);
        kept[i] = malloc(n);
        memset(kept[i], i, n);
        if ((uintptr_t)kept[i] & 15) wrong++;
    }
    for (i = 0; i < 400; i += 2) { free(kept[i]); kept[i] = 0; }
    for (i = 1; i < 400; i += 2) {
        size_t n = (size_t)(i * i * 7 % 70000);
        kept[i] = realloc(kept[i], n * 2 + 1);
        for (k = 0; k < (int)n; k++) if (kept[i][k] != (unsigned char)i) { wrong++; break; }
    }
    for (i = 0; i < 300; i++) {
        unsigned char *c = calloc(3, (size_t)i);
        for (k = 0; k < 3 * i; k++) if (c[k]) { wrong++; break; }
        memset(c, 0xEE, (size_t)(3 * i));
        free(c);
    }
    for (i = 1; i < 400; i += 2) free(kept[i]);
    for (size_t align = 16; align <= 16384; align *= 2) {
        void *p = 0, *q = 0;
        if (posix_memalign(&p, align, 100) || (uintptr_t)p & (align - 1)) wrong++;
        memset(p, 1, 100);
        p = realloc(p, 5000);
        if (((char *)p)[99] != 1) wrong++;
        free(p);
        posix_memalign(&q, align, 40000);
        memset(q, 2, 40000);
        free(q);
    }
    void *big = malloc(5u << 20);
    memset(big, 3, 5u << 20);
    big = realloc(big, 9u << 20);
    if (((char *)big)[(5u << 20) - 1] != 3) wrong++;
    free(big);
    free(0);
    printf("allocator: %d wrong, posix_memalign %d %d\n", wrong, posix_memalign(&big, 3, 1), posix_memalign(&big, 24, 1));
}

int main(int argc, char **argv) {
    pthread_t t[4];
    uint64_t steps[4], least = ~0ull;
    int i;
    if (argc > 1) {
        volatile uint64_t *far = (uint64_t *)0x5550000000ull;
        printf("about to\n");
        fflush(stdout);
        return argv[1][0] == 'w' ? (int)(*far = 1) : (int)*far;
    }
    for (i = 0; i < 1000; i++) { ring[i].next = &ring[(i + 1) % 1000]; ring[i].value = (uint64_t)(i * 7 % 1000); }
    for (i = 0; i < 4; i++) pthread_create(&t[i], 0, chase, (void *)(uintptr_t)(i * 10));
    for (volatile int k = 0; k < 3000000; k++) ;
    stop = 1;
    for (i = 0; i < 4; i++) { pthread_join(t[i], (void **)&steps[i]); if (steps[i] < least) least = steps[i]; }
    printf("chased: %llu bad, %s\n", (unsigned long long)bad, least > 1000 ? "all had turns" : "somebody waited");
    for (i = 0; i < 4; i++) pthread_create(&t[i], 0, add, 0);
    for (i = 0; i < 4; i++) pthread_join(t[i], 0);
    printf("added: %llu\n", (unsigned long long)shared);
    pthread_mutexattr_t a;
    pthread_mutexattr_init(&a);
    pthread_mutexattr_settype(&a, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&lock, &a);
    for (i = 0; i < 4; i++) pthread_create(&t[i], 0, with_lock, 0);
    for (i = 0; i < 4; i++) pthread_join(t[i], 0);
    printf("guarded: %llu, free again: %d\n", (unsigned long long)guarded, pthread_mutex_trylock(&lock));
    char *page = mmap(0, 32768, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_ANON | MAP_PRIVATE, -1, 0);
    int sum = 0;
    for (i = 0; i < 200; i++) {
        code(page + 64, i);
        sum += ((int (*)(void))(void *)(page + 64))();
    }
    char *later = mmap(0, 16384, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    code(later, 41);
    mprotect(later, 16384, PROT_READ | PROT_EXEC);
    sum += ((int (*)(void))(void *)later)();
    mprotect(later, 16384, PROT_READ | PROT_WRITE);
    code(later, 42);
    mprotect(later, 16384, PROT_READ | PROT_EXEC);
    sum += ((int (*)(void))(void *)later)();
    printf("made code: %d\n", sum);
    allocator();
    return 0;
}

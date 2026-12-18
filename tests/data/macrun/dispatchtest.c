/* libdispatch (Grand Central Dispatch): queues, sync/async, groups, semaphores, dispatch_after,
 * queue-specific data, dispatch_apply and dispatch_main. Built for arm64 macOS. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>

typedef struct dispatch_queue_s *dispatch_queue_t;
typedef struct dispatch_group_s *dispatch_group_t;
typedef struct dispatch_semaphore_s *dispatch_semaphore_t;
typedef void *dispatch_queue_attr_t;
typedef uint64_t dispatch_time_t;
typedef void (*dispatch_function_t)(void *);
extern struct dispatch_queue_s _dispatch_main_q;
extern struct dispatch_queue_attr_s _dispatch_queue_attr_concurrent;
#define dispatch_get_main_queue() (&_dispatch_main_q)
#define DISPATCH_QUEUE_CONCURRENT ((dispatch_queue_attr_t)&_dispatch_queue_attr_concurrent)
#define DISPATCH_TIME_NOW 0ull
#define DISPATCH_TIME_FOREVER (~0ull)
dispatch_queue_t dispatch_queue_create(const char *label, dispatch_queue_attr_t attr);
dispatch_queue_t dispatch_get_global_queue(long identifier, unsigned long flags);
void dispatch_async_f(dispatch_queue_t q, void *ctx, dispatch_function_t f);
void dispatch_sync_f(dispatch_queue_t q, void *ctx, dispatch_function_t f);
void dispatch_after_f(dispatch_time_t when, dispatch_queue_t q, void *ctx, dispatch_function_t f);
void dispatch_apply_f(size_t n, dispatch_queue_t q, void *ctx, void (*f)(void *, size_t));
dispatch_group_t dispatch_group_create(void);
void dispatch_group_async_f(dispatch_group_t g, dispatch_queue_t q, void *ctx, dispatch_function_t f);
long dispatch_group_wait(dispatch_group_t g, dispatch_time_t timeout);
void dispatch_group_notify_f(dispatch_group_t g, dispatch_queue_t q, void *ctx, dispatch_function_t f);
dispatch_semaphore_t dispatch_semaphore_create(long value);
long dispatch_semaphore_signal(dispatch_semaphore_t s);
long dispatch_semaphore_wait(dispatch_semaphore_t s, dispatch_time_t timeout);
dispatch_time_t dispatch_time(dispatch_time_t when, int64_t delta);
void dispatch_queue_set_specific(dispatch_queue_t q, const void *key, void *ctx, dispatch_function_t destructor);
void *dispatch_get_specific(const void *key);
const char *dispatch_queue_get_label(dispatch_queue_t q);
void dispatch_main(void);

static int order[16], n_order;
static long squares[100];
static int sum;
static dispatch_semaphore_t sem;
static const char key = 'k';

static void record(void *ctx) { order[n_order++] = (int)(intptr_t)ctx; }
static void square(void *ctx) { long i = (intptr_t)ctx; squares[i] = i * i; }
static void add_index(void *ctx, size_t i) { __atomic_fetch_add((int *)ctx, (int)i, __ATOMIC_RELAXED); }
static void signal_it(void *ctx) { dispatch_semaphore_signal(sem); }
static void check_specific(void *ctx) { *(void **)ctx = dispatch_get_specific(&key); }

static void finish(void *ctx) {
    printf("after: main queue ran the delayed work\n");
    exit(0);
}

static void group_done(void *ctx) {
    long total = 0;
    for (int i = 0; i < 100; i++) total += squares[i];
    printf("group notify on main: sum of squares %ld\n", total);
    dispatch_after_f(dispatch_time(DISPATCH_TIME_NOW, 50 * 1000000LL), dispatch_get_main_queue(), NULL, finish);
}

int main(void) {
    dispatch_queue_t serial = dispatch_queue_create("com.example.serial", NULL);
    for (int i = 1; i <= 5; i++) dispatch_async_f(serial, (void *)(intptr_t)i, record);
    dispatch_sync_f(serial, (void *)(intptr_t)6, record);       /* runs after the async ones? see below */
    sem = dispatch_semaphore_create(0);
    dispatch_async_f(serial, NULL, signal_it);
    dispatch_semaphore_wait(sem, DISPATCH_TIME_FOREVER);
    printf("serial queue '%s' ran %d items\n", dispatch_queue_get_label(serial), n_order);

    void *seen = NULL;
    dispatch_queue_set_specific(serial, &key, (void *)"mine", NULL);
    dispatch_sync_f(serial, &seen, check_specific);
    printf("specific: %s\n", seen ? "set" : "none");

    int indices = 0;
    dispatch_apply_f(10, dispatch_get_global_queue(0, 0), &indices, add_index);
    printf("apply: %d\n", indices);

    dispatch_queue_t conc = dispatch_queue_create("com.example.concurrent", DISPATCH_QUEUE_CONCURRENT);
    dispatch_group_t group = dispatch_group_create();
    for (int i = 0; i < 100; i++)
        dispatch_group_async_f(group, i % 2 ? conc : dispatch_get_global_queue(0, 0), (void *)(intptr_t)i, square);
    long timed_out = dispatch_group_wait(group, DISPATCH_TIME_FOREVER);
    printf("group wait: %s, squares[99]=%ld\n", timed_out ? "timed out" : "done", squares[99]);

    dispatch_group_t g2 = dispatch_group_create();
    dispatch_group_async_f(g2, conc, (void *)(intptr_t)7, square);
    dispatch_group_notify_f(g2, dispatch_get_main_queue(), NULL, group_done);
    dispatch_main();
}

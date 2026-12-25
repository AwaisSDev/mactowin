/* A thousand threads one after another, joined or detached, with values that are let go of at their ends. */
typedef unsigned long size_t;
typedef struct _opaque *pthread_t;
extern int printf(const char *, ...);
extern int pthread_create(pthread_t *, const void *, void *(*)(void *), void *), pthread_join(pthread_t, void **), pthread_detach(pthread_t);
extern int pthread_key_create(unsigned long *, void (*)(void *)), pthread_setspecific(unsigned long, const void *);
extern void *pthread_getspecific(unsigned long);
extern int sched_yield(void);

static unsigned long key;
static long freed, sum;
static _Thread_local long mine = 5;

static void let_go(void *v) { freed += (long)v; }

static void *work(void *v) {
    long before = (long)pthread_getspecific(key) + mine;   /* 0 and 5: nothing left of an earlier thread */
    mine += (long)v;
    pthread_setspecific(key, (void *)1);
    return (void *)(before + mine - (long)v);
}

int main(void) {
    pthread_key_create(&key, let_go);
    for (long i = 0; i < 1000; i++) {
        pthread_t t;
        void *r;
        if (pthread_create(&t, 0, work, (void *)i)) return 1;
        if (i % 2) pthread_join(t, &r), sum += (long)r;
        else pthread_detach(t);
    }
    while (freed < 1000) sched_yield();
    printf("%ld %ld\n", freed, sum);
    return 0;
}

/* Stress test for macrun's green threads: mutexes, condition variables, TLV, join. */
typedef unsigned long size_t;
typedef struct { long sig; char opaque[56]; } pthread_mutex_t;
typedef struct { long sig; char opaque[40]; } pthread_cond_t;
typedef struct _opaque_pthread_t *pthread_t;
int printf(const char *, ...);
int pthread_create(pthread_t *, const void *, void *(*)(void *), void *);
int pthread_join(pthread_t, void **);
int pthread_mutex_lock(pthread_mutex_t *);
int pthread_mutex_unlock(pthread_mutex_t *);
int pthread_cond_wait(pthread_cond_t *, pthread_mutex_t *);
int pthread_cond_signal(pthread_cond_t *);
int pthread_cond_broadcast(pthread_cond_t *);
void *malloc(size_t); void free(void *);

static pthread_mutex_t lock = {0x32AAABA7};
static pthread_cond_t cv = {0x3CB0B1BB};
static long counter;
static __thread long mine = 1000;
static int queue[16], qhead, qtail, qcount, done_producing;
static long consumed_sum;

static void *worker(void *arg) {
    long id = (long)arg, local = 0;
    for (int i = 0; i < 3000; i++) {
        volatile long x = 0;
        for (int k = 0; k < 50; k++) x += k * id;     /* burn some instructions */
        local += x & 1;
        pthread_mutex_lock(&lock);
        counter++;
        pthread_mutex_unlock(&lock);
        mine++;
        if ((i & 255) == 0) free(malloc(64 + i));
    }
    return (void *)(mine - 1000 + id * 100000 + (local & 0));
}

static void *producer(void *arg) {
    for (int i = 1; i <= 500; i++) {
        pthread_mutex_lock(&lock);
        while (qcount == 16) pthread_cond_wait(&cv, &lock);
        queue[qtail] = i; qtail = (qtail + 1) % 16; qcount++;
        pthread_cond_broadcast(&cv);
        pthread_mutex_unlock(&lock);
    }
    pthread_mutex_lock(&lock); done_producing = 1; pthread_cond_broadcast(&cv); pthread_mutex_unlock(&lock);
    return 0;
}

static void *consumer(void *arg) {
    long sum = 0;
    for (;;) {
        pthread_mutex_lock(&lock);
        while (qcount == 0 && !done_producing) pthread_cond_wait(&cv, &lock);
        if (qcount == 0 && done_producing) { pthread_mutex_unlock(&lock); break; }
        sum += queue[qhead]; qhead = (qhead + 1) % 16; qcount--;
        pthread_cond_broadcast(&cv);
        pthread_mutex_unlock(&lock);
    }
    pthread_mutex_lock(&lock); consumed_sum += sum; pthread_mutex_unlock(&lock);
    return 0;
}

int main(void) {
    pthread_t t[8];
    for (long i = 0; i < 4; i++) pthread_create(&t[i], 0, worker, (void *)i);
    pthread_create(&t[4], 0, producer, 0);
    pthread_create(&t[5], 0, consumer, 0);
    pthread_create(&t[6], 0, consumer, 0);
    int ok = 1;
    for (long i = 0; i < 7; i++) {
        void *r; pthread_join(t[i], &r);
        if (i < 4 && (long)r != 3000 + i * 100000) { printf("worker %ld returned %ld\n", i, (long)r); ok = 0; }
    }
    printf("counter=%ld (want 12000) consumed=%ld (want 125250) main tlv=%ld (want 1000)\n",
           counter, consumed_sum, mine);
    ok = ok && counter == 12000 && consumed_sum == 125250 && mine == 1000;
    printf(ok ? "THREADS OK\n" : "THREADS BROKEN\n");
    return ok ? 0 : 1;
}

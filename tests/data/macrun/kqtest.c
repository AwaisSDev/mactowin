/* kqueue/kevent as Go's runtime uses them: a user event triggered from another thread wakes
 * a waiting thread; a timeout returns no events; a pipe becomes readable. */
typedef unsigned long size_t;
typedef long ssize_t;
typedef unsigned long uintptr_t;
typedef long intptr_t;
typedef struct _opaque_pthread_t *pthread_t;
struct kevent { uintptr_t ident; short filter; unsigned short flags; unsigned int fflags; intptr_t data; void *udata; };
struct timespec { long tv_sec; long tv_nsec; };
int printf(const char *, ...);
int kqueue(void);
int kevent(int, const struct kevent *, int, struct kevent *, int, const struct timespec *);
int pthread_create(pthread_t *, const void *, void *(*)(void *), void *);
int pthread_join(pthread_t, void **);
int usleep(unsigned);
int pipe(int[2]);
ssize_t write(int, const void *, size_t);

#define EVFILT_READ (-1)
#define EVFILT_USER (-10)
#define EV_ADD 0x1
#define EV_CLEAR 0x20
#define NOTE_TRIGGER 0x01000000

static int kq;

static void *trigger(void *arg)
{
    usleep(50000);
    struct kevent ev = { 7, EVFILT_USER, 0, NOTE_TRIGGER, 0, 0 };
    kevent(kq, &ev, 1, 0, 0, 0);
    return 0;
}

int main(void)
{
    int fails = 0;
    kq = kqueue();
    struct kevent add = { 7, EVFILT_USER, EV_ADD | EV_CLEAR, 0, 0, (void *)0x1234 };
    kevent(kq, &add, 1, 0, 0, 0);

    struct timespec short_wait = { 0, 20000000 };
    struct kevent out[4];
    int n = kevent(kq, 0, 0, out, 4, &short_wait);
    printf("%s timeout returns no events (%d)\n", n == 0 ? "ok  " : "FAIL", n); fails += n != 0;

    pthread_t t;
    pthread_create(&t, 0, trigger, 0);
    n = kevent(kq, 0, 0, out, 4, 0);   /* blocks until the other thread triggers */
    int ok = n == 1 && out[0].ident == 7 && out[0].filter == EVFILT_USER && out[0].udata == (void *)0x1234;
    printf("%s user event from another thread (%d)\n", ok ? "ok  " : "FAIL", n); fails += !ok;
    pthread_join(t, 0);

    n = kevent(kq, 0, 0, out, 4, &short_wait);
    printf("%s EV_CLEAR resets the event (%d)\n", n == 0 ? "ok  " : "FAIL", n); fails += n != 0;

    int p[2];
    pipe(p);
    struct kevent rd = { (uintptr_t)p[0], EVFILT_READ, EV_ADD, 0, 0, 0 };
    kevent(kq, &rd, 1, 0, 0, 0);
    n = kevent(kq, 0, 0, out, 4, &short_wait);
    printf("%s empty pipe is not readable (%d)\n", n == 0 ? "ok  " : "FAIL", n); fails += n != 0;
    write(p[1], "x", 1);
    n = kevent(kq, 0, 0, out, 4, &short_wait);
    ok = n == 1 && out[0].ident == (uintptr_t)p[0] && out[0].filter == EVFILT_READ;
    printf("%s pipe with data is readable (%d)\n", ok ? "ok  " : "FAIL", n); fails += !ok;

    printf("%s\n", fails ? "KQUEUE BROKEN" : "KQUEUE OK");
    return fails;
}

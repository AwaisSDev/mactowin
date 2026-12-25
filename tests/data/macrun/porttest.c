/* Mach ports between the threads of a program: messages, a set of ports, waiting with a limit, a kqueue that watches a port. */
#include <stdio.h>
#include <string.h>
#include <stdint.h>

typedef uint32_t port_t;
typedef struct { uint32_t bits, size; port_t remote, local, voucher; int32_t id; } header_t;
typedef struct { header_t h; char text[40]; } message_t;
typedef struct { message_t m; char trailer[64]; } received_t;
struct kevent64_s { uint64_t ident; int16_t filter; uint16_t flags; uint32_t fflags; int64_t data; uint64_t udata, ext[2]; };
typedef struct _opaque_pthread_t *pthread_t;
struct timespec { long s, ns; };
extern port_t mach_task_self_;
int mach_port_allocate(port_t, int, port_t *);
int mach_port_insert_right(port_t, port_t, port_t, int);
int mach_port_move_member(port_t, port_t, port_t);
int mach_port_mod_refs(port_t, port_t, int, int);
int mach_port_set_attributes(port_t, port_t, int, void *, uint32_t);
int mach_msg(header_t *, int, uint32_t, uint32_t, port_t, uint32_t, port_t);
int pthread_create(pthread_t *, const void *, void *(*)(void *), void *);
int pthread_join(pthread_t, void **);
int usleep(unsigned);
int kqueue(void);
int kevent64(int, const struct kevent64_s *, int, struct kevent64_s *, int, unsigned, const struct timespec *);

static port_t a, b, set;

static int say(port_t to, int id, const char *text, int options) {
    message_t m;
    memset(&m, 0, sizeof m);
    m.h.bits = 19;                                          /* MACH_MSG_TYPE_COPY_SEND */
    m.h.size = sizeof m;
    m.h.remote = to;
    m.h.id = id;
    strcpy(m.text, text);
    return mach_msg(&m.h, 1 | options, sizeof m, 0, 0, 0, 0);
}

static void *worker(void *arg) {
    received_t r;
    for (int i = 0; i < 3; i++) {
        int got = mach_msg(&r.m.h, 2, 0, sizeof r, set, 0, 0);
        printf("worker %x: %d %s from %s\n", got, r.m.h.id, r.m.text, r.m.h.local == a ? "a" : "b");
    }
    return 0;
}

static void *late(void *arg) { usleep(20000); say(a, 9, "for the queue", 0); return 0; }

int main(void) {
    pthread_t t;
    received_t r;
    port_t self = mach_task_self_;
    uint32_t limit = 1;
    int i;
    i = mach_port_allocate(self, 1, &a) | mach_port_allocate(self, 1, &b) | mach_port_allocate(self, 3, &set);
    i |= mach_port_insert_right(self, a, a, 20) | mach_port_move_member(self, a, set) | mach_port_move_member(self, b, set);
    printf("made %d, different %d\n", i, a != b && b != set);
    pthread_create(&t, 0, worker, 0);
    say(a, 1, "one", 0);
    usleep(5000);
    say(b, 2, "two", 0);
    say(a, 3, "three", 0);
    pthread_join(t, 0);
    printf("nothing %x, nobody %x\n", mach_msg(&r.m.h, 2 | 0x100, 0, sizeof r, a, 10, 0), say(0x4242, 1, "x", 0));
    mach_port_set_attributes(self, b, 1, &limit, 1);
    i = say(b, 4, "first", 0x10);
    printf("full %x %x\n", i, say(b, 5, "second", 0x10));
    printf("small %x\n", mach_msg(&r.m.h, 2 | 0x100, 0, 30, b, 0, 0));
    int q = kqueue();
    char room[128];
    struct kevent64_s e = {a, -8, 1 | 4, 2, 0, 77, {(uint64_t)room, sizeof room}}, got;
    struct timespec soon = {0, 1000000}, long_time = {5, 0};
    kevent64(q, &e, 1, 0, 0, 0, 0);
    printf("quiet %d\n", kevent64(q, 0, 0, &got, 1, 0, &soon));
    pthread_create(&t, 0, late, 0);
    i = kevent64(q, 0, 0, &got, 1, 0, &long_time);
    printf("queue %d: %d %s, %d bytes, mine %d\n", i, ((message_t *)room)->h.id, ((message_t *)room)->text, (int)got.ext[1], (int)got.udata);
    pthread_join(t, 0);
    mach_port_mod_refs(self, a, 1, -1);
    printf("gone %x\n", say(a, 6, "x", 0));
    return 0;
}
